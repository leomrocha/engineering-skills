"""Word rules of the search with a search index and without one, the language filter and the subject filter.

Every row is invented.
"""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
import catalog_search
from discovery import _ngram_text
from mcp_catalog import catalog_dispatch
from search_index import build_index, word_steps

TOOLS = ['facts', 'fact_record', 'passage_source', 'passages', 'statement_source', 'statements', 'discovery_record',
         'media_record']
DIGEST = 'a' * 64


def statement(db, ident, text, language=None, label=None):
    db.execute("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,"
               "acquisition) VALUES(?,'sec','definition',?,'s','l','active','a')", (ident, text))
    if language or label:
        db.execute("INSERT INTO term_alias(label,language,statement_id,source_section_id) VALUES(?,?,?,'sec')",
                   (label or f'alias of {ident}', language, ident))


def page(db, ident, text, number, language=''):
    db.execute("INSERT INTO discovery_record(discovery_id,source_id,edition_id,source_sha256,source_kind,page_number,locator,"
               "language,title,content,ngram_text,discovery_status,text_status,ocr_status,created_at) VALUES(?,'manual','ed',?,"
               "'pdf',?,?,?,'',?,?,'ready','extracted_text','not_applicable','t')",
               (ident, DIGEST, number, f'page {number}', language, text, _ngram_text(text)))


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        change = patch.dict(os.environ, XDG_CACHE_HOME=str(self.root / 'cache'), XDG_CONFIG_HOME=str(self.root / 'config'))
        change.start()
        self.addCleanup(change.stop)
        catalog_search.RANKINGS.clear()
        self.databases = {}

    def fill(self, *rows):
        """Write the same rows into a source with an index and into a source without one."""
        for alias in ('indexed', 'scanned'):
            path = self.root / f'{alias}.sqlite3'
            with closing(sqlite3.connect(path)) as db:
                for name in ('schema.sql', 'ontology.sql', 'discovery.sql', 'media_reference.sql'):
                    db.executescript((ROOT / 'kb' / name).read_text(encoding='utf-8'))
                db.executescript("""
                    INSERT INTO source_document(document_id,issuer,title) VALUES('doc','Fixture','Guide');
                    INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url)
                        VALUES('ed','doc','v1','fixture','urn:guide');
                    INSERT INTO document_section(section_id,edition_id,locator) VALUES('sec','ed','all');
                    INSERT INTO src_source_passage(passage_id,section_id,locator,summary) VALUES('p','sec','row 1','Manual');
                    INSERT INTO discovery_source(source_id,edition_id,source_kind,discovery_status,text_status,ocr_status,
                        updated_at) VALUES('manual','ed','pdf','ready','extracted_text','not_applicable','t');
                """)
                for call, *values in rows:
                    call(db, *values) if callable(call) else db.execute(call, values)
                db.commit()
            if alias == 'indexed':
                build_index(path)
            db = self.databases[alias] = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
            db.row_factory = sqlite3.Row
            self.addCleanup(db.close)
        self.dispatch = catalog_dispatch({alias: {'tools': TOOLS} for alias in self.databases}, None)

    def call(self, alias, term, **args):
        return self.dispatch(self.databases, 'search_kbs', dict(dict(term=term, sources=[alias], page_size=50), **args))

    def both(self, term, **args):
        """The reply of the source with an index. The source without one gives the same records and the same words."""
        replies = [self.call(alias, term, **args) for alias in self.databases]
        found = [({(row['kind'], row['id'], row['match_explanation'].get('words')) for row in reply['matches']},
                  reply['sources'][0].get('words'), reply['sources'][0].get('subject_words_omitted'),
                  reply['sources'][0].get('language_unknown')) for reply in replies]
        self.assertEqual(found[0], found[1], term)
        self.assertEqual(replies[0]['outcome'], 'complete', replies[0]['sources'])
        return replies[0]

    def ids(self, term, **args):
        return [row['id'] for row in self.both(term, **args)['matches']]


