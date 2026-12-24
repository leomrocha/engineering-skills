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
