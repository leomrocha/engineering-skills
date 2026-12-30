"""Ontology layer, iteration 4: own key of tmp_build_form_decision and the upgrade of a layer with the key form_id; table
tmp_build_decision_review; current views at the as-of date; src_extraction_record.verified_on and span_count; closure sets
decision_without_review and shared_reason; structure set declaration_without_isdefinedby; full defect lists in
a file; counts of definitions, checked and skipped, and status PARTIAL of quote-check and support;
verify-extraction and the two shares per document of coverage; option values from checks.json and the status
NONSTANDARD; command gate with the sections source and derived; structure set entity_with_two_names; seeded
defects of tests/fixtures/ontology_defects.json that gate reports."""
from contextlib import closing
from datetime import date
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
sys.path.insert(0, str(ROOT / 'tests'))

import ontology  # noqa: E402
import passages  # noqa: E402
import paths  # noqa: E402
import reasoning  # noqa: E402
from row_write import TIME_COLUMNS, content_columns  # noqa: E402
import triage  # noqa: E402
from test_ontology import AS_OF, P3, new_db  # noqa: E402
from test_passages import GLOSSARY  # noqa: E402

# Tables of the layer before schema version 5 (kb/ontology.sql at commit 28837a5, with the decision value
# `not_a_term` only).
OLD_TABLES = """
DROP TABLE tmp_build_form_decision;
CREATE TABLE tmp_build_form_decision(
  form_id TEXT PRIMARY KEY REFERENCES kb_lexical_form,
  decision TEXT NOT NULL CHECK(decision IN ('not_a_term')),
  reason TEXT NOT NULL);
CREATE TABLE triage_rule(
  triage_rule_id TEXT PRIMARY KEY,
  test TEXT NOT NULL,
  decision TEXT NOT NULL CHECK(decision IN ('not_a_term')),
  sample_seed TEXT,
  sample_size INTEGER,
  sample_terms INTEGER,
  checked_on TEXT);
INSERT INTO triage_rule VALUES ('tr:label','label of document metadata','not_a_term',NULL,NULL,NULL,NULL);
CREATE TABLE triage_assignment(
  form_id TEXT PRIMARY KEY REFERENCES tmp_build_form_decision,
  triage_rule_id TEXT NOT NULL REFERENCES triage_rule);
PRAGMA user_version=4;
"""
NO_MEANING = ('SELECT count(*) FROM kb_lexical_form f WHERE NOT EXISTS('
              'SELECT 1 FROM kb_meaning_form mf WHERE mf.form_id=f.form_id)')


def meaning(meaning_id, entity_id):
    return dict(meaning_id=meaning_id, entity_id=entity_id, domain_id='general', authority='domain_passage',
                definition='d', passage_id=P3)


def document(db):
    return db.execute('SELECT document_id FROM passage_citation WHERE passage_id=?', (P3,)).fetchone()[0]


def old_layer():
    """A layer with the key form_id: five decisions, one triage assignment, and occurrences of two decided forms."""
    db = new_db()
    ontology.load(db, dict(
        entities=[dict(entity_id='ex:Parameter', kind='class')], meanings=[meaning('mP', 'ex:Parameter')],
        forms=[dict(meaning_id='mP', written_form='parameter declaration', language='en', form_type='canonical')],
        occurrences=[dict(passage_id=P3, written_form='xsd:strings', language='zxx', start_offset=1, end_offset=12,
                          method='pattern'),
                     dict(passage_id=P3, written_form='parameter declaration', language='en', start_offset=20,
                          end_offset=41, method='pattern', meaning_id='mP')],
        candidates=[dict(document_id=document(db), term='test suite', language='en', count=4),
                    dict(document_id=document(db), term='graph pattern', language='en', count=9)]))
    db.commit()
    db.executescript(OLD_TABLES)
    decisions = [('Test Suite', 'en', 'not_a_term', 'Label of a section heading.', 'tr:label'),
                 ('Test suite', 'en', 'not_a_term', 'Label of document metadata.', None),
                 ('ISO 15836-1:2017', 'en', 'not_a_term', 'Key of a cited document.', None),
                 ('xsd:strings', 'zxx', 'not_a_term', 'Misspelled prefixed name.', None),
                 ('parameter declaration', 'en', 'not_a_term', 'Token of a grammar production.', None)]
    with db:
        for written, language, decision, reason, rule in decisions:
            fid = ontology.form_id(written, language)
            ontology.insert(db, 'kb_lexical_form', (fid, written, language, ontology.normalize(written)))
            db.execute('INSERT INTO tmp_build_form_decision VALUES (?,?,?)', (fid, decision, reason))
            if rule:
                db.execute('INSERT INTO triage_assignment VALUES (?,?)', (fid, rule))
    return db, decisions


