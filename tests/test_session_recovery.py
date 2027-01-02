"""A new session, a compacted session and another agent receive each cause, counterexample and open task, and no permission."""

from contextlib import closing
import json
import os
from pathlib import Path
import shlex
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from harness import capture, commands, operations, session_start
from harness.state import Store, digest
import test_functional_recall

ROOT = Path(__file__).resolve().parents[1]
SUBJECTS = ("Pump P-7 coupling", "Tariff spreadsheet import", "Humidity sensor H7")
RARE = "the reference value has no date"


class Recovery(test_functional_recall.RecallProject):
    ask = test_functional_recall.RelatedWorkTests.ask

    def setUp(self):
        super().setUp()
        settings = patch.dict(os.environ, XDG_CONFIG_HOME=str(self.root / "config"))
        settings.start()
        self.addCleanup(settings.stop)
        for name in ("ENGINEERING_SKILLS_BINDING", "ENGINEERING_SKILLS_RUNTIME", "CLAUDE_PROJECT_DIR"):
            os.environ.pop(name, None)
        self.state = self.store.empty()

    def add(self, ident, status="FAILED", gap=None, *, name=SUBJECTS[0], clock=10, recheck=None, **fields):
        job = self.job(ident, scope={} if name is None else {"object": name}, status=status, clock=clock,
                       session=fields.pop("session", None))
        if gap is not None:
            job["gap"] = gap
        if recheck:
            job["request"]["recheck"] = dict(reason="again", previous_request_id=recheck)
        self.state["jobs"][ident] = dict(job, **fields)

    def attempts(self, *gaps):
        return [dict(status="FAILED", failure_code="refusal", gap=gap, time=number + 1) for number, gap in enumerate(gaps)]

    def procedure(self, revision, *rows, operation="audit", active=True):
        self.state["stages"][revision] = dict(contract=dict(operation=operation, definition=dict(counterexamples=list(rows))))
        if active:
            self.state["active"][operation] = revision

    def recall(self, *arguments):
        self.write(self.state)
        before = digest(self.journal.read_bytes())
        page = self.cli("recall", *arguments)
        self.assertEqual(digest(self.journal.read_bytes()), before)
        return page

    def context(self, name=SUBJECTS[0], *options):
        return self.recall(f"Audit the {name}.", *options)["context"]


