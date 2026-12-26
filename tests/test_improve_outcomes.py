"""Outcome of each test in kb/improve.py and kb/loop_sandbox.py: the counts of a suite, the close of a test finding and
the trial of a change (kb/IMPROVEMENT-LOOP.md, steps measure and close, section "Changes to code, skills, scripts,
instructions and commands")."""
import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_improve  # noqa: E402  (fixture repository MeasureRepo)

improve = test_improve.improve
FINDING = 'test_demo.A.test_a'
HEAD = 'import unittest\n\n\nclass A(unittest.TestCase):\n'
PASSES = HEAD + '    def test_a(self):\n        pass\n\n    def test_b(self):\n        pass\n'
FAILS = PASSES.replace('test_a(self):\n        pass', 'test_a(self):\n        self.fail()')
SKIPS = FAILS.replace('    def test_a', "    @unittest.skip('later')\n    def test_a")
EXPECTED = FAILS.replace('    def test_a', '    @unittest.expectedFailure\n    def test_a')
UNEXPECTED = PASSES.replace('    def test_a', '    @unittest.expectedFailure\n    def test_a')
ERRORS = PASSES.replace('test_a(self):\n        pass', 'test_a(self):\n        raise OSError')
DELETED = HEAD + '    def test_b(self):\n        pass\n'
NO_IMPORT = 'import module_that_does_not_exist\n' + PASSES
NO_CLASS_SETUP = PASSES.replace(HEAD, HEAD + '    @classmethod\n    def setUpClass(cls):\n        raise OSError\n\n')
SKIPPED_MODULE = "import unittest\nraise unittest.SkipTest('later')\n"
SUBTEST = HEAD + ('    def test_a(self):\n        for number in (0, 1):\n            with self.subTest(number=number):\n'
                  '                self.assertEqual(number, 0)\n')
IMPORT_FINDING = 'unittest.loader._FailedTest.test_demo'


class OutcomeTestCase(test_improve.MeasureRepoTestCase):
    def write_tests(self, text):
        (self.repo.root / 'tests/test_demo.py').write_text(text, encoding='utf-8')

    def suite(self, text):
        self.write_tests(text)
        return improve.test_measures(self.repo.root, self.repo.root / 'tmp/tests.txt', improve.test_command('suite'))


class SuiteOutcomeTest(OutcomeTestCase):
    def test_passing_suite_with_a_skipped_test_reports_the_skip(self):
        value = self.suite(SKIPS)
        self.assertEqual((value['ran'], value['skipped'], value['failures'], value['returncode']), (2, 1, 0, 0))
        self.assertEqual(value['outcomes'], {FINDING: 'skipped', 'test_demo.A.test_b': 'passed'})
        self.assertNotIn('outcomes-', (self.repo.root / 'tmp/tests.txt').read_text(encoding='utf-8'))

    def test_unexpected_success_is_a_named_defect(self):
        value = self.suite(UNEXPECTED)
        self.assertEqual((value['unexpected_successes'], value['failures']), (1, 0))
        self.assertEqual(value['failed'], [['unexpected_success', FINDING]])
        found, _ = improve.collect_defects(None, dict(tests=value))
        self.assertEqual([key[0] for key in found], ['tests.unexpected_success'])
        self.assertRegex('tests.unexpected_success', improve.CHECK_NAME)

    def test_outcome_of_a_failing_subtest_of_a_fixture_and_of_an_import(self):
        value = self.suite(SUBTEST)
        self.assertEqual((value['outcomes'], value['failed']), ({FINDING: 'failure'}, [['failure', FINDING]]))
        value = self.suite(NO_CLASS_SETUP)
        self.assertEqual((value['outcomes'], value['failed']),
                         ({'test_demo.A.setUpClass': 'error'}, [['error', 'test_demo.A.setUpClass']]))
        value = self.suite(NO_IMPORT)
        self.assertEqual((value['outcomes'], value['failed']), ({IMPORT_FINDING: 'error'}, [['error', IMPORT_FINDING]]))

    def test_process_without_the_outcome_line_gives_no_outcomes_and_keeps_the_counts(self):
        command = [sys.executable, '-c', "import sys; sys.stderr.write('Ran 4 tests in 0.1s\\n\\nOK (skipped=3)\\n')"]
        value = improve.test_measures(self.repo.root, self.repo.root / 'tmp/tests.txt', command)
        self.assertEqual((value['ran'], value['skipped'], value['outcomes']), (4, 3, None))

    def test_child_process_of_a_test_takes_no_token(self):
        value = self.suite(HEAD + '    def test_a(self):\n        import os\n        self.assertNotIn('
                           f'{improve.OUTCOME_TOKEN!r}, os.environ)\n')
        self.assertEqual(value['outcomes'], {FINDING: 'passed'})


