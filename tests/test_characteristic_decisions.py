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
        ]}
        assessment = {"characteristics": [
            {"id": "fit", "subject": "pin", "function": "fit bore", "scope": "pin-bore",
             "scope_role": "target", "verdict": "FAIL", "evidence_status": "complete",
             "action": "relieve interference", "identity": "part-A", "conditions": "assembly state",
             "claim_ids": ["c1"], "requirement": "free assembly", "deviation": "interference",
             "consequence": "assembly cannot seat", "method": "de-burr bearing edge",
             "interfaces": "bearing land", "check": "verify free seating",
             "alternatives": [{"name": "de-burr bearing edge", "method": "de-burr bearing edge",
                               "feasible": True, "supported": True},
                              {"name": "heat fit", "feasible": False, "reason": "thermal limit"}],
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
        self.assertEqual(context["question_coverage"], [{"question_id": "verify-mating_faces",
                         "evidence_requirement": "verify-mating_faces", "origin": "follow_up"}])
        operations.record_functional_question_coverage(context, {"required_evidence": []})
        self.assertEqual(context["scoped_gaps"][0]["status"], "NOT_RUN")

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
            claim = dict(id=key, value=value, applicability=basis, quantity="clearance", unit="mm",
                         source=dict(locator=key, digest="a"*64, revision=2))
            self.parts.append(dict(claims=[claim], disposition=dict(conflicts=[]), transfer=dict(
                numeric=dict(status="NONE" if method else "AVAILABLE", claim_ids=[] if method else [key]),
                method=dict(status="AVAILABLE" if method else "NONE", claim_ids=[key] if method else []))))
        self.adjust = dict(name="stop", travel="travel", method="method", requires=dict(material="steel"),
                           direction="reduce", one_to_one=True, compatible=True)
        self.row = dict(id="fit", identity="A", subject="clearance", function="retain", scope_role="target",
                        consequence="Loss of capture.", check="Measure again.", interfaces="Keep the shoulder.",
                        limit_check=dict(observed="face", limit="max", bound="maximum", unit="mm",
                                         application=dict(material="steel"), adjustments=[self.adjust]), **basis)

    def evaluate(self):
        from harness.decisions import combine_investigations
        return produce_characteristic_delivery(combine_investigations(self.parts),
                                               dict(characteristics=[self.row]))[0]

    def test_decisions(self):
        record = self.evaluate()
        self.assertIn("0.2 mm", record["method"])
        self.assertEqual(record["evidence"][0]["digest"], "a"*64)
        self.row["owner_reserved"] = True
        self.assertNotIn("method", self.evaluate())
        self.row.pop("owner_reserved")
        self.adjust["requires"]["material"] = "wood"
        self.assertNotIn("recommendation", self.evaluate())
        self.row["limit_check"]["adjustments"] = []
        self.assertEqual(self.evaluate()["verdict"], "FAIL")
        self.parts[0]["claims"][0]["value"] = 0.4
        self.assertEqual(self.evaluate()["verdict"], "PASS")
        self.parts[0]["transfer"]["numeric"]["status"] = "WITHHELD"
        self.assertEqual(self.evaluate()["verdict"], "UNKNOWN")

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
            self.assertEqual(result["questions"], 1)
            self.assertEqual(result["pipeline"]["literal_omissions"], [])
            self.assertIn("a.png", path.with_suffix(".pipeline.md").read_text())
            self.assertEqual(json.loads((path.parent/"result.json").read_text())["delivery"][0]["verdict"], "FAIL")
