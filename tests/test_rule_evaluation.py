"""The evaluation of rules against an independent evaluation in Python, and the cases that a rule run must hold.

Every database is new and holds invented rows."""
from itertools import product
import json
from pathlib import Path
import random
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'kb'), str(ROOT / 'tests')]
import consult
import ontology
import reasoning
from test_consult import P, rule, seen
from test_ontology import AS_OF, facts, new_db

DECIMAL = 'xsd:decimal'


def kb(rows, rules=(), run=True):
    """A knowledge base with entity facts (three terms) and number facts (four terms)."""
    db = new_db()
    values = [dict(triple=list(row[:3]), object_kind='literal', datatype=row[3], passage_id=P) for row in rows if len(row) == 4]
    ontology.load(db, dict(rules=list(rules), facts=facts(*[row for row in rows if len(row) == 3]) + values))
    if run:
        reasoning.reason(db, AS_OF)
    db.commit()
    return db


def derived(db):
    return {tuple(row) for row in db.execute("SELECT subject,predicate,object FROM kb_fact WHERE origin='derived'")}


def matches(patterns, known, bound):
    """Each assignment of the variables that puts every pattern in known. Nested loops, no index."""
    if not patterns:
        yield bound
        return
    for fact in known:
        extended = reasoning.unify(patterns[0], fact, bound)
        if extended is not None:
            yield from matches(patterns[1:], known, extended)


def closure(known, layers):
    """The facts after each layer of rules reached its fixed point, from the definition."""
    known = set(known)
    for depth in range(len(layers)):
        while True:
            new = {tuple(bound.get(t, t) for t in head) for body, head, negated in sum(layers[:depth + 1], [])
                   for bound in matches(body, known, {})
                   if not any(next(matches(group, known, dict(bound)), None) for group in negated)}
            if new <= known:
                break
            known |= new
    return known


class EvaluationTests(unittest.TestCase):
    def test_random_programs_equal_the_definition(self):
        """60 programs with joins, recursion, shared variables and one negated layer."""
        source, count = random.Random(20261224), 0
        for number in range(60):
            nodes = [f'ex:n{i}' for i in range(5)]
            base = {(source.choice(nodes), source.choice(['ex:p', 'ex:q']), source.choice(nodes)) for _ in range(9)}
            variables, layers = ['?a', '?b', '?c'], [[], []]
            for layer, heads, reads in ((0, ['ex:p', 'ex:r'], ['ex:p', 'ex:q', 'ex:r']), (1, ['ex:s'], ['ex:p', 'ex:r', 'ex:s'])):
                for _ in range(3):
                    body = [[source.choice(variables), source.choice(reads), source.choice(variables + nodes[:1])]
                            for _ in range(source.randint(1, 3))]
                    used = sorted({t for triple in body for t in triple if t[0] == '?'})
                    head = [source.choice(used), source.choice(heads), source.choice(used)]
                    negated = [[[source.choice(used), source.choice(['ex:q', 'ex:r']), source.choice(used)]]] if layer else []
                    layers[layer].append((body, head, negated))
            rules = [rule(f'r{layer}-{i}', *parts, stratum=layer) for layer, rows in enumerate(layers) for i, parts in enumerate(rows)]
            with self.subTest(program=number):
                result = derived(kb(base, rules))
                self.assertEqual(result, closure(base, layers) - base)
                count += len(result)
        self.assertGreater(count, 150)

    def test_two_runs_store_the_same_proofs(self):
        rows = [(f'ex:n{a}', 'ex:p', f'ex:n{b}') for a, b in product(range(5), repeat=2) if a != b]
        rules = [rule('path', [['?a', 'ex:p', '?b'], ['?b', 'ex:p', '?c']], ['?a', 'ex:far', '?c'])]
        proofs = []
        for order in (rows, rows[::-1]):
            db = kb(order, rules)
            proofs.append(db.execute('SELECT fact_id,position,premise_fact_id FROM kb_fact_premise ORDER BY 1,2').fetchall())
        self.assertEqual(*[[tuple(row) for row in rows] for rows in proofs])

    def test_transitive_property_reaches_its_closure(self):
        rows = [('ex:before', 'rdf:type', 'owl:TransitiveProperty')] + [(f'ex:s{i}', 'ex:before', f'ex:s{i + 1}') for i in range(9)]
        pairs = {(s, o) for s, p, o in derived(kb(rows)) if p == 'ex:before'}
        self.assertEqual(pairs, {(f'ex:s{i}', f'ex:s{j}') for i in range(9) for j in range(i + 2, 10)})


