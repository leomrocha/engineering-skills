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
