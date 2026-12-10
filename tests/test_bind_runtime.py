"""Runtime binding for a project whose skills came from a Skills CLI install."""
import hashlib
import importlib.util
import json
from pathlib import Path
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

    def test_binding_records_installed_database(self):
        run = self.bind('--runtime', self.package)
        self.assertEqual(run.returncode, 0, run.stderr)
        binding = json.loads((self.project / '.engineering-skills/binding.json').read_text())
        self.assertNotIn('database_sha256', binding)
        self.assertEqual(binding['installed_kb_sha256'], hashlib.sha256(b'synthetic database').hexdigest())
        self.assertRegex(binding['installed_at'], r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')

    def test_database_change_logs_info_and_keeps_binding(self):
        self.assertEqual(self.bind('--runtime', self.package).returncode, 0)
        before = (self.project / '.engineering-skills/binding.json').read_bytes()
        other = self.make_package(self.work / 'other', b'another database')
        run = self.bind('--runtime', other)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout)['status'], 'UNCHANGED')
        self.assertIn('INFO database changed since install', run.stderr)
        self.assertEqual((self.project / '.engineering-skills/binding.json').read_bytes(), before)

    def test_rerun_keeps_runtime_name_of_binding_with_database_checksum(self):
        # A binding written before the runtime folder checksum left out the database
        # names the runtime folder with the checksum with the database and holds database_sha256.
        bound = json.loads(self.bind('--runtime', self.package).stdout)
        spec = importlib.util.spec_from_file_location('bind_runtime', SCRIPTS[0])
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        runtime = self.project / bound['runtime_path']
        legacy = runtime.with_name('9.8.7-' + module.tree_hash(runtime, with_database=True)[:12])
        self.assertNotEqual(legacy, runtime)
        runtime.rename(legacy)
        binding_path = self.project / '.engineering-skills/binding.json'
        binding = json.loads(binding_path.read_text())
        binding['runtime_path'] = legacy.relative_to(self.project).as_posix()
        binding['database_sha256'] = binding.pop('installed_kb_sha256')
        binding.pop('installed_at')
        binding_path.write_text(json.dumps(binding, indent=2) + '\n')
        before = binding_path.read_bytes()
        for script in SCRIPTS:
            run = self.bind('--runtime', self.package, script=script)
            self.assertEqual(run.returncode, 0, run.stderr)
            result = json.loads(run.stdout)
            self.assertEqual(result['status'], 'UNCHANGED')
            self.assertEqual(result['runtime_path'], binding['runtime_path'])
            self.assertNotIn('INFO database changed since install', run.stderr)
        self.assertEqual(binding_path.read_bytes(), before)
        self.assertEqual(list((self.project / '.engineering-skills/runtime').iterdir()), [legacy])

    def test_other_runtime_is_refused(self):
        self.assertEqual(self.bind('--runtime', self.package).returncode, 0)
        before = (self.project / '.engineering-skills/binding.json').read_bytes()
        other = self.make_package(self.work / 'other', b'synthetic database')
        (other / 'kb/hello.py').write_bytes(b'print("another runtime")\n')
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

    def test_clone_option_is_refused_and_path_binds(self):
        # The script has no clone option. The user binds a cloned repository by its path with --runtime.
        run = self.bind('--clone', self.package.as_uri())
        self.assertEqual(run.returncode, 2)
        self.assertIn('--runtime', run.stderr)
        self.assertFalse((self.project / '.engineering-skills').exists())
        for script in SCRIPTS:
            self.assertNotIn(b'--clone', script.read_bytes())
        run = self.bind('--runtime', self.package)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout)['status'], 'BOUND')


if __name__ == '__main__':
    unittest.main()
