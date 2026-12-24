import unittest

from harness import operations
from harness.decisions import produce_characteristic_delivery
from harness.reporting import grouped_delivery


class CharacteristicDecisionTests(unittest.TestCase):
    def test_mixed_assessment_delivers_independent_characteristic_decisions(self):
        investigation = {"claims": [
            {"id": "c2", "value": 10, "unit": "mm", "source":
             {"kb": "fixture", "kind": "passage", "id": "p2", "locator": "Page 5"}},
            {"id": "c1", "value": "observed interference", "source":
             {"kb": "fixture", "kind": "passage", "id": "p1", "locator": "Page 4"}},
            {"id": "travel", "value": 1, "unit": "mm", "applicability":
             {"scope": "pin-bore", "conditions": "assembly state"}, "source":
             {"kb": "fixture", "kind": "drawing", "id": "d1", "locator": "Detail A", "revision": "A"}},
            {"id": "method", "value": "de-burr bearing edge", "use": "method_only",
             "applicability": {"scope": "pin-bore", "conditions": "assembly state"}, "source":
             {"kb": "fixture", "kind": "procedure", "id": "m1", "locator": "Step 2", "revision": "A"}},
            {"id": "heated", "value": "exceeds rating", "use": "observation",
             "applicability": {"scope": "pin-bore", "conditions": "assembly state"}, "source":
             {"kb": "fixture", "kind": "test", "id": "h1", "locator": "Cycle 3", "revision": "A"}},
            {"id": "constraint", "value": "bearing land remains intact",
             "applicability": {"scope": "pin-bore", "conditions": "assembly state"}, "source":
             {"kb": "fixture", "kind": "drawing", "id": "d1", "locator": "Detail B", "revision": "A"}},
        ]}
        assessment = {"characteristics": [
            {"id": "fit", "subject": "pin", "function": "fit bore", "scope": "pin-bore",
             "scope_role": "target", "verdict": "FAIL", "evidence_status": "complete",
             "action": "relieve interference", "identity": "part-A", "conditions": "assembly state",
             "claim_ids": ["c1"], "requirement": "free assembly", "deviation": "interference",
             "consequence": "assembly cannot seat", "method": "de-burr bearing edge",
             "interfaces": "bearing land", "check": "verify free seating",
             "alternatives": [{"name": "de-burr bearing edge", "method": "de-burr bearing edge",
                               "claim_ids": ["travel", "method", "constraint"],
                               "method_claim_id": "method", "feasible": True, "supported": True},
                              {"name": "heat fit", "feasible": False, "reason": "thermal limit",
                               "constraint_claim_ids": ["heated"], "claim_ids": ["heated"],
                               "constraint_checks": {"heated": "within rating"},
                               "constraint_rationale": "Heat must preserve the bearing rating."}],
             "recommendation": "de-burr", "retain": ["nominal diameter"],
             "continuation": "inspect the mating bore"},
            {"id": "nominal", "subject": "pin", "function": "provide nominal size", "scope": "pin",
             "scope_role": "target", "verdict": "PASS", "evidence_status": "complete",
             "action": "retain", "identity": "part-A", "conditions": "nominal condition",
             "claim_ids": ["c2"]},
            {"id": "tol", "subject": "mating bore", "function": "control fit", "scope": "bore",
             "scope_role": "target", "verdict": "UNKNOWN", "evidence_status": "incomplete",
             "action": "hold tolerance transfer", "identity": "part-A", "conditions": "fit condition",
             "missing_facts": [{"fact": "bore tolerance", "decision": "fit classification",
                                "impact": "fit only"}]},
            {"id": "conflict", "subject": "bearing land", "function": "locate pin", "scope": "land",
             "scope_role": "target", "verdict": "CONFLICT", "evidence_status": "conflict",
             "action": "review conflicting conditions", "identity": "part-A", "conditions": "conflicting conditions",
             "conflict": "source conditions differ"},
        ]}
        records = produce_characteristic_delivery(investigation, assessment)
        delivery = grouped_delivery(records)
        self.assertEqual(len(delivery["occurrences"]), 4)
        self.assertEqual(len(delivery["proposals"]), 1)
        self.assertEqual(delivery["proposals"][0]["method"], "de-burr bearing edge")
        self.assertEqual(delivery["occurrences"][0]["evidence"][0]["claim"], "observed interference")
        self.assertEqual(delivery["occurrences"][1]["action"], "retain")
        self.assertEqual(records[1]["evidence"][0]["claim"], "10 mm")
        assessment["characteristics"][1]["claim_ids"] = ["missing"]
        self.assertEqual(produce_characteristic_delivery(investigation, assessment)[1]["verdict"], "UNKNOWN")
        self.assertTrue(any(gap["fact"] == "bore tolerance" for gap in delivery["gaps"]))
        self.assertEqual(delivery["conflicts"][0]["detail"], "source conditions differ")


