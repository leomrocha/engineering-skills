"""Attach both exact named SKOS source occurrences without adding a domain assertion."""
from argparse import ArgumentParser
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess

from rdflib import Literal, URIRef

from fact_attestations import (
    PINNED_CITATION, RDF, SKOS_LOCATORS, SKOS_SOURCES, XSD_STRING, iris, matches_occurrence,
    object_term, reviewed_skos_pins,
)
from mcp_catalog import records
import ontology
from preflight import hash_file, json_bytes
from rdfimport import read_graph, xml_lines
from reasoning import fact_id
from remap_review import verified_db
from row_write import write
from stage_d181_assertions import ENGINEERING_SHA, OWNER
from stage_nasa_definitions import INPUTS, fingerprint


BASELINE = '1e09d1dd95d05565a96725e54efc8b17ee4c9f91'
BEFORE = 'd711af1d073a88cca056494eebe22c674ad5c5ee3f8a2b91baaf31428e234e42'
LANGUAGE_SHA = 'fbee7b4917ba07d905e80dcdc4b5bdcb6245a62163e15b2667304fa4a50aa41f'
CASES_SHA = 'e8010f7bb59051ec7edb5dd7b79139391ccdb4672a3ef9ce436390d8dac1c0a7'


def source_graphs(root):
    graphs = {}
    for _, filename, sha in SKOS_SOURCES:
        path = root/'_local/sources'/filename
        if hash_file(path)!=sha:
            raise ValueError('exact source artifact differs')
        graph, fmt = read_graph(path)
        if fmt!='xml' or hash_file(path)!=sha:
            raise ValueError('exact RDF/XML artifact changed or has a different format')
        graphs[filename] = (graph, xml_lines(path))
    return graphs


def verified_occurrence(graphs, pin):
    filename, number = pin.locator.rsplit(':',1)
    graph, locators = graphs[filename]
    subject, predicate, obj = pin.triple
    if obj[0]=='iri':
        rdf_object = URIRef(obj[1])
    else:
        _, lexical, datatype, language = obj
        # RDF 1.1 Concepts §3.3 defines a simple literal as syntax for xsd:string.
        # rdflib can keep that syntax distinction. Keep lexical content exact.
        rdf_object = Literal(lexical, datatype=URIRef(datatype) if not language else None,
                             lang=language, normalize=False)
    pattern = (URIRef(subject[1]),URIRef(predicate[1]),rdf_object)
    simple = (obj[0]=='literal' and obj[2]==XSD_STRING and obj[3] is None
              and (*pattern[:2], Literal(obj[1],normalize=False)) in graph)
    return locators.get(subject[1])==int(number) and (pattern in graph or simple)


