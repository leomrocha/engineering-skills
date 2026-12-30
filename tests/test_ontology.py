"""Ontology layer: schema, migration, OWL 2 RL rules, stratified exceptions, traces, queries and export."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))

import ontology  # noqa: E402
import owl2rl  # noqa: E402
import reasoning  # noqa: E402
import relational  # noqa: E402

AS_OF = '2026-12-07'
FIXTURE_DOC = dict(issuer='Stanford', title='Ontology Development 101: A Guide to Creating Your First Ontology',
                   revision='2001', type='method guide',
                   url='https://protege.stanford.edu/publications/ontology_development/ontology101.pdf',
                   scope='ontology development', limits='test fixture paraphrase', status='active',
                   acquisition='local reading', statement_kind='recommendation')


def fixture_seed():
    seed = owl2rl.source_seed()
    for sid, locator, claim in (
            ('TEST-OD101-S3', 'Section 3', 'An iterative process builds an ontology in seven steps.'),
            ('TEST-OD101-S4', 'Section 4', 'A modeller checks each class for a definition and a place in the hierarchy.')):
        seed['evidence'].append(dict(FIXTURE_DOC, id=sid, locator=locator, claim=claim))
    return seed


def new_db():
    db = sqlite3.connect(':memory:')
    db.execute('PRAGMA foreign_keys=ON')
    relational.build(db, fixture_seed())
    ontology.migrate(db)
    ontology.load_owl2rl(db)
    with db:
        db.execute("INSERT OR IGNORE INTO kb_domain(domain_id,label,parent_domain_id,subject_id) VALUES('general','General',NULL,NULL)")
    ontology.use_as_of(db, AS_OF)
    return db


def facts(*triples):
    out = []
    for t in triples:
        out.append(dict(triple=list(t[:3]), object_kind=t[3] if len(t) > 3 else 'entity', passage_id='psg:TEST-OD101-S3'))
        if len(t) == 5:
            out[-1]['datatype'] = t[4]
    return out


def derived(db, s, p, o, kind='entity'):
    row = db.execute("""SELECT t.rule_id FROM kb_fact f JOIN kb_fact_trace t USING(fact_id)
        WHERE f.subject=? AND f.predicate=? AND f.object=? AND f.object_kind=? AND f.origin='derived'""",
                     (s, p, o, kind)).fetchone()
    return row and row[0]


L = lambda node, first, rest: [(node, 'rdf:first', first), (node, 'rdf:rest', rest)]  # noqa: E731
V = reasoning.VIOLATION

# Rule name, asserted triples, expected derived triple. Each case isolates one OWL 2 RL rule.
RULE_CASES = [
    ('eq-sym', [('ex:a', 'owl:sameAs', 'ex:b')], ('ex:b', 'owl:sameAs', 'ex:a')),
    ('eq-trans', [('ex:a', 'owl:sameAs', 'ex:b'), ('ex:b', 'owl:sameAs', 'ex:c')], ('ex:a', 'owl:sameAs', 'ex:c')),
    ('eq-rep-s', [('ex:a', 'owl:sameAs', 'ex:b'), ('ex:a', 'ex:p', 'ex:c')], ('ex:b', 'ex:p', 'ex:c')),
    ('eq-rep-p', [('ex:p', 'owl:sameAs', 'ex:q'), ('ex:a', 'ex:p', 'ex:c')], ('ex:a', 'ex:q', 'ex:c')),
    ('eq-rep-o', [('ex:c', 'owl:sameAs', 'ex:d'), ('ex:a', 'ex:p', 'ex:c')], ('ex:a', 'ex:p', 'ex:d')),
    ('eq-diff1', [('ex:a', 'owl:sameAs', 'ex:b'), ('ex:a', 'owl:differentFrom', 'ex:b')], ('ex:a', V, 'owl2rl:eq-diff1', 'literal')),
    ('prp-dom', [('ex:p', 'rdfs:domain', 'ex:C'), ('ex:a', 'ex:p', 'ex:b')], ('ex:a', 'rdf:type', 'ex:C')),
    ('prp-rng', [('ex:p', 'rdfs:range', 'ex:C'), ('ex:a', 'ex:p', 'ex:b')], ('ex:b', 'rdf:type', 'ex:C')),
    ('prp-fp', [('ex:p', 'rdf:type', 'owl:FunctionalProperty'), ('ex:a', 'ex:p', 'ex:b'), ('ex:a', 'ex:p', 'ex:c')],
     ('ex:b', 'owl:sameAs', 'ex:c')),
    ('prp-ifp', [('ex:p', 'rdf:type', 'owl:InverseFunctionalProperty'), ('ex:a', 'ex:p', 'ex:c'), ('ex:b', 'ex:p', 'ex:c')],
     ('ex:a', 'owl:sameAs', 'ex:b')),
    ('prp-irp', [('ex:p', 'rdf:type', 'owl:IrreflexiveProperty'), ('ex:a', 'ex:p', 'ex:a')], ('ex:a', V, 'owl2rl:prp-irp', 'literal')),
    ('prp-symp', [('ex:p', 'rdf:type', 'owl:SymmetricProperty'), ('ex:a', 'ex:p', 'ex:b')], ('ex:b', 'ex:p', 'ex:a')),
    ('prp-asyp', [('ex:p', 'rdf:type', 'owl:AsymmetricProperty'), ('ex:a', 'ex:p', 'ex:b'), ('ex:b', 'ex:p', 'ex:a')],
     ('ex:a', V, 'owl2rl:prp-asyp', 'literal')),
    ('prp-trp', [('ex:p', 'rdf:type', 'owl:TransitiveProperty'), ('ex:a', 'ex:p', 'ex:b'), ('ex:b', 'ex:p', 'ex:c')],
     ('ex:a', 'ex:p', 'ex:c')),
    ('prp-spo1', [('ex:p', 'rdfs:subPropertyOf', 'ex:q'), ('ex:a', 'ex:p', 'ex:b')], ('ex:a', 'ex:q', 'ex:b')),
    ('prp-eqp1', [('ex:p', 'owl:equivalentProperty', 'ex:q'), ('ex:a', 'ex:p', 'ex:b')], ('ex:a', 'ex:q', 'ex:b')),
    ('prp-eqp2', [('ex:p', 'owl:equivalentProperty', 'ex:q'), ('ex:a', 'ex:q', 'ex:b')], ('ex:a', 'ex:p', 'ex:b')),
    ('prp-pdw', [('ex:p', 'owl:propertyDisjointWith', 'ex:q'), ('ex:a', 'ex:p', 'ex:b'), ('ex:a', 'ex:q', 'ex:b')],
     ('ex:a', V, 'owl2rl:prp-pdw', 'literal')),
    ('prp-inv1', [('ex:p', 'owl:inverseOf', 'ex:q'), ('ex:a', 'ex:p', 'ex:b')], ('ex:b', 'ex:q', 'ex:a')),
    ('prp-inv2', [('ex:p', 'owl:inverseOf', 'ex:q'), ('ex:a', 'ex:q', 'ex:b')], ('ex:b', 'ex:p', 'ex:a')),
    ('prp-npa1', [('ex:n', 'owl:sourceIndividual', 'ex:a'), ('ex:n', 'owl:assertionProperty', 'ex:p'),
                  ('ex:n', 'owl:targetIndividual', 'ex:b'), ('ex:a', 'ex:p', 'ex:b')], ('ex:n', V, 'owl2rl:prp-npa1', 'literal')),
    ('cls-nothing2', [('ex:a', 'rdf:type', 'owl:Nothing')], ('ex:a', V, 'owl2rl:cls-nothing2', 'literal')),
    ('cls-int1', [('ex:C', 'owl:intersectionOf', 'ex:l1'), *L('ex:l1', 'ex:A', 'ex:l2'), *L('ex:l2', 'ex:B', 'rdf:nil'),
                  ('ex:x', 'rdf:type', 'ex:A'), ('ex:x', 'rdf:type', 'ex:B')], ('ex:x', 'rdf:type', 'ex:C')),
    ('cls-int2', [('ex:C', 'owl:intersectionOf', 'ex:l1'), *L('ex:l1', 'ex:A', 'ex:l2'), *L('ex:l2', 'ex:B', 'rdf:nil'),
                  ('ex:x', 'rdf:type', 'ex:C')], ('ex:x', 'rdf:type', 'ex:B')),
    ('cls-uni', [('ex:C', 'owl:unionOf', 'ex:l1'), *L('ex:l1', 'ex:A', 'ex:l2'), *L('ex:l2', 'ex:B', 'rdf:nil'),
                 ('ex:x', 'rdf:type', 'ex:B')], ('ex:x', 'rdf:type', 'ex:C')),
    ('cls-com', [('ex:A', 'owl:complementOf', 'ex:B'), ('ex:x', 'rdf:type', 'ex:A'), ('ex:x', 'rdf:type', 'ex:B')],
     ('ex:x', V, 'owl2rl:cls-com', 'literal')),
    ('cls-svf1', [('ex:R', 'owl:someValuesFrom', 'ex:Y'), ('ex:R', 'owl:onProperty', 'ex:p'), ('ex:u', 'ex:p', 'ex:v'),
                  ('ex:v', 'rdf:type', 'ex:Y')], ('ex:u', 'rdf:type', 'ex:R')),
    ('cls-svf2', [('ex:R', 'owl:someValuesFrom', 'owl:Thing'), ('ex:R', 'owl:onProperty', 'ex:p'), ('ex:u', 'ex:p', 'ex:v')],
     ('ex:u', 'rdf:type', 'ex:R')),
    ('cls-avf', [('ex:R', 'owl:allValuesFrom', 'ex:Y'), ('ex:R', 'owl:onProperty', 'ex:p'), ('ex:u', 'rdf:type', 'ex:R'),
                 ('ex:u', 'ex:p', 'ex:v')], ('ex:v', 'rdf:type', 'ex:Y')),
    ('cls-hv1', [('ex:R', 'owl:hasValue', 'ex:v'), ('ex:R', 'owl:onProperty', 'ex:p'), ('ex:u', 'rdf:type', 'ex:R')],
     ('ex:u', 'ex:p', 'ex:v')),
    ('cls-hv2', [('ex:R', 'owl:hasValue', 'ex:v'), ('ex:R', 'owl:onProperty', 'ex:p'), ('ex:u', 'ex:p', 'ex:v')],
     ('ex:u', 'rdf:type', 'ex:R')),
    ('cls-maxc1', [('ex:R', 'owl:maxCardinality', '0', 'literal', 'xsd:nonNegativeInteger'), ('ex:R', 'owl:onProperty', 'ex:p'),
                   ('ex:u', 'rdf:type', 'ex:R'), ('ex:u', 'ex:p', 'ex:v')], ('ex:u', V, 'owl2rl:cls-maxc1', 'literal')),
    ('cls-maxc2', [('ex:R', 'owl:maxCardinality', '1', 'literal', 'xsd:nonNegativeInteger'), ('ex:R', 'owl:onProperty', 'ex:p'),
                   ('ex:u', 'rdf:type', 'ex:R'), ('ex:u', 'ex:p', 'ex:v'), ('ex:u', 'ex:p', 'ex:w')],
     ('ex:v', 'owl:sameAs', 'ex:w')),
    ('cax-sco', [('ex:A', 'rdfs:subClassOf', 'ex:B'), ('ex:x', 'rdf:type', 'ex:A')], ('ex:x', 'rdf:type', 'ex:B')),
    ('cax-eqc1', [('ex:A', 'owl:equivalentClass', 'ex:B'), ('ex:x', 'rdf:type', 'ex:A')], ('ex:x', 'rdf:type', 'ex:B')),
    ('cax-eqc2', [('ex:A', 'owl:equivalentClass', 'ex:B'), ('ex:x', 'rdf:type', 'ex:B')], ('ex:x', 'rdf:type', 'ex:A')),
    ('cax-dw', [('ex:A', 'owl:disjointWith', 'ex:B'), ('ex:x', 'rdf:type', 'ex:A'), ('ex:x', 'rdf:type', 'ex:B')],
     ('ex:x', V, 'owl2rl:cax-dw', 'literal')),
    ('scm-sco', [('ex:A', 'rdfs:subClassOf', 'ex:B'), ('ex:B', 'rdfs:subClassOf', 'ex:C')], ('ex:A', 'rdfs:subClassOf', 'ex:C')),
    ('scm-eqc1', [('ex:A', 'owl:equivalentClass', 'ex:B')], ('ex:A', 'rdfs:subClassOf', 'ex:B')),
    ('scm-eqc1-inverse', [('ex:A', 'owl:equivalentClass', 'ex:B')], ('ex:B', 'rdfs:subClassOf', 'ex:A')),
    ('scm-eqc2', [('ex:A', 'rdfs:subClassOf', 'ex:B'), ('ex:B', 'rdfs:subClassOf', 'ex:A')], ('ex:A', 'owl:equivalentClass', 'ex:B')),
    ('scm-spo', [('ex:p', 'rdfs:subPropertyOf', 'ex:q'), ('ex:q', 'rdfs:subPropertyOf', 'ex:r')], ('ex:p', 'rdfs:subPropertyOf', 'ex:r')),
    ('scm-eqp1', [('ex:p', 'owl:equivalentProperty', 'ex:q')], ('ex:p', 'rdfs:subPropertyOf', 'ex:q')),
    ('scm-eqp1-inverse', [('ex:p', 'owl:equivalentProperty', 'ex:q')], ('ex:q', 'rdfs:subPropertyOf', 'ex:p')),
    ('scm-eqp2', [('ex:p', 'rdfs:subPropertyOf', 'ex:q'), ('ex:q', 'rdfs:subPropertyOf', 'ex:p')], ('ex:p', 'owl:equivalentProperty', 'ex:q')),
    ('scm-dom1', [('ex:p', 'rdfs:domain', 'ex:A'), ('ex:A', 'rdfs:subClassOf', 'ex:B')], ('ex:p', 'rdfs:domain', 'ex:B')),
    ('scm-dom2', [('ex:q', 'rdfs:domain', 'ex:A'), ('ex:p', 'rdfs:subPropertyOf', 'ex:q')], ('ex:p', 'rdfs:domain', 'ex:A')),
    ('scm-rng1', [('ex:p', 'rdfs:range', 'ex:A'), ('ex:A', 'rdfs:subClassOf', 'ex:B')], ('ex:p', 'rdfs:range', 'ex:B')),
    ('scm-rng2', [('ex:q', 'rdfs:range', 'ex:A'), ('ex:p', 'rdfs:subPropertyOf', 'ex:q')], ('ex:p', 'rdfs:range', 'ex:A')),
    ('scm-hv', [('ex:R', 'owl:hasValue', 'ex:i'), ('ex:R', 'owl:onProperty', 'ex:p'), ('ex:S', 'owl:hasValue', 'ex:i'),
                ('ex:S', 'owl:onProperty', 'ex:q'), ('ex:p', 'rdfs:subPropertyOf', 'ex:q')], ('ex:R', 'rdfs:subClassOf', 'ex:S')),
    ('scm-svf1', [('ex:R', 'owl:someValuesFrom', 'ex:A'), ('ex:R', 'owl:onProperty', 'ex:p'), ('ex:S', 'owl:someValuesFrom', 'ex:B'),
                  ('ex:S', 'owl:onProperty', 'ex:p'), ('ex:A', 'rdfs:subClassOf', 'ex:B')], ('ex:R', 'rdfs:subClassOf', 'ex:S')),
    ('scm-svf2', [('ex:R', 'owl:someValuesFrom', 'ex:A'), ('ex:R', 'owl:onProperty', 'ex:p'), ('ex:S', 'owl:someValuesFrom', 'ex:A'),
                  ('ex:S', 'owl:onProperty', 'ex:q'), ('ex:p', 'rdfs:subPropertyOf', 'ex:q')], ('ex:R', 'rdfs:subClassOf', 'ex:S')),
    ('scm-avf1', [('ex:R', 'owl:allValuesFrom', 'ex:A'), ('ex:R', 'owl:onProperty', 'ex:p'), ('ex:S', 'owl:allValuesFrom', 'ex:B'),
                  ('ex:S', 'owl:onProperty', 'ex:p'), ('ex:A', 'rdfs:subClassOf', 'ex:B')], ('ex:R', 'rdfs:subClassOf', 'ex:S')),
    ('scm-avf2', [('ex:R', 'owl:allValuesFrom', 'ex:A'), ('ex:R', 'owl:onProperty', 'ex:p'), ('ex:S', 'owl:allValuesFrom', 'ex:A'),
                  ('ex:S', 'owl:onProperty', 'ex:q'), ('ex:p', 'rdfs:subPropertyOf', 'ex:q')], ('ex:S', 'rdfs:subClassOf', 'ex:R')),
    ('eq-diff2', [('ex:g', 'rdf:type', 'owl:AllDifferent'), ('ex:g', 'owl:members', 'ex:l1'), *L('ex:l1', 'ex:a', 'ex:l2'),
                  *L('ex:l2', 'ex:b', 'rdf:nil'), ('ex:a', 'owl:sameAs', 'ex:b')], ('ex:g', V, 'owl2rl:eq-diff2', 'literal')),
    ('eq-diff3', [('ex:g', 'rdf:type', 'owl:AllDifferent'), ('ex:g', 'owl:distinctMembers', 'ex:l1'), *L('ex:l1', 'ex:a', 'ex:l2'),
                  *L('ex:l2', 'ex:b', 'rdf:nil'), ('ex:b', 'owl:sameAs', 'ex:a')], ('ex:g', V, 'owl2rl:eq-diff3', 'literal')),
    ('prp-adp', [('ex:g', 'rdf:type', 'owl:AllDisjointProperties'), ('ex:g', 'owl:members', 'ex:l1'), *L('ex:l1', 'ex:p', 'ex:l2'),
                 *L('ex:l2', 'ex:q', 'rdf:nil'), ('ex:a', 'ex:p', 'ex:b'), ('ex:a', 'ex:q', 'ex:b')], ('ex:a', V, 'owl2rl:prp-adp', 'literal')),
    ('prp-spo2', [('ex:r', 'owl:propertyChainAxiom', 'ex:l1'), *L('ex:l1', 'ex:p', 'ex:l2'), *L('ex:l2', 'ex:q', 'ex:l3'),
                  *L('ex:l3', 'ex:s', 'rdf:nil'), ('ex:a', 'ex:p', 'ex:b'), ('ex:b', 'ex:q', 'ex:c'), ('ex:c', 'ex:s', 'ex:d')],
     ('ex:a', 'ex:r', 'ex:d')),
    ('prp-key', [('ex:C', 'owl:hasKey', 'ex:l1'), *L('ex:l1', 'ex:p', 'ex:l2'), *L('ex:l2', 'ex:q', 'rdf:nil'),
                 ('ex:x', 'rdf:type', 'ex:C'), ('ex:y', 'rdf:type', 'ex:C'), ('ex:x', 'ex:p', 'ex:v'), ('ex:y', 'ex:p', 'ex:v'),
                 ('ex:x', 'ex:q', 'k1', 'literal'), ('ex:y', 'ex:q', 'k1', 'literal')], ('ex:x', 'owl:sameAs', 'ex:y')),
    ('prp-npa2', [('ex:n', 'owl:sourceIndividual', 'ex:a'), ('ex:n', 'owl:assertionProperty', 'ex:p'),
                  ('ex:n', 'owl:targetValue', '5', 'literal'), ('ex:a', 'ex:p', '5', 'literal')], ('ex:n', V, 'owl2rl:prp-npa2', 'literal')),
    ('cls-maxqc1', [('ex:R', 'owl:maxQualifiedCardinality', '0', 'literal', 'xsd:nonNegativeInteger'), ('ex:R', 'owl:onProperty', 'ex:p'),
                    ('ex:R', 'owl:onClass', 'ex:C'), ('ex:u', 'rdf:type', 'ex:R'), ('ex:u', 'ex:p', 'ex:v'), ('ex:v', 'rdf:type', 'ex:C')],
     ('ex:u', V, 'owl2rl:cls-maxqc1', 'literal')),
    ('cls-maxqc2', [('ex:R', 'owl:maxQualifiedCardinality', '0', 'literal', 'xsd:nonNegativeInteger'), ('ex:R', 'owl:onProperty', 'ex:p'),
                    ('ex:R', 'owl:onClass', 'owl:Thing'), ('ex:u', 'rdf:type', 'ex:R'), ('ex:u', 'ex:p', 'ex:v')],
     ('ex:u', V, 'owl2rl:cls-maxqc2', 'literal')),
    ('cls-maxqc3', [('ex:R', 'owl:maxQualifiedCardinality', '1', 'literal', 'xsd:nonNegativeInteger'), ('ex:R', 'owl:onProperty', 'ex:p'),
                    ('ex:R', 'owl:onClass', 'ex:C'), ('ex:u', 'rdf:type', 'ex:R'), ('ex:u', 'ex:p', 'ex:v'), ('ex:v', 'rdf:type', 'ex:C'),
                    ('ex:u', 'ex:p', 'ex:w'), ('ex:w', 'rdf:type', 'ex:C')], ('ex:v', 'owl:sameAs', 'ex:w')),
    ('cls-maxqc4', [('ex:R', 'owl:maxQualifiedCardinality', '1', 'literal', 'xsd:nonNegativeInteger'), ('ex:R', 'owl:onProperty', 'ex:p'),
                    ('ex:R', 'owl:onClass', 'owl:Thing'), ('ex:u', 'rdf:type', 'ex:R'), ('ex:u', 'ex:p', 'ex:v'), ('ex:u', 'ex:p', 'ex:w')],
     ('ex:v', 'owl:sameAs', 'ex:w')),
    ('cls-oo', [('ex:C', 'owl:oneOf', 'ex:l1'), *L('ex:l1', 'ex:a', 'ex:l2'), *L('ex:l2', 'ex:b', 'rdf:nil')], ('ex:b', 'rdf:type', 'ex:C')),
    ('cax-adc', [('ex:g', 'rdf:type', 'owl:AllDisjointClasses'), ('ex:g', 'owl:members', 'ex:l1'), *L('ex:l1', 'ex:A', 'ex:l2'),
                 *L('ex:l2', 'ex:B', 'rdf:nil'), ('ex:x', 'rdf:type', 'ex:A'), ('ex:x', 'rdf:type', 'ex:B')],
     ('ex:x', V, 'owl2rl:cax-adc', 'literal')),
    ('scm-cls', [('ex:A', 'rdf:type', 'owl:Class')], ('ex:A', 'rdfs:subClassOf', 'ex:A')),
    ('scm-cls-equivalent', [('ex:A', 'rdf:type', 'owl:Class')], ('ex:A', 'owl:equivalentClass', 'ex:A')),
    ('scm-cls-thing', [('ex:A', 'rdf:type', 'owl:Class')], ('ex:A', 'rdfs:subClassOf', 'owl:Thing')),
    ('scm-cls-nothing', [('ex:A', 'rdf:type', 'owl:Class')], ('owl:Nothing', 'rdfs:subClassOf', 'ex:A')),
    ('scm-op', [('ex:p', 'rdf:type', 'owl:ObjectProperty')], ('ex:p', 'rdfs:subPropertyOf', 'ex:p')),
    ('scm-op-equivalent', [('ex:p', 'rdf:type', 'owl:ObjectProperty')], ('ex:p', 'owl:equivalentProperty', 'ex:p')),
    ('scm-dp', [('ex:p', 'rdf:type', 'owl:DatatypeProperty')], ('ex:p', 'rdfs:subPropertyOf', 'ex:p')),
    ('scm-dp-equivalent', [('ex:p', 'rdf:type', 'owl:DatatypeProperty')], ('ex:p', 'owl:equivalentProperty', 'ex:p')),
    ('scm-int', [('ex:C', 'owl:intersectionOf', 'ex:l1'), *L('ex:l1', 'ex:A', 'ex:l2'), *L('ex:l2', 'ex:B', 'rdf:nil')],
     ('ex:C', 'rdfs:subClassOf', 'ex:B')),
    ('scm-uni', [('ex:C', 'owl:unionOf', 'ex:l1'), *L('ex:l1', 'ex:A', 'ex:l2'), *L('ex:l2', 'ex:B', 'rdf:nil')],
     ('ex:A', 'rdfs:subClassOf', 'ex:C')),
]

# A curated rule with an exception: a class without a textual definition is flagged (OBO principle of
# textual definitions; the exception skips deprecated classes).
FLAG_RULE = dict(rule_id='kb:class-needs-definition', version=1, kind='kb', stratum=1, priority=0,
                 condition='x is a class, and no textual definition fact exists for x.',
                 action='Flag x as a class that needs a definition.', passage_id='psg:TEST-OD101-S4',
                 body=[['?x', 'rdf:type', 'owl:Class']], head=['?x', 'kb:needsDefinition', 'true', 'literal'],
                 negated=[[['?x', 'skos:definition', '?d']], [['?x', 'owl:deprecated', 'true', 'literal']]],
                 exceptions=[dict(negated_predicate='skos:definition', description='A textual definition exists.'),
                             dict(negated_predicate='owl:deprecated', description='A deprecated class needs no new definition.')])


class OwlRlRuleTests(unittest.TestCase):
    def test_every_rule_derives_its_conclusion_with_a_trace(self):
        names = {r['name'] for r in owl2rl.RULES}
        self.assertEqual(names, {case[0] for case in RULE_CASES})
        for name, asserted, expected in RULE_CASES:
            with self.subTest(rule=name):
                db = new_db()
                ontology.load(db, dict(facts=facts(*asserted)))
                reasoning.reason(db, AS_OF, identity='merge')
                self.assertEqual(derived(db, *expected), 'owl2rl:' + name)

    def test_no_rule_fires_without_its_premises(self):
        db = new_db()
        ontology.load(db, dict(facts=facts(('ex:a', 'ex:p', 'ex:b'))))
        self.assertEqual(reasoning.reason(db, AS_OF)['derived'], 0)

    def test_literal_objects_never_become_subjects(self):
        db = new_db()
        ontology.load(db, dict(facts=facts(('ex:p', 'rdfs:range', 'ex:C'), ('ex:a', 'ex:p', 'text', 'literal'),
                                           ('ex:p', 'rdf:type', 'owl:SymmetricProperty'))))
        reasoning.reason(db, AS_OF)
        self.assertFalse(db.execute("SELECT 1 FROM kb_fact WHERE subject='text'").fetchone())

    def test_transitive_closure_reaches_a_fixed_point_with_cycles(self):
        db = new_db()
        chain = [(f'ex:n{i}', 'ex:partOf', f'ex:n{i + 1}') for i in range(6)] + [('ex:n6', 'ex:partOf', 'ex:n0')]
        ontology.load(db, dict(facts=facts(('ex:partOf', 'rdf:type', 'owl:TransitiveProperty'), *chain)))
        result = reasoning.reason(db, AS_OF)
        pairs = db.execute("SELECT count(*) FROM kb_fact WHERE predicate='ex:partOf'").fetchone()[0]
        self.assertEqual(pairs, 49)
        again = reasoning.reason(db, AS_OF)
        self.assertEqual((result['run_id'], result['derived']), (again['run_id'], again['derived']))


class TraceTests(unittest.TestCase):
    def setUp(self):
        self.db = new_db()
        ontology.load(self.db, dict(facts=facts(('ex:A', 'rdfs:subClassOf', 'ex:B'), ('ex:B', 'rdfs:subClassOf', 'ex:C'),
                                                ('ex:x', 'rdf:type', 'ex:A'))))
        reasoning.reason(self.db, AS_OF)

    def test_every_derived_fact_has_a_rule_and_existing_premises(self):
        db = self.db
        self.assertFalse(db.execute("""SELECT 1 FROM kb_fact f WHERE origin='derived'
            AND NOT EXISTS(SELECT 1 FROM kb_fact_trace t WHERE t.fact_id=f.fact_id)""").fetchone())
        self.assertFalse(db.execute("""SELECT 1 FROM kb_fact_trace t WHERE NOT EXISTS
            (SELECT 1 FROM kb_fact_premise p WHERE p.fact_id=t.fact_id)""").fetchone())
        self.assertFalse(db.execute('PRAGMA foreign_key_check').fetchall())

    def test_explanation_ends_in_asserted_facts_and_cites_passages(self):
        fid = reasoning.fact_id('ex:x', 'rdf:type', 'ex:C')
        trace = reasoning.explain(self.db, fid)
        leaves = [s for s in trace['steps'] if s['origin'] == 'asserted']
        self.assertTrue(leaves)
        self.assertTrue(all(s['passage_id'] == 'psg:TEST-OD101-S3' for s in leaves))
        self.assertTrue(all(s['rule'] for s in trace['steps'] if s['origin'] == 'derived'))
        self.assertIn('psg:TEST-OD101-S3', trace['source_passages'])
        self.assertIn('psg:W3C-OWL2-RL-T7', trace['source_passages'])
        view = {r[0] for r in self.db.execute('SELECT passage_id FROM fact_source_passage WHERE fact_id=?', (fid,))}
        self.assertEqual(view, set(trace['source_passages']))

    def test_rerun_replaces_derived_facts(self):
        with self.assertRaises(sqlite3.IntegrityError):
            with self.db:
                self.db.execute("DELETE FROM kb_fact WHERE subject='ex:x' AND origin='asserted'")
        with self.db:
            reasoning.clear_derived(self.db)
            self.db.execute("DELETE FROM kb_fact WHERE subject='ex:x' AND origin='asserted'")
        reasoning.reason(self.db, AS_OF)
        self.assertFalse(self.db.execute("SELECT 1 FROM kb_fact WHERE subject='ex:x'").fetchone())


class ExceptionTests(unittest.TestCase):
    def test_exception_blocks_the_rule_and_stratification_is_checked(self):
        db = new_db()
        ontology.load(db, dict(rules=[FLAG_RULE], facts=facts(
            ('ex:Step', 'rdf:type', 'owl:Class'), ('ex:Task', 'rdf:type', 'owl:Class'), ('ex:Old', 'rdf:type', 'owl:Class'),
            ('ex:Task', 'skos:definition', 'A unit of work.', 'literal'), ('ex:Old', 'owl:deprecated', 'true', 'literal'))))
        reasoning.reason(db, AS_OF)
        flagged = {r[0] for r in db.execute("SELECT subject FROM kb_fact WHERE predicate='kb:needsDefinition'")}
        self.assertEqual(flagged, {'ex:Step'})
        trace = reasoning.explain(db, reasoning.fact_id('ex:Step', 'kb:needsDefinition', 'true', 'literal'))
        self.assertEqual(trace['steps'][0]['rule']['id'], 'kb:class-needs-definition')
        self.assertIn('psg:TEST-OD101-S4', trace['source_passages'])

    def test_run_order_follows_the_producers_of_each_negated_predicate(self):
        # Two sources store their rules in one stratum. The rule with the exception runs after its producer.
        db = new_db()
        define = dict(rule_id='kb:definition-from-note', version=1, kind='kb', stratum=1, condition='x has a note.',
                      action='The note defines x.', passage_id='psg:TEST-OD101-S4',
                      body=[['?x', 'skos:note', '?n']], head=['?x', 'skos:definition', '?n'])
        ontology.load(db, dict(rules=[dict(FLAG_RULE, stratum=0), define], facts=facts(
            ('ex:Step', 'rdf:type', 'owl:Class'), ('ex:Task', 'rdf:type', 'owl:Class'),
            ('ex:Task', 'skos:note', 'A unit of work.', 'literal'))))
        reasoning.reason(db, AS_OF)
        flagged = {r[0] for r in db.execute("SELECT subject FROM kb_fact WHERE predicate='kb:needsDefinition'")}
        self.assertEqual(flagged, {'ex:Step'})

    def test_two_rules_that_negate_each_other_have_no_order(self):
        db = new_db()
        rules = [dict(rule_id=f'kb:{a}', version=1, kind='kb', stratum=1, condition=f'x is a class without {b}.',
                      action=f'x has {a}.', passage_id='psg:TEST-OD101-S4', body=[['?x', 'rdf:type', 'owl:Class']],
                      head=['?x', f'ex:{a}', 'true', 'literal'], negated=[[['?x', f'ex:{b}', '?v']]],
                      exceptions=[dict(negated_predicate=f'ex:{b}', description='The other value exists.')])
                 for a, b in (('left', 'right'), ('right', 'left'))]
        ontology.load(db, dict(rules=rules, facts=facts(('ex:Step', 'rdf:type', 'owl:Class'))))
        with self.assertRaisesRegex(ValueError, 'not stratified'):
            reasoning.reason(db, AS_OF)

    def test_undeclared_exception_predicate_is_refused(self):
        rule = dict(FLAG_RULE, exceptions=FLAG_RULE['exceptions'][:1])
        with self.assertRaisesRegex(ValueError, 'undeclared exception'):
            reasoning.rule_record(rule)

    def test_validity_dates_select_facts_and_rules(self):
        db = new_db()
        late = dict(FLAG_RULE, rule_id='kb:later-rule', valid_from='2030-01-01')
        old = dict(triple=['ex:y', 'rdf:type', 'ex:A'], passage_id='psg:TEST-OD101-S3', valid_until='2020-01-01')
        ontology.load(db, dict(rules=[late], facts=facts(('ex:A', 'rdfs:subClassOf', 'ex:B'), ('ex:Step', 'rdf:type', 'owl:Class')) + [old]))
        reasoning.reason(db, AS_OF)
        self.assertIsNone(derived(db, 'ex:y', 'rdf:type', 'ex:B'))
        self.assertFalse(db.execute("SELECT 1 FROM kb_fact WHERE predicate='kb:needsDefinition'").fetchone())
        reasoning.reason(db, '2019-06-01')
        self.assertEqual(derived(db, 'ex:y', 'rdf:type', 'ex:B'), 'owl2rl:cax-sco')


    def test_the_newest_rule_version_valid_at_the_date_runs(self):
        db = new_db()
        v1 = dict(FLAG_RULE, valid_until='2027-01-01')
        v2 = dict(FLAG_RULE, version=2, valid_from='2027-01-01', action='Flag x (version 2).')
        ontology.load(db, dict(rules=[v1, v2], facts=facts(('ex:Step', 'rdf:type', 'owl:Class'))))
        fid = reasoning.fact_id('ex:Step', 'kb:needsDefinition', 'true', 'literal')
        for as_of, version in ((AS_OF, 1), ('2027-06-01', 2)):
            reasoning.reason(db, as_of)
            self.assertEqual(reasoning.explain(db, fid)['steps'][0]['rule']['version'], version)


class ListMemberTypeTests(unittest.TestCase):
    def test_a_member_of_a_union_gets_no_list_type(self):
        db = new_db()
        ontology.load(db, dict(facts=facts(
            ('owl:unionOf', 'rdfs:range', 'rdf:List'), ('ex:Union', 'owl:unionOf', 'ex:Part'),
            ('ex:connects', 'rdfs:range', 'ex:Part'), ('ex:bolt', 'ex:connects', 'ex:plate'))))
        reasoning.reason(db, AS_OF)
        self.assertIsNone(derived(db, 'ex:Part', 'rdf:type', 'rdf:List'))
        self.assertEqual(derived(db, 'ex:plate', 'rdf:type', 'ex:Part'), 'owl2rl:prp-rng')


class QueryAndClosureTests(unittest.TestCase):
    def setUp(self):
        self.db = new_db()
        data = dict(
            domains=[dict(domain_id='ontology-engineering', label='Ontology engineering'),
                     dict(domain_id='statistics', label='Statistics')],
            entities=[dict(entity_id='ex:Class', kind='class'), dict(entity_id='ex:ClassStat', kind='concept'),
                      dict(entity_id='ex:Slot', kind='class')],
            meanings=[dict(meaning_id='m1', entity_id='ex:Class', domain_id='ontology-engineering', authority='domain_passage',
                           definition='A set of things with shared properties.', passage_id='psg:TEST-OD101-S3'),
                      dict(meaning_id='m2', entity_id='ex:ClassStat', domain_id='statistics', authority='general_reference',
                           definition='A bin of values in a frequency table.', reference_title='Example reference',
                           reference_uri='https://example.org/class', reference_edition='revision 1',
                           reference_locator='lead section')],
            forms=[dict(meaning_id='m1', written_form='class', language='en', form_type='canonical'),
                   dict(meaning_id='m1', written_form='classes', language='en', form_type='inflection'),
                   dict(meaning_id='m2', written_form='class', language='en', form_type='canonical')],
            occurrences=[dict(passage_id='psg:TEST-OD101-S3', written_form='class', language='en', start_offset=4, method='pattern'),
                         dict(passage_id='psg:TEST-OD101-S3', written_form='slot', language='en', start_offset=9, method='pattern')],
            facts=facts(('ex:Slot', 'rdfs:subClassOf', 'ex:Class')))
        ontology.load(self.db, data)

    def test_closure_reports_ambiguous_unresolved_and_undefined(self):
        report = ontology.closure(self.db)
        self.assertEqual(report['status'], 'OPEN')
        self.assertEqual(report['ambiguous_occurrence']['count'], 1)
        self.assertEqual(report['unresolved_occurrence']['count'], 1)
        self.assertEqual(report['entity_without_definition']['items'], [['ex:Slot']])

    def test_closure_separates_a_read_occurrence_from_one_that_nobody_read(self):
        def occurrence(offset, **review):
            return dict(passage_id='psg:TEST-OD101-S3', written_form='class', language='en', start_offset=offset,
                        method='pattern', **review)
        reason = 'The passage names a school class. No meaning of the form fits.'
        ontology.load(self.db, dict(occurrences=[
            occurrence(20, candidate_meaning_ids=[], review_reason=reason),
            occurrence(30, candidate_meaning_ids=['m1', 'm2'])]))
        report = ontology.closure(self.db)
        offset = 'SELECT start_offset FROM src_entity_occurrence WHERE occurrence_id=?'
        offsets = lambda rows: sorted(self.db.execute(offset, (row[0],)).fetchone()[0] for row in rows)
        self.assertEqual(offsets(report['ambiguous_occurrence']['items']), [4, 30])
        read = report['review']['occurrence_without_choice']['items']
        self.assertEqual((offsets(read), [row[-1] for row in read]), ([20], [reason]))

    def test_query_interface_is_read_only(self):
        rows = ontology.query(self.db, "SELECT label,domain_id FROM entity_label WHERE label='class' ORDER BY domain_id")
        self.assertEqual(rows, [['class', 'ontology-engineering'], ['class', 'statistics']])
        for sql in ("DELETE FROM kb_fact", "INSERT INTO kb_domain VALUES ('x','x',NULL,NULL)", "PRAGMA writable_schema=1"):
            with self.assertRaises(sqlite3.DatabaseError):
                ontology.query(self.db, sql)

    def test_rule_body_with_a_write_is_refused(self):
        bad = dict(rule_id='kb:bad', version=1, kind='kb', condition='c', action='a', passage_id='psg:TEST-OD101-S3',
                   body_sql="DELETE FROM kb_fact")
        with self.assertRaises(ValueError):
            ontology.load(self.db, dict(rules=[bad]))

    def test_competency_question_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'cq.sql'
            path.write_text("""-- CQ: CQ-TEST-01
