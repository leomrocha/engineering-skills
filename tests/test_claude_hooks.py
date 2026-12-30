"""Run the lifecycle events of Claude Code against the hook command and read its registration."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from harness import capture, cli, components, operations
from harness.state import Store, digest

ROOT = Path(__file__).resolve().parents[1]
SESSION = "019a5e89-ec87-7b11-9afd-2d955a17be03"
REVIEW = "Review the bearing clearance on the shaft drawing."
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

    def test_a_plugin_command_name_runs_the_control(self):
        direct = json.loads(self.hook(self.payload("UserPromptSubmit", prompt="/eng_sk_status")))
        self.assertEqual(direct["decision"], "block")
        for name in ("/engineering-skills:eng_sk_status", "/engineering-skills:eng-sk-status"):
            with self.subTest(name):
                self.assertEqual(json.loads(self.hook(self.payload("UserPromptSubmit", prompt=name))), direct)

    def test_help_after_the_operation_reaches_the_operation(self):
        done = subprocess.run(
            [sys.executable, "-B", str(ROOT / "installers/native/launch.py"), "harness", "control", "--help"],
            cwd=self.project, text=True, capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("writing-brief", done.stdout)
        self.assertIn("control", done.stdout)

    def test_subagent_start_gives_a_short_context_without_permission(self):
        reply = json.loads(self.hook(self.payload("SubagentStart")))["hookSpecificOutput"]
        self.assertEqual(reply["hookEventName"], "SubagentStart")
        text = reply["additionalContext"]
        for word in ("engineering-router", "search_kbs", "find_rules", "get", "engineering-knowledge",
                     "come first", "gives no permission"):
            self.assertIn(word, text)
        self.assertLess(len(text.encode()), 1200)

    def test_subagent_start_names_the_command_of_the_project_log(self):
        capture.turn_on(self.store)
        text = json.loads(self.hook(self.payload("SubagentStart")))["hookSpecificOutput"]["additionalContext"]
        command = text.split("standard input to `")[1].split("`")[0]
        entry = '{"kind":"failure","author":"agent","case":"gate","component":"src/gate.py","text":"tried a tolerance, failed"}'
        done = subprocess.run(command, shell=True, input=entry, text=True, capture_output=True, cwd=self.project)
        self.assertEqual(json.loads(done.stdout)["ref"], "1:1", done.stderr)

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

    def context(self, reply):
        self.assertNotIn("decision", reply)
        return reply["hookSpecificOutput"]["additionalContext"]

    def test_a_failing_route_blocks_no_prompt(self):
        prompts = (REVIEW, "Review software architecture. Check bearing clearance on the drawing.")
        failures = ((operations.package.RouteSourceError("changed"), "compact-source-unverified"),
                    (operations.package.RouteSectionError("absent"), "compact-index-unavailable"),
                    (ValueError("required skill is disabled: x"), "required"))
        for error, reason in failures:
            for prompt in prompts:
                with self.subTest(reason=reason, prompt=prompt), \
                        patch.object(operations, "_compact_route", side_effect=error):
                    text = self.context(cli.prompt_hook(self.store, self.payload("UserPromptSubmit", prompt=prompt)))
                    route = json.loads(text.rsplit("Routing decision: ", 1)[1])
                    self.assertEqual(route["mode"], "blocked")
                    self.assertIn(reason if prompt == REVIEW else str(error), route["reason"])

    def test_a_disabled_skill_blocks_no_prompt(self):
        cli.control(self.store, "/eng_sk_skills disable feature-tolerances")
        reply = json.loads(self.hook(self.payload("UserPromptSubmit", prompt=REVIEW)))
        self.assertIn("required skill is disabled: feature-tolerances", self.context(reply))
        cli.control(self.store, "/eng_sk_skills disable engineering-router")
        for prompt in (REVIEW, "fix the typo in README", "Stop.", "plan the bearing test"):
            with self.subTest(prompt=prompt):
                self.assertEqual(json.loads(self.hook(self.payload("UserPromptSubmit", prompt=prompt))), {})

    def older_runtime(self):
        """Bind the project to a runner that prints its input and ends like a runtime without SubagentStart."""
        private = self.project / ".engineering-skills"
        (private / "runtime/old/harness").mkdir(parents=True)
        (private / "runtime/old/harness/cli.py").write_text("events = ('UserPromptSubmit',)\n")
        runner = private / "run.py"
        runner.write_text("import sys\nprint('bound ' + sys.stdin.read())\nsys.exit(0)\n")
        (private / "binding.json").write_text(json.dumps(dict(
            scope="project", code_binding_version=1, package_version="old",
            runtime_path=(private / "runtime/old").relative_to(self.project).as_posix(), runtime_helper_sha256=digest(runner.read_bytes()))))

    def test_subagent_start_of_a_project_bound_to_an_older_runtime(self):
        self.older_runtime()
        reply = json.loads(self.hook(self.payload("SubagentStart")))["hookSpecificOutput"]
        self.assertEqual(reply["hookEventName"], "SubagentStart")
        for event in EVENTS[:-1]:
            with self.subTest(event=event):
                payload = self.payload(event)
                self.assertEqual(self.hook(payload), "bound " + json.dumps(payload) + "\n")
        with self.store.transaction() as state:
            state["preferences"]["harness"] = False
        self.assertEqual(self.hook(self.payload("SubagentStart")), "")

    def test_damaged_binding_ends_with_zero_in_the_launcher(self):
        private = self.project / ".engineering-skills"
        private.mkdir()
        for damaged in ("{", "[]", "{}"):
            (private / "binding.json").write_text(damaged)
            for event in EVENTS:
                with self.subTest(damaged=damaged, event=event):
                    reply = self.assert_no_block(self.hook(self.payload(event)))
                    self.assertEqual(set(reply), {"systemMessage"} if event == "UserPromptSubmit" else set())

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

    def test_user_settings_hooks_and_the_event_of_each_status(self):
        own = [{"hooks": [{"type": "command", "command": "python -B installers/native/launch.py harness hook"}]}]
        settings = self.home / ".claude/settings.json"
        self.write(settings, {"hooks": {"UserPromptSubmit": own, "Stop": own}})
        found = self.observed()
        self.assertEqual((found["registration"], found["events"]), ("registered", ["UserPromptSubmit", "Stop"]))
        self.assertEqual([row["source"] for row in found["sources"]], [str(settings)])
        self.plugin()
        found = self.observed()
        self.assertEqual((found["registration"], found["events"]), ("not registered", ["SessionStart", "SubagentStart"]))
        self.assertEqual(self.observed("/eng_sk_hook session status")["registration"], "registered")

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
        self.write(settings, {"hooks": {"UserPromptSubmit": own, "PreToolUse": other}})
        for line in ("/eng_sk_hook status", "/eng_sk_hook session status"):
            with self.subTest(line=line):
                found = self.observed(line)
                self.assertEqual(found["registration"], "registered")
                self.assertEqual(found["events"], ["UserPromptSubmit", "SessionStart", "SubagentStart"])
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
