from unittest import TestCase
from unittest.mock import patch

from harness import components, incidents, operations, registry, workflow_usage
from harness.state import digest
import test_harness
import test_stage_decisions


class LocalExecutionIncidentTests(TestCase):
    def setUp(self):
        test_harness.Work.setUp(self)
        (self.project / ".engineering-skills").mkdir(mode=0o700)
        (self.project / "_local").mkdir(mode=0o700)
        capture = self.project / ".engineering-skills/capture.json"
        capture.write_text('{"enabled":true,"path":"_local/incidents.md"}', encoding="utf-8")
        capture.chmod(0o600)
        log = self.project / "_local/incidents.md"
        log.touch(mode=0o600)
        log.chmod(0o600)

    def collect(self, calls):
        def emit(store, kind, **fields):
            calls.append(dict(kind=kind, **fields))
            return f"event-{len(calls)}"
        return emit

    def test_prepare_blocked_emits_only_at_persisted_transition(self):
        calls = []
        evidence = {"search": {"outcome": "incomplete", "matches": [], "sources": []}}
        with patch.object(operations, "evidence", return_value=evidence), \
                patch.object(operations.incidents, "emit", side_effect=self.collect(calls)):
            result = operations.prepare(
                self.store, "unregistered-operation",
                dict(request_id="blocked-request", input={"length": 3}),
            )
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["kind"], "operation")
        self.assertEqual(calls[0]["request_id"], "blocked-request")
        self.assertEqual(calls[0]["status"], "BLOCKED")
        self.assertEqual(calls[0]["expected"], "PENDING")
        self.assertEqual(calls[0]["actual"], "BLOCKED")
        self.assertEqual(calls[0]["failure_code"], "prepare_blocked")
        self.assertTrue(calls[0]["input_digest"])
        self.assertNotIn("reason", calls[0])

    def test_local_failure_and_resume_emit_linked_attempts(self):
        revision = registry.stage(self.store, test_harness.Work.contract(self, 1))["revision"]
        registry.activate(self.store, "measure", revision, None, "reviewer")
        with patch.object(operations, "evidence", return_value={"search": {"matches": []}}):
            prepared = operations.prepare(
                self.store, "measure",
                dict(request_id="retry-request", input={"length": 3, "object": "fixture",
                                                          "stage": "measure-stage"},
                     conditions={"unit": "mm"}),
            )
            self.assertEqual(prepared["status"], "PENDING")
            original = registry.invoke
            invoked = []

            def invoke(snapshot, data):
                if not invoked:
                    invoked.append("failed")
                    raise OSError("temporary local failure")
                return original(snapshot, data)

            with patch.object(registry, "invoke", side_effect=invoke):
                failed = operations.run(self.store, "retry-request")
                self.assertEqual(failed["status"], "FAILED")
                recovered = operations.run(self.store, "retry-request", resume=True)
        self.assertEqual(recovered["status"], "VERIFIED")
        events, diagnostics = incidents.events(self.store)
        self.assertEqual(diagnostics, [])
        operation_events = [row for row in events if row["kind"] == "operation"]
        self.assertEqual([row["status"] for row in operation_events], ["FAILED", "VERIFIED"])
        self.assertEqual(operation_events[0]["failure_code"], "oserror")
        self.assertEqual(operation_events[1]["retry_of"], operation_events[0]["event_id"])
        self.assertEqual(operation_events[0]["request_id"], "retry-request")
        self.assertEqual(operation_events[1]["output_digest"], recovered["output_digest"])
        self.assertIn("failure_event_id", recovered["operation_incident_refs"])
        self.assertIn("recovery_event_id", recovered["operation_incident_refs"])
        self.assertEqual(operation_events[0]["event_id"],
                         recovered["operation_incident_refs"]["failure_event_id"])
        self.assertEqual(operation_events[1]["event_id"],
                         recovered["operation_incident_refs"]["recovery_event_id"])
        usage = workflow_usage.report(self.store, self.store.snapshot(), request_id="retry-request")
        self.assertEqual(usage["operations"]["attempts"], 2)
        self.assertEqual(usage["operations"]["retries"], 1)
        self.assertEqual(usage["operations"]["recoveries"], 1)
        state = self.store.snapshot()
        memory = next(iter(state.get("phase1", {}).get("references", {}).values()))
        self.assertEqual(memory["reference"]["kind"], "case-memory")
        self.assertEqual(memory["reference"]["id"], "retry-request")
        self.assertEqual(memory["scope"]["object"], "fixture")
        scope = operations.job_recall_scope(state["jobs"]["retry-request"])
        projection = operations.recall_projection(
            self.store, state, scope, current_request=state["jobs"]["retry-request"]["request"],
        )
        recalled = {row["reference"]["kind"]: row for row in projection["references"]
                    if row["reference"]["id"] == "retry-request"}
        for kind in ("working-state", "case-memory"):
            self.assertIn(kind, recalled)
            self.assertEqual(recalled[kind]["operation_incident_refs"]["failure_event_id"],
                             operation_events[0]["event_id"])
            self.assertEqual(recalled[kind]["operation_incident_refs"]["recovery_event_id"],
                             operation_events[1]["event_id"])

    def test_reused_calculation_is_not_a_repeated_check(self):
        contract = dict(test_harness.Work.contract(self, 2), calculation=dict(
            access="read-only", deterministic=True, inputs=["length"],
            assumptions={"unit": "mm"}, formula="result = length * 2", result_reference="result"))
        revision = registry.stage(self.store, contract)["revision"]
        registry.activate(self.store, "measure", revision, None, "reviewer")
        with patch.object(operations, "evidence", return_value={"search": {"matches": []}}):
            for ident in ("first", "second"):
                operations.prepare(self.store, "measure", dict(
                    request_id=ident, input={"length": 3, "object": "fixture", "purpose": "check",
                                             "input_revision": "R1"}, conditions={"unit": "mm"}))
                operations.run(self.store, ident)
        rows, _ = incidents.events(self.store)
        verified = [row for row in rows if row["kind"] == "operation" and row["status"] == "VERIFIED"]
        self.assertEqual([row.get("reused_from") for row in verified], [None, "first"])
        usage = workflow_usage.report(self.store, self.store.snapshot())
        self.assertEqual(usage["repeated_checks"], [])
        self.assertEqual(usage["completion_findings"], [])

    def test_timeline_links_complaint_failure_recovery_and_unaffected_request(self):
        revision = registry.stage(self.store, test_harness.Work.contract(self, 1))["revision"]
        registry.activate(self.store, "measure", revision, None, "reviewer")
        with patch.object(operations, "evidence", return_value={"search": {"matches": []}}):
            for ident, length in (("affected", 3), ("unaffected", 4)):
                operations.prepare(self.store, "measure", dict(
                    request_id=ident, input={"length": length, "object": "fixture",
                                             "stage": "measure-stage"}, conditions={"unit": "mm"}))
            with patch.object(registry, "invoke", side_effect=OSError("temporary local failure")):
                operations.run(self.store, "affected")
            event = dict(hook_event_name="UserPromptSubmit", prompt="This is wrong.",
                         event_id="host-event", session_id="host-session", cwd=str(self.project),
                         task_context={"current_task": {
                             "request_id": "affected", "project": self.store.key,
                             "receipt_digest": digest(self.store.snapshot()["jobs"]["affected"])}})
            with patch.object(components, "effective", return_value=True):
                for _ in range(2):
                    incidents.capture_hook(self.store, event, lambda store, value: {}, lambda response: 0)
            operations.run(self.store, "affected", resume=True)
            operations.run(self.store, "unaffected")
        state = self.store.snapshot()
        usage = workflow_usage.report(self.store, state, request_id="affected")
        self.assertEqual(usage["interactions"]["categories"], {"wrong_result": 1})
        self.assertEqual(usage["submissions"], 1)
        self.assertEqual(usage["operations"]["statuses"], {"FAILED": 1, "VERIFIED": 1})
        self.assertEqual(usage["operations"]["recoveries"], 1)
        self.assertEqual(usage["unlinked_host_events"], 0)
        other = workflow_usage.report(self.store, state, request_id="unaffected")
        self.assertEqual(other["operations"]["statuses"], {"VERIFIED": 1})
        self.assertEqual(other["interactions"]["count"], 0)


