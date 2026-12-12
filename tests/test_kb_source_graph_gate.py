from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools/kb-identity'))

from graph_gate import asserted_contexts, classify_nodes, roots_reaching_cycle  # noqa: E402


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


if __name__ == '__main__':
    unittest.main()
