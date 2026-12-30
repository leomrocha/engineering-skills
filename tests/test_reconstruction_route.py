"""Exercise the actual prompt hook with an isolated project and package sections."""

import json
import os
from pathlib import Path
import shlex
import tempfile
import unittest
from unittest.mock import patch

from harness import cli, disclosure, operations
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
        with disclosure.prompt_delivery(live=True, capabilities={"context_bytes": operations.MAX_HOOK_BYTES}):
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
        reply = cli.prompt_hook(self.store, event)
        self.assertNotIn("decision", reply)
        text = reply["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(json.loads(text.rsplit("Routing decision: ", 1)[1])["mode"], "blocked")

    def test_short_audit_recovers_only_scoped_leads(self):
        for name, query in (("Rack 04", "rack 04"), ("Étage 7", "E\u0301tage 7"), ("Straße 3", "STRASSE 3")):
            state = self.store.snapshot()
            for key, changes in (("original", {}), ("private", dict(session="elsewhere")),
                                 ("foreign", dict(project="elsewhere")), ("other", dict(actor="elsewhere")),
                                 ("purpose", dict(operation="execute"))):
                job = dict(request_id=key, project=self.store.key, session=None, status="FAILED",
                           operation="review engineering input", request=dict(conditions=dict(object=name)))
                state["jobs"][key] = dict(job, **changes)
            with patch.object(self.store, "snapshot", return_value=state):
                route = self.route("Audit " + query + " again and propose fixes. Leave the model unchanged.")
                self.assertEqual(route["intent"], "audit")
                self.assertIn("Leave the model unchanged", route["constraints"])
                # A request with a second goal (the fixes) gives the earlier work of each goal in goal_evidence.
                self.assertEqual({r["reference"]["id"] for r in route["goal_evidence"]}, {"original", "purpose"})
                self.assertNotIn("ELIGIBLE", {goal["eligibility"] for r in route["goal_evidence"] for goal in r["goals"].values()})
                route = self.route("Audit " + query + " again.")
                self.assertEqual(route["intent"], "audit")
                # Earlier work of another operation on the same object is found. Other owners stay hidden.
                # A task that does not fit in the size limit of the hook stands behind the named command.
                found = {r["reference"]["id"] for r in route["recall"]}
                self.assertLessEqual({"original"}, found)
                if found != {"original", "purpose"}:
                    self.assertTrue(route["more_references"])
                    _, _, text, *options = shlex.split(route["recall_next"])
                    self.assertEqual(options[::2], ["--operation"])
                    page = operations.recall_page(self.store, state, text, operation=options[1])
                    self.assertEqual({r["reference"]["id"] for r in page["references"]}, {"original", "purpose"})
                self.assertNotIn("ELIGIBLE", {r["eligibility"] for r in route["recall"]})
                self.assertEqual(route.pop("digest"), digest(route))
                self.assertNotIn("recall", self.route("Audit " + query + "1."))
                self.assertNotIn("goal_evidence", self.route("Audit " + query + "1 and propose fixes."))

    def test_context_limit_reports_hidden_references(self):
        for size in (21, 201, 410):
            state = self.store.snapshot()
            for i in range(size):
                state["jobs"][str(i)] = dict(request_id=str(i), project=self.store.key, session=None,
                    operation="review engineering input", status="FAILED", request=dict(conditions=dict(object="Track")))
            with patch.object(self.store, "snapshot", return_value=state):
                route = self.route("Audit Track.")
            self.assertTrue(route["more_references"])
            # Each failed task gives two references: the task and its failure.
            self.assertEqual(route["recall_total"], 2 * size)
            self.assertLess(len(route["recall"]), size)
            self.assertIn("recall_next", route)
            self.assertEqual(route.pop("digest"), digest(route))

    def test_short_retrieval_never_selects_a_write(self):
        for prompt, expected in (("Why did we choose the bridge width?", "decision-basis-request"),
                                 ("Which test established this limit?", "decision-basis-request"),
                                 ("Compare the two reports with the last review.", "report-comparison"),
                                 ("Recheck the import failure on the current release.", "failure-recheck")):
            route = self.route(prompt)
            self.assertEqual(route["reason"], expected)
            self.assertEqual(route["mode"], "local-retrieval")
        for prompt in ("Do not audit Rack 4.", '"Audit Rack 4."', "Good morning."):
            self.assertEqual(cli.prompt_hook(self.store, dict(hook_event_name="UserPromptSubmit", prompt=prompt)), {})
        self.assertIsNone(operations.classify_prompt("Continue the approved work."))
        self.assertEqual(operations.classify_prompt("Continue the approved work.", {})["mode"], "blocked")

    def test_full_task_can_retrieve_every_reference_after_compact_preparation(self):
        for size in (200, 201, 451):
            state = self.store.snapshot()
            for i in range(size):
                state["jobs"][str(i)] = dict(request_id=str(i), project=self.store.key, session=None,
                    operation="inspect", status="FAILED", request=dict(conditions=dict(object="Cable")))
            job = state["jobs"]["0"]
            full = operations.recall_task(self.store, state, job)
            preview = operations.prepare_recall_reply(job, full)["recall"]
            self.assertEqual(len(preview["references"]), operations.RECALL_PAGE)
            self.assertTrue(preview["more_references"])
            self.assertFalse(full["more_references"])
            self.assertEqual(len(full["references"]), preview["reference_count"])
            self.assertEqual({row["reference"]["id"] for row in full["references"]}, set(state["jobs"]))

    def test_authored_terms_and_bibliography_do_not_cut_off_after_eight_entries(self):
        for field in ("exact_aliases", "related_terms", "bibliography"):
            for count in (8, 9, 201):
                items = [f"source-{i}" for i in range(count)]
                phases = list(operations.requirement_phases({field:items + [items[0]]}))
                self.assertEqual([p[1] for p in phases], items)
            for bad in (None, {}, [None], [""], "term"):
                with self.assertRaises(ValueError):
                    list(operations.requirement_phases({field:bad}))
