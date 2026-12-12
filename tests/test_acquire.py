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


class MissingPage:
    """Opener of a publisher that answers with HTTP status 404."""

    def open(self, url, timeout):
        raise acquire.urllib.error.HTTPError(url, 404, 'Not Found', email.message.Message(), None)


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

    def test_file_outside_the_list_folder_inside_the_root_gets_a_relative_path(self):
        root = self.work / 'repo'
        listing = root / 'kb' / 'demo' / 'sources.jsonl'
        listing.parent.mkdir(parents=True)
        path = root / '_local' / 'sources' / 'spec.html'
        path.parent.mkdir(parents=True)
        path.write_bytes(b'owner bytes')
        with mock.patch.object(acquire, 'ROOT', root):
            acquire.fetch(self.URL, path, listing, 'S1', title='Spec', publisher='Org', licence='MIT')
        self.assertEqual(acquire.read_source_list(listing)[0]['path'], '../../_local/sources/spec.html')

    def test_existing_file_is_not_downloaded_and_enters_the_list(self):
        path = self.work / 'spec.html'
        path.write_bytes(b'owner bytes')
        listing = self.work / 'sources.jsonl'
        with mock.patch.object(acquire.urllib.request, 'build_opener', side_effect=AssertionError('network call')):
            result = acquire.fetch(self.URL, path, listing, 'S1', title='Spec', publisher='Org', licence='MIT')
        self.assertFalse(result['downloaded'])
        self.assertEqual(path.read_bytes(), b'owner bytes')
        entries = acquire.read_source_list(listing)
        self.assertEqual(entries, [dict(id='S1', path='spec.html', title='Spec', publisher='Org', edition=None,
                                        url=self.URL, download_url=self.URL, licence='MIT',
                                        sha256=hashlib.sha256(b'owner bytes').hexdigest(), extraction=None)])
        self.assertEqual(sorted(p.name for p in self.work.iterdir()), ['sources.jsonl', 'spec.html'])

    def test_missing_file_is_downloaded_and_a_second_call_updates_the_entry(self):
        path = self.work / 'spec.html'
        listing = self.work / 'sources.jsonl'
        with mock.patch.object(acquire.urllib.request, 'build_opener', return_value=Opener(b'new bytes')):
            first = acquire.fetch(self.URL, path, listing, 'S1', title='Spec')
            acquire.fetch(self.URL, self.work / 'other.html', listing, 'S2')
        self.assertTrue(first['downloaded'])
        self.assertEqual(path.read_bytes(), b'new bytes')
        with mock.patch.object(acquire.urllib.request, 'build_opener', side_effect=AssertionError('network call')):
            second = acquire.fetch(self.URL, path, listing, 'S1', edition='2')
        self.assertEqual((second['action'], second['downloaded']), ('updated', False))
        entries = acquire.read_source_list(listing)
        self.assertEqual([e['id'] for e in entries], ['S1', 'S2'])
        self.assertEqual((entries[0]['title'], entries[0]['edition']), ('Spec', '2'))

    def test_update_without_url_keeps_the_stored_publication_url(self):
        path = self.work / 'spec.pdf'
        path.write_bytes(b'owner bytes')
        listing = self.work / 'sources.jsonl'
        page = 'https://publisher.example/spec-page.html'
        acquire.fetch(self.URL, path, listing, 'S1', url=page)
        acquire.fetch(self.URL, path, listing, 'S1', edition='2')
        entry = acquire.read_source_list(listing)[0]
        self.assertEqual((entry['url'], entry['download_url'], entry['edition']), (page, self.URL, '2'))

    def test_404_response_marks_the_entry_as_invalid_source(self):
        path = self.work / 'spec.html'
        listing = self.work / 'sources.jsonl'
        with mock.patch.object(acquire.urllib.request, 'build_opener', return_value=MissingPage()):
            result = acquire.fetch(self.URL, path, listing, 'S1', title='Spec')
        self.assertFalse(result['downloaded'])
        self.assertFalse(path.exists())
        entry = acquire.read_source_list(listing)[0]
        self.assertEqual((entry['status'], entry['reason'], entry['sha256']),
                         ('invalid-source', 'HTTP status 404', None))
        self.assertEqual(json.loads(listing.read_text())['status'], 'invalid-source')
        self.assertEqual(sorted(p.name for p in self.work.iterdir()), ['sources.jsonl'])
        path.write_bytes(b'owner bytes')
        acquire.fetch(self.URL, path, listing, 'S1')
        self.assertNotIn('status', json.loads(listing.read_text()))
        self.assertNotIn('reason', acquire.read_source_list(listing)[0])

    def test_entry_needs_id_and_path_and_ids_are_unique(self):
        listing = self.work / 'sources.jsonl'
        listing.write_text('{"id": "S1"}\n')
        with self.assertRaisesRegex(ValueError, 'id and path'):
            acquire.read_source_list(listing)
        listing.write_text('{"id": "S1", "path": "a"}\n{"id": "S1", "path": "b"}\n')
        with self.assertRaisesRegex(ValueError, 'twice'):
            acquire.read_source_list(listing)

    def test_cli_requires_source_list_and_leaves_existing_file(self):
        path = self.work / 'copy.bin'
        path.write_bytes(b'owner bytes')
        run = subprocess.run([sys.executable, '-B', ROOT / 'kb' / 'acquire.py', self.URL, '--path', path],
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 2)
        self.assertIn('--source-list', run.stderr)
        listing = self.work / 'sources.jsonl'
        run = subprocess.run([sys.executable, '-B', ROOT / 'kb' / 'acquire.py', self.URL, '--path', path,
                              '--source-list', listing, '--id', 'S1'], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(path.read_bytes(), b'owner bytes')
        self.assertEqual(json.loads(run.stdout)['downloaded'], False)


if __name__ == '__main__':
    unittest.main()
