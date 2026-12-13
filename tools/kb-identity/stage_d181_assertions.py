"""Import the reviewed named D181 assertions and their additive, finite rule closure."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
import json
import sqlite3
import subprocess
from zipfile import ZipFile

from rdflib import Literal, URIRef

from mcp_catalog import records as mcp_records
import ontology
import rdfimport
import reasoning
from relational import identity
from row_write import write

from preflight import fact_identity, hash_file, json_bytes, rdf_term
from remap_review import records, verified_db
from stage_nasa_definitions import INPUTS, STAGED_ONTOLOGY_SHA, content, fingerprint


BASELINE = '36032d55f67de12bd0c47e88b584b485d37d3670'
OWNER = 'ontology-engineering'
ENGINEERING_SHA = '5250dbb8a30db86cd745fcfac43ce73c6049e6cb9977169ee0abcec5d0a821cf'
PINS = {
    'inventory': INPUTS['inventory'], 'archive': INPUTS['archive'],
    'anchors': '5f2e57c80ab5c8eddb5f7aad827dab8382c41671df3790be13f9789c2f24e2b8',
    'proofs': 'e46af31cc243b00ea1140962098054daa423eca210aa62c429328763a7f0501c',
}
SOURCES = {
    'OC-S001-rdf-syntax-ns.ttl': ('ed:OC-S001-rdf-syntax-ns',
                                 '93d52b1a5824c7dd6504ca79c16205c0b740a0ba68b7a14952780f52561186a2'),
    'OC-S016-shacl.ttl': ('ed:OC-S016-shacl',
                         '0e5d8aea0eab98a072d4a02faaee1ee914ec99eab2ca473429726faed4a13f69'),
}
FIELDS = ('subject', 'predicate', 'object', 'object_kind', 'datatype', 'language')


def terms(row):
    return tuple(row[name] for name in FIELDS)


def named_terms(row, prefixes):
    return fact_identity((*terms(row), row['origin'], row['passage_id'],
                          row['run_id'], row['valid_from'], row['valid_until']), prefixes, None)[0]


def expanded(value, prefixes):
    kind, name = rdf_term(value, prefixes, None)
    if kind != 'iri':
        raise ValueError('D181 named source cases require an expanded IRI')
    return URIRef(name)


def read_source_plan(root, db, archive, group, anchors):
    tables = {item['table']: item for item in group['tables']}
    facts = {r['fact_id']: r for r in records(archive, tables, 'kb_fact') if r['fact_id'] in anchors}
    passage_ids = {r['passage_id'] for r in facts.values()}
    passages = {r['passage_id']: r for r in records(archive, tables, 'src_source_passage')
                if r['passage_id'] in passage_ids}
    if facts.keys() != anchors.keys() or len(facts) != 64:
        raise ValueError('D181 ledger and named fact keys differ')
    prefixes = dict(db.execute('SELECT prefix,iri FROM kb_namespace'))
    normalized = {named_terms(r, prefixes) for r in db.execute('SELECT * FROM kb_fact')}
    sources = {}
    for filename, (_, sha) in SOURCES.items():
        path = root / '_local/sources' / filename
        if hash_file(path) != sha:
            raise ValueError('exact registered RDF source bytes differ')
        graph, fmt = rdfimport.read_graph(path)
        if fmt != 'turtle' or hash_file(path) != sha:
            raise ValueError('exact registered Turtle parse unavailable')
        sources[filename] = (graph, rdfimport.turtle_lines(path, graph))
    for fid, row in sorted(facts.items()):
        anchor = anchors[fid]
        passage = passages[row['passage_id']]
        filename, line = anchor['locator'].rsplit(':', 1)
        edition, sha = SOURCES[filename]
        if (row['origin'] != 'asserted' or row['run_id'] is not None
                or (row['valid_from'], row['valid_until']) != (None, None)
                or reasoning.fact_id(*terms(row)) != fid or named_terms(row, prefixes) in normalized
                or (edition, sha, passage['passage_id'], passage['locator'])
                != (anchor['edition'], anchor['raw_sha256'], anchor['passage_id'], anchor['locator'])):
            raise ValueError(f'D181 assertion has incompatible identity or provenance: {fid}')
        s, p, o, kind, datatype, language = terms(row)
        subject, predicate = expanded(s, prefixes), expanded(p, prefixes)
        obj = (expanded(o, prefixes) if kind == 'entity' else
               Literal(o, datatype=expanded(datatype, prefixes) if datatype else None,
                       lang=language, normalize=False))
        graph, lines = sources[filename]
        if (subject, predicate, obj) not in graph or lines[str(subject)] != int(line):
            raise ValueError(f'D181 assertion does not match the exact publisher locator: {fid}')
        normalized.add(named_terms(row, prefixes))
    return facts, passages


def proofs_by_rule(db, rules):
    for rule_id, version, _, _, _, expected_predicate, body in rules:
        found = set()
        for row in reasoning.run_rule(db, body):
            s, p, o, kind, premises = row[:5]
            if None in (s, p, o):
                continue
            if expected_predicate is not None and p != expected_predicate:
                raise ValueError(f'active rule emitted outside its declared predicate: {rule_id}')
            datatype, language = row[5:7] if len(row) == 7 else (None, None)
            found.add(((s, p, o, kind, datatype, language), tuple(json.loads(premises))))
        yield (rule_id, version), found


def closure(db, rules, baseline_outputs, qualified, insert):
    """One monotone delta on the checked run, keeping the full original proof graph."""
    additions = {}
    for round_no in range(1, 12):
        active = {terms(row): row['fact_id'] for row in db.execute('SELECT * FROM active_fact')}
        safe = qualified | additions.keys()
        choices = {}
        unsupported = defaultdict(set)
        for rule, result in proofs_by_rule(db, rules):
            if baseline_outputs[rule] - result:
                raise ValueError('an existing rule output changed')
            for head, premises in sorted(result - baseline_outputs[rule], key=repr):
                if head in active:
                    continue
                fid = reasoning.fact_id(*head)
                if fid not in premises and set(premises) <= safe and reasoning.VIOLATION != head[1]:
                    choices.setdefault(head, (rule, premises))
                else:
                    unsupported[head].update(set(premises) - safe)
        if not choices:
            if unsupported:
                raise ValueError('a changed conclusion lacks finite, qualified support')
            return additions, round_no
        for head, (rule, premises) in sorted(choices.items(), key=repr):
            fid = reasoning.fact_id(*head)
            insert(fid, head, rule, premises, round_no)
            additions[fid] = dict(rule=rule, premises=premises, round=round_no)
    raise ValueError('D181 targeted rule propagation exceeded the checked bound')


def stage(db, facts, passages, anchors, previous_proofs):
    as_of, rule_sha = db.execute('SELECT as_of,rule_digest FROM kb_reasoning_run').fetchone()
    ontology.use_as_of(db, as_of)
    reasoning.register(db)
    rules = reasoning.active_rules(db, as_of)
    if (as_of != previous_proofs['recorded_as_of']
            or rule_sha != reasoning.rule_digest(db, rules)
            or rule_sha != previous_proofs['recorded_rule_digest']
            or any(reasoning.NEGATION.search(r[6]) for r in rules)):
        raise ValueError('the existing rule scope differs from the qualified monotone run')
    old = fingerprint(db, ())
    old_turtle = set(ontology.export_turtle(db, include_derived=True).splitlines())
    db.execute(reasoning.ACTIVE_FACT % (reasoning._literal(as_of), reasoning._literal(as_of)))
    baseline_outputs = dict(proofs_by_rule(db, rules))
    qualified_old = set(previous_proofs['grounded_asserted']) | set(previous_proofs['witnesses'])
    preexisting = {row[0] for row in db.execute('SELECT fact_id FROM active_fact')}
    added = defaultdict(list)

    def append(table, key_columns, row):
        write(db, table, tuple(row.values()), columns=list(row))
        key = tuple(row[c] for c in key_columns)
        added[table, key_columns].append(key)

    source_map = {}
    for old_id, passage in sorted(passages.items()):
        row = content(passage)
        owners = {anchors[fid]['edition'] for fid, fact in facts.items() if fact['passage_id'] == old_id}
        edition, = owners
        stored, = db.execute('SELECT edition_id FROM document_section WHERE section_id=?',
                             (passage['section_id'],)).fetchone()
        if stored != edition:
            raise ValueError('D181 passage belongs to a different edition')
        hit = db.execute('SELECT * FROM src_source_passage WHERE passage_id=?', (old_id,)).fetchone()
        if hit is None:
            append('src_source_passage', ('passage_id',), row)
        else:
            # A null candidate summary carries no replacement for the existing summary.
            if row['summary'] is None:
                row['summary'] = hit['summary']
            if content(hit) != row:
                raise ValueError('D181 source passage differs from the canonical record')
        source_map[old_id] = edition

    for row in facts.values():
        append('kb_fact', ('fact_id',), content(row))
    run = identity('run-delta', as_of, rule_sha, tuple(sorted(facts)))
    append('kb_reasoning_run', ('run_id',), dict(run_id=run, as_of=as_of, rule_digest=rule_sha))

    def derive(fid, head, rule, premises, round_no):
        append('kb_fact', ('fact_id',), dict(fact_id=fid, **dict(zip(FIELDS, head)),
                                             origin='derived', run_id=run))
        append('kb_fact_trace', ('fact_id',), dict(fact_id=fid, rule_id=rule[0], version=rule[1],
                                                   run_id=run, round=round_no))
        for position, premise in enumerate(premises):
            append('kb_fact_premise', ('fact_id', 'position'),
                   dict(fact_id=fid, position=position, premise_fact_id=premise))

    closure_rows, rounds = closure(db, rules, baseline_outputs, (preexisting & qualified_old) | facts.keys(), derive)
    write(db, 'kb_reasoning_run', changes={'rounds':rounds,'derived':len(closure_rows)},
          where='run_id=?', params=(run,))
    if len(closure_rows) != 118 or rounds != 2:
        raise ValueError('new rule closures differ from the read-only qualified target')
    for fid, row in facts.items():
        hit, = mcp_records(db, 'facts', {'term':fid}, alias=OWNER)
        source = mcp_records(db, 'passage_source', {'id':hit['passage_id']}, alias=OWNER)
        if (terms(hit), hit['origin'], source['edition_id'], source['locator']) != (
                terms(row), 'asserted', anchors[fid]['edition'], anchors[fid]['locator']):
            raise ValueError('MCP readback differs from the reviewed D181 fact and source pair')
    for fid, proof in closure_rows.items():
        root, = [s for s in reasoning.explain(db, fid)['steps'] if s['depth']==0]
        if (root['origin'], root['rule']['id'], root['rule']['version'], tuple(root['premises'])) != (
                'derived', *proof['rule'], proof['premises']):
            raise ValueError('canonical explanation does not return the exact ordered proof')
    public = set(ontology.export_turtle(db, include_derived=True).splitlines())
    if not old_turtle <= public or len(public-old_turtle) != len(facts)+len(closure_rows):
        raise ValueError('the run changed an existing public triple or collapsed a new identity')
    order = ('src_source_passage', 'kb_reasoning_run', 'kb_fact', 'kb_fact_trace', 'kb_fact_premise')
    inserted = sorted(((table, keys, values) for (table, keys), values in added.items()),
                      key=lambda entry: order.index(entry[0]))
    if fingerprint(db, inserted) != old:
        raise ValueError('existing rows, index or schema changed')
    if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok' or db.execute('PRAGMA foreign_key_check').fetchone():
        raise ValueError('the unit fails SQLite validation')
    counts = Counter({t:len(k) for t, _, k in inserted})
    return dict(asserted=sorted(facts), derived=closure_rows, rules_checked=len(rules),
                source_editions=sorted(set(source_map.values())), as_of=as_of, run=run,
                rounds=rounds, new_public_triples=len(public-old_turtle),
                added_rows=counts, ontology_content_sha256=ontology.rows_digest(db))


def main():
    parser = ArgumentParser(description=__doc__)
    for name in ('checkout', 'output', *PINS):
        parser.add_argument('--'+name, type=Path, required=True)
    parser.add_argument('--commit-unit', action='store_true')
    args = parser.parse_args()
    root = args.checkout.resolve(strict=True)
    if subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip() != BASELINE:
        raise ValueError('canonical branch differs from the checked baseline')
    for name, digest in PINS.items():
        if hash_file(getattr(args, name)) != digest:
            raise ValueError(f'{name} does not match the checked input')
    inventory = json.loads(args.inventory.read_bytes())
    previous = json.loads(args.proofs.read_bytes())[OWNER]
    anchors = json.loads(args.anchors.read_bytes())
    pins = inventory['baseline']['tracked']
    pins['engineering']['sha256'] = ENGINEERING_SHA
    pins[OWNER]['sha256'] = STAGED_ONTOLOGY_SHA
    paths = {alias: verified_db(root, pin) for alias,pin in pins.items()}
    path = paths[OWNER]
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro&immutable=1',uri=True)) as db, ZipFile(args.archive) as source:
        db.row_factory = sqlite3.Row
        records_to_write = read_source_plan(root, db, source, inventory['input_groups']['D181'], anchors)
    with args.output.open('xb') as output:
        with closing(sqlite3.connect(path.as_uri()+'?mode=rw',uri=True,isolation_level=None)) as db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA temp_store=MEMORY')
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('BEGIN IMMEDIATE')
            try:
                if hash_file(path) != pins[OWNER]['sha256']:
                    raise ValueError('canonical file changed on obtaining its write lock')
                result = stage(db, *records_to_write, anchors, previous)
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
                      before_sha256=pins[OWNER]['sha256'], after_sha256=after,
                      bytes=path.stat().st_size, full_merge_complete=False)
        output.write(json_bytes(result)+b'\n')


if __name__ == '__main__':
    main()
