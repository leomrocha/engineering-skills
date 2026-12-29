"""Command kb/improve.py: iteration file, run configuration, output folder, state and resume (kb/IMPROVEMENT-LOOP.md)."""
import contextlib
import copy
import difflib
import fcntl
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
import unittest.mock
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'kb'))
import improve  # noqa: E402
import settings  # noqa: E402

FIXTURES = ROOT / 'tests' / 'fixtures' / 'improve'


class Interrupt(BaseException):
    """An interruption of the process inside a step: no Exception, so the command records no step."""


def add_line(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps(record) + '\n')


def fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding='utf-8'))


class Repo:
    """A temporary Git repository with the knowledge base folder of the fixture, the database with the kb_domain row
    demo-sub, and a .gitignore that ignores /tmp/ and the held-out file /kb/held-out.sql."""

    def __init__(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        subprocess.run(['git', 'init', '-q', str(self.root)], check=True)
        (self.root / '.gitignore').write_text('/tmp/\n/kb/held-out.sql\n', encoding='utf-8')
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

    def test_a_run_names_the_store_that_the_database_file_does_not_hold(self):
        plain = call(self.repo, self.repo.argv(), recorder([]))
        marker = dict(format='engineering-skills-writer', version=1, collection='demo', writer='postgresql', generation=1, state='done')
        (self.repo.root / 'kb/demo.sqlite3.writer.json').write_text(json.dumps(marker), encoding='utf-8')
        code, output, error = call(self.repo, self.repo.argv('tmp/second'), recorder([]))
        line, *rest = error.splitlines(keepends=True)
        self.assertEqual((json.loads(line)['not_read'], json.loads(line)['collection']), ('postgresql', 'demo'))
        self.assertEqual((code, ''.join(rest)), (plain[0], plain[2]))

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


DEMO_CQ = """-- CQ: CQ-DM-01
-- expect: [[1]]
SELECT 1

-- CQ: CQ-DM-02
-- expect: [[5]]
SELECT count(*) FROM kb_entity WHERE entity_id LIKE 'ex:%'
"""
DEMO_QUESTIONS = """| ID | Level | Question |
|---|---|---|
| CQ-DM-01 | L1 | Which question passes? |
| CQ-DM-02 | L1 | How many demo entities does the knowledge base hold? |
"""
HELD_OUT_CQ = """-- CQ: CQ-HO-01
-- expect: [[1]]
SELECT 1

-- CQ: CQ-HO-02
-- expect: [[2]]
SELECT 1
"""
DEMO_TESTS = """import unittest


class DemoTest(unittest.TestCase):
    def test_passes(self):
        self.assertTrue(True)

    def test_fails(self):
        for number in (1, 2):
            with self.subTest(number=number):
                self.assertEqual(number, 0)
"""
DECISION_ITEM = ['gamma', 'en', 'doc:S-2', 'keep']


class MeasureRepo:
    """A temporary Git repository with one commit: kb/checks.json (copy of the generic file of the repository), the
    knowledge base folder kb/demo (checks.json, sources.jsonl, questions, competency queries, held-out questions and
    the database demo.sqlite3 with known defects), a test module tests/test_demo.py with one failing test, and the
    build folder _local/build with build-state.json and one open_work entry. Git ignores /tmp/, /_local/ and the
    held-out file /kb/demo/held-out.sql.

    Records: domains demo, demo-sub (below demo) and other; documents doc:S-1 and doc:S-2 with one passage each;
    entity ex:Alpha (meaning in demo-sub, passage of S-1, form alpha), ex:Beta (meaning in other, passage of S-2, form
    beta), ex:Gamma (meaning in demo, passage of S-2, form gamma) and ex:Delta (no meaning).

    pages true: the passage of S-1 has the locator '#/texts/1 p.1', a second passage psg:S-1:0002 of S-1 has the locator
    '#/texts/2 p.3', and the meaning of ex:Gamma cites psg:S-1:0002."""

    def __init__(self, pages=False):
        self.pages = pages
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.kb = self.root / 'kb' / 'demo'
        self.db = self.kb / 'demo.sqlite3'
        subprocess.run(['git', 'init', '-q', str(self.root)], check=True)
        (self.root / '.gitignore').write_text('/tmp/\n/_local/\n/kb/demo/held-out.sql\n', encoding='utf-8')
        self.kb.mkdir(parents=True)
        shutil.copyfile(ROOT / 'kb' / 'checks.json', self.root / 'kb' / 'checks.json')
        (self.kb / 'questions.md').write_text(DEMO_QUESTIONS, encoding='utf-8')
        (self.kb / 'cq.sql').write_text(DEMO_CQ, encoding='utf-8')
        (self.kb / 'held-out.sql').write_text(HELD_OUT_CQ, encoding='utf-8')
        (self.kb / 'checks.json').write_text(json.dumps(dict(
            as_of='2026-12-01', declaration=[], upper=[], cq=dict(questions=str(self.kb / 'questions.md')))),
            encoding='utf-8')
        (self.kb / 'sources.jsonl').write_text(
            '{"id": "S-1", "path": "s1.html"}\n{"id": "S-2", "path": "s2.html"}\n', encoding='utf-8')
        (self.root / 'tests').mkdir()
        (self.root / 'tests' / 'test_demo.py').write_text(DEMO_TESTS, encoding='utf-8')
        self.make_db()
        build_out = self.root / '_local' / 'build'
        build_out.mkdir(parents=True)
        (build_out / 'build-state.json').write_text(json.dumps(dict(
            cq_file=str(self.kb / 'cq.sql'), cq_expect=None,
            open_work=[dict(step='decision-review', check='closure.decision_without_review', item=DECISION_ITEM,
                            row=DECISION_ITEM + ['reason'], file='x.json', reason='r', passages=[])])),
            encoding='utf-8')
        git = ['git', '-C', str(self.root), '-c', 'user.name=test', '-c', 'user.email=test@example.org']
        subprocess.run(git + ['add', '-A'], check=True)
        subprocess.run(git + ['commit', '-q', '-m', 'fixture'], check=True)
        self.head = subprocess.run(git + ['rev-parse', 'HEAD'], check=True, capture_output=True,
                                   text=True).stdout.strip()

    def make_db(self):
        with contextlib.closing(improve.ontology.open_db(self.db, 'init')) as db:
            with db:
                for source in ('S-1', 'S-2'):
                    db.execute('INSERT INTO source_document(document_id,issuer,title) VALUES (?,?,?)',
                               (f'doc:{source}', 'Demo', f'Source {source}'))
                    db.execute('INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) '
                               'VALUES (?,?,?,?,?)', (f'ed:{source}', f'doc:{source}', '1', 'guide', 'https://x'))
                    db.execute('INSERT INTO document_section(section_id,edition_id,locator) VALUES (?,?,?)',
                               (f'sec:{source}', f'ed:{source}', 'whole document'))
            passages = [dict(passage_id='psg:S-1:0001', section_id='sec:S-1', locator='#/texts/1'),
                        dict(passage_id='psg:S-2:0001', section_id='sec:S-2', locator='#/texts/1')]
            gamma = 'psg:S-2:0001'
            if self.pages:
                passages[0]['locator'] = '#/texts/1 p.1'
                passages.append(dict(passage_id='psg:S-1:0002', section_id='sec:S-1', locator='#/texts/2 p.3'))
                gamma = 'psg:S-1:0002'
            improve.ontology.load(db, dict(
                passages=passages,
                domains=[dict(domain_id='demo', label='Demo'),
                         dict(domain_id='demo-sub', label='Demo sub-domain', parent_domain_id='demo'),
                         dict(domain_id='other', label='Other')],
                entities=[dict(entity_id=f'ex:{name}', kind='class') for name in ('Alpha', 'Beta', 'Gamma', 'Delta')],
                meanings=[dict(meaning_id='mA', entity_id='ex:Alpha', domain_id='demo-sub', authority='domain_passage',
                               definition='An alpha thing.', passage_id='psg:S-1:0001'),
                          dict(meaning_id='mB', entity_id='ex:Beta', domain_id='other', authority='domain_passage',
                               definition='A beta thing.', passage_id='psg:S-2:0001'),
                          dict(meaning_id='mG', entity_id='ex:Gamma', domain_id='demo', authority='domain_passage',
                               definition='A gamma thing.', passage_id=gamma)],
                forms=[dict(meaning_id='mA', written_form='alpha', language='en', form_type='canonical'),
                       dict(meaning_id='mB', written_form='beta', language='en', form_type='canonical'),
                       dict(meaning_id='mG', written_form='gamma', language='en', form_type='canonical')]))

    def iteration(self, target, inputs=None, **extra):
        entry = dict(kb='kb/demo', db='kb/demo/demo.sqlite3', build_out='_local/build',
                     input=inputs or [{'kind': 'sources', 'ids': ['S-1', 'S-2']}], target=target, **extra)
        path = self.root / 'tmp' / 'iteration.json'
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(dict(iterations=[entry])), encoding='utf-8')
        return path

    def run(self, target, inputs=None, config=None, out='tmp/loop', steps=None, options=(), sandboxed=False,
            **extra):
        """Run the steps of steps, default the steps of improve.STEP_FUNCTIONS, with the command options options, and without
        the test sandbox for sandboxed false: a sandbox cannot start inside the sandbox of a loop trial.
        Result: the exit code, the output and the error output of main (exit code 3: the run stops before a step
        without code or before the end of a step that waits for the files of its agents)."""
        iteration = self.iteration(target, inputs, **extra)
        run_config = self.root / 'tmp' / 'run-config.json'
        run_config.write_text(json.dumps(config or fixture('run-config.json')), encoding='utf-8')
        argv = ['--iteration', str(iteration), '--run-config', str(run_config), '--out', str(self.root / out),
                *options, *([] if improve.NO_SANDBOX in options or sandboxed else [improve.NO_SANDBOX])]
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = improve.main(argv, root=self.root, steps=dict(improve.STEP_FUNCTIONS) if steps is None else steps,
                                env={})
        return code, stdout.getvalue(), stderr.getvalue()

    def read(self, path):
        return json.loads((self.root / path).read_text(encoding='utf-8'))

    def lines(self, path):
        return [json.loads(line) for line in (self.root / path).read_text(encoding='utf-8').splitlines()]

    def close(self):
        self.temp.cleanup()


def digests(folder):
    """The SHA-256 of each file below folder, by relative path."""
    return {str(path.relative_to(folder)): improve.sha256(path) for path in sorted(Path(folder).rglob('*'))
            if path.is_file()}


def with_noop_steps():
    """improve.STEP_FUNCTIONS with a step function that returns no output for each step without code."""
    steps = dict(improve.STEP_FUNCTIONS)
    for step in improve.STEPS:
        steps.setdefault(step, lambda context: {})
    return steps


FIXTURE_TARGET = [{'kind': 'domain', 'domain_id': 'demo'}, {'kind': 'checks', 'names': ['source.closure']},
                  {'kind': 'questions', 'ids': ['CQ-DM-02']}, {'kind': 'files', 'paths': ['tests/test_demo.py']}]
FIXTURE_INPUT = [{'kind': 'sources', 'ids': ['S-1']}, {'kind': 'terms', 'forms': ['Gamma']},
                 {'kind': 'questions', 'ids': ['CQ-DM-02']}]
TEST_FAILURE = 'test_demo.DemoTest.test_fails'


class MeasureRepoTestCase(unittest.TestCase):
    def setUp(self):
        self.repo = MeasureRepo()
        self.addCleanup(self.repo.close)

    def status(self, out='tmp/loop'):
        return {(r['iteration'], r['step']): r['status'] for r in self.repo.read(f'{out}/state.json')['finished']}


