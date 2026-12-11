"""Command kb/improve.py: iteration file, run configuration, output folder, state and resume (kb/IMPROVEMENT-LOOP.md)."""
import contextlib
import copy
import io
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'kb'))
import improve  # noqa: E402

FIXTURES = ROOT / 'tests' / 'fixtures' / 'improve'


class Interrupt(BaseException):
    """An interruption of the process inside a step: no Exception, so the command records no step."""


def fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding='utf-8'))


class Repo:
    """A temporary Git repository with the knowledge base folder of the fixture, the database with the kb_domain row
    demo-sub, and a .gitignore that ignores /tmp/ only."""

    def __init__(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        subprocess.run(['git', 'init', '-q', str(self.root)], check=True)
        (self.root / '.gitignore').write_text('/tmp/\n', encoding='utf-8')
        shutil.copytree(FIXTURES / 'kb', self.root / 'kb')
        with contextlib.closing(sqlite3.connect(self.root / 'kb' / 'demo.sqlite3')) as con:
            con.execute('CREATE TABLE kb_domain(domain_id TEXT PRIMARY KEY, label TEXT NOT NULL)')
            con.execute("INSERT INTO kb_domain VALUES ('demo-sub', 'Demo sub-domain')")
            con.commit()
        self.write('iteration.json', fixture('iteration.json'))
        self.write('run-config.json', fixture('run-config.json'))

    def write(self, name, value):
        path = self.root / name
        path.write_text(json.dumps(value), encoding='utf-8')
        return path

    def argv(self, out='tmp/loop', iteration='iteration.json', config='run-config.json', *extra):
        return ['--iteration', str(self.root / iteration), '--run-config', str(self.root / config),
                '--out', str(self.root / out), *extra]

    def close(self):
        self.temp.cleanup()


def recorder(calls, stop=None, fail=None):
    """Step functions of each step that append (iteration, step) to calls. The step stop raises Interrupt; the step
    fail raises ValueError."""
    def make(step):
        def function(context):
            calls.append((context['iteration'], step))
            if step == stop:
                raise Interrupt()
            if step == fail:
                raise ValueError(f'fixture failure of {step}')
            return {'file': f'{step}.json'}
        return function
    return {step: make(step) for step in improve.STEPS}


def call(repo, argv, steps):
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = improve.main(argv, root=repo.root, steps=steps, env={})
    return code, stdout.getvalue(), stderr.getvalue()


class ImproveTestCase(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.addCleanup(self.repo.close)
        self.data = fixture('iteration.json')
        self.config = fixture('run-config.json')

    def iteration_errors(self, change):
        data = copy.deepcopy(self.data)
        change(data)
        return improve.check_iteration_file(data, self.repo.root)

    def config_errors(self, change):
        config = copy.deepcopy(self.config)
        change(config)
        return improve.check_run_config(config)

    def state(self, out='tmp/loop'):
        return json.loads((self.repo.root / out / 'state.json').read_text(encoding='utf-8'))


class ValidFilesTest(ImproveTestCase):
    def test_valid_iteration_file_and_run_config(self):
        self.assertEqual(improve.check_iteration_file(self.data, self.repo.root), [])
        self.assertEqual(improve.check_run_config(self.config), [])

    def test_identifiers_of_the_knowledge_base_folder(self):
        kb = self.repo.root / 'kb'
        self.assertEqual(improve.source_ids(kb), {'S-1', 'S-2'})
        self.assertEqual(improve.question_ids(kb, self.repo.root), {'CQ-DM-01', 'CQ-DM-02'})
        self.assertEqual(improve.domain_ids(kb / 'demo.sqlite3'), {'demo-sub'})

    def test_target_files_tracked_paths(self):
        tracked = [{'kind': 'files', 'paths': ['kb/build.py', 'skills/knowledge-curation']}]
        self.assertEqual(improve.check_target('t', tracked, ROOT / 'kb', ROOT / 'kb', ROOT), [])
        untracked = [{'kind': 'files', 'paths': ['kb/no_such_module.py']}]
        errors = improve.check_target('t', untracked, ROOT / 'kb', ROOT / 'kb', ROOT)
        self.assertEqual(errors, ['t[0]: path kb/no_such_module.py is no tracked path'])


class RefusedKeysTest(ImproveTestCase):
    def assert_refused(self, errors, text):
        self.assertTrue(any(text in error for error in errors), f'{text!r} not in {errors}')

    def test_each_refused_key_of_the_iteration_file(self):
        def entry(data):
            return data['iterations'][0]

        def entry_set(key, value):
            return lambda data: entry(data).__setitem__(key, value)

        def entry_del(key):
            return lambda data: entry(data).pop(key)

        def input_set(index, value):
            return lambda data: entry(data)['input'].__setitem__(index, value)

        def target_set(index, value):
            return lambda data: entry(data)['target'].__setitem__(index, value)

        cases = [
            (lambda data: data.__setitem__('extra', 1), 'iteration file: key extra unknown'),
            (lambda data: data.__setitem__('iterations', []), 'iterations is no list of 1 to 3 entries'),
            (lambda data: data.__setitem__('iterations', data['iterations'] * 4),
             'iterations is no list of 1 to 3 entries'),
            (entry_set('extra', 1), 'iterations[0]: key extra unknown'),
            (entry_del('kb'), 'iterations[0]: key kb missing'),
            (entry_del('db'), 'iterations[0]: key db missing'),
            (entry_del('build_out'), 'iterations[0]: key build_out missing'),
            (entry_del('input'), 'iterations[0]: key input missing'),
            (entry_del('target'), 'iterations[0]: key target missing'),
            (entry_set('kb', 'kb/absent'), 'kb kb/absent is no folder'),
            (entry_set('db', 'kb/absent.sqlite3'), 'db kb/absent.sqlite3 is no file'),
            (entry_set('build_out', 7), 'build_out is no path text'),
            (entry_set('held_out', 'kb/absent.md'), 'held_out kb/absent.md is no file'),
            (entry_set('input', []), 'iterations[0].input: no non-empty list'),
            (input_set(0, {'kind': 'chapters', 'ids': ['S-1']}), 'kind chapters unknown'),
            (input_set(0, {'kind': 'sources', 'ids': ['S-1'], 'extra': 1}), 'input[0]: key extra unknown'),
            (input_set(0, {'kind': 'sources'}), 'input[0]: key ids missing'),
            (input_set(0, {'kind': 'sources', 'ids': ['S-9']}), 'source S-9 not in'),
            (input_set(1, {'kind': 'pages', 'id': 'S-9', 'pages': [1]}), 'source S-9 not in'),
            (input_set(1, {'kind': 'pages', 'id': 'S-2', 'pages': [[5, 3]]}), 'pages is no non-empty list'),
            (input_set(2, {'kind': 'terms', 'forms': []}), 'forms is no non-empty list of texts'),
            (input_set(3, {'kind': 'open_work', 'checks': ['closure']}), 'check closure is no check name'),
            (input_set(3, {'kind': 'open_work', 'checks': ['source.closure'], 'items': []}),
             'items is no non-empty list'),
            (input_set(4, {'kind': 'questions', 'ids': ['CQ-DM-99']}), 'competency question CQ-DM-99 not in'),
            (entry_set('target', []), 'iterations[0].target: no non-empty list'),
            (target_set(0, {'kind': 'area', 'names': ['x']}), 'kind area unknown'),
            (target_set(0, {'kind': 'domain', 'domain_id': 'other'}), 'domain other is no kb_domain row'),
            (target_set(0, {'kind': 'domain', 'domain_id': 'demo-domain'}), 'domain demo-domain is no kb_domain row'),
            (target_set(0, {'kind': 'domain'}), 'target[0]: key domain_id missing'),
            (target_set(1, {'kind': 'checks', 'names': ['closure']}), 'check closure is no check name'),
            (target_set(2, {'kind': 'questions', 'ids': ['CQ-DM-99']}), 'competency question CQ-DM-99 not in'),
            (target_set(0, {'kind': 'files', 'paths': ['kb/improve.py']}), 'path kb/improve.py is no tracked path'),
            (entry_set('generalization', {'targets': ['kb/sources.jsonl']}), 'generalization: key out missing'),
            (entry_set('generalization', {'targets': ['kb/sources.jsonl'], 'out': '../x'}),
             'out is no relative folder under DIR'),
            (entry_set('generalization', {'targets': ['kb/absent'], 'out': 'g'}), 'target kb/absent is no file'),
            (entry_set('generalization', {'targets': ['kb/sources.jsonl'], 'out': 'g', 'extra': 1}),
             'generalization: key extra unknown'),
        ]
        for change, text in cases:
            with self.subTest(text=text):
                self.assert_refused(self.iteration_errors(change), text)

    def test_each_refused_key_of_the_run_config(self):
        cases = [
            (lambda c: c.__setitem__('extra', 1), 'key extra unknown'),
            (lambda c: c.pop('difficulty_levels'), 'key difficulty_levels missing'),
            (lambda c: c.pop('agents_per_step'), 'key agents_per_step missing'),
            (lambda c: c.pop('findings_per_iteration'), 'key findings_per_iteration missing'),
            (lambda c: c.__setitem__('difficulty_levels', {}), 'difficulty_levels is no non-empty JSON object'),
            (lambda c: c['difficulty_levels'].__setitem__('5', {'agent': 'x'}), 'difficulty_levels key 5'),
            (lambda c: c['difficulty_levels'].__setitem__('3', {}), 'difficulty_levels 3 is no non-empty'),
            (lambda c: c['agents_per_step'].__setitem__('cleanup', 1), 'agents_per_step key cleanup is no step'),
            (lambda c: c['agents_per_step'].__setitem__('content-change', 0),
             'agents_per_step content-change is no positive integer'),
            (lambda c: c.__setitem__('findings_per_iteration', 0), 'findings_per_iteration is no positive integer'),
            (lambda c: c.__setitem__('findings_per_iteration', True),
             'findings_per_iteration is no positive integer'),
        ]
        for change, text in cases:
            with self.subTest(text=text):
                self.assert_refused(self.config_errors(change), text)

    def test_out_dir_refusals(self):
        root = self.repo.root
        self.assertEqual(improve.out_dir(root, 'tmp/loop'), root / 'tmp' / 'loop')
        for value, text in [('docs/loop', 'outside tmp/ and _local/'), ('tmp', 'outside tmp/ and _local/'),
                            ('_local/loop', 'Git does not ignore the folder'),
                            (str(root.parent / 'loop'), 'outside the repository')]:
            with self.subTest(value=value):
                with self.assertRaises(improve.Refusal) as caught:
                    improve.out_dir(root, value)
                self.assertIn(text, str(caught.exception))

    def test_main_refusal_writes_refusals_and_no_state(self):
        data = copy.deepcopy(self.data)
        data['iterations'][0]['input'] = [{'kind': 'sources', 'ids': ['S-9']}]
        self.repo.write('bad.json', data)
        code, out, err = call(self.repo, self.repo.argv(iteration='bad.json'), recorder([]))
        self.assertEqual(code, 2)
        self.assertIn('source S-9 not in', err)
        refusals = json.loads((self.repo.root / 'tmp/loop/refusals.json').read_text(encoding='utf-8'))
        self.assertEqual(len(refusals['refusals']), 1)
        self.assertFalse((self.repo.root / 'tmp/loop/state.json').exists())

    def test_malformed_files_refused(self):
        kb = self.repo.root / 'kb'
        cases = [
            (kb / 'sources.jsonl', '{"id": "S-1",\n', 'sources file', ':1: no JSON'),
            (kb / 'checks.json', '{"cq": ', 'checks file', ':1: no JSON'),
            (kb / 'checks.json', '[1]', 'checks file', 'no JSON object'),
        ]
        for path, text, what, detail in cases:
            with self.subTest(path=path.name, text=text):
                saved = path.read_text(encoding='utf-8')
                path.write_text(text, encoding='utf-8')
                try:
                    errors = improve.check_iteration_file(self.data, self.repo.root)
                finally:
                    path.write_text(saved, encoding='utf-8')
                self.assert_refused(errors, f'{what} {path}')
                self.assert_refused(errors, detail)

    def test_database_without_kb_domain_refused(self):
        with contextlib.closing(sqlite3.connect(self.repo.root / 'kb' / 'demo.sqlite3')) as con:
            con.execute('DROP TABLE kb_domain')
            con.commit()
        errors = improve.check_iteration_file(self.data, self.repo.root)
        self.assert_refused(errors, 'no readable table kb_domain')

    def test_malformed_state_and_env_refused(self):
        state = self.repo.root / 'tmp/loop/state.json'
        state.parent.mkdir(parents=True)
        for text, detail in [('{"options": ', ':1: no JSON'), ('{"finished": []}', 'no JSON object with the keys')]:
            with self.subTest(text=text):
                state.write_text(text, encoding='utf-8')
                code, out, err = call(self.repo, self.repo.argv(), recorder([]))
                self.assertEqual(code, 2)
                self.assertIn(f'state file {state}', err)
                self.assertIn(detail, err)
                refusals = json.loads((state.parent / 'refusals.json').read_text(encoding='utf-8'))['refusals']
                self.assert_refused(refusals, detail)
        env = self.repo.root / '.env'
        env.write_text('APPLY_CHANGES\n', encoding='utf-8')
        with self.assertRaises(improve.Refusal) as caught:
            improve.env_pairs(env)
        self.assertIn(f'{env}:1: the line holds no pair KEY=VALUE', str(caught.exception))

    def test_valid_call_after_refused_call_empties_refusals(self):
        data = copy.deepcopy(self.data)
        data['iterations'][0]['input'] = [{'kind': 'sources', 'ids': ['S-9']}]
        self.repo.write('bad.json', data)
        code, _, _ = call(self.repo, self.repo.argv(iteration='bad.json'), recorder([]))
        self.assertEqual(code, 2)
        code, _, _ = call(self.repo, self.repo.argv(), recorder([]))
        self.assertEqual(code, 0)
        refusals = json.loads((self.repo.root / 'tmp/loop/refusals.json').read_text(encoding='utf-8'))
        self.assertEqual(refusals['refusals'], [])

    def test_main_refuses_out_dir_without_writing(self):
        code, out, err = call(self.repo, self.repo.argv(out='_local/loop'), recorder([]))
        self.assertEqual(code, 2)
        self.assertIn('Git does not ignore the folder', err)
        self.assertFalse((self.repo.root / '_local').exists())

    def test_options_have_no_default(self):
        for drop in ('--iteration', '--run-config', '--out'):
            argv = self.repo.argv()
            index = argv.index(drop)
            del argv[index:index + 2]
            with self.subTest(drop=drop), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as caught:
                    improve.main(argv, root=self.repo.root, steps=recorder([]), env={})
                self.assertEqual(caught.exception.code, 2)


class SettingsAndCountsTest(ImproveTestCase):
    def test_apply_changes_value(self):
        self.assertTrue(improve.apply_changes_value(True, {'APPLY_CHANGES': 'false'}))
        self.assertTrue(improve.apply_changes_value(False, {'APPLY_CHANGES': 'true'}))
        self.assertFalse(improve.apply_changes_value(False, {'APPLY_CHANGES': 'false'}))
        self.assertFalse(improve.apply_changes_value(False, {}))
        with self.assertRaises(improve.Refusal):
            improve.apply_changes_value(False, {'APPLY_CHANGES': 'yes'})

    def test_apply_changes_option_in_state(self):
        call(self.repo, self.repo.argv('tmp/loop', 'iteration.json', 'run-config.json', '--apply-changes'),
             recorder([]))
        self.assertIs(self.state()['options']['apply_changes'], True)

    def test_print_of_maximum_agent_count_and_round_count(self):
        self.assertEqual(improve.max_counts(2, self.config),
                         dict(agents=30, rounds=3, iterations=2, agents_per_round=5))
        code, out, err = call(self.repo, self.repo.argv(), recorder([]))
        self.assertEqual(code, 0)
        self.assertIn('maximum agent count: 15 (1 iterations x 5 agents per round x 3 rounds)', out)
        self.assertIn('round count: 3 per step', out)


class StateAndResumeTest(ImproveTestCase):
    def test_full_run_writes_state_of_each_step(self):
        calls = []
        code, out, err = call(self.repo, self.repo.argv(), recorder(calls))
        self.assertEqual(code, 0)
        self.assertEqual(calls, [(1, step) for step in improve.STEPS])
        state = self.state()
        self.assertTrue(state['complete'])
        self.assertEqual([(r['step'], r['status']) for r in state['finished']],
                         [(step, 'done') for step in improve.STEPS])
        self.assertEqual(state['finished'][0]['outputs'], {'file': 'start.json'})
        for step in improve.STEPS:
            self.assertTrue((self.repo.root / 'tmp/loop/iteration-1' / step).is_dir())

    def test_resume_after_each_step(self):
        for index, step in enumerate(improve.STEPS):
            with self.subTest(step=step):
                out = f'tmp/resume-{index}'
                first = []
                with self.assertRaises(Interrupt):
                    call(self.repo, self.repo.argv(out), recorder(first, stop=step))
                self.assertEqual(first, [(1, name) for name in improve.STEPS[:index + 1]])
                self.assertEqual([r['step'] for r in self.state(out)['finished']], list(improve.STEPS[:index]))
                second = []
                code, _, _ = call(self.repo, self.repo.argv(out), recorder(second))
                self.assertEqual(code, 0)
                self.assertEqual(second, [(1, name) for name in improve.STEPS[index:]])
                self.assertEqual([r['step'] for r in self.state(out)['finished']], list(improve.STEPS))

    def test_failed_step_stops_no_other_step(self):
        calls = []
        code, _, _ = call(self.repo, self.repo.argv(), recorder(calls, fail='measure'))
        self.assertEqual(code, 0)
        status = {r['step']: r['status'] for r in self.state()['finished']}
        self.assertEqual(status, {'start': 'done', 'measure': 'failed', 'findings': 'not done', 'select': 'not done',
                                  'builder-change': 'not done', 'content-change': 'not done',
                                  'measure-after': 'done', 'close': 'not done', 'report': 'done'})
        review = (self.repo.root / 'tmp/loop/iteration-1/to-review.md').read_text(encoding='utf-8')
        self.assertIn('### Step measure: failure', review)
        self.assertIn('fixture failure of measure', review)
        again = []
        call(self.repo, self.repo.argv(), recorder(again))
        self.assertEqual(again, [])

    def test_step_without_code_stops_and_resumes(self):
        steps = recorder([])
        del steps['findings']
        code, _, err = call(self.repo, self.repo.argv(), steps)
        self.assertEqual(code, 3)
        self.assertIn('step findings has no code', err)
        self.assertEqual(self.state()['stopped_at'], {'iteration': 1, 'step': 'findings'})
        calls = []
        code, _, _ = call(self.repo, self.repo.argv(), recorder(calls))
        self.assertEqual(code, 0)
        self.assertEqual(calls, [(1, name) for name in improve.STEPS[2:]])
        self.assertNotIn('stopped_at', self.state())

    def test_two_iterations_write_two_folders(self):
        data = copy.deepcopy(self.data)
        data['iterations'] = data['iterations'] * 2
        self.repo.write('two.json', data)
        calls = []
        code, _, _ = call(self.repo, self.repo.argv(iteration='two.json'), recorder(calls))
        self.assertEqual(code, 0)
        self.assertEqual(calls, [(n, step) for n in (1, 2) for step in improve.STEPS])
        self.assertTrue((self.repo.root / 'tmp/loop/iteration-2/report').is_dir())

    def test_other_options_with_unfinished_run_refused(self):
        with self.assertRaises(Interrupt):
            call(self.repo, self.repo.argv(), recorder([], stop='select'))
        config = copy.deepcopy(self.config)
        config['findings_per_iteration'] = 2
        self.repo.write('other-config.json', config)
        code, _, err = call(self.repo, self.repo.argv(config='other-config.json'), recorder([]))
        self.assertEqual(code, 2)
        self.assertIn('unfinished run with other options', err)

    def test_other_options_after_finished_run_start_next_iteration(self):
        call(self.repo, self.repo.argv(), recorder([]))
        config = copy.deepcopy(self.config)
        config['findings_per_iteration'] = 2
        self.repo.write('other-config.json', config)
        calls = []
        code, _, _ = call(self.repo, self.repo.argv(config='other-config.json'), recorder(calls))
        self.assertEqual(code, 0)
        self.assertEqual(calls, [(2, step) for step in improve.STEPS])
        state = self.state()
        self.assertEqual(state['first_iteration'], 2)
        self.assertEqual(len(state['earlier_runs']), 1)
        self.assertEqual(state['earlier_runs'][0]['last_iteration'], 1)


if __name__ == '__main__':
    unittest.main()
