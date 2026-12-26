"""The runner scripts/run_tests.py: each failure, each skip and each stopped module appears in the report."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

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

    def test_an_absent_cache_folder_runs_the_module(self):
        self.module('cache', "    def test_a(self): self.assertTrue(Path(os.environ['XDG_CACHE_HOME']).is_dir())\n")
        self.run_suite(code=0, XDG_CACHE_HOME=str(self.folder / 'gone'))


if __name__ == '__main__':
    unittest.main()
