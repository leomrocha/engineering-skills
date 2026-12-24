"""The fixed reasoning, decision and diagnosis cases of benchmarks/reasoning_cases.py, and the commands that use them."""
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'benchmarks'), str(ROOT / 'kb'), str(ROOT / 'tests')]

import ontology  # noqa: E402
import reasoning_cases as cases  # noqa: E402


class ReasoningCaseTests(unittest.TestCase):
    def test_each_case_gives_the_expected_behavior(self):
        for row in cases.run():
            with self.subTest(case=row['name']):
                self.assertTrue(row['passed'], row['error'] or row['statement'])


class ConflictCommandTests(unittest.TestCase):
    def run_command(self, kb, *arguments):
        out = io.StringIO()
        with patch.object(sys, 'argv', ['ontology.py', '--db', str(kb.path), '--as-of', '2026-06-01', *arguments]), \
                contextlib.redirect_stdout(out):
            ontology.main()
        return json.loads(out.getvalue())

    def test_commands_read_a_conflict_and_a_goal(self):
        with cases.Base(cases.MATERIAL_DECLARED, [cases.RUST, cases.WEAR]) as kb:
            before = kb.db.execute('SELECT count(*) FROM kb_fact').fetchone()
            conflict, = self.run_command(kb, 'value-conflicts')
            self.assertEqual({v['object'] for v in conflict['values']}, {'x:steel', 'x:bronze'})
            choices = self.run_command(kb, 'compare-choices', conflict['violation_fact_id'])
            self.assertEqual({c['object']: c['only_here_count'] for c in choices['choices']}, {'x:steel': 1, 'x:bronze': 1})
            goal, = self.run_command(kb, 'missing-premises', 'x:other', 'x:needs', 'x:Oil')
            self.assertEqual(goal['missing'], [['x:other', 'x:material', 'x:bronze']])
            self.assertEqual(kb.db.execute('SELECT count(*) FROM kb_fact').fetchone(), before)


if __name__ == '__main__':
    unittest.main()
