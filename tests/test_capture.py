"""The event capture through its terminal command, in a separate project with its own home folder."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

PACKAGE = Path(__file__).resolve().parents[1]
LOGBOOK = PACKAGE / "skills/verified-improvement/logbook.py"


class CaptureTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.remove, temporary)
        home = Path(temporary.name).resolve()
        self.root = home / "plant"
        self.root.mkdir()
        self.env = {key: value for key, value in os.environ.items() if not key.startswith("ENGINEERING_SKILLS_")}
        self.env.update(HOME=str(home), XDG_STATE_HOME=str(home / "state"), XDG_CONFIG_HOME=str(home / "config"))
        self.config = self.root / ".engineering-skills/capture.json"
        self.events_file = self.root / "_local/workflow-evidence.md"

    def remove(self, temporary):
        """A collection that a command started as its own process can still write a file during the removal."""
        for _ in range(200):
            try:
                return temporary.cleanup()
            except OSError:
                time.sleep(.05)
        temporary.cleanup()

    def script(self, name, *arguments, text=None, code=0):
        result = subprocess.run([sys.executable, "-B", str(PACKAGE / name), *map(str, arguments)], cwd=self.root, env=self.env,
                                input=text, text=True, capture_output=True)
        if code is not None:
            self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result

    def test_a_program_of_the_source_files_writes_no_event_into_its_bound_project(self):
        self.script("scripts/eng_sk.py", "capture", "on")
        self.config.with_name("binding.json").write_text("{}")
        program = ("from harness import capture, failure_observation as f; from harness.state import Store; import sys; "
                   "s = Store(sys.argv[1]); print(f.observe(s, 'mcp', 'FAILED', operation='discover', dispatch=False)['status'])")
        before = self.events_file.read_bytes()
        for place, expected in ((self.root, "DISABLED"), (self.root / "tmp/export", "DISABLED"),
                                (self.config.parent / "runtime/1", "RECORDED")):
            for name in ("harness", "skills/verified-improvement"):
                shutil.copytree(PACKAGE / name, place / name, ignore=shutil.ignore_patterns("__pycache__", "benchmark"))
            (place / "kb").mkdir(exist_ok=True)
            shutil.copy(PACKAGE / "kb/database.py", place / "kb")        # harness/state.py opens each database with it
            result = subprocess.run([sys.executable, "-B", "-c", program, str(self.root)], cwd=place, env=self.env,
                                    text=True, capture_output=True)
            self.assertEqual(result.stdout.strip(), expected, result.stderr)
            self.assertEqual(self.events_file.read_bytes() == before, expected == "DISABLED")

    def test_the_entry_of_a_message_stays_complete_and_the_reply_gives_a_warning(self):
        self.script("scripts/eng_sk.py", "capture", "on")
        self.config.write_text(json.dumps(dict(json.loads(self.config.read_text()), message_text=True)))
        secret, address = "violet-" + "tractor-58", "marga" + "@plant-otter.org"
        words = "\n".join(("No, this is wrong again. The pump stops at 40 bar.", "pass" + "word:", secret, "", f"Write to {address}."))
        self.add(kind="submission", event_id="message-1", message=words)
        self.add(kind="interaction.signal", event_id="signal-1", submission_event_id="message-1", signal="insult", rule="direct-signals-7")
        reply = self.launcher("capture", "collect")
        entry, = [row for row in self.entries() if words in row["text"]]
        warned = [entry["text"].splitlines()[row["line"] - 1] for row in reply["warnings"] if row["field"] == "text"]
        self.assertEqual(warned, ["pass" + "word:", f"Write to {address}."])
        self.assertTrue(all(row["ref"] and row["reason"] for row in reply["warnings"]))

    def launcher(self, *arguments, text=None):
        return json.loads(self.script("scripts/eng_sk.py", *arguments, text=text).stdout)

    def prompt(self, words, **fields):
        self.script("scripts/eng_sk.py", "hook", text=json.dumps(dict(hook_event_name="UserPromptSubmit", prompt=words, cwd=str(self.root), **fields)))

    def rows(self):
        return [json.loads(line[len("ENGSK-INCIDENT v1 "):-len(" END")]) for line in self.events_file.read_text().splitlines() if line]

    def entries(self):
        return json.loads(self.script(LOGBOOK, "_local/project-log", "read", "improvement").stdout)["entries"]

    def add(self, **event):
        base = dict(captured_at="2026-01-01T00:00:00+00:00", project=self.key(), session=None)
        with self.events_file.open("a") as stream:
            stream.write("ENGSK-INCIDENT v1 " + json.dumps(base | event) + " END\n")

    def key(self):
        code = "import sys; sys.path.insert(0, sys.argv[1]); from harness.state import Store; print(Store().key)"
        return subprocess.run([sys.executable, "-B", "-c", code, str(PACKAGE)], cwd=self.root, env=self.env, text=True,
                              capture_output=True, check=True).stdout.strip()

    def settle(self, count):
        for _ in range(200):
            if len(self.entries()) >= count and self.launcher("capture", "status")["waiting"] == 0:
                return self.entries()
            time.sleep(.05)
        self.fail(f"the hook starts no complete collection: {self.entries()}")

    # Setting

    def test_on_creates_private_files_and_a_second_call_changes_nothing(self):
        self.assertEqual(self.launcher("capture", "status")["capture"], "not configured")
        first = self.launcher("capture", "on")
        self.assertEqual((first["capture"], first["events"], first["waiting"], len(first["created"])), ("on", 0, 0, 3))
        for path in (self.config, self.events_file):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.root / "_local/project-log").stat().st_mode & 0o777, 0o700)
        before = self.config.read_bytes()
        self.assertEqual(self.launcher("capture", "on")["created"], [])
        self.assertEqual(self.config.read_bytes(), before)

    def test_off_keeps_the_files_and_records_no_event(self):
        self.launcher("capture", "on")
        self.prompt("I never asked for a second pump.")
        self.settle(1)
        before = self.events_file.read_bytes()
        self.assertEqual(self.launcher("capture", "off")["capture"], "off")
        self.prompt("I never asked for a third pump.")
        self.launcher("recall", "pump")
        self.assertEqual(self.events_file.read_bytes(), before)
        self.assertEqual(len(self.entries()), 1)

    def test_off_without_a_setting_stores_the_answer(self):
        self.assertEqual(self.launcher("capture", "off")["capture"], "off")
        self.assertEqual(json.loads(self.config.read_text())["enabled"], False)
        self.assertFalse((self.root / "_local").exists())
        self.prompt("You used the wrong drawing.")
        self.assertEqual(self.launcher("capture", "status")["capture"], "off")
        self.assertEqual((self.launcher("capture", "on")["capture"], self.launcher("capture", "status")["events"]), ("on", 0))

    def test_the_file_of_a_stopped_call_blocks_no_change_of_the_setting(self):
        self.launcher("capture", "on")
        self.config.with_name("capture.json.new").write_text("{")
        for mode in ("off", "on", "off"):
            self.assertEqual(self.launcher("capture", mode)["capture"], mode)
        self.assertEqual(sorted(path.name for path in self.config.parent.glob("capture*")), ["capture.json", "capture.json.new"])

    def test_corrections_with_equal_text_give_one_row_of_similar_groups(self):
        self.launcher("capture", "on")
        for number in range(40):
            self.add(event_id=f"{number:032x}", kind="interaction.signal", signal="correction", rule="r")
        self.launcher("capture", "collect")
        self.script(LOGBOOK, "_local/project-log", "compact")
        reply = json.loads(self.script(LOGBOOK, "_local/project-log", "groups").stdout)
        self.assertEqual((reply["total"], [row["groups"] for row in reply["near"]], reply["signals"]["correction"]["count"]), (40, [40], 40))

    def test_on_uses_an_existing_log_and_keeps_its_entries_and_an_existing_event_file(self):
        self.launcher("capture", "on")
        self.script(LOGBOOK, "_local/project-log", "append", text=json.dumps(dict(
            kind="decision", project="plant", component="pump", author="owner", text="Use one pump.")))
        self.launcher("capture", "off")
        value = json.loads(self.config.read_text())
        self.config.write_text(json.dumps(dict(enabled=value["enabled"], path=value["path"])))
        self.assertEqual(self.launcher("capture", "on")["log"], "_local/project-log")
        self.assertEqual([row["text"] for row in self.entries()], ["Use one pump."])

    def test_a_wrong_folder_gets_a_refusal_and_no_setting(self):
        (self.root / "_local/notes").mkdir(parents=True, mode=0o700)
        (self.root / "_local/notes/plan.md").write_text("plan")
        for folder, reason in (("../log", "must stay under _local"), ("/tmp/log", "must stay under _local"), ("_local", "its own folder"),
                               ("_local/notes", "holds no project log")):
            with self.subTest(folder=folder):
                result = self.script("scripts/eng_sk.py", "capture", "on", "--log", folder, code=None)
                self.assertIn(reason, result.stdout + result.stderr)
                self.assertFalse(self.config.exists())
        os.symlink(self.root / "_local/notes", self.root / "_local/link")
        result = self.script("scripts/eng_sk.py", "capture", "on", "--log", "_local/link/log", code=None)
        self.assertIn("symbolic link", result.stdout + result.stderr)
        self.assertEqual([path.name for path in (self.root / "_local/notes").iterdir()], ["plan.md"])

    def test_status_names_an_absent_event_file_and_an_absent_log(self):
        self.launcher("capture", "on")
        self.events_file.rename(self.events_file.with_suffix(".old"))
        self.assertEqual(self.launcher("capture", "status")["capture"], "unavailable")
        self.events_file.with_suffix(".old").rename(self.events_file)
        (self.root / "_local/project-log").rename(self.root / "_local/moved")
        reply = self.launcher("capture", "status")
        self.assertEqual((reply["capture"], reply["waiting"]), ("on", None))
        self.assertIn("project log gives no state", reply["text"])

    # Collection

    def test_a_correction_becomes_one_open_interaction_without_its_words(self):
        self.launcher("capture", "on")
        self.prompt("You ignored my order. I never asked for a second pump.", session_id="s-1")
        row, = self.settle(1)
        self.assertEqual((row["kind"], row["signal"], row["repair"], row["project"]), ("interaction", "correction", "open", "plant"))
        self.assertIn("s-1", row["text"])
        self.assertNotIn("pump", json.dumps(row) + self.events_file.read_text())
        self.assertEqual(self.launcher("capture", "collect")["collected"], 0)
        self.assertEqual(len(self.entries()), 1)

    def test_the_owner_setting_stores_the_words(self):
        self.launcher("capture", "on")
        self.config.write_text(json.dumps(dict(json.loads(self.config.read_text()), message_text=True)))
        self.prompt("You ignored my order.\nUse one pump.")
        self.assertIn("Words of the message: You ignored my order. Use one pump.", self.settle(1)[0]["text"])

    def test_a_question_and_a_technical_text_become_no_entry(self):
        self.launcher("capture", "on")
        for words in ("Which pump fits a flow of 12 l/min?", "The seal is wrong by 2 mm in revision B.", "Status of the work please?"):
            self.prompt(words)
        self.launcher("capture", "collect")
        self.assertEqual(self.entries(), [])

    def test_a_failure_its_retry_and_the_recovery_share_one_case(self):
        self.launcher("capture", "on")
        self.add(event_id="a1", kind="operation", operation="measure", status="FAILED", failure_code="timeout")
        self.add(event_id="a2", kind="operation", operation="measure", status="BLOCKED", failure_code="timeout", retry_of="a1")
        self.add(event_id="a3", kind="operation", operation="measure", status="VERIFIED", retry_of="a2")
        self.add(event_id="b1", kind="operation", operation="measure", status="VERIFIED")
        self.assertEqual(self.launcher("capture", "collect")["kinds"], {"failure": 2, "correction": 1})
        rows = self.entries()
        self.assertEqual([row["case"] for row in rows], ["a1"] * 3)
        self.assertEqual([row.get("cause") for row in rows], ["measure: timeout", "measure: timeout", None])
        self.assertEqual(rows[2]["outcome"], "fixed")

    def test_another_project_and_an_incomplete_line_become_no_entry(self):
        self.launcher("capture", "on")
        self.add(event_id="other", project="another", kind="operation", operation="measure", status="FAILED")
        with self.events_file.open("a") as stream:
            stream.write('ENGSK-INCIDENT v1 {"event_id":"cut"')
        self.assertEqual(self.launcher("capture", "collect")["collected"], 0)
        with self.events_file.open("a") as stream:
            stream.write("\n")
        self.add(event_id="next", kind="operation", operation="measure", status="FAILED")
        self.assertEqual(self.launcher("capture", "collect")["collected"], 1)

    def test_collection_replays_only_the_damaged_complete_frame(self):
        self.launcher("capture", "on")
        self.add(event_id="first", kind="operation", operation="measure", status="FAILED")
        self.add(event_id="gap", kind="operation", operation="measure", status="FAILED")
        self.add(event_id="last", kind="operation", operation="measure", status="FAILED")
        first, gap, last = self.events_file.read_bytes().splitlines(keepends=True)
        damaged = gap.replace(b'"event_id"', b'"event-ix"')
        self.assertNotEqual(damaged, gap)
        self.events_file.write_bytes(first + damaged + last + b"ENGSK")
        initial = self.launcher("capture", "collect")
        self.assertEqual(initial["collected"], 2)
        self.assertEqual(initial["coverage"]["contiguous"], len(first))
        self.assertEqual(initial["coverage"]["verified_ranges"], [[0, len(first)], [len(first + gap), len(first + gap + last)]])
        self.assertEqual(initial["coverage"]["partial_start"], len(first + gap + last))
        self.events_file.write_bytes(first + gap + last)
        retry = self.launcher("capture", "collect")
        self.assertEqual(retry["collected"], 1)
        self.assertEqual(retry["coverage"]["pending"], [])
        self.assertEqual(retry["coverage"]["contiguous"], len(first + gap + last))
        self.assertCountEqual([row["event_id"] for row in self.entries()], ["first", "gap", "last"])

    def test_collection_recovers_report_links_behind_a_legacy_cursor(self):
        from contextlib import closing
        import re
        from unittest.mock import patch
        from harness import capture, dreamon_run, reported_work
        from harness.state import Store

        with patch.dict(os.environ, self.env, clear=True):
            store = Store(self.root)
            capture.turn_on(store)
            options = dict(private_text=re.compile(r"a^"), allowed=lambda state: None, command=str)
            linked = reported_work.record(store, dict(id="linked", failures=["existing log entry"]), **options)
            self.assertEqual(capture.collect(store, dispatch=False)["collected"], 1)
            old_ref = self.entries()[0]["event_id"]
            recovered = reported_work.record(store, dict(id="recover", failures=[
                f"captured failure {index}" for index in range(8)]), **options)
            recovered_event = reported_work.event_key(store, recovered["id"], 1)
            capture.turn_off(store)
            unmatched = reported_work.record(store, dict(id="unmatched", failures=["missing capture"]), **options)
            capture.turn_on(store)
            book = capture.logbook()
            with book.directory(self.root / capture.LOG) as fd:
                log = book.load(fd)
                log.state.pop("capture_coverage", None)
                log.state["collected"] = dict(path=self.events_file.name, bytes=self.events_file.stat().st_size)
                log.save()
            self.add(event_id="new", kind="operation", operation="measure", status="FAILED")
            before = self.events_file.read_bytes()
            counters = {}
            first = capture.collect(store, dispatch=False, accounting=counters)
            self.assertEqual((first["collected"], first["waiting"]), (2, 0))
            self.assertEqual(first["recovered_report_links"], 1)
            event_bytes = sum(len(line) for line in before.splitlines(keepends=True) if line.startswith(b"ENGSK-INCIDENT"))
            self.assertEqual((counters["examined"], counters["outputs"], counters["bytes_read"]), (3, 2, event_bytes))
            self.assertEqual(self.events_file.read_bytes(), before)
            with patch.object(book.Store, "after", side_effect=AssertionError("normal collection rescanned the log")):
                self.assertEqual(capture.collect(store, dispatch=False)["collected"], 0)
            self.assertCountEqual([row["event_id"] for row in self.entries()], [old_ref, recovered_event, "new"])

            errors = []
            with closing(dreamon_run.database(store, write=True)) as db:
                _, findings = dreamon_run.read_inputs(db, store, ("project",), True, errors)
                self.assertEqual(errors, [])
                db.commit()
                self.assertEqual(dreamon_run.read_inputs(db, store, ("project",), True, errors)[1], [])
            observations = [obs for finding in findings for obs in finding.get("observations", ())]
            self.assertEqual(len(observations), 10)
            self.assertEqual(len({obs["id"] for obs in observations}), 10)
            by_report = {obs["source"]["record_id"]: obs for obs in observations}
            self.assertEqual(by_report[linked["id"]]["evidence"], ["1:1", old_ref])
            self.assertEqual(by_report[unmatched["id"]]["source_status"], "unresolved")
            self.assertIsNone(by_report[unmatched["id"]]["source"]["log_ref"])
            recovered_observations = [obs for obs in observations if obs["source"]["record_id"] == recovered["id"]]
            self.assertEqual({obs["source"]["observation_index"] for obs in recovered_observations}, set(range(8)))
            self.assertTrue(all(obs["evidence"] == ["1:3", recovered_event] for obs in recovered_observations))

    def test_report_link_retry_preserves_new_collection_across_a_log_gap(self):
        from unittest.mock import patch
        from harness import capture
        from harness.state import Store

        self.launcher("capture", "on")
        self.add(event_id="linked", kind="work.reported", status="REPORTED", revision=1, failures=1)
        self.assertEqual(self.launcher("capture", "collect")["collected"], 1)
        self.add(event_id="missing", kind="work.reported", status="REPORTED", revision=1, failures=2)
        self.add(event_id="foreign", kind="work.reported", project="another", status="REPORTED", revision=1, failures=1)
        with patch.dict(os.environ, self.env, clear=True):
            store = Store(self.root)
            book = capture.logbook()
            folder = self.root / capture.LOG
            with book.directory(folder) as fd:
                log = book.load(fd)
                log.new_segment()
                log.state.pop("capture_coverage", None)
                log.state["collected"] = dict(path=self.events_file.name, bytes=self.events_file.stat().st_size)
                log.save()
            closed = folder / book.seg(1)
            original = closed.read_bytes()
            closed.write_bytes(original.replace(b'"event_id": "linked"', b'"event_id": "broken"'))
            self.assertNotEqual(closed.read_bytes(), original)
            self.add(event_id="new", kind="operation", operation="measure", status="FAILED")
            first = capture.collect(store, dispatch=False)
            self.assertEqual(first["kinds"], {"failure": 1})
            pending = first["coverage"]["pending"]
            self.assertEqual([(item["event"], item["kind"], item["log_ranges"]) for item in pending], [
                ("linked", "report_link", [{"first": "1:1", "last": "1:1"}]),
                ("missing", "report_link", [{"first": "1:1", "last": "1:1"}]),
            ])
            self.assertEqual(first["waiting"], 2)
            with patch.object(book.Store, "after", side_effect=AssertionError("unchanged log gap triggered a full scan")):
                repeated = capture.collect(store, dispatch=False)
                self.assertEqual((repeated["collected"], repeated["waiting"]), (0, 2))
            closed.write_bytes(original)
            with book.directory(folder) as fd:
                book.load(fd).compress(1)
            closed.write_bytes(original.replace(b'"event_id": "linked"', b'"event_id": "broken"'))
            retry = capture.collect(store, dispatch=False)
            self.assertEqual((retry["collected"], retry["recovered_report_links"], retry["waiting"]), (1, 1, 0))
            self.assertEqual(capture.collect(store, dispatch=False)["collected"], 0)
            self.assertCountEqual([row["event_id"] for row in self.entries()], ["linked", "missing", "new"])

    def test_report_capture_conflict_waits_for_an_exact_frame(self):
        self.launcher("capture", "on")
        self.add(event_id="reported", kind="work.reported", status="REPORTED", revision=1, failures=1)
        self.add(event_id="reported", kind="work.reported", status="REPORTED", revision=1, failures=2)
        self.add(event_id="new", kind="operation", operation="measure", status="FAILED")
        first_frame, conflicting_frame, sibling = self.events_file.read_bytes().splitlines(keepends=True)
        first = self.launcher("capture", "collect")
        self.assertEqual((first["kinds"], first["waiting"]), ({"failure": 1}, 2))
        self.assertEqual([row["event_id"] for row in self.entries()], ["new"])
        self.events_file.write_bytes(first_frame + first_frame + sibling)
        self.assertEqual(len(first_frame), len(conflicting_frame))
        retry = self.launcher("capture", "collect")
        self.assertEqual((retry["recovered_report_links"], retry["waiting"]), (1, 0))
        self.assertEqual(self.launcher("capture", "collect")["collected"], 0)
        self.assertEqual([row["event_id"] for row in self.entries()], ["new", "reported"])

    def test_collection_keeps_an_existing_report_when_the_retry_differs(self):
        from unittest.mock import patch
        from harness import capture
        from harness.state import Store

        self.launcher("capture", "on")
        self.add(event_id="known", kind="work.reported", status="REPORTED", revision=1, failures=1)
        self.assertEqual(self.launcher("capture", "collect")["collected"], 1)
        original = self.events_file.read_bytes()
        self.events_file.write_bytes(original.replace(b'"failures": 1', b'"failures": 2'))
        self.add(event_id="sibling", kind="work.reported", status="REPORTED", revision=1, failures=1)
        _, sibling = self.events_file.read_bytes().splitlines(keepends=True)
        with patch.dict(os.environ, self.env, clear=True):
            store = Store(self.root)
            book = capture.logbook()
            with book.directory(self.root / capture.LOG) as fd:
                log = book.load(fd)
                log.state.pop("capture_coverage", None)
                log.state["collected"] = dict(path=self.events_file.name, bytes=self.events_file.stat().st_size)
                log.save()
            first = capture.collect(store, dispatch=False)
            self.assertEqual((first["recovered_report_links"], first["waiting"], first["conflicts"]), (1, 1, ["known"]))
            self.assertEqual(first["coverage"]["pending"][0]["log_ranges"], [{"first": "1:1", "last": "1:1"}])
            with patch.object(book.Store, "after", side_effect=AssertionError("unchanged report conflict triggered a full scan")):
                self.assertEqual(capture.collect(store, dispatch=False)["conflicts"], ["known"])
            self.events_file.write_bytes(original + sibling)
            retry = capture.collect(store, dispatch=False)
            self.assertEqual((retry["collected"], retry["waiting"]), (0, 0))
            self.assertNotIn("conflicts", retry)
            self.assertEqual([row["event_id"] for row in self.entries()], ["known", "sibling"])

    def test_parallel_collections_add_each_entry_once(self):
        self.launcher("capture", "on")
        for number in range(30):
            self.add(event_id=f"e{number}", kind="operation", operation="measure", status="FAILED", failure_code="timeout")
        calls = [subprocess.Popen([sys.executable, "-B", str(PACKAGE / "scripts/eng_sk.py"), "capture", "collect"], cwd=self.root,
                                  env=self.env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(3)]
        replies = [call.communicate() for call in calls]
        self.assertEqual([call.returncode for call in calls], [0, 0, 0], replies)
        self.assertEqual(sum(json.loads(out)["collected"] for out, _ in replies), 30)
        self.assertEqual(len({row["event_id"] for row in self.entries()}), 30)

    def test_the_collection_starts_the_compaction_after_the_stored_count(self):
        self.launcher("capture", "on")
        for number in range(100):
            self.add(event_id=f"e{number}", kind="operation", operation="measure", status="FAILED", failure_code="timeout")
        self.assertIn("compaction", self.launcher("capture", "collect"))
        groups = json.loads(self.script(LOGBOOK, "_local/project-log", "groups").stdout)
        self.assertEqual([row["count"] for row in groups["groups"]], [100])

    def test_a_setting_without_a_log_gets_a_refusal_and_the_capture_goes_on(self):
        self.launcher("capture", "on")
        self.config.write_text(json.dumps(dict(enabled=True, path="_local/workflow-evidence.md")))
        self.prompt("I never asked for a second pump.")
        result = self.script("scripts/eng_sk.py", "capture", "collect", code=None)
        self.assertIn("names no project log", result.stdout + result.stderr)
        self.assertIn("interaction.signal", {row["kind"] for row in self.rows()})

    # Check of a reply

    def test_the_check_finds_the_three_violations_and_logs_each_one(self):
        self.launcher("capture", "on")
        self.script(LOGBOOK, "_local/project-log", "append", text=json.dumps(dict(
            kind="decision", project="plant", component="backup", author="owner", text="No copy of a database at any moment.")))
        reply = self.launcher("capture", "check", text="The decision awaits the owner. The file was deleted.\n\nIs a copy of the db allowed?")
        self.assertEqual([row["rule"] for row in reply["findings"]], ["waits-for-owner", "passive-wording", "settled-point"])
        self.assertEqual((reply["findings"][2]["order"], reply["logged"], reply["orders_read"]), ("1:1", 3, 1))
        self.launcher("capture", "collect")
        rows = [row for row in self.entries() if row["component"] == "agent reply"]
        self.assertEqual([row["outcome"] for row in rows], ["not fixed", "not fixed", "not confirmed"])
        self.assertNotIn("awaits", self.events_file.read_text())

    def test_the_check_finds_an_expected_approval_in_english_and_french(self):
        for text in ("I need your go-ahead on the schema.", "Awaiting owner approval for the merge.", "Your call: keep or drop the index.",
                     "Let me know which schema you want.", "Le point attend une décision du propriétaire.", "J'ai besoin de votre accord pour la fusion.",
                     "À toi de décider."):
            with self.subTest(text=text):
                self.assertEqual([row["rule"] for row in self.launcher("capture", "check", text=text)["findings"]], ["waits-for-owner"])
        for text in ("The form needs your name.", "The function requires user confirmation before the delete.", "Your call to the API returns 200.",
                     "Le relais attend le signal de départ.", "QUESTION: Which schema applies?\n\nI need your decision."):
            with self.subTest(text=text):
                self.assertEqual(self.launcher("capture", "check", text=text)["total"], 0)

    def test_the_check_accepts_a_direct_question_active_text_code_and_a_quote(self):
        for text in ("QUESTION: Which limit does the search use, 100 or 1000?", "The program copies the file. The test passed.",
                     "Run `git status`: \"the file was deleted\".", "The process waits for the lock."):
            with self.subTest(text=text):
                self.assertEqual(self.launcher("capture", "check", text=text)["total"], 0)
        self.assertIn("No owner order", self.launcher("capture", "check", text="The test passed.")["text"])
        empty = self.script("scripts/eng_sk.py", "capture", "check", text="", code=None)
        self.assertIn("supply the text", empty.stdout + empty.stderr)

    def test_the_hook_checks_the_last_reply_of_the_transcript(self):
        self.launcher("capture", "on")
        transcript = self.root / "session.jsonl"
        row = lambda ident, when, words: json.dumps(dict(type="assistant", uuid=ident, timestamp=when, message=dict(
            content=[dict(type="text", text=words)]))) + "\n"
        transcript.write_text(row("r1", "2026-01-01T00:00:00Z", "3 decisions wait for you.") + row("r2", "2100-01-01T00:00:00Z", "The file was deleted."))
        self.prompt("Which pump fits?", transcript_path=str(transcript))
        entry, = self.settle(1)
        self.assertEqual((entry["component"], entry["kind"]), ("agent reply", "failure"))
        self.assertIn("waits for the owner", entry["cause"])
        report = self.launcher("capture", "status")["collector"]
        self.assertEqual((report["completed"], report["reply_checks"]), (1, {"checked": 1}))

    def test_stop_direct_reply_without_a_following_prompt(self):
        self.launcher("capture", "on")
        event = dict(hook_event_name="Stop", event_id="stop-one", session_id="session-one",
                     last_assistant_message="Private data. I need your go-ahead on the schema.")
        for count in (1, 2):
            self.script("scripts/eng_sk.py", "hook", text=json.dumps(event))
            deadline = time.monotonic() + 30
            while True:
                report = self.launcher("capture", "status")["collector"]
                if report["completed"] + report["failed"] >= count or time.monotonic() >= deadline:
                    break
                time.sleep(.1)
            self.assertEqual(report["reply_checks"], {"checked": count}, report)
            self.assertEqual(report["triggers"], {"Stop": count})
            self.assertNotIn("Private data", json.dumps(report))
        item, = self.launcher("capture", "todo")["todo"]
        self.assertEqual(item["code"], "waits-for-owner")
        self.assertEqual(len(self.entries()), 1)
        self.assertNotIn("Private data", self.events_file.read_text())

    def test_codex_final_response_without_a_following_prompt(self):
        self.launcher("capture", "on")
        path = self.root / "tail.jsonl"
        def item(phase, text):
            return json.dumps(dict(type="response_item", payload=dict(
                type="message", role="assistant", phase=phase, content=[dict(type="output_text", text=text)])))
        path.write_text(item("final_answer", "3 decisions wait for you.") + "\n" + item("commentary", "progress"))
        for expected in [1, 0]:
            result = self.launcher("capture", "collect", "--transcript", path)
            self.assertEqual((result["reply_status"], result["collected"]), ("checked", expected))
        self.assertEqual(len(self.entries()), 1)
        self.assertEqual(self.launcher("capture", "status")["collector"]["reply_checks"], {"checked": 2})

    def test_direct_check_reports_completion_without_copying_text(self):
        self.launcher("capture", "on")
        self.launcher("capture", "check", text="I measured the confidential pump.")
        report = self.launcher("capture", "status")["collector"]
        self.assertEqual((report["completed"], report["triggers"]), (1, {"capture check": 1}))
        self.assertNotIn("confidential", json.dumps(report))

    def test_collector_diagnostics_for_missing_unsupported_and_truncated_transcript(self):
        self.launcher("capture", "on")
        path = self.root / "tail.jsonl"
        for data, expected in ((None, "unavailable"), ("", "empty"), ('{"unknown":true}', "unsupported"),
                               ("x" * 8_000_001, "truncated")):
            if data is not None:
                path.write_text(data)
            self.add(event_id=expected, kind="operation", operation="measure", status="FAILED")
            result = self.launcher("capture", "collect", "--transcript", path)
            self.assertEqual((result["reply_status"], result["collected"]), (expected, 1))
        self.assertEqual(len(self.entries()), 4)
        self.assertTrue(self.launcher("capture", "status")["collector"]["last"]["truncated"])

    def test_capture_status_names_excluded_receipts_after_a_project_move(self):
        self.launcher("capture", "on")
        self.launcher("capture", "check", text="The pressure stays within the limit.")
        original = self.launcher("capture", "status")["collector"]
        self.assertEqual(original["completed"], 1)

        self.root = self.root.rename(self.root.with_name("moved-plant"))
        moved = self.launcher("capture", "status")["collector"]
        self.assertEqual((moved.get("project_identity_mismatch"), moved["requested"], moved["last"]), (True, 0, None))

        self.launcher("capture", "check", text="The next measurement stays within the limit.")
        current = self.launcher("capture", "status")["collector"]
        self.assertEqual((current["project_identity_mismatch"], current["completed"]), (True, 1))
        self.assertNotEqual(current["last"]["id"], original["last"]["id"])

    def test_launch_without_a_receipt_and_failed_launch_keep_prompt_routing(self):
        from unittest.mock import patch
        from harness import capture, incidents
        from harness.state import Store

        self.launcher("capture", "on")
        with patch.dict(os.environ, self.env):
            store = Store(self.root)
            event = dict(hook_event_name="UserPromptSubmit", cwd=str(self.root), prompt="You ignored my order.")
            for failure in (None, OSError("private"), ValueError("private")):
                with patch.object(capture.subprocess, "Popen", side_effect=failure), patch("sys.stderr"):
                    result = incidents.capture_hook(store, event, lambda *_: {"routed": True}, lambda _: 10)
                    self.assertTrue(result["routed"])
            report = capture.collector_status(store)
            self.assertEqual((report["requested"], report["missing_receipts"], report["failed"]), (3, 1, 2))
            self.assertEqual(report["last"]["submission"], [r for r in self.rows() if r["kind"] == "submission"][-1]["event_id"])
            self.assertNotIn("private", json.dumps(report))
            self.assertEqual(capture.run(store, "collect")["kinds"], {"interaction": 3, "failure": 2})
            self.assertEqual(capture.collector_status(store)["missing_receipts"], 1)

    def test_worker_failure_and_ownership_changes_leave_independent_collection_available(self):
        from unittest.mock import patch
        from harness import capture
        from harness.state import Store

        self.launcher("capture", "on")
        self.add(event_id="a", kind="operation", status="FAILED")
        with patch.dict(os.environ, self.env):
            store = Store(self.root)
            os.environ[capture._REQUEST] = capture._request(store, "SessionStart")
            with patch.object(capture, "collect", side_effect=ValueError("test")):
                with self.assertRaises(ValueError):
                    capture.run(store, "collect")
            os.environ[capture._REQUEST] = capture._request(store, "UserPromptSubmit")
            capture.turn_off(store)
            self.assertEqual(capture.run(store, "collect")["status"], "SKIPPED")
            with patch.object(capture.subprocess, "Popen") as start:
                capture.start_collect(store)
                start.assert_not_called()
            self.assertEqual(capture.collector_status(store)["failed"], 2)
            capture.turn_on(store)
            self.assertEqual(capture.run(store, "collect")["collected"], 1)
            receipts = store.base / "collector.sqlite3"
            self.assertEqual(capture.status(store)["collector"]["failed"], 2)
            # A damaged file stays unreadable, and the collection goes on without it.
            kept = receipts.rename(receipts.with_suffix(".kept"))
            receipts.write_bytes(b"damaged" * 100)
            self.assertEqual(capture.status(store)["collector"]["unreadable"], 1)
            self.assertEqual(capture.run(store, "collect")["collected"], 0)
            kept.replace(receipts)
            self.assertEqual(capture.collector_status(store)["failed"], 2)

    def test_parallel_collectors_report_each_launch_and_one_delivery(self):
        from concurrent.futures import ThreadPoolExecutor
        self.launcher("capture", "on")
        self.add(event_id="c", kind="operation", status="FAILED")
        path = self.root / "tail.jsonl"
        path.write_text("")
        with ThreadPoolExecutor(3) as pool:
            rows = list(pool.map(lambda _: self.launcher("capture", "collect", "--transcript", path), range(3)))
        self.assertEqual(sum(r["collected"] for r in rows), 1)
        report = self.launcher("capture", "status")["collector"]
        self.assertEqual((report["completed"], report["missing_receipts"]), (3, 0))

    # Use of stored knowledge

    def test_each_read_gives_one_use_event_with_ids_and_no_question(self):
        self.launcher("capture", "on")
        self.launcher("recall", "secret flow of the pump")
        self.script("scripts/eng_sk_procedure.py", "find", "secret flow of the pump")
        self.script("scripts/eng_sk.py", "status", "absent-request", code=None)
        rows = [row for row in self.rows() if row["kind"] == "use"]
        self.assertEqual([row["family"] for row in rows], ["recall", "procedure", "record"])
        self.assertEqual(rows[2]["outcome"], "refused")
        self.assertNotIn("secret", self.events_file.read_text())
        uses = self.launcher("workflow-usage")["uses"]
        self.assertEqual({name: row["calls"] for name, row in uses.items()}, {"recall": 1, "procedure": 1, "record": 1})

    def test_four_processes_write_during_splits_and_the_collector_reads_each_event_once(self):
        self.script("scripts/eng_sk.py", "capture", "on")
        program = ("import sys; from harness import incidents; from harness.state import Store; incidents.SPLIT_BYTES = 24_000; "
                   "s = Store(sys.argv[1]); [print(incidents.emit(s, 'failure.observation', channel='cli', outcome='FAILED', "
                   "operation=f'step-{sys.argv[2]}-{n}'), flush=True) for n in range(60)]")
        writers = [subprocess.Popen([sys.executable, "-B", "-c", program, str(self.root), str(number)], cwd=PACKAGE, env=self.env,
                                    text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for number in range(4)]
        while any(writer.poll() is None for writer in writers):     # The output of a writer is smaller than its pipe.
            self.launcher("capture", "collect")
        replies = [writer.communicate() for writer in writers]
        self.assertEqual([error for _, error in replies], [""] * 4)
        sent = [line for output, _ in replies for line in output.split()]
        self.assertEqual(len(set(sent)), 240)
        self.assertGreaterEqual(len(list(self.events_file.parent.glob(self.events_file.name + ".0*"))), 2)
        self.launcher("capture", "collect")
        self.assertEqual(sorted(row["event_id"] for row in self.entries()), sorted(sent))
        parts = sorted(path.name for path in self.events_file.parent.glob(self.events_file.name + ".0*"))
        self.assertTrue(all(name.endswith(".gz") for name in parts), parts)
        self.assertEqual(self.launcher("capture", "collect")["collected"], 0)
        self.assertEqual(self.launcher("capture", "status")["waiting"], 0)

    def bound(self):
        """A bound project with an active capture and one knowledge database."""
        self.script("scripts/eng_sk.py", "capture", "on")
        self.config.with_name("binding.json").write_text("{}")
        self.script("kb/ontology.py", "--db", "kb.sqlite3", "init")

    def writes(self):
        return [row for row in self.rows() if row["kind"] == "operation"]

    def load_file(self, **records):
        path = self.root / "records.json"
        path.write_text(json.dumps(records))
        return path

    # Stops and warnings

    def test_each_place_that_stops_is_one_finding_and_the_highest_count_goes_first(self):
        self.launcher("capture", "on")
        program = """
