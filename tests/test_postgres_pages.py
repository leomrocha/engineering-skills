"""Resources, media records and pages of a server collection: each tool and each search gives the reply of the file.

The resources are records of the tracked file kb/engineering/engineering.sqlite3. The pages and the media records are invented for the named
cases: phrases, written forms, copies of one page, and a page that the index leaves out."""
import argparse
from contextlib import closing
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'kb'), str(ROOT / 'tests'), str(ROOT / 'benchmarks')]
import discovery  # noqa: E402
import postgres_fixture as fixture  # noqa: E402
import postgres_pages  # noqa: E402
import resource_store  # noqa: E402
import server_search  # noqa: E402
import test_postgres_reasoning as reasoning  # noqa: E402
import vector_index  # noqa: E402
from server_search import EL, compared  # noqa: E402
from word_rules import index_words  # noqa: E402

DRIVER, REASON = reasoning.DRIVER, fixture.server_reason()
TIME = '2026-01-01T00:00:00Z'
# (key, source, digest, page, title, text, status)
PAGES = [
    ('p1', 'manual', 'a', 1, 'Seals', 'A flexible coupling accommodates the misalignment of two shafts. Check the seal of the shaft each month.', 'ready'),
    ('p2', 'manual', 'a', 2, 'Naïve Größe', 'The ÉLÉVATION of the pump-housing and the café façade: state-of-the-art seals, 12.5 mm wide.', 'ready'),
    ('p3', 'copy', 'a', 1, 'Seals', 'A flexible coupling accommodates the misalignment of two shafts. Check the seal of the shaft each month.', 'ready'),
    ('p4', 'manual', 'a', 3, 'Contents', 'Seals ........ 1\nCouplings ........ 12\nShafts ........ 25\nBearings ........ 31\nPumps ........ 40', 'ready'),
    ('p5', 'manual', 'a', 4, 'Removed', 'This page holds the coupling of a removed chapter.', 'excluded'),
    ('p6', 'guide', 'b', 1, 'Shaft coupling', 'The coupling connects the shaft. The shaft coupling has two hubs. A coupling, a coupling and a coupling.', 'partial'),
    ('p7', 'guide', 'b', 2, 'Dichtung', 'Die Dichtung der Welle: 軸の密封 and the seal αβγ of the ﬁrst stage.', 'ready')]
MEDIA = [('m1', 'image', 'Drawing of the shaft seal', 'en'), ('m2', 'video', 'Assembly of the coupling', 'en'), ('m3', 'drawing', 'Zeichnung der Dichtung', 'de')]
RESOURCE_TABLES = ('resource_revision', 'resource_dates', 'protocol_step', 'resource_checklist', 'checklist_item', 'reasoning_comparison', 'protocol_branch', 'resource_detail')


def put(db, table, **row):
    db.execute(f"INSERT INTO {table}({','.join(row)}) VALUES({','.join('?' * len(row))})", list(row.values()))


def page(key, source, digest, number, title, text, status):
    return dict(discovery_id=key, source_id=source, edition_id='e', source_sha256=digest * 64, source_kind='pdf', page_number=number, locator=f'page {number}', title=title,
                source_title=source, metadata_text=f'{source} handbook', content=text, ngram_text=discovery._ngram_text(text), language='de' if key == 'p7' else 'en',
                discovery_status=status, text_status='native_text_verified', ocr_status='not_needed', created_at=TIME)


