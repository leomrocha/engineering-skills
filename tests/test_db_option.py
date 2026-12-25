"""The option --db of kb/resources.py, kb/compare_sources.py, kb/run_depth_cases.py and
skills/knowledge-search/c4_review.py: each script stops with exit code 2 when --db is absent."""
from pathlib import Path
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ('kb/resources.py', 'kb/compare_sources.py', 'kb/run_depth_cases.py',
           'skills/knowledge-search/c4_review.py')


class DbOptionTests(unittest.TestCase):
    def test_each_script_requires_db(self):
        for script in SCRIPTS:
            with self.subTest(script=script):
                done = subprocess.run([sys.executable, '-B', str(ROOT / script)], cwd=ROOT, capture_output=True,
                                      text=True, timeout=120)
                self.assertEqual(done.returncode, 2, done.stderr)
                self.assertRegex(done.stderr, re.compile(r'arguments are required: .*--db'))


class DepthReplayTests(unittest.TestCase):
    def replay(self, script, db):
        done = subprocess.run([sys.executable, '-B', str(script), '--db', str(db)], capture_output=True, text=True,
                              timeout=120)
        return done.returncode, json.loads(done.stdout), done.stderr

    def test_a_replay_of_nothing_gives_no_success_and_names_the_cause(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / 'absent.sqlite3'
            code, result, error = self.replay(ROOT / 'kb/run_depth_cases.py', db)
            self.assertEqual((code, result['status'], result['database']), (2, 'database absent', str(db)))
            self.assertIn(str(db), error)
            self.assertFalse(db.exists())
            script = Path(shutil.copy(ROOT / 'kb/run_depth_cases.py', folder))
            db.write_bytes(b'')
            code, result, error = self.replay(script, db)
            self.assertEqual((code, result['status'], result['replayed_twice']), (3, 'no case', 0))
            self.assertIn('cases.jsonl', error)


if __name__ == '__main__':
    unittest.main()
