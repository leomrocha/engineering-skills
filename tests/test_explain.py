"""Why a goal holds and why it does not hold (kb/explain.py). Every database is new and holds invented rows."""
import json
from pathlib import Path
import random
import subprocess
import sys
import sqlite3
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'kb'), str(ROOT / 'tests')]
import consult
import explain
import reasoning
from test_consult import P, rule, seen
from test_consult_fresh import kb, record
from test_ontology import AS_OF
from test_rule_evaluation import matches

DECIMAL = 'xsd:decimal'
LEAK = rule('leak', [['?x', 'ex:shows', 'ex:Leak']], ['?x', 'ex:needs', 'ex:Repair'])
NOISE = rule('noise', [['?x', 'ex:shows', 'ex:Noise']], ['?x', 'ex:needs', 'ex:Repair'])
PART = rule('part', [['?x', 'ex:contains', '?p'], ['?p', 'ex:needs', 'ex:Repair']], ['?x', 'ex:needs', 'ex:Repair'])
HOT = rule('hot', [['?x', 'ex:temperature', '?t', 'literal']], ['?x', 'ex:state', 'ex:Hot'], filters=[['?t', '>', 80]])
STOP = rule('stop', [['?x', 'ex:state', 'ex:Hot'], ['?x', 'ex:runs', 'ex:Load']], ['?x', 'ex:needs', 'ex:Stop'],
            [[['?x', 'ex:has', 'ex:Permit']]])


def answer(records, rules, goal, observations=()):
    with consult.Case(kb(records, rules, run=False), AS_OF, list(observations) or None, proofs=True) as case:
        return explain.answer(case, goal)


def fid(*terms):
    return reasoning.fact_id(*terms)


