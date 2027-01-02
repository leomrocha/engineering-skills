"""Ranking, proposal and ordinary-use review for DreamOn consolidated evidence."""
import unittest

from kb.dreamon_analysis import PROPOSAL_FIELDS, SCOPE_FIELDS, analyse, operation_assessment, propose, rank_inputs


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
        self.assertEqual(["priority", "success", "failure"],
                         [row["id"] for row in analyse([dict(row, scope=scope()) for row in rows])])

    def test_ties_use_occurrences_then_id(self):
        rows = [record("z", occurrences=4), record("b", occurrences=4), record("a", occurrences=2)]
        self.assertEqual(["b", "z", "a"], [row["id"] for row in analyse(rows)])

    def test_unlevelled_group_count_uses_max_and_preserves_priorities(self):
        rows = [record("single", occurrences=1, bug_findings=1),
                record("double", occurrences=2, bug_findings=2),
                record("three", occurrences=1, bug_findings=3),
                record("safety", risk="safety", occurrences=1, bug_findings=1),
                record("interrupted", interrupted_effect=True, occurrences=1, bug_findings=1),
                record("high", bug_level="high", occurrences=1, bug_findings=1)]
        expected = ["interrupted", "high", "safety", "three", "double", "single"]
        self.assertEqual(expected, [row["id"] for row in rank_inputs(rows)])
        self.assertEqual(expected, [row["id"] for row in analyse(rows)])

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


    def test_interruption_safety_and_single_exception_survive_frequency(self):
        for state in (dict(interrupted_effect=True), dict(effect_state="UNCERTAIN"),
                      dict(effect_state="INTERRUPTED")):
            with self.subTest(state=state):
                rows = [record("routine", occurrences=900, priority=10),
                        record("safety", risk="safety", occurrences=1, valid_exception=True),
                        record("recovery", **state)]
                ordered = rank_inputs(rows, include_ranking=True)
                self.assertEqual(["recovery", "safety", "routine"], [row["id"] for row in ordered])
                self.assertTrue(ordered[1]["ranking"]["valid_exception"])
                self.assertNotIn("ranking", rows[0])

    def test_measure_directions_and_queue_analysis_agree(self):
        for field, a, b in (
            ("avoidable_delay_seconds", 5, 6), ("verified_success_rate", 0, 1),
            ("repeatability_rate", 0.4, 0.7), ("exposures", 5, 8),
            ("intervention_cost", dict(amount=10, currency="EUR", basis="task"),
             dict(amount=0, currency="EUR", basis="task")),
        ):
            with self.subTest(field=field):
                rows = [record(name, scope=scope(), **{field: value}) for name, value in (("a", a), ("b", b))]
                self.assertEqual("b", rank_inputs(rows)[0]["id"])
                result = analyse(rows)[0]
                self.assertEqual(("b", "CONSISTENT_ORDER"), (result["id"], result["ranking"]["comparison"]))

    def test_scope_and_invalid_measure_prevent_cost_comparison(self):
        price = dict(amount=1, currency="EUR", basis="goal")
        for change in (dict(scope=None), dict(scope=scope(units="mm")), dict(evidence=[]),
                       dict(scope=scope(tolerance=1)), dict(repeatability_rate=1.1),
                       dict(exposures=False), dict(avoidable_delay_seconds=-1),
                       dict(intervention_cost=dict(price, amount=float("nan")))):
            with self.subTest(change=change):
                rows = [record("a", scope=scope(), avoidable_expenditure=price),
                        record("b", scope=scope(), avoidable_expenditure=dict(price, amount=20)) | change]
                findings = analyse(rows)
                self.assertEqual("a", findings[0]["id"])
                self.assertFalse(any(row["ranking"]["comparable_expenditure"] for row in findings))

    def test_more_costly_intervention_prevents_weighted_tradeoff(self):
        def row(name, delay, amount):
            return record(name, scope=scope(), avoidable_delay_seconds=delay,
                          intervention_cost=dict(amount=amount, currency="USD", basis="goal"))
        results = analyse([row("b", 9, 4), row("a", 3, 1)])
        self.assertEqual(["a", "b"], [row["id"] for row in results])
        self.assertEqual(["TRADE_OFF"] * 2, [row["ranking"]["comparison"] for row in results])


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

    def test_local_repair_research_and_procedure_have_separate_authority(self):
        for action in ("REPAIR", "CONTROLLED_RESEARCH", "PROCEDURE_PROPOSAL", "NO_ACTION", "OTHER"):
            with self.subTest(action=action):
                checks = {"knowledge": self.check("FAIL")}
                remedy = self.proposal(checks)["remedy"] | {"action": action}
                proposal = self.proposal(checks, investigation={"remedy": remedy})
                self.assertEqual("NO_ACTION" if action == "OTHER" else action, proposal["action"])
                self.assertTrue(proposal["action_reason"])
                self.assertEqual(action == "REPAIR", proposal["implementation_candidate"])
                self.assertEqual("NONE", proposal["authority"])

    def test_partial_drafts_keep_original_recommendations_and_independent_observations(self):
        complete = dict.fromkeys(PROPOSAL_FIELDS, "checked requirement")
        known = dict(id="separate", scope={"component": "caller"},
                     statement="The retry fails when the dependency arrives.",
                     evidence=["journal:two"], prior_remedy={"claim": "Check the incoming rule before use."})
        for absent in (*PROPOSAL_FIELDS, "scope", "cause", "journal"):
            with self.subTest(absent=absent):
                row = record("first", text="The result changes with an invalid incoming rule.",
                             scope=scope(), observations=[known], revision="source-one",
                             investigation=dict(checks={"knowledge": self.check("FAIL")}, remedy=complete))
                initial = propose([row])[0]["proposal"]["draft"]
                if absent in PROPOSAL_FIELDS:
                    row["investigation"]["remedy"] = {key: value for key, value in complete.items() if key != absent}
                elif absent == "scope":
                    row.pop("scope")
                elif absent == "cause":
                    row["investigation"]["checks"] = {}
                else:
                    row["observation_gaps"] = [{"reason": "journal entry absent"}]
                result = propose([row])[0]["proposal"]
                self.assertEqual("NONE", result["draft"]["authority"])
                self.assertEqual(initial["observations"], result["draft"]["observations"])
                self.assertEqual("compare_prior_remedy",
                                 result["draft"]["observations"][0]["recommendation"]["operation"])
                self.assertTrue(result["draft"]["next_check"]["value"])
                self.assertNotEqual(initial, result["draft"])

    def test_operation_assessment_separates_branch_and_economic_conflicts(self):
        row = record("one", revision="R1")
        price = {"field": "cost", "values": [3, 5]}
        branch = {"field": "branch", "target": {"file": "harness/torque.py"}, "values": ["main", "test"]}
        for operation in ("permit_correction", "authorize", "implement", "verify_earlier"):
            with self.subTest(operation=operation):
                for conflicts, files, expected in (([price], ["harness/torque.py"], "PASS"),
                                                   ([branch], ["harness/torque.py"], "CONFLICT"),
                                                   ([branch], ["harness/other.py"], "PASS")):
                    result = operation_assessment(row, {"contradictions": conflicts, "missing": ["cost"]},
                                                  operation, scoped=True, files=files)
                    self.assertEqual(expected, result["result"])
                    self.assertEqual("NONE", result["authority"])
        self.assertEqual("CONFLICT", operation_assessment(row, {"contradictions": [price]},
                                                         "claim_economic_benefit")["result"])

    def test_uncertainty_or_nonlocal_action_never_allows_implementation(self):
        for change in (dict(valid_exception=True), dict(effect_state="UNCERTAIN"),
                       dict(eligible=False), dict(transfer=dict(source_scope=scope(), evidence=["receipt"])),
                       dict(journal_links=["missing"]), dict(follow_up={"reuse_invalidated": True}),
                       dict(investigation={"alternatives": "repair"}), dict(investigation={"contradictions": ["X"]})):
            with self.subTest(change=change):
                proposal = propose([record(scope=scope(), eligible=False)])[0]["proposal"] if "eligible" in change else (
                    self.proposal({"knowledge": self.check("FAIL")}, **change))
                self.assertEqual(("OPEN", "NO_ACTION", False),
                                 (proposal["status"], proposal["action"], proposal["implementation_candidate"]))

    def test_matching_history_avoids_duplicate_repair_and_blocks_ambiguous_reuse(self):
        prior = record("prior", scope=scope(), cause="knowledge")
        for items, expected in (([prior], "REUSE"), ([prior, dict(prior, id="other")], "NO_ACTION"),
                                ([dict(prior, missing=["cost"])], "NO_ACTION"),
                                ([dict(prior, status="STALE")], "NO_ACTION"),
                                ([dict(prior, follow_up={"decision": "REVIEW"})], "NO_ACTION")):
            with self.subTest(items=items):
                result = self.proposal({"knowledge": self.check("FAIL")}, investigation={"prior_proposals": items})
                self.assertEqual(expected, result["action"])
                self.assertFalse(result["implementation_candidate"])
                self.assertEqual(prior if expected == "REUSE" else None, result["reused_proposal"])

    def test_first_evidenced_decision_distinguishes_knowledge_setup_and_retrieval(self):
        order = ("knowledge", "inventory", "access", "configuration", "retrieval",
                 "selection", "calculation", "tool", "execution")
        for failure in ("knowledge", "access", "configuration", "retrieval", "selection", "execution"):
            earlier = order[:order.index(failure)]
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

    def test_keeps_later_conflicting_evidence_beside_first_failure(self):
        proposal = self.proposal({"knowledge": self.check("FAIL"), "execution": self.check("CONFLICT")},
                                 investigation={"contradictions": ["sources disagree on setup"]})
        self.assertEqual(proposal["first_cause"], "knowledge")
        self.assertEqual(proposal["status"], "OPEN")
        self.assertEqual(proposal["contradictions"][0], "sources disagree on setup")
        self.assertEqual(proposal["contradictions"][1]["step"], "execution")

    def test_verified_remedy_and_unresolved_source_each_hold_parent_proposal(self):
        scope_pins = dict(component="environment", requirement="preflight", revision="R1", conditions="offline")
        observation = dict(scope=scope_pins, prior_remedy=dict(claim="existing remedy", scope=scope_pins),
                           verification_receipts=[dict(scope=scope_pins, result="PASS", evidence="receipt", authenticated=True)])
        for fields, missing in (
            (dict(observations=[observation]), "observation evidence review"),
            (dict(observations=[dict(observation, verification_receipts=[])]), "observation evidence review"),
            (dict(observation_gaps=[{"reason": "unresolved ref"}]), "owned observation evidence"),
        ):
            with self.subTest(missing=missing):
                proposal = self.proposal({"knowledge": self.check("FAIL")}, **fields)
                self.assertEqual((proposal["status"], proposal["authority"]), ("OPEN", "NONE"))
                self.assertIn(missing, proposal["missing"])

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
                comparison = self.review([prior], [later])["comparisons"]
                self.assertIsNone(comparison["axes"][key])
                self.assertEqual(comparison["assessment_version"], 2)
                self.assertTrue(comparison["assessment"]["reasons"])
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


