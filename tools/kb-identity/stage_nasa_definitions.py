"""Stage the independently sourced D041 NASA definitions in the tracked Engineering KB."""
from argparse import ArgumentParser
from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess
import unicodedata
from zipfile import ZipFile

from in_place import schema, state
from preflight import hash_file, json_bytes
from remap_review import (
    IVV_DOCLING, IVV_GRAPH, IVV_PDF, IVV_PINS, IVV_SUBJECT, KB_NAMESPACE,
    NASA_DEFINITION_PASSAGE, records, unaliased_local_class, verified_db,
)

from mcp_catalog import records as mcp_records
import ontology
from relational import identity
from row_write import TIME_COLUMNS, write


OWNER = 'engineering'
BASELINE = 'f627a969e7ffed1c24d818138f256bda85641254'
INPUTS = {
    'inventory': '834dc29aa8e2f2f056cc774648c47ac16c94aad8e79a9fe95ca4a849caf892dd',
    'anchors': '4ba5e9c901beff024a7643a0afc0968f93f658a6d42fd04b8117de6e4d922c79',
    'archive': 'a8c93db47073f219f3877ae6e8ba84e12777784207e72d33ab13e3f1c2308e18',
}
STAGED_ONTOLOGY_SHA = 'c0bb31c5eb3c065e43cd339c9753bccd91a0e31cc8cfffa98d7ad10270c2d4d7'


def digest(raw):
    return sha256(raw).hexdigest()


def normalized(text):
    return ''.join(unicodedata.normalize('NFKC', text).replace('\u00ad', '').casefold().split())


def verified_payload(archive, pin):
    value = archive.read(f'files/sha256/{pin[:2]}/{pin}')
    if digest(value) != pin:
        raise ValueError('source payload does not match the declared SHA-256')
    return value


def build_plan(archive, group, anchors):
    tables = {item['table']: item for item in group['tables']}
    meanings = {r['meaning_id']: r for r in records(archive, tables, 'kb_meaning') if r['meaning_id'] in anchors}
    if meanings.keys() != anchors.keys() or len(meanings) != 11:
        raise ValueError('NASA review and D041 meanings differ')
    owner_ids = {row['entity_id'] for row in meanings.values()}
    entities = {r['entity_id']: r for r in records(archive, tables, 'kb_entity') if r['entity_id'] in owner_ids}
    mappings = {r['meaning_id']: r for r in records(archive, tables, 'kb_meaning_form')
                if r['meaning_id'] in anchors and r['form_type'] == 'canonical'}
    form_ids = {row['form_id'] for row in mappings.values()}
    forms = {r['form_id']: r for r in records(archive, tables, 'kb_lexical_form') if r['form_id'] in form_ids}

    pdf, extraction = (verified_payload(archive, pin) for pin in (IVV_PDF, IVV_DOCLING))
    items = json.loads(extraction)['texts']
    pages = {p for anchor in anchors.values() for match in anchor['matches'] for p in match['page_ids']}
    page_texts = {p: normalized(subprocess.run(
        ['pdftotext', '-f', str(p), '-l', str(p), '-raw', '-', '-'],
        input=pdf, capture_output=True, check=True).stdout.decode('utf-8')) for p in sorted(pages)}
    plan = []
    for key, meaning in sorted(meanings.items()):
        anchor = anchors[key]
        match, = anchor['matches']
        page, = match['page_ids']
        locator = match['item']
        item = items[int(locator.removeprefix('#/texts/'))]
        entity = entities[meaning['entity_id']]
        mapping = mappings[key]
        form = forms[mapping['form_id']]
        definition = meaning['definition']
        if (key != entity['entity_id'] + '.nasa8739-8b'
                or not entity['entity_id'].startswith('engineering.nasa.')
                or (meaning['domain_id'], meaning['authority'], meaning['definition_kind'])
                != ('engineering', 'domain_passage', 'textual')
                or mapping['passage_id'] != meaning['passage_id']
                or meaning['passage_id'] != anchor['old_candidate_passage']
                or meaning['passage_id'] != NASA_DEFINITION_PASSAGE[0]
                or item['self_ref'] != locator or item['label'] != 'paragraph'
                or [prov['page_no'] for prov in item['prov']] != [page]
                or digest(definition.encode()) != anchor['definition_sha256']
                or not normalized(item['text']).startswith(normalized(form['written_form'] + '. ' + definition))
                or normalized(definition) not in page_texts[page]):
            raise ValueError(f'D041 definition and exact NASA source disagree: {key}')
        plan.append((entity, meaning, form, mapping, f'§3.2 p.{page} {locator}', digest(item['text'].encode())))
    return plan


