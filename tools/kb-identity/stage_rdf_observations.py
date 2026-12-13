"""Add seven verified direct RDF observations beside the original derivations."""
from argparse import ArgumentParser
from contextlib import closing
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess

from rdflib import URIRef

from fact_attestations import RDF, RDF_DECLARATION_PINS, RDF_VOCABULARY_OUTPUT, RDF_VOCABULARY_RAW, iris
from ingestion import append_extraction, bind_passage, install, validate_layout
from mcp_catalog import records
import ontology
from passages import spans
from preflight import hash_file, json_bytes
from rdfimport import read_graph, turtle_lines
from reasoning import explain, fact_id
from relational import identity
from remap_review import verified_db
from row_write import write
from stage_nasa_definitions import INPUTS, fingerprint
from stage_d181_assertions import ENGINEERING_SHA, OWNER
from stage_skos_attestations import LANGUAGE_SHA


BASELINE = '2b4cbd9def5a9e39557d89f6c918a1abcb8cd48e'
BEFORE = '8c1eaaea971e412978a67511439f33ee4062f5cd097cb260633ba2bf63783004'
CASES_SHA = 'd2d09f425d5178af8e6affca333e97b7aca0e37dd15b192cb57e0e52af41f5ac'
EDITION = 'ed:OC-S001-rdf-syntax-ns'
SECTION = 'sec:OC-S001-rdf-syntax-ns'
SOURCE = 'OC-S001-rdf-syntax-ns.ttl'


def checked_output(source, cases):
    if hash_file(source) != RDF_VOCABULARY_RAW:
        raise ValueError('registered source bytes differ')
    graph, fmt = read_graph(source)
    locators, lines = turtle_lines(source, graph), source.read_text().splitlines()
    output, pairs = [], []
    candidates = {r['locator']:r for r in cases['verified_named_assertions']}
    if fmt!='turtle' or len(candidates)!=len(RDF_DECLARATION_PINS):
        raise ValueError('registered Turtle source or case count differs')
    for pin in RDF_DECLARATION_PINS:
        case = candidates[pin.locator]
        triple = tuple(value for kind,value in pin.triple)
        line = int(pin.locator.rsplit(':',1)[1])
        if (case['triple']!=list(triple) or case['source_edition']!=EDITION
                or tuple(URIRef(term) for term in triple) not in graph or locators[triple[0]]!=line):
            raise ValueError('the pinned declaration is absent from the exact source locator')
        output.append(f'# {pin.locator}\n{lines[line-1]}\n'+' '.join(f'<{n}>' for n in triple)+' .\n\n')
        pairs.append((pin,case))
    data = ''.join(output).encode()
    if sha256(data).hexdigest()!=RDF_VOCABULARY_OUTPUT or hash_file(source)!=RDF_VOCABULARY_RAW:
        raise ValueError('reprocessed output or source differs from pins')
    return data,pairs


