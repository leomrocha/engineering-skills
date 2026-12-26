"""Ranking, proposal and ordinary-use review for DreamOn consolidated evidence."""
import unittest

from kb.dreamon_analysis import SCOPE_FIELDS, analyse, propose, rank_inputs


def scope(**overrides):
    defaults = dict(discipline="software", operation="wait", units="s", conditions="interrupted wait",
                    timing="end-to-end", protocol_revision="v1", requirement="elapsed delay",
                    dependencies={"clock": "v1"})
    return dict(defaults, **overrides)


def record(ident="one", **fields):
    return {"id": ident, "evidence": ["journal:" + ident], **fields}


def observation(ident, **fields):
    values = dict(scope=scope(), ordinary=True, verified_success=True, recurrence=False,
                  elapsed_seconds=4, ordinary_cost=10, currency="EUR",
                  monitoring_cost=0, verification_cost=0, repair_cost=0, correction_revision="fix-1")
    return record(ident, **(values | fields))


class Ranking(unittest.TestCase):
    def test_rank_inputs_returns_original_rows_without_analysis(self):
        normal = record("normal")
        severe = record("severe", severity="severe", effect_review={"baseline": ["unused"]})
        ranked = rank_inputs([normal, record("ineligible", eligible=False), severe])
        self.assertEqual([severe, normal], ranked)
        self.assertIs(severe, ranked[0])
        self.assertNotIn("ranking", severe)
        self.assertNotIn("ordinary_effect", severe)

    def test_isolated_serious_failure_and_protected_risks(self):
        rows = [record("routine", occurrences=30), record("privacy", risk="privacy"),
                record("critical", severity="critical", occurrences=1)]
        self.assertEqual(["critical", "privacy", "routine"], [row["id"] for row in analyse(rows)])

    def test_priority_and_comparable_costly_success(self):
        def expense(amount):
            return dict(currency="EUR", basis="per goal", amount=amount)

        rows = [record("failure", occurrences=5, avoidable_expenditure=expense(4)),
                record("success", kind="success", avoidable_expenditure=expense(8)),
                record("priority", priority=2, avoidable_expenditure=expense(1))]
        self.assertEqual(["priority", "success", "failure"], [row["id"] for row in analyse(rows)])

    def test_ties_use_occurrences_then_id(self):
        rows = [record("z", occurrences=4), record("b", occurrences=4), record("a", occurrences=2)]
        self.assertEqual(["b", "z", "a"], [row["id"] for row in analyse(rows)])

    def test_unknown_price_and_different_bases(self):
        rows = [record("unknown", occurrences=3, avoidable_expenditure={"currency": "EUR"}),
                record("small", occurrences=2, avoidable_expenditure={"amount": 1, "currency": "EUR", "basis": "hour"}),
                record("large", occurrences=1, avoidable_expenditure={"amount": 99, "currency": "USD", "basis": "goal"})]
        findings = analyse(rows)
        self.assertEqual([row["id"] for row in rows], [row["id"] for row in findings])
        self.assertEqual(["comparable avoidable expenditure"], findings[0]["analysis_coverage"]["missing"])
        self.assertTrue(all(not row["ranking"]["comparable_expenditure"] for row in findings))

    def test_explicit_ineligibility_returns_idle(self):
        self.assertEqual([], analyse([record(eligible=False), None]))

    def test_incomplete_record_survives_without_modifying_input(self):
        row = dict(id="missing")
        finding, = analyse([row])
        self.assertEqual(["evidence"], finding["analysis_coverage"]["missing"])
        self.assertEqual({"id": "missing"}, row)


class RepeatedContext(unittest.TestCase):
    def setUp(self):
        self.pins = scope(policy="read", expiry="expiry-1", source_revision="original", stage="inventory")

    def compare(self, **fields):
        context = dict(previous=self.pins, current=self.pins, repeat_evidence=["journal:repeat"]) | fields
        return analyse([record(context_retrieval=context)])[0]["context_review"]

    def test_repeated_retrieval_under_unchanged_scope(self):
        self.assertEqual("REVIEW_REPEAT", self.compare()["result"])

    def test_mandatory_repeat_and_independent_check(self):
        for field in ("mandatory_repeat", "independent_check"):
            with self.subTest(field=field):
                self.assertEqual("REQUIRED_REPEAT", self.compare(**{field: True})["result"])

    def test_changed_dependencies_policy_expiry_source_and_stage(self):
        for field in ("dependencies", "policy", "expiry", "source_revision", "stage"):
            with self.subTest(field=field):
                self.assertEqual([field], self.compare(current=self.pins | {field: "changed"})["changed"])

    def test_missing_policy_and_observation(self):
        current = {key: value for key, value in self.pins.items() if key != "policy"}
        self.assertEqual(dict(result="UNKNOWN", missing=["policy"], changed=[]), self.compare(current=current))
        self.assertEqual(["repeat_evidence"], self.compare(repeat_evidence=[])["missing"])


