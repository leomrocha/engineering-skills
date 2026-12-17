"""In-memory regressions for correcting an asserted literal without replacing its identity or citation."""
import json
import sqlite3
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'kb'))

import ontology  # noqa: E402
import reasoning  # noqa: E402
import search_index  # noqa: E402


class FactCorrectionTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:', factory=ontology.OntologyConnection)
        self.addCleanup(self.db.close)
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.executescript((ROOT / 'kb' / 'schema.sql').read_text(encoding='utf-8'))
        ontology.create(self.db, sources={})
        self.db.write_mode = 'load'
        ontology.use_as_of(self.db, '2026-12-17')
        self.db.execute('INSERT INTO source_document(document_id,issuer,title) VALUES(?,?,?)',
                        ('fixture-source', 'Fixture publisher', 'Fixture source'))
        self.db.execute('INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) '
                        'VALUES(?,?,?,?,?)', ('fixture-edition', 'fixture-source', 'A', 'fixture', ''))
        for section_id, locator in (('fixture-section', 'Fixture section 1'),
                                    ('control-section', 'Fixture section 2')):
            self.db.execute('INSERT INTO document_section(section_id,edition_id,locator) VALUES(?,?,?)',
                            (section_id, 'fixture-edition', locator))
        self.target_passage = 'psg:fixture-source:reported-claim'
        self.control_passage = 'psg:fixture-source:independent-control'
        self.before = 'The second class derives from the first class.'
        self.after = 'The third class derives from the first class.'
        self.control_text = 'The fixture control remains independently asserted.'
        self.target_triple = ('fixture:joint-pattern', 'fixture:derived-from', self.before)
        self.control_triple = ('fixture:independent-control', 'fixture:label', self.control_text)
        self.target_id = reasoning.fact_id(*self.target_triple, 'literal', 'xsd:string', 'en')
        self.control_id = reasoning.fact_id(*self.control_triple, 'literal', 'xsd:string', 'en')
        ontology.load(self.db, {
            'passages': [
                {'passage_id': self.target_passage, 'section_id': 'fixture-section', 'ordinal': 1,
                 'locator': 'Fixture paragraph 1', 'summary': 'The fixture source states a class lineage.'},
                {'passage_id': self.control_passage, 'section_id': 'control-section', 'ordinal': 1,
                 'locator': 'Fixture paragraph 2', 'summary': 'Independent fixture statement.'},
            ],
            'facts': [
                {'triple': list(self.target_triple), 'object_kind': 'literal', 'datatype': 'xsd:string',
                 'language': 'en', 'passage_id': self.target_passage,
                 'annotations': {'confidence': 'reviewed', 'fixture': 'target'}},
                {'triple': list(self.control_triple), 'object_kind': 'literal', 'datatype': 'xsd:string',
                 'language': 'en', 'passage_id': self.control_passage,
                 'annotations': {'fixture': 'control'}},
            ],
        }, sources={})
        self.correction = {'fact_id': self.target_id, 'before': self.before, 'after': self.after,
                           'passage_id': self.target_passage, 'reason': 'Fixture transcription correction',
                           'source_evidence': 'Fixture review page 4'}

    def row(self, fact_id):
        columns = [column[1] for column in self.db.execute('PRAGMA table_info(kb_fact)')]
        result = self.db.execute('SELECT * FROM kb_fact WHERE fact_id=?', (fact_id,)).fetchone()
        return None if result is None else dict(zip(columns, result))

    def search_ids(self, index, term):
        return {ident for ident, in index.execute(
            'SELECT m.ident FROM search_fts f JOIN search_meta m ON m.rowid=f.rowid '
            'WHERE search_fts MATCH ? AND m.kind=?', (term, 'fact'))}

    def assert_rejected_without_writes(self, correction):
        before = ontology.table_digests(self.db)
        with self.assertRaises(ValueError):
            self.run_correction(correction)
        self.assertEqual(ontology.table_digests(self.db), before)
        self.assertEqual(self.db.execute('PRAGMA foreign_key_check').fetchall(), [])

    def run_correction(self, correction):
        parser, _ = ontology.command_parser()
        args = parser.parse_args(['--db', ':memory:', 'correct-literal', 'fixture-correction.json'])
        return ontology._run(args, self.db, correction, '2026-12-17', True, None)

    def test_corrected_literal_preserves_fact_identity_citation_and_independent_rows(self):
        self.assertEqual(self.db.execute('PRAGMA database_list').fetchone()[2], '')
        original = self.row(self.target_id)
        control = self.row(self.control_id)
        original_digests = ontology.table_digests(self.db)

        result = self.run_correction(dict(self.correction))

        self.assertEqual(result['status'], 'corrected')
        corrected = self.row(self.target_id)
        self.assertEqual(corrected['fact_id'], self.target_id)
        self.assertEqual(corrected['object'], self.after)
        for key in ('subject', 'predicate', 'object_kind', 'datatype', 'language', 'origin', 'passage_id',
                    'run_id', 'valid_from', 'valid_until', 'annotations'):
            self.assertEqual(corrected[key], original[key], key)
        self.assertEqual(corrected['passage_id'], self.target_passage)
        self.assertEqual(self.row(self.control_id), control)
        self.assertEqual(self.db.execute('SELECT count(*) FROM kb_fact').fetchone()[0], 2)
        self.assertEqual(self.db.execute('PRAGMA foreign_key_check').fetchall(), [])
        history = self.db.execute('SELECT table_name,record,reason FROM hist_record_withdrawal').fetchall()
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0][0], 'kb_fact_correction')
        self.assertEqual(history[0][2], self.correction['reason'])
        receipt = json.loads(history[0][1])
        self.assertEqual(receipt['fact_before']['fact_id'], self.target_id)
        self.assertEqual(receipt['fact_before']['object'], self.before)
        self.assertEqual(receipt['fact_before']['passage_id'], self.target_passage)
        self.assertEqual(receipt['correction'], self.correction)
        updated_digests = ontology.table_digests(self.db)
        changed_tables = {table for table in set(original_digests) | set(updated_digests)
                          if original_digests.get(table) != updated_digests.get(table)}
        self.assertEqual(changed_tables, {'kb_fact', 'hist_record_withdrawal'})

    def test_stale_conflicting_missing_and_wrong_citation_refusals_leave_rows_unchanged(self):
        stale = dict(self.correction, before='A stale prior literal.')
        self.assert_rejected_without_writes(stale)

        missing_citation = dict(self.correction)
        missing_citation.pop('passage_id')
        self.assert_rejected_without_writes(missing_citation)

        wrong_citation = dict(self.correction, passage_id=self.control_passage)
        self.assert_rejected_without_writes(wrong_citation)

        conflict = {'triple': [self.target_triple[0], self.target_triple[1], self.after],
                    'object_kind': 'literal', 'datatype': 'xsd:string', 'language': 'en',
                    'passage_id': self.control_passage}
        ontology.load(self.db, {'facts': [conflict]}, sources={})
        self.assert_rejected_without_writes(self.correction)

    def test_exact_retry_and_normal_load_replays_keep_one_stable_fact(self):
        first = self.run_correction(dict(self.correction))
        self.assertEqual(first['status'], 'corrected')
        corrected_rows = ontology.table_digests(self.db)
        second = self.run_correction(dict(self.correction))
        self.assertEqual(second['status'], 'already_corrected')
        self.assertEqual(ontology.table_digests(self.db), corrected_rows)

        corrected = {'triple': [self.target_triple[0], self.target_triple[1], self.after],
                     'object_kind': 'literal', 'datatype': 'xsd:string', 'language': 'en',
                     'passage_id': self.target_passage,
                     'annotations': {'confidence': 'reviewed', 'fixture': 'target'}}
        replay = ontology.load(self.db, {'facts': [corrected]}, sources={})
        self.assertEqual(replay['inserted'], {})
        self.assertEqual(self.db.execute('SELECT count(*) FROM kb_fact').fetchone()[0], 2)
        self.assertEqual(self.row(self.target_id)['object'], self.after)
        self.assertEqual(self.row(self.target_id)['passage_id'], self.target_passage)

        stale_replay = {'triple': list(self.target_triple), 'object_kind': 'literal',
                        'datatype': 'xsd:string', 'language': 'en', 'passage_id': self.target_passage}
        with self.assertRaises(ValueError):
            ontology.load(self.db, {'facts': [stale_replay]}, sources={})
        self.assertEqual(self.db.execute('SELECT count(*) FROM kb_fact').fetchone()[0], 2)
        self.assertEqual(self.row(self.target_id)['object'], self.after)
        self.assertEqual(self.db.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_multi_step_correction_rejects_all_historical_values(self):
        value_c = 'The fourth class derives from the first class.'
        second_correction = dict(self.correction, before=self.after, after=value_c,
                                 reason='Second fixture transcription correction',
                                 source_evidence='Fixture review page 5')

        first = self.run_correction(dict(self.correction))
        self.assertEqual(first['status'], 'corrected')
        second = self.run_correction(second_correction)
        self.assertEqual(second['status'], 'corrected')
        self.assertEqual(self.row(self.target_id)['object'], value_c)
        self.assertEqual(self.row(self.target_id)['passage_id'], self.target_passage)
        self.assertEqual(self.db.execute('SELECT count(*) FROM kb_fact').fetchone()[0], 2)
        self.assertEqual(self.db.execute('SELECT count(*) FROM hist_record_withdrawal '
                                          "WHERE table_name='kb_fact_correction'").fetchone()[0], 2)
        self.assertEqual(self.db.execute('PRAGMA foreign_key_check').fetchall(), [])

        # A and B remain recognized as historical triples; neither may be
        # reintroduced through either supported load mode.
        for historical_object in (self.before, self.after):
            historical = {'triple': [self.target_triple[0], self.target_triple[1], historical_object],
                          'object_kind': 'literal', 'datatype': 'xsd:string', 'language': 'en',
                          'passage_id': self.target_passage,
                          'annotations': {'confidence': 'reviewed', 'fixture': 'target'}}
            for mode in ('load', 'update'):
                before = ontology.table_digests(self.db)
                self.db.write_mode = mode
                with self.assertRaises(ValueError):
                    ontology.load(self.db, {'facts': [historical]}, sources={})
                self.assertEqual(ontology.table_digests(self.db), before)
                self.assertEqual(self.row(self.target_id)['object'], value_c)
                self.assertEqual(self.db.execute('SELECT count(*) FROM hist_record_withdrawal '
                                                  "WHERE table_name='kb_fact_correction'").fetchone()[0], 2)
            self.db.write_mode = 'load'

        # Exact C replay through load retains the original identity. The
        # correction retry must also match its complete evidence payload.
        current = {'triple': [self.target_triple[0], self.target_triple[1], value_c],
                   'object_kind': 'literal', 'datatype': 'xsd:string', 'language': 'en',
                   'passage_id': self.target_passage,
                   'annotations': {'confidence': 'reviewed', 'fixture': 'target'}}
        before_replay = ontology.table_digests(self.db)
        replay = ontology.load(self.db, {'facts': [current]}, sources={})
        self.assertEqual(replay['inserted'], {})
        self.assertEqual(ontology.table_digests(self.db), before_replay)
        self.assertEqual(self.row(self.target_id)['object'], value_c)
        self.assertEqual(self.run_correction(dict(second_correction))['status'], 'already_corrected')

        changed_evidence = dict(second_correction, source_evidence='Different fixture review page')
        before_bad_retry = ontology.table_digests(self.db)
        with self.assertRaises(ValueError):
            self.run_correction(changed_evidence)
        self.assertEqual(ontology.table_digests(self.db), before_bad_retry)

        # A distinct fact cannot claim A as its corrected value, even when
        # subject, predicate, datatype, and language match.
        other_before = 'The fifth class derives from the first class.'
        other = {'triple': [self.target_triple[0], self.target_triple[1], other_before],
                 'object_kind': 'literal', 'datatype': 'xsd:string', 'language': 'en',
                 'passage_id': self.target_passage}
        ontology.load(self.db, {'facts': [other]}, sources={})
        other_id = reasoning.fact_id(self.target_triple[0], self.target_triple[1], other_before,
                                      'literal', 'xsd:string', 'en')
        collision = {'fact_id': other_id, 'before': other_before, 'after': self.before,
                     'passage_id': self.target_passage, 'reason': 'Conflicting historical identity',
                     'source_evidence': 'Independent fixture review'}
        before_collision = ontology.table_digests(self.db)
        with self.assertRaises(ValueError):
            self.run_correction(collision)
        self.assertEqual(ontology.table_digests(self.db), before_collision)
        self.assertEqual(self.row(self.target_id)['object'], value_c)
        self.assertEqual(self.row(other_id)['object'], other_before)
        self.assertEqual(self.db.execute('SELECT count(*) FROM hist_record_withdrawal '
                                          "WHERE table_name='kb_fact_correction'").fetchone()[0], 2)
        self.assertEqual(self.db.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_failed_update_after_history_insert_rolls_back_both_rows(self):
        before = ontology.table_digests(self.db)
        self.db.execute("CREATE TRIGGER reject_fact_correction_update BEFORE UPDATE ON kb_fact "
                        "BEGIN SELECT CASE WHEN NOT EXISTS (SELECT 1 FROM hist_record_withdrawal "
                        "WHERE table_name='kb_fact_correction') THEN "
                        "RAISE(ABORT, 'correction history was not inserted first') END; "
                        "SELECT RAISE(ABORT, 'fixture rejects correction update'); END")
        with self.assertRaises((ValueError, sqlite3.Error)) as raised:
            self.run_correction(dict(self.correction))
        self.assertIn('fixture rejects correction update', str(raised.exception))
        self.assertEqual(self.row(self.target_id)['object'], self.before)
        self.assertEqual(self.db.execute('SELECT count(*) FROM hist_record_withdrawal').fetchone()[0], 0)
        self.assertEqual(ontology.table_digests(self.db), before)
        self.assertEqual(self.db.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_in_memory_search_index_refresh_replaces_only_the_corrected_fact(self):
        self.assertEqual(self.db.execute('PRAGMA database_list').fetchone()[2], '')
        index = sqlite3.connect(':memory:')
        self.addCleanup(index.close)
        self.assertEqual(index.execute('PRAGMA database_list').fetchone()[2], '')
        search_index._schema(index)
        initial = search_index._index_rows(index, search_index._documents(self.db))
        self.assertEqual(initial, 4)
        self.assertEqual(self.search_ids(index, 'second'), {self.target_id})
        self.assertEqual(self.search_ids(index, 'independently'), {self.control_id})
        before_digest = ontology.rows_digest(self.db)

        self.run_correction(dict(self.correction))
        after_digest = ontology.rows_digest(self.db)
        self.assertNotEqual(after_digest, before_digest)
        changed = search_index._index_rows(index, search_index._documents(self.db))
        self.assertEqual(changed, 1)
        self.assertEqual(self.search_ids(index, 'second'), set())
        self.assertEqual(self.search_ids(index, 'third'), {self.target_id})
        self.assertEqual(self.search_ids(index, 'independently'), {self.control_id})

        after_retry_digest = ontology.rows_digest(self.db)
        self.assertEqual(self.run_correction(dict(self.correction))['status'],
                         'already_corrected')
        self.assertEqual(ontology.rows_digest(self.db), after_retry_digest)
        self.assertEqual(search_index._index_rows(index, search_index._documents(self.db)), 0)
        self.assertEqual(self.search_ids(index, 'third'), {self.target_id})
        self.assertEqual(self.search_ids(index, 'independently'), {self.control_id})
        self.assertEqual(self.db.execute('PRAGMA foreign_key_check').fetchall(), [])
        self.assertEqual(self.db.execute('PRAGMA database_list').fetchone()[2], '')
        self.assertEqual(index.execute('PRAGMA database_list').fetchone()[2], '')


if __name__ == '__main__':
    unittest.main()
