"""Driver contract of kb/improve.py: the wait of step content-change until the build reaches the status complete, the
end of the wait by the file end-wait.json, the open role of each agent task of step builder-change, and one output
folder per knowledge base across the calls (section "Steps of an iteration" of kb/IMPROVEMENT-LOOP.md)."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_improve  # noqa: E402  (fixture classes: Repo, MeasureRepo, write_build_state, recorder, call)

improve = test_improve.improve
LATER_STEPS = ('measure-after', 'close', 'report')


def wait_steps(calls):
    """improve.STEP_FUNCTIONS up to step content-change (test_improve.content_change_steps) and recorder functions of
    steps measure-after, close and report that append the step to calls."""
    steps = test_improve.content_change_steps()
    for step in LATER_STEPS:
        steps[step] = (lambda name: lambda context: calls.append(name) or {})(step)
    return steps


class ContentChangeWaitTest(test_improve.MeasureRepoTestCase):
    def setUp(self):
        super().setUp()
        self.build_out = test_improve.write_build_state(self.repo)
        self.folder = self.repo.root / 'tmp/loop/iteration-1/content-change'
        self.calls = []

    def call(self):
        return self.repo.run(test_improve.FIXTURE_TARGET, test_improve.FIXTURE_INPUT, steps=wait_steps(self.calls))

    def build_state(self):
        return json.loads((self.build_out / 'build-state.json').read_text(encoding='utf-8'))

    def marker(self, step):
        path = self.build_out / 'agent-done' / f'{step}.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{}\n', encoding='utf-8')
        return path

    def test_wait_continues_the_same_build_until_complete(self):
        code, _, err = self.call()
        self.assertEqual(code, 3, err)
        self.assertEqual(self.repo.read('tmp/loop/state.json')['stopped_at']['step'], 'content-change')
        self.assertEqual(self.calls, [])
        self.marker('facts')
        code, _, err = self.call()
        self.assertEqual(code, 3, err)
        stopped = self.repo.read('tmp/loop/state.json')['stopped_at']
        self.assertEqual((stopped['step'], stopped['waiting']),
                         ('content-change', [str(self.build_out / 'agent-done' / 'checks.json')]))
        self.assertNotIn((1, 'content-change'), self.status())
        self.assertEqual(self.calls, [])
        self.assertEqual([entry['step'] for entry in self.build_state()['reruns']], ['facts'])
        summary = self.repo.read('tmp/loop/iteration-1/content-change/content-change.json')
        self.assertEqual((summary['resumed'], summary['build_runs'], summary['next_step']), (True, 2, 'checks'))
        self.assertNotIn('--rerun', summary['command'])
        self.marker('checks')
        code, _, err = self.call()
        summary = self.repo.read('tmp/loop/iteration-1/content-change/content-change.json')
        self.assertEqual(self.build_state()['status'], 'complete',
                         (self.folder / 'build-rerun.txt').read_text(encoding='utf-8'))
        self.assertEqual(code, 0, err)
        self.assertEqual([entry['step'] for entry in self.build_state()['reruns']], ['facts'])
        self.assertEqual((summary['build_status'], summary['build_runs']), ('complete', 3))
        self.assertNotIn('end_wait', summary)
        self.assertEqual(self.status()[(1, 'content-change')], 'done')
        self.assertEqual(self.calls, list(LATER_STEPS))

    def test_end_wait_file_finishes_the_step_and_keeps_the_open_units(self):
        code, _, err = self.call()
        self.assertEqual(code, 3, err)
        output = (self.folder / 'build-rerun.txt').read_bytes()
        (self.folder / improve.END_WAIT_FILE).write_text('{"end_wait": true}\n', encoding='utf-8')
        code, _, err = self.call()
        self.assertEqual(code, 0, err)
        marker = str(self.build_out / 'agent-done' / 'facts.json')
        record = [r for r in self.repo.read('tmp/loop/state.json')['finished'] if r['step'] == 'content-change'][0]
        self.assertEqual(record['status'], 'done')
        self.assertEqual((record['outputs']['end_wait'], record['outputs']['open_units'],
                          record['outputs']['build_status'], record['outputs']['next_step']),
                         (str(self.folder / improve.END_WAIT_FILE), [marker], 'waiting', 'facts'))
        summary = self.repo.read('tmp/loop/iteration-1/content-change/content-change.json')
        self.assertEqual((summary['open_units'], summary['build_runs'], summary['build_status']),
                         ([marker], 1, 'waiting'))
        self.assertEqual((self.folder / 'build-rerun.txt').read_bytes(), output)
        self.assertEqual(self.build_state()['status'], 'waiting')
        self.assertEqual(self.calls, list(LATER_STEPS))
        review = (self.repo.root / 'tmp/loop/iteration-1/to-review.md').read_text(encoding='utf-8')
        self.assertIn('Step content-change: end of the wait', review)
        self.assertIn(marker, review)
        tasks = [line for line in self.repo.lines('tmp/loop/iteration-1/tasks.jsonl')
                 if line['task_id'].startswith('content-change.facts')]
        self.assertTrue(tasks)
        self.assertEqual({task['result'] for task in tasks}, {None})

    def test_end_wait_after_the_output_files_runs_the_build_one_time(self):
        code, _, err = self.call()
        self.assertEqual(code, 3, err)
        self.marker('facts')
        (self.folder / improve.END_WAIT_FILE).write_text('{}\n', encoding='utf-8')
        code, _, err = self.call()
        self.assertEqual(code, 0, err)
        summary = self.repo.read('tmp/loop/iteration-1/content-change/content-change.json')
        self.assertEqual((summary['build_runs'], summary['next_step'], summary['open_units']),
                         (2, 'checks', [str(self.build_out / 'agent-done' / 'checks.json')]))
        self.assertEqual(self.calls, list(LATER_STEPS))

    def test_build_wait_needs_the_status_complete(self):
        state_file = self.build_out / 'build-state.json'
        window = dict(output='/w/1.out.json', window_file='/w/1.json', start_page=1, end_page=2)
        cases = [
            (dict(status='complete'), None),
            (dict(status='waiting', next=dict(step='facts', marker='/m/facts.json')), ['/m/facts.json']),
            (dict(status='waiting', next=dict(step='pdf', inputs=dict(windows=[window]))), ['/w/1.out.json']),
            (dict(status='waiting', next=dict(step='pdf-recovery', marker='/m/r.json',
                                              inputs=dict(recoveries=[dict(output='/r/1.json')]))),
             ['/r/1.json', '/m/r.json']),
            (dict(finished=['init']), [str(state_file)]),
            ({}, [str(state_file)]),
        ]
        for state, files in cases:
            with self.subTest(state=state):
                self.assertEqual(improve.build_wait(state, state_file), files)


class BuilderTasksTest(test_improve.MeasureRepoTestCase):
    def setUp(self):
        super().setUp()
        for key, value in (('user.name', 'test'), ('user.email', 'test@example.org')):
            subprocess.run(['git', '-C', str(self.repo.root), 'config', key, value], check=True)
        self.folder = self.repo.root / 'tmp/loop/iteration-1/builder-change'

    deliver = test_improve.BuilderChangeTest.deliver

    def call(self):
        return self.repo.run(test_improve.FILES_TARGET, test_improve.SOURCE_INPUT,
                             steps=test_improve.builder_steps())

    def task(self):
        return [line for line in self.repo.lines('tmp/loop/iteration-1/tasks.jsonl')
                if line['task_id'] == 'builder-change.1'][0]

    def test_open_role_follows_the_files_of_the_agents(self):
        code, _, err = self.call()
        self.assertEqual(code, 3, err)
        brief, patch = self.folder / 'briefs' / '1.json', self.folder / 'changes' / '1.patch'
        review, change = self.folder / 'changes' / '1.review.md', self.folder / 'changes' / '1.json'
        self.assertEqual(json.loads(brief.read_text(encoding='utf-8'))['review_file'], str(review))
        task = self.task()
        started = task['started']
        self.assertEqual((task['role'], task['files'], task['outputs'], task['finding'], task['result']),
                         ('writer', [str(brief)], [str(patch)],
                          dict(check='tests.failure', item=test_improve.TEST_FAILURE), None))
        patch_text = test_improve.demo_patch('self.assertTrue(number)')
        patch.write_text(patch_text, encoding='utf-8')
        code, _, err = self.call()
        self.assertEqual(code, 3, err)
        self.assertEqual(self.repo.read('tmp/loop/state.json')['stopped_at']['step'], 'builder-change')
        task = self.task()
        self.assertEqual((task['role'], task['files'], task['outputs'], task['started']),
                         ('reviewer', [str(brief), str(patch)], [str(review)], started))
        review.write_text('No finding.\n', encoding='utf-8')
        code, _, err = self.call()
        self.assertEqual(code, 3, err)
        task = self.task()
        self.assertEqual((task['role'], task['files'], task['outputs']),
                         ('fixer', [str(brief), str(patch), str(review)], [str(patch), str(change)]))
        self.deliver(patch_text)
        code, _, err = self.call()
        self.assertEqual(code, 3, err)
        self.assertEqual(self.repo.read('tmp/loop/state.json')['stopped_at']['step'], 'measure-after')
        task = self.task()
        self.assertEqual((task['role'], task['files'], task['outputs'], task['result']),
                         (None, [], [], 'proposal'))


class OneOutFolderTest(test_improve.ImproveTestCase):
    def test_iteration_files_of_one_entry_share_one_out_folder(self):
        data = test_improve.fixture('iteration.json')
        self.assertEqual(len(data['iterations']), 1)
        calls = []
        for number in (1, 2, 3):
            run = self.repo.root / 'tmp' / 'loop' / f'run-{number}'
            run.mkdir(parents=True, exist_ok=True)
            (run / 'iteration.json').write_text(json.dumps(data), encoding='utf-8')
            steps = test_improve.recorder(calls, stop='content-change' if number == 2 else None)
            argv = self.repo.argv(iteration=f'tmp/loop/run-{number}/iteration.json')
            if number == 2:
                with self.assertRaises(test_improve.Interrupt):
                    test_improve.call(self.repo, argv, steps)
                code, _, err = test_improve.call(self.repo, argv, test_improve.recorder(calls))
            else:
                code, _, err = test_improve.call(self.repo, argv, steps)
            self.assertEqual(code, 0, err)
        self.assertEqual([step for iteration, step in calls if step == 'start'], ['start'] * 3)
        self.assertEqual(sorted({iteration for iteration, _ in calls}), [1, 2, 3])
        self.assertEqual([step for iteration, step in calls if iteration == 2],
                         list(improve.STEPS[:improve.STEPS.index('content-change') + 1])
                         + list(improve.STEPS[improve.STEPS.index('content-change'):]))
        state = self.state()
        self.assertEqual((state['first_iteration'], state['iteration'], state['complete']), (3, 3, True))
        self.assertEqual([run['first_iteration'] for run in state['earlier_runs']], [1, 2])


if __name__ == '__main__':
    unittest.main()
