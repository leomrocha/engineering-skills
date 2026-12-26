"""Run each stop of the snapshot selection (kb/promote.py) as a process, with a replacement of the knowledge tests."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
import relational  # noqa: E402

# This test stands in the place of the knowledge tests of the repository. It writes the name of the database that it got.
# The variable STUB gives its behavior.
STUB = '''import os, unittest
class Knowledge(unittest.TestCase):
    def test_candidate(self):
        path = os.environ['KB_TEST_DB']
        with open(os.environ['STUB_LOG'], 'a') as log:
            log.write(path + '\\n')
        if os.environ['STUB'] == 'change':
            with open(path, 'ab') as candidate:
                candidate.write(b' ')
        self.assertNotEqual(os.environ['STUB'], 'fail')
'''


def receipt(path):
    return dict(path=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest())


class PromoteGateTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        (self.root / 'kb').mkdir()
        for pattern in ('*.py', '*.sql', '*.json'):
            for path in (ROOT / 'kb').glob(pattern):
                shutil.copy(path, self.root / 'kb')
        tests = self.root / 'tests/engineering'
        tests.mkdir(parents=True)
        (tests / '__init__.py').touch()
        (tests / 'test_knowledge.py').write_text(STUB, encoding='utf-8')
        self.selection, self.log = self.root / 'selection.json', self.root / 'stub.log'
        self.first = self.database('first', 'D1', 'D2')

    def database(self, name, *documents, title='Guide', time=None):
        """The seed of the package and one invented document for each name."""
        path = self.root / f'{name}.sqlite3'
        with closing(sqlite3.connect(path)) as db, db:
            relational.build(db, json.loads((ROOT / 'kb/seed.json').read_text(encoding='utf-8')))
            db.executemany('INSERT INTO source_document(document_id,issuer,title,_created_at) VALUES(?,?,?,?)',
                           [(ident, 'Fixture', title, time) for ident in documents])
        return path

    def promote(self, candidate, stub='pass'):
        return subprocess.run([sys.executable, '-B', str(self.root / 'kb/promote.py'), str(candidate), str(self.selection)],
                              cwd=self.root, env=dict(os.environ, STUB=stub, STUB_LOG=str(self.log)), capture_output=True, text=True)

    def selected(self):
        return json.loads(self.selection.read_text(encoding='utf-8'))

    def select_first(self):
        done = self.promote(self.first)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.before = self.selection.read_bytes()

    def refused(self, done, message):
        """The process stopped: the message names the cause, and the selection file keeps its bytes."""
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertIn(message, done.stderr)
        self.assertEqual(self.selection.read_bytes(), self.before)
        self.assertEqual(list(self.root.glob('tmp*')), [])

    def test_first_selection_names_the_tested_candidate_and_no_previous_file(self):
        self.select_first()
        self.assertEqual((self.selected()['current'], self.selected()['previous']), (receipt(self.first), None))
        self.assertEqual(self.log.read_text().splitlines(), [str(self.first)])

    def test_candidate_with_each_prior_row_and_one_more_replaces_the_selection(self):
        self.select_first()
        # The time of a row is no content: another time replaces no record.
        more = self.database('more', 'D1', 'D2', 'D3', time='2026-01-01T00:00:00.000000Z')
        done = self.promote(more)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual((self.selected()['current'], self.selected()['previous']), (receipt(more), receipt(self.first)))
        self.assertEqual(self.log.read_text().splitlines(), [str(self.first), str(more)])

    def test_candidate_that_loses_or_replaces_a_prior_row_is_refused(self):
        self.select_first()
        for candidate in (self.database('lost', 'D1', 'D3'), self.database('replaced', 'D1', 'D2', title='Other')):
            with self.subTest(candidate=candidate.name):
                self.refused(self.promote(candidate), 'candidate loses or replaces existing records')

    def test_candidate_that_fails_the_knowledge_tests_is_refused(self):
        self.select_first()
        self.refused(self.promote(self.database('more', 'D1', 'D2', 'D3'), stub='fail'), 'test_candidate')

    def test_candidate_that_changes_during_the_tests_is_refused(self):
        self.select_first()
        self.refused(self.promote(self.database('more', 'D1', 'D2', 'D3'), stub='change'), 'candidate changed during review')

    def test_changed_previous_file_stops_the_selection(self):
        self.select_first()
        with closing(sqlite3.connect(self.first)) as db, db:
            db.execute("DELETE FROM source_document WHERE document_id='D2'")
        self.refused(self.promote(self.database('more', 'D1', 'D2', 'D3')), 'previous snapshot changed')

    def add(self, *documents):
        with closing(sqlite3.connect(self.first)) as db, db:
            db.executemany("INSERT INTO source_document(document_id,issuer,title) VALUES(?,'Fixture','Guide')", [(name,) for name in documents])

    def test_an_import_into_the_one_file_replaces_the_selection(self):
        self.select_first()
        earlier = receipt(self.first)
        self.add('D3')
        done = self.promote(self.first)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual((self.selected()['current'], self.selected()['previous']), (receipt(self.first), earlier))
        self.assertEqual(len(list(self.root.glob('*.sqlite3'))), 1)

    def test_a_lost_or_replaced_record_of_the_one_file_is_refused(self):
        for change in ("DELETE FROM source_document WHERE document_id='D2'", "UPDATE source_document SET title='Other' WHERE document_id='D1'"):
            with self.subTest(change=change):
                self.selection.unlink(missing_ok=True)
                self.first.unlink()
                self.first = self.database('first', 'D1', 'D2')
                self.select_first()
                with closing(sqlite3.connect(self.first)) as db, db:
                    db.execute(change)
                self.refused(self.promote(self.first), 'candidate loses or replaces existing records')

    def test_a_selection_of_an_earlier_version_without_records_names_the_cause(self):
        self.select_first()
        self.selection.write_text(json.dumps(dict(current=receipt(self.first), previous=None)))
        self.before = self.selection.read_bytes()
        self.add('D3')
        self.refused(self.promote(self.first), 'holds no record of the earlier content')

    def test_first_candidate_that_fails_the_knowledge_tests_writes_no_selection(self):
        self.assertNotEqual(self.promote(self.first, stub='fail').returncode, 0)
        self.assertFalse(self.selection.exists())


if __name__ == '__main__':
    unittest.main()