class StartStepTest(MeasureRepoTestCase):
    def test_start_freezes_checks_tags_head_and_writes_iteration_line(self):
        code, _, err = self.repo.run(FIXTURE_TARGET, steps={'start': improve.step_start})
        self.assertEqual(code, 3, err)
        start = self.repo.root / 'tmp/loop/iteration-1/start'
        self.assertEqual((start / 'generic-checks.json').read_bytes(),
                         (self.repo.root / 'kb' / 'checks.json').read_bytes())
        self.assertEqual((start / 'kb-checks.json').read_bytes(), (self.repo.kb / 'checks.json').read_bytes())
        tag = subprocess.run(['git', '-C', str(self.repo.root), 'rev-parse', 'iteration/demo-1^{commit}'],
                             capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(tag, self.repo.head)
        lines = self.repo.lines('tmp/loop/iterations.jsonl')
        self.assertEqual(len(lines), 1)
        self.assertEqual({key: lines[0][key] for key in ('iteration', 'kb', 'tag', 'commit', 'end')},
                         dict(iteration=1, kb='kb/demo', tag='iteration/demo-1', commit=self.repo.head, end=None))
        self.assertEqual(json.loads(lines[0]['input']), [{'kind': 'sources', 'ids': ['S-1', 'S-2']}])
        self.assertEqual(json.loads(lines[0]['target']), FIXTURE_TARGET)

    def test_start_again_keeps_one_tag_and_one_line(self):
        self.repo.run(FIXTURE_TARGET, steps={'start': improve.step_start})
        entry = json.loads((self.repo.root / 'tmp/iteration.json').read_text(encoding='utf-8'))['iterations'][0]
        folder = self.repo.root / 'tmp/loop/iteration-1/start'
        context = dict(root=self.repo.root, out=self.repo.root / 'tmp/loop', iteration=1, entry=entry,
                       run_config=fixture('run-config.json'), kb_name='demo', step='start', folder=folder, outputs={})
        outputs = improve.step_start(context)
        self.assertEqual((outputs['tag'], outputs['commit']), ('iteration/demo-1', self.repo.head))
        self.assertEqual(len(self.repo.lines('tmp/loop/iterations.jsonl')), 1)
        tags = subprocess.run(['git', '-C', str(self.repo.root), 'tag', '--list', 'iteration/*'], capture_output=True,
                              text=True, check=True).stdout.split()
        self.assertEqual(tags, ['iteration/demo-1'])

    def test_start_refuses_a_task_kind_without_difficulty_level(self):
        config = fixture('run-config.json')
        del config['difficulty_levels']['2']
        code, _, err = self.repo.run(FIXTURE_TARGET, config=config)
        self.assertEqual(code, 0, err)
        status = self.status()
        self.assertEqual([status[(1, step)] for step in ('start', 'measure', 'findings', 'select')],
                         ['failed', 'not done', 'not done', 'not done'])
        review = (self.repo.root / 'tmp/loop/iteration-1/to-review.md').read_text(encoding='utf-8')
        self.assertIn('difficulty_levels holds no entry 2 for the task kind content-change', review)
        self.assertFalse((self.repo.root / 'tmp/loop/iterations.jsonl').exists())


    def test_tag_of_earlier_run_on_other_commit_refused(self):
        git = ['git', '-C', str(self.repo.root), '-c', 'user.name=test', '-c', 'user.email=test@example.org']
        subprocess.run(git + ['tag', 'iteration/demo-1', self.repo.head], check=True)
        (self.repo.root / 'second.txt').write_text('second\n', encoding='utf-8')
        subprocess.run(git + ['add', 'second.txt'], check=True)
        subprocess.run(git + ['commit', '-q', '-m', 'second'], check=True)
        head = subprocess.run(git + ['rev-parse', 'HEAD'], check=True, capture_output=True, text=True).stdout.strip()
        code, out, err = self.repo.run(FIXTURE_TARGET, steps={'start': improve.step_start})
        self.assertEqual(code, 2, err)
        text = (f'tag iteration/demo-1 exists on commit {self.repo.head}; HEAD is commit {head}: an earlier run in an '
                f'output folder other than {self.repo.root / "tmp/loop"} holds iteration 1')
        self.assertIn(text, err)
        self.assertEqual(out, '')
        self.assertIn(text, self.repo.read('tmp/loop/refusals.json')['refusals'][0])
        self.assertFalse((self.repo.root / 'tmp/loop/state.json').exists())
        self.assertFalse((self.repo.root / 'tmp/loop/iterations.jsonl').exists())
        tag = subprocess.run(git + ['rev-parse', 'iteration/demo-1^{commit}'], check=True, capture_output=True,
                             text=True).stdout.strip()
        self.assertEqual(tag, self.repo.head)

    def test_resume_keeps_the_tag_of_its_own_start_on_an_earlier_commit(self):
        code, _, err = self.repo.run(FIXTURE_TARGET, steps={'start': improve.step_start})
        self.assertEqual(code, 3, err)
        git = ['git', '-C', str(self.repo.root), '-c', 'user.name=test', '-c', 'user.email=test@example.org']
        (self.repo.root / 'second.txt').write_text('second\n', encoding='utf-8')
        subprocess.run(git + ['add', 'second.txt'], check=True)
        subprocess.run(git + ['commit', '-q', '-m', 'second'], check=True)
        steps = {'start': improve.step_start, 'measure': lambda context: {}}
        code, _, err = self.repo.run(FIXTURE_TARGET, steps=steps)
        self.assertEqual(code, 3, err)
        self.assertEqual((self.status()[(1, 'start')], self.status()[(1, 'measure')]), ('done', 'done'))


class RootOptionTest(MeasureRepoTestCase):
    """The option --root runs the loop in the repository of a user, from another working folder."""

    def call(self, *arguments, cwd=None):
        return subprocess.run([sys.executable, '-B', str(ROOT / 'kb/improve.py'), *map(str, arguments)], cwd=cwd or self.repo.root.parent,
                              capture_output=True, text=True, timeout=300)

    def prepare(self):
        """The repository without the generic checks file and without tests: the state of a project of a user."""
        git = ['git', '-C', str(self.repo.root), '-c', 'user.name=test', '-c', 'user.email=test@example.org']
        subprocess.run(git + ['rm', '-rq', 'kb/checks.json', 'tests'], check=True)
        subprocess.run(git + ['commit', '-qm', 'user project'], check=True)
        entry = dict(kb='kb/demo', db='kb/demo/demo.sqlite3', build_out='_local/build', input=CLOSE_INPUT, target=FIXTURE_TARGET[:3])
        (self.repo.root / '_local/i.json').write_text(json.dumps(dict(iterations=[entry])), encoding='utf-8')
        (self.repo.root / '_local/c.json').write_text(json.dumps(dict(fixture('run-config.json'), iteration_tests='kb')), encoding='utf-8')

    def test_one_iteration_uses_the_generic_checks_of_the_program(self):
        self.prepare()
        done = self.call('--root', self.repo.root, '--iteration', '_local/i.json', '--run-config', '_local/c.json', '--out', '_local/loop')
        self.assertIn(done.returncode, (0, 3), done.stderr)
        status = self.status('_local/loop')
        self.assertEqual([status[1, step] for step in ('start', 'measure', 'findings', 'select')], ['done'] * 4)
        start = self.repo.root / '_local/loop/iteration-1/start'
        self.assertEqual((start / 'generic-checks.json').read_bytes(), (ROOT / 'kb/checks.json').read_bytes())
        self.assertEqual((start / 'kb-checks.json').read_bytes(), (self.repo.kb / 'checks.json').read_bytes())

    def test_each_subcommand_takes_the_root(self):
        self.prepare()
        (self.repo.root / '_local/f.jsonl').write_text(json.dumps(dict(
            kb='kb/demo', check='tests.failure', item=['a'], cause='content', target='demo', status='not fixed')) + '\n', encoding='utf-8')
        done = self.call(f'--root={self.repo.root}', 'evidence', '--check', 'tests.failure', '--findings', '_local/f.jsonl')
        self.assertEqual((done.returncode, json.loads(done.stdout)['lines']), (0, 1), done.stderr)
        for arguments, text in ((('round', '--round-file', '_local/none', '--run-config', '_local/c.json', '--out', '_local/r'), 'round file _local/none: no file'),
                                (('round-check', '--round-file', '_local/none', '--out', '_local/r'), 'round file _local/none: no file'),
                                (('apply', '--proposal', '_local/loop/iteration-1/builder-change/proposals/none.json'), 'none.json'),
                                (('--iteration', '_local/i.json', '--run-config', '_local/c.json', '--out', 'src/loop'), 'outside tmp/ and _local/')):
            done = self.call('--root', self.repo.root, *arguments)
            self.assertEqual(done.returncode, 2, done.stderr)
            self.assertIn(text, done.stderr)

    def test_a_second_call_on_one_output_folder_gets_a_refusal_and_changes_nothing(self):
        self.prepare()
        loop = self.repo.root / '_local/loop'
        loop.mkdir()
        call = ('--root', self.repo.root, '--iteration', '_local/i.json', '--run-config', '_local/c.json', '--out')
        (self.repo.root / '_local/none.json').write_text('{}', encoding='utf-8')
        other = ('--root', self.repo.root, '--iteration', '_local/none.json', '--run-config', '_local/c.json', '--out')
        with (loop / 'improve.lock').open('a') as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            before = digests(loop)
            done = self.call(*call, '_local/loop')
            self.assertEqual((done.returncode, digests(loop)), (2, before), done.stderr)
            self.assertIn(f'--out {loop}: another command of kb/improve.py works in this folder', done.stderr)
            # A call with another folder goes on to the check of its own files.
            self.assertIn('iterations', self.call(*other, '_local/second').stderr)
        done = self.call(*call, '_local/loop')
        self.assertIn(done.returncode, (0, 3), done.stderr)

    def test_a_folder_that_is_no_repository_gets_a_refusal(self):
        for value, text in (('absent', 'no folder'), ('', 'no folder'), (self.repo.kb, 'not the root of a Git repository')):
            done = self.call('--root', value, 'evidence')
            self.assertEqual(done.returncode, 2)
            self.assertIn(text, done.stderr)

    def test_the_env_files_of_the_root_give_apply_changes(self):
        (self.repo.root / '.env').write_text('APPLY_CHANGES=true\n', encoding='utf-8')
        self.assertEqual(improve.env_pairs(None, self.repo.root), {'APPLY_CHANGES': 'true'})
        (self.repo.root / '.env.local').write_text('APPLY_CHANGES=false\n', encoding='utf-8')
        self.assertEqual(improve.env_pairs(None, self.repo.root), {'APPLY_CHANGES': 'false'})
        self.assertEqual(improve.env_pairs(None, ROOT), improve.env_pairs(None))


class MeasureStepTest(MeasureRepoTestCase):
    def test_measure_uses_frozen_checks_and_writes_nothing_into_database_or_build_folder(self):
        database, build_out = improve.sha256(self.repo.db), digests(self.repo.root / '_local' / 'build')
        code, _, _ = self.repo.run(FIXTURE_TARGET, steps={'start': improve.step_start}, held_out='kb/demo/held-out.sql')
        self.assertEqual(code, 3)
        checks = json.loads((self.repo.kb / 'checks.json').read_text(encoding='utf-8'))
        checks['upper'] = ['ex:Nothing']
        (self.repo.kb / 'checks.json').write_text(json.dumps(checks), encoding='utf-8')
        code, _, err = self.repo.run(FIXTURE_TARGET, held_out='kb/demo/held-out.sql')
        self.assertEqual(code, 3, err)
        self.assertEqual(self.status()[(1, 'measure')], 'done')
        measures = self.repo.read('tmp/loop/iteration-1/measure/measures.json')
        self.assertEqual(measures['errors'], {})
        self.assertEqual(measures['competency_queries']['source.cq'],
                         dict(status='FAIL', level='L1', blocks=2, by_status={'PASS': 1, 'FAIL': 1}, not_passed=1,
                              no_level=0, without_block=0))
        self.assertEqual(measures['gate']['checks']['source.closure']['defects']['entity_without_definition'], 1)
        self.assertNotIn('class_outside_upper', measures['gate']['checks']['source.structure']['defects'])
        self.assertNotIn('open_work.structure', measures['gate']['checks'])
        self.assertEqual(measures['gate']['checks']['source.quote_check']['defects'], 'unavailable')
        self.assertEqual(measures['held_out'], dict(blocks=2, by_status={'PASS': 1, 'FAIL': 1}, not_passed=1))
        tests = measures['tests']
        self.assertEqual((tests['ran'], tests['failures'], tests['errors']), (2, 2, 0))
        self.assertEqual(tests['failed'], [['failure', TEST_FAILURE], ['failure', TEST_FAILURE]])
        self.assertEqual(measures['build_open_work']['count'], 1)
        gate = self.repo.read('tmp/loop/iteration-1/measure/gate.json')
        self.assertEqual(gate['checks']['file'], str(self.repo.root / 'tmp/loop/iteration-1/start/kb-checks.json'))
        self.assertEqual(gate['checks']['generic_file'],
                         str(self.repo.root / 'tmp/loop/iteration-1/start/generic-checks.json'))
        self.assertEqual(improve.sha256(self.repo.db), database)
        self.assertEqual(digests(self.repo.root / '_local' / 'build'), build_out)

    def test_failed_measure_gets_unavailable_never_zero(self):
        (self.repo.root / '_local' / 'build' / 'build-state.json').unlink()
        self.repo.db.unlink()
        self.repo.db.write_bytes(b'')
        code, _, err = self.repo.run([{'kind': 'checks', 'names': ['source.closure', 'tests.failure']}])
        self.assertEqual(code, 3, err)
        measures = self.repo.read('tmp/loop/iteration-1/measure/measures.json')
        for key in ('gate', 'competency_queries', 'build_open_work'):
            self.assertEqual(measures[key], 'unavailable', key)
        self.assertEqual(sorted(measures['errors']), ['build_state', 'gate'])
        review = (self.repo.root / 'tmp/loop/iteration-1/to-review.md').read_text(encoding='utf-8')
        self.assertIn('### Step measure: measure gate unavailable', review)
        self.assertIn('### Step measure: measure build_state unavailable', review)
        self.assertIn(str(self.repo.root / '_local' / 'build' / 'build-state.json'), review)
        self.assertNotIn('measure tests unavailable', review)
        self.assertEqual(self.status()[(1, 'findings')], 'done')
        findings = self.repo.read('tmp/loop/iteration-1/findings/findings.json')
        self.assertEqual(findings['measured'], ['tests'])
        self.assertEqual([(r['check'], r['item']) for r in findings['records']], [('tests.failure', TEST_FAILURE)])


class FindingsAndSelectionTest(MeasureRepoTestCase):
    def test_findings_and_selection_equal_expected_lists(self):
        code, _, err = self.repo.run(FIXTURE_TARGET, FIXTURE_INPUT)
        self.assertEqual(code, 3, err)
        lines = self.repo.lines('tmp/loop/findings.jsonl')
        self.assertEqual([(line['check'], line['item'], line['cause'], line['affected']) for line in lines], [
            ('tests.failure', TEST_FAILURE, 'builder', 2),
            ('source.closure.entity_without_definition', 'ex:Delta', 'content', 1),
            ('source.cq.not_passed', 'CQ-DM-02', 'unclassified', 1),
            ('source.structure.entity_without_relation', 'ex:Alpha', 'content', 1),
            ('source.structure.entity_without_relation', 'ex:Gamma', 'content', 1),
        ])
        for line in lines:
            self.assertEqual((line['kb'], line['status'], line['first_iteration'], line['last_iteration'],
                              line['closed_by']), ('kb/demo', 'not fixed', 1, 1, None))
        selection = self.repo.read('tmp/loop/iteration-1/select/selection.json')
        self.assertEqual((selection['findings_per_iteration'], selection['not_fixed_in_target'], selection['reached']),
                         (5, 5, 4))
        self.assertEqual([(r['check'], r['item'], r['affected'], r['input']) for r in selection['selected']], [
            ('source.cq.not_passed', 'CQ-DM-02', 1, [2]),
            ('tests.failure', TEST_FAILURE, 2, [0, 1, 2]),
            ('source.structure.entity_without_relation', 'ex:Alpha', 1, [0]),
            ('source.structure.entity_without_relation', 'ex:Gamma', 1, [1]),
        ])

    def test_open_work_input_and_pages_input(self):
        repo = MeasureRepo(pages=True)
        self.addCleanup(repo.close)
        inputs = [{'kind': 'open_work', 'checks': ['closure.decision_without_review'], 'items': [['gamma', 'en']]},
                  {'kind': 'pages', 'id': 'S-1', 'pages': [1]}, {'kind': 'pages', 'id': 'S-1', 'pages': [[2, 4]]},
                  {'kind': 'pages', 'id': 'S-2', 'pages': [1]}]
        target = [{'kind': 'checks', 'names': ['build.closure', 'source.structure']}]
        code, _, err = repo.run(target, inputs)
        self.assertEqual(code, 0, err)
        selection = repo.read('tmp/loop/iteration-1/select/selection.json')
        self.assertEqual([(r['check'], r['item'], r['input']) for r in selection['selected']], [
            ('build.closure.decision_without_review', DECISION_ITEM, [0]),
            ('source.structure.entity_without_relation', 'ex:Alpha', [1]),
            ('source.structure.entity_without_relation', 'ex:Gamma', [2]),
        ])
        self.assertEqual(selection['not_fixed_in_target'], 5)
        self.assertNotIn('notes', selection)
        findings = repo.read('tmp/loop/iteration-1/findings/findings.json')
        refs = {record['item']: record['refs']['passages'] for record in findings['records']
                if record['check'] == 'source.structure.entity_without_relation'}
        self.assertEqual(refs, {'ex:Alpha': ['psg:S-1:0001'], 'ex:Beta': ['psg:S-2:0001'], 'ex:Delta': [],
                                'ex:Gamma': ['psg:S-1:0002']})

    def test_closed_finding_reported_again_gets_reopened(self):
        target = [{'kind': 'checks', 'names': ['source.closure']}]
        inputs = [{'kind': 'open_work', 'checks': ['closure.entity_without_definition']}]
        code, _, err = self.repo.run(target, inputs, steps=with_noop_steps())
        self.assertEqual(code, 0, err)
        path = self.repo.root / 'tmp/loop/findings.jsonl'
        lines = self.repo.lines('tmp/loop/findings.jsonl')
        self.assertEqual([(line['check'], line['item']) for line in lines],
                         [('source.closure.entity_without_definition', 'ex:Delta')])
        lines[0].update(status='closed', closed_by=1)
        path.write_text(json.dumps(lines[0]) + '\n', encoding='utf-8')
        config = fixture('run-config.json')
        config['findings_per_iteration'] = 2
        code, _, err = self.repo.run(target, inputs, config=config, steps=with_noop_steps())
        self.assertEqual(code, 0, err)
        lines = self.repo.lines('tmp/loop/findings.jsonl')
        self.assertEqual(len(lines), 1)
        self.assertEqual({key: lines[0][key] for key in ('status', 'first_iteration', 'last_iteration', 'closed_by')},
                         dict(status='reopened', first_iteration=1, last_iteration=2, closed_by=1))
        self.assertEqual([line['tag'] for line in self.repo.lines('tmp/loop/iterations.jsonl')],
                         ['iteration/demo-1', 'iteration/demo-2'])
        selection = self.repo.read('tmp/loop/iteration-2/select/selection.json')
        self.assertEqual([(r['item'], r['status']) for r in selection['selected']], [('ex:Delta', 'reopened')])


def write_build_state(repo):
    """Replace the build state of the build folder _local/build of repo with the state of a finished build: the options
    of kb/build.py, each step finished, the open_work entry of the fixture, and the map index of step spans."""
    build_out = repo.root / '_local' / 'build'
    state = json.loads((build_out / 'build-state.json').read_text(encoding='utf-8'))
    build = improve.build
    state.update(status='complete', db=str(repo.db), source_list=str(repo.kb / 'sources.jsonl'), max_ocr_agents=1,
                 short_pdf_pages=4, domain='demo', domain_label='Demo', extractions=None,
                 finished=build.FIRST_STEPS + list(build.AGENT_STEPS) + build.REASONING_STEPS + [build.GATE_STEP])
    (build_out / 'build-state.json').write_text(json.dumps(state), encoding='utf-8')
    index = build_out / build.load_sources.MAP_INDEX
    index.parent.mkdir(parents=True)
    index.write_text('{}\n', encoding='utf-8')
    return build_out


def content_change_steps():
    """improve.STEP_FUNCTIONS up to step content-change, with a step builder-change that returns no output."""
    steps = {step: improve.STEP_FUNCTIONS[step] for step in ('start', 'measure', 'findings', 'select', 'content-change')}
    steps['builder-change'] = lambda context: {}
    return steps


class ImportedSubjectsTest(MeasureRepoTestCase):
    def test_subject_with_facts_of_a_structured_source_only_is_imported(self):
        with contextlib.closing(sqlite3.connect(self.repo.db)) as con, con:
            for edition, arguments in (('ed:S-1', 'cut --format docling'), ('ed:S-2', improve.build.RDF_CUT)):
                con.execute('INSERT INTO src_extraction_record(edition_id, tool, tool_version, arguments, heading, '
                            'text_sha256, extracted_on, verified_on, span_count) VALUES (?,?,?,?,?,?,?,?,?)',
                            (edition, 'kb/passages.py', '1', arguments, 'h', '0' * 64, '2026-12-12', '2026-12-12', 1))
            facts = [('ex:Beta', 'psg:S-2:0001'), ('ex:Delta', 'psg:S-2:0001'), ('ex:Alpha', 'psg:S-1:0001'),
                     ('ex:Gamma', 'psg:S-2:0001'), ('ex:Gamma', 'psg:S-1:0001')]
            for number, (subject, passage) in enumerate(facts):
                con.execute('INSERT INTO kb_fact(fact_id, subject, predicate, object, object_kind, origin, '
                            'passage_id) VALUES (?,?,?,?,?,?,?)',
                            (f'f{number}', subject, 'rdf:type', 'owl:Class', 'entity', 'asserted', passage))
        index = improve.RecordIndex(self.repo.db)
        try:
            self.assertEqual(index.imported_subjects(), {'ex:Beta', 'ex:Delta'})
        finally:
            index.close()


class CleanupTest(unittest.TestCase):
    @staticmethod
    def iso(stamp):
        return datetime.fromtimestamp(stamp, timezone.utc).isoformat()

    def test_first_iteration_deletes_no_entry_of_a_build_before_the_loop(self):
        for lines in (1, 0):
            with self.subTest(lines=lines), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                out, work = root / 'tmp' / 'loop', root / '_local' / 'build' / 'work' / 'facts'
                (out / 'iteration-1' / 'start').mkdir(parents=True)
                work.mkdir(parents=True)
                (work / 'old.json').write_text('{}', encoding='utf-8')
                os.utime(work / 'old.json', (1_000_000, 1_000_000))
                for number in range(lines):
                    add_line(out / 'iterations.jsonl', dict(iteration=1, start=self.iso(2_000_000)))
                result = improve.cleanup_iteration(dict(root=root, out=str(out), iteration=1, round=None, entry=dict(
                    db='kb/demo/demo.sqlite3', build_out='_local/build')))
                self.assertTrue((work / 'old.json').is_file())
                self.assertEqual((result['removed'], result['kept_before_loop']['count']), ([], 1))
                self.assertIn('older than the start' if lines else 'no line of iterations.jsonl',
                              result['kept_before_loop']['cause'])

    def test_cleanup_keeps_the_last_3_iterations_the_sources_and_the_database(self):
        import os
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            out, build_out = root / 'tmp' / 'loop', root / '_local' / 'build'
            db = root / 'kb' / 'demo' / 'demo.sqlite3'
            source = root / '_local' / 'sources' / 's1.pdf'
            for path in (db, source):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'x')
            (build_out / 'agent-done').mkdir(parents=True)
            (build_out / 'build-state.json').write_text(json.dumps(dict(reruns=[{}] * 5)), encoding='utf-8')
            for number in range(1, 6):
                marker = build_out / 'agent-done' / f'facts.before-rerun-{number}.json'
                marker.write_text('{}', encoding='utf-8')
            (build_out / 'agent-done' / 'facts.json').write_text('{}', encoding='utf-8')
            store = out / improve.MEASURE_CACHE
            store.mkdir(parents=True)
            work = build_out / 'work' / 'facts'
            work.mkdir(parents=True)
            for number in range(1, 6):
                iteration = out / f'iteration-{number}'
                for name in ('start', 'measure', 'proposals', 'report'):
                    (iteration / name).mkdir(parents=True)
                for name in (improve.REPORT_FILE, improve.REPORT_TEXT, improve.TASKS_FILE):
                    (iteration / name).write_text('{}', encoding='utf-8')
                (store / f'tests-{number}.json').write_text('{}', encoding='utf-8')
                (work / f'rerun-{number}').mkdir()
                (work / f'rerun-{number}' / 'a.json').write_text('{}', encoding='utf-8')
                stamp = 1_000_000 + number * 1000
                add_line(out / 'iterations.jsonl', dict(iteration=number, start=self.iso(stamp)))
                for path in [iteration / 'start', store / f'tests-{number}.json', work / f'rerun-{number}',
                             work / f'rerun-{number}' / 'a.json']:
                    os.utime(path, (stamp, stamp))
            (work / 'before-loop').mkdir()
            os.utime(work / 'before-loop', (1_000_500, 1_000_500))
            context = dict(root=root, out=str(out), iteration=5, round=None,
                           entry=dict(db='kb/demo/demo.sqlite3', build_out='_local/build'))
            result = improve.cleanup_iteration(context)
            self.assertEqual(sorted(path.name for path in (out / 'iteration-1').iterdir()),
                             sorted(['proposals', improve.REPORT_FILE, improve.REPORT_TEXT, improve.TASKS_FILE]))
            self.assertTrue((out / 'iteration-3' / 'measure').is_dir())
            self.assertEqual(sorted(path.name for path in store.iterdir()), ['tests-3.json', 'tests-4.json',
                                                                              'tests-5.json'])
            self.assertEqual(sorted(path.name for path in work.iterdir()), ['before-loop', 'rerun-3', 'rerun-4',
                                                                            'rerun-5'])
            self.assertEqual((result['kept_before_loop']['count'], list(result['kept_before_loop']['folders'].values())),
                             (1, [['before-loop']]))
            self.assertEqual(sorted(path.name for path in (build_out / 'agent-done').iterdir()),
                             ['facts.before-rerun-3.json', 'facts.before-rerun-4.json', 'facts.before-rerun-5.json',
                              'facts.json'])
            self.assertTrue(db.is_file() and source.is_file())
            self.assertEqual(result['errors'], [])
            self.assertTrue((out / 'iteration-5' / 'report' / improve.CLEANUP_FILE).is_file())


class ReportBeforeCleanupTest(unittest.TestCase):
    """Step report writes the report, stores the measures and lists each file before it removes one."""
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve() / 'work'
        self.out = self.root / 'tmp/loops/demo'
        for number in range(1, 5):
            (self.out / f'iteration-{number}/measure').mkdir(parents=True)
            (self.out / f'iteration-{number}/measure/raw.txt').write_text('raw', encoding='utf-8')
            add_line(self.out / 'iterations.jsonl', dict(iteration=number, start='2026-01-05T08:00:00Z', end=None))
        subprocess.run(['git', 'init', '-q', str(self.root)], check=True)
        environment = unittest.mock.patch.dict(os.environ, HOME=str(self.root.parent), XDG_CACHE_HOME=str(self.root.parent / 'cache'),
                                               XDG_CONFIG_HOME=str(self.root.parent / 'config'))
        environment.start()
        self.addCleanup(environment.stop)
        self.raw = self.out / 'iteration-1/measure/raw.txt'
        entry = dict(kb='kb/demo', db='kb/demo/demo.sqlite3', build_out='tmp/build', input=[], target=[], target_name='demo')
        self.context = dict(root=self.root, out=self.out, iteration=4, entry=entry, outputs={}, round=None, target_name='demo',
                            run_config={})

    def test_the_report_and_the_list_exist_and_the_statistics_hold_the_iteration(self):
        outputs = improve.step_report(self.context)
        self.assertEqual((outputs['cleanup_status'], outputs['cleanup_bytes'], self.raw.exists()), ('done', 3, False))
        folder = self.out / 'iteration-4'
        report = json.loads((folder / 'report.json').read_text(encoding='utf-8'))
        self.assertEqual({key: report['statistics']['iteration'][key] for key in ('area', 'target', 'number', 'start')},
                         dict(area='knowledge', target='demo', number=4, start='2026-01-05T08:00:00Z'))
        listed = json.loads((folder / 'report/cleanup-list.json').read_text(encoding='utf-8'))['items']
        self.assertEqual([(row['path'], row['class']) for row in listed], [('tmp/loops/demo/iteration-1/measure/raw.txt', 'iteration-file')])
        self.assertTrue((self.root / '_local/improvement-statistics.sqlite3').is_file())

    def test_a_failed_write_of_the_report_keeps_the_raw_files(self):
        (self.out / 'iteration-4/report.md').mkdir()
        with self.assertRaises(OSError):
            improve.step_report(self.context)
        self.assertTrue(self.raw.is_file())

    def test_a_stop_of_the_cleanup_keeps_the_report_and_names_the_cause(self):
        (self.root / '_local/improvement-statistics.sqlite3').mkdir(parents=True)
        outputs = improve.step_report(self.context)
        self.assertEqual((outputs['cleanup_status'], self.raw.is_file(), Path(outputs['report']).is_file()), ('stopped', True, True))
        self.assertIn('stopped at measures', (self.out / 'iteration-4/to-review.md').read_text(encoding='utf-8'))


