"""Pages of a search: the union of all pages equals the set of the matches. Every row is invented."""
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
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
import file_cache
import row_write
import search_index
import update_kbs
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
        for name, value in (('offset', -1), ('offset', True), ('page_size', -1), ('page_size', '101'), ('link_offset', -1)):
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

    def test_the_caller_sets_the_length_up_to_which_a_text_gives_its_role(self):
        self.add('one', facts=0, pages=3)
        listing = 'Contents\n' + '\n'.join(f'steel bearing {n} ..... {n}' for n in range(1, 9))
        self.write('one', ("UPDATE discovery_record SET content=? WHERE discovery_id='d00001'", (listing,)),
                   "INSERT INTO discovery_fts(discovery_fts) VALUES('rebuild')")
        build_index(self.paths['one'])
        for args, role in (({}, 'contents'), ({'role_text': 100}, None), ({'role_text': 0}, 'contents')):
            for detail in ('full', 'references'):
                with self.subTest(args=args, detail=detail):
                    reply = self.call('steel bearing', detail=detail, **args)
                    rows = {row['id']: row.get('metadata', row.get('record')) for row in reply['matches']}
                    self.assertEqual((len(rows), rows['d00001'].get('page_role')), (3, role))
                    self.assertEqual('up to 100 characters' in rows['d00001'].get('page_role_missing', ''), role is None)
        with self.assertRaisesRegex(ValueError, 'role_text must be 0'):
            self.call('steel bearing', role_text=-1)

    def test_an_object_form_reads_no_table_of_the_names_with_a_current_index(self):
        self.add('one', facts=0, pages=1)
        self.write('one', "INSERT INTO kb_domain(domain_id,label) VALUES('dom','Machines')",
                   "INSERT INTO kb_entity(entity_id,kind) VALUES('x:pump','class')",
                   "INSERT INTO kb_meaning(meaning_id,entity_id,domain_id,definition,authority,passage_id) VALUES"
                   "('m1','x:pump','dom','Moves fluid.','domain_passage','p')",
                   "INSERT INTO kb_lexical_form(form_id,written_form,language,normalized) VALUES('f1','Pump','en','pump')",
                   "INSERT INTO kb_meaning_form(meaning_id,form_id,form_type) VALUES('m1','f1','canonical')",
                   "INSERT INTO kb_fact(fact_id,subject,predicate,object,origin,passage_id) VALUES('k','x:a','x:has','x:pump','asserted','p')")
        read = lambda: self.dispatch(self.databases, 'facts', {'kb': 'one', 'term': 'x:has'})['result'][0]['object_entity']
        scan = read()
        self.assertEqual(scan['canonical_forms'][0]['written_form'], 'Pump')
        build_index(self.paths['one'])
        file_cache._VALUES.clear()
        with patch('discovery._table_values', side_effect=AssertionError('complete read')):
            self.assertEqual(read(), scan)

    def test_an_interrupted_read_of_the_page_roles_keeps_the_order(self):
        import discovery
        points = {('discovery', f'd{n:02}', None): 1 / (60 + n) for n in range(60)}
        pages = {f'd{n:02}': (n, .5) for n in range(60)}
        roles = {n: 'contents' if n % 4 == 0 else '' for n in range(60)}

        def read(db, rowids, limit):
            return {rowid: roles[rowid] for rowid in rowids}
        whole, ranking = (catalog_search.Ranking(points, pages) for _ in range(2))
        with patch.object(discovery, 'page_roles', read):
            whole.advance(None, 60)
            ranking.advance(None, 10)
            with patch.object(discovery, 'page_roles', side_effect=sqlite3.OperationalError('interrupted')), \
                    self.assertRaises(sqlite3.OperationalError):
                ranking.advance(None, 40)
            ranking.advance(None, 60)
        self.assertEqual(ranking.final, whole.final)
        self.assertEqual([int(row[4][1][1:]) % 4 for row in whole.final[-15:]], [0] * 15)

    def test_a_prefix_without_an_index_reaches_each_match(self):
        self.add('one', index=False, facts=30, pages=0)
        self.assertEqual(len(self.union('bear ste', mode='prefix', kinds=['fact'])), 30)
        self.assertEqual(self.union('number17', mode='prefix', kinds=['fact']), [('one', 'fact', 'f00017')])
        for term in ('earing', '*', '???'):
            self.assertEqual(self.union(term, mode='prefix', kinds=['fact']), [])

    def test_a_question_mark_is_no_pattern(self):
        self.add('one')
        for mode in ('auto', 'hybrid', 'phrase'):
            with self.subTest(mode=mode):
                page = self.call('steel bearing?', mode=mode, page_size=5)
                self.assertNotIn('unsupported-mode', page['sources'][0]['indexes'])
                self.assertEqual(page['page']['total'], len(ALL))

    def test_a_nul_character_separates_two_words(self):
        self.add('one')
        for mode in ('auto', 'phrase', 'prefix'):
            with self.subTest(mode=mode):
                self.assertEqual(self.union('steel\0bearing', mode=mode, kinds=['fact']),
                                 self.union('steel bearing', mode=mode, kinds=['fact']))

    def test_unsupported_part_states_its_reason_and_the_other_part_continues(self):
        self.add('one')
        # The corrected word also finds the pages, and a page after the first one continues in the same order.
        self.assertEqual(len(self.union('baering', mode='typo')), len(ALL))
        rows = self.union('bearing', mode='typo', complete=False)
        self.assertEqual(len(rows), FACTS)
        state, = self.call('bearing', mode='typo')['sources']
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


    def test_a_time_limit_inside_a_link_loses_no_link(self):
        self.add('one', facts=0, pages=0)
        self.write('one', *(("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,"
                             "limits,status,acquisition) VALUES(?,'sec','definition',?,'t','','active','fixture')",
                             (f's{n:04}', 'hub' if n == 0 else 'spoke')) for n in range(301)),
                   *(("INSERT INTO statement_relationship(subject_id,predicate,object_id,scope) "
                      "VALUES('s0000','uses',?,'t')", (f's{n:04}',)) for n in range(1, 301)))
        resolve, clock, late, reads = catalog_search.resolve, time.monotonic, [False], [0]

        def interrupted(key, *args):
            reads[0] += 1
            if reads[0] == 50:
                late[0] = True
                raise sqlite3.OperationalError('interrupted')
            return resolve(key, *args)
        linked, offset = [], 0
        with patch.object(catalog_search, 'resolve', interrupted), \
                patch.object(catalog_search.time, 'monotonic', lambda: clock() + 1000 * late[0]):
            while offset is not None:
                page = self.call('hub', link_offset=offset, kinds=['statement'])
                if late[0]:
                    self.assertEqual(page['outcome'], 'incomplete')
                    self.assertEqual(page['link_page']['next_offset'], len(page['linked']))
                late[0] = False
                linked += [row['id'] for row in page['linked'] if row['kind'] == 'statement']
                offset = page['link_page']['next_offset']
        self.assertEqual(sorted(linked), [f's{n:04}' for n in range(1, 301)])

    def test_a_link_page_with_no_progress_names_a_retry(self):
        self.add('one', facts=0, pages=0)
        self.write('one', *(("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,"
                             "limits,status,acquisition) VALUES(?,'sec','definition',?,'t','','active','fixture')",
                             (f's{n}', 'hub' if n == 0 else 'spoke')) for n in range(4)),
                   *(("INSERT INTO statement_relationship(subject_id,predicate,object_id,scope) "
                      "VALUES('s0','uses',?,'t')", (f's{n}',)) for n in range(1, 4)))
        first = self.call('hub', kinds=['statement'])
        clock, late = time.monotonic, False

        def interrupt_links(*_):
            nonlocal late
            late = True
            raise sqlite3.OperationalError('interrupted')

        with patch.object(catalog_search, 'targets', side_effect=interrupt_links), \
                patch.object(catalog_search.time, 'monotonic', lambda: clock() + 1000 * late):
            pause = self.call('hub', link_offset=1, snapshot=first['page']['snapshot'], kinds=['statement'])
        self.assertEqual((pause['outcome'], [row['id'] for row in pause['matches']]), ('incomplete', ['s0']))
        page = pause['link_page']
        self.assertIsNone(page['next_offset'])
        self.assertEqual((page['has_more'], page['continuation']), (True, 'unavailable'))
        self.assertIn('before a new link', pause['links'][0]['reason'])
        retry = page['retry']
        self.assertEqual((retry['tool'], retry['arguments']['link_offset'], retry['arguments']['time_limit']),
                         ('search_kbs', 1, 0))
        self.assertEqual(retry['arguments']['snapshot'], first['page']['snapshot'])
        recovered = self.dispatch(self.databases, retry['tool'], retry['arguments'])
        self.assertEqual(recovered['links'], first['links'][1:])
        self.assertEqual(recovered['outcome'], 'complete')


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

    def times(self, alias, time_text):
        """Give every row one time that is earlier than the build of the index."""
        with closing(sqlite3.connect(self.paths[alias])) as db:
            for table in row_write.time_tables(db):
                if '_last_updated_at' in search_index._columns(db, table):
                    db.execute(f'UPDATE {table} SET _created_at=?,_last_updated_at=?', (time_text, time_text))
            db.commit()

    def test_a_row_written_with_an_earlier_time_counts_as_changed(self):
        """update-kbs writes a package row with the time of the package, which is before the build of the index."""
        self.add('one', index=False, facts=20, pages=0)
        self.write('one', 'DROP TABLE discovery_record', 'DROP TABLE discovery_source')
        self.times('one', '2026-01-01T00:00:00.000000Z')
        package = self.root / 'package.sqlite3'
        shutil.copyfile(self.paths['one'], package)
        with closing(sqlite3.connect(package)) as db:
            db.execute("UPDATE kb_fact SET object='turquoise gasket',_last_updated_at='2026-07-01T00:00:00.000000Z' "
                       "WHERE fact_id='f00003'")
            db.commit()
        build_index(self.paths['one'])
        update_kbs.update(self.paths['one'], package, '2026-06-01T00:00:00Z', now='2026-08-01T00:00:00.000000Z')
        self.assertEqual(self.union('gasket', kinds=['fact']), [('one', 'fact', 'f00003')])
        self.assertEqual(len(self.union('bearing', kinds=['fact'])), 19)

    def test_a_file_with_other_rows_in_the_same_place(self):
        self.add('one', facts=20, pages=0)
        other = self.root / 'other.sqlite3'
        create(other, facts=25, pages=0, word='gasket')
        self.paths['other'] = other
        self.times('other', '2026-01-01T00:00:00.000000Z')
        self.paths['one'].write_bytes(self.paths.pop('other').read_bytes())
        self.assertEqual(len(self.union('gasket', kinds=['fact'])), 25)
        self.assertEqual(self.union('bearing', kinds=['fact']), [])

    def test_a_removed_written_form_leaves_the_search_at_once(self):
        self.add('one', index=False, facts=3, pages=0)
        moment = '2026-01-01T00:00:00.000000Z'
        self.write('one', "PRAGMA foreign_keys=OFF",
                   ("INSERT INTO kb_lexical_form(form_id,written_form,normalized,language,_last_updated_at) "
                    "VALUES('form','spindle','spindle','en',?)", (moment,)),
                   ("INSERT INTO kb_meaning(meaning_id,entity_id,domain_id,definition,authority,passage_id,_last_updated_at) "
                    "VALUES('m','part','d','A part.','domain_passage','p',?)", (moment,)),
                   ("INSERT INTO kb_meaning_form(meaning_id,form_id,form_type,_last_updated_at) "
                    "VALUES('m','form','canonical',?)", (moment,)))
        self.times('one', moment)
        build_index(self.paths['one'])
        self.assertEqual(len(self.union('spindle', kinds=['fact'])), 3)
        self.write('one', "DELETE FROM kb_meaning_form")
        self.assertEqual(self.union('spindle', kinds=['fact']), [])
        self.assertNotIn('until the next build', self.state(self.call('steel'))['reason'])

    def test_an_index_without_row_times_states_its_limit(self):
        self.add('one', facts=5, pages=0)
        with closing(sqlite3.connect(_cache_path(self.paths['one']))) as index:
            index.execute('DROP TABLE search_source_row')
            index.execute("DELETE FROM search_state WHERE key='source_rows'")
            index.commit()
        self.write('one', "UPDATE kb_fact SET object='gasket' WHERE fact_id='f00002'")
        self.assertEqual(self.union('gasket'), [('one', 'fact', 'f00002')])
        self.assertIn('stay as they were until the next build', self.state(self.call('gasket'))['reason'])

    def test_requests_at_the_same_time_share_the_changed_records(self):
        """A cancelled request stops no other request, and no two threads wait for each other."""
        self.add('one', facts=1300, pages=0)
        self.write('one', "UPDATE kb_fact SET object=object||' gasket'")
        self.assertEqual(self.call('gasket', kinds=['fact'])['page']['total'], 1300)
        wrong, answers = [], []

        def search(cancelled):
            with closing(sqlite3.connect(self.paths['one'].as_uri() + '?mode=ro', uri=True)) as db:
                for number in range(25):
                    args = dict(term='gask', mode='substring') if number % 2 else dict(term='steel gasket')
                    if cancelled:
                        args['_cancel_event'] = event = threading.Event()
                        threading.Timer(.002, event.set).start()
                    hits, state = search_index.match_keys(db, 'one', dict(args, kinds=['fact']), time.monotonic() + 60, changes=True)
                    if not cancelled:
                        answers.append(len(hits.rows))
                        if state['index'] != 'stale-with-changes' or len(hits.fields(db, hits.rows[:9])) != 9:
                            wrong.append(state)
        threads = [threading.Thread(target=search, args=(number % 2 == 1,), daemon=True) for number in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)
        self.assertFalse(any(thread.is_alive() for thread in threads), 'the threads wait for each other')
        self.assertEqual((wrong, set(answers), len(answers)), ([], {1300}, 75))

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
        whole = self.dispatch(self.databases, 'search_autocomplete', dict(term='number', limit=0))
        self.assertEqual((len(whole['suggestions']), whole['page']['has_more']), (40, False))
        for args, name in ((dict(limit=-3), 'limit'), (dict(offset=-1), 'offset')):
            with self.subTest(**args), self.assertRaisesRegex(ValueError, name):
                self.dispatch(self.databases, 'search_autocomplete', dict(term='number', **args))



