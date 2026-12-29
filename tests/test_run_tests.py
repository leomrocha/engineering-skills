"""The runner scripts/run_tests.py: each failure, each skip and each stopped module appears in the report."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / 'scripts/run_tests.py'
HEAD = 'import os, sys, time, unittest\nfrom pathlib import Path\nclass Case(unittest.TestCase):\n'


class RunnerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve() / 'suite'
        self.folder.mkdir()

    def module(self, name, body):
        path = self.folder / f'test_{name}.py'
        path.write_text(HEAD + body)
        return path

    def run_suite(self, *args, code, paths=None, **environment):
        env = {k: v for k, v in os.environ.items() if k != 'KB_TEST_DB'} | {'KB_TEST_DB': ''} | environment
        done = subprocess.run([sys.executable, '-B', str(RUNNER), *map(str, args), *map(str, paths or [self.folder])],
                              capture_output=True, text=True, env=env)
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return done.stdout + done.stderr

    def test_report_names_each_failure_and_each_skip(self):
        self.module('pass', '    def test_a(self): pass\n')
        self.module('fail', '    def test_b(self): self.assertEqual(1, 2)\n')
        self.module('error', '    def test_c(self): raise KeyError("lost")\n')
        self.module('skip', '    def test_d(self): self.skipTest("tool xyz is absent")\n')
        report = self.run_suite(code=1)
        for text in ('FAIL: test_b', '1 != 2', 'ERROR: test_c', "KeyError: 'lost'", 'SKIPPED: test_d',
                     'tool xyz is absent', '4 modules, 4 tests, 2 problems, 1 skips',
                     'No database for the engineering knowledge tests'):
            self.assertIn(text, report)
        self.assertEqual([line for line in report.splitlines() if line.startswith('NOT PASSED: ')],
                         [f'NOT PASSED: {self.folder}/test_{name}.py' for name in ('error', 'fail', 'skip')])

    def test_a_platform_skip_passes_and_another_skip_does_not(self):
        path = self.module('platform', '    def test_a(self): self.skipTest("the macOS sandbox runs on macOS only")\n'
                                       '    def test_b(self): pass\n')
        report = self.run_suite(code=0)
        self.assertIn('SKIPPED (platform): test_a', report)
        self.assertNotIn('NOT PASSED', report)
        self.assertIn('1 skipped tests are checks that did not run', self.run_suite('--fail-on-skip', code=1))
        path.write_text(path.read_text().replace('the macOS sandbox runs on macOS only', 'KB_TEST_DB is unset'))
        self.assertIn('KB_TEST_DB is unset', self.run_suite(code=1))

    def test_the_server_command_selects_the_server_tests_and_counts_each_skip(self):
        self.module('other', '    def test_a(self): self.fail("server_reason in a text selects no module")\n')
        first = self.module('first', '    def test_a(self): self.skipTest(server_reason())\n    def test_b(self): pass\n'
                                     'def server_reason(): return "the macOS sandbox runs on macOS only"\n')
        second = self.folder / 'test_second.py'
        second.write_text('from test_first import Case\n')
        third = self.folder / 'test_third.py'
        third.write_text('import test_second\n' + HEAD + """    def test_parts(self):
        for part in range(3):
            with self.subTest(part=part):
                self.assertEqual(part, 5)
    @unittest.expectedFailure
    def test_expected(self): self.fail()
    @unittest.expectedFailure
    def test_unexpected(self): pass
    def test_part_skipped(self):
        with self.subTest(part=1):
            self.skipTest('one part')
    def test_good(self): pass
