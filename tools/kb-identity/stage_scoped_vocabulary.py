"""Restore exact SHACL endpoints and retain publisher-scoped definition observations."""
from argparse import ArgumentParser
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
from zipfile import ZipFile

from rdflib import Graph, URIRef, Literal
from rdflib.namespace import RDF, RDFS, SKOS

from fact_attestations import iris
from mcp_catalog import records as retrieve
import ontology
from preflight import hash_file, json_bytes
from rdfimport import Parsed
from remap_review import records, verified_db
from row_write import write
from stage_nasa_definitions import INPUTS, content, fingerprint
from stage_rdf_source_definitions import apply as apply_statements
from stage_skos_attestations import LANGUAGE_SHA


BASELINE='527b53560c2cfb1f152309d00676e43017436dcd'
OWNER='ontology-engineering'
ONTOLOGY='7aff407a493f8e9f6f4d1a51618c77af320036a466583a06669f9b9549f4be2b'
ENGINEERING='776fb2223fc1e7d1f79b36bda18f32d370f53697ec50b851cab39d013290ec64'
SHACL='ed:OC-S016-shacl'
PROV='ed:OC-S021-prov-o'
LEDGER='efb521d822efc51b30d7283ecb09d389a4539a0ed3220c355c8f3695ae62d1a5'
PROV_DEFINITION=URIRef('http://www.w3.org/ns/prov#definition')


def source(root, edition):
    registry = {r['id']:r for r in map(json.loads,(root/'kb/ontology-engineering/sources.jsonl').read_text().splitlines())}
    pin = registry[edition.removeprefix('ed:')]
    path = (root/'kb/ontology-engineering'/pin['path']).resolve()
    if hash_file(path)!=pin['sha256']:
        raise ValueError('publisher vocabulary artifact differs')
    return Parsed(path),pin['sha256']


def statement_observations(db, rows, tables, archive, root):
    sources = {edition:source(root,edition) for edition in (SHACL,PROV)}
    meanings = {r['meaning_id']:r for r in records(archive,tables,'kb_meaning')}
    expand = iris(db)
    output = []
    for row in rows:
        mid, = row['key']
        edition, locator = row['source']
        meaning = meanings[mid]
        parsed, sha = sources[edition]
        term = meaning['entity_id']
        iri = expand(term)
        referenced, = retrieve(db,'facts',{'term':row['resolution']['term_fact']},alias=OWNER)
        label = referenced['object']
        cite = retrieve(db,'passage_source',{'id':referenced['passage_id']},alias=OWNER)
        if (meaning['definition'] or meaning['passage_id']!=referenced['passage_id'] or cite['edition_id']!=edition
                or cite['locator']!=locator or referenced['origin']!='asserted' or referenced['predicate']!='rdfs:label'
                or not any(isinstance(x,Literal) and str(x)==label and (x.language or 'en')==(referenced['language'] or 'en')
                           for x in parsed.graph.objects(URIRef(iri),RDFS.label))
                or locator!=f'{parsed.name}:{parsed.lines[iri]}'):
            raise ValueError(f'published label evidence or scope differs: {mid}')
        definitions = list(parsed.graph.objects(URIRef(iri),PROV_DEFINITION))
        if definitions:
            wording, = definitions
            if not isinstance(wording,Literal):
                raise ValueError('expected one textual PROV-O definition')
            exact = str(wording)
            kind = 'definition'
            limits = 'Exact prov:definition from this RDF/XML artifact. The separate label-only import did not read this predicate.'
        else:
            if parsed.definitions.get(iri):
                raise ValueError('the publisher graph actually defines the term with another recognised predicate')
            editors = list(parsed.graph.objects(URIRef(iri),URIRef('http://www.w3.org/ns/prov#editorsDefinition')))
            kind = 'scope_description'
            if editors:
                editor, = editors
                if not isinstance(editor,Literal):
                    raise ValueError('editorial material must be a literal')
                exact = f'Publisher label: {label}\nEditor annotation: {editor}'
                limits = 'Publisher artifact supplies prov:editorsDefinition. The separate prov:definition annotation is absent.'
            else:
                exact = f'Publisher label: {label}'
                limits = 'Definition missing in this publisher artifact. The record supplies a label; other sources may define the term.'
        output.append(dict(id=mid,term=term,iri=iri,text=exact,edition=edition,locator=locator,raw_digest=sha,
                           passage_id=cite['passage_id'],labels=[],statement_kind=kind,limits=limits,
                           label_fact=referenced['fact_id']))
    if len(output)!=24 or sum(x['statement_kind']=='definition' for x in output)!=13:
        raise ValueError('24 scoped cases must resolve to the reviewed 13 definitions and 11 source gaps')
    return output


