"""Ontology layer, iteration 4: own key of form_decision and the upgrade of a layer with the key form_id."""
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
sys.path.insert(0, str(ROOT / 'tests'))

import ontology  # noqa: E402
import passages  # noqa: E402
from test_ontology import AS_OF, P3, new_db  # noqa: E402
from test_passages import GLOSSARY  # noqa: E402

# Tables of the layer before schema version 5 (kb/ontology.sql at commit 28837a5).
OLD_TABLES = """
DROP TABLE triage_assignment;
DROP TABLE form_decision;
CREATE TABLE form_decision(
  form_id TEXT PRIMARY KEY REFERENCES lexical_form,
  decision TEXT NOT NULL CHECK(decision IN ('not_a_term','out_of_scope')),
  reason TEXT NOT NULL);
CREATE TABLE triage_assignment(
  form_id TEXT PRIMARY KEY REFERENCES form_decision,
  triage_rule_id TEXT NOT NULL REFERENCES triage_rule);
PRAGMA user_version=4;
"""
NO_MEANING = ('SELECT count(*) FROM lexical_form f WHERE NOT EXISTS('
              'SELECT 1 FROM meaning_form mf WHERE mf.form_id=f.form_id)')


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
        triage_rules=[dict(triage_rule_id='tr:label', test='label of document metadata', decision='not_a_term')],
        occurrences=[dict(passage_id=P3, written_form='xsd:strings', language='zxx', start_offset=1, end_offset=12,
                          method='pattern'),
                     dict(passage_id=P3, written_form='parameter declaration', language='en', start_offset=20,
                          end_offset=41, method='pattern', meaning_id='mP')],
        candidates=[dict(document_id=document(db), term='test suite', count=4),
                    dict(document_id=document(db), term='graph pattern', count=9)]))
    db.commit()
    db.executescript(OLD_TABLES)
    decisions = [('Test Suite', 'en', 'not_a_term', 'Label of a section heading.', 'tr:label'),
                 ('Test suite', 'en', 'not_a_term', 'Label of document metadata.', None),
                 ('ISO 15836-1:2017', 'en', 'out_of_scope', 'Key of a cited document.', None),
                 ('xsd:strings', 'zxx', 'not_a_term', 'Misspelled prefixed name.', None),
                 ('parameter declaration', 'en', 'not_a_term', 'Token of a grammar production.', None)]
    with db:
        for written, language, decision, reason, rule in decisions:
            fid = ontology.form_id(written, language)
            ontology.insert(db, 'lexical_form', (fid, written, language, ontology.normalize(written)))
            db.execute('INSERT INTO form_decision VALUES (?,?,?)', (fid, decision, reason))
            if rule:
                db.execute('INSERT INTO triage_assignment VALUES (?,?)', (fid, rule))
    return db, decisions


