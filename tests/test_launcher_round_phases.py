"""Round scheduling, proposal provenance, custody of existing files and Git changes."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1] / 'tools/improvement-loop'
sys.path.insert(0, str(TOOLS))
import launcher_phases as phases
from launcher_phase_git import run as git_op


class ScheduleTests(unittest.TestCase):
    def test_each_position_and_odd_mirror(self):
        for n in range(2, 10):
            rows = [phases.latin_order(n, r, 1) for r in range(1, n+1)]
            for col in zip(*rows):
                self.assertEqual(sorted(col), list(range(n)))
            if n % 2:
                for i in range(n):
                    self.assertEqual(phases.latin_order(n, n+i+1, 1), rows[i][::-1])
        self.assertEqual(phases.latin_order(9, 1, 1), [6, 1, 3, 5, 7, 2, 8, 4, 0])

    def test_measurement_change_detection_uses_local_imports_without_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            kb = root / 'kb'
            kb.mkdir()
            (kb / 'benchmark.py').write_text('import scores\n')
            (kb / 'scores.py').write_text('from common_score import metric\n')
            (kb / 'common_score.py').write_text('raise RuntimeError("never import to inspect")\n')
            (kb / 'unrelated.py').touch()
            self.assertEqual(phases.measurement_inputs(root),
                             {'kb/benchmark.py', 'kb/scores.py', 'kb/common_score.py',
                              'pyproject.toml', 'kb/benchmark/version.json'})

    def test_measurement_inputs_hold_each_data_file_that_a_measuring_module_names(self):
        import ast
        root = Path(__file__).resolve().parents[1]
        found = phases.measurement_inputs(root)
        for name in ('kb/ontology.sql', 'kb/schema.sql', 'kb/checks.json', 'kb/triage_rules.json', 'uv.lock',
                     'kb/ontology-engineering/oops_catalogue.json', 'tests/fixtures/ontology_defects.json',
                     'skills/knowledge-curation/agents/benchmark-answer.md'):
            self.assertIn(name, found)
        self.assertTrue(all((root / name).is_file() for name in found))
        self.assertIn('kb/ontology-engineering/checks.json', found)
        # A prompt of the build is no part of the measure: the comparison tests it.
        self.assertNotIn('skills/knowledge-curation/agents/pdf.md', found)

    def test_a_new_data_constant_of_a_measuring_module_is_a_measurement_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / 'kb/limits').mkdir(parents=True)
            (root / 'kb/benchmark.py').write_text("LIMITS = 'kb/limits/new.json'\nABSENT = 'kb/absent.json'\n"
                                                  "SCRIPT = 'local.sql'\nOUTSIDE = '../outside.json'\n")
            (root / 'kb/limits/new.json').touch()
            (root / 'kb/local.sql').touch()
            self.assertEqual(phases.measurement_inputs(root),
                             {'kb/benchmark.py', 'kb/limits/new.json', 'kb/local.sql', 'pyproject.toml',
                              'kb/benchmark/version.json'})

    def test_manager_scope_and_limit(self):
        task = dict(id='x', kind='change', scope='generic', title='x', proposal='', commit='', task='x')
        for tasks in ([task], [dict(task, scope='loop')] * 2,
                      [dict(task, scope='loop', id=str(i)) for i in range(7)]):
            with self.assertRaises(ValueError):
                phases.validated_tasks(dict(tasks=tasks, held=0))

    def test_only_collected_proposal_and_sibling_patch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            file = Path('tmp/improvement-loop/loops/a/iteration-1/proposals/P-1.json')
            path = root / file
            path.parent.mkdir(parents=True)
            patch = file.with_suffix('.patch')
            (root / patch).write_text('example')
            task = dict(proposal=str(file), scope='kb')
            data = dict(scope='kb', files=['kb/a/rule.json'], tests=['test_case'], patch=str(patch))
            row = dict(file=str(file), applied=False, proposal=data)
            ctx = SimpleNamespace(root=root)
            collection = dict(proposals=[row])
            path.write_text(json.dumps(data))
            self.assertEqual(phases.proposal_path(ctx, task, collection), str(file))
            for key, value in [('patch', '/outside.patch'), ('tests', ['--help']), ('files', ['.env']),
                               ('files', ['tmp/anything']), ('files', ['kb/a/ontology.sqlite3'])]:
                candidate = {**data, key: value}
                row['proposal'] = candidate
                path.write_text(json.dumps(candidate))
                with self.assertRaises(ValueError):
                    phases.proposal_path(ctx, task, collection)


class GitCustodyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.git('init', '-q', '-b', 'master')
        self.git('config', 'user.name', 'Test')
        self.git('config', 'user.email', 'test@example.invalid')
        (self.root / '.gitignore').write_text('tmp/\n')
        (self.root / 'existing').write_text('retained')
        (self.root / 'tests').mkdir()
        (self.root / 'tests/.keep').touch()
        self.addCleanup(patch.stopall)
        patch('launcher_phase_git.loop_sandbox.available', return_value=[]).start()
        self.tree = phases.candidate_path(self.root, 1, 1, 1)
        self.git('add', '.')
        self.git('commit', '-qm', 'Fixture')

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.root, text=True).strip()

    def test_reject_preexisting_change_and_protected_path(self):
        p = self.root / 'existing'
        p.write_text('in progress')
        git_op(self.root, 'snapshot', 1, 1, '1')
        p.write_text('lost')
        with self.assertRaisesRegex(ValueError, 'existing work'):
            git_op(self.root, 'commit', 1, 1, '1')
        p.write_text('in progress')
        (self.tree / 'AGENTS.md').write_text('protected')
        with self.assertRaisesRegex(ValueError, 'outside'):
            git_op(self.root, 'commit', 1, 1, '1')
        self.assertEqual(self.git('diff', '--cached', '--name-only'), '')

    def test_commit_one_scoped_change_and_refuse_unproven_revert(self):
        (self.root / 'existing').write_text('prior edit')
        git_op(self.root, 'snapshot', 1, 1, '1')
        (self.tree / 'tests/test_loop.py').write_text('# example\n')
        self.assertFalse((self.root / 'tests/test_loop.py').exists())
        checked = git_op(self.root, 'inspect', 1, 1, '1')
        with self.assertRaisesRegex(ValueError, 'test receipt'):
            git_op(self.root, 'commit', 1, 1, '1')
        receipt = self.root / phases.WORK / 'dispatch/round-1-L1/operations/round-change-1-tests.json'
        receipt.parent.mkdir(parents=True)
        receipt.write_text(json.dumps(dict(status='done', result=dict(
            candidate_sha256=checked['patch_sha256'], tests=2, skips=2, failures=0, errors=0, exit_code=0))))
        with self.assertRaisesRegex(ValueError, 'test receipt'):
            git_op(self.root, 'commit', 1, 1, '1')
        receipt.write_text(json.dumps(dict(status='done', result=dict(candidate_sha256=checked['patch_sha256'],
                                                                     tests=1, failures=0, errors=0, exit_code=0))))
        result = git_op(self.root, 'commit', 1, 1, '1')
        self.assertEqual(result['hash'], self.git('rev-parse', 'HEAD'))
        self.assertEqual(self.git('show', '--format=', '--name-only', 'HEAD'), 'tests/test_loop.py')
        self.assertEqual(self.git('diff', '--name-only'), 'existing')
        with self.assertRaisesRegex(ValueError, 'receipt'):
            git_op(self.root, 'revert', 1, 1, result['hash'])


    def test_candidate_bytes_change_after_review(self):
        git_op(self.root, 'snapshot', 1, 1, '1')
        new = self.tree / 'tests/test_demo.py'
        new.write_text('# one')
        git_op(self.root, 'inspect', 1, 1, '1')
        new.write_text('# two')
        with self.assertRaisesRegex(ValueError, 'reviewed test input'):
            git_op(self.root, 'commit', 1, 1, '1')
        self.assertFalse((self.root / 'tests/test_demo.py').exists())

    def test_unavailable_namespace_cannot_create_candidate(self):
        from loop_sandbox import SandboxUnavailable
        with patch('launcher_phase_git.loop_sandbox.available', side_effect=SandboxUnavailable('test denial')):
            self.assertEqual(git_op(self.root, 'snapshot', 1, 1, '1'), {'ok':False, 'reason':'test denial'})
        self.assertFalse(self.tree.exists())


class RoundDecisionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.ctx = SimpleNamespace(root=self.root, round=1, launch=1, seed=1)
        self.folder = phases.WORK / 'rounds/round-1'
        (self.root / self.folder).mkdir(parents=True)
        self.ids = phases.WORK / 'test-ids/round-1-L1/stop'

    def test_review_then_one_fix_then_scoped_commit(self):
        calls = []
        def fixed(key, argv):
            calls.append(key)
            if key.endswith(('-inspect', '-review-input')):
                return {'changed': True, 'patch_sha256': 'a'*64}
            if key.endswith('-tests'):
                return dict(exit_code=0, tests=1, failures=0, errors=0)
            return {'hash': 'a' * 40, 'ok': True}
        case = self.root / self.ids / 'item-1.txt'
        case.parent.mkdir(parents=True)
        case.write_text('test_example.Tests.test_case')
        def worker(key, role, brief, schema):
            calls.append(key)
            base = self.root / phases.WORK / 'changes' / 'round-1-L1-r1-x'
            base.parent.mkdir(exist_ok=True, parents=True)
            suffix = 'fix' if key.endswith('-fixer') else key.split('-')[-1]
            Path(str(base) + '-' + suffix + '.md').write_text('Fixture evidence for ' + suffix)
            if key.endswith('-review'):
                return dict(findings=1, error='')
            return dict(changed=True, error='', not_done='')
        self.ctx.fixed, self.ctx.call = fixed, worker
        result = phases.change(self.ctx, self.folder, 1, dict(id='x', task='repair'), self.ids)
        self.assertEqual(result, 'a'*40)
        self.assertEqual(calls, ['round-change-1-snapshot','round-change-1-writer','round-change-1-review-input','round-change-1-review',
                                 'round-change-1-fixer','round-change-1-inspect','round-change-1-tests','round-change-1-commit'])

    def test_two_test_runs_and_one_fix(self):
        calls = []
        def fixed(key, argv):
            calls.append(key)
            code = int(key == 'test-run-stop-1')
            return dict(exit_code=code, tests=1, errors=0, failures=code, changed=True, ok=True)
        def worker(key, role, brief, schema):
            calls.append(key)
            return dict(changed=True, not_done='', error='')
        self.ctx.fixed, self.ctx.call = fixed, worker
        results = phases.test_cycle(self.ctx, self.ids, phases.WORK / 'logs/round-1-L1')
        self.assertEqual(results['run2']['exit_code'], 0)
        self.assertEqual(calls, ['test-run-stop-1','test-fix-snapshot','test-fixer-stop','test-fix-inspect','test-run-stop-2',
                                 'test-fix-commit'])

    def test_a_run_without_an_executed_test_is_blocked_and_starts_no_fixer(self):
        self.ctx.call = lambda *args: self.fail('no failure exists for the fixer')
        for result, text in [
                (dict(ids=0, exit_code=0, tests=0, failures=0, errors=0, skips=0), '0 test identifiers'),
                (dict(ids=0, exit_code=5, tests=0, failures=0, errors=0, skips=0), '0 test identifiers'),
                (dict(ids=3, exit_code=0, tests=3, failures=0, errors=0, skips=3), '3 tests, 3 skipped'),
                (dict(ids=2, exit_code=5, tests=1, failures=0, errors=0, skips=1, executed=0), '1 tests, 1 skipped')]:
            with self.subTest(result=result):
                self.ctx.fixed = lambda key, argv: result
                cycle = phases.test_cycle(self.ctx, self.ids, phases.WORK / 'logs/round-1-L1')
                self.assertIn('no test ran', cycle['blocked'])
                self.assertIn(text, cycle['blocked'])
                self.assertIn(str(self.ids), cycle['blocked'])
        cycle = phases.test_cycle(SimpleNamespace(fixed=lambda *_: dict(
            ids=2, exit_code=0, tests=1, failures=0, errors=0, skips=1, executed=1)), self.ids, phases.WORK / 'logs')
        self.assertNotIn('blocked', cycle)
        # A result of an earlier version has no key skips.
        self.ctx.fixed = lambda key, argv: dict(exit_code=0, tests=2, failures=0, errors=0)
        self.assertNotIn('blocked', phases.test_cycle(self.ctx, self.ids, phases.WORK / 'logs/round-1-L1'))

    def test_second_run_without_an_executed_test_commits_nothing(self):
        def fixed(key, argv):
            self.assertNotIn('commit', key)
            if key == 'test-run-stop-1':
                return dict(ids=1, exit_code=1, tests=1, failures=1, errors=0, skips=0)
            if key == 'test-run-stop-2':
                return dict(ids=1, exit_code=0, tests=1, failures=0, errors=0, skips=1)
            return dict(ok=True, changed=True)
        self.ctx.fixed = fixed
        self.ctx.call = lambda *args: dict(changed=True, not_done='', error='')
        cycle = phases.test_cycle(self.ctx, self.ids, phases.WORK / 'logs/round-1-L1')
        self.assertIn('no test ran', cycle['blocked'])

    def test_prior_revert_requires_linked_finding_and_live_receipt(self):
        sha = '1' * 40
        self.ctx.round = 2
        path = self.root / self.folder / 'launch-1/applied-1.json'
        path.parent.mkdir()
        path.write_text(json.dumps(dict(hash=sha, finding_keys=[dict(kb='kb/a', check='missing', item='page')])))
        task = dict(commit=sha[:10])
        collection = dict(reopened=[dict(kb='a', check='missing', item='other')])
        with self.assertRaisesRegex(ValueError, 'links this commit'):
            phases.earlier_revert(self.ctx, task, collection, 1)
        collection['reopened'][0]['item'] = 'page'
        self.assertEqual(phases.earlier_revert(self.ctx, task, collection, 1), sha)
        (path.parent / 'applied-2.json').write_text(json.dumps(dict(hash='2'*40, reverts=sha)))
        with self.assertRaisesRegex(ValueError, 'one live'):
            phases.earlier_revert(self.ctx, task, collection, 1)

    def test_a_revert_finds_a_commit_that_the_shortened_suspect_list_leaves_out(self):
        def git(*args):
            return subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=', *args], cwd=self.root, check=True,
                                  capture_output=True, text=True).stdout.strip()
        if not (self.root / '.git').exists():
            git('init', '-q')
        commits = []
        for n in range(4):
            git('commit', '-q', '--allow-empty', '-m', f'c{n}')
            commits.append(git('rev-parse', 'HEAD'))
        self.ctx.round = 2
        receipt = self.root / self.folder / 'launch-1/applied-1.json'
        receipt.parent.mkdir()
        name = 'tmp/improvement-loop/loops/a/iteration-2/report.md'
        report = (self.root / name).with_suffix('.json')
        report.parent.mkdir(parents=True)

        def revert(commit, rest):
            receipt.write_text(json.dumps(dict(hash=commit)))
            finding = dict(suspects=[dict(commit=commits[3])], suspects_rest=rest)
            report.write_text(json.dumps(dict(findings=dict(reopened_other_target=dict(findings=[finding])))))
            return phases.earlier_revert(self.ctx, dict(commit=commit), dict(reopened=[], reports=[name]), 1)

        command = f'git log --format="%H %s" {commits[0]}..{commits[3]}'
        self.assertEqual(revert(commits[1], command), commits[1])
        for commit, rest in ((commits[0], command), (commits[1], None),
                             (commits[1], f'git log {"0" * 40}..{commits[3]}')):
            with self.subTest(rest=rest), self.assertRaisesRegex(ValueError, 'links this commit'):
                revert(commit, rest)

    def test_missing_benchmark_probe_blocks_generic_comparison(self):
        config = self.root / phases.TARGETS
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps({'kbs': [{'name': 'one'}, {'name': 'two'}]}))
        probes = {'files': 1, 'counts': {'one': 1, 'two': 0}}
        probe_dir = self.root / phases.WORK / 'probe'
        probe_dir.mkdir()
        (probe_dir / 'one.json').write_text(json.dumps({'targets': ['sample.md']}))
        (self.root / 'sample.md').write_text('local input')
        self.assertEqual(phases.missing_probe_inputs(self.ctx, probes), ['two'])
        (self.root / 'sample.md').unlink()
        self.assertEqual(phases.missing_probe_inputs(self.ctx, probes), ['one', 'two'])

    def test_round_holds_generic_proposal_and_skips_apply_when_probes_missing(self):
        summary = self.hold_generic_proposal(dict(ok=True, files=0, counts={'demo': 0}), None)
        self.assertIn('missing benchmark probe inputs for demo', summary['failures'][0]['cause'])

    def test_round_holds_generic_proposal_when_no_probe_build_can_run(self):
        probe = self.root / phases.WORK / 'probe/demo.json'
        probe.parent.mkdir(parents=True)
        probe.write_text(json.dumps({'targets': ['sample.md']}))
        (self.root / 'sample.md').write_text('local input')
        summary = self.hold_generic_proposal(dict(ok=True, files=1, counts={'demo': 1}), 'fixture runtime cause')
        cause = summary['failures'][0]['cause']
        self.assertIn('no probe build can run on this host: fixture runtime cause', cause)
        self.assertNotIn('missing benchmark probe', cause)
        self.assertEqual(summary['applied'][0]['status'], 'held')
        self.assertEqual(summary['held'], 1)
        self.assertIn(cause, (self.root / phases.WORK / 'to-review.md').read_text())

    def hold_generic_proposal(self, probes, runtime):
        from unittest.mock import patch
        config = self.root / phases.TARGETS
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps({'kbs': [{'name':'demo'}]}))
        task = dict(id='item', kind='apply-proposal', scope='generic', proposal='tmp/unused.json',
                    title='candidate', commit='', task='')
        commands = []
        def fixed(key, argv):
            commands.append(key)
            if key == 'target-count':
                return dict(targets=2, ok=True)
            if key == 'probe-sets':
                return probes
            if key == 'round-collect':
                (self.root / self.folder / 'collect.json').write_text(json.dumps(dict(proposals=[])))
            return {}
        def worker(key, role, brief, schema):
            if role == 'level-4':
                (self.root / self.folder / 'decision.md').write_text('Fixture decision')
                return dict(tasks=[task], held=0, note='', error='')
            (self.root / self.folder / 'report-L1.md').write_text('Fixture report')
            return dict(changed=True, not_done='', note='', error='')
        self.ctx.fixed, self.ctx.call = fixed, worker
        with patch('launcher_iteration.iteration', return_value=dict(end='complete', failures=[])), \
                patch('launcher_benchmark.probe_runtime_error', return_value=runtime):
            summary = phases.run_round(self.ctx)
        self.assertNotIn('apply-1', commands)
        self.assertEqual(summary['applied'][0]['hash'], '')
        return summary

    def test_unavailable_sandbox_never_dispatches_test_fixer(self):
        self.ctx.fixed = lambda key, argv: {'sandbox_unavailable': True, 'exit_code': 126}
        def worker(*args):
            self.fail('sandbox availability is not a code defect')
        self.ctx.call = worker
        result = phases.test_cycle(self.ctx, self.ids, phases.WORK / 'logs/round-1-L1')
        self.assertEqual(result['blocked'], 'secured test runner unavailable')
        self.assertIsNone(result['run2'])

    def test_consumed_evidence_must_be_nonempty_and_immutable(self):
        path = self.folder / 'decision.md'
        file = self.root / path
        for text in ('', '  \n'):
            file.write_text(text)
            with self.assertRaises(ValueError):
                phases.bind_artifact(self.ctx, 'decision', path)
        file.write_text('Reviewed and held.')
        original = phases.bind_artifact(self.ctx, 'decision', path)
        self.assertEqual(phases.bind_artifact(self.ctx, 'decision', path), original)
        file.write_text('New decision.')
        with self.assertRaisesRegex(ValueError, 'consumed artifact changed'):
            phases.bind_artifact(self.ctx, 'decision', path)

    def test_failed_generalizations_revert_single_newest_then_rest(self):
        applied = [dict(id=str(i), scope='generic', kind='apply-proposal', hash=str(i)*40) for i in range(1,6)]
        events = []
        def generalize(ctx, folder, number, probes):
            events.append(f'compare-{number}')
            return {'ran': True, 'passed': False, 'bad_measures': 1}
        def fixed(key, argv):
            events.append('revert-' + argv[-1][0])
            return {'committed': True}
        self.ctx.fixed = fixed
        lost = []
        with patch.dict(sys.modules, launcher_benchmark=SimpleNamespace(generalize=generalize)):
            checks = phases.generalization_checks(self.ctx, self.folder, self.folder/'launch-1', applied,
                                                 {}, lambda label, reason: lost.append(reason))
        self.assertEqual([row['changes'] for row in checks], [5, 4, 3])
        self.assertEqual(events, ['compare-1','revert-5','compare-2','revert-4','compare-3','revert-3',
                                  'revert-2','revert-1'])
        self.assertTrue(all(row['reverted'] for row in applied))
        self.assertEqual(lost, ['comparison still failed after single reverts'])

    def test_missing_comparison_preserves_generic_change_and_reason(self):
        applied = [dict(id='one', scope='generic', kind='apply-proposal', hash='1'*40)]
        def generalize(ctx, folder, number, probes):
            return {'ran': False, 'passed': False, 'bad_measures': 0, 'error': 'missing frozen source revision'}
        def fixed(*args):
            self.fail('missing evidence cannot establish a regression')
        self.ctx.fixed = fixed
        lost = []
        with patch.dict(sys.modules, launcher_benchmark=SimpleNamespace(generalize=generalize)):
            checks = phases.generalization_checks(self.ctx, self.folder, self.folder/'launch-1', applied,
                                                  {}, lambda label, reason: lost.append(reason))
        self.assertEqual(checks, [dict(check=1, changes=1, ran=False, passed=False,
                                       coverage='coverage of the source types not recorded')])
        self.assertNotIn('reverted', applied[0])
        self.assertEqual(lost, ['missing frozen source revision'])

    def test_passed_comparison_stands_beside_the_source_types_without_a_probe(self):
        applied = [dict(id='one', scope='generic', kind='apply-proposal', hash='1'*40)]
        text = 'demo: source types with a probe: html (2 of 2 sources); source types without a probe: pdf (7 sources)'
        outcome = lambda *args: {'ran': True, 'passed': True, 'bad_measures': 0}
        with patch.dict(sys.modules, launcher_benchmark=SimpleNamespace(generalize=outcome)):
            checks = phases.generalization_checks(self.ctx, self.folder, self.folder/'launch-1', applied,
                                                  {'coverage_text': text}, self.fail)
        self.assertEqual(checks, [dict(check=1, changes=1, ran=True, passed=True, coverage=text)])


if __name__ == '__main__':
    unittest.main()
