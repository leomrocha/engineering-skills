"""Scope of a change of kb/improve.py: keys of a proposal, rule for a generic change in the command apply and in step
builder-change, command evidence (section "Changes to code, skills, scripts, instructions and commands" of
kb/IMPROVEMENT-LOOP.md)."""
import contextlib
import difflib
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_improve  # noqa: E402  (fixture classes: MeasureRepo, BuilderChangeTest)

improve = test_improve.improve

KB_FILE = 'kb/demo/kb.json'
KB_TEXT = '{\n  "domain": "demo"\n}\n'
KB_PATCH = ''.join(difflib.unified_diff(
    KB_TEXT.splitlines(keepends=True), '{\n  "domain": "demo",\n  "label": "Demo"\n}\n'.splitlines(keepends=True),
    f'a/{KB_FILE}', f'b/{KB_FILE}'))
PASSING_TEST = 'test_demo.DemoTest.test_passes'
FAILURE = ('tests.failure', test_improve.TEST_FAILURE)


class ScopeTest(test_improve.MeasureRepoTestCase):
    """The MeasureRepo fixture with a Git user and the file kb/demo/kb.json in its commit: kb/demo is the folder of
    the knowledge base demo."""

    def setUp(self):
        super().setUp()
        for key, value in (('user.name', 'test'), ('user.email', 'test@example.org')):
            subprocess.run(['git', '-C', str(self.repo.root), 'config', key, value], check=True)
        (self.repo.root / KB_FILE).write_text(KB_TEXT, encoding='utf-8')
        self.git('add', KB_FILE)
        self.git('commit', '-q', '-m', 'kb file')
        self.head = self.git('rev-parse', 'HEAD')
        self.folder = self.repo.root / 'tmp/loop/iteration-1/builder-change'
        self.proposal = self.repo.root / 'tmp/loop/iteration-1/proposals/P-1.json'

    git = test_improve.BuilderChangeTest.git
    deliver = test_improve.BuilderChangeTest.deliver

    def run_change(self, patch, options=(), tests=(test_improve.TEST_FAILURE,)):
        """Run the steps up to step builder-change, deliver the change of finding 1 without a second target, run
        again. Result: the changes of builder-change.json."""
        target, inputs = test_improve.FILES_TARGET, test_improve.SOURCE_INPUT
        code, _, err = self.repo.run(target, inputs, steps=test_improve.builder_steps(), options=options)
        self.assertEqual(code, 3, err)
        self.deliver(patch, tests, other_target=False)
        code, _, err = self.repo.run(target, inputs, steps=test_improve.builder_steps(), options=options)
        self.assertEqual(code, 3, err)
        return self.repo.read('tmp/loop/iteration-1/builder-change/builder-change.json')['changes']

    def call(self, *argv):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = improve.main([*argv, *([improve.NO_SANDBOX] if argv[0] == 'apply' else [])], root=self.repo.root)
        return code, stdout.getvalue(), stderr.getvalue()

    def finding_line(self):
        return next(line for line in self.repo.lines('tmp/loop/findings.jsonl') if (line['check'], line['item']) ==
                    FAILURE)

    def findings_file(self, name, lines):
        path = self.repo.root / 'tmp' / name / 'findings.jsonl'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(''.join(json.dumps(line) + '\n' for line in lines), encoding='utf-8')
        return path

    def test_path_scope_and_patch_scope(self):
        root = self.repo.root
        (root / 'kb' / 'other').mkdir()
        (root / 'kb' / 'other' / 'kb.json').write_text('{}\n', encoding='utf-8')
        (root / 'tests' / 'fixtures' / 'x').mkdir(parents=True)
        (root / 'tests' / 'fixtures' / 'x' / 'kb.json').write_text('{}\n', encoding='utf-8')
        self.assertEqual(improve.kb_folders(root), ['kb/demo', 'kb/other'])
        self.assertIsNone(improve.path_scope(root, 'tests/fixtures/x/data.json'))
        self.assertEqual(improve.path_scope(root, 'kb/demo/checks.json'), 'demo')
        self.assertEqual(improve.path_scope(root, 'tests/demo/test_rules.py'), 'demo')
        self.assertEqual(improve.path_scope(root, 'src/demo/rules.py'), 'demo')
        self.assertIsNone(improve.path_scope(root, 'kb/checks.json'))
        self.assertIsNone(improve.path_scope(root, 'kb/improve.py'))
        self.assertIsNone(improve.path_scope(root, 'skills/knowledge-curation/agents/terms.md'))
        self.assertIsNone(improve.path_scope(root, 'tests/test_demo.py'))
        self.assertEqual(improve.patch_scope(root, ['kb/demo/checks.json', 'tests/demo/test_rules.py']),
                         ('kb', 'demo'))
        self.assertEqual(improve.patch_scope(root, ['kb/demo/checks.json', 'kb/other/checks.json']),
                         ('generic', None))
        self.assertEqual(improve.patch_scope(root, ['kb/demo/checks.json', 'kb/improve.py']), ('generic', None))
        self.assertEqual(improve.patch_scope(root, ['skills/knowledge-curation/agents/terms.md']),
                         ('generic', None))

    def test_generic_proposal_with_findings_of_1_target_stays_a_proposal(self):
        changes = self.run_change(test_improve.demo_patch('self.assertTrue(number)'))
        self.assertEqual(changes[0]['status'], 'proposal')
        line = self.finding_line()
        self.assertEqual(line['cause_text'], test_improve.FIX_CAUSE)
        [name] = line['targets']
        proposal = self.repo.read('tmp/loop/iteration-1/proposals/P-1.json')
        self.assertEqual(list(proposal), list(improve.PROPOSAL_KEYS))
        self.assertEqual((proposal['scope'], proposal['kb'], proposal['target_name'], proposal['cause']),
                         ('generic', None, name, test_improve.FIX_CAUSE))
        self.assertEqual(proposal['finding_keys'], [dict(kb='kb/demo', check=FAILURE[0], item=FAILURE[1],
                                                         cause='builder')])
        code, _, err = self.call('apply', '--proposal', str(self.proposal))
        self.assertEqual(code, 1, err)
        self.assertIn(improve.GENERIC_RULE, err)
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.head)
        self.assertEqual(self.git('status', '--porcelain'), '')
        result = self.repo.read('tmp/loop/iteration-1/proposals/P-1.apply.json')
        self.assertEqual((result['status'], result['scope'], result['kb'], result['targets']),
                         ('refused', 'generic', None, [name]))
        self.assertIn(f'code found the targets {name}', result['cause'])
        self.assertIn(improve.GENERIC_RULE, result['cause'])
        self.assertEqual([(line['check'], line['item']) for line in result['evidence']], [FAILURE])
        self.assertNotIn('test_result', result)
        # A second findings file with an open line of the same check and item in another target: applied.
        other = self.findings_file('other', [dict(check=FAILURE[0], item=FAILURE[1], kb='kb/other', cause='builder',
                                                  status='open', targets=['other-target'])])
        code, out, err = self.call('apply', '--proposal', str(self.proposal), '--findings', str(other))
        self.assertEqual(code, 0, err)
        head = self.git('rev-parse', 'HEAD')
        self.assertIn(f'applied, commit {head}', out)
        self.assertEqual(self.git('rev-parse', 'HEAD~1'), self.head)
        self.assertEqual(self.git('status', '--porcelain'), '')
        result = self.repo.read('tmp/loop/iteration-1/proposals/P-1.apply.json')
        self.assertEqual((result['status'], result['scope'], result['targets']),
                         ('applied', 'generic', sorted([name, 'other-target'])))

    def test_kb_proposal_applies_and_a_finding_key_of_another_knowledge_base_refuses_it(self):
        changes = self.run_change(KB_PATCH, tests=(PASSING_TEST,))
        self.assertEqual(changes[0]['status'], 'proposal')
        proposal = self.repo.read('tmp/loop/iteration-1/proposals/P-1.json')
        self.assertEqual((proposal['scope'], proposal['kb'], proposal['files']), ('kb', 'demo', [KB_FILE]))
        stored = dict(proposal, scope='generic', finding_keys=[dict(proposal['finding_keys'][0], kb='kb/other')])
        self.proposal.write_text(json.dumps(stored), encoding='utf-8')
        code, _, err = self.call('apply', '--proposal', str(self.proposal))
        self.assertEqual(code, 1, err)
        self.assertIn('scope kb demo: the finding keys name another knowledge base: kb/other', err)
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.head)
        self.assertEqual(self.git('status', '--porcelain'), '')
        # A finding key without check: a refusal with the exit code 2, no traceback.
        self.findings_file('nocheck', [dict(item=FAILURE[1], kb='kb/demo', status='open', targets=['x'])])
        stored = dict(proposal, finding_keys=[dict(kb='kb/demo', item=FAILURE[1], cause='builder')])
        self.proposal.write_text(json.dumps(stored), encoding='utf-8')
        code, _, err = self.call('apply', '--proposal', str(self.proposal), '--findings',
                                 str(self.repo.root / 'tmp/nocheck/findings.jsonl'))
        self.assertEqual(code, 2, err)
        self.assertIn('the key finding_keys holds an object without check', err)
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.head)
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.proposal.write_text(json.dumps(proposal), encoding='utf-8')
        code, _, err = self.call('apply', '--proposal', str(self.proposal))
        self.assertEqual(code, 1, err)
        self.assertIn(f'the test of the finding {FAILURE[1]} has the outcome failure', err)
        content = [dict(kb='kb/demo', check='source.closure.x', item='i1', cause='content')]
        self.proposal.write_text(json.dumps(dict(proposal, finding_keys=content)), encoding='utf-8')
        code, _, err = self.call('apply', '--proposal', str(self.proposal))
        self.assertEqual(code, 0, err)
        self.assertNotEqual(self.git('rev-parse', 'HEAD'), self.head)
        self.assertIn('"label": "Demo"', (self.repo.root / KB_FILE).read_text(encoding='utf-8'))
        result = self.repo.read('tmp/loop/iteration-1/proposals/P-1.apply.json')
        self.assertEqual((result['status'], result['scope'], result['kb']), ('applied', 'kb', 'demo'))

    def test_builder_change_keeps_a_generic_patch_of_1_target_as_proposal(self):
        changes = self.run_change(test_improve.demo_patch('self.assertTrue(number)'), options=('--apply-changes',))
        [name] = self.finding_line()['targets']
        self.assertEqual(changes[0]['status'], 'proposal')
        self.assertEqual(changes[0]['kept_as_proposal'],
                         [f'scope generic: code found the targets {name}; {improve.GENERIC_RULE}'])
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.head)
        self.assertEqual(self.git('status', '--porcelain'), '')
        brief = self.repo.read('tmp/loop/iteration-1/builder-change/briefs/1.json')
        self.assertIn('cause', brief['change_keys'])
        self.assertTrue(any(improve.GENERIC_RULE in rule for rule in brief['rules']))

    def test_evidence_command_prints_the_targets(self):
        first = self.findings_file('a', [
            dict(check='source.closure.x', item='i1', kb='kb/demo', cause='content', status='open', targets=['A']),
            dict(check=FAILURE[0], item=FAILURE[1], kb='kb/demo', cause='builder', status='closed', targets=['C'])])
        second = self.findings_file('b', [
            dict(check='source.closure.x', item='i2', kb='kb/other', cause='content', status='reopened',
                 targets=['B']),
            dict(check=FAILURE[0], item='other', kb='kb/other', cause='builder', status='open', targets=['D'])])
        code, out, err = self.call('evidence', '--check', 'source.closure.x', '--findings', str(first), str(second))
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out), dict(check='source.closure.x', item=None, targets=['A', 'B'], lines=2, occurrences=0,
                                               generic_allowed=True, reason='targets'))
        code, out, err = self.call('evidence', '--check', FAILURE[0], '--item', json.dumps(FAILURE[1]),
                                   '--findings', str(first), str(second))
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out), dict(check=FAILURE[0], item=FAILURE[1], targets=[], lines=0, occurrences=0,
                                               generic_allowed=False, reason=None))
        lines, targets = improve.generic_evidence(
            [dict(kb='kb/demo', check=FAILURE[0], item=FAILURE[1], cause='builder')], [first, second])
        self.assertEqual(([line['status'] for line in lines], targets), (['closed'], ['C']))
        code, _, err = self.call('evidence', '--check', 'x.y', '--findings', str(self.repo.root / 'tmp/none.jsonl'))
        self.assertEqual(code, 2)
        self.assertIn('no findings file', err)

    def test_a_repeated_issue_of_the_project_log_permits_a_generic_change(self):
        def line(**fields):
            return dict(dict(check='log.issue', item='i', kb=None, cause='builder', status='not fixed', targets=['harness'],
                             occurrences=2, affected=2), **fields)
        key = dict(kb=None, check='log.issue', item='i', cause='builder')
        for given, permitted, count in (
                ([line()], True, 2), ([line(status='reopened', occurrences=7)], True, 7), ([line(occurrences=1)], False, 1),
                ([line(occurrences=1, affected=9)], False, 1), ([line(occurrences=1), line(item='other', occurrences=9)], False, 1),
                ([line(occurrences=1, targets=['harness', 'search'])], True, 1), ([line(occurrences=None)], False, 0)):
            with self.subTest(given=given):
                path = self.findings_file('log', given)
                result = improve.scope_check(self.repo.root, ['kb/improve.py'], [key], [path])
                self.assertEqual((not result['errors'], result['occurrences']), (permitted, count))
                code, out, err = self.call('evidence', '--check', 'log.issue', '--item', '"i"', '--findings', str(path))
                self.assertEqual((code, json.loads(out)['generic_allowed'], json.loads(out)['occurrences']), (0, permitted, count), err)
        # The count of the affected records of a knowledge base finding is no occurrence.
        path = self.findings_file('kb', [line(check='source.closure.x', kb='kb/demo', affected=9)])
        result = improve.scope_check(self.repo.root, ['kb/improve.py'], [dict(key, check='source.closure.x', kb='kb/demo')], [path])
        self.assertEqual((len(result['errors']), result['occurrences']), (1, 0))


if __name__ == '__main__':
    unittest.main()
