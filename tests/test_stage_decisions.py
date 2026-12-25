"""Offline qualification of the decision journal and effect boundary."""

import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from harness import capabilities, dispatch, operations, policy, procedure, registry
from harness.planning import affected_stages, plan
from harness.state import Store, digest
from test_planning import case, route, stage

ROOT = Path(__file__).resolve().parents[1]


class StageDecisions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        (self.project / ".engineering-skills").mkdir()
        environment = patch.dict(os.environ, XDG_STATE_HOME=str(self.root / "state"))
        environment.start()
        self.addCleanup(environment.stop)
        self.store = Store(self.project)
        self.scope = "nominal position"
        self.route_revision = 1
        self.sample = {"intent": "verify fixture"}
        self.output = "Site layout and fixtures"
        phases = [
            stage(
                "layout",
                "Review general model",
                "Reviewed model",
                reviewers=["architect", "occupants"],
            ),
            dict(
                stage(
                    "entrance",
                    "Check existing opening",
                    "Entrance receipt",
                    prerequisites=["layout"],
                ),
                operation="cad-entrance",
                input_versions={"layout": "A"},
            ),
            dict(
                stage("fixing", "Check fixing", "Fixing receipt"),
                operation="cad-fixing",
                input_versions={"fixing": "A"},
            ),
            dict(
                stage("model", "Review response", "Model response"),
                operation="procedure",
            ),
            dict(
                stage("local", "Measure fixture", "Measure"),
                operation="measure",
                input_versions={"fixing": "A"},
            ),
            stage(
                "end",
                "Compile receipts",
                self.output,
                prerequisites=["entrance", "fixing", "model", "local"],
            ),
        ]
        self.request = case(
            [route("decision-route", "procedure", self.output, phases)],
            outcome=self.output,
        )
        self.case_path = "case.json"
        self.write(self.case_path, self.request)
        self.control = dict(
            project="fixture",
            operator_uid=os.getuid(),
            journal=str(self.store.base),
            governed_operations={
                "cad-entrance": "cad",
                "cad-fixing": "cad",
                "procedure": "model",
                "measure": "local",
            },
            versions_path="versions.json",
            reviewer_records={
                "architect": dict(actor="Designer A", path="architect.json"),
                "occupants": dict(actor="Occupant B", path="occupants.json"),
            },
        )
        self.write(".engineering-skills/policy.json", dict(stage_control=self.control))
        self.versions = dict(layout="A", fixing="A")
        self.write("versions.json", self.versions)
        result = plan(self.request)
        self.chosen = result["alternatives"][0]
        self.choice = dict(
            self.ref("end"),
            disposition="choose",
            event_id="select-1",
            case=self.case_path,
            scope=self.scope,
            plan_digest=result["digest"],
            route_digest=self.chosen["digest"],
        )
        self.cli("decide", self.choice)

    def cli(self, name, data, *args, code=0):
        proc = subprocess.run(
            [sys.executable, "-B", ROOT / "scripts/eng_sk.py", name, *args],
            cwd=self.project,
            input=json.dumps(data),
            text=True,
            capture_output=True,
        )
        self.assertEqual(proc.returncode, code, proc.stderr)
        return json.loads(proc.stderr if code == 2 else proc.stdout)

    def write(self, name, data):
        path = self.project / name
        path.write_text(json.dumps(data))
        path.chmod(0o600)

    def ref(self, name, auth=None):
        value = dict(
            project="fixture",
            route_id="decision-route",
            route_revision=self.route_revision,
            artifact_revision="R1",
            stage_id=name,
        )
        if auth:
            value["authorization_event_id"] = auth
        return value

    def event(self, name, event_id, disposition, **details):
        return operations.decide(
            self.store,
            dict(
                self.ref(name),
                event_id=event_id,
                disposition=disposition,
                scope=self.scope,
                **details,
            ),
        )

    def review(self, role, disposition, suffix):
        actor = self.control["reviewer_records"][role]["actor"]
        key = f"{role}-{suffix}"
        path = self.project / f"{role}.json"
        old = json.loads(path.read_text()) if path.exists() else []
        old.append(
            dict(
                self.ref("layout"),
                id=key,
                actor=actor,
                role=role,
                disposition=disposition,
                scope=self.scope,
            )
        )
        self.write(path.name, old)
        return self.event("layout", key, disposition, role=role, review_record_id=key)

    def authorize(self, name, op, job, effects=()):
        key = f"auth-{job}"
        self.event(
            name,
            key,
            "authorize",
            operation=op,
            request_id=job,
            input_digest=digest(self.sample),
            effects=list(effects),
        )
        return self.ref(name, key)

    def prepared(self, op, job, ref):
        request = dict(request_id=job, input=self.sample, stage_ref=ref)
        return operations.prepare(self.store, op, request)

    def effect(self, effect_id, *, parent=None):
        record = dict(
            effect_id=effect_id,
            target=dict(document_id="editor-a", revision=3),
            payload_digest=digest({"payload": effect_id}),
        )
        if parent:
            record["parent_effect_id"] = parent
        return record

    def handoff(self, op, job, ref, effect, parent=None):
        effect = dict(effect)
        effect.pop("parent_effect_id", None)
        if parent:
            effect["parent_handoff_id"] = parent
        return dict(effect, operation=op, request_id=job, stage_ref=ref)

    def receipt(self, job, handoff_id, value, code=0):
        return self.cli(
            "stage-result",
            dict(
                request_id=job,
                handoff_id=handoff_id,
                result_digest=digest(value),
                software_status="PASS",
                engineering_verdict="PASS",
            ),
            code=code,
        )

    def start_cad(self, stage_id, operation, job):
        effect = self.effect(job)
        ref = self.authorize(stage_id, operation, job, [effect])
        prepared = self.prepared(operation, job, ref)
        self.assertEqual(prepared["status"], "PENDING")
        self.assertEqual(prepared["stage_readiness"], "READY")
        self.assertEqual(prepared["next"], "run this operation under its recorded stage authorization")
        payload = self.handoff(operation, job, ref, effect)
        handoff = operations.stage_check(self.store, payload)
        self.assertEqual(handoff["status"], "AUTHORIZED")
        return ref, handoff["handoff_id"]

    def model_request(self, job):
        exception = dict(
            kind="passage-extraction",
            trigger="unresolved fixture passage",
            deterministic_failure="exact lookup did not resolve the statement",
            scope="fixture source page 3 passage 1",
        )
        key = f"auth-{job}"
        self.event(
            "model",
            key,
            "authorize",
            operation="procedure",
            request_id=job,
            input_digest=digest(self.sample),
            cad_request_id="fixture:" + job,
            dispatch_exception=exception,
        )
        with self.store.transaction() as state:
            state["preferences"]["llm"] = True
        prepared = self.prepared("procedure", job, self.ref("model", key))
        return dict(
            request_id=job,
            task="procedure",
            input=self.sample,
            stage_ref=prepared["stage_ref"],
            evidence_digest=prepared["evidence_digest"],
            cad_request_id="fixture:" + job,
            exception=exception,
            deployment="fixture",
            output="review",
            purpose="check",
            data_class="fixture",
        )

    def model_result(self, job):
        request = self.model_request(job)
        stub = dict(
            model=dict(
                id="fixture",
                revision="R1",
                name="fixture",
                billing="fixture",
                max_output_tokens=20,
            ),
            service=dict(id="service", provider="fixture", location="local"),
        )
        with (
            patch.object(dispatch, "select", return_value=stub),
            patch.object(dispatch, "check_limit", return_value=0),
            patch.object(
                dispatch.providers, "invoke", return_value={"result": {"derived": 1}}
            ),
        ):
            row = dispatch.dispatch(self.store, request, notify=lambda _: None)
        self.assertEqual(row["status"], "RESULT")
        return dict(
            attempt_id=row["attempt_id"],
            receipt="verify",
            verified=True,
            result_digest=digest(row["result"]),
            engineering_verdict="PASS",
        )

    def test_reviewer_cannot_replay_approval_after_withdrawal(self):
        self.review("architect", "approve", "A1")
        self.review("occupants", "approve", "B1")
        self.review("occupants", "withdraw", "B2")
        with self.assertRaisesRegex(ValueError, "review record is not current"):
            self.event(
                "layout",
                "replayed-B1",
                "approve",
                role="occupants",
                review_record_id="occupants-B1",
            )
        with self.assertRaisesRegex(ValueError, "approval required from occupants"):
            self.authorize("entrance", "cad-entrance", "door", [self.effect("door")])
        self.review("occupants", "approve", "B3")
        self.event("layout", "ready", "ready")
        self.start_cad("entrance", "cad-entrance", "door")

    def test_case_identity_and_content_remain_pinned(self):
        effect = self.effect("fixing")
        ref = self.authorize("fixing", "cad-fixing", "fix", [effect])
        self.prepared("cad-fixing", "fix", ref)
        payload = self.handoff("cad-fixing", "fix", ref, effect)
        for changes, reason in [
            (
                dict(project="different", request_id="replacement"),
                "case identity changed",
            ),
            (dict(request_id="replacement"), "case identity changed"),
            (dict(decision="Different decision"), "case changed"),
        ]:
            with self.subTest(changes=changes):
                self.write(self.case_path, dict(self.request, **changes))
                with self.assertRaisesRegex(ValueError, reason):
                    operations.stage_check(self.store, payload)
                with self.assertRaisesRegex(ValueError, reason):
                    self.authorize("fixing", "cad-fixing", "new", [self.effect("new")])
        self.write(self.case_path, self.request)
        self.assertEqual(
            operations.stage_check(self.store, payload)["status"], "AUTHORIZED"
        )

    def test_model_reconciliation_respects_cancellation_and_policy(self):
        for change, reason in [
            ("cancel", "after cancellation"),
            ("policy", "stale model job policy"),
        ]:
            with self.subTest(change=change):
                evidence = self.model_result(change)
                if change == "cancel":
                    operations.job_action(self.store, "cancel", change)
                else:
                    self.write(
                        ".engineering-skills/policy.json",
                        dict(stage_control=self.control, deny_llm=True),
                    )
                evidence.update(charge=1, billing="fixture")
                receipt = dispatch.reconcile(self.store, evidence)
                self.assertEqual(
                    (receipt["status"], receipt["charge"]), ("QUARANTINED", 1)
                )
                self.assertNotIn("result", receipt)
                self.assertIn(reason, receipt["error"])
                self.assertEqual(dispatch.reconcile(self.store, evidence), receipt)
                with self.store.transaction() as state:
                    self.assertNotIn(digest(self.ref("model")), state["stage_results"])
                    self.assertEqual(state["quarantine"][-1]["result"], {"derived": 1})
                    self.assertEqual(state["jobs"][change]["status"], "QUARANTINED")

    def test_model_receipt_id_binds_engineering_verdict(self):
        evidence = dict(self.model_result("verdict"), engineering_verdict="FAIL")
        receipt = dispatch.reconcile(self.store, evidence)
        self.assertEqual(receipt["status"], "VERIFIED")
        self.assertEqual(receipt["engineering_verdict"], "FAIL")
        job = operations.job_action(self.store, "status", "verdict")
        self.assertEqual(job["engineering_verdict"], "FAIL")
        summary = operations.compact_job(job)
        self.assertEqual(
            (summary["status"], summary["engineering_verdict"]), ("VERIFIED", "FAIL")
        )
        self.assertEqual(dispatch.reconcile(self.store, evidence), receipt)
        with self.assertRaisesRegex(ValueError, "receipt ID conflict"):
            dispatch.reconcile(self.store, dict(evidence, engineering_verdict="PASS"))
        self.assertEqual(self.store.snapshot()["stage_results"][digest(self.ref("model"))]["engineering_verdict"], "FAIL")

    def test_an_unknown_verdict_text_is_open_and_the_attempt_keeps_the_text(self):
        evidence = dict(self.model_result("words"), engineering_verdict="pass with reservations")
        receipt = dispatch.reconcile(self.store, evidence)
        self.assertEqual(receipt["engineering_verdict"], "pass with reservations")
        self.assertEqual(self.store.snapshot()["stage_results"][digest(self.ref("model"))]["engineering_verdict"], "OPEN")

    def dependent_route(self, required):
        """A second route revision: the entrance needs the stage fixing."""
        self.route_revision = 2
        route = self.request["routes"][0]
        route["revision"] = 2
        by_id = {row["id"]: row for row in route["stages"]}
        by_id["entrance"]["prerequisites"] = ["fixing"]
        if required:
            by_id["fixing"]["engineering_verdict_required"] = True
        self.write(self.case_path, self.request)
        proposal = plan(self.request)
        self.cli("decide", dict(self.choice, event_id="select-2", route_revision=2, plan_digest=proposal["digest"],
                                route_digest=proposal["alternatives"][0]["digest"]))

    def start_effects(self, job, effects):
        ref = self.authorize("fixing", "cad-fixing", job, effects)
        self.prepared("cad-fixing", job, ref)
        return ref, {row["effect_id"]: operations.stage_check(
            self.store, self.handoff("cad-fixing", job, ref, row))["handoff_id"] for row in effects}

    def report(self, job, handoff, verdict="PASS", software="PASS"):
        return operations.stage_result(self.store, dict(
            request_id=job, handoff_id=handoff, result_digest=digest(handoff), software_status=software,
            **(dict(engineering_verdict=verdict) if verdict else {})))

    def stored_verdict(self):
        return self.store.snapshot()["stage_results"].get(digest(self.ref("fixing")), {}).get("engineering_verdict")

    def test_a_later_fail_replaces_an_earlier_pass_until_a_newer_repair(self):
        self.dependent_route(False)
        for number, verdict in enumerate(("PASS", "FAIL", "PASS")):
            _, handoffs = self.start_effects(f"fix-{number}", [self.effect(f"e{number}")])
            self.report(f"fix-{number}", handoffs[f"e{number}"], verdict)
            stored = self.store.snapshot()["stage_results"][digest(self.ref("fixing"))]
            self.assertEqual((stored["engineering_verdict"], stored["authorization"]), (verdict, f"auth-fix-{number}"))
            if verdict == "FAIL":
                with self.assertRaisesRegex(ValueError, "prerequisite engineering verdict is FAIL: fixing"):
                    self.authorize("entrance", "cad-entrance", "door-fail", [self.effect("door-fail")])
        self.start_cad("entrance", "cad-entrance", "door")

    def test_the_verdict_of_a_stage_comes_from_all_its_effects_in_each_order(self):
        self.dependent_route(False)
        for number, order in enumerate((("FAIL", "PASS"), ("PASS", "FAIL"), ("PASS", "PASS"), ("PASS", "NOT_REQUIRED"))):
            with self.subTest(order=order):
                names = [f"a{number}", f"b{number}"]
                _, handoffs = self.start_effects(f"both-{number}", [self.effect(name) for name in names])
                self.report(f"both-{number}", handoffs[names[0]], order[0])
                job = operations.job_action(self.store, "status", f"both-{number}")
                self.assertEqual((job["status"], job.get("engineering_verdict")),
                                 ("HANDED_OFF", "FAIL" if order[0] == "FAIL" else None))
                self.assertEqual(operations.compact_job(job)["engineering_verdict"], "FAIL" if order[0] == "FAIL" else "OPEN")
                self.report(f"both-{number}", handoffs[names[1]], order[1])
                expected = "FAIL" if "FAIL" in order else "PASS"
                self.assertEqual(self.stored_verdict(), expected)
                task = operations.job_action(self.store, "status", f"both-{number}", detail="task")
                self.assertEqual((task["status"], task["engineering_verdict"]), ("VERIFIED", expected))
                rejected = "read the rejected result and authorize a correction"
                self.assertEqual(task["control"].get("action") == rejected, expected == "FAIL")

    def test_an_absent_verdict_of_one_effect_is_open_and_named(self):
        for required in (True, False):
            with self.subTest(required=required):
                self.setUp()
                self.dependent_route(required)
                _, handoffs = self.start_effects("both", [self.effect("e1"), self.effect("e2")])
                self.report("both", handoffs["e1"])
                self.report("both", handoffs["e2"], None)
                self.assertEqual(self.stored_verdict(), "OPEN")
                if required:
                    with self.assertRaisesRegex(ValueError, "verdict required: fixing. No verdict from effect e2"):
                        self.authorize("entrance", "cad-entrance", "door", [self.effect("door")])
                    continue
                self.start_cad("entrance", "cad-entrance", "door")
                job = operations.job_action(self.store, "status", "door")
                self.assertEqual(operations.compact_job(job)["open_subjects"][0]["missing"], ["e2"])
                self.assertIn("The receipt of the effect e2 states no verdict.", job["open_subjects"][0]["reason"])

    def test_a_stage_without_any_verdict_names_each_effect(self):
        self.dependent_route(False)
        _, handoffs = self.start_effects("none", [self.effect("e1"), self.effect("e2")])
        self.report("none", handoffs["e1"], None)
        self.report("none", handoffs["e2"], None)
        self.assertIsNone(self.stored_verdict())
        compact = operations.compact_job(operations.job_action(self.store, "status", "none"))
        self.assertEqual((compact["engineering_verdict"], compact["verdict_missing"]), ("OPEN", ["e1", "e2"]))
        self.assertIn("The receipt of the effect e1, e2 states no engineering verdict.", compact["missing_evidence"])
        self.start_cad("entrance", "cad-entrance", "door")
        row, = operations.job_action(self.store, "status", "door")["open_subjects"]
        self.assertEqual((row["stage"], row["engineering_verdict"], row["missing"]), ("fixing", None, ["e1", "e2"]))
        self.assertIn("The result of the prerequisite stage fixing states no engineering verdict.", row["reason"])
        with self.store.transaction() as state:  # a record of an earlier version names no effect
            for result in state["stage_results"].values():
                result.pop("verdict_missing", None)
            found = operations.open_prerequisites({"fixing": dict(result=next(iter(state["stage_results"].values())))})
        self.assertEqual((found[0]["missing"], found[0]["reason"]),
                         ([], "The result of the prerequisite stage fixing states no engineering verdict."))

    def test_a_cad_job_of_an_earlier_version_gives_the_verdict_of_its_receipts(self):
        _, handoffs = self.start_effects("old", [self.effect("e1")])
        self.report("old", handoffs["e1"], "FAIL")
        with self.store.transaction() as state:
            del state["jobs"]["old"]["engineering_verdict"]
        task = operations.job_action(self.store, "status", "old", detail="task")
        self.assertEqual((task["engineering_verdict"], task["control"]["action"]),
                         ("FAIL", "read the rejected result and authorize a correction"))

    def test_a_level_of_the_owner_holds_an_effect_of_another_program(self):
        for number, (level, reason) in enumerate((("ask", "the owner reserved this item for a decision"),
                                                  ("stop", "the owner stopped this item"),
                                                  ("draft", "the level draft starts no effect outside the launcher"))):
            key, effect = f"held-{number}", self.effect(f"h{number}")
            ref = self.authorize("fixing", "cad-fixing", key, [effect])
            self.prepared("cad-fixing", key, ref)
            for preference in (level, "to_goal"):
                operations.record_conflict_decision(self.store, dict(
                    event_id=f"{key}-{preference}", action="preference", preference=preference, scope=dict(request_id=key)))
                reply = operations.stage_check(self.store, self.handoff("cad-fixing", key, ref, effect))
                if preference == level:
                    self.assertEqual((reply["status"], reply["level"], reply["blockers"][0]["reason"]), ("BLOCKED", level, reason))
                    self.assertEqual(self.store.snapshot()["stage_handoffs"].keys() & {effect["effect_id"]}, set())
                    self.assertEqual(self.store.snapshot()["jobs"][key]["status"], "PENDING")
            self.assertEqual(reply["status"], "AUTHORIZED")

    def test_the_failure_of_one_effect_keeps_the_receipt_of_another_effect(self):
        for number, order in enumerate((("FAILED", "PASS"), ("PASS", "FAILED"))):
            with self.subTest(order=order):
                key, names = f"mixed-{number}", [f"a{number}", f"b{number}"]
                _, handoffs = self.start_effects(key, [self.effect(name) for name in names])
                for name, software in zip(names, order):
                    self.assertEqual(self.report(key, handoffs[name], software=software)["status"], "RECORDED")
                before = operations.job_action(self.store, "status", key)
                failed = names[order.index("FAILED")]
                self.assertEqual((before["status"], before["gap"], before["effect_gaps"]),
                                 ("FAILED", f"{failed}: FAILED", {failed: "FAILED"}))
                for name, software in zip(names, order):
                    repeated = self.report(key, handoffs[name], software=software)
                    self.assertEqual((repeated["status"], repeated["current"]), ("RECORDED", True))
                self.assertEqual(operations.job_action(self.store, "status", key), before)
                self.assertIsNone(self.stored_verdict())

    def test_a_cancelled_effect_after_a_failure_keeps_the_first_cause(self):
        _, handoffs = self.start_effects("stop", [self.effect("e1"), self.effect("e2")])
        self.report("stop", handoffs["e1"], software="FAILED")
        operations.job_action(self.store, "cancel", "stop")
        self.assertEqual(self.report("stop", handoffs["e2"])["status"], "QUARANTINED")
        job = operations.job_action(self.store, "status", "stop")
        self.assertEqual((job["gap"], sorted(job["effect_gaps"])), ("e1: FAILED", ["e1", "e2"]))

    def test_replaced_transitive_result_invalidates_prepared_and_inflight_dependents(
        self,
    ):
        self.route_revision = 2
        self.request["routes"][0]["revision"] = 2
        self.request["routes"][0]["stages"][0]["prerequisites"] = ["fixing"]
        self.write(self.case_path, self.request)
        proposal = plan(self.request)
        self.cli(
            "decide",
            dict(
                self.choice,
                event_id="select-2",
                route_revision=2,
                plan_digest=proposal["digest"],
                route_digest=proposal["alternatives"][0]["digest"],
            ),
        )
        self.review("architect", "approve", "A1")
        self.review("occupants", "approve", "B1")
        fixing, first = self.start_cad("fixing", "cad-fixing", "fixing-1")
        self.receipt("fixing-1", first, "first")
        self.event("layout", "ready-1", "ready")
        _, inflight = self.start_cad("entrance", "cad-entrance", "inflight")
        effect = self.effect("pending")
        pending = self.authorize("entrance", "cad-entrance", "pending", [effect])
        self.prepared("cad-entrance", "pending", pending)

        self.event(
            "fixing",
            "withdraw-fixing",
            "withdraw",
            authorization_event_id=fixing["authorization_event_id"],
        )
        _, second = self.start_cad("fixing", "cad-fixing", "fixing-2")
        self.receipt("fixing-2", second, "second")
        self.event("layout", "ready-2", "ready")
        with self.assertRaisesRegex(ValueError, "stage dependency versions changed"):
            operations.stage_check(
                self.store,
                self.handoff("cad-entrance", "pending", pending, effect),
            )
        self.assertEqual(
            self.receipt("inflight", inflight, "obsolete", code=1)["status"],
            "QUARANTINED",
        )
        self.assertEqual(
            dispatch.reconcile(self.store, self.model_result("independent"))["status"],
            "VERIFIED",
        )
        _, current = self.start_cad("entrance", "cad-entrance", "current")
        self.assertEqual(
            self.receipt("current", current, "current")["status"], "RECORDED"
        )

    def test_reverse_completion_preserves_newer_stage_result(self):
        _, old = self.start_cad("fixing", "cad-fixing", "older")
        latest, new = self.start_cad("fixing", "cad-fixing", "newer")
        self.assertEqual(self.receipt("newer", new, "new result")["status"], "RECORDED")
        self.assertEqual(
            self.receipt("older", old, "old result", code=1)["status"], "QUARANTINED"
        )
        with self.store.transaction() as state:
            result = state["stage_results"][digest(self.ref("fixing"))]
            self.assertEqual(result["authorization"], latest["authorization_event_id"])
            self.assertEqual(result["result_digest"], digest("new result"))
            self.assertIn("newer stage result", state["quarantine"][-1]["reason"])

    def bound_cad_receipt(self, job, handoff_id, effect, result="completed"):
        return dict(
            request_id=job,
            handoff_id=handoff_id,
            result_digest=digest(result),
            software_status="VERIFIED",
            **{
                name: effect[name] for name in ("effect_id", "target", "payload_digest")
            },
        )

    def test_result_binding_matches_original_batch_and_editor_effect(self):
        for kind in ("batch", "editor"):
            with self.subTest(kind=kind):
                effect = self.effect(kind)
                if kind == "batch":
                    effect["target"] = dict(
                        source_digest=digest("source"), output_target="layout"
                    )
                    wrong_target = dict(
                        effect["target"], output_target="different-layout"
                    )
                else:
                    wrong_target = dict(
                        effect["target"], document_id="unrelated-editor"
                    )
                ref = self.authorize("fixing", "cad-fixing", kind, [effect])
                self.prepared("cad-fixing", kind, ref)
                handoff = operations.stage_check(
                    self.store, self.handoff("cad-fixing", kind, ref, effect)
                )["handoff_id"]
                receipt = self.bound_cad_receipt(kind, handoff, effect)
                for changed in (
                    dict(target=wrong_target),
                    dict(payload_digest=digest("unrelated request")),
                    dict(effect_id="different-effect"),
                ):
                    failure = self.cli("stage-result", dict(receipt, **changed), code=2)
                    self.assertIn("binding differs", failure["reason"])
                incomplete = {
                    key: value for key, value in receipt.items() if key != "effect_id"
                }
                self.assertIn(
                    "complete CAD result binding",
                    self.cli("stage-result", incomplete, code=2)["reason"],
                )
                legacy = {
                    key: value
                    for key, value in receipt.items()
                    if key not in operations.RESULT_BINDING_FIELDS
                }
                self.assertFalse(self.cli("stage-result", legacy)["binding_verified"])
                bound = self.cli("stage-result", receipt)
                self.assertEqual(
                    bound,
                    dict(
                        status="RECORDED",
                        handoff_id=handoff,
                        current=True,
                        binding_verified=True,
                        effects_without_value_check=[kind],
                    ),
                )
                self.assertEqual(self.cli("stage-result", receipt), bound)
                self.assertIn(
                    "receipt conflict",
                    self.cli(
                        "stage-result",
                        dict(receipt, result_digest=digest("different")),
                        code=2,
                    )["reason"],
                )

    def test_recorded_result_replay_rechecks_withdrawal_and_supersession(self):
        for later in ("withdraw", "newer"):
            with self.subTest(later=later):
                effect = self.effect(later)
                ref = self.authorize("fixing", "cad-fixing", later, [effect])
                self.prepared("cad-fixing", later, ref)
                handoff = operations.stage_check(
                    self.store, self.handoff("cad-fixing", later, ref, effect)
                )["handoff_id"]
                receipt = self.bound_cad_receipt(later, handoff, effect)
                self.assertTrue(self.cli("stage-result", receipt)["current"])
                self.assertTrue(self.cli("stage-result", receipt)["current"])
                if later == "withdraw":
                    self.event(
                        "fixing",
                        "withdraw-recorded",
                        "withdraw",
                        authorization_event_id=ref["authorization_event_id"],
                    )
                    reason = "withdrawn"
                else:
                    _, newer = self.start_cad("fixing", "cad-fixing", "replacement")
                    self.receipt("replacement", newer, "new result")
                    reason = "newer stage result"
                rejected = self.cli("stage-result", receipt, code=1)
                self.assertEqual(
                    (
                        rejected["status"],
                        rejected["recorded_status"],
                        rejected["current"],
                    ),
                    ("QUARANTINED", "RECORDED", False),
                )
                self.assertTrue(rejected["binding_verified"])
                self.assertIn(reason, rejected["reason"])
                with self.store.transaction() as state:
                    self.assertEqual(
                        state["stage_handoffs"][handoff]["receipt"], receipt
                    )
                    self.assertEqual(
                        state["stage_handoffs"][handoff]["status"], "RECORDED"
                    )
                    self.assertEqual(state["jobs"][later]["status"], "VERIFIED")

    def test_choice_replay_and_evidence_approval(self):
        one = self.cli("decide", self.choice)
        self.assertEqual(one, self.cli("decide", self.choice))
        different = dict(self.choice, scope="different")
        self.assertIn(
            "decision ID conflict", self.cli("decide", different, code=2)["reason"]
        )
        self.assertIn(
            "planning result changed",
            self.cli(
                "decide",
                dict(self.choice, event_id="other", plan_digest="changed"),
                code=2,
            )["reason"],
        )
        with self.assertRaisesRegex(ValueError, "approval required from architect"):
            self.authorize("entrance", "cad-entrance", "case-a", [self.effect("door")])
        self.review("architect", "approve", "A1")
        with self.assertRaisesRegex(ValueError, "approval required from occupants"):
            self.event("layout", "ready1", "ready")
        self.review("occupants", "object", "B1")
        with self.assertRaisesRegex(ValueError, "approval required from occupants"):
            self.event("layout", "ready2", "ready")
        self.review("occupants", "approve", "B2")
        self.event("layout", "ready3", "ready")
        ref = self.authorize(
            "entrance", "cad-entrance", "case-a", [self.effect("door")]
        )
        self.assertEqual(
            self.prepared("cad-entrance", "case-a", ref)["status"], "PENDING"
        )
        forged = dict(ref, route_id="invented")
        with self.assertRaisesRegex(ValueError, "route choice unavailable"):
            self.prepared("cad-entrance", "invented", forged)
        with self.assertRaisesRegex(ValueError, "complete stage_ref"):
            operations.prepare(
                self.store, "cad-entrance", dict(request_id="legacy", input=self.sample)
            )
        with patch.dict(os.environ, XDG_STATE_HOME=str(self.root / "other-journal")):
            with self.assertRaisesRegex(ValueError, "different operator journal"):
                operations.prepare(
                    Store(self.project),
                    "cad-entrance",
                    dict(request_id="elsewhere", input=self.sample, stage_ref=ref),
                )

    def test_cad_handoff_withdrawal_and_independent_effect(self):
        first = self.effect("outer")
        child = self.effect("child", parent="outer")
        ref = self.authorize("fixing", "cad-fixing", "fix", [first, child])
        self.prepared("cad-fixing", "fix", ref)
        payload = self.handoff("cad-fixing", "fix", ref, first)
        handed = self.cli("stage-check", payload)
        self.assertEqual(handed["status"], "AUTHORIZED")
        self.assertIn(
            "already handed off", self.cli("stage-check", payload, code=2)["reason"]
        )
        request = self.handoff("cad-fixing", "fix", ref, child, handed["handoff_id"])
        self.event(
            "fixing",
            "revoked",
            "withdraw",
            authorization_event_id=ref["authorization_event_id"],
        )
        self.assertIn("withdrawn", self.cli("stage-check", request, code=2)["reason"])
        self.assertEqual(
            self.receipt("fix", handed["handoff_id"], "obsolete", code=1)["status"],
            "QUARANTINED",
        )
        self.assertEqual(
            self.receipt("fix", handed["handoff_id"], "obsolete", code=1)["status"],
            "QUARANTINED",
        )
        control = self.effect("independent")
        ref = self.authorize("fixing", "cad-fixing", "control", [control])
        self.prepared("cad-fixing", "control", ref)
        result = self.cli(
            "stage-check", self.handoff("cad-fixing", "control", ref, control)
        )
        self.assertEqual(
            self.receipt("control", result["handoff_id"], 1)["status"], "RECORDED"
        )
        self.assertEqual(
            operations.job_action(self.store, "status", "control")["status"], "VERIFIED"
        )

    def test_delegation_completes_each_child_once_after_restart(self):
        parent = self.effect("batch")
        child = self.effect("tile", parent="batch")
        ref = self.authorize("fixing", "cad-fixing", "delegate", [parent, child])
        self.prepared("cad-fixing", "delegate", ref)
        parent_id = self.cli(
            "stage-check", self.handoff("cad-fixing", "delegate", ref, parent)
        )["handoff_id"]
        blocked = self.receipt("delegate", parent_id, "early", code=2)
        self.assertIn("delegated effects are unresolved", blocked["reason"])
        request = self.handoff("cad-fixing", "delegate", ref, child, parent_id)
        child_id = operations.stage_check(Store(self.project), request)["handoff_id"]
        self.assertIn(
            "already handed off", self.cli("stage-check", request, code=2)["reason"]
        )
        self.assertEqual(
            self.receipt("delegate", child_id, "tile")["status"], "RECORDED"
        )
        self.assertEqual(
            self.receipt("delegate", parent_id, "batch")["status"], "RECORDED"
        )
        self.assertEqual(
            operations.job_action(self.store, "status", "delegate")["status"],
            "VERIFIED",
        )

    def test_revision_change_reopens_only_dependent_stage(self):
        self.review("architect", "approve", "A1")
        self.review("occupants", "approve", "B1")
        self.event("layout", "ready", "ready")
        A, B = self.effect("door"), self.effect("fixing")
        entrance = self.authorize("entrance", "cad-entrance", "door", [A])
        fixing = self.authorize("fixing", "cad-fixing", "fixing", [B])
        self.prepared("cad-entrance", "door", entrance)
        self.prepared("cad-fixing", "fixing", fixing)
        self.write("versions.json", dict(self.versions, fixing="B"))
        self.assertIn(
            "input revision changed",
            self.cli(
                "stage-check", self.handoff("cad-fixing", "fixing", fixing, B), code=2
            )["reason"],
        )
        self.assertEqual(
            self.cli("stage-check", self.handoff("cad-entrance", "door", entrance, A))[
                "status"
            ],
            "AUTHORIZED",
        )

    def test_dispatch_withdrawal_before_and_after_send(self):
        stub = dict(
            model=dict(
                id="fixture",
                revision="R1",
                name="fixture",
                billing="fixture",
                max_output_tokens=20,
            ),
            service=dict(id="service", provider="fixture", location="local"),
        )
        for timing in ("before", "after"):

            def withdraw():
                self.event(
                    "model",
                    "withdraw-" + timing,
                    "withdraw",
                    authorization_event_id=ref["authorization_event_id"],
                )

            def provider(*args):
                withdraw()
                return {"result": {"derived": 1}}

            request = self.model_request(timing)
            ref = request["stage_ref"]
            with (
                patch.object(dispatch, "select", return_value=stub),
                patch.object(dispatch, "check_limit", return_value=0),
                patch.object(
                    dispatch.providers, "invoke", side_effect=provider
                ) as sends,
            ):
                if timing == "before":
                    with self.assertRaisesRegex(ValueError, "withdrawn"):
                        dispatch.dispatch(
                            self.store, request, notify=lambda _: withdraw()
                        )
                    sends.assert_not_called()
                else:
                    result = dispatch.dispatch(
                        self.store, request, notify=lambda _: None
                    )
                    self.assertEqual(result["status"], "QUARANTINED")
                    self.assertNotIn("result", result)
                    sends.assert_called_once()
                    with self.assertRaisesRegex(ValueError, "withdrawn"):
                        dispatch.dispatch(self.store, request)
                    sends.assert_called_once()

    def test_local_withdrawal_after_handoff_preserves_quarantined_output(self):
        (self.project / "measure.py").write_text(
            'import json\nprint(json.dumps({"result": 2}))\n'
        )
        contract = dict(
            entry="measure.py",
            owner="fixture",
            source="fixture",
            role="mechanical-engineer",
            operation="measure",
            term="measure",
            conditions={},
            checks=["result"],
            cases=[dict(input=self.sample, expected={"result": 2})],
            require_stage=True,
        )
        receipt = registry.stage(self.store, contract)
        registry.activate(self.store, "measure", receipt["revision"], None, "reviewer")
        self.event(
            "local",
            "auth-after-worker",
            "authorize",
            operation="measure",
            request_id="after-worker",
            input_digest=digest(self.sample),
            effects=[],
            write={"path": "result.json"},
        )
        ref = self.ref("local", "auth-after-worker")
        request = dict(
            request_id="after-worker",
            input=self.sample,
            stage_ref=ref,
            output_path="result.json",
        )
        with patch.object(operations, "evidence", return_value={}):
            self.assertEqual(
                operations.prepare(self.store, "measure", request)["status"], "PENDING"
            )

        def worker(*args):
            self.event(
                "local",
                "withdraw-after-worker",
                "withdraw",
                authorization_event_id=ref["authorization_event_id"],
            )
            return {"result": 2}

        with (
            patch.object(operations, "evidence", return_value={}),
            patch.object(registry, "invoke", side_effect=worker) as calls,
        ):
            result = operations.run(self.store, "after-worker")
            self.assertEqual(result["status"], "QUARANTINED")
            calls.assert_called_once()
            self.assertFalse((self.project / "result.json").exists())
            with self.store.transaction() as state:
                self.assertEqual(state["quarantine"][0]["result"], {"result": 2})
            with self.assertRaisesRegex(ValueError, "current state"):
                operations.run(self.store, "after-worker", resume=True)

    def test_inspect_withholds_capability_for_stopped_stage(self):
        ref = self.ref("entrance")
        self.event("entrance", "stop-inspect", "stop")
        request = dict(request_id="inspect-job", input={"input_versions": {"layout": "A"}},
                       conditions={}, stage_ref=ref)
        with self.store.transaction() as state:
            state["jobs"]["inspect-job"] = dict(
                request_id="inspect-job", operation="measure", session=self.store.session,
                project=self.store.key, actor=self.store.actor, status="PENDING", request=request,
                stage_ref=ref,
            )
        captured = {}

        def resolve_capability(store, operation, **kwargs):
            captured.update(kwargs)
            return {"status": "UNKNOWN", "selected": None}

        with patch.object(capabilities, "resolve", side_effect=resolve_capability):
            inspection = procedure.inspect(self.store, "inspect-job")
        self.assertEqual(captured["stage"]["stage_id"], "entrance")
        self.assertTrue(captured["stage"]["stopped"])
        self.assertEqual(captured["input_versions"], {"layout": "A"})
        self.assertEqual(inspection["next"], "resolve stopped decision stage")

    def test_shared_evidence_paths_are_read_once_for_impact(self):
        self.write("shared-evidence.json", {"value": "same artifact"})
        shared = self.project / "shared-evidence.json"
        pin = dict(path="shared-evidence.json", sha256=digest(shared.read_bytes()))
        request = case(
            [route("shared-paths", "local_check", self.output,
                   [stage("finish", "Check shared evidence", self.output,
                          observations=["first", "second"])], source_refs=["first", "second"])],
            outcome=self.output,
            evidence=[dict(id="first", revision="A", applicable=True, **pin),
                      dict(id="second", revision="B", applicable=True, **pin)],
        )
        self.assertEqual(len(plan(request)["alternatives"]), 1)
        with self.store.transaction() as state:
            ref = dict(project="fixture", route_id="decision-route", route_revision=self.route_revision,
                       artifact_revision="R1", stage_id="entrance")
            route_key = digest([ref["route_id"], ref["route_revision"]])
            state["decision_routes"][route_key]["evidence"] = {"first": pin, "second": pin}
        original = operations.project_file
        reads = []

        def counted(store, name):
            if name == "shared-evidence.json":
                reads.append(name)
            return original(store, name)

        with patch.object(operations, "project_file", side_effect=counted):
            operations.stage_observed_impact(self.store, self.store.snapshot(), {"stage_ref": ref})
        self.assertEqual(reads, ["shared-evidence.json"])

    def test_denied_stage_permission_skips_local_and_catalogue_impact_probes(self):
        ref = dict(project="fixture", route_id="permission-impact", route_revision=1,
                   artifact_revision="R1", stage_id="local")
        route_record = dict(
            route=dict(id=ref["route_id"], revision=1, source_refs=[], input_versions={},
                       stages=[dict(id="local", prerequisites=[], required_observations=["local-pin"]),
                               dict(id="independent", prerequisites=[], required_observations=[])]),
            evidence={"local-pin": dict(path="private.json")}, family="fixture", key="active",
        )
        with self.store.transaction() as state:
            state["decision_routes"][digest([ref["route_id"], 1])] = route_record
        with patch.object(operations.components, "require_skills", side_effect=ValueError("disabled")), \
             patch.object(operations, "observed_path_digest", side_effect=AssertionError("file probe")), \
             patch.object(operations, "stage_kb_impacts", side_effect=AssertionError("catalogue probe")):
            result = operations.stage_observed_impact(
                self.store, self.store.snapshot(), {"stage_ref": ref}
            )
        self.assertEqual([(row["stage"], row["status"]) for row in result], [("local", "UNKNOWN")])

    def test_denied_knowledge_search_permission_skips_impact_coordinator(self):
        root = dict(kb="fixture", kind="resource", id="R-ROOT", revision=1,
                    source_revision="catalog-old", resource_sha256="a" * 64)
        roots = {("fixture", "resource", "R-ROOT", 1, "catalog-old"): root}
        state = self.store.empty()
        with patch.object(operations, "resolve", return_value={"harness": True, "locations": ["local"]}), \
             patch.object(operations, "stage_operator"), \
             patch.object(operations.components, "require_skills", side_effect=[None, ValueError("disabled")]) as require_skills, \
             patch("mcp_catalog.coordinator", side_effect=AssertionError("coordinator entered")):
            changes, impacts = operations.stage_kb_impacts(self.store, roots, state=state)
        self.assertEqual(require_skills.call_args_list[0].args[2], operations.components.ROUTER)
        self.assertEqual(require_skills.call_args_list[1].args[2], operations.components.KNOWLEDGE_SEARCH)
        self.assertEqual(impacts, [])
        self.assertEqual(changes[0]["failure_code"], "impact-probe-blocked")

    def test_stage_next_checks_router_permission_before_route_file_reads(self):
        with patch.object(operations.components, "require_skills", side_effect=ValueError("router disabled")), \
             patch.object(operations, "project_file", side_effect=AssertionError("local file probe")):
            result = operations.stage_next(
                self.store, self.store.snapshot(), {"stage_ref": self.ref("layout")}
            )
        self.assertEqual(result["status"], "BLOCKED")
        self.assertIn("router disabled", result["reason"])

    def test_same_session_foreign_status_is_hidden_at_raw_and_mcp_entrypoints(self):
        with self.store.transaction() as state:
            state["jobs"]["foreign-status"] = dict(
                request_id="foreign-status", session=self.store.session,
                project="another-project", actor=self.store.actor, status="VERIFIED",
                private_receipt="must not be returned",
            )
        for via_mcp in (False, True):
            with self.assertRaisesRegex(ValueError, "different project or state owner"):
                operations.job_action(self.store, "status", "foreign-status", via_mcp=via_mcp)

    def test_changed_catalog_alias_requires_exact_resource_change_before_impact(self):
        resource = {"id": "R-ROOT", "rev": 1, "kind": "protocol", "goal": "Old provision"}
        pin = dict(kb="fixture", kind="resource", id="R-ROOT", revision=1,
                   source_revision="catalog-old", resource_sha256=digest(resource))
        roots = {("fixture", "resource", "R-ROOT", 1, "catalog-old"): pin}

        def run(exact_resource, dependents):
            calls = []

            @contextmanager
            def coordinator(*args, **kwargs):
                def call(context, tool, parameters):
                    calls.append((tool, parameters))
                    if tool == "list_kbs":
                        return {"aliases": [{"kb": "fixture", "availability": "available",
                                             "revision": "catalog-new", "impact_kinds": ["resource"]}]}
                    if tool == "get":
                        return {"kb": "fixture", "source_revision": "catalog-new",
                                "result": exact_resource}
                    if tool == "impact":
                        return {"kb": "fixture", "result": {
                            "root": {"kb": "fixture", "kind": "resource", "id": "R-ROOT", "revision": 1,
                                     "source_revision": "catalog-new"},
                            "dependents": dependents, "outcome": "complete",
                            "total": len(dependents), "total_complete": True, "unavailable": [],
                            "page": {"offset": 0, "limit": 20, "snapshot": "snapshot-1",
                                     "has_more": False},
                        }}
                    raise AssertionError(tool)
                yield call, {}

            with patch("mcp_catalog.coordinator", side_effect=coordinator):
                changes, impacts = operations.stage_kb_impacts(self.store, roots)
            return changes, impacts, calls

        unchanged, impacts, calls = run(resource, [])
        self.assertEqual(unchanged, [])
        self.assertEqual(impacts, [])
        self.assertEqual([tool for tool, _ in calls], ["list_kbs", "get"])

        changed_resource = dict(resource, goal="Revised provision")
        dependent = {"kb": "fixture", "kind": "resource", "id": "R-DEPENDENT", "revision": 2}
        changes, impacts, calls = run(changed_resource, [dependent])
        self.assertEqual([tool for tool, _ in calls], ["list_kbs", "get", "impact"])
        self.assertEqual(changes[0]["unknown"], False)
        route_record = {
            "source_refs": ["root"], "input_versions": {},
            "stages": [
                {"id": "target", "prerequisites": [], "required_observations": ["root"]},
                {"id": "dependent", "prerequisites": [], "required_observations": ["dependent"]},
                {"id": "successor", "prerequisites": ["target"], "required_observations": ["successor"]},
                {"id": "independent", "prerequisites": [], "required_observations": ["independent"]},
            ],
        }
        evidence = {"root": pin, "dependent": dependent, "successor": {"sha256": "a" * 64},
                    "independent": {"sha256": "b" * 64}}
        affected = {row["stage"]: row["status"] for row in affected_stages(route_record, evidence, changes, impacts)}
        self.assertEqual(affected, {"target": "REOPEN", "dependent": "REOPEN", "successor": "REOPEN"})
        traced = {row["stage"]: row for row in affected_stages(route_record, evidence, changes, impacts)}
        self.assertEqual(traced["dependent"]["causes"][0]["id"], "R-ROOT")
        self.assertEqual(traced["successor"]["predecessors"], ["target"])
        partial = [dict(changes[0], unknown=True)]
        partial_rows = affected_stages(route_record, evidence, partial, impacts)
        self.assertEqual({row["stage"]: row["status"] for row in partial_rows},
                         {"target": "UNKNOWN", "dependent": "UNKNOWN", "successor": "UNKNOWN"})
        self.assertTrue(all(row["causes"][0]["id"] == "R-ROOT" for row in partial_rows))
        eligible_route = {"route": route_record, "evidence": evidence, "stage_sources": ["root"]}
        with patch.object(operations, "stage_kb_impacts", return_value=(changes, impacts)) as impact_check:
            with self.assertRaisesRegex(ValueError, "stage affected by changed knowledge evidence: dependent"):
                operations.check_stage_inputs(
                    self.store, {}, eligible_route, route_record["stages"][1], state=self.store.snapshot(),
                )
            impact_check.assert_called_once()
        with patch.object(operations, "stage_kb_impacts", return_value=(changes, impacts)):
            operations.check_stage_inputs(
                self.store, {}, eligible_route, route_record["stages"][3], state=self.store.snapshot(),
            )
        self.assertEqual(
            {row["stage"] for row in affected_stages(route_record, evidence, changes,
                                                       [dict(result=dict(root=impacts[0]["result"]["root"],
                                                                         dependents=[], outcome="complete",
                                                                         page={"has_more": False}))])},
            {"target", "successor"},
        )

    def test_stage_impact_reuses_exact_same_stage_provision_content_digest(self):
        ref = self.ref("resource-stage")
        route_record = {
            "key": "active", "family": "fixture", "route": {
                "id": ref["route_id"], "revision": ref["route_revision"],
                "source_refs": ["resource-root"], "input_versions": {},
                "stages": [dict(id="resource-stage", prerequisites=[], required_observations=["resource-root"])],
            },
            "evidence": {"resource-root": dict(
                kb="fixture", kind="resource", id="R-ROOT", revision=1,
                source_revision="catalog-r1", edition_id="edition", locator="4",
            )},
        }
        route_key = digest([ref["route_id"], ref["route_revision"]])
        evidence = {"required_evidence": [{"id": "root", "status": "PASS", "provisions": [{
            "pin": dict(kb="fixture", kind="resource", id="R-ROOT", revision=1,
                        source_revision="catalog-r1", edition_id="edition", locator="4"),
            "content_sha256": "a" * 64,
        }]}]}
        with self.store.transaction() as state:
            state["decision_routes"][route_key] = route_record
            state["decision_active"]["fixture"] = route_key
        captured = []

        def capture_roots(store, roots, *, state=None):
            captured.append(dict(roots))
            return [], []

        policy = {"harness": True, "locations": ["local"], "stage_control": self.control}
        with patch.object(operations, "resolve", return_value=policy), \
             patch.object(operations, "stage_operator", return_value=self.control), \
             patch.object(operations, "observed_stage_versions", return_value=({}, None)), \
             patch.object(operations, "stage_events", return_value=[]), \
             patch.object(operations, "stage_kb_impacts", side_effect=capture_roots):
            current_job = dict(stage_ref=ref, evidence=evidence,
                               evidence_receipt_digest=digest(evidence))
            operations.stage_observed_impact(self.store, self.store.snapshot(), current_job)
            conflict = json.loads(json.dumps(evidence))
            conflict["required_evidence"][0]["provisions"].append({
                "pin": dict(evidence["required_evidence"][0]["provisions"][0]["pin"]),
                "content_sha256": "b" * 64,
            })
            conflicted_job = dict(stage_ref=ref, evidence=conflict,
                                  evidence_receipt_digest=digest(conflict))
            operations.stage_observed_impact(self.store, self.store.snapshot(), conflicted_job)

        pin = next(iter(captured[0].values()))
        self.assertEqual(pin["content_sha256"], "a" * 64)
        conflicted_pin = next(iter(captured[1].values()))
        self.assertNotIn("content_sha256", conflicted_pin)
        self.assertNotIn("content_sha256", route_record["evidence"]["resource-root"])

    def test_prepare_passes_only_exact_verified_current_job_to_stage_check(self):
        request = dict(request_id="prepare-current", input={}, stage_ref=dict(
            project="fixture", route_id="decision-route", route_revision=1,
            stage_id="local", artifact_revision="R1", authorization_event_id="auth-current",
        ))
        fingerprint = digest([self.store.key, self.store.session, "measure", request])
        prior = dict(request_id=request["request_id"], operation="measure", actor=self.store.actor,
                     project=self.store.key, session=self.store.session, fingerprint=fingerprint,
                     request=request, stage_ref=request["stage_ref"], status="VERIFIED", runner="local",
                     input_digest=digest(request["input"]), revision="revision-1", result={"result": 1},
                     output_digest=digest({"result": 1}))
        with self.store.transaction() as state:
            state["jobs"][request["request_id"]] = prior
        policy = {"harness": True, "stage_control": {"governed_operations": {"measure": "local"}}}
        with patch.object(operations, "resolve", return_value=policy), \
             patch.object(operations.components, "require_skills"), \
             patch.object(operations.components, "require_reader"), \
             patch.object(operations, "require_local_stage"), \
             patch.object(operations, "stage_eligibility", return_value=None) as eligibility, \
             patch.object(operations, "check", return_value={"contract": {}}), \
             patch.object(operations, "revalidate"), \
             patch.object(operations, "verify_result"):
            result = operations.prepare(self.store, "measure", request)
        self.assertEqual(result["status"], "VERIFIED")
        eligibility.assert_called_once()
        self.assertEqual(eligibility.call_args.kwargs["current_job"], prior)

    def test_same_job_reuses_enriched_impact_traversal_for_status_and_stage_check(self):
        ref = self.ref("resource-stage")
        route_record = {
            "key": "active", "family": "fixture", "route": {
                "id": ref["route_id"], "revision": ref["route_revision"],
                "scope": self.scope, "artifact_revision": "R1",
                "source_refs": ["resource-root"], "input_versions": {},
                "stages": [dict(id="resource-stage", prerequisites=[],
                                 required_observations=["resource-root"])],
            },
            "evidence": {"resource-root": dict(
                kb="fixture", kind="resource", id="R-ROOT", revision=1,
                source_revision="catalog-r1", edition_id="edition", locator="4",
            )},
            "stage_sources": ["resource-root"],
        }
        route_key = digest([ref["route_id"], ref["route_revision"]])
        with self.store.transaction() as state:
            state["decision_routes"][route_key] = route_record
            state["decision_active"]["fixture"] = route_key
        evidence = {"required_evidence": [{"id": "root", "status": "PASS", "provisions": [{
            "pin": dict(kb="fixture", kind="resource", id="R-ROOT", revision=1,
                        source_revision="catalog-r1", edition_id="edition", locator="4"),
            "content_sha256": "a" * 64,
        }]}]}
        current_job = dict(stage_ref=ref, evidence=evidence,
                           evidence_receipt_digest=digest(evidence))
        state = self.store.snapshot()
        observations = {}
        policy = {"harness": True, "locations": ["local"], "stage_control": self.control}
        with patch.object(operations, "resolve", return_value=policy), \
             patch.object(operations, "stage_operator", return_value=self.control), \
             patch.object(operations, "observed_stage_versions", return_value=({}, None)), \
             patch.object(operations, "stage_events", return_value=[]), \
             patch.object(operations, "stage_kb_impacts", return_value=([], [])) as impact_check:
            operations.stage_observed_impact(self.store, state, current_job, observations=observations)
            operations.check_stage_inputs(
                self.store, self.control, route_record, route_record["route"]["stages"][0],
                state=state, observations=observations, current_job=current_job,
            )
        impact_check.assert_called_once()
        self.assertNotIn("content_sha256", route_record["evidence"]["resource-root"])

    def test_stage_kb_impacts_uses_real_compact_inventory_and_impact_dispatch(self):
        import sys

        sys.path.insert(0, str(ROOT / "kb"))
        import mcp_catalog
        from resources import query
        from resource_store import distribution_digest, rebuild_resource_index

        path = self.root / "impact-fixture.sqlite3"
        with sqlite3.connect(path) as db:
            db.executescript((ROOT / "kb/schema.sql").read_text())
            db.executescript((ROOT / "kb/resources.sql").read_text())
            db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('doc','Fixture','Impact')")
            db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) "
                       "VALUES('edition','doc','R1','fixture','urn:impact:fixture')")
            db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('section','edition','1')")
            db.execute("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition) "
                       "VALUES('source','section','definition','Fixture','fixture','','active','fixture')")
            db.executemany(
                "INSERT INTO resource_revision(resource_id,revision,kind,title,scope,goal,statement_id,content_sha256) "
                "VALUES(?,1,'protocol',?,'fixture',?,'source','fixture')",
                [("R-ROOT", "Root", "before"), ("R-DEPENDENT", "Dependent", "uses root")],
            )
            db.executemany("INSERT INTO resource_dates(resource_id,revision) VALUES(?,1)",
                           [("R-ROOT",), ("R-DEPENDENT",)])
            db.execute("INSERT INTO resource_link(resource_id,revision,relation,target_id,target_revision) "
                       "VALUES('R-DEPENDENT',1,'uses','R-ROOT',1)")
            db.execute("INSERT INTO resource_snapshot(snapshot_id,base_sha256,input_sha256,reviewer,reviewed_at,rights_basis,review_sha256) "
                       "VALUES('fixture-review','fixture','fixture','fixture reviewer','2026-01-01','fixture','fixture')")
            db.execute("INSERT INTO snapshot_member(snapshot_id,resource_id,revision) "
                       "VALUES('fixture-review','R-ROOT',1),('fixture-review','R-DEPENDENT',1)")
            rebuild_resource_index(db)
            db.execute("INSERT INTO snapshot_export_seal(snapshot_id,canonical_rows_sha256) "
                       "VALUES('fixture-review',?)", (distribution_digest(db),))
            db.commit()
        with sqlite3.connect(path) as db:
            db.row_factory = sqlite3.Row
            layers, tools = mcp_catalog.capabilities(db)
            catalog = {"fixture": {"kb": "fixture", "tools": tools, "layers": layers}}
            dispatch_call = mcp_catalog.catalog_dispatch(catalog, query)
            original = dispatch_call({"fixture": db}, "get", {"kb": "fixture", "id": "R-ROOT", "rev": 1})
            prior_digest = digest(original["result"])
            db.execute("UPDATE resource_revision SET goal='after' WHERE resource_id='R-ROOT' AND revision=1")
            db.commit()

            calls = []

            @contextmanager
            def real_compact_coordinator(*args, **kwargs):
                def call(context, tool, parameters):
                    calls.append((tool, dict(parameters)))
                    return dispatch_call({"fixture": db}, tool, parameters)
                yield call, {}

            pin = {"kb": "fixture", "kind": "resource", "id": "R-ROOT", "revision": 1,
                   "source_revision": "catalog-old", "resource_sha256": prior_digest}
            roots = {("fixture", "resource", "R-ROOT", 1, "catalog-old"): pin}
            with patch("mcp_catalog.coordinator", side_effect=real_compact_coordinator):
                changes, impacts = operations.stage_kb_impacts(self.store, roots)

        self.assertEqual([tool for tool, _ in calls], ["list_kbs", "get", "impact"])
        inventory = calls[0][1]
        self.assertEqual(inventory, {"detail": "references", "aliases": ["fixture"]})
        self.assertFalse(any(tool == "impact" and parameters.get("detail") == "full"
                             for tool, parameters in calls))
        self.assertEqual(changes[0]["unknown"], False)
        self.assertEqual(impacts[0]["result"]["dependents"][0]["id"], "R-DEPENDENT")

    def test_changed_resource_impact_exhausts_pages_in_one_snapshot(self):
        resource = {"id": "R-ROOT", "rev": 1, "kind": "protocol", "goal": "Old provision"}
        pin = dict(kb="fixture", kind="resource", id="R-ROOT", revision=1,
                   source_revision="catalog-old", resource_sha256=digest(resource))
        roots = {("fixture", "resource", "R-ROOT", 1, "catalog-old"): pin}
        calls = []

        @contextmanager
        def coordinator(*args, **kwargs):
            def call(context, tool, parameters):
                calls.append((tool, dict(parameters)))
                if tool == "list_kbs":
                    return {"aliases": [{"kb": "fixture", "availability": "available",
                                         "revision": "catalog-new", "impact_kinds": ["resource"]}]}
                if tool == "get":
                    return {"kb": "fixture", "source_revision": "catalog-new",
                            "result": dict(resource, goal="Revised provision")}
                if tool == "impact":
                    offset = parameters.get("offset", 0)
                    return {"kb": "fixture", "result": {
                        "root": {"kb": "fixture", "kind": "resource", "id": "R-ROOT", "revision": 1,
                                 "source_revision": "catalog-new"},
                        "dependents": [{"kb": "fixture", "kind": "resource", "id": f"R-{offset}", "revision": 1}],
                        "unavailable": [],
                        "total": total, "total_complete": True,
                        "reasons": ["more dependents remain"] if offset < total - 1 else [],
                        "outcome": "incomplete" if offset < total - 1 else "complete",
                        "page": {"offset": offset, "limit": 1, "snapshot": "snapshot-1",
                                 "has_more": offset < total - 1, "next_offset": offset + 1 if offset < total - 1 else None},
                    }}
                raise AssertionError(tool)
            yield call, {}

        for total in (3, 200, 201, 202, 401):
            calls.clear()
            with self.subTest(total=total), patch("mcp_catalog.coordinator", side_effect=coordinator):
                changes, impacts = operations.stage_kb_impacts(self.store, roots)
            impact_calls = [parameters for tool, parameters in calls if tool == "impact"]
            self.assertEqual([row.get("offset", 0) for row in impact_calls], list(range(total)))
            self.assertTrue(all(call["snapshot"] == "snapshot-1" for call in impact_calls[1:]))
            self.assertEqual(changes[0]["unknown"], False)
            self.assertEqual(impacts[0]["result"]["outcome"], "complete")
            self.assertEqual(len(impacts[0]["result"]["dependents"]), total)

    def test_changed_snapshot_keeps_root_unknown_and_recovers_independent_alias(self):
        resource = {"id": "R-ROOT", "rev": 1, "kind": "protocol", "goal": "Old provision"}
        prior_digest = digest(resource)
        roots = {
            (alias, "resource", "R-ROOT", 1, "catalog-old"): dict(
                kb=alias, kind="resource", id="R-ROOT", revision=1,
                source_revision="catalog-old", resource_sha256=prior_digest,
            )
            for alias in ("changed", "independent", "unsupported")
        }
        calls = []

        @contextmanager
        def coordinator(*args, **kwargs):
            def call(context, tool, parameters):
                calls.append((tool, dict(parameters)))
                if tool == "list_kbs":
                    return {"aliases": [
                        {"kb": alias, "availability": "available", "revision": "catalog-new",
                         "impact_kinds": [] if alias == "unsupported" else ["resource"]}
                        for alias in ("changed", "independent", "unsupported")
                    ]}
                if tool == "get":
                    return {"kb": parameters["kb"], "source_revision": "catalog-new",
                            "result": dict(resource, goal="Revised provision")}
                if tool == "impact":
                    alias = parameters["kb"]
                    offset = parameters.get("offset", 0)
                    if alias == "changed":
                        return {"kb": alias, "result": {
                            "root": {"kb": alias, "kind": "resource", "id": "R-ROOT", "revision": 1,
                                     "source_revision": "catalog-new"},
                            "dependents": [], "unavailable": [], "total": 2, "total_complete": True,
                            "page": {"offset": offset, "limit": 1,
                                     "snapshot": "snapshot-1" if offset == 0 else "snapshot-2",
                                     "has_more": offset == 0, "next_offset": 1 if offset == 0 else None},
                        }}
                    return {"kb": alias, "result": {
                        "root": {"kb": alias, "kind": "resource", "id": "R-ROOT", "revision": 1,
                                 "source_revision": "catalog-new"},
                        "dependents": [], "unavailable": [], "total": 0, "total_complete": True,
                        "page": {"offset": 0, "limit": 20, "snapshot": "independent-snapshot",
                                 "has_more": False},
                    }}
                raise AssertionError(tool)
            yield call, {}

        with patch("mcp_catalog.coordinator", side_effect=coordinator):
            changes, impacts = operations.stage_kb_impacts(self.store, roots)

        by_alias = {row["kb"]: row for row in changes}
        self.assertEqual(by_alias["changed"]["failure_code"], "impact-traversal-incomplete")
        self.assertTrue(by_alias["changed"]["root_changed"])
        self.assertTrue(by_alias["changed"]["unknown"])
        self.assertEqual(by_alias["independent"]["impact_coverage"], "complete")
        self.assertFalse(by_alias["independent"]["unknown"])
        self.assertEqual(by_alias["unsupported"]["failure_code"], "impact-kind-unavailable")
        self.assertTrue(by_alias["unsupported"]["unknown"])
        self.assertEqual([parameters["kb"] for tool, parameters in calls if tool == "impact"],
                         ["changed", "changed", "independent"])

    def test_stage_inputs_reuse_path_digest_and_follow_recorded_impact(self):
        path = self.project / "shared-evidence.json"
        self.write(path.name, {"value": "before"})
        expected = digest(path.read_bytes())
        dependent_digest = digest(b"dependent artifact")
        downstream_digest = digest(b"downstream artifact")
        self.write(path.name, {"value": "after"})
        route_record = {
            "route": {
                "source_refs": ["dependent"],
                "input_versions": {},
                "stages": [
                    dict(id="dependent", prerequisites=[], required_observations=["dependent"]),
                    dict(id="downstream", prerequisites=[], required_observations=["downstream"]),
                    dict(id="independent", prerequisites=[], required_observations=[]),
                ],
            },
            "evidence": {
                "source": dict(
                    path=path.name,
                    sha256=expected,
                    impact={"result": {"root": {"sha256": expected},
                                       "dependents": [{"sha256": dependent_digest}],
                                       "outcome": "complete"}},
                ),
                "dependent": {"sha256": dependent_digest},
                "chain": dict(
                    impact={"result": {"root": {"sha256": dependent_digest},
                                       "dependents": [{"sha256": downstream_digest}],
                                       "outcome": "complete"}},
                ),
                "downstream": {"sha256": downstream_digest},
            },
            "stage_sources": ["dependent"],
        }
        original = operations.project_file
        reads = []

        def counted(store, name):
            if name == path.name:
                reads.append(name)
            return original(store, name)

        with patch.object(operations, "project_file", side_effect=counted):
            with self.assertRaisesRegex(ValueError, "stage affected by changed evidence"):
                operations.check_stage_inputs(self.store, self.control, route_record,
                                              route_record["route"]["stages"][0])
        self.assertEqual(reads, [path.name])
        with patch.object(operations, "project_file", side_effect=counted):
            with self.assertRaisesRegex(ValueError, "stage affected by changed evidence"):
                operations.check_stage_inputs(self.store, self.control, route_record,
                                              route_record["route"]["stages"][1])
        self.assertEqual(reads, [path.name, path.name])
        reads.clear()
        with patch.object(operations, "project_file", side_effect=counted):
            operations.check_stage_inputs(self.store, self.control, route_record,
                                          route_record["route"]["stages"][2])
        self.assertEqual(reads, [])

    def test_status_extra_input_is_blocked_with_reason(self):
        result = operations.prepare(
            self.store, "status", {"request_id": "status-extra", "input": {"detail": True}}
        )
        self.assertEqual(result["status"], "BLOCKED")
        self.assertIn("accepts no operation input", result["gap"])

    def test_status_without_eligible_entry_point_is_blocked(self):
        with patch.object(capabilities, "resolve", return_value={"status": "UNKNOWN", "selected": None}):
            result = operations.prepare(
                self.store, "status", {"request_id": "status-unavailable", "input": {}}
            )
        self.assertEqual(result["status"], "BLOCKED")
        self.assertIn("no eligible registered read-only entry point", result["gap"])

    def test_mcp_rechecks_prepared_stage_and_legacy_job(self):
        (self.project / "measure.py").write_text(
            'import json\nprint(json.dumps({"result": 2}))\n'
        )
        contract = dict(
            entry="measure.py",
            owner="fixture",
            source="fixture",
            role="mechanical-engineer",
            operation="measure",
            term="measure",
            conditions={},
            checks=["result"],
            cases=[dict(input=self.sample, expected={"result": 2})],
        )
        receipt = registry.stage(self.store, contract)
        registry.activate(self.store, "measure", receipt["revision"], None, "reviewer")
        denied = self.authorize("local", "measure", "deny")
        with patch.object(operations, "evidence", return_value={}):
            self.prepared("measure", "deny", denied)
        self.event(
            "local",
            "disallow",
            "withdraw",
            authorization_event_id=denied["authorization_event_id"],
        )
        independent = self.authorize("local", "measure", "allow")
        with patch.object(operations, "evidence", return_value={}):
            self.prepared("measure", "allow", independent)
        messages = [
            dict(jsonrpc="2.0", id=1, method="initialize"),
            dict(jsonrpc="2.0", method="notifications/initialized"),
            dict(jsonrpc="2.0", id=2, method="tools/list"),
            *[
                dict(
                    jsonrpc="2.0",
                    id=n,
                    method="tools/call",
                    params=dict(name="eng_sk_execute", arguments=dict(request_id=key)),
                )
                for n, key in [(3, "deny"), (4, "allow"), (5, "allow")]
            ],
        ]
        process = subprocess.run(
            [sys.executable, "-B", ROOT / "scripts/eng_sk.py", "mcp"],
            cwd=self.project,
            text=True,
            capture_output=True,
            check=True,
            input="".join(json.dumps(value) + "\n" for value in messages),
        )
        replies = {
            row["id"]: row for row in map(json.loads, process.stdout.splitlines())
        }
        self.assertNotIn(
            "eng_sk_decide", [t["name"] for t in replies[2]["result"]["tools"]]
        )
        self.assertIn("withdrawn", replies[3]["error"]["message"])
        allowed = replies[4]["result"]["structuredContent"]
        self.assertEqual(allowed["status"], "VERIFIED")
        self.assertEqual(
            allowed["output_digest"],
            replies[5]["result"]["structuredContent"]["output_digest"],
        )

    def test_conflict_record_is_idempotent_and_decisions_require_current_fingerprint(self):
        comparison = dict(conflict=True, fingerprint="a" * 64,
                          alternatives=[dict(outcome_digest="b" * 64,
                                             sources=[dict(id="receipt-a", digest="c" * 64)]),
                                        dict(outcome_digest="d" * 64,
                                             sources=[dict(id="receipt-b", digest="e" * 64)])],
                          differing_fields=["result.position"])
        job = dict(request_id="conflicted", operation="measure",
                   conditions=dict(object="layout", purpose="fit", input_revision="R1"))
        first = operations.record_conflict(self.store, comparison, job=job, field="position", units="mm")
        again = operations.record_conflict(self.store, comparison, job=job, field="position", units="mm")
        self.assertEqual(first["id"], again["id"])
        event = dict(event_id="conflict-choice-1", action="select", conflict_id=first["id"],
                     comparison_fingerprint="a" * 64, previous_decision_id=None,
                     selection="b" * 64)
        selected = operations.record_conflict_decision(self.store, event)
        self.assertEqual(selected["record"]["selection"], "b" * 64)
        with self.assertRaisesRegex(ValueError, "prior decision revision changed"):
            operations.record_conflict_decision(self.store,
                dict(event, event_id="conflict-choice-stale", selection="receipt-b"))
        with self.assertRaisesRegex(ValueError, "comparison changed"):
            operations.record_conflict_decision(self.store,
                dict(event, event_id="conflict-choice-old", comparison_fingerprint="f" * 64))

    def test_scoped_preferences_and_goal_record_preserve_item_exception(self):
        goal = dict(goal_id="layout-goal", project=self.store.key,
                    route_revision="route-1", artifact_revision="artifact-1",
                    targets=[dict(id="entrance")],
                    completion_criterion="entrance matches the project drawing",
                    completion_checks=[dict(id="drawing-check")],
                    permitted_operations=["measure"], request_refs=[dict(
                        request_id="entrance-job", path="requests/entrance.json", operation="measure",
                        input_digest=digest(self.sample),
                        request_digest=digest(dict(request_id="entrance-job", input=self.sample)),
                        stage_id="entrance")],
                    exceptions=[dict(object_id="entrance", field="position", preference="ask")],
                    owner_instruction_ref="operator:layout-request", preference="to_goal")
        saved = operations.record_conflict_decision(
            self.store, dict(event_id="goal-start", action="goal", goal=goal,
                             owner_instruction_ref="operator:layout-request"))
        self.assertEqual(saved["record"]["goal"]["preference"], "to_goal")
        state = self.store.snapshot()
        self.assertEqual(state["decision_goals"]["layout-goal"]["status"], "ACTIVE")
        operations.record_conflict_decision(self.store, dict(
            event_id="goal-item-exception", action="preference", preference="ask",
            scope=dict(goal_id="layout-goal", object_id="entrance", field="position")))
        state = self.store.snapshot()
        selected = operations.decision_preference(
            self.store, state, goal_id="layout-goal", object_id="entrance", field="position")
        self.assertEqual(selected["preference"], "ask")
        self.assertIsNone(operations.decision_preference(
            self.store, state, goal_id="layout-goal", object_id="other", field="position"))

    def test_goal_exception_matches_partial_scope_and_preserves_preference(self):
        goal = dict(goal_id="partial-goal", project=self.store.key,
                    route_revision="route-1", artifact_revision="artifact-1",
                    targets=[dict(id="entrance")], completion_criterion="checked entrance",
                    completion_checks=[dict(id="drawing-check")], permitted_operations=["measure"],
                    request_refs=[dict(request_id="entrance-job", path="requests/entrance.json",
                                       operation="measure", input_digest=digest(self.sample),
                                       request_digest=digest(dict(request_id="entrance-job", input=self.sample)))],
                    exceptions=[dict(stage_id="entrance", preference="draft")],
                    owner_instruction_ref="operator:layout-request", preference="to_goal")
        operations.record_goal(self.store, goal)
        result = operations.decision_goal_eligibility(
            self.store, self.store.snapshot(), "partial-goal", stage_id="entrance")
        self.assertTrue(result["eligible"])
        self.assertEqual(result["preference"], "draft")
        unrelated = operations.decision_goal_eligibility(
            self.store, self.store.snapshot(), "partial-goal", stage_id="other")
        self.assertEqual(unrelated["preference"], "to_goal")

    def test_goal_continuation_prepares_only_exact_referenced_local_request(self):
        request = dict(request_id="later-job", operation="measure", input=self.sample)
        path = self.project / "requests" / "later.json"
        path.parent.mkdir()
        path.write_text(json.dumps(request), encoding="utf-8")
        first_digest = digest(self.sample)
        with self.store.transaction() as state:
            state["jobs"]["first-job"] = dict(request_id="first-job", operation="measure",
                                                input_digest=first_digest, status="PENDING",
                                                request=dict(request_id="first-job", input=self.sample))
        goal = dict(goal_id="continue-goal", project=self.store.key,
                    route_revision="route-1", artifact_revision="artifact-1",
                    targets=[dict(id="entrance")], completion_criterion="checked entrance",
                    completion_checks=[dict(id="check-1", request_id="later-job")],
                    permitted_operations=["measure"],
                    request_refs=[dict(request_id="first-job", path="requests/first.json",
                                       operation="measure", input_digest=first_digest,
                                       request_digest=digest(dict(request_id="first-job", input=self.sample))),
                                  dict(request_id="later-job", path="requests/later.json",
                                       operation="measure", input_digest=first_digest,
                                       request_digest=digest(dict(request_id="later-job", input=self.sample)))],
                    exceptions=[], owner_instruction_ref="operator:layout-request", preference="to_goal")
        operations.record_goal(self.store, goal)
        with patch.object(operations, "prepare", return_value=dict(
                request_id="later-job", operation="measure", input_digest=first_digest,
                request={"request_id": "later-job", "input": self.sample},
                status="PENDING")) as prepare, patch.object(operations, "run", return_value=dict(
                    request_id="later-job", status="VERIFIED", checks=[dict(id="check-1", status="PASS")])) as run:
                    result = operations.continue_goal(self.store, "first-job")
        prepare.assert_called_once_with(self.store, "measure",
                                        {"request_id": "later-job", "input": self.sample})
        self.assertEqual(run.call_count, 2)
        self.assertEqual(result["status"], "PENDING")
        self.assertEqual(result["goal_summary"]["status"], "partial")
        self.assertEqual(result["goal_summary"]["completion_checks"][0]["status"], "PENDING")

    def test_project_rule_revision_and_equal_priority_resolution(self):
        rule = dict(project=self.store.key, domain="layout", operation="measure",
                    field="position", purpose="fit", conditions=dict(material="wood"),
                    exclusions=[], source_priority=["drawing"], continuation_limit="to_goal",
                    rationale="matches the controlled drawing", owner="fixture owner",
                    revision=1, expiry=9999999999)
        operations.record_conflict_decision(self.store, dict(event_id="rule-1", action="rule_approve", rule=rule))
        resolved = policy.resolve_decision_rule(self.store.snapshot(), project=self.store.key,
            domain="layout", operation="measure", field="position", purpose="fit",
            conditions=dict(material="wood", revision="A"), now=1)
        self.assertEqual(resolved["rule"]["revision"], 1)
        self.assertIsNone(policy.resolve_decision_rule(self.store.snapshot(), project=self.store.key,
            domain="layout", operation="measure", field="position", purpose="fit",
            conditions=dict(material="steel"), now=1)["rule"])
        same = dict(rule, revision=1, rationale="second source at same authority")
        operations.record_conflict_decision(self.store, dict(event_id="rule-2", action="rule_approve", rule=same))
        unresolved = policy.resolve_decision_rule(self.store.snapshot(), project=self.store.key,
            domain="layout", operation="measure", field="position", purpose="fit",
            conditions=dict(material="wood"), now=1)
        self.assertIsNone(unresolved["rule"])
        self.assertIn("multiple current rules", unresolved["reason"])
