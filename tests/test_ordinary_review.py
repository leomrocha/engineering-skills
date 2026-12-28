"""Use synthetic local receipts to exercise ordinary follow-up without dispatch."""

from copy import deepcopy
import unittest

from kb.dreamon_analysis import SCOPE_FIELDS, analyse
from kb.ordinary_review import COSTS, follow_up
from test_goal_comparison import policy, sample


SCOPE = dict.fromkeys(SCOPE_FIELDS, "match")


def exposure(key, **updates):
    return dict(id=key, goal_id=key[-1], scope=SCOPE, ordinary=True, correction_revision="fix",
                evidence=[key], check_receipt=key, currency="EUR", ordinary_cost=3, cost_basis="observed",
                recurrence=False, **dict.fromkeys(COSTS, 0)) | updates


def outcome(key, start, success=True):
    return dict(id=key, traceable=True, verified=success, requested_at=start, elapsed_seconds=6)


def source(**updates):
    return dict(id="finding", evidence=["issue"], scope=SCOPE, effect_review=dict(
        correction_revision="fix", correction_at=10,
        baseline=[exposure("old")], later=[exposure("new")]) | updates)


class OrdinaryReview(unittest.TestCase):
    def setUp(self):
        self.receipts = dict(old=outcome("old", 2), new=outcome("new", 11), extra=outcome("extra", 12))

    def check(self, **fields):
        raw = source(**fields)
        previous = deepcopy(raw)
        linked = follow_up(raw, self.receipts)
        self.assertEqual(raw, previous)
        result, = analyse([linked])
        self.assertEqual(result["ordinary_effect"]["recurrence_rate"], linked["follow_up"]["recurrence_rate"])
        self.excluded = result["ordinary_effect"]["excluded"]
        return linked["follow_up"]

    def test_net_cost_includes_each_observed_share_once(self):
        for charges, expected in (([1, 2, 3, 4, 5], 18), ([0]*5, 3), ([0, 0, 0, .5, 0], 3.5)):
            with self.subTest(charges=charges):
                row = exposure("new", **dict(zip(COSTS, charges)))
                result = self.check(later=[row, row])
                self.assertEqual(result["later_exposures"], 1)
                self.assertEqual(result["net_cost_per_exposure"], dict(baseline=3, later=expected, currency="EUR"))
                self.assertEqual(result["recurrence_rate"], 0)

    def test_missing_or_projected_cost_preserves_observed_recurrence(self):
        for changes in ([{key: None} for key in COSTS] + [dict(cost_basis="projected"), dict(ordinary_cost=True),
                          dict(currency="USD"), dict(repair_cost=-1), dict(research_cost=float("inf"))]):
            with self.subTest(changes=changes):
                result = self.check(later=[exposure("new", recurrence=True, **changes)])
                self.assertIsNone(result["net_cost_per_exposure"])
                self.assertEqual(result["recurrence_rate"], 1)
                self.assertTrue(result["reuse_invalidated"])

    def test_changed_scope_or_revision_excludes_only_affected_exposure(self):
        for changes in (dict(scope=dict(SCOPE, discipline="other")), dict(scope=dict(SCOPE, units="other")),
                        dict(scope=dict(SCOPE, tolerance=0)), dict(scope={}), dict(correction_revision="prior"),
                        dict(ordinary=False), dict(work="improvement"), dict(origin="dreamon"), dict(evidence=[])):
            with self.subTest(changes=changes):
                result = self.check(later=[exposure("new", **changes), exposure("extra", recurrence=True)])
                self.assertEqual(result["later_exposures"], 1)
                self.assertEqual(result["recurrences"], 1)
                self.assertEqual(len(self.excluded), 1)
                self.assertEqual(result["decision"], "REVIEW")

    def test_recurrence_uses_known_eligible_exposures(self):
        for first, second, rate in ((False, False, 0), (False, True, .5), (True, True, 1),
                                    (None, True, None), ("no", False, None)):
            with self.subTest(first=first, second=second):
                result = self.check(later=[exposure("new", recurrence=first), exposure("extra", recurrence=second)])
                self.assertEqual(result["recurrence_rate"], rate)
                self.assertEqual(result["later_exposures"], 2)

    def test_missing_evidence_and_reused_receipts_never_certify_reuse(self):
        self.receipts["alias"] = self.receipts["new"]
        for values in ([], [None], [exposure("alias"), exposure("new")], [exposure("old")],
                       [exposure("new"), exposure("new", recurrence=True)], [exposure("absent")],
                       [exposure("new", check_receipt=[])], [exposure("new", id="")]):
            with self.subTest(values=values):
                result = self.check(later=values)
                self.assertIsNone(result["recurrence_rate"])
                self.assertTrue(result["reuse_invalidated"])

    def test_correction_boundary_and_missing_time(self):
        for cutoff, eligible in ((8, 1), (10, 1), (11, 0), (None, 0), (True, 0)):
            with self.subTest(cutoff=cutoff):
                self.assertEqual(self.check(correction_at=cutoff)["later_exposures"], eligible)

    def test_assessment_requires_benefit_without_contrary_results(self):
        def rows(period, amount):
            values = []
            for index, key in enumerate("abcd"):
                ident = period + key
                self.receipts[ident] = outcome(ident, 1 if period == "before" else 11)
                values.append(exposure(ident, ordinary_cost=amount, case_id=str(index//2),
                                       independent=True, occasion_id=ident, required_k=2))
            return values
        for amount in (1, 2, 2.5, 3, 4):
            with self.subTest(amount=amount):
                fields = dict(baseline=rows("before", 3), later=rows("after", amount),
                              comparison_policy=policy(), measurements=dict(
                                  baseline=sample("before", success=4), later=sample("after", success=4, cost=4*amount)))
                result = self.check(**fields)
                self.assertEqual(result["decision"], "KEEP_OBSERVING" if amount < 3 else "REVIEW")
                fields["later"][0]["recurrence"] = True
                self.assertTrue(self.check(**fields)["reuse_invalidated"])