-- expect: [["ontology-engineering", "A set of things with shared properties."]]
SELECT domain_id,definition FROM entity_definition WHERE entity_id='ex:Class';
-- CQ: CQ-TEST-02
-- expect: [["ex:Class"]]
SELECT object FROM kb_fact WHERE subject='ex:Slot' AND predicate='rdfs:subClassOf';
-- CQ: CQ-TEST-03
-- expect: [["wrong"]]
SELECT 'right';
""")
            results = {r['id']: r['status'] for r in ontology.competency(self.db, path)}
        self.assertEqual(results, {'CQ-TEST-01': 'PASS', 'CQ-TEST-02': 'PASS', 'CQ-TEST-03': 'FAIL'})

    def test_definition_view_gives_the_citation(self):
        row = ontology.query(self.db, "SELECT source_title,source_uri,source_edition,source_locator FROM entity_definition WHERE meaning_id='m1'")
        self.assertEqual(row, [[FIXTURE_DOC['title'], FIXTURE_DOC['url'], '2001', 'Section 3']])

    def test_edition_comparison_lists_changed_passages_and_records(self):
        db = sqlite3.connect(':memory:')
        db.execute('PRAGMA foreign_keys=ON')
        seed = dict(evidence=[dict(FIXTURE_DOC, id=f'E{rev}-{loc}', revision=rev, locator=loc, claim='c')
                              for rev in ('2001', '2002') for loc in ('S1', 'S2', 'S3')], rules=[])
        seed['evidence'] = [e for e in seed['evidence'] if e['id'] not in ('E2001-S3',)]
        relational.build(db, seed)
        ontology.create(db)
        db.execute("INSERT OR IGNORE INTO kb_domain(domain_id,label,parent_domain_id,subject_id) VALUES('general','General',NULL,NULL)")
        sec = dict(db.execute("SELECT t.statement_id,t.section_id FROM source_statement t"))
        digest = lambda c: c * 64  # noqa: E731
        passages = [dict(passage_id=f'P{k}', section_id=v, statement_id=k, locator=k.split('-')[1],
                         span_sha256=digest('b' if k == 'E2002-S2' else 'a')) for k, v in sec.items()]
        ontology.load(db, dict(passages=passages, domains=[], entities=[dict(entity_id='ex:A', kind='class')],
                               meanings=[dict(meaning_id='mA', entity_id='ex:A', domain_id='general', authority='domain_passage',
                                              definition='d', passage_id='PE2001-S2')]))
        old = db.execute("SELECT edition_id FROM document_edition WHERE revision='2001'").fetchone()[0]
        new = db.execute("SELECT edition_id FROM document_edition WHERE revision='2002'").fetchone()[0]
        diff = ontology.compare_editions(db, old, new)
        self.assertEqual((diff['added'], diff['removed'], diff['changed'], diff['unchanged']), (['S3'], [], ['S2'], 1))
        self.assertEqual(diff['affected']['kb_meaning'], ['mA'])


class RdfPropertyMigrationTests(unittest.TestCase):
    def test_relation_preserves_literal_and_iri_objects_for_generic_property(self):
        db = new_db()
        self.addCleanup(db.close)
        ontology.load(db, dict(
            namespaces={'ex': 'https://example.test/'},
            entities=[dict(entity_id='ex:generic', kind='rdf_property')],
            facts=facts(('ex:source', 'ex:generic', 'ex:target'),
                        ('ex:source', 'ex:generic', 'ex:target', 'literal')),
        ))
        self.assertEqual(db.execute(
            "SELECT object,object_kind FROM relation WHERE predicate='ex:generic' ORDER BY object_kind"
        ).fetchall(), [('ex:target', 'entity'), ('ex:target', 'literal')])

    def test_in_place_migration_preserves_table_constraints_views_triggers_and_links(self):
        with closing(sqlite3.connect(':memory:')) as db:
            relational.build(db, fixture_seed())
            script=(ROOT/'kb'/'ontology.sql').read_text().replace(
                ontology.NEW_ENTITY_KIND_CHECK,ontology.OLD_ENTITY_KIND_CHECK).replace(
                "p.kind IN ('object_property','datatype_property','rdf_property')",
                "p.kind IN ('object_property','datatype_property')")
            db.executescript(script)
            ontology.use_as_of(db,AS_OF)
            db.execute('PRAGMA foreign_keys=ON')
            db.execute("INSERT INTO kb_entity(entity_id,kind) VALUES('old','class')")
            db.execute("INSERT INTO kb_namespace(prefix,iri) VALUES('rdf','http://www.w3.org/1999/02/22-rdf-syntax-ns#')")
            db.execute("INSERT INTO kb_domain(domain_id,label) VALUES('general','General')")
            db.execute("INSERT INTO kb_meaning(meaning_id,entity_id,domain_id,definition,authority,reference_title,"
                       "reference_uri,reference_edition,reference_locator) VALUES"
                       "('m','old','general','old value','general_reference','title','urn:test','1','1')")
            db.execute('CREATE INDEX custom_entity_kind ON kb_entity(kind)')
            db.execute('CREATE VIEW custom_entity_link AS SELECT entity_id FROM kb_entity')
            db.execute('CREATE TRIGGER custom_entity_guard BEFORE INSERT ON kb_entity '
                       "WHEN NEW.entity_id='blocked' BEGIN SELECT raise(ABORT,'blocked'); END")
            db.execute('CREATE TRIGGER custom_relation_guard INSTEAD OF DELETE ON relation '
                       "BEGIN SELECT raise(ABORT,'read only'); END")
            db.commit()
            def schema():
                return dict(db.execute("SELECT name,sql FROM sqlite_schema WHERE name NOT IN ('kb_entity','relation')"))
            other=schema()
            initial=list(db.execute('SELECT rowid,* FROM kb_entity'))
            with ontology.rdf_property_transaction(db,rollback=True):
                self.assertTrue(ontology.migrate_rdf_property_kind(db))
                self.assertEqual(schema(),other)
                self.assertEqual(list(db.execute('SELECT rowid,* FROM kb_entity')),initial)
                db.execute("INSERT INTO kb_entity(entity_id,kind) VALUES('prop','rdf_property')")
            self.assertEqual(list(db.execute('SELECT rowid,* FROM kb_entity')),initial)
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO kb_entity(entity_id,kind) VALUES('prop','rdf_property')")
            db.rollback()
            with ontology.rdf_property_transaction(db):
                self.assertTrue(ontology.migrate_rdf_property_kind(db))
                self.assertFalse(ontology.migrate_rdf_property_kind(db))
                db.execute("INSERT INTO kb_entity(entity_id,kind) VALUES('prop','rdf_property')")
            self.assertEqual(schema(),other)
            self.assertEqual(db.execute('PRAGMA foreign_keys').fetchone(),(1,))
            self.assertEqual(db.execute('SELECT entity_id FROM kb_meaning').fetchall(),[('old',)])
            self.assertEqual(db.execute('SELECT entity_id FROM custom_entity_link ORDER BY entity_id').fetchall(),
                             [('old',),('prop',)])
            with self.assertRaisesRegex(sqlite3.IntegrityError,'blocked'):
                db.execute("INSERT INTO kb_entity(entity_id,kind) VALUES('blocked','rdf_property')")
            tb=ontology.export_turtle(db)
            self.assertIn('rdf:Property',tb)
            self.assertNotIn('owl:ObjectProperty',tb)


class ExportTests(unittest.TestCase):
    def test_turtle_export_and_optional_owl_check(self):
        db = new_db()
        ontology.load(db, dict(entities=[dict(entity_id='ex:A', kind='class'), dict(entity_id='ex:B', kind='class')],
                               namespaces={'ex': 'https://example.org/onto#'},
                               facts=facts(('ex:A', 'owl:disjointWith', 'ex:B'), ('ex:x', 'rdf:type', 'ex:A'),
                                           ('ex:x', 'rdfs:label', 'x "one"', 'literal'))))
        text = ontology.export_turtle(db)
        self.assertIn('@prefix ex: <https://example.org/onto#> .', text)
        self.assertIn('ex:A owl:disjointWith ex:B .', text)
        self.assertIn('ex:x rdfs:label "x \\"one\\"" .', text)
        import owlrl  # noqa: F401  # pyproject.toml declares owlrl; the OWL 2 RL check needs it.
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / 'good.ttl'
            good.write_text(text)
            self.assertTrue(ontology.check_owl(good)['consistent'])
            ontology.load(db, dict(facts=facts(('ex:x', 'rdf:type', 'ex:B'))))
            bad = Path(tmp) / 'bad.ttl'
            bad.write_text(ontology.export_turtle(db))
            report = ontology.check_owl(bad)
            self.assertFalse(report['consistent'])
            reasoning.reason(db, AS_OF)
            self.assertEqual(derived(db, 'ex:x', V, 'owl2rl:cax-dw', 'literal'), 'owl2rl:cax-dw')

    def test_export_does_not_narrow_a_shacl_publisher_property(self):
        from rdflib import Graph, URIRef
        from rdflib.namespace import OWL, RDF

        with closing(new_db()) as db:
            db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('shacl','W3C','SHACL')")
            db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) "
                       "VALUES('ed:OC-S016-shacl','shacl','test','fixture','https://www.w3.org/ns/shacl#')")
            db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('shacl','ed:OC-S016-shacl','source')")
            ontology.load(db, dict(namespaces={'sh': 'http://www.w3.org/ns/shacl#'},
                                   passages=[dict(passage_id='shacl', section_id='shacl', locator='OC-S016-shacl.ttl:10')],
                                   entities=[dict(entity_id='sh:testProperty',kind='object_property'),
                                             dict(entity_id='sh:supportedProperty',kind='object_property'),
                                             dict(entity_id='sh:unrelated',kind='object_property'),
                                             dict(entity_id='sh:parameter',kind='individual')],
                                   facts=[dict(row, passage_id='shacl') for row in
                                          facts(('sh:testProperty','rdf:type','rdf:Property'),
                                                ('sh:supportedProperty','rdf:type','rdf:Property'),
                                                ('sh:parameter','rdf:type','sh:Parameter'))]
                                   +facts(('sh:supportedProperty','rdf:type','owl:ObjectProperty'),
                                          ('sh:unrelated','rdf:type','rdf:Property'))))
            graph = Graph().parse(data=ontology.export_turtle(db), format='turtle')
            shacl = 'http://www.w3.org/ns/shacl#'
            generic = URIRef(shacl+'testProperty')
            self.assertIn((generic,RDF.type,RDF.Property),graph)
            self.assertNotIn((generic,RDF.type,OWL.ObjectProperty),graph)
            self.assertIn((URIRef(shacl+'supportedProperty'),RDF.type,OWL.ObjectProperty),graph)
            self.assertIn((URIRef(shacl+'unrelated'),RDF.type,OWL.ObjectProperty),graph)
            self.assertIn((URIRef(shacl+'parameter'),RDF.type,URIRef(shacl+'Parameter')),graph)
            self.assertNotIn((URIRef(shacl+'parameter'),RDF.type,OWL.NamedIndividual),graph)

    def test_layer_writes_no_digest_record_into_the_knowledge_base(self):
        db = new_db()
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        self.assertNotIn('kb_ontology_release', tables)
        self.assertNotIn('kb_ontology_release', ontology.ONTOLOGY_TABLES)
        self.assertFalse(hasattr(ontology, 'seal'))
        self.assertFalse(hasattr(ontology, 'verify'))
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / 'kb.sqlite3'
            for command in ('seal', 'verify'):
                out = subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'ontology.py'), '--db', str(file),
                                      command], capture_output=True, text=True)
                self.assertEqual(out.returncode, 2, out.stderr)
                self.assertIn('invalid choice', out.stderr)

    def test_create_drops_the_digest_table_of_an_earlier_layer_and_keeps_its_rows(self):
        import resource_store
        db = new_db()
        with db:
            db.execute('CREATE TABLE kb_ontology_release(release_id TEXT PRIMARY KEY, rows_sha256 TEXT NOT NULL, '
                       'author TEXT NOT NULL, reviewer TEXT NOT NULL, reviewed_at TEXT NOT NULL, '
                       'CHECK(author<>reviewer))')
            db.execute("INSERT INTO kb_ontology_release VALUES('r1','abc','author','reviewer','2026-01-01')")
        resource_store.public_only(db)
        ontology.create(db)
        self.assertIsNone(db.execute("SELECT 1 FROM sqlite_schema WHERE name='kb_ontology_release'").fetchone())
        kept = db.execute("SELECT record,reason FROM hist_record_withdrawal WHERE table_name='kb_ontology_release'").fetchall()
        self.assertEqual(len(kept), 1)
        self.assertEqual(json.loads(kept[0][0])['release_id'], 'r1')
        self.assertEqual(kept[0][1], ontology.DIGEST_TABLE_REASON)
        resource_store.public_only(db)

    def test_kb_code_and_documentation_name_no_digest_table_and_no_seal_command(self):
        # The upgrade of an earlier layer names the digest table to drop it: these counts are the only occurrences.
        upgrade_names = {'kb/ontology.py': 1, 'kb/resource_store.py': 1, 'kb/ONTOLOGY.md': 1, 'kb/CODE-RECORD.md': 1}
        files = sorted(p for p in (ROOT / 'kb').rglob('*')
                       if p.is_file() and p.suffix in ('.py', '.sql', '.md', '.json'))
        files += [ROOT / 'skills' / 'knowledge-curation' / 'SKILL.md', ROOT / 'skills' / 'knowledge-search' / 'SKILL.md']
        self.assertTrue(files)
        for path in files:
            text = path.read_text(encoding='utf-8')
            name = path.relative_to(ROOT).as_posix()
            with self.subTest(file=name):
                self.assertEqual(text.count('kb_ontology_release'), upgrade_names.get(name, 0))
                self.assertNotRegex(text, r"ontology\.py[^\n]* seal\b|`seal`|'seal'|\bseal RELEASE")


class EngineCorrectnessTests(unittest.TestCase):
    def test_facts_of_a_higher_stratum_are_closed_under_lower_rules(self):
        db = new_db()
        rule = dict(rule_id='kb:typed', version=1, kind='kb', stratum=1, condition='x is marked.', action='x is an A.',
                    passage_id='psg:TEST-OD101-S4', body=[['?x', 'ex:marked', 'yes', 'literal']], head=['?x', 'rdf:type', 'ex:A'])
        ontology.load(db, dict(rules=[rule], facts=facts(('ex:A', 'rdfs:subClassOf', 'ex:B'), ('ex:x', 'ex:marked', 'yes', 'literal'))))
        reasoning.reason(db, AS_OF)
        self.assertEqual(derived(db, 'ex:x', 'rdf:type', 'ex:A'), 'kb:typed')
        self.assertEqual(derived(db, 'ex:x', 'rdf:type', 'ex:B'), 'owl2rl:cax-sco')

    def test_an_expired_asserted_fact_does_not_block_its_derivation(self):
        db = new_db()
        old = dict(triple=['ex:x', 'rdf:type', 'ex:B'], passage_id='psg:TEST-OD101-S3', valid_until='2020-01-01')
        ontology.load(db, dict(facts=facts(('ex:A', 'rdfs:subClassOf', 'ex:B'), ('ex:x', 'rdf:type', 'ex:A')) + [old]))
        result = reasoning.reason(db, AS_OF)
        fid = reasoning.fact_id('ex:x', 'rdf:type', 'ex:B')
        self.assertEqual(reasoning.explain(db, fid)['steps'][0]['rule']['id'], 'owl2rl:cax-sco')
        self.assertGreaterEqual(result['derived'], 1)

    def test_a_raw_rule_with_an_undeclared_negation_is_refused(self):
        db = new_db()
        body = ("SELECT f.subject,'ex:q',f.object,f.object_kind,json_array(f.fact_id) FROM active_fact f WHERE f.predicate='ex:p' "
                "AND NOT EXISTS(SELECT 1 FROM active_fact g WHERE g.subject=f.subject AND g.predicate='ex:q')")
        rule = dict(rule_id='kb:raw', version=1, kind='kb', condition='c', action='a', passage_id='psg:TEST-OD101-S3',
                    head_predicate='ex:q', body_sql=body)
        with self.assertRaisesRegex(ValueError, 'declare each negated predicate'):
            ontology.load(db, dict(rules=[rule]))
        with db:
            db.execute("INSERT INTO kb_inference_rule(rule_id,version,kind,condition,action,head_predicate,body_sql,passage_id) "
                       "VALUES ('kb:raw',1,'kb','c','a','ex:q',?,'psg:TEST-OD101-S3')", (body,))
        with self.assertRaisesRegex(ValueError, 'not stratified'):
            reasoning.reason(db, AS_OF)

    def test_a_rule_must_derive_its_declared_head_predicate(self):
        db = new_db()
        body = "SELECT f.subject,'ex:other',f.object,f.object_kind,json_array(f.fact_id) FROM active_fact f WHERE f.predicate='ex:p'"
        ontology.load(db, dict(rules=[dict(rule_id='kb:head', version=1, kind='kb', condition='c', action='a', head_predicate='ex:q',
                                           passage_id='psg:TEST-OD101-S3', body_sql=body)], facts=facts(('ex:a', 'ex:p', 'ex:b'))))
        with self.assertRaisesRegex(ValueError, 'declares head predicate'):
            reasoning.reason(db, AS_OF)

    def test_a_rule_body_reads_facts_only_through_active_fact(self):
        db = new_db()
        body = "SELECT subject,'ex:q',object,object_kind,json_array(fact_id) FROM kb_fact WHERE predicate='ex:p'"
        with self.assertRaises(ValueError):
            ontology.load(db, dict(rules=[dict(rule_id='kb:direct', version=1, kind='kb', condition='c', action='a',
                                               passage_id='psg:TEST-OD101-S3', body_sql=body)]))

    def test_a_negation_broken_by_a_later_round_stops_the_run(self):
        db = new_db()
        rule = dict(rule_id='kb:mark', version=1, kind='kb', stratum=1, condition='x is an A without flag.', action='Mark x.',
                    passage_id='psg:TEST-OD101-S4', body=[['?x', 'rdf:type', 'ex:A']], head=['?x', 'ex:marked', 'yes', 'literal'],
                    negated=[[['?x', 'ex:flag', '?v']]], exceptions=[dict(negated_predicate='ex:flag', description='A flag exists.')])
        ontology.load(db, dict(rules=[rule], facts=facts(('ex:x', 'rdf:type', 'ex:A'), ('ex:marked', 'rdfs:subPropertyOf', 'ex:flag'))))
        with self.assertRaisesRegex(ValueError, 'not stratified'):
            reasoning.reason(db, AS_OF)

    def test_intersection_premises_cite_the_list_facts(self):
        db = new_db()
        case = dict((c[0], c) for c in RULE_CASES)['cls-int1']
        ontology.load(db, dict(facts=facts(*case[1])))
        reasoning.reason(db, AS_OF)
        trace = reasoning.explain(db, reasoning.fact_id('ex:x', 'rdf:type', 'ex:C'))
        cls_int1 = [s for s in trace['steps'] if s['rule'] and s['rule']['id'] == 'owl2rl:cls-int1'][0]
        cited = {tuple(s['triple']) for s in trace['steps'] if s['fact_id'] in cls_int1['premises']}
        self.assertTrue({('ex:l1', 'rdf:first', 'ex:A'), ('ex:l1', 'rdf:rest', 'ex:l2'), ('ex:l2', 'rdf:first', 'ex:B'),
                         ('ex:C', 'owl:intersectionOf', 'ex:l1')} <= cited)

    def test_typed_and_language_literals_are_different_facts(self):
        db = new_db()
        ontology.load(db, dict(facts=[
            dict(triple=['ex:a', 'rdfs:label', 'five'], object_kind='literal', language='en', passage_id='psg:TEST-OD101-S3'),
            dict(triple=['ex:a', 'rdfs:label', 'five'], object_kind='literal', language='fr', passage_id='psg:TEST-OD101-S3'),
            dict(triple=['ex:a', 'rdfs:label', 'five'], object_kind='literal', passage_id='psg:TEST-OD101-S3'),
            dict(triple=['ex:a', 'ex:p', 'five'], object_kind='literal', datatype='xsd:string', passage_id='psg:TEST-OD101-S3'),
            dict(triple=['ex:p', 'rdfs:subPropertyOf', 'ex:q'], passage_id='psg:TEST-OD101-S3')]))
        self.assertEqual(db.execute("SELECT count(*) FROM kb_fact WHERE predicate='rdfs:label'").fetchone()[0], 3)
        reasoning.reason(db, AS_OF)
        self.assertEqual(db.execute("SELECT datatype FROM kb_fact WHERE predicate='ex:q'").fetchone()[0], 'xsd:string')

    def test_upgrade_of_an_earlier_layer(self):
        db = new_db()
        ontology.load(db, dict(facts=[dict(triple=['ex:a', 'rdfs:label', 'one'], object_kind='literal', language='en',
                                           passage_id='psg:TEST-OD101-S3')]))
        sql = db.execute("SELECT sql FROM sqlite_schema WHERE name='kb_fact'").fetchone()[0]
        with db:
            db.execute('PRAGMA writable_schema=ON')
            db.execute("UPDATE sqlite_schema SET sql=? WHERE name='kb_fact'",
                       (sql.replace('UNIQUE(subject,predicate,object,object_kind,datatype,language)',
                                    'UNIQUE(subject,predicate,object,object_kind)'),))
            db.execute('PRAGMA writable_schema=OFF')
        db.execute("UPDATE kb_fact SET fact_id=? WHERE predicate='rdfs:label'", (reasoning.fact_id('ex:a', 'rdfs:label', 'one', 'literal'),))
        db.commit()
        ontology.create(db)
        sql = db.execute("SELECT sql FROM sqlite_schema WHERE name='kb_fact'").fetchone()[0]
        self.assertIn('UNIQUE(subject,predicate,object,object_kind,datatype,language)', sql)
        self.assertEqual(db.execute("SELECT fact_id FROM kb_fact WHERE predicate='rdfs:label'").fetchone()[0],
                         reasoning.fact_id('ex:a', 'rdfs:label', 'one', 'literal', None, 'en'))
        self.assertFalse(db.execute('PRAGMA foreign_key_check').fetchall())


class RecordUpdateTests(unittest.TestCase):
    def test_load_fills_a_null_digest_and_a_null_meaning_and_refuses_other_changes(self):
        db = new_db()
        ontology.load(db, dict(
            entities=[dict(entity_id='ex:Step', kind='class')],
            meanings=[dict(meaning_id='mS', entity_id='ex:Step', domain_id='general', authority='domain_passage',
                           definition='A unit of a method.', passage_id='psg:TEST-OD101-S3')],
            forms=[dict(meaning_id='mS', written_form='step', language='en', form_type='canonical')],
            occurrences=[dict(passage_id='psg:TEST-OD101-S3', written_form='step', language='en', start_offset=3, method='pattern')]))
        passage = db.execute("SELECT * FROM src_source_passage WHERE passage_id='psg:TEST-OD101-S3'").fetchone()
        record = dict(passage_id=passage[0], section_id=passage[1], statement_id=passage[2], ordinal=passage[3], locator=passage[4])
        ontology.load(db, dict(passages=[dict(record, span_sha256='a' * 64)],
                               occurrences=[dict(passage_id='psg:TEST-OD101-S3', written_form='step', language='en', start_offset=3,
                                                 method='pattern', meaning_id='mS')]))
        self.assertEqual(db.execute("SELECT span_sha256 FROM src_source_passage WHERE passage_id='psg:TEST-OD101-S3'").fetchone()[0], 'a' * 64)
        self.assertEqual(db.execute('SELECT meaning_id FROM src_entity_occurrence').fetchone()[0], 'mS')
        with self.assertRaisesRegex(ValueError, 'different value'):
            ontology.load(db, dict(passages=[dict(record, span_sha256='b' * 64)]))
        with self.assertRaisesRegex(ValueError, 'different value'):
            ontology.load(db, dict(passages=[dict(record, locator='Section 9')]))

    def test_decisions_marked_meanings_coverage_and_structure(self):
        db = new_db()
        ontology.load(db, dict(
            entities=[dict(entity_id='ex:Step', kind='class'), dict(entity_id='ex:Term', kind='class'),
                      dict(entity_id='ex:p', kind='object_property')],
            meanings=[dict(meaning_id='mS', entity_id='ex:Step', domain_id='general', authority='domain_passage',
                           definition='A unit of a method.', passage_id='psg:TEST-OD101-S3'),
                      dict(meaning_id='mT', entity_id='ex:Term', domain_id='general', authority='domain_passage',
                           definition='', passage_id='psg:TEST-OD101-S4')],
            forms=[dict(meaning_id='mS', written_form='step', language='en', form_type='canonical'),
                   dict(meaning_id='mT', written_form='term', language='en', form_type='canonical')],
            occurrences=[dict(passage_id='psg:TEST-OD101-S3', written_form='the method', language='en', start_offset=0, method='statistical')],
            facts=facts(('ex:Step', 'rdfs:subClassOf', 'owl:Thing'))))
        report = ontology.closure(db)
        self.assertEqual((report['status'], report['marked_meaning']['count'], report['unresolved_occurrence']['count']), ('OPEN', 1, 1))
        ontology.load(db, dict(decisions=[dict(written_form='the method', language='en', decision='not_a_term',
                                               reason='A determiner phrase.')]))
        self.assertEqual(ontology.closure(db)['unresolved_occurrence']['count'], 0)
        section = db.execute("SELECT section_id FROM src_source_passage WHERE passage_id='psg:TEST-OD101-S3'").fetchone()[0]
        ontology.load(db, dict(passages=[dict(passage_id='psg:new', section_id=section, ordinal=5, locator='Section 3, item 2')],
                               facts=[dict(triple=['ex:Step', 'ex:p', 'ex:Term'], passage_id='psg:new')]))
        covered = ontology.coverage(db)
        self.assertEqual(covered['status'], 'PARTIAL')
        self.assertEqual(covered['cited_passage_without_summary']['items'], [['psg:new']])
        shape = ontology.structure(db)
        self.assertEqual(shape['class_without_superclass']['items'], [['ex:Term']])
        self.assertEqual(shape['property_without_domain']['items'], [['ex:p']])
        self.assertIn(['ex:p', 'object_property'], shape['entity_without_relation']['items'])

    def test_document_without_recognition(self):
        db = new_db()
        ontology.load(db, dict(passages=[], occurrences=[]))
        self.assertTrue(ontology.coverage(db)['document_without_recognition']['count'] >= 1)

    def test_competency_lookup_is_reported(self):
        db = new_db()
        ontology.load(db, dict(entities=[dict(entity_id='ex:Slot', kind='class'), dict(entity_id='ex:Class', kind='class')],
                               facts=facts(('ex:Slot', 'rdfs:subClassOf', 'ex:Class'))))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'cq.sql'
            path.write_text("""-- CQ: CQ-LOOKUP
