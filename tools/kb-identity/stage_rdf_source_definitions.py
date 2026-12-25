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
from relational import allow_empty_kinds, identity
from remap_review import records, verified_db
from row_write import write
from stage_nasa_definitions import INPUTS
from stage_publisher_sources import BASELINE, ONTOLOGY
from stage_skos_attestations import LANGUAGE_SHA


ENGINEERING = '776fb2223fc1e7d1f79b36bda18f32d370f53697ec50b851cab39d013290ec64'
LEDGER_SHA = 'edc477949731fe831a708e2864ca1cd482c05cb73b86da959044575a0fed4d00'
RDF_FILES = {'ed:OC-S001-rdf-syntax-ns':'OC-S001-rdf-syntax-ns.ttl', 'ed:OC-S005-rdfs':'OC-S005-rdfs.ttl'}
SHACL_FILES = {'ed:OC-S016-shacl':'OC-S016-shacl.ttl'}
SHACL_BASELINE = '9c6e4533c5df0205c6e3b0c748238a3446b9e2e1'
SHACL_ONTOLOGY = '4ae042d08ab7464f0ebcb7f331cfd238cd0072a27adbaf43cedcab8d7bdb840b'
OWNER = 'ontology-engineering'
LIMITS = 'Publisher vocabulary wording. No local OWL kind, axiom, or change to the selected meaning.'


def verified_definitions(archive, inventory, db, root, ledger, files):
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
    for edition,filename in files.items():
        raw = root/'_local/sources'/filename
        pin = registry[edition.removeprefix('ed:')]['sha256']
        if hash_file(raw)!=pin or (edition=='ed:OC-S001-rdf-syntax-ns' and pin!=RDF_VOCABULARY_RAW):
            raise ValueError('exact RDF document does not match its registered digest')
        sources[edition] = (Parsed(raw),pin)

    expand = iris(db)
    targets = {}
    triple_rule = None
    for meaning in records(archive,group,'kb_meaning'):
        mid = meaning['meaning_id']
        if audit_sha([mid])[:24] not in selected:
            continue
        passage = extracts[meaning['passage_id']]
        edition = sections[passage['section_id']]['edition_id']
        if edition not in files:
            continue
        parsed, raw_digest = sources[edition]
        iri = expand(meaning['entity_id'])
        locator = f'{parsed.name}:{parsed.lines[iri]}'
        if edition in SHACL_FILES and not meaning['definition']:
            if (meaning['meaning_id'],meaning['entity_id'])!=('mean-e0818e4a5a174910a3ebd195','sh:TripleRule'):
                raise ValueError('unexpected label-only SHACL record')
            triple_rule=(meaning,iri,locator,parsed)
            continue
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
                           statement_kind='definition',limits=LIMITS,labels=label_rows,legacy_forms=[(r['form_id'],r['form_type']) for r in archived_links]))
    expected = 3 if files==SHACL_FILES else 11
    if len(result)!=expected or sum(len(r['labels']) for r in result)!=expected:
        raise ValueError('reviewed definition or lexical link count differs')
    alternate = None
    if triple_rule:
        candidate,iri,locator,parsed = triple_rule
        link, = [r for r in links if r['meaning_id']==candidate['meaning_id']]
        form = forms[link['form_id']]
        label = (form['written_form'],form['language'])
        chosen, = db.execute("SELECT meaning_id,definition,passage_id FROM kb_meaning WHERE entity_id='sh:TripleRule' "
                             "AND valid_from IS NULL AND valid_until IS NULL").fetchall()
        if (label not in parsed.labels[iri] or not chosen['definition'] or chosen['passage_id']!=candidate['passage_id']
                or chosen['passage_id']!=link['passage_id'] or extracts[link['passage_id']]['locator']!=locator
                or db.execute('SELECT 1 FROM kb_lexical_form WHERE form_id=?',(form['form_id'],)).fetchone()
                or not db.execute("SELECT 1 FROM kb_meaning_form m JOIN kb_lexical_form f USING(form_id) WHERE "
                                  "m.meaning_id=? AND m.form_type='canonical' AND f.language=?",
                                  (chosen['meaning_id'],label[1])).fetchone()):
            raise ValueError('the exact source label cannot attach to the existing defined meaning')
        from stage_nasa_definitions import content
        alternate = dict(iri=iri,meaning_id=chosen['meaning_id'],legacy_meaning_id=candidate['meaning_id'],
                         passage_id=chosen['passage_id'],form=content(form))
    return result,alternate


def snapshot(db):
    saved = db.row_factory
    db.row_factory = None
    try:
        return state(db,'main')
    finally:
        db.row_factory = saved


