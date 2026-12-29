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

    def test_typed_answer_moves_a_log_finding_to_a_checked_proposal(self):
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
                         ("REVIEW", "REPAIR", [], "COMPLETE"))
        self.assertEqual(proposal["first_cause"], "calculation")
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

    def test_a_changed_source_returns_a_complete_proposal_to_its_check(self):
        _, packet = self.start()
        self.answer(packet, self.fields())
        self.assertEqual(self.call("run", "--fixes", "0")["stops"], {"authority_required": 1})
        self.assertEqual(self.finding()["proposal"]["information"], "COMPLETE")
        (self.root / NOTE).write_text("The note lost its text.\n")
        self.call("run", "--fixes", "0")
        proposal = self.finding()["proposal"]
        self.assertEqual((proposal["information"], proposal["missing"]), ("INCOMPLETE", ["counterexample"]))

    def test_assistance_off_uses_no_saved_answer_and_names_the_command_that_continues(self):
        _, packet = self.start()
        self.answer(packet, self.fields())
        self.call("off", "agents")
        reply = self.call("run")
        self.assertEqual(self.finding()["proposal"]["information"], "INCOMPLETE")
        self.assertNotIn("helper_waiting", {row["reason"] for row in reply["continuation"]})
        self.call("on", "agents")
        self.call("run")
        self.assertEqual(self.finding()["proposal"]["information"], "COMPLETE")

    def test_status_names_the_setting_when_it_holds_the_assignments(self):
        self.call("run", "--helpers", "0")
        self.call("off", "agents")
        status = self.call("status")
        self.assertEqual((status["assignments"]["waiting"], status["assignments"]["off"]), (0, 1))
        self.assertIn("on agents", status["next_action"])

    def test_the_value_after_a_protected_line_stays_withheld(self):
        word = "pass" + "word"
        head, tail = "-----BEGIN " + "PRIVATE KEY-----", "-----END " + "PRIVATE KEY-----"
        text = "\n".join(["Readable start", word + ":", "  hunter2-plant-login", "", "Readable middle", head, "MIIEvQIBADANBg", tail,
                          "Readable end"])
        shown, withheld = evidence.shown_lines(text)
        self.assertEqual(shown.splitlines(), ["Readable start", "", "Readable middle", "Readable end"])
        self.assertEqual(withheld, 5)
        self.write(NOTE, BENCH + "\n" + word + ":\nhunter2-plant-login\n")
        _, packet = self.start()
        read = self.call("review", "--assignment", packet["assignment"])
        self.assertNotIn("hunter2-plant-login", json.dumps(read))

    def test_a_protected_word_hides_only_its_sentence_of_a_complete_text(self):
        text = "The pump stops at harness/torque.py:2. The secrets module makes the name. The test fails."
        self.assertEqual(evidence.shown_lines(text)[0], "")
        self.assertEqual(evidence.readable_sentences(text), ("The pump stops at harness/torque.py:2.\nThe test fails.", 1))
        question, = assistance.investigation_questions(dict(cause=text, component="harness/torque.py"))
        self.assertEqual(question["lookup"], "The pump stops at harness/torque.py:2. The test fails.")

    def test_a_key_start_without_a_key_hides_no_later_line(self):
        head, tail = "-----BEGIN " + "PRIVATE KEY-----", "-----END " + "PRIVATE KEY-----"
        body = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC"
        self.assertEqual(evidence.shown_lines(f"START = '{head}'\ndef load(path):\n    return path\n")[0],
                         "def load(path):\n    return path")
        # A key block stays withheld, also after a line that only names the start text and without its end line.
        block = f"name = '{head}'\nlimit = 60\n{head}\n{body}\n\nshort\n{tail}\nafter"
        self.assertEqual(evidence.shown_lines(block)[0], "limit = 60\nafter")
        self.assertEqual(evidence.shown_lines(f"{head}\n{body}\n{body}==\nafter")[0], "after")
        # The text of a key can miss its end line.
        for block in (f"{head}\nProc-Type: 4,ENCRYPTED\nDEK-Info: AES-128-CBC,AB12\n\n{body}\nafter this", f"{head}\n{body * 2}\nabc123\nafter this",
                      f'KEY = ("{head}\\n"\n    "{body}\\n")\nafter this'):
            self.assertEqual(evidence.shown_lines(block)[0], "after this")
        source = (PACKAGE / "harness/commit_service.py").read_text()
        self.assertIn("def commit_paths(", evidence.shown_lines(source)[0])

    def test_each_form_of_a_value_after_a_protected_line_stays_withheld(self):
        word, value = "pass" + "word", "hunter2-plant-login"
        forms = {
            "base64": f"{word}:\n  c2VjcmV0{value}==", "base64 on two lines": f"{word}:\nc2VjcmV0\n{value}==",
            "user and value": f"{word}:\n  user:{value}", "user and value, second line": f"{word}:\nadmin\nuser:{value}",
            "empty line": f"{word}:\n\n{value}", "block text": f"{word}: |\n  key={value}",
            "two names": f"{word}:\n  api_key:\n\n{value}", "list": f"- {word}:\n  user: {value}",
            "sentence": f"The {word} is\n{value}", "heading": f"## P{word[1:]}\n\n{value}",
            "table": f"user | {word}\n--- | ---\nbob | {value}", "other name": f"passphrase:\n{value}"}
        for name, text in forms.items():
            with self.subTest(form=name):
                self.assertNotIn(value, evidence.shown_lines("Start\n" + text)[0])
        after = "Start\n{0}:\n  {1}\nlimit: 60\n\n{0}:\n\n{1}\n\nEnd".format(word, value)
        self.assertEqual(evidence.shown_lines(after)[0].split(), ["Start", "limit:", "60", "End"])
        self.write(NOTE, BENCH + "\n" + "\n\n".join(forms.values()) + "\n")
        self.log(kind="failure", case="pump-7", component="pump/limit.py", outcome="not fixed",
                 text="The login of the bench fails\n" + "\n\n".join(forms.values()))
        packets = [packet for run in self.call("run")["iterations"] for packet in run.get("pending_assignments") or ()]
        self.assertTrue(packets)
        for packet in packets:
            self.assertNotIn(value, json.dumps(self.call("review", "--assignment", packet["assignment"])))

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
        self.assertEqual(self.finding()["proposal"]["missing"], ["protected_behavior"])
        # The next question asks for the refused item only and gives the reason.
        following, = again["pending_assignments"]
        item, = following["missing_items"]
        self.assertEqual((item["field"], item["earlier_answer"]), ("protected_behavior", gap["reason"]))
        self.assertNotEqual(following["assignment"], packet["assignment"])
        self.answer(following, dict(protected_behavior=self.fields()["protected_behavior"]))
        self.call("run")
        self.assertEqual(self.finding()["proposal"]["missing"], [])

    def test_answer_without_sources_proves_nothing_and_the_questions_end(self):
        asked = set()
        for _ in range(assistance.ANSWER_LIMIT):
            _, packet = self.start()
            asked.add(packet["assignment"])
            reply = self.answer(packet, {name: dict(value=field["value"]) for name, field in self.fields().items()})
            self.assertEqual(reply["fields"]["accepted"], [])
            self.assertEqual({gap["reason"] for gap in reply["fields"]["missing"]}, {"the field names no source"})
        self.assertEqual(len(asked), assistance.ANSWER_LIMIT)
        last, = self.call("run")["iterations"]
        self.assertNotIn("pending_assignments", {key: value for key, value in last.items() if value})
        row = self.finding()
        self.assertEqual(set(row["proposal"]["missing"]),
                         {"protected_behavior", "counterexample", "independent_check", "recovery",
                          "first evidenced incorrect decision"})
        self.assertIn("answer_limit", [request["outcome"] for request in row["assistance"]])

    def test_a_changed_source_reopens_the_item(self):
        _, packet = self.start()
        self.answer(packet, self.fields())
        self.write(NOTE, "The bench run stands elsewhere.\n")
        self.call("run")
        self.assertEqual(self.finding()["proposal"]["missing"], ["counterexample"])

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
        self.assertNotIn(str(self.root), json.dumps(packet))
        self.assertEqual(record["withheld_lines"], 1)
        files = {entry["file"]: entry for entry in material["files"]}
        self.assertIn(dict(locator="pump/limit.py:2", text="    return torque > 60"), files["pump/limit.py"]["passages"])
        self.assertIn(BENCH, [entry["text"] for entry in files[NOTE]["passages"]])
        self.assertEqual(material["commits"]["total"], 1)
        self.assertIn("tests/test_limit.py:1", [entry["locator"] for entry in material["tests"]["shown"]])
        results = {entry["search"]: entry["result"] for entry in material["searches"]}
        self.assertEqual(results, {"project log": "FOUND", "named files": "FOUND", "Git history": "FOUND",
                                   "existing tests": "FOUND", "knowledge bases": "NOT_APPLICABLE"})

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
        self.assertEqual(served["proposal"]["missing"], [])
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
