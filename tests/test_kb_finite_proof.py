"""Targeted controls for finite proof qualification across stored trace cycles."""
from contextlib import closing
from pathlib import Path
import sys
import unittest

from test_ontology import AS_OF, facts, new_db
import ontology
import owl2rl
from test_reidentified_premises import replace_asserted_ids, retro_version

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools' / 'kb-identity'))
from finite_proof import components, frozen_rounds
from premise_gate import KNOWN, dated_upgrades


class FiniteProofTests(unittest.TestCase):
    def test_component_accounts_for_cycle_only_and_outward_support(self):
        self.assertEqual(components({'a': ['b', 'source'], 'b': ['a'],
                                     'c': ['c'], 'outer': ['a']}), [['a', 'b'], ['c']])

    def test_asserted_cycle_has_finite_proof_but_unsupported_loop_does_not(self):
        p = 'rdfs:subClassOf'
        terms = [('ex:a', p, 'ex:b'), ('ex:b', p, 'ex:a'), ('ex:a', p, 'ex:a'),
                 ('ex:x', p, 'ex:y'), ('ex:y', p, 'ex:x'), ('ex:x', p, 'ex:x')]
        with closing(new_db()) as db:
            ontology.load(db, {'facts': facts(*terms)})
            replace_asserted_ids(db)
            values = {key: (*triple,) for key, *triple in db.execute(
                'SELECT fact_id,subject,predicate,object,object_kind,datatype,language FROM kb_fact')}
            by_triple = {triple[:3]: key for key, triple in values.items()}
            keys = [by_triple[triple] for triple in terms]
            rid = 'owl2rl:scm-sco'
            rule = (rid, 1, owl2rl.transitive_sql(p))
            producers = dict.fromkeys(keys[2:], (rid, 1))
            before = db.execute('SELECT * FROM kb_fact ORDER BY fact_id').fetchall()
            witnesses = frozen_rounds(db, keys[:2], values, producers, [rule], lambda *_: True)
            self.assertEqual(witnesses, {keys[2]: (1, tuple(keys[:2]))})
            self.assertEqual(db.execute('SELECT * FROM kb_fact ORDER BY fact_id').fetchall(), before)
            self.assertEqual(frozen_rounds(db, keys[:1], values, producers, [rule], lambda *_: True), {})

    def test_three_ontology_owners_rehearse_nine_versioned_transitions(self):
        count = 0
        for owner in ('engineering', 'ontology-engineering', 'controlled-language'):
            with self.subTest(owner=owner), closing(new_db()) as db:
                retro_version(db)
                schedule = dated_upgrades(db, AS_OF)
                old = db.execute('SELECT rule_id,body_sql FROM kb_inference_rule WHERE version=1').fetchall()
                result = ontology.load_owl2rl(db, valid_from=AS_OF)
                self.assertEqual(len(result['added']), len(schedule))
                self.assertEqual(db.execute('SELECT rule_id,body_sql FROM kb_inference_rule WHERE version=1').fetchall(),
                                 old)
                self.assertEqual(db.execute('SELECT count(*) FROM kb_inference_rule WHERE version=2 AND valid_from=?',
                                            (AS_OF,)).fetchone()[0], 3)
                count += len(schedule)
        self.assertEqual(count, 9)

    def test_plan_matches_loader_at_the_exact_effective_date(self):
        with closing(new_db()) as db:
            retro_version(db)
            plan = dated_upgrades(db, AS_OF)
            self.assertEqual({r['rule_id'] for r in plan}, set(KNOWN))
            self.assertEqual({r['close_recorded_at'] for r in plan}, {AS_OF})
            self.assertEqual({r['new_version'] for r in plan}, {2})
            for row in plan:
                self.assertEqual(db.execute('SELECT version,valid_until FROM kb_inference_rule WHERE rule_id=?',
                                            (row['rule_id'],)).fetchall(), [(1, None)])
            loaded = ontology.load_owl2rl(db, valid_from=AS_OF)
            self.assertEqual(set(loaded['added']), {f'{r["rule_id"]} v{r["new_version"]}' for r in plan})
            for row in plan:
                self.assertEqual(db.execute('SELECT version,valid_until FROM kb_inference_rule WHERE rule_id=? '
                                            'ORDER BY version', (row['rule_id'],)).fetchall(),
                                 [(1, AS_OF), (2, None)])
