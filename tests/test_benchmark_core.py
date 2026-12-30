"""Tests of the result model, the runner, the instruments, the statistics, comparison, resume and verification."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from harness.benchmark import commands, context, instruments, model, runner, statistics, suite  # noqa: E402


def example_case(**fields):
    base = dict(id='c1', title='t', purpose='p', task='t', input={}, expected=1, scoring='s', reason='r',
                source=dict(title='s', license='l', revision='1'))
    return model.Case(**{**base, **fields})


class Contract(unittest.TestCase):
    def test_records_survive_a_round_trip(self):
        case = example_case()
        self.assertEqual(model.Case.from_json(case.to_json()), case)
        self.assertEqual(model.Case.from_json(case.to_json()).digest(), case.digest())
        self.assertNotEqual(example_case(expected=2).digest(), case.digest())
        row = model.Observation('time.run', 0.5)
        self.assertEqual(model.Observation.from_json(row.to_json()), row)

    def test_missing_values_need_null_and_a_reason(self):
        for fields in (dict(value=0, state='unavailable', reason='r'), dict(value=None, state='unavailable'),
                       dict(value=None), dict(value=float('nan')), dict(value=1, state='estimated'),
                       dict(value=1, state='guessed')):
            with self.subTest(fields), self.assertRaises(ValueError):
                model.Observation('time.run', **fields)
        self.assertEqual(model.Observation('time.run', 0).value, 0)
        self.assertIsNone(model.Observation('time.run', None, 'inapplicable', 'no task').value)

    def test_records_refuse_unknown_fields_and_choices(self):
        with self.assertRaisesRegex(ValueError, 'unknown fields'):
            model.Case.from_json(dict(example_case().to_json(), extra=1))
        with self.assertRaisesRegex(ValueError, 'missing fields'):
            model.Case.from_json(dict(id='c1'))
        with self.assertRaisesRegex(ValueError, 'whole-system'):
            model.Comparison('x', 'q', 'a', 'b', ['time.run'], ['tool', 'data'])
        with self.assertRaisesRegex(ValueError, 'counted'):
            model.Coverage('s', planned=2, successful=1)

    def test_discovery_loads_the_example_and_reports_a_faulty_module(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, 'faulty.py').write_text('raise RuntimeError("broken")')
            suites, problems = suite.discover([folder])
        self.assertIn('example', suites)
        self.assertIn('broken', problems['faulty'])

    def test_example_suite_runs_and_scores(self):
        item = suite.discover()[0]['example']
        case = item.cases('quick')[0]
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            ctx = context.Context(folder, folder, folder / 'e', seed=1)
            item.prepare(ctx, case)
            for variant, read in zip(item.variants, (1000, 1)):
                output = item.run(ctx, case, variant, item.setup(ctx, case, variant))
                self.assertTrue(item.score(ctx, case, variant, output).passed)
                self.assertEqual(ctx.observations[-1].value, read)
            wrong = item.score(ctx, case, item.variants[0], dict(mass_g=1))
            self.assertEqual((wrong.passed, wrong.failures[0].observed), (False, dict(mass_g=1)))

    def test_nested_operations_name_their_parent(self):
        ctx = context.Context('.', '.', '.', seed=1)
        with ctx.time('outer'):
            with ctx.time('inner'):
                pass
        inner, outer = ctx.observations
        self.assertEqual((inner.operation, inner.parent, outer.operation, outer.parent),
                         ('inner#1', 'outer#1', 'outer#1', ''))
        self.assertGreaterEqual(outer.value, inner.value)

    def test_metric_dictionary_loads_and_has_unique_identifiers(self):
        rows = suite.load_metrics(suite.METRICS / 'core.json')
        self.assertEqual(len({row.id for row in rows}), len(rows))


# A private suite. Each case does one kind of work. LOG counts the executions outside the run directory.
PROBE = """
import os, subprocess, sys, time
from pathlib import Path
from harness.benchmark.model import Case, Comparison, Observation, Score, Variant
from harness.benchmark.suite import Suite
LOG = Path(__file__).with_name('executions.log')
NAMES = %(names)r