class CauseTests(Recovery):
    def test_each_cause_of_a_repaired_task_stays(self):
        for number, name in enumerate(SUBJECTS):
            self.add(f"t{number}", "VERIFIED", name=name, failed_attempts=self.attempts(f"first {name}", f"second {name}", f"first {name}"))
        for number, name in enumerate(SUBJECTS):
            with self.subTest(name=name):
                item, = self.context(name)["failures"]["items"]
                self.assertEqual([(row["cause"], row["attempts"], row["first"], row["last"]) for row in item["causes"]],
                                 [(f"first {name}", 2, 1, 3), (f"second {name}", 1, 2, 2)])
                self.assertEqual((item["attempts"], item["cause"]), (3, f"first {name}"))

    def test_the_present_failure_and_its_last_attempt_count_one_time(self):
        self.add("same", gap="no unit ", failed_attempts=self.attempts("no unit"))
        self.add("later", "BLOCKED", "no date", failed_attempts=self.attempts("no unit"))
        self.add("old", gap="no unit")
        self.add("cancelled", "CANCELLED", failed_attempts=self.attempts("no unit"))
        self.add("withdrawn", "CANCELLED")
        items = {row["task"]: row for row in self.context()["failures"]["items"]}
        self.assertEqual({ident: row["attempts"] for ident, row in items.items()},
                         dict(same=1, later=2, old=1, cancelled=1, withdrawn=0))
        self.assertEqual([row["cause"] for row in items["later"]["causes"]], ["no unit", "no date"])
        self.assertEqual(items["cancelled"]["cause"], "no unit")

    def test_runs_attempts_and_retries(self):
        self.add("a", gap=" no unit ")
        self.add("b", gap="no unit", recheck="a")
        self.add("c", gap="no unit", recheck="b", input_digest="other")
        self.add("same-input", gap="no unit")
        self.add("lost", gap="no unit", recheck="absent")
        self.add("x", gap="a loop", recheck="y", clock=1)
        self.add("y", gap="a loop", recheck="x", clock=2)
        self.add("rare", gap=RARE, clock=50)
        groups = self.context()["failures"]["groups"]
        self.assertEqual([(row["cause"], row["runs"], row["attempts"], row["retries"], row["inputs"]) for row in groups["items"]],
                         [("a loop", 1, 2, 1, 1), (RARE, 1, 1, 0, 1), ("no unit", 3, 5, 2, 2)])
        self.assertEqual(groups["total"], 3)
        self.assertEqual(groups["items"][2]["statuses"], {"FAILED": 5})
        limited = self.context(SUBJECTS[0], "--limit", "1")["failures"]
        self.assertEqual((limited["groups"]["total"], len(limited["groups"]["items"])), (3, 1))
        self.assertIn("--limit all", limited["groups"]["more"])

    def test_an_unreadable_cause_leaves_the_other_causes(self):
        self.add("private", "VERIFIED", failed_attempts=self.attempts("cannot read /Users/somebody/model", RARE))
        self.add("absent", "VERIFIED", failed_attempts=[dict(status="FAILED"), "broken", *self.attempts(RARE)])
        self.add("broken", "VERIFIED", failed_attempts="broken")
        page = self.recall(f"Audit the {SUBJECTS[0]}.")
        gaps = {row["task"]: row for row in page["context"]["gaps"] if row["field"] == "failures.cause"}
        self.assertEqual(sorted(gaps), ["absent", "private"])
        self.assertEqual(gaps["private"]["search"], "eng_sk status private")
        self.assertIn("1 of 2 attempts", gaps["private"]["reason"])
        self.assertEqual({row["cause"]: row["runs"] for row in page["context"]["failures"]["groups"]["items"]}, {None: 2, RARE: 2})
        self.assertNotIn("somebody", json.dumps(page))
        self.assertEqual(page["diagnostics"], ["malformed attempt record of task absent", "malformed attempt record of task broken"])

    def test_a_failure_code_is_no_cause(self):
        for number, code in enumerate(("valueerror", "timeout", "permission-denied")):
            self.add(f"t{number}", "VERIFIED", name=SUBJECTS[number], failed_attempts=[
                dict(status="FAILED", failure_code=code, time=1), *self.attempts(RARE)])
        self.add("no-attempt", failure_code="keyerror", name="Valve V-3 seat")
        self.add("no-code", name="Valve V-4 seat")
        self.add("private-code", failure_code="/home/x", name="Valve V-5 seat")
        for name, ident, code, causes in (
                *((SUBJECTS[number], f"t{number}", code, [None, RARE]) for number, code in enumerate(
                    ("valueerror", "timeout", "permission-denied"))),
                ("Valve V-3 seat", "no-attempt", "keyerror", [None]), ("Valve V-4 seat", "no-code", None, [None]),
                ("Valve V-5 seat", "private-code", None, [None])):
            with self.subTest(name=name):
                context = self.context(name)
                item, = context["failures"]["items"]
                self.assertEqual([row["cause"] for row in item["causes"]], causes)
                self.assertEqual(item["causes"][0]["failure_code"], code)
                group = next(row for row in context["failures"]["groups"]["items"] if row["cause"] is None)
                self.assertEqual(group["failure_codes"], [code] if code else [])
                gap, = [row for row in context["gaps"] if row["field"] == "failures.cause"]
                self.assertEqual((gap["task"], code is None or code in gap["reason"]), (ident, True))
                self.assertNotIn("/home/x", json.dumps(context))

    def test_two_codes_without_a_cause_give_two_rows_of_the_task(self):
        self.add("one", "VERIFIED", failed_attempts=[dict(status="FAILED", failure_code=code) for code in ("a", "b", "a")])
        failures = self.context()["failures"]
        self.assertEqual([(row["failure_code"], row["attempts"]) for row in failures["items"][0]["causes"]], [("a", 2), ("b", 1)])
        self.assertEqual([(row["cause"], row["failure_codes"], row["attempts"]) for row in failures["groups"]["items"]], [(None, ["a", "b"], 3)])
        row = next(row for row in self.ask(f"Audit the {SUBJECTS[0]}.")["recall"] if "runs" in row)
        self.assertEqual((row.get("cause"), row["failure_codes"]), (None, ["a", "b"]))


