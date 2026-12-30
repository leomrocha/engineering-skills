"""Check the ordinary capture and typed observation paths in a temporary project."""

from concurrent.futures import Future
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness import capture, failure_observation as failure, incidents, reply_linguistics
from harness.state import Store


class FailureObservationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        home = Path(directory.name).resolve()
        project = home / "project"
        project.mkdir()
        self.enterContext(patch.dict("os.environ", {"XDG_STATE_HOME": str(home / "state")}))
        self.store = Store(project, "thread-1")
        capture.turn_on(self.store)
        self.events = project / capture.EVENTS
        self.collector = self.enterContext(patch.object(capture, "start_collect"))

    def rows(self):
        return [row for row, _, _ in incidents.frames(self.events.read_bytes()) if row]

    def observe(self, outcome, source="event-1", **fields):
        return failure.observe(self.store, "effect", outcome, source_event_id=source, operation="file.write", **fields)

    def test_owner_complaint_is_a_signal(self):
        config = self.store.project / incidents._CONFIG
        config.write_text(json.dumps(json.loads(config.read_text()) | {"message_text": True}))
        prompt = "You ignored my  order."
        incidents.capture_hook(self.store, dict(hook_event_name="UserPromptSubmit", event_id="prompt-1",
                                               prompt=prompt, cwd=str(self.store.project)),
                               lambda *_: {}, lambda _: 2)
        interactions = [row for row in self.rows() if row["kind"] == "interaction.signal"]
        self.assertTrue(interactions)
        for interaction in interactions:
            self.assertEqual(json.loads(interaction["excerpt_json"]), prompt[interaction["start"]:interaction["end"]])
        self.assertEqual(capture.collect(self.store)["kinds"], {"interaction": 1})
        self.assertEqual(failure.todo(self.store)["todo"][0]["status"], "SIGNAL")

    def test_reply_detector_preserves_deterministic_evidence_and_quotes(self):
        checked = capture.check_reply(self.store, 'The file was deleted. "The pump was removed."')
        self.assertEqual([row["words"] for row in checked["findings"]], ["was deleted"])
        self.assertEqual(checked["linguistic_detector"], "spacy-en-dependency")
        detected = capture.check_reply(self.store, "Was the file deleted?")
        self.assertEqual(detected["findings"][0]["detector"], "spacy-en-dependency")
        self.assertEqual(capture.collect(self.store)["kinds"], {"failure": 2})

    def test_effect_violation_retry_and_recurrence_have_separate_events(self):
        before = self.events.read_bytes()
        bad = self.observe("VIOLATION", goal_revisions={"goal-1": 2})
        self.assertEqual(bad["status"], "RECORDED")
        remedy = self.observe("VERIFIED", "event-2", retry_of=bad["event_id"], goal_revisions={"goal-1": 2})
        recurrence = self.observe("VIOLATION", "event-3", retry_of=bad["event_id"], goal_revisions={"goal-1": 2})
        self.assertTrue(self.events.read_bytes().startswith(before))
        entries = failure.todo(self.store)
        self.assertEqual(entries["incidents"][0]["verified_remedies"], [remedy["event_id"]])
        self.assertEqual(entries["todo"][0]["event_id"], recurrence["event_id"])
        self.assertEqual(entries["todo"][0]["recurrence_of"], bad["event_id"])
        self.assertEqual(capture.collect(self.store)["kinds"], {"failure": 2, "correction": 1})

    def test_missing_spacy_leaves_deterministic_checks_active(self):
        with patch.object(reply_linguistics, "_parser", return_value=None):
            checked = capture.check_reply(self.store, "The file was deleted.")
        self.assertEqual((checked["linguistic_detector"], checked["logged"]), ("unavailable", 1))
        self.assertEqual(capture.collect(self.store)["collected"], 1)

    def test_restricted_event_file_recovers_original_occurrence_once(self):
        old = self.events.read_bytes()
        self.events.chmod(0o644)
        result = self.observe("FAILED")
        self.assertEqual(result["status"], "PENDING")
        self.assertEqual(self.events.read_bytes(), old)
        self.assertEqual(failure.recover(self.store)["pending"], [result["event_id"]])
        self.events.chmod(0o600)
        self.assertEqual(capture.collect(self.store)["failure_recovery"]["delivered"], [result["event_id"]])
        self.assertEqual(capture.collect(self.store)["collected"], 0)
        self.assertEqual([row["event_id"] for row in self.rows()], [result["event_id"]])

    def test_missing_callback_is_a_gap_without_effect_claim(self):
        self.assertEqual(self.rows(), [])
        gap = failure.observe(self.store, "hook", "CALLBACK_MISSING", source_event_id="consumer-1",
                              operation="Stop", code="receiver_timeout")
        self.assertEqual(failure.todo(self.store)["todo"][0]["status"], "CALLBACK_MISSING")
        self.assertEqual(self.rows()[0]["event_id"], gap["event_id"])
        self.assertNotIn("retry_of", self.rows()[0])

    def test_repeated_and_contradictory_receipts_preserve_original(self):
        original = self.observe("FAILED")
        old = self.events.read_bytes()
        self.assertEqual(self.observe("FAILED")["status"], "REPEATED")
        self.assertEqual(self.events.read_bytes(), old)
        conflict = self.observe("BLOCKED")
        self.assertEqual(conflict["status"], "CONFLICT")
        self.assertTrue(self.events.read_bytes().startswith(old))
        self.assertEqual(failure.todo(self.store)["conflicts"],
                         [{"event_id": conflict["event_id"], "conflicts_with": original["event_id"]}])

    def test_tool_error_and_worker_callback_keep_caller_behavior(self):
        cause = ValueError("private message")
        with self.assertRaises(ValueError) as raised:
            incidents.observed(self.store, "recall", lambda: self.raise_error(cause))
        self.assertIs(raised.exception, cause)
        worker = Future()
        self.assertIs(incidents.observed(self.store, "recall", lambda: worker), worker)
        worker.cancel()
        rows = [r for r in self.rows() if r["kind"] == "failure.observation"]
        self.assertEqual([(r["channel"], r["outcome"]) for r in rows], [("tool", "FAILED"), ("worker", "INTERRUPTED")])
        self.assertNotIn("private message", self.events.read_text())

    def test_a_failed_knowledge_request_names_the_class_of_its_error(self):
        from harness.boundary import Boundary

        span = Boundary(self.store, "mcp", "knowledge")
        span.record_mcp_failure("impact", ValueError("private message"), "tool_error")
        span.finish(None, failed=True)
        row, = [r for r in self.rows() if r["kind"] == "failure.observation"]
        self.assertEqual((row["channel"], row["outcome"], row.get("code")), ("mcp", "FAILED", "ValueError"))
        self.assertNotIn("private message", self.events.read_text())

    def test_command_and_host_share_only_the_explicit_invocation(self):
        import contextlib
        import io
        from harness import cli

        def command(ident):
            with patch.object(cli, "Store", return_value=self.store), patch(
                    "sys.argv", ["eng_sk", "--session", "thread-1", "recall", "--limit", "0"]), patch.dict(
                    "os.environ", ENGINEERING_SKILLS_TOOL_USE_ID=ident), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli.main(), 2)

        def callback(ident, event, thread="thread-1"):
            incidents.capture_host_result(self.store, dict(hook_event_name="PostToolUseFailure",
                tool_use_id=ident, event_id=event, session_id=thread, tool_name="Bash"))

        command("invocation-1")
        self.assertEqual(len(failure.todo(self.store)["todo"]), 1)
        callback("invocation-1", "event-a")
        callback("invocation-1", "event-a")
        callback("invocation-1", "event-b")
        item, = failure.todo(self.store)["todo"]
        self.assertEqual({s["operation"] for s in item["sources"]}, {"recall", "Bash"})
        self.assertEqual(len(item["sources"]), 3)
        self.assertEqual(capture.collect(self.store)["kinds"]["failure"], 1)
        callback("invocation-2", "event-c")
        command("invocation-2")
        callback("invocation-1", "event-d", "other-thread")
        view = failure.todo(self.store)
        self.assertEqual(sorted(len(row["sources"]) for row in view["todo"]), [1, 2, 3])
        self.assertEqual(view["conflicts"], [])
        self.assertEqual(capture.collect(self.store)["kinds"]["failure"], 2)
        secondary = next(s for s in item["sources"] if s["source_event_id"] == "event-a")
        remedy = failure.observe(self.store, "tool", "VERIFIED", operation="Bash", host_session="thread-1",
                                 retry_of=secondary["event_id"], source_event_id="check-a")
        self.assertEqual(failure.todo(self.store)["incidents"][0]["verified_remedies"], [remedy["event_id"]])
        self.assertEqual(len(failure.todo(self.store)["todo"]), 2)
        self.assertEqual(capture.collect(self.store)["kinds"], {"correction": 1})

    def test_host_result_uses_real_callback_fields_and_ignores_replay(self):
        event = dict(hook_event_name="PostToolUseFailure", event_id="tool-error", session_id="thread-1",
                     cwd=str(self.store.project), tool_name="read", error="private message")
        self.assertTrue(incidents.capture_host_result(self.store, event))
        self.assertTrue(incidents.capture_host_result(self.store, dict(event, event_id="replay", replay=True)))
        row, = self.rows()
        self.assertEqual((row["channel"], row["operation"], row["source_event_id"]), ("tool", "read", "tool-error"))
        self.assertNotIn("private message", self.events.read_text())

    def test_managed_activity_and_direct_effect_preserve_original_incident_type(self):
        from harness import operations

        job = dict(request_id="job-1", operation="measure", input_digest="input-1")
        activity = operations.operation_incident(self.store, job, "FAILED", failure_code="missing_reference")
        request = dict(request_id="effect-1", operation="measure", attempt_id="trial-1",
                       expected_effect=dict(target="bracket", artifact_revision="R1", checks={"clear": True}))
        evidence = dict(target="bracket", artifact_revision="R1", evidence="readback-1", values={"clear": False})
        failed = operations.record_direct_result(self.store, request, evidence)
        verified = operations.record_direct_result(self.store, dict(request, attempt_id="trial-2"),
                                                   dict(evidence, values={"clear": True}), retry_of=failed["event_id"])
        self.assertEqual((failed["status"], verified["status"]), ("NO_EFFECT", "VERIFIED"))
        self.assertEqual([(row["kind"], row["channel"]) for row in self.rows()],
                         [("operation", "activity"), ("operation", "effect"), ("operation", "effect")])
        self.assertEqual([row["event_id"] for row in failure.todo(self.store)["todo"]], [activity])
        self.assertEqual(capture.collect(self.store)["kinds"], {"failure": 2, "correction": 1})

    def test_restricted_destination_preserves_original_complaint_and_route(self):
        self.events.chmod(0o644)
        event = dict(hook_event_name="UserPromptSubmit", event_id="saved-prompt", prompt="You ignored my order.",
                     cwd=str(self.store.project))
        self.assertEqual(incidents.capture_hook(self.store, event, lambda *_: {}, lambda _: 2), {})
        self.events.chmod(0o600)
        result = capture.collect(self.store)
        self.assertEqual(result["kinds"], {"failure": 1, "interaction": 1})
        self.assertTrue(any(row["kind"] == "route" for row in self.rows()))
        self.assertEqual(capture.collect(self.store)["collected"], 0)

    def test_stop_transcript_and_direct_reply_share_one_source_only_on_match(self):
        path = self.store.project / "final.jsonl"
        words = "I need your go-ahead on the schema."
        path.write_text(json.dumps(dict(type="assistant", uuid="original", message=dict(content=words))))
        for direct in (("stop-one", words), None):
            result = capture._collect_reply(self.store, path, None, False, direct=direct)
            self.assertEqual(result["reply_status"], "checked")
        item, = failure.todo(self.store)["todo"]
        self.assertEqual(item["source_event_id"], "original")
        path.write_text(json.dumps(dict(type="assistant", uuid="old", message=dict(content="Earlier reply."))))
        capture._collect_reply(self.store, path, None, False, direct=("stop-two", words))
        self.assertEqual({row["source_event_id"] for row in failure.todo(self.store)["todo"]},
                         {"original", "stop-two"})

    def test_stop_missing_reply_records_one_gap(self):
        event = dict(hook_event_name="Stop", event_id="stop-empty", session_id="owner")
        for _ in range(2):
            self.assertTrue(incidents.capture_host_result(self.store, event))
        gap, = failure.todo(self.store)["todo"]
        self.assertEqual((gap["channel"], gap["code"]), ("reply", "host_reply_unavailable"))
        self.assertEqual(gap["host_session"], "owner")

    def test_stop_rejects_transcript_outside_project_and_host_roots(self):
        path = self.store.project.parent / "unrelated.jsonl"
        path.write_text("{}")
        self.assertTrue(incidents.capture_host_result(self.store, dict(hook_event_name="Stop", event_id="stop-1",
                                                                     transcript_path=str(path))))
        self.collector.assert_called_once_with(self.store, None, trigger="Stop")
        self.assertEqual(failure.todo(self.store)["todo"][0]["code"], "host_transcript_rejected")

    def test_recovered_occurrence_links_earlier_remedy_without_rewriting_stream(self):
        self.events.chmod(0o644)
        failure_id = self.observe("FAILED", goal_revisions={"goal-1": 2})["event_id"]
        self.events.chmod(0o600)
        remedy = self.observe("VERIFIED", "verified-1", retry_of=failure_id, goal_revisions={"goal-1": 2})
        unrelated = self.observe("VERIFIED", "verified-2", retry_of="unrelated", goal_revisions={"goal-1": 2})
        different_goal = self.observe("VERIFIED", "verified-3", retry_of=failure_id, goal_revisions={"goal-1": 3})
        before = self.events.read_bytes()
        self.assertIn(remedy["event_id"], failure.todo(self.store)["unmatched_remedies"])
        self.assertEqual(failure.recover(self.store)["delivered"], [failure_id])
        result = failure.todo(self.store)
        self.assertEqual(result["incidents"][0]["verified_remedies"], [remedy["event_id"]])
        self.assertEqual(result["unmatched_remedies"], [unrelated["event_id"], different_goal["event_id"]])
        self.assertEqual(result["todo"], [])
        self.assertTrue(self.events.read_bytes().startswith(before))

    def test_late_direct_effect_links_only_the_same_request_scope(self):
        from harness import operations

        request = dict(request_id="effect-1", operation="measure", attempt_id="trial-1",
                       expected_effect=dict(target="bracket", artifact_revision="R1", checks={"clear": True}))
        evidence = dict(target="bracket", artifact_revision="R1", evidence="readback-1", values={"clear": True})
        self.events.chmod(0o644)
        earlier = operations.record_direct_result(self.store, request, dict(evidence, values={"clear": False}))
        self.events.chmod(0o600)
        valid = operations.record_direct_result(self.store, dict(request, attempt_id="trial-2"), evidence,
                                                retry_of=earlier["event_id"])
        other = operations.record_direct_result(self.store, dict(request, request_id="effect-2"), evidence,
                                                retry_of=earlier["event_id"])
        self.assertEqual(failure.recover(self.store)["delivered"], [earlier["event_id"]])
        result = failure.todo(self.store)
        self.assertEqual(result["incidents"][0]["verified_remedies"], [valid["event_id"]])
        self.assertEqual(result["unmatched_remedies"], [other["event_id"]])

    def test_collector_materializes_late_remedy_once_after_the_original(self):
        self.events.chmod(0o644)
        failure_id = self.observe("FAILED", goal_revisions={"goal-1": 2})["event_id"]
        self.events.chmod(0o600)
        self.observe("VERIFIED", "verified-1", retry_of=failure_id, goal_revisions={"goal-1": 2})
        self.observe("VERIFIED", "verified-2", retry_of=failure_id, goal_revisions={"goal-1": 3})
        self.assertEqual(capture.collect(self.store)["kinds"], {"failure": 1, "correction": 1})
        self.assertEqual(capture.collect(self.store)["collected"], 0)

    def test_collector_resumes_late_remedy_after_the_failure_append(self):
        self.events.chmod(0o644)
        failure_id = self.observe("FAILED")["event_id"]
        self.events.chmod(0o600)
        self.observe("VERIFIED", "late-remedy-1", retry_of=failure_id)
        self.observe("VERIFIED", "late-remedy-2", retry_of=failure_id)
        book = capture.logbook()
        real_append = book.Store.append

        def interrupted(log, entry, *args, **kwargs):
            if entry["kind"] == "correction":
                raise OSError("collector interrupted")
            return real_append(log, entry, *args, **kwargs)

        with patch.object(book.Store, "append", interrupted), self.assertRaises(OSError):
            capture.collect(self.store)
        self.assertEqual(capture.collect(self.store)["kinds"], {"correction": 2})
        self.assertEqual(capture.collect(self.store)["collected"], 0)

    def test_materialized_retry_requires_operation_session_and_channel_scope(self):
        def event(ident, status, **fields):
            return dict(event_id=ident, kind="operation", status=status, operation="measure", session="thread-1") | fields

        typed = event("typed", "FAILED", channel="effect")
        legacy = event("legacy", "FAILED")
        events = [
            typed, legacy,
            event("missing-channel", "VERIFIED", retry_of="typed", expected="VERIFIED", actual="VERIFIED"),
            event("different-operation", "VERIFIED", retry_of="legacy", operation="write"),
            event("different-session", "VERIFIED", retry_of="legacy", session="thread-2"),
            event("valid-legacy", "VERIFIED", retry_of="legacy"),
            event("valid-typed", "VERIFIED", retry_of="typed", channel="effect", expected="VERIFIED", actual="VERIFIED"),
        ]
        rows = list(enumerate(events, 1))
        entries = capture.entries(((row, end) for end, row in rows), "fixture")
        self.assertEqual([entry["event_id"] for entry, _ in entries if entry["kind"] == "correction"],
                         ["valid-legacy", "valid-typed"])

    def test_acknowledgment_leaves_incident_open(self):
        occurrence = self.observe("FAILED")
        acknowledgment = self.observe("ACKNOWLEDGED", "ack-1", retry_of=occurrence["event_id"])
        row, = failure.todo(self.store)["todo"]
        self.assertEqual(row["acknowledgments"], [acknowledgment["event_id"]])

    def test_grouped_reply_preserves_each_span_and_conflicts_on_changed_second(self):
        def check(end):
            rows = [dict(rule="passive-wording", start=a, end=b) for a, b in [(9, 20), (30, end)]]
            with patch.object(capture, "reply_findings", return_value=rows), patch.object(reply_linguistics, "_parser", return_value=None):
                return capture.check_reply(self.store, "The file was deleted. The log was removed.", source="group")

        self.assertEqual(check(41)["logged"], 1)
        original = self.events.read_bytes()
        self.assertNotIn(b"deleted", original)
        event, = self.rows()
        spans = event["spans"]
        self.assertEqual([(row["start"], row["end"]) for row in spans], [(9, 20), (30, 41)])
        self.assertEqual(len({row["id"] for row in spans}), 2)
        case, = failure.todo(self.store)["todo"]
        self.assertEqual(case["spans"], spans)
        self.assertEqual(case["source_event_id"], "group")
        self.assertEqual(check(41)["logged"], 0)
        self.assertEqual(self.events.read_bytes(), original)
        self.assertEqual(len(check(40)["conflicts"]), 1)
        self.assertTrue(self.events.read_bytes().startswith(original))
        self.assertEqual(check(40)["logged"], 0)
        conflict = self.rows()[-1]
        self.assertEqual(conflict["spans"][0], spans[0])
        self.assertEqual(conflict["spans"][1]["end"], 40)
        self.assertEqual(len(self.rows()), 2)

    def test_authorized_reply_excerpts_preserve_whitespace_and_all_positions(self):
        config = self.store.project / incidents._CONFIG
        config.write_text(json.dumps(json.loads(config.read_text()) | {"message_text": True}))
        with patch.object(reply_linguistics, "_parser", return_value=None):
            capture.check_reply(self.store, "The file was  deleted. The log was removed.", source="exact")
        event, = self.rows()
        self.assertEqual(json.loads(event["excerpt_json"]), ["was  deleted", "was removed"])
        def summary(enabled):
            return next(capture.entries([(event, 1)], "fixture", message_text=enabled))[0]["text"]
        self.assertIn("was removed", summary(True))
        self.assertNotIn("removed", summary(False))

    def test_reply_identity_survives_new_detector_groups_and_replay(self):
        passive = dict(rule="passive-wording", start=4, end=9)
        wait = dict(rule="waits-for-owner", start=0, end=3)
        decisions = dict(rule="settled-point", start=10, end=14, order="1:1")
        with patch.object(reply_linguistics, "_parser", return_value=None):
            for groups in ([passive], [wait, passive, decisions], [decisions, passive, wait]):
                with patch.object(capture, "reply_findings", return_value=groups):
                    capture.check_reply(self.store, "was a file deleted?", source="reply-1")
        rows = [row for row in self.rows() if row["kind"] == "reply.finding"]
        self.assertEqual(len(rows), 3)
        self.assertEqual({row["rule"] for row in rows}, {"passive-wording", "waits-for-owner", "settled-point"})

    def test_changed_finding_span_appends_one_conflict_and_keeps_original(self):
        def check(end):
            with patch.object(capture, "reply_findings", return_value=[dict(rule="passive-wording", start=0, end=end)]):
                return capture.check_reply(self.store, "worked", source="reply-1")

        original = check(3)
        old = self.events.read_bytes()
        conflict = check(4)
        self.assertEqual(original["logged"], 1)
        self.assertEqual(len(conflict["conflicts"]), 1)
        self.assertTrue(self.events.read_bytes().startswith(old))
        self.assertEqual(check(4)["logged"], 0)
        self.assertEqual(len(self.rows()), 2)

    def test_reply_storage_fallback_and_dual_failure_expose_stable_identity(self):
        text = "The file was deleted."
        with patch.object(failure, "_pending", side_effect=OSError("retry storage")), patch.object(reply_linguistics, "_parser", return_value=None):
            primary = capture.check_reply(self.store, text, source="reply-primary")
            self.events.chmod(0o644)
            unavailable = capture.check_reply(self.store, text, source="reply-needs-retry")
        self.assertEqual(primary["logged"], 1)
        missing, = unavailable["unavailable"]
        self.assertEqual(unavailable["logged"], 0)
        self.events.chmod(0o600)
        self.assertEqual(capture.check_reply(self.store, text, source="reply-needs-retry")["logged"], 1)
        self.assertEqual(self.rows()[-1]["event_id"], missing)

    def test_reply_pending_recovery_applies_current_message_permission(self):
        config = self.store.project / incidents._CONFIG
        controls = json.loads(config.read_text())
        config.write_text(json.dumps(dict(controls, message_text=True)))
        self.events.chmod(0o644)
        with patch.object(reply_linguistics, "_parser", return_value=None):
            checked = capture.check_reply(self.store, "The file was deleted.", source="reply-queued")
        ident, = checked["pending"]
        config.write_text(json.dumps(dict(controls, message_text=False)))
        self.events.chmod(0o600)
        self.assertEqual(failure.recover(self.store)["delivered"], [ident])
        self.assertNotIn("message", self.rows()[0])

    def test_detector_receipt_covers_zero_findings_and_optional_fallback(self):
        for detector in ("spacy-en-dependency", "unavailable", "no_english_passive_auxiliary"):
            with patch.object(reply_linguistics, "passive_findings", return_value=([], detector)):
                self.assertEqual(capture.run(self.store, "check", reply="The tool ran.")["total"], 0)
        checks = capture.collector_status(self.store)["last"]["detector_checks"]
        self.assertEqual(checks["deterministic"]["revision"], capture.RULE)
        self.assertEqual(checks["linguistic"]["language"], "en")
        self.assertFalse(checks["linguistic"]["ran"])
        self.assertEqual(capture.collector_status(self.store)["linguistic_detectors"],
                         {name: 1 for name in ("spacy-en-dependency", "unavailable", "no_english_passive_auxiliary")})

    def test_detector_receipt_migrates_an_older_collector(self):
        import sqlite3
        from contextlib import closing

        capture.run(self.store, "check", reply="The tool ran.")
        with closing(sqlite3.connect(self.store.base / "collector.sqlite3")) as db, db:
            db.execute("ALTER TABLE receipts DROP COLUMN linguistic_detector")
        self.assertEqual(capture.collector_status(self.store)["linguistic_detectors"], {})
        with patch.object(reply_linguistics, "passive_findings", return_value=([], "unavailable")):
            capture.run(self.store, "check", reply="The tool ran.")
        report = capture.collector_status(self.store)
        self.assertEqual(report["completed"], 2)
        self.assertEqual(report["linguistic_detectors"], {"unavailable": 1})

    @staticmethod
    def raise_error(error):
        raise error
