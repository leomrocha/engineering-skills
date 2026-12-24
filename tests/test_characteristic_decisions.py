import unittest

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