class FunctionalQuestionPreparationTests(unittest.TestCase):
    def active(self, decision_type="design", groups=None):
        return {"investigation": {"decision_type": decision_type, "required_groups": groups or [
            {"id": "range", "question_id": "Q-range", "scope": "sensing-port",
             "affects": "measure pressure"},
            {"id": "closure", "question_id": "Q-closure", "scope": "sensing-port",
             "affects": "measure pressure"},
            {"id": "leakage", "question_id": "Q-leakage", "scope": "sensing-port",
             "affects": "isolate flow"},
        ]}}

    def functional(self, function="measure pressure", interface="sensing-port"):
        return {"conditions": {"function": function, "interface": interface}}

    def test_normal_empty_questions_derive_each_mapped_check(self):
        rows = operations.select_functional_questions(
            {"questions": []}, self.active(), self.functional())
        self.assertEqual([row["id"] for row in rows], ["Q-range", "Q-closure"])
        self.assertEqual([row["evidence_requirement"] for row in rows], ["range", "closure"])

    def test_normal_partial_questions_preserve_answer_and_fill_only_omission(self):
        supplied = {"id": "Q-range", "evidence_requirement": "range",
                    "question": "What pressure range applies?", "answer": "0 to 4 bar",
                    "evidence_pins": ["P-range"]}
        rows = operations.select_functional_questions(
            {"questions": [supplied]}, self.active(), self.functional())
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["answer"], "0 to 4 bar")
        self.assertEqual(rows[0]["evidence_pins"], ["P-range"])
        self.assertNotIn("origin", rows[0])
        self.assertEqual(rows[1]["evidence_requirement"], "closure")
        self.assertEqual(supplied["origin"] if "origin" in supplied else None, None)

    def test_normal_factual_question_stays_exact(self):
        exact = [{"id": "Q-ID", "question": "What is the port identifier?", "answer": "P2"}]
        rows = operations.select_functional_questions(
            {"questions": exact}, self.active("factual"), self.functional())
        self.assertEqual(rows, exact)

    def test_failure_missing_interface_does_not_transfer_another_duty(self):
        rows = operations.select_functional_questions(
            {"questions": []}, self.active(), {"conditions": {"function": "measure pressure"}})
        self.assertEqual(rows, [])

    def test_failure_wrong_duty_does_not_use_sensing_questions(self):
        rows = operations.select_functional_questions(
            {"questions": [{"id": "Q-range", "evidence_requirement": "range"}]},
            self.active(), self.functional("isolate flow"))
        self.assertEqual([row["evidence_requirement"] for row in rows], ["leakage"])
        self.assertEqual([row["id"] for row in rows], ["Q-leakage"])

    def test_failure_expected_check_missing_from_operation_is_scoped_gap(self):
        functional = {"question_coverage": [
            {"question_id": "Q-range", "evidence_requirement": "range"},
            {"question_id": "Q-closure", "evidence_requirement": "closure"},
        ]}
        operations.record_functional_question_coverage(functional, {"required_evidence": [
            {"id": "range", "status": "PASS", "provisions": [{"pin": "P-range"}]},
        ]})
        self.assertEqual(functional["question_coverage"][0]["status"], "PASS")
        self.assertEqual(functional["question_coverage"][0]["evidence_pins"], ["P-range"])
        self.assertEqual(functional["question_coverage"][1]["status"], "NOT_RUN")
        self.assertEqual(functional["scoped_gaps"], [{"question_id": "Q-closure",
                         "evidence_requirement": "closure", "status": "NOT_RUN",
                         "gap": "expected evidence requirement absent from operation result"}])

    def test_edge_repeated_question_wording_keeps_distinct_evidence_ids(self):
        groups = [
            {"id": "opening", "question_id": "Q-A", "scope": "joint", "affects": "retain pin"},
            {"id": "engagement", "question_id": "Q-B", "scope": "joint", "affects": "retain pin"},
        ]
        rows = operations.select_functional_questions(
            {"questions": []}, self.active(groups=groups),
            {"conditions": {"function": "retain pin", "interface": "joint"}})
        self.assertEqual([(row["id"], row["evidence_requirement"]) for row in rows],
                         [("Q-A", "opening"), ("Q-B", "engagement")])

    def test_edge_failed_evidence_preserves_pass_and_names_local_reason(self):
        functional = {"question_coverage": [
            {"question_id": "Q-range", "evidence_requirement": "range"},
            {"question_id": "Q-closure", "evidence_requirement": "closure"},
        ]}
        operations.record_functional_question_coverage(functional, {"required_evidence": [
            {"id": "range", "status": "PASS", "provisions": [{"pin": "P-range"}]},
            {"id": "closure", "status": "UNKNOWN", "reason": "source unreadable", "provisions": []},
        ]})
        self.assertEqual([row["status"] for row in functional["question_coverage"]], ["PASS", "UNKNOWN"])
        self.assertEqual(functional["scoped_gaps"][0]["gap"], "source unreadable")

    def test_edge_one_question_id_retains_each_expected_evidence_group(self):
        groups = [
            {"id": "face", "question_id": "Q-interface", "scope": "joint", "affects": "retain pin"},
            {"id": "travel", "question_id": "Q-interface", "scope": "joint", "affects": "retain pin"},
        ]
        context, _ = operations.prepare_functional_context(
            {"conditions": {"function": "retain pin", "interface": "joint"},
             "questions": [{"id": "Q-interface", "evidence_requirement": "face",
                            "question": "Does the interface engage?"}]},
            self.active(groups=groups), {}, {})
        self.assertEqual([(row["id"], row["evidence_requirement"]) for row in context["questions"]],
                         [("Q-interface", "face"), ("Q-interface", "travel")])
        self.assertEqual([row["origin"] for row in context["question_coverage"]], ["prepared", "derived"])

    def test_edge_follow_up_checks_enter_expected_coverage(self):
        context, _ = operations.prepare_functional_context(
            {"conditions": {"function": "retain pin", "interface": "joint",
                            "mating_faces": "A/B"}},
            self.active(groups=[]), {}, {})
        self.assertEqual(context["follow_up"][0]["id"], "verify-mating_faces")
        missing, follow_up = context["question_coverage"]
        self.assertTrue(missing["missing_procedure"])
        self.assertEqual(follow_up["question_id"], "verify-mating_faces")
        self.assertEqual(follow_up["evidence_requirement"], "verify-mating_faces")
        self.assertEqual(follow_up["origin"], "follow_up")
        operations.record_functional_question_coverage(context, {"required_evidence": []})
        self.assertEqual([row["status"] for row in context["scoped_gaps"]], ["NOT_RUN", "NOT_RUN"])

    def test_failure_pass_without_pinned_evidence_is_not_answered(self):
        functional = {"question_coverage": [
            {"question_id": "Q-range", "evidence_requirement": "range"},
        ]}
        operations.record_functional_question_coverage(functional, {"required_evidence": [
            {"id": "range", "status": "PASS", "provisions": []},
        ]})
        self.assertEqual(functional["question_coverage"][0]["status"], "UNKNOWN")
        self.assertEqual(functional["scoped_gaps"][0]["gap"], "PASS evidence row has no pinned provision")
        evidence = {"required_evidence": [{"id": "range", "status": "PASS", "provisions": []}]}
        operations.record_functional_question_coverage(functional, evidence)
        with self.assertRaisesRegex(ValueError, "unresolved scoped checks"):
            operations.required_pins({}, evidence)


