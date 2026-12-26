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
                         "harness", "/dreamon", "run", *options],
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

    def test_confirmed_repeat_reports_each_distinct_iteration_and_restart_runs_once(self):
        self.supply("first", "second", "third")
        first = self.tty_run("--iterations", "1")
        self.assertEqual(len(first["iterations"]), 1, first)
        self.assertGreater(first["remaining"], 0)

        denied = self.run_program("installers/native/launch.py", "harness", "/dreamon",
                                  "run", "--until-idle", code=2)
        self.assertIn("only a current manual user can request repetition", denied.stderr)

        self.supply("fresh after restart")
        restarted = json.loads(self.run_program("installers/native/launch.py", "harness", "/dreamon").stdout)
        self.assertEqual(len(restarted["iterations"]), 1, restarted)
        rest = self.tty_run("--until-idle")
        self.assertEqual(len(rest["iterations"]), 2, rest)
        ids = {row["id"] for result in (first, restarted, rest) for row in result["iterations"]}
        self.assertEqual(len(ids), 4)
        self.assertEqual(self.eng("/dreamon", "status")["saved"], {})

        self.supply("fresh one", "fresh two")
        bounded = self.tty_run("--iterations", "3")
        self.assertEqual(len(bounded["iterations"]), 2, bounded)
        for row in bounded["iterations"]:
            self.assertNotIn(row["id"], ids)
            report = self.eng("/dreamon", "report", row["id"])
            self.assertEqual(report["stats"]["iteration"]["id"], row["id"])
