"""The exporter preserves one canonical spelling per entity and language across rekeys."""
from contextlib import closing
from unittest import TestCase

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import SKOS

from test_ontology import new_db
import ontology


class StablePreferredLabels(TestCase):
    def test_rekey_preserves_spelling_and_language_without_merging_homonyms(self):
        source = URIRef('https://example.org/source')
        homonym = URIRef('https://example.org/homonym')
        before = ('legacy-1', 'legacy-2', 'legacy-3')
        after = ('version-z', 'version-a', 'version-m')

        def export(keys):
            first, second, other = keys
            with closing(new_db()) as db:
                ontology.load(db, {
                    'domains': [{'domain_id': 'd', 'label': 'Domain'}],
                    'entities': [{'entity_id': name, 'iri': str(iri), 'kind': 'class'}
                                 for name, iri in (('e1', source), ('e2', homonym))],
                    'meanings': [{'meaning_id': key, 'entity_id': owner, 'domain_id': 'd',
                                  'authority': 'domain_passage', 'definition': 'Definition',
                                  'passage_id': 'psg:TEST-OD101-S3'}
                                 for key, owner in ((first, 'e1'), (second, 'e1'), (other, 'e2'))],
                    'forms': [{'meaning_id': key, 'written_form': text, 'language': lang, 'form_type': kind}
                              for key, text, lang, kind in (
                                  (first, 'has realization', 'en', 'canonical'),
                                  (second, 'realized in', 'en', 'canonical'),
                                  (second, 'has realization', 'en', 'synonym'),
                                  (first, 'réalisation', 'fr', 'canonical'),
                                  (other, 'has realization', 'en', 'canonical'),
                                  (other, 'aardvark', 'en', 'synonym'))],
                })
                return Graph().parse(data=ontology.export_turtle(db), format='turtle')

        for keys in (before, after):
            graph = export(keys)
            self.assertEqual(set(graph.objects(source, SKOS.prefLabel)), {
                Literal('has realization', lang='en'), Literal('réalisation', lang='fr')})
            self.assertEqual(set(graph.objects(source, SKOS.altLabel)), {Literal('realized in', lang='en')})
            self.assertEqual(set(graph.objects(homonym, SKOS.prefLabel)), {Literal('has realization', lang='en')})
            self.assertNotIn((source, SKOS.altLabel, Literal('aardvark', lang='en')), graph)