class DefectiveRecordTests(Recovery):
    """One defective field leaves the other records, and the other fields of its task, in each reply."""

    def read(self, change, status="FAILED", fresh=False):
        """Return the recall with and without a text, the hook reply and the start record beside one defective task.

        `fresh` runs the recall commands in new processes.
        """
        self.state = self.store.empty()
        self.add("good", gap=RARE)
        self.add("bad", status, "the shaft turns", publication=dict(status="PUBLISHED"))
        change(self.state)
        self.write(self.state)
        before = self.journal.read_bytes()
        request = f"Audit the {SUBJECTS[0]}."
        found = [self.cli("recall", request), self.cli("recall")] if fresh else [
            operations.recall_page(self.store, self.store.snapshot(), text) for text in (request, None)]
        found += [self.ask(request),
                 json.loads(session_start.recorded_work(self.project).removeprefix(session_start.RECORDED).split("\n")[0])]
        self.assertEqual(self.journal.read_bytes(), before)
        for reply in found:
            self.assertIn(RARE, json.dumps(reply))
        self.assertGreaterEqual(found[3]["unreadable_records"], 1)
        return found

    def field(self, **fields):
        return lambda state: state["jobs"]["bad"].update(fields)

    def test_a_defective_session_belongs_to_no_session(self):
        for value in (["x"], 5, {"name": "x"}):
            with self.subTest(value=value):
                for reply in self.read(self.field(session=value), fresh=True):
                    self.assertNotIn("the shaft turns", json.dumps(reply))
                    self.assertNotIn('"bad"', json.dumps(reply))
                    self.assertNotIn("other_sessions_next", reply)

    def test_a_defective_field_keeps_the_task_and_is_named(self):
        for key, value, status in (
                ("status", ["FAILED"], "FAILED"), ("status", None, "FAILED"), ("status", {"a": 1}, "FAILED"),
                ("guard", "text", "FAILED"), ("guard", ["x"], "BLOCKED"), ("guard", 5, "VERIFIED"),
                ("claim", "a\0b", "CLAIMED"), ("claim", ["x"], "CLAIMED"), ("claim", 5, "CLAIMED"),
                ("operation", ["audit"], "VERIFIED"), ("evidence", "text", "BLOCKED"), ("publication", "text", "INTERRUPTED"),
                ("open_effects", ["text"], "HANDED_OFF"), ("output_reading", "text", "INTERRUPTED")):
            with self.subTest(key=key, value=value):
                page, every, _, start = self.read(self.field(**{key: value}, runner_process={"pid": 1}), status)
                for reply in (page, every):
                    self.assertIn(f"malformed {key} of task bad", reply["diagnostics"])
                    self.assertIn("bad", {row["task"] for row in reply["references"]})
                self.assertEqual(start["total"], 2)

    def test_a_defective_guard_or_status_gives_no_verified_result(self):
        for key, value in (("guard", "text"), ("status", ["VERIFIED"])):
            with self.subTest(key=key):
                page, *_ = self.read(self.field(**{key: value}), "VERIFIED", fresh=True)
                self.assertNotIn("ELIGIBLE", {row["eligibility"] for row in page["references"]})
                self.assertEqual(page["context"]["earlier_work"]["items"], [])

    def test_a_defective_effect_can_be_open(self):
        for change in (self.field(publication="text"),
                       lambda state: state["attempts"].update(a=dict(request_id="bad", status=["SENT"])),
                       lambda state: state.update(stage_handoffs=dict(a=dict(request_id="bad", status=None)))):
            page, *_ = self.read(change, "INTERRUPTED")
            item, = page["context"]["unfinished"]["items"]
            self.assertEqual((item["task"], item["effect"]["state"]), ("bad", "unknown"))

    def test_a_defective_active_revision_and_defective_rows(self):
        for change, text in ((lambda state: state["active"].update(audit=["m"]), "malformed active revision of the procedure audit"),
                             (lambda state: state["active"].update(audit=5), "malformed active revision of the procedure audit"),
                             (lambda state: state["attempts"].update(a="text"), "malformed record in attempts"),
                             (self.field(failed_attempts=[5]), "malformed attempt record of task bad"),
                             (self.field(completed=float("nan"), request=float("nan")), "malformed task record of task bad")):
            with self.subTest(text=text):
                page, *_ = self.read(change)
                self.assertIn(text, page["diagnostics"])

    def test_recall_names_only_owned_nonprivate_malformed_task_records(self):
        self.add("good", gap=RARE)
        self.add("bad")
        jobs = self.state["jobs"]
        jobs["bad"]["request"] = [1]
        jobs["foreign-task"] = dict(jobs["bad"], session="different-session")
        jobs["private-key-task"] = dict(jobs["bad"])
        jobs["owner-unknown"] = [1]
        self.write(self.state)

        for args in (("recall",), ("recall", f"Audit the {SUBJECTS[0]}.")):
            with self.subTest(args=args):
                reply = self.cli(*args)
                self.assertEqual(reply["diagnostics"], ["malformed task record", "malformed task record of task bad"])
                self.assertIn("good", {row["task"] for row in reply["references"]})
                for hidden in ("foreign-task", "private-key-task", "owner-unknown"):
                    self.assertNotIn(hidden, json.dumps(reply))

    def test_a_defective_task_of_another_session_has_no_name(self):
        page, *_ = self.read(self.field(session="one", guard="text"))
        self.assertEqual(page["diagnostics"], ["malformed guard of a task of another session"])

    def test_the_reference_of_a_defective_task_keeps_its_digest(self):
        page, *_ = self.read(self.field(guard="text"))
        found = {row["reference"]["digest"] for row in page["references"] if row["reference"]["id"] == "bad"}
        self.assertEqual(found, {operations.digest(self.state["jobs"]["bad"])})

    def test_many_defective_records_leave_the_hook_reply(self):
        def change(state):
            for number in range(200):
                state["jobs"][f"bad-{number}"] = dict(state["jobs"]["bad"], request_id=f"bad-{number}", guard="text")
        page, _, hook, _ = self.read(change)
        self.assertGreater(hook["recall_diagnostics_omitted"], 0)
        self.assertEqual(len(hook.get("recall_diagnostics", ())) + hook["recall_diagnostics_omitted"], len(page["diagnostics"]))
        self.assertIn("recall_next", hook)


