"""scripts/part_end.py: the end of a part in a fixed order, with a stop at each absent proof. Each case uses its own Git
repository and its own log."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PROGRAM = ROOT / 'scripts/part_end.py'
LOGBOOK = ROOT / 'skills/verified-improvement/logbook.py'
STEPS = ['copy', 'digests', 'held-out', 'suite', 'repeat', 'tag', 'log', 'plan']
RUNNER = [sys.executable, '-B', '{root}/scripts/run_tests.py']
PASSED = "print('Ran 3 tests in 0.001s'); print('OK')"


class PartEndTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.root, self.out = self.base / 'work', self.base / 'out'
        for name in ('home', 'temporary'):
            (self.base / name).mkdir()
        self.env = dict(os.environ, HOME=str(self.base / 'home'), XDG_CONFIG_HOME=str(self.base / 'config'),
                        TMPDIR=str(self.base / 'temporary'))
        for name, text in {'program.py': 'LIMIT = 1\n', 'kb/demo/demo.sqlite3': 'database', '.gitignore': '_local/\ntmp/\n'}.items():
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text(text)
        self.git('init', '-q')
        self.git('config', 'user.name', 'Local Person')
        self.git('config', 'user.email', 'person@example.org')
        self.git('add', '.')
        self.git('commit', '-q', '-m', 'Checkpoint')
        self.checkpoint = self.git('rev-parse', 'HEAD')
        (self.root / 'program.py').write_text('LIMIT = 2\n')
        self.git('commit', '-q', '-am', 'Result')
        self.commit = self.git('rev-parse', 'HEAD')
        self.log = self.root / '_local/project-log'
        self.log.parent.mkdir()
        self.logbook('init', '--reserve', '0')
        self.logbook('append', data=dict(kind='finding', author='tester', project='demo', component='program.py', case='limit',
                                         outcome='not fixed', text='The limit is 1.'))
        self.heldout = self.base / 'heldout.py'
        self.heldout.write_text("import sys\nfrom pathlib import Path\nsys.exit('LIMIT = 2' not in (Path(sys.argv[1]) / 'program.py').read_text())\n")
        self.plan = self.root / '_local/PLAN.md'
        self.plan.write_text('# Plan\r\n- part 1: running\r\n- part 2: not started')
        self.spec = dict(
            part='part 1', commit=self.commit, checkpoint=self.checkpoint, paths=['program.py'],
            heldout=dict(command=[sys.executable, str(self.heldout), '{copy}'],
                         files={str(self.heldout): hashlib.sha256(self.heldout.read_bytes()).hexdigest()}),
            suite=dict(command=self.python(PASSED)), repeat=[dict(name='limits', command=self.python(PASSED))],
            tag=dict(name='part-1', subject='The program uses the limit 2', text='Requirement L-1.'),
            log=dict(store='_local/project-log', cases=['limit'], project='demo'),
            plan=dict(file='_local/PLAN.md', old='- part 1: running', new='- part 1: done'))

    @staticmethod
    def python(code):
        return [sys.executable, '-c', code]

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.root), *args], check=True, capture_output=True, text=True).stdout.strip()

    def logbook(self, *args, data=None):
        done = subprocess.run([sys.executable, '-B', str(LOGBOOK), str(self.log), *args], env=self.env,
                              input=json.dumps(data) if data else None, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def call(self, action, code, *args):
        done = subprocess.run([sys.executable, '-B', str(PROGRAM), action, *map(str, args), '--out', str(self.out)], env=self.env,
                              capture_output=True, text=True, cwd=self.root)
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        self.assertEqual(list((self.base / 'temporary').iterdir()), [], 'a clean copy stays')
        return json.loads(done.stdout)

    def end(self, code=0, **fields):
        path = self.base / 'spec.json'
        path.write_text(json.dumps(dict(self.spec, **fields)))
        return self.call('run', code, path)

    def stopped(self, step, reason, **fields):
        reply = self.end(1, **fields)
        self.assertEqual((reply['stopped_at'], reply['state']), (step, 'not confirmed'))
        self.assertIn(reason, reply['reason'])
        place = STEPS.index(step)
        self.assertEqual([row['state'] for row in reply['steps']], ['done'] * place + ['stopped'] + ['not started'] * (7 - place))
        if place <= STEPS.index('tag'):
            self.assertEqual(self.git('tag', '-l'), 'part-1' if step == 'tag' else '')
            self.assertEqual(self.logbook('pointers')['entries'], 1)
        if place < len(STEPS) - 1:
            self.assertIn(b'- part 1: running\r\n', self.plan.read_bytes())
        return reply

    def test_the_steps_run_in_order_and_a_second_run_changes_nothing(self):
        reply = self.end()
        self.assertEqual(([row['name'] for row in reply['steps']], {row['state'] for row in reply['steps']}, reply['state'], reply['stopped_at']),
                         (STEPS, {'done'}, 'fixed', None))
        tag = self.git('cat-file', 'tag', 'part-1')
        self.assertTrue(all(word in tag for word in ('The program uses the limit 2', self.commit, 'Requirement L-1.', 'Anonymous')))
        self.assertNotIn(self.checkpoint, tag)
        self.assertNotIn(self.commit, tag.partition('\n\n')[2])
        receipt = json.loads((self.out / 'steps' / 'tag.json').read_text())
        self.assertRegex(receipt['evidence']['proof_digest'], r'^[0-9a-f]{64}$')
        self.assertNotIn('Person', tag)
        self.assertNotIn('person@', tag)
        entry = self.logbook('original', '1:2')
        self.assertEqual((entry['case'], entry['outcome'], entry['component'], entry['refs']),
                         ('limit', 'fixed', 'program.py', dict(commit=self.commit, tag='part-1')))
        self.assertEqual(self.plan.read_bytes(), b'# Plan\r\n- part 1: done\r\n- part 2: not started')
        proof = json.loads((self.out / 'steps/suite.json').read_text())['evidence']
        self.assertEqual((proof['tests'], proof['exit'], proof['skipped']), (3, 0, 0))
        self.assertEqual(self.end(), reply)
        self.assertEqual(self.call('status', 0), reply)
        self.assertEqual(self.logbook('pointers')['entries'], 2)

    def test_the_clean_copy_holds_no_database_and_not_the_working_tree(self):
        code = ("import pathlib, sys; names = [str(p) for p in pathlib.Path('.').rglob('*')]; print(names); print('Ran 1 test in 0s'); "
                "sys.exit(any(n.endswith('.sqlite3') for n in names) or not pathlib.Path('program.py').is_file())")
        self.end(suite=dict(command=self.python(code)))

    def test_each_absent_proof_stops_the_procedure(self):
        fail = self.python('raise SystemExit(3)')
        frozen = self.spec['heldout']['files']
        for step, reason, fields in (
                ('digests', 'absent.py', dict(paths=['program.py', 'absent.py'])),
                ('held-out', 'exit code 3', dict(heldout=dict(command=fail, files=frozen))),
                ('held-out', 'absent or changed', dict(heldout=dict(self.spec['heldout'], files={str(self.heldout): '0' * 64}))),
                ('suite', 'exit code 3', dict(suite=dict(command=fail))),
                ('suite', 'names no test', dict(suite=dict(command=self.python("print('Ran 0 tests in 0s')")))),
                ('suite', 'names no test', dict(suite=dict(command=self.python("print('done')")))),
                ('suite', 'each test was skipped', dict(suite=dict(command=self.python("print('Ran 2 tests in 0s\\n\\nOK (skipped=2)')")))),
                ('suite', 'does not start', dict(suite=dict(command=[str(self.base / 'absent')]))),
                ('repeat', 'exit code 3', dict(repeat=[*self.spec['repeat'], dict(name='second', command=fail)])),
                ('repeat', 'names no test', dict(repeat=[dict(name='second', command=self.python('pass'))]))):
            with self.subTest(step=step, reason=reason):
                self.stopped(step, reason, **fields)

    def test_a_held_out_command_that_changes_its_frozen_file_stops(self):
        code = f"import pathlib; pathlib.Path({str(self.heldout)!r}).write_text('changed')"
        self.stopped('held-out', 'absent or changed', heldout=dict(self.spec['heldout'], command=self.python(code)))

    def test_a_working_tree_with_another_content_stops(self):
        (self.root / 'program.py').write_text('LIMIT = 3\n')
        self.stopped('digests', 'program.py')
        (self.root / 'program.py').write_text('LIMIT = 2\n')
        self.assertIsNone(self.end()['stopped_at'])

    def test_a_correction_continues_and_another_specification_starts_again(self):
        flag, count = self.base / 'flag', self.base / 'count'
        suite = f"import pathlib; p = pathlib.Path({str(count)!r}); p.write_text((p.read_text() if p.exists() else '') + 'x'); {PASSED}"
        repeat = f"import pathlib, sys; pathlib.Path({str(flag)!r}).exists() or sys.exit(1); {PASSED}"
        fields = dict(suite=dict(command=self.python(suite)), repeat=[dict(name='flag', command=self.python(repeat))])
        self.stopped('repeat', 'exit code 1', **fields)
        flag.touch()
        self.assertIsNone(self.end(**fields)['stopped_at'])
        self.assertEqual(count.read_text(), 'x')
        self.end(1, **fields, plan=dict(self.spec['plan'], old='- absent'))
        self.assertEqual(count.read_text(), 'xx')

    def test_a_changed_proof_is_no_proof(self):
        self.end()
        path = self.out / 'steps/suite.json'
        value = json.loads(path.read_text())
        value['evidence']['tests'] = 99
        path.write_text(json.dumps(value))
        reply = self.call('status', 1)
        self.assertEqual((reply['stopped_at'], reply['steps'][4]['state']), ('suite', 'not started'))
        self.assertIsNone(self.end()['stopped_at'])
        (self.out / 'steps/suite.txt').write_text('Ran 99 tests in 0s')
        self.assertEqual(self.call('status', 1)['stopped_at'], 'suite')
        self.assertIsNone(self.end()['stopped_at'])
        self.assertEqual(self.logbook('pointers')['entries'], 2)

    def test_an_existing_tag_a_damaged_log_and_an_absent_plan_line_stop(self):
        self.git('tag', '-a', 'part-1', self.checkpoint, '-m', 'other')
        self.stopped('tag', 'another commit')
        self.git('tag', '-d', 'part-1')
        self.git('tag', '-a', 'part-1', self.commit, '-m', 'other')
        self.stopped('tag', 'another text')
        self.git('tag', '-d', 'part-1')
        state = (self.log / 'state.json').read_bytes()
        (self.log / 'state.json').write_text('{')
        reply = self.end(1)
        self.assertEqual((reply['stopped_at'], reply['steps'][5]['state']), ('log', 'done'))
        (self.log / 'state.json').write_bytes(state)
        self.plan.write_bytes(self.plan.read_bytes().replace(b'part 1: running', b'part 1: absent'))
        reply = self.end(1)
        self.assertEqual((reply['stopped_at'], reply['reason']), ('plan', 'the line old occurs 0 times in _local/PLAN.md'))
        self.plan.write_text('- part 1: running\n- part 1: running\n')
        self.assertIn('2 times', self.end(1)['reason'])
        self.assertEqual(self.logbook('pointers')['entries'], 2)

    def test_an_empty_repeat_list_needs_its_reason(self):
        self.assertIn('repeat_reason', self.end(2, repeat=[])['error'])
        reply = self.end(repeat=[], repeat_reason='No group is known as unstable.', log=dict(self.spec['log'], cases=[]))
        self.assertIsNone(reply['stopped_at'])
        self.assertEqual((self.proof('log')['entries'], self.logbook('pointers')['entries']), ([], 1))

    def test_a_case_that_the_log_does_not_hold_runs_nothing(self):
        self.logbook('append', data=dict(kind='finding', author='tester', project='other', case='foreign', text='Another project.'))
        self.logbook('append', data=dict(kind='correction', author='scripts/part_end.py', project='demo', case='limt', outcome='fixed',
                                         text='An earlier version wrote this entry for a wrong name.'))
        for case in ('limt', 'foreign', 'Limit'):
            error = self.end(2, log=dict(self.spec['log'], cases=['limit', case]))['error']
            self.assertIn(f"log: the project 'demo' holds no entry of the case {case!r}", error)
        self.assertFalse(self.out.exists())
        self.assertEqual(self.logbook('pointers')['entries'], 3)

    def proof(self, step):
        return json.loads((self.out / f'steps/{step}.json').read_text())['evidence']

    def runner(self, **modules):
        """A commit with the test runner and the given modules. A module passes with True, and with 'root' in the checkout only."""
        (self.root / 'scripts').mkdir(exist_ok=True)
        (self.root / 'scripts/run_tests.py').write_bytes((ROOT / 'scripts/run_tests.py').read_bytes())
        (self.root / 'tests').mkdir(exist_ok=True)
        for name, passes in modules.items():
            body = {True: 'pass', False: 'self.fail("wrong")', 'skip': 'self.skipTest("no server")'}.get(
                passes, f'self.assertEqual(str(Path(__file__).resolve().parents[1]), {str(self.root)!r})')
            (self.root / f'tests/test_{name}.py').write_text(
                f'import unittest\nfrom pathlib import Path\n\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        {body}\n')
        self.git('add', '.')
        self.git('commit', '-q', '-m', 'Tests')
        return dict(commit=self.git('rev-parse', 'HEAD'), suite=dict(command=[sys.executable, '-B', 'scripts/run_tests.py']))

    def test_a_group_that_failed_in_the_clean_copy_passes_in_the_repeat(self):
        fields = self.runner(good=True, database='root', git='root')
        again = [dict(name='modules that need the checkout', command=[*RUNNER, '{root}/{failed}'])]
        self.assertIsNone(self.end(**fields, repeat=again)['stopped_at'])
        suite, repeat = self.proof('suite'), self.proof('repeat')
        self.assertEqual((suite['exit'], suite['tests'], suite['not_passed']), (1, 3, ['tests/test_database.py', 'tests/test_git.py']))
        self.assertEqual((repeat['tests'], repeat['groups'][0]['passed']), (2, ['tests/test_database.py', 'tests/test_git.py']))
        text = self.logbook('original', '1:2')['text']
        self.assertIn('2 test modules did not pass in the clean copy and passed in the repeat: tests/test_database.py, tests/test_git.py', text)

    def test_a_suite_without_a_failure_needs_no_run_of_the_failed_modules(self):
        fields = self.runner(good=True)
        self.assertIsNone(self.end(**fields, repeat=[dict(name='failed', command=[*RUNNER, '{root}/{failed}'])])['stopped_at'])
        self.assertEqual((self.proof('suite')['tests'], self.proof('suite')['not_passed'], self.proof('repeat')['tests']), (1, [], 0))
        self.assertIn('not_run', self.proof('repeat')['groups'][0])

    def test_a_failed_group_without_a_passing_repeat_stops(self):
        fields = self.runner(good=True, database='root', wrong=False)
        one = dict(name='database', command=[*RUNNER, '{root}/tests/test_database.py'])
        self.stopped('repeat', 'no repeat shows a pass of: tests/test_wrong.py', **fields, repeat=[one])
        self.stopped('repeat', 'no repeat shows a pass of: tests/test_database.py, tests/test_wrong.py', **fields, repeat=self.spec['repeat'])
        self.stopped('repeat', 'no repeat shows a pass of', **fields, repeat=[], repeat_reason='No group is known as unstable.')
        self.stopped('repeat', 'exit code 1', **fields, repeat=[dict(name='failed', command=[*RUNNER, '{root}/{failed}'])])
        fields = self.runner(wrong=True, server='skip')
        self.stopped('repeat', 'exit code 1', **fields, repeat=[dict(name='failed', command=[*RUNNER, '{root}/{failed}'])])
        self.assertEqual(self.proof('suite')['not_passed'], ['tests/test_database.py', 'tests/test_server.py'])

    def test_a_failed_suite_that_names_no_module_stops(self):
        lines = ('/x/tests/test_a.py: 2 tests, 1 problems, 0 skips, 1 s', '1 modules, 2 tests, 1 problems, 0 skips, 0 modules without a count of tests.')
        for output in ('Ran 645 tests in 9s\nFAILED (failures=2)', lines[0], '\n'.join(lines), f'NOT PASSED: /x/tests/test_a.py\n{lines[0]}'):
            with self.subTest(output):
                self.stopped('suite', 'names no module that did not pass',
                             suite=dict(command=self.python(f'print({output!r}); raise SystemExit(1)')))

    def test_a_wrong_specification_runs_nothing(self):
        for fields, reason in ((dict(commit='absent'), 'commit: no commit'), (dict(checkpoint=self.commit, commit=self.checkpoint), 'does not follow'),
                               (dict(paths=['../other']), 'paths'), (dict(suite=dict(command='make test')), 'suite'), (dict(more=1), 'key more unknown'),
                               (dict(heldout=dict(command=['true'], files={})), 'heldout'), (dict(tag=dict(name='a b', subject='x', text='')), 'tag'),
                               (dict(plan=dict(file='p', old='x', new='x')), 'plan'), (dict(log=dict(store='x', cases='limit', project='demo')), 'log')):
            with self.subTest(reason=reason):
                self.assertIn(reason, self.end(2, **fields)['error'])
        self.assertFalse(self.out.exists())
        self.assertIn('no run', self.call('status', 2)['error'])
        self.out = self.root / 'visible'
        self.assertIn('does not ignore', self.end(2)['error'])

    def test_a_second_run_at_the_same_time_gets_a_refusal(self):
        self.out.mkdir()
        with (self.out / 'part-end.lock').open('a') as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            self.assertIn('another run', self.end(2)['error'])


if __name__ == '__main__':
    unittest.main()
