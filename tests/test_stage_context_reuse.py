"""Measure stage isolation, question selection and propagation through converging paths."""
from copy import deepcopy
import unittest

from harness import operations, planning

CASES = (
    ("upgrade", "preserve schema", "migration"),
    ("meter", "measure current", "shunt"),
    ("valve", "control pressure", "outlet"),
)


def stage(name, pins, prior=()):
    return dict(id=name, required_observations=pins, prerequisites=list(prior))


class StageContext(unittest.TestCase):
    def fixture(self, name, duty, feature):
        ref = dict(route_id=name, route_revision=3, stage_id="test")
        route = dict(id=name, revision=3, purpose="inspect", artifact_revision="A",
                     source_refs=["shared", "measure", "target", "other"],
                     stages=[stage("input", ["measure"]), stage("test", ["target"], ["input"]),
                             stage("independent", ["other"])])
        evidence = {key: dict(applicable=True, revision="A", conditions=conditions)
                    for key, conditions in (
                        ("shared", dict(occurrence="2")),
                        ("measure", dict(interface=feature)),
                        ("target", dict(function=duty)),
                        ("other", dict(function="unrelated", exposure="outside")))}
        active = dict(investigation=dict(decision_type="failure", required_groups=[
            dict(id="spec", affects=duty, scope=feature, occurrence="2")]))
        return dict(request_id=name), active, ref, dict(route=route, evidence=evidence)

    def test_short_request_matches_explicit_request(self):
        for case in CASES:
            with self.subTest(case=case):
                args = self.fixture(*case)
                original = deepcopy(args)
                short, current = operations.prepare_functional_context(*args)
                self.assertTrue(current)
                self.assertEqual(args, original)
                conditions = dict(function=case[1], interface=case[2], occurrence="2")
                expanded, _ = operations.prepare_functional_context(dict(args[0], conditions=conditions), *args[1:])
                self.assertEqual(short["conditions"], conditions)
                self.assertFalse(short["competing"])
                self.assertEqual(short["questions"], expanded["questions"])
                self.assertEqual([q["evidence_requirement"] for q in short["questions"]], ["spec"])
                self.assertTrue(all(x["source"] != "current.evidence.other" for x in short["sources"]))

    def test_foreign_stage_and_stale_revision(self):
        for case in CASES:
            request, active, ref, record = self.fixture(*case)
            for change in (dict(stage_id="missing"), dict(route_revision=4), dict(route_id="different")):
                with self.subTest(case=case, change=change):
                    result, current = operations.prepare_functional_context(request, active, dict(ref, **change), record)
                    self.assertFalse(current)
                    self.assertEqual(result["conditions"], {})
                    self.assertFalse(result["questions"])
            record["evidence"]["target"]["artifact_revision"] = "previous"
            stale, _ = operations.prepare_functional_context(request, active, ref, record)
            self.assertNotIn("function", stale["conditions"])
            self.assertEqual(stale["conditions"]["interface"], case[2])

    def test_sibling_and_typed_occurrence(self):
        for case in CASES:
            request, active, ref, record = self.fixture(*case)
            request["input"] = dict(occurrence=1)
            record["evidence"]["target"]["conditions"]["occurrence"] = True
            context, _ = operations.prepare_functional_context(request, active, ref, record)
            self.assertEqual(context["conditions"], dict(occurrence=1, interface=case[2]))
            self.assertFalse(context["competing"])

    def test_late_partial_impact_cannot_disappear_at_a_merge(self):
        for field in ("path", "sha256", "stage_id"):
            def pin(name):
                return {field: name}
            def edge(source, dest):
                return dict(root=pin(source), dependents=[pin(k) for k in dest], outcome="complete")
            route = dict(stages=[stage("checked", ["observation"]), stage("separate", ["other"])])
            evidence = dict(observation=pin("leaf"), other=pin("independent"))
            edges = [edge("start", ["a", "z"]), edge("a", ["leaf"]), edge("z", ["join"]),
                     edge("join", ["a"]), edge("leaf", ["a"])]
            for partial in ({}, dict(outcome="partial"), dict(page=dict(has_more=True))):
                with self.subTest(field=field, partial=partial):
                    impacts = deepcopy(edges)
                    impacts[3].update(partial)
                    for order in (impacts, list(reversed(impacts))):
                        item, = planning.affected_stages(route, evidence, [pin("start")], order)
                        self.assertEqual(item["stage"], "checked")
                        self.assertEqual(item["status"], "UNKNOWN" if partial else "REOPEN")
                        self.assertEqual(len(item["causes"]), 1)
