"""Reasons of a decision: weighing without invented inputs, the reader of a stored decision and the complete chain."""

import hashlib
import json
import os
from pathlib import Path
import pty
import re
import select
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from harness import cli, commands, decision_memory, decisions, operations, policy, registry, reporting
from harness.decisions import weigh
from harness.state import Store, digest
import test_goal_execution as goal_fixtures

ROOT = Path(__file__).resolve().parents[1]
COMMAND = [sys.executable, "-B", str(ROOT / "scripts" / "eng_sk.py")]
FORBIDDEN = re.compile(r"\byours?\b|provisional", re.I)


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
        self.assertEqual(found["needs"], ["the weight of life"])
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
        for asked in ("next spring", "2026-13-40", 2026):
            found = decisions.compare_outcome(dict(expected, uncertainty=0), dict(
                evidence_id="log", as_of=asked, observed=dict(seen, value=7, uncertainty=0)))
            self.assertEqual((found["result"], found["flags"]["information"]), ("met", "INCOMPLETE"))
            row, = found["flags"]["missing"]
            self.assertEqual(row["field"], "date of the question")
            self.assertIn(repr(asked), row["affects"])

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

    def test_short_prompt_preserves_owner_reason_or_pointer_without_permission(self):
        for index, name in enumerate(("Pin P-7", "Price table import", "Humidity sensor H7")):
            with self.subTest(name=name):
                ident = f"choice-{index}"
                self.choose(ident, name)
                related = operations.related_recall(self.store, self.store.snapshot(), name)
                reply = operations.fit_recall({}, related, lambda value: value)
                item, = reply["recall"]
                hint = item["decision_context"]
                self.assertEqual(hint, dict(owner_reason="stated", authority="NONE",
                                            open=f"eng_sk status {ident} --detail decisions"))
                self.assertNotIn("rejected", json.dumps(hint))

    def test_missing_private_or_changed_decision_keeps_only_the_pointer(self):
        self.choose("choice", "pump")
        for reason in ("password in drawer", "/home/user/local", "x" * operations.MAX_HOOK_BYTES, None, "changed"):
            with self.subTest(reason=reason):
                state = self.store.snapshot()
                event = state["decision_events"]["choice"]
                event["record"]["reasons"] = [reason]
                if reason != "changed":
                    event["fingerprint"] = digest(event["record"])
                related = operations.related_recall(self.store, state, "pump")
                item, = operations.fit_recall({}, related, lambda value: value)["recall"]
                self.assertEqual(item["decision_context"], dict(authority="NONE", open="eng_sk status choice --detail decisions"))
                if reason == "changed":
                    self.assertIn("digest", item["reason"])
        self.assertEqual(operations.related_recall(self.store, self.store.snapshot(), "pump")["decision_hints"]
                         ["choice"]["owner_reason"], "stated")

    def test_prompt_hook_delivers_current_choice_with_chain_after_supersession(self):
        self.choose("first", "Pin P-7")
        self.choose("second", "Pin P-7", "B", previous="first")
        reply = cli.prompt_reply(self.store, dict(prompt="Review the mechanical design of pin P-7."))
        self.assertLessEqual(operations.hook_size(reply), operations.MAX_HOOK_BYTES)
        text = reply["hookSpecificOutput"]["additionalContext"]
        item, = json.loads(text.rsplit("Routing decision: ", 1)[1])["recall"]
        self.assertEqual(item["reference"]["id"], "second")
        self.assertEqual(item["decision_context"]["owner_reason"], "stated")
        self.assertEqual(item["decision_context"]["authority"], "NONE")
        chain = decision_memory.chain(self.store, self.store.snapshot(), "second", operations.PRIVATE_TEXT)
        self.assertEqual([row["id"] for row in chain["decisions"]], ["first", "second"])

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


    def test_a_negation_in_a_condition_leaves_the_vpn_order(self):
        for text in ("Connect the VPN if it is not connected.", "Connect the VPN when you are not on site.",
                     "Require the VPN when the site is not local.", "VPN confirmation is mandatory when no exception exists.",
                     "Connect the VPN before web access unless the host is not external.", "If the site is not local, connect the VPN.",
                     "When the site is not local connect the VPN.", "The VPN is required for hosts not in the list.",
                     "Connectez le VPN si le site n'est pas local.", "Connect the VPN without delay."):
            self.assertIs(policy.vpn_rule(text), True, text)

    def test_the_condition_of_a_vpn_order_stands_before_or_after_it(self):
        for text, condition in (
                ("Connect the VPN before each download from the supplier.", "before each download from the supplier"),
                ("Before you copy the drawings, connect the VPN.", "Before you copy the drawings"),
                ("Before each upload to the archive connect the VPN.", "Before each upload to the archive"),
                ("When you read the price list, use the VPN.", "When you read the price list"),
                ("- The VPN is required for the **supplier portal**.", "for the supplier portal"),
                ("Remind the author to connect the VPN and obtain confirmation before web access.", "before web access"),
                ("Use the VPN for downloads, uploads and mail transfers.", "for downloads, uploads and mail transfers"),
                ("Avant chaque téléchargement, connectez le VPN.", "Avant chaque téléchargement"),
                ("Utilisez le VPN pour copier les plans du fournisseur.", "pour copier les plans du fournisseur")):
            self.assertIs(policy.vpn_rule(text), True, text)
            self.assertEqual(policy.vpn_condition(text), condition, text)
        for text in ("The VPN is mandatory.", "Always connect the VPN.", "Never browse without the VPN.", "VPN: yes", "Le VPN est obligatoire.",
                     "Keep the VPN on and ask the owner before a release.", "The VPN must be on, and ask the owner before a release.",
                     "Before a release ask the owner, and connect the VPN.", "The VPN is mandatory, also for downloads.",
                     "Connect the VPN before a download; the VPN is mandatory."):
            self.assertIs(policy.vpn_rule(text), True, text)
            self.assertIsNone(policy.vpn_condition(text), text)

    def policy_of(self, instructions, **rules):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        home = Path(folder.name).resolve()
        (home / "project/.engineering-skills").mkdir(parents=True)
        (home / "project/AGENTS.md").write_text(instructions)
        if rules:
            (home / "project/.engineering-skills/policy.json").write_text(json.dumps(rules))
        with patch.dict(os.environ, XDG_STATE_HOME=str(home / "state")):
            store = Store(home / "project")
            state = store.snapshot()

        found = policy.resolve(store, state)
        return found, lambda scope: policy.vpn_state(found, scope)

    def test_a_named_work_limits_the_vpn_order_to_this_work(self):
        needed = "on, not confirmed"
        for text, inside, outside in (
                ("Connect the VPN before each download from the supplier.", "supplier catalogue", "bearing loads"),
                ("The VPN is required for the archive portal.", "drawings of the archives", "pump prices"),
                ("Avant chaque copie des plans, connectez le VPN.", "plans du pont", "prix de l'acier")):
            with self.subTest(text=text):
                found, asks = self.policy_of(text + "\n")
                row, = found["restrictions"]
                self.assertEqual((found["vpn"], row["rule"], row["text"], row["applies"]),
                                 (False, "require_vpn", text, policy.VPN_NAMED_WORK))
                self.assertIn(row["condition"], text)
                self.assertEqual(asks(inside), needed)
                self.assertEqual(asks(outside), "off")

    def test_an_order_without_a_checkable_condition_holds_for_each_scope(self):
        needed = "on, not confirmed"
        limited = "Connect the VPN before each download from the supplier.\n"
        for text, rules in (
                ("The VPN is mandatory.\n", {}), ("Connect the VPN before web access.\n", {}),
                ("Connect the VPN when you are not on site.\n", {}), ("Connect the VPN if it is not connected.\n", {}),
                ("Use the VPN during office hours.\n", {}), ("Use the VPN for security.\n", {}),
                ("Connect the VPN before you start the work.\n", {}), ("Use the VPN for downloads and at all other times.\n", {}),
                ("The VPN is required for hosts not in the list.\n", {}), (limited + "\nThe VPN is mandatory.\n", {}),
                (limited, dict(require_vpn=True))):
            with self.subTest(text=text, rules=rules):
                found, asks = self.policy_of(text, **rules)
                self.assertTrue(found["vpn"])
                self.assertEqual(asks("bearing loads"), needed)

    def test_a_second_order_owns_its_own_condition(self):
        for text in ("The VPN is mandatory, and before a release tell the owner.", "The VPN is mandatory and before a release tell the owner.",
                     "The VPN is mandatory, before a release tell the owner.", "The VPN is mandatory: before a release tell the owner.",
                     "Before a release tell the owner and connect the VPN.", "Before a release tell the owner, connect the VPN.",
                     "The VPN is mandatory, when a download fails, stop.", "The VPN is required (see the plan for the release).",
                     "The VPN is mandatory because we download files for the hospital.", "The VPN is mandatory, e.g. for downloads.",
                     "Never disconnect the VPN before the release ends.",
                     "Le VPN est obligatoire, et avant une livraison prévenez le responsable."):
            with self.subTest(text=text):
                self.assertIs(policy.vpn_rule(text), True)
                self.assertIsNone(policy.vpn_condition(text))
        text = "Before each download connect the VPN, and before a release tell the owner."
        self.assertEqual(policy.vpn_condition(text), "Before each download")

    def test_a_condition_that_names_no_separate_work_holds_each_scope(self):
        needed = "on, not confirmed"
        for text in ("The VPN is mandatory, and before a release tell the owner.", "The VPN is mandatory for our company.",
                     "The VPN is mandatory for this client.", "The VPN is mandatory for contributors.",
                     "The VPN is mandatory for all agents and tools.", "The VPN is mandatory for partners with access to the drawings.",
                     "Use the VPN for all traffic.", "Use the VPN for every connection.", "Connect the VPN before any outgoing connection.",
                     "Connect the VPN before any HTTP request.", "Connect the VPN before any API call.", "Connect the VPN before any remote access.",
                     "Connect the VPN before any command.", "Before each prompt, connect the VPN.", "Connect the VPN before each step.",
                     "Connect the VPN during execution.", "Use the VPN for the whole duration.", "Use the VPN for legal purposes.",
                     "Connect the VPN before you run a script.", "Connect the VPN before contacting any outside service.",
                     "Use the VPN for downloads and any other connection.", "Use the VPN for downloads and for all contributors.",
                     "Use the VPN for downloads and otherwise.", "The VPN is mandatory (for example for downloads).",
                     "Le VPN est obligatoire pour les agents.", "Connectez le VPN avant toute connexion sortante.",
                     "Connectez le VPN avant chaque commande.", "Le VPN est obligatoire pour notre client."):
            with self.subTest(text=text):
                found, asks = self.policy_of(text + "\n")
                self.assertTrue(found["vpn"])
                self.assertEqual(asks("bearing loads"), needed)

    def test_a_wide_word_beside_a_named_work_leaves_the_limit(self):
        for text, inside in (
                ("The VPN is required for the client portal.", "portal prices"),
                ("Connect the VPN before any access to the supplier catalogue.", "supplier parts"),
                ("Connect the VPN before you open the remote archive.", "archive index"),
                ("The VPN is required for the archive portal and its pages.", "archive index"),
                ("Use the VPN for access to the supplier and archive portals.", "supplier parts"),
                ("The VPN is required: for downloads, uploads and mail transfers.", "uploads of drawings"),
                ("Connect the VPN before a release and tell the owner.", "release notes"),
                ("Le VPN est obligatoire pour le portail du fournisseur.", "portail des prix")):
            with self.subTest(text=text):
                found, asks = self.policy_of(text + "\n")
                self.assertEqual((found["vpn"], found["restrictions"][0]["applies"]), (False, policy.VPN_NAMED_WORK))
                self.assertEqual((asks(inside), asks("bearing loads")), ("on, not confirmed", "off"))

    def test_an_order_without_a_condition_adds_no_field_to_the_policy(self):
        found, _ = self.policy_of("The VPN is mandatory.\n")
        self.assertEqual([set(row) for row in found["restrictions"]], [{"rule", "source"}])
        found, _ = self.policy_of("The VPN is mandatory.\n\nConnect the VPN before web access.\n")
        self.assertEqual([row.get("condition") for row in found["restrictions"]], [None, "before web access"])

    def test_other_forms_of_a_vpn_order_set_the_requirement(self):
        for text in ("Turn the VPN on before each download.", "Switch the VPN on first.", "Keep the VPN connected.",
                     "Stay on the VPN during research.", "It is forbidden to search while the VPN is off.", "VPN: yes",
                     "Mettez le VPN en marche avant la recherche.", "Gardez le VPN actif.", "Do not search if the VPN is not connected.",
                     "No VPN, no web access.", "Web access without a VPN is prohibited.", "The VPN must never stay off.",
                     "VPN connection is not only recommended but required.", "Connect the VPN and check the VPN status."):
            self.assertIs(policy.vpn_rule(text), True, text)

    def test_a_vpn_sentence_that_the_code_does_not_understand_is_not_decided(self):
        for text in ("Conecte la VPN antes de buscar.", "VPN ist Pflicht.", "Do not use the VPN except abroad.", "The VPN must be off.",
                     "No VPN unless the site is external.", "When you connect the VPN, write the time.", "The VPN is slow.",
                     "Never search without the VPN client.", "Do not worry if the VPN is off.", "Use a cable when the VPN fails."):
            self.assertIsNone(policy.vpn_rule(text), text)
        for text in ("VPN: off", "# VPN", "Turn the VPN off after the download.", "Connect the VPN if you want.", "You may use a VPN.",
                     "The report describes the VPN of the customer.", "Never use the VPN before midnight.", "N'utilisez pas le VPN."):
            self.assertIs(policy.vpn_rule(text), False, text)

    def test_a_sentence_of_the_user_gives_one_vpn_setting(self):
        for setting, sentences in {
                "on": ("Connect the VPN before web access.", "Always use the VPN.", "Never turn the VPN off.", "VPN: on",
                       "Ask for the VPN before each download.", "Le VPN est obligatoire.", "You must use the VPN.", "Don't turn off the VPN.",
                       "Don't work without the VPN.", "You must not turn the VPN off.", "I want you to use the VPN.", "Active le VPN.",
                       "Ne coupe pas le VPN.", "N'\u00e9teins pas le VPN.", "No VPN, no web access.",
                       "The VPN is required for the archive portal and its pages.", "Each download needs the VPN."),
                "off": ("Work without the VPN.", "No VPN needed.", "Turn the VPN off.", "I don't need the VPN.", "VPN: off", "Pas besoin de VPN.",
                        "OK, no VPN needed, start the download.", "The VPN is not needed for this work.", "Ne pas utiliser de VPN.", "You must not use the VPN."),
                "confirmed": ("I am on the VPN.", "The VPN is connected.", "OK, I am already on the VPN, start the download.",
                              "Je suis sur le VPN."),
                None: ("Is the VPN connected?", "If I am on the VPN, start.", "Design a site where the VPN is required for remote access.",
                       "Add a rule: the VPN is mandatory.", "Turn off the VPN of the test bench.", "Write a test: the VPN is connected.",
                       "The VPN client must be updated.", "Check the VPN.", "The VPN was connected yesterday.",
                       "The old design had no VPN.", "The pump station needs no VPN.", "Change the text to VPN is not needed.",
                       "The old design is simple, no VPN needed.", "The note states that no VPN is needed.", "I am probably on the VPN.",
                       "I think I am on the VPN.", "Maybe turn the VPN off.", "The VPN is running, review its firewall load.",
                       "The remote operators must use the VPN.", "The plant needs a VPN.", "Never expose the controller without a VPN.",
                       "Enable the VPN in the installer.")}.items():
            for sentence in sentences:
                with self.subTest(sentence=sentence):
                    self.assertEqual(policy.vpn_setting(sentence), setting)

    def test_a_vpn_order_for_a_client_and_a_kept_vpn_set_the_requirement(self):
        for text in ("Use the VPN for client work.", "Never turn the VPN off.", "Ask for the VPN before each download."):
            self.assertIs(policy.vpn_rule(text), True, text)

    def test_a_long_vpn_line_is_read_in_a_short_time(self):
        start = time.process_time()
        for part in ("no search if ", "not ", "please ", "before ", "the vpn "):
            policy.vpn_rule(part * 400 + "vpn")
            policy.vpn_condition("connect the vpn " + part * 400 + "vpn")
        self.assertLess(time.process_time() - start, 5)