class CloseOutcomeTest(OutcomeTestCase):
    """Step close with one finding: the test measure comes from a real run of tests/test_demo.py."""

    def close(self, text, item=FINDING, check='tests.failure', change=None):
        root = self.repo.root
        out = root / 'tmp/loop'
        folder = out / 'iteration-1/close'
        folder.mkdir(parents=True, exist_ok=True)
        line = dict(check=check, item=item, kb='kb/demo', cause='builder', affected=1, first_iteration=1,
                    last_iteration=1, status='open', closed_by=None, targets=['t'])
        improve.write_jsonl(out / 'findings.jsonl', [line])
        tests = self.suite(text)
        improve.write_json(folder / 'measures.json', dict(tests=change(tests) if change else tests))
        context = dict(root=root, out=out, folder=folder, iteration=1,
                       entry=dict(kb='kb/demo', db='kb/demo/demo.sqlite3', target=test_improve.FILES_TARGET),
                       outputs={'measure-after': dict(measures=str(folder / 'measures.json'))})
        improve.step_close(context)
        close = improve.read_json(folder / 'close.json', 'close')
        status = {(row['check'], row['item']): row['status'] for row in improve.read_jsonl(out / 'findings.jsonl')}
        return status[(check, item)], [row['outcome'] for row in close['test_not_passed']], close

    def test_finding_stays_open_until_its_test_passes(self):
        for text, outcome in ((DELETED, 'did not run'), (SKIPS, 'skipped'), (EXPECTED, 'expected_failure'),
                              (NO_IMPORT, 'error'), (SKIPPED_MODULE, 'skipped'), (ERRORS, 'error'),
                              (UNEXPECTED, 'unexpected_success')):
            with self.subTest(outcome=outcome):
                self.assertEqual(self.close(text)[:2], ('open', [outcome]))
        self.assertEqual(self.close(PASSES)[:2], ('closed', []))

    def test_report_names_the_open_finding_and_its_outcome(self):
        close = self.close(SKIPS)[2]
        rows = [row for row in improve.failed_checks(None, 'measure-after', close) if row['check'] == 'tests.outcome']
        self.assertEqual([(row['item'], row['outcome']) for row in rows], [(FINDING, 'skipped')])
        self.assertIn('stays not fixed: its test has the outcome skipped', rows[0]['cause'])

    def test_repaired_module_and_class_close_their_finding(self):
        fixture = 'test_demo.A.setUpClass'
        for item, text, expected in (
                (IMPORT_FINDING, PASSES, ('closed', [])), (IMPORT_FINDING, SKIPS.replace('test_b', 'other'),
                                                           ('open', ['skipped'])),
                (IMPORT_FINDING, ERRORS, ('open', ['error'])), (fixture, PASSES, ('closed', [])),
                (fixture, SKIPPED_MODULE, ('open', ['skipped'])),
                (fixture, HEAD.replace('class A', 'class B') + '    def test_a(self):\n        pass\n',
                 ('open', ['did not run']))):
            with self.subTest(item=item, expected=expected):
                self.assertEqual(self.close(text, item, 'tests.error')[:2], expected)

    def test_measure_of_an_earlier_version_closes_no_test_finding(self):
        def earlier(tests):
            return {key: tests[key] for key in ('ran', 'failures', 'errors', 'skipped', 'failed', 'returncode')}
        self.assertEqual(self.close(PASSES, change=earlier)[:2], ('open', ['identifiers not recorded']))


