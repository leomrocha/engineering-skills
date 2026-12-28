"""Count patch and test subprocess launches in the engine proposal and application commands."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

from test_engine_loop import BELOW, CODE_PATCH, EQUAL, FIXED, NEW_TEST, TESTS, EngineCase, engine_loop


class EngineReplayTest(EngineCase):
    def setUp(self):
        super().setUp()
        self.repeated()
        self.findings()

    def run_engine(self, command, argument, path, code=0):
        """Trace actual subprocess launches while running the normal command in this process."""
        launches = []
        popen = subprocess.Popen

        def launch(args, *pos, **kwargs):
            if args[:2] == ['git', '-C'] and args[3:4] == ['apply']:
                directory = Path(args[2])
                phase = directory.parent.name if directory.name == 'tree' else 'working tree'
                launches.append((phase, 'git apply', *args[4:-1]))
            if args[:3] == [sys.executable, '-B', '-c'] and kwargs.get('cwd'):
                directory = Path(kwargs['cwd'])
                if directory.name == 'tree':
                    launches.append((directory.parent.name, 'tests'))
            return popen(args, *pos, **kwargs)

        with patch.dict(os.environ, self.env, clear=True), patch.object(subprocess, 'Popen', side_effect=launch):
            output = io.StringIO()
            with redirect_stdout(output):
                actual = engine_loop.main(['--root', str(self.root), command, '--out', str(self.out),
                                           argument, str(path), '--no-sandbox'])
        self.assertEqual(actual, code, output.getvalue())
        return json.loads(output.getvalue()), launches

    def make_proposal(self, **fields):
        return self.run_engine('propose', '--change', self.change(**fields))

    def apply_with_launches(self, path, code=0):
        return self.run_engine('apply', '--proposal', path, code)

    @staticmethod
    def trial_launches(launches):
        return [launch for launch in launches if launch[0] in ('before', 'after')]

    def assert_replay(self, launches, *, patched_tests=True):
        expected = [('before', 'git apply', '--check')]
        if patched_tests:
            expected.append(('before', 'git apply', '--include=tests/test_torque.py'))
        expected.extend([('before', 'tests'), ('after', 'git apply'), ('after', 'tests')])
        self.assertEqual(self.trial_launches(launches), expected)

    def test_proposal_and_apply_each_prove_failure_and_pass_in_separate_trials(self):
        proposal, proposed = self.make_proposal()
        self.assert_replay(proposed)
        self.assertEqual((proposal['before'], proposal['after']), ({EQUAL: 'failure'}, {EQUAL: 'passed'}))
        self.unchanged()

        applied, launched = self.apply_with_launches(proposal['proposal'])
        self.assert_replay(launched)
        self.assertEqual([item for item in launched if item[0] == 'working tree'],
                         [('working tree', 'git apply', '--cached', '--check'),
                          ('working tree', 'git apply', '--numstat', '-z', '--'),
                          ('working tree', 'git apply', '--check'),
                          ('working tree', 'git apply', '--check'), ('working tree', 'git apply')])
        record = json.loads(Path(proposal['proposal']).with_suffix('.apply.json').read_text(encoding='utf-8'))
        self.assertEqual(record['replay'], dict(before=proposal['before'], after=proposal['after']))
        self.assertEqual(applied['commit'], self.git('rev-parse', 'HEAD'))
        self.assertEqual((self.root / 'harness/torque.py').read_text(encoding='utf-8'), FIXED)
        self.assertEqual(self.git('status', '--porcelain'), '')

        repeated, launched = self.apply_with_launches(proposal['proposal'])
        self.assertEqual(repeated['commit'], applied['commit'])
        self.assertEqual(self.trial_launches(launched), [])

    def test_code_only_patch_checks_the_baseline_without_applying_test_files(self):
        self.commit_file('tests/test_torque.py', TESTS + NEW_TEST)
        proposal, launched = self.make_proposal(patch=CODE_PATCH)
        self.assert_replay(launched, patched_tests=False)
        self.assertEqual((proposal['before'], proposal['after']), ({EQUAL: 'failure'}, {EQUAL: 'passed'}))
        applied, launched = self.apply_with_launches(proposal['proposal'])
        self.assert_replay(launched, patched_tests=False)
        self.assertEqual(applied['states'], {'torque-limit': 'fixed'})

    def test_interrupted_apply_with_uncommitted_effect_restarts_with_fresh_trials(self):
        proposal, _ = self.make_proposal()
        path = Path(proposal['proposal'])
        patch_path = path.with_suffix('.patch')
        self.git('apply', str(patch_path))
        path.with_suffix('.apply.json').write_text(json.dumps(dict(status='applying')), encoding='utf-8')

        applied, launched = self.apply_with_launches(path)
        self.assert_replay(launched)
        self.assertIn(('working tree', 'git apply', '--reverse'), launched)
        self.assertEqual((applied['status'], self.git('rev-parse', 'HEAD~1')), ('applied', self.head))
        self.assertEqual(self.git('status', '--porcelain'), '')

    def test_interrupted_apply_without_effect_runs_the_trials_and_creates_the_commit(self):
        proposal, _ = self.make_proposal()
        path = Path(proposal['proposal'])
        path.with_suffix('.apply.json').write_text(json.dumps(dict(status='applying')), encoding='utf-8')
        self.unchanged()

        applied, launched = self.apply_with_launches(path)
        self.assert_replay(launched)
        self.assertEqual((applied['status'], self.git('rev-parse', 'HEAD~1')), ('applied', self.head))
        self.assertEqual((self.root / 'harness/torque.py').read_text(encoding='utf-8'), FIXED)

    def test_missing_and_stale_proposal_evidence_cannot_launch_apply_trials(self):
        proposal, _ = self.make_proposal()
        path = Path(proposal['proposal'])
        record = json.loads(path.read_text(encoding='utf-8'))
        for proof in (None, dict(record['replay'], patch_sha256='0' * 64)):
            with self.subTest(proof=proof):
                path.write_text(json.dumps(dict(record, replay=proof)), encoding='utf-8')
                refused, launched = self.apply_with_launches(path, code=1)
                self.assertIn('the key replay holds no test result', refused['cause'])
                self.assertEqual(self.trial_launches(launched), [])
                self.unchanged()

    def test_matching_patch_digest_does_not_replace_the_baseline_test(self):
        proposal, _ = self.make_proposal()
        path = Path(proposal['proposal'])
        record = json.loads(path.read_text(encoding='utf-8'))
        path.write_text(json.dumps(dict(record, tests=[BELOW])), encoding='utf-8')
        refused, launched = self.apply_with_launches(path, code=1)
        self.assert_replay(launched)
        self.assertIn('no named test fails before', refused['cause'])
        self.unchanged()

    def test_changed_test_at_application_refuses_the_commit_and_preserves_its_baseline(self):
        other = 'tests/test_independent.py'
        test = ('import unittest\n\nclass Independent(unittest.TestCase):\n'
                '    def test_unaffected(self):\n        self.assertTrue(True)\n')
        item = 'test_independent.Independent.test_unaffected'
        self.commit_file(other, test)
        proposal, launched = self.make_proposal(tests=(EQUAL, item))
        self.assert_replay(launched)
        self.assertEqual(proposal['after'][item], 'passed')
        self.commit_file(other, test.replace('True)', 'False)'))
        head = self.git('rev-parse', 'HEAD')

        refused, launched = self.apply_with_launches(proposal['proposal'], code=1)
        self.assert_replay(launched)
        self.assertIn(f'{item}: failure', refused['cause'])
        self.assertEqual((self.git('rev-parse', 'HEAD'), self.git('status', '--porcelain')), (head, ''))

    def test_full_candidate_patch_failure_launches_no_candidate_tests_and_allows_retry(self):
        change = self.change()
        copy_tracked = engine_loop.improve.copy_tracked

        def divergent_candidate(root, tree):
            copy_tracked(root, tree)
            if tree.parent.name == 'after':
                (tree / 'harness/torque.py').write_text('different checkout\n', encoding='utf-8')

        with patch.object(engine_loop.improve, 'copy_tracked', side_effect=divergent_candidate):
            refused, launched = self.run_engine('propose', '--change', change, code=1)
        self.assertIn('git apply on a copy:', refused['cause'])
        self.assertIn('patch does not apply', refused['cause'])
        self.assertEqual(self.trial_launches(launched),
                         [('before', 'git apply', '--check'),
                          ('before', 'git apply', '--include=tests/test_torque.py'),
                          ('before', 'tests'), ('after', 'git apply')])
        candidate = self.out / 'iteration-1/trials/1/after/tree'
        self.assertFalse(candidate.exists())
        self.unchanged()

        proposal, launched = self.run_engine('propose', '--change', change)
        self.assertEqual(proposal['status'], 'proposal')
        self.assert_replay(launched)

    def commit_file(self, name, text):
        (self.root / name).write_text(text, encoding='utf-8')
        self.git('add', name)
        self.git('commit', '-q', '-m', 'Change fixture test')
