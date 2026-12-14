"""Exercise production merge adapters without writing a canonical database."""
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from test_merge_learning_evidence import ROOT
from committed_merge import compare_table, direct_path, inspect_file, no_sidecars, run_comparisons
from in_place import apply_edits, edits_for, row_sha, state
from ingestion import install
from merge_evidence import (PassageLink, checked_fact, checked_fact_source, checked_selected_proof,
                            qualified_citation_keys)
from passages import spans
from preflight import hash_file


def database():
    db = sqlite3.connect(':memory:')
    db.executescript((ROOT/'kb/schema.sql').read_text())
    db.executescript((ROOT/'kb/ontology.sql').read_text())
    db.execute('PRAGMA foreign_keys=ON')
    return db


class CommittedMerge(TestCase):
    def test_reviewed_revisions_dates_and_typed_records(self):
        with closing(sqlite3.connect(':memory:')) as source, closing(sqlite3.connect(':memory:')) as target:
            for db in source, target:
                db.execute('CREATE TABLE resource_revision(id TEXT,revision INTEGER,expiry TEXT,_created_at TEXT,'
                           'PRIMARY KEY(id,revision))')
                db.executemany('INSERT INTO resource_revision VALUES(?,?,?,?)', [
                    ('a',1,'2026-01-01','first'), ('b',1,'2026-01-02','first'),
                    ('c',1,'2026-01-03','first')])
            source.execute("UPDATE resource_revision SET _created_at='later' WHERE id='b'")
            source.execute("UPDATE resource_revision SET expiry='2030-01-01' WHERE id='c'")
            source.execute("INSERT INTO resource_revision VALUES('a',2,'2026-01-01','later'),"
                           "('d',1,'2026-01-04','later')")
            result = compare_table(source,target,'resource_revision','engineering-resources',{})
            self.assertEqual([row['status'] for row in result], [
                'exact match','revision','processing metadata only','unresolved','new typed record'])
            self.assertEqual(result[3]['changed'], ('expiry',))
            self.assertEqual(target.execute("SELECT expiry FROM resource_revision WHERE id='c'").fetchone(),
                             ('2026-01-03',))

    def test_approved_receipt_reuses_exact_input_and_rechecks_changed_dependency(self):
        locator = 'kb/engineering/engineering.sqlite3'
        manifest = dict(version=1, tables={'engineering': ['kb_domain']},
                        inputs=[dict(database='engineering', locator=locator, sha256=hash_file(ROOT/locator))])
        baseline = run_comparisons(ROOT, manifest)
        with patch('committed_merge.compare_table', wraps=compare_table) as compare:
            cached = run_comparisons(ROOT, manifest, previous=baseline, previous_verified=True)
            self.assertEqual(cached['reused'], 1)
            compare.assert_not_called()
            key = baseline['jobs'][0]['changes'][0]['key']
            from preflight import json_bytes
            edge = ['changed-reference', json_bytes(key).decode()]
            changed = run_comparisons(ROOT, {**manifest, 'edges': [edge]}, previous=baseline,
                                      previous_verified=True)
            self.assertEqual(changed['reused'], 0)
            self.assertEqual(changed['invalidated'], [edge[1]])
            compare.assert_called_once()

    def test_actual_canonical_main_file_and_sidecar_admission(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory).resolve()
            db = folder/'blocked'
            db.write_bytes(b'SQLite format 3\0' + b'\x00\x00\x02\x02')
            with self.assertRaisesRegex(ValueError, 'does not declare rollback'):
                inspect_file(db)
            trailer = folder/'blocked-journal'
            trailer.symlink_to(folder/'missing')
            with self.assertRaisesRegex(ValueError, 'unresolved SQLite sidecar'):
                no_sidecars(db)
            link = folder/'link'
            link.symlink_to(db)
            with self.assertRaisesRegex(ValueError, 'direct file'):
                direct_path(folder, 'link')
        live = ROOT/'kb/ontology-engineering/ontology.sqlite3'
        inspect_file(live).revalidate(live)

    def test_runner_rolls_back_failed_target_and_exact_replay_executes_no_update(self):
        with closing(sqlite3.connect(':memory:', isolation_level=None)) as db:
            db.execute('CREATE TABLE record(record_id TEXT PRIMARY KEY,expiry TEXT)')
            db.execute("INSERT INTO record VALUES('old','2028-01-01')")
            before = state(db,'main')
            db.execute('BEGIN')
            db.execute("UPDATE record SET record_id='new'")
            after = state(db,'main')
            db.execute('ROLLBACK')
            edits = {'main': edits_for(db,'main',dict(edits=[
                dict(table='record',old_key=['old'],old_row_sha256=row_sha(('old','2028-01-01')),
                     set={'record_id':'new'})]))}
            with self.assertRaisesRegex(ValueError, 'target row or index'):
                with db:
                    db.execute('BEGIN')
                    apply_edits(db, edits, {'main':before})
            self.assertEqual(state(db,'main'),before)
            with db:
                db.execute('BEGIN')
                apply_edits(db, edits, {'main':after})
            changes = db.total_changes
            with db:
                db.execute('BEGIN')
                apply_edits(db, {}, {'main':after})
            self.assertEqual(db.total_changes,changes)

    def source(self, db, root, name):
        raw = root/f'{name}.ttl'
        raw.write_text(f'# {name}\n<https://example.test/s> <https://example.test/p> <https://example.test/o> .\n')
        locator = f'{raw.name}:2'
        output = root/f'{name}.md'
        output.write_text(f'# {locator}\nAn exact occurrence.\n')
        span, = spans(output,'markdown')[1]
        pin = PassageLink(name,'fixture','1','',name,hash_file(output),name,span['span_sha256'],name,
                          locator,span['start'],span['end'])
        db.execute('INSERT INTO source_document(document_id,issuer,title) VALUES(?,?,?)', (name,name,name))
        db.execute('INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES(?,?,?,?,?)',
                   (name,name,'1','test',f'https://{name}.test/'))
        db.execute('INSERT INTO document_section(section_id,edition_id,locator) VALUES(?,?,?)',(name,name,locator))
        db.execute('INSERT INTO src_source_passage(passage_id,section_id,locator,span_sha256) VALUES(?,?,?,?)',
                   (name,name,locator,pin.span_sha256))
        db.execute('''INSERT INTO src_ingestion_run(run_id,edition_id,origin_version_sha256,raw_sha256,output_sha256,
                   tool,tool_version,arguments,recorded_extracted_on,imported_at,verified_on,verified_format,span_count)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                   (name,name,hash_file(raw),hash_file(raw),pin.text_sha256,'fixture','1','','2026-01-01',
                    '2026-01-01','2026-01-01','markdown',1))
        db.execute('INSERT INTO src_passage_ingestion VALUES(?,?,?,?,?,?,?)',
                   (name,name,name,name,pin.text_sha256,locator,pin.span_sha256))
        return dict(passage=asdict(pin),raw_source=raw.name,raw_sha256=hash_file(raw),output=output.name,base=f'https://{name}.test/',
                    format='turtle',graph='@default',claim='s p o',scope='example',applicability='example',
                    source_origins=[name])

    def test_exact_source_binding_and_additional_citation_in_production_adapter(self):
        with (TemporaryDirectory() as directory, closing(database()) as candidate, closing(database()) as target):
            root = Path(directory).resolve()
            for db in candidate,target:
                install(db, ontology=True)
            pins = []
            for db,name in ((candidate,'first'),(target,'second')):
                pin = self.source(db,root,name)
                pins.append(pin)
                db.execute('INSERT INTO kb_fact(fact_id,subject,predicate,object,origin,passage_id) VALUES(?,?,?,?,?,?)',
                           ('f','https://example.test/s','https://example.test/p','https://example.test/o','asserted',name))
            review = dict(database='engineering',input='first.db',fact='f',candidate=pins[0],target=pins[1])
            keys, held = qualified_citation_keys(candidate,target,'engineering',[review],{'first.db'},root)
            self.assertEqual(len(keys),1,held)
            self.assertFalse(held)
            rows = compare_table(candidate,target,'kb_fact','engineering',keys)
            self.assertEqual(rows[0]['status'],'verified additional citation')
            fact = checked_fact(candidate,'f')
            for change, reason in [
                ({'graph':'urn:other','normalized_locator':pins[0]['passage']['source_locator']},'scoped RDF statement'),
                ({'passage':dict(pins[0]['passage'],start=1)},'offsets'),
                ({'passage':dict(pins[0]['passage'],text_sha256=hash_file(root/'first.ttl'))},'verified binding'),
                ({'passage':dict(pins[0]['passage'],edition_id='second')},'verified binding'),
                ({'passage':dict(pins[0]['passage'],run_locator='second')},'verified binding')]:
                with self.subTest(reason=reason), self.assertRaisesRegex(ValueError,reason):
                    checked_fact_source(candidate,root,'f',pins[0]|change,fact,'engineering')
            candidate.execute("INSERT INTO kb_reasoning_run(run_id,as_of,rule_digest) VALUES('r','2026-01-02','digest')")
            candidate.execute('''INSERT INTO kb_inference_rule(rule_id,version,kind,condition,action,passage_id,body_sql)
                                  VALUES('rule',1,'kb','condition','action','first','SELECT 1')''')
            candidate.execute("""INSERT INTO kb_fact(fact_id,subject,predicate,object,origin,run_id)
                                  VALUES('derived','s','p','o','derived','r')""")
            candidate.execute("INSERT INTO kb_fact_trace(fact_id,rule_id,version,run_id,round) VALUES('derived','rule',1,'r',1)")
            candidate.execute("INSERT INTO kb_fact_premise(fact_id,position,premise_fact_id) VALUES('derived',0,'f')")
            rule = candidate.execute('SELECT * FROM kb_inference_rule').fetchone()
            approved = dict(as_of='2026-01-02',rule_digest='digest',leaves={'f':pins[0]},
                            steps=[dict(conclusion='derived',premises=['f'],rule_id='rule',version=1,run_id='r',round=1)],
                            rule_rows={'rule':{'1':row_sha(rule)}})
            checked_selected_proof(candidate,root,'engineering','derived',approved)
            candidate.execute("UPDATE kb_fact_premise SET premise_fact_id='derived'")
            with self.assertRaisesRegex(ValueError,'exact independent finite'):
                checked_selected_proof(candidate,root,'engineering','derived',approved)