class DecisionKeyTests(unittest.TestCase):
    def setUp(self):
        self.db = new_db()
        self.document = document(self.db)

    def test_form_decision_has_its_own_key_and_user_version_5(self):
        key = [r[1] for r in sorted(self.db.execute('PRAGMA table_info(tmp_build_form_decision)'), key=lambda r: r[5]) if r[5]]
        self.assertEqual(tuple(key), ontology.DECISION_KEY)
        self.assertEqual(key[:3], ['document_id', 'normalized', 'language'])
        candidate = [r[1] for r in sorted(self.db.execute('PRAGMA table_info(tmp_build_term_candidate)'), key=lambda r: r[5]) if r[5]]
        self.assertEqual(candidate, key[:3])
        self.assertEqual(self.db.execute("SELECT name FROM sqlite_schema WHERE name LIKE 'triage%'").fetchall(), [])
        self.assertEqual(self.db.execute('PRAGMA user_version').fetchone()[0], ontology.SCHEMA_VERSION)
        self.assertEqual(ontology.SCHEMA_VERSION, 5)

    def test_a_decision_writes_no_lexical_form(self):
        forms = self.db.execute('SELECT count(*) FROM kb_lexical_form').fetchone()[0]
        ontology.load(self.db, dict(decisions=[dict(written_form='The  Method', language='en', decision='not_a_term',
                                                    reason='A phrase.')]))
        self.assertEqual(self.db.execute('SELECT count(*) FROM kb_lexical_form').fetchone()[0], forms)
        self.assertEqual(self.db.execute(f'SELECT {",".join(content_columns(self.db, "tmp_build_form_decision"))} '
                                         'FROM tmp_build_form_decision').fetchall(),
                         [('', 'the method', 'en', 'The  Method', 'not_a_term', 'A phrase.')])
        with self.assertRaises(sqlite3.IntegrityError):
            ontology.load(self.db, dict(decisions=[dict(written_form='The  Method', language='en', decision='not_a_term',
                                                        reason='Another reason.')]))

    def test_a_decision_of_one_document_decides_the_candidate_of_that_document_only(self):
        other = self.db.execute('SELECT document_id FROM source_document WHERE document_id<>? ORDER BY 1',
                                (self.document,)).fetchone()[0]
        ontology.load(self.db, dict(candidates=[
            dict(document_id=self.document, term='graph pattern', language='en', count=9),
            dict(document_id=other, term='graph pattern', language='en', count=3)]))
        ontology.load(self.db, dict(decisions=[dict(document_id=self.document, written_form='graph pattern', language='en',
                                                    decision='not_a_term', reason='A phrase.')]))
        self.assertEqual([r[0] for r in ontology.closure(self.db)['untriaged_candidate']['items']], [other])
        ontology.load(self.db, dict(decisions=[dict(written_form='Graph pattern', language='en', decision='not_a_term',
                                                    reason='A phrase.')]))
        self.assertEqual(ontology.closure(self.db)['untriaged_candidate']['count'], 0)
        with self.assertRaisesRegex(ValueError, 'no document'):
            ontology.load(self.db, dict(decisions=[dict(document_id='doc-absent', written_form='x y', language='en',
                                                        decision='not_a_term', reason='r')]))

    def test_a_decision_closes_the_occurrence_of_its_string(self):
        ontology.load(self.db, dict(occurrences=[dict(passage_id=P3, written_form='xsd:strings', language='zxx',
                                                      start_offset=1, end_offset=12, method='pattern')]))
        self.assertEqual(ontology.closure(self.db)['unresolved_occurrence']['count'], 1)
        ontology.load(self.db, dict(decisions=[dict(written_form='xsd:strings', language='zxx', decision='not_a_term',
                                                    reason='Misspelled prefixed name.')]))
        self.assertEqual(ontology.closure(self.db)['unresolved_occurrence']['count'], 0)

    def test_export_and_withdraw_use_the_decision_key(self):
        records = dict(
            decisions=[dict(written_form='Zebra node', language='en', decision='not_a_term', reason='URL part.'),
                       dict(document_id=self.document, written_form='zebra node', language='en', decision='not_a_term',
                            reason='A phrase.')])
        ontology.load(self.db, records)
        exported = ontology.export_records(self.db)[0]
        self.assertEqual(exported['decisions'], [
            dict(written_form='Zebra node', language='en', decision='not_a_term', reason='URL part.'),
            dict(written_form='zebra node', language='en', document_id=self.document, decision='not_a_term',
                 reason='A phrase.')])
        copy = new_db()
        ontology.load(copy, exported)
        fields = ','.join(content_columns(self.db, 'tmp_build_form_decision'))
        self.assertEqual(copy.execute(f'SELECT {fields} FROM tmp_build_form_decision ORDER BY 1,2,3,4').fetchall(),
                         self.db.execute(f'SELECT {fields} FROM tmp_build_form_decision ORDER BY 1,2,3,4').fetchall())
        result = ontology.withdraw(self.db, dict(reason='A term of the KB subject.', date=AS_OF, decisions=[
            dict(written_form='Zebra node', language='en')]))
        self.assertEqual(result['removed'], {'tmp_build_form_decision': 1})
        self.assertEqual(self.db.execute('SELECT document_id FROM tmp_build_form_decision').fetchall(), [(self.document,)])
        stored = [json.loads(r[0]) for r in self.db.execute(
            "SELECT record FROM hist_record_withdrawal WHERE table_name='tmp_build_form_decision'")]
        self.assertEqual([(r['written_form'], r['normalized']) for r in stored], [('Zebra node', 'zebra node')])

    def test_terms_leaves_out_a_string_with_a_decision(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'g.html'
            path.write_text(GLOSSARY)
            self.assertIn('focus node', {t['term'] for t in passages.terms(path, db=self.db, language='en')})
            ontology.load(self.db, dict(decisions=[dict(written_form='Focus node', language='en', decision='not_a_term',
                                                        reason='r')]))
            self.assertNotIn('focus node', {t['term'] for t in passages.terms(path, db=self.db, language='en')})

    def test_terms_applies_a_decision_with_a_document_to_that_document_only(self):
        other = 'doc:other'
        self.db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES (?,'issuer','title')", (other,))
        ontology.load(self.db, dict(decisions=[
            dict(document_id=other, written_form='Focus node', language='en', decision='not_a_term', reason='r'),
            dict(written_form='Default graph', language='zxx', decision='not_a_term', reason='r')]))

        def found(document=None):
            return {t['term'].casefold() for t in passages.terms(path, db=self.db, language='en', document=document)}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'g.html'
            path.write_text(GLOSSARY)
            self.assertIn('focus node', found())
            self.assertIn('focus node', found(self.document))
            self.assertNotIn('focus node', found(other))
            # A decision in another language leaves the term of language 'en'.
            self.assertIn('default graph', found())

    def test_untriaged_candidate_matches_the_language_of_the_decision(self):
        ontology.load(self.db, dict(candidates=[dict(document_id=self.document, term='zebra node', language='en',
                                                     count=4)],
                                    decisions=[dict(written_form='zebra node', language='zxx', decision='not_a_term',
                                                    reason='r')]))
        self.assertEqual(self.db.execute('SELECT normalized,language FROM untriaged_candidate').fetchall(),
                         [('zebra node', 'en')])
        ontology.load(self.db, dict(decisions=[dict(written_form='zebra node', language='en', decision='not_a_term',
                                                    reason='r')]))
        self.assertEqual(self.db.execute('SELECT count(*) FROM untriaged_candidate').fetchone()[0], 0)


class DecisionReviewTests(unittest.TestCase):
    """Point 12: table tmp_build_decision_review holds the key columns of tmp_build_form_decision, reviewer and reviewed_on."""

    def setUp(self):
        self.db = new_db()
        self.document = document(self.db)
        ontology.load(self.db, dict(
            decisions=[dict(written_form='Zebra node', language='en', decision='not_a_term', reason='URL part.'),
                       dict(document_id=self.document, written_form='zebra node', language='en', decision='not_a_term',
                            reason='A phrase.')]))

    def review(self, **fields):
        return dict(dict(written_form='Zebra node', language='en', reviewer='run:reader-1', reviewed_on=AS_OF), **fields)

    def test_decision_review_holds_the_decision_key_reviewer_and_reviewed_on(self):
        info = self.db.execute('PRAGMA table_info(tmp_build_decision_review)').fetchall()
        self.assertEqual([r[1] for r in info], list(ontology.DECISION_KEY) + ['reviewer', 'reviewed_on'] + list(TIME_COLUMNS))
        self.assertEqual([r[1] for r in sorted(info, key=lambda r: r[5]) if r[5]], list(ontology.DECISION_KEY) + ['reviewer'])
        self.assertTrue(all(r[3] for r in info if r[1] not in TIME_COLUMNS))
        self.assertNotIn('form_id', [r[1] for r in info])
        foreign = self.db.execute('PRAGMA foreign_key_list(tmp_build_decision_review)').fetchall()
        self.assertEqual({r[2] for r in foreign}, {'tmp_build_form_decision'})
        self.assertEqual([r[3] for r in sorted(foreign, key=lambda r: r[1])], list(ontology.DECISION_KEY))
        self.assertIn('tmp_build_decision_review', ontology.ONTOLOGY_TABLES)
        self.assertIn('tmp_build_decision_review', ontology.LATER_TABLES)

    def test_load_writes_one_review_per_decision_and_reviewer(self):
        records = dict(decision_reviews=[self.review(), self.review(reviewer='run:reader-2', reviewed_on='2026-12-08'),
                                         self.review(written_form='zebra node', document_id=self.document)])
        result = ontology.load(self.db, records)
        self.assertEqual(result['inserted'], {'tmp_build_decision_review': 3})
        fields = ','.join(content_columns(self.db, 'tmp_build_decision_review'))
        self.assertEqual(self.db.execute(f'SELECT {fields} FROM tmp_build_decision_review ORDER BY 1,2,3,4,5').fetchall(), [
            ('', 'zebra node', 'en', 'Zebra node', 'run:reader-1', AS_OF),
            ('', 'zebra node', 'en', 'Zebra node', 'run:reader-2', '2026-12-08'),
            (self.document, 'zebra node', 'en', 'zebra node', 'run:reader-1', AS_OF)])
        self.assertEqual(ontology.load(self.db, records)['inserted'], {})
        with self.assertRaises(sqlite3.IntegrityError):
            ontology.load(self.db, dict(decision_reviews=[self.review(reviewed_on='2026-12-09')]))
        self.assertEqual(self.db.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_load_refuses_a_review_without_decision_reviewer_or_date(self):
        for fields, message in ((dict(written_form='zebra node'), 'no form decision'),
                                (dict(document_id=self.document), 'no form decision'),
                                (dict(reviewer=' '), 'reviewer is missing'),
                                (dict(reviewer=None), 'reviewer is missing'),
                                (dict(reviewed_on='2026-12-7'), 'reviewed_on IS date'),
                                (dict(reviewed_on=None), 'NOT NULL.*reviewed_on')):
            # The file has no column check_errors, so the rules of the table refuse a wrong date.
            with self.subTest(fields=fields), self.assertRaisesRegex((ValueError, sqlite3.IntegrityError), message):
                ontology.load(self.db, dict(decision_reviews=[self.review(**fields)]))
        self.assertEqual(self.db.execute('SELECT count(*) FROM tmp_build_decision_review').fetchone()[0], 0)

    def test_the_table_refuses_a_row_without_decision_reviewer_or_date(self):
        key = ('', 'zebra node', 'en', 'Zebra node')
        for row in (('', 'no decision', 'en', 'No decision', 'run:reader-1', AS_OF), key + ('', AS_OF),
                    key + ('run:reader-1', '07.12.2026'), key + ('run:reader-1', None)):
            with self.subTest(row=row), self.assertRaises(sqlite3.IntegrityError):
                with self.db:
                    self.db.execute('INSERT INTO tmp_build_decision_review(document_id,normalized,language,written_form,reviewer,reviewed_on) VALUES (?,?,?,?,?,?)', row)

    def test_export_and_load_keep_the_reviews(self):
        ontology.load(self.db, dict(decision_reviews=[
            self.review(), self.review(reviewer='run:reader-2'),
            self.review(written_form='zebra node', document_id=self.document)]))
        exported = ontology.export_records(self.db)[0]
        self.assertEqual(exported['decision_reviews'], [
            dict(written_form='Zebra node', language='en', reviewer='run:reader-1', reviewed_on=AS_OF),
            dict(written_form='Zebra node', language='en', reviewer='run:reader-2', reviewed_on=AS_OF),
            dict(written_form='zebra node', language='en', document_id=self.document, reviewer='run:reader-1',
                 reviewed_on=AS_OF)])
        copy = new_db()
        ontology.load(copy, exported)
        fields = ','.join(content_columns(self.db, 'tmp_build_decision_review'))
        self.assertEqual(copy.execute(f'SELECT {fields} FROM tmp_build_decision_review ORDER BY 1,2,3,4,5').fetchall(),
                         self.db.execute(f'SELECT {fields} FROM tmp_build_decision_review ORDER BY 1,2,3,4,5').fetchall())
        self.assertEqual(ontology.rows_digest(copy), ontology.rows_digest(self.db))

    def test_a_review_changes_the_rows_digest_and_an_empty_table_does_not(self):
        before = ontology.rows_digest(self.db)
        with self.db:
            self.db.execute('DROP TABLE tmp_build_decision_review')
        self.assertEqual(ontology.rows_digest(self.db), before)
        ontology.load(self.db, dict(decision_reviews=[self.review()]))
        self.assertNotEqual(ontology.rows_digest(self.db), before)

    def test_withdraw_of_a_decision_removes_its_reviews(self):
        ontology.load(self.db, dict(decision_reviews=[
            self.review(), self.review(reviewer='run:reader-2'),
            self.review(written_form='zebra node', document_id=self.document)]))
        result = ontology.withdraw(self.db, dict(reason='A term of the KB subject.', date=AS_OF, decisions=[
            dict(written_form='Zebra node', language='en')]))
        self.assertEqual(result['removed'], {'tmp_build_decision_review': 2, 'tmp_build_form_decision': 1})
        self.assertEqual(self.db.execute('SELECT document_id,reviewer FROM tmp_build_decision_review').fetchall(),
                         [(self.document, 'run:reader-1')])
        stored = [json.loads(r[0]) for r in self.db.execute(
            "SELECT record FROM hist_record_withdrawal WHERE table_name='tmp_build_decision_review' ORDER BY record")]
        self.assertEqual([(r['reviewer'], r['reviewed_on']) for r in stored],
                         [('run:reader-1', AS_OF), ('run:reader-2', AS_OF)])
        self.assertEqual({r['written_form'] for r in stored}, {'Zebra node'})
        self.assertEqual(self.db.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_init_adds_the_table_to_a_layer_without_it(self):
        with self.db:
            self.db.execute('DROP TABLE tmp_build_decision_review')
        self.assertNotIn('decision_reviews', ontology.export_records(self.db)[0])
        ontology.create(self.db)
        self.assertEqual(self.db.execute('SELECT count(*) FROM tmp_build_decision_review').fetchone()[0], 0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM tmp_build_form_decision').fetchone()[0], 2)


class DecisionUpgradeTests(unittest.TestCase):
    def test_upgrade_moves_each_decision_and_leaves_the_forms_of_meanings(self):
        db, decisions = old_layer()
        self.assertTrue(ontology.decision_key_is_old(db))
        self.assertEqual(db.execute(NO_MEANING).fetchone()[0], 4)
        forms = db.execute('SELECT count(*) FROM kb_lexical_form').fetchone()[0]
        occurrences = db.execute('SELECT count(*) FROM src_entity_occurrence').fetchone()[0]
        result = ontology.create(db)
        self.assertEqual(result, dict(form_decision_before=5, form_decision_after=5,
                                      lexical_form_before=forms, lexical_form_after=forms - 4, lexical_form_removed=4,
                                      entity_occurrence_withdrawn=1))
        self.assertEqual(sorted(db.execute('SELECT written_form,language,decision,reason FROM tmp_build_form_decision').fetchall()),
                         sorted(d[:4] for d in decisions))
        # The triage tables leave the layer; hist_record_withdrawal keeps their rows.
        self.assertEqual(db.execute("SELECT name FROM sqlite_schema WHERE name LIKE 'triage%'").fetchall(), [])
        kept = db.execute('SELECT table_name,record,reason FROM hist_record_withdrawal WHERE table_name LIKE ? ORDER BY 1',
                          ('triage%',)).fetchall()
        self.assertEqual([(t, r) for t, _, r in kept], [('triage_assignment', ontology.REMOVED_REASON),
                                                        ('triage_rule', ontology.REMOVED_REASON)])
        self.assertEqual(json.loads(kept[0][1])['triage_rule_id'], 'tr:label')
        self.assertEqual(db.execute("SELECT DISTINCT document_id FROM tmp_build_form_decision").fetchall(), [('',)])
        self.assertEqual(db.execute("SELECT normalized FROM tmp_build_form_decision WHERE written_form='Test Suite'").fetchone()[0],
                         'test suite')
        self.assertEqual(db.execute(NO_MEANING).fetchone()[0], 0)
        self.assertEqual(db.execute("SELECT count(*) FROM kb_lexical_form WHERE written_form='parameter declaration'").fetchone()[0], 1)
        self.assertEqual(db.execute('SELECT count(*) FROM src_entity_occurrence').fetchone()[0], occurrences - 1)
        table, record, reason = db.execute("SELECT table_name,record,reason FROM hist_record_withdrawal "
                                           "WHERE table_name='src_entity_occurrence'").fetchone()
        self.assertEqual((table, reason), ('src_entity_occurrence', ontology.MIGRATION_REASON))
        self.assertEqual((json.loads(record)['written_form'], json.loads(record)['language']), ('xsd:strings', 'zxx'))
        self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 5)
        self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
        report = ontology.closure(db)
        self.assertEqual([r[1] for r in report['untriaged_candidate']['items']], ['graph pattern'])
        self.assertEqual(report['unresolved_occurrence']['count'], 0)
        self.assertEqual(report['triage_rule_unchecked']['items'], [])

    def test_upgrade_runs_once_and_an_export_before_it_stops(self):
        db, _ = old_layer()
        with self.assertRaisesRegex(ValueError, 'run init first'):
            ontology.export_records(db)
        self.assertIsNotNone(ontology.create(db))
        rows = db.execute('SELECT * FROM tmp_build_form_decision ORDER BY 1,2,3,4').fetchall()
        withdrawals = db.execute('SELECT count(*) FROM hist_record_withdrawal').fetchone()[0]
        self.assertIsNone(ontology.create(db))
        self.assertIn('form_decision_upgrade', ontology.migrate(old_layer()[0]))
        self.assertNotIn('form_decision_upgrade', ontology.migrate(db))
        self.assertEqual(db.execute('SELECT * FROM tmp_build_form_decision ORDER BY 1,2,3,4').fetchall(), rows)
        self.assertEqual(db.execute('SELECT count(*) FROM hist_record_withdrawal').fetchone()[0], withdrawals)

    def test_upgrade_keeps_a_form_that_an_occurrence_with_a_meaning_uses(self):
        db, _ = old_layer()
        fid = ontology.form_id('ISO 15836-1:2017', 'en')
        with db:
            db.execute("INSERT INTO src_entity_occurrence(occurrence_id,passage_id,form_id,meaning_id,start_offset,end_offset,method) VALUES ('occ-x',?,?,'mP',3,9,'manual')", (P3, fid))
        result = ontology.create(db)
        self.assertEqual((result['form_decision_after'], result['lexical_form_removed']), (5, 3))
        self.assertEqual(db.execute('SELECT count(*) FROM kb_lexical_form WHERE form_id=?', (fid,)).fetchone()[0], 1)
        self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])



def dated_layer():
    """A layer with one fact, one entity and one meaning that end on 2026-06-01, and one fact that starts on
    2026-06-01."""
    db = new_db()
    ontology.load(db, dict(
        entities=[dict(entity_id='ex:A', kind='class'), dict(entity_id='ex:B', kind='class'),
                  dict(entity_id='ex:Old', kind='class', valid_until='2026-06-01'),
                  dict(entity_id='ex:p', kind='object_property')],
        meanings=[meaning('mA', 'ex:A'), dict(meaning('mA2', 'ex:A'), valid_until='2026-06-01'),
                  meaning('mOld', 'ex:Old')],
        forms=[dict(meaning_id='mA', written_form='alpha', language='en', form_type='canonical'),
               dict(meaning_id='mA2', written_form='first alpha', language='en', form_type='canonical'),
               dict(meaning_id='mOld', written_form='old class', language='en', form_type='canonical')],
        facts=[dict(triple=['ex:A', 'rdfs:subClassOf', 'ex:B'], passage_id=P3, valid_until='2026-06-01'),
               dict(triple=['ex:A', 'ex:p', 'ex:B'], passage_id=P3, valid_from='2026-06-01'),
               dict(triple=['ex:p', 'rdfs:domain', 'ex:A'], passage_id=P3),
               dict(triple=['ex:p', 'rdfs:range', 'ex:B'], passage_id=P3)]))
    return db


# Views of a layer before point 18 (kb/ontology.sql at commit 4259dc3): no current_entity and no current_fact, a
# current_meaning with the clock, and a structure view that reads all facts.
EARLIER_VIEWS = """
DROP VIEW current_entity;
DROP VIEW current_fact;
DROP VIEW current_meaning;
CREATE VIEW current_meaning AS
  SELECT m.* FROM kb_meaning m WHERE (m.valid_from IS NULL OR m.valid_from<=date('now'))
    AND (m.valid_until IS NULL OR m.valid_until>date('now'));
DROP VIEW class_without_superclass;
CREATE VIEW class_without_superclass AS
  SELECT e.entity_id FROM kb_entity e WHERE e.kind='class' AND NOT EXISTS(SELECT 1 FROM kb_fact f WHERE f.origin='asserted'
    AND f.subject=e.entity_id AND f.predicate='rdfs:subClassOf' AND f.object<>e.entity_id);
"""


def ids(db, sql):
    return sorted(r[0] for r in db.execute(sql))


class AsOfTests(unittest.TestCase):
    """Point 18: the current views select the records that are active at the as-of date of the connection."""

    def test_current_fact_selects_the_facts_that_are_active_at_the_as_of_date(self):
        db = dated_layer()
        sql = "SELECT predicate FROM current_fact WHERE subject='ex:A'"
        ontology.use_as_of(db, '2026-05-31')
        self.assertEqual(ids(db, sql), ['rdfs:subClassOf'])
        ontology.use_as_of(db, '2026-06-01')
        self.assertEqual(ids(db, sql), ['ex:p'])
        self.assertEqual(db.execute("SELECT count(*) FROM kb_fact WHERE subject='ex:A'").fetchone()[0], 2)

    def test_relation_and_current_meaning_read_the_current_views(self):
        db = dated_layer()
        ontology.use_as_of(db, '2026-05-31')
        self.assertEqual(ids(db, 'SELECT predicate FROM relation'), [])
        self.assertEqual(ids(db, "SELECT meaning_id FROM current_meaning WHERE entity_id IN ('ex:A','ex:Old')"),
                         ['mA', 'mA2', 'mOld'])
        ontology.use_as_of(db, '2026-06-01')
        self.assertEqual(ids(db, 'SELECT predicate FROM relation'), ['ex:p'])
        self.assertEqual(ids(db, "SELECT meaning_id FROM current_meaning WHERE entity_id IN ('ex:A','ex:Old')"), ['mA'])
        self.assertEqual(ids(db, "SELECT label FROM entity_label WHERE entity_id IN ('ex:A','ex:Old')"), ['alpha'])

    def test_structure_views_read_the_current_views(self):
        db = dated_layer()
        ontology.use_as_of(db, '2026-05-31')
        shape = ontology.structure(db)
        self.assertNotIn(['ex:A'], shape['class_without_superclass']['items'])
        self.assertIn(['ex:Old'], shape['class_without_superclass']['items'])
        ontology.use_as_of(db, '2026-06-01')
        shape = ontology.structure(db)
        self.assertIn(['ex:A'], shape['class_without_superclass']['items'])
        self.assertNotIn(['ex:Old'], shape['class_without_superclass']['items'])
        self.assertNotIn(['ex:Old'], ontology.closure(db)['entity_without_definition']['items'])

    def test_a_check_without_an_as_of_date_reads_each_record_and_names_the_dates(self):
        db = dated_layer()
        fresh = sqlite3.connect(':memory:')
        db.backup(fresh)
        with self.assertRaisesRegex(sqlite3.OperationalError, 'as_of_date'):
            fresh.execute('SELECT count(*) FROM current_fact').fetchone()
        self.assertIsNone(ontology.question_date(fresh))
        ontology.closure(fresh)
        shape = ontology.structure(fresh)
        self.assertIn(['ex:Old'], shape['class_without_superclass']['items'])
        self.assertIn('No date was given', shape['note'])
        self.assertIn(('ex:Old', '2026-06-01'), {(row[1], row[3]) for row in shape['dated']['items']})
        ontology.use_as_of(fresh, '2026-06-01')
        self.assertNotIn('dated', ontology.structure(fresh))
        with self.assertRaisesRegex(ValueError, 'not a date'):
            ontology.use_as_of(fresh, '2026-6-1')

    def test_the_schema_and_the_passage_checks_read_no_clock(self):
        for path in (ROOT / 'kb' / 'ontology.sql', ROOT / 'kb' / 'passages.py'):
            self.assertNotIn("date('now')", path.read_text())

    def test_init_replaces_the_views_of_an_earlier_layer(self):
        db = new_db()
        db.executescript("DROP VIEW current_meaning; CREATE VIEW current_meaning AS SELECT m.* FROM kb_meaning m "
                         "WHERE m.valid_until IS NULL OR m.valid_until>date('now');")
        ontology.create(db)
        sql = db.execute("SELECT sql FROM sqlite_schema WHERE name='current_meaning'").fetchone()[0]
        self.assertIn('as_of_date()', sql)
        self.assertNotIn("date('now')", sql)

    def test_checks_read_the_views_of_ontology_sql_on_a_layer_with_earlier_views(self):
        db = dated_layer()
        db.executescript(EARLIER_VIEWS)
        ontology.use_as_of(db, '2026-05-31')
        shape = ontology.structure(db, ['ex:q'], ['ex:B'])
        self.assertEqual(shape['class_outside_upper']['items'], [['ex:Old']])
        self.assertEqual(shape['entity_without_relation']['declarations'], ['ex:q'])
        self.assertIn(['ex:Old'], shape['class_without_superclass']['items'])
        views = shape['schema_views']
        self.assertEqual(views['missing'], ['current_entity', 'current_fact'])
        self.assertEqual(views['stale'], ['current_meaning', 'class_without_superclass'])
        self.assertIn('entity_without_definition', views['temporary'])
        self.assertEqual(views['not_applied'], [])
        self.assertEqual(ids(db, "SELECT meaning_id FROM current_meaning WHERE entity_id IN ('ex:A','ex:Old')"),
                         ['mA', 'mA2', 'mOld'])
        self.assertIn('schema_views', ontology.closure(db))
        ontology.use_as_of(db, '2026-06-01')
        shape = ontology.structure(db, upper=['ex:B'])
        self.assertEqual(shape['class_outside_upper']['items'], [['ex:A']])
        self.assertEqual(ids(db, "SELECT meaning_id FROM current_meaning WHERE entity_id IN ('ex:A','ex:Old')"), ['mA'])
        stored = db.execute("SELECT sql FROM main.sqlite_schema WHERE name='current_meaning'").fetchone()[0]
        self.assertIn("date('now')", stored)
        ontology.create(db)
        self.assertIsNone(ontology.schema_views(db))
        stored = db.execute("SELECT sql FROM main.sqlite_schema WHERE name='current_meaning'").fetchone()[0]
        self.assertIn('as_of_date()', stored)

    def test_the_cli_reports_the_earlier_views_and_leaves_the_file_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'kb.sqlite3'
            target = sqlite3.connect(path)
            dated_layer().backup(target)
            target.executescript(EARLIER_VIEWS)
            target.close()
            before = path.read_bytes()

            def run(*args):
                return subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'ontology.py'), '--db', str(path),
                                       '--as-of', '2026-05-31', *args], capture_output=True, text=True)
            out = run('structure', '--upper', 'ex:B', '--declaration', 'ex:q', '--defects', str(Path(tmp) / 'd.json'))
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertEqual(json.loads(out.stdout)['schema_views']['missing'], ['current_entity', 'current_fact'])
            out = run('query', "SELECT meaning_id FROM current_meaning WHERE entity_id='ex:A' ORDER BY 1")
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertEqual(json.loads(out.stdout), [['mA'], ['mA2']])
            self.assertIn('current_meaning', json.loads(out.stderr)['schema_views']['stale'])
            self.assertEqual(path.read_bytes(), before)

    def test_passage_checks_read_the_as_of_date(self):
        db = sqlite3.connect(':memory:')
        db.executescript("""
CREATE TABLE kb_entity(entity_id TEXT, valid_from TEXT, valid_until TEXT);
CREATE TABLE kb_meaning(meaning_id TEXT, entity_id TEXT, definition TEXT, passage_id TEXT, valid_from TEXT, valid_until TEXT);
INSERT INTO kb_entity VALUES('ex:A',NULL,NULL),('ex:Old',NULL,'2026-06-01');
INSERT INTO kb_meaning VALUES('m-late','ex:A','Not in the text.','psg:t','2026-06-01',NULL),
                          ('m-ended','ex:A','Not in the text.','psg:t',NULL,'2026-06-01'),
                          ('m-old-entity','ex:Old','Not in the text.','psg:t',NULL,NULL);
""")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'g.html'
            path.write_text(GLOSSARY)
            listed = lambda as_of: [r['meaning_id'] for r in passages.quote_check(path, db, {'t': 'psg:t'}, as_of=as_of)['findings']]  # noqa: E731
            self.assertEqual(listed('2026-05-31'), ['m-ended', 'm-old-entity'])
            self.assertEqual(listed('2026-06-01'), ['m-late'])
            result = passages.quote_check(path, db, {'t': 'psg:t'})
            self.assertEqual([r['meaning_id'] for r in result['findings']], ['m-ended', 'm-late', 'm-old-entity'])
            self.assertIn('No date was given', result['note'])
            self.assertEqual(result['dated'], dict(count=3, items=[
                ['kb_entity', 'ex:Old', None, '2026-06-01'], ['kb_meaning', 'm-ended', None, '2026-06-01'],
                ['kb_meaning', 'm-late', '2026-06-01', None]]))
            self.assertNotIn('note', passages.quote_check(path, db, {'t': 'psg:t'}, as_of='2026-06-01'))

    def test_a_checks_file_without_a_date_stops_no_passage_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, checks = Path(tmp) / 'kb.sqlite3', Path(tmp) / 'checks.json'
            target = sqlite3.connect(path)
            dated_layer().backup(target)
            target.close()
            checks.write_text(json.dumps(dict(upper=[])))
            (Path(tmp) / 'g.html').write_text(GLOSSARY)
            (Path(tmp) / 'map.json').write_text(json.dumps({'g': P3}))
            for command in ('quote-check', 'support', 'find'):
                out = subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'passages.py'), '--checks', str(checks), command,
                                      str(Path(tmp) / 'g.html'), '--db', str(path), '--map', str(Path(tmp) / 'map.json')],
                                     capture_output=True, text=True)
                self.assertEqual(out.returncode, 0, out.stderr)
                self.assertIn('No date was given', json.loads(out.stdout)['note'])
            checks.write_text(json.dumps(dict(as_of='soon')))
            with self.assertRaises(ValueError):
                passages.checks_as_of(checks)

    def test_the_cli_reads_the_key_as_of_of_checks_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'kb.sqlite3'
            target = sqlite3.connect(path)
            dated_layer().backup(target)
            target.close()

            defects = Path(tmp) / 'defects.json'

            def run(*args):
                return subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'ontology.py'), '--db', str(path),
                                       '--checks', str(Path(tmp) / 'checks.json'), *args],
                                      capture_output=True, text=True)

            def items(*args):
                out = run(*args, '--defects', str(defects))
                self.assertEqual(out.returncode, 0, out.stderr)
                return json.loads(defects.read_text())['lists']['class_without_superclass']
            out = run('structure', '--defects', str(defects))
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn('No date was given', json.loads(out.stdout)['note'])
            self.assertIsNone(json.loads(defects.read_text())['as_of'])
            # A record with a date is no defect: it stands beside the lists.
            written = json.loads(defects.read_text())
            self.assertNotIn('dated', written['lists'])
            self.assertEqual(len(written['dated']), json.loads(out.stdout)['dated']['count'])
            self.assertTrue(written['dated'])
            checks = Path(tmp) / 'checks.json'
            for as_of, expected in (('2026-05-31', False), ('2026-06-01', True)):
                checks.write_text(json.dumps(dict(as_of=as_of)))
                self.assertEqual(['ex:A'] in items('structure'), expected)
            self.assertNotIn(['ex:A'], items('--as-of', '2026-05-31', 'structure'))
            self.assertEqual(json.loads(run('reason').stdout)['as_of'], '2026-06-01')
            self.assertEqual(json.loads(run('reason', '--as-of', '2026-05-31').stdout)['as_of'], '2026-05-31')
            checks.write_text(json.dumps(dict(upper=[])))
            self.assertIn('No date was given', json.loads(run('structure', '--defects', str(defects)).stdout)['note'])
            summary = json.loads(run('reason').stdout)
            self.assertEqual((summary['as_of'], 'No date was given' in summary['note']), (None, True))


