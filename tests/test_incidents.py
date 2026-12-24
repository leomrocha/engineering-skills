import json
import os
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from harness import incidents


class IncidentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        (self.root / ".engineering-skills").mkdir(mode=0o700)
        (self.root / "_local").mkdir(mode=0o700)
        self.config = self.root / ".engineering-skills/capture.json"
        self.log = self.root / "_local/incidents.md"
        self.log.touch(mode=0o600)
        self.store = SimpleNamespace(project=self.root, session="session-a", key="project-a")
        self.configure(True)

    def tearDown(self):
        self.temp.cleanup()

    def configure(self, active, path="_local/incidents.md"):
        self.config.write_text(json.dumps({"enabled": active, "path": path}), encoding="utf-8")
        self.config.chmod(0o600)

    def test_append_is_framed_and_keeps_raw_text_out(self):
        event_id = incidents.emit(self.store, "interaction.signal", signal="wrong_result", severity=2,
                                  ordinal=1, start=10, end=15, source_event_id="host-1")
        self.assertIsNotNone(event_id)
        raw = self.log.read_text(encoding="utf-8")
        self.assertTrue(raw.startswith("\nENGSK-INCIDENT v1 "))
        self.assertTrue(raw.endswith(" END\n"))
        self.assertNotIn("raw user sentence", raw)
        rows, diagnostics = incidents.events(self.store)
        self.assertEqual(diagnostics, [])
        self.assertEqual(rows[0]["event_id"], event_id)
        self.assertEqual(rows[0]["session"], "session-a")
        self.assertEqual(rows[0]["project"], "project-a")

    def test_reader_ignores_markdown_and_deduplicates_retry(self):
        event = dict(event_id="stable", project="project-a", session="session-a", kind="submission",
                     captured_at="first", source_event_id="host-1")
        frame = "ENGSK-INCIDENT v1 " + json.dumps(event) + " END\n"
        retry = dict(event, captured_at="later", received_at="later too", duration_ms=13)
        self.log.write_text("# Existing register\n\n" + frame + "\n" +
                           "ENGSK-INCIDENT v1 " + json.dumps(retry) + " END\n", encoding="utf-8")
        rows, diagnostics = incidents.events(self.store)
        self.assertEqual(len(rows), 1)
        self.assertEqual(diagnostics, [])

    def test_reader_preserves_material_conflict_and_incomplete_frame(self):
        first = dict(event_id="same", project="project-a", kind="submission", captured_at="one")
        second = dict(first, outcome="blocked", captured_at="two")
        self.log.write_text("ENGSK-INCIDENT v1 " + json.dumps(first) + " END\n" +
                           "ENGSK-INCIDENT v1 " + json.dumps(second) + " END\n" +
                           "ENGSK-INCIDENT v1 {partial\n", encoding="utf-8")
        rows, diagnostics = incidents.events(self.store)
        self.assertEqual(len(rows), 2)
        self.assertTrue(any("conflicting" in row for row in diagnostics))
        self.assertTrue(any("incomplete" in row for row in diagnostics))

    def test_disabled_and_invalid_config_never_append(self):
        self.configure(False)
        self.assertFalse(incidents.enabled(self.store))
        self.assertIsNone(incidents.emit(self.store, "submission"))
        self.configure(True, "../outside.md")
        self.assertFalse(incidents.enabled(self.store))
        self.assertIsNone(incidents.emit(self.store, "submission"))
        self.assertEqual(self.log.read_bytes(), b"")

    def test_symlink_destination_is_rejected(self):
        outside = self.root / "outside.md"
        outside.touch(mode=0o600)
        self.log.unlink()
        self.log.symlink_to(outside)
        self.assertFalse(incidents.enabled(self.store))
        self.assertIsNone(incidents.emit(self.store, "submission"))
        self.assertEqual(outside.read_bytes(), b"")

    def test_direct_signal_rules_exclude_neutral_terms_and_metric_examples(self):
        prompts = (
            "EXECUTE the Bay IFC reconstruction correction.",
            "Example: you used the wrong drawing.",
            "Metric: the wrong drawing ratio is 2.0.",
            "`I give up. You used the wrong drawing.`",
        )
        for prompt in prompts:
            with self.subTest(prompt=prompt):
                self.assertEqual(incidents.signal_matches(prompt), [])
        self.assertEqual(incidents.signal_matches("You used the wrong drawing.")[0]["signal"], "wrong_result")
        for prompt in ("I'm exhausted.", "I give up.", "I got tired and angry.",
                       "I am enraged.", "Fuckgin useless idiot."):
            self.assertTrue(any(row["severity"] == 4 for row in incidents.signal_matches(prompt)), prompt)

    def test_signal_rules_keep_offsets_and_ignore_quoted_examples(self):
        prompt = 'You used the wrong drawing. Example: "you are an idiot" I corrected you.'
        matches = incidents.signal_matches(prompt)
        self.assertEqual([row["signal"] for row in matches], ["wrong_result", "correction"])
        for row in matches:
            self.assertEqual(prompt[row["start"]:row["end"]].lower(),
                             "you used the wrong" if row["signal"] == "wrong_result" else "i corrected you")
        self.assertEqual([row["ordinal"] for row in matches], [1, 2])

    def test_real_hook_branch_captures_before_route_and_returns_same_response(self):
        from harness import cli, components, policy
        self.store.snapshot = lambda: {"jobs": {}, "decision_goals": {}}
        event = dict(hook_event_name="UserPromptSubmit", prompt="You used the wrong drawing.",
                     event_id="host-event", session_id="host-session")
        response = {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": "route"}}
        with patch.object(cli, "read", return_value=event), \
                patch.object(policy, "resolve", return_value={"harness": True}), \
                patch.object(components, "effective", return_value=True), \
                patch.object(Path, "cwd", return_value=self.root), \
                patch.object(cli, "prompt_hook", return_value=response) as route:
            result = cli.invoke(self.store, SimpleNamespace(action="hook"))
        self.assertIs(result, response)
        route.assert_called_once_with(self.store, event)
        rows, diagnostics = incidents.events(self.store)
        self.assertEqual(diagnostics, [])
        self.assertEqual([row["kind"] for row in rows],
                         ["submission", "interaction.signal", "route"])
        self.assertEqual(rows[0]["source_event_id"], "host-event")
        self.assertEqual(rows[1]["signal"], "wrong_result")
        self.assertEqual(rows[2]["outcome"], "routed")
        self.assertEqual(rows[2]["host_session"], "host-session")


    def test_real_store_invoke_retry_dedup_empty_route_and_off(self):
        from harness import cli
        from harness.state import Store
        with patch.dict(os.environ, {"XDG_STATE_HOME": str(self.root / "state")}):
            store = Store(project=self.root, session="session-a")
            event = dict(hook_event_name="UserPromptSubmit", prompt="neutral engineering request", event_id="same-host-id",
                         session_id="host-session", cwd=str(self.root))
            with patch.object(cli, "read", return_value=event):
                first = cli.invoke(store, SimpleNamespace(action="hook"))
                second = cli.invoke(store, SimpleNamespace(action="hook"))
            self.assertEqual(first, {})
            self.assertEqual(second, {})
            rows, diagnostics = incidents.events(store)
            self.assertEqual(diagnostics, [])
            self.assertEqual([row["kind"] for row in rows], ["submission", "route"])
            changed = dict(event, event_id="different-host-id", prompt="You used the wrong drawing.")
            with patch.object(cli, "read", return_value=changed):
                cli.invoke(store, SimpleNamespace(action="hook"))
            rows, _ = incidents.events(store)
            self.assertEqual(len([row for row in rows if row["kind"] == "submission"]), 2)
            self.assertEqual(len([row for row in rows if row["kind"] == "interaction.signal"]), 1)
            self.configure(False)
            before = self.log.read_bytes()
            with patch.object(cli, "read", return_value=event):
                self.assertEqual(cli.invoke(store, SimpleNamespace(action="hook")), {})
            self.assertEqual(self.log.read_bytes(), before)

    def test_replay_flag_is_not_written(self):
        from harness import cli
        event = dict(hook_event_name="UserPromptSubmit", prompt="wrong drawing", replay=True)
        response = {}
        with patch.object(cli, "read", return_value=event), patch.object(cli, "prompt_hook", return_value=response):
            self.assertIs(cli.invoke(self.store, SimpleNamespace(action="hook")), response)
        self.assertEqual(self.log.read_bytes(), b"")


if __name__ == "__main__":
    unittest.main()
