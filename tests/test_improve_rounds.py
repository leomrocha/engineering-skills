"""Rounds of kb/improve.py: round file, order from a Latin square, command round, keys round and target_name of the
iteration file (section "Rounds" of kb/IMPROVEMENT-LOOP.md)."""
import collections
import contextlib
import copy
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_improve  # noqa: E402  (fixture classes: Repo, MeasureRepo, call, recorder, fixture)

improve = test_improve.improve

TARGETS = ['kappa-target', 'lambda-target', 'sigma-target']
SEED = 11
ROUND_FILE = dict(seed=SEED, launch=1, rounds=1, targets=TARGETS)


def names(count):
    return [f'name-{index}' for index in range(count)]


def block_orders(count, seed, block, previous_last=None):
    """The orders and boundary_rule values of the rows of one block."""
    results = [improve.latin_order(names(count), seed, block, row, previous_last) for row in range(count)]
    return [order for order, _ in results], [rule for _, rule in results]


def pairs(orders):
    return collections.Counter((order[index], order[index + 1]) for order in orders
                               for index in range(len(order) - 1))


class LatinOrderTest(unittest.TestCase):
    SEEDS = (0, 7, 2026)

    def test_each_target_takes_each_position_once_per_block(self):
        for count in range(1, 10):
            for seed in self.SEEDS:
                for block in (0, 1, 2):
                    with self.subTest(count=count, seed=seed, block=block):
                        orders, _ = block_orders(count, seed, block)
                        self.assertEqual(len(orders), count)
                        for order in orders:
                            self.assertEqual(sorted(order), names(count))
                        for position in range(count):
                            self.assertEqual(sorted(order[position] for order in orders), names(count))

    def test_ordered_pairs_side_by_side_once_per_block_or_twice_in_two_blocks(self):
        for count in range(2, 10):
            for seed in self.SEEDS:
                with self.subTest(count=count, seed=seed):
                    first, _ = block_orders(count, seed, 0)
                    expected = {(a, b): 1 for a in names(count) for b in names(count) if a != b}
                    if count % 2 == 0:
                        self.assertEqual(dict(pairs(first)), expected)
                    else:
                        second, _ = block_orders(count, seed, 1, first[-1][-1])
                        self.assertEqual(dict(pairs(first + second)), {key: 2 for key in expected})

    def test_equal_arguments_give_an_equal_order(self):
        for count in range(1, 10):
            for row in range(count):
                with self.subTest(count=count, row=row):
                    self.assertEqual(improve.latin_order(names(count), 5, 3, row, 'name-0'),
                                     improve.latin_order(list(reversed(names(count))), 5, 3, row, 'name-0'))
        self.assertNotEqual([improve.latin_order(names(9), 5, 0, row)[0] for row in range(9)],
                            [improve.latin_order(names(9), 6, 0, row)[0] for row in range(9)])

    def test_boundary_rule_true_means_no_round_starts_with_the_last_target_before(self):
        held = 0
        for count in range(1, 10):
            for seed in self.SEEDS:
                previous_last = None
                for block in range(4):
                    with self.subTest(count=count, seed=seed, block=block):
                        orders, rules = block_orders(count, seed, block, previous_last)
                        self.assertEqual(len(set(rules)), 1)
                        if rules[0]:
                            held += 1
                            lasts = [previous_last] + [order[-1] for order in orders[:-1]]
                            for order, last in zip(orders, lasts):
                                self.assertNotEqual(order[0], last)
                        if count == 2:
                            self.assertFalse(rules[0])
                        previous_last = orders[-1][-1]
        self.assertGreater(held, 0)

    def test_constants(self):
        self.assertEqual((improve.MAX_ROUND_TARGETS, improve.MAX_LAUNCH_ROUNDS, improve.ROW_TRIES,
                          improve.MAX_ITERATIONS), (9, 3, 20, 3))
        self.assertEqual(improve.TARGET_NAME.pattern, r'^[A-Za-z0-9][A-Za-z0-9._-]*$')


