"""The start of a DreamOn run permits its corrections. DreamOn proves each one with its own test run."""
import json
import time
import unittest
from unittest import mock

from harness import dreamon_assistance as assistance, dreamon_effect, dreamon_run as runner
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
            binding, outcome="answer", source="harness/torque.py", text=changes.pop("method", "Include the boundary"),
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

    def test_an_older_failure_gives_a_warning_and_the_patch_goes_on(self):
        self.update_baseline("tests/test_torque.py", engine_fixture.TESTS + engine_fixture.NEW_TEST + effects.METHODS + self.OLD)
        _, packet = self.start()
        self.patch_answer(packet)
        fix, = self.run_again()["fixes"]
        self.assertEqual(self.git("show", "HEAD:harness/torque.py"), engine_fixture.FIXED.rstrip())
        warning, = fix["warnings"]
        self.assertEqual((warning["test"], warning["without_patch"], warning["with_patch"]), (
            "test_torque.TorqueTest.test_old", "AssertionError: the old fault False", "AssertionError: the old fault True"))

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
        import os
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

    def earlier_answer(self, packet, commit, test):
        binding = {key: packet[key] for key in ("assignment_version", "assignment", "revision", "receipt")}
        return assistance.receive(self.store, dict(binding, outcome="answer", source="harness/torque.py",
                                                   text="The present code holds the correction",
                                                   already_corrected=dict(commit=commit, test=test)))

    def test_an_earlier_correction_with_a_passing_test_closes_the_finding(self):
        (self.root / "harness/torque.py").write_text(engine_fixture.FIXED)
        self.git("commit", "-qam", "Include the limit")
        corrected = self.git("rev-parse", "HEAD")
        self.update_baseline("docs/other.md", "later work")
        _, packet = self.start()
        self.assertIn("already_corrected", packet["question"])
        self.earlier_answer(packet, corrected, effects.CHECKS["failure"])
        reply = self.run_again()
        self.assertEqual((reply["stops"], reply["fixes"]), ({"already_corrected": 1}, []))
        self.assertFalse([run for run in reply["iterations"] if run.get("pending_assignments")])
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)
        self.assertFalse([path.name for path in (self.root / "tmp").iterdir() if path.name.startswith(packet["assignment"])])
        self.assertEqual(self.run_again()["examined"], 0)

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

    def test_a_refusal_names_the_other_tests_that_fail_after_the_patch(self):
        _, packet = self.start()
        wrong = engine_fixture.CODE.replace(engine_fixture.CODE.splitlines()[-1], "    return True")
        self.patch_answer(packet, text=engine_fixture.diff("harness/torque.py", engine_fixture.CODE, wrong))
        reply = self.run_again()
        self.assertEqual(reply["fixes"], [])
        again, = [new for run in reply["iterations"] for new in run.get("pending_assignments", ())]
        self.assertIn(effects.CHECKS["unaffected"].rpartition(".")[2], again["question"])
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

    def test_another_commit_during_the_work_starts_the_check_again(self):
        _, packet = self.start()
        self.patch_answer(packet)
        self.update_baseline("docs/other.md", "another agent")
        original, seen = dreamon_effect._modules()[1].replay, []

        def replay(*args, **options):
            seen.append(1)
            if len(seen) == 1:
                self.update_baseline("docs/other.md", "another commit")
            return original(*args, **options)

        with mock.patch.object(dreamon_effect._modules()[1], "replay", side_effect=replay):
            reply = self.run_again()
        self.assertEqual((len(reply["fixes"]), len(seen)), (1, 2))


for _name in dir(effects.Grants):
    if _name.startswith("test_"):
        setattr(RunPermission, _name, None)

if __name__ == "__main__":
    unittest.main()
