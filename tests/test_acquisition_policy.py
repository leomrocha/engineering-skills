"""Use no worker or source. Exercise the policy each caller checks before its effect."""
from copy import deepcopy
from itertools import product
import unittest

from harness import acquisition_policy as policy


def fixture(trigger="manual"):
    request = dict(project="project-a", discipline="mechanical", kb="mechanics", requirement="torque",
                   question="Which tolerance applies?", conditions={"load": 1}, revision=3, target="draft",
                   sources=["handbook", "manual"], expected_claim="A")
    request["key"] = policy.key(request)
    settings = dict(project=request["project"], mode=trigger, external=True, network=True,
                    effects=dict.fromkeys(policy.EFFECTS, "auto"), sources=list(request["sources"]),
                    limits=dict(seconds=5, tokens=33, calls=1, cost=2.5))
    return settings, request, dict(seconds=0, tokens=0, calls=0, cost=0)


class AcquisitionPolicy(unittest.TestCase):
    def check(self, scenario, effect, trigger="manual"):
        settings, request, spent = scenario
        answer = policy.check(settings, request, effect, trigger, spent)
        self.assertTrue(answer["reason"])
        return answer["allowed"]

    def test_allowed_trigger_effect_matrix(self):
        for trigger, effect, case in product(policy.TRIGGERS, policy.EFFECTS, range(3)):
            with self.subTest(trigger=trigger, effect=effect, case=case):
                settings, request, spent = scenario = fixture("dreamon" if effect == "queue" else trigger)
                if case == 1:
                    settings["effects"][effect] = "ask"
                    settings["approvals"] = {request["key"]: [effect]}
                if case == 2:
                    # Independent KB and discipline bound the operation. Neither expands authority.
                    settings["disciplines"] = {"mechanical": {"limits": {"seconds": 2}}}
                    settings["kbs"] = {"mechanics": {"limits": {"seconds": 4}}}
                    spent["seconds"] = 1.99
                self.assertTrue(self.check(scenario, effect, trigger))

    def test_refused_missing_stale_budget_and_override_per_trigger_effect(self):
        for trigger, effect, case in product(policy.TRIGGERS, policy.EFFECTS,
                                             ("refused", "missing", "stale", "budget", "denied", "invalid")):
            with self.subTest(trigger=trigger, effect=effect, case=case):
                settings, request, spent = scenario = fixture("dreamon" if effect == "queue" else trigger)
                settings["effects"][effect] = "ask"
                settings["approvals"] = {request["key"]: [effect]}
                if case == "refused":
                    settings["refusals"] = {request["key"]: [effect]}
                if case == "missing":
                    settings["approvals"] = {}
                if case == "stale":
                    request["revision"] += 1
                    request["key"] = policy.key(request)
                if case == "budget":
                    spent["seconds"] = 5
                if case == "denied":
                    settings["kbs"] = {"mechanics": {"denied": [effect]}}
                if case == "invalid":
                    spent["seconds"] = True
                self.assertFalse(self.check(scenario, effect, trigger))
                self.assertEqual(request["sources"], ["handbook", "manual"])

    def test_modes_restrict_triggers_without_granting_actions(self):
        for mode, trigger in product(policy.MODES, policy.TRIGGERS):
            with self.subTest(mode=mode, trigger=trigger):
                settings, request, _ = scenario = fixture(mode)
                self.assertTrue(self.check(scenario, "diagnose", trigger))
                accepted = mode != "off" and trigger in (mode, "manual")
                self.assertEqual(self.check(scenario, "stage", trigger), accepted)
                self.assertEqual(self.check(scenario, "queue", trigger), mode == "dreamon")
                search = accepted and not (mode == "dreamon" and trigger == "manual")
                self.assertEqual(self.check(scenario, "search", trigger), search and mode != "ask")
                settings["approvals"] = {request["key"]: ["search"]}
                self.assertEqual(self.check(scenario, "search", trigger), search)
                settings["effects"] = {}
                for effect in policy.EFFECTS:
                    self.assertFalse(self.check(scenario, effect, trigger))

    def test_unrelated_scopes_do_not_change_permissions(self):
        settings, request, _ = scenario = fixture()
        settings["disciplines"] = {"software": {"mode": "off"}}
        settings["kbs"] = {"electrical": {"denied": ["index"]}}
        settings["refusals"] = {"other": ["stage"]}
        before = deepcopy(scenario)
        for effect in ("search", "index", "stage"):
            self.assertTrue(self.check(scenario, effect))
        self.assertEqual(before, scenario)

    def test_restrictive_layer_wins_and_shows_origin(self):
        settings, request, _ = scenario = fixture()
        settings["disciplines"] = {"mechanical": dict(effects={"stage": "ask"}, limits={"cost": 1})}
        settings["kbs"] = {"mechanics": dict(effects={"stage": "auto"}, limits={"cost": 2}, network=False)}
        result = policy.resolve(settings, request)
        self.assertEqual(result["limits"]["cost"], 1)
        self.assertEqual(result["origins"]["cost"], "discipline")
        self.assertEqual(result["origins"]["stage"], "discipline")
        self.assertEqual(result["origins"]["network"], "kb")
        self.assertTrue(result["restrictions"])
        self.assertFalse(self.check(scenario, "search"))
        self.assertFalse(self.check(scenario, "stage"))
        self.assertTrue(self.check(scenario, "index"))

    def test_join_sources_without_mixing_conditions(self):
        _, request, _ = fixture()
        self.assertEqual(policy.key(dict(request, sources=["manual", "handbook", "manual"])), request["key"])
        for field in (*policy.SCOPE, "conditions", "revision", "expected_claim", "estimate", "sources"):
            with self.subTest(field=field):
                self.assertNotEqual(policy.key(dict(request, **{field: "different"})), request["key"])

    def test_offline_writes_have_independent_grants(self):
        for change in (dict(network=False), dict(external=False), dict(limits=dict(tokens=0, cost=0, calls=0))):
            settings, _, _ = scenario = fixture()
            settings.update(change)
            settings["effects"]["authority"] = "off"
            self.assertFalse(self.check(scenario, "search"))
            for effect in ("diagnose", "stage", "ingest", "index"):
                self.assertTrue(self.check(scenario, effect))
            self.assertFalse(self.check(scenario, "authority"))

    def test_budget_upper_bounds_and_missing_counters(self):
        for resource in policy.RESOURCES:
            with self.subTest(resource=resource):
                settings, request, spent = scenario = fixture()
                limit = settings["limits"][resource]
                for required, permitted in ((limit, True), (limit+1, False), (None, False)):
                    request["estimate"] = {"search": {resource: required}}
                    request["key"] = policy.key(request)
                    self.assertEqual(self.check(scenario, "search"), permitted)
                del request["estimate"]
                request["key"] = policy.key(request)
                for amount in (limit, limit+1, -1, True, float("nan"), float("inf")):
                    spent[resource] = amount
                    self.assertFalse(self.check(scenario, "search"))
                del spent[resource]
                self.assertFalse(self.check(scenario, "search"))

    def test_free_lookup_still_uses_call_budget(self):
        settings, request, spent = scenario = fixture()
        settings["limits"].update(cost=0, tokens=0)
        request["estimate"] = {"search": dict(cost=0, tokens=0, calls=0)}
        request["key"] = policy.key(request)
        self.assertTrue(self.check(scenario, "search"))
        spent["calls"] = 1
        self.assertFalse(self.check(scenario, "search"))

    def test_malformed_scope_and_unknown_controls(self):
        settings, request, spent = fixture()
        for change in (dict(project="other"), dict(mode="unknown"), dict(sources=[]), dict(network="yes"),
                       dict(limits={"minutes": 2}), dict(denied="search"), dict(disciplines=[]), dict(approvals=[])):
            self.assertFalse(self.check((dict(settings, **change), request, spent), "search"))
        for change in (dict(revision=""), dict(kb=None), dict(target="new"), dict(key="bad"),
                       dict(sources="any"), dict(sources=[]), dict(conditions=[])):
            self.assertFalse(self.check((settings, dict(request, **change), spent), "search"))
        for effect, trigger in (("execute", "manual"), ("search", "loop"), ("*","*")):
            self.assertFalse(self.check((settings, request, spent), effect, trigger))

    def test_effects_never_share_approval(self):
        settings, request, spent = scenario = fixture("ask")
        settings["effects"] = dict.fromkeys(policy.EFFECTS, "ask")
        settings["approvals"] = {request["key"]: ["search"]}
        self.assertTrue(self.check(scenario, "search"))
        for effect in set(policy.EFFECTS) - {"search"}:
            self.assertFalse(self.check(scenario, effect))
        for name in ("question", "expected_claim", "target", "date"):
            mutated = dict(request, **{name: "other"})
            mutated["key"] = policy.key(mutated)
            self.assertFalse(self.check((settings, mutated, spent), "search"))

    def test_incompatible_automatic_triggers_do_not_bypass_dreamon(self):
        settings, request, _ = scenario = fixture("dreamon")
        settings["disciplines"] = {"mechanical": {"mode": "on-demand"}}
        self.assertFalse(self.check(scenario, "search"))
        self.assertFalse(self.check(scenario, "search", "dreamon"))
        self.assertFalse(self.check(scenario, "search", "on-demand"))
        self.assertEqual(policy.resolve(settings, request)["mode"], "manual")

    def test_dated_approval_excludes_other_day_or_no_date(self):
        settings, request, spent = scenario = fixture("ask")
        request["date"] = "2024-06-11"
        request["key"] = policy.key(request)
        settings["approvals"] = {request["key"]: ["search"]}
        self.assertTrue(self.check(scenario, "search"))
        for day in ("2024-06-12", "2024-06-10", None):
            request["date"] = day
            request["key"] = policy.key(request)
            self.assertFalse(self.check(scenario, "search"))