class CounterexampleTests(Recovery):
    def test_the_active_and_the_used_revision_give_their_counterexamples(self):
        shared = dict(input={"value": -1}, reason="an overlap has no shim")
        self.procedure("old", shared, dict(input={"value": 0}, reason="a closed gap", expected={"shim": 0}), active=False)
        self.procedure("new", shared)
        self.procedure("other", dict(input={}, reason="another operation"), operation="weld")
        self.add("one", revision="old")
        found = self.context()["counterexamples"]
        self.assertEqual([(row["reason"], row["revision"], row["active"], row["expected"], row["authority"]) for row in found["items"]],
                         [("an overlap has no shim", "new", True, False, "NONE"), ("a closed gap", "old", False, True, "NONE")])
        self.assertEqual(shlex.split(found["items"][0]["read"])[:4], ["eng_sk_procedure", "show", "audit", "--revision"])

    def test_an_unreadable_counterexample_keeps_its_neighbours_and_recovers(self):
        self.add("open", "PENDING")
        first = dict(input={"gap": -1}, reason="overlap")
        last = dict(input={"gap": 0}, reason="no allowance")
        for broken in (None, {"reason": "missing input"}, {"input": {}}, "invalid"):
            with self.subTest(broken=broken):
                self.procedure("m", first, broken, last)
                page = self.recall()
                self.assertEqual(page["diagnostics"], ["malformed counterexample record of the procedure audit"])
                self.assertEqual([row["reason"] for row in page["context"]["counterexamples"]["items"]],
                                 ["overlap", "no allowance"])
                start = operations.session_records(self.store, self.store.snapshot())
                self.assertEqual(start["unreadable_records"], 1)
                self.assertEqual([row["reason"] for row in start["counterexamples"]], ["overlap", "no allowance"])
                self.assertEqual([row["task"] for row in start["unfinished"]], ["open"])
        self.procedure("m", first, dict(input={"gap": 8}, reason="beyond travel"), last)
        self.assertEqual(self.recall()["context"]["counterexamples"]["total"], 3)
        self.assertNotIn("unreadable_records", operations.session_records(self.store, self.store.snapshot()))

    def test_a_rejected_result_and_an_old_field_are_counterexamples(self):
        self.add("rejected", "VERIFIED", engineering_verdict="FAIL")
        self.add("old", "VERIFIED", counterexample="the joint has two loads")
        self.add("good", "VERIFIED", engineering_verdict="PASS")
        found = {row["task"]: row for row in self.context()["counterexamples"]["items"]}
        self.assertEqual(sorted(found), ["old", "rejected"])
        self.assertIn("FAIL", found["rejected"]["reason"])
        self.assertEqual({row["origin"] for row in found.values()}, {"task"})

    def test_a_defective_record_leaves_the_other_records(self):
        self.procedure("bad", "text")
        self.procedure("private", dict(input={}, reason="see /tmp/x"), dict(input={}, reason="a dry joint"), operation="weld")
        self.state["stages"]["plain"] = dict(contract=dict(operation="cut"))
        self.state["active"]["cut"] = "plain"
        for operation in ("audit", "weld", "cut", "absent"):
            self.add(operation, gap="no unit", operation=operation)
        page = self.recall(f"Audit the {SUBJECTS[0]}.")
        self.assertEqual([row["reason"] for row in page["context"]["counterexamples"]["items"]], [None, "a dry joint"])
        self.assertIn("counterexamples", [row["field"] for row in page["context"]["gaps"]])
        self.assertEqual(page["diagnostics"], ["malformed counterexample record of the procedure audit"])


