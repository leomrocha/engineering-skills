"""Existing-table controls for direct RDF attestations."""
from contextlib import closing
from dataclasses import replace
import hashlib
import sqlite3
import unittest

from rdflib import Graph

from test_ontology import AS_OF, facts, kb_rule, new_db
from fact_attestations import OCCURRENCE_PREFIX, RDF, REVIEWED_SOURCES, SourcePin, add_attestations, iris, object_term, pinned_citations
from mcp_catalog import records
import ontology
import reasoning

ALIAS = 'ontology-engineering'
TRIPLE = ('rdfs:isDefinedBy', 'rdf:type', 'owl:AnnotationProperty')
PINS = REVIEWED_SOURCES


def passage_for(pin):
    return 'fixture:' + pin.sha256[:12]


def seed(db, pin, *, wrong_digest=False, locator=None):
    pid = passage_for(pin)
    db.execute('INSERT INTO source_document(document_id,issuer,title) VALUES(?,?,?)',
               (pid, pin.issuer, pin.title))
    db.execute('INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES(?,?,?,?,?)',
               (pid, pid, pin.revision, 'fixture', pin.url))
    db.execute('INSERT INTO document_section(section_id,edition_id,locator) VALUES(?,?,?)',
               (pid, pid, pin.locator))
    db.execute('INSERT INTO src_source_passage(passage_id,section_id,locator) VALUES(?,?,?)',
               (pid, pid, locator or pin.locator))
    db.execute("""INSERT INTO src_extraction_record
                  (edition_id,tool,tool_version,arguments,text_sha256,extracted_on,verified_on)
                  VALUES(?,'kb/passages.py','fixture','cut --format rdf',?,'2026-12-11','2026-12-11')""",
               (pid, '0' * 64 if wrong_digest else pin.sha256))


def occurrence(pin, triple=TRIPLE):
    sid = pin.occurrence_id()
    ts = ((sid, 'rdf:type', 'rdf:Statement'), (sid, 'rdf:subject', triple[0]),
          (sid, 'rdf:predicate', triple[1]), (sid, 'rdf:object', triple[2]))
    return [dict(record, passage_id=passage_for(pin)) for record in facts(*ts)]


def lookup(db, alias=ALIAS):
    return records(db, 'facts', {'term': reasoning.fact_id(*TRIPLE)}, alias=alias)[0]


