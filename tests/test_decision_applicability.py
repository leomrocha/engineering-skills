"""Procedure-selected reference and advisory scope at each occurrence."""

from collections import namedtuple
from copy import deepcopy
import unittest

from harness.decisions import produce_characteristic_delivery
from harness.reporting import grouped_delivery


Case = namedtuple("Case", "subject quantity unit bound value limit travel method region protected reference")


class DecisionApplicability(unittest.TestCase):
    # The fixtures vary the source, direction, unit, reference and protected work.
    cases = (
        Case("release", "latency", "ms", "maximum", 70, 50, 25, "Reduce the queue delay.",
         "configuration", "deployed binary", dict(profile="full load", frame="end to end", station=2)),
        Case("connector", "engagement", "mm", "minimum", 0.1, 0.4, 0.3, "Extend the contact.",
         "terminal", "sealed enclosure", dict(profile="stepped", frame="inward", station=7)),
        Case("specimen", "drift", "mV", "maximum", 15, 11, 6, "Adjust the reference channel.",
         "recorded signal", "original specimen", dict(profile="calibration", frame="control", station=0)),
    )

    def example(self, case):
        subject, quantity, unit, bound, value, limit, travel, method, region, protected, reference = case
        basis = dict(scope=subject, conditions="operating point")
        source = dict(id=subject, locator="measurement 1", revision="R1")
        claims = []
        for key, reading, use in (("read", value, "numeric"), ("bound", limit, "numeric"),
                                  ("range", travel, "numeric"), ("procedure", method, "method_only"),
                                  ("protection", "intact", "method_only")):
            pin = dict(source, locator=key, title="Measured results", author="Test lab", edition=2)
            claims.append(dict(id=key, value=reading, unit=unit, quantity=quantity, use=use,
                               source=pin, applicability=basis, reference=deepcopy(reference)))
        investigation = dict(claims=claims, transfer=dict(
            numeric=dict(status="AVAILABLE", claim_ids=["read", "bound", "range"]),
            method=dict(status="AVAILABLE", claim_ids=["procedure", "protection"])))
        option = dict(name="adjust", travel="range", method="procedure", constraint_claim_ids=["protection"],
                      constraint_checks={"protection": "intact"}, compatible=True, one_to_one=True,
                      direction="increase" if bound == "minimum" else "reduce", requires={"mode": "running"})
        row = dict(id="affected", subject=subject, identity=subject, function="control " + quantity,
                   scope_role="boundary", region=region, scope_source=dict(id="owner", revision=2, locator="scope"),
                   permitted_operations=["analyze", "advise"], check="Repeat measurement.", interfaces=protected,
                   consequence="Outside the permitted range.", rationale="Preserve " + protected,
                   reference_requirements={"read": dict(source=dict(source, locator="read"), reference=reference)},
                   limit_check=dict(observed="read", limit="bound", bound=bound, unit=unit,
                                    adjustments=[option], application=dict(mode="running")), **basis)
        return investigation, row

    def assess(self, investigation, row):
        control = dict(row, id="independent", limit_check=dict(row["limit_check"], observed="independent",
                       adjustments=[]), reference_requirements={}, permitted_operations=["analyze"])
        # A separate observation does not depend on the target's restricted evidence.
        independent = dict(investigation["claims"][1], id="independent",
                           source=dict(investigation["claims"][1]["source"], locator="control reading"))
        trial = deepcopy(investigation)
        trial["claims"].append(independent)
        trial["transfer"]["numeric"]["claim_ids"].append("independent")
        results = produce_characteristic_delivery(trial, dict(characteristics=[row, control]))
        self.assertEqual(results[1]["verdict"], "PASS")
        return results[0]

    def test_scoped_advice_survives_adjacent_exclusion_and_order(self):
        for case in self.cases:
            with self.subTest(subject=case.subject):
                investigation, row = self.example(case)
                excluded = dict(row, id="protected", region=case.protected, permitted_operations=[], limit_check={})
                for rows in ([excluded, row], [row, excluded]):
                    results = produce_characteristic_delivery(investigation, dict(characteristics=rows))
                    records = {r["id"]: r for r in results}
                    affected = records["affected"]
                    self.assertEqual(affected["verdict"], "FAIL")
                    self.assertEqual(case.region, affected["region"])
                    self.assertIn(case.method, affected["method"])
                    self.assertNotIn("change", affected["permitted_operations"])
                    self.assertEqual(affected["evidence"][0]["author"], "Test lab")
                    self.assertEqual(affected["evidence"][0]["reference"], case.reference)
                    self.assertEqual(affected["rationale"], "Preserve " + case.protected)
                    self.assertEqual(records["protected"]["evidence"], [])
                    proposals = grouped_delivery(results)["proposals"]
                    self.assertEqual([p["occurrences"] for p in proposals], [["affected"]])

    def test_mismatched_pin_or_frame_blocks_only_the_dependent_result(self):
        for case in self.cases:
            for field, wrong in (("profile", "other"), ("frame", "opposite"), ("station", False),
                                 ("id", "other"), ("revision", "R0"), ("locator", "wrong observation")):
                with self.subTest(subject=case.subject, field=field):
                    investigation, row = self.example(case)
                    claim = investigation["claims"][0]
                    target = claim["reference"] if field in case.reference else claim["source"]
                    target[field] = wrong
                    result = self.assess(investigation, row)
                    self.assertEqual(result["verdict"], "UNKNOWN")
                    self.assertNotIn("recommendation", result)
                    self.assertIn(field, result["evidence"][0]["reference_issue"])
                    self.assertIn(str(case.value), result["evidence"][0]["claim"])
                    self.assertTrue(any(field in gap["fact"] for gap in result["missing_facts"]))

    def test_missing_region_source_or_permission_prevents_scope_transfer(self):
        for case in self.cases:
            for field, wrong in (("region", ""), ("scope_source", {"locator": "scope"}),
                                 ("permitted_operations", "analyze advise"), ("permitted_operations", ["advise"])):
                with self.subTest(subject=case.subject, field=field):
                    investigation, row = self.example(case)
                    other = dict(row, id="control")
                    row[field] = wrong
                    denied, success = produce_characteristic_delivery(investigation, dict(characteristics=[row, other]))
                    self.assertNotIn("method", denied)
                    self.assertFalse(denied["evidence"])
                    self.assertEqual(denied["verdict"], "UNKNOWN")
                    self.assertIn(case.method, success["method"])

    def test_analysis_survives_denied_advice_and_incompatible_correction(self):
        for case in self.cases:
            for fault in ("no advice", "constraint", "method as size", "circular travel", "stale travel"):
                with self.subTest(subject=case.subject, fault=fault):
                    investigation, row = self.example(case)
                    option = row["limit_check"]["adjustments"][0]
                    if fault == "no advice":
                        row.update(permitted_operations=["analyze"], scope_role="target")
                    elif fault == "constraint":
                        investigation["claims"][4]["value"] = "violated"
                    elif fault == "method as size":
                        investigation["claims"][2]["use"] = "method_only"
                    elif fault == "circular travel":
                        option["travel"] = "read"
                    else:
                        requirement = deepcopy(row["reference_requirements"]["read"])
                        requirement["source"]["locator"] = "range"
                        row["reference_requirements"]["range"] = requirement
                        investigation["claims"][2]["reference"]["profile"] = "obsolete"
                    result = self.assess(investigation, row)
                    self.assertEqual(result["verdict"], "FAIL")
                    self.assertNotIn("method", result)
                    self.assertNotIn("recommendation", result)
                    self.assertFalse(grouped_delivery([result])["proposals"])
                    if fault == "constraint":
                        self.assertIn("violated", result["open_alternatives"][0]["reason"])

    def test_method_analogy_alone_cannot_size_a_correction(self):
        for case in self.cases:
            with self.subTest(subject=case.subject):
                investigation, row = self.example(case)
                investigation["claims"][0]["use"] = "method_only"
                self.assertEqual(self.assess(investigation, row)["verdict"], "UNKNOWN")
                investigation["claims"][0]["use"] = "numeric"
                investigation["claims"][0]["source"].update(kind="script", digest="b"*64)
                self.assertEqual(self.assess(investigation, row)["verdict"], "UNKNOWN")
                investigation["claims"][0]["source"].pop("kind")
                del row["limit_check"]
                option = dict(name="presumed", claim_ids=["procedure"], method_claim_id="procedure",
                              calculated_detail="Fabricate to this size.", feasible=True, supported=True)
                row.update(verdict="FAIL", evidence_status="complete", action="Review.",
                           claim_ids=["read"], alternatives=[option])
                result, = produce_characteristic_delivery(investigation, dict(characteristics=[row]))
                self.assertNotIn("method", result)
                self.assertNotIn("recommendation", result)
                self.assertTrue(result["open_alternatives"])

    def test_cause_requires_observation_and_method_but_cannot_size_a_remedy(self):
        for case, cause in zip(self.cases, ("queue saturation", "short contact", "reference drift")):
            investigation, row = self.example(case)
            del row["limit_check"]
            option = dict(name=cause, claim_ids=["read", "procedure"], method_claim_id="procedure",
                          feasible=True, reason=case.quantity)
            row.update(verdict="FAIL", evidence_status="complete", action="Investigate.",
                       question_type="cause", claim_ids=["read"], alternatives=[option])
            for fault in ("none", "assumption", "missing method", "size", "remedy", "open cause"):
                with self.subTest(subject=case.subject, fault=fault):
                    trial, item = deepcopy((investigation, row))
                    if fault == "assumption":
                        trial["claims"][0]["origin"] = "assumption"
                    elif fault == "missing method":
                        item["alternatives"][0].pop("method_claim_id")
                    elif fault == "size":
                        item["alternatives"][0]["calculated_detail"] = "Adjust to the proposed size."
                    elif fault == "remedy":
                        item.pop("question_type")
                    elif fault == "open cause":
                        item["alternatives"].append(dict(name="other"))
                    result, = produce_characteristic_delivery(trial, dict(characteristics=[item]))
                    if fault == "none":
                        self.assertEqual(result["recommendation"]["alternative"], cause)
                    else:
                        self.assertFalse(result.get("recommendation"))

    def test_incomplete_scope_and_evidence_cannot_turn_into_advice(self):
        for case in self.cases:
            with self.subTest(subject=case.subject):
                investigation, row = self.example(case)
                row["scope_role"] = "target"
                del row["permitted_operations"]
                result, = produce_characteristic_delivery(investigation, dict(characteristics=[row]))
                self.assertTrue(result["missing_facts"])
                self.assertNotIn("recommendation", result)
                row["permitted_operations"] = ["analyze", "advise"]
                del row["limit_check"]
                row.update(verdict="FAIL", evidence_status="complete", action="Review.",
                           claim_ids=["read"], method=case.method, recommendation="Select this.")
                result, = produce_characteristic_delivery(investigation, dict(characteristics=[row]))
                self.assertEqual(result["verdict"], "FAIL")
                self.assertNotIn("method", result)
                self.assertTrue(result["missing_facts"])
                row["claim_ids"] = ["read", "missing"]
                result, = produce_characteristic_delivery(investigation, dict(characteristics=[row]))
                self.assertEqual(result["verdict"], "UNKNOWN")

    def test_repair_reuses_observation_and_invalidates_only_wrong_reference(self):
        for case in self.cases:
            with self.subTest(subject=case.subject):
                investigation, row = self.example(case)
                original = deepcopy(investigation)
                changed = deepcopy(row)
                changed["reference_requirements"]["read"]["reference"]["profile"] = "replacement"
                changed.update(id="new", method="Stale method.", deviation="Old reading.")
                result, retained = produce_characteristic_delivery(
                    investigation, dict(characteristics=[changed, row]))
                self.assertEqual(result["verdict"], "UNKNOWN")
                self.assertNotIn("method", result)
                self.assertNotIn("deviation", result)
                self.assertEqual(retained["verdict"], "FAIL")
                self.assertEqual(investigation, original)
                investigation["claims"][0]["reference"]["profile"] = "replacement"
                fixed = self.assess(investigation, changed)
                self.assertIn(case.method, fixed["method"])
                self.assertNotEqual(fixed["deviation"], "Old reading.")

    def test_digest_and_link_checks_fail_independently_of_valid_observations(self):
        for case in self.cases:
            for fault in ("invalid scope", "invalid digest", "stale name", "nested type", "two frames"):
                with self.subTest(subject=case.subject, fault=fault):
                    investigation, row = self.example(case)
                    pin = investigation["claims"][0]["source"]
                    required = row["reference_requirements"]["read"]
                    required["source"]["digest"] = pin["digest"] = "e" * 64
                    row["scope_source"] = dict(locator="owner rule", sha256="d" * 64)
                    self.assertIn(case.method, self.assess(investigation, row)["method"])
                    if fault == "invalid scope":
                        row["scope_source"]["sha256"] = 1
                        result, = produce_characteristic_delivery(investigation, dict(characteristics=[row]))
                    else:
                        if fault == "invalid digest":
                            pin["digest"] = required["source"]["digest"] = "q" * 64
                        elif fault == "stale name":
                            row["reference_requirements"] = {"earlier-reading": required}
                        elif fault == "nested type":
                            required["reference"] = dict(required["reference"], axes=[1, 0])
                            investigation["claims"][0]["reference"]["axes"] = [True, False]
                        else:
                            pin["reference"] = dict(case.reference, frame="different")
                        result = self.assess(investigation, row)
                    self.assertEqual(result["verdict"], "UNKNOWN")
                    self.assertTrue(result["missing_facts"])
                    self.assertNotIn("recommendation", result)
