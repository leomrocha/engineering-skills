"""DreamOn consolidate groups the findings of one cause as one bug and leaves knowledge base content to the owner."""
from contextlib import closing
import json

try:
    from .test_dreamon_loop import LoopTest as _LoopTest
except ImportError:
    from test_dreamon_loop import LoopTest as _LoopTest

from harness import dreamon_evidence, dreamon_run as runner


class BugTest(_LoopTest):
    def positions(self):
        with closing(runner.database(self.store, False)) as db:
            return {json.loads(body)["item"]: position for position, body in db.execute("SELECT position,body FROM work")}


class CorrectionEntry(BugTest):
    def test_the_entry_of_a_correction_holds_the_complete_cause(self):
        cause = "The limit check of the torque leaves out the limit itself. " * 5 + "Evidence: harness/torque.py line 4."
        with runner.dreamon.open_log(self.store) as (book, log):
            ref = log.append(dict(kind="failure", author="agent", case="limit", text=cause), book.tokenizer(log.state["reader"]))["ref"]
        for short, shown in ((cause[:160], cause), ("another cause", "another cause"), (None, "not stated")):
            errors = []
            runner.log_correction(self.store, dict(id=ref, refs=[ref], cause=short), "a" * 64, "correction", "Proof: one test", errors)
            with runner.dreamon.open_log(self.store) as (_, log):
                entry = [record for _, record in log.after(None)][-1]
            self.assertEqual((errors, entry["case"], entry["text"]), (
                [], "limit", f"Finding {ref}. Cause: {shown}. Method: not stated. Proof: one test"))

    def test_an_entry_that_ends_a_case_also_ends_its_row_of_the_loop_file(self):
        with runner.dreamon.open_log(self.store) as (book, log):
            def append(**row):
                return log.append(dict(author="agent", component="harness/torque.py", **row), book.tokenizer(log.state["reader"]))["ref"]

            refs = [append(kind="failure", case=case, outcome="not fixed", text=f"The {case} limit is wrong.") for case in ("low", "high")]
        folder = self.root / runner.dreamon.loop_folder(self.store, "engine")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "findings.jsonl").write_text("".join(json.dumps(dict(
            item=case, kb=None, check="log.issue", status="not fixed", refs=[ref], text="[high] A limit is wrong.")) + "\n"
            for case, ref in zip(("low", "high"), refs)))
        self.assertEqual(self.command_rows(), {"low", "high"})
        with runner.dreamon.open_log(self.store) as (book, log):
            append(kind="correction", case="low", outcome="obsolete", text="A commit deleted this limit.")
        self.assertEqual(self.command_rows(), {"high"})

    def command_rows(self):
        runner.capture.logbook().compact(runner.dreamon.log_folder(self.store))
        errors, ended = [], set()
        common = runner.groups(self.store, self.store.snapshot(), errors, ended)
        return {row["item"] for row in runner.sources(self.store, "engine", self.store.snapshot(), common, errors, ended=ended) if "item" in row}


class Content(BugTest):
    def content(self, *names):
        self.write("kb/pumps/kb.json", dict(id="pumps"))
        for name in names:
            self.supply(name, component="kb/pumps", cause="ontology.class_without_superclass: " + name,
                        defects=[dict(case="loop-finding-pumps-1-" + name, state="not fixed")])

    def test_a_run_examines_no_finding_about_the_data_inside_a_knowledge_base(self):
        self.content("term a", "term b")
        self.supply("code fault", component="kb/ontology.py")
        seen = self.count_proposals()
        reply = self.call("run")
        self.assertEqual((reply["examined"], reply["total"], seen), (1, 1, ["code fault"]))
        status = self.call("status")
        self.assertEqual(status["documented"], [dict(kind="content", component="kb/pumps", count=2)])
        self.assertIn("2 findings about knowledge base content wait for the owner's analysis", status["text"])
        self.assertEqual({row["item"] for row in self.call("review", "--documented")["documented"]}, {"term a", "term b"})

    def test_the_documented_findings_of_one_check_are_one_cause_with_each_finding_readable(self):
        self.content("term-1", "term-2", "term-3")
        self.write("kb/valves/kb.json", dict(id="valves"))
        self.supply("term-9", component="kb/valves", cause="ontology.class_without_superclass: term-9",
                    defects=[dict(case="loop-finding-valves-1-9", state="not fixed")])
        for name in ("pitfalls.P04", "pitfalls.P11"):
            row = dict(area="engine", id=name, component="kb/pumps", documented="content", cause=f"{name}: kb:pump-2 Source loop-finding-pumps-2, x")
            self.assertEqual(dreamon_evidence.group_text(row), name + ": #")
        sentence = dict(cause="limit.py: the check drops 1 unit")
        self.assertEqual(dreamon_evidence.group_text(sentence), sentence["cause"])
        self.call("run")
        reply = self.call("review", "--documented")
        self.assertEqual([(cause["component"], cause["count"]) for cause in reply["causes"]], [("kb/pumps", 3), ("kb/valves", 1)])
        items = {row["id"]: row["item"] for row in reply["documented"]}
        self.assertEqual({items[ident] for ident in reply["causes"][0]["findings"]}, {"term-1", "term-2", "term-3"})
        self.assertIn("ontology.class_without_superclass", reply["causes"][0]["cause"])
        status = self.call("status")
        self.assertEqual(status["documented_causes"], 2)
        self.assertIn("The 4 findings about knowledge base content have 2 causes", status["text"])

    def test_an_examined_content_finding_leaves_the_queue_with_its_assignment(self):
        from unittest import mock
        self.content("term a")
        with mock.patch.object(dreamon_evidence, "documented_kind", return_value=None):
            self.assertEqual(self.call("run")["helpers_started"], 1)
        reply = self.call("run")
        self.assertEqual((reply["examined"], reply["helpers_open"], reply["helpers_waiting"]), (0, 0, 0))
        self.assertEqual(self.positions(), {"term a": runner.DOCUMENTED})
        kept, = self.call("review", "--documented")["documented"]
        self.assertIn("proposal", kept)

    def test_a_bug_in_the_code_of_a_knowledge_base_stays_in_the_queue(self):
        self.content()
        self.supply("import", component="kb/pumps", cause="the import drops the unit", defects=[dict(case="review-1")])
        self.supply("loop", component="harness", defects=[dict(case="loop-finding-engine-1")])
        self.assertEqual(self.call("run")["examined"], 2)

    def test_a_sentence_without_a_bug_is_a_note(self):
        self.supply("one", component="workflow report", cause="Did not run: the complete suite, a live client, Linux.")
        self.supply("two", component="workflow report", cause="Live client, Linux and the complete test suite: not run")
        self.supply("three", component="workflow report", cause="docs/harness.md: false for a path below /opt. The rest did not run")
        for number, text in enumerate(("The independent check with the held-out cases did not run in this stage.",
                                       "Owner question: is a switch wanted? None exists.", "Not verified again: the 475 marks, and the times")):
            self.supply(f"note {number}", component="workflow report", cause=text)
        for number, text in enumerate(("The worker did not run after the restart.", "The test did not run: the import of limit.py fails",
                                       "The case did not run. The report states PASS", "A test that did not run gives the state PASS")):
            self.supply(f"bug {number}", component="workflow report", cause=text)
        self.assertEqual(self.call("run")["examined"], 5)
        self.assertEqual(self.call("status")["documented"], [dict(kind="note", component="workflow report", count=5)])


