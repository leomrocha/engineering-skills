"""Verify the native package layout and execute its shared MCP registration."""
from contextlib import ExitStack
import json
import shlex
import shutil
import signal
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
from phase1_wave_fixture import absolute_path, file_digest, load_wave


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


class ClaudeInstallWithoutHost(unittest.TestCase):
    """Run install-claude with a `claude` program that records nothing. The test writes the profile records."""

    selector = "engineering-skills@engineering-local-branch"

    def setUp(self):
        from installers.native import build
        self.build = build
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.profile = self.root / "profile"
        self.source = self.market("registered", "first")
        self.plugin = self.source / "plugins/engineering-skills"
        self.recovery = self.source / ".engineering-skills-recovery"
        self.build.json_file(self.profile / "plugins/known_marketplaces.json", {
            "engineering-local-branch": {"source": {"source": "directory", "path": str(self.source)}}})
        (self.root / "bin").mkdir()
        self.enterContext(patch.dict(os.environ, HOME=str(self.root), CLAUDE_CONFIG_DIR=str(self.profile),
                                     PATH=str(self.root / "bin") + os.pathsep + os.environ["PATH"]))

    def market(self, name, marker):
        return LocalClaudeInstall.market(self, name, "0.6.023", marker)

    def host(self, script):
        program = self.root / "bin/claude"
        program.write_text("#!/bin/sh\n" + script)
        program.chmod(0o755)

    def command(self, *args):
        return [sys.executable, "-B", str(BUILD), "install-claude", str(self.source), *map(str, args)]

    def marker(self, root):
        return (Path(root) / "marker.txt").read_text()

    def test_a_second_run_of_one_staged_package_keeps_the_prior_source(self):
        staged = self.market("staged", "second")
        with patch.object(self.build, "install_claude", return_value={"status": "INSTALLED"}):
            first = self.build.replace_claude(self.source, staged)
            second = self.build.replace_claude(self.source, staged)
            self.assertEqual(second["prior_source"], first["prior_source"])
            self.assertEqual(self.marker(second["prior_source"]), "first")
            self.build.replace_claude(self.source)
        self.assertEqual(self.marker(self.plugin), "first")

    def test_a_termination_signal_returns_the_prior_source(self):
        started = self.root / "started"
        self.host(f'[ -e "{started}" ] && exit 0\n: > "{started}"\nexec sleep 60\n')
        process = subprocess.Popen(self.command("--staged-marketplace", self.market("staged", "second")),
                                   cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(process.kill)
        deadline = time.monotonic() + 60
        while not started.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        process.terminate()
        _, error = process.communicate(timeout=60)
        self.assertEqual(process.returncode, 128 + signal.SIGTERM, error)
        self.assertIn("stopped by SIGTERM", error)
        self.assertEqual(self.marker(self.plugin), "first")
        self.assertEqual(list(self.recovery.iterdir()), [])

    def test_an_unfinished_replacement_stops_the_next_run_and_names_the_folder(self):
        self.host("exit 0\n")
        kept = self.recovery / "update-killed/previous"
        shutil.copytree(self.plugin, kept)
        for args in (("--staged-marketplace", self.market("staged", "second")), ("--restore",)):
            with self.subTest(args[0]):
                result = subprocess.run(self.command(*args), cwd=self.root, capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, 2)
                self.assertIn(str(kept), result.stderr)
        self.assertEqual(self.marker(self.plugin), "first")

    def test_the_reply_names_profile_skills_that_stay_in_the_model_context(self):
        hidden = "disable-model-invocation: true\n"
        for name, extra in (("eng_sk_status", ""), ("eng_sk_vpn", hidden)):
            for root in (self.plugin, self.profile):
                skill = root / "skills" / name / "SKILL.md"
                skill.parent.mkdir(parents=True)
                skill.write_text(f"---\n{extra if root == self.profile else ''}name: {name}\n---\n")
        host = self.build.ClaudeHost(self.source, self.profile, self.root)
        self.assertEqual(host.loaded_skill_copies(self.plugin), [str(self.profile / "skills/eng_sk_status")])


@unittest.skipUnless(shutil.which("claude"), "local Claude Code unavailable")
class LocalClaudeInstall(unittest.TestCase):
    """Run the real `claude plugin` commands in a disposable profile and HOME."""

    selector = "engineering-skills@engineering-local-branch"

    def setUp(self):
        from installers.native import build
        self.build = build
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.profile, home = self.root / "profile", self.root / "home"
        self.profile.mkdir()
        home.mkdir()
        self.enterContext(patch.dict(os.environ, HOME=str(home), CLAUDE_CONFIG_DIR=str(self.profile)))
        self.source = self.market("registered", "0.6.023", "first")
        self.plugin = self.source / "plugins/engineering-skills"
        self.claude("marketplace", "add", str(self.source))

    def market(self, name, version, marker, market="engineering-local-branch"):
        root = self.root / name
        self.build.json_file(root / ".claude-plugin/marketplace.json", {
            "name": market, "owner": {"name": "engineering-skills"},
            "plugins": [{"name": "engineering-skills", "source": "./plugins/engineering-skills"}],
        })
        plugin = root / "plugins/engineering-skills"
        self.build.json_file(plugin / ".claude-plugin/plugin.json", {
            "name": "engineering-skills", "version": version, "description": "fixture"})
        self.build.json_file(plugin / ".mcp.json", {"mcpServers": {}})
        (plugin / "marker.txt").write_text(marker)
        return root

    def claude(self, *args, cwd=None):
        return subprocess.run(("claude", "plugin", *args), cwd=cwd or self.root, check=True,
                              capture_output=True, text=True, timeout=300).stdout

    def installed(self):
        rows = json.loads(self.claude("list", "--json"))
        return [(row["version"], row["enabled"], (Path(row["installPath"]) / "marker.txt").read_text())
                for row in rows if row["id"] == self.selector]

    def test_install_update_rebuild_and_restore(self):
        other = self.market("other", "1.0.0", "other", market="other-market")
        self.claude("marketplace", "add", str(other))
        self.claude("install", "engineering-skills@other-market")
        other_row = lambda: next(row for row in json.loads(self.claude("list", "--json"))
                                 if row["id"] == "engineering-skills@other-market")
        kept = other_row()

        first = self.build.install_claude(self.source, self.profile)
        self.assertEqual((first["status"], first["old_version"]), ("INSTALLED", None))
        self.assertEqual(self.build.install_claude(self.source, self.profile)["status"], "UNCHANGED")
        self.claude("disable", self.selector)

        newer = self.market("newer", "0.6.024", "second")
        command = subprocess.run(
            [sys.executable, "-B", str(BUILD), "install-claude", str(self.source),
             "--staged-marketplace", str(newer), "--claude-home", str(self.profile)],
            cwd=self.root, capture_output=True, text=True, timeout=300)
        self.assertEqual(command.returncode, 0, command.stderr)
        result = json.loads(command.stdout)
        self.assertEqual((result["old_version"], result["version"]), ("0.6.023", "0.6.024"))
        self.assertEqual(self.build.plugin_version(Path(result["prior_source"]), ".claude-plugin"), "0.6.023")
        self.assertIn("--restore", result["recovery"])
        self.assertEqual(self.installed(), [("0.6.024", False, "second")])

        rebuilt = self.market("rebuilt", "0.6.024", "rebuilt")
        self.build.replace_claude(self.source, rebuilt, self.profile)
        self.assertEqual(self.installed(), [("0.6.024", False, "rebuilt")])

        with self.assertRaisesRegex(ValueError, "would downgrade"):
            self.build.replace_claude(self.source, self.market("older", "0.6.022", "older"), self.profile)
        self.assertEqual((self.plugin / "marker.txt").read_text(), "rebuilt")

        self.build.replace_claude(self.source, None, self.profile)
        self.assertEqual(self.installed(), [("0.6.024", False, "second")])
        self.assertEqual(other_row(), kept)

    def test_project_scope_is_updated_in_its_project(self):
        project = self.root / "project"
        project.mkdir()
        self.claude("install", self.selector, "--scope", "project", cwd=project)
        result = self.build.replace_claude(self.source, self.market("newer", "0.6.024", "second"), self.profile)
        row, = result["installations"]
        self.assertEqual((row["scope"], row["projectPath"], row["old_version"]), ("project", str(project), "0.6.023"))
        self.assertEqual((Path(row["installedPath"]) / "marker.txt").read_text(), "second")

    def test_a_record_of_a_deleted_project_folder_is_skipped(self):
        project = self.root / "project"
        project.mkdir()
        self.claude("install", self.selector)
        self.claude("install", self.selector, "--scope", "local", cwd=project)
        shutil.rmtree(project)
        for label, staged in (("new version", self.market("newer", "0.6.024", "second")),
                              ("same version", self.market("rebuilt", "0.6.024", "rebuilt"))):
            with self.subTest(label):
                result = self.build.replace_claude(self.source, staged, self.profile)
                self.assertEqual([row["scope"] for row in result["installations"]], ["user"])
                self.assertEqual([(row["scope"], row["projectPath"]) for row in result["skipped"]],
                                 [("local", str(project))])
                marker = (staged / "plugins/engineering-skills/marker.txt").read_text()
                self.assertEqual((Path(result["installations"][0]["installedPath"]) / "marker.txt").read_text(), marker)

    def test_failure_restores_source_and_installed_bytes(self):
        self.build.install_claude(self.source, self.profile)
        run = self.build.ClaudeHost.run
        for label, staged in (("new version", self.market("newer", "0.6.024", "second")),
                              ("same version", self.market("rebuilt", "0.6.023", "rebuilt"))):
            failed = []

            def fail_after(host, *args, **kwargs):
                output = run(host, *args, **kwargs)
                if args[0] in ("update", "uninstall") and not failed:
                    failed.append(args[0])
                    raise ValueError("host stopped")
                return output

            with self.subTest(label), patch.object(self.build.ClaudeHost, "run", fail_after):
                with self.assertRaisesRegex(ValueError, "host stopped"):
                    self.build.replace_claude(self.source, staged, self.profile)
            self.assertEqual((self.plugin / "marker.txt").read_text(), "first")
            self.assertEqual(self.installed(), [("0.6.023", True, "first")])

    def test_preflight_rejects_another_registration(self):
        staged = self.market("unregistered", "0.6.024", "second")
        with self.assertRaisesRegex(ValueError, "different registered source"):
            self.build.install_claude(staged, self.profile)
        self.build.json_file(staged / "plugins/engineering-skills/.mcp.json", {"mcpServers": {"extra": {}}})
        with self.assertRaisesRegex(ValueError, "changes MCP registration"):
            self.build.replace_claude(self.source, staged, self.profile)
        self.assertEqual(self.installed(), [])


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

    def test_claude_build_adds_hooks_program_commands_and_agents(self):
        from installers.native import activate_local

        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder).resolve()
            for name, flags in (("default", []), ("quiet", ["--no-prompt-hook"])):
                subprocess.run([sys.executable, "-B", BUILD, "claude", work / name, *flags], check=True,
                               capture_output=True)
            plugin = work / "default/plugins/engineering-skills"
            hooks = json.loads((plugin / "hooks/hooks.json").read_bytes())["hooks"]
            self.assertEqual(set(hooks), {"SessionStart", "UserPromptSubmit", "PostToolUse", "PostToolUseFailure",
                                          "Stop", "SubagentStart", "PreToolUse"})
            check, = hooks.pop("PreToolUse")
            self.assertEqual((check["matcher"], check["hooks"][0]["timeout"]), ("Bash", 5))
            self.assert_command_hook(plugin, check["hooks"][0]["command"], work)
            handlers = {name: hooks[name][0]["hooks"][0] for name in hooks}
            self.assertEqual({handler["timeout"] for handler in handlers.values()}, {2147483})
            self.assertEqual({handler["command"] for name, handler in handlers.items() if name != "SessionStart"},
                             {shlex.join([*activate_local.launcher(), "hook"]) + " || exit 1"})
            quiet = json.loads((work / "quiet/plugins/engineering-skills/hooks/hooks.json").read_bytes())["hooks"]
            self.assertEqual(list(quiet), ["SessionStart"])
            self.assertFalse((work / "quiet/plugins/engineering-skills/hooks/command_hook.py").exists())

            program = plugin / "bin/eng_sk"
            self.assertTrue(os.access(program, os.X_OK))
            self.assertEqual(program.read_bytes(), activate_local.launcher_change(work)[1])

            manifest = json.loads((ROOT / "engineering-package.json").read_bytes())
            for skill in manifest["command_skills"]:
                lines = (plugin / "skills" / skill / "SKILL.md").read_text().split("\n")
                source = (ROOT / "skills" / skill / "SKILL.md").read_text().split("\n")
                self.assertEqual(lines, [source[0], "disable-model-invocation: true", *source[1:]])
            self.assertNotIn("disable-model-invocation",
                             (plugin / "skills/engineering-router/SKILL.md").read_text())

            agents = sorted((plugin / "agents").glob("*.md"))
            self.assertEqual([path.stem for path in agents],
                             ["dreamon-helper", "engineering-review", "knowledge-search", "software-engineering"])
            helper = (plugin / "agents/dreamon-helper.md").read_text()
            for part in ("tools: Read, Grep, Glob, Bash, Write, Edit, mcp__plugin_engineering-skills_engineering-knowledge\n",
                         "eng_sk /eng_sk_dreamon review --assignment ID", "eng_sk record"):
                self.assertIn(part, helper)
            self.assertIn("plugin agent `engineering-skills:dreamon-helper`",
                          (plugin / "skills/eng_sk_dreamon/SKILL.md").read_text())
            for path in agents:
                _, front, body = path.read_text().split("---\n", 2)
                self.assertIn(f"name: {path.stem}\n", front)
                self.assertNotIn("model:", front)
                # The helper of DreamOn writes a correction in its own folder.
                self.assertIn("Make no commit" if path == plugin / "agents/dreamon-helper.md" else "gives no permission", body)

    def assert_command_hook(self, plugin, command, work):
        """Run the command string of hooks.json in a shell, as the client does, for the commands of an agent."""
        def run(text, **fields):
            event = dict(session_id="s", cwd=str(ROOT), permission_mode="default", tool_name="Bash",
                         tool_input=dict(command=text), **fields)
            done = subprocess.run(command, shell=True, input=json.dumps(event) + "\n", text=True, capture_output=True, env={
                **{key: value for key, value in os.environ.items() if not key.startswith("CLAUDE")},
                "CLAUDE_PLUGIN_ROOT": str(plugin), "ENGINEERING_SKILLS_STATE": str(work / "command-state")})
            self.assertEqual(done.returncode, 0, done.stderr)
            return json.loads(done.stdout)["hookSpecificOutput"] if done.stdout else {}

        self.assertEqual(run("ls"), {})
        self.assertIn("rule `discard`", run("git stash")["additionalContext"])
        self.assertEqual([run("git push").get("permissionDecision") for _ in range(2)], ["deny", "ask"])
        self.assertIn("Go on with the other work", run("git push", agent_id="a")["permissionDecisionReason"])
        for name in ("command_hook.py", "command_hook.sh"):
            program = plugin / "hooks" / name
            program.rename(program.with_suffix(".absent"))
            self.assertEqual(run("git push"), {})
            program.with_suffix(".absent").rename(program)

    def test_prompt_opt_in_packages_only_the_selected_hosts_lifecycle_callbacks(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            expected = {
                "codex": {"UserPromptSubmit", "PostToolUse", "Stop"},
                "claude": {"SessionStart", "UserPromptSubmit", "PostToolUse", "PostToolUseFailure", "Stop",
                           "SubagentStart", "PreToolUse"},
            }
            for host, names in expected.items():
                with self.subTest(host=host):
                    dest = root / host
                    subprocess.run([sys.executable, "-B", BUILD, host, dest, "--prompt-hook"], check=True,
                                   capture_output=True)
                    hooks = json.loads((dest / "plugins/engineering-skills/hooks/hooks.json").read_bytes())["hooks"]
                    self.assertEqual(set(hooks), names)
                    for name in names - {"SessionStart", "PreToolUse"}:
                        handler, = hooks[name][0]["hooks"]
                        suffix = " harness hook || exit 1" if host == "claude" else " harness hook"
                        self.assertTrue(handler["command"].endswith(suffix))

    def assert_catalog(self, rows, expected):
        self.assertCountEqual([row['kb'] for row in rows], expected)
        self.assertFalse([row for row in rows if 'error' in row])

    def test_inventory_rejects_an_extra_or_duplicate_alias(self):
        names = {'engineering', 'ontology-engineering', 'controlled-language'}
        for extra in ('unknown', 'engineering'):
            with self.assertRaises(AssertionError):
                self.assert_catalog([{'kb': key} for key in [*names,extra]], names)

    def test_host_layouts_share_read_only_catalog_launcher(self):
        from test_mcp_catalog import temporary_project_data, wave_environment

        wave = load_wave(required=("native_artifacts",))
        if wave:
            local_settings = ROOT / '.env.local'
            self.assertFalse(local_settings.exists() or local_settings.is_symlink(),
                             "wave unbound launcher requires no checkout-local settings")
            self.assertFalse(settings.value('MCP_CATALOG', ''),
                             "wave unbound launcher requires the generic canonical catalog")
        with tempfile.TemporaryDirectory() as folder, ExitStack() as scopes:
            work = Path(folder).resolve()  # macOS: /var links to /private/var; build.py refuses a linked parent
            registrations = []
            for host, suffix, marketplace in [
                ('codex', '.codex-plugin', '.agents/plugins'),
                ('claude', '.claude-plugin', '.claude-plugin'),
            ]:
                if wave:
                    dest = wave['native_artifacts'][host]['path']
                else:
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
                self.assertEqual(hook.is_file(), bool(wave) or host == 'claude')
                if wave:
                    self.assertIn('UserPromptSubmit', json.loads(hook.read_text())['hooks'])
                if host == 'claude':
                    command = json.loads(hook.read_text())['hooks']['SessionStart'][0]['hooks'][0]['command']
                    self.assertIn('session_start.py', command)
                    # The shell runs the command string of hooks.json, as Claude Code does.
                    hook_env = wave_environment(wave, work) if wave else dict(os.environ)
                    output = subprocess.run(['/bin/sh', '-c', command], cwd=work, check=True, capture_output=True, text=True,
                                            env=dict(hook_env, CLAUDE_PLUGIN_ROOT=str(plugin), HOME=str(work/'hook-home'),
                                                     # A project without a log. The log of this project adds a line.
                                                     CLAUDE_PROJECT_DIR=str(work),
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
            if wave:
                self.assertEqual(spec['args'][4:6], ['--project', str(ROOT)])
            bad_cache = work / 'cache-file'
            bad_cache.touch()
            home = work / 'home'
            home.mkdir()
            env = dict(os.environ, UV_CACHE_DIR=str(bad_cache), HOME=str(home), XDG_CONFIG_HOME=str(home/'config'),
                       XDG_STATE_HOME=str(home/'state'), XDG_DATA_HOME=str(home/'data'))
            for key in ('PYTHONPATH', 'XDG_CACHE_HOME', 'ENGINEERING_SKILLS_BINDING', 'ENGINEERING_SKILLS_RUNTIME'):
                env.pop(key, None)
            if wave:
                env['ENGINEERING_SKILLS_STATE'] = str(work / 'unbound-state')
                env.pop('ENGINEERING_SKILLS_WORKSPACE_FILE', None)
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
            data_root = absolute_path(wave.get('canonical_data_root', str(ROOT)), 'canonical_data_root') if wave else ROOT
            official = [data_root / value for value in mcp_catalog.read_config(mcp_catalog.CANONICAL_FILE).values()]
            if wave and any(not path.is_file() for path in official):
                self.fail('wave requires the official databases in place')
            canonical_pins = {path: file_digest(path) for path in official if path.is_file()}
            self.addCleanup(lambda: self.assertEqual(canonical_pins,
                                                     {path: file_digest(path) for path in canonical_pins}))
            timeout = 300  # ends a server that hangs; the test measures no speed
            # A server reads a file without a stored check completely. Take the checks that this computer stored, and
            # store the absent ones as the build of the search index does. A stamp of an older file has no effect.
            setting = settings.value('MCP_CATALOG', '')
            local = mcp_catalog.read_config(settings.path('MCP_CATALOG', setting)) if setting else {}
            files = list(dict.fromkeys([*official, *(ROOT / value for value in
                                                     mcp_catalog.read_config(mcp_catalog.CANONICAL_FILE).values())]))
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

            def verify(cwd, expected, environment=env):
                start = time.monotonic()
                process = subprocess.run(
                    [spec['command'], *spec['args']], cwd=cwd, env=environment, timeout=timeout,
                    input=('\n'.join(map(json.dumps, requests))+'\n').encode(), capture_output=True)
                elapsed = time.monotonic() - start
                self.assertEqual(process.returncode, 0, process.stderr)
                self.assertNotIn(b'boundary attribution unavailable', process.stderr)
                replies = {}
                for line in process.stdout.splitlines():
                    reply = json.loads(line)
                    self.assertIn('result', reply, reply)
                    self.assertNotIn(reply['id'], replies)
                    replies[reply['id']] = reply['result']
                self.assertEqual(set(replies), {1, 2, 3})
                inventory, resource = replies[2], replies[3]
                self.assertFalse(inventory['isError'], inventory)
                self.assertFalse(resource['isError'], resource)
                result = inventory['structuredContent']['result']
                self.assert_catalog(result, expected)
                print(f'catalog_session cwd={cwd.name} aliases={len(expected)} elapsed_s={elapsed:.3f} timeout_s={timeout}',
                      file=sys.stderr, flush=True)
                detail = resource['structuredContent']['result']['result']
                self.assertEqual((detail['id'], detail['rev'], detail['source']),
                                 ('R-JRC-B2-PRESSURE', 1, 'JRC-B2-PRESSURE'))
                self.assertEqual(detail['citation']['edition_id'], 'ed-098bb75373494ce1b05fd14a')
                self.assertIn('printed pp. 140–141', detail['citation']['locator'])
                return detail['citation']

            default_citation = verify(project_subdir, canonical | set(local))
            if wave:
                project = wave['project']
                project_subdir = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='catalog-', dir=project)))
                bound_env = wave_environment(wave, work)
                bound_env['UV_CACHE_DIR'] = str(bad_cache)
            else:
                project = project_subdir.parent
                subprocess.run([sys.executable, '-B', ROOT/'installers/multiclient/adapter/bind_runtime.py',
                                '--project', project, '--runtime', ROOT], check=True, capture_output=True)
                bound_env = env
            configure = scopes.enter_context(temporary_project_data(project))
            configure({'data_root': str(data_root)})
            database_paths = set(project.rglob('*.sqlite*'))
            if wave:
                self.assertTrue(database_paths.isdisjoint(official))
                self.addCleanup(lambda: self.assertEqual(set(project.rglob('*.sqlite*')), database_paths))
            else:
                self.assertFalse(database_paths)
            for cwd in (project, project_subdir):
                self.assertEqual(verify(cwd, canonical, bound_env), default_citation)
            fixture = work / 'fixture.sqlite3'
            db = sqlite3.connect(fixture)
            try:
                db.executescript((ROOT/'kb/schema.sql').read_text())
            finally:
                db.close()
            extra = work/'extra.json' if wave else project/'extra.json'
            extra.write_text(json.dumps({'fixture':str(fixture)}))
            configure({'data_root':str(data_root),'catalog':str(extra)})
            for cwd in (project, project_subdir):
                self.assertEqual(verify(cwd, canonical | {'fixture'}, bound_env), default_citation)