class RoundRepoTestCase(unittest.TestCase):
    """The fixture repository Repo of tests/test_improve.py with a round file round.json and the round folder
    tmp/rounds."""

    def setUp(self):
        self.repo = test_improve.Repo()
        self.addCleanup(self.repo.close)
        self.repo.write('round.json', ROUND_FILE)
        self.rdir = self.repo.root / 'tmp' / 'rounds'

    def round(self, *extra, round_file='round.json'):
        argv = ['round', '--round-file', str(self.repo.root / round_file), '--run-config',
                str(self.repo.root / 'run-config.json'), '--out', str(self.rdir), *extra]
        code, out, err = test_improve.call(self.repo, argv, None)
        line = json.loads(out.splitlines()[-1]) if code == 0 else None
        return code, out, err, line

    def record(self, number=1):
        return json.loads((self.rdir / f'round-{number}' / 'round.json').read_text(encoding='utf-8'))

    def progress(self, number=1):
        path = self.rdir / f'round-{number}' / 'progress.jsonl'
        return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()] if path.is_file() else []

    def iteration_file(self, target_name, name='round-iteration.json', change=None):
        data = test_improve.fixture('iteration.json')
        entry = data['iterations'][0]
        entry.pop('generalization')
        entry['target_name'] = target_name
        data['round'] = dict(dir='tmp/rounds')
        if change is not None:
            change(data)
        self.repo.write(name, data)
        return name

    def iterate(self, target_name, out='tmp/loop', steps=None):
        name = self.iteration_file(target_name)
        return test_improve.call(self.repo, self.repo.argv(out, name),
                                 test_improve.recorder([]) if steps is None else steps)


