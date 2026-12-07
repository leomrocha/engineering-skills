"""Ontology layer, iteration 3 patch: extraction records, triage rules, record export, subject guard, structure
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
import reasoning  # noqa: E402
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
            "SELECT s.edition_id,s.section_id FROM source_passage p JOIN document_section s USING(section_id) "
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

    def test_a_bulk_triage_rule_needs_a_read_sample_without_terms(self):
        rule = dict(triage_rule_id='tr:tail', test='statistical candidate with spans 1 and count below 4', decision='not_a_term')
        decisions = [dict(written_form=f'word {n}', language='en', decision='not_a_term', reason='Rule tr:tail.',
                          triage_rule_id='tr:tail') for n in range(5)]
        ontology.load(self.db, dict(triage_rules=[rule], decisions=decisions))
        report = ontology.closure(self.db)
        self.assertEqual(report['triage_rule_unchecked']['items'], [['tr:tail', None, None, 5]])
        self.assertEqual(report['status'], 'OPEN')
        sample = ontology.triage_sample(self.db, 'tr:tail', 3, 'seed-1')
        self.assertEqual(sample['decided'], 5)
        self.assertEqual(len(sample['sample']), 3)
        self.assertEqual(sample, ontology.triage_sample(self.db, 'tr:tail', 3, 'seed-1'))
        ontology.load(self.db, dict(triage_rules=[dict(rule, sample_seed='seed-1', sample_size=3, sample_terms=0,
                                                       checked_on=AS_OF)]))
        self.assertEqual(ontology.closure(self.db)['triage_rule_unchecked']['count'], 1)
        with self.assertRaisesRegex(ValueError, 'different value'):
            ontology.load(self.db, dict(triage_rules=[dict(rule, sample_seed='seed-1', sample_size=5, sample_terms=0,
                                                           checked_on=AS_OF)]))

    def test_a_sample_with_a_term_keeps_the_rule_open_and_a_withdrawal_removes_the_assignment(self):
        rule = dict(triage_rule_id='tr:phrase', test='phrase', decision='not_a_term', sample_seed='s', sample_size=2,
                    sample_terms=1, checked_on=AS_OF)
        ontology.load(self.db, dict(triage_rules=[rule], decisions=[
            dict(written_form='graph isomorphism', language='en', decision='not_a_term', reason='Rule tr:phrase.',
                 triage_rule_id='tr:phrase'),
            dict(written_form='of the', language='en', decision='not_a_term', reason='Rule tr:phrase.',
                 triage_rule_id='tr:phrase')]))
        self.assertEqual(ontology.closure(self.db)['triage_rule_unchecked']['items'], [['tr:phrase', 2, 1, 2]])
        result = ontology.withdraw(self.db, dict(reason='A term of the KB subject.', date=AS_OF, decisions=[
            dict(written_form='graph isomorphism', language='en')]))
        self.assertEqual(result['removed']['triage_assignment'], 1)
        self.assertEqual(result['removed']['form_decision'], 1)
        with self.assertRaisesRegex(ValueError, 'triage rule'):
            ontology.load(self.db, dict(decisions=[dict(written_form='x y', language='en', decision='out_of_scope',
                                                        reason='r', triage_rule_id='tr:phrase')]))

    def test_exclusions_are_checked_against_digest_sets(self):
        ontology.load(self.db, dict(candidates=[dict(document_id=self.db.execute('SELECT document_id FROM source_document').fetchone()[0],
                                                     term=f'term {n}', count=3) for n in range(300)]))
        start = time.monotonic()
        ontology.load(self.db, dict(exclusions=[dict(written_form=f'term {n}', decision='out_of_scope', reason='r')
                                                for n in range(0, 300, 2)]))
        self.assertLess(time.monotonic() - start, 5)
        self.assertEqual(self.db.execute('SELECT count(*) FROM term_candidate').fetchone()[0], 150)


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
            triage_rules=[dict(triage_rule_id='tr:noise', test='noise url', decision='not_a_term', sample_seed='s',
                               sample_size=1, sample_terms=0, checked_on=AS_OF)],
            decisions=[dict(written_form='www example', language='en', decision='not_a_term', reason='URL part.',
                            triage_rule_id='tr:noise'),
                       dict(written_form='the method', language='en', decision='not_a_term', reason='A phrase.')],
            exclusions=[dict(term_sha256=ontology.term_digest('hidden example'), decision='out_of_scope', reason='r')],
            candidates=[dict(document_id=document, term='graph pattern', language='en', method='statistical', count=9,
                             passage_id=P3)])

    def test_export_and_load_give_the_same_records(self):
        first = new_db()
        ontology.load(first, self.records(first))
        records, occurrences = ontology.export_records(first)
        self.assertEqual(len(occurrences['occurrences']), 1)
        self.assertNotIn('hidden example', json.dumps(records))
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


class ScreenTests(unittest.TestCase):
    def test_a_guard_finds_stored_strings_and_record_files_without_printing_them(self):
        db = new_db()
        ontology.load(db, dict(entities=[dict(entity_id='ex:Thing', kind='class', iri='https://other.example/ZZ_0001')],
                               meanings=[meaning('mT', 'ex:Thing', 'A thing.')],
                               forms=[dict(meaning_id='mT', written_form='zebra crossing', language='en', form_type='canonical')]))
        report = ontology.screen(db, ['zebra', 'ZZ_\\d+'])
        self.assertEqual(report['status'], 'MATCH')
        self.assertEqual(sorted((r[0], r[3]) for r in report['items']), [('entity', 1), ('lexical_form', 0)])
        self.assertNotIn('zebra', json.dumps(report))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'records.json'
            path.write_text(json.dumps(dict(decisions=[dict(written_form='Zebra node')])))
            report = ontology.screen(db, ['zebra'], [path])
        self.assertIn([str(path), '$.decisions[0].written_form', None, 0], report['items'])
        self.assertEqual(ontology.screen(db, ['giraffe'])['status'], 'CLEAN')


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
SELECT f.subject FROM fact f JOIN entity_label l ON l.entity_id=f.object WHERE l.label='textual definition'
  AND f.predicate='ex:requires'
-- CQ: NUMBER
-- question: Which principle requires a textual definition?
-- expect: [["ex:P6"]]
SELECT subject FROM fact WHERE predicate='ex:number' AND object='6'
-- CQ: ORDINAL
-- question: What does the sixth principle require?
-- expect: [["ex:TextualDefinition"]]
SELECT f.object FROM fact f JOIN fact n ON n.subject=f.subject WHERE n.predicate='ex:number' AND n.object='6'
  AND f.predicate='ex:requires'
-- CQ: START
-- question: What does a principle require?
-- expect: [["ex:TextualDefinition"]]
SELECT object FROM fact WHERE subject='ex:P6' AND predicate='ex:requires'
-- CQ: TERMS
-- question: Which principle requires a textual definition?
-- terms: ["textual definitions principle"]
-- expect: [["ex:TextualDefinition"]]
SELECT object FROM fact WHERE predicate='ex:requires' AND subject=(SELECT entity_id FROM entity_label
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
SELECT object FROM fact WHERE predicate='ex:number' AND object='6'
-- CQ: CONCAT
-- question: Which principle requires a textual definition?
-- expect: [["ex:P6"]]
SELECT entity_id FROM entity_label WHERE label='textual definition' || 's principle'
-- CQ: CONSTANT
-- question: Which principle requires a textual definition?
-- expect: [["required", "ex:TextualDefinition"]]
SELECT 'required', f.object FROM fact f JOIN entity_label l ON l.entity_id=f.subject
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
SELECT 'required', f.object FROM fact f WHERE f.predicate='ex:requires' AND f.subject IN
  (SELECT subject FROM fact WHERE predicate='rdf:type' AND object=(SELECT entity_id FROM entity_label WHERE label='principle'))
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
        start = time.monotonic()
        tree = reasoning.explain(db, fid)
        self.assertLess(time.monotonic() - start, 5)
        ids = [s['fact_id'] for s in tree['steps']]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(tree['steps'][0]['depth'], 0)
        self.assertTrue(all(s['origin'] == 'asserted' for s in tree['steps'] if not s['premises']))
        with self.assertRaisesRegex(ValueError, 'unknown fact'):
            reasoning.explain(db, 'fact-none')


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
CREATE TABLE lexical_form(form_id TEXT, written_form TEXT, language TEXT);
CREATE TABLE meaning(meaning_id TEXT, definition TEXT, passage_id TEXT, valid_until TEXT);
CREATE TABLE meaning_form(meaning_id TEXT, form_id TEXT);
INSERT INTO lexical_form VALUES('f1','graph pattern','en');
INSERT INTO meaning VALUES('m-front','A graph pattern groups patterns.','psg:front',NULL),
  ('m-good','A graph pattern groups triple patterns and has a scope.','psg:2',NULL),
  ('m-off','A graph pattern is a controlled vocabulary maintained by a registry of national publishers and agencies.','psg:2',NULL);
INSERT INTO meaning_form VALUES('m-front','f1'),('m-good','f1'),('m-off','f1');
""")
        mapping = {'(front matter)': 'psg:front', '2 Graph patterns': 'psg:2'}
        out = {r['meaning_id']: r for r in passages.support(path, db, mapping, heading=r'^(\d+)\s+[A-Z]', min_words=5)}
        self.assertTrue(out['m-front']['listing'])
        self.assertNotIn('m-good', out)
        self.assertLess(out['m-off']['content_share'], 0.3)

    def test_overlap_compares_an_rdf_resource_with_the_meaning_of_its_entity(self):
        source = """<?xml version="1.0"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#"
  xmlns:owl="http://www.w3.org/2002/07/owl#" xmlns:skos="http://www.w3.org/2004/02/skos/core#">
  <owl:Class rdf:about="https://example.org/onto#Part"><rdfs:label>part</rdfs:label>
  <skos:definition>An entity that is a portion of another entity at every time it exists.</skos:definition></owl:Class>
</rdf:RDF>"""
        path = self.write('o.owl', source)
        db = sqlite3.connect(':memory:')
        db.executescript("""
CREATE TABLE namespace(prefix TEXT, iri TEXT);
CREATE TABLE entity(entity_id TEXT, iri TEXT);
CREATE TABLE lexical_form(form_id TEXT, written_form TEXT, language TEXT);
CREATE TABLE meaning(meaning_id TEXT, entity_id TEXT, definition TEXT, passage_id TEXT);
CREATE TABLE source_passage(passage_id TEXT, summary TEXT);
CREATE TABLE inference_rule(rule_id TEXT, version INTEGER, condition TEXT, action TEXT, passage_id TEXT);
CREATE TABLE rule_exception(rule_id TEXT, version INTEGER, position INTEGER, description TEXT, passage_id TEXT);
INSERT INTO namespace VALUES('ex','https://example.org/onto#');
INSERT INTO entity VALUES('ex:Part',NULL);
INSERT INTO meaning VALUES('m1','ex:Part','An entity that is a portion of another entity at every time it exists.','psg:group');
""")
        out = passages.overlap(path, db, {})
        self.assertEqual([(r['record'], r['key']) for r in out], [('m1', 'Part')])

    def test_inspect_gives_the_digest_of_the_text_file(self):
        path = self.write('x.txt', '1 Intro\ntext\n')
        self.assertEqual(passages.inspect(path)['text_sha256'], __import__('hashlib').sha256(path.read_bytes()).hexdigest())


if __name__ == '__main__':
    unittest.main()
