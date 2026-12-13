"""Check the representation of datatype ranges in the Controlled Language suite."""
from pathlib import Path
import unittest

from test_ontology import facts, new_db, ontology


SUITE = (Path(__file__).resolve().parent / 'controlled-language' /
         'controlled_language_competency_queries.sql')
LIME = 'http://www.w3.org/ns/lemon/lime#'
DATATYPE = 'http://www.w3.org/2001/XMLSchema#language'


class DatatypeRangeCompetencyTests(unittest.TestCase):
    def result(self, value, kind='entity', object_entities=()):
        db = new_db()
        self.addCleanup(db.close)
        assertion, = facts((LIME + 'language', 'rdfs:range', value, kind))
        if kind == 'literal':
            assertion['datatype'] = 'xsd:language'
        ontology.load(db, {
            'namespaces': {'lime': LIME, 'http': 'https://example.org/other/'},
            'entities': [{'entity_id': LIME + 'language', 'iri': LIME + 'language',
                          'kind': 'datatype_property'}, *object_entities],
            'facts': [assertion],
        })
        return next(row for row in ontology.competency(db, SUITE) if row['id'] == 'CQ-CL-03')

    def test_reads_compact_absolute_and_entity_backed_iri_as_the_same_datatype(self):
        cases = {
            'compact': ('xsd:language', ()),
            'absolute': (DATATYPE, ()),
            'entity-backed': ('test:datatype', ({'entity_id': 'test:datatype',
                                                'iri': DATATYPE, 'kind': 'datatype'},)),
        }
        for name, (value, entities) in cases.items():
            with self.subTest(name=name):
                result = self.result(value, object_entities=entities)
                self.assertEqual((result['status'], result['rows']), ('PASS', [[DATATYPE]]))

    def test_typed_literal_with_an_iri_lexical_value_is_not_a_range_iri(self):
        result = self.result(DATATYPE, kind='literal')
        self.assertEqual((result['status'], result['rows']), ('FAIL', []))

    def test_unknown_prefix_does_not_become_a_resolved_iri(self):
        result = self.result('unknown:language')
        self.assertEqual((result['status'], result['rows']), ('FAIL', [['unknown:language']]))
