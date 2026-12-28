"""Verify values kept for one database file, and file checks that run beside the answers of the server."""

from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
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


class ListRows(FileCase):
    """The pages of a list continue after the key of the row before them."""

    def setUp(self):
        super().setUp()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('CREATE TABLE part(key TEXT,number INTEGER,name TEXT,UNIQUE(key,number))')
            db.executemany('INSERT INTO part VALUES(?,?,?)', [(f'k{number // 3:05}', number % 3, 'odd' if number % 2 else 'even') for number in range(3000)])
        self.db = sqlite3.connect(self.path)
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)

    def page(self, limit, offset, where='', values=(), key=('key', 'number')):
        steps = [0]
        self.db.set_progress_handler(lambda: steps.__setitem__(0, steps[0] + 1), 1)
        rows = file_cache.list_rows(self.db, 'SELECT * FROM part', ' FROM part', key, where, values, limit, offset)
        self.db.set_progress_handler(None, 0)
        return [tuple(row) for row in rows], steps[0]

    def test_each_page_equals_the_page_of_the_complete_list(self):
        for where, values in (('', ()), (' WHERE name=?', ('odd',))):
            whole = [tuple(row) for row in self.db.execute('SELECT * FROM part' + where + ' ORDER BY key,number', values)]
            for limit, offset in ((10, 0), (10, 10), (10, 20), (7, 1003), (7, 1010), (10, len(whole) - 5), (10, len(whole)), (10, len(whole) + 9), (-1, 5), (-1, 0)):
                with self.subTest(where=where, limit=limit, offset=offset):
                    self.assertEqual(self.page(limit, offset, where, values)[0], whole[offset:] if limit < 0 else whole[offset:offset + limit])

    def test_the_next_page_takes_the_steps_of_the_first_page(self):
        first = self.page(10, 0)[1]
        self.page(10, 2000)
        self.assertLess(self.page(10, 2010)[1], first * 3)

    def test_a_key_without_a_value_loses_no_row(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executemany('INSERT INTO part VALUES(NULL,?,?)', [(number, 'none') for number in range(4)])
        whole = [tuple(row) for row in self.db.execute('SELECT * FROM part ORDER BY key,number')]
        for offset in range(0, 12, 2):
            self.assertEqual(self.page(2, offset)[0], whole[offset:offset + 2])

    def ordered(self, limit, offset, where='', values=()):
        steps = [0]
        self.db.set_progress_handler(lambda: steps.__setitem__(0, steps[0] + 1), 1)
        rows = file_cache.ordered_rows(self.db, 'p.*', 'part p', ('p.key', 'p.number'), "p.name='odd' DESC,p.number DESC,p.key", where, values, limit, offset)
        self.db.set_progress_handler(None, 0)
        return [tuple(row) for row in rows], steps[0]

    def test_an_order_with_an_expression_gives_each_page_by_its_keys(self):
        for where, values in (('', ()), (' WHERE p.number<?', (2,))):
            whole = [tuple(row) for row in self.db.execute(f"SELECT * FROM part p{where} ORDER BY name='odd' DESC,number DESC,key", values)]
            first = self.ordered(10, 0, where, values)[1]
            for limit, offset in ((10, 0), (10, 10), (7, 1003), (10, len(whole) - 5), (10, len(whole)), (-1, 5), (-1, 0)):
                with self.subTest(where=where, limit=limit, offset=offset):
                    found, steps = self.ordered(limit, offset, where, values)
                    self.assertEqual(found, whole[offset:] if limit < 0 else whole[offset:offset + limit])
                    if offset > 10 and limit > 0:
                        self.assertLess(steps, first / 20)

    def test_the_kept_keys_have_a_limit_for_all_lists_and_none_for_one_list(self):
        made = []
        keep = lambda name, count: file_cache.kept_keys(self.db, name, lambda: made.append(name) or [0] * count)  # noqa: E731
        with patch.object(file_cache, 'LIST_KEYS', 100):
            self.assertEqual(len(keep('long', 500)), 500)
            keep('long', 500)
            self.assertEqual(made, ['long'])
            keep('a', 60), keep('b', 40), keep('a', 60), keep('b', 40)
            self.assertEqual(made, ['long', 'a', 'b'])
            keep('c', 1), keep('b', 40), keep('a', 60)
            self.assertEqual(made, ['long', 'a', 'b', 'c', 'a'])
        self.assertIsNone(file_cache.kept_keys(self.db, 'ended', lambda: None))
        self.assertEqual(file_cache.kept_keys(self.db, 'ended', lambda: [1]), [1])

    def test_a_changed_file_gets_new_places(self):
        self.page(10, 0)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO part VALUES('a',0,'new')")
        whole = [tuple(row) for row in self.db.execute('SELECT * FROM part ORDER BY key,number')]
        self.assertEqual(self.page(10, 10)[0], whole[10:20])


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


class StoredCheck(FileCase):
    """A passed check that an earlier process stored, and the state of the file after a restart of the computer."""

    def setUp(self):
        super().setUp()
        for change in (patch.dict(os.environ, XDG_CACHE_HOME=str(self.path.parent / 'cache')),
                       patch.object(mcp_catalog, 'capabilities', self.capabilities)):
            change.start()
            self.addCleanup(change.stop)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executemany('INSERT INTO item VALUES(?)', [('x' * 900,)] * 50)
        self.assertTrue(mcp_catalog.store_file_check(self.path))

    def capabilities(self, db, *, file_checked=False, sealed=False):
        self.sealed = sealed
        if not file_checked:
            mcp_catalog.check_file(db)
        return ['statements'], ['statements']

    def open(self):
        """A connection as the server opens it. The end of a connection with write access and a mapped file moves the change time."""
        return closing(sqlite3.connect(self.path.resolve().as_uri() + '?mode=ro', uri=True))

    def new_process(self, **options):
        """The count of the checks of one call in a new process, or the text of its refusal."""
        with patch.object(mcp_catalog, 'CHECKED_FILES', {}), patch.object(mcp_catalog, 'FILE_CHECKS', mcp_catalog.FileChecks()), \
                patch.object(mcp_catalog, 'check_file', wraps=mcp_catalog.check_file) as check, self.open() as db:
            try:
                mcp_catalog.checked_capabilities(db, self.path, **options)
            except (ValueError, sqlite3.Error) as error:
                return str(error)
            finally:
                mcp_catalog.FILE_CHECKS.wait([self.path])
            return check.call_count

    def stored(self, name=mcp_catalog.passed_check_file, **parts):
        """Give the stored stamp other values, as after a restart."""
        place, target = ['device', 'inode', 'mode', 'size', 'written', 'changed'], name(self.path)
        row = json.loads(target.read_text())
        for part, value in parts.items():
            row['stamp'][0][place.index(part)] += value
        target.write_text(json.dumps(row))

    def damage(self):
        raw = bytearray(self.path.read_bytes())
        raw[4096:4196] = b'\xff' * 100
        with open(self.path, 'r+b') as file:
            file.write(raw)

    def test_a_restart_keeps_the_check_of_an_unchanged_file(self):
        self.stored(device=1)
        self.assertEqual(self.new_process(), 0)
        self.stored(device=5)
        self.assertEqual(self.new_process(wait=False), 0)

    def test_another_change_time_answers_at_once_and_runs_the_check_beside_the_answer(self):
        os.chmod(self.path, 0o600)              # another change time and another mode, and the same content
        for wait in (True, False):
            with self.subTest(wait=wait), patch.object(mcp_catalog, 'CHECKED_FILES', {}), \
                    patch.object(mcp_catalog, 'FILE_CHECKS', mcp_catalog.FileChecks()):
                go, check, calls = threading.Event(), mcp_catalog.check_file, []
                self.addCleanup(go.set)
                with patch.object(mcp_catalog, 'check_file', lambda db, **given: (calls.append(1), go.wait(30), check(db, **given))), \
                        self.open() as db:
                    for _ in range(2):
                        self.assertEqual(mcp_catalog.checked_capabilities(db, self.path, wait=wait, beside=True), (['statements'], ['statements']))
                        self.assertTrue(mcp_catalog.FILE_CHECKS.runs(self.path))
                    go.set()
                    mcp_catalog.FILE_CHECKS.wait([self.path])
                    self.assertEqual(mcp_catalog.CHECKED_FILES['passed', str(self.path)], mcp_catalog.catalog_file_stamp(self.path))
                    mcp_catalog.checked_capabilities(db, self.path, wait=wait, beside=True)
                self.assertEqual(len(calls), 1)

    def test_a_damaged_file_with_its_modification_time_set_back_is_refused_after_one_check(self):
        before = self.path.stat()
        self.damage()
        os.utime(self.path, ns=(before.st_atime_ns, before.st_mtime_ns))
        for wait in (True, False):
            with self.subTest(wait=wait), patch.object(mcp_catalog, 'CHECKED_FILES', {}), \
                    patch.object(mcp_catalog, 'FILE_CHECKS', mcp_catalog.FileChecks()), \
                    patch.object(mcp_catalog, 'check_file', wraps=mcp_catalog.check_file) as check, self.open() as db:
                mcp_catalog.checked_capabilities(db, self.path, wait=wait, beside=True)
                mcp_catalog.FILE_CHECKS.wait([self.path])
                self.assertEqual(check.call_count, 1)
                with self.assertRaisesRegex(ValueError, 'integrity|malformed'):
                    mcp_catalog.checked_capabilities(db, self.path, wait=wait)
                with self.assertRaisesRegex(ValueError, 'first check of this file' if not wait else 'integrity|malformed'):
                    mcp_catalog.checked_capabilities(db, self.path, wait=wait)
                mcp_catalog.FILE_CHECKS.wait([self.path])

    def test_each_one_time_command_refuses_a_damaged_file_with_its_modification_time_set_back(self):
        os.chmod(self.path, 0o600)
        self.assertEqual(self.new_process(), 1)             # a good file with another change time: the check runs in the call
        before = self.path.stat()
        self.damage()
        os.utime(self.path, ns=(before.st_atime_ns, before.st_mtime_ns))
        program = ("import sqlite3,sys\nfrom pathlib import Path\nsys.path[:0]=sys.argv[2:]\nimport mcp_catalog\npath=Path(sys.argv[1])\n"
                   "def capabilities(db,*,file_checked=False,sealed=False):\n if not file_checked: mcp_catalog.check_file(db)\n return ['statements'],[]\n"
                   "mcp_catalog.capabilities=capabilities\n"
                   "try: mcp_catalog.checked_capabilities(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True),path)\n"
                   "except (ValueError,sqlite3.Error) as error: print('refused',error)\nelse: print('answer')")
        root = Path(mcp_catalog.__file__).resolve().parents[1]
        for number in (1, 2):
            with self.subTest(process=number):
                shown = subprocess.run([sys.executable, '-B', '-c', program, str(self.path.resolve()), str(root / 'kb'), str(root)],
                                       capture_output=True, text=True, timeout=60)
                self.assertRegex(shown.stdout, '^refused .*(integrity|malformed)', shown.stderr)

    def test_a_file_that_changed_during_its_first_check_gives_no_answer_after_a_failed_check(self):
        mcp_catalog.passed_check_file(self.path).unlink()
        with patch.object(mcp_catalog, 'CHECKED_FILES', {}), patch.object(mcp_catalog, 'FILE_CHECKS', mcp_catalog.FileChecks()):
            def call(wait=False):
                with self.open() as db:
                    try:
                        mcp_catalog.checked_capabilities(db, self.path, wait=wait, beside=True)
                        return 'answer'
                    except (ValueError, sqlite3.Error):
                        return 'refused'
                    finally:
                        mcp_catalog.FILE_CHECKS.wait([self.path])
            check = mcp_catalog.check_file

            def changed(db, **given):
                check(db, **given)
                self.add('second')
            with patch.object(mcp_catalog, 'check_file', changed):
                self.assertEqual(call(), 'refused')         # the first check runs, and the file changes during it
            self.assertEqual(call(), 'answer')
            good = self.path.read_bytes()
            self.damage()
            self.assertEqual([call(wait) for wait in (False, False, False, False, True, True)], ['answer'] + ['refused'] * 5)
            with open(self.path, 'r+b') as file:
                file.write(good)
            self.assertEqual([call(), call(), call()][-1], 'answer')

    def test_a_changed_a_replaced_and_a_damaged_file_get_a_check(self):
        good = mcp_catalog.passed_check_file(self.path).read_text()
        for part in ('inode', 'size', 'written'):
            with self.subTest(part=part):
                self.stored(**{part: 1})
                self.assertEqual(self.new_process(), 1)
                mcp_catalog.passed_check_file(self.path).write_text(good)
        self.assertEqual(self.new_process(), 0)
        with self.subTest('write-ahead log'):
            log = Path(f'{self.path}-wal')
            log.write_bytes(b'')
            self.assertFalse(mcp_catalog.check_holds(mcp_catalog.read_passed_check(self.path), mcp_catalog.catalog_file_stamp(self.path)))
            log.unlink()
        with self.subTest('copy'):
            other = self.path.with_name('copy')
            shutil.copy2(self.path, other)
            os.replace(other, self.path)
            self.assertEqual(self.new_process(), 1)
        self.assertTrue(mcp_catalog.store_file_check(self.path))
        self.damage()
        self.assertRegex(str(self.new_process()), 'integrity|malformed')

    def test_the_seal_also_compares_the_change_time(self):
        stamp = mcp_catalog.catalog_file_stamp(self.path)
        seal = mcp_catalog.passed_seal_file(self.path)
        seal.write_text(json.dumps(mcp_catalog.passed_check(stamp, mcp_catalog.SEAL_CHECK_VERSION)))
        self.stored(mcp_catalog.passed_seal_file, device=1)
        self.new_process()
        self.assertTrue(self.sealed)
        before = self.path.stat()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE item SET name='other' WHERE name='first'")
        os.utime(self.path, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.new_process()
        self.assertFalse(self.sealed)

    def test_a_stored_check_of_an_earlier_content_lets_a_search_answer_beside_the_new_check(self):
        self.add('second')
        with patch.object(mcp_catalog, 'CHECKED_FILES', {}), patch.object(mcp_catalog, 'FILE_CHECKS', mcp_catalog.FileChecks()):
            go, check = threading.Event(), mcp_catalog.check_file
            self.addCleanup(go.set)
            with patch.object(mcp_catalog, 'check_file', lambda db, **given: (go.wait(30), check(db, **given))), \
                    self.open() as db:
                self.assertEqual(mcp_catalog.checked_capabilities(db, self.path, wait=False), (['statements'], ['statements']))
                self.assertTrue(mcp_catalog.FILE_CHECKS.runs(self.path))
                go.set()
                mcp_catalog.FILE_CHECKS.wait([self.path])
                self.assertEqual(mcp_catalog.CHECKED_FILES['passed', str(self.path)], mcp_catalog.catalog_file_stamp(self.path))
        self.assertEqual(self.new_process(), 1)         # a call without a time limit waits for the check

    def test_a_damaged_file_with_an_earlier_check_is_refused_after_its_check(self):
        self.damage()
        with patch.object(mcp_catalog, 'CHECKED_FILES', {}), patch.object(mcp_catalog, 'FILE_CHECKS', mcp_catalog.FileChecks()), \
                self.open() as db:
            mcp_catalog.checked_capabilities(db, self.path, wait=False)
            mcp_catalog.FILE_CHECKS.wait([self.path])
            for text in ('integrity|malformed', 'first check of this file', 'integrity|malformed'):
                with self.assertRaisesRegex(ValueError, text):
                    mcp_catalog.checked_capabilities(db, self.path, wait=False)
                mcp_catalog.FILE_CHECKS.wait([self.path])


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
