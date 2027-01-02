"""The start of a DreamOn run permits its corrections. DreamOn proves each one with its own test run."""
import json
import os
import time
import unittest
from unittest import mock

from harness import dreamon, dreamon_assistance as assistance, dreamon_effect, dreamon_run as runner
from harness.dreamon_evidence import LocalSearch
from harness.state import digest
import test_dreamon_effect as effects
import test_engine_loop as engine_fixture


class RunPermission(effects.Grants):
    def setUp(self):
        super().setUp()
        self.project_finding()
        self.git("config", "status.showUntrackedFiles", "no")       # The setting of the capture is no project change.

    def start(self, *options):
        reply = runner.command(self.store, ["run", *options, "project"])
        packet, = reply["iterations"][0]["pending_assignments"]
        return reply, packet

    def patch_answer(self, packet, text=engine_fixture.CODE_PATCH, **changes):
        path = self.root / "tmp" / (packet["assignment"] + ".patch")
        path.write_text(text)
        (path.parent / packet["assignment"]).mkdir(exist_ok=True)
        (path.parent / packet["assignment"] / "copy.py").write_text("")
        checks = changes.pop("checks", dict(failure=effects.CHECKS["failure"]))
        binding = {key: packet[key] for key in ("assignment_version", "assignment", "revision", "receipt")}
        return assistance.receive(self.store, dict(
            binding, outcome="answer", source=changes.pop("source", "harness/torque.py"), text=changes.pop("method", "Include the boundary"),
            counterexample=changes.pop("counterexample", "A value below the limit stays false"),
            correction=dict(patch_sha256=digest(path.read_bytes()), checkpoint=changes.pop("checkpoint", self.head),
                            checks=checks), **changes))

    def run_again(self, *options):
        reply = runner.command(self.store, ["run", *options, "project"])
        if "test sandbox is not available" in json.dumps(reply):
            self.skipTest("test sandbox is not available")
        return reply

    def test_a_returned_patch_becomes_a_tested_commit_without_a_second_grant(self):
        _, packet = self.start()
        self.assertIn("one test that fails before it", packet["question"])
        read = runner.command(self.store, ["review", "--assignment", packet["assignment"]])
        self.assertEqual(read["correction_format"]["checkpoint"], self.head)
        self.patch_answer(packet)
        kept = self.root / "tmp/other.txt"
        kept.write_text("another agent")
        with mock.patch.object(dreamon_effect, "authorize", side_effect=AssertionError("no second question")):
            reply = self.run_again()
        fix, = reply["fixes"]
        self.assertEqual(fix["commit"], self.git("rev-parse", "HEAD"))
        self.assertEqual(reply["stops"], {"complete": 1})
        self.assertFalse([run for run in reply["iterations"] if run.get("pending_assignments")])
        self.assertEqual((fix["result"], fix["tests"]), ("PASSED", dict(failure=effects.CHECKS["failure"])))
        self.assertEqual(self.git("rev-parse", "HEAD^"), self.head)
        with runner.dreamon.open_log(self.store) as (_, log):
            entry = [record for _, record in log.after(None) if record["author"] == "DreamOn"][-1]
        self.assertEqual((entry["kind"], entry["outcome"]), ("correction", "fixed"))
        self.assertIn(fix["commit"], entry["text"])
        self.assertIn("Method: Include the boundary", entry["text"])
        self.assertEqual(self.git("show", "HEAD:harness/torque.py"), engine_fixture.FIXED.rstrip())
        # DreamOn deletes only its own temporary files.
        left = {path.name for path in (self.root / "tmp").iterdir()}
        self.assertFalse([name for name in left if name.startswith(packet["assignment"])])
        self.assertIn("other.txt", left)
        self.assertFalse(list(self.root.rglob("*.scoped-trial")))
        status = runner.command(self.store, ["status"])
        permission = status["last_run"]["permission"]
        self.assertEqual((permission["fixes"], permission["started_by"]["way"]), (runner.FIXES, "command"))
        self.assertEqual(set(permission["scope"]), {"helpers", "corrections", "tests", "local commits"})
        self.assertIn("It committed 1 correction: " + fix["commit"][:8], status["text"])
        self.assertEqual(self.run_again()["fixes"], [])

    def test_selected_pass_reuses_applied_receipt_on_resume(self):
        runner.command(self.store, ["consolidate", "project"])
        task = next(item for item in runner.command(self.store, ["list", "tasks"])["tasks"]
                    if item["area"] == "project")
        first, packet = self.start("--task", "id:" + task["id"])
        self.patch_answer(packet)
        fixed = runner.command(self.store, ["run", "--resume", first["batch_id"]])
        if "test sandbox is not available" in json.dumps(fixed):
            self.skipTest("test sandbox is not available")
        fix, = fixed["fixes"]
        second = runner.command(self.store, ["run", "--resume", first["batch_id"]])
        self.assertEqual(second["fixes"], [])
        self.assertEqual(self.git("rev-parse", "HEAD"), fix["commit"])
        saved, = second["selected_tasks"]
        self.assertEqual(saved["saved_result"]["result"], "applied_repair")
        self.assertEqual(saved["saved_result"]["proof"]["commit"], fix["commit"])

    def replay(self, patch, code, tests=""):
        """Commit the program and more tests, then run the two trials of the patch."""
        for name, text in (("harness/torque.py", code),
                           ("tests/test_torque.py", engine_fixture.TESTS + engine_fixture.NEW_TEST + effects.METHODS + tests)):
            if (self.root / name).read_text() != text:
                self.update_baseline(name, text)
        path = self.root / "tmp/change.patch"
        path.write_text(patch)
        files = self.improve.parse_patch(patch)["files"]
        with self.improve.child_context(sandbox=True):
            proof = self.improve.replay(self.root, path, files, [effects.CHECKS["failure"]], self.root / "tmp/trial")
        if "sandbox is not available" in str(proof["cause"]):
            self.skipTest("test sandbox is not available")
        return proof

    OLD = "\n    def test_old(self):\n        self.fail('the old fault ' + str(torque.limit(60)))\n"

    def test_a_trial_runs_the_test_of_the_bug_only_and_the_commit_says_so(self):
        self.update_baseline("tests/test_torque.py", engine_fixture.TESTS + engine_fixture.NEW_TEST + effects.METHODS + self.OLD)
        _, packet = self.start()
        self.patch_answer(packet)
        fix, = self.run_again()["fixes"]
        self.assertEqual(self.git("show", "HEAD:harness/torque.py"), engine_fixture.FIXED.rstrip())
        self.assertNotIn("warnings", fix)
        self.assertEqual(self.git("show", "-s", "--format=%B", fix["commit"]).splitlines()[-1], self.improve.DID_NOT_RUN)

    def test_a_test_that_stops_in_the_program_proves_a_correction(self):
        code = engine_fixture.CODE + "\n\ndef read(text):\n    return float(text)\n"
        tests = ("\n    def test_empty(self):\n        self.assertEqual(torque.read(''), 0)\n"
                 "\n    def test_added(self):\n        self.assertEqual(torque.added(), 1)\n")
        self.update_baseline("tests/test_torque.py", engine_fixture.TESTS + effects.METHODS + tests)
        self.update_baseline("harness/torque.py", code)
        fixed = engine_fixture.diff("harness/torque.py", code, code.replace("float(text)", "float(text or 0)") + "\n\ndef added():\n    return 1\n")
        _, packet = self.start()
        self.patch_answer(packet, fixed, checks=dict(failure="test_torque.TorqueTest.test_added"))
        reply = self.run_again()
        self.assertEqual(reply["fixes"], [])
        packet, = [new for run in reply["iterations"] for new in run.get("pending_assignments", ())]
        self.assertIn("a name is absent in the test", packet["question"])
        self.patch_answer(packet, fixed, checks=dict(failure="test_torque.TorqueTest.test_empty"))
        self.assertEqual(len(self.run_again()["fixes"]), 1)

    def test_a_patch_that_breaks_a_test_returns_beside_an_older_failure(self):
        code = engine_fixture.CODE + "\n\ndef unit():\n    return 'N m'\n"
        tests = self.OLD + "\n    def test_unit(self):\n        self.assertEqual(torque.unit(), 'N m')\n"
        proof = self.replay(engine_fixture.diff("harness/torque.py", code, code.replace("> 60", ">= 60").replace("N m", "Nm")), code, tests)
        self.assertIn("the patch breaks 1 tests", proof["cause"])
        self.assertIn("test_unit: passed without the patch, AssertionError: 'Nm' != 'N m'", proof["cause"])
        self.assertEqual([row["test"] for row in proof["warnings"]], ["test_torque.TorqueTest.test_old"])

    def test_a_new_test_of_the_patch_that_fails_is_no_older_failure(self):
        before = engine_fixture.TESTS + engine_fixture.NEW_TEST + effects.METHODS
        for name, old, new in (("tests/test_torque.py", before, before + "\n    def test_new(self):\n        self.fail('new')\n"),
                               ("tests/test_added.py", "", "import absent_module\n")):
            with self.subTest(name=name):
                patch = engine_fixture.diff(name, old, new) if old else "--- /dev/null\n+++ b/tests/test_added.py\n@@ -0,0 +1 @@\n+" + new
                proof = self.replay(engine_fixture.CODE_PATCH + patch, engine_fixture.CODE)
                self.assertTrue(proof["cause"], proof)
                self.assertEqual(proof["warnings"], [])

    def test_a_failed_named_test_ends_the_trial_before_the_other_tests(self):
        proof = self.replay(engine_fixture.diff("harness/torque.py", engine_fixture.CODE, engine_fixture.CODE + "\n\nLIMIT = 60\n"),
                            engine_fixture.CODE, self.OLD)
        self.assertRegex(proof["cause"], "a named test does not pass after the change .*: failure, AssertionError")
        self.assertEqual(list(proof["test_result"]["outcomes"]), [effects.CHECKS["failure"]])

    def test_a_run_without_an_outcome_refuses_beside_an_older_failure(self):
        proof = self.replay(engine_fixture.CODE_PATCH, engine_fixture.CODE, self.OLD + (
            "\n    def test_zz_end(self):\n        import os\n        os._exit(1)\n"))
        self.assertIn("the test process gave no outcome", proof["cause"])

    def test_a_word_and_a_value_stay_in_the_answer_and_give_a_warning(self):
        _, packet = self.start()
        given = dict(counterexample="The secrets module stays.\nThe call has pass" + 'word = "test123" in it.\n-----BEGIN ' + "PRIVATE KEY-----",
                     model_id="pass" + "word=hunter27")
        reply = self.patch_answer(packet, **given)
        self.assertEqual([(row["field"], row["line"], row.get("word")) for row in reply["warnings"]],
                         [("counterexample", 1, "secrets"), ("counterexample", 2, None), ("counterexample", 3, None), ("model_id", 1, None)])
        self.assertTrue(all(row["reason"] for row in reply["warnings"]))
        saved = self.store.snapshot()["dreamon_advice"][packet["assignment"]]
        self.assertEqual((saved["counterexample"], saved["other_fields"]), (given["counterexample"], dict(model_id=given["model_id"])))
        self.assertEqual(len(self.run_again()["fixes"]), 1)

    def test_the_next_question_holds_the_complete_error_text(self):
        reason = "the patch breaks 1 tests: test_a.B.test_c: FileNotFoundError: '/private/var/x', pass" + 'word = "test123"'
        text = assistance.correction_question(self.store, dict(corrections={"a": dict(reason=reason)}))
        self.assertTrue(text.endswith(reason), text)

    def test_a_warning_names_the_error_of_each_failed_subtest(self):
        old = ("\n    def test_old(self):\n        for limit in (60, 61):\n            with self.subTest(limit=limit):\n"
               "                self.fail(f'fault {limit} {torque.limit(60)}')\n")
        proof = self.replay(engine_fixture.CODE_PATCH, engine_fixture.CODE, old)
        warning, = proof["warnings"]
        self.assertEqual(warning["with_patch"], "AssertionError: fault 60 True | AssertionError: fault 61 True")

    def test_an_earlier_correction_reads_the_complete_record_of_a_cut_finding(self):
        text = "The boundary value gives a wrong result. " * 5 + "The place is harness/torque.py:2."
        with runner.dreamon.open_log(self.store) as (book, log):
            ref = log.append(dict(kind="failure", author="agent", text=text), book.tokenizer(log.state["reader"]))["ref"]
        (self.root / "harness/torque.py").write_text(engine_fixture.FIXED)
        self.git("commit", "-qam", "Include the limit")
        row = dict(id=ref, refs=[ref], component=None, cause=text[:160], text=text[:160], evidence=[])
        earlier = dict(commit=self.git("rev-parse", "HEAD"), test=effects.CHECKS["failure"])
        with self.assertRaisesRegex(ValueError, "changes no file that the finding names"):
            dreamon_effect.verify_earlier(self.store, dict(row, refs=[]), "0" * 64, earlier)
        try:
            proof = dreamon_effect.verify_earlier(self.store, row, "0" * 64, earlier)
        except ValueError as error:
            if "sandbox is not available" in str(error):
                self.skipTest("test sandbox is not available")
            raise
        self.assertEqual((proof["before"], proof["after"]), ("failure", "passed"))

    def test_namespace_denial_keeps_the_earlier_answer_for_the_next_proof(self):
        self.update_baseline("harness/torque.py", engine_fixture.FIXED)
        _, packet = self.start()
        self.earlier_answer(packet, self.head, effects.CHECKS["failure"])
        original = self.improve.run_tests
        denied = dict(failure_code="sandbox_unavailable", sandbox_unavailable=True, outcomes=None,
                      reason="the test sandbox is not available (namespace denied)")
        with mock.patch.object(self.improve, "run_tests", return_value=denied):
            first = runner.command(self.store, ["run", "project"])
        self.assertEqual(first["stops"], {"proof_retry": 1})
        self.assertEqual(first["helpers_started"], 0)
        pending = runner.command(self.store, ["review", "project"])["pending"]
        row, = pending
        self.assertEqual(row["proof_retry"]["assignment"], packet["assignment"])
        self.assertEqual(row["proof_retry"]["operation"], "sandbox_before")
        with mock.patch.object(self.improve, "run_tests", wraps=original) as replay:
            restored = self.run_again()
        self.assertEqual(restored["stops"], {"already_corrected": 1})
        self.assertEqual(replay.call_count, 2)
        self.assertEqual(restored["helpers_started"], 0)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)

    def test_a_patch_without_a_failing_test_gives_its_reason_to_the_next_helper(self):
        _, packet = self.start()
        self.patch_answer(packet, checks=dict(failure=effects.CHECKS["unaffected"]))
        reply = self.run_again()
        self.unchanged()
        self.assertEqual(reply["fixes"], [])
        self.assertEqual(reply["stops"]["correction_refused"], 1)
        again, = [new for run in reply["iterations"] for new in run.get("pending_assignments", ())]
        self.assertNotEqual(again["assignment"], packet["assignment"])
        self.assertIn("no named test fails before the change", again["question"])
        self.patch_answer(again)
        self.assertEqual(len(self.run_again()["fixes"]), 1)

    def test_a_refused_correction_of_a_waiting_run_asks_the_next_helper(self):
        """The run gives the first question, reads a wrong patch and asks again. It names no assignment that nothing holds."""
        import threading

        state = self.store.base / "dreamon-limits.json"
        state.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        state.write_text(json.dumps(dict(helper_seconds=4)))
        state.chmod(0o600)
        replies = []

        def work():
            with mock.patch.dict(os.environ, {runner.RUN_ID: "c" * 32}):
                replies.append(runner.command(self.store, ["run", "project"]))

        worker = threading.Thread(target=work)
        worker.start()
        self.addCleanup(worker.join)
        end, names = time.monotonic() + 60, []
        while not names and time.monotonic() < end:
            time.sleep(0.1)
            names = runner.command(self.store, ["status"])["helper_assignments"]
        packet = runner.command(self.store, ["review", "--assignment", names[0]])["packet"]
        unrepaired = engine_fixture.CODE.replace("\n", "\n# The limit stays.\n", 1)
        self.patch_answer(packet, engine_fixture.diff("harness/torque.py", engine_fixture.CODE, unrepaired))
        worker.join()
        self.assertEqual(replies[0]["stops"].get("correction_refused"), 1)
        names = runner.command(self.store, ["status"])["helper_assignments"]
        self.assertEqual(len(names), 1)
        again, = names
        self.assertNotEqual(again, packet["assignment"])
        self.assertIn("DreamOn refused correction 1", runner.command(self.store, ["review", "--assignment", again])["packet"]["question"])

    def test_selected_finding_refusal_asks_again_in_same_run(self):
        _, packet = self.start()
        unrepaired = engine_fixture.CODE.replace("\n", "\n# The limit stays.\n", 1)
        self.patch_answer(packet, engine_fixture.diff("harness/torque.py", engine_fixture.CODE, unrepaired))
        with mock.patch.object(dreamon_effect, "permit_correction", side_effect=ValueError("test patch refused")):
            reply = runner.command(self.store, ["run", "--finding", packet["finding_id"]])
        self.assertEqual(reply["stops"].get("correction_refused"), 1)
        packets = reply.get("pending_assignments", []) + [new for run in reply["iterations"] for new in run.get("pending_assignments", ())]
        self.assertEqual(len(packets), 1)
        again, = packets
        self.assertNotEqual(again["assignment"], packet["assignment"])
        self.assertIn("DreamOn refused correction 1", again["question"])

    def test_each_tried_correction_enters_the_project_log_with_its_case(self):
        with runner.dreamon.open_log(self.store) as (book, log):
            ref = log.append(dict(kind="failure", author="agent", case="limit", component="harness/torque.py",
                                  text="harness/torque.py excludes the limit"), book.tokenizer(log.state["reader"]))["ref"]
        row, errors = dict(self.row, refs=[ref], cause="wrong comparison"), []
        before = runner.groups(self.store, self.store.snapshot(), errors)
        runner.log_correction(self.store, row, "a" * 64, "test", "Refused: no test fails before", errors)
        runner.log_correction(self.store, row, "a" * 64, "correction", "Proof: commit 1", errors)
        self.assertEqual((errors, runner.groups(self.store, self.store.snapshot(), errors)), ([], before))
        texts = [record["text"] for record in LocalSearch(self.store).material(row)["records"]]
        self.assertEqual(len(texts), 3)
        self.assertIn("Refused: no test fails before", texts[1])
        self.assertIn("wrong comparison", texts[2])

    def test_the_reply_of_a_run_gives_the_warnings_of_its_log_entry(self):
        _, packet = self.start()
        line = "pass" + "word = 'test123'"
        self.patch_answer(packet, method="Include the boundary\n" + line)
        reply = self.run_again()
        warning, = [row for row in reply["log_warnings"] if row["line"] == 2]
        self.assertEqual((warning["field"], warning["reason"]), ("text", "an access value"))
        with runner.dreamon.open_log(self.store) as (_, log):
            self.assertIn(line, dict(log.after(None))[warning["ref"]]["text"])

    def earlier_answer(self, packet, commit, test, **line):
        binding = {key: packet[key] for key in ("assignment_version", "assignment", "revision", "receipt")}
        return assistance.receive(self.store, dict(binding, outcome="answer", source="harness/torque.py",
                                                   text="The present code holds the correction",
                                                   already_corrected=dict(commit=commit, test=test, **line)))

    def test_an_earlier_correction_with_a_passing_test_closes_the_finding(self):
        (self.root / "harness/torque.py").write_text(engine_fixture.FIXED)
        self.git("commit", "-qam", "Include the limit")
        corrected = self.git("rev-parse", "HEAD")
        self.update_baseline("docs/other.md", "later work")
        _, packet = self.start()
        self.assertIn("already_corrected", packet["question"])
        warning, = self.earlier_answer(packet, corrected, effects.CHECKS["failure"])["warnings"]
        self.assertEqual((warning["field"], warning["finding"]), ("already_corrected", packet["finding_id"]))
        reply = self.run_again()
        self.assertEqual((reply["stops"], reply["fixes"]), ({"already_corrected": 1}, []))
        self.assertFalse([run for run in reply["iterations"] if run.get("pending_assignments")])
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)
        self.assertFalse([path.name for path in (self.root / "tmp").iterdir() if path.name.startswith(packet["assignment"])])
        self.assertEqual(self.run_again()["examined"], 0)

    def test_one_run_proves_an_earlier_correction_and_repairs_a_current_failure(self):
        self.update_baseline("harness/torque.py", engine_fixture.FIXED)
        corrected = self.head
        folder = self.root / dreamon.loop_folder(self.store, self.area)
        with (folder / "findings.jsonl").open("a") as stream:
            print(json.dumps(dict(item="search-value", check="limit", evidence=["kb/search.py"])), file=stream)
        self.update_baseline("tests/test_search.py", (
            "import unittest\nfrom pathlib import Path\n\n\nclass Search(unittest.TestCase):\n    def test_value(self):\n"
            "        self.assertEqual((Path(__file__).parents[1] / 'kb/search.py').read_text(), 'x = 2\\n')\n"))
        baseline = self.head
        reply = runner.command(self.store, ["run", "project"])
        packets = {runner.command(self.store, ["review", "--assignment", packet["assignment"]])["context"]["item"]: packet
                   for run in reply["iterations"] for packet in run["pending_assignments"]}
        old, current = packets["torque-limit"], packets["search-value"]
        self.earlier_answer(old, corrected, effects.CHECKS["failure"])
        failure = "test_search.Search.test_value"
        self.patch_answer(current, engine_fixture.diff("kb/search.py", "x = 1\n", "x = 2\n"),
                          source="kb/search.py", checks=dict(failure=failure))

        reply = self.run_again("--fixes", "1")
        self.assertEqual(reply["stops"], {"already_corrected": 1, "complete": 1}, reply)
        earlier, = reply["already_corrected"]
        fix, = reply["fixes"]
        self.assertEqual((earlier["finding"], earlier["commit"]), (old["finding_id"], corrected))
        self.assertEqual((fix["finding"], fix["commit"]), (current["finding_id"], self.git("rev-parse", "HEAD")))
        self.assertEqual(self.git("rev-parse", "HEAD^"), baseline)
        tasks = {item["finding"]: item for item in runner.command(self.store, ["list", "tasks"])["tasks"]}
        previous = tasks[old["finding_id"]]["proof"]
        effect = tasks[current["finding_id"]]["proof"]
        self.assertEqual((previous["before"], previous["after"], previous["checked_head"]),
                         ("failure", "passed", earlier["checked_head"]))
        self.assertIn(previous["checked_head"], (baseline, fix["commit"]))
        self.assertEqual((effect["verification"]["before"][failure], effect["verification"]["after"][failure]),
                         ("failure", "passed"))

    def test_a_common_test_closes_only_the_finding_of_its_answer(self):
        findings = self.root / dreamon.loop_folder(self.store, self.area) / "findings.jsonl"
        findings.write_text(findings.read_text() + json.dumps(dict(item="torque-text", check="text", evidence=["harness/torque.py"])) + "\n")
        (self.root / "harness/torque.py").write_text(engine_fixture.FIXED)
        self.git("commit", "-qam", "Include the limit")
        corrected = self.git("rev-parse", "HEAD")
        self.update_baseline("docs/other.md", "later work")
        reply = runner.command(self.store, ["run", "--helpers", "5", "project"])
        first, second = [packet for run in reply["iterations"] for packet in run.get("pending_assignments", ())]
        number, line = next((number, line) for number, line in enumerate(engine_fixture.FIXED.splitlines(), 1) if ">=" in line)

        def answer(packet, quote):
            reply = self.earlier_answer(packet, corrected, effects.CHECKS["failure"], source=f"harness/torque.py:{number}", quote=quote)
            return [entry for entry in reply.get("warnings", ()) if entry.get("field") == "already_corrected"]

        self.assertEqual(answer(first, line.strip()), [])
        self.assertEqual(self.run_again()["stops"], {"already_corrected": 1})
        self.assertEqual([row["id"] for row in runner.command(self.store, ["review", "project"])["pending"]], [second["finding_id"]])
        # The second finding needs its own answer. A line that the file does not hold gives a warning, and the work goes on.
        warning, = answer(second, "return the line of a neighbour")
        self.assertEqual(warning["finding"], second["finding_id"])
        self.assertIn("quotes no line of code that stops the first failing step", warning["reason"])
        self.assertEqual(self.run_again()["stops"], {"already_corrected": 1})
        self.assertEqual(runner.command(self.store, ["review", "project"])["pending"], [])

    def test_an_earlier_correction_without_its_proof_closes_nothing(self):
        self.git("rm", "-q", "harness/torque.py")
        self.git("commit", "-qm", "Remove the file")
        self.update_baseline("harness/torque.py", engine_fixture.CODE)
        with self.assertRaisesRegex(ValueError, "adds the file of the finding"):
            dreamon_effect.verify_earlier(self.store, self.row, "0" * 64, dict(commit=self.head, test=effects.CHECKS["failure"]))
        (self.root / "harness/torque.py").write_text(engine_fixture.FIXED)
        self.git("commit", "-qam", "Include the limit")
        corrected = self.git("rev-parse", "HEAD")
        self.update_baseline("docs/other.md", "later work")
        _, packet = self.start()
        for commit, test, reason in ((self.head, effects.CHECKS["failure"], "changes no file that the finding names"),
                                     (corrected, effects.CHECKS["unaffected"], "does not fail on the commit before")):
            with self.subTest(reason=reason):
                self.earlier_answer(packet, commit, test)
                reply = self.run_again()
                self.assertEqual(reply["stops"].get("correction_refused"), 1, reply["stops"])
                packet, = [new for run in reply["iterations"] for new in run.get("pending_assignments", ())]
                self.assertIn(reason, packet["question"])

    def test_an_earlier_correction_of_a_test_runs_the_old_test_on_the_commit_before(self):
        old = engine_fixture.TESTS + engine_fixture.NEW_TEST.replace("assertTrue", "assertFalse")
        self.update_baseline("harness/torque.py", engine_fixture.FIXED)
        self.update_baseline("tests/test_torque.py", old)
        self.update_baseline("tests/test_torque.py", engine_fixture.TESTS + engine_fixture.NEW_TEST)
        try:
            proof = dreamon_effect.verify_earlier(self.store, dict(self.row, component="tests/test_torque.py"), "0" * 64,
                                                  dict(commit=self.head, test=effects.CHECKS["failure"]))
        except ValueError as error:
            if "sandbox is not available" in str(error):
                self.skipTest("test sandbox is not available")
            raise
        self.assertEqual((proof["before"], proof["after"]), ("failure", "passed"))

    def test_an_earlier_commit_that_changes_tests_only_closes_the_finding_with_a_warning(self):
        tests = engine_fixture.TESTS + engine_fixture.NEW_TEST
        findings = self.root / dreamon.loop_folder(self.store, self.area) / "findings.jsonl"
        findings.write_text(json.dumps(dict(item="torque-limit", check="limit", evidence=["harness/torque.py", "tests/test_torque.py"])) + "\n")
        self.update_baseline("tests/test_torque.py", tests)
        self.update_baseline("tests/test_torque.py", tests.replace("self.assertTrue(torque.limit(60))", "self.assertTrue(True)"))
        _, packet = self.start()
        self.earlier_answer(packet, self.head, effects.CHECKS["failure"])
        reply = self.run_again()
        self.assertEqual(reply["stops"], {"already_corrected": 1})
        closed, = reply["already_corrected"]
        self.assertEqual((closed["finding"], closed["commit"]), (packet["finding_id"], self.head))
        warning, = closed["warnings"]
        self.assertEqual(warning["file"], "tests/test_torque.py")
        self.assertIn("changes tests only", warning["reason"])
        with runner.dreamon.open_log(self.store) as (_, log):
            entry = [record for _, record in log.after(None) if record["author"] == "DreamOn"][-1]
        self.assertIn(warning["reason"], entry["text"])

    def test_an_error_of_the_test_alone_proves_no_earlier_correction(self):
        read = "\n\ndef read(text):\n    return float(text)\n"
        self.update_baseline("harness/torque.py", engine_fixture.CODE + read)
        (self.root / "harness/torque.py").write_text(engine_fixture.FIXED + read.replace("text)\n", "text or 0)\n") + "\n\ndef added():\n    return 1\n")
        (self.root / "tests/test_torque.py").write_text(engine_fixture.TESTS + (
            "\n    def test_added(self):\n        self.assertEqual(torque.added(), 1)\n"
            "\n    def test_rows(self):\n        self.assertEqual([1 for _ in range(torque.limit(60))][0], 1)\n"
            "\n    def test_empty(self):\n        self.assertEqual(torque.read(''), 0)\n"))
        self.git("commit", "-qam", "Read an empty text")
        commit = self.git("rev-parse", "HEAD")

        def verify(test):
            try:
                return dreamon_effect.verify_earlier(self.store, self.row, "0" * 64, dict(commit=commit, test="test_torque.TorqueTest." + test))
            except ValueError as error:
                if "sandbox is not available" in str(error):
                    self.skipTest("test sandbox is not available")
                raise

        proof = verify("test_empty")
        self.assertEqual((proof["before"], proof["after"]), ("error", "passed"))
        self.assertIn("ValueError: could not convert string to float", proof["before_error"])
        self.assertEqual(verify("test_rows")["before_error"], "IndexError: list index out of range")
        with self.assertRaisesRegex(ValueError, "a name is absent in the test"):
            verify("test_added")
        denied = "=" * 70 + "\nERROR: test_a (test_torque.T.test_a)\n" + "-" * 70 + '\nTraceback:\n  File "/trial/harness/torque.py", line 1\n'
        self.assertIsNone(dreamon_effect.program_error(self.improve, denied + "PermissionError: denied\n", "/x", "test_torque.T.test_a"))
        self.assertEqual(dreamon_effect.program_error(self.improve, denied + "KeyError: 1\n", "/x", "test_torque.T.test_a"), "KeyError: 1")

    def test_a_bug_that_returned_after_its_correction_stays_open_after_one_check(self):
        (self.root / "harness/torque.py").write_text(engine_fixture.FIXED)
        self.git("commit", "-qam", "Include the limit")
        corrected = self.git("rev-parse", "HEAD")
        self.update_baseline("harness/torque.py", engine_fixture.CODE)
        _, packet = self.start()
        self.earlier_answer(packet, corrected, effects.CHECKS["failure"])
        reply = self.run_again()
        self.assertEqual(reply["stops"], {"correction_refused": 1, "assistance_pending": 1})
        again, = [new for run in reply["iterations"] for new in run.get("pending_assignments", ())]
        self.assertIn("does not pass", again["question"])

    def test_a_private_line_of_a_patch_gives_a_warning_beside_the_commit(self):
        _, packet = self.start()
        fixed = engine_fixture.FIXED.replace("\n", "\n# See " + "_local" + "/notes.md\n", 1)
        self.patch_answer(packet, text=engine_fixture.diff("harness/torque.py", engine_fixture.CODE, fixed))
        fix, = self.run_again()["fixes"]
        warning, = fix["warnings"]
        self.assertEqual((warning["file"], warning["lines"]), ("harness/torque.py", [2]))
        self.assertNotIn("notes.md", str(warning))
        self.assertEqual(self.git("show", fix["commit"] + ":harness/torque.py"), fixed.strip())

    def test_the_commit_of_a_patch_leaves_a_new_ignored_file_out(self):
        self.update_baseline(".gitignore", (self.root / ".gitignore").read_text() + "*.lock\n")
        _, packet = self.start()
        self.patch_answer(packet, text=engine_fixture.CODE_PATCH + engine_fixture.diff("harness/torque.lock", "", "lock\n"))
        fix, = self.run_again()["fixes"]
        self.assertIn("left out of the commit", str(fix["warnings"]))
        self.assertEqual(self.git("diff-tree", "--no-commit-id", "--name-only", "-r", fix["commit"]), "harness/torque.py")
        self.assertEqual((self.root / "harness/torque.lock").read_text(), "lock\n")

    def test_a_refused_commit_gives_its_reason_to_the_next_helper(self):
        _, packet = self.start()
        self.patch_answer(packet)
        improve = dreamon_effect._modules()[1]
        with mock.patch.object(improve, "commit_change", side_effect=ValueError("the commit check refuses it")):
            reply = self.run_again()
        self.unchanged()
        self.assertEqual(reply["stops"].get("correction_refused"), 1, reply["stops"])
        self.assertFalse(list((self.store.base / "dreamon-effects").iterdir()))
        again, = [new for run in reply["iterations"] for new in run.get("pending_assignments", ())]
        self.assertIn("the commit check refuses it", again["question"])
        self.patch_answer(again)
        self.assertEqual(len(self.run_again()["fixes"]), 1)

    def test_an_interrupted_correction_continues_after_a_commit_of_another_agent(self):
        _, packet = self.start()
        self.patch_answer(packet)
        improve = dreamon_effect._modules()[1]
        with mock.patch.object(improve, "commit_change", side_effect=RuntimeError("the program ended")), \
                mock.patch.object(dreamon_effect, "_end_without_effect", return_value=None):
            try:
                self.run_again()
            except RuntimeError:
                pass
        self.git("checkout", "--", "harness/torque.py")
        self.assertTrue(list((self.store.base / "dreamon-effects").iterdir()))
        self.update_baseline("docs/other.md", "another agent")
        self.assertEqual(len(self.run_again()["fixes"]), 1)

    def test_a_finished_finding_starts_no_other_helper(self):
        _, packet = self.start()
        self.patch_answer(packet, fields={})        # The other items of the finding stay missing.
        reply = self.run_again()
        self.assertEqual((len(reply["fixes"]), reply["stops"]), (1, {"complete": 1}))
        self.assertFalse([run for run in reply["iterations"] if run.get("pending_assignments")])

    def test_a_failed_test_of_the_bug_refuses_the_patch_with_its_error(self):
        _, packet = self.start()
        wrong = engine_fixture.CODE + "\n\nLIMIT = 60\n"
        self.patch_answer(packet, text=engine_fixture.diff("harness/torque.py", engine_fixture.CODE, wrong))
        reply = self.run_again()
        self.assertEqual(reply["fixes"], [])
        again, = [new for run in reply["iterations"] for new in run.get("pending_assignments", ())]
        self.assertRegex(again["question"], "a named test does not pass after the change .*: failure, AssertionError")
        self.assertFalse(list(self.root.rglob("*.scoped-trial")))
        self.unchanged()

    def test_no_fix_number_and_no_event_permits_a_commit(self):
        _, packet = self.start("--fixes", "0")
        self.patch_answer(packet)
        self.assertEqual(self.run_again("--fixes", "0")["fixes"], [])
        self.unchanged()
        runner.command(self.store, ["on", "implement"])
        runner.command(self.store, ["on"])
        with self.store.transaction() as state:
            state[runner.KEY]["automatic_full"] = True
        reply = runner.command(self.store, ["run"], automatic=True)
        self.assertFalse(reply.get("fixes"))
        self.assertNotIn("permission", runner.command(self.store, ["status"])["last_run"])
        self.unchanged()
        self.store.base.joinpath("dreamon-limits.json").write_text('{"fixes": 0}')
        self.store.base.joinpath("dreamon-limits.json").chmod(0o600)
        self.assertEqual(self.run_again()["fixes"], [])
        self.unchanged()

    def test_the_permission_stops_at_its_scope(self):
        _, packet = self.start()
        for name, text in (("deletion", "deleted file mode 100644\n--- a/harness/torque.py\n+++ /dev/null\n"),):
            self.assertIn("no deletion", dreamon_effect.scope_error(self.store, ["harness/torque.py"], text))
        (self.root / "kb/pumps").mkdir(parents=True)
        (self.root / "kb/pumps/kb.json").write_text("{}")
        for name in (".claude/settings.json", "CLAUDE.md", "docs/AGENTS.md", "kb/pumps/sources.jsonl"):
            self.assertIn(name, dreamon_effect.scope_error(self.store, [name], ""))
        self.assertIsNone(dreamon_effect.scope_error(self.store, ["harness/torque.py", "kb/build.py"], ""))
        # A file with open changes of another agent stays as it is.
        path = self.root / "harness/torque.py"
        path.write_text(path.read_text() + "\nOPEN = True\n")
        self.patch_answer(packet)
        reply = self.run_again()
        self.assertEqual(reply["fixes"], [])
        self.assertIn("needs clean affected files", json.dumps(reply["missing"]))
        self.assertTrue(path.read_text().endswith("OPEN = True\n"))
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)

    def test_a_right_patch_works_in_the_files_of_the_project_without_a_copy(self):
        self.update_baseline("tests/test_torque.py", engine_fixture.TESTS)
        _, packet = self.start()
        self.patch_answer(packet, engine_fixture.CODE_PATCH + engine_fixture.TEST_PATCH)
        (self.root / "kb/search.py").write_text("x = 2\n")         # An open change of another agent in another file.
        with mock.patch.object(self.improve, "copy_tracked", side_effect=AssertionError("no copy")):
            fix, = self.run_again()["fixes"]
        self.assertEqual(self.git("show", "--format=", "--name-only", fix["commit"]).split(), ["harness/torque.py", "tests/test_torque.py"])
        self.assertEqual(self.git("status", "--porcelain"), "M kb/search.py")
        self.assertFalse(list(self.root.rglob("P-*.open")))

    def test_a_test_with_an_old_expectation_gets_its_correction_with_a_warning(self):
        old = engine_fixture.TESTS + engine_fixture.NEW_TEST.replace("assertTrue", "assertFalse")
        self.update_baseline("harness/torque.py", engine_fixture.FIXED)
        self.update_baseline("tests/test_torque.py", old)
        _, packet = self.start()
        self.patch_answer(packet, engine_fixture.diff("tests/test_torque.py", old, engine_fixture.TESTS + engine_fixture.NEW_TEST),
                          source="tests/test_torque.py")
        fix, = self.run_again()["fixes"]
        self.assertEqual(self.git("show", "--format=", "--name-only", fix["commit"]), "tests/test_torque.py")
        self.assertIn(dict(file="tests/test_torque.py", reason="the patch changes tests only, so it proves no change of a program"), fix["warnings"])

    def test_a_wrong_patch_leaves_each_file_as_before_and_keeps_a_later_change(self):
        self.update_baseline("tests/test_torque.py", engine_fixture.TESTS)
        self.update_baseline("harness/torque.py", engine_fixture.CODE + "\n\n\n\n\nUNIT = 'N m'\n")
        old = (self.root / "harness/torque.py").read_text()
        wrong = engine_fixture.diff("harness/torque.py", old, old.replace("> 60", "> 61")) + engine_fixture.TEST_PATCH
        _, packet = self.start()
        for later in (None, old.replace("N m", "Nm")):
            with self.subTest(later=later):
                self.patch_answer(packet, wrong)
                original, seen = self.improve.run_tests, []

                def run_tests(*args, **options):
                    seen.append(1)
                    if later and len(seen) == 2:        # Another agent changes the file during the trial.
                        path = self.root / "harness/torque.py"
                        path.write_text(path.read_text().replace("N m", "Nm"))
                    return original(*args, **options)

                with mock.patch.object(self.improve, "run_tests", side_effect=run_tests):
                    reply = self.run_again()
                self.assertEqual((reply["fixes"], reply["stops"]["correction_refused"]), ([], 1))
                self.assertEqual((self.root / "harness/torque.py").read_text(), later or old)
                self.assertEqual((self.root / "tests/test_torque.py").read_text(), engine_fixture.TESTS)
                self.assertFalse(list(self.root.rglob("P-*.open")))
                packet, = [new for run in reply["iterations"] for new in run.get("pending_assignments", ())]

    def two_patches(self):
        """Give one run two findings of different files, each with its patch."""
        folder = self.root / dreamon_effect.dreamon.loop_folder(self.store, self.area)
        with (folder / "findings.jsonl").open("a") as stream:
            stream.write(json.dumps(dict(item="search-value", check="limit", evidence=["kb/search.py"])) + "\n")
        self.update_baseline("tests/test_search.py", (
            "import unittest\nfrom pathlib import Path\n\n\nclass Search(unittest.TestCase):\n    def test_value(self):\n"
            "        self.assertEqual((Path(__file__).parents[1] / 'kb/search.py').read_text(), 'x = 2\\n')\n"))
        reply = runner.command(self.store, ["run", "project"])
        for run in reply["iterations"]:
            for packet in run["pending_assignments"]:
                if "kb/search.py" in json.dumps(runner.command(self.store, ["review", "--assignment", packet["assignment"]])):
                    self.patch_answer(packet, engine_fixture.diff("kb/search.py", "x = 1\n", "x = 2\n"), source="kb/search.py",
                                      checks=dict(failure="test_search.Search.test_value"))
                else:
                    self.patch_answer(packet)

    def log_area(self):
        """Give the project no component map, so its area `project` holds the findings of the project log."""
        self.git("rm", "-q", str(dreamon.TARGETS))
        self.git("commit", "-qm", "No component map")
        self.head = self.git("rev-parse", "HEAD")
        self.project_finding()

    def other_entry(self):
        """Another agent writes one entry into the project log."""
        with runner.dreamon.open_log(self.store) as (book, log):
            log.append(dict(kind="failure", author="agent", component="docs/other.md", text="Another bug of another agent."),
                       book.tokenizer(log.state["reader"]))

    def test_two_corrections_read_the_findings_one_time(self):
        self.log_area()
        self.two_patches()
        with mock.patch.object(runner, "evidence", wraps=runner.evidence) as read:
            reply = self.run_again()
        self.assertEqual((len(reply["fixes"]), read.call_count), (2, 1))

    def test_correction_allowance_retains_second_patch_and_continues_drafting(self):
        self.two_patches()
        folder = self.root / dreamon.loop_folder(self.store, "project") / "findings.jsonl"
        with folder.open("a") as stream:
            stream.write(json.dumps(dict(item="separate-draft", check="draft", evidence=["docs/other.md"])) + "\n")
        first = self.run_again("--fixes", "1")
        self.assertEqual(len(first["fixes"]), 1)
        deferred, = [item for item in first["deferred"] if item["reason"] == "fix_limit"]
        rows = runner.command(self.store, ["review", "project"])["pending"]
        self.assertTrue(any(row["item"] == "separate-draft" and row.get("proposal", {}).get("draft") for row in rows))
        second, = self.run_again("--fixes", "1")["fixes"]
        self.assertEqual(second["finding"], deferred["finding"])

    def test_a_log_entry_of_another_agent_starts_a_new_read(self):
        self.log_area()
        self.two_patches()
        original, seen = dreamon_effect._modules()[1].trial_in_place, []

        def trial(*args, **options):
            if not seen:
                self.other_entry()
            seen.append(1)
            return original(*args, **options)

        with mock.patch.object(dreamon_effect._modules()[1], "trial_in_place", side_effect=trial), \
                mock.patch.object(runner, "evidence", wraps=runner.evidence) as read:
            reply = self.run_again()
        self.assertEqual((len(reply["fixes"]), read.call_count), (2, 2))

    def test_pre_apply_check_rejects_a_lost_source_and_continues_the_other_repair(self):
        self.log_area()
        self.two_patches()
        findings = self.root / dreamon.loop_folder(self.store, "project") / "findings.jsonl"
        original = self.improve.trial_in_place
        tried = []

        def trial(root, patch, files, *args, **options):
            result = original(root, patch, files, *args, **options)
            tried.extend(files)
            if "harness/torque.py" in files:
                lines = findings.read_text().splitlines(keepends=True)
                findings.write_text("".join(line for line in lines if json.loads(line)["item"] != "torque-limit"))
                self.assertEqual(result["before"][effects.CHECKS["failure"]], "failure")
                self.assertEqual(result["after"][effects.CHECKS["failure"]], "passed")
            return result

        with mock.patch.object(self.improve, "trial_in_place", side_effect=trial):
            reply = self.run_again()
        self.assertCountEqual(tried, ["harness/torque.py", "kb/search.py"])
        self.assertEqual(len(reply["fixes"]), 1, reply["fixes"])
        fix, = reply["fixes"]
        self.assertEqual(self.git("rev-parse", "HEAD^"), self.head)
        self.assertEqual(self.git("show", "--format=", "--name-only", fix["commit"]), "kb/search.py")
        self.assertIn("the finding revision differs from the current input", reply["missing"])
        self.assertEqual((self.root / "harness/torque.py").read_text(), engine_fixture.CODE)
        runner.command(self.store, ["consolidate", "project"])
        tasks = runner.command(self.store, ["list", "tasks"])["tasks"]
        withdrawn, = [task for task in tasks if "current source report" in task["missing"]]
        self.assertEqual((withdrawn["state"], withdrawn["proof"]), ("unknown", None))

    def test_one_correction_names_both_reports_and_keeps_unproved_member_open(self):
        path = self.root / dreamon.loop_folder(self.store, self.area) / "findings.jsonl"
        path.write_text("".join(json.dumps(dict(item=item, check="limit", component="harness/torque.py", evidence=[source], cause=cause)) + "\n"
                                for item, source, cause in (
            ("one", "harness/torque.py", "The limit check in torque.py leaves out the value itself"),
            ("two", "docs/two.md", "torque.py: the limit check itself leaves out the value"),
            ("other", "docs/other.md", "torque.py reads each table a second time for a label"))))
        reply = runner.command(self.store, ["run", "project"])
        packets = [packet for run in reply["iterations"] for packet in run["pending_assignments"]]
        self.assertEqual(len(packets), 2)
        packet = next(packet for packet in packets
                      if runner.command(self.store, ["review", "--assignment", packet["assignment"]])["context"]["item"] == "one")
        self.patch_answer(packet)
        fix, = self.run_again()["fixes"]
        self.assertEqual((fix["finding"], fix["same_bug"]), (packet["finding_id"], ["docs/two.md"]))
        pending = {row["item"]: row for row in runner.command(self.store, ["review", "project"])["pending"]}
        self.assertEqual(set(pending), {"two", "other"})
        self.assertEqual(pending["two"]["previous_representative"]["result"], "own proof required")
        with runner.dreamon.open_log(self.store) as (_, log):
            entry = [record for _, record in log.after(None) if record["author"] == "DreamOn"][-1]
        self.assertIn("Other reports of this bug: docs/two.md.", entry["text"])

    def test_a_question_and_its_answer_use_the_read_of_the_run(self):
        self.log_area()
        _, packet = self.start()
        review = ["review", "--assignment", packet["assignment"]]
        with mock.patch.object(runner, "evidence", wraps=runner.evidence) as read:
            first = runner.command(self.store, review)
            self.assertEqual(read.call_count, 0)
            self.other_entry()
            self.assertEqual(runner.command(self.store, review), first)
            self.assertEqual(read.call_count, 1)
        runner.command(self.store, ["consolidate", "project"])
        with mock.patch.object(runner, "evidence", wraps=runner.evidence) as read:
            self.assertEqual(self.patch_answer(packet)["status"], "REPORTED")
            self.assertEqual(read.call_count, 0)
        self.other_entry()
        # The stored finding gives no answer after a change: here the new read does not hold the finding.
        with mock.patch.object(runner, "evidence", return_value={}), \
                self.assertRaisesRegex(ValueError, "stale DreamOn host assignment"):
            runner.command(self.store, review)

    def test_an_open_change_stays_and_the_run_corrects_the_next_bug(self):
        self.two_patches()
        path = self.root / "harness/torque.py"
        open_text = path.read_text() + "\nOPEN = True\n"
        path.write_text(open_text)
        reply = self.run_again()
        fix, = reply["fixes"]
        self.assertEqual(self.git("show", "--format=", "--name-only", fix["commit"]), "kb/search.py")
        self.assertEqual((path.read_text(), reply["stops"]["file_with_open_change"]), (open_text, 1))
        self.assertIn("harness/torque.py", json.dumps(reply["missing"]))
        # The answer stays ready. The next run uses it after the end of the open change.
        path.write_text(engine_fixture.CODE)
        self.assertEqual(len(self.run_again()["fixes"]), 1)

    def ended_run(self, name, call=1, *, after=False):
        """A DreamOn run in its own process that ends at this call of a function of kb/improve.py, or after it, as after a kill."""
        try:
            self.improve.loop_sandbox.available()
        except self.improve.loop_sandbox.SandboxUnavailable as error:
            self.skipTest(str(error))
        child = os.fork()
        if not child:
            try:
                original, seen = getattr(self.improve, name), []

                def end(*args, **options):
                    seen.append(1)
                    if len(seen) == call:
                        if after:
                            original(*args, **options)
                        os._exit(9)
                    return original(*args, **options)

                setattr(self.improve, name, end)
                runner.command(self.store, ["run", "project"])
            finally:
                os._exit(1)
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]), 9)

    def test_the_next_start_takes_the_patch_of_an_ended_process_back(self):
        self.update_baseline("tests/test_torque.py", engine_fixture.TESTS)
        _, packet = self.start()
        self.patch_answer(packet, engine_fixture.CODE_PATCH + engine_fixture.TEST_PATCH)
        for name, call, files, commit in (("run_tests", 1, ["tests/test_torque.py"], False),
                                          ("run_tests", 2, ["harness/torque.py", "tests/test_torque.py"], True),
                                          ("commit_change", 1, ["harness/torque.py", "tests/test_torque.py"], False)):
            with self.subTest(name=name, call=call):
                self.ended_run(name, call)
                self.assertEqual(self.git("diff", "--name-only").split(), files)
                record, = self.root.rglob("P-*.open")
                self.assertEqual(sorted(json.loads(record.read_text())["files"]), files)
                if commit:
                    self.update_baseline("docs/other.md", "another agent")
                (self.root / "kb/search.py").write_text("x = 2\n")
                taken = dreamon_effect.take_back_open(self.store)
                self.assertEqual((sorted(taken["files"]), taken["left"]), (files, {}))
                self.assertEqual(self.git("status", "--porcelain"), "M kb/search.py")
                (self.root / "kb/search.py").write_text("x = 1\n")
        self.ended_run("commit_change")
        reply = self.run_again()
        self.assertEqual((sorted(reply["open_patch"]["files"]), reply["open_patch"]["left"]), (["harness/torque.py", "tests/test_torque.py"], {}))
        self.assertEqual(len(reply["fixes"]), 1, reply["missing"])
        self.assertNotIn("open_patch", self.run_again())

    def test_a_patch_that_no_longer_fits_stays_and_the_reply_names_its_file(self):
        self.update_baseline("tests/test_torque.py", engine_fixture.TESTS)
        _, packet = self.start()
        self.patch_answer(packet, engine_fixture.CODE_PATCH + engine_fixture.TEST_PATCH)
        self.ended_run("commit_change")
        other = engine_fixture.FIXED.replace("torque >= 60", "torque >= 60.5")
        (self.root / "harness/torque.py").write_text(other)
        for _ in range(2):
            reply = self.run_again()
            self.assertEqual(list(reply["open_patch"]["left"]), ["harness/torque.py"])
            self.assertEqual(((self.root / "harness/torque.py").read_text(), reply["fixes"]), (other, []))
            self.assertEqual((self.root / "tests/test_torque.py").read_text(), engine_fixture.TESTS)
        self.git("commit", "-qam", "Another agent ends its change")
        self.assertEqual(self.run_again()["open_patch"]["left"], {})

    LONG = engine_fixture.CODE + "\n\n\n\n\nUNIT = 'N m'\n"

    def long_answer(self, limit):
        """Return a patch that writes this limit into a program with a line far below it. The method gives the other agent's change of this line."""
        self.update_baseline("tests/test_torque.py", engine_fixture.TESTS)
        self.update_baseline("harness/torque.py", self.LONG)
        _, packet = self.start()
        self.patch_answer(packet, engine_fixture.diff("harness/torque.py", self.LONG, self.LONG.replace("> 60", limit)) + engine_fixture.TEST_PATCH)
        path = self.root / "harness/torque.py"

        def other(commit=True):
            path.write_text(path.read_text().replace("N m", "Nm"))
            if commit:
                self.git("commit", "-qm", "Another agent changes the unit", "--", "harness/torque.py")
        return path, other

    def test_a_wrong_patch_in_a_commit_of_another_agent_has_its_name_in_each_reply(self):
        path, other = self.long_answer("> 61")
        self.ended_run("run_tests", 2)
        other()
        commit = self.git("rev-parse", "HEAD")[:12]
        path.write_text(path.read_text() + "MORE = 1\n")
        kept = path.read_text()
        for reply in (dreamon_effect.take_back_open(self.store), self.run_again()["open_patch"]):
            self.assertEqual(list(reply["left"]), ["harness/torque.py"])
            self.assertIn(f"the commit {commit} holds this patch", reply["left"]["harness/torque.py"])
            self.assertEqual(path.read_text(), kept)
            self.assertEqual((self.root / "tests/test_torque.py").read_text(), engine_fixture.TESTS)
        path.write_text(kept.replace("> 61", ">= 60"))
        self.git("commit", "-qam", "Include the limit")
        self.assertEqual(dreamon_effect.take_back_open(self.store)["left"], {})
        self.assertIsNone(dreamon_effect.take_back_open(self.store))

    def test_the_refusal_names_the_commit_that_took_a_wrong_patch_during_the_trial(self):
        _, other = self.long_answer("> 61")
        original, seen = self.improve.run_tests, []

        def run_tests(*args, **options):
            seen.append(1)
            if len(seen) == 2:
                other()
            return original(*args, **options)

        with mock.patch.object(self.improve, "run_tests", side_effect=run_tests):
            reply = self.run_again()
        reason, = [text for text in reply["missing"] if "does not pass after the change" in text]
        self.assertIn(f"DreamOn did not take the patch back in harness/torque.py: the commit {self.git('rev-parse', 'HEAD')[:12]} holds this patch", reason)
        question, = [new["question"] for run in reply["iterations"] for new in run.get("pending_assignments", ())]
        self.assertIn("holds this patch", question)

    def test_the_next_start_keeps_a_committed_correction_in_a_file_with_an_open_change(self):
        path, other = self.long_answer(">= 60")
        self.ended_run("commit_change", after=True)
        other(commit=False)
        reply = self.run_again()
        self.assertEqual(reply["open_patch"]["left"], {})
        self.assertEqual(path.read_text(), self.LONG.replace("> 60", ">= 60").replace("N m", "Nm"))
        self.assertNotIn("open_patch", self.run_again())

    def test_another_commit_during_the_work_starts_the_check_again(self):
        _, packet = self.start()
        self.patch_answer(packet)
        self.update_baseline("docs/other.md", "another agent")
        original, seen = dreamon_effect._modules()[1].trial_in_place, []

        def trial(*args, **options):
            seen.append(1)
            if len(seen) == 1:
                self.update_baseline("docs/other.md", "another commit")
            return original(*args, **options)

        with mock.patch.object(dreamon_effect._modules()[1], "trial_in_place", side_effect=trial):
            reply = self.run_again()
        self.assertEqual((len(reply["fixes"]), len(seen)), (1, 2))

    def test_a_refusal_after_another_commit_asks_the_next_question(self):
        _, packet = self.start()
        self.patch_answer(packet)
        self.update_baseline("docs/other.md", "another agent")
        seen = []

        def trial(*args, **options):
            seen.append(1)
            if len(seen) == 1:
                self.update_baseline("docs/other.md", "another commit")
                raise ValueError("Git HEAD changed during verification")
            raise ValueError("a named test does not pass after the change")

        with mock.patch.object(dreamon_effect._modules()[1], "trial_in_place", side_effect=trial):
            reply = self.run_again()
        self.assertEqual((len(seen), reply["stops"]), (2, {"correction_refused": 2, "assistance_pending": 1}))
        question, = [new["question"] for run in reply["iterations"] for new in run.get("pending_assignments", ())]
        self.assertIn("a named test does not pass after the change", question)


for _name in dir(effects.Grants):
    if _name.startswith("test_"):
        setattr(RunPermission, _name, None)

if __name__ == "__main__":
    unittest.main()
