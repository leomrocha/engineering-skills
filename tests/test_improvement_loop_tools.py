"""Tests of the tools of the improvement loop workflow (tools/improvement-loop/)."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / 'tools' / 'improvement-loop'
sys.path.insert(0, str(TOOLS))
import clean_rounds  # noqa: E402
import common  # noqa: E402
import fetch_sources  # noqa: E402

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
        self.assertEqual((line['ok'], line['errors'], line['kbs'], line['targets']), (True, [], 3, 9))
        data = json.loads((TOOLS / 'targets.json').read_text(encoding='utf-8'))
        for kb in data['kbs']:
            for key in ('kb', 'db', 'build_out', 'loop_dir', 'staging', 'files_dir'):
                self.assertFalse(str(kb[key] or '').startswith('/'), (kb['name'], key))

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

    def run_script(self, args, bridge='on'):
        with tempfile.TemporaryDirectory() as folder:
            stub = Path(folder) / 'stub.js'
            stub.write_text(self.STUB, encoding='utf-8')
            done = subprocess.run(['node', str(stub), str(TOOLS / 'workflow.js'), json.dumps(args), bridge],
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
