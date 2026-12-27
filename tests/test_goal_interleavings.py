"""Verify requests shared by independent goals at the local, direct and MCP entries."""

from contextlib import contextmanager
import json
import unittest
from unittest.mock import patch

from harness import operations, registry
from harness.state import digest
import test_goal_execution as fixtures


class GoalInterleavings(unittest.TestCase):
    entries = ("direct", "local", "eng_sk_execute", "eng_sk_resume")

    @contextmanager
    def project_case(self):
        fixture = fixtures.GoalExecutionTests()
        fixture.setUp()
        try:
            yield fixture
        finally:
            fixture.doCleanups()

    def call(self, fixture, entry, ref, request):
        if entry == "direct":
            return operations.continue_goal(fixture.store, ref["request_id"])
        if entry == "local":
            return fixture.tools.invoke("execute", request, operation=ref["operation"])
        return fixture.tools.mcp(entry, ref["request_id"])["result"]["structuredContent"]

    def test_shared_results_compare_each_typed_effect_without_claiming_goal_completion(self):
        for entry in self.entries:
            for expected, outcome in ((2, "PASS"), (3, "PENDING"), (2.0, "PASS"), ("2", "PENDING")):
                with self.subTest(entry=entry, expected=expected), self.project_case() as case:
                    ref, request = case.request_ref("shared")
                    case.goal("A", [ref])
                    case.goal("B", [ref], expected=expected)
                    with patch.object(registry, "invoke", wraps=registry.invoke) as worker:
                        result = self.call(case, entry, ref, request)
                    worker.assert_called_once()
                    self.assertEqual(result["status"], "VERIFIED")
                    self.assertEqual(result["goal_ids"], ["A", "B"])
                    first, second = result["shared_goal_summaries"]
                    self.assertEqual(first["checks"][0]["status"], "PASS")
                    check = second["checks"][0]
                    self.assertEqual(check["status"], outcome)
                    self.assertEqual(check["actual"], 2)
                    self.assertEqual(check["expected"], expected)
                    self.assertIs(type(check["expected"]), type(expected))
                    for goal in case.store.snapshot()["decision_goals"].values():
                        self.assertEqual(goal["status"], "ACTIVE")

    def test_blockers_isolate_only_the_shared_request(self):
        for entry in self.entries:
            for fault in ("ask-first", "ask-last", "endpoint", "input_digest", "request_digest"):
                with self.subTest(entry=entry, fault=fault), self.project_case() as case:
                    ref, request = case.request_ref("shared")
                    free, independent = case.request_ref("independent", value=7)
                    case.goal("A", [ref])
                    exceptions = []
                    other = dict(ref)
                    if fault.startswith("ask"):
                        exceptions = [dict(request_id="shared", preference=p) for p in ("ask", "to_goal")]
                        if fault == "ask-last":
                            exceptions.reverse()
                    elif fault == "endpoint":
                        exceptions = [dict(request_id="shared", preference="through_stage",
                                           endpoint_stage_id="missing")]
                    else:
                        other[fault] = "b" * 64
                    case.goal("B", [other], exceptions=exceptions)
                    case.goal("independent", [free])
                    stale = fault in {"input_digest", "request_digest"}
                    with patch.object(registry, "invoke", wraps=registry.invoke) as worker:
                        result = self.call(case, entry, ref, request)
                        if stale:
                            worker.assert_called_once()
                            self.assertEqual((result["status"], result["goal_ids"]), ("VERIFIED", ["A"]))
                            self.assertEqual([row["goal_id"] for row in result["shared_goal_summaries"]], ["A"])
                        else:
                            worker.assert_not_called()
                            self.assertEqual((result["status"], result["goal_ids"]), ("BLOCKED", ["A", "B"]))
                            self.assertEqual([b["goal_id"] for b in result["blockers"]], ["B"])
                        independent_result = self.call(case, entry, free, independent)
                        self.assertEqual(worker.call_count, 2 if stale else 1)
                    self.assertEqual(independent_result["goal_summary"]["status"], "complete")
                    state = case.store.snapshot()
                    self.assertEqual(state["jobs"]["shared"]["status"], "VERIFIED" if stale else "PENDING")
                    self.assertEqual(state["jobs"]["independent"]["status"], "VERIFIED")
                    self.assertEqual({k: g["status"] for k, g in state["decision_goals"].items()},
                                     {"A": "ACTIVE", "B": "ACTIVE", "independent": "COMPLETED"})

    def test_goal_reserves_request_during_execution_then_withdraws(self):
        for entry in self.entries:
            with self.subTest(entry=entry), self.project_case() as case:
                ref, request = case.request_ref("shared")
                case.goal("A", [ref])
                case.goal("B", [ref])
                invoke = registry.invoke

                def reserve(*args, **kwargs):
                    case.goal("C", [ref], exceptions=[dict(request_id="shared", preference="ask")])
                    return invoke(*args, **kwargs)

                with patch.object(registry, "invoke", side_effect=reserve) as worker:
                    result = self.call(case, entry, ref, request)
                worker.assert_called_once()
                self.assertEqual(result["status"], "INTERRUPTED")
                self.assertIn("C", result["gap"])
                self.assertEqual(result["goal_ids"], ["A", "B", "C"])
                self.assertFalse(any(c["status"] == "PASS" for summary in result["shared_goal_summaries"]
                                     for c in summary["checks"]))
                with case.store.transaction() as state:
                    state["decision_goals"]["C"]["status"] = "WITHDRAWN"
                resumed = self.call(case, "eng_sk_resume", ref, request)
                self.assertEqual(resumed["status"], "VERIFIED")
                self.assertEqual(resumed["goal_ids"], ["A", "B"])

    def test_goal_reserves_request_between_scheduling_and_worker_start(self):
        for entry in self.entries:
            with self.subTest(entry=entry), self.project_case() as case:
                ref, request = case.request_ref("shared")
                case.goal("A", [ref])
                run = operations.run

                def reserve(store, ident, **kwargs):
                    case.goal("B", [ref], exceptions=[dict(request_id=ident, preference="ask")])
                    return run(store, ident, **kwargs)

                with patch.object(operations, "run", side_effect=reserve), patch.object(registry, "invoke") as worker:
                    result = self.call(case, entry, ref, request)
                worker.assert_not_called()
                self.assertEqual(result["status"], "PENDING")
                summary = result["goal_summary"]
                self.assertEqual(summary["status"], "partial")
                self.assertIn("B:", summary["blockers"][0]["reason"])
                goals = case.store.snapshot()["decision_goals"]
                self.assertEqual({name: row["status"] for name, row in goals.items()}, {"A": "ACTIVE", "B": "ACTIVE"})

    def pinned_choice(self, case):
        target = case.project / "configuration.json"
        target.write_bytes(b'{"result":2}')
        pin = case.project / "selection.json"
        pin.write_bytes(b'{"value":2}')
        pin.chmod(0o600)
        keep, read = case.request_ref("keep")
        replace, change = case.request_ref("replace", value=3)
        self.assertEqual(case.tools.run_job("keep")["output_digest"], digest(target.read_bytes()))
        choice = dict(id="preserve", request_ids=["keep", "replace"], field="value", value=2,
                      evidence=[dict(kind="project", path=pin.name, sha256=digest(pin.read_bytes()),
                                     field="value", value=2)],
                      preserve_artifact=dict(path=target.name, sha256=digest(target.read_bytes())))
        case.goal("A", [keep, replace], decision_choices=[choice],
                  targets=[dict(id="config", request_id="keep")],
                  checks=[dict(id="retained", request_id="keep", check_id="result", kind="effect", expected=2)])
        return (keep, read), (replace, change), target, pin

    def test_shared_request_cannot_bypass_another_goals_pinned_choice(self):
        for entry in self.entries:
            for fault in ("alternative", "artifact", "evidence"):
                with self.subTest(entry=entry, fault=fault), self.project_case() as case:
                    keep, replace, target, pin = self.pinned_choice(case)
                    ref, request = replace if fault == "alternative" else keep
                    case.goal("B", [ref])
                    if fault == "artifact":
                        target.write_bytes(b'{"result":3}')
                    if fault == "evidence":
                        pin.write_bytes(b'{"value":3}')
                    initial = target.read_bytes()
                    with patch.object(registry, "invoke", wraps=registry.invoke) as worker:
                        result = self.call(case, entry, ref, request)
                    worker.assert_not_called()
                    self.assertEqual(result["status"], "BLOCKED")
                    self.assertEqual(result["goal_ids"], ["A", "B"])
                    self.assertEqual([b["goal_id"] for b in result["blockers"]], ["A"])
                    if fault == "artifact":
                        self.assertIn("preserved artifact digest changed", result["blockers"][0]["reason"])
                    self.assertEqual(target.read_bytes(), initial)
                    self.assertEqual(case.store.snapshot()["decision_goals"]["A"]["status"], "ACTIVE")

    def test_nonselected_request_does_not_prevent_completion_of_supported_choice(self):
        for entry in self.entries:
            with self.subTest(entry=entry), self.project_case() as case:
                keep, _, target, _ = self.pinned_choice(case)
                result = self.call(case, entry, *keep)
                self.assertEqual(result["goal_summary"]["status"], "complete")
                self.assertEqual(result["goal_summary"]["choices"][0]["selected_request_id"], "keep")
                self.assertEqual(target.read_bytes(), b'{"result":2}')
                self.assertEqual(case.store.snapshot()["jobs"]["replace"]["status"], "PENDING")

    def test_choice_requires_the_same_json_type_in_project_evidence_and_request(self):
        for entry, selected, other in (("direct", True, 1), ("local", 0, False),
                                       ("eng_sk_resume", [1], [True]), ("eng_sk_execute", 1.0, 1)):
            with self.subTest(entry=entry), self.project_case() as case:
                first, request = case.request_ref("selected", value=selected)
                second, _ = case.request_ref("other", value=other)
                pin = case.project / "criterion.json"
                pin.write_text(json.dumps(dict(value=selected)), encoding="utf-8")
                pin.chmod(0o600)
                evidence = dict(kind="project", path=pin.name, sha256=digest(pin.read_bytes()),
                                field="value", value=selected)
                choice = dict(id="typed", request_ids=["selected", "other"], field="value",
                              value=selected, evidence=[evidence])
                with self.assertRaisesRegex(ValueError, "exact"):
                    case.goal("invalid", [first, second], decision_choices=[dict(choice, value=other)])
                case.goal("typed", [first, second], decision_choices=[choice],
                          targets=[dict(id="target", request_id="selected")],
                          checks=[dict(id="effect", request_id="selected", check_id="result",
                                       kind="effect", expected=2)])
                result = self.call(case, entry, first, request)
                summary = result["goal_summary"]
                self.assertEqual(summary["status"], "complete")
                self.assertEqual(summary["choices"][0]["selected_request_id"], "selected")
                self.assertEqual(case.store.snapshot()["jobs"]["other"]["status"], "PENDING")

    def test_separate_write_authority_must_respect_the_pinned_artifact(self):
        for entry, expected in (("direct", None), ("local", 3), ("eng_sk_execute", 4), ("eng_sk_resume", 2)):
            with self.subTest(entry=entry), self.project_case() as case:
                _, _, target, _ = self.pinned_choice(case)
                previous = digest(target.read_bytes())
                allowed_digest = None if expected is None else digest({"result": expected})
                auth = case.tools.authorize_measure("update", target.name, previous, allowed_digest)
                job = case.tools.governed("update", auth, target.name, previous_digest=previous)
                request, stage = job["request"], job["stage_ref"]
                ref = dict(request_id="update", path="update.json", operation="measure",
                           input_digest=digest(request["input"]), request_digest=digest(request),
                           stage_id=stage["stage_id"])
                (case.project / ref["path"]).write_text(json.dumps(dict(request, operation="measure")),
                                                       encoding="utf-8")
                case.goal("B", [ref], revisions=(stage["route_revision"], stage["artifact_revision"]))
                with patch.object(registry, "invoke", wraps=registry.invoke) as worker:
                    result = self.call(case, entry, ref, request)
                summary = result["goal_summary"]
                if expected == 2:
                    worker.assert_called_once()
                    self.assertEqual(summary["status"], "complete")
                else:
                    worker.assert_not_called()
                    self.assertEqual(summary["status"], "partial")
                    self.assertIn("A protects configuration.json", summary["blockers"][0]["reason"])
                self.assertEqual(case.store.snapshot()["decision_goals"]["A"]["status"], "ACTIVE")
                self.assertEqual(digest(target.read_bytes()), previous)

    def test_goal_rejects_malformed_and_duplicate_references_before_execution(self):
        with self.project_case() as case:
            ref, _ = case.request_ref("change")
            for fields in ({"input_digest": ""}, {"request_digest": "1" * 63}, {"stage_id": []},
                           {"request_id": ""}, {"request_id": "   "}, {"request_id": 1}, {"request_id": ["bad"]},
                           {"path": " "}, {"path": ["item.json"]}, {"path": "/tmp/item.json"},
                           {"path": "one/../item.json"}, {"path": r"other\item.json"}, {"path": "C:/item.json"}):
                with self.subTest(fields=fields), self.assertRaises(ValueError):
                    case.goal("bad", [dict(ref, **fields)], targets=[dict(id="change")],
                              checks=[dict(id="check")])
            for fields in ({}, {"input_digest": "b" * 64}, {"request_digest": "c" * 64}):
                with self.subTest(fields=fields), self.assertRaisesRegex(ValueError, "duplicate"):
                    case.goal("bad", [ref, dict(ref, **fields)])
            state = case.store.snapshot()
            self.assertNotIn("bad", state["decision_goals"])
            self.assertEqual(state["jobs"]["change"]["status"], "PENDING")
