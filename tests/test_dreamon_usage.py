from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from harness import dreamon_usage
from kb.dreamon_report import render


PROOF = dict(checks_expected=1, checks_passed=1, value_checks=1, check_digest="a"*64)


def event(identifier, kind, request="req-1", **fields):
    if kind == "goal" and fields.get("status") == "complete":
        fields = {**PROOF, **fields}
    if kind == "submission":
        fields.setdefault("source_event_id", "original")
    return dict(event_id=identifier, kind=kind, project="project", session="session",
                request_id=request, **fields)


def goal(**extra):
    return dict(project="project", actor="actor", session="session", revision=1, owner_instruction_ref="original",
                request_refs=[dict(request_id="req-1")], completion_checks=[dict(id="value", expected=7)],
                verification=PROOF, **extra)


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

    def test_a_word_in_the_name_of_a_rate_or_a_model_hides_nothing(self):
        state = {"decision_goals": {"g": goal(status="ACTIVE")}, "attempts": {
            "a": attempt(status="VERIFIED", uncertain_sends=0, charge=3, rate_version="per-token-2", actual_model="secret-scan")}}
        record = next(row for row in self.collect(state, [], {"goal_id": "g"}) if row["id"].startswith("dispatch:"))
        self.assertEqual((record["rate_version"], record["model"]), ("per-token-2", "secret-scan"))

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

    def test_legacy_goal_rows_cannot_claim_prior_completion_without_current_transition(self):
        owner = dict(project="project", actor="actor", session="session")
        current = dict(goal(status="COMPLETED", completed=9), revision=2, digest="same-input")
        original = dict(current, revision=1, status="ACTIVE")
        rows = [event("submission", "submission", goal_id="g", goal_revision=1, received_at=1),
                event("complete", "goal", goal_id="g", goal_revision=1, status="complete", remaining_count=0)]
        legacy, = dreamon_usage._goal_rows({"g": (current, {"req-1"})}, rows, [], [])
        self.assertNotIn("verified", legacy)
        state = {"decision_goals": {"g": current}, "goal_revisions": {"g": {"1": original}},
                 "goal_transitions": {"done": dict(owner, kind="completed", goal_id="g", goal_revision=2,
                                                       previous_revision=1)}}
        result, = [item for item in self.collect(state, rows, {"goal_id": "g"}) if item["kind"] == "goal_outcome"]
        self.assertEqual((result["goal_id"], result["verified"]), ("g@2", True))
        state["goal_transitions"]["done"]["session"] = "other"
        foreign, = [item for item in self.collect(state, rows, {"goal_id": "g"}) if item["kind"] == "goal_outcome"]
        self.assertNotIn("verified", foreign)

    def test_goal_population_shared_dispatch_and_failed_goal(self):
        goals = {name: goal(status=status, completed=9) for name, status in (("a", "COMPLETED"), ("b", "FAILED"))}
        rows = [event("start-a", "submission", goal_id="a", goal_revision=1, received_at=1),
                event("start-b", "submission", goal_id="b", goal_revision=1, received_at=3),
                event("verify-a", "goal", goal_id="a", goal_revision=1, status="complete", remaining_count=0),
                event("try", "operation", goal_revisions={"a": 1, "b": 1}, attempt_id="op", status="VERIFIED",
                      input_digest="input", output_digest="value", elapsed_s=3)]
        attempts = {"op": attempt(status="VERIFIED", uncertain_sends=0, charge=7, retries=0, provider_wait_s=2)}
        result = self.read(goals, rows, attempts)
        self.assertEqual(result["comparison"]["cost_per_success"], 7)
        self.assertEqual(result["comparison"]["success_rate"], .5)
        self.assertEqual(result["comparison"]["elapsed_seconds"], 7)
        self.assertEqual(result["comparison"]["seconds_to_success"], 8)
        self.assertEqual(result["attempt_seconds"]["observed"], 3)
        self.assertEqual(result["provider_wait_seconds"]["observed"], 2)
        self.assertEqual(result["comparison"]["traceable_goals"], 1)
        self.assertEqual(result["comparison"]["verified_goals"], 1)
        self.assertTrue(result["goals"][0]["first_pass"])
        self.assertNotIn("verified_at", result["goals"][1])
        self.assertIsNone(self.read(goals, rows, attempts, goal_id="a")["comparison"]["cost"])

    def read(self, goals, events, attempts, diagnostics=(), goal_id=None):
        from harness import workflow_usage
        store = SimpleNamespace(key="project", session="session", actor="actor", project=Path("."))
        with patch.object(dreamon_usage.incidents, "events", return_value=(events, list(diagnostics))) as reader:
            answer = workflow_usage.report(store, dict(decision_goals=goals, attempts=attempts), goal_id=goal_id)
        reader.assert_called_once_with(store)
        return answer["goal_accounting"]

    def test_repair_charges_include_failures_and_totals_survive_missing_tokens(self):
        goals = {"a": goal(status="COMPLETED", completed=13)}
        scope = dict(goal_id="a", goal_revision=1)
        rows = [event("start", "submission", received_at=1, **scope),
                event("fail", "operation", attempt_id="x", status="FAILED", elapsed_s=2, **scope),
                event("end", "operation", attempt_id="y", status="VERIFIED", elapsed_s=4,
                      input_digest="input", output_digest="proof", retry_of="fail", **scope),
                event("outcome", "goal", status="complete", remaining_count=0, **scope)]
        attempts = {"x": attempt(status="FAILED", uncertain_sends=0, charge=4, retries=0),
                    "y": attempt(status="VERIFIED", uncertain_sends=0, charge=0, retries=1, usage={"input_tokens": 0})}
        result = self.read(goals, rows, attempts)
        self.assertEqual(result["comparison"]["cost_per_success"], 4)
        self.assertEqual(result["goals"][0]["retries"], 1)
        self.assertFalse(result["goals"][0]["first_pass"])
        self.assertEqual(result["comparison"]["elapsed_seconds"], 12)
        self.assertIsNone(result["provider_wait_seconds"]["observed"])
        for change in (dict(rate_version="changed"), dict(charge=None), dict(billing="EUR"), dict(uncertain_sends=1)):
            changed = {"x": dict(attempts["x"], **change), "y": attempts["y"]}
            partial = self.read(goals, rows, changed)
            self.assertIsNone(partial["comparison"]["cost_per_success"])
            self.assertEqual(partial["comparison"]["success_rate"], 1)
            self.assertTrue(partial["charges"]["groups"])

    def test_no_success_and_missing_worker_do_not_produce_ratio(self):
        goals = {"a": goal(status="CANCELLED", completed=7)}
        rows = [event("start", "submission", received_at=4, goal_id="a", goal_revision=1)]
        attempts = {"x": attempt(goal_id="a", goal_revision=1, status="FAILED", uncertain_sends=0, charge=0)}
        result = self.read(goals, rows, attempts)["comparison"]
        self.assertEqual(result["cost"], 0)
        self.assertEqual(result["elapsed_seconds"], 3)
        self.assertIsNone(result["cost_per_success"])
        self.assertIsNone(result["seconds_to_success"])
        self.assertEqual(result["success_rate"], 0)
        attempts["z"] = attempt(status="FAILED", uncertain_sends=0, charge=8)
        report = self.read(goals, rows, attempts)
        self.assertEqual(len(report["unlinked_dispatch"]), 1)
        self.assertIsNone(report["comparison"]["cost"])
        self.assertIsNone(self.read({}, [], {})["comparison"]["success_rate"])

    def test_completeness_requires_independent_current_check_evidence(self):
        valid = goal(status="COMPLETED", completed=9)
        rows = [event("goal", "goal", goal_id="g", goal_revision=1, status="complete", remaining_count=0)]
        for change in (dict(verification={}), dict(verification=dict(PROOF, check_digest="b"*64)),
                       dict(completion_checks=[]), dict(revision=2), dict(verification=dict(PROOF, value_checks=0))):
            report = self.read({"g": dict(valid, **change)}, rows, {})
            self.assertEqual(report["comparison"]["verified_goals"], 0)
            self.assertIsNone(report["comparison"]["success_rate"])
        self.assertIsNone(self.read({"g": valid}, rows, {}, ["truncated"])["comparison"]["success_rate"])
        self.assertEqual(self.read({"g": valid}, rows, {})["comparison"]["success_rate"], 1)

    def test_unrelated_actor_and_foreign_session_cannot_supply_a_goal(self):
        rows = [event("goal", "goal", goal_id="g", goal_revision=1, status="complete", remaining_count=0)]
        for change in (dict(actor="other"), dict(session="other"), dict(project="other")):
            goal_row = dict(goal(status="COMPLETED"), **change)
            self.assertFalse(self.read({"g": goal_row}, rows, {})["goals"])

    def test_traceability_does_not_depend_on_success(self):
        goals = {"a": goal(status="FAILED", completed=13), "b": goal(status="COMPLETED", completed=7)}
        scope = dict(goal_id="a", goal_revision=1)
        rows = [event("fail", "operation", attempt_id="x", status="FAILED",
                      input_digest="input", output_digest="failure", **scope),
                event("check", "goal", status="partial", checks_passed=0, checks_expected=1,
                      check_digest="b"*64, remaining_count=1, **scope),
                event("done", "goal", goal_id="b", goal_revision=1, status="complete", remaining_count=0)]
        result = self.read(goals, rows, {})
        self.assertEqual(result["comparison"]["traceable_goals"], 1)
        self.assertEqual(result["comparison"]["traceable_verified_goals"], 0)
        self.assertEqual(result["comparison"]["verified_goals"], 1)
        first, second = result["goals"]
        self.assertEqual((first["traceable"], second["traceable"]), (True, False))


    def test_conflict_and_invalid_retry_diagnostics_reach_both_readers(self):
        goals = {"a": goal(status="COMPLETED", completed=9)}
        scope = dict(goal_id="a", goal_revision=1)
        done = event("done", "goal", status="complete", remaining_count=0, **scope)
        verified = event("op", "operation", status="VERIFIED", attempt_id="x", **scope)
        attempts = {"x": attempt(status="VERIFIED", uncertain_sends=0, charge=1, retries=0)}
        for problem in ([verified, dict(verified, status="FAILED")], [dict(verified, retry_of="missing")],
                        [dict(verified, retry_of="future"), dict(verified, event_id="future", status="FAILED")]):
            rows = [*problem, done]
            result = self.read(goals, rows, attempts)
            self.assertEqual(result["capture_diagnostics"], 1)
            self.assertIsNone(result["comparison"]["cost_per_success"])
            state = {"decision_goals": goals, "attempts": attempts}
            outcome = self.collect(state, rows, {"goal_id": "a"})[-1]
            self.assertEqual(outcome, result["goals"][0])
            self.assertEqual(outcome["capture_diagnostics"], 1)
            self.assertIsNone(outcome["retries"])
            self.assertNotIn("managed_attribution_complete", outcome)


