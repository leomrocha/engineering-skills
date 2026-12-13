"""Admit two exact publisher editions and their four preserved extraction anchors."""
from argparse import ArgumentParser
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from mcp_catalog import records as retrieve
import ontology
from passages import spans
from preflight import hash_file, json_bytes
from remap_review import records, verified_db
from row_write import write
from stage_nasa_definitions import INPUTS, content, fingerprint, verified_payload
from stage_skos_attestations import LANGUAGE_SHA


BASELINE = '0d5e92dc7d563f46447c49613430dd4f9087bdfc'
ENGINEERING = '223d3ee002b6b353d615ca6d6f1e089475e1063d90c0e5c4a6f85bcbb04460d2'
ONTOLOGY = 'e23aa5934f21926bb4a954257aed2a94927fcfcf1681c2e0c27615dcd3b939f5'
SOURCES = {
    'ENG-1-CODE-ASTER-SSNA302': '3c4c27f01d990d0da8f49a848b9fafb219b811b7dc06ec310165723da332841e',
    'ENG-2-WBDG-ARCH-PROGRAMMING-EXHIBIT-A': '3ed4a5c638a76ecd2ff6144304683f4722636be6893efeac30d88778634f0e07',
}


def source_rows(archive, entries, root):
    register = {r['id']:r for r in map(json.loads,(root/'kb/engineering/sources.jsonl').read_text().splitlines())}
    keys = dict(source_document=('document_id','doc:'),document_edition=('edition_id','ed:'),
                document_section=('section_id','sec:'),src_extraction_record=('edition_id','ed:'),
                src_source_passage=('section_id','sec:'))
    data = {table:[content(r) for r in records(archive,entries,table) if r[field] in {prefix+item for item in SOURCES}]
            for table,(field,prefix) in keys.items()}
    for name, output_sha in SOURCES.items():
        pinned = register[name]
        source = (root/'kb/engineering'/pinned['path']).resolve()
        if source.suffix!='.pdf' or hash_file(source)!=pinned['sha256']:
            raise ValueError('registered PDF bytes differ')
        document, = [r for r in data['source_document'] if r['document_id']=='doc:'+name]
        edition, = [r for r in data['document_edition'] if r['edition_id']=='ed:'+name]
        extraction, = [r for r in data['src_extraction_record'] if r['edition_id']==edition['edition_id']]
        if (document['issuer'],document['title'],edition['revision'])!=(pinned['publisher'],pinned['title'],pinned['edition']):
            raise ValueError('document or edition differs from the tracked registry')
        if (edition['url'] not in (pinned['url'],pinned.get('download_url')) or not pinned['licence']
                or extraction['text_sha256']!=output_sha or extraction['verified_on'] is None):
            raise ValueError('publisher, license or original extraction pin differs')
        with TemporaryDirectory(prefix='engineering-docling-anchor-') as staging:
            output = Path(staging)/'verified-docling.json'
            output.write_bytes(verified_payload(archive,output_sha))
            spans_by_digest = {item['span_sha256']:item for item in spans(output,'docling')[1]}
        expected = [r for r in data['src_source_passage'] if r['section_id']=='sec:'+name]
        if (len(spans_by_digest)!=extraction['span_count'] or len(expected)!=2
                or any(r['statement_id'] is not None or r['summary'] is not None or
                       spans_by_digest[r['span_sha256']]['locator']!=r['locator'] for r in expected)):
            raise ValueError('preserved exact source anchors differ')
    return data


def apply(db,data):
    inserted = []
    old = fingerprint(db,())
    as_of, = db.execute('SELECT DISTINCT as_of FROM kb_reasoning_run').fetchone()
    ontology.use_as_of(db,as_of)
    graph = ontology.export_turtle(db,include_derived=True)
    fields = dict(source_document=('document_id',),document_edition=('edition_id',),document_section=('section_id',),
                  src_extraction_record=('edition_id','tool','arguments'),src_source_passage=('passage_id',))
    for table, rows in data.items():
        keys = fields[table]
        write(db,table,columns=rows[0].keys(),rows=[tuple(r.values()) for r in rows])
        inserted.append((table,keys,[tuple(r[k] for k in keys) for r in rows]))
    readback = []
    for row in data['src_source_passage']:
        result = retrieve(db,'passage_source',{'id':row['passage_id']},alias='engineering')
        if (result['section_id'],result['locator'],result['span_sha256'],result['statement_id'])!=(
                row['section_id'],row['locator'],row['span_sha256'],None):
            raise ValueError('catalog source readback differs')
        readback.append(result)
    if (old!=fingerprint(db,inserted) or graph!=ontology.export_turtle(db,include_derived=True)
            or db.execute('PRAGMA integrity_check').fetchone()[0]!='ok'
            or db.execute('PRAGMA foreign_key_check').fetchone()):
        raise ValueError('retained rows, export or SQLite integrity differ')
    return dict(additions={table:len(rows) for table,rows in data.items()},readback=readback,
                ontology_content_sha256=ontology.rows_digest(db))


def main():
    parser = ArgumentParser(description=__doc__)
    for name in ('checkout','inventory','archive','output'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--commit-unit',action='store_true')
    args = parser.parse_args()
    root = args.checkout.resolve(strict=True)
    if (subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip()!=BASELINE
            or any(hash_file(getattr(args,name))!=INPUTS[name] for name in ('inventory','archive'))):
        raise ValueError('unexpected branch or held source inventory')
    inventory = json.loads(args.inventory.read_bytes())
    pins = inventory['baseline']['tracked']
    for alias,sha in {'engineering':ENGINEERING,'ontology-engineering':ONTOLOGY,
                      'controlled-language':LANGUAGE_SHA}.items():
        pins[alias]['sha256']=sha
    paths = {alias:verified_db(root,expected) for alias,expected in pins.items()}
    path = paths['engineering']
    with ZipFile(args.archive) as archive:
        data = source_rows(archive,{r['table']:r for r in inventory['input_groups']['D041']['tables']},root)
    with args.output.open('xb') as output, closing(sqlite3.connect(path.as_uri()+'?mode=rw',uri=True,isolation_level=None)) as db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA temp_store=MEMORY')
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('BEGIN IMMEDIATE')
        try:
            if hash_file(path)!=ENGINEERING:
                raise ValueError('canonical baseline changed before the write lock')
            result = apply(db,data)
            for alias,pin in pins.items():
                if alias!='engineering':
                    verified_db(root,pin)
            db.execute('COMMIT' if args.commit_unit else 'ROLLBACK')
        except BaseException:
            if db.in_transaction:
                db.execute('ROLLBACK')
            raise
        digest = hash_file(path)
        if not args.commit_unit and digest!=ENGINEERING:
            raise ValueError('rollback changed canonical bytes')
        result.update(mode='unit-staged' if args.commit_unit else 'rolled-back',sha256=digest,bytes=path.stat().st_size)
        output.write(json_bytes(result)+b'\n')


if __name__=='__main__':
    main()
