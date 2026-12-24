"""The evaluation of the rules against a second evaluator, in several orders, and the declared predicate of an aggregate.

The second evaluator runs the SQL text of each rule on every fact in each round. It has no delta, skips no rule and
selects no join order. Every database is new and holds invented rows."""
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'kb'), str(ROOT / 'tests'), str(ROOT / 'tools' / 'reasoning')]
import equality
import ontology
import reasoning
from test_consult import P, rule
from test_consult_fresh import kb, record
from test_ontology import AS_OF


def program(seed):
    """(facts, rules) of one invented rule set: recursion, two strata, exceptions, literals, numbers and identities."""
    source, nodes = random.Random(seed), [f'ex:n{i}' for i in range(5)]
    pick = source.choice
    facts = {(pick(nodes), pick(['ex:p', 'ex:q']), pick(nodes)) for _ in range(9)}
    records = [record(*triple) for triple in sorted(facts)]
    records += [record(node, 'ex:label', pick(['seal', 'joint']), language=language) for node in nodes[:3] for language in ('en', 'fr')]
    records += [record(node, 'ex:size', str(source.randint(1, 9)), datatype='xsd:decimal') for node in nodes]
    records += [record('ex:p', 'rdf:type', 'owl:FunctionalProperty'), record('ex:q', 'rdf:type', pick(
        ['owl:TransitiveProperty', 'owl:SymmetricProperty', 'owl:InverseFunctionalProperty'])), record('ex:A', 'rdfs:subClassOf', 'ex:B'),
        record('ex:B', 'rdfs:subClassOf', 'ex:C'), record(nodes[0], 'rdf:type', 'ex:A'), record(nodes[1], 'owl:sameAs', nodes[2])]
    rules = [rule('path', [['?a', 'ex:p', '?b'], ['?b', 'ex:r', '?c']], ['?a', 'ex:r', '?c']),
             rule('start', [['?a', 'ex:p', '?b']], ['?a', 'ex:r', '?b']),
             rule('other', [['?a', pick(['ex:q', 'ex:p']), '?b'], ['?b', 'ex:q', '?a']], ['?a', 'ex:r', '?b']),
             rule('copy', [['?a', 'ex:label', '?l', 'literal'], ['?b', 'ex:r', '?a']], ['?b', 'ex:shown', '?l']),
             rule('big', [['?a', 'ex:size', '?s', 'literal'], ['?a', 'ex:r', '?b'], ['?b', 'ex:size', '?t', 'literal']],
                  ['?a', 'ex:over', '?b'], filters=[['?s', pick(['>', '<=']), '?t']]),
             rule('any', [['?a', '?p', '?b'], ['?p', 'rdf:type', 'owl:TransitiveProperty']], ['?a', 'ex:reach', '?b']),
             rule('none', [['?a', 'ex:q', '?b']], ['?a', 'ex:s', '?b'], [[['?a', pick(['ex:r', 'ex:over']), '?b']]]),
             rule('after', [['?a', 'ex:s', '?b'], ['?a', 'rdf:type', '?c']], ['?b', 'ex:in', '?c'], [[['?b', 'ex:reach', '?a']]], stratum=2)]
    return records, rules


def run(db, **fields):
    """{fact ID: (rule ID, version, premises)} of the evaluation, without the facts that the engine adds for conflicts."""
    reasoning.open_facts(db, AS_OF)
    rules, _ = reasoning.runnable_rules(db, reasoning.active_rules(db, AS_OF))
    try:
        return {fid: (row[7], row[8], row[6]) for fid, row in reasoning.Evaluation(db, rules, **fields).run().new.items()}
    finally:
        reasoning.drop_facts(db)