class Investigation(unittest.TestCase):
    def check(self, result, evidence="journal:check"):
        return dict(result=result, evidence=[evidence] if evidence else [])

    def proposal(self, checks, **fields):
        investigation = dict(checks=checks, alternatives=["correct the recorded setup"],
                             remedy={key: "documented" for key in (
                                 "baseline", "expected_gain", "implementation_cost", "verification_cost",
                                 "protected_behavior", "counterexample", "independent_check", "recovery",
                             )}) | fields.pop("investigation", {})
        row = record(scope=fields.pop("scope", scope()), investigation=investigation, **fields)
        proposed, = propose(analyse([row]))
        self.assertEqual(row["id"], proposed["id"])
        self.assertEqual(row["evidence"], proposed["evidence"])
        return proposed["proposal"]

    def test_first_evidenced_decision_distinguishes_knowledge_setup_and_retrieval(self):
        for failure, earlier in [
            ("knowledge", ()), ("configuration", ("knowledge", "inventory", "access")),
            ("retrieval", ("knowledge", "inventory", "access", "configuration")),
        ]:
            with self.subTest(failure=failure):
                checks = {step: self.check("PASS") for step in earlier}
                proposal = self.proposal(checks | {failure: self.check("FAIL")})
                self.assertEqual((failure, "REVIEW", "NONE"),
                                 (proposal["first_cause"], proposal["status"], proposal["authority"]))
                self.assertIn("leave behavior unchanged", proposal["alternatives"])

    def test_unknown_earlier_step_keeps_later_cause_open(self):
        proposal = self.proposal({"retrieval": self.check("FAIL")})
        self.assertIsNone(proposal["first_cause"])
        self.assertIn("retrieval", proposal["open_causes"])

    def test_unsupported_failure_and_conflicting_sources(self):
        self.assertIsNone(self.proposal({"knowledge": self.check("FAIL", evidence=None)})["first_cause"])
        proposal = self.proposal({"knowledge": self.check("CONFLICT")})
        self.assertEqual("OPEN", proposal["status"])
        self.assertEqual("knowledge", proposal["contradictions"][0]["step"])

    def test_prior_proposal_requires_matching_cause_and_full_scope(self):
        old = record("prior", scope=scope(), cause="knowledge")
        checks = {"knowledge": self.check("FAIL")}
        self.assertEqual(old, self.proposal(checks, investigation={"prior_proposals": [old]})["reused_proposal"])
        for field in SCOPE_FIELDS:
            with self.subTest(field=field):
                different = old | {"scope": scope(**{field: "different"})}
                self.assertIsNone(self.proposal(checks, investigation={"prior_proposals": [different]})["reused_proposal"])

    def test_same_scope_transfer_leaves_generalization_open(self):
        for pins in (scope(), scope(discipline="mechanical", operation="fit", units="mm"),
                     scope(discipline="electrical", operation="voltage drop", units="V")):
            with self.subTest(pins=pins):
                proposal = self.proposal({"knowledge": self.check("FAIL")}, scope=pins,
                                         transfer=dict(source_scope=pins, evidence=["journal:source"]))
                self.assertEqual("REVIEW", proposal["transfer"]["status"])
                self.assertEqual("OPEN", proposal["transfer"]["generalization"])

    def test_transfer_rejects_cross_discipline_conflicting_edition_and_changed_timing(self):
        for changes in (dict(discipline="mechanical", units="mm"), dict(protocol_revision="v2"),
                        dict(timing="after restart")):
            with self.subTest(changes=changes):
                proposal = self.proposal({"knowledge": self.check("FAIL")},
                                         transfer=dict(source_scope=scope(**changes), evidence=["journal:source"]))
                self.assertEqual("UNSUPPORTED", proposal["transfer"]["status"])
                self.assertEqual("OPEN", proposal["status"])

    def test_transfer_with_missing_requirements_or_evidence(self):
        proposal = self.proposal({"knowledge": self.check("FAIL")},
                                 transfer=dict(source_scope=scope(requirement=None)))
        self.assertEqual(["requirement", "transfer evidence"], proposal["transfer"]["missing"])