class NumberTests(unittest.TestCase):
    def test_only_a_complete_number_meets_a_condition(self):
        for text, expected in (('4', 1), (' 4.0 ', 1), ('4e0', 1), ('abc', 0), ('1,5e3', 0), ('1_0', 0), ('NaN', 0), ('-INF', 0), ('', 0)):
            with self.subTest(text=text):
                self.assertEqual(reasoning.number_test(text, '<', '5'), expected)

    def test_large_and_decimal_numbers_compare_exactly(self):
        self.assertEqual(reasoning.number_test('9007199254740993', '>', '9007199254740992'), 1)
        self.assertEqual(reasoning.number_test('0.1', '>=', '0.10'), 1)

    def test_a_condition_converts_the_units(self):
        hot = rule('hot', [['?x', 'ex:temperature', '?t', 'literal']], ['?x', 'ex:state', 'ex:Hot'], filters=[['?t', '>', '80 degC']])
        rows = [(f'ex:{name}', 'ex:temperature', text, 'cdt:ucum') for name, text in (
            ('kelvin', '360 K'), ('equal', '353.15 K'), ('fahrenheit', '180 degF'), ('cold', '70 degC'), ('bare', '500'), ('mass', '90 kg'))]
        self.assertEqual({s for s, p, _ in derived(kb(rows, [hot])) if p == 'ex:state'}, {'ex:kelvin', 'ex:fahrenheit'})

    def test_two_quantities_of_two_facts_compare(self):
        over = rule('over', [['?x', 'ex:load', '?a', 'literal'], ['?x', 'ex:limit', '?b', 'literal']], ['?x', 'ex:state', 'ex:Over'],
                    filters=[['?a', '>', '?b']])
        rows = [(f'ex:{name}', f'ex:{prop}', text, 'cdt:ucum') for name, load, limit in (
            ('high', '1.2 kN', '900 N'), ('low', '0.8 kN', '900 N')) for prop, text in (('load', load), ('limit', limit))]
        self.assertEqual({s for s, p, _ in derived(kb(rows, [over])) if p == 'ex:state'}, {'ex:high'})

    def test_a_condition_with_an_unknown_unit_is_refused(self):
        for constant in ('80 furlong', '80', 'warm'):
            with self.subTest(constant=constant), self.assertRaisesRegex(ValueError, 'number with a unit'):
                reasoning.compile_pattern([['?x', 'ex:t', '?t', 'literal']], ['?x', 'ex:s', 'ex:H'], filters=[['?t', '>', constant]])

    def test_equal_quantities_agree(self):
        def relation(left, right, datatype='cdt:ucum'):
            a, b = (dict(object=text, object_kind='literal', datatype=datatype, language=None, annotations=None) for text in (left, right))
            return reasoning.relation_of_values(None, a, b)
        self.assertEqual(relation('1 km', '1000 m'), 'agree')
        self.assertEqual(relation('1 km', '1000.001 m'), 'different')
        self.assertEqual(relation('5 kg', '5 m'), 'different')
        self.assertEqual(relation('4', '4.0', 'xsd:decimal'), 'agree')

    def test_a_malformed_number_in_the_base_gives_no_conclusion(self):
        cold = rule('cold', [['?x', 'ex:temperature', '?t', 'literal']], ['?x', 'ex:state', 'ex:Cold'], filters=[['?t', '<', 5]])
        db = kb([('ex:a', 'ex:temperature', 'abc', DECIMAL), ('ex:b', 'ex:temperature', '4', DECIMAL)], [cold])
        self.assertEqual(derived(db), {('ex:b', 'ex:state', 'ex:Cold')})


