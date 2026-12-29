"""Ontology layer, iteration 3 patch: extraction records, triage rules (kb/triage.py), record export, structure
checks, competency-question anchoring, explanation walk, and the term and citation checks of kb/passages.py."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
sys.path.insert(0, str(ROOT / 'tests'))

import ontology  # noqa: E402
import passages  # noqa: E402
import paths  # noqa: E402
import reasoning  # noqa: E402
import triage  # noqa: E402
from test_ontology import AS_OF, P3, facts, kb_rule, new_db  # noqa: E402

DIGEST = 'a' * 64


def meaning(meaning_id, entity_id, definition='d', domain='general'):
    return dict(meaning_id=meaning_id, entity_id=entity_id, domain_id=domain, authority='domain_passage',
                definition=definition, passage_id=P3)


def write_cq(tmp, text):
    path = Path(tmp) / 'cq.sql'
    path.write_text(text)
    return path


class ExtractionAndTriageTests(unittest.TestCase):
    def setUp(self):
        self.db = new_db()
        self.edition, self.section = self.db.execute(
            "SELECT s.edition_id,s.section_id FROM src_source_passage p JOIN document_section s USING(section_id) "
            "WHERE p.passage_id=?", (P3,)).fetchone()

    def test_a_passage_with_a_span_digest_needs_an_extraction_record(self):
        ontology.load(self.db, dict(passages=[dict(passage_id='psg:x', section_id=self.section, ordinal=7, locator='3 Part',
                                                   span_sha256=DIGEST)]))
        report = ontology.coverage(self.db)
        self.assertEqual([r[1] for r in report['document_without_extraction']['items']], [self.edition])
        self.assertEqual(report['status'], 'PARTIAL')
        ontology.load(self.db, dict(extractions=[dict(edition_id=self.edition, tool='pdftotext', tool_version='26.06.0',
                                                      arguments='-layout', heading='^\\d+ ', text_sha256=DIGEST,
                                                      extracted_on=AS_OF)]))
        self.assertEqual(ontology.coverage(self.db)['document_without_extraction']['count'], 0)

    def candidates(self, *terms, method='statistical', count=1):
        document = self.db.execute('SELECT document_id FROM source_document ORDER BY 1').fetchone()[0]
        ontology.load(self.db, dict(candidates=[dict(document_id=document, term=t, language='en', method=method,
                                                     count=count, passage_id=P3) for t in terms]))
        return document

    def test_a_bulk_triage_rule_needs_a_read_sample_without_terms(self):
        self.candidates(*[f'word {n}' for n in range(5)])
        self.candidates('graph pattern', count=9)
        rule = dict(triage_rule_id='tr:tail', test=dict(method=['statistical'], max_occurrences=3), decision='not_a_term',
                    reason='Statistical candidate with count below 4.')
        report = ontology.closure(self.db, [rule])
        self.assertEqual(report['triage_rule_unchecked']['items'], [['tr:tail', None, None, 5]])
        self.assertEqual(report['status'], 'OPEN')
        self.assertEqual(triage.apply(self.db, [rule]), dict(inserted={}, skipped=['tr:tail']))
        sample = triage.sample(self.db, [rule], 'tr:tail', 3, 'seed-1')
        self.assertEqual(sample['decided'], 5)
        self.assertEqual(len(sample['sample']), 3)
        self.assertEqual(sample, triage.sample(self.db, [rule], 'tr:tail', 3, 'seed-1'))
        small = dict(rule, sample=dict(seed='seed-1', size=3, terms=0, checked_on=AS_OF))
        self.assertEqual(ontology.closure(self.db, [small])['triage_rule_unchecked']['count'], 1)
        checked = dict(rule, sample=dict(seed='seed-1', size=5, terms=0, checked_on=AS_OF))
        self.assertEqual(triage.apply(self.db, [checked]), dict(inserted={'tr:tail': 5}, skipped=[]))
        self.assertEqual(triage.apply(self.db, [checked]), dict(inserted={}, skipped=[]))
        report = ontology.closure(self.db, [checked])
        self.assertEqual(report['triage_rule_unchecked']['count'], 0)
        self.assertEqual([r[1] for r in report['untriaged_candidate']['items']], ['graph pattern'])
        self.assertEqual(report['decision_without_review']['count'], 0)
        self.assertEqual(self.db.execute('SELECT DISTINCT reason FROM tmp_build_form_decision').fetchall(),
                         [('triage rule tr:tail: Statistical candidate with count below 4.',)])
        # Without the rule, the decisions count as read one by one.
        self.assertEqual(ontology.closure(self.db)['decision_without_review']['count'], 5)

    def test_a_sample_with_a_term_keeps_the_rule_open(self):
        self.candidates('graph isomorphism', 'of the')
        rule = dict(triage_rule_id='tr:phrase', test=dict(method=['statistical']), decision='not_a_term', reason='Phrase.',
                    sample=dict(seed='s', size=2, terms=1, checked_on=AS_OF))
        self.assertEqual(ontology.closure(self.db, [rule])['triage_rule_unchecked']['items'], [['tr:phrase', 2, 1, 2]])
        self.assertEqual(triage.apply(self.db, [rule]), dict(inserted={}, skipped=['tr:phrase']))
        self.assertEqual(self.db.execute('SELECT count(*) FROM tmp_build_form_decision').fetchone()[0], 0)

    def test_the_test_conditions_and_the_rule_file(self):
        candidate = dict(document_id='d', normalized='www example', language='en', method='statistical', occurrences=2,
                         passage_id='psg:list-1', noise='url')
        self.assertTrue(triage.matches(dict(noise=['url'], prefix=['www '], passage_prefix=['psg:list']), candidate))
        self.assertFalse(triage.matches(dict(max_occurrences=1), candidate))
        self.assertFalse(triage.matches(dict(method=['parser']), candidate))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'triage_rules.json'
            self.assertEqual(triage.read_rules(path), dict(file=None, sha256=None, rules=[]))
            rule = dict(triage_rule_id='tr:noise', test=dict(noise=['url']), decision='not_a_term', reason='URL part.')
            path.write_text(json.dumps(dict(rules=[rule])))
            self.assertEqual(triage.read_rules(path)['rules'], [rule])
            for bad, message in ((dict(rule, test=dict(spans=['1'])), 'unknown test condition'),
                                 (dict(rule, decision='term'), 'decision'),
                                 (dict(rule, sample=dict(seed='s', size=1, terms=2, checked_on=AS_OF)), 'sample terms')):
                path.write_text(json.dumps(dict(rules=[bad])))
                with self.assertRaisesRegex(ValueError, message):
                    triage.read_rules(path)
            path.write_text(json.dumps(dict(rules=[rule, rule])))
            with self.assertRaisesRegex(ValueError, 'twice'):
                triage.read_rules(path)

    def test_load_refuses_triage_records(self):
        with self.assertRaisesRegex(ValueError, 'triage_rules.json'):
            ontology.load(self.db, dict(triage_rules=[dict(triage_rule_id='tr:x')]))
        with self.assertRaisesRegex(ValueError, 'triage_rule_id'):
            ontology.load(self.db, dict(decisions=[dict(written_form='x y', language='en', decision='not_a_term',
                                                        reason='r', triage_rule_id='tr:absent')]))

    def test_cli_triage_reads_the_rule_file_of_the_database_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'c.sqlite3'
            db = sqlite3.connect(path)
            new_db().backup(db)
            document = db.execute('SELECT document_id FROM source_document ORDER BY 1').fetchone()[0]
            ontology.load(db, dict(candidates=[dict(document_id=document, term='www example', language='en',
                                                    method='statistical', noise='url')]))
            db.commit()
            db.close()
            rule = dict(triage_rule_id='tr:noise', test=dict(noise=['url']), decision='not_a_term', reason='URL part.')
            (Path(tmp) / 'triage_rules.json').write_text(json.dumps(dict(rules=[rule])))
            run = lambda *args: json.loads(subprocess.run(  # noqa: E731
                [sys.executable, '-B', str(ROOT / 'kb' / 'ontology.py'), '--db', str(path),
                 '--rules', str(Path(tmp) / 'triage_rules.json'), *args],
                capture_output=True, text=True, check=True, cwd=tmp).stdout)
            self.assertEqual(run('triage-sample', 'tr:noise', '--seed', 's')['sample'], ['www example'])
            self.assertEqual(run('triage'), dict(inserted={}, skipped=['tr:noise']))
            out = run('--as-of', AS_OF, 'closure', '--defects', str(Path(tmp) / 'defects.json'))
            self.assertEqual(out['triage_rule_unchecked']['count'], 1)
            self.assertEqual(out['triage_rules']['file'], str((Path(tmp) / 'triage_rules.json').resolve()))
            # The generic rules of kb/triage_rules.json apply too. Rule tr:noise of the knowledge base comes first and
            # decides the candidate, so the generic rule url has no string and no generic rule is unchecked.
            self.assertEqual(out['triage_rules']['generic_file'], paths.stored(triage.RULES_FILE))
            rule['sample'] = dict(seed='s', size=1, terms=0, checked_on=AS_OF)
            (Path(tmp) / 'triage_rules.json').write_text(json.dumps(dict(rules=[rule])))
            self.assertEqual(run('triage'), dict(inserted={'tr:noise': 1}, skipped=[]))
            out = run('--as-of', AS_OF, 'closure', '--defects', str(Path(tmp) / 'defects.json'))
            self.assertEqual((out['untriaged_candidate']['count'], out['decision_without_review']['count'],
                              out['triage_rule_unchecked']['count']), (0, 0, 0))


class RecordExportTests(unittest.TestCase):
    def records(self, db):
        document = db.execute('SELECT document_id FROM source_document ORDER BY 1').fetchone()[0]
        edition = db.execute('SELECT edition_id FROM document_edition WHERE document_id=?', (document,)).fetchone()[0]
        return dict(
            namespaces={'ex': 'https://example.org/onto#'},
            domains=[dict(domain_id='onto', label='Ontology engineering')],
            entities=[dict(entity_id='ex:Slot', kind='class'), dict(entity_id='ex:Class', kind='class')],
            meanings=[meaning('mS', 'ex:Slot', 'A property of a class.', 'onto'), meaning('mC', 'ex:Class', 'A set.', 'onto')],
            forms=[dict(meaning_id='mS', written_form='slot', language='en', form_type='canonical', passage_id=P3),
                   dict(meaning_id='mC', written_form='class', language='en', form_type='canonical')],
            occurrences=[dict(passage_id=P3, written_form='slot', language='en', start_offset=4, end_offset=8,
                              method='pattern', meaning_id='mS')],
            facts=facts(('ex:Slot', 'rdfs:subClassOf', 'ex:Class'), ('ex:Slot', 'rdfs:label', 'slot', 'literal')),
            rules=[kb_rule('ex:cycle', 1, [['?a', 'rdfs:subClassOf', '?b'], ['?b', 'rdfs:subClassOf', '?a']],
                           ['?a', reasoning.VIOLATION, 'ex:cycle', 'literal'], [['?a', '<>', '?b']])],
            extractions=[dict(edition_id=edition, tool='kb/passages.py', tool_version='1', arguments='cut --format html',
                              text_sha256=DIGEST, extracted_on=AS_OF)],
            decisions=[dict(written_form='www example', language='en', decision='not_a_term', reason='URL part.'),
                       dict(written_form='the method', language='en', decision='not_a_term', reason='A phrase.')],
            candidates=[dict(document_id=document, term='graph pattern', language='en', method='statistical', count=9,
                             passage_id=P3)])

    def test_export_and_load_give_the_same_records(self):
        first = new_db()
        ontology.load(first, self.records(first))
        records, occurrences = ontology.export_records(first)
        self.assertEqual(len(occurrences['occurrences']), 1)
        second = new_db()
        ontology.load(second, records)
        ontology.load(second, occurrences)
        self.assertEqual(ontology.export_records(second), (records, occurrences))
        self.assertEqual(ontology.counts_report(first), ontology.counts_report(second))

    def test_cli_export_and_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'c.sqlite3'
            db = sqlite3.connect(path)
            relational_db = new_db()
            relational_db.backup(db)
            ontology.load(db, self.records(db))
            db.close()
            run = lambda *args: json.loads(subprocess.run(  # noqa: E731
                [sys.executable, '-B', str(ROOT / 'kb' / 'ontology.py'), '--db', str(path), *args],
                capture_output=True, text=True, check=True).stdout)
            out = run('export-records', str(Path(tmp) / 'records.json'), str(Path(tmp) / 'occurrences.json'))
            self.assertEqual(out['occurrence_count'], 1)
            self.assertEqual(json.loads((Path(tmp) / 'records.json').read_text())['candidates'][0]['term'], 'graph pattern')
            self.assertEqual(run('counts')['fact_asserted'], 2)


class StructureTests(unittest.TestCase):
    def test_origin_property_with_domain_and_property_axioms_on_individuals(self):
        db = new_db()
        ontology.load(db, dict(
            entities=[dict(entity_id='ex:definedBy', kind='annotation_property'), dict(entity_id='ex:Doc', kind='class'),
                      dict(entity_id='ex:broader', kind='individual'), dict(entity_id='ex:narrower', kind='individual')],
            facts=facts(('ex:definedBy', 'rdfs:subPropertyOf', 'rdfs:isDefinedBy'), ('ex:definedBy', 'rdfs:domain', 'ex:Doc'),
                        ('ex:broader', 'owl:inverseOf', 'ex:narrower'))))
        shape = ontology.structure(db)
        self.assertEqual(shape['declaration_property_with_domain']['items'], [['ex:definedBy', 'rdfs:domain']])
        self.assertEqual({r[3] for r in shape['property_axiom_on_non_property']['items']}, {'ex:broader', 'ex:narrower'})
        self.assertEqual(shape['status'], 'INCOMPLETE')

    def test_a_type_that_only_a_domain_gives_is_listed(self):
        db = new_db()
        ontology.load(db, dict(
            entities=[dict(entity_id=e, kind='class') for e in ('ex:Doc', 'ex:Text', 'ex:Practice')]
            + [dict(entity_id='ex:about', kind='object_property'), dict(entity_id='ex:report', kind='individual'),
               dict(entity_id='ex:habit', kind='individual')],
            facts=facts(('ex:about', 'rdfs:domain', 'ex:Doc'), ('ex:Text', 'rdfs:subClassOf', 'ex:Doc'),
                        ('ex:report', 'rdf:type', 'ex:Text'), ('ex:habit', 'rdf:type', 'ex:Practice'),
                        ('ex:report', 'ex:about', 'ex:habit'), ('ex:habit', 'ex:about', 'ex:report'))))
        reasoning.reason(db, AS_OF)
        items = ontology.structure(db)['type_from_domain_only']['items']
        self.assertEqual(items, [['ex:habit', 'ex:Doc', 'owl2rl:prp-dom']])

    def test_a_type_that_the_kind_states_is_not_listed_and_a_disagreement_is(self):
        kinds = {'class': 'owl:Class', 'individual': 'owl:NamedIndividual', 'object_property': 'owl:ObjectProperty',
                 'datatype_property': 'owl:DatatypeProperty', 'annotation_property': 'owl:AnnotationProperty',
                 'datatype': 'rdfs:Datatype', 'concept': 'skos:Concept', 'rdf_property': 'rdf:Property'}
        db = new_db()
        # Each property ex:marks-KIND gives its subjects the class of the kind: one entity of this kind, one of another kind.
        ontology.load(db, dict(
            entities=[dict(entity_id=f'ex:{kind}', kind=kind) for kind in kinds]
            + [dict(entity_id=f'ex:not-{kind}', kind='concept' if kind == 'individual' else 'individual') for kind in kinds]
            + [dict(entity_id=f'ex:marks-{kind}', kind='object_property') for kind in kinds],
            facts=facts(*(row for kind, cls in kinds.items() for row in (
                (f'ex:marks-{kind}', 'rdfs:domain', cls), (f'ex:{kind}', f'ex:marks-{kind}', 'ex:individual'),
                (f'ex:not-{kind}', f'ex:marks-{kind}', 'ex:individual'))))))
        reasoning.reason(db, AS_OF)
        items = ontology.structure(db)['type_from_domain_only']['items']
        self.assertEqual({tuple(row) for row in items},
                         {(f'ex:not-{kind}', cls, 'owl2rl:prp-dom') for kind, cls in kinds.items()})

    def test_classes_outside_the_upper_level_and_review_lists(self):
        db = new_db()
        ontology.load(db, dict(
            entities=[dict(entity_id=e, kind='class') for e in ('up:Entity', 'up:Process', 'ex:Activity', 'ex:Step', 'ex:Axiom')]
            + [dict(entity_id='ex:kindOf', kind='object_property')],
            meanings=[meaning('mA', 'ex:Axiom'), meaning('mK', 'ex:kindOf')],
            forms=[dict(meaning_id='mA', written_form='subclass axioms', language='en', form_type='canonical'),
                   dict(meaning_id='mA', written_form='subclass axiom', language='en', form_type='inflection'),
                   dict(meaning_id='mK', written_form='kind of', language='en', form_type='canonical')],
            facts=facts(('up:Process', 'rdfs:subClassOf', 'up:Entity'), ('ex:Step', 'rdfs:subClassOf', 'up:Process'),
                        ('ex:Activity', 'rdfs:subClassOf', 'owl:Thing'), ('ex:Axiom', 'rdfs:subClassOf', 'owl:Thing'))))
        shape = ontology.structure(db, upper=['up:Entity'])
        self.assertEqual(shape['class_outside_upper']['items'], [['ex:Activity'], ['ex:Axiom']])
        self.assertEqual(shape['review']['plural_canonical_label']['items'], [['ex:Axiom', 'subclass axioms']])
        self.assertEqual(shape['review']['phrase_form']['items'], [['kind of', 'en']])
        self.assertNotIn('class_outside_upper', ontology.structure(db))


class CompetencyAnchorTests(unittest.TestCase):
    def setUp(self):
        self.db = new_db()
        ontology.load(self.db, dict(
            entities=[dict(entity_id='ex:Principle', kind='class'), dict(entity_id='ex:P6', kind='individual'),
                      dict(entity_id='ex:number', kind='datatype_property'), dict(entity_id='ex:requires', kind='object_property'),
                      dict(entity_id='ex:TextualDefinition', kind='class')],
            meanings=[meaning('mPr', 'ex:Principle'), meaning('mP6', 'ex:P6', 'Each term gets a definition in plain words.'),
                      meaning('mTD', 'ex:TextualDefinition'), meaning('mReq', 'ex:requires')],
            forms=[dict(meaning_id='mPr', written_form='principle', language='en', form_type='canonical'),
                   dict(meaning_id='mP6', written_form='textual definitions principle', language='en', form_type='canonical'),
                   dict(meaning_id='mTD', written_form='textual definition', language='en', form_type='canonical'),
                   dict(meaning_id='mReq', written_form='requires', language='en', form_type='canonical')],
            facts=facts(('ex:P6', 'rdf:type', 'ex:Principle'), ('ex:P6', 'ex:number', '6', 'literal'),
                        ('ex:P6', 'ex:requires', 'ex:TextualDefinition'))))

    def run_cq(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            return {r['id']: r for r in ontology.competency(self.db, write_cq(tmp, text))}

    def test_question_terms_anchor_the_query_and_other_starts_are_lookups(self):
        results = self.run_cq("""-- CQ: JOIN