if __name__ == "__main__":
    unittest.main()


class ScopedLimits(unittest.TestCase):
    def setUp(self):
        basis = dict(scope="joint", conditions="cold")
        self.parts = []
        for key, value in (("face", 0.8), ("max", 0.6), ("travel", 0.3), ("method", "Move the stop.")):
            method = key == "method"
            claim = dict(id=key, value=value, use="method_only" if method else "numeric",
                         applicability=basis, quantity="clearance", unit="mm",
                         datum="joint-axis", conditions="cold",
                         source=dict(locator=key, digest="a"*64, revision=2))
            self.parts.append(dict(claims=[claim], disposition=dict(conflicts=[]), transfer=dict(
                numeric=dict(status="NONE" if method else "AVAILABLE", claim_ids=[] if method else [key]),
                method=dict(status="AVAILABLE" if method else "NONE", claim_ids=[key] if method else []))))
        constraint = dict(id="constraint", value="shoulder preserved", applicability=basis,
                          source=dict(locator="constraint", digest="b"*64, revision=2))
        self.parts.append(dict(claims=[constraint], disposition=dict(conflicts=[]), transfer=dict(
            numeric=dict(status="NONE", claim_ids=[]), method=dict(status="NONE", claim_ids=[]))))
        self.adjust = dict(name="stop", travel="travel", method="method", requires=dict(material="steel"),
                           constraint_claim_ids=["constraint"], direction="reduce", one_to_one=True,
                           compatible=True)
        self.row = dict(id="fit", identity="A", subject="clearance", function="retain", scope_role="target",
                        consequence="Loss of capture.", check="Measure again.", interfaces="Keep the shoulder.",
                        limit_check=dict(observed="face", limit="max", bound="maximum", unit="mm",
                                         application=dict(material="steel"), adjustments=[self.adjust]), **basis)

    def evaluate(self):
        from harness.decisions import combine_investigations
        return produce_characteristic_delivery(combine_investigations(self.parts),
                                               dict(characteristics=[self.row]))[0]

    def test_normal_1_supported_adjustment_uses_sourced_method_and_constraint(self):
        record = self.evaluate()
        self.assertEqual(record["method"], "Move the stop. Target adjustment 0.2 mm.")
        self.assertIn("0.2 mm", record["action"])
        self.assertEqual(record["recommendation"]["alternative"], "stop")
        self.assertTrue({"travel", "method", "constraint"}.issubset(
            {row["locator"] for row in record["evidence"]}))

    def test_normal_2_uncertainty_outside_limit_sizes_adjustment_to_worst_case(self):
        self.row["limit_check"]["uncertainty"] = {"lower": 0.02, "upper": 0.05, "unit": "mm"}
        record = self.evaluate()
        self.assertEqual(record["verdict"], "FAIL")
        self.assertIn("0.25 mm", record["action"])

    def test_normal_3_non_target_boundary_keeps_supported_finding_without_method(self):
        self.row["scope_role"] = "boundary"
        record = self.evaluate()
        self.assertEqual(record["verdict"], "FAIL")
        self.assertNotIn("recommendation", record)
        self.assertIn("boundary condition", record["action"])

    def test_failure_1_uncertainty_crossing_limit_keeps_point_and_opens_verdict(self):
        self.row["limit_check"]["uncertainty"] = {"lower": 0.1, "upper": 0.1, "unit": "mm"}
        self.parts[0]["claims"][0]["value"] = 0.59
        record = self.evaluate()
        self.assertEqual(record["verdict"], "UNKNOWN")
        self.assertEqual(record["point_verdict"], "PASS")
        self.assertIn("Point assessment PASS is retained", record["missing_facts"][-1]["impact"])

    def test_failure_2_datum_mismatch_blocks_numeric_comparison(self):
        self.parts[1]["claims"][0]["datum"] = "remote-face"
        self.assertEqual(self.evaluate()["verdict"], "UNKNOWN")

    def test_failure_3_caller_feasibility_flags_without_constraint_evidence_do_not_select(self):
        self.adjust.pop("constraint_claim_ids")
        record = self.evaluate()
        self.assertEqual(record["verdict"], "FAIL")
        self.assertNotIn("recommendation", record)

    def test_edge_equal_feasible_alternatives_leave_tie_order_independent(self):
        second = dict(self.adjust, name="second stop")
        self.row["limit_check"]["adjustments"].append(second)
        first = self.evaluate()
        self.row["limit_check"]["adjustments"].reverse()
        reversed_record = self.evaluate()
        self.assertEqual(first["conflict"], reversed_record["conflict"])
        self.assertNotIn("method", first)
        self.assertNotIn("method", reversed_record)

    def test_edge_owner_reservation_blocks_method_selection(self):
        self.row["owner_reserved"] = True
        record = self.evaluate()
        self.assertEqual(record["verdict"], "FAIL")
        self.assertEqual(record["conflict"], "The owner reserved method selection.")
        self.assertNotIn("method", record)

    def test_edge_changed_application_condition_invalidates_adjustment_only(self):
        self.adjust["requires"]["material"] = "wood"
        record = self.evaluate()
        self.assertEqual(record["verdict"], "FAIL")
        self.assertNotIn("recommendation", record)
        self.assertTrue(record["evidence"])


    def test_failure_4_condition_mismatch_blocks_numeric_comparison(self):
        self.parts[0]["claims"][0]["conditions"] = "hot"
        self.assertEqual(self.evaluate()["verdict"], "UNKNOWN")

    def test_failure_5_quantity_mismatch_blocks_numeric_comparison(self):
        self.parts[0]["claims"][0]["quantity"] = "axial travel"
        self.assertEqual(self.evaluate()["verdict"], "UNKNOWN")

    def test_failure_6_method_text_without_typed_method_claim_is_not_selected(self):
        self.parts[3]["claims"][0].pop("use")
        record = self.evaluate()
        self.assertEqual(record["verdict"], "FAIL")
        self.assertNotIn("method", record)

    def test_edge_point_equal_to_maximum_passes(self):
        self.parts[0]["claims"][0]["value"] = 0.6
        record = self.evaluate()
        self.assertEqual(record["verdict"], "PASS")
        self.assertNotIn("point_verdict", record)

    def test_edge_asymmetric_uncertainty_allows_larger_lower_bound(self):
        self.row["limit_check"]["uncertainty"] = {"lower": 0.08, "upper": 0.01, "unit": "mm"}
        record = self.evaluate()
        self.assertEqual(record["verdict"], "FAIL")
        self.assertIn("0.21 mm", record["action"])

    def test_edge_nonfinite_uncertainty_leaves_limit_open(self):
        self.row["limit_check"]["uncertainty"] = {"lower": "NaN", "upper": 0.01, "unit": "mm"}
        self.assertEqual(self.evaluate()["verdict"], "UNKNOWN")

    def test_edge_caller_policy_text_does_not_break_a_method_tie(self):
        second = dict(self.adjust, name="second stop")
        self.row["limit_check"]["adjustments"].append(second)
        self.row["selected_alternative"] = "stop"
        self.row["selection_policy"] = "choose the first option"
        record = self.evaluate()
        self.assertIn("multiple feasible", record["conflict"])
        self.assertNotIn("method", record)

    def test_edge_unrelated_missing_fact_does_not_erase_supported_method(self):
        self.row["missing_facts"] = [{"fact": "production batch size", "decision": "planning",
                                      "impact": "production quantity only"}]
        record = self.evaluate()
        self.assertEqual(record["verdict"], "FAIL")
        self.assertEqual(record["method"], "Move the stop. Target adjustment 0.2 mm.")
        self.assertEqual(record["evidence_status"], "incomplete")

    def test_failure_7_method_claim_without_revision_or_digest_is_not_selected(self):
        self.parts[3]["claims"][0]["source"].pop("digest")
        self.parts[3]["claims"][0]["source"].pop("revision")
        record = self.evaluate()
        self.assertEqual(record["verdict"], "FAIL")
        self.assertNotIn("method", record)

    def test_edge_crossing_uncertainty_preserves_point_failure(self):
        self.row["limit_check"]["uncertainty"] = {"lower": 0.1, "upper": 0.1, "unit": "mm"}
        self.parts[0]["claims"][0]["value"] = 0.65
        record = self.evaluate()
        self.assertEqual(record["verdict"], "UNKNOWN")
        self.assertEqual(record["point_verdict"], "FAIL")
    def test_limit_boundaries_and_disputed_support_across_domains(self):
        from copy import deepcopy
        from harness.decisions import combine_investigations
        for scope, quantity, unit, condition, bound, limit, method in (
                ("groove", "depth", "mm", "dry", "minimum", 0.02, "Lower the groove floor."),
                ("timer", "delay", "ms", "under load", "maximum", 80, "Reduce the retry delay."),
                ("dial", "offset", "Pa", "zero reference", "maximum", 0, "Change the offset.")):
            with self.subTest(scope=scope):
                basis = dict(scope=scope, conditions=condition)
                parts = deepcopy(self.parts)
                for block in parts:
                    claim, = block["claims"]
                    claim.update(applicability=basis, unit=unit, quantity=quantity, datum=scope, conditions=condition,
                                 source=dict(id=scope, locator=scope+"/"+claim["id"], revision="R-3"))
                face, upper, travel, procedure, constraint = [p["claims"][0] for p in parts]
                upper["value"] = limit
                procedure["value"] = method
                constraint["value"] = f"Preserve {condition}"
                travel["value"] = 0.01
                spec = dict(observed="face", limit="max", bound=bound, unit=unit, application=dict(state=condition),
                            adjustments=[dict(self.adjust, requires=dict(state=condition),
                                              direction="reduce" if bound=="maximum" else "increase")])
                row = dict(self.row, **basis, limit_check=spec, subject=quantity)
                def assess():
                    return produce_characteristic_delivery(combine_investigations(parts), dict(characteristics=[row]))[0]
                sign = 1 if bound == "maximum" else -1
                for delta, verdict in [(-0.01,"PASS"), (0,"PASS"), (0.01,"FAIL")]:
                    face["value"] = round(limit + sign * delta, 4)
                    result = assess()
                    self.assertEqual(result["verdict"], verdict)
                    self.assertEqual("method" in result, verdict == "FAIL")
                self.assertIn(method, result["method"])
                travel["value"] = 0.00999
                self.assertNotIn("method", assess())
                travel["value"] = 0.01
                for field, wrong in (("datum","different"), ("conditions","incompatible"),
                                      ("quantity","unrelated"), ("unit","other")):
                    previous, travel[field] = travel[field], wrong
                    result = assess()
                    self.assertEqual(result["verdict"], "FAIL")
                    self.assertNotIn("method", result)
                    travel[field] = previous
                constraint["compatible"] = False
                self.assertNotIn("method", assess())
                del constraint["compatible"]
                spec["adjustments"][0]["constraint_claim_ids"] = ["method"]
                self.assertNotIn("method", assess())
                spec["adjustments"][0]["constraint_claim_ids"] = ["constraint"]
                for unknown in (None, {}, dict(lower=0,upper=0.1,unit="wrong"), dict(lower=-1,upper=0,unit=unit)):
                    spec["uncertainty"] = unknown
                    self.assertEqual(assess()["verdict"], "UNKNOWN")
                spec["uncertainty"] = dict(lower=0.01, upper=0.01, unit=unit)
                for delta, verdict in ((-0.01,"PASS"),(0,"UNKNOWN"),(0.01,"UNKNOWN"),(0.01001,"FAIL")):
                    face["value"] = round(limit+sign*delta, 6)
                    self.assertEqual(assess()["verdict"], verdict)
                del spec["uncertainty"]
                face["value"] = None
                self.assertEqual(assess()["verdict"], "UNKNOWN")
                face["value"] = limit
                parts[0]["evidence_handoff"] = [dict(group_id=scope, coverage="INCOMPLETE")]
                face["evidence_group"] = scope
                self.assertEqual(assess()["verdict"], "UNKNOWN")

    def test_job(self):
        import json
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from harness import operations, comparison
        context, _ = operations.prepare_functional_context(
            dict(conditions=dict(interface="joint", function="retain", mating_faces="faces A/B")),
            dict(investigation=dict(decision_type="design")), {}, {})
        self.assertIn("retain", context["questions"][0]["question"])
        self.assertEqual(len(context["follow_up"]), 1)

        def investigate(req):
            return dict(req, work_revision="R", investigations=self.parts, functional_context=context,
                        assessments=dict(characteristics=[self.row]), survey=dict(units="mm", images={"a.png":"a"*64}))

        def write(path, rev, findings):
            path.write_text(findings["delivery"][0]["action"])
            return rev

        with TemporaryDirectory() as d:
            path = Path(d)/"README.md"
            result = comparison.investigate_and_compare(
                dict(request_id="fit", original_request="Check clearance."), path, investigate, write, revision="R")
            self.assertNotIn("error", result["pipeline"])
            self.assertEqual(result["proposals"], 1)
            self.assertEqual(result["questions"], 2)
            self.assertEqual([q["id"] for q in result["question_groups"][0]["questions"]],
                             [q["id"] for q in context["questions"] + context["follow_up"]])
            self.assertEqual(result["pipeline"]["literal_omissions"], [])
            self.assertIn("a.png", path.with_suffix(".pipeline.md").read_text())
            self.assertEqual(json.loads((path.parent/"result.json").read_text())["delivery"][0]["verdict"], "FAIL")