class NegationTests(unittest.TestCase):
    PUMP = [('ex:a', 'rdf:type', 'ex:Pump'), ('ex:b', 'rdf:type', 'ex:Pump'), ('ex:b', 'rdf:type', 'ex:Sealed')]
    OPEN = rule('open', [['?x', 'rdf:type', 'ex:Pump']], ['?x', 'rdf:type', 'ex:Unsealed'], [[['?x', 'rdf:type', 'ex:Sealed']]])

    def test_a_class_conclusion_can_negate_another_class(self):
        self.assertEqual({t for t in derived(kb(self.PUMP, [self.OPEN])) if t[1] == 'rdf:type'}, {('ex:a', 'rdf:type', 'ex:Unsealed')})

    def test_a_class_that_leads_back_to_its_negation_leaves_the_rule_out(self):
        """Unsealed is a subclass of Sealed here, so the conclusion produces the negated class."""
        db = kb(self.PUMP + [('ex:Unsealed', 'rdfs:subClassOf', 'ex:Sealed')], [self.OPEN], run=False)
        with self.assertRaisesRegex(ValueError, 'not stratified'):
            reasoning.reason(db, AS_OF)
        result = reasoning.reason(db, AS_OF, leave_out_unstratified=True)
        self.assertEqual([row['rule_id'] for row in result['excluded_rules']], ['kb:open'])
        self.assertNotIn(('ex:a', 'rdf:type', 'ex:Unsealed'), derived(db))

    def test_a_rule_reads_a_value_conflict(self):
        review = rule('review-conflict', [['?x', 'kb:violates', '?r', 'literal']], ['?x', 'ex:needs', 'ex:Decision'])
        db = kb([('ex:size', 'rdf:type', 'owl:FunctionalProperty'), ('ex:shaft', 'ex:size', '7', DECIMAL),
                 ('ex:shaft', 'ex:size', '9', DECIMAL)], [review])
        self.assertIn(('ex:shaft', 'ex:needs', 'ex:Decision'), derived(db))


class GoalTests(unittest.TestCase):
    HOT = rule('hot', [['?x', 'ex:temperature', '?t', 'literal']], ['?x', 'ex:state', 'ex:Hot'], filters=[['?t', '>', 80]])
    STOP = rule('stop', [['?x', 'ex:state', 'ex:Hot'], ['?x', 'ex:runs', 'ex:Load']], ['?x', 'ex:needs', 'ex:Stop'])

    def test_a_value_outside_the_condition_is_no_premise(self):
        row, = reasoning.missing_premises(kb([('ex:a', 'ex:temperature', '9', DECIMAL)], [self.HOT]), ('ex:a', 'ex:state', 'ex:Hot'), AS_OF)
        self.assertEqual((row['missing'], row['conditions'], row['premises']),
                         ([['ex:a', 'ex:temperature', '?t', 'literal']], [['?t', '>', 80]], []))

    def test_a_goal_names_the_facts_behind_each_step(self):
        row, = reasoning.missing_premises(kb([('ex:a', 'ex:runs', 'ex:Load')], [self.HOT, self.STOP]), ('ex:a', 'ex:needs', 'ex:Stop'), AS_OF)
        self.assertEqual(row['missing'], [['ex:a', 'ex:state', 'ex:Hot']])
        self.assertEqual(row['through'][0][0]['rule_id'], 'kb:hot')
        self.assertEqual(row['ask'], [['ex:a', 'ex:temperature', '?t', 'literal']])

    def test_rules_that_need_each_other_end(self):
        rules = [rule('a', [['?x', 'ex:p', '?y']], ['?x', 'ex:q', '?y']), rule('b', [['?x', 'ex:q', '?y']], ['?x', 'ex:p', '?y'])]
        row, = reasoning.missing_premises(kb([], rules), ('ex:a', 'ex:q', 'ex:b'), AS_OF)
        self.assertEqual(row['ask'], [['ex:a', 'ex:p', 'ex:b']])

    def test_the_match_after_many_facts_counts(self):
        rows = [('ex:a', 'ex:part', f'ex:p{i:03}') for i in range(260)] + [('ex:p259', 'ex:material', 'ex:Steel')]
        steel = rule('steel', [['?x', 'ex:part', '?p'], ['?p', 'ex:material', 'ex:Steel']], ['?x', 'ex:has', 'ex:Steel'])
        db = kb(rows, [steel])
        db.execute(reasoning.ACTIVE_FACT % (f"'{AS_OF}'", f"'{AS_OF}'"))
        missing, premises, bound = reasoning.smallest_gap(db, json.loads(json.dumps(steel['body'])), {'?x': 'ex:a'})
        self.assertEqual((missing, len(premises), bound['?p']), ([], 2, 'ex:p259'))