class Probe(Suite):
    id, title, question = 'probe', 'Probe', 'Does the runner contain each failure?'
    variants = (Variant('old', 'Old'), Variant('new', 'New'))
    comparisons = (Comparison('new-against-old', 'Is new better?', 'old', 'new', ['time.run'], ['method']),)

    def cases(self, profile):
        return [Case(id=name, title='حالة ' + name, purpose='p', task='t', input=name, expected=%(expected)r, scoring='s',
                     reason='r', source=dict(title='s', license='l', revision='1'), timeout_s=1.0,
                     profiles=['quick', 'standard', 'full']) for name in NAMES]

    def variants_of(self, case):
        return list(self.variants) if case.id.startswith('ok') else [self.variants[1]]

    def prerequisites(self, case, variant):
        return ['the tool x is absent'] if case.id == 'unsupported' else []

    def excluded(self, case, variant):
        return 'the rule leaves it out' if case.id == 'excluded' else ''

    def prepare(self, ctx, case):
        if case.id == 'prepare-error':
            raise RuntimeError('no input')

    def run(self, ctx, case, variant, state):
        with LOG.open('a') as stream:
            stream.write(case.id + '\\n')
        name = case.input
        assert case.expected is None
        if name == 'crash':
            raise RuntimeError('broken at ' + str(ctx.folder))
        if name == 'exit':
            os._exit(7)
        if name == 'timeout':
            child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
            LOG.with_name('child.pid').write_text(str(child.pid))
            time.sleep(60)
        if name == 'network':
            import socket
            socket.create_connection(('192.0.2.1', 80), 1)
        if name == 'unknown-metric':
            ctx.observe('no.such_metric', 1)
        if name == 'flaky':
            count = LOG.with_name('flaky')
            count.write_text((count.read_text() if count.exists() else '') + 'x')
            return 1 if len(count.read_text()) > 1 else 0
        if name.startswith('slow'):
            time.sleep(0.4)
        return 0 if name == 'wrong' else 1

    def score(self, ctx, case, variant, output):
        if case.id == 'scorer-error':
            raise ValueError('no rule')
        return Score(output == case.expected, 'correct' if output == case.expected else 'wrong')


