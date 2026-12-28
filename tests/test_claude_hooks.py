"""Run the lifecycle events of Claude Code against the hook command and read its registration."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from harness import capture, cli, components
from harness.state import Store

ROOT = Path(__file__).resolve().parents[1]
SESSION = "019a5e89-ec87-7b11-9afd-2d955a17be03"
EVENTS = ("UserPromptSubmit", "PostToolUse", "PostToolUseFailure", "Stop", "SubagentStart")


class Project(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.home = base / "home"
        self.project = base / "project"
        self.home.mkdir()
        self.project.mkdir()
        env = patch.dict(os.environ, HOME=str(self.home), XDG_STATE_HOME=str(base / "state"),
                         CODEX_HOME=str(self.home / ".codex"))
        env.start()
        self.addCleanup(env.stop)
        for name in ("CLAUDE_CONFIG_DIR", "ENGINEERING_SKILLS_BINDING", "ENGINEERING_SKILLS_RUNTIME"):
            os.environ.pop(name, None)
        self.store = Store(self.project)


class HookEventTests(Project):
    def payload(self, event, **fields):
        value = dict(session_id=SESSION, transcript_path=str(self.project / "absent.jsonl"), cwd=str(self.project),
                     hook_event_name=event)
        value.update({
            "UserPromptSubmit": dict(permission_mode="default", prompt="Hello, how are you today?"),
            "PostToolUse": dict(tool_name="Bash", tool_input={}, tool_response={}, tool_use_id="toolu_01"),
            "PostToolUseFailure": dict(tool_name="Bash", tool_input={}, tool_use_id="toolu_02", error="exit 1",
                                       is_interrupt=False),
            "Stop": dict(stop_hook_active=False, last_assistant_message="Done."),
            "SubagentStart": dict(agent_id="agent-1", agent_type="general-purpose"),
        }[event])
        value.update(fields)
        return value

    def hook(self, payload):
        done = subprocess.run(
            [sys.executable, "-B", str(ROOT / "installers/native/launch.py"), "harness", "hook"], cwd=self.project,
            input=payload if isinstance(payload, str) else json.dumps(payload), text=True, capture_output=True,
            timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def assert_no_block(self, output):
        reply = json.loads(output) if output else {}
        self.assertNotIn("decision", reply)
        self.assertNotIn("continue", reply)
        return reply

    def test_each_event_of_an_unbound_project_and_no_recording(self):
        for event in EVENTS[:-1]:
            with self.subTest(event=event):
                self.assertEqual(self.assert_no_block(self.hook(self.payload(event))), {})
        self.assertFalse((self.project / ".engineering-skills").exists())
        self.assertFalse((self.project / "_local").exists())

    def test_subagent_start_gives_a_short_context_without_permission(self):
        reply = json.loads(self.hook(self.payload("SubagentStart")))["hookSpecificOutput"]
        self.assertEqual(reply["hookEventName"], "SubagentStart")
        text = reply["additionalContext"]
        for word in ("engineering-router", "search_kbs", "find_rules", "get", "engineering-knowledge",
                     "come first", "gives no permission"):
            self.assertIn(word, text)
        self.assertLess(len(text.encode()), 1200)

    def test_subagent_start_is_silent_when_a_switch_is_off(self):
        for group, key in (("hook", components.HOOK), ("hook", components.SESSION_HOOK),
                           ("skills", components.ROUTER), (None, "harness")):
            with self.subTest(key=key):
                with self.store.transaction() as state:
                    if group:
                        state["components"] = {"project": {group: {key: False}}}
                    else:
                        state.pop("components", None)
                        state["preferences"][key] = False
                self.assertEqual(self.hook(self.payload("SubagentStart")), "")

    def test_damaged_input_and_unreadable_journal_block_nothing(self):
        for raw in ("", "{", "[]", '{"hook_event_name":"Stop","hook_event_name":"Stop"}'):
            with self.subTest(raw=raw):
                self.assert_no_block(self.hook(raw))
        self.store.base.mkdir(parents=True)
        (self.store.base / "state.json").write_text("{damaged")
        prompts = ("Hello, how are you today?", "Review the bearing clearance on the shaft drawing.")
        for prompt in prompts:
            with self.subTest(prompt=prompt):
                self.assert_no_block(self.hook(self.payload("UserPromptSubmit", prompt=prompt)))
        for event in EVENTS[1:]:
            with self.subTest(event=event):
                self.assert_no_block(self.hook(self.payload(event)))

    def test_unreadable_capture_setting_and_damaged_policy_block_nothing(self):
        private = self.project / ".engineering-skills"
        private.mkdir()
        for name in ("capture.json", "policy.json"):
            (private / name).write_text("{")
        for event in EVENTS:
            with self.subTest(event=event):
                self.assert_no_block(self.hook(self.payload(event)))

    def test_damaged_binding_ends_with_zero_in_the_command_module(self):
        private = self.project / ".engineering-skills"
        private.mkdir()
        (private / "binding.json").write_text("{")
        for event in EVENTS:
            with self.subTest(event=event):
                done = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/eng_sk.py"), "hook"],
                                      cwd=self.project, input=json.dumps(self.payload(event)), text=True,
                                      capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assert_no_block(done.stdout)

    def test_unknown_control_stays_blocked(self):
        reply = json.loads(self.hook(self.payload("UserPromptSubmit", prompt="/eng_sk_absent")))
        self.assertEqual(reply["decision"], "block")

    def test_events_keep_the_recording_setting(self):
        capture.turn_on(self.store)
        capture.turn_off(self.store)
        setting = self.project / ".engineering-skills" / "capture.json"
        before = setting.read_bytes()
        for event in EVENTS:
            self.hook(self.payload(event))
        self.assertEqual(setting.read_bytes(), before)


class RegistrationTests(Project):
    def write(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value if isinstance(value, str) else json.dumps(value))

    def plugin(self, enabled=True):
        claude = self.home / ".claude"
        root = claude / "plugins/cache/engineering-local/engineering-skills/1.2.3"
        key = "engineering-skills@engineering-local"
        handler = [{"hooks": [{"type": "command", "command": "run hook"}]}]
        self.write(root / "hooks/hooks.json", {"hooks": {"SessionStart": handler, "SubagentStart": handler}})
        self.write(claude / "plugins/installed_plugins.json",
                   {"version": 2, "plugins": {key: [{"scope": "user", "installPath": str(root), "version": "1.2.3"}]}})
        self.write(claude / "settings.json", {"enabledPlugins": {key: enabled}})
        return root

    def observed(self, line="/eng_sk_hook status"):
        files = {path: path.read_bytes() for base in (self.home, self.project) for path in base.rglob("*")
                 if path.is_file()}
        result = cli.control(self.store, line)["entries"][0]
        self.assertEqual({path: path.read_bytes() for base in (self.home, self.project) for path in base.rglob("*")
                          if path.is_file()}, files)
        return result["claude_code"]

    def test_plugin_and_project_hooks_of_both_status_commands(self):
        root = self.plugin()
        settings = self.project / ".claude/settings.json"
        own = [{"hooks": [{"type": "command", "command": "python -B installers/native/launch.py harness hook"}]}]
        other = [{"hooks": [{"type": "command", "command": "other-tool"}]}]
        self.write(settings, {"hooks": {"Stop": own, "PreToolUse": other}})
        for line in ("/eng_sk_hook status", "/eng_sk_hook session status"):
            with self.subTest(line=line):
                found = self.observed(line)
                self.assertEqual(found["registration"], "registered")
                self.assertEqual(found["events"], ["Stop", "SessionStart", "SubagentStart"])
                self.assertEqual(found["host_delivery"], "UNKNOWN")
                self.assertEqual([(row["source"], row.get("version")) for row in found["sources"]],
                                 [(str(settings), None), (str(root / "hooks/hooks.json"), "1.2.3")])
        reply = cli.prompt_hook(self.store, dict(hook_event_name="UserPromptSubmit", prompt="/eng_sk_hook status"))
        self.assertIn("claude_code", reply["reason"])

    def test_disabled_absent_and_damaged_registration(self):
        self.assertEqual(self.observed()["registration"], "not registered")
        root = self.plugin(enabled=False)
        self.assertEqual(self.observed()["registration"], "not registered")
        self.plugin()
        self.write(self.project / ".claude/settings.local.json", {"disableAllHooks": True})
        self.assertEqual(self.observed()["registration"], "disabled by disableAllHooks")
        (self.project / ".claude/settings.local.json").unlink()
        self.write(root / "hooks/hooks.json", "{")
        found = self.observed()
        self.assertEqual((found["registration"], found["unread"]), ("UNKNOWN", [str(root / "hooks/hooks.json")]))


if __name__ == "__main__":
    unittest.main()