class UnfinishedTests(Recovery):
    def found(self):
        context = self.context()
        return {row["task"]: row for row in context["unfinished"]["items"]}, context["gaps"]

    def test_each_open_status_and_no_other(self):
        for status in ("PENDING", "HANDED_OFF", "INTERRUPTED", "QUARANTINED", "CONFLICT", "VERIFIED", "FAILED", "CANCELLED"):
            self.add(status, status)
        self.add("earlier-version", "PROVISIONAL")
        found, _ = self.found()
        self.assertEqual({ident: row["status"] for ident, row in found.items()}, {
            **{status: status for status in ("PENDING", "HANDED_OFF", "INTERRUPTED", "QUARANTINED", "CONFLICT")},
            "earlier-version": "INTERRUPTED"})
        self.assertEqual({row["authority"] for row in found.values()}, {"NONE"})
        self.assertIn("no permission", found["PENDING"]["reason"])

    def test_the_process_of_a_claim(self):
        self.add("runs", "CLAIMED", claim="live", runner_process={"pid": 1})
        self.add("ended", "CLAIMED", claim="gone", runner_process={"pid": 1})
        self.add("unnamed", "CLAIMED")
        self.add("defective", "CLAIMED", runner_process={"pid": 1})
        self.write(self.state)
        with self.store.hold_claims() as take:
            take("live")
            found, _ = self.found()
        self.assertEqual({ident: row["process"] for ident, row in found.items()},
                         dict(runs="RUNNING", ended="ENDED", unnamed="UNKNOWN", defective="UNKNOWN"))

    def test_the_open_effect_and_its_target(self):
        self.add("prepared", "INTERRUPTED", publication=dict(status="PREPARED", target="out/shim.json"))
        self.add("outside", "INTERRUPTED", publication=dict(status="PREPARED", target="../secret-place/shim.json"))
        self.add("handed", "HANDED_OFF", runner="cad")
        self.add("sent", "HANDED_OFF", runner="model")
        self.add("published", "INTERRUPTED", publication=dict(status="PUBLISHED", target="done.json"))
        self.state["stage_handoffs"] = dict(one=dict(request_id="handed", status="HANDED_OFF", target=dict(document_id="bay", revision=1)))
        self.state["attempts"] = dict(two=dict(request_id="sent", status="SENT"))
        found, gaps = self.found()
        self.assertEqual({ident: (row["effect"]["state"], row["effect"]["target"]) for ident, row in found.items()}, dict(
            prepared=("unknown", "out/shim.json"), outside=("unknown", None), handed=("unknown", "bay"), sent=("unknown", "sent.json"),
            published=("none", None)))
        self.assertEqual([row["task"] for row in gaps if row["field"] == "unfinished.effect.target"], ["outside"])
        self.assertFalse((self.project / "out").exists())

    def test_the_recall_starts_and_changes_nothing(self):
        self.add("handed", "INTERRUPTED", session="one")
        self.write(self.state)
        self.assertIsNone(self.cli("--session", "two", "resume", "handed", success=False))
        self.assertIsNone(self.cli("--session", "two", "recover", "handed", success=False))


