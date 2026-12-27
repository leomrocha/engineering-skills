"""Verify the native package layout and execute its shared MCP registration."""
import asyncio
import json
import shutil
import sqlite3
import time
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'installers/native/build.py'
sys.path[:0] = [str(ROOT), str(ROOT / 'kb')]
import mcp_catalog  # noqa: E402
import settings  # noqa: E402


class LocalCodexInstall(unittest.TestCase):
    def setUp(self):
        from installers.native import build
        self.build = build
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.profile = self.root / "profile"
        self.profile.mkdir()
        self.source = self.market("registered", "0.6.023")
        self.staged = self.market("staged", "0.6.024")
        self.selector = "engineering-skills@engineering-local-branch"
        self.cache = self.profile / "plugins/cache/engineering-local-branch/engineering-skills"
        self.old = self.cache / "0.6.023"
        self.new = self.cache / "0.6.024"
        self.register()

    def market(self, name, version):
        root = self.root / name
        self.build.json_file(root / ".agents/plugins/marketplace.json", {
            "name": "engineering-local-branch", "owner": {"name": "engineering-skills"}, "plugins": [
                {"name": "engineering-skills", "source": {"source": "local", "path": "./plugins/engineering-skills"}}
            ],
        })
        plugin = root / "plugins/engineering-skills"
        self.build.json_file(plugin / ".codex-plugin/plugin.json", {"name": "engineering-skills", "version": version})
        self.build.json_file(plugin / ".mcp.json", {"mcpServers": {}})
        return root

    def register(self):
        (self.profile / "config.toml").write_text(
            f'[marketplaces.engineering-local-branch]\nsource_type = "local"\nsource = "{self.source}"\n'
        )

    def host(self, *args):
        return subprocess.run(("codex", "plugin", *args), cwd=self.root,
                              env=dict(os.environ, CODEX_HOME=str(self.profile)), capture_output=True, text=True, check=True)

    @unittest.skipUnless(shutil.which("codex"), "local Codex unavailable")
    def test_native_add_retires_previous_version(self):
        (self.profile / "config.toml").unlink()
        self.host("marketplace", "add", str(self.source), "--json")
        self.assertEqual(self.build.install_codex(self.source, self.profile)["prior_cache"], "not_needed")
        self.assertTrue(self.old.is_dir())
        result = self.build.replace_codex(self.source, self.staged, self.profile)
        self.assertEqual(result["prior_cache"], "retired_by_codex")
        self.assertFalse(self.old.exists())
        self.assertTrue(self.new.is_dir())
        self.assertEqual(self.build.plugin_version(Path(result["prior_source"])), "0.6.023")
        self.assertEqual(self.build.install_codex(self.source, self.profile)["prior_cache"], "not_needed")
        next_market = self.market("next", "0.6.025")
        next_result = self.build.replace_codex(self.source, next_market, self.profile)
        self.assertEqual(next_result["prior_source"], result["prior_source"])
        self.assertEqual(self.build.plugin_version(Path(next_result["prior_source"])), "0.6.024")

    @unittest.skipUnless(shutil.which("codex"), "local Codex unavailable")
    def test_direct_command_preserves_version_during_internal_rebuild(self):
        (self.profile / "config.toml").unlink()
        self.host("marketplace", "add", str(self.source), "--json")
        self.build.install_codex(self.source, self.profile)
        rebuilt = self.market("internal-rebuild", "0.6.023")
        (rebuilt / "plugins/engineering-skills/internal.txt").write_text("new build")
        command = subprocess.run(
            [sys.executable, "-B", str(BUILD), "install-codex", str(self.source),
             "--staged-marketplace", str(rebuilt), "--codex-home", str(self.profile)],
            cwd=self.root, capture_output=True, text=True,
        )
        self.assertEqual(command.returncode, 0, command.stderr)
        result = json.loads(command.stdout)
        self.assertEqual(result["version"], "0.6.023")
        self.assertEqual((self.old / "internal.txt").read_text(), "new build")
        self.assertFalse((Path(result["prior_source"]) / "internal.txt").exists())

    def test_fallback_only_moves_previous_engineering_version(self):
        old_manifest = self.source / "plugins/engineering-skills/.codex-plugin/plugin.json"
        shutil.copytree(old_manifest.parent.parent, self.old)
        earlier = self.cache / "0.6.022"
        self.build.json_file(earlier / ".codex-plugin/plugin.json", {
            "name": "engineering-skills", "version": "0.6.022",
        })
        sibling = self.cache.parent / "another-product/0.1.0"
        sibling.mkdir(parents=True)
        other_market = self.cache.parent.parent / "another-market/engineering-skills/0.6.023"
        other_market.mkdir(parents=True)
        def host(*args, **kwargs):
            shutil.copytree(old_manifest.parent.parent, self.new)
            return subprocess.CompletedProcess(args, 0, json.dumps({
                "pluginId": self.selector, "name": "engineering-skills", "marketplaceName": "engineering-local-branch",
                "version": self.new.name, "installedPath": str(self.new),
            }), "")
        with patch.object(self.build.subprocess, "run", side_effect=host):
            result = self.build.replace_codex(self.source, self.staged, self.profile)
        self.assertEqual(result["prior_cache"], "retired")
        self.assertEqual([self.build.plugin_version(Path(path)) for path in result["retired_paths"]], ["0.6.022"])
        self.assertEqual(self.build.plugin_version(Path(result["prior_source"])), "0.6.023")
        self.assertFalse(self.old.exists())
        self.assertFalse(earlier.exists())
        self.assertTrue(sibling.is_dir())
        self.assertTrue(other_market.is_dir())

    def test_failed_or_unverified_add_restores_source(self):
        for result, message in (
            (subprocess.CompletedProcess([], 1, "", "host rejected"), "installation failed"),
            (subprocess.CompletedProcess([], 0, "{}", ""), "receipt differs"),
        ):
            with self.subTest(message=message), patch.object(self.build.subprocess, "run", return_value=result):
                with self.assertRaisesRegex(ValueError, message):
                    self.build.replace_codex(self.source, self.staged, self.profile)
                self.assertEqual(self.build.plugin_version(self.source / "plugins/engineering-skills"), "0.6.023")

    def test_rejected_receipt_restores_cache_removed_by_host(self):
        old_plugin = self.source / "plugins/engineering-skills"
        shutil.copytree(old_plugin, self.old)
        before = self.build.installed_tree(self.old)

        def host(*args, **kwargs):
            shutil.rmtree(self.old)
            shutil.copytree(old_plugin, self.new)
            return subprocess.CompletedProcess(args, 0, "{}", "")

        with patch.object(self.build.subprocess, "run", side_effect=host):
            with self.assertRaisesRegex(ValueError, "receipt differs"):
                self.build.replace_codex(self.source, self.staged, self.profile)
        self.assertEqual(self.build.installed_tree(self.old), before)
        self.assertFalse(self.new.exists())
        self.assertEqual(self.build.plugin_version(old_plugin), "0.6.023")

    def test_interrupted_add_restores_prior_source_and_cache(self):
        old_plugin = self.source / "plugins/engineering-skills"
        shutil.copytree(old_plugin, self.old)
        before = self.build.installed_tree(self.old)

        def host(*args, **kwargs):
            shutil.rmtree(self.old)
            shutil.copytree(old_plugin, self.new)
            raise KeyboardInterrupt

        with patch.object(self.build.subprocess, "run", side_effect=host):
            with self.assertRaises(KeyboardInterrupt):
                self.build.replace_codex(self.source, self.staged, self.profile)
        self.assertEqual(self.build.installed_tree(old_plugin), before)
        self.assertEqual(self.build.installed_tree(self.old), before)
        self.assertFalse(self.new.exists())

    def test_concurrent_source_change_preserves_backup_and_current(self):
        old_plugin = self.source / "plugins/engineering-skills"
        original = self.build.installed_tree(old_plugin)

        def host(*args, **kwargs):
            (old_plugin / "concurrent.txt").write_text("another writer")
            raise KeyboardInterrupt

        with patch.object(self.build.subprocess, "run", side_effect=host):
            with self.assertRaisesRegex(ValueError, "source rollback is retained"):
                self.build.replace_codex(self.source, self.staged, self.profile)
        self.assertEqual((old_plugin / "concurrent.txt").read_text(), "another writer")
        snapshots = list((self.source / ".engineering-skills-recovery").glob("update-*/previous"))
        self.assertEqual(len(snapshots), 1)
        self.assertEqual(self.build.installed_tree(snapshots[0]), original)

    def test_preflight_rejects_source_cache_and_mcp_conflicts(self):
        with patch.object(self.build.subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "different registered source"):
                self.build.install_codex(self.staged, self.profile)
            self.old.mkdir(parents=True)
            self.new.mkdir()
            with self.assertRaisesRegex(ValueError, "expected a direct file"):
                self.build.install_codex(self.source, self.profile)
            self.build.json_file(self.staged / "plugins/engineering-skills/.mcp.json", {"mcpServers": {"extra": {}}})
            with self.assertRaisesRegex(ValueError, "changes MCP registration"):
                self.build.replace_codex(self.source, self.staged, self.profile)
            run.assert_not_called()


