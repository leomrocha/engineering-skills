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


class DeletedCode(BugTest):
    CODE = "def read_limit():\n    return 60\n\n\ndef save_limit(value):\n    return value\n"

    def setUp(self):
        super().setUp()
        self.write("pump/reader.py", self.CODE)
        self.repository()

    def commit(self, text):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", text)
        return self.git("rev-parse", "HEAD")

    def groups(self):
        """Return the item and the deleted names of each finding that waits in its own group."""
        self.call("run", "--helpers", "0")
        return {row["item"]: row.get("deleted") for row in self.call("review", "--documented")["documented"]}

    def test_a_finding_of_a_deleted_file_waits_in_its_own_group(self):
        self.supply("file", component="pump/reader.py", cause="The limit has no unit")
        self.supply("function", component="pump/limit.py (old_limit, limit)", cause="The old limit is wrong")
        self.supply("other", component="pump/limit.py (limit)", cause="The limit itself is absent")
        self.supply("never", component="pump/unknown.py", cause="No commit deleted this file")
        self.supply("data", component="pump/reader.json", cause="A name with another ending is another file")
        self.write("pump/limit.py", "def old_limit():\n    return 50\n\n\ndef limit(torque):\n    return torque > 60\n")
        self.commit("second")
        self.assertEqual(self.groups(), {})
        (self.root / "pump/reader.py").unlink()
        self.write("pump/limit.py", "def limit(torque):\n    return torque > 60\n")
        # A deletion without a commit moves no finding.
        self.assertEqual(self.groups(), {})
        commit = self.commit("delete the reader")
        self.assertEqual(self.groups(), dict(file={"pump/reader.py": commit}, function={"old_limit": commit}))
        self.assertEqual(self.rows().keys(), {"other", "never", "data"})
        status = self.call("status")
        self.assertIn(dict(kind="code deleted", component="pump/reader.py", count=1), status["documented"])
        self.assertIn("2 findings name code that a commit deleted. No run takes them.", status["text"])
        self.assertEqual(self.positions()["file"], runner.DOCUMENTED)

    def test_a_moved_function_keeps_its_finding_in_the_queue(self):
        self.supply("named", component="pump/reader.py (read_limit)", cause="The limit has no unit")
        self.supply("in the text", component="pump/reader.py", cause="read_limit gives no unit")
        (self.root / "pump/reader.py").unlink()
        self.write("pump/values.py", "import json\n\nLIMITS = json.loads('[60, 70]')\n\n\ndef read_limit():\n    return LIMITS[0]\n")
        self.commit("move one function")
        self.assertEqual(self.groups(), {})
        # A test with a stub of the same name holds no code of the finding.
        (self.root / "pump/values.py").unlink()
        self.write("tests/test_values.py", "def read_limit():\n    return 0\n")
        self.commit("delete the function")
        self.assertEqual(self.groups().keys(), {"named", "in the text"})

    def test_a_moved_file_keeps_its_finding_in_the_queue(self):
        self.supply("file", component="pump/reader.py", cause="The limit has no unit")
        self.git("mv", "pump/reader.py", "pump/limits.py")
        self.commit("move the file")
        self.assertEqual(self.groups(), {})

    def test_a_restored_file_brings_its_finding_back(self):
        self.supply("file", component="pump/reader.py", cause="The limit has no unit")
        (self.root / "pump/reader.py").unlink()
        self.commit("delete the reader")
        self.assertEqual((self.groups().keys(), self.rows().keys()), ({"file"}, set()))
        self.write("pump/reader.py", self.CODE)
        self.commit("restore the reader")
        self.assertEqual((self.groups(), self.rows().keys()), ({}, {"file"}))