def add_records(path):
    """Add 25 real resources with their statements, the pages and the media records to a file."""
    with closing(sqlite3.connect(path)) as db, db:
        for name in ('discovery', 'media_reference', 'resources'):
            db.executescript((ROOT / f'kb/{name}.sql').read_text(encoding='utf-8'))
        db.execute('PRAGMA foreign_keys=OFF')
        db.execute('ATTACH ? AS real', (str(ROOT / 'kb/engineering/engineering.sqlite3'),))
        db.execute("""CREATE TEMP TABLE chosen AS SELECT resource_id FROM (SELECT DISTINCT resource_id FROM real.reasoning_comparison ORDER BY 1 LIMIT 15)
            UNION SELECT resource_id FROM (SELECT resource_id FROM real.resource_revision GROUP BY 1 HAVING count(*)>1 ORDER BY 1 LIMIT 10)""")
        columns = lambda schema, table: [row[1] for row in db.execute(f'PRAGMA {schema}.table_info({table})')]
        def copy(table, rule):
            names = ','.join(name for name in columns('main', table) if name in columns('real', table))
            db.execute(f'INSERT INTO main.{table}({names}) SELECT {names} FROM real.{table} WHERE {rule}')
        for table in RESOURCE_TABLES:
            copy(table, 'resource_id IN (SELECT resource_id FROM chosen)')
        copy('source_statement', 'statement_id IN (SELECT statement_id FROM main.resource_revision)')
        copy('document_section', 'section_id IN (SELECT section_id FROM main.source_statement) AND section_id NOT IN (SELECT section_id FROM main.document_section)')
        copy('document_edition', 'edition_id IN (SELECT edition_id FROM main.document_section) AND edition_id NOT IN (SELECT edition_id FROM main.document_edition)')
        copy('source_document', 'document_id IN (SELECT document_id FROM main.document_edition) AND document_id NOT IN (SELECT document_id FROM main.source_document)')
        for source, digest in {(row[1], row[2]) for row in PAGES}:
            put(db, 'discovery_source', source_id=source, edition_id='e', source_sha256=digest * 64, source_kind='pdf', title=source, discovery_status='ready',
                text_status='native_text_verified', ocr_status='not_needed', updated_at=TIME)
        for row in PAGES:
            put(db, 'discovery_record', **page(*row))
        statement, = db.execute('SELECT min(statement_id) FROM src_source_passage').fetchone()
        for key, kind, title, language in MEDIA:
            put(db, 'media_reference', media_reference_id=key, provider='invented', record_id=key, revision='', canonical_uri=f'urn:invented:{key}', media_type=kind,
                mime_type='text/plain', title=title, language=language, observed_at=TIME, source_statement_id=statement)
        for number, (start, text) in enumerate(((5000, 'Tighten the hub.'), (0, 'Place the coupling on the shaft.'))):
            put(db, 'media_segment', segment_id=f's{number}', media_reference_id='m2', segment_type='transcript', start_ms=start, end_ms=start + 10, text=text)
        db.commit()
        db.execute('DETACH real')
        resource_store.rebuild_resource_index(db)
        put(db, 'resource_snapshot', snapshot_id='invented', base_sha256='a' * 64, input_sha256='b' * 64, reviewer='test', reviewed_at=TIME, rights_basis='test', review_sha256='c' * 64)
        put(db, 'snapshot_export_seal', snapshot_id='invented', canonical_rows_sha256=resource_store.distribution_digest(db))      # each reader of resources asks for it


class PageCase(reasoning.PlaceCase):
    moved = (EL,)

    @classmethod
    def before(cls):
        path = cls.place.files[EL]
        add_records(path)
        built = cls.place.project.run('kb/search_index.py', 'build', '--db', str(path))
        if built.returncode:
            raise RuntimeError(built.stderr)
        with closing(sqlite3.connect(path)) as db:
            cls.resources = db.execute('SELECT resource_id, revision, kind, scope, goal FROM resource_revision ORDER BY 1, 2').fetchall()
            cls.compared_ids = [row[0] for row in db.execute('SELECT DISTINCT resource_id FROM reasoning_comparison ORDER BY 1')]

    def compare(self, calls):
        file, server = self.both(calls)
        for (name, args), one, two in zip(calls, file, server):
            with self.subTest(tool=name, **{key: value for key, value in args.items() if key != 'kb'}):
                one, two = compared(name, one, two)
                self.assertEqual(one, two)
        return server

    def refill(self):
        """(rows of the page tables as the triggers keep them, rows after a new fill)."""
        db, schema = self.place.server.db, self.place.schema(EL)
        rows = lambda: [db.execute(f'SELECT * FROM {schema}.{table} ORDER BY 1, 2').fetchall() for table in ('kb_page', 'kb_page_word')]
        kept = rows()
        db.execute(f'TRUNCATE {schema}.kb_page, {schema}.kb_page_word; SELECT {schema}.kb_page_add(NULL); SELECT {schema}.kb_resource_add(NULL)')
        return kept, rows()


