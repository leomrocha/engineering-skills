"""Register the exact published LIME prefix once in the canonical Controlled Language KB."""
from argparse import ArgumentParser
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess

from rdflib import Literal, URIRef

from mcp_catalog import records
import ontology
from preflight import hash_file, json_bytes
from rdfimport import read_graph
from remap_review import verified_db
from row_write import write
from stage_d181_assertions import ENGINEERING_SHA
from stage_nasa_definitions import INPUTS, fingerprint


BASELINE = 'a87b8d9080038bc4ddbefbad3af3812bf310d20c'
OWNER = 'controlled-language'
ONTOLOGY_SHA = 'd711af1d073a88cca056494eebe22c674ad5c5ee3f8a2b91baaf31428e234e42'
SOURCE_SHA = '7c125d63a7c6539003ff53fc530b57e4711369bb19c4a58acd42b7212a2192ad'
EDITION = 'ed:CL-2-LEX-ONTOLEX-LIME'
PREFIX = 'lime'
NAMESPACE = 'http://www.w3.org/ns/lemon/lime#'
FACT = 'fact-79c9827a849e5e9d38b47fb5'


def verify_source(source):
    if hash_file(source)!=SOURCE_SHA:
        raise ValueError('LIME source differs from the exact edition bytes')
    graph, fmt = read_graph(source)
    vocab = URIRef(NAMESPACE.removesuffix('#'))
    predicates = tuple(URIRef('http://purl.org/vocab/vann/'+n)
                       for n in ('preferredNamespacePrefix','preferredNamespaceUri'))
    values = [list(graph.objects(vocab, prop)) for prop in predicates]
    if (fmt!='xml' or [list(map(str,v)) for v in values] != [[PREFIX],[NAMESPACE]]
            or any(not isinstance(v[0], Literal) for v in values) or hash_file(source)!=SOURCE_SHA):
        raise ValueError('the source does not uniquely declare the expected prefix and namespace')


def stage(db, queries):
    as_of, = db.execute('SELECT DISTINCT as_of FROM kb_reasoning_run').fetchone()
    ontology.use_as_of(db, as_of)
    pinned, = db.execute('SELECT text_sha256 FROM src_extraction_record WHERE edition_id=? AND tool=? '
                         'AND arguments=? AND verified_on IS NOT NULL',
                         (EDITION,'kb/passages.py','cut --format rdf')).fetchone()
    if pinned!=SOURCE_SHA or db.execute('SELECT 1 FROM kb_namespace WHERE prefix=? OR iri=?',
                                        (PREFIX,NAMESPACE)).fetchone():
        raise ValueError('the exact baseline LIME edition or missing-prefix condition differs')
    fingerprint_before = fingerprint(db, ())
    public = ontology.export_turtle(db,include_derived=True)
    facts = records(db,'facts',{'term':FACT},alias=OWNER)
    hit, = facts
    citation = records(db,'passage_source',{'id':hit['passage_id']},alias=OWNER)
    if (hit['origin'],citation['edition_id'],citation['locator'])!=('asserted',EDITION,'lime.owl:136'):
        raise ValueError('the existing LIME competency evidence points to a different source')
    before = ontology.competency(db,queries)
    write(db,'kb_namespace',(PREFIX,NAMESPACE))

    after = ontology.competency(db,queries)
    passed_before = {r['id'] for r in before if r['status']=='PASS'}
    passed_after = {r['id'] for r in after if r['status']=='PASS'}
    changes = [(a,b) for a,b in zip(before,after,strict=True) if a!=b]
    if (len(after)!=22 or len(passed_before)!=6 or len(passed_after)!=12
            or not passed_before < passed_after or len(changes)!=6
            or any(a['id']!=b['id'] or a['status']!='FAIL' or b['status']!='PASS' for a,b in changes)):
        raise ValueError(f'LIME outcomes {len(passed_before)} to {len(passed_after)}, changed statuses '+
                         str([(a['id'],a['status'],b['status']) for a,b in changes]))
    new_public = set(ontology.export_turtle(db,include_derived=True).splitlines())
    if new_public-set(public.splitlines()) != {f'@prefix {PREFIX}: <{NAMESPACE}> .'} or not set(public.splitlines())<=new_public:
        raise ValueError('the prefix addition changed another public triple')
    if (records(db,'facts',{'term':FACT},alias=OWNER)!=facts
            or records(db,'passage_source',{'id':hit['passage_id']},alias=OWNER)!=citation
            or fingerprint(db,[('kb_namespace',('prefix',),[(PREFIX,)])])!=fingerprint_before
            or db.execute('PRAGMA integrity_check').fetchone()[0]!='ok'
            or db.execute('PRAGMA foreign_key_check').fetchone()):
        raise ValueError('existing rows, indexes or the source citation changed')
    return dict(before=Counter(r['status'] for r in before), after=Counter(r['status'] for r in after),
                changed_questions=sorted(passed_after-passed_before), citation=hit['passage_id'],
                ontology_content_sha256=ontology.rows_digest(db))


def main():
    parser=ArgumentParser(description=__doc__)
    for name in ('checkout','inventory','output'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--commit-unit',action='store_true')
    args=parser.parse_args()
    root=args.checkout.resolve(strict=True)
    if (hash_file(args.inventory)!=INPUTS['inventory']
            or subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip()!=BASELINE):
        raise ValueError('unverified canonical branch or inventory')
    pins=json.loads(args.inventory.read_bytes())['baseline']['tracked']
    pins['engineering']['sha256']=ENGINEERING_SHA
    pins['ontology-engineering']['sha256']=ONTOLOGY_SHA
    paths={alias:verified_db(root,pin) for alias,pin in pins.items()}
    path=paths[OWNER]
    verify_source(root/'_local/sources/controlled-language/lime.owl')
    queries=root/'tests/controlled-language/controlled_language_competency_queries.sql'
    with args.output.open('xb') as output:
        with closing(sqlite3.connect(path.as_uri()+'?mode=rw',uri=True,isolation_level=None)) as db:
            db.row_factory=sqlite3.Row
            db.execute('PRAGMA temp_store=MEMORY')
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('BEGIN IMMEDIATE')
            try:
                if hash_file(path)!=pins[OWNER]['sha256']:
                    raise ValueError('canonical input changed while taking the lock')
                result=stage(db,queries)
                for alias,pin in pins.items():
                    if alias!=OWNER:
                        verified_db(root,pin)
                db.execute('COMMIT' if args.commit_unit else 'ROLLBACK')
            except BaseException:
                if db.in_transaction:
                    db.execute('ROLLBACK')
                raise
        after=hash_file(path)
        if not args.commit_unit and after!=pins[OWNER]['sha256']:
            raise ValueError('rollback changed canonical bytes')
        output.write(json_bytes(dict(**result,mode='unit-staged' if args.commit_unit else 'rolled-back',
                                    after_sha256=after,bytes=path.stat().st_size))+b'\n')


if __name__=='__main__':
    main()
