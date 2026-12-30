"""The reason why the tests on a PostgreSQL server do not run."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'kb'), str(ROOT)]
import postgres_fixture as fixture  # noqa: E402

REASON = fixture.server_reason()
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
