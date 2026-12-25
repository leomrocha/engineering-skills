"""Check independence, rejection evidence and proof of range coverage."""
from copy import deepcopy
import unittest

from harness.decisions import produce_characteristic_delivery


class DecisionEvidence(unittest.TestCase):
    cases = (("response", "ms", "latency", "maximum", 8, 5),
             ("engagement", "mm", "length", "minimum", 1, 3),
             ("supply", "V", "voltage", "maximum", 12, 10))

    def inputs(self, case):
        subject, unit, quantity, bound, reading, limit = case
        basis = dict(scope=subject, conditions="under load")
        row = dict(id=subject, subject=subject, identity=subject, scope_role="target",
                   function="control " + quantity, check="Measure again.", consequence="Loss of control.",
                   interfaces="adjacent control", **basis,
                   limit_check=dict(observed="read", limit="limit", bound=bound, unit=unit,
                                    application=dict(mode="normal"), adjustments=[dict(
                                        name="adjust", travel="travel", method="method",
                                        direction="increase" if bound == "minimum" else "reduce",
                                        constraint_claim_ids=["access"], constraint_checks=dict(access=True),
                                        one_to_one=True, compatible=True, requires=dict(mode="normal"))]))
        claims = [dict(id=key, value=value, use=use, quantity=quantity, unit=unit, applicability=basis,
                       source=dict(id=subject, locator=key, revision="A")) for key, value, use in (
                           ("read", reading, "numeric"), ("limit", limit, "numeric"),
                           ("travel", 4, "numeric"), ("method", "Adjust " + subject, "method_only"),
                           ("access", True, "observation"), ("failure", False, "observation"))]
        inv = dict(claims=claims, transfer=dict(numeric=dict(status="AVAILABLE", claim_ids=["read", "limit", "travel"]),
                                               method=dict(status="AVAILABLE", claim_ids=["method"])))
        return row, inv

    def assess(self, row, inv):
        control, independent = self.inputs(self.cases[0])
        control.update(id="control", scope_role="boundary")
        for claim in independent["claims"]:
            claim["id"] = "control-" + claim["id"]
        control["limit_check"].update(observed="control-read", limit="control-limit", adjustments=[])
        trial = deepcopy(inv)
        trial["claims"].extend(independent["claims"])
        trial["transfer"]["numeric"]["claim_ids"].extend(["control-read", "control-limit"])
        result, retained = produce_characteristic_delivery(trial, dict(characteristics=[row, control]))
        self.assertEqual(retained["verdict"], "FAIL")
        return result

    def test_repeated_original_across_roles(self):
        for case in self.cases:
            for field in ("evidence_id", "original_digest", "source"):
                with self.subTest(case=case, field=field):
                    row, inv = self.inputs(case)
                    read, limit, travel = inv["claims"][:3]
                    self.assertIn("method", self.assess(row, inv))
                    original = deepcopy(read.get(field, "a"*64))
                    read[field] = travel[field] = original
                    result = self.assess(row, inv)
                    self.assertEqual(result["verdict"], "FAIL")
                    self.assertNotIn("method", result)
                    limit[field] = original
                    self.assertEqual(self.assess(row, inv)["verdict"], "UNKNOWN")
                    fresh, repaired = self.inputs(case)
                    self.assertIn("method", self.assess(fresh, repaired))

    def test_range_coverage(self):
        for case in self.cases:
            with self.subTest(case=case):
                row, inv = self.inputs(case)
                row["limit_check"].update(whole_range=True, coverage_claim_id="span")
                self.assertEqual(self.assess(row, inv)["verdict"], "FAIL")
                inv["claims"][0]["value"] = case[-1]
                result = self.assess(row, inv)
                self.assertEqual((result["point_verdict"], result["verdict"]), ("PASS", "UNKNOWN"))
                span = dict(id="span", value=True, use="coverage", reason="The test covers every operating state.",
                            applicability=inv["claims"][0]["applicability"],
                            source=dict(id="states", revision=3, locator="state table"))
                inv["claims"].append(span)
                self.assertEqual(self.assess(row, inv)["verdict"], "PASS")
                for change in (dict(value=False), dict(value=1), dict(reason=" "), dict(origin="analogy"),
                               dict(source=inv["claims"][0]["source"])):
                    inv["claims"][-1] = dict(span, **change)
                    self.assertEqual(self.assess(row, inv)["verdict"], "UNKNOWN")

    def test_withdrawing_the_only_exclusion_reopens_the_choice(self):
        for case in self.cases:
            for fault in ("no proof", "no rationale", "assumption", "unchallenged", "wrong scope"):
                with self.subTest(case=case, fault=fault):
                    row, inv = self.inputs(case)
                    del row["limit_check"]
                    exclusion = dict(name="replace", feasible=False, reason="Access fails.", claim_ids=["failure"],
                                     constraint_claim_ids=["failure"], constraint_checks={"failure": True},
                                     constraint_rationale="The technician needs access during replacement.")
                    row.update(verdict="FAIL", evidence_status="complete", action="Investigate.", claim_ids=["read"],
                               alternatives=[dict(name="adjust", feasible=True, method_claim_id="method",
                                                  claim_ids=["method", "access"]), exclusion])
                    result = self.assess(row, inv)
                    self.assertEqual(result["recommendation"]["alternative"], "adjust")
                    self.assertFalse(result["excluded_alternatives"][0]["exclusion_basis"]["observed"])
                    if fault == "no proof":
                        inv["claims"].pop()
                    elif fault == "no rationale":
                        exclusion.pop("constraint_rationale")
                    elif fault == "assumption":
                        inv["claims"][-1]["origin"] = "assumption"
                    elif fault == "unchallenged":
                        inv["claims"][-1]["value"] = True
                    else:
                        inv["claims"][-1]["applicability"] = {}
                    result = self.assess(row, inv)
                    self.assertEqual(result["verdict"], "FAIL")
                    self.assertIsNone(result.get("recommendation"))
                    self.assertIsNone(result["alternatives"][1]["feasible"])
                    self.assertEqual(result["open_alternatives"][0]["reported_reason"], "Access fails.")
