"""Reuse of measures of kb/improve.py: content fingerprint, stored results of the tests and of the gate, key
iteration_tests of the run configuration, seconds, and the full test suite 1 time per round (section "Reuse of
measures" of kb/IMPROVEMENT-LOOP.md)."""
import contextlib
import io
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_improve  # noqa: E402  (fixture classes: MeasureRepo, Repo, call, fixture)
import test_improve_rounds  # noqa: E402  (fixture class: RoundRepoTestCase)

improve = test_improve.improve
TARGET = test_improve.FIXTURE_TARGET
OTHER_TARGET = [{'kind': 'domain', 'domain_id': 'demo'}, {'kind': 'checks', 'names': ['source.structure']}]
KB_TEST = """import unittest


class KbTest(unittest.TestCase):
    def test_passes(self):
        self.assertTrue(True)
"""


def git(root, *args):
    return subprocess.run(['git', '-C', str(root), '-c', 'user.name=test', '-c', 'user.email=test@example.org',
                           *args], check=True, capture_output=True, text=True)


def write_map_index(repo):
    """An empty map index in the build folder of the fixture repository MeasureRepo: the gate checks
    source.quote_check and source.support then get no status ERROR, and the gate result gets a stored file."""
    folder = repo.root / '_local' / 'build' / 'spans' / 'maps'
    folder.mkdir(parents=True, exist_ok=True)
    (folder / '_index.json').write_text('{}', encoding='utf-8')


def measure_steps(between=None):
    """Step functions: start, measure and measure-after of improve.STEP_FUNCTIONS; a step function without output for
    each other step. The step builder-change calls between(context) when between is given."""
    steps = {step: (lambda context: {}) for step in improve.STEPS}
    for step in ('start', 'measure', 'measure-after'):
        steps[step] = improve.STEP_FUNCTIONS[step]
    if between is not None:
        def change(context):
            between(context)
            return {}
        steps['builder-change'] = change
    return steps