class ContentChangeTest(MeasureRepoTestCase):
    def items(self, step):
        data = self.repo.read(f'tmp/loop/iteration-1/content-change/{step}.json')
        return [(item['check'], item['item'], item['selected']) for item in data['items']]

    def test_agent_step_files_hold_only_items_of_input_inside_target(self):
        build_out = write_build_state(self.repo)
        before = json.loads((build_out / 'build-state.json').read_text(encoding='utf-8'))
        files = sorted(str(path.relative_to(build_out)) for path in build_out.rglob('*') if path.is_file())
        code, _, err = self.repo.run(FIXTURE_TARGET, FIXTURE_INPUT, steps=content_change_steps())
        self.assertEqual(code, 3, err)
        self.assertNotIn((1, 'content-change'), self.status())
        self.assertEqual(self.repo.read('tmp/loop/state.json')['stopped_at'],
                         dict(iteration=1, step='content-change',
                              waiting=[str(build_out / 'agent-done' / 'facts.json')]))
        folder = self.repo.root / 'tmp/loop/iteration-1/content-change'
        self.assertEqual(sorted(path.name for path in folder.iterdir()),
                         ['build-rerun.txt', 'checks.json', 'content-change.json', 'facts.json', 'link.json'])
        self.assertEqual(self.items('facts'), [
            ('source.structure.entity_without_relation', 'ex:Alpha', True),
            ('source.structure.entity_without_relation', 'ex:Gamma', True),
        ])
        self.assertEqual(self.items('checks'), [
            ('source.cq.not_passed', 'CQ-DM-02', True),
        ])
        facts = self.repo.read('tmp/loop/iteration-1/content-change/facts.json')
        self.assertEqual((facts['step'], facts['prompt'], facts['input'], facts['target']),
                         ('facts', improve.build.AGENT_PROMPTS['facts'], FIXTURE_INPUT, FIXTURE_TARGET))
        self.assertEqual([item['input'] for item in facts['items']], [[0], [1]])
        summary = self.repo.read('tmp/loop/iteration-1/content-change/content-change.json')
        self.assertEqual((summary['build_step'], summary['agent_steps'], summary['returncode'],
                          summary['build_status'], summary['next_step'], summary['build_runs']),
                         ('facts', ['facts', 'link', 'checks'], 0, 'waiting', 'facts', 1))
        self.assertEqual(summary['command'][-4:], ['--out', str(build_out), '--rerun', 'facts'])
        state = json.loads((build_out / 'build-state.json').read_text(encoding='utf-8'))
        self.assertEqual(state['reruns'][-1]['step'], 'facts')
        self.assertEqual(state['next']['step'], 'facts')
        self.assertLessEqual(set(state) - set(before), {'out', 'next', 'reruns', 'records', 'step_checks'})
        # A state with extractions null takes the default folder $PWD/_local/sources/NAME of kb/extract.py
        # kb_extractions: the rerun runs from the repository root and NAME is the folder of the database.
        self.assertEqual({key: state[key] for key in improve.build.RUN_OPTIONS},
                         {key: before[key] for key in improve.build.RUN_OPTIONS} |
                         {'extractions': str(self.repo.root / '_local' / 'sources' / self.repo.db.parent.name)})
        self.assertEqual(sorted(str(path.relative_to(build_out)) for path in build_out.rglob('*') if path.is_file()),
                         files)

    def test_input_source_without_manifest_entry_reruns_the_build_from_extract(self):
        build_out = write_build_state(self.repo)
        (build_out / 'manifest.json').write_text(json.dumps(dict(files=[dict(id='S-2')])), encoding='utf-8')
        real_run = improve.run_child
        commands = []

        def fake_run(command, *args, **kwargs):
            if any(str(part).endswith('build.py') for part in command):
                commands.append(command)
                return subprocess.CompletedProcess(command, 0, json.dumps(dict(status='complete', next=None)), '')
            return real_run(command, *args, **kwargs)

        with mock.patch.object(improve, 'run_child', side_effect=fake_run):
            self.repo.run(FIXTURE_TARGET, FIXTURE_INPUT, steps=content_change_steps())
        summary = self.repo.read('tmp/loop/iteration-1/content-change/content-change.json')
        self.assertEqual((summary['build_step'], summary['unbuilt_sources'], summary['agent_steps']),
                         ('extract', ['S-1'], list(improve.build.AGENT_STEPS)))
        self.assertEqual(len(commands), 1)
        self.assertEqual(commands[0][-2:], ['--rerun', 'extract'])

    def test_unbuilt_sources_reads_the_manifest_of_the_build_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            inputs = [{'kind': 'sources', 'ids': ['S-1', 'S-2']}, {'kind': 'pages', 'id': 'S-3', 'pages': [1]},
                      {'kind': 'terms', 'forms': ['x']}]
            self.assertEqual(improve.unbuilt_sources(folder, inputs), [])
            Path(folder, 'manifest.json').write_text(json.dumps(dict(files=[dict(id='S-1')])), encoding='utf-8')
            self.assertEqual(improve.unbuilt_sources(folder, inputs), ['S-2', 'S-3'])
            self.assertEqual(improve.unbuilt_sources(folder, inputs[2:]), [])

    def test_no_selected_content_finding_runs_no_build(self):
        build_out = write_build_state(self.repo)
        build_files = digests(build_out)
        target = [{'kind': 'files', 'paths': ['tests/test_demo.py']}]
        code, _, err = self.repo.run(target, [{'kind': 'sources', 'ids': ['S-1']}], steps=content_change_steps())
        self.assertEqual(code, 3, err)
        self.assertEqual(self.status()[(1, 'content-change')], 'done')
        folder = self.repo.root / 'tmp/loop/iteration-1/content-change'
        self.assertEqual([path.name for path in folder.iterdir()], ['content-change.json'])
        summary = self.repo.read('tmp/loop/iteration-1/content-change/content-change.json')
        self.assertEqual((summary['build_step'], summary['agent_steps'], summary['command']), (None, [], None))
        self.assertEqual(digests(build_out), build_files)

    def test_build_state_without_options_fails_the_step_after_the_agent_step_files(self):
        build_out = self.repo.root / '_local' / 'build'
        build_files = digests(build_out)
        target = [{'kind': 'checks', 'names': ['source.closure']}]
        inputs = [{'kind': 'open_work', 'checks': ['closure.entity_without_definition']}]
        code, _, err = self.repo.run(target, inputs, steps=content_change_steps())
        self.assertEqual(code, 3, err)
        self.assertEqual(self.status()[(1, 'content-change')], 'failed')
        self.assertEqual(self.items('meanings'), [('source.closure.entity_without_definition', 'ex:Delta', True)])
        self.assertEqual(self.items('facts'), [])
        self.assertEqual(self.items('checks'), [])
        review = (self.repo.root / 'tmp/loop/iteration-1/to-review.md').read_text(encoding='utf-8')
        self.assertIn('### Step content-change: failure', review)
        self.assertIn('holds no value of db, source_list, max_ocr_agents, short_pdf_pages, domain, domain_label',
                      review)
        self.assertEqual(digests(build_out), build_files)

    def test_build_state_with_other_database_fails_the_step(self):
        build_out = write_build_state(self.repo)
        state = json.loads((build_out / 'build-state.json').read_text(encoding='utf-8'))
        state['db'] = str(self.repo.root / 'other.sqlite3')
        (build_out / 'build-state.json').write_text(json.dumps(state), encoding='utf-8')
        build_files = digests(build_out)
        code, _, err = self.repo.run(FIXTURE_TARGET, FIXTURE_INPUT, steps=content_change_steps())
        self.assertEqual(code, 3, err)
        self.assertEqual(self.status()[(1, 'content-change')], 'failed')
        review = (self.repo.root / 'tmp/loop/iteration-1/to-review.md').read_text(encoding='utf-8')
        self.assertIn('the iteration file names the database', review)
        self.assertFalse((self.repo.root / 'tmp/loop/iteration-1/content-change/build-rerun.txt').exists())
        self.assertEqual(digests(build_out), build_files)

    def test_build_state_with_other_build_folder_fails_the_step(self):
        build_out = write_build_state(self.repo)
        state = json.loads((build_out / 'build-state.json').read_text(encoding='utf-8'))
        state['out'] = str(self.repo.root / '_local' / 'original-build')
        (build_out / 'build-state.json').write_text(json.dumps(state), encoding='utf-8')
        build_files = digests(build_out)
        code, _, err = self.repo.run(FIXTURE_TARGET, FIXTURE_INPUT, steps=content_change_steps())
        self.assertEqual(code, 3, err)
        self.assertEqual(self.status()[(1, 'content-change')], 'failed')
        review = (self.repo.root / 'tmp/loop/iteration-1/to-review.md').read_text(encoding='utf-8')
        self.assertIn('the iteration file names the build folder', review)
        self.assertIn('the iteration runs in place', review)
        self.assertFalse((self.repo.root / 'tmp/loop/iteration-1/content-change/build-rerun.txt').exists())
        self.assertEqual(digests(build_out), build_files)

    def test_build_state_with_same_build_folder_runs_the_build(self):
        build_out = write_build_state(self.repo)
        state = json.loads((build_out / 'build-state.json').read_text(encoding='utf-8'))
        state['out'] = str(build_out)
        (build_out / 'build-state.json').write_text(json.dumps(state), encoding='utf-8')
        code, _, err = self.repo.run(FIXTURE_TARGET, FIXTURE_INPUT, steps=content_change_steps())
        self.assertEqual(code, 3, err)
        summary = self.repo.read('tmp/loop/iteration-1/content-change/content-change.json')
        self.assertEqual(summary['command'][-4:], ['--out', str(build_out), '--rerun', 'facts'])
        self.assertTrue((self.repo.root / 'tmp/loop/iteration-1/content-change/build-rerun.txt').is_file())

    def assert_other_build_folder_fails(self, build_out, path):
        build_files = digests(build_out)
        code, _, err = self.repo.run(FIXTURE_TARGET, FIXTURE_INPUT, steps=content_change_steps())
        self.assertEqual(code, 3, err)
        self.assertEqual(self.status()[(1, 'content-change')], 'failed')
        review = (self.repo.root / 'tmp/loop/iteration-1/to-review.md').read_text(encoding='utf-8')
        self.assertIn(f'names the path {path} of another build folder', review)
        self.assertIn('the iteration runs in place', review)
        self.assertFalse((self.repo.root / 'tmp/loop/iteration-1/content-change/build-rerun.txt').exists())
        self.assertEqual(digests(build_out), build_files)

    def test_copied_build_folder_with_original_paths_fails_the_step(self):
        # A copy after one run of kb/build.py --out COPY: key out names the copy, key records names the original.
        build_out = write_build_state(self.repo)
        (build_out / 'agent-checks').mkdir()
        (build_out / 'agent-checks' / 'facts.1.json').write_text('{}\n', encoding='utf-8')
        original = str(self.repo.root / '_local' / 'original-build' / 'agent-checks' / 'facts.1.json')
        state = json.loads((build_out / 'build-state.json').read_text(encoding='utf-8'))
        state['out'] = str(build_out)
        state['records'] = {'facts': {'checks': original}}
        (build_out / 'build-state.json').write_text(json.dumps(state), encoding='utf-8')
        self.assert_other_build_folder_fails(build_out, original)

    def test_option_out_of_another_build_folder_fails_the_step(self):
        build_out = write_build_state(self.repo)
        original = str(self.repo.root / '_local' / 'original-build')
        state = json.loads((build_out / 'build-state.json').read_text(encoding='utf-8'))
        state['out'] = str(build_out)
        state['reruns'] = [{'step': 'facts', 'records': {'gate': {'inputs': ['--out', original]}}}]
        (build_out / 'build-state.json').write_text(json.dumps(state), encoding='utf-8')
        self.assert_other_build_folder_fails(build_out, original)

    def test_path_outside_build_folder_without_copy_runs_the_build(self):
        build_out = write_build_state(self.repo)
        state = json.loads((build_out / 'build-state.json').read_text(encoding='utf-8'))
        state['out'] = str(build_out)
        state['records'] = {'gate': {'inputs': ['--out', str(build_out), '--cq-file',
                                                str(self.repo.root / 'tests' / 'demo' / 'queries.sql')]}}
        (build_out / 'build-state.json').write_text(json.dumps(state), encoding='utf-8')
        code, _, err = self.repo.run(FIXTURE_TARGET, FIXTURE_INPUT, steps=content_change_steps())
        self.assertEqual(code, 3, err)
        self.assertTrue((self.repo.root / 'tmp/loop/iteration-1/content-change/build-rerun.txt').is_file())

    def test_failed_build_run_fails_the_step_after_the_agent_step_files(self):
        build_out = write_build_state(self.repo)
        state = json.loads((build_out / 'build-state.json').read_text(encoding='utf-8'))
        state['max_ocr_agents'] = 0
        (build_out / 'build-state.json').write_text(json.dumps(state), encoding='utf-8')
        code, _, err = self.repo.run(FIXTURE_TARGET, FIXTURE_INPUT, steps=content_change_steps())
        self.assertEqual(code, 3, err)
        self.assertEqual(self.status()[(1, 'content-change')], 'failed')
        folder = self.repo.root / 'tmp/loop/iteration-1/content-change'
        self.assertTrue((folder / 'facts.json').is_file())
        self.assertIn('--max-ocr-agents must be 1 or more', (folder / 'build-rerun.txt').read_text(encoding='utf-8'))
        self.assertEqual(self.repo.read('tmp/loop/iteration-1/content-change/content-change.json')['returncode'], 2)
        review = (self.repo.root / 'tmp/loop/iteration-1/to-review.md').read_text(encoding='utf-8')
        self.assertIn('gave the exit code 2', review)

    def interrupted_run(self):
        """Run the steps up to content-change; an interruption after the real step content-change (its wait at the
        agent step facts of kb/build.py) and before DIR/state.json. Result: the build folder."""
        build_out = write_build_state(self.repo)
        steps = content_change_steps()

        def interrupted(context):
            with self.assertRaises(improve.AgentsPending):
                improve.step_content_change(context)
            raise Interrupt()
        steps['content-change'] = interrupted
        with self.assertRaises(Interrupt):
            self.repo.run(FIXTURE_TARGET, FIXTURE_INPUT, steps=steps)
        return build_out

    def test_resume_after_finished_build_run_runs_no_second_rerun(self):
        build_out = self.interrupted_run()
        output = (self.repo.root / 'tmp/loop/iteration-1/content-change/build-rerun.txt').read_bytes()
        build_files = digests(build_out)
        code, _, err = self.repo.run(FIXTURE_TARGET, FIXTURE_INPUT, steps=content_change_steps())
        self.assertEqual(code, 3, err)
        self.assertNotIn((1, 'content-change'), self.status())
        self.assertEqual(self.repo.read('tmp/loop/state.json')['stopped_at']['waiting'],
                         [str(build_out / 'agent-done' / 'facts.json')])
        self.assertEqual(digests(build_out), build_files)
        state = json.loads((build_out / 'build-state.json').read_text(encoding='utf-8'))
        self.assertEqual([entry['step'] for entry in state['reruns']], ['facts'])
        self.assertEqual((self.repo.root / 'tmp/loop/iteration-1/content-change/build-rerun.txt').read_bytes(), output)
        summary = self.repo.read('tmp/loop/iteration-1/content-change/content-change.json')
        self.assertEqual((summary['returncode'], summary['reruns_before'], summary['resumed'], summary['command'][-1],
                          summary['build_runs'], summary['build_status']),
                         (0, 0, False, 'facts', 1, 'waiting'))

    def test_resume_after_interrupted_build_run_runs_build_without_rerun(self):
        build_out = self.interrupted_run()
        path = self.repo.root / 'tmp/loop/iteration-1/content-change/content-change.json'
        summary = json.loads(path.read_text(encoding='utf-8'))
        summary.update(returncode=None, build_status=None, next_step=None)
        path.write_text(json.dumps(summary), encoding='utf-8')
        code, _, err = self.repo.run(FIXTURE_TARGET, FIXTURE_INPUT, steps=content_change_steps())
        self.assertEqual(code, 3, err)
        self.assertNotIn((1, 'content-change'), self.status())
        state = json.loads((build_out / 'build-state.json').read_text(encoding='utf-8'))
        self.assertEqual([entry['step'] for entry in state['reruns']], ['facts'])
        summary = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual((summary['returncode'], summary['reruns_before'], summary['resumed'], summary['next_step'],
                          summary['build_runs']),
                         (0, 0, True, 'facts', 2))
        self.assertNotIn('--rerun', summary['command'])
        self.assertEqual(summary['command'][-2:], ['--out', str(build_out)])


DEMO_FILE = 'tests/test_demo.py'
FILES_TARGET = [{'kind': 'files', 'paths': [DEMO_FILE]}]
SOURCE_INPUT = [{'kind': 'sources', 'ids': ['S-1']}]
FIX_REASON = 'demo test checks a positive number\n\nThe test compared each number with 0.'
FIX_CAUSE = 'tests/test_demo.py compares each positive number with 0.'
# A second target of the finding line: the evidence of a generic change (kb/IMPROVEMENT-LOOP.md, rule for a generic
# change).
OTHER_TARGET = 'other-target'


def add_other_target(root, out='tmp/loop'):
    """Add OTHER_TARGET to the key targets of each line of OUT/findings.jsonl."""
    path = Path(root) / out / 'findings.jsonl'
    lines = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]
    for line in lines:
        line['targets'] = sorted(set(line.get('targets') or []) | {OTHER_TARGET})
    path.write_text(''.join(json.dumps(line) + '\n' for line in lines), encoding='utf-8')


def demo_patch(new_line):
    """A unified diff of tests/test_demo.py that replaces the failing assertion with new_line."""
    old = DEMO_TESTS.splitlines(keepends=True)
    new = DEMO_TESTS.replace('self.assertEqual(number, 0)', new_line).splitlines(keepends=True)
    return ''.join(difflib.unified_diff(old, new, f'a/{DEMO_FILE}', f'b/{DEMO_FILE}'))


def builder_steps():
    """improve.STEP_FUNCTIONS up to step content-change: the run stops before step measure-after (exit code 3)."""
    return {step: improve.STEP_FUNCTIONS[step] for step in ('start', 'measure', 'findings', 'select',
                                                            'builder-change', 'content-change')}


