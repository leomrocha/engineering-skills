"""Counts and lines of rdfimport on the RDF fixture files in the folder fixtures of this test folder.

The fixture files are test inputs that the test authors wrote. No fixture file is a copy of a source document.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'kb'))
import rdfimport  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / 'fixtures'
RDF_SUFFIXES = ('.ttl', '.owl', '.rdf')


class SourceCounts(unittest.TestCase):
    def test_rdf_xml_fixture(self):
        c = rdfimport.count(FIXTURES / 'rdf-fixture.owl')
        self.assertEqual(c['format'], 'xml')
        self.assertEqual((c['restrictions'], c['class_expressions']), (4, 4))
        self.assertEqual(c['by_kind'], {'complement': 1, 'intersection': 1, 'restriction': 4, 'union': 2})
        self.assertEqual(c['unlocated'], 0)

    def test_turtle_fixture(self):
        c = rdfimport.count(FIXTURES / 'rdf-fixture.ttl')
        self.assertEqual(c['format'], 'turtle')
        self.assertEqual((c['restrictions'], c['class_expressions']), (2, 2))
        self.assertEqual(c['by_kind'], {'one_of': 1, 'restriction': 2, 'union': 1})
        self.assertEqual(c['unlocated'], 0)


class SourceLines(unittest.TestCase):
    def test_no_fact_cites_line_one(self):
        paths = sorted(p for p in FIXTURES.iterdir() if p.suffix.lower() in RDF_SUFFIXES)
        self.assertEqual([p.name for p in paths], ['rdf-fixture.owl', 'rdf-fixture.ttl'])
        for path in paths:
            p = rdfimport.Parsed(path)
            with self.subTest(path.name):
                self.assertTrue(p.facts)
                self.assertEqual([f for f in p.facts.values() if f['line'] == 1], [])
                self.assertFalse([i for i in p.entities if str(ROOT) in i])


if __name__ == '__main__':
    unittest.main()
