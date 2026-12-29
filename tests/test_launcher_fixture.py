"""Exercise the round CLI in a temporary Git repository with two synthetic KBs.

The fixture runs the production round CLI, Python helpers and kb/improve.py.
It uses only generated local sources and SQLite databases. A deterministic
fake agent claims and answers the actual manager and report requests.
"""
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
TOOLS = Path('tools/improvement-loop')
WORK = Path('tmp/improvement-loop')
LAUNCHER = TOOLS / 'launch.py'


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data) + '\n', encoding='utf-8')


class LauncherFixtureTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        self.env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1',
                        GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
                        UV_OFFLINE='1', UV_PYTHON_DOWNLOADS='never', UV_CACHE_DIR=str(self.repo / '_local/uv-cache'))
        self.env.pop('PYTHONPATH', None)     # The copy reads its own programs only.
        if sys.prefix != sys.base_prefix:
            self.env['VIRTUAL_ENV'] = sys.prefix
        self.git('init', '-q', '-b', 'master')
        self.git('config', 'user.name', 'Fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        (self.repo / '.gitignore').write_text('/tmp/\n/_local/\n__pycache__/\n')
        shutil.copytree(ROOT / TOOLS, self.repo / TOOLS, ignore=shutil.ignore_patterns('__pycache__'))
        (self.repo / 'kb').mkdir()
        for path in (ROOT / 'kb').iterdir():
            if path.is_file() and path.suffix in {'.py', '.sql', '.json', '.md'}:
                shutil.copyfile(path, self.repo / 'kb' / path.name)
        (self.repo / 'harness').mkdir()
        for name in ('worker.py', 'commit_service.py'):     # The test sandbox and the commits of the loop use these two.
            shutil.copyfile(ROOT / 'harness' / name, self.repo / 'harness' / name)
        for name in ('AGENTS.md', 'CLAUDE.md'):
            shutil.copyfile(ROOT / name, self.repo / name)
        skill = Path('skills/knowledge-curation/SKILL.md')
        (self.repo / skill.parent).mkdir(parents=True)
        shutil.copyfile(ROOT / skill, self.repo / skill)
        (self.repo / 'tests').mkdir()
        (self.repo / 'tests/test_fixture_source.py').write_text(
            "import unittest\nfrom pathlib import Path\nclass FixtureSources(unittest.TestCase):\n"
            "    def test_source(self):\n        self.assertTrue(Path('kb/alpha/sample.md').is_file())\n")
        kbs = []
        targets = []
        for name in ('alpha', 'beta'):
            folder = self.repo / 'kb' / name
            folder.mkdir()
            write_json(folder / 'kb.json', {'domain': name})
            write_json(folder / 'checks.json', {'as_of': '2026-12-01', 'upper': [], 'declaration': []})
            original = folder / 'sample.md'
            original.write_text('Synthetic source for the launcher integration test.\n')
            write_json(folder / 'sources.jsonl', {'id': 'F-1', 'path': original.name})
            db = folder / 'ontology.sqlite3'
            made = subprocess.run([sys.executable, '-B', 'kb/ontology.py', '--db', str(db), 'init'],
                                  cwd=self.repo, env=self.env, capture_output=True, text=True)
            self.assertEqual(made.returncode, 0, made.stderr)
            self.assertIn('WARNING: the write ontology.init leaves no event', made.stderr)
            with closing(sqlite3.connect(db)) as connection:
                connection.execute('insert into kb_domain(domain_id, label) values (?, ?)',
                                   (name, name.capitalize()))
                connection.commit()
            build = Path('tmp') / ('build-' + name)
            kb = dict(name=name, kb=f'kb/{name}', db=f'kb/{name}/ontology.sqlite3',
                      build_out=str(build), loop_dir=str(WORK / 'loops' / name),
                      staging=None, files_dir=f'_local/sources/{name}')
            kbs.append(kb)
            targets.append(dict(name=name, label=name.capitalize(), domain_id=name, kb=name))
            write_json(self.repo / build / 'build-state.json', dict(status='complete',
                       db=kb['db'], source_list=f'kb/{name}/sources.jsonl', max_ocr_agents=1,
                       short_pdf_pages=4, domain=name, domain_label=name.capitalize(), out=str(build)))
        write_json(self.repo / TOOLS / 'targets.json', dict(kbs=kbs, targets=targets))
        self.git('add', '.')
        self.git('commit', '-qm', 'Synthetic launcher integration fixture')

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.repo, text=True, env=self.env).strip()

    def cli(self, *args, code, payload=None, directory=None):
        command = [sys.executable, '-B', str(self.repo / LAUNCHER), *args]
        result = subprocess.run(command, cwd=directory or self.repo, env=self.env, capture_output=True,
                                text=True, input=json.dumps(payload) if payload is not None else None,
                                timeout=300)     # One call of a round took more than 60 s on a computer with a high load.
        self.assertEqual(result.returncode, code, (command, result.stdout, result.stderr))
        return result.stdout.strip()

    def test_requires_execute_and_does_not_start_when_build_state_is_absent(self):
        self.cli('start', code=2)
        self.assertFalse((self.repo / WORK / 'rounds').exists())
        (self.repo / 'tmp/build-alpha/build-state.json').unlink()
        output = self.cli('start', '--execute', '--round', '1', code=2)
        self.assertIn('build-state.json', output)
        self.assertFalse((self.repo / WORK / 'rounds').exists())
        self.assertEqual(self.git('status', '--porcelain'), '')

    def test_rejects_wrong_repository_and_source_directory(self):
        self.cli('check', directory=self.repo / 'kb', code=2)
        target_file = self.repo / TOOLS / 'targets.json'
        targets = json.loads(target_file.read_text())
        targets['kbs'][0]['files_dir'] = '../unrelated'
        write_json(target_file, targets)
        response = json.loads(self.cli('check', code=2))
        self.assertIn('path', response['error'])
        self.assertFalse((self.repo / WORK / 'dispatch').exists())

    def test_complete_round_with_deterministic_agent(self):
        self.run_fixture_round(change=False)

    def test_reviewed_change_checks_the_actual_sandbox_verdict(self):
        self.run_fixture_round(change=True)

    def run_fixture_round(self, change):
        baseline = self.git('rev-parse', 'HEAD')
        first = self.cli('start', '--execute', '--round', '1', code=3)
        status = json.loads(first.splitlines()[-1])
        self.assertEqual(status['status'], 'waiting')
        self.assertEqual(self.cli('resume', code=3), first)
        self.assertEqual(json.loads(self.cli('stop', code=0))['status'], 'stopped')
        self.assertEqual(json.loads(self.cli('resume', code=4))['status'], 'stopped')
        status = json.loads(self.cli('resume', '--continue-stopped', code=3))
        visited = set()
        round_dir = self.repo / WORK / 'rounds/round-1'
        report = round_dir / 'report-L1.md'
        candidate = round_dir / 'launch-1/worktree-1'
        evidence = self.repo / WORK / 'changes'
        evidence.mkdir(parents=True, exist_ok=True)
        report_prefix = 'round-1-L1-r1-source-test-'
        while status['status'] == 'waiting':
            self.assertLess(len(visited), 10, status)
            request = json.loads((self.repo / status['request']).read_text())
            job = request['id']
            self.assertNotIn(job, visited)
            visited.add(job)
            claim = self.cli('claim', '--id', job, code=0)
            self.assertTrue(claim)
            if 'manager' in job:
                self.cli('start', '--execute', '--round', '2', code=2)
                self.assertFalse((self.repo / WORK / 'rounds/round-2').exists())
                self.assertEqual(self.git('tag', '--list', 'round-start/improvement-loop-2-*'), '')
                collected = json.loads((round_dir / 'collect.json').read_text())
                self.assertEqual(sum(Path(p).name == 'report.md' for p in collected['reports']), 2)
                refused = self.cli('submit', '--id', job, '--fingerprint', request['fingerprint'],
                                   code=2, payload={'tasks': 'invalid'})
                self.assertIn('refused', refused)
                (round_dir / 'decision.md').write_text(
                    'Add a fixture test for both sources.\n' if change else 'No changes in this fixture.\n')
                task = dict(id='source-test', kind='change', scope='loop', title='Check fixture sources',
                            proposal='', commit='', task='Cover both synthetic source files in the loop test.')
                answer = dict(tasks=[task] if change else [], held=0, note='Fixture decision.', error='')
            elif job.endswith('-writer'):
                (evidence / (report_prefix + 'writer.md')).write_text('Added an alpha source check.')
                (candidate / 'tests/test_fixture_files.py').write_text(
                    "from pathlib import Path\nimport unittest\nclass Files(unittest.TestCase):\n"
                    "    def test_sources(self):\n        self.assertTrue(Path('kb/alpha/sample.md').is_file())\n")
                ids = self.repo / WORK / 'test-ids/round-1-L1/stop'
                ids.mkdir(parents=True, exist_ok=True)
                (ids / 'item-1.txt').write_text('test_fixture_files.Files.test_sources\n')
                answer = dict(changed=True, not_done='', note='Added file test.', error='')
            elif job.endswith('-review'):
                (evidence / (report_prefix + 'review.md')).write_text('The beta source check is missing.')
                answer = dict(findings=1, note='The test checks alpha but omits beta.', error='')
            elif job.endswith('-fixer'):
                (evidence / (report_prefix + 'fix.md')).write_text('Added the beta source check.')
                with (candidate / 'tests/test_fixture_files.py').open('a') as handle:
                    handle.write("        self.assertTrue(Path('kb/beta/sample.md').is_file())\n")
                answer = dict(changed=True, not_done='', note='Both fixture sources covered.', error='')
            elif 'report' in job:
                report.write_text('Fixture round 1 completed two synthetic KB iterations.\n')
                answer = dict(changed=True, not_done='', note='Fixture report.', error='')
            else:
                self.fail(f'Unexpected fixture request: {job!r}')
            self.cli('submit', '--id', job, '--fingerprint', request['fingerprint'], code=0, payload=answer)
            last = 'report' in job
            output = self.cli('resume', code=0 if last else 3)
            status = json.loads(output.splitlines()[-1])
        self.assertTrue(report.is_file())
        result = status['result']
        expected_agents = {'round-manager', 'round-report'}
        if change:
            self.assertEqual(len(result['applied']), 1)
            operation_dir = self.repo / WORK / 'dispatch/round-1-L1/operations'
            gate = json.loads((operation_dir / 'round-change-1-snapshot.json').read_text())['result']
            applied = result['applied'][0]
            if not gate['ok']:
                self.assertTrue(gate['reason'])
                self.assertFalse(candidate.exists())
                self.assertEqual(applied['status'], 'failed')
                self.assertIn(gate['reason'], applied['cause'])
                self.assertEqual(self.git('rev-parse', 'HEAD'), baseline)
                self.assertFalse((operation_dir / 'round-change-1-tests.json').exists())
            else:
                expected_agents.update({'round-change-1-writer', 'round-change-1-review', 'round-change-1-fixer'})
                outcome = json.loads((operation_dir / 'round-change-1-tests.json').read_text())['result']
                self.assertEqual(outcome['ids'], 1)
                if outcome.get('sandbox_unavailable'):
                    self.assertEqual(outcome['exit_code'], 126)
                    self.assertEqual(outcome['tests'], 0)
                    self.assertEqual(applied['hash'], '')
                    self.assertEqual(self.git('rev-parse', 'HEAD'), baseline)
                else:
                    self.assertEqual(outcome['tests'], 1)
                    self.assertEqual(outcome['exit_code'], 0)
                    self.assertEqual(applied['hash'], self.git('rev-parse', 'HEAD'))
                    self.assertEqual(self.git('diff', '--name-only', baseline, 'HEAD'), 'tests/test_fixture_files.py')
                    self.assertEqual(result['tests']['run1']['exit_code'], 0)
            self.assertEqual(self.git('status', '--porcelain'), '')
        else:
            self.assertEqual(result['failures'], [])
            self.assertEqual(result['applied'], [])
            self.assertIsNone(result['tests'])
            self.assertEqual(self.git('rev-parse', 'HEAD'), baseline)
            self.assertEqual(self.git('status', '--porcelain'), '')
        self.assertEqual(visited, expected_agents)
        self.assertEqual(self.git('rev-parse', 'refs/tags/round-start/improvement-loop-1-L1'),
                         baseline)
        for name in ('alpha', 'beta'):
            loop = self.repo / WORK / 'loops' / name
            self.assertEqual(len(list(loop.glob('round-1-L1-target-*/call.json'))), 1)
            state = json.loads((loop / 'state.json').read_text())
            self.assertTrue(state['complete'])
            steps = [(item['step'], item['status']) for item in state['finished']]
            expected = ['start', 'measure', 'findings', 'select', 'builder-change',
                        'content-change', 'measure-after', 'close', 'report']
            self.assertEqual(steps, [(step, 'done') for step in expected])
            self.assertEqual(len((loop / 'iterations.jsonl').read_text().splitlines()), 1)
        self.cli('resume', code=0)