""")
        self.assertEqual(self.run_suite('--server', '--list', code=0).splitlines(), [str(first), str(second), str(third)])
        helper, fourth = self.folder / 'help_first.py', self.folder / 'test_fourth.py'
        helper.write_text('from test_first import server_reason\nREASON = server_reason()\n')
        fourth.write_text('from help_first import REASON\n')
        self.assertEqual(self.run_suite('--server', '--list', code=0).splitlines(), [str(path) for path in (first, fourth, second, third)])
        helper.unlink()
        fourth.unlink()
        report = self.run_suite('--server', code=1)
        lines = report.splitlines()
        place = next(n for n, line in enumerate(lines) if line.startswith('3 modules, 9 tests, '))
        # Two of the passed tests, and two of the skipped ones, are the class of test_first in two modules.
        self.assertEqual(lines[place + 1], 'server modules: 3 modules, 6 ran, 4 passed, 2 failed, 3 skipped')
        self.assertEqual([line for line in lines if line.startswith('NOT PASSED: ')], [f'NOT PASSED: {path}' for path in (first, second, third)])
        self.assertIn('0 problems, 1 skips', self.run_suite(code=0, paths=[first]))
        self.assertNotIn('server modules', self.run_suite(code=0, paths=[first]))
        self.assertIn('1 ran, 1 passed, 0 failed, 1 skipped', self.run_suite('--server', code=1, paths=[first]))

    def test_the_server_command_counts_a_broken_module_and_a_failed_class_as_failed(self):
        self.module('broken', '    def test_a(self) server_reason\n')
        self.module('exit', '    def test_a(self): server_reason; os._exit(0)\nserver_reason = None\n')
        self.module('class', '    @classmethod\n    def setUpClass(cls): server_reason()\n    def test_a(self): pass\n')
        self.assertIn('server modules: 3 modules, 3 ran, 0 passed, 3 failed, 0 skipped', self.run_suite('--server', code=1))

    def test_a_wrong_use_of_the_server_command_gives_exit_code_2(self):
        path = self.module('other', '    def test_a(self): pass\n')
        self.assertIn('--list needs --server', self.run_suite('--list', code=2))
        self.assertIn('no module with a server test', self.run_suite('--server', code=2))
        self.assertIn('no test file or folder', self.run_suite('--server', code=2, paths=[self.folder / 'gone.py']))
        self.assertIn('1 modules, 1 ran, 1 passed, 0 failed, 0 skipped', self.run_suite('--server', code=0, paths=[path]))

    def test_a_module_without_a_report_is_a_problem(self):
        self.module('exit', '    def test_a(self): print("last words", flush=True); os._exit(0)\n')
        self.module('broken', '    def test_a(self) pass\n')
        self.module('pass', '    def test_a(self): pass\n')
        report = self.run_suite(code=1)
        self.assertIn('ended with code 0 before its report', report)
        self.assertIn('last words', report)
        self.assertIn('SyntaxError', report)
        self.assertIn('1 modules without a count of tests', report)

    def test_a_module_of_a_package_imports_its_neighbour(self):
        for name in ('package', 'with-hyphen'):
            folder = self.folder / name
            folder.mkdir()
            (folder / '__init__.py').write_text('')
            (folder / 'neighbour.py').write_text('VALUE = 1\n')
        (self.folder / 'package/test_near.py').write_text(HEAD + '    def test_a(self):\n'
                                                          '        from .neighbour import VALUE\n'
                                                          '        self.assertEqual(VALUE, 1)\n')
        (self.folder / 'with-hyphen/test_same.py').write_text(HEAD + '    def test_a(self):\n'
                                                              '        from neighbour import VALUE\n'
                                                              '        self.assertEqual(VALUE, 1)\n')
        self.assertIn('2 modules, 2 tests, 0 problems', self.run_suite(code=0))

    def test_a_module_imports_from_the_repository_root(self):
        self.module('root', '    def test_a(self):\n        import scripts.package, harness.policy\n'
                            '        self.assertNotIn(str(Path(scripts.package.__file__).parent), sys.path)\n')
        self.run_suite(code=0)

    def test_a_module_imports_the_module_of_the_same_name_in_tests(self):
        path = self.module('run_tests', '    def test_a(self): self.assertEqual(RUNNER.name, "run_tests.py")\n')
        path.write_text(f'import sys\nsys.path.insert(0, {str(ROOT / "tests")!r})\nfrom test_run_tests import RUNNER\n'
                        + path.read_text())
        self.assertIn('1 modules, 1 tests, 0 problems', self.run_suite(code=0))

    def test_no_test_and_an_absent_path_are_no_success(self):
        self.assertIn('No test ran', self.run_suite(code=1))
        self.assertIn('no test file or folder', self.run_suite(code=2, paths=[self.folder / 'gone']))
        self.module('pass', '    def test_a(self): pass\n')
        self.assertIn('KB_TEST_DB names no file', self.run_suite(code=2, KB_TEST_DB=str(self.folder / 'gone.sqlite3')))

    def test_a_time_limit_names_the_stopped_module_and_keeps_the_others(self):
        self.module('long', '    def test_a(self): time.sleep(60)\n')
        self.module('short', '    def test_a(self): pass\n')
        report = self.run_suite('--timeout', '5', '--jobs', '2', code=1)
        self.assertIn('STOPPED: ', report)
        self.assertIn('test_long.py', report)
        self.assertIn('test_short.py: 1 tests, 0 problems', report)

    def test_each_module_gets_its_own_state_outside_a_bound_project(self):
        self.module('state', '''    def test_a(self):
        folders = [Path(os.environ[name]) for name in ('TMPDIR', 'XDG_STATE_HOME', 'XDG_CONFIG_HOME', 'XDG_DATA_HOME')]
        for folder in folders:
            self.assertEqual(list(folder.iterdir()), [])
            self.assertFalse(any((up / '.engineering-skills/binding.json').exists() for up in folder.parents), folder)
        self.assertNotIn('ENGINEERING_SKILLS_BINDING', os.environ)
        cache = Path(os.environ['XDG_CACHE_HOME'])
        self.assertEqual((cache / 'engineering-skills/models/one').read_text(), 'model')
        self.assertEqual((cache / 'other/file').read_text(), 'other')
        self.assertFalse((cache / 'engineering-skills/worker').exists())
        (cache / 'engineering-skills/worker').mkdir()
''')
        cache = self.folder.parent / 'cache'
        for name, text in (('engineering-skills/models/one', 'model'), ('other/file', 'other'),
                           ('engineering-skills/worker/vectors.sock', 'live')):
            (cache / name).parent.mkdir(parents=True, exist_ok=True)
            (cache / name).write_text(text)
        bound = self.folder.parent / 'bound'
        (bound / '.engineering-skills').mkdir(parents=True)
        (bound / '.engineering-skills/binding.json').write_text('{}')
        (bound / 'tmp').mkdir()
        self.run_suite(code=0, TMPDIR=str(bound / 'tmp'), ENGINEERING_SKILLS_BINDING=str(bound),
                       XDG_CACHE_HOME=str(cache))
        # The files of the user stay after the tests, and the shared process keeps its folder.
        self.assertEqual({path.relative_to(cache).as_posix() for path in cache.rglob('*') if path.is_file()},
                         {'engineering-skills/models/one', 'other/file', 'engineering-skills/worker/vectors.sock'})

    def test_the_run_ends_its_own_model_processes_only(self):
        # Without ENGINEERING_SKILLS_WORKER_IDLE, a model process waits 8 hours for a request.
        start = ('subprocess.Popen([sys.executable, "-B", {worker!r}, {socket!r}, "0"], cwd="/", start_new_session=True, '
                 'stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)')
        # A Unix socket path has at most 103 bytes on macOS.
        sockets = Path(tempfile.mkdtemp(dir='/tmp'))
        self.addCleanup(shutil.rmtree, sockets, ignore_errors=True)
        command = [sys.executable, '-B', str(ROOT / 'kb/model_worker.py')]
        env = {name: value for name, value in os.environ.items() if name != 'ENGINEERING_SKILLS_WORKER_IDLE'}
        other = subprocess.Popen([*command, str(sockets / 'other.sock'), '0'], cwd='/', stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        self.module('model', '    def test_a(self):\n        import subprocess\n'
                             '        self.assertEqual(os.environ["ENGINEERING_SKILLS_WORKER_IDLE"], "60")\n'
                             '        env = {k: v for k, v in os.environ.items() if k != "ENGINEERING_SKILLS_WORKER_IDLE"}\n'
                             # This cache folder stays, so the model process finds no reason to end.
                             f'        env["XDG_CACHE_HOME"] = {str(sockets)!r}\n'
                             f'        process = {start.format(worker=command[2], socket=str(sockets / "own.sock"))}\n'
                             f'        while not Path({str(sockets / "own.sock")!r}).exists():\n'
                             '            self.assertIsNone(process.poll())\n            time.sleep(0.05)\n'
                             f'        Path({str(sockets / "pid")!r}).write_text(str(process.pid))\n')
        with unittest.mock.patch.dict(os.environ):
            os.environ.pop('ENGINEERING_SKILLS_WORKER_IDLE', None)
            self.run_suite(code=0)
        own, end = int((sockets / 'pid').read_text()), time.monotonic() + 30
        with self.assertRaises(ProcessLookupError, msg='the model process of the run still works after 30 s'):
            while time.monotonic() < end:
                os.kill(own, 0)
                time.sleep(0.1)
        self.assertIsNone(other.poll())

    def test_a_passed_module_runs_again_only_after_a_change(self):
        project = self.folder.parent / 'project'
        for folder in ('scripts', 'kb', 'harness'):
            (project / folder).mkdir(parents=True)
            for source in (ROOT / folder).glob('*.py'):
                shutil.copy(source, project / folder)
        (project / '.gitignore').write_text('/tmp/\n')
        starts = self.folder.parent / 'starts'
        (project / 'tests').mkdir()
        count = f'    def test_a(self):\n        with open({str(starts)!r}, "a") as out: out.write(Path(__file__).stem + "\\n")\n'
        for name, end in (('good', ''), ('bad', '        self.fail("wrong")\n'), ('skip', '        self.skipTest("no tool")\n')):
            (project / f'tests/test_{name}.py').write_text(HEAD + count + end)
        for command in (['init', '-q'], ['add', '.'], ['-c', 'user.name=t', '-c', 'user.email=', 'commit', '-qm', 'Tests']):
            subprocess.run(['git', '-c', 'maintenance.auto=false', '-C', str(project), *command], check=True, capture_output=True)

        def run(name, *args, root=project, **environment):
            starts.write_text('')
            done = subprocess.run([sys.executable, '-B', str(root / 'scripts/run_tests.py'), *args,
                                   str(root / f'tests/test_{name}.py')], capture_output=True, text=True,
                                  env=os.environ | {'KB_TEST_DB': ''} | environment)
            self.assertEqual(done.returncode, int(name != 'good'), done.stdout + done.stderr)
            self.assertIn('1 modules, 1 tests', done.stdout)
            self.assertEqual('\nreused ' in done.stdout, not starts.read_text(), done.stdout)
            return len(starts.read_text().splitlines())

        self.assertEqual([run('good'), run('good')], [1, 0])
        self.assertEqual([run('good', '--again'), run('good', UI_DEFAULT_PORT='1'), run('good')], [1, 1, 0])
        (project / 'scripts/other.py').write_text('VALUE = 1\n')
        self.assertEqual([run('good'), run('good')], [1, 0])
        (project / 'kb/data.sqlite3').write_bytes(b'other rows')
        self.assertEqual([run('good'), run('good')], [1, 0])
        self.assertEqual([run('bad'), run('bad'), run('skip'), run('skip')], [1, 1, 1, 1])
        copy = project / 'tmp/copy'  # Git ignores this copy, so no fingerprint shows a change in it.
        for folder in ('scripts', 'kb', 'harness', 'tests'):
            shutil.copytree(project / folder, copy / folder)
        self.assertEqual([run('good', root=copy), run('good', root=copy)], [1, 1])

    def test_an_absent_cache_folder_runs_the_module(self):
        self.module('cache', "    def test_a(self): self.assertTrue(Path(os.environ['XDG_CACHE_HOME']).is_dir())\n")
        self.run_suite(code=0, XDG_CACHE_HOME=str(self.folder / 'gone'))


if __name__ == '__main__':
    unittest.main()
