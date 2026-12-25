"""List tools and exact reads: the total and the way to the rest, accents, the passage of a form and the digest of a record.

Every row is invented.
"""
from contextlib import closing
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'kb'), str(Path(__file__).resolve().parent)]
from catalog_search import record_digest, record_state, search_media
from mcp_catalog import CATALOG_TOOLS, catalog_dispatch
from resource_mcp import validate_arguments
from test_search_forms import media
from test_word_rules import Case as Rows, TOOLS, page, statement

FORMS = ('ÉTANCHÉITÉ', 'étanchéité', 'etancheite', 'Étanchéité')


def fact(db, ident, text, valid_until=None):
    db.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,language,origin,passage_id,valid_until) "
               "VALUES(?,'part','hasLabel',?,'literal','en','asserted','p',?)", (ident, text, valid_until))


def passage(db, ident, text):
    db.execute("INSERT INTO src_source_passage(passage_id,section_id,locator,summary) VALUES(?,'sec',?,?)", (ident, 'row of ' + ident, text))


def meaning(db, ident, form, language='en', *, form_passage=None):
    db.execute("INSERT OR IGNORE INTO kb_domain(domain_id,label) VALUES('d','Domain')")
    db.execute("INSERT OR IGNORE INTO kb_entity(entity_id,iri,kind) VALUES(?,?,'class')", ('e-' + ident, 'urn:' + ident))
    db.execute("INSERT OR IGNORE INTO kb_meaning(meaning_id,entity_id,domain_id,definition,authority,passage_id,definitions) "
               "VALUES(?,?,'d','A definition','domain_passage','p',json_array(json_object('@value','A definition','@language','en')))",
               (ident, 'e-' + ident))
    db.execute('INSERT OR IGNORE INTO kb_lexical_form(form_id,written_form,language,normalized) VALUES(?,?,?,?)',
               (form + language, form, language, form.lower()))
    db.execute("INSERT INTO kb_meaning_form(meaning_id,form_id,form_type,passage_id) VALUES(?,?,'canonical',?)",
               (ident, form + language, form_passage))


class Case(Rows):
    def fill(self, *rows):
        super().fill(*rows)
        self.dispatch = catalog_dispatch({alias: {'tools': [*TOOLS, 'meanings']} for alias in self.databases}, None)

    def tool(self, name, alias='indexed', **args):
        args = dict(args, kb=alias)
        validate_arguments(name, args, CATALOG_TOOLS)
        return self.dispatch(self.databases, name, args)


