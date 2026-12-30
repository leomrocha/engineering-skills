import contextlib
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
import ontology  # noqa: E402
import rdfimport  # noqa: E402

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


class PropertyKinds(unittest.TestCase):
    def test_generic_requires_explicit_property_and_keeps_supported_owl_types(self):
        with tempfile.TemporaryDirectory() as temp:
            file=Path(temp)/'properties.ttl'
            file.write_text("""
                @prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
                @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
                @prefix owl: <http://www.w3.org/2002/07/owl#> .
                @prefix ex: <https://example.test/> .
                ex:generic a rdf:Property ; rdfs:range rdfs:Resource .
                ex:object a rdf:Property, owl:ObjectProperty .
                ex:data a rdf:Property, owl:DatatypeProperty .
                ex:annotation a rdf:Property, owl:AnnotationProperty .
                ex:rangeOnly rdfs:range rdfs:Resource .
                ex:individual a owl:NamedIndividual .
            """)
            parsed=rdfimport.Parsed(file)
            self.assertEqual(parsed.entities.get('https://example.test/generic'),'rdf_property')
            self.assertEqual(parsed.entities.get('https://example.test/object'),'object_property')
            self.assertEqual(parsed.entities.get('https://example.test/data'),'datatype_property')
            self.assertEqual(parsed.entities.get('https://example.test/annotation'),'annotation_property')
            self.assertNotIn('https://example.test/rangeOnly',parsed.entities)
            self.assertEqual(parsed.entities.get('https://example.test/individual'),'individual')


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
            db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('D1','test','Sample')")
            db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES('E1','D1','1','file','file:sample.ttl')")
            db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('S1','E1','file')")
            ontology.create(db)
            db.execute("INSERT INTO kb_domain(domain_id,label,parent_domain_id,subject_id) VALUES('general','General',NULL,NULL)")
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



TURTLE_ALONE = """@prefix ex: <http://example.org/> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .

ex:Part
    a owl:Class ;
    rdfs:label "Part"@en , "Pieza"@es , "Teil"@de , "Stueck"@de ;
    rdfs:comment "A piece of a system."@en .

ex:Whole
    a owl:Class ;
    owl:unionOf ( ex:Part ex:Rest ) ;
    owl:hasKey ( ex:code ) .

ex:near
    a owl:ObjectProperty , owl:SymmetricProperty , owl:TransitiveProperty ;
    owl:equivalentProperty ex:closeTo ;
    owl:propertyChainAxiom ( ex:partOf ex:near ) .

[] a owl:AllDisjointClasses ;
   owl:members ( ex:Part ex:Rest ) .
"""

XML_NO_BASE = """<?xml version="1.0"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
         xmlns:owl="http://www.w3.org/2002/07/owl#">
  <owl:DatatypeProperty rdf:ID="latitude"/>
  <owl:Class rdf:about="#Place">
    <owl:equivalentClass>
      <owl:Restriction>
        <owl:onProperty rdf:resource="#latitude"/>
        <owl:minCardinality>1</owl:minCardinality>
      </owl:Restriction>
    </owl:equivalentClass>
  </owl:Class>
</rdf:RDF>
"""


def schema_db(directory, prefixes=()):
    db_path = Path(directory) / 'kb.sqlite3'
    db = sqlite3.connect(db_path)
    db.executescript((ROOT / 'kb' / 'schema.sql').read_text())
    db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('D1','test','Sample')")
    db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES('E1','D1','1','file','file:sample')")
    db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('S1','E1','file one')")
    db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('S2','E1','file two')")
    db.commit()
    ontology.create(db)
    db.execute("INSERT INTO kb_domain(domain_id,label,parent_domain_id,subject_id) VALUES('general','General',NULL,NULL)")
    for prefix, iri in prefixes:
        db.execute('INSERT INTO kb_namespace(prefix,iri) VALUES(?,?)', (prefix, iri))
    db.commit()
    db.close()
    return db_path


