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

from harness import activities, cli, disclosure, goal_events, operations, registry, session_start
from harness.state import Store, digest
import test_harness
import test_stage_decisions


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
    def test_service_comparison_keeps_three_goals_through_question_and_plan_revision(self):
        prompt = ("Compare a modular monolith with microservices for orders, stock and billing. "
                  "Recommend a service architecture. Give an implementation plan.")
        temporary = self.project / "volatile.json"
        path = temporary.with_suffix(".advice")
        with patch.object(disclosure, "_runtime", return_value=temporary):
            text = self.hook(prompt)["hookSpecificOutput"]["additionalContext"]
            route = json.loads(text.split("Routing decision: ")[-1])
            goals = route["goal_routes"]
            self.assertEqual([row["activity"] for row in goals], ["comparison", "architecture_design", "planning"])
            self.assertEqual(len({row["goal_id"] for row in goals}), 3)
            self.assertEqual(route["work"]["authority"], "NONE")
            self.assertNotIn("execution", route["work"]["kinds"])
            original = path.read_bytes()
            before = json.loads(original)["tasks"][route["task_id"]]

            side = self.hook("What does atomic mean here?")["hookSpecificOutput"]["additionalContext"]
            self.assertIn("no new assignment", side)
            self.assertEqual(path.read_bytes(), original)

            text = self.hook("Revise only the implementation plan to include rollback checks.")[
                "hookSpecificOutput"]["additionalContext"]
            work = json.loads(text.split("Work instructions: ")[1].splitlines()[0])
            self.assertEqual((work["kinds"], work["authority"]), (["writing"], "NONE"))
            after = json.loads(path.read_bytes())["tasks"][route["task_id"]]
            self.assertEqual(after["goals"].keys(), before["goals"].keys())
            changed = [key for key, row in before["goals"].items() if after["goals"][key] != row]
            self.assertEqual(changed, [goals[2]["goal_id"]])

    def test_change_only_plan_preserves_siblings_and_rejects_stale_advice(self):
        temporary = self.project / "volatile.json"
        amendment = "Change only the implementation plan to include migration."
        with patch.object(disclosure, "_runtime", return_value=temporary):
            self.hook("Discuss the trade-offs of a modular monolith versus microservices, then propose an architecture for the service and a plan for implementation.")
            path = temporary.with_suffix(".advice")
            def task():
                row, = json.loads(path.read_bytes())["tasks"].values()
                return row

            before = task()
            original = path.read_bytes()
            self.hook(amendment, replay=True)
            self.assertEqual(original, path.read_bytes())
            self.hook(amendment, host_capabilities={"context_bytes": 100})
            self.assertEqual(original, path.read_bytes())
            text = self.hook(amendment)["hookSpecificOutput"]["additionalContext"]
            work = json.loads(text.split("Work instructions: ")[1].splitlines()[0])
            self.assertEqual(work["kinds"], ["writing"])
            self.assertEqual(work["authority"], "NONE")
            self.assertNotIn("edit", work["permissions"])
            after = task()
            self.assertEqual(after["parent_revision"], before["revision"])
            self.assertEqual(after["goals"].keys(), before["goals"].keys())
            changed, = [key for key, row in before["goals"].items() if after["goals"][key] != row]
            self.assertEqual(before["activities"][changed], "planning")
            self.assertIn(changed, text)
            self.assertEqual(len(after["goals"]), 3)
            self.assertNotIn("migration", path.read_text())
            stale = before["goals"][changed]
            with self.assertRaisesRegex(ValueError, "stale"):
                goal_events.check_advisory(self.store, self.store.snapshot(), path,
                                          dict(advisory_ref=stale, object_ref=stale["object_ref"]))
            self.hook(amendment)
            self.assertEqual(task(), after)

            self.hook("Review software architecture. Plan the structural load case for bâtiment A.")
            multiple = path.read_bytes()
            self.assertEqual(len(json.loads(multiple)["tasks"]), 2)
            text = self.hook("Revise only the plan to include rollback.")["hookSpecificOutput"]["additionalContext"]
            self.assertEqual(json.loads(text.split("Work instructions: ")[1].splitlines()[0])["plan_amendment"],
                             "UNLINKED")
            self.assertEqual(path.read_bytes(), multiple)

    def test_plan_wording_distinguishes_writing_from_separate_execution(self):
        for prompt in ("Revise only the plan to include rollback.",
                       "Modifie uniquement le plan de mise en œuvre pour inclure la migration."):
            with self.subTest(prompt=prompt):
                self.assertEqual(operations.request_work(prompt)["kinds"], ["writing"])
        mixed = operations.request_work("Change only the plan. Fix the parser.")
        self.assertEqual(mixed["kinds"], ["writing", "execution"])
        self.assertEqual(mixed["permissions"]["edit"]["requested"], ["Fix the parser"])
        self.assertEqual(operations.request_work("Change only the plan.py file.")["kinds"], ["execution"])

    def test_advisory_revision_and_original_utf8_spans_survive_reordering(self):
        temporary = self.project / "volatile.json"
        left = "Review software architecture"
        right = "Plan the structural load case for bâtiment A"

        def read(prompt):
            with patch.object(disclosure, "render", wraps=disclosure.render) as render:
                self.hook(prompt)
                return render.call_args.args[2]

        with patch.object(disclosure, "_runtime", return_value=temporary), \
                patch.object(disclosure, "live_prompt", return_value=True, create=True):
            first = read(f"{left}. {right}.")
            second_prompt = f"{right}. {left}."
            second = read(second_prompt)
            self.assertEqual(first["task_id"], second["task_id"])
            original = {row["request"]: row for row in first["goal_routes"]}
            for row in second["goal_routes"]:
                prior = original[row["request"]]
                self.assertEqual((row["goal_id"], row["revision"], row["object_ref"]),
                                 (prior["goal_id"], prior["revision"], prior["object_ref"]))
                self.assertEqual(row["parent_revision"], first["goal_revision"])
                span, = row["source_spans"]
                quoted = second_prompt.encode()[span["start_byte"]:span["end_byte"]]
                self.assertEqual(quoted.decode(), row["request"])
                self.assertEqual(span["digest"], digest(quoted))
            stale = goal_events.advisory_reference(original[left])
            revised = read(f"{left}. {right}. Do not edit the file.")
            assigned = revised["goal_routes"][0]
            current = goal_events.advisory_reference(assigned)
            self.assertEqual(assigned["goal_id"], stale["goal_id"])
            self.assertNotEqual(current["revision"], stale["revision"])
            spec = dict(self.specification("owner-implementation"), object_ref=current["object_ref"])
            with self.assertRaisesRegex(ValueError, "stale"):
                self.decision("goal", "stale-advice", goal=dict(spec, advisory_ref=stale),
                              owner_instruction_ref=spec["owner_instruction_ref"])
            with self.assertRaisesRegex(ValueError, "confirmed owner"):
                operations.record_goal(self.store, dict(spec, advisory_ref=current))
            self.decision("goal", "adopt-advice", goal=dict(spec, advisory_ref=current),
                          owner_instruction_ref=spec["owner_instruction_ref"])
            saved = self.store.snapshot()["decision_goals"][spec["goal_id"]]
            self.assertEqual(saved["advisory_ref"], current)
            self.assertNotIn(left, temporary.with_suffix(".advice").read_text())
            self.assertNotIn(right, temporary.with_suffix(".advice").read_text())
            self.decision("goal_advice_withdraw", "withdraw-advice", advisory_ref=current)
            repeated = read(f"{left}. {right}. Do not edit the file.")
            self.assertEqual([row["advisory_status"] for row in repeated["goal_routes"]], ["UNAVAILABLE", "CURRENT"])
            self.assertEqual(self.store.snapshot()["decision_goals"][spec["goal_id"]], saved)

    def test_live_advisory_metadata_is_scope_local_and_synthetic_input_cannot_replace_it(self):
        prompt = "Review software architecture. Check bearing clearance."
        alternate = "Discuss electrical design. Check the structural load case."

        def volatile_path(store, *, create=False):
            return self.project / f"volatile-{store.session}.json"

        with patch.object(disclosure, "_runtime", side_effect=volatile_path):
            with patch.object(disclosure, "render", wraps=disclosure.render) as render:
                self.hook(prompt)
                original = render.call_args.args[2]["goal_routes"][0]
            current = goal_events.advisory_reference(original)
            self.assertEqual(original["advisory_status"], "CURRENT")
            metadata = volatile_path(self.store).with_suffix(".advice")
            before = metadata.read_bytes()
            self.hook(f"{prompt} Do not edit the file.", simulation=True)
            self.assertEqual(metadata.read_bytes(), before)
            self.hook(alternate)
            with self.store.transaction() as state:
                state["generation"] += 1
            updated = json.loads(metadata.read_bytes())
            self.assertIn(current["task_id"], updated["tasks"])
            self.assertTrue(any(key != current["task_id"] for key in updated["tasks"]))
            self.assertNotIn(prompt, metadata.read_text())
            other = Store(self.project, session="other")
            spec = dict(self.specification("adopt"), advisory_ref=current, object_ref=current["object_ref"])
            with self.assertRaisesRegex(ValueError, "current advisory scope is unavailable"):
                operations.record_conflict_decision(other, dict(action="goal", event_id="cross-session", goal=spec,
                                                              owner_instruction_ref=spec["owner_instruction_ref"]))
            self.decision("goal", "same-session", goal=spec, owner_instruction_ref=spec["owner_instruction_ref"])
            self.assertEqual(self.store.snapshot()["decision_goals"]["adopt"]["advisory_ref"], current)
            cli.control(self.store, "/eng_sk_harness off")
            with self.assertRaisesRegex(ValueError, "advisory scope unavailable"):
                self.decision("goal", "after-owner-off", goal=dict(spec, goal_id="different-goal"),
                              owner_instruction_ref=spec["owner_instruction_ref"])

    def test_optional_evidence_uses_activity_strength_after_eligibility(self):
        goals = {"comparison": dict(activity="comparison", activity_projection={"strengths": {"comparison": 3}}),
                 "plan": dict(activity="planning", activity_projection={"strengths": {"planning": 3, "architecture_design": 1}})}
        entries = [dict(reference={"id": "comparison"}, goals={"comparison": {"eligibility": "ELIGIBLE"}}),
                   dict(reference={"id": "plan"}, goals={"plan": {"eligibility": "ELIGIBLE"}}),
                   dict(reference={"id": "unconfirmed"}, goals={"plan": {"eligibility": "CANDIDATE"}})]
        ordered, trace = activities.order_evidence(entries, goals)
        self.assertEqual([row["id"] for row in trace["unscored"]], ["comparison", "plan", "unconfirmed"])
        self.assertEqual([row["reference"]["id"] for row in ordered], ["plan", "comparison", "unconfirmed"])
        self.assertEqual([row["strength"] for row in trace["scored"]], [4, 3, None])
        self.assertEqual(ordered[0]["goals"], entries[1]["goals"])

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

    def test_goal_stop_matches_complete_identifier_with_space_unicode_and_punctuation(self):
        targets = ("beta:2", "task 7", "résumé", "case/run[3]", "A1", "x.y")
        siblings = ("beta", "task", "resume", "case/run", "x")
        for ident in (*targets, *siblings):
            operations.record_goal(self.store, self.specification(ident))
        for ident in targets:
            self.hook(f"Stop goal {ident}.")
            self.hook(f"Stop goal {ident}.")
        state = self.store.snapshot()
        self.assertEqual({ident for ident, row in state["decision_goals"].items() if row["status"] == "STOPPED"}, set(targets))
        self.assertEqual({ident for ident, row in state["decision_goals"].items() if row["status"] == "ACTIVE"}, set(siblings))
        self.assertEqual(len([row for row in state["goal_transitions"].values() if row["kind"] == "stopped"]), len(targets))

    def test_unknown_literal_goal_does_not_stop_similar_name(self):
        operations.record_goal(self.store, self.specification("task 7"))
        reply = self.hook("Stop goal task 70.")
        rendered = reply["hookSpecificOutput"]["additionalContext"]
        decision = json.loads(rendered.rsplit("Routing decision: ", 1)[1])
        self.assertEqual(decision["unavailable_goal_stops"], ["task 70"])
        self.assertEqual(self.store.snapshot()["decision_goals"]["task 7"]["status"], "ACTIVE")

    def test_literal_stop_delimits_punctuation_without_stopping_the_plain_id(self):
        for ident in ("trial", "trial!", "draft;next"):
            operations.record_goal(self.store, self.specification(ident))
        self.hook("`Stop goal trial.`")
        self.hook("Stop goal `trial!`.")
        self.hook("Stop goal `draft;next`.")
        goals = self.store.snapshot()["decision_goals"]
        self.assertEqual(goals["trial"]["status"], "ACTIVE")
        self.assertEqual(goals["trial!"]["status"], "STOPPED")
        self.assertEqual(goals["draft;next"]["status"], "STOPPED")

    def test_mixed_stop_uses_only_active_exact_backtick_targets(self):
        ids = ("trial", "trial!", "draft;next", "x and stop goal trial", "another!")
        for ident in ids:
            operations.record_goal(self.store, self.specification(ident))
        self.hook("`Stop goal another!`. Compare software designs and stop goal `trial!`.")
        self.hook("Stop goal `draft;next`. Then show results.")
        self.hook("Stop goal `x and stop goal trial` and stop goal `another!`.")
        reply = self.hook("Compare software designs and stop goal `absent!`.")
        decision = json.loads(reply["hookSpecificOutput"]["additionalContext"].rsplit("Routing decision: ", 1)[1])
        self.assertEqual(decision["unavailable_goal_stops"], ["absent!"])
        goals = self.store.snapshot()["decision_goals"]
        self.assertEqual(goals["trial"]["status"], "ACTIVE")
        self.assertTrue(all(goals[ident]["status"] == "STOPPED" for ident in ids[1:]))

    def test_bare_stop_context_cannot_supply_a_literal_goal_identifier(self):
        operations.record_goal(self.store, self.specification("task 7"))
        self.hook("Stop.", task_context={"current_task": {"scope": "goal task 7"}})
        self.assertEqual(self.store.snapshot()["decision_goals"]["task 7"]["status"], "ACTIVE")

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
    def prepared(self, **fields):
        revision = registry.stage(self.store, test_harness.Work.contract(self, 2))["revision"]
        registry.activate(self.store, "measure", revision, None, "reviewer")
        with patch.object(operations, "evidence", return_value={"search": {"matches": []}}):
            prepared = operations.prepare(self.store, "measure", dict(request_id="measured", input={"length": 2},
                                                                     conditions={"unit": "mm"}, **fields))
        self.assertEqual(prepared["status"], "PENDING")
        return prepared

    def test_stop_after_worker_claim_keeps_late_evidence_at_original_revision(self):
        target = self.project / "measurement.json"
        prior = b'{"previous": true}'
        target.write_bytes(prior)
        prepared = self.prepared(output_path=target.name, previous_digest=digest(prior))
        first = operations.record_goal(self.store, self.specification("task 7", prepared))

        def worker(*_):
            active = self.store.snapshot()["jobs"]["measured"]
            self.assertEqual(active["status"], "CLAIMED")
            self.hook("Stop goal task 7.")
            return {"result": 4}

        with patch.object(registry, "invoke", side_effect=worker):
            result = operations.run(self.store, "measured", goal_guard=("task 7", first["revision"]))
        state = self.store.snapshot()
        self.assertNotEqual(result["status"], "VERIFIED")
        self.assertEqual(state["decision_goals"]["task 7"]["status"], "STOPPED")
        self.assertEqual(target.read_bytes(), prior)
        self.assertNotIn("publication", state["jobs"]["measured"])
        late, = state["quarantine"]
        self.assertEqual((late["session"], late["goal_revisions"], late["result"]),
                         ("original", {"task 7": 1}, {"result": 4}))

    def test_stale_reference_blocks_its_own_consumer_only(self):
        prepared = self.prepared()
        stale = self.specification("stale", prepared)
        stale["request_refs"][0]["request_digest"] = digest("older prepared input")
        old = operations.record_goal(self.store, stale)
        with patch.object(registry, "invoke", return_value={"result": 4}) as worker:
            self.assertEqual(operations.run(self.store, "measured")["status"], "BLOCKED")
            worker.assert_not_called()
            current = operations.record_goal(self.store, self.specification("eligible", prepared))
            self.assertEqual(operations.run(self.store, "measured", goal_guard=("stale", old["revision"]))["status"], "BLOCKED")
            worker.assert_not_called()
            self.assertEqual(operations.run(self.store, "measured", goal_guard=("eligible", current["revision"]))["status"], "VERIFIED")
            worker.assert_called_once()
        self.assertEqual(self.store.snapshot()["jobs"]["measured"]["claim_goal_revisions"], {"eligible": current["revision"]})

    def test_operation_wide_ask_still_blocks_a_valid_consumer(self):
        prepared = self.prepared()
        operations.record_goal(self.store, self.specification("current", prepared))
        stale = self.specification("stale", prepared)
        stale["request_refs"][0]["request_digest"] = digest("older request")
        operations.record_goal(self.store, stale)
        self.decision("preference", "operation-ask", preference="ask", scope={"request_id": "measured"})
        with patch.object(registry, "invoke") as worker:
            self.assertEqual(operations.run(self.store, "measured")["status"], "BLOCKED")
        worker.assert_not_called()

    def test_a_consumer_joining_after_stop_needs_a_fresh_claim(self):
        target = self.project / "measurement.json"
        prepared = self.prepared(output_path=target.name)
        operations.record_goal(self.store, self.specification("original", prepared))

        def worker(*_):
            self.hook("Stop goal original.")
            operations.record_goal(self.store, self.specification("late-consumer", prepared))
            return {"result": 4}

        with patch.object(registry, "invoke", side_effect=worker):
            result = operations.run(self.store, "measured")
        self.assertEqual(result["status"], "INTERRUPTED")
        self.assertFalse(target.exists())
        prior, = self.store.snapshot()["quarantine"]
        self.assertEqual(prior["goal_revisions"], {"original": 1})
        with patch.object(registry, "invoke", return_value={"result": 4}) as fresh_worker:
            recovered = operations.run(self.store, "measured", resume=True)
        self.assertEqual(recovered["status"], "VERIFIED")
        fresh_worker.assert_called_once()
        self.assertEqual(recovered["claim_goal_revisions"], {"late-consumer": 1})
        self.assertEqual(json.loads(target.read_text()), {"result": 4})
        self.assertEqual(self.store.snapshot()["quarantine"], [prior])

    def test_different_consumer_cannot_publish_the_stopped_owners_held_draft(self):
        target = self.project / "measurement.json"
        prepared = self.prepared(output_path=target.name)
        operations.record_goal(self.store, dict(self.specification("original", prepared), preference="draft"))
        with patch.object(registry, "invoke", return_value={"result": 4}) as worker:
            held = operations.run(self.store, "measured")
        self.assertEqual((held["technical_status"], held["status"]), ("VERIFIED", "INTERRUPTED"))
        worker.assert_called_once()
        self.hook("Stop goal original.")
        operations.record_goal(self.store, self.specification("new-owner-goal", prepared))
        with patch.object(registry, "invoke") as worker:
            result = operations.run(self.store, "measured", resume=True)
        worker.assert_not_called()
        self.assertNotEqual(result["status"], "VERIFIED")
        self.assertFalse(target.exists())
        self.assertEqual(self.store.snapshot()["jobs"]["measured"]["claim_goal_revisions"], {"original": 1})

    def test_completed_output_remains_at_its_original_revision_after_stop(self):
        target = self.project / "measurement.json"
        prepared = self.prepared(output_path=target.name)
        goal = operations.record_goal(self.store, self.specification("résumé", prepared))
        with patch.object(registry, "invoke", return_value={"result": 4}) as worker:
            self.assertEqual(operations.run(self.store, "measured")["status"], "VERIFIED")
        worker.assert_called_once()
        self.hook("Stop goal résumé.")
        state = self.store.snapshot()
        self.assertEqual(json.loads(target.read_text()), {"result": 4})
        self.assertEqual(state["jobs"]["measured"]["status"], "VERIFIED")
        self.assertEqual(state["decision_goals"]["résumé"]["status"], "STOPPED")
        self.assertEqual(state["goal_revisions"]["résumé"][str(goal["revision"])]["status"], "ACTIVE")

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