@unittest.skipIf(REASON, REASON)
class Tools(PageCase):
    def test_each_tool_gives_the_record_of_the_file(self):
        ident, revision, kind, scope, goal = self.resources[0]
        calls = [('get', dict(kb=EL, id=ident)), ('get', dict(kb=EL, id=ident, rev=revision)), ('get', dict(kb=EL, id='absent')), ('source', dict(kb=EL, id=ident)),
                 ('source', dict(kb=EL, id='absent')), ('discover', dict(kb=EL)), ('discover', dict(kb=EL, term=goal)), ('discover', dict(kb=EL, term=goal.split()[0][:4] + '*')),
                 ('discover', dict(kb=EL, kind=kind)), ('discover', dict(kb=EL, term='absentword')), ('select', dict(kb=EL, kind=kind, scope=scope, goal=goal)),
                 ('select', dict(kb=EL, kind=kind, scope='another scope', goal=goal)), ('media_record', dict(kb=EL, id='m2')), ('media_record', dict(kb=EL, id='absent')),
                 ('discovery_record', dict(kb=EL, source_id='manual', record_id='p2')), ('discovery_record', dict(kb=EL, source_id='manual')),
                 ('discovery_record', dict(kb=EL, source_id='absent')), *(('evaluate', dict(kb=EL, id=ident, facts={})) for ident in self.compared_ids[:5])]
        server = self.compare(calls)
        self.assertEqual(server[0]['result']['id'], ident)
        self.assertIn('p2', json.dumps(server[14]))

    def test_the_list_of_the_tools_and_the_statistics_name_the_records_of_the_server(self):
        file, server = self.both([('list_kbs', {})])
        tools = [next(row['tools'] for row in reply[0] if row['kb'] == EL) for reply in (file, server)]
        self.assertEqual(*map(sorted, tools))
        with self.on_files():
            counts = self.place.project.statistics(**DRIVER)
        found = self.place.project.statistics(**DRIVER)
        name = lambda value: json.dumps(value)
        self.assertIn('discovery', name(found))
        self.assertNotIn('kinds_not_supported', name(found) + name(counts))


    def test_the_retrieval_of_the_harness_reads_the_server(self):
        from harness import knowledge_retrieval
        from harness.state import Store
        import mcp_catalog
        project = self.place.project
        def read():
            with patch.dict(os.environ, project.environment(**DRIVER), clear=True), patch.object(mcp_catalog, 'launch_paths', return_value=(project.catalog, project.data)):
                store = Store(project.root)
                return (knowledge_retrieval.find_records(store, [EL, 'absent'], 'relay coil', seconds=reasoning.HOUR),
                        knowledge_retrieval.read_record(store, EL, 'statement_source', 'st-coil', seconds=reasoning.HOUR))
        with self.on_files():
            files = read()
        (found, record), names = read(), lambda reply: [row['locator'] for row in reply['matches']]
        self.assertEqual(names(files[0]), names(found))
        self.assertIn(f'knowledge:{EL}:statement_source:st-coil', names(found))
        self.assertIn(dict(kb='absent', status='source absent'), found['unavailable'])
        self.assertEqual((record['status'], record['record']['statement_text']), ('read', files[1]['record']['statement_text']))


