"""The writer of a collection and the server form of its SQL, without a server. Invented records in disposable folders."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import postgres_fixture as fixture  # noqa: E402

import collection_store  # noqa: E402
import ontology  # noqa: E402
import sqlite_forms  # noqa: E402

KB = 'software-engineering'
FACT = dict(facts=[dict(triple=['software pool', 'states', '30 connections'], object_kind='literal', passage_id='psg-pool')])
SCRIPTS = ('schema.sql', 'ontology.sql', 'discovery.sql', 'media_reference.sql', 'resources.sql', 'source_representation.sql')


def tables_of(script):
    return [sqlite_forms.parse_table(text) for text in sqlite_forms.script(script)
            if text.upper().startswith('CREATE TABLE')]


class Layout(unittest.TestCase):
    def test_each_table_of_the_layer_has_the_columns_and_references_of_sqlite(self):
        import postgres_writer
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript((fixture.ROOT / 'kb/schema.sql').read_text() + (fixture.ROOT / 'kb/ontology.sql').read_text())
            tables, left = sqlite_forms.layout(db)
            self.assertEqual({row['kind'] for row in left} - {'view', 'trigger', 'virtual table'}, set())
            self.assertEqual(sqlite_forms.resolve(tables), [])
            self.assertGreater(len(tables), 40)
            for name, table in tables.items():
                with self.subTest(name):
                    self.assertEqual([(c['name'], int(c['notnull']), c['default'], c['key']) for c in table['columns']],
                                     [row[1:2] + row[3:] for row in db.execute(f'PRAGMA table_info({name})')])
                    found = {}
                    for number, _, parent, column, *_, delete, _ in db.execute(f'PRAGMA foreign_key_list({name})'):
                        found.setdefault(number, (parent, [], delete))[1].append(column)
                    self.assertEqual(sorted((parent, columns, table['deletes'].get(tuple(columns), 'NO ACTION')) for columns, parent, _ in table['references']),
                                     sorted((parent, columns, delete) for parent, columns, delete in found.values()))
                    self.assertEqual([text for text in table['checks'] if sqlite_forms.check_text(text) is None], [])
        self.assertTrue(set(postgres_writer.OWN_TABLES).isdisjoint(tables))

    def test_each_script_of_the_package_has_a_form(self):
        for name in SCRIPTS:
            with self.subTest(name):
                self.assertTrue(tables_of((fixture.ROOT / 'kb' / name).read_text()))

    def test_unusual_tables(self):
        table, = tables_of('CREATE TABLE "My ""Table"(\n "a b" INTEGER PRIMARY KEY, -- note, with (signs\n [c] TEXT DEFAULT \'x,)\', '
                           'd, e NUMERIC(4,2) CHECK(e > 0), FOREIGN KEY([c]) REFERENCES other(id) ON DELETE SET NULL)')
        self.assertEqual((table['name'], [(c['name'], c['kind']) for c in table['columns']], table['deletes']),
                         ('My "Table', [('a b', 'bigint'), ('c', 'text'), ('d', 'bytea'), ('e', 'bigint')], {('c',): 'SET NULL'}))
        with self.assertRaises(sqlite3.NotSupportedError):
            tables_of('CREATE TABLE t(a INTEGER, b INTEGER GENERATED ALWAYS AS (a + 1))')

    def test_the_stored_values_give_the_type_of_a_column_without_a_fixed_type(self):
        for values, kind in ((['1', '2'], 'bigint'), (['1', '2.5'], 'double precision'), (["'2026-01-01'", 'NULL'], 'text'), (['NULL'], 'bigint'),
                             (["'x'", '1', '0.5'], 'double precision')):
            with self.subTest(values), closing(sqlite3.connect(':memory:')) as db:
                db.execute('CREATE TABLE "a%"("one %" DECIMAL(10,2), whole INTEGER, note TEXT)')
                db.executemany('INSERT INTO "a%"("one %",whole) VALUES(?,1)', [db.execute('SELECT ' + value).fetchone() for value in values])
                self.assertEqual([column['kind'] for column in sqlite_forms.layout(db)[0]['a%']['columns']], [kind, 'bigint', 'text'])

    def test_a_table_whose_names_the_server_cannot_hold_is_named(self):
        accent = 'é' * 31       # 62 bytes
        for text, words in ((f'CREATE TABLE t({accent}ab TEXT, {accent}ac TEXT)', 'two columns'), ('CREATE TABLE t(a TEXT, xmin TEXT)', 'column name xmin'),
                            (f'CREATE TABLE {accent}ab(a TEXT); CREATE TABLE {accent}ac(a TEXT)', 'another table')):
            with self.subTest(words), closing(sqlite3.connect(':memory:')) as db:
                db.executescript(text)
                left = sqlite_forms.layout(db)[1]
                self.assertEqual([(row['kind'], words in row['reason']) for row in left], [('table', True)])
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute(f'CREATE TABLE t({accent}a TEXT, {accent}b TEXT, {accent[:-1]}c TEXT)')
            self.assertEqual(sqlite_forms.layout(db)[1], [])

    def test_a_new_column_stands_before_the_conditions_of_the_table(self):
        for text in ('CREATE TABLE t(a TEXT, b TEXT, UNIQUE(a, b))', 'CREATE TABLE t(a TEXT, b TEXT)', "CREATE TABLE t(a TEXT DEFAULT ',)', b TEXT CHECK(b<>'x'))"):
            with self.subTest(text), closing(sqlite3.connect(':memory:')) as one, closing(sqlite3.connect(':memory:')) as other:
                one.execute(sqlite_forms.with_column(text, "c TEXT DEFAULT 'n'"))
                other.execute(text)
                other.execute("ALTER TABLE t ADD COLUMN c TEXT DEFAULT 'n'")
                self.assertEqual(*(db.execute('PRAGMA table_info(t)').fetchall() for db in (one, other)))


class Statements(unittest.TestCase):
    COLUMNS = dict(t=['id', 'a', 'x'], u=['id', 'x'], w=['x', 'v'])

    def form(self, sql, **more):
        text, _ = sqlite_forms.translate(sql, columns=self.COLUMNS, keys=dict(t=['id']), **more)
        return ' '.join(text.split())

    def test_marks_comparisons_and_order(self):
        self.assertEqual(self.form('SELECT a FROM t WHERE id=? AND x IS ?'), 'SELECT a FROM t WHERE id = %(p1)s AND x IS NOT DISTINCT FROM %(p2)s')
        self.assertEqual(self.form('SELECT a FROM t WHERE x IS NOT NULL ORDER BY a'), 'SELECT a FROM t WHERE x IS NOT NULL ORDER BY a NULLS FIRST')
        self.assertEqual(self.form("SELECT a FROM t WHERE a GLOB 'ab*'"), "SELECT a FROM t WHERE a ~ '^(?:ab.*)$'")

    def test_a_percent_sign_stays_a_text(self):
        self.assertIn("'5%%'", self.form("SELECT a FROM t WHERE a='5%' AND id=?"))

    def test_inserts(self):
        self.assertTrue(self.form('INSERT OR IGNORE INTO t(id,a) VALUES(?,?)').endswith('ON CONFLICT DO NOTHING'))
        self.assertIn('ON CONFLICT ("id") DO UPDATE SET "a"=EXCLUDED."a"', self.form('INSERT OR REPLACE INTO t(id,a,x) VALUES(?,?,?)'))

    def test_a_shared_column_of_three_tables_names_the_first_table(self):
        self.assertIn('ON t.x = w.x', self.form('SELECT v FROM t JOIN u USING(id) JOIN w USING(x)'))
        self.assertIn('USING (x)', self.form('SELECT v FROM t JOIN w USING(x)'))

    def test_a_column_outside_the_groups_takes_a_value_of_its_group(self):
        self.assertEqual(self.form('SELECT a,x,count(*) FROM t GROUP BY a'), 'SELECT a, min(x) AS x, count(*) FROM t GROUP BY a')
        self.assertEqual(self.form('SELECT t.a,t.x,max(id) FROM t GROUP BY t.a HAVING count(*)>1'), 'SELECT t . a, min(t.x) AS x, max(id) FROM t GROUP BY t . a HAVING count(*) > 1')
        for text in ('SELECT a,x,count(*) FROM t GROUP BY 1,2', 'SELECT a,count(*) FROM t GROUP BY a', 'SELECT a,x FROM t GROUP BY a,x'):
            self.assertNotIn('min(', self.form(text))

    def test_the_values_of_a_query_as_one_json_text(self):
        text = self.form('SELECT t.a FROM t CROSS JOIN json_each((SELECT json_group_array(u.id) FROM u WHERE u.x=t.x)) list WHERE list.value=t.id')
        self.assertTrue(text.startswith('SELECT t . a FROM t CROSS JOIN LATERAL (SELECT '), text)
        self.assertIn("(SELECT coalesce(json_agg(u . id)::text, '[]') COLLATE \"C\" FROM u WHERE u . x = t . x) IS JSON ARRAY", text)
        self.assertTrue(text.endswith(' AS list WHERE list . value = t . id'), text)

    def test_a_form_without_a_rule_is_refused(self):
        for text in ('SELECT json_set(a, 1) FROM t', 'CREATE TABLE x(a)', 'SELECT a FROM temp.t', 'ATTACH x AS y', "SELECT a FROM t WHERE a MATCH 'x'",
                     'SELECT hex(a) FROM t'):
            with self.subTest(text), self.assertRaises(sqlite3.NotSupportedError):
                self.form(text)


class FileCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.project = fixture.Project(folder.name)
        self.file = fixture.knowledge_base(self.project.complete, 'software', fixture.SOFTWARE)

    def marker(self, path=None, **changes):
        path = collection_store.writer_file(path or self.file)
        path.write_text(json.dumps({**dict(format=collection_store.WRITER, version=1, collection=KB, writer='postgresql', generation=1, state='done'), **changes}))
        return path

    def give(self, data):
        path = self.folder / 'records.json'
        path.write_text(json.dumps(data))
        return str(path)

    def command(self, *args, code=0):
        done = self.project.run('kb/collection_load.py', args[0], '--kb', KB, *self.project.places(), *args[1:])
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return json.loads(done.stderr if code == 2 else done.stdout)

    def facts(self, path=None):
        with closing(sqlite3.connect(path or self.file)) as db:
            return db.execute('SELECT count(*) FROM kb_fact').fetchone()[0]


class Marker(FileCase):
    def test_each_writer_of_a_file_refuses_a_collection_with_another_writer(self):
        self.marker()
        (self.folder / 'list.jsonl').write_text('')
        (self.folder / 'out').mkdir()
        calls = [('kb/ontology.py', '--db', str(self.file), 'load', self.give(FACT)),
                 ('kb/ontology.py', '--db', str(self.file), 'withdraw', self.give(dict(reason='r'))),
                 ('kb/load_sources.py', '--db', str(self.file), '--out', str(self.folder / 'out'), '--source-list', str(self.folder / 'list.jsonl'),
                  'load'),
                 ('kb/build.py', '--db', str(self.file), '--source-list', str(self.folder / 'list.jsonl'), '--out', str(self.folder / 'out'),
                  '--max-ocr-agents', '1'),
                 ('kb/ingest_loop.py', '--db', str(self.file), '--work', str(self.folder / 'work'), '--source-list', str(self.folder / 'list.jsonl'),
                  '--error-log', str(self.folder / 'log.jsonl'), '--once')]
        before = self.file.read_bytes()
        for script, *args in calls:
            with self.subTest(script=script, action=args[2]):
                done = self.project.run(script, *args)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn('PostgreSQL is the writer', done.stderr + done.stdout)
        self.assertEqual(self.command('load', self.give(FACT), code=2)['cause'], 'writer')
        self.assertEqual(self.file.read_bytes(), before)

    def test_a_reader_reads_a_file_with_another_writer(self):
        self.marker()
        with closing(ontology.open_db(self.file, 'read')) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM kb_fact').fetchone(), (6,))

    def test_the_reply_of_a_reader_names_the_earlier_state(self):
        self.project.storage()
        self.assertNotIn('earlier state', self.project.call('facts', dict(kb=KB))['copy']['reason'])
        self.marker()
        self.assertIn('earlier state', self.project.call('facts', dict(kb=KB))['copy']['reason'])

    def test_a_change_of_the_writer_after_the_open_stops_the_next_write(self):
        with closing(ontology.open_db(self.file, 'load')) as db:
            path = self.marker()
            with self.assertRaises(collection_store.StoreFault):
                db.execute('BEGIN IMMEDIATE')
            self.assertFalse(db.in_transaction)
            for write in (lambda: ontology.load(db, FACT), lambda: ontology.RecordLoader(db).load(FACT), lambda: db.execute('DELETE FROM kb_fact'),
                          lambda: db.executemany('DELETE FROM kb_fact WHERE fact_id=?', [('fact-b',)])):
                with self.assertRaises(collection_store.StoreFault):
                    write()
                self.assertFalse(db.in_transaction)
            self.assertEqual(db.execute('SELECT count(*) FROM kb_fact').fetchone(), (6,))
            path.unlink()
            db.execute('BEGIN IMMEDIATE')
            db.rollback()
            ontology.load(db, FACT)
            self.assertEqual(db.execute('SELECT count(*) FROM kb_fact').fetchone(), (7,))

    def test_the_status_of_an_open_change_names_no_writer_without_the_server(self):
        self.marker(state='switching', generation=3, earlier_generation=2)
        reply = self.command('status')
        self.assertEqual((reply['writer'], reply['generation'], reply['change_of_writer']), (None, 2, 'switching'))

    def test_states_and_forms_of_the_marker(self):
        for changes, words in ((dict(state='switching'), 'did not end'), (dict(version=2), 'unreadable'), (dict(writer='other'), 'unreadable'),
                               (dict(generation='1'), 'unreadable')):
            with self.subTest(changes):
                self.marker(**changes)
                with self.assertRaisesRegex(collection_store.StoreFault, words) as caught:
                    collection_store.require_writer(self.file)
                self.assertEqual(caught.exception.cause, 'writer')
        self.marker(writer='sqlite', generation=4)
        collection_store.require_writer(self.file)
        self.assertEqual(self.command('load', self.give(FACT))['generation'], 4)
        self.assertEqual(self.command('load', self.give(FACT), '--generation', '3', code=2)['cause'], 'writer')


class FileWriter(FileCase):
    def test_a_load_without_a_server_writes_the_file_as_the_loader_of_the_ontology(self):
        other = fixture.knowledge_base(self.folder / 'other.sqlite3', 'software', fixture.SOFTWARE)
        data = dict(facts=FACT['facts'] + [dict(triple=['a', 'b', 'c'], object_kind='literal', passage_id='absent')])
        reply = self.command('load', self.give(data), code=1)
        self.assertEqual((reply['copy'], reply['loaded'], reply['refused'], reply['errors'][0]['field']), ('complete_file', {'facts': 1}, 1, 'passage_id'))
        done = self.project.run('kb/ontology.py', '--db', str(other), 'load', self.give(data), '--per-record', '--error-log', str(self.folder / 'log.jsonl'))
        self.assertEqual(json.loads(done.stdout)['loaded'], reply['loaded'], done.stderr)
        rows = []
        for path in (self.file, other):
            with closing(sqlite3.connect(path)) as db:
                rows.append(db.execute('SELECT fact_id,subject,predicate,object,passage_id FROM kb_fact ORDER BY 1').fetchall())
        self.assertEqual(*rows)
        self.assertEqual(self.command('load', self.give(data), code=1)['stored'], {'facts': 1})

    def test_the_file_path_loads_no_driver(self):
        code = ('import sys; sys.path.insert(0, sys.argv[1]); import ontology, ingest_loop, load_sources, collection_load; '
                'print([name for name in ("psycopg", "postgres_store", "postgres_writer") if name in sys.modules])')
        done = subprocess.run([sys.executable, '-B', '-c', code, str(fixture.ROOT / 'kb')], text=True, capture_output=True)
        self.assertEqual(done.stdout.strip(), '[]', done.stderr)

    def test_a_server_command_without_a_profile_names_the_cause(self):
        self.assertEqual(self.command('stage', '--save', code=2)['cause'], 'profile')
        self.assertEqual(self.command('stage', '--save', '--profile', 'absent', code=2)['cause'], 'profile')
        self.assertEqual(self.command('status')['writer'], 'sqlite')
        self.assertEqual(self.command('load', str(self.folder / 'none.json'), code=2)['cause'], None)


class RouteFile(FileCase):
    def call(self, alias=KB):
        return self.project.call('facts', dict(kb=alias, limit=20))

    def test_the_file_of_the_route_answers_in_the_place_of_the_catalogue(self):
        other = fixture.knowledge_base(self.folder / 'moved.sqlite3', 'electrical', fixture.ELECTRICAL)
        fixture.knowledge_base(self.project.root / 'near.sqlite3', 'electrical', fixture.ELECTRICAL)
        for file in (str(other), 'near.sqlite3'):
            with self.subTest(file):
                self.project.storage(collections={KB: dict(route='sqlite', file=file)})
                self.assertEqual({row['fact_id'] for row in self.call()['result']}, {'fact-fuse', 'fact-coil', 'fact-line'})
        self.project.storage(collections={'new-kb': dict(route='sqlite', file=str(other))})
        self.assertEqual(len(self.call('new-kb')['result']), 3)
        self.assertEqual(len(self.call()['result']), 6)

    def test_a_load_goes_into_the_file_of_the_route(self):
        other = fixture.knowledge_base(self.folder / 'moved.sqlite3', 'software', fixture.SOFTWARE)
        self.project.storage(collections={KB: dict(route='sqlite', file=str(other))})
        self.assertEqual(self.command('load', self.give(FACT))['loaded'], {'facts': 1})
        self.assertEqual((self.facts(other), self.facts()), (7, 6))

    def test_an_absent_file_and_a_wrong_entry_are_named(self):
        self.project.storage(collections={KB: dict(route='sqlite', file='absent.sqlite3')})
        self.assertIsInstance(self.call(), str)
        fixture.knowledge_base(self.folder / 'moved.sqlite3', 'electrical', fixture.ELECTRICAL)
        self.project.storage(collections={KB: dict(route='sqlite', file='../moved.sqlite3')})
        self.assertIn('..', self.call())
        for entry in (dict(route='postgresql', profile='p', file='x.sqlite3'), dict(route='sqlite', file='')):
            with self.subTest(entry):
                self.project.storage(collections={KB: entry})
                self.assertEqual(self.command('status', code=2)['cause'], 'profile')
        self.project.storage(default=dict(route='sqlite', file='x.sqlite3'))
        self.assertIn('takes collection, offline_copy and file', json.dumps(self.project.command('show')))


if __name__ == '__main__':
    unittest.main()
