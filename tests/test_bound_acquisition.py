"""Public acquisition CLI, isolated client and a movable source register."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
URL = 'svn://publisher.example/repository/docs/manual.odt'


class BoundAcquisition(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.project = self.work / 'sample'
        self.control = self.project / '.engineering-skills'
        self.control.mkdir(parents=True)
        self.source = self.project / '_local' / 'manual.odt'
        self.source.parent.mkdir()
        self.listing = self.project / 'kb' / 'demo' / 'sources.jsonl'
        self.listing.parent.mkdir(parents=True)
        self.client = self.work / 'svn'

    def cli(self, url=URL, *options, status=0, source=None, identifier='one'):
        result = subprocess.run(
            [sys.executable, '-B', ROOT / 'kb/acquire.py', url, '--path', source or self.source,
             '--source-list', self.listing, '--id', identifier, *options],
            env=dict(os.environ, PATH=str(self.work), ENGINEERING_SKILLS_BINDING=str(self.control / 'binding.json')),
            capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, status, result.stderr)
        return json.loads(result.stdout or result.stderr)

    def stub(self, status):
        self.client.write_text(f"""#!{sys.executable} -B
import os, sys
args = sys.argv[1:]
assert args[0] == 'cat' and '--no-auth-cache' in args and '--non-interactive' in args
assert args[args.index('--config-dir') + 1] == os.environ['HOME']
assert '--ignore-keywords' in args
assert args[-4:] == ['--revision', '3492', '--', '{URL}@3492']
sys.stdout.buffer.write(b'raw\\x00$Id$\\r\\n')
sys.exit({status})
""")
        self.client.chmod(0o700)

    def test_move_bound_project_and_keep_external_absolute(self):
        self.source.write_bytes(b'local')
        before = {'id': 'one', 'path': str(self.source), 'sha256': hashlib.sha256(b'local').hexdigest(),
                  'review': {'language': 'fr'}}
        self.listing.write_text(json.dumps(before) + '\n')
        self.cli('https://publisher.example/manual.odt')
        first = json.loads(self.listing.read_text())
        self.assertEqual(first['review'], before['review'])
        self.assertEqual(first['path'], '../../_local/manual.odt')
        external = self.work / 'outside'
        external.write_bytes(b'external')
        result = self.cli('https://publisher.example/outside', source=external, identifier='two')
        self.assertEqual(result['entry']['path'], str(external))
        moved = self.project.rename(self.work / 'moved')
        listing = moved / self.listing.relative_to(self.project)
        entries = list(map(json.loads, listing.read_text().splitlines()))
        self.assertEqual([(listing.parent / e['path']).read_bytes() for e in entries], [b'local', b'external'])

    def test_svn_revision_failure_and_retry(self):
        self.listing.write_text(json.dumps(dict(id='one', path='manual.odt', status='invalid-source',
                                                reason='DH_KEY_TOO_SMALL', download_url='https://publisher.example')) + '\n')
        args = (URL, '--svn-revision', '3492')
        result = self.cli(*args, status=2)
        self.assertEqual(result['entry']['reason'], 'cannot launch local svn client')
        self.stub(1)
        result = self.cli(*args, status=2)
        self.assertFalse(self.source.exists())
        self.assertEqual(result['entry']['reason'], 'svn cat failed (exit 1)')
        self.assertEqual(list(self.source.parent.iterdir()), [])
        self.stub(0)
        result = self.cli(*args)
        entry = result['entry']
        self.assertEqual(self.source.read_bytes(), b'raw\x00$Id$\r\n')
        self.assertEqual(entry['sha256'], hashlib.sha256(self.source.read_bytes()).hexdigest())
        self.assertEqual(entry['svn_revision'], 3492)
        self.assertEqual(entry['download_url'], URL)
        self.assertTrue(entry['svn_retrieved'])
        self.assertTrue(result['downloaded'])
        self.assertEqual([x['reason'] for x in entry['acquisition_failures']],
                         ['DH_KEY_TOO_SMALL', 'cannot launch local svn client', 'svn cat failed (exit 1)'])
        self.client.unlink()
        prior = self.listing.read_bytes()
        self.assertFalse(self.cli(*args)['downloaded'])
        self.assertEqual(self.listing.read_bytes(), prior)
        self.cli(URL, '--svn-revision', '3493', status=2)
        self.source.write_bytes(b'unrelated')
        self.cli(*args, status=2)
        self.assertEqual(self.listing.read_bytes(), prior)

    def test_missing_registered_file_rejects_replacement_before_publish(self):
        args = (URL, '--svn-revision', '3492')
        self.stub(0)
        first = self.cli(*args)
        prior = self.listing.read_bytes()
        self.source.unlink()
        self.stub(1)
        self.assertIn('svn cat failed', self.cli(*args, status=2)['error'])
        self.assertEqual(self.listing.read_bytes(), prior)
        self.assertFalse(self.source.exists())
        self.stub(0)
        self.client.write_text(self.client.read_text().replace('raw', 'other'))
        self.assertIn('differs from the recorded digest', self.cli(*args, status=2)['error'])
        self.assertFalse(self.source.exists())
        self.assertEqual(self.listing.read_bytes(), prior)
        self.assertEqual(list(self.source.parent.iterdir()), [])
        self.stub(0)
        restored = self.cli(*args)
        self.assertTrue(restored['downloaded'])
        self.assertEqual(restored['entry']['sha256'], first['entry']['sha256'])

    def test_refuse_unpinned_or_credential_url(self):
        self.cli(status=2)
        self.cli(URL, '--svn-revision', '0', status=2)
        self.cli('svn://user@publisher.example/name', '--svn-revision', '3492', status=2)
        self.cli('svn+ssh://publisher.example/name', '--svn-revision', '3492', status=2)
        self.assertFalse(self.listing.exists())
        self.assertFalse(self.source.exists())
