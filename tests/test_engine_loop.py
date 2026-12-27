"""kb/engine_loop.py: the issues of the project log as findings, a proposal with its proof, the apply and the report.
Each case uses its own Git repository and its own log. The tests of a change run without the sandbox, except one class."""
import difflib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PROGRAM = ROOT / 'kb/engine_loop.py'
LOGBOOK = ROOT / 'skills/verified-improvement/logbook.py'
sys.path.insert(0, str(ROOT / 'kb'))
import engine_loop  # noqa: E402

CODE = 'def limit(torque):\n    return torque > 60\n'
FIXED = CODE.replace('> 60', '>= 60')
TESTS = ('import sys\nimport unittest\nfrom pathlib import Path\n\n'
         "sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'harness'))\nimport torque\n\n\n"
         'class TorqueTest(unittest.TestCase):\n    def test_below(self):\n        self.assertFalse(torque.limit(59))\n')
NEW_TEST = '\n    def test_equal(self):\n        self.assertTrue(torque.limit(60))\n'
SKIPPED = "\n    @unittest.skip('later')\n    def test_equal(self):\n        self.assertTrue(torque.limit(60))\n"
EQUAL = 'test_torque.TorqueTest.test_equal'
BELOW = 'test_torque.TorqueTest.test_below'
TARGETS = [dict(name='search', kind='files', paths=['kb/search.py']), dict(name='reasoning', kind='files', paths=['kb']),
           dict(name='harness', kind='files', paths=['harness'])]


def diff(name, old, new):
    return ''.join(difflib.unified_diff(old.splitlines(keepends=True), new.splitlines(keepends=True), f'a/{name}', f'b/{name}'))


CODE_PATCH = diff('harness/torque.py', CODE, FIXED)
TEST_PATCH = diff('tests/test_torque.py', TESTS, TESTS + NEW_TEST)


class EngineCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.root, self.log, self.out = self.base / 'work', self.base / 'work/_local/project-log', self.base / 'work/tmp/engine'
        (self.base / 'home').mkdir()
        self.env = dict(os.environ, HOME=str(self.base / 'home'), XDG_CONFIG_HOME=str(self.base / 'config'),
                        XDG_CACHE_HOME=str(ROOT / 'tmp/test-cache'))
        for name, text in {'harness/torque.py': CODE, 'tests/test_torque.py': TESTS, 'kb/search.py': 'x = 1\n',
                           'kb/demo/kb.json': '{}\n', '.gitignore': 'tmp/\n_local/\n__pycache__/\n',
                           'tools/improvement-loop/targets.json': json.dumps(dict(engine=TARGETS))}.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding='utf-8')
        self.git('init', '-q')
        self.git('config', 'user.name', 'test')
        self.git('config', 'user.email', 'test@example.org')
        self.git('add', '.')
        self.git('commit', '-q', '-m', 'first')
        self.head = self.git('rev-parse', 'HEAD')
        self.log.parent.mkdir()
        self.logbook('init', '--reserve', '0')

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.root), *args], check=True, capture_output=True, text=True).stdout.strip()

    def logbook(self, *args, data=None):
        done = subprocess.run([sys.executable, '-B', str(LOGBOOK), str(self.log), *map(str, args)], env=self.env,
                              input=json.dumps(data) if data else None, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def add(self, text='The limit 60 N m passes.', **fields):
        event = dict(kind='finding', author='tester', project='plant', component='harness/torque.py', text=text)
        event.update(fields)
        return self.logbook('append', data={key: value for key, value in event.items() if value is not None})['ref']

    def call(self, command, *args, code=0):
        done = subprocess.run([sys.executable, '-B', str(PROGRAM), '--root', str(self.root), command, '--out', str(self.out),
                               *map(str, args)], env=self.env, capture_output=True, text=True)
        if code is not None:
            self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return json.loads(done.stdout)

    def findings(self, *args, code=0):
        return self.call('findings', *args, code=code)

    def lines(self):
        return {line['item']: line for line in engine_loop.improve.read_findings(self.out / 'findings.jsonl')}

    def change(self, item='torque-limit', patch=CODE_PATCH + TEST_PATCH, tests=(EQUAL,), name='1', **fields):
        folder = self.out / 'iteration-1/changes'
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f'{name}.patch').write_text(patch, encoding='utf-8')
        change = dict(finding=[dict(check='log.issue', item=item)], patch=f'{name}.patch', tests=list(tests),
                      reason='Refuse the limit value', evidence=['harness/torque.py'], cause='The comparison leaves out the limit.')
        change.update(fields)
        (folder / f'{name}.json').write_text(json.dumps(change), encoding='utf-8')
        return folder / f'{name}.json'

    def propose(self, *args, code=0, **fields):
        return self.call('propose', '--change', self.change(*args, **fields), '--no-sandbox', code=code)

    def apply(self, proposal, code=0):
        return self.call('apply', '--proposal', proposal, '--no-sandbox', code=code)

    def repeated(self, **fields):
        for text in ('The limit 60 N m passes.', 'The limit value gives no refusal.'):
            self.add(text, case='torque-limit', outcome='not fixed', **fields)

    def unchanged(self):
        self.assertEqual((self.git('rev-parse', 'HEAD'), self.git('status', '--porcelain')), (self.head, ''))