def stage(db, output, pairs):
    as_of, = db.execute('SELECT DISTINCT as_of FROM kb_reasoning_run').fetchone()
    ontology.use_as_of(db,as_of)
    public = ontology.export_turtle(db,include_derived=True)
    prior_schema = set(tuple(r) for r in db.execute('SELECT type,name,tbl_name,sql FROM sqlite_schema'))
    prior = fingerprint(db, ())
    shapes = {row['locator']:row for row in spans(output,'markdown')[1]}
    if set(shapes)!={p.locator for p,_ in pairs}:
        raise ValueError('verified output does not supply exactly the seven cases')
    if db.execute('SELECT edition_id FROM document_section WHERE section_id=?',(SECTION,)).fetchone()[0]!=EDITION:
        raise ValueError('canonical section belongs to a different edition')
    install(db,ontology=True)
    validate_layout(db, ('src_ingestion_run','src_passage_ingestion'))
    expected_names = {'src_ingestion_run','src_passage_ingestion','src_ingestion_passage_section',
                      'src_ingestion_section_edition','sqlite_autoindex_src_ingestion_run_1',
                      'sqlite_autoindex_src_ingestion_run_2','sqlite_autoindex_src_ingestion_run_3',
                      'sqlite_autoindex_src_passage_ingestion_1'}
    after_schema = set(tuple(r) for r in db.execute('SELECT type,name,tbl_name,sql FROM sqlite_schema'))
    if not prior_schema<=after_schema or {r[1] for r in after_schema-prior_schema}!=expected_names:
        raise ValueError('unexpected change to the pre-existing schema')
    tool_version = hash_file(Path(__file__))
    origin = sha256(json_bytes([EDITION,RDF_VOCABULARY_RAW,RDF_VOCABULARY_OUTPUT,tool_version])).hexdigest()
    today = date.today().isoformat()
    run = append_extraction(db,origin,dict(edition_id=EDITION,text_sha256=RDF_VOCABULARY_OUTPUT,
        tool='tools/kb-identity/stage_rdf_observations.py',tool_version=tool_version,arguments='verify named RDF declarations',
        heading=None,extracted_on=today,verified_on=None,span_count=None),raw_sha256=RDF_VOCABULARY_RAW)
    verified = ontology.verify_extraction(db,output,'markdown',EDITION,on=today,ingestion_run=run)
    if verified['span_count']!=len(pairs) or verified['qualification']!='verified-output':
        raise ValueError('new source observation failed output verification')
    check_results, passes, facts, links = {}, [], [], []
    first_ordinal, = db.execute("SELECT coalesce(max(ordinal),0)+1 FROM src_source_passage WHERE section_id=?", (SECTION,)).fetchone()
    expand = iris(db)
    for pin,case in pairs:
        fid = case['fact_id']
        stored, = db.execute('SELECT * FROM kb_fact WHERE fact_id=?',(fid,)).fetchall()
        trace, = db.execute('SELECT rule_id,version,run_id FROM kb_fact_trace WHERE fact_id=?',(fid,)).fetchall()
        former, = records(db,'facts',{'term':fid},alias=OWNER)
        proof = explain(db,fid)
        if (stored['origin']!='derived' or stored['object_kind']!='entity' or stored['passage_id'] is not None
                or tuple(trace)!=tuple(case['selected_derivation']) or former['direct_attestations']
                or tuple(expand(stored[t]) for t in ('subject','predicate','object'))!=tuple(v for _,v in pin.triple)):
            raise ValueError(f'existing derivation differs from the qualification receipt: {fid}')
        span = shapes[pin.locator]['span_sha256']
        pid = identity('psg',SECTION,pin.locator,RDF_VOCABULARY_OUTPUT,span)
        write(db,'src_source_passage',(pid,SECTION,first_ordinal+shapes[pin.locator]['ordinal'],pin.locator,span),
              columns=('passage_id','section_id','ordinal','locator','span_sha256'))
        passes.append((pid,))
        bind_passage(db,pid,EDITION,run,RDF_VOCABULARY_OUTPUT,pin.locator,span,output)
        links.append((pid,run))
        for predicate,obj in (('type',RDF+'Statement'),('subject',pin.triple[0][1]),
                              ('predicate',pin.triple[1][1]),('object',pin.triple[2][1])):
            terms = (pin.occurrence_id(),RDF+predicate,obj)
            key = fact_id(*terms)
            write(db,'kb_fact',(key,*terms,'entity','asserted',pid),
                  columns=('fact_id','subject','predicate','object','object_kind','origin','passage_id'))
            facts.append((key,))
        hit, = records(db,'facts',{'term':fid},alias=OWNER)
        citation, = hit['direct_attestations']
        source = records(db,'passage_source',{'id':pid},alias=OWNER)
        if (citation['evidence_role']!='direct-source-occurrence' or citation['primary']
                or (citation['raw_sha256'],citation['sha256'],citation['run_id'],citation['passage_id'])
                !=(RDF_VOCABULARY_RAW,RDF_VOCABULARY_OUTPUT,run,pid)
                or {**hit,'direct_attestations':[]}!=former or explain(db,fid)!=proof
                or source['ingestion_outputs'][0]['qualification']!='verified-output'):
            raise ValueError('normal reader failed the exact cited occurrence or preserved proof')
        check_results[fid] = citation

    added = [('src_ingestion_run',('run_id',),[(run,)]),('src_source_passage',('passage_id',),passes),
             ('src_passage_ingestion',('passage_id','run_id'),links),('kb_fact',('fact_id',),facts)]
    without_additions = fingerprint(db,added)
    for name in ('src_ingestion_run','src_passage_ingestion'):
        if without_additions['tables'].pop(name)['rows']:
            raise ValueError('unexpected rows in new ingestion table')
    if (without_additions['tables']!=prior['tables'] or ontology.export_turtle(db,include_derived=True)!=public
            or db.execute('PRAGMA integrity_check').fetchone()[0]!='ok'
            or db.execute('PRAGMA foreign_key_check').fetchone()):
        raise ValueError('old rows, public triples, or SQLite integrity differ')
    verified.pop('file')
    return dict(results=check_results,verification=verified,ontology_content_sha256=ontology.rows_digest(db),
                additions={t:len(keys) for t,_,keys in added})


def main():
    parser = ArgumentParser(description=__doc__)
    for name in ('checkout','inventory','cases','work'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--commit-unit',action='store_true')
    args = parser.parse_args()
    root = args.checkout.resolve(strict=True)
    if (hash_file(args.inventory)!=INPUTS['inventory'] or hash_file(args.cases)!=CASES_SHA
            or subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip()!=BASELINE):
        raise ValueError('canonical baseline or pinned case input differs')
    pins = json.loads(args.inventory.read_bytes())['baseline']['tracked']
    pins[OWNER]['sha256']=BEFORE
    pins['engineering']['sha256']=ENGINEERING_SHA
    pins['controlled-language']['sha256']=LANGUAGE_SHA
    paths = {alias:verified_db(root,pin) for alias,pin in pins.items()}
    case = json.loads(args.cases.read_bytes())
    data,pairs = checked_output(root/'_local/sources'/SOURCE,case)
    args.work.mkdir()
    output = args.work/'verified-rdf-declarations.md'
    output.write_bytes(data)
    path = paths[OWNER]
    with closing(sqlite3.connect(path.as_uri()+'?mode=rw',uri=True,isolation_level=None)) as db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA temp_store=MEMORY')
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('BEGIN IMMEDIATE')
        try:
            if hash_file(path)!=BEFORE:
                raise ValueError('baseline changed before write lock')
            result = stage(db,output,pairs)
            for alias,pin in pins.items():
                if alias!=OWNER:
                    verified_db(root,pin)
            db.execute('COMMIT' if args.commit_unit else 'ROLLBACK')
        except BaseException:
            if db.in_transaction:
                db.execute('ROLLBACK')
            raise
    after = hash_file(path)
    if not args.commit_unit and after!=BEFORE:
        raise ValueError('rollback changed canonical bytes')
    result.update(mode='unit-staged' if args.commit_unit else 'rolled-back',sha256=after,bytes=path.stat().st_size)
    (args.work/'receipt.json').write_bytes(json_bytes(result)+b'\n')


if __name__=='__main__':
    main()
