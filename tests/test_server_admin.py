"""Administration of a PostgreSQL test server: setup, the report of storage check, rights, a change of the layer, backup and restore.

The records are those of the knowledge base controlled-language. tests/postgres_fixture.py names the variables of the server.
ENG_SK_TEST_POSTGRES_PROGRAMS gives the field programs of a profile as JSON, when the pg_dump of this computer does not fit the
server. Each class makes its own databases and roles through the command setup, and removes them.
"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import secrets
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import postgres_fixture as fixture  # noqa: E402

KB = 'software-engineering'         # the alias of the file of a disposable project
SOURCE = fixture.ROOT / 'kb/controlled-language/ontology.sqlite3'
DRIVER = dict(PYTHONPATH=os.environ.get('PYTHONPATH', ''))
PROGRAMS = json.loads(os.environ.get('ENG_SK_TEST_POSTGRES_PROGRAMS') or '{}')
REASON = fixture.server_reason()


@unittest.skipIf(REASON, REASON)
class AdminCase(unittest.TestCase):
    maxDiff = 4000

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.mark, cls.word = 'pg_s06_' + secrets.token_hex(4), secrets.token_hex(12)
        cls.owner = fixture.connect()
        cls.addClassCleanup(cls.remove)
        cls.project = fixture.Project(Path(folder.name).resolve() / 'one')
        host, _, port = fixture.ADDRESS.rpartition(':')
        cls.place = dict(host=host, port=int(port), sslmode='disable', connect_seconds=fixture.SECONDS, statement_seconds=fixture.SECONDS,
                         **(dict(programs=PROGRAMS) if PROGRAMS else {}))
        cls.settings = dict(admin=dict(cls.place, database='postgres', user='postgres', password=dict(file=str(Path(fixture.SECRET).absolute()))),
                            **{name: cls.profile(name, 'main') for name in ('team', 'readers', 'agents')}, copied=cls.profile('team', 'copy'),
                            copy_readers=cls.profile('readers', 'copy'), work=cls.profile('desk', 'work'))
        cls.project.profiles(**cls.settings)

    @classmethod
    def remove(cls):
        for name, in cls.owner.execute('SELECT datname FROM pg_database WHERE starts_with(datname, %s)', [cls.mark]).fetchall():
            cls.owner.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
        for name, in cls.owner.execute('SELECT rolname FROM pg_roles WHERE starts_with(rolname, %s)', ['es_' + cls.mark]).fetchall():
            cls.owner.execute(f'DROP ROLE "{name}"')
        cls.owner.close()

    @classmethod
    def profile(cls, role, database):
        secret = cls.project.home / f'{role}.password'
        secret.write_text(cls.word + '\n')
        secret.chmod(0o600)
        return dict(cls.place, database=f'{cls.mark}_{database}', user=f'es_{cls.mark}_{role}', password=dict(file=str(secret)))

    @classmethod
    def command(cls, script, *args, code=0):
        """The reply of a command, or the object of stderr for the exit code 2."""
        done = cls.project.run(f'kb/{script}.py', *args, **DRIVER)
        if done.returncode != code:
            raise AssertionError((args, done.returncode, done.stdout[-1500:], done.stderr[-1500:]))
        return json.loads(done.stderr if code == 2 else done.stdout)

    @classmethod
    def admin(cls, *args, code=0):
        return cls.command('server_admin', *args, code=code)

    @classmethod
    def load(cls, *args, code=0, profile='team'):
        return cls.command('collection_load', *args[:1], '--kb', KB, '--profile', profile, *cls.project.places(), *args[1:], code=code)

    @classmethod
    def setup_main(cls, *more):
        return cls.admin('setup', '--profile', 'admin', '--kind', 'knowledge', '--writer', 'team', '--reader', 'readers', '--reader', 'agents', *more)

    @classmethod
    def bring(cls):
        """The records of controlled-language as the collection of the project, from an empty server to the switch."""
        cls.setup_main('--save')
        cls.project.complete.parent.mkdir(parents=True)
        shutil.copyfile(SOURCE, cls.project.complete)
        empty = cls.project.home / 'empty.json'
        empty.write_text('{}')
        cls.command('ontology', '--db', str(cls.project.complete), 'load', str(empty))      # the server takes direct writes to the present layer only
        cls.load('switch', '--to', 'postgresql', '--grant', cls.settings['readers']['user'], '--save')

    def sql(self, text, *values, database='main'):
        with fixture.connect(f'{self.mark}_{database}') as db:
            cursor = db.execute(text, values or None)
            return cursor.fetchall() if cursor.description else None

    def schema(self):
        return self.sql('SELECT schema_name FROM engineering_skills.kb_collection WHERE collection_id=%s', KB)[0][0]

    def server(self, profile='team'):
        return self.project.command('check', '--profile', profile, **DRIVER)['servers'][0]


class Setup(AdminCase):
    @classmethod
    def setUpClass(cls):
        """The administrator of this class is no superuser: it can create roles and databases."""
        super().setUpClass()
        cls.settings['admin'] = dict(cls.profile('chief', 'main'), database='postgres')
        cls.owner.execute(f"CREATE ROLE {cls.settings['admin']['user']} LOGIN CREATEROLE CREATEDB PASSWORD '{cls.word}'")
        cls.project.profiles(**cls.settings)

    def test_the_way_from_an_empty_server_to_two_databases(self):
        planned = self.setup_main()
        self.assertEqual((planned['status'], self.owner.execute('SELECT count(*) FROM pg_roles WHERE rolname=ANY(%s)', [
            [self.settings[name]['user'] for name in ('team', 'readers', 'agents')]]).fetchone()), ('planned', (0,)))
        trusted = dict(self.owner.execute("SELECT v.name, v.trusted FROM pg_available_extension_versions v JOIN pg_available_extensions e ON e.name=v.name AND e.default_version=v.version "
                                          "WHERE v.name IN ('fuzzystrmatch', 'vector')").fetchall())
        self.assertEqual(planned['extensions_without_right'], sorted(name for name, free in trusted.items() if not free))
        self.assertNotIn(self.word, json.dumps(planned))
        self.assertNotIn('SCRAM', json.dumps(planned))
        done = self.setup_main('--save')
        self.assertEqual(done['statements'], planned['statements'])
        self.assertEqual(self.setup_main()['statements'], [])       # a repeated call finds nothing to do
        self.admin('setup', '--profile', 'admin', '--kind', 'work', '--writer', 'work', '--save')
        connect = lambda role, database: self.owner.execute("SELECT has_database_privilege(%s, %s, 'CONNECT')", [role, f'{self.mark}_{database}']).fetchone()[0]
        role = lambda name: self.settings[name]['user']
        self.assertEqual([connect('public', name) for name in ('main', 'work')], [False, False])
        self.assertEqual([connect(role(name), base) for name in ('team', 'work') for base in ('main', 'work')], [True, False, False, True])
        self.assertEqual(self.owner.execute('SELECT DISTINCT rolsuper OR rolcreaterole OR rolcreatedb FROM pg_roles WHERE starts_with(rolname, %s) AND rolname<>%s',
                                            ['es_' + self.mark, self.settings['admin']['user']]).fetchall(), [(False,)])
        report = self.server('work')
        self.assertEqual((report['cause'], report['database']['kind'], report['database']['version'], report['collections']), (None, 'work', 1, []))
        refused = self.admin('setup', '--profile', 'admin', '--kind', 'knowledge', '--writer', 'work', '--save', code=2)
        self.assertEqual(refused['cause'], 'schema')
        self.assertIn('holds work data', refused['error'])
        for words in (('create',), ('create', '--save')):
            refused = self.command('collection_load', words[0], '--kb', 'notes', '--profile', 'work', *self.project.places(), *words[1:], code=2)
            self.assertEqual((refused['cause'], 'holds work data' in refused['error']), ('schema', True))
        self.assertEqual(self.sql("SELECT relname FROM pg_class WHERE relnamespace='engineering_skills'::regnamespace AND relkind='r'", database='work'), [('kb_database',)])
        # A refused call makes no role.
        self.settings['guests'] = self.profile('guest', 'work')
        self.project.profiles(**self.settings)
        self.admin('setup', '--profile', 'admin', '--kind', 'knowledge', '--writer', 'work', '--reader', 'guests', '--save', code=2)
        self.assertEqual(self.owner.execute('SELECT count(*) FROM pg_roles WHERE rolname=%s', [role('guests')]).fetchone(), (0,))
        # A right that somebody removed comes back, and nothing else.
        self.sql(f'REVOKE SELECT ON engineering_skills.kb_database FROM {role("readers")}')
        self.assertEqual({row['profile'] for row in self.setup_main('--save')['statements']}, {'team'})

    def test_calls_at_the_same_time_complete(self):
        self.settings['many'], self.settings['more'] = self.profile('many', 'many'), self.profile('more', 'many')
        self.project.profiles(**self.settings)
        call = lambda *words: self.admin('setup', '--profile', 'admin', '--kind', 'work', '--writer', 'many', '--reader', 'more', *words)
        with ThreadPoolExecutor(3) as pool:
            done = list(pool.map(lambda _: call('--save'), range(3)))
        self.assertEqual(sorted(bool(row['statements']) for row in done), [False, False, True])
        self.assertEqual(call()['statements'], [])

    def test_a_right_that_the_administrator_cannot_change_is_a_fault(self):
        self.settings['foreign'] = self.profile('foreign', 'foreign')
        self.project.profiles(**self.settings)
        name = self.settings['foreign']['user']
        self.owner.execute(f"CREATE ROLE {name} LOGIN PASSWORD '{self.word}'")
        self.owner.execute(f'CREATE DATABASE {self.mark}_foreign OWNER {name}')         # PUBLIC can connect, and the administrator cannot change this
        refused = self.admin('setup', '--profile', 'admin', '--kind', 'work', '--writer', 'foreign', '--save', code=2)
        self.assertEqual(refused['cause'], 'permission')

    def test_wrong_profiles_stop_before_the_first_statement(self):
        for words, cause in ((('--writer', 'team', '--reader', 'work'), 'one host, port, database'), (('--writer', 'admin'), 'another role'), (('--writer', 'absent'), 'no profile')):
            self.assertIn(cause, self.admin('setup', '--profile', 'admin', '--kind', 'work', '--save', *words, code=2)['error'])


class Records(AdminCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bring()

    def test_storage_check_reports_the_server(self):
        report = self.project.command('check', '--kb', KB, **DRIVER)['servers']
        self.assertEqual([row['profile'] for row in report], ['team'])
        row, = report
        self.assertEqual((row['database']['kind'], row['database']['version'], row['roles']['public_connect']), ('knowledge', 1, False))
        self.assertEqual(row['roles']['profiles'], ['agents', 'readers', 'team'])
        self.assertGreater(row['database']['size_bytes'], row['collections'][0]['size_bytes'])
        self.assertGreaterEqual(row['connections']['database_open'], 1)
        self.assertGreater(row['connections']['server_open'], row['connections']['database_open'])      # the test itself holds a line to another database
        self.assertGreater(row['connections']['limit'], 0)
        self.assertEqual(row['rights'], dict(superuser=False, create_role=False, create_database=False, create_schema=True, temporary_tables=True))
        self.assertTrue(all(item['installed'] for item in row['extensions'].values() if item['available']))
        shared, = row['collections']
        revision, = self.sql('SELECT revision FROM engineering_skills.kb_collection')[0]
        self.assertEqual((shared['collection'], shared['revision'], shared['readers']['profiles'], shared['writers']['profiles']), (KB, revision, ['readers', 'team'], ['team']))
        self.assertIsInstance(shared['layer_version'], int)
        text = json.dumps(report)
        self.assertEqual([word for word in (self.mark, self.word, self.place['host']) if word in text], [])
        reader = self.server('readers')
        self.assertEqual((reader['collections'][0]['layer_version'], reader['rights']['create_schema']), (None, False))
        self.assertEqual(self.server('agents')['collections'], [])      # this role can connect and read no collection

    def test_a_new_password_file_works_without_a_restart(self):
        role, secret = self.settings['readers']['user'], self.project.home / 'readers.password'
        self.command('resources', 'storage', 'set', '--kb', KB, '--route', 'postgresql', '--profile', 'readers', '--save')
        try:
            with self.project.session(**DRIVER) as session:
                ask = lambda: session('search_kbs', term='sentence', sources=[KB], page_size=3)['sources'][0].get('copy', {}).get('cause')
                self.assertIsNone(ask())
                self.owner.execute(f"ALTER ROLE {role} PASSWORD 'another-{self.word}'")
                self.assertIsNone(ask())        # PostgreSQL asks for the password at the start of a connection, and the process keeps its connection
                self.owner.execute('SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE usename=%s', [role])
                self.assertEqual(ask(), 'authentication')
                secret.write_text(f'another-{self.word}\n')
                self.assertIsNone(ask())
        finally:
            self.command('resources', 'storage', 'set', '--kb', KB, '--route', 'postgresql', '--profile', 'team', '--save')

    def test_a_backup_gives_equal_replies_rights_and_history_in_a_new_database(self):
        archive = self.project.home / 'main.dump'
        # Another program loaded the collection notes, and the list names the collection lost without a schema.
        chief = self.settings['team']['user']
        self.addCleanup(self.sql, "DROP SCHEMA other_notes CASCADE; DELETE FROM engineering_skills.kb_collection WHERE collection_id IN ('notes', 'lost')")
        self.sql(f'CREATE SCHEMA other_notes AUTHORIZATION {chief}; CREATE TABLE other_notes.source_statement AS SELECT * FROM {self.schema()}.source_statement LIMIT 5; '
                 f"ALTER TABLE other_notes.source_statement OWNER TO {chief}; INSERT INTO engineering_skills.kb_collection VALUES ('notes', 'other_notes', 'r1', NULL), ('lost', 'no_schema', 'r2', NULL)")
        part = archive.with_name('main.dump.part')
        part.write_bytes(b'x')          # an interrupted backup left it
        self.assertIn('main.dump.part', self.admin('backup', '--profile', 'team', '--to', str(archive), code=2)['error'])
        part.unlink()
        try:
            made = self.admin('backup', '--profile', 'team', '--to', str(archive))
        except AssertionError as error:
            if 'name a program of the server version' not in str(error):
                raise
            self.skipTest('the pg_dump of this computer does not fit the server, and ENG_SK_TEST_POSTGRES_PROGRAMS names no other')
        self.assertEqual((archive.stat().st_mode & 0o777, made['collections']), (0o600, [
            dict(collection='lost', revision='r2'), dict(collection='notes', revision='r1'), dict(collection=KB, revision=made['collections'][2]['revision'])]))
        self.assertEqual((made['without_records'], part.exists()), (['lost'], False))
        self.assertEqual(self.server()['database']['last_backup'], made['made_at'])
        self.assertIn('no backup replaces it', self.admin('backup', '--profile', 'team', '--to', str(archive), code=2)['error'])
        self.assertIn('holds tables already', self.admin('restore', '--profile', 'team', '--from', str(archive), '--save', code=2)['error'])
        self.admin('setup', '--profile', 'admin', '--kind', 'work', '--writer', 'work', '--save')
        self.assertIn('holds work data', self.admin('restore', '--profile', 'work', '--from', str(archive), '--save', code=2)['error'])
        self.admin('setup', '--profile', 'admin', '--kind', 'knowledge', '--writer', 'copied', '--reader', 'copy_readers', '--save')
        self.assertEqual(self.admin('restore', '--profile', 'copied', '--from', str(archive))['status'], 'planned')
        # An archive that ends too early changes nothing, and the database keeps its kind.
        broken = archive.with_name('broken.dump')
        broken.write_bytes(archive.read_bytes()[:-archive.stat().st_size // 3])
        self.assertIn('pg_restore ended', self.admin('restore', '--profile', 'copied', '--from', str(broken), '--save', code=2)['error'])
        self.assertEqual((self.server('copied')['database']['kind'], self.server('copied')['collections']), ('knowledge', []))
        restored = self.admin('restore', '--profile', 'copied', '--from', str(archive), '--save')
        self.assertEqual((restored['collections'], restored['without_records']), (made['collections'], ['lost']))
        self.assertEqual(self.sql('SELECT count(*) FROM other_notes.source_statement', database='copy'), [(5,)])
        # Each row, each right and each rule of a row, then the replies of the tools.
        rights = ("SELECT n.nspname, c.relname, c.relkind, c.relacl::text, c.relrowsecurity FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                  "WHERE n.nspname !~ '^(pg_|information_schema|public)' ORDER BY 1, 2")
        rules = "SELECT schemaname, tablename, policyname, cmd, qual, with_check FROM pg_policies ORDER BY 1, 2, 3"
        rows = self.sql(rights)
        self.assertEqual(self.sql(rights, database='copy'), rows)
        self.assertEqual(self.sql(rules, database='copy'), self.sql(rules))
        for schema, table, kind, *_ in rows:
            if kind == 'r' and table != 'kb_database':
                text = f'SELECT count(*), sum(hashtextextended(t::text, 0)) FROM "{schema}"."{table}" t'
                self.assertEqual(self.sql(text, database='copy'), self.sql(text), table)
        replies = []
        for profile in ('readers', 'copy_readers'):
            self.command('resources', 'storage', 'set', '--kb', KB, '--route', 'postgresql', '--profile', profile, '--save')
            with self.project.session(**DRIVER) as session:
                found = session('search_kbs', term='passive voice', sources=[KB], page_size=20)
                replies.append(([(row['kind'], row['id'], row.get('bm25')) for row in found['matches']], session('find_rules', kb=KB, task='Write a sentence in the active voice')['result']['entries']))
        self.command('resources', 'storage', 'set', '--kb', KB, '--route', 'postgresql', '--profile', 'team', '--save')
        self.assertTrue(all(replies[0]))
        self.assertEqual(replies[0], replies[1])

    def give(self, name, **records):
        path = self.project.home / f'{name}.json'
        path.write_text(json.dumps(records))
        return str(path)

    def cause(self, profile):
        """The cause of a search with a profile, or None for an answer."""
        self.command('resources', 'storage', 'set', '--kb', KB, '--route', 'postgresql', '--profile', profile, '--save')
        try:
            return self.project.call('search_kbs', dict(term='sentence', sources=[KB], page_size=1), **DRIVER)['sources'][0]['copy']['cause']
        finally:
            self.command('resources', 'storage', 'set', '--kb', KB, '--route', 'postgresql', '--profile', 'team', '--save')

    def test_a_role_gets_and_loses_the_right_to_write(self):
        role, chief = self.settings['agents']['user'], self.settings['team']['user']
        writes = lambda name: self.load('load', self.give(name, entities=[dict(entity_id=f'ex:{name}', kind='class')]), profile='agents', code=2)['cause']
        self.assertEqual((self.cause('agents'), writes('Early')), ('permission', 'permission'))
        self.assertEqual((self.load('rights', '--grant-write', role)['status'], self.cause('agents')), ('planned', 'permission'))
        given = self.load('rights', '--grant-write', role, '--save')
        self.assertEqual((given['status'], given['readers']), ('complete', ['agents', 'readers']))
        self.assertEqual(self.server()['collections'][0]['writers']['profiles'], ['agents', 'team'])
        done = self.load('load', self.give('Added', entities=[dict(entity_id='ex:Added', kind='class')]), profile='agents')
        self.assertEqual((done['refused'], self.server()['collections'][0]['revision']), (0, done['revision']))
        self.assertIsNone(self.cause('agents'))
        # One call changes the right to write into the right to read.
        self.load('rights', '--revoke', role, '--grant', role, '--save')
        self.assertEqual((self.cause('agents'), writes('Later')), (None, 'permission'))
        # A right through another role stays, and the reply counts it.
        self.owner.execute(f"GRANT {self.settings['readers']['user']} TO {role}")
        self.assertEqual(self.load('rights', '--revoke', role, '--save')['still_reading'], 1)
        self.owner.execute(f"REVOKE {self.settings['readers']['user']} FROM {role}")
        self.assertEqual(self.load('rights', '--revoke', role, '--save')['still_reading'], 0)
        self.assertEqual((self.cause('agents'), self.cause('readers')), ('permission', None))
        self.assertIn('owns the tables', self.load('rights', '--revoke', chief, '--save', code=2)['error'])

    def test_the_right_to_write_covers_each_kind_of_record_and_this_collection_only(self):
        role, schema = self.settings['agents']['user'], self.schema()
        texts = lambda ident: {text for text, in self.sql(f'SELECT text FROM {schema}.kb_search_text WHERE id=%s', ident)}
        self.load('rights', '--grant-write', role, '--save')
        self.addCleanup(self.load, 'rights', '--revoke', role, '--save')
        subject, passage = self.sql(f"SELECT subject, passage_id FROM {schema}.kb_fact WHERE object_kind='literal' AND origin='asserted' AND passage_id IS NOT NULL ORDER BY fact_id LIMIT 1")[0]
        done = self.load('load', self.give('fact', facts=[dict(triple=[subject, 'rdfs:comment', 'first text'], object_kind='literal', passage_id=passage)]), profile='agents')
        self.assertEqual((done['loaded'], done['refused']), ({'facts': 1}, 0))
        fact, = self.sql(f"SELECT fact_id FROM {schema}.kb_fact WHERE object='first text'")[0]
        self.assertIn('first text', texts(fact))
        change = self.give('change', fact_id=fact, passage_id=passage, before='first text', after='second text', reason='test', source_evidence='test')
        self.assertEqual(self.load('correct-literal', change, profile='agents')['revision'], self.server()['collections'][0]['revision'])
        fact, = self.sql(f"SELECT fact_id FROM {schema}.kb_fact WHERE object='second text'")[0]
        self.assertIn('second text', texts(fact))
        meaning, written, language = self.sql(f'SELECT m.meaning_id, l.written_form, l.language FROM {schema}.kb_lexical_form l JOIN {schema}.kb_meaning_form m USING (form_id) ORDER BY 1, 2 LIMIT 1')[0]
        self.load('withdraw', self.give('withdrawal', reason='test', forms=[dict(meaning_id=meaning, written_form=written, language=language)]), profile='agents')
        # A second collection: its entry of the list stays, and its reader keeps no right of the first collection.
        settings = self.project.settings.read_bytes()
        self.command('collection_load', 'create', '--kb', KB, '--collection', 'twin', '--profile', 'team', *self.project.places(), '--grant', role, '--save')
        self.project.settings.write_bytes(settings)         # create makes the new collection the route of the project
        self.addCleanup(self.sql, "DELETE FROM engineering_skills.kb_collection WHERE collection_id='twin'")
        with fixture.connect(f'{self.mark}_main') as db:
            db.execute(f'SET ROLE {role}')
            change = lambda text: db.execute(f"UPDATE engineering_skills.kb_collection SET {text} WHERE collection_id='twin'").rowcount
            self.assertEqual(change("revision='forged'"), 0)
            with self.assertRaisesRegex(Exception, 'permission denied'):
                change("schema_name='pg_catalog'")
        # A role that is not the owner changes no right, and gets a fault.
        rights = lambda: self.sql("SELECT c.oid::regclass::text, c.relacl::text FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname IN ('engineering_skills', %s) ORDER BY 1", schema)
        before = rights()
        for words in (('--revoke', self.settings['readers']['user']), ('--grant', self.settings['readers']['user']), ('--grant-write', self.settings['readers']['user'])):
            self.assertEqual(self.load('rights', *words, '--save', profile='agents', code=2)['cause'], 'permission')
            self.assertEqual(rights(), before)
        self.load('rights', '--revoke', role, '--save')
        holds = lambda name, right: self.sql('SELECT has_any_column_privilege(%s, %s, %s)', role, f'engineering_skills.{name}', right)[0][0]
        self.assertEqual([holds('kb_collection', 'SELECT'), holds('kb_collection', 'UPDATE'), holds('kb_copy', 'SELECT')], [True, False, False])

    def test_a_change_of_the_layer_is_complete_or_leaves_the_earlier_one(self):
        schema, = self.sql('SELECT schema_name FROM engineering_skills.kb_collection')[0]
        role = lambda name: self.settings[name]['user']
        self.sql('DROP TABLE engineering_skills.kb_database')            # the database of an earlier program
        tables = ('hist_record_withdrawal', 'tmp_build_term_candidate')
        for name in tables:
            self.sql(f'DROP TABLE {schema}.{name}')
            self.sql(f"DELETE FROM {schema}.kb_origin WHERE kind='table' AND name=%s", name)
        self.sql(f"UPDATE {schema}.kb_origin SET content='4' WHERE name='user_version'")
        self.sql(f'GRANT USAGE ON SCHEMA {schema} TO {role("agents")}')
        self.sql(f'GRANT SELECT ON {schema}.source_statement TO {role("agents")}')         # one table is no right on the collection
        held = lambda: {name for name, in self.sql("SELECT relname FROM pg_class WHERE relnamespace=%s::regnamespace AND relkind='r'", schema)}
        state = lambda: (held(), self.server()['database']['version'], self.server()['collections'][0]['layer_version'], self.server()['collections'][0]['revision'])
        before, records = state(), self.give('Layer', entities=[dict(entity_id='ex:Layer', kind='class')])
        self.assertEqual(before[1:3], (None, 4))
        for name in tables:         # whichever table comes last: the first one goes back
            self.sql(f'CREATE VIEW {schema}.{name} AS SELECT 1 AS one')
            self.assertIn('42P07', self.load('load', records, code=2)['error'])
            self.assertEqual((state(), self.cause('readers')), (before, None))
            self.sql(f'DROP VIEW {schema}.{name}')
        self.assertEqual(self.load('load', records)['refused'], 0)
        after = state()
        self.assertEqual((after[0] - before[0], after[1]), (set(tables), 1))
        self.assertGreater(after[2], 4)
        reads = "SELECT has_table_privilege(%s, %s, 'SELECT')"
        self.assertEqual([self.sql(reads, role(name), f'{schema}.{table}')[0][0] for name in ('readers', 'agents') for table in tables], [True, True, False, False])
        self.sql(f'REVOKE ALL ON ALL TABLES IN SCHEMA {schema} FROM {role("agents")}; REVOKE ALL ON SCHEMA {schema} FROM {role("agents")}')
        # A later program wrote the collection, and then the database.
        self.sql(f"UPDATE {schema}.kb_origin SET content='99' WHERE name='user_version'")
        self.assertIn('layer version 99', self.load('load', records, code=2)['error'])
        self.sql(f"UPDATE {schema}.kb_origin SET content=%s WHERE name='user_version'", str(after[2]))
        self.sql('UPDATE engineering_skills.kb_database SET version=99')
        self.assertIn('use the later program', self.load('load', records, code=2)['error'])
        self.sql('UPDATE engineering_skills.kb_database SET version=1')


if __name__ == '__main__':
    unittest.main()
