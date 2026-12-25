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
import mcp_catalog  # noqa: E402
from resource_private import SCHEMA  # noqa: E402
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


if __name__ == '__main__':
    unittest.main()
