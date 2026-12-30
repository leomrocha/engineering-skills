"""Check the real CLI and both MCP encoders against their own event receipts."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from harness import action_mcp, capture, cli, disclosure, incidents, wave_events
from harness.boundary import Boundary
from harness.state import Store

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "kb"), *sys.path]):
    import resource_mcp


class Transport(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        state = patch.dict("os.environ", {"XDG_STATE_HOME": str(self.root / "state")})
        state.start()
        self.addCleanup(state.stop)
        self.store = Store(self.root, session="transport-test")
        capture.turn_on(self.store)
        self.output = io.StringIO()

    def records(self, starts=False):
        return [json.loads(p.read_bytes()) for p in (self.root / wave_events.PRIMARY).glob("*.json")
                if starts or json.loads(p.read_bytes())["outcome"] != "STARTED"]

    def test_native_mcp_preserves_explicit_session_and_distinguishes_connections(self):
        import subprocess
        launch = Path(__file__).resolve().parents[1] / "installers/native/launch.py"
        wire = "".join(json.dumps(dict(jsonrpc="2.0", id=i, method=method,
                                        params={"protocolVersion": "2025-03-26"} if i == 1 else {})) + "\n"
                       for i, method in enumerate(("initialize", "ping"), 1))
        connections = set()
        for service, session in (("mcp", "transport-test"), ("actions", "transport-test"), ("mcp", None)):
            prior = {r["event_id"] for r in self.records(starts=True)}
            command = [sys.executable, "-B", str(launch), service, "--binding", "none"]
            if session:
                command.extend(["--session", session])
            done = subprocess.run(command, input=wire, cwd=self.root, text=True, capture_output=True, timeout=30)
            self.assertEqual(done.returncode, 0, done.stderr)
            replies = [json.loads(line) for line in done.stdout.splitlines()]
            self.assertEqual([reply["id"] for reply in replies], [1, 2])
            self.assertTrue(all("result" in reply for reply in replies))
            rows = [r for r in self.records(starts=True) if r["event_id"] not in prior]
            self.assertEqual(len(rows), 4)
            self.assertEqual({r["thread"] for r in rows}, {session})
            connection, = {r["source"]["connection_id"] for r in rows}
            projection = wave_events.summarize([dict(path=r["event_id"], event=r) for r in rows])
            group, = projection["scopes"]
            self.assertEqual(len(group["attempts"]), 2)
            for attempt in group["attempts"]:
                self.assertEqual(attempt["transport"]["connection_id"], connection)
                self.assertEqual(attempt["transport"]["starts"], 1)
            self.assertNotIn(connection, connections)
            connections.add(connection)
        for args in (["--session", "../other"], ["--session", "valid", "--config", "other"]):
            refused = subprocess.run([sys.executable, "-B", str(launch), "mcp", *args],
                                     cwd=self.root, input="", text=True, capture_output=True, timeout=30)
            self.assertEqual(refused.returncode, 2)

    def test_missing_capture_setting_is_quiet_but_missing_contract_is_reported(self):
        project = self.root / "unconfigured"
        project.mkdir()
        store = Store(project, session="no-setting")
        with contextlib.redirect_stderr(self.output):
            Boundary(store, "mcp", "knowledge").pin_request()
        self.assertEqual(self.output.getvalue(), "")
        self.assertFalse((project / ".engineering-skills").exists())
        with contextlib.redirect_stderr(self.output), patch(
                "harness.interface.runtime_contract", side_effect=FileNotFoundError):
            Boundary(self.store, "mcp", "knowledge").pin_request()
        self.assertIn("boundary attribution unavailable: FileNotFoundError", self.output.getvalue())

    def test_action_and_knowledge_wire(self):
        for method in ("ping", "missing", "initialize"):
            line = json.dumps(dict(jsonrpc="2.0", id="é", method=method, params={"protocolVersion":"1"}),
                              ensure_ascii=False) + "\n"
            for service in ("actions", "knowledge"):
                old = {r["event_id"] for r in self.records()}
                wire = io.StringIO()
                with patch("sys.stdin", io.StringIO(line)), contextlib.redirect_stdout(wire), patch(
                        "harness.failure_observation.observe") as log:
                    if service == "actions":
                        action_mcp.serve(self.store)
                    else:
                        resource_mcp.serve(None, None, outstream=wire,
                                           boundary=lambda text: Boundary(self.store, "mcp", service, text))
                [event] = [r for r in self.records() if r["event_id"] not in old]
                self.assertEqual(event["metrics"]["request_wire_bytes"]["value"], len(line.encode()))
                self.assertEqual(event["metrics"]["response_wire_bytes"]["value"], len(wire.getvalue().encode()))
                self.assertEqual(log.called, method == "missing")
                self.assertEqual(event["source"]["method"], "unknown" if method == "missing" else method)
                self.assertTrue(event["source"]["response_expected"])
                if method == "missing":
                    self.assertEqual(event["source"]["error_class"], "ValueError")
                self.assertNotIn("é", json.dumps(event, ensure_ascii=False))

    def test_wave_request_pins_only_eligible_original_goals(self):
        from harness.state import digest

        request = {"conditions": {"private": "fixture raw request"}}
        job = dict(request_id="request-id", request=request, operation="inspect", input_digest="input")
        ref = dict(request_id="request-id", operation="inspect", input_digest="input", request_digest=digest(request))
        owner = dict(status="ACTIVE", session=self.store.session, project=self.store.key,
                     actor=self.store.actor, permitted_operations=["inspect"], request_refs=[ref])
        with self.store.transaction() as state:
            state["jobs"]["request-id"] = job
            state["decision_goals"] = {
                "first": dict(owner, goal_id="first", revision="R1"),
                "second": dict(owner, goal_id="second", revision=2),
                "foreign": dict(owner, goal_id="foreign", session="other", revision="R1"),
                "stale": dict(owner, goal_id="stale", revision="R3", request_refs=[dict(ref, input_digest="stale")]),
            }
        span = Boundary(self.store, "cli", "inspect")
        span.pin_request("request-id")
        with self.store.transaction() as state:
            state["decision_goals"]["first"]["revision"] = "R2"
        span.finish("fixture raw reply", request_id="request-id")
        event, = self.records()
        self.assertEqual(event["goals"], {"first": "R1", "second": "2"})
        self.assertEqual(event["source"], {"goal_link": "eligible_at_dispatch"})
        self.assertTrue(event["contract"]["contract_digest"])
        self.assertIsNone(event["actual_use"])
        self.assertIsNone(event["consumer"])
        self.assertNotIn("fixture raw", json.dumps(event))

    def test_cli_and_failed_input(self):
        for text in ('{"prompt":"é","hook_event_name":"Other"}', "{", "[]"):
            old = len(self.records())
            with patch.object(cli, "Store", return_value=self.store), patch("sys.stdin", io.StringIO(text)), \
                    contextlib.redirect_stdout(self.output), contextlib.redirect_stderr(io.StringIO()), \
                    patch("harness.failure_observation.observe") as log:
                code = cli.main(["hook"])
            self.assertEqual(len(self.records()), old+1)
            self.assertEqual(code, 0)  # A hook failure keeps exit code 0 and records the failure.
            self.assertTrue(log.called)
            self.assertIn(len(text.encode()), [r["metrics"]["request_wire_bytes"]["value"] for r in self.records()])

    def test_live_hook_joins_projection_and_final_wire_to_original_submission(self):
        payload = dict(hook_event_name="UserPromptSubmit", prompt="sensitive fixture text",
                       event_id="opaque-host-event", cwd=str(self.root))
        projection = {"hookSpecificOutput": {"additionalContext": "é"}}
        for _ in range(2):
            wire = io.StringIO()
            with patch.object(cli, "Store", return_value=self.store), patch.object(
                    cli, "prompt_hook", return_value=projection), patch("sys.stdin", io.StringIO(json.dumps(payload))), \
                    contextlib.redirect_stdout(wire), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli.main(["hook"]), 0)
            self.assertEqual(json.loads(wire.getvalue()), projection)
        entries, diagnostics = incidents.events(self.store)
        self.assertEqual(diagnostics, [])
        submissions = [row for row in entries if row["kind"] == "submission"]
        routes = [row for row in entries if row["kind"] == "route"]
        emitted = self.records()
        self.assertEqual(len(routes), 2)
        self.assertEqual(len({row["attempt_id"] for row in routes}), 2)
        self.assertEqual(len({row["event_id"] for row in submissions}), 1)
        for route in routes:
            boundary, = [event for event in emitted if event["attempt_id"] == route["attempt_id"]]
            self.assertEqual(boundary["source"]["submission_event_id"], route["submission_event_id"])
            self.assertEqual(boundary["metrics"]["response_wire_bytes"]["value"], len(wire.getvalue().encode()))
            self.assertIsInstance(route["response_bytes"], int)
            self.assertNotIn(payload["prompt"], json.dumps(boundary))
            self.assertNotIn(payload["event_id"], json.dumps(boundary))

    def test_failed_live_hook_keeps_submission_without_inventing_route_measurement(self):
        payload = dict(hook_event_name="UserPromptSubmit", prompt="fixture", event_id="failed-host-event",
                       cwd=str(self.root))
        errors = io.StringIO()
        with patch.object(cli, "Store", return_value=self.store), patch.object(
                cli, "prompt_hook", side_effect=ValueError("route failed")), patch(
                "sys.stdin", io.StringIO(json.dumps(payload))), contextlib.redirect_stdout(self.output), \
                contextlib.redirect_stderr(errors), patch("harness.capture.start_collect"):
            self.assertEqual(cli.main(["hook"]), 0)
        entries, _ = incidents.events(self.store)
        submission, = [row for row in entries if row["kind"] == "submission"]
        self.assertFalse(any(row["kind"] == "route" for row in entries))
        boundary, = self.records()
        self.assertEqual(boundary["outcome"], "FAILED")
        self.assertEqual(boundary["source"]["submission_event_id"], submission["event_id"])

    def test_process_counters_are_scoped_and_unavailable_values_stay_absent(self):
        for before, after, expected in (((5, 11), (8, 17), (3, 6)),
                                         ((5, 11), None, (None, None)),
                                         ((7, 11), (5, 17), (None, 6))):
            with patch("harness.boundary.process_disk_counters", side_effect=[before, after]), patch(
                    "harness.boundary.process_peak_memory", return_value=4096):
                span = Boundary(self.store, "cli", single_process=True)
                span.finish("fixture")
            event, = [row for row in self.records() if row["attempt_id"] == span.identifier]
            metrics = event["metrics"]
            self.assertEqual(metrics["peak_memory_bytes"]["value"], 4096)
            self.assertEqual(event["scope"]["memory_scope"], "process_lifetime_high_water")
            self.assertEqual(event["scope"]["disk_scope"], "current_process_boundary_delta")
            self.assertEqual(tuple(metrics.get(key, {}).get("value")
                                   for key in ("disk_read_bytes", "disk_write_bytes")), expected)
        with patch("harness.boundary.process_disk_counters") as disk, patch(
                "harness.boundary.process_peak_memory") as peak:
            Boundary(self.store, "mcp", single_process=True).finish("multipart")
            disk.assert_not_called()
            peak.assert_not_called()

    def test_process_memory_units_are_normalized(self):
        from harness import boundary
        from types import SimpleNamespace
        with patch("resource.getrusage", return_value=SimpleNamespace(ru_maxrss=123)):
            for platform, expected in (("linux", 125952), ("darwin", 123), ("win32", None)):
                with self.subTest(platform=platform), patch.object(boundary.sys, "platform", platform):
                    self.assertEqual(boundary.process_peak_memory(), expected)

    def test_cli_refusal_adds_independent_flags_without_changing_normal_reply(self):
        for text, refused in (('{"prompt":"fixture","hook_event_name":"Other"}', False), ('{', True)):
            out, errors = io.StringIO(), io.StringIO()
            with patch.object(cli, "Store", return_value=self.store), patch.object(cli, "prompt_hook", return_value={}), \
                    patch("sys.stdin", io.StringIO(text)), contextlib.redirect_stdout(out), contextlib.redirect_stderr(errors):
                self.assertEqual(cli.main(["hook"]), 0)
            if not refused:
                self.assertNotIn("check_scope", json.loads(out.getvalue()))
            else:
                diagnostic = next(json.loads(line) for line in errors.getvalue().splitlines() if line.startswith("{"))
                self.assertEqual(diagnostic["status"], "BLOCKED")
                self.assertEqual(diagnostic["result"], "UNDETERMINED")
                self.assertEqual(diagnostic["information"], "COMPLETE")
                self.assertEqual(diagnostic["validity"], [])
                self.assertIn("standard input", diagnostic["continuation"]["next_action"])

    def test_action_rpc_keeps_error_envelope_and_separates_missing_information(self):
        lines = "\n".join(json.dumps(value) for value in [
            {"jsonrpc":"2.0", "id":1, "method":"ping"},
            {"jsonrpc":"2.0", "id":2},
        ])
        wire = io.StringIO()
        with patch("sys.stdin",io.StringIO(lines)), contextlib.redirect_stdout(wire):
            action_mcp.serve(self.store)
        normal, refused = [json.loads(line) for line in wire.getvalue().splitlines()]
        self.assertEqual(normal, {"jsonrpc":"2.0", "id":1, "result":{}})
        self.assertEqual(refused["error"]["code"], -32602)
        data = refused["error"]["data"]
        self.assertEqual(data["result"], "UNDETERMINED")
        self.assertEqual(data["information"], "INCOMPLETE")
        self.assertEqual(data["missing"][0]["field"], "method")
        self.assertEqual(data["validity"], [])
        failure, = [r for r in self.records() if r["outcome"] == "FAILED"]
        self.assertEqual(failure["source"]["error_code"], -32602)

    def test_knowledge_rpc_preserves_legacy_error_and_flags_negotiated_refusal(self):
        from concurrent.futures import Future
        from types import SimpleNamespace

        future = Future()
        future.set_exception(TimeoutError("fixture deadline"))
        negotiation = SimpleNamespace(
            VERSION="1", CAPABILITIES={"facts"},
            start=lambda name,args: ({k:v for k,v in args.items() if k != "operation_version"},
                                     "operation_version" in args),
            vocabulary_request=lambda *args: None,
            finish=lambda name,data,version: data,
            version_fields=lambda name,version: {"operation_version":version},
        )
        lines = [{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"1"}},
                 {"jsonrpc":"2.0","method":"notifications/initialized"}]
        for ident, arguments in ((2, {"kb":"engineering"}), (3, {"kb":"engineering"}),
                                 (4, {"kb":"engineering", "operation_version":"1"}),
                                 (5, {"operation_version":"1"}),
                                 (6, {"kb":"engineering", "operation_version":"1"})):
            lines.append({"jsonrpc":"2.0", "id":ident, "method":"tools/call",
                          "params":{"name":"facts", "arguments":arguments}})
        wire = io.StringIO()
        query = unittest.mock.Mock(side_effect=[{"rows":[]}, FileNotFoundError("local fixture absent"),
                                                 FileNotFoundError("local fixture absent"), future])
        resource_mcp.serve(None, query, instream=io.StringIO("\n".join(map(json.dumps, lines))),
                           outstream=wire, schemas={"facts": ("Read facts", "kb", "kb")}, negotiation=negotiation)
        _, valid, legacy, versioned, missing, asynchronous = [json.loads(line) for line in wire.getvalue().splitlines()]
        self.assertEqual(valid["result"]["structuredContent"], {"result":{"rows":[]}})
        self.assertFalse(valid["result"]["isError"])
        self.assertEqual(legacy["result"], {"isError":True, "content":[{"type":"text","text":"local fixture absent"}]})
        reply = versioned["result"]["structuredContent"]["result"]
        self.assertEqual(reply["operation_version"], "1")
        self.assertEqual(reply["outcome"], "refused")
        self.assertEqual(reply["result"], "UNDETERMINED")
        self.assertEqual(reply["information"], "INCOMPLETE")
        self.assertEqual(reply["validity"], [])
        self.assertEqual(reply["continuation"]["operation"], "facts")
        incomplete = missing["result"]["structuredContent"]["result"]
        self.assertEqual(incomplete["information"], "INCOMPLETE")
        self.assertEqual(incomplete["missing"][0]["field"], "kb")
        delayed = asynchronous["result"]["structuredContent"]["result"]
        self.assertEqual(delayed["operation_version"], "1")
        self.assertEqual(delayed["missing"][0]["field"], "operation completion receipt")

    def test_knowledge_terminal_receipts_retain_safe_failure_identity(self):
        from concurrent.futures import Future

        future = Future()
        private_label = "fixture-party-private"
        bad_class = type("PrivateFixtureFailure", (Exception,), {})
        query = unittest.mock.Mock(side_effect=[FileNotFoundError(private_label), future, bad_class(private_label), {"ok": True}])
        requests = [
            dict(jsonrpc="2.0", id=1, method="initialize", params={"protocolVersion":"1"}),
            dict(jsonrpc="2.0", method="notifications/initialized"),
        ]
        for ident, name in enumerate(("facts", "facts", "facts", private_label, "facts"), 2):
            requests.append(dict(jsonrpc="2.0", id=ident, method="tools/call",
                                 params={"name":name, "arguments":{"kb":private_label}}))
        wire = io.StringIO()
        with contextlib.redirect_stderr(io.StringIO()):
            resource_mcp.serve(None, query, instream=io.StringIO("\n".join(map(json.dumps, requests))),
                               outstream=wire, schemas={"facts": ("Read facts", "kb", "kb")},
                               boundary=lambda text: Boundary(self.store, "mcp", "knowledge", text))
        self.assertNotIn(3, {json.loads(line)["id"] for line in wire.getvalue().splitlines()})
        future.set_exception(TimeoutError(private_label))
        self.assertIn(3, {json.loads(line)["id"] for line in wire.getvalue().splitlines()})
        failed = [row for row in self.records() if row["outcome"] == "FAILED"]
        self.assertEqual(len(failed), 4)
        for row in failed:
            self.assertEqual(row["source"].pop("method"), "tools/call")
            self.assertTrue(row["source"].pop("response_expected"))
        sources = {row["source"]["error_class"]: row["source"] for row in failed}
        for error_class in ("FileNotFoundError", "TimeoutError", "Exception"):
            self.assertEqual(sources[error_class], dict(tool="facts", error_class=error_class, error_code="tool_error"))
        self.assertEqual(sources["ValueError"], dict(error_class="ValueError", error_code=-32602))
        self.assertNotIn(private_label, json.dumps(failed))
        self.assertNotIn("PrivateFixtureFailure", json.dumps(failed))
        self.assertTrue(all(row["metrics"]["response_wire_bytes"]["value"] > 0 for row in failed))
        returned = {row["source"]["method"]: row for row in self.records() if row["outcome"] == "RETURNED"}
        self.assertTrue(returned["initialize"]["source"]["response_expected"])
        notice = returned["notifications/initialized"]
        self.assertFalse(notice["source"]["response_expected"])
        self.assertNotIn("response_wire_bytes", notice["metrics"])
        self.assertEqual(returned["tools/call"]["source"]["tool"], "facts")
        summary = wave_events.summarize(wave_events.replay(self.root)[0])
        metric = summary["scopes"][0]["metrics"]["response_wire_bytes"]
        self.assertEqual(metric["status"], "OBSERVED")
        self.assertEqual((metric["attempts_with_values"], metric["eligible_attempts"],
                          metric["recorded_attempts"]), (6, 6, 7))

    def test_knowledge_standalone_errors_do_not_require_harness(self):
        import builtins

        importer = builtins.__import__

        def unavailable(name, *args, **kwargs):
            if name == "harness.flags":
                raise ModuleNotFoundError(name)
            return importer(name, *args, **kwargs)

        wire = io.StringIO()
        with patch("builtins.__import__", side_effect=unavailable):
            resource_mcp.serve(None, None, instream=io.StringIO("{"), outstream=wire)
        reply = json.loads(wire.getvalue())
        self.assertEqual(reply["error"]["code"], -32700)
        self.assertNotIn("data", reply["error"])

    def test_refusal_status_recovery_requires_current_owned_request(self):
        from harness import flags
        request = "fixture-job"
        with self.store.transaction() as state:
            state["jobs"][request] = {"project": self.store.key, "actor": self.store.actor, "session": self.store.session}
        own = flags.refusal(TimeoutError(), store=self.store, request_id=request)
        other = flags.refusal(TimeoutError(), store=Store(self.root, session="other"), request_id=request)
        self.assertEqual(own["continuation"]["status"], "check_required")
        self.assertIn("status fixture-job", own["continuation"]["command"])
        self.assertEqual(other["continuation"]["status"], "unavailable")
        self.assertNotIn(request, json.dumps(other))

    def test_interruption_and_completion_share_one_attempt(self):
        for channel in ("cli", "hook", "mcp"):
            span = Boundary(self.store, channel)
            rows = [r for r in self.records(True) if r["attempt_id"] == span.identifier]
            self.assertEqual([r["outcome"] for r in rows], ["STARTED"])
            self.assertIsNone(rows[0]["ended_at"])
            span.finish(None)
            self.assertEqual(len([r for r in self.records(True) if r["attempt_id"] == span.identifier]), 2)

    def test_storage_gap_names_attempt_and_fallback_without_private_text(self):
        with patch.object(wave_events, "_write", side_effect=PermissionError(13, "private-path")), contextlib.redirect_stderr(self.output):
            span = Boundary(self.store, "mcp")
            span.finish("private-reply")
        lines = self.output.getvalue().splitlines()
        self.assertEqual(len(lines), 2)
        for line, suffix in zip(lines, ("-start", "")):
            self.assertIn(span.identifier + suffix, line)
            self.assertIn("UNAVAILABLE", line)
            self.assertIn("PermissionError/EACCES", line)
            self.assertNotIn("private", line)

    def test_capture_isolation(self):
        for problem in (OSError(), ValueError(), RuntimeError()):
            with patch.object(wave_events, "capture", side_effect=problem), contextlib.redirect_stderr(self.output):
                Boundary(self.store, "cli").finish("done")
        self.assertEqual(self.output.getvalue().count("boundary capture gap"), 3)
        (self.root / incidents._CONFIG).write_text("{}")
        Boundary(self.store, "cli").finish("done")
        self.assertEqual(self.records(), [])

    def test_host_limits(self):
        for n in (256, 4097, 65536):
            with disclosure.prompt_delivery(live=True, capabilities={"context_bytes":n, "references":11}):
                self.assertEqual(disclosure.hook_limits(), (n,11))
        for value in (0, -1, True, None, "20"):
            with disclosure.prompt_delivery(live=True, capabilities={"context_bytes":value}):
                self.assertGreater(disclosure.hook_limits()[0], 65536)