def shacl_records(db, rows, tables, archive, root):
    shacl,_=source(root,SHACL)
    existing_entities = dict(db.execute('SELECT entity_id,iri FROM kb_entity'))
    occupied_iris = {iri for iri in existing_entities.values() if iri is not None}
    expand=iris(db)
    entity_rows={r['entity_id']:r for r in records(archive,tables,'kb_entity')}
    meanings={r['meaning_id']:r for r in records(archive,tables,'kb_meaning')}
    forms={r['form_id']:r for r in records(archive,tables,'kb_lexical_form')}
    links=list(records(archive,tables,'kb_meaning_form'))
    data=dict(kb_entity=[],kb_meaning=[],kb_lexical_form=[],kb_meaning_form=[])
    for row in rows:
        entity,=row['key']
        draft=entity_rows[entity]
        iri=draft['iri']
        prop,=retrieve(db,'facts',{'term':row['resolution']['fact_id']},alias=OWNER)
        cite=retrieve(db,'passage_source',{'id':prop['passage_id']},alias=OWNER)
        cls=expand(prop['object'])
        if (draft['kind']!='individual' or draft['status']!='active' or draft['replaced_by'] or draft['valid_until']
                or iri in occupied_iris or entity in existing_entities or cite['edition_id']!=SHACL
                or cite['locator']!=f'{shacl.name}:{shacl.lines[iri]}' or prop['origin']!='asserted'
                or cls not in ('http://www.w3.org/ns/shacl#Parameter','http://www.w3.org/ns/shacl#NodeKind')
                or (URIRef(iri), RDF.type, URIRef(cls)) not in shacl.graph):
            raise ValueError(f'canonical type evidence does not justify the local SHACL endpoint: {entity}')
        data['kb_entity'].append(content(draft))
        if cls.endswith('#NodeKind'):
            meaning,=[r for r in meanings.values() if r['entity_id']==entity]
            link,=[r for r in links if r['meaning_id']==meaning['meaning_id']]
            form=forms[link['form_id']]
            if (shacl.definitions[iri][0]!=meaning['definition'] or meaning['passage_id']!=prop['passage_id']
                    or link['passage_id']!=prop['passage_id'] or meaning['domain_id']!=OWNER
                    or (form['written_form'],form['language']) not in shacl.labels[iri]):
                raise ValueError('the NodeKind meaning/form source differs')
            data['kb_meaning'].append(content(meaning))
            held=db.execute('SELECT * FROM kb_lexical_form WHERE form_id=?',(form['form_id'],)).fetchone()
            form_link = content(link)
            if held is None:
                normalized = db.execute('SELECT form_id FROM kb_lexical_form WHERE normalized=? AND language=? ORDER BY form_id',
                                        (form['normalized'],form['language'])).fetchall()
                if len(normalized)>1:
                    raise ValueError('more than one existing normalized form could receive this link')
                if normalized:
                    form_link['form_id'] = normalized[0]['form_id']
                else:
                    data['kb_lexical_form'].append(content(form))
            elif content(held)!=content(form):
                raise ValueError('existing lexical form differs from the same key in the archive')
            data['kb_meaning_form'].append(form_link)
    if len(data['kb_entity'])!=41 or len(data['kb_meaning'])!=3:
        raise ValueError('the distinct SHACL endpoint population differs')
    return data