class WhyTests(unittest.TestCase):
    def test_each_proof_of_a_fact_is_shown_down_to_the_sources(self):
        result = answer([record('ex:s', 'ex:contains', 'ex:p'), record('ex:p', 'ex:shows', 'ex:Leak'), record('ex:p', 'ex:shows', 'ex:Noise')],
                        [LEAK, NOISE, PART], ['ex:s', 'ex:needs', 'ex:Repair'])
        self.assertEqual((result['status'], result['final_decision'], result['search_incomplete']), ('holds', 'owner', False))
        self.assertEqual([(row['rule_id'], row['height'], row['passage_id']) for row in result['why']], [('kb:part', 2, P)])
        middle = result['facts'][fid('ex:p', 'ex:needs', 'ex:Repair')]
        self.assertEqual([row['rule_id'] for row in middle['derivations']], ['kb:leak', 'kb:noise'])
        self.assertEqual({row['passage_id'] for row in result['facts'].values() if not row['derivations']}, {P})
        self.assertEqual((result['source_documents'], len(result['documents'])), (1, 1))

    def test_a_circle_is_no_proof(self):
        rules = [rule('a', [['?x', 'ex:p', '?y']], ['?x', 'ex:q', '?y']), rule('b', [['?x', 'ex:q', '?y']], ['?x', 'ex:p', '?y']),
                 rule('c', [['?x', 'ex:given', '?y']], ['?x', 'ex:p', '?y'])]
        result = answer([record('ex:a', 'ex:given', 'ex:b')], rules, ['ex:a', 'ex:p', 'ex:b'])
        self.assertEqual([row['rule_id'] for row in result['why']], ['kb:c'])
        result = answer([record('ex:a', 'ex:p', 'ex:b')], rules, ['ex:a', 'ex:p', 'ex:b'])
        self.assertEqual((result['status'], result['why']), ('holds', []))
        self.assertEqual(result['facts'][result['fact_ids'][0]]['passage_id'], P)

    def test_a_longer_proof_with_a_higher_premise_stays(self):
        rules = [rule('short', [['?x', 'ex:a', '?y']], ['?x', 'ex:goal', '?y']), rule('one', [['?x', 'ex:b', '?y']], ['?x', 'ex:c', '?y']),
                 rule('two', [['?x', 'ex:c', '?y']], ['?x', 'ex:d', '?y']), rule('long', [['?x', 'ex:d', '?y']], ['?x', 'ex:goal', '?y'])]
        result = answer([record('ex:s', 'ex:a', 'ex:o'), record('ex:s', 'ex:b', 'ex:o')], rules, ['ex:s', 'ex:goal', 'ex:o'])
        self.assertEqual([(row['rule_id'], row['height']) for row in result['why']], [('kb:short', 1), ('kb:long', 3)])

    def test_a_proof_without_an_assumption_comes_first(self):
        case = [seen('guess', 'my:p', 'ex:shows', 'ex:Leak', origin='assumption', evidence_id=None), seen('test', 'my:p', 'ex:shows', 'ex:Noise')]
        result = answer([], [LEAK, NOISE], ['my:p', 'ex:needs', 'ex:Repair'], case)
        self.assertEqual([(row['rule_id'], row['assumptions']) for row in result['why']], [('kb:noise', []), ('kb:leak', ['guess'])])
        self.assertEqual(result['facts'][fid('my:p', 'ex:shows', 'ex:Noise')]['observations'], ['test'])

    def test_a_disputed_value_makes_the_conclusion_contested(self):
        one = record('ex:temperature', 'rdf:type', 'owl:FunctionalProperty')
        two = [record('ex:a', 'ex:temperature', value, datatype=DECIMAL) for value in ('90', '20')]
        result = answer([one, *two], [HOT], ['ex:a', 'ex:state', 'ex:Hot'])
        self.assertEqual(result['status'], 'contested')
        claim, = result['claims']
        self.assertEqual((claim['status'], sorted((v['triple'][2], v['passage_id']) for v in claim['values'])), ('conflict', [('20', P), ('90', P)]))
        # A second proof uses no disputed value: the goal holds, and the claims stay visible.
        other = rule('seen', [['?x', 'ex:glows', 'ex:Red']], ['?x', 'ex:state', 'ex:Hot'])
        result = answer([one, *two, record('ex:a', 'ex:glows', 'ex:Red')], [HOT, other], ['ex:a', 'ex:state', 'ex:Hot'])
        self.assertEqual((result['status'], len(result['claims'])), ('holds', 1))

    def test_the_text_joins_the_owl_steps(self):
        records = [record('ex:a', 'rdf:type', 'ex:A'), record('ex:A', 'rdfs:subClassOf', 'ex:B'), record('ex:B', 'rdfs:subClassOf', 'ex:C')]
        rules = [rule('c', [['?x', 'rdf:type', 'ex:C']], ['?x', 'ex:needs', 'ex:Test'])]
        result = answer(records, rules, ['ex:a', 'ex:needs', 'ex:Test'])
        text = explain.as_text(result)
        self.assertIn('ex:a ex:needs ex:Test: holds', text)
        self.assertIn('owl2rl steps)', text)
        self.assertNotIn('[owl2rl:', text)
        self.assertTrue(any(row['rule_id'].startswith('owl2rl:') for fact in result['facts'].values() for row in fact['derivations']))

    def test_random_goals_show_every_proof_without_a_circle(self):
        """For each fact, the shown proofs are the matches of the rule bodies whose premises hold without the fact."""
        source, several = random.Random(311), 0
        for number in range(25):
            nodes = [f'ex:n{i}' for i in range(4)]
            base = {(source.choice(nodes), source.choice(['ex:p', 'ex:q']), source.choice(nodes)) for _ in range(6)}
            parts = []
            for _ in range(5):
                body = [[source.choice(['?a', '?b']), source.choice(['ex:p', 'ex:q', 'ex:r']), source.choice(['?a', '?b', '?c'])] for _ in range(source.randint(1, 2))]
                used = sorted({t for triple in body for t in triple if t[0] == '?'})
                parts.append((body, [source.choice(used), source.choice(['ex:p', 'ex:r']), source.choice(used)]))

            def closed(without=None):
                known = {t for t in base if t != without}
                while True:
                    new = {tuple(b.get(t, t) for t in head) for body, head in parts for b in matches(body, known, {})} - known - {without}
                    if not new:
                        return known
                    known |= new
            every = closed()
            with consult.Case(kb([record(*t) for t in sorted(base)], [rule(f'r{i}', *part) for i, part in enumerate(parts)], run=False), AS_OF, proofs=True) as case:
                for goal in sorted(every):
                    rest = closed(goal)
                    expected = {(f'kb:r{i}', tuple(fid(*[b.get(t, t) for t in triple]) for triple in body)) for i, (body, head) in enumerate(parts)
                                for b in matches(body, rest, {}) if tuple(b.get(t, t) for t in head) == goal}
                    found = {(row['rule_id'], tuple(row['premises'])) for row in explain.answer(case, goal)['why']}
                    several += len(found) > 1
                    with self.subTest(number=number, goal=goal):
                        self.assertEqual(found, expected)
        self.assertGreater(several, 40)


