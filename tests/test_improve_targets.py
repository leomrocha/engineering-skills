"""Findings per target of kb/improve.py: key targets of a finding line, reopened findings of another target, guard of
the held-out file (sections "Findings", "Held-out competency questions" and "Several targets in one database" of
kb/IMPROVEMENT-LOOP.md)."""
import copy
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_improve  # noqa: E402  (fixture classes: Repo, MeasureRepo, fixture, close_steps, write_build_state)

improve = test_improve.improve

# Target A: the domain demo and the test module of the failing test. Target B: the domain other. The kb_domain rows
# demo and other of the MeasureRepo database hold the 2 targets.
TARGET_A = [{'kind': 'domain', 'domain_id': 'demo'}, {'kind': 'files', 'paths': ['tests/test_demo.py']}]
TARGET_B = [{'kind': 'domain', 'domain_id': 'other'}]
INPUT = [{'kind': 'sources', 'ids': ['S-1', 'S-2']}]
FAILURE = ('tests.failure', test_improve.TEST_FAILURE)
PASSING_TESTS = test_improve.DEMO_TESTS.replace('self.assertEqual(number, 0)', 'self.assertTrue(number)')
HELD_OUT = 'kb/demo/held-out.sql'
HELD_OUT_BLOCKS = ('CQ-HO-01', 'CQ-HO-02')


class TargetsRepoTestCase(unittest.TestCase):
    """The MeasureRepo fixture with a Git user, and the runs of the iterations in one folder DIR (tmp/loop)."""

    def setUp(self):
        self.repo = test_improve.MeasureRepo()
        self.addCleanup(self.repo.close)
        for key, value in (('user.name', 'test'), ('user.email', 'test@example.org')):
            subprocess.run(['git', '-C', str(self.repo.root), 'config', key, value], check=True)

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.repo.root), *args], check=True, capture_output=True,
                              text=True).stdout.strip()

    def write_tests(self, text):
        (self.repo.root / 'tests' / 'test_demo.py').write_text(text, encoding='utf-8')

    def run_iteration(self, target, name, change):
        code, _, err = self.repo.run(target, INPUT, steps=test_improve.close_steps(change), target_name=name)
        self.assertEqual(code, 0, err)

    def lines(self):
        return {(line['check'], line['item']): line for line in self.repo.lines('tmp/loop/findings.jsonl')}

    def repair(self, context):
        """Step content-change of iteration 1: the failing test passes."""
        self.write_tests(PASSING_TESTS)
        return {}

    def first_iteration(self):
        """Iteration 1 with target A: the change repairs the failing test, and step close closes its finding."""
        self.run_iteration(TARGET_A, 'alpha', self.repair)
        line = self.lines()[FAILURE]
        self.assertEqual((line['status'], line['closed_by'], line['targets']), ('closed', 1, ['alpha']))


