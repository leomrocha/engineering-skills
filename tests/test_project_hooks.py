"""Observe hook invocation and registration without inferring host delivery."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from harness import capture, incidents, project_hooks, project_inventory, session_start
from harness.state import Store, digest, encode, private, save

ROOT = Path(__file__).resolve().parents[1]


class HookEvidenceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name)
        env = patch.dict(os.environ, XDG_STATE_HOME=str(base / "state"))
        env.start()
        self.addCleanup(env.stop)
        self.project = base / "project"
        (self.project / "harness").mkdir(parents=True)
        for name in ("cli.py", "session_start.py"):
            (self.project / "harness" / name).write_text("EVENT = 'declaration'\n")
        for args in (["init", "--quiet"], ["add", "harness/cli.py", "harness/session_start.py"]):
            subprocess.run(["git", *args], cwd=self.project, check=True, stdout=subprocess.PIPE)
        self.store = Store(self.project, session="own-hook-session")
        private(self.store.base)
        self.scope = self.store.base / "project-graph-policy.json"
        save(self.scope, encode(dict(version=1, include=["harness"], exclude=[])))
        if self._testMethodName != "test_invocation_without_inventory":
            project_inventory.refresh(self.store, digest("hook-inventory"))

    def test_invocation_without_inventory(self):
        capture.turn_on(self.store)
        payload = dict(hook_event_name="UserPromptSubmit", prompt="Discuss the role of this sensor.",
                       session_id=self.store.session, event_id="before-inventory")
        self.invoke("hook", data=json.dumps(payload))
        def evidence():
            return json.loads(self.invoke("project-hook-evidence", "UserPromptSubmit"))
        result = evidence()
        self.assertEqual(result["stages"]["source"], "UNKNOWN")
        self.assertEqual(result["stages"]["invoked"], "OBSERVED")
        self.assertEqual(result["stages"]["host_acknowledged"], "UNKNOWN")
        self.assertEqual(len(result["invocation_records"]), 1)
        project_inventory.refresh(self.store, digest("hook-inventory"))
        recovered = evidence()
        self.assertEqual(recovered["stages"]["source"], "CURRENT")
        self.assertEqual(recovered["invocation_records"], result["invocation_records"])

    def test_stale_inventory_policy_does_not_hide_invocation(self):
        capture.turn_on(self.store)
        payload = dict(hook_event_name="UserPromptSubmit", prompt="Discuss sensor placement.",
                       session_id=self.store.session, event_id="stale-inventory-policy")
        self.invoke("hook", data=json.dumps(payload))
        before = json.loads(self.invoke("project-hook-evidence", "UserPromptSubmit"))
        self.assertEqual(before["stages"]["source"], "CURRENT")
        save(self.scope, encode(dict(version=1, include=["harness"], exclude=["harness/unused.py"])))
        after = json.loads(self.invoke("project-hook-evidence", "UserPromptSubmit"))
        self.assertEqual(after["stages"]["source"], "UNKNOWN")
        self.assertEqual(after["stages"]["invoked"], "OBSERVED")
        self.assertEqual(after["invocation_records"], before["invocation_records"])

    def invoke(self, *args, data=None, session=None):
        call = [sys.executable, "-B", str(ROOT / "scripts" / "eng_sk.py"), "--session",
                session or self.store.session, *args]
        return subprocess.run(call, cwd=self.project, input=data, text=True, capture_output=True, check=True).stdout

    def test_existing_hook_handler_produces_an_invocation_without_host_ack(self):
        capture.turn_on(self.store)
        payload = dict(hook_event_name="UserPromptSubmit", prompt="Discuss the role of this sensor.",
                       session_id=self.store.session, event_id="captured-route-1")
        self.invoke("hook", data=json.dumps(payload))
        direct = json.loads(self.invoke("project-hook-evidence", "UserPromptSubmit"))
        self.assertEqual(direct["stages"]["invoked"], "OBSERVED")
        self.assertEqual(direct["stages"]["host_acknowledged"], "UNKNOWN")
        self.assertEqual(len(direct["invocation_records"]), 1)
        self.assertNotIn(payload["prompt"], json.dumps(direct))
        other = json.loads(self.invoke("project-hook-evidence", "UserPromptSubmit", session="other"))
        self.assertEqual(other["stages"]["invoked"], "UNKNOWN")
        self.assertEqual(other["invocation_records"], [])
        capture.turn_off(self.store)
        self.assertEqual(project_hooks.read(self.store, "UserPromptSubmit")["invocation_scope"], "capture disabled")

    def test_cli_mcp_and_library_preserve_session_start_delivery_as_unknown(self):
        operation = "SessionStart"
        calls = [
            dict(jsonrpc="2.0", id=1, method="initialize"),
            dict(jsonrpc="2.0", method="notifications/initialized"),
            dict(jsonrpc="2.0", id=2, method="tools/call",
                 params=dict(name="eng_sk_project_hook_evidence", arguments=dict(event=operation))),
        ]
        lines = "\n".join(map(json.dumps, calls))
        mcp = [json.loads(row) for row in self.invoke("mcp", data=lines).splitlines()][-1]
        direct = json.loads(self.invoke("project-hook-evidence", operation))
        self.assertEqual(mcp["result"]["structuredContent"], direct)
        self.assertEqual(direct, project_hooks.read(self.store, operation))
        self.assertEqual(direct["stages"]["source"], "CURRENT")
        self.assertEqual(direct["stages"]["invoked"], "UNKNOWN")
        self.assertEqual(direct["stages"]["host_acknowledged"], "UNKNOWN")

    def test_actual_lifecycle_callbacks_have_distinct_invocations(self):
        capture.turn_on(self.store)
        for event, outcome in (("PostToolUse", "DELIVERED"), ("Stop", "DELIVERED"),
                               ("PostToolUseFailure", "FAILED")):
            payload = dict(hook_event_name=event, session_id=self.store.session, event_id="captured-" + event,
                           tool_name="fixture-tool", tool_input={"sensitive":"fixture-secret"})
            self.invoke("hook", data=json.dumps(payload))
            result = json.loads(self.invoke("project-hook-evidence", event))
            row, = result["invocation_records"]
            self.assertEqual(row["outcome"], outcome)
            if event != "Stop":
                self.assertEqual(row["operation"], "fixture-tool")
            else:
                self.assertNotIn("operation", row)
            self.assertEqual(result["stages"]["invoked"], "OBSERVED")
            self.assertEqual(result["stages"]["registered"], "UNKNOWN")
            self.assertEqual(result["stages"]["host_acknowledged"], "UNKNOWN")
            self.assertNotIn("fixture-secret", json.dumps(result))
        self.invoke("hook", data=json.dumps(dict(hook_event_name="PostToolUse", tool_name="/private/path",
                                                 session_id=self.store.session, event_id="invalid-name")))
        rows = project_hooks.read(self.store, "PostToolUse")["invocation_records"]
        self.assertCountEqual([item["operation"] for item in rows], ["fixture-tool", "UNKNOWN"])
        other = json.loads(self.invoke("project-hook-evidence", "PostToolUseFailure", session="other"))
        self.assertEqual(other["invocation_records"], [])

    def test_session_start_reader_uses_existing_startup_observation_without_inference(self):
        capture.turn_on(self.store)
        raw = json.dumps(dict(hook_event_name="SessionStart", event_id="captured-start"))
        with patch.object(capture, "start_collect"):
            session_start.observe_session_start(self.store, self.store.snapshot(), raw, self.store.session)
        result = project_hooks.read(self.store, "SessionStart")
        row, = result["invocation_records"]
        self.assertEqual(row["outcome"], "routed")
        self.assertEqual(result["stages"]["invoked"], "OBSERVED")
        self.assertEqual(result["stages"]["host_acknowledged"], "UNKNOWN")

    def test_reader_keeps_oldest_and_more_than_ten_invocations(self):
        capture.turn_on(self.store)
        identifiers = []
        for number in range(13):
            identifiers.append(incidents.emit(self.store, "host.result", operation="PostToolUse", channel="tool",
                                              outcome="DELIVERED", source_event_id=f"fixture-{number}"))
            if not number:
                with incidents.settings(self.store)["path"].open("ab") as stream:
                    stream.write(b"x" * (1024 * 1024 + 128) + b"\n")
        result = project_hooks.read(self.store, "PostToolUse")
        self.assertEqual([row["event_id"] for row in result["invocation_records"]], identifiers)

    def test_registration_is_specific_to_the_verified_event(self):
        controls = project_hooks.component_controls
        owner = {"handler":{"type":"command","command":"fixture"}}
        with patch.object(controls, "read_json", side_effect=[(b"",0o600,owner),(b"",0o600,{})]), patch.object(
            controls.local, "verify_hook_ownership"
        ), patch.object(controls.local, "hook_events", return_value=("PostToolUse",)), patch.object(
            controls, "handler_positions", return_value=[(0,0)]
        ) as match:
            self.assertEqual(project_hooks._registration(self.store, "PostToolUse"), ("attached","project"))
            self.assertEqual(match.call_args.args[-1], "PostToolUse")
        with patch.object(controls, "read_json", return_value=(b"",0o600,owner)), patch.object(
            controls.local, "verify_hook_ownership"
        ), patch.object(controls.local, "hook_events", return_value=("UserPromptSubmit",)):
            self.assertEqual(project_hooks._registration(self.store, "PostToolUseFailure"), ("UNKNOWN","UNKNOWN"))

    def test_revoked_hook_permission_leaves_invocation_unobserved(self):
        capture.turn_on(self.store)
        incidents.emit(self.store, "host.result", operation="Stop", channel="hook", outcome="DELIVERED")
        self.assertEqual(len(project_hooks.read(self.store, "Stop")["invocation_records"]), 1)
        with patch.object(project_hooks.components, "effective", return_value=False):
            result = project_hooks.read(self.store, "Stop")
        self.assertFalse(result["permission"])
        self.assertEqual(result["invocation_records"], [])
        self.assertEqual(result["stages"]["invoked"], "UNKNOWN")

    def test_bound_registration_verifies_checkout_launcher_and_rejects_drift(self):
        import shlex

        controls = project_hooks.component_controls
        local = controls.local
        project = self.project.resolve()
        launcher = project / "installers/native/launch.py"
        launcher.parent.mkdir(parents=True)
        launcher.write_text("# Native fixture launcher\n")
        python = project / ".venv/bin/python"
        python.parent.mkdir(parents=True)
        python.symlink_to(sys.executable)

        with patch.object(local, "ROOT", project):
            command = local.launcher()
            receipt = local.hook_ownership(project, shlex.join(command), lifecycle=True)

        state = project / ".engineering-skills"
        runtime = state / "runtime/fixture"
        runtime.mkdir(parents=True)
        helper = state / "run.py"
        helper.write_text("# Bound launcher fixture\n")
        binding = state / "binding.json"
        binding.write_text(json.dumps(dict(scope="project", code_binding_version=1, package_version="fixture",
                                          runtime_path=str(runtime.relative_to(project)),
                                          runtime_helper_sha256=digest(helper.read_bytes()))))
        (runtime / "engineering-package.json").write_text(json.dumps({"version":"fixture"}))
        config = {"hooks": {event:[{"hooks":[receipt["handler"]]}] for event in local.hook_events(receipt)}}
        with patch.object(local, "ROOT", runtime), patch.object(Path, "cwd", return_value=project), patch.dict(
            os.environ, ENGINEERING_SKILLS_BINDING=str(binding), ENGINEERING_SKILLS_RUNTIME=str(runtime)
        ):
            with patch.object(controls, "read_json", side_effect=[(b"",0o600,receipt),(b"",0o600,config)]):
                self.assertEqual(controls.observed_hook(self.store, "PostToolUse"), "attached")
            with patch.object(controls, "read_json", side_effect=[(b"",0o600,receipt),(b"",0o600,config)]):
                self.assertEqual(controls.observed_hook(self.store), "attached")
            with self.assertRaisesRegex(ValueError, "differs from its launcher"):
                local.verify_hook_ownership(project, dict(receipt, launcher_sha256="0"*64))
            changed = dict(receipt, handler=dict(receipt["handler"], command=receipt["handler"]["command"].replace(
                str(python), sys.executable)))
            with self.assertRaisesRegex(ValueError, "unrecognized project prompt launcher"):
                local.verify_hook_ownership(project, changed)
            helper.write_text("# Changed binding helper\n")
            with self.assertRaisesRegex(ValueError, "unverified project runtime helper"):
                local.verify_hook_ownership(project, receipt)

    def test_denied_source_and_changed_bytes_do_not_create_a_hook_observation(self):
        (self.project / "harness/session_start.py").write_text("EVENT = 'new revision'\n")
        self.assertEqual(project_hooks.read(self.store, "SessionStart")["stages"]["source"], "UNKNOWN")
        with self.assertRaisesRegex(ValueError, "unknown hook event"):
            project_hooks.read(self.store, "ArbitraryHostEvent")
        save(self.scope, encode(dict(version=1, include=["harness"], exclude=["harness/session_start.py"])))
        with self.assertRaisesRegex(ValueError, "hook evidence unavailable"):
            project_hooks.read(self.store, "SessionStart")


if __name__ == "__main__":
    unittest.main()
