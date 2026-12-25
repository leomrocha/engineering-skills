"""The files that a call of the knowledge server opens, the time of their first check, and the replies on a sample file."""
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from postgres_fixture import ELECTRICAL, ROOT, SOFTWARE, Project, knowledge_base  # noqa: E402
import excerpts  # noqa: E402
import mcp_catalog  # noqa: E402
from resource_mcp import result_bytes  # noqa: E402
from resource_private import SCHEMA  # noqa: E402
import search_index  # noqa: E402
import search_recovery  # noqa: E402
from resources import query  # noqa: E402


class FileCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Project(folder.name)
        self.bench = knowledge_base(self.project.root / 'bench.sqlite3', 'electrical', ELECTRICAL)
        self.other = knowledge_base(self.project.root / 'other.sqlite3', 'software', SOFTWARE)
        self.files(bench='bench.sqlite3', other='other.sqlite3')
        for change in (patch.dict(os.environ, self.project.environment(), clear=True), patch.object(mcp_catalog, 'CHECKED_FILES', {}),
                       patch.object(mcp_catalog, 'FILE_CHECKS', mcp_catalog.FileChecks())):
            change.start()
            self.addCleanup(change.stop)

    def files(self, **files):
        self.project.catalog.write_text(json.dumps(files))

    @contextmanager
    def server(self, **options):
        """The calls of one process, and the names of the files that check_file read."""
        checked, check = [], mcp_catalog.check_file

        def check_file(db, **given):
            checked.append(Path(db.execute('PRAGMA database_list').fetchone()[2]).name)
            return check(db, **given)

        with patch.object(mcp_catalog, 'check_file', check_file), mcp_catalog.coordinator(
                self.project.catalog, query, self.project.data, project=self.project.root, **options) as (dispatch, self.proof):
            yield lambda name, **args: dispatch(None, name, args), checked


class NamedFiles(FileCase):
    def test_a_call_opens_the_files_that_it_names(self):
        for name, args in (('search_kbs', dict(term='fuse', sources=['bench'])), ('search_kbs', dict(term='fuse', sources=['bench'], page_size=5)),
                           ('search_kbs', dict(term='fuse', sources=['bench'], detail='references')), ('statement_source', dict(kb='bench', id='st-fuse')),
                           ('facts', dict(kb='bench', term='fuse')), ('impact', dict(kb='bench', kind='passage', id='psg-fuse')),
                           ('graph_neighbors', dict(kb='bench', kind='statement', id='st-fuse'))):
            with self.subTest(name=name, args=args), patch.object(mcp_catalog, 'CHECKED_FILES', {}), self.server() as (call, checked):
                self.assertNotIn('error', call(name, **args))
                self.assertEqual(checked, ['bench.sqlite3'])

    def test_a_later_call_opens_the_other_files_and_checks_each_file_one_time(self):
        with self.server() as (call, checked):
            call('search_kbs', term='fuse', sources=['bench'])
            both = call('search_kbs', term='a')
            self.assertEqual(checked, ['bench.sqlite3', 'other.sqlite3'])
            self.assertEqual([row['kb'] for row in both['sources'] if row['outcome'] != 'unavailable'], ['bench', 'other'])
            call('statement_source', kb='other', id='st-pool')
            self.assertEqual([row['kb'] for row in call('list_kbs') if 'error' not in row], ['bench', 'other'])
            self.assertEqual(checked, ['bench.sqlite3', 'other.sqlite3'])

    def test_an_unknown_alias_gets_the_names_of_the_closed_files(self):
        self.files(bench='bench.sqlite3', other='other.sqlite3', gone='gone.sqlite3')
        with self.server() as (call, checked):
            with self.assertRaisesRegex(ValueError, '^unknown KB alias: nothing; available aliases: bench, other$'):
                call('statement_source', kb='nothing', id='x')
            self.assertEqual(checked, [])

    def test_two_aliases_of_one_file_keep_their_refusal(self):
        os.link(self.bench, self.project.root / 'again.sqlite3')
        self.files(bench='bench.sqlite3', again='again.sqlite3')
        for first in ('bench', 'again'):
            with self.subTest(first=first), self.server() as (call, _):
                states = {name: call('search_kbs', term='fuse', sources=[name])['sources'][0] for name in (first, 'bench', 'again')}
                self.assertEqual(states['bench']['match_count'], 3)
                self.assertEqual((states['again']['outcome'], states['again']['reason']),
                                 ('unavailable', 'file is already designated by another alias'))

    def test_a_damaged_file_is_refused_in_each_detail_and_the_other_file_answers(self):
        (self.project.root / 'bad.sqlite3').write_bytes(b'no database' * 500)
        self.files(bad='bad.sqlite3', bench='bench.sqlite3')
        for detail in ('full', 'references'):
            with self.subTest(detail=detail), self.server() as (call, _):
                state, = call('search_kbs', term='fuse', sources=['bad'], detail=detail)['sources']
                self.assertEqual((state['outcome'], state['reason']), ('unavailable', 'file is not a database'))
                self.assertEqual(call('search_kbs', term='fuse', sources=['bench'], detail=detail)['page']['total'], 3)

    def test_a_private_record_reaches_its_resource_in_a_file_that_the_call_does_not_name(self):
        private = self.project.root / 'kb/private.sqlite3'
        private.parent.mkdir()
        with closing(sqlite3.connect(private)) as db:
            db.executescript(SCHEMA)
            db.execute("INSERT INTO private_record(record_id,revision,access_scope,kind,content) VALUES('note',1,'PROJECT','decision','pump')")
            db.execute("INSERT INTO private_reference(record_id,revision,resource_id,resource_revision,snapshot) VALUES('note',1,'R-1',1,'s')")
            db.commit()
        private.chmod(0o600)
        with self.server() as (call, checked):
            alias, = [row['kb'] for row in call('list_kbs') if 'private_records' in row['tools']]
        with patch.object(mcp_catalog, 'CHECKED_FILES', {}), self.server() as (call, checked):
            found = call('search_kbs', term='pump', sources=[alias])
            self.assertEqual([row['id'] for row in found['matches']], ['note'])
            self.assertEqual(checked, ['bench.sqlite3', 'other.sqlite3'])

    def test_a_proof_opens_its_file_only(self):
        with self.server() as (_, checked):
            self.assertEqual(self.proof('bench', 'fact-fuse')['source_passages'], ['psg-fuse'])
            self.assertEqual(checked, ['bench.sqlite3'])


