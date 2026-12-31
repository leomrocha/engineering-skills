"""Upgrade regressions using standalone setup or the shared release-wave lifecycle."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
UPGRADE = ROOT / 'adapter/project_upgrade.py'
sys.path.insert(0, str(ROOT.parents[1] / 'tests'))
from phase1_wave_fixture import WAVE_ENV, absolute_path, load_wave

if os.environ.get(WAVE_ENV):
    sys.path.insert(0, str(ROOT / 'adapter'))
    import project_setup
    import project_upgrade

    def project_modules():
        return project_setup, project_upgrade

    WAVE = load_wave()
    RUNTIME = WAVE['candidate_runtime']
    BASELINE = WAVE['baseline_runtime']
else:
    from test_multiclient import RUNTIME, project_modules

    WAVE = None
    RUNTIME = RUNTIME.resolve()
    BASELINE = Path(os.environ.get('ENGINEERING_SKILLS_TEST_BASELINE', RUNTIME)).resolve()

VERSION = json.loads((RUNTIME / 'engineering-package.json').read_text())['version']


def materialize_client_fixture(project, stage):
    """Populate a synthetic upgrade input from the setup preview without installing a client."""
    setup, _ = project_modules()
    plan = json.loads((stage / 'plan.json').read_bytes())
    runtime_rel = Path(plan['runtime_relative'])
    runtime = project / runtime_rel
    runtime.parent.mkdir(parents=True, exist_ok=True)
    (stage / 'runtime').rename(runtime)
    state = project / '.engineering-skills'
    shutil.copyfile(stage / 'run.py', state / 'run.py')
    _, files = setup.read_manifest(runtime)
    client = plan['client']
    selected = plan['selected_skills']
    binding = dict(package_version=plan['package_version'], runtime_path=str(runtime_rel),
                   code_binding_version=1, scope='project', clients=[client],
                   selected_skills=selected, runtime_helper_sha256=plan['staged_helper_sha256'],
                   code_sha256=setup.code_digests(runtime, files))
    instruction = project / plan['instruction_file']
    prior = instruction.read_bytes() if instruction.exists() else b''
    rendered, suffix = setup.merged_instruction(prior, client)
    registry = {'schema': 1, 'clients': {client: {
        **{name: plan[name] for name in ('skills_dir', 'instruction_file', 'selected_skills',
                                         'command_skills', 'package_version', 'runtime_tree_sha256')},
        'label': plan['client_label'],
        'prior_instruction_present': plan['existing_instruction_sha256'] is not None,
        'prior_instruction_bytes': len(prior),
        'prior_instruction_sha256': plan['existing_instruction_sha256'],
        'managed_instruction_suffix_bytes': len(suffix),
        'managed_instruction_suffix_sha256': setup.sha_bytes(suffix),
    }}}
    lock_path = project / 'skills-lock.json'
    lock = setup.read_skill_lock(lock_path) if lock_path.exists() else {'version': setup.LOCK_VERSION, 'skills': {}}
    for name in selected:
        destination = project / plan['skills_dir'] / name
        shutil.copytree(runtime / 'skills' / name, destination)
        lock['skills'][name] = setup.lock_entry(runtime, runtime_rel, name)
    instruction.write_bytes(rendered)
    for path, value in ((state / 'binding.json', binding), (state / 'registry.json', registry),
                        (lock_path, lock)):
        path.write_bytes(setup.json_bytes(value))


def materialize_binding_fixture(project, source):
    """Write a synthetic standalone binding from a projected file fixture."""
    setup, _ = project_modules()
    package, files = setup.read_manifest(source)
    version = package['version']
    state = project / '.engineering-skills'
    tree = state / 'runtime'
    tree.mkdir(parents=True)
    stage = tree / 'staged'
    setup.stage_runtime(source, files, stage)
    runtime = tree / f'{version}-{setup.tree_hash(stage)[:12]}'
    stage.rename(runtime)
    helper = runtime / 'installers/multiclient/adapter/run.py'
    shutil.copyfile(helper, state / 'run.py')
    (state / 'binding.json').write_bytes(setup.json_bytes(dict(
        package_version=version, runtime_path=str(runtime.relative_to(project)),
        code_binding_version=1, scope='project', clients=[], selected_skills=[],
        runtime_helper_sha256=setup.sha_file(helper), code_sha256=setup.code_digests(runtime, files))))


class ProjectUpgradeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='engineering-project-upgrade-',
                                           dir=WAVE['private_root'] if WAVE else None)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        if WAVE and self._testMethodName in (
                'test_conflicts_abort_and_interrupted_update_recovers',
                'test_upgrade_restore_lock_and_rollback',
                'test_registered_client_update_changes_version'):
            self.project = WAVE['project']
            self.stage = WAVE['upgrade_stage']
            self.binding = self.project / '.engineering-skills/binding.json'
            self.lock = self.project / 'skills-lock.json'
            self.skill = self.project / '.agents/skills/engineering-discussion/SKILL.md'
            return
        self.project = self.root / 'project'
        self.project.mkdir()
        if WAVE and self._testMethodName in (
                'test_code_only_0529_binding_adds_command_skills_preserves_collision_and_rolls_back',
                'test_same_runtime_adds_and_removes_command_only_layout_with_rollback',
                'test_standalone_binding_upgrades_without_registry_and_rolls_back'):
            return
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
        if WAVE:
            materialize_client_fixture(self.project, setup)
        else:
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

    def old_cache(self):
        return self.project / json.loads(self.binding.read_text())['runtime_path']

    def stale_cache(self, suffix):
        modules, _ = project_modules()
        temporary = self.root / suffix
        helper = 'installers/multiclient/adapter/run.py'
        (temporary / helper).parent.mkdir(parents=True)
        (temporary / helper).write_text('# Disposable cache fixture')
        (temporary / 'README.md').write_text(suffix)
        version = json.loads(self.binding.read_text())['package_version']
        (temporary / 'engineering-package.json').write_text(json.dumps({
            'version': version, 'files': [helper, 'engineering-package.json', 'README.md'],
        }))
        target = self.old_cache().parent / f'{version}-{modules.tree_hash(temporary)[:12]}'
        temporary.rename(target)
        return target

    def test_clean_stale_caches_retire_without_rollback_backups(self):
        old = self.old_cache()
        stale = [self.stale_cache('stale-a'), self.stale_cache('stale-b')]
        unrelated = old.parent / 'owner-notes'
        unrelated.mkdir()
        (unrelated / 'notes').write_text('preserve')
        plan = json.loads(self.preview().stdout)
        self.assertEqual(len(plan['runtime_cache']['stale']), 2)
        for cache in stale:
            self.assertFalse((self.stage / 'before' / cache.relative_to(self.project)).exists())
        result = json.loads(self.update('apply').stdout)
        self.assertEqual(set(result['runtime_cache']['retired']),
                         {str(cache.relative_to(self.project)) for cache in [old, *stale]})
        self.assertTrue(self.old_cache().is_dir())
        self.assertTrue(all(not cache.exists() for cache in [old, *stale]))
        self.update('rollback')
        self.assertTrue(old.is_dir())
        self.assertTrue(all(not cache.exists() for cache in stale))
        self.assertEqual((unrelated / 'notes').read_text(), 'preserve')

    def test_linked_dirty_and_database_caches_stay_while_healthy_sibling_retires(self):
        protected = self.stale_cache('protected')
        dirty = self.stale_cache('dirty')
        data = self.stale_cache('data')
        healthy = self.stale_cache('healthy')
        hardlinked = self.stale_cache('hardlinked')
        os.link(hardlinked / 'README.md', self.root / 'linked-readme')
        (data / 'local.sqlite3').write_bytes(b'SQLite format 3\0owner')
        (dirty / 'README.md').write_text('owner edit')
        lock = json.loads(self.lock.read_text())
        lock['skills']['owner-unrelated']['source'] = str(protected.relative_to(self.project))
        self.lock.write_text(json.dumps(lock))
        self.preview()
        result = json.loads(self.update('apply').stdout)['runtime_cache']
        self.assertEqual({str(cache.relative_to(self.project)) for cache in [protected, dirty, data, hardlinked]},
                         {row['path'] for row in result['retained']})
        self.assertEqual((dirty / 'README.md').read_text(), 'owner edit')
        self.assertTrue((data / 'local.sqlite3').is_file())
        self.assertTrue(protected.is_dir())
        self.assertTrue(hardlinked.is_dir())
        self.assertFalse(healthy.exists())

    def test_changed_stale_cache_is_reported_without_blocking_upgrade(self):
        changed = self.stale_cache('changed-after-review')
        healthy = self.stale_cache('healthy')
        self.preview()
        (changed / 'README.md').chmod(0o600)
        result = json.loads(self.update('apply').stdout)['runtime_cache']
        self.assertTrue(changed.is_dir())
        self.assertFalse(healthy.exists())
        self.assertEqual(result['retained'], [{
            'path': str(changed.relative_to(self.project)), 'reason': 'runtime cache changed since review',
        }])

    def test_changed_backup_permissions_prevent_apply_before_writes(self):
        old = self.old_cache()
        before = self.binding.read_bytes()
        self.preview()
        backup = self.stage / 'before' / old.relative_to(self.project) / 'README.md'
        backup.chmod(backup.stat().st_mode ^ 0o100)
        self.assertIn('backup differs', self.update('apply', ok=False).stderr)
        self.assertEqual(self.binding.read_bytes(), before)
        self.assertTrue(old.is_dir())
        self.assertFalse((self.binding.parent / 'update-journal.json').exists())

    def test_corrupt_previous_backup_prevents_rollback_before_writes(self):
        old = self.old_cache()
        self.preview()
        self.update('apply')
        current = self.old_cache()
        backup = self.stage / 'before' / old.relative_to(self.project) / 'README.md'
        backup.write_text('broken backup')
        self.assertIn('update snapshot differs', self.update('rollback', ok=False).stderr)
        self.assertEqual(self.old_cache(), current)
        self.assertTrue(current.is_dir())
        self.assertFalse(old.exists())

    def test_recover_restores_previous_runtime_after_retirement_interruption(self):
        old = self.old_cache()
        self.preview()
        plan = json.loads((self.stage / 'plan.json').read_text())
        original = (self.stage / 'before' / self.binding.relative_to(self.project)).read_bytes()
        self.update('apply')
        new = self.old_cache()
        journal = self.binding.parent / 'update-journal.json'
        journal.write_text(json.dumps({
            'plan_id': plan['plan_id'],
            'in_flight': [row['path'] for row in plan['paths'] if row['before'] != row['after']],
        }))
        self.update('recover')
        self.assertEqual(self.binding.read_bytes(), original)
        self.assertTrue(old.is_dir())
        self.assertFalse(new.exists())
        self.assertFalse(journal.exists())
        self.update('apply')
        self.assertFalse(old.exists())

    def test_unrelated_lock_keeps_previous_runtime(self):
        old = self.old_cache()
        stale = self.stale_cache('stale-with-retained-previous')
        lock = json.loads(self.lock.read_text())
        lock['skills']['owner-unrelated']['source'] = str(old.relative_to(self.project))
        self.lock.write_text(json.dumps(lock))
        plan = json.loads(self.preview().stdout)
        self.assertIsNone(plan['runtime_cache']['previous'])
        self.update('apply')
        self.assertTrue(old.is_dir())
        self.assertFalse(stale.exists())
        self.assertNotEqual(self.old_cache(), old)
        self.update('rollback')
        self.assertEqual(self.old_cache(), old)

    def reviewed_wave(self, *phases):
        phase = WAVE['upgrade_phase']
        self.assertIn(phase, phases)
        self.assertTrue(self.stage.resolve().is_relative_to(WAVE['private_root']))
        plan = json.loads((self.stage / 'plan.json').read_bytes())
        _, upgrade = project_modules()
        token = plan['plan_id']
        self.assertEqual(token, upgrade.plan_id({key: value for key, value in plan.items() if key != 'plan_id'}))
        self.assertEqual(self.project, Path(plan['project']))
        self.assertEqual(['claude-code', 'codex-cli'], plan['clients'])
        self.assertEqual(VERSION, plan['new_version'])
        if phase != 'pre-apply':
            applied = json.loads(WAVE['upgrade_receipt'].read_bytes())
            self.assertEqual(('APPLIED', str(self.project), plan['plan_id']),
                             (applied['status'], applied['project'], applied['plan_id']))
        if phase == 'restored':
            restored = json.loads(WAVE['upgrade_rollback_receipt'].read_bytes())
            self.assertEqual(('ROLLED_BACK', str(self.project), plan['plan_id']),
                             (restored['status'], restored['project'], restored['plan_id']))
        return phase, plan

    def verify_wave_rows(self, phase, plan):
        _, upgrade = project_modules()
        side = 'after' if phase == 'active' else 'before'
        for row in plan['paths']:
            with self.subTest(path=row['path'], phase=phase):
                rel = Path(row['path'])
                self.assertFalse(rel.is_absolute() or '..' in rel.parts)
                actual = upgrade.fingerprint(self.project, rel)
                self.assertEqual(row[side], list(actual) if actual is not None else None)
        if phase != 'active':
            prior = upgrade.runtime_stamp(self.project, Path(plan['old_runtime']), False)
            self.assertEqual(plan['old_runtime_fingerprint'], prior)
        preserved = WAVE['upgrade_preserved']
        self.assertIn('.engineering-skills/data.json', preserved)
        self.assertGreater(len(preserved), 1)
        for name, digest in preserved.items():
            path = self.project / name
            self.assertTrue(path.resolve().is_relative_to(self.project))
            self.assertEqual(digest, hashlib.sha256(path.read_bytes()).hexdigest(), name)

    def verify_wave_conflicts_and_recovery(self):
        phase, plan = self.reviewed_wave('pre-apply')
        receipt_path = absolute_path(WAVE['upgrade_preflight_receipt'], 'upgrade_preflight_receipt')
        self.assertEqual(receipt_path.parent, receipt_path.parent.resolve())
        self.assertTrue(receipt_path.parent.is_relative_to(WAVE['private_root']))
        self.assertFalse(receipt_path.is_relative_to(self.project))
        self.assertFalse(receipt_path.exists() or receipt_path.is_symlink())
        self.verify_wave_rows(phase, plan)
        original = self.binding.read_bytes()
        edit = b'owner edit\n'
        try:
            self.binding.write_bytes(edit)
            self.assertIn('managed path changed', self.update('apply', ok=False).stderr)
            self.assertEqual(edit, self.binding.read_bytes())
        finally:
            if self.binding.read_bytes() == edit:
                self.binding.write_bytes(original)
        original = self.skill.read_bytes()
        edit = b'Edited skill\n'
        try:
            self.skill.write_bytes(edit)
            result = self.call(UPGRADE, 'stage', '--project', self.project,
                               '--stage-dir', self.root / 'conflict-stage',
                               '--runtime', RUNTIME, ok=False)
            self.assertIn('installed skill changed', result.stderr)
            self.assertEqual(edit, self.skill.read_bytes())
        finally:
            if self.skill.read_bytes() == edit:
                self.skill.write_bytes(original)
        before = self.lock.read_bytes()
        updated = (self.stage / 'after/skills-lock.json').read_bytes()
        self.assertNotEqual(before, updated)
        journal = self.binding.parent / 'update-journal.json'
        self.assertFalse(journal.exists())
        journal.write_text(json.dumps({'plan_id': plan['plan_id'], 'in_flight': ['skills-lock.json']}))
        self.lock.write_bytes(updated)
        self.update('recover')
        self.assertEqual(before, self.lock.read_bytes())
        self.assertFalse(journal.exists())
        self.verify_wave_rows(phase, plan)
        with receipt_path.open('x', encoding='utf-8') as receipt:
            json.dump({
                'plan_id': plan['plan_id'],
                'plan_sha256': hashlib.sha256((self.stage / 'plan.json').read_bytes()).hexdigest(),
                'project': str(self.project),
                'lock_before_sha256': hashlib.sha256(before).hexdigest(),
                'lock_recovered_sha256': hashlib.sha256(self.lock.read_bytes()).hexdigest(),
                'binding_conflict': 'managed path changed',
                'skill_conflict': 'installed skill changed',
                'journal_removed': not journal.exists(),
            }, receipt, indent=2)
            receipt.write('\n')

    def test_upgrade_restore_lock_and_rollback(self):
        if WAVE:
            phase, plan = self.reviewed_wave('active', 'restored')
            self.verify_wave_rows(phase, plan)
            skills = json.loads(self.lock.read_bytes())['skills']
            baseline_lock = json.loads((self.stage / 'before/skills-lock.json').read_bytes())['skills']
            self.assertEqual(baseline_lock['owner-unrelated'], skills['owner-unrelated'])
            if phase == 'active':
                entry = skills['engineering-discussion']
                self.assertEqual('local', entry['sourceType'])
                source = (self.project / entry['source']).resolve()
                self.assertTrue(source.is_relative_to(self.project))
                restored = self.root / 'lock-restore' / 'engineering-discussion'
                shutil.copytree(source / 'skills/engineering-discussion', restored)
                self.assertEqual(self.skill.read_bytes(), (restored / 'SKILL.md').read_bytes())
                self.assertFalse((restored.parent / '.engineering-skills').exists())
            return
        before = {p: p.read_bytes() for p in (self.binding, self.lock, self.skill, self.project / 'AGENTS.md')}
        owner_file = self.project/'.engineering-skills/data.json'
        owner_file.write_bytes(b'{"data_root":"/fixture/first"}')
        old_version = json.loads(before[self.binding])['package_version']
        unrelated = json.loads(self.lock.read_text())['skills']['owner-unrelated']
        text = self.preview().stderr
        self.assertNotIn('data.json is absent', text)
        self.assertIn('/fixture/first', text)
        self.assertEqual(before[self.binding], self.binding.read_bytes())
        owner_file.write_bytes(b'{"data_root":"/fixture/second"}')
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
        self.assertEqual(owner_file.read_bytes(), b'{"data_root":"/fixture/second"}')
        for path, data in before.items():
            self.assertEqual(data, path.read_bytes())
        self.assertEqual(b'owner file\r\n', (self.project / 'private.txt').read_bytes())
        self.assertEqual(self.marker.read_bytes(), self.secret)

    def test_the_update_asks_the_capture_question_and_applies_the_answer(self):
        self.preview()
        plan = json.loads((self.stage / 'plan.json').read_text())
        self.assertEqual(plan['capture']['state'], 'not asked')
        shutil.rmtree(self.stage)
        self.call(UPGRADE, 'stage', '--project', self.project, '--stage-dir', self.stage, '--runtime', RUNTIME, '--capture', 'on')
        self.assertFalse((self.project / '_local').exists())
        reply = json.loads(self.update('apply').stdout)
        self.assertEqual((reply['status'], reply['capture']['state']), ('APPLIED', 'on'))
        setting = self.project / '.engineering-skills/capture.json'
        before = setting.read_bytes()
        self.update('rollback')
        self.assertEqual(setting.read_bytes(), before)
        self.assertEqual(self.marker.read_bytes(), self.secret)

    def test_conflicts_abort_and_interrupted_update_recovers(self):
        if WAVE:
            if WAVE['upgrade_phase'] == 'pre-apply':
                self.verify_wave_conflicts_and_recovery()
            else:
                _, plan = self.reviewed_wave('active', 'restored')
                receipt_path = absolute_path(WAVE['upgrade_preflight_receipt'], 'upgrade_preflight_receipt')
                self.assertTrue(receipt_path.resolve().is_relative_to(WAVE['private_root']))
                expected = WAVE['upgrade_preflight_receipt_sha256']
                raw = receipt_path.read_bytes()
                self.assertEqual(expected, hashlib.sha256(raw).hexdigest())
                receipt = json.loads(raw)
                self.assertEqual(receipt['plan_id'], plan['plan_id'])
                self.assertEqual(receipt['project'], str(self.project))
                self.assertEqual(receipt['plan_sha256'],
                                 hashlib.sha256((self.stage / 'plan.json').read_bytes()).hexdigest())
                lock_hash = hashlib.sha256((self.stage / 'before/skills-lock.json').read_bytes()).hexdigest()
                self.assertEqual(receipt['lock_before_sha256'], lock_hash)
                self.assertEqual(receipt['lock_recovered_sha256'], lock_hash)
                self.assertEqual(receipt['binding_conflict'], 'managed path changed')
                self.assertEqual(receipt['skill_conflict'], 'installed skill changed')
                self.assertIs(receipt['journal_removed'], True)
            return
        self.preview()
        original = self.binding.read_bytes()
        self.binding.write_bytes(b'owner edit\n')
        self.assertIn('managed path changed', self.update('apply', ok=False).stderr)
        self.assertEqual(b'owner edit\n', self.binding.read_bytes())
        self.binding.write_bytes(original)
        before = self.lock.read_bytes()
        plan = json.loads((self.stage / 'plan.json').read_text())
        journal = self.binding.parent / 'update-journal.json'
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
        if WAVE:
            phase, plan = self.reviewed_wave('active', 'restored')
            self.verify_wave_rows(phase, plan)
            version = plan['new_version' if phase == 'active' else 'old_version']
            self.assertNotEqual(plan['old_version'], plan['new_version'])
            self.assertEqual(version, json.loads(self.binding.read_bytes())['package_version'])
            registry = json.loads((self.binding.parent / 'registry.json').read_bytes())
            for client in ('claude-code', 'codex-cli'):
                self.assertEqual(version, registry['clients'][client]['package_version'])
            for client in ('claude-code', 'codex-cli'):
                row = registry['clients'][client]
                instructions = (self.project / row['instruction_file']).read_bytes()
                owner = instructions[:row['prior_instruction_bytes']]
                self.assertTrue(owner, client)
                self.assertEqual(row['prior_instruction_sha256'], hashlib.sha256(owner).hexdigest())
            return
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
        route_index_path = runtime / 'contracts/route-sections.json'
        route_index = json.loads(route_index_path.read_text())
        route_index['package_version'] = new_version
        route_bytes = (json.dumps(route_index, ensure_ascii=False, sort_keys=True,
                                  separators=(',', ':')) + '\n').encode()
        route_index_path.write_bytes(route_bytes)
        package['route_sections']['sha256'] = hashlib.sha256(route_bytes).hexdigest()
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

    def test_code_only_0529_binding_adds_command_skills_preserves_collision_and_rolls_back(self):
        project = self.root / 'empty-selection'
        project.mkdir()
        original_agents = b'# Original project instructions\r\n'
        (project / 'AGENTS.md').write_bytes(original_agents)
        commands = set(json.loads((RUNTIME / 'engineering-package.json').read_text())['command_skills'])
        baseline = self.root / 'point-five-baseline'
        shutil.copytree(RUNTIME, baseline)
        manifest_path = baseline / 'engineering-package.json'
        manifest = json.loads(manifest_path.read_bytes())
        manifest['version'] = '0.5.29'
        manifest.pop('command_skills')
        manifest['files'] = [name for name in manifest['files'] if not name.startswith('skills/eng_sk_')]
        manifest_path.write_text(json.dumps(manifest), encoding='utf-8')
        for skill in commands:
            shutil.rmtree(baseline / 'skills' / skill)
        if WAVE:
            materialize_binding_fixture(project, baseline)
        else:
            self.call(ROOT / 'adapter/bind_runtime.py', '--project', project, '--runtime', baseline, cwd=project)
        binding_file = project / '.engineering-skills/binding.json'
        before = binding_file.read_bytes()
        self.assertEqual(json.loads(before)['selected_skills'], [])
        self.assertEqual(json.loads(before)['package_version'], '0.5.29')
        conflict = project / '.agents/skills/eng_sk_help'
        conflict.mkdir(parents=True)
        conflicting_skill = conflict / 'SKILL.md'
        conflicting_skill.write_text("Owner skill bytes")
        lock = project / 'skills-lock.json'
        lock_before = b'{"version":2,"skills":{"eng_sk_help":{"source":"manual"}}}\n'
        lock.write_bytes(lock_before)
        stage = self.root / 'empty-selection-update'
        self.call(UPGRADE, 'stage', '--project', project, '--stage-dir', stage, '--runtime', RUNTIME,
                  '--command-skills', cwd=project)
        plan = json.loads((stage / 'plan.json').read_bytes())
        self.assertEqual(set(plan['new_command_skills']), commands - {'eng_sk_help'})
        self.assertEqual(plan['command_skill_conflicts'][0]['name'], 'eng_sk_help')
        approval = plan['plan_id']
        self.call(UPGRADE, 'apply', '--stage-dir', stage, '--approval', approval, cwd=project)
        self.assertEqual(set(json.loads(binding_file.read_bytes())['selected_skills']),
                         commands - {'eng_sk_help'})
        entry = project / '.agents/skills/eng_sk_status/agents/openai.yaml'
        self.assertEqual(entry.read_bytes(), (RUNTIME / 'skills/eng_sk_status/agents/openai.yaml').read_bytes())
        self.assertEqual(conflicting_skill.read_text(), 'Owner skill bytes')
        self.assertEqual(json.loads(lock.read_bytes())['skills']['eng_sk_help'], {'source': 'manual'})
        self.call(UPGRADE, 'rollback', '--stage-dir', stage, '--approval', approval, cwd=project)
        self.assertFalse(entry.exists())
        self.assertEqual(conflicting_skill.read_text(), 'Owner skill bytes')
        self.assertEqual(binding_file.read_bytes(), before)
        self.assertEqual(lock.read_bytes(), lock_before)
        self.assertEqual((project / 'AGENTS.md').read_bytes(), original_agents)

    def test_same_runtime_adds_and_removes_command_only_layout_with_rollback(self):
        project = self.root / 'same-runtime-project'
        project.mkdir()
        (project / 'AGENTS.md').write_bytes(b'# Owner instructions\n')
        if WAVE:
            materialize_binding_fixture(project, RUNTIME)
        else:
            self.call(ROOT / 'adapter/bind_runtime.py', '--project', project, '--runtime', RUNTIME, cwd=project)
        binding_file = project / '.engineering-skills/binding.json'
        original_binding = binding_file.read_bytes()
        original_agents = (project / 'AGENTS.md').read_bytes()
        bound_runtime = project / json.loads(original_binding)['runtime_path']
        runtime_inode = bound_runtime.stat().st_ino
        project_setup, _ = project_modules()
        runtime_digest = project_setup.tree_hash(bound_runtime)
        commands = set(json.loads((RUNTIME / 'engineering-package.json').read_bytes())['command_skills'])

        def stage_layout(name, flag, ok=True):
            stage = self.root / name
            result = self.call(UPGRADE, 'stage', '--project', project, '--stage-dir', stage,
                               '--runtime', RUNTIME, flag, cwd=project, ok=ok)
            if not ok:
                return result
            plan = json.loads((stage / 'plan.json').read_bytes())
            runtime_path = json.loads(original_binding)['runtime_path']
            runtime_row = next(item for item in plan['paths'] if item['path'] == runtime_path)
            self.assertEqual(runtime_row['before'], runtime_row['after'])
            return stage, plan['plan_id']

        def apply_layout(action, preview):
            stage, approval = preview
            self.call(UPGRADE, action, '--stage-dir', stage, '--approval', approval, cwd=project)
            self.assertEqual(bound_runtime.stat().st_ino, runtime_inode)
            self.assertEqual(project_setup.tree_hash(bound_runtime), runtime_digest)

        add = stage_layout('same-runtime-add', '--command-skills')
        apply_layout('apply', add)
        self.assertEqual(set(json.loads(binding_file.read_bytes())['selected_skills']), commands)
        repeated = stage_layout('same-runtime-noop', '--command-skills', ok=False)
        self.assertIn('already uses this runtime and command skill layout', repeated.stderr)
        remove = stage_layout('same-runtime-remove', '--no-command-skills')
        apply_layout('apply', remove)
        self.assertEqual(json.loads(binding_file.read_bytes())['selected_skills'], [])
        self.assertFalse(any((project / '.agents/skills' / name).exists() for name in commands))
        apply_layout('rollback', remove)
        self.assertEqual(set(json.loads(binding_file.read_bytes())['selected_skills']), commands)
        self.assertTrue(all((project / '.agents/skills' / name / 'SKILL.md').is_file() for name in commands))
        apply_layout('rollback', add)
        self.assertEqual(binding_file.read_bytes(), original_binding)
        self.assertEqual((project / 'AGENTS.md').read_bytes(), original_agents)
        self.assertFalse(any((project / '.agents/skills' / name).exists() for name in commands))

    def test_standalone_binding_upgrades_without_registry_and_rolls_back(self):
        standalone=self.root/'standalone-project';standalone.mkdir()
        instruction=standalone/'AGENTS.md'
        instruction.write_bytes(b'# Standalone owner instructions\r\n')
        old_source=self.root/'standalone-old-runtime'
        shutil.copytree(RUNTIME,old_source)
        with (old_source/'README.md').open('ab') as stream:
            stream.write(b'\nStandalone baseline fixture.\n')
        if WAVE:
            materialize_binding_fixture(standalone, old_source)
        else:
            self.call(ROOT/'adapter/bind_runtime.py','--project',standalone,'--runtime',old_source,
                      cwd=standalone)
        binding_path=standalone/'.engineering-skills/binding.json'
        data_path=standalone/'.engineering-skills/data.json'
        private_path=standalone/'project-data.json'
        data_path.write_bytes(b'{"catalog":"owner-catalog.json"}\n')
        private_path.write_bytes(b'{"owner-record":"preserve-this-byte-sequence"}\n')
        before_binding=binding_path.read_bytes()
        before_instruction=instruction.read_bytes()
        before_data=data_path.read_bytes()
        before_private=private_path.read_bytes()
        old_binding=json.loads(before_binding)
        self.assertEqual(old_binding['clients'],[])
        self.assertEqual(old_binding['selected_skills'],[])
        self.assertFalse((standalone/'.engineering-skills/registry.json').exists())
        old_runtime=standalone/old_binding['runtime_path']
        project_setup,_=project_modules()
        old_runtime_digest=project_setup.tree_hash(old_runtime)
        stage=self.root/'standalone-update'
        self.call(UPGRADE,'stage','--project',standalone,'--stage-dir',stage,'--runtime',RUNTIME,
                  cwd=standalone)
        plan=json.loads((stage/'plan.json').read_text())
        paths={row['path'] for row in plan['paths']}
        self.assertNotIn('.engineering-skills/data.json',paths)
        self.assertNotIn('project-data.json',paths)
        self.assertEqual(binding_path.read_bytes(),before_binding)
        self.assertEqual(data_path.read_bytes(),before_data)
        self.assertEqual(private_path.read_bytes(),before_private)
        token=plan['plan_id']
        self.call(UPGRADE,'apply','--stage-dir',stage,'--approval',token,cwd=standalone)
        updated=json.loads(binding_path.read_text())
        self.assertEqual(updated['clients'],[])
        self.assertEqual(updated['selected_skills'],[])
        self.assertNotEqual(updated['runtime_path'],old_binding['runtime_path'])
        self.assertFalse((standalone/'.engineering-skills/registry.json').exists())
        self.assertEqual(instruction.read_bytes(),before_instruction)
        self.assertEqual(data_path.read_bytes(),before_data)
        self.assertEqual(private_path.read_bytes(),before_private)
        self.assertFalse(old_runtime.exists())
        self.call(UPGRADE,'rollback','--stage-dir',stage,'--approval',token,cwd=standalone)
        self.assertEqual(binding_path.read_bytes(),before_binding)
        self.assertEqual(instruction.read_bytes(),before_instruction)
        self.assertEqual(data_path.read_bytes(),before_data)
        self.assertEqual(private_path.read_bytes(),before_private)
        self.assertTrue(old_runtime.is_dir())
        self.assertEqual(project_setup.tree_hash(old_runtime),old_runtime_digest)
        self.assertFalse((standalone/updated['runtime_path']).exists())


SETUP = ROOT / 'adapter/project_setup.py'


class LegacyTransition(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=WAVE['private_root'] if WAVE else None)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.project = self.root/'project'
        self.project.mkdir()
        self.state = self.project/'.engineering-skills'
        self.source = self.root/'source'
        repo = ROOT.parents[1]
        files = ['engineering-package.json', 'installers/multiclient/adapter/run.py',
                 'kb/resources.py', 'kb/mcp_catalog.py', 'kb/mcp-catalog.json',
                 'skills/engineering-writing/SKILL.md', 'contracts/engineering-commands.json']
        files += sorted(str(p.relative_to(repo)) for folder in ('harness', 'kb') for p in (repo/folder).glob('*.py')
                        if str(p.relative_to(repo)) not in files)
        for name in files:
            path = self.source/name
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(repo/name, path)
        (self.source/'engineering-package.json').write_text(json.dumps(dict(version='1.0.0', files=files)))
        self.stage = self.root/'transition'
        stage = self.root/'install'
        self.run_tool(SETUP, 'stage', '--client', 'codex-cli', '--project', self.project,
                      '--stage-dir', stage, '--runtime', self.source, '--skill', 'engineering-writing')
        if WAVE:
            materialize_client_fixture(self.project, stage)
        else:
            self.run_tool(SETUP, 'apply', '--stage-dir', stage, '--approval', json.loads((stage/'plan.json').read_text())['plan_id'])
        self.binding = self.state/'binding.json'
        old = json.loads(self.binding.read_text())
        del old['code_binding_version']
        old['installed_kb_sha256'] = '0'*64
        self.binding.write_text(json.dumps(old))
        self.old = self.project/old['runtime_path']
        self.local = self.old/'kb/engineering/engineering.sqlite3'
        self.local.parent.mkdir()
        self.local.write_bytes(b'owner-only fixture')
        self.config = self.state/'data.json'
        self.config.write_text('{"catalog":"local-permissions.json"}\n')
        (self.project/'local-permissions.json').write_text('{"owner":"explicit-private.db"}')
        self.data = self.root/'checkout'
        (self.data/'.git').mkdir(parents=True)
        (self.data/'kb/engineering').mkdir(parents=True)
        (self.data/'kb/engineering/engineering.sqlite3').write_bytes(b'canonical fixture')
        (self.source/'skills/engineering-writing/SKILL.md').write_text('new fixture code')

    def run_tool(self, tool, *args, error=None):
        result = subprocess.run([sys.executable, '-B', tool, *map(str, args)], text=True, capture_output=True)
        if error:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr)
        else:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def preview(self, root=None, error=None):
        return self.run_tool(UPGRADE, 'stage-transition', '--project', self.project, '--runtime', self.source,
                             '--data-root', root or self.data, '--stage-dir', self.stage, error=error)

    def apply(self, action, *extra, error=None):
        token = json.loads((self.stage/'plan.json').read_text())['plan_id']
        return self.run_tool(UPGRADE, action, '--stage-dir', self.stage, '--approval', token, *extra, error=error)

    def test_enabled_retain_data_and_restore_owner_settings(self):
        before = [p.read_bytes() for p in (self.binding, self.config)]
        self.local.chmod(0)  # Each attempt to open the old file fails. The access time also changes by a system process.
        st = self.local.stat()
        preview = json.loads(self.preview().stdout)
        self.assertIn('possible owner-only', preview['transition']['legacy_data'])
        self.assertNotIn('owner-only fixture', str(preview))
        self.assertFalse(list(self.stage.rglob('*.sqlite3')))
        self.assertEqual(before, [p.read_bytes() for p in (self.binding, self.config)])
        self.apply('apply', error='--retain-legacy-data')
        self.apply('apply', '--retain-legacy-data')
        self.assertEqual(json.loads(self.config.read_text()), dict(catalog='local-permissions.json', data_root=str(self.data)))
        self.assertEqual(json.loads(self.binding.read_text())['clients'], ['codex-cli'])
        # The explicitly authorized additional KB remains usable through the new helper.
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(self.project/'explicit-private.db')) as db:
            db.executescript((ROOT.parents[1]/'kb/schema.sql').read_text())
        request = {'jsonrpc':'2.0', 'id':1, 'method':'tools/call',
                   'params':{'name':'list_kbs', 'arguments':{}}}
        initialize = {'jsonrpc':'2.0', 'id':0, 'method':'initialize',
                      'params':{'protocolVersion':'2025-06-18','capabilities':{},
                                'clientInfo':{'name':'transition-test','version':'1'}}}
        initialized = {'jsonrpc':'2.0', 'method':'notifications/initialized'}
        messages = ''.join(json.dumps(row)+'\n' for row in (initialize, initialized, request))
        response = subprocess.run([sys.executable, '-B', self.state/'run.py', 'kb/resources.py', 'mcp'],
                                  input=messages, capture_output=True, text=True, check=True, cwd=self.project,
                                  env={k: v for k, v in os.environ.items()
                                       if k not in ('ENGINEERING_SKILLS_BINDING', 'ENGINEERING_SKILLS_RUNTIME')})
        entries = json.loads(response.stdout.splitlines()[-1])['result']['structuredContent']['result']
        statuses = {row['kb']: row for row in entries}
        self.assertIn('statements', statuses['owner']['tools'])
        self.assertIn('error', statuses['engineering'])
        self.apply('rollback')
        self.assertEqual(before, [p.read_bytes() for p in (self.binding, self.config)])
        self.assertEqual((st.st_ino, st.st_ctime_ns), (self.local.stat().st_ino, self.local.stat().st_ctime_ns))

    def test_missing_databases_do_not_block_the_code_transition(self):
        (self.data/'kb/engineering/engineering.sqlite3').unlink()
        transition = json.loads(self.preview().stdout)['transition']
        self.assertEqual(set(transition['canonical_files'].values()), {'missing'})
        self.assertEqual(set(transition['database_errors']), set(transition['canonical_files']))
        self.apply('apply', '--retain-legacy-data')
        self.assertTrue(self.local.is_file())
        self.assertEqual(json.loads(self.config.read_text())['data_root'], str(self.data))
        self.apply('rollback')
        self.assertTrue(self.local.is_file())

    def test_upgrade_distinguishes_the_subset_from_a_full_database(self):
        subset = self.data/'kb/software-engineering/mini-ontology.sqlite3'
        subset.parent.mkdir()
        subset.touch()
        transition = json.loads(self.preview().stdout)['transition']
        self.assertEqual(transition['canonical_files']['software-engineering'], 'subset')
        self.assertEqual(transition['canonical_files']['engineering'], 'present')
        self.assertNotIn('software-engineering', transition['database_errors'])
        self.assertIn('controlled-language', transition['database_errors'])
        subset.with_name('ontology.sqlite3').touch()
        self.apply('apply', '--retain-legacy-data', error='changed availability')
        self.assertTrue(self.local.is_file())

    def test_disabled_missing_db_and_stale_data_selection(self):
        self.local.unlink()
        stage = self.root/'disable'
        self.run_tool(SETUP, 'stage-disable', '--client', 'codex-cli', '--project', self.project, '--stage-dir', stage)
        self.run_tool(SETUP, 'apply-disable', '--stage-dir', stage, '--approval', json.loads((stage/'plan.json').read_text())['plan_id'])
        plan = json.loads(self.preview().stdout)
        self.assertIn('missing', plan['transition']['legacy_data'])
        self.assertEqual(plan['clients'], [])
        self.config.write_text('{"catalog":"owner-edited.json"}')
        self.apply('apply', '--retain-legacy-data', error='changed since')
        self.config.write_text('{"catalog":"local-permissions.json"}\n')
        self.apply('apply', '--retain-legacy-data')
        self.assertFalse((self.project/'.agents/skills/engineering-writing').exists())
        self.assertEqual(json.loads(self.binding.read_text())['clients'], [])
        self.apply('rollback')
        self.assertFalse(self.local.exists())

    def test_reject_conflicting_config_and_unsafe_paths(self):
        self.config.write_text('{"data_root":"/another/checkout"}')
        self.preview(error='different root')
        self.config.unlink()
        self.config.symlink_to(self.project/'local-permissions.json')
        self.preview(error='symlink')
        self.config.unlink()
        self.preview(root=self.old, error='outside installed runtime')
        canonical = self.data/'kb/engineering/engineering.sqlite3'
        canonical.unlink()
        canonical.hardlink_to(self.local)
        self.preview(error='shares the retained legacy file')
        canonical.unlink()
        canonical.symlink_to(self.local)
        self.preview(error='symlink')
        self.assertFalse(self.stage.exists())

    def test_changed_legacy_file_and_existing_owner_selection(self):
        self.config.write_text(json.dumps(dict(data_root=str(self.data), catalog='allowed.json'), indent=4))
        before = self.config.read_bytes()
        self.preview()
        self.local.write_bytes(b'new owner records')
        self.apply('apply', '--retain-legacy-data', error='previous runtime changed')
        self.assertEqual(self.config.read_bytes(), before)
        self.assertEqual(self.local.read_bytes(), b'new owner records')

    def test_matching_install_checksum_still_requires_reconciliation(self):
        import hashlib
        old = json.loads(self.binding.read_text())
        old['database_sha256'] = hashlib.sha256(self.local.read_bytes()).hexdigest()
        del old['installed_kb_sha256']
        self.binding.write_text(json.dumps(old))
        plan = json.loads(self.preview().stdout)
        self.assertIn('possible owner-only records', plan['transition']['legacy_data'])

    def test_disabled_legacy_codex(self):
        old = json.loads(self.binding.read_text())
        previous = self.old
        self.old = previous.with_name(old['package_version'])
        previous.rename(self.old)
        old['runtime_path'] = str(self.old.relative_to(self.project))
        old['client'] = 'codex'
        del old['clients']
        self.binding.write_text(json.dumps(old))
        (self.state/'registry.json').unlink()
        (self.project/'AGENTS.md').write_text('owner instructions\n')
        shutil.rmtree(self.project/'.agents/skills/engineering-writing')
        (self.project/'skills-lock.json').write_text('{"version":2,"skills":{}}')
        self.preview()
        self.apply('apply', '--retain-legacy-data')
        self.assertEqual(json.loads(self.binding.read_text())['clients'], [])
        self.assertEqual((self.project/'AGENTS.md').read_text(), 'owner instructions\n')
        self.apply('rollback')
        self.assertEqual(json.loads(self.binding.read_text()), old)
