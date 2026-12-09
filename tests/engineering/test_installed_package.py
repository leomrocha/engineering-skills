"""Install check of the package of this repository: bind_runtime.py --runtime, a search on the installed
engineering KB and the build command help."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / 'skills' / 'knowledge-curation' / 'scripts' / 'bind_runtime.py'


class InstalledPackage(unittest.TestCase):
    """bind_runtime.py --runtime installs the package of this repository into a temporary project one time
    per class. Each test runs a command of the installed runtime through .engineering-skills/run.py."""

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

    def test_search_on_the_installed_engineering_kb(self):
        run = self.run_installed('kb/knowledge.py', '--db', self.runtime / 'kb/engineering/engineering.sqlite3',
                                 'search', 'verification')
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('FHWA-METHOD', [row['id'] for row in json.loads(run.stdout)])

    def test_build_command_help(self):
        run = self.run_installed('kb/build.py', '--help')
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('--source-list', run.stdout)


if __name__ == '__main__':
    unittest.main()
