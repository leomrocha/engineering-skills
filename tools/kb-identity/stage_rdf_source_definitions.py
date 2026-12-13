"""Retain exact RDF vocabulary definitions in the existing source statement layer."""
from argparse import ArgumentParser, Namespace
from contextlib import closing
import csv
import json
from pathlib import Path
import sqlite3
import subprocess
from zipfile import ZipFile

from catalog import query
from fact_attestations import RDF_VOCABULARY_RAW, iris
from in_place import state
from mcp_catalog import records as retrieve
import ontology
from preflight import hash_file, json_bytes
from rdfimport import Parsed
from relational import identity
from remap_review import records, verified_db
from row_write import write
from stage_nasa_definitions import INPUTS
from stage_publisher_sources import BASELINE, ONTOLOGY
from stage_skos_attestations import LANGUAGE_SHA


ENGINEERING = '776fb2223fc1e7d1f79b36bda18f32d370f53697ec50b851cab39d013290ec64'
LEDGER_SHA = 'edc477949731fe831a708e2864ca1cd482c05cb73b86da959044575a0fed4d00'
FILES = {'ed:OC-S001-rdf-syntax-ns':'OC-S001-rdf-syntax-ns.ttl', 'ed:OC-S005-rdfs':'OC-S005-rdfs.ttl'}
OWNER = 'ontology-engineering'


def verified_definitions(archive, inventory, db, root, ledger):
    def index(group, table, key):
        return {r[key]:r for r in records(archive, group, table)}

    from merge_membership import audit_sha
    with ledger.open() as stream:
        selected = {row['stable_key_digest_96bit'] for row in csv.DictReader(stream,delimiter='\t')
                    if row['groups']=='D181' and row['table']=='kb_meaning' and row['status']=='new'}
    group = {r['table']:r for r in inventory['input_groups']['D181']['tables']}
    extracts = index(group,'src_source_passage','passage_id')
    sections = index(group,'document_section','section_id')
    forms = index(group,'kb_lexical_form','form_id')
    registry = {r['id']:r for r in map(json.loads,(root/'kb/ontology-engineering/sources.jsonl').read_text().splitlines())}
    sources = {}
    for edition,filename in FILES.items():
        raw = root/'_local/sources'/filename
        pin = registry[edition.removeprefix('ed:')]['sha256']
        if hash_file(raw)!=pin or (edition=='ed:OC-S001-rdf-syntax-ns' and pin!=RDF_VOCABULARY_RAW):
            raise ValueError('exact RDF document does not match its registered digest')
        sources[edition] = (Parsed(raw),pin)

    expand = iris(db)
    targets = {}
    for meaning in records(archive,group,'kb_meaning'):
        mid = meaning['meaning_id']
        if audit_sha([mid])[:24] not in selected:
            continue
        passage = extracts[meaning['passage_id']]
        edition = sections[passage['section_id']]['edition_id']
        if edition not in FILES:
            continue
        parsed, raw_digest = sources[edition]
        iri = expand(meaning['entity_id'])
        locator = f'{parsed.name}:{parsed.lines[iri]}'
        if (parsed.definitions[iri][0]!=meaning['definition'] or passage['locator']!=locator
                or meaning['authority']!='domain_passage' or meaning['definition_kind']!='textual'
                or meaning['domain_id']!=OWNER or meaning['valid_from'] or meaning['valid_until']):
            raise ValueError('archive wording, source, authority or original date differs')
        targets[mid] = (meaning,iri,edition,locator,raw_digest,parsed)
    result = []
    links = list(records(archive,group,'kb_meaning_form'))
    for mid,(meaning,iri,edition,locator,raw_digest,parsed) in sorted(targets.items()):
        archived_links = [r for r in links if r['meaning_id']==mid]
        label_rows = [(forms[r['form_id']]['written_form'], forms[r['form_id']]['language']) for r in archived_links]
        if any(label not in parsed.labels[iri] or r['passage_id']!=meaning['passage_id']
               for label,r in zip(label_rows,archived_links,strict=True)):
            raise ValueError('stored lexical link lacks the exact publisher label')
        result.append(dict(id=mid,term=meaning['entity_id'],iri=iri,text=meaning['definition'],edition=edition,
                           locator=locator,raw_digest=raw_digest,passage_id=meaning['passage_id'],
                           labels=label_rows,legacy_forms=[(r['form_id'],r['form_type']) for r in archived_links]))
    if len(result)!=11 or sum(len(r['labels']) for r in result)!=11:
        raise ValueError('reviewed definition or lexical link count differs')
    return result


def snapshot(db):
    saved = db.row_factory
    db.row_factory = None
    try:
        return state(db,'main')
    finally:
        db.row_factory = saved