class WhyNotTests(unittest.TestCase):
    LOAD = record('ex:a', 'ex:runs', 'ex:Load')

    def reasons(self, records, rules, goal, rule_id):
        result = answer(records, rules, goal)
        self.assertEqual((result['status'], result['why']), ('does_not_hold', []))
        return next(row for row in result['why_not'] if row['rule_id'] == rule_id)

    def test_an_absent_fact_over_two_rules(self):
        row = self.reasons([self.LOAD], [HOT, STOP], ['ex:a', 'ex:needs', 'ex:Stop'], 'kb:stop')
        self.assertEqual([(r['kind'], r['triple']) for r in row['reasons']], [('missing_fact', ['ex:a', 'ex:state', 'ex:Hot'])])
        self.assertEqual(row['ask'], [['ex:a', 'ex:temperature', '?t', 'literal']])
        self.assertEqual(row['premises'], [fid('ex:a', 'ex:runs', 'ex:Load')])

    def test_a_value_that_breaks_the_condition_is_named(self):
        row = self.reasons([record('ex:a', 'ex:temperature', '20', datatype=DECIMAL)], [HOT], ['ex:a', 'ex:state', 'ex:Hot'], 'kb:hot')
        reason, = row['reasons']
        self.assertEqual((reason['kind'], [f['value'] for f in reason['found']], reason['limit']), ('condition', ['20'], [['?t', '>', 80]]))

    def test_a_met_exception_names_its_fact(self):
        hot = record('ex:a', 'ex:temperature', '90', datatype=DECIMAL)
        permit = record('ex:a', 'ex:has', 'ex:Permit')
        row = self.reasons([self.LOAD, hot, permit], [HOT, STOP], ['ex:a', 'ex:needs', 'ex:Stop'], 'kb:stop')
        self.assertEqual(row['reasons'], [dict(kind='exception_met', triples=[['ex:a', 'ex:has', 'ex:Permit']], fact_ids=[fid('ex:a', 'ex:has', 'ex:Permit')])])
        # An absent fact and a met exception are both named.
        row = self.reasons([self.LOAD, permit], [HOT, STOP], ['ex:a', 'ex:needs', 'ex:Stop'], 'kb:stop')
        self.assertEqual([r['kind'] for r in row['reasons']], ['missing_fact', 'exception_met'])

    def test_each_blocked_match_gives_its_exception(self):
        care = rule('care', [['?x', 'ex:contains', '?p']], ['?x', 'ex:needs', 'ex:Care'], [[['?p', 'ex:is', 'ex:Sealed']]])
        records = [record('ex:s', 'ex:contains', p) for p in ('ex:p1', 'ex:p2')] + [record(p, 'ex:is', 'ex:Sealed') for p in ('ex:p1', 'ex:p2')]
        row = self.reasons(records, [care], ['ex:s', 'ex:needs', 'ex:Care'], 'kb:care')
        self.assertEqual(sorted(r['triples'][0][0] for r in row['reasons']), ['ex:p1', 'ex:p2'])
        self.assertEqual(answer(records[:3], [care], ['ex:s', 'ex:needs', 'ex:Care'])['status'], 'holds')

    def test_a_rule_that_did_not_run_is_named(self):
        loop = rule('loop', [['?x', 'ex:p', '?y']], ['?x', 'ex:q', '?y'], [[['?x', 'ex:q', '?y']]])
        row = self.reasons([record('ex:a', 'ex:p', 'ex:b')], [loop], ['ex:a', 'ex:q', 'ex:b'], 'kb:loop')
        self.assertEqual(row['reasons'][0]['kind'], 'rule_left_out')
        self.assertIn('kb:loop negates ex:q', row['reasons'][0]['problems'][0])

    def test_a_subclass_gives_the_class_to_ask_for(self):
        records = [record('ex:Pump', 'rdfs:subClassOf', 'ex:Machine'), record('ex:Fan', 'rdfs:subClassOf', 'ex:Machine')]
        result = answer(records, [], ['my:x', 'rdf:type', 'ex:Machine'])
        asks = [row['ask'][0][:3] for row in result['why_not'] if row['rule_id'] == 'owl2rl:cax-sco']
        self.assertEqual(sorted(asks), [['my:x', 'rdf:type', 'ex:Fan'], ['my:x', 'rdf:type', 'ex:Pump']])
        self.assertEqual(result['unknown_terms'], ['my:x', 'rdf:type'])

    def test_a_goal_of_no_rule_has_an_empty_list(self):
        result = answer([self.LOAD], [HOT], ['ex:a', 'ex:price', 'ex:High'])
        self.assertEqual((result['status'], result['why_not'], result['search_incomplete']), ('does_not_hold', [], False))

    def test_an_incomplete_goal_is_refused(self):
        for goal in (['ex:a', 'ex:b'], ['ex:a', 'ex:b', '?x'], ['ex:a', '', 'ex:c'], ['ex:a', 'ex:b', 7]):
            with self.subTest(goal=goal), self.assertRaisesRegex(ValueError, 'a goal is'):
                answer([], [], goal)

    def test_no_absent_fact_is_stored(self):
        """Random goals: a missing fact is not in the closure, and the goal follows from no rule."""
        source, asked = random.Random(8), 0
        for number in range(15):
            nodes = [f'ex:n{i}' for i in range(4)]
            base = {(source.choice(nodes), source.choice(['ex:p', 'ex:q']), source.choice(nodes)) for _ in range(6)}
            rules = [rule('r1', [['?a', 'ex:p', '?b'], ['?b', 'ex:q', '?c']], ['?a', 'ex:r', '?c']), rule('r2', [['?a', 'ex:r', '?b'], ['?b', 'ex:p', '?a']], ['?a', 'ex:s', '?b'], [[['?a', 'ex:q', '?b']]])]
            with consult.Case(kb([record(*t) for t in sorted(base)], rules, run=False), AS_OF, proofs=True) as case:
                known = {tuple(case.terms(f)[:3]) for f in case.run.known}
                for goal in [(a, 'ex:s', b) for a in nodes for b in nodes]:
                    result = explain.answer(case, goal)
                    self.assertEqual(result['status'] == 'holds', goal in known)
                    for row in result['why_not']:
                        self.assertTrue(row['reasons'])
                        for reason in row['reasons']:
                            if reason['kind'] == 'missing_fact':
                                asked += 1
                                self.assertNotIn(tuple(reason['triple']), known)
        self.assertGreater(asked, 100)