def decision(written_form, reason, **fields):
    return dict(dict(written_form=written_form, language='en', decision='not_a_term', reason=reason), **fields)


class DecisionCheckTests(unittest.TestCase):
    """Point 12: closure sets decision_without_review and shared_reason."""

    def setUp(self):
        self.db = new_db()
        self.rules = [dict(triage_rule_id='tr:noise', test=dict(noise=['url']), decision='not_a_term', reason='URL part.',
                           sample=dict(seed='s', size=100, terms=0, checked_on=AS_OF))]
        ontology.load(self.db, dict(
            decisions=[decision('zebra read', 'A phrase.'), decision('zebra open', 'A phrase.')],
            decision_reviews=[dict(written_form='zebra read', language='en', reviewer='run:reader-1',
                                   reviewed_on=AS_OF)]))
        self.url_candidates('zebra rule')

    def url_candidates(self, *terms):
        ontology.load(self.db, dict(candidates=[dict(document_id=document(self.db), term=t, noise='url') for t in terms]))
        triage.apply(self.db, self.rules)

    def test_closure_lists_each_decision_without_rule_and_without_review(self):
        self.assertEqual(self.db.execute("SELECT reason FROM tmp_build_form_decision WHERE normalized='zebra rule'").fetchall(),
                         [('triage rule tr:noise: URL part.',)])
        out = ontology.closure(self.db, self.rules)
        self.assertEqual(out['decision_without_review'],
                         dict(count=1, items=[['', 'zebra open', 'en', 'zebra open', 'not_a_term', 'A phrase.']]))
        self.assertEqual(out['status'], 'OPEN')
        self.assertEqual(out['triage_rule_unchecked']['count'], 0)
        ontology.load(self.db, dict(decision_reviews=[dict(written_form='zebra open', language='en',
                                                           reviewer='run:reader-2', reviewed_on=AS_OF)]))
        self.assertEqual(ontology.closure(self.db, self.rules)['decision_without_review'], dict(count=0, items=[]))

    def test_one_open_decision_alone_gives_the_status_open(self):
        db = new_db()
        before = ontology.closure(db)
        self.assertEqual(before['decision_without_review']['count'], 0)
        ontology.load(db, dict(decisions=[decision('zebra open', 'A phrase.')]))
        after = ontology.closure(db)
        self.assertEqual(after['decision_without_review']['count'], 1)
        self.assertEqual(after['status'], 'OPEN')
        changed = {k for k in after if k != 'status' and after[k] != before[k]}
        self.assertEqual(changed, {'decision_without_review'})

    def test_shared_reason_lists_a_reason_of_20_decisions_without_rule(self):
        self.assertEqual(ontology.closure(self.db)['shared_reason'], dict(count=0, items=[]))
        ontology.load(self.db, dict(decisions=[decision(f'zebra bulk {i}', 'Part of an identifier.') for i in range(19)]))
        self.assertEqual(ontology.closure(self.db)['shared_reason']['count'], 0)
        ontology.load(self.db, dict(decisions=[decision('zebra bulk 19', 'Part of an identifier.')]))
        self.assertEqual(ontology.closure(self.db)['shared_reason'],
                         dict(count=1, items=[['Part of an identifier.', 20]]))
        # A review of a decision keeps the reason in the set: only a rule decision leaves the set.
        ontology.load(self.db, dict(decision_reviews=[dict(written_form='zebra bulk 0', language='en',
                                                           reviewer='run:reader-1', reviewed_on=AS_OF)]))
        self.assertEqual(ontology.closure(self.db)['shared_reason']['count'], 1)

    def test_shared_reason_leaves_out_the_decisions_of_a_triage_rule(self):
        self.url_candidates(*[f'zebra bulk {i}' for i in range(25)])
        out = ontology.closure(self.db, self.rules)
        self.assertEqual(out['shared_reason'], dict(count=0, items=[]))
        self.assertEqual(ontology.closure(self.db)['shared_reason']['items'], [['triage rule tr:noise: URL part.', 26]])
        ontology.load(self.db, dict(decisions=[decision(f'zebra hand {i}', 'URL part.') for i in range(20)]))
        self.assertEqual(ontology.closure(self.db, self.rules)['shared_reason']['items'], [['URL part.', 20]])

    def test_a_layer_without_decision_review_reports_the_set_as_not_applicable(self):
        # A layer before table tmp_build_decision_review (kb/ontology.sql before commit 89645b6) stores neither view.
        self.db.executescript('DROP VIEW decision_without_review; DROP TABLE tmp_build_decision_review;')
        out = ontology.closure(self.db)
        self.assertEqual(out['decision_without_review']['count'], 0)
        self.assertIn('not applicable', out['decision_without_review']['note'])
        self.assertEqual(out['schema_views']['not_applied'], ['decision_without_review'])
        self.assertEqual(out['shared_reason'], dict(count=0, items=[]))
        ontology.migrate(self.db)
        self.db.commit()
        after = ontology.closure(self.db, self.rules)
        self.assertNotIn('schema_views', after)
        self.assertEqual([r[1] for r in after['decision_without_review']['items']], ['zebra open', 'zebra read'])


