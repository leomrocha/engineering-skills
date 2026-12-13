"""Match RDF/XML source locators to scoped base resolution."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from rdflib import URIRef

from test_ontology import ontology  # bootstrap the project imports
import rdfimport


class SWRLBaseTests(TestCase):
    def test_nested_xml_base_resolves_relative_ids_under_the_document_base(self):
        content = """<rdf:RDF xml:base="parent/" xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
          xmlns:ex="https://names.example/vocab#">
          <rdf:Description xml:base="child/" rdf:about="outer">
            <ex:links><rdf:Description xml:base="../other" rdf:ID="inside">
              <ex:flag rdf:resource="item" />
            </rdf:Description></ex:links>
          </rdf:Description>
          <rdf:Description rdf:about="sibling"><ex:flag rdf:resource="#other"/></rdf:Description>
        </rdf:RDF>
        """
        with TemporaryDirectory() as work:
            file = Path(work) / 'source.owl'
            file.write_text(content)
            base = 'https://publisher.example/version/source.owl'
            local = rdfimport.xml_lines(file, base)
            expected = (
                'https://publisher.example/version/parent/child/outer',
                'https://publisher.example/version/parent/other#inside',
                'https://publisher.example/version/parent/sibling',
            )
            self.assertEqual(set(local), set(expected))
            graph, _ = rdfimport.read_graph(file, base)
            self.assertTrue(all(URIRef(name) in set(graph.subjects()) for name in expected))
            with mock.patch.object(rdfimport, 'etree', None):
                self.assertEqual(rdfimport.xml_lines(file, base), local)
            for wrong in ('file:///source.owl', 'https://cache.example/source.owl',
                          'https://mirror.example/redirect/source.owl'):
                self.assertFalse(set(expected) & rdfimport.xml_lines(file, wrong).keys())


class IndependentStageTests(TestCase):
    def test_stage_unit_rolls_back_and_changes_no_existing_graph(self):
        from contextlib import closing
        from hashlib import sha256
        from pathlib import Path
        import sys

        from test_ontology import AS_OF, new_db, ontology
        from test_scoped_union import PROJECTION, assertions, passage, seed
        from scoped_union import SCOPES
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools/kb-identity'))
        from stage_scoped_union import stage

        with closing(new_db()) as db:
            with db:
                for scope in SCOPES:
                    seed(db, scope)
            ontology.load(db, {'facts': assertions(PROJECTION, passage(SCOPES[0]))})
            before = ontology.export_turtle(db, include_derived=True)
            count = db.execute('SELECT count(*) FROM kb_fact').fetchone()[0]
            proof_pins = [{'occurrence_id': scope.scope_id, 'raw_sha256': scope.pin.sha256,
                           'projections': PROJECTION} for scope in SCOPES]
            db.execute('BEGIN IMMEDIATE')
            result = stage(db, proof_pins, AS_OF)
            self.assertEqual(len(result['added']), 20)
            self.assertFalse(result['global_merge_complete'])
            self.assertEqual(result['public_turtle_sha256'], sha256(before.encode()).hexdigest())
            db.rollback()
            self.assertEqual(db.execute('SELECT count(*) FROM kb_fact').fetchone()[0], count)
            self.assertEqual(ontology.export_turtle(db, include_derived=True), before)
