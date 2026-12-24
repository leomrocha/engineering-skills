"""The fixed reasoning, decision and diagnosis cases of benchmarks/reasoning_cases.py, and the commands that use them."""
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'benchmarks'), str(ROOT / 'kb'), str(ROOT / 'tests')]

import ontology  # noqa: E402
import reasoning_cases as cases  # noqa: E402


class ReasoningCaseTests(unittest.TestCase):
    def test_each_case_gives_the_expected_behavior(self):
        for row in cases.run():
            with self.subTest(case=row['name']):
                self.assertTrue(row['passed'], row['error'] or row['statement'])


class SkillExampleTests(unittest.TestCase):
    def test_example_of_the_discussion_skill_gives_the_described_result(self):
        text = (ROOT / 'skills/engineering-discussion/SKILL.md').read_text(encoding='utf-8')
        section = text.split('## Weigh options, values and causes', 1)[1].split('\n## ', 1)[0]
        request = json.loads(section.split('```json', 1)[1].split('```', 1)[0])
        from harness.decisions import answer
        result = answer(request['question'])['weighing']
        self.assertIsNone(result['recommendation']['option_id'])
        self.assertEqual(result['contradictions'][0]['claim_ids'], ['c1', 'c2'])
        self.assertEqual({s['claim_id']: s['option_id'] for s in result['conflict_effect'][0]['sides']},
                         {'c1': 'queue', 'c2': 'direct'})
        claims = request['question']['claims'] + [dict(
            id='c4', option_id='direct', criterion_id='no order is lost', side='against', evidence_id='test', text='loses orders')]
        excluded = answer(dict(request['question'], claims=claims))['weighing']
        self.assertEqual(excluded['excluded'], [dict(option_id='direct', excluded_by=['c4'])])

    def test_search_skill_names_each_alias_of_the_catalog(self):
        text = (ROOT / 'skills/knowledge-search/SKILL.md').read_text(encoding='utf-8')
        for alias in json.loads((ROOT / 'kb/mcp-catalog.json').read_text(encoding='utf-8')):
            self.assertIn(f'`{alias}`', text)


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
