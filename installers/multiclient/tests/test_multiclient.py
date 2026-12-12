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
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SETUP = ROOT / 'adapter' / 'project_setup.py'
PACKAGE = ROOT.parents[1]
sys.path.insert(0, str(PACKAGE / 'tests'))
from old_schema import add_runtime_database, needs_old_schema  # noqa: E402


def build_runtime():
    """Build the package archive with scripts/package.py build in a temporary folder and extract it.
    The package holds no database: add_runtime_database adds the database file of the old schema that
    KB_TEST_DB names, else a synthetic database."""
    folder = Path(tempfile.mkdtemp(prefix='engineering-skills-runtime-'))
    atexit.register(shutil.rmtree, folder, True)
    archive = folder / 'engineering-skills.zip'
    subprocess.run([sys.executable, '-B', str(PACKAGE / 'scripts' / 'package.py'), 'build', str(archive)],
                   cwd=PACKAGE, text=True, check=True)
    runtime = folder / 'engineering-skills'
    with zipfile.ZipFile(archive) as package:
        package.extractall(runtime)
    archive.unlink()
    add_runtime_database(runtime)
    return runtime.resolve()


RUNTIME = (Path(os.environ['ENGINEERING_SKILLS_TEST_RUNTIME']).resolve()
           if os.environ.get('ENGINEERING_SKILLS_TEST_RUNTIME') else build_runtime())
CLIENTS = json.loads((ROOT / 'adapter' / 'clients.json').read_text())['clients']


def project_modules():
    """Import project_setup and project_upgrade from the adapter folder."""
    if str(ROOT / 'adapter') not in sys.path:
        sys.path.insert(0, str(ROOT / 'adapter'))
    import project_setup, project_upgrade
    return project_setup, project_upgrade


def run(args, cwd=None, ok=True):
    env = dict(os.environ, DISABLE_TELEMETRY='1', DO_NOT_TRACK='1')
    p = subprocess.run(args, cwd=cwd, env=env, text=True, capture_output=True)
    if ok and p.returncode:
        raise AssertionError(f'{args}: exit {p.returncode}\n{p.stdout}\n{p.stderr}')
    return p