def apply(db,data):
    as_of, = db.execute('SELECT DISTINCT as_of FROM kb_reasoning_run').fetchone()
    ontology.use_as_of(db,as_of)
    graph = ontology.export_turtle(db,include_derived=True)
    before = snapshot(db)
    old = {}
    for source in data:
        pid, sid, edition = (source[k] for k in ('passage_id','id','edition'))
        locator = source['locator']
        span, = db.execute('SELECT p.*,s.edition_id FROM src_source_passage p '
                           'JOIN document_section s USING(section_id) WHERE p.passage_id=?',(pid,)).fetchall()
        if span['statement_id'] is not None or span['edition_id']!=edition or span['locator']!=locator:
            raise ValueError('statement link would displace a previous source relationship')
        old[pid] = span['_last_updated_at']
        section = identity('sec',edition,locator)
        write(db,'document_section',(section,edition,locator))
        write(db,'source_statement',(sid,section,'definition',source['text'],
                f"W3C vocabulary description for {source['iri']}",
                'Publisher vocabulary wording. No local OWL kind, axiom, or change to the selected meaning.',
                'active','Verified registered source SHA-256 '+source['raw_digest'],None))
        for label,language in sorted({*source['labels'],(source['term'],'zxx'),(source['iri'],'zxx')}):
            write(db,'term_alias',(label,language,sid,section))
        write(db,'src_source_passage',changes={'statement_id':sid},where='passage_id=?',params=(pid,))
        hit, = retrieve(db,'statements',{'term':source['term']},alias=OWNER)
        citation = retrieve(db,'passage_source',{'id':pid},alias=OWNER)
        result, = query(db,Namespace(term=source['term'],method='exact',kind='definition',
                                    subject=None,discipline=None,publisher=None,edition=edition,source=None,
                                    publication_type=None,latest=False,as_of=None,scope=None,applicability=None))
        if (hit['statement_id'],hit['statement_kind'],hit['statement_text'],hit['locator'],
                citation['statement_id'],result['statement_id'])!=(sid,'definition',source['text'],locator,sid,sid):
            raise ValueError('normal statement or definition lookup disagrees with the reviewed source')

    db.execute('SAVEPOINT check_old_rows')
    try:
        for source in data:
            pid,sid = source['passage_id'],source['id']
            db.execute('UPDATE src_source_passage SET statement_id=NULL,_last_updated_at=? WHERE passage_id=?',
                       (old[pid],pid))
            db.execute('DELETE FROM term_alias WHERE statement_id=?',(sid,))
            db.execute('DELETE FROM source_statement WHERE statement_id=?',(sid,))
            db.execute('DELETE FROM document_section WHERE section_id=?',(identity('sec',source['edition'],source['locator']),))
        if before!=snapshot(db):
            raise ValueError('unreviewed collateral row or schema change')
    finally:
        db.execute('ROLLBACK TO check_old_rows')
        db.execute('RELEASE check_old_rows')

    if (graph!=ontology.export_turtle(db,include_derived=True)
            or db.execute('PRAGMA integrity_check').fetchone()[0]!='ok'
            or db.execute('PRAGMA foreign_key_check').fetchone()):
        raise ValueError('the public domain graph or SQLite integrity differs')
    return dict(definitions=[{k:r[k] for k in r if k!='text'} for r in data],
                ontology_content_sha256=ontology.rows_digest(db))


def main():
    parser = ArgumentParser(description=__doc__)
    for name in ('checkout','inventory','archive','ledger','output'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--commit-unit',action='store_true')
    args=parser.parse_args()
    root=args.checkout.resolve(strict=True)
    required={'inventory':INPUTS['inventory'],'archive':INPUTS['archive'],'ledger':LEDGER_SHA}
    if (any(hash_file(getattr(args,k))!=digest for k,digest in required.items())
            or subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip()!=BASELINE):
        raise ValueError('branch or retained source inputs differ')
    inventory=json.loads(args.inventory.read_bytes())
    pins=inventory['baseline']['tracked']
    for alias,digest in {OWNER:ONTOLOGY,'engineering':ENGINEERING,'controlled-language':LANGUAGE_SHA}.items():
        pins[alias]['sha256']=digest
    paths={alias:verified_db(root,pin) for alias,pin in pins.items()}
    path=paths[OWNER]
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro&immutable=1',uri=True)) as db, ZipFile(args.archive) as archive:
        db.row_factory=sqlite3.Row
        data=verified_definitions(archive,inventory,db,root,args.ledger)
    with args.output.open('xb') as output, closing(sqlite3.connect(path.as_uri()+'?mode=rw',uri=True,isolation_level=None)) as db:
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA temp_store=MEMORY')
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('BEGIN IMMEDIATE')
        try:
            if hash_file(path)!=ONTOLOGY:
                raise ValueError('canonical file changed before the write lock')
            result=apply(db,data)
            for alias,pin in pins.items():
                if alias!=OWNER:verified_db(root,pin)
            db.execute('COMMIT' if args.commit_unit else 'ROLLBACK')
        except BaseException:
            if db.in_transaction:db.execute('ROLLBACK')
            raise
        digest=hash_file(path)
        if not args.commit_unit and digest!=ONTOLOGY:
            raise ValueError('rollback changed canonical bytes')
        result.update(mode='unit-staged' if args.commit_unit else 'rolled-back',sha256=digest,bytes=path.stat().st_size)
        output.write(json_bytes(result)+b'\n')


if __name__=='__main__':
    main()