class WordRules(Case):
    def test_a_singular_word_finds_the_plural_after_the_whole_word(self):
        self.fill(*[(statement, f'plural{n}', f'The requirements of pump {n}') for n in range(5)],
                  (statement, 'single', 'One requirement of the valve'), (statement, 'box', 'One box'),
                  ("UPDATE src_source_passage SET summary='All requirements'",))
        reply = self.both('requirement', kinds=['statement', 'passage'])
        self.assertEqual(reply['matches'][0]['id'], 'single')
        self.assertEqual(len(reply['matches']), 7)
        self.assertEqual(reply['sources'][0]['words'], {'all typed words': 1, 'word beginnings': 6})
        self.assertEqual({row['id']: row['match_explanation']['words'] for row in reply['matches']}['plural0'], 'word beginnings')
        self.assertEqual(self.ids('requirement', kinds=['passage']), ['p'])
        self.assertEqual(self.ids('requirements', kinds=['statement'])[-1], 'single')
        self.assertEqual(self.ids('boxes'), [])

    def test_a_question_with_one_subject_word_gives_the_records_of_the_word(self):
        self.fill(*[(statement, f's{n}', f'Modularity is property {n}') for n in range(3)],
                  (statement, 'asked', 'What is modularity in the glossary'), (statement, 'other', 'A pump'),
                  (statement, 'fr', 'ÉTANCHÉITÉ du joint'), (page, 'd1', "Contrôle de l'étanchéité du joint", 1),
                  (page, 'd2', 'A pump', 2))
        wanted = set(self.ids('modularity'))
        self.assertEqual(len(wanted), 4)
        for term in ('What is modularity', 'What is modularity?', '(modularity)?'):
            self.assertEqual(set(self.ids(term)), wanted, term)
        self.assertEqual(self.ids('What is modularity')[0], 'asked')
        self.assertEqual(set(self.ids("Qu'est-ce que l'étanchéité ?")), {'fr', 'd1'})
        self.assertNotIn('subject_words_omitted', self.both('What is modularity?')['sources'][0])
        # A text without a subject word keeps the rule for all typed words.
        self.assertEqual(self.both('What is', kinds=['statement'])['sources'][0]['words'], {'all typed words': 1})

    def test_any_subject_word_runs_last_and_the_reply_names_it(self):
        self.fill((statement, 'g', 'Gasket torque table'), (statement, 'm', 'mutation testing of code'),
                  (statement, 'n', 'mutation of a gene'))
        reply = self.both('gasket zirconium', kinds=['statement'])
        self.assertEqual([row['id'] for row in reply['matches']], ['g'])
        self.assertEqual(reply['sources'][0]['words'], {'all typed words': 0, 'word beginnings': 0, 'any subject word': 1})
        self.assertNotIn('subject_words_omitted', reply['sources'][0])
        self.assertEqual(reply['matches'][0]['match_explanation']['words'], 'any subject word')
        compact = self.call('indexed', 'gasket zirconium', kinds=['statement'], detail='references', page_size=5)
        self.assertEqual(compact['sources'][0]['words'], reply['sources'][0]['words'])
        for term in ('mutation testing', 'mutation testing?', '(mutation testing)', '"mutation testing?"'):
            self.assertEqual(self.ids(term, kinds=['statement']), ['m'], term)
        state = self.both('mutation testing?', kinds=['statement'])['sources'][0]
        self.assertEqual(state['subject_words_omitted'], ['mutation', 'testing'])
        self.assertNotIn('any subject word', state['words'])
        self.assertIn('outside this result', self.call('indexed', 'mutation testing', kinds=['statement'])['sources'][0]['action'])

    def test_a_singular_word_beside_an_absent_word_finds_the_plural(self):
        self.fill((statement, 'r', 'The requirements of the pump'), (statement, 'b', 'Bearings need oil'), (statement, 'x', 'A valve'))
        for term, ident in (('requirement zirconium', 'r'), ('bearing zirconium', 'b'), ('What is a bearing failure?', 'b')):
            reply = self.both(term)
            self.assertEqual([row['id'] for row in reply['matches']], [ident], term)
            self.assertEqual(reply['sources'][0]['words']['beginning of any subject word'], 1)
            self.assertEqual(reply['matches'][0]['match_explanation']['words'], 'beginning of any subject word')
        self.assertEqual(self.ids('zirconium ladle'), [])
        # A record with one whole word comes alone, and the state names the words of the records outside.
        state = self.both('valve bearing', kinds=['statement'])['sources'][0]
        self.assertEqual((state['words'], state['subject_words_omitted']),
                         ({'all typed words': 0, 'word beginnings': 0, 'any subject word': 1}, ['valve', 'bearing']))
        # The word search beside the vectors uses the same rules.
        for alias in self.databases:
            reply = self.call(alias, 'What is a bearing failure?', mode='hybrid')
            self.assertEqual([row['id'] for row in reply['matches']], ['b'])

    def test_a_request_without_a_term_selects_by_its_filters(self):
        self.fill((statement, 'a', 'pump', 'fr'), (statement, 'b', 'valve', 'en'), (page, 'd', 'pump', 1, 'fr'), (page, 'e', 'oil', 2, 'en'))
        for term in ('', '  '):
            self.assertEqual(set(self.ids(term, language='fr')), {'a', 'd'})
            self.assertEqual(set(self.ids(term, kinds=['statement'])), {'a', 'b'})

    def test_a_unit_and_a_number_stay_whole_words(self):
        self.assertEqual(dict(word_steps('bolt M8 5 bar'))['word beginnings'],
                         [[('bolt', True)], [('m8', False)], [('5', False)], [('bar', False)]])
        self.fill((statement, 'a', 'bolt M8 with 5 bar'), (statement, 'b', 'bolt M80 with 5 barrels'))
        self.assertEqual(self.ids('bolt M8'), ['a'])

    def test_a_word_beside_a_run_without_spaces_stays_a_whole_word(self):
        self.fill((statement, 'whole', 'art 構造物の溶接部検査を実施する'), (statement, 'inside', 'part 構造物の溶接部検査を実施する'))
        self.assertEqual(self.ids('art 溶接部検査'), ['whole'])
        self.assertEqual(set(self.ids('溶接部検査')), {'whole', 'inside'})

    def test_a_long_text_without_its_first_words_ends(self):
        self.fill((statement, 'a', 'pump'))
        words = ' '.join(f'word{chr(97 + n // 26)}{chr(97 + n % 26)}' for n in range(200))
        self.assertEqual(self.ids(words + ' pump'), ['a'])

    def test_a_nul_character_separates_two_words(self):
        self.fill((statement, 'a', 'gasket torque'), (page, 'd1', 'gasket torque', 1))
        for mode in ('auto', 'phrase', 'exact', 'prefix', 'substring'):
            with self.subTest(mode=mode):
                reply = self.call('indexed', 'gasket\0torque', mode=mode)
                self.assertEqual(reply['outcome'], 'complete', reply['sources'])
        self.assertEqual(set(self.ids('gasket\0torque')), {'a', 'd1'})