class DecisionKeyTests(unittest.TestCase):
    def setUp(self):
        self.db = new_db()
        self.document = document(self.db)

    def test_form_decision_has_its_own_key_and_user_version_5(self):
        key = [r[1] for r in sorted(self.db.execute('PRAGMA table_info(form_decision)'), key=lambda r: r[5]) if r[5]]
        self.assertEqual(tuple(key), ontology.DECISION_KEY)
        self.assertEqual(key[:3], ['document_id', 'normalized', 'language'])
        candidate = [r[1] for r in sorted(self.db.execute('PRAGMA table_info(term_candidate)'), key=lambda r: r[5]) if r[5]]
        self.assertEqual(candidate, key[:3])
        self.assertNotIn('form_id', [r[1] for r in self.db.execute('PRAGMA table_info(triage_assignment)')])
        self.assertEqual(self.db.execute('PRAGMA user_version').fetchone()[0], ontology.SCHEMA_VERSION)
        self.assertEqual(ontology.SCHEMA_VERSION, 5)

    def test_a_decision_writes_no_lexical_form(self):
        forms = self.db.execute('SELECT count(*) FROM lexical_form').fetchone()[0]
        ontology.load(self.db, dict(decisions=[dict(written_form='The  Method', language='en', decision='not_a_term',
                                                    reason='A phrase.')]))
        self.assertEqual(self.db.execute('SELECT count(*) FROM lexical_form').fetchone()[0], forms)
        self.assertEqual(self.db.execute('SELECT * FROM form_decision').fetchall(),
                         [('', 'the method', 'en', 'The  Method', 'not_a_term', 'A phrase.')])
        with self.assertRaises(sqlite3.IntegrityError):
            ontology.load(self.db, dict(decisions=[dict(written_form='The  Method', language='en', decision='not_a_term',
                                                        reason='Another reason.')]))

    def test_a_decision_of_one_document_decides_the_candidate_of_that_document_only(self):
        other = self.db.execute('SELECT document_id FROM source_document WHERE document_id<>? ORDER BY 1',
                                (self.document,)).fetchone()[0]
        ontology.load(self.db, dict(candidates=[dict(document_id=self.document, term='graph pattern', count=9),
                                                dict(document_id=other, term='graph pattern', count=3)]))
        ontology.load(self.db, dict(decisions=[dict(document_id=self.document, written_form='graph pattern', language='en',
                                                    decision='out_of_scope', reason='Outside the scope.')]))
        self.assertEqual([r[0] for r in ontology.closure(self.db)['untriaged_candidate']['items']], [other])
        ontology.load(self.db, dict(decisions=[dict(written_form='Graph pattern', language='en', decision='out_of_scope',
                                                    reason='Outside the scope.')]))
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

    def test_export_withdraw_screen_and_exclusion_use_the_decision_key(self):
        records = dict(
            triage_rules=[dict(triage_rule_id='tr:noise', test='noise url', decision='not_a_term')],
            decisions=[dict(written_form='Zebra node', language='en', decision='not_a_term', reason='URL part.',
                            triage_rule_id='tr:noise'),
                       dict(document_id=self.document, written_form='zebra node', language='en', decision='not_a_term',
                            reason='A phrase.')])
        ontology.load(self.db, records)
        exported = ontology.export_records(self.db)[0]
        self.assertEqual(exported['decisions'], [
            dict(written_form='Zebra node', language='en', decision='not_a_term', reason='URL part.',
                 triage_rule_id='tr:noise'),
            dict(written_form='zebra node', language='en', document_id=self.document, decision='not_a_term',
                 reason='A phrase.')])
        copy = new_db()
        ontology.load(copy, exported)
        self.assertEqual(copy.execute('SELECT * FROM form_decision ORDER BY 1,2,3,4').fetchall(),
                         self.db.execute('SELECT * FROM form_decision ORDER BY 1,2,3,4').fetchall())
        self.assertEqual(ontology.triage_sample(self.db, 'tr:noise', 5, 's')['sample'], ['zebra node'])
        report = ontology.screen(self.db, ['zebra'])
        self.assertEqual(sorted({r[0] for r in report['items']}), ['form_decision'])
        self.assertEqual(report['count'], 2)
        self.assertNotIn('zebra', json.dumps(report).casefold())
        with self.assertRaisesRegex(ValueError, 'form decision'):
            ontology.load(self.db, dict(exclusions=[dict(written_form='zebra node', decision='protected', reason='r')]))
        result = ontology.withdraw(self.db, dict(reason='Protected string.', date=AS_OF, decisions=[
            dict(written_form='Zebra node', language='en', protected=True)]))
        self.assertEqual(result['removed'], {'triage_assignment': 1, 'form_decision': 1})
        self.assertEqual(self.db.execute('SELECT document_id FROM form_decision').fetchall(), [(self.document,)])
        stored = ' '.join(r[0] for r in self.db.execute("SELECT record FROM record_withdrawal"))
        self.assertNotIn('zebra', stored.casefold())
        self.assertIn('sha256:' + ontology.term_digest('zebra node'), stored)

    def test_terms_leaves_out_a_string_with_a_decision(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'g.html'
            path.write_text(GLOSSARY)
            self.assertIn('focus node', {t['term'] for t in passages.terms(path, db=self.db)})
            ontology.load(self.db, dict(decisions=[dict(written_form='Focus node', language='en', decision='not_a_term',
                                                        reason='r')]))
            self.assertNotIn('focus node', {t['term'] for t in passages.terms(path, db=self.db)})

    def test_terms_applies_a_decision_with_a_document_to_that_document_only(self):
        other = 'doc:other'
        self.db.execute("INSERT INTO source_document VALUES (?,'issuer','title')", (other,))
        ontology.load(self.db, dict(decisions=[
            dict(document_id=other, written_form='Focus node', language='en', decision='not_a_term', reason='r'),
            dict(written_form='Default graph', language='zxx', decision='not_a_term', reason='r')]))

        def found(document=None):
            return {t['term'].casefold() for t in passages.terms(path, db=self.db, document=document)}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'g.html'
            path.write_text(GLOSSARY)
            self.assertIn('focus node', found())
            self.assertIn('focus node', found(self.document))
            self.assertNotIn('focus node', found(other))
            # A decision in another language leaves the term of language 'en'.
            self.assertIn('default graph', found())

    def test_untriaged_candidate_matches_the_language_of_the_decision(self):
        ontology.load(self.db, dict(candidates=[dict(document_id=self.document, term='zebra node', count=4)],
                                    decisions=[dict(written_form='zebra node', language='zxx', decision='not_a_term',
                                                    reason='r')]))
        self.assertEqual(self.db.execute('SELECT normalized,language FROM untriaged_candidate').fetchall(),
                         [('zebra node', 'en')])
        ontology.load(self.db, dict(decisions=[dict(written_form='zebra node', language='en', decision='not_a_term',
                                                    reason='r')]))
        self.assertEqual(self.db.execute('SELECT count(*) FROM untriaged_candidate').fetchone()[0], 0)


class DecisionUpgradeTests(unittest.TestCase):
    def test_upgrade_moves_each_decision_and_leaves_the_forms_of_meanings(self):
        db, decisions = old_layer()
        self.assertTrue(ontology.decision_key_is_old(db))
        self.assertEqual(db.execute(NO_MEANING).fetchone()[0], 4)
        forms = db.execute('SELECT count(*) FROM lexical_form').fetchone()[0]
        occurrences = db.execute('SELECT count(*) FROM entity_occurrence').fetchone()[0]
        result = ontology.create(db)
        self.assertEqual(result, dict(form_decision_before=5, form_decision_after=5, triage_assignment=1,
                                      lexical_form_before=forms, lexical_form_after=forms - 4, lexical_form_removed=4,
                                      entity_occurrence_withdrawn=1))
        self.assertEqual(sorted(db.execute('SELECT written_form,language,decision,reason,(SELECT triage_rule_id '
                                           'FROM triage_assignment a WHERE a.document_id=d.document_id AND '
                                           'a.normalized=d.normalized AND a.language=d.language AND '
                                           'a.written_form=d.written_form) FROM form_decision d').fetchall()),
                         sorted(decisions))
        self.assertEqual(db.execute("SELECT DISTINCT document_id FROM form_decision").fetchall(), [('',)])
        self.assertEqual(db.execute("SELECT normalized FROM form_decision WHERE written_form='Test Suite'").fetchone()[0],
                         'test suite')
        self.assertEqual(db.execute(NO_MEANING).fetchone()[0], 0)
        self.assertEqual(db.execute("SELECT count(*) FROM lexical_form WHERE written_form='parameter declaration'").fetchone()[0], 1)
        self.assertEqual(db.execute('SELECT count(*) FROM entity_occurrence').fetchone()[0], occurrences - 1)
        table, record, reason = db.execute('SELECT table_name,record,reason FROM record_withdrawal').fetchone()
        self.assertEqual((table, reason), ('entity_occurrence', ontology.MIGRATION_REASON))
        self.assertEqual((json.loads(record)['written_form'], json.loads(record)['language']), ('xsd:strings', 'zxx'))
        self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 5)
        self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
        report = ontology.closure(db)
        self.assertEqual([r[1] for r in report['untriaged_candidate']['items']], ['graph pattern'])
        self.assertEqual(report['unresolved_occurrence']['count'], 0)
        self.assertEqual(report['triage_rule_unchecked']['items'], [['tr:label', None, None, 1]])

    def test_upgrade_runs_once_and_an_export_before_it_stops(self):
        db, _ = old_layer()
        with self.assertRaisesRegex(ValueError, 'run init first'):
            ontology.export_records(db)
        with self.assertRaisesRegex(ValueError, 'run init first'):
            ontology.triage_sample(db, 'tr:label', 5, 's')
        self.assertEqual(ontology.screen(db, ['grammar production'])['items'],
                         [['form_decision', ontology.form_id('parameter declaration', 'en'), 'reason', 0]])
        self.assertIsNotNone(ontology.create(db))
        rows = db.execute('SELECT * FROM form_decision ORDER BY 1,2,3,4').fetchall()
        withdrawals = db.execute('SELECT count(*) FROM record_withdrawal').fetchone()[0]
        self.assertIsNone(ontology.create(db))
        self.assertIn('form_decision_upgrade', ontology.migrate(old_layer()[0]))
        self.assertNotIn('form_decision_upgrade', ontology.migrate(db))
        self.assertEqual(db.execute('SELECT * FROM form_decision ORDER BY 1,2,3,4').fetchall(), rows)
        self.assertEqual(db.execute('SELECT count(*) FROM record_withdrawal').fetchone()[0], withdrawals)

    def test_upgrade_keeps_a_form_that_an_occurrence_with_a_meaning_uses(self):
        db, _ = old_layer()
        fid = ontology.form_id('ISO 15836-1:2017', 'en')
        with db:
            db.execute("INSERT INTO entity_occurrence VALUES ('occ-x',?,?,'mP',3,9,'manual')", (P3, fid))
        result = ontology.create(db)
        self.assertEqual((result['form_decision_after'], result['lexical_form_removed']), (5, 3))
        self.assertEqual(db.execute('SELECT count(*) FROM lexical_form WHERE form_id=?', (fid,)).fetchone()[0], 1)
        self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])


if __name__ == '__main__':
    unittest.main()
