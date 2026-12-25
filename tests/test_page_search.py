"""Page search: ranking, added forms, contents pages, equal files and result fields. Every row is invented."""
from contextlib import closing, redirect_stdout
import io
from pathlib import Path
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'kb'))
import discovery
import mcp_catalog
import resource_store
import search_index
from discovery import listing_role, search_discoveries

CONTENTS = '''Table of Contents
1 Scope ........................................ 1
2 Valve inspection ............................. 4
3 Valve inspection records ..................... 9
4 Valve inspection intervals ................... 12
'''
INDEX = '''Index
actuator, 4, 12
bearing, 7
gasket, 3, 15-17
valve inspection, 4, 9, 12
washer, 21
'''


class PageSearch(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name).resolve()/'pages.sqlite3'
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        for name in ('schema.sql', 'ontology.sql', 'discovery.sql'):
            self.db.executescript((ROOT/'kb'/name).read_text(encoding='utf-8'))
        self.db.executescript("""
            INSERT INTO source_document(document_id,issuer,title) VALUES('D','Fixture','Fixture');
            INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url)
                VALUES('E','D','1','fixture','urn:fixture');
            INSERT INTO document_section(section_id,edition_id,locator) VALUES('S','E','all');
            INSERT INTO src_source_passage(passage_id,section_id,ordinal,locator) VALUES('P','S',0,'all');
            INSERT INTO kb_domain(domain_id,label) VALUES('d','fixture');
        """)

    def source(self, source_id, pages, digest=None, title='Fixture manual', language='en'):
        digest = digest or (source_id.encode().hex() + '0'*64)[:64]
        self.db.execute("INSERT INTO discovery_source(source_id,edition_id,source_sha256,source_kind,title,"
                        "discovery_status,text_status,ocr_status,updated_at) "
                        "VALUES(?,'ed',?,'pdf',?,'ready','extracted_text','not_applicable','t')",
                        (source_id, digest, title))
        for number, content in pages.items():
            self.db.execute("INSERT INTO discovery_record(discovery_id,source_id,edition_id,source_sha256,source_kind,"
                            "locator,page_number,language,source_title,content,ngram_text,discovery_status,"
                            "text_status,ocr_status,created_at) "
                            "VALUES(?,?,'ed',?,'pdf',?,?,?,?,?,?,'ready','extracted_text','not_applicable','t')",
                            (f'{source_id}:{number}', source_id, digest, f'PDF physical page {number}', number, language,
                             title, content, discovery._ngram_text(content)))
        self.db.commit()

    def entity(self, entity_id, forms, valid_until=None):
        self.db.execute("INSERT INTO kb_entity(entity_id,kind) VALUES(?,'concept')", (entity_id,))
        meaning = 'm:' + entity_id
        self.db.execute("INSERT INTO kb_meaning(meaning_id,entity_id,domain_id,definition,authority,passage_id,valid_until) "
                        "VALUES(?,?,'d','invented','domain_passage','P',?)", (meaning, entity_id, valid_until))
        for form, language, form_type in forms:
            form_id = f'f:{language}:{form}'
            self.db.execute('INSERT OR IGNORE INTO kb_lexical_form(form_id,written_form,language,normalized) '
                            'VALUES(?,?,?,?)', (form_id, form, language, form.casefold()))
            self.db.execute('INSERT INTO kb_meaning_form(meaning_id,form_id,form_type) VALUES(?,?,?)',
                            (meaning, form_id, form_type))
        self.db.commit()

    def search(self, query, **args):
        rows, state = search_discoveries(self.db, {'query': query, 'page_size': 20, **args})
        self.assertEqual(state['outcome'], 'complete', state)
        return rows, state

    def found(self, query, **args):
        return [(row['source_id'], row['page_number']) for row in self.search(query, **args)[0]]

    def test_abbreviation_finds_the_long_form_after_the_typed_term(self):
        self.entity('x:Coverage', [('modified condition/decision coverage', 'en', 'canonical'),
                                   ('MC/DC', 'en', 'abbreviation'), ('couverture MC/DC', 'fr', 'synonym')])
        self.source('A', {1: 'Modified condition/decision coverage. Modified condition/decision coverage again.',
                          2: 'The plan requires MC/DC for level A code, among many other words of this long page.',
                          3: 'Statement coverage only.'})
        rows, state = self.search('MC/DC')
        self.assertEqual([row['page_number'] for row in rows], [2, 1])
        self.assertEqual(rows[1]['added_forms'], [
            {'entity_id': 'x:Coverage', 'label': 'modified condition/decision coverage',
             'form': 'modified condition/decision coverage', 'language': 'en'}])
        self.assertNotIn('added_forms', rows[0])
        self.assertEqual([group['entity_id'] for group in state['added_forms']], ['x:Coverage'])
        for mode in ('exact', 'phrase'):
            self.assertEqual(self.found('MC/DC', mode=mode), [('A', 2)])

    def test_shared_form_expands_each_entity_and_shows_the_end_of_a_meaning(self):
        self.entity('x:Snapshot', [('snapshot', 'en', 'canonical'), ('table image', 'en', 'synonym')])
        self.entity('x:Checkpoint', [('checkpoint', 'en', 'canonical'), ('snapshot', 'en', 'synonym')])
        self.entity('x:Old', [('retired copy', 'en', 'canonical'), ('snapshot', 'en', 'synonym')], '2001-01-01')
        self.source('A', {1: 'A table image.', 2: 'A checkpoint.', 3: 'A retired copy.', 4: 'A snapshot.'})
        rows, state = self.search('Snapshot')
        self.assertEqual({row['page_number'] for row in rows}, {1, 2, 3, 4})
        self.assertEqual(rows[0]['page_number'], 4)
        named = {row['page_number']: [item['entity_id'] for item in row.get('added_forms', [])] for row in rows}
        self.assertEqual(named, {1: ['x:Snapshot'], 2: ['x:Checkpoint'], 3: ['x:Old'], 4: []})
        groups = {group['entity_id']: group['forms'] for group in state['added_forms']}
        self.assertEqual(list(groups), ['x:Checkpoint', 'x:Old', 'x:Snapshot'])
        # The question gives no date: the ended form keeps its place and shows its end, and no form gets a date.
        self.assertEqual({name: [form.get('valid_until') for form in forms] for name, forms in groups.items()},
                         {'x:Checkpoint': [None], 'x:Old': ['2001-01-01'], 'x:Snapshot': [None]})
        old, = [row for row in rows if row['page_number'] == 3]
        self.assertEqual(old['added_forms'][0]['valid_until'], '2001-01-01')
        self.assertFalse(any('valid_from' in form for forms in groups.values() for form in forms))
        tables = {row[0] for row in self.db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        self.assertEqual([group['entity_id'] for group in discovery.expand_query(self.db, 'snapshot', tables, '2020-01-01')],
                         ['x:Checkpoint', 'x:Snapshot'])

    def test_a_form_shows_the_end_of_its_entity(self):
        self.entity('x:Ended', [('zorkel', 'en', 'canonical'), ('blimpet', 'en', 'synonym')])
        self.entity('x:Both', [('grommet', 'en', 'canonical'), ('eyelet', 'en', 'synonym')], '2012-01-01')
        self.db.execute("UPDATE kb_entity SET valid_from='2001-01-01',valid_until='2015-01-01'")
        self.source('A', {1: 'The blimpet turns.', 2: 'The eyelet holds.'})
        for term, end in (('zorkel', '2015-01-01'), ('grommet', '2012-01-01')):
            rows, state = self.search(term)
            form, = state['added_forms'][0]['forms']
            self.assertEqual((form['valid_from'], form['valid_until']), ('2001-01-01', end))
            self.assertEqual(rows[0]['added_forms'][0]['valid_until'], end)

    def test_a_singular_word_beside_an_absent_word_finds_the_plural(self):
        self.source('A', {1: 'Gearboxes turn.', 2: 'A pump.'})
        rows, state = self.search('gearbox zirconium')
        self.assertEqual([row['page_number'] for row in rows], [1])
        self.assertEqual(state['words']['beginning of any subject word'], 1)
        self.source('B', {1: 'Zirconium is hard.'})
        rows, state = self.search('gearbox zirconium')
        self.assertEqual([(row['source_id'], row['page_number']) for row in rows], [('B', 1)])
        self.assertEqual(state['subject_words_omitted'], ['gearbox', 'zirconium'])

    def test_uppercase_form_compares_with_case(self):
        self.entity('x:Technology', [('information technology', 'en', 'canonical'), ('IT', 'en', 'abbreviation')])
        self.source('A', {1: 'When it rains, it stops.', 2: 'The IT department.', 3: 'Information technology.'})
        self.assertEqual(self.found('information technology'), [('A', 3), ('A', 2)])

    def test_frequent_uppercase_form_finds_each_page(self):
        self.entity('x:Technology', [('information technology', 'en', 'canonical'), ('IT', 'en', 'abbreviation')])
        self.source('A', {page: 'The IT department.' for page in range(1, 5)})
        self.assertEqual(self.found('information technology'), [('A', page) for page in range(1, 5)])

    def test_every_added_form_and_every_word_of_a_question_counts(self):
        self.entity('x:Many', [('many names', 'en', 'canonical')] + [(f'name{n:03}x', 'en', 'synonym') for n in range(95)])
        self.source('A', {n + 1: f'Page about name{n:03}x.' for n in range(95)})
        self.assertEqual(self.search('many names')[1]['count'], 95)
        self.source('B', {1: 'The word w39x stands here.'})
        question = ' '.join(f'w{n}x' for n in range(40))
        self.assertEqual(self.found(question), [('B', 1)])

    def test_question_marks_and_quotation_marks_are_no_pattern(self):
        self.source('A', {1: 'A valve (type B) opens.', 2: 'Unrelated.'})
        for query in ('valve (type B)', 'valve "type" B', 'opens?', 'Does the valve (type B) open?'):
            with self.subTest(query=query):
                self.assertEqual(self.found(query), [('A', 1)])
        for query in ('*', '"', '?'):
            with self.subTest(query=query):
                self.assertEqual(search_discoveries(self.db, {'query': query})[1]['outcome'], 'incomplete')

    def test_a_cut_evidence_list_names_the_count_of_the_other_entries(self):
        for count, last in ((999, 998), (1000, 999), (1001, '[1 more entries]'), (2500, '[1500 more entries]')):
            with self.subTest(count=count):
                self.assertEqual(discovery._bounded_json(list(range(count)))[-1], last)

    def test_discovery_record_pages_reach_each_record_and_the_whole_text(self):
        text = ''.join(f'{n:04}' for n in range(700))
        self.source('A', {n: text if n == 230 else f'Text {n}.' for n in range(1, 251)})
        seen, offset = [], 0
        while offset is not None:
            part = discovery.get_discovery(self.db, 'A', offset=offset)
            self.assertEqual(part['total'], 250)
            seen += [row['page_number'] for row in part['records']]
            offset = part['next_offset']
        self.assertEqual(seen, list(range(1, 251)))
        read, offset = '', 0
        while offset is not None:
            row, = discovery.get_discovery(self.db, 'A', record_id='A:230', limit=1000, text_offset=offset)['records']
            read += row['content']
            offset = row.get('next_text_offset')
        self.assertEqual(read, text)
        for name in ('offset', 'text_offset'):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, name):
                discovery.get_discovery(self.db, 'A', **{name: -1})

    def test_translation_and_unspaced_script(self):
        self.entity('x:Test', [('regression testing', 'en', 'canonical'), ('回帰試験', 'ja', 'canonical'),
                               ('teste de regressão', 'pt', 'canonical')])
        self.source('A', {1: 'Automated regression testing.'})
        self.source('B', {1: '過去の回帰試験を実施する。'}, language='ja')
        self.source('C', {1: 'O teste de regressao automatizado.'}, language='pt')
        for query in ('regression testing', '回帰試験', 'Teste de Regressao'):
            with self.subTest(query=query):
                self.assertEqual({source for source, _ in self.found(query)}, {'A', 'B', 'C'})
        self.assertEqual(self.found('回帰試験')[0], ('B', 1))
        self.assertEqual(self.found('regression testing', language='ja'), [('B', 1)])

    def test_sound_mark_separates_japanese_words(self):
        self.assertNotEqual(discovery._words('パス'), discovery._words('バス'))
        self.assertEqual(discovery._words('Gerência'), discovery._words('gerencia'))

    def test_contents_and_index_pages_rank_last_on_each_page_of_results(self):
        self.source('A', {1: CONTENTS, 2: INDEX, 3: 'One long page about a valve inspection. ' + 'Other words follow. '*60,
                          4: 'Revalve inspections follow.'})
        rows, state = self.search('valve inspection')
        self.assertEqual([(row['page_number'], row.get('page_role')) for row in rows][:2], [(3, None), (4, None)])
        self.assertEqual({row['page_number']: row.get('page_role') for row in rows[2:]}, {1: 'contents', 2: 'index'})
        self.assertEqual(state['count'], 4)
        scores = [row['score'] for row in rows]
        self.assertEqual(scores, sorted(scores, reverse=True))
        for catalog_order in (False, True):
            whole = [row['discovery_id'] for row in search_discoveries(
                self.db, {'query': 'valve inspection', 'page_size': 20}, catalog_order=catalog_order)[0]]
            paged = [search_discoveries(self.db, {'query': 'valve inspection', 'page_size': 1, 'offset': offset},
                                        catalog_order=catalog_order)[0][0]['discovery_id'] for offset in range(4)]
            self.assertEqual(paged, whole)

    def test_listing_role_keeps_prose_and_tables(self):
        self.assertEqual(listing_role(CONTENTS), 'contents')
        self.assertEqual(listing_role(INDEX), 'index')
        self.assertEqual(listing_role('Inhaltsverzeichnis\nZweck      2\nAufbau      5\nBegriffe      9'), 'contents')
        self.assertEqual(listing_role('目次\n1. 改訂の目的\n2. 改訂の対象\n3. 改訂例'), 'contents')
        for text in ('', 'Contents of the vessel were measured in 2004, 2005 and 2006.',
                     'Results\n' + '\n'.join(f'run {n}    {value}' for n, value in enumerate((9, 3, 7, 1, 8, 2, 6, 4, 5))),
                     'See Smith, 12, and the report.\nThe load grows... then it falls.'):
            with self.subTest(text=text[:20]):
                self.assertEqual(listing_role(text), '')

    def test_equal_files_give_one_row_that_names_the_other_sources(self):
        for source in ('A', 'B', 'C'):
            self.source(source, {1: 'Pump curve data.', 2: 'Pump curve limits.'}, digest='a'*64)
        self.source('Z', {1: 'Pump curve data.'})
        rows, state = self.search('pump curve')
        self.assertEqual(state['count'], 3)
        by_key = {(row['source_id'], row['page_number']): row.get('other_source_ids') for row in rows}
        self.assertEqual(by_key, {('A', 1): ['B', 'C'], ('A', 2): ['B', 'C'], ('Z', 1): None})
        self.assertEqual(self.found('pump curve', source_id='B'), [('B', 1), ('B', 2)])

    def test_row_holds_excerpt_around_the_match_and_stored_passage(self):
        self.source('A', {7: 'Filler words here. '*80 + 'The torque   wrench needs a calibration. ' + 'More words. '*80,
                          8: 'Torque wrench.'}, title='Tool manual')
        self.db.execute("INSERT INTO src_source_passage(passage_id,section_id,ordinal,locator) "
                        "VALUES('psg:A:page-000007','S',7,'PDF physical page 7')")
        rows = {row['page_number']: row for row in self.search('torque wrench')[0]}
        row = rows[7]
        self.assertIn('torque wrench needs a calibration', row['excerpt'])
        self.assertLessEqual(len(row['excerpt']), discovery.EXCERPT_LIMIT)
        self.assertEqual((row['source_id'], row['title'], row['locator'], row['passage_id']),
                         ('A', 'Tool manual', 'PDF physical page 7', 'psg:A:page-000007'))
        self.assertNotIn('passage_id', rows[8])

    def test_search_kbs_returns_the_most_relevant_page_first(self):
        self.entity('x:Audit', [('audit trail', 'en', 'canonical'), ('piste', 'fr', 'synonym')])
        self.source('A', {1: 'audit trail ' + 'unrelated words fill this page '*80, 2: 'audit trail audit trail',
                          3: 'une piste'})
        catalog = {'fixture': {'tools': mcp_catalog.capabilities(self.db)[1]}}
        dispatch = mcp_catalog.catalog_dispatch(catalog, None)
        args = dict(term='audit trail', sources=['fixture'], kinds=['discovery'], page_size=5)
        result = dispatch({'fixture': self.db}, 'search_kbs', args)
        self.assertEqual([row['record']['page_number'] for row in result['matches']], [2, 1, 3])
        compact = dispatch({'fixture': self.db}, 'search_kbs', dict(args, detail='references'))
        self.assertEqual([row['metadata']['page_number'] for row in compact['matches']], [2, 1, 3])
        self.assertEqual(compact['matches'][2]['match_explanation']['added_forms'][0]['entity_id'], 'x:Audit')

    def test_file_check_repeats_only_after_a_change(self):
        with closing(sqlite3.connect(self.path)) as reader, tempfile.TemporaryDirectory() as cache, \
                patch.dict(os.environ, XDG_CACHE_HOME=cache), patch.object(mcp_catalog, 'CHECKED_FILES', {}), \
                patch.object(mcp_catalog, 'capabilities', return_value=(['statements'], ['statements'])) as check:
            for _ in range(2):
                self.assertEqual(mcp_catalog.checked_capabilities(reader, self.path),
                                 (['statements'], ['statements']))
            self.assertEqual(check.call_count, 1)
            self.source('A', {1: 'A changed file.'})
            mcp_catalog.checked_capabilities(reader, self.path)
            self.assertEqual(check.call_count, 2)

    def test_new_process_skips_the_check_of_a_file_that_the_index_build_checked(self):
        with closing(resource_store.dbopen(self.path)) as reader, tempfile.TemporaryDirectory() as cache, \
                patch.dict(os.environ, XDG_CACHE_HOME=cache), \
                patch.object(mcp_catalog, 'check_file', wraps=mcp_catalog.check_file) as check:
            def checks_of_a_new_process():
                check.reset_mock()
                with patch.object(mcp_catalog, 'CHECKED_FILES', {}):
                    mcp_catalog.checked_capabilities(reader, self.path)
                return check.call_count
            self.assertEqual(checks_of_a_new_process(), 1)
            self.assertFalse(mcp_catalog.passed_check_file(self.path).exists())      # a server writes no file
            with redirect_stdout(io.StringIO()) as out:
                search_index.main(['build', '--db', str(self.path)])
            self.assertIn("'file_checked': True", out.getvalue())
            self.assertEqual(checks_of_a_new_process(), 0)
            self.source('A', {1: 'A changed file.'})
            self.assertEqual(checks_of_a_new_process(), 1)
            mcp_catalog.passed_check_file(self.path).write_text('no JSON', encoding='utf-8')
            self.assertEqual(checks_of_a_new_process(), 1)

    def test_failed_file_check_stays_out_of_the_cache(self):
        with tempfile.TemporaryDirectory() as cache, patch.dict(os.environ, XDG_CACHE_HOME=cache), \
                patch.object(mcp_catalog, 'check_file', side_effect=ValueError('SQLite integrity check failed')):
            with self.assertRaisesRegex(ValueError, 'integrity check failed'):
                mcp_catalog.store_file_check(self.path)
            self.assertFalse(mcp_catalog.passed_check_file(self.path).exists())


if __name__ == '__main__':
    unittest.main()
