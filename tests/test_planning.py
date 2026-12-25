"""Decision-route fixtures for the read-only planning contract."""

import unittest
from copy import deepcopy

from harness.planning import affected_stages, plan
from harness.state import digest


def stage(name, method, output, *, prerequisites=(), observations=(), reviewers=()):
    return dict(
        id=name,
        method=method,
        output=output,
        protocol="Check the applicable source",
        approval_rule="All named reviewers approve the same revision"
        if reviewers
        else "None",
        failure_action="Return the missing observation",
        stop_condition="Stop at this output",
        prerequisites=list(prerequisites),
        required_observations=list(observations),
        reviewer_roles=list(reviewers),
    )


def route(
    key,
    kind,
    output,
    phases,
    *,
    scope="nominal position",
    stop="At the decision",
    **fields,
):
    return dict(
        id=key,
        kind=kind,
        scope=scope,
        outcome=output,
        rationale=f"Use {kind}",
        first_useful_output=phases[0]["output"],
        stop_condition=stop,
        stages=phases,
        targets=[phases[-1]["id"]],
        **fields,
    )


def case(routes, *, outcome="Clearance finding", **fields):
    return dict(
        version=1,
        project="fixture",
        request_id="decision-1",
        revision="R1",
        purpose="Check installed fit",
        decision="Can the product meet its requirement?",
        intended_result=outcome,
        stop_condition="At the decision",
        routes=routes,
        **fields,
    )


def pump():
    result = "Clearance finding"
    return case(
        [
            route(
                "section",
                "local_check",
                result,
                [
                    stage(
                        "sections",
                        "Compare sections",
                        result,
                        observations=["section-boundary"],
                    ),
                ],
            ),
            route(
                "solid",
                "reuse",
                result,
                [
                    stage(
                        "solids",
                        "Compare solids",
                        result,
                        observations=["solid-boundary"],
                    ),
                ],
            ),
        ],
        criteria=["lower_cost"],
        evidence=[
            dict(id="section-boundary", revision="D1", applicable=True),
            dict(id="solid-boundary", revision="S1", applicable=True),
        ],
    )


