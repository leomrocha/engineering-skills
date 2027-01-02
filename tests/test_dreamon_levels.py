"""DreamOn takes the most important bug first and reads the bug log of the project."""
import json
import time

try:
    from .test_dreamon_loop import LoopTest as _LoopTest
except ImportError:
    from test_dreamon_loop import LoopTest as _LoopTest

from harness import dreamon_levels, operations
from kb.dreamon_analysis import rank_inputs

SECRET_LINE = "pass" + "word: hunter-two-seven"


class Levels(_LoopTest):
    def give(self, **levels):
        """Answer as a helper: one level for each named finding."""
        bugs = {row["finding"]: row for row in self.call("level")["bugs"]}
        rows = {name: next(bug for bug in bugs.values() if name in bug["text"]) for name in levels}
        return operations.record_work(self.store, {"dreamon_levels": [
            dict(bug=rows[name]["bug"], level=level, reason="The effect of " + name, source=rows[name]["sources"][0])
            for name, level in levels.items()]})

    def bugs(self, *names):
        for name in names:
            self.supply(name, cause="The fault " + name, component="load.py")

    def test_the_highest_level_goes_first_then_the_number_of_findings(self):
        self.bugs("alpha", "beta", "gamma", "delta", "rare", "often")
        self.supply("often2", "often3", cause="The fault often", component="load.py")
        self.call("consolidate")
        reply = self.give(alpha="low", beta="critical", rare="high", often="high", gamma="medium")
        self.assertEqual((len(reply["accepted"]), reply["refused"]), (5, []))
        seen = self.count_proposals()
        self.call("run", "--helpers", "0")
        self.assertEqual(["often" if name.startswith("often") else name for name in seen],
                         ["beta", "often", "rare", "delta", "gamma", "alpha"])
        self.assertEqual(self.call("status")["levels"], dict(critical=1, high=2, medium=1, low=1, without=1))

    def test_the_helpers_start_with_the_highest_level(self):
        self.bugs("alpha", "beta", "gamma")
        self.call("run", "--helpers", "0")
        self.give(gamma="critical", alpha="low")
        packet, = self.call("run", "--helpers", "1")["pending_assignments"]
        self.assertEqual(self.rows()["gamma"]["id"], packet["finding_id"])

    def test_a_new_bug_with_a_higher_level_gets_the_helper_before_a_waiting_one(self):
        self.supply("old", text="[high] The sum is wrong", component="load.py")
        self.supply("next", text="[high] The unit is wrong", component="load.py")
        self.supply("small", text="[low] The label is wrong", component="load.py")
        self.call("run", "--helpers", "0")
        self.bugs("worst")
        self.call("consolidate")
        self.give(worst="critical")
        reply = self.call("run", "--helpers", "2")
        packets = [*reply["iterations"][0].get("pending_assignments", ()), *reply["pending_assignments"]]
        started = [packet["finding_id"] for packet in packets]
        self.assertEqual(started[0], self.rows()["worst"]["id"])
        self.assertEqual(len(started), 2)
        self.assertIn(started[1], [self.rows()[name]["id"] for name in ("old", "next")])

    def test_the_level_that_a_report_states_needs_no_helper(self):
        self.supply("plain", cause="A fault", component="load.py")
        self.supply("range", cause="[low to medium] Another fault", component="load.py")
        self.supply("slow", text="[minor] The page is slow", component="load.py")
        self.supply("wrong", text="[important, regression] The sum is wrong", component="load.py")
        seen = self.count_proposals()
        self.call("run", "--helpers", "0")
        self.assertEqual((seen[0], set(seen[1:3]), seen[3]), ("wrong", {"plain", "range"}, "slow"))
        reply = self.call("level")
        self.assertEqual({row["level"]: row["by"] for row in reply["given"]}, dict(low="report", high="report"))
        self.assertEqual(reply["total"], 2)
        packet, = self.call("run", "--helpers", "1")["pending_assignments"]
        self.assertEqual(packet["finding_id"], self.rows()["wrong"]["id"])

    def test_a_level_that_arrives_during_a_run_changes_the_order(self):
        self.bugs("alpha", "beta", "gamma")
        self.call("consolidate")
        self.give(alpha="high")
        seen = self.count_proposals()
        observed, given = dreamon_levels.rank, []

        def late(state, rows, joined):
            result = observed(state, rows, joined)
            if not given:
                given.append(self.give(gamma="critical"))
            return result

        from unittest import mock
        with mock.patch.object(dreamon_levels, "rank", side_effect=late):
            self.call("run", "--helpers", "0")
        self.assertEqual(seen, ["gamma", "alpha", "beta"])

    def test_a_run_takes_only_the_findings_of_its_focus_in_the_present_order(self):
        (self.root / "load.py").write_text("x = 1\n")
        (self.root / "parts").mkdir()
        (self.root / "parts" / "save.py").write_text("y = 1\n")
        self.supply("small", text="[low] The label is wrong. It has two lines.", component="load.py")
        self.supply("sum", text="[high] The sum is wrong", component="load.py", evidence=["401:7"])
        self.supply("named", cause="A fault of the call in parts/save.py.", component="other.py")
        self.supply("other", text="The page is slow", component="other.py", evidence=["401:76"])
        self.supply("twin one", "twin two", cause="The same fault", component="other.py")
        self.call("consolidate")
        named = {row["id"]: row["item"] for row in self.call("review")["pending"]}
        listed = lambda *texts: [named[row["id"]] for row in self.call(
            "review", *(word for text in texts for word in ("--focus", text)))["findings"]]
        self.assertEqual(listed("load.py"), ["sum", "small"])
        self.assertEqual(listed("small label", "401:7", "HIGH"), ["sum", "small"])
        self.assertEqual((listed("parts"), listed("./parts/save.py"), listed("401:76")), (["named"], ["named"], ["other"]))
        self.assertEqual(len(listed("twin")), 1)
        first = self.call("review", "--focus", "low")["findings"][0]
        self.assertEqual((first["level"], first["file"], first["text"]), ("low", "load.py", "[low] The label is wrong."))
        seen = self.count_proposals()
        reply = self.call("run", "--focus", "load.py", "--focus", "absent words", "--helpers", "5")
        self.assertEqual(seen, ["sum", "small"])
        self.assertEqual((reply["examined"], reply["total"]), (2, 2))
        focus = reply["focus"]
        self.assertEqual((focus["total"], focus["corrected"], focus["open_total"], focus["without_finding"]),
                         (2, [], 2, ["absent words"]))
        self.assertTrue(all(row["reason"] == "assistance_pending" and row["action"] for row in focus["open"]), focus)
        self.assertIn("Its focus `load.py`, `absent words` holds 2 findings: 0 corrected, 0 closed, 2 open.",
                      self.call("status")["text"])

    def test_a_run_starts_no_helper_for_a_waiting_finding_outside_its_focus(self):
        self.supply("inside", text="[low] The label is wrong", component="load.py")
        self.supply("outside", text="[high] The sum is wrong", component="other.py")
        self.call("run", "--helpers", "0")
        reply = self.call("run", "--focus", "label", "--helpers", "5")
        self.assertEqual([packet["finding_id"] for packet in reply["pending_assignments"]], [self.rows()["inside"]["id"]])

    def test_a_focus_without_a_finding_starts_nothing(self):
        self.supply("one", text="[high] The sum is wrong", component="load.py")
        seen = self.count_proposals()
        reply = self.call("run", "--focus", "kb/absent.py")
        self.assertEqual((reply["status"], reply["ended_by"], reply["examined"], seen), ("IDLE", "focus_without_finding", 0, []))
        self.assertNotIn("pending_assignments", reply)
        self.assertIn("No open finding matches the focus `kb/absent.py`", reply["text"])
        self.assertIn("review --focus TEXT", reply["text"])
        self.assertEqual(self.call("review", "--focus", "kb/absent.py")["total"], 0)
        self.assertEqual(self.call("run", "--helpers", "0")["examined"], 1)

    def test_without_a_level_the_order_stays(self):
        rows = [dict(id=name, risk=risk, occurrences=count) for name, risk, count in
                (("a", [], 9), ("b", ["safety"], 1), ("c", [], 20))]
        self.assertEqual([row["id"] for row in rank_inputs(rows)], ["b", "c", "a"])

    def test_helper_order_counts_unlevelled_groups_and_keeps_level_priority(self):
        plain = dict(text="A fault")
        high = dict(text="[high] A fault")
        low = dict(text="[low] A fault")
        rows = [("single", plain, 1), ("two", plain, 2), ("three", plain, 3),
                ("high", high, 1), ("low", low, 100)]
        ordered = sorted(rows, key=lambda item: dreamon_levels.order({}, "", item[1], item[2]))
        self.assertEqual(["high", "three", "two", "single", "low"], [item[0] for item in ordered])
        self.assertEqual(dreamon_levels.order({}, "", plain, 2), (2, -2))

    def test_one_question_for_each_cause_and_the_owner_changes_a_level(self):
        self.supply("one", "two", cause="The same fault", component="load.py")
        self.call("consolidate")
        bug, = self.call("level")["bugs"]
        self.assertEqual(bug["findings"], 2)
        answer = dict(bug=bug["bug"], level="low", reason="It concerns a text.", source=bug["sources"][0])
        send = lambda **changes: operations.record_work(self.store, {"dreamon_levels": [dict(answer, **changes)]})
        for changes, words in ((dict(level="urgent"), "not one of"), (dict(source="load.py:1"), "no source of this bug"),
                               (dict(bug="0" * 16), "holds no such bug")):
            reply = send(**changes)
            self.assertEqual(reply["accepted"], [])
            self.assertIn(words, reply["refused"][0]["reason"])
        self.assertEqual(send()["accepted"], [bug["bug"]])
        self.assertEqual(self.call("level")["total"], 0)
        reply = self.call("level", bug["bug"], "high", SECRET_LINE)
        self.assertEqual((reply["reason"], [row["field"] for row in reply["warnings"]]), (SECRET_LINE, ["reason"]))
        self.assertEqual(self.call("level", bug["bug"], "critical", "It", "loses", "data")["previous"]["level"], "high")
        self.assertIn("The command `level` changes it", send()["refused"][0]["reason"])
        given, = self.call("level")["given"]
        self.assertEqual((given["level"], given["by"], given["reason"]), ("critical", "command", "It loses data"))
        # A new occurrence joins the bug with its level.
        self.supply("three", cause="The same fault", component="load.py")
        self.call("consolidate")
        self.assertEqual(self.call("level")["total"], 0)

    def test_an_imported_finding_gives_itself_no_level(self):
        self.supply("a", cause="First fault", bug_level="critical")
        self.call("run", "--helpers", "0")
        self.assertNotIn("bug_level", self.rows()["a"])