class EqualityTests(unittest.TestCase):
    def test_sixty_rule_sets_equal_the_second_evaluator(self):
        derived = 0
        for seed in range(60):
            with self.subTest(seed=seed):
                db = kb(*program(seed), run=False)
                rules, _ = reasoning.runnable_rules(db, reasoning.active_rules(db, AS_OF))
                self.assertEqual(set(run(db)), equality.reference(db, AS_OF, rules))
                derived += len(run(db))
        self.assertGreater(derived, 1500)

    def test_the_proofs_stay_equal_in_three_orders(self):
        for seed in range(0, 60, 6):
            records, rules = program(seed)
            with self.subTest(seed=seed):
                first = run(kb(records, rules, run=False))
                self.assertEqual(run(kb(records[::-1], rules[::-1], run=False)), first)
                db = kb(records, rules, run=False)
                db.execute('PRAGMA reverse_unordered_selects=ON')
                self.assertEqual(run(db), first)

    def test_a_second_process_gives_the_same_proofs(self):
        code = ('import json,sys;sys.path[:0]=sys.argv[1:3];import test_evaluation_equality as t;'
                'print(json.dumps([t.run(t.kb(*t.program(s),run=False)) for s in (3,17)],sort_keys=True))')
        done = [subprocess.run([sys.executable, '-B', '-c', code, str(ROOT / 'tests'), str(ROOT / 'kb')], capture_output=True, text=True,
                               timeout=120, env=dict(os.environ, PYTHONHASHSEED=seed)) for seed in ('1', '2')]
        self.assertEqual([item.returncode for item in done], [0, 0], done[0].stderr)
        self.assertEqual(done[0].stdout, done[1].stdout)
        self.assertEqual(json.loads(done[0].stdout)[0], json.loads(json.dumps(run(kb(*program(3), run=False)))))

    def test_every_proof_of_a_pattern_rule_is_met(self):
        """The proofs that the evaluation reports are all matches of each rule body on the closure."""
        for seed in (1, 5, 9):
            db, met = kb(*program(seed), run=False), {}
            rules, _ = reasoning.runnable_rules(db, reasoning.active_rules(db, AS_OF))
            reasoning.open_facts(db, AS_OF)
            evaluation = reasoning.Evaluation(db, rules, other_proof=lambda fid, premises, *rule: met.setdefault(fid, set()).add((premises, *rule)))
            for fid, row in evaluation.run().new.items():
                met.setdefault(fid, set()).add((json.dumps(row[6], separators=(',', ':')), *row[7:9]))
            for rule_row in rules:
                if rule_row[2] != 'kb':
                    continue
                found = {(evaluation.ids[row[:4] + (row[5:7] if len(row) == 7 else (None, None))], row[4]) for row in reasoning.run_rule(db, rule_row[6])}
                self.assertEqual({(fid, premises) for fid, rows in met.items() for premises, rule_id, _ in rows if rule_id == rule_row[0]}, found)


class AggregateTests(unittest.TestCase):
    COUNT = """SELECT f.subject,'ex:state','ex:Single','entity',json_array(min(f.fact_id)) FROM active_fact f
        WHERE f.predicate='ex:part' GROUP BY f.subject HAVING count(*)=1"""

    def counting(self, *declared, sql=None):
        return dict(rule_id='kb:single', version=1, kind='kb', stratum=0, condition='c', action='a', passage_id=P, body_sql=sql or self.COUNT,
                    head_predicate='ex:state', exceptions=[dict(negated_predicate=name, description='every part counts') for name in declared])

    def test_an_aggregate_needs_a_declared_predicate(self):
        for name in ('count(*)=1', 'sum(1)=1', 'min(f.object)=max(f.object)', 'avg(1)=1', 'total(1)=1', "group_concat(f.object)<>''",
                     "json_group_array(f.object)<>''"):
            sql = self.COUNT.replace('json_array(min(f.fact_id))', 'json_array(f.fact_id)').replace('count(*)=1', name)
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'must declare each predicate that it aggregates'):
                kb([], [self.counting(sql=sql)])

    def test_two_arguments_of_min_and_a_quoted_word_are_no_aggregate(self):
        for part in ('min(f.object,f.subject)', "'count(x)'", 'max(1, (2))'):
            sql = f"SELECT f.subject,'ex:state',{part},'entity',json_array(f.fact_id) FROM active_fact f WHERE f.predicate='ex:part'"
            self.assertEqual(reasoning.aggregates(sql), [])
            kb([], [self.counting(sql=sql)])

    def test_an_aggregate_runs_after_the_producers_of_its_predicate(self):
        """The rule more adds a second part in a later round. Before the declaration, the count ran first and kept its result."""
        more = [rule('step', [['?x', 'ex:has', '?y']], ['?x', 'ex:holds', '?y']), rule('more', [['?x', 'ex:holds', '?y']], ['?x', 'ex:part', '?y'])]
        records = [record('ex:a', 'ex:part', 'ex:one'), record('ex:a', 'ex:has', 'ex:two'), record('ex:b', 'ex:part', 'ex:one')]
        db = kb(records, [self.counting('ex:part'), *more])
        self.assertEqual([row[0] for row in db.execute("SELECT subject FROM kb_fact WHERE predicate='ex:state'")], ['ex:b'])
        strata = {row[0]: row[3] for row in reasoning.active_rules(db, AS_OF)}
        self.assertGreater(strata['kb:single'], strata['kb:more'])

    def test_a_stored_rule_with_an_undeclared_aggregate_is_left_out(self):
        db = kb([record('ex:a', 'ex:part', 'ex:one')], [self.counting('ex:part')], run=False)
        db.execute('DELETE FROM kb_rule_exception')
        db.commit()
        result = reasoning.reason(db, AS_OF, leave_out_unstratified=True)
        self.assertEqual([row['rule_id'] for row in result['excluded_rules']], ['kb:single'])


if __name__ == '__main__':
    unittest.main()
