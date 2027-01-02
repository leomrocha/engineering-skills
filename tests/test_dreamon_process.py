"""A typed DreamOn run works in its own process, passes each stop, and blocks neither the logging nor DreamOn compact."""
from contextlib import closing
import fcntl
import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
from unittest import mock

try:
    from .test_dreamon_loop import LoopTest as _LoopTest
    from .test_dreamon import PACKAGE
except ImportError:
    from test_dreamon_loop import LoopTest as _LoopTest
    from test_dreamon import PACKAGE

from harness import capture, cli, dreamon, dreamon_assistance as assistance, dreamon_evidence, dreamon_run as runner, incidents
from harness.state import Store, digest


class ProcessTest(_LoopTest):
    def hook(self, line):
        return cli.prompt_hook(Store(self.root, session="live"), dict(hook_event_name="UserPromptSubmit", prompt=line))

    def wait(self, condition, seconds=60):
        end = time.monotonic() + seconds
        while not (value := condition()):
            self.assertLess(time.monotonic(), end, "the condition did not come true")
            time.sleep(0.05)
        return value

    def last(self):
        with closing(runner.database(self.store, False)) as db:
            return runner.last_pass(db, "run")

    def started(self, reply):
        text = reply["reason"] if "reason" in reply else reply["hookSpecificOutput"]["additionalContext"]
        return re.search(r"\b[0-9a-f]{32}\b", text)[0], text


