"""Generalization check of a round: command round-check of kb/improve.py (section "Benchmark knowledge base" of
kb/IMPROVEMENT-LOOP.md). Stubs replace the probe builds, the benchmark runs and the test suite."""
import copy
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_improve  # noqa: E402  (fixture repository Repo and call)

improve = test_improve.improve

PROBE = dict(name='probe-a', kb='kb', sources=['S-1'])
ROUND_FILE = dict(seed=3, launch=1, rounds=2, targets=['alpha'], probes=[PROBE])


class RoundCheckTest(unittest.TestCase):
    """The fixture repository Repo with the tracked file lib/quality.txt. The build stub writes the number of
    lib/quality.txt of the copy of a side into the probe database; the benchmark stub writes it as measure M1 (a higher
    value is worse). The test stub gives the count of failures self.failures."""

    def setUp(self):
        self.repo = test_improve.Repo()
        self.addCleanup(self.repo.close)
        self.root = self.repo.root
        for key, value in (('user.name', 'test'), ('user.email', 'test@example.org')):
            self.git('config', key, value)
        (self.root / 'lib').mkdir()
        (self.root / 'lib' / 'quality.txt').write_text('1\n', encoding='utf-8')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'initial')
        self.rdir = self.root / 'tmp' / 'rounds'
        self.write_round_file(ROUND_FILE)
        self.builds, self.benchmarks, self.build_status, self.failures = [], [], 'complete', 0
        self.outcomes = None
        for name, stub in (('run_probe_build', self.stub_build), ('run_probe_benchmark', self.stub_benchmark),
                           ('test_measures', self.stub_tests)):
            patcher = mock.patch.object(improve, name, stub)
            patcher.start()
            self.addCleanup(patcher.stop)

    def git(self, *args):
        done = subprocess.run(['git', '-C', str(self.root), *args], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def write_round_file(self, data):
        self.repo.write('round-file.json', data)

    def stub_build(self, entry, root):
        quality = (Path(entry['tree']) / 'lib' / 'quality.txt').read_text(encoding='utf-8').strip()
        Path(entry['db']).write_text(quality, encoding='utf-8')
        state = Path(entry['state'])
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text(json.dumps(dict(status=self.build_status)), encoding='utf-8')
        self.builds.append((entry['side'], quality))
        return 0

    def stub_benchmark(self, root, profile, out, db):
        value = float(Path(db).read_text(encoding='utf-8'))
        run_dir = Path(out) / 'probe-a' / 'r1'
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / 'result.json').write_text(json.dumps(dict(run='r1', measures=dict(
            M1=dict(code='M1', value=value), M5=dict(code='M5', value=None)))), encoding='utf-8')
        self.benchmarks.append(json.loads(Path(profile).read_text(encoding='utf-8')))
        return dict(command=[], returncode=0, output=None)

    def stub_tests(self, root, output, command):
        if self.failures is None:
            raise ValueError('the test suite gave no line "Ran N tests" (exit code 1)')
        value = dict(ran=3, failures=self.failures, errors=0, skipped=0, failed=[], returncode=0, output=str(output))
        return value if self.outcomes is None else dict(value, outcomes=self.outcomes, failures=list(
            self.outcomes.values()).count('failure'))

    def round(self, *extra):
        argv = ['round', '--round-file', str(self.root / 'round-file.json'), '--run-config',
                str(self.root / 'run-config.json'), '--out', str(self.rdir), *extra]
        code, out, err = test_improve.call(self.repo, argv, None)
        self.assertEqual(code, 0, err)
        return json.loads(out.splitlines()[-1])

    def check(self):
        argv = ['round-check', '--round-file', str(self.root / 'round-file.json'), '--out', str(self.rdir)]
        code, out, err = test_improve.call(self.repo, argv, None)
        return code, (json.loads(out.splitlines()[-1]) if out.strip() else None), err

    def commit(self, name, text, message):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        self.git('add', '--', name)
        self.git('commit', '-q', '-m', message, '--', name)
        return self.git('rev-parse', 'HEAD')

    def close_positions(self):
        self.assertEqual(self.round('--skip', 'no iteration in this test')['next'], 'round-check')

    def record(self, number=1):
        return json.loads((self.rdir / f'round-{number}' / 'round.json').read_text(encoding='utf-8'))

    def generalization(self, number=1):
        return json.loads((self.rdir / f'round-{number}' / 'generalization' / 'generalization.json')
                          .read_text(encoding='utf-8'))

    def proposals(self, number=1):
        folder = self.rdir / f'round-{number}' / 'proposals'
        return sorted(path.name for path in folder.iterdir()) if folder.is_dir() else []

    def test_round_without_generic_commit_gives_no_generic_change_and_no_build(self):
        self.round()
        self.commit('kb/notes.md', 'note\n', 'docs(kb): note of the knowledge base')
        code, _, err = self.check()
        self.assertEqual(code, 2)
        self.assertIn('position without a progress line', err)
        self.close_positions()
        code, value, _ = self.check()
        self.assertEqual((code, value['status'], value['generic_changes']), (0, 'no generic change', []))
        self.assertEqual(self.builds, [])
        self.assertEqual(self.record()['check']['status'], 'no generic change')
        self.assertIsNotNone(self.record()['end'])

    def test_round_file_without_probes_gives_unavailable(self):
        data = copy.deepcopy(ROUND_FILE)
        data.pop('probes')
        self.write_round_file(data)
        self.round()
        head = self.commit('lib/helper.txt', 'helper\n', 'feat(lib): helper')
        self.close_positions()
        code, value, _ = self.check()
        self.assertEqual((code, value['status'], value['checks']), (0, 'unavailable', []))
        self.assertEqual((self.builds, self.git('rev-parse', 'HEAD')), ([], head))
        self.assertIn('no probe set', (self.rdir / 'round-1' / 'to-review.md').read_text(encoding='utf-8'))

    def test_waiting_build_gives_exit_code_3_and_builds_json(self):
        self.round()
        head = self.commit('lib/helper.txt', 'helper\n', 'feat(lib): helper')
        self.close_positions()
        self.build_status = 'waiting'
        code, value, err = self.check()
        self.assertEqual(code, improve.ROUND_CHECK_WAIT)
        self.assertEqual(sorted((entry['side'], entry['probe']) for entry in value['waiting']),
                         [('after', 'probe-a'), ('before', 'probe-a')])
        self.assertIn('wait', err)
        builds = json.loads((self.rdir / 'round-1' / 'generalization' / 'check-1' / 'builds.json')
                            .read_text(encoding='utf-8'))
        self.assertEqual(len(builds['builds']), 2)
        for entry in builds['builds']:
            self.assertEqual({'side', 'probe', 'tree', 'command', 'db', 'build', 'state'} - set(entry), set())
            self.assertEqual(entry['command'][1:3], ['-B', str(Path(entry['tree']) / 'kb' / 'build.py')])
            self.assertEqual(entry['command'][-2:], ['--max-ocr-agents', '1'])
            prepared = Path(entry['db']).parent
            self.assertNotIn('extractions', json.loads((prepared / 'kb.json').read_text(encoding='utf-8')))
            sources = [json.loads(line) for line in (prepared / 'sources.jsonl').read_text().splitlines()]
            self.assertEqual([(source['id'], source['extraction']) for source in sources], [('S-1', None)])
            self.assertTrue(Path(sources[0]['path']).is_absolute())
            self.assertFalse((prepared / 'demo.sqlite3').exists())
            self.assertTrue((prepared / 'checks.json').is_file())
        self.assertEqual(self.check()[0], improve.ROUND_CHECK_WAIT)
        self.assertEqual(len(self.builds), 2)
        (self.rdir / 'round-1' / 'generalization' / 'check-1' / 'end-wait.json').write_text('{}', encoding='utf-8')
        code, value, _ = self.check()
        self.assertEqual((code, value['status'], value['checks'][0]['probe_results']['probe-a']['status']),
                         (0, 'unavailable', 'unavailable'))
        self.assertEqual((self.git('rev-parse', 'HEAD'), self.proposals()), (head, []))
        self.assertFalse((self.rdir / 'round-1' / 'generalization' / 'check-1' / 'trees').exists())

    def test_passed_check_keeps_each_commit(self):
        self.round()
        head = self.commit('lib/helper.txt', 'helper\n', 'feat(lib): helper')
        self.close_positions()
        code, value, _ = self.check()
        self.assertEqual((code, value['status'], len(value['checks'])), (0, 'passed', 1))
        self.assertEqual((self.git('rev-parse', 'HEAD'), self.proposals()), (head, []))
        moves = {entry['code']: entry['move'] for entry in
                 value['checks'][0]['probe_results']['probe-a']['compare']['measures']}
        self.assertEqual((moves['M1'], moves['M5']), ('same', 'absent'))
        for side in ('before', 'after'):
            self.assertEqual(value['checks'][0]['tests'][side], dict(ran=3, failures=0, errors=0, skipped=0, failed=[]))
        self.assertIn('no test identifiers', value['checks'][0]['tests']['note'])
        self.assertEqual(self.benchmarks[0]['agents'], False)
        self.assertEqual(sorted(self.builds), [('after', '1'), ('before', '1')])
        self.assertEqual(self.check()[1]['status'], 'passed')
        self.assertEqual(len(self.builds), 2)

    def check_with(self, before, after, prepare=None):
        """The check of a round with one generic commit: the test stub gives the outcomes before at the round start and
        after in the check."""
        self.outcomes = before
        self.round()
        head = self.commit('lib/helper.txt', 'helper\n', 'feat(lib): helper')
        self.close_positions()
        self.outcomes = after
        if prepare:
            prepare()
        value = self.check()[1]
        review = self.rdir / 'round-1' / 'to-review.md'
        return value, head, review.read_text(encoding='utf-8') if review.is_file() else ''

    def test_swapped_failure_fails_the_check_and_the_report_names_the_test(self):
        value, head, _ = self.check_with(dict(a='passed', b='failure'), dict(a='failure', b='passed'))
        self.assertEqual(value['checks'][0]['status'], 'failed')
        tests = value['checks'][0]['tests']
        self.assertEqual([entry['test'] for entry in tests['newly_failed']], ['a'])
        self.assertEqual([entry['test'] for entry in tests['newly_passed']], ['b'])
        self.assertNotEqual(self.git('rev-parse', 'HEAD'), head)
        report = json.loads((self.rdir / 'round-1' / 'report.json').read_text(encoding='utf-8'))
        self.assertEqual(report['generalization']['checks'][0]['tests']['newly_failed'], tests['newly_failed'])

    def test_removed_and_skipped_tests_give_unavailable_and_revert_nothing(self):
        value, head, review = self.check_with(dict(a='passed', b='passed', c='passed'), dict(a='passed', b='skipped'))
        self.assertEqual((value['status'], self.git('rev-parse', 'HEAD')), ('unavailable', head))
        self.assertIn('b (skipped), c (did not run)', review)

    def test_suite_without_a_result_after_the_change_gives_unavailable_and_names_the_output(self):
        def stop():
            self.failures = None
        value, head, review = self.check_with(None, None, stop)
        self.assertEqual((value['status'], self.git('rev-parse', 'HEAD')), ('unavailable', head))
        self.assertEqual(value['checks'][0]['probe_results']['probe-a']['status'], 'passed')
        self.assertIn('tests, after: ValueError: the test suite gave no line', review)
        self.assertIn(str(self.rdir / 'round-1' / 'generalization' / 'check-1' / 'tests.txt'), review)

    def test_start_record_survives_the_removal_of_the_store(self):
        def remove():
            for path in (self.rdir / 'measure-cache').glob('*.json'):
                path.unlink()
        value, _, _ = self.check_with(dict(a='passed', b='failure'), dict(a='failure', b='failure'), remove)
        self.assertEqual(value['checks'][0]['status'], 'failed')

    def test_round_of_an_earlier_version_reads_the_store(self):
        def old_record():
            for name in ('round-1/round.json', 'rounds.jsonl'):
                path = self.rdir / name
                rows = [json.loads(line) for line in path.read_text().splitlines()] if name.endswith('l') \
                    else [json.loads(path.read_text())]
                for row in rows:
                    row['start_tests'] = None
                path.write_text('\n'.join(json.dumps(row) for row in rows) + '\n', encoding='utf-8')
        value, _, _ = self.check_with(dict(a='passed'), dict(a='passed'), old_record)
        self.assertEqual(value['status'], 'passed')

    def test_absent_start_record_gives_unavailable(self):
        def remove():
            (self.rdir / 'round-1' / 'start-tests.json').unlink()
            for path in (self.rdir / 'measure-cache').glob('*.json'):
                path.unlink()
        value, _, review = self.check_with(dict(a='passed'), dict(a='passed'), remove)
        self.assertEqual(value['status'], 'unavailable')
        self.assertIn('tests, before: no test record of the round start', review)

    def test_one_probe_set_without_a_result_gives_unavailable(self):
        self.write_round_file(dict(ROUND_FILE, probes=[PROBE, dict(PROBE, name='probe-b')]))
        real = self.stub_benchmark

        def stub(root, profile, out, db):
            if 'probe-b' in str(out):
                return dict(command=[], returncode=2, output='out.txt')
            return real(root, profile, out, db)
        with mock.patch.object(improve, 'run_probe_benchmark', stub):
            value, head, review = self.check_with(dict(a='passed'), dict(a='passed'))
        self.assertEqual((value['status'], self.git('rev-parse', 'HEAD')), ('unavailable', head))
        self.assertIn('probe set probe-b: before: kb/benchmark.py run exit code 2', review)
        self.assertIn('probe-a passed, probe-b unavailable', review)

    def test_failed_check_1_and_passed_check_2_revert_only_the_newest_generic_commit(self):
        self.round()
        self.commit('lib/helper.txt', 'helper\n', 'feat(lib): helper')
        self.commit('kb/notes.md', 'note\n', 'docs(kb): note of the knowledge base')
        newest = self.commit('lib/quality.txt', '2\n', 'feat(lib): lower the quality')
        self.close_positions()
        code, value, _ = self.check()
        self.assertEqual((code, value['status'], [check['status'] for check in value['checks']]),
                         (0, 'passed', ['failed', 'passed']))
        self.assertEqual([record['commit'] for record in value['reverted']], [newest])
        self.assertEqual(self.proposals(), ['P-1.json', 'P-1.patch'])
        proposal = json.loads((self.rdir / 'round-1' / 'proposals' / 'P-1.json').read_text(encoding='utf-8'))
        self.assertEqual((proposal['reason'], proposal['scope'], proposal['files'], proposal['commit']),
                         ('feat(lib): lower the quality', 'generic', ['lib/quality.txt'], newest))
        self.assertEqual((self.root / 'lib' / 'quality.txt').read_text(encoding='utf-8'), '1\n')
        self.assertTrue((self.root / 'lib' / 'helper.txt').is_file())
        self.assertTrue((self.root / 'kb' / 'notes.md').is_file())
        self.assertEqual(self.git('log', '-1', '--format=%s'),
                         'revert(lib): round 1, the generalization check failed, feat(lib): lower the quality')
        self.assertEqual(sorted(self.builds), [('after', '1'), ('after', '2'), ('before', '1')])
        self.assertEqual(self.git('status', '--porcelain', '--', 'lib', 'kb/notes.md'), '')

    def test_three_failed_checks_revert_each_generic_commit_of_the_round(self):
        self.round()
        first = self.commit('lib/a.txt', 'a\n', 'feat(lib): a')
        self.commit('kb/notes.md', 'note\n', 'docs(kb): note of the knowledge base')
        commits = [first] + [self.commit(f'lib/{name}.txt', f'{name}\n', f'feat(lib): {name}') for name in 'cde']
        self.close_positions()
        self.failures = 1
        code, value, _ = self.check()
        self.assertEqual((code, value['status'], [check['status'] for check in value['checks']]),
                         (0, 'failed', ['failed', 'failed', 'failed']))
        self.assertEqual([record['commit'] for record in value['reverted']], list(reversed(commits)))
        self.assertEqual([record['check'] for record in value['reverted']], [1, 2, 3, 3])
        self.assertEqual(len(self.proposals()), 8)
        for name in 'acde':
            self.assertFalse((self.root / 'lib' / f'{name}.txt').exists())
        self.assertTrue((self.root / 'kb' / 'notes.md').is_file())
        self.assertEqual(self.record()['check']['status'], 'failed')

    def test_commit_that_changes_only_the_knowledge_base_folder_stays(self):
        self.round()
        kb_commit = self.commit('kb/notes.md', 'note\n', 'docs(kb): note of the knowledge base')
        generic = self.commit('lib/quality.txt', '3\n', 'feat(lib): lower the quality')
        self.close_positions()
        code, value, _ = self.check()
        self.assertEqual(code, 0)
        self.assertEqual([change['commit'] for change in value['generic_changes']], [generic])
        self.assertNotIn(kb_commit, [record['commit'] for record in value['reverted']])
        self.assertTrue((self.root / 'kb' / 'notes.md').is_file())
        self.assertIn(kb_commit, self.git('rev-list', 'HEAD').split())

    def test_side_before_of_the_next_round_takes_the_side_after_with_the_same_code_fingerprint(self):
        self.round()
        self.commit('lib/helper.txt', 'helper\n', 'feat(lib): helper')
        self.close_positions()
        self.assertEqual(self.check()[1]['status'], 'passed')
        after = self.generalization()['checks'][-1]['sides']['after']
        self.assertEqual(self.round()['round'], 2)
        self.commit('lib/other.txt', 'other\n', 'feat(lib): other')
        self.close_positions()
        self.builds.clear()
        code, value, _ = self.check()
        self.assertEqual((code, value['status']), (0, 'passed'))
        before = value['checks'][0]['sides']['before']
        self.assertEqual(before['code_fingerprint'], after['code_fingerprint'])
        self.assertEqual(before['reused_from'],
                         str(self.rdir / 'round-1' / 'generalization' / 'check-1' / 'builds.json'))
        self.assertEqual(self.builds, [('after', '1')])

    def test_report_of_the_round_holds_the_check(self):
        self.round()
        self.commit('lib/helper.txt', 'helper\n', 'feat(lib): helper')
        self.commit('lib/quality.txt', '2\n', 'feat(lib): lower the quality')
        self.close_positions()
        self.check()
        report = json.loads((self.rdir / 'round-1' / 'report.json').read_text(encoding='utf-8'))
        self.assertEqual(report['generalization']['status'], 'passed')
        self.assertEqual([check['status'] for check in report['generalization']['checks']], ['failed', 'passed'])
        self.assertEqual(report['check']['status'], 'passed')
        text = (self.rdir / 'round-1' / 'report.md').read_text(encoding='utf-8')
        self.assertIn('## 3. Generalization check', text)
        self.assertIn('### Check 2', text)

    def test_round_file_refuses_wrong_probes_and_tolerance(self):
        cases = [
            (dict(probes={}), 'probes is no list of probe sets'),
            (dict(probes=[dict(PROBE, extra=1)]), 'key extra unknown'),
            (dict(probes=[dict(name='probe-a', kb='kb')]), 'key sources missing'),
            (dict(probes=[dict(PROBE, name='a b')]), 'name is no target name'),
            (dict(probes=[PROBE, PROBE]), 'names 2 probe sets'),
            (dict(probes=[dict(PROBE, kb='lib')]), 'no folder of the repository with a file kb.json'),
            (dict(probes=[dict(PROBE, sources=[])]), 'sources is no list of 1 to 5'),
            (dict(probes=[dict(PROBE, sources=['S-1'] * 2)]), 'sources is no list of 1 to 5'),
            (dict(probes=[dict(PROBE, sources=['S-9'])]), 'source S-9 is no identifier'),
            (dict(tolerance=1.5), 'tolerance is no number from 0 to 1'),
            (dict(tolerance='0.1'), 'tolerance is no number from 0 to 1'),
        ]
        for change, text in cases:
            with self.subTest(text=text):
                errors = improve.check_round_file(dict(ROUND_FILE, **change), self.root)
                self.assertTrue(any(text in error for error in errors), f'{text!r} not in {errors}')
        self.assertEqual(improve.check_round_file(dict(ROUND_FILE, tolerance=0.1), self.root), [])
        self.write_round_file(dict(ROUND_FILE, tolerance=2))
        code, _, err = self.check()
        self.assertEqual(code, 2)
        self.assertIn('tolerance', err)

    def test_tolerance_of_the_round_file_reaches_compare(self):
        self.write_round_file(dict(ROUND_FILE, tolerance=1))
        self.round()
        self.commit('lib/quality.txt', '2\n', 'feat(lib): lower the quality')
        self.close_positions()
        code, value, _ = self.check()
        self.assertEqual((code, value['status'], len(value['checks'])), (0, 'passed', 1))
        self.assertEqual(value['checks'][0]['probe_results']['probe-a']['compare']['tolerance'], 1)

    def stop_reverts_of_check(self, number):
        """Patch revert_standing: the first call for check number raises Stop, as a stop of the process."""
        original, stopped = improve.revert_standing, []

        def stopping(root, rdir, state, check, count=None):
            if check['check'] == number and not stopped:
                stopped.append(number)
                raise Stop(number)
            return original(root, rdir, state, check, count)

        patcher = mock.patch.object(improve, 'revert_standing', stopping)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_new_call_after_a_stop_in_the_reverts_of_check_3_runs_no_check_4(self):
        self.round()
        commits = [self.commit(f'lib/{name}.txt', f'{name}\n', f'feat(lib): {name}') for name in 'acd']
        self.close_positions()
        self.failures = 1
        self.stop_reverts_of_check(3)
        with self.assertRaises(Stop):
            self.check()
        stored = self.generalization()
        self.assertEqual([check['status'] for check in stored['checks']], ['failed', 'failed', 'failed'])
        self.assertIsNone(stored['end'])
        code, value, _ = self.check()
        self.assertEqual((code, value['status'], len(value['checks'])), (0, 'failed', 3))
        self.assertFalse((self.rdir / 'round-1' / 'generalization' / 'check-4').exists())
        self.assertEqual([record['commit'] for record in value['reverted']], list(reversed(commits)))
        self.assertEqual([record['check'] for record in value['reverted']], [1, 2, 3])
        for name in 'acd':
            self.assertFalse((self.root / 'lib' / f'{name}.txt').exists())

    def test_new_call_after_a_stop_before_the_revert_of_check_1_reverts_before_check_2(self):
        self.round()
        self.commit('lib/helper.txt', 'helper\n', 'feat(lib): helper')
        newest = self.commit('lib/quality.txt', '2\n', 'feat(lib): lower the quality')
        self.close_positions()
        self.stop_reverts_of_check(1)
        with self.assertRaises(Stop):
            self.check()
        self.assertEqual(self.git('rev-parse', 'HEAD'), newest)
        code, value, _ = self.check()
        self.assertEqual((code, value['status'], [check['status'] for check in value['checks']]),
                         (0, 'passed', ['failed', 'passed']))
        self.assertEqual([(record['commit'], record['check']) for record in value['reverted']], [(newest, 1)])
        self.assertEqual(sorted(self.builds), [('after', '1'), ('after', '2'), ('before', '1')])

    def test_failed_check_without_standing_generic_change_starts_the_next_check(self):
        self.round()
        only = self.commit('lib/quality.txt', '2\n', 'feat(lib): lower the quality')
        self.close_positions()
        code, value, _ = self.check()
        self.assertEqual((code, value['status'], [check['status'] for check in value['checks']]),
                         (0, 'passed', ['failed', 'passed']))
        self.assertEqual([record['commit'] for record in value['reverted']], [only])
        # After the revert, the tree of HEAD equals the tree of the commit START: the side after of check 2 takes
        # the folders of the side before of check 1.
        self.assertEqual(sorted(self.builds), [('after', '2'), ('before', '1')])
        self.assertEqual(value['checks'][1]['sides']['after']['code_fingerprint'],
                         value['checks'][0]['sides']['before']['code_fingerprint'])

    def test_generic_changes_skip_a_reverted_commit_with_a_final_full_stop(self):
        self.round()
        helper = self.commit('lib/helper.txt', 'helper\n', 'feat(lib): helper')
        self.commit('lib/quality.txt', '2\n', 'feat(lib): lower the quality.')
        self.close_positions()
        code, value, _ = self.check()
        self.assertEqual((code, value['status']), (0, 'passed'))
        self.assertEqual(self.git('log', '-1', '--format=%s'),
                         'revert(lib): round 1, the generalization check failed, feat(lib): lower the quality')
        changes = improve.generic_changes(self.root, self.generalization()['start'], 1)
        self.assertEqual([change['commit'] for change in changes], [helper])


class Stop(Exception):
    """A stop of the process inside the command round-check (test stub)."""


if __name__ == '__main__':
    unittest.main()
