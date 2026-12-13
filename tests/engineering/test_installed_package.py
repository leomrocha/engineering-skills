"""Check installed code against an explicitly designated read-only legacy KB."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / 'skills' / 'knowledge-curation' / 'scripts' / 'bind_runtime.py'
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB, needs_old_schema  # noqa: E402


class InstalledPackage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.work = Path(tmp.name)
        cls.project = cls.work / 'project'
        cls.project.mkdir()
        run = subprocess.run([sys.executable, '-B', SCRIPT, '--project', cls.project, '--runtime', ROOT],
                             capture_output=True, text=True)
        if run.returncode:
            raise AssertionError(run.stderr)
        cls.runtime = cls.project / json.loads(run.stdout)['runtime_path']

    def run_installed(self, *args):
        return subprocess.run([sys.executable, '-B', self.project / '.engineering-skills/run.py', *map(str, args)],
                              cwd=self.work, capture_output=True, text=True)

    @needs_old_schema
    def test_search_on_the_installed_engineering_kb(self):
        run = self.run_installed('kb/knowledge.py', '--db', OLD_SCHEMA_DB,
                                 'search', 'verification')
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('FHWA-METHOD', [row['id'] for row in json.loads(run.stdout)])

    def test_build_command_help(self):
        run = self.run_installed('kb/build.py', '--help')
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('--source-list', run.stdout)


if __name__ == '__main__':
    unittest.main()
