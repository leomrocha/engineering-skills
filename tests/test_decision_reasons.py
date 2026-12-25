"""Reasons of a decision: weighing without invented inputs, the reader of a stored decision and the complete chain."""

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness import decisions, operations, policy
from harness.decisions import weigh
from harness.state import Store


def options(*names):
    return [dict(id=name, statement=f"Use {name}") for name in names]


def goal(ident, direction="higher", **fields):
    return dict(id=ident, kind="goal", direction=direction, **fields)


def says(ident, option, criterion=None, side="for", **fields):
    return dict(id=ident, option_id=option, side=side, criterion_id=criterion, evidence_id="e-" + ident, text="stated", **fields)


def sure(ident, option, criterion, value, **fields):
    return says(ident, option, criterion, value=value, uncertainty=0, **fields)


def fields(result, name):
    return [row["id"] for row in result["missing"] if row["field"] == name]


class Weighing(unittest.TestCase):
    def test_a_complete_question_has_no_missing_input(self):
        for kind in ("design", "value"):
            result = weigh(dict(question_type=kind, options=options("A", "B"), criteria=[goal("life"), goal("mass", "lower")], claims=[
                sure("1", "A", "life", 9), sure("2", "B", "life", 3), sure("3", "A", "mass", 1), sure("4", "B", "mass", 2)]))
            self.assertEqual(result["recommendation"]["option_id"], "A")
            self.assertEqual(result["recommendation"]["reason"], "A equals or exceeds each other option on each criterion.")
            self.assertEqual((result["missing"], result["different_conditions"], result["no_option_left"]), ([], [], []))

    def test_a_constraint_without_a_claim_is_named_beside_the_recommendation(self):
        question = dict(question_type="design", options=options("A", "B"), criteria=[dict(id="fits", kind="constraint"), goal("cost", "lower")],
                        claims=[sure("1", "A", "cost", 1), sure("2", "B", "cost", 2), says("3", "B", "fits")])
        result = weigh(question)
        self.assertEqual(result["recommendation"]["option_id"], "A")
        self.assertIn(dict(option_id="A", criterion_id="fits"), result["unknown"])
        self.assertIn("No claim states that A meets the constraint fits.", result["recommendation"]["reason"])
        self.assertIn("evidence on fits for A appears", result["recommendation"]["change_condition"])
        met = weigh(dict(question, claims=[*question["claims"], says("4", "A", "fits")]))
        self.assertEqual((met["unknown"], met["recommendation"]["reason"]),
                         ([], "A equals or exceeds each other option on each criterion."))
        excluded = weigh(dict(question, claims=[*question["claims"], says("4", "A", "fits", "against")]))
        self.assertEqual((excluded["recommendation"]["option_id"], excluded["unknown"]), ("B", []))

    def test_constraints_that_exclude_each_option_are_named_with_their_claims(self):
        result = weigh(dict(options=options("A", "B"), criteria=[dict(id="G1", kind="constraint"), dict(id="G2", kind="constraint")],
                            claims=[says("1", "A", "G1", "against"), says("2", "B", "G2", "against")]))
        reason = result["recommendation"]["reason"]
        for part in ("No option stays open", "A: the constraint G1 excludes it (claim 1)", "B: the constraint G2 excludes it (claim 2)"):
            self.assertIn(part, reason)
        self.assertNotIn("further criterion", reason)
        self.assertEqual([(row["option_id"], row["criterion_ids"], row["claim_ids"]) for row in result["no_option_left"]],
                         [("A", ["G1"], ["1"]), ("B", ["G2"], ["2"])])

    def test_values_on_two_conditions_are_no_contradiction(self):
        def result(second, **more):
            return weigh(dict(options=options("A"), criteria=[goal("d")], claims=[
                sure("1", "A", "d", 50.018, unit="mm", conditions="20 degC"),
                sure("2", "A", "d", 50.064, unit="mm", **(dict(conditions=second) if second else {}), **more)]))

        two, one, absent = result("60 degC"), result("20 degC"), result(None)
        self.assertEqual((two["contradictions"], two["conflict_effect"]), ([], []))
        self.assertEqual([(row["value"], row["basis"]) for row in two["different_conditions"][0]["values"]],
                         [(50.018, dict(conditions="20 degC")), (50.064, dict(conditions="60 degC"))])
        self.assertEqual((len(one["contradictions"]), one["contradictions"][0]["basis"], one["different_conditions"]),
                         (1, dict(conditions="20 degC"), []))
        self.assertEqual((absent["contradictions"], fields(absent, "conditions")), ([], ["2"]))
        self.assertEqual({row["range"][0] for row in two["scores"]}, {row["range"][0] for row in one["scores"]})
        datum = result("20 degC", datum="face B")
        self.assertEqual((datum["contradictions"], len(datum["different_conditions"])), ([], 1))

    def test_a_constraint_under_two_conditions_names_the_conditions(self):
        result = weigh(dict(options=options("A"), criteria=[dict(id="holds", kind="constraint")], claims=[
            says("cold", "A", "holds", conditions="20 degC"), says("hot", "A", "holds", "against", conditions="60 degC")]))
        self.assertEqual((result["contradictions"], result["excluded"], result["recommendation"]["option_id"]), ([], [], None))
        self.assertIn("the conditions that apply to holds", result["needs"])
        same = weigh(dict(options=options("A"), criteria=[dict(id="holds", kind="constraint")], claims=[
            says("yes", "A", "holds"), says("no", "A", "holds", "against")]))
        self.assertEqual((len(same["contradictions"]), same["needs"]), (1, ["a decision on the claims that disagree"]))

    def test_an_absent_direction_ranks_no_option(self):
        def result(low, *criteria):
            return weigh(dict(question_type="design", options=options("A", "B"), criteria=list(criteria),
                              claims=[sure("1", "A", "mass", 9), sure("2", "B", "mass", low)]))

        for criterion in ("mass", dict(id="mass", kind="goal"), dict(id="mass", kind="goal", direction="better")):
            found = result(5, criterion)
            self.assertEqual((found["recommendation"]["option_id"], fields(found, "direction")), (None, ["mass"]))
            self.assertEqual({tuple(row["range"]) for row in found["scores"]}, {(0, 1)})
            self.assertIn("the direction of mass", found["recommendation"]["reason"])
        self.assertEqual({tuple(row["range"]) for row in result(9, dict(id="mass", kind="goal"))["scores"]}, {(1, 1)})
        self.assertEqual(result(5, goal("mass"))["recommendation"]["option_id"], "A")
        self.assertEqual(result(5, goal("mass", "lower"))["recommendation"]["option_id"], "B")

    def test_an_absent_kind_excludes_nothing_and_leaves_the_option_undecided(self):
        def result(**criterion):
            values = [] if criterion.get("kind") == "constraint" else [sure("3", "A", "noise", 1), sure("4", "B", "noise", 2)]
            return weigh(dict(question_type="design", options=options("A", "B"), criteria=[dict(id="noise", direction="lower", **criterion), goal("life")],
                              claims=[says("loud", "A", "noise", "against"), sure("1", "A", "life", 9), sure("2", "B", "life", 3), *values]))

        found = result()
        self.assertEqual((found["excluded"], found["recommendation"]["option_id"], fields(found, "kind")), ([], None, ["noise"]))
        self.assertIn("As a constraint it excludes A (claim loud)", found["recommendation"]["reason"])
        self.assertEqual(result(kind="goal")["recommendation"]["option_id"], "A")
        self.assertEqual(result(kind="constraint")["recommendation"]["option_id"], "B")

    def test_an_absent_question_type_stays_absent(self):
        question = dict(options=options("A", "B"), criteria=[goal("life")], claims=[sure("1", "A", "life", 9), sure("2", "B", "life", 3)])
        found = weigh(question)
        self.assertEqual((found["question_type"], found["recommendation"]["option_id"]), (None, "A"))
        self.assertEqual([row["field"] for row in found["missing"]], ["question_type"])
        self.assertEqual(weigh(dict(question, question_type="design"))["question_type"], "design")

    def test_an_absent_uncertainty_keeps_the_value_and_is_named(self):
        question = dict(question_type="design", options=options("A", "B"), criteria=[goal("life")],
                        claims=[says("1", "A", "life", value=9), sure("2", "B", "life", 3)])
        found = weigh(question)
        self.assertEqual((found["recommendation"]["option_id"], fields(found, "uncertainty")), ("A", ["1"]))
        self.assertIn("The claim 1 states no uncertainty.", found["recommendation"]["reason"])
        found = weigh(dict(question, claims=[says("1", "A", "life", value=[8, 9]), sure("2", "B", "life", 3)]))
        self.assertEqual(fields(found, "uncertainty"), [])

    def test_an_absent_weight_beside_a_weight_has_no_upper_end(self):
        def result(**weight):
            return weigh(dict(question_type="design", options=options("A", "B"),
                              criteria=[goal("mass", weight=[3, 5], set_by="owner"), goal("life", **weight)],
                              claims=[sure("1", "A", "mass", 9), sure("2", "B", "mass", 3), sure("3", "A", "life", 4), sure("4", "B", "life", 5)]))

        found = result()
        self.assertEqual((found["recommendation"]["option_id"], fields(found, "weight")), (None, ["life"]))
        found = result(weight=[0, 1], set_by="owner")
        self.assertEqual((found["recommendation"]["option_id"], fields(found, "weight")), ("A", []))

    def test_a_tie_of_tests_needs_a_stated_value_on_both_sides(self):
        def result(first, second):
            row = dict(predictions=dict(leak="rise", lock="flat"))
            return decisions.next_test(dict(options=options("leak", "lock"), tests=[
                dict(row, id="silent", **first), dict(row, id="stated", **second)]))

        found = result({}, dict(risk=1, cost=1))
        self.assertEqual((found["test_id"], found["equal_tests"]), (None, ["silent", "stated"]))
        self.assertEqual([(row["field"], row["id"]) for row in found["missing"]], [("risk", "silent"), ("cost", "silent")])
        self.assertIn("silent states no risk and no cost", found["reason"])
        found = result(dict(cost=5), dict(cost=1))
        self.assertEqual((found["test_id"], fields(found, "risk")), ("stated", ["silent", "stated"]))
        found = result(dict(risk=2, cost=1), dict(risk=1, cost=5))
        self.assertEqual((found["test_id"], found["missing"], found["equal_tests"]), ("stated", [], []))
        self.assertEqual(result(dict(risk=1, cost=1), dict(risk=1, cost=1))["test_id"], "silent")


