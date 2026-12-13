"""Historical endpoints and retained groups preserve distinct evidence states."""
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools' / 'kb-identity'))
from historical_sources import history
from retained_review import summarize


class HistoricalIdentity(TestCase):
    def test_missing_byte_pin_keeps_reported_proof_and_current_activity_separate(self):
        cause = 'source-register-extraction-digest-mismatch'
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript("""
              CREATE TABLE kb_fact(fact_id,origin,valid_from,valid_until,passage_id);
              INSERT INTO kb_fact VALUES('root','asserted',NULL,NULL,'passage');
              CREATE TABLE passage_citation(passage_id,document_id,edition_id,revision,passage_locator);
              INSERT INTO passage_citation VALUES('passage','doc','ed','v1','line 2');
              CREATE TABLE src_extraction_record(edition_id,tool,arguments,text_sha256,verified_on);
              INSERT INTO src_extraction_record VALUES('ed','import','RDF','stored-digest','2026-01-01');
              CREATE TABLE kb_fact_premise(fact_id,premise_fact_id);
              INSERT INTO kb_fact_premise VALUES('a','root'),('b','a'),('a','b');
            """)
            edge = dict(source_table='kb_fact', source_key=['root'], target_table='src_source_passage',
                        technical_target_resolves=True, source_record_version='version-root',
                        target_version='version-passage')
            result = history(db, {'root': cause}, [edge], '2026-12-01')[cause]
            self.assertEqual(result['stored_transitive_dependents'], ['a', 'b'])
            self.assertEqual(result['qualified_active_evidence'], 0)
            row, = result['technical_links']
            self.assertTrue(row['assertion_current_at_recorded_date'])
            self.assertEqual(row['passage_record_version'], 'version-passage')
            self.assertEqual(row['recorded_extractions'][0]['recorded_sha256'], 'stored-digest')
            with self.assertRaisesRegex(ValueError, 'exactly one'):
                history(db, {'root': cause}, [dict(edge, technical_target_resolves=False)], '2026-12-01')

    def test_identical_values_group_but_different_values_keep_separate_dispositions(self):
        inventory = {'input_groups': {key: {'differences': {'fact': [1, 1]}} for key in ('D1', 'D2')}}
        first = dict(canonical_target='ontology', table='fact', stable_key_digest_96bit='key',
                     shared_value_digest_96bit='one', groups='D1,D2', status='new',
                     disposition='review-candidate-addition-and-dependencies')
        second = dict(first, shared_value_digest_96bit='two', groups='D1', status='changed',
                      disposition='hold-same-key-variant')
        summary = summarize([first, second], inventory)
        self.assertEqual(summary['distinct_reported_key_values'], 2)
        self.assertEqual(summary['additional_group_memberships_for_identical_values'], 1)
        self.assertEqual(summary['admitted_new_records'], 0)
        with self.assertRaisesRegex(ValueError, 'duplicate typed'):
            summarize([first, first], inventory)
