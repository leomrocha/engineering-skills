"""Each route of the local server through its complete application, with one invented knowledge base and no browser."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
try:
    from starlette.testclient import TestClient

    import local_ui
except ImportError as exc:
    raise unittest.SkipTest(f'not verified: the routes of the local server, {exc.name} is absent')

PICTURE = bytes(range(256)) * 4
URL = 'http://127.0.0.1:8765'
SEARCH = dict(term='gasket', sources=['fixture'], page_size=5)
MCP_HEADERS = {'accept': 'application/json, text/event-stream'}


def create(path):
    with closing(sqlite3.connect(path)) as db, db:
        for name in ('schema.sql', 'ontology.sql', 'media_reference.sql'):
            db.executescript((ROOT / 'kb' / name).read_text(encoding='utf-8'))
        db.executescript("""
            INSERT INTO source_document(document_id,issuer,title) VALUES('D1','Fixture','Gasket guide');
            INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url)
                VALUES('E1','D1','1','fixture','https://example.org/doc');
            INSERT INTO document_section(section_id,edition_id,locator) VALUES('SEC1','E1','Page 1');
            INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition)
                VALUES('S1','SEC1','definition','The source holds pictures.','fixture','','active','fixture');
            INSERT INTO src_source_passage(passage_id,section_id,locator,summary)
                VALUES('P1','SEC1','PDF p. 1','The gasket needs a flat face.');
        """)
        db.executemany("""INSERT INTO media_reference(media_reference_id,provider,record_id,canonical_uri,media_type,mime_type,title,
                              language,observed_at,source_statement_id,local_path)
                          VALUES(?,'fixture',?,?,'image','image/png','Picture','en','2026-12-16','S1',?)""",
                       [(ident, ident, 'https://example.org/' + ident, local) for ident, local in
                        (('picture', 'scan.png'), ('link', 'link.png'), ('folder-link', 'folder/secret.png'),
                         ('gone', 'gone.png'), ('no-file', None))])


class LocalServerRoutes(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        media, project = self.root / 'media', self.root / 'project'
        media.mkdir()
        project.mkdir()
        (media / 'scan.png').write_bytes(PICTURE)
        (self.root / 'secret.png').write_bytes(b'SECRET')
        (media / 'link.png').symlink_to(self.root / 'secret.png')
        (media / 'folder').symlink_to(self.root)
        create(self.root / 'fixture.sqlite3')
        (self.root / 'catalog.json').write_text(json.dumps(dict(fixture='fixture.sqlite3')), encoding='utf-8')
        environment = {name: value for name, value in os.environ.items()
                       if name not in ('ENGINEERING_SKILLS_BINDING', 'ENGINEERING_SKILLS_RUNTIME')}
        environment.update(HOME=str(self.root / 'home'), XDG_STATE_HOME=str(self.root / 'state'),
                           XDG_CONFIG_HOME=str(self.root / 'config'), XDG_CACHE_HOME=str(self.root / 'cache'))
        coordinator = local_ui.coordinator
        for change in (patch.dict(os.environ, environment, clear=True),
                       # The server reads the invented knowledge base. The data root holds no database of the package.
                       patch.object(local_ui, 'coordinator', lambda _, query: coordinator(
                           self.root / 'catalog.json', query, self.root, project=project))):
            change.start()
            self.addCleanup(change.stop)
        self.client = self.open(media)

    def open(self, media):
        client = TestClient(local_ui.application(8765, media), base_url=URL)
        client.__enter__()
        self.addCleanup(client.__exit__, None, None, None)
        return client

    def call(self, name, **arguments):
        reply = self.client.post('/api/call', json=dict(name=name, arguments=arguments))
        self.assertEqual(reply.status_code, 200, reply.text)
        return reply.json()

    def mcp(self, method, **params):
        reply = self.client.post('/mcp', json=dict(jsonrpc='2.0', id=7, method=method, params=params), headers=MCP_HEADERS)
        self.assertEqual(reply.status_code, 200, reply.text)
        return reply.json()['result']

    def media(self, ident, client=None, **headers):
        return (client or self.client).get('/media', params=dict(kb='fixture', id=ident), headers=headers)

    def test_the_page_and_an_mcp_client_get_one_result_and_the_activity_list_holds_both_calls(self):
        page = self.call('search_kbs', **SEARCH)
        found = page['reply']['structuredContent']['result']
        self.assertEqual([(row['kind'], row['id']) for row in found['matches']], [('passage', 'P1')])
        self.assertIn('search_kbs', {tool['name'] for tool in self.mcp('tools/list')['tools']})
        self.assertEqual(self.mcp('tools/call', name='search_kbs', arguments=SEARCH)['structuredContent']['result'], found)
        rows = self.client.get('/api/activity').json()
        self.assertEqual([(row['origin'], row['tool'], row['args'], row['outcome'], row['retained']) for row in rows],
                         [(origin, 'search_kbs', SEARCH, 'complete', True) for origin in ('MCP', 'Browser')])
        self.assertEqual((rows[1]['id'], rows[1]['events'][0]['label'], rows[1]['events'][-1]['label'], rows[1]['events'][-1]['matches']),
                         (page['id'], 'Request received', 'Reply ready', 1))
        self.assertEqual(self.client.get('/api/replies/' + page['id']).json(), page['reply'])
        absent = self.client.get('/api/replies/absent')
        self.assertEqual((absent.status_code, absent.text), (404, 'Original reply unavailable'))

    def test_a_search_names_the_knowledge_base_that_it_did_not_find_and_keeps_the_other_matches(self):
        reply = self.call('search_kbs', **dict(SEARCH, sources=['fixture', 'absent']))['reply']
        found = reply['structuredContent']['result']
        self.assertEqual(([row['id'] for row in found['matches']], found['outcome']), (['P1'], 'incomplete'))
        named, = [row for row in found['sources'] if row['kb'] == 'absent']
        self.assertTrue(named['reason'])
        self.assertIn(json.dumps(named['reason']), reply['content'][0]['text'])
        self.assertEqual(self.client.get('/api/activity').json()[0]['outcome'], 'incomplete')

    def test_a_failed_call_names_its_cause_and_a_later_call_works(self):
        failed = self.call('absent')
        self.assertEqual((failed['reply']['isError'], failed['reply']['content'][0]['text']), (True, 'Unknown tool'))
        row, = self.client.get('/api/activity').json()
        self.assertEqual((row['outcome'], row['events'][-1]['reason']), ('error', 'Unknown tool'))
        self.assertFalse(self.call('search_kbs', **SEARCH)['reply']['isError'])

    def test_another_host_another_origin_and_another_body_get_no_reply(self):
        for path in ('/', '/api/activity', '/media?kb=fixture&id=picture'):
            for headers in (dict(host='example.org:8765'), dict(host='localhost.example.org:8765'),
                            dict(origin='http://example.org'), dict(origin='null')):
                with self.subTest(path=path, headers=headers):
                    self.assertEqual(self.client.get(path, headers=headers).status_code, 403)
            self.assertEqual(self.client.get(path, headers=dict(origin=URL)).status_code, 200)
        self.assertEqual(self.client.post('/mcp', json={}, headers=dict(MCP_HEADERS, origin='http://example.org')).status_code, 403)
        for body, kind, status in (('{}', 'text/plain', 415), ('{', 'application/json', 400), ('[]', 'application/json', 400),
                                   ('{"name": "list_kbs", "arguments": []}', 'application/json', 400)):
            with self.subTest(body=body):
                self.assertEqual(self.client.post('/api/call', content=body, headers={'content-type': kind}).status_code, status)
        self.assertEqual(self.client.get('/api/activity').json(), [])

    def test_a_media_range_ends_at_the_end_of_the_file(self):
        whole = self.media('picture')
        self.assertEqual((whole.status_code, whole.content, whole.headers['content-type']), (200, PICTURE, 'image/png'))
        for asked, start, end in (('bytes=0-9', 0, 9), ('bytes=1000-', 1000, 1023), ('bytes=-24', 1000, 1023),
                                  ('bytes=0-5000', 0, 1023), ('bytes=1000-5000', 1000, 1023)):
            with self.subTest(asked=asked):
                part = self.media('picture', range=asked)
                self.assertEqual((part.status_code, part.headers['content-range'], part.headers['content-length'], part.content),
                                 (206, f'bytes {start}-{end}/1024', str(end - start + 1), PICTURE[start:end + 1]))
        for asked in ('bytes=5000-', 'bytes=9-0', 'lines=0-1'):
            with self.subTest(asked=asked):
                part = self.media('picture', range=asked)
                self.assertEqual((part.status_code, part.headers['content-range']), (416, 'bytes */1024'))

    def test_a_media_record_without_a_readable_file_gives_the_cause_and_no_other_file(self):
        for ident, cause in (('link', 'Local media unavailable: .*symbolic links'), ('folder-link', 'Local media unavailable: .*symbolic links'),
                             ('gone', 'Local media unavailable: .'),
                             ('no-file', 'This record has no local media reference'), ('absent', 'Local media unavailable: .')):
            with self.subTest(ident=ident):
                reply = self.media(ident)
                self.assertEqual(reply.status_code, 404)
                self.assertRegex(reply.text, cause)
                self.assertNotIn(b'SECRET', reply.content)
        reply = self.media('picture', self.open(None))
        self.assertEqual((reply.status_code, reply.text), (404, 'Local media preview is not configured'))
        self.assertEqual(self.media('picture').status_code, 200)

    def test_the_journal_keeps_an_active_call_and_the_last_50_finished_calls(self):
        journal = local_ui.Journal()
        active = journal.begin('Browser', 'get', {}, None)
        for number in range(52):
            key = journal.begin('Browser', 'get', {}, None)
            journal.finish(key, {}, dict(number=number), 'complete', 100)
        self.assertEqual(len(journal.snapshot()), 51)
        self.assertIn(active, journal.entries)
        self.assertTrue(journal.entries[key]['retained'])
        key = journal.begin('Browser', 'get', {}, None)
        journal.finish(key, {}, dict(), 'complete', 33 * 1024 * 1024)
        self.assertFalse(journal.entries[key]['retained'])


if __name__ == '__main__':
    unittest.main()