class FirstCheck(FileCase):
    """The first check of a file in a process that serves more calls. The test holds the check until it sets the event."""

    @contextmanager
    def held(self, *names, fault=None):
        go, check, self.reads = threading.Event(), mcp_catalog.check_file, []
        self.addCleanup(go.set)

        def check_file(db, **given):
            name = Path(db.execute('PRAGMA database_list').fetchone()[2]).name
            self.reads.append(name)
            if name in names:
                go.wait(30)
                if fault:
                    raise ValueError(fault)
            return check(db, **given)

        with patch.object(mcp_catalog, 'check_file', check_file), mcp_catalog.coordinator(
                self.project.catalog, query, self.project.data, project=self.project.root, enforce_mcp=True) as (dispatch, _):
            yield lambda name, **args: dispatch(None, name, args), go

    def search(self, call, *names, **args):
        started = time.monotonic()
        reply = call('search_kbs', **{'term': 'fuse', 'sources': list(names), 'time_limit': 1, **args})
        return reply, {row['kb']: row for row in reply['sources']}, time.monotonic() - started

    def test_a_search_names_the_check_that_still_runs_and_the_next_call_uses_it(self):
        for detail in ('full', 'references'):
            with self.subTest(detail=detail), patch.object(mcp_catalog, 'CHECKED_FILES', {}), \
                    patch.object(mcp_catalog, 'FILE_CHECKS', mcp_catalog.FileChecks()), self.held('bench.sqlite3') as (call, go):
                reply, states, seconds = self.search(call, 'bench', detail=detail)
                self.assertLess(seconds, 1)
                state = states['bench']
                self.assertEqual((reply['outcome'], reply['matches'], reply['page']['snapshot']), ('incomplete', [], None))
                self.assertEqual((state['outcome'], state['index']), ('incomplete', 'file-check-running'))
                self.assertRegex(state['reason'], '^the first check of this file reads the whole file .* still runs after [01] seconds')
                for text in ('Repeat the same call', '"time_limit": 0', 'kb/search_index.py build'):
                    self.assertIn(text, state['action'])
                self.assertNotIn(str(self.project.home), json.dumps(reply))
                go.set()
                self.assertEqual(self.search(call, 'bench', detail=detail)[0]['page']['total'], 3)
                self.assertEqual(self.reads, ['bench.sqlite3'])

    def test_the_other_source_answers_beside_a_check_that_still_runs(self):
        with self.held('bench.sqlite3') as (call, _):
            _, states, seconds = self.search(call, 'bench', 'other', term='client', time_limit=2)
            self.assertLess(seconds, 2)
            self.assertEqual({name: row['outcome'] for name, row in states.items()}, {'bench': 'incomplete', 'other': 'complete_with_results'})

    def test_a_call_without_a_time_limit_waits_for_the_running_check(self):
        for name, args in (('search_kbs', dict(term='fuse', sources=['bench'], time_limit=0)), ('search_kbs', dict(term='fuse', sources=['bench'])),
                           ('facts', dict(kb='bench', term='fuse'))):
            with self.subTest(name=name, args=args), patch.object(mcp_catalog, 'CHECKED_FILES', {}), \
                    patch.object(mcp_catalog, 'FILE_CHECKS', mcp_catalog.FileChecks()), self.held('bench.sqlite3') as (call, go):
                self.assertEqual(self.search(call, 'bench')[1]['bench']['index'], 'file-check-running')
                threading.Timer(0.3, go.set).start()
                self.assertEqual(call(name, **args)['page']['total'], 3 if name == 'search_kbs' else 1)
                self.assertEqual(self.reads, ['bench.sqlite3'])

    def test_a_failed_check_refuses_the_file(self):
        with self.held('bench.sqlite3', fault='SQLite integrity check failed') as (call, go):
            self.assertEqual(self.search(call, 'bench')[1]['bench']['index'], 'file-check-running')
            go.set()
            mcp_catalog.FILE_CHECKS.wait([self.bench])
            state = self.search(call, 'bench')[1]['bench']
            self.assertEqual((state['outcome'], state['reason']), ('unavailable', 'SQLite integrity check failed'))

    def test_a_file_that_changes_during_its_first_check_answers_the_next_call(self):
        with self.held('bench.sqlite3') as (call, go):
            self.search(call, 'bench')
            with closing(sqlite3.connect(self.bench)) as db:
                db.execute("UPDATE source_statement SET scope='changed' WHERE statement_id='st-coil'")
                db.commit()
            go.set()
            mcp_catalog.FILE_CHECKS.wait([self.bench])
            self.assertEqual(self.search(call, 'bench')[1]['bench']['match_count'], 3)

    def test_a_short_check_adds_no_state(self):
        with self.held() as (call, _):
            reply, states, _ = self.search(call, 'bench', 'other', time_limit=30)
            self.assertEqual((reply['page']['total'], reply['outcome']), (3, 'complete'))
            self.assertTrue(reply['page']['snapshot'])