-- question: Which principle requires a textual definition?
-- expect: [["ex:P6"]]
SELECT f.subject FROM kb_fact f JOIN entity_label l ON l.entity_id=f.object WHERE l.label='textual definition'
  AND f.predicate='ex:requires'
-- CQ: NUMBER
-- question: Which principle requires a textual definition?
-- expect: [["ex:P6"]]
SELECT subject FROM kb_fact WHERE predicate='ex:number' AND object='6'
-- CQ: ORDINAL
-- question: What does the sixth principle require?
-- expect: [["ex:TextualDefinition"]]
SELECT f.object FROM kb_fact f JOIN kb_fact n ON n.subject=f.subject WHERE n.predicate='ex:number' AND n.object='6'
  AND f.predicate='ex:requires'
-- CQ: START
-- question: What does a principle require?
-- expect: [["ex:TextualDefinition"]]
SELECT object FROM kb_fact WHERE subject='ex:P6' AND predicate='ex:requires'
-- CQ: TERMS
-- question: Which principle requires a textual definition?
-- terms: ["textual definitions principle"]
-- expect: [["ex:TextualDefinition"]]
SELECT object FROM kb_fact WHERE predicate='ex:requires' AND subject=(SELECT entity_id FROM entity_label
  WHERE label='textual definitions principle')
