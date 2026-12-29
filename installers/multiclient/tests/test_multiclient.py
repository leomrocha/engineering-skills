"""Disposable project tests for the generic project-scoped setup lifecycle."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
import shutil
import sqlite3
import atexit
ROOT = Path(__file__).resolve().parents[1]
SETUP = ROOT / 'adapter' / 'project_setup.py'
PACKAGE = ROOT.parents[1]
sys.path.insert(0, str(ROOT / 'adapter'))
from bind_runtime import read_manifest, stage_runtime


def build_runtime():
    """Project the manifest's code files into a disposable installer fixture."""
    source = Path(os.environ.get('ENGINEERING_SKILLS_TEST_RUNTIME', PACKAGE)).resolve()
    folder = Path(tempfile.mkdtemp(prefix='engineering-skills-runtime-'))
    atexit.register(shutil.rmtree, folder, True)
    stage_runtime(source, read_manifest(source)[1], folder)
    return folder


RUNTIME = build_runtime()
CLIENTS = json.loads((ROOT / 'adapter' / 'clients.json').read_text())['clients']


def project_modules():
    """Import project_setup and project_upgrade from the adapter folder."""
    if str(ROOT / 'adapter') not in sys.path:
        sys.path.insert(0, str(ROOT / 'adapter'))
    import project_setup, project_upgrade
    return project_setup, project_upgrade


def run(args, cwd=None, ok=True):
    env = dict(os.environ, DISABLE_TELEMETRY='1', DO_NOT_TRACK='1')
    # The binding of the shell that runs the tests is not the binding of the fixture project.
    for name in ('ENGINEERING_SKILLS_BINDING', 'ENGINEERING_SKILLS_RUNTIME'):
        env.pop(name, None)
    p = subprocess.run(args, cwd=cwd, env=env, text=True, capture_output=True)
    if ok and p.returncode:
        raise AssertionError(f'{args}: exit {p.returncode}\n{p.stdout}\n{p.stderr}')
    return p