class MeasureCacheTest(test_improve.MeasureRepoTestCase):
    def setUp(self):
        super().setUp()
        write_map_index(self.repo)
        # The suite of the fixture repository fails. A failing result gives no reuse, so these tests take one that passes.
        self.test_file = self.repo.root / 'tests' / 'test_demo.py'
        self.failing_tests = self.test_file.read_text(encoding='utf-8')
        self.test_file.write_text(KB_TEST, encoding='utf-8')
        git(self.repo.root, 'commit', '-q', '-m', 'tests that pass', '--', 'tests/test_demo.py')
        self.real_gate = improve.run_gate
        self.gate = mock.patch.object(improve, 'run_gate', wraps=improve.run_gate)
        self.tests = mock.patch.object(improve, 'test_measures', wraps=improve.test_measures)
        self.gate_runs = self.gate.start()
        self.test_runs = self.tests.start()
        self.addCleanup(self.gate.stop)
        self.addCleanup(self.tests.stop)

    def run_iteration(self, target=TARGET, between=None, config=None):
        code, _, err = self.repo.run(target, steps=measure_steps(between), config=config)
        self.assertEqual(code, 0, err)
        return err

    def measures(self, iteration, step):
        return self.repo.read(f'tmp/loop/iteration-{iteration}/{step}/measures.json')

    def counts(self):
        return self.gate_runs.call_count, self.test_runs.call_count

    def test_measure_after_without_change_runs_no_gate_and_no_test(self):
        self.run_iteration()
        self.assertEqual(self.counts(), (1, 1))
        before, after = self.measures(1, 'measure'), self.measures(1, 'measure-after')
        self.assertEqual(before['reused'], dict(tests=None, gate=None))
        store = self.repo.root / 'tmp/loop/measure-cache'
        self.assertEqual(sorted(path.name.split('-')[0] for path in store.iterdir()), ['gate', 'tests'])
        self.assertEqual(Path(after['reused']['tests']).parent, store)
        self.assertTrue(Path(after['reused']['tests']).name.startswith('tests-'))
        self.assertTrue(Path(after['reused']['gate']).name.startswith('gate-'))
        self.assertTrue(Path(after['reused']['gate']).is_file())
        self.assertEqual(after['tests']['reused_from'], after['reused']['tests'])
        self.assertEqual(after['tests']['scope'], 'suite')
        self.assertEqual(after['gate']['file'], str(self.repo.root / 'tmp/loop/iteration-1/measure/gate.json'))
        self.assertEqual(after['competency_queries'], before['competency_queries'])
        for measures in (before, after):
            self.assertEqual(sorted(measures['seconds']), ['gate', 'held_out', 'tests'])
            self.assertIsNone(measures['seconds']['held_out'])
        self.assertEqual(improve.collect_defects(None, after), improve.collect_defects(None, before))
        outputs = {record['step']: record['outputs'] for record in self.repo.read('tmp/loop/state.json')['finished']}
        self.assertEqual(outputs['measure-after']['reused'], after['reused'])
        self.assertEqual(outputs['measure-after']['seconds'], after['seconds'])

    def test_change_of_a_tracked_file_runs_both_again(self):
        def change(context):
            with (self.repo.root / 'tests' / 'test_demo.py').open('a', encoding='utf-8') as handle:
                handle.write('# changed\n')
        self.run_iteration(between=change)
        self.assertEqual(self.counts(), (2, 2))
        self.assertEqual(self.measures(1, 'measure-after')['reused'], dict(tests=None, gate=None))

    def change_database(self, context=None):
        with contextlib.closing(sqlite3.connect(self.repo.db)) as con:
            con.execute("INSERT INTO kb_domain(domain_id, label) VALUES ('added', 'Added domain')")
            con.commit()

    def test_change_of_the_database_runs_the_gate_again_and_reuses_the_tests(self):
        self.run_iteration(between=self.change_database)
        self.assertEqual(self.counts(), (2, 1))
        self.assertIsNotNone(self.measures(1, 'measure-after')['reused']['tests'])
        self.assertIsNone(self.measures(1, 'measure-after')['reused']['gate'])

    def test_commit_of_the_changed_database_gives_a_reuse_in_the_next_iteration(self):
        self.run_iteration(between=self.change_database)
        self.assertEqual(self.counts(), (2, 1))
        git(self.repo.root, 'commit', '-q', '-m', 'database', '--', 'kb/demo/demo.sqlite3')
        self.run_iteration(target=OTHER_TARGET)
        self.assertEqual(self.counts(), (2, 1))
        before = self.measures(2, 'measure')
        self.assertIsNotNone(before['reused']['tests'])
        self.assertIsNotNone(before['reused']['gate'])
        self.assertEqual(before['gate']['file'],
                         str(self.repo.root / 'tmp/loop/iteration-1/measure-after/gate.json'))

    def test_tests_of_the_loop_leave_out_the_database_test_files(self):
        with tempfile.TemporaryDirectory() as folder:
            tests = Path(folder) / 'tests' / 'demo-kb'
            tests.mkdir(parents=True)
            (tests / '__init__.py').write_text('', encoding='utf-8')
            body = 'import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertTrue(True)\n'
            (tests / 'test_code.py').write_text(body, encoding='utf-8')
            for name in improve.DATABASE_TESTS:
                (tests / name).write_text(body.replace('True)', 'False)'), encoding='utf-8')
            for command in (improve.test_command('suite'), improve.test_command('kb', 'demo-kb')):
                result = subprocess.run(command, cwd=folder, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('Ran 1 test', result.stderr)

    def test_failing_suite_runs_again_and_an_absent_cause_gives_a_passing_result(self):
        flag = self.repo.root / '_local' / 'full-disk'
        flag.write_text('', encoding='utf-8')
        self.test_file.write_text('import os\n' + KB_TEST.replace(
            'self.assertTrue(True)', "self.assertFalse(os.path.exists('_local/full-disk'))"), encoding='utf-8')
        self.run_iteration(between=lambda context: flag.unlink())
        self.assertEqual(self.counts(), (1, 2))
        self.assertEqual([self.measures(1, step)['tests']['failures'] for step in ('measure', 'measure-after')], [1, 0])
        self.run_iteration(target=OTHER_TARGET)
        self.assertEqual(self.counts()[1], 2)

    def test_measure_after_runs_the_code_on_disk(self):
        code = self.repo.root / 'kb' / 'ontology.py'
        real = Path(improve.ontology.__file__).resolve()
        body = ('import importlib.util, json, sys\n'
                f'sys.path.insert(1, {str(real.parent)!r})\n'
                f"spec = importlib.util.spec_from_file_location('real_ontology', {str(real)!r})\n"
                'real = importlib.util.module_from_spec(spec)\nspec.loader.exec_module(real)\n'
                'gate = real.gate\n')
        code.write_text(body, encoding='utf-8')

        def change(context):
            code.write_text(body + "\n\ndef gate(db, folder, inputs=None):\n"
                            '    real.gate(db, folder, inputs)\n'
                            "    path = folder / 'gate.json'\n"
                            '    result = json.loads(path.read_text())\n'
                            "    result['source']['cq'] = dict(status='ERROR', error='the changed code ran')\n"
                            '    path.write_text(json.dumps(result))\n', encoding='utf-8')
        self.run_iteration(between=change)
        self.assertEqual(self.counts()[0], 2)
        before, after = (self.measures(1, step)['gate']['checks']['source.cq'] for step in ('measure', 'measure-after'))
        self.assertNotEqual(before['status'], 'ERROR')
        self.assertEqual((after['status'], after['error']), ('ERROR', 'the changed code ran'))

    def test_error_of_the_child_process_names_the_type_and_the_text(self):
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(improve.CodeError) as caught:
            self.real_gate(self.repo.root, Path(folder) / 'absent.sqlite3', folder, Path(folder) / 'absent.json',
                           Path(folder) / 'absent-kb.json', {})
        self.assertRegex(str(caught.exception), r'^\w+(Error|Exit)?: .*absent')

    def test_held_out_blocks_come_from_the_child_process_with_identifiers_and_statuses_only(self):
        folder = self.repo.root / 'tmp' / 'held'
        folder.mkdir(parents=True)
        value = improve.held_out_measures(self.repo.root, self.repo.db, self.repo.kb / 'held-out.sql', '2026-12-01',
                                          folder)
        self.assertEqual(value['blocks'], sum(value['by_status'].values()))
        self.assertEqual(sorted(path.name for path in folder.iterdir()), ['held-out.json', 'held-out.txt'])
        self.assertEqual((folder / 'held-out.txt').read_text(encoding='utf-8'), '')

    def test_change_of_the_tree_during_a_measure_stores_nothing_and_the_report_names_it(self):
        def changing(*args):
            result = self.real_gate(*args)
            (self.repo.root / 'other.txt').write_text(str(self.gate_runs.call_count), encoding='utf-8')
            return result
        self.gate_runs.side_effect = changing
        self.run_iteration()
        measures = self.measures(1, 'measure')
        self.assertEqual(list(measures['not_stored']), ['gate'])
        self.assertEqual(self.counts()[0], 2)
        review = (self.repo.root / 'tmp/loop/iteration-1/to-review.md').read_text(encoding='utf-8')
        self.assertIn('measure gate not stored', review)
        self.assertIn('changed while the measure ran', review)
        summary = improve.measure_summary(dict(measures=str(self.repo.root /
                                                            'tmp/loop/iteration-1/measure/measures.json')))
        self.assertEqual(list(summary['not_stored']), ['gate'])

    def test_moved_first_folder_runs_the_gate_again(self):
        self.run_iteration(between=self.change_database)
        git(self.repo.root, 'commit', '-q', '-m', 'database', '--', 'kb/demo/demo.sqlite3')
        folder = self.repo.root / 'tmp/loop/iteration-1/measure-after'
        folder.rename(folder.with_name('measure-after-moved'))
        self.run_iteration(target=OTHER_TARGET)
        self.assertEqual(self.counts(), (3, 1))

    def test_gate_result_with_a_check_of_the_status_error_gets_no_stored_file(self):
        def failing(*args):
            result = self.real_gate(*args)
            result['source']['structure'] = dict(status='ERROR', error='database locked')
            return result
        self.gate_runs.side_effect = failing
        self.run_iteration()
        self.assertEqual(self.counts(), (2, 1))
        after = self.measures(1, 'measure-after')
        self.assertIsNone(after['reused']['gate'])
        self.assertEqual(after['gate']['checks']['source.structure']['status'], 'ERROR')
        store = self.repo.root / 'tmp/loop/measure-cache'
        self.assertEqual(sorted(path.name.split('-')[0] for path in store.iterdir()), ['tests'])

    def test_iteration_tests_kb_runs_the_tests_of_the_knowledge_base(self):
        folder = self.repo.root / 'tests' / 'demo'
        folder.mkdir()
        (folder / '__init__.py').write_text('', encoding='utf-8')
        (folder / 'test_kb.py').write_text(KB_TEST, encoding='utf-8')
        config = dict(test_improve.fixture('run-config.json'), iteration_tests='kb')
        self.run_iteration(config=config)
        command = self.test_runs.call_args_list[0].args[2]
        self.assertEqual(command[-3:], ['tests/demo', 'tests', ','.join(improve.DATABASE_TESTS)])
        tests = self.measures(1, 'measure')['tests']
        self.assertEqual((tests['scope'], tests['ran'], tests['failures']), ('kb', 1, 0))
        self.assertEqual(self.counts(), (1, 1))

    def test_iteration_tests_kb_without_the_folder_gives_ran_0(self):
        config = dict(test_improve.fixture('run-config.json'), iteration_tests='kb')
        self.run_iteration(config=config)
        tests = self.measures(1, 'measure')['tests']
        self.assertEqual((tests['scope'], tests['ran']), ('kb', 0))
        self.assertIn('no folder tests/demo', tests['note'])
        self.assertEqual(self.test_runs.call_count, 0)

    def test_iteration_tests_other_value_refused(self):
        config = dict(test_improve.fixture('run-config.json'), iteration_tests='all')
        self.assertEqual(improve.check_run_config(config),
                         ['run configuration: iteration_tests is no value of suite, kb'])
        self.assertEqual(improve.check_run_config(dict(config, iteration_tests='suite')), [])
        code, _, err = self.repo.run(TARGET, steps=measure_steps(), config=config)
        self.assertEqual(code, 2)
        self.assertIn('iteration_tests is no value of suite, kb', err)


class TreeFingerprintTest(unittest.TestCase):
    def setUp(self):
        self.repo = test_improve.MeasureRepo()
        self.addCleanup(self.repo.close)
        self.root = self.repo.root

    def test_ignored_file_keeps_and_new_file_changes_the_fingerprint(self):
        first = improve.tree_fingerprint(self.root)
        self.assertRegex(first, r'^[0-9a-f]{64}$')
        (self.root / '_local' / 'build' / 'other.txt').write_text('ignored\n', encoding='utf-8')
        (self.repo.kb / 'held-out.sql').write_text('-- changed\n', encoding='utf-8')
        self.assertEqual(improve.tree_fingerprint(self.root), first)
        (self.root / 'notes.txt').write_text('new\n', encoding='utf-8')
        self.assertNotEqual(improve.tree_fingerprint(self.root), first)

    def test_executable_bit_changes_the_value_and_a_commit_keeps_it(self):
        path = self.root / 'tests' / 'test_demo.py'
        first = improve.tree_fingerprint(self.root)
        path.chmod(0o755)
        changed = improve.tree_fingerprint(self.root)
        self.assertNotEqual(changed, first)
        git(self.root, 'commit', '-q', '-a', '-m', 'mode')
        self.assertEqual(improve.tree_fingerprint(self.root), changed)

    def test_commit_of_an_unchanged_content_keeps_the_value(self):
        (self.root / 'tests' / 'test_demo.py').write_text('# changed\n', encoding='utf-8')
        changed = improve.tree_fingerprint(self.root)
        git(self.root, 'commit', '-q', '-a', '-m', 'change')
        self.assertEqual(improve.tree_fingerprint(self.root), changed)
        (self.root / 'tests' / 'test_demo.py').unlink()
        removed = improve.tree_fingerprint(self.root)
        self.assertNotEqual(removed, changed)
        git(self.root, 'commit', '-q', '-a', '-m', 'removal')
        self.assertEqual(improve.tree_fingerprint(self.root), removed)

    def test_skip_suffixes_and_no_git(self):
        first, without = improve.tree_fingerprint(self.root), improve.tree_fingerprint(self.root, ('.sqlite3',))
        with contextlib.closing(sqlite3.connect(self.repo.db)) as con:
            con.execute("INSERT INTO kb_domain(domain_id, label) VALUES ('added', 'Added domain')")
            con.commit()
        self.assertNotEqual(improve.tree_fingerprint(self.root), first)
        self.assertEqual(improve.tree_fingerprint(self.root, ('.sqlite3',)), without)
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(improve.tree_fingerprint(folder))


class RoundStartTestsTest(test_improve_rounds.RoundRepoTestCase):
    def test_round_writes_fingerprint_and_runs_the_suite_one_time_for_two_calls(self):
        folder = self.repo.root / 'tests'
        folder.mkdir()
        (folder / 'test_kb.py').write_text(KB_TEST, encoding='utf-8')
        with mock.patch.object(improve, 'test_measures', wraps=improve.test_measures) as runs:
            for _ in range(2):
                code, _, err, line = self.round()
                self.assertEqual((code, line['next']), (0, 'iteration'), err)
        self.assertEqual(runs.call_count, 1)
        record = self.record()
        self.assertEqual(record['fingerprint'], improve.tests_fingerprint(self.repo.root))
        stored = Path(record['start_tests'])
        self.assertEqual(stored, self.rdir / 'round-1' / 'start-tests.json')
        self.assertTrue((self.rdir / 'measure-cache' /
                         f'tests-{improve.tests_key(record["fingerprint"], "suite")}.json').is_file())
        value = json.loads(stored.read_text(encoding='utf-8'))['tests']
        self.assertEqual((value['ran'], value['scope'], value['output']),
                         (1, 'suite', str(self.rdir / 'round-1' / 'start-tests.txt')))
        self.assertTrue((self.rdir / 'round-1' / 'start-tests.txt').is_file())

    def test_new_round_with_an_equal_fingerprint_takes_the_stored_suite(self):
        folder = self.repo.root / 'tests'
        folder.mkdir()
        (folder / 'test_kb.py').write_text(KB_TEST, encoding='utf-8')
        self.repo.write('two.json', dict(test_improve_rounds.ROUND_FILE, rounds=2,
                                         targets=test_improve_rounds.TARGETS[:1]))
        with mock.patch.object(improve, 'test_measures', wraps=improve.test_measures) as runs:
            for extra in ((), ('--skip', 'fixture'), ('--close', 'fixture')):
                code, _, err, _ = self.round(*extra, round_file='two.json')
                self.assertEqual(code, 0, err)
        self.assertEqual(runs.call_count, 1)
        self.assertIsNotNone(self.record(1)['check'])
        self.assertEqual(self.record(2)['fingerprint'], self.record(1)['fingerprint'])
        self.assertEqual([Path(self.record(number)['start_tests']).read_text(encoding='utf-8') for number in (1, 2)],
                         [(self.rdir / 'round-1' / 'start-tests.json').read_text(encoding='utf-8')] * 2)
        self.assertFalse((self.rdir / 'round-2' / 'start-tests.txt').exists())


class RoundMeasureStoreTest(test_improve.MeasureRepoTestCase):
    """The store RDIR/measure-cache/ of an iteration of a round with the fixture repository MeasureRepo."""

    def call(self, argv, steps=None):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = improve.main(argv, root=self.repo.root, steps=steps, env={})
        return code, stdout.getvalue(), stderr.getvalue()

    def test_first_iteration_of_a_round_takes_the_start_tests_and_stores_in_rdir(self):
        write_map_index(self.repo)
        root, name = self.repo.root, 'demo-target'
        (root / 'tests' / 'test_demo.py').write_text(KB_TEST, encoding='utf-8')
        tmp = root / 'tmp'
        tmp.mkdir()
        rdir, out = tmp / 'rounds', tmp / 'loop'
        (tmp / 'round.json').write_text(json.dumps(dict(seed=11, launch=1, rounds=1, targets=[name])),
                                        encoding='utf-8')
        (tmp / 'run-config.json').write_text(json.dumps(test_improve.fixture('run-config.json')), encoding='utf-8')
        with mock.patch.object(improve, 'test_measures', wraps=improve.test_measures) as runs, \
                mock.patch.object(improve, 'run_gate', wraps=improve.run_gate) as gates:
            code, _, err = self.call(['round', '--round-file', str(tmp / 'round.json'), '--run-config',
                                      str(tmp / 'run-config.json'), '--out', str(rdir)])
            self.assertEqual(code, 0, err)
            record = json.loads((rdir / 'round-1' / 'round.json').read_text(encoding='utf-8'))
            self.assertIsNotNone(record['start_tests'])
            entry = dict(kb='kb/demo', db='kb/demo/demo.sqlite3', build_out='_local/build', target_name=name,
                         input=[{'kind': 'sources', 'ids': ['S-1', 'S-2']}], target=TARGET)
            (tmp / 'iteration.json').write_text(json.dumps(dict(iterations=[entry], round=dict(dir='tmp/rounds'))),
                                                encoding='utf-8')
            code, _, err = self.call(['--iteration', str(tmp / 'iteration.json'), '--run-config',
                                      str(tmp / 'run-config.json'), '--out', str(out)], steps=measure_steps())
            self.assertEqual(code, 0, err)
        self.assertEqual((runs.call_count, gates.call_count), (1, 1))
        before = self.repo.read('tmp/loop/iteration-1/measure/measures.json')
        after = self.repo.read('tmp/loop/iteration-1/measure-after/measures.json')
        self.assertEqual(Path(before['reused']['tests']).parent, rdir / 'measure-cache')
        self.assertEqual(record['start_tests'], str(rdir / 'round-1' / 'start-tests.json'))
        self.assertEqual(Path(after['reused']['gate']).parent, rdir / 'measure-cache')
        self.assertEqual(after['reused']['tests'], before['reused']['tests'])
        self.assertFalse((out / 'measure-cache').exists())


if __name__ == '__main__':
    unittest.main()
