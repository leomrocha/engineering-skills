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

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'benchmarks'), str(ROOT / 'kb')]
from empty_search import CASES, WORKSHOP, Server, build  # noqa: E402  benchmarks/empty_search.py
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