class WorkGroups(BugTest):
    def setUp(self):
        super().setUp()
        self.write("scripts/pump_tool.py", "def main():\n    return 0\n")
        self.write("pump/reader.py", "def read_limit():\n    return 60\n")
        self.write("pump/bench.py", "def pump_tool():\n    return 0\n")
        self.write("pump/writer.py", "def save(value):\n    return value\n")
        self.repository()

    def groups(self, *rows, among=None):
        rows = [dict(id=str(number), **row) for number, row in enumerate(rows)]
        return [(reason, name, "".join(row["id"] for row in members))
                for reason, name, members in dreamon_evidence.LocalSearch(self.store).work_groups(rows, among)]

    def test_findings_of_one_file_stand_together_with_their_reason(self):
        case = "workflow-wf_1234abcd-e10-66337822f9b"
        self.assertEqual(self.groups(
            dict(component="pump/writer.py", cause="The value has no unit"), dict(component="agent reply", cause="The reader is slow", defects=[dict(case=case + "1")]),
            dict(component="notes", cause="writer.py drops a value"), dict(component="workflow report", cause="The bench is absent", defects=[dict(case=case + "2")]),
            dict(component="pump/reader.py", cause="`read_limit` gives no unit"), dict(component="agent reply", cause="A label is wrong"),
            dict(component="pump/writer.py, pump/reader.py", cause="read_limit() fails for the writer")),
            [("same file", "pump/writer.py", "02"), ("same report", "workflow-wf_1234abcd-e10", "13"),
             ("same function", "pump/reader.py:read_limit", "46"), ("alone", None, "5")])

    def test_a_program_name_is_no_function(self):
        # The column `flow_rate` and the program `pump_tool` are no functions of the file that the finding names.
        rows = [dict(component=f"area {number}", cause=f"`{name}` in pump/reader.py is wrong") for number, name in enumerate(("pump_tool", "flow_rate"))]
        self.assertEqual(self.groups(*rows), [("same file", "pump/reader.py", "01")])

    def test_a_file_with_many_findings_joins_none_of_them(self):
        rows = [dict(component="pump/reader.py", cause=f"cause {number}") for number in range(2)]
        many = [dict(component="pump/reader.py")] * (dreamon_evidence.FILE_FINDINGS + 1)
        self.assertEqual(self.groups(*rows, among=many), [("alone", "pump/reader.py", "0"), ("alone", "pump/reader.py", "1")])


