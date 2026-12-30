"""Offline tests of kb/acquire.py with a substituted HTTPS opener."""
import email.message
import hashlib
import importlib.util
import io
import json
import shutil
from pathlib import Path
import subprocess
import stat
import sys
import tarfile
import tempfile
import unicodedata
import unittest
from unittest import mock
import zipfile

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

    def redirected(self, address, entry='S1'):
        """The source list entry after a redirect of the publisher to the address."""
        def opened(self, url, timeout):
            handler = acquire.SamePublisher()
            handler.redirect_request(acquire.urllib.request.Request(url), None, 302, 'Found', email.message.Message(), address)
            return Response(b'text', address)

        listing = self.work / 'sources.jsonl'
        with mock.patch.object(acquire.urllib.request, 'build_opener', return_value=type('Moved', (), dict(open=opened))()):
            result = acquire.fetch(self.URL, self.work / f'{entry}.html', listing, entry)
        return result, {row['id']: row for row in acquire.read_source_list(listing)}

    def test_a_redirect_to_another_publisher_stops_one_source_and_names_the_address(self):
        result, entries = self.redirected('https://reader:pass@files.example:8443/a/spec.html?token=t0k#part')
        self.assertEqual((result['downloaded'], entries['S1']['status'], entries['S1']['sha256']), (False, acquire.INVALID_SOURCE, None))
        self.assertIn('the publisher publisher.example redirects to https://files.example:8443/a/spec.html. ', entries['S1']['reason'])
        for secret in ('reader', 'pass@', 't0k', 'part'):
            self.assertNotIn(secret, json.dumps(entries))
        self.assertFalse((self.work / 'S1.html').exists())
        # An address without HTTPS stops too. The next source of the same list goes on.
        self.assertIn('redirects to http://publisher.example/x. ', self.redirected('http://publisher.example/x', 'S2')[1]['S2']['reason'])
        result, entries = self.redirected('https://publisher.example/new.html', 'S3')
        self.assertEqual((result['downloaded'], sorted(entries), entries['S3'].get('status')), (True, ['S1', 'S2', 'S3'], None))

    def test_the_reason_of_a_redirect_holds_no_session_value_of_the_path(self):
        for number, path in enumerate(('/a;jsessionid=5E55/spec.html;jsessionid=5E55', '/a%3bjsessionid=5E55/spec.html;v=1;jsessionid=5E55?x=1')):
            entry = f'S{number}'
            reason = self.redirected('https://files.example' + path, entry)[1][entry]['reason']
            self.assertIn('redirects to https://files.example/a/spec.html. ', reason)
            self.assertNotIn('5E55', reason)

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

    def test_source_list_read_write_roundtrip_preserves_unknown_metadata(self):
        listing = self.work / 'sources.jsonl'
        metadata = {
            'pdf_coverage': {'selected': [47, 50]}, 'body_language': 'ja',
            'reviewed_on': '2026-12-17', 'producer_private': {'opaque': ['retain', 7]},
        }
        row = {'id': 'existing-source', 'path': 'existing.txt', 'title': 'Existing source', **metadata}
        listing.write_text(json.dumps(row, ensure_ascii=False) + '\n', encoding='utf-8')

        entries = acquire.read_source_list(listing)
        self.assertEqual({key: entries[0][key] for key in metadata}, metadata)
        acquire.write_source_list(listing, entries)
        written = json.loads(listing.read_text(encoding='utf-8').splitlines()[0])
        self.assertEqual({key: written[key] for key in metadata}, metadata)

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

    def test_local_existing_file_cli_is_idempotent_and_preserves_opaque_metadata(self):
        fixture_dir = self.work
        cli_kb = fixture_dir / 'kb'
        cli_kb.mkdir()
        cli_acquire = cli_kb / 'acquire.py'
        shutil.copy2(ROOT / 'kb' / 'acquire.py', cli_acquire)
        new_path = fixture_dir / 'new-existing.txt'
        new_bytes = b'new retained source bytes'
        new_path.write_bytes(new_bytes)
        listing = fixture_dir / 'sources.jsonl'
        prior = {
            'id': 'prior-source', 'path': 'existing.txt', 'title': 'Existing title',
            'publisher': 'Existing publisher', 'edition': '2024', 'url': 'https://publisher.example/page',
            'download_url': 'https://publisher.example/old', 'licence': 'local test',
            'sha256': hashlib.sha256(b'prior source bytes').hexdigest(), 'extraction': 'extract/old.json',
            'language': 'ja', 'pdf_coverage': {'selected': [47, 50]}, 'body_language': 'ja',
            'reviewed_on': '2026-12-17', 'producer_private': {'opaque': ['retain', 7]},
        }
        control_line = b'{  "id" : "independent-control", "path" : "control.txt", "title" : "Control", "pdf_coverage" : { "selected" : [1, 2] }, "opaque_metadata" : { "spacing" : "preserve bytes" } }\r\n'
        listing.write_bytes((json.dumps(prior, ensure_ascii=False) + '\n').encode('utf-8') + control_line)

        command = [sys.executable, '-B', cli_acquire, 'https://example.invalid/no-network',
                   '--path', new_path, '--source-list', listing, '--id', 'new-existing-source', '--title', 'New source',
                   '--publisher', 'Fixture publisher', '--language', 'en']
        first = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertFalse(json.loads(first.stdout)['downloaded'])
        after_first_lines = listing.read_bytes().splitlines(keepends=True)
        self.assertEqual(after_first_lines[0], (json.dumps(prior, ensure_ascii=False) + '\n').encode('utf-8'))
        self.assertEqual(after_first_lines[1], control_line)
        self.assertEqual(json.loads(after_first_lines[2])['path'], 'new-existing.txt')
        self.assertEqual(json.loads(after_first_lines[2])['sha256'], hashlib.sha256(new_bytes).hexdigest())
        first_rows = {entry['id']: entry for entry in acquire.read_source_list(listing)}
        self.assertEqual(first_rows['new-existing-source']['path'], 'new-existing.txt')
        self.assertEqual(first_rows['new-existing-source']['sha256'], hashlib.sha256(new_bytes).hexdigest())
        self.assertEqual(first_rows['independent-control']['path'], 'control.txt')

        # Simulate another local workflow adding source-review metadata after acquisition.
        new_row = json.loads(after_first_lines[2])
        new_row.update(
            pdf_coverage={'selected': [1]}, body_language='en', reviewed_on='2026-12-18',
            producer_private={'opaque': ['retry', 9]})
        listing.write_bytes(after_first_lines[0] + control_line
                            + (json.dumps(new_row, ensure_ascii=False) + '\n').encode('utf-8'))
        before_retry = listing.read_bytes()

        second = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertFalse(json.loads(second.stdout)['downloaded'])
        after_second_lines = listing.read_bytes().splitlines(keepends=True)
        self.assertEqual(after_second_lines[0], (json.dumps(prior, ensure_ascii=False) + '\n').encode('utf-8'))
        self.assertEqual(after_second_lines[1], control_line)
        self.assertEqual(listing.read_bytes(), before_retry)
        second_rows = acquire.read_source_list(listing)
        self.assertEqual([entry['id'] for entry in second_rows],
                         ['prior-source', 'independent-control', 'new-existing-source'])
        updated = json.loads(after_second_lines[2])
        self.assertEqual(updated['path'], 'new-existing.txt')
        self.assertEqual(updated['sha256'], hashlib.sha256(new_bytes).hexdigest())
        self.assertEqual(updated['language'], 'en')
        self.assertEqual(updated['pdf_coverage'], {'selected': [1]})
        self.assertEqual(updated['body_language'], 'en')
        self.assertEqual(updated['reviewed_on'], '2026-12-18')
        self.assertEqual(updated['producer_private'], {'opaque': ['retry', 9]})
        self.assertEqual(len(after_second_lines), 3)
        self.assertEqual(new_path.read_bytes(), new_bytes)

    def test_changed_source_digest_keeps_existing_replacement_semantics(self):
        old_path = self.work / 'old-existing.txt'
        old_bytes = b'old source bytes'
        old_path.write_bytes(old_bytes)
        new_path = self.work / 'new-existing.txt'
        new_bytes = b'new source bytes'
        new_path.write_bytes(new_bytes)
        listing = self.work / 'sources.jsonl'
        prior = {
            'id': 'same-source-id', 'path': 'old-existing.txt', 'title': 'Existing title',
            'publisher': 'Existing publisher', 'edition': '2024', 'url': 'https://publisher.example/page',
            'download_url': 'https://publisher.example/old', 'licence': 'local test',
            'sha256': hashlib.sha256(old_bytes).hexdigest(), 'extraction': 'extract/old.json',
            'pdf_coverage': {'selected': [47, 50]}, 'body_language': 'ja',
            'reviewed_on': '2026-12-17', 'producer_private': {'opaque': 'retained'},
        }
        listing.write_text(json.dumps(prior) + '\n', encoding='utf-8')
        command = [sys.executable, '-B', ROOT / 'kb' / 'acquire.py', 'https://example.invalid/no-network',
                   '--path', new_path, '--source-list', listing, '--id', 'same-source-id']
        run = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertFalse(json.loads(run.stdout)['downloaded'])
        updated = json.loads(listing.read_text(encoding='utf-8').splitlines()[0])
        self.assertEqual(updated['path'], 'new-existing.txt')
        self.assertEqual(updated['sha256'], hashlib.sha256(new_bytes).hexdigest())
        self.assertEqual(updated, json.loads(run.stdout)['entry'])


