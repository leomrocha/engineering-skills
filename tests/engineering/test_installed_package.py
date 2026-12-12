"""Install check of the package of this repository: bind_runtime.py --runtime, a search on the installed
engineering KB and the build command help. The package holds no database: the test adds a copy of the
database file of the old schema that KB_TEST_DB names, else a synthetic database (tests/old_schema.py).
The search skips without KB_TEST_DB."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / 'skills' / 'knowledge-curation' / 'scripts' / 'bind_runtime.py'
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import RUNTIME_DATABASE, add_runtime_database, build_runtime, needs_old_schema  # noqa: E402


class InstalledPackage(unittest.TestCase):
    """bind_runtime.py --runtime installs the package of this repository into a temporary project one time
    per class. The runtime is the built package with the database of add_runtime_database. Each test
    runs a command of the installed runtime through .engineering-skills/run.py."""

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.work = Path(tmp.name)
        cls.project = cls.work / 'project'
        cls.project.mkdir()
        package = build_runtime(cls.work / 'package')
        add_runtime_database(package)
        run = subprocess.run([sys.executable, '-B', SCRIPT, '--project', cls.project, '--runtime', package],
                             capture_output=True, text=True)
        if run.returncode:
            raise AssertionError(run.stderr)
        cls.runtime = cls.project / json.loads(run.stdout)['runtime_path']

    def run_installed(self, *args):
        return subprocess.run([sys.executable, '-B', self.project / '.engineering-skills/run.py', *map(str, args)],
                              cwd=self.work, capture_output=True, text=True)

    @needs_old_schema
    def test_search_on_the_installed_engineering_kb(self):
        run = self.run_installed('kb/knowledge.py', '--db', self.runtime / RUNTIME_DATABASE,
                                 'search', 'verification')
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('FHWA-METHOD', [row['id'] for row in json.loads(run.stdout)])

    def test_build_command_help(self):
        run = self.run_installed('kb/build.py', '--help')
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('--source-list', run.stdout)


if __name__ == '__main__':
    unittest.main()
