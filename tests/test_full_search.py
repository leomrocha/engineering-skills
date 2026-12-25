"""The files that a call of the knowledge server opens, the time of their first check, and the replies on a sample file."""
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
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


if __name__ == '__main__':
    unittest.main()