class ObservationDispositions(unittest.TestCase):
    def item(self, index, **changes):
        pins = dict(requirement="environment preflight", revision="R1", component="metadata cache",
                    conditions={"network": "offline"}, dependencies=["D1"])
        return dict(dict(source={"observation_index": index}, statement="private statement",
                         reported_cause="private cause", evidence=["private locator"], scope=pins), **changes)

    def proof(self, item, result="PASS", **changes):
        return dict(result=result, evidence=["check"], scope=dict(item["scope"], **changes),
                    properties=dict(origin="software_checks.observe", origin_verification="owner registration",
                                    integrity_verification="registration and execution digests", applicability="MATCH",
                                    revision_compatibility=True, completeness="COMPLETE", traceability="check",
                                    verification_result=result))

    def resolve(self, *items):
        finding, = analyse([record(observations=list(items), project="never a component")])
        proposal, = propose([finding])
        self.assertEqual(finding["observation_dispositions"], proposal["observation_dispositions"])
        self.assertEqual(proposal["proposal"]["authority"], "NONE")
        rows = finding["observation_dispositions"]
        for row in rows:
            self.assertEqual(row["authority"], "NONE")
            self.assertNotIn("private", repr(row))
        return rows

    def test_one_parent_distinguishes_verified_claimed_and_unremedied_observations(self):
        verified, claimed, unremedied, unresolved = [self.item(index) for index in range(4)]
        for row in (verified, claimed):
            row["prior_remedy"] = dict(claim="private remedy", scope=row["scope"])
        proof = self.proof(verified)
        verified["verification_receipts"] = [proof, proof]
        unresolved.update(reported_cause=None, scope={})
        rows = self.resolve(verified, claimed, unremedied, unresolved)
        self.assertEqual([row["observation_index"] for row in rows], list(range(4)))
        self.assertEqual([row["disposition"] for row in rows],
                         ["VERIFIED_REMEDY", "CLAIMED_REMEDY", "NO_REMEDY", "UNRESOLVED"])
        self.assertEqual(len(rows[0]["verification_scope_checks"]), 1)
        self.assertIsNone(rows[3]["component"])

    def test_reject_proof_with_a_different_requirement_revision_component_condition_or_dependency(self):
        item = self.item(0)
        item["scope"].update(discipline="software", operation="check", units="count",
                             timing="preflight", protocol_revision="v1",
                             constraints={"installation": {"disposable": False}})
        item["prior_remedy"] = dict(claim="private remedy", scope=item["scope"])
        for field in item["scope"]:
            with self.subTest(field=field):
                item["verification_receipts"] = [self.proof(item, **{field: "different"})]
                row, = self.resolve(item)
                self.assertEqual(row["disposition"], "CLAIMED_REMEDY")
                self.assertEqual(row["verification_scope_checks"][0]["changed"], [field])
        item["verification_receipts"] = [self.proof(item)]
        row, = self.resolve(item)
        self.assertEqual(row["disposition"], "VERIFIED_REMEDY")

    def test_unavailable_constraint_affects_only_its_observation_and_effect(self):
        affected = self.item(0, unknown_scope_constraints=["constraints"])
        independent = self.item(1)
        for item in (affected, independent):
            item["prior_remedy"] = dict(claim="private remedy", scope=item["scope"])
            item["verification_receipts"] = [self.proof(item)]
        rows = self.resolve(affected, independent)
        self.assertEqual([row["disposition"] for row in rows], ["CLAIMED_REMEDY", "VERIFIED_REMEDY"])
        self.assertEqual(rows[0]["next_fact"], "constraints")

        blocked = operation_assessment(record(observations=[affected]), {}, "authorize", scoped=True)
        allowed = operation_assessment(record(observations=[independent]), {}, "authorize", scoped=True)
        self.assertEqual((blocked["result"], blocked["information"], blocked["validity"]),
                         ("UNKNOWN", "INCOMPLETE", "NO_DATE_IN_SOURCE"))
        self.assertEqual(allowed["result"], "PASS")
        self.assertEqual(allowed["authority"], "NONE")

    def test_conflicting_applicable_receipts_leave_only_the_affected_observation_open(self):
        conflict, independent = self.item(0), self.item(1)
        for item in (conflict, independent):
            item["prior_remedy"] = dict(claim="private remedy", scope=item["scope"])
        conflict["verification_receipts"] = [self.proof(conflict), self.proof(conflict, "FAIL")]
        independent["verification_receipts"] = [self.proof(independent), self.proof(independent, "FAIL", revision="R0")]
        rows = self.resolve(conflict, independent)
        self.assertEqual([row["disposition"] for row in rows], ["CONFLICT", "VERIFIED_REMEDY"])
        self.assertEqual(rows[0]["next_fact"], "resolve conflicting verification results")

    def test_review_scope_disagreement_cannot_credit_otherwise_matching_proof(self):
        item = self.item(0, scope_conflicts=[dict(field="component", source="private one", review="private two")])
        item["prior_remedy"] = dict(claim="private remedy", scope=item["scope"])
        item["verification_receipts"] = [self.proof(item)]
        row, = self.resolve(item)
        self.assertEqual(row["disposition"], "CONFLICT")
        self.assertEqual(row["next_fact"], "resolve conflicting scope")

    def test_missing_component_proof_and_conflicting_remedy_scope_preserve_claim(self):
        item = self.item(0)
        item["prior_remedy"] = dict(claim="private remedy", scope=dict(item["scope"], revision="R0"))
        item["verification_receipts"] = [self.proof(item)]
        row, = self.resolve(item)
        self.assertEqual(row["disposition"], "CLAIMED_REMEDY")
        self.assertEqual(row["next_fact"], "remedy scope agreement")
        item["scope"]["component"] = None
        row, = self.resolve(item)
        self.assertEqual(row["next_fact"], "component")
        self.assertIsNone(row["component"])
        item = self.item(1)
        item["prior_remedy"] = dict(claim="private remedy", scope=item["scope"])
        item["verification_receipts"] = [dict(self.proof(item), evidence=None)]
        row, = self.resolve(item)
        self.assertEqual(row["next_fact"], "applicable passing verification")
        self.assertEqual(row["verification_scope_checks"], [])

    def test_same_index_in_separate_source_revisions_retains_distinct_observation_ids(self):
        rows = self.resolve(self.item(0, id="first"), self.item(0, id="second"))
        self.assertEqual([(row["observation_id"], row["observation_index"]) for row in rows],
                         [("first", 0), ("second", 0)])

    def test_empty_observation_input_preserves_legacy_proposal(self):
        self.assertEqual(self.resolve(), [])