import sys
from harness import capture, checks, incidents, state
from harness.state import Store
store = Store(sys.argv[1])
incidents._bound_store = lambda: store

def stop(call):
    try:
        call()
    except ValueError as error:
        checks.record_stop(error)

def warn():
    checks._RECORDED.clear()        # as a new process
    checks.check_warning(False, "the unit is absent")

stop(lambda: capture.run(store, "status", log="other"))
for _ in range(5):
    warn()
for value in ("", "", None):
    stop(lambda: state.text(value))
"""
        self.program(program)
        self.launcher("/eng_sk_dreamon", "consolidate")
        first = self.queue()
        self.assertEqual([(row["check"], row["component"], row["occurrences"]) for row in first],
                         [("check.stop", "harness/state.py", 3), ("check.stop", "harness/capture.py", 1), ("check.warning", "<string>", 5)])
        self.assertEqual(first[0]["cause"], "text in harness/state.py stops the work.")
        self.assertTrue(first[0]["text"].startswith("Stops: 3. Reasons: expected text (3). Read the place first."), first[0]["text"])
        self.assertEqual(self.entries(), [])        # The count needs no log entry.
        # A further stop at another line of the same function adds to the count.
        lines = (PACKAGE / "harness/state.py").read_text().splitlines()
        place = next(number for number, line in enumerate(lines, 1) if line.startswith("def text("))
        self.add(kind="check.stop", event_id="later", place=f"harness/state.py:{place}", reason="another reason")
        self.add(kind="check.stop", event_id="bad", place=7)
        self.launcher("/eng_sk_dreamon", "consolidate")
        second = self.queue()
        self.assertEqual((second[0]["id"], second[0]["occurrences"], len(second)), (first[0]["id"], 4, 4))
        self.assertIn("another reason (1)", second[0]["text"])

    def program(self, text):
        done = subprocess.run([sys.executable, "-B", "-c", text, str(self.root)], cwd=PACKAGE, env=self.env, text=True, capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def queue(self):
        """The stops and warnings that a DreamOn run takes, in its order."""
        return [row for row in json.loads(self.program(
            "import json, sys; from harness import dreamon_run as d; from harness.state import Store; "
            "from harness.dreamon_levels import rank; from kb.dreamon_analysis import rank_inputs; store = Store(sys.argv[1]); "
            "db = d.database(store, False); print(json.dumps(rank_inputs(rank(store.snapshot(), d.pending(db, d.AREAS), {}))))"))
            if row["id"].startswith("check:")]

    def end(self, ident, outcome):
        self.script(LOGBOOK, "_local/project-log", "append", text=json.dumps(dict(
            kind="finding", author="agent", case=ident, outcome=outcome, text=f"The stop has the state {outcome}.")))
        self.launcher("/eng_sk_dreamon", "consolidate")

    def test_no_run_takes_a_permitted_stop(self):
        self.launcher("capture", "on")
        self.program("""
