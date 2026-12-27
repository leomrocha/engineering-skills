import json
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from harness import cli, incidents
from harness import workflow_usage
import test_reported_work


class WorkflowUsageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        (self.root / ".engineering-skills").mkdir(mode=0o700)
        (self.root / "_local").mkdir(mode=0o700)
        self.log = self.root / "_local/incidents.md"
        self.log.touch(mode=0o600)
        config = self.root / ".engineering-skills/capture.json"
        config.write_text(json.dumps({"enabled": True, "path": "_local/incidents.md"}), encoding="utf-8")
        config.chmod(0o600)
        self.store = SimpleNamespace(project=self.root, key="project-a", session="session-a")
        self.store.snapshot = lambda: {"attempts": {}, "decision_goals": {}}

    def run_cli(self, *args):
        output = []
        with patch.object(cli, "Store", return_value=self.store), \
                patch("harness.policy.resolve", return_value={"harness": True}), \
                patch("sys.stdout.write", side_effect=output.append):
            self.assertEqual(cli.main(["workflow-usage", *args]), 0)
        return json.loads("".join(output))

    def test_disabled_capture_reports_unknown_and_cli_is_read_only(self):
        config = self.root / ".engineering-skills/capture.json"
        config.write_text(json.dumps({"enabled": False, "path": "_local/incidents.md"}), encoding="utf-8")
        config.chmod(0o600)
        result = self.run_cli()
        self.assertEqual(result["observed_window"], "UNKNOWN")
        self.assertIn("operation incidents", result["missing_coverage"])
        self.assertEqual(self.log.read_bytes(), b"")

    def test_current_session_goal_revision_retry_and_mixed_session(self):
        incidents.emit(self.store, "operation", event_id="failure-id", request_id="r1", goal_id="g1", goal_revision=2,
                       status="FAILED", retry_of=None, elapsed_s=1.5)
        incidents.emit(self.store, "operation", request_id="r1", goal_id="g1", goal_revision=2,
                       status="VERIFIED", retry_of="failure-id", elapsed_s=2)
        self.store.snapshot = lambda: {"attempts": {}, "decision_goals": {
            "g1": {"goal_id": "g1", "session": "session-a", "request_refs": [{"request_id": "r1"}]}}}
        incidents.emit(self.store, "submission", request_id="r1", goal_id="g1")
        incidents.emit(self.store, "interaction.signal", request_id="r1", goal_id="g1",
                       signal="wrong_result", severity=2)
        other = {"event_id": "other-session-event", "project": "project-a", "session": "other-session",
                 "kind": "operation", "request_id": "other", "status": "FAILED",
                 "captured_at": "2026-01-01T00:00:00+00:00"}
        with self.log.open("a", encoding="utf-8") as stream:
            stream.write("ENGSK-INCIDENT v1 " + json.dumps(other) + " END\n")
        result = self.run_cli("--goal-id", "g1")
        self.assertEqual(result["operations"]["attempts"], 2)
        self.assertEqual(result["operations"]["retries"], 1)
        self.assertEqual(result["operations"]["recoveries"], 1)
        self.assertEqual(result["operations"]["by_goal_revision"], {"g1@2": 2})
        self.assertEqual(result["interactions"]["categories"], {"wrong_result": 1})
        self.assertEqual(result["submissions"], 1)
        self.assertNotIn("other", json.dumps(result))

    def test_operation_outcomes_count_attempts_and_keep_unknowns(self):
        for attempt, status, seconds in [
                ("a", "STARTED", None), ("a", "RETURNED", 0), ("b", "FAILED", 1.25),
                ("c", "VERIFIED", 2), ("d", "STARTED", None), ("e", "UNKNOWN", None),
                ("f", "VERIFIED", None), ("f", "FAILED", None)]:
            incidents.emit(self.store, "operation", request_id="job", operation="workflow-usage",
                           attempt_id=attempt, status=status, elapsed_s=seconds)
        result = self.run_cli("--request-id", "job")["operations"]
        row = result["by_operation"]["workflow-usage"]
        self.assertEqual(row["attempts"], 6)
        self.assertEqual(row["transitions"], 8)
        self.assertEqual(row["outcomes"], {"RETURNED": 1, "FAILED": 1, "VERIFIED": 1,
                                           "UNCLOSED": 1, "UNKNOWN": 1, "CONFLICT": 1})
        self.assertEqual((row["timed"], row["observed_s"], row["elapsed_s"]), (3, 3.25, "UNKNOWN"))
        self.assertIn("workflow", row["purpose"])
        self.assertEqual(self.run_cli("--request-id", "other")["operations"]["by_operation"], {})

    def test_uses_count_each_family_and_need_a_later_event_that_names_an_id(self):
        use = lambda name, outcome, refs=(), given=(): incidents.emit(self.store, "use", family=name, name=name, outcome=outcome, total=len(refs),
                                                                    elapsed_s=.1, refs=list(refs), input_refs=list(given))
        before = self.run_cli()
        use("search", "found", ["s-1"])
        use("rule", "found", ["r-1", "r-2"])
        use("search", "no match")
        use("record", "found", ["r-2"], ["r-2"])
        after = self.run_cli()
        self.assertEqual(after["uses"], {
            "search": dict(calls=2, outcomes={"found": 1, "no match": 1}, used_later=0, not_observed=2),
            "rule": dict(calls=1, outcomes={"found": 1}, used_later=1, not_observed=0),
            "record": dict(calls=1, outcomes={"found": 1}, used_later=0, not_observed=1)})
        self.assertEqual((after["operations"], after["routes"], after["submissions"]), (before["operations"], before["routes"], before["submissions"]))

    def test_read_only_window_and_independent_durations(self):
        for family, duration in (("search", 1.25), ("procedure", 2), ("recall", 0)):
            incidents.emit(self.store, "use", family=family, elapsed_s=duration)
            report = self.run_cli()
            self.assertNotEqual(report["observed_window"], "UNKNOWN")
            self.assertEqual(report["read_timing"]["by_family"][family]["elapsed_s"], duration)
        self.assertEqual(report["read_timing"]["elapsed_s"], 3.25)
        self.assertEqual(report["operations"]["elapsed_s"], "UNKNOWN")

    def test_missing_and_invalid_read_times_keep_other_evidence(self):
        incidents.emit(self.store, "use", family="search", elapsed_s=.5)
        for family, fields in (("procedure", {}), ("rule", {"elapsed_s": -1}),
                               ("recall", {"elapsed_s": "1"}), ("record", {"elapsed_s": False})):
            incidents.emit(self.store, "use", family=family, **fields)
            with self.subTest(family=family):
                timing = self.run_cli()["read_timing"]
                self.assertEqual(timing["by_family"][family]["timed"], 0)
                self.assertEqual((timing["elapsed_s"], timing["observed_s"]), ("UNKNOWN", .5))
                self.assertEqual(timing["by_family"]["search"]["elapsed_s"], .5)

    def test_read_timing_scopes_and_deduplication(self):
        for ident, request in (("one", "r"), ("one", "r"), ("two", "r"), ("other", "s")):
            incidents.emit(self.store, "use", family="search", request_id=request, event_id=ident, elapsed_s=1)
        self.assertEqual(self.run_cli("--request-id", "r")["read_timing"]["elapsed_s"], 2)
        self.assertEqual(self.run_cli("--request-id", "missing")["read_timing"]["elapsed_s"], "UNKNOWN")
        incidents.emit(self.store, "use", family="search", event_id="two", request_id="r", elapsed_s=5)
        report = self.run_cli("--request-id", "r")
        self.assertEqual(report["conflicts"], ["two"])
        self.assertEqual(report["read_timing"]["observed_s"], 1)

    def test_malformed_frame_surfaces_coverage_without_raw_content(self):
        incidents.emit(self.store, "submission", request_id="r1", goal_id="g1")
        with self.log.open("a", encoding="utf-8") as stream:
            stream.write("ENGSK-INCIDENT v1 {bad\n")
        result = self.run_cli("--request-id", "r1")
        self.assertIn("incident log diagnostics", result["missing_coverage"])
        self.assertEqual(result["conflicts"], [])
        self.assertNotIn("{bad", json.dumps(result))

    def test_goal_filter_excludes_request_event_with_explicit_other_goal(self):
        incidents.emit(self.store, "operation", request_id="r1", goal_id="g-other", status="FAILED")
        incidents.emit(self.store, "operation", request_id="r1", status="FAILED")
        self.store.snapshot = lambda: {"attempts": {}, "decision_goals": {
            "g1": {"goal_id": "g1", "session": "session-a", "request_refs": [{"request_id": "r1"}]}}}
        result = self.run_cli("--goal-id", "g1")
        self.assertEqual(result["operations"]["attempts"], 1)

    def test_alias_token_counts_are_session_scoped_and_total_requires_all_attempts(self):
        attempts = {
            "a": {"request_id": "r1", "session": "session-a", "task": "t", "billing": "b",
                  "status": "VERIFIED", "reservation": 0, "charge": 0,
                  "usage": {"input_tokens": 10, "prompt_tokens": 99, "output_tokens": 4,
                            "completion_tokens": 99, "total_tokens": 14}},
            "b": {"request_id": "r1", "session": "session-a", "task": "t", "billing": "b",
                  "status": "VERIFIED", "reservation": 0, "charge": 0,
                  "usage": {"prompt_tokens": 2, "completion_tokens": 3}},
            "other": {"request_id": "r1", "session": "session-b", "task": "t", "billing": "b",
                      "status": "VERIFIED", "reservation": 0, "charge": 0,
                      "usage": {"input_tokens": 100, "output_tokens": 100, "total_tokens": 200}},
        }
        self.store.snapshot = lambda: {"attempts": attempts, "decision_goals": {}}
        result = self.run_cli("--request-id", "r1")
        self.assertEqual(result["dispatch_usage"]["actual_tokens"], {"input_tokens": 12, "output_tokens": 7})
        self.assertEqual(result["dispatch_usage"]["token_coverage"], "complete")

    def test_missing_token_input_or_output_makes_totals_unknown(self):
        attempts = [
            {"usage": {"input_tokens": 1, "output_tokens": 2}},
            {"usage": {"input_tokens": 3}},
        ]
        self.assertEqual(workflow_usage._actual_tokens(attempts), "UNKNOWN")
        self.assertEqual(workflow_usage._token_coverage(attempts), "incomplete")

    def test_timezone_less_times_are_ignored_and_non_scalar_ids_mark_gap(self):
        naive = {"event_id": "naive", "project": "project-a", "session": "session-a",
                 "kind": "operation", "captured_at": "2026-01-01T00:00:00"}
        malformed = {"event_id": "malformed", "project": "project-a", "session": "session-a",
                     "kind": "operation", "request_id": ["r1"], "captured_at": "2026-01-01T00:00:00+00:00"}
        with self.log.open("a", encoding="utf-8") as stream:
            for event in (naive, malformed):
                stream.write("ENGSK-INCIDENT v1 " + json.dumps(event) + " END\n")
        result = self.run_cli()
        self.assertEqual(result["observed_window"], "UNKNOWN")
        self.assertIn("incident log diagnostics", result["missing_coverage"])

    def test_short_write_reports_generic_gap_and_returns_without_raising(self):
        errors = []
        with patch("harness.incidents.os.write", return_value=1), \
                patch("sys.stderr.write", side_effect=errors.append):
            self.assertIsNone(incidents.emit(self.store, "submission", request_id="r1"))
        self.assertIn("incident capture gap: append failed", "".join(errors))
        self.assertNotIn("short write", "".join(errors))

    def test_scoped_context_keeps_event_ids_and_uses_job_revision(self):
        self.store.actor = "actor-a"
        event = {"event_id": "failure-a", "request_id": "r1", "goal_id": "g1",
                 "kind": "operation", "operation": "measure", "status": "FAILED",
                 "expected": "verified", "actual": "blocked", "retry_of": None}
        job = {"project": self.store.key, "actor": self.store.actor, "session": self.store.session,
               "revision": "procedure-r3", "operation": "measure",
               "request": {"conditions": {"load": "A", "stage": "fit"}},
               "evidence": {"required_evidence": [{"id": "drawing", "kind": "source",
                                                    "status": "PASS", "locator": "sheet 2"}]}}
        context = incidents.event_context(event, {"jobs": {"r1": job}}, self.store)
        self.assertEqual(context["event_id"], "failure-a")
        self.assertEqual(context["procedure_revision"], "procedure-r3")
        self.assertEqual(context["condition_fields"], ["load", "stage"])
        self.assertEqual(context["evidence"][0]["id"], "drawing")
        job["session"] = "other-session"
        context = incidents.event_context(event, {"jobs": {"r1": job}}, self.store)
        self.assertEqual(context["procedure_revision"], "UNKNOWN")
        self.assertEqual(context["condition_fields"], "UNKNOWN")

    def test_repeated_causes_preserve_distinct_ids_and_retry_links(self):
        self.store.actor = "actor-a"
        job = {"project": self.store.key, "actor": self.store.actor, "session": self.store.session,
               "revision": "procedure-r3"}
        rows = [
            {"event_id": "failure-a", "request_id": "r1", "operation": "measure", "stage_id": "fit",
             "input_digest": "abc", "failure_code": "source_missing", "status": "BLOCKED"},
            {"event_id": "failure-b", "request_id": "r1", "operation": "measure", "stage_id": "fit",
             "input_digest": "abc", "failure_code": "source_missing", "status": "BLOCKED", "retry_of": "failure-a"},
        ]
        grouped = workflow_usage._repeated_causes(rows, {"jobs": {"r1": job}}, self.store)
        self.assertEqual(grouped[0]["event_ids"], ["failure-a", "failure-b"])
        self.assertEqual(grouped[0]["retry_links"][1]["retry_of"], "failure-a")

    def test_identical_verified_checks_are_flagged_as_suspected_duplicates(self):
        self.store.actor = "actor-a"
        job = {"project": self.store.key, "actor": self.store.actor, "session": self.store.session,
               "revision": "procedure-r3"}
        rows = [{"event_id": ident, "request_id": "r1", "operation": "check", "stage_id": "fit",
                 "input_digest": "input-a", "output_digest": "output-a", "status": "VERIFIED"}
                for ident in ("check-a", "check-b")]
        found = workflow_usage._repeated_checks(rows, {"jobs": {"r1": job}}, self.store)
        self.assertEqual(found[0]["event_ids"], ["check-a", "check-b"])
        rows[1]["retry_of"] = "check-a"
        self.assertEqual(workflow_usage._repeated_checks(rows, {"jobs": {"r1": job}}, self.store), [])

    def test_explicit_completion_and_question_findings_need_recorded_evidence(self):
        rows = [
            {"event_id": "completion-a", "kind": "goal", "status": "COMPLETE", "remaining_count": 1},
            {"event_id": "question-a", "kind": "question", "explicit_answer_available": True},
            {"event_id": "question-b", "kind": "question"},
            {"event_id": "operation-a", "kind": "operation", "status": "VERIFIED",
             "expected": "pass", "actual": "blocked"},
        ]
        self.assertEqual([row["finding"] for row in workflow_usage._completion_findings(rows)],
                         ["premature completion", "unsupported completion"])
        self.assertEqual([row["event_id"] for row in workflow_usage._question_findings(rows)], ["question-a"])

    def test_resource_review_uses_existing_review_case_in_memory(self):
        self.store.actor = "actor-a"
        review_case = {
            "case": "fixture", "stage": "review", "owner": "operator", "decision": "use resource",
            "inputs": {"condition": True},
            "resources": [{"id": "evidence-check", "when": {"condition": True}, "severe": True,
                            "needed_detail": "drawing revision", "observed": "unused"}],
            "prior_decisions": [],
        }
        job = {"project": self.store.key, "actor": self.store.actor, "session": self.store.session,
               "request": {"input": {"review_case": review_case}}}
        result = workflow_usage._resource_reviews(
            [{"event_id": "event-a", "request_id": "r1"}], {"jobs": {"r1": job}}, self.store)
        self.assertEqual(result[0]["status"], "reviewed")
        self.assertEqual(result[0]["resources"][0]["finding"], "missed")

    def test_resource_review_does_not_read_another_actor_job(self):
        review_case = {"case": "fixture", "stage": "review", "owner": "operator", "decision": "use",
                       "inputs": {"condition": True},
                       "resources": [{"id": "check", "when": {"condition": True}, "severe": False,
                                      "needed_detail": "drawing", "observed": "on_time",
                                      "observed_detail": "drawing"}], "prior_decisions": []}
        job = {"project": self.store.key, "actor": "other-actor", "session": self.store.session,
               "request": {"input": {"review_case": review_case}}}
        result = workflow_usage._resource_reviews(
            [{"event_id": "event-a", "request_id": "r1"}], {"jobs": {"r1": job}}, self.store)
        self.assertEqual(result, [])

    def test_question_event_fields_are_accepted_by_append_api(self):
        event_id = incidents.emit(self.store, "question", request_id="r1",
                                  explicit_answer_available=True, evidence_event_id="evidence-a")
        rows, diagnostics = incidents.events(self.store)
        self.assertTrue(event_id)
        self.assertEqual(diagnostics, [])
        self.assertEqual(rows[0]["explicit_answer_available"], True)
        self.assertEqual(rows[0]["evidence_event_id"], "evidence-a")



    def test_retry_joins_only_the_same_failure_and_counts_once(self):
        for task, operation, status, scope in (
            ("drawing", "calibrate", "BLOCKED", dict(stage_id="scale")),
            ("library", "read", "FAILED", dict(work_revision="edition-2")),
            ("software", "regress", "INTERRUPTED", dict(goal_id="build", goal_revision=4))):
            with self.subTest(task=task):
                job = dict(request_id=task, operation=operation, **scope)
                failure = incidents.emit(self.store, "operation", status=status, elapsed_s=0, **job)
                incidents.emit(self.store, "operation", status="VERIFIED", retry_of=failure, elapsed_s=2, **job)
                result = self.run_cli("--request-id", task)
                self.assertEqual(result["operations"]["recoveries"], 1)
                self.assertEqual(result["operations"]["elapsed_s"], 2)
                self.assertEqual(result["diagnostic_coverage"]["interventions"], "UNKNOWN")
                incidents.emit(self.store, "operation", status="VERIFIED", retry_of=failure, **job)
                again = self.run_cli("--request-id", task)
                self.assertEqual(again["operations"]["recoveries"], 1)
                self.assertIn("retry origin", again["missing_coverage"])

    def test_unrelated_failed_sources_do_not_support_recovery(self):
        for task, origin, change in (
                ("save", dict(operation="publish"), dict(request_id="other")),
                ("survey", dict(operation="read", stage_id="survey"), dict(stage_id="control")),
                ("sizing", dict(operation="calculate", goal_revision=1), dict(goal_revision=2)),
                ("import", dict(operation="parse", work_revision="A"), dict(work_revision="B")),
                ("scope", dict(operation="inspect", target="left"), dict(target="right")),
                ("owner", dict(operation="record", caller="direct"), dict(caller="managed")),
                ("build", dict(operation="compile"), dict(operation="run"))):
            with self.subTest(task=task):
                job = dict(origin, request_id=task)
                failure = incidents.emit(self.store, "operation", status="FAILED", **job)
                bad = incidents.emit(self.store, "operation", status="VERIFIED", retry_of=failure, **dict(job, **change))
                result = self.run_cli()
                self.assertEqual(result["operations"]["recoveries"], 0)
                self.assertIn(bad, result["operations"]["invalid_retry_events"])
                self.assertIn("retry origin", result["missing_coverage"])

    def test_attempt_cost_and_missing_or_disputed_intervals(self):
        for key, times, expected in (("prepare", [0], 0), ("render", [1.5, 1.5], 1.5),
                                     ("test", [4], 4), ("import", [1, 3], "UNKNOWN"),
                                     ("write", [None], "UNKNOWN"), ("route", [-1], "UNKNOWN")):
            with self.subTest(task=key):
                for value in times:
                    incidents.emit(self.store, "operation", request_id=key, attempt_id="x",
                                   status="VERIFIED", elapsed_s=value, caller="direct")
                result = self.run_cli("--request-id", key)
                self.assertEqual(result["operations"]["elapsed_s"], expected)
                self.assertEqual(result["operations"]["observed_s"], expected)
                self.assertEqual(result["operations"]["attempts"], 1)
                self.assertEqual(result["operations"]["transitions"], len(times))
                self.assertEqual(result["operations"]["by_caller"], {"direct": len(times)})

    def test_partial_route_values_give_no_total(self):
        for request, times, total, observed in (
            ("all", [20] * 10, 200, 200), ("part", [20] * 4 + [None] * 6, "UNKNOWN", 80), ("zero", [0], 0, 0),
            ("none", [None, None], "UNKNOWN", "UNKNOWN"),
        ):
            with self.subTest(request=request):
                for value in times:
                    fields = {} if value is None else dict(duration_ms=value, response_bytes=value)
                    incidents.emit(self.store, "route", request_id=request, outcome="routed", **fields)
                result = self.run_cli("--request-id", request)
                known = len(times) - times.count(None)
                self.assertEqual(result["routes"], dict(
                    count=len(times), outcomes={"routed": len(times)}, duration_ms=total, observed_ms=observed, timed=known,
                    response_bytes=total, observed_bytes=observed, sized=known))
                for name in ("route timing", "route response size"):
                    self.assertEqual(name in result["missing_coverage"], known < len(times))
                self.assertNotIn("route events", result["missing_coverage"])
        self.assertEqual(result["interactions"]["signal_languages"], ["en", "fr"])

    def test_conflicting_entries_in_another_scope_do_not_suppress_local_evidence(self):
        for i, (project, session) in enumerate([("other", "session-a"), ("project-a", "other"),
                                                ("foreign", "foreign")]):
            ident = f"result-{i}"
            incidents.emit(self.store, "operation", event_id=ident, request_id=ident, elapsed_s=2)
            other = SimpleNamespace(project=self.root, key=project, session=session)
            for value in (8, 9):
                incidents.emit(other, "operation", event_id=ident, request_id=ident, elapsed_s=value)
            result = self.run_cli("--request-id", ident)
            self.assertEqual(result["conflicts"], [])
            self.assertEqual(result["operations"]["elapsed_s"], 2)

    def test_other_project_with_same_request_and_event_does_not_change_cost(self):
        incidents.emit(self.store, "operation", event_id="read:1", request_id="catalog", elapsed_s=2)
        self.store.key = "other"
        incidents.emit(self.store, "operation", event_id="read:1", request_id="catalog", elapsed_s=90)
        self.store.key = "project-a"
        self.assertEqual(self.run_cli()["operations"]["elapsed_s"], 2)
        incidents.emit(self.store, "operation", event_id="read:1", request_id="catalog", elapsed_s=3)
        self.assertEqual(self.run_cli()["conflicts"], ["read:1"])
        self.assertEqual(self.run_cli()["operations"]["elapsed_s"], "UNKNOWN")