class Caller(unittest.TestCase):
    """Each call runs the command in a fresh process of a disposable project."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.project = self.home / "project"
        self.project.mkdir()
        self.env = {**{key: value for key, value in os.environ.items() if key in ("PATH", "LANG", "TMPDIR")},
                    "HOME": str(self.home), "CODEX_HOME": str(self.home / ".codex"),
                    **{f"XDG_{name}_HOME": str(self.home / name.lower()) for name in ("STATE", "CONFIG", "CACHE")}}
        with patch.dict(os.environ, self.env):
            self.store = Store(self.project)

    def cli(self, *arguments, value=None, code=0):
        done = subprocess.run([*COMMAND, *arguments], cwd=self.project, env=self.env, text=True, capture_output=True,
                              input="" if value is None else json.dumps(value), timeout=60, check=False)
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return json.loads(done.stdout) if done.stdout else json.loads(done.stderr)

    def decide(self, record):
        """Type the confirmation that the terminal shows. Return the text that the owner reads."""
        source, out = self.home / "in.json", self.home / "out.json"
        source.write_text(json.dumps(record))
        pid, terminal = pty.fork()
        if pid == 0:
            os.chdir(self.project)
            os.dup2(0, 9)  # keep the terminal open for the child process
            os.dup2(os.open(source, os.O_RDONLY), 0)
            for number in (1, 2):
                os.dup2(os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), number)
            os.execve(COMMAND[0], [*COMMAND, "decide"], self.env)
        shown, sent, limit = b"", False, time.time() + 60
        while time.time() < limit:
            if select.select([terminal], [], [], 0.5)[0]:
                try:
                    part = os.read(terminal, 65536)
                except OSError:
                    break
                if not part:
                    break
                shown += part
                found = re.search(rb"Type (confirm [0-9a-f]+)", shown)
                if found and not sent:
                    os.write(terminal, found[1] + b"\n")
                    sent = True
        code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
        os.close(terminal)
        self.assertEqual(code, 0, out.read_text())
        return shown.decode("utf-8", "replace")

    CASES = (
        ("Pin P-7", "slot depth", "stock use", "Why is the slot depth of pin P-7 one quarter?"),
        ("Price table import", "import mode", "speed", "Continue the price table import."),
        ("Humidity sensor H7", "mounting height", "accuracy", "Who chose the mounting height of humidity sensor H7?"))

    def question(self, about, name, criterion, **changes):
        return dict(dict(
            id=name, object=about, question_type="design", statement=f"Which {name}?", conditions=dict(phase="test"),
            options=options("first", "second", "third"), criteria=[goal(criterion), dict(id="holds", kind="constraint")],
            claims=[dict(sure("c1", "first", criterion, 9, unit="1", origin="measurement"),
                         source=dict(title="Test record", edition="2", locator="row 4")),
                    dict(sure("c2", "second", criterion, 5, unit="1", origin="calculation"),
                         source=dict(title="Method note", locator="line 9")),
                    dict(says("c3", "third", "holds", "against", origin="observation"),
                         source=dict(title="Bench log", locator="run 2")),
                    dict(says("c4", "first", "holds", origin="observation"), source=dict(title="Bench log", locator="run 1"))]), **changes)

    def choose(self, ident, question, option="first", previous=None, **fields):
        return self.decide(dict(event_id=ident, action="select_option", question=question, option_id=option,
                                reasons=["It needs one tool."], rejected=dict(second="It needs two tools."),
                                previous_decision_id=previous, **fields))

    def test_a_short_request_gives_the_choice_with_its_reasons_and_evidence(self):
        for number, (about, name, criterion, _) in enumerate(self.CASES):
            shown = self.choose(f"choice-{number}", self.question(about, name, criterion))
            self.assertIn("Choice: first", shown)
            self.assertIn("Reasons: It needs one tool.", shown)
            self.assertNotRegex(shown, FORBIDDEN)
        before = (self.store.base / "state.json").read_bytes()
        for number, (about, name, _, text) in enumerate(self.CASES):
            with self.subTest(about):
                found = self.cli("recall", text)["context"]["decisions"]
                item, = found["items"]
                self.assertEqual((found["total"], item["id"], item["object"], item["chosen"]["id"], item["reasons"]),
                                 (1, f"choice-{number}", about, "first", ["It needs one tool."]))
                rejected = {row["id"]: row for row in item["rejected"]}
                self.assertEqual((rejected["second"]["reason"], rejected["third"]["reason"], rejected["third"]["excluded_by"]),
                                 ("It needs two tools.", None, ["c3"]))
                self.assertEqual([(row["id"], row["kind"]) for row in item["for"]],
                                 [("c1", "measurement"), ("c2", "calculation"), ("c4", "observation")])
                self.assertEqual([row["id"] for row in item["against"]], ["c3"])
                self.assertEqual((item["authority"]["decided_by"], item["reuse"]["authority"], item["agrees_with_recommendation"]),
                                 ("owner", "NONE", True))
                self.assertTrue(item["reopen"]["change_condition"])
                for part in ("Reasons: It needs one tool.", "Reason: It needs two tools.", "publication Test record, 2",
                             "Decided by the owner", "grants no permission"):
                    self.assertIn(part, item["text"])
                self.assertNotRegex(item["text"], FORBIDDEN)
                held = self.cli(*shlex.split(item["open"])[1:])
                self.assertEqual((held["total"], {row["publication"] for row in held["sources"]}),
                                 (1, {"Test record, 2", "Method note", "Bench log"}))
        other = self.cli("recall", "Paint the garden gate G-1.")
        self.assertEqual((other["context"]["decisions"]["total"], other["status"]), (0, "EMPTY"))
        self.assertEqual((self.store.base / "state.json").read_bytes(), before)

    def test_a_later_choice_replaces_the_earlier_one_and_the_chain_names_each_change(self):
        question = self.question("Pin P-7", "slot depth", "stock use")
        self.choose("old", question)
        changed = json.loads(json.dumps(question))
        changed["claims"][0]["source"]["edition"] = "3"
        changed["claims"] = [row for row in changed["claims"] if row["id"] != "c2"] + [says("c9", "second", "stock use", value=6, unit="1")]
        self.choose("new", changed, previous="old")
        items = self.cli("recall", "pin P-7")["context"]["decisions"]
        self.assertEqual([row["id"] for row in items["items"]], ["new"])
        held = self.cli("status", "new", "--detail", "decisions")
        self.assertEqual([row["id"] for row in held["decisions"]], ["old", "new"])
        self.assertEqual(held["decisions"][1]["changes"], [
            dict(claim="c1", change="different", fields=["source"]), dict(claim="c2", change="absent"), dict(claim="c9", change="new")])
        self.assertIn("A later choice replaces this one", held["decisions"][0]["text"])

    def test_an_observation_outside_the_limit_opens_the_question(self):
        expected = dict(quantity="loss", value=8, unit="kPa", uncertainty=0, direction="at_most")
        self.choose("choice", self.question("Pump P-1", "size", "flow"), expected_outcome=expected)
        self.assertEqual(self.cli("recall", "pump P-1")["context"]["decisions"]["items"][0]["reopen"]["status"], "open")
        self.decide(dict(event_id="seen", action="outcome", decision_event_id="choice", evidence_id="log",
                         observed=dict(quantity="loss", value=9, unit="kPa", uncertainty=0)))
        item, = self.cli("recall", "pump P-1")["context"]["decisions"]["items"]
        self.assertEqual((item["reopen"]["status"], item["reopen"]["observations"], item["flags"]["result"]), ("reopen", ["seen"], "FAIL"))
        held = self.cli("status", "choice", "--detail", "decisions")
        self.assertEqual([row["id"] for row in held["decisions"]], ["choice", "seen"])
        self.assertIn("Result of the comparison: not_met", held["text"])

    def test_an_owner_rule_is_stored_with_the_choice_and_an_old_choice_says_not_recorded(self):
        with patch.dict(os.environ, self.env):
            operations.record_conflict_decision(self.store, dict(event_id="rule-1", action="rule_approve", rule=dict(
                project=self.store.key, domain="layout", operation="choose", field="size", purpose="unspecified",
                conditions={}, exclusions=[], source_priority=[], continuation_limit="draft", owner="operator",
                rationale="Use stock sizes.", revision=1, expiry=9999999999)))
        self.choose("choice", self.question("Pump P-1", "size", "flow"))
        item, = self.cli("recall", "pump P-1")["context"]["decisions"]["items"]
        self.assertEqual([(row["event_id"], row["rationale"], row["not_given"]) for row in item["policy"]],
                         [("rule-1", "Use stock sizes.", ["domain", "operation"])])
        self.assertEqual([row["id"] for row in self.cli("status", "choice", "--detail", "decisions")["decisions"]], ["rule-1", "choice"])
        with patch.dict(os.environ, self.env), self.store.transaction() as state:
            # An event of an earlier version holds no policy, no time and no weighing.
            event = state["decision_events"]["choice"]
            for key in ("policy", "time"):
                del event[key]
            event["result"] = dict(question_id="size", object="Pump P-1", option_id="first")
            del event["record"]["reasons"]
            del state["decision_records"]
        item, = self.cli("recall", "pump P-1")["context"]["decisions"]["items"]
        self.assertEqual((item["policy"], item["reasons"], item["recommendation"], item["authority"]["recorded_at"]), (None,) * 4)
        self.assertLessEqual({"policy", "reasons", "recommendation", "time"}, {row["field"] for row in item["missing"]})
        self.assertIn("Reasons: not recorded.", item["text"])
        self.assertIn("Owner rules at the time of the choice: not recorded.", item["text"])
        held = self.cli("status", "choice", "--detail", "decisions")
        self.assertFalse(held["decisions"][-1]["intact"])
        self.assertIn("differs from its digest", held["text"])

    def test_the_status_command_lists_each_vpn_sentence_that_it_does_not_decide(self):
        (self.project / "AGENTS.md").write_text("Conecte la VPN antes de buscar.\n")
        found = self.cli("control", "/eng_sk_vpn status")["policy"]
        self.assertEqual((found["vpn"], [(row["state"], row["text"]) for row in found["restrictions"]]),
                         (False, [("not decided", "Conecte la VPN antes de buscar.")]))
        (self.project / "AGENTS.md").write_text("Connect the VPN when you are not on site.\n")
        self.assertTrue(self.cli("control", "/eng_sk_vpn status")["policy"]["vpn"])

    def test_the_status_and_the_off_command_show_the_condition_of_a_vpn_order(self):
        (self.project / "AGENTS.md").write_text("Connect the VPN before each upload to the archive.\n")
        shown = dict(condition="before each upload to the archive", text="Connect the VPN before each upload to the archive.",
                     applies=policy.VPN_NAMED_WORK)
        for found in (self.cli("inspect")["policy"], self.cli("control", "/eng_sk_status")):
            row, = found["restrictions"]
            self.assertEqual({key: row[key] for key in shown}, shown)
        off = self.cli("control", "/eng_sk_vpn off")
        row, = off["policy"]["restrictions"]
        self.assertEqual({key: row[key] for key in shown}, shown)
        self.assertEqual(row["overridden"], "the user set the VPN check to off")
        receipt = cli.handoff_receipt(commands.parse("/eng_sk_vpn off"), "project", off)
        self.assertEqual((receipt["effective"], receipt["policy_reason"]), (False, None))

    def test_private_text_stays_in_the_journal_and_the_named_command_shows_it(self):
        secret = "/" + "home/someone/plans/"
        question = self.question("Pump P-1", "size", "flow", conditions=dict(phase="test", place=secret + "lab"))
        question["claims"][0].update(conditions=secret + "a", text=secret + "b", scope=secret + "c",
                                     source=dict(title="Test record", locator=secret + "d"))
        question["criteria"].append(goal(secret + "mass"))
        shown = self.choose("choice", question, expected_outcome=dict(
            quantity=secret + "log", value=8, unit="kPa", uncertainty=0, direction="at_most"))
        self.assertIn("Choice: first", shown)
        with patch.dict(os.environ, self.env), self.store.transaction() as state:
            event = state["decision_events"]["choice"]
            event["record"]["reasons"] = ["The password is in the drawer."]
            event["fingerprint"] = digest(event["record"])
        item, = self.cli("recall", "pump P-1")["context"]["decisions"]["items"]
        held = self.cli("status", "choice", "--detail", "decisions")
        for value in (item, held):
            self.assertNotIn("someone", json.dumps(value))
            self.assertNotIn("drawer", json.dumps(value))
        self.assertEqual((item["reasons"], item["conditions"], item["for"][0]["value"]), (None, dict(phase="test", place=None), 9))
        self.assertIn("Reasons: withheld", item["text"])
        rows = {row["field"]: row for row in item["missing"] if "protected word" in (row["affects"] or "")}
        self.assertLessEqual({"reasons", "conditions.place", "for.conditions", "for.text", "for.source.locator",
                              "reopen.expected_outcome.quantity"}, set(rows))
        command = re.search(r"eng_sk status .* --detail record", rows["reasons"]["affects"])[0]
        stored, = self.cli(*shlex.split(command)[1:])["records"]
        self.assertEqual((stored["kind"], stored["record"]["record"]["reasons"]), ("decision", ["The password is in the drawer."]))
        self.assertEqual(stored["record"]["record"]["question"]["claims"][0]["source"]["locator"], secret + "d")

    def test_the_stored_record_belongs_to_its_owner(self):
        self.choose("choice", self.question("Pump P-1", "size", "flow"))
        with patch.dict(os.environ, self.env), self.store.transaction() as state:
            state["decision_events"]["choice"]["actor"] = "other"
        reply = self.cli("status", "choice", "--detail", "record", code=2)
        self.assertEqual(reply["status"], "BLOCKED")
        self.assertNotIn("one tool", json.dumps(reply))
        self.assertIn("prepared job unavailable", self.cli("status", "nothing", "--detail", "record", code=2)["reason"])

    def test_a_choice_with_a_date_in_words_stays_readable(self):
        shown = self.choose("choice", self.question("Pump P-1", "size", "flow", as_of="spring 2026"))
        self.assertIn("Missing: date of the question", shown)
        found = self.cli("recall", "pump P-1")["context"]
        item, = found["decisions"]["items"]
        self.assertEqual((item["reasons"], [row for row in found["gaps"] if row["field"] == "decisions"]), (["It needs one tool."], []))
        row, = [row for row in item["missing"] if row["field"] == "date of the question"]
        self.assertIn("'spring 2026' is no ISO date", row["affects"])
        held = self.cli("status", "choice", "--detail", "decisions")
        self.assertEqual((held["total"], held["diagnostics"]), (1, []))

    def test_the_named_object_comes_first_and_each_choice_gives_its_match(self):
        with patch.dict(os.environ, self.env):
            for number, about in enumerate(("Pump R-1", "Pump P-1", "Pump P-10", "Pump R-1")):
                question = self.question(about, "size" if number < 3 else "colour", "flow")
                operations.record_conflict_decision(self.store, dict(
                    event_id=f"k{number}", action="select_option", question=question, option_id="first", reasons=["stated"],
                    previous_decision_id=None))
        items = self.cli("recall", "pump R-1")["context"]["decisions"]["items"]
        self.assertEqual([row["id"] for row in items[:2]], ["k3", "k0"])
        self.assertEqual(items[0]["match"]["reason"], "same object")
        self.assertGreater(len(items), 2)
        for row in items[2:]:
            self.assertNotEqual(row["match"]["reason"], "same object")

    def test_the_owner_of_a_later_rule_reaches_the_reader(self):
        self.choose("choice", self.question("Pump P-1", "size", "flow"))
        with patch.dict(os.environ, self.env):
            operations.record_conflict_decision(self.store, dict(event_id="rule-1", action="rule_approve", rule=dict(
                project=self.store.key, domain="layout", operation="choose", field="size", purpose="unspecified",
                conditions={"object": "Pump P-1"}, exclusions=[], source_priority=[], continuation_limit="draft", owner="workshop lead",
                rationale="Use stock sizes.", revision=1, expiry=9999999999)))
        context = self.cli("recall", "pump P-1")["context"]
        rule, = [row for row in context["instructions"]["items"] if row["origin"] == "decision-rule"]
        self.assertEqual((rule["owner"], rule["event_id"], context["decisions"]["items"][0]["policy"]), ("workshop lead", "rule-1", []))
        item, = self.cli("status", "rule-1", "--detail", "decisions")["decisions"]
        self.assertEqual((item["rule"]["owner"], item["rule"]["conditions"]), ("workshop lead", {"object": "Pump P-1"}))
        self.assertIn("Owner of the rule: workshop lead.", item["text"])
        self.choose("later", self.question("Pump P-1", "colour", "flow"))
        later = self.cli("status", "later", "--detail", "decisions")["decisions"][-1]
        self.assertIn("Use stock sizes., owner workshop lead", later["text"])

    def test_a_changed_choice_is_marked_in_the_recall(self):
        self.choose("choice", self.question("Pump P-1", "size", "flow"))
        item, = self.cli("recall", "pump P-1")["context"]["decisions"]["items"]
        self.assertTrue(item["intact"])
        with patch.dict(os.environ, self.env), self.store.transaction() as state:
            state["decision_events"]["choice"]["record"]["reasons"] = ["another reason"]
        item, = self.cli("recall", "pump P-1")["context"]["decisions"]["items"]
        self.assertFalse(item["intact"])
        self.assertIn("The record differs from its digest", item["text"])

    def test_a_record_of_another_session_is_named_in_the_chain(self):
        self.choose("old", self.question("Pump P-1", "size", "flow"))
        self.choose("new", self.question("Pump P-1", "size", "flow"), previous="old")
        with patch.dict(os.environ, self.env), self.store.transaction() as state:
            state["decision_events"]["old"]["actor"] = "other"
        held = self.cli("status", "new", "--detail", "decisions")
        self.assertEqual([row["id"] for row in held["decisions"]], ["new"])
        row, = [row for row in held["missing"] if row["field"] == "decision old"]
        self.assertIn("the record belongs to another session", row["affects"])

    def test_an_unknown_id_and_the_present_details_keep_their_replies(self):
        self.assertIn("prepared job unavailable", self.cli("status", "nothing", "--detail", "decisions", code=2)["reason"])
        self.assertIn("prepared job unavailable", self.cli("status", "nothing", "--detail", "task", code=2)["reason"])


class GoalRecords(unittest.TestCase):
    """The scheduler runs in this process with invented operations. The readers run in fresh processes."""

    def setUp(self):
        self.goals = goal_fixtures.GoalExecutionTests()
        self.goals.setUp()
        self.addCleanup(self.goals.doCleanups)
        self.store, self.project = self.goals.store, self.goals.project
        entry = self.project / "open-check.py"
        result = dict(result=2, flags=dict(result="PASS", information="INCOMPLETE", validity=[],
                                           missing=[dict(field="revision of the drawing", affects="the measured length")]))
        entry.write_text(f"import json\nprint(json.dumps({result!r}))\n", encoding="utf-8")
        staged = registry.stage(self.store, dict(
            entry=entry.name, owner="fixture", source="fixture", role="mechanical-engineer", operation="open-check",
            term="fixture check", conditions=self.goals.conditions, checks=["result"],
            cases=[dict(input={"value": 2}, expected=result)]))
        registry.activate(self.store, "open-check", staged["revision"], None, "reviewer")

    def ref(self, request_id, operation="fixture-conversion", value=2):
        # Each request has its own input: no receipt of another request can take its place.
        request = dict(request_id=request_id, input=dict(value=value, trial=request_id), conditions=self.goals.conditions)
        self.goals.tools.invoke("prepare", request, operation=operation)
        (self.project / f"{request_id}.json").write_text(json.dumps(dict(request, operation=operation)), encoding="utf-8")
        return dict(request_id=request_id, path=f"{request_id}.json", operation=operation,
                    input_digest=digest(request["input"]), request_digest=digest(request))

    def cli(self, *arguments, value=None):
        done = subprocess.run([*COMMAND, *arguments], cwd=self.project, text=True, capture_output=True, timeout=60,
                              input="" if value is None else json.dumps(value), check=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return json.loads(done.stdout)

    def records(self):
        return sorted(self.store.snapshot()["decision_records"].values(), key=lambda row: row["sequence"])

    def test_a_goal_to_the_end_records_each_decision_and_repeats_the_first_open_point(self):
        refs = [self.ref("measure-1", "open-check"), self.ref("compare-2"), self.ref("conclude-3")]
        self.goals.goal("G", refs)
        self.assertEqual(self.records(), [])
        result = operations.continue_goal(self.store, "measure-1")
        self.assertEqual(result["goal_summary"]["status"], "complete")
        rows = self.records()
        self.assertEqual([(row["request_id"], row["action"]) for row in rows],
                         [("measure-1", "continue"), ("compare-2", "continue"), ("conclude-3", "continue"), (None, "stop")])
        for row in rows:
            self.assertEqual((row["level"], row["level_set_by"]), ("to_goal", dict(by="user", reference="operator:G")))
            self.assertTrue(decision_memory.record_is_intact(row))
        self.assertEqual(rows[0]["warnings"], [])
        for row in rows[1:]:
            self.assertEqual([(item["request_id"], item["field"]) for item in row["warnings"]], [("measure-1", "revision of the drawing")])
        self.assertEqual(rows[-1]["reason"], "3 of 3 completion checks and 3 of 3 targets pass")
        self.assertEqual([row["flags"]["information"] for row in rows], ["COMPLETE"] * 3 + ["INCOMPLETE"])
        warning, = result["goal_summary"]["warnings"]
        self.assertIn("Open point of the earlier request measure-1: revision of the drawing", warning["text"])
        held = self.cli(*shlex.split(result["goal_summary"]["decisions_command"])[1:])
        system = [row for row in held["decisions"] if row["kind"] == "system-decision"]
        self.assertEqual([row["id"] for row in system], [row["id"] for row in rows])
        self.assertIn("Level of freedom: to_goal, set by the user with operator:G.", held["text"])
        self.assertNotRegex(held["text"], FORBIDDEN)
        self.assertTrue(any(row["field"].startswith("owner decision of the goal") for row in held["missing"]))
        report = self.cli("report", value=dict(request_id="conclude-3", original_request="Report the length.", sections=[
            dict(kind="dictionary", data=dict(terms=dict(length="The measured length.")))]))
        self.assertEqual(report["decisions"]["command"], "eng_sk status conclude-3 --detail decisions")
        self.assertIn(report["decisions"]["command"], report["markdown"])
        self.assertIn("Open point of the earlier request measure-1: revision of the drawing", report["markdown"])

    def test_a_second_run_leaves_each_earlier_record_equal(self):
        refs = [self.ref("first"), self.ref("second")]
        self.goals.goal("G", refs, checks=[dict(id="c", request_id="second", check_id="result", kind="effect", expected=3)])
        operations.continue_goal(self.store, "first")
        before = json.dumps(self.records())
        operations.continue_goal(self.store, "first")
        middle = self.records()
        self.assertEqual(json.dumps(middle[:len(json.loads(before))]), before)
        self.assertEqual([row["action"] for row in middle[len(json.loads(before)):]], ["leave_out", "leave_out"])
        operations.continue_goal(self.store, "first")
        self.assertEqual(self.records(), middle)

    def test_each_level_enters_the_record_with_the_one_who_set_it(self):
        for number, (level, action) in enumerate((("ask", "ask"), ("draft", "stop"), ("inherit", "continue"))):
            ref = self.ref(f"job-{number}")
            self.goals.goal(f"G{number}", [ref], preference=level)
            try:
                operations.continue_goal(self.store, ref["request_id"])
            except ValueError as error:
                self.assertNotEqual(action, "continue", str(error))
            row = self.records()[-1]
            # The goal value `inherit` states no level, so the default applies.
            stated = (level, dict(by="user", reference=f"operator:G{number}")) if level != "inherit" else (
                "through_stage", dict(by="default"))
            self.assertEqual((row["request_id"], row["action"], row["level"], row["level_set_by"]),
                             (ref["request_id"], action, *stated))
        ref = self.ref("bare")
        self.goals.goal("bare", [ref])
        with self.store.transaction() as state:
            del state["decision_goals"]["bare"]["preference"]
        operations.continue_goal(self.store, "bare")
        self.assertEqual((self.records()[-1]["level"], self.records()[-1]["level_set_by"]), ("through_stage", dict(by="default")))
        operations.record_conflict_decision(self.store, dict(
            event_id="slow", action="preference", preference="ask", scope=dict(request_id="late")))
        self.goals.goal("late", [self.ref("late")])
        operations.continue_goal(self.store, "late")
        row = self.records()[-1]
        self.assertEqual((row["action"], row["level"], row["level_set_by"]), ("ask", "ask", dict(by="user", reference="slow")))

    def test_a_goal_choice_and_a_reused_receipt_name_the_other_possibility(self):
        source = self.project / "choice.json"
        source.write_text(json.dumps(dict(count=2)))
        source.chmod(0o600)
        evidence = [dict(kind="project", path="choice.json", sha256=digest(source.read_bytes()), field="count", value=2)]
        self.goals.goal("G", [self.ref("left"), self.ref("right", value=3)], checks=[
            dict(id="c", request_id="left", check_id="result", kind="effect", expected=2)],
            targets=[dict(id="t", request_id="left")],
            decision_choices=[dict(id="side", request_ids=["left", "right"], field="value", value=2, evidence=evidence)])
        operations.continue_goal(self.store, "left")
        rows = self.records()
        self.assertEqual([(row["request_id"], row["action"]) for row in rows],
                         [("left", "select"), ("left", "continue"), ("right", "leave_out"), (None, "stop")])
        self.assertEqual([row["id"] for row in rows[0]["alternatives"]], ["right"])
        self.assertEqual((rows[0]["sources"][0]["locator"], rows[2]["reason"]), ("choice.json", "the goal choice side selects left"))
        request = dict(request_id="one", input={"value": 7}, conditions=self.goals.conditions)
        for name in ("one", "two"):
            self.goals.tools.invoke("prepare", dict(request, request_id=name), operation="fixture-conversion")
            operations.run(self.store, name)
        row = self.records()[-1]
        self.assertEqual((row["request_id"], row["action"], row["choice"]), ("two", "select", "one"))
        self.assertIn("same method, input, conditions", row["reason"])

    def test_a_reused_calculation_leaves_a_record(self):
        entry = self.project / "double.py"
        entry.write_text("import json, sys\nprint(json.dumps(dict(result=json.load(open(sys.argv[1]))['length'] * 2)))\n", encoding="utf-8")
        staged = registry.stage(self.store, dict(
            entry=entry.name, owner="fixture", source="fixture", role="mechanical-engineer", operation="double", term="length",
            conditions={"unit": "mm"}, checks=["result"], cases=[dict(input={"length": 2}, expected={"result": 4})],
            calculation=dict(access="read-only", deterministic=True, inputs=["length"], assumptions={"unit": "mm"},
                             formula="result = length * 2", result_reference="result")))
        registry.activate(self.store, "double", staged["revision"], None, "reviewer")
        for name in ("one", "two"):
            operations.prepare(self.store, "double", dict(request_id=name, conditions={"unit": "mm"}, input={
                "length": 3, "object": "beam", "purpose": "bending", "input_revision": "R1"}))
            job = operations.run(self.store, name)
        self.assertEqual((job["calculation_record"]["reused_from"]["request_id"], "reuse" in job), ("one", False))
        row, = self.records()
        self.assertEqual((row["request_id"], row["action"], row["choice"]), ("two", "select", "one"))
        self.assertIn("the same calculation with the same inputs", row["reason"])

    def test_a_conflict_choice_of_the_owner_is_in_the_chain_of_its_request(self):
        self.ref("first")
        job = self.store.snapshot()["jobs"]["first"]
        rows = [dict(outcome_digest=letter * 64, outcome=dict(result=dict(gap=value)), sources=[dict(id=f"receipt-{letter}", digest=letter)])
                for letter, value in (("a", 3), ("b", 5))]
        conflict = operations.record_conflict(self.store, dict(
            conflict=True, fingerprint="f" * 64, alternatives=rows, differing_fields=["result.gap"]), job=job)
        operations.record_conflict_decision(self.store, dict(
            event_id="owner-1", action="select", conflict_id=conflict["id"], selection="a" * 64, comparison_fingerprint="f" * 64))
        for ident in ("first", conflict["id"], "owner-1"):
            held = self.cli("status", ident, "--detail", "decisions")
            item, = [row for row in held["decisions"] if row["id"] == "owner-1"]
            self.assertEqual((item["kind"], item["chosen"]["id"], [row["id"] for row in item["rejected"]], item["intact"]),
                             ("conflict-decision", "a" * 64, ["b" * 64], True))
            self.assertEqual([row["field"] for row in item["missing"]], ["reasons"])
        page = self.cli("recall", f"Continue the {self.goals.conditions['object']}.")
        self.assertEqual([row["id"] for row in page["context"]["decisions"]["items"]], ["owner-1"])

    def test_a_changed_record_is_shown_as_changed(self):
        self.goals.goal("G", [self.ref("first")])
        operations.continue_goal(self.store, "first")
        with self.store.transaction() as state:
            min(state["decision_records"].values(), key=lambda row: row["sequence"])["reason"] = "another reason"
        held = self.cli("status", "first", "--detail", "decisions")
        self.assertEqual([row["intact"] for row in held["decisions"] if row["kind"] == "system-decision"], [False, True])
        self.assertIn("The record differs from its digest", held["text"])
        with self.store.transaction() as state:
            del state["decision_records"]
        held = self.cli("status", "first", "--detail", "decisions")
        self.assertTrue(any(row["field"] == "decisions of the system" for row in held["missing"]))


class Reports(unittest.TestCase):
    def render(self, decision, items):
        return reporting.decision(dict(decisions=[decision], items=items))

    def test_the_decision_section_gives_the_owner_and_the_order_of_each_receipt(self):
        row = dict(id="D1", statement="Accept the drawing.", owner="drawing expert", reasons=["The marks agree."], uses=["reader"])
        for sequence, receipt, order in ((2, 1, "before the action"), (1, 2, "after the action"), (1, 1, "unknown"),
                                         (None, 1, "unknown"), (2, None, "unknown"), (2, True, "unknown")):
            found = self.render(dict(row, sequence=sequence), [dict(name="reader", sequence=receipt)])
            self.assertEqual((found["decisions"][0]["uses"][0]["order"], found["complete"]), (order, order == "before the action"))
        found = self.render(dict(id="D2", uses=["reader"], sequence=2), [])
        self.assertEqual((found["decisions"][0]["owner"], found["complete"]), (None, False))
        self.assertIn("- Owner: not recorded", found["markdown"])

    def test_the_workflow_regression_expectations_stay_equal(self):
        data = json.loads((ROOT / "tests/fixtures/workflow_regression.json").read_text())
        self.assertEqual(hashlib.sha256(json.dumps(data["expectations"], sort_keys=True).encode()).hexdigest(),
                         "167cf8ac9f9559db1bc166f523578ac0c652da09d8646dfb14c1004e6d998e36")

    def test_a_recommended_option_prints_its_record_and_an_infeasible_one_gives_a_gap(self):
        row = dict(id="s", subject="Shelf", function="Carries load", scope="S", scope_role="target", verdict="FAIL",
                   evidence_status="complete", deviation="Bends 5 mm", requirement="At most 1 mm", consequence="The door jams",
                   interfaces="Wall", check="Measure", action="Replace", identity="s", conditions="C", method="Fit the plate",
                   evidence=[dict(source="k:s:1", locator="p1", claim="4 mm", revision=1)],
                   recommendation=dict(alternative="6 mm plate", basis="Cheap."))
        for feasible, gaps in ((False, 1), (True, 0), (None, 0)):
            option = dict(name="6 mm plate", reason="Fails in buckling.", method="Bolt the plate.", limit="Below 80 degC",
                          **({} if feasible is None else dict(feasible=feasible)))
            made = reporting.report(dict(request_id="r", original_request="Which plate?", delivery=[dict(row, alternatives=[option])]))
            for part in ("**Recommendation.** 6 mm plate", "Fails in buckling.", "Bolt the plate.", "Limit: Below 80 degC"):
                self.assertIn(part, made["markdown"])
            self.assertEqual("not feasible" in made["markdown"], feasible is False)
            self.assertEqual(len([gap for gap in made["delivery"]["gaps"] if gap["decision"] == "recommendation"]), gaps)


class RequiredClaims(unittest.TestCase):
    def test_units_enter_the_comparison(self):
        def result(*rows, **spec):
            found = operations.required_result(dict(provisions=[
                dict(claim=value, **(dict(unit=unit) if unit else {})) for value, unit in rows]), spec, "ok")
            return found["status"], found["reason"]

        self.assertEqual(result((10, "mm"), (1, "cm"))[0], "PASS")
        self.assertEqual(result((10, "mm"), (10.0, "mm"))[0], "PASS")
        self.assertEqual(result((10, None), (10.0, None))[0], "PASS")
        self.assertEqual(result((10, "mm"), (10, "cm")), ("CONFLICT", "contradictory applicable provisions: 10 mm and 10 cm"))
        self.assertIn("measure two quantities", result((10, "mm"), (10, "kg"))[1])
        status, reason = result((10, "mm"), (10, None))
        self.assertEqual(status, "UNKNOWN")
        self.assertIn("10 (no unit stated)", reason)
        self.assertEqual(result(("oak", None), ("ash", None))[0], "CONFLICT")
        self.assertEqual(result((True, None), (1, None))[0], "CONFLICT")

    def test_the_expectation_uses_the_unit_of_the_matching_record(self):
        def result(value, unit, expected, **spec):
            return operations.required_result(dict(provisions=[dict(claim=value, unit=unit)]), dict(spec, expected_claim=expected), "ok")["status"]

        self.assertEqual(result(10, "mm", 10.0, matching=dict(unit="mm")), "PASS")
        self.assertEqual(result(10, "mm", 1, expected_unit="cm"), "PASS")
        self.assertEqual(result(10, "mm", 11, matching=dict(unit="mm")), "FAIL")
        self.assertEqual(result(10, "mm", 10), "UNKNOWN")
        self.assertEqual(result(10, "mm", 10, expected_unit="kg"), "CONFLICT")


if __name__ == "__main__":
    unittest.main()
