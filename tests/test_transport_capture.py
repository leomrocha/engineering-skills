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
        self.store = Store(self.root, session="transport-test")
        capture.turn_on(self.store)
        self.output = io.StringIO()

    def records(self, starts=False):
        return [json.loads(p.read_bytes()) for p in (self.root / wave_events.PRIMARY).glob("*.json")
                if starts or json.loads(p.read_bytes())["outcome"] != "STARTED"]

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
                self.assertNotIn("é", json.dumps(event, ensure_ascii=False))

    def test_cli_and_failed_input(self):
        for text in ('{"prompt":"é","hook_event_name":"Other"}', "{", "[]"):
            old = len(self.records())
            with patch.object(cli, "Store", return_value=self.store), patch("sys.stdin", io.StringIO(text)), \
                    contextlib.redirect_stdout(self.output), contextlib.redirect_stderr(io.StringIO()), \
                    patch("harness.failure_observation.observe") as log:
                code = cli.main(["hook"])
            self.assertEqual(len(self.records()), old+1)
            self.assertEqual(log.called, code != 0)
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
            self.assertEqual(cli.main(["hook"]), 2)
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

    def test_interruption_and_completion_share_one_attempt(self):
        for channel in ("cli", "hook", "mcp"):
            span = Boundary(self.store, channel)
            rows = [r for r in self.records(True) if r["attempt_id"] == span.identifier]
            self.assertEqual([r["outcome"] for r in rows], ["STARTED"])
            self.assertIsNone(rows[0]["ended_at"])
            span.finish(None)
            self.assertEqual(len([r for r in self.records(True) if r["attempt_id"] == span.identifier]), 2)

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