class OrdinaryGoalReceipts(unittest.TestCase):
    def setUp(self):
        from test_ordinary_review import source
        self.source = source(baseline=[])
        correction = patch.object(dreamon_usage, "_correction", return_value=dict(
            periods={"new":"later"}, later="fix", baseline="old"))
        correction.start()
        self.addCleanup(correction.stop)
        from harness.state import digest
        self.source["effect_review"]["later"][0]["goal_id"] = "g"
        self.goal = goal(status="COMPLETED", completed=19)
        scope = dict(goal_id="g", goal_revision=1)
        self.events = [event("start", "submission", received_at=11, **scope),
                       event("op", "operation", attempt_id="a", status="VERIFIED",
                             scope_digest=digest(self.source["scope"]), artifact_revision="fix",
                             correction_at=10, recurrence=True,
                             input_digest="input", output_digest="output", **scope),
                       event("new", "goal", status="complete", remaining_count=0, **scope)]

    def read(self, diagnostics=None):
        store = SimpleNamespace(key="project", session="session", actor="actor",
                                snapshot=lambda: {"decision_goals": {"g": self.goal}})
        with patch.object(dreamon_usage.incidents, "events", return_value=(self.events, diagnostics or [])) as read:
            result = dreamon_usage.follow_up(store, self.source)
            read.assert_called_once_with(store)
            return result

    def test_runner_binds_receipts_and_rejects_stale_injected_follow_up(self):
        from harness import dreamon_run
        with tempfile.TemporaryDirectory() as folder:
            store = SimpleNamespace(key="project", session="session", actor="actor", project=Path(folder),
                                    snapshot=lambda: {"decision_goals": {"g": self.goal}})
            for start in (11, 12, 13, 10, 9, None):
                with self.subTest(start=start):
                    self.events[0]["received_at"] = start
                    errors = []
                    source = dict(self.source, follow_up={"decision": "KEEP_OBSERVING"})
                    with patch.object(dreamon_run, "sources", return_value=[source]), \
                            patch.object(dreamon_usage.incidents, "events", return_value=(self.events, [])):
                        rows = dreamon_run.evidence(store, ["knowledge"], {}, False, errors)
                    self.assertEqual(errors, [])
                    follow = rows["knowledge", "finding"]["follow_up"]
                    self.assertEqual(follow["later_exposures"], int(start is not None and start > 10))
                    self.assertEqual(follow["decision"], "REVIEW")

    def test_goal_observations_supply_time_and_outcome(self):
        for duration in (0, 1, 8):
            with self.subTest(duration=duration):
                self.goal["completed"] = 11 + duration
                row, = self.read()["effect_review"]["later"]
                self.assertEqual(row["elapsed_seconds"], duration)
                self.assertTrue(row["verified_success"])

    def test_local_failure_supersedes_asserted_success(self):
        self.source["effect_review"]["later"][0].update(verified_success=True, recurrence=True)
        self.goal["status"] = "FAILED"
        self.events[-1].update(status="failed", checks_passed=0)
        result = self.read()
        self.assertFalse(result["effect_review"]["later"][0]["verified_success"])
        self.assertEqual(result["follow_up"]["recurrence_rate"], 1)
        self.assertIn("contradictory outcome", result["follow_up"]["reasons"])

    def test_current_actor_revision_and_session_constrain_follow_up(self):
        for changes in (dict(actor="other"), dict(session="other"), dict(project="other"),
                        dict(revision=2), dict(verification={})):
            with self.subTest(changes=changes):
                self.goal = goal(status="COMPLETED", completed=19) | changes
                self.assertEqual(self.read()["follow_up"]["later_exposures"], 0)

    def test_self_generated_missing_and_conflicting_evidence(self):
        for row in self.events:
            with self.subTest(key=row["event_id"]):
                row["origin"] = "dreamon"
                self.assertEqual(self.read()["follow_up"]["later_exposures"], 0)
                del row["origin"]
        self.assertEqual(self.read(["truncated"])["follow_up"]["later_exposures"], 0)
        self.events.append(dict(self.events[-1], status="failed"))
        self.assertEqual(self.read()["follow_up"]["later_exposures"], 0)
        self.events.pop()
        self.assertEqual(self.read()["follow_up"]["later_exposures"], 1)

    def test_wrong_goal_operation_scope_or_revision_cannot_count_as_exposure(self):
        for field in ("scope_digest", "artifact_revision", "request_id"):
            with self.subTest(field=field), patch.dict(self.events[1], {field:"unrelated"}):
                self.assertEqual(self.read()["follow_up"]["later_exposures"], 0)
        self.source["effect_review"]["later"][0]["goal_id"] = "elsewhere"
        self.assertEqual(self.read()["follow_up"]["later_exposures"], 0)

    def test_empty_receipts_skip_incident_read(self):
        for value in (None, {}, {"later": [None]}):
            with patch.object(dreamon_usage.incidents, "events") as read:
                result = dreamon_usage.follow_up(None, {"effect_review": value})
                self.assertTrue(result["follow_up"]["reuse_invalidated"])
                read.assert_not_called()