class TrialOutcomeTest(OutcomeTestCase):
    def trial_of(self, text, ids, required=(FINDING,)):
        self.write_tests(text)
        output = self.repo.root / 'tmp/trial.txt'
        output.parent.mkdir(exist_ok=True)
        with improve.child_context(sandbox=False):
            return improve.run_tests(self.repo.root, ids, output, required)

    def test_skip_of_the_test_of_the_finding_does_not_pass(self):
        result = self.trial_of(SKIPS, [FINDING])
        self.assertEqual((result['returncode'], result['passed'], result['passed_count'], result['skipped']),
                         (0, False, 0, 1))
        self.assertIn(f'the test of the finding {FINDING} has the outcome skipped', result['reason'])

    def test_the_trial_runs_the_test_of_the_finding_that_the_change_leaves_out(self):
        result = self.trial_of(FAILS, ['test_demo.A.test_b'])
        self.assertEqual((result['ids'], result['passed']), (['test_demo.A.test_b', FINDING], False))
        self.assertEqual(result['finding_test'], {FINDING: 'failure'})

    def test_skip_of_another_test_passes_and_is_visible(self):
        result = self.trial_of(SKIPS, [FINDING], ['test_demo.A.test_b'])
        self.assertEqual((result['passed'], result['passed_count'], result['skipped']), (True, 1, 1))

    def test_repaired_import_and_class_setup(self):
        result = self.trial_of(PASSES, [], [IMPORT_FINDING])
        self.assertEqual((result['ids'], result['passed']), (['test_demo'], True))
        skipped = PASSES.replace('class A', "@unittest.skip('later')\nclass A")
        result = self.trial_of(skipped, [], ['test_demo.A.setUpClass'])
        self.assertEqual((result['ids'], result['passed']), (['test_demo.A'], False))
        self.assertIn('has the outcome skipped', result['reason'])

    def test_change_without_a_test_finding_needs_one_passed_test(self):
        result = self.trial_of(SKIPS, [FINDING], ())
        self.assertFalse(result['passed'])
        self.assertIn('no test of the change passed', result['reason'])


class ChildProcessTest(OutcomeTestCase):
    """Process record and time limits of run_child (section "Processes" of kb/IMPROVEMENT-LOOP.md)."""

    def test_running_file_names_the_process_during_the_run_only(self):
        folder = self.repo.root / 'tmp'
        code = ("import json; print(json.dumps(json.load(open('tmp/running.json'))))")
        with improve.child_context(folder=folder, step='measure'):
            done = improve.run_child([sys.executable, '-c', 'import time; time.sleep(0.3); ' + code], self.repo.root,
                                     output=folder / 'out.txt')
        record = json.loads(done.stdout)
        self.assertEqual((record['step'], record['command'][1], record['output'], record['limit']),
                         ('measure', '-c', str(folder / 'out.txt'), None))
        self.assertTrue(record['pid'] and record['start'])
        self.assertEqual(sorted(path.name for path in folder.iterdir()), ['out.txt'])

    def test_limit_of_the_suite_gives_an_unavailable_measure_keeps_the_output_and_the_next_step_runs(self):
        config = dict(test_improve.fixture('run-config.json'), time_limits=dict(suite=2))
        self.write_tests("import sys, time\nprint('text before the stop', flush=True)\ntime.sleep(60)\n")
        steps = {step: (lambda context: {}) for step in improve.STEPS}
        steps.update({step: improve.STEP_FUNCTIONS[step] for step in ('start', 'measure')})
        code, _, err = self.repo.run(test_improve.FIXTURE_TARGET, steps=steps, config=config)
        self.assertEqual(code, 0, err)
        measures = self.repo.read('tmp/loop/iteration-1/measure/measures.json')
        self.assertEqual(measures['tests'], 'unavailable')
        self.assertIn('time limit of 2 seconds (key time_limits.suite', measures['errors']['tests'])
        self.assertIn('text before the stop',
                      (self.repo.root / 'tmp/loop/iteration-1/measure/tests.txt').read_text(encoding='utf-8'))
        review = (self.repo.root / 'tmp/loop/iteration-1/to-review.md').read_text(encoding='utf-8')
        self.assertIn('command: ', review)
        self.assertFalse((self.repo.root / 'tmp/loop/running.json').exists())

    def test_time_limits_of_the_run_configuration(self):
        config = test_improve.fixture('run-config.json')
        self.assertEqual(improve.check_run_config(dict(config, time_limits=dict(suite=0.5, build=9000))), [])
        for value, text in (([], 'no JSON object'), (dict(gate=3), 'key gate is no name of'),
                            (dict(suite=0), 'suite is no positive number'), (dict(suite=True), 'no positive number')):
            self.assertIn(text, ' '.join(improve.check_run_config(dict(config, time_limits=value))))

    def test_record_of_an_interrupted_call_is_named_at_the_next_call(self):
        folder = self.repo.root / 'tmp'
        done = subprocess.Popen([sys.executable, '-c', 'pass'])
        done.wait()
        for pid, text, left in ((done.pid, 'stopped before the end of its process', 'running-interrupted.json'),
                                (os.getpid(), 'whose ID still lives', 'running.json')):
            improve.write_json(folder / 'running.json', dict(pid=pid, step='measure', start='t', output='o',
                                                             command=['c']))
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                improve.report_running(folder)
            self.assertIn(text, err.getvalue())
            self.assertIn('step measure', err.getvalue())
            self.assertTrue((folder / left).is_file())


if __name__ == '__main__':
    unittest.main()
