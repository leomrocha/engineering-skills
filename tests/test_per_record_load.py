"""kb/ontology.py load --per-record: one savepoint per record, the error log, tags and marks of the accepted records."""
from contextlib import closing
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'kb'))
import load_sources  # noqa: E402
import ontology  # noqa: E402
import reasoning  # noqa: E402
from row_write import ERROR_COLUMN  # noqa: E402
from table_rules import entries_of  # noqa: E402

P = 'psg:t1'
KEYS = {'time', 'source_id', 'file', 'table', 'record_id', 'field', 'error', 'record', 'waiting', 'status'}


def meaning(ident, entity, definition='', **more):
    return dict(dict(meaning_id=ident, entity_id=entity, domain_id='general', authority='domain_passage', passage_id=P,
                     definition=definition), **more)


def form(ident, text, language='en'):
    return dict(meaning_id=ident, written_form=text, language=language, form_type='canonical')


class PerRecordLoad(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.log = self.dir / 'errors.jsonl'
        self.db = self.new('a.sqlite3')

    def new(self, name):
        db = ontology.open_db(self.dir / name, 'init')
        self.addCleanup(db.close)
        with db:
            db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('D','t','T')")
            db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES('E','D','1','t','u')")
            db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('S','E','s')")
            db.execute("INSERT INTO src_source_passage(passage_id,section_id,ordinal,locator) VALUES(?,'S',0,'l')", (P,))
            if not db.execute("SELECT 1 FROM kb_domain WHERE domain_id='general'").fetchone():
                db.execute("INSERT INTO kb_domain(domain_id,label) VALUES('general','General')")
        return db

    def load(self, data, sources=None):
        return ontology.RecordLoader(self.db, sources or {}).load(data, self.log, 'S1', 'f.json')

    def lines(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def one(self, sql):
        return self.db.execute(sql).fetchall()

    def test_malformed_rule_shapes_preserve_valid_entities(self):
        for i, bad in enumerate((dict(body=1), dict(head=1), dict(negated=1), dict(body=[None]))):
            rule = dict(rule_id=f'r{i}', kind='kb', version=1, condition='c', action='a', passage_id=P,
                        body=[['?x','a','b']], head=['?x','b','a'])
            rule.update(bad)
            result = self.load(dict(entities=[dict(entity_id=f'ex:Good{i}', kind='class')], rules=[rule]))
            self.assertEqual(result['loaded'], dict(entities=1, rules=1))
            self.assertEqual([line['field'] for line in result['incomplete']], ['body_sql', None])
        # No run evaluates such a rule. Its reason holds the given body, and a corrected record completes it.
        self.assertEqual(self.one('SELECT DISTINCT body_sql,body_pattern FROM kb_inference_rule'), [(None, None)])
        self.assertEqual(self.errors('kb_inference_rule', "rule_id='r0'")[0]['value']['body'], 1)
        self.assertEqual(len(reasoning.reason(self.db, None)['excluded_rules']), 4)
        self.load(dict(rules=[dict(rule, rule_id='r0', negated=[], body=[['?x', 'a', 'b']])]))
        self.assertEqual(self.errors('kb_inference_rule', "rule_id='r0'"), [])
        self.assertIn('SELECT', self.one("SELECT body_sql FROM kb_inference_rule WHERE rule_id='r0'")[0][0])

    def errors(self, table, where):
        return entries_of(self.one(f'SELECT {ERROR_COLUMN} FROM {table} WHERE {where}')[0][0])

    def test_wrong_records_stop_no_other_record(self):
        result = self.load(dict(
            entities=[dict(entity_id='ex:A', kind='class', replaced_by='ex:B'), dict(entity_id='ex:B', kind='class'),
                      dict(entity_id='ex:C', kind='thing'), dict(kind='class'), 7],
            meanings=[meaning('mA', 'ex:A', 'first'), meaning('mC', 'ex:C', 'c'), meaning('mP', 'ex:A', passage_id='none')],
            forms=[form('mA', 'a'), form('mC', 'c')],
            facts=[dict(triple=['ex:A', 'ex:B', 'ex:C'], passage_id=P), dict(triple=['ex:A', 'ex:B', 'ex:A'], passage_id=P)],
            other=[1]))
        self.assertEqual(result['loaded'], dict(entities=3, meanings=2, forms=2, facts=2))
        lines = self.lines()
        self.assertTrue(all(set(line) == KEYS for line in lines))
        self.assertEqual({(x['table'], x['record_id'], x['field'], x['status']) for x in lines},
                         {('kb_entity', 'ex:C', 'kind', 'incomplete'), ('kb_entity', None, 'entity_id', 'refused'),
                          ('kb_entity', None, None, 'refused'), ('kb_meaning', 'mP', 'passage_id', 'refused'),
                          ('other', None, None, 'refused')})
        self.assertEqual(self.one("SELECT replaced_by FROM kb_entity WHERE entity_id='ex:A'"), [('ex:B',)])
        self.assertEqual(self.one('PRAGMA foreign_key_check'), [])
        self.assertFalse(self.db.in_transaction)

    def test_a_record_that_names_a_refused_record_waits(self):
        """In a file without the column check_errors, a wrong record writes nothing, as in the earlier versions."""
        for column, table in self.one("SELECT 'check_errors',name FROM sqlite_schema WHERE sql LIKE '%check_errors%' AND type='table'"):
            self.assertIn(column, ontology._columns(self.db, table))
        with mock.patch.object(ontology, 'cover_new_tables'):
            self.db = self.new('earlier.sqlite3')
        result = self.load(dict(
            entities=[dict(entity_id='ex:A', kind='class'), dict(entity_id='ex:C', kind='thing')],
            meanings=[meaning('mA', 'ex:A', 'first'), meaning('mC', 'ex:C', 'c'), {**meaning('mN', 'ex:A', 'n'), 'authority': None}],
            forms=[form('mC', 'c')], facts=[dict(triple=['ex:A', 'ex:B', 'ex:C'], passage_id=P), dict(triple=['ex:A', 'ex:B'], passage_id=P)]))
        self.assertEqual((result['loaded'], result['incomplete']), (dict(entities=1, meanings=1), []))
        self.assertEqual({(x['table'], x['record_id']) for x in result['waiting']},
                         {('kb_meaning', 'mC'), ('kb_meaning_form', 'mC c en canonical'), ('kb_fact', 'ex:A ex:B ex:C')})
        self.assertEqual({(x['record_id'], x['field'], x['error'].split(':')[0]) for x in result['refused']},
                         {('ex:C', 'kind', 'CHECK constraint failed'), ('mN', 'authority', 'authority is missing'),
                          ('ex:A ex:B', 'object', 'object is missing')})
        self.assertEqual(self.one("SELECT count(*) FROM kb_lexical_form WHERE written_form='c'"), [(0,)])

    WRONG = dict(
        passages=[dict(passage_id='psg:t2', section_id='S', span_sha256='short')],
        domains=[dict(domain_id='d')],
        entities=[dict(entity_id='ex:A', kind='thing', status='old')],
        meanings=[dict(meaning_id='m1', entity_id='ex:A', domain_id='general', definitions=[{'@value': 'x'}], definition='text'),
                  dict(meaning_id='m2', entity_id='ex:A', domain_id='general', authority='domain_passage', passage_id=P,
                       definition='other', definitions=[{'@value': 'x', '@language': 'en'}], examples='none')],
        forms=[dict(meaning_id='m2', written_form='a', form_type='canonical')],
        occurrences=[dict(occurrence_id='o1', written_form='a', language='en', candidate_meaning_ids='m2', review_reason=5)],
        facts=[dict(triple=['ex:A', 'ex:p', 'ex:B'], passage_id=P, status='old', annotations=[1]),
               dict(triple=['ex:A', 'ex:q'], passage_id=P), dict(triple=['ex:A', 'ex:r', 'v'], object_kind='text')],
        rules=[dict(rule_id='r', version=1, kind='case', exceptions=['not for ex:C'])],
        decisions=[dict(written_form='b', language='en', decision='maybe', reason='x', triage_rule_id='t')],
        decision_reviews=[dict(written_form='b', language='en', reviewer='run-1', reviewed_on='soon')])
    REASONS = {
        ('src_source_passage', 'locator'), ('src_source_passage', 'span_sha256'), ('kb_domain', 'label'), ('kb_entity', 'kind'),
        ('kb_entity', 'status'), ('kb_meaning', 'definitions'), ('kb_meaning', 'authority'), ('kb_meaning', None),
        ('kb_meaning', 'definition'), ('kb_meaning', 'examples'), ('kb_lexical_form', 'language'),
        ('src_entity_occurrence', 'passage_id'), ('src_entity_occurrence', 'method'),
        ('src_occurrence_review', 'candidate_meaning_ids'), ('src_occurrence_review', 'reason'), ('kb_fact', 'status'),
        ('kb_fact', 'annotations'), ('kb_fact', 'object'), ('kb_fact', 'object_kind'), ('kb_fact', None),
        ('kb_inference_rule', 'condition'), ('kb_inference_rule', 'action'), ('kb_inference_rule', 'passage_id'),
        ('kb_rule_exception', 'negated_predicate'),
        ('tmp_build_form_decision', 'decision'), ('tmp_build_form_decision', 'triage_rule_id'), ('tmp_build_decision_review', 'reviewed_on')}

    def test_each_list_stores_a_wrong_record_with_its_reasons(self):
        count = {name: len(rows) for name, rows in self.WRONG.items()}
        result = self.load(self.WRONG)
        self.assertEqual((result['loaded'], result['refused'], result['waiting']), (count, [], []))
        self.assertEqual({(x['table'], x['field']) for x in self.lines()}, self.REASONS)
        self.assertEqual({x['status'] for x in self.lines()}, {'incomplete'})
        again = self.load(self.WRONG)
        self.assertEqual((again['stored'], again['refused'], again['incomplete']), (count, [], []))
        other = self.new('b.sqlite3')
        self.assertEqual({(x['table'], x['field']) for x in ontology.load(other, self.WRONG, {})['incomplete']}, self.REASONS)
        refused, incomplete = load_sources._check_record_keys(self.WRONG)
        # The check of a batch reads each record alone. A review needs its stored decision, so the import names its reason.
        self.assertEqual(([], {x['field'] for x in incomplete}), (refused, {field for _, field in self.REASONS} - {'reviewed_on'}))
        # export-records gives each wrong value back: the new file gets the same rows and reasons. It takes rules of kind kb only.
        copied = self.new('c.sqlite3')
        for data in ontology.export_records(other):
            ontology.load(copied, data, {})
        rows = lambda db, table: db.execute(f'SELECT {",".join(ontology.content_columns(db, table))} FROM {table} ORDER BY 1,2').fetchall()
        for table in {table for table, _ in self.REASONS} - {'kb_inference_rule', 'kb_rule_exception'}:
            self.assertEqual(rows(copied, table), rows(other, table), table)

    def test_a_complete_record_completes_the_stored_row(self):
        self.load(self.WRONG)
        good = dict(
            passages=[dict(passage_id='psg:t2', section_id='S', locator='page 2', span_sha256='a' * 64)],
            entities=[dict(entity_id='ex:A', kind='class', status='active')],
            meanings=[dict(meaning_id='m1', entity_id='ex:A', domain_id='general', authority='domain_passage', passage_id=P,
                           definitions=[{'@value': 'text', '@language': 'en'}], definition='text')],
            facts=[dict(triple=['ex:A', 'ex:p', 'ex:B'], passage_id=P, status='active', annotations=dict(unit='mm')),
                   dict(triple=['ex:A', 'ex:r', 'v'], object_kind='text', passage_id=P)],
            domains=[dict(domain_id='d', label='D')],
            rules=[dict(rule_id='r', version=1, kind='case', condition='c', action='a', passage_id=P,
                        exceptions=[dict(negated_predicate='ex:not', description='not for ex:C')])],
            decision_reviews=[dict(written_form='b', language='en', reviewer='run-1', reviewed_on='2026-12-30')])
        result = self.load(good)
        self.assertEqual(result['refused'] + result['waiting'], [])
        self.assertEqual({(x['table'], x['field']) for x in result['incomplete']}, {('kb_fact', 'object_kind')})
        for table, where in (('src_source_passage', "passage_id='psg:t2'"), ('kb_entity', "entity_id='ex:A'"), ('kb_meaning', "meaning_id='m1'"),
                             ('kb_fact', "predicate='ex:p'"), ('kb_inference_rule', "rule_id='r'"), ('kb_domain', "domain_id='d'"),
                             ('kb_rule_exception', "rule_id='r'"), ('tmp_build_decision_review', '1')):
            self.assertEqual(self.errors(table, where), [], table)
        self.assertEqual(self.one("SELECT passage_id FROM kb_fact WHERE predicate='ex:r'"), [(P,)])
        self.assertEqual(self.one("SELECT annotations FROM kb_fact WHERE predicate='ex:p'"), [('{"unit":"mm"}',)])

    def test_a_wrong_value_changes_no_stored_correct_row(self):
        fact = dict(triple=['ex:A', 'ex:p', 'ex:B'], passage_id=P)
        self.load(dict(facts=[fact]))
        result = self.load(dict(facts=[dict(fact, annotations=[1]), dict(fact, status='withdrawn')]))
        self.assertEqual([x['error'].split(': ')[-1] for x in result['refused']],
                         ['annotations is a JSON object', 'a withdrawn fact record needs valid_until'])
        self.assertEqual(self.errors('kb_fact', '1'), [])

    def test_same_rows_as_load(self):
        """Accepted records, their tags and their marks equal the rows of a load of the same file."""
        data = dict(entities=[dict(entity_id=f'ex:{i}', kind='class') for i in range(4)],
                    meanings=[meaning('m0', 'ex:0', 'zero'), meaning('m1', 'ex:1'), meaning('m2', 'ex:2', 'two'),
                              meaning('m3', 'ex:2', 'three', definitions=[{'@value': 'three', '@language': 'und'},
                                                                         {'@value': 'trois', '@language': 'fr'}])],
                    forms=[form('m0', 'zero'), form('m1', 'one'), form('m2', 'two', 'fr'), form('m3', 'drei', 'de')],
                    rules=[dict(rule_id='r', version=1, kind='case', condition='c', action='a', passage_id=P)])
        other = self.new('b.sqlite3')
        for sources in ({}, {'E': 'pt'}):
            ontology.load(other, data, sources)
            self.load(data, sources)
            for table in ('kb_entity', 'kb_meaning', 'kb_lexical_form', 'kb_meaning_form', 'kb_vocabulary_gap',
                          'kb_inference_rule'):
                columns = ','.join(ontology._columns(other, table))
                sql = f'SELECT {columns} FROM {table} ORDER BY {columns}'
                self.assertEqual(self.one(sql), other.execute(sql).fetchall(), table)
        self.assertEqual(self.lines(), [])

    def test_new_mark_term_marks_every_meaning(self):
        self.load(dict(entities=[dict(entity_id='ex:A', kind='class')], meanings=[meaning('mA', 'ex:A')]))
        self.assertEqual(self.one('SELECT record_id FROM kb_vocabulary_gap'), [('mA',)])
        self.load(dict(entities=[dict(entity_id='obo:IAO_0000123', kind='class')]))
        self.assertEqual(self.one('SELECT record_id FROM kb_vocabulary_gap'), [])
        self.assertEqual(self.one('SELECT definition_mark FROM kb_meaning'), [('obo:IAO_0000123',)])

    def test_tagged_definition_replaces_the_und_value(self):
        entity = [dict(entity_id='ex:A', kind='class')]
        self.load(dict(entities=entity, meanings=[meaning('mA', 'ex:A', 'text')]))
        self.load(dict(meanings=[meaning('mA', 'ex:A', 'text', definitions=[{'@value': 'text', '@language': 'fr'}])]))
        self.assertEqual(json.loads(self.one('SELECT definitions FROM kb_meaning')[0][0]),
                         [{'@value': 'text', '@language': 'fr'}])

    def test_corrected_definition_fills_the_empty_one(self):
        self.load(dict(entities=[dict(entity_id='ex:A', kind='class')], meanings=[meaning('mA', 'ex:A')]))
        self.load(dict(meanings=[meaning('mA', 'ex:A', 'text')]))
        self.assertEqual(self.one('SELECT definition FROM kb_meaning'), [('text',)])
        self.assertEqual(self.one('SELECT count(*) FROM kb_vocabulary_gap'), [(0,)])

    def test_id_of_another_meaning_is_an_error(self):
        self.load(dict(entities=[dict(entity_id=e, kind='class') for e in ('ex:A', 'ex:B')],
                       meanings=[meaning('mA', 'ex:A', 'text')]))
        result = self.load(dict(meanings=[meaning('mA', 'ex:B', 'other')]))
        self.assertIn('another stored meaning', result['refused'][0]['error'])

    def test_command(self):
        path = self.dir / 'load.json'
        path.write_text(json.dumps(dict(entities=[dict(entity_id='ex:A', kind='class'), dict(kind='class'), dict(entity_id='ex:B', kind='x')])))
        self.db.close()
        base = [sys.executable, '-B', str(ROOT / 'kb/ontology.py'), '--db', str(self.dir / 'a.sqlite3'), 'load', str(path)]
        done = subprocess.run(base, capture_output=True, text=True)
        self.assertNotEqual(done.returncode, 0)
        with closing(ontology.open_db(self.dir / 'a.sqlite3', 'read')) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM kb_entity WHERE entity_id='ex:A'").fetchone(), (0,))
        self.assertNotEqual(subprocess.run(base + ['--per-record'], capture_output=True).returncode, 0)
        done = subprocess.run(base + ['--per-record', '--error-log', str(self.log), '--source-id', 'S1'],
                              capture_output=True, text=True)
        reply = json.loads(done.stdout)
        self.assertEqual((done.returncode, reply['loaded'], reply['refused'], reply['incomplete']), (1, dict(entities=2), 1, 1), done.stderr)
        self.assertEqual([(x['source_id'], x['record_id'], x['status']) for x in self.lines()],
                         [('S1', None, 'refused'), ('S1', 'ex:B', 'incomplete')])


if __name__ == '__main__':
    unittest.main()