import sys
from harness import checks, incidents
from harness.state import Store
store = Store(sys.argv[1])
incidents._bound_store = lambda: store

exec(compile('''
def absent_file(): raise FileNotFoundError(2, "No such file or directory")
def permission(): raise PermissionError("the owner gave no permission")
def defect(): raise ValueError("a real defect")
''', checks.PACKAGE / "harness/example.py", "exec"))

for call, count in ((absent_file, 40), (permission, 30), (defect, 2)):
    for _ in range(count):
        try:
            call()
        except Exception as error:
            checks.record_stop(error)
""")
        self.launcher("/eng_sk_dreamon", "consolidate")
        self.assertEqual([(row["cause"], row["occurrences"]) for row in self.queue()], [("defect in harness/example.py stops the work.", 2)])
        kept = self.launcher("/eng_sk_dreamon", "review", "--documented")["documented"]
        self.assertEqual([(row["documented"], row["occurrences"]) for row in kept], [("permitted", 40), ("permitted", 30)])
        self.assertIn("2 functions stopped in a permitted case. No run takes them.", self.launcher("/eng_sk_dreamon", "status")["text"])
        reply = self.launcher("/eng_sk_dreamon", "run", "--helpers", "0")
        self.assertEqual((reply["examined"], reply["total"]), (1, 1))

    def test_a_log_entry_ends_the_count_of_a_function(self):
        self.launcher("capture", "on")
        now = lambda: datetime.now(timezone.utc).isoformat()

        def stop(ident, reason, name="load"):
            self.add(kind="check.stop", event_id=ident, place="kb/none.py:3", function=name, reason=reason, captured_at=now())

        def found():
            self.launcher("/eng_sk_dreamon", "consolidate")
            return {row["id"]: row["occurrences"] for row in self.queue()}

        stop("1", "no permission for 'a.txt'")
        stop("2", "no permission for 'b.txt'")
        ident, = found()
        self.end(ident, "obsolete")
        self.assertEqual(found(), {})
        # The same stop comes back: no run reads it again. A stop with another reason opens the finding with its own count.
        stop("3", "no permission for 'c.txt'")
        self.assertEqual(found(), {})
        row, = self.launcher("/eng_sk_dreamon", "review", "--documented")["documented"]
        self.assertEqual((row["documented"], row["occurrences"]), ("permitted", 1))
        stop("4", "the unit is wrong")
        self.assertEqual(found(), {ident: 1})
        self.end(ident, "fixed")
        self.assertEqual(found(), {})
        stop("5", "no permission for 'd.txt'")
        self.assertEqual(found(), {})
        # A stop after a correction opens the finding again.
        stop("6", "the unit is wrong")
        self.assertEqual(found(), {ident: 1})

    def test_a_correction_by_dreamon_ends_the_count(self):
        self.launcher("capture", "on")
        self.add(kind="check.stop", event_id="1", place="kb/none.py:3", function="load", reason="the unit is wrong")
        self.launcher("/eng_sk_dreamon", "consolidate")
        self.assertEqual(self.program("""