class MultiClientSetup(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='engineering-skills-multi-')
        self.root = Path(self.temp.name).resolve()
        self.addCleanup(self.temp.cleanup)

    def project(self, name):
        p = self.root / name
        p.mkdir()
        return p

    def install(self, client, project, name, skills=None):
        stage = self.root / (name + '-stage')
        args = [sys.executable, str(SETUP), 'stage', '--client', client,
                '--project', str(project), '--stage-dir', str(stage), '--runtime', str(RUNTIME)]
        for skill in skills or []:
            args.extend(['--skill', skill])
        staged = run(args)
        plan = json.loads(staged.stdout)
        applied = run([sys.executable, str(SETUP), 'apply', '--stage-dir', str(stage),
                       '--approval', plan['plan_id']], cwd=project)
        shutil.rmtree(stage)
        return json.loads(applied.stdout), stage

    def disable(self, client, project, name):
        stage = self.root / (name + '-disable-stage')
        staged = run([sys.executable, str(SETUP), 'stage-disable', '--project', str(project),
                      '--client', client, '--stage-dir', str(stage)])
        plan = json.loads(staged.stdout)
        applied = run([sys.executable, str(SETUP), 'apply-disable', '--stage-dir', str(stage),
                       '--approval', plan['plan_id']], cwd=project)
        return plan, json.loads(applied.stdout)

    def test_all_priority_and_documented_targets_install_to_cli_path(self):
        expected = {
            'codex-cli': '.agents/skills', 'claude-code': '.claude/skills',
            'pi': '.agents/skills', 'opencode': '.agents/skills',
            'gemini-cli': '.agents/skills', 'copilot-cli': '.agents/skills',
            'zed': '.agents/skills', 'kiro': '.kiro/skills',
            'continue': '.continue/skills', 'cline': '.agents/skills'
        }
        for client, skills_dir in expected.items():
            with self.subTest(client=client):
                project = self.project('fresh-' + client)
                result, _ = self.install(client, project, 'install-' + client, ['engineering-writing'])
                dest = project / skills_dir / 'engineering-writing'
                self.assertTrue((dest / 'SKILL.md').is_file())
                self.assertTrue((project / CLIENTS[client]['instruction_file']).is_file())
                self.assertTrue((project / 'skills-lock.json').is_file())
                self.assertTrue((project / '.engineering-skills/binding.json').is_file())
                self.assertEqual(result['status'], 'APPLIED')
                shutil.rmtree(project)

    def capture_setup(self, project, name, *options):
        stage = self.root / (name + '-stage')
        plan = json.loads(run([sys.executable, str(SETUP), 'stage', '--client', 'claude-code', '--project', str(project), '--stage-dir', str(stage),
                               '--runtime', str(RUNTIME), '--skill', 'engineering-writing', *options]).stdout)
        reply = json.loads(run([sys.executable, str(SETUP), 'apply', '--stage-dir', str(stage), '--approval', plan['plan_id']], cwd=project).stdout)
        return plan, reply

    def test_the_reply_names_the_driver_and_a_failed_installation_keeps_the_setup(self):
        """The installation of the driver is replaced: no test installs a package."""
        project, stage = self.project('driver'), self.root / 'driver-stage'
        plan = json.loads(run([sys.executable, str(SETUP), 'stage', '--client', 'claude-code', '--project', str(project), '--stage-dir', str(stage),
                               '--runtime', str(RUNTIME), '--skill', 'engineering-writing']).stdout)
        code = (f"import sys; sys.path.insert(0, {str(SETUP.parent)!r}); import project_setup as setup\n"
                "setup.driver_report = lambda source, install, seconds: dict(driver=None, source=str(source), **(dict(fault='no network') if install else {}))\n"
                "sys.exit(setup.main())")
        done = run([sys.executable, '-c', code, 'apply', '--stage-dir', str(stage), '--approval', plan['plan_id'], '--postgresql'], ok=False)
        reply = json.loads(done.stdout)
        self.assertEqual((done.returncode, reply['status'], reply['postgresql']), (2, 'APPLIED', dict(driver=None, source=str(RUNTIME.resolve()), fault='no network')))
        self.assertIn('the project setup is complete, and the PostgreSQL driver is not installed: no network', done.stderr)
        state = project / '.engineering-skills'
        self.assertEqual([(state / name).is_file() for name in ('binding.json', 'setup-journal.json')], [True, False])

    def test_the_plan_asks_the_capture_question_and_the_setup_changes_no_capture(self):
        project = self.project('capture-question')
        plan, reply = self.capture_setup(project, 'question')
        self.assertEqual((plan['capture']['state'], reply['capture']['state']), ('not asked', 'not asked'))
        self.assertIn('?', plan['capture']['question'])
        scope = plan['project_graph']
        self.assertEqual((scope['action'], scope['selection'], scope['owner_confirmation'], scope['refresh']),
                         ('project_graph_scope', ['.'], 'separate', 'manual'))
        self.assertTrue(scope['preserves_existing_policy'])
        self.assertFalse(any('project-graph-policy' in name for name in plan['planned_paths']))
        self.assertFalse((project / '.engineering-skills/capture.json').exists())
        self.assertFalse((project / '_local').exists())

    def test_the_answers_on_and_off_and_an_existing_setting(self):
        project = self.project('capture-on')
        plan, reply = self.capture_setup(project, 'on', '--capture', 'on')
        self.assertIn('_local/project-log', plan['planned_paths'])
        self.assertEqual((reply['status'], reply['capture']['state'], reply['capture']['reply']['capture']), ('APPLIED', 'on', 'on'))
        self.assertTrue((project / '_local/project-log/state.json').is_file())
        off = self.project('capture-off')
        plan, reply = self.capture_setup(off, 'off', '--capture', 'off')
        self.assertIn('.engineering-skills/capture.json', plan['planned_paths'])
        self.assertEqual((reply['capture']['state'], reply['capture']['reply']['capture']), ('off', 'off'))
        self.assertFalse((off / '_local').exists())
        self.assertFalse(json.loads((off / '.engineering-skills/capture.json').read_text())['enabled'])
        for name, options in (('kept', ()), ('kept-off', ('--capture', 'off'))):
            setting = self.capture_setting(name, '{"enabled":false,"path":"_local/mine.md"}')
            self.assertEqual(self.capture_setup(setting.parents[1], name, *options)[1]['capture'],
                             {'state': 'existing setting stays', 'existing_setting': 'off'})
            self.assertEqual(setting.read_text(), '{"enabled":false,"path":"_local/mine.md"}')

    def capture_setting(self, name, text):
        folder = self.project('setting-' + name) / '.engineering-skills'
        folder.mkdir()
        (folder / 'capture.json').write_text(text)
        (folder / 'capture.json').chmod(0o600)
        return folder / 'capture.json'

    def test_the_answer_of_the_user_changes_an_existing_setting(self):
        for before, answer in (('on', 'off'), ('off', 'on')):
            with self.subTest(answer=answer):
                setting = self.capture_setting(answer, json.dumps({'enabled': before == 'on', 'path': '_local/mine.md', 'message_text': True}))
                plan, reply = self.capture_setup(setting.parents[1], 'answer-' + answer, '--capture', answer)
                self.assertEqual(plan['capture'], {'state': answer, 'existing_setting': before})
                self.assertEqual((reply['capture']['state'], reply['capture']['reply']['capture']), (answer, answer))
                value = json.loads(setting.read_text())
                self.assertEqual((value['enabled'], value['path'], value['message_text']), (answer == 'on', '_local/mine.md', True))

    def test_the_answer_on_installs_the_commit_hook_and_the_answer_off_removes_it(self):
        project = self.project('hook')
        git = ['git', '-C', str(project)]
        run([*git, 'init', '-q'])
        plan, reply = self.capture_setup(project, 'hook', '--commit-hook', 'on')
        self.assertEqual({'.git/hooks/' + name for name in ('pre-commit', 'commit-msg', 'post-commit')} - set(plan['planned_paths']), set())
        self.assertEqual(reply['commit_hook'], {'state': 'on', 'reply': {'status': 'INSTALLED', 'warnings': []}})
        self.assertIn('.engineering-skills/run.py', (project / '.git/hooks/pre-commit').read_text())
        (project / '.gitignore').write_text('*.lock\n')
        (project / 'x.lock').write_text('x\n')
        run([*git, 'add', '-f', '.gitignore', 'x.lock'])
        done = run([*git, '-c', 'user.name=F', '-c', 'user.email=f@example.test', 'commit', '-qm', 'feat: add the rules'])
        self.assertEqual(done.stderr, 'WARNING x.lock: left out of the commit. .gitignore names it. The file is still on the disk.\n')
        self.assertEqual(run([*git, 'ls-tree', '--name-only', 'HEAD']).stdout, '.gitignore\n')
        run([sys.executable, '-B', str(project / '.engineering-skills/run.py'), 'harness/commit_service.py', 'remove-hook', '--repo', str(project)])
        self.assertFalse((project / '.git/hooks/pre-commit').exists())

    def test_a_setup_without_an_answer_or_a_repository_installs_no_commit_hook(self):
        project = self.project('no-hook')
        plan, reply = self.capture_setup(project, 'no-hook')
        self.assertEqual((plan['commit_hook']['state'], reply['commit_hook']['state']), ('not asked', 'not asked'))
        other = self.project('no-repository')
        self.assertEqual(self.capture_setup(other, 'no-repository', '--commit-hook', 'on')[1]['commit_hook']['state'], 'failed')
        self.assertTrue((other / '.claude/skills/engineering-writing/SKILL.md').is_file())

    def test_a_capture_failure_keeps_the_finished_setup(self):
        project = self.project('capture-failure')
        (project / '_local').write_text('a file of the owner')
        _, reply = self.capture_setup(project, 'failure', '--capture', 'on')
        self.assertEqual((reply['status'], reply['capture']['state']), ('APPLIED', 'failed'))
        self.assertTrue((project / '.claude/skills/engineering-writing/SKILL.md').is_file())
        self.assertEqual((project / '_local').read_text(), 'a file of the owner')

    def test_all_skills_install_and_existing_instruction_is_preserved(self):
        clean = self.project('all-skills-clean')
        clean_result, _ = self.install('codex-cli', clean, 'all-skills-clean')
        expected_skills = {p.name for p in (RUNTIME / 'skills').iterdir() if (p / 'SKILL.md').is_file()}
        self.assertIn('engineering-controlled-language', expected_skills)
        self.assertEqual(set(clean_result['skills']), expected_skills)
        self.assertTrue(all((clean / '.agents/skills' / name / 'SKILL.md').is_file() for name in expected_skills))
        shutil.rmtree(clean)
        project = self.project('preconfigured')
        owner_text = '# Owner instructions\nKeep these bytes.\n'
        (project / 'AGENTS.md').write_text(owner_text)
        result, _ = self.install('codex-cli', project, 'all-skills')
        self.assertEqual(set(result['skills']), expected_skills)
        self.assertTrue((project / 'AGENTS.md').read_text().startswith(owner_text))
        for name in result['skills']:
            self.assertTrue((project / '.agents/skills' / name / 'SKILL.md').is_file())

    def test_generated_instruction_routes_the_exact_plugin_mention_to_read_only_controls(self):
        project_setup, _ = project_modules()
        _, suffix = project_setup.merged_instruction(b"# Owner instructions\n", "codex-cli")
        instruction = suffix.decode("utf-8")
        self.assertIn("[@engineering-skills](plugin://engineering-skills@engineering-local-branch)", instruction)
        for command in ("eng_sk menu", "eng_sk /eng_sk_help", "eng_sk /eng_sk_status", "eng_sk /eng_sk_vpn status"):
            self.assertIn(f"`{command}`", instruction)
        self.assertIn("saved project and session preferences, effective settings, and preview results", instruction)
        self.assertIn("Never interpolate prompt text into the shell.", instruction)

    def test_command_name_collision_skips_only_that_entry(self):
        project = self.project('command-collision')
        registry = json.loads((RUNTIME / 'engineering-package.json').read_text())
        commands = set(registry.get('command_skills', []))
        self.assertLessEqual({'eng_sk_help', 'eng_sk_status'}, commands)
        owner = project / '.agents/skills/owner-folder'
        owner.mkdir(parents=True)
        skill = owner / 'SKILL.md'
        skill.write_text('---\nname: "eng_sk_help"\ndescription: Owner skill\n---\nOriginal fixture.\n')
        owner_bytes = skill.read_bytes()
        lock = project / 'skills-lock.json'
        lock.write_text(json.dumps({'version': 2, 'skills': {
            'eng_sk_help': {'source': 'owner-folder', 'sourceType': 'local'},
        }}))
        result, stage = self.install('codex-cli', project, 'command-collision-setup')
        self.assertEqual(set(result['command_skills']), commands - {'eng_sk_help'})
        self.assertEqual(result['command_skill_conflicts'][0]['name'], 'eng_sk_help')
        self.assertEqual(skill.read_bytes(), owner_bytes)
        self.assertEqual(json.loads(lock.read_bytes())['skills']['eng_sk_help']['source'], 'owner-folder')
        self.assertFalse((project / '.agents/skills/eng_sk_help').exists())
        self.assertTrue((project / '.agents/skills/eng_sk_status/agents/openai.yaml').is_file())

    def test_reinstall_after_disable_and_project_isolation_one_off(self):
        a, b = self.project('project-a'), self.project('project-b')
        self.install('codex-cli', a, 'project-a-install', ['engineering-writing'])
        self.install('claude-code', b, 'project-b-install', ['engineering-writing'])
        shared = run([sys.executable, str(SETUP), 'stage', '--client', 'pi', '--project', str(a),
                      '--stage-dir', str(self.root/'project-a-pi-stage'),
                      '--runtime', str(RUNTIME), '--skill', 'engineering-writing'], ok=False)
        self.assertIn('shares this project skill directory', shared.stderr)
        removed_plan, removed = self.disable('codex-cli', a, 'project-a-disable')
        self.assertEqual(removed['status'], 'DISABLED')
        self.assertFalse((a / 'AGENTS.md').exists(), 'setup-created startup file should be removed on disable')
        self.assertTrue((a / '.engineering-skills/runtime').is_dir())
        self.assertTrue((b / '.claude/skills/engineering-writing/SKILL.md').is_file())
        self.assertNotIn('codex-cli', json.loads((a / '.engineering-skills/registry.json').read_text())['clients'])
        # The lockfile keeps the entry of the removed skill. A new setup copies the skill again.
        entry = json.loads((a / 'skills-lock.json').read_text())['skills']['engineering-writing']
        self.assertEqual(entry['sourceType'], 'local')
        self.assertTrue((a / entry['source'] / 'skills/engineering-writing/SKILL.md').is_file())
        self.install('codex-cli', a, 'project-a-reinstall', ['engineering-writing'])
        self.assertTrue((a / '.agents/skills/engineering-writing/SKILL.md').is_file())
        self.assertEqual(removed_plan['scope'], 'project')

    def test_adopt_owner_copy_rebinds_lock_without_replacing_files(self):
        project = self.project('owner-copy-adoption')
        (project / 'AGENTS.md').write_bytes(b'# Owner instructions\r\nKeep these bytes.\r\n')
        owner_bytes = (project / 'AGENTS.md').read_bytes()
        # The owner copied one package skill and one owner skill into the project before the setup.
        shutil.copytree(RUNTIME / 'skills/engineering-writing', project / '.agents/skills/engineering-writing')
        owner_skill = project / '.agents/skills/owner-notes'
        owner_skill.mkdir(parents=True)
        owner_skill.joinpath('SKILL.md').write_text('---\nname: owner-notes\ndescription: Track owner notes.\n---\nKeep these owner notes.\n')
        (project / 'skills-lock.json').write_text(json.dumps(
            {'version': 2, 'skills': {'owner-notes': {'source': 'owner-source', 'sourceType': 'local'}}}, indent=2) + '\n')
        installed = project / '.agents/skills/engineering-writing/SKILL.md'
        raw_bytes = installed.read_bytes()
        raw_lock = (project / 'skills-lock.json').read_bytes()
        owner_lock = json.loads(raw_lock)['skills']['owner-notes']
        owner_installed = project / '.agents/skills/owner-notes/SKILL.md'
        owner_skill_bytes = owner_installed.read_bytes()
        inode = installed.stat().st_ino
        stage = self.root / 'adopt-stage'
        stage_command = [sys.executable, str(SETUP), 'stage', '--client', 'codex-cli',
                         '--project', str(project), '--stage-dir', str(stage),
                         '--runtime', str(RUNTIME), '--skill', 'engineering-writing',
                         '--skill', 'engineering-discussion']
        collision = run(stage_command, ok=False)
        self.assertIn('skill collision', collision.stderr)
        plan = json.loads(run([*stage_command, '--adopt-installed']).stdout)
        self.assertEqual(plan['adopted_paths'], ['.agents/skills/engineering-writing'])
        self.assertNotIn('.agents/skills/engineering-writing', plan['planned_paths'])
        self.assertIn('.agents/skills/engineering-discussion', plan['planned_paths'])
        apply_command = [sys.executable, str(SETUP), 'apply', '--stage-dir', str(stage),
                         '--approval', plan['plan_id']]
        installed.write_bytes(raw_bytes + b'\nOwner edit.\n')
        stale = run(apply_command, ok=False)
        self.assertIn('adopted skill changed since plan', stale.stderr)
        self.assertEqual((project / 'skills-lock.json').read_bytes(), raw_lock)
        self.assertEqual((project / 'AGENTS.md').read_bytes(), owner_bytes)
        self.assertFalse((project / '.engineering-skills').exists())
        installed.write_bytes(raw_bytes)
        result = json.loads(run(apply_command).stdout)
        self.assertEqual(result['status'], 'APPLIED')
        self.assertEqual(installed.read_bytes(), raw_bytes)
        self.assertEqual(installed.stat().st_ino, inode)
        self.assertTrue((project / 'AGENTS.md').read_bytes().startswith(owner_bytes))
        lock = json.loads((project / 'skills-lock.json').read_text())
        self.assertEqual(lock['skills']['owner-notes'], owner_lock)
        self.assertEqual(owner_installed.read_bytes(), owner_skill_bytes)
        for skill in ('engineering-writing', 'engineering-discussion'):
            self.assertEqual(Path(lock['skills'][skill]['source']), Path(result['runtime']))
        self.disable('codex-cli', project, 'adopt-disable')
        self.assertEqual((project / 'AGENTS.md').read_bytes(), owner_bytes)
        self.assertFalse(installed.exists())
        self.assertEqual(owner_installed.read_bytes(), owner_skill_bytes)
        self.install('codex-cli', project, 'adopt-reinstall', ['engineering-writing'])
        self.assertEqual(installed.read_bytes(), raw_bytes)

    def test_bad_approval_stale_plan_and_collision_write_nothing(self):
        project = self.project('guarded')
        stage = self.root / 'guarded-stage'
        staged = run([sys.executable, str(SETUP), 'stage', '--client', 'codex-cli',
                      '--project', str(project), '--stage-dir', str(stage),
                      '--runtime', str(RUNTIME), '--skill', 'engineering-writing'])
        plan = json.loads(staged.stdout)
        bad = run([sys.executable, str(SETUP), 'apply', '--stage-dir', str(stage),
                   '--approval', 'wrong'], ok=False)
        self.assertNotEqual(bad.returncode, 0)
        self.assertFalse((project / 'AGENTS.md').exists())
        (project / 'AGENTS.md').write_text('owner changed after review\n')
        stale = run([sys.executable, str(SETUP), 'apply', '--stage-dir', str(stage),
                     '--approval', plan['plan_id']], ok=False)
        self.assertIn('changed since plan', stale.stderr)
        self.assertEqual((project / 'AGENTS.md').read_text(), 'owner changed after review\n')
        tamper_project = self.project('tamper-plan')
        tamper_stage = self.root / 'tamper-stage'
        staged2 = run([sys.executable, str(SETUP), 'stage', '--client', 'codex-cli',
                       '--project', str(tamper_project), '--stage-dir', str(tamper_stage), '--runtime', str(RUNTIME), '--skill', 'engineering-writing'])
        plan2 = json.loads(staged2.stdout)
        plan_path = tamper_stage / 'plan.json'
        plan2['instruction_file'] = 'OWNER.md'
        plan_path.write_text(json.dumps(plan2))
        tampered = run([sys.executable, str(SETUP), 'apply', '--stage-dir', str(tamper_stage),
                        '--approval', plan2['plan_id']], ok=False)
        self.assertIn('staged plan changed after review', tampered.stderr)
        self.assertFalse((tamper_project / 'OWNER.md').exists())
        shutil.rmtree(tamper_stage)
        collision = self.project('collision')
        existing = collision / '.agents/skills/engineering-writing'
        existing.mkdir(parents=True)
        (existing / 'SKILL.md').write_text('owner skill\n')
        fail = run([sys.executable, str(SETUP), 'stage', '--client', 'codex-cli',
                    '--project', str(collision), '--stage-dir', str(self.root/'collision-stage'), '--runtime', str(RUNTIME), '--skill', 'engineering-writing'], ok=False)
        self.assertIn('skill collision', fail.stderr)
        self.assertEqual((existing / 'SKILL.md').read_text(), 'owner skill\n')
        self.assertFalse((collision / 'AGENTS.md').exists())

    def test_disable_preserves_owner_modified_skill_and_stale_preview(self):
        project = self.project('disable-guard')
        self.install('claude-code', project, 'disable-guard-install', ['engineering-writing'])
        skill = project / '.claude/skills/engineering-writing/SKILL.md'
        skill.write_text(skill.read_text() + '\nOwner addition.\n')
        stage = self.root / 'disable-preview'
        preview = run([sys.executable, str(SETUP), 'stage-disable', '--project', str(project),
                       '--client', 'claude-code', '--stage-dir', str(stage)])
        plan = json.loads(preview.stdout)
        self.assertEqual(plan['removable_skills'], [])
        self.assertTrue(plan['preserve'])
        # A stale startup instruction blocks apply and leaves the skill and registry intact.
        instructions = project / 'CLAUDE.md'
        instructions.write_text(instructions.read_text() + '\nowner edit\n')
        stale = run([sys.executable, str(SETUP), 'apply-disable', '--stage-dir', str(stage),
                     '--approval', plan['plan_id']], ok=False)
        self.assertIn('changed since disable preview', stale.stderr)
        self.assertIn('Owner addition.', skill.read_text())
        self.assertIn('claude-code', json.loads((project/'.engineering-skills/registry.json').read_text())['clients'])

    def test_disable_restores_original_instruction_bytes(self):
        project = self.project('crlf-disable')
        original = b'# Owner policy\r\nKeep the exact line endings.\r\n'
        (project / 'AGENTS.md').write_bytes(original)
        self.install('codex-cli', project, 'crlf-disable-install', ['engineering-writing'])
        self.assertTrue((project / 'AGENTS.md').read_bytes().startswith(original))
        self.disable('codex-cli', project, 'crlf-disable')
        self.assertEqual((project / 'AGENTS.md').read_bytes(), original)

    def test_disable_removal_failure_rolls_back_all_managed_bytes(self):
        project_setup, _ = project_modules()
        project = self.project('disable-rollback')
        self.install('codex-cli', project, 'disable-rollback-install', ['knowledge-search'])
        stage = self.root / 'disable-rollback-stage'
        staged = run([sys.executable, str(SETUP), 'stage-disable', '--project', str(project),
                      '--client', 'codex-cli', '--stage-dir', str(stage)])
        plan = json.loads(staged.stdout)
        paths = [project / 'AGENTS.md', project / '.engineering-skills/registry.json',
                 project / '.engineering-skills/binding.json', project / 'skills-lock.json']
        before = {p.relative_to(project).as_posix(): p.read_bytes() for p in paths}
        skill = project / '.agents/skills/knowledge-search'
        self.assertTrue((skill / 'scripts').is_dir())
        skill_hash = project_setup.tree_hash(skill)
        removed = []

        def partial_rmtree(path, *args, **kwargs):
            # The removal deletes a top file and a file of the subfolder, then fails.
            for name in ('SKILL.md', 'scripts/bind_runtime.py'):
                (Path(path) / name).unlink()
                removed.append(name)
            raise PermissionError(f'removal stopped in {path}')

        argv = ['project_setup.py', 'apply-disable', '--stage-dir', str(stage),
                '--approval', plan['plan_id']]
        error = io.StringIO()
        with unittest.mock.patch.object(sys, 'argv', argv), \
                unittest.mock.patch.object(project_setup.shutil, 'rmtree', partial_rmtree), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(error):
            status = project_setup.main()
        self.assertEqual(status, 2)
        self.assertIn('removal stopped', error.getvalue())
        self.assertEqual(removed, ['SKILL.md', 'scripts/bind_runtime.py'])
        self.assertEqual(project_setup.tree_hash(skill), skill_hash)
        for p in paths:
            self.assertEqual(p.read_bytes(), before[p.relative_to(project).as_posix()])


    def test_code_only_project_routes_without_a_database(self):
        project = self.project('code-only')
        result, _ = self.install('codex-cli', project, 'code-only-stage', ['engineering-writing'])
        runtime = project / result['runtime']
        self.assertFalse(list(runtime.rglob('*.sqlite3')))
        helper = project / '.engineering-skills/run.py'
        route = run([sys.executable, '-B', str(helper), 'scripts/package.py', 'route', 'architect'], cwd=project)
        self.assertEqual(json.loads(route.stdout)['mode'], 'wait')
        self.assertFalse((helper.parent/'data.json').exists())