""")
        self.assertEqual(results['JOIN']['status'], 'PASS')
        self.assertEqual((results['NUMBER']['status'], results['NUMBER']['unanchored']), ('LOOKUP', ['6']))
        self.assertEqual(results['ORDINAL']['status'], 'PASS')
        self.assertEqual((results['START']['status'], results['START']['unanchored']), ('LOOKUP', ['ex:P6']))
        self.assertEqual(results['TERMS']['status'], 'LOOKUP')
        self.assertEqual(results['TERMS']['terms_not_in_question'], ['textual definitions principle'])

    def test_patterns_values_and_concatenation_that_name_the_answer_are_lookups(self):
        results = self.run_cq("""-- CQ: LIKE-DEFINITION
-- question: Which principle requires a textual definition?
-- expect: [["ex:P6"]]
SELECT entity_id FROM entity_definition WHERE definition LIKE '%plain words%'
-- CQ: LIKE-TERM
-- terms: ["%plain%"]
-- expect: [["ex:P6"]]
SELECT entity_id FROM entity_definition WHERE definition LIKE '%plain%'
-- CQ: VALUE
-- expect: [["6"]]
SELECT object FROM kb_fact WHERE predicate='ex:number' AND object='6'
-- CQ: CONCAT
-- question: Which principle requires a textual definition?
-- expect: [["ex:P6"]]
SELECT entity_id FROM entity_label WHERE label='textual definition' || 's principle'
-- CQ: CONSTANT
-- question: Which principle requires a textual definition?
-- expect: [["required", "ex:TextualDefinition"]]
SELECT 'required', f.object FROM kb_fact f JOIN entity_label l ON l.entity_id=f.subject
  WHERE l.label='principle' AND f.predicate='ex:requires'