class DeclarationCheckTests(unittest.TestCase):
    """Point 12: structure lists each declaration predicate with no fact rdfs:subPropertyOf rdfs:isDefinedBy."""

    def layer(self):
        db = new_db()
        ontology.load(db, dict(
            entities=[dict(entity_id='ex:declaredIn', kind='annotation_property'),
                      dict(entity_id='ex:definedBy', kind='annotation_property'),
                      dict(entity_id='ex:describedIn', kind='annotation_property')],
            facts=[dict(triple=['ex:definedBy', 'rdfs:subPropertyOf', 'rdfs:isDefinedBy'], object_kind='entity',
                        passage_id=P3),
                   dict(triple=['ex:describedIn', 'rdfs:subPropertyOf', 'rdfs:isDefinedBy'], object_kind='entity',
                        passage_id=P3, valid_until='2026-06-01'),
                   dict(triple=['ex:declaredIn', 'rdfs:subPropertyOf', 'ex:definedBy'], object_kind='entity',
                        passage_id=P3)]))
        db.commit()
        return db

    def test_structure_lists_each_declaration_predicate_without_the_fact(self):
        db = self.layer()
        self.assertNotIn('declaration_without_isdefinedby', ontology.structure(db))
        out = ontology.structure(db, ['ex:definedBy'])
        self.assertEqual(out['declaration_without_isdefinedby'],
                         dict(count=0, items=[], declarations=['ex:definedBy']))
        names = ['ex:describedIn', 'ex:definedBy', 'ex:declaredIn', 'ex:absent', 'ex:definedBy']
        out = ontology.structure(db, names)
        self.assertEqual(out['declaration_without_isdefinedby'], dict(
            count=3, items=[['ex:absent'], ['ex:declaredIn'], ['ex:describedIn']],
            declarations=['ex:absent', 'ex:declaredIn', 'ex:definedBy', 'ex:describedIn']))
        self.assertEqual(out['status'], 'INCOMPLETE')

    def test_the_set_reads_the_facts_that_are_current_at_the_as_of_date(self):
        db = self.layer()
        ontology.use_as_of(db, '2026-05-31')
        self.assertEqual(ontology.structure(db, ['ex:describedIn'])['declaration_without_isdefinedby']['count'], 0)
        ontology.use_as_of(db, '2026-06-01')
        self.assertEqual(ontology.structure(db, ['ex:describedIn'])['declaration_without_isdefinedby']['items'],
                         [['ex:describedIn']])

    def test_the_set_alone_changes_the_status(self):
        db = self.layer()
        with_fact = ontology.structure(db, ['ex:definedBy'])
        without = ontology.structure(db, ['ex:definedBy', 'ex:absent'])
        differ = {k for k in without if k not in ('status', 'review') and without[k]['count'] != with_fact[k]['count']}
        self.assertEqual(differ, {'declaration_without_isdefinedby'})

    def test_the_cli_reads_the_key_declaration_of_checks_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'kb.sqlite3'
            target = sqlite3.connect(path)
            self.layer().backup(target)
            target.close()

            defects = Path(tmp) / 'defects.json'

            def run(*args):
                out = subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'ontology.py'), '--db', str(path),
                                      '--checks', str(Path(tmp) / 'checks.json'), *args,
                                      '--defects', str(defects)], capture_output=True, text=True)
                return out, (json.loads(out.stdout) if out.returncode == 0 else None)
            checks = Path(tmp) / 'checks.json'
            checks.write_text(json.dumps(dict(as_of=AS_OF)))
            self.assertNotIn('declaration_without_isdefinedby', run('structure')[1])
            checks.write_text(json.dumps(dict(as_of=AS_OF, declaration=['ex:declaredIn', 'ex:definedBy'])))
            result = run('structure')[1]
            self.assertEqual(result['declaration_without_isdefinedby'],
                             dict(count=1, declarations=['ex:declaredIn', 'ex:definedBy']))
            self.assertEqual(json.loads(defects.read_text())['lists']['declaration_without_isdefinedby'],
                             [['ex:declaredIn']])
            self.assertEqual(result['entity_without_relation']['declarations'], ['ex:declaredIn', 'ex:definedBy'])
            option = run('structure', '--declaration', 'ex:definedBy')[1]
            self.assertEqual(option['declaration_without_isdefinedby']['declarations'], ['ex:definedBy'])
            checks.write_text(json.dumps(dict(as_of=AS_OF, declaration='ex:declaredIn')))
            out, _ = run('structure')
            self.assertEqual(out.returncode, 2)
            self.assertIn('key declaration is not a list of predicates', out.stderr)


# Table src_extraction_record before the columns verified_on and span_count (kb/ontology.sql at commit 89645b6).
OLD_EXTRACTION = """
DROP TABLE src_extraction_record;
CREATE TABLE src_extraction_record(
  edition_id TEXT NOT NULL REFERENCES document_edition,
  tool TEXT NOT NULL,
  tool_version TEXT NOT NULL,
  arguments TEXT NOT NULL,
  heading TEXT,
  text_sha256 TEXT NOT NULL CHECK(length(text_sha256)=64),
  extracted_on TEXT NOT NULL,
  PRIMARY KEY(edition_id,tool,arguments));
"""
EXTRACTION_COLUMNS = ['edition_id', 'tool', 'tool_version', 'arguments', 'heading', 'text_sha256', 'extracted_on',
                      'verified_on', 'span_count']


class ExtractionCheckColumnTests(unittest.TestCase):
    """Point 15: src_extraction_record gets the column verified_on and the span count (span_count)."""

    def setUp(self):
        self.db = new_db()
        self.edition = self.db.execute('SELECT s.edition_id FROM src_source_passage p JOIN document_section s '
                                       'USING(section_id) WHERE p.passage_id=?', (P3,)).fetchone()[0]

    def extraction(self, **fields):
        return dict(dict(edition_id=self.edition, tool='pdftotext', tool_version='26.06.0', arguments='-layout',
                         heading='^\\d+ ', text_sha256='a' * 64, extracted_on=AS_OF), **fields)

    def test_extraction_record_holds_verified_on_and_span_count(self):
        info = self.db.execute('PRAGMA table_info(src_extraction_record)').fetchall()
        self.assertEqual([r[1] for r in info], EXTRACTION_COLUMNS + list(TIME_COLUMNS))
        self.assertEqual({r[1]: (r[2], r[3]) for r in info if r[1] in ontology.EXTRACTION_CHECK_COLUMNS},
                         dict(verified_on=('TEXT', 0), span_count=('INTEGER', 0)))

    def test_load_stores_verified_on_and_span_count_and_null_without_them(self):
        records = dict(extractions=[self.extraction(), self.extraction(arguments='-raw', verified_on=AS_OF, span_count=42)])
        self.assertEqual(ontology.load(self.db, records)['inserted'], {'src_extraction_record': 2})
        self.assertEqual(self.db.execute('SELECT arguments,verified_on,span_count FROM src_extraction_record '
                                         'ORDER BY arguments').fetchall(),
                         [('-layout', None, None), ('-raw', AS_OF, 42)])
        self.assertEqual(ontology.load(self.db, records)['inserted'], {})
        self.assertEqual(ontology.export_records(self.db)[0]['extractions'],
                         [{k: v for k, v in zip(EXTRACTION_COLUMNS, r) if v is not None} for r in
                          self.db.execute('SELECT * FROM src_extraction_record ORDER BY edition_id,tool,arguments')])
        self.assertEqual(ontology.export_records(self.db)[0]['extractions'][1]['span_count'], 42)

    def test_load_refuses_a_verified_on_without_date_and_a_span_count_below_0_or_without_integer(self):
        for fields in (dict(verified_on='2026-13-01'), dict(verified_on='9 December 2026'), dict(span_count=-1),
                       dict(span_count=2.5), dict(span_count='twelve')):
            with self.subTest(fields=fields), self.assertRaises(sqlite3.IntegrityError):
                ontology.load(self.db, dict(extractions=[self.extraction(arguments='-x', **fields)]))
        self.assertEqual(self.db.execute('SELECT count(*) FROM src_extraction_record').fetchone()[0], 0)

    def test_upgrade_adds_both_columns_and_keeps_each_row(self):
        self.db.commit()
        self.db.executescript(OLD_EXTRACTION)
        self.db.execute('INSERT INTO src_extraction_record VALUES(?,?,?,?,?,?,?)',
                        (self.edition, 'pdftotext', '26.06.0', '-layout', None, 'b' * 64, AS_OF))
        self.db.commit()
        self.assertNotIn('verified_on', [r[1] for r in self.db.execute('PRAGMA table_info(src_extraction_record)')])
        ontology.create(self.db)
        self.assertEqual([r[1] for r in self.db.execute('PRAGMA table_info(src_extraction_record)')],
                         EXTRACTION_COLUMNS + list(TIME_COLUMNS))
        self.assertEqual(self.db.execute(f'SELECT {",".join(EXTRACTION_COLUMNS)} FROM src_extraction_record').fetchall(),
                         [(self.edition, 'pdftotext', '26.06.0', '-layout', None, 'b' * 64, AS_OF, None, None)])
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute('UPDATE src_extraction_record SET span_count=-1')
        ontology.create(self.db)
        self.assertEqual(len(self.db.execute('PRAGMA table_info(src_extraction_record)').fetchall()),
                         len(EXTRACTION_COLUMNS) + len(TIME_COLUMNS))
        self.assertEqual(ontology.coverage(self.db)['document_without_extraction']['count'], 0)


EXTRACTED = """front line
1 Scope
The scope text.
2 Terms
A term text.
2.1 Class
A class text.
"""