class OrdinaryUse(unittest.TestCase):
    def review(self, baseline, later, **fields):
        review = dict(baseline=baseline, later=later, correction_revision="fix-1") | fields
        return analyse([record(scope=scope(), effect_review=review)])[0]["ordinary_effect"]

    def test_no_recurrence_with_comparable_observed_comparisons(self):
        review = self.review([observation("old", elapsed_seconds=8, ordinary_cost=12)],
                             [observation("new", monitoring_cost=1, verification_cost=1, repair_cost=3)])
        self.assertEqual(0, review["recurrence_rate"])
        self.assertEqual(dict(baseline=8, later=4), review["comparisons"]["seconds_per_exposure"])
        self.assertEqual(dict(currency="EUR", baseline=12, later=15), review["comparisons"]["cost_per_exposure"])

    def test_recurrence_and_regression_include_failed_exposures(self):
        review = self.review([observation("old")],
                             [observation("new", verified_success=False, recurrence=True), observation("another")],
                             next_cause="retrieval")
        self.assertEqual(0.5, review["recurrence_rate"])
        self.assertEqual(dict(baseline=1, later=0.5), review["comparisons"]["success_rate"])
        self.assertEqual("retrieval", review["next_cause"])

    def test_three_improvement_axes_require_separate_evidence(self):
        old = observation("old", seconds_to_first_verified_success=6)
        for key, prior, later in (
            ("faster_at_equal_cost_and_success", old, observation("new", seconds_to_first_verified_success=4)),
            ("cheaper_at_equal_success", old, observation("new", ordinary_cost=8)),
            ("more_success_at_equal_cost_or_time", dict(old, verified_success=False), observation("new")),
        ):
            with self.subTest(key=key):
                self.assertIs(self.review([prior], [later])["comparisons"]["axes"][key], True)
        for later in (observation("no-clock", elapsed_seconds=1),
                      observation("expensive", ordinary_cost=15, seconds_to_first_verified_success=2),
                      observation("unsupported", verified_success=False)):
            self.assertIsNone(self.review([old], [later])["comparisons"]["axes"]["faster_at_equal_cost_and_success"])
        no_success = self.review([dict(old, verified_success=False)], [observation("lost", verified_success=False)])
        self.assertNotIn("cost_per_verified_success", no_success["comparisons"])

    def test_identical_exposure_links_count_once(self):
        later = observation("new")
        review = self.review([observation("old")], [later, later])
        self.assertEqual(1, review["later"]["exposures"])

    def test_extra_constraints_bind_both_periods(self):
        for field in ("stage", "tolerances", "witness", "source_revision", "policy", "edition"):
            with self.subTest(field=field):
                old = observation("old")
                after = observation("new", scope=scope(**{field: "different"}))
                review = self.review([old], [after])
                self.assertEqual([field], review["excluded"][0]["missing"])
                self.assertFalse(review["comparisons"])

    def test_change_in_premise_reopens_only_affected_comparison(self):
        review = self.review([observation("old")], [observation("new"),
                             observation("different", scope=scope(protocol_revision="v2"))])
        self.assertEqual(["new"], review["later_ids"])
        self.assertEqual(["protocol_revision"], review["excluded"][0]["changed"])

    def test_incomplete_or_mixed_cost_never_uses_zero(self):
        for row, missing in [(observation("new", verification_cost=None), "complete cost attribution"),
                             (observation("new", currency="USD"), "comparable cost currency")]:
            with self.subTest(missing=missing):
                review = self.review([observation("old")], [row])
                self.assertIn(missing, review["missing"])
                self.assertNotIn("cost_per_exposure", review["comparisons"])
                self.assertIn("success_rate", review["comparisons"])

    def test_invalid_or_absent_later_observation_never_proves_gain(self):
        for later in ([], [observation("new", ordinary=False)], [observation("new", correction_revision="other")],
                      [observation("old")], [observation("new"), observation("new", recurrence=True)]):
            with self.subTest(later=later):
                review = self.review([observation("old")], later)
                self.assertIsNone(review["recurrence_rate"])
                self.assertEqual({}, review["comparisons"])
                self.assertIn("later ordinary exposure", review["missing"])

    def test_missing_recurrence_result_is_distinct_from_zero_recurrence(self):
        review = self.review([observation("old")], [observation("new", recurrence=None)])
        self.assertIsNone(review["recurrence_rate"])
        self.assertIn("later recurrence results", review["missing"])


if __name__ == "__main__":
    unittest.main()
