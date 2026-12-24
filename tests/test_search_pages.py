"""Pages of a search: the union of all pages equals the set of the matches. Every row is invented."""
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
import search_index
from discovery import _ngram_text
from mcp_catalog import catalog_dispatch
from search_index import build_index, _cache_path

TOOLS = ['facts', 'fact_record', 'passage_source', 'passages', 'statement_source', 'statements', 'discovery_record']
FACTS, PAGES = 1300, 420
ALL = {('fact', f'f{n:05}') for n in range(FACTS)} | {('discovery', f'd{n:05}') for n in range(PAGES)}


def create(path, facts=FACTS, pages=PAGES, word='bearing'):
    with closing(sqlite3.connect(path)) as db:
        for name in ('schema.sql', 'ontology.sql', 'discovery.sql'):
            db.executescript((ROOT / 'kb' / name).read_text(encoding='utf-8'))
        db.executescript("""
            INSERT INTO source_document(document_id,issuer,title) VALUES('doc','Fixture','Guide');
            INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url)
                VALUES('ed','doc','v1','fixture','urn:guide');
            INSERT INTO document_section(section_id,edition_id,locator) VALUES('sec','ed','all');
            INSERT INTO src_source_passage(passage_id,section_id,locator,summary) VALUES('p','sec','row 1','Manual');
            INSERT INTO discovery_source(source_id,edition_id,source_kind,discovery_status,text_status,ocr_status,updated_at)
                VALUES('manual','ed','pdf','ready','extracted_text','not_applicable','t');
        """)
        db.executemany("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,language,origin,passage_id) "
                       "VALUES(?,'part','hasLabel',?,'literal','en','asserted','p')",
                       [(f'f{n:05}', f'steel {word} number{n}' + ' steel' * (n % 7)) for n in range(facts)])
        db.executemany("INSERT INTO discovery_record(discovery_id,source_id,edition_id,source_sha256,source_kind,page_number,"
                       "locator,title,content,ngram_text,discovery_status,text_status,ocr_status,created_at) "
                       "VALUES(?,'manual','ed',?,'pdf',?,?,'',?,?,'ready','extracted_text','not_applicable','t')",
                       [(f'd{n:05}', 'a' * 64, n + 1, f'page {n + 1}', f'The steel {word} of page{n}.' + ' steel' * (n % 5),
                         _ngram_text(f'steel {word}'))
                        for n in range(pages)])
        db.commit()


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        change = patch.dict(os.environ, XDG_CACHE_HOME=str(self.root / 'cache'), XDG_CONFIG_HOME=str(self.root / 'config'))
        change.start()
        self.addCleanup(change.stop)
        catalog_search.RANKINGS.clear()
        self.databases, self.paths = {}, {}

    def add(self, alias, index=True, **rows):
        path = self.paths[alias] = self.root / f'{alias}.sqlite3'
        create(path, **rows)
        if index:
            build_index(path)
        db = self.databases[alias] = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
        db.row_factory = sqlite3.Row
        self.addCleanup(db.close)
        self.dispatch = catalog_dispatch({name: {'tools': TOOLS} for name in self.paths}, None)

    def write(self, alias, *statements):
        with closing(sqlite3.connect(self.paths[alias])) as writer:
            for statement in statements:
                writer.execute(*statement) if isinstance(statement, tuple) else writer.execute(statement)
            writer.commit()

    def call(self, term, **args):
        args = {'page_size': 100, 'sources': list(self.paths), **args}
        return self.dispatch(self.databases, 'search_kbs', dict(term=term, **args))

    def union(self, term, complete=True, **args):
        """Read all pages through the continuation and check their order."""
        rows, totals, page = [], set(), self.call(term, **args)
        while True:
            if complete:
                self.assertEqual(page['outcome'], 'complete', page['sources'])
            rows += [(row['kb'], row['kind'], row['id']) for row in page['matches']]
            totals.add(page['page']['total'])
            if not page['page']['has_more']:
                break
            self.assertEqual(page['page']['next_offset'], len(rows))
            self.assertTrue(page['page']['snapshot'])
            page = self.call(term, offset=page['page']['next_offset'], snapshot=page['page']['snapshot'], **args)
        self.assertEqual(len(rows), len(set(rows)), 'a row stands on two pages')
        self.assertEqual(totals, {len(rows)}, 'the total changed')
        self.assertIsNone(page['page']['next_offset'])
        return rows