@unittest.skipIf(REASON, REASON)
class Searches(PageCase):
    KINDS = ('resource', 'media', 'discovery')

    def test_a_search_of_each_kind_gives_the_order_of_the_file(self):
        terms = ['coupling', 'shaft coupling', '"flexible coupling"', 'elevation', 'cafe facade', 'Grosse', 'naive', 'pump-housing', 'state of the art', '密封', '軸の', 'αβγ', 'first',
                 '12.5 mm', 'Dichtung', 'misalig*', 'handbook', 'removed', 'absentword', 'seal of the shaft', self.resources[0][4], self.resources[1][0]]
        terms.append('Which coupling of the shaft does the handbook name for ' + ' '.join(f'case {number}' for number in range(20)))      # more than LONG_QUERY_WORDS words
        self.compare([('search_kbs', dict(sources=[EL], term=term, page_size=0)) for term in terms] +
                     [('search_kbs', dict(sources=[EL], term=term, kinds=[kind], page_size=0)) for kind in self.KINDS for term in ('coupling', 'shaft', 'requirement', '')] +
                     [('search_kbs', dict(sources=[EL], term=term, mode=mode, page_size=0)) for mode, term in (
                         ('exact', 'p1'), ('exact', 'm2'), ('exact', self.resources[0][0]), ('substring', 'uplin'), ('substring', 'dichtu'), ('phrase', 'coupling and a coupling'),
                         ('prefix', 'coup'), ('wildcard', 'cou*ing'), ('typo', 'copuling'))])

    def test_the_filters_of_the_pages_and_of_the_media_records(self):
        self.compare([('search_kbs', dict(sources=[EL], term='coupling', page_size=0, **more)) for more in (
            dict(source_id='guide'), dict(source_kind='pdf', kinds=['discovery']), dict(discovery_status='partial'), dict(language='de'), dict(media_types=['video']),
            dict(edition_id='e'), dict(text_status='absent'))] + [('search_kbs', dict(sources=[EL], term='coupling', page_size=1, offset=place)) for place in range(4)])