class ExtractionVerifyTests(unittest.TestCase):
    """Point 15: verify-extraction FILE computes text_sha256 and the span count and sets verified_on; coverage
    reports two shares per document."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'extract.txt'
        self.path.write_text(EXTRACTED)
        self.digest = hashlib.sha256(self.path.read_bytes()).hexdigest()
        self.db = new_db()
        self.edition, self.section = self.db.execute(
            'SELECT s.edition_id,s.section_id FROM src_source_passage p JOIN document_section s USING(section_id) '
            'WHERE p.passage_id=?', (P3,)).fetchone()
        self.spans = passages.spans(self.path)[1]

    def tearDown(self):
        self.tmp.cleanup()

    def extraction(self, **fields):
        return dict(dict(edition_id=self.edition, tool='pdftotext', tool_version='26.06.0', arguments='-layout',
                         heading=None, text_sha256=self.digest, extracted_on=AS_OF), **fields)

    def rows(self):
        return self.db.execute('SELECT arguments,span_count,verified_on FROM src_extraction_record ORDER BY 1').fetchall()

    def test_verify_sets_the_span_count_and_verified_on_of_each_record_with_the_digest_of_the_file(self):
        ontology.load(self.db, dict(extractions=[
            self.extraction(), self.extraction(arguments='-raw', heading='^\\d+ '),
            self.extraction(arguments='-other', text_sha256='c' * 64)]))
        result = ontology.verify_extraction(self.db, self.path, on='2026-12-09')
        self.assertEqual(result['text_sha256'], self.digest)
        self.assertEqual(result['text_sha256'], passages.inspect(self.path)['text_sha256'])
        self.assertEqual(len(self.spans), 4)
        self.assertEqual(len(passages.spans(self.path, heading='^\\d+ ')[1]), 3)
        self.assertEqual(self.rows(), [('-layout', 4, '2026-12-09'), ('-other', None, None), ('-raw', 3, '2026-12-09')])
        self.assertEqual([(r['arguments'], r['span_count']) for r in result['verified']], [('-layout', 4), ('-raw', 3)])

    def test_verify_without_date_sets_the_date_of_today_and_a_second_run_sets_the_new_date(self):
        ontology.load(self.db, dict(extractions=[self.extraction()]))
        ontology.verify_extraction(self.db, self.path)
        self.assertEqual(self.rows(), [('-layout', 4, date.today().isoformat())])
        ontology.verify_extraction(self.db, self.path, on='2027-01-02')
        self.assertEqual(self.rows(), [('-layout', 4, '2027-01-02')])

    def test_verify_stops_when_no_record_holds_the_digest_of_the_file(self):
        ontology.load(self.db, dict(extractions=[self.extraction(text_sha256='c' * 64)]))
        with self.assertRaisesRegex(ValueError, 'no extraction record holds the text_sha256 ' + self.digest):
            ontology.verify_extraction(self.db, self.path)
        with self.assertRaisesRegex(ValueError, 'records of the edition: .*' + 'c' * 64):
            ontology.verify_extraction(self.db, self.path, edition=self.edition)
        ontology.load(self.db, dict(extractions=[self.extraction(arguments='-raw')]))
        with self.assertRaisesRegex(ValueError, 'no extraction record of edition other'):
            ontology.verify_extraction(self.db, self.path, edition='other')
        for bad in ('2026-13-01', '9 December 2026', '20261209'):
            with self.subTest(on=bad), self.assertRaisesRegex(ValueError, 'is not a date YYYY-MM-DD'):
                ontology.verify_extraction(self.db, self.path, on=bad)
        self.assertEqual(self.rows(), [('-layout', None, None), ('-raw', None, None)])

    def test_verify_stops_on_a_record_with_a_heading_that_is_not_a_regular_expression(self):
        ontology.load(self.db, dict(extractions=[self.extraction(), self.extraction(arguments='-raw', heading='(')]))
        with self.assertRaisesRegex(ValueError, "extraction record .* -raw holds the heading expression '\\(', "
                                                'which is not a regular expression'):
            ontology.verify_extraction(self.db, self.path, on='2026-12-09')
        self.assertEqual(self.rows(), [('-layout', None, None), ('-raw', None, None)])
        self.db.commit()
        path = Path(self.tmp.name) / 'kb.sqlite3'
        target = sqlite3.connect(path)
        self.db.backup(target)
        target.close()
        done = subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'ontology.py'), '--db', str(path),
                               'verify-extraction', str(self.path), '--on', '2026-12-09'], capture_output=True, text=True)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertNotIn('Traceback', done.stderr)
        self.assertIn('is not a regular expression', json.loads(done.stderr)['error'])
        with sqlite3.connect(path) as stored:
            self.assertEqual(stored.execute('SELECT span_count,verified_on FROM src_extraction_record').fetchall(),
                             [(None, None), (None, None)])

    def test_verify_stops_on_a_table_without_the_columns(self):
        self.db.commit()
        self.db.executescript(OLD_EXTRACTION)
        with self.assertRaisesRegex(ValueError, 'run init first'):
            ontology.verify_extraction(self.db, self.path)
        self.assertIsNone(next(r for r in ontology.document_shares(self.db) if r['edition_id'] == self.edition)['spans'])

    def test_coverage_reports_the_span_share_and_the_passage_share_of_each_document(self):
        digests = [s['span_sha256'] for s in self.spans]
        ontology.load(self.db, dict(
            passages=[dict(passage_id=f'psg:v{n}', section_id=self.section, ordinal=20 + n, locator=f'v{n}',
                           span_sha256=digest) for n, digest in enumerate([digests[1], digests[1], digests[2]])],
            occurrences=[dict(passage_id='psg:v0', written_form='scope', language='en', start_offset=0, method='pattern')],
            extractions=[self.extraction()]))
        passages_of_edition = self.db.execute('SELECT count(*) FROM src_source_passage JOIN document_section USING(section_id) '
                                              'WHERE edition_id=?', (self.edition,)).fetchone()[0]

        def share():
            report = ontology.coverage(self.db)
            self.assertIn(report['status'], ('COVERED', 'PARTIAL'))
            return next(r for r in report['document_shares'] if r['edition_id'] == self.edition)

        before = share()
        self.assertEqual((before['spans'], before['span_share'], before['verified_on']), (None, None, None))
        self.assertEqual(before['spans_with_passage'], 2)
        self.assertEqual((before['passages'], before['passages_without_occurrence']),
                         (passages_of_edition, passages_of_edition - 1))
        self.assertEqual(before['passage_without_occurrence_share'],
                         round((passages_of_edition - 1) / passages_of_edition, 4))
        ontology.verify_extraction(self.db, self.path, on=AS_OF)
        after = share()
        self.assertEqual((after['spans'], after['spans_with_passage'], after['span_share'], after['verified_on']),
                         (4, 2, 0.5, AS_OF))
        documents = {r['document_id'] for r in ontology.coverage(self.db)['document_shares']}
        self.assertEqual(documents, {d for d, in self.db.execute(
            'SELECT DISTINCT document_id FROM src_source_passage JOIN document_section USING(section_id) '
            'JOIN document_edition USING(edition_id)')})

    def test_the_cli_sets_verified_on_in_the_database_file_and_coverage_prints_the_shares(self):
        ontology.load(self.db, dict(extractions=[self.extraction()]))
        self.db.commit()
        path = Path(self.tmp.name) / 'kb.sqlite3'
        target = sqlite3.connect(path)
        self.db.backup(target)
        target.close()
        run = lambda *args: subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'ontology.py'), '--db', str(path),  # noqa: E731
                                            '--as-of', AS_OF, *args], capture_output=True, text=True)
        done = run('verify-extraction', str(self.path), '--edition', self.edition, '--on', '2026-12-09')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)['verified'][0]['span_count'], 4)
        with sqlite3.connect(path) as stored:
            self.assertEqual(stored.execute('SELECT span_count,verified_on FROM src_extraction_record').fetchall(),
                             [(4, '2026-12-09')])
        done = run('coverage', '--defects', str(Path(self.tmp.name) / 'coverage.json'))
        self.assertEqual(done.returncode, 0, done.stderr)
        shares = next(r for r in json.loads(done.stdout)['document_shares'] if r['edition_id'] == self.edition)
        self.assertEqual((shares['spans'], shares['verified_on']), (4, '2026-12-09'))
        other = Path(self.tmp.name) / 'other.txt'
        other.write_text('1 Other\n')
        done = run('verify-extraction', str(other))
        self.assertEqual(done.returncode, 2)
        self.assertIn('no extraction record holds the text_sha256', json.loads(done.stderr)['error'])


class DefectFileTests(unittest.TestCase):
    """Point 28: each check writes every record of each defect list to a file and prints the counts."""

    def setUp(self):
        self.db = new_db()
        ontology.load(self.db, dict(
            entities=[dict(entity_id=f'ex:C{i:02}', kind='class') for i in range(60)],
            decisions=[decision(f'zebra bulk {i:02}', 'Part of an identifier.') for i in range(60)],
            forms=[dict(meaning_id=f'm{i:02}', written_form=f'the kind {i:02}', language='en', form_type='synonym')
                   for i in range(60)],
            meanings=[meaning(f'm{i:02}', f'ex:C{i:02}') for i in range(60)]))
        self.db.commit()

    def test_check_functions_return_every_record(self):
        closure = ontology.closure(self.db)
        self.assertEqual(closure['decision_without_review']['count'], 60)
        self.assertEqual(len(closure['decision_without_review']['items']), 60)
        shape = ontology.structure(self.db, ['ex:q'], ['ex:Top'])
        for name in ('class_without_superclass', 'entity_without_relation', 'class_outside_upper'):
            self.assertGreaterEqual(shape[name]['count'], 60, name)
            self.assertEqual(len(shape[name]['items']), shape[name]['count'], name)
        phrases = shape['review']['phrase_form']
        self.assertEqual((phrases['count'], len(phrases['items'])), (60, 60))

    def test_split_defects_moves_each_list_and_keeps_the_counts(self):
        counts, lists = ontology.split_defects(dict(
            status='OPEN', a=dict(count=2, items=[[1], [2]], upper=['ex:T']), views=dict(stale=['v']),
            review=dict(p=dict(count=1, items=[['x', 'en']]))))
        self.assertEqual(counts, dict(status='OPEN', a=dict(count=2, upper=['ex:T']), views=dict(stale=['v']),
                                      review=dict(p=dict(count=1))))
        self.assertEqual(lists, {'a': [[1], [2]], 'review.p': [['x', 'en']]})

    def test_the_cli_writes_every_record_to_the_file_and_prints_the_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'kb.sqlite3'
            target = sqlite3.connect(path)
            self.db.backup(target)
            target.close()
            # The command closure adds the record of the rule files of kb/triage.py: no rule file of the knowledge
            # base in this folder, and the generic rule file kb/triage_rules.json.
            rules = triage.read_rule_set(path, Path(tmp) / 'triage_rules.json')
            self.assertEqual((rules['file'], rules['generic_file']), (None, str(triage.RULES_FILE)))
            closure = dict(ontology.closure(self.db, rules.pop('rules')), triage_rules=rules)
            for check, expected in (('closure', closure), ('coverage', ontology.coverage(self.db)),
                                    ('structure', ontology.structure(self.db))):
                defects = Path(tmp) / 'out' / f'{check}.json'
                out = subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'ontology.py'), '--db', str(path),
                                      '--rules', str(Path(tmp) / 'triage_rules.json'), '--as-of', AS_OF, check,
                                      '--defects', str(defects)], capture_output=True, text=True)
                self.assertEqual(out.returncode, 0, out.stderr)
                printed = json.loads(out.stdout)
                written = json.loads(defects.read_text())
                self.assertEqual((written['check'], written['as_of']), (check, AS_OF))
                self.assertEqual(printed['defects_file'], str(defects))
                self.assertNotIn('"items"', out.stdout)
                counts, lists = ontology.split_defects(expected)
                self.assertEqual(written['lists'], json.loads(json.dumps(lists)))
                self.assertEqual({k: v for k, v in printed.items() if k not in ('defects_file', 'options')},
                                 json.loads(paths.dumps(counts)))
                for name, records in written['lists'].items():
                    head, _, tail = name.partition('.')
                    entry = printed[head][tail] if tail else printed[head]
                    self.assertEqual(entry['count'], len(records), name)
            self.assertEqual(len(json.loads((Path(tmp) / 'out' / 'closure.json').read_text())['lists']
                                 ['decision_without_review']), 60)


SKIP_LAYER = """
CREATE TABLE document_edition(edition_id TEXT, document_id TEXT);
CREATE TABLE document_section(section_id TEXT, edition_id TEXT);
CREATE TABLE src_source_passage(passage_id TEXT, section_id TEXT, span_sha256 TEXT);
CREATE TABLE kb_lexical_form(form_id TEXT, written_form TEXT, language TEXT);
CREATE TABLE kb_meaning_form(meaning_id TEXT, form_id TEXT);
CREATE TABLE kb_meaning(meaning_id TEXT, definition TEXT, passage_id TEXT, valid_until TEXT);
INSERT INTO document_edition VALUES('ed-a','doc-a'),('ed-b','doc-b');
INSERT INTO document_section VALUES('sec-a','ed-a'),('sec-b','ed-b');
INSERT INTO src_source_passage VALUES('psg:g','sec-a','aa'),('psg:t','sec-a','bb'),('psg:x','sec-a',NULL),
  ('psg:y','sec-a',NULL),('psg:other','sec-b',NULL);
INSERT INTO kb_meaning VALUES('m-found','First-order logic is used.','psg:t',NULL),
  ('m-changed','Second-order logic is used.','psg:t',NULL),
  ('m-unmapped','A default graph is unnamed.','psg:g',NULL),
  ('m-no-digest','A node under test.','psg:x',NULL),
  ('m-no-digest-2','Another node.','psg:y',NULL),
  ('m-empty','','psg:x',NULL),
  ('m-closed','A node under test.','psg:x','2000-01-01'),
  ('m-other-document','Not in the text.','psg:other',NULL),
  ('m-reference','A general reference.',NULL,NULL);
"""


def skip_layer():
    db = sqlite3.connect(':memory:')
    db.executescript(SKIP_LAYER)
    return db


class SkippedDefinitionTests(unittest.TestCase):
    """quote-check and support count the definitions of the document, the checked and the skipped definitions."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'g.html'
        self.path.write_text(GLOSSARY)

    def tearDown(self):
        self.tmp.cleanup()

    def test_quote_check_counts_the_skipped_definitions_with_their_cause(self):
        out = passages.quote_check(self.path, skip_layer(), {'t': 'psg:t'}, as_of=AS_OF)
        self.assertEqual(out['status'], 'PARTIAL')
        self.assertEqual(out['documents'], ['doc-a'])
        self.assertEqual((out['definitions'], out['checked'], out['skipped']), (5, 2, 3))
        self.assertEqual(out['skipped_by_cause'], dict(no_map_entry=1, no_digest=2))
        self.assertEqual(out['skipped_definitions'],
                         [dict(meaning_id='m-no-digest', passage_id='psg:x', cause='no_digest'),
                          dict(meaning_id='m-no-digest-2', passage_id='psg:y', cause='no_digest'),
                          dict(meaning_id='m-unmapped', passage_id='psg:g', cause='no_map_entry')])
        self.assertEqual((out['findings_count'], [r['meaning_id'] for r in out['findings']]), (1, ['m-changed']))

    def test_support_counts_each_current_meaning_of_the_document(self):
        out = passages.support(self.path, skip_layer(), {'t': 'psg:t'}, min_words=5, as_of=AS_OF)
        self.assertEqual(out['status'], 'PARTIAL')
        self.assertEqual((out['definitions'], out['checked'], out['skipped']), (6, 2, 4))
        self.assertEqual(out['skipped_by_cause'], dict(no_map_entry=1, no_digest=3))
        self.assertIn(dict(meaning_id='m-empty', passage_id='psg:x', cause='no_digest'), out['skipped_definitions'])
        self.assertEqual(out['findings'], [])
        short = passages.support(self.path, skip_layer(), {'t': 'psg:t'}, min_words=1000, as_of=AS_OF)
        self.assertEqual((short['findings_count'], [r['meaning_id'] for r in short['findings']]),
                         (2, ['m-changed', 'm-found']))
        self.assertEqual((short['checked'], short['skipped']), (2, 4))

    def test_a_map_with_a_span_for_each_cited_passage_gives_no_skip(self):
        db = skip_layer()
        db.execute("DELETE FROM kb_meaning WHERE passage_id IN ('psg:x','psg:y')")
        for check in (passages.quote_check, passages.support):
            out = check(self.path, db, {'t': 'psg:t', 'g': 'psg:g'}, as_of=AS_OF)
            self.assertEqual((out['status'], out['definitions'], out['checked'], out['skipped']),
                             ('ALL_CHECKED', 3, 3, 0), check.__name__)
            self.assertEqual(out['skipped_by_cause'], dict(no_map_entry=0, no_digest=0))
            self.assertEqual(out['skipped_definitions'], [])

    def test_a_map_key_that_is_no_span_key_of_the_file_checks_no_definition(self):
        out = passages.quote_check(self.path, skip_layer(), {'t': 'psg:t', 'absent': 'psg:g'}, as_of=AS_OF)
        self.assertEqual((out['checked'], out['skipped_by_cause']), (2, dict(no_map_entry=1, no_digest=2)))

    def test_the_document_option_names_the_document_of_an_empty_map(self):
        with self.assertRaisesRegex(ValueError, 'give --document ID'):
            passages.quote_check(self.path, skip_layer(), {}, as_of=AS_OF)
        for check, definitions in ((passages.quote_check, 5), (passages.support, 6)):
            out = check(self.path, skip_layer(), {}, as_of=AS_OF, document='doc-a')
            self.assertEqual((out['status'], out['documents'], out['definitions'], out['checked'], out['skipped']),
                             ('PARTIAL', ['doc-a'], definitions, 0, definitions), check.__name__)
        out = passages.quote_check(self.path, skip_layer(), {'t': 'psg:t'}, as_of=AS_OF, document='doc-b')
        self.assertEqual((out['definitions'], out['checked'], out['skipped_by_cause']),
                         (1, 0, dict(no_map_entry=0, no_digest=1)))
        with self.assertRaisesRegex(ValueError, "document 'doc-none' has no edition"):
            passages.quote_check(self.path, skip_layer(), {'t': 'psg:t'}, as_of=AS_OF, document='doc-none')

    def test_a_database_without_document_tables_takes_no_document_option(self):
        db = sqlite3.connect(':memory:')
        db.execute('CREATE TABLE kb_meaning(meaning_id TEXT, definition TEXT, passage_id TEXT, valid_until TEXT)')
        db.execute("INSERT INTO kb_meaning VALUES('m','Not in the text.','psg:g',NULL)")
        out = passages.quote_check(self.path, db, {'absent': 'psg:g'}, as_of=AS_OF)
        self.assertEqual((out['status'], out['documents'], out['skipped_by_cause']),
                         ('PARTIAL', [], dict(no_map_entry=1, no_digest=0)))
        with self.assertRaisesRegex(ValueError, 'no document tables'):
            passages.quote_check(self.path, db, {'t': 'psg:t'}, as_of=AS_OF, document='doc-a')

    def test_the_cli_prints_the_counts_and_the_status(self):
        path = Path(self.tmp.name) / 'kb.sqlite3'
        target = sqlite3.connect(path)
        skip_layer().backup(target)
        target.close()
        mapping = Path(self.tmp.name) / 'map.json'
        mapping.write_text(json.dumps({'t': 'psg:t'}))
        empty = Path(self.tmp.name) / 'empty.json'
        empty.write_text('{}')
        run = lambda *args: subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'passages.py'), *args,  # noqa: E731
                                            '--db', str(path), '--as-of', AS_OF], capture_output=True, text=True)
        for command, counts in (('quote-check', (5, 2, 3)), ('support', (6, 2, 4))):
            done = run(command, str(self.path), '--map', str(mapping))
            self.assertEqual(done.returncode, 0, done.stderr)
            out = json.loads(done.stdout)
            self.assertEqual(out['status'], 'PARTIAL', command)
            self.assertEqual((out['definitions'], out['checked'], out['skipped']), counts, command)
            self.assertEqual(sum(out['skipped_by_cause'].values()), out['skipped'], command)
            self.assertEqual(sorted(out['skipped_by_cause']), ['no_digest', 'no_map_entry'], command)
            done = run(command, str(self.path), '--map', str(empty), '--document', 'doc-a')
            self.assertEqual(done.returncode, 0, done.stderr)
            out = json.loads(done.stdout)
            self.assertEqual((out['status'], out['checked'], out['skipped']), ('PARTIAL', 0, counts[0]), command)
            done = run(command, str(self.path), '--map', str(empty))
            self.assertEqual(done.returncode, 2, command)
            self.assertIn('give --document ID', json.loads(done.stderr)['error'])


