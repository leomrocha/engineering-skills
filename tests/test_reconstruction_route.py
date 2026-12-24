"""Exercise the actual prompt hook with an isolated project and package sections."""

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness import cli, operations
from harness.state import Store, digest


class ReconstructionRouteTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        env = patch.dict(os.environ, XDG_STATE_HOME=str(root / "state"), HOME=str(root))
        env.start()
        self.addCleanup(env.stop)
        self.store = Store(root)

    def route(self, prompt):
        reply = cli.prompt_hook(self.store, dict(hook_event_name="UserPromptSubmit", prompt=prompt))
        self.assertLessEqual(operations.hook_size(reply), operations.MAX_HOOK_BYTES)
        return json.loads(reply["hookSpecificOutput"]["additionalContext"].split(": ", 1)[1])

    def test_execution_uses_independent_evidence_and_scoped_recall(self):
        title = "EXECUTE the Bay 04 IFC reconstruction correction"
        state = self.store.snapshot()
        for key, subject in (("matching", title), ("other", "Other building")):
            state["jobs"][key] = dict(
                request_id=key, project=self.store.key, session=None, status="FAILED",
                operation=operations.RECONSTRUCTION, request={"conditions": {"object": subject}},
            )
        with patch.object(self.store, "snapshot", return_value=state):
            route = self.route(title + ".\nFollow the project procedure. " + "Detail. " * 900)
        self.assertEqual((route["mode"], route["owner_profile"]), ("authority-check", "cad-expert"))
        self.assertEqual(route["subject"], title)
        self.assertIn("satisfy-evidence-obligation", route["obligation_ids"])
        self.assertEqual({row["reference"]["id"] for row in route["recall"]}, {"matching"})
        self.assertTrue(all(row["eligibility"] != "ELIGIBLE" for row in route["recall"]))
        self.assertEqual(route["recall_total"], len(route["recall"]))
        with patch.object(self.store, "snapshot", return_value=state):
            changed = self.route(title.replace("Bay", "bay") + ".")
        self.assertEqual([row["reference"] for row in changed["recall"]], [row["reference"] for row in route["recall"]])
        self.assertEqual(route.pop("digest"), digest(route))
        bodies = {}
        for ref in route["skill_references"]:
            raw = (operations.package.ROOT / ref["path"]).read_bytes()[ref["start_byte"]:ref["end_byte"]]
            self.assertEqual(digest(raw), ref["sha256"])
            bodies[ref["skill_id"]] = raw.decode()
        self.assertIn("excluded use", bodies["knowledge-search"])
        self.assertIn("independent", bodies["engineering-discussion"])
        self.assertIn("generator's own choices", bodies["engineering-discussion"])

    def test_repair_without_task_context(self):
        route = self.route("Repair the CAD reconstruction geometry.")
        self.assertEqual(route["skills"], ["engineering-discussion", "knowledge-search"])
        self.assertEqual(route["mode"], "authority-check")
        self.assertNotIn("recall", route)

    def test_selective_activation(self):
        for prompt in ("Explain CAD reconstruction.", "Repair the model classifier.",
                       "EXECUTE the CAD repair. Do not search the archive.",
                       "Repair the parser. The fixture mentions IFC reconstruction."):
            with self.subTest(prompt=prompt):
                route = operations.classify_prompt(prompt)
                self.assertNotEqual((route or {}).get("operation"), operations.RECONSTRUCTION)

    def test_disabled_route_and_skill(self):
        cli.control(self.store, "/eng_sk_hook off")
        event = dict(hook_event_name="UserPromptSubmit", prompt="Repair the CAD geometry.")
        self.assertEqual(cli.prompt_hook(self.store, event), {})
        cli.control(self.store, "/eng_sk_hook on")
        cli.control(self.store, "/eng_sk_skills disable knowledge-search")
        self.assertEqual(cli.prompt_hook(self.store, event)["decision"], "block")
