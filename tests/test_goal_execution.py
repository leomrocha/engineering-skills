"""Regression tests for exact multi-goal request execution boundaries."""

import json
import unittest
from unittest.mock import patch

from harness import operations, registry
from harness.state import Store, digest
import test_functional_guards as guard_fixtures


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


class LevelTests(unittest.TestCase):
    """Each level of the owner at the boundary of one request."""

    def setUp(self):
        self.case = GoalExecutionTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.store, self.tools, self.project = self.case.store, self.case.tools, self.case.project

    def job(self, ident):
        return self.store.snapshot()["jobs"][ident]

    def prefer(self, event_id, level, store=None, **scope):
        return operations.record_conflict_decision(store or self.store, dict(
            event_id=event_id, action="preference", preference=level, scope=scope))

    def revise(self, goal_id, ref, **changes):
        """The owner records a new revision of a goal."""
        return self.case.goal(goal_id, [ref], **changes)

    def test_each_goal_level_gives_one_reply_with_the_level_and_who_set_it(self):
        for number, (level, status, stored, calls) in enumerate((
                ("stop", "BLOCKED", "PENDING", 0), ("ask", "BLOCKED", "PENDING", 0),
                ("draft", "INTERRUPTED", "INTERRUPTED", 1), ("through_stage", "VERIFIED", "VERIFIED", 1),
                ("inherit", "VERIFIED", "VERIFIED", 1), ("to_goal", "VERIFIED", "VERIFIED", 1))):
            with self.subTest(level=level):
                ident = f"level-{number}"
                ref, _ = self.case.request_ref(ident, value=number + 2)
                self.case.goal(f"G{number}", [ref], preference=level)
                with patch.object(registry, "invoke", wraps=registry.invoke) as worker:
                    reply = operations.continue_goal(self.store, ident)
                self.assertEqual((worker.call_count, reply["status"], self.job(ident)["status"]), (calls, status, stored))
                by = dict(by="default") if level == "inherit" else dict(by="user", reference=f"operator:G{number}")
                self.assertEqual((reply["level"], reply["level_set_by"]), (
                    "through_stage" if level == "inherit" else level, dict(by, goal_id=f"G{number}")))
                if status == "BLOCKED":
                    self.assertEqual((reply["goal_ids"], reply["blockers"][0]["goal_id"], reply["blockers"][0]["level"]),
                                     ([f"G{number}"], f"G{number}", level))
                    self.assertIn(f"G{number}: the owner ", reply["gap"])

    def test_a_draft_keeps_the_value_and_publishes_nothing_until_the_level_changes(self):
        write = self.tools.prepare_write("draft-write", "draft.json")
        request = write["request"]
        ref = dict(request_id="draft-write", path="draft-write.json", operation="measure", input_digest=digest(request["input"]),
                   request_digest=digest(request), stage_id=write["stage_ref"]["stage_id"])
        revisions = write["stage_ref"]["route_revision"], write["stage_ref"]["artifact_revision"]
        self.revise("G", ref, preference="draft", revisions=revisions)
        with patch.object(registry, "invoke", wraps=registry.invoke) as worker:
            held = operations.continue_goal(self.store, "draft-write")
            self.assertEqual((held["status"], held["technical_status"], held["result"]), ("INTERRUPTED", "VERIFIED", {"result": 2}))
            self.assertIn("The level draft keeps this result as a draft.", held["gap"])
            self.assertEqual([path.name for path in self.project.iterdir() if "draft.json" in path.name or "pending" in path.name], [])
            self.assertEqual(self.store.snapshot()["stage_results"], {})
            again = operations.continue_goal(self.store, "draft-write")
            self.assertEqual((again["status"], again["gap"]), (held["status"], held["gap"]))
            self.revise("G", ref, preference="through_stage", revisions=revisions)
            done = operations.continue_goal(self.store, "draft-write")
            worker.assert_called_once()
        self.assertEqual((done["status"], json.loads((self.project / "draft.json").read_text())), ("VERIFIED", {"result": 2}))
        self.assertEqual([done.get(name) for name in ("gap", "technical_status", "level_hold")], [None] * 3)
        self.assertEqual(len(self.store.snapshot()["stage_results"]), 1)

    def test_a_reserved_field_shows_its_value_and_waits_for_the_owner(self):
        for level in ("inherit", "to_goal"):
            with self.subTest(level=level):
                ident = "field-" + level
                ref, _ = self.case.request_ref(ident, value=3 if level == "inherit" else 4)
                self.revise(level, ref, preference=level, exceptions=[dict(field="result", preference="ask")])
                with patch.object(registry, "invoke", wraps=registry.invoke) as worker:
                    held = operations.continue_goal(self.store, ident)
                    self.assertEqual((held["status"], held["result"]), ("INTERRUPTED", {"result": 2}))
                    hold, = held["level_hold"]
                    self.assertEqual((hold["field"], hold["value"], hold["level"], hold["goal_id"]), ("result", 2, "ask", level))
                    self.assertIn("The owner reserved the field result for a decision. The result gives 2.", held["gap"])
                    self.assertEqual(self.store.snapshot()["decision_goals"][level]["status"], "ACTIVE")
                    self.revise(level, ref, preference=level)
                    done = operations.continue_goal(self.store, ident, resume=True)
                    worker.assert_called_once()
                self.assertEqual((done["status"], self.job(ident)["status"]), ("VERIFIED", "VERIFIED"))

    def test_a_reserved_field_that_the_result_does_not_give_holds_nothing(self):
        ref, _ = self.case.request_ref("other-field")
        self.revise("G", ref, preference="inherit", exceptions=[dict(field="mass", preference="ask")])
        reply = operations.continue_goal(self.store, "other-field")
        self.assertEqual((reply["status"], reply.get("level_hold")), ("VERIFIED", None))

    def test_a_reserved_field_also_holds_a_reused_receipt(self):
        self.tools.conversion("source")
        self.assertEqual(operations.continue_goal(self.store, "source")["status"], "VERIFIED")
        self.tools.conversion("reader")
        self.prefer("hold", "ask", request_id="reader", field="result")
        reply = operations.continue_goal(self.store, "reader")
        self.assertEqual((reply["status"], reply["level_hold"][0]["value"], self.job("source")["status"]), ("INTERRUPTED", 2, "VERIFIED"))

    def test_an_owner_preference_applies_to_a_request_that_no_goal_names(self):
        self.tools.conversion("alone")
        self.prefer("hold", "ask", request_id="alone")
        with patch.object(registry, "invoke") as worker:
            reply = operations.continue_goal(self.store, "alone")
            direct = self.tools.mcp("eng_sk_execute", "alone")["result"]
        worker.assert_not_called()
        self.assertEqual((reply["status"], reply["level"], reply["level_set_by"], reply["blockers"][0]["goal_id"]),
                         ("BLOCKED", "ask", dict(by="user", reference="hold"), None))
        self.assertEqual(reply["gap"], "the request waits: the owner reserved this item for a decision")
        self.assertEqual((direct["isError"], direct["structuredContent"]["level"], self.job("alone")["status"]), (True, "ask", "PENDING"))
        record, = self.store.snapshot()["decision_records"].values()  # two equal decisions give one record
        self.assertEqual([record[key] for key in ("request_id", "goal_id", "action", "choice", "level", "level_set_by", "reason")],
                         ["alone", None, "ask", "wait", "ask", dict(by="user", reference="hold"),
                          "the owner reserved this item for a decision"])
        self.prefer("release", "to_goal", request_id="alone")
        reply = operations.continue_goal(self.store, "alone")
        self.assertEqual((reply["status"], reply["level"]), ("VERIFIED", "to_goal"))

    def test_a_draft_without_a_goal_is_a_result_with_an_open_point_and_a_record(self):
        from harness import cli

        self.tools.conversion("draft-alone")
        self.prefer("draft", "draft", request_id="draft-alone")
        reply = operations.continue_goal(self.store, "draft-alone")
        self.assertEqual((reply["status"], reply["technical_status"], reply["result"], cli.exit_code("execute", reply)),
                         ("INTERRUPTED", "VERIFIED", {"result": 2}, 0))
        direct = self.tools.mcp("eng_sk_execute", "draft-alone")["result"]
        self.assertFalse(direct["isError"])
        compact = operations.compact_job(reply)
        self.assertEqual(compact["technical_status"], "VERIFIED")
        self.assertIn("The level draft keeps this result as a draft.", " ".join(compact["missing_evidence"]))
        record, = self.store.snapshot()["decision_records"].values()
        self.assertEqual((record["level"], record["reason"]), ("draft", reply["gap"]))

    def test_a_request_without_a_record_names_the_default_level(self):
        self.tools.conversion("plain")
        reply = operations.continue_goal(self.store, "plain")
        self.assertEqual((reply["status"], reply["level"], reply["level_set_by"]), ("VERIFIED", "through_stage", dict(by="default")))
        self.assertNotIn("open_points", reply)

    def test_the_default_level_shows_what_the_result_misses(self):
        self.tools.conversion("open")
        output = dict(result=2, flags=dict(result="PASS", information="INCOMPLETE", validity=[], missing=[
            dict(field="revision of the drawing", affects="the length")]))
        with patch.object(registry, "invoke", return_value=output):
            reply = operations.continue_goal(self.store, "open")
        self.assertEqual((reply["status"], reply["level"]), ("VERIFIED", "through_stage"))
        self.assertEqual([row["text"] for row in reply["open_points"]], ["revision of the drawing (affects the length)"])

    def test_a_more_specific_exception_releases_one_object_of_a_goal_with_ask(self):
        ref, _ = self.case.request_ref("window-job")
        self.case.goal("G", [ref], preference="ask", exceptions=[dict(object_id="window", preference="to_goal")])

        def permission(**scope):
            return operations.decision_goal_eligibility(self.store, self.store.snapshot(), "G", **scope)

        self.assertEqual((permission(object_id="window")["eligible"], permission(object_id="window")["level"]), (True, "to_goal"))
        self.assertFalse(permission(object_id="door")["eligible"])
        event = self.prefer("window-hold", "ask", object_id="window")
        held = permission(object_id="window")
        self.assertEqual((held["eligible"], held["level_set_by"]), (False, dict(by="user", reference=event["record"]["event_id"])))

    def test_through_stage_without_an_endpoint_ends_at_the_request_and_gives_a_notice(self):
        ref, _ = self.case.request_ref("no-endpoint")
        text = "names no endpoint_stage_id. The level through_stage ends at the stage of each request."
        stored = self.case.goal("G", [ref], preference="through_stage", exceptions=[
            dict(request_id="no-endpoint", preference="through_stage")])
        self.assertEqual(stored["notices"], [f"the goal G {text}", f"the exception 1 of the goal G {text}"])
        self.assertNotIn("notices", self.store.snapshot()["decision_goals"]["G"])
        event = self.prefer("limit", "through_stage", request_id="no-endpoint")
        self.assertEqual(event["notices"], [f"the record limit {text}"])
        self.assertEqual(operations.continue_goal(self.store, "no-endpoint")["status"], "VERIFIED")
        named = operations.record_conflict_decision(self.store, dict(
            event_id="named", action="preference", preference="through_stage", endpoint_stage_id="cut", scope=dict(request_id="r")))
        self.assertNotIn("notices", named)

    def test_a_preference_of_one_session_stays_beside_the_preference_of_another(self):
        other = Store(self.project, "other")
        self.prefer("one", "ask", object_id="door")
        self.prefer("two", "to_goal", store=other, object_id="door")
        found = [operations.decision_preference(store, store.snapshot(), object_id="door")["preference"] for store in (self.store, other)]
        self.assertEqual(found, ["ask", "to_goal"])

    def test_a_preference_under_the_key_of_an_earlier_version_is_read_and_replaced(self):
        scope = dict(object_id="door")
        with self.store.transaction() as state:
            state["decision_preferences"][digest(scope)] = dict(
                scope=scope, preference="ask", actor=self.store.actor, session=self.store.session, event_id="old", revision=1,
                endpoint_stage_id=None)
        self.assertEqual(operations.decision_preference(self.store, self.store.snapshot(), object_id="door")["event_id"], "old")
        self.prefer("new", "to_goal", object_id="door")
        rows = self.store.snapshot()["decision_preferences"]
        self.assertEqual([row["event_id"] for row in rows.values()], ["new"])

    def test_a_second_goal_does_not_remove_the_reservation_of_the_first_one(self):
        ref, request = self.case.request_ref("shared-conflict")
        comparison = dict(conflict=True, fingerprint="a" * 64, differing_fields=["result.x"], alternatives=[
            dict(outcome_digest=key * 64, outcome={"status": "VERIFIED", "result": {"x": number}},
                 sources=[dict(id=f"receipt-{number}", digest="c" * 64)]) for number, key in enumerate("bd")])
        job = dict(self.job("shared-conflict"))
        for level, endpoint in (("ask", "ask"), ("stop", "stop")):
            self.case.goal("A", [ref], exceptions=[dict(field="result.x", preference=level)])
            for goals in (["A"], ["A", "B"]):
                if "B" in goals:
                    self.case.goal("B", [ref])
                found = operations.conflict_projection(self.store, self.store.snapshot(), job, comparison)
                self.assertEqual((found["goal_ids"], found["decision_required"], found["permitted_endpoint"], found["selected"]),
                                 (goals, True, endpoint, None))
            with self.store.transaction() as state:
                del state["decision_goals"]["B"]

    def test_a_waiting_result_of_an_earlier_version_stays_readable_and_can_finish(self):
        old = dict(request_id="old", operation="convert", status="PROVISIONAL", technical_status="VERIFIED", result={"result": 2},
                   provisional_dependencies=[dict(request_id="first", conflict_id="conflict-1")])
        shown = operations.expose_conflict_notice(old)
        self.assertEqual((shown["status"], shown["gap"]), (
            "INTERRUPTED", "The result uses the request first. The receipts of that request disagree, and the owner decision is open."))
        self.assertEqual(old["status"], "PROVISIONAL")
        self.tools.conversion("finish")
        with self.store.transaction() as state:
            state["jobs"]["finish"].update(status="PROVISIONAL", technical_status="VERIFIED", result={"result": 2},
                                           checks=["result"], output_digest=digest({"result": 2}), started=1.0)
        with patch.object(registry, "invoke") as worker:
            self.assertEqual(operations.continue_goal(self.store, "finish")["status"], "VERIFIED")
        worker.assert_not_called()


if __name__ == "__main__":
    unittest.main()
