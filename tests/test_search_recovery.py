"""The causes and the records of a request that finds no match, through the knowledge server in its own process."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'benchmarks'), str(ROOT / 'kb')]
from empty_search import CASES, DIGEST, WORKSHOP, Server, build  # noqa: E402  benchmarks/empty_search.py
import search_recovery  # noqa: E402


def causes(reply, kb=None):
    return {row['cause'] for row in reply['recovery']['causes'] if kb in (None, row['kb'])}


def steps(reply):
    return {(row['id'], row['step']) for row in reply['recovery']['records']}


class Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory(prefix='search-recovery-')
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name).resolve()

    @classmethod
    def serve(cls, sources, **options):
        server = Server(cls.folder, sources, **options)
        cls.addClassCleanup(server.__exit__)
        return server.__enter__()


class RecoveryTests(Fixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        build(cls.folder / 'workshop.sqlite3', **WORKSHOP)
        # A software source with abbreviations, links with dates, an alias pair and an occurrence without the form in the text.
        build(cls.folder / 'software.sqlite3', entities=[
            ('ex:Import', [('batch import', 'en'), ('Stapelimport', 'de')]), ('ex:FEM', [('finite element method', 'en'), ('FEM', 'en')]),
            ('ex:Loader', [('record loader', 'en')]), ('ex:Cache', [('page cache', 'en')]), ('ex:Queue', [('job queue', 'en')])],
            facts=[('old', 'ex:Loader', 'skos:related', 'ex:Import', '2010-01-01', '2015-01-01'), ('other', 'ex:Cache', 'ex:uses', 'ex:Queue')],
            statements=[('retry', 'Repeat the batch import after a fault.'), ('mesh', 'Refine the mesh of the FEM model.'), ('fem', 'The femoral part is an implant.'),
                        ('order', 'The job queue keeps its order.'),
                        ('copy', 'Keep a rollback copy.')],
            aliases=[('rollback', 'retry'), ('undo step', 'retry')], passages=[('silent', None), ('seen', 'It keeps the pages of the disk in memory.')],
            occurrences=[('seen', 'page cache')])
        # A source with the statement tables only.
        build(cls.folder / 'plain.sqlite3', statements=[('valve', 'Close the valve before the test.')], schemas=('schema.sql',))
        cls.server = cls.serve(dict(workshop='workshop.sqlite3', software='software.sqlite3', plain='plain.sqlite3', gone='gone.sqlite3'))

    def search(self, term, sources=('workshop',), **more):
        return self.server.call('search_kbs', term=term, sources=list(sources), page_size=50, **more)

    def test_the_demonstration_cases(self):
        for title, request, cause, record in CASES:
            with self.subTest(title):
                reply = self.server.call('search_kbs', **{'sources': ['workshop'], 'page_size': 50, **request})
                self.assertIn(cause, causes(reply))
                self.assertTrue(record is None or record in steps(reply))
                self.assertEqual((reply['matches'], reply['page']['total']), ([], 0))

    def test_a_reply_with_a_match_has_no_recovery(self):
        for term, source in (('coupling', 'workshop'), ('batch import', 'software'), ('valve', 'plain')):
            self.assertNotIn('recovery', self.search(term, [source]))
        self.assertNotIn('recovery', self.search(''))
        self.assertNotIn('recovery', self.server.call('statements', kb='workshop', term='alignment'))
        self.assertNotIn('recovery', self.server.call('statements', kb='workshop'))

    def test_only_link_facts_count_as_no_record(self):
        reply = self.search('Klauenkupplung')
        self.assertEqual([row['id'] for row in reply['matches']], ['jaw'])
        self.assertIn(('align', 'linked concepts'), steps(reply))
        self.assertNotIn('jaw', {row['id'] for row in reply['recovery']['records']})
        self.assertIn('a link between two concepts', reply['recovery']['text'])

    def test_a_linked_record_names_its_fact_its_dates_and_its_limit(self):
        row = next(row for row in self.search('record loader', ['software'], kinds=['statement'])['recovery']['records'] if row['id'] == 'retry')
        self.assertEqual(row['link'], dict(fact_id='old', subject='ex:Loader', predicate='skos:related', object='ex:Import', passage_id='P0',
                                           valid_from='2010-01-01', valid_until='2015-01-01'))
        self.assertIn('No stored record extends it', row['limit'])

    def test_a_fact_that_is_no_link_between_concepts_gives_no_record(self):
        self.assertNotIn('order', {row['id'] for row in self.search('page cache', ['software'], kinds=['statement'])['recovery']['records']})

    def test_an_alias_and_a_run_of_words_give_records(self):
        statement = self.search('Stapelimport K7', ['software'], kinds=['statement'])
        self.assertIn(('retry', 'written forms'), steps(statement))
        self.assertIn('"batch import" is another written form of "stapelimport" (ex:Import)', {row['basis'] for row in statement['recovery']['records']})
        passage = self.server.call('passages', kb='software', term='undo step')
        self.assertIn(('P-copy', 'written forms'), steps(passage))
        self.assertEqual(next(row['terms'] for row in passage['recovery']['steps'] if row['step'] == 'written forms'), ['rollback'])

    def test_an_uppercase_form_needs_its_case_in_the_record(self):
        found = {row['id'] for row in self.search('finite element method', ['software'], kinds=['statement'])['recovery']['records']}
        self.assertIn('mesh', found)
        self.assertNotIn('fem', found)

    def test_an_occurrence_gives_its_passage(self):
        row = next(row for row in self.search('page cache', ['software'], kinds=['statement'])['recovery']['records'] if row['id'] == 'seen')
        self.assertEqual((row['step'], row['kind'], row['expand']), ('original passages', 'passage', dict(
            tool='passage_source', arguments=dict(kb='software', id='seen'))))

    def test_each_expand_call_opens_its_record(self):
        for term, more in (('継手', dict(kinds=['media'])), ('Klauenkupplung', {}), ('coupling', dict(language='fr'))):
            for row in self.search(term, **more)['recovery']['records']:
                self.assertIn('result', self.server.call(row['expand']['tool'], **row['expand']['arguments']))

    def test_the_documents_without_an_original_and_without_a_text(self):
        rows = {row['cause']: row for row in self.search('planet carrier')['recovery']['causes']}
        self.assertEqual([[(item['source_id'], item['expand']['tool']) for item in rows[name]['documents']] for name in ('original-absent', 'extraction-failed')],
                         [[('lost', 'discovery_record')], [('scan', 'discovery_record')]])
        self.assertEqual((rows['original-absent']['total'], rows['extraction-failed']['total']), (1, 1))

    def test_passages_without_a_text_have_a_count(self):
        row = next(row for row in self.search('planet carrier', ['software'])['recovery']['causes'] if row['cause'] == 'indexing-incomplete')
        self.assertEqual(row['count'], 1)

    def test_a_complete_search_without_a_record_has_insufficient_evidence(self):
        reply = self.search('planet carrier', ['plain'])
        self.assertEqual((causes(reply), reply['recovery']['information'], reply['outcome']), ({'insufficient-evidence'}, 'COMPLETE', 'complete'))
        self.assertIn('states nothing about the content of a publication', reply['recovery']['text'])
        self.assertEqual(reply['recovery']['earlier_work'], "eng_sk recall 'planet carrier' --source tasks --source documents")

    def test_each_source_has_its_own_causes(self):
        reply = self.search('planet carrier', ['plain', 'gone', 'workshop'])
        self.assertEqual((causes(reply, 'plain'), causes(reply, 'gone')), ({'insufficient-evidence'}, {'catalogue-unavailable'}))
        self.assertIn('extraction-failed', causes(reply, 'workshop'))
        self.assertEqual(reply['recovery']['information'], 'INCOMPLETE')

    def test_a_request_with_only_unsupported_kinds_is_incomplete(self):
        reply = self.search('coupling', kinds=['media'])
        self.assertEqual((reply['outcome'], reply['sources'][0]['kinds_not_supported']), ('incomplete', ['media']))
        compact = self.search('coupling', kinds=['media'], detail='references')
        self.assertEqual(compact['sources'][0]['kinds_not_supported'], ['media'])
        self.assertNotIn('kinds_not_supported', self.search('coupling', kinds=['media', 'statement'])['sources'][0])
        mixed = self.search('planet carrier', ['plain'], kinds=['media', 'statement'])
        self.assertEqual((mixed['outcome'], causes(mixed)), ('complete', {'unsupported-argument'}))

    def test_a_server_that_ends_a_search_gets_no_further_search_and_another_source_gets_its_steps(self):
        """One stopped statement started a complete search for each form, and the reply came after many minutes."""
        ended = dict(outcome='incomplete', index='postgresql', cause='server', reason='the server stopped a statement at its time limit')
        complete = dict(outcome='complete', index='ready')
        paths = dict(first='software.sqlite3', second='software.sqlite3')
        for states, wanted in ((dict(first=ended, second=complete), dict(second='many')), (dict(first=complete, second=complete), dict(first='one', second='many'))):
            asked = []

            def run(args):
                alias, = args['sources']
                asked.append(alias)
                return dict(sources=[dict(ended if alias == 'first' else complete, kb=alias)], identities=[])

            with closing(sqlite3.connect(self.folder / paths['first'])) as first, closing(sqlite3.connect(self.folder / paths['second'])) as second:
                reply = search_recovery.recover(dict(first=first, second=second), {}, dict(term='batch import', language='de'),
                                                [dict(state, kb=name) for name, state in states.items()], [], run, None, seconds=float('inf'))
            with self.subTest(states=states):
                self.assertEqual({name: 'one' if asked.count(name) == 1 else 'many' for name in dict.fromkeys(asked)}, wanted)
                self.assertTrue(any(ended['reason'] in row['reason'] or 'the server ended' in row['reason'] for row in reply['causes'] if row['kb'] == 'first'))
                self.assertEqual(reply['information'], 'INCOMPLETE')

    def test_the_pages_of_the_records(self):
        whole = self.search('coupling', language='fr', recovery_limit=0)['recovery']
        self.assertGreater(whole['page']['total'], 2)
        seen, offset = [], 0
        while offset is not None:
            part = self.search('coupling', language='fr', recovery_limit=1, recovery_offset=offset)['recovery']
            self.assertEqual((len(part['records']), part['page']['total']), (1, whole['page']['total']))
            seen += part['records']
            offset = part['page']['next_offset']
        self.assertEqual(seen, whole['records'])
        for name, value in (('recovery_limit', -1), ('recovery_offset', -1), ('recovery_limit', 'x')):
            with self.assertRaises(ValueError):
                self.search('coupling', **{name: value})
        self.assertEqual(self.search('coupling', language='fr', recovery_offset=1, recovery_limit=1)['page']['snapshot'],
                         self.search('coupling', language='fr')['page']['snapshot'])

    def test_the_compact_reply_keeps_its_size_limit_and_names_the_rest(self):
        whole = self.search('coupling', language='fr', detail='references')
        self.assertEqual(whole['recovery']['records'], self.search('coupling', language='fr')['recovery']['records'])
        size = len(json.dumps(whole, ensure_ascii=False).encode()) * 2
        small = self.search('coupling', language='fr', detail='references', reply_bytes=size - 1200)
        self.assertLess(len(small['recovery']['records']), len(whole['recovery']['records']))
        self.assertEqual((small['recovery']['page']['has_more'], small['recovery']['page']['total']), (True, whole['recovery']['page']['total']))
        self.assertEqual(causes(small), causes(whole))

    def test_the_list_tools_name_the_cause(self):
        for tool in ('statements', 'passages', 'facts', 'meanings'):
            with self.subTest(tool):
                reply = self.server.call(tool, kb='workshop', term='planet carrier')
                self.assertEqual((reply['result'], reply['page']['total']), ([], 0))
                self.assertEqual(causes(reply), {'original-absent', 'extraction-failed'})
        self.assertIn(('align', 'written forms'), steps(self.server.call('statements', kb='workshop', term='継手')))
        words = self.server.call('statements', kb='workshop', term='start alignment')
        self.assertIn(('align', 'other filters'), steps(words))

    def test_a_term_without_a_word_and_a_term_with_a_sign_get_a_reply(self):
        for term in ('???', '-x9', '"planet carrier"', "it's"):
            reply = self.search(term, ['plain'])
            self.assertEqual(reply['recovery']['page']['total'], 0, term)
        self.assertEqual(self.search('-x9', ['plain'])['recovery']['earlier_work'], 'eng_sk recall --source tasks --source documents -- -x9')


    def test_a_long_text_gets_its_records_and_a_short_command(self):
        started = time.monotonic()
        reply = self.search('Stapelimport xqzvkj ' * 4000, ['software'], mode='exact')
        self.assertLess(time.monotonic() - started, 30)
        self.assertIn(('retry', 'written forms'), steps(reply))
        self.assertEqual(reply['recovery']['earlier_work'], 'eng_sk recall - --source tasks --source documents')
        self.assertLess(len(json.dumps(reply['recovery'])), 10_000)


class IndexTests(Fixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        build(cls.folder / 'raw.sqlite3', statements=[('valve', 'Close the valve.')],
              entities=[('ex:Valve', [('valve', 'en'), ('継手', 'ja')]), ('ex:Joint', [('joint', 'en'), ('継手', 'ja')])], passages=[('long', '継手の芯出しを確認する。')])
        cls.server = cls.serve(dict(raw='raw.sqlite3'), index=False)

    def test_an_absent_index_is_a_cause(self):
        reply = self.server.call('search_kbs', term='planet carrier', sources=['raw'], page_size=5)
        self.assertEqual((causes(reply), reply['recovery']['information']), ({'indexing-incomplete'}, 'INCOMPLETE'))

    def test_a_form_without_spaces_is_found_inside_a_longer_text(self):
        reply = self.server.call('search_kbs', term='継手の許容値', sources=['raw'], page_size=5, kinds=['statement'])
        self.assertIn(('valve', 'written forms'), steps(reply))
        found = self.server.call('search_kbs', term='joint', sources=['raw'], page_size=5, kinds=['passage'])
        self.assertIn(('long', 'written forms'), steps(found))


class FilterAndSizeTests(Fixture):
    """Records behind another form and a filter, the pages of links, and small replies."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        build(cls.folder / 'relay.sqlite3', entities=[
            ('ex:Relay', [('Schutzrelais', 'de'), ('protective relay', 'en')]), ('ex:Fuse', [('предохранитель', 'ru'), ('fuse link', 'en')]),
            ('ex:Parser', [('Zerteiler', 'de'), ('parser', 'en')]), ('ex:Lexer', [('Abtaster', 'de')])],
            facts=[('scan', 'ex:Lexer', 'skos:related', 'ex:Parser')],
            statements=[('trip', 'Test the protective relay each year.'), ('melt', 'Replace a fuse link after a fault.'), ('tree', 'The parser gives a tree.')])
        cls.links = 60
        build(cls.folder / 'links.sqlite3', entities=[('ex:Top', [('Maschinenelement', 'de')]), ('ex:Alone', [('Einzelteil', 'de')])]
              + [(f'ex:C{n}', [(f'part{n}', 'en')]) for n in range(cls.links)],
              facts=[*((f'f{n}', f'ex:C{n}', 'skos:broader', 'ex:Top') for n in range(cls.links)), ('one', 'ex:Alone', 'skos:broader', 'ex:C1'),
                     ('two', 'ex:Alone', 'ex:uses', 'ex:C2')],
              statements=[('clean', 'Clean part7 daily.')],
              documents=[(f'd{n:02}', f'Scan {n}', DIGEST, 'ready', 'no_native_text', 'pending') for n in range(50)])
        cls.server = cls.serve(dict(relay='relay.sqlite3', links='links.sqlite3'))

    def search(self, term, source='relay', **more):
        return self.server.call('search_kbs', **{'term': term, 'sources': [source], 'page_size': 20, **more})

    def test_a_record_behind_another_form_and_a_filter_is_found(self):
        for term, record, form, more, names in (
                ('Schutzrelais', 'trip', 'protective relay', dict(language='de'), 'language'),
                ('предохранитель', 'melt', 'fuse link', dict(kinds=['fact']), 'kinds'),
                ('Zerteiler', 'tree', 'parser', dict(kinds=['media']), 'kinds'),
                ('Zerteiler', 'tree', 'parser', dict(source_id='absent', language='de'), 'language, source_id')):
            with self.subTest(term=term, **more):
                reply = self.search(term, **more)
                row = next(row for row in reply['recovery']['records'] if row['id'] == record)
                self.assertIn(f'"{form}"', row['basis'])
                self.assertIn(f'without {names} of the request', row['basis'])
                self.assertIn('ranking-miss', causes(reply))
                self.assertNotIn('insufficient-evidence', causes(reply))

    def test_a_record_of_a_linked_concept_behind_a_filter_is_found(self):
        for more in (dict(language='de'), dict(kinds=['media']), dict(kinds=['passage'], language='fr')):
            with self.subTest(**more):
                row = next(row for row in self.search('Abtaster', **more)['recovery']['records'] if row['id'] == 'tree')
                self.assertEqual((row['step'], row['link']['fact_id']), ('linked concepts', 'scan'))
                self.assertIn('No stored record extends it', row['limit'])
                self.assertIn('of the request', row['basis'])

    def test_a_record_that_passes_the_filters_names_no_removed_filter(self):
        rows = self.search('Schutzrelais', kinds=['statement'])['recovery']['records']
        self.assertEqual([(row['step'], 'without' in row['basis']) for row in rows if row['id'] == 'trip'], [('written forms', False)])
        self.assertEqual(len({(row['kind'], row['id']) for row in rows}), len(rows))

    def test_a_list_tool_finds_a_record_of_another_kind_behind_another_form(self):
        reply = self.server.call('passages', kb='relay', term='Schutzrelais')
        self.assertIn(('trip', 'other filters'), steps(reply))

    def test_a_filter_without_a_stored_record_still_gives_insufficient_evidence(self):
        self.assertEqual(causes(self.search('planet carrier', language='de')), {'insufficient-evidence'})

    def test_each_page_of_links_has_the_recovery(self):
        for more in (dict(), dict(offset=40), dict(page_size=1), dict(page_size=self.links), dict(page_size=0), dict(detail='references')):
            with self.subTest(**more):
                reply = self.search('Maschinenelement', 'links', **more)
                self.assertEqual(reply['page']['total'], self.links)
                self.assertIn(('clean', 'linked concepts'), steps(reply))
                self.assertFalse([row for row in reply['recovery']['records'] if row['id'].startswith('f')])

    def test_one_match_that_is_no_link_on_another_page_gives_no_recovery(self):
        whole = self.search('Einzelteil', 'links')
        self.assertEqual({row['id'] for row in whole['matches']}, {'one', 'two'})
        for offset in (0, 1):
            self.assertNotIn('recovery', self.search('Einzelteil', 'links', page_size=1, offset=offset))

    def test_a_small_compact_reply_keeps_its_states(self):
        from resource_mcp import result_bytes
        full = self.search('zzqq', 'links', detail='references', recovery_limit=1000)
        without = result_bytes({name: value for name, value in full.items() if name != 'recovery'})
        # The reply gives its own size limit in query, in two representations.
        for size in range(without + 60, without + 6000, 250):
            with self.subTest(size=size):
                reply = self.search('zzqq', 'links', detail='references', recovery_limit=1000, reply_bytes=size)
                self.assertLessEqual(result_bytes(reply), size)
                self.assertEqual((reply['outcome'], [row['kb'] for row in reply['sources']]), ('complete', ['links']))
                found = reply.get('recovery', {})
                for row in found.get('causes', ()):
                    self.assertTrue(row.get('documents') or 'reply_bytes 0' in found['shortened'])
                    self.assertNotEqual(row.get('next_offset'), 0)
                self.assertTrue('causes' in found or 'reply_bytes 0' in found.get('shortened', 'reply_bytes 0'))

    def test_a_compact_reply_gives_the_count_of_the_documents_and_the_call(self):
        reply = self.search('zzqq', 'links', detail='references')
        row = next(row for row in reply['recovery']['causes'] if row['cause'] == 'extraction-failed')
        self.assertEqual((row['count'], 'documents' in row), (50, False))
        self.assertIn('text recognition', row['action'])
        following, found, offset = row['next_call'], [], 0
        while offset is not None:
            part = self.server.call(following['tool'], **{**following['arguments'], 'recovery_limit': 20}, recovery_offset=offset)
            cause = next(row for row in part['recovery']['causes'] if row['cause'] == 'extraction-failed')
            found += [document['source_id'] for document in cause['documents']]
            offset = cause.get('next_offset')
        self.assertEqual(sorted(found), [f'd{n:02}' for n in range(50)])
        for more in (dict(following['arguments']), dict(detail='references', source_id='d07'), dict(detail='references', recovery_offset=0), dict(detail='full'), {}):
            with self.subTest(more=more):
                whole = self.search(**{'term': 'zzqq', 'source': 'links', **{name: value for name, value in more.items() if name != 'sources'}})
                documents = next(row for row in whole['recovery']['causes'] if row['cause'] == 'extraction-failed')['documents']
                self.assertEqual(len(documents), 1 if 'source_id' in more else 50)

    def test_the_search_texts_become_fewer_with_their_count(self):
        reply = self.search('Maschinenelement', 'links', kinds=['statement'], detail='references', reply_bytes=7000)
        row = next(row for row in reply['recovery']['steps'] if row['step'] == 'linked concepts')
        self.assertEqual(row['terms_total'], self.links)
        self.assertLess(len(row['terms']), self.links)
        whole = self.search('Maschinenelement', 'links', kinds=['statement'], detail='references', reply_bytes=0)
        self.assertEqual([len(row['terms']) for row in whole['recovery']['steps'] if row['step'] == 'linked concepts'], [self.links])
        self.assertNotIn('shortened', whole['recovery'])

    def test_a_list_without_a_place_has_no_next_offset(self):
        recovery = dict(causes=[dict(kb='x', cause='extraction-failed', reason='r', total=2, documents=[{}, {}])], records=[{}, {}, {}], text='t',
                        steps=[dict(kb='x', step='written forms', terms=['a', 'b'], total=3)], page=dict(total=3, offset=0, limit=10))
        for count, following, shortened in ((0, (None, None), True), (1, (1, 1), True), (2, (2, None), False), (3, (None, None), False)):
            with self.subTest(count=count):
                page = search_recovery.recovery_page(dict(recovery), count)
                self.assertEqual((page['page']['next_offset'], page['causes'][0].get('next_offset')), following)
                self.assertEqual((page['page']['has_more'], 'shortened' in page), (count < 3, shortened))

    def test_a_live_reply_after_a_shortened_recovery(self):
        page = dict(causes=[dict(kb='dbpedia', cause='catalogue-unavailable', reason='r')], records=[], steps=[], text='t', page=dict(total=0, offset=0, limit=10))
        for form in search_recovery.short_forms(page):
            after = search_recovery.with_live_states(form, [dict(kb='dbpedia', outcome='complete_no_match')])
            self.assertEqual([row['cause'] for row in after.get('causes', ())], ['insufficient-evidence'] if 'causes' in form else [])


