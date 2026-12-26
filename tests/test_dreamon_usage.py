from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from harness import dreamon_usage
from kb.dreamon_report import render


def event(identifier, kind, request="req-1", **fields):
    return dict(event_id=identifier, kind=kind, project="project", session="session",
                request_id=request, **fields)


def goal(**extra):
    return dict(project="project", actor="actor", session="session", revision=1,
                request_refs=[dict(request_id="req-1")], **extra)


def attempt(**fields):
    return {"session": "session", "request_id": "req-1", "actual_model": "model",
            "billing": "fixture-units", "rate_version": "rate-1", **fields}


class DreamOnUsageTests(unittest.TestCase):
    def collect(self, state, events, scope, diagnostics=None):
        store = SimpleNamespace(key="project", session="session", actor="actor", snapshot=lambda: state)
        with patch.object(dreamon_usage.incidents, "events", return_value=(events, diagnostics or [])):
            return dreamon_usage.observations(store, scope)

    def test_scoped_operation_retries_and_independent_attempt(self):
        rows = [event("1", "operation", elapsed_s=2, attempt_id="a", status="FAILED"),
                event("2", "operation", elapsed_s=2, attempt_id="a", status="FAILED"),
                event("3", "operation", elapsed_s=4, attempt_id="b", status="VERIFIED"),
                event("4", "operation", request="unrelated", elapsed_s=100)]
        result = self.collect({}, rows, {"refs": ["1"]})
        self.assertEqual([(row["seconds"], row["status"]) for row in result], [(2, "FAILED"), (4, "VERIFIED")])
        self.assertEqual(result[0]["evidence"], ["1", "2"])

    def test_dispatch_and_verified_goal_keep_failed_cost_and_count_once(self):
        rows = [event("1", "submission", goal_id="g", goal_revision=1, received_at=1),
                event("2", "operation", goal_id="g", goal_revision=1, attempt_id="a", elapsed_s=4,
                      status="FAILED"),
                event("3", "operation", goal_id="g", goal_revision=1, attempt_id="b", elapsed_s=2,
                      status="VERIFIED"),
                event("4", "goal", goal_id="g", goal_revision=1, status="complete", remaining_count=0)]
        state = {"decision_goals": {"g": goal(status="COMPLETED", completed=9)}, "attempts": {
            "a": attempt(status="FAILED", uncertain_sends=0, charge=3, elapsed_s=4, usage={"input_tokens": 2}),
            "b": attempt(status="VERIFIED", uncertain_sends=0, charge=7, elapsed_s=2, usage={"prompt_tokens": 5})}}
        records = self.collect(state, rows, {"goal_id": "g"})
        with tempfile.TemporaryDirectory() as directory:
            summary = render(Path(directory), [{"id": "run", "stages": [{"records": records}]}])["stats"]["summary"]
        self.assertEqual(summary["time_to_verified_success"], {"g@1": 8})
        self.assertEqual(summary["managed_dispatch_cost_per_verified_goal"][0]["cost_per_verified_goal"], 10)
        ordinary = summary["work"]["ordinary"]["metrics"]
        self.assertEqual(ordinary["seconds"]["observed"], 6)
        self.assertEqual(ordinary["input_tokens"]["observed"], 7)
        self.assertIsNone(summary["cost_per_verified_goal"])

    def test_owned_journal_revision_is_retained_and_unowned_request_is_excluded(self):
        store = SimpleNamespace(key="project", session="session", actor="actor")
        from harness import reported_work
        request = reported_work.PREFIX + "one"
        key = reported_work.event_key(store, request, 1)
        state = {"reported_work": {request: dict(project="project", actor="actor", session="session",
                 revisions=[dict(revision=1, recorded_at=1, given={})])}}
        rows = [event(key, "work.reported", request=None, revision=1, failures=2)]
        result = self.collect(state, rows, {"journal": [dict(request=request, revision=1)]})
        self.assertEqual([(row["kind"], row["revision"]) for row in result], [("journal_revision", 1)])
        state["reported_work"][request]["actor"] = "other"
        self.assertEqual(self.collect(state, rows, {"journal": [dict(request=request, revision=1)]}), [])

    def test_conflicting_ids_and_timing_preserve_unaffected_observation(self):
        rows = [event("conflict", "operation", elapsed_s=30),
                event("conflict", "operation", elapsed_s=4),
                event("1", "operation", attempt_id="a", elapsed_s=2),
                event("2", "operation", attempt_id="a", elapsed_s=8),
                event("3", "operation", attempt_id="b", elapsed_s=9)]
        result = self.collect({}, rows, {"request_id": "req-1"})
        self.assertEqual([row["seconds"] for row in result], [None, 9])
        self.assertEqual(result[0]["measurement_status"], "CONFLICT")

    def test_unknown_charge_and_incomplete_capture_prevent_complete_attribution(self):
        rows = [event("1", "operation", goal_id="g", goal_revision=1, attempt_id="a", status="FAILED"),
                event("2", "goal", goal_id="g", goal_revision=1, status="complete", remaining_count=0)]
        state = {"decision_goals": {"g": goal(status="COMPLETED", completed=9)}, "attempts": {
            "a": attempt(status="FAILED", uncertain_sends=1, charge=3)}}
        records = self.collect(state, rows, {"goal_id": "g"}, ["truncated frame"])
        self.assertTrue(records[-1]["verified"])
        self.assertNotIn("managed_attribution_complete", records[-1])
        self.assertNotIn("verified_at", records[-1])
        self.assertEqual(next(row for row in records if row.get("unit"))["charge"], 3)

    def test_shared_attempt_and_other_session_do_not_establish_charge_attribution(self):
        rows = [event("1", "operation", goal_revisions={"g": 1, "other": 1}, attempt_id="a"),
                event("2", "goal", goal_id="g", goal_revision=1, status="complete", remaining_count=0)]
        state = {"decision_goals": {"g": goal(status="COMPLETED", completed=9)}, "attempts": {
            "a": attempt(status="VERIFIED", uncertain_sends=0, charge=4), "b": {**attempt(charge=5),
                                                                             "session": "other"}}}
        records = self.collect(state, rows, {"request_id": "req-1"})
        self.assertEqual(len([row for row in records if row.get("unit")]), 1)
        self.assertNotIn("managed_attribution_complete", records[-1])

    def test_shared_or_multiple_submissions_cannot_set_time_to_success(self):
        completed = event("complete", "goal", goal_id="g", goal_revision=1, status="complete", remaining_count=0)
        shared = event("shared", "submission", goal_revisions={"g": 1, "other": 1}, received_at=1)
        single = event("single", "submission", goal_id="g", goal_revision=1, received_at=2)
        repeated = event("repeated", "submission", goal_id="g", goal_revision=1, received_at=4)
        state = {"decision_goals": {"g": goal(status="COMPLETED", completed=9)}}
        for submissions in ([shared], [single, repeated]):
            records = self.collect(state, [*submissions, completed], {"goal_id": "g"})
            outcome = next(row for row in records if row["kind"] == "goal_outcome")
            self.assertTrue(outcome["verified"])
            self.assertNotIn("requested_at", outcome)