class OwnProcess(ProcessTest):
    def test_the_hook_returns_at_once_and_the_run_ends_by_itself(self):
        self.supply("a", "b", "c")
        self.limit(helper_seconds=1)
        with mock.patch.object(runner, "execute", side_effect=AssertionError("the hook runs no step")):
            ident, text = self.started(self.hook("/eng_sk_dreamon run"))
        self.assertIn("eng_sk --session live /eng_sk_dreamon status", text)
        self.assertIn("eng_sk --session live /eng_sk_dreamon stop", text)
        done = self.wait(lambda: (row := self.last()) and row["finished_at"] and row)
        self.assertEqual((done["id"], done["ended_by"], done["examined"]), (ident, "helpers_silent", 3))
        # The agent of the same session reads the assignments of the run and can open each one.
        live = Store(self.root, session="live")
        named = self.call("status", store=live)["helper_assignments"]
        self.assertEqual(len(named), 3)
        self.assertEqual(self.call("review", "--assignment", named[0], store=live)["packet"]["assignment"], named[0])
        self.assertEqual(self.call("status")["helper_assignments"], [])

    def test_one_run_takes_each_answer_and_starts_the_next_helper(self):
        self.supply("a", "b", "c")
        ident, _ = self.started(self.hook("/eng_sk_dreamon run --helpers 1"))
        live, seen = Store(self.root, session="live"), []
        for _ in range(3):
            new = self.wait(lambda: [name for name in self.call("status", store=live)["helper_assignments"]
                                     if name not in seen])
            self.assertEqual(len(new), 1)                       # One helper works at one time.
            self.assertIn("It waits for the answers of 1 helper", self.wait(
                lambda: (text := self.call("status")["text"]) if "It waits for" in (text := self.call("status")["text"]) else ""))
            seen += new
            packet = self.call("review", "--assignment", new[0], store=live)["packet"]
            self.answer(packet, store=live)
        self.assertEqual(len(set(seen)), 3)
        self.assertEqual(json.loads(self.hook("/eng_sk_dreamon stop")["reason"])["run"], ident)
        done = self.wait(lambda: (row := self.last())["finished_at"] and row)
        self.assertEqual((done["id"], done["ended_by"]), (ident, "user_stop"))
        self.assertGreater(done["examined"], 3)

    def test_a_prompt_groups_two_questions_in_one_place_with_eight_existing_offers(self):
        self.repository()
        live = Store(self.root, session="live")
        self.limit(helper_seconds=1)
        self.supply(*(f"independent {n}" for n in range(8)))
        self.assertEqual(self.call("run", store=live)["helpers_started"], 8)
        (self.root / "shared.py").write_text("LIMIT = 60\n")
        self.git("add", "shared.py")
        self.git("commit", "-qm", "add program used by two findings")
        self.supply("pump limit", component="shared.py", cause="The pump exceeds its design limit.")
        self.supply("missing units", component="shared.py", cause="The output does not state the sampling units.")
        self.supply("independent next")
        ident, _ = self.started(self.hook("/eng_sk_dreamon run --helpers 10"))
        done = self.wait(lambda: (row := self.last()) and row["id"] == ident and row["finished_at"] and row)
        self.assertEqual(done["helpers_started"], 3)
        status = self.call("status", store=live)
        self.assertEqual(len(status["helper_assignments"]), 11)
        self.assertEqual(len(status["helper_groups"]), 10)
        first, final = status["helper_groups"]["same file: shared.py"]
        self.answer(self.call("review", "--assignment", first, store=live)["packet"], store=live)
        groups = self.call("status", store=live)["helper_groups"]
        self.assertEqual(groups["same file: shared.py"], [final])
        self.assertEqual(len(groups), 10)
        self.answer(self.call("review", "--assignment", final, store=live)["packet"], store=live)
        self.assertEqual(len(self.call("status", store=live)["helper_groups"]), 9)

    def test_a_run_for_one_finding_takes_the_answer_of_its_helper(self):
        self.supply("a", "b")
        self.limit(helper_seconds=5)
        self.call("run", "--helpers", "0")
        chosen = next(iter(self.rows().values()))["id"]
        ident, _ = self.started(self.hook(f"/eng_sk_dreamon run --finding {chosen}"))
        live = Store(self.root, session="live")
        name, = self.wait(lambda: self.call("status", store=live)["helper_assignments"])
        self.answer(self.call("review", "--assignment", name, store=live)["packet"], store=live)
        done = self.wait(lambda: (row := self.last()) and row["id"] == ident and row["finished_at"] and row)
        # The answer leaves items open. The run asks the next question and ends without a second answer.
        self.assertEqual((done["examined"], done["ended_by"]), (2, "helpers_silent"))

    def test_a_second_run_names_the_present_one_and_the_user_can_stop_it(self):
        self.supply(*(f"finding {n}" for n in range(400)))
        ident, _ = self.started(self.hook("/eng_sk_dreamon run"))
        self.wait(lambda: (row := self.last()) and row["examined"])
        again, text = self.started(self.hook("/eng_sk_dreamon run"))
        self.assertEqual(again, ident)
        self.assertIn("works already", text)
        self.assertEqual(json.loads(self.hook("/eng_sk_dreamon stop")["reason"])["run"], ident)
        done = self.wait(lambda: (row := self.last())["finished_at"] and row)
        self.assertEqual(done["ended_by"], "user_stop")
        self.assertLess(done["examined"], 400)
        self.assertIn("because the user stopped it", self.call("status")["text"])
        with self.assertRaisesRegex(ValueError, "no DreamOn run works"):
            self.call("stop")
        self.assertGreater(self.call("run", "--helpers", "0")["examined"], 0)

    def test_two_prompts_before_the_start_of_the_run_name_one_run(self):
        self.supply("a")
        self.limit(helper_seconds=1)
        with mock.patch.object(cli.dreamon, "running", return_value=None):
            replies = [self.started(self.hook("/eng_sk_dreamon run")) for _ in range(2)]
        self.assertEqual(len({ident for ident, _ in replies}), 1)
        self.assertIn("started no second run", replies[1][1])
        self.wait(lambda: (row := self.last()) and row["finished_at"])

    def test_a_stop_before_the_child_publishes_its_run_keeps_the_findings_for_the_next_run(self):
        self.supply("independent finding")
        children = []

        # The real child holds the start reservation while its stdin gates the command's entry point.
        def detach(store, words, *, output, env, held):
            gate = ("import runpy, sys; sys.stdin.read(1); sys.argv = sys.argv[1:]; "
                    "runpy.run_path(sys.argv[0], run_name='__main__')")
            child = subprocess.Popen([sys.executable, "-B", "-c", gate, str(PACKAGE / "scripts/eng_sk.py"),
                                      "--session", store.session, *words],
                                    cwd=store.project, stdin=subprocess.PIPE, stdout=output, stderr=output,
                                    pass_fds=held, env={**os.environ, **env})
            children.append(child)
            return child

        with mock.patch.object(capture, "detach", side_effect=detach):
            ident, _ = self.started(self.hook("/eng_sk_dreamon run"))
        child, = children
        try:
            self.assertIsNone(dreamon.running(self.store))
            self.assertIsNone(dreamon.waiting(self.store))
            with dreamon.only_run(self.store, "project"):
                independent = dreamon.running(self.store)
                reply = json.loads(self.hook("/eng_sk_dreamon stop")["reason"])
                self.assertEqual((reply["status"], reply.get("run")), ("RECORDED", ident), reply)
                child.communicate(input=b"go", timeout=60)
                output = (self.store.base / runner.RUN_OUTPUT).read_text()
                self.assertEqual(child.returncode, 0, output)
                self.assertEqual(json.loads(output)["stop"], "user_stop")
                self.assertEqual(dreamon.running(self.store), independent)
            self.assertTrue(self.call("consolidate")["iterations"])
            saved = self.last()
            self.assertEqual((saved["id"], saved["ended_by"], saved["examined"]), (ident, "user_stop", 0))
            self.assertEqual(self.call("status", store=Store(self.root, session="live"))["helper_assignments"], [])
        finally:
            if child.poll() is None:
                child.kill()
                child.communicate()
        with self.assertRaisesRegex(ValueError, "no DreamOn run works or waits"):
            self.call("stop")
        with (self.store.base / runner.START_LOCK).open("r+") as reservation:
            fcntl.flock(reservation, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(reservation.read(), ident)
            with self.assertRaisesRegex(ValueError, "no DreamOn run works or waits"):
                self.call("stop")
        recovered = self.call("run", "--helpers", "0")
        self.assertNotEqual(recovered["batch_id"], ident)
        self.assertEqual(recovered["examined"], 1)

    def test_only_a_stop_returns_open_client_assignments_to_another_session(self):
        for ending in ("helpers_silent", "user_stop"):
            with self.subTest(ending=ending):
                self.supply(ending)
                self.call("consolidate")
                finding = self.rows()[ending]["id"]
                self.limit(helper_seconds=1 if ending == "helpers_silent" else 60)
                live, other = Store(self.root, session="live"), Store(self.root, session="second")
                earlier = set(self.call("status", store=live)["helper_assignments"])
                ident, _ = self.started(self.hook("/eng_sk_dreamon run"))
                name, = self.wait(lambda: set(self.call("status", store=live)["helper_assignments"]) - earlier)
                packet = self.call("review", "--assignment", name, store=live)["packet"]
                self.assertEqual((packet["assignment"], packet["finding_id"]), (name, finding))
                if ending == "user_stop":
                    stop = json.loads(self.hook("/eng_sk_dreamon stop")["reason"])
                    self.assertEqual((stop["status"], stop["run"]), ("RECORDED", ident))
                done = self.wait(lambda: (row := self.last()) and row["id"] == ident and row["finished_at"] and row)
                self.assertEqual(done["ended_by"], ending)
                self.assertEqual(self.call("review", "--assignment", name, store=live)["packet"]["assignment"], name)
                reply = self.call("run", store=other)
                expected = int(ending == "user_stop")
                self.assertEqual(reply["helpers_started"], expected)
                self.assertEqual(len(reply.get("pending_assignments", [])), expected)
                if ending == "user_stop":
                    reassigned, = reply["pending_assignments"]
                    self.assertEqual(reassigned["finding_id"], finding)
                    self.assertNotEqual(reassigned["assignment"], name)
                self.path.write_text("")
                self.call("consolidate")

    def test_a_client_answer_frees_its_helper_place(self):
        self.supply("a", "b")
        self.limit(helper_seconds=1)
        self.call("run", "--helpers", "0")
        ids = {row["item"]: row["id"] for row in self.rows().values()}
        live = Store(self.root, session="live")
        ident, _ = self.started(self.hook(f"/eng_sk_dreamon run --helpers 1 --finding {ids['a']}"))
        self.wait(lambda: (row := self.last()) and row["id"] == ident and row["finished_at"])
        name, = self.call("status", store=live)["helper_assignments"]
        self.answer(self.call("review", "--assignment", name, store=live)["packet"], store=live)
        ident, _ = self.started(self.hook(f"/eng_sk_dreamon run --helpers 1 --finding {ids['b']}"))
        done = self.wait(lambda: (row := self.last()) and row["id"] == ident and row["finished_at"] and row)
        self.assertEqual(done["ended_by"], "helpers_silent")
        other, = self.call("status", store=live)["helper_assignments"]
        self.assertNotEqual(other, name)

    def test_a_late_answer_serves_the_run_of_another_session(self):
        (self.root / "limit.py").write_text("LIMIT = 60\n")
        self.supply("a", component="limit.py")
        self.limit(helper_seconds=1)
        self.hook("/eng_sk_dreamon run")
        self.wait(lambda: (row := self.last()) and row["finished_at"])
        live = Store(self.root, session="live")
        name, = self.call("status", store=live)["helper_assignments"]
        self.answer(self.call("review", "--assignment", name, store=live)["packet"], store=live,
                    protected_behavior=dict(value="The limit is 60", source="limit.py:1", quote="LIMIT = 60"))
        self.assertEqual(self.call("run", store=Store(self.root, session="second"))["examined"], 1)

    def test_a_second_prompt_never_names_an_ended_run(self):
        self.supply("a")
        self.limit(helper_seconds=1)
        old, _ = self.started(self.hook("/eng_sk_dreamon run"))
        self.wait(lambda: (row := self.last()) and row["finished_at"] and not runner.dreamon.running(self.store))
        new, path = "b" * 32, self.store.base / runner.START_LOCK
        with path.open("r+") as first:
            self.wait(lambda: self.locked(first))
            self.assertEqual(first.read(), old)
            timer = threading.Timer(0.2, lambda: os.pwrite(first.fileno(), new.encode(), 0))
            timer.start()
            self.addCleanup(timer.join)
            self.assertEqual(runner.start(self.store, ["run"]), (new, False))

    def locked(self, stream):
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        return True

    def test_a_run_that_fails_states_its_reason(self):
        self.supply("a")
        with mock.patch.object(runner, "execute", side_effect=ValueError("the evidence folder is damaged")):
            with self.assertRaises(ValueError):
                self.call("run")
        text = self.call("status")["text"]
        self.assertIn("because it failed: the evidence folder is damaged", text)


class Stops(ProcessTest):
    def test_a_fault_outside_a_stage_stops_only_its_finding(self):
        self.supply("a", "broken", "c")
        original = assistance.delivery

        def fail(store, row, request, **options):
            if row["item"] == "broken":
                raise ValueError("the packet holds no receipt")
            return original(store, row, request, **options)

        with mock.patch.object(assistance, "delivery", side_effect=fail):
            reply = self.call("run")
        self.assertEqual((reply["examined"], reply["ended_by"]), (3, "no_distinct_work"))
        self.assertEqual(reply["stops"]["failed"], 1)
        with closing(runner.database(self.store, False)) as db:
            blocked = db.execute("SELECT reason FROM blocked").fetchall()
        self.assertEqual(blocked, [("the packet holds no receipt",)])
        events, _ = incidents.events(self.store)
        self.assertTrue([row for row in events if row.get("operation") == "dreamon.run" and row.get("code") == "ValueError"])
        self.assertEqual(self.call("run")["ended_by"], "no_distinct_work")

    def test_a_report_that_fails_never_ends_the_run(self):
        self.supply("a", "b")
        with mock.patch("kb.dreamon_report.render", side_effect=OSError("the report folder is full")):
            reply = self.call("run")
        self.assertEqual((reply["examined"], reply["ended_by"]), (2, "no_distinct_work"))
        self.assertTrue(any("the report folder is full" in text for text in reply["missing"]))

    def test_an_automatic_run_that_ended_early_leaves_its_finding_to_the_next_one(self):
        self.supply("a", "b")
        self.call("on")
        self.full()
        with mock.patch.object(assistance, "investigate", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.call("run", automatic=True)
        self.assertEqual(self.call("run", automatic=True)["examined"], 2)

    def test_the_waiting_assignments_start_before_the_new_findings(self):
        self.supply("a", "b", "c")
        self.call("run", "--helpers", "0")
        self.supply("d")
        order = []
        original = assistance.investigate

        def observed(store, row, **options):
            with closing(runner.database(self.store, False)) as db:
                order.append(db.execute("SELECT count(*) FROM run_work WHERE active=1").fetchone()[0])
            return original(store, row, **options)

        with mock.patch.object(assistance, "investigate", side_effect=observed):
            reply = self.call("run", "--helpers", "3")
        self.assertEqual(order, [4])      # Three started assignments and the present finding.
        self.assertEqual((reply["helpers_started"], reply["helpers_waiting"]), (3, 1))


class KnowledgeTime(ProcessTest):
    def search(self, found):
        def find(store, sources, term, *, seconds, stop=None):
            found.append(seconds)
            return dict(status="candidates require applicability review", matches=[], complete=True)

        return mock.patch("harness.knowledge_retrieval.find_records", side_effect=find)

    def results(self):
        return {row["item"]: next(search for search in row["investigation"]["local_search"]["searches"]
                                  if search["search"] == "knowledge bases") for row in self.rows().values()}

    def test_two_searches_in_a_run_share_the_project_mcp_process(self):
        from harness import knowledge_transport as transport
        from installers.native import launch
        from harness import local_models

        self.supply("a", "b", "c", "d", kb="engineering")
        binding = self.store.project / ".engineering-skills" / "binding.json"
        binding.parent.mkdir(parents=True, exist_ok=True)
        binding.write_text("{}")
        process = mock.MagicMock()
        replies = []

        def find(store, sources, term, *, seconds, stop=None):
            with transport.project_mcp(store, lambda: seconds) as (call, reason):
                self.assertIsNone(reason)
                try:
                    replies.append(call("search_kbs", {}))
                except transport.TransportUnavailable:
                    replies.append("unavailable")
            return dict(status="candidates require applicability review", matches=[], complete=True)

        with mock.patch.object(transport, "permission", return_value="permitted"), \
                mock.patch.object(transport, "binding_damage", return_value=None), \
                mock.patch.object(local_models, "settings", return_value={"classifier": False}), \
                mock.patch.object(transport.components, "effective", return_value=True), \
                mock.patch.object(transport.subprocess, "Popen", return_value=process) as start, \
                mock.patch.object(transport.ProjectMCP, "start"), \
                mock.patch.object(transport.ProjectMCP, "call", side_effect=[({}, 0), ({}, 0),
                                  transport.TransportUnavailable("closed"), ({}, 0)]), \
                mock.patch.object(launch, "arguments", return_value=["python", "-B", str(binding.parent / "run.py")]), \
                mock.patch("harness.knowledge_retrieval.find_records", side_effect=find):
            self.call("run")
        self.assertEqual(replies, [({}, 0), ({}, 0), "unavailable", ({}, 0)])
        self.assertEqual(start.call_count, 2)
        self.assertEqual(process.wait.call_count, 2)

    def test_a_search_without_time_runs_in_the_next_run(self):
        self.supply("a", "b", kb="engineering")
        found, original = [], dreamon_evidence.LocalSearch.search

        def late(this, row):
            this.knowledge_left = 0
            return original(this, row)

        with mock.patch.object(dreamon_evidence.LocalSearch, "search", late), self.search(found):
            self.call("run", "--helpers", "0")
        self.assertEqual({row["result"] for row in self.results().values()}, {"NOT_RUN"})
        self.assertEqual(found, [])
        dreamon_evidence.local_search(self.store).knowledge_left = dreamon_evidence.KNOWLEDGE_SECONDS
        with self.search(found):
            reply = self.call("run")
        self.assertEqual((reply["examined"], len(found)), (2, 2))
        self.assertGreater(min(found), 120)
        self.assertEqual({row["result"] for row in self.results().values()}, {"NOT_FOUND"})
        with self.search(found):
            self.assertEqual(self.call("run")["examined"], 0)


class Revisions(ProcessTest):
    def test_the_added_names_keep_the_revision_and_the_stage_of_a_stored_finding(self):
        source = dict(id="1:1", kind="failure", refs=["1:1"], text="The pump stops.")
        older = digest(source)
        self.assertEqual(runner.work_revision(dict(source, item="1:1", check="log.issue", kb=None)), older)
        named = dict(source, item="pump", check="log.issue", kb=None)
        self.assertEqual(runner.work_revision(named), digest(named))


class Together(ProcessTest):
    """The logging, DreamOn compact and a DreamOn run at the same time."""

    def signal(self, number):
        incidents.emit(self.store, "failure.observation", event_id=f"{number:032x}", channel="tool", outcome="FAILED",
                       operation="fixture")

    def collect(self):
        return subprocess.run([sys.executable, "-B", str(PACKAGE / "scripts/eng_sk.py"), "capture", "collect", "--compact"],
                              cwd=self.root, env=self.env, capture_output=True, text=True, timeout=60)

    def entries(self):
        with dreamon.open_log(self.store) as (_, log):
            return sum(1 for _ in log.after(None))

    def test_the_log_grows_and_compacts_during_a_run(self):
        session = Store(self.root, session="helper")
        self.supply("first")
        ident = self.call("run", store=session)["iterations"][0]["pending_assignments"][0]["assignment"]
        packet = self.call("review", "--assignment", ident, store=session)
        self.supply(*(f"finding {n}" for n in range(3)))
        self.call("on")
        entered, leave = threading.Event(), threading.Event()
        original = assistance.investigate

        def slow(store, row, **options):
            entered.set()
            self.assertTrue(leave.wait(120))
            return original(store, row, **options)

        replies = []
        with mock.patch.object(assistance, "investigate", side_effect=slow):
            worker = threading.Thread(target=lambda: replies.append(self.call("run")))
            worker.start()
            try:
                self.assertTrue(entered.wait(60))
                before = self.entries()
                self.signal(1)
                done = self.collect()
                self.assertEqual(done.returncode, 0, done.stderr)
                reply = json.loads(done.stdout)
                self.assertEqual((reply["collected"], reply["dreamon"]["status"]), (1, "SKIPPED"))
                self.assertEqual(reply["compaction"]["state"], "compacted")
                self.assertEqual(self.entries(), before + 1)
                # A helper of an earlier run records its answer.
                answered = self.answer(packet, session)
                self.assertEqual(answered["status"], "REPORTED")
            finally:
                leave.set()
                worker.join(120)
        self.assertEqual((replies[0]["examined"], replies[0]["ended_by"]), (3, "no_distinct_work"))

    def answer(self, packet, session):
        envelope = dict(packet["return_fields"], outcome="partial", text="No source names the component.", fields={})
        return assistance.receive(session, envelope)

    def test_the_status_names_a_waiting_run_and_the_stop_ends_it(self):
        self.supply("a")
        failures = []

        def work():
            try:
                self.call("run")
            except ValueError as error:
                failures.append(str(error))

        with dreamon.only_run(self.store, "project"):
            worker = threading.Thread(target=work)
            worker.start()
            for _ in range(100):
                status = self.call("status")
                if " waits since " in status["text"]:
                    break
                time.sleep(0.1)
            ident = self.call("stop")["run"]
            self.assertIn(f"The DreamOn run {ident} waits since", status["text"])
            worker.join(60)
            self.assertIn(f"stopped the DreamOn run {ident} before its start", failures[0])
        self.assertNotIn(" waits since ", self.call("status")["text"])
        with self.assertRaisesRegex(ValueError, "no DreamOn run works or waits"):
            self.call("stop")
        self.assertEqual(self.call("run")["examined"], 1)

    def test_a_run_waits_for_another_tool_and_never_for_another_run(self):
        self.supply("a")
        replies = []
        with dreamon.only_run(self.store, "project"):
            worker = threading.Thread(target=lambda: replies.append(self.call("run")))
            worker.start()
            time.sleep(1)
            self.assertFalse(replies)
        worker.join(60)
        self.assertEqual(replies[0]["examined"], 1)
        with dreamon.only_run(self.store, "project", run="0" * 32):
            with self.assertRaisesRegex(ValueError, "DreamOn run 0{32} works"):
                self.call("run")


if __name__ == "__main__":
    import unittest

    unittest.main()
