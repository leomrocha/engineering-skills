"""Search the local evidence of a finding, ask for the missing items and check the source of each typed answer."""
import contextlib
import json
import os
import socket
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from unittest import mock

try:
    from .test_dreamon import LOGBOOK, PACKAGE, Project
except ImportError:
    from test_dreamon import LOGBOOK, PACKAGE, Project

from harness import capture, dreamon_assistance as assistance, dreamon_evidence as evidence
from harness import dreamon_run as runner, operations
from harness.state import Store
from kb.dreamon_analysis import operation_assessment

# Fixture files of the temporary project below its private folder.
PRIVATE = "_local"
NOTE, OTHER = PRIVATE + "/bench.md", PRIVATE + "/other.md"
LOG_TEXT = ("The pump stops above the limit only\n"
            "The comparison in pump/limit.py:2 leaves out the exact limit. The note {note}:1 holds the run.\n"
            "The reader found it under {root}.")
BENCH = "Bench run 4: 60 N m, the pump kept running."


class AnswerTest(Project):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, self.env)
        env.start()
        self.addCleanup(env.stop)
        self.write("tests/test_limit.py", "from pump import limit\n\n\ndef test_low():\n    assert not limit.limit(10)\n")
        self.write(NOTE, BENCH + "\n")
        self.write(OTHER, "This private note names no finding.\n")
        self.repository()
        self.store = Store(self.root)
        capture.turn_on(self.store)
        self.log(kind="failure", case="pump-1", component="pump/limit.py", outcome="not fixed",
                 text=LOG_TEXT.format(root=self.root, note=NOTE))

    def log(self, **event):
        entry = dict(author="test bench", project="plant", **event)
        self.run_program(LOGBOOK, capture.LOG, "append", text=json.dumps(entry))

    def call(self, *args, **options):
        return runner.command(self.store, args, **options)

    def start(self):
        run, = self.call("run")["iterations"]
        packet, = run["pending_assignments"]
        return run, packet

    def answer(self, packet, fields, **extra):
        binding = {key: packet[key] for key in ("assignment_version", "assignment", "revision", "receipt")}
        return operations.record_work(self.store, {"dreamon_advice": dict(
            dict(binding, outcome="answer", text="Typed items of the finding"), fields=fields, **extra)})

    def fields(self, **changes):
        code = dict(source="pump/limit.py:2", quote="return torque > 60")
        found = dict(
            first_cause=dict(value=dict(step="calculation", text="The comparison excludes the limit."),
                             source="log:1:1", quote="leaves out the exact limit"),
            protected_behavior=dict(code, value="The pump runs below 60 N m."),
            counterexample=dict(value="60 N m", source=NOTE + ":1", quote="60 N m, the pump kept running"),
            independent_check=dict(value="tests/test_limit.py test_low", source="tests/test_limit.py:4",
                                   quote="def test_low():\n    assert not limit.limit(10)"),
            recovery=dict(value="Revert the correction commit.", quote="def limit(torque): return torque > 60",
                          source="commit:" + self.git("rev-parse", "HEAD")))
        return {**found, **changes}

    def finding(self):
        row, = self.call("review")["pending"]
        return row

    def test_typed_answer_preserves_the_claim_without_proof_of_predecessor_steps(self):
        run, packet = self.start()
        row = self.finding()
        self.assertFalse(row.get("observations") or row.get("scope"))
        self.assertEqual((row["proposal"]["disposition"], row["proposal"]["information"]),
                         ("evidence_required", "INCOMPLETE"))
        self.assertEqual({item["field"] for item in packet["missing_items"]}, self.fields().keys())
        self.assertTrue(all(item["definition"] for item in packet["missing_items"]))
        reply = self.answer(packet, self.fields())
        self.assertEqual(reply["fields"]["missing"], [])
        self.assertEqual(reply["authority"], "NONE")
        continued, = self.call("run")["iterations"]
        self.assertEqual(continued["id"], run["id"])
        row = self.finding()
        proposal = row["proposal"]
        self.assertEqual((proposal["status"], proposal["action"], proposal["missing"], proposal["information"]),
                         ("OPEN", "NO_ACTION", ["first evidenced incorrect decision"], "INCOMPLETE"))
        self.assertIsNone(proposal["first_cause"])
        self.assertEqual(row["investigation"]["reported_first_failure"]["value"]["step"], "calculation")
        self.assertEqual(proposal["authority"], "NONE")
        self.assertEqual(proposal["sources"]["first_cause"], "log:1:1")
        self.assertEqual(proposal["sources"]["protected_behavior"], "pump/limit.py:2")
        # The record itself gives the component. No helper supplies it.
        self.assertEqual(row["investigation"]["fields"]["scope"]["origin"], "project log")
        # The start of the run permits the correction, so the program asks a helper for the patch and changes no file itself.
        self.assertEqual(continued["stop"], "assistance_pending")
        packet, = continued["pending_assignments"]
        self.assertTrue(packet["question"].startswith("Write the smallest correction and one test"))
        self.assertEqual((self.root / "pump/limit.py").read_text(), "def limit(torque):\n    return torque > 60\n")

    def test_distinct_first_cause_explanations_require_an_effect_comparison(self):
        _, packet = self.start()
        row = self.finding()
        target = dict(finding=row["id"], revision=row["revision"])
        claims = [
            dict(target=target, field="first_cause", conditions={},
                 value=dict(step="interpretation", text="The finding shows that the exact input gives the wrong result."),
                 source="log:1:1", quote="leaves out the exact limit"),
            dict(target=target, field="first_cause", conditions={},
                 value=dict(step="interpretation", text="The implementation uses a strict comparison."),
                 source="pump/limit.py:2", quote="return torque > 60"),
        ]
        self.answer(packet, {}, claim_version=1, role=packet["role"], claims=claims)
        self.call("run", "--fixes", "0")
        row = self.finding()
        self.assertEqual(len(row["investigation"]["field_candidates"]["first_cause"]), 2)
        assessment = operation_assessment(row, row["proposal"], "permit_correction", scoped=True,
                                          files=["pump/limit.py"])
        self.assertEqual(assessment["result"], "UNKNOWN")

    def test_no_text_that_a_helper_writes_proves_its_answer(self):
        _, packet = self.start()
        text = "The recovery action is a revert of the correction commit."
        self.log(kind="failure", case="pump-9", component="other pump", outcome="not fixed", text=text)
        with (self.root / "pump/limit.py").open("a") as stream:
            stream.write("# " + text + "\n")
        (self.root / NOTE).write_text(BENCH + "\n" + text + "\n")
        for source, reason in (("log:1:2", "newer than the assignment"), ("pump/limit.py:3", "at the time of the assignment"),
                               (NOTE + ":2", "changed after the assignment")):
            with self.subTest(source=source):
                search = evidence.local_search(self.store)
                issued = assistance.issued_position(self.store, packet["assignment"])
                row = next(row for row in self.call("review")["pending"] if row["component"] == "pump/limit.py")
                self.assertEqual(search.check(row, source, text)["result"], "PASS")
                self.assertIn(reason, search.check(row, source, text, issued=issued)["reason"])
        self.git("commit", "-qam", text)
        reply = self.answer(packet, dict(recovery=dict(value=text, source="commit:" + self.git("rev-parse", "HEAD"), quote=text)))
        self.assertIn("newer than the assignment", {row["field"]: row["reason"] for row in reply["fields"]["missing"]}["recovery"])

    def test_a_changed_source_returns_a_checked_field_to_its_check(self):
        _, packet = self.start()
        self.answer(packet, self.fields())
        self.call("run", "--fixes", "0")
        self.assertEqual(self.finding()["proposal"]["missing"], ["first evidenced incorrect decision"])
        (self.root / NOTE).write_text("The note lost its text.\n")
        self.call("run", "--fixes", "0")
        proposal = self.finding()["proposal"]
        self.assertEqual((proposal["information"], proposal["missing"]),
                         ("INCOMPLETE", ["counterexample", "first evidenced incorrect decision"]))

    def test_assistance_off_uses_no_saved_answer_and_names_the_command_that_continues(self):
        _, packet = self.start()
        self.answer(packet, self.fields())
        self.call("off", "agents")
        reply = self.call("run")
        self.assertEqual(self.finding()["proposal"]["information"], "INCOMPLETE")
        self.assertNotIn("helper_waiting", {row["reason"] for row in reply["continuation"]})
        self.call("on", "agents")
        self.call("run")
        self.assertEqual(self.finding()["proposal"]["missing"], ["first evidenced incorrect decision"])

    def test_status_names_the_setting_when_it_holds_the_assignments(self):
        self.call("run", "--helpers", "0")
        self.call("off", "agents")
        status = self.call("status")
        self.assertEqual((status["assignments"]["waiting"], status["assignments"]["off"]), (0, 1))
        self.assertIn("on agents", status["next_action"])

    def suspect_lines(self):
        """Lines with an invented access value, a key start and a word. None of them is a real value."""
        return ["pass" + 'word = "test123"', "-----BEGIN " + "PRIVATE KEY-----", "The secrets module makes the name."]

    def test_the_helper_sees_each_line_and_a_warning_names_the_lines(self):
        lines = [BENCH, *self.suspect_lines(), "The run ends here."]
        self.write(NOTE, "\n".join(lines) + "\n")
        self.write("pump/limit.py", "def limit(torque):\n    return torque > 60\n" + "\n".join("# " + line for line in lines) + "\n")
        self.git("commit", "-qam", "Set " + lines[1])
        _, packet = self.start()
        read = self.call("review", "--assignment", packet["assignment"])["packet"]["material"]
        files = {entry["file"]: [row["text"] for row in entry["passages"]] for entry in read["files"]}
        self.assertEqual(files[NOTE], lines)
        self.assertEqual(files["pump/limit.py"], ["# " + line for line in lines])
        self.assertIn("Set " + lines[1], [row["subject"] for row in read["commits"]["shown"]])
        self.assertNotIn("withheld", json.dumps(read))
        warned = {(row["field"], row["line"]) for row in read["warnings"]}
        self.assertEqual(warned, {(NOTE, 2), (NOTE, 3), ("pump/limit.py", 4), ("pump/limit.py", 5),
                                  ("commit:" + self.git("rev-parse", "HEAD"), 1)})
        self.assertTrue(all(row["reason"] for row in read["warnings"]))

    def test_a_value_in_the_record_of_a_finding_drops_no_packet(self):
        text = "\n".join(["The login of the bench fails with " + self.suspect_lines()[0], *self.suspect_lines(), "End"])
        self.log(kind="failure", case="pump-7", component="pump/limit.py", outcome="not fixed", text=text)
        packets = [packet for run in self.call("run", "--helpers", "4")["iterations"] for packet in run.get("pending_assignments") or ()]
        self.assertEqual(len(packets), 2)
        records = [record for packet in packets for record in
                   self.call("review", "--assignment", packet["assignment"])["packet"]["material"]["records"]]
        self.assertTrue(any(text in record["text"] for record in records))
        question, = assistance.investigation_questions(dict(cause=text, component="pump/limit.py"))
        self.assertEqual(question["lookup"], evidence.flat(text))

    def test_a_typed_answer_with_a_value_passes_its_check(self):
        _, packet = self.start()
        line = self.suspect_lines()[0]
        changed = dict(self.fields()["counterexample"], value="60 N m with " + line)
        reply = self.answer(packet, self.fields(counterexample=changed), text="Items with " + line)
        self.assertEqual(reply["fields"]["missing"], [])
        self.assertEqual([(row["field"], row["line"]) for row in reply["warnings"]], [("text", 1), ("fields.counterexample.value", 1)])
        # A repeated answer gives the same warnings.
        again = self.answer(packet, self.fields(counterexample=changed), text="Items with " + line)
        self.assertEqual((again["warnings"], again["fields"]), (reply["warnings"], reply["fields"]))
        saved = self.store.snapshot()["dreamon_advice"][packet["assignment"]]
        self.assertEqual((saved["text"], saved["fields"]["counterexample"]["value"]), ("Items with " + line, "60 N m with " + line))

    def test_a_file_time_that_a_helper_sets_back_proves_nothing(self):
        _, packet = self.start()
        text = "The recovery action is a revert of the correction commit."
        note = self.root / NOTE
        before = note.stat()
        note.write_text(BENCH + "\n" + text + "\n")
        os.utime(note, ns=(before.st_atime_ns, before.st_mtime_ns))
        reply = self.answer(packet, dict(recovery=dict(value=text, source=NOTE + ":2", quote=text)))
        self.assertIn("changed after the assignment", {row["field"]: row["reason"] for row in reply["fields"]["missing"]}["recovery"])

    def test_answers_that_arrive_together_are_all_stored(self):
        for number in range(2, 5):
            self.log(kind="failure", case=f"pump-{number}", component=f"pump/part{number}.py", outcome="not fixed",
                     text=f"Pump part {number} stops at the wrong pressure")
        packets = [packet for run in self.call("run", "--helpers", "4")["iterations"]
                   for packet in run.get("pending_assignments") or ()]
        self.assertEqual(len(packets), 4)
        words = [sys.executable, "-B", str(PACKAGE / "scripts/eng_sk.py"), "record"]
        workers = [subprocess.Popen(words, cwd=self.root, env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True) for _ in packets]
        self.addCleanup(lambda: [worker.kill() for worker in workers if worker.poll() is None])
        # Each program waits for its standard input, so the four answers arrive together.
        for worker, packet in zip(workers, packets):
            binding = {key: packet[key] for key in ("assignment_version", "assignment", "revision", "receipt")}
            worker.stdin.write(json.dumps({"dreamon_advice": dict(binding, outcome="partial", text="No source holds the item.")}))
        for worker in workers:
            worker.stdin.close()
            worker.stdin = None
        for worker in workers:
            _, error = worker.communicate(timeout=120)
            self.assertEqual(worker.returncode, 0, error)
        with self.store.transaction() as state:
            self.assertEqual({packet["assignment"] for packet in packets} - state["dreamon_advice"].keys(), set())

    def test_each_form_of_a_private_folder_name_gets_the_same_check(self):
        self.start()
        row, search = self.finding(), evidence.local_search(self.store)
        for name in (OTHER, OTHER.upper(), OTHER.replace("_l", "_L")):
            self.assertTrue(search.private_place(name), name)
            self.assertIsNotNone(search.allowed_file(row, name), name)
            self.assertNotEqual(assistance.reopen_return(self.store, dict(source=name), row=row)["result"], "PASS")

    def test_one_wrong_source_keeps_that_field_missing(self):
        _, packet = self.start()
        wrong = dict(value="The pump runs below 60 N m.", source="pump/limit.py:1", quote="return torque > 60")
        reply = self.answer(packet, self.fields(protected_behavior=wrong))
        gap, = reply["fields"]["missing"]
        self.assertEqual(gap["field"], "protected_behavior")
        self.assertIn("line 1", gap["reason"])
        self.assertEqual(len(reply["fields"]["accepted"]), 4)
        again, = self.call("run")["iterations"]
        self.assertEqual(self.finding()["proposal"]["missing"], ["protected_behavior", "first evidenced incorrect decision"])
        # The next question asks for the refused item only and gives the reason.
        following, = again["pending_assignments"]
        item = next(item for item in following["missing_items"] if item.get("field") == "protected_behavior")
        self.assertEqual((item["field"], item["earlier_answer"]), ("protected_behavior", gap["reason"]))
        self.assertNotEqual(following["assignment"], packet["assignment"])
        self.answer(following, dict(protected_behavior=self.fields()["protected_behavior"]))
        self.call("run")
        self.assertEqual(self.finding()["proposal"]["missing"], ["first evidenced incorrect decision"])

    def test_repeated_answer_without_sources_stops_after_the_correction_question(self):
        asked = set()
        for _ in range(2):
            _, packet = self.start()
            asked.add(packet["assignment"])
            reply = self.answer(packet, {name: dict(value=field["value"]) for name, field in self.fields().items()})
            self.assertEqual(reply["fields"]["accepted"], [])
            self.assertEqual({gap["reason"] for gap in reply["fields"]["missing"]}, {"the field names no source"})
        self.assertEqual(len(asked), 2)
        last, = self.call("run")["iterations"]
        self.assertNotIn("pending_assignments", {key: value for key, value in last.items() if value})
        row = self.finding()
        self.assertEqual(set(row["proposal"]["missing"]),
                         {"protected_behavior", "counterexample", "independent_check", "recovery",
                          "first evidenced incorrect decision"})
        self.assertTrue(all(request["outcome"] != "awaiting_agent" for request in row["assistance"]))

    def test_fourth_answer_supplies_new_verified_information(self):
        _, packet = self.start()
        fields = self.fields()
        for name in ("protected_behavior", "counterexample", "independent_check", "recovery"):
            result = self.answer(packet, {name: fields[name]})
            self.assertEqual([entry["field"] for entry in result["fields"]["accepted"]], [name])
            run, = self.call("run")["iterations"]
            if name != "recovery":
                packet, = run["pending_assignments"]
        row = self.finding()
        self.assertEqual(row["proposal"]["missing"], ["first evidenced incorrect decision"])
        self.assertEqual(set(row["proposal"]["sources"]) - {"scope"},
                         {"protected_behavior", "counterexample", "independent_check", "recovery"})

    def test_a_changed_source_reopens_the_item(self):
        _, packet = self.start()
        self.answer(packet, self.fields())
        self.write(NOTE, "The bench run stands elsewhere.\n")
        self.call("run")
        self.assertEqual(self.finding()["proposal"]["missing"], ["counterexample", "first evidenced incorrect decision"])

    def test_packet_holds_the_readable_evidence_and_the_searches(self):
        launched = []
        self.call("run", host=SimpleNamespace(launch=lambda packet: launched.append(packet) or dict(
            status="dispatched", worker="helper-a")))
        packet, = launched
        read = self.call("review", "--assignment", packet["assignment"])["packet"]
        self.assertEqual(read["material"], packet["material"])
        material = packet["material"]
        record, = material["records"]
        self.assertIn("leaves out the exact limit", record["text"])
        # A path of this computer hides no line of the record.
        self.assertIn(f"The reader found it under {self.root}.", record["text"])
        files = {entry["file"]: entry for entry in material["files"]}
        self.assertEqual(material["functions"], [dict(name="limit", locator="pump/limit.py:1",
                                                      text="1: def limit(torque):\n2:     return torque > 60")])
        self.assertEqual(files["pump/limit.py"]["passages"], [])
        self.assertIn(BENCH, [entry["text"] for entry in files[NOTE]["passages"]])
        self.assertEqual(material["commits"]["total"], 1)
        self.assertIn("tests/test_limit.py:1", [entry["locator"] for entry in material["tests"]["shown"]])
        results = {entry["search"]: entry["result"] for entry in material["searches"]}
        self.assertEqual(results, {"project log": "FOUND", "named files": "FOUND", "Git history": "FOUND",
                                   "existing tests": "FOUND", "knowledge bases": "NOT_APPLICABLE"})

    def test_a_list_of_findings_gives_only_its_named_line(self):
        self.write("tmp/findings.jsonl", "".join(json.dumps(dict(item=f"finding {number}", text="limit.limit fails")) + "\n"
                                                 for number in range(1, 60)))
        search = evidence.local_search(self.store)
        row = dict(id="one", component="pump/limit.py", text="limit.limit is wrong", evidence=["tmp/findings.jsonl:30"])
        found, = (entry for entry in search.material(row)["files"] if entry["file"] == "tmp/findings.jsonl")
        self.assertEqual([entry["locator"] for entry in found["passages"]], ["tmp/findings.jsonl:30"])
        self.assertIn("finding 30", found["passages"][0]["text"])
        self.assertEqual((found["lines"], found["rest"]), (59, "read tmp/findings.jsonl in the project"))
        # A code file keeps the lines around its named line.
        self.write("pump/long.py", "".join(f"x{number} = {number}\n" for number in range(1, 60)))
        code, = (entry for entry in search.material(dict(row, evidence=["pump/long.py:30"]))["files"] if entry["file"] == "pump/long.py")
        self.assertEqual(len(code["passages"]), 2 * evidence.CONTEXT_LINES + 1)

    def test_a_named_function_stands_complete_in_the_material(self):
        value = "pass" + 'word = "test123"'
        self.write("pump/long.py", "x = 1\n\n\ndef read_limit(name):\n" + "".join(f"    y{number} = {number}\n" for number in range(60))
                   + f"    {value}\n    return y1\n\n\ndef other():\n    return 2\n")
        self.git("add", "pump/long.py")
        search = evidence.local_search(self.store)
        value = search.material(dict(id="one", component="pump/long.py", text="`read_limit` gives no unit", evidence=["pump/long.py:30"]))
        function, = value["functions"]
        self.assertEqual((function["name"], function["locator"]), ("read_limit", "pump/long.py:4"))
        self.assertTrue(function["text"].startswith("4: def read_limit(name):\n5:     y0 = 0\n"))
        self.assertTrue(function["text"].endswith("\n66:     return y1"))
        self.assertEqual([(entry["field"], entry["line"]) for entry in value["warnings"]], [("pump/long.py", 65)])
        # Each line stands one time.
        file, = (entry for entry in value["files"] if entry["file"] == "pump/long.py")
        self.assertFalse({f"pump/long.py:{number}" for number in range(4, 67)} & {entry["locator"] for entry in file["passages"]})

    def test_the_material_names_the_test_of_an_earlier_correction(self):
        self.write("tests/test_reader.py", "import unittest\nfrom pump import limit\n\n\nclass Reader(unittest.TestCase):\n" + "".join(
            f"    def test_step_{number}(self):\n        self.assertEqual({number}, {number})\n\n" for number in range(20))
            + "    def test_an_empty_line_gives_no_unit(self):\n        self.assertIsNone(limit.unit(''))\n")
        self.git("add", "tests/test_reader.py")
        search = evidence.local_search(self.store)
        row = dict(id="one", component="pump/limit.py", text="An empty line of the bench gives a wrong unit", evidence=[])
        value = search.material(row)
        first = value["probable_tests"][0]
        self.assertEqual((first["name"], first["locator"]),
                         ("tests.test_reader.Reader.test_an_empty_line_gives_no_unit", "tests/test_reader.py:66"))
        self.assertIn("self.assertIsNone(limit.unit(''))", first["text"])
        self.assertLessEqual(len(value["probable_tests"]), evidence.PROBABLE_TESTS)
        # The program reads the tests one time for all findings, and again after a change.
        known = search.all_tests()
        search.material(dict(row, id="two"))
        self.assertIs(search.all_tests(), known)
        self.write("tests/test_reader.py", "def test_an_empty_line_of_the_bench():\n    assert True\n")
        self.assertEqual(search.material(row)["probable_tests"][0]["name"], "tests.test_reader.test_an_empty_line_of_the_bench")

    def test_a_focus_with_material_gives_each_group_one_sheet(self):
        self.write("load.py", "def load_table(name):\n    return name\n")
        self.git("add", "load.py")
        for number, text in enumerate(("`load_table` gives a wrong sum", "`load_table` gives a wrong label", "The page is slow")):
            self.log(kind="failure", case=f"load-{number}", component="load.py" if number < 2 else "page", outcome="not fixed", text=text)
        self.call("consolidate")
        reply = self.call("review", "--focus", "wrong", "--focus", "slow", "--material")
        self.assertEqual(reply["total"], 3)
        sheets = {sheet["group"]: sheet for sheet in reply["sheets"]}
        self.assertEqual(sorted(sheets), ["alone: no file", "same function: load.py:load_table"])
        shared = sheets["same function: load.py:load_table"]
        self.assertEqual(shared["text"].count("1: def load_table(name):\n2:     return name"), 1)
        for text in ("gives a wrong sum", "gives a wrong label", *shared["findings"]):
            self.assertIn(text, shared["text"])
        self.assertIn("own answer and its own test", reply["rules"][0])
        self.assertNotIn("sheets", self.call("review", "--focus", "wrong"))

    def test_a_write_of_the_project_state_never_waits_for_the_read_of_the_evidence(self):
        _, packet = self.start()
        self.log(kind="failure", component="pump/limit.py", text="An entry of another agent starts a new read.")
        read, writes = runner.evidence, []

        def write():
            with self.store.transaction() as state:         # Another process, for example a hook, writes the state now.
                state["other_write"] = True

        def evidence_read(*args, **options):
            other = threading.Thread(target=write, daemon=True)
            other.start()
            other.join(5)
            writes.append(not other.is_alive())
            return read(*args, **options)

        with mock.patch.object(runner, "evidence", side_effect=evidence_read):
            reply = self.answer(packet, self.fields())
        self.assertEqual((reply["status"], writes), ("REPORTED", [True]))
        self.assertIn(packet["assignment"], self.store.snapshot()["dreamon_advice"])

    def test_a_database_that_the_finding_names_gives_no_text(self):
        (self.root / "pump/limits.sqlite3").write_bytes(b"SQLite format 3\0" + b"limit.limit\n" * 2000)
        search = evidence.local_search(self.store)
        found, = search.material(dict(id="one", component="pump/limits.sqlite3", text="limit.limit is wrong", evidence=[]))["files"]
        self.assertEqual(found, dict(file="pump/limits.sqlite3", folder=False, reason="the file holds no text"))

    def test_material_continuation_reaches_tests_after_the_first_page(self):
        self.write("tests/test_more_limits.py", "from pump import limit\n\ndef test_more():\n    assert limit.limit(70)\n")
        self.git("add", "tests/test_more_limits.py")
        _, packet = self.start()
        with mock.patch.object(evidence, "SHOWN", 1):
            first = self.call("review", "--assignment", packet["assignment"])["packet"]["material"]
            revision = first["page"]["revision"]
            second = self.call("review", "--assignment", packet["assignment"], "--material", "1",
                               revision)["packet"]["material"]
        self.assertEqual(first["tests"]["total"], 2)
        self.assertEqual(second["tests"]["shown"][0]["locator"], "tests/test_more_limits.py:1")

    def test_sources_outside_the_evidence_scope_fail(self):
        self.start()
        search, row = evidence.local_search(self.store), self.finding()
        self.write("tmp/made_up.md", "The helper wrote this sentence itself.\n")
        self.write(".env", "MODE=bench and more text\n")
        for source, quote, reason in (
                (OTHER + ":1", "This private note names no finding.", "no record of the finding names"),
                ("tmp/made_up.md:1", "The helper wrote this sentence itself.", "Git does not track this file"),
                (".env:1", "MODE=bench and more text", "outside project evidence scope"),
                ("../plant/pump/limit.py:2", "return torque > 60", "outside project evidence scope"),
                ("pump/limit.py", "return torque > 60", "names no line"),
                ("pump/limit.py:9", "return torque > 60", "has 2 lines"),
                ("pump/limit.py:2", ">", "too short"),
                ("log:9:9", "leaves out the exact limit", "holds no record 9:9"),
                ("log:1:1", "a sentence that no record holds", "does not stand in the log record"),
                ("commit:" + "0" * 40, "Add the pump", "holds no such commit")):
            with self.subTest(source=source):
                found = search.check(row, source, quote)
                self.assertEqual(found["result"], "UNKNOWN")
                self.assertIn(reason, found["reason"])
        found = search.check(row, capture.LOG + "/segment-00000001.jsonl:1", "leaves out the exact limit")
        self.assertEqual((found["result"], found["locator"]), ("PASS", "log:1:1"))

    def test_plain_return_from_the_log_reopens_with_a_visible_reason(self):
        self.start()
        row = self.finding()
        for source, result in ((capture.LOG + "/segment-00000001.jsonl:1", "PASS"), ("log:1:1", "PASS"),
                               (NOTE, "PASS"), (OTHER, "UNKNOWN")):
            found = assistance.reopen_return(self.store, dict(source=source), row=row)
            self.assertEqual(found["result"], result, found)

    def test_recorded_facts_fill_an_item_only_when_the_records_agree(self):
        row = dict(component="pump", refs=["1:1", "1:2"])
        records = {ref: dict(component="pump", expected_behavior=text) for ref, text in (("1:1", "Stops at 60"), ("1:2", "Stops at 70"))}
        self.assertEqual([fact["field"] for fact in evidence.recorded_facts(row, records)], ["scope"])
        records["1:2"]["expected_behavior"] = "Stops at 60"
        self.assertEqual([fact["field"] for fact in evidence.recorded_facts(row, records)], ["scope", "protected_behavior"])

    def test_one_answer_serves_the_findings_of_the_same_cause(self):
        first = dict(area="project", id="1:1", revision="a", component="pump/limit.py", refs=["1:1"], evidence=["1:1"],
                     cause="limit.exact: occ-1 Source run-1, x")
        second = dict(first, id="1:2", revision="b", cause="limit.exact: occ-2 Source run-2, x")
        other = dict(first, id="1:3", revision="c", cause="limit.low: occ-3 Source run-3, x")
        key = evidence.group_key(first)
        self.assertEqual(key, evidence.group_key(second))
        self.assertNotEqual(key, evidence.group_key(other))
        journal = dict(first, journal=[dict(request="a")])
        self.assertNotEqual(evidence.group_key(journal), evidence.group_key(dict(journal, id="1:2")))
        leader = assistance.investigate(self.store, first)
        request = next(req for req in leader["assistance"] if req["outcome"] == "awaiting_agent")
        follower = assistance.investigate(self.store, second, groups={key: request["assignment"]})
        shared = next(req for req in follower["assistance"] if req["outcome"] == "shared_assignment")
        self.assertEqual(shared["shared_assignment"], request["assignment"])
        checked = assistance.check_answer(self.store, leader, self.fields())
        with self.store.transaction() as state:
            state.setdefault("dreamon_advice", {})[request["assignment"]] = dict(checked, outcome="answer")
        self.assertTrue(assistance.has_return(self.store, follower))
        served = assistance.investigate(self.store, follower)
        self.assertEqual(served["proposal"]["missing"], ["first evidenced incorrect decision"])
        self.assertFalse(assistance.has_return(self.store, served))
        self.assertIn("counterexample", assistance.investigate(self.store, other)["proposal"]["missing"])

    def test_a_stop_order_ends_a_knowledge_search_that_waits_for_its_server(self):
        from harness import knowledge_retrieval as retrieval
        from harness.knowledge_transport import ProjectMCP

        silent = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(lambda: (silent.kill(), silent.communicate()))

        def wait(store, query, remaining, *rest):
            return ProjectMCP(silent, lambda: time.monotonic() + remaining()).call("search_kbs", {})

        search, order, found = evidence.LocalSearch(self.store, knowledge_seconds=12), threading.Event(), []
        search.stopped = order.is_set
        timer = threading.Timer(0.5, order.set)
        timer.start()
        self.addCleanup(timer.cancel)
        started = time.monotonic()
        with mock.patch.object(retrieval, "_scope", return_value="allowed"), \
                mock.patch.object(retrieval, "project_mcp", return_value=contextlib.nullcontext((None, None))), \
                mock.patch.object(retrieval, "_catalog", side_effect=wait):
            search.search_knowledge(dict(kb="control", item="limit", text="limit"), {},
                                    lambda place, query, hits=(), **result: found.append(result))
        self.assertLess(time.monotonic() - started, 6)
        self.assertEqual([(row["result"], row["continues"]) for row in found], [("NOT_RUN", True)])

    def test_knowledge_source_opens_through_the_permitted_reader(self):
        self.start()
        search, row = evidence.LocalSearch(self.store), self.finding()
        reply = dict(status="read", record=dict(text="A limit check includes the limit."), source_revision="r1")
        with mock.patch("harness.knowledge_retrieval.read_record", return_value=reply) as read:
            found = search.check(row, "knowledge:control:passage_source:p-1", "check includes the limit")
            self.assertEqual(found["result"], "PASS")
            self.assertEqual(search.check(row, "knowledge:control:passage_source:p-1", "another sentence here")["result"], "UNKNOWN")
        read.assert_called_once()

    def test_the_owner_confirms_a_helper_question_while_a_run_holds_the_project_lock(self):
        assistance.configure(self.store, None, "assist-investigate", "ask")
        self.call("run")
        row, = self.call("review")["pending"]
        ident = row["assistance"][0]["confirmation"]
        with runner.dreamon.only_run(self.store, "project", run="a" * 32):
            try:
                status = assistance.confirm(self.store, ident, lambda _: True)["status"]
            except ValueError as error:
                status = str(error)
        self.assertEqual(status, "RECORDED")
        self.assertIn(ident, self.store.snapshot()["dreamon_confirmations"])

    def test_peer_check_accepts_this_user_only(self):
        here, there = socket.socketpair()
        with here, there:
            self.assertEqual(assistance.peer_uid(here), os.getuid())
            for uid, opened in ((os.getuid(), True), (os.getuid() + 1, False)):
                with mock.patch.object(assistance, "peer_uid", return_value=uid):
                    with assistance.inherited_host(str(os.dup(here.fileno()))) as host:
                        self.assertEqual(host is not None, opened)


if __name__ == "__main__":
    import unittest
    unittest.main()