class Comparisons(unittest.TestCase):
    def test_an_outcome_without_an_uncertainty_keeps_its_result_and_names_it(self):
        for value, result, word in ((8, "met", "PASS"), (9, "not_met", "FAIL")):
            expected, seen = dict(quantity="loss", value=8, unit="kPa", direction="at_most"), dict(quantity="loss", value=value, unit="kPa")
            found = decisions.compare_outcome(expected, dict(evidence_id="log", observed=seen))
            self.assertEqual((found["result"], found["flags"]["result"], found["flags"]["information"]), (result, word, "INCOMPLETE"))
            self.assertEqual(fields(found, "uncertainty"), ["expected_outcome", "observed"])
            self.assertIn("No uncertainty is stated for expected_outcome and observed", found["reason"])
            found = decisions.compare_outcome(dict(expected, uncertainty=0), dict(evidence_id="log", observed=dict(seen, uncertainty=0)))
            self.assertEqual((found["result"], found["missing"], found["flags"]["information"]), (result, [], "COMPLETE"))
        found = decisions.compare_outcome(dict(expected, uncertainty=0), dict(evidence_id="log", observed=dict(seen, value=8, uncertainty=0.5)))
        self.assertEqual((found["result"], found["flags"]["result"]), ("unknown", "INCONCLUSIVE"))

    def limit(self, value, uncertainty=None, datum=(None, None)):
        source = lambda ident: dict(kb="k", kind="statement", id=ident, locator="p1", revision=1)  # noqa: E731
        basis = dict(scope="S", conditions="C")
        claims = [dict(id=ident, value=number, unit="mm", quantity="gap", applicability=basis, use="numeric", source=source(ident),
                       **(dict(datum=name) if name else {})) for ident, number, name in (("o", value, datum[0]), ("l", 10, datum[1]))]
        spec = dict(observed="o", limit="l", unit="mm", bound="maximum", **(dict(uncertainty=uncertainty) if uncertainty else {}))
        row = dict(id="i", subject="gap", function="Seals", scope_role="target", identity="i", limit_check=spec, **basis)
        return decisions.produce_characteristic_delivery(
            dict(claims=claims, transfer=dict(numeric=dict(status="AVAILABLE", claim_ids=["o", "l"]))), dict(characteristics=[row]))[0]

    def test_a_limit_check_without_uncertainty_or_datum_gives_a_result_with_an_open_point(self):
        for value, word in ((9.99, "PASS"), (10.4, "FAIL")):
            row = self.limit(value)
            self.assertEqual((row["verdict"], row["flags"]["result"], row["flags"]["information"]), (word, word, "INCOMPLETE"))
            self.assertEqual({(item["field"], item["id"]) for item in row["flags"]["missing"]} & {
                ("uncertainty", "o"), ("datum", "o"), ("datum", "l")}, {("uncertainty", "o"), ("datum", "o"), ("datum", "l")})
            self.assertIn("The records state no uncertainty and no datum", row["deviation"])
        self.assertEqual((self.limit(9.99)["evidence_status"], self.limit(9.99).get("missing_facts")), ("complete", None))
        stated = self.limit(9.9, dict(lower=0.05, upper=0.05, unit="mm"), ("face", "face"))
        self.assertEqual((stated["verdict"], stated["flags"]["information"], stated["flags"]["missing"]), ("PASS", "COMPLETE", []))
        crossing = self.limit(9.9, dict(lower=0.2, upper=0.2, unit="mm"), ("face", "face"))
        self.assertEqual((crossing["verdict"], crossing["flags"]["result"]), ("UNKNOWN", "INCONCLUSIVE"))
        one_datum = self.limit(9.9, datum=("face", None))
        self.assertEqual((one_datum["verdict"], one_datum["flags"]["result"]), ("UNKNOWN", "UNKNOWN"))