class Pages(Case):
    def test_each_word_mode_reaches_each_match(self):
        self.add('one')
        for mode, term in (('auto', 'steel bearing'), ('auto', '"steel bearing"'), ('phrase', 'steel bearing'),
                           ('prefix', 'bear'), ('substring', 'earin'), ('wildcard', 'bear*'),
                           ('auto', 'which bearing has the turquoise colour?')):
            with self.subTest(mode=mode, term=term):
                rows = self.union(term, mode=mode)
                self.assertEqual({row[1:] for row in rows}, ALL)

    def test_exact_and_typo_reach_each_fact(self):
        self.add('one')
        self.assertEqual(self.union('f00007', mode='exact'), [('one', 'fact', 'f00007')])
        self.assertEqual(self.union('d00007', mode='exact', kinds=['discovery']), [('one', 'discovery', 'd00007')])
        rows = self.union('baering', mode='typo', kinds=['fact'])
        self.assertEqual({row[1:] for row in rows}, {row for row in ALL if row[0] == 'fact'})

    def test_vector_modes_reach_each_match(self):
        self.add('one')
        # Each third fact and each second page have a vector. The other records come from the word search.
        vectors = ([('fact', f'f{n:05}', None, 1 - n / 1e4) for n in range(0, FACTS, 3)]
                   + [('discovery', f'd{n:05}', None, .5 - n / 1e4) for n in range(0, PAGES, 2)]
                   + [('discovery', 'removed', None, .1)])
        with patch.object(catalog_search, 'vector_search', lambda *_: (list(vectors), dict(index='ready', outcome='complete'))):
            rows = self.union('steel bearing part', mode='semantic')
            self.assertEqual({row[1:] for row in rows}, {(kind, ident) for kind, ident, _, _ in vectors} - {('discovery', 'removed')})
            self.assertEqual({row[1:] for row in self.union('steel bearing part', mode='hybrid')}, ALL)
            first = self.call('steel bearing part', mode='hybrid', page_size=1)['matches'][0]
            self.assertEqual(first['match_explanation']['method'], 'vector similarity and word search')
            self.assertGreater(first['similarity'], .99)

    def test_pages_stand_between_the_other_kinds(self):
        self.add('one')
        kinds = [row[1] for row in self.union('steel bearing')][:20]
        self.assertEqual({kinds.count('fact'), kinds.count('discovery')}, {10})

    def test_several_sources_give_one_order(self):
        self.add('one')
        self.add('two', facts=600, pages=0)
        self.add('three', facts=1, pages=3)
        rows = self.union('steel bearing', page_size=97)
        self.assertEqual(len(rows), 1720 + 600 + 4)
        self.assertEqual({row[0] for row in rows[:3]}, {'one', 'two', 'three'})
        self.assertEqual(rows, self.union('steel bearing', page_size=100))

    def test_no_index_reaches_each_match(self):
        self.add('one', index=False)
        rows = self.union('steel bearing', kinds=['fact'])
        self.assertEqual(len(rows), FACTS)

    def test_page_that_starts_past_the_last_match(self):
        self.add('one', facts=3, pages=0)
        for offset, count in ((2, 1), (3, 0), (10 ** 9, 0)):
            with self.subTest(offset=offset):
                page = self.call('bearing', offset=offset)
                self.assertEqual((len(page['matches']), page['page']['total'], page['page']['has_more']), (count, 3, False))
        for name, value in (('offset', -1), ('offset', True), ('page_size', 0), ('page_size', 101), ('link_offset', -1)):
            with self.subTest(name=name, value=value), self.assertRaisesRegex(ValueError, name):
                self.call('bearing', **{name: value})

    def test_contents_pages_follow_the_other_pages_and_stay_reachable(self):
        self.add('one', facts=0, pages=60)
        lines = '\n'.join(f'{n} Steel bearing part {n} ................ {n * 3}' for n in range(1, 12))
        self.write('one', *(("UPDATE discovery_record SET content=? WHERE discovery_id=?",
                             ('Table of Contents\n' + lines, f'd{n:05}')) for n in range(0, 60, 4)))
        rows = [row[2] for row in self.union('steel bearing', page_size=7)]
        self.assertEqual(len(rows), 60)
        self.assertEqual({int(row[1:]) % 4 for row in rows[-15:]}, {0})
        self.assertEqual(rows, [row[2] for row in self.union('steel bearing', page_size=50)])

    def test_a_question_mark_is_no_pattern(self):
        self.add('one')
        for mode in ('auto', 'hybrid', 'phrase'):
            with self.subTest(mode=mode):
                page = self.call('steel bearing?', mode=mode, page_size=5)
                self.assertNotIn('unsupported-mode', page['sources'][0]['indexes'])
                self.assertEqual(page['page']['total'], len(ALL))

    def test_unsupported_part_states_its_reason_and_the_other_part_continues(self):
        self.add('one')
        rows = self.union('baering', mode='typo', complete=False)
        self.assertEqual(len(rows), FACTS)
        state, = self.call('baering', mode='typo')['sources']
        self.assertEqual(state['outcome'], 'incomplete')
        self.assertIn('discovery search accepts plain text', state['reason'])

    def test_time_limit_and_cancellation_give_no_continuation(self):
        self.add('one')
        event = threading.Event()
        event.set()
        cancelled = self.dispatch(self.databases, 'search_kbs', dict(term='bearing', page_size=10, _cancel_event=event))
        with patch.object(catalog_search, 'SEARCH_SECONDS', 0):
            late = self.call('steel bearing')
        for name, page in (('cancelled', cancelled), ('late', late)):
            with self.subTest(name=name):
                self.assertEqual(page['outcome'], 'incomplete')
                self.assertIsNone(page['page']['snapshot'])
        self.assertEqual(len(self.union('steel bearing')), len(ALL))

    def test_next_page_needs_no_new_search_and_a_change_needs_one(self):
        self.add('one')
        first = self.call('steel bearing')
        with patch.object(search_index, 'match_keys', side_effect=AssertionError('second search')):
            second = self.call('steel bearing', offset=100, snapshot=first['page']['snapshot'])
        self.assertEqual(len(second['matches']), 100)
        self.write('one', "DELETE FROM kb_fact WHERE fact_id='f00001'")
        with self.assertRaisesRegex(ValueError, 'snapshot mismatch'):
            self.call('steel bearing', offset=200, snapshot=first['page']['snapshot'])
        self.assertEqual({row[1:] for row in self.union('steel bearing')}, ALL - {('fact', 'f00001')})

    def test_links_of_a_page_have_pages(self):
        self.add('one', facts=0, pages=0)
        self.write('one', *(("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,"
                             "limits,status,acquisition) VALUES(?,'sec','definition',?,'t','','active','fixture')",
                             (f's{n:04}', 'hub' if n == 0 else 'spoke')) for n in range(701)),
                   *(("INSERT INTO statement_relationship(subject_id,predicate,object_id,scope) "
                      "VALUES('s0000','uses',?,'t')", (f's{n:04}',)) for n in range(1, 701)))
        linked, links, offset, calls = [], 0, 0, 0
        while offset is not None:
            page = self.call('hub', link_offset=offset, kinds=['statement'])
            self.assertEqual([row['id'] for row in page['matches']], ['s0000'])
            linked += [row['id'] for row in page['linked'] if row['kind'] == 'statement']
            links += len(page['links'])
            offset, calls = page['link_page']['next_offset'], calls + 1
        self.assertEqual((len(linked), len(set(linked))), (700, 700))
        self.assertGreaterEqual(links, 700)
        self.assertEqual(calls, -(-links // 200))


class StaleIndex(Case):
    def state(self, page):
        state, = page['sources']
        return state

    def test_changed_records_join_the_index(self):
        self.add('one')
        self.write('one', "UPDATE kb_fact SET object='steel gasket' WHERE fact_id='f00003'",
                   "DELETE FROM kb_fact WHERE fact_id='f00004'",
                   "INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,language,origin,passage_id) "
                   "VALUES('new','part','hasLabel','steel bearing','literal','en','asserted','p')")
        page = self.call('steel bearing')
        state = self.state(page)
        self.assertEqual((state['index_cause'], page['outcome']), ('stale', 'complete'))
        self.assertIn('stale-with-changes', state['indexes'])
        self.assertIn('changed records come from the source', state['reason'])
        self.assertEqual({row[1:] for row in self.union('steel bearing')},
                         ALL - {('fact', 'f00003'), ('fact', 'f00004')} | {('fact', 'new')})
        self.assertEqual(self.union('gasket'), [('one', 'fact', 'f00003')])

    def test_every_word_mode_reads_the_changed_record(self):
        self.add('one', facts=20, pages=0)
        self.write('one', "UPDATE kb_fact SET object='turquoise gasket' WHERE fact_id='f00003'")
        for mode, term in (('auto', 'gasket'), ('phrase', 'turquoise gasket'), ('prefix', 'gask'), ('substring', 'aske'),
                           ('wildcard', 'gas*t'), ('wildcard', 'quoise gas*'), ('substring', 'e g'),
                           ('substring', 'oise ga'), ('typo', 'gaskat'), ('auto', 'which gasket would someone order?')):
            with self.subTest(mode=mode, term=term):
                self.assertEqual(self.union(term, mode=mode, kinds=['fact']), [('one', 'fact', 'f00003')])

    def test_the_time_limit_of_a_source_starts_after_the_read_of_its_changes(self):
        self.add('one', facts=20, pages=0)
        self.add('two', facts=5, pages=0)
        self.write('one', "UPDATE kb_fact SET object='steel gasket' WHERE fact_id='f00003'")
        read = search_index._read_changes

        def slow(*args):
            time.sleep(.6)
            return read(*args)
        with patch.object(search_index, '_read_changes', slow), patch.object(catalog_search, 'SOURCE_SECONDS', .5):
            page = self.call('steel', sources=[])
        self.assertEqual((page['outcome'], page['page']['total']), ('complete', 25))

    def test_too_many_changes_and_a_replaced_file_use_the_scan(self):
        self.add('one', facts=30, pages=0)
        self.write('one', "UPDATE kb_fact SET object=object||' gasket'")
        with patch.object(search_index, 'CHANGED_RECORDS', 10):
            page = self.call('gasket', kinds=['fact'])
        self.assertEqual((self.state(page)['index'], page['page']['total']), ('bounded-readonly-fallback', 30))
        self.add('two', facts=5, pages=0)
        other = self.root / 'other.sqlite3'
        create(other, facts=7, pages=0)
        self.databases['two'].close()
        os.replace(other, self.paths['two'])
        db = self.databases['two'] = sqlite3.connect(self.paths['two'].as_uri() + '?mode=ro', uri=True)
        db.row_factory = sqlite3.Row
        self.addCleanup(db.close)
        page = self.call('bearing', sources=['two'], kinds=['fact'])
        self.assertEqual((self.state(page)['index'], page['page']['total']), ('bounded-readonly-fallback', 7))

    def test_annotation_filter_reads_the_changed_record(self):
        self.add('one', facts=4, pages=0)
        self.assertEqual(self.call('', annotation_filters={'quantity_name': 'width'}, kinds=['fact'])['page']['total'], 0)
        self.write('one', """UPDATE kb_fact SET annotations='{"quantities":[{"name":"width","value":3,"unit":"mm"}]}'
                             WHERE fact_id='f00002'""")
        rows = self.union('', annotation_filters={'quantity_name': 'width', 'unit': 'mm', 'minimum': 2}, kinds=['fact'])
        self.assertEqual(rows, [('one', 'fact', 'f00002')])

    def test_search_never_writes_the_index(self):
        self.add('one', facts=4, pages=0)
        self.write('one', "UPDATE kb_fact SET object='gasket' WHERE fact_id='f00002'")
        path = _cache_path(self.paths['one'])
        before = path.read_bytes()
        self.union('gasket')
        self.assertEqual(path.read_bytes(), before)


class Suggestions(Case):
    def test_pages_of_suggestions_reach_each_term_and_add_the_counts_of_the_sources(self):
        self.add('one', facts=30, pages=0)
        self.add('two', facts=40, pages=0)
        seen, offset = [], 0
        while offset is not None:
            page = self.dispatch(self.databases, 'search_autocomplete', dict(term='number', limit=7, offset=offset))
            seen += page['suggestions']
            offset = page['page']['next_offset']
        self.assertEqual((len(seen), page['page']['total']), (40, 40))
        counts = {row['term']: row['documents'] for row in seen}
        self.assertEqual((counts['number3'], counts['number35']), (2, 1))
        for args in (dict(limit=0), dict(limit=21), dict(offset=-1)):
            with self.subTest(**args), self.assertRaisesRegex(ValueError, 'limit'):
                self.dispatch(self.databases, 'search_autocomplete', dict(term='number', **args))


if __name__ == '__main__':
    unittest.main()
