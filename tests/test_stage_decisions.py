"""Offline qualification of the decision journal and effect boundary."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from harness import capabilities, dispatch, operations, procedure, registry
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
        with self.store.transaction() as state:
            self.assertNotIn(digest(self.ref("model")), state["stage_results"])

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
                        return {"aliases": [{"kb": "fixture", "revision": "catalog-new",
                                             "tools": ["impact"], "impact_kinds": ["resource"]}]}
                    if tool == "get":
                        return {"kb": "fixture", "source_revision": "catalog-new",
                                "result": exact_resource}
                    if tool == "impact":
                        return {"kb": "fixture", "result": {
                            "root": {"kb": "fixture", "kind": "resource", "id": "R-ROOT", "revision": 1},
                            "dependents": dependents, "outcome": "complete",
                            "page": {"offset": 0, "has_more": False},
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
