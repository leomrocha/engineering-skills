"""Tests of the tools of the improvement loop workflow (tools/improvement-loop/)."""
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / 'tools' / 'improvement-loop'
sys.path.insert(0, str(TOOLS))
import clean_rounds  # noqa: E402
import common  # noqa: E402
import fetch_sources  # noqa: E402
import probe_sets  # noqa: E402

# Text that a tracked tool must not hold: an absolute home path or a work folder of an earlier plan under tmp/.
FORBIDDEN = re.compile(r'/Users/|/home/|tmp/improvement-loop/[a-z]+-plan')


class ToolFilesTest(unittest.TestCase):
    def test_each_tool_compiles_and_holds_no_fixed_path(self):
        files = sorted(TOOLS.glob('*.py')) + [TOOLS / 'workflow.js', TOOLS / 'targets.json', TOOLS / 'run-config.json']
        self.assertGreaterEqual(len(files), 17)
        for path in files:
            with self.subTest(path=path.name):
                if path.suffix == '.py':
                    compile(path.read_text(encoding='utf-8'), str(path), 'exec')
                self.assertIsNone(FORBIDDEN.search(path.read_text(encoding='utf-8')))

    def test_root_and_default_work_folder(self):
        self.assertEqual(common.ROOT, ROOT)
        if not os.environ.get('IMPROVEMENT_LOOP_WORK') and 'IMPROVEMENT_LOOP_WORK' not in common.settings.read_env():
            self.assertEqual(common.WORK, ROOT / 'tmp' / 'improvement-loop')

    def test_target_list_check(self):
        result = subprocess.run([sys.executable, '-B', str(TOOLS / 'targets.py'), 'check',
                                 str(TOOLS / 'targets.json')], capture_output=True, text=True, cwd=ROOT)
        line = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual((line['ok'], line['errors'], line['kbs'], line['targets'], line['engine']), (True, [], 3, 9, 6))
        data = json.loads((TOOLS / 'targets.json').read_text(encoding='utf-8'))
        for kb in data['kbs']:
            for key in ('kb', 'db', 'build_out', 'loop_dir', 'staging', 'files_dir'):
                self.assertFalse(str(kb[key] or '').startswith('/'), (kb['name'], key))

    def test_the_engine_targets_are_optional_and_checked(self):
        data = json.loads((TOOLS / 'targets.json').read_text(encoding='utf-8'))
        first = data['engine'][0]
        for engine, ok, reason in ((None, True, ''), ([dict(first, paths=['kb/absent.py'])], False, 'no tracked path'), ([first, first], False, 'occurs 2 times'),
                                   ([dict(name='a', kind='domain', domain='x')], False, 'kind'), ([dict(first, paths=[])], False, 'paths'), ({}, False, 'no list')):
            with self.subTest(reason=reason), tempfile.TemporaryDirectory() as folder:
                given = {key: value for key, value in data.items() if key != 'engine'}
                path = Path(folder) / 'targets.json'
                path.write_text(json.dumps(given if engine is None else dict(given, engine=engine)), encoding='utf-8')
                result = subprocess.run([sys.executable, '-B', str(TOOLS / 'targets.py'), 'check', str(path)],
                                        capture_output=True, text=True, cwd=ROOT)
                line = json.loads(result.stdout.strip().splitlines()[-1])
                self.assertEqual((line['ok'], line['targets']), (ok, 9), result.stderr)
                self.assertIn(reason, ' '.join(line['errors']))

    def test_run_config_names_roles_only(self):
        config = json.loads((TOOLS / 'run-config.json').read_text(encoding='utf-8'))
        self.assertEqual(config['difficulty_levels'], {str(n): {'agent': f'level-{n}'} for n in range(1, 5)})


