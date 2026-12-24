"""The search for the smallest set of absent facts (kb/reasoning.py GapSearch) against its definition."""
from pathlib import Path
import random
import sqlite3
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'kb')]
import reasoning


def base(rows):
    """active_fact with entity facts (three terms) and literal facts (four terms: the datatype)."""
    db = sqlite3.connect(':memory:')
    db.execute('CREATE TEMP TABLE active_fact(fact_id,subject,predicate,object,object_kind,datatype,language)')
    db.executemany('INSERT INTO active_fact VALUES(?,?,?,?,?,?,NULL)', [
        (f'f{i:06}', *row[:3], 'literal' if len(row) == 4 else 'entity', row[3] if len(row) == 4 else None) for i, row in enumerate(rows)])
    db.execute('CREATE INDEX temp.by_subject ON active_fact(subject,predicate)')
    db.execute('CREATE INDEX temp.by_object ON active_fact(predicate,object)')
    return db


def definition(body, rows, bound, filters=()):
    """The smallest count of absent patterns: every pattern is absent or takes each fact in turn."""
    if not body:
        known = [(l, o, r) for l, o, r in filters if not any(str(x).startswith('?') and x not in bound for x in (l, r))]
        return 0 if all((bound.get(l, l) == bound.get(r, r)) == (o == '=') if o in ('=', '<>') else
                        reasoning.number_test(bound.get(l, l), o, bound.get(r, r)) for l, o, r in known) else 99
    best = 1 + definition(body[1:], rows, bound, filters)
    for row in rows:
        found = reasoning.unify(body[0], row, bound)
        if found is not None:
            best = min(best, definition(body[1:], rows, found, filters))
    return best


class GapSearchTests(unittest.TestCase):
    def count(self, body, rows, bound=None, filters=()):
        found = reasoning.smallest_gap(base(rows), body, bound or {}, filters=filters)
        self.assertEqual(len(found[0]) + len(found[1]), len(body))
        return len(found[0])

    def test_random_bodies_equal_the_definition(self):
        source, counts = random.Random(77), set()
        for number in range(150):
            nodes = [f'n{i}' for i in range(4)]
            rows = sorted({(source.choice(nodes), source.choice('pqr'), source.choice(nodes)) for _ in range(source.randint(1, 7))})
            names = ['?a', '?b', '?c', '?d']
            body = [[source.choice(names), source.choice('pqrs'), source.choice(names + nodes[:1])] for _ in range(source.randint(1, 4))]
            used = sorted({t for triple in body for t in triple if t[0] == '?'})
            filters = [[source.choice(used), source.choice(['=', '<>']), source.choice(used)]] if number % 3 == 0 else []
            bound = {used[0]: source.choice(nodes)} if number % 2 else {}
            with self.subTest(number=number, body=body, rows=rows, filters=filters, bound=bound):
                expected = definition(body, rows, bound, filters)
                found = reasoning.smallest_gap(base(rows), body, bound, filters=filters)
                self.assertEqual(found and len(found[0]), None if expected >= 99 else expected)
                counts.add(expected)
        self.assertGreaterEqual(len(counts & {0, 1, 2, 3}), 4)

    def test_the_result_names_facts_that_meet_the_patterns(self):
        rows = [('a', 'part', 'b'), ('b', 'made', 'steel'), ('a', 'part', 'c')]
        body = [['?x', 'part', '?p'], ['?p', 'made', 'steel'], ['?p', 'size', '?s']]
        missing, premises, bound = reasoning.smallest_gap(base(rows), body, {'?x': 'a'})
        self.assertEqual((missing, premises, bound), ([body[2]], ['f000000', 'f000001'], {'?x': 'a', '?p': 'b'}))

    def test_a_condition_between_two_patterns(self):
        rows = [('a', 'low', '5', 'xsd:decimal'), ('a', 'high', '4', 'xsd:decimal'), ('b', 'low', '3', 'xsd:decimal'), ('b', 'high', '4', 'xsd:decimal')]
        body, limit = [['?x', 'low', '?l', 'literal'], ['?x', 'high', '?h', 'literal']], [['?l', '<', '?h']]
        self.assertEqual(self.count(body, rows, {'?x': 'a'}, limit), 1)
        self.assertEqual(self.count(body, rows, {'?x': 'b'}, limit), 0)
        self.assertEqual(self.count(body, rows, {}, limit), 0)

    def test_a_literal_is_no_entity_of_another_pattern(self):
        rows = [('a', 'part', 'b', 'xsd:string'), ('b', 'made', 'steel')]
        self.assertEqual(self.count([['?x', 'part', '?p'], ['?p', 'made', 'steel']], rows), 1)

    def test_a_known_value_that_breaks_a_condition_gives_no_result(self):
        self.assertIsNone(reasoning.smallest_gap(base([]), [['?x', 'p', '?y']], {'?x': 'a'}, filters=[['?x', '<>', 'a']]))

    def test_the_limit_accepts_a_smaller_result_only(self):
        db, body = base([('a', 'p', 'b')]), [['?x', 'p', '?y'], ['?y', 'q', '?z']]
        self.assertIsNone(reasoning.smallest_gap(db, body, {}, limit=[1]))
        self.assertIsNone(reasoning.smallest_gap(db, body, {}, limit=[]))
        self.assertEqual(len(reasoning.smallest_gap(db, body, {}, limit=[1, 2])[0]), 1)

    def test_an_empty_base_misses_every_pattern(self):
        self.assertEqual(self.count([['?x', 'p', '?y'], ['?y', 'q', '?z']], []), 2)

    def test_many_facts_and_independent_patterns_end(self):
        """5,000 facts for each of two patterns without a shared variable, and two patterns that no fact meets."""
        rows = [(f's{i}', p, f'{p}{i}') for i in range(5000) for p in 'pq'] + [(f's{i}', 'hub', 'h') for i in range(5000)]
        start = time.process_time()
        self.assertEqual(self.count([['?a', 'p', '?b'], ['?c', 'q', '?d'], ['?b', 'x', '?e'], ['?d', 'y', '?f']], rows), 2)
        self.assertEqual(self.count([['?a', 'hub', '?h'], ['?c', 'hub', '?h'], ['?d', 'p', '?c']], rows), 1)
        self.assertLess(time.process_time() - start, 20)


if __name__ == '__main__':
    unittest.main()
