"""Goal continuity and stop admission through owner decisions and ordinary handlers."""
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from harness import cli, goal_events, operations, registry, session_start
from harness.state import Store, digest
import test_harness


class Fixture(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        project = root / "project"
        project.mkdir()
        state = patch.dict(os.environ, XDG_STATE_HOME=str(root / "state"))
        state.start()
        self.addCleanup(state.stop)
        self.project = project
        self.store = Store(project, session="original")

    def job(self, ident="measure-1"):
        request = {"conditions": {"object": "bearing clearance"}, "input": {"value": 2}}
        return dict(request_id=ident, operation="measure", request=request, status="PENDING", revision="R1",
                    input_digest=digest(request["input"]), project=self.store.key, actor=self.store.actor,
                    session=self.store.session)

    def specification(self, ident, job=None):
        refs = [] if not job else [dict(request_id=job["request_id"], operation=job["operation"], path="req.json",
                                      input_digest=job["input_digest"], request_digest=digest(job["request"]))]
        return dict(goal_id=ident, project=self.store.key, route_revision="R1", artifact_revision="A1",
                    completion_criterion="verified clearance", owner_instruction_ref="owner instruction",
                    targets=[], completion_checks=[], permitted_operations=["measure"], request_refs=refs,
                    exceptions=[], preference="to_goal", dimensions={"activity": {"measurement": 3}})

    def decision(self, action, ident, **fields):
        record = dict(action=action, event_id=ident, **fields)
        return operations.record_conflict_decision(self.store, record)

    def hook(self, prompt, **event):
        data = dict(hook_event_name="UserPromptSubmit", prompt=prompt, **event)
        with patch.object(sys, "stdin", io.StringIO(json.dumps(data))):
            return cli.invoke(self.store, SimpleNamespace(action="hook"))



class GoalContinuityTests(Fixture):
    def test_exact_prompt_stop_applies_without_another_turn_and_keeps_sibling(self):
        first = self.specification("first")
        operations.record_goal(self.store, first)
        operations.record_goal(self.store, self.specification("sibling"))
        self.hook("Stop goal first.")
        state = self.store.snapshot()
        self.assertEqual(state["decision_goals"]["first"]["status"], "STOPPED")
        self.assertEqual(state["decision_goals"]["sibling"]["status"], "ACTIVE")
        self.assertEqual(state["goal_revisions"]["first"]["1"]["status"], "ACTIVE")
        event = next(row for row in state["goal_transitions"].values() if row["kind"] == "stopped")
        self.assertEqual((event["producer"], event["previous_revision"], event["goal_revision"]), ("prompt-router", 1, 2))

    def test_synthetic_hook_cannot_stop_a_goal(self):
        operations.record_goal(self.store, self.specification("first"))
        before = self.store.snapshot()
        self.hook("Stop goal first.", replay=True)
        self.assertEqual(self.store.snapshot(), before)

    def test_stop_and_revision_share_a_stable_target_in_both_orders(self):
        for ident, stop_first in (("early", True), ("late", False)):
            with self.subTest(stop_first=stop_first):
                goal = self.specification(ident)
                operations.record_goal(self.store, goal)
                update = dict(goal, artifact_revision="A2")
                if stop_first:
                    self.decision("goal_stop", f"stop-{ident}", goal_id=ident)
                operations.record_goal(self.store, update)
                if not stop_first:
                    self.decision("goal_stop", f"stop-{ident}", goal_id=ident)
                state = self.store.snapshot()
                active = state["decision_goals"][ident]
                self.assertEqual((active["revision"], active["status"], active["artifact_revision"]), (3, "STOPPED", "A2"))
                self.assertEqual(state["goal_revisions"][ident]["1"]["artifact_revision"], "A1")
                self.assertEqual(len([row for row in state["goal_transitions"].values()
                                      if row["goal_id"] == ident and row["kind"] == "stopped"]), 1)

    def test_one_stopped_claimant_keeps_an_independent_shared_consumer(self):
        job = self.job()
        first = operations.record_goal(self.store, self.specification("first", job))
        second = operations.record_goal(self.store, self.specification("second", job))
        self.decision("goal_stop", "stop-first", goal_id="first")
        state = self.store.snapshot()
        self.assertEqual(operations.goal_request_guard(self.store, state, job, goal_guard=("second", second["revision"])), [])
        blocked = operations.goal_request_guard(self.store, state, job, goal_guard=("first", first["revision"]))
        self.assertEqual([item["goal_id"] for item in blocked], ["first"])
        self.decision("goal_stop", "stop-second", goal_id="second")
        self.assertCountEqual([row["goal_id"] for row in operations.goal_request_guard(self.store, self.store.snapshot(), job)],
                              ["first", "second"])

    def test_transition_and_delivery_survive_restart_and_identical_ack(self):
        operations.record_goal(self.store, self.specification("first"))
        restarted = Store(self.store.project, session=self.store.session)
        delivery, = goal_events.pending(restarted, restarted.snapshot())
        self.assertIn(delivery["event"], restarted.snapshot()["goal_transitions"])
        self.decision("goal_delivery_ack", "ack", delivery_id=delivery["id"], transition_id=delivery["event"])
        snapshot = restarted.snapshot()
        self.decision("goal_delivery_ack", "ack", delivery_id=delivery["id"], transition_id=delivery["event"])
        self.assertEqual(restarted.snapshot(), snapshot)
        self.assertEqual(goal_events.pending(restarted, snapshot), [])
        with self.assertRaisesRegex(ValueError, "delivery receipt"):
            self.decision("goal_delivery_ack", "bad-ack", delivery_id=delivery["id"], transition_id="another-event")

    def test_pending_delivery_is_visible_to_both_ordinary_session_readers(self):
        operations.record_goal(self.store, self.specification("first"))
        original = self.store.snapshot()
        delivery, = goal_events.pending(self.store, original)
        startup = session_start.recorded_work(self.project, caller=self.store, snapshot=original)
        self.assertIn(delivery["id"], startup)
        reply = operations.recall_page(self.store, original, None)
        self.assertEqual(reply["context"]["goal_deliveries"], [delivery])
        other = Store(self.project, session="other")
        self.assertNotIn(delivery["id"], session_start.recorded_work(self.project, caller=other, snapshot=original))
        self.assertEqual(self.store.snapshot(), original)

    def test_owner_resumes_only_the_exact_old_goal_in_another_session(self):
        original = operations.record_goal(self.store, self.specification("first"))
        other = Store(self.store.project, session="other")
        event = dict(action="goal_resume", event_id="resume", goal_id="first", previous_session="original",
                     previous_goal_revision=original["revision"], goal_digest=original["digest"])
        self.assertEqual(goal_events.pending(other, other.snapshot()), [])
        with self.assertRaisesRegex(ValueError, "scope or revision"):
            operations.record_conflict_decision(other, dict(event, goal_digest="wrong"))
        operations.record_conflict_decision(other, event)
        current = other.snapshot()["decision_goals"]["first"]
        self.assertEqual((current["revision"], current["origin_session"], current["session"]), (2, "original", "other"))
        self.assertEqual(other.snapshot()["goal_transitions"]["resume"]["origin_session"], "original")
        with self.assertRaisesRegex(ValueError, "scope or revision"):
            operations.record_conflict_decision(other, dict(event, event_id="stale"))

    def test_failure_and_verified_correction_only_change_its_owned_goal(self):
        failed = dict(self.job(), status="FAILED")
        corrected = dict(self.job("measure-2"), status="VERIFIED")
        goal = self.specification("first", failed)
        goal["request_refs"] += self.specification("first", corrected)["request_refs"]
        original = operations.record_goal(self.store, goal)
        independent = operations.record_goal(self.store, self.specification("second"))
        with self.store.transaction() as state:
            state["jobs"].update({receipt["request_id"]: receipt for receipt in (failed, corrected)})
        self.decision("goal_observe", "failure", goal_id="first", previous_goal_revision=original["revision"],
                      observation="failure", request_id=failed["request_id"], receipt_digest=digest(failed))
        suspended = self.store.snapshot()["decision_goals"]["first"]
        self.assertEqual((suspended["status"], suspended["dimensions"]["activity"]["investigation"]), ("SUSPENDED", 3))
        self.decision("goal_observe", "correction", goal_id="first", previous_goal_revision=suspended["revision"],
                      observation="verified_correction", request_id=corrected["request_id"], receipt_digest=digest(corrected))
        snapshot = self.store.snapshot()
        self.assertEqual(snapshot["decision_goals"]["first"]["status"], "ACTIVE")
        self.assertEqual(snapshot["decision_goals"]["second"], independent)
        self.assertEqual(snapshot["goal_transitions"]["correction"]["changed_evidence"][0]["id"], corrected["request_id"])


class ClaimedGoalTests(Fixture):
    def prepared(self):
        revision = registry.stage(self.store, test_harness.Work.contract(self, 2))["revision"]
        registry.activate(self.store, "measure", revision, None, "reviewer")
        with patch.object(operations, "evidence", return_value={"search": {"matches": []}}):
            prepared = operations.prepare(self.store, "measure", dict(request_id="measured", input={"length": 2}, conditions={"unit": "mm"}))
        self.assertEqual(prepared["status"], "PENDING")
        return prepared

    def test_stop_after_worker_claim_keeps_late_evidence_at_original_revision(self):
        prepared = self.prepared()
        first = operations.record_goal(self.store, self.specification("first", prepared))

        def worker(*_):
            active = self.store.snapshot()["jobs"]["measured"]
            self.assertEqual(active["status"], "CLAIMED")
            self.decision("goal_stop", "stop-claimed", goal_id="first")
            return {"result": 4}

        with patch.object(registry, "invoke", side_effect=worker):
            result = operations.run(self.store, "measured", goal_guard=("first", first["revision"]))
        state = self.store.snapshot()
        self.assertNotEqual(result["status"], "VERIFIED")
        self.assertEqual(state["decision_goals"]["first"]["status"], "STOPPED")
        late, = state["quarantine"]
        self.assertEqual((late["session"], late["goal_revisions"], late["result"]),
                         ("original", {"first": 1}, {"result": 4}))

    def test_stop_after_claim_preserves_a_shared_authorized_consumer(self):
        prepared = self.prepared()
        operations.record_goal(self.store, self.specification("first", prepared))
        operations.record_goal(self.store, self.specification("second", prepared))

        def worker(*_):
            self.decision("goal_stop", "stop-shared", goal_id="first")
            return {"result": 4}

        with patch.object(registry, "invoke", side_effect=worker):
            result = operations.run(self.store, "measured")
        self.assertEqual(result["status"], "VERIFIED")
        state = self.store.snapshot()
        self.assertEqual(state["decision_goals"]["second"]["status"], "ACTIVE")
        self.assertEqual(operations.operation_goal_fields(self.store, state, "measured"), {"goal_id": "second", "goal_revision": 1})
        self.assertEqual(state["quarantine"], [])

    def test_revocation_before_and_after_admission_blocks_a_current_result(self):
        prepared = self.prepared()
        operations.record_goal(self.store, self.specification("first", prepared))
        cli.control(self.store, "/eng_sk_harness off")
        with patch.object(registry, "invoke") as worker:
            with self.assertRaises(ValueError):
                operations.run(self.store, "measured")
            worker.assert_not_called()
        cli.control(self.store, "/eng_sk_harness on")

        def worker_after_admission(*_):
            cli.control(self.store, "/eng_sk_harness off")
            return {"result": 4}

        with patch.object(registry, "invoke", side_effect=worker_after_admission):
            result = operations.run(self.store, "measured")
        self.assertNotEqual(result["status"], "VERIFIED")
        late, = self.store.snapshot()["quarantine"]
        self.assertEqual(late["goal_revisions"], {"first": 1})