class CadGoalTests(Fixture):
    def setUp(self):
        self.fixture = test_stage_decisions.StageDecisions()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.store = self.fixture.store

    def cad_goal(self, ident, prepared):
        goal = self.specification(ident, prepared)
        goal["permitted_operations"] = [prepared["operation"]]
        return operations.record_goal(self.store, goal)

    def test_cad_stop_denies_handoff_until_an_independent_consumer_is_eligible(self):
        effect = self.fixture.effect("cad-stop")
        ref = self.fixture.authorize("fixing", "cad-fixing", "fix", [effect])
        job = self.fixture.prepared("cad-fixing", "fix", ref)
        self.cad_goal("beta:2", job)
        self.hook("Stop goal beta:2.")
        request = self.fixture.handoff("cad-fixing", "fix", ref, effect)
        denied = self.fixture.cli("stage-check", request, code=1)
        self.assertEqual(denied["status"], "BLOCKED")
        self.assertIn("beta:2", denied["gap"])
        self.assertEqual(self.store.snapshot()["stage_handoffs"], {})
        self.cad_goal("independent", job)
        admitted = self.fixture.cli("stage-check", request)
        self.assertEqual(admitted["status"], "AUTHORIZED")
        self.assertEqual(self.fixture.receipt("fix", admitted["handoff_id"], "observed")["status"], "RECORDED")

    def test_cad_late_receipt_stays_bound_to_the_stopped_original_goal(self):
        effect = self.fixture.effect("cad-late")
        ref = self.fixture.authorize("fixing", "cad-fixing", "fix", [effect])
        job = self.fixture.prepared("cad-fixing", "fix", ref)
        original = self.cad_goal("task 7", job)
        admitted = self.fixture.cli("stage-check", self.fixture.handoff("cad-fixing", "fix", ref, effect))
        self.hook("Stop goal task 7.")
        self.cad_goal("new-consumer", job)
        result = self.fixture.receipt("fix", admitted["handoff_id"], "reported observation", code=1)
        self.assertEqual(result["status"], "QUARANTINED")
        self.assertEqual(self.fixture.receipt("fix", admitted["handoff_id"], "reported observation", code=1)["status"],
                         "QUARANTINED")
        state = self.store.snapshot()
        late, = state["quarantine"]
        self.assertEqual(late["goal_revisions"], {"task 7": original["revision"]})
        self.assertEqual(state["decision_goals"]["new-consumer"]["status"], "ACTIVE")
