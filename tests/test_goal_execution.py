"""Regression tests for exact multi-goal request execution boundaries."""

import json
import unittest
from unittest.mock import patch

from harness import operations, registry
from harness.state import digest
import test_phase1_guards as guard_fixtures


class GoalExecutionTests(unittest.TestCase):
    def setUp(self):
        self.tools = guard_fixtures.GuardTests()
        guard_fixtures.GuardTests.setUp(self.tools)
        self.addCleanup(self.tools.doCleanups)
        self.store = self.tools.store
        self.project = self.tools.project
        self.conditions = self.tools.conditions

    def request_ref(self, request_id, *, value=2, operation="fixture-conversion", stage_id=None):
        prepared = self.tools.conversion(request_id, input={"value": value})
        request = prepared["request"]
        path = request_id + ".json"
        (self.project / path).write_text(json.dumps(dict(request, operation=operation)), encoding="utf-8")
        ref = dict(request_id=request_id, path=path, operation=operation,
                   input_digest=digest(request["input"]), request_digest=digest(request))
        if stage_id is not None:
            ref["stage_id"] = stage_id
        return ref, request

    def goal(self, goal_id, refs, *, expected=2, preference="to_goal", exceptions=None,
             targets=None, checks=None, decision_choices=None, revisions=("route-1", "artifact-1")):
        targets = targets or [dict(id="target-" + ref["request_id"], request_id=ref["request_id"])
                              for ref in refs]
        checks = checks or [dict(id="check-" + ref["request_id"], request_id=ref["request_id"],
                                 check_id="result", kind="effect", expected=expected) for ref in refs]
        value = dict(goal_id=goal_id, project=self.store.key, route_revision=revisions[0],
                     artifact_revision=revisions[1], targets=targets,
                     completion_criterion="verify exact request results", completion_checks=checks,
                     permitted_operations=sorted({ref["operation"] for ref in refs}), request_refs=refs,
                     exceptions=exceptions or [], owner_instruction_ref="operator:" + goal_id,
                     preference=preference)
        if decision_choices is not None:
            value["decision_choices"] = decision_choices
        return operations.record_goal(self.store, value)

    def test_compatible_shared_request_runs_once_and_goals_check_separately(self):
        first, _ = self.request_ref("first")
        shared, _ = self.request_ref("shared")
        other, _ = self.request_ref("other")
        self.goal("A", [first, shared], expected=2)
        self.goal("B", [shared, other], expected=3)
        calls = []
        original = operations.run

        def observe(store, ident, **kwargs):
            calls.append(ident)
            return original(store, ident, **kwargs)

        with patch.object(operations, "run", side_effect=observe):
            direct = self.tools.mcp("eng_sk_execute", "shared")["result"]["structuredContent"]
            first_result = operations.continue_goal(self.store, "first")
            other_result = operations.continue_goal(self.store, "other")
        self.assertEqual(direct["status"], "VERIFIED")
        self.assertEqual(direct["goal_ids"], ["A", "B"])
        direct_checks = {row["goal_id"]: row["checks"][0]["status"]
                         for row in direct["shared_goal_summaries"]}
        self.assertEqual(direct_checks, {"A": "PASS", "B": "PENDING"})
        self.assertFalse(any(row["downstream_started"] for row in direct["shared_goal_summaries"]))
        self.assertEqual(calls.count("shared"), 1)
        self.assertEqual(first_result["goal_summary"]["status"], "complete")
        self.assertEqual(other_result["goal_summary"]["completion_checks"][0]["status"], "PENDING")
        state = self.store.snapshot()
        self.assertEqual(state["decision_goals"]["A"]["status"], "COMPLETED")
        self.assertEqual(state["decision_goals"]["B"]["status"], "ACTIVE")
        self.assertEqual(state["jobs"]["other"]["status"], "VERIFIED")

    def test_late_active_ask_goal_blocks_an_ordered_request_before_worker(self):
        first, _ = self.request_ref("late-first")
        shared, _ = self.request_ref("late-shared")
        self.goal("A", [first, shared])
        worker_calls = []
        original_run = operations.run
        original_invoke = registry.invoke

        def observe_run(store, ident, **kwargs):
            if ident == "late-shared" and "B" not in store.snapshot()["decision_goals"]:
                self.goal("B", [shared], exceptions=[dict(request_id="late-shared", preference="ask")])
            return original_run(store, ident, **kwargs)

        def observe_worker(*args, **kwargs):
            worker_calls.append(args[0].get("request", {}).get("request_id"))
            return original_invoke(*args, **kwargs)

        with patch.object(operations, "run", side_effect=observe_run), \
                patch.object(registry, "invoke", side_effect=observe_worker):
            result = operations.continue_goal(self.store, "late-first")
        self.assertEqual(len(worker_calls), 1)
        self.assertEqual(self.store.snapshot()["jobs"]["late-shared"]["status"], "PENDING")
        self.assertEqual(self.store.snapshot()["decision_goals"]["A"]["status"], "ACTIVE")
        self.assertTrue(any("owner decision" in row["reason"]
                            for row in result["goal_summary"]["blockers"]))

    def test_equal_scope_ask_exception_wins_independent_of_list_order(self):
        ref, request = self.request_ref("exception-order")
        observed = []
        for suffix, exceptions in (
                ("first", [dict(request_id="exception-order", preference="ask"),
                            dict(request_id="exception-order", preference="to_goal")]),
                ("last", [dict(request_id="exception-order", preference="to_goal"),
                           dict(request_id="exception-order", preference="ask")])):
            self.goal("order-" + suffix, [ref], exceptions=exceptions)
            state = self.store.snapshot()
            permission = operations.decision_goal_eligibility(
                self.store, state, "order-" + suffix, request_id=request["request_id"])
            observed.append(permission["eligible"])
            with self.store.transaction() as mutable:
                mutable["decision_goals"]["order-" + suffix]["status"] = "WITHDRAWN"
        self.assertEqual(observed, [False, False])

    def test_conflicting_current_preferences_choose_ask_independent_of_insertion_order(self):
        ref, _ = self.request_ref("preference-order")
        self.goal("preference-goal", [ref])
        outcomes = []
        for rows in ([
                dict(scope={"request_id": "preference-order", "goal_id": "preference-goal"},
                     preference="ask", session=self.store.session, event_id="z-ask"),
                dict(scope={"request_id": "preference-order", "goal_id": "preference-goal"},
                     preference="to_goal", session=self.store.session, event_id="a-go")], [
                dict(scope={"request_id": "preference-order", "goal_id": "preference-goal"},
                     preference="to_goal", session=self.store.session, event_id="a-go"),
                dict(scope={"request_id": "preference-order", "goal_id": "preference-goal"},
                     preference="ask", session=self.store.session, event_id="z-ask")]):
            with self.store.transaction() as state:
                state["decision_preferences"] = {row["event_id"]: row for row in rows}
            permission = operations.decision_goal_eligibility(
                self.store, self.store.snapshot(), "preference-goal", request_id="preference-order")
            outcomes.append(permission["eligible"])
        self.assertEqual(outcomes, [False, False])

    def test_mismatched_duplicate_request_reference_fails_when_goal_is_recorded(self):
        ref, _ = self.request_ref("duplicate")
        mismatched = dict(ref, input_digest="0" * 64)
        with self.assertRaisesRegex(ValueError, "duplicate goal request references disagree"):
            self.goal("duplicate-goal", [ref, mismatched])
        self.assertNotIn("duplicate-goal", self.store.snapshot()["decision_goals"])
        self.assertEqual(self.store.snapshot()["jobs"]["duplicate"]["status"], "PENDING")

    def test_missing_through_stage_endpoint_blocks_without_receipt_conflict(self):
        ref, request = self.request_ref("endpoint", stage_id="first")
        stage_ref = dict(project=self.store.key, route_id="missing-route", route_revision=1,
                         stage_id="first", artifact_revision="R1")
        request["stage_ref"] = stage_ref
        ref["request_digest"] = digest(request)
        with self.store.transaction() as state:
            state["jobs"]["endpoint"]["request"] = request
            state["jobs"]["endpoint"]["stage_ref"] = stage_ref
            state["jobs"]["endpoint"]["fingerprint"] = digest(request)
        self.goal("endpoint-goal", [ref], revisions=(1, "R1"),
                  exceptions=[dict(request_id="endpoint", preference="through_stage",
                                   endpoint_stage_id="not-in-route")])
        with patch.object(registry, "invoke") as worker:
            result = operations.continue_goal(self.store, "endpoint")
        worker.assert_not_called()
        self.assertEqual(self.store.snapshot()["jobs"]["endpoint"]["status"], "PENDING")
        self.assertTrue(result["goal_summary"]["blockers"])

    def test_preserved_artifact_blocks_another_goals_write(self):
        target = self.project / "configuration.json"
        target.write_bytes(b'{"before": true}')
        previous = digest(target.read_bytes())
        read_ref, _ = self.request_ref("preserve-read")
        self.goal("preserve-goal", [read_ref], targets=[dict(id="configuration", request_id="preserve-read",
                                                            artifact_path=target.name, output_digest=previous)])
        write = self.tools.prepare_write("replacement", target.name, previous)
        request = write["request"]
        ref = dict(request_id="replacement", path="replacement.json", operation="measure",
                   input_digest=digest(request["input"]), request_digest=digest(request),
                   stage_id=write["stage_ref"]["stage_id"])
        (self.project / ref["path"]).write_text(json.dumps(dict(request, operation="measure")), encoding="utf-8")
        self.goal("write-goal", [ref], revisions=(write["stage_ref"]["route_revision"],
                                                    write["stage_ref"]["artifact_revision"]))
        with patch.object(registry, "invoke") as worker:
            result = operations.continue_goal(self.store, "replacement")
        worker.assert_not_called()
        self.assertEqual(digest(target.read_bytes()), previous)
        self.assertEqual(self.store.snapshot()["jobs"]["replacement"]["status"], "PENDING")
        self.assertTrue(any("configuration.json" in row["reason"]
                            for row in result["goal_summary"]["blockers"]))

    def test_explicit_through_stage_limits_dependents_without_receipt_conflict(self):
        stages = [
            dict(id="first", prerequisites=[]),
            dict(id="through", prerequisites=["first"]),
            dict(id="independent", prerequisites=[]),
            dict(id="after", prerequisites=["through", "independent"]),
        ]
        route_key = digest(["route", 1])
        with self.store.transaction() as state:
            state["decision_routes"][route_key] = dict(route={"stages": stages})
        refs = []
        for stage_id in ("first", "through", "independent", "after"):
            request_id = "boundary-" + stage_id
            stage_ref = dict(project=self.store.key, route_id="route", route_revision=1,
                             stage_id=stage_id, artifact_revision="R1")
            request = dict(request_id=request_id, input={"value": 2}, conditions=self.conditions,
                           stage_ref=stage_ref)
            ref = dict(request_id=request_id, path=request_id + ".json", operation="fixture-conversion",
                       stage_id=stage_id, input_digest=digest(request["input"]),
                       request_digest=digest(request))
            (self.project / ref["path"]).write_text(json.dumps(dict(request, operation=ref["operation"])),
                                                     encoding="utf-8")
            with self.store.transaction() as state:
                state["jobs"][request_id] = dict(
                    request_id=request_id, operation=ref["operation"], status="PENDING",
                    session=self.store.session, actor=self.store.actor, project=self.store.key,
                    request=request, input_digest=ref["input_digest"], stage_ref=stage_ref,
                    fingerprint=digest(request), conditions=self.conditions)
            refs.append(ref)
        targets = [dict(id="target-after", stage_id="after"),
                   dict(id="target-independent", stage_id="independent")]
        self.goal("boundary-goal", refs, revisions=(1, "R1"), targets=targets,
                  checks=[dict(id="after-check", request_id="boundary-after", check_id="result",
                               kind="effect", expected=2)],
                  exceptions=[dict(stage_id="first", preference="through_stage",
                                   endpoint_stage_id="through")])
        calls = []

        def fake_run(store, ident, **kwargs):
            calls.append(ident)
            return dict(request_id=ident, status="VERIFIED")

        with patch.object(operations, "run", side_effect=fake_run):
            result = operations.continue_goal(self.store, "boundary-first")
        self.assertIn("boundary-through", calls)
        self.assertIn("boundary-independent", calls)
        self.assertNotIn("boundary-after", calls)
        self.assertTrue(any("exceeds through_stage endpoint through" in row["reason"]
                            for row in result["goal_summary"]["blockers"]))

    def test_exact_compatible_preserved_digest_allows_authorized_write(self):
        target = self.project / "configuration.json"
        target.write_bytes(b'{"before": true}')
        previous = digest(target.read_bytes())
        expected = digest({"result": 2})
        read_ref, _ = self.request_ref("compatible-read")
        self.goal("compatible-preserve", [read_ref],
                  targets=[dict(id="configuration", request_id="compatible-read",
                                artifact_path=target.name, output_digest=expected)])
        authority = self.tools.authorize_measure("compatible-write", target.name, previous, expected)
        write = self.tools.governed("compatible-write", authority, target.name,
                                    previous_digest=previous)
        request = write["request"]
        ref = dict(request_id="compatible-write", path="compatible-write.json", operation="measure",
                   input_digest=digest(request["input"]), request_digest=digest(request),
                   stage_id=write["stage_ref"]["stage_id"])
        (self.project / ref["path"]).write_text(json.dumps(dict(request, operation="measure")), encoding="utf-8")
        self.goal("compatible-write-goal", [ref],
                  revisions=(write["stage_ref"]["route_revision"],
                             write["stage_ref"]["artifact_revision"]))
        result = operations.continue_goal(self.store, "compatible-write")
        self.assertEqual(result["status"], "VERIFIED", result.get("goal_summary", {}).get("blockers"))
        self.assertEqual(target.read_bytes(), b'{"result":2}')
        self.assertEqual(self.store.snapshot()["decision_goals"]["compatible-preserve"]["status"], "ACTIVE")


if __name__ == "__main__":
    unittest.main()
