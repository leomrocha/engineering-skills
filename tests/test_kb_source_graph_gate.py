import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools/kb-identity'))
sys.path.insert(0, str(ROOT / 'kb'))

from graph_gate import (asserted_contexts, classify_nodes, qualify_asserted, qualify_derived,
                        roots_reaching_cycle)  # noqa: E402
from rdfimport import Parsed, locator  # noqa: E402


class SourceGraphGateTests(unittest.TestCase):
    def test_cycle_and_every_dependent_root_are_distinguished_from_finite_proofs(self):
        facts = {'leaf', 'finite', 'loop', 'mutual-a', 'mutual-b', 'reaches-loop'}
        premises = {'finite': ['leaf', 'leaf'], 'loop': ['loop', 'leaf'],
                    'mutual-a': ['mutual-b'], 'mutual-b': ['mutual-a'],
                    'reaches-loop': ['loop']}
        self.assertEqual(roots_reaching_cycle(facts, premises),
                         {'loop', 'mutual-a', 'mutual-b', 'reaches-loop'})
        with self.assertRaisesRegex(ValueError, 'unknown premise'):
            roots_reaching_cycle(facts, {'finite': ['unknown']})
        with self.assertRaisesRegex(ValueError, 'unknown conclusion'):
            roots_reaching_cycle(facts, {'unknown': ['leaf']})

    def test_scope_candidate_requires_unique_pinned_term_bearing_premise(self):
        facts = {
            'source-a': (('expr',), 'asserted', 'p-a'),
            'source-b': (('expr',), 'asserted', 'p-b'),
            'source-c': (('single',), 'asserted', 'p-b'),
            'source-d': (('unpinned',), 'asserted', 'p-d'),
            'source-e': (('unbound',), 'asserted', None),
            'short': (('single',), 'derived', None),
            'multi': (('expr',), 'derived', None),
            'bad-pin': (('unpinned',), 'derived', None),
            'both': (('expr',), 'derived', None),
            'cyclic-evidence': (('single',), 'derived', None),
            'cyclic-no-leaf': (('expr',), 'derived', None),
            'untraced': (('unbound',), 'derived', None),
        }
        premises = {'short': ('source-c',), 'multi': ('source-a',),
                    'bad-pin': ('source-d',), 'both': ('source-a', 'source-b'),
                    'cyclic-evidence': ('cyclic-evidence', 'source-c'),
                    'cyclic-no-leaf': ('cyclic-no-leaf', 'source-c')}
        passages = {'p-a': ('doc-a', 'ed-a'), 'p-b': ('doc-b', 'ed-b'), 'p-d': ('doc-d', 'ed-d')}
        pins = {'ed-a': {'sha-a'}, 'ed-b': {'sha-b'}, 'ed-d': {'sha-d1', 'sha-d2'}}
        self.assertEqual(asserted_contexts('single', 'cyclic-evidence', facts, premises, passages),
                         {('doc-b', 'ed-b')})
        got = classify_nodes(facts, premises, passages, pins)
        self.assertEqual(got['structural_positions'], {
            'asserted-with-edition': 4, 'asserted-missing-edition': 1,
            'candidate-pinned-premise': 1, 'multiple-direct-editions': 1,
            'missing-or-ambiguous-rdf-digest': 1, 'multiple-premise-editions': 1,
            'cycle-despite-pinned-premise': 1, 'no-term-bearing-asserted-leaf': 2,
        })
        self.assertEqual(got['unscoped_structural_facts_reaching_cycle'], 1)
        self.assertEqual(got['held_legacy_fact_ids']['cycle-despite-pinned-premise'], ['cyclic-evidence'])

    def test_sharing_premises_in_a_dag_does_not_make_a_cycle(self):
        premises = {'root': ['left', 'right'], 'left': ['leaf'], 'right': ['leaf']}
        self.assertEqual(roots_reaching_cycle({'root', 'left', 'right', 'leaf'}, premises), set())