""")
        self.assertEqual(results['LIKE-DEFINITION']['named_answers'], ['ex:P6'])
        self.assertEqual(results['LIKE-TERM']['status'], 'LOOKUP')
        self.assertEqual(results['VALUE']['named_answers'], ['6'])
        self.assertEqual(results['CONCAT']['named_answers'], ['ex:P6'])
        self.assertEqual(results['CONSTANT']['status'], 'FAIL')

    def test_an_output_constant_is_a_row_label(self):
        results = self.run_cq("""-- CQ: CONSTANT
-- question: What does a principle require?
-- expect: [["required", "ex:TextualDefinition"]]
SELECT 'required', f.object FROM kb_fact f WHERE f.predicate='ex:requires' AND f.subject IN
  (SELECT subject FROM kb_fact WHERE predicate='rdf:type' AND object=(SELECT entity_id FROM entity_label WHERE label='principle'))
""")
        self.assertEqual(results['CONSTANT']['status'], 'PASS')


class ExplainTests(unittest.TestCase):
    def test_explain_visits_each_fact_once_with_its_shortest_depth(self):
        db = new_db()
        chain = [f'ex:C{n}' for n in range(30)]
        ontology.load(db, dict(facts=facts(*[(a, 'rdfs:subClassOf', b) for a, b in zip(chain, chain[1:])],
                                           ('ex:x', 'rdf:type', 'ex:C0'))))
        summary = reasoning.reason(db, AS_OF)
        self.assertIn('owl2rl:scm-sco', summary['derived_by_rule'])
        fid = reasoning.fact_id('ex:x', 'rdf:type', 'ex:C29')
        # The time of this process only: another program on the computer does not change the result.
        start = time.process_time()
        tree = reasoning.explain(db, fid)
        self.assertLess(time.process_time() - start, 60)
        ids = [s['fact_id'] for s in tree['steps']]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(tree['steps'][0]['depth'], 0)
        self.assertTrue(all(s['origin'] == 'asserted' for s in tree['steps'] if not s['premises']))
        with self.assertRaisesRegex(ValueError, 'unknown fact'):
            reasoning.explain(db, 'fact-none')

    def test_explain_gives_a_premise_of_two_conclusions_one_time(self):
        # Each level needs two conclusions of the level below: 12 levels have 4096 paths and 37 facts.
        def step(name, body, head):
            return dict(rule_id='ex:' + name, version=1, kind='kb', stratum=0, condition=name, action=name, passage_id='psg:TEST-OD101-S4',
                        body=[['?x', predicate, 'ex:On'] for predicate in body], head=['?x', head, 'ex:On'], negated=[], exceptions=[])
        db, rules = new_db(), []
        for level in range(12):
            below, sides = f'ex:p{level}', (f'ex:left{level}', f'ex:right{level}')
            rules += [step(f'left{level}', [below], sides[0]), step(f'right{level}', [below], sides[1]),
                      step(f'both{level}', sides, f'ex:p{level + 1}')]
        ontology.load(db, dict(rules=rules, facts=facts(('ex:x', 'ex:p0', 'ex:On'))))
        reasoning.reason(db, AS_OF)
        tree = reasoning.explain(db, reasoning.fact_id('ex:x', 'ex:p12', 'ex:On'))
        ids = [s['fact_id'] for s in tree['steps']]
        self.assertEqual((len(ids), len(set(ids))), (37, 37))
        self.assertEqual({s['triple'][1]: s['depth'] for s in tree['steps']}['ex:p0'], 24)


TOC_TEXT = """Contents
1 Introduction ........ 1
2 Graph patterns ........ 3
3 Basic graph pattern matching ........ 5
4 Filters ........ 7
5 Results ........ 9
1 Introduction
A basic graph pattern holds triple patterns. A graph pattern can be optional. The basic graph pattern matches.
2 Graph patterns
A graph pattern groups patterns. Each graph pattern has a scope. A graph pattern can nest.
3 Basic graph pattern matching
A basic graph pattern is a set. The basic graph pattern binds variables. Another basic graph pattern.
"""


class PassageCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, text):
        path = Path(self.tmp.name) / name
        path.write_text(text)
        return path

    def test_a_term_keeps_a_closing_bracket_with_its_partner(self):
        self.assertEqual(passages._clean('has associated axiom(fol)'), 'has associated axiom(fol)')
        self.assertEqual(passages._clean('(default graph)'), 'default graph')
        self.assertEqual(passages._clean('graph)'), 'graph')

    def test_a_word_before_a_prefix_declaration_is_an_identifier_part(self):
        path = self.write('q.md', '# Query\n' + 'PREFIX ex: <http://example.org/>\n' * 4)
        found = {t['term']: t['noise'] for t in passages.terms(path, min_count=3)}
        self.assertEqual(found.get('prefix ex'), 'identifier_part')

    def test_alone_counts_and_listing_spans(self):
        path = self.write('t.txt', TOC_TEXT)
        found = {t['term']: t for t in passages.terms(path, min_count=3, heading=r'^(\d+)\s+[A-Z]')}
        self.assertGreaterEqual(found['graph pattern']['alone'], 3)
        self.assertEqual(found['basic graph'].get('alone'), 0)
        self.assertNotEqual(found['graph pattern']['locator'], '(front matter)')
        self.assertFalse(found['graph pattern']['listing'])
        self.assertTrue(passages.is_listing(TOC_TEXT.split('1 Introduction\nA')[0], 'Contents'))

    def test_support_lists_listing_spans_and_definitions_without_support(self):
        path = self.write('t.txt', TOC_TEXT)
        db = sqlite3.connect(':memory:')
        db.executescript("""