class StageResultIncidentTests(TestCase):
    def setUp(self):
        self.fixture = test_stage_decisions.StageDecisions("test_result_binding_matches_original_batch_and_editor_effect")
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def test_bound_stage_result_emits_verified_and_no_effect_events(self):
        calls = []
        def emit(store, kind, **fields):
            calls.append(dict(kind=kind, **fields))
            return f"event-{len(calls)}"

        with patch.object(operations.incidents, "emit", side_effect=emit):
            ref, first_handoff = test_stage_decisions.StageDecisions.start_cad(
                self.fixture, "fixing", "cad-fixing", "bound-job"
            )
            receipt = test_stage_decisions.StageDecisions.bound_cad_receipt(
                self.fixture, "bound-job", first_handoff, self.fixture.effect("bound-job"), "completed"
            )
            result = operations.stage_result(self.fixture.store, receipt)
            self.assertEqual(result["status"], "RECORDED")

            ref, handoff = test_stage_decisions.StageDecisions.start_cad(
                self.fixture, "fixing", "cad-fixing", "no-effect-job"
            )
            request = test_stage_decisions.StageDecisions.bound_cad_receipt(
                self.fixture, "no-effect-job", handoff, self.fixture.effect("no-effect-job"), "unchanged"
            )
            request["software_status"] = "NO_EFFECT"
            result = operations.stage_result(self.fixture.store, request)
        self.assertEqual(result["status"], "RECORDED")
        operation_events = [row for row in calls if row["kind"] == "operation"]
        self.assertEqual([row["status"] for row in operation_events], ["VERIFIED", "NO_EFFECT"])
        self.assertEqual(operation_events[0]["stage_id"], "fixing")
        self.assertEqual(operation_events[0]["attempt_id"], first_handoff)
        self.assertEqual(operation_events[1]["actual"], "NO_EFFECT")
        self.assertEqual(operation_events[1]["failure_code"], "stage_result_no_effect")
        # A caller receipt reports the status. No check observed this completion.
        self.assertNotIn("actual", operation_events[0])
        self.assertEqual(operation_events[0]["reported_status"], "VERIFIED")
        self.assertEqual(
            [(row["finding"], row["basis"]) for row in workflow_usage._completion_findings(operation_events)],
            [("completion support unknown", "no check observed this completion")])


if __name__ == "__main__":
    import unittest
    unittest.main()