class Lists(Case):
    def test_each_list_gives_its_total_and_leads_to_the_rest(self):
        self.fill(*[(write, f'r{number:04}', f'pump {number}') for number in range(1200) for write in (fact, statement, passage)],
                  *[(meaning, f'm{number:03}', 'pump') for number in range(73)])
        for name, key in (('facts', 'fact_id'), ('statements', 'statement_id'), ('passages', 'passage_id')):
            with self.subTest(tool=name):
                seen, offset = [], 0
                while offset is not None:
                    reply = self.tool(name, term='pump', limit=500, offset=offset)
                    self.assertEqual(reply['page']['total'], 1200)
                    seen += [row[key] for row in reply['result']]
                    offset = reply['page']['next_offset']
                self.assertEqual((len(seen), len(set(seen))), (1200, 1200))
                default = 1000 if name == 'facts' else 0
                for args, count in (({}, default or 1200), (dict(limit=0), 1200)):
                    reply = self.tool(name, term='pump', **args)
                    self.assertEqual((len(reply['result']), reply['page']['has_more'], reply['page']['total']), (count, count < 1200, 1200))
                self.assertEqual(self.tool(name, term='absent')['page'],
                                 dict(offset=0, limit=default, total=0, has_more=False, next_offset=None))
                self.assertEqual(self.tool(name, term='pump', offset=5000)['page']['total'], 1200)
        for args, count, following in (({}, 73, None), (dict(limit=20), 20, 20), (dict(limit=0), 73, None)):
            reply = self.tool('meanings', term='pump', **args)
            self.assertEqual((len(reply['result']), reply['page']['total'], reply['page']['next_offset']), (count, 73, following))
        for args in (dict(limit=-1), dict(limit=2**63), dict(offset=-1), dict(offset=2**63)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.tool('facts', term='pump', **args)

    def test_accents_and_case_make_no_difference(self):
        self.fill((statement, 's', 'Classe d’' + FORMS[0]), (statement, 'a', 'text', 'fr', FORMS[0]), (passage, 'q', FORMS[0]),
                  (fact, 'f', FORMS[0]), (meaning, 'm', FORMS[0], 'fr'), (media, 'i', FORMS[0]))
        for term in FORMS:
            with self.subTest(term=term):
                self.assertEqual([row['statement_id'] for row in self.tool('statements', term=term)['result']], ['a', 's'])
                self.assertEqual([row['passage_id'] for row in self.tool('passages', term=term)['result']], ['q'])
                self.assertEqual([row['fact_id'] for row in self.tool('facts', term=term)['result']], ['f'])
                self.assertEqual([row['meaning_id'] for row in self.tool('meanings', term=term)['result']], ['m'])
                self.assertEqual([row['media_reference_id'] for row in search_media(self.databases['indexed'], term)], ['i'])
        self.assertEqual(self.tool('meanings', term=FORMS[0], language='en')['result'], [])

    def test_a_language_of_a_meaning_takes_its_regions(self):
        self.fill((meaning, 'm', 'lift', 'en-GB'), (meaning, 'n', 'lift', 'de'))
        self.assertEqual([row['meaning_id'] for row in self.tool('meanings', term='lift', language='EN')['result']], ['m'])
        with self.assertRaisesRegex(ValueError, 'BCP 47'):
            self.tool('meanings', term='lift', language='%')


class Sources(Case):
    def test_a_passage_of_an_earlier_table_is_read(self):
        self.fill(("CREATE TABLE source_passage(passage_id TEXT PRIMARY KEY,section_id,statement_id,locator,summary,span_sha256)",),
                  ("INSERT INTO source_passage(passage_id,section_id,locator,summary) VALUES('old','sec','row 9','Earlier'),"
                   "('p','sec','row 0','Hidden')",))
        found = self.tool('passage_source', id='old')['result']
        self.assertEqual((found['summary'], found['title'], found['stored_in']), ('Earlier', 'Guide', 'source_passage'))
        present = self.tool('passage_source', id='p')['result']
        self.assertEqual((present['summary'], 'stored_in' in present), ('Manual', False))
        with self.assertRaisesRegex(ValueError, 'unknown source ID'):
            self.tool('passage_source', id='neither')
        self.assertIsNotNone(record_digest(self.databases['indexed'], 'passage', 'old'))

    def test_a_form_without_a_passage_gets_no_passage(self):
        entity = "INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,origin,passage_id) VALUES('f','part','is','e-m','entity','asserted','p')"
        self.fill((passage, 'own', 'The form stands here'), (meaning, 'm', 'Grenzwert', 'de', ),
                  (meaning, 'm', 'boundary value', 'en'), (meaning, 'm', 'limit', 'en-US'),
                  ("UPDATE kb_meaning_form SET passage_id='own' WHERE form_id='Grenzwertde'",), (entity,))
        forms = {form['written_form']: form for form in self.tool('fact_record', id='f')['result']['object_entity']['canonical_forms']}
        self.assertEqual(forms['Grenzwert']['evidence']['passage_id'], 'own')
        self.assertNotIn('meaning_evidence', forms['Grenzwert'])
        self.assertIsNone(forms['boundary value']['evidence'])
        self.assertEqual((forms['boundary value']['meaning_evidence']['passage_id'],
                          forms['boundary value']['meaning_evidence']['title']), ('p', 'Guide'))

    def test_the_text_of_a_page_is_complete_on_request(self):
        text = ''.join(f'pump {number} ' for number in range(4000))[:25000]
        self.fill((page, 'd', text, 1), *[(page, f'x{number:03}', 'word ' * 400, number + 2) for number in range(150)])
        row, = self.tool('discovery_record', source_id='manual', page=1)['result']['records']
        self.assertEqual((len(row['content']), row['content_length'], row['next_text_offset'], row['content_truncated']),
                         (10000, 25000, 10000, True))
        for limit in (0, 10**6):
            row, = self.tool('discovery_record', source_id='manual', record_id='d', limit=limit)['result']['records']
            self.assertEqual((row['content'], row['content_length'], 'next_text_offset' in row), (text, 25000, False))
        listed = self.tool('discovery_record', source_id='manual', limit=0, record_limit=100)['result']
        self.assertEqual((len(listed['records']), listed['total'], listed['next_offset']), (100, 151, 100))
        self.assertEqual({row['content_truncated'] for row in listed['records']}, {False})
        whole = self.tool('discovery_record', source_id='manual', record_limit=0)['result']
        self.assertEqual((len(whole['records']), whole['next_offset'], len(whole['records'][0]['content'])), (151, None, 1000))
        reference, = [row for row in self.call('indexed', 'pump', detail='references')['matches'] if row['id'] == 'd']
        self.assertNotIn('limit', reference['expand']['arguments'])


class Digests(Case):
    def test_a_record_keeps_its_digest_until_its_content_changes(self):
        self.fill((statement, 's', 'pump size'), (statement, 'other', 'something'), (fact, 'f', 'pump 50.018'), (page, 'd', 'pump ' * 400, 1),
                  (media, 'i', 'pump drawing'))
        def digests(alias='indexed'):
            return {row['id']: row['record_sha256'] for row in self.call(alias, 'pump')['matches']}
        first = digests()
        self.assertEqual(set(first), {'s', 'f', 'd', 'i'})
        self.assertTrue(all(first.values()))
        self.assertEqual(digests('scanned'), first)
        for row in self.call('indexed', 'pump', detail='references')['matches']:
            with self.subTest(id=row['id']):
                reply = self.dispatch(self.databases, row['expand']['tool'], row['expand']['arguments'])
                self.assertEqual((reply['record_sha256'], row['record_sha256']), (first[row['id']], first[row['id']]))
        path = self.root / 'indexed.sqlite3'
        for change, changed in (("UPDATE source_statement SET statement_text='new' WHERE statement_id='other'", set()),
                                ("UPDATE kb_fact SET object='pump 50.031' WHERE fact_id='f'", {'f'}),
                                ("UPDATE discovery_record SET content=content||'x'", {'d'}),
                                ("UPDATE document_edition SET revision='v2'", {'s'})):
            before = {ident: record_digest(self.databases['indexed'], kind, ident)
                      for ident, kind in dict(s='statement', f='fact', d='discovery', i='media').items()}
            with closing(sqlite3.connect(path)) as db:
                db.execute(change)
                db.commit()
            after = {ident: record_digest(self.databases['indexed'], kind, ident)
                     for ident, kind in dict(s='statement', f='fact', d='discovery', i='media').items()}
            self.assertEqual({ident for ident in before if before[ident] != after[ident]}, changed, change)
        self.assertIsNone(record_digest(self.databases['indexed'], 'fact', 'absent'))

    def test_other_rows_give_the_state_of_a_record_and_keep_its_digest(self):
        self.fill((statement, 's', 'pump size'), (statement, 'new', 'something'), (passage, 'p2', 'The pump stands here'),
                  ("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,origin,passage_id) "
                   "VALUES('f','pump','is','large','literal','asserted','p2')",))
        path, kinds = self.root / 'indexed.sqlite3', dict(s='statement', p2='passage', f='fact')
        def seen():
            db = self.databases['indexed']
            return {ident: (record_digest(db, kind, ident), record_state(db, kind, ident)) for ident, kind in kinds.items()}
        first = seen()
        self.assertEqual({ident: state for ident, (_, state) in first.items()}, dict.fromkeys(kinds, {}))
        self.assertTrue(all('record_state' not in row for row in self.call('indexed', 'pump')['matches']))
        with closing(sqlite3.connect(path)) as db:
            edition, = db.execute("SELECT edition_id FROM document_section WHERE section_id='sec'").fetchone()
            document, = db.execute('SELECT document_id FROM document_edition WHERE edition_id=?', (edition,)).fetchone()
            db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES('later',?,'9','x','urn:l')",
                       (document,))
            db.execute("INSERT INTO edition_successor(previous_edition_id,next_edition_id) VALUES(?,'later')", (edition,))
            db.execute("INSERT INTO edition_timing(edition_id,applicable_until) VALUES(?,'2020-01-01')", (edition,))
            db.execute("INSERT INTO statement_relationship(subject_id,predicate,object_id,scope) VALUES('new','supersedes','s','x')")
            db.commit()
        source = dict(replaced_by_editions=['later'], edition_applicable_until='2020-01-01')
        after = seen()
        self.assertEqual({ident: row[1] for ident, row in after.items()},
                         dict(s=dict(source, superseded_by=['new']), p2=source, f=source))
        self.assertEqual({ident: row[0] for ident, row in after.items()}, {ident: row[0] for ident, row in first.items()})
        for row in self.call('indexed', 'pump', detail='references')['matches']:
            with self.subTest(id=row['id']):
                reply = self.dispatch(self.databases, row['expand']['tool'], row['expand']['arguments'])
                self.assertEqual((row.get('record_state', {}), reply.get('record_state', {})), (after[row['id']][1],) * 2)

    def test_a_copy_and_a_new_time_leave_the_digest_equal(self):
        self.fill((fact, 'f', 'pump'))
        path, copy = self.root / 'indexed.sqlite3', self.root / 'copy.sqlite3'
        first = record_digest(self.databases['indexed'], 'fact', 'f')
        shutil.copy(path, copy)
        os.utime(copy, (1, 1))
        with closing(sqlite3.connect(copy)) as db:
            self.assertEqual(record_digest(db, 'fact', 'f'), first)
        with closing(sqlite3.connect(':memory:')) as db:
            # An earlier builder has no column annotations.
            columns = 'fact_id,subject,predicate,object,object_kind,datatype,language,origin,passage_id,valid_from,valid_until'
            db.execute(f'CREATE TABLE kb_fact({columns})')
            row = self.databases['indexed'].execute(f'SELECT {columns} FROM kb_fact').fetchone()
            db.execute(f"INSERT INTO kb_fact VALUES({','.join('?' * len(row))})", tuple(row))
            self.assertEqual(record_digest(db, 'fact', 'f'), first)


if __name__ == '__main__':
    unittest.main()
