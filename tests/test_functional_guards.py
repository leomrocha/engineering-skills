"""Source qualification for execution scope and result reuse."""

import io
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from harness import action_mcp, cli, interface, operations, planning, registry
from harness import state as state_module
from harness.state import digest, encode
import test_stage_decisions as stage_fixtures
from test_planning import pump


class GuardTests(unittest.TestCase):
    def setUp(self):
        fixture = stage_fixtures.StageDecisions()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.fixture = fixture
        self.store = fixture.store
        self.project = fixture.project
        self.conditions = dict(object="fixture", purpose="conversion", stage="output", input_revision="R1")
        self.install_helper("fixture-conversion", self.conditions, {"value": 2})
        self.install_helper("measure", self.conditions, fixture.sample, governed=True)
        evidence = patch.object(operations, "evidence", return_value={})
        evidence.start()
        self.addCleanup(evidence.stop)

    def invoke(self, action, data=None, **args):
        with patch("sys.stdin", io.StringIO(json.dumps(data))):
            return cli.invoke(self.store, SimpleNamespace(action=action, **args))

    def install_helper(self, operation, conditions, inputs, governed=False, **requirements):
        entry = self.project / f"{operation}.py"
        entry.write_text(
            'import json\nprint(json.dumps({"result": 2}))\n',
            encoding="utf-8",
        )
        contract = dict(entry=entry.name, owner="fixture", source="fixture",
                        role="mechanical-engineer", operation=operation, term="fixture check",
                        conditions=conditions, checks=["result"],
                        cases=[dict(input=inputs, expected={"result": 2})], **requirements)
        if governed:
            contract["require_stage"] = True
        staged = registry.stage(self.store, contract)
        registry.activate(self.store, operation, staged["revision"], None, "reviewer")

    def conversion(self, request_id, **changes):
        request = dict(request_id=request_id, input={"value": 2}, conditions=self.conditions)
        return self.invoke("prepare", dict(request, **changes), operation="fixture-conversion")

    def run_job(self, request_id, action="resume"):
        return self.invoke(action, request_id=request_id)

    def authorize_measure(self, ident, target, previous=None, output_digest=None, inputs=None):
        key = f"auth-{ident}"
        self.fixture.event(
            "local", key, "authorize", operation="measure", request_id=ident,
            input_digest=digest(self.fixture.sample if inputs is None else inputs), effects=[],
            write=dict(path=target, previous_digest=previous, output_digest=output_digest),
        )
        return self.fixture.ref("local", key)

    def governed(self, ident, ref, path, **changes):
        request = dict(request_id=ident, input=self.fixture.sample, stage_ref=ref,
                       output_path=path, conditions=self.conditions)
        return self.invoke("prepare", dict(request, **changes), operation="measure")

    def prepare_write(self, ident, path, previous=None, inputs=None):
        ref = self.authorize_measure(ident, path, previous, inputs=inputs)
        fields = {"previous_digest": previous}
        if inputs is not None:
            fields["input"] = inputs
        return self.governed(ident, ref, path, **fields)

    def mcp(self, tool, request_id, **arguments):
        messages = [
            dict(jsonrpc="2.0", id=1, method="initialize"),
            dict(jsonrpc="2.0", method="notifications/initialized"),
            dict(jsonrpc="2.0", id=2, method="tools/call",
                 params=dict(name=tool, arguments=dict(arguments, request_id=request_id))),
        ]
        lines = "".join(json.dumps(message) + "\n" for message in messages)
        output = io.StringIO()
        with patch("sys.stdin", io.StringIO(lines)), patch("sys.stdout", output):
            action_mcp.serve(self.store)
        return json.loads(output.getvalue().splitlines()[-1])

    def test_public_controls_bind_current_stage_without_granting_authority(self):
        fixture = stage_fixtures.StageDecisions()
        self.addCleanup(fixture.doCleanups)
        with patch.object(fixture, "cli"):
            fixture.setUp()
        journal = fixture.store.base / "state.json"
        initial = journal.read_bytes() if journal.exists() else None
        self.assertFalse(fixture.store.snapshot()["decision_events"])
        with patch("sys.stdin", io.StringIO(json.dumps(fixture.request))):
            proposal = cli.invoke(fixture.store, SimpleNamespace(action="plan", case=None))
        self.assertEqual(journal.read_bytes() if journal.exists() else None, initial)
        self.assertEqual(proposal["control"]["reason"], "A planning proposal does not authorize execution.")
        self.assertEqual(proposal["control"]["scope"], [{
            "route_id": "decision-route", "scope": fixture.scope,
            "stages": ["layout", "entrance", "fixing", "model", "local", "end"],
        }])
        with self.subTest(state="proposed"):
            self.assertEqual(proposal["control"].get("command"), "eng_sk decide")

        fixture.cli("decide", fixture.choice)
        event_id = fixture.choice["event_id"]
        before = journal.read_bytes()
        chosen = fixture.cli("status", None, event_id, "--detail", "task")
        self.assertEqual(chosen["scope"], fixture.scope)
        self.assertEqual(chosen["disposition"], "choose")
        self.assertEqual(chosen["stages"], [
            {"stage_id": stage, "scope": fixture.scope, "stopped": False}
            for stage in ("layout", "entrance", "fixing", "model", "local", "end")
        ])
        self.assertEqual(journal.read_bytes(), before)
        with self.subTest(state="chosen"):
            self.assertEqual(chosen["control"].get("command"), "eng_sk decide")

        ref = fixture.authorize("local", "measure", "control-job")
        auth = ref["authorization_event_id"]
        before = journal.read_bytes()
        authorized = fixture.cli("status", None, auth, "--detail", "task")
        self.assertEqual(authorized["scope"], fixture.scope)
        self.assertEqual(authorized["stages"], [
            {"stage_id": "local", "scope": fixture.scope, "stopped": False},
        ])
        self.assertEqual(authorized["disposition"], "authorize")
        self.assertIn("prepared job unavailable", fixture.cli("status", None, auth, code=2)["reason"])
        self.assertEqual(journal.read_bytes(), before)
        with self.subTest(state="authorized"):
            self.assertEqual(authorized["control"].get("command"), "eng_sk prepare")
        with self.assertRaisesRegex(ValueError, "different decision operator or session"):
            operations.job_action(stage_fixtures.Store(fixture.project, session="other"),
                                  "status", auth, detail="task")

        fixture.event("local", "withdraw-control", "withdraw", authorization_event_id=auth)
        before = journal.read_bytes()
        withdrawn = fixture.cli("status", None, auth, "--detail", "task")
        self.assertEqual(withdrawn["scope"], fixture.scope)
        self.assertEqual(journal.read_bytes(), before)
        with self.subTest(state="withdrawn"):
            self.assertEqual(withdrawn["control"].get("command"), "eng_sk decide")

        ref = self.fixture.authorize("local", "measure", "control-job")
        job = self.governed("control-job", ref, "control-job.json")
        self.assertEqual(job["status"], "PENDING")
        options = dict(request_id="control-job", detail="task", since=None, reference=None)
        before = self.store.base.joinpath("state.json").read_bytes()
        existing = self.invoke("status", **dict(options, request_id=ref["authorization_event_id"]))
        self.assertEqual(existing["control"]["command"], "eng_sk status control-job --detail task")
        self.assertEqual(existing["scope"], self.fixture.scope)
        raw = self.invoke("status", **dict(options, detail=None))
        prepared = self.invoke("status", **options)
        self.assertEqual(prepared["control"]["command"], "eng_sk cancel control-job")
        self.assertEqual(raw["status"], "PENDING")
        self.assertNotIn("control", raw)
        self.assertEqual(self.store.base.joinpath("state.json").read_bytes(), before)
        self.fixture.event("local", "stop-control", "stop")
        before = self.store.base.joinpath("state.json").read_bytes()
        stopped = self.invoke("status", **options)
        self.assertEqual(stopped["control"]["command"], "eng_sk decide")
        self.assertEqual(stopped["control"]["affected_input"], "local")
        self.assertEqual(self.store.base.joinpath("state.json").read_bytes(), before)

    def test_unavailable_and_conflicting_plans_offer_no_choice_command(self):
        absent = pump()
        for route in absent["routes"]:
            route["stages"][0]["prerequisites"] = ["missing-stage"]
        conflict = pump()
        conflict["routes"][0]["input_versions"] = {"drawing": "A"}
        conflict["routes"][1]["input_versions"] = {"drawing": "B"}
        conflict["edit"] = dict(route_id="section", previous_revision=1, merge=["solid"])
        before = self.store.snapshot()
        unavailable = self.invoke("plan", absent, case=None)
        self.assertEqual(unavailable["alternatives"], [])
        self.assertTrue(unavailable["unavailable"])
        self.assertNotIn("command", unavailable["control"])
        disputed = self.invoke("plan", conflict, case=None)
        self.assertIn("incompatible revision for drawing", disputed["revision_conflict"])
        self.assertTrue(disputed["alternatives"])
        self.assertNotIn("command", disputed["control"])
        self.assertEqual(self.store.snapshot(), before)

    def test_exact_write_permission_and_stopped_queue(self):
        target = self.project / "guarded.json"
        target.write_bytes(b'{"before": true}')
        previous = digest(target.read_bytes())
        ref = self.authorize_measure("guarded", target.name, previous)
        with self.assertRaisesRegex(ValueError, "authorized target"):
            self.governed("guarded", ref, "wrong.json", previous_digest=previous)
        with self.assertRaisesRegex(ValueError, "previous digest"):
            self.governed("guarded", ref, target.name)
        with self.assertRaisesRegex(ValueError, "authorization"):
            self.governed("another-item", ref, target.name, previous_digest=previous)
        job = self.governed("guarded", ref, target.name, previous_digest=previous)
        self.assertEqual(job["status"], "PENDING")
        options = dict(request_id="guarded", detail="task", since=None, reference=None)
        before = (self.store.base / "state.json").read_bytes()
        self.assertEqual(self.invoke("status", **options)["control"]["command"], "eng_sk cancel guarded")
        self.assertEqual((self.store.base / "state.json").read_bytes(), before)
        self.fixture.event("local", "stop-queued", "stop")
        stopped = self.invoke("status", **options)
        self.assertEqual(stopped["control"]["command"], "eng_sk decide")
        denied_reason = "stop|execution authorization|cancellation requested"
        with (patch.object(registry, "invoke") as worker,
              patch.object(operations, "publish_candidate") as publish):
            for action in ("execute", "resume"):
                with self.subTest(action=action):
                    with self.assertRaisesRegex(ValueError, denied_reason):
                        if action == "execute":
                            self.invoke("execute", job["request"], operation="measure")
                        else:
                            self.run_job("guarded", action)
                    denied = self.mcp(f"eng_sk_{action}", "guarded")
                    self.assertRegex(denied["error"]["message"], denied_reason)
            worker.assert_not_called()
            publish.assert_not_called()
        self.assertEqual(digest(target.read_bytes()), previous)
        self.assertFalse((self.project / "wrong.json").exists())
        self.assertEqual(self.conversion("independent")["status"], "PENDING")
        self.assertEqual(self.run_job("independent")["status"], "VERIFIED")

    def test_withdrawn_queued_write_requires_new_narrow_choice_and_authorization(self):
        target = self.project / "narrow.json"
        before = b'{"previous": true}'
        target.write_bytes(before)
        previous = digest(before)
        self.assertEqual(self.prepare_write("wide", target.name, previous)["status"], "PENDING")
        self.fixture.event("local", "withdraw-wide", "withdraw", authorization_event_id="auth-wide")

        route = self.fixture.request["routes"][0]
        route.update(revision=2, scope="narrow fixture scope")
        self.fixture.write(self.fixture.case_path, self.fixture.request)
        plan = self.invoke("plan", self.fixture.request, case=None)
        choice = dict(self.fixture.choice, event_id="narrow-choice", route_revision=2,
                      scope=route["scope"], plan_digest=plan["digest"],
                      route_digest=plan["alternatives"][0]["digest"])
        for field, value in (("plan_digest", "changed"), ("route_digest", "changed"),
                             ("route_id", "other-route"), ("scope", "wider scope"),
                             ("artifact_revision", "R2"), ("route_revision", 3)):
            with self.subTest(choice_field=field), self.assertRaises(ValueError):
                self.invoke("decide", dict(choice, **{field: value}))
        self.invoke("decide", choice)
        self.fixture.route_revision = 2
        self.fixture.scope = route["scope"]
        with (patch.object(registry, "invoke") as worker,
              patch.object(operations, "publish_candidate") as publish):
            with self.assertRaisesRegex(ValueError, "authorization|revision|supersed"):
                self.run_job("wide")
            with self.assertRaisesRegex(ValueError, "complete stage_ref|authorization"):
                self.governed("narrow", self.fixture.ref("local"), target.name, previous_digest=previous)
            worker.assert_not_called()
            publish.assert_not_called()
        self.assertEqual(target.read_bytes(), before)
        self.assertEqual(self.prepare_write("narrow", target.name, previous)["status"], "PENDING")
        self.assertEqual(self.run_job("narrow")["status"], "VERIFIED")
        self.assertEqual(self.conversion("separate")["status"], "PENDING")
        self.assertEqual(self.run_job("separate")["status"], "VERIFIED")

    def test_governed_write_without_output_authority_cannot_dispatch(self):
        approvals = self.store.snapshot()["decision_events"]
        prompt = {"hook_event_name": "UserPromptSubmit",
                  "prompt": "Authorize the measure operation to write unbound.json.", "inspection": True}
        with patch.object(operations.local_models, "classify", return_value=None):
            self.invoke("hook", prompt)
        with self.assertRaisesRegex(ValueError, "no form for this interface"):
            interface.call(self.store, "decide", {"disposition": "authorize"}, side="action_service")
        self.assertEqual(self.store.snapshot()["decision_events"], approvals)
        ref = self.fixture.authorize("local", "measure", "unbound")
        self.assertEqual(self.governed("unbound", ref, "unbound.json")["status"], "PENDING")
        with patch.object(registry, "invoke") as worker:
            with self.assertRaisesRegex(ValueError, "explicit authorization"):
                self.run_job("unbound")
            worker.assert_not_called()
        self.assertFalse((self.project / "unbound.json").exists())
        self.assertEqual(self.prepare_write("bound", "bound.json")["status"], "PENDING")
        self.assertEqual(self.run_job("bound")["status"], "VERIFIED")

    def test_read_only_plan_recall_and_hook_preserve_queued_write(self):
        target = self.project / "read-only.json"
        target.write_bytes(b'{"previous":true}')
        self.assertEqual(self.prepare_write("queued-read", target.name, digest(target.read_bytes()))["status"],
                         "PENDING")
        journal = self.store.base / "state.json"
        before = journal.read_bytes(), target.read_bytes()
        approvals = self.store.snapshot()["decision_events"]
        with (patch.object(registry, "invoke") as worker,
              patch.object(operations, "publish_candidate") as publish):
            search = interface.call(self.store, "procedure.find", {"goal": "fixture check"},
                                    side="action_service")
            self.assertIn("candidates", search)
            proposal = self.invoke("plan", self.fixture.request, case=None)
            self.assertTrue(proposal["alternatives"])
            reply = self.invoke("hook", {"hook_event_name": "UserPromptSubmit",
                                         "prompt": "Please search the project archive",
                                         "host_capabilities": {"context_bytes": 8192, "references": 8}})
            self.assertTrue(reply)
            recall = self.invoke("recall", text="queued-read")
            self.assertIn("queued-read", json.dumps(recall))
            status = self.invoke("status", request_id="queued-read", detail="task", since=None, reference=None)
            self.assertEqual(status["control"]["command"], "eng_sk cancel queued-read")
            worker.assert_not_called()
            publish.assert_not_called()
        self.assertEqual((journal.read_bytes(), target.read_bytes()), before)
        self.assertEqual(self.store.snapshot()["decision_events"], approvals)

    def test_queued_identity_and_forced_recheck_reject_foreign_receipts(self):
        self.prepare_write("bound-pins", "bound-pins.json")
        original = self.store.snapshot()["jobs"]["bound-pins"]
        for field in ("project", "actor", "session"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "different project, operator or session"):
                operations.check_identity(self.store, dict(original, **{field: "foreign"}))
        for field in ("input", "conditions", "stage_ref", "output_path"):
            changed = dict(original["request"], **{field: "changed"})
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "prepared request identity"):
                operations.check_identity(self.store, dict(original, request=changed))
        for field in ("route_id", "route_revision", "stage_id", "artifact_revision", "authorization_event_id"):
            ref = original["request"]["stage_ref"]
            self.assertIn(field, ref)
            changed = dict(original["request"], stage_ref=dict(ref, **{field: "changed"}))
            with self.subTest(stage_pin=field), self.assertRaisesRegex(ValueError, "prepared request identity"):
                operations.check_identity(self.store, dict(original, request=changed))
        self.assertEqual(self.run_job("bound-pins")["status"], "VERIFIED")
        with patch.object(registry, "invoke") as worker:
            for prior in ("absent", "bound-pins"):
                with self.subTest(previous=prior), self.assertRaisesRegex(ValueError, "requires a completed receipt"):
                    self.conversion("forced", recheck={"reason": "force another effect", "previous_request_id": prior})
            worker.assert_not_called()
        self.assertNotIn("forced", self.store.snapshot()["jobs"])

    def test_stop_after_dispatch_quarantines_output_and_preserves_previous_target(self):
        target = self.project / "stop-publication.json"
        before = b'{"previous":true}'
        target.write_bytes(before)
        self.prepare_write("late-stop", target.name, digest(before))

        def stop_after_dispatch(*_args):
            self.fixture.event("local", "stop-publication", "stop")
            return {"result": 2}

        with (patch.object(registry, "invoke", side_effect=stop_after_dispatch) as worker,
              patch.object(operations, "publish_candidate") as publish):
            reply = self.run_job("late-stop")
            worker.assert_called_once()
            publish.assert_not_called()
        self.assertEqual(reply["status"], "QUARANTINED")
        self.assertEqual(target.read_bytes(), before)
        stored = self.store.snapshot()["jobs"]["late-stop"]
        self.assertEqual(stored["status"], "QUARANTINED")
        self.conversion("after-stop")
        self.assertEqual(self.run_job("after-stop")["status"], "VERIFIED")
        self.assertEqual(stored["gap"], "stage stopped")

    def test_withdrawal_and_supersession_after_dispatch_preserve_previous_target(self):
        for action in ("withdraw", "authorize"):
            with self.subTest(disposition=action):
                ident = "late-" + action
                target = self.project / (ident + ".json")
                before = b'{"previous":true}'
                target.write_bytes(before)
                self.prepare_write(ident, target.name, digest(before))

                def change_authority_after_dispatch(*_args):
                    if action == "withdraw":
                        self.fixture.event("local", "withdraw-publication", action,
                                           authorization_event_id="auth-" + ident)
                    else:
                        self.fixture.event("local", "supersede-publication", action,
                                           operation="measure", request_id=ident,
                                           input_digest=digest(self.fixture.sample), effects=[],
                                           write=dict(path=target.name, previous_digest=digest(before),
                                                      output_digest=None))
                    return {"result": 2}

                with (patch.object(registry, "invoke", side_effect=change_authority_after_dispatch) as worker,
                      patch.object(operations, "publish_candidate") as publish):
                    reply = self.run_job(ident)
                    worker.assert_called_once()
                    publish.assert_not_called()
                self.assertEqual(reply["status"], "QUARANTINED")
                self.assertEqual(target.read_bytes(), before)
                self.assertEqual(reply["gap"], "execution authorization unavailable or withdrawn")

    def test_wrong_output_digest_and_indirect_path_are_blocked(self):
        real = self.project / "actual.json"
        real.write_bytes(b'{"keep": 1}')
        alias = self.project / "alias.json"
        ref = self.authorize_measure("alias-write", alias.name)
        self.assertEqual(self.governed("alias-write", ref, alias.name)["status"], "PENDING")
        alias.symlink_to(real.name)
        with self.assertRaisesRegex(ValueError, "a link leads to another file"):
            self.authorize_measure("indirect", alias.name, digest(real.read_bytes()))
        with patch.object(registry, "invoke") as worker:
            with self.assertRaisesRegex(ValueError, "a link leads to another file"):
                self.run_job("alias-write")
            worker.assert_not_called()
        ref = self.authorize_measure("wrong-digest", real.name, digest(real.read_bytes()), "1" * 64)
        self.assertEqual(self.governed("wrong-digest", ref, real.name,
                                      previous_digest=digest(real.read_bytes()))["status"], "PENDING")
        result = self.run_job("wrong-digest")
        self.assertEqual(result["status"], "QUARANTINED")
        self.assertIn("authorized digest", result["gap"])
        self.assertEqual(real.read_bytes(), b'{"keep": 1}')
        self.assertEqual(self.store.snapshot()["jobs"]["wrong-digest"]["status"], "QUARANTINED")

    def test_effect_readback_requires_actual_target_digest_and_expected_value(self):
        target = self.project / "readback.json"
        target.write_bytes(b'{"observed":true}')
        pin = digest(target.read_bytes())
        expected = dict(target=target.name, artifact_revision="R1", checks={"sha256": pin, "inserted": True})
        observed = dict(target=target.name, artifact_revision="R1", evidence="fixture:readback",
                        values={"sha256": pin, "inserted": True})
        self.assertEqual(operations.check_effect(expected, observed)["status"], "VERIFIED")
        for field, readback, status in (
            ("target", dict(observed, target="other.json"), "UNKNOWN"),
            ("sha256", dict(observed, values=dict(observed["values"], sha256="0" * 64)), "NO_EFFECT"),
            ("inserted", dict(observed, values=dict(observed["values"], inserted=False)), "NO_EFFECT"),
        ):
            with self.subTest(field=field):
                result = operations.check_effect(expected, readback)
                self.assertEqual((result["status"], result["field"]), (status, field))
                self.assertEqual(digest(target.read_bytes()), pin)

    def test_cancel_keeps_independent_stage_available(self):
        self.prepare_write("cancelled", "cancelled.json")
        self.assertEqual(self.mcp("eng_sk_cancel", "cancelled")["result"]["structuredContent"]["status"],
                         "CANCELLED")
        with patch.object(registry, "invoke") as worker:
            self.assertIn("error", self.mcp("eng_sk_resume", "cancelled"))
            worker.assert_not_called()
        self.assertFalse((self.project / "cancelled.json").exists())
        self.prepare_write("independent", "independent.json")
        self.assertEqual(self.mcp("eng_sk_execute", "independent")["result"]["structuredContent"]["status"],
                         "VERIFIED")

    def test_comparison_objection_requires_current_designated_reviewer_and_evidence(self):
        comparison = dict(object="fixture", paired_revision="A/B", feature="bore", datum="centerline")
        evidence = dict(id="comparison-evidence", revision="R1")
        item = dict(self.fixture.ref("layout"), id="architect-objection", role="architect",
                    actor="Foreign reviewer", disposition="object", scope=self.fixture.scope,
                    comparison=comparison, evidence_pin=evidence)
        self.fixture.write("architect.json", item)
        fields = dict(role="architect", review_record_id=item["id"],
                      comparison=comparison, evidence_pin=evidence)
        with self.assertRaisesRegex(ValueError, "review record is not current"):
            self.fixture.event("layout", "foreign-objection", "object", **fields)
        item["actor"] = self.fixture.control["reviewer_records"]["architect"]["actor"]
        self.fixture.write("architect.json", item)
        with self.assertRaisesRegex(ValueError, "comparison or evidence pin differs"):
            self.fixture.event("layout", "bad-pin", "object",
                               **dict(fields, evidence_pin=dict(evidence, revision="R2")))
        self.fixture.event("layout", "current-objection", "object", **fields)
        observed = self.store.snapshot()["decision_events"]["current-objection"]["record"]
        self.assertEqual(observed["comparison"], comparison)
        self.assertEqual(observed["evidence_pin"], evidence)
        self.assertEqual(self.prepare_write("independent", "independent.json")["status"], "PENDING")
        self.assertEqual(self.run_job("independent")["status"], "VERIFIED")

    def test_same_id_execute_revalidates_evidence_for_original_and_alias(self):
        self.install_helper("fixture-evidence", self.conditions, {"value": 2}, require_search=True)
        request = dict(request_id="first", input={"value": 2}, conditions=self.conditions)
        alias = dict(request, request_id="alias")

        def evidence(revision="rev-1", *, source="fixture", record_id="pin"):
            return dict(lookup={"sources": [source]},
                        search=dict(outcome="complete", matches=[{"id": record_id}],
                                    sources=[dict(kb=source, revision=revision)]))

        with patch.object(operations, "evidence", return_value=evidence("rev-1")):
            self.assertEqual(self.invoke("execute", request, operation="fixture-evidence")["status"], "VERIFIED")
            self.assertEqual(self.invoke("execute", alias, operation="fixture-evidence")["reuse"]["id"], "first")
        for field, changed in (("revision", evidence("rev-2")), ("alias", evidence(source="another")),
                               ("record", evidence(record_id="other-pin"))):
            with (self.subTest(pin=field), patch.object(operations, "evidence", return_value=changed) as reader,
                  patch.object(registry, "invoke") as worker):
                for previous in (request, alias):
                    with self.assertRaisesRegex(ValueError, "required knowledge changed"):
                        self.invoke("execute", previous, operation="fixture-evidence")
                self.assertGreaterEqual(reader.call_count, 2)
                worker.assert_not_called()
        with patch.object(operations, "evidence", return_value=evidence("rev-1")):
            self.assertEqual(self.invoke("execute", alias, operation="fixture-evidence")["status"], "VERIFIED")

    def test_task_impact_observes_changed_version_file(self):
        ref = self.fixture.authorize("local", "measure", "measure-version")
        request = dict(request_id="measure-version", input=self.fixture.sample,
                       stage_ref=ref, conditions=self.conditions)
        self.assertEqual(self.invoke("prepare", request, operation="measure")["status"], "PENDING")

        def impact():
            view = self.invoke("status", request_id="measure-version", detail="task", since=None, reference=None)
            return {row["stage"]: row["status"] for row in view["impact"]}

        self.assertEqual(impact(), {})
        self.fixture.write("versions.json", dict(self.fixture.versions, fixing="B"))
        observed = impact()
        self.assertEqual(observed, {"fixing": "REOPEN", "local": "REOPEN", "end": "REOPEN"})
        self.fixture.write("versions.json", self.fixture.versions)
        self.assertEqual(impact(), {})
        self.assertEqual(self.run_job("measure-version")["status"], "VERIFIED")

    def test_prepare_fills_only_missing_conditions_from_current_stage_pins(self):
        self.assertEqual(self.conversion("ordinary-context-check")["status"], "PENDING")
        base_conditions = dict(self.conditions, occurrence="instrument-1")
        expanded = dict(base_conditions, function="measure pressure", range="0 to 10 kPa")
        entry = self.project / "measure.py"
        entry.write_text('import json\nprint(json.dumps({"result": 2}))\n', encoding="utf-8")
        contract = dict(entry=entry.name, owner="fixture", source="fixture", role="mechanical-engineer",
                        operation="measure", term="fixture check", conditions=expanded, checks=["result"],
                        cases=[dict(input=self.fixture.sample, expected={"result": 2})], require_stage=True)
        prior = self.store.snapshot()["active"]["measure"]
        staged = registry.stage(self.store, contract)
        registry.activate(self.store, "measure", staged["revision"], prior, "reviewer")
        request_id = "context-prepare"
        ref = self.authorize_measure(request_id, "context-prepare.json")
        route_key = digest([ref["route_id"], ref["route_revision"]])
        with self.store.transaction() as state:
            record = state["decision_routes"][route_key]
            route = record["route"]
            record["evidence"]["function-pin"] = dict(
                id="function-pin", revision="F1", applicable=True,
                artifact_revision=route["artifact_revision"], scope=route["scope"],
                purpose=route["purpose"], conditions={"function": "measure pressure",
                                                       "range": "0 to 10 kPa"},
                source_refs=["function-pin"],
            )
            route["source_refs"] = sorted(set(route.get("source_refs", [])) | {"function-pin"})
        prepared = self.invoke("prepare", dict(request_id=request_id, input=self.fixture.sample,
                            stage_ref=ref, output_path="context-prepare.json",
                            conditions=base_conditions), operation="measure")
        self.assertEqual(prepared["status"], "PENDING")
        self.assertEqual(prepared["request"]["conditions"], base_conditions)
        self.assertEqual(prepared["functional_context"]["conditions"]["function"], "measure pressure")
        self.assertEqual(prepared["functional_context"]["missing"], [])

        changed = dict(base_conditions, function="isolate flow")
        changed_id = "context-changed-function"
        changed_ref = self.authorize_measure(changed_id, "context-changed.json")
        with self.assertRaisesRegex(ValueError, "conflicting functional evidence"):
            self.invoke("prepare", dict(request_id=changed_id, input=self.fixture.sample,
                                 stage_ref=changed_ref, output_path="context-changed.json",
                                 conditions=changed), operation="measure")

        missing_record_id = "context-missing-range"
        missing_ref = self.authorize_measure(missing_record_id, "context-missing.json")
        with self.store.transaction() as state:
            record = state["decision_routes"][route_key]
            record["evidence"]["function-pin"]["conditions"].pop("range")
            record["evidence"]["function-pin"]["conditions"]["occurrence"] = "instrument-1"
            record["evidence"]["sibling-pin"] = dict(
                id="sibling-pin", revision="S1", applicable=True,
                artifact_revision=record["route"]["artifact_revision"],
                scope=record["route"]["scope"], purpose=record["route"]["purpose"],
                conditions={"function": "measure pressure", "range": "0 to 10 kPa",
                            "occurrence": "sibling"},
            )
            record["route"]["source_refs"] = sorted(set(record["route"].get("source_refs", []))
                                                       | {"sibling-pin"})
        missing = self.invoke("prepare", dict(request_id=missing_record_id, input=self.fixture.sample,
                               stage_ref=missing_ref, output_path="context-missing.json",
                               conditions=base_conditions), operation="measure")
        self.assertIn("range", missing["functional_context"]["missing"])
        self.assertEqual(missing["status"], "BLOCKED")

    def test_reuses_success_and_conflicts_on_same_id(self):
        self.assertEqual(self.prepare_write("original", "result.json")["status"], "PENDING")
        with patch.object(registry, "invoke", wraps=registry.invoke) as worker:
            result = self.run_job("original")
            self.assertEqual(result["status"], "VERIFIED")
            with patch.object(operations, "publish_candidate", wraps=operations.publish_candidate) as publish:
                self.assertEqual(self.run_job("original"), result)
                repeat = self.prepare_write("repeat", "result.json", result["output_digest"])
                self.assertEqual(repeat["reuse"]["id"], "original")
                self.assertEqual(self.run_job("repeat")["receipt"]["output_digest"], result["output_digest"])
                publish.assert_not_called()
            worker.assert_called_once()
        original = self.store.snapshot()["jobs"]["original"]
        with self.assertRaisesRegex(ValueError, "request ID conflict"):
            self.conversion("original", input={"value": 3})
        self.assertEqual(self.store.snapshot()["jobs"]["original"], original)
        self.assertEqual(self.prepare_write("new-target", "separate.json")["status"], "PENDING")
        with patch.object(registry, "invoke", wraps=registry.invoke) as worker:
            new = self.run_job("new-target")
            self.assertEqual(new["status"], "VERIFIED")
            worker.assert_called_once()

    def test_artifact_mutation_excludes_only_its_receipt_and_restoration_recovers(self):
        for request_id in ("affected", "independent"):
            self.conversion(request_id, output_path=f"{request_id}.json")
            self.assertEqual(self.run_job(request_id)["status"], "VERIFIED")
        state = self.store.snapshot()
        target = self.project / "affected.json"
        original_bytes = target.read_bytes()
        for action in ("changed", "removed", "restored"):
            with self.subTest(artifact=action):
                if action == "removed":
                    target.unlink()
                else:
                    target.write_bytes(original_bytes if action == "restored" else b'{"value":3}')
                for request_id in ("affected", "independent"):
                    prior = state["jobs"][request_id]
                    candidate = dict(prior, request_id=f"check-{request_id}", status="PENDING")
                    comparison = operations.compare_reuse_candidates(self.store, state, candidate)
                    eligible = [row["request_id"] for row in comparison["candidates"]]
                    if request_id == "affected" and action != "restored":
                        self.assertEqual(eligible, [])
                        self.assertIn({"id": request_id, "reason": "verified result artifact missing or digest changed"},
                                      comparison["excluded"])
                    else:
                        self.assertEqual(eligible, [request_id])

    def test_execution_key_changes_with_independent_semantic_pins(self):
        self.conversion("key", conditions=dict(self.conditions, datum="centerline"))
        job = self.store.snapshot()["jobs"]["key"]
        snapshot = {"host": registry.host()}
        key = operations.execution_key(job, snapshot)
        conditions = job["request"]["conditions"]
        for pin in ("project", "operation", "input_digest", "evidence_digest", "revision",
                    "policy_revision", "object", "purpose", "stage", "datum", "host"):
            with self.subTest(pin=pin):
                candidate = dict(job)
                host = snapshot
                if pin in conditions:
                    candidate["request"] = dict(job["request"], conditions=dict(conditions, **{pin: "changed"}))
                elif pin == "host":
                    host = {"host": "changed-script-host"}
                else:
                    candidate[pin] = "changed"
                self.assertNotEqual(operations.execution_key(candidate, host), key)
                self.assertEqual(operations.execution_key(job, snapshot), key)

    def test_stable_failure_reuses_receipt_and_authorized_recheck(self):
        self.conversion("failed")
        with patch.object(registry, "invoke", side_effect=ValueError("stable fixture cause")) as worker:
            failed = self.run_job("failed")
            self.assertEqual(failed["status"], "FAILED")
            self.assertEqual(self.run_job("failed")["gap"], "stable fixture cause")
            self.assertEqual(self.invoke("resume", request_id="failed")["fingerprint"], failed["fingerprint"])
            repeated = self.conversion("repeat-failure")
            self.assertEqual(repeated["reuse"]["id"], "failed")
            worker.assert_called_once()
        recheck = self.conversion("recheck", recheck={"reason": "verify repaired fixture", "previous_request_id": "failed"})
        self.assertEqual(recheck["status"], "PENDING")
        recovered = self.run_job("recheck")
        self.assertEqual((recovered["status"], recovered["technical_status"]), ("CONFLICT", "VERIFIED"))
        self.assertIn("The receipts disagree on", recovered["gap"])
        after_recheck = self.conversion("after-recheck")
        self.assertEqual(after_recheck["status"], "CONFLICT")
        self.assertNotIn("reuse", after_recheck)
        comparison = operations.compare_reuse_candidates(
            self.store, self.store.snapshot(), self.store.snapshot()["jobs"]["after-recheck"])
        self.assertTrue(comparison["conflict"])
        self.assertEqual({row["outcome"]["status"] for row in comparison["alternatives"]},
                         {"FAILED", "VERIFIED"})
        self.assertNotIn("reuse", after_recheck)
        conflict = after_recheck["receipt_conflict"]
        operations.record_conflict_decision(self.store, dict(
            event_id="choose-rechecked-success", action="select", conflict_id=conflict["id"],
            comparison_fingerprint=conflict["fingerprint"], previous_decision_id=None,
            selection="recheck"))
        corrected = self.run_job("after-recheck")
        self.assertEqual(corrected["reuse"]["id"], "recheck")
        self.assertEqual(corrected["status"], "VERIFIED")

    def die(self, ident, name, action):
        """End the process of a run at one point. The system frees the lock of its claim."""
        with patch.object(operations, name, side_effect=action), self.assertRaises(KeyboardInterrupt):
            self.run_job(ident)

    def dead_worker(self, ident):
        with patch.object(registry, "invoke", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.run_job(ident)

    def test_a_dead_run_and_a_live_run_have_different_replies(self):
        self.conversion("dead")
        self.dead_worker("dead")
        for reply in (operations.job_action(self.store, "status", "dead"),
                      self.run_job("dead"), operations.continue_goal(self.store, "dead")):
            self.assertEqual((reply["status"], reply["claim_state"], reply["available_commands"]), ("CLAIMED", "ENDED", ["eng_sk recover dead"]))
            self.assertRegex(reply["gap"], r"^The process \d+ that ran this request since .*Z ended without a result\.$")
            self.assertEqual(cli.exit_code("status", reply), 1)
        task = operations.job_action(self.store, "status", "dead", detail="task")
        self.assertEqual((task["control"]["claim_state"], task["control"]["next"]), (
            "ENDED", "eng_sk recover dead sets the request to INTERRUPTED. eng_sk resume dead then runs it again."))
        # A killed process leaves its lock file without a lock.
        claim = self.store.base / "claims" / (self.store.snapshot()["jobs"]["dead"]["claim"] + ".lock")
        self.assertFalse(claim.exists())
        claim.write_bytes(b"")
        self.assertEqual(operations.job_action(self.store, "status", "dead")["claim_state"], "ENDED")
        recovered = self.invoke("recover", request_id="dead", force=False)
        self.assertEqual((recovered["status"], recovered["gap"]), ("INTERRUPTED", "The process that ran this request ended without a result."))
        self.assertEqual(self.run_job("dead")["status"], "VERIFIED")

    def test_a_claim_of_an_earlier_version_names_both_commands(self):
        self.conversion("old-claim")
        with self.store.transaction() as state:
            state["jobs"]["old-claim"].update(status="CLAIMED", claim="a" * 64)
        reply = operations.job_action(self.store, "status", "old-claim")
        self.assertEqual((reply["claim_state"], reply["available_commands"]), ("UNKNOWN", ["eng_sk recover old-claim", "eng_sk cancel old-claim"]))
        self.assertEqual(reply["gap"], "A run claimed this request at a time that the record does not give. The record names no "
                                       "process, so its state is unknown.")

    def test_recover_keeps_a_live_run_and_a_forced_recovery_names_the_replaced_one(self):
        self.conversion("live")
        seen, calls, invoke = [], [], registry.invoke

        def worker(snapshot, inputs):
            calls.append(inputs)
            if len(calls) == 1:
                seen.append(self.invoke("recover", request_id="live", force=False))
                seen.append(self.invoke("status", request_id="live", detail=None, since=None, reference=None))
                self.assertEqual(self.store.snapshot()["jobs"]["live"]["status"], "CLAIMED")
                seen.append(self.invoke("recover", request_id="live", force=True))
                seen.append(self.run_job("live"))
            return invoke(snapshot, inputs)

        with patch.object(registry, "invoke", side_effect=worker):
            first = self.run_job("live")
        running, shown, forced, second = seen
        self.assertEqual([row["claim_state"] for row in (running, shown)], ["RUNNING", "RUNNING"])
        self.assertIn(f"The process {running['runner_process']['pid']} runs this request since ", running["gap"])
        self.assertEqual((running["available_commands"], running["next"]), (
            ["eng_sk cancel live"], "eng_sk recover live --force ends the claim of a process that does not answer."))
        self.assertEqual((forced["status"], second["status"], len(calls)), ("INTERRUPTED", "VERIFIED", 2))
        self.assertEqual((first["status"], first["current"], first["gap"], cli.exit_code("resume", first)),
                         ("INTERRUPTED", False, "another claim replaced this run", 1))
        state = self.store.snapshot()
        self.assertEqual((state["jobs"]["live"]["status"], [row["reason"] for row in state["quarantine"]]),
                         ("VERIFIED", ["another claim replaced this run"]))

    def test_a_governed_request_without_a_publication_resumes_or_ends_after_a_dead_run(self):
        for action, status in (("resume", "VERIFIED"), ("cancel", "CANCELLED")):
            with self.subTest(action=action):
                name = f"dead-{action}.json"
                self.prepare_write(f"dead-{action}", name)
                self.dead_worker(f"dead-{action}")
                self.assertTrue(self.store.snapshot()["jobs"][f"dead-{action}"]["effect_handoff"])
                self.assertEqual(self.invoke("recover", request_id=f"dead-{action}", force=False)["status"], "INTERRUPTED")
                self.assertEqual(self.invoke(action, request_id=f"dead-{action}")["status"], status)
                self.assertEqual((self.project / name).exists(), action == "resume")

    def test_cancel_names_the_file_that_a_dead_run_already_replaced(self):
        self.prepare_write("replaced", "replaced.json")
        publish = operations.publish_candidate

        def stop_after(path, receipt):
            publish(path, receipt)
            raise KeyboardInterrupt

        self.die("replaced", "publish_candidate", stop_after)
        self.invoke("recover", request_id="replaced", force=False)
        reply = self.invoke("cancel", request_id="replaced")
        output = reply["published_output"]
        self.assertEqual((reply["status"], output["target"], output["digest"], output["state"]),
                         ("CANCELLED", "replaced.json", digest({"result": 2}), "PUBLISHED"))
        self.assertIn("The file replaced.json holds the output of this request.", reply["gap"])
        self.assertEqual((reply["publication"]["status"], json.loads((self.project / "replaced.json").read_text())),
                         ("PUBLISHED_BEFORE_CANCEL", {"result": 2}))
        control = operations.job_action(self.store, "status", "replaced", detail="task")["control"]
        self.assertEqual(control["published_output"]["target"], "replaced.json")

    def test_no_output_candidate_of_a_dead_run_stays_without_a_report(self):
        foreign = self.project / ".eng-sk-x.pending"
        foreign.write_bytes(b"foreign")
        stage = operations.stage_publication

        def before_journal(path, data, claim):
            stage(path, data, claim)
            raise KeyboardInterrupt

        def before_replace(path, receipt):
            raise KeyboardInterrupt

        for ident, name, stop, action, status in (
                ("orphan", "stage_publication", before_journal, "resume", "VERIFIED"),
                ("orphan-cancel", "stage_publication", before_journal, "cancel", "CANCELLED"),
                ("registered", "publish_candidate", before_replace, "cancel", "CANCELLED")):
            with self.subTest(ident=ident):
                self.prepare_write(ident, ident + ".json")
                self.die(ident, name, stop)
                pending = [path.name for path in self.project.glob(".eng-sk-*.pending") if path != foreign]
                self.assertEqual(len(pending), 1)
                self.invoke("recover", request_id=ident, force=False)
                reply = self.invoke(action, request_id=ident)
                self.assertEqual((reply["status"], reply["removed_candidate"]), (status, pending[0]))
                self.assertEqual(list(self.project.glob(".eng-sk-*.pending")), [foreign])
                self.assertEqual((self.project / (ident + ".json")).exists(), action == "resume")

    def test_a_write_to_a_record_of_the_stage_control_waits_for_an_authorization(self):
        for number, (name, role) in enumerate({"versions.json": "version record", "Versions.json": "version record",
                                               "architect.json": "reviewer record of the role architect",
                                               "case.json": "case of the active route"}.items()):
            with self.subTest(name=name):
                path = self.project / name
                if name == "Versions.json" and not path.exists():
                    continue  # This file system separates the two spellings.
                before = path.read_bytes() if path.exists() else None
                previous = {} if before is None else {"previous_digest": digest(before)}
                self.conversion(f"control-{number}", output_path=name, **previous)
                reply = self.run_job(f"control-{number}")
                self.assertEqual((reply["status"], reply["result"]), ("INTERRUPTED", {"result": 2}))
                self.assertTrue(reply["gap"].startswith(f"The file {name} is a record of the stage control: {role}. "))
                self.assertIn(f"eng_sk cancel control-{number} ends this request.", reply["gap"])
                self.assertEqual(path.read_bytes() if path.exists() else None, before)
                self.assertEqual(self.run_job(f"control-{number}")["status"], "INTERRUPTED")
                self.assertEqual(self.invoke("cancel", request_id=f"control-{number}")["status"], "CANCELLED")
        self.conversion("ordinary", output_path="ordinary.json")
        self.assertEqual(self.run_job("ordinary")["status"], "VERIFIED")

    def test_a_record_of_another_condition_stands_beside_the_value_of_the_request(self):
        request = {"conditions": {"temperature_C": 80}, "input": {}}
        rows = [dict(field="temperature_C", value=20, source="evidence.E1")]
        found = state_module.functional_context(request, differing=rows)
        self.assertEqual((found["conditions"]["temperature_C"], found["competing"]), (80, {"temperature_C": [
            dict(value=80, source="request.conditions"), dict(value=20, source="evidence.E1")]}))
        self.assertEqual(state_module.functional_context(request)["competing"], {})

    def test_conditions_with_one_quantity_agree_and_an_unread_value_has_a_name(self):
        force = lambda value, unit: dict(value=value, unit=unit)

        def context(first, second):
            return state_module.functional_context({"conditions": {"load": first}}, [("evidence.E1", {"conditions": {"load": second}})])

        for first, second, agree in ((20, 20.0, True), (force(5, "kN"), force(5000, "N"), True), (force(5, "kN"), force(9, "kN"), False),
                                     (force(5, "kN"), force(5, None), False), (True, 1, False), ("20", 20, False)):
            with self.subTest(first=first, second=second):
                found = context(first, second)
                self.assertEqual((found["conditions"], list(found["competing"])), ({"load": first}, []) if agree else ({}, ["load"]))
                self.assertNotIn("unread", found)
        found = context(5, [5, 6])
        self.assertEqual((found["conditions"], found["unread"]),
                         ({"load": 5}, [dict(field="load", source="evidence.E1", reason="unsupported value type")]))

    def test_a_no_break_space_is_text_and_no_part_of_an_id(self):
        for value in ("10\u202f000 N", "Quel d\u00e9bit\u00a0?"):
            self.assertEqual(state_module.text(value), value)
            with self.assertRaises(ValueError):
                state_module.text(value, strict=True)
        for value in ("a\nb", "a\u200bb", "\u00a0", "", None, 3):
            with self.subTest(value=value), self.assertRaises(ValueError):
                state_module.text(value)
        with self.assertRaisesRegex(ValueError, "expected text"):
            self.conversion("job\u00a01")

    def test_a_failure_of_the_host_is_not_reused_and_the_messages_of_a_procedure_stay_with_the_job(self):
        entry = self.project / "fixture-conversion.py"
        entry.write_text('import json, sys\nsys.stderr.write("warning: extrapolated")\nprint(json.dumps({"result": 2}))\n')
        contract = dict(entry=entry.name, owner="fixture", source="fixture", role="mechanical-engineer",
                        operation="fixture-conversion", term="fixture check", conditions=self.conditions, checks=["result"],
                        cases=[dict(input={"value": 2}, expected={"result": 2})])
        staged = registry.stage(self.store, contract)
        self.assertEqual(staged["cases"][0]["messages"]["text"], "warning: extrapolated")
        registry.activate(self.store, "fixture-conversion", staged["revision"], self.store.snapshot()["active"]["fixture-conversion"],
                          "reviewer")
        self.conversion("host-1")
        killed = ["/bin/sh", "-c", f"printf '{registry.STARTED.strip()}\\n' >&2; kill -9 $$"]
        with patch.object(registry, "command", return_value=killed):
            failed = self.run_job("host-1")
        self.assertEqual((failed["status"], failed["stable_failure"], failed["gap"]),
                         ("FAILED", False, "signal 9 ended the procedure"))
        self.conversion("host-2")
        for ident in ("host-2", "host-1"):
            reply = self.run_job(ident)
            self.assertEqual((reply["status"], (reply.get("receipt") or reply)["procedure_messages"]["text"]),
                             ("VERIFIED", "warning: extrapolated"))
        self.assertEqual(operations.compact_job(self.store.snapshot()["jobs"]["host-2"])["procedure_messages"]["bytes_total"], 21)

    def test_a_result_names_absent_limits_and_keeps_stated_ones(self):
        self.conversion("no-limits")
        reply = self.run_job("no-limits")
        self.assertEqual((reply["limits"], reply["limits_missing"]), (None, "the procedure states no limits of its result"))
        self.install_helper("limited", self.conditions, {"value": 2}, limits="up to 40 C")
        self.invoke("prepare", dict(request_id="limited", input={"value": 2}, conditions=self.conditions), operation="limited")
        reply = self.run_job("limited")
        self.assertEqual(reply["limits"], "up to 40 C")
        self.assertNotIn("limits_missing", reply)

    def test_the_journal_keeps_the_text_of_a_route_one_time(self):
        for ident in ("route-1", "route-2", "route-old"):
            prepared = self.conversion(ident, input={"value": ident})
            self.assertEqual(digest(prepared["route"]), prepared["route_digest"])
        state = self.store.snapshot()
        jobs = [state["jobs"][ident] for ident in ("route-1", "route-2")]
        self.assertEqual([list(state["route_texts"])] * 2, [[job["route_digest"]] for job in jobs])
        self.assertTrue(all("route" not in job and len(encode(job)) < 8000 for job in jobs))
        self.assertEqual(self.run_job("route-1")["status"], "VERIFIED")
        # A job of an earlier version holds the text and stays usable.
        with self.store.transaction() as state:
            old = state["jobs"]["route-old"]
            old["route"] = state["route_texts"][old.pop("route_digest")]
        self.assertEqual(self.run_job("route-old")["status"], "VERIFIED")
        with patch.dict(self.store.snapshot()["jobs"]["route-2"]), self.store.transaction() as state:
            state["jobs"]["route-2"]["route_digest"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "route changed"):
            self.run_job("route-2")

    def test_a_calculation_gives_its_result_without_a_knowledge_source(self):
        patch.stopall()
        self.install_helper("bare", self.conditions, {"value": 2})
        self.install_helper("no-source", self.conditions, {"value": 2}, aliases=[])
        self.install_helper("needs-source", self.conditions, {"value": 2}, require_search=True)

        def absent(_, tool, arguments):
            self.assertEqual(tool, "list_kbs")
            return dict(aliases=[dict(kb="engineering", availability="absent")])

        def found(_, tool, arguments):
            if tool == "list_kbs":
                return dict(aliases=[dict(kb="engineering", revision="R1")])
            return dict(outcome="complete", matches=[dict(kb="engineering", id="m", revision=1)],
                        sources=[dict(kb="engineering", revision="R1", outcome="complete")])

        def job(operation, ident, value=2):
            return self.invoke("prepare", dict(request_id=ident, input={"value": value}, conditions=self.conditions), operation=operation)

        with patch("mcp_catalog.coordinator") as coordinator:
            coordinator.return_value.__enter__.return_value = (absent, None)
            prepared = job("bare", "b1")
            self.assertEqual((prepared["status"], prepared["evidence"]["evidence_status"]), ("PENDING", "UNKNOWN"))
            gap = prepared["evidence"]["catalog_gaps"][0]
            self.assertIn("knowledge source engineering: absent.", gap)
            self.assertIn("data_root", gap)
            reply = self.run_job("b1")
            self.assertEqual((reply["status"], reply["result"]), ("VERIFIED", {"result": 2}))
            compact = operations.compact_job(reply)
            self.assertEqual(compact["evidence_status"], "UNKNOWN")
            self.assertTrue(any("engineering" in str(row) for row in compact["missing_evidence"]))
            self.assertEqual(job("no-source", "n1")["evidence"]["evidence_status"], "NOT_REQUIRED")
            self.assertEqual(self.run_job("n1")["status"], "VERIFIED")
            held = job("needs-source", "s1")
            self.assertEqual((held["status"], held["gap"]), ("BLOCKED", "unknown or unavailable knowledge source"))
            # A failed inventory gives the same result as an absent source.
            coordinator.return_value.__enter__.side_effect = OSError("no catalogue")
            self.assertEqual(job("bare", "b2")["evidence"]["catalog_gaps"], ["no catalogue"])
            coordinator.return_value.__enter__.side_effect = None
            coordinator.return_value.__enter__.return_value = (found, None)
            job("bare", "b3", 3)
            self.assertNotIn("evidence_check", self.run_job("b3"))
            again = self.run_job("b3")
        check = again["evidence_check"]
        self.assertEqual((again["status"], check["state"], check["recorded_at"]), ("VERIFIED", "RECORDED_NOT_CHECKED", again["prepared_at"]))
        self.assertNotIn("evidence_check", self.store.snapshot()["jobs"]["b3"])

    def test_receipt_comparison_is_order_independent_and_keeps_equal_sources(self):
        first = self.conversion("comparison-first")
        self.assertEqual(self.run_job("comparison-first")["status"], "VERIFIED")
        second = self.conversion("comparison-second", recheck={
            "reason": "compare independent original fixture output",
            "previous_request_id": "comparison-first",
        })
        self.assertEqual(self.run_job("comparison-second")["status"], "VERIFIED")
        third = self.conversion("comparison-third")
        with self.store.transaction() as state:
            state["jobs"]["comparison-second"]["result"] = {"result": 3}
            state["jobs"]["comparison-second"]["output_digest"] = digest(
                state["jobs"]["comparison-second"]["result"])
            state["jobs"]["comparison-third"]["status"] = "PENDING"
        state = self.store.snapshot()
        job = state["jobs"]["comparison-third"]
        forward = operations.compare_reuse_candidates(self.store, state, job)
        reverse_state = dict(state, jobs=dict(reversed(list(state["jobs"].items()))))
        reverse = operations.compare_reuse_candidates(self.store, reverse_state,
                                                      reverse_state["jobs"]["comparison-third"])
        self.assertTrue(forward["conflict"])
        self.assertEqual(forward["fingerprint"], reverse["fingerprint"])
        self.assertEqual(forward["alternatives"], reverse["alternatives"])
        self.assertIn("result.result", forward["differing_fields"])

        with self.store.transaction() as mutable:
            mutable["jobs"]["comparison-second"]["result"] = mutable["jobs"]["comparison-first"]["result"]
            mutable["jobs"]["comparison-second"]["output_digest"] = digest(
                mutable["jobs"]["comparison-second"]["result"])
        equal = operations.compare_reuse_candidates(self.store, self.store.snapshot(),
                                                     self.store.snapshot()["jobs"]["comparison-third"])
        self.assertFalse(equal["conflict"])
        self.assertEqual(len(equal["alternatives"]), 1)
        self.assertEqual({source["id"] for source in equal["alternatives"][0]["sources"]},
                         {"comparison-first", "comparison-second"})

    def test_conflict_projection_applies_selection_and_withdrawal(self):
        comparison = dict(
            conflict=True, fingerprint="a" * 64, differing_fields=["result.position"],
            alternatives=[
                dict(outcome_digest="b" * 64, outcome={"status": "VERIFIED", "result": {"x": 1}},
                     sources=[dict(id="receipt-east", digest="c" * 64)]),
                dict(outcome_digest="d" * 64, outcome={"status": "VERIFIED", "result": {"x": 2}},
                     sources=[dict(id="receipt-west", digest="e" * 64)]),
            ],
        )
        job = dict(request_id="conflicted-layout", operation="measure",
                   conditions=dict(object="layout", purpose="fit", input_revision="R1"))
        before = self.store.snapshot()
        read_view = operations.conflict_projection(self.store, before, job, comparison)
        self.assertTrue(read_view["decision_required"])
        self.assertEqual(self.store.snapshot()["conflict_events"], before["conflict_events"])
        conflict = operations.record_conflict(self.store, comparison, job=job)
        state = self.store.snapshot()
        view = operations.conflict_projection(self.store, state, job, comparison)
        self.assertTrue(view["decision_required"])
        decision = operations.record_conflict_decision(self.store, dict(
            event_id="choose-west", action="select", conflict_id=conflict["id"],
            comparison_fingerprint=comparison["fingerprint"], previous_decision_id=None,
            selection="receipt-west"))
        selected = operations.conflict_projection(self.store, self.store.snapshot(), job, comparison)
        self.assertEqual(selected["selected_outcome"], comparison["alternatives"][1]["outcome"])
        limited = operations.record_conflict_decision(self.store, dict(
            event_id="limit-through-west", action="limit", conflict_id=conflict["id"],
            comparison_fingerprint=comparison["fingerprint"],
            previous_decision_id=decision["record"]["event_id"], selection="receipt-west",
            continuation_limit="through_stage", endpoint_stage_id="stage-through"))
        endpoint = operations.conflict_projection(self.store, self.store.snapshot(), job, comparison)
        self.assertEqual(endpoint["permitted_endpoint"], "through_stage")
        self.assertEqual(endpoint["endpoint_stage_id"], "stage-through")
        operations.record_conflict_decision(self.store, dict(
            event_id="withdraw-west", action="withdraw", conflict_id=conflict["id"],
            comparison_fingerprint=comparison["fingerprint"],
            previous_decision_id=limited["record"]["event_id"]))
        withdrawn = operations.conflict_projection(self.store, self.store.snapshot(), job, comparison)
        self.assertTrue(withdrawn["decision_required"])
        self.assertIsNone(withdrawn["selected"])

    def test_owner_selection_resolves_scoped_ask_and_preference_is_normalized(self):
        request = dict(request_id="scoped-conflict", input={"value": 2}, conditions=self.conditions)
        path = self.project / "scoped-conflict.json"
        path.write_text(json.dumps(dict(request, operation="fixture-conversion")), encoding="utf-8")
        goal = dict(
            goal_id="scoped-conflict-goal", project=self.store.key, route_revision="route-1",
            artifact_revision="artifact-1", targets=[dict(id="target", request_id="scoped-conflict")],
            completion_criterion="select an owner-approved receipt", completion_checks=[
                dict(id="result-check", request_id="scoped-conflict", check_id="result")],
            permitted_operations=["fixture-conversion"], request_refs=[dict(
                request_id="scoped-conflict", path=path.name, operation="fixture-conversion",
                input_digest=digest(request["input"]), request_digest=digest(request))],
            exceptions=[], owner_instruction_ref="operator:scoped-conflict", preference="to_goal",
        )
        operations.record_goal(self.store, goal)
        comparison = dict(
            conflict=True, fingerprint="a" * 64, differing_fields=["result.x"],
            alternatives=[
                dict(outcome_digest="b" * 64, outcome={"status": "VERIFIED", "result": {"x": 1}},
                     sources=[dict(id="receipt-east", digest="c" * 64)]),
                dict(outcome_digest="d" * 64, outcome={"status": "VERIFIED", "result": {"x": 2}},
                     sources=[dict(id="receipt-west", digest="e" * 64)]),
            ],
        )
        job = dict(request_id="scoped-conflict", operation="fixture-conversion", request=request,
                   conditions=self.conditions)
        operations.record_conflict(self.store, comparison, job=job, goal="scoped-conflict-goal")
        operations.record_conflict_decision(self.store, dict(
            event_id="scoped-ask", action="preference", preference="ask",
            scope=dict(goal_id="scoped-conflict-goal", request_id="scoped-conflict", field="result.x")))
        blocked = operations.conflict_projection(self.store, self.store.snapshot(), job, comparison)
        self.assertTrue(blocked["decision_required"])
        operations.record_conflict_decision(self.store, dict(
            event_id="scoped-select", action="select", conflict_id=blocked["id"],
            comparison_fingerprint=comparison["fingerprint"], previous_decision_id=None,
            selection="receipt-west"))
        selected = operations.conflict_projection(self.store, self.store.snapshot(), job, comparison)
        self.assertFalse(selected["decision_required"])
        self.assertEqual(selected["selected_outcome"], comparison["alternatives"][1]["outcome"])
        self.assertEqual(selected["permitted_endpoint"], "to_goal")

    def test_terminal_original_comparison_includes_itself(self):
        self.conversion("terminal-original")
        self.assertEqual(self.run_job("terminal-original")["status"], "VERIFIED")
        self.conversion("terminal-second", recheck={
            "reason": "independent comparison", "previous_request_id": "terminal-original"})
        self.assertEqual(self.run_job("terminal-second")["status"], "VERIFIED")
        with self.store.transaction() as state:
            original = state["jobs"]["terminal-original"]
            original["result"] = {"result": 1}
            original["output_digest"] = digest(original["result"])
        state = self.store.snapshot()
        comparison = operations.compare_reuse_candidates(
            self.store, state, state["jobs"]["terminal-original"])
        self.assertTrue(comparison["conflict"])
        self.assertEqual({source["id"] for alt in comparison["alternatives"]
                          for source in alt["sources"]}, {"terminal-original", "terminal-second"})

    def test_g7_withdrawal_during_worker_keeps_the_late_result_open(self):
        self.conversion("g7-first")
        self.assertEqual(self.run_job("g7-first")["status"], "VERIFIED")
        self.conversion("g7-second", recheck={
            "reason": "independent output", "previous_request_id": "g7-first"})
        self.assertEqual(self.run_job("g7-second")["status"], "VERIFIED")
        with self.store.transaction() as state:
            state["jobs"]["g7-second"]["result"] = {"result": 3}
            state["jobs"]["g7-second"]["output_digest"] = digest(state["jobs"]["g7-second"]["result"])
        pending = self.conversion("g7-late", recheck={
            "reason": "owner requested independent recheck", "previous_request_id": "g7-first"})
        self.assertEqual(pending["status"], "PENDING")
        state = self.store.snapshot()
        comparison = operations.compare_reuse_candidates(self.store, state, state["jobs"]["g7-late"])
        conflict = operations.conflict_projection(self.store, state, state["jobs"]["g7-late"], comparison,
                                                  write=True)
        selected = operations.record_conflict_decision(self.store, dict(
            event_id="g7-select", action="select", conflict_id=conflict["id"],
            comparison_fingerprint=comparison["fingerprint"], previous_decision_id=None,
            selection="g7-first"))
        prior_digest = digest(self.store.snapshot()["jobs"]["g7-first"])

        def late_worker(snapshot, inputs):
            operations.record_conflict_decision(self.store, dict(
                event_id="g7-withdraw", action="withdraw", conflict_id=conflict["id"],
                comparison_fingerprint=comparison["fingerprint"],
                previous_decision_id=selected["record"]["event_id"]))
            return {"result": 9}

        with patch.object(registry, "invoke", side_effect=late_worker), \
                patch.object(registry, "check_output", return_value=[]):
            late = self.run_job("g7-late")
        self.assertEqual((late["status"], late["technical_status"], late["result"]), ("CONFLICT", "VERIFIED", {"result": 9}))
        self.assertIn("No decision of the owner selects one.", late["gap"])
        self.assertEqual(digest(self.store.snapshot()["jobs"]["g7-first"]), prior_digest)

    def test_goal_revision_change_blocks_late_effect(self):
        self.conversion("goal-guarded")
        request = dict(request_id="goal-guarded", input={"value": 2}, conditions=self.conditions)
        request_path = self.project / "goal-guarded.json"
        request_path.write_text(json.dumps(dict(request, operation="fixture-conversion")), encoding="utf-8")
        goal = dict(
            goal_id="guarded-goal", project=self.store.key, route_revision="route-1",
            artifact_revision="artifact-1", targets=[dict(id="target", request_id="goal-guarded")],
            completion_criterion="verified conversion", completion_checks=[dict(id="result", request_id="goal-guarded")],
            permitted_operations=["fixture-conversion"], request_refs=[dict(
                request_id="goal-guarded", path=request_path.name, operation="fixture-conversion",
                input_digest=digest(request["input"]), request_digest=digest(request))],
            exceptions=[], owner_instruction_ref="operator:guarded-goal", preference="to_goal")
        saved = operations.record_goal(self.store, goal)
        with self.store.transaction() as state:
            state["decision_goals"]["guarded-goal"]["status"] = "WITHDRAWN"
        with patch.object(registry, "invoke") as worker:
            with self.assertRaisesRegex(ValueError, "goal changed or withdrawn"):
                operations.run(self.store, "goal-guarded", goal_guard=("guarded-goal", saved["revision"]))
            worker.assert_not_called()

    def test_explicit_goal_effect_fields_and_ambiguous_authority(self):
        for task, path, expected in (("layout", "inserted", True), ("test", "failures", 0),
                                     ("volume", "volume.unit", "mm3")):
            with self.subTest(task=task):
                effect = dict(id=task, request_id=task, kind="effect", check_id=path, expected=expected)
                goal = dict(goal_id=task, project=self.store.key, route_revision="plan", artifact_revision="A",
                            owner_instruction_ref="trial", targets=[dict(id=task)], completion_criterion=path,
                            completion_checks=[effect], exceptions=[], permitted_operations=["measure"],
                            request_refs=[dict(request_id=task, operation="measure", path="fixture.json",
                                               input_digest="0"*64, request_digest="1"*64)])
                operations.validate_goal(goal)
                for key in ("expected", "check_id", "request_id"):
                    invalid = {k: v for k, v in effect.items() if k != key}
                    with self.assertRaisesRegex(ValueError, "effect checks require"):
                        operations.validate_goal(dict(goal, completion_checks=[invalid]))
                with self.assertRaisesRegex(ValueError, "outside the goal"):
                    operations.validate_goal(dict(goal, completion_checks=[dict(effect, request_id="other")]))
                with self.store.transaction() as state:
                    for suffix in ("-primary", "-other"):
                        name = task + suffix
                        state["decision_goals"][name] = dict(goal, goal_id=name, status="ACTIVE",
                                                            actor=self.store.actor, revision=1,
                                                            session=self.store.session)
                with patch.object(operations, "run", side_effect=AssertionError("ambiguous goal launched")):
                    for via_mcp in (True, False):
                        result = operations.continue_goal(self.store, task, via_mcp=via_mcp)
                        self.assertEqual(result["status"], "BLOCKED")
                        self.assertEqual(result["goal_ids"], [task+"-other", task+"-primary"])

    def test_goal_decision_eligibility_keeps_item_exception(self):
        request = dict(request_id="entrance-job", input={"value": 2}, conditions=self.conditions)
        goal = dict(goal_id="layout-goal", project=self.store.key,
                    route_revision="route-1", artifact_revision="artifact-1",
                    targets=[dict(id="entrance")], completion_criterion="match the controlled drawing",
                    completion_checks=[dict(id="drawing-check")], permitted_operations=["fixture-conversion"],
                    request_refs=[dict(request_id="entrance-job", path="requests/entrance.json",
                                       operation="fixture-conversion", input_digest=digest(request["input"]),
                                       request_digest=digest(request))],
                    exceptions=[dict(object_id="entrance", field="position", preference="ask")],
                    owner_instruction_ref="operator:layout-request", preference="to_goal")
        operations.record_goal(self.store, goal)
        state = self.store.snapshot()
        strict = operations.decision_goal_eligibility(
            self.store, state, "layout-goal", object_id="entrance", field="position")
        independent = operations.decision_goal_eligibility(
            self.store, state, "layout-goal", object_id="window", field="position")
        self.assertFalse(strict["eligible"])
        self.assertTrue(independent["eligible"])

    def test_goal_completion_resolves_registry_check_and_reused_receipt(self):
        original = self.conversion("goal-original")
        self.assertEqual(self.run_job("goal-original")["status"], "VERIFIED")
        request = dict(request_id="goal-reused", input={"value": 2}, conditions=self.conditions)
        reused = self.invoke("prepare", request, operation="fixture-conversion")
        self.assertEqual(reused["reuse"]["id"], "goal-original")
        request_path = self.project / "goal-reused.json"
        source = dict(request, operation="fixture-conversion")
        request_path.write_text(json.dumps(source), encoding="utf-8")
        goal = dict(
            goal_id="conversion-goal", project=self.store.key, route_revision="route-1",
            artifact_revision="artifact-1", targets=[dict(id="converted", request_id="goal-reused")],
            completion_criterion="verified conversion", completion_checks=[
                dict(id="result-field", request_id="goal-reused", check_id="result", expected=2)],
            permitted_operations=["fixture-conversion"], request_refs=[dict(
                request_id="goal-reused", path=request_path.name, operation="fixture-conversion",
                input_digest=digest(request["input"]), request_digest=digest(request),
            )], exceptions=[], owner_instruction_ref="operator:conversion-goal", preference="to_goal",
        )
        operations.record_goal(self.store, goal)
        result = operations.continue_goal(self.store, "goal-reused")
        self.assertEqual(result["goal_summary"]["status"], "complete")
        self.assertEqual(result["goal_summary"]["completion_checks"][0]["status"], "PASS")
        self.assertEqual(result["goal_summary"]["targets"][0]["status"], "PASS")
        self.assertEqual(result["goal_summary"]["completion_checks"][0]["actual"], 2)
        self.assertEqual(result["goal_summary"]["completion_checks"][0]["expected"], 2)
        self.assertEqual(result["reuse"]["id"], "goal-original")
        self.assertEqual(self.store.snapshot()["decision_goals"]["conversion-goal"]["status"], "COMPLETED")

    def test_goal_typed_expected_value_blocks_false_positive_on_fresh_receipt(self):
        request = dict(request_id="goal-typed", input={"value": 2}, conditions=self.conditions)
        self.conversion("goal-typed")
        path = self.project / "goal-typed.json"
        path.write_text(json.dumps(dict(request, operation="fixture-conversion")), encoding="utf-8")
        goal = dict(
            goal_id="typed-goal", project=self.store.key, route_revision="route-1",
            artifact_revision="artifact-1", targets=[dict(id="target", request_id="goal-typed")],
            completion_criterion="verify the typed result", completion_checks=[
                dict(id="typed-check", request_id="goal-typed", check_id="result", expected=False)],
            permitted_operations=["fixture-conversion"], request_refs=[dict(
                request_id="goal-typed", path=path.name, operation="fixture-conversion",
                input_digest=digest(request["input"]), request_digest=digest(request))],
            exceptions=[], owner_instruction_ref="operator:typed-goal", preference="to_goal")
        operations.record_goal(self.store, goal)
        result = operations.continue_goal(self.store, "goal-typed")
        check_result = result["goal_summary"]["completion_checks"][0]
        self.assertEqual(check_result["status"], "PENDING")
        self.assertEqual(check_result["actual"], 2)
        self.assertIs(check_result["expected"], False)
        self.assertIn("actual=2", check_result["reason"])
        self.assertIn("expected=False", check_result["reason"])
        self.assertEqual(result["goal_summary"]["targets"][0]["status"], "PASS")

    def test_goal_false_expected_value_passes_false_and_rejects_zero_on_reused_receipt(self):
        self.conversion("goal-false-source")
        self.assertEqual(self.run_job("goal-false-source")["status"], "VERIFIED")
        with self.store.transaction() as state:
            source = state["jobs"]["goal-false-source"]
            source["result"] = {"result": False}
            source["output_digest"] = digest(source["result"])
        request = dict(request_id="goal-false-reuse", input={"value": 2}, conditions=self.conditions)
        self.assertEqual(self.invoke("prepare", request, operation="fixture-conversion")["reuse"]["id"],
                         "goal-false-source")
        path = self.project / "goal-false-reuse.json"
        path.write_text(json.dumps(dict(request, operation="fixture-conversion")), encoding="utf-8")
        goal = dict(
            goal_id="false-goal", project=self.store.key, route_revision="route-1",
            artifact_revision="artifact-1", targets=[dict(id="target", request_id="goal-false-reuse")],
            completion_criterion="verify false as a Boolean", completion_checks=[
                dict(id="false-check", request_id="goal-false-reuse", check_id="result", expected=False)],
            permitted_operations=["fixture-conversion"], request_refs=[dict(
                request_id="goal-false-reuse", path=path.name, operation="fixture-conversion",
                input_digest=digest(request["input"]), request_digest=digest(request))],
            exceptions=[], owner_instruction_ref="operator:false-goal", preference="to_goal")
        operations.record_goal(self.store, goal)
        result = operations.continue_goal(self.store, "goal-false-reuse")
        check_result = result["goal_summary"]["completion_checks"][0]
        self.assertEqual(check_result["status"], "PASS")
        self.assertIs(check_result["actual"], False)
        with self.store.transaction() as state:
            state["decision_goals"]["false-goal"]["status"] = "WITHDRAWN"
        goal["goal_id"] = "zero-goal"
        goal["completion_checks"] = [dict(id="zero-check", request_id="goal-false-reuse",
                                           check_id="result", expected=0)]
        goal["owner_instruction_ref"] = "operator:zero-goal"
        operations.record_goal(self.store, goal)
        zero_result = operations.continue_goal(self.store, "goal-false-reuse")
        zero_check = zero_result["goal_summary"]["completion_checks"][0]
        self.assertEqual(zero_check["status"], "PENDING")
        self.assertIs(zero_check["actual"], False)
        self.assertEqual(zero_check["expected"], 0)

    def test_goal_failed_condition_blocks_dependent_but_runs_independent_stage(self):
        phases = [
            dict(stage_fixtures.stage("verdict", "Check required property", "verdict"), operation="measure"),
            dict(stage_fixtures.stage("independent", "Check separate property", "independent"),
                 operation="measure"),
            dict(stage_fixtures.stage("dependent", "Use required property", "dependent",
                                      prerequisites=["verdict"]), operation="measure"),
        ]
        definition = stage_fixtures.case(
            [stage_fixtures.route("typed-route", "procedure", "dependent", phases)], outcome="dependent")
        definition["request_id"] = "typed-case"
        definition["routes"][0]["targets"] = ["independent", "dependent"]
        self.fixture.write("typed-case.json", definition)
        planned = self.invoke("plan", definition, case=None)
        route = planned["alternatives"][0]
        route_id = route["id"]
        base = dict(project="fixture", route_id=route_id, route_revision=1,
                    artifact_revision="R1", stage_id="verdict", scope=self.fixture.scope)
        self.invoke("decide", dict(base, event_id="typed-choice", disposition="choose",
                                    case="typed-case.json", plan_digest=planned["digest"],
                                    route_digest=route["digest"]))
        refs = []
        for stage_id in ("verdict", "dependent", "independent"):
            ident = "typed-" + stage_id
            stage_base = dict(base, stage_id=stage_id)
            pins = {key: stage_base[key] for key in operations.STAGE_FIELDS}
            request = dict(request_id=ident, input=self.fixture.sample, conditions=self.conditions,
                           stage_ref=pins)
            with self.store.transaction() as state:
                state["jobs"][ident] = dict(
                    request_id=ident, operation="measure", status="PENDING", session=self.store.session,
                    actor=self.store.actor, project=self.store.key, request=request,
                    input_digest=digest(request["input"]), stage_ref=pins,
                    fingerprint=digest(request), conditions=self.conditions)
            filename = ident + ".json"
            (self.project / filename).write_text(json.dumps(dict(request, operation="measure")), encoding="utf-8")
            refs.append(dict(request_id=ident, path=filename, operation="measure", stage_id=stage_id,
                             input_digest=digest(request["input"]), request_digest=digest(request)))
        goal = dict(
            goal_id="typed-dependency-goal", project=self.store.key, route_revision=1, artifact_revision="R1",
            targets=[dict(id="dependent-target", request_id="typed-dependent"),
                     dict(id="independent-target", request_id="typed-independent")],
            completion_criterion="use the property only after its typed check passes",
            completion_checks=[dict(id="verdict-check", request_id="typed-verdict",
                                    check_id="result", expected=True)],
            permitted_operations=["measure"], request_refs=refs, exceptions=[],
            owner_instruction_ref="operator:typed-dependency-goal", preference="to_goal")
        operations.record_goal(self.store, goal)
        calls = []

        def fake_run(store, ident, **kwargs):
            calls.append(ident)
            actual = False if ident == "typed-verdict" else True
            with store.transaction() as state:
                job = state["jobs"][ident]
                job.update(status="VERIFIED", result={"result": actual},
                           output_digest=digest({"result": actual}), checks=["result"])
            return dict(request_id=ident, status="VERIFIED")

        with patch.object(operations, "run", side_effect=fake_run):
            result = operations.continue_goal(self.store, "typed-verdict")
        self.assertIn("typed-verdict", calls)
        self.assertNotIn("typed-dependent", calls)
        self.assertIn("typed-independent", calls)
        blocked = next(row for row in result["goal_summary"]["blockers"]
                       if row["request_id"] == "typed-dependent")
        self.assertIn("actual value differs from expected", blocked["reason"])
        self.assertEqual(self.store.snapshot()["jobs"]["typed-independent"]["status"], "VERIFIED")

    def test_goal_does_not_skip_verified_receipt_with_unresolved_conflict(self):
        self.assertEqual(self.conversion("goal-conflict-original")["status"], "PENDING")
        self.assertEqual(self.run_job("goal-conflict-original")["status"], "VERIFIED")
        self.assertEqual(self.conversion("goal-conflict-second", recheck={
            "reason": "compare a separately verified result", "previous_request_id": "goal-conflict-original"
        })["status"], "PENDING")
        self.assertEqual(self.run_job("goal-conflict-second")["status"], "VERIFIED")
        with self.store.transaction() as state:
            state["jobs"]["goal-conflict-second"]["result"] = {"result": 3}
            state["jobs"]["goal-conflict-second"]["output_digest"] = digest(
                state["jobs"]["goal-conflict-second"]["result"])
        request = dict(request_id="goal-conflict-original", input={"value": 2}, conditions=self.conditions)
        path = self.project / "goal-conflict-original.json"
        path.write_text(json.dumps(dict(request, operation="fixture-conversion")), encoding="utf-8")
        goal = dict(
            goal_id="unresolved-receipt-goal", project=self.store.key, route_revision="route-1",
            artifact_revision="artifact-1", targets=[dict(id="target", request_id="goal-conflict-original")],
            completion_criterion="verify the selected conversion", completion_checks=[
                dict(id="result-check", request_id="goal-conflict-original", check_id="result")],
            permitted_operations=["fixture-conversion"], request_refs=[dict(
                request_id="goal-conflict-original", path=path.name, operation="fixture-conversion",
                input_digest=digest(request["input"]), request_digest=digest(request))],
            exceptions=[], owner_instruction_ref="operator:unresolved-receipt-goal", preference="to_goal",
        )
        operations.record_goal(self.store, goal)
        result = operations.continue_goal(self.store, "goal-conflict-original")
        self.assertEqual(result["goal_summary"]["status"], "partial")
        self.assertEqual(result["goal_summary"]["targets"][0]["status"], "PENDING")
        self.assertIn("unresolved conflict", result["goal_summary"]["blockers"][0]["reason"])

    def test_mcp_goal_continues_prepared_independent_job_and_reports_missing_or_interrupted(self):
        refs = []
        for request_id in ("goal-primary", "goal-independent", "goal-interrupted"):
            prepared = self.conversion(request_id)
            request = prepared["request"]
            filename = request_id + ".json"
            (self.project / filename).write_text(
                json.dumps(dict(request, operation="fixture-conversion")), encoding="utf-8")
            refs.append(dict(request_id=request_id, path=filename, operation="fixture-conversion",
                             input_digest=digest(request["input"]), request_digest=digest(request)))
        with self.store.transaction() as state:
            state["jobs"]["goal-interrupted"]["status"] = "INTERRUPTED"
        missing_request = dict(request_id="goal-missing", input={"value": 2}, conditions=self.conditions)
        refs.insert(1, dict(request_id="goal-missing", path="goal-missing.json",
                            operation="fixture-conversion", input_digest=digest(missing_request["input"]),
                            request_digest=digest(missing_request)))
        goal = dict(
            goal_id="mcp-goal", project=self.store.key, route_revision="route-1",
            artifact_revision="artifact-1", targets=[
                dict(id="primary-output", request_id="goal-primary"),
                dict(id="independent-output", request_id="goal-independent"),
                dict(id="missing-output", request_id="goal-missing"),
                dict(id="interrupted-output", request_id="goal-interrupted"),
            ], completion_criterion="complete all requested conversions", completion_checks=[
                dict(id="primary-check", request_id="goal-primary", check_id="result"),
                dict(id="independent-check", request_id="goal-independent", check_id="result"),
                dict(id="missing-check", request_id="goal-missing", check_id="result"),
                dict(id="interrupted-check", request_id="goal-interrupted", check_id="result"),
            ], permitted_operations=["fixture-conversion"], request_refs=refs, exceptions=[],
            owner_instruction_ref="operator:mcp-goal", preference="to_goal",
        )
        operations.record_goal(self.store, goal)
        response = self.mcp("eng_sk_execute", "goal-primary")
        self.assertNotIn("error", response)
        result = response["result"]["structuredContent"]
        self.assertEqual(result["status"], "VERIFIED")
        self.assertEqual(result["goal_summary"]["status"], "partial")
        reasons = {row["request_id"]: row["reason"] for row in result["goal_summary"]["blockers"]}
        self.assertEqual(reasons["goal-missing"], "operator preparation required")
        self.assertEqual(reasons["goal-interrupted"], "interrupted request requires an explicit resume")
        state = self.store.snapshot()
        self.assertNotIn("goal-missing", state["jobs"])
        self.assertEqual(state["jobs"]["goal-independent"]["status"], "VERIFIED")
        self.assertEqual(state["jobs"]["goal-interrupted"]["status"], "INTERRUPTED")

    def test_mcp_names_the_recovery_of_an_unqueued_and_a_blocked_request(self):
        preview = operations.prepare(self.store, "status", dict(request_id="preview", input={}))
        self.assertEqual(preview["status"], "AVAILABLE")
        blocked = operations.prepare(self.store, "plan", dict(request_id="incomplete", input={}))
        before = self.store.snapshot()
        for tool, mode in (("eng_sk_execute", "full"), ("eng_sk_execute", "compact"), ("eng_sk_resume", "full")):
            with self.subTest(tool=tool, mode=mode):
                reply = self.mcp(tool, "preview", response_mode=mode)["result"]
                self.assertTrue(reply["isError"])
                value = reply["structuredContent"]
                self.assertEqual((value["status"], value["gap"]), ("BLOCKED", "prepared job unavailable"))
                self.assertIn("eng_sk execute OPERATION", value["next"])
                reply = self.mcp(tool, "incomplete", response_mode=mode)["result"]
                self.assertTrue(reply["isError"])
                value = reply["structuredContent"]
                self.assertEqual(value["status"], "BLOCKED")
                self.assertIn(blocked["next"], (value.get("next"), value.get("next_action")))
                self.assertIn("missing inputs: planning-case", json.dumps(value))
        self.assertEqual(self.mcp("eng_sk_status", "preview")["error"]["message"], "prepared job unavailable")
        self.assertEqual(self.store.snapshot(), before)

    def test_goal_names_a_registered_command_and_completes_the_independent_request(self):
        refs = []
        for operation, request in (
                ("status", dict(request_id="goal-status", input={})),
                ("fixture-conversion", dict(request_id="goal-value", input={"value": 2}, conditions=self.conditions))):
            filename = request["request_id"] + ".json"
            self.fixture.write(filename, dict(request, operation=operation))
            refs.append(dict(request_id=request["request_id"], path=filename, operation=operation,
                             input_digest=digest(request["input"]), request_digest=digest(request)))
        self.conversion("goal-value")
        operations.record_goal(self.store, dict(
            goal_id="command-goal", project=self.store.key, route_revision=1, artifact_revision="R1",
            targets=[dict(id="value", request_id="goal-value")], completion_criterion="complete the conversion",
            completion_checks=[dict(id="value-check", request_id="goal-value", check_id="result")],
            permitted_operations=["status", "fixture-conversion"], request_refs=refs, exceptions=[],
            owner_instruction_ref="operator:command-goal", preference="to_goal"))
        summary = operations.continue_goal(self.store, "goal-value")["goal_summary"]
        self.assertEqual([row["status"] for row in summary["completion_checks"]], ["PASS"])
        self.assertEqual([row["request_id"] for row in summary["blockers"]], ["goal-status"])
        self.assertIn("eng_sk execute status", summary["blockers"][0]["reason"])

    def test_goal_choices_use_pinned_project_and_knowledge_evidence(self):
        project_record = {"layout": {"method": "reuse"}}
        project_path = self.project / "decision.json"
        project_path.write_text(json.dumps(project_record), encoding="utf-8")
        project_path.chmod(0o600)
        project_pin = dict(kind="project", path=project_path.name, sha256=digest(project_path.read_bytes()),
                           field="layout.method", value="reuse")
        original_request = dict(request_id="choice-original", input={"value": 2, "method": "reuse"},
                                conditions=self.conditions)
        self.invoke("prepare", original_request, operation="fixture-conversion")
        with patch.object(registry, "invoke", wraps=registry.invoke) as worker:
            self.assertEqual(self.run_job("choice-original")["status"], "VERIFIED")
            knowledge = dict(kb="engineering", id="R-CHOICE", revision=3, obligation="choice-provision")
            evidence = dict(evidence_status="PASS", required_evidence=[dict(
                id="choice-provision", status="PASS", provisions=[dict(pin=knowledge)]
            )])
            refs = []
            requests = [
                ("choice-project-alias", "reuse"), ("choice-project-other", "recompute"),
                ("choice-kb-selected", "knowledge"), ("choice-kb-other", "unknown"),
            ]
            with patch.object(operations, "evidence", return_value=evidence):
                for request_id, method in requests:
                    request = dict(request_id=request_id, input={"value": 2, "method": method},
                                   conditions=self.conditions)
                    source = dict(request, operation="fixture-conversion")
                    filename = request_id + ".json"
                    (self.project / filename).write_text(json.dumps(source), encoding="utf-8")
                    prepared = self.invoke("prepare", request, operation="fixture-conversion")
                    self.assertIn(prepared["status"], {"PENDING", "VERIFIED"})
                    refs.append(dict(request_id=request_id, path=filename, operation="fixture-conversion",
                                     input_digest=digest(request["input"]), request_digest=digest(request)))
            goal = dict(
                goal_id="evidence-choice-goal", project=self.store.key, route_revision="route-1",
                artifact_revision="artifact-1", targets=[
                    dict(id="reused-output", request_id="choice-project-alias"),
                    dict(id="knowledge-output", request_id="choice-kb-selected"),
                ], completion_criterion="complete both evidence-selected methods", completion_checks=[
                    dict(id="reuse-result", request_id="choice-project-alias", check_id="result"),
                    dict(id="knowledge-result", request_id="choice-kb-selected", check_id="result"),
                ], permitted_operations=["fixture-conversion"], request_refs=refs, exceptions=[],
                owner_instruction_ref="operator:evidence-choice", preference="to_goal",
                decision_choices=[
                    dict(id="project-choice", request_ids=["choice-project-alias", "choice-project-other"],
                         field="method", value="reuse", evidence=[project_pin]),
                    dict(id="knowledge-choice", request_ids=["choice-kb-selected", "choice-kb-other"],
                         field="method", value="knowledge", evidence=[dict(kind="knowledge", **knowledge)]),
                ],
            )
            operations.record_goal(self.store, goal)
            result = operations.continue_goal(self.store, "choice-project-alias")
            self.assertEqual(result["goal_summary"]["status"], "complete")
            self.assertEqual([row["selected_request_id"] for row in result["goal_summary"]["choices"]],
                             ["choice-project-alias", "choice-kb-selected"])
            self.assertEqual(worker.call_count, 2)
            self.assertEqual(result["reuse"]["id"], "choice-original")

    def test_goal_choice_prefers_existing_artifact_digest(self):
        artifact = self.project / "kept.json"
        artifact.write_bytes(b'{"result":2}')
        artifact_digest = digest(artifact.read_bytes())
        selected = self.conversion("preserve-method", input={"value": 2, "method": "preserve"})
        self.assertEqual(selected["status"], "PENDING")
        self.assertEqual(self.run_job("preserve-method")["status"], "VERIFIED")
        other = self.conversion("replace-method", input={"value": 2, "method": "replace"})
        self.assertEqual(other["status"], "PENDING")
        refs = []
        for request_id, method in (("preserve-method", "preserve"), ("replace-method", "replace")):
            request = dict(request_id=request_id, input={"value": 2, "method": method}, conditions=self.conditions)
            filename = request_id + ".json"
            (self.project / filename).write_text(json.dumps(dict(request, operation="fixture-conversion")),
                                                 encoding="utf-8")
            refs.append(dict(request_id=request_id, path=filename, operation="fixture-conversion",
                             input_digest=digest(request["input"]), request_digest=digest(request)))
        pin_path = self.project / "preserve-decision.json"
        pin_path.write_text(json.dumps({"method": "preserve"}), encoding="utf-8")
        pin_path.chmod(0o600)
        goal = dict(
            goal_id="preserve-choice-goal", project=self.store.key, route_revision="route-1",
            artifact_revision="artifact-1", targets=[dict(id="kept-output", request_id="preserve-method")],
            completion_criterion="retain the current artifact", completion_checks=[
                dict(id="result-check", request_id="preserve-method", check_id="result")],
            permitted_operations=["fixture-conversion"], request_refs=refs, exceptions=[],
            owner_instruction_ref="operator:preserve-choice", preference="to_goal",
            decision_choices=[dict(
                id="preserve-current", request_ids=["preserve-method", "replace-method"],
                field="method", value="preserve", evidence=[dict(
                    kind="project", path=pin_path.name, sha256=digest(pin_path.read_bytes()),
                    field="method", value="preserve")],
                preserve_artifact=dict(path=artifact.name, sha256=artifact_digest),
            )],
        )
        operations.record_goal(self.store, goal)
        result = operations.continue_goal(self.store, "preserve-method")
        self.assertEqual(result["goal_summary"]["status"], "complete")
        self.assertEqual(result["goal_summary"]["choices"][0]["selected_request_id"], "preserve-method")
        self.assertEqual(digest(artifact.read_bytes()), artifact_digest)

    def test_goal_interpretive_choice_waits_for_pinned_coordinator_judgment(self):
        refs = []
        for request_id, method in (("g12-first", "first"), ("g12-second", "second"),
                                   ("g12-sibling", "sibling")):
            request = dict(request_id=request_id, input={"value": 2, "method": method},
                           conditions=self.conditions)
            self.invoke("prepare", request, operation="fixture-conversion")
            filename = request_id + ".json"
            (self.project / filename).write_text(json.dumps(dict(request, operation="fixture-conversion")),
                                                 encoding="utf-8")
            refs.append(dict(request_id=request_id, path=filename, operation="fixture-conversion",
                             input_digest=digest(request["input"]), request_digest=digest(request)))
        judgment = self.project / "g12-judgment.json"
        judgment.write_text(json.dumps({"selected_method": "first"}), encoding="utf-8")
        judgment.chmod(0o600)
        choice = dict(id="interpret-method", request_ids=["g12-first", "g12-second"],
                      field="method", value="first", evidence=[])
        goal = dict(
            goal_id="g12-goal", project=self.store.key, route_revision="route-1",
            artifact_revision="artifact-1", targets=[dict(id="sibling", request_id="g12-sibling")],
            completion_criterion="complete the sibling result and resolve the method interpretation",
            completion_checks=[dict(id="sibling-check", request_id="g12-sibling", check_id="result")],
            permitted_operations=["fixture-conversion"], request_refs=refs, exceptions=[],
            owner_instruction_ref="operator:g12-goal", preference="to_goal", decision_choices=[choice],
        )
        operations.record_goal(self.store, goal)
        first = operations.continue_goal(self.store, "g12-sibling")
        self.assertEqual(first["goal_summary"]["status"], "partial")
        self.assertIn("lacks a recorded criterion and evidence or authority",
                      first["goal_summary"]["blockers"][0]["reason"])
        self.assertEqual(self.store.snapshot()["jobs"]["g12-sibling"]["status"], "VERIFIED")
        choice["evidence"] = [dict(kind="project", path=judgment.name,
                                   sha256=digest(judgment.read_bytes()),
                                   field="selected_method", value="first")]
        operations.record_goal(self.store, goal)
        second = operations.continue_goal(self.store, "g12-sibling")
        self.assertEqual(second["goal_summary"]["status"], "complete")
        self.assertEqual(second["goal_summary"]["choices"][0]["selected_request_id"], "g12-first")

    def test_transient_failure_resumes_and_reasonless_recheck_is_rejected(self):
        self.conversion("transient")
        with patch.object(registry, "invoke", side_effect=OSError("temporary fixture dependency")):
            failed = self.run_job("transient")
        self.assertEqual(failed["status"], "FAILED")
        self.assertFalse(failed["stable_failure"])
        with self.assertRaises(ValueError):
            self.conversion("reasonless", recheck={"reason": "", "previous_request_id": "transient"})
        self.assertNotIn("reasonless", self.store.snapshot()["jobs"])
        recovered = self.run_job("transient")
        self.assertEqual(recovered["status"], "VERIFIED")
        self.assertEqual(recovered["fingerprint"], failed["fingerprint"])
        self.assertEqual(self.failed_recall("transient"), [("transient", "FAILED", "oserror", "VERIFIED")])

    def failed_recall(self, request_id):
        state = self.store.snapshot()
        scope = operations.job_recall_scope(state["jobs"][request_id])
        return [(row["reference"]["id"], row.get("failed_status"), row["failure_code"], row["status"])
                for row in operations.recall_projection(self.store, state, scope)["references"]
                if row["reference"]["kind"] == "failure"]

    def test_repaired_block_and_recovered_claim_stay_in_failure_recall(self):
        target = self.project / "late.json"
        target.write_text("{}", encoding="utf-8")
        blocked = self.conversion("late", output_path=target.name)
        self.assertEqual(blocked["status"], "BLOCKED")
        target.unlink()
        self.assertEqual(self.conversion("late", output_path=target.name)["status"], "PENDING")
        self.assertEqual(self.failed_recall("late"), [("late", "BLOCKED", "prepare_blocked", "PENDING")])

        self.conversion("stopped")
        with self.store.transaction() as state:
            state["jobs"]["stopped"]["status"] = "CLAIMED"
        self.invoke("recover", request_id="stopped")
        self.assertEqual(self.run_job("stopped")["status"], "VERIFIED")
        self.assertIn(("stopped", "INTERRUPTED", "INTERRUPTED", "VERIFIED"), self.failed_recall("stopped"))

    def test_interruption_and_uncertain_publication_recover_original_id(self):
        self.conversion("independent")
        independent = self.run_job("independent")
        for suffix, after_publish in (("before", False), ("after", True)):
            path = self.project / f"{suffix}.json"
            path.write_bytes(b'{"preserve": 1}')
            prior = digest(path.read_bytes())
            self.prepare_write(suffix, path.name, prior)
            publish = operations.publish_candidate

            def interrupt(target, publication):
                if after_publish:
                    publish(target, publication)
                raise OSError("synthetic acknowledgment failure")

            with patch.object(operations, "publish_candidate", side_effect=interrupt):
                interrupted = self.run_job(suffix)
            self.assertEqual(interrupted["status"], "INTERRUPTED")
            self.assertEqual(interrupted["publication"]["status"], "PREPARED")
            self.assertEqual(digest(path.read_bytes()), interrupted["publication"]["digest"] if after_publish else prior)
            self.assertEqual(self.run_job("independent"), independent)
            with self.store.transaction() as state:
                publication = state["jobs"][suffix]["publication"]
                fingerprint = publication["request_fingerprint"]
                publication["request_fingerprint"] = "0" * 64
            with (patch.object(registry, "invoke") as worker,
                  patch.object(operations, "publish_candidate") as publish):
                with self.assertRaisesRegex(ValueError, "prepared publication identity"):
                    self.run_job(suffix)
                worker.assert_not_called()
                publish.assert_not_called()
            self.assertEqual(digest(path.read_bytes()), interrupted["publication"]["digest"] if after_publish else prior)
            with self.store.transaction() as state:
                state["jobs"][suffix]["publication"]["request_fingerprint"] = fingerprint
            with patch.object(registry, "invoke") as worker:
                recovered = self.run_job(suffix)
                worker.assert_not_called()
            self.assertEqual(recovered["status"], "VERIFIED")
            self.assertEqual(recovered["fingerprint"], interrupted["fingerprint"])
            self.assertEqual(recovered["claim"], interrupted["claim"])
            self.assertEqual(digest(path.read_bytes()), recovered["output_digest"])

    def test_failed_publication_registration_discards_only_its_candidate(self):
        path = self.project / "registered.json"
        path.write_bytes(b'{"preserve": 1}')
        previous = path.read_bytes()
        unrelated = self.project / ".eng-sk-other.pending"
        unrelated.write_text("keep", encoding="utf-8")
        self.prepare_write("unregistered", path.name, digest(previous))
        save = state_module.save
        failed = []

        def fail_registration(target, data):
            if not failed and b'"PREPARED"' in data:
                failed.append(target)
                raise OSError("synthetic journal failure")
            save(target, data)

        with patch.object(state_module, "save", side_effect=fail_registration):
            result = self.run_job("unregistered")
        self.assertEqual(result["status"], "QUARANTINED")
        self.assertEqual(path.read_bytes(), previous)
        self.assertEqual(list(self.project.glob("*.pending")), [unrelated])
        self.assertEqual(self.store.snapshot()["quarantine"][-1]["result"], {"result": 2})

    def fail_journal_once(self, marker):
        """Run with one failed journal write, at the first write that holds the marker."""
        save = state_module.save
        failed = []

        def fail(target, data):
            if not failed and marker in data:
                failed.append(target)
                raise OSError("synthetic journal failure")
            save(target, data)

        return patch.object(state_module, "save", side_effect=fail)

    def test_journal_failure_after_the_worker_resumes_under_the_same_request(self):
        for ident, marker in (("read-only", b'"output_digest"'), ("write", b'"PREPARED"')):
            path = self.project / "write.json"
            if ident == "write":
                self.prepare_write(ident, path.name)
            else:
                self.conversion(ident)
            with self.fail_journal_once(marker):
                result = self.run_job(ident)
            self.assertEqual(result["status"], "QUARANTINED", ident)
            control = self.invoke("status", request_id=ident, detail="task", since=None, reference=None)["control"]
            self.assertEqual(control["command"], f"eng_sk resume {ident}")
            with patch.object(registry, "invoke") as worker:
                with self.assertRaisesRegex(ValueError, "current state"):
                    operations.run(self.store, ident)
                worker.assert_not_called()
            publish = operations.publish_candidate
            with patch.object(operations, "publish_candidate", side_effect=publish) as published, \
                    patch.object(registry, "invoke", side_effect=registry.invoke) as worker:
                resumed = self.run_job(ident)
                again = self.run_job(ident)
            self.assertEqual((resumed["status"], again["status"]), ("VERIFIED", "VERIFIED"), ident)
            worker.assert_called_once()
            self.assertEqual(published.call_count, 1 if ident == "write" else 0)
            self.assertEqual(resumed["request_id"], ident)
            self.assertNotIn("quarantine_cause", resumed)
            self.assertIn((ident, "QUARANTINED", "oserror", "VERIFIED"), self.failed_recall(ident))
        self.assertEqual(json.loads(path.read_bytes()), {"result": 2})
        self.assertEqual(list(self.project.glob("*.pending")), [])

    def test_journal_failure_resume_checks_authority_target_and_evidence_again(self):
        self.install_helper("searched", self.conditions, {"value": 2}, require_search=True)

        def record(revision):
            return dict(lookup=dict(sources=["local"]), search=dict(
                outcome="complete", sources=[dict(kb="local", revision=revision, outcome="complete")],
                matches=[dict(id="m")]))

        request = dict(request_id="changed-evidence", input={"value": 2}, conditions=self.conditions,
                       output_path="changed-evidence.json")
        with patch.object(operations, "evidence", return_value=record("A")):
            self.assertEqual(self.invoke("prepare", request, operation="searched")["status"], "PENDING")
            with self.fail_journal_once(b'"PREPARED"'):
                self.assertEqual(self.run_job("changed-evidence")["status"], "QUARANTINED")
        for ident in ("withdrawn", "changed-target", "late-withdrawal"):
            path = self.project / f"{ident}.json"
            self.prepare_write(ident, path.name)
            with self.fail_journal_once(b'"PREPARED"'):
                self.assertEqual(self.run_job(ident)["status"], "QUARANTINED")
        withdraw = lambda ident: self.fixture.event(
            "local", "withdraw-" + ident, "withdraw", authorization_event_id="auth-" + ident)

        (self.project / "changed-target.json").write_bytes(b'{"other": 1}')
        with patch.object(registry, "invoke") as worker:
            with self.assertRaisesRegex(ValueError, "stale output approval"):
                self.run_job("changed-target")
            with patch.object(operations, "evidence", return_value=record("B")):
                changed = self.run_job("changed-evidence")
            self.assertEqual((changed["status"], changed["gap"]), ("FAILED", "required knowledge changed"))
            worker.assert_not_called()

        def late(snapshot, inputs):
            withdraw("late-withdrawal")
            return {"result": 2}

        with patch.object(registry, "invoke", side_effect=late):
            withdrawn = self.run_job("late-withdrawal")
            self.assertEqual(withdrawn["status"], "QUARANTINED")
            self.assertEqual(withdrawn["gap"], "execution authorization unavailable or withdrawn")
        withdraw("withdrawn")
        with patch.object(registry, "invoke") as worker:
            with self.assertRaisesRegex(ValueError, "current state"):
                self.run_job("late-withdrawal")
            with self.assertRaisesRegex(ValueError, "authorization"):
                self.run_job("withdrawn")
            worker.assert_not_called()
        for ident in ("withdrawn", "changed-evidence", "late-withdrawal"):
            self.assertFalse((self.project / f"{ident}.json").exists())
        self.assertEqual((self.project / "changed-target.json").read_bytes(), b'{"other": 1}')

    def test_goal_resumes_a_journal_failure_only_on_explicit_resume(self):
        self.conversion("goal-journal")
        request = dict(request_id="goal-journal", input={"value": 2}, conditions=self.conditions)
        path = self.project / "goal-journal.json"
        path.write_text(json.dumps(dict(request, operation="fixture-conversion")), encoding="utf-8")
        operations.record_goal(self.store, dict(
            goal_id="journal-goal", project=self.store.key, route_revision="route-1",
            artifact_revision="artifact-1", targets=[dict(id="target", request_id="goal-journal")],
            completion_criterion="verified conversion", completion_checks=[dict(id="result", request_id="goal-journal")],
            permitted_operations=["fixture-conversion"], request_refs=[dict(
                request_id="goal-journal", path=path.name, operation="fixture-conversion",
                input_digest=digest(request["input"]), request_digest=digest(request))],
            exceptions=[], owner_instruction_ref="operator:journal-goal", preference="to_goal"))
        with self.fail_journal_once(b'"output_digest"'):
            operations.continue_goal(self.store, "goal-journal")
        status = lambda: self.store.snapshot()["jobs"]["goal-journal"]["status"]
        self.assertEqual(status(), "QUARANTINED")
        operations.continue_goal(self.store, "goal-journal")
        self.assertEqual(status(), "QUARANTINED")
        operations.continue_goal(self.store, "goal-journal", resume=True)
        self.assertEqual(status(), "VERIFIED")

    def test_registered_candidate_survives_a_failure_after_the_journal_write(self):
        self.prepare_write("registered", "kept.json")
        save = state_module.save
        failed = []

        def fail_after_write(target, data):
            save(target, data)
            if not failed and b'"PREPARED"' in data:
                failed.append(target)
                raise OSError("synthetic directory sync failure")

        with patch.object(state_module, "save", side_effect=fail_after_write):
            interrupted = self.run_job("registered")
        self.assertEqual(interrupted["status"], "INTERRUPTED")
        self.assertEqual([item.name for item in self.project.glob("*.pending")],
                         [interrupted["publication"]["candidate"]])
        with patch.object(registry, "invoke") as worker:
            self.assertEqual(self.run_job("registered")["status"], "VERIFIED")
            worker.assert_not_called()
        self.assertEqual(list(self.project.glob("*.pending")), [])

    def test_two_ids_interleave_and_only_first_publisher_updates_target(self):
        path = self.project / "race.json"
        path.write_bytes(b'{"before": 1}')
        previous = digest(path.read_bytes())
        self.prepare_write("slow", path.name, previous, {"value": 3})
        self.prepare_write("fast", path.name, previous, {"value": 4})

        def worker(snapshot, inputs):
            if inputs["value"] == 3:
                self.assertEqual(self.run_job("fast")["status"], "VERIFIED")
            return {"result": inputs["value"]}

        with patch.object(registry, "invoke", side_effect=worker) as calls:
            slow = self.run_job("slow")
        self.assertEqual(calls.call_count, 2)
        self.assertEqual(slow["status"], "QUARANTINED")
        self.assertEqual(json.loads(path.read_bytes()), {"result": 4})
        self.assertEqual(self.store.snapshot()["quarantine"][-1]["result"], {"result": 3})

    def test_same_bytes_from_another_writer_are_not_receipt(self):
        self.prepare_write("candidate", "same.json")
        path = self.project / "same.json"
        path.write_bytes(encode({"result": 2}))
        with patch.object(registry, "invoke") as worker:
            with self.assertRaisesRegex(ValueError, "stale output approval"):
                self.run_job("candidate")
            worker.assert_not_called()
        self.assertEqual(path.read_bytes(), encode({"result": 2}))

    def test_authorized_matching_output_uses_existing_bytes_without_staging(self):
        path = self.project / "already-matching.json"
        existing = encode({"result": 2})
        path.write_bytes(existing)
        expected = digest({"result": 2})
        ref = self.authorize_measure("matching-output", path.name, expected,
                                     output_digest=expected)
        prepared = self.governed("matching-output", ref, path.name, previous_digest=expected)
        self.assertEqual(prepared["status"], "PENDING")

        with patch.object(operations, "stage_publication") as stage:
            result = self.run_job("matching-output")

        self.assertEqual(result["status"], "VERIFIED")
        self.assertEqual(result["publication"]["disposition"], "MATCHED_EXISTING")
        self.assertEqual(result["publication"]["digest"], expected)
        self.assertEqual(path.read_bytes(), existing)
        stage.assert_not_called()

    def test_goal_retries_validated_search_cursor_once_and_keeps_blocked_sibling_runnable(self):
        refs = []
        for request_id in ("cursor-blocked", "cursor-sibling"):
            prepared = self.conversion(request_id)
            request = prepared["request"]
            filename = request_id + ".json"
            (self.project / filename).write_text(
                json.dumps(dict(request, operation="fixture-conversion")), encoding="utf-8")
            refs.append(dict(request_id=request_id, path=filename, operation="fixture-conversion",
                             input_digest=digest(request["input"]), request_digest=digest(request)))

        cursor_arguments = dict(sources=["fixture"], query="fixture evidence", offset=5,
                                snapshot="fixture-snapshot")
        prior_arguments = dict(sources=["fixture"], query="fixture evidence", offset=0)
        evidence = dict(required_evidence=[dict(
            id="fixture-requirement", status="INCOMPLETE",
            next_lookup=dict(tool="search_kbs", arguments=cursor_arguments),
            attempts=[dict(
                method="provision", arguments=prior_arguments, coverage_complete=True,
                page=dict(has_more=True, offset=0, next_offset=5, snapshot="fixture-snapshot"),
                sources=[dict(kb="fixture", revision="R1", outcome="complete")],
            )],
        )])
        with self.store.transaction() as state:
            blocked = state["jobs"]["cursor-blocked"]
            blocked.update(status="BLOCKED", gap="fixture evidence remains incomplete", evidence=evidence,
                           evidence_contract_digest="fixture-contract",
                           evidence_receipt_digest=digest(evidence))

        goal = dict(
            goal_id="cursor-continuation-goal", project=self.store.key, route_revision="route-1",
            artifact_revision="artifact-1",
            targets=[dict(id="blocked-target", request_id="cursor-blocked"),
                     dict(id="sibling-target", request_id="cursor-sibling")],
            completion_criterion="continue an eligible evidence lookup and its independent sibling",
            completion_checks=[dict(id="blocked-check", request_id="cursor-blocked", check_id="result"),
                               dict(id="sibling-check", request_id="cursor-sibling", check_id="result")],
            permitted_operations=["fixture-conversion"], request_refs=refs, exceptions=[],
            owner_instruction_ref="operator:cursor-continuation-goal", preference="to_goal",
        )
        operations.record_goal(self.store, goal)

        original_prepare = self.store.snapshot()["jobs"]["cursor-blocked"]
        run_calls = []

        def fake_run(store, ident, **kwargs):
            run_calls.append(ident)
            result = dict(request_id=ident, status="VERIFIED", result={"result": 2},
                          output_digest=digest({"result": 2}), checks=["result"])
            with store.transaction() as state:
                state["jobs"][ident].update(result)
            return result

        with patch.object(operations, "prepare", return_value=original_prepare) as prepare, \
                patch.object(operations, "run", side_effect=fake_run) as run:
            result = operations.continue_goal(self.store, "cursor-blocked")

        prepare.assert_called_once_with(self.store, "fixture-conversion", original_prepare["request"])
        self.assertEqual(run_calls, ["cursor-sibling"])
        self.assertEqual(run.call_count, 1)
        self.assertEqual(self.store.snapshot()["jobs"]["cursor-blocked"]["status"], "BLOCKED")
        self.assertEqual(self.store.snapshot()["jobs"]["cursor-sibling"]["status"], "VERIFIED")
        self.assertIn("cursor-blocked", [row["request_id"] for row in result["goal_summary"]["blockers"]])

    def test_byte_check_and_feature_limit_are_read_only(self):
        path = self.project / "artifact.json"
        path.write_bytes(b'{"ok": true}')
        journal = self.store.base / "state.json"
        before = journal.read_bytes()
        for filename, pin, expected in ((path.name, digest(path.read_bytes()), "PASS"),
                                        (path.name, "1" * 64, "FAIL"),
                                        ("missing.json", "1" * 64, "UNKNOWN")):
            with patch.object(registry, "invoke") as worker:
                reply = self.invoke("prepare", dict(request_id="bytes", input=dict(path=filename, sha256=pin)),
                                    operation="verify-bytes")
                worker.assert_not_called()
            self.assertEqual(reply["status"], expected)
            self.assertNotIn("assessment", reply)
        measurement = dict(object="fixture", paired_revision="A/B", view="orthographic",
                           units="mm", datum="centerline", frame="local", feature="bore",
                           comparison_scope="diameter", intended_claim="dimensional agreement", delta=0.576)
        data = {"measurement": measurement}
        options = dict(operation="compare-measurement")
        result = self.invoke("prepare", dict(request_id="compare", input=data), **options)
        self.assertEqual((result["delta"], result["limit"]), (0.576, "UNDEFINED"))
        self.assertNotIn("limit_diagnostic", result)
        incomplete_measurement = self.invoke(
            "prepare", dict(request_id="compare", input={"measurement": {"delta": 0.576}}), **options
        )
        self.assertEqual(incomplete_measurement["limit"], "UNDEFINED")
        self.assertEqual(incomplete_measurement["limit_diagnostic"]["failure_code"],
                         "measurement-identity-incomplete")
        self.assertEqual(incomplete_measurement["limit_diagnostic"]["actual"], {
            "missing": list(planning.COMPARISON_FIELDS), "malformed": []
        })
        for invalid_delta in (None, "0.576", float("nan"), float("inf"), True):
            invalid_measurement = dict(measurement, delta=invalid_delta)
            invalid_result = self.invoke(
                "prepare", dict(request_id="compare", input={"measurement": invalid_measurement}), **options
            )
            self.assertEqual(invalid_result["status"], "UNAVAILABLE")
            self.assertIsNone(invalid_result["delta"])
            self.assertEqual(invalid_result["limit_diagnostic"]["failure_code"],
                             "invalid-measurement-delta")
        malformed_measurement = dict(measurement, frame=" ")
        malformed_result = self.invoke(
            "prepare", dict(request_id="compare", input={"measurement": malformed_measurement}), **options
        )
        self.assertEqual(malformed_result["limit_diagnostic"]["actual"], {
            "missing": [], "malformed": ["frame"]
        })
        missing_pin = self.invoke(
            "prepare", dict(request_id="compare", input=dict(data, limit_reference={})), **options
        )
        self.assertEqual(missing_pin["limit"], "UNDEFINED")
        self.assertEqual(missing_pin["limit_diagnostic"]["failure_code"], "incomplete-limit-reference")
        self.assertEqual(missing_pin["limit_diagnostic"]["failed_step"], "validate-reference")
        invalid_digest_limit = dict(measurement, id="limit-1", limit=0.5, disposition="approved")
        self.fixture.write("limit.json", invalid_digest_limit)
        bad_digest = self.invoke(
            "prepare", dict(request_id="compare", input=dict(
                data, limit_reference=dict(id="limit-1", path="limit.json", sha256="1" * 64))), **options
        )
        self.assertEqual(bad_digest["limit"], "UNDEFINED")
        self.assertEqual(bad_digest["limit_diagnostic"]["failure_code"], "limit-record-digest-mismatch")
        malformed_limit = dict(measurement, id="limit-1", limit=0.5, disposition="approved", frame=None)
        self.fixture.write("limit.json", malformed_limit)
        bad_limit_identity = self.invoke(
            "prepare", dict(request_id="compare", input=dict(
                data, limit_reference=dict(id="limit-1", path="limit.json", sha256=digest(malformed_limit)))),
            **options
        )
        self.assertEqual(bad_limit_identity["limit_diagnostic"]["actual"], {
            "missing": [], "malformed": ["frame"]
        })
        malformed_source = dict(measurement, locator="fixture:1", frame=None, limit=0.5)
        malformed_limit = dict(measurement, id="limit-1", limit=0.5, disposition="proposed",
                               source=dict(path="source.json", sha256=digest(malformed_source), locator="fixture:1"))
        self.fixture.write("source.json", malformed_source)
        self.fixture.write("limit.json", malformed_limit)
        bad_source_identity = self.invoke(
            "prepare", dict(request_id="compare", input=dict(
                data, limit_reference=dict(id="limit-1", path="limit.json", sha256=digest(malformed_limit)))),
            **options
        )
        self.assertEqual(bad_source_identity["limit_diagnostic"]["failure_code"],
                         "limit-source-identity-incomplete")
        self.assertEqual(bad_source_identity["limit_diagnostic"]["actual"], {
            "missing": [], "malformed": ["frame"]
        })
        for key in (*planning.COMPARISON_FIELDS, None):
            with self.subTest(changed_comparison_field=key):
                limit = dict(measurement, id="limit-1", limit=0.5, disposition="approved")
                if key is not None:
                    limit[key] = "different"
                self.fixture.write("limit.json", limit)
                pin = dict(id="limit-1", path="limit.json", sha256=digest(limit))
                data["limit_reference"] = pin
                result = self.invoke("prepare", dict(request_id="compare", input=data), **options)
                self.assertEqual(result.get("assessment"), "FAIL" if key is None else None)
                self.assertEqual(result["limit"], 0.5 if key is None else "UNDEFINED")
                self.assertEqual(result["delta"], 0.576)
                if key is None:
                    self.assertNotIn("limit_diagnostic", result)
                else:
                    self.assertEqual(result["limit_diagnostic"]["failure_code"], "incompatible-limit-scope")
                    self.assertIn(key, result["limit_diagnostic"]["actual"])
        original = dict(measurement, locator="fixture:1", limit=0.5)
        self.fixture.write("source.json", original)
        sourced = dict(measurement, id="limit-1", limit=0.5, disposition="proposed",
                       source=dict(path="source.json", sha256=digest(original), locator="fixture:1"))
        self.fixture.write("limit.json", sourced)
        data["limit_reference"] = dict(id="limit-1", path="limit.json", sha256=digest(sourced))
        verified = self.invoke("prepare", dict(request_id="compare", input=data), **options)
        self.assertEqual((verified["delta"], verified["units"], verified["limit"], verified["assessment"]),
                         (0.576, "mm", 0.5, "FAIL"))
        self.assertEqual(journal.read_bytes(), before)

    def test_worker_handoff_reports_blocked_ready_and_endpoint_without_dispatch(self):
        phases = [
            dict(stage_fixtures.stage("first", "Compare fixture", "comparison"), operation="measure"),
            dict(stage_fixtures.stage("next", "Record final check", "final", prerequisites=["first"]),
                 operation="measure"),
        ]
        definition = stage_fixtures.case(
            [stage_fixtures.route("next-route", "procedure", "final", phases)], outcome="final",
        )
        definition["request_id"] = "next-case"
        self.fixture.write("next-case.json", definition)
        planned = self.invoke("plan", definition, case=None)
        route = next(row for row in planned["alternatives"] if row["id"] == "next-route")
        first = dict(project="fixture", route_id="next-route", route_revision=1,
                     artifact_revision="R1", stage_id="first", scope=self.fixture.scope)
        self.invoke("decide", dict(first, event_id="next-choice", disposition="choose", case="next-case.json",
                                   plan_digest=planned["digest"], route_digest=route["digest"]))
        self.invoke("decide", dict(first, event_id="auth-first", disposition="authorize",
                                   operation="measure", request_id="first",
                                   input_digest=digest(self.fixture.sample), effects=[]))
        pins = {key: first[key] for key in operations.STAGE_FIELDS}
        request = dict(request_id="first", input=self.fixture.sample, conditions=self.conditions,
                       stage_ref=dict(pins, authorization_event_id="auth-first"))
        result = self.invoke("execute", request, operation="measure")
        self.assertEqual(result["next_stage"]["status"], "BLOCKED")
        self.assertEqual(result["next_stage"]["blockers"][0]["stage"], "next")
        self.assertEqual(result["next_stage"]["blockers"][0]["reason"], "current authorization required")
        with patch.object(registry, "invoke") as worker:
            proposal = self.invoke("plan", definition, case=None)
            self.assertIn("next", [stage["id"] for alternative in proposal["alternatives"]
                                   for stage in alternative["stages"]])
            status = self.invoke("status", request_id="first", detail="task", since=None, reference=None)
            self.assertEqual(status["control"], result["next_stage"])
            worker.assert_not_called()
        self.assertNotIn("next", self.store.snapshot()["jobs"])
        self.invoke("decide", dict(first, stage_id="next", event_id="auth-next", disposition="authorize",
                                   operation="measure", request_id="next",
                                   input_digest=digest(self.fixture.sample), effects=[]))
        with patch.object(registry, "invoke") as worker:
            status = self.invoke("status", request_id="first", detail="task", since=None, reference=None)
            worker.assert_not_called()
        self.assertEqual(status["control"]["status"], "READY")
        self.assertEqual(status["control"]["request_id"], "next")
        self.assertNotIn("next", self.store.snapshot()["jobs"])
        next_request = dict(request, request_id="next",
                            stage_ref=dict(pins, stage_id="next", authorization_event_id="auth-next"))
        final = self.invoke("execute", next_request, operation="measure")
        self.assertEqual(final["next_stage"]["status"], "ENDPOINT")
        self.assertEqual(final["next_stage"]["stop_point"], phases[1]["stop_condition"])

    def test_through_stage_holds_only_dependent_branch_and_independent_stage_runs(self):
        phases = [
            dict(stage_fixtures.stage("first", "Resolve fixture conflict", "comparison"), operation="measure"),
            dict(stage_fixtures.stage("through", "Record provisional check", "check",
                                      prerequisites=["first"]), operation="measure"),
            dict(stage_fixtures.stage("independent", "Measure separate branch", "separate"),
                 operation="measure"),
            dict(stage_fixtures.stage("after", "Publish final output", "final",
                                      prerequisites=["through", "independent"]), operation="measure"),
        ]
        definition = stage_fixtures.case(
            [stage_fixtures.route("through-route", "procedure", "final", phases)], outcome="final")
        definition["request_id"] = "through-case"
        self.fixture.write("through-case.json", definition)
        planned = self.invoke("plan", definition, case=None)
        route = next(row for row in planned["alternatives"] if row["id"] == "through-route")
        base = dict(project="fixture", route_id="through-route", route_revision=1,
                    artifact_revision="R1", stage_id="first", scope=self.fixture.scope)
        self.invoke("decide", dict(base, event_id="through-choice", disposition="choose",
                                    case="through-case.json", plan_digest=planned["digest"],
                                    route_digest=route["digest"]))
        refs = []
        for stage_id in ("first", "through", "after", "independent"):
            ident = "through-" + stage_id
            stage_base = dict(base, stage_id=stage_id)
            pins = {key: stage_base[key] for key in operations.STAGE_FIELDS}
            request = dict(request_id=ident, input=self.fixture.sample, conditions=self.conditions,
                           stage_ref=pins)
            with self.store.transaction() as state:
                state["jobs"][ident] = dict(
                    request_id=ident, operation="measure", status="PENDING", session=self.store.session,
                    actor=self.store.actor, project=self.store.key, request=request,
                    input_digest=digest(request["input"]), stage_ref=pins,
                    fingerprint=digest(request), conditions=self.conditions)
            filename = ident + ".json"
            (self.project / filename).write_text(json.dumps(dict(request, operation="measure")),
                                                 encoding="utf-8")
            refs.append(dict(request_id=ident, path=filename, operation="measure", stage_id=stage_id,
                             input_digest=digest(request["input"]), request_digest=digest(request)))
        goal = dict(
            goal_id="through-goal", project=self.store.key, route_revision=1, artifact_revision="R1",
            targets=[dict(id="after-target", stage_id="after"),
                     dict(id="independent-target", stage_id="independent")],
            completion_criterion="reach the named provisional endpoint and run the separate branch",
            completion_checks=[dict(id="after-check", request_id="through-after", check_id="result")],
            permitted_operations=["measure"], request_refs=refs, exceptions=[],
            owner_instruction_ref="operator:through-goal", preference="to_goal",
        )
        operations.record_goal(self.store, goal)
        projection = dict(id="through-conflict", decision_required=False, permitted_endpoint="through_stage",
                          endpoint_stage_id="through", selected="receipt-first", selected_outcome={"result": {"x": 1}})
        conflict_lookup = lambda store, state, job: projection if job["request_id"] == "through-first" else None
        calls = []
        def fake_run(store, ident, **kwargs):
            calls.append(ident)
            return dict(request_id=ident, status="VERIFIED")
        with patch.object(operations, "current_job_conflict", side_effect=conflict_lookup), \
                patch.object(operations, "run", side_effect=fake_run):
            result = operations.continue_goal(self.store, "through-first")
        self.assertIn("through-through", calls)
        self.assertIn("through-independent", calls)
        self.assertNotIn("through-after", calls)
        self.assertEqual(self.store.snapshot()["jobs"]["through-through"]["provisional_dependencies"][0][
            "endpoint_stage_id"], "through")
        self.assertIn("exceeds through_stage endpoint through",
                      next(row["reason"] for row in result["goal_summary"]["blockers"]
                           if row["request_id"] == "through-after"))

    def test_narrow_dependency_impact_and_coverage_recovery(self):
        self.conversion("independent-impact")
        independent = self.run_job("independent-impact")
        source = dict(kb="fixture", id="root", revision=1)
        dependent = dict(kb="fixture", id="dependent", revision=2)
        artifact = {"sha256": "1" * 64}
        choice = {"decision_id": "choice", "decision_revision": 1}
        separate = dict(kb="other", id="root", revision=1)
        evidence = dict(source=source, dependent=dependent, artifact=artifact,
                        choice=choice, separate=separate)
        graph = dict(stages=[
            dict(id="finish", required_observations=["choice"], prerequisites=["detail", "side"]),
            dict(id="detail", required_observations=["dependent", "artifact"], prerequisites=["base"]),
            dict(id="side", required_observations=[], prerequisites=["base"]),
            dict(id="base", required_observations=["source"], prerequisites=[]),
            dict(id="independent", required_observations=["separate"], prerequisites=[]),
        ])
        for outcome, expected in (("partial", "UNKNOWN"), ("complete", "REOPEN")):
            impact = dict(result=dict(root=source, dependents=[dependent], outcome=outcome))
            observed = planning.affected_stages(graph, evidence, [source], [impact])
            self.assertEqual([(row["stage"], row["status"]) for row in observed],
                             [("base", expected), ("detail", expected), ("side", expected), ("finish", expected)])
            with patch.object(registry, "invoke") as worker:
                self.assertEqual(self.run_job("independent-impact"), independent)
                worker.assert_not_called()
        self.assertEqual([row["stage"] for row in planning.affected_stages(graph, evidence, [artifact])],
                         ["detail", "finish"])
        self.assertEqual([row["stage"] for row in planning.affected_stages(graph, evidence, [choice])], ["finish"])
        for field, value in (("kb", "another-alias"), ("id", "another-record"), ("revision", 2)):
            with self.subTest(changed_pin=field):
                changed = dict(source, **{field: value})
                self.assertEqual(planning.affected_stages(graph, evidence, [changed]), [])
                rebound = dict(evidence, source=changed)
                self.assertEqual([row["stage"] for row in planning.affected_stages(graph, rebound, [changed])],
                                 ["base", "detail", "side", "finish"])
        path_pin = {"path": "evidence/source.json", "unknown": True,
                    "failure_code": "prior-digest-missing", "observed_revision": "R2"}
        path_graph = dict(stages=[
            dict(id="path-stage", required_observations=["path"], prerequisites=[]),
            dict(id="unrelated", required_observations=["separate"], prerequisites=[]),
        ])
        path_rows = planning.affected_stages(path_graph, {"path": path_pin, "separate": separate},
                                             [path_pin])
        self.assertEqual([(row["stage"], row["status"]) for row in path_rows],
                         [("path-stage", "UNKNOWN")])
        self.assertEqual(path_rows[0]["causes"][0]["observed_revision"], "R2")
        last = dict(kb="fixture", id="last", revision=3)
        reverse_edges = [
            dict(root=dependent, dependents=[last], outcome="complete"),
            dict(root=source, dependents=[dependent], outcome="complete"),
        ]
        graph["stages"].append(dict(id="linked", required_observations=["last"], prerequisites=[]))
        evidence["last"] = last
        for edges in (reverse_edges, list(reversed(reverse_edges))):
            self.assertEqual([row["stage"] for row in planning.affected_stages(graph, evidence, [source], edges)],
                             ["base", "detail", "side", "finish", "linked"])


if __name__ == "__main__":
    unittest.main()