def stage(db, cases, graphs):
    as_of, = db.execute('SELECT DISTINCT as_of FROM kb_reasoning_run').fetchone()
    ontology.use_as_of(db, as_of)
    expand = iris(db)
    before = fingerprint(db, ())
    public = ontology.export_turtle(db, include_derived=True)
    added, seen, proofs = [], set(), {}
    for fid, case in sorted(cases.items()):
        fact = db.execute('SELECT * FROM kb_fact WHERE fact_id=?',(fid,)).fetchone()
        triple = (('iri',expand(fact['subject'])),('iri',expand(fact['predicate'])),
                  object_term(fact['object'],fact['object_kind'],fact['datatype'],fact['language'],expand))
        if fact['origin']!='asserted' or (fact['valid_from'],fact['valid_until'])!=(None,None) or triple in seen:
            raise ValueError(f'canonical typed assertion or scope differs: {fid}')
        seen.add(triple)
        indexed = reviewed_skos_pins(triple,OWNER)
        reviewed = [case[role] for role in ('primary','secondary')]
        proofs[fid] = []
        for pin, review in zip(indexed,reviewed,strict=True):
            if (pin.locator!=review['pin_fields']['locator'] or pin.occurrence_id()!=review['occurrence_id']
                    or not verified_occurrence(graphs,pin)):
                raise ValueError(f'RDF source does not reproduce the reviewed typed occurrence: {fid}')
            result, = db.execute(PINNED_CITATION,
                                 (pin.issuer,pin.title,pin.revision,pin.url,pin.locator,pin.sha256))
            pid = result[0]
            if pid!=review['source_passage_id'] or (not proofs[fid] and pid!=fact['passage_id']):
                raise ValueError(f'exact canonical passage or established primary differs: {fid}')
            node = pin.occurrence_id()
            if db.execute('SELECT 1 FROM kb_fact WHERE subject=?',(node,)).fetchone():
                raise ValueError('reviewed occurrence already exists')
            components = (
                ('type',RDF+'Statement','entity',None,None),
                ('subject',fact['subject'],'entity',None,None),
                ('predicate',fact['predicate'],'entity',None,None),
                ('object',fact['object'],fact['object_kind'],fact['datatype'],fact['language']),
            )
            for predicate,value,kind,datatype,language in components:
                terms = (node,RDF+predicate,value,kind,datatype,language)
                private = fact_id(*terms)
                write(db,'kb_fact',(private,*terms,'asserted',pid),
                      columns=('fact_id','subject','predicate','object','object_kind','datatype','language',
                               'origin','passage_id'))
                added.append((private,))
            if not matches_occurrence(db,pin,pid,expand):
                raise ValueError('stored occurrence does not match the exact proposition and edition')
            proofs[fid].append({'passage_id':pid,'edition_id':result[1],'locator':pin.locator})

    for fid, proof in proofs.items():
        result, = records(db,'facts',{'term':fid},alias=OWNER)
        actual = result['direct_attestations']
        if (result['origin']!='asserted' or result['passage_id']!=proof[0]['passage_id']
                or result['inferred_support'] or len(actual)!=2
                or [a['primary'] for a in actual]!=[True,False]
                or [{k:a[k] for k in ('passage_id','edition_id','locator')} for a in actual]!=proof):
            raise ValueError(f'normal reader does not return both direct occurrences: {fid}')
    if (len(added)!=1448 or before!=fingerprint(db,[('kb_fact',('fact_id',),added)])
            or ontology.export_turtle(db, include_derived=True)!=public
            or db.execute('PRAGMA integrity_check').fetchone()[0]!='ok'
            or db.execute('PRAGMA foreign_key_check').fetchone()):
        raise ValueError('SKOS citation additions changed an existing row, proof or public result')
    return dict(updated_assertions=proofs, added=len(added), public_triples_added=0,
                ontology_content_sha256=ontology.rows_digest(db))


def main():
    parser = ArgumentParser(description=__doc__)
    for name in ('checkout','inventory','cases','output'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--commit-unit',action='store_true')
    args=parser.parse_args()
    root=args.checkout.resolve(strict=True)
    if (hash_file(args.inventory)!=INPUTS['inventory'] or hash_file(args.cases)!=CASES_SHA
            or subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip()!=BASELINE):
        raise ValueError('the archive decision or canonical baseline differs')
    pins=json.loads(args.inventory.read_bytes())['baseline']['tracked']
    pins[OWNER]['sha256']=BEFORE
    pins['engineering']['sha256']=ENGINEERING_SHA
    pins['controlled-language']['sha256']=LANGUAGE_SHA
    paths={alias:verified_db(root,pin) for alias,pin in pins.items()}
    cases={fid:row for fid,row in json.loads(args.cases.read_bytes()).items()
           if row['status']=='verified-exact-two-sources'
           and row['primary']['pin_fields']['title']==SKOS_SOURCES[0][0]}
    if len(cases)!=len(SKOS_LOCATORS) or len(cases)!=181:
        raise ValueError('candidate SKOS case count differs from the pin index')
    graphs=source_graphs(root)
    path=paths[OWNER]
    with args.output.open('xb') as output:
        with closing(sqlite3.connect(path.as_uri()+'?mode=rw',uri=True,isolation_level=None)) as db:
            db.row_factory=sqlite3.Row
            db.execute('PRAGMA temp_store=MEMORY')
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('BEGIN IMMEDIATE')
            try:
                if hash_file(path)!=BEFORE:
                    raise ValueError('canonical file changed before the write lock')
                result=stage(db,cases,graphs)
                for alias,pin in pins.items():
                    if alias!=OWNER:
                        verified_db(root,pin)
                db.execute('COMMIT' if args.commit_unit else 'ROLLBACK')
            except BaseException:
                if db.in_transaction:
                    db.execute('ROLLBACK')
                raise
        after=hash_file(path)
        if not args.commit_unit and after!=BEFORE:
            raise ValueError('rollback changed canonical bytes')
        output.write(json_bytes(dict(**result,mode='unit-staged' if args.commit_unit else 'rolled-back',
                                    after_sha256=after,bytes=path.stat().st_size))+b'\n')


if __name__=='__main__':
    main()
