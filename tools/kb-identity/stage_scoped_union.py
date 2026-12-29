"""Apply only the independent reviewed SKOS provenance unit to its existing file."""
from argparse import ArgumentParser
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from in_place import row_bytes, state
from preflight import hash_file, json_bytes
from remap_review import verified_db

from collection_store import require_writer
from fact_attestations import PINNED_CITATION
from mcp_catalog import records
import ontology
from reasoning import explain, fact_id
from row_write import write
from scoped_union import PRIVATE_UNION_PREFIX, SCOPES, verify_source


def active_fact_bytes(db):
    checksum = sha256()
    for row in db.execute("SELECT * FROM kb_fact WHERE subject NOT GLOB ? ORDER BY fact_id",
                          (PRIVATE_UNION_PREFIX+'*',)):
        checksum.update(row_bytes(row)+b'\n')
    return checksum.hexdigest()


def stage(db, sources, as_of):
    """Use the caller's one transaction and the tested read entry point."""
    ontology.use_as_of(db, as_of)
    targets = [fact_id(*terms) for terms in sources[0]['projections']]
    public = ontology.export_turtle(db, include_derived=True)
    proofs = [explain(db, target) for target in targets]
    before = state(db, 'main')
    visible_facts = active_fact_bytes(db)
    if db.execute("SELECT 1 FROM kb_fact WHERE subject GLOB ?", (PRIVATE_UNION_PREFIX+'*',)).fetchone():
        raise ValueError('scoped evidence already exists and requires a fresh explicit plan')
    additions = []
    for scope, source in zip(SCOPES, sources, strict=True):
        pin = scope.pin
        if source['occurrence_id'] != scope.scope_id or source['raw_sha256'] != pin.sha256:
            raise ValueError('scoped evidence pin differs from the reviewed source')
        rows = db.execute(PINNED_CITATION, (pin.issuer,pin.title,pin.revision,pin.url,pin.locator,pin.sha256)).fetchall()
        if len(rows) != 1 or rows[0][1] != scope.edition_id:
            raise ValueError('exact source passage is unavailable')
        passage = rows[0][0]
        for terms in scope.triples():
            write(db, 'kb_fact',
                  (fact_id(*terms), *terms, 'entity', 'asserted', passage),
                  columns=('fact_id','subject','predicate','object','object_kind','origin','passage_id'))
            additions.append(fact_id(*terms))
    post = state(db, 'main')
    if (post['schema_sha256'] != before['schema_sha256']
            or {k:v for k,v in post['tables'].items() if k!='kb_fact'}
            != {k:v for k,v in before['tables'].items() if k!='kb_fact'}
            or post['tables']['kb_fact']['rows'] != before['tables']['kb_fact']['rows']+len(additions)
            or visible_facts != active_fact_bytes(db)):
        raise ValueError('staging changed existing rows or schema')
    if ontology.export_turtle(db, include_derived=True) != public or [explain(db,k) for k in targets] != proofs:
        raise ValueError('staging changed a public graph or selected proof')
    if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok' or db.execute('PRAGMA foreign_key_check').fetchone():
        raise ValueError('staging fails SQLite validation')
    db.row_factory = sqlite3.Row
    for key in targets:
        hit, = records(db, 'facts', {'term': key}, alias='ontology-engineering')
        if [item['occurrence_id'] for item in hit['scoped_source_occurrences']] != [s.scope_id for s in SCOPES]:
            raise ValueError('normal MCP reader cannot retrieve both exact occurrences')
    return {'unit':'private-skos-union-evidence','added':sorted(additions),'selected_fact_ids':targets,
            'public_turtle_sha256':sha256(public.encode()).hexdigest(),'global_merge_complete':False}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--checkout',type=Path,required=True)
    parser.add_argument('--inventory',type=Path,required=True)
    parser.add_argument('--inventory-sha256',required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--commit-unit',action='store_true',help='execute the separately authorized staging unit')
    args = parser.parse_args()
    inventory = args.inventory.read_bytes()
    if sha256(inventory).hexdigest() != args.inventory_sha256:
        raise ValueError('canonical inventory pin differs')
    root = args.checkout.resolve(strict=True)
    pins = json.loads(inventory)['baseline']['tracked']
    roles = {alias: verified_db(root, pin) for alias,pin in pins.items()}
    owner = 'ontology-engineering'
    path = roles[owner]
    if args.commit_unit:
        require_writer(path)
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
        prefixes = dict(db.execute('SELECT prefix,iri FROM kb_namespace'))
        stored_as_of, = db.execute('SELECT as_of FROM kb_reasoning_run').fetchone()
    sources = [verify_source(root/'_local/sources'/scope.pin.locator.rsplit(':',1)[0],scope,prefixes) for scope in SCOPES]
    with args.output.open('xb') as output:
        receipt = {'source_checks': sources, 'mode': 'validated-inputs', 'before_sha256': pins[owner]['sha256']}
        if args.commit_unit:
            with closing(sqlite3.connect(path.as_uri()+'?mode=rw',uri=True,isolation_level=None)) as db:
                db.execute('PRAGMA temp_store=MEMORY')
                db.execute('PRAGMA foreign_keys=ON')
                db.execute('BEGIN IMMEDIATE')
                try:
                    require_writer(path)        # again under the lock
                    if hash_file(path) != pins[owner]['sha256']:
                        raise ValueError('canonical input changed while obtaining its write lock')
                    receipt.update(stage(db,sources,stored_as_of))
                    for alias, pin in pins.items():
                        if alias != owner:
                            verified_db(root,pin)
                    db.execute('COMMIT')
                except BaseException:
                    if db.in_transaction:
                        db.execute('ROLLBACK')
                    raise
            receipt.update(mode='unit-staged',after_sha256=hash_file(path))
        output.write(json_bytes(receipt)+b'\n')


if __name__ == '__main__':
    main()