class FetchSourcesTest(unittest.TestCase):
    def test_fetch_runs_acquire_for_each_missing_file_with_an_address(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            kb = root / 'kb' / 'demo'
            kb.mkdir(parents=True)
            (root / '_local' / 'sources').mkdir(parents=True)
            (root / '_local' / 'sources' / 'here.html').write_text('x', encoding='utf-8')
            entries = [dict(id='HERE', path='../../_local/sources/here.html', download_url='https://x/here'),
                       dict(id='GONE', path='../../_local/sources/gone.pdf', download_url='https://x/gone.pdf',
                            title='Gone'),
                       dict(id='LOCAL', path='../../_local/sources/local.ttl', download_url=None),
                       dict(id='BAD', path='../../_local/sources/bad.pdf', download_url='https://x/bad',
                            status='invalid-source')]
            (kb / 'sources.jsonl').write_text(''.join(json.dumps(e) + '\n' for e in entries), encoding='utf-8')
            targets = root / 'targets.json'
            targets.write_text(json.dumps(dict(kbs=[dict(name='demo', kb='kb/demo', staging=None)], targets=[])),
                               encoding='utf-8')
            calls = []

            def fake_run(args, **kwargs):
                calls.append(args)
                Path(args[args.index('--path') + 1]).write_text('downloaded', encoding='utf-8')
                return subprocess.CompletedProcess(args, 0, '', '')

            with mock.patch.object(fetch_sources, 'ROOT', root), \
                    mock.patch.object(fetch_sources.subprocess, 'run', side_effect=fake_run):
                dry = fetch_sources.fetch_all('targets.json', dry_run=True)
                result = fetch_sources.fetch_all('targets.json')
            self.assertEqual(dry['missing'], ['kb/demo/sources.jsonl GONE'])
            self.assertEqual(result['fetched'], ['kb/demo/sources.jsonl GONE'])
            self.assertEqual(result['without_address'], ['kb/demo/sources.jsonl LOCAL'])
            self.assertEqual((result['invalid'], result['present']), (1, 1))
            self.assertEqual(len(calls), 1)
            self.assertIn('--title', calls[0])


class CleanRoundsTest(unittest.TestCase):
    def test_clean_keeps_the_last_rounds(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder).resolve()
            for kind in ('logs', 'test-ids'):
                for number in range(1, 6):
                    path = work / kind / f'round-{number}-L1'
                    path.mkdir(parents=True)
                    (path / 'a.txt').write_text('x', encoding='utf-8')
            (work / 'rounds' / 'round-1').mkdir(parents=True)
            with mock.patch.object(clean_rounds, 'WORK', work), mock.patch.object(clean_rounds, 'ROOT', work):
                result = clean_rounds.clean(5, keep=3)
            self.assertEqual(sorted(path.name for path in (work / 'logs').iterdir()),
                             ['round-3-L1', 'round-4-L1', 'round-5-L1'])
            self.assertEqual(len(result['removed']), 4)
            self.assertEqual(result['bytes'], 4)
            self.assertTrue((work / 'rounds' / 'round-1').is_dir())


class DetachedCallTest(unittest.TestCase):
    CHILD = "import sys, time, pathlib\nstop = pathlib.Path(sys.argv[1])\nwhile not stop.exists(): time.sleep(.05)"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.loop = Path(temp.name).resolve() / 'loop'
        self.stop = self.loop / 'stop'
        self.loop.mkdir()
        self.args = [sys.executable, '-c', self.CHILD, str(self.stop)]

    def start(self, run, before=None):
        folder = self.loop / run
        record, attached = common.start_or_attach(self.loop, self.args, folder / 'out', folder / 'err',
                                                  folder / 'call.json', before)
        self.addCleanup(common.wait_detached, record, .05)
        self.addCleanup(self.stop.touch)
        return record, attached

    def child(self, record):
        for _ in range(200):
            value = common.read_json(record)
            if value.get('child_start'):
                return value
            time.sleep(.05)
        self.fail('the record holds no child process')

    def test_a_live_child_of_a_dead_wrapper_keeps_the_call_live(self):
        record, attached = self.start('one')
        self.assertFalse(attached)
        value = self.child(record)
        os.kill(value['pid'], signal.SIGKILL)
        for _ in range(200):
            if not common.process_alive(value['pid'], record):
                break
            time.sleep(.05)
        status, live = common.call_status(record)
        self.assertEqual((status, live['wrapper']), ('live', 'dead'))
        self.assertEqual(self.start('two', lambda: self.fail('no start')), (record, True))
        self.assertFalse((self.loop / 'two/call.json').exists())
        self.stop.touch()
        self.assertEqual(common.wait_detached(record, .05), -1)
        self.assertIn('exit code not recorded', common.read_json(record)['exit_code_cause'])

    def test_without_an_answer_of_ps_a_live_command_keeps_the_call_live_and_the_text_names_it(self):
        refusing = self.loop / 'refusing'
        refusing.mkdir()
        (refusing / 'ps').write_text('#!/bin/sh\necho "ps: refused" >&2\nexit 1\n', encoding='utf-8')
        (refusing / 'ps').chmod(0o755)
        for name, path in (('absent', self.loop / 'empty'), ('refused', refusing)):
            with self.subTest(ps=name), mock.patch.dict(os.environ, PATH=str(path)):
                self.stop.unlink(missing_ok=True)
                record, attached = self.start(name)
                self.assertFalse(attached)
                for _ in range(200):
                    value = common.read_json(record)
                    if value.get('child_pid') or value['exit_code'] is not None:
                        break
                    time.sleep(.05)
                self.assertEqual((value['exit_code'], value['child_start']), (None, None))
                self.assertIn('no start time', common.identity_note(value))
                os.kill(value['pid'], signal.SIGKILL)
                for _ in range(200):
                    if not common.pid_exists(value['pid']):
                        break
                    time.sleep(.05)
                self.assertEqual(self.start(name + '-2', lambda: self.fail('no start')), (record, True))
                self.stop.touch()
                self.assertEqual(common.wait_detached(record, .05), -1)
        self.assertIsNone(common.identity_note(dict(value, child_start='a start time')))

    def test_two_callers_at_the_same_time_give_one_start_and_one_attach(self):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(self.start, ['one', 'two']))
        self.assertEqual(sorted(attached for _, attached in results), [False, True])
        self.assertEqual(results[0][0], results[1][0])
        self.assertEqual(len(list(self.loop.glob('*/call.json'))), 1)
        self.stop.touch()
        self.assertEqual(common.wait_detached(results[0][0], .05), 0)
        self.assertNotIn('exit_code_cause', common.read_json(results[0][0]))

    def test_records_without_a_live_process_count_as_ended(self):
        record = self.loop / 'old/call.json'
        for extra in ({}, {'child_pid': os.getpid(), 'child_start': 'another start time'}):
            common.write_json(record, dict(pid=0, out='', err='', start='', exit_code=None, **extra))
            self.assertEqual(common.call_status(record)[0], 'ended')
            self.assertEqual(common.read_json(record)['exit_code'], -1)
            self.assertIsNone(common.find_live_call(self.loop))


