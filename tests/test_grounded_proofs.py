"""Stored proofs that end in asserted facts (kb/reasoning.py ungrounded). Every database is new and holds invented rows."""
import json
from pathlib import Path
import random
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'kb'), str(ROOT / 'tests')]
import gaps
import ontology
import reasoning
from test_consult import rule
from test_ontology import AS_OF, facts, new_db


def ident(name, predicate='ex:link'):
    return reasoning.fact_id(name, predicate, 'ex:T')


def graph(asserted, proofs, traced_assertions=()):
    """A database with one stored proof for each key of proofs: {name: premises}."""
    db = new_db()
    ontology.load(db, dict(facts=facts(*[(name, 'ex:link', 'ex:T') for name in (*asserted, *traced_assertions)])))
    db.execute("INSERT INTO kb_reasoning_run(run_id,as_of,rule_digest) VALUES('run-x',?,'x')", (AS_OF,))
    rule_id, version = db.execute('SELECT rule_id,version FROM kb_inference_rule LIMIT 1').fetchone()
    for name in proofs:
        if name not in traced_assertions:
            db.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,origin,run_id) "
                       "VALUES(?,?,'ex:link','ex:T','entity','derived','run-x')", (ident(name), name))
        db.execute("INSERT INTO kb_fact_trace(fact_id,rule_id,version,run_id,round) VALUES(?,?,?,'run-x',1)", (ident(name), rule_id, version))
    for name, premises in proofs.items():
        db.executemany('INSERT INTO kb_fact_premise(fact_id,position,premise_fact_id) VALUES(?,?,?)',
                       [(ident(name), i, ident(premise)) for i, premise in enumerate(premises)])
    db.commit()
    return db


class GroundedProofTests(unittest.TestCase):
    def check(self, expected, *arguments, **fields):
        self.assertEqual(reasoning.ungrounded(graph(*arguments, **fields)), sorted(ident(name) for name in expected))

    def test_a_chain_and_a_shared_premise_end_in_assertions(self):
        self.check([], ['a', 'b'], dict(c=['a'], d=['c', 'b'], e=['c', 'c', 'd']))

    def test_a_fact_that_is_its_own_premise_is_named(self):
        self.check(['c'], ['a'], dict(c=['a', 'c'], d=['a']))

    def test_a_circle_and_the_facts_above_it_are_named(self):
        self.check(['c', 'd', 'e'], ['a'], dict(c=['d'], d=['c', 'a'], e=['c'], f=['a']))

    def test_an_assertion_with_a_proof_needs_its_proof(self):
        self.check(['old', 'x'], ['a'], dict(old=['x'], x=['old']), traced_assertions=['old'])
        self.check([], ['a'], dict(old=['a'], x=['old']), traced_assertions=['old'])

    def test_a_base_without_a_derived_fact_has_no_finding(self):
        self.check([], ['a'], {})
        self.check([], [], {})

    def test_random_graphs_equal_the_repeated_scan(self):
        source, circular = random.Random(41), 0
        for number in range(20):
            leaves = [f'l{i}' for i in range(4)]
            names = [f'd{i}' for i in range(9)]
            # Even graphs have premises of a lower position only, so they hold no circle.
            proofs = {name: source.sample(leaves + (names if number % 2 else names[:i]), source.randint(1, 3)) for i, name in enumerate(names)}
            known, before = set(leaves), None
            while before != len(known):
                before = len(known)
                known |= {name for name, premises in proofs.items() if set(premises) <= known}
            circular += bool(set(names) - known)
            with self.subTest(graph=number):
                self.check(set(names) - known, leaves, proofs)
        self.assertGreater(circular, 5)

    def test_a_run_with_a_circular_proof_stops_and_keeps_the_stored_run(self):
        db = new_db()
        ontology.load(db, dict(facts=facts(('ex:a', 'ex:p', 'ex:b')), rules=[rule('r', [['?x', 'ex:p', '?y']], ['?x', 'ex:q', '?y'])]))
        reasoning.reason(db, AS_OF)
        stored = db.execute('SELECT fact_id,premise_fact_id FROM kb_fact_premise').fetchall()
        original = reasoning.Evaluation.run

        def circular(self, *arguments):
            original(self, *arguments)
            for fid, row in self.new.items():
                self.new[fid] = (*row[:6], [fid], *row[7:])
            return self

        reasoning.Evaluation.run = circular
        try:
            with self.assertRaisesRegex(ValueError, 'rule kb:r gives the fact .* does not end in asserted facts'):
                reasoning.reason(db, AS_OF)
        finally:
            reasoning.Evaluation.run = original
        self.assertEqual(db.execute('SELECT fact_id,premise_fact_id FROM kb_fact_premise').fetchall(), stored)
        self.assertEqual(reasoning.reason(db, AS_OF)['derived'], 1)

    def test_structure_and_gaps_name_the_facts(self):
        db, found = graph(['a'], dict(c=['c'], d=['a'])), {}
        self.assertEqual(ontology.structure(db)['ungrounded_proof'], dict(count=1, items=[[ident('c')]]))
        gaps._proofs(db, lambda kind, count, items: found.update({kind: (count, items)}))
        self.assertEqual(found, dict(ungrounded_proof=(1, [ident('c')])))
        self.assertIn('ungrounded_proof', gaps.KINDS)
        checks = json.loads((ROOT / 'kb/checks.json').read_text())['checks']
        self.assertIn('ungrounded_proof', [row.get('set') for row in checks if row['section'] == 'derived'])

    def test_the_digest_holds_the_version_of_the_evaluation(self):
        db = new_db()
        rules = reasoning.active_rules(db, AS_OF)
        now, version = reasoning.rule_digest(db, rules), reasoning.EVALUATION
        try:
            reasoning.EVALUATION = version + 1
            self.assertNotEqual(reasoning.rule_digest(db, rules), now)
        finally:
            reasoning.EVALUATION = version
        self.assertEqual(reasoning.rule_digest(db, rules), now)


if __name__ == '__main__':
    unittest.main()