class SameBug(BugTest):
    ONE = "reader.py drops the last line of a short file without a line end"
    TWO = "The last line of a short file without a line end: reader.py drops it"

    def setUp(self):
        super().setUp()
        self.write("pump/reader.py", "def read_limit():\n    return 60\n")
        self.repository()

    def report(self, *texts):
        """Write each text as a finding of its own into the project log, and return the references."""
        with runner.dreamon.open_log(self.store) as (book, log):
            return [log.append(dict(kind="failure", author="agent", component="pump/reader.py", outcome="not fixed",
                                    case=f"case-{number}", text=text), book.tokenizer(log.state["reader"]))["ref"] for number, text in enumerate(texts)]

    def queue(self):
        self.call("consolidate")
        return {row["id"]: row for row in self.call("review")["pending"]}

    def test_new_same_cause_report_retries_only_the_affected_review(self):
        from unittest import mock
        from harness import dreamon_assistance as assistance

        one, = self.report(self.ONE)
        common = dict(component="pump/reader.py", cause=self.ONE)
        self.call("off", "agents")
        self.supply("first", refs=[one], **common)
        self.assertEqual(self.call("run", "--fixes", "0")["examined"], 1)
        first = self.rows()["first"]
        self.assertEqual(first["proposal"]["action"], "NO_ACTION")

        two, other = self.report(self.TWO, "reader.py opens the table twice")
        self.supply("second", refs=[two], **common)
        self.supply("independent", refs=[other], component="pump/reader.py", cause="The table opens twice")
        investigate = assistance.investigate

        def fail_first(store, row, **options):
            if row["item"] == "first":
                raise OSError("the linked report is unavailable")
            return investigate(store, row, **options)

        with mock.patch.object(assistance, "investigate", side_effect=fail_first):
            failed = self.call("run", "--fixes", "0")
        self.assertIn("the linked report is unavailable", failed["missing"])
        self.assertEqual(self.rows()["independent"]["proposal"]["action"], "NO_ACTION")
        held = self.rows()["first"]
        self.assertEqual(held["proposal"], first["proposal"])
        self.assertEqual(held["same_bug"], [two])

        read_records = dreamon_evidence.LocalSearch.records

        def partial(search, row):
            return {ref: record for ref, record in read_records(search, row).items() if ref != two}

        with mock.patch.object(dreamon_evidence.LocalSearch, "records", partial):
            self.assertEqual(self.call("run", "--fixes", "0")["examined"], 1)
        incomplete = self.rows()["first"]
        log_check = next(check for check in incomplete["investigation"]["local_search"]["searches"]
                         if check["search"] == "project log")
        self.assertEqual(log_check["unreadable"], [two])
        self.assertEqual(incomplete["reviewed_report_refs"], [one])

        retried = self.call("run", "--fixes", "0")
        self.assertEqual(retried["examined"], 1)
        final = self.rows()["first"]
        self.assertEqual(final["revision"], first["revision"])
        self.assertEqual(final["proposal"]["action"], "NO_ACTION")
        project_log = next(check for check in final["investigation"]["local_search"]["searches"]
                           if check["search"] == "project log")
        self.assertEqual(project_log["query"]["records"], [one, two])
        self.assertEqual(project_log["unreadable"], [])
        self.assertEqual(self.call("run", "--fixes", "0")["examined"], 0)

    def test_new_report_reopens_a_saved_justified_no_action_once(self):
        one, = self.report(self.ONE)
        common = dict(component="pump/reader.py", cause=self.ONE, valid_exception=True,
                      investigation=dict(reasoning="The end-of-line rule does not apply to this input."))
        self.call("off", "agents")
        self.supply("first", refs=[one], **common)
        self.assertEqual(self.call("run", "--fixes", "0")["stops"], {"justified_no_action": 1})
        with closing(runner.database(self.store, True)) as db, db:
            db.execute("UPDATE work SET body=json_remove(body,'$.reviewed_report_refs')")
            first, = db.execute("SELECT id,revision FROM work").fetchall()
        self.assertEqual(self.call("run", "--fixes", "0")["examined"], 0)

        two, = self.report(self.TWO)
        self.supply("second", refs=[two], **common)
        self.supply("repeat", refs=[two], **common)
        reviewed = self.call("run", "--fixes", "0")
        self.assertEqual((reviewed["examined"], reviewed["stops"]), (1, {"justified_no_action": 1}))
        with closing(runner.database(self.store, False)) as db:
            values = db.execute("SELECT position,body FROM work WHERE id=? AND revision=?", first).fetchone()
        self.assertEqual(values[0], 4)
        primary = json.loads(values[1])
        self.assertEqual(primary["same_bug"], [two])
        self.assertEqual(primary["reviewed_report_refs"], [one, two])
        self.assertEqual(self.call("run", "--fixes", "0")["examined"], 0)

    def test_two_reports_of_one_bug_in_other_words_are_one_bug_with_both_references(self):
        one, two, other = self.report(self.ONE, self.TWO, "reader.py opens the table a second time for each label")
        rows = self.queue()
        self.assertEqual({ident: (row.get("occurrence_ids"), row.get("same_bug")) for ident, row in rows.items()},
                         {one: ([two], [two]), other: (None, None)})
        # Equal inputs change nothing, and the assignment gives the helper both reports.
        self.assertEqual(self.queue(), rows)
        result = self.call("run", "--finding", two)
        self.assertEqual((result["selection"]["finding"], result["selection"]["representative"]), (two, one))
        packets = [packet for run in result["iterations"] for packet in run["pending_assignments"]]
        self.assertEqual([packet["finding_id"] for packet in packets], [one])
        read = self.call("review", "--assignment", packets[0]["assignment"])
        self.assertEqual(read["context"]["same_bug"], [two])
        self.assertEqual({entry["locator"] for entry in read["packet"]["material"]["records"]}, {"log:" + one, "log:" + two})

    def test_helper_links_two_current_findings_with_one_sourced_cause(self):
        from harness import dreamon_assistance as assistance

        source = "pump/reader.py"
        self.supply("first", component=source, cause="An empty input produces an output row")
        self.supply("second", component=source, cause="The job archives a phantom result")
        self.supply("other", component=source, cause="A timestamp loses its time zone")
        self.call("consolidate")
        rows = self.rows()
        self.assertEqual(len(rows), 3)
        reply = self.call("run", "--fixes", "0", "--finding", rows["first"]["id"])
        packet, = [packet for run in reply["iterations"] for packet in run["pending_assignments"]]
        selected = self.call("review", "--assignment", packet["assignment"])
        self.assertIn("same_cause_as", selected["packet"]["answer_format"]["fields"])
        second = rows["second"]
        field = dict(value=dict(finding_id=second["id"], revision=second["revision"]),
                     source=source + ":2", quote="    return 60")
        answer = dict(selected["return_fields"], outcome="partial", text="Both failures use the constant result.",
                      fields=dict(same_cause_as=field))
        result = assistance.receive(self.store, answer)
        self.assertIn(dict(field="same_cause_as", source=field["source"]), result["fields"]["accepted"])
        self.call("consolidate")
        rows = self.rows()
        self.assertEqual(set(rows), {"first", "other"})
        self.assertIn(second["id"], rows["first"]["occurrence_ids"])
        self.assertEqual(len(self.positions()), 3)

        lines = self.path.read_text().splitlines()
        changed = dict(json.loads(lines[1]), cause="A new revision archives the output under another name")
        lines[1] = json.dumps(changed)
        self.path.write_text("\n".join(lines) + "\n")
        self.call("consolidate")
        self.assertEqual(set(self.rows()), {"first", "second", "other"})

    def test_a_report_whose_partner_is_gone_is_a_bug_of_its_own(self):
        self.supply("one", cause=self.ONE, component="pump/reader.py")
        self.supply("other", cause="reader.py opens the table a second time for each label", component="pump/reader.py")
        self.supply("two", cause=self.TWO, component="pump/reader.py")
        self.call("consolidate")
        self.assertEqual(sorted(self.positions().values()), [1, 1, runner.OCCURRENCE])
        group, = self.call("list", "groups")["groups"]
        one = self.rows()["one"]["id"]
        lines = self.path.read_text().splitlines(True)
        self.path.write_text("".join(lines[1:]))
        self.call("consolidate")
        rows = self.rows()
        self.assertEqual({item: row.get("same_bug") for item, row in rows.items()}, dict(one=None, two=None, other=None))
        self.assertEqual(rows["one"]["id"], one)
        self.assertTrue(rows["one"]["source_unavailable"])
        self.assertEqual({item for item, row in rows.items() if not row.get("source_unavailable")}, {"two", "other"})
        tasks = {task["finding"]: task["missing"] for task in self.call("list", "tasks")["tasks"]}
        self.assertEqual(tasks, {one: ["current source report"], rows["two"]["id"]: [], rows["other"]["id"]: []})
        unavailable, = self.call("list", "groups")["groups"]
        self.assertEqual(unavailable["membership_revision"], group["membership_revision"])
        self.assertIsNone(unavailable["current"])
        self.path.write_text("".join(lines))
        self.call("consolidate")
        restored = self.rows()
        self.assertEqual(set(restored), {"one", "other"})
        self.assertFalse(restored["one"].get("source_unavailable"))
        self.assertEqual(restored["one"]["occurrence_ids"], [rows["two"]["id"]])
        self.assertEqual(self.call("list", "groups")["groups"], [group])

    def test_two_bugs_of_one_commit_stay_two_bugs(self):
        reports = self.report(
            "Commit 8ea55831: git commit -C copies the line README.md MODIFIED: HUMAN to a commit that does not change README.md. "
            "The search for MODIFIED: HUMAN finds this wrong commit in reader.py.",
            "Commit 8ea55831: after git commit -- FILE by an agent, the left-out HUMAN change stays in the index. A later plain git "
            "commit of a person holds this agent text with the line MODIFIED: HUMAN in reader.py.",
            "reader.py opens the table a second time for each label")
        self.assertEqual(sorted(self.queue()), sorted(reports))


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
