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
