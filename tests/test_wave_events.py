from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from harness import checks, wave_events, wave_measurements
from kb import loop_statistics

ROOT = Path(__file__).resolve().parents[1]
TIMES = ("2026-01-01T10:00:00+00:00", "2026-01-01T11:00:00+00:00", "2026-01-01T12:00:00+00:00")


def amount(value, unit="bytes"):
    return dict(value=value, unit=unit, source="fixture counter")


class WaveEvents(unittest.TestCase):
    def setUp(self):
        disposable = tempfile.TemporaryDirectory()
        self.addCleanup(disposable.cleanup)
        self.root = Path(disposable.name).resolve()
        self.db = self.root / "derived.sqlite3"

    def test_native_response_scope_replay_review_and_cutoff(self):
        path = self.root / "private.jsonl"
        usage = dict(input_tokens=10, cached_input_tokens=8, output_tokens=4,
                     reasoning_output_tokens=1, total_tokens=14, cache_write_input_tokens=0)
        record = dict(session_id="s", thread_id="s", turn_id="a", response_id="r", model="model",
                      usage=usage, turn_token_usage=usage, thread_token_usage={"input_tokens": 500})
        rows = [("session_meta", dict(id="s", thread_source="user", model_provider="provider")),
                ("turn_context", dict(turn_id="a", model="model", effort="low")),
                ("token_usage_record", record), ("token_usage_record", record),
                ("token_usage_record", dict(record, thread_id="child", response_id="child")),
                ("event_msg", dict(type="raw_response_completed", response_id="review",
                                   guardian=dict(parent_turn_id="a", model="reviewer"), token_usage=usage)),
                ("response_item", dict(content="private content")),
                ("token_usage_record", dict(record, response_id="late"))]
        def write():
            path.write_text("".join(json.dumps(dict(timestamp=TIMES[2 if i == 7 else 0], type=k, payload=p)) + "\n"
                                    for i, (k, p) in enumerate(rows)))
        write()
        def read():
            return wave_events.native_usage(self.root, path, "s", ["a"], TIMES[1])
        result = read()
        self.assertNotIn("private content", json.dumps(result))
        group, = result["coordinator"]
        self.assertEqual(group["responses"], 1)
        self.assertEqual(group["reconciliation"], "MATCH")
        self.assertEqual(group["metrics"]["input_tokens"]["observed"], 10)
        self.assertEqual(result["automatic_review"][0]["responses"], 1)
        rows.append(("token_usage_record", dict(record, response_id="partial",
                     usage=dict(usage, output_tokens=None), turn_token_usage={"input_tokens": "private content"})))
        write()
        partial = read()
        group, = partial["coordinator"]
        self.assertEqual(group["metrics"]["output_tokens"]["missing"], 1)
        self.assertEqual(group["reconciliation"], "UNAVAILABLE")
        self.assertNotIn("private content", json.dumps(partial))
        rows.pop()
        rows.append(("token_usage_record", dict(record, response_id="different")))
        write()
        self.assertEqual(read()["coordinator"][0]["reconciliation"], "MISMATCH")
        rows.pop()
        rows.append(("token_usage_record", dict(record, usage=dict(usage, input_tokens=0))))
        write()
        result = read()
        self.assertEqual(result["conflicting_ids"], ["r"])
        self.assertNotEqual(result["coordinator"][0]["reconciliation"], "MATCH")
        with self.assertRaises(ValueError):
            wave_events.native_usage(self.root, path, "other", ["a"], TIMES[1])

    def record(self, name, index=0, **fields):
        defaults = dict(attempt_id="A", producer="producer", scope="tracked")
        with patch.object(wave_events, "_now", return_value=TIMES[index]):
            return wave_events.capture(self.root, "provider", event_id=name, **dict(defaults, **fields))

    def view(self, cutoff=None):
        rows, errors = wave_events.replay(self.root)
        self.assertEqual(errors, [])
        return wave_events.summarize(rows, cutoff=cutoff)

    def cli(self, name, *options, status=0):
        result = subprocess.run([sys.executable, "-B", str(ROOT / "kb/loop_statistics.py"),
                                 "--root", str(self.root), name, "--file", str(self.db), *options],
                                cwd=ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, status, result.stderr + result.stdout)
        return json.loads(result.stdout)

    def test_retry_and_equal_times_count_each_attempt_once(self):
        self.record("receipt", goals={"draft": "1", "check": "2"}, metrics={"prompt_wire_bytes": amount(8)})
        self.record("receipt", 1, goals={"draft": "1", "check": "2"}, metrics={"prompt_wire_bytes": amount(8)})
        self.record("failed", attempt_id="B", outcome="FAILED", metrics={"prompt_wire_bytes": amount(3)})
        self.record("verified", attempt_id="C", outcome="PASS", independent_check="checker",
                    metrics={"prompt_wire_bytes": amount(2)})
        view = self.view()
        self.assertEqual(view["receipts"], 4)
        self.assertEqual(view["effective_events"], 3)
        scope, = view["scopes"]
        self.assertEqual([row["attempt_id"] for row in scope["attempts"]], ["A", "B", "C"])
        self.assertEqual(scope["metrics"]["prompt_wire_bytes"]["known"][0]["amount"], 13)
        self.assertEqual(scope["attempts"][0]["original_goals"], [dict(id="check", revision="2"),
                                                                  dict(id="draft", revision="1")])
        self.assertEqual(scope["attempts"][1]["goal_mapping"], "unavailable")
        self.assertIsNone(view["whole_wave_totals"])

    def test_late_correction_preserves_original_cutoff(self):
        earlier = self.record("original", goals={"draft": "1"}, metrics={"cost": amount(3, "USD")})
        self.record("change", 2, corrects="original", goals={"draft": "1"}, metrics={"cost": amount(4, "USD")})
        cutoff = self.view(TIMES[1])
        self.assertEqual(cutoff["late"][0]["event_id"], "change")
        self.assertEqual(cutoff["scopes"][0]["metrics"]["cost"]["known"][0]["amount"], 3)
        self.assertEqual(self.view()["scopes"][0]["metrics"]["cost"]["known"][0]["amount"], 4)
        self.assertTrue((self.root / earlier["path"]).is_file())

    def test_retains_distinct_scopes_and_unavailable_provider_counters(self):
        self.record("scope-one", metrics={"encoded_input_bytes": amount(10)})
        self.record("scope-two", scope="different", metrics={"encoded_input_bytes": amount(50)})
        self.record("missing-callback", attempt_id="B", outcome="UNKNOWN", metrics={"input_tokens": dict(value=None)})
        self.record("missing-attempt-identity", attempt_id=None, consumer="receiver")
        scopes = {entry["scope"]: entry for entry in self.view()["scopes"]}
        tracked = scopes["tracked"]
        self.assertEqual(tracked["unassigned_events"], ["missing-attempt-identity"])
        self.assertEqual(tracked["metrics"]["input_tokens"]["status"], "UNAVAILABLE")
        self.assertEqual(tracked["metrics"]["encoded_input_bytes"]["status"], "PARTIAL")
        self.assertEqual(tracked["metrics"]["encoded_input_bytes"]["known"][0]["amount"], 10)
        self.assertEqual(scopes["different"]["metrics"]["encoded_input_bytes"]["known"][0]["amount"], 50)

    def test_primary_failure_retains_the_receipt_and_reports_the_error(self):
        primary = self.root / wave_events.PRIMARY
        primary.parent.mkdir()
        primary.write_text("owner file")
        receipt = self.record("fallback", metrics={"input_tokens": amount(3, "tokens")})
        self.assertEqual(receipt["status"], "RECORDED")
        self.assertTrue(receipt["path"].startswith(str(wave_events.FALLBACK)))
        self.assertEqual(primary.read_text(), "owner file")
        rows, errors = wave_events.replay(self.root)
        self.assertEqual(len(errors), 1)
        self.assertEqual(rows[0]["event"]["capture_errors"][0]["path"], str(wave_events.PRIMARY))
        self.assertEqual(wave_events.summarize(rows)["scopes"][0]["metrics"]["input_tokens"]["known"][0]["amount"], 3)

    def test_unavailable_capture_does_not_stop_its_caller_and_recovers(self):
        for parent in (wave_events.PRIMARY.parent, wave_events.FALLBACK.parent):
            (self.root / parent).write_text("restricted path")
        receipt = self.record("failed-capture")
        self.assertEqual(receipt["status"], "UNAVAILABLE")
        self.assertEqual(len(receipt["capture_errors"]), 2)
        (self.root / wave_events.PRIMARY.parent).unlink()
        self.assertEqual(self.record("failed-capture", 1)["status"], "RECORDED")
        rows, _ = wave_events.replay(self.root)
        self.assertEqual(len(rows), 1)

    def test_conflicting_charge_retains_independent_metrics(self):
        self.record("producer", once=True, metrics={"cost": amount(4, "USD")})
        self.record("producer", 1, once=True, metrics={"cost": amount(5, "USD")})
        self.record("receiver", metrics={"response_wire_bytes": amount(72)})
        view = self.view()
        self.assertEqual(view["conflicts"], ["producer"])
        scope = view["scopes"][0]
        self.assertEqual(scope["attempts"][0]["metric_conflicts"], ["cost"])
        self.assertEqual(scope["metrics"]["cost"]["status"], "UNAVAILABLE")
        self.assertEqual(scope["metrics"]["response_wire_bytes"]["known"][0]["amount"], 72)

    def test_invalid_or_branching_corrections_preserve_original_goal_revision(self):
        original = dict(goals={"G": "1"}, metrics={"cost": amount(1, "USD")})
        self.record("source", **original)
        self.record("wrong-revision", 1, corrects="source", goals={"G": "2"})
        self.record("branch-one", 1, corrects="source", **original)
        self.record("branch-two", 2, corrects="source", **original)
        view = self.view()
        self.assertEqual(view["unresolved_corrections"], ["branch-one", "branch-two", "wrong-revision"])
        self.assertEqual(view["scopes"][0]["attempts"][0]["event_ids"], ["source"])

    def test_interrupted_rebuild_recovers_with_cli_and_retains_prior_tables(self):
        self.record("original", metrics={"response_wire_bytes": amount(72)})
        iteration = self.root / "loops/demo/iteration-1"
        iteration.mkdir(parents=True)
        tables = {name: [] for name in loop_statistics.COLUMNS}
        tables["iteration"] = [dict(iteration_id="prior", loop="prior", number=1, area=None, target=None,
                                    commit_id=None, started=None, ended=None, report="p", report_sha256="hash")]
        loop_statistics.store(self.db, "prior", tables)
        part = self.db.with_name(self.db.name + ".part")
        part.write_text("interrupted rebuild")
        result = self.cli("build")
        first = self.cli("wave")
        self.assertEqual(result["kept_without_report"], ["prior"])
        self.assertEqual(result["wave"]["receipts"], 1)
        self.assertEqual(first["scopes"][0]["metrics"]["response_wire_bytes"]["known"][0]["amount"], 72)
        self.assertFalse(part.is_file())
        self.assertEqual(self.cli("build")["wave"]["receipts"], 1)
        self.assertEqual(self.cli("wave"), first)

    def test_unreadable_input_retains_previous_wave_and_fresh_input(self):
        bad = self.record("original", metrics={"encoded_input_bytes": amount(72)})
        self.cli("build")
        (self.root / bad["path"]).write_text(json.dumps({"invalid": True}))
        self.record("independent", attempt_id="B", metrics={"encoded_input_bytes": amount(2)})
        result = self.cli("build", status=1)
        self.assertEqual(result["wave"]["retained_without_input"], [bad["path"]])
        self.assertEqual(result["unreadable"][0]["path"], bad["path"])
        view = self.cli("wave")
        self.assertEqual(view["scopes"][0]["metrics"]["encoded_input_bytes"]["known"][0]["amount"], 74)
        self.assertEqual(view["replay"]["retained_without_input"], [bad["path"]])

    def test_transport_operation_keeps_its_start_and_respects_thread_and_cutoff(self):
        scope = dict(measurement="transport", channel="mcp", operation="actions")
        for thread, caller in (("fix", "project-hook-evidence"), ("other", "inspect")):
            for index, outcome in enumerate(("STARTED", "RETURNED")):
                with patch.object(wave_events, "_now", return_value=TIMES[index]):
                    wave_events.capture(self.root, "mcp", event_id=thread + outcome, producer="actions",
                                        thread=thread, attempt_id="same", scope=scope, outcome=outcome,
                                        caller=caller if index else "actions")
        self.cli("build")
        args = ["wave", "--operation", "project-hook-evidence"]
        earlier = self.cli(*args, "--cutoff", TIMES[0])
        self.assertEqual(earlier["effective_events"], 0)
        self.assertEqual([item["event_id"] for item in earlier["late"]], ["fixRETURNED"])
        view = self.cli(*args)
        self.assertEqual(view["receipts"], 2)
        attempt, = view["scopes"][0]["attempts"]
        self.assertCountEqual(attempt["event_ids"], ["fixSTARTED", "fixRETURNED"])
        self.assertEqual(attempt["transport"]["terminal"], "RETURNED")
        self.assertEqual(attempt["transport"]["starts"], 1)
        self.assertEqual(self.cli(*args, "--thread", "other")["receipts"], 0)
        self.assertEqual(len(self.cli("wave")["scopes"][0]["attempts"]), 2)

    def test_wave_filters_preserve_cross_scope_conflicts_and_revisions(self):
        self.record("base", metrics={"input_tokens": amount(3, "tokens")})
        self.record("revision", 1, corrects="base", metrics={"input_tokens": amount(5, "tokens")})
        self.record("overlap", 1, scope="tracked")
        self.record("overlap", 1, scope="tracked-other")
        self.record("tool", 1, scope={"operation": "lookup"})
        self.record("later", 2)
        self.cli("build")
        view = self.cli("wave", "--scope", "tracked", "--since", TIMES[1], "--cutoff", TIMES[1])
        self.assertEqual(view["conflicts"], ["overlap"])
        self.assertEqual(view["effective_events"], 1)
        self.assertEqual(view["scopes"][0]["metrics"]["input_tokens"]["known"][0]["amount"], 5)
        self.assertEqual([r["event_id"] for r in view["late"]], ["later"])
        self.assertNotIn("tracked-other", json.dumps(view))
        self.assertEqual(self.cli("wave", "--operation", "lookup")["receipts"], 1)
        self.assertEqual(self.cli("wave", "--scope", "tracked", "--scope", "tracked-other")["receipts"], 5)
        self.assertEqual(self.cli("wave", "--since", TIMES[2], "--cutoff", TIMES[0])["effective_events"], 0)

    def test_lost_database_replays_partial_events_and_corrections(self):
        self.record("original")
        self.record("update", 1, corrects="original", metrics={"disk_write_bytes": amount(40)})
        self.cli("build")
        self.db.unlink()
        self.cli("build")
        view = self.cli("wave", "--cutoff", TIMES[0])
        self.assertEqual(view["late"][0]["event_id"], "update")
        self.assertEqual(view["scopes"][0]["metrics"]["disk_write_bytes"]["status"], "UNAVAILABLE")
        self.assertEqual(self.cli("wave")["scopes"][0]["metrics"]["disk_write_bytes"]["known"][0]["amount"], 40)

    def test_wire_comparisons_keep_prompt_and_response_separate(self):
        def measured(bytes_, *, basis="wire"):
            return dict(known=[dict(amount=bytes_, unit="bytes", basis=basis, status="measured")], coverage="observed")

        def arm(prompt, response):
            return dict(verified=1, eligible=1, elapsed_seconds=10, attempts_coverage="complete",
                        per_verified={"full_cost": None}, metrics=dict(prompt_wire_bytes=measured(prompt),
                                                                       response_wire_bytes=measured(response)))

        arms = dict(before=arm(50, 80), after=arm(30, 95))
        policy = dict(verified_tasks=0, elapsed_seconds=0, full_cost=0, prompt_wire_bytes=1, response_wire_bytes=2)

        def compare():
            return wave_measurements._comparison(arms, policy, True, "cutoff-proof", "census-proof")

        complete = compare()
        self.assertEqual(complete["prompt_wire_bytes"]["change"], -20)
        self.assertEqual(complete["response_wire_bytes"]["change"], 15)
        self.assertEqual(complete["prompt_wire_bytes"]["denominator"], "audited producer attempts")
        self.assertIsNone(complete["full_cost"]["change"])
        arms["after"]["metrics"]["response_wire_bytes"] = measured(95, basis="encoded")
        mismatch = compare()
        self.assertEqual(mismatch["prompt_wire_bytes"]["change"], -20)
        self.assertIsNone(mismatch["response_wire_bytes"]["change"])
        arms["after"]["attempts_coverage"] = "unknown"
        self.assertIsNone(compare()["prompt_wire_bytes"]["change"])

    def test_idempotent_wave_write_recovers_fallback_without_a_duplicate(self):
        primary = self.root / wave_events.PRIMARY
        primary.parent.mkdir()
        primary.write_text("owner file")
        before = self.record("once", once=True, metrics={"cost": amount(3, "USD")})
        primary.unlink()
        after = self.record("once", 1, once=True, metrics={"cost": amount(3, "USD")})
        self.assertEqual(before["path"], after["path"])
        view = self.view()
        self.assertEqual(view["receipts"], 1)
        self.assertEqual(view["scopes"][0]["metrics"]["cost"]["known"][0]["amount"], 3)
        (self.root / after["path"]).write_text("{}")
        recovered = self.record("once", 2, once=True, metrics={"cost": amount(3, "USD")})
        rows, errors = wave_events.replay(self.root)
        self.assertEqual([row["path"] for row in rows], [recovered["path"]])
        self.assertEqual([row["path"] for row in errors], [after["path"]])

    def aged(self, path, day):
        """Give a receipt the file time of a finished UTC day."""
        moment = datetime(2026, 1, day, 12, tzinfo=timezone.utc).timestamp()
        os.utime(self.root / path, (moment, moment))
        return path

    def two_days(self):
        for index in range(6):
            fields = dict(once=True) if index % 2 else {}
            self.aged(self.record(f"event-{index}", outcome="caf\u00e9 \u2028", **fields)["path"], 1 + index // 3)
        self.record("today")
        return wave_events.replay(self.root)

    def names(self):
        return sorted(path.name for path in (self.root / wave_events.PRIMARY).iterdir())

    def test_pack_joins_each_finished_day_and_replay_gives_equal_events(self):
        before = self.two_days()
        found = wave_events.pack(self.root)
        self.assertEqual((found["days"], found["files"], found["errors"]), (2, 6, []))
        self.assertEqual(wave_events.replay(self.root), before)
        names = self.names()
        self.assertEqual([name for name in names if name.startswith("wave-")],
                         ["wave-2026-01-01.jsonl.gz", "wave-2026-01-02.jsonl.gz"])
        self.assertEqual(sum(name.endswith(".json") for name in names), 1)
        self.assertEqual((self.root / wave_events.PRIMARY / "wave-2026-01-01.jsonl.gz").stat().st_mode & 0o777, 0o600)
        self.assertEqual(wave_events.pack(self.root)["files"], 0)
        self.assertEqual(self.names(), names)

    def test_capture_finds_an_observation_of_a_packed_day_and_writes_no_second_one(self):
        first = self.record("once", once=True, metrics={"cost": amount(3, "USD")})
        self.aged(first["path"], 1)
        self.aged(self.record("other")["path"], 1)
        wave_events.pack(self.root)
        names = self.names()
        self.assertEqual(self.record("once", 1, once=True, metrics={"cost": amount(3, "USD")}), first)
        self.assertEqual(self.names(), names)
        self.record("new", 1, once=True)
        self.assertEqual(len(self.names()), len(names) + 1)

    def test_a_stop_before_the_removal_gives_each_event_once_and_the_next_pack_ends_the_work(self):
        before = self.two_days()
        with patch.object(Path, "unlink", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            wave_events.pack(self.root)
        self.assertIn("wave-2026-01-01.jsonl.gz", self.names())
        self.assertEqual(sum(name.endswith(".json") for name in self.names()), 7)
        self.assertEqual(wave_events.replay(self.root), before)
        self.assertEqual(wave_events.pack(self.root)["files"], 6)
        self.assertEqual(wave_events.replay(self.root), before)

    def test_an_event_that_arrives_during_the_pack_stays(self):
        self.two_days()
        replace, late = os.replace, []

        def arrive(source, target):
            replace(source, target)
            if not late:
                late.append(self.aged(self.record("late")["path"], 1))

        with patch.object(wave_events.os, "replace", side_effect=arrive):
            wave_events.pack(self.root)
        self.assertTrue((self.root / late[0]).is_file())
        rows, errors = wave_events.replay(self.root)
        self.assertEqual((len(rows), errors), (8, []))
        self.assertEqual(wave_events.pack(self.root)["files"], 1)       # The late event joins the packed day.
        self.assertEqual(wave_events.replay(self.root), (rows, []))

    def test_a_damaged_receipt_or_pack_keeps_the_other_receipts(self):
        self.two_days()
        folder = self.root / wave_events.PRIMARY
        damaged = folder / ("0" * 64 + ".json")
        damaged.write_text("{}")
        damaged.chmod(0o600)
        self.aged(damaged, 1)
        found = wave_events.pack(self.root)
        self.assertEqual((found["files"], len(found["errors"])), (6, 1))
        self.assertTrue(damaged.is_file())
        day = folder / "wave-2026-01-02.jsonl.gz"
        day.write_bytes(day.read_bytes()[:-9])
        rows, errors = wave_events.replay(self.root)
        self.assertGreaterEqual(len(rows), 4)
        self.assertEqual({Path(row["path"]).name for row in errors}, {damaged.name, day.name})
        self.aged(self.record("late")["path"], 2)
        self.assertEqual(wave_events.pack(self.root)["files"], 0)       # A damaged day takes no further receipt.
        self.assertIn("late", {row["event"]["event_id"] for row in wave_events.replay(self.root)[0]})

    def test_an_end_after_the_receipt_stays_in_the_receipt_with_a_warning(self):
        with checks.collected_warnings() as warnings:
            self.assertEqual(self.record("future", ended_at=TIMES[1])["status"], "RECORDED")
        self.assertIn("wave event times must be ordered and no later than its receipt", warnings[0])
        self.assertEqual(self.view()["receipts"], 1)

    def test_invalid_metrics_do_not_write_a_receipt(self):
        self.assertEqual(self.record("bad-charge", metrics={"cost": amount(float("nan"), "USD")})["status"], "UNAVAILABLE")
        self.assertEqual(self.record("bad-metrics", metrics=[])["status"], "UNAVAILABLE")
        self.assertEqual(self.view()["receipts"], 0)


if __name__ == "__main__":
    unittest.main()