class Coverage(Case):
    """A reply names each part that it shortened or left out, and gives the call that reads it."""

    def evidence(self, rows=2500):
        return {'rows': [f'row {n}' for n in range(rows)], 'note': 'é' * 400_000 + 'end', **{f'key{n:04}': n for n in range(1200)}}

    def test_evidence_parts_give_the_stored_text(self):
        self.add('one', facts=1, pages=3)
        stored = json.dumps(self.evidence(), ensure_ascii=False)
        metadata = json.dumps({'title': 'x' * 1700})
        self.write('one', ("UPDATE discovery_record SET evidence_json=? WHERE discovery_id='d00001'", (stored,)),
                   ('UPDATE discovery_source SET metadata_json=?', (metadata,)))
        row = next(row for row in self.call('bearing', kinds=['discovery'])['matches'] if row['id'] == 'd00001')
        self.assertIs(row['record']['evidence_truncated'], True)
        other = next(row for row in self.call('bearing', kinds=['discovery'])['matches'] if row['id'] == 'd00000')
        self.assertNotIn('evidence_truncated', other['record'])

        def read(**args):
            return self.dispatch(self.databases, 'discovery_record', dict(
                kb='one', source_id='manual', record_id='d00001', **args))['result']

        first = read()
        self.assertEqual((first['records'][0]['evidence_truncated'], first['records'][0]['next_evidence_offset']), (True, 0))
        self.assertEqual((first['metadata_truncated'], first['next_metadata_offset']), (True, 0))
        self.assertNotIn('evidence_truncated', first)
        parts, offset = [], 0
        while offset is not None:
            record = read(evidence_offset=offset)['records'][0]
            parts.append(record['evidence_part'])
            offset = record['next_evidence_offset']
        self.assertEqual((''.join(parts), len(parts), len(parts[0])), (stored, 3, 160_000))
        whole = read(evidence_offset=0, evidence_limit=10**9)['records'][0]
        self.assertEqual((whole['evidence_part'], whole['next_evidence_offset']), (stored, None))
        self.assertEqual(len(read(evidence_offset=0, evidence_limit=7)['records'][0]['evidence_part']), 7)
        reply = read(evidence_offset=0)
        self.assertEqual((reply['metadata_part'], reply['next_metadata_offset']), (metadata, None))
        last = read(evidence_offset=len(stored) + 5)['records'][0]
        self.assertEqual((last['evidence_part'], last['next_evidence_offset']), ('', None))
        for value in (-1, 1.5, '3', True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                read(evidence_offset=value)
        for name in ('limit', 'evidence_limit', 'record_limit'):
            for value in (-1, True, 2.5):
                with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                    read(**{name: value})
        self.assertNotIn('metadata_truncated', read(limit=2000))
        pages = [self.dispatch(self.databases, 'discovery_record', dict(kb='one', source_id='manual', **args))['result']
                 for args in ({}, dict(record_limit=2), dict(record_limit=2, offset=2))]
        self.assertEqual([(len(page['records']), page['total'], page['next_offset']) for page in pages],
                         [(3, 3, None), (2, 3, 2), (1, 3, None)])

    def test_an_absent_page_record_gives_the_reason_of_its_source(self):
        self.add('one', pages=3)
        with self.assertRaisesRegex(ValueError, 'this edition of the source is present and holds no record d99999'):
            self.dispatch(self.databases, 'discovery_record', dict(kb='one', source_id='manual', record_id='d99999'))
        with self.assertRaisesRegex(ValueError, 'exact discovery record unavailable'):
            self.dispatch(self.databases, 'discovery_record', dict(kb='one', source_id='absent', record_id='d00001'))

    def test_each_source_of_a_long_list_gets_a_state(self):
        names = [f'base{n}' for n in range(19)]
        self.add('base0', facts=1, pages=1)
        reply = self.call('bearing', sources=names, detail='references', page_size=5)
        self.assertEqual([row['kb'] for row in reply['sources']], names)
        self.assertTrue(reply['matches'])
        for sources in (['base0', 'base0'], [], ['bad name'], [*names, 'base0']):
            with self.subTest(sources=sources):
                reply = self.call('bearing', sources=sources, detail='references', page_size=5)
                self.assertEqual(reply['diagnostic'], 'explicit-local-alias-selection-required')

    def test_words_that_no_search_read_are_named(self):
        self.add('one', facts=12, pages=12)
        self.add('two', index=False, facts=12, pages=12)
        for alias, index in (('one', True), ('two', False)):
            with self.subTest(alias=alias):
                state = self.call('steel bearing', sources=[alias])['sources'][0]
                self.assertNotIn('subject_words_omitted', state)
                self.write(alias, "UPDATE kb_fact SET object='bearing only' WHERE fact_id='f00003'")
                if index:
                    build_index(self.paths[alias])
                state = self.call('steel bearing', sources=[alias], kinds=['fact'])['sources'][0]
                self.assertEqual(state['subject_words_omitted'], ['steel', 'bearing'])
                self.assertIn('subject_words_omitted', state['action'])
                for args in (dict(kinds=['fact'], mode='phrase'), dict(kinds=['discovery'])):
                    self.assertNotIn('subject_words_omitted', self.call('steel bearing', sources=[alias], **args)['sources'][0])
                self.assertNotIn('subject_words_omitted', self.call('bearing', sources=[alias], kinds=['fact'])['sources'][0])
                self.assertIn('f00003', [row[2] for row in self.union('bearing', sources=[alias], kinds=['fact'],
                                                                        complete=False)])
        self.write('one', "UPDATE discovery_record SET content='steel page',ngram_text='' WHERE discovery_id='d00007'")
        state = self.call('steel bearing', sources=['one'], kinds=['discovery'], detail='references', page_size=5)['sources'][0]
        self.assertEqual(state['subject_words_omitted'], ['steel', 'bearing'])

    def test_every_rule_has_a_place(self):
        self.add('one', facts=3, pages=3)
        self.add('two', facts=3, pages=3)
        for alias, count in (('one', 25), ('two', 4)):
            self.write(alias, *[(
                "INSERT INTO kb_inference_rule(rule_id,version,kind,condition,action,passage_id,status,"
                "valid_from,valid_until) VALUES(?,1,'case',?,'Act.','p',?,?,?)",
                (f'{alias}-{n:02}', 'A motor gets hot.' if n == 3 else f'Case {n} of a plant.', status, start, end))
                for n, (status, start, end) in enumerate([('active', None, None)] * count + [
                    ('withdrawn', None, None), ('active', None, '2001-01-01'), ('active', '2999-01-01', None)])])
        rows = self.union('The motor gets hot.', kinds=['rule'], page_size=7)
        self.assertEqual(len(rows), 33)      # the withdrawn rules stay out, and each rule with a date keeps its place
        self.assertEqual({row[2] for row in rows[:2]}, {'one-03', 'two-03'})
        self.assertEqual(len(self.call('The motor gets hot.', kind='rule', page_size=500)['matches']), 33)
        shown = self.call('plant', kind='rule', page_size=500)
        self.assertEqual((shown['validity'], len(shown['dated'])), ('NO_DATE_IN_QUESTION', 4))
        self.assertIn('until 2001-01-01', shown['dated_text'])
        page = self.call('The motor gets hot.', kind='rule', page_size=2)
        self.assertEqual(page['matches'][0]['record'], dict(condition='A motor gets hot.', action='Act.', passage_id='p',
                                                            locator='row 1', source='Guide'))
        states = self.call('bearing')['sources']
        self.assertEqual([state['rules'] for state in states], [27, 6])
        self.assertNotIn('rule', {row['kind'] for row in self.call('motor hot plant')['matches']})
        compact = self.call('motor', kinds=['rule'], detail='references', page_size=3)
        self.assertEqual(compact['matches'][0]['metadata']['condition'], 'A motor gets hot.')
        self.assertEqual(compact['matches'][0]['expand']['tool'], 'passage_source')
        snapshot = page['page']['snapshot']
        self.write('two', "UPDATE kb_inference_rule SET status='withdrawn' WHERE rule_id='two-01'")
        with self.assertRaisesRegex(ValueError, 'snapshot'):
            self.call('The motor gets hot.', kind='rule', page_size=2, offset=2, snapshot=snapshot)
        for args in (dict(kinds=['rule', 'fact']), dict(kinds=['rule'], language='en'), dict(kinds=['rule'], page_size=-1),
                     dict(kinds=['rule'], offset=-1)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.call('motor', **args)
        for form in ({}, dict(page_size=0)):
            whole = self.dispatch(self.databases, 'search_kbs', dict(term='motor', kinds=['rule'], sources=['one'], **form))
            self.assertEqual((len(whole['matches']), whole['page']['total']), (27, 27))

    def test_a_changed_source_refuses_the_next_suggestions(self):
        self.add('one', facts=40, pages=2)

        def suggest(**args):
            return self.dispatch(self.databases, 'search_autocomplete', dict(term='numb', limit=20, **args))['page']

        page = suggest()
        self.assertEqual(suggest(offset=page['next_offset'], snapshot=page['snapshot'])['offset'], 20)
        self.assertEqual(suggest(offset=20)['total'], 40)
        for changed in ('0' * 64, ''):
            with self.assertRaisesRegex(ValueError, 'search snapshot mismatch'):
                suggest(snapshot=changed)
        self.write('one', "UPDATE kb_fact SET object='numbness' WHERE fact_id='f00001'")
        with self.assertRaisesRegex(ValueError, 'restart at offset 0'):
            suggest(offset=20, snapshot=page['snapshot'])


if __name__ == '__main__':
    unittest.main()
