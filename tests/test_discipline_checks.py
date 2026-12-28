"""Scalar fixture checks exercise tolerance selection, numerical evidence and independence."""
from copy import deepcopy
import unittest

from harness.discipline_checks import check


def item(discipline="mechanical", **changes):
    quantity, unit, conditions, side, value = {
        "mechanical": ("clearance", "mm", {"state": "assembled", "temperature": "20 C"}, "min", 0.1),
        "electrical": ("voltage drop", "mV", {"load": "4 mA steady"}, "max", 20),
        "thermal": ("temperature", "°C", {"time": "overnight"}, "min", "-12.3"),
    }[discipline]
    scope = dict(quantity=quantity, unit=unit, conditions=conditions, method="gauge", revision="R1")
    limit = dict(side=side, value=value, inclusive=True, source="Fixture requirements §1")
    proc = dict(scope, id="inspection", discipline=discipline, source="Fixture requirements §2", limits=[limit])
    obs = dict(deepcopy(scope), source="Fixture reading 1", kind="measured", value=value, uncertainty=0)
    obs.update(changes)
    return dict(id="fixture", discipline=discipline, subject=quantity, requirement="Meet fixture limits",
                physical=dict(procedure=proc, observation=obs))


class Discipline(unittest.TestCase):
    def test_inclusive_mechanical_minimum(self):
        result = check(item())
        self.assertEqual(result["result"], "PASS")
        self.assertEqual(result["physical_validation"], "UNDETERMINED")
        self.assertEqual(result["owner_acceptance"], "UNDETERMINED")

    def test_inclusive_electrical_maximum(self):
        self.assertEqual(check(item("electrical", kind="calculated", calculation="fixture I × R §1"))["result"], "PASS")

    def test_signed_thermal_minimum(self):
        self.assertEqual(check(item("thermal", value="-12.2", uncertainty="0.1"))["result"], "PASS")

    def test_reject_below_minimum(self):
        self.assertEqual(check(item(value=0.07, uncertainty=0.01))["result"], "FAIL")

    def test_reject_over_maximum(self):
        self.assertEqual(check(item("electrical", value=20.1, uncertainty=0.01))["result"], "FAIL")

    def test_reject_exclusive_boundary(self):
        row = item()
        row["physical"]["procedure"]["limits"][0]["inclusive"] = False
        self.assertEqual(check(row)["result"], "FAIL")

    def test_crossed_boundary_retains_point(self):
        for discipline in ("mechanical", "electrical", "thermal"):
            result = check(item(discipline, uncertainty=0.01))
            self.assertEqual(result["comparisons"][0]["point"], "PASS")
            self.assertEqual(result["result"], "INCONCLUSIVE")

    def test_asymmetric_uncertainty(self):
        for lower, upper, expected in ((0.1, 0.5, "PASS"), (0.11, 0.1, "INCONCLUSIVE"), (0, 0, "PASS")):
            result = check(item(value=0.2, uncertainty=dict(lower=lower, upper=upper, unit="mm")))
            self.assertEqual(result["result"], expected)

    def test_uncertainty_never_defaults_to_zero(self):
        for value in (None, {}, {"lower": 0.1}, {"value": 0, "unit": "MM"}, -0.01, False, "NaN"):
            out = check(item(uncertainty=value))
            self.assertEqual(out["result"], "UNKNOWN")
            self.assertEqual(out["comparisons"][0]["point"], "PASS")
            self.assertEqual(out["information"], "INCOMPLETE")

    def test_quantity_scope(self):
        for key, value in (("unit", "mM"), ("method", "simulation"), ("revision", "R2"), ("conditions", {}),
                           ("quantity", "angle"), ("datum", "centre"), ("kind", "assumed"), ("source", " ")):
            self.assertEqual(check(item(**{key: value}))["result"], "UNKNOWN", key)

    def test_recovery_after_missing_calculation(self):
        row = item("electrical", kind="calculated")
        self.assertIn("observation.calculation", check(row)["gaps"])
        self.assertEqual(check(item())["result"], "PASS")
        row["physical"]["observation"]["calculation"] = "Fixture method §3"
        self.assertEqual(check(row)["result"], "PASS")

    def test_independent_results_with_incomplete_limit(self):
        row = item()
        row["physical"]["procedure"]["limits"].append({})
        out = check(row)
        self.assertEqual(out["result"], "UNKNOWN")
        self.assertEqual([r["result"] for r in out["comparisons"]], ["PASS", "UNKNOWN"])
        row["physical"]["observation"]["value"] = 0.09
        self.assertEqual(check(row)["result"], "FAIL")

    def test_competing_limits(self):
        for upper, inclusive, expected in ((0.09, True, "CONFLICT"), (0.1, False, "CONFLICT"),
                                           (0.1, True, "PASS"), (0.12, False, "PASS")):
            row = item()
            row["physical"]["procedure"]["limits"].append(dict(
                side="max", value=upper, inclusive=inclusive, source="Fixture acceptance §2"))
            out = check(row)
            self.assertEqual(out["result"], expected)
            self.assertEqual(len(out["comparisons"]), 2)

    def test_unresolved_opposing_evidence(self):
        row = item()
        row["physical"]["conflicts"] = ["Fixture requirements §4 conflicts with §1"]
        out = check(row)
        self.assertEqual(out["result"], "CONFLICT")
        self.assertEqual(out["evidence"], row["physical"])

    def test_governing_scope(self):
        for key, value in (("source", None), ("revision", "R3"), ("side", "near"), ("inclusive", 1),
                           ("unit", "m"), ("value", None), ("value", "Infinity"), ("state", "PROPOSED")):
            row = item()
            row["physical"]["procedure"]["limits"][0][key] = value
            self.assertEqual(check(row)["result"], "UNKNOWN", key)

    def test_schedule_and_exception(self):
        row = item()
        procedure, observation = row["physical"]["procedure"], row["physical"]["observation"]
        procedure.update(schedule="startup", exception="trial")
        self.assertEqual(check(row)["result"], "UNKNOWN")
        observation.update(schedule="startup", exception="trial")
        self.assertEqual(check(row)["result"], "UNKNOWN")
        procedure.update(exception_source="Fixture exception §4")
        self.assertEqual(check(row)["result"], "PASS")
        observation.update(schedule="shutdown")
        self.assertEqual(check(row)["result"], "UNKNOWN")

    def test_mismatched_method_and_edition(self):
        for key, value in (("discipline", "software"), ("procedure_id", "other"), ("procedure_revision", "old")):
            row = item()
            row[key] = value
            self.assertEqual(check(row)["result"], "UNKNOWN")

    def test_dates(self):
        row = item()
        row["physical"]["procedure"].update(valid_from="2031-02-01", valid_until="2031-03-01")
        for date, expected in ((None, "NO_DATE_IN_QUESTION"), ("2031-02-01", "VALID"),
                               ("2031-01-31", "NOT_YET_VALID"), ("2031-03-01", "EXPIRED")):
            answer = check(dict(row, date=date))
            self.assertEqual(answer["validity"][0]["validity"], expected)
            self.assertEqual(answer["result"], "PASS" if expected == "VALID" else "UNKNOWN")

    def test_malformed_values(self):
        for value in ("", None, [], {}, True, "NaN", "infinity"):
            self.assertEqual(check(item(value=value))["result"], "UNKNOWN")

    def test_absent_or_malformed_procedure(self):
        for record in (None, {}, {"physical": {"procedure": []}}, {"physical": {"observation": 1}}):
            self.assertEqual(check(record)["result"], "UNKNOWN")

    def test_request_pins(self):
        for key, value in (("method", "probe"), ("conditions", {"state": "unloaded"}),
                           ("datum", "centre"), ("schedule", "monthly"), ("exception", "trial")):
            self.assertEqual(check(dict(item(), **{key: value}))["result"], "UNKNOWN")
        self.assertEqual(check(dict(item(), method="gauge"))["result"], "PASS")

    def test_expired_rule_retains_independent_limit(self):
        row = dict(item(), date="2031-02-01")
        row["physical"]["procedure"]["limits"].append(dict(
            side="max", value=0, inclusive=True, source="Old fixture", valid_until="2031-02-01"))
        out = check(row)
        self.assertEqual(out["result"], "UNKNOWN")
        self.assertEqual([x["result"] for x in out["comparisons"]], ["PASS", "UNKNOWN"])

    def test_primary_scope_includes_discipline(self):
        for changes in (dict(discipline="electrical"), dict(procedure_id="old"), dict(conditions={"state": None})):
            base = item()
            base["physical"]["observation"].update(changes)
            result = check(base)
            self.assertEqual(result["result"], "UNKNOWN")
        row = item()
        row["physical"]["procedure"]["state"] = "PROPOSED"
        self.assertEqual(check(row)["result"], "UNKNOWN")

    def test_decision_dispatch(self):
        from harness.engineering_review import _method
        for discipline in ("mechanical", "electrical", "thermal"):
            row = item(discipline)
            self.assertEqual(_method(row)["result"], "PASS")
            row["physical"]["procedure"]["discipline"] = "software"
            self.assertEqual(_method(row)["result"], "UNKNOWN")