class VerifiedSourceBindingTests(unittest.TestCase):
    def fixture(self, duplicate=False, ownerless=False, integer_lexical=None, same_owner=False):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        checkout = Path(temporary.name).resolve()
        base = checkout / 'kb/ontology-engineering'
        base.mkdir(parents=True)
        owners = ['one', 'one' if same_owner else 'two'] if duplicate else ['one']
        text = """<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
  xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#" xmlns:owl="http://www.w3.org/2002/07/owl#">
""" + '\n'.join(f"""<rdf:Description rdf:about="urn:fixture:{owner}">
  <rdfs:domain><owl:Restriction>
    <owl:onProperty rdf:resource="urn:fixture:p"/>
    <owl:someValuesFrom rdf:resource="urn:fixture:class"/>
  </owl:Restriction></rdfs:domain>
</rdf:Description>""" for owner in owners) + '\n</rdf:RDF>\n'
        if integer_lexical is not None:
            text = text.replace(
                '<owl:someValuesFrom rdf:resource="urn:fixture:class"/>',
                f'<owl:hasValue rdf:datatype="http://www.w3.org/2001/XMLSchema#integer">{integer_lexical}</owl:hasValue>',
            )
        if ownerless:
            text = text.replace('<rdf:Description rdf:about="urn:fixture:one">\n  <rdfs:domain>', '')
            text = text.replace('</rdfs:domain>\n</rdf:Description>', '')
        path = base / 'pin.owl'
        data = text.encode()
        path.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        (base / 'sources.jsonl').write_text(json.dumps({'id': 'case', 'path': 'pin.owl', 'sha256': digest}))
        parsed = Parsed(path)
        triple, record = next((key, record) for key, record in parsed.facts.items()
                              if ((key[1] == 'owl:onProperty' and key[0].startswith('expr-')) if ownerless
                                  else key[:2] == ('urn:fixture:one', 'rdfs:domain')))
        self.assertTrue(triple[0 if ownerless else 2].startswith('expr-'))
        return checkout, path, triple, digest, locator('pin.owl', record['line'])

    def bind(self, item, locator=None):
        checkout, _, triple, digest, line = item
        facts = {'asserted': ((next(term for term in triple[:3] if term.startswith('expr-')),), 'asserted', 'passage')}
        return qualify_asserted(checkout, 'ontology-engineering', facts, {'asserted': triple},
                                {'passage': ('doc:case', 'ed:case')}, {'passage': locator or line},
                                {'ed:case': {digest}}, {})

    def test_exact_verified_bytes_graph_term_and_locator_bind_acyclic_derived_position(self):
        item = self.fixture()
        bound, held = self.bind(item)
        self.assertEqual(held, {})
        result = bound['asserted', 'object']
        self.assertEqual(result['source']['sha256'], item[3])
        self.assertEqual(result['legacy_term'], item[2][2])
        self.assertEqual(result['source_locator'], item[4])
        self.assertEqual(self.bind(item)[0], bound)
        facts = {'asserted': ((item[2][2],), 'asserted', 'passage'),
                 'derived': ((item[2][2],), 'derived', None),
                 'cyclic': ((item[2][2],), 'derived', None)}
        qualify_derived(facts, dict.fromkeys(facts, item[2]),
                        {'derived': {'asserted'}, 'cyclic': {'asserted', 'cyclic'}}, bound, held)
        self.assertEqual(bound['derived', 'object']['occurrence_id'], result['occurrence_id'])
        self.assertEqual(bound['derived', 'object']['premise_passages'],
                         [{'passage_id': 'passage', 'locator': item[4]}])
        self.assertEqual(held['cyclic', 'object'], 'reachable-premise-cycle')

    def test_existing_file_level_locator_survives_without_inventing_a_line(self):
        item = self.fixture(ownerless=True)
        bound, held = self.bind(item)
        self.assertEqual(held, {})
        self.assertEqual(bound['asserted', 'subject']['source_locator'], 'pin.owl')
        self.assertEqual(self.bind(item, 'pin.owl:1')[1]['asserted', 'subject'],
                         'exact-source-locator-not-reproduced')
        checkout, path, triple, digest, at = item
        lexical = triple[:3] + ('literal', None, None)
        self.assertEqual(self.bind((checkout, path, lexical, digest, at))[1]['asserted', 'subject'],
                         'typed-triple-not-reproduced')

    def test_xml_replay_checks_raw_typed_lexical_form_not_literal_value(self):
        changed = self.fixture(integer_lexical='01')
        stored = Parsed(changed[1])
        typed = next(key for key in stored.facts if key[1] == 'owl:hasValue')
        self.assertEqual(typed[2:], ('1', 'literal', 'xsd:integer', None))
        # The owning fact matches the legacy normalizing importer too, but the blank
        # expression itself changes when the raw typed lexical value is preserved.
        self.assertEqual(self.bind(changed)[1]['asserted', 'object'], 'typed-lexical-form-not-confirmed')
        checkout, source, _, digest, _ = changed
        line = locator(source.name, stored.facts[typed]['line'])
        self.assertEqual(self.bind((checkout, source, typed, digest, line))[1]['asserted', 'subject'],
                         'typed-lexical-form-not-confirmed')
        unchanged = self.fixture(integer_lexical='1')
        self.assertEqual(self.bind(unchanged)[1], {})

    def test_turtle_bare_numeric_token_is_not_a_verified_lexical_form(self):
        checkout, old_path, _, _, _ = self.fixture()
        path = old_path.with_suffix('.ttl')
        data = b"""@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
<urn:fixture:one> rdfs:domain [
  a owl:Restriction ;
  owl:onProperty <urn:fixture:p> ;
  owl:hasValue 01
] .
"""
        path.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        (path.parent / 'sources.jsonl').write_text(json.dumps({'id': 'case', 'path': 'pin.ttl', 'sha256': digest}))
        parsed = Parsed(path)
        triple, fact = next((key, fact) for key, fact in parsed.facts.items()
                            if key[:2] == ('urn:fixture:one', 'rdfs:domain'))
        self.assertEqual(self.bind((checkout, path, triple, digest, locator(path.name, fact['line'])))[1]
                         ['asserted', 'object'], 'typed-lexical-form-not-confirmed')

    def test_named_source_edges_distinguish_duplicate_structural_tokens(self):
        fixture = self.fixture(duplicate=True)
        checkout, source, first, digest, first_at = fixture
        parsed = Parsed(source)
        second, record = next((key, fact) for key, fact in parsed.facts.items()
                              if key[:2] == ('urn:fixture:two', 'rdfs:domain'))
        self.assertEqual(first[2], second[2])
        a, a_held = self.bind(fixture)
        b, b_held = self.bind((checkout, source, second, digest, locator(source.name, record['line'])))
        self.assertEqual((a_held, b_held), ({}, {}))
        self.assertNotEqual(a['asserted', 'object']['occurrence_id'], b['asserted', 'object']['occurrence_id'])
        self.assertNotEqual(a['asserted', 'object']['occurrence_anchor_sha256'],
                            b['asserted', 'object']['occurrence_anchor_sha256'])
        self.assertEqual(self.bind(fixture)[0], a)
        self.assertEqual(self.bind(fixture, first_at + '0')[1],
                         {('asserted', 'object'): 'multiple-source-occurrences'})

    def test_duplicate_raw_blank_nodes_with_one_named_edge_still_hold(self):
        bound, held = self.bind(self.fixture(duplicate=True, same_owner=True))
        self.assertEqual((bound, held), ({}, {('asserted', 'object'): 'multiple-source-occurrences'}))

    def test_duplicate_anchors_require_independent_lexical_confirmation(self):
        bound, held = self.bind(self.fixture(duplicate=True, integer_lexical='01'))
        self.assertEqual((bound, held), ({}, {('asserted', 'object'): 'typed-lexical-form-not-confirmed'}))

    def test_mismatched_locator_or_source_bytes_do_not_bind(self):
        item = self.fixture()
        self.assertEqual(self.bind(item, 'pin.owl:999')[1]['asserted', 'object'],
                         'exact-source-locator-not-reproduced')
        item[1].write_bytes(item[1].read_bytes() + b' ')
        self.assertEqual(self.bind(item)[1]['asserted', 'object'], 'source-byte-digest-mismatch')


if __name__ == '__main__':
    unittest.main()