class ProposalTests(test_reported_work.Reported):
    """Repeated work of the records and tasks gives proposals. No proposal starts anything."""
    PRINT = [dict(run="export --unit mm"), dict(run="slice part.stl")]

    def usage(self, *options):
        before = self.journal.read_bytes()
        reply = self.cli("workflow-usage", *options)
        self.assertEqual(self.journal.read_bytes(), before)
        return reply

    def proposals(self, *options):
        return self.usage(*options)["proposals"]

    def test_equal_steps_give_a_script_or_a_procedure(self):
        for number, name in enumerate(("Bracket", "Hinge", "Knob")):
            self.record(id=f"p{number}", object=name, steps=self.PRINT)
        for number, step in enumerate(("Open the drawing.", "open the drawing.")):
            self.record(id=f"h{number}", object="Hinge check", steps=[step.capitalize(), dict(run="slice part.stl")])
        script, procedure = self.proposals()
        self.assertEqual((script["kind"], script["count"], script["tasks"], script["against"], script["decided"], script["authority"]),
                         ("script", 3, ["reported:p0", "reported:p1", "reported:p2"], [], None, "NONE"))
        self.assertIn("1. export --unit mm; 2. slice part.stl", script["text"])
        self.assertEqual((procedure["kind"], procedure["count"]), ("procedure", 2))

    def test_other_steps_and_one_occurrence_give_nothing(self):
        self.record(id="a", object="A", steps=self.PRINT, failures=[dict(cause="cold bed"), dict(cause="cold bed")])
        self.record(id="b", object="B", steps=self.PRINT[::-1])
        self.record(id="c", object="C", steps=[dict(run="export --unit MM"), dict(run="slice part.stl")])
        reply = self.record(id="d", object="D", steps=[*self.PRINT, 7])
        self.assertEqual([row["field"] for row in reply["missing"] if row["field"].startswith("steps")], ["steps[2]"])
        self.record(id="a", result="a second revision")
        self.assertEqual(self.proposals(), [])

    def test_a_repeated_cause_gives_a_rule_with_each_correction(self):
        self.record(id="a", object="Vase", failures=[dict(cause="The exporter uses inches.", correction="set mm")])
        self.record(id="b", object="Gear", failures=[dict(cause="the exporter uses inches", correction="scale by 25.4")])
        rule, = self.proposals()
        self.assertEqual((rule["kind"], rule["count"]), ("rule", 2))
        for text in ("The exporter uses inches", "set mm", "scale by 25.4"):
            self.assertIn(text, rule["text"])
        self.assertIn("different corrections", rule["against"][0])
        self.record(id="c", object="Cup", replaces="a", failures=[dict(cause="the exporter uses inches", correction="set mm")])
        again, = self.proposals()
        self.assertEqual((again["id"], again["count"]), (rule["id"], 3))
        self.assertIn("reported:a is replaced by reported:c", again["against"])
        self.assertEqual(self.proposals("--request-id", "reported:b"), [again])
        self.assertEqual(self.proposals("--request-id", "reported:none"), [])

    def test_a_record_without_the_launchers_method_cannot_confirm_its_cause(self):
        self.add("run-1", "FAILED", "the exporter uses inches")
        self.write(self.state)
        self.record(id="b", object="Gear", failures=[dict(cause="The exporter uses inches")])
        self.assertEqual(self.proposals(), [])

    def test_an_answered_proposal_gives_the_decision_and_stands_last(self):
        for number in range(3):
            self.record(id=f"p{number}", object="P", steps=self.PRINT)
        for number in range(2):
            self.record(id=f"q{number}", object="Q", steps=["measure"])
        first = self.proposals()[0]
        self.record(id="proposal-" + first["id"], decisions=["later", dict(decision="write no script", reason="two printers")])
        other, answered = self.proposals()
        self.assertEqual((answered["id"], answered["decided"]["decision"], answered["decided"]["reason"]),
                         (first["id"], "write no script", "two printers"))
        self.assertIsNone(other["decided"])

    def test_a_private_text_stays_out_and_is_counted(self):
        for number in range(2):
            self.record(id=f"s{number}", object="S", steps=[dict(run="cat /Users/someone/key")],
                        failures=[dict(cause="the file /Users/someone/key is absent")])
        reply = self.usage()
        self.assertEqual((reply["proposals"], reply["proposals_withheld"]), ([], 2))
        self.assertNotIn("someone", json.dumps(reply))


