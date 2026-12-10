"""The option --db of kb/resources.py, kb/rework/compare_sources.py, kb/rework/run_depth_cases.py and
skills/knowledge-search/c4_review.py: each script stops with exit code 2 when --db is absent."""
from pathlib import Path
import re
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ('kb/resources.py', 'kb/rework/compare_sources.py', 'kb/rework/run_depth_cases.py',
           'skills/knowledge-search/c4_review.py')


class DbOptionTests(unittest.TestCase):
    def test_each_script_requires_db(self):
        for script in SCRIPTS:
            with self.subTest(script=script):
                done = subprocess.run([sys.executable, '-B', str(ROOT / script)], cwd=ROOT, capture_output=True,
                                      text=True, timeout=120)
                self.assertEqual(done.returncode, 2, done.stderr)
                self.assertRegex(done.stderr, re.compile(r'arguments are required: .*--db'))


if __name__ == '__main__':
    unittest.main()
