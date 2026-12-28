"""Check journal coverage separately from actual caller decisions."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness import capture, cli, operations, memory_report as report, reported_work
from harness.state import Store


class MemoryReport(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name).resolve())
        self.store.base = self.store.project / "state"
        self.row = dict(id="reported:r", revision=1, commit="123abc")
        self.given = dict(object="private-object", goal="g", result="ok", checks={"passed": ["proof"]},
                          decisions=[dict(decision="keep", reason="private-reason")], commit="123abc")
        self.record = dict(actor=self.store.actor, project=self.store.key, session=self.store.session,
                           revisions=[dict(given=self.given, revision=1, recorded_at=1)])
        self.state = dict(reported_work={"reported:r": self.record})
        self.key = reported_work.event_key(self.store, "reported:r", 1)
        self.event = dict(kind="work.reported", revision=1, failures=1, event_id=self.key)

    def direct(self, events=None, tasks=None, waiting=()):
        return report._direct(self.store, self.state, [self.event] if events is None else events,
                              {self.key}, [("123abc", "complete")], True,
                              [self.row] if tasks is None else tasks, waiting)

    def test_closed_trace(self):
        result = self.direct()
        self.assertEqual(result["inventory"]["qualifying"], 1)
        self.assertEqual(result["links"], {"consolidated": 1})
        self.assertEqual(result["project_milestones"]["matching_commit"], 1)

    def test_success_without_finding(self):
        self.event["failures"] = 0
        self.assertEqual(self.direct()["links"], {"no_finding_required": 1})

    def test_rejected_alternative_with_failing_check(self):
        self.given["checks"] = {"failed": ["counterexample"]}
        self.given["decisions"][0]["alternatives"] = ["discard"]
        self.assertEqual(self.direct()["inventory"]["qualifying"], 1)

    def test_conflicting_capture(self):
        self.assertEqual(self.direct([self.event, dict(self.event, revision=2)])["links"], {"conflicting_capture": 1})

    def test_delayed_collection(self):
        self.assertEqual(self.direct(waiting={self.key})["links"], {"awaiting_collection": 1})

    def test_no_capture(self):
        self.assertEqual(self.direct([])["links"], {"capture_not_observed": 1})

    def test_no_reason(self):
        self.given["decisions"] = []
        self.assertEqual(self.direct()["inventory"]["qualifying"], 0)

    def test_wrong_commit(self):
        self.assertEqual(self.direct(tasks=[dict(self.row, commit="abc")])["inventory"]["wrong_commit"], 1)

    def test_wrong_session_and_same_commit(self):
        self.record["session"] = "elsewhere"
        result = self.direct()
        self.assertEqual(result["records"], 0)
        self.assertEqual(result["inventory"]["absent"], 1)

    def test_duplicate_excluded_and_conflicting_expectations(self):
        tasks = [self.row, self.row, dict(eligible=False), dict(self.row, revision=2)]
        inventory = self.direct(tasks=tasks)["inventory"]
        self.assertEqual([inventory[k] for k in ("eligible", "excluded", "conflicting", "submitted")], [1, 1, 1, 0])

    def test_no_inventory_or_capture_creates_no_files(self):
        value = cli.control(self.store, "/eng_sk_memory stats")
        self.assertIsNone(value["direct"]["inventory"]["eligible"])
        self.assertNotIn("rows", value["direct"])
        self.assertFalse(self.store.base.exists())

    def test_private_text_and_read_only(self):
        with patch.object(self.store, "snapshot", return_value=self.state):
            value = cli.control(self.store, "/eng_sk_memory report")
        self.assertEqual(value["direct"]["rows"][0]["event_id"], self.key)
        self.assertNotIn("private-", json.dumps(value))

    def test_actual_capture_cursor(self):
        capture.turn_on(self.store)
        reported_work.record(self.store, dict(self.given, id="r", failures=["fault"]),
                             private_text=operations.PRIVATE_TEXT, allowed=lambda s: None, command=str)
        view = lambda: report.read(self.store, detail=True)["direct"]["links"]
        self.assertEqual(view(), {"awaiting_collection": 1})
        capture.collect(self.store, dispatch=False)
        self.assertEqual(view(), {"consolidation_not_observed": 1})

    def test_invalid_args(self):
        for suffix in ("", "stats ALL", "report --write"):
            with self.assertRaises(ValueError):
                cli.control(self.store, "/eng_sk_memory " + suffix)

    def test_missing_ledger_does_not_hide_inventory(self):
        with patch.object(report, "_ledger", side_effect=OSError), patch.object(self.store, "snapshot", return_value=self.state):
            result = report.read(self.store, inventory=[self.row])
        self.assertIn("DreamOn ledger", result["gaps"])
        self.assertEqual(result["direct"]["inventory"]["submitted"], 1)

    def test_collector_failure_preserves_reads(self):
        with patch.object(capture, "collector_status", side_effect=OSError):
            result = report.read(self.store)
        self.assertIsNone(result["collector"])
        self.assertEqual(result["read_timing"]["calls"], 0)

    def test_malformed_entry(self):
        self.record["revisions"] = []
        self.assertEqual(self.direct()["links"], {"damaged": 1})

    def trace(self, *, used=True, refs=None, reverse=False, reason="why", duplicate=False, revision=1):
        import copy
        source = "reported:prior"
        entry = copy.deepcopy(self.record)
        self.state["reported_work"][source] = entry
        original = dict(self.event, event_id=reported_work.event_key(self.store, source, 1))
        call = dict(event_id="lookup", kind="use", family="recall", returned_revisions=[reported_work.digest([source, 1])], refs=[source] if refs is None else refs)
        self.given.update(duties=dict(d=dict(source=source, requires="earlier check", kind="memory", revision=revision)),
                          observations=dict(d=dict(status="observed", query="lookup", revision=revision, reason=reason,
                                                   retrieved=True, used=used, evidence="check")))
        events = [original, call, self.event]
        if duplicate:
            events.append(call)
        return self.direct(events[::-1] if reverse else events)["recall_dispositions"]

    def test_direct_applied(self):
        self.assertEqual(self.trace(), {"reported_use": 1})

    def test_direct_rejected(self):
        self.assertEqual(self.trace(used=False), {"reported_rejection": 1})

    def test_direct_multiple_references(self):
        self.assertEqual(self.trace(refs=["other", "reported:prior"]), {"reported_use": 1})

    def test_direct_stale(self):
        self.assertEqual(self.trace(revision=2), {"source_gap": 1})

    def test_direct_wrong_reference(self):
        self.assertEqual(self.trace(refs=[]), {"reference_gap": 1})

    def test_direct_late_use(self):
        self.assertEqual(self.trace(reverse=True), {"order_or_identity_gap": 1})

    def test_direct_missing_reason(self):
        self.assertEqual(self.trace(reason=None), {"decision_gap": 1})

    def test_direct_conflict(self):
        self.assertEqual(self.trace(duplicate=True), {"query_gap": 1})
