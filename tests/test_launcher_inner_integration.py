"""Trace refusal and incomplete work through real loop_call.py and kb/improve.py subprocesses."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

# Reuse the disposable SQLite fixture without collecting its TestCase a second time.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_launcher_fixture as fixture


class InnerEngineTest(unittest.TestCase):
    def setUp(self):
        self.workspace = fixture.LauncherFixtureTest(methodName="runTest")
        self.addCleanup(self.workspace.doCleanups)
        self.workspace.setUp()
        self.repo = self.workspace.repo
        self.run_name = "round-1-L1-target-0"
        self.loop = self.repo / fixture.WORK / "loops/alpha"
        self.run_dir = self.loop / self.run_name
        self.prefix = str(fixture.WORK / "logs/round-1-L1" / self.run_name)
        self.target_list = str(fixture.TOOLS / "targets.json")

    def helper(self, name, *args):
        command = [sys.executable, "-B", str(fixture.TOOLS / f"{name}.py"), self.target_list,
                   "0", self.run_name, *args]
        proc = subprocess.run(command, cwd=self.repo, env=self.workspace.env,
                              text=True, capture_output=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_refusal_and_incomplete_steps_survive_wrapper(self):
        self.assertTrue(self.helper("iteration_file")["ok"])
        config = self.run_dir / "run-config.json"
        original = config.read_bytes()
        config.write_text('{"unknown":true}')
        denied = self.helper("loop_call", self.prefix + "-refused")
        self.assertEqual(denied["exit_code"], 2)
        self.assertFalse(denied["complete"])
        self.assertTrue(json.loads((self.loop / "refusals.json").read_text())["refusals"])

        config.write_bytes(original)
        # The real engine records a missing frozen check file as a failed first step.
        (self.repo / "kb/alpha/checks.json").unlink()
        ended = self.helper("loop_call", self.prefix + "-incomplete")
        self.assertEqual(ended["exit_code"], 0)
        self.assertTrue(ended["complete"])
        steps = {row["step"]: row for row in ended["unfinished_steps"]}
        self.assertEqual(steps["start"]["status"], "failed")
        self.assertIn("checks.json", steps["start"]["reason"])
        self.assertEqual(steps["measure"]["status"], "not done")
        # A status probe must not launch another process or change any state file.
        files = [self.loop / "state.json", self.run_dir / "call.json"]
        before = [p.read_bytes() for p in files]
        status = self.helper("loop_call", self.prefix + "-status", "--state-only")
        self.assertEqual(status["exit_code"], -2)
        self.assertEqual(status["unfinished_steps"], ended["unfinished_steps"])
        self.assertEqual(before, [p.read_bytes() for p in files])
        self.assertFalse((self.repo / (self.prefix + "-status.out")).exists())