class CommandTests(unittest.TestCase):
    def test_the_commands_read_a_file_and_leave_it_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            path, case = Path(folder).resolve() / 'base.sqlite3', Path(folder).resolve() / 'case.json'
            source = kb([record('ex:p', 'ex:shows', 'ex:Leak')], [LEAK, PART])
            with sqlite3.connect(path) as target:
                source.backup(target)
            target.close()
            case.write_text(json.dumps(dict(observations=[seen('o1', 'my:s', 'ex:contains', 'ex:p')])))
            before = path.read_bytes()

            def run(*arguments):
                done = subprocess.run([sys.executable, '-B', ROOT / 'kb/ontology.py', '--db', path, '--as-of', AS_OF, *arguments],
                                      capture_output=True, text=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stderr)
                return json.loads(done.stdout)

            goal = ['my:s', 'ex:needs', 'ex:Repair']
            result = run('answer', *goal, '--observations', case, '--text')
            self.assertEqual((result['status'], result['why'][0]['rule_id']), ('holds', 'kb:part'))
            self.assertIn('my:s ex:needs ex:Repair', result['text'])
            self.assertEqual(run('answer', *goal)['status'], 'does_not_hold')
            leak = fid('ex:p', 'ex:shows', 'ex:Leak')
            result = run('what-if', '--observations', case, '--withdraw', leak)
            self.assertEqual({tuple(row['triple']) for row in result['lost']}, {tuple(goal), ('ex:p', 'ex:needs', 'ex:Repair')})
            result = run('what-changes', *goal, '--observations', case)
            self.assertEqual({row['withdraw'][0]['fact_id'] for row in result['changes']}, {leak, fid('my:s', 'ex:contains', 'ex:p')})
            self.assertEqual(path.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
