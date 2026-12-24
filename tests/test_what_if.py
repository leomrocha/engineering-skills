"""What a change adds and removes, and which changes give a goal another status. Every database is new, with invented rows."""
from pathlib import Path
import random
import sys
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'kb'), str(ROOT / 'tests')]
import consult
import explain
import reasoning
from test_consult import rule, seen
from test_consult_fresh import derived, kb, record
from test_evaluation_equality import program
from test_explain import DECIMAL, HOT, LEAK, NOISE, PART, STOP, fid
from test_ontology import AS_OF

GOAL = ['ex:s', 'ex:needs', 'ex:Repair']
BASE = [record('ex:s', 'ex:contains', 'ex:p'), record('ex:p', 'ex:shows', 'ex:Leak')]


def opened(records, rules, observations=None):
    return consult.Case(kb(records, rules, run=False), AS_OF, observations, proofs=True)


def triples(rows):
    return {tuple(row['triple']) for row in rows}


class ChangeTests(unittest.TestCase):
    def test_sixty_changes_equal_a_new_base(self):
        """20 added facts, 20 withdrawn facts, and 20 changes of a fact that an exception names."""
        lost = gained = 0
        for number in range(60):
            records, rules = program(100 + number)
            source = random.Random(number)
            plain = [row for row in records if row['object_kind'] == 'entity' and row['triple'][1] in ('ex:p', 'ex:q')]
            new = record(f'ex:n{source.randint(0, 4)}', source.choice(['ex:p', 'ex:q', 'ex:r', 'ex:over']), f'ex:n{source.randint(0, 4)}')
            if number % 3 == 2:
                new = record(new['triple'][0], source.choice(['ex:r', 'ex:reach']), new['triple'][2])
            add = [] if number % 3 == 1 or new['triple'] in [row['triple'] for row in records] else [new]
            gone = [source.choice(plain)] if number % 3 else []
            with opened(records, rules) as case:
                result = explain.what_if(case, [seen('n', *row['triple']) for row in add], [fid(*row['triple']) for row in gone])
                slow = explain.what_if(case, [seen('n', *row['triple']) for row in add], [fid(*row['triple']) for row in gone], full=True)
            def every(rows):
                return {fid(*row) for row in derived(kb(rows, rules)) if row[1] != 'kb:violates'} | {
                    fid(*row['triple'], row['object_kind'], row.get('datatype'), row.get('language')) for row in rows}
            rest = [row for row in records if row not in gone] + add
            before, after = every(records), every(rest)
            changed = {fid(*row['triple']) for row in (*add, *gone)}
            with self.subTest(number=number):
                self.assertEqual({row['fact_id'] for row in result['gained']} - changed, after - before - changed)
                self.assertEqual({row['fact_id'] for row in result['lost']} - changed, before - after - changed)
                for key in ('conflicts_gained', 'conflicts_lost'):
                    self.assertEqual(result[key], slow[key])
                self.assertEqual(triples(slow['lost']), triples(result['lost']))
            lost, gained = lost + len(result['lost']), gained + len(result['gained'])
        self.assertGreater(lost, 60)
        self.assertGreater(gained, 60)

    def test_only_the_dependents_change_and_the_case_stays(self):
        records = [*BASE, record('ex:t', 'ex:contains', 'ex:q'), record('ex:q', 'ex:shows', 'ex:Noise')]
        with opened(records, [LEAK, NOISE, PART]) as case:
            known = set(case.run.known)
            self.assertEqual(case.without({fid('ex:p', 'ex:shows', 'ex:Leak')}),
                             {fid('ex:p', 'ex:shows', 'ex:Leak'), fid('ex:p', 'ex:needs', 'ex:Repair'), fid(*GOAL)})
            result = explain.what_if(case, withdraw=[fid('ex:p', 'ex:shows', 'ex:Leak')])
            self.assertEqual(triples(result['lost']), {('ex:p', 'ex:needs', 'ex:Repair'), tuple(GOAL)})
            self.assertEqual({row[0] for row in case.db.execute('SELECT fact_id FROM active_fact')}, known)
            self.assertEqual(explain.answer(case, ['ex:t', 'ex:needs', 'ex:Repair'])['status'], 'holds')
            self.assertEqual(explain.what_if(case, withdraw=[fid('ex:p', 'ex:shows', 'ex:Leak')]), result)

    def test_a_circle_of_conclusions_falls_with_its_ground(self):
        """The two rules prove each other. A deletion of the users only would keep both facts."""
        rules = [rule('a', [['?x', 'ex:p', '?y']], ['?x', 'ex:q', '?y']), rule('b', [['?x', 'ex:q', '?y']], ['?x', 'ex:p', '?y']),
                 rule('c', [['?x', 'ex:given', '?y']], ['?x', 'ex:p', '?y'])]
        with opened([record('ex:a', 'ex:given', 'ex:b')], rules) as case:
            result = explain.what_if(case, withdraw=[fid('ex:a', 'ex:given', 'ex:b')])
            self.assertEqual(triples(result['lost']), {('ex:a', 'ex:p', 'ex:b'), ('ex:a', 'ex:q', 'ex:b')})

    def test_a_withdrawn_assertion_that_a_rule_concludes_stays(self):
        with opened([*BASE, record('ex:p', 'ex:needs', 'ex:Repair')], [LEAK, PART]) as case:
            result = explain.what_if(case, withdraw=[fid('ex:p', 'ex:needs', 'ex:Repair')])
            self.assertEqual((result['lost'], result['gained']), ([], []))

    def test_a_withdrawn_exception_gives_the_conclusion_back(self):
        records = [record('ex:a', 'ex:runs', 'ex:Load'), record('ex:a', 'ex:has', 'ex:Permit'), record('ex:a', 'ex:temperature', '90', datatype=DECIMAL)]
        with opened(records, [HOT, STOP]) as case:
            result = explain.what_if(case, withdraw=[fid('ex:a', 'ex:has', 'ex:Permit')])
            self.assertEqual([(row['triple'], row['rule_id']) for row in result['gained']], [(['ex:a', 'ex:needs', 'ex:Stop'], 'kb:stop')])

    def test_a_conflict_appears_and_ends(self):
        one, seven = record('ex:size', 'rdf:type', 'owl:FunctionalProperty'), record('ex:a', 'ex:size', '7', datatype=DECIMAL)
        nine = dict(id='n', triple=['ex:a', 'ex:size', '9'], kind='literal', datatype=DECIMAL, origin='log', evidence_id='e')
        with opened([one, seven], []) as case:
            result = explain.what_if(case, [nine])
            self.assertEqual([(row['property'], len(row['values'])) for row in result['conflicts_gained']], [('ex:size', 2)])
        with opened([one, seven], [], [nine]) as case:
            result = explain.what_if(case, withdraw=[reasoning.fact_id('ex:a', 'ex:size', '9', 'literal', DECIMAL, None)])
            self.assertEqual((len(result['conflicts_lost']), result['conflicts_gained']), (1, []))

    def test_a_faulty_change_is_refused_and_the_case_stays(self):
        with opened(BASE, [LEAK, PART]) as case:
            for change in (dict(withdraw=['fact-unknown']), dict(withdraw=[fid(*GOAL)]), dict(add=[dict(id='x', triple=['a', 'b'])])):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    explain.what_if(case, **change)
            self.assertEqual(explain.answer(case, GOAL)['status'], 'holds')
        with consult.Case(kb(BASE, [LEAK, PART]), AS_OF) as case, self.assertRaisesRegex(ValueError, 'proofs'):
            explain.what_if(case, withdraw=[fid('ex:p', 'ex:shows', 'ex:Leak')])