class StopTests(unittest.TestCase):
    """The stop of a request and a fault of one source, on the function of the server."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='search-recovery-')
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name).resolve() / 'workshop.sqlite3'
        build(self.path, **WORKSHOP)
        self.db = sqlite3.connect(self.path)
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        from mcp_catalog import capabilities
        self.capabilities = capabilities(self.db)

    def search(self, **more):
        from mcp_catalog import catalog_dispatch
        layers, tools = self.capabilities
        catalog = {'workshop': dict(kb='workshop', layers=layers, tools=tools)}
        return catalog_dispatch(catalog, None)({'workshop': self.db}, 'search_kbs', dict(sources=['workshop'], page_size=5, **more))

    def test_a_cancelled_request_names_its_stop(self):
        event = threading.Event()
        event.set()
        reply = self.search(term='継手', kinds=['statement'], _cancel_event=event)
        self.assertEqual((causes(reply), reply['recovery']['information'], reply['recovery']['records']), ({'indexing-incomplete'}, 'INCOMPLETE', []))
        self.assertTrue(all('cancelled' in step['reason'] for step in reply['recovery']['steps']))

    def test_a_time_limit_names_the_steps_that_did_not_run(self):
        reply = self.search(term='継手', kinds=['statement'], time_limit=0.0000001)
        self.assertTrue(all('time limit' in step['reason'] for step in reply['recovery']['steps']))
        again = self.search(term='継手', kinds=['statement'], time_limit=0)
        self.assertIn(('align', 'written forms'), steps(again))
        self.assertFalse([step for step in again['recovery']['steps'] if 'reason' in step])

    def test_a_concept_with_many_links_leaves_time_for_the_other_steps(self):
        count, term = 40, 'Maschinenelement'
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT INTO kb_entity(entity_id,kind) VALUES('ex:Top','class')")
            for number in range(count):
                db.execute("INSERT INTO kb_entity(entity_id,kind) VALUES(?,'class')", (f'ex:P{number}',))
                db.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,origin,passage_id) "
                           "VALUES(?,?,'skos:broader','ex:Top','entity','asserted','P0')", (f'p{number}', f'ex:P{number}'))
                db.execute("INSERT INTO kb_meaning(meaning_id,entity_id,domain_id,definition,authority,passage_id) VALUES(?,?,'g','x','domain_passage','P0')",
                           (f'mp{number}', f'ex:P{number}'))
            db.execute("INSERT INTO kb_meaning(meaning_id,entity_id,domain_id,definition,authority,passage_id) VALUES('top','ex:Top','g','x','domain_passage','P0')")
            for meaning, form in (('top', term), *((f'mp{number}', f'part {number}') for number in range(count))):
                db.execute("INSERT INTO kb_lexical_form(form_id,written_form,language,normalized) VALUES(?,?,'en',?)", (form, form, form.casefold()))
                db.execute("INSERT INTO kb_meaning_form(meaning_id,form_id,form_type) VALUES(?,?,'canonical')", (meaning, form))
        find = search_recovery._Search.find

        def slow(self, alias, text, mode, filters):
            if text.startswith('part'):
                time.sleep(0.2)
            return find(self, alias, text, mode, filters)

        with patch.object(search_recovery._Search, 'find', slow):
            reply = self.search(term=term, kinds=['statement'], time_limit=4)
        rows = {row['step']: row for row in reply['recovery']['steps']}
        self.assertEqual([name for name, row in rows.items() if 'reason' in row], ['linked concepts'])
        self.assertEqual(rows['linked concepts']['terms_total'], count)
        self.assertIn(('P0', 'original passages'), steps(reply))
        self.assertIn('extraction-failed', causes(reply))

    def test_a_step_leaves_half_of_the_time(self):
        search = search_recovery._Search({}, {}, {}, None, None, time.monotonic() + 100, lambda: False, ())
        end = search.deadline
        with search.part():
            self.assertAlmostEqual(end - search.deadline, 50, delta=1)
        self.assertEqual(search.deadline, end)

    def test_a_damaged_table_stops_its_step_only(self):
        self.db.execute('DROP TABLE src_entity_occurrence')
        self.db.execute('DROP TABLE discovery_source')
        self.db.execute('CREATE TABLE discovery_source(source_id,edition_id,source_sha256,title,discovery_status,text_status)')
        reply = self.search(term='継手', kinds=['statement'])
        self.assertIn(('align', 'written forms'), steps(reply))
        self.assertTrue([row for row in reply['recovery']['causes'] if row['cause'] == 'indexing-incomplete' and 'ocr_status' in row['reason']],
                        reply['recovery']['causes'])


class ProviderTests(unittest.TestCase):
    def test_a_live_reply_replaces_the_state_of_its_provider(self):
        state = lambda **more: dict(kb='dbpedia', **more)
        recovery = dict(causes=search_recovery.state_causes(state(outcome='unavailable')), steps=[], records=[], text='x',
                        page=dict(total=0, offset=0, limit=0))
        self.assertEqual([row['cause'] for row in recovery['causes']], ['catalogue-unavailable'])
        after = search_recovery.with_live_states(recovery, [state(outcome='complete_no_match')])
        self.assertEqual(([row['cause'] for row in after['causes']], after['information']), (['insufficient-evidence'], 'COMPLETE'))
        ignored = search_recovery.state_causes(state(outcome='complete_no_match', filters_not_applied=['kinds']))
        self.assertEqual([row['cause'] for row in ignored], ['unsupported-argument'])


if __name__ == '__main__':
    unittest.main()