class BuilderChangeTest(MeasureRepoTestCase):
    def setUp(self):
        super().setUp()
        for key, value in (('user.name', 'test'), ('user.email', 'test@example.org')):
            subprocess.run(['git', '-C', str(self.repo.root), 'config', key, value], check=True)
        self.folder = self.repo.root / 'tmp/loop/iteration-1/builder-change'

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.repo.root), *args], check=True, capture_output=True,
                              text=True).stdout.strip()

    def deliver(self, patch, tests=(TEST_FAILURE,), reason=FIX_REASON, other_target=True):
        """Write the patch and the change file of finding 1 at the paths of the brief, as the fixer agent does.
        other_target true: add OTHER_TARGET to each finding line (add_other_target), so that the generic patch of
        tests/test_demo.py passes the rule for a generic change."""
        brief = json.loads((self.folder / 'briefs' / '1.json').read_text(encoding='utf-8'))
        if patch is not None:
            Path(brief['patch_file']).write_text(patch, encoding='utf-8')
        Path(brief['change_file']).write_text(json.dumps(dict(
            finding=[[brief['finding']['check'], brief['finding']['item']]],
            patch=None if patch is None else brief['patch_file'], tests=list(tests), reason=reason,
            evidence=['tmp/loop/iteration-1/measure/tests.txt'], cause=FIX_CAUSE)), encoding='utf-8')
        if other_target:
            add_other_target(self.repo.root)

    def run_change(self, patch, target=FILES_TARGET, options=(), tests=(TEST_FAILURE,), prepare=None):
        """Run the steps up to step builder-change, deliver the change of finding 1, call prepare (no argument), run
        again. Result: the changes of builder-change.json."""
        code, _, err = self.repo.run(target, SOURCE_INPUT, steps=builder_steps(), options=options)
        self.assertEqual(code, 3, err)
        self.deliver(patch, tests)
        if prepare is not None:
            prepare()
        code, _, err = self.repo.run(target, SOURCE_INPUT, steps=builder_steps(), options=options)
        self.assertEqual(code, 3, err)
        self.assertEqual(self.status()[(1, 'builder-change')], 'done')
        return self.repo.read('tmp/loop/iteration-1/builder-change/builder-change.json')['changes']

    def test_step_writes_briefs_and_waits_for_the_change_files(self):
        code, _, err = self.repo.run(FILES_TARGET, SOURCE_INPUT, steps=builder_steps())
        self.assertEqual(code, 3, err)
        self.assertIn('step builder-change waits for the files of its agents', err)
        self.assertNotIn((1, 'builder-change'), self.status())
        state = self.repo.read('tmp/loop/state.json')
        self.assertEqual(state['stopped_at'], dict(iteration=1, step='builder-change',
                                                   waiting=[str(self.folder / 'changes' / '1.json')]))
        brief = self.repo.read('tmp/loop/iteration-1/builder-change/briefs/1.json')
        self.assertEqual((brief['finding']['check'], brief['finding']['item'], brief['target_files'], brief['mode'],
                          brief['rounds'], brief['change_keys']),
                         ('tests.failure', TEST_FAILURE, [DEMO_FILE], 'proposal', 3, list(improve.CHANGE_KEYS)))
        self.assertEqual(sorted(path.name for path in self.folder.iterdir()), ['briefs', 'changes'])
        self.assertEqual(list((self.folder / 'changes').iterdir()), [])

    def test_apply_changes_false_writes_proposal_and_changes_no_tracked_file(self):
        patch = demo_patch('self.assertTrue(number)')
        changes = self.run_change(patch)
        self.assertEqual([(change['status'], change['kept_as_proposal']) for change in changes],
                         [('proposal', ['apply_changes is false'])])
        proposal = self.repo.read('tmp/loop/iteration-1/proposals/P-1.json')
        self.assertEqual(list(proposal), list(improve.PROPOSAL_KEYS))
        self.assertEqual((proposal['proposal_id'], proposal['files'], proposal['tests'], proposal['reason']),
                         ('P-1', [DEMO_FILE], [TEST_FAILURE], FIX_REASON))
        self.assertEqual(proposal['finding'], [['tests.failure', TEST_FAILURE]])
        self.assertEqual(Path(proposal['patch']).read_text(encoding='utf-8'), patch)
        self.assertEqual((proposal['test_result']['passed'], proposal['test_result']['ids']),
                         (True, [TEST_FAILURE, 'test_demo']))
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.repo.head)
        self.assertEqual((self.repo.root / DEMO_FILE).read_text(encoding='utf-8'), DEMO_TESTS)
        self.assertFalse((self.folder / 'trials' / '1' / 'tree').exists())

    def test_task_of_the_change_gets_level_size_and_result(self):
        patch = demo_patch('self.assertTrue(number)')
        code, _, err = self.repo.run(FILES_TARGET, SOURCE_INPUT, steps=builder_steps())
        self.assertEqual(code, 3, err)
        tasks = self.repo.lines('tmp/loop/iteration-1/tasks.jsonl')
        self.assertEqual([(task['task_id'], task['kind'], task['difficulty_level'], task['task_size'],
                           task['actual_size'], task['agent'], task['rounds'], task['result'], task['finding'])
                          for task in tasks if task['kind'] == 'builder-change'],
                         [('builder-change.1', 'builder-change', 3, 1, None, {'agent': 'level-3'}, 3, None,
                           {'check': 'tests.failure', 'item': TEST_FAILURE})])
        self.deliver(patch)
        code, _, err = self.repo.run(FILES_TARGET, SOURCE_INPUT, steps=builder_steps())
        self.assertEqual(code, 3, err)
        task = next(task for task in self.repo.lines('tmp/loop/iteration-1/tasks.jsonl')
                    if task['task_id'] == 'builder-change.1')
        self.assertEqual((task['difficulty_level'], task['task_size'], task['actual_size'], task['result'],
                          task['origin']),
                         (3, 1, {'files': 1, 'changed lines': 2}, 'proposal', 'runtime'))
        self.assertIsInstance(task['seconds'], int)
        self.assertGreaterEqual(task['seconds'], 0)

    def test_apply_changes_true_applies_and_commits_the_change(self):
        (self.repo.root / 'other.txt').write_text('other\n', encoding='utf-8')
        self.git('add', 'other.txt')
        changes = self.run_change(demo_patch('self.assertTrue(number)'), options=('--apply-changes',))
        self.assertEqual([change['status'] for change in changes], ['applied'])
        head = self.git('rev-parse', 'HEAD')
        self.assertNotEqual(head, self.repo.head)
        self.assertEqual(changes[0]['commit'], head)
        self.assertEqual(self.git('log', '-1', '--format=%s'), 'fix(tests): iteration 1, demo test checks a positive '
                                                               'number')
        self.assertEqual(self.git('show', '--name-only', '--format=', 'HEAD'), DEMO_FILE)
        self.assertEqual(self.git('status', '--porcelain'), 'A  other.txt')
        self.assertIn('self.assertTrue(number)', (self.repo.root / DEMO_FILE).read_text(encoding='utf-8'))
        self.assertFalse((self.repo.root / 'tmp/loop/iteration-1/proposals').exists())
        outputs = {record['step']: record['outputs'] for record in self.repo.read('tmp/loop/state.json')['finished']}
        self.assertEqual((outputs['builder-change']['applied'], outputs['builder-change']['commits']), ([1], [head]))

    def test_apply_changes_true_keeps_a_change_outside_the_files_target_as_proposal(self):
        target = [{'kind': 'checks', 'names': ['tests.failure']}]
        changes = self.run_change(demo_patch('self.assertTrue(number)'), target=target, options=('--apply-changes',))
        self.assertEqual(changes[0]['status'], 'proposal')
        self.assertEqual(changes[0]['kept_as_proposal'],
                         [f'the files {DEMO_FILE} lie outside the targets of kind files'])
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.repo.head)
        self.assertEqual(self.git('status', '--porcelain'), '')

    def test_apply_changes_true_keeps_a_change_with_a_failing_test_as_proposal(self):
        changes = self.run_change(demo_patch('self.assertEqual(number, -1)'), options=('--apply-changes',))
        self.assertEqual(changes[0]['status'], 'proposal')
        self.assertFalse(changes[0]['test_result']['passed'])
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.repo.head)
        self.assertEqual(self.git('status', '--porcelain'), '')
        review = (self.repo.root / 'tmp/loop/iteration-1/to-review.md').read_text(encoding='utf-8')
        self.assertIn('### Step builder-change: tests of change 1', review)

    def test_change_without_patch_and_patch_failing_the_check(self):
        changes = self.run_change(None)
        self.assertEqual(changes[0]['status'], 'no change')
        self.assertFalse((self.repo.root / 'tmp/loop/iteration-1/proposals').exists())
        repo = MeasureRepo()
        self.addCleanup(repo.close)
        self.repo, self.folder = repo, repo.root / 'tmp/loop/iteration-1/builder-change'
        changes = self.run_change(demo_patch('self.assertTrue(number)').replace('number, 0', 'number, 9'))
        self.assertEqual(changes[0]['status'], 'failed')
        self.assertIn('git apply --check', changes[0]['cause'])
        review = (repo.root / 'tmp/loop/iteration-1/to-review.md').read_text(encoding='utf-8')
        self.assertIn('### Step builder-change: change 1 failed', review)

    def failing_hook(self):
        """A pre-commit hook that exits 1: each commit of the repository fails."""
        hook = self.repo.root / '.git' / 'hooks' / 'pre-commit'
        hook.parent.mkdir(parents=True, exist_ok=True)
        hook.write_text('#!/bin/sh\nexit 1\n', encoding='utf-8')
        hook.chmod(0o755)

    def test_failed_commit_of_the_step_reverses_the_patch(self):
        changes = self.run_change(demo_patch('self.assertTrue(number)'), options=('--apply-changes',),
                                  prepare=self.failing_hook)
        self.assertEqual(changes[0]['status'], 'proposal')
        self.assertIn('git commit', changes[0]['kept_as_proposal'][0])
        self.assertIn('the command reversed the patch', changes[0]['kept_as_proposal'][0])
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.repo.head)
        self.assertEqual((self.repo.root / DEMO_FILE).read_text(encoding='utf-8'), DEMO_TESTS)

    def test_resume_of_an_interrupted_apply_reverses_the_patch_and_applies_it(self):
        patch = demo_patch('self.assertTrue(number)')

        def interrupted():
            result = dict(number=1, status='applying')
            (self.folder / 'changes' / '1.result.json').write_text(json.dumps(result), encoding='utf-8')
            self.git('apply', str(self.folder / 'changes' / '1.patch'))
            self.git('add', DEMO_FILE)

        changes = self.run_change(patch, options=('--apply-changes',), prepare=interrupted)
        self.assertEqual(changes[0]['status'], 'applied', changes[0])
        self.assertEqual(changes[0]['resumed'], 'the command reversed the patch of an interrupted apply')
        self.assertEqual(self.git('rev-parse', 'HEAD~1'), self.repo.head)
        self.assertEqual(changes[0]['commit'], self.git('rev-parse', 'HEAD'))
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.assertIn('self.assertTrue(number)', (self.repo.root / DEMO_FILE).read_text(encoding='utf-8'))

    def test_trial_tests_the_commit_head_without_uncommitted_changes_of_other_files(self):
        value = self.repo.root / 'tests' / 'demo_value.py'
        value.write_text('VALUE = 0\n', encoding='utf-8')
        self.git('add', 'tests/demo_value.py')
        self.git('commit', '-q', '-m', 'demo value')
        head = self.git('rev-parse', 'HEAD')
        changes = self.run_change(demo_patch("self.assertTrue(__import__('demo_value').VALUE)"),
                                  options=('--apply-changes',),
                                  prepare=lambda: value.write_text('VALUE = 1\n', encoding='utf-8'))
        self.assertEqual(changes[0]['status'], 'proposal')
        self.assertFalse(changes[0]['test_result']['passed'])
        self.assertEqual(self.git('rev-parse', 'HEAD'), head)
        self.assertEqual(self.git('status', '--porcelain'), 'M tests/demo_value.py')

    def test_apply_changes_true_keeps_a_change_with_a_removed_stored_key_as_proposal(self):
        checks = 'kb/demo/checks.json'
        old = (self.repo.root / checks).read_text(encoding='utf-8').rstrip('\n') + '\n'
        (self.repo.root / checks).write_text(old, encoding='utf-8')
        self.git('commit', '-q', '-am', 'checks file with a final newline')
        head = self.git('rev-parse', 'HEAD')
        new = old.replace('"as_of"', '"as_at"')
        patch = demo_patch('self.assertTrue(number)') + ''.join(difflib.unified_diff(
            old.splitlines(keepends=True), new.splitlines(keepends=True), f'a/{checks}', f'b/{checks}'))
        target = [{'kind': 'files', 'paths': [DEMO_FILE, checks]}]
        changes = self.run_change(patch, target=target, options=('--apply-changes',))
        self.assertEqual(changes[0]['status'], 'proposal', changes[0])
        self.assertTrue(changes[0]['test_result']['passed'])
        self.assertEqual(changes[0]['kept_as_proposal'],
                         [f'{checks}: the change removes or renames the stored keys as_of'])
        self.assertEqual(self.git('rev-parse', 'HEAD'), head)
        self.assertEqual(self.git('status', '--porcelain'), '')

    def apply(self, proposal, options=(improve.NO_SANDBOX,)):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = improve.main(['apply', '--proposal', str(proposal), *options], root=self.repo.root)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_apply_without_a_sandbox_changes_nothing_and_names_the_cause_and_the_option(self):
        self.run_change(demo_patch('self.assertTrue(number)'))
        proposal = self.repo.root / 'tmp/loop/iteration-1/proposals/P-1.json'
        head = self.git('rev-parse', 'HEAD')
        absent = self.repo.root / 'absent'
        with mock.patch.object(improve.loop_sandbox, 'SEATBELT', absent), \
                mock.patch.object(improve.loop_sandbox, 'BWRAP', absent):
            code, _, err = self.apply(proposal, options=())
        self.assertEqual(code, 1)
        self.assertIn('no test ran: the test sandbox is not available', err)
        self.assertIn('--no-sandbox', err)
        self.assertEqual((self.git('rev-parse', 'HEAD'), self.git('status', '--porcelain')), (head, ''))
        code, _, err = self.apply(proposal)
        self.assertEqual(code, 0, err)

    def test_apply_command_applies_the_proposal_and_commits_it(self):
        self.run_change(demo_patch('self.assertTrue(number)'))
        proposal = self.repo.root / 'tmp/loop/iteration-1/proposals/P-1.json'
        code, out, err = self.apply(proposal)
        self.assertEqual(code, 0, err)
        head = self.git('rev-parse', 'HEAD')
        self.assertIn(f'applied, commit {head}', out)
        self.assertEqual(self.git('log', '-1', '--format=%s'), 'fix(tests): iteration 1, demo test checks a positive '
                                                               'number')
        self.assertEqual(self.git('status', '--porcelain'), '')
        result = self.repo.read('tmp/loop/iteration-1/proposals/P-1.apply.json')
        self.assertEqual((result['status'], result['commit'], result['test_result']['passed']), ('applied', head, True))

    def test_apply_command_refuses_a_patch_that_fails_git_apply_check(self):
        self.run_change(demo_patch('self.assertTrue(number)'))
        (self.repo.root / DEMO_FILE).write_text(DEMO_TESTS.replace('number, 0', 'number, 5'), encoding='utf-8')
        self.git('commit', '-q', '-am', 'other change')
        head = self.git('rev-parse', 'HEAD')
        code, _, err = self.apply(self.repo.root / 'tmp/loop/iteration-1/proposals/P-1.json')
        self.assertEqual(code, 1)
        self.assertIn('nothing applied: git apply --check', err)
        self.assertEqual(self.git('rev-parse', 'HEAD'), head)
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.assertEqual(self.repo.read('tmp/loop/iteration-1/proposals/P-1.apply.json')['status'], 'refused')

    def test_apply_command_refuses_a_patch_whose_test_fails(self):
        self.run_change(demo_patch('self.assertEqual(number, -1)'))
        code, _, err = self.apply(self.repo.root / 'tmp/loop/iteration-1/proposals/P-1.json')
        self.assertEqual(code, 1)
        self.assertIn('nothing applied: the tests of the change failed', err)
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.repo.head)
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.assertFalse((self.repo.root / 'tmp/loop/iteration-1/proposals/P-1.apply/tree').exists())

    def add_older_failure(self):
        head = 'class DemoTest(unittest.TestCase):\n'
        (self.repo.root / DEMO_FILE).write_text(
            DEMO_TESTS.replace(head, head + "    def test_old(self):\n        self.fail('the old fault')\n\n"), encoding='utf-8')
        self.git('commit', '-qam', 'An older fault')

    def test_apply_changes_true_applies_with_a_warning_for_an_older_failure(self):
        change, = self.run_change(demo_patch('self.assertTrue(number)'), options=('--apply-changes',), prepare=self.add_older_failure)
        self.assertEqual((change['status'], change['kept_as_proposal']), ('applied', []))
        self.assertEqual([(row['test'], row['with_patch']) for row in change['warnings']],
                         [('test_demo.DemoTest.test_old', 'AssertionError: the old fault')])
        self.assertIn('test_demo.DemoTest.test_old', (self.repo.root / 'tmp/loop/iteration-1/to-review.md').read_text(encoding='utf-8'))

    def test_a_named_test_that_did_not_run_refuses_a_change(self):
        for outcomes in ({'test_demo.A.setUpClass': 'error'}, {}):
            result = dict(passed=False, passed_count=1, returncode=1, reason='the tests failed', outcomes=dict(outcomes, **{'test_x.B.test_y': 'passed'}))
            self.assertEqual(improve.change_failures(self.repo.root, None, [], ['test_demo.A.test_z'], result, None), ([], 'the tests failed'))

    def test_apply_command_gives_a_warning_for_an_older_failure(self):
        self.run_change(demo_patch('self.assertTrue(number)  # See _loc' + 'al/notes.md'))
        self.add_older_failure()
        code, out, err = self.apply(self.repo.root / 'tmp/loop/iteration-1/proposals/P-1.json')
        self.assertEqual(code, 0, err)
        self.assertIn('applied, commit', out)
        self.assertIn('Warning: test_demo.DemoTest.test_old', err)
        self.assertIn(f'WARNING {DEMO_FILE}:', err)
        warning, private = self.repo.read('tmp/loop/iteration-1/proposals/P-1.apply.json')['warnings']
        self.assertEqual((warning['test'], warning['without_patch'], warning['with_patch']),
                         ('test_demo.DemoTest.test_old', 'AssertionError: the old fault', 'AssertionError: the old fault'))
        self.assertEqual(private['file'], DEMO_FILE)

    def test_apply_command_reverses_the_patch_after_a_failed_commit(self):
        self.run_change(demo_patch('self.assertTrue(number)'))
        self.failing_hook()
        code, _, err = self.apply(self.repo.root / 'tmp/loop/iteration-1/proposals/P-1.json')
        self.assertEqual(code, 1)
        self.assertIn('nothing applied: git commit', err)
        self.assertIn('the command reversed the patch', err)
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.repo.head)
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.assertEqual(self.repo.read('tmp/loop/iteration-1/proposals/P-1.apply.json')['status'], 'refused')

    def test_apply_command_refuses_uncommitted_changes_before_the_tests(self):
        self.run_change(demo_patch('self.assertTrue(number)'))
        (self.repo.root / DEMO_FILE).write_text(DEMO_TESTS.replace('import unittest', 'import unittest  # local'),
                                             encoding='utf-8')
        code, _, err = self.apply(self.repo.root / 'tmp/loop/iteration-1/proposals/P-1.json')
        self.assertEqual(code, 1)
        self.assertIn('nothing applied: the working tree holds uncommitted changes', err)
        result = self.repo.read('tmp/loop/iteration-1/proposals/P-1.apply.json')
        self.assertEqual(result['status'], 'refused')
        self.assertNotIn('test_result', result)
        self.assertFalse((self.repo.root / 'tmp/loop/iteration-1/proposals/P-1.apply').exists())
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.repo.head)

    def test_apply_command_refuses_a_proposal_without_test(self):
        self.run_change(demo_patch('self.assertTrue(number)'))
        path = self.repo.root / 'tmp/loop/iteration-1/proposals/P-1.json'
        proposal = json.loads(path.read_text(encoding='utf-8'))
        proposal['tests'] = []
        path.write_text(json.dumps(proposal), encoding='utf-8')
        code, _, err = self.apply(path)
        self.assertEqual(code, 2)
        self.assertIn('the key tests names no test', err)
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.repo.head)


SCHEMA_PATCH = """diff --git a/kb/demo.sql b/kb/demo.sql
--- a/kb/demo.sql
+++ b/kb/demo.sql
@@ -1,4 +1,4 @@
 CREATE TABLE a(
-  x TEXT
+  x TEXT,
+  y TEXT
 );
--- old comment
@@ -9,2 +10,2 @@
-CREATE TABLE b(z TEXT);
+CREATE TABLE b(w TEXT);
 -- end
diff --git a/kb/m.py b/kb/m.py
--- a/kb/m.py
+++ b/kb/m.py
@@ -1 +1 @@
-x = 1
+SQL = 'ALTER TABLE a DROP COLUMN y'
"""


STORED_KEY_PATCH = """--- a/kb/resource_private.py
+++ b/kb/resource_private.py
@@ -1,5 +1,4 @@
 SCHEMA = '''
 CREATE TABLE private_record(
-  note TEXT,
   record_id TEXT PRIMARY KEY
 );
--- a/kb/demo/checks.json
+++ b/kb/demo/checks.json
@@ -1 +1 @@
-{"as_of": "2026-12-01", "declaration": []}
+{"as_at": "2026-12-01", "declaration": []}
--- a/kb/demo/sources.jsonl
+++ b/kb/demo/sources.jsonl
@@ -1 +1 @@
-{"id": "S-1", "path": "s1.html"}
+{"id": "S-1", "file": "s1.html"}
--- a/kb/n.py
+++ b/kb/n.py
@@ -1,3 +1,3 @@
-value = row['old_key']
-record = {'status': 1}
-entry = dict(kind='a', count=2)
+value = row['new_key']
+record = {'state': 1}
+entry = dict(type='a', count=2)
"""
KEPT_KEY_PATCH = """--- a/kb/n.py
+++ b/kb/n.py
@@ -1,4 +1,4 @@
-record = {'status': 1}
-entry = dict(kind='a', count=2)
-  x TEXT
-value = row["name"]
+record = {'status': 2}
+entry = dict(kind='b', count=3)
+  x TEXT,
+value = row["name"].strip()
"""


