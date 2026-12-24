"""A consultation against fresh reasoning over the same facts. Every database is new and holds invented rows.

Fresh reasoning: a new database holds the observations as asserted facts, and the step reason derives everything."""
import json
from pathlib import Path
import random
import sqlite3
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'kb'), str(ROOT / 'tests')]
import consult
import ontology
import reasoning
from test_consult import P, rule, seen
from test_ontology import AS_OF, new_db

INTEGER = 'xsd:integer'


def record(*terms, datatype=None, language=None, **fields):
    literal = datatype or language
    return dict(dict(triple=list(terms), object_kind='literal' if literal else 'entity', passage_id=P),
                **({key: value for key, value in (('datatype', datatype), ('language', language)) if value}), **fields)


_EMPTY = []


def empty_db():
    """A new database with the OWL 2 RL rules. The first call builds it, and each call gives its own rows."""
    if not _EMPTY:
        _EMPTY.append(new_db())
    db = sqlite3.connect(':memory:')
    _EMPTY[0].backup(db)
    db.execute('PRAGMA foreign_keys=ON')
    ontology.use_as_of(db, AS_OF)
    return db


def kb(records, rules=(), run=True):
    db = empty_db()
    ontology.load(db, dict(rules=json.loads(json.dumps(list(rules))), facts=json.loads(json.dumps(list(records)))))
    if run:
        reasoning.reason(db, AS_OF, leave_out_unstratified=True)
    db.commit()
    return db


def derived(db):
    """The derived facts, and the assertions that are active through a rule only."""
    return {tuple(row) for row in db.execute(
        'SELECT subject,predicate,object,object_kind,datatype,language FROM kb_fact JOIN kb_fact_trace USING(fact_id)')}