def apply_shacl(db,data):
    ontology.use_as_of(db,db.execute('SELECT DISTINCT as_of FROM kb_reasoning_run').fetchone()[0])
    baseline=set(Graph().parse(data=ontology.export_turtle(db,include_derived=True),format='turtle'))
    before=fingerprint(db,())
    keys={'kb_entity':('entity_id',),'kb_meaning':('meaning_id',),'kb_lexical_form':('form_id',),
          'kb_meaning_form':('meaning_id','form_id','form_type')}
    inserts=[]
    for table,rows in data.items():
        for record in rows:
            write(db,table,tuple(record.values()),columns=list(record))
        inserts.append((table,keys[table],[tuple(r[k] for k in keys[table]) for r in rows]))
    expected=set()
    for meaning in data['kb_meaning']:
        hit,=db.execute('SELECT e.iri,m.definition,m.source_locator FROM entity_definition m JOIN kb_entity e USING(entity_id) '
                        'WHERE meaning_id=?',(meaning['meaning_id'],)).fetchall()
        label,lang,role=db.execute('SELECT label,language,form_type FROM entity_label WHERE meaning_id=?',(meaning['meaning_id'],)).fetchone()
        if hit['definition']!=meaning['definition']:
            raise ValueError('normal ontology definition reader lost the NodeKind wording')
        expected.add((URIRef(hit['iri']),SKOS.definition,Literal(hit['definition'])))
        expected.add((URIRef(hit['iri']),SKOS.prefLabel if role=='canonical' else SKOS.altLabel,Literal(label,lang=lang)))
    after=set(Graph().parse(data=ontology.export_turtle(db,include_derived=True),format='turtle'))
    if not baseline<=after or after-baseline!=expected:
        raise ValueError(f'export differs: {len(baseline-after)} removed, {len(after-baseline-expected)} unexpected, '
                         f'{len(expected-after)} missing; examples: {sorted(map(str,after-baseline-expected))[:4]}')
    if (fingerprint(db,inserts)!=before
            or db.execute('PRAGMA integrity_check').fetchone()[0]!='ok' or db.execute('PRAGMA foreign_key_check').fetchone()):
        raise ValueError('new SHACL endpoints changed unreviewed export triples or rows')
    return {key:len(rows) for key,rows in data.items()}, sorted(tuple(term.n3() for term in triple) for triple in expected)


def main():
    parser = ArgumentParser(description=__doc__)
    for name in ('checkout','inventory','archive','output'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--commit-unit',action='store_true')
    args=parser.parse_args()
    root=args.checkout.resolve(strict=True)
    ledger=root/'tools/kb-identity/remainder-record-dispositions.jsonl'
    if (hash_file(ledger)!=LEDGER or subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip()!=BASELINE
            or any(hash_file(getattr(args,name))!=INPUTS[name] for name in ('inventory','archive'))):
        raise ValueError('the live Git base or pinned reviewed inputs differ')
    entries=list(map(json.loads,ledger.read_text().splitlines()))
    label_rows=[r for r in entries if r['table']=='kb_meaning' and r['disposition']=='existing-label-no-authored-definition-in-candidate-edition']
    shacl_rows=[r for r in entries if r['table']=='kb_entity' and r['key'][0].startswith('sh:')]
    inventory=json.loads(args.inventory.read_bytes())
    tables={r['table']:r for r in inventory['input_groups']['D181']['tables']}
    pins=inventory['baseline']['tracked']
    for alias,digest in {OWNER:ONTOLOGY,'engineering':ENGINEERING,'controlled-language':LANGUAGE_SHA}.items():
        pins[alias]['sha256']=digest
    paths={alias:verified_db(root,pin) for alias,pin in pins.items()}
    path=paths[OWNER]
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro&immutable=1',uri=True)) as db, ZipFile(args.archive) as archive:
        db.row_factory=sqlite3.Row
        observations=statement_observations(db,label_rows,tables,archive,root)
        endpoints=shacl_records(db,shacl_rows,tables,archive,root)
    with args.output.open('xb') as output,closing(sqlite3.connect(path.as_uri()+'?mode=rw',uri=True,isolation_level=None)) as db:
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA temp_store=MEMORY')
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('BEGIN IMMEDIATE')
        try:
            if hash_file(path)!=ONTOLOGY:
                raise ValueError('canonical file changed before acquiring sole write lock')
            result=apply_statements(db,observations,None)
            result['shacl_additions'], result['stated_only_public_additions']=apply_shacl(db,endpoints)
            result['ontology_content_sha256']=ontology.rows_digest(db)
            for alias,pin in pins.items():
                if alias!=OWNER:verified_db(root,pin)
            db.execute('COMMIT' if args.commit_unit else 'ROLLBACK')
        except BaseException:
            if db.in_transaction:db.execute('ROLLBACK')
            raise
        sha=hash_file(path)
        if not args.commit_unit and sha!=ONTOLOGY:
            raise ValueError('rolled-back unit changed canonical bytes')
        result.update(mode='unit-staged' if args.commit_unit else 'rolled-back',sha256=sha,bytes=path.stat().st_size)
        output.write(json_bytes(result)+b'\n')


if __name__=='__main__':
    main()