class Filters(Case):
    def setUp(self):
        super().setUp()
        self.fill((statement, 'us', 'mutation testing alpha', 'en-US'), (statement, 'en', 'mutation testing beta', 'en'),
                  (statement, 'fr', 'mutation testing gamma', 'fr'), (statement, 'none', 'mutation testing delta'),
                  (page, 'd-en', 'mutation testing page', 1, 'en'), (page, 'd-none', 'mutation testing sheet', 2),
                  ("INSERT INTO subject(subject_id,name) VALUES('q','Qualité 100% checked')",),
                  ("INSERT INTO statement_subject(statement_id,subject_id) VALUES('en','q')",))

    def test_a_language_takes_its_regions_and_the_reply_counts_the_records_without_a_language(self):
        for language in ('en', 'EN'):
            reply = self.both('mutation testing', language=language)
            self.assertEqual({row['id'] for row in reply['matches']}, {'us', 'en', 'd-en'})
            state = reply['sources'][0]
            self.assertEqual(state['language_unknown'], 2)
            self.assertIn('2 further matches record no language. The language "und" selects them.', state['action'])
        self.assertEqual(set(self.ids('mutation testing', language='en-us')), {'us'})
        reply = self.both('mutation testing', language='und')
        self.assertEqual({row['id'] for row in reply['matches']}, {'none', 'd-none'})
        self.assertNotIn('language_unknown', reply['sources'][0])
        compact = self.call('indexed', 'mutation testing', language='en', detail='references')
        self.assertEqual(compact['sources'][0]['language_unknown'], 2)

    def test_a_subject_filter_reads_accents_and_signs_as_text(self):
        for subject in ('Qualité', 'qualite', 'QUALITÉ 100%'):
            self.assertEqual(self.ids('mutation', subject=subject, kinds=['statement']), ['en'], subject)
        for subject in ('%x', '_', 'Qualité_100'):
            self.assertEqual(self.ids('mutation', subject=subject, kinds=['statement']), [], subject)


if __name__ == '__main__':
    unittest.main()
