"""Observe hook invocation and registration without inferring host delivery."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from harness import capture, project_hooks, project_inventory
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
        project_inventory.refresh(self.store, digest("hook-inventory"))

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