class SampleFile(FileCase):
    """The mark of a sample file in a project without storage.json, through the server command."""

    def replies(self, call, alias):
        yield 'list', next(row for row in call('list_kbs') if row['kb'] == alias)
        yield 'compact list', call('list_kbs', detail='references', aliases=[alias])['aliases'][0]
        for term in ('client', 'zeppelin'):
            for args in ({}, {'detail': 'references'}, {'page_size': 5}, {'kinds': ['rule']}):
                yield (term, args), call('search_kbs', term=term, sources=[alias], **args)['sources'][0]
        yield 'autocomplete', call('search_autocomplete', term='cli', sources=[alias])['sources'][0]
        for name, args in (('statements', dict(term='zeppelin')), ('statement_source', dict(id='st-pool')), ('fact_record', dict(id='fact-pool')),
                           ('impact', dict(kind='passage', id='psg-pool')), ('impact', dict(kind='passage', id='psg-pool', detail='references'))):
            yield (name, args), call(name, kb=alias, **args)

    def test_a_found_sample_names_its_file_in_each_reply(self):
        knowledge_base(self.project.root / 'kb/mini-pumps.sqlite3', 'software', SOFTWARE)
        with self.project.session() as call:
            alias, = [row['kb'] for row in call('list_kbs') if row['kb'].startswith('project.mini-pumps')]
            for name, reply in self.replies(call, alias):
                with self.subTest(name=name):
                    self.assertEqual(reply['subset'], mcp_catalog.SAMPLE.format(file='kb/mini-pumps.sqlite3'))
            for name, reply in self.replies(call, 'other'):
                with self.subTest(name=name):
                    self.assertNotIn('subset', reply)

    def test_a_copy_of_the_sample_under_another_name_is_a_sample(self):
        knowledge_base(self.project.sample, 'software', SOFTWARE[:1])
        self.other.write_bytes(self.project.sample.read_bytes())
        with self.project.session() as call:
            rows = {row['kb']: row.get('subset') for row in call('list_kbs')}
            self.assertEqual(rows['other'], mcp_catalog.SAMPLE.format(file='other.sqlite3'))
            canonical = mcp_catalog.SUBSET.format(file='kb/software-engineering/mini-ontology.sqlite3')
            self.assertEqual(rows['software-engineering'], canonical)
            self.assertEqual(call('search_kbs', term='zeppelin', sources=['software-engineering'])['sources'][0]['subset'], canonical)
            self.assertIsNone(rows['bench'])

    def test_a_sample_out_of_the_project_shows_no_host_path(self):
        knowledge_base(self.project.home / 'mini-shared.sqlite3', 'software', SOFTWARE[:1])
        self.files(shared=str(self.project.home / 'mini-shared.sqlite3'))
        state, = self.project.call('search_kbs', dict(term='zeppelin', sources=['shared']))['sources']
        self.assertEqual(state['subset'], mcp_catalog.SAMPLE.format(file='mini-shared.sqlite3'))


class NamedArguments(FileCase):
    def test_a_refused_value_gets_its_argument_the_value_and_the_accepted_values(self):
        kinds = 'statement, passage, fact, resource, private, media, discovery, rule \\(alone\\)'
        cases = ((dict(kinds=['pump', 'fact']), f"^unsupported search kind: kinds holds 'pump'; accepted values: {kinds}$"),
                 (dict(kind='pump'), f"^unsupported search kind: kind holds 'pump'; accepted values: {kinds}$"),
                 (dict(mode='fuzzy'), "^unsupported search mode: mode holds 'fuzzy'; accepted values: auto, exact, .*typo, semantic, hybrid$"),
                 (dict(media_types=['song']), "^unsupported media type filter: media_types holds 'song'; accepted values: image, .*, other$"),
                 (dict(annotation_filters={'x': 1, 'unit': 'mm'}), '^unsupported annotation filter: annotation_filters holds the unknown key x$'),
                 (dict(annotation_filters={'unit': ''}), '^annotation text filters must be nonempty strings$'))
        with self.server() as (call, _):
            for args, text in cases:
                for detail in ('full', 'references'):
                    with self.subTest(args=args, detail=detail), self.assertRaisesRegex(ValueError, text):
                        call('search_kbs', term='fuse', sources=['bench'], detail=detail, **args)


