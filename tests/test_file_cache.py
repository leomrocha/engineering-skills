"""Verify values kept for one database file, and file checks that run beside the answers of the server."""

from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))

import discovery
import file_cache
import mcp_catalog


class FileCase(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.path = Path(work.name).resolve() / 'demo.sqlite3'
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('CREATE TABLE item(name TEXT)')
            db.execute("INSERT INTO item VALUES('first')")

    def add(self, name):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('INSERT INTO item VALUES(?)', (name,))


class FileValue(FileCase):
    def setUp(self):
        super().setUp()
        self.calls = 0

    def names(self, db):
        self.calls += 1
        return [row[0] for row in db.execute('SELECT name FROM item ORDER BY name')]

    def test_value_stays_until_the_file_changes(self):
        for _ in range(3):
            with closing(sqlite3.connect(self.path)) as db:
                self.assertEqual(file_cache.file_value(db, 'names', self.names), ['first'])
        self.assertEqual(self.calls, 1)
        self.add('second')
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(file_cache.file_value(db, 'names', self.names), ['first', 'second'])
        self.assertEqual(self.calls, 2)

    def test_open_transaction_and_memory_database_keep_no_value(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("INSERT INTO item VALUES('open')")
            self.assertEqual(file_cache.file_value(db, 'names', self.names), ['first', 'open'])
            db.rollback()
            self.assertEqual(file_cache.file_value(db, 'names', self.names), ['first'])
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('CREATE TABLE item(name TEXT)')
            before = self.calls
            file_cache.file_value(db, 'names', self.names)
            file_cache.file_value(db, 'names', self.names)
            self.assertEqual(self.calls, before + 2)

    def test_number_of_kept_values_has_a_limit(self):
        with patch.object(file_cache, '_VALUES', {}), closing(sqlite3.connect(self.path)) as db:
            for number in range(file_cache.MAX_ENTRIES + 3):
                file_cache.file_value(db, f'names-{number}', self.names)
            self.assertEqual(len(file_cache._VALUES), file_cache.MAX_ENTRIES)


    def test_the_values_of_four_files_with_ten_names_stay(self):
        paths = [self.path.with_name(f'file-{number}.sqlite3') for number in range(4)]
        for path in paths:
            path.write_bytes(self.path.read_bytes())
        for _ in range(3):
            for path in paths:
                with closing(sqlite3.connect(path)) as db:
                    for name in range(10):
                        file_cache.file_value(db, f'four-{name}', self.names)
        self.assertEqual(self.calls, 40)


class FileChecks(FileCase):
    def setUp(self):
        super().setUp()
        for target, value in (('CHECKED_FILES', {}), ('FILE_CHECKS', mcp_catalog.FileChecks())):
            change = patch.object(mcp_catalog, target, value)
            change.start()
            self.addCleanup(change.stop)
        for target, value in (('read_passed_check', lambda path: None),
                              ('capabilities', self.capabilities)):
            change = patch.object(mcp_catalog, target, value)
            change.start()
            self.addCleanup(change.stop)
        self.in_call = []

    def capabilities(self, db, file_checked=False):
        self.in_call.append(not file_checked)
        return ['resources'], ['list']

    def call(self):
        with closing(sqlite3.connect(self.path)) as db:
            result = mcp_catalog.checked_capabilities(db, self.path)
        thread = mcp_catalog.FILE_CHECKS.running.get(str(self.path))
        if thread is not None:
            thread.join(10)
        return result

    def test_first_check_runs_in_the_call_and_a_changed_file_gets_its_check_beside_the_answer(self):
        with patch.object(mcp_catalog, 'check_file') as check:
            self.assertEqual(self.call(), (['resources'], ['list']))
            self.assertEqual((self.in_call, check.call_count), ([True], 0))
            self.add('second')
            self.call()
            self.assertEqual((self.in_call, check.call_count), ([True, False], 1))
            self.call()
            self.assertEqual((self.in_call, check.call_count), ([True, False], 1))

    def test_failed_check_refuses_the_next_call_and_the_call_after_it_checks_again(self):
        with patch.object(mcp_catalog, 'check_file', side_effect=ValueError('damaged page')):
            self.call()
            self.add('second')
            self.call()
            with self.assertRaisesRegex(ValueError, 'damaged page'):
                self.call()
        self.call()
        self.assertEqual(self.in_call, [True, False, True])


class QuestionMatch(unittest.TestCase):
    def test_question_words_do_not_enter_the_match(self):
        with closing(sqlite3.connect(':memory:')) as db:
            match, subject, forms = discovery.question_match(db, 'How do I prevent a deadlock in the queue?', set())
            self.assertEqual(subject, ['prevent', 'deadlock', 'queue'])
            self.assertEqual((match, forms), ('"prevent" OR "deadlock" OR "queue"', []))
            self.assertEqual(discovery.question_match(db, 'What is a deadlock?', set())[0], '"deadlock"')
            self.assertEqual(discovery.question_match(db, 'What is it?', set())[0], '')


if __name__ == '__main__':
    unittest.main()