SUITES = [Probe()]
"""


class Statistics(unittest.TestCase):
    def test_change_keeps_the_direction_and_never_divides_by_zero(self):
        row = statistics.change(4.0, 1.0, 'duration', 'lower')
        self.assertEqual((row['difference'], row['percent_reduction'], row['speedup'], row['effect']),
                         (-3.0, 75.0, 4.0, 'better'))
        row = statistics.change(0.5, 0.75, 'rate', 'higher')
        self.assertEqual((row['percentage_points'], row['percent_reduction'], row['effect']), (25.0, None, 'better'))
        self.assertEqual(statistics.change(2, 3, 'count', 'lower')['effect'], 'worse')
        for values in ((0, 3), (0, 0), (3, 0)):
            row = statistics.change(*values, 'duration', 'lower')
            self.assertIsNone(row['speedup'])
        self.assertIsNone(statistics.change(0, 3, 'duration', 'lower')['percent_reduction'])
        self.assertEqual(statistics.change(1, 1, 'cost', 'lower')['effect'], 'equal')
        self.assertEqual(statistics.change(1, 2, 'count', 'none')['effect'], 'none')

    def test_center_spread_and_percentile_against_hand_values(self):
        row = statistics.describe([1, 2, 3, 4, 100])
        self.assertEqual((row['median'], row['quartile_1'], row['quartile_3'], row['spread'], row['mean']), (3, 2, 4, 2, 22))
        self.assertIsNone(row['percentile_95'])
        self.assertAlmostEqual(statistics.describe(list(range(21)))['percentile_95'], 19)
        self.assertIsNone(statistics.describe([5])['standard_deviation'])

    def test_wilson_interval_against_the_published_formula(self):
        low, high = statistics.wilson(8, 10)
        self.assertAlmostEqual(low, 0.49016, 4)
        self.assertAlmostEqual(high, 0.94331, 4)
        for total in (1, 3, 10, 1000000):
            with self.subTest(total=total):
                self.assertEqual(statistics.wilson(0, total)[0], 0)
                self.assertEqual(statistics.wilson(total, total)[1], 1)
                self.assertGreater(statistics.wilson(0, total)[1], 0)
                self.assertLess(statistics.wilson(total, total)[0], 1)
        self.assertIsNone(statistics.wilson(0, 0))

    def test_bootstrap_needs_five_groups_and_repeats_with_its_seed(self):
        self.assertIsNone(statistics.bootstrap([1, 2, 3, 4], 1))
        first = statistics.bootstrap([1, 2, 3, 4, 5], 1)
        self.assertEqual(first, statistics.bootstrap([1, 2, 3, 4, 5], 1))
        self.assertTrue(1 <= first[0] <= 3 <= first[1] <= 5)
        self.assertEqual(statistics.bootstrap([2] * 5, 1), [2, 2])


class Instruments(unittest.TestCase):
    def test_tree_memory_holds_a_child_and_the_sampler_keeps_the_peak(self):
        child = subprocess.Popen([sys.executable, '-c', f'import time; x = bytearray(b"x") * {64 * 1024 ** 2}; '
                                  'print(1, flush=True); time.sleep(30)'], stdout=subprocess.PIPE)
        try:
            child.stdout.readline()
            total, count = instruments.tree_memory(os.getpid())
            self.assertGreaterEqual(count, 2)
            self.assertGreaterEqual(total, 64 * 1024 ** 2)
            sampler = instruments.Sampler(child.pid)
            self.assertGreaterEqual(sampler.sample(), 64 * 1024 ** 2)
        finally:
            child.kill()
            child.communicate()
        peak = sampler.peak
        self.assertEqual(sampler.sample(), 0)
        self.assertEqual((sampler.peak, sampler.count), (peak, 1))

    def test_no_sample_gives_an_unavailable_value(self):
        rows = runner.Runner.memory(instruments.Sampler(2 ** 22 + 1))
        self.assertTrue(all(row.value is None and row.reason for row in rows))

    def test_counters_measure_processor_time_of_a_child(self):
        code = 'import time\nend = time.process_time() + 0.1\nwhile time.process_time() < end: pass'
        with instruments.Counters() as counters:
            subprocess.run([sys.executable, '-c', code], check=True)
        self.assertGreaterEqual(counters.user + counters.system, 0.1)


class Adapters(unittest.TestCase):
    """The adapters keep the definitions and the scoring of the existing measures."""

    def setUp(self):
        self.suite = suite.discover()[0]['existing-tools']
        self.cases = {case.id: case for case in self.suite.cases('standard')}

    def score(self, name, output):
        return self.suite.score(None, self.cases[name], self.suite.variants[0], output)

    def test_measure_titles_equal_the_original_ones(self):
        from harness.benchmark.suites import existing
        original = existing.tool('benchmark', 'kb').MEASURES
        self.assertEqual({code: row[1] for code, row in existing.MEASURES.items()},
                         {code: row[1] for code, row in original.items()})
        self.assertEqual({code: row[0].partition('_')[2] for code, row in existing.MEASURES.items()},
                         {code: row[0] for code, row in original.items()})

    def test_workflow_usage_gives_the_known_counts(self):
        from harness.benchmark.suites import existing
        with tempfile.TemporaryDirectory() as folder:
            output = existing.usage_report(folder)
        self.assertTrue(self.score('workflow-usage', output).passed, output)
        verdict = self.score('workflow-usage', dict(output, retries=0, actual_tokens={}))
        self.assertEqual((verdict.passed, len(verdict.failures)), (False, 2))

    def test_scores_name_each_failed_case(self):
        rows = [dict(name='a', passed=True, error=None), dict(name='b', passed=False, error=None)]
        verdict = self.score('reasoning-cases', rows)
        self.assertEqual((verdict.passed, verdict.observations[0].value, verdict.failures[0].summary),
                         (False, 0.5, 'b: wrong result'))
        self.assertTrue(self.score('reasoning-cases', rows[:1]).passed)
        self.assertFalse(self.score('reasoning-cases', []).passed)

    def test_unknown_replay_cases_are_no_success(self):
        rows = [dict(case_id='a', state='DONE', failure_kind=None), dict(case_id='b', state='UNKNOWN', failure_kind='x')]
        verdict = self.score('phase1-replay', rows)
        self.assertEqual([(row.metric, row.value) for row in verdict.observations],
                         [('outcome.correct_answers', 1.0), ('existing.unknown_cases', 1)])
        self.assertFalse(self.score('phase1-replay', rows[1:]).passed)

    def test_absent_measures_are_null_with_a_reason(self):
        verdict = self.score('kb-measures-fixture', dict(version=9, measures={}))
        self.assertFalse(verdict.passed)
        self.assertEqual(len(verdict.observations), 11)
        self.assertTrue(all(row.value is None and row.reason for row in verdict.observations))


class Runs(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve() / 'folder with spaces é'
        self.suites, self.out = self.base / 'suites', self.base / 'runs'
        self.suites.mkdir(parents=True)

    def probe(self, *names, expected=1):
        (self.suites / 'probe.py').write_text(PROBE % dict(names=names, expected=expected), encoding='utf-8')

    def command(self, *args, extension=True):
        """(exit code, value of standard output, text of standard error) of eng_sk benchmark --json."""
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = commands.main([*map(str, args), '--json', '--output', str(self.out),
                                      *(['--extension', str(self.suites)] if extension else [])])
            except SystemExit as stop:
                code = stop.code
        text = out.getvalue()
        return code, json.loads(text) if text else None, err.getvalue()

    def run_probe(self, *args, profile='quick'):
        return self.command('--profile', profile, '--suite', 'probe', '--kb-stats', 'none', *args)

    def read(self, value, name):
        return runner.read_lines(Path(value['path']) / model.RUN_FILES[name])

    def verified(self, value):
        return self.command('--verify', value['run'], extension=False)

    def executions(self):
        return (self.suites / 'executions.log').read_text().split()

    def test_a_missing_suite_case_or_record_makes_no_complete_run(self):
        folder = self.base / 'cases'
        folder.mkdir()
        good = example_case(id='ok', timeout_s=5.0, profiles=['quick']).to_json()
        (folder / 'a.json').write_text(json.dumps([good, dict(good, id='other', wrong_field=1)]), encoding='utf-8')
        self.probe('ok')
        path = self.suites / 'probe.py'
        text = path.read_text(encoding='utf-8').replace('import Suite\n', 'import Suite, load_cases\n')
        code, value, _ = self.run_probe('--case', 'ok', '--case', 'absent', '--suite', 'none')
        self.assertEqual((code, value['state'], sorted(value['problems'])), (3, 'complete', ['cases', 'none']))
        self.assertIn('absent', value['problems']['cases'])
        begin, end = text.index('        return [Case('), text.index('    def variants_of')
        path.write_text(text[:begin] + f'        return load_cases("probe", {str(folder)!r})\n\n' + text[end:], encoding='utf-8')
        for arguments in ((), ('--list',)):
            code, value, _ = self.command('--suite', 'probe', *arguments)
            self.assertEqual((code, list(value['problems'])), (3, ['probe']))
            self.assertIn('wrong_field', value['problems']['probe'])

    def test_each_failure_stays_in_its_attempt(self):
        names = ('ok', 'wrong', 'crash', 'exit', 'timeout', 'network', 'unknown-metric', 'unsupported', 'excluded',
                 'prepare-error', 'scorer-error')
        self.probe(*names)
        code, value, _ = self.run_probe()
        self.assertEqual((code, value['state']), (3, 'complete'))   # a required case has no prerequisite
        rows = {(row['case_id'], row['variant']): row for row in self.read(value, 'attempts')}
        status = {name: rows[name, 'new']['status'] for name in names}
        self.assertEqual(status, dict(
            ok='successful', wrong='failed', crash='error', exit='error', timeout='timeout', network='error',
            unsupported='unsupported', excluded='excluded', **{'unknown-metric': 'error', 'prepare-error': 'error',
                                                               'scorer-error': 'error'}))
        self.assertIn('code 7', rows['exit', 'new']['reason'])
        self.assertIn('refuses a connection', rows['network', 'new']['reason'])
        coverage = value['coverage'][0]
        self.assertEqual((coverage['planned'], coverage['successful'], coverage['error']), (12, 2, 6))
        times = [row for row in self.read(value, 'observations')
                 if row['attempt_id'] == rows['timeout', 'new']['id'] and row['metric'] == 'time.run']
        self.assertTrue(times[0]['lower_bound'] and times[0]['value'] >= 1)
        with self.assertRaises(ProcessLookupError):
            for _ in range(50):
                os.kill(int((self.suites / 'child.pid').read_text()), 0)
                time.sleep(0.1)
        self.assertEqual({row['case_id'] for row in self.read(value, 'failures')},
                         set(names) - {'ok', 'unsupported', 'excluded'})
        self.assertEqual(self.verified(value)[1]['status'], 'VERIFIED')
        for path in Path(value['path']).rglob('*'):       # no private path in any file of the run
            if path.is_file():
                text = path.read_text(encoding='utf-8')
                self.assertNotIn(str(self.base), text, path.name)
                self.assertNotIn(str(Path.home()) + '/', text, path.name)

    def test_the_limit_of_a_case_leaves_out_the_process_start(self):
        self.probe('ok', 'timeout')
        path = self.suites / 'probe.py'
        path.write_text(path.read_text(encoding='utf-8') + "if sys.argv[0].endswith('worker.py'):\n    time.sleep(1.5)\n",
                        encoding='utf-8')
        value = self.run_probe()[1]
        rows = {(row['case_id'], row['variant']): row for row in self.read(value, 'attempts')}
        self.assertEqual({key: row['status'] for key, row in rows.items()},
                         {('ok', 'old'): 'successful', ('ok', 'new'): 'successful', ('timeout', 'new'): 'timeout'})
        self.assertEqual(rows['timeout', 'new']['reason'], 'the phase run passed the time limit of 1 s')

    def test_success_paths_give_exit_code_0_and_counterbalanced_pairs(self):
        self.probe('ok-1', 'ok-2', 'ok-3', 'ok-4', 'ok-5')
        code, value, progress = self.run_probe('--repetitions', '2', '--warmups', '1', '--concurrency', '2')
        self.assertEqual(code, 0, progress)
        plan = json.loads((Path(value['path']) / 'plan.json').read_text())
        first = [(row['case_id'], row['repetition'], row['variant']) for row in plan[::2]]
        self.assertEqual(sum(variant == 'old' for *_, variant in first), 5)
        self.assertEqual(len(self.executions()), 40)          # 20 attempts, each with one warm-up run
        row = next(row for row in value['comparisons'] if row['metric'] == 'time.run')
        self.assertEqual((row['task_groups'], row['claim_reason']), (5, 'the profile quick supports no claim'))
        self.assertEqual(self.verified(value)[0], 0)
        rows = commands.table(Path(value['path']))
        self.assertEqual([(row['suite'], row['tested'], row['baseline']) for row in rows], [('probe', [10, 10], [10, 10])])
        self.assertIn('| probe | 10 of 10 (100 %) | 10 of 10 (100 %)  |', commands.table_text(rows))

    def test_retry_counts_apart_from_the_first_attempt(self):
        self.probe('flaky')
        code, value, _ = self.run_probe('--retries', '2')
        self.assertEqual(code, 0)
        self.assertEqual([row['status'] for row in self.read(value, 'attempts')], ['failed', 'successful'])
        metrics = json.loads((Path(value['path']) / 'metrics.json').read_text())
        shares = {row['metric']: row['value'] for row in metrics['reliability']}
        self.assertEqual((shares['outcome.first_attempt'], shares['outcome.after_retries']), (0, 1))

    def test_budget_stops_and_resume_repeats_no_finished_attempt(self):
        names = [f'slow-{index}' for index in range(6)]
        self.probe(*names)
        code, value, _ = self.run_probe('--budget-seconds', '1.5')
        self.assertEqual((code, value['state']), (3, 'incomplete'))
        self.assertEqual(self.verified(value)[1]['status'], 'VERIFIED')
        done = [row['case_id'] for row in self.read(value, 'attempts') if row['status'] == 'successful']
        self.assertLess(len(done), 6)
        with (Path(value['path']) / 'observations.jsonl').open('a') as stream:
            stream.write('{"attempt_id": "torn')
        code, value, _ = self.command('--resume', value['run_id'])
        self.assertEqual((code, value['state'], value['coverage'][0]['successful']), (0, 'complete', 6))
        executed = self.executions()
        self.assertTrue(all(executed.count(name) == 1 for name in done), executed)
        self.assertEqual(self.verified(value)[1]['status'], 'VERIFIED')

    def test_resume_refuses_a_changed_suite(self):
        self.probe(*[f'slow-{index}' for index in range(4)])
        value = self.run_probe('--budget-seconds', '0.1')[1]
        self.probe(*[f'slow-{index}' for index in range(4)], expected=2)
        code, _, text = self.command('--resume', value['run'])
        self.assertEqual(code, 2)
        self.assertIn('suite modules', text)

    def test_interruption_gives_130_and_resume_completes(self):
        self.probe(*[f'slow-{index}' for index in range(8)])
        # A shell starts a background command with SIGINT ignored, and a child inherits that.
        previous = signal.signal(signal.SIGINT, signal.default_int_handler)
        self.addCleanup(signal.signal, signal.SIGINT, previous)
        child = subprocess.Popen([sys.executable, '-B', str(ROOT / 'scripts/eng_sk.py'), 'benchmark', '--profile', 'quick',
                                  '--suite', 'probe', '--kb-stats', 'none', '--json', '--output', str(self.out),
                                  '--extension', str(self.suites)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for line in child.stderr:
            if '[1/8]' in line:
                child.send_signal(signal.SIGINT)
                break
        out, _ = child.communicate(timeout=60)
        value = json.loads(out)
        self.assertEqual((child.returncode, value['state']), (130, 'interrupted'))
        code, value, _ = self.command('--resume', value['run'])
        self.assertEqual((code, value['coverage'][0]['successful']), (0, 8))

    def test_verify_finds_each_kind_of_change(self):
        self.probe('ok')
        value = self.run_probe()[1]
        folder = Path(value['path'])

        def failed():
            return {row['check'] for row in self.verified(value)[1]['checks'] if not row['passed']}

        observations = folder / 'observations.jsonl'
        saved = observations.read_text()
        rows = [json.loads(line) for line in saved.splitlines()]
        next(row for row in rows if row['metric'] == 'time.run')['value'] = 99.0
        observations.write_text(''.join(json.dumps(row) + '\n' for row in rows))
        self.assertLessEqual({'digests', 'calculations'}, failed())
        runner.checksums(folder)
        self.assertEqual(failed(), {'calculations', 'pages'})
        observations.write_text(saved)
        attempts = folder / 'attempts.jsonl'
        text = attempts.read_text()
        attempts.write_text(text + text.splitlines()[0] + '\n')
        runner.checksums(folder)
        self.assertIn('accounting', failed())
        attempts.write_text('{"id": 1}\n')
        self.assertEqual(failed(), {'schemas'})
        attempts.write_text(text)
        (folder / 'README.md').write_text('[gone](absent.md)')
        runner.checksums(folder)
        self.assertEqual(failed(), {'links', 'pages'})
        self.assertEqual(self.command('--render', value['run'], extension=False)[0], 0)
        self.assertEqual(failed(), set())

    def test_compare_finds_a_regression_and_refuses_a_changed_case(self):
        self.probe('ok', 'flaky')
        (self.suites / 'flaky').write_text('x')
        first = self.run_probe()[1]
        (self.suites / 'flaky').unlink()
        second = self.run_probe()[1]
        code, value, _ = self.command('--compare', first['run'], second['run'], extension=False)
        self.assertEqual((code, [row['case_id'] for row in value['regressions']]), (1, ['flaky']))
        self.assertEqual(self.command('--compare', first['run'], first['run'], extension=False)[0], 0)
        self.probe('ok', 'other', expected=1.0)
        third = self.run_probe()[1]
        code, value, _ = self.command('--compare', first['run'], third['run'], extension=False)
        self.assertEqual(code, 3)
        reasons = {row['case_id']: row['reason'] for row in value['excluded']}
        self.assertIn('changed', reasons['ok'])
        self.assertEqual((reasons['flaky'], reasons['other']),
                         ('run B does not hold the case', 'run A does not hold the case'))
        system = Path(second['path']) / 'system.json'
        facts = json.loads(system.read_text())
        facts['hardware']['processor'] = 'another processor'
        system.write_text(json.dumps(facts))
        rows = self.command('--compare', first['run'], second['run'], extension=False)[1]['metrics']
        self.assertTrue(all(row['status'] == 'refused' for row in rows if row['metric'].startswith(('time.', 'memory.'))))
        self.assertTrue(any(row['status'] == 'matched' for row in rows if row['metric'] == 'outcome.success'))

    def test_usage_errors_give_2_and_no_output(self):
        self.probe('ok')
        for args in (('--suite', 'absent'), ('--suite', 'probe', '--case', 'absent'), ('--verify', 'absent'),
                     ('--verify', 'x', '--seed', '1'), ('--repetitions', '0'), ('--profile', 'easy'),
                     ('--budget-seconds', 'inf')):
            with self.subTest(args):
                code, value, text = self.command(*args)
                self.assertEqual((code, value), (2, None))
                self.assertTrue(text)
        self.assertFalse(self.out.exists() and any(self.out.glob('2*')))

    def test_a_faulty_module_leaves_the_other_suites_usable(self):
        self.probe('ok')
        (self.suites / 'faulty.py').write_text('raise RuntimeError("broken")')
        code, value, _ = self.command('--list')
        self.assertEqual(code, 3)
        self.assertIn('broken', value['problems']['faulty'])
        self.assertIn('probe', [row['suite'] for row in value['suites']])
        self.assertEqual(self.run_probe()[0], 0)

    def test_an_installed_copy_runs_from_a_path_with_spaces(self):
        package = json.loads((ROOT / 'engineering-package.json').read_text())
        runtime, project = self.base / 'installed copy', self.base / 'project'
        project.mkdir()
        for name in package['files']:
            if (ROOT / name).is_file() and not name.startswith(('images/', 'sources/')):
                (runtime / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / name, runtime / name)
        done = subprocess.run([sys.executable, '-B', str(runtime / 'scripts/eng_sk.py'), 'benchmark', '--profile', 'quick',
                               '--suite', 'example', '--json', '--kb-stats', 'none'], cwd=project, capture_output=True,
                              text=True, env={**os.environ, 'XDG_STATE_HOME': str(self.base / 'state')})
        self.assertEqual(done.returncode, 0, done.stderr)
        value = json.loads(done.stdout)
        self.assertTrue(value['path'].startswith(str(project / '_local/benchmarks')))
        run = json.loads((Path(value['path']) / 'run.json').read_text())
        self.assertEqual((run['revision']['kind'], run['revision']['commit']), ('installed', None))
        local = self.command('--profile', 'quick', '--suite', 'example', '--kb-stats', 'none', extension=False)[1]
        names = [{(row['suite'], row['metric'], row['status']) for row in item['comparisons']} for item in (value, local)]
        self.assertEqual(names[0], names[1])
        self.assertEqual(value['coverage'], local['coverage'])


if __name__ == '__main__':
    unittest.main()