class PostgresqlDriver(unittest.TestCase):
    """The reply names the driver of the registered interpreter. No test starts an installation."""

    def run_main(self, *options, fault=None):
        import contextlib
        import io
        from unittest.mock import patch
        from harness import local_models
        from installers.native import build
        self.asked = []
        out, err, installed = io.StringIO(), io.StringIO(), []

        def install(**options):
            installed.append(options)
            if fault:
                raise ValueError(fault)

        state = dict(driver=None if fault else '3.3.0', interpreter='/env/python', install='uv sync --extra postgresql')
        with patch.object(build, 'build', return_value=dict(version='1')), patch.object(local_models, 'install_driver', install), \
                patch.object(local_models, 'driver_state', lambda **options: self.asked.append(options) or state), patch.object(sys, 'argv', ['build.py', 'claude', '/new', *options]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                build.main()
                code = 0
            except SystemExit as stop:
                code = stop.code
        self.assertEqual(json.loads(out.getvalue()), dict(version='1', postgresql=state))
        return code, installed, err.getvalue()

    def test_the_reply_names_the_driver_and_installs_it_on_request_only(self):
        self.assertEqual(self.run_main(), (0, [], ''))
        self.assertEqual(self.asked, [dict(root=ROOT)])
        self.assertEqual(self.run_main('--postgresql'), (0, [dict(root=ROOT)], ''))
        checkout = dict(root=Path('/checkout'), seconds=0)
        self.assertEqual(self.run_main('--checkout', '/checkout', '--postgresql', '--postgresql-seconds', '0'), (0, [checkout], ''))
        self.assertEqual(self.asked, [checkout])

    def test_an_installed_plugin_names_its_checkout(self):
        from installers.native import build
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder)
            self.assertEqual(build.registered_checkout(source), ROOT)
            file = source / 'plugins' / build.PACKAGE / '.mcp.json'
            file.parent.mkdir(parents=True)
            file.write_text(json.dumps(dict(mcpServers={'engineering-knowledge': dict(args=['run', '--project', '/checkout', 'python'])})))
            self.assertEqual(build.registered_checkout(source), Path('/checkout'))

    def test_a_failed_installation_of_the_driver_keeps_the_result_of_the_plugin(self):
        code, installed, text = self.run_main('--postgresql', fault='no network')
        self.assertEqual((code, installed), (2, [dict(root=ROOT)]))
        self.assertIn('claude is complete, and the PostgreSQL driver is not installed: no network', text)
