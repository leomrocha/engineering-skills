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
import rebase_build  # noqa: E402

# Text that a tracked tool must not hold: an absolute home path, the folder of the old plan, a model name.
FORBIDDEN = re.compile(r'/Users/|fable-plan|\b(opus|sonnet|haiku|fable)\b', re.I)


class ToolFilesTest(unittest.TestCase):
    def test_each_tool_compiles_and_holds_no_fixed_path_and_no_model_name(self):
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


class RebaseBuildTest(unittest.TestCase):
    def test_rebase_replaces_the_old_root_in_the_json_files_of_the_build_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            build = root / 'tmp' / 'build-demo'
            (build / 'agent-done').mkdir(parents=True)
            old = '/old/clone'
            state = dict(out=f'{old}/tmp/build-demo', db=f'{old}/kb/demo/demo.sqlite3', note='/old/clonex stays',
                         reruns=[dict(step='facts', moved=[f'{old}/tmp/build-demo/agent-done/facts.json'])])
            (build / 'build-state.json').write_text(json.dumps(state), encoding='utf-8')
            (build / 'agent-done' / 'facts.json').write_text(json.dumps(dict(file=f'{old}/tmp/x.json')),
                                                             encoding='utf-8')
            (build / 'note.txt').write_text(f'{old}/tmp/x', encoding='utf-8')
            with mock.patch.object(rebase_build, 'ROOT', root):
                dry = rebase_build.rebase('tmp/build-demo', dry_run=True)
                self.assertEqual(json.loads((build / 'build-state.json').read_text())['db'], state['db'])
                result = rebase_build.rebase('tmp/build-demo')
                again = rebase_build.rebase('tmp/build-demo')
            self.assertEqual((dry['old_root'], dry['files'], dry['replaced']), (old, 2, 4))
            self.assertEqual((result['files'], result['replaced']), (2, 4))
            rebased = json.loads((build / 'build-state.json').read_text(encoding='utf-8'))
            self.assertEqual(rebased['out'], f'{root}/tmp/build-demo')
            self.assertEqual(rebased['db'], f'{root}/kb/demo/demo.sqlite3')
            self.assertEqual(rebased['note'], '/old/clonex stays')
            self.assertEqual((build / 'note.txt').read_text(encoding='utf-8'), f'{old}/tmp/x')
            self.assertEqual((again['old_root'], again['files']), (str(root), 0))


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
const run = new Function('agent', 'parallel', 'log', 'phase', 'args', `return (async () => { ${src} })()`)
run(agent, async (fs) => Promise.all(fs.map(f => f())), () => {}, () => {}, JSON.parse(process.argv[3]))
  .then(result => console.log(JSON.stringify({ result, seen })))
'''

    def run_script(self, args):
        with tempfile.TemporaryDirectory() as folder:
            stub = Path(folder) / 'stub.js'
            stub.write_text(self.STUB, encoding='utf-8')
            done = subprocess.run(['node', str(stub), str(TOOLS / 'workflow.js'), json.dumps(args)],
                                  capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_defaults_give_one_round_over_9_targets_with_the_tools_and_work_folder(self):
        out = self.run_script({})
        self.assertEqual(sorted(out['result']['order']), list(range(9)))
        self.assertEqual(out['result']['failures'], 0)
        commands = '\n'.join(prompt for _, _, prompt in out['seen'])
        self.assertIn('tools/improvement-loop/targets.py check tools/improvement-loop/targets.json', commands)
        self.assertIn('tools/improvement-loop/clean_rounds.py 1 --keep 3', commands)
        self.assertIn('tmp/improvement-loop/rounds/round-1/', commands)
        self.assertEqual({model for _, model, _ in out['seen']}, {None})

    def test_agents_argument_maps_roles_to_models(self):
        out = self.run_script({'round': 2, 'agents': {'level-4': 'model-a', 'level-1': 'model-b'}})
        models = {label.split('-')[0]: model for label, model, _ in out['seen']}
        self.assertEqual(models['manager'], 'model-a')
        self.assertEqual(models['git'], 'model-b')
        self.assertIsNone(models['runner'])


if __name__ == '__main__':
    unittest.main()