if __name__ == "__main__":
    unittest.main()


class SharedOwnerCoverage(unittest.TestCase):
    def test_revision_and_host_attribution(self):
        for i, changed in enumerate(({"first": 2, "second": 1}, {"first": 1}, {"first": 1, "second": 1, "third": 3})):
            with self.subTest(case=i):
                fixture = WorkflowUsageTests()
                fixture.setUp()
                self.addCleanup(fixture.doCleanups)
                job = dict(request_id="r", operation=("measure", "read", "write")[i],
                           goal_revisions={"first": 1, "second": 1}, attempt_id="same", elapsed_s=1)
                origin = incidents.emit(fixture.store, "operation", status="FAILED", **job)
                bad = incidents.emit(fixture.store, "operation", status="VERIFIED", retry_of=origin,
                                     **dict(job, goal_revisions=changed))
                first = fixture.run_cli()["operations"]
                self.assertEqual(first["recoveries"], 0)
                self.assertEqual(first["invalid_retry_events"], [bad])
                self.assertEqual(first["without_host_request"], [origin, bad])
                self.assertEqual(first["elapsed_s"], 2)
                self.assertEqual(first["failures_without_direct_recovery"], [origin])
                incidents.emit(fixture.store, "submission", request_id="r")
                incidents.emit(fixture.store, "operation", status="VERIFIED", retry_of=origin,
                               **dict(job, goal_revisions={"second": 1, "first": 1}, attempt_id="retry"))
                result = fixture.run_cli()["operations"]
                self.assertEqual(result["recoveries"], 1)
                self.assertEqual(result["failures_without_direct_recovery"], [])
                self.assertEqual(result["without_host_request"], [])