class WhatChangesTests(unittest.TestCase):
    def changes(self, records, rules, goal, observations=None, **fields):
        with opened(records, rules, observations) as case:
            result = explain.what_changes(case, goal, **fields)
            # Each result passes a derivation from the assertions.
            for row in result['changes']:
                tried = explain._observations([[*triple, 'literal', DECIMAL] if triple[2][0].isdigit() else triple for triple in row.get('tried', row['add'])])
                with case.change(tried, [item['fact_id'] for item in row['withdraw']], full=True) as trial:
                    self.assertEqual(trial.holds(goal), row['result'] == 'holds')
        return result

    def test_each_fact_of_the_only_proof(self):
        result = self.changes(BASE, [LEAK, PART], GOAL)
        self.assertEqual({tuple(row['withdraw'][0]['triple']) for row in result['changes']}, {tuple(row['triple']) for row in BASE})

    def test_two_proofs_need_a_pair(self):
        result = self.changes([*BASE, record('ex:p', 'ex:shows', 'ex:Noise')], [LEAK, NOISE], ['ex:p', 'ex:needs', 'ex:Repair'])
        change, = result['changes']
        self.assertEqual({item['triple'][2] for item in change['withdraw']}, {'ex:Leak', 'ex:Noise'})

    def test_three_and_four_proofs_need_a_set_of_that_size(self):
        for count in (3, 4):
            names = [f'ex:Sign{i}' for i in range(count)]
            rules = [rule(f'r{i}', [['?x', 'ex:shows', name]], ['?x', 'ex:needs', 'ex:Repair']) for i, name in enumerate(names)]
            result = self.changes([record('ex:p', 'ex:shows', name) for name in names], rules, ['ex:p', 'ex:needs', 'ex:Repair'])
            self.assertEqual([len(row['withdraw']) for row in result['changes']], [count])

    def test_an_exception_removes_and_restores_a_conclusion(self):
        hot = [record('ex:a', 'ex:runs', 'ex:Load'), record('ex:a', 'ex:temperature', '90', datatype=DECIMAL)]
        goal = ['ex:a', 'ex:needs', 'ex:Stop']
        result = self.changes(hot, [HOT, STOP], goal)
        self.assertIn([['ex:a', 'ex:has', 'ex:Permit']], [row['add'] for row in result['changes']])
        result = self.changes([*hot, record('ex:a', 'ex:has', 'ex:Permit')], [HOT, STOP], goal)
        self.assertEqual([[item['triple'] for item in row['withdraw']] for row in result['changes']], [[['ex:a', 'ex:has', 'ex:Permit']]])

    def test_an_absent_fact_with_a_condition(self):
        result = self.changes([record('ex:a', 'ex:runs', 'ex:Load')], [HOT, STOP], ['ex:a', 'ex:needs', 'ex:Stop'])
        change, = result['changes']
        self.assertEqual((change['add'], change['conditions'], change['result']), ([['ex:a', 'ex:temperature', '?t']], [['?t', '>', 80]], 'holds'))

    def test_the_observations_come_before_the_assertions(self):
        result = self.changes(BASE[1:], [LEAK, PART], ['my:s', 'ex:needs', 'ex:Repair'], [seen('o1', 'my:s', 'ex:contains', 'ex:p')])
        self.assertEqual([row['withdraw'][0].get('observations') for row in result['changes']], [['o1'], None])

    def test_a_goal_of_no_rule_has_no_change(self):
        result = self.changes(BASE, [LEAK], ['ex:s', 'ex:price', 'ex:High'])
        self.assertEqual((result['changes'], result['unconfirmed'], result['search_incomplete']), ([], [], False))

    def test_a_search_with_a_time_limit_continues(self):
        whole = self.changes(BASE, [LEAK, PART], GOAL)
        none = self.changes(BASE, [LEAK, PART], GOAL, seconds=0)
        self.assertEqual((none['search_incomplete'], none['next'], none['changes']), (True, 0, []))
        clock = [0]

        def tick():
            clock[0] += 1
            return clock[0]
        # The search for the sets reads the clock three times before its first result.
        with patch.object(explain.time, 'monotonic', tick):
            first = self.changes(BASE, [LEAK, PART], GOAL, seconds=3)
        self.assertEqual((first['search_incomplete'], first['next'], len(first['changes'])), (True, 1, 1))
        rest = self.changes(BASE, [LEAK, PART], GOAL, after=first['next'])
        self.assertEqual((first['changes'] + rest['changes'], rest['next']), (whole['changes'], None))

    def test_the_time_limit_ends_the_search_for_the_facts_to_withdraw(self):
        """Seventeen proofs with two leaves each give 131,072 smallest sets."""
        rules = [rule(f'r{i}', [['?x', f'ex:a{i}', 'ex:On'], ['?x', f'ex:b{i}', 'ex:On']], ['?x', 'ex:needs', 'ex:Repair']) for i in range(17)]
        records = [record('ex:s', f'ex:{letter}{i}', 'ex:On') for i in range(17) for letter in 'ab']
        with opened(records, rules) as case:
            start = time.process_time()
            result = explain.what_changes(case, GOAL, seconds=.2)
            self.assertLess(time.process_time() - start, 2)
        self.assertEqual((result['search_incomplete'], result['next'], result['changes']), (True, 0, []))

    def test_a_continued_search_repeats_no_change(self):
        body, head = [['?x', 'ex:shows', 'ex:Leak'], ['?x', 'ex:on', 'ex:Yes']], ['?x', 'ex:needs', 'ex:Repair']
        rules = [rule('one', body, head), rule('two', body, head), rule('three', body[:1], head)]
        whole = self.changes([], rules, GOAL)
        found, following = [], 0
        while following is not None:
            page = self.changes([], rules, GOAL, after=following, seconds=0)
            found, following = found + page['changes'], page['next']
        self.assertEqual((len(whole['changes']), found), (2, whole['changes']))