# Stop the process before the Nth write below the test folder: an interrupted installation reaches no except block.
STOP = '''
import os, sys
from pathlib import Path
adapter, limit, below, *argv = sys.argv[1:]
sys.path.insert(0, adapter)
import project_setup
left = [int(limit)]
def hook(event, args):
    if event == 'open':
        if not isinstance(args[0], (str, os.PathLike)) or not (args[2] or 0) & (os.O_WRONLY | os.O_RDWR): return
    elif event not in ('os.rename', 'os.mkdir', 'os.remove', 'os.rmdir', 'shutil.rmtree'): return
    if not str(args[0]).startswith(below): return
    if left[0] == 0: os._exit(77)
    left[0] -= 1
sys.addaudithook(hook)
sys.argv = ['project_setup.py', *argv]
sys.exit(project_setup.main())
'''


class SmallRuntimeSetup(unittest.TestCase):
    """The lifecycle of one project with a runtime of a few files."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='engineering-skills-small-')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.runtime = self.package('runtime', '1.0.0')
        self.project = self.root / 'project'
        self.project.mkdir()

    def package(self, name, version):
        folder = self.root / name
        files = {'skills/notes/SKILL.md': '---\nname: notes\n---\nWrite notes.\n',
                 'harness/policy.py': 'LIMIT = 1\n', 'kb/table.jsonl': '{}\n',
                 'kb/hello.py': 'import os\nprint(os.environ["ENGINEERING_SKILLS_RUNTIME_STATE"], "ran")\n',
                 'kb/mcp-catalog.json': '{"engineering": "kb/engineering/engineering.sqlite3", "other": "kb/other.sqlite3"}',
                 'installers/multiclient/adapter/run.py': (ROOT / 'adapter/run.py').read_text(),
                 'installers/multiclient/adapter/bind_runtime.py': (ROOT / 'adapter/bind_runtime.py').read_text()}
        for path, text in files.items():
            (folder / path).parent.mkdir(parents=True, exist_ok=True)
            (folder / path).write_text(text)
        (folder / 'engineering-package.json').write_text(json.dumps(
            {'version': version, 'files': [*files, 'engineering-package.json']}))
        return folder

    def setup(self, *args, ok=True):
        return run([sys.executable, '-B', str(SETUP), *map(str, args)], ok=ok)

    def upgrade(self, *args, ok=True):
        return run([sys.executable, '-B', str(ROOT / 'adapter/project_upgrade.py'), *map(str, args)], ok=ok)

    def stage(self, client='claude-code', name='stage'):
        plan = json.loads(self.setup('stage', '--client', client, '--project', self.project,
                                     '--stage-dir', self.root / name, '--runtime', self.runtime).stdout)
        return ['--stage-dir', self.root / name, '--approval', plan['plan_id']]

    def install(self, client='claude-code'):
        return self.setup('apply', *self.stage(client, 'stage-' + client))

    def disable(self, client='claude-code'):
        folder = self.root / ('disable-' + client)
        plan = json.loads(self.setup('stage-disable', '--client', client, '--project', self.project,
                                     '--stage-dir', folder).stdout)
        return self.setup('apply-disable', '--stage-dir', folder, '--approval', plan['plan_id'])

    def move_to(self, runtime, ok=True):
        folder = self.root / ('to-' + runtime.name)
        staged = self.upgrade('stage', '--project', self.project, '--runtime', runtime, '--stage-dir', folder, ok=ok)
        if ok:
            self.upgrade('apply', '--stage-dir', folder, '--approval', json.loads(staged.stdout)['plan_id'])
        return staged

    def content(self):
        """Every path of the project with its bytes, without the time of the installation."""
        rows = {}
        for path in sorted(self.project.rglob('*')):
            data = path.read_bytes() if path.is_file() else None
            if path.name == 'binding.json':
                data = {k: v for k, v in json.loads(data).items() if k != 'installed_at'}
            rows[path.relative_to(self.project).as_posix()] = data
        return rows

    def test_text_around_the_block_survives_disable(self):
        cases = {'claude-code': (b'# Owner\n', b'local note\n', b'# Owner\nlocal note\n'),
                 'codex-cli': (b'# Owner', b'\r\nnote', None), 'kiro': (None, b'note', b'note')}
        for client, (first, note, expected) in cases.items():
            with self.subTest(client=client):
                path = self.project / CLIENTS[client]['instruction_file']
                if first is not None:
                    path.write_bytes(first)
                self.install(client)
                path.write_bytes(path.read_bytes() + note)
                result = json.loads(self.disable(client).stdout)
                self.assertEqual(result['status'], 'DISABLED')
                self.assertIsNone(result['instruction_kept'])
                data = path.read_bytes()
                self.assertNotIn(b'managed block', data)
                self.assertTrue(data.startswith(first or b''))
                self.assertTrue(data.endswith(note))
                if expected is not None:
                    self.assertEqual(data, expected)
                self.assertFalse((self.project / CLIENTS[client]['skills_dir'] / 'notes').exists())

    def test_text_around_the_block_survives_an_upgrade_and_a_disable(self):
        path = self.project / 'CLAUDE.md'
        path.write_bytes(b'# Owner\n')
        self.install()
        path.write_bytes(b'# First line\n' + path.read_bytes() + b'local note\n')
        self.move_to(self.package('newer', '1.1.0'))
        data = path.read_bytes()
        self.assertTrue(data.startswith(b'# First line\n# Owner\n'))
        self.assertTrue(data.endswith(b'--> END\nlocal note\n'))
        self.assertEqual(data.count(b'--> BEGIN'), 1)
        binding = json.loads((self.project / '.engineering-skills/binding.json').read_text())
        self.assertEqual(binding['package_version'], '1.1.0')
        self.assertIn('/1.1.0-', binding['runtime_path'])
        self.disable()
        self.assertEqual(path.read_bytes(), b'# First line\n# Owner\nlocal note\n')

    def test_an_edited_a_repeated_and_an_absent_block_stay_and_the_reply_names_them(self):
        path = self.project / 'CLAUDE.md'
        for case, change, reason in (
                ('edited', lambda data: data.replace(b'Skills', b'Tools', 2)[:-1] + b'x\n', 'managed block'),
                ('one word', lambda data: data.replace(b'BEGIN\n', b'BEGIN\nword '), 'differs from the installed bytes'),
                ('repeated', lambda data: data * 2, '2 start lines'),
                ('absent file', lambda data: None, 'the file is absent')):
            with self.subTest(case=case):
                self.install()
                changed = change(path.read_bytes())
                path.unlink() if changed is None else path.write_bytes(changed)
                refused = self.move_to(self.package('newer', '1.1.0'), ok=False)
                self.assertEqual(refused.returncode, 2)
                self.assertIn('CLAUDE.md', refused.stderr)
                reply = self.disable()
                self.assertIn(reason, json.loads(reply.stdout)['instruction_kept'])
                self.assertEqual(path.read_bytes() if path.exists() else None, changed)
                self.assertFalse((self.project / '.claude/skills/notes').exists())
                self.assertEqual(json.loads((self.project / '.engineering-skills/registry.json').read_text())['clients'], {})
                path.unlink(missing_ok=True)
                for folder in self.root.glob('*-claude-code'):
                    shutil.rmtree(folder)

    def test_a_stop_at_each_write_leaves_a_project_that_one_command_completes(self):
        for client, earlier in (('claude-code', None), ('codex-cli', 'kiro')):
            shutil.rmtree(self.project)
            self.project.mkdir()
            (self.project / CLIENTS[client]['instruction_file']).write_bytes(b'# Owner\r\n')
            if earlier:
                self.install(earlier)
            approval = self.stage(client, 'stage-' + client)
            before = self.content()
            saved = self.root / ('saved-' + client)
            shutil.copytree(self.project, saved / 'project')
            shutil.copytree(self.root / ('stage-' + client), saved / 'stage')

            def reset():
                for name, target in (('project', self.project), ('stage', self.root / ('stage-' + client))):
                    shutil.rmtree(target, ignore_errors=True)
                    shutil.copytree(saved / name, target)

            self.setup('apply', *approval)
            complete = self.content()
            self.assertNotIn('.engineering-skills/setup-journal.json', complete)
            stops = 0
            while True:
                reset()
                stopped = run([sys.executable, '-B', '-c', STOP, str(ROOT / 'adapter'), str(stops), str(self.root),
                               'apply', *map(str, approval)], ok=False)
                if stopped.returncode != 77:
                    self.assertEqual(stopped.returncode, 0, stopped.stderr)
                    break
                with self.subTest(client=client, stop=stops):
                    if self.content() != complete:
                        self.setup('apply', *approval)
                        self.assertEqual(self.content(), complete)
                        reset()
                        run([sys.executable, '-B', '-c', STOP, str(ROOT / 'adapter'), str(stops), str(self.root),
                             'apply', *map(str, approval)], ok=False)
                        self.setup('recover', '--project', self.project)
                        self.assertEqual(self.content(), before)
                stops += 1
            self.assertGreater(stops, 15)

    def test_an_interrupted_setup_names_its_plan_and_keeps_later_edits(self):
        path = self.project / 'CLAUDE.md'
        path.write_bytes(b'# Owner\n')
        approval = self.stage()
        stops = 0
        while True:
            stopped = run([sys.executable, '-B', '-c', STOP, str(ROOT / 'adapter'), str(stops), str(self.root),
                           'apply', *map(str, approval)], ok=False)
            if b'BEGIN' in path.read_bytes():
                break
            self.assertEqual(stopped.returncode, 77)
            self.setup('recover', '--project', self.project)
            stops += 1
        path.write_bytes(path.read_bytes() + b'later note\n')
        for args in (('stage', '--client', 'kiro', '--project', self.project, '--stage-dir', self.root / 'k',
                      '--runtime', self.runtime),
                     ('stage-disable', '--client', 'claude-code', '--project', self.project, '--stage-dir', self.root / 'd')):
            refused = self.setup(*args, ok=False)
            self.assertIn(approval[-1], refused.stderr)
            self.assertIn('project_setup.py recover --project', refused.stderr)
        self.assertEqual(json.loads(self.setup('recover', '--project', self.project).stdout)['status'], 'ROLLED_BACK')
        self.assertEqual(self.content(), {'CLAUDE.md': b'# Owner\nlater note\n'})
        again = json.loads(self.setup('recover', '--project', self.project).stdout)
        self.assertEqual(again['status'], 'UNCHANGED')
        self.assertIn('No interrupted setup', again['message'])

    def test_recovery_keeps_and_names_each_later_edit_of_the_copied_folders(self):
        (self.project / 'CLAUDE.md').write_bytes(b'# Owner\n')
        approval = self.stage()
        skill = '.claude/skills/notes/'
        saved = self.root / 'saved'
        shutil.copytree(self.project, saved)
        stops = 0
        while b'BEGIN' not in (self.project / 'CLAUDE.md').read_bytes():
            shutil.rmtree(self.project)
            shutil.copytree(saved, self.project)
            run([sys.executable, '-B', '-c', STOP, str(ROOT / 'adapter'), str(stops), str(self.root),
                 'apply', *map(str, approval)], ok=False)
            stops += 1
        journal = self.project / '.engineering-skills/setup-journal.json'
        runtime = json.loads(journal.read_text())['runtime'] + '/'
        shutil.rmtree(saved)
        shutil.copytree(self.project, saved)
        original = (self.project / skill / 'SKILL.md').read_bytes()
        edits = {skill + 'SKILL.md': original + b'My line.\n', skill + 'own.md': b'own\n', skill + 'deep/own.md': b'x',
                 runtime + 'harness/policy.py': b'LIMIT = 9\n'}
        for case in ('recover', 'apply', 'journal of an earlier adapter', 'journal and stage of an earlier adapter'):
            with self.subTest(case=case):
                shutil.rmtree(self.project)
                shutil.copytree(saved, self.project)
                for name, data in edits.items():
                    (self.project / name).parent.mkdir(exist_ok=True)
                    (self.project / name).write_bytes(data)
                if 'earlier' in case:
                    record = json.loads(journal.read_text())
                    del record['copied']
                    journal.write_text(json.dumps(record))
                if 'stage' in case:
                    shutil.move(self.root / 'stage', self.root / 'moved')
                if case == 'apply':
                    reply = self.setup('apply', *approval, ok=False)
                    self.assertEqual(reply.returncode, 2)
                    self.assertIn('no writes made', reply.stderr)
                else:
                    reply = self.setup('recover', '--project', self.project)
                    kept = [row['path'] for row in json.loads(reply.stdout)['kept']]
                    if 'stage' in case:
                        self.assertLess(set(edits), set(kept))  # No record tells the edits from the copies.
                    else:
                        self.assertEqual(sorted(kept), sorted(edits))
                present = {name: data for name, data in self.content().items() if data is not None}
                for name, data in edits.items():
                    self.assertEqual(present[name], data)
                    self.assertIn(name + ': ', reply.stderr)
                if 'stage' not in case:
                    self.assertEqual(present, {'CLAUDE.md': b'# Owner\n', **edits})

    def test_a_changed_runtime_file_appears_in_the_next_command(self):
        helper = self.project / '.engineering-skills/run.py'
        binding = self.project / '.engineering-skills/binding.json'
        for client in ('claude-code', 'codex-cli'):
            self.install(client)
        def command():
            return run([sys.executable, '-B', str(helper), 'kb/hello.py'], cwd=self.project)
        reply = command()
        self.assertEqual((reply.stdout, reply.stderr), ('UNCHANGED ran\n', ''))
        record = json.loads(binding.read_text())
        self.assertIn('harness/policy.py', record['code_sha256'])
        self.assertNotIn('kb/table.jsonl', record['code_sha256'])
        runtime = self.project / record['runtime_path']
        (runtime / 'harness/policy.py').write_text('LIMIT = 2\n')
        (runtime / 'skills/notes/SKILL.md').unlink()
        reply = command()
        self.assertEqual(reply.stdout, 'MODIFIED ran\n')
        self.assertIn('2 files of the bound runtime', reply.stderr)
        self.assertIn('harness/policy.py', reply.stderr)
        self.assertIn('skills/notes/SKILL.md (absent)', reply.stderr)
        # A new file can take the place of a module of the standard library.
        (runtime / 'kb/os.py').write_text('raise SystemExit("other module")\n')
        (runtime / 'kb/__pycache__').mkdir()
        (runtime / 'kb/__pycache__/hello.pyc').write_bytes(b'')
        reply = run([sys.executable, '-B', str(helper), 'kb/hello.py'], cwd=self.project, ok=False)
        self.assertIn('3 files of the bound runtime', reply.stderr)
        self.assertIn('kb/os.py (added)', reply.stderr)
        self.assertNotIn('__pycache__', reply.stderr)
        (runtime / 'kb/os.py').unlink()
        # A binding of an earlier installer has no digests: the command runs.
        del record['code_sha256']
        binding.write_text(json.dumps(record))
        reply = command()
        self.assertEqual((reply.stdout, reply.stderr), ('NOT_RECORDED ran\n', ''))

    def test_the_reply_names_the_knowledge_bases_that_the_project_cannot_read(self):
        reply = self.install()
        data = json.loads(reply.stdout)['data']
        self.assertEqual((data['state'], data['readable'], data['unreadable']), ('none', [], ['engineering', 'other']))
        self.assertIn('.engineering-skills/data.json is absent. This project cannot read these knowledge bases: '
                      'engineering, other.', reply.stderr)


if __name__ == '__main__':
    unittest.main()
