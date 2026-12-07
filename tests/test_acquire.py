"""Offline tests of kb/acquire.py with a substituted HTTPS opener."""
import email.message
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
# Load by path so that kb/ module names do not enter sys.path for other tests.
SPEC = importlib.util.spec_from_file_location('kb_acquire', ROOT / 'kb' / 'acquire.py')
acquire = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(acquire)


class Response(io.BytesIO):
    def __init__(self, data, url):
        super().__init__(data)
        self.url = url
        self.headers = email.message.Message()
        self.headers['Content-Type'] = 'text/html; charset=utf-8'


class Opener:
    def __init__(self, data):
        self.data = data

    def open(self, url, timeout):
        return Response(self.data, url)


class Acquire(unittest.TestCase):
    URL = 'https://publisher.example/spec.html'

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)

    def run_acquire(self, data, save=None):
        with mock.patch.object(acquire.urllib.request, 'build_opener', return_value=Opener(data)):
            return acquire.acquire(self.URL, save)

    def test_digest_without_save(self):
        data = b'<html>synthetic publication</html>'
        receipt = self.run_acquire(data)
        self.assertEqual(receipt['sha256'], hashlib.sha256(data).hexdigest())
        self.assertEqual(receipt['bytes'], len(data))
        self.assertEqual(receipt['content_type'], 'text/html')
        self.assertNotIn('saved_path', receipt)
        self.assertEqual(list(self.work.iterdir()), [])

    def test_save_keeps_bytes_and_digest(self):
        data = bytes(range(256)) * 1000
        path = self.work / 'copy.bin'
        receipt = self.run_acquire(data, path)
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(receipt['saved_path'], str(path))
        self.assertEqual(receipt['sha256'], hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertEqual(receipt['bytes'], path.stat().st_size)
        self.assertEqual(sorted(p.name for p in self.work.iterdir()), ['copy.bin'])

    def test_existing_save_path_is_kept(self):
        path = self.work / 'copy.bin'
        path.write_bytes(b'owner bytes')
        with self.assertRaisesRegex(ValueError, 'save path exists'):
            self.run_acquire(b'new bytes', path)
        self.assertEqual(path.read_bytes(), b'owner bytes')

    def test_missing_directory_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'save directory missing'):
            self.run_acquire(b'data', self.work / 'absent' / 'copy.bin')

    def test_oversized_response_leaves_no_file(self):
        path = self.work / 'copy.bin'
        with mock.patch.object(acquire, 'LIMIT', 10):
            with self.assertRaisesRegex(ValueError, 'exceeds pilot limit'):
                self.run_acquire(b'x' * 11, path)
        self.assertEqual(list(self.work.iterdir()), [])

    def test_plain_http_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'expected authorized HTTPS'):
            acquire.acquire('http://publisher.example/spec.html', self.work / 'copy.bin')
        self.assertEqual(list(self.work.iterdir()), [])

    def test_cli_refuses_existing_save_path(self):
        path = self.work / 'copy.bin'
        path.write_bytes(b'owner bytes')
        run = subprocess.run([sys.executable, '-B', ROOT / 'kb' / 'acquire.py', self.URL, '--save', path],
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 2)
        self.assertIn('save path exists', json.loads(run.stderr)['error'])
        self.assertEqual(path.read_bytes(), b'owner bytes')


if __name__ == '__main__':
    unittest.main()
