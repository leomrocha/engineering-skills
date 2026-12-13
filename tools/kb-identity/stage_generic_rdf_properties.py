"""Admit the seven reviewed RDF vocabulary meanings into the canonical ontology."""
from argparse import ArgumentParser
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
from zipfile import ZipFile

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import RDF, SKOS

import ontology
from fact_attestations import RDF_VOCABULARY_OUTPUT, RDF_VOCABULARY_RAW
from mcp_catalog import records as retrieve
from preflight import hash_file, json_bytes
from rdfimport import Parsed
from remap_review import records, verified_db
from row_write import write
from stage_nasa_definitions import INPUTS, content, fingerprint
from stage_scoped_vocabulary import source


BASE = '985879740dbe856fdeef0d74c0c95b7962f864c7'
ALIAS = 'ontology-engineering'
EDITION = 'ed:OC-S001-rdf-syntax-ns'
REPROCESS = 'd2d09f425d5178af8e6affca333e97b7aca0e37dd15b192cb57e0e52af41f5ac'
PINS = {
    ALIAS: 'b4c0704b2b0b132a5769b498133ab8ccbfaadf05a7095311de61696551da34e0',
    'engineering': '776fb2223fc1e7d1f79b36bda18f32d370f53697ec50b851cab39d013290ec64',
    'controlled-language': 'fbee7b4917ba07d905e80dcdc4b5bdcb6245a62163e15b2667304fa4a50aa41f',
    'engineering-resources': '4a52ee009803029487882491c299faf74379b544aebc0320f6bb0a41eff82454',
}
NAMES = {'first', 'language', 'object', 'predicate', 'subject', 'type', 'value'}
KEYS = {
    'kb_entity': ('entity_id',),
    'kb_meaning': ('meaning_id',),
    'kb_meaning_form': ('meaning_id', 'form_id', 'form_type'),
}


def verify_fact(db, case):
    fid = case['fact_id']
    hit, = retrieve(db, 'facts', {'term': fid}, alias=ALIAS)
    citation, = hit['direct_attestations']
    trace, = db.execute('SELECT rule_id,version,run_id FROM kb_fact_trace WHERE fact_id=?', (fid,))
    if (hit['origin'] != 'derived' or hit['passage_id'] is not None or citation['primary']
            or tuple(trace) != tuple(case['selected_derivation'])
            or (citation['edition_id'], citation['locator'], citation['raw_sha256'], citation['sha256'])
            != (EDITION, case['locator'], RDF_VOCABULARY_RAW, RDF_VOCABULARY_OUTPUT)):
        raise ValueError(f'direct citation or selected derivation differs: {fid}')
    return hit


def build(db, archive, tables, parsed, cases):
    ids = {f'rdf:{name}' for name in NAMES}
    entities = {r['entity_id']: r for r in records(archive, tables, 'kb_entity') if r['entity_id'] in ids}
    meanings = {r['entity_id']: r for r in records(archive, tables, 'kb_meaning')
                if r['entity_id'] in ids and r['domain_id'] == ALIAS}
    links = {}
    for row in records(archive, tables, 'kb_meaning_form'):
        if row['meaning_id'] in {r['meaning_id'] for r in meanings.values()}:
            links.setdefault(row['meaning_id'], []).append(row)
    forms = {r['form_id']: r for r in records(archive, tables, 'kb_lexical_form')}
    if set(entities) != ids or set(meanings) != ids or len(cases) != len(ids):
        raise ValueError('reviewed RDF vocabulary set differs')
    result = []
    for case in cases:
        iri, pred, obj = map(URIRef, case['triple'])
        local = str(iri).removeprefix(str(RDF))
        entity_id = f'rdf:{local}'
        entity, meaning = entities[entity_id], meanings[entity_id]
        mid, pid = meaning['meaning_id'], meaning['passage_id']
        link, = links[mid]
        form = forms[link['form_id']]
        former = form['form_id']
        statement, = db.execute(
            'SELECT t.statement_id,t.statement_kind,t.statement_text,p.locator '
            'FROM source_statement t JOIN src_source_passage p USING(statement_id) '
            'WHERE p.passage_id=?', (pid,))
        cite = retrieve(db, 'passage_source', {'id': pid}, alias=ALIAS)
        locator = case['locator']
        if (str(iri) != entity['iri'] or entity['kind'] != 'individual' or entity['status'] != 'active'
                or pred != RDF.type or obj != RDF.Property or parsed.entities.get(str(iri)) != 'rdf_property'
                or set(parsed.graph.objects(iri, RDF.type)) != {RDF.Property}
                or tuple(statement) != (mid, 'definition', meaning['definition'], locator)
                or parsed.definitions[str(iri)][0] != meaning['definition']
                or cite['edition_id'] != EDITION or locator != f'{parsed.name}:{parsed.lines[str(iri)]}'
                or case['source_edition'] != EDITION or link['passage_id'] != pid or link['form_type'] != 'canonical'
                or (form['written_form'], form['language']) not in parsed.labels[str(iri)]):
            raise ValueError(f'archived meaning, source scope or mapping differs: {mid}')
        held = db.execute('SELECT * FROM kb_lexical_form WHERE form_id=?', (former,)).fetchone()
        if held is None:
            held, = db.execute('SELECT * FROM kb_lexical_form WHERE normalized=? AND language=?',
                               (form['normalized'], form['language']))
        elif content(held) != content(form):
            raise ValueError(f'canonical form key collision: {former}')
        hit = verify_fact(db, case)
        changes = ({**content(entity), 'kind': 'rdf_property'}, content(meaning),
                   {**content(link), 'form_id': held['form_id']})
        check = dict(entity_id=entity_id, meaning_id=mid, iri=str(iri), locator=locator, edition=EDITION,
                     passage_id=pid, original_form=former, form_id=held['form_id'], fact=case['fact_id'])
        result.append((changes, check, hit, case, held['written_form'], held['language']))
    return result