class BuilderChangeUnitTest(unittest.TestCase):
    def test_patch_files_and_schema_reasons(self):
        parsed = improve.parse_patch(SCHEMA_PATCH)
        self.assertEqual(parsed['files'], ['kb/demo.sql', 'kb/m.py'])
        self.assertEqual(parsed['removed']['kb/demo.sql'], ['  x TEXT', '-- old comment', 'CREATE TABLE b(z TEXT);'])
        self.assertEqual(improve.schema_reasons(parsed), [
            "kb/demo.sql: the change removes or changes the line 'CREATE TABLE b(z TEXT);' (a table or a column)",
            "kb/m.py: the change adds the line \"SQL = 'ALTER TABLE a DROP COLUMN y'\" (removal or rename)"])
        added_column = improve.parse_patch(SCHEMA_PATCH.split('--- old comment')[0])
        self.assertEqual(improve.schema_reasons(added_column), [])
        self.assertEqual(improve.schema_reasons(improve.parse_patch(STORED_KEY_PATCH)), [
            "kb/resource_private.py: the change removes or changes the line 'note TEXT,' (a table or a column)",
            'kb/demo/checks.json: the change removes or renames the stored keys as_of',
            'kb/demo/sources.jsonl: the change removes or renames the stored keys path',
            'kb/n.py: the change removes or renames the stored keys old_key, status, kind'])
        self.assertEqual(improve.schema_reasons(improve.parse_patch(KEPT_KEY_PATCH)), [])
        def reasons(*lines):
            return improve.schema_reasons(dict(files=['a.py'], removed={}, added={'a.py': list(lines)}))
        for statement in ('ALTER TABLE t DROP COLUMN c', 'ALTER TABLE t DROP c', 'ALTER TABLE t RENAME COLUMN a TO b',
                          'ALTER TABLE t RENAME a TO b', 'ALTER TABLE t RENAME TO u', 'alter table main."t x" drop c',
                          'ALTER TABLE [t] DROP c', 'ALTER TABLE `t` RENAME a TO b',
                          "ALTER TABLE 't' DROP c", 'ALTER TABLE /*x*/ t DROP c', 'ALTER/**/TABLE t RENAME/* y */a TO b',
                          'DROP/*x*/TABLE t', 'ALTER TABLE {name} DROP {column}'):
            with self.subTest(statement=statement):
                [reason] = reasons(f"db.execute('{statement}')")
                self.assertIn(statement, reason)
        self.assertEqual(reasons('ALTER TABLE "t"', '  RENAME a TO b;'), [
            'a.py: the change adds the statement \'ALTER TABLE "t" RENAME a TO b\' (removal or rename)'])
        self.assertEqual(len(reasons('ALTER TABLE t', 'DROP COLUMN c;')), 1)
        self.assertEqual(len(reasons('ALTER TABLE t -- the name', 'DROP c;')), 1)
        self.assertEqual(reasons("ALTER TABLE 't' ADD c TEXT -- DROP c", 'ALTER TABLE /* DROP */ t ADD d TEXT'), [])
        self.assertEqual(reasons('ALTER TABLE t ADD COLUMN c TEXT;', 'ALTER TABLE t', 'ADD c TEXT', 'DROP'), [])
        self.assertEqual(improve.path_errors(['kb/x.py', 'tmp/a.json', '../b', '/c']), [
            'tmp/a.json: a path under tmp/ is no tracked file of a change', '../b: no path relative to the repository '
            'root', '/c: no path relative to the repository root'])
        self.assertEqual(improve.commit_message(2, ['kb/build.py'], 'review batches with source locations.\nMore.'),
                         'fix(kb): iteration 2, review batches with source locations')

    def test_commit_lock_and_explicit_path_list(self):
        repo = MeasureRepo()
        self.addCleanup(repo.close)
        git = ['git', '-C', str(repo.root)]
        for key, value in (('user.name', 'test'), ('user.email', 'test@example.org')):
            subprocess.run(git + ['config', key, value], check=True)
        (repo.root / 'a.txt').write_text('a\n', encoding='utf-8')
        (repo.root / 'b.txt').write_text('b\n', encoding='utf-8')
        subprocess.run(git + ['add', 'b.txt'], check=True)
        with self.assertRaises(ValueError):
            improve.commit_change(repo.root, ['tmp/x.json'], 'fix(kb): iteration 1, refused')
        done = []
        with improve.COMMIT_LOCK:
            thread = threading.Thread(target=lambda: done.append(
                improve.commit_change(repo.root, ['a.txt'], 'fix(a): iteration 1, file a')))
            thread.start()
            thread.join(timeout=0.5)
            self.assertTrue(thread.is_alive())
            self.assertEqual(done, [])
        thread.join(timeout=30)
        self.assertEqual(len(done), 1)
        show = subprocess.run(git + ['show', '--name-only', '--format=%s', 'HEAD'], check=True, capture_output=True,
                              text=True).stdout.split()
        self.assertEqual(show[-1], 'a.txt')
        self.assertNotIn('b.txt', show)
        status = subprocess.run(git + ['status', '--porcelain'], check=True, capture_output=True, text=True).stdout
        self.assertEqual(status.strip(), 'A  b.txt')

    def test_settings_flag_of_apply_changes(self):
        self.assertEqual(settings.APPLY_CHANGES, 'APPLY_CHANGES')
        self.assertTrue(settings.flag('APPLY_CHANGES', True, {'APPLY_CHANGES': 'false'}))
        self.assertTrue(settings.flag('APPLY_CHANGES', False, {'APPLY_CHANGES': ' True '}))
        self.assertFalse(settings.flag('APPLY_CHANGES', False, {'APPLY_CHANGES': ''}))
        self.assertFalse(settings.flag('APPLY_CHANGES', False, {}))
        with self.assertRaises(ValueError):
            settings.flag('APPLY_CHANGES', False, {'APPLY_CHANGES': '1'})
        with tempfile.TemporaryDirectory() as folder:
            env = Path(folder) / '.env'
            env.write_text('APPLY_CHANGES=true\n', encoding='utf-8')
            self.assertTrue(settings.flag('APPLY_CHANGES', False, settings.read_env(env)))


CLOSE_TARGET = [{'kind': 'checks', 'names': ['source.closure', 'tests.failure']}]
CLOSE_INPUT = [{'kind': 'open_work', 'checks': ['closure.entity_without_definition']}]
DELTA = ('source.closure.entity_without_definition', 'ex:Delta')
FAILURE = ('tests.failure', TEST_FAILURE)


def close_steps(change):
    """improve.STEP_FUNCTIONS with a step builder-change that returns no output and the step content-change change."""
    steps = dict(improve.STEP_FUNCTIONS)
    steps['builder-change'] = lambda context: {}
    steps['content-change'] = change
    return steps


class CloseAndReportTest(MeasureRepoTestCase):
    """Two iterations on the fixture repository. Iteration 1: the content change adds the meaning of ex:Delta with a
    passage of S-1 without extraction record and repairs the failing test. Iteration 2: the content change adds the
    extraction record of the edition of S-1 and brings the failing test back."""

    def setUp(self):
        super().setUp()
        for key, value in (('user.name', 'test'), ('user.email', 'test@example.org')):
            subprocess.run(['git', '-C', str(self.repo.root), 'config', key, value], check=True)

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.repo.root), *args], check=True, capture_output=True,
                              text=True).stdout.strip()

    def change(self, context):
        """The fixture step content-change of iteration 1 and iteration 2 (class text)."""
        test_file = self.repo.root / 'tests' / 'test_demo.py'
        with contextlib.closing(improve.ontology.open_db(self.repo.db, 'load')) as db:
            with db:
                if context['iteration'] == 1:
                    improve.ontology.load(db, dict(
                        meanings=[dict(meaning_id='mD', entity_id='ex:Delta', domain_id='demo',
                                       authority='domain_passage', definition='A delta thing.',
                                       passage_id='psg:S-1:0001')],
                        forms=[dict(meaning_id='mD', written_form='delta', language='en', form_type='canonical')]))
                    test_file.write_text(DEMO_TESTS.replace('self.assertEqual(number, 0)', 'self.assertTrue(number)'),
                                         encoding='utf-8')
                else:
                    db.execute('INSERT INTO src_extraction_record(edition_id,tool,tool_version,arguments,text_sha256,'
                               "extracted_on) VALUES ('ed:S-1','docling','1','--demo',?,'2026-12-01')", ('0' * 64,))
                    test_file.write_text(DEMO_TESTS, encoding='utf-8')
        return {}

    def run_iterations(self):
        entry = dict(kb='kb/demo', db='kb/demo/demo.sqlite3', build_out='_local/build', input=CLOSE_INPUT,
                     target=CLOSE_TARGET)
        iteration = self.repo.root / 'tmp' / 'iteration.json'
        iteration.parent.mkdir(exist_ok=True)
        iteration.write_text(json.dumps(dict(iterations=[entry, entry])), encoding='utf-8')
        run_config = self.repo.root / 'tmp' / 'run-config.json'
        run_config.write_text(json.dumps(fixture('run-config.json')), encoding='utf-8')
        argv = ['--iteration', str(iteration), '--run-config', str(run_config), '--out',
                str(self.repo.root / 'tmp/loop')]
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = improve.main(argv, root=self.repo.root, steps=close_steps(self.change), env={})
        return code, stderr.getvalue()

    def keys(self, records):
        return [(record['check'], record['item']) for record in records]

    def test_closed_finding_reopened_finding_and_item_open_without_cited_passage(self):
        code, err = self.run_iterations()
        self.assertEqual(code, 0, err)
        status = self.status()
        for iteration in (1, 2):
            for step in ('measure-after', 'close', 'report'):
                self.assertEqual(status[(iteration, step)], 'done', (iteration, step))
        first = self.repo.read('tmp/loop/iteration-1/close/close.json')
        self.assertEqual(self.keys(first['closed']), [FAILURE])
        self.assertEqual(first['closed'][0]['passages'], [])
        self.assertEqual([(item['check'], item['item'], item['cited']) for item in first['without_extracted_passage']],
                         [(*DELTA, ['psg:S-1:0001'])])
        self.assertEqual((first['reopened'], first['opened'], first['unmeasured']), ([], [], []))
        second = self.repo.read('tmp/loop/iteration-2/close/close.json')
        self.assertEqual(self.keys(second['closed']), [DELTA])
        self.assertEqual(second['closed'][0]['passages'], ['psg:S-1:0001'])
        self.assertEqual(self.keys(second['reopened']), [FAILURE])
        self.assertEqual((second['without_extracted_passage'], second['opened'], second['no_record']), ([], [], []))
        lines = {(line['check'], line['item']): line for line in self.repo.lines('tmp/loop/findings.jsonl')}
        self.assertEqual(sorted(lines), sorted([DELTA, FAILURE]))
        self.assertEqual({key: lines[DELTA][key] for key in ('status', 'closed_by', 'first_iteration')},
                         dict(status='closed', closed_by=2, first_iteration=1))
        self.assertEqual({key: lines[FAILURE][key] for key in ('status', 'closed_by', 'last_iteration')},
                         dict(status='reopened', closed_by=1, last_iteration=2))
        report = self.repo.read('tmp/loop/iteration-1/report.json')
        self.assertEqual(report['sections'], [key for key, _ in improve.REPORT_SECTIONS])
        self.assertEqual(list(report)[:len(improve.REPORT_SECTIONS)], report['sections'])
        self.assertEqual(self.keys(report['findings']['opened']), [FAILURE, DELTA])
        self.assertEqual(self.keys(report['findings']['closed']), [FAILURE])
        self.assertEqual(self.keys(report['findings']['without_extracted_passage']), [DELTA])
        self.assertIn(dict(step='close', check='closure.cited_extracted_passage', finding=DELTA[0], item=DELTA[1],
                           cited=['psg:S-1:0001'],
                           records=[dict(record='kb_meaning:mD', cited=['psg:S-1:0001'], extracted=[])]),
                      report['failed_checks']['checks'])
        self.assertEqual((report['measures']['before']['tests']['failures'],
                          report['measures']['after']['tests']['failures']), (2, 0))
        second_report = self.repo.read('tmp/loop/iteration-2/report.json')
        self.assertEqual(self.keys(second_report['findings']['closed']), [DELTA])
        self.assertEqual(self.keys(second_report['findings']['reopened']), [FAILURE])
        self.assertEqual(second_report['findings']['opened'], [])
        checks = second_report['failed_checks']['checks']
        self.assertIn(dict(step='measure-after', check='tests', failures=2, errors=0, unexpected_successes=0), checks)
        self.assertEqual([check for check in checks if check['step'] == 'close'], [])
        log = self.git('log', '--format=%s', f'{self.repo.head}..HEAD').splitlines()
        self.assertEqual(log, ['chore(kb): iteration 2, database of the knowledge base',
                               'chore(kb): iteration 1, database of the knowledge base'])
        self.assertEqual(self.git('show', '--name-only', '--format=', 'HEAD'), 'kb/demo/demo.sqlite3')
        self.assertEqual(second_report['identity']['commit_at_end'], self.git('rev-parse', 'HEAD'))
        self.assertEqual(second_report['identity']['database_commit']['status'], 'committed')
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.assertTrue(all(line['end'] for line in self.repo.lines('tmp/loop/iterations.jsonl')))
        text = (self.repo.root / 'tmp/loop/iteration-1/report.md').read_text(encoding='utf-8')
        headings = [line[3:] for line in text.splitlines() if line.startswith('## ')]
        self.assertEqual(headings, [f'{number}. {title}' for number, (_, title)
                                    in enumerate(improve.REPORT_SECTIONS, 1)])

    def test_unavailable_measure_after_closes_nothing(self):
        def change(context):
            (self.repo.root / '_local' / 'build' / 'build-state.json').unlink()
            self.repo.db.unlink()
            self.repo.db.write_bytes(b'')
            return {}

        target = [{'kind': 'checks', 'names': ['source.closure', 'build.closure']}]
        code, _, err = self.repo.run(target, CLOSE_INPUT, steps=close_steps(change))
        self.assertEqual(code, 0, err)
        close = self.repo.read('tmp/loop/iteration-1/close/close.json')
        self.assertEqual(close['closed'], [])
        self.assertEqual(sorted(self.keys(close['unmeasured'])),
                         [('build.closure.decision_without_review', DECISION_ITEM), DELTA])
        self.assertEqual({line['status'] for line in self.repo.lines('tmp/loop/findings.jsonl')}, {'not fixed'})
        report = self.repo.read('tmp/loop/iteration-1/report.json')
        unavailable = {(item['step'], item['measure']) for item in report['missing_inputs']['unavailable_measures']}
        self.assertEqual(unavailable, {('measure-after', 'gate'), ('measure-after', 'competency_queries'),
                                       ('measure-after', 'build_open_work')})
        errors = {item['measure']: item['error'] for item in report['missing_inputs']['unavailable_measures']}
        after = self.repo.read('tmp/loop/iteration-1/measure-after/measures.json')['errors']
        self.assertEqual(errors, dict(gate=after['gate'], competency_queries=after['gate'],
                                      build_open_work=after['build_state']))
        self.assertTrue(errors['build_open_work'].startswith('FileNotFoundError: '), errors)
        self.assertTrue(errors['gate'], errors)

    def test_measured_by_and_database_commit_outside_git(self):
        self.assertTrue(improve.measured_by('source.closure.entity_without_definition', ['source.closure']))
        self.assertTrue(improve.measured_by('tests.failure', ['tests']))
        self.assertTrue(improve.measured_by('build.closure.decision_without_review', ['build_open_work']))
        self.assertFalse(improve.measured_by('source.closure.entity_without_definition', ['source.closure_x', 'tests']))
        self.assertEqual(improve.commit_database(self.repo.root, self.repo.db, 1), dict(
            status='no change', commit=None, cause='the database kb/demo/demo.sqlite3 holds no uncommitted change'))
        local = self.repo.root / '_local' / 'kb.sqlite3'
        local.write_bytes(b'x')
        self.assertEqual(improve.commit_database(self.repo.root, local, 1), dict(
            status='not committed', commit=None, cause='_local/kb.sqlite3: a path under _local/ is no tracked file of a '
                                                        'change'))
        with (self.repo.root / '.gitignore').open('a', encoding='utf-8') as gitignore:
            gitignore.write('*.ignored.sqlite3\n')
        ignored = self.repo.kb / 'demo.ignored.sqlite3'
        ignored.write_bytes(b'x')
        self.assertEqual(improve.commit_database(self.repo.root, ignored, 1), dict(
            status='not committed', commit=None, cause='Git ignores the database kb/demo/demo.ignored.sqlite3'))
        added = self.repo.kb / 'new.sqlite3'
        added.write_bytes(b'x')
        self.assertEqual(improve.commit_database(self.repo.root, added, 1), dict(
            status='not committed', commit=None, cause='Git does not track the database kb/demo/new.sqlite3'))
        with tempfile.TemporaryDirectory() as folder:
            outside = Path(folder).resolve() / 'kb.sqlite3'
            outside.write_bytes(b'x')
            self.assertEqual(improve.commit_database(self.repo.root, outside, 1), dict(
                status='not committed', commit=None,
                cause=f'the database {outside} lies outside the repository {self.repo.root}'))
        self.repo.db.write_bytes(self.repo.db.read_bytes() + b'x')
        with mock.patch.object(improve, 'git', side_effect=OSError('no git')):
            self.assertEqual(improve.commit_database(self.repo.root, self.repo.db, 1), dict(
                status='not committed', commit=None, cause='Git is not available (no git)'))
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.repo.head)

    def write_open_work(self, items):
        """Write the open_work entries of the decision step with the item keys items into the build state of the
        fixture repository."""
        path = self.repo.root / '_local' / 'build' / 'build-state.json'
        state = json.loads(path.read_text(encoding='utf-8'))
        state['open_work'] = [dict(step='decision-review', check='closure.decision_without_review', item=item,
                                   row=item + ['reason'], file='x.json', reason='r', passages=[]) for item in items]
        path.write_text(json.dumps(state), encoding='utf-8')

    def test_resolved_open_work_closes_by_document_passage_and_item_without_record_stays_open(self):
        no_record = ['zeta', 'en', 'doc:S-9', 'keep']
        self.write_open_work([DECISION_ITEM, no_record])

        def change(context):
            self.write_open_work([])
            with contextlib.closing(improve.ontology.open_db(self.repo.db, 'load')) as db:
                with db:
                    db.execute('INSERT INTO src_extraction_record(edition_id,tool,tool_version,arguments,text_sha256,'
                               "extracted_on) VALUES ('ed:S-2','docling','1','--demo',?,'2026-12-01')", ('0' * 64,))
            return {}

        decision = 'build.closure.decision_without_review'
        code, _, err = self.repo.run([{'kind': 'checks', 'names': ['build.closure']}], CLOSE_INPUT,
                                     steps=close_steps(change))
        self.assertEqual(code, 0, err)
        close = self.repo.read('tmp/loop/iteration-1/close/close.json')
        self.assertEqual(self.keys(close['closed']), [(decision, DECISION_ITEM)])
        self.assertEqual(close['closed'][0]['passages'], ['psg:S-2:0001'])
        self.assertEqual(self.keys(close['no_record']), [(decision, no_record)])
        self.assertEqual((close['without_extracted_passage'], close['unmeasured']), ([], []))
        lines = {json.dumps(line['item']): line['status'] for line in self.repo.lines('tmp/loop/findings.jsonl')}
        self.assertEqual(lines, {json.dumps(DECISION_ITEM): 'closed', json.dumps(no_record): 'not fixed'})
        report = self.repo.read('tmp/loop/iteration-1/report.json')
        self.assertEqual(self.keys(report['findings']['no_record']), [(decision, no_record)])
        self.assertIn(dict(step='close', check='closure.record_of_item', finding=decision, item=no_record),
                      report['failed_checks']['checks'])

    def test_old_record_with_extracted_passage_keeps_finding_open_without_record_of_iteration(self):
        with contextlib.closing(improve.ontology.open_db(self.repo.db, 'load')) as db:
            with db:
                db.execute('INSERT INTO src_extraction_record(edition_id,tool,tool_version,arguments,text_sha256,'
                           "extracted_on) VALUES ('ed:S-1','docling','1','--demo',?,'2026-12-01')", ('0' * 64,))
                db.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,origin,passage_id) "
                           "VALUES ('f0','ex:Delta','rdfs:comment','An old delta note.','literal','asserted',"
                           "'psg:S-1:0001')")

        def change(context):
            # The finding disappears for another reason: the change removes the entity, and adds no record of ex:Delta.
            # A new run of the step verify-extraction on another day writes the dates and the tool version again.
            with contextlib.closing(improve.ontology.open_db(self.repo.db, 'load')) as db:
                with db:
                    db.execute("DELETE FROM kb_entity WHERE entity_id='ex:Delta'")
                    db.execute("UPDATE src_extraction_record SET extracted_on='2026-12-11',verified_on='2026-12-11',"
                               "tool_version='2',span_count=3 WHERE edition_id='ed:S-1'")
            return {}

        code, _, err = self.repo.run(CLOSE_TARGET, CLOSE_INPUT, steps=close_steps(change))
        self.assertEqual(code, 0, err)
        start = self.repo.read('tmp/loop/iteration-1/start/records-start.json')
        self.assertTrue(start['exists'])
        self.assertIn('kb_fact:f0', start['digests'])
        self.assertIn('src_extraction_record:ed:S-1', start['digests'])
        close = self.repo.read('tmp/loop/iteration-1/close/close.json')
        self.assertNotIn(DELTA, self.keys(close['closed']))
        self.assertEqual([(item['check'], item['item'], item['cause']) for item in close['no_iteration_record']],
                         [(*DELTA, 'no record of the item that the iteration added or changed')])
        self.assertEqual((close['without_extracted_passage'], close['no_record']), ([], []))
        lines = [line for line in self.repo.lines('tmp/loop/findings.jsonl') if (line['check'], line['item']) == DELTA]
        self.assertEqual([(line['status'], line['closed_by']) for line in lines], [('not fixed', None)])
        report = self.repo.read('tmp/loop/iteration-1/report.json')
        self.assertEqual(self.keys(report['findings']['no_iteration_record']), [DELTA])
        self.assertIn(dict(step='close', check='closure.record_of_iteration', finding=DELTA[0], item=DELTA[1],
                           cause='no record of the item that the iteration added or changed'),
                      report['failed_checks']['checks'])
        index = improve.RecordIndex(self.repo.db)
        try:
            unchanged = improve.closure_records(index, 'ex:Delta', start['digests'])
            added = improve.closure_records(index, 'ex:Delta', {})
            without_start = improve.closure_records(index, 'ex:Delta')
        finally:
            index.close()
        self.assertEqual(unchanged, [dict(record='kb_fact:f0', cited=['psg:S-1:0001'], extracted=['psg:S-1:0001'],
                                          changed=False)])
        self.assertEqual([record['changed'] for record in added], [True])
        self.assertEqual([record['changed'] for record in without_start], [False])
        with contextlib.closing(improve.ontology.open_db(self.repo.db, 'load')) as db:
            with db:
                db.execute("UPDATE src_extraction_record SET text_sha256=? WHERE edition_id='ed:S-1'", ('1' * 64,))
        index = improve.RecordIndex(self.repo.db)
        try:
            text_changed = improve.closure_records(index, 'ex:Delta', start['digests'])
        finally:
            index.close()
        self.assertEqual([record['changed'] for record in text_changed], [True])

    def test_item_with_one_record_without_extracted_passage_stays_open_and_report_lists_tasks(self):
        tasks = [dict(task_id='T-1', kind='content-change', difficulty_level=2, task_size=1, actual_size=1,
                      result='done', seconds=30, agent=dict(level=2)),
                 dict(task_id='T-2', kind='close', difficulty_level=0, task_size=1, actual_size=None, result='done',
                      seconds=12)]

        def change(context):
            with contextlib.closing(improve.ontology.open_db(self.repo.db, 'load')) as db:
                with db:
                    improve.ontology.load(db, dict(
                        meanings=[dict(meaning_id='mD', entity_id='ex:Delta', domain_id='demo',
                                       authority='domain_passage', definition='A delta thing.',
                                       passage_id='psg:S-1:0001')],
                        forms=[dict(meaning_id='mD', written_form='delta', language='en', form_type='canonical')]))
                    db.execute('INSERT INTO src_extraction_record(edition_id,tool,tool_version,arguments,text_sha256,'
                               "extracted_on) VALUES ('ed:S-1','docling','1','--demo',?,'2026-12-01')", ('0' * 64,))
                    db.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,origin,passage_id) "
                               "VALUES ('f1','ex:Delta','rdfs:comment','A delta note.','literal','asserted',"
                               "'psg:S-2:0001')")
            (self.repo.root / 'tmp/loop/iteration-1/tasks.jsonl').write_text(
                ''.join(json.dumps(task) + '\n' for task in tasks), encoding='utf-8')
            return {}

        code, _, err = self.repo.run(CLOSE_TARGET, CLOSE_INPUT, steps=close_steps(change))
        self.assertEqual(code, 0, err)
        close = self.repo.read('tmp/loop/iteration-1/close/close.json')
        self.assertNotIn(DELTA, self.keys(close['closed']))
        self.assertEqual([(item['check'], item['item'], item['cited'], item['records'])
                          for item in close['without_extracted_passage']],
                         [(*DELTA, ['psg:S-1:0001', 'psg:S-2:0001'],
                           [dict(record='kb_fact:f1', cited=['psg:S-2:0001'], extracted=[])])])
        lines = {(line['check'], line['item']): line['status'] for line in self.repo.lines('tmp/loop/findings.jsonl')}
        self.assertEqual(lines[DELTA], 'not fixed')
        report = self.repo.read('tmp/loop/iteration-1/report.json')
        listed = report['tasks']['tasks']
        self.assertEqual(listed[:2], [{key: task.get(key) for key in (
            'task_id', 'kind', 'difficulty_level', 'task_size', 'actual_size', 'result', 'seconds')} for task in tasks])
        self.assertEqual([(task['task_id'], task['difficulty_level'], task['result']) for task in listed[2:]],
                         [('measure-after', 1, 'done'), ('close', 1, 'done')])
        self.assertEqual({key: report['cost'][key] for key in ('agent_calls', 'task_seconds')},
                         dict(agent_calls=1, task_seconds=42 + sum(task['seconds'] for task in listed[2:])))


