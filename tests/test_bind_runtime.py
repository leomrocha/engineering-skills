"""Runtime binding for a project whose skills came from a Skills CLI install, and an install check of the package
of this repository."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = [ROOT / 'skills' / name / 'scripts' / 'bind_runtime.py' for name in ('knowledge-curation', 'knowledge-search')]


class BindRuntime(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.project = self.work / 'project'
        self.project.mkdir()
        self.package = self.make_package(self.work / 'package', b'synthetic database')

    def make_package(self, root, database):
        files = {
            'kb/engineering/engineering.sqlite3': database,
            'kb/hello.py': b'import json,os\nprint(json.dumps({"runtime": os.environ["ENGINEERING_SKILLS_RUNTIME"]}))\n',
            'installers/multiclient/adapter/run.py': (ROOT / 'installers/multiclient/adapter/run.py').read_bytes(),
            'unlisted.txt': b'outside the manifest',
        }
        for name, data in files.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_bytes(data)
        listed = sorted(n for n in files if n != 'unlisted.txt') + ['engineering-package.json']
        (root / 'engineering-package.json').write_text(json.dumps({'version': '9.8.7', 'files': listed}))
        return root

    def bind(self, *args, script=SCRIPTS[0]):
        return subprocess.run([sys.executable, '-B', script, '--project', self.project, *args],
                              capture_output=True, text=True)

    def test_skill_copies_are_identical_and_listed(self):
        self.assertEqual(SCRIPTS[0].read_bytes(), SCRIPTS[1].read_bytes())
        files = json.loads((ROOT / 'engineering-package.json').read_text())['files']
        for script in SCRIPTS:
            self.assertIn(script.relative_to(ROOT).as_posix(), files)

    def test_binding_runs_runtime_command(self):
        run = self.bind('--runtime', self.package)
        self.assertEqual(run.returncode, 0, run.stderr)
        result = json.loads(run.stdout)
        self.assertEqual(result['status'], 'BOUND')
        runtime = self.project / result['runtime_path']
        self.assertTrue((runtime / 'kb/hello.py').is_file())
        self.assertFalse((runtime / 'unlisted.txt').exists())
        binding = json.loads((self.project / '.engineering-skills/binding.json').read_text())
        self.assertEqual(binding['package_version'], '9.8.7')
        self.assertEqual(binding['runtime_path'], result['runtime_path'])
        helper = subprocess.run([sys.executable, '-B', self.project / '.engineering-skills/run.py', 'kb/hello.py'],
                                capture_output=True, text=True)
        self.assertEqual(helper.returncode, 0, helper.stderr)
        self.assertEqual(json.loads(helper.stdout)['runtime'], str(runtime.resolve()))
        self.assertEqual(sorted(p.name for p in (self.project / '.engineering-skills/runtime').iterdir()), [runtime.name])

    def test_rerun_is_unchanged_from_either_skill(self):
        self.assertEqual(self.bind('--runtime', self.package).returncode, 0)
        run = self.bind('--runtime', self.package, script=SCRIPTS[1])
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout)['status'], 'UNCHANGED')

    def test_other_runtime_is_refused(self):
        self.assertEqual(self.bind('--runtime', self.package).returncode, 0)
        before = (self.project / '.engineering-skills/binding.json').read_bytes()
        other = self.make_package(self.work / 'other', b'another database')
        run = self.bind('--runtime', other)
        self.assertEqual(run.returncode, 2)
        self.assertIn('existing binding names another runtime', json.loads(run.stderr)['error'])
        self.assertEqual((self.project / '.engineering-skills/binding.json').read_bytes(), before)
        self.assertEqual(len(list((self.project / '.engineering-skills/runtime').iterdir())), 1)

    def test_missing_manifest_file_writes_nothing(self):
        (self.package / 'kb/hello.py').unlink()
        run = self.bind('--runtime', self.package)
        self.assertEqual(run.returncode, 2)
        self.assertIn('manifest file missing', json.loads(run.stderr)['error'])
        self.assertFalse((self.project / '.engineering-skills/binding.json').exists())
        self.assertFalse((self.project / '.engineering-skills/run.py').exists())
        self.assertEqual(list((self.project / '.engineering-skills/runtime').iterdir()), [])

    @unittest.skipUnless(shutil.which('git'), 'git not installed')
    def test_clone_from_local_repository(self):
        subprocess.run(['git', 'init', '--quiet', self.package], check=True)
        subprocess.run(['git', '-C', self.package, 'add', '.'], check=True)
        subprocess.run(['git', '-C', self.package, '-c', 'user.name=t', '-c', 'user.email=t@example.invalid',
                        'commit', '--quiet', '-m', 'synthetic'], check=True)
        run = self.bind('--clone', self.package.as_uri())
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout)['status'], 'BOUND')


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
        run = subprocess.run([sys.executable, '-B', SCRIPTS[0], '--project', cls.project, '--runtime', ROOT],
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