class CheckOptionTests(unittest.TestCase):
    """Point 19: structure, closure, coverage, support, quote-check and terms read their option values from
    checks.json; another value prints NONSTANDARD."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.db = self.folder / 'kb.sqlite3'
        self.checks = self.folder / 'checks.json'
        self.source = self.folder / 'g.html'
        self.source.write_text(GLOSSARY)
        self.map = self.folder / 'map.json'
        self.map.write_text(json.dumps({'t': 'psg:t'}))
        passages.use_checks(self.checks)

    def tearDown(self):
        passages.use_checks(None)
        self.tmp.cleanup()

    def store(self, layer):
        target = sqlite3.connect(self.db)
        layer.backup(target)
        target.close()

    def write_checks(self, **keys):
        self.checks.write_text(json.dumps(keys))

    def ontology(self, *args):
        out = subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'ontology.py'), '--db', str(self.db),
                              '--checks', str(self.checks), *args,
                              '--defects', str(self.folder / 'defects.json')], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def passages(self, command, *args, db=True):
        out = subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'passages.py'), '--checks', str(self.checks),
                              command, str(self.source),
                              *(('--db', str(self.db)) if db else ()), *args], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout), out.stderr

    def declaration_layer(self, facts):
        db = new_db()
        ontology.load(db, dict(
            entities=[dict(entity_id='ex:A', kind='class'), dict(entity_id='ex:Doc', kind='class'),
                      dict(entity_id='ex:declaredIn', kind='annotation_property'),
                      dict(entity_id='ex:note', kind='annotation_property')],
            facts=[dict(triple=list(f), object_kind='entity', passage_id=P3) for f in facts]))
        db.commit()
        return db

    def test_no_record_of_the_knowledge_base_adds_a_declaration_predicate(self):
        base = [('ex:A', 'ex:declaredIn', 'ex:Doc'), ('ex:A', 'ex:note', 'ex:Doc')]
        marked = base + [('ex:declaredIn', 'rdfs:subPropertyOf', 'rdfs:isDefinedBy'),
                         ('ex:note', 'rdfs:subPropertyOf', 'rdfs:isDefinedBy')]
        for facts in (base, marked):
            db = self.declaration_layer(facts)
            self.assertEqual([r[0] for r in db.execute('SELECT predicate FROM declaration_predicate ORDER BY 1')],
                             ['rdf:type', 'rdfs:isDefinedBy'])
            self.assertNotIn('ex:A', [r[0] for r in ontology.structure(db)['entity_without_relation']['items']])
            one = ontology.structure(db, ['ex:declaredIn'])['entity_without_relation']
            self.assertNotIn('ex:A', [r[0] for r in one['items']])
            both = ontology.structure(db, ['ex:declaredIn', 'ex:note'])['entity_without_relation']
            self.assertIn('ex:A', [r[0] for r in both['items']])

    def test_a_fact_of_the_knowledge_base_leaves_entity_without_relation_of_the_cli_unchanged(self):
        base = [('ex:A', 'ex:declaredIn', 'ex:Doc'), ('ex:A', 'ex:note', 'ex:Doc')]
        self.write_checks(as_of='2026-06-01', declaration=['ex:declaredIn'])
        self.store(self.declaration_layer(base))
        defects = self.folder / 'defects.json'
        before = self.ontology('structure')
        before_items = json.loads(defects.read_text())['lists']['entity_without_relation']
        self.store(self.declaration_layer(base + [('ex:note', 'rdfs:subPropertyOf', 'rdfs:isDefinedBy')]))
        after = self.ontology('structure')
        after_items = json.loads(defects.read_text())['lists']['entity_without_relation']
        self.assertEqual(before['options']['status'], 'STANDARD')
        self.assertEqual(after['options']['status'], 'STANDARD')
        self.assertEqual(before['entity_without_relation']['declarations'], ['ex:declaredIn'])
        self.assertEqual(after['entity_without_relation']['declarations'], ['ex:declaredIn'])
        for name in ('ex:A', 'ex:Doc'):
            self.assertNotIn(name, [r[0] for r in before_items])
            self.assertNotIn(name, [r[0] for r in after_items])

    def test_check_options_gives_the_values_of_checks_json(self):
        self.write_checks(as_of='2026-06-01', declaration=['ex:b', 'ex:a'], upper=['ex:Top'],
                          terms=dict(min_count=5), support=dict(min_words=40, min_share=0.5))
        given = dict.fromkeys(passages.OPTION_KEYS)
        values, record = passages.check_options(given)
        self.assertEqual(values, dict(as_of='2026-06-01', declaration=['ex:a', 'ex:b'], upper=['ex:Top'], min_count=5,
                                      min_words=40, min_share=0.5))
        self.assertEqual(record, dict(status='STANDARD', checks_file=str(self.checks.resolve()), values=values,
                                      nonstandard={}))

    def test_a_checks_json_without_a_key_gives_the_default_value(self):
        self.write_checks(as_of='2026-06-01')
        values, record = passages.check_options(dict.fromkeys(passages.OPTION_KEYS))
        self.assertEqual(values, dict(as_of='2026-06-01', declaration=[], upper=[], min_count=3, min_words=25,
                                      min_share=0.3))
        self.assertEqual(record['status'], 'STANDARD')
        self.write_checks(upper=[])
        values, record = passages.check_options(dict(as_of=None))
        self.assertEqual((values, record['status']), (dict(as_of=None), 'NONSTANDARD'))
        self.assertEqual(passages.check_options(dict(min_count=None))[1]['status'], 'STANDARD')

    def test_an_equal_value_of_the_command_line_is_standard(self):
        self.write_checks(as_of='2026-06-01', declaration=['ex:b', 'ex:a'], support=dict(min_share=0.5))
        record = passages.check_options(dict(as_of='2026-06-01', declaration=['ex:a', 'ex:b', 'ex:a'],
                                                      min_share=0.5, min_words=25))[1]
        self.assertEqual((record['status'], record['nonstandard']), ('STANDARD', {}))

    def test_another_value_is_nonstandard_with_both_values(self):
        self.write_checks(as_of='2026-06-01', declaration=['ex:a'], terms=dict(min_count=5))
        values, record = passages.check_options(dict(as_of='2026-05-31', declaration=['ex:a', 'ex:c'],
                                                              upper=None, min_count=3))
        self.assertEqual(values, dict(as_of='2026-05-31', declaration=['ex:a', 'ex:c'], upper=[], min_count=3))
        self.assertEqual(record['status'], 'NONSTANDARD')
        self.assertEqual(record['values'], values)
        self.assertEqual(record['nonstandard'], dict(as_of=dict(value='2026-05-31', checks='2026-06-01'),
                                                     declaration=dict(value=['ex:a', 'ex:c'], checks=['ex:a']),
                                                     min_count=dict(value=3, checks=5)))

    def test_a_folder_without_checks_json_is_nonstandard(self):
        values, record = passages.check_options(dict(as_of=None, declaration=None, min_words=None))
        self.assertEqual(values, dict(as_of=None, declaration=[], min_words=25))
        self.assertEqual(record, dict(status='NONSTANDARD', checks_file=str(passages.CHECKS_FILE), values=values,
                                      nonstandard={}))

    def test_a_value_of_another_type_stops_the_check(self):
        for keys, text in ((dict(as_of='2026-6-1'), 'not a date'),
                           (dict(as_of=AS_OF, declaration='ex:a'), 'key declaration is not a list of predicates'),
                           (dict(as_of=AS_OF, upper=['']), 'key upper is not a list of classes'),
                           (dict(as_of=AS_OF, terms=3), 'key terms is not a JSON object'),
                           (dict(as_of=AS_OF, terms=dict(min_count='3')), 'key min_count is not an integer'),
                           (dict(as_of=AS_OF, support=dict(min_words=True)), 'key min_words is not an integer'),
                           (dict(as_of=AS_OF, support=dict(min_share=2)), 'key min_share is not a number from 0 to 1')):
            self.write_checks(**keys)
            with self.assertRaisesRegex(ValueError, text):
                passages.check_options(dict.fromkeys(passages.OPTION_KEYS))
        self.checks.write_text('[]')
        with self.assertRaisesRegex(ValueError, 'not a JSON object'):
            passages.check_options(dict(as_of=None))
        self.write_checks(as_of=AS_OF)
        with self.assertRaisesRegex(ValueError, 'option min_share is not a number from 0 to 1'):
            passages.check_options(dict(min_share=1.5))

    def test_closure_coverage_and_structure_print_the_options_record(self):
        self.store(dated_layer())
        self.write_checks(as_of='2026-06-01', declaration=['ex:p'], upper=['ex:B'])
        for check in ('closure', 'coverage'):
            standard = self.ontology(check)
            self.assertEqual(standard['options'], dict(status='STANDARD', checks_file=str(self.checks.resolve()),
                                                       values=dict(as_of='2026-06-01'), nonstandard={}))
            other = self.ontology('--as-of', '2026-05-31', check)
            self.assertEqual(other['options']['status'], 'NONSTANDARD')
            self.assertEqual(other['options']['nonstandard'], dict(as_of=dict(value='2026-05-31', checks='2026-06-01')))
        standard = self.ontology('structure')
        self.assertEqual(standard['options']['status'], 'STANDARD')
        self.assertEqual(standard['options']['values'], dict(as_of='2026-06-01', declaration=['ex:p'], upper=['ex:B']))
        self.assertEqual(standard['class_outside_upper']['upper'], ['ex:B'])
        self.assertEqual(standard['entity_without_relation']['declarations'], ['ex:p'])
        self.assertEqual(self.ontology('structure', '--upper', 'ex:B', '--declaration', 'ex:p')['options']['status'],
                         'STANDARD')
        other = self.ontology('structure', '--upper', 'ex:A', '--declaration', 'ex:q')
        self.assertEqual(other['options']['status'], 'NONSTANDARD')
        self.assertEqual(other['options']['nonstandard'], dict(upper=dict(value=['ex:A'], checks=['ex:B']),
                                                               declaration=dict(value=['ex:q'], checks=['ex:p'])))
        self.assertEqual(other['class_outside_upper']['upper'], ['ex:A'])
        self.assertEqual(other['entity_without_relation']['declarations'], ['ex:q'])

    def test_the_options_record_does_not_change_the_status_of_the_check(self):
        self.store(dated_layer())
        self.write_checks(as_of='2026-06-01')
        standard = self.ontology('structure')
        other = self.ontology('--as-of', '2026-06-01', 'structure')
        self.checks.unlink()
        without_file = self.ontology('--as-of', '2026-06-01', 'structure')
        self.assertEqual(without_file['options'], dict(status='NONSTANDARD', checks_file=paths.stored(passages.CHECKS_FILE),
                                                       nonstandard={},
                                                       values=dict(as_of='2026-06-01', declaration=[], upper=[])))
        self.assertEqual(other['options']['status'], 'STANDARD')
        for result in (other, without_file):
            self.assertEqual({k: v for k, v in result.items() if k != 'options'},
                             {k: v for k, v in standard.items() if k != 'options'})

    def test_quote_check_and_support_read_checks_json(self):
        self.store(skip_layer())
        self.write_checks(as_of=AS_OF, support=dict(min_words=5))
        arguments = ('--map', str(self.map))
        quote, _ = self.passages('quote-check', *arguments)
        self.assertEqual(quote['options'], dict(status='STANDARD', checks_file=str(self.checks.resolve()),
                                                values=dict(as_of=AS_OF), nonstandard={}))
        self.assertEqual([r['meaning_id'] for r in quote['findings']], ['m-changed'])
        early, _ = self.passages('quote-check', *arguments, '--as-of', '1999-12-31')
        self.assertEqual(early['options']['status'], 'NONSTANDARD')
        self.assertEqual(early['options']['nonstandard'], dict(as_of=dict(value='1999-12-31', checks=AS_OF)))
        self.assertEqual(early['definitions'], quote['definitions'] + 1)
        support, _ = self.passages('support', *arguments)
        self.assertEqual(support['options']['status'], 'STANDARD')
        self.assertEqual(support['options']['values'], dict(as_of=AS_OF, min_words=5, min_share=0.3))
        self.assertEqual(support['findings'], [])
        short, _ = self.passages('support', *arguments, '--min-words', '1000', '--min-share', '0.3')
        self.assertEqual(short['options']['status'], 'NONSTANDARD')
        self.assertEqual(short['options']['nonstandard'], dict(min_words=dict(value=1000, checks=5)))
        self.assertEqual(short['findings_count'], 2)
        self.write_checks(as_of=AS_OF)
        default, _ = self.passages('support', *arguments)
        self.assertEqual(default['options']['values'], dict(as_of=AS_OF, min_words=25, min_share=0.3))
        self.assertEqual((default['options']['status'], default['findings_count']), ('STANDARD', 2))
        self.checks.unlink()
        without_file, _ = self.passages('support', *arguments, '--as-of', AS_OF)
        self.assertEqual((without_file['options']['status'], without_file['options']['checks_file']),
                         ('NONSTANDARD', str(passages.CHECKS_FILE)))

    def test_terms_reads_checks_json_and_prints_the_record_on_stderr(self):
        self.store(skip_layer())

        def run(*args, db=True):
            found, stderr = self.passages('terms', *args, db=db)
            lines = [json.loads(line) for line in stderr.splitlines() if line.startswith('{"options"')]
            self.assertEqual(len(lines), 1, stderr)
            self.assertIsInstance(found, list)
            return {t['term'] for t in found}, lines[0]['options']
        self.write_checks(as_of=AS_OF)
        found, options = run()
        self.assertIn('first-order logic', found)
        self.assertEqual(options, dict(status='STANDARD', checks_file=str(self.checks.resolve()),
                                       values=dict(min_count=3), nonstandard={}))
        self.write_checks(terms=dict(min_count=4))
        found, options = run()
        self.assertNotIn('first-order logic', found)
        self.assertEqual((options['status'], options['values']), ('STANDARD', dict(min_count=4)))
        found, options = run('--min-count', '3')
        self.assertIn('first-order logic', found)
        self.assertEqual((options['status'], options['nonstandard']),
                         ('NONSTANDARD', dict(min_count=dict(value=3, checks=4))))
        found, options = run(db=False)
        self.assertNotIn('first-order logic', found)
        self.assertEqual(options, dict(status='STANDARD', checks_file=str(self.checks.resolve()),
                                       values=dict(min_count=4), nonstandard={}))
        loaded, stderr = self.passages('terms', '--document', 'doc-a')
        self.assertEqual(list(loaded), ['candidates'])
        self.assertIn('"status": "STANDARD"', stderr)


GATE_CQ = """-- CQ: CQ-T-01
-- expect: [[0]]
SELECT count(*) FROM kb_fact WHERE origin='derived'