class RoundCommandTest(RoundRepoTestCase):
    def test_each_refused_key_of_the_round_file(self):
        cases = [
            (lambda data: data.__setitem__('extra', 1), 'round file: key extra unknown'),
            (lambda data: data.pop('seed'), 'round file: key seed missing'),
            (lambda data: data.pop('launch'), 'round file: key launch missing'),
            (lambda data: data.pop('rounds'), 'round file: key rounds missing'),
            (lambda data: data.pop('targets'), 'round file: key targets missing'),
            (lambda data: data.__setitem__('seed', '11'), 'seed is no integer'),
            (lambda data: data.__setitem__('seed', True), 'seed is no integer'),
            (lambda data: data.__setitem__('launch', 0), 'launch is no integer from 1'),
            (lambda data: data.__setitem__('rounds', 0), 'rounds is no integer from 1 to 3'),
            (lambda data: data.__setitem__('rounds', 4), 'rounds is no integer from 1 to 3'),
            (lambda data: data.__setitem__('targets', []), 'targets is no list of 1 to 9 target names'),
            (lambda data: data.__setitem__('targets', names(10)), 'targets is no list of 1 to 9 target names'),
            (lambda data: data.__setitem__('targets', ['-x']), 'targets[0] is no target name'),
            (lambda data: data.__setitem__('targets', ['a:b']), 'targets[0] is no target name'),
            (lambda data: data.__setitem__('targets', [7]), 'targets[0] is no target name'),
            (lambda data: data.__setitem__('targets', ['a', 'a']), 'targets holds a target name 2 times'),
        ]
        for change, text in cases:
            with self.subTest(text=text):
                data = copy.deepcopy(ROUND_FILE)
                change(data)
                errors = improve.check_round_file(data)
                self.assertTrue(any(text in error for error in errors), f'{text!r} not in {errors}')
                self.repo.write('bad-round.json', data)
                code, _, err, _ = self.round(round_file='bad-round.json')
                self.assertEqual(code, 2)
                self.assertIn(text, err)
        self.assertEqual(improve.check_round_file(dict(ROUND_FILE, probes=[], tolerance=0)), [])
        self.assertEqual(improve.check_round_file([]), ['round file: no JSON object'])
        self.assertFalse(self.rdir.exists())

    def test_first_call_gives_iteration_and_position_1_and_names_no_other_target(self):
        code, out, err, line = self.round()
        self.assertEqual(code, 0, err)
        record = self.record()
        self.assertEqual(sorted(record['order']), TARGETS)
        self.assertEqual((record['round'], record['launch'], record['seed'], record['block'], record['row'],
                          record['check'], record['end']), (1, 1, SEED, 0, 0, None, None))
        self.assertEqual((record['order'], record['boundary_rule']),
                         improve.latin_order(TARGETS, SEED, 0, 0))
        self.assertEqual(line, dict(next='iteration', round=1, position=1, of=3, target=record['order'][0],
                                    seed=SEED))
        self.assertIn('maximum agent count: 45 (1 rounds x 3 targets x 5 agents per step round x 3 step rounds)',
                      out.splitlines()[0])
        for other in record['order'][1:]:
            self.assertNotIn(other, out)
        lines = [json.loads(text) for text in (self.rdir / 'rounds.jsonl').read_text(encoding='utf-8').splitlines()]
        self.assertEqual(lines, [record])
        code, _, _, again = self.round()
        self.assertEqual((code, again), (0, line))
        self.assertEqual(len((self.rdir / 'rounds.jsonl').read_text(encoding='utf-8').splitlines()), 1)

    def test_iteration_file_with_another_target_name_refused(self):
        name = self.iteration_file(TARGETS[0])
        code, _, err = test_improve.call(self.repo, self.repo.argv('tmp/loop', name), test_improve.recorder([]))
        self.assertEqual(code, 2)
        self.assertIn(f'target {TARGETS[0]}: the round folder', err)
        self.assertIn('holds no open round', err)
        self.round()
        order = self.record()['order']
        calls = []
        name = self.iteration_file(order[1])
        code, _, err = test_improve.call(self.repo, self.repo.argv('tmp/loop', name), test_improve.recorder(calls))
        self.assertEqual(code, 2)
        self.assertEqual(calls, [])
        self.assertIn(f'target {order[1]}: the target is not the next target of round 1', err)
        for other in (order[0], order[2]):
            self.assertNotIn(other, err)
        self.assertEqual(self.progress(), [])

    def test_refused_keys_of_an_iteration_of_a_round(self):
        def errors(change):
            data = test_improve.fixture('iteration.json')
            data['iterations'][0].pop('generalization')
            data['iterations'][0]['target_name'] = TARGETS[0]
            data['round'] = dict(dir='tmp/rounds')
            change(data)
            return improve.check_iteration_file(data, self.repo.root)

        self.assertEqual(errors(lambda data: None), [])
        cases = [
            (lambda data: data.__setitem__('iterations', data['iterations'] * 2), 'holds 1 entry'),
            (lambda data: data['iterations'][0].pop('target_name'), 'key target_name missing'),
            (lambda data: data['iterations'][0].__setitem__('generalization', {'targets': ['kb/sources.jsonl'],
                                                                               'out': 'g'}),
             'key generalization with the key round'),
            (lambda data: data['iterations'][0].__setitem__('target_name', 'a:b'), 'target_name is no target name'),
            (lambda data: data.__setitem__('round', dict(dir='tmp/rounds', extra=1)), 'round: key extra unknown'),
            (lambda data: data.__setitem__('round', {}), 'round: key dir missing'),
            (lambda data: data.__setitem__('round', dict(dir='rounds')), 'outside tmp/ and _local/'),
        ]
        for change, text in cases:
            with self.subTest(text=text):
                found = errors(change)
                self.assertTrue(any(text in error for error in found), f'{text!r} not in {found}')
        data = test_improve.fixture('iteration.json')
        data['iterations'][0]['target_name'] = 'demo'
        self.assertEqual(improve.check_iteration_file(data, self.repo.root), [])

    def test_finished_iteration_writes_the_progress_line_and_a_second_call_writes_nothing(self):
        self.round()
        order = self.record()['order']
        calls = []
        code, _, err = self.iterate(order[0], steps=test_improve.recorder(calls))
        self.assertEqual(code, 0, err)
        self.assertEqual(calls, [(1, step) for step in improve.STEPS])
        loop = self.repo.root / 'tmp' / 'loop'
        [line] = self.progress()
        self.assertEqual({key: value for key, value in line.items() if key != 'at'},
                         dict(position=1, target=order[0], status='done', kb='kb', out=str(loop), iteration=1,
                              report=str(loop / 'iteration-1' / 'report.json'), reason=None))
        before = test_improve.digests(self.repo.root / 'tmp')
        again = []
        code, out, err = self.iterate(order[0], steps=test_improve.recorder(again))
        self.assertEqual((code, again), (0, []), err)
        self.assertIn('writes nothing', out)
        self.assertEqual(test_improve.digests(self.repo.root / 'tmp'), before)
        code, _, _, line = self.round()
        self.assertEqual((line['next'], line['position'], line['target']), ('iteration', 2, order[1]))

    def test_iteration_that_waits_writes_no_progress_line(self):
        self.round()
        order = self.record()['order']
        steps = test_improve.recorder([])
        del steps['close']
        code, _, _ = self.iterate(order[0], steps=steps)
        self.assertEqual(code, 3)
        self.assertEqual(self.progress(), [])

    def finish_round(self):
        """Run the iteration of each position of round 1 with the stub steps of test_improve.recorder."""
        self.round()
        for target in self.record()['order']:
            code, _, err = self.iterate(target)
            self.assertEqual(code, 0, err)

    def commit(self, message):
        """An empty commit in the fixture repository; result: the commit of HEAD."""
        subprocess.run(['git', '-C', str(self.repo.root), '-c', 'user.name=test', '-c', 'user.email=test@example.org',
                        'commit', '-q', '--allow-empty', '-m', message], check=True)
        return subprocess.run(['git', '-C', str(self.repo.root), 'rev-parse', 'HEAD'], check=True,
                              capture_output=True, text=True).stdout.strip()

    def test_after_the_last_position_round_check_then_close_writes_check_and_report(self):
        start = self.commit('start of round 1')
        self.finish_round()
        record = self.record()
        code, _, _, line = self.round()
        self.assertEqual(line, dict(next='round-check', round=1))
        [first] = [line for line in self.progress() if line['position'] == 1]
        measures = dict(competency_queries=dict(before=2, after=3))
        Path(first['report']).write_text(json.dumps(dict(
            measures=measures, findings=dict(open=[{'id': 1}, {'id': 2}], closed=[{'id': 3}], note='no list'),
            changes_and_proposals=dict(proposals=[dict(text='fixture proposal')]))), encoding='utf-8')
        end = self.commit('end of round 1')
        code, _, err, line = self.round('--close', 'no generic change in the fixture')
        self.assertEqual(code, 0, err)
        self.assertEqual(line, dict(next='launch-complete', launch=1, rounds=1))
        closed = self.record()
        self.assertEqual(closed['check'], dict(status='not run', reason='no generic change in the fixture'))
        self.assertIsNotNone(closed['end'])
        report = json.loads((self.rdir / 'round-1' / 'report.json').read_text(encoding='utf-8'))
        self.assertEqual((report['seed'], report['order'], report['block'], report['row'], report['launch']),
                         (SEED, record['order'], 0, 0, 1))
        self.assertEqual([(entry['position'], entry['target'], entry['status'], entry['iteration'])
                          for entry in report['positions']],
                         [(index, target, 'done', index) for index, target in enumerate(record['order'], 1)])
        self.assertEqual((report['commit_at_start'], report['commit_at_end']), (start, end))
        self.assertNotEqual(start, end)
        position = report['positions'][0]
        self.assertEqual((position['measures'], position['findings'], position['proposals'], position['report']),
                         (measures, dict(open=2, closed=1), [dict(text='fixture proposal')], first['report']))
        for position in report['positions'][1:]:
            self.assertEqual((position['measures'], position['findings'], position['proposals']), (None, None, None))
        text = (self.rdir / 'round-1' / 'report.md').read_text(encoding='utf-8')
        self.assertIn(f'- `seed`: {SEED}', text)
        self.assertIn(json.dumps(record['order'], ensure_ascii=False, sort_keys=True), text)
        code, _, _, line = self.round()
        self.assertEqual(line, dict(next='launch-complete', launch=1, rounds=1))
        self.assertFalse((self.rdir / 'round-2').exists())

    def test_second_round_with_the_same_iteration_file_and_folder_runs_a_new_iteration(self):
        self.repo.write('two.json', dict(ROUND_FILE, rounds=2, targets=TARGETS[:1]))
        loop = self.repo.root / 'tmp' / 'loop'
        for number in (1, 2):
            with self.subTest(round=number):
                code, _, err, line = self.round(round_file='two.json')
                self.assertEqual((code, line['round'], line['target']), (0, number, TARGETS[0]), err)
                calls = []
                code, _, err = self.iterate(TARGETS[0], steps=test_improve.recorder(calls))
                self.assertEqual(code, 0, err)
                self.assertEqual(calls, [(number, step) for step in improve.STEPS])
                [done] = self.progress(number)
                self.assertEqual((done['status'], done['iteration'], done['out'], done['report']),
                                 ('done', number, str(loop), str(loop / f'iteration-{number}' / 'report.json')))
                code, _, err, line = self.round('--close', 'fixture', round_file='two.json')
                self.assertEqual(code, 0, err)
        self.assertEqual(line, dict(next='launch-complete', launch=1, rounds=2))
        state = json.loads((loop / 'state.json').read_text(encoding='utf-8'))
        self.assertEqual((state['first_iteration'], state['complete'], len(state['earlier_runs'])), (2, True, 1))

    def test_skipped_position_with_an_unfinished_run_needs_another_folder(self):
        self.round()
        order = self.record()['order']
        steps = test_improve.recorder([])
        del steps['close']
        code, _, _ = self.iterate(order[0], steps=steps)
        self.assertEqual(code, 3)
        code, _, err, line = self.round('--skip', 'step close waits')
        self.assertEqual((code, line['position'], line['target']), (0, 2, order[1]), err)
        code, _, err = self.iterate(order[1])
        self.assertEqual(code, 2)
        self.assertIn('an unfinished run with other options holds DIR', err)
        self.assertEqual([line['status'] for line in self.progress()], ['skipped'])
        code, _, err = self.iterate(order[1], out='tmp/loop-2')
        self.assertEqual(code, 0, err)
        self.assertEqual([(line['position'], line['status'], line['out']) for line in self.progress()],
                         [(1, 'skipped', None), (2, 'done', str(self.repo.root / 'tmp' / 'loop-2'))])

    def test_close_refused_with_a_position_without_progress_line(self):
        self.round()
        code, _, err, _ = self.round('--close', 'too early')
        self.assertEqual(code, 2)
        self.assertIn('holds a position without a progress line', err)
        self.assertIsNone(self.record()['check'])

    def test_skip_writes_the_line_skipped(self):
        self.round()
        order = self.record()['order']
        code, out, err, line = self.round('--skip', 'source file missing')
        self.assertEqual(code, 0, err)
        [skipped] = self.progress()
        self.assertEqual({key: skipped[key] for key in ('position', 'target', 'status', 'reason', 'iteration')},
                         dict(position=1, target=order[0], status='skipped', reason='source file missing',
                              iteration=None))
        self.assertEqual((line['position'], line['target']), (2, order[1]))
        for other in (order[0], order[2]):
            self.assertNotIn(other, out)

    def close_round_by_skips(self, round_file='round.json'):
        for _ in TARGETS:
            self.round('--skip', 'fixture', round_file=round_file)
        return self.round('--close', 'fixture', round_file=round_file)

    def test_higher_launch_starts_a_round_with_the_next_row(self):
        code, _, _, line = self.close_round_by_skips()
        self.assertEqual(line['next'], 'launch-complete')
        first = self.record()
        self.repo.write('round-2.json', dict(ROUND_FILE, launch=2))
        code, _, err, line = self.round(round_file='round-2.json')
        self.assertEqual(code, 0, err)
        second = self.record(2)
        self.assertEqual((second['round'], second['launch'], second['block'], second['row']), (2, 2, 0, 1))
        self.assertEqual((second['order'], second['boundary_rule']), improve.latin_order(TARGETS, SEED, 0, 1, None))
        self.assertEqual((line['round'], line['position'], line['target']), (2, 1, second['order'][0]))
        self.assertEqual(first['order'], self.record(1)['order'])
        code, _, err, _ = self.round()
        self.assertEqual(code, 2)
        self.assertIn('a new launch needs a higher value of the key launch', err)

    def test_full_block_and_changed_set_start_a_new_block(self):
        data = dict(ROUND_FILE, rounds=3)
        self.repo.write('three.json', data)
        for number in range(1, 4):
            self.close_round_by_skips('three.json')
            self.assertEqual((self.record(number)['block'], self.record(number)['row']), (0, number - 1))
        lasts = [None] + [self.record(number)['order'][-1] for number in (1, 2)]
        for number in (1, 2, 3):
            record = self.record(number)
            self.assertEqual(record['order'], improve.latin_order(TARGETS, SEED, 0, number - 1)[0])
            if record['boundary_rule']:
                self.assertNotEqual(record['order'][0], lasts[number - 1])
        self.repo.write('four.json', dict(data, launch=2, targets=TARGETS[:2] + ['tau-target']))
        code, _, err, _ = self.round(round_file='four.json')
        self.assertEqual(code, 0, err)
        fourth = self.record(4)
        self.assertEqual((fourth['block'], fourth['row'], fourth['targets']),
                         (2, 0, sorted(TARGETS[:2] + ['tau-target'])))
        self.assertEqual(fourth['order'], improve.latin_order(fourth['targets'], SEED, 2, 0,
                                                              self.record(3)['order'][-1])[0])