-- expect: [["ex:Class"]]
SELECT entity_id FROM kb_entity WHERE entity_id='ex:Class';
-- CQ: CQ-JOIN
-- expect: [["ex:Class"]]
SELECT object FROM kb_fact WHERE subject='ex:Slot' AND predicate='rdfs:subClassOf';
""")
            results = {r['id']: r['status'] for r in ontology.competency(db, path)}
        self.assertEqual(results, {'CQ-LOOKUP': 'LOOKUP', 'CQ-JOIN': 'PASS'})

    def test_edition_comparison_keeps_passages_with_one_locator_apart(self):
        db = sqlite3.connect(':memory:')
        db.execute('PRAGMA foreign_keys=ON')
        seed = dict(evidence=[dict(FIXTURE_DOC, id=f'E{rev}-S1', revision=rev, locator='S1', claim='c') for rev in ('2001', '2002')],
                    rules=[])
        relational.build(db, seed)
        ontology.create(db)
        db.execute("INSERT OR IGNORE INTO kb_domain(domain_id,label,parent_domain_id,subject_id) VALUES('general','General',NULL,NULL)")
        sec = dict(db.execute('SELECT statement_id,section_id FROM source_statement'))
        passages = []
        for statement, section in sec.items():
            for n in range(3):
                digest = None if (statement == 'E2002-S1' and n == 2) else ('b' if (statement == 'E2002-S1' and n == 1) else 'a') * 64
                passages.append(dict(passage_id=f'{statement}-{n}', section_id=section, ordinal=n, locator='S1', span_sha256=digest))
        ontology.load(db, dict(passages=passages))
        old = db.execute("SELECT edition_id FROM document_edition WHERE revision='2001'").fetchone()[0]
        new = db.execute("SELECT edition_id FROM document_edition WHERE revision='2002'").fetchone()[0]
        diff = ontology.compare_editions(db, old, new)
        self.assertEqual((diff['changed'], diff['no_digest'], diff['unchanged']), (['S1 #2'], ['S1 #3'], 1))

    def test_load_writes_a_fact_with_unknown_terms_and_closure_lists_each_term(self):
        db = new_db()
        result = ontology.load(db, dict(facts=facts(('dcat:inCatalog', 'rdf:type', 'ex:UnknownClass'))))
        self.assertEqual(result['inserted'].get('kb_fact'), 1)
        fact_id = db.execute("""SELECT fact_id FROM kb_fact WHERE subject='dcat:inCatalog' AND predicate='rdf:type'
            AND object='ex:UnknownClass' AND origin='asserted'""").fetchone()[0]
        rows = db.execute('SELECT fact_id,term FROM fact_unknown_term WHERE fact_id=? ORDER BY 2', (fact_id,)).fetchall()
        self.assertEqual(rows, [(fact_id, 'dcat:inCatalog'), (fact_id, 'ex:UnknownClass')])


class ExportMappingTests(unittest.TestCase):
    def test_export_uses_the_iri_and_one_preferred_label_per_language(self):
        db = new_db()
        ontology.load(db, dict(
            namespaces={'ex': 'https://example.org/onto#'},
            domains=[dict(domain_id='d1', label='D1'), dict(domain_id='d2', label='D2')],
            entities=[dict(entity_id='ex:Thing1', iri='https://example.org/id/T1', kind='class'), dict(entity_id='ex:B', kind='class')],
            meanings=[dict(meaning_id='m1', entity_id='ex:Thing1', domain_id='d1', authority='domain_passage', definition='First.',
                           passage_id='psg:TEST-OD101-S3'),
                      dict(meaning_id='m2', entity_id='ex:Thing1', domain_id='d2', authority='domain_passage', definition='Second.',
                           passage_id='psg:TEST-OD101-S4')],
            forms=[dict(meaning_id='m1', written_form='thing', language='en', form_type='canonical'),
                   dict(meaning_id='m2', written_form='item', language='en', form_type='canonical'),
                   dict(meaning_id='m2', written_form='thing', language='en', form_type='synonym')],
            facts=facts(('ex:Thing1', 'rdfs:subClassOf', 'ex:B'))))
        text = ontology.export_turtle(db)
        self.assertNotIn('ex:Thing1', text)
        self.assertIn('<https://example.org/id/T1> rdfs:subClassOf ex:B .', text)
        self.assertEqual(text.count('skos:prefLabel'), 1)
        self.assertIn('<https://example.org/id/T1> skos:prefLabel "item"@en .', text)
        self.assertIn('<https://example.org/id/T1> skos:altLabel "thing"@en .', text)
        self.assertNotIn('skos:altLabel "item"', text)
        self.assertNotIn('<https://example.org/id/T1> skos:definition', text)
        self.assertEqual(text.count('kb:hasMeaning'), 2)


P3 = 'psg:TEST-OD101-S3'


def kb_rule(rule_id, version, body, head, filters=(), **extra):
    return dict(rule_id=rule_id, version=version, kind='kb', condition='c', action='a', passage_id=P3, body=body,
                head=head, filters=list(filters), **extra)


class Iteration2Tests(unittest.TestCase):
    def setUp(self):
        self.db = new_db()
        self.document = self.db.execute("SELECT d.document_id FROM source_document d WHERE title LIKE 'Ontology Development%'").fetchone()[0]

    def test_a_meaning_without_definition_is_replaced_by_a_new_meaning_and_closed(self):
        empty = dict(meaning_id='mP', entity_id='ex:Term', domain_id='general', authority='domain_passage',
                     definition='', passage_id=P3)
        ontology.load(self.db, dict(entities=[dict(entity_id='ex:Term', kind='class')], meanings=[empty],
                                    forms=[dict(meaning_id='mP', written_form='term', language='en', form_type='canonical')]))
        self.assertEqual(ontology.closure(self.db)['marked_meaning']['count'], 1)
        with self.assertRaisesRegex(ValueError, 'definition holds a different value'):
            ontology.load(self.db, dict(meanings=[dict(empty, definition='A word with a fixed meaning in a field.')]))
        ontology.load(self.db, dict(
            meanings=[dict(empty, valid_until='2000-01-01'),
                      dict(empty, meaning_id='mD', definition='A word with a fixed meaning in a field.')],
            forms=[dict(meaning_id='mD', written_form='term', language='en', form_type='canonical')]))
        report = ontology.closure(self.db)
        self.assertEqual((report['marked_meaning']['count'], report['entity_without_definition']['count']), (0, 0))
        self.assertEqual(ontology.query(self.db, "SELECT meaning_id FROM entity_definition WHERE entity_id='ex:Term'"), [['mD']])

    def test_one_canonical_label_of_two_entities_in_one_domain_is_listed(self):
        ontology.load(self.db, dict(
            entities=[dict(entity_id='ex:A', kind='class'), dict(entity_id='ex:B', kind='individual')],
            meanings=[dict(meaning_id=m, entity_id=e, domain_id='general', authority='domain_passage', definition='d',
                           passage_id=P3) for m, e in (('mA', 'ex:A'), ('mB', 'ex:B'))],
            forms=[dict(meaning_id=m, written_form='step one', language='en', form_type='canonical') for m in ('mA', 'mB')]))
        report = ontology.structure(self.db)
        self.assertEqual(report['shared_canonical_label']['items'], [['general', 'step one', 'en', 'ex:A,ex:B']])
        self.assertEqual(report['status'], 'INCOMPLETE')

    def test_candidates_need_a_meaning_or_a_decision(self):
        self.assertIn(self.document, [r[0] for r in ontology.coverage(self.db)['document_without_term_run']['items']])
        ontology.load(self.db, dict(candidates=[
            dict(document_id=self.document, term='graph pattern', method='statistical', count=9),
            dict(document_id=self.document, term='www example', method='statistical', count=4, noise='url')]))
        self.assertNotIn(self.document, [r[0] for r in ontology.coverage(self.db)['document_without_term_run']['items']])
        report = ontology.closure(self.db)
        self.assertEqual([r[1] for r in report['untriaged_candidate']['items']], ['graph pattern', 'www example'])
        # A candidate without a language gets the tag und, not en.
        self.assertEqual(ontology.query(self.db, 'SELECT DISTINCT language FROM tmp_build_term_candidate'), [['und']])
        ontology.load(self.db, dict(decisions=[dict(written_form='www example', language='und', decision='not_a_term',
                                                    reason='A URL fragment.')]))
        self.assertEqual([r[1] for r in ontology.closure(self.db)['untriaged_candidate']['items']], ['graph pattern'])

    def test_withdraw_removes_a_form_with_its_occurrences_and_keeps_the_record(self):
        ontology.load(self.db, dict(
            entities=[dict(entity_id='ex:Kind', kind='class')],
            meanings=[dict(meaning_id='mK', entity_id='ex:Kind', domain_id='general', authority='domain_passage',
                           definition='A group of things.', passage_id=P3)],
            forms=[dict(meaning_id='mK', written_form='kind', language='en', form_type='canonical'),
                   dict(meaning_id='mK', written_form='type', language='en', form_type='synonym')],
            occurrences=[dict(passage_id=P3, written_form='type', language='en', start_offset=1, method='pattern', meaning_id='mK'),
                         dict(passage_id=P3, written_form='kind', language='en', start_offset=9, method='pattern', meaning_id='mK')]))
        with self.assertRaisesRegex(ValueError, 'reason'):
            ontology.withdraw(self.db, dict(forms=[dict(meaning_id='mK', written_form='type', language='en')]))
        result = ontology.withdraw(self.db, dict(reason='A common word gives false matches.', date='2026-12-07',
                                                 forms=[dict(meaning_id='mK', written_form='type', language='en')]))
        self.assertEqual(result['removed'], {'kb_meaning_form': 1, 'src_entity_occurrence': 1, 'kb_lexical_form': 1})
        self.assertEqual(self.db.execute("SELECT count(*) FROM kb_lexical_form WHERE written_form='type'").fetchone()[0], 0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM src_entity_occurrence').fetchone()[0], 1)
        stored = [json.loads(r[0]) for r in self.db.execute("SELECT record FROM hist_record_withdrawal WHERE table_name='kb_lexical_form'")]
        self.assertEqual(stored[0]['written_form'], 'type')
        self.assertEqual(ontology.closure(self.db)['status'], 'CLOSED')

    def test_structure_checks_datatype_properties_declarations_and_rule_versions(self):
        ontology.load(self.db, dict(
            entities=[dict(entity_id='ex:number', kind='datatype_property'), dict(entity_id='ex:declaredIn', kind='object_property'),
                      dict(entity_id='ex:note', kind='annotation_property'), dict(entity_id='ex:A', kind='class'),
                      dict(entity_id='ex:B', kind='class')],
            facts=facts(('ex:A', 'ex:declaredIn', 'ex:B'), ('ex:A', 'ex:note', 'text', 'literal'),
                        ('ex:declaredIn', 'rdfs:domain', 'owl:Thing'), ('ex:declaredIn', 'rdfs:range', 'owl:Thing'))))
        shape = ontology.structure(self.db)
        self.assertEqual(shape['property_without_domain']['items'], [['ex:number']])
        unconnected = [r[0] for r in shape['entity_without_relation']['items']]
        self.assertNotIn('ex:A', unconnected)
        self.assertIn('ex:note', unconnected)
        declared = ontology.structure(self.db, ['ex:declaredIn'])
        self.assertNotIn('ex:A', [r[0] for r in declared['entity_without_relation']['items']])
        declared = ontology.structure(self.db, ['ex:declaredIn', 'ex:note'])
        unconnected = [r[0] for r in declared['entity_without_relation']['items']]
        self.assertIn('ex:A', unconnected)
        self.assertIn('ex:note', unconnected)
        ontology.load(self.db, dict(facts=facts(('ex:declaredIn', 'rdfs:subPropertyOf', 'rdfs:isDefinedBy'))))
        self.assertNotIn('ex:A', [r[0] for r in ontology.structure(self.db)['entity_without_relation']['items']])
        cycle = [['?a', 'rdfs:subClassOf', '?b'], ['?b', 'rdfs:subClassOf', '?a']]
        disjoint = [['?c', 'rdfs:subClassOf', '?a'], ['?c', 'rdfs:subClassOf', '?b'], ['?a', 'owl:disjointWith', '?b']]
        ontology.load(self.db, dict(rules=[
            kb_rule('ex:cycle', 1, cycle, ['?a', V, 'ex:cycle', 'literal']),
            kb_rule('ex:disjoint', 1, disjoint, ['?c', V, 'ex:disjoint', 'literal'])]))
        shape = ontology.structure(self.db)
        self.assertEqual([r[:2] for r in shape['rule_filter_warning']['items']], [['ex:cycle', 1], ['ex:disjoint', 1]])
        ontology.load(self.db, dict(rules=[
            kb_rule('ex:cycle', 2, cycle, ['?a', V, 'ex:cycle', 'literal'], [['?a', '<>', '?b']], valid_from='2026-01-01'),
            kb_rule('ex:disjoint', 2, disjoint, ['?c', V, 'ex:disjoint', 'literal'], [['?c', '<>', 'owl:Nothing']])]))
        shape = ontology.structure(self.db)
        self.assertEqual(shape['rule_filter_warning']['count'], 0)
        self.assertEqual(shape['superseded_rule_open']['items'], [['ex:disjoint', 1]])
        self.assertEqual(self.db.execute("SELECT valid_until FROM kb_inference_rule WHERE rule_id='ex:cycle' AND version=1").fetchone()[0],
                         '2026-01-01')
        ontology.load(self.db, dict(rules=[kb_rule('ex:disjoint', 1, disjoint, ['?c', V, 'ex:disjoint', 'literal'],
                                                   valid_until='2026-02-01')]))
        self.assertEqual(ontology.structure(self.db)['superseded_rule_open']['count'], 0)

    def test_stale_owl2rl_rules_are_listed_and_a_new_version_closes_the_old(self):
        self.assertEqual(ontology.owl2rl_stale(self.db), [])
        with self.db:
            self.db.execute("UPDATE kb_inference_rule SET condition='old text' WHERE rule_id='owl2rl:prp-dom'")
        self.assertEqual(ontology.owl2rl_stale(self.db), ['owl2rl:prp-dom'])
        self.assertEqual(ontology.structure(self.db)['owl2rl_stale']['items'], [['owl2rl:prp-dom']])
        result = ontology.load_owl2rl(self.db, '2026-12-01')
        self.assertEqual(result['added'], ['owl2rl:prp-dom v2'])
        rows = self.db.execute("SELECT version,valid_from,valid_until FROM kb_inference_rule WHERE rule_id='owl2rl:prp-dom' ORDER BY 1").fetchall()
        self.assertEqual(rows, [(1, None, '2026-12-01'), (2, '2026-12-01', None)])
        self.assertEqual(ontology.owl2rl_stale(self.db), [])

    def test_a_query_that_quotes_an_answer_label_is_a_lookup_unless_it_is_a_question_term(self):
        ontology.load(self.db, dict(
            entities=[dict(entity_id='ex:Slot', kind='class'), dict(entity_id='ex:Class', kind='class')],
            meanings=[dict(meaning_id=m, entity_id=e, domain_id='general', authority='domain_passage', definition='d',
                           passage_id=P3) for m, e in (('mS', 'ex:Slot'), ('mC', 'ex:Class'))],
            forms=[dict(meaning_id='mS', written_form='slot', language='en', form_type='canonical'),
                   dict(meaning_id='mC', written_form='class', language='en', form_type='canonical')],
            facts=facts(('ex:Slot', 'rdfs:subClassOf', 'ex:Class'))))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'cq.sql'
            path.write_text("""-- CQ: CQ-LABEL