CREATE TABLE kb_lexical_form(form_id TEXT, written_form TEXT, language TEXT);
CREATE TABLE kb_meaning(meaning_id TEXT, definition TEXT, passage_id TEXT, valid_until TEXT);
CREATE TABLE kb_meaning_form(meaning_id TEXT, form_id TEXT);
INSERT INTO kb_lexical_form VALUES('f1','graph pattern','en');
INSERT INTO kb_meaning VALUES('m-front','A graph pattern groups patterns.','psg:front',NULL),
  ('m-good','A graph pattern groups triple patterns and has a scope.','psg:2',NULL),
  ('m-off','A graph pattern is a controlled vocabulary maintained by a registry of national publishers and agencies.','psg:2',NULL);
INSERT INTO kb_meaning_form VALUES('m-front','f1'),('m-good','f1'),('m-off','f1');
""")
        mapping = {'(front matter)': 'psg:front', '2 Graph patterns': 'psg:2'}
        out = {r['meaning_id']: r for r in passages.support(path, db, mapping, heading=r'^(\d+)\s+[A-Z]', min_words=5,
                                                               as_of=AS_OF)['findings']}
        self.assertTrue(out['m-front']['listing'])
        self.assertNotIn('m-good', out)
        self.assertLess(out['m-off']['content_share'], 0.3)

    def test_quote_check_reads_the_literal_values_of_an_rdf_resource(self):
        source = """<?xml version="1.0"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#"
  xmlns:owl="http://www.w3.org/2002/07/owl#" xmlns:skos="http://www.w3.org/2004/02/skos/core#">
  <owl:Class rdf:about="https://example.org/onto#Part"><rdfs:label>part</rdfs:label>
  <skos:definition>An entity that is a portion of another entity at every time it exists.</skos:definition></owl:Class>
</rdf:RDF>"""
        path = self.write('o.owl', source)
        db = sqlite3.connect(':memory:')
        db.executescript("""
CREATE TABLE kb_meaning(meaning_id TEXT, entity_id TEXT, definition TEXT, passage_id TEXT);
INSERT INTO kb_meaning VALUES('m1','ex:Part','An entity that is a portion of another entity at every time it exists.','psg:part'),
                          ('m2','ex:Part','An entity that is a part of another entity.','psg:part');
""")
        out = passages.quote_check(path, db, {'Part': 'psg:part'})['findings']
        self.assertEqual([(r['meaning_id'], r['key']) for r in out], [('m2', 'Part')])

    def test_inspect_gives_the_digest_of_the_text_file(self):
        path = self.write('x.txt', '1 Intro\ntext\n')
        self.assertEqual(passages.inspect(path)['text_sha256'], __import__('hashlib').sha256(path.read_bytes()).hexdigest())


if __name__ == '__main__':
    unittest.main()