class ReopenedOtherTargetTest(TargetsRepoTestCase):
    def test_content_change_of_target_b_reopens_a_closed_finding_of_target_a_in_step_close(self):
        self.first_iteration()

        def bring_back(context):
            """Step content-change of iteration 2: kb/build.py ran (key command), and the failing test is back."""
            self.write_tests(test_improve.DEMO_TESTS)
            path = context['folder'] / improve.CONTENT_CHANGE_FILE
            improve.write_json(path, dict(iteration=context['iteration'], command=['kb/build.py', '--rerun', 'facts'],
                                          returncode=0))
            return dict(content_change=str(path))

        self.run_iteration(TARGET_B, 'beta', bring_back)
        line = self.lines()[FAILURE]
        self.assertEqual((line['status'], line['closed_by'], line['reopen_count'], line['targets']),
                         ('reopened', 1, 1, ['alpha']))
        self.assertEqual(line['reopened_by'], dict(iteration=2, step='close', target_name='beta'))
        findings = self.repo.read('tmp/loop/iteration-2/findings/findings.json')
        self.assertEqual(findings['reopened_other_target'], [])
        close = self.repo.read('tmp/loop/iteration-2/close/close.json')
        [entry] = close['reopened_other_target']
        self.assertEqual((entry['check'], entry['item'], entry['in_target'], entry['targets'], entry['closed_by']),
                         (*FAILURE, False, ['alpha'], 1))
        self.assertEqual(close['against'], dict(content_change=True, commits=[]))
        self.assertIn(entry, close['reopened'])
        outputs = {record['step']: record['outputs'] for record in self.repo.read('tmp/loop/state.json')['finished']
                   if record['iteration'] == 2}
        self.assertEqual(outputs['close']['reopened_other_target'], 1)
        report = self.repo.read('tmp/loop/iteration-2/report.json')
        listed = report['findings']['reopened_other_target']
        self.assertEqual(listed['findings'], [])
        self.assertEqual([(item['check'], item['item'], item['against']) for item in listed['close']],
                         [(*FAILURE, dict(content_change=True, commits=[]))])
        self.assertEqual(report['changes_and_proposals']['reopened_against'], 1)
        first = self.repo.read('tmp/loop/iteration-1/close/close.json')
        self.assertEqual((first['reopened_other_target'], first['against']),
                         ([], dict(content_change=False, commits=[])))

    def test_defect_back_before_iteration_2_reopens_the_line_in_step_findings(self):
        self.first_iteration()
        self.write_tests(test_improve.DEMO_TESTS)
        (self.repo.root / 'notes.txt').write_text('note\n', encoding='utf-8')
        self.git('add', 'notes.txt')
        self.git('commit', '-q', '-m', 'docs: note between the iterations')
        head = self.git('rev-parse', 'HEAD')
        self.run_iteration(TARGET_B, 'beta', lambda context: {})
        line = self.lines()[FAILURE]
        self.assertEqual((line['status'], line['closed_by'], line['reopen_count'], line['last_iteration']),
                         ('reopened', 1, 1, 2))
        self.assertEqual(line['reopened_by'], dict(iteration=2, step='findings', target_name='beta'))
        findings = self.repo.read('tmp/loop/iteration-2/findings/findings.json')
        [entry] = findings['reopened_other_target']
        self.assertEqual((entry['check'], entry['item'], entry['targets'], entry['closed_by']),
                         (*FAILURE, ['alpha'], 1))
        self.assertIn(dict(commit=head, subject='docs: note between the iterations'), entry['suspects'])
        self.assertLessEqual(len(entry['suspects']), improve.MAX_SUSPECTS)
        self.assertNotIn(FAILURE, [(record['check'], record['item']) for record in findings['records']])
        close = self.repo.read('tmp/loop/iteration-2/close/close.json')
        self.assertEqual(close['reopened_other_target'], [])
        report = self.repo.read('tmp/loop/iteration-2/report.json')
        self.assertEqual([(item['check'], item['item']) for item in
                          report['findings']['reopened_other_target']['findings']], [FAILURE])
        self.assertEqual(report['changes_and_proposals']['reopened_against'], 0)

    def test_against_lists_the_commits_of_applied_builder_changes_only(self):
        folder = self.repo.root / 'tmp' / 'against'
        folder.mkdir(parents=True)
        path = folder / improve.BUILDER_CHANGE_FILE
        applied = dict(number=1, status='applied', commit='a' * 40)
        reverted = dict(number=2, status='applied', commit='b' * 40)
        improve.write_json(path, dict(changes=[applied, reverted, dict(number=3, status='failed', cause='x')]))
        outputs = {'builder-change': dict(builder_change=str(path), commits=['a' * 40, 'b' * 40])}
        self.assertEqual(improve.against_of(dict(outputs=outputs)),
                         dict(content_change=False, commits=['a' * 40, 'b' * 40]))
        # Step measure-after reverts change 2 (revert_change): the status becomes proposal, the commit stays.
        reverted.update(status='proposal', proposal='p.md', revert_commit='c' * 40)
        improve.write_json(path, dict(changes=[applied, reverted]))
        self.assertEqual(improve.against_of(dict(outputs=outputs)), dict(content_change=False, commits=['a' * 40]))
        self.assertEqual(improve.against_of(dict(outputs={})), dict(content_change=False, commits=[]))

    def test_suspects_state_the_total_and_the_command_for_the_rest(self):
        out = self.repo.root / 'tmp' / 'suspects'
        start = self.git('rev-parse', 'HEAD')
        test_improve.add_line(out / 'iterations.jsonl', dict(iteration=1, commit=start))
        for number in range(21):
            self.git('commit', '-q', '--allow-empty', '-m', f'docs: note {number}')
        head = self.git('rev-parse', 'HEAD')
        limited = improve.suspect_commits(self.repo.root, out, 1, head, 20)
        self.assertEqual((len(limited['suspects']), limited['suspects_total']), (20, 21))
        self.assertIn(f'{start}..{head}', limited['suspects_rest'])
        for limit in (None, 21, improve.MAX_SUSPECTS):
            every = improve.suspect_commits(self.repo.root, out, 1, head, limit)
            self.assertEqual((len(every['suspects']), every['suspects_total'], every['suspects_rest']), (21, 21, None))
        config = test_improve.fixture('run-config.json')
        for value, refused in ((5, False), (None, False), (0, True), ('all', True)):
            errors = improve.check_run_config(dict(config, max_suspects=value))
            self.assertEqual(any('max_suspects' in error for error in errors), refused, errors)

    def test_suspects_of_an_absent_commit_and_a_line_without_the_new_keys(self):
        self.assertEqual(improve.suspect_commits(self.repo.root, self.repo.root / 'tmp' / 'absent', 1,
                                                 self.repo.head),
                         dict(suspects=[], suspects_total=None, suspects_rest=None))
        path = self.repo.root / 'tmp' / 'old' / 'findings.jsonl'
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(dict(check='a.b', item='x', kb='kb/demo', status='open')) + '\n',
                        encoding='utf-8')
        [line] = improve.read_findings(path)
        self.assertEqual((line['targets'], line['reopened_by'], line['reopen_count']), ([], None, 0))


