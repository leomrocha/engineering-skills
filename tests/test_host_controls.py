"""Verify reversible host controls in disposable project and profile directories."""

import json
import os
import shlex
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch

from harness import commands
from harness.cli import control, menu, prompt_hook
from harness.state import Store
from installers.multiclient.adapter.bind_runtime import tree_hash
from installers.native import activate_local as local
from installers.native import component_controls as host
from installers.native.build import LAUNCH

ROOT = Path(__file__).resolve().parents[1]
HOOK = "UserPromptSubmit"


class HostControls(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.project = self.root / "project with space"
        self.project.mkdir()
        self.home = self.root / "home"
        self.home.mkdir()
        self.profile = self.home / ".codex"
        self.profile.mkdir()
        patcher = patch.dict(os.environ, HOME=str(self.home), CODEX_HOME=str(self.profile),
                             XDG_STATE_HOME=str(self.root / "state"))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.store = Store(self.project)
        self.project_config = self.project / ".codex/config.toml"
        self.user_config = self.profile / "config.toml"
        self.hooks = self.project / ".codex/hooks.json"

    def start_hooks(self):
        stage = self.root / "activation"
        approval = local.preview(stage, project=self.project)["approval"]
        local.install(stage, approval)
        record = json.loads(self.hooks.read_bytes())
        sibling = {"type": "command", "command": "fixture sibling"}
        other_event = [{"hooks": [{"type": "command", "command": "fixture event"}]}]
        record["hooks"][HOOK][0]["hooks"].append(sibling)
        record["hooks"]["SessionStart"] = other_event
        self.hooks.write_text(json.dumps(record, indent=4) + "\n", encoding="utf-8")
        return sibling, other_event

    def skill_fixture(self):
        skills = self.project / ".agents/skills"
        registry = self.project / ".engineering-skills/registry.json"
        registry.parent.mkdir(exist_ok=True)
        names = ("engineering-router", "engineering-writing")
        registry.write_text(json.dumps(dict(schema=1, clients={
            "codex": dict(skills_dir=".agents/skills", selected_skills=list(names)),
        })))
        rows = {}
        for name in names:
            folder = skills / name
            folder.mkdir(parents=True)
            (folder / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Fixture skill.\n---\n\nShow help.\n")
            rows[name] = dict(source="fixture", sourceType="local", tree_sha256=tree_hash(folder))
        (self.project / "skills-lock.json").write_text(json.dumps(dict(version=host.LOCK_VERSION, skills=rows)))
        return skills / names[0] / "SKILL.md", skills / names[1] / "SKILL.md"

    def server_fixture(self):
        self.project_config.parent.mkdir(exist_ok=True)
        data = ""
        for key, operation in (("engineering-knowledge", "mcp"), ("engineering-actions", "actions")):
            args = ["run", "--offline", "--no-sync", "--no-cache", "--project", str(ROOT),
                    "python", "-B", str(ROOT / LAUNCH), operation]
            data += f'[mcp_servers."{key}"]\ncommand = "uv"\nargs = {json.dumps(args)}\n\n'
        self.project_config.write_text(data)
        return self.project_config.read_bytes()

    def apply(self, line):
        preview = control(self.store, line)
        self.assertEqual(preview["status"], "PREVIEW")
        result = host.apply(self.store, commands.parse(line), preview["approval"])
        self.assertEqual(result["status"], "RELOAD_REQUIRED")
        self.assertEqual(result["observed"], "UNKNOWN")
        return result

    def test_detach_reattach_preserves_siblings_and_restores_exact_bytes(self):
        sibling, other = self.start_hooks()
        original = self.hooks.read_bytes()
        line = "/eng_sk_hook detach"
        preview = control(self.store, line)
        self.assertEqual(preview["status"], "PREVIEW")
        self.assertEqual(self.hooks.read_bytes(), original)
        result = host.apply(self.store, commands.parse(line), preview["approval"])
        self.assertEqual(result["status"], "RELOAD_REQUIRED")
        self.assertEqual(control(self.store, "/eng_sk_hook status")["entries"][0]["registration"], "detached")
        receipt = self.store.base / "host-controls" / (result["approval"] + ".json")
        self.assertNotIn(sibling["command"], receipt.read_text())
        self.assertNotIn(other[0]["hooks"][0]["command"], receipt.read_text())
        data = json.loads(self.hooks.read_bytes())["hooks"]
        self.assertEqual(data[HOOK], [{"hooks": [sibling]}])
        self.assertEqual(data["SessionStart"], other)
        self.assertTrue(all(not data[name] for name in local.LIFECYCLE_EVENTS["codex"]))
        self.assertEqual(control(self.store, line)["status"], "NO_CHANGE")
        control(self.store, "/eng_sk_harness off")
        control(self.store, "/eng_sk_mcp disable engineering-actions")
        control(self.store, "/eng_sk_mcp disable engineering-knowledge")
        binary = self.home / ".local/bin/eng_sk"
        detached = json.loads(subprocess.check_output([binary, "/eng_sk_hook", "attach"], cwd=self.project))
        self.assertEqual(detached["status"], "PREVIEW")
        recovery = json.loads(subprocess.check_output([binary, "/eng_sk_harness", "on"], cwd=self.project))
        self.assertTrue(recovery["policy"]["harness"])
        self.apply("/eng_sk_hook attach")
        self.assertEqual(self.hooks.read_bytes(), original)
        self.assertEqual(control(self.store, "/eng_sk_hook attach")["status"], "NO_CHANGE")
        self.assertEqual(control(self.store, "/eng_sk_hook status")["entries"][0]["registration"], "attached")

    def test_legacy_prompt_receipt_migrates_and_activation_rollback_restores_both_files(self):
        legacy = local.hook_ownership(self.project, shlex.join(local.launcher()))
        self.hooks.parent.mkdir()
        owner = self.project / local.HOOK_OWNER
        owner.parent.mkdir()
        owner.write_text(json.dumps(legacy))
        owner.chmod(0o600)
        callback = {"hooks": [{"type": "command", "command": "fixture stop"}]}
        before = json.dumps({"hooks": {HOOK: [{"hooks": [legacy["handler"]]}], "Stop": [callback]}},
                            indent=4).encode()
        self.hooks.write_bytes(before)
        self.hooks.chmod(0o640)
        owner_before = owner.read_bytes()

        stage = self.project / "callback upgrade"
        approval = local.preview(stage, project=self.project, project_only=True)["approval"]
        local.install(stage, approval)
        record = json.loads(owner.read_bytes())
        self.assertEqual(record["schema"], 2)
        self.assertEqual(local.hook_events(record), (HOOK, "PostToolUse", "Stop"))
        registered = json.loads(self.hooks.read_bytes())["hooks"]
        self.assertEqual(registered["Stop"], [callback, {"hooks": [record["handler"]]}])
        self.assertEqual(host.observed_hook(self.store), "attached")

        local.install(stage, approval, rollback=True)
        self.assertEqual(self.hooks.read_bytes(), before)
        self.assertEqual(self.hooks.stat().st_mode & 0o777, 0o640)
        self.assertEqual(owner.read_bytes(), owner_before)
        self.assertEqual(host.observed_hook(self.store), "attached")

    def test_installed_project_callback_uses_capture_control_and_keeps_host_reply(self):
        from harness import capture, incidents

        self.start_hooks()
        capture.turn_on(self.store)
        config = json.loads(self.hooks.read_bytes())["hooks"]
        command = config["PostToolUse"][0]["hooks"][0]["command"]
        event = dict(hook_event_name="PostToolUse", tool_use_id="tool-use-1", cwd=str(self.project),
                     session_id="thread-1", tool_name="Bash", tool_response="private tool reply")

        def deliver():
            return subprocess.run(command, shell=True, cwd=self.project, input=json.dumps(event), text=True,
                                  capture_output=True, check=True)

        self.assertEqual(json.loads(deliver().stdout), {})
        raw = incidents.read_capture(self.store)
        observed, = [row for row, _, _ in incidents.frames(raw) if row]
        self.assertEqual((observed["kind"], observed["source_event_id"]), ("host.result", "tool-use-1"))
        self.assertNotIn(b"private tool reply", raw)
        self.assertNotIn("--session", shlex.split(command))
        self.assertEqual(observed["session"], "thread-1")

        from harness.state import encode, private, save
        private(self.store.base)
        save(self.store.base / "project-graph-policy.json", encode(dict(version=1, include=["harness"], exclude=[])))

        def invocations(session):
            result = subprocess.run([*local.launcher(), "--session", session, "project-hook-evidence", "PostToolUse"],
                                    cwd=self.project, text=True, capture_output=True, check=True)
            return json.loads(result.stdout)["invocation_records"]

        invocation, = invocations("thread-1")
        self.assertEqual((invocation["event_id"], invocation["operation"]), (observed["event_id"], "Bash"))
        self.assertEqual(invocations("other"), [])

        explicit = dict(event, tool_use_id="tool-use-2", tool_name="Read")
        subprocess.run([*local.launcher(), "--session", "explicit", "hook"], cwd=self.project,
                       input=json.dumps(explicit), text=True, capture_output=True, check=True)
        self.assertEqual([row["operation"] for row in invocations("explicit")], ["Read"])
        self.assertEqual(invocations("thread-1"), [invocation])
        raw = incidents.read_capture(self.store)
        capture.turn_off(self.store)
        self.assertEqual(json.loads(deliver().stdout), {})
        self.assertEqual(incidents.read_capture(self.store), raw)

    def test_partial_lifecycle_registration_blocks_detach_and_attach(self):
        self.start_hooks()
        config = json.loads(self.hooks.read_bytes())
        del config["hooks"]["PostToolUse"]
        self.hooks.write_text(json.dumps(config))
        before = self.hooks.read_bytes()
        self.assertEqual(host.observed_hook(self.store), "UNKNOWN")
        for action in ("detach", "attach"):
            with self.assertRaisesRegex(ValueError, "owned hook registrations are incomplete"):
                control(self.store, f"/eng_sk_hook {action}")
        self.assertEqual(self.hooks.read_bytes(), before)

    def test_unmanaged_and_drifted_hooks_are_refused(self):
        self.hooks.parent.mkdir()
        self.hooks.write_text('{"hooks":{}}')
        with self.assertRaisesRegex(ValueError, "no installer ownership record"):
            control(self.store, "/eng_sk_hook detach")
        self.hooks.unlink()
        self.start_hooks()
        result = self.apply("/eng_sk_hook detach")
        self.hooks.write_text(self.hooks.read_text() + "\n")
        with self.assertRaisesRegex(ValueError, "changed after detach"):
            control(self.store, "/eng_sk_hook attach")
        with self.assertRaisesRegex(ValueError, "changed after apply"):
            host.rollback(self.store, result["approval"])

    def test_duplicate_plugin_blocks_attach_without_rewriting_plugin_cache(self):
        self.start_hooks()
        self.apply("/eng_sk_hook detach")
        self.user_config.write_text('[plugins."engineering-skills@engineering-local"]\nenabled = true\n')
        plugin_hook = self.profile / "plugins/cache/engineering-local/engineering-skills/fixture/hooks/hooks.json"
        plugin_hook.parent.mkdir(parents=True)
        plugin_hook.write_text('{"hooks":{"UserPromptSubmit":[]}}')
        before = plugin_hook.read_bytes()
        result = control(self.store, "/eng_sk_hook attach")
        self.assertEqual(result["status"], "UNSUPPORTED")
        self.assertTrue(result["user_wide"])
        self.assertEqual(plugin_hook.read_bytes(), before)

    def test_project_plugin_hook_blocks_attach_and_rollback_until_hook_free(self):
        self.start_hooks()
        original = self.hooks.read_bytes()
        owner = json.loads((self.project / local.HOOK_OWNER).read_bytes())
        plugin = self.profile / "plugins/cache/fixture-local/engineering-skills/fixture"
        manifest = plugin / ".codex-plugin/plugin.json"
        manifest.parent.mkdir(parents=True)
        manifest.write_text('{"name": "engineering-skills"}', encoding="utf-8")
        self.project_config.write_text('[plugins."engineering-skills@fixture-local"]\nenabled = true\n')
        detached = self.apply("/eng_sk_hook detach")
        detached_bytes = self.hooks.read_bytes()
        plugin_hook = plugin / "hooks/hooks.json"
        plugin_hook.parent.mkdir()
        plugin_hook.write_text(json.dumps({"hooks": {HOOK: [{"hooks": [owner["handler"]]}]}}))
        self.assertEqual(control(self.store, "/eng_sk_hook attach")["status"], "UNSUPPORTED")
        with self.assertRaisesRegex(ValueError, "hook restoration ownership or registration changed"):
            host.rollback(self.store, detached["approval"])
        self.assertEqual(self.hooks.read_bytes(), detached_bytes)

        plugin_hook.write_text('{"hooks":{"SessionStart":[{"hooks":[{"command":"fixture","type":"command"}]}]}}')
        self.assertEqual(control(self.store, "/eng_sk_hook attach")["status"], "PREVIEW")
        self.apply("/eng_sk_hook attach")
        self.assertEqual(self.hooks.read_bytes(), original)

    def test_enabled_plugin_marketplace_must_be_one_direct_path_component(self):
        self.start_hooks()
        detached = self.apply("/eng_sk_hook detach")
        original = self.hooks.read_bytes()
        for marketplace in ("../fixture", "fixture/local", "..", ""):
            with self.subTest(marketplace=marketplace):
                self.user_config.write_text(
                    f'[plugins."engineering-skills@{marketplace}"]\nenabled = true\n'
                )
                with patch.object(host, "plugin_hook_possible") as probe:
                    with self.assertRaisesRegex(ValueError, "invalid Engineering Skills marketplace name"):
                        control(self.store, "/eng_sk_hook attach")
                    probe.assert_not_called()
                self.assertEqual(self.hooks.read_bytes(), original)
        self.user_config.unlink()
        self.assertEqual(host.rollback(self.store, detached["approval"])["status"], "RELOAD_REQUIRED")

    def test_profile_hook_blocks_attach_and_rollback_without_writes(self):
        self.start_hooks()
        detached = self.apply("/eng_sk_hook detach")
        detached_bytes = self.hooks.read_bytes()
        attach = commands.parse("/eng_sk_hook attach")
        approval = host.preview(self.store, attach)["approval"]
        owner = json.loads((self.project / local.HOOK_OWNER).read_bytes())
        profile_hook = self.profile / "hooks.json"
        profile_hook.write_text(json.dumps({"hooks": {HOOK: [{"hooks": [owner["handler"]]}]}}))
        duplicate = profile_hook.read_bytes()
        for attempt in (
            lambda: host.preview(self.store, attach),
            lambda: host.apply(self.store, attach, approval),
            lambda: host.rollback_preview(self.store, detached["approval"]),
            lambda: host.rollback(self.store, detached["approval"]),
        ):
            with self.assertRaisesRegex(ValueError, "profile Codex hook duplicates"):
                attempt()
            self.assertEqual(self.hooks.read_bytes(), detached_bytes)
            self.assertEqual(profile_hook.read_bytes(), duplicate)
        profile_hook.unlink()
        self.assertEqual(host.rollback(self.store, detached["approval"])["status"], "RELOAD_REQUIRED")

    def test_invalid_project_hook_registration_keeps_status_and_menu_available(self):
        self.start_hooks()
        invalid = b'{"hooks":[]}'
        self.hooks.write_bytes(invalid)
        self.assertEqual(control(self.store, "/eng_sk_hook status")["entries"][0]["registration"], "UNKNOWN")
        self.assertEqual(control(self.store, "/eng_sk_status")["handlers"]["hook"]["registration"], "UNKNOWN")
        with patch("sys.stdin.isatty", return_value=True), patch("sys.stdout.isatty", return_value=True):
            with patch("builtins.input", side_effect=["/eng_sk_help harness", "exit"]), patch("builtins.print"):
                self.assertEqual(menu(self.store), 0)
        self.assertEqual(self.hooks.read_bytes(), invalid)

    def test_skill_rollback_rejects_dependency_drift_and_recovers(self):
        selected, sibling = self.skill_fixture()
        original_sibling = tree_hash(sibling.parent)
        result = self.apply("/eng_sk_skills disable engineering-router --host")
        approval = result["approval"]
        current = self.user_config.read_bytes()
        dependency = selected.parent / "dependency.py"
        dependency.write_text("fixture = True\n")
        for attempt in (host.rollback_preview, host.rollback):
            with self.assertRaisesRegex(ValueError, "does not match the installation lock"):
                attempt(self.store, approval)
            self.assertEqual(self.user_config.read_bytes(), current)
        self.assertEqual(tree_hash(sibling.parent), original_sibling)
        dependency.unlink()
        self.assertEqual(host.rollback(self.store, approval)["status"], "RELOAD_REQUIRED")
        self.assertFalse(self.user_config.exists())

    def test_skill_scope_exact_selector_sibling_and_byte_exact_rollback(self):
        selected, sibling = self.skill_fixture()
        sibling_hash = tree_hash(sibling.parent)
        original = (f'# fixture\n[[skills.config]]\npath = {json.dumps(str(sibling))}\nenabled = true\n').encode()
        self.user_config.write_bytes(original)
        self.user_config.chmod(0o640)
        result = self.apply("/eng_sk_skills disable engineering-router --host")
        rows = tomllib.loads(self.user_config.read_text())["skills"]["config"]
        self.assertEqual(rows, [dict(path=str(sibling), enabled=True), dict(path=str(selected), enabled=False)])
        self.assertEqual(tree_hash(sibling.parent), sibling_hash)
        self.assertEqual(self.user_config.stat().st_mode & 0o777, 0o640)
        journal = self.store.base / "host-controls" / (result["approval"] + ".json")
        self.assertNotIn(str(sibling), journal.read_text())
        self.assertEqual(host.rollback(self.store, result["approval"])["status"], "RELOAD_REQUIRED")
        self.assertEqual(self.user_config.read_bytes(), original)
        session = Store(self.project, session="demo")
        with self.assertRaisesRegex(ValueError, "across sessions"):
            control(session, "/eng_sk_skills disable engineering-router --host")

    def test_shared_profile_drift_and_read_only_file_block_skill_write(self):
        self.skill_fixture()
        self.user_config.write_text('# original\n')
        line = "/eng_sk_skills disable engineering-router --host"
        approval = control(self.store, line)["approval"]
        self.user_config.write_text('# unrelated edit\n')
        with self.assertRaisesRegex(ValueError, "stale host preview"):
            host.apply(self.store, commands.parse(line), approval)
        self.assertEqual(self.user_config.read_text(), '# unrelated edit\n')
        self.user_config.chmod(0o400)
        with self.assertRaisesRegex(ValueError, "owner write permission"):
            control(self.store, line)

    def test_mcp_host_changes_one_proven_server_and_compares_prior_value(self):
        original = self.server_fixture()
        initial = tomllib.loads(original.decode())
        applied = self.apply("/eng_sk_mcp disable engineering-knowledge --host")
        changed = tomllib.loads(self.project_config.read_text())
        self.assertFalse(changed["mcp_servers"]["engineering-knowledge"]["enabled"])
        self.assertEqual(changed["mcp_servers"]["engineering-actions"], initial["mcp_servers"]["engineering-actions"])
        self.assertTrue(control(self.store, "/eng_sk_mcp status engineering-knowledge")["entries"][0]["effective"])
        self.apply("/eng_sk_mcp enable engineering-knowledge --host")
        with self.assertRaisesRegex(ValueError, "changed after apply"):
            host.rollback(self.store, applied["approval"])
        self.project_config.unlink()
        self.user_config.write_text('[plugins."engineering-skills@engineering-local"]\nenabled = true\n')
        self.assertEqual(control(self.store, "/eng_sk_mcp disable engineering-actions --host")["status"], "UNSUPPORTED")
        self.assertFalse(self.project_config.exists())

    def test_interrupted_host_write_retries_or_reverses_only_owned_setting(self):
        original = self.server_fixture()
        line = "/eng_sk_mcp disable engineering-knowledge --host"
        command = commands.parse(line)
        approval = control(self.store, line)["approval"]
        with patch.object(local, "replace_bytes", side_effect=OSError("interrupted before publish")):
            with self.assertRaisesRegex(OSError, "interrupted"):
                host.apply(self.store, command, approval)
        self.assertEqual(host.rollback(self.store, approval)["status"], "NO_CHANGE")
        self.assertEqual(self.project_config.read_bytes(), original)
        real = local.replace_bytes

        def interrupted(path, content, mode, expected):
            real(path, content, mode, expected)
            raise OSError("interrupted after publish")

        with patch.object(local, "replace_bytes", side_effect=interrupted):
            with self.assertRaisesRegex(OSError, "interrupted"):
                host.apply(self.store, command, approval)
        self.assertEqual(host.apply(self.store, command, approval)["status"], "RELOAD_REQUIRED")
        self.assertEqual(host.rollback(self.store, approval)["status"], "RELOAD_REQUIRED")
        self.assertEqual(self.project_config.read_bytes(), original)

    def test_menu_is_only_command_surface_with_apply_and_requires_fresh_challenge(self):
        original = self.server_fixture()
        line = "/eng_sk_mcp disable engineering-knowledge --host"
        approval = control(self.store, line)["approval"]
        result = prompt_hook(self.store, dict(hook_event_name="UserPromptSubmit", prompt=line))
        self.assertNotIn(approval, result["reason"])
        self.assertEqual(self.project_config.read_bytes(), original)
        with patch("sys.stdin.isatty", return_value=True), patch("sys.stdout.isatty", return_value=True):
            with patch("harness.cli.secrets.token_hex", return_value="1357abcd"), patch("builtins.print"):
                with patch("builtins.input", side_effect=[line, "apply", "exit"]):
                    self.assertEqual(menu(self.store), 0)
                self.assertEqual(self.project_config.read_bytes(), original)
                with patch("builtins.input", side_effect=[line, f"apply {approval[:12]} 1357abcd", "exit"]):
                    self.assertEqual(menu(self.store), 0)
        self.assertNotEqual(self.project_config.read_bytes(), original)
        self.assertEqual(host.rollback(self.store, approval)["status"], "RELOAD_REQUIRED")
