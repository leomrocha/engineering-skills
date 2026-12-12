"""Upgrade regressions of the multi-client setup. The Python installer of the multi-client setup installs each test project."""
from contextlib import closing
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from test_multiclient import ROOT, RUNTIME, needs_old_schema, project_modules

sys.path.insert(0, str(ROOT.parent.parent / 'kb'))
import row_write  # noqa: E402

UPGRADE = ROOT / 'adapter/project_upgrade.py'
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
        # The owner skill owner-unrelated and its lockfile entry exist before the setup.
        # Python writes them, so the test needs no Skills CLI.
        project_setup, _ = project_modules()
        shutil.copytree(ROOT / 'tests/fixtures/unrelated', self.project / '.agents/skills/owner-unrelated')
        (self.project / 'skills-lock.json').write_text(json.dumps(
            {'version': project_setup.LOCK_VERSION,
             'skills': {'owner-unrelated': {'source': 'owner-unrelated', 'sourceType': 'local'}}}, indent=2) + '\n')
        # The update needs a runtime folder that differs from RUNTIME. A copy of RUNTIME with a changed
        # README.md gives the same version and another runtime folder checksum.
        baseline = BASELINE
        if baseline == RUNTIME:
            baseline = self.root / 'baseline'
            shutil.copytree(RUNTIME, baseline)
            with (baseline / 'README.md').open('ab') as f:
                f.write(b'\nBaseline fixture.\n')
        # The Python installer of the multi-client setup installs the Codex CLI client.
        setup = self.root / 'setup'
        staged = self.call(SETUP, 'stage', '--client', 'codex-cli', '--project', self.project,
                           '--stage-dir', setup, '--runtime', baseline, '--skill', 'engineering-discussion')
        self.call(SETUP, 'apply', '--stage-dir', setup, '--approval', json.loads(staged.stdout)['plan_id'])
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
                         '--stage-dir', self.stage, '--runtime', runtime, ok=ok)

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
        # The lockfile entry names the new runtime folder, so the skill folder can come back from it.
        isolated = self.root / 'lock-restore'
        shutil.copytree(self.project, isolated)
        shutil.rmtree(isolated / '.agents/skills/engineering-discussion')
        entry = json.loads((isolated / 'skills-lock.json').read_text())['skills']['engineering-discussion']
        self.assertEqual(entry['sourceType'], 'local')
        shutil.copytree(isolated / entry['source'] / 'skills/engineering-discussion',
                        isolated / '.agents/skills/engineering-discussion')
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
                           '--runtime', RUNTIME, '--skill', 'engineering-writing')
        approval = json.loads(staged.stdout)['plan_id']
        self.call(setup, 'apply', '--stage-dir', claude_stage, '--approval', approval)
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


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class DatabaseChoiceUpgradeTests(unittest.TestCase):
    """Upgrade tests of the database choice. The setup copies the skill folders with Python."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='engineering-database-choice-')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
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
                           '--runtime', RUNTIME, '--skill', 'knowledge-search')
        plan = json.loads(staged.stdout)
        applied = self.call(SETUP, 'apply', '--stage-dir', stage, '--approval', plan['plan_id'])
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
                           '--runtime', self.new_runtime(), *options)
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
        self.assertIn('INFO update-kbs: ', log)
        self.assertEqual(plan['runtime_database_sha256'], sha(self.runtime_db(project)))
        # The binding records the merged database and the next install time of update-kbs.
        binding = json.loads((project / '.engineering-skills/binding.json').read_text())
        self.assertEqual(binding['installed_kb_sha256'], sha(self.runtime_db(project)))
        self.assertRegex(binding['installed_at'], r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')
        self.assertGreater(binding['installed_at'], before['installed_at'])

    def document_keys(self, project):
        with closing(sqlite3.connect(self.runtime_db(project))) as db:
            return [r[0] for r in db.execute('SELECT document_id FROM source_document ORDER BY document_id LIMIT 2')]

    @staticmethod
    def set_title(path, key, title):
        with closing(sqlite3.connect(path)) as db, db:
            row_write.write(db, 'source_document', changes={'title': title}, where='document_id=?', params=(key,))

    def row_runtime(self, name, key):
        """Copy the package runtime with the next patch version. The package database gets the new row
        DOC-NEW-PACKAGE and the title 'Package title' in the row key."""
        runtime = self.root / name
        shutil.copytree(RUNTIME, runtime)
        manifest = runtime / 'engineering-package.json'
        package = json.loads(manifest.read_text())
        major, minor, patch = (int(part) for part in VERSION.split('.'))
        package['version'] = f'{major}.{minor}.{patch + 1}'
        manifest.write_text(json.dumps(package))
        with closing(sqlite3.connect(runtime / 'kb/engineering/engineering.sqlite3')) as db, db:
            row_write.write(db, 'source_document', ('DOC-NEW-PACKAGE', 'Issuer', 'New package document'))
        self.set_title(runtime / 'kb/engineering/engineering.sqlite3', key, 'Package title')
        return runtime

    @needs_old_schema
    def test_default_without_answer_runs_update_kbs(self):
        """No option --database and no terminal: the upgrade runs update-kbs on the changed database."""
        project = self.installed_project('default')
        before = json.loads((project / '.engineering-skills/binding.json').read_text())
        key = self.document_keys(project)[0]
        self.set_title(self.runtime_db(project), key, 'User title')
        runtime = self.row_runtime('default-runtime', key)
        stage, plan, log = self.stage_only(project, 'default-update', runtime=runtime)
        self.call(UPGRADE, 'apply', '--stage-dir', stage, '--approval', plan['plan_id'])
        self.assertEqual((plan['database_changed'], plan['database_choice']), (True, 'update'))
        self.assertIn('INFO update-kbs: 1 rows added, 0 rows updated, 1 rows that the user changed kept, 1 conflicts', log)
        self.assertIn(f'INFO update-kbs conflict: source_document {{"document_id": "{key}"}}', log)
        with closing(sqlite3.connect(self.runtime_db(project))) as db:
            titles = dict(db.execute('SELECT document_id,title FROM source_document WHERE document_id IN (?,?)',
                                     (key, 'DOC-NEW-PACKAGE')))
        self.assertEqual(titles, {key: 'User title', 'DOC-NEW-PACKAGE': 'New package document'})
        binding = json.loads((project / '.engineering-skills/binding.json').read_text())
        self.assertNotEqual(binding['runtime_path'], before['runtime_path'])
        self.assertEqual(binding['installed_kb_sha256'], sha(self.runtime_db(project)))
        self.assertGreater(binding['installed_at'], before['installed_at'])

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

    def runtime_copy(self, name, version, file_change):
        """Copy the package runtime with the version, another package database and one more changed file."""
        runtime = self.root / name
        shutil.copytree(RUNTIME, runtime)
        manifest = runtime / 'engineering-package.json'
        package = json.loads(manifest.read_text())
        package['version'] = version
        manifest.write_text(json.dumps(package))
        with (runtime / 'kb/engineering/engineering.sqlite3').open('ab') as f:
            f.write(b'other-package-rows')
        if file_change:
            with (runtime / 'installers/multiclient/README.md').open('ab') as f:
                f.write(b'\nChanged runtime file.\n')
        return runtime

    def stage_only(self, project, name, *options, runtime=None, ok=True):
        stage = self.root / name
        staged = self.call(UPGRADE, 'stage', '--project', project, '--stage-dir', stage,
                           '--runtime', runtime or self.new_runtime(), *options, ok=ok)
        return stage, (json.loads(staged.stdout) if ok else None), staged.stderr

    def test_registry_entry_with_other_database_checksum_writes_info_line(self):
        project = self.installed_project('registry')
        registry_path = project / '.engineering-skills/registry.json'
        registry = json.loads(registry_path.read_text())
        registry['clients']['codex-cli']['installed_kb_sha256'] = '0' * 64
        registry_path.write_text(json.dumps(registry, indent=2) + '\n')
        _, log = self.upgrade(project, 'registry-update')
        self.assertIn('INFO database changed since install: registry entry codex-cli records another database checksum', log)
        binding = json.loads((project / '.engineering-skills/binding.json').read_text())
        self.assertEqual(binding['package_version'], json.loads((self.new_runtime() / 'engineering-package.json').read_text())['version'])

    def test_same_version_with_other_package_database_updates(self):
        project = self.installed_project('same-version')
        before = json.loads((project / '.engineering-skills/binding.json').read_text())
        runtime = self.runtime_copy('same-version-runtime', VERSION, file_change=True)
        stage, plan, _ = self.stage_only(project, 'same-version-update', runtime=runtime)
        self.assertNotEqual(plan['old_database_sha256'], plan['new_database_sha256'])
        self.assertEqual((plan['old_version'], plan['new_version']), (VERSION, VERSION))
        self.call(UPGRADE, 'apply', '--stage-dir', stage, '--approval', plan['plan_id'])
        binding = json.loads((project / '.engineering-skills/binding.json').read_text())
        self.assertNotEqual(binding['runtime_path'], before['runtime_path'])
        self.assertEqual(sha(self.runtime_db(project)), sha(runtime / 'kb/engineering/engineering.sqlite3'))

    def test_validation_stop_comes_before_database_question(self):
        project, _, _ = self.changed_project('older')
        runtime = self.runtime_copy('older-runtime', '0.0.0', file_change=False)
        _, _, log = self.stage_only(project, 'older-update', runtime=runtime, ok=False)
        self.assertIn('update requires the same or a newer package version', log)
        self.assertNotIn('database choice for the new runtime folder', log)

    @needs_old_schema
    def test_database_write_between_stage_and_apply_reaches_new_runtime(self):
        for choice in ('leave', 'update'):
            with self.subTest(choice=choice):
                if choice == 'leave':
                    project, _, _ = self.changed_project('late-' + choice)
                    stage, plan, _ = self.stage_only(project, f'late-{choice}-update', '--database', choice)
                    with self.runtime_db(project).open('ab') as f:
                        f.write(b'write-after-stage')
                else:
                    # update: a user row change before stage, a package database with new rows, and a second user
                    # row change after stage.
                    project = self.installed_project('late-' + choice)
                    key, late_key = self.document_keys(project)
                    self.set_title(self.runtime_db(project), key, 'User title')
                    runtime = self.row_runtime(f'late-{choice}-runtime', key)
                    stage, plan, _ = self.stage_only(project, f'late-{choice}-update', '--database', choice,
                                                     runtime=runtime)
                    self.set_title(self.runtime_db(project), late_key, 'Title after stage')
                current = self.runtime_db(project).read_bytes()
                applied = self.call(UPGRADE, 'apply', '--stage-dir', stage, '--approval', plan['plan_id'])
                self.assertIn('INFO database changed since stage; the new runtime folder gets the current database',
                              applied.stderr)
                if choice == 'leave':
                    self.assertEqual(self.runtime_db(project).read_bytes(), current)
                else:
                    # update: apply runs update-kbs again on the current database.
                    self.assertIn('INFO update-kbs: 1 rows added', applied.stderr)
                    with closing(sqlite3.connect(self.runtime_db(project))) as db:
                        titles = dict(db.execute('SELECT document_id,title FROM source_document WHERE document_id '
                                                 'IN (?,?,?)', (key, late_key, 'DOC-NEW-PACKAGE')))
                    self.assertEqual(titles, {key: 'User title', late_key: 'Title after stage',
                                              'DOC-NEW-PACKAGE': 'New package document'})
                self.call(UPGRADE, 'rollback', '--stage-dir', stage, '--approval', plan['plan_id'])
                self.assertEqual(self.runtime_db(project).read_bytes(), current)

    def test_database_write_between_stage_and_apply_with_package_database_writes_info_line(self):
        project = self.installed_project('late-package')
        before = json.loads((project / '.engineering-skills/binding.json').read_text())
        stage, plan, _ = self.stage_only(project, 'late-package-update')
        old_db = self.runtime_db(project)
        with old_db.open('ab') as f:
            f.write(b'write-after-stage')
        current = old_db.read_bytes()
        applied = self.call(UPGRADE, 'apply', '--stage-dir', stage, '--approval', plan['plan_id'])
        self.assertIn('INFO database changed since stage; the previous runtime folder', applied.stderr)
        self.assertEqual(sha(self.runtime_db(project)), sha(self.new_runtime() / 'kb/engineering/engineering.sqlite3'))
        self.assertEqual((project / before['runtime_path'] / 'kb/engineering/engineering.sqlite3').read_bytes(), current)

    def test_apply_stops_on_changed_staged_database(self):
        project, _, _ = self.changed_project('tampered')
        stage, plan, _ = self.stage_only(project, 'tampered-update', '--database', 'leave')
        new_runtime = next(row['path'] for row in plan['paths'] if row['path'].startswith('.engineering-skills/runtime/'))
        with (stage / 'after' / new_runtime / 'kb/engineering/engineering.sqlite3').open('ab') as f:
            f.write(b'edit-after-review')
        applied = self.call(UPGRADE, 'apply', '--stage-dir', stage, '--approval', plan['plan_id'], ok=False)
        self.assertIn('update snapshot differs', applied.stderr)
        binding = json.loads((project / '.engineering-skills/binding.json').read_text())
        self.assertEqual(binding['runtime_path'], plan['old_runtime'])
