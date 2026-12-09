"""Counts and lines of rdfimport on the sources of the ontology KB in _local/sources."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'kb'))
import rdfimport  # noqa: E402

SOURCES = ROOT / '_local' / 'sources'


@unittest.skipUnless(SOURCES.is_dir(), 'no _local/sources')
class SourceCounts(unittest.TestCase):
    def test_oc_s029(self):
        c = rdfimport.count(SOURCES / 'OC-S029.owl')
        self.assertEqual((c['restrictions'], c['class_expressions']), (31, 48))
        self.assertEqual(c['restrictions'] + c['class_expressions'], 79)

    def test_oc_s031(self):
        c = rdfimport.count(SOURCES / 'OC-S031.owl')
        self.assertEqual((c['restrictions'], c['class_expressions']), (105, 31))
        self.assertEqual(c['restrictions'] + c['class_expressions'], 136)


@unittest.skipUnless(SOURCES.is_dir(), 'no _local/sources')
class SourceLines(unittest.TestCase):
    def test_no_fact_cites_line_one(self):
        for path in sorted(SOURCES.glob('OC-*')):
            if path.suffix.lower() not in ('.ttl', '.owl', '.rdf'):
                continue
            p = rdfimport.Parsed(path)
            with self.subTest(path.name):
                self.assertEqual([f for f in p.facts.values() if f['line'] == 1], [])
                self.assertFalse([i for i in p.entities if str(ROOT) in i])


if __name__ == '__main__':
    unittest.main()
