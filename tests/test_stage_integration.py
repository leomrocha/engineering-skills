"""Portable replay of installed CAD readers, compact action replies and model exceptions."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from harness import dispatch, operations, procedure, registry
from harness.planning import plan
from harness.state import Store, digest
from test_planning import case, route, stage

ROOT = Path(__file__).resolve().parents[1]
CAD_MANIFEST = os.environ.get("ENGINEERING_CAD_TEST_MANIFEST")


class Integration(unittest.TestCase):
    def setUp(self):
        tree = tempfile.TemporaryDirectory()
        self.addCleanup(tree.cleanup)
        self.root = Path(tree.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        (self.project / ".engineering-skills").mkdir()
        environment = patch.dict(os.environ, XDG_STATE_HOME=str(self.root / "state"))
        environment.start()
        self.addCleanup(environment.stop)
        self.store = Store(self.project)

    def cli(self, *args, data=None, code=0):
        proc = subprocess.run(
            [sys.executable, "-B", ROOT / "scripts/eng_sk.py", *args],
            cwd=self.project,
            input=json.dumps(data),
            text=True,
            capture_output=True,
        )
        self.assertEqual(proc.returncode, code, proc.stderr)
        return json.loads(proc.stderr if code == 2 else proc.stdout)

    def write(self, name, data):
        file = self.project / name
        file.write_text(json.dumps(data))
        file.chmod(0o600)
        return file

    def mcp(self, calls, *, session=None):
        messages = [
            dict(jsonrpc="2.0", id=0, method="initialize"),
            dict(jsonrpc="2.0", method="notifications/initialized"),
            dict(jsonrpc="2.0", id=1, method="tools/list"),
        ]
        for count, (operation, args) in enumerate(calls, 2):
            messages.append(
                dict(
                    jsonrpc="2.0",
                    id=count,
                    method="tools/call",
                    params=dict(name="eng_sk_" + operation, arguments=args),
                )
            )
        command = [sys.executable, "-B", ROOT / "scripts/eng_sk.py"]
        if session:
            command.extend(["--session", session])
        result = subprocess.run(
            [*command, "mcp"],
            cwd=self.project,
            check=True,
            text=True,
            capture_output=True,
            input="".join(json.dumps(message) + "\n" for message in messages),
        )
        return {row["id"]: row for row in map(json.loads, result.stdout.splitlines())}

    def fixture_package(self):
        root = self.project / "fixture-skill"
        scripts = root / "scripts"
        scripts.mkdir(parents=True)
        dependency = scripts / "cad_review.py"
        dependency.write_text(
            "import hashlib, json\n"
            "from pathlib import Path\n"
            "def run_isolated(expected, path):\n"
            "    raw = Path(path).read_bytes()\n"
            "    request = json.loads(raw)\n"
            "    if request['operation'] != expected: raise ValueError('wrong operation')\n"
            "    return dict(operation=expected, request_sha256=hashlib.sha256(raw).hexdigest(), "
            "result=request['inputs'])\n"
        )
        result = dict(
            occurrence="frame/housing",
            placement={"pose": "nominal", "unit": "mm"},
            purposes={
                "spatial": {
                    "state": "PASS",
                    "features": {
                        "outline": {"check": {"evidence": "outline from fixture"}}
                    },
                }
            },
        )
        mounted = dict(
            result,
            purposes={
                "interface": {
                    "state": "PASS",
                    "features": {
                        "face": {"check": {"evidence": "interface from fixture"}}
                    },
                }
            },
        )
        readers = {}
        for op in sorted(procedure.CAD_OPERATIONS):
            isolated = op in ("purpose", "projection")
            envelopes = (
                [dict(operation=op, inputs=row) for row in (result, mounted)]
                if isolated
                else []
            )
            readers[op] = dict(
                operation=op,
                registry_operation="cad-" + op,
                revision=1,
                entry="scripts/cad_review.py",
                dependencies=[],
                python_modules=[],
                runner="isolated" if isolated else "project",
                project_requirements=[],
                input=dict(envelope=["operation", "inputs"], required=[], optional=[]),
                output=dict(envelope=["operation", "result", "request_sha256"]),
                callable="run_isolated",
                checks=["operation", "result", "request_sha256"],
                cases=[
                    dict(
                        input=envelope, expected={"result.occurrence": "frame/housing"}
                    )
                    for envelope in envelopes
                ],
            )
        catalog = scripts / "cad_review_contracts.json"
        catalog.write_text(json.dumps(dict(schema_version=1, readers=readers)))
        return self.write(
            "fixture-skill/package-manifest.json",
            dict(
                skill="cad-ocs-engineering",
                files={
                    path.relative_to(root).as_posix(): {
                        "sha256": digest(path.read_bytes())
                    }
                    for path in (dependency, catalog)
                },
            ),
        )

    def test_from_incomplete_duties_to_two_checked_reports_and_direct_readback(self):
        from harness import comparison, workflow_usage
        from time import perf_counter
        self.write(".engineering-skills/capture.json", dict(enabled=True, path="_local/incidents.md"))
        (self.project / "_local").mkdir(mode=0o700)
        (self.project / "_local/incidents.md").touch(mode=0o600)
        # Each case declares operating evidence, never the missing question or the expected verdict.
        scenarios = [
            ("rail", "tenon", "retain the panel", "allow insertion", "engagement", "mm",
             "minimum", 0, 4, 5, 6, "Extend the blank.", "The panel can leave the rail.", "fixed posts"),
            ("queue", "worker pool", "meet the deadline", "preserve throughput", "latency", "ms",
             "maximum", 70, 50, 42, 20, "Shorten the polling interval.", "Jobs miss the deadline.", "peak traffic"),
            ("port", "return valve", "limit backpressure", "maintain flow", "pressure", "kPa",
             "maximum", 26, 22, 18, 8, "Reduce the regulator setting.", "The bypass opens.", "rated flow")]
        for case, feature, duty, other, quantity, unit, bound, value, limit, control, travel, method, impact, state in scenarios:
            with self.subTest(case=case):
                folder = self.project / case
                folder.mkdir()
                revision = case + "-B"
                request = dict(request_id=case, original_request=f"Check {quantity} at {feature}.",
                    conditions=dict(function=duty, interface=feature),
                    input=dict(functional_duties=[dict(function=other, interface=feature)]),
                    questions=[dict(id="read", evidence_requirement="reading", question="What was measured?")],
                    expected_checks=[dict(id=key, target=feature, criterion=label,
                        required_literals=[f"{reading} {unit}"]) for key, label, reading in
                        (("reading", duty, value), ("control", other, control))])
                groups = [dict(id="reading", question_id="read", scope=feature, affects=duty),
                          dict(id="control", question_id=case + "-control", scope=feature, affects=other)]
                active = dict(investigation=dict(required_groups=groups, decision_type="design"))
                start = perf_counter()
                basis = dict(scope=feature, conditions=state)
                evidence_path = folder / "observations.json"
                observations = dict(reading=value, control=control, limit=limit, travel=travel, method=method,
                                    protection="Preserve " + state)
                evidence_path.write_text(json.dumps(observations))
                original = evidence_path.read_bytes()
                def investigate(task):
                    context, _ = operations.prepare_functional_context(task, active, {}, {})
                    readings = json.loads(evidence_path.read_bytes())
                    provisions, parts, performed, ids = [], [], [], {}
                    for key, observation in readings.items():
                        pin = dict(kb=case, kind="record", id=key, locator=f"{case} sheet, {key}",
                                   revision=revision, digest=digest(original))
                        numeric = type(observation) is int
                        detail = dict(conditions=state, quantity=quantity if numeric else key,
                                      unit=unit if numeric else "text")
                        group = dict(id=key, question_id="check-"+key, scope=feature, permitted_uses=[duty])
                        declaration = dict(evidence_requirement=key, field="value", **detail,
                                           use="numeric" if numeric else "method_only", permitted_use=duty)
                        contract = dict(evidence_requirements={key:dict(claim_field="value",
                            matching=dict(**detail,scope=feature,datum=feature))},
                            investigation=dict(id=key, question_id="review-"+key, decision_type="design",
                                               required_groups=[group], claims=[declaration]))
                        receipt = dict(id=key, status="PASS", provisions=[dict(pin=pin, claim=observation,
                                                                              content_sha256=digest(observation))])
                        result = dict(required_evidence=[receipt])
                        operations.investigation_result(contract, result, revision)
                        parts.append(result["investigation"])
                        ids[key] = parts[-1]["claims"][0]["id"]
                        self.assertEqual(parts[-1]["claims"][0]["datum"], feature)
                        provisions.append(receipt)
                        with self.assertRaisesRegex(ValueError, "duplicate investigation evidence"):
                            operations.investigation_result(contract, dict(required_evidence=[receipt, receipt]), revision)
                    operations.record_functional_question_coverage(context, dict(required_evidence=provisions))
                    for entry in context["question_coverage"]:
                        requirement = entry["evidence_requirement"]
                        if requirement not in readings or entry["status"] != "PASS":
                            continue
                        observed = readings[requirement]
                        meets = (observed >= readings["limit"] if bound == "minimum"
                                 else observed <= readings["limit"])
                        performed.append(dict(id=requirement, target=feature, revision=revision,
                            criterion=duty if requirement == "reading" else other,
                            execution="ran", evidence_status="complete", status="PASS" if meets else "FAIL",
                            evidence=entry["evidence_pins"]))
                    adjust = dict(name=case+" adjustment", travel=ids["travel"], method=ids["method"],
                                  requires=dict(state=state), constraint_claim_ids=[ids["protection"]],
                                  direction="increase" if bound=="minimum" else "reduce",
                                  one_to_one=True, compatible=True)
                    rows = [dict(id=key, subject=feature+" "+label, function=function, scope_role=role,
                        identity=case+"-"+key, check=f"Repeat the {quantity} test.", consequence=impact,
                        interfaces=readings["protection"], limit_check=dict(observed=ids[key], limit=ids["limit"], bound=bound,
                            unit=unit, application=dict(state=state), adjustments=[adjust]), **basis)
                        for key, label, function, role in (("reading", quantity, duty, "target"),
                                                         ("control", "reference", other, "control"))]
                    return dict(request_id=case, original_request=task["original_request"], work_revision=revision,
                                functional_context=context, check_results=performed,
                                investigations=parts, assessments=dict(characteristics=rows))
                def write(path, rev, findings):
                    path.write_text(findings["original_request"]+"\n"+"\n".join(
                        f"{r['subject']} {r['deviation']} {r['action']}" for r in findings["delivery"]))
                    return rev
                ready = []
                receipt = comparison.investigate_and_compare(request, folder/"result.md", investigate, write,
                    revision=revision, on_ready=lambda name, rec: ready.append(name))
                self.assertTrue(receipt["comparable"], receipt)
                self.assertEqual(set(ready), {"current","pipeline"})
                saved = json.loads((folder/"result.json").read_bytes())
                context = saved["functional_context"]
                self.assertEqual([q["id"] for q in context["questions"]], ["read", case+"-control"])
                self.assertFalse(context["scoped_gaps"])
                defect, reference = saved["delivery"]
                self.assertEqual((defect["verdict"], reference["verdict"]), ("FAIL","PASS"))
                self.assertIn(method, defect["method"])
                self.assertIn(f"{abs(limit-value)} {unit}", defect["action"])
                self.assertFalse(receipt["incomplete_checks"])
                self.assertEqual(receipt["proposals"], 1)
                self.assertEqual(receipt["pipeline"]["writing"]["calls"], 0)
                self.assertEqual(evidence_path.read_bytes(), original)
                self.assertGreaterEqual(receipt["total_s"], receipt["elapsed_s"])
                expected = dict(target=feature, artifact_revision=revision, checks={"delivered":True})
                direct = dict(request_id=case, operation="deliver", expected_effect=expected)
                prior = None
                for attempt, branch in (("stale","current"), ("recovery","current")):
                    readback = dict(target=feature, artifact_revision=revision, evidence=receipt[branch]["path"],
                        values=dict(delivered=comparison.verify_document(dict(receipt[branch],
                            sha256=digest(b"old") if attempt=="stale" else receipt[branch]["sha256"]))))
                    result = operations.record_direct_result(self.store, dict(direct, attempt_id=attempt),
                        readback, elapsed_s=perf_counter()-start, retry_of=prior)
                    self.assertEqual(result["status"], "NO_EFFECT" if prior is None else "VERIFIED")
                    prior = result["event_id"]
                    start = perf_counter()
                usage = workflow_usage.report(self.store, self.store.snapshot(), request_id=case)
                self.assertEqual(usage["operations"]["recoveries"], 1)
                self.assertEqual(usage["operations"]["attempts"], 2)
                self.assertEqual(usage["diagnostic_coverage"]["interventions"], "UNKNOWN")
                for amendment in (dict(function="unexpected", interface=feature),
                                  dict(function=duty, interface="different")):
                    update = dict(request, input=dict(functional_duties=[amendment]))
                    revised = investigate(update)
                    self.assertEqual(len(revised["functional_context"]["scoped_gaps"]), 1)
                duplicate = dict(id="reading", status="PASS", provisions=[dict(pin="duplicate")])
                operations.record_functional_question_coverage(context, dict(required_evidence=[duplicate, duplicate]))
                self.assertEqual([x["status"] for x in context["scoped_gaps"]], ["UNKNOWN", "NOT_RUN"])

    def test_installed_layout_and_mounting_and_compact_replay(self):
        manifest = CAD_MANIFEST or self.fixture_package()
        readers, _, _, _ = procedure.cad_package(manifest)
        projection = self.cli("stage-cad", "cad-projection", "--manifest", manifest)
        self.assertEqual(projection["status"], "REVIEW_REQUIRED")
        self.assertEqual(self.cli("inspect")["active"], {})
        purpose = self.cli("stage-cad", "cad-purpose", "--manifest", manifest)
        self.cli(
            "activate",
            "cad-purpose",
            purpose["revision"],
            "--reviewer",
            "Independent fixture reviewer",
        )
        layout, mounting = readers["purpose"]["cases"]
        self.cli(
            "prepare",
            "cad-purpose",
            data=dict(request_id="layout", input=layout["input"]),
        )
        arguments = dict(request_id="layout")
        replies = self.mcp(
            [
                ("execute", dict(arguments, response_mode="smaller")),
                ("execute", arguments),
                ("execute", dict(arguments, response_mode="compact")),
                ("summary", arguments),
                ("resume", dict(arguments, response_mode="compact")),
            ]
        )
        self.assertIn("unknown response mode", replies[2]["error"]["message"])
        schema = next(
            x["inputSchema"]
            for x in replies[1]["result"]["tools"]
            if x["name"] == "eng_sk_resume"
        )
        self.assertEqual(schema["required"], ["request_id"])
        full = replies[3]["result"]["structuredContent"]
        compact = replies[4]["result"]["structuredContent"]
        self.assertEqual(full["status"], "VERIFIED")
        self.assertEqual(compact["status"], "VERIFIED")
        self.assertEqual(compact["engineering_verdict"], "PASS")
        self.assertEqual(
            compact["local_reference"]["result_digest"], full["output_digest"]
        )
        self.assertEqual(full["output_digest"], purpose["cases"][0]["output_digest"])
        self.assertLess(len(json.dumps(replies[4])), len(json.dumps(replies[3])))
        for index in (4, 5, 6):
            value = replies[index]["result"]
            self.assertEqual(value["structuredContent"], compact)
            self.assertEqual(json.loads(value["content"][0]["text"]), compact)
        mismatched = self.mcp([("summary", arguments)], session="other")
        self.assertIn("different session", mismatched[2]["error"]["message"])

        self.cli(
            "prepare",
            "cad-purpose",
            data=dict(request_id="mounting", input=mounting["input"]),
        )
        # An interruption before the worker starts may resume the same request.
        with self.store.transaction() as state:
            state["jobs"]["mounting"]["status"] = "CLAIMED"
        self.cli("recover", "mounting")
        reply = self.mcp(
            [("resume", dict(request_id="mounting", response_mode="compact"))]
        )[2]
        reviewed = reply["result"]["structuredContent"]
        self.assertEqual(reviewed["occurrence"], compact["occurrence"])
        self.assertEqual(reviewed["placement"], compact["placement"])
        self.assertEqual(reviewed["purposes"], {"interface": "PASS"})
        self.assertEqual(
            reviewed["local_reference"]["result_digest"],
            purpose["cases"][1]["output_digest"],
        )
        self.assertNotEqual(reviewed["feature_ids"], compact["feature_ids"])
        with self.store.transaction() as state:
            self.assertEqual(sorted(state["jobs"]), ["layout", "mounting"])
            self.assertEqual(state["attempts"], {})
        pending = self.cli(
            "prepare",
            "cad-purpose",
            data=dict(request_id="after", input=layout["input"]),
        )
        self.assertEqual(pending["status"], "PENDING")
        self.cli(
            "rollback",
            "cad-purpose",
            "--to-inactive",
            "--previous",
            purpose["revision"],
            "--reviewer",
            "Independent fixture reviewer",
        )
        self.assertEqual(self.cli("inspect")["active"], {})
        self.assertIn(
            "no eligible procedure",
            self.mcp([("execute", dict(request_id="after"))])[2]["error"]["message"],
        )
        self.assertEqual(
            self.mcp([("summary", arguments)])[2]["result"]["structuredContent"],
            compact,
        )

    def test_prepared_reader_survives_actions_disable_and_knowledge_is_independent(self):
        manifest = self.fixture_package()
        descriptor, _, _, _ = procedure.cad_package(manifest)
        staged = self.cli("stage-cad", "cad-purpose", "--manifest", manifest)
        self.cli("activate", "cad-purpose", staged["revision"], "--reviewer", "Independent fixture reviewer")
        args = dict(request_id="component-reader")
        self.cli("prepare", "cad-purpose", data=dict(args, input=descriptor["purpose"]["cases"][0]["input"]))
        self.cli("control", "/eng_sk_mcp disable engineering-actions")
        disabled = self.mcp([("execute", args)])
        self.assertEqual(disabled[1]["result"]["tools"], [])
        self.assertIn("engineering-actions MCP is disabled", disabled[2]["error"]["message"])
        self.assertEqual(self.cli("status", args["request_id"])["status"], "PENDING")
        self.cli("control", "/eng_sk_mcp disable engineering-knowledge")
        self.cli("control", "/eng_sk_mcp enable engineering-actions")
        enabled = self.mcp([("execute", args)])
        self.assertEqual(enabled[2]["result"]["structuredContent"]["status"], "VERIFIED")

    def test_active_verified_reader_owner_can_be_disabled_and_reenabled(self):
        manifest = self.fixture_package()
        descriptor, _, _, _ = procedure.cad_package(manifest)
        home = self.root / "isolated-home"
        home.mkdir()
        request_id = "owner-controlled-reader"
        request = dict(request_id=request_id, input=descriptor["purpose"]["cases"][0]["input"])
        with patch.dict(os.environ, HOME=str(home)):
            staged = self.cli("stage-cad", "cad-purpose", "--manifest", manifest)
            self.cli("activate", "cad-purpose", staged["revision"], "--reviewer", "Independent fixture reviewer")
            rows = self.cli("control", "/eng_sk_skills list")["entries"]
            owner, = [row for row in rows if row["id"] == "cad-ocs-engineering"]
            self.assertEqual(owner["owner"], "cad-ocs-engineering")
            self.assertEqual(owner["version"], descriptor["purpose"]["revision"])
            self.cli("prepare", "cad-purpose", data=request)
            disabled = self.cli("control", "/eng_sk_skills disable cad-ocs-engineering")
            self.assertFalse(disabled["entries"][0]["effective"])
            reason = self.cli("resume", request_id, code=2)["reason"]
            self.assertIn("required skill is disabled: cad-ocs-engineering", reason)
            denied_cli = self.cli("execute", "cad-purpose", data=request, code=2)
            self.assertIn("required skill is disabled: cad-ocs-engineering", denied_cli["reason"])
            denied = self.mcp([("execute", dict(request_id=request_id))])
            self.assertIn("required skill is disabled: cad-ocs-engineering", denied[2]["error"]["message"])
            self.assertEqual(self.cli("status", request_id)["status"], "PENDING")
            self.cli("control", "/eng_sk_skills enable cad-ocs-engineering")
            rules = self.project / ".engineering-skills/policy.json"
            self.assertFalse(rules.exists())
            try:
                rules.write_text('{"deny_llm":true}\n')
                self.assertEqual(self.cli("resume", request_id, code=2)["reason"], "stale authorization")
                denied = self.mcp([("execute", dict(request_id=request_id))])
                self.assertIn("stale authorization", denied[2]["error"]["message"])
                self.assertEqual(self.cli("status", request_id)["status"], "PENDING")
            finally:
                rules.unlink()
            self.assertEqual(self.cli("resume", request_id)["status"], "VERIFIED")

    def test_tolerance_dependency_blocks_fit_leaves_projection_available_and_recovers(self):
        spoof = self.cli("stage", data={"cad_reader": {"operation": "fit"}}, code=2)
        self.assertIn("verified stage-cad", spoof["reason"])
        manifest = self.fixture_package()
        self.cli("control", "/eng_sk_skills disable feature-tolerances")
        error = self.cli("stage-cad", "cad-fit", "--manifest", manifest, code=2)
        self.assertIn("required skill is disabled: feature-tolerances", error["reason"])
        self.assertEqual(self.cli("stage-cad", "cad-projection", "--manifest", manifest)["status"], "REVIEW_REQUIRED")
        self.assertEqual(self.cli("stage-cad", "cad-dimensions", "--manifest", manifest)["status"],
                         "PROJECT_RUNNER_REQUIRED")
        self.cli("control", "/eng_sk_skills enable feature-tolerances")
        self.assertEqual(self.cli("stage-cad", "cad-fit", "--manifest", manifest)["status"], "PROJECT_RUNNER_REQUIRED")

    def test_package_dependency_and_operation_gaps(self):
        manifest = self.fixture_package()
        staged = procedure.stage_cad(self.store, "cad-purpose", manifest)
        with self.store.transaction() as state:
            snapshot = state["stages"][staged["revision"]]
        with self.assertRaisesRegex(ValueError, "wrong operation"):
            registry.invoke(snapshot, {"operation": "projection", "inputs": {}})
        self.assertEqual(
            procedure.stage_cad(self.store, "cad-fit", manifest)["status"],
            "PROJECT_RUNNER_REQUIRED",
        )
        with self.assertRaisesRegex(ValueError, "unknown CAD registry operation"):
            procedure.stage_cad(self.store, "cad-unknown", manifest)
        dep = manifest.parent / "scripts/cad_review.py"
        dep.write_text(dep.read_text() + "\n# changed\n")
        with self.assertRaisesRegex(ValueError, "changed CAD package dependency"):
            procedure.stage_cad(self.store, "cad-purpose", manifest)
        dep.unlink()
        with self.assertRaisesRegex(ValueError, "missing CAD package dependency"):
            procedure.stage_cad(self.store, "cad-purpose", manifest)
        self.assertEqual(self.cli("inspect")["active"], {})

    def test_exception_scopes_and_uncertain_retry(self):
        crop = {"crop": "unchanged synthetic input"}
        attempts = {}
        for version in (1, 2):
            role = f"R{version}"
            result = "Decision evidence"
            phases = [
                dict(stage(task, task, task), operation=task)
                for task in ("vision", "procedure", "review")
            ]
            phases.append(
                stage(
                    "finish",
                    "Compile findings",
                    result,
                    prerequisites=["vision", "procedure", "review"],
                )
            )
            request = case(
                [route("review-route", "procedure", result, phases, revision=version)],
                outcome=result,
            )
            request["revision"] = role
            self.write("model-case.json", request)
            self.write(
                ".engineering-skills/policy.json",
                dict(
                    stage_control=dict(
                        project="fixture",
                        operator_uid=os.getuid(),
                        journal=str(self.store.base),
                        governed_operations={
                            task: "model" for task in ("vision", "procedure", "review")
                        },
                    )
                ),
            )
            canonical = plan(request)
            event_scope = dict(
                project="fixture",
                route_id="review-route",
                route_revision=version,
                artifact_revision=role,
                scope="nominal position",
            )
            operations.decide(
                self.store,
                dict(
                    event_scope,
                    disposition="choose",
                    event_id=f"choice-{version}",
                    case="model-case.json",
                    route_digest=canonical["alternatives"][0]["digest"],
                    plan_digest=canonical["digest"],
                ),
            )
            for task, kind in (
                ("vision", "image-region"),
                ("procedure", "passage-extraction"),
                ("review", "review"),
            ):
                req_id = f"{task}-{version}"
                exception = dict(
                    kind=kind,
                    trigger="Fixture evidence open",
                    deterministic_failure="Fixture deterministic reader leaves scope open",
                    scope="Named crop or passage",
                )
                auth = operations.decide(
                    self.store,
                    dict(
                        event_scope,
                        disposition="authorize",
                        event_id=f"auth-{req_id}",
                        stage_id=task,
                        operation=task,
                        request_id=req_id,
                        input_digest=digest(crop),
                        cad_request_id="same-source-id",
                        dispatch_exception=exception,
                    ),
                )
                ref = {key: auth["record"][key] for key in operations.STAGE_FIELDS}
                ref["authorization_event_id"] = auth["record"]["event_id"]
                prepared = operations.prepare(
                    self.store, task, dict(request_id=req_id, input=crop, stage_ref=ref)
                )
                payload = dict(
                    request_id=req_id,
                    input=crop,
                    stage_ref=ref,
                    task=task,
                    evidence_digest=prepared["evidence_digest"],
                    cad_request_id="same-source-id",
                    exception=exception,
                    deployment="fixture",
                    data_class="fixture",
                    output="evidence",
                    purpose="resolve uncertainty",
                )
                provider = dict(
                    model=dict(
                        id="fixture",
                        revision="R1",
                        name="fixture",
                        billing="fixture",
                        max_output_tokens=20,
                    ),
                    service=dict(id="service", provider="fixture", location="local"),
                )
                with self.store.transaction() as state:
                    state["preferences"]["llm"] = False
                    state["models"]["fixture"] = {"enabled": True}
                with (
                    patch.object(dispatch, "select", return_value=provider),
                    patch.object(dispatch, "check_limit", return_value=0),
                    patch.object(dispatch.providers, "invoke") as send,
                ):
                    with self.assertRaisesRegex(
                        ValueError, "dispatch off|only governed"
                    ):
                        dispatch.dispatch(self.store, payload, notify=lambda _: None)
                    send.assert_not_called()
                    with self.store.transaction() as state:
                        state["preferences"]["llm"] = True
                    if task == "review":
                        with self.assertRaisesRegex(ValueError, "only governed"):
                            dispatch.dispatch(
                                self.store, payload, notify=lambda _: None
                            )
                        send.assert_not_called()
                        continue
                    send.return_value = {"result": "fixture reply"}
                    if version == 2 and task == "vision":
                        send.side_effect = TimeoutError("receipt missing")
                    row = dispatch.dispatch(self.store, payload, notify=lambda _: None)
                    repeated = dispatch.dispatch(
                        self.store, payload, resume=True, notify=lambda _: None
                    )
                    self.assertEqual(row["attempt_id"], repeated["attempt_id"])
                    self.assertEqual(row["send_handoffs"], 1)
                    self.assertEqual(
                        row["evidence_digest"], prepared["evidence_digest"]
                    )
                    self.assertEqual(row["cad_request_id"], "same-source-id")
                    if version == 2:
                        self.assertNotEqual(row["attempt_id"], attempts[task])
                    attempts[task] = row["attempt_id"]
                    if version == 2 and task == "vision":
                        self.assertEqual(row["status"], "UNKNOWN")
                        self.assertEqual(row["uncertain_sends"], 1)
                        self.assertIsNone(row.get("charge"))
                    else:
                        self.assertEqual(row["confirmed_calls"], 1)
                    send.assert_called_once()
                    if task == "procedure":
                        operations.decide(
                            self.store,
                            dict(
                                event_scope,
                                disposition="withdraw",
                                stage_id=task,
                                event_id="withdraw-" + req_id,
                                authorization_event_id=auth["record"]["event_id"],
                            ),
                        )
                        legacy = {
                            key: value
                            for key, value in payload.items()
                            if key
                            not in {
                                "stage_ref",
                                "evidence_digest",
                                "cad_request_id",
                                "exception",
                            }
                        }
                        legacy["task"] = "ungoverned"
                        with self.assertRaisesRegex(
                            ValueError, "belongs to a governed job"
                        ):
                            dispatch.dispatch(self.store, legacy, notify=lambda _: None)
                        send.assert_called_once()