class TargetsKeyTest(TargetsRepoTestCase):
    def test_a_finding_inside_2_targets_holds_both_names(self):
        alpha = ('source.structure.entity_without_relation', 'ex:Alpha')
        self.run_iteration([{'kind': 'domain', 'domain_id': 'demo'}], 'first-target', lambda context: {})
        self.assertEqual(self.lines()[alpha]['targets'], ['first-target'])
        self.run_iteration([{'kind': 'checks', 'names': ['source.structure']}], 'a-second-target',
                           lambda context: {})
        lines = self.lines()
        self.assertEqual(lines[alpha]['targets'], ['a-second-target', 'first-target'])
        beta = ('source.structure.entity_without_relation', 'ex:Beta')
        self.assertEqual(lines[beta]['targets'], ['a-second-target'])


class HeldOutGuardTest(TargetsRepoTestCase):
    def test_held_out_file_that_git_does_not_ignore_gets_a_refusal(self):
        data = dict(iterations=[dict(kb='kb/demo', db='kb/demo/demo.sqlite3', build_out='_local/build', input=INPUT,
                                     target=TARGET_B, held_out='kb/demo/questions.md')])
        errors = improve.check_iteration_file(data, self.repo.root)
        self.assertIn('iterations[0]: held_out kb/demo/questions.md: Git does not ignore the file; a held-out file '
                      'lies in a folder that Git ignores', errors)
        ignored = copy.deepcopy(data)
        ignored['iterations'][0]['held_out'] = HELD_OUT
        self.assertEqual(improve.check_iteration_file(ignored, self.repo.root), [])
        shutil.rmtree(self.repo.root / '.git')
        self.assertEqual(improve.check_iteration_file(data, self.repo.root), [])

    def test_fixture_held_out_file_of_the_repo_fixture_passes(self):
        repo = test_improve.Repo()
        self.addCleanup(repo.close)
        data = test_improve.fixture('iteration.json')
        self.assertEqual(improve.check_iteration_file(data, repo.root), [])
        (repo.root / '.gitignore').write_text('/tmp/\n', encoding='utf-8')
        self.assertIn('iterations[0]: held_out kb/held-out.sql: Git does not ignore the file; a held-out file lies '
                      'in a folder that Git ignores', improve.check_iteration_file(data, repo.root))

    def test_agent_files_name_no_held_out_file_and_a_failing_block_gives_no_finding(self):
        test_improve.write_build_state(self.repo)
        settings = test_improve.fixture('run-config.json')
        settings['findings_per_iteration'] = 20
        steps = {step: improve.STEP_FUNCTIONS[step] for step in ('start', 'measure', 'findings', 'select',
                                                                 'builder-change', 'content-change')}
        target, inputs = test_improve.FIXTURE_TARGET, test_improve.FIXTURE_INPUT
        code, _, err = self.repo.run(target, inputs, config=settings, steps=steps, held_out=HELD_OUT)
        self.assertEqual(code, 3, err)
        folder = self.repo.root / 'tmp' / 'loop' / 'iteration-1'
        brief_file = folder / 'builder-change' / 'briefs' / '1.json'
        brief = json.loads(brief_file.read_text(encoding='utf-8'))
        Path(brief['change_file']).write_text(json.dumps(dict(
            finding=[[brief['finding']['check'], brief['finding']['item']]], patch=None, tests=[],
            reason='no change', evidence=[], cause='no file causes the finding.')), encoding='utf-8')
        code, _, err = self.repo.run(target, inputs, config=settings, steps=steps, held_out=HELD_OUT)
        self.assertEqual(code, 3, err)
        step_files = [path for path in sorted((folder / 'content-change').glob('*.json'))
                      if path.name != improve.CONTENT_CHANGE_FILE]
        self.assertTrue(step_files)
        measures = self.repo.read('tmp/loop/iteration-1/measure/measures.json')
        self.assertEqual(measures['held_out'], dict(blocks=2, by_status={'PASS': 1, 'FAIL': 1}, not_passed=1))
        agent_files = [*step_files, *sorted((folder / 'builder-change' / 'briefs').glob('*.json')),
                       folder / improve.TASKS_FILE, folder / 'findings' / 'findings.json',
                       folder / 'select' / 'selection.json']
        for path in agent_files:
            with self.subTest(file=str(path.relative_to(folder))):
                text = path.read_text(encoding='utf-8')
                for name in ('held-out.sql', 'held_out', *HELD_OUT_BLOCKS):
                    self.assertNotIn(name, text)
        lines = self.repo.lines('tmp/loop/findings.jsonl')
        self.assertTrue(lines)
        self.assertEqual([line for line in lines if line['item'] in HELD_OUT_BLOCKS], [])
        steps.update({'content-change': lambda context: {}, 'measure-after': improve.step_measure_after,
                      'close': improve.step_close, 'report': improve.step_report})
        code, _, err = self.repo.run(target, inputs, config=settings, steps=steps, held_out=HELD_OUT)
        self.assertEqual(code, 0, err)
        close = self.repo.read('tmp/loop/iteration-1/close/close.json')
        self.assertEqual([item for item in close['opened'] if item['item'] in HELD_OUT_BLOCKS], [])
        report = self.repo.read('tmp/loop/iteration-1/report.json')
        for side in ('before', 'after'):
            self.assertEqual(report['measures'][side]['held_out'],
                             dict(blocks=2, by_status={'PASS': 1, 'FAIL': 1}, not_passed=1))
        self.assertIn(dict(step='measure-after', check='held_out', not_passed=1), report['failed_checks']['checks'])
        self.assertEqual([line for line in self.repo.lines('tmp/loop/findings.jsonl')
                          if line['item'] in HELD_OUT_BLOCKS], [])

    def test_gate_finding_with_the_identifier_of_a_held_out_block_stays(self):
        folder = self.repo.root / 'tmp' / 'blocks'
        folder.mkdir(parents=True)
        improve.write_json(folder / 'held-out.json', dict(file='x', blocks=[['CQ-HO-02', 'FAIL']]))
        improve.write_json(folder / 'defects.json', dict(lists={'not_passed': ['CQ-HO-02', 'CQ-DM-02']}))
        measures = dict(gate=dict(checks={'source.cq': dict(status='FAIL', defects_file=str(folder / 'defects.json'))}))
        found, measured = improve.collect_defects(folder, measures)
        self.assertEqual(measured, ['source.cq'])
        self.assertEqual(sorted((finding['check'], finding['item']) for finding in found.values()),
                         [('source.cq.not_passed', 'CQ-DM-02'), ('source.cq.not_passed', 'CQ-HO-02')])


if __name__ == '__main__':
    unittest.main()