class BugLog(_LoopTest):
    def log(self, text):
        path = self.root / dreamon_levels.BUG_LOG
        path.write_text(text)

    def entry(self, number, title, status="open", body="Bug: `load()` in `load.py:1` loses the unit."):
        return f"\n\n{number}. **{title}**\n\nStatus: {status}.\n{body}\n"

    def test_an_open_entry_is_a_finding_and_a_corrected_one_leaves_the_queue(self):
        self.write("load.py", "def load(): pass\n")
        text = "# Bugs\n" + self.entry(1, "The unit is lost") + self.entry(2, "Old fault") + self.entry(
            3, "Content", "documented, waits for the owner's analysis") + self.entry(4, "State", "entry 2 corrected, entry 1 open")
        self.log(text)
        reply = self.call("run", "--helpers", "0")
        self.assertEqual((reply["examined"], reply["total"]), (1, 1))
        row = self.rows()["bug-log-1"]
        self.assertEqual((row["evidence"], row["component"]), ([dreamon_levels.BUG_LOG + ":4"], "load.py"))
        self.log(text + self.entry(5, "State", "entry 1 corrected"))
        self.assertEqual(self.call("run", "--helpers", "0")["incomplete"], 0)
        self.assertEqual(self.call("status")["remaining"], 0)
        corrected, = self.call("list", "tasks")["tasks"]
        self.assertEqual((corrected["state"], corrected["result"]), ("closed", "source_retirement"))
        self.assertEqual(corrected["proof"]["status"], "corrected")
        self.assertTrue(corrected["proof"]["source"].startswith(dreamon_levels.BUG_LOG + ":"))
        self.log(text + self.entry(5, "State", "entry 1 corrected") + self.entry(6, "State", "entry 1 open"))
        self.assertEqual(self.call("run", "--helpers", "0")["examined"], 1)
        reopened, = self.call("list", "tasks")["tasks"]
        self.assertEqual((reopened["id"], reopened["state"], reopened["proof"]), (corrected["id"], "pending", None))

    def test_a_long_number_in_a_status_line_holds_no_tool(self):
        started = time.monotonic()
        self.assertEqual(dreamon_levels.CHANGE.findall("entry " + "7" * 60), [])
        self.assertLess(time.monotonic() - started, 1)
        for line in ("entries 1, 4 and 28 corrected", "entries 1, 4, and 28 corrected"):
            (names, change), = dreamon_levels.CHANGE.findall(line)
            self.assertEqual((dreamon_levels.re.findall("[0-9]+", names), change), (["1", "4", "28"], "corrected"))

    def test_the_helper_packet_holds_the_entry_and_the_code(self):
        self.write("load.py", "def load():\n    pass\n")
        self.log("# Bugs\n" + self.entry(1, "The unit is lost"))
        packet, = self.call("run", "--helpers", "1")["iterations"][0]["pending_assignments"]
        files = {row["file"]: row for row in self.call("review", "--assignment", packet["assignment"])["packet"]["material"]["files"]}
        self.assertIn("loses the unit", json.dumps(files[dreamon_levels.BUG_LOG]["passages"]))
        self.assertIn("def load", json.dumps(files["load.py"]["passages"]))

    def test_an_open_question_holds_no_corrected_entry(self):
        self.write("load.py", "def load():\n    pass\n")
        text = "# Bugs\n" + self.entry(1, "The unit is lost")
        self.log(text)
        self.call("run", "--helpers", "1")
        self.log(text + self.entry(2, "State", "entry 1 corrected"))
        self.call("consolidate")
        self.assertEqual(self.call("status")["remaining"], 0)
        self.assertEqual(self.call("status")["helper_assignments"], [])
        self.assertEqual(self.call("run", "--finding", "bug-log-1")["stop"], "selected_finding_unavailable")
        self.assertIn("because the queue holds no such open finding", self.call("status")["text"])

    def test_a_finding_without_its_source_leaves_the_counts(self):
        self.supply("a", "b")
        self.call("run", "--helpers", "0")
        self.assertEqual(self.call("status")["incomplete"], 2)
        self.path.write_text("")
        self.supply("a")
        self.call("run", "--helpers", "0")
        self.assertEqual((self.call("status")["incomplete"], self.call("status")["remaining"]), (1, 1))
        missing, = [task for task in self.call("list", "tasks")["tasks"] if "current source report" in task["missing"]]
        self.assertEqual((missing["state"], missing["proof"]), ("unknown", None))
        self.supply("b")
        self.assertEqual(self.call("run", "--helpers", "0")["examined"], 1)


if __name__ == "__main__":
    import unittest
    unittest.main()
