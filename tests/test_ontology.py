"""Ontology layer: schema, migration, OWL 2 RL rules, stratified exceptions, traces, queries and export."""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))

import ontology  # noqa: E402
import owl2rl  # noqa: E402
import reasoning  # noqa: E402
import relational  # noqa: E402
import resource_rules  # noqa: E402
from resource_store import dbopen, get, verify_common  # noqa: E402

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
    return db


def facts(*triples):
    out = []
    for t in triples:
        out.append(dict(triple=list(t[:3]), object_kind=t[3] if len(t) > 3 else 'entity', passage_id='psg:TEST-OD101-S3'))
    return out


def derived(db, s, p, o, kind='entity'):
    row = db.execute("""SELECT t.rule_id FROM fact f JOIN fact_trace t USING(fact_id)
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
    ('cls-maxc1', [('ex:R', 'owl:maxCardinality', '0', 'literal'), ('ex:R', 'owl:onProperty', 'ex:p'),
                   ('ex:u', 'rdf:type', 'ex:R'), ('ex:u', 'ex:p', 'ex:v')], ('ex:u', V, 'owl2rl:cls-maxc1', 'literal')),
    ('cls-maxc2', [('ex:R', 'owl:maxCardinality', '1', 'literal'), ('ex:R', 'owl:onProperty', 'ex:p'),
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
                reasoning.reason(db, AS_OF)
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
        self.assertFalse(db.execute("SELECT 1 FROM fact WHERE subject='text'").fetchone())

    def test_transitive_closure_reaches_a_fixed_point_with_cycles(self):
        db = new_db()
        chain = [(f'ex:n{i}', 'ex:partOf', f'ex:n{i + 1}') for i in range(6)] + [('ex:n6', 'ex:partOf', 'ex:n0')]
        ontology.load(db, dict(facts=facts(('ex:partOf', 'rdf:type', 'owl:TransitiveProperty'), *chain)))
        result = reasoning.reason(db, AS_OF)
        pairs = db.execute("SELECT count(*) FROM fact WHERE predicate='ex:partOf'").fetchone()[0]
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
        self.assertFalse(db.execute("""SELECT 1 FROM fact f WHERE origin='derived'
            AND NOT EXISTS(SELECT 1 FROM fact_trace t WHERE t.fact_id=f.fact_id)""").fetchone())
        self.assertFalse(db.execute("""SELECT 1 FROM fact_trace t WHERE NOT EXISTS
            (SELECT 1 FROM fact_premise p WHERE p.fact_id=t.fact_id)""").fetchone())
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
                self.db.execute("DELETE FROM fact WHERE subject='ex:x' AND origin='asserted'")
        with self.db:
            reasoning.clear_derived(self.db)
            self.db.execute("DELETE FROM fact WHERE subject='ex:x' AND origin='asserted'")
        reasoning.reason(self.db, AS_OF)
        self.assertFalse(self.db.execute("SELECT 1 FROM fact WHERE subject='ex:x'").fetchone())


class ExceptionTests(unittest.TestCase):
    def test_exception_blocks_the_rule_and_stratification_is_checked(self):
        db = new_db()
        ontology.load(db, dict(rules=[FLAG_RULE], facts=facts(
            ('ex:Step', 'rdf:type', 'owl:Class'), ('ex:Task', 'rdf:type', 'owl:Class'), ('ex:Old', 'rdf:type', 'owl:Class'),
            ('ex:Task', 'skos:definition', 'A unit of work.', 'literal'), ('ex:Old', 'owl:deprecated', 'true', 'literal'))))
        reasoning.reason(db, AS_OF)
        flagged = {r[0] for r in db.execute("SELECT subject FROM fact WHERE predicate='kb:needsDefinition'")}
        self.assertEqual(flagged, {'ex:Step'})
        trace = reasoning.explain(db, reasoning.fact_id('ex:Step', 'kb:needsDefinition', 'true', 'literal'))
        self.assertEqual(trace['steps'][0]['rule']['id'], 'kb:class-needs-definition')
        self.assertIn('psg:TEST-OD101-S4', trace['source_passages'])

    def test_negation_in_the_same_stratum_as_a_producer_is_refused(self):
        db = new_db()
        ontology.load(db, dict(rules=[dict(FLAG_RULE, rule_id='kb:unstratified', stratum=0)]))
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
        self.assertFalse(db.execute("SELECT 1 FROM fact WHERE predicate='kb:needsDefinition'").fetchone())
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

    def test_query_interface_is_read_only(self):
        rows = ontology.query(self.db, "SELECT label,domain_id FROM entity_label WHERE label='class' ORDER BY domain_id")
        self.assertEqual(rows, [['class', 'ontology-engineering'], ['class', 'statistics']])
        for sql in ("DELETE FROM fact", "INSERT INTO domain VALUES ('x','x',NULL,NULL)", "PRAGMA writable_schema=1"):
            with self.assertRaises(sqlite3.DatabaseError):
                ontology.query(self.db, sql)

    def test_rule_body_with_a_write_is_refused(self):
        bad = dict(rule_id='kb:bad', version=1, kind='kb', condition='c', action='a', passage_id='psg:TEST-OD101-S3',
                   body_sql="DELETE FROM fact")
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
SELECT object FROM fact WHERE subject='ex:Slot' AND predicate='rdfs:subClassOf';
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
        self.assertEqual(diff['affected']['meaning'], ['mA'])


class ExportAndReleaseTests(unittest.TestCase):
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
        try:
            import owlrl  # noqa: F401
        except ImportError:
            self.skipTest('owlrl is not installed (kb/requirements-reasoning.txt)')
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

    def test_release_seal_needs_an_independent_reviewer(self):
        db = new_db()
        with self.assertRaisesRegex(ValueError, 'independent reviewer'):
            ontology.seal(db, 'r1', dict(author='agent A', reviewer='agent A', reviewed_at=AS_OF))
        self.assertEqual(ontology.verify(db)['status'], 'UNSEALED')
        ontology.seal(db, 'r1', dict(author='agent A', reviewer='agent B', reviewed_at=AS_OF))
        self.assertEqual(ontology.verify(db)['status'], 'MATCH')
        ontology.load(db, dict(entities=[dict(entity_id='ex:New', kind='class')]))
        self.assertEqual(ontology.verify(db)['status'], 'CHANGED')


class ShippedDatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.path = Path(cls.tmp.name) / 'copy.sqlite3'
        shutil.copyfile(os.environ.get('KB_TEST_DB', ROOT / 'kb/engineering.sqlite3'), cls.path)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_migrated_layer_matches_the_statement_layer_and_the_seal_holds(self):
        db = dbopen(self.path)
        verify_common(db)
        for left, right in (('source_passage', 'source_statement'), ("inference_rule WHERE kind='case'", 'rule_version'),
                            ('meaning', '(SELECT DISTINCT statement_id FROM term_alias)')):
            self.assertEqual(db.execute(f'SELECT count(*) FROM {left}').fetchone()[0],
                             db.execute(f'SELECT count(*) FROM {right}').fetchone()[0])
        self.assertEqual(ontology.closure(db)['status'], 'CLOSED')

    def test_migration_is_idempotent(self):
        db = sqlite3.connect(self.path)
        db.execute('PRAGMA foreign_keys=ON')
        self.assertEqual(ontology.migrate(db)['inserted'], {})

    def test_replay_cites_passages_and_refuses_a_withdrawn_rule(self):
        db = dbopen(self.path, 'rw')
        resource = get(db, 'R-PIN-trace-v1', 1, 'legacy-rule-bridge')
        result = resource_rules.replay(db, resource, dict(scope='its', facts=dict(method_assigned=True, parent_link=True)))
        self.assertEqual(result['result'], 'PASS')
        self.assertTrue(all(s['citation']['passage_id'] == 'psg:' + s['rule']['citation'] for s in result['derivation']))
        with db:
            db.execute("UPDATE inference_rule SET status='withdrawn' WHERE rule_id=? AND kind='case'", (resource['rule']['id'],))
        with self.assertRaisesRegex(ValueError, 'withdrawn rule version'):
            resource_rules.replay(db, resource, dict(scope='its', facts={}))

    def test_cli_reads_the_layer(self):
        out = subprocess.run([sys.executable, '-B', str(ROOT / 'kb/ontology.py'), '--db', str(self.path), 'query',
                              "SELECT count(*) FROM domain WHERE domain_id='general'"], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(out.stdout), [[1]])


if __name__ == '__main__':
    unittest.main()