@unittest.skipIf(REASON, REASON)
class Changes(PageCase):
    """The triggers and the row rules of the page tables."""

    def ids(self, term, *kinds):
        return [row['id'] for row in self.place.ask([('search_kbs', dict(sources=[EL], term=term, kinds=kinds or ['discovery'], page_size=0))])[0][0]['matches']]

    def test_the_triggers_keep_the_words_of_each_change(self):
        db, schema = self.place.server.db, self.place.schema(EL)
        for name, change in (('load', 'SELECT 1'), ('update', "UPDATE {0}.discovery_record SET content='A turnbuckle holds the wire.', title='Wires' WHERE discovery_id='p6'"),
                             ('delete', "DELETE FROM {0}.discovery_record WHERE discovery_id='p7'"), ('detail', "DELETE FROM {0}.resource_detail WHERE resource_id=(SELECT min(resource_id) FROM {0}.resource_detail)"),
                             ('moved detail', "UPDATE {0}.resource_detail SET resource_id=(SELECT max(resource_id) FROM {0}.resource_revision), property_name='moved' "
                              "WHERE (resource_id,revision,property_name)=(SELECT resource_id,revision,property_name FROM {0}.resource_detail ORDER BY 1,2,3 LIMIT 1)"),
                             ('statement', "UPDATE {0}.source_statement SET statement_text='The turnbuckle needs a check.' WHERE statement_id=(SELECT min(statement_id) FROM {0}.resource_revision)"),
                             ('truncate', 'TRUNCATE {0}.discovery_record'), ('no resource', 'TRUNCATE {0}.resource_revision CASCADE')):
            with self.subTest(name), db.transaction(force_rollback=True):
                db.execute(f"SELECT set_config('engineering_skills.generation', generation::text, true), set_config('engineering_skills.revision', 'test', true) FROM {schema}.kb_state")
                db.execute(change.format(schema))
                kept, filled = self.refill()
                self.assertEqual(kept, filled)
                self.assertTrue(all(kept))

    def test_a_row_rule_hides_a_page_and_its_words(self):
        db, schema, reader = self.place.server.db, self.place.schema(EL), self.place.reader
        self.assertIn('p2', self.ids('elevation'))
        hidden, resource = "discovery_id='p2'", self.resources[0][0]
        for table, rule in (('discovery_record', hidden), ('resource_revision', f"resource_id='{resource}'")):
            db.execute(f'ALTER TABLE {schema}.{table} ENABLE ROW LEVEL SECURITY; CREATE POLICY seen ON {schema}.{table} FOR SELECT TO {reader} USING (({rule}) IS NOT TRUE)')
            self.addCleanup(db.execute, f'DROP POLICY seen ON {schema}.{table}; ALTER TABLE {schema}.{table} DISABLE ROW LEVEL SECURITY')
        self.assertEqual(self.ids('elevation'), [])
        self.assertTrue(self.ids('coupling'))
        self.assertNotIn(resource, self.ids(resource, 'resource'))
        with db.transaction():
            db.execute(f'SET LOCAL ROLE {reader}')
            self.assertEqual(db.execute(f"SELECT count(*) FROM {schema}.kb_page_word WHERE word='elevation'").fetchone()[0], 0)
            self.assertEqual(db.execute(f'SELECT count(*) FROM {schema}.kb_page WHERE record > 0').fetchone()[0], len(PAGES) - 1)
        replies = self.place.ask([('get', dict(kb=EL, id=resource)), ('discovery_record', dict(kb=EL, source_id='manual', record_id='p2'))])[0]
        self.assertTrue(all(isinstance(reply, str) or 'ÉLÉVATION' not in json.dumps(reply, ensure_ascii=False) for reply in replies), replies)

    def test_a_page_that_the_server_does_not_hold_and_a_page_outside_64_bits(self):
        """The reply names the refusal of a page at the load as a possible cause. A page number of any size shows no statement of the server."""
        (absent, *_), (large, *_) = (self.place.ask([('discovery_record', dict(kb=EL, source_id='manual', edition_id='e', page=page))])[0] for page in (99, 2 ** 70))
        self.assertEqual(absent['result']['status'], 'record-missing')
        self.assertIn('refuses a record with a NUL character', absent['result']['reason'])
        self.assertIn('page must be a positive physical page number', large)
        self.assertNotIn('SELECT', large)

    def test_a_search_names_the_kinds_that_the_role_has_no_right_to_read(self):
        """The other kinds answer. Without this statement the reply reads as a search of every kind."""
        db, schema, reader = self.place.server.db, self.place.schema(EL), self.place.reader
        ask = lambda *kinds: self.place.ask([('search_kbs', dict(sources=[EL], term='coupling', page_size=0, **(dict(kinds=list(kinds)) if kinds else {})))])[0][0]
        found = {row['kind'] for row in ask()['matches']}
        self.assertLessEqual({'discovery', 'media'}, found)
        for table, kind in (('media_reference', 'media'), ('media_segment', 'media'), ('discovery_record', 'discovery'), ('resource_revision', 'resource'), ('resource_detail', None)):
            with self.subTest(table=table):
                db.execute(f'REVOKE SELECT ON {schema}.{table} FROM {reader}')
                try:
                    every, own, other = ask(), ask(kind or 'resource'), ask('statement')
                finally:
                    db.execute(f'GRANT SELECT ON {schema}.{table} TO {reader}')
                state = every['sources'][0]
                self.assertEqual({row['kind'] for row in every['matches']}, found - {kind})
                self.assertIn(f'no right to read {"the kinds " + kind if kind else table}', state['reason'])
                self.assertEqual(state.get('kinds_not_supported'), [kind] if kind else None)
                if kind:
                    self.assertEqual((own['matches'], own['sources'][0]['outcome'], own['sources'][0]['kinds_not_supported']), ([], 'incomplete', [kind]))
                self.assertIsNone(other['sources'][0].get('reason'))
        self.assertIsNone(ask()['sources'][0].get('reason'))

    def test_a_row_rule_on_the_details_hides_their_words_and_no_resource(self):
        db, schema, reader = self.place.server.db, self.place.schema(EL), self.place.reader
        rows = db.execute(f'SELECT resource_id, revision, property_name, property_value FROM {schema}.resource_detail ORDER BY 1, 2, 3').fetchall()
        others = db.execute(f"""SELECT string_agg(concat_ws(' ', r.resource_id, r.title, r.goal, r.scope, s.statement_text), ' ') FROM {schema}.resource_revision r
            JOIN {schema}.source_statement s USING(statement_id)""").fetchone()[0]
        words = lambda text: set(index_words(text.lower()))
        (ident, revision, name, value), word = next((row, word) for row in rows for word in sorted(words(row[3])) if len(word) > 6 and word.isalpha()
                                                    and word not in words(others) and not any(word in words(other[3]) for other in rows if other != row))
        discover = lambda term: [row['id'] for row in self.place.ask([('discover', dict(kb=EL, term=term))])[0][0]['result']]
        title, = db.execute(f'SELECT title FROM {schema}.resource_revision WHERE resource_id=%s AND revision=%s', [ident, revision]).fetchone()
        self.assertEqual(discover(word), [ident])
        db.execute(f"""ALTER TABLE {schema}.resource_detail ENABLE ROW LEVEL SECURITY; CREATE POLICY seen ON {schema}.resource_detail FOR SELECT TO {reader}
            USING (NOT (resource_id='{ident}' AND revision={revision} AND property_name='{name}'))""")
        self.addCleanup(db.execute, f'DROP POLICY seen ON {schema}.resource_detail; ALTER TABLE {schema}.resource_detail DISABLE ROW LEVEL SECURITY')
        self.assertEqual(discover(word), [])
        self.assertIn(ident, discover(title))       # the visible words still find it
        with db.transaction():
            db.execute(f'SET LOCAL ROLE {reader}')
            self.assertEqual(db.execute(f'SELECT count(*) FROM {schema}.kb_page_word WHERE record < 0 OR word=%s', [word]).fetchone()[0], 0)
            self.assertEqual(db.execute(f'SELECT count(*) FROM {schema}.kb_page WHERE record < 0').fetchone()[0], 0)

    def test_a_writer_corrects_the_trigger_and_the_row_rule_of_an_earlier_program(self):
        db, schema = self.place.server.db, self.place.schema(EL)
        source = lambda: db.execute("SELECT prosrc FROM pg_proc WHERE proname='kb_resource_change' AND pronamespace=%s::regnamespace", [schema]).fetchone()[0]
        present = source()
        db.execute(f"CREATE OR REPLACE FUNCTION {schema}.kb_resource_change() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RETURN NULL; END $$; "
                   f"DROP POLICY kb_visible ON {schema}.kb_page_word; CREATE POLICY kb_visible ON {schema}.kb_page_word FOR SELECT USING (true); DELETE FROM {schema}.kb_page_word WHERE record < 0")
        self.place.load('load', EL, self.place.files[EL].with_suffix('.json'))
        self.assertEqual(source(), present)
        self.assertNotEqual(db.execute("SELECT qual FROM pg_policies WHERE schemaname=%s AND tablename='kb_page_word' AND policyname='kb_visible'", [schema]).fetchone()[0], 'true')
        self.assertEqual(*self.refill())

    def test_no_question_opens_a_sqlite_database(self):
        """The words of a question come from the server, also for a letter with a diacritic."""
        import test_postgres_search as search
        project = self.place.project
        calls = [('discover', dict(kb=EL, term='façade')), ('search_kbs', dict(sources=[EL], term='élévation', page_size=0)), ('discovery_record', dict(kb=EL, source_id='manual'))]
        lines = [dict(jsonrpc='2.0', id=0, method='initialize', params=dict(protocolVersion='2025-06-18', capabilities={}, clientInfo=dict(name='test', version='1'))),
                 dict(jsonrpc='2.0', method='notifications/initialized'),
                 *(dict(jsonrpc='2.0', id=number, method='tools/call', params=dict(name=name, arguments=args)) for number, (name, args) in enumerate(calls, 1))]
        done = subprocess.run([sys.executable, '-B', '-c', search.WATCHED, str(ROOT), 'mcp', *project.places()], cwd=project.root, env=project.environment(**DRIVER), text=True,
                              input=''.join(json.dumps(line) + '\n' for line in lines), capture_output=True, timeout=fixture.LIMIT)
        replies = [json.loads(line)['result'] for line in done.stdout.splitlines()][1:]
        self.assertEqual([reply.get('isError', False) for reply in replies], [False] * len(calls), done.stdout[-3000:])
        self.assertIn('p2', done.stdout)
        self.assertEqual(re.findall(r'^opened (.*)$', done.stderr, re.M), [], done.stderr[-2000:])

    def test_a_writer_gives_the_tables_to_a_collection_of_an_earlier_program(self):
        db, schema = self.place.server.db, self.place.schema(EL)
        db.execute(f"""DROP TABLE {schema}.kb_page, {schema}.kb_page_word; DROP FUNCTION {schema}.kb_page_add, {schema}.kb_resource_add, {schema}.kb_page_change, {schema}.kb_resource_change,
            {schema}.kb_page_none, {schema}.kb_page_words, {schema}.kb_letters, {schema}.kb_pages_open CASCADE""")
        calls = [('discover', dict(kb=EL, term='coupling')), ('search_kbs', dict(sources=[EL], term='coupling', page_size=0)), ('discovery_record', dict(kb=EL, source_id='manual'))]
        self.assertIsInstance(self.place.ask(calls)[0][0], str)         # the tool needs the page tables
        self.place.load('load', EL, self.place.files[EL].with_suffix('.json'))
        self.compare(calls)