class FactAttestationTests(unittest.TestCase):
    def test_new_ingestion_citation_requires_the_exact_bound_raw_and_output(self):
        from ingestion import append_extraction, install

        pin = replace(PINS[1], raw_sha256='1' * 64)
        edition = passage_for(pin)
        with closing(new_db()) as db:
            db.row_factory = sqlite3.Row
            seed(db, pin)
            self.assertEqual(pinned_citations(db, pin), [])  # Legacy output alone is insufficient.
            install(db, ontology=True)
            run = append_extraction(db, '2' * 64, {
                'edition_id': edition, 'text_sha256': pin.sha256, 'tool': 'fixture',
                'tool_version': '1', 'arguments': 'fixture', 'heading': None,
                'extracted_on': AS_OF, 'verified_on': None, 'span_count': None,
            }, raw_sha256=pin.raw_sha256)
            db.execute('UPDATE src_source_passage SET span_sha256=? WHERE passage_id=?', ('3' * 64, edition))
            db.execute('INSERT INTO src_passage_ingestion VALUES(?,?,?,?,?,?,?)',
                       (edition, edition, edition, run, pin.sha256, pin.locator, '3' * 64))
            self.assertEqual(pinned_citations(db, pin), [])
            db.execute('UPDATE src_ingestion_run SET verified_on=?,span_count=1 WHERE run_id=?', (AS_OF, run))
            self.assertEqual(pinned_citations(db, replace(pin, raw_sha256='4' * 64)), [])
            self.assertEqual(pinned_citations(db, replace(pin, sha256='4' * 64)), [])
            citation, = pinned_citations(db,pin)
            self.assertEqual((citation['passage_id'],citation['run_id']), (edition,run))

    def test_two_verified_direct_citations_preserve_legacy_primary(self):
        with closing(new_db()) as db:
            db.row_factory = sqlite3.Row
            with db:
                for pin in PINS:
                    seed(db, pin)
            ontology.load(db, {'facts': [dict(facts(TRIPLE)[0], passage_id=passage_for(PINS[0]))]})
            before = db.total_changes
            first = lookup(db)
            self.assertEqual(db.total_changes, before)
            self.assertEqual([v['locator'] for v in first['direct_attestations']], [PINS[0].locator])
            exported = ontology.export_turtle(db, include_derived=True)
            ontology.load(db, {'facts': occurrence(PINS[1])})
            self.assertEqual(ontology.export_turtle(db, include_derived=True), exported)
            db.execute('PRAGMA query_only=ON')
            before = db.total_changes
            result = lookup(db)
            self.assertEqual(result['passage_id'], first['passage_id'])
            self.assertEqual(result['origin'], 'asserted')
            self.assertEqual(result['inferred_support'], [])
            self.assertEqual([(v['locator'], v['sha256'], v['primary']) for v in result['direct_attestations']],
                             [(PINS[0].locator, PINS[0].sha256, True), (PINS[1].locator, PINS[1].sha256, False)])
            self.assertEqual(lookup(db, 'project')['direct_attestations'], [])
            occurrences = records(db, 'facts', {'term': PINS[1].occurrence_id()}, alias=ALIAS)
            self.assertEqual({v.get('record_role') for v in occurrences}, {'source-evidence-occurrence'})
            self.assertEqual(db.total_changes, before)

    def test_verified_skos_representations_keep_both_direct_attestations(self):
        skos = 'http://www.w3.org/2004/02/skos/core'
        triple = ('skos:semanticRelation', 'rdfs:domain', 'skos:Concept')
        typed = (('iri', skos+'#semanticRelation'), ('iri', 'http://www.w3.org/2000/01/rdf-schema#domain'),
                 ('iri', skos+'#Concept'))
        pins = [
            SourcePin(ALIAS, typed, 'W3C', 'OC-S013-skos-owl1-dl', 'Recommendation 2009-08-18',
                      skos, 'OC-S013-skos-owl1-dl.rdf:249',
                      '6c40895054df0c6584833effc801e1cddc57a04347b617a38efa590ca78a1733'),
            SourcePin(ALIAS, typed, 'W3C', 'SKOS Vocabulary', 'Recommendation 2009-08-18',
                      skos, 'OC-S013-skos.rdf:252',
                      'e79633b8d0564816cee8a99f5c9acf9a0e6fc7257c7209acd684ecad53a89dd6'),
        ]
        with closing(new_db()) as db:
            db.row_factory = sqlite3.Row
            with db:
                for pin in pins:
                    seed(db, pin)
            first = dict(facts(triple)[0], passage_id=passage_for(pins[0]))
            ontology.load(db, {'facts': [first, *occurrence(pins[1], triple)]})
            hit, = records(db, 'facts', {'term': reasoning.fact_id(*triple)}, alias=ALIAS)
            self.assertEqual([(c['locator'], c['primary']) for c in hit['direct_attestations']],
                             [(pins[0].locator, True), (pins[1].locator, False)])
            unreviewed, = records(db, 'facts', {'term': reasoning.fact_id(*triple)}, alias='project')
            self.assertEqual(unreviewed['direct_attestations'], [])
            self.assertEqual(hit['passage_id'], passage_for(pins[0]))
            self.assertEqual(hit['inferred_support'], [])

    def test_direct_occurrence_does_not_change_selected_derivation_or_bm25(self):
        base = facts((TRIPLE[0], TRIPLE[1], 'urn:fixture:Annotation'),
                     ('urn:fixture:Annotation', 'rdfs:subClassOf', TRIPLE[2]))
        target = reasoning.fact_id(*TRIPLE)
        with closing(new_db()) as db:
            with db:
                seed(db, PINS[1])
            ontology.load(db, {'facts': base})
            reasoning.reason(db, AS_OF)
            before = reasoning.explain(db, target)
            orig = db.execute('SELECT * FROM kb_fact WHERE fact_id=?', (target,)).fetchone()
            bm25 = "SELECT statement_id,rank FROM statement_fts WHERE statement_fts MATCH 'ontology' ORDER BY 2,1"
            hits = db.execute(bm25).fetchall()
            self.assertTrue(hits)
            db.row_factory = sqlite3.Row
            first = lookup(db)
            self.assertEqual(first['direct_attestations'], [])
            self.assertTrue(first['inferred_support'])
            db.row_factory = None
            ontology.load(db, {'facts': occurrence(PINS[1])})
            self.assertEqual(reasoning.stored_fact_id(db, (*TRIPLE, 'entity', None, None)), target)
            self.assertEqual(reasoning.explain(db, target), before)
            self.assertEqual(db.execute('SELECT * FROM kb_fact WHERE fact_id=?', (target,)).fetchone(), orig)
            reasoning.reason(db, AS_OF)
            self.assertEqual(reasoning.explain(db, target), before)
            self.assertEqual(db.execute(bm25).fetchall(), hits)
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA query_only=ON')
            changed = db.total_changes
            hit = lookup(db)
            self.assertEqual(hit['run_id'], first['run_id'])
            self.assertEqual(hit['origin'], 'derived')
            self.assertIsNone(hit['passage_id'])
            self.assertEqual(hit['inferred_support'], first['inferred_support'])
            citation, = hit['direct_attestations']
            self.assertEqual((citation['locator'], citation['primary'], citation['evidence_role'],
                              citation['occurrence_id']),
                             (PINS[1].locator, False, 'direct-source-occurrence', PINS[1].occurrence_id()))
            self.assertEqual(db.total_changes, changed)

    def test_derived_fact_rejects_wrong_scope_unreified_passage_and_competing_origins(self):
        base = facts((TRIPLE[0], TRIPLE[1], 'urn:fixture:Annotation'),
                     ('urn:fixture:Annotation', 'rdfs:subClassOf', TRIPLE[2]))
        target = reasoning.fact_id(*TRIPLE)
        for case in ('wrong-digest', 'wrong-scope', 'passage-only', 'competing-origin'):
            with self.subTest(case=case), closing(new_db()) as db:
                with db:
                    seed(db, PINS[1], wrong_digest=case == 'wrong-digest')
                ontology.load(db, {'facts': base})
                reasoning.reason(db, AS_OF)
                if case == 'passage-only':
                    with db:
                        db.execute('UPDATE kb_fact SET passage_id=? WHERE fact_id=?',
                                   (passage_for(PINS[1]), target))
                else:
                    rows = occurrence(PINS[1])
                    if case == 'wrong-scope':
                        rows[1]['valid_from'] = '2026-01-01'
                    ontology.load(db, {'facts': rows})
                if case == 'competing-origin':
                    with db:
                        db.execute("""INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,origin,passage_id)
                                      VALUES('fixture-competing',?,?,?,'entity','asserted',?)""",
                                   (*TRIPLE, passage_for(PINS[1])))
                db.row_factory = sqlite3.Row
                hit = lookup(db)
                self.assertEqual(hit['origin'], 'derived')
                self.assertEqual(hit['direct_attestations'], [])

    def test_raw_acquisition_and_old_extraction_remain_distinct(self):
        pin = PINS[1]
        with closing(new_db()) as db:
            db.row_factory = sqlite3.Row
            with db:
                seed(db, pin, wrong_digest=True)
                pid = passage_for(pin)
                db.execute("""INSERT INTO acquisition_receipt(edition_id,url,sha256,bytes,content_type,retrieved)
                              VALUES(?,?,?,128,'application/rdf+xml','2026-12-11')""",
                           (pid, pin.url, pin.sha256))
            old, = db.execute('SELECT text_sha256 FROM src_extraction_record WHERE edition_id=?', (pid,)).fetchone()
            self.assertEqual(old, '0'*64)
            with self.assertRaises(sqlite3.IntegrityError), db:
                db.execute("""INSERT INTO src_extraction_record
                              (edition_id,tool,tool_version,arguments,text_sha256,extracted_on,verified_on)
                              VALUES(?,'kb/passages.py','fixture','cut --format rdf',?,'2026-12-12','2026-12-12')""",
                           (pid, pin.sha256))
            ontology.load(db, {'facts': [*facts(TRIPLE), *occurrence(pin)]})
            self.assertEqual(lookup(db)['direct_attestations'], [])
            latest, = db.execute('SELECT text_sha256 FROM src_extraction_record WHERE edition_id=?', (pid,)).fetchone()
            self.assertEqual(latest, old)

    def test_occurrence_cannot_override_source_pin_or_triple(self):
        for failure in ('digest', 'locator', 'iri', 'kind', 'extra-role', 'validity'):
            with self.subTest(failure=failure), closing(new_db()) as db:
                db.row_factory = sqlite3.Row
                with db:
                    seed(db, PINS[0])
                    seed(db, PINS[1], wrong_digest=failure == 'digest',
                         locator='unverified:120' if failure == 'locator' else None)
                rows = occurrence(PINS[1])
                if failure == 'iri':
                    rows = occurrence(PINS[1], (*TRIPLE[:2], 'urn:fixture:another-annotation-property'))
                elif failure == 'kind':
                    rows[-1]['object_kind'] = 'literal'
                elif failure == 'validity':
                    rows[-1]['valid_from'] = '2026-01-01'
                elif failure == 'extra-role':
                    rows += [dict(facts((PINS[1].occurrence_id(), 'rdf:object', 'owl:Class'))[0],
                                  passage_id=passage_for(PINS[1]))]
                base_fact = dict(facts(TRIPLE)[0], passage_id=passage_for(PINS[0]))
                ontology.load(db, {'facts': [base_fact, *rows]})
                self.assertEqual([v['locator'] for v in lookup(db)['direct_attestations']], [PINS[0].locator])

    def test_term_identity_keeps_lexical_form_datatype_language_and_iri(self):
        expand = lambda v: v if v.startswith('urn:') else None
        self.assertNotEqual(object_term('urn:fixture:o', 'entity', None, None, expand),
                            object_term('urn:fixture:o', 'literal', None, None, expand))
        self.assertNotEqual(object_term('01', 'literal', 'urn:datatype:integer', None, expand),
                            object_term('1', 'literal', 'urn:datatype:integer', None, expand))
        self.assertNotEqual(object_term('one', 'literal', None, 'en', expand),
                            object_term('one', 'literal', None, 'fr', expand))
        self.assertEqual(object_term('one', 'literal', None, 'EN', expand),
                         object_term('one', 'literal', None, 'en', expand))
        self.assertIsNone(object_term('one', 'literal', 'urn:datatype:integer', 'en', expand))

    def test_reviewed_literal_occurrence_requires_exact_lexical_term(self):
        triple = ('urn:fixture:s', 'urn:fixture:p', 'one')
        normalized = (('iri', triple[0]), ('iri', triple[1]), ('literal', 'one', RDF+'langString', 'en'))
        sources = [
            b'<urn:fixture:s> <urn:fixture:p> "one"@en .',
            b'<urn:fixture:s> <urn:fixture:p> "one"@en . # independent fixture',
        ]
        pins = [replace(pin, triple=normalized, sha256=hashlib.sha256(raw).hexdigest())
                for pin, raw in zip(PINS, sources)]
        for raw in sources:
            _, _, obj = next(iter(Graph().parse(data=raw, format='turtle')))
            self.assertEqual((str(obj), obj.language), ('one', 'en'))
        for language, expected in (('EN', 2), ('fr', 1)):
            with self.subTest(language=language), closing(new_db()) as db:
                db.row_factory = sqlite3.Row
                with db:
                    for pin in pins:
                        seed(db, pin)
                base = dict(facts(triple)[0], object_kind='literal', language='en', passage_id=passage_for(pins[0]))
                rows = occurrence(pins[1], triple)
                rows[-1].update(object_kind='literal', language=language)
                ontology.load(db, {'facts': [base, *rows]})
                term = reasoning.fact_id(*triple, kind='literal', language='en')
                result = records(db, 'facts', {'term': term}, alias=ALIAS)
                self.assertEqual(len(result), 1)
                scored = add_attestations(db, result, ALIAS, pins=pins)
                self.assertEqual(len(scored[0]['direct_attestations']), expected)

    def test_inferred_support_stays_separate_and_occurrences_cannot_trigger_rules(self):
        with closing(new_db()) as db:
            db.row_factory = sqlite3.Row
            with db:
                for pin in PINS:
                    seed(db, pin)
            derives = kb_rule('fixture-rule', 1, [('?s', 'rdf:subject', '?o')],
                              ('?o', 'urn:fixture:metadata-leak', 'urn:fixture:object'))
            control = ('urn:fixture:domain', 'rdfs:subClassOf', 'urn:fixture:super')
            instance = ('urn:fixture:entity', 'rdf:type', 'urn:fixture:domain')
            ontology.load(db, {'facts': facts(control, instance), 'rules': [derives]})
            reasoning.reason(db, AS_OF)
            def inferred_facts():
                return {tuple(row) for row in db.execute("SELECT subject,predicate,object FROM kb_fact WHERE origin='derived'")}
            before = inferred_facts()
            def domain_graph():
                return {triple for triple in Graph().parse(data=ontology.export_turtle(db, True), format='turtle')
                        if not str(triple[0]).startswith(OCCURRENCE_PREFIX)}
            graph_before = domain_graph()
            ontology.load(db, {'facts': occurrence(PINS[1])})
            reasoning.reason(db, AS_OF)
            self.assertEqual(inferred_facts(), before)
            self.assertEqual(domain_graph(), graph_before)
            self.assertEqual(records(db, 'facts', {'term': reasoning.fact_id(*TRIPLE)}, alias=ALIAS), [])
            target = reasoning.fact_id('urn:fixture:entity', 'rdf:type', 'urn:fixture:super')
            result = records(db, 'facts', {'term': target}, alias=ALIAS)[0]
            self.assertEqual(result['origin'], 'derived')
            self.assertTrue(result['inferred_support'])
            self.assertEqual(result['direct_attestations'], [])

    def test_explicit_iri_and_reserved_prefix_cannot_be_rebound_by_entity_label(self):
        with closing(new_db()) as db:
            explicit = 'http://www.w3.org/2000/01/rdf-schema#isDefinedBy'
            db.execute("INSERT INTO kb_entity(entity_id,iri,kind) VALUES(?,?,'annotation_property')",
                       (explicit, 'urn:fixture:wrong'))
            self.assertEqual(iris(db)(explicit), explicit)
            db.execute("UPDATE kb_namespace SET iri='urn:fixture:other:' WHERE prefix='rdfs'")
            self.assertIsNone(iris(db)('rdfs:isDefinedBy'))

    def test_shared_display_label_does_not_authorize_an_iri(self):
        with closing(new_db()) as db:
            db.row_factory = sqlite3.Row
            with db:
                for pin in PINS:
                    seed(db, pin)
            real = 'http://www.w3.org/2000/01/rdf-schema#isDefinedBy'
            entities = [dict(entity_id=TRIPLE[0], iri=real, kind='annotation_property'),
                        dict(entity_id='fixture:other', iri='urn:fixture:other', kind='annotation_property')]
            meanings = [dict(meaning_id='fixture:meaning'+str(i), entity_id=e['entity_id'], domain_id='general',
                             definition='Synthetic term for identity comparison', authority='domain_passage',
                             passage_id=passage_for(PINS[0])) for i,e in enumerate(entities)]
            forms = [dict(meaning_id=m['meaning_id'], written_form='Shared term', language='en',
                          form_type='canonical', passage_id=passage_for(PINS[0])) for m in meanings]
            ontology.load(db, {'entities': entities, 'meanings': meanings, 'forms': forms})
            base_fact = dict(facts(TRIPLE)[0], passage_id=passage_for(PINS[0]))
            other = dict(facts(('fixture:other', *TRIPLE[1:]))[0], passage_id=passage_for(PINS[0]))
            ontology.load(db, {'facts': [base_fact, other, *occurrence(PINS[1], ('fixture:other', *TRIPLE[1:]))]})
            bad = records(db, 'facts', {'term': reasoning.fact_id('fixture:other', *TRIPLE[1:])}, alias=ALIAS)[0]
            hits = records(db, 'facts', {'term': 'Shared term'}, alias=ALIAS)
            answers = [v for v in hits if v.get('record_role') != 'source-evidence-occurrence']
            self.assertEqual({v['subject'] for v in answers}, {TRIPLE[0], 'fixture:other'})
            self.assertEqual(len(answers), 2)
            self.assertEqual(bad['direct_attestations'], [])
            self.assertEqual([v['locator'] for v in lookup(db)['direct_attestations']], [PINS[0].locator])