class FindingsTest(EngineCase):
    def test_the_command_reads_each_group_one_time_and_counts_each_one(self):
        self.repeated()
        self.add('Own output.', case='loop-finding-1')
        self.add('A sentence without a verb.', case='reply', component='agent reply')
        self.add('Ended before the first read.', case='old', outcome='fixed')
        self.add('The run passed.', kind='test', case='run')
        reply = self.findings()
        self.assertEqual({key: reply[key] for key in ('groups', 'new', 'returned', 'ended', 'skipped_own', 'without_occurrence')},
                         dict(groups=5, new=1, returned=0, ended=1, skipped_own=1, without_occurrence=1))
        self.assertEqual([(row['item'], row['components'], row['count']) for row in reply['without_target']],
                         [('reply', ['agent reply'], 1)])
        self.assertEqual((reply['pointer'], reply['damaged']), (dict(before=None, after='1:6'), []))
        self.assertEqual(self.logbook('pointers')['readers']['improvement']['pointer'], '1:6')
        line = self.lines()['torque-limit']
        self.assertEqual((line['check'], line['kb'], line['cause'], line['occurrences'], line['affected'], line['status'],
                          line['targets'], line['component'], line['cases'], line['refs'], line['log_state']),
                         ('log.issue', None, 'builder', 2, 2, 'not fixed', ['harness'], 'harness/torque.py', ['torque-limit'],
                          ['1:1', '1:2'], 'not fixed'))
        before = (self.out / 'findings.jsonl').read_bytes()
        again = self.findings()
        self.assertEqual((again['new'], again['returned'], again['pointer']), (0, 0, dict(before='1:6', after='1:6')))
        self.assertEqual((self.out / 'findings.jsonl').read_bytes(), before)

    def test_a_stop_before_the_pointer_repeats_the_read(self):
        self.repeated()
        self.findings()
        before = (self.out / 'findings.jsonl').read_bytes()
        self.logbook('advance', 'improvement', '1:1', '--back')
        self.assertEqual(self.findings()['pointer'], dict(before='1:1', after='1:2'))
        self.assertEqual((self.out / 'findings.jsonl').read_bytes(), before)

    def test_one_component_gives_one_target_with_the_longest_path(self):
        root, folders = self.root, ['kb/demo']
        for component, target in (('kb/search.py', 'search'), ('kb/search.py:12', 'search'), ('kb/other.py, harness/torque.py', 'reasoning'),
                                  ('kb/demo/kb.json', None), ('kb/demo/kb.json, harness/torque.py', 'harness'), ('kbs/x.py', None),
                                  ('programs of kb, harness and tools', None), (f'{root}/harness/torque.py', 'harness'), ('../harness', None)):
            with self.subTest(component):
                self.assertEqual(engine_loop.component_target(component, TARGETS, folders, root), target)

    def test_a_joined_group_keeps_its_item(self):
        self.add('Limit passes.', case='a', outcome='not fixed')
        self.add('Equal value passes.', case='b', outcome='not fixed')
        self.assertEqual(self.findings()['new'], 2)
        self.add('One cause.', case='b', same_cause_as='1:1')
        reply = self.findings()
        self.assertEqual((reply['new'], reply['total'], reply['findings'][0]['item'], reply['findings'][0]['occurrences']), (0, 1, 'a', 3))
        self.assertEqual((self.lines()['b']['status'], self.lines()['b']['joined_into']), ('closed', 'a'))
        self.assertEqual(self.call('report')['total'], 1)

    def test_an_issue_that_returns_with_and_without_a_state(self):
        for outcome in ('not fixed', None):
            with self.subTest(outcome):
                case = f'case-{outcome}'
                self.add(f'First {case}.', case=case, outcome='not fixed')
                self.findings()
                self.add(f'Corrected {case}.', case=case, kind='correction', outcome='fixed')
                self.assertEqual((self.findings()['returned'], self.lines()[case]['status']), (0, 'closed'))
                self.add(f'Again {case}.', case=case, outcome=outcome)
                reply = self.findings()
                self.assertEqual((reply['returned'], reply['new']), (1, 0))
                line = self.lines()[case]
                self.assertEqual((line['status'], line['reopen_count'], line['log_state']), ('reopened', 1, 'not fixed'))
                self.assertEqual(self.findings()['returned'], 0)
        report = self.call('report')
        self.assertEqual([(row['state'], row['returns']) for row in report['findings']], [('not fixed', 1)] * 2)
        self.assertIn('returned 1 times', report['text'])
        self.assertNotIn('open', json.dumps(report['states']))

    def test_the_states_of_several_defects(self):
        end, left = [dict(ref='1:1', state='fixed')], [dict(ref='1:1', state='not fixed')]
        def state(*defects, returns=()):
            return engine_loop.issue_state(dict(defects=[dict(case=None, state=history[-1]['state'] if history else None, history=history)
                                                         for history in defects], returns=[dict(ref=ref) for ref in returns]))
        for given, expected in (((end, left), ('partly fixed', False)), ((end, end), ('fixed', False)), (([],), ('not fixed', False)),
                                (([dict(ref='1:1', state='obsolete')],), ('obsolete', False)),
                                (([dict(ref='1:1', state='running')], left), ('running', False))):
            self.assertEqual(state(*given), expected)
        self.assertEqual(state(end, returns=['1:2']), ('not fixed', True))
        self.assertEqual(state(end, [dict(ref='1:3', state='fixed')], returns=['1:2']), ('fixed', False))

    def test_a_corrected_decision_that_returns_blocks_no_other_issue(self):
        self.repeated()
        self.findings()
        path = self.propose()['proposal']
        for kind in ('decision', 'test'):
            first = self.add(f'The {kind} sets the limit.', case=kind, kind=kind)
            self.add(f'The {kind} is corrected.', kind='correction', outcome='fixed', same_cause_as=first)
            self.add(f'The {kind} is wrong again.', case=f'{kind}-return', same_cause_as=first)
        rows = {row['item']: (row['state'], row['returns']) for row in self.findings()['findings']}
        self.assertEqual(rows, {'torque-limit': ('not fixed', 0), 'decision': ('not fixed', 1), 'test': ('not fixed', 1)})
        self.assertEqual(self.apply(path)['states'], {'torque-limit': 'fixed'})

    def test_a_limit_names_the_rest_and_an_old_line_stays_readable(self):
        for number in range(3):
            self.add(f'Issue {number}.', case=f'c{number}')
        self.out.mkdir(parents=True)
        old = [dict(check='log.issue', item='c0', kb=None, cause='builder', status='open', targets=['harness'], refs=['1:1']),
               dict(check='tests.failure', item='x', kb='kb/demo', cause='builder', status='open')]
        (self.out / 'findings.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in old))
        self.assertEqual(self.call('report')['findings'][0]['state'], 'not fixed')
        reply = self.findings('--limit', 1)
        self.assertEqual((reply['new'], reply['total'], reply['shown']), (2, 3, 1))
        self.assertIn('--limit all', reply['next'])
        self.assertEqual((self.findings('--limit', 'all')['shown'], self.lines()['x']['status']), (3, 'open'))

    def test_a_damaged_entry_keeps_the_pointer_and_the_other_groups(self):
        self.repeated()
        self.findings()
        self.add('A later entry.', case='later')
        segment = self.log / 'segment-00000001.jsonl'
        name = segment if segment.exists() else next(self.log.glob('segment-*1.jsonl'))
        name.write_bytes(name.read_bytes().replace(b'A later', b'B later'))
        reply = self.findings()
        self.assertEqual((reply['total'], reply['pointer']['after']), (1, '1:2'))
        self.assertIn('damaged segment', reply['damaged'][0]['reason'])

    def test_wrong_input_gives_the_exit_code_2_and_a_second_writer_a_refusal(self):
        self.assertIn('no project log', self.findings('--log', self.base / 'none', code=2)['cause'])
        (self.base / 'targets.json').write_text(json.dumps(dict(engine=[dict(name='a', kind='domain', paths=['kb'])] )))
        self.assertIn('kind domain unknown', self.findings('--targets', self.base / 'targets.json', code=2)['cause'])
        self.assertIn('no findings file', self.call('report', code=2)['cause'])
        with engine_loop.locked(self.out):
            self.assertIn('another command', self.findings(code=1)['cause'])


class ProposalTest(EngineCase):
    def test_a_known_issue_goes_from_the_log_to_the_state_fixed_and_returns(self):
        self.repeated()
        self.findings()
        brief = self.call('brief', '--item', 'torque-limit')
        given = json.loads(Path(brief['brief']).read_text(encoding='utf-8'))
        self.assertEqual(([entry['ref'] for entry in given['entries']], given['target_files'], given['components']),
                         (['1:1', '1:2'], ['harness/torque.py'], ['harness/torque.py']))
        self.assertTrue(Path(brief['prompt']).name == 'verified-improvement.md' and (ROOT / brief['prompt']).is_file())
        reply = self.propose()
        self.assertEqual((reply['status'], reply['before'], reply['after'], reply['blocks_apply']),
                         ('proposal', {EQUAL: 'failure'}, {EQUAL: 'passed'}, []))
        self.unchanged()
        done = self.apply(reply['proposal'])
        self.assertEqual((done['status'], done['commit'], done['states']), ('applied', self.git('rev-parse', 'HEAD'), {'torque-limit': 'fixed'}))
        self.assertEqual((self.root / 'harness/torque.py').read_text(), FIXED)
        entry = self.logbook('original', done['log_entry'])
        self.assertEqual((entry['kind'], entry['case'], entry['outcome'], entry['project'], entry['refs']['commit'], entry['refs']['tests']),
                         ('correction', 'torque-limit', 'fixed', 'plant', done['commit'], [EQUAL]))
        row = self.call('report')['findings'][0]
        self.assertEqual((row['state'], row['commit'], row['tests'], row['returns']), ('fixed', done['commit'], [EQUAL], 0))
        self.assertEqual(self.apply(reply['proposal']), done)
        self.assertEqual(self.logbook('pointers')['entries'], 3)
        self.add('The limit 60 N m passes again.', case='torque-limit')
        self.findings()
        row = self.call('report')['findings'][0]
        self.assertEqual((row['state'], row['returns'], row['occurrences']), ('not fixed', 1, 3))
        self.assertEqual(self.apply(reply['proposal'])['states'], {'torque-limit': 'not fixed'})
        self.assertEqual(self.logbook('pointers')['entries'], 4)

    def test_an_issue_without_a_case_ends_with_one_entry(self):
        self.add(cause='The comparison leaves out the limit.')
        self.add('Another text.', cause='The comparison leaves out the limit.')
        self.findings()
        done = self.apply(self.propose('1:1')['proposal'])
        self.assertEqual((done['states'], self.logbook('pointers')['entries']), ({'1:1': 'fixed'}, 3))
        self.assertEqual(self.logbook('original', done['log_entry'])['same_cause_as'], '1:1')

    def test_one_occurrence_in_one_target_gives_a_proposal_and_no_commit(self):
        self.add(case='torque-limit')
        self.findings()
        reply = self.propose()
        self.assertEqual(len(reply['blocks_apply']), 1)
        cause = self.apply(reply['proposal'], code=1)['cause']
        self.assertIn('code found the targets harness and the count 1 of occurrences', cause)
        self.assertIn(engine_loop.improve.GENERIC_RULE, cause)
        self.unchanged()

    def test_one_change_takes_one_issue_and_a_logged_common_cause_joins_two(self):
        self.repeated()
        self.add('The reply is slow.', case='slow', component='kb/search.py')
        self.findings()
        path = Path(self.propose()['proposal'])
        both = [dict(check='log.issue', item=item) for item in ('torque-limit', 'slow')]
        reply = self.propose(code=1, finding=both)
        self.assertIn("one change takes one issue, and this one names 2: 'torque-limit', 'slow'", reply['cause'])
        self.assertIn('same_cause_as', reply['cause'])
        # A proposal of an earlier version can name two issues.
        stored = json.loads(path.read_text())
        path.write_text(json.dumps(dict(stored, finding_keys=[dict(stored['finding_keys'][0], item=key['item']) for key in both])))
        self.assertIn('names 2', self.apply(path, code=1)['cause'])
        with self.assertRaisesRegex(engine_loop.improve.Refusal, 'names 2'):
            engine_loop.improve.apply_proposal(self.root, path)
        self.unchanged()
        self.assertEqual(self.logbook('pointers')['entries'], 3)
        self.add('The slow reply has the cause of the limit.', case='slow', component='kb/search.py', same_cause_as='1:1')
        self.findings()
        done = self.apply(self.propose(finding=both, name='2')['proposal'])
        self.assertEqual(done['states'], {'torque-limit': 'fixed'})
        self.assertEqual([(d['case'], d['state']) for d in self.logbook('groups')['groups'][0]['defects']],
                         [('torque-limit', 'fixed'), ('slow', 'fixed')])

    def test_each_refusal_holds_the_keys_of_the_reply(self):
        self.repeated()
        self.findings()
        for path, code in ((self.change(tests=()), 1), (self.change('unknown', name='2'), 1), (self.base / 'absent.json', 2)):
            reply = self.call('propose', '--change', path, '--no-sandbox', code=code)
            self.assertEqual((reply['status'], reply['proposal'], reply['before'], reply['after']), ('refused', None, {}, {}))
        path = Path(self.propose(name='3')['proposal'])
        path.write_text(json.dumps(dict(json.loads(path.read_text()), finding_keys=[])))
        for given, code in ((path, 1), (path.with_name('P-9.json'), 2)):
            reply = self.apply(given, code=code)
            self.assertEqual((reply['status'], reply['commit'], reply['log_entry']), ('refused', None, None))

    def test_an_unchecked_candidate_gets_a_refusal(self):
        self.repeated()
        self.findings()
        wrong = diff('harness/torque.py', CODE, CODE.replace('> 60', '> 61'))
        cases = (dict(item='unknown'), dict(tests=()), dict(tests=(BELOW,)), dict(patch=wrong + TEST_PATCH),
                 dict(patch=CODE_PATCH + diff('tests/test_torque.py', TESTS, TESTS + SKIPPED)), dict(tests=(EQUAL, 'test_absent')),
                 dict(patch=TEST_PATCH), dict(patch=diff('harness/torque.py', FIXED, CODE)), dict(patch=None),
                 dict(finding=[dict(check='tests.failure', item='torque-limit')]))
        words = ('no issue', 'no test', 'no named test fails before', 'does not pass after', 'no named test fails before', 'does not name a project test',
                 'does not pass after', 'git apply', 'no patch', 'no issue of the project log')
        entries = self.logbook('pointers')['entries']
        for fields, word in zip(cases, words):
            with self.subTest(fields=fields):
                if fields.get('patch', '') is None:
                    path = self.change()
                    path.write_text(json.dumps(dict(json.loads(path.read_text()), patch=None)))
                    reply = self.call('propose', '--change', path, '--no-sandbox', code=1)
                else:
                    reply = self.propose(code=1, **fields)
                self.assertEqual(reply['status'], 'refused')
                self.assertIn(word, reply['cause'])
                self.unchanged()
        self.assertFalse((self.out / 'iteration-1/proposals').exists())
        self.assertEqual(self.logbook('pointers')['entries'], entries)
        self.assertIn('key cause missing', self.call('propose', '--change', self.bare_change(), code=2)['cause'])

    def bare_change(self):
        path = self.change()
        value = json.loads(path.read_text())
        del value['cause']
        path.write_text(json.dumps(value))
        return path

    def test_a_proposal_without_its_own_proof_gets_a_refusal_from_both_commands(self):
        self.repeated()
        self.findings()
        path = Path(self.propose()['proposal'])
        stored = json.loads(path.read_text())
        improve = [sys.executable, '-B', str(ROOT / 'kb/improve.py')]
        for value in (dict(stored, replay=None), {key: stored[key] for key in stored if key != 'replay'},
                      dict(stored, replay=dict(stored['replay'], patch_sha256='0' * 64))):
            path.write_text(json.dumps(value))
            self.assertIn('the key replay holds no test result', self.apply(path, code=1)['cause'])
            code = ('import sys; sys.path.insert(0, sys.argv[1]); import improve; from pathlib import Path; '
                    'sys.exit(improve.main(["apply", "--proposal", sys.argv[2], "--no-sandbox"], root=Path(sys.argv[3])))')
            done = subprocess.run([*improve[:2], '-c', code, str(ROOT / 'kb'), str(path), str(self.root)], env=self.env,
                                  capture_output=True, text=True)
            self.assertEqual(done.returncode, 1, done.stderr)
            self.assertIn('the key replay holds no test result', done.stderr)
        # The stored proof is right and the named test proves nothing: the command runs the test before the change itself.
        path.write_text(json.dumps(dict(stored, tests=[BELOW])))
        self.assertIn('no named test fails before', self.apply(path, code=1)['cause'])
        self.unchanged()

    def test_a_stop_during_the_apply_and_a_stop_after_the_commit(self):
        self.repeated()
        self.findings()
        path = Path(self.propose()['proposal'])
        patch, state = path.with_suffix('.patch'), path.with_suffix('.apply.json')
        self.git('apply', str(patch))
        state.write_text(json.dumps(dict(status='applying')))
        done = self.apply(path)
        self.assertEqual((done['status'], self.git('rev-parse', 'HEAD~1')), ('applied', self.head))
        # The commit exists, and the program stopped before its own record of it.
        state.write_text(json.dumps(dict(status='applying')))
        self.assertEqual(self.apply(path)['commit'], done['commit'])
        self.assertEqual((self.git('rev-parse', 'HEAD'), self.git('status', '--porcelain')), (done['commit'], ''))

    def test_a_stop_between_the_commit_and_the_log_entry(self):
        self.repeated()
        self.findings()
        path = Path(self.propose()['proposal'])
        code = ('import sys; sys.path.insert(0, sys.argv[1]); import engine_loop\n'
                'def stop(*a): raise KeyboardInterrupt\nengine_loop.record_fixed = stop\nengine_loop.main(sys.argv[2:])')
        done = subprocess.run([sys.executable, '-B', '-c', code, str(ROOT / 'kb'), '--root', str(self.root), 'apply', '--out', str(self.out),
                               '--proposal', str(path), '--no-sandbox'], env=self.env, capture_output=True, text=True)
        self.assertIn('KeyboardInterrupt', done.stderr)
        self.assertEqual((self.call('report')['findings'][0]['state'], self.logbook('pointers')['entries']), ('not confirmed', 2))
        commit = self.git('rev-parse', 'HEAD')
        reply = self.apply(path)
        self.assertEqual((reply['commit'], reply['states'], self.git('rev-parse', 'HEAD')), (commit, {'torque-limit': 'fixed'}, commit))
        self.assertEqual(self.logbook('pointers')['entries'], 3)

    def test_an_uncommitted_change_of_the_file_and_an_ended_issue_stop_the_apply(self):
        self.repeated()
        self.findings()
        path = self.propose()['proposal']
        (self.root / 'harness/torque.py').write_text(CODE + '# note\n')
        self.assertIn('patch does not apply', self.apply(path, code=1)['cause'])
        (self.root / 'harness/torque.py').write_text(CODE)
        (self.root / 'tests/test_torque.py').write_text('# note\n' * 9 + TESTS)
        self.assertIn('uncommitted changes', self.apply(path, code=1)['cause'])
        (self.root / 'harness/torque.py').write_text(CODE + '# note\n')
        self.assertEqual((self.root / 'harness/torque.py').read_text(), CODE + '# note\n')
        self.git('checkout', '-q', '.')
        self.add('Obsolete.', case='torque-limit', kind='correction', outcome='obsolete')
        self.assertIn('has the state obsolete', self.apply(path, code=1)['cause'])
        self.unchanged()


class DevelopmentMeasures(unittest.TestCase):
    def test_summary_separates_log_outcomes_and_proposal_application(self):
        identity = dict(iteration=1, area="engine")
        for state, commit, refs, limits in [
                ("fixed", "abc", ["1:1", "1:2"], []), ("fixed", None, ["1:1", "1:2"], ["one target"]),
                ("not fixed", None, [], ["missing check", "wrong scope"]),
                ("partly fixed", None, None, None), ("obsolete", None, [], []),
                ("not fixed", "abc", ["1:1", "1:3"], []), ("fixed", "def", [], None)]:
            issue = dict(item="test", state=state, ref="1:1", log_refs=refs, count_before=None, count_after=1, returns=0)
            change = dict(proposal="path", cause="bad output", test="test_effect", blocks_apply=limits,
                          result="applied" if commit else "proposal", commit=commit)
            summary = engine_loop.report_text(dict(identity=identity, statistics=dict(measure=[]),
                                                   issues=[issue], changes=[change]))
            self.assertIn(f'marks {int(state == "fixed")} of 1', summary)
            self.assertIn(f'applied {int(bool(commit))} of 1', summary)
            self.assertIn("Project log entries", summary)
            self.assertIn("not measured", summary)
            self.assertEqual(summary.count("Application limit"), len(limits or []))
        empty = engine_loop.report_text(dict(identity=identity, statistics=dict(measure=[]), issues=[], changes=[]))
        self.assertIn('no proposals', empty)
        self.assertIn('no issues', empty)

    def metrics(self, start, end, tests):
        return {r['name']: r for r in engine_loop.development_measures(
            start, end, [dict(result='proposal'), dict(result='applied')], tests)}

    def test_elapsed_includes_waits_but_no_fabricated_time(self):
        start = '2026-01-01T10:00:00Z'
        for end, expected in [('2026-01-01T10:01:00Z', 60), (start, 0), ('2026-01-01T11:00:02.5+01:00', 2.5),
                              (None, None), ('invalid', None), ('2025-01-01T10:00:00Z', None),
                              ('2026-01-01T12:30:45', None)]:
            with self.subTest(end=end):
                result = self.metrics(start, end, [])
                self.assertEqual(result['development_elapsed_s']['value'], expected)
                self.assertEqual(result['applied_proposals']['value'], 1)
                self.assertIsNone(result['candidate_ran']['value'])

    def test_accounting_preserves_partial_coverage_and_no_duplicate_successes(self):
        good = dict(ran=3, passed_count=2, skipped=0, elapsed_s=1.5)
        for other in (good, dict(good, ran=5), dict(good, ran=0), {}, None, dict(ran=True), dict(ran=-1),
                      dict(ran=float('nan'))):
            with self.subTest(other=other):
                rows = self.metrics(None, None, [good, other])
                complete = isinstance(other, dict) and 'passed_count' in other
                self.assertEqual(rows['candidate_ran']['value'], 3 + other['ran'] if complete else None)
                self.assertEqual(rows['candidate_passed_count']['value'], 4 if complete else None)
                self.assertEqual(rows['candidate_elapsed_s']['conditions']['recorded'], 2 if complete else 1)


class EndTest(EngineCase):
    def setUp(self):
        super().setUp()
        self.env['XDG_CACHE_HOME'] = str(self.base / 'cache')

    def records(self):
        return [json.loads(line) for line in (self.out / 'iterations.jsonl').read_text().splitlines()]

    def test_end_writes_the_report_and_the_next_findings_starts_the_next_iteration(self):
        self.repeated()
        self.findings()
        self.findings()
        self.assertEqual([(row['iteration'], row['end'], row['commit']) for row in self.records()], [(1, None, self.head)])
        self.add('The limit passes again.', case='torque-limit')
        proposal = self.propose()['proposal']
        reply = self.call('end')
        self.assertEqual((reply['status'], reply['iteration'], [row['state'] for row in reply['steps']]), ('done', 1, ['done'] * 5))
        self.assertEqual(self.logbook('pointers')['readers']['improvement']['waiting'], 0)
        report = json.loads((self.out / 'iteration-1/report.json').read_text())
        self.assertEqual([(row['count_before'], row['count_after'], row['state']) for row in report['issues']], [(2, 3, 'not fixed')])
        self.assertEqual([(row['proposal'], row['result']) for row in report['changes']],
                         [(engine_loop.relative(self.root, proposal), 'proposal')])
        self.assertIn('not measured', (self.root / reply['report']).read_text())
        self.assertIn('findings starts the next one', self.call('end', code=1)['cause'])
        self.assertIn('has its end', self.call('brief', '--item', 'torque-limit', code=1)['cause'])
        self.apply(proposal)
        self.findings()
        self.assertEqual([(row['iteration'], bool(row['end'])) for row in self.records()], [(1, True), (2, False)])
        self.call('end')
        done = subprocess.run([sys.executable, '-B', str(ROOT / 'kb/loop_statistics.py'), '--root', str(self.root), 'show', '--measure',
                               'findings_not_fixed'], env=self.env, capture_output=True, text=True, check=True)
        self.assertEqual([(row['pair'], row['from']['value'], row['to']['value'], row['result']) for row in json.loads(done.stdout)['comparisons']],
                         [('before-after', 1, 1, 'equal'), ('before-after', 0, 0, 'equal'), ('iterations', 1, 0, 'changed')])

    def test_a_folder_of_an_earlier_version_continues_with_its_highest_iteration(self):
        self.repeated()
        (self.out / 'iteration-3').mkdir(parents=True)
        self.findings()
        self.assertEqual(self.records(), [dict(iteration=3, start=None, end=None, commit=None)])
        self.assertEqual(self.call('end')['iteration'], 3)
        measures = json.loads((self.out / 'iteration-3/report.json').read_text())['statistics']['measure']
        self.assertEqual([(row['value'], row['absent_cause']) for row in measures if row['moment'] == 'before'],
                         [(None, 'the iteration stored no counts at its start')] * 3)

    def test_a_wrong_policy_file_stops_end_before_the_iteration_has_its_end(self):
        self.repeated()
        self.findings()
        policy = self.root / '_local/cleanup.json'
        policy.write_text('{"closd": []}')
        self.assertIn('closd unknown', self.call('end', code=2)['cause'])
        self.assertEqual([row['end'] for row in self.records()], [None])
        policy.unlink()
        reply = self.call('end')
        self.assertEqual((reply['status'], reply['iteration']), ('done', 1))

    def test_end_needs_findings(self):
        self.assertIn('findings writes it', self.call('end', code=2)['cause'])


class SandboxTest(EngineCase):
    def test_the_default_runs_both_tests_in_the_sandbox(self):
        self.repeated()
        self.findings()
        # Keep the fixture HOME for the launcher and give only the uv runtime check
        # the home directory that holds the active project interpreter.
        code = """
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, sys.argv.pop(1))
runtime_home = Path(sys.argv.pop(1))
import engine_loop

sandbox = engine_loop.improve.loop_sandbox
check_uv_runtime = sandbox.project_uv_runtime

def check_with_runtime_home(base, project=None):
    with patch.object(Path, 'home', return_value=runtime_home):
        return check_uv_runtime(base, project)

sandbox.project_uv_runtime = check_with_runtime_home
sys.exit(engine_loop.main(sys.argv[1:]))
"""
        done = subprocess.run([sys.executable, '-B', '-c', code, str(PROGRAM.parent), str(Path.home()),
                               '--root', str(self.root), 'propose', '--out', str(self.out),
                               '--change', str(self.change())],
                              env=self.env, capture_output=True, text=True)
        self.assertIn(done.returncode, (0, 1), done.stdout + done.stderr)
        reply = json.loads(done.stdout)
        if 'the test sandbox is not available' in (reply['cause'] or ''):
            self.assertEqual(done.returncode, 1)
            self.assertEqual((reply['status'], reply['before']), ('refused', {EQUAL: None}))
            self.assertFalse((self.out / 'iteration-1/proposals').exists())
            self.skipTest(reply['cause'])
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual((reply['before'], reply['after']), ({EQUAL: 'failure'}, {EQUAL: 'passed'}))
        stored = json.loads(Path(reply['proposal']).read_text())
        self.assertEqual(stored['test_result']['isolation'], 'sandbox-exec' if sys.platform == 'darwin' else 'bwrap')


if __name__ == '__main__':
    unittest.main()