class Planning(unittest.TestCase):
    def test_functional_context_ignores_stale_or_inapplicable_pins(self):
        request = case([], conditions={"occurrence": "port-2"}, evidence=[
            dict(id="stale", revision="F1", applicable=True, artifact_revision="R0",
                 conditions={"function": "measure pressure", "occurrence": "port-2"}),
            dict(id="inapplicable", revision="F2", applicable=False,
                 conditions={"function": "measure pressure", "occurrence": "port-2"}),
        ])
        result = plan(request)
        self.assertNotIn("function", result["request"]["conditions"])

    def test_generic_procedure_does_not_require_occurrence_metadata(self):
        request = case([], conditions={"occurrence": "port-2"}, procedures=[dict(
            source_refs=["source"], purpose="Check installed fit",
            **stage("generic", "Inspect the fit", "Clearance finding"),
            scope="instrument", targets=["generic"],
        )], evidence=[dict(id="source", revision="S1", applicable=True)])
        result = plan(request)
        self.assertTrue(any(row["id"] == "generic" for row in result["alternatives"]))

    def test_scoped_procedure_requires_its_declared_interface(self):
        request = case([], conditions={"occurrence": "port-2"}, procedures=[dict(
            source_refs=["source"], purpose="Check installed fit",
            **stage("scoped", "Inspect the sensing port", "Clearance finding"),
            scope="instrument", targets=["scoped"],
            conditions={"occurrence": "port-2", "interface": "sensing"},
        )], evidence=[dict(id="source", revision="S1", applicable=True,
                           conditions={"occurrence": "port-2"})])
        result = plan(request)
        self.assertFalse(any(row["id"] == "scoped" for row in result["alternatives"]))
        self.assertIn("missing interface", next(row["prerequisite"] for row in result["unavailable"]
                                                  if row["id"] == "scoped"))

    def test_functional_context_uses_scoped_evidence_and_reports_competition(self):
        request = case([], conditions={"occurrence": "port-2"}, evidence=[
            dict(id="function-pin", revision="F1", conditions={
                "function": "measure pressure", "occurrence": "port-2", "interface": "sensing"}),
            dict(id="other-port", revision="F2", conditions={
                "function": "isolate flow", "occurrence": "port-3", "interface": "sensing"}),
            dict(id="competing", revision="F3", conditions={
                "function": "measure flow", "occurrence": "port-2", "interface": "sensing"}),
        ])
        result = plan(request)
        self.assertEqual(result["request"]["conditions"]["occurrence"], "port-2")
        self.assertNotIn("function", result["request"]["conditions"])
        self.assertIn("function", result["functional_context"]["competing"])
        self.assertEqual(result["functional_context"]["missing"], [])

    def test_procedure_context_can_come_from_nested_evidence_conditions(self):
        request = case([], conditions={"occurrence": "port-2"}, evidence=[
            dict(id="context", revision="F1", applicable=True, conditions={
                "function": "measure pressure", "occurrence": "port-2", "interface": "sensing"}),
            dict(id="measure", revision="P1", applicable=True, procedure=dict(
                purpose="Check installed fit", conditions={
                    "function": "measure pressure", "occurrence": "port-2", "interface": "sensing"},
                source_refs=["context"], **stage("measure", "Measure pressure", "Clearance finding",
                                                   observations=["context"]),
                scope="instrument", targets=["measurement"])),
        ])
        result = plan(request)
        self.assertEqual(result["request"]["conditions"]["function"], "measure pressure")
        self.assertTrue(any(row["id"] == "measure" for row in result["alternatives"]))

    def test_functional_context_requires_current_function_and_exposes_missing_range(self):
        request = case([], conditions={"occurrence": "port-2"}, evidence=[
            dict(id="function-pin", revision="F1", conditions={
                "function": "measure pressure", "occurrence": "port-2"}),
            dict(id="sibling-pin", revision="F2", conditions={
                "function": "isolate flow", "occurrence": "port-3"}),
            dict(id="procedure", revision="P1", procedure=dict(conditions={
                "function": "measure pressure", "occurrence": "port-2",
                "required_range": "0 to 10 kPa"})),
        ])
        result = plan(request)
        self.assertEqual(result["request"]["conditions"]["function"], "measure pressure")
        self.assertEqual(result["functional_context"]["missing"], ["required_range"])
        self.assertNotIn("required_range", result["request"]["conditions"])

        request["conditions"]["function"] = "isolate flow"
        changed = plan(request)
        self.assertEqual(changed["request"]["conditions"]["function"], "isolate flow")
        self.assertEqual(changed["functional_context"]["conditions"]["function"], "isolate flow")

    def test_affected_stages_trace_root_and_immediate_predecessor(self):
        graph = {
            "source_refs": ["root"], "input_versions": {},
            "stages": [
                dict(id="A", prerequisites=[], required_observations=["root"]),
                dict(id="B", prerequisites=[], required_observations=["dependent"]),
                dict(id="C", prerequisites=["B"], required_observations=["other"]),
                dict(id="D", prerequisites=[], required_observations=["independent"]),
            ],
        }
        evidence = {
            "root": {"kb": "fixture", "kind": "resource", "id": "R-A", "revision": 1},
            "dependent": {"kb": "fixture", "kind": "resource", "id": "R-B", "revision": 2},
            "other": {"sha256": "a" * 64},
            "independent": {"sha256": "b" * 64},
        }
        changes = [dict(kb="fixture", kind="resource", id="R-A", revision=1,
                        source_revision="new", unknown=False)]
        impact = dict(result=dict(
            root={"kb": "fixture", "kind": "resource", "id": "R-A", "revision": 1},
            dependents=[evidence["dependent"]], outcome="complete",
            page={"has_more": False},
        ))
        rows = {row["stage"]: row for row in affected_stages(graph, evidence, changes, [impact])}
        self.assertEqual(set(rows), {"A", "B", "C"})
        self.assertEqual(rows["B"]["causes"][0]["id"], "R-A")
        self.assertEqual(rows["C"]["predecessors"], ["B"])

    def test_affected_stages_converges_multiple_roots_through_impact_cycle(self):
        graph = {
            "source_refs": [], "input_versions": {},
            "stages": [
                dict(id="A", prerequisites=[], required_observations=["root-a"]),
                dict(id="B", prerequisites=[], required_observations=["root-b"]),
                dict(id="C", prerequisites=["A", "B"], required_observations=["join"]),
                dict(id="D", prerequisites=["C"], required_observations=[]),
                dict(id="independent", prerequisites=[], required_observations=["other"]),
            ],
        }
        evidence = {
            "root-a": {"kb": "fixture", "kind": "resource", "id": "R-A", "revision": 1},
            "root-b": {"kb": "fixture", "kind": "resource", "id": "R-B", "revision": 1},
            "join": {"kb": "fixture", "kind": "resource", "id": "R-J", "revision": 1},
            "other": {"kb": "fixture", "kind": "resource", "id": "R-X", "revision": 1},
        }
        changes = [
            dict(kb="fixture", kind="resource", id="R-A", revision=1,
                 source_revision="new-a", unknown=True),
            dict(kb="fixture", kind="resource", id="R-B", revision=1,
                 source_revision="new-b", unknown=False),
        ]
        impacts = [
            dict(root=evidence["root-a"], dependents=[evidence["join"]], outcome="complete"),
            dict(root=evidence["root-b"], dependents=[evidence["join"]], outcome="complete"),
            dict(root=evidence["join"], dependents=[evidence["root-a"]], outcome="complete"),
        ]

        rows = {row["stage"]: row for row in affected_stages(graph, evidence, changes, impacts)}

        self.assertEqual(set(rows), {"A", "B", "C", "D"})
        self.assertEqual([cause["source_revision"] for cause in rows["C"]["causes"]],
                         ["new-a", "new-b"])
        self.assertEqual([cause["source_revision"] for cause in rows["D"]["causes"]],
                         ["new-a", "new-b"])
        self.assertEqual(rows["D"]["predecessors"], ["C"])
        self.assertEqual(rows["A"]["status"], "UNKNOWN")
        self.assertEqual(rows["C"]["status"], "UNKNOWN")
        self.assertEqual(rows["D"]["status"], "UNKNOWN")
        self.assertNotIn("independent", rows)

    def test_pump_and_boundary(self):
        request = pump()
        result = plan(request)
        self.assertEqual(
            ["section", "solid"], result["comparison_groups"][0]["alternatives"]
        )
        self.assertEqual(
            result["digest"], digest({k: v for k, v in result.items() if k != "digest"})
        )
        self.assertEqual(plan(request), result)
        self.assertFalse(result["comparison_groups"][0]["comparable_cost"])
        self.assertIsNone(result["recommendation"]["route_id"])
        self.assertTrue(all(row["cost"] is None for row in result["alternatives"]))
        request["evidence"][0]["applicable"] = False
        result = plan(request)
        self.assertEqual(result["recommendation"]["route_id"], "solid")
        self.assertIn("section-boundary", result["unavailable"][0]["prerequisite"])
        request["evidence"][1]["applicable"] = False
        result = plan(request)
        self.assertEqual(result["alternatives"], [])
        self.assertEqual(result["proposed_method"]["status"], "proposal")

    def test_compare_like_costs_and_required_method(self):
        request = pump()
        for row, amount, pin in zip(request["routes"], (2, 1), request["evidence"]):
            row["cost"] = dict(
                amount=amount,
                unit="min",
                basis="Same boundary and setup",
                source=pin["id"],
            )
        result = plan(request)
        self.assertEqual(result["recommendation"]["route_id"], "solid")
        self.assertTrue(result["comparison_groups"][0]["comparable_cost"])
        request["required_method"] = "Compare sections"
        self.assertEqual(plan(request)["recommendation"]["route_id"], "section")

    def test_architecture_routes_from_procedures_and_evidence(self):
        def evidence(key, method, output, kind="procedure", prerequisites=()):
            return dict(
                id=key,
                revision=1,
                applicable=True,
                scope="whole building",
                procedure=dict(
                    stage(key, method, output, prerequisites=prerequisites),
                    scope="whole building",
                    route_kind=kind,
                ),
            )

        request = case(
            [],
            outcome="General model",
            evidence=[
                evidence("brief", "Review activities and site", "Project brief"),
                evidence(
                    "compare",
                    "Compare whole building concepts",
                    "General model",
                    "concept_comparison",
                    ["brief"],
                ),
                evidence(
                    "constraint",
                    "Check the entrance locally",
                    "General model",
                    "local_check",
                    ["brief"],
                ),
            ],
            roles=["architect", "occupants"],
            review=dict(
                id="general-model-review",
                method="Review general model",
                protocol="Review one revision",
                reviewer_roles=["architect", "occupants"],
                approval_rule="Both approve the same revision",
                failure_action="Return the general model for revision",
            ),
        )
        del request["routes"]
        result = plan(request)
        self.assertEqual(
            [row["id"] for row in result["alternatives"]], ["compare", "constraint"]
        )
        self.assertEqual(len(result["comparison_groups"]), 1)
        for option in result["alternatives"]:
            self.assertEqual(option["stages"][0]["id"], "brief")
            self.assertEqual(
                option["stages"][-1]["reviewer_roles"], ["architect", "occupants"]
            )
            self.assertEqual(option["stages"][-1]["artifact_revision"], "R1")
        request["evidence"][0]["applicable"] = False
        self.assertEqual(plan(request)["alternatives"], [])

    def test_supplied_route_requires_project_review(self):
        request = pump()
        request["routes"][0]["order"] = ["sections"]
        request["review"] = dict(
            id="fit-review",
            method="Review installed fit",
            protocol="Inspect the same revision",
            reviewer_roles=["engineer"],
            approval_rule="Engineer approves the drawing",
            failure_action="Return the drawing",
            required_observations=["review-observation"],
        )
        result = plan(request)
        self.assertEqual(result["alternatives"], [])
        self.assertIn("review-observation", result["unavailable"][0]["prerequisite"])
        request["evidence"].append(
            dict(id="review-observation", revision="R1", applicable=True)
        )
        result = plan(request)
        self.assertEqual(len(result["alternatives"]), 2)
        for option, target in zip(result["alternatives"], ("sections", "solids")):
            review = option["stages"][-1]
            self.assertEqual(option["targets"], ["fit-review"])
            self.assertEqual(review["prerequisites"], [target])
            self.assertEqual(review["reviewer_roles"], ["engineer"])
        review = dict(result["alternatives"][0]["stages"][-1], reviewer_roles=[])
        request["routes"][0]["stages"].append(review)
        request["routes"][0]["targets"] = ["fit-review"]
        result = plan(request)
        self.assertEqual([row["id"] for row in result["alternatives"]], ["solid"])
        self.assertIn("review policy", result["unavailable"][0]["prerequisite"])

    def test_controller_routes_from_procedures_and_evidence(self):
        output = "Compatibility finding"
        request = case(
            [],
            outcome=output,
            roles=["controller reviewer"],
            evidence=[
                dict(id="interface", revision="I1", applicable=True),
                dict(id="test-method", revision="T1", applicable=True),
            ],
            procedures=[
                dict(
                    stage("records", "Compare operating states", output),
                    scope="requested mode",
                    route_kind="records_check",
                    source_refs=["interface"],
                ),
                dict(
                    stage("test", "Propose targeted observations", "Test proposal"),
                    scope="requested mode",
                    route_kind="test_proposal",
                    source_refs=["test-method"],
                ),
            ],
        )
        del request["routes"]
        before = plan(request)
        self.assertEqual(before["recommendation"]["route_id"], "records")
        self.assertEqual(len(before["comparison_groups"]), 2)
        request["evidence"][0]["applicable"] = False
        after = plan(request)
        self.assertEqual(after["recommendation"]["route_id"], "test")
        self.assertEqual(after["alternatives"][0]["outcome"], "Test proposal")

    def test_requested_level_ends_the_route_and_a_separate_outcome_stays_named(self):
        def source(key, output, prerequisites=(), kind="procedure", reviewers=()):
            return dict(id=key, revision=1, applicable=True, scope="interface", procedure=dict(
                stage(key, "Write " + output, output, prerequisites=prerequisites, reviewers=reviewers),
                scope="interface", route_kind=kind))

        def planned(outcome):
            request = case([], outcome=outcome, evidence=[
                source("concept", "Interface concept", reviewers=["owner"]),
                source("contract", "Detailed contract", ["concept"]),
                source("deployment", "Deployment sequence", ["contract"]),
                source("probe", "Probe proposal", kind="test_proposal"),
            ])
            del request["routes"]
            return plan(request)

        levels, previous = ("concept", "contract", "deployment"), []
        for count, outcome in enumerate(("Interface concept", "Detailed contract", "Deployment sequence"), 1):
            result = planned(outcome)
            self.assertEqual(result["recommendation"]["route_id"], levels[count - 1])
            stages = result["alternatives"][0]["stages"]
            self.assertEqual([row["id"] for row in stages], list(levels[:count]))
            self.assertEqual(stages[:count - 1], previous)
            self.assertEqual(stages[0]["reviewer_roles"], ["owner"])
            previous = stages
        absent = planned("Production procedure")["recommendation"]
        self.assertEqual(absent["route_id"], "probe")
        self.assertIn("No applicable route reaches the intended result", absent["reason"])
        self.assertIn("Probe proposal", absent["reason"])

    def test_building_routes_share_general_model_approval(self):
        output = "General model review"
        approval = stage(
            "model-approval",
            "Review general model",
            output,
            prerequisites=["general-model"],
            reviewers=["architect", "occupants"],
        )
        routes = []
        for name, kind in (
            ("compare", "concept_comparison"),
            ("constraint", "local_check"),
        ):
            first = stage(name, name, "Concept evidence")
            model = stage(
                "general-model",
                "Present general model",
                "Model for review",
                prerequisites=[name],
            )
            candidate = route(
                name, kind, output, [first, model, approval], scope="whole building"
            )
            candidate["stages"].pop()
            routes.append(candidate)
        request = case(
            routes,
            outcome=output,
            shared_stages=[approval],
            mandatory_stages=["model-approval"],
            roles=["architect", "occupants"],
        )
        result = plan(request)
        self.assertEqual(result["source_guidance"][1]["id"], "R-ARCH-WBDG-HANDOFF")
        for candidate in result["alternatives"]:
            self.assertEqual(
                candidate["stages"][-1]["approval_rule"], approval["approval_rule"]
            )
            self.assertEqual(
                candidate["stages"][-1]["reviewer_roles"], ["architect", "occupants"]
            )
            self.assertEqual(candidate["stages"][-1]["artifact_revision"], "R1")
        request["routes"][0]["targets"] = ["general-model"]
        self.assertEqual(len(plan(request)["alternatives"]), 1)

    def test_procedure_context_selects_matching_function_and_interface(self):
        outcome = "Applicable method"
        request = case([], outcome=outcome, function="measure pressure", occurrence="instrument-2",
                       interface="sensing-port", evidence=[
            dict(id="base-method", revision="B1", applicable=True, procedure=dict(
                stage("base-method", "Support inspection", outcome), scope="instrument",
                conditions=dict(function="support", occurrence="instrument-2", interface="sensing-port"))),
            dict(id="sensor-method", revision="S1", applicable=True, procedure=dict(
                stage("sensor-method", "Measure pressure", outcome), scope="instrument",
                conditions=dict(function="measure pressure", occurrence="instrument-2",
                                interface="sensing-port"))),
            dict(id="incomplete-method", revision="I1", applicable=True, procedure=dict(
                stage("incomplete-method", "Generic inspection", outcome), scope="instrument",
                conditions=dict(occurrence="instrument-2", interface="sensing-port"))),
        ])
        del request["routes"]
        result = plan(request)
        self.assertEqual([row["id"] for row in result["alternatives"]], ["sensor-method"])
        unavailable = {row["id"]: row["prerequisite"] for row in result["unavailable"]}
        self.assertEqual(set(unavailable), {"base-method", "incomplete-method"})
        self.assertIn("different function", unavailable["base-method"])
        self.assertIn("missing function", unavailable["incomplete-method"])

    def test_mechanical_stops_at_controlling_conflict(self):
        decision = "Drive alternative finding"
        request = case(
            [
                route(
                    "layouts",
                    "concept_comparison",
                    decision,
                    [stage("layouts", "Compare complete arrangements", decision)],
                ),
                route(
                    "conflict",
                    "local_check",
                    decision,
                    [
                        stage(
                            "check",
                            "Use existing guard clearance calculation",
                            decision,
                            observations=["guard"],
                        )
                    ],
                    declared_omissions=["guard fasteners", "assembly order"],
                ),
            ],
            outcome=decision,
            evidence=[dict(id="guard", applicable=True, revision="G1")],
        )
        result = plan(request)
        self.assertEqual(
            result["alternatives"][1]["declared_omissions"],
            ["guard fasteners", "assembly order"],
        )
        self.assertEqual(len(result["comparison_groups"]), 1)

    def test_controller_and_project_defined_discipline(self):
        outcome = "Compatibility finding"
        request = case(
            [
                route(
                    "records",
                    "records_check",
                    outcome,
                    [
                        stage(
                            "interface",
                            "Read interface records",
                            outcome,
                            observations=["interface"],
                        )
                    ],
                ),
                route(
                    "test",
                    "test_proposal",
                    "Test procedure for review",
                    [
                        stage(
                            "proposal",
                            "Propose observation sequence",
                            "Test procedure for review",
                        )
                    ],
                    stop="Submit test procedure for review",
                ),
            ],
            outcome=outcome,
            roles=["project-controller-specialist"],
            evidence=[
                dict(id="interface", revision="I1", applicable=True),
            ],
        )
        result = plan(request)
        self.assertEqual(len(result["comparison_groups"]), 2)
        self.assertEqual(result["recommendation"]["route_id"], "records")
        request["evidence"][0]["applicable"] = False
        result = plan(request)
        self.assertEqual(result["recommendation"]["route_id"], "test")
        self.assertEqual(
            result["alternatives"][0]["outcome"], "Test procedure for review"
        )
        request.pop("decision")
        with self.assertRaisesRegex(ValueError, "missing decision"):
            plan(request)

    def test_dependency_cycle_and_equivalent_routes(self):
        request = pump()
        matched = deepcopy(request["routes"][0])
        matched["id"] = "second-copy"
        request["routes"].append(matched)
        self.assertEqual(len(plan(request)["alternatives"]), 2)
        request["routes"][0]["stages"][0]["prerequisites"] = ["sections"]
        result = plan(request)
        self.assertIn("cycle", result["unavailable"][0]["prerequisite"])

    def procedure(self, key, **fields):
        return dict(stage(key, "Use " + key, "Clearance finding"), scope="gap", source_refs=["source"], **fields)

    def procedures(self, *rows, **fields):
        return plan(case(fields.pop("routes", []), procedures=list(rows),
                         evidence=[dict(id="source", revision="S1", applicable=True)], **fields))

    def test_procedure_that_supports_the_requested_purpose_is_an_alternative(self):
        result = self.procedures(
            self.procedure("main"),
            self.procedure("second", purpose="Check fatigue", supported_purposes=["Check installed fit"]),
            self.procedure("other", purpose="Check fatigue", supported_purposes=["Check wear"]),
            self.procedure("alone", purpose="Check fatigue"))
        self.assertEqual({row["id"]: row["purpose"] for row in result["alternatives"]},
                         {"main": "Check installed fit", "second": "Check installed fit"})
        self.assertEqual({row["id"]: row["prerequisite"] for row in result["unavailable"]}, {
            "other": "Procedure purpose differs: Check fatigue", "alone": "Procedure purpose differs: Check fatigue"})

    def test_supplied_route_with_the_id_of_a_procedure_names_the_procedure_that_stays_out(self):
        supplied = route("main", "local_check", "Clearance finding",
                         [stage("measure", "Measure the gap", "Clearance finding", observations=["source"])])
        result = self.procedures(self.procedure("main"), routes=[supplied])
        self.assertEqual([row["kind"] for row in result["alternatives"]], ["local_check"])
        row, = result["unavailable"]
        self.assertEqual(row["id"], "main")
        self.assertIn("the plan shows the supplied route", row["prerequisite"])
        self.assertEqual(self.procedures(self.procedure("main"))["unavailable"], [])

    def test_conditions_compare_by_value_and_unit(self):
        force = lambda value, unit: dict(value=value, unit=unit)
        for requested, declared, applies in (
            (20, 20.0, True), (force(5, "kN"), force(5000, "N"), True), (force(5, "kN"), force(8, "kN"), False),
            (force(5, "kN"), force(5, None), False), (True, 1, False), ("007", 7, False), (None, 20, False),
        ):
            with self.subTest(requested=requested, declared=declared):
                conditions = {} if requested is None else dict(load=requested)
                supplied = route("a", "local_check", "Clearance finding", [
                    stage("measure", "Measure the gap", "Clearance finding", observations=["source"])],
                    conditions=dict(load=declared))
                result = self.procedures(self.procedure("b", conditions=dict(load=declared)),
                                         routes=[supplied], conditions=conditions)
                self.assertEqual([row["id"] for row in result["alternatives"]], ["a", "b"] if applies else [])
                reasons = {row["id"]: row["prerequisite"] for row in result["unavailable"]}
                self.assertEqual(reasons, {} if applies else {
                    "a": "route operating conditions differ",
                    "b": "Procedure context " + ("missing" if requested is None else "different") + " load"})

    def test_evidence_of_another_condition_stands_beside_the_request(self):
        rows = [stage("measure", "Measure the gap", "Clearance finding", observations=["source"])]

        def planned(declared, **fields):
            return plan(case([route("a", "local_check", "Clearance finding", rows)], conditions=dict(temperature=20), evidence=[
                dict(id="source", revision="S1", applicable=True), dict(id="hot", revision=1, applicable=True, conditions=declared, **fields)]))

        result = planned(dict(temperature=80))
        self.assertEqual([row["value"] for row in result["functional_context"]["competing"]["temperature"]], [20, 80])
        self.assertIn("The values of temperature differ: 20 (request.conditions), 80 (evidence.hot).", result["recommendation"]["reason"])
        self.assertEqual([row["id"] for row in result["alternatives"]], ["a"])
        self.assertIn("80 (unit not stated) (evidence.hot)",
                      planned(dict(temperature=dict(value=80, unit=None)))["recommendation"]["reason"])
        for same in (planned(dict(temperature=20.0)), planned({}), planned(dict(temperature=80), purpose="another purpose")):
            self.assertEqual(same["functional_context"]["competing"], {})
        self.assertEqual(planned(dict(temperature=[80]))["functional_context"]["competing"]["temperature"][1]["value"], [80])

    def test_a_stage_output_path_names_its_purpose_and_the_rule(self):
        row = dict(stage("measure", "Measure the gap", "Clearance finding"), write=dict(path="out.yaml"))
        result = plan(case([route("a", "local_check", "Clearance finding", [row])]))
        self.assertEqual(result["unavailable"][0]["prerequisite"], "stage output out.yaml: the launcher accepts .json files only")

    def test_chain_of_any_length_gives_a_plan(self):
        rows = [stage(f"s{index}", "Step", "Clearance finding" if index == 3000 else "part",
                      prerequisites=[f"s{index - 1}"] if index else []) for index in range(3001)]
        result = plan(case([route("long", "local_check", "Clearance finding", rows)]))
        found, = result["alternatives"]
        self.assertEqual([row["id"] for row in found["stages"]], [row["id"] for row in rows])
        rows[0]["prerequisites"] = ["s3000"]
        self.assertEqual(plan(case([route("long", "local_check", "Clearance finding", rows)]))["unavailable"],
                         [dict(id="long", prerequisite="stage dependency cycle at s0")])
        rows[0]["prerequisites"] = ["zz"]
        self.assertEqual(plan(case([route("long", "local_check", "Clearance finding", rows)]))["unavailable"],
                         [dict(id="long", prerequisite="missing stage zz")])

    def test_route_edits(self):
        request = pump()
        request["routes"][0]["input_versions"] = {"drawing": "A"}
        request["routes"][1]["input_versions"] = {"drawing": "B"}
        request["edit"] = dict(route_id="section", previous_revision=1, merge=["solid"])
        result = plan(request)
        self.assertIn("incompatible revision for drawing", result["revision_conflict"])
        self.assertEqual(result["alternatives"][0]["revision"], 1)
        request["routes"][1]["input_versions"]["drawing"] = "A"
        result = plan(request)
        self.assertIsNone(result["revision_conflict"])
        self.assertEqual(result["alternatives"][0]["revision"], 2)
        self.assertEqual(result["prior_route"]["revision"], 1)
        self.assertEqual(
            [x["id"] for x in result["alternatives"][0]["stages"]],
            ["sections", "solids"],
        )
        request["edit"] = dict(
            route_id="section", previous_revision=1, omit=["sections"]
        )
        self.assertIsNotNone(plan(request)["revision_conflict"])
        request["edit"] = dict(
            route_id="section", previous_revision=1, purpose="Transport"
        )
        self.assertIn("changed purpose", plan(request)["revision_conflict"])
        request["routes"][0]["supported_purposes"] = ["Transport"]
        self.assertIn("section-boundary", plan(request)["revision_conflict"])
        request["evidence"][0]["supported_purposes"] = ["Transport"]
        request["routes"][0]["stages"][0]["purpose"] = request["purpose"]
        self.assertIn(
            "stage sections serves a different purpose",
            plan(request)["revision_conflict"],
        )
        del request["routes"][0]["stages"][0]["purpose"]
        result = plan(request)
        self.assertEqual(result["alternatives"][0]["purpose"], "Transport")
        self.assertEqual(result["recommendation"]["route_id"], "solid")

    def test_transport_edit_rechecks_cost_and_stays_out_of_installed_comparison(self):
        request = pump()
        for row, amount, evidence in zip(
            request["routes"], (1, 2), request["evidence"]
        ):
            row["cost"] = dict(
                amount=amount,
                unit="min",
                basis="Same boundary and setup",
                source=evidence["id"],
            )
        self.assertEqual(plan(request)["recommendation"]["route_id"], "section")
        request["routes"][0]["supported_purposes"] = ["Transport"]
        request["evidence"][0]["supported_purposes"] = ["Transport"]
        request["edit"] = dict(
            route_id="section", previous_revision=1, purpose="Transport"
        )
        result = plan(request)
        self.assertIn("cost basis", result["revision_conflict"])
        self.assertEqual(result["alternatives"][0]["purpose"], "Check installed fit")
        request["routes"][0]["cost"]["purpose"] = "Transport"
        request["evidence"][0]["basis"] = "Transport setup"
        result = plan(request)
        self.assertIn("cost basis", result["unavailable"][0]["prerequisite"])
        request["routes"][0]["cost"].update(
            supported_purposes=["Check installed fit"], basis="Transport setup"
        )
        result = plan(request)
        self.assertIsNone(result["revision_conflict"])
        self.assertEqual(result["alternatives"][0]["purpose"], "Transport")
        self.assertEqual(result["recommendation"]["route_id"], "solid")
        self.assertEqual(
            [group["purpose"] for group in result["comparison_groups"]],
            ["Transport", "Check installed fit"],
        )

    def test_omit_independent_photo_preserves_mandatory_checks(self):
        request = pump()
        candidate = request["routes"][0]
        candidate["stages"].insert(0, stage("photo", "Capture photo", "Photo"))
        candidate["targets"].insert(0, "photo")
        candidate["order"] = ["photo", "sections"]
        request["mandatory_stages"] = ["boundary-check"]
        request["shared_stages"] = [
            stage("boundary-check", "Check the complete boundary", "Boundary"),
        ]
        candidate["stages"][-1]["prerequisites"] = ["boundary-check"]
        candidate["order"].insert(1, "boundary-check")
        request["edit"] = dict(route_id="section", previous_revision=1, omit=["photo"])
        result = plan(request)
        self.assertIsNone(result["revision_conflict"])
        (revised,) = result["alternatives"]
        self.assertEqual(revised["targets"], ["sections"])
        self.assertEqual(
            [row["id"] for row in revised["stages"]], ["boundary-check", "sections"]
        )
        self.assertEqual(revised["declared_omissions"], ["photo"])
        request["edit"]["omit"] = ["boundary-check"]
        self.assertIn(
            "cannot omit stage boundary-check", plan(request)["revision_conflict"]
        )
        request["edit"]["omit"] = ["sections"]
        self.assertIn(
            "cannot omit outcome stage sections", plan(request)["revision_conflict"]
        )


