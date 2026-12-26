"""Synthetic records exercise decision thresholds. No workload runner participates."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from kb import goal_comparison as compare
from kb.dreamon_analysis import SCOPE_FIELDS, analyse


def policy():
    rules = {}
    for key in compare.METRICS:
        unit = "EUR" if key.startswith("cost") else "s" if "seconds" in key else "fraction"
        margin = .01 if unit == "fraction" else .1
        rules[key] = dict(unit=unit, source="fixture-policy", rationale="fixture resolution",
                          equivalence=[margin, margin], material=margin, inclusive=True)
    return dict(predeclared=True, version=2, source="requirements", rationale="exercise", revision="R1", metrics=rules)


def sample(source, success=3, **changes):
    goals = ["a", "b", "c", "d"]
    return dict(schema_version=1, eligible_goals=4, verified_goals=success, goal_population=goals,
                successful_population=goals[:success], traceable_goals=success,
                outcome_coverage_complete=True, success_rate=success / 4, seconds_to_success=6,
                elapsed_seconds=9, cost=12, unit="EUR", rate_version="rate-v1", basis="recorded_dispatch_charge",
                context=dict(dict.fromkeys(compare.CONTEXT, "fixture"), required_k=2), uncertainty=dict.fromkeys(compare.METRICS, 0),
                independent_trials=2, consistent_correct=1, trial_ids=["c1", "c2"], repeatability_source=source,
                quality_pass=True, duties_pass=True, source=source) | changes


class Objectives(unittest.TestCase):
    def setUp(self):
        self.before = sample("before")
        self.after = sample("after")
        self.policy = policy()

    def compare(self, **kw):
        return compare.assess(self.before, self.after | kw, self.policy)

    def test_time_benefit_with_more_calls_and_same_cost_inside_tolerance(self):
        self.before["tool_calls"] = 2
        result = self.compare(seconds_to_success=4, cost=12.01, tool_calls=7)
        self.assertTrue(result["axes"]["faster_at_equal_cost_and_success"])
        self.assertEqual(result["metrics"]["cost"]["change"], .01)
        self.assertIsNone(result["axes"]["joint_reduction"])

    def test_cost_counts_failed_goals_and_repeatability(self):
        result = self.compare(cost=9, elapsed_seconds=11, consistent_correct=2)
        self.assertEqual(result["metrics"]["cost_per_success"]["after"], 3)
        self.assertTrue(result["axes"]["cheaper_at_equal_success"])
        self.assertEqual(result["metrics"]["repeatability"]["relation"], "UPPER")
        self.assertEqual(result["metrics"]["elapsed_seconds"]["relation"], "UPPER")

    def test_joint_does_not_claim_equal_cost(self):
        result = self.compare(seconds_to_success=4, cost=8)
        self.assertTrue(result["axes"]["joint_reduction"])
        self.assertTrue(result["axes"]["cheaper_at_equal_success"])
        self.assertIsNone(result["axes"]["faster_at_equal_cost_and_success"])

    def test_success_under_each_constraint_and_no_matched_time(self):
        for changes, keys in ((dict(cost=15), ["elapsed_seconds"]), (dict(elapsed_seconds=20), ["cost"]),
                              ({}, ["cost", "elapsed_seconds"])):
            self.after = sample("after", 4, **changes)
            result = self.compare()
            self.assertTrue(result["axes"]["more_success_at_equal_cost_or_time"])
            self.assertEqual(result["success_constraints"], keys)
            self.assertIsNone(result["axes"]["faster_at_equal_cost_and_success"])

    def test_missing_prices_and_rate_changes_preserve_independent_success(self):
        for change in (dict(cost=None), dict(unit="USD"), dict(rate_version="unknown"), dict(basis=None)):
            self.after = sample("after", 4, **change)
            result = self.compare()
            self.assertTrue(result["axes"]["more_success_at_equal_cost_or_time"])
            self.assertIsNone(result["axes"]["joint_reduction"])
            self.assertEqual(result["metrics"]["cost"]["relation"], "UNKNOWN")

    def test_mismatched_trials_or_missing_policy(self):
        for changed in (dict(trial_ids=["c1", "other"]), dict(repeatability_source="before"),
                        dict(context=self.before["context"] | {"required_k":3})):
            self.assertIsNone(self.compare(cost=7, **changed)["axes"]["cheaper_at_equal_success"])

    def test_fully_traceable_failures_do_not_become_successes(self):
        self.before["traceable_goals"] = 4
        result = self.compare(traceable_goals=4, cost=6)
        self.assertEqual(result["metrics"]["traceability"]["after"], 1)
        self.assertEqual(result["metrics"]["success_rate"]["after"], .75)
        self.assertEqual(result["metrics"]["cost_per_success"]["after"], 2)

    def test_zero_success_or_denominator_change(self):
        self.assertIsNone(compare.assess(self.before, sample("lost", 0), self.policy)["metrics"]["cost_per_success"]["after"])
        for change in (dict(eligible_goals=3), dict(goal_population=["a", "b", "c", "other"]),
                       dict(success_rate=.9), dict(verified_goals=5), dict(successful_population=["a", "a", "b"]),
                       dict(outcome_coverage_complete=False), dict(source="before"), dict(conflicts=["goal"])):
            result = self.compare(cost=8, **change)
            self.assertEqual(result["axes"], dict.fromkeys(compare.AXES))

    def test_no_inferred_tolerance_or_quality(self):
        for key in compare.CONTEXT:
            result = self.compare(cost=7, context=self.after["context"] | {key:"different"})
            self.assertIsNone(result["axes"]["cheaper_at_equal_success"])
        for change in (dict(duties_pass=False), dict(quality_pass=None),dict(traceable_goals=2),
                       dict(consistent_correct=0),dict(trial_ids=["duplicate", "duplicate"]),dict(independent_trials=1)):
            self.assertIsNone(self.compare(cost=7, **change)["axes"]["cheaper_at_equal_success"])
        self.policy["predeclared"] = False
        self.assertIsNone(self.compare(cost=7)["axes"]["cheaper_at_equal_success"])

    def test_hard_requirement_with_and_without_uncertainty(self):
        self.policy["metrics"]["elapsed_seconds"]["limit"] = dict(side="max", value=10, inclusive=True)
        for seconds, uncertainty, status in ((11, .2, "FAIL"), (10, .1, "INCONCLUSIVE"), (10, 0, "PASS"), (9, .8, "PASS")):
            result = self.compare(cost=7, elapsed_seconds=seconds,
                                  uncertainty=self.after["uncertainty"] | {"elapsed_seconds":uncertainty})
            self.assertEqual(result["metrics"]["elapsed_seconds"]["compliance"], status)
            self.assertEqual(result["axes"]["cheaper_at_equal_success"], True if status=="PASS" else None)
        self.policy["metrics"]["success_rate"]["limit"] = dict(side="min", value=.75, inclusive=False)
        self.assertEqual(self.compare()["metrics"]["success_rate"]["compliance"], "FAIL")

    def test_each_boundary_and_uncertainty(self):
        for key in compare.METRICS:
            for delta, radius, inclusive, expected in ((-.1, 0, True, "EQUIVALENT"), (.1, 0, True, "EQUIVALENT"),
                    (-.1, .01, True, "INCONCLUSIVE"), (.1, .01, True, "INCONCLUSIVE"),
                    (-.1, 0, False, "LOWER"), (.1, 0, False, "UPPER")):
                rule = dict(self.policy["metrics"][key], equivalence=[.1,.1], material=.1, inclusive=inclusive)
                with self.subTest(key=key, change=delta, radius=radius):
                    result = compare._relation(compare.Decimal(str(delta)),compare.Decimal(str(radius)),rule)
                    self.assertEqual(result, expected)

    def test_missing_policy_and_zero_reference(self):
        original = deepcopy(self.before)
        result = compare.assess(self.before, self.after, {})
        self.assertEqual(result["axes"], dict.fromkeys(compare.AXES))
        self.assertEqual(self.before, original)
        self.before["cost"] = 0
        self.assertEqual(self.compare()["metrics"]["cost"]["change"], 12)
        self.assertIsNone(self.compare()["axes"]["faster_at_equal_cost_and_success"])

    def test_conflicting_inputs_and_malformed_limits(self):
        for value in (None, {}, dict(side="max", value=True, inclusive=True)):
            self.policy["metrics"]["elapsed_seconds"]["limit"] = value
            result = self.compare(cost=6)
            self.assertEqual(result["metrics"]["elapsed_seconds"]["compliance"], "UNKNOWN")
            self.assertIsNone(result["axes"]["cheaper_at_equal_success"])
        for value in (None, {}, "incomplete", [], 10):
            self.assertEqual(compare.assess(value,self.after,self.policy)["axes"], dict.fromkeys(compare.AXES))

    def test_offline_cli_and_markdown(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "samples.json"
            command = [sys.executable, "-B", str(Path(__file__).resolve().parents[1] / "kb/loop_statistics.py"),
                       "--root", folder, "compare", "--file", source.name]
            for value in (8, 12, 14):
                pair = dict(before=self.before, after=dict(self.after, cost=value), policy=self.policy)
                source.write_text(json.dumps(pair))
                process = subprocess.run(command, capture_output=True, check=True, text=True)
                reply = json.loads(process.stdout)
                self.assertEqual(reply["markdown"], compare.markdown(reply))
                self.assertEqual(reply["metrics"], self.compare(cost=value)["metrics"])
                self.assertEqual(json.loads(source.read_text()),pair)
            for raw in ("[]", "{", "null"):
                source.write_text(raw)
                process = subprocess.run(command, capture_output=True, text=True)
                self.assertEqual(process.returncode, 1)
                self.assertEqual(json.loads(process.stdout)["status"], "stopped")
            self.assertEqual(list(Path(folder).iterdir()), [source])

    def test_dreamon_uses_goal_assessment(self):
        scope = dict.fromkeys(SCOPE_FIELDS, "match")
        def period(source, spend):
            rows = []
            for i, goal in enumerate("abcd"):
                receipt = source+goal
                rows.append(dict(id=receipt, goal_id=goal, verified_success=i<3, scope=scope,
                                 ordinary=True, correction_revision="fix", evidence=[receipt], check_receipt=receipt,
                                 elapsed_seconds=9, ordinary_cost=spend, currency="EUR", recurrence=False,
                                 monitoring_cost=0, repair_cost=0, verification_cost=0, seconds_to_first_verified_success=6,
                                 required_k=2, independent=True, occasion_id=receipt, case_id=str(i//2)))
            return rows

        for spend in (2,3,4):
            review = dict(baseline=period("before",3), later=period("after",spend),
                          correction_revision="fix", comparison_policy=self.policy,
                          measurements=dict(baseline=self.before, later=dict(self.after, cost=spend*4)))
            effect = analyse([dict(scope=scope, id="case", effect_review=review)])[0]["ordinary_effect"]
            self.assertEqual(effect["comparisons"]["axes"], self.compare(cost=4*spend)["axes"])
            self.assertEqual(effect["comparisons"]["assessment"]["metrics"]["repeatability"]["after"], .5)
            for changed in (dict(required_k=3), dict(independent=False), dict(evidence=123),
                            dict(check_receipt="wrong"), dict(goal_id="duplicate")):
                bad = deepcopy(review)
                bad["later"][0].update(changed)
                rejected = analyse([dict(scope=scope, id="case", effect_review=bad)])[0]["ordinary_effect"]
                self.assertEqual(rejected["comparisons"]["axes"], dict.fromkeys(compare.AXES))