def apply(db,data,alternate):
    """Store the statement of each record of data. An absent statement_kind or limits stays empty, and the lists
    statement_kind_not_stated and limits_not_stated of the result name the statements."""
    allow_empty_kinds(db)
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
        kind = source.get('statement_kind')
        limits = source.get('limits') or ''
        write(db,'source_statement',(sid,section,kind,source['text'],
                f"W3C vocabulary description for {source['iri']}",
                limits,
                'active','Verified registered source SHA-256 '+source['raw_digest'],None))
        for label,language in sorted({*source['labels'],(source['term'],'zxx'),(source['iri'],'zxx')}):
            write(db,'term_alias',(label,language,sid,section))
        write(db,'src_source_passage',changes={'statement_id':sid},where='passage_id=?',params=(pid,))
        hit, = [r for r in retrieve(db,'statements',{'term':source['term'],'limit':100},alias=OWNER)
                if r['statement_id']==sid]
        citation = retrieve(db,'passage_source',{'id':pid},alias=OWNER)
        result, = query(db,Namespace(term=sid,method='exact',kind=kind,
                                    subject=None,discipline=None,publisher=None,edition=edition,source=None,
                                    publication_type=None,latest=False,as_of=None,scope=None,applicability=None))
        if (hit['statement_id'],hit['statement_kind'],hit['statement_text'],hit['locator'],
                citation['statement_id'],result['statement_id'])!=(sid,kind,source['text'],locator,sid,sid):
            raise ValueError('normal statement or definition lookup disagrees with the reviewed source')

    if alternate:
        form=alternate['form']
        write(db,'kb_lexical_form',tuple(form.values()),columns=list(form))
        write(db,'kb_meaning_form',(alternate['meaning_id'],form['form_id'],'synonym',alternate['passage_id']))
        label,=db.execute("SELECT label FROM entity_label WHERE meaning_id=? AND form_type='synonym' "
                          "AND label=? AND language=?",(alternate['meaning_id'],form['written_form'],form['language'])).fetchone()
        if label!=form['written_form']:
            raise ValueError('the normal ontology reader cannot retrieve the verified lexical form')

    db.execute('SAVEPOINT check_old_rows')
    try:
        if alternate:
            db.execute("DELETE FROM kb_meaning_form WHERE meaning_id=? AND form_id=? AND form_type='synonym'",
                       (alternate['meaning_id'],alternate['form']['form_id']))
            db.execute('DELETE FROM kb_lexical_form WHERE form_id=?',(alternate['form']['form_id'],))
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

    new_graph = set(ontology.export_turtle(db,include_derived=True).splitlines())
    original = set(graph.splitlines())
    expected = set()
    if alternate:
        literal = ontology._lit(alternate['form']['written_form'],language=alternate['form']['language'])
        expected.add(f"<{alternate['iri']}> skos:altLabel {literal} .")
    if (not original<=new_graph or new_graph-original!=expected
            or db.execute('PRAGMA integrity_check').fetchone()[0]!='ok'
            or db.execute('PRAGMA foreign_key_check').fetchone()):
        raise ValueError('the public domain graph or SQLite integrity differs')
    absent = {key+'_not_stated':[r['id'] for r in data if not r.get(key)] for key in ('statement_kind','limits')}
    return dict(definitions=[{k:r[k] for k in r if k!='text'} for r in data],alternate=alternate,
                **{key:ids for key,ids in absent.items() if ids},
                ontology_content_sha256=ontology.rows_digest(db))


def main():
    parser = ArgumentParser(description=__doc__)
    for name in ('checkout','inventory','archive','ledger','output'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--batch',choices=('rdf','shacl'),default='rdf')
    parser.add_argument('--commit-unit',action='store_true')
    args=parser.parse_args()
    root=args.checkout.resolve(strict=True)
    baseline,before,files = (BASELINE,ONTOLOGY,RDF_FILES) if args.batch=='rdf' else (SHACL_BASELINE,SHACL_ONTOLOGY,SHACL_FILES)
    required={'inventory':INPUTS['inventory'],'archive':INPUTS['archive'],'ledger':LEDGER_SHA}
    if (any(hash_file(getattr(args,k))!=digest for k,digest in required.items())
            or subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip()!=baseline):
        raise ValueError('branch or retained source inputs differ')
    inventory=json.loads(args.inventory.read_bytes())
    pins=inventory['baseline']['tracked']
    for alias,digest in {OWNER:before,'engineering':ENGINEERING,'controlled-language':LANGUAGE_SHA}.items():
        pins[alias]['sha256']=digest
    paths={alias:verified_db(root,pin) for alias,pin in pins.items()}
    path=paths[OWNER]
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro&immutable=1',uri=True)) as db, ZipFile(args.archive) as archive:
        db.row_factory=sqlite3.Row
        data=verified_definitions(archive,inventory,db,root,args.ledger,files)
    with args.output.open('xb') as output, closing(sqlite3.connect(path.as_uri()+'?mode=rw',uri=True,isolation_level=None)) as db:
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA temp_store=MEMORY')
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('BEGIN IMMEDIATE')
        try:
            if hash_file(path)!=before:
                raise ValueError('canonical file changed before the write lock')
            result=apply(db,*data)
            for alias,pin in pins.items():
                if alias!=OWNER:verified_db(root,pin)
            db.execute('COMMIT' if args.commit_unit else 'ROLLBACK')
        except BaseException:
            if db.in_transaction:db.execute('ROLLBACK')
            raise
        digest=hash_file(path)
        if not args.commit_unit and digest!=before:
            raise ValueError('rollback changed canonical bytes')
        result.update(mode='unit-staged' if args.commit_unit else 'rolled-back',sha256=digest,bytes=path.stat().st_size)
        output.write(json_bytes(result)+b'\n')


if __name__=='__main__':
    main()
