"""Upgrade regressions of the multi-client setup. The Python installer of the multi-client setup installs each test project."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from test_multiclient import ROOT, RUNTIME, project_modules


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

    def test_upgrade_restore_lock_and_rollback(self):
        before = {p: p.read_bytes() for p in (self.binding, self.lock, self.skill, self.project / 'AGENTS.md')}
        owner_file = self.project/'.engineering-skills/data.json'
        owner_file.write_bytes(b'{"data_root":"/fixture/first"}')
        old_version = json.loads(before[self.binding])['package_version']
        unrelated = json.loads(self.lock.read_text())['skills']['owner-unrelated']
        self.preview()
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

    def test_standalone_binding_upgrades_without_registry_and_rolls_back(self):
        standalone=self.root/'standalone-project';standalone.mkdir()
        instruction=standalone/'AGENTS.md'
        instruction.write_bytes(b'# Standalone owner instructions\r\n')
        old_source=self.root/'standalone-old-runtime'
        shutil.copytree(RUNTIME,old_source)
        with (old_source/'README.md').open('ab') as stream:
            stream.write(b'\nStandalone baseline fixture.\n')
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
        self.assertTrue(old_runtime.is_dir())
        self.assertEqual(project_setup.tree_hash(old_runtime),old_runtime_digest)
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
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.project = self.root/'project'
        self.project.mkdir()
        self.state = self.project/'.engineering-skills'
        self.source = self.root/'source'
        repo = ROOT.parents[1]
        files = ['engineering-package.json', 'installers/multiclient/adapter/run.py',
                 'kb/resources.py', 'kb/mcp_catalog.py', 'kb/mcp-catalog.json',
                 'skills/engineering-writing/SKILL.md']
        files += sorted(str(p.relative_to(repo)) for p in (repo/'kb').glob('*.py')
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
        os.utime(self.local, ns=(1, self.local.stat().st_mtime_ns))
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
                                  input=messages, capture_output=True, text=True, check=True)
        entries = json.loads(response.stdout.splitlines()[-1])['result']['structuredContent']['result']
        statuses = {row['kb']: row for row in entries}
        self.assertIn('statements', statuses['owner']['tools'])
        self.assertIn('error', statuses['engineering'])
        self.apply('rollback')
        self.assertEqual(before, [p.read_bytes() for p in (self.binding, self.config)])
        self.assertEqual(st.st_atime_ns, self.local.stat().st_atime_ns)
        self.assertEqual((st.st_ino, st.st_ctime_ns), (self.local.stat().st_ino, self.local.stat().st_ctime_ns))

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
