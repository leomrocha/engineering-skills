"""Exercise fixture identity, concurrency, isolation and teardown using synthetic data."""
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import db_fixture  # noqa: E402


class FixtureTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = self.home / 'input.sqlite3'
        self.db = self.enterContext(closing(sqlite3.connect(self.source)))
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('CREATE TABLE data (value)')
        self.db.execute('INSERT INTO data VALUES (1)')
        self.db.commit()

    def test_isolated_wal_snapshot_and_lock(self):
        with db_fixture.mutable_fixture(self.source) as target:
            with closing(sqlite3.connect(target)) as db:
                self.assertEqual(db.execute('SELECT value FROM data').fetchall(), [(1,)])
                db.execute('DELETE FROM data')
                db.commit()
            with self.assertRaises(BlockingIOError):
                with db_fixture.mutable_fixture(self.source):
                    self.fail('accepted a concurrent mutating fixture')
            self.assertEqual(self.db.execute('SELECT value FROM data').fetchall(), [(1,)])
        self.assertFalse(target.parent.exists())

    def test_a_database_of_a_knowledge_base_is_no_source(self):
        folder = Path(__file__).resolve().parents[1] / 'kb'
        with mock.patch.object(db_fixture, '_snapshot', side_effect=AssertionError('a copy')), self.assertRaisesRegex(ValueError, 'one database file'):
            with db_fixture.mutable_fixture(folder / 'schema.sql'):
                self.fail('accepted a knowledge base')

    def test_cleanup_on_setup_failure(self):
        def fail(source, target):
            self.folder = target.parent
            target.touch()
            raise OSError('fixture setup failure')
        with mock.patch.object(db_fixture, '_snapshot', fail), self.assertRaises(OSError):
            with db_fixture.mutable_fixture(self.source):
                self.fail('ran after failed preparation')
        self.assertFalse(self.folder.exists())

    def test_module_reuses_one_snapshot_and_cleans_up_on_error(self):
        fixture = db_fixture.ModuleFixture()
        callbacks = []
        def cleanup(fn, *args, **kwargs):
            callbacks.append(lambda: fn(*args, **kwargs))
        def enter(cm):
            target = cm.__enter__()
            cleanup(cm.__exit__, None, None, None)
            return target
        with mock.patch.object(unittest, 'enterModuleContext', enter), \
                mock.patch.object(unittest, 'addModuleCleanup', cleanup), \
                mock.patch.object(db_fixture, '_snapshot', wraps=db_fixture._snapshot) as snapshot:
            try:
                self.assertIsNone(fixture.path)
                self.assertEqual(snapshot.call_count, 0)
                path = fixture.writable(self.source)
                self.assertEqual(fixture.writable(self.source), path)
                with self.assertRaises(ValueError):
                    fixture.writable(path)
                self.assertEqual(snapshot.call_count, 1)
            finally:
                for fn in reversed(callbacks):
                    fn()
            self.assertIsNone(fixture.path)
            self.assertFalse(path.parent.exists())

    def test_cleanup_on_test_failure(self):
        with self.assertRaisesRegex(RuntimeError, 'abort test'):
            with db_fixture.mutable_fixture(self.source) as target:
                raise RuntimeError('abort test')
        self.assertFalse(target.parent.exists())
