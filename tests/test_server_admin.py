"""The command setup of kb/server_admin.py on a PostgreSQL test server.

tests/postgres_fixture.py names the variables of the server. The class makes its own databases and roles, and removes them.
"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import postgres_fixture as fixture  # noqa: E402

DRIVER = dict(PYTHONPATH=os.environ.get('PYTHONPATH', ''))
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
        cls.place = dict(host=host, port=int(port), sslmode='disable', connect_seconds=fixture.SECONDS, statement_seconds=fixture.SECONDS)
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
    def setup_main(cls, *more):
        return cls.admin('setup', '--profile', 'admin', '--kind', 'knowledge', '--writer', 'team', '--reader', 'readers', '--reader', 'agents', *more)

    def sql(self, text, *values, database='main'):
        with fixture.connect(f'{self.mark}_{database}') as db:
            cursor = db.execute(text, values or None)
            return cursor.fetchall() if cursor.description else None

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
        self.assertEqual(self.sql('SELECT kind, version FROM engineering_skills.kb_database', database='work'), [('work', 1)])
        refused = self.admin('setup', '--profile', 'admin', '--kind', 'knowledge', '--writer', 'work', '--save', code=2)
        self.assertEqual(refused['cause'], 'schema')
        self.assertIn('holds work data', refused['error'])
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


if __name__ == '__main__':
    unittest.main()
