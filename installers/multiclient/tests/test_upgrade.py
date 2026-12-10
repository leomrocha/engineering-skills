"""Upgrade regressions using the shipped Codex installer and pinned Skills CLI."""
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from test_multiclient import CLI, ROOT, RUNTIME

UPGRADE = ROOT / 'adapter/project_upgrade.py'
LEGACY = ROOT.parent / 'codex-cli/adapter/setup.py'
BASELINE = Path(os.environ.get('ENGINEERING_SKILLS_TEST_BASELINE', RUNTIME)).resolve()
VERSION = json.loads((RUNTIME / 'engineering-package.json').read_text())['version']


class ProjectUpgradeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='engineering-project-upgrade-')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.project = self.root / 'project'
        self.project.mkdir()
        (self.project / 'AGENTS.md').write_bytes(b'# Owner instructions\n\nRetain this text.\n')
        (self.project / 'private.txt').write_bytes(b'owner file\r\n')
        private = self.project / '.engineering-skills/private'
        private.mkdir(mode=0o700,parents=True)
        self.marker = private / 'fixture-marker.txt'
        self.secret = b'B7_CANDIDATE_' + b'PRIVATE_MARKER_M24_V1'
        self.marker.write_bytes(self.secret)
        unrelated = self.root / 'unrelated'
        shutil.copytree(ROOT / 'tests/fixtures/unrelated', unrelated)
        self.call(CLI, 'add', unrelated, '--agent',
                  'codex', '--copy', '--yes', node=True)
        setup = self.root / 'legacy'
        self.call(LEGACY, 'stage', '--project', self.project, '--stage-dir', setup,
                  '--runtime', BASELINE, '--skill', 'engineering-discussion')
        plan = json.loads((setup / 'plan.json').read_text())
        self.call(LEGACY, 'apply', '--stage-dir', setup, '--approval', plan['plan_id'], '--cli', CLI)
        self.stage = self.root / 'update'
        self.binding = self.project / '.engineering-skills/binding.json'
        self.lock = self.project / 'skills-lock.json'
        self.skill = self.project / '.agents/skills/engineering-discussion/SKILL.md'

    def call(self, tool, *args, node=False, ok=True, cwd=None):
        result = subprocess.run(
            ['node' if node else sys.executable, str(tool), *map(str, args)],
            cwd=cwd or self.project, capture_output=True, text=True,
            env=dict(os.environ, DISABLE_TELEMETRY='1', DO_NOT_TRACK='1'),
        )
        self.assertEqual(result.returncode == 0, ok, result.stderr + result.stdout)
        return result

    def preview(self, runtime=RUNTIME, ok=True):
        return self.call(UPGRADE, 'stage', '--project', self.project,
                         '--stage-dir', self.stage, '--runtime', runtime, '--cli', CLI, ok=ok)

    def update(self, action, ok=True):
        plan = json.loads((self.stage / 'plan.json').read_text())
        return self.call(UPGRADE, action, '--stage-dir', self.stage,
                         '--approval', plan['plan_id'], ok=ok)

    def test_legacy_upgrade_restore_lock_and_rollback(self):
        before = {p: p.read_bytes() for p in (self.binding, self.lock, self.skill, self.project / 'AGENTS.md')}
        old_version = json.loads(before[self.binding])['package_version']
        unrelated = json.loads(self.lock.read_text())['skills']['owner-unrelated']
        self.preview()
        self.assertEqual(before[self.binding], self.binding.read_bytes())
        self.update('apply')
        binding = json.loads(self.binding.read_text())
        self.assertEqual(['codex-cli'], binding['clients'])
        self.assertEqual(binding['package_version'], VERSION)
        if BASELINE != RUNTIME:
            self.assertNotEqual(old_version, VERSION)
        self.assertEqual(self.marker.read_bytes(), self.secret)
        self.assertEqual(unrelated, json.loads(self.lock.read_text())['skills']['owner-unrelated'])
        self.assertIn(b'codex-cli --> BEGIN', (self.project / 'AGENTS.md').read_bytes())
        isolated = self.root / 'lock-restore'
        shutil.copytree(self.project, isolated)
        shutil.rmtree(isolated / '.agents/skills/engineering-discussion')
        self.call(CLI, 'install', '--skill', 'engineering-discussion', '--agent', 'codex',
                  '--yes', '--frozen-lockfile', node=True, cwd=isolated)
        self.assertEqual(self.skill.read_bytes(), (isolated / self.skill.relative_to(self.project)).read_bytes())
        self.update('rollback')
        for path, data in before.items():
            self.assertEqual(data, path.read_bytes())
        self.assertEqual(b'owner file\r\n', (self.project / 'private.txt').read_bytes())
        self.assertEqual(self.marker.read_bytes(), self.secret)

    def test_conflicts_abort_and_interrupted_update_recovers(self):
        self.preview()
        original = self.binding.read_bytes()
        self.binding.write_bytes(b'owner edit\n')
        self.assertIn('managed path changed', self.update('apply', ok=False).stderr)
        self.assertEqual(b'owner edit\n', self.binding.read_bytes())
        self.binding.write_bytes(original)
        before = self.lock.read_bytes()
        plan = json.loads((self.stage / 'plan.json').read_text())
        journal = self.project / '.engineering-skills/update-journal.json'
        journal.write_text(json.dumps({'plan_id': plan['plan_id'], 'in_flight': ['skills-lock.json']}))
        self.lock.write_bytes((self.stage / 'after/skills-lock.json').read_bytes())
        self.update('recover')
        self.assertEqual(before, self.lock.read_bytes())
        self.assertFalse(journal.exists())
        self.update('apply')
        self.update('rollback')
        self.skill.write_bytes(b'Edited skill\n')
        self.stage = self.root / 'edited-project'
        self.assertIn('installed skill changed', self.preview(ok=False).stderr)
        self.assertEqual(b'Edited skill\n', self.skill.read_bytes())

    def test_registered_client_update_changes_version(self):
        self.preview()
        self.update('apply')
        claude_file = self.project / 'CLAUDE.md'
        owner_text = b'# Claude owner instructions\r\n\r\nRetain this text.\r\n'
        claude_file.write_bytes(owner_text)
        claude_stage = self.root / 'claude-setup'
        setup = ROOT / 'adapter/project_setup.py'
        staged = self.call(setup, 'stage', '--client', 'claude-code',
                           '--project', self.project, '--stage-dir', claude_stage,
                           '--runtime', RUNTIME, '--cli', CLI, '--skill', 'engineering-writing')
        approval = json.loads(staged.stdout)['plan_id']
        self.call(setup, 'apply', '--stage-dir', claude_stage, '--approval', approval, '--cli', CLI)
        previous = json.loads(self.binding.read_text())
        previous_claude = claude_file.read_bytes()
        runtime = self.root / 'new-runtime'
        shutil.copytree(RUNTIME, runtime)
        manifest = runtime / 'engineering-package.json'
        package = json.loads(manifest.read_text())
        major, minor, patch = (int(part) for part in VERSION.split('.'))
        new_version = f'{major}.{minor}.{patch+1}'
        package['version'] = new_version
        manifest.write_text(json.dumps(package))
        self.stage = self.root / 'second-update'
        self.preview(runtime)
        self.update('apply')
        self.assertEqual(new_version, json.loads(self.binding.read_text())['package_version'])
        registry = json.loads((self.project / '.engineering-skills/registry.json').read_text())
        self.assertEqual({'codex-cli': new_version, 'claude-code': new_version},
                         {name: item['package_version'] for name, item in registry['clients'].items()})
        self.assertTrue(claude_file.read_bytes().startswith(owner_text))
        self.update('rollback')
        self.assertEqual(previous, json.loads(self.binding.read_text()))
        self.assertEqual(previous_claude, claude_file.read_bytes())


