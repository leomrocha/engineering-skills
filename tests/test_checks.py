"""The two check functions of harness/checks.py: one stops the work, the other warns and lets it go on."""

import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from harness import checks, incidents, state
from harness.state import Store

ROOT = Path(__file__).resolve().parents[1]


class ChecksTest(unittest.TestCase):
    def setUp(self):
        for name in ("_PRINTED", "_RECORDED"):
            patch = mock.patch.object(checks, name, set())
            patch.start()
            self.addCleanup(patch.stop)

    def failed(self, reason="the value is absent"):
        error = io.StringIO()
        with contextlib.redirect_stderr(error):
            result = checks.check_warning(False, reason)
        return result, error.getvalue()

    def project(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        control, local = root / ".engineering-skills", root / "_local"
        control.mkdir(mode=0o700)
        local.mkdir(mode=0o700)
        for path, text in ((control / "capture.json", json.dumps(dict(enabled=True, path="_local/evidence.md"))),
                           (local / "evidence.md", "")):
            path.write_text(text)
            path.chmod(0o600)
        store = Store(root)
        return store, lambda: [event for event, _, _ in incidents.frames((local / "evidence.md").read_bytes()) if event]

    def test_require_stops_with_its_error_type(self):
        self.assertIsNone(checks.require(True, "unused"))
        with self.assertRaisesRegex(ValueError, "absent"):
            checks.require(False, "absent")
        with self.assertRaises(KeyError):
            checks.require(False, "absent", KeyError)

    def test_a_warning_returns_the_result_and_names_file_line_and_reason(self):
        self.assertIs(checks.check_warning([1], "unused"), True)
        result, error = self.failed("password=VALUE is a word of the text")
        self.assertIs(result, False)
        self.assertRegex(error, r"^WARNING: tests/test_checks\.py:\d+: password=VALUE is a word of the text\n$")

    def test_one_place_prints_each_reason_once(self):
        self.assertTrue(self.failed("first")[1])
        self.assertEqual(self.failed("first")[1], "")
        self.assertTrue(self.failed("second")[1])

    def test_one_event_for_each_place_and_process(self):
        store, events = self.project()
        with mock.patch.object(incidents, "_bound_store", return_value=store):
            self.failed("first\nline")
            self.failed("second")
        self.assertEqual([(row["kind"], row["reason"]) for row in events()], [("check.warning", "first\\nline")])
        self.assertRegex(events()[0]["place"], r"^tests/test_checks\.py:\d+$")
        self.assertEqual(events()[0]["function"], "ChecksTest.failed")

    def test_a_final_reply_leaves_one_event_with_the_place_of_the_check(self):
        store, events = self.project()
        try:
            state.text("")          # a check of harness/state.py that stops with require
        except ValueError as error:
            with mock.patch.object(incidents, "_bound_store", return_value=store):
                checks.record_stop(error)
        row, = events()
        self.assertEqual((row["kind"], row["reason"], row["error_type"]), ("check.stop", "expected text", "ValueError"))
        self.assertRegex(row["place"], r"^harness/state\.py:\d+$")
        self.assertEqual((row["function"], row["permitted"]), ("text", False))

    def test_the_type_of_the_error_marks_a_permitted_stop(self):
        class Other(Exception):
            pass

        Other.__name__ = Other.__qualname__ = "Stopped"     # kb/engine_loop.py has such a class with another meaning
        store, events = self.project()
        with mock.patch.object(incidents, "_bound_store", return_value=store):
            for error in (PermissionError("no right"), FileNotFoundError("no file"), checks.Stopped("off"), Other("off"), ValueError("off")):
                checks.record_stop(error)
            checks.record_stop(ValueError("complete input"), "short reason")
        self.assertEqual([row["permitted"] for row in events()], [True, True, True, False, False, False])
        self.assertEqual(events()[-1]["reason"], "short reason")
        # An error that no code raised has the place of the caller.
        self.assertEqual({row["function"] for row in events()}, {"ChecksTest.test_the_type_of_the_error_marks_a_permitted_stop"})

    def test_a_failure_of_the_log_stops_no_work(self):
        with mock.patch.object(incidents, "_bound_store", side_effect=RuntimeError("no log")):
            result, error = self.failed()
        self.assertIs(result, False)
        self.assertIn("left no event: RuntimeError: no log", error)

    def test_a_block_collects_its_warnings(self):
        with checks.collected_warnings() as found:
            self.failed("first")
            self.failed("first")
        self.failed("after the block")
        self.assertEqual([text.split(": ", 1)[1] for text in found], ["first", "first"])

    def test_the_programs_of_kb_warn_in_a_folder_without_harness(self):
        code = ("import checks\nwith checks.collected_warnings():\n"
                "    print(checks.check_warning(False, 'the value is absent'), checks.check_warning(1, 'unused'))\n"
                "checks.record_stop(ValueError('the file is absent'))")
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "kb").mkdir()
            shutil.copyfile(ROOT / "kb/checks.py", Path(folder) / "kb/checks.py")
            done = subprocess.run([sys.executable, "-B", "-c", code], cwd=Path(folder) / "kb", capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "False True\n", "WARNING: the value is absent\n"))

    def usable(self, rows, check=None):
        def read(request):
            seen = set()
            for row in request["rows"]:
                if row["id"] in seen:
                    raise ValueError("each row needs a unique id")
                seen.add(row["id"])
                if check:
                    check(row)
                row["value"] + 0
            return sorted(seen)

        return checks.usable(read, dict(rows=rows))

    def test_a_wrong_record_stays_out_and_the_gap_names_it(self):
        rows = [dict(id=number, value=number) for number in range(40)]
        self.assertEqual(self.usable(rows), (list(range(40)), []))
        rows[7], rows[30], rows[39] = dict(id=7), dict(id=30, value="x"), "text"
        value, gaps = self.usable(rows)
        self.assertEqual(value, [number for number in range(40) if number not in (7, 30, 39)])
        self.assertEqual([(gap["record"], gap["value"]) for gap in gaps], [("rows[7]", rows[7]), ("rows[30]", rows[30]), ("rows[39]", "text")])
        self.assertEqual(gaps[0]["reason"], "KeyError: 'value'")
        self.assertEqual(rows[7], dict(id=7))

    def test_two_records_that_disagree_stop_with_the_original_error(self):
        for rows in ([dict(id=1, value=1), dict(id=1, value=2)], [dict(id=1, value=1), dict(id=1, value=2), dict(id=2)],
                     [dict(id=1, value=1), dict(id=1, value=2), dict(id=2, value=1), dict(id=1, value=3)]):
            with self.subTest(rows=rows), self.assertRaisesRegex(ValueError, "unique id"):
                self.usable(rows)
        # One wrong record alone: the check of the caller decides about an empty list.
        self.assertEqual([len(part) for part in self.usable([dict(id=1)])], [0, 1])
        with self.assertRaises(KeyError):
            checks.usable(lambda request: min(row["value"] for row in request["rows"]), dict(rows=[dict(id=1)]))

    def test_a_list_that_holds_only_texts_gives_a_gap_for_each_one(self):
        value, gaps = self.usable(["text", "more"])
        self.assertEqual((value, [(gap["record"], gap["value"]) for gap in gaps]), ([], [("rows[0]", "text"), ("rows[1]", "more")]))

    def test_a_permission_stop_and_a_function_that_is_off_pass_through(self):
        store, _ = self.project()
        shared = store.project / "shared"
        shared.mkdir(mode=0o755)

        def permission(row):
            if row["id"] == 2:
                state.private(shared)       # the folder gives rights to other users

        def off(row):
            checks.require(row["id"] != 2, "engineering-actions MCP is disabled")

        def raised(row):
            if row["id"] == 2:
                raise checks.Stopped("the owner gave no permission")

        def wrapped(row):
            try:
                off(row)
            except ValueError as error:
                raise KeyError("the row is not usable") from error

        rows = [dict(id=1, value=1), dict(id=2, value=2), dict(id=3)]
        for check, error, text in ((permission, ValueError, "owner-private"), (off, ValueError, "is disabled"),
                                   (raised, checks.Stopped, "no permission"), (wrapped, KeyError, "not usable")):
            with self.subTest(text), self.assertRaisesRegex(error, text):
                self.usable(rows, check)

    def test_a_reply_with_a_gap_never_says_complete(self):
        gaps = [dict(record="rows[1]", value={}, reason="KeyError: 'value'")]
        self.assertEqual(checks.marked(dict(status="complete"), []), dict(status="complete"))
        for word, expected in (("PASS", "UNKNOWN"), ("complete", "UNKNOWN"), ("FAIL", "FAIL")):
            reply = checks.marked(dict(status=word, rows=[1]), gaps)
            self.assertEqual((reply["status"], reply["information"], reply["rows"]), (expected, "INCOMPLETE", [1]))
            self.assertEqual([(row["field"], row["reason"]) for row in reply["missing"]], [("rows[1]", "KeyError: 'value'")])

    def test_a_refused_tool_leaves_one_event_without_the_argument_texts(self):
        sys.path.insert(0, str(ROOT / "kb"))
        self.addCleanup(sys.path.remove, str(ROOT / "kb"))
        import resource_mcp

        def query(db, name, arguments):
            raise ValueError(f"no record {arguments['ids'][0]!r} of the patient")

        schema = next(iter(resource_mcp.SCHEMAS))
        lines = [dict(id=1, method="initialize", params=dict(protocolVersion="1")), dict(method="notifications/initialized"),
                 dict(id=2, method="tools/call", params=dict(name=schema, arguments=dict(ids=["private\nrecord"])))]
        store, events = self.project()
        output = io.StringIO()
        with mock.patch.object(resource_mcp, "validate_arguments"), mock.patch.object(incidents, "_bound_store", return_value=store):
            resource_mcp.serve(None, query, io.StringIO("".join(json.dumps(dict(jsonrpc="2.0", **row)) + "\n" for row in lines)), output)
        self.assertIn("private", json.loads(output.getvalue().splitlines()[-1])["result"]["content"][0]["text"])
        row, = events()
        self.assertEqual((row["kind"], row["reason"]), ("check.stop", f"{schema}: no record 'VALUE' of the patient"))
        self.assertEqual(row["function"], "ChecksTest.test_a_refused_tool_leaves_one_event_without_the_argument_texts.query")

    def test_a_server_reply_holds_the_warnings_of_its_call(self):
        sys.path.insert(0, str(ROOT / "kb"))
        self.addCleanup(sys.path.remove, str(ROOT / "kb"))
        import resource_mcp

        def query(db, name, arguments):
            checks.check_warning(False, "the value is absent")
            return dict(found=1)

        schema = next(iter(resource_mcp.SCHEMAS))
        lines = [dict(id=1, method="initialize", params=dict(protocolVersion="1")), dict(method="notifications/initialized"),
                 dict(id=2, method="tools/call", params=dict(name=schema, arguments={}))]
        output = io.StringIO()
        with mock.patch.object(resource_mcp, "validate_arguments"), contextlib.redirect_stderr(io.StringIO()):
            resource_mcp.serve(None, query, io.StringIO("".join(json.dumps(dict(jsonrpc="2.0", **row)) + "\n" for row in lines)), output)
        reply = json.loads(output.getvalue().splitlines()[-1])["result"]
        self.assertFalse(reply["isError"])
        self.assertEqual(reply["structuredContent"]["result"], dict(found=1))
        self.assertRegex(reply["structuredContent"]["warnings"][0], r"test_checks\.py:\d+: the value is absent")


if __name__ == "__main__":
    unittest.main()
