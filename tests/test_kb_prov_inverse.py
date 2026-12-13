"""Separate inverse endpoint typing, swapped schema axioms, and evidence history."""
from contextlib import closing
import unittest

from test_ontology import AS_OF, facts, new_db
import ontology
import reasoning


def proof(db, triple):
    row = db.execute("""
        SELECT f.fact_id, t.rule_id,t.version FROM kb_fact f
        JOIN kb_fact_trace t USING(fact_id) WHERE f.subject=? AND f.predicate=? AND f.object=?
    """, triple).fetchone()
    if not row:
        return None
    fid, rule, version = row
    premises = set(db.execute("""
        SELECT p.subject,p.predicate,p.object FROM kb_fact_premise l
        JOIN kb_fact p ON p.fact_id=l.premise_fact_id WHERE l.fact_id=?
    """, (fid,)))
    return rule, version, premises


class ProvInverseTests(unittest.TestCase):
    def check_inverse(self, domain, range_, list_facts=()):
        inverse = ('ex:p', 'owl:inverseOf', 'ex:q')
        edge = ('ex:a', 'ex:q', 'ex:b')
        reverse = ('ex:b', 'ex:p', 'ex:a')
        domain_edge = ('ex:p', 'rdfs:domain', domain)
        range_edge = ('ex:p', 'rdfs:range', range_)
        inferred = {
            reverse: ('owl2rl:prp-inv2', 1, {inverse, edge}),
            ('ex:b', 'rdf:type', domain): ('owl2rl:prp-dom', 1, {reverse, domain_edge}),
            ('ex:a', 'rdf:type', range_): ('owl2rl:prp-rng', 1, {reverse, range_edge}),
        }
        for is_inverse in (False, True):
            with self.subTest(is_inverse=is_inverse), closing(new_db()) as db:
                source = (edge, domain_edge, range_edge, *list_facts, *((inverse,) if is_inverse else ()))
                ontology.load(db, {'facts': facts(*source)})
                reasoning.reason(db, AS_OF)
                for conclusion, expected in inferred.items():
                    self.assertEqual(proof(db, conclusion), expected if is_inverse else None)
                for missing in (('ex:q', 'rdfs:domain', range_), ('ex:q', 'rdfs:range', domain),
                                ('ex:a', 'rdf:type', 'ex:Both'), ('ex:b', 'rdf:type', 'ex:Both')):
                    self.assertIsNone(db.execute(
                        'SELECT 1 FROM kb_fact WHERE subject=? AND predicate=? AND object=?', missing).fetchone())
                self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_named_classes(self):
        self.check_inverse('ex:D', 'ex:R')

    def test_union_operand_does_not_choose_a_member_or_emit_swapped_schema(self):
        self.check_inverse('ex:Union', 'ex:Union', (
            ('ex:Union', 'owl:unionOf', 'ex:l1'), ('ex:l1', 'rdf:first', 'ex:Both'),
            ('ex:l1', 'rdf:rest', 'ex:l2'), ('ex:l2', 'rdf:first', 'ex:Other'),
            ('ex:l2', 'rdf:rest', 'rdf:nil'),
        ))