def graph(db, derived):
    return set(Graph().parse(data=ontology.export_turtle(db, include_derived=derived), format='turtle'))


def apply(db, plan):
    ontology.use_as_of(db, db.execute('SELECT DISTINCT as_of FROM kb_reasoning_run').fetchone()[0])
    before_graph = {flag: graph(db, flag) for flag in (False, True)}
    before = fingerprint(db, ())
    schema_query = "SELECT type,name,sql FROM sqlite_schema WHERE name NOT IN ('kb_entity','relation') ORDER BY 1,2"
    other_schema = [tuple(r) for r in db.execute(schema_query)]
    if not ontology.migrate_rdf_property_kind(db) or fingerprint(db, ())['tables'] != before['tables']:
        raise ValueError('unexpected migration or existing rows changed')
    inserted = []
    for position, (table, keys) in enumerate(KEYS.items()):
        rows = [entry[0][position] for entry in plan]
        for row in rows:
            write(db, table, tuple(row.values()), columns=list(row))
        inserted.append((table, keys, [tuple(row[k] for k in keys) for row in rows]))
    expected = {(flag): set() for flag in before_graph}
    for changes, check, hit, case, label, language in plan:
        term = URIRef(check['iri'])
        mid = check['meaning_id']
        row, = db.execute('SELECT entity_id,definition,source_locator FROM entity_definition WHERE meaning_id=?', (mid,))
        if tuple(row) != (check['entity_id'], changes[1]['definition'], check['locator']):
            raise ValueError(f'normal definition view differs: {mid}')
        definition, = retrieve(db, 'statements', {'term': mid, 'kind': 'definition'}, alias=ALIAS)
        if (definition['statement_id'] != mid or definition['ontology_meaning']['meaning_id'] != mid
                or verify_fact(db, case) != hit):
            raise ValueError(f'normal statement link or original proof differs: {mid}')
        for additions in expected.values():
            additions.add((term, SKOS.definition, Literal(changes[1]['definition'])))
            additions.add((term, SKOS.prefLabel, Literal(label, lang=language)))
        for flag, old in before_graph.items():
            assertion = (term, RDF.type, RDF.Property)
            if assertion not in old:
                expected[flag].add(assertion)
    for flag, old in before_graph.items():
        new = graph(db, flag)
        if new != old | expected[flag]:
            raise ValueError(f'graph mismatch {flag}: {len(old-new)} removals, '
                             f'{len(new-old-expected[flag])} unexpected, {len(expected[flag]-new)} missing')
    if ([tuple(r) for r in db.execute(schema_query)] != other_schema
            or fingerprint(db, inserted)['tables'] != before['tables']
            or db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok'):
        raise ValueError('unreviewed SQLite content or schema changed')
    return dict(records=[entry[1] for entry in plan], additions={t: len(plan) for t in KEYS},
                graph_additions=dict(asserted=len(expected[False]), with_derivations=len(expected[True])),
                ontology_content_sha256=ontology.rows_digest(db))


def main():
    parser = ArgumentParser(description=__doc__)
    for option in ('checkout', 'archive', 'inventory', 'reprocess', 'output'):
        parser.add_argument('--' + option, type=Path, required=True)
    parser.add_argument('--commit-unit', action='store_true')
    args = parser.parse_args()
    root = args.checkout.resolve(strict=True)
    if (subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip() != BASE
            or any(hash_file(getattr(args, key)) != expected
                   for key, expected in {**{k: INPUTS[k] for k in ('inventory', 'archive')},
                                         'reprocess': REPROCESS}.items())):
        raise ValueError('canonical Git base or reviewed input differs')
    inv = json.loads(args.inventory.read_bytes())
    pins = inv['baseline']['tracked']
    if pins.keys() != PINS.keys():
        raise ValueError(f'canonical routes differ: {sorted(pins)}')
    for alias, pin in pins.items():
        pin['sha256'] = PINS[alias]
    paths = {alias: verified_db(root, pin) for alias, pin in pins.items()}
    tables = {r['table']: r for r in inv['input_groups']['D181']['tables']}
    cases = json.loads(args.reprocess.read_bytes())['verified_named_assertions']
    parsed, sha = source(root, EDITION)
    if sha != RDF_VOCABULARY_RAW:
        raise ValueError('publisher artifact differs')
    path = paths[ALIAS]
    with args.output.open('xb') as out, ZipFile(args.archive) as archive, closing(
            sqlite3.connect(path.as_uri() + '?mode=rw', uri=True, isolation_level=None)) as db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA temp_store=MEMORY')
        db.execute('PRAGMA foreign_keys=ON')
        with ontology.rdf_property_transaction(db, rollback=not args.commit_unit):
            if hash_file(path) != PINS[ALIAS]:
                raise ValueError('canonical file changed before acquiring sole write lock')
            plan = build(db, archive, tables, parsed, cases)
            result = apply(db, plan)
            for alias, pin in pins.items():
                if alias != ALIAS:
                    verified_db(root, pin)
        digest = hash_file(path)
        if not args.commit_unit and digest != PINS[ALIAS]:
            raise ValueError('rollback changed canonical bytes')
        out.write(json_bytes(dict(result, mode='applied' if args.commit_unit else 'rolled-back',
                                  bytes=path.stat().st_size, sha256=digest)) + b'\n')


if __name__ == '__main__':
    main()