class MultiClientSetup(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='engineering-skills-multi-')
        self.root = Path(self.temp.name)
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

    def test_ambiguous_instruction_blocks_disable_without_writes(self):
        project = self.project('ambiguous-disable')
        self.install('codex-cli', project, 'ambiguous-disable-install', ['engineering-writing'])
        instruction = project / 'AGENTS.md'
        original = instruction.read_text()
        instruction.write_text(original + '\n<!-- Engineering Skills managed block: codex-cli --> BEGIN\n')
        before = (project / '.agents/skills/engineering-writing/SKILL.md').read_bytes()
        stage = self.root / 'ambiguous-disable-stage'
        failed = run([sys.executable, str(SETUP), 'stage-disable', '--project', str(project),
                      '--client', 'codex-cli', '--stage-dir', str(stage)], ok=False)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn('managed instruction block or surrounding bytes changed', failed.stderr)
        self.assertFalse(stage.exists())
        self.assertEqual((project / '.agents/skills/engineering-writing/SKILL.md').read_bytes(), before)
        self.assertIn('codex-cli', json.loads((project/'.engineering-skills/registry.json').read_text())['clients'])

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


    def test_runner_runs_command_and_logs_info_on_database_change(self):
        # This test copies the runner script and the runtime without the setup.
        project = self.project('runner')
        helper = project / '.engineering-skills'
        version = json.loads((RUNTIME / 'engineering-package.json').read_text())['version']
        runtime = helper / 'runtime' / version
        shutil.copytree(RUNTIME, runtime)
        shutil.copy(ROOT / 'adapter' / 'run.py', helper / 'run.py')
        db = runtime / 'kb' / 'engineering' / 'engineering.sqlite3'
        command = [sys.executable, str(helper / 'run.py'), 'scripts/package.py', 'route', 'architect']
        # The key database_sha256 is the key of a binding that an installer wrote before installed_kb_sha256 existed.
        for key in ('database_sha256', 'installed_kb_sha256'):
            binding = {'runtime_path': f'.engineering-skills/runtime/{version}', 'package_version': version,
                       key: hashlib.sha256(db.read_bytes()).hexdigest()}
            (helper / 'binding.json').write_text(json.dumps(binding))
            same = run(command, cwd=project, ok=False)
            self.assertEqual(same.returncode, 0, same.stderr)
            self.assertNotIn('database changed since install', same.stderr)
        with db.open('ab') as f:
            f.write(b'fixture-change')
        changed = run(command, cwd=project, ok=False)
        self.assertEqual(changed.returncode, 0, changed.stderr)
        self.assertIn('INFO database changed since install', changed.stderr)
        self.assertEqual(json.loads(changed.stdout)['role'], 'architect')

    def test_tree_hash_leaves_out_database(self):
        project_setup, _ = project_modules()
        runtime = self.root / 'runtime'
        shutil.copytree(RUNTIME, runtime)
        before = project_setup.tree_hash(runtime)
        before_with_database = project_setup.tree_hash(runtime, with_database=True)
        with (runtime / project_setup.DATABASE).open('ab') as f:
            f.write(b'fixture-change')
        self.assertEqual(project_setup.tree_hash(runtime), before)
        self.assertNotEqual(project_setup.tree_hash(runtime, with_database=True), before_with_database)
        (runtime / 'README.md').write_text('changed')
        self.assertNotEqual(project_setup.tree_hash(runtime), before)

    def stage_and_apply(self, project, client, name):
        folder = self.root / name
        staged = run([sys.executable, str(SETUP), 'stage', '--client', client, '--project', str(project),
                      '--stage-dir', str(folder), '--runtime', str(RUNTIME),
                      '--skill', 'knowledge-search'])
        plan = json.loads(staged.stdout)
        applied = run([sys.executable, str(SETUP), 'apply', '--stage-dir', str(folder),
                       '--approval', plan['plan_id']], cwd=project)
        return plan, staged.stderr + applied.stderr

    @needs_old_schema
    def test_skill_command_runs_and_logs_info_after_database_record_write(self):
        project = self.project('record-write')
        self.stage_and_apply(project, 'claude-code', 'record-write-stage')
        binding = json.loads((project / '.engineering-skills' / 'binding.json').read_text())
        db = project / binding['runtime_path'] / 'kb' / 'engineering' / 'engineering.sqlite3'
        query = json.dumps({'term': 'R-SEH-NTRS-C4-ORDERED', 'method': 'exact', 'kind': 'checklist',
                            'snapshot': 'nasa-tolerance-22'})
        command = [sys.executable, str(project / '.engineering-skills' / 'run.py'),
                   'kb/resources.py', '--db', str(db), 'discover']
        env = dict(os.environ, DISABLE_TELEMETRY='1', DO_NOT_TRACK='1')
        before = subprocess.run(command, cwd=project, env=env, text=True, capture_output=True, input=query)
        self.assertEqual(before.returncode, 0, before.stderr)
        self.assertNotIn('database changed since install', before.stderr)
        # The table namespace is outside the reviewed snapshot digest, so the command accepts the database with the new record.
        with contextlib.closing(sqlite3.connect(db)) as con, con:
            con.execute('INSERT INTO namespace(prefix, iri) VALUES(?, ?)', ('fixture', 'https://example.org/fixture#'))
        self.assertNotEqual(hashlib.sha256(db.read_bytes()).hexdigest(), binding['installed_kb_sha256'])
        after = subprocess.run(command, cwd=project, env=env, text=True, capture_output=True, input=query)
        self.assertEqual(after.returncode, 0, after.stderr)
        self.assertEqual(after.stderr.count('INFO database changed since install'), 1, after.stderr)
        self.assertEqual([hit['id'] for hit in json.loads(after.stdout)], ['R-SEH-NTRS-C4-ORDERED'])

    def test_setup_logs_info_on_database_change_and_records_install(self):
        project = self.project('database-change')
        info = 'INFO database changed since install'

        def stage(client, name):
            folder = self.root / name
            staged = run([sys.executable, str(SETUP), 'stage', '--client', client, '--project', str(project),
                          '--stage-dir', str(folder), '--runtime', str(RUNTIME),
                          '--skill', 'knowledge-search'])
            return folder, json.loads(staged.stdout), staged.stderr

        def apply(folder, plan):
            return run([sys.executable, str(SETUP), 'apply', '--stage-dir', str(folder),
                        '--approval', plan['plan_id']], cwd=project, ok=False)

        folder, plan, _ = stage('claude-code', 'first-stage')
        self.assertNotIn('database_sha256', plan)
        with (folder / 'runtime' / 'kb' / 'engineering' / 'engineering.sqlite3').open('ab') as f:
            f.write(b'staged-change')
        applied = apply(folder, plan)
        self.assertEqual(applied.returncode, 0, applied.stderr)
        self.assertIn(info, applied.stderr)
        binding_path = project / '.engineering-skills' / 'binding.json'
        binding = json.loads(binding_path.read_text())
        db = project / binding['runtime_path'] / 'kb' / 'engineering' / 'engineering.sqlite3'
        self.assertNotIn('database_sha256', binding)
        self.assertEqual(binding['installed_kb_sha256'], hashlib.sha256(db.read_bytes()).hexdigest())
        self.assertNotEqual(binding['installed_kb_sha256'], plan['installed_kb_sha256'])
        self.assertRegex(binding['installed_at'], r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')
        entry = json.loads((project / '.engineering-skills' / 'registry.json').read_text())['clients']['claude-code']
        self.assertEqual((entry['installed_kb_sha256'], entry['installed_at']),
                         (binding['installed_kb_sha256'], binding['installed_at']))
        self.assertNotIn('database_sha256', entry)
        with db.open('ab') as f:
            f.write(b'project-change')
        folder, plan, staged_err = stage('codex-cli', 'second-stage')
        self.assertIn(info, staged_err)
        self.assertEqual(plan['runtime_relative'], binding['runtime_path'])
        applied = apply(folder, plan)
        self.assertEqual(applied.returncode, 0, applied.stderr)
        self.assertIn(info, applied.stderr)
        second = json.loads(binding_path.read_text())
        self.assertEqual((second['installed_kb_sha256'], second['installed_at']),
                         (binding['installed_kb_sha256'], binding['installed_at']))
        self.assertEqual(second['clients'], ['claude-code', 'codex-cli'])
        # Each registry entry records the install of the binding.
        clients = json.loads((project / '.engineering-skills' / 'registry.json').read_text())['clients']
        for name in ('claude-code', 'codex-cli'):
            self.assertEqual((clients[name]['installed_kb_sha256'], clients[name]['installed_at']),
                             (second['installed_kb_sha256'], second['installed_at']))
        _, project_upgrade = project_modules()
        self.assertEqual(sorted(project_upgrade.installed_clients(project, second, Path(second['runtime_path']))),
                         ['claude-code', 'codex-cli'])

    def test_setup_keeps_runtime_name_of_binding_with_database_checksum(self):
        # A binding written before the runtime folder checksum left out the database names the runtime
        # folder with the checksum with the database and holds the key database_sha256.
        project_setup, project_upgrade = project_modules()
        project = self.project('legacy-binding')
        self.stage_and_apply(project, 'claude-code', 'first-stage')
        state = project / '.engineering-skills'
        binding = json.loads((state / 'binding.json').read_text())
        runtime = project / binding['runtime_path']
        legacy_tree = project_setup.tree_hash(runtime, with_database=True)
        legacy = runtime.with_name(binding['package_version'] + '-' + legacy_tree[:12])
        self.assertNotEqual(legacy, runtime)
        runtime.rename(legacy)
        legacy_rel = legacy.relative_to(project).as_posix()
        database = binding.pop('installed_kb_sha256')
        binding.pop('installed_at')
        binding.update(runtime_path=legacy_rel, database_sha256=database)
        (state / 'binding.json').write_text(json.dumps(binding, indent=2) + '\n')
        registry = json.loads((state / 'registry.json').read_text())
        entry = registry['clients']['claude-code']
        entry.pop('installed_kb_sha256'); entry.pop('installed_at')
        entry.update(runtime_tree_sha256=legacy_tree, database_sha256=database)
        (state / 'registry.json').write_text(json.dumps(registry, indent=2) + '\n')
        before = project_setup.utc_now()
        plan, log = self.stage_and_apply(project, 'codex-cli', 'second-stage')
        self.assertEqual(plan['runtime_relative'], legacy_rel)
        self.assertNotIn('database changed since install', log)
        self.assertEqual(sorted(p.name for p in (state / 'runtime').iterdir()), [legacy.name])
        migrated = json.loads((state / 'binding.json').read_text())
        self.assertNotIn('database_sha256', migrated)
        self.assertEqual(migrated['installed_kb_sha256'], database)
        # The migrated binding has no install time, so installed_at gives the time of the migration.
        self.assertGreaterEqual(migrated['installed_at'], before)
        codex = json.loads((state / 'registry.json').read_text())['clients']['codex-cli']
        self.assertEqual((codex['installed_kb_sha256'], codex['installed_at']),
                         (migrated['installed_kb_sha256'], migrated['installed_at']))
        self.assertEqual(sorted(project_upgrade.installed_clients(project, migrated, Path(legacy_rel))),
                         ['claude-code', 'codex-cli'])

if __name__ == '__main__':
    unittest.main(verbosity=2)