@unittest.skipIf(REASON, REASON)
class Meaning(PageCase):
    """The search by meaning over all six kinds, with the invented model of tests/test_postgres_reasoning.py. The words of the terms stand in the pages."""
    values, ask = staticmethod(reasoning.Vectors.values), reasoning.Vectors.ask

    def setUp(self):
        db = self.place.server.db
        if not db.execute("SELECT 1 FROM pg_available_extensions WHERE name='vector'").fetchone():
            self.skipTest('the test server has no extension vector')
        db.execute('CREATE EXTENSION IF NOT EXISTS vector')
        self.schema = self.place.schema(EL)
        with closing(sqlite3.connect(self.kept / f'{EL}.sqlite3')) as source:
            source.row_factory = sqlite3.Row
            for kind, ident, revision, title, body in vector_index.record_texts(source, vector_index.KINDS, 'complete'):
                for number, part in enumerate(part for one in (body if isinstance(body, tuple) else (body,)) for part in vector_index.text_parts(title, one)):
                    digest = hashlib.sha256(part.encode()).digest()[:16]
                    db.execute(f'INSERT INTO {self.schema}.kb_text_vector VALUES(%s,%s,3,%s,%s) ON CONFLICT DO NOTHING', ('invented', 'd1', digest, self.values(part)))
                    db.execute(f'INSERT INTO {self.schema}.kb_text_part VALUES(%s,%s,%s,%s,%s,%s)', (kind, ident, revision if kind == 'resource' else 0, number, digest, 'complete'))

    def test_the_order_that_the_server_joins_is_the_order_of_the_readers(self):
        """A row rule that hides nothing makes the readers join the two orders, as they do for a file."""
        asks = [dict(term=term, **more) for term in ('noise of the motor', '12.5 mm coupling', 'st-fuse', 'Shaft coupling')
                for more in (dict(mode='hybrid'), dict(mode='hybrid', page_size=3, offset=2))]
        asks += [dict(term='5 mΩ relay coil', mode='semantic'), dict(term='handbook of the shaft', kinds=['resource', 'media', 'discovery'], mode='hybrid')]
        joined = [self.ask(**args) for args in asks]
        db = self.place.server.db
        db.execute(f"ALTER TABLE {self.schema}.source_statement ENABLE ROW LEVEL SECURITY; CREATE POLICY seen ON {self.schema}.source_statement USING (true)")
        self.addCleanup(db.execute, f'DROP POLICY seen ON {self.schema}.source_statement; ALTER TABLE {self.schema}.source_statement DISABLE ROW LEVEL SECURITY')
        for args, one in zip(asks, joined):
            with self.subTest(**args):
                other = self.ask(**args)
                keep = lambda reply: server_search.plain([reply['outcome'], reply['page']['total'], reply['page']['has_more'], reply['matches']])
                self.assertEqual(keep(one), keep(other))
        self.assertEqual({row['kind'] for row in joined[0]['matches']}, set(vector_index.KINDS) - {'fact'})      # no fact has a language