import sys
from harness import dreamon_run as d
from harness.state import Store
store, errors = Store(sys.argv[1]), []
row, = d.capture.check_findings(d.incidents.events(store)[0])
for kind in ("test", "correction"):
    d.log_correction(store, row, "a", kind, "Proof: one test", errors)
    print(errors, len(d.capture.check_findings(d.incidents.events(store)[0], d.capture.check_ends(store))))
"""), "[] 1\n[] 0\n")

    def test_a_refused_entry_and_a_type_without_a_reader_leave_events(self):
        self.launcher("capture", "on")
        wrapper = self.root / "wrapper.py"
        wrapper.write_text("import os, runpy, sys\nsys.path.insert(0, sys.argv.pop(1))\nfrom harness import incidents\n"
                           "from harness.state import Store\nstore = Store(os.getcwd())\nincidents._bound_store = lambda: store\n"
                           "del sys.argv[0]\nsys.path.insert(0, os.path.dirname(sys.argv[0]))\n"
                           "runpy.run_path(sys.argv[0], run_name='__main__')\n")

        def run(*words, text=None):
            return subprocess.run([sys.executable, "-B", str(wrapper), str(PACKAGE), *map(str, words)], cwd=self.root, env=self.env,
                                  input=text, text=True, capture_output=True)

        done = run(LOGBOOK, "_local/project-log", "append", text=json.dumps(dict(kind="bug", author="A", text="private words")))
        self.assertEqual(done.returncode, 2)
        self.assertIn("bad kind", json.loads(done.stderr)["error"])
        row, = [row for row in self.rows() if row["kind"] == "check.stop"]
        self.assertEqual(row["function"], "storable")
        self.assertNotIn("private words", json.dumps(row))
        self.assertEqual(self.entries(), [])
        rows = []
        for name in ("a.zip", "b.zip", "c.xyz"):
            (self.root / name).write_bytes(b"PK")
            rows.append(json.dumps(dict(id=name[0], path=name)))
        (self.root / "list.jsonl").write_text("\n".join(rows) + "\n")
        done = run(PACKAGE / "kb/extract.py", "extract", "--source-list", "list.jsonl", "--out", "out")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([(row["function"], row["reason"]) for row in self.rows() if row["kind"] == "check.stop"][1:],
                         [("_extract_run", "no reader of the suffix .xyz (1 of 3 sources)"),
                          ("_extract_run", "no reader of the suffix .zip (2 of 3 sources)")])

    def test_a_failure_of_the_count_keeps_the_other_findings(self):
        self.launcher("capture", "on")
        self.add(kind="check.stop", event_id="stop", place="harness/state.py:1", reason="absent")
        program = ("import sys; from harness import capture, dreamon_run as d; from harness.state import Store; store = Store(sys.argv[1]); "
                   "capture.check_findings = lambda *given: 1 / 0; errors = []; "
                   "d.workflow_usage._completion_findings = lambda rows: [dict(event_id='kept', finding='omission')]; "
                   "print([row['id'] for row in d.ordinary_findings(store, store.snapshot(), errors)], errors)")
        done = subprocess.run([sys.executable, "-B", "-c", program, str(self.root)], cwd=PACKAGE, env=self.env, text=True, capture_output=True)
        self.assertEqual(done.stdout, "['review:kept'] ['stops and warnings: ZeroDivisionError: division by zero']\n", done.stderr)

    def test_a_knowledge_load_leaves_one_event_before_and_one_after_it(self):
        self.bound()
        start, end = self.writes()
        self.assertEqual((start["status"], end["status"], start["operation"]), ("STARTED", "COMPLETED", "ontology.init"))
        entity = dict(entity_id="ex:Pump", kind="class")
        path = self.load_file(namespaces={"ex": "https://example.org/x#"}, entities=[entity, dict(kind="class")])
        self.script("kb/ontology.py", "--db", "kb.sqlite3", "load", path, "--per-record", "--error-log", "errors.jsonl", code=1)
        start, end = self.writes()[2:]
        self.assertEqual((start["status"], end["status"], start["attempt_id"]), ("STARTED", "COMPLETED", end["attempt_id"]))
        self.assertEqual((start["database"], start["input_digest"]), ("kb.sqlite3", hashlib.sha256(path.read_bytes()).hexdigest()))
        self.assertEqual((end["written"], end["refused"], end["waiting"], end["undecided"]), (2, 1, 0, 0))
        self.assertNotIn("written", start)

    def test_a_failed_load_leaves_a_failure_event_and_a_killed_one_only_its_start(self):
        self.bound()
        path = self.load_file(entities=[dict(kind="class")])
        self.script("kb/ontology.py", "--db", "kb.sqlite3", "load", path, code=2)
        start, end = self.writes()[2:]
        self.assertEqual((start["status"], end["status"], bool(end["failure_code"])), ("STARTED", "FAILED", True))
        program = ("import os, signal, sys; sys.path.insert(0, sys.argv.pop(1)); import ontology; "
                   "ontology._run = lambda *a: os.kill(os.getpid(), signal.SIGKILL); ontology.main()")
        done = subprocess.run([sys.executable, "-B", "-c", program, str(PACKAGE / "kb"), "--db", "kb.sqlite3", "load", str(path)],
                              cwd=self.root, env=self.env, capture_output=True)
        self.assertEqual(done.returncode, -9)
        self.assertEqual([row["status"] for row in self.writes()[4:]], ["STARTED"])

    def test_a_source_load_leaves_its_events_and_a_folder_without_a_project_none(self):
        self.bound()
        (self.root / "sources.jsonl").write_text("")
        (self.root / "out").mkdir()
        (self.root / "out/manifest.json").write_text(json.dumps(dict(files=[])))
        words = ("--out", "out", "--source-list", "sources.jsonl", "--db", "kb.sqlite3", "--domain", "pumps")
        self.script("kb/load_sources.py", *words, "seed", "load")
        start, end = self.writes()[2:]
        self.assertEqual((start["operation"], start["status"], end["status"]), ("load_sources.seed+load", "STARTED", "COMPLETED"))
        self.assertEqual((end["written"], end["refused"]), (0, 0))
        self.script("kb/load_sources.py", *words[:-2], "load", "seed", "--domain", "fans", code=2)       # Another domain stops the seed.
        self.assertEqual([row["status"] for row in self.writes()[4:]], ["STARTED", "FAILED"])
        self.config.with_name("binding.json").unlink()
        before = self.events_file.read_bytes()
        self.script("kb/load_sources.py", *words, "seed")
        self.script("kb/ontology.py", "--db", "kb.sqlite3", "load", self.load_file())
        self.assertEqual(self.events_file.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