class NativeMarketplace(unittest.TestCase):
    def run_packaged_assessor(self, skill_dir, record, rules):
        with tempfile.TemporaryDirectory() as folder:
            record_path = Path(folder) / 'record.json'
            rules_path = Path(folder) / 'rules.json'
            record_path.write_text(json.dumps(record))
            rules_path.write_text(json.dumps(rules))
            instructions = (skill_dir / 'SKILL.md').read_text(encoding='utf-8')
            rule_command = next(line.split('`')[1] for line in instructions.splitlines()
                                if '$SKILL_DIR/scripts/assess.py' in line and '--rules RULES.json' in line)
            self.assertEqual(rule_command,
                             'uv run --offline --no-sync python -B "$SKILL_DIR/scripts/assess.py" '
                             'PROJECT_RECORD.json --rules RULES.json')
            completed = subprocess.run(['uv', 'run', '--offline', '--no-sync', 'python', '-B',
                                        str(skill_dir / 'scripts/assess.py'), str(record_path),
                                        '--rules', str(rules_path)], cwd=ROOT,
                                       env=dict(os.environ, SKILL_DIR=str(skill_dir),
                                                UV_CACHE_DIR=str(Path(folder) / 'uv-cache')),
                                       capture_output=True, text=True)
        self.assertEqual(completed.returncode, 1, completed.stderr)
        return json.loads(completed.stdout)

    def test_codex_command_entries_require_explicit_plugin_opt_in(self):
        from harness import commands
        from installers.native.command_skills import verify

        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder).resolve()
            for layout, flags in (("normal", []), ("commands", ["--command-skills"])):
                completed = subprocess.run(
                    [sys.executable, "-B", BUILD, "codex", work / layout, *flags],
                    check=True, capture_output=True, text=True,
                )
                plugin = work / layout / "plugins/engineering-skills"
                rows = {path.name for path in (plugin / "skills").iterdir()
                        if (path / "SKILL.md").is_file()}
                manifest = json.loads((ROOT / "engineering-package.json").read_bytes())
                ordinary = {row["id"] for row in manifest["components"] if row["kind"] == "skill"}
                expected = set(manifest["command_skills"]) if flags else set()
                self.assertEqual(rows, ordinary | expected)
                self.assertEqual(set(json.loads(completed.stdout)["command_skills"]), expected)
                self.assertFalse((plugin / "hooks/hooks.json").exists())
                if flags:
                    for relative, data in verify(ROOT, manifest).items():
                        self.assertEqual((plugin / relative).read_bytes(), data)
        self.assertEqual(len(commands.FAMILIES), len(manifest['command_skills']))

    def test_prompt_opt_in_packages_only_the_selected_hosts_lifecycle_callbacks(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            expected = {
                "codex": {"UserPromptSubmit", "PostToolUse", "Stop"},
                "claude": {"SessionStart", "UserPromptSubmit", "PostToolUse", "PostToolUseFailure", "Stop"},
            }
            for host, names in expected.items():
                with self.subTest(host=host):
                    dest = root / host
                    subprocess.run([sys.executable, "-B", BUILD, host, dest, "--prompt-hook"], check=True,
                                   capture_output=True)
                    hooks = json.loads((dest / "plugins/engineering-skills/hooks/hooks.json").read_bytes())["hooks"]
                    self.assertEqual(set(hooks), names)
                    for name in names - {"SessionStart"}:
                        handler, = hooks[name][0]["hooks"]
                        self.assertTrue(handler["command"].endswith(" harness hook"))

    def assert_catalog(self, rows, expected):
        self.assertCountEqual([row['kb'] for row in rows], expected)
        self.assertFalse([row for row in rows if 'error' in row])

    def test_inventory_rejects_an_extra_or_duplicate_alias(self):
        names = {'engineering', 'ontology-engineering', 'controlled-language'}
        for extra in ('unknown', 'engineering'):
            with self.assertRaises(AssertionError):
                self.assert_catalog([{'kb': key} for key in [*names,extra]], names)

    def test_host_layouts_share_read_only_catalog_launcher(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder).resolve()  # macOS: /var links to /private/var; build.py refuses a linked parent
            registrations = []
            for host, suffix, marketplace in [
                ('codex', '.codex-plugin', '.agents/plugins'),
                ('claude', '.claude-plugin', '.claude-plugin'),
            ]:
                dest = work / host
                subprocess.run([sys.executable, '-B', BUILD, host, dest], check=True, capture_output=True)
                plugin = dest / 'plugins/engineering-skills'
                manifest = json.loads((plugin/suffix/'plugin.json').read_text())
                self.assertEqual(manifest['name'], 'engineering-skills')
                self.assertTrue((dest/marketplace/'marketplace.json').is_file())
                for name in ('engineering-router', 'engineering-writing', 'knowledge-curation', 'knowledge-search'):
                    self.assertTrue((plugin/'skills'/name/'SKILL.md').is_file())
                schema_rel = Path('skills/knowledge-curation/agents/docling-items.json')
                schema = plugin/schema_rel
                self.assertTrue(schema.is_file())
                self.assertEqual(schema.read_bytes(), (ROOT/schema_rel).read_bytes())
                prompt = (plugin/'skills/knowledge-curation/agents/pdf.md').read_text(encoding='utf-8')
                self.assertIn('agents/docling-items.json', prompt)
                guide_rel = Path('kb/SOURCE-BATCHES.md')
                guide = plugin/guide_rel
                self.assertEqual(guide.read_bytes(), (ROOT/guide_rel).read_bytes())
                curation_skill = plugin/'skills/knowledge-curation/SKILL.md'
                self.assertIn('../../kb/SOURCE-BATCHES.md', curation_skill.read_text(encoding='utf-8'))
                guide_link = (curation_skill.parent/'../../kb/SOURCE-BATCHES.md').resolve()
                self.assertEqual(guide_link, guide.resolve())
                self.assertTrue(guide_link.is_file())
                self.assertTrue((plugin/'profiles/README.md').is_file())
                feature_skill = plugin/'skills/feature-tolerances'
                self.assertTrue((feature_skill/'SKILL.md').is_file())
                self.assertIn('Set `SKILL_DIR` to the directory containing the active `SKILL.md`',
                              (feature_skill/'SKILL.md').read_text(encoding='utf-8'))
                self.assertIn('"$SKILL_DIR/scripts/assess.py"',
                              (feature_skill/'SKILL.md').read_text(encoding='utf-8'))
                assessor_rel = Path('skills/feature-tolerances/scripts/assess.py')
                assessor = plugin/assessor_rel
                self.assertTrue(assessor.is_file())
                self.assertEqual(assessor.read_bytes(), (ROOT/assessor_rel).read_bytes())

                selection = {'characteristic': 'mating_fit', 'feature': 'fixture_tenon_joint',
                             'material': 'fixture_softwood', 'quality': 'fixture_hand_fit',
                             'purpose': 'fixture_joinery', 'scale': 'fixture_joint', 'unit': 'mm'}
                rules = []
                cases = [
                    ({'male': '5.3', 'opening': '5'}, {'value': '0.3', 'unit': 'mm'}, 'INTERFERENCE'),
                    ({'male': '200.3', 'opening': '200'}, {'value': '0.3', 'unit': 'mm'}, 'INTERFERENCE'),
                    ({'male': '70', 'opening': '72.98'}, {'value': '-2.98', 'unit': 'mm'}, 'CLEARANCE'),
                ]
                for dimensions, expected_observed, expected_condition in cases:
                    record = {'project': 'Fixture project', 'revision': 'A', 'selection': selection,
                              'measurement': {'type': 'mating_fit', **dimensions, 'axis': 'fixture axis X',
                                              'unit': 'mm', 'source': 'Fixture measurement'},
                              'requirement': {'state': 'UNDEFINED', 'reason': 'Fixture has no sourced rule'}}
                    if dimensions['opening'] == '72.98':
                        record['geometry_checks'] = {'x_total_clearance_mm': '2.98',
                                                     'x_clearance_per_face_mm': '1.49',
                                                     'y_contact_mm': '0', 'tip_male_mm': '90',
                                                     'tip_opening_mm': '95', 'tip_gap_mm': '5',
                                                     'collision_precision_mm': '0.000001'}
                    result = self.run_packaged_assessor(feature_skill, record, rules)
                    assessment = result['assessment']
                    self.assertEqual(assessment['status'], 'OPEN')
                    self.assertFalse(assessment['resolved'])
                    self.assertEqual(assessment['observed'], expected_observed)
                    self.assertEqual(assessment['fit_condition'], expected_condition)
                    self.assertEqual(result['record'], record)
                hook = plugin/'hooks/hooks.json'
                self.assertEqual(hook.is_file(), host == 'claude')
                if host == 'claude':
                    command = json.loads(hook.read_text())['hooks']['SessionStart'][0]['hooks'][0]['command']
                    self.assertIn('session_start.py', command)
                    # The shell runs the command string of hooks.json, as Claude Code does.
                    output = subprocess.run(['/bin/sh', '-c', command], check=True, capture_output=True, text=True,
                                            env=dict(os.environ, CLAUDE_PLUGIN_ROOT=str(plugin),
                                                     XDG_STATE_HOME=str(work / 'empty-state'))).stdout
                    context = json.loads(output)['hookSpecificOutput']
                    self.assertEqual(context['hookEventName'], 'SessionStart')
                    self.assertEqual(context['additionalContext'],
                                     (ROOT/'skills/engineering-router/SKILL.md').read_text(encoding='utf-8'))
                self.assertFalse(list(dest.rglob('*.sqlite*')))
                registrations.append(json.loads((plugin/'.mcp.json').read_text())['mcpServers']['engineering-knowledge'])
            self.assertEqual(*registrations)

            spec = registrations[0]
            self.assertEqual(spec['args'][:4], ['run', '--no-sync', '--offline', '--no-cache'])
            bad_cache = work / 'cache-file'
            bad_cache.touch()
            home = work / 'home'
            home.mkdir()
            env = dict(os.environ, UV_CACHE_DIR=str(bad_cache), HOME=str(home), XDG_CONFIG_HOME=str(home/'config'),
                       XDG_STATE_HOME=str(home/'state'), XDG_DATA_HOME=str(home/'data'))
            for key in ('PYTHONPATH', 'XDG_CACHE_HOME', 'ENGINEERING_SKILLS_BINDING', 'ENGINEERING_SKILLS_RUNTIME'):
                env.pop(key, None)
            requests = [
                dict(jsonrpc='2.0', id=1, method='initialize', params=dict(protocolVersion='2025-06-18')),
                dict(jsonrpc='2.0', method='notifications/initialized'),
                dict(jsonrpc='2.0', id=2, method='tools/call', params=dict(name='list_kbs')),
                dict(jsonrpc='2.0', id=3, method='tools/call', params=dict(name='get', arguments={
                    'kb': 'engineering', 'id': 'R-JRC-B2-PRESSURE', 'rev': 1})),
            ]
            project_subdir = work / 'user_project' / 'subdirectory'
            project_subdir.mkdir(parents=True)
            canonical = {'engineering', 'ontology-engineering', 'controlled-language', 'software-engineering'}
            timeout = 300  # ends a server that hangs; the test measures no speed
            # A server reads a file without a stored check completely. Take the checks that this computer stored, and
            # store the absent ones as the build of the search index does. A stamp of an older file has no effect.
            setting = settings.value('MCP_CATALOG', '')
            local = mcp_catalog.read_config(settings.path('MCP_CATALOG', setting)) if setting else {}
            files = [ROOT / value for value in mcp_catalog.read_config(mcp_catalog.CANONICAL_FILE).values()]
            files += [settings.path('MCP_CATALOG', setting).parent / value for value in local.values()]
            stored = [(path, mcp_catalog.read_passed_check(path)) for path in files if path.is_file()]
            with patch.dict(os.environ, HOME=str(home)):
                os.environ.pop('XDG_CACHE_HOME', None)
                for path, check in stored:
                    if check == mcp_catalog.passed_check(mcp_catalog.catalog_file_stamp(path)):
                        target = mcp_catalog.passed_check_file(path)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_text(json.dumps(check))
                    else:
                        self.assertTrue(mcp_catalog.store_file_check(path))

            async def launch(cwd):
                start = time.monotonic()
                process = await asyncio.create_subprocess_exec(
                    spec['command'], *spec['args'], cwd=cwd, env=env, stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE)
                try:
                    process.stdin.write(('\n'.join(map(json.dumps, requests))+'\n').encode())
                    await process.stdin.drain()
                    process.stdin.close()
                    replies = {}
                    for _ in range(3):
                        line = await process.stdout.readline()
                        self.assertTrue(line, 'launcher stopped before a reply')
                        reply = json.loads(line)
                        self.assertIn('result', reply, reply)
                        replies[reply['id']] = reply['result']
                        if reply['id'] == 2:
                            self.assertFalse(reply['result']['isError'], reply)
                            elapsed = time.monotonic() - start
                    self.assertEqual(await process.wait(), 0)
                    return replies[2], replies[3], elapsed
                finally:
                    if process.returncode is None:
                        process.kill()
                        await process.wait()

            def verify(cwd, expected):
                inventory, resource, elapsed = asyncio.run(asyncio.wait_for(launch(cwd), timeout))
                result = inventory['structuredContent']['result']
                self.assert_catalog(result, expected)
                print(f'list_kbs cwd={cwd.name} aliases={len(expected)} elapsed_s={elapsed:.3f} timeout_s={timeout}',
                      file=sys.stderr, flush=True)
                detail = resource['structuredContent']['result']['result']
                self.assertEqual((detail['id'], detail['rev'], detail['source']),
                                 ('R-JRC-B2-PRESSURE', 1, 'JRC-B2-PRESSURE'))
                self.assertEqual(detail['citation']['edition_id'], 'ed-098bb75373494ce1b05fd14a')
                self.assertIn('printed pp. 140–141', detail['citation']['locator'])
                return detail['citation']

            default_citation = verify(project_subdir, canonical | set(local))
            project = project_subdir.parent
            subprocess.run([sys.executable, '-B', ROOT/'installers/multiclient/adapter/bind_runtime.py',
                            '--project', project, '--runtime', ROOT], check=True, capture_output=True)
            (project/'.engineering-skills/data.json').write_text(json.dumps({'data_root': str(ROOT)}))
            self.assertFalse(list(project.rglob('*.sqlite*')))
            for cwd in (project, project_subdir):
                self.assertEqual(verify(cwd, canonical), default_citation)
            fixture = work / 'fixture.sqlite3'
            db = sqlite3.connect(fixture)
            try:
                db.executescript((ROOT/'kb/schema.sql').read_text())
            finally:
                db.close()
            (project/'extra.json').write_text(json.dumps({'fixture':str(fixture)}))
            (project/'.engineering-skills/data.json').write_text(
                json.dumps({'data_root':str(ROOT),'catalog':'extra.json'}))
            for cwd in (project, project_subdir):
                self.assertEqual(verify(cwd, canonical | {'fixture'}), default_citation)
