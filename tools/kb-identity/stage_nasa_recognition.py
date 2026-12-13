"""Retain exact NASA source recognition as unresolved evidence."""
from argparse import ArgumentParser
from contextlib import closing
import csv
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from merge_membership import audit_sha
import ontology
from passages import spans
from preflight import hash_file, json_bytes
from remap_review import IVV_DOCLING, IVV_GRAPH, IVV_PDF, records, verified_db
from row_write import write
from stage_d181_assertions import ENGINEERING_SHA
from stage_nasa_definitions import INPUTS, content, fingerprint, verified_payload
from stage_skos_attestations import LANGUAGE_SHA


BASELINE = '1979217a06ae302abf871ffb3b8104f03c2fda1c'
OWNER = 'engineering'
ONTOLOGY_SHA = 'e23aa5934f21926bb4a954257aed2a94927fcfcf1681c2e0c27615dcd3b939f5'
LEDGER_SHA = 'edc477949731fe831a708e2864ca1cd482c05cb73b86da959044575a0fed4d00'


def reviewed_rows(archive, inventory, ledger, db):
    tables = {entry['table']:entry for entry in inventory['input_groups']['D041']['tables']}
    with ledger.open() as stream:
        keys = {item['stable_key_digest_96bit'] for item in csv.DictReader(stream,delimiter='\t')
                if item['canonical_target']==OWNER and item['table']=='kb_lexical_form'
                and item['groups']=='D041' and item['status']=='new'}
    forms = {r['form_id']:content(r) for r in records(archive,tables,'kb_lexical_form')
             if audit_sha([r['form_id']])[:24] in keys}
    forms = {fid:r for fid,r in forms.items() if not db.execute(
        'SELECT 1 FROM kb_lexical_form WHERE form_id=?', (fid,)).fetchone()}
    occurrences = [content(r) for r in records(archive,tables,'src_entity_occurrence') if r['form_id'] in forms]
    if len(forms)!=408 or len(occurrences)!=1481 or any(r['meaning_id'] is not None for r in occurrences):
        raise ValueError('the independent unresolved form and occurrence set differs')
    if {r['form_id'] for r in records(archive,tables,'kb_meaning_form')} & forms.keys():
        raise ValueError('a proposed unresolved form has a meaning in the archive')

    with TemporaryDirectory(prefix='engineering-offset-check-') as temporary:
        output = Path(temporary)/'verified-docling.json'
        output.write_bytes(verified_payload(archive,IVV_DOCLING))
        text, items = spans(output,'docling')
    by_digest = {}
    for item in items:
        block = text[item['start']:item['end']]
        if sha256(block.encode()).hexdigest()!=item['span_sha256']:
            raise ValueError('normalized output span digest differs')
        by_digest[item['span_sha256']] = block
    for row in occurrences:
        edition, digest = db.execute(
            'SELECT s.edition_id,p.span_sha256 FROM src_source_passage p '
            'JOIN document_section s USING(section_id) WHERE p.passage_id=?',(row['passage_id'],)).fetchone()
        block = by_digest[digest]
        first,last = row['start_offset'],row['end_offset']
        if (edition!=IVV_GRAPH[1] or not 0<=first<last<=len(block)
                or block[first:last].casefold()!=forms[row['form_id']]['written_form'].casefold()):
            raise ValueError('exact source offset or lexical form differs: '+row['occurrence_id'])
    return forms,occurrences


def apply(db, forms, occurrences):
    before = fingerprint(db, ())
    as_of, = db.execute('SELECT DISTINCT as_of FROM kb_reasoning_run').fetchone()
    ontology.use_as_of(db,as_of)
    graph = ontology.export_turtle(db,include_derived=True)
    for table, collection in (('kb_lexical_form',forms.values()),('src_entity_occurrence',occurrences)):
        for row in collection:
            write(db,table,tuple(row.values()),columns=list(row))
    ids = [('kb_lexical_form',('form_id',),[(key,) for key in forms]),
           ('src_entity_occurrence',('occurrence_id',),[(row['occurrence_id'],) for row in occurrences])]
    if (before!=fingerprint(db,ids) or graph!=ontology.export_turtle(db,include_derived=True)
            or db.execute('PRAGMA integrity_check').fetchone()[0]!='ok'
            or db.execute('PRAGMA foreign_key_check').fetchone()):
        raise ValueError('unresolved observations changed an existing row, index, graph, or SQLite integrity')
    for row in occurrences:
        hit, = ontology.query(db,'SELECT o.meaning_id,o.method,o.start_offset,o.end_offset,p.edition_id '
                              'FROM src_entity_occurrence o JOIN passage_citation p USING(passage_id) '
                              'WHERE occurrence_id=?',(row['occurrence_id'],))
        if hit!=[None,row['method'],row['start_offset'],row['end_offset'],IVV_GRAPH[1]]:
            raise ValueError('normal ontology query does not reproduce the exact unresolved occurrence')
    return dict(added_forms=len(forms),added_unresolved_recognitions=len(occurrences),
                ontology_content_sha256=ontology.rows_digest(db))


def main():
    parser = ArgumentParser(description=__doc__)
    for name in ('checkout','inventory','archive','ledger','output'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--commit-unit',action='store_true')
    args = parser.parse_args()
    root = args.checkout.resolve(strict=True)
    expected = {'inventory':INPUTS['inventory'],'archive':INPUTS['archive'],'ledger':LEDGER_SHA}
    if (any(hash_file(getattr(args,name))!=digest for name,digest in expected.items())
            or subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip()!=BASELINE
            or hash_file(root/'_local/sources/engineering/NASA-STD-8739.8B.pdf')!=IVV_PDF):
        raise ValueError('canonical branch or verified owner source differs')
    inventory = json.loads(args.inventory.read_bytes())
    pins = inventory['baseline']['tracked']
    pins[OWNER]['sha256']=ENGINEERING_SHA
    pins['ontology-engineering']['sha256']=ONTOLOGY_SHA
    pins['controlled-language']['sha256']=LANGUAGE_SHA
    paths = {alias:verified_db(root,pin) for alias,pin in pins.items()}
    path = paths[OWNER]
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro&immutable=1',uri=True)) as db, ZipFile(args.archive) as source:
        forms,occurrences = reviewed_rows(source,inventory,args.ledger,db)
    with args.output.open('xb') as output:
        with closing(sqlite3.connect(path.as_uri()+'?mode=rw', uri=True, isolation_level=None)) as db:
            db.row_factory=sqlite3.Row
            db.execute('PRAGMA temp_store=MEMORY')
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('BEGIN IMMEDIATE')
            try:
                if hash_file(path)!=ENGINEERING_SHA:
                    raise ValueError('the canonical file changed before write lock')
                result=apply(db,forms,occurrences)
                for alias,pin in pins.items():
                    if alias!=OWNER:
                        verified_db(root,pin)
                db.execute('COMMIT' if args.commit_unit else 'ROLLBACK')
            except BaseException:
                if db.in_transaction:
                    db.execute('ROLLBACK')
                raise
        after=hash_file(path)
        if not args.commit_unit and after!=ENGINEERING_SHA:
            raise ValueError('rollback changed canonical bytes')
        output.write(json_bytes(dict(**result,mode='unit-staged' if args.commit_unit else 'rolled-back',
                                    sha256=after,bytes=path.stat().st_size))+b'\n')


if __name__=='__main__':
    main()