class PlainRecallTests(Recovery):
    def test_a_recall_without_a_text_gives_each_task(self):
        for number, name in enumerate((*SUBJECTS, None)):
            self.add(f"t{number}", gap=f"cause {number}", name=name, clock=number)
        page = self.recall()
        self.assertEqual((page["status"], page["searched"]["tasks"]), ("FOUND", 4))
        self.assertEqual({row["task"] for row in page["context"]["failures"]["items"]}, {"t0", "t1", "t2", "t3"})
        self.assertEqual((page["context"]["subject"]["state"], page["context"]["goal"]["text"]), ("not_named", None))
        self.assertEqual({row["match"]["reason"] for row in page["references"]}, {"the command names no object; it gives each task"})
        self.assertEqual({row["outcome"] for row in page["sources"] if row["source"] != "tasks"}, {"not_searched"})
        self.assertEqual({row["reason"] for row in page["sources"] if row["source"] != "tasks"}, {"a search needs a text"})
        rows, page = [], self.recall("--limit", "3")
        while True:
            rows += [(row["reference"]["kind"], row["reference"]["id"]) for row in page["references"]]
            if not page["next"]:
                break
            page = self.cli(*shlex.split(page["next"])[1:])
        self.assertEqual((len(rows), len(set(rows))), (page["total"], page["total"]))

    def test_the_command_for_a_session_name_with_a_hyphen(self):
        for name in ("-x", "--limit", "-a b"):
            with self.subTest(name=name):
                self.state = self.store.empty()
                self.add("one", gap="no unit", session=name)
                for text in ([], [f"Audit the {SUBJECTS[0]}."]):
                    row, = self.recall(*text)["other_sessions_next"]
                    found = self.cli(*shlex.split(row["command"])[1:])
                    self.assertEqual([item["task"] for item in found["context"]["failures"]["items"]], ["one"])

    def test_an_empty_journal_and_an_empty_text(self):
        self.assertEqual(self.recall()["status"], "EMPTY")
        blank = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/eng_sk.py"), "recall", "-"], cwd=self.project, input=" ",
                               capture_output=True, text=True)
        self.assertEqual(blank.returncode, 2)
        self.assertIn("supply the text of the request", blank.stderr)
        self.assertIsNone(self.cli("recall", " ", success=False))

    def test_a_rule_with_an_excluded_object_stays_a_possible_rule(self):
        rule = dict(project=self.store.key, domain="engineering", operation="audit", field="limit", purpose="unspecified",
                    conditions={}, exclusions=[{"object": SUBJECTS[0]}], source_priority=["original"], continuation_limit="draft",
                    revision=1, expiry=4102444800, rationale="r", owner="operator")
        operations.record_conflict_decision(self.store, dict(event_id="e", action="rule_approve", rule_id="r", rule=rule))
        row, = self.cli("recall")["required"]
        self.assertEqual(row["eligibility"], "UNKNOWN")
        self.assertIn("object", row["reason"])

    def test_the_command_for_each_other_session(self):
        self.add("one", gap="no unit", session="night shift", clock=5)
        self.add("two", gap="no unit", session="two", clock=9)
        self.add("three", gap="no unit", session="two", clock=1)
        for text in ([], [f"Audit the {SUBJECTS[0]}."]):
            page = self.recall(*text)
            rows = page["other_sessions_next"]
            self.assertEqual([(row["session"], row["count"]) for row in rows], [("two", 2), ("night shift", 1)])
            self.assertNotIn("no unit", json.dumps(page))
            found = self.cli(*shlex.split(rows[1]["command"])[1:])
            self.assertEqual([row["task"] for row in found["context"]["failures"]["items"]], ["one"])
        reply = self.ask(f"Audit the {SUBJECTS[0]}.", host_capabilities={"context_bytes": 8192})
        self.assertEqual([row["session"] for row in reply["other_sessions_next"]], ["two", "night shift"])
        # The command has no place beside the texts of `work` in a short reply. The number of the tasks stays.
        self.assertEqual(self.ask(f"Audit the {SUBJECTS[0]}.")["other_sessions"]["count"], 3)


class HookTests(Recovery):
    def test_a_rare_cause_comes_before_further_runs_of_a_common_cause(self):
        for number, name in enumerate(SUBJECTS):
            with self.subTest(name=name):
                self.state = self.store.empty()
                self.add("rare", gap=RARE, name=name, clock=1)
                for run in range(30):
                    self.add(f"common-{run}", gap="no unit", name=name, clock=10 + run)
                self.write(self.state)
                reply = self.ask(f"Audit the {name}.")
                rows = [(row.get("cause"), row.get("runs"), row.get("attempts")) for row in reply["recall"][:2]]
                self.assertEqual(rows, [("no unit", 30, 30), (RARE, 1, 1)])
                self.assertNotIn("recall_causes_omitted", reply)

    def test_causes_that_do_not_fit_have_a_count_and_a_command(self):
        for number in range(40):
            self.add(f"t{number}", gap=f"原因 {number} " + "é" * 400)
        self.write(self.state)
        reply = self.ask(f"Audit the {SUBJECTS[0]}.")
        shown = sum("runs" in row for row in reply["recall"])
        self.assertEqual(shown + reply["recall_causes_omitted"], 40)
        page = self.cli(*shlex.split(reply["recall_next"])[1:])
        self.assertEqual(page["context"]["failures"]["groups"]["total"], 40)

    def test_two_causes_of_one_task_give_two_rows_and_one_reference(self):
        self.add("one", gap="second", failed_attempts=self.attempts("first", "second"))
        self.write(self.state)
        reply = self.ask(f"Audit the {SUBJECTS[0]}.", host_capabilities={"context_bytes": 8192})
        self.assertEqual([row.get("cause") for row in reply["recall"]][:2], ["second", "first"])
        self.assertEqual((reply["recall_total"], reply["more_references"]), (2, False))

        compact = self.ask(f"Audit the {SUBJECTS[0]}.", host_capabilities={"context_bytes": 4096})
        self.assertEqual(compact["recall_total"], 2)
        if "recall_next" not in compact:
            # A host without a volatile store gets each reference in the reply, so no command is necessary.
            self.assertFalse(compact["more_references"])
            self.assertEqual({row["cause"] for row in compact["recall"] if "runs" in row}, {"first", "second"})
        actual = self.cli(*shlex.split(compact.get("recall_next") or compact["work"]["more"])[1:])
        self.assertEqual({row["cause"] for row in actual["context"]["failures"]["groups"]["items"]}, {"first", "second"})
        self.assertEqual({row["task"] for row in actual["context"]["failures"]["items"]}, {"one"})


    def test_a_counterexample_comes_after_the_causes(self):
        self.procedure("m", dict(input={}, reason="a wet joint"))
        self.add("one", gap="no unit")
        self.write(self.state)
        self.assertEqual(self.ask(f"Audit the {SUBJECTS[0]}.")["counterexamples"], ["a wet joint"])

    def test_the_delegated_part_holds_the_same_records(self):
        self.procedure("m", dict(input={}, reason="a wet joint"))
        self.add("open", "PENDING")
        self.write(self.state)
        found = self.cli("delegate", event=dict(request=f"Audit the {SUBJECTS[0]}.", task=f"Audit the {SUBJECTS[0]}."))["assignment"]
        self.assertEqual([row["reason"] for row in found["counterexamples"]["items"]], ["a wet joint"])
        self.assertEqual([row["task"] for row in found["unfinished"]["items"]], ["open"])