class IndependentMethodEvidenceTests(unittest.TestCase):
    def run_case(self, subject, function, source_id, finding, method, constraint):
        investigation = {"claims": [
            {"id": "finding", "value": finding, "use": "numeric",
             "applicability": {"scope": source_id, "conditions": "test state"}, "source":
             {"kind": "fixture", "id": source_id, "locator": "observation", "revision": "A"}},
            {"id": "method", "value": method, "use": "method_only",
             "applicability": {"scope": source_id, "conditions": "test state"}, "source":
             {"kind": "fixture", "id": source_id, "locator": "method", "revision": "A"}},
            {"id": "constraint", "value": constraint, "use": "numeric",
             "applicability": {"scope": source_id, "conditions": "test state"}, "source":
             {"kind": "fixture", "id": source_id, "locator": "constraint", "revision": "A"}},
        ]}
        assessment = {"characteristics": [{
            "id": source_id, "subject": subject, "function": function, "scope": source_id,
            "scope_role": "target", "verdict": "FAIL", "evidence_status": "complete",
            "action": "correct the finding", "identity": source_id, "conditions": "test state",
            "claim_ids": ["finding"], "requirement": "required behavior", "deviation": finding,
            "consequence": "function lost", "interfaces": "preserve interface", "check": "repeat check",
            "alternatives": [{"name": method, "claim_ids": ["method", "constraint"],
                              "method_claim_id": "method", "feasible": True, "supported": True}],
        }]}
        return produce_characteristic_delivery(investigation, assessment)[0]

    def test_normal_1_mechanical_adjustment_has_its_own_sourced_method(self):
        record = self.run_case("latch travel", "retain closure", "mechanical-a",
                               "travel short", "shim stop", "minimum clearance retained")
        self.assertEqual(record["method"], "shim stop")
        self.assertEqual(record["verdict"], "FAIL")

    def test_normal_2_software_correction_has_its_own_sourced_method(self):
        record = self.run_case("retry handling", "recover request", "software-b",
                               "retry duplicates effect", "deduplicate by event identity", "stored receipt preserved")
        self.assertEqual(record["method"], "deduplicate by event identity")
        self.assertEqual(record["evidence"][1]["source"], ":fixture:software-b")

    def test_normal_3_measurement_procedure_has_its_own_sourced_method(self):
        record = self.run_case("bore inspection", "measure diameter", "measurement-c",
                               "reading lacks datum", "register gauge at datum A", "calibration current")
        self.assertEqual(record["method"], "register gauge at datum A")
        self.assertEqual(record["recommendation"]["alternative"], "register gauge at datum A")