-- expect: [["ex:Class"]]
SELECT entity_id FROM entity_label WHERE label='class';
-- CQ: CQ-LIKE
-- expect: [["ex:Class"]]
SELECT entity_id FROM kb_entity WHERE entity_id LIKE 'ex:Cl%';
-- CQ: CQ-TERM
-- terms: ["class"]
-- expect: [["ex:Class"]]
SELECT entity_id FROM entity_label WHERE label='class';
-- CQ: CQ-JOIN
-- expect: [["ex:Class"]]
SELECT object FROM kb_fact WHERE predicate='rdfs:subClassOf' AND subject=(SELECT entity_id FROM entity_label WHERE label='slot');
""")
            results = {r['id']: r['status'] for r in ontology.competency(self.db, path)}
        self.assertEqual(results, {'CQ-LABEL': 'LOOKUP', 'CQ-LIKE': 'LOOKUP', 'CQ-TERM': 'PASS', 'CQ-JOIN': 'PASS'})


IAO_METADATA_INCOMPLETE = 'obo:IAO_0000123'


class KnownUnknownMarkTests(unittest.TestCase):
    """Marks of known unknowns (kb/marks.py), with fixture records and no particular knowledge base."""

    def setUp(self):
        self.db = new_db()
        ontology.load(self.db, dict(
            entities=[dict(entity_id='ex:Term', kind='class')],
            meanings=[dict(meaning_id='mP', entity_id='ex:Term', domain_id='general', authority='domain_passage',
                           definition='', passage_id=P3)],
            forms=[dict(meaning_id='mP', written_form='term', language='en', form_type='canonical')]))

    def mark(self):
        return self.db.execute("SELECT definition_mark FROM kb_meaning WHERE meaning_id='mP'").fetchone()[0]

    def gaps(self):
        return self.db.execute('SELECT case_id,record_table,record_id FROM kb_vocabulary_gap ORDER BY 1,2,3').fetchall()

    def load_default_term(self):
        ontology.load(self.db, dict(entities=[dict(entity_id=IAO_METADATA_INCOMPLETE, kind='individual')]))

    def test_a_default_term_gives_a_mark(self):
        self.load_default_term()
        self.assertEqual((self.mark(), self.gaps()), (IAO_METADATA_INCOMPLETE, []))
        self.assertEqual(ontology.closure(self.db)['marked_meaning']['items'], [['mP', 'ex:Term', IAO_METADATA_INCOMPLETE]])

    def test_a_more_specific_term_replaces_the_mark(self):
        """Each predicate of marks.NARROWER gives the more specific term. Two more specific terms keep the term."""
        for name, triples, expected in (
                ('rdfs:subClassOf', [('ex:DefinitionMissing', 'rdfs:subClassOf', IAO_METADATA_INCOMPLETE)],
                 'ex:DefinitionMissing'),
                ('skos:broader', [('ex:DefinitionMissing', 'skos:broader', IAO_METADATA_INCOMPLETE)],
                 'ex:DefinitionMissing'),
                ('skos:narrower', [(IAO_METADATA_INCOMPLETE, 'skos:narrower', 'ex:DefinitionMissing')],
                 'ex:DefinitionMissing'),
                ('two more specific terms', [('ex:DefinitionMissing', 'skos:broader', IAO_METADATA_INCOMPLETE),
                                             ('ex:LabelOnly', 'rdfs:subClassOf', IAO_METADATA_INCOMPLETE)],
                 IAO_METADATA_INCOMPLETE)):
            with self.subTest(name):
                self.setUp()
                self.load_default_term()
                ontology.load(self.db, dict(entities=[dict(entity_id='ex:DefinitionMissing', kind='concept'),
                                                      dict(entity_id='ex:LabelOnly', kind='concept')],
                                            facts=facts(*triples)))
                self.assertEqual((self.mark(), self.gaps()), (expected, []))

    def test_an_absent_term_gives_a_gap_row(self):
        self.assertEqual((self.mark(), self.gaps()), (None, [('definition_missing', 'kb_meaning', 'mP')]))
        self.assertEqual(ontology.closure(self.db)['marked_meaning']['items'], [['mP', 'ex:Term', None]])
        self.assertEqual(self.db.execute('SELECT count(*) FROM kb_meaning').fetchone()[0],
                         self.db.execute("SELECT count(*) FROM kb_meaning WHERE meaning_id<>'mP'").fetchone()[0] + 1)

    def test_a_load_that_adds_the_term_clears_the_gap(self):
        ontology.load(self.db, dict(
            entities=[dict(entity_id='ex:Incomplete', kind='concept')],
            meanings=[dict(meaning_id='mI', entity_id='ex:Incomplete', domain_id='general', authority='domain_passage',
                           definition='A record whose metadata lack a part.', passage_id=P3)],
            forms=[dict(meaning_id='mI', written_form='Metadata incomplete', language='en', form_type='canonical')]))
        self.assertEqual((self.mark(), self.gaps()), ('ex:Incomplete', []))
        self.load_default_term()
        self.assertEqual((self.mark(), self.gaps()), (IAO_METADATA_INCOMPLETE, []))

    def test_create_upgrades_an_earlier_layer(self):
        """A fixture layer in each state of ontology.marks_upgrade_needed, with one meaning with the definition ''
        (definition_status 'pointer' when the state holds the column) and one meaning with a definition."""
        for state in ('definition_status', 'no definition_mark', 'definition_mark without foreign key'):
            with self.subTest(state):
                self.setUp()
                self.load_default_term()
                ontology.load(self.db, dict(meanings=[dict(
                    meaning_id='mD', entity_id='ex:Term', domain_id='general', authority='domain_passage',
                    definition='A defined term.', passage_id=P3)]))
                count = self.db.execute('SELECT count(*) FROM kb_meaning').fetchone()[0]
                earlier_mark_layer(self.db, state)
                self.assertTrue(ontology.marks_upgrade_needed(self.db))
                ontology.create(self.db)
                columns = [r[1] for r in self.db.execute('PRAGMA table_info(kb_meaning)')]
                self.assertNotIn('definition_status', columns)
                self.assertIn(('kb_entity', 'definition_mark'),
                              [(r[2], r[3]) for r in self.db.execute('PRAGMA foreign_key_list(kb_meaning)')])
                self.assertIsNone(self.db.execute("SELECT 1 FROM sqlite_schema WHERE name='pointer_meaning'").fetchone())
                self.assertFalse(ontology.marks_upgrade_needed(self.db))
                self.assertEqual(self.db.execute('SELECT count(*) FROM kb_meaning').fetchone()[0], count)
                self.assertEqual(dict(self.db.execute("SELECT meaning_id,definition_mark FROM kb_meaning "
                                                      "WHERE meaning_id IN ('mP','mD')")),
                                 {'mP': IAO_METADATA_INCOMPLETE, 'mD': None})
                self.assertEqual(self.gaps(), [])
                self.assertEqual(self.db.execute('PRAGMA foreign_key_check').fetchall(), [])


def earlier_mark_layer(db, state):
    """Turn a current layer into an earlier layer of ontology.marks_upgrade_needed. States: 'definition_status' (the
    column definition_status with 'pointer' for each meaning with the definition '', the view pointer_meaning, no
    column definition_mark), 'no definition_mark', 'definition_mark without foreign key'."""
    for name in ontology.VIEW_NAME.findall((ROOT / 'kb' / 'ontology.sql').read_text()):
        db.execute(f'DROP VIEW IF EXISTS {name}')
    db.execute('ALTER TABLE kb_meaning DROP COLUMN definition_mark')
    if state == 'definition_status':
        db.execute("ALTER TABLE kb_meaning ADD COLUMN definition_status TEXT NOT NULL DEFAULT 'defined' "
                   "CHECK(definition_status IN ('defined','pointer'))")
        db.execute("UPDATE kb_meaning SET definition_status='pointer' WHERE definition=''")
        db.execute("CREATE VIEW pointer_meaning AS SELECT * FROM kb_meaning WHERE definition_status='pointer'")
    elif state == 'definition_mark without foreign key':
        db.execute('ALTER TABLE kb_meaning ADD COLUMN definition_mark TEXT')
    db.commit()


class DefinitionListCoverageTests(unittest.TestCase):
    def test_coverage_lists_each_item_without_entity(self):
        """A fixture definition list, no particular knowledge base: an item has an entity by entity_id, by iri or by
        the normalized form of its term. An entity with valid_until on or before the as-of date gives no entity."""
        db = sqlite3.connect(':memory:')
        db.execute('PRAGMA foreign_keys=ON')
        relational.build(db, dict(evidence=[dict(FIXTURE_DOC, id='E1', locator='S1', claim='c')], rules=[]))
        ontology.create(db)
        ontology.use_as_of(db, AS_OF)
        section = db.execute('SELECT section_id FROM source_statement').fetchone()[0]
        ontology.load(db, dict(
            passages=[dict(passage_id='P1', section_id=section, locator='S1')],
            domains=[dict(domain_id='general', label='General')],
            entities=[dict(entity_id='ex:TermOne', kind='concept'),
                      dict(entity_id='ex:Other', iri='http://example.org/stuff/1.0/TermThree', kind='concept'),
                      dict(entity_id='ex:Four', kind='concept')],
            meanings=[dict(meaning_id='m4', entity_id='ex:Four', domain_id='general', authority='domain_passage',
                           definition='d', passage_id='P1')],
            forms=[dict(meaning_id='m4', written_form='term  four', language='en', form_type='canonical')]))
        items = ontology.read_definition_list(ROOT / 'tests' / 'fixtures' / 'definition_list.json')
        result = ontology.definition_list_coverage(db, items)
        self.assertEqual((result['items'], result['status']), (5, 'PARTIAL'))
        self.assertEqual([i['item_id'] for i in result['without_entity']['items']], ['T2', 'T5'])
        db.execute("INSERT INTO kb_entity(entity_id,kind) VALUES('ex:TermTwo','concept')")
        self.assertEqual(ontology.definition_list_coverage(db, items[:4])['status'], 'COVERED')
        db.execute("UPDATE kb_entity SET valid_until='2026-01-01' WHERE entity_id IN ('ex:TermOne','ex:Four')")
        result = ontology.definition_list_coverage(db, items[:4])
        self.assertEqual(result['status'], 'PARTIAL')
        self.assertEqual([i['item_id'] for i in result['without_entity']['items']], ['T1', 'T4'])
        with self.assertRaises(ValueError):
            ontology.definition_list_coverage(db, [dict(item_id='T9')])


if __name__ == '__main__':
    unittest.main()