class TestIdentifiersTest(unittest.TestCase):
    def run_ids(self, text):
        base = common.WORK
        with tempfile.TemporaryDirectory(dir=self.folder(base / 'test-ids')) as ids, \
                tempfile.TemporaryDirectory(dir=self.folder(base / 'logs')) as logs:
            (Path(ids) / 'item-1.txt').write_text(text, encoding='utf-8')
            env = {key: value for key, value in os.environ.items() if key != 'IMPROVEMENT_LOOP_PRESERVE_HISTORY'}
            done = subprocess.run([sys.executable, '-B', str(TOOLS / 'test_ids.py'), str(Path(ids).relative_to(ROOT)),
                                   str((Path(logs) / 'out.txt').relative_to(ROOT))], capture_output=True, text=True,
                                  cwd=ROOT, env=env)
            self.assertEqual(done.returncode, 0, done.stderr)
            return json.loads(done.stdout)

    @staticmethod
    def folder(path):
        path.mkdir(parents=True, exist_ok=True)
        return path

    def test_no_identifier_gives_exit_code_5_and_the_reason(self):
        line = self.run_ids('# no identifier\n')
        self.assertEqual((line['exit_code'], line['tests']), (5, 0))
        self.assertIn('no test identifier in', line['reason'])

    def test_an_executed_test_gives_exit_code_0_and_no_reason(self):
        line = self.run_ids('test_improvement_loop_tools.ToolFilesTest.test_run_config_names_roles_only\n')
        self.assertEqual((line['exit_code'], line['tests'], line['skips']), (0, 1, 0))
        self.assertNotIn('reason', line)

    def test_a_passed_test_counts_beside_a_class_that_its_setup_skips(self):
        path = ROOT / 'tests' / f'test_fixture_{os.getpid()}.py'
        self.addCleanup(path.unlink, missing_ok=True)
        path.write_text('import unittest\n\n\nclass A(unittest.TestCase):\n    def test_a(self):\n        pass\n\n\n'
                        'class B(unittest.TestCase):\n    @classmethod\n    def setUpClass(cls):\n'
                        '        raise unittest.SkipTest("absent")\n\n    def test_b(self):\n        pass\n',
                        encoding='utf-8')
        line = self.run_ids(f'{path.stem}.A.test_a\n{path.stem}.B.test_b\n')
        self.assertEqual((line['exit_code'], line['tests'], line['skips'], line['executed']), (0, 1, 1, 1))
        self.assertNotIn('reason', line)
        line = self.run_ids(f'{path.stem}.B.test_b\n')
        self.assertEqual((line['exit_code'], line['executed']), (5, 0))
        self.assertIn('no test ran', line['reason'])