def content(row):
    return {k: v for k, v in dict(row).items() if k not in TIME_COLUMNS}


def fingerprint(db, inserted):
    """Include any ordinary or FTS-shadow table and exclude only the reviewed new keys."""
    db.row_factory = None
    try:
        db.execute('SAVEPOINT retained_rows')
        try:
            for table, columns, keys in reversed(inserted):
                db.executemany(f'DELETE FROM {table} WHERE ' + ' AND '.join(c + '=?' for c in columns), keys)
            return state(db, 'main')
        finally:
            db.execute('ROLLBACK TO retained_rows')
            db.execute('RELEASE retained_rows')
    finally:
        db.row_factory = sqlite3.Row


def stage(db, plan):
    table_schema = schema(db, 'main')
    before = fingerprint(db, ())
    as_of, = db.execute('SELECT DISTINCT as_of FROM kb_reasoning_run').fetchone()
    ontology.use_as_of(db, as_of)
    turtle = set(ontology.export_turtle(db, include_derived=True).splitlines())
    section, = db.execute('SELECT section_id FROM document_section JOIN document_edition USING(edition_id) '
                          'WHERE edition_id=? AND document_id=? AND locator=?',
                          (IVV_GRAPH[1], IVV_GRAPH[0], 'whole document')).fetchone()
    extraction, = db.execute('SELECT text_sha256 FROM src_extraction_record WHERE edition_id=? AND tool=? '
                             'AND arguments=? AND verified_on IS NOT NULL',
                             (IVV_GRAPH[1], 'kb/passages.py', 'cut --format docling')).fetchone()
    if extraction != IVV_DOCLING:
        raise ValueError('canonical edition refers to another extraction digest')
    entities = {r['entity_id']: r for r in db.execute('SELECT * FROM kb_entity')}
    prefixes = dict(db.execute('SELECT prefix,iri FROM kb_namespace'))
    additions = {}
    cases = []
    new_subjects = set()

    def insert_exact(table, row):
        primary = table_schema[table][1]
        key = tuple(row[column] for column in primary)
        existing = db.execute(f'SELECT * FROM {table} WHERE ' +
                              ' AND '.join(c + '=?' for c in primary), key).fetchone()
        if existing is not None:
            # Compare the columns of row only: a row of an earlier layer holds no key for a later column.
            if {k: v for k, v in content(existing).items() if k in row} != row:
                raise ValueError(f'conflicting {table} key {key}')
            return
        write(db, table, tuple(row.values()), columns=list(row))
        additions.setdefault((table, primary), []).append(key)

    for entity, meaning, form, mapping, locator, span in plan:
        eid, mid = entity['entity_id'], meaning['meaning_id']
        if not unaliased_local_class({**entities, eid: entity}, eid, prefixes):
            raise ValueError(f'local class identity is ambiguous: {eid}')
        if eid == IVV_SUBJECT:
            pid, pinned_locator, pinned_span = IVV_PINS[eid]
            if locator != pinned_locator:
                raise ValueError('existing IV&V locator differs from the exact review')
            # The existing IV&V digest covers its recorded span. The PDF and
            # paragraph checks independently verify the definition at that locator.
            span = pinned_span
        else:
            if eid not in entities:
                new_subjects.add(f'<{KB_NAMESPACE}{eid}>')
            pid = identity('psg', section, locator, span)
            insert_exact('src_source_passage', {
                'passage_id': pid, 'section_id': section, 'statement_id': None, 'ordinal': 1,
                'locator': locator, 'summary': form['written_form'], 'span_sha256': span})
        insert_exact('kb_entity', content(entity))
        insert_exact('kb_meaning', {**content(meaning), 'passage_id': pid})
        insert_exact('kb_lexical_form', content(form))
        insert_exact('kb_meaning_form', {**content(mapping), 'passage_id': pid})

        row, = ontology.query(db, 'SELECT definition,authority,source_locator FROM entity_definition WHERE meaning_id=?',
                              (mid,))
        label, = db.execute('SELECT label FROM entity_label WHERE meaning_id=? AND form_type=?', (mid, 'canonical')).fetchone()
        source = mcp_records(db, 'passage_source', {'id': pid}, alias=OWNER)
        if (tuple(row) != (meaning['definition'], 'domain_passage', locator) or label != form['written_form']
                or (source['document_id'], source['edition_id'], source['locator'], source['span_sha256'])
                != (*IVV_GRAPH, locator, span)):
            raise ValueError(f'normal read paths differ from source and meaning: {mid}')
        cases.append({'meaning_id': mid, 'passage_id': pid, 'locator': locator, 'span_sha256': span})

    post = set(ontology.export_turtle(db, include_derived=True).splitlines())
    if not turtle <= post or any(row.split()[0] not in new_subjects for row in post - turtle):
        raise ValueError('the unit changed an existing public graph subject')
    inserted = [(table, columns, keys) for (table, columns), keys in additions.items()]
    if fingerprint(db, inserted) != before:
        raise ValueError('the unit changed an existing row or schema')
    if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok' or db.execute('PRAGMA foreign_key_check').fetchone():
        raise ValueError('the unit fails SQLite validation')
    return {'verified_definitions': cases, 'added_rows': Counter({t:len(k) for t, _, k in inserted}),
            'new_public_triples': len(post - turtle), 'ontology_content_sha256': ontology.rows_digest(db)}


