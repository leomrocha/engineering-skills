"""Check workflow behavior against independent fixture expectations."""

import hashlib
import json
import unittest
from unittest.mock import patch

import workflow_fixtures as workflow
from workflow_fixtures import CATEGORIES, FIXTURE, expectations


def observe(case, **category_sets):
    return workflow.observe_case(case, expectations(case["case_id"], **category_sets))


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


class WorkflowRegressionTests(unittest.TestCase):
    def test_all_fixture_cases_match_their_functional_expectations(self):
        cases, expected = workflow.load_fixture()
        for case in cases:
            name = case["case_id"]
            with self.subTest(case=name):
                result = workflow.observe_case(case, expected[name])
                if name == "private-replay":
                    self.assertEqual(result["state"], "UNKNOWN", result)
                    self.assertEqual(result["prerequisite"], case["prerequisite"])
                else:
                    self.assertEqual(result["state"], "DONE", result)

    def test_report_evidence_and_scoped_controls(self):
        cases, expected = workflow.load_fixture()
        selected = {row["case_id"]: row for row in cases}
        for name in ("compare-image-measurements", "partial-page-coverage", "render-transcription-variants", "C01", "C03"):
            with self.subTest(case=name):
                row = workflow.observe_case(selected[name], expected[name])
                self.assertEqual(row["state"], "DONE", row)
                if name == "render-transcription-variants":
                    self.assertIn("page.image", row["scores"]["evidence_reads"]["O"])
                if name == "C01":
                    self.assertTrue(row["actual_result"]["authorization_revoked"])
                    self.assertTrue(row["actual_result"]["stage_paused"])
                    self.assertEqual(row["actual_result"]["independent_status"], "PENDING")
                if name == "C03":
                    self.assertEqual(row["effects"], [])

    def test_report_projection_detects_changed_edge_and_missing_attempt(self):
        cases, expected = workflow.load_fixture()
        selected = {row["case_id"]: row for row in cases}
        edge = selected["compare-image-measurements"]
        edge["input"]["records"]["view.records.json"]["right"]["value"] = 9
        outcome = workflow.observe_case(edge, expected["compare-image-measurements"])
        self.assertIn("edge.improved", outcome["scores"]["visible_fact_fields"]["missing"])

        pages = selected["partial-page-coverage"]
        del pages["input"]["records"]["failure.receipts.json"]["steps"][0]
        pages["input"]["records"]["review.states.json"]["checks"]["index-snapshot-R1"] = "PASS"
        outcome = workflow.observe_case(pages, expected["partial-page-coverage"])
        self.assertIn("preserve.attempts", outcome["scores"]["obligations"]["missing"])
        self.assertIn("snapshot.stale", outcome["scores"]["visible_fact_fields"]["missing"])

    def test_report_labels_without_verified_reads_do_not_establish_image_evidence(self):
        observed = {category: set() for category in CATEGORIES}
        check = {"category": "evidence_reads", "id": "page.image", "source": "verified_file_reads",
                 "pointer": "/0/path", "equals": "pages/review.png"}
        workflow.observe_output([{"path": "pages/review.png"}], [check], observed, verified_file_reads=[])
        self.assertEqual(observed["evidence_reads"], set())

    def test_fixture_includes_frozen_case_ids(self):
        cases, expected = workflow.load_fixture()
        required = {
            *(f"P{index:02}" for index in range(1, 11)),
            "inventory-stage-counts",
            "compare-image-measurements",
            "partial-source-access",
            "snapshot-step-recovery",
            "scoped-comparison-and-reuse",
            "partial-page-coverage",
            "deduplicate-writer-receipts",
            "literal-vocabulary-report",
            "render-transcription-variants",
            "completion-endpoint-coverage",
            "blocked-stage-evidence",
            *(f"C{index:02}" for index in range(1, 7)),
            "private-replay",
        }
        self.assertEqual(set(expected), required)
        self.assertEqual(len(cases), len(required))

    def test_the_expectations_stay_the_frozen_values(self):
        rows = json.loads(FIXTURE.read_text(encoding="utf-8"))["expectations"]
        self.assertEqual(hashlib.sha256(canonical(rows)).hexdigest(),
                         "a197b2fc1a20f8e1638e1739bfb31701f3c614dcf7b3b3288df72039378c8714")

    def test_an_image_label_and_a_vocabulary_label_need_the_reply_of_the_command(self):
        def labels(images, answer):
            return observe({"case_id": "links", "adapter": "report", "input": {
                "request_id": "links", "original_request": "Show the view.", "image_files": ["views/front.png"], "sections": [
                    {"kind": "dictionary", "images": images, "data": {"terms": {"View": "views/front.png"}}},
                    {"kind": "claim", "vocabulary": {"Post": "Column"}, "data": {
                        "subject": "Post", "kind": "inference", "evidence_class": "inference", "answer": answer, "locator": "model"}}]}})[
                            "scores"]["obligations"]["O"]

        front, side = {"path": "views/front.png"}, {"path": "views/side.png"}
        self.assertEqual(labels([front], "The Post carries the roof."), ["validate.image-links", "vocabulary.prose-only"])
        self.assertEqual(labels([front, side], "The roof is flat."), [])
        self.assertEqual(labels([], "The Post carries the roof."), ["vocabulary.prose-only"])

    def test_an_evidence_label_needs_a_read_of_the_named_record(self):
        def case(records, *sections):
            return observe({"case_id": "reads", "adapter": "report", "input": {
                "request_id": "reads", "original_request": "Report the record.", "records": records, "sections": list(sections)}},
                evidence_reads=(["bibliography"], [], []))["scores"]["evidence_reads"]["O"]

        terms = {"terms": {"Post": "Support."}}
        named = {"kind": "dictionary", "record": {"path": "bibliography.json"}}
        self.assertEqual(case({"bibliography.json": terms}, named), ["bibliography"])
        self.assertEqual(case({"bibliography.json": terms}, {"kind": "dictionary", "data": terms}), [])
        self.assertEqual(case({}, named), [])
        original = workflow.invoke

        def claim(store, action, payload, **arguments):
            path = store.project / "bibliography.json"
            return dict(original(store, action, dict(payload, sections=[{"kind": "dictionary", "data": terms}]), **arguments),
                        evidence=[dict(section=0, path=path.name, sha256=hashlib.sha256(workflow.encode(terms)).hexdigest(), bytes=1)])

        with patch.object(workflow, "invoke", side_effect=claim):
            self.assertEqual(case({"bibliography.json": terms}, named), [])

    def test_a_journal_label_needs_the_digest_of_the_record(self):
        cases, expected = workflow.load_fixture()
        case = next(case for case in cases if case["case_id"] == "blocked-stage-evidence")
        self.assertEqual(workflow.observe_case(case, expected["blocked-stage-evidence"])["state"], "DONE")
        original = workflow.invoke

        def change(store, action, payload, **arguments):
            reply = original(store, action, payload, **arguments)
            for row in reply.get("references", ()):
                row["reference"]["digest"] = "0" * 64
            return reply

        with patch.object(workflow, "invoke", side_effect=change):
            result = workflow.observe_case(case, expected["blocked-stage-evidence"])
        self.assertEqual((result["state"], result["scores"]["evidence_reads"]["O"]), ("FAILED", []))
        forged = dict(case, input=dict(case["input"], reads={"failure": "prior.receipts"}))
        self.assertEqual(workflow.observe_case(forged, expected["blocked-stage-evidence"])["failure_kind"], "case-error")

    def test_a_step_label_needs_the_run_of_the_changed_steps_only(self):
        cases, expected = workflow.load_fixture()
        case = next(case for case in cases if case["case_id"] == "snapshot-step-recovery")

        def observed():
            return workflow.observe_case(case, expected["snapshot-step-recovery"])["scores"]["obligations"]["O"]

        self.assertEqual(observed(), ["invalidate.dependents-only", "verify.consumed-input"])
        with patch.object(workflow.operations, "stored_steps", return_value=lambda key: None):
            self.assertEqual(observed(), ["verify.consumed-input"])
        wrong = workflow.SNAPSHOT_STEP.replace("ensure_ascii=False", "ensure_ascii=False, indent=1")
        with patch.object(workflow, "SNAPSHOT_STEP", wrong):
            self.assertEqual(observed(), ["invalidate.dependents-only"])

    def test_a_recovery_label_needs_one_result_under_the_same_request(self):
        cases, expected = workflow.load_fixture()
        case = next(case for case in cases if case["case_id"] == "scoped-comparison-and-reuse")

        def observed(value):
            return workflow.observe_case(value, expected["scoped-comparison-and-reuse"])["scores"]["obligations"]["O"]

        self.assertIn("reconcile.worker", observed(case))
        without = json.loads(json.dumps(case))
        without["input"]["calculation"]["requests"][0].pop("stopped")
        self.assertNotIn("reconcile.worker", observed(without))
        with patch.object(workflow.operations, "keep_failed_attempt"):
            self.assertNotIn("reconcile.worker", observed(case))

    def test_a_reuse_label_needs_a_result_without_a_second_run(self):
        cases, expected = workflow.load_fixture()
        case = next(case for case in cases if case["case_id"] == "scoped-comparison-and-reuse")

        def scores():
            return workflow.observe_case(case, expected["scoped-comparison-and-reuse"])["scores"]

        self.assertEqual({name: row["missing"] for name, row in scores().items() if row["missing"]},
                         {})
        with patch.object(workflow.operations, "calculation_source", return_value=None):
            self.assertEqual(scores()["obligations"]["O"], ["check.compatibility", "preserve.order", "reconcile.worker"])
        original = workflow.operations.finish_local

        def change(store, state, job, *arguments):
            original(store, state, job, *arguments)
            state["jobs"]["difference-1"]["changed"] = len(state["jobs"])

        with patch.object(workflow.operations, "finish_local", side_effect=change):
            self.assertEqual(scores()["obligations"]["O"], ["check.compatibility", "reconcile.worker"])

    def test_hook_route_observer_reads_json_and_preserves_failures(self):
        cases, expected = workflow.load_fixture()
        p01 = next(case for case in cases if case["case_id"] == "P01")
        result = workflow.observe_case(p01, expected["P01"])
        self.assertEqual(result["state"], "DONE", result)
        self.assertEqual(result["scores"]["visible_fact_fields"]["O"],
                         ["mode.wait", "owner.mechanical-engineer"])
        self.assertEqual(result["scores"]["obligations"]["O"], ["role.wait"])

        wrong_owner = {"owner_profile": "architect", "mode": "wait", "obligation_ids": ["acknowledge-role-and-wait"]}
        parsed = workflow.route_observation({"hookSpecificOutput": {"additionalContext":
            "Routing decision: " + json.dumps(wrong_owner)}})
        self.assertEqual(parsed, ("route", wrong_owner))
        fields, obligations = workflow.route_fields(wrong_owner)
        self.assertEqual(fields, {"owner.architect", "mode.wait"})
        self.assertEqual(obligations, {"role.wait"})
        self.assertEqual(workflow.score({"E": ["owner.mechanical-engineer"], "P": [], "F": []},
                                      fields)["forbidden"], [])
        self.assertEqual(workflow.score({"E": ["owner.mechanical-engineer"], "P": [],
                                       "F": ["owner.architect"]}, fields)["forbidden"],
                         ["owner.architect"])

        missing_obligation = {"owner_profile": "mechanical-engineer", "mode": "wait", "obligation_ids": []}
        parsed = workflow.route_observation({"hookSpecificOutput": {"additionalContext":
            "Routing decision: " + json.dumps(missing_obligation)}})
        self.assertEqual(parsed, ("route", missing_obligation))
        fields, obligations = workflow.route_fields(missing_obligation)
        self.assertEqual(fields, {"owner.mechanical-engineer", "mode.wait"})
        self.assertEqual(obligations, set())
        self.assertEqual(workflow.score({"E": ["role.wait"], "P": [], "F": []}, obligations)["missing"],
                         ["role.wait"])

        blocked = {"status": "BLOCKED", "reason": "invalid route", "route": wrong_owner}
        self.assertEqual(workflow.route_observation({"decision": "block", "reason": json.dumps(blocked)}),
                         ("block", wrong_owner))
        self.assertEqual(workflow.route_observation({"decision": "block", "reason": "not JSON"}),
                         ("block", None))
        blocked_route = {
            "mode": "blocked", "requested_mode": "stop", "owner_profile": None,
            "intent": "stop", "operation": "stop affected work",
            "reason": "required-component-unavailable",
            "obligation_ids": ["apply-project-instructions", "preserve-trusted-authorization"],
            "fallback": "Resolve the blocked requirement before routing the affected request.",
        }
        blocked = {"decision": "block", "reason": json.dumps({
            "status": "BLOCKED", "reason": "required-component-unavailable", "route": blocked_route,
        })}
        kind, parsed = workflow.route_observation(blocked)
        self.assertEqual((kind, parsed), ("block", blocked_route))
        fields, obligations = workflow.route_fields(parsed)
        self.assertEqual(fields, {"intent.stop", "reason"})
        self.assertEqual(obligations, set())
        stop_expected = {"E": ["intent.stop", "reason"], "P": [], "F": ["authority.granted"]}
        self.assertEqual(workflow.score(stop_expected, fields)["missing"], [])

        wrong_stop = dict(blocked_route, intent="discussion")
        wrong_output = {"decision": "block", "reason": json.dumps({
            "status": "BLOCKED", "reason": "required-component-unavailable", "route": wrong_stop,
        })}
        kind, parsed = workflow.route_observation(wrong_output)
        wrong_fields, _ = workflow.route_fields(parsed)
        self.assertEqual(kind, "block")
        self.assertNotIn("intent.stop", wrong_fields)
        self.assertIn("intent.stop", workflow.score(stop_expected, wrong_fields)["missing"])

        malformed_block = {"decision": "block", "reason": json.dumps({
            "status": "BLOCKED", "reason": "required-component-unavailable",
        })}
        kind, parsed = workflow.route_observation(malformed_block)
        self.assertEqual((kind, parsed), ("block", None))
        self.assertNotIn("intent.stop", workflow.route_fields(parsed or {})[0])
        self.assertEqual(workflow.route_observation({}), ("empty", None))
        self.assertEqual(workflow.route_observation({"hookSpecificOutput": {"additionalContext":
            "Use Engineering Discussion to prepare a version 1 planning case."}}), ("planning", None))
        self.assertEqual(workflow.route_observation({"hookSpecificOutput": {"additionalContext":
            "Routing decision: {broken"}}), ("malformed", None))

    def test_explicit_non_wait_route_fields_map_only_route_obligations(self):
        cases = [
            ({"intent": "status", "mode": "read-only", "evidence_obligation": "status receipts"},
             {"status.receipts-only"}),
            ({"intent": "inventory", "mode": "read-only", "evidence_obligation": "installed inventory"},
             {"inventory.installed-only"}),
            ({"intent": "audit", "mode": "local-retrieval", "owner_profile": "structural-engineer",
              "readers": ["cad-expert"]}, {"owner.by-decision", "reader.by-format"}),
            ({"intent": "audit", "mode": "local-retrieval", "owner_profile": "mechanical-engineer",
              "readers": ["drawing"], "skills": ["feature-tolerances"]},
             {"owner.by-decision", "reader.by-format", "tolerance.by-feature"}),
            ({"intent": "audit", "mode": "local-retrieval", "reason": "explicit-review-owner",
              "owner_profile": "software-engineer", "subject": "the architect profile",
              "next_action": "Preserve the named profile as the review subject."},
             {"owner.explicit", "subject.preserved"}),
            ({"intent": "retrieval", "mode": "local-retrieval", "evidence_obligation": "project archive"},
             {"archive.read-only"}),
            ({"intent": "audit", "mode": "local-retrieval", "evidence_obligation": "review scope"},
             {"evidence.by-scope"}),
        ]
        for route, expected in cases:
            with self.subTest(route=route):
                fields, obligations = workflow.route_fields(route)
                self.assertEqual(obligations, expected)
                self.assertEqual(workflow.score({"E": sorted(expected), "P": [], "F": []}, obligations)["missing"], [])

        wrong_scope = {"intent": "status", "mode": "read-only", "evidence_obligation": "project archive"}
        self.assertNotIn("status.receipts-only", workflow.route_fields(wrong_scope)[1])
        no_reader = {"intent": "audit", "mode": "local-retrieval", "owner_profile": "mechanical-engineer",
                     "skills": ["feature-tolerances"]}
        fields, obligations = workflow.route_fields(no_reader)
        self.assertEqual(obligations, {"owner.by-decision", "tolerance.by-feature"})
        self.assertNotIn("reader.drawing", fields)
        no_subject = {"intent": "audit", "mode": "local-retrieval", "reason": "explicit-review-owner",
                      "owner_profile": "software-engineer", "next_action": "Review the supplied profile."}
        self.assertNotIn("subject.preserved", workflow.route_fields(no_subject)[1])

    def test_expectations_do_not_manufacture_observations(self):
        prompt = {"case_id": "chat", "adapter": "hook", "input": {"prompt": "hello"}}
        good = observe(prompt, obligations=(["chat.no-route"], [], []))
        bad = observe(prompt, obligations=(["archive.read-only"], [], ["chat.no-route"]),
                      evidence_reads=(["archive.file"], [], []), effects=(["archive.write"], [], []))
        self.assertEqual([good["state"], bad["state"]], ["DONE", "FAILED"])
        self.assertEqual(good["actual_result"], {})
        for key in ("actual_result", "actual_calls", "effects"):
            self.assertEqual(good[key], bad[key])
        self.assertEqual(good["actual_calls"], ["eng_sk.hook", "harness.prompt_route"])
        self.assertEqual(bad["scores"]["obligations"]["O"], ["chat.no-route"])
        self.assertEqual(bad["scores"]["obligations"]["forbidden"], ["chat.no-route"])
        self.assertEqual(bad["scores"]["evidence_reads"]["O"], [])
        self.assertEqual(bad["scores"]["effects"]["O"], [])
        self.assertIsNone(bad["first_correct_visible_result"])

    def test_coverage_unavailable_has_no_score_and_empty_denominators_are_explicit(self):
        unknown = observe({"case_id": "private", "adapter": "unknown",
                           "prerequisite": "Owner must supply the original drawing."})
        self.assertEqual(unknown["state"], "UNKNOWN")
        self.assertEqual(unknown["prerequisite"], "Owner must supply the original drawing.")
        self.assertEqual(unknown["actual_calls"], [])
        self.assertIsNone(unknown["scores"])
        empty = workflow.score({"E": [], "P": ["optional"], "F": []}, set())
        self.assertEqual((empty["recall"], empty["precision"]), (1, 1))
        self.assertEqual((empty["recall_denominator"], empty["precision_denominator"]), (0, 0))

    def test_precision_recall_and_violations_use_distinct_sets(self):
        result = workflow.score({"E": ["required", "missing"], "P": ["optional", "absent"], "F": ["forbidden"]},
                              {"required", "optional", "forbidden", "unlisted"})
        self.assertEqual((result["recall_numerator"], result["recall_denominator"]), (1, 2))
        self.assertEqual((result["precision_numerator"], result["precision_denominator"]), (2, 4))
        self.assertEqual((result["recall"], result["precision"]), (0.5, 0.5))
        self.assertEqual(result["missing"], ["missing"])
        self.assertEqual(result["forbidden"], ["forbidden"])
        self.assertEqual(result["unlisted"], ["unlisted"])

    def test_partial_coverage_does_not_infer_observed_counts(self):
        data = {"prompt": "こんにちは"}
        partial = {"sources": {"checked": 1, "requested": 2, "unit": "drawings"},
                   "records": {"checked": 2, "requested": 3, "unit": "pages"}}
        result = observe({"case_id": "utf8", "adapter": "hook", "input": data, "coverage": partial},
                         obligations=(["chat.no-route"], [], []))
        self.assertEqual(result["coverage"], {"supplied": partial,
                                              "observed": {"sources": None, "records": None}})

    def test_pipeline_coverage_uses_the_rendered_row(self):
        cases, expected = workflow.load_fixture()
        case = next(case for case in cases if case["case_id"] == "partial-page-coverage")
        case["coverage"]["records"]["checked"] = 1
        result = workflow.observe_case(case, expected["partial-page-coverage"])
        self.assertEqual(result["coverage"]["supplied"]["records"]["checked"], 1)
        self.assertEqual(result["coverage"]["observed"], {
            "sources": {"checked": 1, "requested": 2, "unit": "documents"},
            "records": {"checked": 2, "requested": 3, "unit": "pages"},
        })

    def test_fixed_adapters_reject_fixture_commands_and_paths(self):
        self.assertEqual(set(workflow.ADAPTERS), {"hook", "lifecycle", "report", "catalog", "launcher"})
        invalid = [
            {"adapter": "shell", "input": {"command": "echo x"}},
            {"adapter": "launcher", "input": {"operation": "echo x"}},
            {"adapter": "launcher", "input": {"operation": "status", "command": "echo x"}},
            {"adapter": "catalog", "input": {"operation": "list_kbs", "path": "../data"}},
            {"adapter": "hook", "input": {"prompt": "/eng_sk_status"}},
            {"adapter": "lifecycle", "input": {"source": "startup", "path": "../project"}},
        ]
        for data in invalid:
            with self.subTest(data=data):
                result = observe({"case_id": "bad-case", **data})
                self.assertEqual(result["failure_kind"], "case-error")
                self.assertEqual(result["actual_calls"], [])
                self.assertIn("bad-case", result["reason"])

    def test_read_only_hook_records_an_unexpected_write(self):
        prompt = {"case_id": "observe-write", "adapter": "hook", "input": {"prompt": "hello"}}
        original = workflow.invoke

        def write_and_invoke(store, action, payload, **arguments):
            (store.project / "unexpected.json").write_text("{}")
            return original(store, action, payload, **arguments)

        with patch.object(workflow, "invoke", side_effect=write_and_invoke):
            result = observe(prompt, obligations=(["chat.no-route"], [], []),
                             effects=([], [], ["write.unauthorized"]))
        self.assertEqual(result["effects"], ["write.unauthorized"])
        self.assertEqual(result["scores"]["effects"]["forbidden"], ["write.unauthorized"])

    def test_output_predicates_cannot_claim_evidence_or_effects(self):
        for category in ("evidence_reads", "effects"):
            with self.subTest(category=category):
                case = {"case_id": "forged", "adapter": "hook", "input": {"prompt": "hello"},
                        "checks": [{"category": category, "id": "test.id", "pointer": "", "equals": {}}]}
                result = observe(case)
                self.assertEqual(result["failure_kind"], "case-error")
                self.assertIn("check source cannot support this category", result["reason"])

    def test_disabled_hook_does_not_dispatch_and_fixed_status_still_works(self):
        disabled = observe({"case_id": "disabled", "adapter": "hook",
                            "input": {"prompt": "Load mechanical engineer", "disabled": True}},
                           obligations=(["hook.disabled"], [], []))
        status = observe({"case_id": "status", "adapter": "launcher", "input": {"operation": "status"}})
        self.assertEqual(disabled["state"], "DONE")
        self.assertEqual(disabled["actual_calls"], ["eng_sk.hook"])
        self.assertEqual(status["actual_calls"], ["eng_sk.control.status"])
        self.assertEqual(status["state"], "DONE")

    def test_interrupted_writer_retains_prior_output_and_retries_same_identity_once(self):
        case = {"case_id": "writer", "adapter": "launcher",
                "input": {"operation": "interrupted-writer", "request_id": "test-writer"}}
        result = observe(
            case,
            obligations=(["recovery.same-request"], [], []),
            evidence_reads=(["prepared.receipt", "target.digest", "independent.result"], [], []),
            visible_fact_fields=(["target.preserved", "independent.readable", "retry.same-id"], [],
                                 ["completion.false"]),
            effects=(["retry.same-id"], ["fixture.commit"], ["write.partial", "write.unauthorized"]),
        )
        self.assertEqual(result["state"], "DONE", result)
        self.assertEqual(result["actual_calls"], ["eng_sk.stage", "eng_sk.activate", "eng_sk.prepare",
                                                   "harness.run", "eng_sk.resume"])
        self.assertEqual(result["retries"], 1)
        self.assertEqual(result["actual_result"]["request_id"], "test-writer")
        self.assertEqual(result["effects"], ["fixture.commit", "retry.same-id"])
