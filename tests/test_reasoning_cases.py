"""The fixed reasoning, decision and diagnosis cases of benchmarks/reasoning_cases.py, and the commands that use them."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'benchmarks'), str(ROOT / 'kb'), str(ROOT / 'tests')]

import ontology  # noqa: E402
import reasoning_cases as cases  # noqa: E402


class ReasoningCaseTests(unittest.TestCase):
    def test_only_route_still_needs_consistent_constraints(self):
        from harness.planning import compare
        for scope, constraint in [('board', 'voltage'), ('server', 'latency'), ('gear', 'fit')]:
            route = dict(id='route', purpose='check', outcome='result', scope=scope, cost=None, rationale='inspect')
            req = dict(decision='use', purpose='check', intended_result='result',
                       criteria=[dict(id=constraint, kind='constraint')])
            def side(value):
                return dict(id=value, option_id='route', criterion_id=constraint, side=value, evidence_id=scope)
            for sides, expected in [(['for'], 'route'), (['against'], None), (['against', 'for'], None)]:
                result = compare(dict(req, claims=list(map(side, sides))), [route])[1]
                self.assertEqual(result['route_id'], expected)

    def test_diagnosis_rejects_anonymous_observations(self):
        for origin, evidence in [('log','L'), ('measurement','M'), ('inspection','I')]:
            row = dict(test_id='count handles', result='rise', origin=origin, evidence_id=evidence)
            def diagnose(item):
                return cases.weigh(question_type='cause', options=cases.options('leak','lock'),
                                   tests=cases.TESTS, observations=[item])
            # Only a reviewed protocol gives evidence (docs/experiment-protocols.md). The result names each supplied observation.
            for supplied in (row, dict(row, evidence_id=''), dict(row, origin=None), dict(row, result=None),
                             dict(row, evidence_id=' ')):
                result = diagnose(supplied)
                self.assertEqual((result['excluded'], set(result['close_options'])), ([], {'leak', 'lock', 'other'}))
                self.assertEqual([(gap['test_id'], gap['evidence_id']) for gap in result['observation_gaps']],
                                 [('count handles', supplied['evidence_id'])])
            with self.assertRaisesRegex(ValueError, 'unknown test'):
                diagnose(dict(row, test_id='absent'))
            assumed = diagnose(dict(row, origin='assumption'))
            self.assertEqual((assumed['excluded'], assumed['assumed_observations']), ([], ['count handles']))
            self.assertNotIn('observation_gaps', assumed)

    def test_later_outcome_matches_the_expected_quantity_and_conditions(self):
        from harness.decisions import compare_outcome
        for quantity, unit, other in [('latency','s','duration'),('height','mm','depth'),('load','N','thrust')]:
            observed = dict(quantity=quantity, value=1, unit=unit, conditions='normal')
            def check(data):
                return compare_outcome(dict(observed, direction='at_most'), dict(evidence_id='log', observed=data))['result']
            self.assertEqual(check(observed), 'met')
            self.assertEqual(check(dict(observed,value=1.0000000001)), 'not_met')
            for bad in (dict(observed, quantity=other), dict(observed, quantity=None), dict(observed, conditions='dry'),
                        dict(observed, datum='surface'), dict(observed, uncertainty=0.1)):
                self.assertEqual(check(bad), 'unknown')

    def test_each_case_gives_the_expected_behavior(self):
        for row in cases.run():
            with self.subTest(case=row['name']):
                self.assertTrue(row['passed'], row['error'] or row['statement'])


class CommandTests(unittest.TestCase):
    def run_main(self, rows, before=None):
        rows = [dict(group='g', name=name, statement='s', passed=passed, error=None) for name, passed in rows.items()]
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as folder, patch.object(cases, 'run', return_value=rows), \
                contextlib.redirect_stdout(out):
            arguments = []
            if before is not None:
                file = Path(folder) / 'before.json'
                file.write_text(json.dumps([dict(name=name, passed=passed) for name, passed in before.items()]))
                arguments = ['--compare', str(file)]
            return cases.main(arguments), out.getvalue()

    def test_a_failed_case_gives_exit_code_1_and_its_name(self):
        code, text = self.run_main({'a': True, 'b': False})
        self.assertEqual(code, 1)
        self.assertIn('failed: b - wrong result', text)
        # A case that failed before too is no lost case, and it stays visible with --compare.
        code, text = self.run_main({'a': True, 'b': False}, before={'a': True, 'b': False})
        self.assertEqual(code, 1)
        self.assertIn('failed: b', text)
        self.assertIn('lost: none', text)

    def test_a_removed_case_gives_exit_code_1_and_its_name(self):
        code, text = self.run_main({'a': True}, before={'a': True, 'gone': True})
        self.assertEqual(code, 1)
        self.assertIn('lost: none', text)
        self.assertIn('removed: gone', text)

    def test_equal_passed_cases_give_exit_code_0(self):
        for before in (None, {'a': True}, {'a': False}):
            with self.subTest(before=before):
                self.assertEqual(self.run_main({'a': True}, before)[0], 0)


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