def main():
    parser = ArgumentParser(description=__doc__)
    for parameter in ('checkout', *INPUTS, 'output'):
        parser.add_argument('--' + parameter, type=Path, required=True)
    parser.add_argument('--commit-unit', action='store_true')
    args = parser.parse_args()
    root = args.checkout.resolve(strict=True)
    for name, expected in INPUTS.items():
        if hash_file(getattr(args, name)) != expected:
            raise ValueError(f'{name} does not match the qualified input')
    if subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip() != BASELINE:
        raise ValueError('canonical branch differs from the qualified input')
    inventory = json.loads(args.inventory.read_bytes())
    pins = inventory['baseline']['tracked']
    pins['ontology-engineering']['sha256'] = STAGED_ONTOLOGY_SHA
    paths = {alias: verified_db(root, pin) for alias, pin in pins.items()}
    path = paths[OWNER]
    with ZipFile(args.archive) as archive:
        plan = build_plan(archive, inventory['input_groups']['D041'], json.loads(args.anchors.read_bytes()))
    with args.output.open('xb') as output:
        with closing(sqlite3.connect(path.as_uri()+'?mode=rw', uri=True, isolation_level=None)) as db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA temp_store=MEMORY')
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('BEGIN IMMEDIATE')
            try:
                if hash_file(path) != pins[OWNER]['sha256']:
                    raise ValueError('canonical file changed before write lock')
                result = stage(db, plan)
                if stage(db, plan)['added_rows']:
                    raise ValueError('identical second execution must not add rows')
                for alias, pin in pins.items():
                    if alias != OWNER:
                        verified_db(root, pin)
                db.execute('COMMIT' if args.commit_unit else 'ROLLBACK')
            except BaseException:
                if db.in_transaction:
                    db.execute('ROLLBACK')
                raise
        after = hash_file(path)
        if not args.commit_unit and after != pins[OWNER]['sha256']:
            raise ValueError('rollback changed canonical bytes')
        result.update(mode='unit-staged' if args.commit_unit else 'rolled-back',
                      before_sha256=pins[OWNER]['sha256'], after_sha256=after, bytes=path.stat().st_size,
                      repeat_added_rows=0, full_merge_complete=False)
        output.write(json_bytes(result)+b'\n')


if __name__ == '__main__':
    main()