# Repository files as archive members: small files that exist in every checkout.
MEMBER_FILES = {'checks.json': ROOT / 'kb' / 'checks.json', 'rules/triage_rules.json': ROOT / 'kb' / 'triage_rules.json'}
TAR_MODES = {'.tgz': 'w:gz', '.tar.gz': 'w:gz', '.tar.bz': 'w:bz2', '.tar.bz2': 'w:bz2'}


def tar_entry(name, kind=tarfile.REGTYPE, data=b'', target=''):
    info = tarfile.TarInfo(name)
    info.type, info.size, info.linkname = kind, len(data) if kind == tarfile.REGTYPE else 0, target
    return info, (io.BytesIO(data) if kind == tarfile.REGTYPE else None)


def make_archive(path, entries):
    """Write the archive path from entries: (name, bytes) for a regular file, or (TarInfo or ZipInfo, bytes)."""
    suffix = acquire.archive_suffix(path)
    if suffix == '.zip':
        with zipfile.ZipFile(path, 'w') as bundle:
            for name, data in entries:
                bundle.writestr(name, data)
    else:
        with tarfile.open(path, TAR_MODES[suffix]) as bundle:
            for name, data in entries:
                info, stream = (name, io.BytesIO(data)) if isinstance(name, tarfile.TarInfo) else tar_entry(name, data=data)
                bundle.addfile(info, stream)