-- CQ: CQ-T-02
-- expect: [[0]]
SELECT count(*) FROM kb_fact WHERE origin='derived'

-- CQ: CQ-T-03
-- expect: [[1]]
SELECT 1
"""
GATE_QUESTIONS = """| ID | Level | Question |
|---|---|---|
| CQ-T-01 | L1 | Question one? |
| CQ-T-02 | L2 | Question two? |
"""


class GateFixture:
    """A folder with a database file, checks.json, one source file with its map, and a competency question file."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.db = self.folder / 'kb.sqlite3'
        self.out = self.folder / 'out'
        (self.folder / 'g.html').write_text(GLOSSARY)
        (self.folder / 'maps').mkdir()
        (self.folder / 'maps' / '_index.json').write_text(json.dumps(
            {'G': dict(root='SOURCE_DIR', file='g.html', format=None, heading=None)}))
        (self.folder / 'maps' / 'G.json').write_text(json.dumps({'g': P3}))
        (self.folder / 'cq.sql').write_text(GATE_CQ)
        (self.folder / 'questions.md').write_text(GATE_QUESTIONS)
        layer = new_db()
        ontology.load(layer, dict(
            entities=[dict(entity_id='ex:Node', kind='class'), dict(entity_id='ex:Part', kind='class'),
                      dict(entity_id='ex:n1', kind='individual')],
            meanings=[dict(meaning_id='mN', entity_id='ex:Node', domain_id='general', authority='domain_passage',
                           definition='A node under test.', passage_id=P3)],
            forms=[dict(meaning_id='mN', written_form='focus node', language='en', form_type='canonical')],
            facts=[dict(triple=['ex:Part', 'rdfs:subClassOf', 'ex:Node'], object_kind='entity', passage_id=P3),
                   dict(triple=['ex:n1', 'rdf:type', 'ex:Part'], object_kind='entity', passage_id=P3)]))
        layer.commit()
        self.run_id = reasoning.reason(layer, AS_OF)['run_id']
        target = sqlite3.connect(self.db)
        layer.backup(target)
        target.close()
        self.inputs = dict(cq_file=str(self.folder / 'cq.sql'), maps_index=str(self.folder / 'maps' / '_index.json'),
                           map_roots=dict(SOURCE_DIR=str(self.folder)))
        self.write_checks()
        passages.use_checks(self.folder / 'checks.json')

    def tearDown(self):
        passages.use_checks(None)
        self.tmp.cleanup()

    def write_checks(self, **change):
        keys = dict(as_of=AS_OF, declaration=['ex:declaredIn'], upper=[], support=dict(min_words=5, min_share=0.3),
                    cq=dict(questions=str(self.folder / 'questions.md')))
        keys.update(change)
        (self.folder / 'checks.json').write_text(json.dumps({k: v for k, v in keys.items() if v is not None}))

    def cli(self, *args):
        return subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'ontology.py'), '--db', str(self.db),
                               '--checks', str(self.folder / 'checks.json'), 'gate', '--out', str(self.out),
                               '--cq-file', self.inputs['cq_file'], '--maps-index', self.inputs['maps_index'],
                               '--map-root', f'SOURCE_DIR={self.folder}', *args],
                              capture_output=True, text=True, cwd=self.folder)


class GateTests(GateFixture, unittest.TestCase):
    """Point 6: command gate reads checks.json, runs the fixed check list and writes one JSON file with the sections
    source and derived."""

    def test_another_rule_file_gives_the_status_nonstandard(self):
        rules = self.folder / 'rules.json'
        rules.write_text(json.dumps(dict(rules=[])))
        out = ontology.gate(self.db, self.out, dict(self.inputs, rules=str(rules)))
        options = out['checks']['options']
        self.assertEqual(options['status'], 'NONSTANDARD')
        self.assertEqual(options['rules_file'], str(rules.resolve()))
        self.assertEqual(options['nonstandard']['rules_file'],
                         dict(value=str(rules.resolve()), standard=str(self.folder.resolve() / 'triage_rules.json')))

    def test_the_questions_of_another_date_name_the_conclusions_that_they_leave_out(self):
        self.assertIsNone(ontology.gate(self.db, self.out, self.inputs)['derived']['cq']['derived_facts'])
        self.write_checks(as_of='2031-01-01')
        passages.use_checks(self.folder / 'checks.json')
        note = ontology.gate(self.db, self.out, self.inputs)['derived']['cq']['derived_facts']
        self.assertEqual((note['run_as_of'], note['as_of']), (AS_OF, '2031-01-01'))
        self.assertGreater(note['count'], 0)
        self.assertIn('date of the run', note['reason'])

    def test_gate_writes_one_file_with_the_sections_source_and_derived(self):
        before = hashlib.sha256(self.db.read_bytes()).hexdigest()
        out = self.cli()
        self.assertEqual(out.returncode, 0, out.stderr)
        written = json.loads((self.out / 'gate.json').read_text())
        self.assertEqual(json.loads(out.stdout), written)
        self.assertEqual(sorted(written), ['checks', 'derived', 'oops', 'open_work', 'source'])
        self.assertEqual(sorted(written['source']),
                         ['closure', 'coverage', 'cq', 'lexicon', 'quote_check', 'structure', 'support'])
        self.assertEqual(sorted(written['derived']), ['check_owl', 'cq', 'reasoning_run', 'structure', 'violates'])
        self.assertEqual(written['derived']['violates'], 0)
        self.assertEqual(written['derived']['reasoning_run']['run_id'], self.run_id)
        checks_file = str((self.folder / 'checks.json').resolve())
        rules_file = str(self.folder.resolve() / 'triage_rules.json')
        self.assertEqual(written['checks']['options'], dict(
            status='STANDARD', checks_file=checks_file, generic_file='kb/checks.json',
            rules_file=rules_file, nonstandard={}))
        self.assertEqual(written['checks']['as_of'], AS_OF)
        self.assertEqual(hashlib.sha256(self.db.read_bytes()).hexdigest(), before)
        defects = json.loads((self.out / 'defects' / 'source.closure.json').read_text())
        self.assertEqual(defects['check'], 'source.closure')

    def test_the_gate_has_no_rebuild_check(self):
        out = ontology.gate(self.db, self.out, self.inputs)
        self.assertNotIn('rebuild', out['source'])
        self.assertFalse((self.out / 'defects' / 'source.rebuild.json').exists())
        generic = json.loads((ROOT / 'kb' / 'checks.json').read_text())
        self.assertNotIn('source.rebuild', [check['id'] for check in generic['checks']])
        self.assertFalse(hasattr(ontology, 'rebuild_check'))
        self.assertEqual(self.cli('--seed', str(self.folder / 'seed.json')).returncode, 2)

    def test_the_source_section_reads_no_derived_fact(self):
        out = ontology.gate(self.db, self.out, self.inputs)
        self.assertGreater(out['derived']['reasoning_run']['derived'], 0)
        self.assertEqual((out['source']['cq']['status'], out['source']['cq']['blocks']), ('PASS', 1))
        self.assertEqual((out['derived']['cq']['status'], out['derived']['cq']['blocks']), ('FAIL', 1))
        self.assertEqual(out['derived']['cq']['not_passed'], dict(count=1))
        self.assertEqual(json.loads((self.out / 'defects' / 'derived.cq.json').read_text())['lists']['not_passed'],
                         [['CQ-T-02', 'FAIL']])
        self.assertEqual(out['source']['cq']['no_level'], dict(count=1))
        db = sqlite3.connect(self.db)
        self.assertGreater(db.execute("SELECT count(*) FROM kb_fact WHERE origin='derived'").fetchone()[0], 0)
        db.close()

    def test_a_derived_domain_counts_as_present_and_an_absent_one_stays_a_gap(self):
        with closing(sqlite3.connect(self.db)) as db:
            fact = lambda s, p, o: dict(triple=[s, p, o], object_kind='entity', passage_id=P3)
            ontology.load(db, dict(entities=[dict(entity_id=f'ex:{k}', kind='object_property') for k in ('joins', 'bolts', 'alone')],
                                   facts=[fact('ex:joins', 'rdfs:domain', 'ex:Node'), fact('ex:joins', 'rdfs:range', 'ex:Node'),
                                          fact('ex:bolts', 'rdfs:subPropertyOf', 'ex:joins')]))
            reasoning.reason(db, AS_OF)
            db.commit()
        ontology.gate(self.db, self.out, self.inputs)
        lists = json.loads((self.out / 'defects' / 'source.structure.json').read_text())['lists']
        self.assertEqual((lists['property_without_domain'], lists['property_without_range']), ([['ex:alone']],) * 2)

    def test_the_oops_section_runs_each_pitfall_check_of_the_generic_file(self):
        out = ontology.gate(self.db, self.out, self.inputs)
        generic = json.loads((ROOT / 'kb' / 'checks.json').read_text())
        pitfalls = sorted(c['pitfall'] for c in generic['checks'] if c['kind'] == 'oops')
        oops = out['oops']
        information = sorted(c['pitfall'] for c in generic['checks'] if c.get('information'))
        self.assertEqual(sorted(oops['review']), information)
        defects = [p for p in pitfalls if p not in information]
        self.assertEqual(sorted(k for k in oops if k.startswith('P')), defects)
        self.assertEqual(oops['not_detectable'], list(generic['oops_not_detectable']))
        self.assertEqual(oops['status'], 'PASS' if all(not oops[p]['count'] for p in defects) else 'FAIL')
        self.assertEqual(oops['P02']['check'], 'oops.P02')
        lists = json.loads((self.out / 'defects' / 'oops.pitfalls.json').read_text())['lists']
        self.assertEqual(sorted(lists), sorted(defects + [f'review.{p}' for p in information]))

    def test_a_gate_that_checked_nothing_gives_no_pass(self):
        (self.folder / 'cq.sql').write_text('')
        (self.folder / 'maps' / '_index.json').write_text('{}')
        source = ontology.gate(self.db, self.out, self.inputs)['source']
        self.assertEqual((source['cq']['status'], source['cq']['information'], source['cq']['blocks']),
                         ('UNDETERMINED', 'INCOMPLETE', 0))
        self.assertIn('no question of this level was checked. Questions without a block (1): CQ-T-01.', source['cq']['reason'])
        for name in ('quote_check', 'support'):
            self.assertEqual((source[name]['status'], source[name]['reason']), (
                'UNDETERMINED', 'The map index names no document, so no definition was checked.'))
        self.assertEqual(ontology.gate_oops(None, dict(checks=[], oops_not_detectable=['P01'])), dict(
            status='UNDETERMINED', reason='The checks hold no check of kind oops, so no pitfall check ran.',
            not_detectable=['P01']))

    def test_a_question_that_no_block_or_level_covers_stands_beside_the_result(self):
        (self.folder / 'questions.md').write_text(GATE_QUESTIONS + '| CQ-T-04 | L1 | Question four? |\n| Q-5 | L1 | Five? |\n')
        expect = self.folder / 'expect.json'
        expect.write_text(json.dumps([dict(id='CQ-T-06'), dict(id='Q-5', accepted_absence='No source answers it.')]))
        (self.folder / 'cq.sql').write_text(GATE_CQ.replace('[[1]]', '[[2]]'))
        found = ontology.gate(self.db, self.out, dict(self.inputs, cq_expect=str(expect)))['source']['cq']
        self.assertEqual((found['status'], found['information']), ('PASS', 'INCOMPLETE'))
        self.assertIn('Blocks without a level (1): CQ-T-03. Questions without a block (2): CQ-T-04, CQ-T-06.', found['reason'])
        lists = json.loads((self.out / 'defects' / 'source.cq.json').read_text())['lists']
        self.assertEqual(lists, dict(not_passed=[], no_level=[['CQ-T-03', 'FAIL']], without_block=[['CQ-T-04'], ['CQ-T-06']],
                                     accepted_absence=[['Q-5', 'No source answers it.']]))

    def test_a_question_row_without_a_level_is_named(self):
        (self.folder / 'questions.md').write_text(
            '| ID | Title |\n|---|---|\n| S005 | RDF Schema |\n\n' + GATE_QUESTIONS + '| CQ-T-03 | | Three? |\n| CQ-T-07 | | Seven? |\n'
            '| CQ-T-08 | open | Eight? |\n\n| ID | Level | Question |\n|---|---|---|\n| CQ-T-09 | l1 | Nine? |\n')
        found = ontology.gate(self.db, self.out, self.inputs)['source']['cq']
        self.assertEqual(found['information'], 'INCOMPLETE')
        self.assertIn('Blocks without a level (1): CQ-T-03. Questions without a block (3): CQ-T-07, CQ-T-08, CQ-T-09.', found['reason'])

    def test_a_gate_with_a_block_for_each_question_names_nothing_missing(self):
        (self.folder / 'questions.md').write_text(GATE_QUESTIONS + '| CQ-T-03 | L1 | Question three? |\n')
        found = ontology.gate(self.db, self.out, self.inputs)['source']['cq']
        self.assertEqual((found['status'], found['blocks']), ('PASS', 2))
        self.assertTrue({'information', 'reason'}.isdisjoint(found))

    def test_the_expectation_file_gives_the_level_of_a_question_that_the_questions_file_lacks(self):
        expect = self.folder / 'expect.json'
        expect.write_text(json.dumps([dict(id='CQ-T-03', level='L1'), dict(id='CQ-T-02', level='L2'),
                                      dict(id='CQ-T-09')]))
        out = ontology.gate(self.db, self.out, dict(self.inputs, cq_expect=str(expect)))
        self.assertEqual((out['source']['cq']['status'], out['source']['cq']['blocks']), ('PASS', 2))
        self.assertEqual(out['source']['cq']['no_level'], dict(count=0))
        self.assertEqual(out['derived']['cq']['blocks'], 1)

    def test_each_section_holds_its_own_structure_sets(self):
        out = ontology.gate(self.db, self.out, self.inputs)
        source, derived = out['source']['structure'], out['derived']['structure']
        for name in ontology.SOURCE_STRUCTURE:
            self.assertIn(name, source)
            self.assertNotIn(name, derived)
        for name in ontology.DERIVED_STRUCTURE:
            self.assertIn(name, derived)
            self.assertNotIn(name, source)
        self.assertEqual(source['declaration_without_isdefinedby']['count'], 1)
        self.assertEqual(source['status'], 'INCOMPLETE')
        self.assertNotIn('class_without_superclass', source)
        self.assertNotIn('class_outside_upper', source)
        self.assertIsNone(out['open_work']['class_outside_upper']['count'])
        self.assertIn('class_without_superclass', out['open_work'])
        self.write_checks(declaration=[], upper=['ex:Node'])
        out = ontology.gate(self.db, self.out, self.inputs)
        self.assertEqual(out['open_work']['class_outside_upper']['count'], 0)
        self.assertIsNone(out['source']['structure']['declaration_without_isdefinedby']['count'])

    def test_quote_check_and_support_report_the_denominators_of_each_document(self):
        out = ontology.gate(self.db, self.out, self.inputs)
        for name in ('quote_check', 'support'):
            check = out['source'][name]
            self.assertEqual(check['documents']['G']['status'], 'ALL_CHECKED', name)
            self.assertEqual((check['definitions'], check['checked'], check['skipped'], check['errors']), (1, 1, 0, 0))
            self.assertEqual(check['skipped_definitions'], dict(count=0))
        self.assertEqual(out['source']['quote_check']['findings'], dict(count=0))

    def test_coverage_reports_the_shares_and_the_verified_extraction_records(self):
        out = ontology.gate(self.db, self.out, self.inputs)
        coverage = out['source']['coverage']
        self.assertIn('document_shares', coverage)
        self.assertIn('document_without_extraction', coverage)
        db = sqlite3.connect(self.db)
        editions = db.execute('SELECT count(*) FROM document_edition').fetchone()[0]
        db.close()
        self.assertEqual(coverage['verified_extraction'], dict(verified=0, editions=editions))

    def add_document(self, passage_ids):
        """A second document doc-h with one section, the passages of passage_ids and one meaning per passage."""
        db = sqlite3.connect(self.db)
        db.execute('PRAGMA foreign_keys=ON')
        with db:
            db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES ('doc-h','Test','Document H')")
            db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES ('ed-h','doc-h','1','test','https://example.org/h')")
            db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES ('sec-h','ed-h','Section 1')")
            for ordinal, passage in enumerate(passage_ids):
                db.execute('INSERT INTO src_source_passage(passage_id,section_id,ordinal,locator) VALUES (?,?,?,?)',
                           (passage, 'sec-h', ordinal, f'L{ordinal}'))
            ontology.load(db, dict(
                entities=[dict(entity_id=f'ex:H{i}', kind='class') for i in range(len(passage_ids))],
                meanings=[dict(meaning_id=f'mH{i}', entity_id=f'ex:H{i}', domain_id='general',
                               authority='domain_passage', definition=f'A class H{i} under test.', passage_id=p)
                          for i, p in enumerate(passage_ids)]))
        db.close()
        index = json.loads((self.folder / 'maps' / '_index.json').read_text())
        index['H'] = dict(root='SOURCE_DIR', file='g.html', format=None, heading=None)
        (self.folder / 'maps' / '_index.json').write_text(json.dumps(index))
        (self.folder / 'maps' / 'H.json').write_text(json.dumps({}))

    def test_a_document_whose_map_names_no_passage_enters_the_denominators(self):
        self.add_document(['psg:H:1', 'psg:H:2'])
        out = ontology.gate(self.db, self.out, self.inputs)
        for name in ('quote_check', 'support'):
            check = out['source'][name]
            self.assertEqual(check['documents']['H'], dict(
                status='PARTIAL', documents=['doc-h'], definitions=2, checked=0, skipped=2,
                skipped_by_cause=dict(no_map_entry=0, no_digest=2), findings_count=0), name)
            self.assertEqual(check['documents']['G']['definitions'], 1, name)
            self.assertEqual((check['definitions'], check['checked'], check['skipped'], check['errors']), (3, 1, 2, 0))
            self.assertEqual(check['status'], 'PARTIAL')

    def test_passages_of_one_prefix_in_several_documents_give_an_error_of_the_entry(self):
        self.add_document(['psg:H:1'])
        db = sqlite3.connect(self.db)
        with db:
            db.execute("INSERT INTO src_source_passage(passage_id,section_id,ordinal,locator) "
                       "SELECT 'psg:H:9',section_id,99,'L99' FROM src_source_passage WHERE passage_id=?", (P3,))
        db.close()
        out = ontology.gate(self.db, self.out, self.inputs)
        for name in ('quote_check', 'support'):
            check = out['source'][name]
            self.assertEqual(check['documents']['H']['status'], 'ERROR', name)
            self.assertIn('several documents', check['documents']['H']['error'])
            self.assertEqual(check['documents']['G']['status'], 'ALL_CHECKED', name)
            self.assertEqual(check['errors'], 1)

    def test_an_error_of_one_check_leaves_the_other_checks(self):
        self.inputs = dict(cq_file=self.inputs['cq_file'])
        out = ontology.gate(self.db, self.out, self.inputs)
        for name in ('quote_check', 'support'):
            self.assertEqual(out['source'][name]['status'], 'ERROR')
            self.assertIn('no map index', out['source'][name]['error'])
        self.assertIn(out['source']['closure']['status'], ('CLOSED', 'OPEN'))
        self.assertIn('unresolved_occurrence', out['source']['closure'])

    def test_gate_takes_no_option_and_needs_checks_json(self):
        out = self.cli('--declaration', 'ex:p')
        self.assertEqual(out.returncode, 2)
        out = subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'ontology.py'), '--db', str(self.db),
                              '--checks', str(self.folder / 'checks.json'), '--as-of', AS_OF, 'gate',
                              '--out', str(self.out)], capture_output=True, text=True, cwd=self.folder)
        self.assertEqual(out.returncode, 2)
        self.assertIn('gate takes no option', out.stderr)
        (self.folder / 'checks.json').unlink()
        out = self.cli()
        self.assertEqual(out.returncode, 2)
        self.assertIn('gate needs checks.json', out.stderr)
        self.assertFalse((self.out / 'gate.json').exists())


