"""Source qualification for execution scope and result reuse."""

import io
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from harness import action_mcp, cli, operations, planning, registry
from harness.state import digest, encode
import test_stage_decisions as stage_fixtures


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

    def mcp(self, tool, request_id):
        messages = [
            dict(jsonrpc="2.0", id=1, method="initialize"),
            dict(jsonrpc="2.0", method="notifications/initialized"),
            dict(jsonrpc="2.0", id=2, method="tools/call",
                 params=dict(name=tool, arguments=dict(request_id=request_id))),
        ]
        lines = "".join(json.dumps(message) + "\n" for message in messages)
        output = io.StringIO()
        with patch("sys.stdin", io.StringIO(lines)), patch("sys.stdout", output):
            action_mcp.serve(self.store)
        return json.loads(output.getvalue().splitlines()[-1])

    def test_exact_write_permission_and_stopped_queue(self):
        target = self.project / "guarded.json"
        target.write_bytes(b'{"before": true}')
        previous = digest(target.read_bytes())
        ref = self.authorize_measure("guarded", target.name, previous)
        with self.assertRaisesRegex(ValueError, "authorized target"):
            self.governed("guarded", ref, "wrong.json", previous_digest=previous)
        with self.assertRaisesRegex(ValueError, "previous digest"):
            self.governed("guarded", ref, target.name)
        job = self.governed("guarded", ref, target.name, previous_digest=previous)
        self.assertEqual(job["status"], "PENDING")
        options = dict(request_id="guarded", detail="task", since=None, reference=None)
        before = (self.store.base / "state.json").read_bytes()
        self.assertEqual(self.invoke("status", **options)["control"]["command"], "eng_sk cancel guarded")
        self.assertEqual((self.store.base / "state.json").read_bytes(), before)
        self.fixture.event("local", "stop-queued", "stop")
        stopped = self.invoke("status", **options)
        self.assertEqual(stopped["control"]["command"], "eng_sk decide")
        with patch.object(registry, "invoke") as worker:
            with self.assertRaisesRegex(ValueError, "stop|execution authorization|cancellation requested"):
                self.run_job("guarded")
            denied = self.mcp("eng_sk_execute", "guarded")
            self.assertRegex(denied["error"]["message"], "stop|execution authorization|cancellation requested")
            worker.assert_not_called()
        self.assertEqual(digest(target.read_bytes()), previous)
        self.assertFalse((self.project / "wrong.json").exists())
        self.assertEqual(self.conversion("independent")["status"], "PENDING")
        self.assertEqual(self.run_job("independent")["status"], "VERIFIED")

    def test_governed_write_without_output_authority_cannot_dispatch(self):
        ref = self.fixture.authorize("local", "measure", "unbound")
        self.assertEqual(self.governed("unbound", ref, "unbound.json")["status"], "PENDING")
        with patch.object(registry, "invoke") as worker:
            with self.assertRaisesRegex(ValueError, "explicit authorization"):
                self.run_job("unbound")
            worker.assert_not_called()
        self.assertFalse((self.project / "unbound.json").exists())
        self.assertEqual(self.prepare_write("bound", "bound.json")["status"], "PENDING")
        self.assertEqual(self.run_job("bound")["status"], "VERIFIED")

    def test_wrong_output_digest_and_indirect_path_are_blocked(self):
        real = self.project / "actual.json"
        real.write_bytes(b'{"keep": 1}')
        alias = self.project / "alias.json"
        ref = self.authorize_measure("alias-write", alias.name)
        self.assertEqual(self.governed("alias-write", ref, alias.name)["status"], "PENDING")
        alias.symlink_to(real.name)
        with self.assertRaisesRegex(ValueError, "direct project JSON"):
            self.authorize_measure("indirect", alias.name, digest(real.read_bytes()))
        with patch.object(registry, "invoke") as worker:
            with self.assertRaisesRegex(ValueError, "direct project JSON"):
                self.run_job("alias-write")
            worker.assert_not_called()
        ref = self.authorize_measure("wrong-digest", real.name, digest(real.read_bytes()), "1" * 64)
        self.assertEqual(self.governed("wrong-digest", ref, real.name,
                                      previous_digest=digest(real.read_bytes()))["status"], "PENDING")
        result = self.run_job("wrong-digest")
        self.assertEqual(result["status"], "QUARANTINED")
        self.assertIn("authorized digest", result["gap"])
        self.assertEqual(real.read_bytes(), b'{"keep": 1}')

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

        def evidence(revision):
            return dict(lookup={"sources": ["fixture"]},
                        search=dict(outcome="complete", matches=[{"id": "pin"}],
                                    sources=[dict(kb="fixture", revision=revision)]))

        with patch.object(operations, "evidence", return_value=evidence("rev-1")):
            self.assertEqual(self.invoke("execute", request, operation="fixture-evidence")["status"], "VERIFIED")
            self.assertEqual(self.invoke("execute", alias, operation="fixture-evidence")["reuse"]["id"], "first")
        with (patch.object(operations, "evidence", return_value=evidence("rev-2")) as reader,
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

    def test_reuses_success_and_conflicts_on_same_id(self):
        self.assertEqual(self.prepare_write("original", "result.json")["status"], "PENDING")
        with patch.object(registry, "invoke", wraps=registry.invoke) as worker:
            result = self.run_job("original")
            self.assertEqual(result["status"], "VERIFIED")
            self.assertEqual(self.run_job("original"), result)
            repeat = self.prepare_write("repeat", "result.json", result["output_digest"])
            self.assertEqual(repeat["reuse"]["id"], "original")
            self.assertEqual(self.run_job("repeat")["receipt"]["output_digest"], result["output_digest"])
            worker.assert_called_once()
        with self.assertRaisesRegex(ValueError, "request ID conflict"):
            self.conversion("original", input={"value": 3})
        self.assertEqual(self.prepare_write("new-target", "separate.json")["status"], "PENDING")
        with patch.object(registry, "invoke", wraps=registry.invoke) as worker:
            new = self.run_job("new-target")
            self.assertEqual(new["status"], "VERIFIED")
            worker.assert_called_once()

    def test_stable_failure_reuses_receipt_and_authorized_recheck(self):
        self.conversion("failed")
        with patch.object(registry, "invoke", side_effect=ValueError("stable fixture cause")) as worker:
            failed = self.run_job("failed")
            self.assertEqual(failed["status"], "FAILED")
            self.assertEqual(self.run_job("failed")["gap"], "stable fixture cause")
            repeated = self.conversion("repeat-failure")
            self.assertEqual(repeated["reuse"]["id"], "failed")
            worker.assert_called_once()
        recheck = self.conversion("recheck", recheck={"reason": "verify repaired fixture", "previous_request_id": "failed"})
        self.assertEqual(recheck["status"], "PENDING")
        self.assertEqual(self.run_job("recheck")["status"], "VERIFIED")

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
            with patch.object(registry, "invoke") as worker:
                recovered = self.run_job(suffix)
                worker.assert_not_called()
            self.assertEqual(recovered["status"], "VERIFIED")
            self.assertEqual(recovered["fingerprint"], interrupted["fingerprint"])
            self.assertEqual(recovered["claim"], interrupted["claim"])
            self.assertEqual(digest(path.read_bytes()), recovered["output_digest"])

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

    def test_byte_check_and_feature_limit_are_read_only(self):
        path = self.project / "artifact.json"
        path.write_bytes(b'{"ok": true}')
        journal = self.store.base / "state.json"
        before = journal.read_bytes()
        for filename, pin, expected in ((path.name, digest(path.read_bytes()), "PASS"),
                                        (path.name, "1" * 64, "FAIL"),
                                        ("missing.json", "1" * 64, "UNKNOWN")):
            reply = self.invoke("prepare", dict(request_id="bytes", input=dict(path=filename, sha256=pin)),
                                operation="verify-bytes")
            self.assertEqual(reply["status"], expected)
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

    def test_narrow_dependency_impact_and_coverage_recovery(self):
        source = dict(kb="fixture", id="root", revision=1)
        dependent = dict(kb="fixture", id="dependent", revision=2)
        artifact = {"sha256": "1" * 64}
        choice = {"decision_id": "choice", "decision_revision": 1}
        separate = dict(kb="other", id="root", revision=1)
        evidence = dict(source=source, dependent=dependent, artifact=artifact,
                        choice=choice, separate=separate)
        graph = dict(stages=[
            dict(id="finish", required_observations=["choice"], prerequisites=["detail"]),
            dict(id="detail", required_observations=["dependent", "artifact"], prerequisites=["base"]),
            dict(id="base", required_observations=["source"], prerequisites=[]),
            dict(id="independent", required_observations=["separate"], prerequisites=[]),
        ])
        for outcome, expected in (("partial", "UNKNOWN"), ("complete", "REOPEN")):
            impact = dict(result=dict(root=source, dependents=[dependent], outcome=outcome))
            observed = planning.affected_stages(graph, evidence, [source], [impact])
            self.assertEqual([(row["stage"], row["status"]) for row in observed],
                             [("base", expected), ("detail", expected), ("finish", expected)])
        self.assertEqual([row["stage"] for row in planning.affected_stages(graph, evidence, [artifact])],
                         ["detail", "finish"])
        self.assertEqual([row["stage"] for row in planning.affected_stages(graph, evidence, [choice])], ["finish"])
        self.assertEqual(planning.affected_stages(graph, evidence, [dict(source, revision=2)]), [])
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
                             ["base", "detail", "finish", "linked"])


if __name__ == "__main__":
    unittest.main()