class ProbeSetsTest(unittest.TestCase):
    def test_the_probe_set_states_the_source_types_with_and_without_a_probe(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            for name in ('demo', 'empty'):
                (root / 'kb' / name).mkdir(parents=True)
            names = ['a.html', 'b.HTML', 'c.md', 'd.pdf', 'e.pdf', 'f.csv', 'noending']
            for size, name in enumerate(names, 1):
                (root / 'kb/demo' / name).write_text('x' * size, encoding='utf-8')
            rows = [dict(id=name, path=name) for name in names]
            rows += [dict(id='BAD', path='bad.xml', status='invalid-source'), dict(id='PLACE')]
            (root / 'kb/demo/sources.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')
            (root / 'targets.json').write_text(json.dumps(dict(
                kbs=[dict(name=name, kb=f'kb/{name}') for name in ('demo', 'empty')], targets=[])), encoding='utf-8')
            with mock.patch.object(probe_sets, 'ROOT', root), mock.patch.object(probe_sets, 'WORK', root / 'work'):
                line = probe_sets.probe_sets(root / 'targets.json')
            stored = json.loads((root / 'work/probe/demo.json').read_text(encoding='utf-8'))
        self.assertEqual(stored['targets'], ['kb/demo/a.html', 'kb/demo/b.HTML'])
        self.assertEqual(stored['covered_types'], {'html': {'probes': 2, 'sources': 2}})
        self.assertEqual(stored['types_without_probe'], {'csv': 1, 'md': 1, 'no file name ending': 1, 'pdf': 2})
        self.assertEqual(line['counts'], {'demo': 2, 'empty': 0})
        self.assertIn('demo: source types with a probe: html (2 of 2 sources); source types without a probe: '
                      'csv (1 sources), md (1 sources)', line['coverage_text'])
        self.assertIn('empty: source types with a probe: none', line['coverage_text'])


@unittest.skipUnless(shutil.which('node'), 'node is not available')
class WorkflowScriptTest(unittest.TestCase):
    STUB = r'''
const fs = require('fs')
const src = fs.readFileSync(process.argv[2], 'utf8').replace(/^export const meta/m, 'const meta')
const seen = []
const reply = {
  'target-count': { ok: true, kbs: 3, targets: 9 }, 'probe-sets': { ok: true, kbs: 3, files: 6 },
  'round-collect': { proposals: 0, open_proposals: 0, builder_findings: 0, reopened: 0, same_check: 0, reports: 9 },
  'clean-rounds': { removed: [], bytes: 0 } }
Object.assign(reply, JSON.parse(process.argv[5] || '{}'))
const agent = async (prompt, opts) => {
  seen.push([opts.label, opts.model || null, prompt])
  const l = opts.label
  if (reply[l]) return Object.assign({ note: '', error: '' }, reply[l])
  if (l.startsWith('git-')) return { committed: true, no_change: false, hash: 'abc1234', note: '', error: '' }
  if (l.startsWith('iteration-file')) return { ok: true, new_sources: 0, target_kind: 'domain', held_out: false, note: '', error: '' }
  if (l.startsWith('runner-')) return { denied: false, exit_code: 0, complete: true, wait: 'none', loop_step: '', builder_open: 0, iteration: 1, status: 'complete', step: '', attempt: 0, batch_files: 0, open_batches: 0, open_numbers: [], windows: 0, recoveries: 0, open_work_count: 0, not_finished: '', note: '', error: '' }
  if (l.startsWith('manager-')) return { tasks: [], held: 0, note: '', error: '' }
  if (l.startsWith('report-')) return { changed: true, not_done: '', note: '', error: '' }
  return null
}
const dispatch = async request => {
  if (request.task !== 'improvement' || !request.deployment) throw new Error('implicit call')
  const result = await agent(request.input.prompt, {label: request.input.label, model: request.deployment})
  return {status: 'RESULT', attempt_id:'fixture', request_id: request.request_id, actual_model:'UNKNOWN',
          deployment: request.deployment, result}
}
const run = new Function('engSkDispatch', 'parallel', 'log', 'phase', 'args', `return (async () => { ${src} })()`)
run(process.argv[4] === 'off' ? undefined : dispatch, async (fs) => Promise.all(fs.map(f => f())), () => {}, () => {}, JSON.parse(process.argv[3]))
  .then(result => console.log(JSON.stringify({ result, seen })))
'''

    deployments = {f'level-{i}': f'dep-{i}' for i in range(1, 5)}

    def run_script(self, args, bridge='on', replies=None):
        with tempfile.TemporaryDirectory() as folder:
            stub = Path(folder) / 'stub.js'
            stub.write_text(self.STUB, encoding='utf-8')
            done = subprocess.run(['node', str(stub), str(TOOLS / 'workflow.js'), json.dumps(args), bridge,
                                   json.dumps(replies or {})],
                                  capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_no_session_model_fallback(self):
        for args, bridge in [({}, 'on'), ({'agents': self.deployments}, 'off'),
                             ({'agents': {'level-2': 'dep'}}, 'on')]:
            out = self.run_script(args, bridge)
            self.assertEqual(out['result']['status'], 'BLOCKED')
            self.assertEqual(out['seen'], [])

    def test_one_round_over_9_targets_with_the_tools_and_work_folder(self):
        out = self.run_script({'agents': self.deployments})
        self.assertEqual(sorted(out['result']['order']), list(range(9)))
        self.assertEqual(out['result']['failures'], 0)
        commands = '\n'.join(prompt for _, _, prompt in out['seen'])
        self.assertIn('tools/improvement-loop/targets.py check tools/improvement-loop/targets.json', commands)
        self.assertIn('tools/improvement-loop/clean_rounds.py 1 --keep 3', commands)
        self.assertIn('tmp/improvement-loop/rounds/round-1/', commands)
        self.assertEqual({model for _, model, _ in out['seen']}, set(self.deployments.values()))

    def round_with(self, tasks, **replies):
        out = self.run_script({'agents': self.deployments},
                              replies={'manager-round-1': dict(tasks=tasks, held=0), **replies})
        labels = [label for label, _, _ in out['seen']]
        entries = '\n'.join(prompt for label, _, prompt in out['seen'] if label.startswith('failure-writer-'))
        return out['result'], labels, entries

    TASK = dict(id='t1', kind='change', scope='generic', title='Fixture title', proposal='', commit='', task='edit x')

    def test_a_change_task_outside_the_loop_is_held_and_named(self):
        result, labels, entries = self.round_with([self.TASK])
        self.assertFalse([label for label in labels if label.startswith(('writer-', 'commit-'))])
        self.assertEqual(result['failures'], 1)
        self.assertIn('Task held: Fixture title', entries)
        self.assertIn('kind change with the scope generic', entries)

    PROPOSAL = dict(TASK, kind='apply-proposal', proposal='tmp/a/P-1.json', task='')
    APPLIED = {'apply-1': dict(applied=True, exit_code=0, hash='abcdef1')}

    def test_the_compare_command_decides_the_generalization_check(self):
        replies = {**self.APPLIED, 'generalization-1': dict(ran=True, passed=True),
                   'generalization-compare-1': dict(passed=False, worse=['M1'], unavailable=[])}
        result, labels, _ = self.round_with([self.PROPOSAL], **replies)
        self.assertIn('git-revert-generic-t1', labels)
        self.assertEqual(result['generalization'][0]['worse'], ['M1'])
        self.assertFalse(result['generalization'][0]['passed'])
        self.assertIn('coverage', result['generalization'][0])

    def test_a_comparison_without_a_result_reverts_nothing_and_names_the_measures(self):
        replies = {**self.APPLIED, 'generalization-1': dict(ran=True),
                   'generalization-compare-1': dict(passed=None, worse=[], unavailable=['M3'])}
        result, labels, entries = self.round_with([self.PROPOSAL], **replies)
        self.assertNotIn('git-revert-generic-t1', labels)
        self.assertFalse(result['generalization'][0]['ran'])
        self.assertIn('Measures without a value: M3', entries)

    def test_a_round_stop_without_an_executed_test_starts_no_fixer(self):
        replies = {'writer-r1-t1': dict(changed=True, not_done=''), 'reviewer-r1-t1': dict(findings=0),
                   'commit-r1-t1': dict(committed=True, no_change=False, hash='abcdef1'),
                   'test-run-stop-1': dict(ids=0, exit_code=0, tests=0, failures=0, errors=0, skips=0)}
        _, labels, entries = self.round_with([dict(self.TASK, scope='loop')], **replies)
        self.assertIn('test-run-stop-1', labels)
        self.assertNotIn('test-fixer-stop', labels)
        self.assertIn('No test ran', entries)

    def test_a_class_that_its_setup_skips_does_not_hide_an_executed_test(self):
        replies = {'writer-r1-t1': dict(changed=True, not_done=''), 'reviewer-r1-t1': dict(findings=0),
                   'commit-r1-t1': dict(committed=True, no_change=False, hash='abcdef1'),
                   'test-run-stop-1': dict(ids=2, exit_code=0, tests=1, failures=0, errors=0, skips=1, executed=1)}
        _, labels, entries = self.round_with([dict(self.TASK, scope='loop')], **replies)
        self.assertIn('test-run-stop-1', labels)
        self.assertNotIn('No test ran', entries)

    def test_the_report_agent_gets_the_complete_data(self):
        tasks = [dict(self.TASK, title='x' * 20000)]
        out = self.run_script({'agents': self.deployments}, replies={'manager-round-1': dict(tasks=tasks, held=0)})
        [report] = [prompt for label, _, prompt in out['seen'] if label.startswith('report-')]
        data = json.loads(report.split('Values of the script: ', 1)[1].split('.\nSections: ', 1)[0])
        self.assertEqual((data['applied'][0]['status'], len(data['decision_tasks'][0]['title'])), ('held', 20000))
        self.assertIn('started', data)

    def test_each_cut_of_the_script_gives_a_failure_entry(self):
        waiting = dict(denied=False, exit_code=3, complete=False, wait='build', loop_step='content-change',
                       builder_open=0, iteration=1, status='waiting', step='decision-review', attempt=1,
                       batch_files=17, open_batches=17, open_numbers=list(range(1, 18)), windows=0, recoveries=0,
                       open_work_count=0, not_finished='')
        name = 'round-1-L1-target-0'
        tasks = [dict(self.TASK, id=f't{n}', title=f'title {n}') for n in range(1, 8)]
        _, labels, entries = self.round_with(tasks, **{f'runner-{name}-1': waiting, f'iteration-file-{name}': dict(
            ok=True, new_sources=0, target_kind='domain', held_out=False, refused_text='S-1, page count: damaged')})
        self.assertEqual(sum(label.startswith(f'reader-{name}-') for label in labels), 16)
        self.assertIn('1 of 17 open batches of step decision-review above the limit 16', entries)
        self.assertIn('No agent for: 17.', entries)
        self.assertIn('1 of 7 tasks of the manager above the limit 6', entries)
        self.assertIn('No agent for: title 7.', entries)
        self.assertIn('S-1, page count: damaged', entries)

    def test_agents_argument_maps_roles_to_models(self):
        out = self.run_script({'round': 2, 'agents': {**self.deployments, 'level-4': 'model-a', 'level-1': 'model-b'}})
        models = {label.split('-')[0]: model for label, model, _ in out['seen']}
        self.assertEqual(models['manager'], 'model-a')
        self.assertEqual(models['git'], 'model-b')
        self.assertEqual(models['runner'], 'dep-3')


class MapsStepTest(unittest.TestCase):
    """Step maps of kb/build.py in the drivers of the improvement loop: one agent run, no empty output, an end at
    the second wait."""

    class Context:
        def __init__(self, states):
            self.states, self.fixed_calls, self.calls = iter(states), [], []

        def fixed(self, name, argv):
            self.fixed_calls.append((name, argv))
            helper = Path(argv[4]).stem
            if helper == 'iteration_file':
                return {'ok': True}
            if helper == 'loop_call':
                return next(self.states)
            raise AssertionError(argv)

        def call(self, name, role, brief, schema):
            self.calls.append((name, brief))
            return {key: 1 if key == 'done' else kind() for key, kind in schema.items()}

    @staticmethod
    def state(**changes):
        return dict({'exit_code': 3, 'complete': False, 'wait': 'build', 'step': 'maps', 'windows': 0,
                     'recoveries': 0, 'builder_open': 1}, **changes)

    def test_python_driver_runs_the_maps_agent_once_and_ends_at_the_second_wait(self):
        import launcher_iteration
        ctx = self.Context([self.state(), self.state(), self.state(exit_code=0, complete=True)])
        report = launcher_iteration.iteration(ctx, 0, 1, add_sources=False)
        self.assertEqual([name for name, _ in ctx.calls], ['round-1-L1-target-0-step-maps'])
        self.assertIn('skills/knowledge-curation/agents/maps.md', ctx.calls[0][1])
        self.assertEqual(report['end'], 'complete after the end of the wait (waits at maps a second time)')
        self.assertFalse(any('empty_outputs' in ' '.join(argv) for _, argv in ctx.fixed_calls))
        self.assertNotIn('unexpected build step: maps', report['failures'])

    def test_empty_outputs_writes_nothing_for_step_maps(self):
        import empty_outputs
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(empty_outputs.empty_outputs(folder, {'step': 'maps', 'inputs': {'maps': []}}), 0)
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_workflow_script_has_a_branch_for_step_maps(self):
        text = (TOOLS / 'workflow.js').read_text(encoding='utf-8')
        self.assertIn("if (step === 'maps') {", text)
        self.assertIn('const mapsAgent = ', text)


if __name__ == '__main__':
    unittest.main()
