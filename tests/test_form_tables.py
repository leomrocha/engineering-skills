"""Search in a source with many written forms and with long records. Every row is invented."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
import catalog_search
import discovery
import file_cache
import search_index
from mcp_catalog import catalog_dispatch

LISTING = 'Table of Contents\n' + '\n'.join(f'{n} Steel bearing part {n} ................ {n * 3}' for n in range(1, 12))
ENDLESS = 'WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n) SELECT count(*) FROM n'


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        change = patch.dict(os.environ, XDG_CACHE_HOME=str(self.root / 'cache'), XDG_CONFIG_HOME=str(self.root / 'config'))
        change.start()
        self.addCleanup(change.stop)
        catalog_search.RANKINGS.clear()
        self.path = self.root / 'one.sqlite3'
        with closing(sqlite3.connect(self.path)) as db:
            for name in ('schema.sql', 'ontology.sql', 'discovery.sql'):
                db.executescript((ROOT / 'kb' / name).read_text(encoding='utf-8'))
            db.executescript("""
                INSERT INTO source_document(document_id,issuer,title) VALUES('doc','Fixture','Guide');
                INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url)
                    VALUES('ed','doc','v1','fixture','urn:guide');
                INSERT INTO document_section(section_id,edition_id,locator) VALUES('sec','ed','all');
                INSERT INTO src_source_passage(passage_id,section_id,locator,summary) VALUES('p','sec','row 1','Manual');
                INSERT INTO kb_domain(domain_id,label) VALUES('d','fixture');
                INSERT INTO kb_lexical_form(form_id,written_form,language,normalized) VALUES('alone','spare word','en','spare word');
                INSERT INTO discovery_source(source_id,edition_id,source_kind,discovery_status,text_status,ocr_status,updated_at)
                    VALUES('manual','ed','pdf','ready','extracted_text','not_applicable','t');
            """)
            self.forms(db, 'bearing', ('Steel Bearing', 'canonical'), ('palier acier', 'synonym'), ('roulement', 'synonym'))
            self.forms(db, 'compass', ('compass', 'canonical'), ('steel-bearing', 'synonym'), ('boussole', 'synonym'))
            for ident, content in (('typed', 'The steel bearing turns.'), ('french', 'Le palier acier tourne.'),
                                   ('other', 'La boussole indique le nord.'), ('none', 'A gear.')):
                self.page(db, ident, content)
            db.commit()

    def forms(self, db, entity, *forms):
        db.execute("INSERT INTO kb_entity(entity_id,kind) VALUES(?,'class')", (entity,))
        db.execute("INSERT INTO kb_meaning(meaning_id,entity_id,domain_id,definition,authority,passage_id) "
                   "VALUES(?,?,'d','Definition.','domain_passage','p')", ('m-' + entity, entity))
        for form, kind in forms:
            db.execute("INSERT INTO kb_lexical_form(form_id,written_form,language,normalized) VALUES(?,?,'en',?)",
                       ('f-' + form, form, form.lower()))
            db.execute('INSERT INTO kb_meaning_form(meaning_id,form_id,form_type) VALUES(?,?,?)', ('m-' + entity, 'f-' + form, kind))

    def page(self, db, ident, content):
        number = db.execute('SELECT count(*) FROM discovery_record').fetchone()[0] + 1
        db.execute("INSERT INTO discovery_record(discovery_id,source_id,edition_id,source_sha256,source_kind,page_number,locator,"
                   "title,content,ngram_text,discovery_status,text_status,ocr_status,created_at) "
                   "VALUES(?,'manual','ed',?,'pdf',?,?,'',?,'','ready','extracted_text','not_applicable','t')",
                   (ident, 'a' * 64, number, f'page {number}', content))

    def write(self, change):
        with closing(sqlite3.connect(self.path)) as db:
            change(db)
            db.commit()

    def connect(self):
        db = sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True)
        db.row_factory = sqlite3.Row
        self.addCleanup(db.close)
        return db

    def index_state(self, sql):
        with closing(sqlite3.connect(search_index._cache_path(self.path))) as index:
            index.execute(sql)
            index.commit()

    def search(self, query='steel bearing', deadline=None, **args):
        return discovery.search_discoveries(self.connect(), dict(query=query, page_size=50, **args), deadline)

    def call(self, term='steel bearing', **args):
        catalog_search.RANKINGS.clear()
        return catalog_dispatch({'one': {'tools': ['discovery_record']}}, None)(
            {'one': self.connect()}, 'search_kbs', dict(term=term, sources=['one'], mode='auto', **args))


class FormTables(Case):
    def test_a_search_with_the_tables_reads_no_complete_table(self):
        plain = self.search()
        self.assertEqual([row['discovery_id'] for row in plain[0]], ['typed', 'french', 'other'])
        search_index.build_index(self.path)
        file_cache._VALUES.clear()
        db, read = self.connect(), []
        db.set_trace_callback(read.append)
        self.assertEqual(discovery.search_discoveries(db, dict(query='steel bearing', page_size=50)), plain)
        self.assertEqual(discovery.search_discoveries(db, dict(query='spare word'))[0], [])
        self.assertFalse([sql for sql in read if 'FROM kb_lexical_form' in sql or 'FROM kb_meaning_form' in sql
                          or 'FROM kb_meaning ORDER' in sql])

    def test_an_index_without_current_tables_gives_the_same_rows(self):
        plain = self.search()
        search_index.build_index(self.path)
        for name, sql in (('earlier build', "DELETE FROM search_state WHERE key='names'"),
                          ('a refresh of an earlier program', "INSERT OR REPLACE INTO search_state VALUES('names','other')"),
                          ('absent table', 'DROP TABLE search_form_meanings')):
            with self.subTest(name):
                self.index_state("INSERT OR IGNORE INTO search_entity_meanings VALUES('bearing','wrong')")
                self.index_state(sql)
                self.assertEqual(self.search(), plain)

    def test_a_changed_source_reads_its_present_forms(self):
        search_index.build_index(self.path)
        time.sleep(.01)
        self.write(lambda db: self.forms(db, 'part', ('gear', 'canonical'), ('tourne', 'synonym')))
        self.assertEqual([row['discovery_id'] for row in self.search('gear')[0]], ['none', 'french'])
        search_index.build_index(self.path)
        self.assertEqual([row['discovery_id'] for row in self.search('gear')[0]], ['none', 'french'])

    def test_a_build_adds_the_tables_to_a_current_index_without_a_read_of_the_documents(self):
        search_index.build_index(self.path)
        self.index_state("DELETE FROM search_state WHERE key='names'")
        self.index_state('DELETE FROM search_form_meanings')
        with patch.object(search_index, '_documents', side_effect=AssertionError('documents')):
            result = search_index.build_index(self.path)
            self.assertEqual((result['status'], result['changed_documents']), ('ready', 0))
            self.assertEqual(search_index.build_index(self.path)['status'], 'current')
        self.assertEqual({row[0] for row in search_index.name_rows(self.connect(), 'form_meanings', ['spare word', 'steel bearing', 'no'])},
                         {'spare word', 'steel bearing'})

    def test_a_source_without_written_forms_gets_an_index(self):
        path = self.root / 'two.sqlite3'
        with closing(sqlite3.connect(path)) as db:
            db.executescript((ROOT / 'kb' / 'schema.sql').read_text(encoding='utf-8'))
        self.assertEqual(search_index.build_index(path)['status'], 'ready')
        self.assertEqual(search_index.build_index(path)['status'], 'current')

    def test_the_time_limit_of_the_forms_keeps_the_typed_words(self):
        with patch.object(discovery, 'expand_query', lambda db, *_: db.execute(ENDLESS).fetchall()):
            rows, state = self.search(deadline=time.monotonic() + 2)
            self.assertEqual([row['discovery_id'] for row in rows], ['typed'])
            self.assertEqual((state['index'], state['outcome'], state['count']), ('ready', 'incomplete', 1))
            reply = self.call(time_limit=2)
        self.assertEqual([row['id'] for row in reply['matches']], ['typed'])
        self.assertEqual(reply['outcome'], 'incomplete')
        for reason in (state['reason'], reply['sources'][0]['reason']):
            self.assertIn('another written form of "steel bearing"', reason)
            self.assertIn('has no current table of these forms', reason)
            self.assertNotIn('your', reason.lower())
        # The incomplete result is not kept: the next call reads the forms.
        self.assertEqual(len(self.call()['matches']), 3)

    def many_forms(self, count=3000):
        """More forms than one short time limit reads, when each comparison form takes half a millisecond."""
        def add(db):
            db.executemany("INSERT INTO kb_lexical_form(form_id,written_form,language,normalized) VALUES(?,?,'en',?)",
                           ((f'x{number}', f'part {number}', f'part {number}') for number in range(count)))
        self.write(add)

    def test_repeated_searches_with_a_short_time_limit_read_all_forms(self):
        self.many_forms()
        plain = self.search()
        words = discovery._words
        for name, index in (('no index', False), ('stale index', True)):
            with self.subTest(name):
                if index:
                    search_index.build_index(self.path)
                    time.sleep(.01)
                    self.write(lambda db: db.execute("INSERT INTO kb_lexical_form(form_id,written_form,language,normalized) "
                                                     "VALUES('new','new word','en','new word')"))
                file_cache._VALUES.clear()

                def slow(text):
                    time.sleep(.0005)
                    return words(text)
                states, reasons = [], []
                with patch.object(discovery, '_words', slow):
                    for _ in range(30):
                        rows, state = self.search(deadline=time.monotonic() + 1.5)
                        states.append(state['outcome'])
                        if state['outcome'] == 'complete':
                            break
                        self.assertEqual([row['discovery_id'] for row in rows], ['typed'])
                        reasons.append(state['reason'])
                self.assertGreater(len(states), 1)
                self.assertEqual((states[-1], rows), ('complete', plain[0]))
                for reason in reasons:
                    self.assertIn('continues this reading', reason)

    def part(self, rows):
        """Read the forms, interrupt the database after some rows, and return True when the reading ended."""
        db, words, left = self.connect(), discovery._words, iter(range(rows - 1, -1, -1))

        def count(text):
            if next(left, None) == 0:
                db.interrupt()
            return words(text)
        with patch.object(discovery, '_words', count):
            try:
                discovery.form_meanings(db, ['compass'])
                return True
            except sqlite3.OperationalError as error:
                self.assertIn('interrupted', str(error))
                return False

    def test_the_parts_of_a_reading_give_each_row_one_time(self):
        self.many_forms(500)
        whole = discovery._grouped(discovery.form_rows(self.connect()))
        file_cache._VALUES.clear()
        parts = 1
        while not self.part(100):
            parts += 1
            self.assertLess(parts, 20)
        self.assertEqual(parts, 6)       # 507 forms
        self.assertEqual(discovery.form_meanings(self.connect(), whole), {key: sorted(set(ids)) for key, ids in whole.items()})
        forms = discovery._table_values(self.connect(), 'kb_lexical_form', 'written_form', 'form_id', discovery._words)
        self.assertEqual(sum(map(len, forms.values())), self.connect().execute('SELECT count(*) FROM kb_lexical_form').fetchone()[0])

    def test_a_file_that_changes_between_two_parts_is_read_again(self):
        self.write(lambda db: db.execute('PRAGMA journal_mode=WAL'))
        self.many_forms(500)
        self.assertFalse(self.part(100))
        self.write(lambda db: self.forms(db, 'part', ('gear', 'canonical')))
        self.assertEqual(discovery.form_meanings(self.connect(), ['gear']), {'gear': ['m-part']})
        # A change during the second part starts the reading again too.
        file_cache._VALUES.clear()
        self.assertFalse(self.part(100))
        words, changes = discovery._words, [lambda db: self.forms(db, 'late', ('late word', 'canonical'))]

        def change(text):
            if changes:
                self.write(changes.pop())
            return words(text)
        with patch.object(discovery, '_words', change):
            self.assertEqual(discovery.form_meanings(self.connect(), ['late word']), {'late word': ['m-late']})

    def test_tables_without_row_numbers_give_the_same_forms(self):
        plain = self.search()
        self.write(lambda db: db.executescript("""
            PRAGMA legacy_alter_table=ON;
            ALTER TABLE kb_lexical_form RENAME TO stored_form;
            CREATE VIEW kb_lexical_form AS SELECT * FROM stored_form;
            CREATE TABLE link(meaning_id TEXT,form_id TEXT,form_type TEXT,PRIMARY KEY(meaning_id,form_id,form_type)) WITHOUT ROWID;
            INSERT INTO link SELECT meaning_id,form_id,form_type FROM kb_meaning_form;
            DROP TABLE kb_meaning_form;
            ALTER TABLE link RENAME TO kb_meaning_form;"""))
        self.assertEqual(self.search(), plain)

    def test_a_cancelled_search_stays_cancelled(self):
        event = threading.Event()

        def cancel(db, *_):
            event.set()
            return db.execute(ENDLESS).fetchall()
        with patch.object(discovery, 'expand_query', cancel):
            rows, state = self.search(deadline=time.monotonic() + 60, _cancel_event=event)
        self.assertEqual((rows, state['index']), ([], 'cancelled'))


class LongRecords(Case):
    def setUp(self):
        super().setUp()
        self.long = '\n'.join([LISTING] * 9)
        self.write(lambda db: (self.page(db, 'listing', LISTING), self.page(db, 'long', self.long)))

    def test_a_long_record_gets_no_role_and_stays_in_the_result(self):
        rowid = self.connect().execute("SELECT rowid FROM discovery_record WHERE discovery_id='long'").fetchone()[0]
        with patch.object(discovery, 'listing_role', side_effect=AssertionError('complete read')):
            self.assertEqual(discovery.page_roles(self.connect(), [rowid], 1000), {rowid: ''})
        rows = {row['discovery_id']: row for row in self.search(role_text=1000)[0]}
        self.assertEqual(set(rows), {'typed', 'french', 'other', 'listing', 'long'})
        self.assertEqual(rows['listing']['page_role'], 'contents')
        self.assertNotIn('page_role', rows['long'])
        self.assertIn(f'the text has {len(self.long):,} characters', rows['long']['page_role_missing'])
        self.assertIn('up to 1,000 characters', rows['long']['page_role_missing'])
        self.assertFalse([name for name, row in rows.items() if name != 'long' and 'page_role_missing' in row])

    def test_a_record_above_the_default_length_is_not_read_for_its_role(self):
        self.write(lambda db: self.page(db, 'file', 'steel bearing ' * 80_000))
        read, role = [], discovery.listing_role
        with patch.object(discovery, 'listing_role', lambda text: read.append(len(text)) or role(text)):
            rows = {row['discovery_id']: row for row in self.search()[0]}
        self.assertLess(max(read), 1_000_000)
        self.assertIn('the text has 1,120,000 characters', rows['file']['page_role_missing'])
        self.assertEqual(rows['long']['page_role'], 'contents')

    def test_the_limit_of_the_role_follows_the_caller(self):
        for limit in (0, len(self.long), None):
            with self.subTest(limit=limit):
                rows = {row['discovery_id']: row for row in self.search(role_text=limit)[0]}
                self.assertNotIn('page_role_missing', rows['long'])
        db = self.connect()
        rowids = [row[0] for row in db.execute('SELECT rowid FROM discovery_record')]
        self.assertEqual(discovery.page_roles(db, rowids, 0), discovery.page_roles(db, rowids))
        with self.assertRaisesRegex(ValueError, 'limit'):
            self.search(role_text=-1)

    def test_characters_of_several_bytes_count_as_characters(self):
        self.write(lambda db: (self.page(db, 'wide', 'é' * 1000), self.page(db, 'wider', 'é' * 1001)))
        db = self.connect()
        rowids = [row[0] for row in db.execute("SELECT rowid FROM discovery_record WHERE discovery_id IN ('wide','wider') ORDER BY 1")]
        read = []
        with patch.object(discovery, 'listing_role', lambda text: read.append(len(text)) or 'contents'):
            self.assertEqual(discovery.page_roles(db, rowids, 1000), {rowids[0]: 'contents', rowids[1]: ''})
        self.assertEqual(read, [1000])

    def test_the_excerpt_of_a_text_in_parts_equals_the_excerpt_of_the_whole_text(self):
        filler = 'Le détail  de la pièce.\n' * 400
        pattern = discovery._word_pattern
        for name, text, patterns in (
                ('late match', filler + 'Un palier\nacier usé. ' + filler, ['palier acier']),
                ('match in the first part', 'Un palier acier. ' + filler, ['palier acier']),
                ('second pattern', filler + 'Un palier fin. ' + filler, ['palier acier', 'palier']),
                ('match at the end', filler + 'palier acier', ['palier acier']),
                ('no match', filler, ['roulement']),
                ('other length of a folded character', 'ﬁn ß ' * 900 + 'palier acier ' + filler, ['palier acier'])):
            with self.subTest(name):
                whole = discovery._excerpt(text, [pattern(words) for words in patterns])
                for part, overlap in ((1000, 700), (1500, 900)):
                    with patch.multiple(discovery, EXCERPT_PART=part, PART_OVERLAP=overlap):
                        self.assertEqual(discovery._excerpt(text, [None, *(pattern(words) for words in patterns)]), whole)

    def test_a_match_at_the_edge_of_a_part_keeps_its_word_limits(self):
        # The part ends inside "bearings", so the word "bearing" stands only at the end of the text.
        text = 'x ' * 496 + 'bearings ' + 'y ' * 900 + 'bearing z'
        with patch.multiple(discovery, EXCERPT_PART=999, PART_OVERLAP=100):
            self.assertTrue(discovery._excerpt(text, [discovery._word_pattern('bearing')]).endswith('bearing z'))


if __name__ == '__main__':
    unittest.main()