class ConsultationTests(unittest.TestCase):
    RULES = [rule('leak', [['?x', 'ex:shows', 'ex:Leak']], ['?x', 'ex:needs', 'ex:Repair']),
             rule('noise', [['?x', 'ex:shows', 'ex:Noise']], ['?x', 'ex:needs', 'ex:Repair']),
             rule('part', [['?x', 'ex:contains', '?p'], ['?p', 'ex:needs', 'ex:Repair']], ['?x', 'ex:needs', 'ex:Repair'])]

    def conclusions(self, db, *rows):
        return {tuple(row['triple']): row for row in consult.consult(db, list(rows), AS_OF)['conclusions']}

    def test_a_measured_proof_comes_before_an_assumed_one(self):
        guess = seen('guess', 'my:p', 'ex:shows', 'ex:Leak', origin='assumption', evidence_id=None)
        rows = self.conclusions(kb([], self.RULES), guess, seen('test', 'my:p', 'ex:shows', 'ex:Noise'), seen('in', 'my:s', 'ex:contains', 'my:p'))
        self.assertEqual((rows['my:p', 'ex:needs', 'ex:Repair']['rule_id'], rows['my:p', 'ex:needs', 'ex:Repair']['assumptions']), ('kb:noise', []))
        self.assertEqual(rows['my:p', 'ex:needs', 'ex:Repair']['other_proofs'], 1)
        self.assertEqual(rows['my:s', 'ex:needs', 'ex:Repair']['observations'], ['in', 'test'])

    def test_a_change_after_the_run_reaches_the_consultation(self):
        case = seen('in', 'my:s', 'ex:contains', 'ex:pump')
        db = kb([('ex:pump', 'ex:shows', 'ex:Leak')], self.RULES)
        self.assertIn(('my:s', 'ex:needs', 'ex:Repair'), self.conclusions(db, case))
        db.execute("UPDATE kb_fact SET valid_until='2000-01-01' WHERE predicate='ex:shows'")
        db.commit()
        self.assertEqual(self.conclusions(db, case), {})
        db = kb([('ex:valve', 'ex:shows', 'ex:Leak')], self.RULES)
        ontology.load(db, dict(facts=facts(('ex:pump', 'ex:shows', 'ex:Noise'))))
        db.commit()
        result = consult.consult(db, [case], AS_OF)
        self.assertEqual([row['triple'] for row in result['conclusions']], [['my:s', 'ex:needs', 'ex:Repair']])

    def test_a_field_that_no_rule_reads_is_named(self):
        result = consult.consult(kb([], self.RULES), [seen('o1', 'my:p', 'ex:shows', 'ex:Leak', unit='degF')], AS_OF)
        self.assertEqual(result['unused_fields'], [dict(id='o1', fields=dict(unit='degF'))])

    def test_a_condition_between_two_dimensions_is_named(self):
        hot = rule('hot', [['?x', 'ex:temperature', '?t', 'literal']], ['?x', 'ex:state', 'ex:Hot'], filters=[['?t', '>', '80 degC']])
        both = rule('both', [['?x', 'ex:temperature', '?t', 'literal'], ['?x', 'ex:use', 'ex:Oven']], ['?x', 'ex:state', 'ex:Safe'],
                    filters=[['?t', '<', '300 degC']])
        for text, expected in (('200', ['kb:both', 'kb:hot']), ('200 degC', [])):
            result = consult.consult(kb([], [hot, both]), [
                seen('o1', 'ex:a', 'ex:temperature', text, kind='literal', datatype='cdt:ucum')], AS_OF)
            with self.subTest(text=text):
                self.assertEqual(sorted(row['rule_id'] for row in result['not_comparable']), expected)
                self.assertEqual(any(row['triple'][2] == 'ex:Hot' for row in result['conclusions']), not expected)
        self.assertEqual(len(result['questions']), 1)


class DecisionTests(unittest.TestCase):
    def test_a_cost_of_zero_keeps_the_order_of_the_other_costs(self):
        from harness.decisions import weigh
        claims = [dict(id=f'c{i}', option_id=option, criterion_id='cost', side='for', value=value, evidence_id=f'e{i}')
                  for i, (option, value) in enumerate((('free', 0), ('cheap', 1), ('dear', 1000000)))]
        result = weigh(dict(question='Which one?', options=[dict(id=o, statement=o) for o in ('free', 'cheap', 'dear')],
                            criteria=[dict(id='cost', statement='cost', direction='lower', weight=1)], claims=claims))
        scores = {row['option_id']: row['range'][0] for row in result['scores']}
        self.assertEqual(sorted(scores, key=scores.get, reverse=True), ['free', 'cheap', 'dear'])
        self.assertEqual(result['recommendation']['option_id'], None)


if __name__ == '__main__':
    unittest.main()