class GateResultTest(unittest.TestCase):
    def test_each_unchecked_question_is_a_defect_and_the_result_keeps_its_information(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'defects.json'
            path.write_text(json.dumps(dict(lists=dict(
                not_passed=[], no_level=[['CQ-1', 'FAIL']], without_block=[['CQ-2']],
                accepted_absence=[['CQ-3', 'no source']], skipped_definitions=[['d']]))), encoding='utf-8')
            check = dict(status='PASS', defects_file=str(path), information='INCOMPLETE', reason='2 questions')
            gate = improve.gate_measures({'source': {'cq': check, 'oops': dict(
                status='UNDETERMINED', defects_file=str(path), reason='no check')}})
            value = gate['checks']['source.cq']
            self.assertEqual((value['information'], value['reason']), ('INCOMPLETE', '2 questions'))
            self.assertEqual(gate['checks']['source.oops']['status'], 'UNDETERMINED')
            found, _ = improve.collect_defects(Path(folder), dict(gate=gate))
        cq = {(record['check'], record['cause']) for record in found.values()
              if record['check'].startswith('source.cq')}
        self.assertEqual(cq, {('source.cq.no_level', 'unclassified'), ('source.cq.without_block', 'unclassified')})

    def test_gate_result_without_the_new_keys_stays_readable(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'defects.json'
            path.write_text(json.dumps(dict(lists=dict(not_passed=[]))), encoding='utf-8')
            gate = improve.gate_measures({'source': {'cq': dict(status='PASS', defects_file=str(path))}})
        self.assertNotIn('information', gate['checks']['source.cq'])


class MatchingTest(unittest.TestCase):
    def test_build_step_of_finding(self):
        cases = [('build.closure.decision_without_review', 'content', 'decision-review'),
                 ('source.closure.untriaged_candidate', 'content', 'terms'),
                 ('source.closure.entity_without_definition', 'content', 'meanings'),
                 ('open_work.structure.class_without_superclass', 'content', 'facts'),
                 ('source.structure.class_outside_upper', 'content', 'checks'),
                 ('oops.pitfalls.P04', 'content', 'checks'),
                 ('source.cq.not_passed', 'unclassified', 'checks'),
                 ('derived.check_owl.errors', 'content', 'checks'),
                 ('tests.failure', 'builder', None)]
        for check, cause, step in cases:
            with self.subTest(check=check):
                self.assertEqual(improve.build_step_of(dict(check=check, cause=cause)), step)
        findings = [dict(check=check, cause=cause) for check, cause, _ in cases]
        self.assertEqual(improve.first_build_step(findings), 'terms')
        self.assertEqual(improve.first_build_step(findings[3:]), 'facts')
        self.assertIsNone(improve.first_build_step(findings[-1:]))

    def test_check_name_and_item_key_matching(self):
        self.assertTrue(improve.check_matches('source.closure.decision_without_review', 'source.closure'))
        self.assertTrue(improve.check_matches('build.closure.decision_without_review', 'closure.decision_without_review'))
        self.assertTrue(improve.check_matches('source.closure.decision_without_review', 'closure'))
        self.assertFalse(improve.check_matches('source.closure.decision_without_review', 'source.clos'))
        self.assertFalse(improve.check_matches('build.closure.decision_without_review', 'source.closure'))
        self.assertTrue(improve.item_matches(['gamma', 'en', 'doc:S-2', 'keep'], ['gamma', 'en']))
        self.assertTrue(improve.item_matches('ex:Alpha', 'ex:Alpha'))
        self.assertFalse(improve.item_matches(['gamma', 'en'], ['gamma', 'fr']))
        self.assertEqual(improve.test_file('test_demo.DemoTest.test_fails'), 'tests/test_demo.py')
        self.assertEqual(improve.test_file('unittest.loader._FailedTest.test_demo'), 'tests/test_demo.py')
        self.assertEqual(improve.test_id('test_b', 'test_demo.DemoTest'), 'test_demo.DemoTest.test_b')

    def test_inconsistent_check_owl_gives_one_finding_per_message(self):
        with tempfile.TemporaryDirectory() as temp:
            defects = Path(temp) / 'derived.check_owl.json'
            defects.write_text(json.dumps(dict(check='derived.check_owl', lists={})), encoding='utf-8')
            result = dict(derived=dict(check_owl=dict(asserted=3, closure=5, consistent=False,
                                                      errors=['disjoint classes share ex:Alpha'],
                                                      defects_file=str(defects))))
            checks = improve.gate_measures(result)['checks']
            self.assertEqual(checks['derived.check_owl'], dict(
                status=None, defects_file=str(defects), defects={}, consistent=False,
                errors=['disjoint classes share ex:Alpha']))
            found, measured = improve.collect_defects(Path(temp), dict(gate=dict(checks=checks)))
        self.assertEqual(measured, ['derived.check_owl'])
        self.assertEqual(list(found.values()), [dict(check='derived.check_owl.errors',
                                                     item='disjoint classes share ex:Alpha', cause='content',
                                                     measure='gate', rows=[['disjoint classes share ex:Alpha']])])
        finding = dict(list(found.values())[0], refs=dict(domains=[]))
        self.assertEqual(improve.in_target(finding, [{'kind': 'checks', 'names': ['derived.check_owl']}], {}), [0])


    def test_one_key_form_for_a_finding_of_a_list_item(self):
        item = ['gamma', 'en', 'doc:S-2']
        key = improve.pair_key('source.lexicon.term_without_entry', item)
        self.assertEqual(key, ('source.lexicon.term_without_entry', '["gamma", "en", "doc:S-2"]'))
        self.assertEqual(improve.pair_key('source.lexicon.term_without_entry', json.loads(json.dumps(item))), key)
        self.assertEqual(improve.finding_key('demo', 'source.lexicon.term_without_entry', item), ('demo', *key))
        with tempfile.TemporaryDirectory() as temp:
            defects = Path(temp) / 'source.lexicon.json'
            defects.write_text(json.dumps(dict(check='source.lexicon', lists={'term_without_entry': [item]})),
                               encoding='utf-8')
            checks = dict(checks={'source.lexicon': dict(status='failed', defects_file=str(defects))})
            found, _ = improve.collect_defects(Path(temp), dict(gate=checks))
        self.assertEqual(len(found), 1)
        for found_key, defect in found.items():
            self.assertEqual(found_key, improve.pair_key(defect['check'], defect['item']))


AGENT_PROMPT_FOLDER = ROOT / 'skills' / 'knowledge-curation' / 'agents'


def rows(check, count):
    return [dict(check=check, item=f'ex:I{number}') for number in range(count)]


class TaskLevelAndSizeTest(unittest.TestCase):
    """Task difficulty level and task size of fixture tasks (kb/IMPROVEMENT-LOOP.md, section "Task difficulty and task
    size")."""

    def setUp(self):
        self.config = fixture('run-config.json')
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)

    def test_task_size_from_item_count(self):
        self.assertEqual([improve.task_size(count) for count in (0, 1, 100, 101, 250, 251, 1000)],
                         [1, 1, 1, 2, 2, 3, 3])

    def test_each_prompt_file_states_initial_level_and_size(self):
        prompts = sorted(AGENT_PROMPT_FOLDER.glob('*.md'))
        self.assertTrue(prompts)
        for prompt in prompts:
            with self.subTest(prompt=prompt.name):
                values = improve.prompt_task_values(prompt)
                self.assertIn(values['level'], (1, 2, 3, 4))
                self.assertIn(values['size'], (1, 2, 3))
        self.assertEqual(improve.prompt_task_values('skills/knowledge-curation/agents/terms.md'),
                         dict(level=3, size=3))
        empty = self.temp / 'prompt.md'
        empty.write_text('# Prompt\n\nNo task line.\n', encoding='utf-8')
        with self.assertRaises(ValueError):
            improve.prompt_task_values(empty)

    def test_levels_and_sizes_of_content_change_tasks(self):
        files = dict(file='STEP.json', done_file=None)
        facts = improve.content_tasks('facts', rows('open_work.structure.class_without_superclass', 4),
                                      improve.build.AGENT_PROMPTS['facts'], self.config, files)
        terms = improve.content_tasks('terms', rows('source.closure.triage_rule_unchecked', 120),
                                      improve.build.AGENT_PROMPTS['terms'], self.config, files)
        meanings = improve.content_tasks('meanings', [], improve.build.AGENT_PROMPTS['meanings'], self.config, files)
        mixed = improve.content_tasks('terms', rows('source.closure.triage_rule_unchecked', 1)
                                      + rows('source.closure.untriaged_candidate', 1),
                                      improve.build.AGENT_PROMPTS['terms'], self.config, files)
        self.assertEqual([(task['task_id'], task['difficulty_level'], task['task_size'], task['actual_size'],
                           task['agent'], task['origin']) for task in facts + terms + meanings + mixed],
                         [('content-change.facts', 3, 1, {'rows': 4}, {'agent': 'level-3'}, 'runtime'),
                          ('content-change.terms', 2, 2, {'rows': 120}, {'agent': 'level-2'}, 'runtime'),
                          ('content-change.meanings', 3, 2, None, {'agent': 'level-3'}, 'prompt'),
                          ('content-change.terms', 3, 1, {'rows': 2}, {'agent': 'level-3'}, 'runtime')])

    def test_task_of_task_size_3_splits_into_tasks_of_task_size_1(self):
        tasks = improve.content_tasks('checks', rows('source.closure.entity_without_definition', 260),
                                      improve.build.AGENT_PROMPTS['checks'], self.config,
                                      dict(file='checks.json', done_file=None))
        self.assertEqual([(task['task_id'], task['task_size'], task['actual_size'], task['items'], task['split_of'])
                          for task in tasks],
                         [('content-change.checks.1', 1, {'rows': 100}, [0, 99], 'content-change.checks'),
                          ('content-change.checks.2', 1, {'rows': 100}, [100, 199], 'content-change.checks'),
                          ('content-change.checks.3', 1, {'rows': 60}, [200, 259], 'content-change.checks')])
        code_change = improve.make_task('builder-change.1', 'builder-change', 3, 3, None, self.config, 'prompt')
        self.assertEqual(improve.split_task(code_change, list(range(300)), 'rows'), [code_change])

    def test_levels_and_sizes_of_review_batches_and_windows(self):
        listed = 'triage rule url: URL part.'

        def batch(number, reasons):
            path = self.temp / f'batch-{number}.json'
            path.write_text(json.dumps(dict(decisions=[dict(reason=reason) for reason in reasons])), encoding='utf-8')
            return dict(input=str(path), output=str(self.temp / f'batch-{number}.out.json'), count=len(reasons))

        next_step = dict(step='decision-review', inputs=dict(batches=[
            batch(1, [listed, listed]), batch(2, [listed] + ['Part of a heading.'] * 149)]))
        with mock.patch.object(improve, 'rule_reasons', return_value={listed}):
            tasks = improve.next_tasks(next_step, self.config, self.temp / 'kb.sqlite3')
        window = dict(source_id='S-1', start_page=3, end_page=6, window_file=str(self.temp / 'w.pdf'),
                      output=str(self.temp / '1-3-1.json'), prompt='skills/knowledge-curation/agents/pdf.md')
        tasks += improve.next_tasks(dict(step='pdf', inputs=dict(windows=[window])), self.config, None)
        recoveries = [dict(source_id='S-1', output=str(self.temp / 'S-1' / 'recovery.json'), outputs=[
                          dict(window_file=str(self.temp / 'r1.pdf'), start_page=4, end_page=6),
                          dict(window_file=None, start_page=9, end_page=10)]),
                      dict(source_id='S-2', output=str(self.temp / 'S-2' / 'recovery.json'), outputs=[])]
        tasks += improve.next_tasks(dict(step='pdf-recovery', inputs=dict(
            recoveries=recoveries, prompt='skills/knowledge-curation/agents/pdf-recovery.md')), self.config, None)
        recovery = improve.prompt_task_values('skills/knowledge-curation/agents/pdf-recovery.md')
        self.assertEqual([(task['task_id'], task['difficulty_level'], task['task_size'], task['actual_size'],
                           task['agent'], task['done_file']) for task in tasks],
                         [('content-change.decision-review.batch-1', 2, 1, {'decisions': 2}, {'agent': 'level-2'},
                           str(self.temp / 'batch-1.out.json')),
                          ('content-change.decision-review.batch-2', 3, 2, {'decisions': 150}, {'agent': 'level-3'},
                           str(self.temp / 'batch-2.out.json')),
                          ('content-change.pdf.1-3-1', 3, 1, {'pages': 4}, {'agent': 'level-3'},
                           str(self.temp / '1-3-1.json')),
                          ('content-change.pdf-recovery.S-1', recovery['level'], 1, {'pages': 5},
                           self.config['difficulty_levels'][str(recovery['level'])],
                           str(self.temp / 'S-1' / 'recovery.json')),
                          ('content-change.pdf-recovery.S-2', recovery['level'], recovery['size'], None,
                           self.config['difficulty_levels'][str(recovery['level'])],
                           str(self.temp / 'S-2' / 'recovery.json'))])
        self.assertEqual([task['origin'] for task in tasks[-2:]], ['runtime', 'prompt'])
        self.assertIsNone(improve.review_batch_level([], {listed}))

    def test_code_change_escalates_after_an_earlier_iteration_and_level_without_agent(self):
        finding = dict(check='tests.failure', item='test_demo.DemoTest.test_fails', cause='builder')
        out = self.temp / 'loop'
        context = dict(out=out, iteration=1, folder=out / 'iteration-1' / 'builder-change', run_config=self.config)
        first = improve.builder_task(context, 1, finding)
        improve.record_tasks(out / 'iteration-1' / improve.TASKS_FILE, [dict(first, result='failed')])
        second = improve.builder_task(dict(context, iteration=2, folder=out / 'iteration-2' / 'builder-change'), 1,
                                      finding)
        other = improve.builder_task(dict(context, iteration=2), 2, dict(finding, item='test_demo.Other.test_x'))
        self.assertEqual([(task['difficulty_level'], task['task_size'], task['agent'], task['origin'])
                          for task in (first, second, other)],
                         [(3, 1, {'agent': 'level-3'}, 'initial'), (4, 1, {'agent': 'level-4'}, 'runtime'),
                          (3, 1, {'agent': 'level-3'}, 'initial')])
        for result, level in (('proposal', 3), (None, 3), ('applied', 4), ('no change', 4), ('no output', 4)):
            with self.subTest(result=result):
                improve.write_jsonl(out / 'iteration-1' / improve.TASKS_FILE, [dict(first, result=result)])
                task = improve.builder_task(dict(context, iteration=2), 1, finding)
                self.assertEqual(task['difficulty_level'], level)
        improve.write_jsonl(out / 'iteration-1' / improve.TASKS_FILE, [dict(first, result='failed')])
        config = copy.deepcopy(self.config)
        del config['difficulty_levels']['4']
        task = improve.builder_task(dict(context, iteration=2, run_config=config), 1, finding)
        self.assertEqual((task['agent'], task['error']),
                         (None, 'the run configuration holds no entry 4 of difficulty_levels'))

    def test_content_change_task_escalates_after_an_unsolved_earlier_task(self):
        out = self.temp / 'loop'
        prompt = improve.build.AGENT_PROMPTS['facts']
        items = rows('open_work.structure.class_without_superclass', 3)
        files = dict(file='facts.json', done_file=None)
        first = improve.content_tasks('facts', items, prompt, self.config, files)
        self.assertEqual(first[0]['findings'], [[item['check'], item['item']] for item in items])
        triage = improve.content_tasks('terms', rows('source.closure.triage_rule_unchecked', 2),
                                       improve.build.AGENT_PROMPTS['terms'], self.config, files)
        cases = (('done', items, 4), ('no output', items[:2], 4), ('proposal', items, 3), (None, items, 3),
                 ('done', items + rows('open_work.structure.other', 1), 3))
        for result, current, level in cases:
            with self.subTest(result=result, items=len(current)):
                improve.write_jsonl(out / 'iteration-1' / improve.TASKS_FILE,
                                    [dict(task, result=result) for task in first + triage])
                unsolved = improve.unsolved_items(out, 2, 'facts')
                task = improve.content_tasks('facts', current, prompt, self.config, files, unsolved)[0]
                self.assertEqual((task['difficulty_level'], task['agent']),
                                 (level, self.config['difficulty_levels'][str(level)]))
        improve.write_jsonl(out / 'iteration-1' / improve.TASKS_FILE, [dict(task, result='done') for task in triage])
        again = improve.content_tasks('terms', rows('source.closure.triage_rule_unchecked', 2),
                                      improve.build.AGENT_PROMPTS['terms'], self.config, files,
                                      improve.unsolved_items(out, 2, 'terms'))
        self.assertEqual(again[0]['difficulty_level'], 2)
        self.assertIn('4', improve.TASK_KIND_LEVELS['content-change'])
        split = improve.content_tasks('checks', rows('source.closure.entity_without_definition', 260),
                                      improve.build.AGENT_PROMPTS['checks'], self.config, files)
        self.assertEqual([len(task['findings']) for task in split], [100, 100, 60])

    def test_content_change_task_with_list_items_of_a_gate_defect_list(self):
        # A gate defect list gives an item as a list of cells (build.item_key): the check run of one iteration on a
        # real knowledge base selected 3 findings of derived.structure.type_from_domain_only with such items.
        out = self.temp / 'loop'
        prompt = improve.build.AGENT_PROMPTS['facts']
        items = [dict(check='derived.structure.type_from_domain_only', item=[f'ex:C{number}', 'rdfs:Class'])
                 for number in range(3)]
        files = dict(file='facts.json', done_file=None)
        first = improve.content_tasks('facts', items, prompt, self.config, files)
        self.assertEqual(first[0]['findings'], [[item['check'], item['item']] for item in items])
        self.assertEqual(first[0]['difficulty_level'], 3)
        improve.write_jsonl(out / 'iteration-1' / improve.TASKS_FILE, [dict(task, result='done') for task in first])
        unsolved = improve.unsolved_items(out, 2, 'facts')
        self.assertIn(improve.pair_key(items[0]['check'], list(items[0]['item'])), unsolved)
        task = improve.content_tasks('facts', items, prompt, self.config, files, unsolved)[0]
        self.assertEqual(task['difficulty_level'], improve.ESCALATED_LEVEL)

    def test_code_task_of_a_code_step(self):
        task = improve.code_task('findings', dict(findings='f.json', count=7, inside_target=3, opened=[1, 2],
                                                  flag=True), 'done', '2026-01-01T00:00:00Z', '2026-01-01T00:00:05Z',
                                 self.config)
        self.assertEqual(task, dict(task_id='findings', kind='findings', difficulty_level=1, task_size=1,
                                    actual_size={'findings': 7, 'inside_target': 3, 'opened': 2},
                                    agent={'agent': 'code'}, origin='code', result='done', seconds=5,
                                    started='2026-01-01T00:00:00Z'))
        config = copy.deepcopy(self.config)
        del config['difficulty_levels']['1']
        failed = improve.code_task('start', {}, 'failed', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', config)
        self.assertEqual((failed['actual_size'], failed['agent'], failed['result'], failed['seconds']),
                         (None, None, 'failed', 0))
        self.assertNotIn('error', failed)
        self.assertEqual(improve.CODE_STEPS, ('start', 'measure', 'findings', 'select', 'measure-after', 'close',
                                              'report'))

    def test_record_tasks_keeps_started_and_finish_tasks_sets_result(self):
        path = self.temp / 'loop' / 'iteration-1' / improve.TASKS_FILE
        done = self.temp / 'done.json'
        tasks = [improve.make_task('content-change.facts', 'content-change', 3, 1, {'rows': 4}, self.config,
                                   'runtime', done_file=str(done)),
                 improve.make_task('content-change.checks', 'content-change', 3, 1, {'rows': 3}, self.config,
                                   'runtime', done_file=str(self.temp / 'absent.json'))]
        improve.record_tasks(path, tasks)
        review = improve.make_task('content-change.decision-review', 'content-change', 3, 1, None, self.config,
                                   'prompt', done_file=None)
        lines = improve.read_jsonl(path)
        for line in lines:
            line['started'] = '2026-01-01T00:00:00Z'
        improve.write_jsonl(path, lines)
        again = improve.make_task('content-change.facts', 'content-change', 2, 1, {'rows': 4}, self.config, 'runtime',
                                  done_file=str(done))
        improve.record_tasks(path, [again], replace_prefix='content-change.checks')
        self.assertEqual([(line['task_id'], line['difficulty_level'], line['started'])
                          for line in improve.read_jsonl(path)],
                         [('content-change.facts', 2, '2026-01-01T00:00:00Z')])
        done.write_text('{}', encoding='utf-8')
        improve.record_tasks(path, [tasks[1], review])
        finished = {line['task_id']: line for line in improve.finish_tasks(path)}
        self.assertEqual((finished['content-change.decision-review']['result'],
                          finished['content-change.decision-review']['seconds']), ('no output', None))
        self.assertEqual(finished['content-change.facts']['result'], 'done')
        self.assertGreater(finished['content-change.facts']['seconds'], 0)
        self.assertEqual((finished['content-change.checks']['result'], finished['content-change.checks']['seconds']),
                         ('no output', None))


class InitialValuesRecordTest(unittest.TestCase):
    """kb/IMPROVEMENT-LOOP.md, section "Initial values": the record of the initial values and of the owner decision on
    them. The section lists the same values as kb/improve.py and the prompt files."""

    def setUp(self):
        text = (ROOT / 'kb' / 'IMPROVEMENT-LOOP.md').read_text(encoding='utf-8')
        start = text.index('\n### Initial values\n')
        end = text.find('\n## ', start + 1)
        self.section = text[start:end if end >= 0 else len(text)]

    def test_section_holds_an_owner_decision_line(self):
        lines = [line for line in self.section.splitlines() if line.startswith('Owner decision: ')]
        self.assertEqual(len(lines), 1)
        self.assertRegex(lines[0][len('Owner decision: '):], r'^(none\.|\d{4}-\d{2}-\d{2}: .+\.)$')

    def test_section_lists_the_values_of_the_code(self):
        lists = re.search(r'^- `LEVEL_2_LISTS`: (.+?)\. ', self.section, re.M)
        self.assertIsNotNone(lists)
        self.assertEqual(tuple(re.findall(r'`([^`]+)`', lists.group(1))), improve.LEVEL_2_LISTS)
        builder = re.search(r'^- `BUILDER_CHANGE_INITIAL`: initial task difficulty level ([1-4]), initial task size '
                            r'([1-3])\.$', self.section, re.M)
        self.assertIsNotNone(builder)
        self.assertEqual(dict(level=int(builder.group(1)), size=int(builder.group(2))),
                         improve.BUILDER_CHANGE_INITIAL)

    def test_section_lists_the_values_of_each_prompt_file(self):
        listed = {match.group(1): dict(level=int(match.group(2)), size=int(match.group(3)))
                  for match in re.finditer(r'^- `([^`]+\.md)`: initial task difficulty level ([1-4]), initial task '
                                           r'size ([1-3])\.$', self.section, re.M)}
        prompts = {prompt.name: improve.prompt_task_values(prompt)
                   for prompt in sorted(AGENT_PROMPT_FOLDER.glob('*.md'))}
        self.assertTrue(prompts)
        self.assertEqual(listed, prompts)


class ContentChangeTasksTest(MeasureRepoTestCase):
    def test_content_change_writes_the_tasks_of_its_agent_steps(self):
        write_build_state(self.repo)
        code, _, err = self.repo.run(FIXTURE_TARGET, FIXTURE_INPUT, steps=content_change_steps())
        self.assertEqual(code, 3, err)
        build_out = self.repo.root / '_local' / 'build'
        folder = self.repo.root / 'tmp/loop/iteration-1/content-change'
        lines = self.repo.lines('tmp/loop/iteration-1/tasks.jsonl')
        self.assertEqual([(task['task_id'], task['kind'], task['difficulty_level'], task['task_size'],
                           task['actual_size'], task['agent'], task['file'], task['done_file'], task['result'])
                          for task in lines if task['kind'] == 'content-change'],
                         [('content-change.facts', 'content-change', 3, 1, {'rows': 2}, {'agent': 'level-3'},
                           str(folder / 'facts.json'), str(build_out / 'agent-done' / 'facts.json'), None),
                          ('content-change.link', 'content-change', 3, 2, None, {'agent': 'level-3'},
                           str(folder / 'link.json'), str(build_out / 'agent-done' / 'link.json'), None),
                          ('content-change.checks', 'content-change', 3, 1, {'rows': 1}, {'agent': 'level-3'},
                           str(folder / 'checks.json'), str(build_out / 'agent-done' / 'checks.json'), None)])

    def test_code_steps_write_one_task_each(self):
        write_build_state(self.repo)
        steps = content_change_steps()

        def failed_select(context):
            raise ValueError('demo failure')
        code, _, err = self.repo.run(FIXTURE_TARGET, FIXTURE_INPUT, steps=dict(steps, select=failed_select))
        self.assertEqual(code, 3, err)
        lines = self.repo.lines('tmp/loop/iteration-1/tasks.jsonl')
        state = json.loads((self.repo.root / 'tmp/loop/state.json').read_text(encoding='utf-8'))
        findings = next(record['outputs'] for record in state['finished'] if record['step'] == 'findings')
        self.assertEqual([(task['task_id'], task['kind'], task['difficulty_level'], task['task_size'], task['agent'],
                           task['origin'], task['result']) for task in lines],
                         [(step, step, 1, 1, {'agent': 'code'}, 'code', result) for step, result in
                          (('start', 'done'), ('measure', 'done'), ('findings', 'done'), ('select', 'failed'))])
        self.assertEqual(lines[2]['actual_size'],
                         {'findings': findings['count'], 'inside_target': findings['inside_target'],
                          'imported': findings['imported'],
                          'opened': findings['opened'] if isinstance(findings['opened'], int)
                          else len(findings['opened']),
                          'reopened': findings['reopened'] if isinstance(findings['reopened'], int)
                          else len(findings['reopened']),
                          'reopened_other_target': findings['reopened_other_target']})
        self.assertIsNone(lines[3]['actual_size'])
        for line in lines:
            self.assertIsInstance(line['seconds'], int)
            self.assertGreaterEqual(line['seconds'], 0)

    def batch_state(self, build_out, batches):
        """Write into the build state the key next of a waiting step decision-review with the batch files batches
        (count of decisions of each batch)."""
        work = self.repo.root / '_local' / 'batches'
        work.mkdir(exist_ok=True)
        entries = []
        for number, count in enumerate(batches, 1):
            path = work / f'batch-{number}.json'
            path.write_text(json.dumps(dict(decisions=[dict(reason='Part of a heading.')] * count)), encoding='utf-8')
            entries.append(dict(input=str(path), output=str(work / f'batch-{number}.out.json'), count=count))
        state = json.loads((build_out / 'build-state.json').read_text(encoding='utf-8'))
        state['next'] = dict(step='decision-review', inputs=dict(batches=entries))
        (build_out / 'build-state.json').write_text(json.dumps(state), encoding='utf-8')

    def drop_content_change(self):
        """Remove the record of step content-change from DIR/state.json: the next call runs the step again."""
        path = self.repo.root / 'tmp/loop/state.json'
        state = json.loads(path.read_text(encoding='utf-8'))
        state['finished'] = [record for record in state['finished'] if record['step'] != 'content-change']
        state.pop('complete', None)
        path.write_text(json.dumps(state), encoding='utf-8')

    def test_waiting_step_batches_replace_the_step_task_and_resume_keeps_started(self):
        build_out = ContentChangeTest.interrupted_run(self)
        self.batch_state(build_out, (2, 150))
        tasks_file = 'tmp/loop/iteration-1/tasks.jsonl'
        with mock.patch.object(improve, 'rule_reasons', return_value=set()):
            code, _, err = self.repo.run(FIXTURE_TARGET, FIXTURE_INPUT, steps=content_change_steps())
        self.assertEqual(code, 3, err)
        self.assertNotIn((1, 'content-change'), self.status())
        self.assertEqual(self.repo.read('tmp/loop/state.json')['stopped_at']['waiting'],
                         [str(self.repo.root / '_local' / 'batches' / f'batch-{number}.out.json') for number in (1, 2)])
        lines = [line for line in self.repo.lines(tasks_file) if line['kind'] == 'content-change']
        self.assertEqual([(line['task_id'], line['difficulty_level'], line['task_size'], line['actual_size'])
                          for line in lines],
                         [('content-change.facts', 3, 1, {'rows': 2}), ('content-change.link', 3, 2, None),
                          ('content-change.checks', 3, 1, {'rows': 1}),
                          ('content-change.decision-review.batch-1', 3, 1, {'decisions': 2}),
                          ('content-change.decision-review.batch-2', 3, 2, {'decisions': 150})])
        fixed = '2026-01-01T00:00:00Z'
        all_lines = self.repo.lines(tasks_file)
        for line in all_lines:
            if line['kind'] == 'content-change':
                line['started'] = fixed
        improve.write_jsonl(self.repo.root / tasks_file, all_lines)
        self.drop_content_change()
        with mock.patch.object(improve, 'rule_reasons', return_value=set()):
            code, _, err = self.repo.run(FIXTURE_TARGET, FIXTURE_INPUT, steps=content_change_steps())
        self.assertEqual(code, 3, err)
        again = [line for line in self.repo.lines(tasks_file) if line['kind'] == 'content-change']
        self.assertEqual([(line['task_id'], line['started']) for line in again],
                         [(line['task_id'], fixed) for line in lines])
        self.batch_state(build_out, (2,))
        Path(json.loads((build_out / 'build-state.json').read_text(encoding='utf-8'))['next']['inputs']['batches'][0]
             ['input']).unlink()
        self.drop_content_change()
        code, _, err = self.repo.run(FIXTURE_TARGET, FIXTURE_INPUT, steps=content_change_steps())
        self.assertEqual(code, 3, err)
        self.assertNotIn((1, 'content-change'), self.status())
        review = (self.repo.root / 'tmp/loop/iteration-1/to-review.md').read_text(encoding='utf-8')
        self.assertIn('### Step content-change: tasks of the waiting build step', review)
        self.assertIn('FileNotFoundError', review)
        self.assertEqual(sorted(line['task_id'] for line in self.repo.lines(tasks_file)
                                if line['kind'] == 'content-change'), sorted(line['task_id'] for line in lines))


def write_agent_markers(build_out, steps):
    """Write the marker file BUILD_OUT/agent-done/STEP.json of each agent step of steps: the output of the agents of
    the step, without open work."""
    folder = build_out / improve.build.AGENT_DONE_DIR
    folder.mkdir(exist_ok=True)
    for step in steps:
        (folder / f'{step}.json').write_text(json.dumps(dict(step=step, open_work=[])), encoding='utf-8')


class IterationWorkflowTest(MeasureRepoTestCase):
    """Behavior of kb/improve.py that the workflow script of one iteration uses (item 9 of the implementation plan)."""

    def test_content_change_waits_at_agent_step_and_second_call_ends_with_report(self):
        build_out = write_build_state(self.repo)
        summary_file = self.repo.root / 'tmp/loop/iteration-1/content-change/content-change.json'
        steps = dict(improve.STEP_FUNCTIONS)
        steps['builder-change'] = lambda context: {}
        measure_after = improve.STEP_FUNCTIONS['measure-after']
        build_runs = []

        def counted(context):
            build_runs.append(json.loads(summary_file.read_text(encoding='utf-8'))['build_runs'])
            return measure_after(context)
        steps['measure-after'] = counted
        code, _, err = self.repo.run(FIXTURE_TARGET, FIXTURE_INPUT, steps=steps)
        self.assertEqual(code, 3, err)
        state = self.repo.read('tmp/loop/state.json')
        self.assertEqual(state['stopped_at'], dict(iteration=1, step='content-change',
                                                   waiting=[str(build_out / 'agent-done' / 'facts.json')]))
        self.assertNotIn((1, 'content-change'), self.status())
        self.assertNotIn((1, 'measure-after'), self.status())
        self.assertEqual(build_runs, [])
        self.assertFalse((self.repo.root / 'tmp/loop/iteration-1/measure-after/measures.json').exists())
        self.assertFalse((self.repo.root / 'tmp/loop/iteration-1/report.md').exists())
        build_state = json.loads((build_out / 'build-state.json').read_text(encoding='utf-8'))
        self.assertEqual((build_state['status'], build_state['next']['step']), ('waiting', 'facts'))
        pending = [line['task_id'] for line in self.repo.lines('tmp/loop/iteration-1/tasks.jsonl')
                   if line['kind'] == 'content-change' and line.get('step') == 'facts' and line['result'] is None]
        self.assertEqual(pending, ['content-change.facts'])
        write_agent_markers(build_out, ('facts', 'checks'))
        code, _, err = self.repo.run(FIXTURE_TARGET, FIXTURE_INPUT, steps=steps)
        self.assertEqual(code, 0, err)
        self.assertTrue(self.repo.read('tmp/loop/state.json')['complete'])
        self.assertEqual((self.status()[(1, 'content-change')], self.status()[(1, 'measure-after')]), ('done', 'done'))
        self.assertEqual(build_runs, [2])
        self.assertTrue((self.repo.root / 'tmp/loop/iteration-1/report.md').is_file())
        build_state = json.loads((build_out / 'build-state.json').read_text(encoding='utf-8'))
        self.assertEqual([entry['step'] for entry in build_state['reruns']], ['facts'])
        self.assertEqual(build_state['status'], 'complete')
        summary = json.loads(summary_file.read_text(encoding='utf-8'))
        self.assertEqual((summary['build_runs'], summary['resumed'], summary['returncode'], summary['build_status'],
                          summary['reruns_before']), (2, True, 0, 'complete', 0))
        self.assertNotIn('--rerun', summary['command'])

    def test_resume_after_a_wait_runs_no_build_while_an_agent_output_file_is_missing(self):
        build_out = ContentChangeTest.interrupted_run(self)
        write_agent_markers(build_out, ('facts',))
        code, _, err = self.repo.run(FIXTURE_TARGET, FIXTURE_INPUT, steps=content_change_steps())
        self.assertEqual(code, 3, err)
        self.assertEqual(self.repo.read('tmp/loop/state.json')['stopped_at']['waiting'],
                         [str(build_out / 'agent-done' / 'checks.json')])
        summary = self.repo.read('tmp/loop/iteration-1/content-change/content-change.json')
        self.assertEqual((summary['build_runs'], summary['next_step'], summary['resumed']), (2, 'checks', True))
        build_files = digests(build_out)
        code, _, err = self.repo.run(FIXTURE_TARGET, FIXTURE_INPUT, steps=content_change_steps())
        self.assertEqual(code, 3, err)
        self.assertNotIn((1, 'content-change'), self.status())
        self.assertEqual(digests(build_out), build_files)
        self.assertEqual(self.repo.read('tmp/loop/iteration-1/content-change/content-change.json')['build_runs'], 2)
        build_state = json.loads((build_out / 'build-state.json').read_text(encoding='utf-8'))
        self.assertEqual([entry['step'] for entry in build_state['reruns']], ['facts'])

    def test_calls_of_main_alone_wait_at_each_agent_step_and_record_its_tasks(self):
        """A workflow needs no code outside kb/improve.py for the wait: main with the step functions of
        improve.STEP_FUNCTIONS (measure-after included) waits at each agent step of kb/build.py, records the tasks of
        the waiting build step in tasks.jsonl and resumes kb/build.py without --rerun."""
        build_out = write_build_state(self.repo)
        steps = dict(improve.STEP_FUNCTIONS, **{'builder-change': lambda context: {}})
        self.assertIs(steps['measure-after'], improve.step_measure_after)
        marker = build_out / improve.build.AGENT_DONE_DIR

        def pending(step):
            return [line['done_file'] for line in self.repo.lines('tmp/loop/iteration-1/tasks.jsonl')
                    if line['kind'] == 'content-change' and line.get('step') == step and line['result'] is None]

        for wait in ('facts', 'checks'):
            code, _, err = self.repo.run(FIXTURE_TARGET, FIXTURE_INPUT, steps=steps)
            self.assertEqual(code, 3, err)
            self.assertEqual(self.repo.read('tmp/loop/state.json')['stopped_at'],
                             dict(iteration=1, step='content-change', waiting=[str(marker / f'{wait}.json')]))
            self.assertNotIn((1, 'measure-after'), self.status())
            self.assertTrue(pending(wait))
            self.assertEqual(set(pending(wait)), {str(marker / f'{wait}.json')})
            write_agent_markers(build_out, (wait,))
        code, _, err = self.repo.run(FIXTURE_TARGET, FIXTURE_INPUT, steps=steps)
        self.assertEqual(code, 0, err)
        self.assertEqual((self.status()[(1, 'content-change')], self.status()[(1, 'measure-after')]), ('done', 'done'))
        self.assertTrue((self.repo.root / 'tmp/loop/iteration-1/report.md').is_file())
        build_state = json.loads((build_out / 'build-state.json').read_text(encoding='utf-8'))
        self.assertEqual(([entry['step'] for entry in build_state['reruns']], build_state['status']),
                         (['facts'], 'complete'))
        summary = self.repo.read('tmp/loop/iteration-1/content-change/content-change.json')
        self.assertEqual((summary['build_runs'], summary['resumed']), (3, True))
        self.assertNotIn('--rerun', summary['command'])

    def test_waiting_tasks_with_the_context_of_the_workflow_records_the_batches(self):
        out = self.repo.root / 'tmp' / 'loop'
        batch = out / 'work' / 'batch-1.json'
        batch.parent.mkdir(parents=True)
        batch.write_text(json.dumps(dict(decisions=[dict(reason='r')] * 3)), encoding='utf-8')
        next_step = dict(step='decision-review', inputs=dict(batches=[dict(input=str(batch),
                                                                           output=str(out / 'work' / 'out-1.json'))]))
        context = dict(run_config=fixture('run-config.json'), out=out, iteration=1, step='content-change')
        with mock.patch.object(improve, 'rule_reasons', return_value=set()):
            tasks = improve.waiting_tasks(context, next_step, self.repo.db)
        self.assertEqual([task['task_id'] for task in tasks], ['content-change.decision-review.batch-1'])
        lines = self.repo.lines('tmp/loop/iteration-1/tasks.jsonl')
        self.assertEqual([(line['task_id'], line['step'], line['difficulty_level'], line['actual_size'],
                           line['done_file']) for line in lines],
                         [('content-change.decision-review.batch-1', 'decision-review', 3, {'decisions': 3},
                           str(out / 'work' / 'out-1.json'))])



GENERALIZATION = {'targets': ['kb/demo/sources.jsonl'], 'out': 'generalization'}
REVERT_SUBJECT = 'revert(tests): iteration 1, the generalization check failed, demo test checks a positive number'


def benchmark_stub(values, seen, returncodes=None):
    """A stub of improve.run_benchmark: it records the text of tests/test_demo.py of the copy tree by side (the last
    part of the folder) in seen and writes FOLDER/t/RUN/result.json with the measure values values[SIDE]."""
    def run(tree, targets, folder):
        side = Path(folder).name
        seen[side] = (Path(tree) / DEMO_FILE).read_text(encoding='utf-8')
        seen[f'{side}-targets'] = list(targets)
        run_dir = Path(folder) / 't' / '20261211T000000'
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / 'result.json').write_text(json.dumps(dict(run='20261211T000000', measures={
            code: dict(value=value) for code, value in values[side].items()})), encoding='utf-8')
        return dict(command=['stub'], returncode=(returncodes or {}).get(side, 0), output=str(folder))
    return run


def score_stub(root, profile, out, db, scorer=None):
    """Stub of the measure code: the values of benchmark_stub in the folder of the side."""
    side = Path(db).parent
    for path in side.glob('*/*/result.json'):
        target = Path(out) / path.relative_to(side)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    return dict(command=[], returncode=0, output=None)


class GeneralizationCheckTest(MeasureRepoTestCase):
    """Generalization check of step measure-after: an applied change, then kb/benchmark.py compare of the run folders
    before and after (stub of the benchmark runs, real compare command)."""

    def setUp(self):
        super().setUp()
        for key, value in (('user.name', 'test'), ('user.email', 'test@example.org')):
            subprocess.run(['git', '-C', str(self.repo.root), 'config', key, value], check=True)
        self.folder = self.repo.root / 'tmp/loop/iteration-1/builder-change'

    git = BuilderChangeTest.git
    deliver = BuilderChangeTest.deliver

    def run_check(self, values, returncodes=None, last_step='measure-after'):
        steps = builder_steps()
        steps['measure-after'] = improve.STEP_FUNCTIONS['measure-after']
        if last_step == 'report':
            steps.update(close=improve.STEP_FUNCTIONS['close'], report=improve.STEP_FUNCTIONS['report'])
        options = ('--apply-changes',)
        code, _, err = self.repo.run(FILES_TARGET, SOURCE_INPUT, steps=steps, options=options,
                                     generalization=GENERALIZATION)
        self.assertEqual(code, 3, err)
        self.deliver(demo_patch('self.assertTrue(number)'))
        seen = {}
        with mock.patch.object(improve, 'run_benchmark', benchmark_stub(values, seen, returncodes)), \
                mock.patch.object(improve, 'run_probe_benchmark', score_stub):
            code, _, err = self.repo.run(FILES_TARGET, SOURCE_INPUT, steps=steps, options=options,
                                         generalization=GENERALIZATION)
        self.assertEqual(code, 0 if last_step == 'report' else 3, err)
        self.assertEqual(self.status()[(1, 'measure-after')], 'done')
        changes = self.repo.read('tmp/loop/iteration-1/builder-change/builder-change.json')['changes']
        return self.repo.read('tmp/loop/generalization/generalization.json'), changes, seen

    def test_failed_check_reverts_the_applied_change_into_a_proposal(self):
        before = dict(M1=2, M2=0.5, M3=0.5, M4=1, M5=0.5)
        check, changes, seen = self.run_check(dict(before=before, after=dict(before, M1=3, M3=0.6)),
                                              last_step='report')
        self.assertEqual((check['status'], check['worse']), ('failed', ['M1']))
        self.assertIn('self.assertEqual(number, 0)', seen['before'])
        self.assertIn('self.assertTrue(number)', seen['after'])
        self.assertEqual(seen['before-targets'], [str(self.repo.root / 'kb/demo/sources.jsonl')])
        self.assertFalse((self.repo.root / 'tmp/loop/generalization/trees/before').exists())
        self.assertFalse((self.repo.root / 'tmp/loop/generalization/trees/after').exists())
        counts = {side: self.repo.read(f'tmp/loop/generalization/{side}/score/tests.json') for side in ('before', 'after')}
        self.assertEqual(counts['after']['failures'], 0)
        self.assertGreater(counts['before']['failures'], 0)
        head = self.git('rev-parse', 'HEAD')
        self.assertEqual(self.git('log', '-1', '--format=%s', head), REVERT_SUBJECT)
        self.assertEqual(self.git('log', '-1', '--format=%s', 'HEAD^'), 'fix(tests): iteration 1, demo test checks '
                                                                        'a positive number')
        self.assertEqual(self.git('show', '--name-only', '--format=', 'HEAD'), DEMO_FILE)
        self.assertEqual((self.repo.root / DEMO_FILE).read_text(encoding='utf-8'), DEMO_TESTS)
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.assertEqual([(change['status'], change['revert_commit'], change['kept_as_proposal'][-1])
                          for change in changes], [('proposal', head, 'the generalization check failed')])
        self.assertEqual(check['reverted'], [dict(number=1, commit=changes[0]['commit'], revert_commit=head,
                                                  proposal=changes[0]['proposal'], error=None)])
        self.assertEqual(self.repo.read('tmp/loop/iteration-1/builder-change/changes/1.result.json')['status'],
                         'proposal')
        proposal = self.repo.read('tmp/loop/iteration-1/proposals/P-1.json')
        self.assertEqual((proposal['files'], proposal['tests'], proposal['finding']),
                         ([DEMO_FILE], [TEST_FAILURE], [['tests.failure', TEST_FAILURE]]))
        self.assertEqual(Path(proposal['patch']).read_text(encoding='utf-8'), demo_patch('self.assertTrue(number)'))
        tasks = {task['task_id']: task for task in self.repo.lines('tmp/loop/iteration-1/tasks.jsonl')}
        self.assertEqual(tasks['builder-change.1']['result'], 'proposal')
        self.assertEqual((tasks['builder-change.1.revert']['kind'], tasks['builder-change.1.revert']['difficulty_level'],
                          tasks['builder-change.1.revert']['commit']), ('commit', 1, head))
        review = (self.repo.root / 'tmp/loop/iteration-1/to-review.md').read_text(encoding='utf-8')
        self.assertIn('### Step measure-after: generalization check failed', review)
        report = self.repo.read('tmp/loop/iteration-1/report.json')
        self.assertEqual(report['changes_and_proposals']['generalization']['status'], 'failed')
        self.assertEqual([change['status'] for change in report['changes_and_proposals']['builder_changes']],
                         ['proposal'])
        self.assertIn(str(self.repo.root / 'tmp/loop/iteration-1/proposals/P-1.json'),
                      report['changes_and_proposals']['proposals'])
        self.assertIn(dict(step='measure-after', check='generalization', worse=['M1']),
                      report['failed_checks']['checks'])

    def test_passed_check_keeps_the_applied_change(self):
        before = dict(M1=2, M2=0.5, M3=0.5, M4=1, M5=0.5)
        check, changes, _ = self.run_check(dict(before=before, after=dict(before, M1=1, M2=0.7)))
        self.assertEqual((check['status'], check['worse'], check['reverted']), ('passed', [], []))
        moves = {entry['code']: entry['move'] for entry in check['compare']['measures'] + check['compare']['tests']}
        self.assertEqual(moves, dict(M1='better', M2='better', M3='same', M4='same', M5='same',
                                     **{'tests.failures': 'better', 'tests.errors': 'same'}))
        self.assertEqual([change['status'] for change in changes], ['applied'])
        self.assertEqual(self.git('rev-parse', 'HEAD'), changes[0]['commit'])
        self.assertFalse((self.repo.root / 'tmp/loop/iteration-1/proposals').exists())

    def test_failed_benchmark_run_gives_unavailable_and_reverts_nothing(self):
        before = dict(M1=2)
        check, changes, _ = self.run_check(dict(before=before, after=dict(M1=9)), returncodes=dict(after=2))
        self.assertEqual((check['status'], check['compare'], check['reverted']), ('unavailable', None, []))
        self.assertIn('after: kb/benchmark.py run exit code 2', check['errors'][0])
        self.assertEqual([change['status'] for change in changes], ['applied'])
        self.assertEqual(self.git('rev-parse', 'HEAD'), changes[0]['commit'])
        review = (self.repo.root / 'tmp/loop/iteration-1/to-review.md').read_text(encoding='utf-8')
        self.assertIn('### Step measure-after: generalization check unavailable', review)

    def test_earlier_run_folder_moves_aside_before_the_run(self):
        side = self.repo.root / 'tmp/loop/generalization/after'
        side.mkdir(parents=True)
        (side / 'kb.sqlite3').write_text('earlier', encoding='utf-8')
        seen = {}
        stub = benchmark_stub(dict(before=dict(M1=2), after=dict(M1=2)), seen)

        def run(tree, targets, folder):
            seen[f'{Path(folder).name}-earlier-db'] = (Path(folder) / 'kb.sqlite3').exists()
            return stub(tree, targets, folder)
        check = self.run_check_with(run)
        moved = Path(check['moved_aside']['after'])
        self.assertEqual(moved.parent, self.repo.root / 'tmp/loop/generalization/moved-aside')
        self.assertEqual((moved / 'kb.sqlite3').read_text(encoding='utf-8'), 'earlier')
        self.assertFalse(seen['after-earlier-db'])
        self.assertNotIn('before', check['moved_aside'])
        self.assertEqual(check['status'], 'passed')

    def run_check_with(self, run):
        steps = builder_steps()
        steps['measure-after'] = improve.STEP_FUNCTIONS['measure-after']
        options = ('--apply-changes',)
        code, _, err = self.repo.run(FILES_TARGET, SOURCE_INPUT, steps=steps, options=options,
                                     generalization=GENERALIZATION)
        self.assertEqual(code, 3, err)
        self.deliver(demo_patch('self.assertTrue(number)'))
        with mock.patch.object(improve, 'run_benchmark', run), \
                mock.patch.object(improve, 'run_probe_benchmark', score_stub):
            code, _, err = self.repo.run(FILES_TARGET, SOURCE_INPUT, steps=steps, options=options,
                                         generalization=GENERALIZATION)
        self.assertEqual(code, 3, err)
        return self.repo.read('tmp/loop/generalization/generalization.json')

    def test_check_without_stub_on_a_markdown_target_gives_passed(self):
        listed = subprocess.run(['git', '-C', str(ROOT), 'ls-files', 'kb'], check=True, capture_output=True,
                                text=True).stdout.split()
        for name in listed:
            if len(Path(name).parts) == 2:
                shutil.copyfile(ROOT / name, self.repo.root / name)
        (self.repo.kb / 'probe.md').write_text('# Pump\n\nA pump is a machine that moves a fluid.\n\n## Valve\n\n'
                                               'A valve is a device that controls the flow of a fluid.\n',
                                               encoding='utf-8')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'code of kb')
        generalization = dict(targets=['kb/demo/probe.md'], out='generalization')
        steps = builder_steps()
        steps['measure-after'] = improve.STEP_FUNCTIONS['measure-after']
        options = ('--apply-changes',)
        code, _, err = self.repo.run(FILES_TARGET, SOURCE_INPUT, steps=steps, options=options,
                                     generalization=generalization)
        self.assertEqual(code, 3, err)
        self.deliver(demo_patch('self.assertTrue(number)'))
        code, _, err = self.repo.run(FILES_TARGET, SOURCE_INPUT, steps=steps, options=options,
                                     generalization=generalization)
        self.assertEqual(code, 3, err)
        check = self.repo.read('tmp/loop/generalization/generalization.json')
        self.assertEqual(check['errors'], [])
        self.assertIn(check['status'], ('passed', 'failed'))
        self.assertEqual((check['status'], check['worse'], check['unavailable']), ('passed', [], []))
        self.assertEqual((check['scorer'], check['scorer_changed']), ('kb/benchmark.py of iteration/demo-1', False))
        for side in ('before', 'after'):
            self.assertEqual(check['runs'][side]['returncode'], 0)
            self.assertTrue((self.repo.root / 'tmp/loop/generalization' / side / 'kb.sqlite3').is_file())
        moves = {entry['code']: entry['move'] for entry in check['compare']['measures']}
        self.assertEqual(check['not_measured'], sorted(code for code, move in moves.items()
                                                       if move == improve.NOT_MEASURED))
        self.assertEqual([change['status'] for change in
                          self.repo.read('tmp/loop/iteration-1/builder-change/builder-change.json')['changes']],
                         ['applied'])

    def test_scorer_files_hold_the_imports_of_the_measure_code(self):
        files = improve.scorer_files(ROOT)
        self.assertTrue({'kb/benchmark.py', 'kb/ontology.py', 'kb/passages.py', 'kb/owl2rl.py'} <= set(files))
        self.assertNotIn('kb/improve.py', files)

    def test_commit_of_patch_separates_equal_subjects(self):
        def commit(number):
            text = (self.repo.root / DEMO_FILE).read_text(encoding='utf-8')
            return self.commit_demo(number, text + f'# {number}\n', 'equal subject')
        first, second = commit(1), commit(2)
        subject, patches = improve.commit_message(1, [DEMO_FILE], 'equal subject'), self.folder / 'changes'

        def found(number, excluded=()):
            return improve.commit_of_patch(self.repo.root, patches / f'{number}.patch', [DEMO_FILE], subject,
                                           self.repo.head, excluded)
        self.git('commit', '-q', '--allow-empty', '-m', 'commit of another writer')
        self.assertEqual((found(1), found(2)), (first['commit'], second['commit']))
        self.assertIsNone(found(2, {second['commit']}))
        self.git('reset', '-q', '--hard', first['commit'])
        self.assertIsNone(found(2))

    def test_benchmark_command_of_the_check(self):
        command = improve.benchmark_command('/t', ['/a.pdf', '/b.pdf'], Path('/o/after'))
        self.assertEqual(command[1:], ['-B', '/t/kb/benchmark.py', 'run', '--targets', '/a.pdf', '/b.pdf', '--out',
                                       '/o/after', '--db', '/o/after/kb.sqlite3', '--no-agents'])

    def test_compare_without_result_gives_unavailable_and_reverts_nothing(self):
        check, changes, _ = self.run_check(dict(before=dict(M1=2, M2=0.5), after=dict(M1=2)))
        self.assertEqual((check['status'], check['worse'], check['unavailable'], check['reverted']),
                         ('unavailable', [], ['M2'], []))
        self.assertIsNone(check['compare']['passed'])
        self.assertIn('compare: no result', check['errors'][0])
        self.assertEqual(check['not_measured'], ['M3', 'M4', 'M5'])
        self.assertEqual([change['status'] for change in changes], ['applied'])
        self.assertEqual(self.git('rev-parse', 'HEAD'), changes[0]['commit'])

    def commit_demo(self, number, text, reason):
        """Commit tests/test_demo.py with the text text and write the change file K.json with its patch and the
        entry of builder-change.json of an applied change number."""
        path = self.repo.root / DEMO_FILE
        old = path.read_text(encoding='utf-8')
        patch = ''.join(difflib.unified_diff(old.splitlines(keepends=True), text.splitlines(keepends=True),
                                             f'a/{DEMO_FILE}', f'b/{DEMO_FILE}'))
        path.write_text(text, encoding='utf-8')
        self.git('commit', '-q', '-m', improve.commit_message(1, [DEMO_FILE], reason), '--', DEMO_FILE)
        changes = self.folder / 'changes'
        changes.mkdir(parents=True, exist_ok=True)
        (changes / f'{number}.patch').write_text(patch, encoding='utf-8')
        (changes / f'{number}.json').write_text(json.dumps(dict(
            finding=[['tests.failure', TEST_FAILURE]], patch=str(changes / f'{number}.patch'), tests=[TEST_FAILURE],
            reason=reason, evidence=[], cause=FIX_CAUSE)), encoding='utf-8')
        return dict(number=number, status='applied', commit=self.git('rev-parse', 'HEAD'), files=[DEMO_FILE],
                    change=str(changes / f'{number}.json'), test_result=None, reason=reason)

    def test_two_changes_of_one_file_revert_from_the_newest_commit(self):
        first = DEMO_TESTS.replace('self.assertEqual(number, 0)', 'self.assertTrue(number)')
        changes = [self.commit_demo(1, first, 'demo test checks a true number'),
                   self.commit_demo(2, first.replace('self.assertTrue(number)', 'self.assertGreater(number, 0)'),
                                    'demo test checks a positive number')]
        summary = self.folder / 'builder-change.json'
        summary.write_text(json.dumps(dict(changes=changes)), encoding='utf-8')
        context = dict(root=self.repo.root, iteration=1, out=self.repo.root / 'tmp/loop',
                       outputs={'builder-change': {'builder_change': str(summary)}, 'start': {'tag': self.repo.head}},
                       run_config={'difficulty_levels': {'1': {'agent': 'level-1'}}})
        folder = self.repo.root / 'tmp/loop/generalization'
        records = improve.revert_applied_changes(context, folder)
        self.assertEqual([(record['number'], record['error']) for record in records], [(2, None), (1, None)])
        self.assertEqual((self.repo.root / DEMO_FILE).read_text(encoding='utf-8'), DEMO_TESTS)
        self.assertEqual(self.git('status', '--porcelain'), '')
        subjects = self.git('log', '-2', '--format=%s').splitlines()
        self.assertEqual(subjects, [improve.revert_message(1, changes[0]), improve.revert_message(1, changes[1])])
        written = json.loads(summary.read_text(encoding='utf-8'))['changes']
        self.assertEqual([change['status'] for change in written], ['proposal', 'proposal'])
        for number in (1, 2):
            self.assertTrue((self.repo.root / f'tmp/loop/iteration-1/proposals/P-{number}.json').is_file())
        # Resume after an interruption before the write of builder-change.json: change 2 holds the status applied
        # again; its revert commit is not the last commit. The command takes this commit and applies no reverse diff.
        head = self.git('rev-parse', 'HEAD')
        written[1].update(status='applied')
        summary.write_text(json.dumps(dict(changes=written)), encoding='utf-8')
        records = improve.revert_applied_changes(context, folder)
        self.assertEqual([(record['number'], record['revert_commit'], record['error']) for record in records],
                         [(2, self.git('rev-parse', 'HEAD^'), None)])
        self.assertEqual(self.git('rev-parse', 'HEAD'), head)

    def test_resume_after_the_revert_runs_no_benchmark_and_keeps_the_revert(self):
        before = dict(M1=2, M2=0.5, M3=0.5, M4=1, M5=0.5)
        check, changes, _ = self.run_check(dict(before=before, after=dict(before, M1=3)))
        head = self.git('rev-parse', 'HEAD')
        self.assertEqual(check['status'], 'failed')
        self.assertEqual(check['head'], changes[0]['commit'])
        # Interruption after the revert commit and before the write of builder-change.json and of the step record.
        state = self.repo.read('tmp/loop/state.json')
        state['finished'] = [record for record in state['finished'] if record['step'] != 'measure-after']
        (self.repo.root / 'tmp/loop/state.json').write_text(json.dumps(state), encoding='utf-8')
        path = self.repo.root / 'tmp/loop/iteration-1/builder-change/builder-change.json'
        summary = json.loads(path.read_text(encoding='utf-8'))
        for change in summary['changes']:
            for key in ('proposal', 'revert_commit', 'revert_message'):
                change.pop(key)
            change.update(status='applied', kept_as_proposal=change['kept_as_proposal'][:-1])
        path.write_text(json.dumps(summary), encoding='utf-8')
        check_file = self.repo.root / 'tmp/loop/generalization/generalization.json'
        check_file.write_text(json.dumps(dict(check, reverted=[])), encoding='utf-8')
        seen = {}
        steps = builder_steps()
        steps['measure-after'] = improve.STEP_FUNCTIONS['measure-after']
        with mock.patch.object(improve, 'run_benchmark', benchmark_stub(dict(before=before, after=before), seen)):
            code, _, err = self.repo.run(FILES_TARGET, SOURCE_INPUT, steps=steps, options=('--apply-changes',),
                                         generalization=GENERALIZATION)
        self.assertEqual(code, 3, err)
        self.assertEqual(seen, {})
        self.assertEqual(self.git('rev-parse', 'HEAD'), head)
        check = self.repo.read('tmp/loop/generalization/generalization.json')
        self.assertEqual((check['status'], [record['revert_commit'] for record in check['reverted']]),
                         ('failed', [head]))
        changes = self.repo.read('tmp/loop/iteration-1/builder-change/builder-change.json')['changes']
        self.assertEqual([(change['status'], change['revert_commit']) for change in changes], [('proposal', head)])


class RealBenchmarkRunTest(unittest.TestCase):
    """The commands of the generalization check without stub: run_benchmark of the repository tree builds the database
    of each side from a Markdown target (kb/benchmark.py run, code steps of kb/build.py), and compare_runs gives a
    result (passed true or false)."""

    def test_two_runs_of_the_check_give_passed_or_failed(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            target = folder / 'probe.md'
            target.write_text('# Pump\n\nA pump is a machine that moves a fluid.\n', encoding='utf-8')
            runs = {side: improve.run_benchmark(ROOT, [str(target)], folder / side) for side in ('before', 'after')}
            for side, run in runs.items():
                self.assertEqual(run['returncode'], 0, Path(run['output']).read_text(encoding='utf-8'))
                self.assertTrue((folder / side / 'kb.sqlite3').is_file())
            result = improve.compare_runs(folder / 'before', folder / 'after')
        self.assertIn(result['passed'], (True, False))
        self.assertEqual((result['passed'], result['worse'], result['unavailable']), (True, [], []))


if __name__ == '__main__':
    unittest.main()
