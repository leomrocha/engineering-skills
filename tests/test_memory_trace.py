"""Check managed receipt retrieval and use against independent caller decisions."""
import json
from unittest.mock import patch

from harness import incidents, memory_trace, operations
import test_functional_guards as guards
import unittest


class Trace(unittest.TestCase):
    def setUp(self):
        fixture = guards.GuardTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.fx = fixture
        self.store = fixture.store
        root = self.store.project
        (root / ".engineering-skills").mkdir(mode=0o700, exist_ok=True)
        (root / "_local").mkdir(mode=0o700, exist_ok=True)
        self.log = root / "_local/incidents.md"
        self.log.touch(mode=0o600)
        self.config = root / ".engineering-skills/capture.json"
        self.capture(True)

    def capture(self, enabled):
        self.config.write_text(json.dumps(dict(enabled=enabled, path="_local/incidents.md")))
        self.config.chmod(0o600)

    def report(self, **kwargs):
        return memory_trace.report(self.store, self.store.snapshot(), **kwargs)

    def prior(self):
        self.fx.conversion("one")
        operations.run(self.store, "one")

    def test_first_prepare_and_read_only_counts(self):
        self.fx.conversion("first")
        before = self.store.snapshot()
        row, = self.report()["rows"]
        self.assertEqual(self.store.snapshot(), before)
        self.assertEqual(row["calls"], 1)
        self.assertFalse(row["opportunity"])
        self.assertIsNone(row["applied"])
        self.assertEqual(row["response_bytes"], 0)

    def test_selection_reuses_with_a_decision_but_no_goal_check(self):
        self.prior()
        self.fx.conversion("two")
        result = self.report()
        row = result["rows"][-1]
        self.assertTrue(row["opportunity"])
        self.assertTrue(row["applied"])
        self.assertIsNone(row["correct_reuse"])
        self.assertFalse(row["retrieval_missed"])
        ref, = result["references"]
        self.assertEqual(ref["use"], "applied")
        self.assertIn(ref["decision"], self.store.snapshot()["decision_records"])
        self.assertTrue(ref["delivered"])
        self.assertGreaterEqual(ref["rank"], 1)
        self.assertNotIn("same method", self.log.read_text())

    def test_recheck_keeps_a_reason_without_copying_private_text(self):
        self.prior()
        self.fx.conversion("two", recheck=dict(previous_request_id="one", reason="SECRET_VALUE"))
        row = self.report()["rows"][-1]
        self.assertTrue(row["justified_skip"])
        self.assertFalse(row["applied"])
        self.assertNotIn("SECRET_VALUE", self.log.read_text())

    def test_delivery_loss_keeps_the_automatic_decision(self):
        self.prior()
        with patch.object(operations, "RECALL_PAGE", 0):
            self.fx.conversion("two")
        row = self.report()["rows"][-1]
        self.assertTrue(row["delivery_missed"])
        self.assertTrue(row["applied"])
        self.assertFalse(row["retrieval_missed"])

    def test_missing_query_result_does_not_remove_obligation(self):
        self.prior()
        with patch.object(operations, "recall_projection", return_value=dict(references=[], diagnostics=[])):
            self.fx.conversion("two")
        row = self.report()["rows"][-1]
        self.assertTrue(row["retrieval_missed"])
        self.assertTrue(row["opportunity"])

    def test_disabled_then_recovered(self):
        self.capture(False)
        self.fx.conversion("first")
        self.assertFalse(self.report()["rows"][0]["traced"])
        self.capture(True)
        self.fx.conversion("second")
        self.assertEqual(self.report()["counts"]["traced"], dict(yes=1, known=2, unknown=0))

    def test_damaged_decision_cannot_prove_use(self):
        self.prior()
        self.fx.conversion("two")
        state = self.store.snapshot()
        next(iter(state["decision_records"].values()))["reason"] = "altered"
        self.assertIsNone(memory_trace.report(self.store, state)["rows"][-1]["applied"])

    def test_repeat_does_not_add_an_opportunity_or_duplicate_event(self):
        self.fx.conversion("one")
        self.fx.conversion("one")
        events, _ = incidents.events(self.store)
        row, = self.report(events=events)["rows"]
        self.assertEqual((row["calls"], row["repeated_calls"]), (2, 1))
        self.assertEqual(self.report()["counts"]["tasks"], 1)

    def test_missing_or_changed_counter_only_affects_dependent_metric(self):
        self.fx.conversion("first")
        events, _ = incidents.events(self.store)
        event = next(e for e in events if e.get("name") == memory_trace.NAME)
        event.pop("elapsed_s")
        row, = self.report(events=events)["rows"]
        self.assertIsNone(row["elapsed_s"])
        self.assertTrue(row["traced"])
        event["receipt_refs"] = "malformed"
        self.assertFalse(self.report(events=events)["rows"][0]["traced"])

    def test_declined_result_keeps_rejection_proof(self):
        self.prior()
        with self.store.transaction() as state:
            state["jobs"]["one"]["engineering_verdict"] = "FAIL"
        self.fx.conversion("two")
        result = self.report()
        self.assertTrue(result["rows"][-1]["rejected"])
        self.assertTrue(result["references"][0]["rejection_digest"])

    def test_other_session_cannot_contribute_calls_or_jobs(self):
        self.fx.conversion("one")
        events, _ = incidents.events(self.store)
        state = self.store.snapshot()
        state["jobs"]["other"] = dict(state["jobs"]["one"], request_id="other", session="other")
        result = memory_trace.report(self.store, state, events=events+[dict(e, session="other") for e in events])
        self.assertEqual(result["counts"]["tasks"], 1)
        self.assertEqual(result["counts"]["calls"]["observed"], 1)

    def test_correct_reuse_requires_a_matching_value_check_for_this_request(self):
        import test_goal_execution as goals
        self.prior()
        fixture = goals.GoalExecutionTests()
        fixture.store, fixture.tools, fixture.project = self.store, self.fx, self.store.project
        ref, _ = fixture.request_ref("two")
        fixture.goal("current", [ref])
        operations.continue_goal(self.store, "two")
        result = self.report()
        self.assertTrue(result["rows"][-1]["correct_reuse"])
        self.assertFalse(result["rows"][-1]["avoidable_rediscovery"])
        self.assertTrue(result["references"][0]["verification"])
        state = self.store.snapshot()
        state["decision_goals"]["current"]["completion_checks"][0]["request_id"] = "peer"
        self.assertIsNone(memory_trace.report(self.store, state)["rows"][-1]["correct_reuse"])

    def test_changed_source_breaks_proof_even_with_the_same_request_id(self):
        self.prior()
        self.fx.conversion("two")
        state = self.store.snapshot()
        state["jobs"]["one"]["revision"] = "other"
        updated = memory_trace.report(self.store, state)
        self.assertIsNone(updated["rows"][-1]["applied"])
        self.assertEqual(updated["references"][0]["first_missing"], "source")

    def test_conflicting_event_ids_do_not_count_as_repeats(self):
        self.fx.conversion("first")
        events, _ = incidents.events(self.store)
        event = next(e for e in events if e.get("name") == memory_trace.NAME)
        result = self.report(events=events+[dict(event, elapsed_s=1)])
        self.assertFalse(result["rows"][0]["traced"])
        self.assertEqual(result["capture_diagnostics"], 1)