class Excerpts(FileCase):
    def store(self, alias='texts', pages=1, count=3):
        long = 'word ' * 400
        path = self.project.root / f'{alias}.sqlite3'
        with closing(sqlite3.connect(path)) as db:
            for name in ('schema.sql', 'ontology.sql', 'discovery.sql'):
                db.executescript((ROOT / 'kb' / name).read_text(encoding='utf-8'))
            db.executescript("""
                INSERT INTO source_document(document_id,issuer,title) VALUES('doc','Fixture','Guide');
                INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url)
                    VALUES('ed','doc','v1','fixture','urn:guide');
                INSERT INTO document_section(section_id,edition_id,locator) VALUES('sec','ed','all');
            """)
            db.executemany("INSERT INTO source_statement(statement_id,section_id,statement_text,statement_kind,scope,limits,status,acquisition) "
                           "VALUES(?,'sec',?,'definition','','','active','fixture')",
                           [(f's{n}', f'{long}The relief valve {n} opens. {long}') for n in range(count)] + [('short', 'A valve closes.')])
            db.execute("INSERT INTO src_source_passage(passage_id,section_id,locator,summary) VALUES('told','sec','row 1','The valve summary.')")
            db.execute("INSERT INTO src_source_passage(passage_id,section_id,locator,summary) VALUES('valve-page','sec','page 7',NULL)")
            for n in range(pages):
                db.execute("INSERT INTO discovery_source(source_id,edition_id,source_kind,discovery_status,text_status,ocr_status,updated_at) "
                           "VALUES(?,'ed','pdf','ready','extracted_text','not_applicable','t')", (f'manual{n}',))
                db.execute("INSERT INTO discovery_record(discovery_id,source_id,edition_id,source_sha256,source_kind,page_number,locator,title,"
                           "content,ngram_text,discovery_status,text_status,ocr_status,created_at) VALUES(?,?,'ed',?,'pdf',7,'page 7','',?,'',"
                           "'ready','extracted_text','not_applicable','t')", (f'd{n}', f'manual{n}', str(n) * 64, f'{long}A valve\n stands on the page.'))
            db.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,origin,passage_id) "
                       "VALUES('f','valve','partOf','pump','entity','asserted','told')")
            db.commit()
        return path

    def search(self, call, **args):
        reply = call('search_kbs', **{'term': 'valve', 'sources': ['texts'], 'detail': 'references', 'mode': 'auto', **args})
        return reply, {row['id']: row for row in reply['matches']}

    def test_each_reference_holds_a_short_text_around_the_word_of_the_request(self):
        self.store()
        self.files(texts='texts.sqlite3')
        with self.server() as (call, _):
            reply, rows = self.search(call)
            self.assertNotIn('excerpts', reply)
            self.assertEqual({'s0', 's1', 's2', 'short', 'told', 'f', 'd0'} - set(rows), set())
            for name in ('s0', 's1', 's2', 'd0'):
                with self.subTest(name=name):
                    self.assertIn('valve', rows[name]['excerpt'])
                    self.assertTrue(rows[name]['excerpt'].startswith('\u2026 '))
                    self.assertLessEqual(len(rows[name]['excerpt']), 244)
                    self.assertGreater(rows[name]['excerpt_total'], 2000)
            for name, text in (('short', 'A valve closes.'), ('told', 'The valve summary.'), ('f', 'valve partOf pump')):
                with self.subTest(name=name):
                    self.assertEqual(rows[name]['excerpt'], text)
                    self.assertNotIn('excerpt_total', rows[name])

    def test_a_passage_without_text_takes_the_text_of_its_only_page_record(self):
        for pages in (0, 1, 2):
            path = self.store(f'texts{pages}', pages)
            self.files(texts=path.name)
            with self.subTest(pages=pages), self.server() as (call, _):
                row = self.search(call, mode='exact', term='valve-page')[1]['valve-page']
                self.assertEqual(row.get('excerpt_from'), 'd0' if pages == 1 else None)
                self.assertEqual('excerpt' in row, pages == 1)

    def test_the_size_of_the_text_is_the_choice_of_the_caller_and_keeps_the_snapshot(self):
        self.store()
        self.files(texts='texts.sqlite3')
        with self.server() as (call, _):
            first, rows = self.search(call, page_size=4, kinds=['statement'])
            for size, least, most in ((1, 1, 5), (60, 30, 64), (239, 200, 243), (5000, 4000, 4100), (0, 4000, 4100)):
                with self.subTest(size=size):
                    reply, other = self.search(call, page_size=4, kinds=['statement'], excerpt_size=size, snapshot=first['page']['snapshot'])
                    self.assertEqual(list(other), list(rows))
                    length = len(other['s0']['excerpt'])
                    self.assertTrue(least <= length <= most, length)
                    self.assertEqual('excerpt_total' in other['s0'], size not in (0, 5000))
            for size in (-1, 1.5, True, 'long'):
                with self.subTest(size=size), self.assertRaisesRegex(ValueError, 'excerpt_size'):
                    self.search(call, excerpt_size=size)
            full = call('search_kbs', term='valve', sources=['texts'], page_size=4)
            self.assertFalse([row for row in full['matches'] if 'excerpt' in row])

    def test_the_texts_take_no_place_of_a_reference_and_the_reply_counts_the_rest(self):
        from resource_mcp import result_bytes
        self.store(count=300)
        self.files(texts='texts.sqlite3')
        with self.server() as (call, _):
            following = None
            for limit in (dict(), dict(reply_bytes=16384), dict(reply_bytes=60000)):
                ask = dict(kinds=['statement'], page_size=290, related_limit=1, excerpt_size=2000, **limit)
                with self.subTest(limit=limit):
                    reply, rows = self.search(call, **ask)
                    with patch.object(excerpts, 'add_excerpts', lambda reply, *_: reply):
                        self.assertEqual(list(self.search(call, **ask)[1]), list(rows))
                    self.assertLessEqual(result_bytes(reply), limit.get('reply_bytes', 163_840 + 40_960))
                    shown = [row for row in rows.values() if 'excerpt' in row]
                    left = reply['excerpts']
                    self.assertEqual((left['shown'], left['total']), (len(shown), len(rows)))
                    self.assertEqual(list(rows.values())[:len(shown)], shown)
                    following = following if limit else left['next_call']
            whole = call(following['tool'], **following['arguments'])
            self.assertNotIn('excerpts', whole)
            self.assertEqual(sum('excerpt' in row for row in whole['matches']), 290)


    def test_a_reply_with_no_place_for_the_count_of_its_texts_makes_one(self):
        self.store(count=130)
        self.files(texts='texts.sqlite3')
        with self.server() as (call, _):
            for size in (3, 10, 40):
                ask = dict(term='valve', sources=['texts'], kinds=['statement'], detail='references', page_size=size, related_limit=1)
                with patch.object(excerpts, 'add_excerpts', lambda reply, *_: reply):
                    plain = call('search_kbs', **ask, reply_bytes=0)
                for more in (0, 5, 60):
                    with self.subTest(size=size, more=more):
                        limit = result_bytes(plain) + more
                        reply = call('search_kbs', **ask, reply_bytes=limit)
                        rows = [row['id'] for row in reply['matches']]
                        if not all('excerpt' in row for row in reply['matches']):
                            self.assertEqual(reply.get('excerpts', {}).get('total'), len(rows))
                        self.assertEqual(rows, [row['id'] for row in plain['matches']][:len(rows)])
                        self.assertGreaterEqual(len(rows), size - 1)
                        self.assertEqual(reply['page']['next_offset'], len(rows))
                        self.assertLessEqual(result_bytes(reply), limit)


