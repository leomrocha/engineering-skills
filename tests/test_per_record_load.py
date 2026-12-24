"""kb/ontology.py load --per-record: one savepoint per record, the error log, tags and marks of the accepted records."""
from contextlib import closing
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'kb'))
import ontology  # noqa: E402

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
            self.assertEqual(result['loaded']['entities'], 1)
            self.assertEqual(len(result['refused']), 1)

    def test_wrong_records_stop_no_other_record(self):
        result = self.load(dict(
            entities=[dict(entity_id='ex:A', kind='class', replaced_by='ex:B'), dict(entity_id='ex:B', kind='class'),
                      dict(entity_id='ex:C', kind='thing'), dict(kind='class'), 7],
            meanings=[meaning('mA', 'ex:A', 'first'), meaning('mC', 'ex:C', 'c'), meaning('mP', 'ex:A', passage_id='none')],
            forms=[form('mA', 'a'), form('mC', 'c')],
            facts=[dict(triple=['ex:A', 'ex:B', 'ex:C'], passage_id=P), dict(triple=['ex:A', 'ex:B', 'ex:A'], passage_id=P)],
            other=[1]))
        self.assertEqual(result['loaded'], dict(entities=2, meanings=1, forms=1, facts=1))
        lines = self.lines()
        self.assertTrue(all(set(line) == KEYS for line in lines))
        self.assertEqual({(x['table'], x['record_id']) for x in lines if x['waiting']},
                         {('kb_meaning', 'mC'), ('kb_meaning_form', 'mC c en canonical'), ('kb_fact', 'ex:A ex:B ex:C')})
        self.assertEqual({(x['table'], x['record_id'], x['field']) for x in lines if not x['waiting']},
                         {('kb_entity', 'ex:C', 'kind'), ('kb_entity', None, 'entity_id'), ('kb_entity', None, None),
                          ('kb_meaning', 'mP', 'passage_id'), ('other', None, None)})
        self.assertEqual(self.one("SELECT replaced_by FROM kb_entity WHERE entity_id='ex:A'"), [('ex:B',)])
        self.assertEqual(self.one("SELECT count(*) FROM kb_lexical_form WHERE written_form='c'"), [(0,)])
        self.assertEqual(self.one('PRAGMA foreign_key_check'), [])
        self.assertFalse(self.db.in_transaction)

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
        path.write_text(json.dumps(dict(entities=[dict(entity_id='ex:A', kind='class'), dict(entity_id='ex:B', kind='x')])))
        self.db.close()
        base = [sys.executable, '-B', str(ROOT / 'kb/ontology.py'), '--db', str(self.dir / 'a.sqlite3'), 'load', str(path)]
        done = subprocess.run(base, capture_output=True, text=True)
        self.assertNotEqual(done.returncode, 0)
        with closing(ontology.open_db(self.dir / 'a.sqlite3', 'read')) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM kb_entity WHERE entity_id='ex:A'").fetchone(), (0,))
        self.assertNotEqual(subprocess.run(base + ['--per-record'], capture_output=True).returncode, 0)
        done = subprocess.run(base + ['--per-record', '--error-log', str(self.log), '--source-id', 'S1'],
                              capture_output=True, text=True)
        self.assertEqual((done.returncode, json.loads(done.stdout)['loaded']), (1, dict(entities=1)), done.stderr)
        self.assertEqual([(x['source_id'], x['record_id']) for x in self.lines()], [('S1', 'ex:B')])


if __name__ == '__main__':
    unittest.main()