class WithoutServer(unittest.TestCase):
    def test_the_question_command_names_each_question_that_got_better_or_worse(self):
        row = lambda equal, outcome, rank: dict(equal=equal, order=equal, file=dict(outcome='complete', rank=1), server=dict(outcome=outcome, rank=rank))
        before = {name: row(True, 'complete', 2) for name in ('order', 'time', 'rank', 'same')}
        now = {'order': row(False, 'complete', 2), 'time': row(True, 'incomplete', 2), 'rank': row(True, 'complete', 1), 'same': row(True, 'complete', 2), 'new': row(False, 'complete', None)}
        better, worse = server_search.changed(before, now)
        self.assertEqual([[line.partition(':')[0] for line in rows] for rows in (better, worse)], [['rank'], ['order', 'order', 'time']])
        self.assertEqual(server_search.changed(now, before)[1][:1], ['rank: server rank 1, now 2'])

    def test_the_question_command_keeps_two_questions_with_one_title_and_names_a_question_of_one_report(self):
        """A dictionary of titles kept 307 rows for 308 questions, and a question that only one report held left no line."""
        replies = [dict(outcome='complete', matches=[]), dict(outcome='incomplete', matches=[])]
        report = server_search.report_of(['one', 'one'], [('search_kbs', {})] * 2, [None, None], dict(server=(replies, [0.1, 0.1])))
        self.assertEqual({title: row['server']['outcome'] for title, row in report.items()}, {'one': 'complete', 'one (2)': 'incomplete'})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'earlier.json'
            path.write_text(json.dumps({'one': report['one'], 'removed': report['one']}))
            with patch('sys.stdout', new=io.StringIO()) as out:
                self.assertFalse(server_search.told(argparse.Namespace(report=None, earlier=path), report))
        self.assertIn('only the earlier report holds the question, so no comparison exists: removed', out.getvalue())
        self.assertIn('only this report holds the question, so no comparison exists: one (2)', out.getvalue())

    def test_the_question_command_compares_the_scores_with_their_known_difference(self):
        file, server = dict(similarity=0.123456, record=[dict(relevance=0.9829550)]), dict(similarity=0.123457, record=[dict(relevance=0.9829546)])
        self.assertEqual(*server_search.compared('search_kbs', file, server))
        self.assertNotEqual(*server_search.compared('search_kbs', file, dict(server, similarity=0.1235)))

    def test_the_words_of_each_character_are_those_of_the_page_index_of_a_file(self):
        import test_postgres_search as search
        texts = search.raw_texts(64)
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute("CREATE VIRTUAL TABLE page USING fts5(text, tokenize='unicode61 remove_diacritics 2')")
            db.execute("CREATE VIRTUAL TABLE word USING fts5vocab(page, 'instance')")
            db.executemany('INSERT INTO page(rowid, text) VALUES(?, ?)', enumerate(texts))
            found = [[] for _ in texts]
            for number, term in db.execute('SELECT doc, term FROM word ORDER BY doc, "offset"'):
                found[number].append(term)
        single, marks = postgres_pages.folds()       # kb_page_words folds the letters with these two lists
        table = {**{ord(char): small for char, small in single.items()}, **dict.fromkeys(map(ord, marks))}
        for number, (text, words) in enumerate(zip(texts, found)):
            self.assertEqual(index_words(text.translate(table)), words, number)
            if text.isascii():
                self.assertEqual(index_words(text.lower()), words, number)

    def test_the_character_pairs_stand_as_one_run_of_letters(self):
        self.assertEqual(postgres_pages.letters('ab bc cd xy'.split()), ' abcd xy')
        self.assertEqual(postgres_pages.ranges('abdé'), '\\u0061-\\u0062\\u0064\\u00e9')


if __name__ == '__main__':
    unittest.main()