SETUP = ROOT / 'adapter/project_setup.py'
# OLD_RUNNER: the runtime helper run.py that the installers wrote before the runner wrote an INFO line on a database change.
OLD_RUNNER = ROOT / 'tests/fixtures/run-before-info-log.py'
INFO_DATABASE = 'INFO database changed since install'


def lock_cli(root):
    """Write a Node.js script that replaces the Skills CLI.

    The script prints the pinned version, copies each selected skill and writes
    a lockfile entry with the project-relative runtime path for each skill.
    """
    cli = root / 'lock-skills.cjs'
    cli.write_text(
        "const fs=require('fs'),path=require('path');const a=process.argv.slice(2);\n"
        "if(a[0]==='--version'){console.log('1.10.0');process.exit(0);}\n"
        "if(a[0]!=='add'){process.exit(1);}\n"
        "const dir={'claude-code':'.claude/skills'}[a[a.indexOf('--agent')+1]]||'.agents/skills';\n"
        "const file=path.join(process.cwd(),'skills-lock.json');\n"
        "const lock=fs.existsSync(file)?JSON.parse(fs.readFileSync(file,'utf8')):{version:2,skills:{}};\n"
        "a.forEach((v,i)=>{if(v==='--skill'){const n=a[i+1];"
        "fs.cpSync(path.join(a[1],'skills',n),path.join(process.cwd(),dir,n),{recursive:true});"
        "lock.skills[n]={source:path.relative(process.cwd(),a[1]),sourceType:'local'};}});\n"
        "fs.writeFileSync(file,JSON.stringify(lock,null,2)+'\\n');\n")
    return cli


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class DatabaseChoiceUpgradeTests(unittest.TestCase):
    """Upgrade tests with a Node.js script in place of the Skills CLI."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='engineering-database-choice-')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.cli = lock_cli(self.root)
        self.binding = None

    def call(self, tool, *args, ok=True):
        # stdin is not a terminal, so the upgrade asks no question.
        result = subprocess.run([sys.executable, str(tool), *map(str, args)], cwd=self.root,
                                capture_output=True, text=True, stdin=subprocess.DEVNULL,
                                env=dict(os.environ, DISABLE_TELEMETRY='1', DO_NOT_TRACK='1'))
        self.assertEqual(result.returncode == 0, ok, result.stderr + result.stdout)
        return result

    def install(self, project, client, name):
        stage = self.root / name
        staged = self.call(SETUP, 'stage', '--client', client, '--project', project, '--stage-dir', stage,
                           '--runtime', RUNTIME, '--cli', self.cli, '--skill', 'knowledge-search')
        plan = json.loads(staged.stdout)
        applied = self.call(SETUP, 'apply', '--stage-dir', stage, '--approval', plan['plan_id'], '--cli', self.cli)
        return staged.stderr + applied.stderr

    def installed_project(self, name):
        project = self.root / name
        project.mkdir()
        self.install(project, 'codex-cli', name + '-setup')
        return project

    def new_runtime(self):
        """Copy the package runtime with the next patch version and another package database."""
        runtime = self.root / 'new-runtime'
        if not runtime.exists():
            shutil.copytree(RUNTIME, runtime)
            manifest = runtime / 'engineering-package.json'
            package = json.loads(manifest.read_text())
            major, minor, patch = (int(part) for part in VERSION.split('.'))
            package['version'] = f'{major}.{minor}.{patch + 1}'
            manifest.write_text(json.dumps(package))
            with (runtime / 'kb/engineering/engineering.sqlite3').open('ab') as f:
                f.write(b'new-package-rows')
        return runtime

    def runtime_db(self, project):
        binding = json.loads((project / '.engineering-skills/binding.json').read_text())
        return project / binding['runtime_path'] / 'kb/engineering/engineering.sqlite3'

    def upgrade(self, project, name, *options):
        stage = self.root / name
        staged = self.call(UPGRADE, 'stage', '--project', project, '--stage-dir', stage,
                           '--runtime', self.new_runtime(), '--cli', self.cli, *options)
        plan = json.loads(staged.stdout)
        self.call(UPGRADE, 'apply', '--stage-dir', stage, '--approval', plan['plan_id'])
        return plan, staged.stderr

    def changed_project(self, name):
        """Install a project, then change its database as a user does."""
        project = self.installed_project(name)
        before = json.loads((project / '.engineering-skills/binding.json').read_text())
        with self.runtime_db(project).open('ab') as f:
            f.write(b'user-change')
        return project, before, self.runtime_db(project).read_bytes()

    def test_override_gives_new_runtime_the_package_database(self):
        project, before, _ = self.changed_project('override')
        plan, log = self.upgrade(project, 'override-update', '--database', 'override')
        self.assertIn(INFO_DATABASE, log)
        self.assertEqual((plan['database_changed'], plan['database_choice']), (True, 'override'))
        binding = json.loads((project / '.engineering-skills/binding.json').read_text())
        package_db = sha(self.new_runtime() / 'kb/engineering/engineering.sqlite3')
        self.assertEqual(sha(self.runtime_db(project)), package_db)
        self.assertEqual(binding['installed_kb_sha256'], package_db)
        self.assertNotEqual(binding['runtime_path'], before['runtime_path'])
        # The previous runtime folder keeps the database of the user.
        self.assertTrue((project / before['runtime_path'] / 'kb/engineering/engineering.sqlite3').is_file())

    def test_leave_gives_new_runtime_the_current_database(self):
        project, before, user_db = self.changed_project('leave')
        plan, log = self.upgrade(project, 'leave-update', '--database', 'leave')
        self.assertIn(INFO_DATABASE, log)
        self.assertEqual((plan['database_changed'], plan['database_choice']), (True, 'leave'))
        binding = json.loads((project / '.engineering-skills/binding.json').read_text())
        self.assertNotEqual(binding['runtime_path'], before['runtime_path'])
        self.assertEqual(self.runtime_db(project).read_bytes(), user_db)
        self.assertEqual(plan['runtime_database_sha256'], sha(self.runtime_db(project)))
        self.assertEqual((binding['installed_kb_sha256'], binding['installed_at']),
                         (before['installed_kb_sha256'], before['installed_at']))
        registry = json.loads((project / '.engineering-skills/registry.json').read_text())
        self.assertEqual({(e['installed_kb_sha256'], e['installed_at']) for e in registry['clients'].values()},
                         {(before['installed_kb_sha256'], before['installed_at'])})

    def test_update_choice_calls_update_kbs(self):
        project, before, user_db = self.changed_project('update')
        plan, log = self.upgrade(project, 'update-update', '--database', 'update')
        self.assertIn(INFO_DATABASE, log)
        self.assertEqual((plan['database_changed'], plan['database_choice']), (True, 'update'))
        self.assertIn('update-kbs', log)
        self.assertEqual(plan['runtime_database_sha256'], sha(self.runtime_db(project)))
        binding = json.loads((project / '.engineering-skills/binding.json').read_text())
        self.assertEqual((binding['installed_kb_sha256'], binding['installed_at']),
                         (before['installed_kb_sha256'], before['installed_at']))

    def test_unchanged_database_asks_nothing_and_takes_package_database(self):
        project = self.installed_project('unchanged')
        plan, log = self.upgrade(project, 'unchanged-update')
        self.assertNotIn(INFO_DATABASE, log)
        self.assertEqual((plan['database_changed'], plan['database_choice']), (False, None))
        self.assertEqual(sha(self.runtime_db(project)), sha(self.new_runtime() / 'kb/engineering/engineering.sqlite3'))

    def test_question_maps_answers_to_choices(self):
        from test_multiclient import project_modules
        _, project_upgrade = project_modules()

        class Terminal(io.StringIO):
            def isatty(self):
                return True

        cases = {'1\n': 'update', '2\n': 'override', '3\n': 'leave', 'leave\n': 'leave',
                 '\n': 'update', '': 'update', 'x\n2\n': 'override'}
        for answer, choice in cases.items():
            with self.subTest(answer=answer):
                question = io.StringIO()
                with mock.patch.object(sys, 'stdin', Terminal(answer)), mock.patch.object(sys, 'stderr', question):
                    self.assertEqual(project_upgrade.ask_database_choice(SimpleNamespace(database=None)), choice)
                self.assertIn('The database changed since install', question.getvalue())
        with mock.patch.object(sys, 'stdin', io.StringIO('2\n')):
            self.assertEqual(project_upgrade.ask_database_choice(SimpleNamespace(database=None)), 'update')
        self.assertEqual(project_upgrade.ask_database_choice(SimpleNamespace(database='leave')), 'leave')

    def old_runner_project(self, name, record_helper):
        """Install a project, then put the runtime helper of before the INFO line in place.

        record_helper True: the binding records the checksum of that helper, as its install wrote it.
        record_helper False: the binding has no helper checksum, so the scripts compare with the current helper.
        """
        project = self.installed_project(name)
        state = project / '.engineering-skills'
        shutil.copy(OLD_RUNNER, state / 'run.py')
        binding = json.loads((state / 'binding.json').read_text())
        if record_helper:
            binding['runtime_helper_sha256'] = sha(OLD_RUNNER)
        else:
            binding.pop('runtime_helper_sha256')
        (state / 'binding.json').write_text(json.dumps(binding, indent=2) + '\n')
        return project

    def test_setup_and_upgrade_replace_runner_of_before_info_line(self):
        current = sha(ROOT / 'adapter/run.py')
        self.assertNotEqual(sha(OLD_RUNNER), current)
        for record_helper in (True, False):
            with self.subTest(record_helper=record_helper):
                project = self.old_runner_project(f'setup-runner-{record_helper}', record_helper)
                log = self.install(project, 'claude-code', f'setup-runner-{record_helper}-second')
                self.assertIn('INFO runtime helper replaced with the current version', log)
                self.assertEqual(sha(project / '.engineering-skills/run.py'), current)
                binding = json.loads((project / '.engineering-skills/binding.json').read_text())
                self.assertEqual(binding['runtime_helper_sha256'], current)
                project = self.old_runner_project(f'upgrade-runner-{record_helper}', record_helper)
                _, log = self.upgrade(project, f'upgrade-runner-{record_helper}-update')
                self.assertIn('INFO runtime helper differs from the current version', log)
                self.assertEqual(sha(project / '.engineering-skills/run.py'), current)