class Grouping(BugTest):
    def test_one_cause_is_one_bug_with_each_occurrence(self):
        self.supply("a", "b", "c", cause="The limit has no unit", component="limit.py")
        self.supply("other", cause="The report has no date", component="limit.py")
        reply = self.call("run")
        self.assertEqual((reply["examined"], reply["total"], reply["helpers_started"]), (2, 2, 2))
        bug = next(row for row in self.rows().values() if row["item"] != "other")
        self.assertEqual(len(bug["occurrence_ids"]), 2)
        self.assertEqual(self.call("status")["occurrences"], 2)
        # A new occurrence joins its bug, and the command for one occurrence works on its bug.
        self.supply("d", cause="The limit has no unit", component="limit.py")
        self.assertEqual(self.call("run")["examined"], 0)
        bug = next(row for row in self.rows().values() if row["item"] != "other")
        self.assertEqual(len(bug["occurrence_ids"]), 3)
        self.call("run", "--finding", bug["occurrence_ids"][0])
        self.assertEqual(self.call("status")["assignments"], dict(waiting=0, open=2, answered=0, off=0))

    def test_another_number_or_an_unknown_cause_is_another_bug(self):
        self.supply("a", cause="The table loses row 12", component="load.py")
        self.supply("b", cause="The table loses row 13", component="load.py")
        self.supply("c", "d", cause="The mcp observer for get reports FAILED. Evidence event: ab12", component="get")
        self.supply("e", cause="The tool observer for get reports FAILED. Outcome code: KeyError. Evidence event: 0123456789abcdef.",
                    component="get")
        self.supply("f", cause="The tool observer for get reports FAILED. Outcome code: KeyError. Evidence event: fedcba9876543210.",
                    component="get")
        self.assertEqual(self.call("run")["examined"], 5)

    def test_a_closure_after_an_error_without_its_text_opens_again(self):
        self.supply("a", "b", cause="One cause")
        self.supply("kept", cause="Another cause")
        self.call("run", "--helpers", "0")
        with closing(runner.database(self.store, True)) as db, db:
            db.execute("UPDATE work SET position=4, body=json_set(body,'$.closure',json('{\"before\":\"error\"}'))")
            db.execute("UPDATE work SET body=json_set(body,'$.closure.before_error','KeyError: 1') WHERE json_extract(body,'$.item')='kept'")
        self.call("consolidate")
        self.assertEqual([len(row["occurrence_ids"]) for row in self.rows().values()], [1])
        self.assertEqual(self.positions()["kept"], 4)

    def test_a_text_that_starts_with_a_file_name_names_no_check(self):
        texts = ("limit.py: timeout", "limit.py: deadlock", "limit.py: [high] the lock is lost", "limit.py: [high] a secret leaks",
                 "limit.py: error4", "limit.py: error5")
        for number, text in enumerate(texts):
            self.supply(f"finding {number}", component="pump/limit.py", cause=text)
            self.assertEqual(dreamon_evidence.group_text(dict(component="pump/limit.py", cause=text)), text)
        self.assertEqual(self.call("run", "--helpers", "0")["examined"], len(texts))
        self.assertEqual(self.call("status")["occurrences"], 0)
        # The item of a check of knowledge base content is one word or the start of a JSON value.
        for item, cause in (('["a b", 1', "pitfalls.P04: #"), ("[high] a b", "pitfalls.P04: [high] a b")):
            self.assertEqual(dreamon_evidence.group_text(dict(documented="content", cause="pitfalls.P04: " + item)), cause)

    def test_the_bug_survives_the_loss_of_its_first_finding(self):
        self.supply("a", "b", cause="One cause")
        self.call("run", "--helpers", "0")
        first, = self.rows()
        left, = {"a", "b"} - {first}
        self.path.write_text("")
        self.supply(left, cause="One cause")
        self.assertEqual(self.call("run")["examined"], 1)


if __name__ == "__main__":
    import unittest
    unittest.main()