class Unpack(unittest.TestCase):
    """kb/acquire.py unpacks an archive source and registers each member file."""
    URL = 'local file: generated test archive'

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve()
        self.listing = self.work / 'sources.jsonl'
        self.members = {name: path.read_bytes() for name, path in MEMBER_FILES.items()}

    def fetch(self, archive):
        return acquire.fetch(self.URL, archive, self.listing, 'A1', title='Bundle', publisher='Publisher',
                             edition='1', licence='not stated')

    def test_each_suffix_unpacks_and_registers_members(self):
        for suffix in ('.zip', '.tgz', '.tar.gz', '.tar.bz', '.tar.bz2'):
            with self.subTest(suffix=suffix):
                self.listing.unlink(missing_ok=True)
                archive = self.work / f'bundle{suffix}'
                make_archive(archive, list(self.members.items()))
                result = self.fetch(archive)
                self.assertEqual(result['refused'], [])
                self.assertEqual(result['entry']['unpacked'], 'bundle')
                self.assertEqual(result['entry']['sha256'], hashlib.sha256(archive.read_bytes()).hexdigest())
                entries = {e['id']: e for e in acquire.read_source_list(self.listing)}
                self.assertEqual(set(entries), {'A1', 'A1--checks.json', 'A1--rules--triage_rules.json'})
                for name, data in self.members.items():
                    entry = entries[acquire.member_id('A1', name)]
                    self.assertEqual(entry['path'], f'bundle/{name}')
                    self.assertEqual((self.work / entry['path']).read_bytes(), data)
                    self.assertEqual(entry['sha256'], hashlib.sha256(data).hexdigest())
                    self.assertEqual((entry['archive'], entry['member']), ('A1', name))
                    self.assertEqual((entry['title'], entry['publisher'], entry['edition'], entry['licence']),
                                     ('Bundle', 'Publisher', '1', 'not stated'))
                    self.assertNotIn('written', entry)
                    self.assertNotIn('differs', entry)
                    self.assertNotIn('unpacked', entry)
                self.assertNotIn('archive', entries['A1'])
                shutil.rmtree(self.work / 'bundle')

    def test_repeated_call_writes_no_byte_and_keeps_existing_file(self):
        archive = self.work / 'bundle.zip'
        make_archive(archive, list(self.members.items()))
        self.fetch(archive)
        before = self.listing.read_text()
        owner = self.work / 'bundle' / 'checks.json'
        owner.write_bytes(b'owner bytes')
        result = self.fetch(archive)
        self.assertEqual([(m['written'], m['differs']) for m in result['members']], [(False, True), (False, False)])
        self.assertEqual(owner.read_bytes(), b'owner bytes')
        entry = next(e for e in acquire.read_source_list(self.listing) if e['id'] == 'A1--checks.json')
        self.assertEqual(entry['sha256'], hashlib.sha256(b'owner bytes').hexdigest())
        owner.write_bytes(self.members['checks.json'])
        self.fetch(archive)
        self.assertEqual(self.listing.read_text(), before)

    def test_a_change_of_the_source_list_during_the_download_stays(self):
        archive = self.work / 'bundle.zip'
        make_archive(archive, [('checks.json', b'{}'), ('old.json', b'{}')])
        self.fetch(archive)
        data = io.BytesIO()
        with zipfile.ZipFile(data, 'w') as bundle:
            bundle.writestr('checks.json', '{"a": 1}')
        archive.unlink()
        shutil.rmtree(self.work / 'bundle')

        def download(url, save, **_):
            # Another call changes the entries of the archive between the first read and the write of the source list.
            entries = {e['id']: e for e in acquire.read_source_list(self.listing)}
            acquire.upsert_entries(self.listing, [
                dict(entries['A1'], extraction='extraction-a', language='fr'),
                dict(entries['A1--checks.json'], extraction='extraction-b'),
                dict(entries['A1--old.json'], id='A1--late.json', path='bundle/late.json', member='late.json')])
            Path(save).write_bytes(data.getvalue())
        with mock.patch.object(acquire, 'acquire', side_effect=download):
            result = self.fetch(archive)
        entries = {e['id']: e for e in acquire.read_source_list(self.listing)}
        self.assertEqual((entries['A1'].get('extraction'), entries['A1'].get('language')), ('extraction-a', 'fr'))
        self.assertEqual(entries['A1--checks.json'].get('extraction'), 'extraction-b')
        self.assertEqual(entries['A1--checks.json']['sha256'], hashlib.sha256(b'{"a": 1}').hexdigest())
        # The archive holds neither member: the reply names both, also the member that the other call added.
        self.assertEqual(sorted(result['marked_members']), ['A1--late.json', 'A1--old.json'])
        for name in result['marked_members']:
            self.assertEqual((entries[name]['status'], entries[name]['reason']),
                             (acquire.INVALID_SOURCE, 'member absent from the archive'))

    def test_a_retrieval_of_another_kind_during_the_download_keeps_its_receipt(self):
        path = self.work / 'a.txt'
        receipt = dict(id='A', path='a.txt', download_url='svn://host/a', svn_revision=3, sha256='0' * 64)

        def download(url, save, **_):
            acquire.upsert_entry(self.listing, receipt)
            Path(save).write_bytes(b'text')
        with mock.patch.object(acquire, 'acquire', side_effect=download), \
                self.assertRaisesRegex(ValueError, 'separate source ID'):
            acquire.fetch('https://host/a.txt', path, self.listing, 'A')
        [entry] = acquire.read_source_list(self.listing)
        self.assertEqual((entry['svn_revision'], entry['sha256']), (3, '0' * 64))

    def test_unsafe_members_are_refused(self):
        archive = self.work / 'bundle.tar.gz'
        data = self.members['checks.json']
        make_archive(archive, [
            ('../escape.json', data), ('/absolute.json', data), ('safe.json', data),
            tar_entry('link.json', tarfile.SYMTYPE, target='/etc/passwd'),
            tar_entry('hard.json', tarfile.LNKTYPE, target='safe.json'),
            tar_entry('fifo', tarfile.FIFOTYPE), ('safe.json', data)])
        result = self.fetch(archive)
        reasons = {r['member']: r['reason'] for r in result['refused']}
        self.assertEqual(reasons, {'../escape.json': "name holds a '..' part", '/absolute.json': 'absolute name',
                                   'link.json': 'link member', 'hard.json': 'link member',
                                   'fifo': 'member is no regular file', 'safe.json': 'repeated member name'})
        self.assertEqual([m['id'] for m in result['members']], ['A1--safe.json'])
        self.assertFalse((self.work / 'escape.json').exists())
        self.assertEqual(sorted(p.name for p in (self.work / 'bundle').iterdir()), ['safe.json'])

    def test_zip_link_member_is_refused(self):
        archive = self.work / 'bundle.zip'
        info = zipfile.ZipInfo('link.json')
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        with zipfile.ZipFile(archive, 'w') as bundle:
            bundle.writestr(info, '/etc/passwd')
            bundle.writestr('safe.json', b'{}')
        result = self.fetch(archive)
        self.assertEqual(result['refused'], [{'member': 'link.json', 'reason': 'link member'}])
        self.assertFalse((self.work / 'bundle' / 'link.json').exists())

    def test_link_folder_inside_unpack_folder_is_refused(self):
        outside = self.work / 'outside'
        outside.mkdir()
        (self.work / 'bundle').mkdir()
        (self.work / 'bundle' / 'rules').symlink_to(outside, target_is_directory=True)
        archive = self.work / 'bundle.zip'
        make_archive(archive, list(self.members.items()))
        result = self.fetch(archive)
        self.assertEqual(result['refused'], [{'member': 'rules/triage_rules.json',
                                              'reason': 'path leaves the unpack folder'}])
        self.assertEqual(list(outside.iterdir()), [])

    def test_unreadable_archive_gets_invalid_source_mark(self):
        for name, data, reason in [('bad.zip', b'no zip bytes', 'unpack failed: File is not a zip file'),
                                   ('bad.tar.bz2', b'no tar bytes', 'unpack failed: '),
                                   ('bundle.7z', b"7z\xbc\xaf'\x1c", 'unpack failed: no 7z reader in the environment')]:
            with self.subTest(name=name):
                archive = self.work / name
                archive.write_bytes(data)
                result = acquire.fetch(self.URL, archive, self.listing, name)
                self.assertEqual(result['entry']['status'], acquire.INVALID_SOURCE)
                self.assertTrue(result['entry']['reason'].startswith(reason), result['entry']['reason'])
                self.assertEqual(result['entry']['sha256'], hashlib.sha256(data).hexdigest())
                self.assertNotIn('members', result)
                run = subprocess.run([sys.executable, '-B', ROOT / 'kb' / 'acquire.py', self.URL, '--path', archive,
                                      '--source-list', self.listing, '--id', name], capture_output=True, text=True)
                self.assertEqual(run.returncode, 2)

    def test_archive_without_regular_file(self):
        archive = self.work / 'empty.tgz'
        make_archive(archive, [(tar_entry('folder', tarfile.DIRTYPE)[0], b'')])
        result = self.fetch(archive)
        self.assertEqual((result['members'], result['refused']), ([], []))
        self.assertEqual([e['id'] for e in acquire.read_source_list(self.listing)], ['A1'])

    def test_member_entries_pass_through_extract(self):
        archive = self.work / 'bundle.zip'
        make_archive(archive, [('docs/a.md', b'# Alpha\n\nText one.\n'), ('other/a.md', b'# Beta\n\nText two.\n')])
        self.fetch(archive)
        out = self.work / 'out'
        # The working directory self.work holds the default folder of the Docling extractions $PWD/_local/sources/NAME.
        run = subprocess.run([sys.executable, '-B', ROOT / 'kb' / 'extract.py', '--source-list', self.listing,
                              '--out', out], capture_output=True, text=True, cwd=self.work)
        self.assertEqual(run.returncode, 0, run.stderr)
        manifest = json.loads((out / 'manifest.json').read_text())
        items = manifest['files']
        classes = {item['id']: item['class'] for item in items}
        self.assertEqual(classes, {'A1': 'unsupported', 'A1--docs--a.md': 'docling', 'A1--other--a.md': 'docling'})
        self.assertTrue((out / 'docling' / 'A1--docs--a.md.json').is_file())
        self.assertTrue((out / 'docling' / 'A1--other--a.md.json').is_file())

    def test_names_that_meet_on_one_disk_path(self):
        archive = self.work / 'bundle.zip'
        nfd = unicodedata.normalize('NFD', 'caf\u00e9.txt')
        make_archive(archive, [('A.txt', b'1'), ('a.txt', b'2'), ('caf\u00e9.txt', b'3'), (nfd, b'4'),
                               ('a/./b.txt', b'5'), ('a//b.txt', b'6'), ('x', b'7'), ('x/y', b'8'),
                               ('../up.txt', b'9'), ('/abs.txt', b'9'), ('c:d.txt', b'9')])
        result = self.fetch(archive)
        reasons = {r['member']: r['reason'] for r in result['refused']}
        self.assertEqual(reasons, {'a.txt': 'repeated member name', nfd: 'repeated member name',
                                   'a//b.txt': 'repeated member name', 'x/y': 'a parent path is a file',
                                   '../up.txt': "name holds a '..' part", '/abs.txt': 'absolute name',
                                   'c:d.txt': 'drive name'})
        self.assertEqual(sorted(m['id'] for m in result['members']),
                         sorted(['A1--A.txt', 'A1--caf\u00e9.txt', 'A1--a--b.txt', 'A1--x']))

    def test_damaged_member_marks_archive(self):
        archive = self.work / 'bundle.zip'
        make_archive(archive, [('a.txt', b'alpha bytes ' * 50)])
        data = bytearray(archive.read_bytes())
        info = zipfile.ZipFile(archive).infolist()[0]
        start = info.header_offset + 30 + len(info.filename.encode())
        data[start] ^= 0xFF
        archive.write_bytes(bytes(data))
        result = self.fetch(archive)
        self.assertEqual(result['entry']['status'], acquire.INVALID_SOURCE)
        self.assertTrue(result['entry']['reason'].startswith('unpack failed: member a.txt'), result['entry']['reason'])

    def test_parallel_registrations_keep_each_entry(self):
        program = ('import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); import acquire\n'
                   'for n in range(10): acquire.upsert_entries(Path(sys.argv[2]), [dict(id=f"{sys.argv[3]}-{n}", path="a")])')
        running = [subprocess.Popen([sys.executable, '-B', '-c', program, ROOT / 'kb', self.listing, str(number)])
                   for number in range(6)]
        self.assertEqual([process.wait() for process in running], [0] * 6)
        self.assertEqual(len(acquire.read_source_list(self.listing)), 60)

    def test_encoding_of_a_source_enters_the_entry_and_stays(self):
        path = self.work / 'd.txt'
        path.write_bytes('ł'.encode('iso8859-2'))
        command = [sys.executable, '-B', ROOT / 'kb' / 'acquire.py', self.URL, '--path', path, '--source-list',
                   self.listing, '--id', 'd']
        subprocess.run([*command, '--encoding', 'iso8859-2'], check=True, capture_output=True)
        for content in ('ł', 'łł'):
            path.write_bytes(content.encode('iso8859-2'))
            subprocess.run(command, check=True, capture_output=True)
            self.assertEqual(acquire.read_source_list(self.listing)[0]['encoding'], 'iso8859-2')
        run = subprocess.run([*command, '--encoding', 'cp99'], capture_output=True, text=True)
        self.assertEqual(run.returncode, 2)
        self.assertIn("encoding 'cp99': no text decoder has this name", run.stderr)
        acquire.fetch(self.URL, path, self.listing, 'e')
        self.assertNotIn('encoding', acquire.read_source_list(self.listing)[1])

    def test_long_member_name_gives_an_id_that_names_a_file(self):
        archive = self.work / 'long.zip'
        names = ['d/' * 60 + 'é' * 60 + end for end in ('a.csv', 'b.csv')] + ['short.csv']
        make_archive(archive, [(name, name.encode()) for name in names])
        first = [e['id'] for e in self.member_entries(archive)]
        self.assertEqual(len(set(first)), 3)
        self.assertIn('A1--short.csv', first)
        self.assertTrue(all(len(value.encode()) <= acquire.LONGEST_ID for value in first), first)
        self.assertEqual([e['id'] for e in self.member_entries(archive)], first)

    def member_entries(self, archive):
        acquire.fetch(self.URL, archive, self.listing, 'A1')
        return [e for e in acquire.read_source_list(self.listing) if e.get('member')]

    def test_two_members_with_one_id_get_two_entries_and_keep_them_in_each_order(self):
        for number, names in enumerate((['a/b.json', 'a--b.json'], ['a--b.json', 'a/b.json'], ['A/b.json', 'a--b.json'])):
            with self.subTest(names=names):
                archive = self.work / f'pair{number}.zip'
                listing = self.work / f'pair{number}.jsonl'
                make_archive(archive, [(name, name.encode()) for name in names])
                acquire.fetch(self.URL, archive, listing, 'A1')
                first = {e['member']: (e['id'], e['path']) for e in acquire.read_source_list(listing) if e.get('member')}
                self.assertEqual({m: p for m, (_, p) in first.items()}, {n: f'pair{number}/{n}' for n in names})
                self.assertEqual(len({i.casefold() for i, _ in first.values()}), 2)
                self.assertEqual(first[names[0]][0], acquire.member_id('A1', names[0]))
                archive.unlink()
                make_archive(archive, [(name, name.encode()) for name in reversed(names)])
                self.assertEqual(acquire.fetch(self.URL, archive, listing, 'A1')['refused'], [])
                self.assertEqual(first, {e['member']: (e['id'], e['path'])
                                         for e in acquire.read_source_list(listing) if e.get('member')})

    def test_damaged_member_keeps_the_other_members_and_the_reply_names_it(self):
        for name, method in (('stored.zip', zipfile.ZIP_STORED), ('deflated.zip', zipfile.ZIP_DEFLATED)):
            with self.subTest(name=name):
                archive, listing = self.work / name, self.work / (name + '.jsonl')
                with zipfile.ZipFile(archive, 'w', method) as bundle:
                    for member in ('a.csv', 'b.csv', 'c.csv'):
                        bundle.writestr(member, f'{member} text ' * 40)
                data = bytearray(archive.read_bytes())
                info = zipfile.ZipFile(archive).getinfo('b.csv')
                start = info.header_offset + 30 + len(info.filename)
                data[start:start + 4] = b'\xff\xff\xff\xff'
                archive.write_bytes(bytes(data))
                run = subprocess.run([sys.executable, '-B', ROOT / 'kb' / 'acquire.py', self.URL, '--path', archive,
                                      '--source-list', listing, '--id', 'A1'], capture_output=True, text=True)
                self.assertEqual(run.returncode, 0, run.stderr)
                entries = {e['id']: e for e in acquire.read_source_list(listing)}
                self.assertEqual({k: e.get('status') for k, e in entries.items()},
                                 {'A1': None, 'A1--a.csv': None, 'A1--b.csv': acquire.INVALID_SOURCE, 'A1--c.csv': None})
                self.assertTrue(entries['A1--b.csv']['reason'].startswith('unpack failed: member b.csv: '))
                self.assertIsNone(entries['A1--b.csv']['sha256'])
                [gap] = entries['A1']['unpack_gaps']
                self.assertIn('member b.csv', gap)
                self.assertIn('The member gave no file', gap)
                self.assertIn(gap, [json.loads(line).get('gap') for line in run.stderr.splitlines()])
                # A readable archive takes the marks and the gaps away.
                archive.unlink()
                with zipfile.ZipFile(archive, 'w') as bundle:
                    for member in ('a.csv', 'b.csv', 'c.csv'):
                        bundle.writestr(member, f'{member} text ' * 40)
                acquire.fetch(self.URL, archive, listing, 'A1')
                entries = acquire.read_source_list(listing)
                self.assertEqual([(e.get('status'), e.get('unpack_gaps')) for e in entries], [(None, None)] * 4)

    def test_archive_that_ends_too_early_gives_the_members_before_the_end(self):
        archive = self.work / 'cut.tgz'
        data = [(f'{name}.bin', b''.join(hashlib.sha256(bytes([n, i % 256, i // 256])).digest() for i in range(9000)))
                for n, name in enumerate('abc')]
        make_archive(archive, data)
        archive.write_bytes(archive.read_bytes()[:int(archive.stat().st_size * 0.8)])
        result = self.fetch(archive)
        entries = {e['id']: e for e in acquire.read_source_list(self.listing)}
        self.assertIsNone(entries['A1'].get('status'))
        self.assertEqual([entries[i].get('status') for i in ('A1--a.bin', 'A1--b.bin')], [None, None])
        self.assertTrue(any('c.bin' in gap for gap in entries['A1']['unpack_gaps']), entries['A1']['unpack_gaps'])
        self.assertEqual(result['entry']['unpack_gaps'], entries['A1']['unpack_gaps'])

    def test_unpack_stops_a_member_at_the_limit_names_it_and_a_later_call_writes_it(self):
        archive = self.work / 'big.zip'
        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr('a.txt', b'small')
            bundle.writestr('big.bin', bytes(2_000_000))
            bundle.writestr('z.txt', b'small too')
        run = subprocess.run([sys.executable, '-B', ROOT / 'kb' / 'acquire.py', self.URL, '--path', archive,
                              '--source-list', self.listing, '--id', 'A1', '--max-unpacked-bytes', '1000'],
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        [refused] = json.loads(run.stdout)['refused']
        self.assertEqual(refused['member'], 'big.bin')
        for text in ('limit of 1000 bytes', '2000000 bytes', 'wrote 5 bytes', '--max-unpacked-bytes'):
            self.assertIn(text, refused['reason'])
        self.assertFalse((self.work / 'big' / 'big.bin').exists())
        self.assertEqual([e['id'] for e in acquire.read_source_list(self.listing)], ['A1', 'A1--a.txt', 'A1--z.txt'])
        self.assertEqual(sorted(p.name for p in (self.work / 'big').iterdir()), ['a.txt', 'z.txt'])
        result = acquire.fetch(self.URL, archive, self.listing, 'A1', max_unpacked_bytes=0)
        self.assertEqual([(m['id'], m['written']) for m in result['members']],
                         [('A1--a.txt', False), ('A1--big.bin', True), ('A1--z.txt', False)])
        self.assertNotIn('unpack_gaps', result['entry'])

    def test_unpack_without_a_limit_keeps_the_reserve_of_the_disk(self):
        archive = self.work / 'big.zip'
        make_archive(archive, [('a.txt', b'small'), ('big.bin', bytes(5000))])
        usage = mock.Mock(free=acquire.FREE_RESERVE + 1000)
        with mock.patch.object(acquire.shutil, 'disk_usage', return_value=usage):
            result = self.fetch(archive)
            self.assertIn(f'the {acquire.FREE_RESERVE} bytes that stay free', result['refused'][0]['reason'])
            self.assertEqual([m['id'] for m in result['members']], ['A1--a.txt'])
            result = acquire.fetch(self.URL, archive, self.listing, 'A1', max_unpacked_bytes=0)
        self.assertEqual([m['id'] for m in result['members']], ['A1--a.txt', 'A1--big.bin'])

    def test_a_false_size_in_the_archive_does_not_pass_the_limit(self):
        limit = acquire._UnpackLimit(self.work, 10)
        with self.assertRaises(acquire._OverLimit):
            acquire.write_member(io.BytesIO(bytes(200_000)), self.work / 'x', limit=limit)
        self.assertEqual(list(self.work.iterdir()), [])

    def test_existing_file_keeps_the_address_and_the_edition_of_its_bytes(self):
        path = self.work / 'd.csv'
        path.write_text('a\n1\n')
        acquire.fetch('https://one.example/d.csv', path, self.listing, 'd', edition='1', title='T1')
        for _ in range(2):
            run = subprocess.run([sys.executable, '-B', ROOT / 'kb' / 'acquire.py', 'https://two.example/d.csv', '--path',
                                  path, '--source-list', self.listing, '--id', 'd', '--edition', '2', '--licence', 'CC0',
                                  '--title', 'T2'],
                                 capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            [entry] = acquire.read_source_list(self.listing)
            self.assertEqual((entry['download_url'], entry['url'], entry['edition'], entry['licence'],
                              entry['title']), ('https://one.example/d.csv', 'https://one.example/d.csv', '1', None, 'T1'))
            self.assertEqual(entry['other_addresses'],
                             [dict(download_url='https://two.example/d.csv', edition='2', licence='CC0', title='T2',
                                   observed=False)])
            [notice] = [json.loads(line)['notice'] for line in run.stderr.splitlines()]
            for text in ('come from https://one.example/d.csv (edition 1)', 'did not read https://two.example/d.csv',
                         "title 'T2' (entry: T1)", "licence 'CC0' (entry: not stated)"):
                self.assertIn(text, notice)
        # Without an edition the notice names the absent value. Changed bytes take the given address.
        result = acquire.fetch('https://three.example/d.csv', path, self.listing, 'd')
        self.assertIn('https://three.example/d.csv (edition not stated)', result['notice'])
        path.write_text('a\n2\n')
        result = acquire.fetch('https://two.example/d.csv', path, self.listing, 'd', edition='2')
        self.assertEqual((result['entry']['download_url'], result['entry']['edition']), ('https://two.example/d.csv', '2'))
        self.assertNotIn('notice', result)
        self.assertEqual([a['download_url'] for a in result['entry']['other_addresses']], ['https://three.example/d.csv'])

    def test_changed_archive_marks_old_member_entries(self):
        archive = self.work / 'bundle.tgz'
        make_archive(archive, [('one.txt', b'1'), ('two.txt', b'2')])
        self.fetch(archive)
        archive.unlink()
        make_archive(archive, [('one.txt', b'1')])
        result = self.fetch(archive)
        self.assertEqual(result['marked_members'], ['A1--two.txt'])
        entry = next(e for e in acquire.read_source_list(self.listing) if e['id'] == 'A1--two.txt')
        self.assertEqual((entry['status'], entry['reason']), (acquire.INVALID_SOURCE, 'member absent from the archive'))
        archive.write_bytes(b'damaged')
        result = self.fetch(archive)
        self.assertEqual(sorted(result['marked_members']), ['A1--one.txt', 'A1--two.txt'])

    def test_member_id_of_another_entry_is_refused(self):
        other = self.work / 'other.txt'
        other.write_text('other')
        acquire.fetch(self.URL, other, self.listing, 'A1--one.txt')
        archive = self.work / 'bundle.zip'
        make_archive(archive, [('one.txt', b'1')])
        run = subprocess.run([sys.executable, '-B', ROOT / 'kb' / 'acquire.py', self.URL, '--path', archive,
                              '--source-list', self.listing, '--id', 'A1'], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout)['refused'],
                         [{'member': 'one.txt', 'reason': 'id A1--one.txt belongs to another entry'}])
        self.assertIn('"refused"', run.stderr)
        entry = next(e for e in acquire.read_source_list(self.listing) if e['id'] == 'A1--one.txt')
        self.assertEqual(entry['path'], 'other.txt')

    def test_plain_file_has_no_archive_keys(self):
        path = self.work / 'notes.md'
        path.write_text('# Notes\n')
        result = acquire.fetch(self.URL, path, self.listing, 'N1')
        self.assertNotIn('members', result)
        self.assertEqual(set(result['entry']), set(acquire.ENTRY_FIELDS))

    def test_archive_suffix_match(self):
        self.assertEqual([acquire.archive_suffix(n) for n in
                          ('A.TAR.BZ2', 'a.tar.bz', 'a.tgz', 'a.zip', 'a.7z', 'a.tar', '.zip', 'a.gz')],
                         ['.tar.bz2', '.tar.bz', '.tgz', '.zip', '.7z', None, None, None])
        self.assertEqual(acquire.unpack_folder(Path('x/Loinc_2.83.zip')), Path('x/Loinc_2.83'))


if __name__ == '__main__':
    unittest.main()