class FreshReasoningTests(unittest.TestCase):
    def compare(self, records, rules, observations, db=None):
        """The conclusions of the consultation are the facts that only the base with the observations derives."""
        db = db or kb(records, rules)
        result = consult.consult(db, observations, AS_OF)
        added = [record(*row['triple'], datatype=row.get('datatype'), language=row.get('language')) for row in observations]
        before, after = derived(kb(records, rules)), derived(kb([*records, *added], rules))
        # A fact can hold in both bases with an observation as its only ground, when a rule with an exception changes.
        conclusions = {tuple(row['triple']) for row in result['conclusions'] + result['checks']}
        conclusions |= {(row['subject'], 'kb:violates', row['property']) for row in result['contradictions']}
        conclusions |= {(row['subjects'][0], 'kb:possibleSameAs', row['subjects'][1]) for row in result['possible_identities']}
        given = {tuple(row['triple']) for row in observations}
        expected = {(s, p, o.split('#')[1] if p == 'kb:violates' and '#' in o else o) for s, p, o, *_ in after - before}
        self.assertEqual(conclusions - given, expected - given)
        # The base holds no stale run in these cases, so withdrawn names what the observations remove.
        gone = {tuple(row['triple']) for row in result['withdrawn']}
        self.assertEqual(gone, {row[:3] for row in before - after if row[1] != 'kb:violates'} - given)
        return result, after

    LEAK = [rule('leak', [['?x', 'ex:shows', 'ex:Leak']], ['?x', 'ex:needs', 'ex:Repair']),
            rule('part', [['?x', 'ex:contains', '?p'], ['?p', 'ex:needs', 'ex:Repair']], ['?x', 'ex:needs', 'ex:Repair'])]
    IN = seen('in', 'my:s', 'ex:contains', 'ex:pump')

    def test_a_premise_changed_without_a_change_of_the_date(self):
        for change, records in (
                ("UPDATE kb_fact SET object='ex:Dust' WHERE predicate='ex:shows'", [record('ex:pump', 'ex:shows', 'ex:Dust')]),
                ("DELETE FROM kb_fact WHERE predicate='ex:shows'", []),
                ("UPDATE kb_fact SET subject='ex:valve' WHERE predicate='ex:shows'", [record('ex:valve', 'ex:shows', 'ex:Leak')])):
            with self.subTest(change=change):
                db = kb([record('ex:pump', 'ex:shows', 'ex:Leak')], self.LEAK)
                db.execute('PRAGMA foreign_keys=OFF')
                db.execute(change)
                db.commit()
                result = consult.consult(db, [self.IN], AS_OF)
                fresh = consult.consult(kb(records, self.LEAK), [self.IN], AS_OF)
                self.assertEqual([row['triple'] for row in result['conclusions']], [row['triple'] for row in fresh['conclusions']])

    def test_a_changed_exception_changes_the_conclusion(self):
        body, head = [['?x', 'rdf:type', 'ex:Pump']], ['?x', 'ex:needs', 'ex:Test']
        first = rule('test', body, head, [[['?x', 'ex:has', 'ex:Seal']]], valid_from='2000-01-01')
        second = rule('test', body, head, [[['?x', 'ex:has', 'ex:Report']]], version=2, valid_from='2001-01-01')
        case = [seen('o1', 'my:p', 'rdf:type', 'ex:Pump'), seen('o2', 'my:p', 'ex:has', 'ex:Seal')]
        self.assertEqual(self.compare([], [first], case)[0]['conclusions'], [])
        db = kb([], [first])
        ontology.load(db, dict(rules=json.loads(json.dumps([second]))))
        db.commit()
        result, _ = self.compare([], [first, second], case, db)
        self.assertEqual([(row['rule_id'], row['version']) for row in result['conclusions']], [('kb:test', 2)])

    def test_an_expired_assertion_that_a_rule_derives_again(self):
        old = record('ex:pump', 'ex:needs', 'ex:Repair', valid_until='2020-01-01')
        self.assertEqual(self.compare([old], self.LEAK, [self.IN])[0]['conclusions'], [])
        result, _ = self.compare([old, record('ex:pump', 'ex:shows', 'ex:Leak')], self.LEAK, [self.IN])
        self.assertEqual(len(result['conclusions']), 1)
        # The observation is the only ground of the expired assertion.
        result, _ = self.compare([old], self.LEAK, [self.IN, seen('o2', 'ex:pump', 'ex:shows', 'ex:Leak')])
        self.assertEqual({tuple(row['triple']) for row in result['conclusions']},
                         {('ex:pump', 'ex:needs', 'ex:Repair'), ('my:s', 'ex:needs', 'ex:Repair')})

    def test_a_negation_behind_several_positive_rules(self):
        for depth in (1, 2, 5):
            chain = [rule(f'step{i}', [['?x', f'ex:p{i}', 'ex:On']], ['?x', f'ex:p{i + 1}', 'ex:On']) for i in range(depth)]
            alarm = rule('alarm', [['?x', 'rdf:type', 'ex:Pump']], ['?x', 'ex:needs', 'ex:Alarm'], [[['?x', f'ex:p{depth}', 'ex:On']]])
            pump = seen('o1', 'my:p', 'rdf:type', 'ex:Pump')
            with self.subTest(depth=depth):
                self.assertEqual(len(self.compare([], [*chain, alarm], [pump])[0]['conclusions']), 1)
                result, _ = self.compare([], [*chain, alarm], [pump, seen('o2', 'my:p', 'ex:p0', 'ex:On')])
                self.assertNotIn('ex:needs', {row['triple'][1] for row in result['conclusions']})
                result, _ = self.compare([record('ex:q', 'rdf:type', 'ex:Pump')], [*chain, alarm], [seen('o2', 'ex:q', 'ex:p0', 'ex:On')])
                self.assertEqual([row['triple'] for row in result['withdrawn']], [['ex:q', 'ex:needs', 'ex:Alarm']])

    def test_two_editions_that_compete(self):
        """Two rules with different limits stay, each with its version. An edition outside its dates gives nothing."""
        def edition(name, limit, **dates):
            return rule(name, [['?x', 'ex:pressure', '?p', 'literal']], ['?x', 'ex:judged', 'ex:' + name], filters=[['?p', '>', limit]], **dates)
        rules = [edition('Old', 5, valid_until='2020-01-01'), edition('First', 6), edition('Second', 8)]
        for value, expected in (('5.5', set()), ('7', {'ex:First'}), ('9', {'ex:First', 'ex:Second'}), ('6', set())):
            with self.subTest(value=value):
                result, _ = self.compare([], rules, [seen('o', 'my:v', 'ex:pressure', value, kind='literal', datatype='xsd:decimal')])
                self.assertEqual({row['triple'][2] for row in result['conclusions']}, expected)

    def test_an_assumed_cause_marks_its_consequences(self):
        rules = [rule('cause', [['?x', 'ex:hasCause', 'ex:Overload']], ['?x', 'ex:needs', 'ex:LoadTest']),
                 rule('next', [['?x', 'ex:needs', 'ex:LoadTest'], ['?x', 'ex:at', '?s']], ['?s', 'ex:closed', 'ex:Yes'])]
        case = [seen('c1', 'my:trip', 'ex:hasCause', 'ex:Overload', origin='assumption', evidence_id=None), seen('o1', 'my:trip', 'ex:at', 'my:site')]
        result, _ = self.compare([], rules, case)
        self.assertEqual({row['triple'][0]: row['assumptions'] for row in result['conclusions']}, {'my:trip': ['c1'], 'my:site': ['c1']})
        both = [*case, seen('o2', 'my:trip', 'ex:hasCause', 'ex:Overload')]
        self.assertEqual({tuple(row['assumptions']) for row in self.compare([], rules, both)[0]['conclusions']}, {()})

    def test_three_alternatives_that_exclude_each_other(self):
        one = record('ex:cause', 'rdf:type', 'owl:FunctionalProperty')
        names = ['ex:Overload', 'ex:Leak', 'ex:Wear', 'ex:Heat']
        for count in (3, 4):
            apart = [record(a, 'owl:differentFrom', b) for i, a in enumerate(names[:count]) for b in names[i + 1:count]]
            case = [seen(f'o{i}', 'my:trip', 'ex:cause', name) for i, name in enumerate(names[:count])]
            result, _ = self.compare([one, *apart], [], case)
            conflict, = result['contradictions']
            self.assertEqual((conflict['status'], {v['value'] for v in conflict['values']}), ('conflict', set(names[:count])))
        result, _ = self.compare([one], [], case)
        self.assertEqual(result['contradictions'][0]['status'], 'unresolved')

    def test_a_rule_that_reads_a_conflict_of_the_task(self):
        rules = [rule('decide', [['?x', 'kb:violates', '?r', 'literal']], ['?x', 'ex:needs', 'ex:Decision'])]
        case = [seen(f'o{i}', 'my:shaft', 'ex:size', str(i), kind='literal', datatype=INTEGER) for i in (7, 8, 9)]
        result, _ = self.compare([record('ex:size', 'rdf:type', 'owl:FunctionalProperty')], rules, case)
        self.assertEqual([row['triple'] for row in result['conclusions']], [['my:shaft', 'ex:needs', 'ex:Decision']])
        self.assertEqual(len(result['contradictions'][0]['values']), 3)

    def test_two_subjects_with_one_identifying_value(self):
        rules = [rule('ask', [['?x', 'kb:possibleSameAs', '?y']], ['?x', 'ex:needs', 'ex:Check'])]
        case = [seen('o1', 'my:a', 'ex:serial', 'ex:S1'), seen('o2', 'my:b', 'ex:serial', 'ex:S1')]
        result, _ = self.compare([record('ex:serial', 'rdf:type', 'owl:InverseFunctionalProperty')], rules, case)
        self.assertEqual([(row['subjects'], row['observations']) for row in result['possible_identities']], [(['my:a', 'my:b'], ['o1', 'o2'])])
        self.assertEqual([row['triple'] for row in result['conclusions']], [['my:a', 'ex:needs', 'ex:Check']])

    def test_a_conflict_that_removes_the_ground_of_an_earlier_conclusion(self):
        """The conflict appears after the rule with the exception ran, so both ways leave this rule out."""
        rules = [rule('clean', [['?x', 'ex:size', '?s', 'literal']], ['?x', 'ex:state', 'ex:Clean'], [[['?x', 'kb:violates', '?r', 'literal']]])]
        one, case = record('ex:size', 'rdf:type', 'owl:FunctionalProperty'), [
            seen(f'o{i}', 'my:shaft', 'ex:size', str(i), kind='literal', datatype=INTEGER) for i in (7, 8)]
        result, after = self.compare([one], rules, case)
        self.assertEqual((result['left_out'], [row for row in after if row[1] == 'ex:state']), (['kb:clean'], []))
        self.assertEqual(self.compare([one], rules, case[:1])[0]['left_out'], [])

    def test_literals_with_types_and_languages(self):
        copy = rule('copy', [['?x', 'ex:label', '?l', 'literal']], ['?x', 'ex:shown', '?l'])
        typed = rule('typed', [['?x', 'ex:size', '7', 'literal', INTEGER]], ['?x', 'ex:is', 'ex:Seven'])
        case = [seen('en', 'my:x', 'ex:label', 'seal', kind='literal', language='en'), seen('fr', 'my:x', 'ex:label', 'seal', kind='literal', language='fr'),
                seen('plain', 'my:x', 'ex:label', 'seal', kind='literal'), seen('n1', 'my:x', 'ex:size', '7', kind='literal', datatype=INTEGER),
                seen('n2', 'my:y', 'ex:size', '7', kind='literal', datatype='xsd:decimal'), seen('n3', 'my:z', 'ex:size', '7')]
        db = kb([], [copy, typed])
        result = consult.consult(db, case, AS_OF)
        added = [record(*row['triple'], datatype=row.get('datatype'), language=row.get('language')) for row in case if row['id'] != 'plain']
        added.append(dict(triple=['my:x', 'ex:label', 'seal'], object_kind='literal', passage_id=P))
        after = derived(kb(added, [copy, typed]))
        self.assertEqual(sorted(tuple(row['triple']) for row in result['conclusions']), sorted(row[:3] for row in after))
        self.assertEqual(len(after), 4)
        self.assertEqual({row[5] for row in after if row[1] == 'ex:shown'}, {'en', 'fr', None})

    def test_a_predicate_that_a_fact_names(self):
        rules = [rule('mirror', [['?p', 'rdf:type', 'ex:Mirrored'], ['?x', '?p', '?y']], ['?y', '?p', '?x'])]
        base = [record('ex:near', 'rdf:type', 'ex:Mirrored'), record('ex:a', 'ex:near', 'ex:b')]
        self.compare(base, rules, [seen('o1', 'my:c', 'ex:near', 'ex:a')])
        result, _ = self.compare(base, rules, [seen('o1', 'ex:on', 'rdf:type', 'ex:Mirrored'), seen('o2', 'my:c', 'ex:on', 'ex:a')])
        self.assertEqual([row['triple'] for row in result['conclusions']], [['ex:a', 'ex:on', 'my:c']])

    def test_the_match_after_two_hundred_candidates(self):
        for size in (200, 201, 260):
            records = [record('ex:rack', 'ex:part', f'ex:p{i:03}') for i in range(size)] + [record(f'ex:p{size - 1}', 'ex:made', 'ex:Lead')]
            rules = [rule('lead', [['?x', 'ex:in', '?r'], ['?r', 'ex:part', '?p'], ['?p', 'ex:made', 'ex:Lead']], ['?x', 'ex:has', 'ex:Lead']),
                     rule('ask', [['?x', 'ex:in', '?r'], ['?r', 'ex:part', '?p'], ['?p', 'ex:made', 'ex:Lead'], ['?x', 'ex:run', 'ex:Hot']], ['?x', 'ex:needs', 'ex:Care'])]
            result, _ = self.compare(records, rules, [seen('o1', 'my:room', 'ex:in', 'ex:rack')])
            self.assertEqual(len(result['conclusions']), 1)
            self.assertEqual([row['missing'] for row in result['questions']], [[['my:room', 'ex:run', 'ex:Hot']]])

    def test_random_cases_equal_fresh_reasoning(self):
        source, count, removed = random.Random(9031), 0, 0
        for number in range(90):
            nodes = [f'ex:n{i}' for i in range(4)]
            def triples(size):
                return {(source.choice(nodes), source.choice(['ex:p', 'ex:q']), source.choice(nodes)) for _ in range(size)}
            rules = []
            for layer, heads, reads in ((0, ['ex:p', 'ex:r'], ['ex:p', 'ex:q', 'ex:r']), (1, ['ex:s'], ['ex:p', 'ex:r', 'ex:s'])):
                for i in range(3):
                    body = [[source.choice(['?a', '?b', '?c']), source.choice(reads), source.choice(['?a', '?b', '?c', 'ex:n0'])] for _ in range(source.randint(1, 3))]
                    used = sorted({t for triple in body for t in triple if t[0] == '?'})
                    negated = [[[source.choice(used), source.choice(['ex:q', 'ex:r']), source.choice(used)]]] if layer else []
                    rules.append(rule(f'r{layer}-{i}', body, [source.choice(used), source.choice(heads), source.choice(used)], negated, stratum=layer))
            base = triples(7)
            case = [seen(f'o{i}', *triple) for i, triple in enumerate(sorted(triples(5) - base))]
            if case:
                with self.subTest(number=number):
                    result, _ = self.compare([record(*t) for t in sorted(base)], rules, case)
                    count, removed = count + len(result['conclusions']), removed + len(result['withdrawn'])
        self.assertGreater(count, 90)
        self.assertGreater(removed, 3)


if __name__ == '__main__':
    unittest.main()