class CorrectedWords(FileCase):
    """The matches of a request with typing errors."""

    def words(self, name='texts', rows=(), pages=()):
        path = self.project.root / f'{name}.sqlite3'
        with closing(sqlite3.connect(path)) as db:
            for script in ('schema.sql', 'ontology.sql', 'discovery.sql'):
                db.executescript((ROOT / 'kb' / script).read_text(encoding='utf-8'))
            db.executescript("""
                INSERT INTO source_document(document_id,issuer,title) VALUES('doc','Fixture','Guide');
                INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url)
                    VALUES('ed','doc','v1','fixture','urn:guide');
                INSERT INTO document_section(section_id,edition_id,locator) VALUES('sec','ed','all');
                INSERT INTO src_source_passage(passage_id,section_id,locator,summary) VALUES('p','sec','row 1','Guide');
                INSERT INTO discovery_source(source_id,edition_id,source_kind,discovery_status,text_status,ocr_status,updated_at)
                    VALUES('manual','ed','pdf','ready','extracted_text','not_applicable','t');
            """)
            db.executemany("INSERT INTO source_statement(statement_id,section_id,statement_text,statement_kind,scope,limits,status,acquisition) "
                           "VALUES(?,'sec',?,'definition','','','active','fixture')", [(f's{n}', text) for n, text in enumerate(rows)])
            db.executemany("INSERT INTO discovery_record(discovery_id,source_id,edition_id,source_sha256,source_kind,page_number,locator,title,"
                           "content,ngram_text,discovery_status,text_status,ocr_status,created_at) VALUES(?,'manual','ed',?,'pdf',?,?,'',?,'',"
                           "'ready','extracted_text','not_applicable','t')",
                           [(f'd{n}', 'a' * 64, n + 1, f'page {n + 1}', text) for n, text in enumerate(pages)])
            db.commit()
        search_index.build_index(path)
        self.names.append(name)
        self.files(**{known: f'{known}.sqlite3' for known in self.names})
        return path

    def setUp(self):
        super().setUp()
        self.names = []

    TEXTS = ('The error budget policy has an owner.', 'The team keeps an error budget policy.', 'The travel policy.', 'An error stops the pump.',
             'The budget of the team.')

    def test_two_typing_errors_give_the_records_of_the_corrected_words_first(self):
        self.words(rows=self.TEXTS, pages=['An error budget policy names the next step.', 'The policy of the site.'])
        with self.server() as (call, _):
            for mode in ({}, dict(mode='auto'), dict(mode='hybrid'), dict(mode='typo')):
                for detail in ('full', 'references'):
                    with self.subTest(mode=mode, detail=detail):
                        reply = call('search_kbs', term='eror budgte policy', sources=['texts'], detail=detail, **mode)
                        state, = reply['sources']
                        ids = [row['id'] for row in reply['matches']]
                        self.assertEqual(set(ids[:3]), {'s0', 's1', 'd0'})
                        self.assertEqual(len(ids), len(set(ids)))
                        self.assertEqual([row['match_explanation'].get('corrected') for row in reply['matches']],
                                         ['error budget policy'] * 3 + [None] * (len(ids) - 3))
                        self.assertEqual(state['corrected'], dict(typed='eror budgte policy', searched='error budget policy',
                                                                  words=dict(eror='error', budgte='budget'), matches=3))
                        self.assertIn('mode phrase searches the typed text only', state['action'])
                        self.assertNotIn('recovery', reply)
                        if mode.get('mode') != 'typo':
                            self.assertTrue({'s2', 'd1'} <= set(ids[3:]))       # the matches of the typed word stay

    def test_a_word_that_the_source_holds_is_not_corrected(self):
        self.words(rows=[*self.TEXTS, 'The eror code of the panel.', 'A budgets table.'], pages=['The polic page.'])
        with self.server() as (call, _):
            for term in ('error budget policy', 'eror', 'budge', 'polic', 'the', 'zeppelin', '"budgte"', 'budgte9', 'err'):
                for detail in ('full', 'references'):
                    with self.subTest(term=term, detail=detail):
                        state, = call('search_kbs', term=term, sources=['texts'], detail=detail)['sources']
                        self.assertNotIn('corrected', state)
            for mode in ('exact', 'phrase', 'prefix', 'substring', 'wildcard'):
                with self.subTest(mode=mode):
                    reply = call('search_kbs', term='budgte', sources=['texts'], mode=mode)
                    self.assertEqual((reply['page']['total'], 'corrected' in reply['sources'][0]), (0, False))

    def test_a_rare_stored_word_is_corrected_beside_an_absent_word(self):
        self.words(rows=['A regression testing strategy.', 'Regression testing.', 'Regression testing again.', 'The regresion word.'])
        with self.server() as (call, _):
            reply = call('search_kbs', term='regresion testng strategy', sources=['texts'], mode='auto')
            # The record of the typed word stands first, because a stored word can be the intended one.
            self.assertEqual([row['id'] for row in reply['matches'][:2]], ['s3', 's0'])
            self.assertEqual([row['match_explanation'].get('corrected') for row in reply['matches'][:2]], [None, 'regression testing strategy'])
            self.assertEqual(reply['sources'][0]['corrected']['words'], dict(regresion='regression', testng='testing'))

    def test_the_other_words_of_the_same_distance_are_named_and_the_most_frequent_one_is_used(self):
        self.words(rows=['The valve opens.', 'The valve closes.', 'The value is 3.'])
        with self.server() as (call, _):
            state, = call('search_kbs', term='valxe', sources=['texts'], mode='auto')['sources']
            self.assertEqual((state['corrected']['words'], state['corrected']['alternatives']), (dict(valxe='valve'), dict(valxe=['value'])))

    def test_a_correction_without_a_record_keeps_the_typed_matches_and_the_recovery(self):
        self.words(rows=['The motor turns.', 'The gasket seals.'])
        with self.server() as (call, _):
            typed = call('search_kbs', term='moter gasket', sources=['texts'], mode='auto')
            self.assertEqual([row['id'] for row in typed['matches']], ['s1'])
            self.assertEqual(typed['sources'][0]['corrected']['matches'], 0)
            some = call('search_kbs', term='moter gaskit', sources=['texts'], mode='auto')
            self.assertEqual({row['id'] for row in some['matches']}, {'s0', 's1'})
            self.assertEqual(some['sources'][0]['corrected']['matches'], 2)
            none = call('search_kbs', term='moter', sources=['texts'], mode='auto', kinds=['fact'])
            self.assertEqual((none['matches'], none['sources'][0]['corrected']['matches']), ([], 0))
            self.assertIn('recovery', none)

    def test_the_pages_of_a_corrected_search_continue_and_the_excerpt_shows_the_corrected_word(self):
        self.words(rows=[f'The valve {n} opens. {"Text. " * 100}' for n in range(30)])
        with self.server() as (call, _):
            ask = dict(term='vavle', sources=['texts'], detail='references', page_size=7)
            reply = call('search_kbs', **ask)
            ids = []
            while True:
                ids += [row['id'] for row in reply['matches']]
                self.assertTrue(all('valve' in row['excerpt'] for row in reply['matches']))
                if reply['page']['next_offset'] is None:
                    break
                reply = call('search_kbs', **ask, offset=reply['page']['next_offset'], snapshot=reply['page']['snapshot'])
            self.assertEqual((len(ids), len(set(ids))), (30, 30))

    def test_corrected_matches_stand_beside_the_matches_of_another_source(self):
        self.words('one', rows=self.TEXTS)
        self.words('two', rows=['The eror budgte policy is the title of a joke.'])
        with self.server() as (call, _):
            reply = call('search_kbs', term='eror polixy', sources=['one', 'two'], mode='auto')
            self.assertEqual([state['corrected']['words'] for state in reply['sources']], [dict(polixy='policy')] * 2)       # `two` holds eror
            self.words('three', rows=['The policy of the harbor.'])
            self.files(one='one.sqlite3', three='three.sqlite3')        # `two` would spell budgte
        with self.server() as (call, _):
            reply = call('search_kbs', term='budgte policy', sources=['one', 'three'], mode='auto')
            self.assertEqual({row['kb'] for row in reply['matches'][:2]}, {'one', 'three'})
            self.assertEqual([state.get('corrected', {}).get('words') for state in reply['sources']], [dict(budgte='budget'), None])

    def test_the_time_limit_of_the_correction_is_named_and_the_typed_matches_stay(self):
        self.words(rows=self.TEXTS)
        with self.server() as (call, _), patch.object(search_recovery, 'corrected_words', return_value=None):
            reply = call('search_kbs', term='eror budgte policy', sources=['texts'], mode='auto')
            self.assertEqual({row['id'] for row in reply['matches']}, {'s0', 's1', 's2'})
            self.assertIn('the time limit ended the comparison', reply['sources'][0]['corrected']['reason'])
            self.assertIsNone(reply['page']['snapshot'])
        with self.server() as (call, _):
            self.assertEqual(call('search_kbs', term='eror budgte policy', sources=['texts'], mode='auto')['sources'][0]['corrected']['matches'], 2)

    def test_a_changed_record_counts_as_a_stored_word(self):
        path = self.words(rows=self.TEXTS)
        with closing(sqlite3.connect(path)) as db:
            db.execute("INSERT INTO source_statement(statement_id,section_id,statement_text,statement_kind,scope,limits,status,acquisition,_created_at,"
                       "_last_updated_at) VALUES('new','sec','The budgte list.','definition','','','active','fixture','2999-01-01','2999-01-01')")
            db.commit()
        with self.server() as (call, _):
            state, = call('search_kbs', term='budgte list', sources=['texts'], mode='auto')['sources']
            self.assertNotIn('corrected', state)
            state, = call('search_kbs', term='eror', sources=['texts'], mode='auto')['sources']
            self.assertEqual(state['corrected']['matches'], 3)

    VALVE = [f'The relief valve {n} opens at its set pressure.' for n in range(6)]
    VALUE = [f'The value of the account {n} is stated.' for n in range(6)]

    def test_a_word_that_another_searched_source_holds_is_not_corrected(self):
        self.words('finance', rows=self.VALUE)
        self.words('pumps', rows=self.VALVE)
        self.words('scans', pages=self.VALVE)
        self.words('longer', rows=['All valves are closed.'])
        self.words('unread', rows=self.VALVE)
        search_index._cache_path(self.project.root / 'unread.sqlite3').unlink()
        with self.server() as (call, _):
            for other in ('pumps', 'scans', 'longer', 'unread'):
                for sources in ([other, 'finance'], ['finance', other]):
                    for mode in ({}, dict(mode='auto'), dict(mode='typo')):
                        with self.subTest(sources=sources, mode=mode):
                            reply = call('search_kbs', term='valve', sources=sources, **mode)
                            state, = [row for row in reply['sources'] if row['kb'] == 'finance']
                            self.assertNotIn('corrected', state)
                            if mode.get('mode') != 'typo':
                                self.assertEqual({row['kb'] for row in reply['matches']}, {other})
            alone = call('search_kbs', term='valve', sources=['finance'])
            self.assertEqual((alone['page']['total'], 'corrected' in alone['sources'][0]), (0, False))

    def test_the_order_of_one_source_is_not_reused_beside_a_source_that_holds_the_word(self):
        self.words('finance', rows=self.VALUE)
        self.words('pumps', rows=self.VALVE)
        with self.server() as (call, _):
            for term, sources, total in (('valxe', ['finance'], 6), ('valxe', ['finance', 'pumps'], 12), ('valve', ['finance'], 0),
                                         ('valve', ['finance', 'pumps'], 6), ('valxe', ['finance'], 6), ('valve', ['finance'], 0)):
                reply = call('search_kbs', term=term, sources=sources, mode='auto', page_size=20)
                self.assertEqual((reply['page']['total'], {row['kb'] for row in reply['matches']}),
                                 (total, set(sources if term == 'valxe' else sources[1:])))

    def test_a_partial_correction_adds_no_match_beside_the_typed_matches_of_another_source(self):
        self.words('one', rows=['The motor turns.', 'The gasket seals.'])
        self.words('two', rows=['The harbor crane.'])
        with self.server() as (call, _):
            reply = call('search_kbs', term='moter gaskit crane', sources=['one', 'two'], mode='auto')
            self.assertEqual([row['kb'] for row in reply['matches']], ['two'])
            self.assertEqual(reply['sources'][0]['corrected']['matches'], 0)

    def test_a_source_without_a_complete_answer_stops_the_correction_and_is_named(self):
        self.words('finance', rows=self.VALUE)
        self.words('pumps', rows=self.VALVE)
        with self.server() as (call, _), patch.object(search_recovery, 'holds_word', side_effect=sqlite3.OperationalError('interrupted')):
            reply = call('search_kbs', term='valve', sources=['finance', 'pumps'], mode='auto', page_size=20)
            self.assertEqual({row['kb'] for row in reply['matches']}, {'pumps'})
            self.assertIn('the source pumps gave no complete answer for the word "valve"', reply['sources'][0]['corrected']['reason'])
            self.assertIsNone(reply['page']['snapshot'])

    def test_the_records_of_a_stored_word_stand_before_the_records_of_its_replacement(self):
        self.words(rows=[*self.VALVE[:2], *['The mistral value.'] * 9], pages=[*self.VALVE[2:4], *self.VALUE])
        with self.server() as (call, _):
            for detail in ('full', 'references'):
                reply = call('search_kbs', term='mitral valve', sources=['texts'], mode='auto', detail=detail)
                self.assertEqual({row['id'] for row in reply['matches'][:4]}, {'s0', 's1', 'd0', 'd1'})
                self.assertFalse(any(row['match_explanation'].get('corrected') for row in reply['matches'][:4]))

    def test_a_reply_with_corrected_matches_only_keeps_the_recovery(self):
        self.words(rows=self.VALUE)
        with self.server() as (call, _):
            for detail in ('full', 'references'):
                ask = dict(term='valve', sources=['texts'], mode='auto', detail=detail, page_size=4)
                reply = call('search_kbs', **ask)
                self.assertEqual((len(reply['matches']), reply['page']['total']), (4, 6))
                self.assertTrue(reply['recovery']['causes'])
                self.assertIn('Each match of this reply holds a corrected word', reply['recovery']['text'])
                self.assertIn('eng_sk recall valve', reply['recovery']['earlier_work'])
                following = call('search_kbs', **ask, offset=4, snapshot=reply['page']['snapshot'])
                self.assertEqual((len(following['matches']), 'recovery' in following), (2, False))
            self.assertNotIn('recovery', call('search_kbs', term='value', sources=['texts'], mode='auto'))

    def test_a_word_that_a_configured_source_spells_gets_a_statement_and_no_match_of_a_similar_word(self):
        cases = (('valve', self.VALUE, self.VALVE, 'value', 6), ('gasket', ['The basket of the shop.', 'A basket.'], ['The gasket seals.'], 'basket', 2),
                 ('Kupplung', ['Die Kupplang.'], ['Die Kupplung.'], 'kupplang', 1))
        for number, (word, own, other, similar, count) in enumerate(cases):
            self.words(f'own{number}', rows=own)
            self.words(f'other{number}', rows=other)
        with self.server() as (call, checked):
            for number, (word, own, other, similar, count) in enumerate(cases):
                for detail in ('full', 'references'):
                    with self.subTest(word=word, detail=detail):
                        reply = call('search_kbs', term=word, sources=[f'own{number}'], detail=detail, page_size=5, kinds=['statement'])
                        row, = reply['absent_words']
                        self.assertLess(list(reply).index('absent_words'), list(reply).index('matches'))
                        self.assertEqual((reply['matches'], reply['page']['total'], reply['sources'][0]['outcome']), ([], 0, 'complete_no_match'))
                        self.assertEqual((row['word'], row['sources'], row['spelled_in']), (word, [f'own{number}'], [f'other{number}']))
                        self.assertIn(f'No record of own{number} holds the word "{word}"', row['text'])
                        self.assertEqual((row['suggestion']['word'], row['suggestion']['documents']), (similar, count))
                        following = row['suggestion']['next_call']
                        self.assertEqual(following['arguments'], dict(term=similar, sources=[f'own{number}'], detail=detail, page_size=5, kinds=['statement']))
                        self.assertEqual(call(following['tool'], **following['arguments'])['page']['total'], count)
            self.assertFalse([name for name in checked if name.startswith('other')])      # the word index answers, and no other file opens

    def test_a_typing_error_that_a_configured_source_holds_keeps_the_marked_matches(self):
        cases = (('managment', 'management'), ('refered', 'referred'), ('maintainance', 'maintenance'), ('requirment', 'requirement'))
        self.words('office', rows=[f'The {word} of the team.' for _, word in cases])
        self.words('library', rows=[f'The {typed} of the team.' for typed, _ in cases] + [f'The {word} of part {n}.' for _, word in cases for n in range(12)])
        with self.server() as (call, _):
            for typed, word in cases:
                for detail in ('full', 'references'):
                    for mode in ({}, dict(mode='typo')):
                        with self.subTest(typed=typed, detail=detail, mode=mode):
                            reply = call('search_kbs', term=typed, sources=['office'], detail=detail, **mode)
                            row, = reply['absent_words']
                            self.assertEqual([match['match_explanation']['corrected'] for match in reply['matches']], [word])
                            self.assertEqual((row['spelled_in'], row['typing_error_in'], row['suggestion']['word']), ([], ['library'], word))
                            self.assertIn('counts as a typing error', row['text'])
                            self.assertNotIn('correct spelling', row['text'])

    def test_a_rare_word_of_a_configured_source_is_no_typing_error(self):
        # The frequent word is a slip of no letter (valve, etching), or it stands in too few records (coating).
        for number, (typed, word, count) in enumerate((('valve', 'value', 40), ('etching', 'thing', 40), ('coating', 'coasting', 5))):
            self.words(f'own{number}', rows=[f'The {word}.'])
            self.words(f'other{number}', rows=[f'The {typed}.', *[f'The {word} {n}.' for n in range(count)]])
        with self.server() as (call, _):
            for number, typed in enumerate(('valve', 'etching', 'coating')):
                with self.subTest(typed=typed):
                    reply = call('search_kbs', term=typed, sources=[f'own{number}'])
                    row, = reply['absent_words']
                    self.assertEqual((reply['page']['total'], row['spelled_in'], 'typing_error_in' in row), (0, [f'other{number}'], False))
                    self.assertIn(f'The source other{number} holds it.', row['text'])
                    self.assertNotIn('correct spelling', row['text'])

    def test_the_form_of_a_typing_error(self):
        for typed, word in (('occured', 'occurred'), ('recieve', 'receive'), ('existant', 'existent'), ('sofware', 'software'), ('developement', 'development')):
            self.assertTrue(search_recovery.slip(typed, word), typed)
        for typed, word in (('valve', 'value'), ('tension', 'version'), ('bread', 'read'), ('plane', 'plan'), ('value', 'Value'), ('', 'a'), ('sensor', 'tensor')):
            self.assertFalse(search_recovery.slip(typed, word), typed)

    def test_a_typing_error_and_the_mode_typo_keep_the_marked_matches_after_the_statement(self):
        self.words('finance', rows=self.VALUE)
        self.words('pumps', rows=self.VALVE)
        with self.server() as (call, _):
            for term, mode, spelled in (('vlaue', {}, []), ('valve', dict(mode='typo'), ['pumps'])):
                for detail in ('full', 'references'):
                    with self.subTest(term=term, detail=detail):
                        reply = call('search_kbs', term=term, sources=['finance'], detail=detail, page_size=3, **mode)
                        row, = reply['absent_words']
                        self.assertEqual((reply['page']['total'], row['spelled_in'], row['suggestion']['documents']), (6, spelled, 6))
                        self.assertEqual({match['match_explanation']['corrected'] for match in reply['matches']}, {'value'})
                        self.assertIn('not the typed text', row['text'])
                        self.assertNotIn('mode', row['suggestion']['next_call']['arguments'])

    def test_the_matches_of_the_held_words_stay_beside_an_absent_word(self):
        self.words('finance', rows=[*self.VALUE, 'The pressure of the market.'])
        self.words('pumps', rows=self.VALVE)
        with self.server() as (call, _):
            reply = call('search_kbs', term='valve pressure', sources=['finance'], mode='auto')
            self.assertEqual([row['id'] for row in reply['matches']], ['s6'])
            self.assertEqual([row['word'] for row in reply['absent_words']], ['valve'])
            both = call('search_kbs', term='valve presure', sources=['finance'], mode='auto')
            self.assertEqual([(row['id'], row['match_explanation']['corrected']) for row in both['matches']], [('s6', 'valve pressure')])
            self.assertEqual([(row['word'], row['spelled_in']) for row in both['absent_words']], [('valve', ['pumps']), ('presure', [])])
            for term in ('value', 'the pressure', 'market', 'mark', 'value valve market'):
                words = [row['word'] for row in call('search_kbs', term=term, sources=['finance'], mode='auto').get('absent_words', ())]
                self.assertEqual(words, ['valve'] if 'valve' in term else [])
            self.assertNotIn('absent_words', call('search_kbs', term='valve', sources=['finance', 'pumps'], mode='auto'))

    def test_an_absent_or_older_index_file_of_another_source_does_not_spell_a_word(self):
        self.words('finance', rows=self.VALUE)
        index = search_index._cache_path(self.words('pumps', rows=self.VALVE))
        with self.server() as (call, _):
            self.assertEqual(call('search_kbs', term='valve', sources=['finance'], mode='auto')['page']['total'], 0)
            with closing(sqlite3.connect(index)) as db:
                db.execute("UPDATE search_state SET value='0' WHERE key='version'")
                db.commit()
            older = call('search_kbs', term='valve', sources=['finance'], mode='auto')     # the kept order of the first call is not used again
            index.unlink()
            absent = call('search_kbs', term='valve', sources=['finance'], mode='auto')
            for reply in (older, absent):
                self.assertEqual((reply['page']['total'], reply['absent_words'][0]['spelled_in']), (6, []))
                self.assertNotIn('correct spelling', reply['absent_words'][0]['text'])

    def test_a_source_without_a_complete_answer_gives_no_statement(self):
        self.words('finance', rows=self.VALUE)
        with self.server() as (call, _), patch.object(search_recovery, 'holds_word', side_effect=sqlite3.OperationalError('interrupted')):
            self.assertNotIn('absent_words', call('search_kbs', term='zeppelin', sources=['finance'], mode='auto'))

    def test_many_absent_words_leave_a_place_for_the_matches(self):
        self.words('finance', rows=self.VALUE)
        term = 'value ' + ' '.join(f'zq{"abcdefghij"[n % 10]}{"abcdefghij"[n // 10]}x' for n in range(60))
        with self.server() as (call, _):
            reply = call('search_kbs', term=term, sources=['finance'], detail='references', reply_bytes=12_000, mode='auto')
            self.assertTrue(reply['matches'])
            self.assertEqual(reply['absent_words_total'], 60)
            self.assertLess(len(reply['absent_words']), 60)
            whole = call('search_kbs', term=term, sources=['finance'], detail='references', reply_bytes=0, mode='auto')
            self.assertEqual((len(whole['absent_words']), 'absent_words_total' in whole), (60, False))


if __name__ == '__main__':
    unittest.main()