class SubjectAloneOnItsLine(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / 'alone.ttl'
        self.path.write_text(TURTLE_ALONE)
        self.parsed = rdfimport.Parsed(self.path)

    def facts(self, predicate):
        return {(f['subject'], f['object']) for f in self.parsed.facts.values() if f['predicate'] == predicate}

    def test_subject_line(self):
        self.assertEqual(self.parsed.lines['http://example.org/Part'], 5)
        self.assertEqual(self.parsed.lines['http://example.org/near'], 15)
        self.assertNotIn(1, {f['line'] for f in self.parsed.facts.values()})

    def test_each_type_is_a_fact(self):
        types = {o for s, o in self.facts('rdf:type') if s == 'http://example.org/near'}
        self.assertEqual(types, {'owl:ObjectProperty', 'owl:SymmetricProperty', 'owl:TransitiveProperty'})

    def test_builtin_iris_are_compact(self):
        for f in self.parsed.facts.values():
            for text in (f['subject'], f['predicate'], f['object']):
                self.assertFalse(text.startswith('http://www.w3.org/'), text)

    def test_axioms_of_lists_and_groups(self):
        self.assertIn(('http://example.org/near', 'http://example.org/closeTo'), self.facts('owl:equivalentProperty'))
        self.assertEqual({o for s, o in self.facts('owl:unionOf') if s == 'http://example.org/Whole'},
                         {'http://example.org/Part', 'http://example.org/Rest'})
        self.assertIn(('http://example.org/Whole', 'http://example.org/code'), self.facts('owl:hasKey'))
        (chain,) = [o for s, o in self.facts('owl:propertyChainAxiom') if s == 'http://example.org/near']
        self.assertEqual({(f['predicate'], f['object']) for f in self.parsed.facts.values() if f['subject'] == chain},
                         {('rdf:_1', 'http://example.org/partOf'), ('rdf:_2', 'http://example.org/near')})
        members = {o for s, o in self.facts('owl:members')}
        self.assertEqual(members, {'http://example.org/Part', 'http://example.org/Rest'})

    def test_group_without_owner_is_unlocated(self):
        unlocated = [f for f in self.parsed.facts.values() if f['line'] is None]
        self.assertEqual({f['predicate'] for f in unlocated}, {'rdf:type', 'owl:members'})
        self.assertEqual(self.parsed.counts()['unlocated'], len(unlocated))
        data = rdfimport.records(self.parsed, 'S1')
        self.assertIn('alone.ttl', {p['locator'] for p in data['passages']})

    def test_canonical_form_per_language(self):
        forms = rdfimport.records(self.parsed, 'S1')['forms']
        canonical = sorted((f['language'], f['written_form']) for f in forms if f['form_type'] == 'canonical')
        self.assertEqual(canonical, [('de', 'Stueck'), ('en', 'Part'), ('es', 'Pieza')])
        self.assertEqual([f['written_form'] for f in forms if f['form_type'] == 'synonym'], ['Teil'])


TURTLE_LABEL_ONLY = """@prefix ex: <http://example.org/> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .

ex:Part a owl:Class ;
    rdfs:label "Part"@en ;
    rdfs:comment "A piece of a system."@en .

ex:Gasket a owl:Class ;
    rdfs:label "Gasket"@en ;
    rdfs:subClassOf ex:Part .

ex:Shim a owl:Class .
"""


class EntityWithoutDefinition(unittest.TestCase):
    """An entity with a label and no definition keeps its label: the import writes a meaning with the definition ''.
    The fixture database holds no IAO term, so the meaning gets a kb_vocabulary_gap row (kb/marks.py)."""

    def test_meaning_without_definition_with_label_form(self):
        with tempfile.TemporaryDirectory() as d:
            source = Path(d) / 'label.ttl'
            source.write_text(TURTLE_LABEL_ONLY)
            data = rdfimport.records(rdfimport.Parsed(source), 'S1')
            (empty,) = [m for m in data['meanings'] if m['entity_id'] == 'http://example.org/Gasket']
            self.assertEqual(empty['definition'], '')
            self.assertNotIn('definition_status', empty)
            self.assertEqual([(f['written_form'], f['form_type']) for f in data['forms']
                              if f['meaning_id'] == empty['meaning_id']], [('Gasket', 'canonical')])
            (defined,) = [m for m in data['meanings'] if m['entity_id'] == 'http://example.org/Part']
            self.assertEqual(defined['definition'], 'A piece of a system.')
            self.assertNotIn('http://example.org/Shim', {m['entity_id'] for m in data['meanings']})
            db_path = schema_db(d)
            rdfimport.write(db_path, source, 'S1')
            db = sqlite3.connect(db_path)
            self.assertEqual(db.execute("SELECT m.entity_id,m.definition_mark,g.case_id FROM kb_meaning m "
                                        "JOIN kb_vocabulary_gap g ON g.record_table='kb_meaning' "
                                        "AND g.record_id=m.meaning_id WHERE m.definition=''").fetchall(),
                             [('http://example.org/Gasket', None, 'definition_missing')])
            self.assertEqual(db.execute("SELECT kind FROM kb_entity WHERE entity_id='http://example.org/Shim'"
                                        ).fetchone()[0], 'class')
            db.close()


TURTLE_DEFINED = """@prefix ex: <http://example.org/> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .

ex:Part a owl:Class ;
    rdfs:label "Part"@en ;
    rdfs:comment "A piece of a system."@en .
"""

TURTLE_LABEL = """@prefix ex: <http://example.org/> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .

ex:Part a owl:Class ;
    rdfs:label "Part"@en , "Component"@en .
"""


class EmptyAndDefinedMeaningInTwoFiles(unittest.TestCase):
    """One file defines an entity, another file gives only its labels. In both import orders the knowledge base holds
    one current meaning of the entity: the defined meaning, with the labels of both files."""

    def run_order(self, first, second, as_of='2026-12-01'):
        with tempfile.TemporaryDirectory() as d:
            db_path = schema_db(d)
            if as_of:
                (Path(d) / 'checks.json').write_text(json.dumps(dict(as_of=as_of)))
            paths = []
            for name, text in (first, second):
                path = Path(d) / name
                path.write_text(text)
                paths.append(path)
            rdfimport.write(db_path, paths[0], 'S1')
            self.reply = rdfimport.write(db_path, paths[1], 'S2')
            db = sqlite3.connect(db_path)
            ontology.use_as_of(db, rdfimport._as_of(db_path))
            current = db.execute("SELECT definition_mark,definition FROM current_meaning "
                                 "WHERE entity_id='http://example.org/Part'").fetchall()
            forms = db.execute("SELECT label,form_type FROM entity_label WHERE entity_id='http://example.org/Part' "
                               "ORDER BY label").fetchall()
            closed = db.execute("SELECT count(*) FROM kb_meaning WHERE definition='' "
                                "AND valid_until IS NOT NULL").fetchone()[0]
            db.close()
        return current, forms, closed

    def test_defined_then_label(self):
        current, forms, closed = self.run_order(('a.ttl', TURTLE_DEFINED), ('b.ttl', TURTLE_LABEL))
        self.assertEqual(current, [(None, 'A piece of a system.')])
        self.assertEqual(forms, [('Component', 'synonym'), ('Part', 'canonical')])
        self.assertEqual(closed, 0)

    def test_label_then_defined(self):
        current, forms, closed = self.run_order(('b.ttl', TURTLE_LABEL), ('a.ttl', TURTLE_DEFINED))
        self.assertEqual(current, [(None, 'A piece of a system.')])
        self.assertEqual(forms, [('Component', 'synonym'), ('Part', 'canonical')])
        self.assertEqual(closed, 1)

    def test_a_folder_without_a_date_stores_no_end_date_and_names_the_open_record(self):
        current, forms, closed = self.run_order(('b.ttl', TURTLE_LABEL), ('a.ttl', TURTLE_DEFINED), as_of=None)
        self.assertEqual(sorted(text for _, text in current), ['', 'A piece of a system.'])
        self.assertEqual({label for label, _ in forms}, {'Component', 'Part'})
        self.assertEqual((closed, self.reply['as_of'], len(self.reply['left_open']['meanings'])), (0, None, 1))
        self.assertIn('no key as_of', self.reply['left_open']['reason'])


TURTLE_INDIVIDUAL = """@prefix ex: <http://example.org/> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .

ex:Gasket a owl:Class .

ex:g1 a ex:Gasket ;
    rdfs:label "G1"@en ;
    rdfs:comment "Gasket number one."@en .

ex:m1 a ex:Material .

ex:p1 a rdf:Property ;
    rdfs:label "P1"@en .

ex:n1 rdfs:label "N1"@en .
"""


class SubjectWithoutKindType(unittest.TestCase):
    """A subject typed by a class of the file or by an IRI outside the RDF, RDFS, OWL and XSD vocabularies is an
    individual. Another subject keeps its type and label facts and counts() names it."""

    def test_individual_and_subjects_without_kind(self):
        with tempfile.TemporaryDirectory() as d:
            source = Path(d) / 'ind.ttl'
            source.write_text(TURTLE_INDIVIDUAL)
            parsed = rdfimport.Parsed(source)
            self.assertEqual(parsed.entities['http://example.org/g1'], 'individual')
            self.assertEqual(parsed.entities['http://example.org/m1'], 'individual')
            self.assertEqual(parsed.entities['http://example.org/p1'], 'rdf_property')
            self.assertEqual(parsed.counts()['subjects_without_kind'], ['http://example.org/n1'])
            triples = {(f['subject'], f['predicate'], f['object']) for f in parsed.facts.values()}
            self.assertIn(('http://example.org/g1', 'rdf:type', 'http://example.org/Gasket'), triples)
            self.assertIn(('http://example.org/p1', 'rdf:type', 'rdf:Property'), triples)
            self.assertIn(('http://example.org/n1', 'rdfs:label', 'N1'), triples)
            data = rdfimport.records(parsed, 'S1')
            (meaning,) = [m for m in data['meanings'] if m['entity_id'] == 'http://example.org/g1']
            self.assertEqual(meaning['definition'], 'Gasket number one.')
            self.assertEqual([f['written_form'] for f in data['forms'] if f['meaning_id'] == meaning['meaning_id']],
                             ['G1'])
            db_path = schema_db(d)
            rdfimport.write(db_path, source, 'S1')
            db = sqlite3.connect(db_path)
            ontology.use_as_of(db, rdfimport._as_of(db_path))
            self.assertEqual(db.execute("SELECT kind FROM kb_entity WHERE entity_id='http://example.org/g1'"
                                        ).fetchone()[0], 'individual')
            self.assertEqual(sorted({r[0] for r in db.execute('SELECT term FROM fact_unknown_term')}),
                             ['http://example.org/Material', 'http://example.org/n1'])
            db.close()


class SubjectWithEmptyPrefix(unittest.TestCase):
    def test_subject_line(self):
        p = rdfimport.Parsed(ROOT / 'tests' / 'fixtures' / 'empty_prefix.ttl')
        self.assertEqual(p.lines['http://example.org/empty#Thing'], 5)
        self.assertEqual(p.lines['http://example.org/empty#Part'], 8)


class RdfIdWithoutBase(unittest.TestCase):
    def test_line_and_iri(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'x.owl'
            path.write_text(XML_NO_BASE)
            p = rdfimport.Parsed(path, base='urn:engineering-skills:source:X-1')
        base = 'urn:engineering-skills:source:X-1#'
        self.assertEqual(p.lines[base + 'latitude'], 4)
        self.assertEqual(p.lines[base + 'Place'], 5)
        self.assertEqual(sorted(p.entities), [base + 'Place', base + 'latitude'])
        self.assertEqual({f['line'] for f in p.facts.values()}, {4, 5})
        self.assertEqual(p.counts()['unlocated'], 0)


class SourceBase(unittest.TestCase):
    """write gives a relative IRI the url of the source entry or a URN with its ID, and keeps stored identifiers."""

    TTL = '@prefix : <#> .\n@prefix owl: <http://www.w3.org/2002/07/owl#> .\n:Place a owl:Class .\n:latitude a owl:DatatypeProperty .\n'

    def entities(self, db_path):
        with contextlib.closing(sqlite3.connect(db_path)) as db:
            return {row[0] for row in db.execute("SELECT entity_id FROM kb_entity WHERE entity_id LIKE '%#%'")}

    def test_url_urn_and_stored_identifiers(self):
        url = 'https://example.org/geo'
        for name, text in (('x.owl', XML_NO_BASE), ('x.ttl', self.TTL)):
            for options, base in (({}, 'urn:engineering-skills:source:S1'), ({'url': url}, url),
                                  ({'base': 'file:///' + name}, 'file:///' + name)):
                with self.subTest(name=name, base=base), tempfile.TemporaryDirectory() as d:
                    path, db_path = Path(d) / name, schema_db(d)
                    path.write_text(text)
                    rdfimport.write(db_path, path, 'S1', **options)
                    expected = {base + '#Place', base + '#latitude'}
                    self.assertEqual(self.entities(db_path), expected)
                    # A repeated import of this source, also with the url, makes no second entity.
                    rdfimport.write(db_path, path, 'S1', url=url)
                    self.assertEqual(self.entities(db_path), expected)
                    # Another source with an equal file name shares no identifier with it.
                    rdfimport.write(db_path, path, 'S2')
                    self.assertEqual(self.entities(db_path) - expected, {f'urn:engineering-skills:source:S2#{name}'
                                                                         for name in ('Place', 'latitude')})


class WriteTwoFiles(unittest.TestCase):
    def test_shared_definition_and_prefixes(self):
        with tempfile.TemporaryDirectory() as d:
            db_path = schema_db(d, [('ex', 'http://example.org/')])
            first, second = Path(d) / 'one.ttl', Path(d) / 'two.ttl'
            first.write_text(TURTLE)
            second.write_text('\n\n' + TURTLE)
            rdfimport.write(db_path, first, 'S1')
            result = rdfimport.write(db_path, second, 'S2')
            self.assertNotIn('kb_meaning', result['inserted'])
            db = sqlite3.connect(db_path)
            # The second file adds no fact. Each new passage is a further support of a stored fact.
            self.assertNotIn('kb_fact', result['inserted'])
            self.assertEqual(db.execute("SELECT count(*),sum(passage_id IN (SELECT passage_id FROM src_fact_passage)) "
                                        "FROM src_source_passage WHERE section_id='S2'").fetchone(),
                             (result['inserted']['src_source_passage'],) * 2)
            self.assertEqual(db.execute("SELECT iri FROM kb_entity WHERE entity_id='ex:partOf'").fetchone()[0],
                             'http://example.org/partOf')
            self.assertEqual(db.execute("SELECT count(*) FROM kb_fact WHERE subject LIKE 'http%' OR object LIKE 'http%'"
                                        ).fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM kb_fact WHERE predicate='rdf:type' "
                                        "AND object='owl:Restriction'").fetchone()[0], 2)
            db.close()


if __name__ == '__main__':
    unittest.main()
