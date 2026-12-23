import json
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from harness import cli, incidents
from harness import workflow_usage


class WorkflowUsageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / ".engineering-skills").mkdir(mode=0o700)
        (self.root / "_local").mkdir(mode=0o700)
        self.log = self.root / "_local/incidents.md"
        self.log.touch(mode=0o600)
        config = self.root / ".engineering-skills/capture.json"
        config.write_text(json.dumps({"enabled": True, "path": "_local/incidents.md"}), encoding="utf-8")
        config.chmod(0o600)
        self.store = SimpleNamespace(project=self.root, key="project-a", session="session-a")
        self.store.snapshot = lambda: {"attempts": {}, "decision_goals": {}}

    def run_cli(self, *args):
        output = []
        with patch.object(cli, "Store", return_value=self.store), \
                patch("harness.policy.resolve", return_value={"harness": True}), \
                patch("sys.stdout.write", side_effect=output.append):
            self.assertEqual(cli.main(["workflow-usage", *args]), 0)
        return json.loads("".join(output))

    def test_disabled_capture_reports_unknown_and_cli_is_read_only(self):
        config = self.root / ".engineering-skills/capture.json"
        config.write_text(json.dumps({"enabled": False, "path": "_local/incidents.md"}), encoding="utf-8")
        config.chmod(0o600)
        result = self.run_cli()
        self.assertEqual(result["observed_window"], "UNKNOWN")
        self.assertIn("operation incidents", result["missing_coverage"])
        self.assertEqual(self.log.read_bytes(), b"")

    def test_current_session_goal_revision_retry_and_mixed_session(self):
        incidents.emit(self.store, "operation", request_id="r1", goal_id="g1", goal_revision=2,
                       status="FAILED", retry_of=None, elapsed_s=1.5)
        incidents.emit(self.store, "operation", request_id="r1", goal_id="g1", goal_revision=2,
                       status="VERIFIED", retry_of="failure-id", elapsed_s=2)
        self.store.snapshot = lambda: {"attempts": {}, "decision_goals": {
            "g1": {"goal_id": "g1", "session": "session-a", "request_refs": [{"request_id": "r1"}]}}}
        incidents.emit(self.store, "submission", request_id="r1", goal_id="g1")
        incidents.emit(self.store, "interaction.signal", request_id="r1", goal_id="g1",
                       signal="wrong_result", severity=2)
        other = {"event_id": "other-session-event", "project": "project-a", "session": "other-session",
                 "kind": "operation", "request_id": "other", "status": "FAILED",
                 "captured_at": "2026-01-01T00:00:00+00:00"}
        with self.log.open("a", encoding="utf-8") as stream:
            stream.write("ENGSK-INCIDENT v1 " + json.dumps(other) + " END\n")
        result = self.run_cli("--goal-id", "g1")
        self.assertEqual(result["operations"]["attempts"], 2)
        self.assertEqual(result["operations"]["retries"], 1)
        self.assertEqual(result["operations"]["recoveries"], 1)
        self.assertEqual(result["operations"]["by_goal_revision"], {"g1@2": 2})
        self.assertEqual(result["interactions"]["categories"], {"wrong_result": 1})
        self.assertEqual(result["submissions"], 1)
        self.assertNotIn("other", json.dumps(result))

    def test_malformed_frame_surfaces_coverage_without_raw_content(self):
        incidents.emit(self.store, "submission", request_id="r1", goal_id="g1")
        with self.log.open("a", encoding="utf-8") as stream:
            stream.write("ENGSK-INCIDENT v1 {bad\n")
        result = self.run_cli("--request-id", "r1")
        self.assertIn("incident log diagnostics", result["missing_coverage"])
        self.assertEqual(result["conflicts"], [])
        self.assertNotIn("{bad", json.dumps(result))

    def test_goal_filter_excludes_request_event_with_explicit_other_goal(self):
        incidents.emit(self.store, "operation", request_id="r1", goal_id="g-other", status="FAILED")
        incidents.emit(self.store, "operation", request_id="r1", status="FAILED")
        self.store.snapshot = lambda: {"attempts": {}, "decision_goals": {
            "g1": {"goal_id": "g1", "session": "session-a", "request_refs": [{"request_id": "r1"}]}}}
        result = self.run_cli("--goal-id", "g1")
        self.assertEqual(result["operations"]["attempts"], 1)

    def test_alias_token_counts_are_session_scoped_and_total_requires_all_attempts(self):
        attempts = {
            "a": {"request_id": "r1", "session": "session-a", "task": "t", "billing": "b",
                  "status": "VERIFIED", "reservation": 0, "charge": 0,
                  "usage": {"input_tokens": 10, "prompt_tokens": 99, "output_tokens": 4,
                            "completion_tokens": 99, "total_tokens": 14}},
            "b": {"request_id": "r1", "session": "session-a", "task": "t", "billing": "b",
                  "status": "VERIFIED", "reservation": 0, "charge": 0,
                  "usage": {"prompt_tokens": 2, "completion_tokens": 3}},
            "other": {"request_id": "r1", "session": "session-b", "task": "t", "billing": "b",
                      "status": "VERIFIED", "reservation": 0, "charge": 0,
                      "usage": {"input_tokens": 100, "output_tokens": 100, "total_tokens": 200}},
        }
        self.store.snapshot = lambda: {"attempts": attempts, "decision_goals": {}}
        result = self.run_cli("--request-id", "r1")
        self.assertEqual(result["dispatch_usage"]["actual_tokens"], {"input_tokens": 12, "output_tokens": 7})
        self.assertEqual(result["dispatch_usage"]["token_coverage"], "complete")

    def test_missing_token_input_or_output_makes_totals_unknown(self):
        attempts = [
            {"usage": {"input_tokens": 1, "output_tokens": 2}},
            {"usage": {"input_tokens": 3}},
        ]
        self.assertEqual(workflow_usage._actual_tokens(attempts), "UNKNOWN")
        self.assertEqual(workflow_usage._token_coverage(attempts), "incomplete")

    def test_timezone_less_times_are_ignored_and_non_scalar_ids_mark_gap(self):
        naive = {"event_id": "naive", "project": "project-a", "session": "session-a",
                 "kind": "operation", "captured_at": "2026-01-01T00:00:00"}
        malformed = {"event_id": "malformed", "project": "project-a", "session": "session-a",
                     "kind": "operation", "request_id": ["r1"], "captured_at": "2026-01-01T00:00:00+00:00"}
        with self.log.open("a", encoding="utf-8") as stream:
            for event in (naive, malformed):
                stream.write("ENGSK-INCIDENT v1 " + json.dumps(event) + " END\n")
        result = self.run_cli()
        self.assertEqual(result["observed_window"], "UNKNOWN")
        self.assertIn("incident log diagnostics", result["missing_coverage"])

    def test_short_write_reports_generic_gap_and_returns_without_raising(self):
        errors = []
        with patch("harness.incidents.os.write", return_value=1), \
                patch("sys.stderr.write", side_effect=errors.append):
            self.assertIsNone(incidents.emit(self.store, "submission", request_id="r1"))
        self.assertIn("incident capture gap: append failed", "".join(errors))
        self.assertNotIn("short write", "".join(errors))


if __name__ == "__main__":
    unittest.main()
