import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ANALYSIS = ROOT / "scripts" / "analysis"
sys.path[:0] = [str(ROOT), str(ANALYSIS)]

import same_bug  # noqa: E402


class AnalysisTools(unittest.TestCase):
    def test_two_reports_with_equal_words_are_one_bug_and_others_are_not(self):
        texts = dict(one="The reader drops the last line of a short file.",
                     two="The reader drops the last line of a short file.",
                     three="A timer starts twice after a restart of the server.",
                     four="The menu shows a wrong colour for each closed window.")
        rows = [dict(id=ident, text=text) for ident, text in texts.items()]
        pairs = same_bug.same_bug_pairs(rows, lambda row: ["reader.py"])
        self.assertEqual([{i, j} for _, i, j in pairs], [{"one", "two"}])

    def test_each_program_answers_help(self):
        for name in ("same_bug", "dreamon_stats", "dreamon_speed", "bug_groups"):
            with self.subTest(name):
                done = subprocess.run([sys.executable, "-B", str(ANALYSIS / f"{name}.py"), "--help"],
                                      capture_output=True, text=True)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn("--out", done.stdout)


if __name__ == "__main__":
    unittest.main()
