"""Bound catalog identity and read-only continuation checks on synthetic SQLite files."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
sys.path.insert(0, str(ROOT / 'tests'))
from test_mcp_catalog import client
from mcp_catalog import catalog_dispatch
from search_index import build_index, _cache_path


class CatalogSnapshot(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, XDG_CACHE_HOME=str(self.root/'cache'))
        env.start()
        self.addCleanup(env.stop)
        self.path = self.root/'catalog.sqlite3'
        self.writer = sqlite3.connect(self.path, timeout=0)
        self.addCleanup(self.writer.close)
        for file in ('schema.sql','ontology.sql'):
            self.writer.executescript((ROOT/'kb'/file).read_text())
        self.writer.executescript("""
            INSERT INTO source_document(document_id,issuer,title) VALUES('doc','Test','Guide');
            INSERT INTO document_edition(edition_id, document_id, revision, publication_type, url)
                VALUES('ed','doc','v2','test','urn:guide');
            INSERT INTO document_section(section_id,edition_id,locator) VALUES('sec','ed','Section 7');
            INSERT INTO acquisition_receipt(edition_id,url,sha256,bytes,content_type,retrieved)
                VALUES('ed','urn:guide',lower(hex(zeroblob(32))),1,'text/plain','2026-01-01');
            INSERT INTO src_source_passage(passage_id,section_id,locator,summary,span_sha256)
                VALUES('p','sec','Sheet 2 / row 6','Manual',lower(hex(zeroblob(32))));
            INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,language,origin,passage_id)
                VALUES('f1','test','hasLabel','bearing A','literal','en','asserted','p'),
                      ('f2','test','hasLabel','bearing B','literal','en','asserted','p'),
                      ('f3','test','hasLabel','礎石','literal','ja','asserted','p');
        """)
        self.reader = sqlite3.connect(self.path.as_uri()+'?mode=ro', uri=True)
        self.addCleanup(self.reader.close)
        self.reader.row_factory = sqlite3.Row
        self.reader.execute('PRAGMA query_only=ON')
        self.dispatch = catalog_dispatch({'fixture':{'tools':['facts','passage_source','passages']}},None)
        self.query = dict(term='bearing', sources=['fixture'], kinds=['fact'], page_size=1)

    def search(self, **args):
        return self.dispatch({'fixture':self.reader}, 'search_kbs', {**self.query, **args})

    def test_bound_receipt_and_writer_between_pages(self):
        build_index(self.path)
        control = self.root/'.engineering-skills'
        subprocess.run([sys.executable,'-B',ROOT/'installers/multiclient/adapter/bind_runtime.py',
                        '--project',self.root,'--runtime',ROOT], check=True, capture_output=True, timeout=60)
        (control/'data.json').write_text(json.dumps({'catalog':'catalog.json'}))
        (self.root/'catalog.json').write_text(json.dumps({'fixture':self.path.name}))
        with client('mcp',launcher=control/'run.py',cwd=self.root) as send:
            def call(tool, **kwargs):
                reply = send('tools/call', dict(name=tool, arguments=kwargs))
                self.assertFalse(reply['isError'], reply)
                return reply['structuredContent']['result']
            facts = call('facts',kb='fixture',term='bearing')
            passage = call('passage_source',kb='fixture',id='p')
            self.assertEqual(passage['revision'], facts['revision'])
            self.assertIsNone(facts['cache_identity'])
            self.assertEqual(passage['result']['locator'], 'Sheet 2 / row 6')
            self.assertEqual(passage['result']['source_digest'], '0'*64)
            self.assertEqual(passage['result']['revision'], 'v2')
            first = call('search_kbs', **self.query)
            self.assertEqual(first['sources'][0]['revision'], facts['revision'])
            self.assertTrue(first['sources'][0]['cache_identity'])
            next_args = dict(self.query, offset=first['page']['next_offset'], snapshot=first['page']['snapshot'])
            second = call('search_kbs', **next_args)
            self.assertNotEqual(first['matches'][0]['id'], second['matches'][0]['id'])
            self.assertEqual(first['page']['snapshot'], second['page']['snapshot'])
            self.writer.execute('BEGIN EXCLUSIVE')
            self.writer.execute("UPDATE kb_fact SET object='bearing C' WHERE fact_id='f2'")
            self.writer.commit()
            mismatch = send('tools/call',dict(name='search_kbs',arguments=next_args))
            self.assertTrue(mismatch['isError'])
            self.assertIn('snapshot mismatch', mismatch['content'][0]['text'])
            self.assertEqual(call('facts',kb='fixture',term='bearing C')['result'][0]['fact_id'], 'f2')

    def test_wal_commit_changes_revision_and_missing_cache_can_recover(self):
        self.assertEqual(self.writer.execute('PRAGMA journal_mode=WAL').fetchone()[0],'wal')
        self.writer.execute("UPDATE kb_fact SET object='bearing C' WHERE fact_id='f1'")
        self.writer.commit()
        first = self.search()
        token = first['page']['snapshot']
        self.assertTrue(token)
        self.assertEqual(first['sources'][0]['index_cause'],'missing')
        self.assertIsNone(first['sources'][0]['cache_identity'])
        self.assertFalse(_cache_path(self.path).exists())
        self.assertEqual(self.search(snapshot=token)['page']['snapshot'], token)
        with self.assertRaisesRegex(ValueError,'snapshot mismatch'):
            self.search(term='礎石', snapshot=token)
        original = self.path.stat().st_mtime_ns
        self.writer.execute("UPDATE kb_fact SET object='bearing D' WHERE fact_id='f1'")
        self.writer.commit()
        self.assertEqual(self.path.stat().st_mtime_ns, original)
        with self.assertRaisesRegex(ValueError,'snapshot mismatch'):
            self.search(snapshot=token, offset=1)
        fallback = self.search()
        self.assertNotEqual(first['sources'][0]['revision'], fallback['sources'][0]['revision'])
        build_index(self.path)
        with self.assertRaisesRegex(ValueError,'snapshot mismatch'):
            self.search(snapshot=fallback['page']['snapshot'], offset=1)
        recovered = self.search(term='礎石',language='ja')
        self.assertEqual(recovered['matches'][0]['id'], 'f3')
        self.assertTrue(recovered['sources'][0]['cache_identity'])
        self.assertFalse(self.reader.in_transaction)

    def test_replaced_reader_leaves_independent_alias_and_serializable_http_receipts(self):
        catalog = {'stale':{'tools':['facts'], '_identity':(-1,-1)},
                   'fixture':{'tools':['facts','passage_source','passages']}}
        dispatch = catalog_dispatch(catalog,None)
        sources = {'stale':self.reader, 'fixture':self.reader}
        result = dispatch(sources,'search_kbs',{**self.query, 'sources':['stale','fixture']})
        self.assertIn('replaced',result['sources'][0]['reason'])
        self.assertEqual(result['matches'][0]['kb'],'fixture')
        self.assertIsNone(result['page']['snapshot'])
        receipt = dispatch(sources, 'facts', dict(kb='fixture',term='bearing',_cancel_event=object()))
        self.assertNotIn('_cancel_event', json.dumps(receipt))

    def test_discovery_fts_has_no_sidecar_identity_even_in_mixed_fallback(self):
        self.writer.executescript((ROOT/'kb/discovery.sql').read_text())
        self.writer.executescript("""
            INSERT INTO discovery_source(source_id,edition_id,source_kind,discovery_status,text_status,
                ocr_status,updated_at) VALUES('manual','ed','pdf','complete','verified','none','2026-01-01');
            INSERT INTO discovery_record(discovery_id,source_id,edition_id,source_sha256,source_kind,locator,
                content,discovery_status,text_status,ocr_status,created_at)
                VALUES('d','manual','ed',lower(hex(zeroblob(32))),'pdf','page 2','bearing',
                       'complete','verified','none','2026-01-01');
        """)
        tools = ['facts','passage_source','passages','discovery_record']
        self.dispatch = catalog_dispatch({'fixture':{'tools':tools}},None)
        first = self.search(kinds=['discovery'])
        self.assertEqual(first['matches'][0]['id'],'d')
        self.assertIsNone(first['sources'][0]['cache_identity'])
        self.assertTrue(first['page']['snapshot'])
        mixed = self.search(kinds=['discovery','fact'])
        self.assertEqual(mixed['sources'][0]['index_cause'],'missing')
        self.assertIsNone(mixed['sources'][0]['cache_identity'])
        build_index(self.path)
        after = self.search(kinds=['discovery'],snapshot=first['page']['snapshot'])
        self.assertIsNone(after['sources'][0]['cache_identity'])
        indexed = self.search(kinds=['discovery','fact'])
        self.assertTrue(indexed['sources'][0]['cache_identity'])

    def test_discovery_catalog_pages_follow_one_ranked_order(self):
        self.writer.executescript((ROOT/'kb/discovery.sql').read_text())
        self.writer.execute("""
            INSERT INTO discovery_source(source_id,edition_id,source_kind,discovery_status,text_status,
                ocr_status,updated_at) VALUES('manual','ed','pdf','complete','verified','none','2026-01-01')
        """)
        self.writer.executemany("""
            INSERT INTO discovery_record(discovery_id,source_id,edition_id,source_sha256,source_kind,locator,
                content,discovery_status,text_status,ocr_status,created_at)
                VALUES(?,'manual','ed',lower(hex(zeroblob(32))),'pdf',?,?,'complete','verified','none','2026-01-01')
        """, [
            (f'd{8-page}', f'page {page}', 'bearing ' * (1 + page // 3))
            for page in range(8)
        ])
        self.writer.commit()
        self.dispatch = catalog_dispatch({'fixture':{'tools':[
            'facts', 'passage_source', 'passages', 'discovery_record',
        ]}}, None)
        build_index(self.path)

        for kinds in (['discovery'], ['discovery', 'fact']):
            with self.subTest(kinds=kinds):
                whole = self.search(kinds=kinds, page_size=100)
                expected = [row['id'] for row in whole['matches']]
                self.assertEqual(len(expected), 8 if kinds == ['discovery'] else 10)
                self.assertFalse(whole['page']['has_more'])
                self.assertLess(expected.index('d6'), expected.index('d7'))
                self.assertLess(expected.index('d7'), expected.index('d8'))
                for page_size in (1, 2, 3):
                    page = self.search(kinds=kinds, page_size=page_size)
                    token = page['page']['snapshot']
                    self.assertTrue(token)
                    seen = []
                    for offset in range(0, len(expected), page_size):
                        if offset:
                            page = self.search(kinds=kinds, page_size=page_size, offset=offset, snapshot=token)
                        self.assertEqual(page['page']['snapshot'], token)
                        self.assertEqual(page['page']['has_more'], offset + page_size < len(expected))
                        seen.extend(row['id'] for row in page['matches'])
                    self.assertEqual(len(set(seen)), len(seen), seen)
                    self.assertEqual(seen, expected)

        first = self.search(kinds=['discovery'])
        self.writer.execute("UPDATE discovery_source SET updated_at='2026-01-02' WHERE source_id='manual'")
        self.writer.commit()
        with self.assertRaisesRegex(ValueError, 'snapshot mismatch'):
            self.search(kinds=['discovery'], offset=1, snapshot=first['page']['snapshot'])

    def test_restricted_cache_and_empty_result(self):
        with patch('search_index._cache_path', side_effect=PermissionError('restricted')):
            fallback = self.search(term='term without a record')
            self.assertEqual(fallback['sources'][0]['index_cause'],'unavailable')
            self.assertIsNone(fallback['sources'][0]['cache_identity'])
            self.assertEqual(fallback['matches'], [])
            self.assertEqual(self.search(term='f3',mode='exact')['matches'][0]['id'],'f3')
        self.assertFalse(self.reader.in_transaction)
        self.assertFalse(_cache_path(self.path).exists())