class SessionStartTests(Recovery):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        market = Path(folder.name).resolve() / "market"
        subprocess.run([sys.executable, "-B", str(ROOT / "installers/native/build.py"), "claude", str(market)], cwd=ROOT,
                       check=True, capture_output=True)
        cls.plugin = market / "plugins/engineering-skills"
        cls.router = (ROOT / "skills/engineering-router/SKILL.md").read_text(encoding="utf-8")

    def start(self, source="startup", **env):
        done = subprocess.run([sys.executable, "-B", str(self.plugin / "hooks/session_start.py")], cwd=self.project, text=True,
                              input=json.dumps(dict(hook_event_name="SessionStart", source=source)), capture_output=True, check=True,
                              env=dict(os.environ, CLAUDE_PLUGIN_ROOT=str(self.plugin), **env))
        return json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"]

    def block(self, **env):
        text = self.start(**env)
        self.assertTrue(text.startswith(self.router))
        lead, _, rest = text[len(self.router):].partition(session_start.RECORDED)
        self.assertEqual(lead, "\n")
        record, _, rule = rest.partition("\n")
        self.assertEqual(rule, session_start.NO_PERMISSION)
        return json.loads(record)

    def test_a_project_without_a_task_gives_the_router_only(self):
        self.assertEqual(self.start(), self.router)
        self.assertFalse(self.store.base.exists())

    def test_a_project_with_an_active_log_gives_the_command_of_the_log(self):
        capture.turn_on(self.store)
        lead, _, line = self.start().partition("Project log: ")
        self.assertEqual(lead, self.router + "\n")
        command = line.split("standard input to `")[1].split("`")[0]
        entry = '{"kind":"failure","author":"agent","case":"gate","component":"src/gate.py","text":"tried a tolerance, failed"}'
        done = subprocess.run(command, shell=True, input=entry, text=True, capture_output=True, cwd=self.project)
        self.assertEqual(json.loads(done.stdout)["ref"], "1:1", done.stderr)

    def test_each_event_gives_the_recorded_work(self):
        self.procedure("m", dict(input={}, reason="a wet joint"))
        self.add("rare", gap=RARE)
        self.add("open", "INTERRUPTED", "the process ended", publication=dict(status="PREPARED", target="shim.json"))
        self.add("far", gap="hidden cause", session="one")
        self.write(self.state)
        before = digest(self.journal.read_bytes())
        self.assertEqual(len({self.start(source) for source in ("startup", "resume", "clear", "compact", "fork")}), 1)
        found = self.block()
        self.assertEqual((found["total"], found["next"]), (2, "eng_sk recall"))
        self.assertEqual(found["unfinished"], [dict(task="open", object=SUBJECTS[0], status="INTERRUPTED", effect=dict(state="unknown"),
                                                    target="shim.json", open_task="eng_sk status open")])
        self.assertEqual(len(found["failures"]) + found.get("failures_omitted", 0), 2)
        full = self.cli("recall", "--limit", "all")["context"]
        self.assertEqual({row["cause"] for row in full["failures"]["items"]}, {RARE, "the process ended"})
        self.assertEqual([row["task"] for row in full["unfinished"]["items"]], ["open"])
        self.assertEqual(found["counterexamples"], [dict(operation="audit", reason="a wet joint")])
        self.assertEqual(found["other_sessions_next"][0]["command"], "eng_sk --session one recall")
        self.assertNotIn("hidden cause", json.dumps(found))
        self.assertEqual(digest(self.journal.read_bytes()), before)

    def test_waiting_helper_assignments_have_their_own_last_line(self):
        sentence = ("DreamOn: 2 helper assignments have no answer. "
                    "The command `/eng_sk_dreamon run` starts the helpers.")
        self.write(self.state)
        database = self.project / commands.DREAMON_DATABASE
        database.parent.mkdir(mode=0o700, parents=True)
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("CREATE TABLE work(area TEXT, position INTEGER, body TEXT)")
            rows = [dict(assignment=letter * 32, outcome=outcome) for letter, outcome in
                    (("a", "awaiting_agent"), ("b", "awaiting_agent"), ("c", "answered"))]
            db.execute("INSERT INTO work VALUES('engine', 3, ?)", (json.dumps(dict(assistance=rows)),))
        self.assertEqual(self.start(), self.router + "\n" + sentence)
        self.add("rare", gap=RARE)
        self.write(self.state)
        text = self.start()
        self.assertTrue(text.endswith(session_start.NO_PERMISSION + "\n" + sentence), text[-400:])
        self.assertIn(RARE, text)
        self.state["dreamon"] = dict(agent_assistance=dict(master="off"))
        self.write(self.state)
        self.assertNotIn("DreamOn:", self.start())
        self.state["dreamon"] = {}
        self.write(self.state)
        database.write_text("no database")
        self.assertEqual([row["cause"] for row in self.block()["failures"]], [RARE])

    def test_a_private_object_is_withheld_and_counted(self):
        for number, name in enumerate(("/Users/somebody/model.step", "password=hunter2", "C:\\parts\\a.step")):
            self.add(f"open-{number}", "INTERRUPTED", f"cause {number}", name=name)
        self.add("plain", gap=RARE)
        self.add("code", failure_code="valueerror", name=SUBJECTS[1])
        self.write(self.state)
        found = self.block()
        for text in ("somebody", "hunter2", "parts"):
            self.assertNotIn(text, json.dumps(found))
        self.assertEqual(found["withheld_objects"], 3)
        self.assertTrue(all(row["object"] is None for row in found["unfinished"]))
        self.assertEqual(len(found["unfinished"]) + found.get("unfinished_omitted", 0), 3)
        self.assertEqual(len(found["failures"]) + found.get("failures_omitted", 0), 5)
        full = self.cli("recall", "--limit", "all")["context"]
        self.assertEqual({row["task"] for row in full["unfinished"]["items"]}, {f"open-{n}" for n in range(3)})
        self.assertEqual({row["cause"] for row in full["failures"]["items"]},
                         {"cause 0", "cause 1", "cause 2", RARE, None})
        self.assertEqual([row["failure_codes"] for row in found["failures"] if row["cause"] is None], [["valueerror"]])

    def test_a_long_list_leaves_room_for_a_rare_cause(self):
        for number in range(300):
            self.add(f"open-{number}", "PENDING")
            self.add(f"common-{number}", gap="no unit")
        self.add("rare", gap=RARE + " é" * 300)
        self.write(self.state)
        found = self.block()
        self.assertEqual(found["total"], 601)
        self.assertTrue(found["failures"][0]["cause"].startswith(RARE))
        self.assertEqual(len(found["unfinished"]) + found["unfinished_omitted"], 300)

    def test_an_unreadable_journal_names_the_reason(self):
        self.write(self.state)
        for content in ("{", '{"version": 9}', "[]"):
            with self.subTest(content=content):
                self.journal.write_text(content)
                text = self.start()
                self.assertTrue(text.startswith(self.router + "\n" + session_start.RECORDED + "unavailable: "), text[-200:])
        self.assertIn("unavailable: ", self.start(CLAUDE_PROJECT_DIR=str(self.root / "absent")))

    def test_a_defective_record_leaves_the_other_records(self):
        self.add("rare", gap=RARE)
        self.add("rows", "VERIFIED", failed_attempts=["text"])
        self.add("request", request=[1])
        self.state["jobs"]["text"] = "text"
        self.write(self.state)
        found = self.block()
        self.assertEqual((found["total"], found["unreadable_records"]), (2, 3))
        self.assertEqual([row["cause"] for row in found["failures"]], [RARE])
        page = self.cli("recall")
        self.assertEqual({row["task"] for row in page["context"]["failures"]["items"]}, {"rare"})
        self.assertIn("malformed task record", page["diagnostics"])

    def test_the_harness_switch_stops_the_block_and_not_the_router(self):
        self.add("rare", gap=RARE)
        self.state["preferences"]["harness"] = False
        self.write(self.state)
        self.assertEqual(self.start(), self.router)

    def test_the_project_folder_of_the_client_selects_the_journal(self):
        self.add("rare", gap=RARE)
        self.write(self.state)
        other = self.root / "other"
        other.mkdir()
        self.assertEqual(self.start(CLAUDE_PROJECT_DIR=str(other)), self.router)
        with patch.object(self, "project", other):
            self.assertEqual(self.block(CLAUDE_PROJECT_DIR=str(self.store.project))["total"], 1)


if __name__ == "__main__":
    unittest.main()
