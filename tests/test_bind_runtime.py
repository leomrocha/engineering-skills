"""Runtime binding for a project whose skills came from a Skills CLI install."""
import hashlib
import importlib.util
import json
from pathlib import Path
import re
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
            'installers/multiclient/adapter/bind_runtime.py': (ROOT/'installers/multiclient/adapter/bind_runtime.py').read_bytes(),
            'kb/hello.py': b'import json,os\nprint(json.dumps({"runtime": os.environ["ENGINEERING_SKILLS_RUNTIME"]}))\n',
            'installers/multiclient/adapter/run.py': (ROOT / 'installers/multiclient/adapter/run.py').read_bytes(),
            'kb/mcp-catalog.json': b'{"first": "kb/first.sqlite3", "second": "kb/second.sqlite3"}',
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

    def test_the_reply_names_the_driver_of_the_package_and_installs_it_on_request_only(self):
        """The package holds an invented driver module. No test starts an installation."""
        self.assertIn('holds no harness/local_models.py', json.loads(self.bind('--runtime', self.package).stdout)['postgresql']['reason'])
        (self.package / 'harness').mkdir()
        (self.package / 'harness/__init__.py').touch()
        module = "import json, sys\nfrom pathlib import Path\nLOG = Path(__file__).with_name('calls')\n" \
                 "def driver_state(**more):\n    return dict(driver='3.3.0', root=more['root'], seconds=more.get('seconds'))\n" \
                 "def install_driver(**more):\n    LOG.write_text('installed')\n    if more.get('seconds') == 5: raise ValueError('no network')\n"
        (self.package / 'harness/local_models.py').write_text(module)
        calls, root = self.package / 'harness/calls', str(self.package.resolve())
        script = ROOT / 'installers/multiclient/adapter/bind_runtime.py'
        found = self.bind('--runtime', self.package, script=script)
        self.assertEqual((found.returncode, json.loads(found.stdout)['postgresql'], calls.exists()), (0, dict(driver='3.3.0', root=root, seconds=None), False))
        found = self.bind('--runtime', self.package, '--postgresql', script=script)
        self.assertEqual((found.returncode, calls.exists()), (0, True))
        found = self.bind('--runtime', self.package, '--postgresql', '--postgresql-seconds', '5', script=script)
        reply = json.loads(found.stdout)
        self.assertEqual((found.returncode, reply['status'], reply['postgresql']['fault'], reply['postgresql']['seconds']), (2, 'UNCHANGED', 'no network', 5))
        self.assertIn('The project is bound, and the PostgreSQL driver is not installed: no network', found.stderr)

    def test_bind_excludes_database_and_local_environment(self):
        (self.package/'.env').write_text('PRIVATE=fixture')
        manifest = self.package/'engineering-package.json'
        data = json.loads(manifest.read_text())
        data['files'].append('.env')
        manifest.write_text(json.dumps(data))
        result = json.loads(self.bind('--runtime', self.package).stdout)
        runtime = self.project/result['runtime_path']
        self.assertFalse(list(runtime.rglob('*.sqlite3')))
        self.assertFalse((runtime/'.env').exists())
        self.assertFalse((self.project/'.engineering-skills/data.json').exists())
        (self.package/'kb/engineering/engineering.sqlite3').write_bytes(b'other fixture')
        result = json.loads(self.bind('--runtime', self.package).stdout)
        self.assertEqual(result['status'], 'UNCHANGED')

    def test_disguised_sqlite_file_blocks_code_staging(self):
        (self.package/'kb/hello.py').write_bytes(b'SQLite format 3\0' + bytes(100))
        run = self.bind('--runtime', self.package)
        self.assertEqual(run.returncode, 2)
        self.assertIn('unexpected SQLite file', run.stderr)
        self.assertFalse((self.project/'.engineering-skills').exists())

    def test_other_runtime_is_refused(self):
        self.assertEqual(self.bind('--runtime', self.package).returncode, 0)
        before = (self.project / '.engineering-skills/binding.json').read_bytes()
        other = self.make_package(self.work / 'other', b'synthetic database')
        (other / 'kb/hello.py').write_bytes(b'print("another runtime")\n')
        run = self.bind('--runtime', other)
        self.assertEqual(run.returncode, 2)
        error = json.loads(run.stderr)['error']
        self.assertIn('existing binding names another runtime', error)
        # The message names both runtimes and the commands of an upgrade.
        self.assertIn(json.loads(before)['runtime_path'], error)
        self.assertEqual(len(set(re.findall(r'\.engineering-skills/runtime/9\.8\.7-[0-9a-f]{12}', error))), 2)
        self.assertIn(f'project_upgrade.py stage --project {self.project.resolve()}', error)
        self.assertIn(f'--runtime {other.resolve()}', error)
        self.assertIn('apply --stage-dir DIR --approval PLAN_ID', error)
        self.assertEqual((self.project / '.engineering-skills/binding.json').read_bytes(), before)
        self.assertEqual(len(list((self.project / '.engineering-skills/runtime').iterdir())), 1)

    def test_the_reply_states_which_knowledge_bases_the_project_can_read(self):
        reply = self.bind('--runtime', self.package)
        result = json.loads(reply.stdout)
        self.assertEqual((result['status'], result['data']['state']), ('BOUND', 'none'))
        self.assertIn('.engineering-skills/data.json is absent. This project cannot read these knowledge bases: '
                      'first, second.', reply.stderr)
        owner = self.project / '.engineering-skills/data.json'
        checkout = self.work / 'checkout'
        (checkout / 'kb').mkdir(parents=True)
        (checkout / 'kb/first.sqlite3').write_bytes(b'SQLite format 3\0fixture')
        for text, reason in (('{"catalog": "mine.json"}', 'has no key data_root'),
                             ('{broken', 'names no usable data checkout'),
                             ('[]', 'it holds no JSON object'),
                             ('{"data_root": 5}', 'data_root is not a path'),
                             (json.dumps(dict(data_root=str(self.work / 'gone'))), 'is absent: ' + str(self.work / 'gone')),
                             (json.dumps(dict(data_root=str(checkout))), 'is no Git checkout')):
            with self.subTest(text=text):
                owner.write_text(text)
                reply = self.bind('--runtime', self.package)
                self.assertEqual(json.loads(reply.stdout)['status'], 'UNCHANGED')
                self.assertEqual(json.loads(reply.stdout)['data']['readable'], [])
                self.assertIn(reason, reply.stderr)
                self.assertIn('first, second', reply.stderr)
                self.assertEqual(owner.read_text(), text)
        (checkout / '.git').mkdir()
        for value in (str(checkout), '../checkout'):
            owner.write_text(json.dumps(dict(data_root=value)))
            reply = self.bind('--runtime', self.package)
            data = json.loads(reply.stdout)['data']
            self.assertEqual((data['state'], data['readable'], data['unreadable']), ('designated', ['first'], ['second']))
            self.assertIn('holds these knowledge bases: first. These files are absent: kb/second.sqlite3 (second).',
                          reply.stderr)
        for content in (b'junk', b''):
            (checkout / 'kb/second.sqlite3').write_bytes(content)
            reply = self.bind('--runtime', self.package)
            data = json.loads(reply.stdout)['data']
            self.assertEqual((data['readable'], data['unreadable']), (['first'], ['second']))
            self.assertIn('first. These files hold no SQLite database that this command can read: '
                          'kb/second.sqlite3 (second).', reply.stderr)
            self.assertNotIn('absent', reply.stderr)

    def test_the_reply_names_the_subset_only_when_the_complete_database_is_absent(self):
        self.bind('--runtime', self.package)
        checkout = self.work / 'checkout'
        (checkout / 'kb').mkdir(parents=True)
        (checkout / '.git').mkdir()
        (self.project / '.engineering-skills/data.json').write_text(json.dumps(dict(data_root=str(checkout))))
        (checkout / 'kb/mini-first.sqlite3').write_bytes(b'SQLite format 3\0fixture')
        reply = self.bind('--runtime', self.package)
        self.assertEqual(json.loads(reply.stdout)['data']['readable'], ['first'])
        self.assertIn('These files are subsets of the complete database: kb/mini-first.sqlite3 (first).', reply.stderr)
        (checkout / 'kb/first.sqlite3').write_bytes(b'junk')
        reply = self.bind('--runtime', self.package)
        self.assertEqual(json.loads(reply.stdout)['data']['readable'], [])
        self.assertNotIn('subset', reply.stderr)

    def test_missing_manifest_file_writes_nothing(self):
        (self.package / 'kb/hello.py').unlink()
        run = self.bind('--runtime', self.package)
        self.assertEqual(run.returncode, 2)
        self.assertIn('manifest file missing', json.loads(run.stderr)['error'])
        self.assertFalse((self.project / '.engineering-skills/binding.json').exists())
        self.assertFalse((self.project / '.engineering-skills/run.py').exists())
        self.assertFalse(list((self.project / '.engineering-skills/runtime').glob('*')))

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