class RoundIterationFilesTest(unittest.TestCase):
    """An iteration of a round on the MeasureRepo fixture of tests/test_improve.py: briefs/K.json of step
    builder-change, STEP.json of step content-change, the line of DIR/iterations.jsonl and the report."""

    def setUp(self):
        self.repo = test_improve.MeasureRepo()
        self.addCleanup(self.repo.close)
        for key, value in (('user.name', 'test'), ('user.email', 'test@example.org')):
            subprocess.run(['git', '-C', str(self.repo.root), 'config', key, value], check=True)
        test_improve.write_build_state(self.repo)
        tmp = self.repo.root / 'tmp'
        tmp.mkdir(exist_ok=True)
        (tmp / 'round.json').write_text(json.dumps(ROUND_FILE), encoding='utf-8')
        config = test_improve.fixture('run-config.json')
        config['findings_per_iteration'] = 20
        (tmp / 'run-config.json').write_text(json.dumps(config), encoding='utf-8')

    def main(self, argv, steps=None):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = improve.main(argv, root=self.repo.root, steps=steps, env={})
        return code, stdout.getvalue(), stderr.getvalue()

    def iterate(self, target_name, steps):
        entry = dict(kb='kb/demo', db='kb/demo/demo.sqlite3', build_out='_local/build',
                     input=test_improve.FIXTURE_INPUT, target=test_improve.FIXTURE_TARGET, target_name=target_name)
        path = self.repo.root / 'tmp' / 'iteration.json'
        path.write_text(json.dumps(dict(iterations=[entry], round=dict(dir='tmp/rounds'))), encoding='utf-8')
        return self.main(['--iteration', str(path), '--run-config', str(self.repo.root / 'tmp' / 'run-config.json'),
                          '--out', str(self.repo.root / 'tmp' / 'loop')], steps)

    def test_agent_files_and_report_hold_the_own_target_name_and_no_other_name(self):
        code, out, err = self.main(['round', '--round-file', str(self.repo.root / 'tmp' / 'round.json'),
                                    '--run-config', str(self.repo.root / 'tmp' / 'run-config.json'),
                                    '--out', str(self.repo.root / 'tmp' / 'rounds')])
        self.assertEqual(code, 0, err)
        line = json.loads(out.splitlines()[-1])
        own = line['target']
        others = [name for name in TARGETS if name != own]
        steps = {step: improve.STEP_FUNCTIONS[step] for step in ('start', 'measure', 'findings', 'select',
                                                                 'builder-change', 'content-change')}
        code, _, err = self.iterate(own, steps)
        self.assertEqual(code, 3, err)
        folder = self.repo.root / 'tmp' / 'loop' / 'iteration-1'
        brief_file = folder / 'builder-change' / 'briefs' / '1.json'
        brief = json.loads(brief_file.read_text(encoding='utf-8'))
        Path(brief['change_file']).write_text(json.dumps(dict(
            finding=[[brief['finding']['check'], brief['finding']['item']]], patch=None, tests=[],
            reason='no change', evidence=[], cause='no file causes the finding.')), encoding='utf-8')
        code, _, err = self.iterate(own, steps)
        self.assertEqual(code, 3, err)
        step_files = sorted((folder / 'content-change').glob('*.json'))
        step_files = [path for path in step_files if path.name != 'content-change.json']
        self.assertTrue(step_files)
        steps.update({'content-change': lambda context: {}, 'measure-after': lambda context: {},
                      'close': lambda context: {}, 'report': improve.step_report})
        code, _, err = self.iterate(own, steps)
        self.assertEqual(code, 0, err)
        report = json.loads((folder / 'report.json').read_text(encoding='utf-8'))
        self.assertEqual({key: report['identity'][key] for key in ('target_name', 'round', 'seed', 'position',
                                                                    'positions')},
                         dict(target_name=own, round=1, seed=SEED, position=1, positions=3))
        [iteration_line] = self.repo.lines('tmp/loop/iterations.jsonl')
        self.assertEqual((iteration_line['target_name'], iteration_line['round'], iteration_line['position']),
                         (own, 1, 1))
        files = [brief_file, *step_files, folder / 'report.json', folder / 'report.md',
                 self.repo.root / 'tmp' / 'loop' / 'iterations.jsonl']
        for path in files:
            with self.subTest(file=path.name):
                text = path.read_text(encoding='utf-8')
                self.assertIn(own, text)
                for other in others:
                    self.assertNotIn(other, text)
        for path in step_files:
            self.assertEqual(json.loads(path.read_text(encoding='utf-8'))['target_name'], own)
        self.assertEqual(brief['target_name'], own)
        for path in folder.rglob('*'):
            if path.is_file():
                with self.subTest(file=str(path.relative_to(folder))):
                    text = path.read_text(encoding='utf-8', errors='replace')
                    for other in others:
                        self.assertNotIn(other, text)
        [progress] = [json.loads(text) for text in (self.repo.root / 'tmp' / 'rounds' / 'round-1' /
                                                    'progress.jsonl').read_text(encoding='utf-8').splitlines()]
        self.assertEqual((progress['target'], progress['status'], progress['iteration']), (own, 'done', 1))

    def test_target_name_of_an_entry_without_the_key(self):
        entry = dict(kb='kb/demo', target=test_improve.FIXTURE_TARGET)
        text = json.dumps(test_improve.FIXTURE_TARGET, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
        expected = 'demo:' + improve.hashlib.sha256(text.encode('utf-8')).hexdigest()[:12]
        self.assertEqual(improve.target_name_of(entry), expected)
        self.assertEqual(improve.target_name_of(dict(entry, target_name='own')), 'own')
        code, _, err = self.repo.run(test_improve.FIXTURE_TARGET, test_improve.FIXTURE_INPUT,
                                     steps={'start': improve.step_start})
        self.assertEqual(code, 3, err)
        [line] = self.repo.lines('tmp/loop/iterations.jsonl')
        self.assertEqual((line['target_name'], line['round'], line['position']), (expected, None, None))


if __name__ == '__main__':
    unittest.main()