class Choices(unittest.TestCase):
    """The confirmation in the terminal belongs to the command. These tests use the journal function that it calls."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        home = Path(folder.name).resolve()
        environment = patch.dict(os.environ, {"XDG_STATE_HOME": str(home / "state"), "XDG_CONFIG_HOME": str(home / "config")})
        environment.start()
        self.addCleanup(environment.stop)
        (home / "project").mkdir()
        self.store = Store(home / "project")

    def choose(self, event_id, about, option="A", previous=None):
        question = dict(id="material", options=options("A", "B"), criteria=[goal("life")],
                        claims=[sure("1", "A", "life", 9), sure("2", "B", "life", 3)], **(dict(object=about) if about else {}))
        return operations.record_conflict_decision(self.store, dict(
            event_id=event_id, action="select_option", question=question, option_id=option, reasons=["stated"],
            previous_decision_id=previous))

    def current(self, diagnostics=None):
        return {(row["object"], row["question_id"]): row["event_id"] for row in decisions.choice_states(
            self.store.snapshot()["decision_events"], self.store.actor, diagnostics)}

    def test_one_question_id_of_two_objects_gives_two_current_choices(self):
        self.choose("pump-1", "pump")
        self.choose("valve-1", "valve", "B")
        self.choose("none-1", None)
        self.assertEqual(self.current(), {("pump", "material"): "pump-1", ("valve", "material"): "valve-1", (None, "material"): "none-1"})
        with self.assertRaisesRegex(ValueError, "prior decision revision changed"):
            self.choose("valve-2", "valve", previous="pump-1")
        self.choose("valve-2", "valve", previous="valve-1")
        self.assertEqual(self.current()["pump", "material"], "pump-1")
        self.assertEqual(self.current()["valve", "material"], "valve-2")

    def test_an_old_or_unreadable_event_leaves_the_other_choices_readable(self):
        self.choose("pump-1", "pump")
        with self.store.transaction() as state:
            events = state["decision_events"]
            # An earlier version let the second object name the choice of the first object as its previous one.
            old = json.loads(json.dumps(events["pump-1"]))
            old["record"].update(event_id="valve-old", previous_decision_id="pump-1")
            old["record"]["question"]["object"] = old["result"]["object"] = "valve"
            events["valve-old"] = dict(old, sequence=2)
            events["bare"] = dict(actor=self.store.actor, sequence=3, record=dict(action="select_option", question=dict(id="q")))
            events["broken"] = dict(actor=self.store.actor, sequence=4, record="text")
        diagnostics = []
        self.assertEqual(self.current(diagnostics), {("pump", "material"): "pump-1", ("valve", "material"): "valve-old", (None, "q"): "bare"})
        self.assertEqual(diagnostics, ["malformed decision record broken"])


class PolicyInputs(unittest.TestCase):
    RULE = dict(project="p", domain="engineering", operation="audit", field="f", purpose="unspecified", conditions={},
                exclusions=[], expiry=9e9)

    def test_an_absent_domain_or_purpose_is_named(self):
        def missing(rule=self.RULE, **given):
            return policy.rule_applicability(rule, dict(dict(project="p", operation="audit"), **given), {}, now=0)

        self.assertEqual(missing(), ["domain"])
        self.assertEqual(missing(domain="engineering"), [])
        self.assertIsNone(missing(domain="medicine"))
        self.assertEqual(missing(dict(self.RULE, purpose="fit"), domain="engineering"), ["purpose"])

    def test_one_rule_still_decides_without_a_domain_and_names_it(self):
        def found(*rules, **given):
            state = dict(decision_rules={str(n): [dict(rule=rule, active=True)] for n, rule in enumerate(rules)})
            return policy.resolve_decision_rule(state, project="p", operation="audit", field="f",
                                                **{"domain": None, "purpose": None, **given}, now=0)

        one = found(self.RULE)
        self.assertEqual((one["rule"], one["rule_missing"]), (self.RULE, ["domain"]))
        self.assertIn("the request does not give: domain", one["reason"])
        self.assertEqual(found(self.RULE, domain="engineering")["rule_missing"], [])
        self.assertIsNone(found(self.RULE, dict(self.RULE, domain="medicine"))["rule"])
        fit = found(dict(self.RULE, purpose="fit"))
        self.assertEqual((fit["rule"], fit["rule_missing"], len(fit["undetermined"])), (None, ["purpose"], 1))

    def test_a_vpn_sentence_is_required_free_or_not_decided(self):
        for text in ("Connect the VPN before web access.", "The VPN must be connected before web access.", "VPN check mandatory",
                     "Remind the author to connect the VPN and obtain confirmation before web access.", "Never browse without the VPN.",
                     "Web research requires the VPN.", "Do not forget to connect the VPN.", "The VPN must be connected, no exceptions.",
                     "Connectez le VPN avant la recherche.", "Le VPN est obligatoire.", "Le VPN doit être connecté.", "Pas d'accès web sans VPN."):
            self.assertIs(policy.vpn_rule(text), True, text)
        for text in ("No VPN required.", "The VPN is optional.", "Optional VPN controls include on and off.", "Ne pas utiliser de VPN.",
                     "Le VPN n'est pas obligatoire.", "Do not connect the VPN.", "The menu shows the VPN state.", "Use a cable."):
            self.assertIs(policy.vpn_rule(text), False, text)
        for text in ("Is the VPN required?", "If the VPN is required, the launcher asks.", "The VPN client must be updated."):
            self.assertIsNone(policy.vpn_rule(text), text)
        self.assertEqual(policy.vpn_sentences("# Web\nBefore a search\nconnect the VPN. Then read.\n\n- No VPN here\n"),
                         ["Before a search connect the VPN.", "- No VPN here"])


if __name__ == "__main__":
    unittest.main()