class ExportLoadTests(GateFixture, unittest.TestCase):
    """export-records and load: the records of a small fixture database, loaded into a new database with the same
    statement layer, give the same rows."""

    def test_export_and_load_give_the_same_rows(self):
        source = sqlite3.connect(':memory:')
        stored = sqlite3.connect(self.db)
        stored.backup(source)
        stored.close()
        with source:
            reasoning.clear_derived(source)
        records, occurrences = ontology.export_records(source)
        self.assertGreater(len(records['meanings']), 0)
        new = new_db()
        with new:
            ontology.load(new, records)
            ontology.load(new, occurrences)
        self.assertEqual(ontology.table_digests(new), ontology.table_digests(source))
        self.assertEqual(ontology.rows_digest(new), ontology.rows_digest(source))
        self.assertEqual(ontology.export_records(new), (records, occurrences))
        with source:
            source.execute("INSERT INTO hist_record_withdrawal(withdrawal_id,table_name,record,reason,withdrawn_on) "
                           "VALUES ('w1','src_entity_occurrence','{}','test','2026-12-01')")
        self.assertNotEqual(ontology.rows_digest(new), ontology.rows_digest(source))
        new.close()
        source.close()


class TwoNamesTests(unittest.TestCase):
    """Point 10: structure lists each entity whose current meanings hold two or more names (forms of the language zxx
    with a colon and different normalized strings)."""

    def setUp(self):
        self.db = new_db()
        ontology.load(self.db, dict(
            entities=[dict(entity_id='ex:closed', kind='individual'), dict(entity_id='ex:List', kind='class')],
            meanings=[meaning('mC', 'ex:closed'), meaning('mL', 'ex:List')],
            forms=[dict(meaning_id='mC', written_form='closed shape', language='en', form_type='canonical'),
                   dict(meaning_id='mC', written_form='ex:closed', language='zxx', form_type='variant'),
                   dict(meaning_id='mC', written_form='ex:ignoredProperties', language='zxx', form_type='synonym'),
                   dict(meaning_id='mL', written_form='list: a sequence', language='en', form_type='canonical'),
                   dict(meaning_id='mL', written_form='ex:List', language='zxx', form_type='variant'),
                   dict(meaning_id='mL', written_form='List', language='zxx', form_type='synonym')]))
        self.db.commit()

    def test_structure_lists_an_entity_with_two_names(self):
        out = ontology.structure(self.db)
        self.assertEqual(out['entity_with_two_names'],
                         dict(count=1, items=[['ex:closed', 2, 'ex:closed | ex:ignoredProperties']]))
        self.assertEqual(out['status'], 'INCOMPLETE')

    def test_one_name_in_two_meanings_of_an_entity_is_one_name(self):
        ontology.load(self.db, dict(
            meanings=[dict(meaning('mL2', 'ex:List'), definition='e')],
            forms=[dict(meaning_id='mL2', written_form='ex:List', language='zxx', form_type='variant')]))
        self.assertEqual([r[0] for r in ontology.structure(self.db)['entity_with_two_names']['items']], ['ex:closed'])

    def test_the_set_reads_the_meanings_that_are_current_at_the_as_of_date(self):
        with self.db:
            self.db.execute("UPDATE kb_meaning SET valid_until='2026-12-01' WHERE meaning_id='mC'")
        self.assertEqual(ontology.structure(self.db)['entity_with_two_names']['count'], 0)
        ontology.use_as_of(self.db, '2026-11-30')
        self.assertEqual(ontology.structure(self.db)['entity_with_two_names']['count'], 1)


DEFECTS = json.loads((ROOT / 'tests' / 'fixtures' / 'ontology_defects.json').read_text())
DEFECT_CLASSES = ['wrong inverse', 'one entity for two things', 'citation to a listing span',
                  'bulk decision on a gold term']


class SeededDefectTests(GateFixture, unittest.TestCase):
    """Point 10: tests/fixtures/ontology_defects.json holds one record per defect class, and gate reports each
    record."""

    def setUp(self):
        super().setUp()
        source = DEFECTS['source']
        (self.folder / source['file']).write_text(source['text'])
        index = json.loads((self.folder / 'maps' / '_index.json').read_text())
        index[source['id']] = dict(root='SOURCE_DIR', file=source['file'], format=None, heading=None)
        (self.folder / 'maps' / '_index.json').write_text(json.dumps(index))
        (self.folder / 'maps' / f"{source['id']}.json").write_text(json.dumps(source['map']))

    def seed(self):
        db = sqlite3.connect(self.db)
        db.execute('PRAGMA foreign_keys=ON')
        with db:
            for record in DEFECTS['records']:
                ontology.load(db, record['load'])
        db.close()

    def reported(self):
        """Run gate. Result: the classes of the fixture records that gate reports. gate reports a record when each
        list of the key gate of the record holds the record of that key: the count of the list in gate.json is above
        0, and the defect file of the check holds the record. A record that is a JSON object matches a list record
        that holds each of its keys with the same value."""
        out = ontology.gate(self.db, self.out, self.inputs)
        found = []
        for record in DEFECTS['records']:
            hits = []
            for expected in record['gate']:
                check = out[expected['section']][expected['check']]
                entry = check[expected['list']]
                name = f"{expected['section']}.{expected['check']}"
                self.assertEqual(check['defects_file'], str(self.out / 'defects' / f'{name}.json'))
                rows = json.loads((self.out / 'defects' / f'{name}.json').read_text())['lists'][expected['list']]
                self.assertEqual(entry['count'], len(rows))
                wanted = expected['record']
                if isinstance(wanted, dict):
                    hits.append(any(all(row.get(k) == v for k, v in wanted.items()) for row in rows))
                else:
                    hits.append(wanted in rows)
            if all(hits):
                found.append(record['class'])
        return found

    def test_the_fixture_holds_one_record_per_defect_class(self):
        self.assertEqual([r['class'] for r in DEFECTS['records']], DEFECT_CLASSES)
        for record in DEFECTS['records']:
            self.assertTrue(record['load'] and record['gate'], record['class'])

    def test_gate_reports_each_seeded_defect_record(self):
        self.assertEqual(self.reported(), [])
        self.seed()
        self.assertEqual(self.reported(), DEFECT_CLASSES)

    def test_the_cli_writes_each_seeded_defect_record_to_the_defect_files(self):
        self.seed()
        out = self.cli()
        self.assertEqual(out.returncode, 0, out.stderr)
        written = json.loads(out.stdout)
        for record in DEFECTS['records']:
            for expected in record['gate']:
                check = written[expected['section']][expected['check']]
                self.assertGreater(check[expected['list']]['count'], 0, record['class'])
                self.assertNotIn('items', check[expected['list']])
                self.assertTrue((self.folder / check['defects_file']).is_file())

    def test_gate_reports_a_seeded_defect_record_that_is_current_at_the_key_as_of(self):
        self.seed()
        db = sqlite3.connect(self.db)
        with db:
            for record in DEFECTS['records']:
                close = record.get('close')
                if close:
                    changed = db.execute(f"UPDATE {close['table']} SET valid_until='2026-12-01' "
                                         f"WHERE {close['column']}=?", (close['value'],)).rowcount
                    self.assertEqual(changed, 1, record['class'])
        db.close()
        self.write_checks(as_of='2026-12-07')
        self.assertEqual(self.reported(), ['bulk decision on a gold term'])
        self.write_checks(as_of='2026-11-30')
        self.assertEqual(self.reported(), DEFECT_CLASSES)


if __name__ == '__main__':
    unittest.main()