class DisciplineSelectionTest(unittest.TestCase):
    def test_subject_takes_precedence_over_the_tool(self):
        from harness.operations import discipline
        for prompt, expected in (
            ("Check bearing clearance using the supplier software", "mechanical-engineer"),
            ("Check the power supply with the test software", "electrical-engineer"),
            ("Check the structural load case using the analysis software", "structural-engineer"),
            ("Check wall thickness with the building software", "architect"),
            ("Check the tractor design using the supplier software", "mechanical-engineer"),
            ("Review software architecture", "software-engineer"),
            ("Review the API change", "software-engineer"),
            ("Review the Python implementation", "software-engineer"),
            ("Review the code change", "software-engineer"),
            ("Review the source code of the geometry parser", "software-engineer"),
            ("Review the source code of the simulation adapter", "software-engineer"),
            ("Review the power supply software architecture", "software-engineer"),
            ("Review software for tractor design", "software-engineer"),
            ("Review architecture", "architect"),
        ):
            self.assertEqual(discipline(prompt), expected, prompt)
        context = {"discipline":"mechanical-engineer"}
        self.assertEqual(discipline("continue software architecture",context),"mechanical-engineer")
        self.assertEqual(discipline("continue software architecture",{}),"software-engineer")
        self.assertEqual(discipline("continue as architect on software",context),"architect")
        self.assertEqual(discipline("continue as software-engineer on geometry",context),"software-engineer")

    def test_software_prompt_selects_software_engineer(self):
        from harness.operations import discipline

        self.assertEqual(discipline("design a software product"), "software-engineer")
        self.assertEqual(discipline("review this source code"), "software-engineer")

    def test_software_word_keeps_the_role_of_a_later_rule(self):
        from harness.operations import discipline

        for prompt, context, role in (
            ("check the output of the simulation software", None, "simulation-expert"),
            ("export a STEP file from the CAD software", None, "cad-expert"),
            ("revise the model in the CAD software", None, "cad-expert"),
            ("build the knowledge base with the extraction software", None, "knowledge-base-curator"),
            ("continue with the software check", {"discipline": "mechanical-engineer"}, "mechanical-engineer"),
            ("continue with the software check", {}, "software-engineer"),
        ):
            self.assertEqual(discipline(prompt, context), role, prompt)
        self.assertEqual(discipline("design a product"), "mechanical-engineer")

    def test_software_as_the_subject_selects_software_engineer(self):
        from harness.operations import classify_prompt, discipline

        for prompt in (
            "Check the software that reads the bearing sensor.",
            "Improve the design of the tractor software.",
            "Check the software that computes the bearing clearance.",
            "I want to review the software for mechanical design.",
            "The tractor stops. Check the software that reads the bearing sensor.",
            "Check the bearing software using the supplier software",
        ):
            self.assertEqual(discipline(prompt), "software-engineer", prompt)
        for prompt in (
            "Check bearing clearance with the supplier software",
            "Check bearing clearance in the supplier software",
            "Using the supplier software, check bearing clearance",
            "With the supplier software, check bearing clearance",
            "Check the bearing clearance from the software output",
            "Check the bearing tolerance and the software version",
            "Check the software-controlled bearing",
        ):
            self.assertEqual(discipline(prompt), "mechanical-engineer", prompt)
        for prompt, role in (
            ("Check the software that computes the bearing clearance.", "software-engineer"),
            ("Check bearing clearance using the supplier software", "mechanical-engineer"),
        ):
            self.assertEqual(classify_prompt(prompt)["owner_profile"], role, prompt)
        # Software that a sentence only mentions, negates or uses as a reference is no subject.
        for prompt, role in (
            ("Calculate the bearing clearance for the software team.", "mechanical-engineer"),
            ("Check the bearing clearance against the software result.", "mechanical-engineer"),
            ("Compare the bearing clearance to the software output.", "mechanical-engineer"),
            ("Check the bearing clearance after the software update.", "mechanical-engineer"),
            ("Check the bearing clearance before the software release.", "mechanical-engineer"),
            ("Do not change the software. Check the bearing clearance.", "mechanical-engineer"),
            ("Ignore the software. Calculate the bearing clearance.", "mechanical-engineer"),
            ("The software is correct. Check the bearing clearance of the shaft.", "mechanical-engineer"),
            ("Check the bearing clearance; the software is unchanged.", "mechanical-engineer"),
            ("Check the mechanical design of the pump. The software is out of scope.", "mechanical-engineer"),
            ("Check the load case without software.", "structural-engineer"),
            ("Calculate the load case. The software team needs the result.", "structural-engineer"),
            ("Review the structural beam design according to the software report.", "structural-engineer"),
            ("Review the electrical wiring of the panel without software changes.", "electrical-engineer"),
        ):
            self.assertEqual(discipline(prompt), role, prompt)
            self.assertEqual((classify_prompt(prompt) or {}).get("owner_profile", role), role, prompt)