class ChoiceTests(unittest.TestCase):
    def test_each_claim_of_a_conflict_shows_what_needs_it(self):
        records = [record('ex:temperature', 'rdf:type', 'owl:FunctionalProperty'), record('ex:a', 'ex:shows', 'ex:Leak'),
                   *(record('ex:a', 'ex:temperature', value, datatype=DECIMAL) for value in ('20', '90', '95'))]
        db = kb(records, [HOT, LEAK])
        conflict, = reasoning.stored_value_conflicts(db)
        result = reasoning.compare_choices(db, conflict['violation_fact_id'])
        self.assertEqual({row['object']: row['only_here_count'] for row in result['choices']}, {'20': 0, '90': 0, '95': 0})
        self.assertGreaterEqual(result['holds_in_every_choice'], 1)
        db = kb(records[:-1], [HOT, LEAK])
        conflict, = reasoning.stored_value_conflicts(db)
        result = reasoning.compare_choices(db, conflict['violation_fact_id'])
        self.assertEqual({row['object']: row['only_here'] for row in result['choices']}, {'20': [], '90': [['ex:a', 'ex:state', 'ex:Hot']]})
        with self.assertRaisesRegex(ValueError, 'unknown value conflict'):
            reasoning.compare_choices(db, 'fact-x')


if __name__ == '__main__':
    unittest.main()
