"""Attach the exact OntoLex and PROV-O source occurrences to the reviewed proposition."""
from argparse import ArgumentParser
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess

from rdflib import URIRef

from fact_attestations import PINNED_CITATION, RDF, REVIEWED_SOURCES, iris, matches_occurrence
from mcp_catalog import records
import ontology
from preflight import hash_file, json_bytes
from rdfimport import read_graph, xml_lines
from reasoning import explain, fact_id
from relational import identity
from remap_review import verified_db
from row_write import write
from stage_nasa_definitions import INPUTS, fingerprint
from stage_d181_assertions import ENGINEERING_SHA, OWNER


BASELINE = '5168d5a1d79f05d9eef0cd04de8fe1c04fab5e40'
BEFORE = 'df05699b798106cbaf15359166cdf328c20c59001ba588fdc522bceac9414650'
FACT = 'fact-994502a97fd93aa196cf39ff'
PROV_SECTION = 'sec:OC-S021-prov-o'
PROV_PASSAGE = 'psg-af0f9c209bf943bf41817c5b'


def verified_source(root, pin):
    filename, line = pin.locator.rsplit(':', 1)
    path = root / '_local/sources' / filename
    if hash_file(path) != pin.sha256:
        raise ValueError('RDF/XML source differs from the reviewed pin')
    graph, fmt = read_graph(path)
    triple = tuple(URIRef(value) for kind,value in pin.triple if kind=='iri')
    if (fmt != 'xml' or triple not in graph or xml_lines(path).get(str(triple[0])) != int(line)
            or hash_file(path) != pin.sha256):
        raise ValueError('RDF/XML source does not contain the exact reviewed occurrence')


def stage(db):
    as_of, = db.execute('SELECT DISTINCT as_of FROM kb_reasoning_run').fetchone()
    ontology.use_as_of(db, as_of)
    old = fingerprint(db, ())
    public = ontology.export_turtle(db, include_derived=True)
    base_proof = explain(db, FACT)
    primary, = records(db, 'facts', {'term':FACT}, alias=OWNER)
    if primary['origin'] != 'asserted' or len(primary['direct_attestations']) != 1:
        raise ValueError('the selected canonical proposition differs from the reviewed assertion')
    added, passages = [], []
    prov = REVIEWED_SOURCES[1]
    edition, = db.execute('SELECT edition_id FROM document_section WHERE section_id=?', (PROV_SECTION,)).fetchone()
    if (edition != 'ed:OC-S021-prov-o' or identity('psg', PROV_SECTION, prov.locator) != PROV_PASSAGE
            or db.execute('SELECT 1 FROM src_source_passage WHERE passage_id=? OR (section_id=? AND locator=?)',
                          (PROV_PASSAGE, PROV_SECTION, prov.locator)).fetchone()):
        raise ValueError('the candidate PROV-O passage differs from the checked missing source occurrence')
    write(db, 'src_source_passage', (PROV_PASSAGE, PROV_SECTION, prov.locator),
          columns=('passage_id', 'section_id', 'locator'))

    for pin in REVIEWED_SOURCES:
        citation, = db.execute(PINNED_CITATION, (pin.issuer,pin.title,pin.revision,pin.url,pin.locator,pin.sha256))
        passage = citation[0]
        source = pin.occurrence_id()
        if db.execute('SELECT 1 FROM kb_fact WHERE subject=?', (source,)).fetchone():
            raise ValueError('source occurrence identity already exists')
        for predicate,obj in (
            ('type',RDF+'Statement'), ('subject',pin.triple[0][1]),
            ('predicate',pin.triple[1][1]), ('object',pin.triple[2][1]),
        ):
            terms = (source, RDF+predicate, obj)
            fid = fact_id(*terms)
            write(db, 'kb_fact', (fid,*terms,'entity','asserted',passage),
                  columns=('fact_id','subject','predicate','object','object_kind','origin','passage_id'))
            added.append((fid,))
        if not matches_occurrence(db,pin,passage,iris(db)):
            raise ValueError('the stored occurrence does not bind the exact source and proposition')
        passages.append(passage)

    observed, = records(db, 'facts', {'term':FACT}, alias=OWNER)
    if (observed['passage_id'] != primary['passage_id']
            or observed['inferred_support'] != primary['inferred_support']
            or {c['passage_id'] for c in observed['direct_attestations']} != set(passages)
            or len(observed['direct_attestations']) != 2
            or sum(c['primary'] for c in observed['direct_attestations']) != 1
            or explain(db,FACT) != base_proof
            or ontology.export_turtle(db, include_derived=True) != public
            or fingerprint(db, [('src_source_passage',('passage_id',),[(PROV_PASSAGE,)]),
                                ('kb_fact',('fact_id',),added)]) != old
            or db.execute('PRAGMA integrity_check').fetchone()[0]!='ok'
            or db.execute('PRAGMA foreign_key_check').fetchone()):
        raise ValueError('source occurrence staging changed an existing fact, scope, proof or public result')
    return dict(fact=FACT,attestations=observed['direct_attestations'],added=sorted(added), new_passage=PROV_PASSAGE,
                ontology_content_sha256=ontology.rows_digest(db))


def main():
    parser = ArgumentParser(description=__doc__)
    for option in ('checkout','inventory','output'):
        parser.add_argument('--'+option,type=Path,required=True)
    parser.add_argument('--commit-unit',action='store_true')
    args = parser.parse_args()
    root = args.checkout.resolve(strict=True)
    if subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip()!=BASELINE:
        raise ValueError('baseline commit differs')
    if hash_file(args.inventory)!=INPUTS['inventory']:
        raise ValueError('inventory SHA-256 differs')
    pins=json.loads(args.inventory.read_bytes())['baseline']['tracked']
    pins['engineering']['sha256']=ENGINEERING_SHA
    pins[OWNER]['sha256']=BEFORE
    path=verified_db(root,pins[OWNER])
    for pin in REVIEWED_SOURCES:
        verified_source(root,pin)
    with args.output.open('xb') as output:
        with closing(sqlite3.connect(path.as_uri()+'?mode=rw',uri=True,isolation_level=None)) as db:
            db.row_factory=sqlite3.Row
            db.execute('PRAGMA temp_store=MEMORY')
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('BEGIN IMMEDIATE')
            try:
                if hash_file(path)!=BEFORE:
                    raise ValueError('canonical input changed before the write lock')
                result=stage(db)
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
