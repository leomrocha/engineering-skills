"""The launcher, the project runtime and the hook command work with a collection on a PostgreSQL server, with the driver and without it.

A folder on PYTHONPATH whose psycopg raises ImportError stands for the absent driver: no test installs or removes a package."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'benchmarks'), str(ROOT / 'tests'), str(ROOT / 'kb'), str(ROOT)]
import postgres_fixture as fixture  # noqa: E402
import server_search  # noqa: E402
from server_search import DRIVER, SE  # noqa: E402

REASON = fixture.server_reason()
LAUNCH = [sys.executable, '-B', str(ROOT / 'installers/native/launch.py')]
CALLS = [('search_kbs', dict(sources=[SE], term='lease')), ('statement_source', dict(kb=SE, id='st-lease'))]
EVENTS = [dict(hook_event_name='UserPromptSubmit', prompt='Review the lease of the job queue with the software engineer'),
          dict(hook_event_name='PostToolUse', tool_name='Bash', tool_input=dict(command='ls'), tool_response=dict(stdout='')),
          dict(hook_event_name='Stop'), dict(hook_event_name='SubagentStart', agent_type='x')]


@unittest.skipIf(REASON, REASON)
class Installed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.place = place = server_search.Place()
        cls.addClassCleanup(place.close)
        place.move(SE)
        cls.project = project = place.project
        cls.relay = fixture.Relay((place.server.host, place.server.port))       # it counts the lines to the server
        cls.addClassCleanup(cls.relay.close)
        project.profiles(reader=place.server.profile(project.home, place.reader, port=cls.relay.port))
        absent = project.home / 'no-driver/psycopg'
        absent.mkdir(parents=True)
        (absent / '__init__.py').write_text('raise ImportError("the driver is absent in this test")\n')
        cls.environments = dict(driver=project.environment(**DRIVER), absent=project.environment(PYTHONPATH=str(absent.parent)))
        subprocess.run(['git', 'init', '-q', str(project.root)], check=True)
        # Without this file the launcher reads the knowledge bases of the source checkout.
        project.settings.with_name('data.json').write_text(json.dumps(dict(data_root=str(project.data), catalog=str(project.catalog))))
        cls.unbound = {name: cls.ask([*LAUNCH, 'mcp'], name) for name in cls.environments}
        bound = subprocess.run([sys.executable, '-B', str(ROOT / 'installers/multiclient/adapter/bind_runtime.py'), '--project', str(project.root),
                                '--runtime', str(ROOT)], env=cls.environments['driver'], text=True, capture_output=True, timeout=fixture.LIMIT)
        if bound.returncode:
            raise RuntimeError(bound.stdout + bound.stderr)

    @classmethod
    def ask(cls, command, environment):
        """The results of CALLS from one server process."""
        lines = [dict(jsonrpc='2.0', id=0, method='initialize', params=dict(protocolVersion='2025-06-18', capabilities={}, clientInfo=dict(name='test', version='1'))),
                 dict(jsonrpc='2.0', method='notifications/initialized'),
                 *(dict(jsonrpc='2.0', id=n, method='tools/call', params=dict(name=name, arguments=args)) for n, (name, args) in enumerate(CALLS, 1))]
        done = subprocess.run(command, cwd=cls.project.root, env=cls.environments[environment], text=True, capture_output=True, timeout=fixture.LIMIT,
                              input=''.join(json.dumps(line) + '\n' for line in lines))
        replies = {row.get('id'): row for row in map(json.loads, done.stdout.splitlines())}
        if done.returncode or replies.keys() != {0, 1, 2}:
            raise AssertionError((done.returncode, done.stdout[-1500:], done.stderr[-1500:]))
        return [replies[n]['result'] for n in (1, 2)]

    def check(self, found, environment):
        search, read = found
        search = search['structuredContent']
        search = search.get('result', search)
        state = search['sources'][0]
        if environment == 'driver':
            self.assertEqual((search['outcome'], state['copy']['name']), ('complete', 'postgresql'))
            self.assertIn('st-lease', [row['id'] for row in search['matches']])
            self.assertFalse(read.get('isError'), read)
            self.assertIn('A lease is a lock', json.dumps(read['structuredContent']))
        else:
            self.assertEqual((search['matches'], state['outcome'], state['copy']['cause']), ([], 'unavailable', 'driver'))
            self.assertTrue(read['isError'])
            for text in (state['reason'], read['content'][0]['text']):
                self.assertIn('psycopg 3 is not installed for this Python', text)

    def test_the_launcher_and_the_project_runtime_read_the_collection_or_name_the_driver(self):
        runtime = [sys.executable, '-B', str(self.project.settings.with_name('run.py')), 'kb/resources.py', 'mcp']
        for name in self.environments:
            with self.subTest(start='launcher without a binding', environment=name):
                self.check(self.unbound[name], name)
            for start, command in (('launcher with a binding', [*LAUNCH, 'mcp']), ('project runtime', runtime)):
                with self.subTest(start=start, environment=name):
                    before = self.relay.accepted
                    self.check(self.ask(command, name), name)
                    self.assertEqual(self.relay.accepted > before, name == 'driver')

    def test_a_hook_call_ends_with_exit_code_0_and_opens_no_line_to_the_server(self):
        before = self.relay.accepted
        for name, environment in self.environments.items():
            for event in EVENTS:
                with self.subTest(event=event['hook_event_name'], environment=name):
                    event = dict(event, session_id='s1', cwd=str(self.project.root))
                    done = subprocess.run([*LAUNCH, 'harness', 'hook'], cwd=self.project.root, env=environment, input=json.dumps(event), text=True,
                                          capture_output=True, timeout=fixture.LIMIT)
                    self.assertEqual((done.returncode, done.stderr), (0, ''))
                    json.loads(done.stdout)
        self.assertEqual(self.relay.accepted, before)


class Reason(unittest.TestCase):
    """server_reason names why the server tests do not run. Its text holds no password."""

    def reason(self, address, secret):
        code = f'import sys; sys.path.insert(0, {str(ROOT / "tests")!r}); import postgres_fixture; print(postgres_fixture.server_reason())'
        done = subprocess.run([sys.executable, '-B', '-c', code], text=True, capture_output=True, timeout=fixture.LIMIT,
                              env={**os.environ, 'ENG_SK_TEST_POSTGRES': address, 'ENG_SK_TEST_POSTGRES_PASSWORD_FILE': secret, 'ENG_SK_TEST_SECONDS': str(fixture.SILENCE)})
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.secret = Path(folder.name) / 'password'
        self.secret.write_text('wrong-word-1234\n')
        try:
            import psycopg  # noqa: F401
        except ImportError:
            self.skipTest('psycopg 3 is not on the path')

    def test_absent_settings_and_a_server_without_an_answer(self):
        with socket.create_server(('127.0.0.1', 0)) as silent:
            quiet = f'127.0.0.1:{silent.getsockname()[1]}'
            self.assertEqual(self.reason(quiet, str(self.secret)), 'the server of ENG_SK_TEST_POSTGRES gives no answer')
        self.assertEqual(self.reason(quiet, str(self.secret)), 'the server of ENG_SK_TEST_POSTGRES gives no answer')      # the port is closed now
        self.assertIn('name no test server', self.reason('', str(self.secret)))
        self.assertIn('names no HOST:PORT', self.reason('localhost', str(self.secret)))
        self.assertIn('names no readable file', self.reason(quiet, str(self.secret.with_name('absent'))))

    def test_an_unknown_host_and_a_password_file_that_is_no_text(self):
        self.assertEqual(self.reason('nohost.invalid:5432', str(self.secret)), 'this computer finds no address for the host of ENG_SK_TEST_POSTGRES')
        self.assertIn('names no HOST:PORT', self.reason('127.0.0.1:70000', str(self.secret)))
        self.secret.write_bytes(b'\xff\xfe')
        self.assertEqual(self.reason('127.0.0.1:1', str(self.secret)), 'the file of ENG_SK_TEST_POSTGRES_PASSWORD_FILE is no UTF-8 text')

    @unittest.skipIf(REASON, REASON)
    def test_a_refused_login(self):
        self.assertEqual(self.reason(fixture.ADDRESS, str(self.secret)), 'the server of ENG_SK_TEST_POSTGRES refuses the login')


if __name__ == '__main__':
    unittest.main()