class GoalAccountingIntegration(unittest.TestCase):
    def setUp(self):
        from harness import capture
        import test_goal_execution
        self.fixture = test_goal_execution.GoalExecutionTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.store = self.fixture.store
        capture.turn_on(self.store)

    def test_confirmed_result_mismatch_and_scoped_read(self):
        from harness import operations
        for request, expected in (("first", 2), ("second", 9), ("third", 2)):
            ref, _ = self.fixture.request_ref(request)
            self.fixture.goal("goal-" + request, [ref], expected=expected)
            operations.continue_goal(self.store, request)
            report = workflow_usage.report(self.store, self.store.snapshot(), goal_id="goal-" + request)
            goal = report["goal_accounting"]["goals"][0]
            self.assertEqual(goal.get("verified"), True if expected == 2 else None, goal)
            self.assertEqual(goal["checks_expected"], 2)
            self.assertEqual(goal["checks_passed"], 2 if expected == 2 else 1)
        result = workflow_usage.report(self.store, self.store.snapshot())["goal_accounting"]["comparison"]
        self.assertEqual((result["verified_goals"], result["eligible_goals"]), (2, 3))
        self.assertIsNone(result["success_rate"])


class ProviderAccountingIntegration(unittest.TestCase):
    def test_wait_and_ownership_survive_replay_and_provider_errors(self):
        from harness import dispatch, operations, providers
        import test_harness
        work = test_harness.Work()
        self.addCleanup(work.doCleanups)
        work.setUp()
        model, _ = work.provider()
        valid = dict(actual_model=model["name"], result="done", billing=model["billing"], charge=1)
        responses = [valid, dict(valid, charge=0), dict(valid, charge=None),
                     TimeoutError(), dict(valid, billing="invalid"), {}]
        with patch.object(operations, "operation_goal_fields", return_value={"goal_id": "g", "goal_revision": 2}), \
                patch.object(providers, "invoke", side_effect=responses) as invoke:
            for index in range(len(responses)):
                if index > 3:
                    test_harness.control(work.store, "/eng_sk_models enable one")
                request = work.request(f"trial-{index}")
                result = dispatch.dispatch(work.store, request, notify=lambda _: None)
                self.assertEqual(result["status"], "RESULT" if index < 3 else "UNKNOWN")
                if index == 0:
                    self.assertEqual(result, dispatch.dispatch(work.store, request, notify=lambda _: None))
        self.assertEqual(invoke.call_count, len(responses))
        attempts = work.store.snapshot()["attempts"]
        self.assertEqual(len(attempts), len(responses))
        for row in attempts.values():
            self.assertEqual((row["goal_id"], row["goal_revision"]), ("g", 2))
            self.assertGreaterEqual(row["provider_wait_s"], 0)
            self.assertLessEqual(row["provider_wait_s"], row["elapsed_s"])
