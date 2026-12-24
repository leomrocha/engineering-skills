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


class DateTests(unittest.TestCase):
    """Statements and rules outside their validity dates, and the stored state of a goal."""
    GOAL = ['ex:p', 'ex:needs', 'ex:Repair']
    SHORT = record('ex:p', 'ex:shows', 'ex:Leak', valid_from='2026-02-01', valid_until='2026-09-01')

    def at(self, day, records, rules, goal=GOAL, today=AS_OF, run=None, observations=None):
        db = kb(records, rules, run=False)
        if run:
            reasoning.reason(db, run)
        with consult.Case(db, day, observations, proofs=True) as case:
            return explain.answer(case, goal, today)

    def test_the_end_date_is_the_first_day_without_the_statement(self):
        for day, status in (('2026-01-31', 'does_not_hold'), ('2026-02-01', 'holds'), ('2026-08-31', 'holds'),
                            ('2026-09-01', 'does_not_hold'), ('2026-09-02', 'does_not_hold')):
            with self.subTest(day=day):
                result = self.at(day, [self.SHORT], [LEAK])
                self.assertEqual(result['status'], status)
                if status == 'holds':
                    leaf = result['facts'][fid('ex:p', 'ex:shows', 'ex:Leak')]
                    self.assertEqual((leaf['valid_from'], leaf['valid_until']), ('2026-02-01', '2026-09-01'))
                else:
                    self.assertEqual(result['why_not'][0]['reasons'], [dict(kind='missing_fact', triple=['ex:p', 'ex:shows', 'ex:Leak'], ended=[
                        dict(fact_id=fid('ex:p', 'ex:shows', 'ex:Leak'), triple=['ex:p', 'ex:shows', 'ex:Leak'], valid_from='2026-02-01',
                             valid_until='2026-09-01', passage_id=P)])])

    def test_an_answer_of_an_earlier_date_names_what_ended_since(self):
        old = rule('leak', LEAK['body'], LEAK['head'], valid_until='2026-10-01')
        for today, names in (('2026-08-31', []), ('2026-09-01', [fid('ex:p', 'ex:shows', 'ex:Leak')]), ('2026-10-01', [fid('ex:p', 'ex:shows', 'ex:Leak'), 'kb:leak'])):
            with self.subTest(today=today):
                result = self.at('2026-06-01', [self.SHORT], [old], today=today)
                self.assertEqual((result['status'], [row.get('fact_id') or row['rule_id'] for row in result['ended']]), ('holds', names))
        self.assertIn('ended on 2026-09-01: ex:p ex:shows ex:Leak', explain.as_text(result))
        # An observation of the task shows the fact today.
        result = self.at('2026-06-01', [self.SHORT], [LEAK], observations=[seen('o1', 'ex:p', 'ex:shows', 'ex:Leak')])
        self.assertEqual((result['status'], result['ended']), ('holds', []))

    def test_an_ended_statement_below_another_rule_is_named(self):
        hot = record('ex:a', 'ex:temperature', '90', datatype=DECIMAL, valid_until='2026-09-01')
        result = self.at(AS_OF, [record('ex:a', 'ex:runs', 'ex:Load'), hot], [HOT, STOP], ['ex:a', 'ex:needs', 'ex:Stop'])
        reason, = result['why_not'][0]['reasons']
        self.assertEqual((reason['triple'], [row['triple'] for row in reason['ended']]),
                         (['ex:a', 'ex:state', 'ex:Hot'], [['ex:a', 'ex:temperature', '90']]))
        self.assertIn('outside its dates: ex:a ex:temperature 90', explain.as_text(result))

    def test_only_a_matching_ended_statement_is_named(self):
        others = [record('ex:q', 'ex:shows', 'ex:Leak', valid_until='2026-09-01'), record('ex:p', 'ex:shows', 'ex:Noise', valid_until='2026-09-01')]
        self.assertNotIn('ended', self.at(AS_OF, others, [LEAK])['why_not'][0]['reasons'][0])
        # A rule derives the ended statement again, so it is no ended statement at this date.
        again = rule('again', [['?x', 'ex:drips', 'ex:Oil']], ['?x', 'ex:shows', 'ex:Leak'])
        result = self.at(AS_OF, [self.SHORT, record('ex:p', 'ex:drips', 'ex:Oil')], [LEAK, again])
        self.assertEqual((result['status'], result['ended']), ('holds', []))
        self.assertNotIn('valid_until', result['facts'][fid('ex:p', 'ex:shows', 'ex:Leak')])

    def test_a_goal_that_is_a_statement_outside_its_dates_is_named(self):
        for terms, dates, agrees in ((('me:crane', 'me:releasedFor', 'me:Lift'), dict(valid_until='2026-09-01'), False),
                                     (('sw:api', 'sw:approvedBy', 'sw:Board'), dict(valid_from='2026-02-01', valid_until=AS_OF), False),
                                     (('el:panel', 'el:ratedFor', 'el:Outdoor'), dict(valid_from='2027-02-01'), True)):
            with self.subTest(terms=terms):
                result = self.at(AS_OF, [record(*terms, **dates)], [], list(terms), run='2026-06-01')
                row = dict(dict(fact_id=fid(*terms), triple=list(terms), valid_from=None, valid_until=None, passage_id=P), **dates)
                self.assertEqual((result['status'], result['outside_dates'], result['unknown_terms'], result['stored']['agrees']),
                                 ('does_not_hold', [row], [], agrees))
                self.assertIn(f"outside its dates: {' '.join(terms)} [{P}] {row['valid_from']} to {row['valid_until']}", explain.as_text(result))
        # Another triple with the same predicate gives no row, and only the term without a record is unknown.
        result = self.at(AS_OF, [self.SHORT], [], ['ex:p', 'ex:shows', 'ex:Smoke'])
        self.assertEqual((result['outside_dates'], result['unknown_terms']), ([], ['ex:Smoke']))
        # A goal that holds through a rule or an observation has no row.
        again = rule('again', [['?x', 'ex:drips', 'ex:Oil']], ['?x', 'ex:shows', 'ex:Leak'])
        for more in (dict(records=[self.SHORT, record('ex:p', 'ex:drips', 'ex:Oil')], rules=[again]),
                     dict(records=[self.SHORT], rules=[], observations=[seen('o1', 'ex:p', 'ex:shows', 'ex:Leak')])):
            result = self.at(AS_OF, goal=['ex:p', 'ex:shows', 'ex:Leak'], **more)
            self.assertEqual((result['status'], result['outside_dates']), ('holds', []))

    def test_an_ended_value_that_breaks_the_condition_is_not_named(self):
        def named(rules, goal, *values, predicate='ex:temperature'):
            records = [record('ex:a', predicate, value, datatype=datatype, valid_until='2026-09-01') for value, datatype in values]
            reason, = self.at(AS_OF, records, rules, goal)['why_not'][0]['reasons']
            self.assertEqual(reason['kind'], 'missing_fact')
            return [row['triple'][2] for row in reason.get('ended', ())]
        hot = ['ex:a', 'ex:state', 'ex:Hot']
        self.assertEqual(named([HOT], hot, ('20', DECIMAL)), [])
        self.assertEqual(named([HOT], hot, ('80', DECIMAL)), [])
        self.assertEqual(named([HOT], hot, ('80.1', DECIMAL)), ['80.1'])
        self.assertEqual(named([HOT], hot, ('90', 'xsd:string')), [])
        # The condition goes with the value through a rule that names it with another variable.
        raw = rule('raw', [['?t', 'ex:reads', '?x', 'literal']], ['?t', 'ex:temperature', '?x', 'literal'])
        self.assertEqual(sorted(named([HOT, raw], hot, ('20', DECIMAL), ('95', DECIMAL), predicate='ex:reads')), ['95'])
        # A rule below the goal has its own condition.
        self.assertEqual(named([rule('halt', [['?x', 'ex:state', 'ex:Hot']], ['?x', 'ex:needs', 'ex:Stop']), HOT],
                               ['ex:a', 'ex:needs', 'ex:Stop'], ('20', DECIMAL), ('90', DECIMAL)), ['90'])

    def test_rules_that_did_not_run_are_listed_and_conclude_nothing(self):
        body = LEAK['body'], LEAK['head']
        rules = [rule('withdrawn', *body, status='withdrawn'), rule('expired', *body, valid_until=AS_OF), rule('later', *body, valid_from='2027-01-01'),
                 rule('new', *body, version=1), rule('new', [['?x', 'ex:drips', 'ex:Oil']], LEAK['head'], version=2),
                 rule('other', LEAK['body'], ['?x', 'ex:needs', 'ex:Paint'], status='withdrawn')]
        result = self.at(AS_OF, [record('ex:p', 'ex:shows', 'ex:Leak')], rules)
        self.assertEqual([(row['rule_id'], row['version'], row['status']) for row in result['inactive_rules']],
                         [('kb:expired', 1, 'active'), ('kb:later', 1, 'active'), ('kb:new', 1, 'active'), ('kb:withdrawn', 1, 'withdrawn')])
        self.assertEqual((result['status'], [row['rule_id'] for row in result['why_not']]), ('does_not_hold', ['kb:new']))

    def test_the_stored_state_is_compared_and_never_read(self):
        result = self.at(AS_OF, [self.SHORT], [LEAK], run='2026-06-01')
        self.assertEqual((result['status'], result['stored']), ('does_not_hold', dict(as_of='2026-06-01', holds=True, agrees=False)))
        result = self.at(AS_OF, [self.SHORT], [LEAK], run=AS_OF)
        self.assertEqual(result['stored'], dict(as_of=AS_OF, holds=False, agrees=True))
        result = self.at(AS_OF, [], [LEAK], run=AS_OF, observations=[seen('o1', 'ex:p', 'ex:shows', 'ex:Leak')])
        self.assertEqual((result['status'], result['stored']['agrees']), ('holds', False))
        self.assertIsNone(self.at(AS_OF, [self.SHORT], [LEAK])['stored'])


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
