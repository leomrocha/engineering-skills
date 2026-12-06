"""Upgrade regressions using the shipped Codex installer and pinned Skills CLI."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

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
