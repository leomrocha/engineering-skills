"""Exercise writing-default and pinned-brief resolution through the runtime CLI."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'kb'))


class OpenedFiles(unittest.TestCase):
    def test_a_lookup_opens_its_own_file_only(self):
        import mcp_catalog
        import writing_profile
        opened, original = [], mcp_catalog.open_collection
        path = ROOT/'kb/controlled-language/ontology.sqlite3'
        if not path.is_file():
            self.skipTest('the controlled-language file is absent')

        def follow(name, *args, **options):
            opened.append(Path(name))
            return original(name, *args, **options)

        with patch.object(mcp_catalog, 'open_collection', follow):
            self.assertEqual(writing_profile.lookup_evidence('imperative')['outcome'], 'checked')
        self.assertEqual(opened, [path])


class WritingProfile(unittest.TestCase):
    def test_defaults_documents_and_actual_lookup(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder).resolve()

            def cli(*args, ok=True):
                env = dict(os.environ, XDG_CONFIG_HOME=str(work / 'config'))
                env.pop('ENGINEERING_SKILLS_BINDING', None)
                result = subprocess.run(
                    [sys.executable, '-B', ROOT/'kb/writing_profile.py', '--project', work, *args],
                    capture_output=True, text=True, env=env, check=False,
                )
                self.assertEqual(result.returncode, 0 if ok else 2, result.stderr)
                return json.loads(result.stdout) if ok else result.stderr

            self.assertEqual(cli('defaults'), {'project': 'global', 'global': 'common'})
            cli('set-default', 'global', 'engineering-english')
            doc = ('brief', '--document', 'inspection', '--task', 'instructions', '--language', 'en', '--mode', 'discussion')
            first = cli(*doc, '--term', 'imperative')
            self.assertEqual(first['brief']['profile'], 'engineering-english')
            self.assertEqual(first['lookup']['outcome'], 'checked')
            self.assertGreater(len(first['lookup']['passages']), 0)
            self.assertEqual(len(first['brief']['review_steps']), 1)
            pin = work/'brief.json'
            pin.write_text(json.dumps(first))
            cli('set-default', 'global', 'common')
            self.assertEqual(cli(*doc)['brief']['profile'], 'common')
            self.assertEqual(cli(*doc, '--pin', pin)['brief'], first['brief'])
            self.assertIn('context changed', cli(*doc, '--document', 'changed', '--pin', pin, ok=False))
            cli('set-default', 'project', 'engineering-english')
            self.assertEqual(cli(*doc)['brief']['profile'], 'engineering-english')
            unavailable = cli(*doc, '--language', 'fr', '--profile', 'engineering-english', '--mode', 'standard')
            self.assertEqual(unavailable['brief']['profile'], 'common')
            self.assertEqual({item['operation'] for item in unavailable['unable_to_run']}, {'formal-check', 'profile'})
