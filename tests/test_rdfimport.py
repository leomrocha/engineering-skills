import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
import rdfimport  # noqa: E402

SOURCES = ROOT / '_local' / 'sources'

TURTLE = """@prefix ex: <http://example.org/> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .

ex:Part a owl:Class ;
    rdfs:label "Part"@en ;
    rdfs:comment "A piece of a system."@en .

ex:Bolt a owl:Class ;
    rdfs:subClassOf ex:Part ,
        [ a owl:Restriction ; owl:onProperty ex:partOf ; owl:someValuesFrom ex:Assembly ] ,
        [ a owl:Restriction ; owl:onProperty ex:hasHead ; owl:qualifiedCardinality "1"^^xsd:nonNegativeInteger ;
          owl:onClass ex:Head ] ;
    owl:disjointWith ex:Nut .

ex:Fastener a owl:Class ;
    owl:equivalentClass [ owl:unionOf ( ex:Bolt ex:Nut ) ] .

ex:partOf a owl:ObjectProperty ;
    rdfs:domain ex:Part .
"""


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


class TurtleFile(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / 'sample.ttl'
        self.path.write_text(TURTLE)

    def test_counts(self):
        c = rdfimport.count(self.path)
        self.assertEqual((c['restrictions'], c['class_expressions']), (2, 1))
        self.assertEqual(c['by_kind'], {'restriction': 2, 'union': 1})

    def test_locator_is_subject_line(self):
        p = rdfimport.Parsed(self.path)
        self.assertEqual(p.lines['http://example.org/Part'], 6)
        self.assertEqual(p.lines['http://example.org/Bolt'], 10)
        self.assertEqual({e['line'] for e in p.expressions if e['kind'] == 'restriction'}, {10})
        union = [e for e in p.expressions if e['kind'] == 'union'][0]
        self.assertEqual(union['line'], 17)

    def test_axioms(self):
        p = rdfimport.Parsed(self.path)
        predicates = {f['predicate'] for f in p.facts.values()}
        for name in ('rdfs:subClassOf', 'owl:equivalentClass', 'owl:disjointWith', 'rdfs:domain', 'rdfs:comment',
                     'owl:someValuesFrom', 'owl:qualifiedCardinality', 'owl:onClass', 'owl:unionOf'):
            self.assertIn(name, predicates)


class RdfXmlLines(unittest.TestCase):
    def test_xml_line_and_restriction(self):
        xml = """<?xml version="1.0"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
         xmlns:owl="http://www.w3.org/2002/07/owl#"
         xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#"
         xml:base="http://example.org/">
  <owl:Class rdf:about="A"/>
  <owl:Class rdf:about="B">
    <rdfs:subClassOf>
      <owl:Restriction>
        <owl:onProperty rdf:resource="p"/>
        <owl:allValuesFrom rdf:resource="A"/>
      </owl:Restriction>
    </rdfs:subClassOf>
  </owl:Class>
</rdf:RDF>
"""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'x.owl'
            path.write_text(xml)
            p = rdfimport.Parsed(path)
        self.assertEqual(p.lines['http://example.org/B'], 7)
        self.assertEqual([(e['kind'], e['line']) for e in p.expressions], [('restriction', 7)])


class WriteToDatabase(unittest.TestCase):
    def test_write_rows_with_passages(self):
        with tempfile.TemporaryDirectory() as d:
            source = Path(d) / 'sample.ttl'
            source.write_text(TURTLE)
            db_path = Path(d) / 'kb.sqlite3'
            db = sqlite3.connect(db_path)
            db.executescript((ROOT / 'kb' / 'schema.sql').read_text())
            db.execute("INSERT INTO source_document VALUES('D1','test','Sample')")
            db.execute("INSERT INTO document_edition VALUES('E1','D1','1','file','file:sample.ttl')")
            db.execute("INSERT INTO document_section VALUES('S1','E1','file')")
            db.commit()
            db.close()
            with self.assertRaises(ValueError):
                rdfimport.write(db_path, source, 'missing')
            result = rdfimport.write(db_path, source, 'S1')
            self.assertGreater(result['inserted']['kb_fact'], 10)
            again = rdfimport.write(db_path, source, 'S1')
            self.assertNotIn('kb_fact', again['inserted'])
            db = sqlite3.connect(db_path)
            self.assertEqual(db.execute("SELECT count(*) FROM kb_fact WHERE passage_id IS NULL").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM kb_fact f LEFT JOIN src_source_passage p USING(passage_id) "
                                        "WHERE p.passage_id IS NULL").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT locator FROM src_source_passage p JOIN kb_fact f USING(passage_id) "
                                        "WHERE f.subject='http://example.org/Part' AND f.predicate='rdfs:comment'"
                                        ).fetchone()[0], 'sample.ttl:6')
            self.assertEqual(db.execute("SELECT kind FROM kb_entity WHERE entity_id='http://example.org/partOf'"
                                        ).fetchone()[0], 'object_property')
            self.assertEqual(db.execute("SELECT definition FROM kb_meaning WHERE entity_id='http://example.org/Part'"
                                        ).fetchone()[0], 'A piece of a system.')
            self.assertEqual(db.execute("SELECT count(*) FROM kb_fact WHERE predicate='owl:unionOf'").fetchone()[0], 2)
            db.close()


if __name__ == '__main__':
    unittest.main()
