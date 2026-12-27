"""Drive DreamOn through the native launcher and its interactive terminal."""
import errno
import json
import os
from pathlib import Path
import pty
import re
import select
import subprocess
import sys
import tempfile
import time

try:
    from .test_dreamon import Project
except ImportError:
    from test_dreamon import Project


PACKAGE = Path(__file__).resolve().parents[1]
CONFIRMATION = re.compile(rb"Type (apply [0-9a-f]{8}) to confirm: ")


class DreamOnTerminal(Project):
    def setUp(self):
        super().setUp()
        self.eng("capture", "on")
        self.findings = self.root / "_local/improvement-loop/project/findings.jsonl"
        self.findings.parent.mkdir(parents=True, exist_ok=True)

    def supply(self, *items):
        with self.findings.open("a", encoding="utf-8") as file:
            for item in items:
                print(json.dumps(dict(item=item, check="fit")), file=file)

    def tty_run(self, *options):
        master, slave = pty.openpty()
        try:
            with tempfile.TemporaryFile() as output:
                try:
                    process = subprocess.Popen(
                        [sys.executable, "-B", str(PACKAGE / "installers/native/launch.py"),
                         "harness", "/eng_sk_dreamon", "run", *options],
                        cwd=self.root, env=self.env, stdin=slave, stdout=output, stderr=slave,
                    )
                finally:
                    os.close(slave)
                try:
                    deadline = time.monotonic() + 30
                    transcript = bytearray()
                    confirmed = False
                    while select.select([master], [], [], max(0, deadline - time.monotonic()))[0]:
                        try:
                            chunk = os.read(master, 8192)
                        except OSError as exc:
                            if exc.errno != errno.EIO:
                                raise
                            break
                        if not chunk:
                            break
                        transcript.extend(chunk)
                        if not confirmed and (match := CONFIRMATION.search(transcript)):
                            os.write(master, bytes(match[1]) + b"\n")
                            confirmed = True
                    process.wait(timeout=max(1, deadline - time.monotonic()))
                    self.assertTrue(confirmed, transcript)
                    self.assertEqual(process.returncode, 0, transcript)
                    output.seek(0)
                    result = json.load(output)
                    streamed = [
                        json.loads(line)["dreamon_iteration"]["id"]
                        for line in transcript.splitlines() if line.startswith(b'{"dreamon_iteration":')
                    ]
                    self.assertEqual(streamed, [row["id"] for row in result["iterations"]])
                    return result
                finally:
                    if process.poll() is None:
                        process.kill()
                        process.wait()
        finally:
            os.close(master)

    def assert_findings(self, result, *lines):
        actual = [
            reference["locator"]
            for row in result["iterations"]
            for assignment in row["pending_assignments"]
            for reference in assignment["evidence_references"]
        ]
        self.assertCountEqual(actual, [f"{self.findings.relative_to(self.root)}#{line}" for line in lines])

    def test_noninteractive_repeat_requires_a_current_manual_user(self):
        denied = self.run_program("installers/native/launch.py", "harness", "/eng_sk_dreamon",
                                  "run", "--until-idle", code=2)
        self.assertIn("only a current manual user can request repetition", denied.stderr)

    def test_confirmed_repeat_reports_each_distinct_iteration_and_restart_runs_once(self):
        self.supply("first", "second", "third")
        first = self.tty_run("--iterations", "1")
        self.assertEqual(len(first["iterations"]), 1, first)
        self.assertGreater(first["remaining"], 0)
        self.assert_findings(first, 1)

        self.supply("fresh after restart")
        restarted = json.loads(self.run_program("installers/native/launch.py", "harness", "/eng_sk_dreamon").stdout)
        self.assertEqual(len(restarted["iterations"]), 1, restarted)
        self.assert_findings(restarted, 4)
        rest = self.tty_run("--until-idle")
        self.assertEqual(len(rest["iterations"]), 2, rest)
        self.assert_findings(rest, 2, 3)
        ids = {row["id"] for result in (first, restarted, rest) for row in result["iterations"]}
        self.assertEqual(len(ids), 4)
        self.assertEqual(self.eng("/eng_sk_dreamon", "status")["saved"], {})

        self.supply("fresh one", "fresh two")
        bounded = self.tty_run("--iterations", "3")
        self.assertEqual(len(bounded["iterations"]), 2, bounded)
        self.assert_findings(bounded, 5, 6)
        for row in bounded["iterations"]:
            self.assertNotIn(row["id"], ids)
            report = self.eng("/eng_sk_dreamon", "report", row["id"])
            self.assertEqual(report["stats"]["iteration"]["id"], row["id"])

    def file_state(self):
        """Check writes, even a replacement with identical content."""
        result = {}
        for path in self.home.rglob("*"):
            if path.is_file():
                info = path.stat()
                result[path.relative_to(self.home)] = (info.st_ino, info.st_size, info.st_mtime_ns, info.st_mode)
        return result

    def test_terminal_refuses_obsolete_and_ambiguous_writes_without_changes(self):
        before = self.file_state()
        for argv, message in (
            (("/dreamon", "on"), "Obsolete command"),
            (("/eng_sk_dreamon", "on", "memory"), "on --area memory"),
            (("/eng_sk_dreamon", "off", "project"), "area off project"),
            (("/eng_sk_dreamon", "run", "engine"), "area run engine"),
            (("/eng_sk_dreamon", "auto", "on", "knowledge"), "/eng_sk_help dreamon"),
            (("/eng_sk_dreamon", "share", "pr"), "/eng_sk_help dreamon"),
            (("control", "/eng_sk_dreamon run engine"), "run --area engine"),
        ):
            with self.subTest(argv=argv):
                self.assertIn(message, self.eng(*argv, code=2)["reason"])
                self.assertEqual(self.file_state(), before)
        self.assertFalse(self.eng("/eng_sk_dreamon", "status")["saved"])

    def test_legacy_and_stage_choices_survive_each_other_and_readers_do_not_export(self):
        for area in ("engine", "memory", "knowledge", "project"):
            self.eng("/eng_sk_dreamon", "area", "on", area)
            self.eng("/eng_sk_dreamon", "on", "--area", area)
            self.eng("/eng_sk_dreamon", "off", "--area", area)
            status = self.eng("/eng_sk_dreamon", "status", area)
            self.assertTrue(status["legacy"][area]["on"])
            self.assertFalse(status["effective"][area]["enabled"])
            self.assertFalse(status["automatic_full"])
        before = self.file_state()
        for verb in ("stats", "review", "report", "status"):
            with self.subTest(verb=verb):
                self.assertEqual(self.eng("/eng_sk_dreamon", verb)["status"], "OK")
                self.assertEqual(self.file_state(), before)
