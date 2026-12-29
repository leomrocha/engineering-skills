"""An outage of a PostgreSQL server: the offline copy that answers, its refresh, the return of the server and the open writes.

tests/postgres_fixture.py names the variables of the server. An outage is a closed or silent local address of the test: no test
stops a server. The class State needs no server. Each record is invented.
"""
from contextlib import closing
from datetime import timedelta
import hashlib
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import postgres_fixture as fixture  # noqa: E402
import test_postgres_loading as loading  # noqa: E402
import collection_store  # noqa: E402
import storage_state  # noqa: E402

KB, DRIVER, REASON = loading.KB, loading.DRIVER, loading.REASON
PROFILE = dict(host='private-host', port=5432, database='private-database', schema='s', user='private-user', test_first_seconds=1, test_most_seconds=60)
FACT = dict(entities=[dict(entity_id='ex:Lost', kind='class')],
            facts=[dict(triple=['ex:Lost', 'ex:states', 'x'], object_kind='literal', passage_id='psg-b')])
FORM = dict(reason='wrong form', forms=[dict(meaning_id='m-retry', written_form='nouvel essai', language='fr')])


def state_files(project):
    return sorted((project.home / 'state/engineering-skills/storage').rglob('*.json'))


class State(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        for change in (patch.dict(os.environ, XDG_STATE_HOME=str(self.folder / 'state'), XDG_CACHE_HOME=str(self.folder / 'cache')),
                       patch.object(storage_state, 'now', lambda: self.time), patch.object(storage_state.random, 'uniform', lambda low, high: high)):
            change.start()
            self.addCleanup(change.stop)
        self.time = storage_state.moment_of('2026-01-01T00:00:00+00:00')

    def state(self, **changes):
        return storage_state.ProfileState({**PROFILE, **changes})

    def waits(self, count, **changes):
        found = []
        for _ in range(count):
            state = self.state(**changes)
            state.failed()
            found.append((storage_state.moment_of(state.row['outage']['next_test_at']) - self.time).total_seconds())
        return found

    def test_the_waits_grow_to_the_highest_value_and_start_again_after_a_return(self):
        self.assertEqual(self.waits(8), [1, 2, 4, 8, 16, 32, 60, 60])
        self.assertEqual(self.state().row['outage']['failures'], 8)
        self.assertIsNotNone(self.state().waiting())
        self.time += timedelta(seconds=61)
        self.assertIsNone(self.state().waiting())
        self.assertEqual(self.state().answered('c', 'one', '1.0')['failures'], 8)
        self.assertIsNone(self.state().answered('c', 'one', '1.0'))
        self.assertEqual(self.waits(2), [1, 2])

    def test_the_random_part_shortens_a_wait_to_the_half_at_most(self):
        with patch.object(storage_state.random, 'uniform', lambda low, high: low):
            self.assertEqual(self.waits(3), [0.5, 1, 2])

    def test_the_value_0_tests_at_each_call(self):
        self.assertEqual(self.waits(3, test_first_seconds=0), [0, 0, 0])
        self.assertIsNone(self.state(test_first_seconds=0).waiting())

    def test_the_value_0_tests_after_a_wait_that_an_earlier_value_stored(self):
        self.waits(4)
        self.assertIsNotNone(self.state().waiting())
        self.assertIsNone(self.state(test_first_seconds=0).waiting())

    def test_a_clock_that_went_back_does_not_stop_the_tests(self):
        self.waits(1)
        self.time -= timedelta(days=3)
        self.assertIsNone(self.state().waiting())

    def test_a_folder_that_refuses_a_write_stops_nothing(self):
        (self.folder / 'state').write_text('a file in the place of the folder')
        state = self.state()
        state.failed()
        self.assertIsNone(state.waiting())
        self.assertEqual((state.outage()['state'], state.outage()['next_test_at']), ('not stored', None))
        self.assertFalse(storage_state.begin_write(self.folder, dict(operation_id='a')))
        self.assertEqual(storage_state.open_writes(self.folder), [])

    def test_a_damaged_file_counts_as_no_state(self):
        state = self.state()
        state.failed()
        for text in ('', '[]', '{"version": 2}', '{"version": 1, "outage": 3, "collections": [1]}', '{"version": 1, "outage": {"since": 4}}'):
            with self.subTest(text):
                state.path.write_text(text)
                self.assertIsNone(self.state().waiting())
                self.assertIsNone(self.state().difference('c', 'one', '1.0'))
        self.state().failed()
        self.assertEqual(self.state().row['outage']['failures'], 1)

    def test_a_file_has_the_mode_600_and_names_no_server(self):
        state = self.state()
        state.failed()
        state.answered('c', 'one', '1.0')
        self.assertEqual(state.path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn('private', state.path.name + state.path.read_text())
        before = state.path.stat().st_mtime_ns
        self.state().answered('c', 'one', '1.0')
        self.assertEqual(state.path.stat().st_mtime_ns, before)     # an equal answer writes nothing
        self.assertNotEqual(self.state(user='other').path, state.path)

    def test_two_objects_keep_the_values_of_each_other(self):
        one, two = self.state(), self.state()
        one.answered('a', 'one', '1.0')
        two.answered('b', 'one', '1.0')
        self.assertEqual(self.state().row['collections'].keys(), {'a', 'b'})
        one.answered('a', 'one', '1.4')
        two.answered('a', 'one', '1.3')         # an earlier transaction that ends later
        self.assertEqual(self.state().collection('a')['revision'], '1.4')

    def test_a_change_waits_for_the_change_of_another_object(self):
        one, two, inside, done = self.state(), self.state(), threading.Event(), []

        def slow(row):
            inside.set()
            time.sleep(0.3)
            row['collections']['b'] = dict(revision='1.0')
        first = threading.Thread(target=one.change, args=(slow,))
        first.start()
        inside.wait(fixture.LIMIT)
        second = threading.Thread(target=lambda: done.append(two.denied('a', 'permission')))
        second.start()
        [thread.join(fixture.LIMIT) for thread in (first, second)]
        self.assertEqual((len(done), self.state().denial('a')['cause'], self.state().collection('b')['revision']), (1, 'permission', '1.0'))

    def test_processes_at_one_time_lose_no_value(self):
        code = (f"import sys\nsys.path.insert(0, {str(fixture.ROOT / 'kb')!r})\nimport storage_state\nfor number in range(40):\n"
                f"  state = storage_state.ProfileState({PROFILE!r})\n  name = sys.argv[1] + str(number)\n"
                "  state.denied(name, 'permission') if sys.argv[1] == 'a' else state.answered(name, 'one', '1.0')")
        running = [subprocess.Popen([sys.executable, '-B', '-c', code, name]) for name in 'abc']
        self.assertEqual([process.wait(fixture.LIMIT) for process in running], [0] * 3)
        state = self.state()
        self.assertEqual((len(state.row['collections']), sum(bool(state.denial(f'a{number}')) for number in range(40))), (120, 40))

    def test_a_folder_without_a_lock_stops_no_change(self):
        with patch.object(storage_state.fcntl, 'flock', side_effect=OSError('no lock')):
            self.state().denied('a', 'permission')
        self.assertEqual(self.state().denial('a')['cause'], 'permission')

    def test_another_cause_is_no_denial(self):
        for cause in ('outage', 'schema', 'certificate', 'server', 'driver'):
            self.state().denied('a', cause)
        self.assertIsNone(self.state().denial('a'))

    def test_an_accepted_server_stays_accepted_beside_a_later_copy(self):
        state = self.state()
        self.assertEqual(state.difference('c', 'one', '1.0', '1.2')[0], 'revision')
        state.answered('c', 'one', '1.0', accept=True, ends=False, copy='1.2')
        self.state().answered('c', 'one', '1.1')
        self.assertIsNone(self.state().difference('c', 'one', '1.1', '1.2'))
        self.assertEqual(self.state().difference('c', 'one', '1.1', '1.3')[0], 'revision')

    def test_the_order_of_two_revisions(self):
        state = self.state()
        state.answered('c', 'one', '2.9')
        for revision, cause in (('2.10', None), ('2.9', None), ('3.0', None), ('r1', None), ('2.8', 'revision'), ('1.10', 'revision')):
            self.assertEqual((state.difference('c', 'one', revision) or [None])[0], cause, revision)
        self.assertEqual(state.difference('c', 'two', '2.9')[0], 'identity')
        self.assertIsNone(state.difference('c', None, '2.9'))
        state.answered('c', 'two', '1.0', accept=True, ends=False)
        self.assertIsNone(self.state().difference('c', 'two', '1.0'))

    def test_a_denial_stays_until_the_server_answers(self):
        self.state().denied('a', 'permission')
        self.assertEqual((self.state().denial('a')['cause'], self.state().denial('b')), ('permission', None))
        self.state().denied('a', 'authentication')
        self.assertEqual(self.state().denial('b')['cause'], 'authentication')
        self.state().answered('a', 'one', '1.0')
        self.assertIsNone(self.state().denial('a') or self.state().denial('b'))

    def test_the_open_writes_belong_to_one_project_and_a_damaged_record_stays(self):
        one, two = self.folder / 'one', self.folder / 'two'
        for ident in ('b', 'A/../x', 'a'):
            self.assertTrue(storage_state.begin_write(one, dict(operation_id=ident, collection='c', command='load', started_at='2026')))
        self.assertEqual([row['operation_id'] for row in storage_state.pending(one, 'c')], ['A/../x', 'a', 'b'])
        self.assertEqual((storage_state.pending(two, 'c'), storage_state.pending(one, 'd')), ([], []))
        storage_state.end_write(one, 'A/../x')
        storage_state.write_file(one, 'a').write_text('{')
        self.assertEqual([(row['operation_id'], row.get('unreadable', False)) for row in storage_state.pending(one, 'c')], [('a', True), ('b', False)])

    def test_the_permitted_age_of_each_use(self):
        route = lambda entry, default=None: collection_store.entry_route('a', dict(route='postgresql', profile='p', **entry), 'collections', default)
        self.assertEqual(route({}).permitted_age, dict(search=168, record=168, reasoning=168))
        self.assertEqual(route(dict(permitted_age_hours=dict(record=1)), dict(permitted_age_hours=24)).permitted_age, dict(search=24, record=1, reasoning=24))
        for wrong in (-1, '5', True, None, {}, dict(other=1), dict(search='1'), [1]):
            with self.subTest(wrong):
                self.assertIn('permitted_age_hours', str(route(dict(permitted_age_hours=wrong)).fault))

    def test_the_receipt_names_both_files_during_a_replacement(self):
        file = self.folder.resolve() / 'copy.sqlite3'
        route = collection_store.Route('a', 'postgresql-or-offline-copy', profile='p', offline_copy=file)
        part = lambda text, revision: dict(bytes=len(text), sha256=hashlib.sha256(text).hexdigest(), revision=revision, refreshed_at='2025-12-31T00:00:00+00:00')
        receipt = dict(format=collection_store.RECEIPT, version=1, collection='a', coverage='complete', **part(b'new', '1.2'), earlier=part(b'old', '1.1'))
        collection_store.receipt_file(file).write_text(json.dumps(receipt))
        for text, revision in ((b'old', '1.1'), (b'new', '1.2')):
            file.write_bytes(text)
            self.assertEqual(collection_store.offline_copy(route)['revision'], revision)
        file.write_bytes(b'odd')
        with self.assertRaisesRegex(collection_store.StoreFault, 'SHA-256'):
            collection_store.offline_copy(route)

    def test_the_age_of_a_copy(self):
        route = collection_store.Route('a', permitted_age=dict(search=24, record=0, reasoning=100))
        age = lambda at, use: collection_store.age_of(dict(refreshed_at=at, verified='size'), route, use)
        self.assertEqual([age('2025-12-31T00:00:00+00:00', use)['age_state'] for use in ('search', 'record', 'reasoning')], ['within', 'older', 'within'])
        self.assertEqual((age('2025-12-30T12:00:00', 'search')['age_hours'], age('2025-12-30T12:00:00', 'search')['age_state']), (36, 'older'))
        future = age('2026-01-02T00:00:00+00:00', 'search')
        self.assertEqual((future['age_hours'], future['age_state']), (None, 'unknown'))


@unittest.skipIf(REASON, REASON)
class OutageCase(loading.LoadCase):
    """The collection stands on the server, one change later than the offline copy, and the project reads it through a door."""
    prefix = 'pg_02'
    more = {}

    def setUp(self):
        super().setUp()
        self.door = fixture.Door((self.server.host, self.server.port))
        self.addCleanup(self.door.close)
        self.through()
        self.switch('--route', 'postgresql-or-offline-copy', '--grant', self.reader)
        self.copy = self.folder / 'copies/copy.sqlite3'
        self.refresh('--to', str(self.copy))
        self.command('load', self.give(FACT, 'first.json'))

    def through(self, **changes):
        self.team(port=self.door.port, **{**self.more, **changes})

    def refresh(self, *args, code=0):
        return self.command('refresh', '--save', *args, code=code)

    def call(self, name, **args):
        return self.project.call(name, args, **DRIVER)

    def read(self):
        return self.call('statement_source', kb=KB, id='st-pool')

    def receipt(self, **changes):
        file = collection_store.receipt_file(self.copy)
        row = json.loads(file.read_text())
        if changes:
            file.write_text(json.dumps({**row, **changes}))
        return row

    def entry(self, **changes):
        settings = json.loads(self.project.settings.read_text())
        settings['collections'][KB].update(changes)
        self.project.settings.write_text(json.dumps(settings))

    def shown(self, action='show'):
        return next(row for row in self.project.command(action, **DRIVER)['collections'] if row['kb'] == KB)

    def count(self, table, where='true'):
        return self.sql(f'SELECT count(*) FROM {self.schema()}.{table} WHERE {where}')[0][0]

    def change(self, revision):
        """The server as a program outside this package leaves it."""
        self.sql(f"UPDATE {self.schema()}.kb_state SET revision=%s", revision)
        self.sql('UPDATE engineering_skills.kb_collection SET revision=%s', revision)


class Refresh(OutageCase):
    def patched(self, code, *args):
        """Run a command of kb/collection_load.py after a change of its module."""
        done = subprocess.run([sys.executable, '-B', '-c', f"import os, subprocess, sys\nsys.path.insert(0, {str(fixture.ROOT / 'kb')!r})\nimport collection_load\n"
                               f'{code}\nsys.exit(collection_load.main(sys.argv[1:]))', *args[:1], '--kb', KB, '--profile', 'team', *self.project.places(), *args[1:]],
                              cwd=self.project.root, env=self.project.environment(**DRIVER), text=True, capture_output=True, timeout=fixture.LIMIT)
        return done

    def test_a_refresh_brings_the_copy_to_the_present_state(self):
        before = self.copy.read_bytes()
        plan = self.command('refresh')
        self.assertEqual((plan['status'], plan['saved'], plan['revision'], plan['previous']['revision']), ('planned', False, '1.1', '1.0'))
        self.assertEqual(self.copy.read_bytes(), before)
        reply = self.refresh()
        self.assertEqual((reply['status'], reply['revision'], reply['previous']['revision'], reply['settings_changed'], reply['word_index']),
                         ('complete', '1.1', '1.0', False, 'ready'))
        self.assertEqual((reply['scope']['records'], reply['tables']['source_statement'], reply['scope']['refused_records']), ('all', 6, 0))
        self.assertIn('load', reply['operations']['absent'])
        self.assertNotIn('earlier', self.receipt())
        inode = self.copy.stat().st_ino
        self.receipt(refreshed_at='2020-01-01T00:00:00+00:00')
        again = self.refresh()
        self.assertEqual((again['status'], again['previous']['refreshed_at'], self.copy.stat().st_ino), ('unchanged', '2020-01-01T00:00:00+00:00', inode))
        self.assertGreater(self.receipt()['refreshed_at'], '2026')
        self.door.shut()
        found = self.call('facts', kb=KB, term='Lost')
        self.assertEqual((len(found['result']), found['copy']['revision'], found['copy']['age_state'], found['copy']['verified']), (1, '1.1', 'within', 'sha256'))

    def test_a_refresh_fetches_the_changed_records_only(self):
        self.refresh()
        fact = dict(triple=['ex:Pool', 'ex:limit', '40'], object_kind='literal', passage_id='psg-b')
        self.command('load', self.give(dict(facts=[fact])))
        self.command('withdraw', self.give(FORM))
        reply = self.refresh()
        self.assertEqual(reply['fetched_rows'], self.sql(f"SELECT count(DISTINCT (table_name,record_key)) FROM {self.schema()}.kb_change WHERE revision<>'1.1'")[0][0])
        found = self.command('compare', '--from', str(self.copy))
        self.assertEqual((found['status'], found['counts']['file_only'], found['counts']['server_only'], found['counts']['different']), ('equal', 0, 0, 0))
        with closing(sqlite3.connect(self.copy)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM kb_fact WHERE object='40'").fetchone(), (1,))
        # A change that kb_change does not name: the counts of the records differ, and the complete copy gives the present state.
        self.command('load', self.give(dict(facts=[dict(fact, triple=['ex:Pool', 'ex:limit', '50'])])))
        self.sql(f"DELETE FROM {self.schema()}.kb_change WHERE table_name='kb_fact'")
        self.assertIsNone(self.refresh()['fetched_rows'])
        self.assertEqual(self.command('compare', '--from', str(self.copy))['status'], 'equal')

    def test_the_original_file_of_a_switch_is_no_target(self):
        original = self.file.read_bytes()
        self.entry(offline_copy=str(self.file))
        fault = self.refresh(code=2)
        self.assertEqual((fault['cause'], '--to' in fault['error']), ('receipt', True))
        self.assertEqual(self.refresh('--to', str(self.file), code=2)['cause'], 'receipt')
        self.assertEqual(self.file.read_bytes(), original)
        other = self.folder / 'copies/other.sqlite3'
        self.entry(permitted_age_hours=5)
        self.assertTrue(self.refresh('--to', str(other))['settings_changed'])
        entry = json.loads(self.project.settings.read_text())['collections'][KB]
        self.assertEqual((entry['offline_copy'], entry['permitted_age_hours'], entry['route']), (str(other), 5, 'postgresql-or-offline-copy'))

    def test_a_route_without_a_copy_keeps_its_setting(self):
        self.project.storage(collections={KB: dict(route='postgresql', profile='team')})
        self.assertEqual(self.refresh(code=2)['cause'], 'absent')
        reply = self.refresh('--to', str(self.copy))
        self.assertEqual((reply['status'], reply['settings_changed'], 'reads no offline copy' in reply['note']), ('complete', False, True))

    def test_the_copy_holds_corrections_withdrawals_and_claims_that_disagree(self):
        self.command('withdraw', self.give(FORM))
        self.command('load', self.give(dict(facts=[dict(triple=['ex:Pool', 'ex:limit', '30'], object_kind='literal', passage_id='psg-b')])))
        self.refresh()
        with closing(sqlite3.connect(self.copy)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM kb_lexical_form WHERE written_form='nouvel essai'").fetchone(), (0,))
            self.assertEqual({row[0] for row in db.execute("SELECT object FROM kb_fact WHERE subject='ex:Pool' AND predicate='ex:limit'")}, {'20', '30'})
        self.assertEqual(self.command('compare', '--from', str(self.copy))['status'], 'equal')

    def test_three_subjects(self):
        rows = [('gear', 'A gear of 20 teeth drives the shaft.', '20 teeth'), ('seal', 'The seal holds 4 bar.', '4 bar')]
        for name, given in (('mechanical', rows), ('electrical', fixture.ELECTRICAL), ('notes', [('n', 'A note without a value.', 'none')])):
            with self.subTest(name):
                project = self.new_project(name)
                path = loading.base(self.folder / f'{name}.sqlite3', name, given)
                self.command('switch', '--to', 'postgresql', '--save', '--from', str(path), '--route', 'postgresql-or-offline-copy', project=project)
                copy = self.folder / f'copies/{name}.sqlite3'
                reply = self.command('refresh', '--save', '--to', str(copy), project=project)
                self.assertEqual((reply['revision'], loading.records(copy)), ('1.0', loading.records(path)))

    def test_a_stop_at_each_step_leaves_a_copy_that_answers(self):
        for number, (name, count) in enumerate((('.copy.json', 1), ('.writer.json', 1), ('.copy.json', 2)), 1):
            with self.subTest(name, count=count):
                self.command('load', self.give(dict(entities=[dict(entity_id=f'ex:N{number}', kind='class')]), 'step.json'))
                done = self.patched(f'left, replace = [{count}], os.replace\ndef stop(part, path):\n  left[0] -= str(path).endswith({name!r})\n'
                                    '  if not left[0]: os._exit(9)\n  replace(part, path)\nos.replace = stop', 'refresh', '--save')
                self.assertEqual(done.returncode, 9, done.stderr)
                self.door.shut()
                copy = self.read()['copy']
                # After the commit and before the last receipt, the counter and the ID of the write identify the content.
                self.assertEqual((copy['name'], copy['verified']), ('offline_copy', 'write_mark' if count == 2 else 'sha256'))
                self.door.open()
                self.assertEqual(self.refresh()['revision'], f'1.{number + 1}')
        self.assertEqual([path.name for path in self.copy.parent.iterdir() if 'part' in path.name or 'changed' in path.name], [])

    def databases(self):
        """{name: rows of source_statement} of each database file in the folder of the copy."""
        found = {}
        for path in self.copy.parent.iterdir():
            if path.read_bytes()[:16] == b'SQLite format 3\0':
                with closing(sqlite3.connect(path)) as db:
                    found[path.name] = db.execute('SELECT count(*) FROM source_statement').fetchone()[0]
        return found

    def test_a_killed_refresh_leaves_one_file_that_answers(self):
        inode = self.copy.stat().st_ino
        kill = 'import signal\nkill = lambda *args: os.kill(os.getpid(), signal.SIGKILL)\n'
        for step, code in (('before the check', 'collection_load.check_file = kill'), ('before the receipt', 'collection_load.file_facts = kill'),
                           ('with written pages', 'collection_load.CACHE_KIB, collection_load.check_file = 1, kill')):
            with self.subTest(step):
                done = self.patched(kill + code, 'refresh', '--save')
                self.assertEqual(done.returncode, -9, done.stderr)
                self.assertTrue(Path(f'{self.copy}-journal').exists())
                self.door.shut()
                copy = self.read()['copy']
                self.assertEqual((copy['name'], copy['revision'], copy['verified']), ('offline_copy', '1.0', 'sha256'))
                self.door.open()
                self.assertEqual(self.databases(), {self.copy.name: 6})
        self.assertEqual(self.refresh()['revision'], '1.1')
        self.assertEqual((self.copy.stat().st_ino, self.databases()), (inode, {self.copy.name: 6}))

    def test_a_running_refresh_writes_no_second_file_and_the_copy_answers(self):
        seen = self.folder / 'seen'
        done = self.patched('import sqlite3\ncheck = collection_load.check_file\ndef look(*args):\n  check(*args)\n'
                            f'  folder, out = {str(self.copy.parent)!r}, []\n'
                            '  for name in sorted(os.listdir(folder)):\n'
                            "    with open(os.path.join(folder, name), 'rb') as file: out += [name] if file.read(16) == b'SQLite format 3\\0' else []\n"
                            f"  text = subprocess.run([sys.executable, '-c', 'import sqlite3; print(sqlite3.connect(\"file:{self.copy}?mode=ro\", uri=True).execute("
                            f"\"SELECT count(*) FROM kb_fact\").fetchone()[0])'], capture_output=True, text=True).stdout\n"
                            f'  open({str(seen)!r}, "w").write(repr((out, text.strip().isdigit())))\n'
                            'collection_load.check_file = look', 'refresh', '--save')
        self.assertEqual((done.returncode, seen.read_text()), (0, repr(([self.copy.name], True))), done.stderr)

    def test_a_fault_leaves_the_content_and_the_next_refresh_goes_on(self):
        before = self.copy.read_bytes()
        done = self.patched("def fault(*args): raise collection_load.StoreFault('server', 'invented')\ncollection_load.check_file = fault", 'refresh', '--save')
        self.assertEqual((done.returncode, self.copy.read_bytes(), Path(f'{self.copy}-journal').exists()), (2, before, False), done.stderr)
        new = self.folder / 'copies/sub/new.sqlite3'
        self.copy.rename(self.folder / 'moved')
        done = self.patched("def fault(*args): raise collection_load.StoreFault('server', 'invented')\ncollection_load.check_file = fault", 'refresh', '--save',
                            '--to', str(new))
        self.assertEqual((done.returncode, list(new.parent.iterdir())), (2, []), done.stderr)
        done = self.patched('import signal\ncollection_load.check_file = lambda *args: os.kill(os.getpid(), signal.SIGKILL)', 'refresh', '--save', '--to', str(new))
        self.assertEqual(done.returncode, -9, done.stderr)
        self.assertEqual(self.refresh('--to', str(new))['revision'], '1.1')
        self.assertEqual(self.command('compare', '--from', str(new))['status'], 'equal')

    def test_an_export_beside_the_offline_copy_writes_no_byte(self):
        self.refresh()
        for args in (('export',), ('refresh', '--save')):
            fault = self.command(*args, '--to', str(self.folder / 'second/x.sqlite3'), code=2)
            self.assertEqual((fault['cause'], str(self.copy) in fault['error'], (self.folder / 'second').exists()), ('receipt', True, False))
        # The file with its receipt can move to another place.
        other = self.folder / 'second/x.sqlite3'
        other.parent.mkdir()
        for path in list(self.copy.parent.glob(self.copy.name + '*')):
            path.rename(other.parent / path.name.replace(self.copy.name, other.name))
        self.assertEqual(self.refresh('--to', str(other))['settings_changed'], True)

    def test_an_unreadable_copy_and_a_copy_with_own_tables(self):
        with closing(sqlite3.connect(self.copy)) as db:
            db.executescript("""PRAGMA journal_mode=WAL; CREATE TABLE "own note"(body); INSERT INTO "own note" VALUES(x'00ff');
                CREATE VIRTUAL TABLE own_fts USING fts5(body); INSERT INTO own_fts VALUES('own words'); DELETE FROM kb_fact;
                CREATE TRIGGER own AFTER DELETE ON kb_fact BEGIN INSERT INTO "own note" VALUES('fired'); END;
                DROP INDEX IF EXISTS kb_fact_subject; ALTER TABLE term_alias ADD COLUMN mine TEXT;""")
        lines = [json.loads(line) for line in Path(self.refresh()['changed_file']).read_text().splitlines()[1:]]
        found = {table: [row['changed'] for row in lines if row['table'] == table] for table in ('own note', 'own_fts')}
        self.assertEqual(found, {'own note': [dict(body={'blob': '00ff'})], 'own_fts': [dict(rowid=1, body='own words')]})
        self.assertTrue(all(row['changed'] is None for row in lines if row['table'] == 'kb_fact'))
        self.assertIn(dict(type='trigger', name='own'), [row['key'] for row in lines if row['table'] == 'sqlite_schema'])
        self.assertEqual(self.command('compare', '--from', str(self.copy))['status'], 'equal')
        self.assertNotIn('own note', loading.records(self.copy))
        self.command('load', self.give(dict(entities=[dict(entity_id='ex:Next', kind='class')]), 'next.json'))
        self.copy.write_bytes(b'SQLite format 3\0' + b'x' * 5000)
        before = sorted(self.copy.parent.iterdir())
        fault = self.refresh(code=2)
        self.assertEqual((fault['cause'], self.copy.stat().st_size, sorted(self.copy.parent.iterdir())), ('receipt', 5016, before))

    def test_a_write_during_the_export_does_not_stop_it(self):
        path = self.give(dict(entities=[dict(entity_id='ex:Later', kind='class')]), 'during.json')
        write = [sys.executable, '-B', str(fixture.ROOT / 'kb/collection_load.py'), 'load', '--kb', KB, *self.project.places(), path]
        done = self.patched(f'check = collection_load.check_file\ndef later(*args):\n  subprocess.run({write!r}, check=True, capture_output=True)\n  check(*args)\n'
                            'collection_load.check_file = later', 'refresh', '--save')
        self.assertEqual((done.returncode, json.loads(done.stdout or '{}').get('revision')), (0, '1.1'), done.stderr)
        self.assertEqual(self.command('status')['revision'], '1.2')

    def test_two_refreshes_at_one_time_leave_one_file_with_its_receipt(self):
        done = []
        threads = [threading.Thread(target=lambda: done.append(self.project.run('kb/collection_load.py', 'refresh', '--save', '--kb', KB, *self.project.places(), **DRIVER)))
                   for _ in range(3)]
        [thread.start() for thread in threads]
        [thread.join() for thread in threads]
        self.assertEqual([row.returncode for row in done], [0] * 3, [row.stderr for row in done])
        self.assertEqual(self.receipt()['sha256'], hashlib.sha256(self.copy.read_bytes()).hexdigest())
        self.assertNotIn('earlier', self.receipt())

    def test_a_repeated_switch_that_gives_a_right_leaves_the_route(self):
        setting = json.loads(self.project.settings.read_text())
        self.switch('--grant', self.reader)
        self.assertEqual(json.loads(self.project.settings.read_text()), setting)
        self.switch('--route', 'postgresql')
        self.assertEqual(json.loads(self.project.settings.read_text())['collections'][KB]['route'], 'postgresql')

    def test_a_row_rule_keeps_the_data_online(self):
        self.switch('--grant-offline', self.reader)
        before = self.copy.read_bytes()
        self.sql(f'ALTER TABLE {self.schema()}.kb_fact ENABLE ROW LEVEL SECURITY')
        self.sql(f"CREATE POLICY one ON {self.schema()}.kb_fact USING (fact_id='fact-b')")
        fault = self.refresh('--profile', 'readers', code=2)
        self.assertEqual((fault['cause'], 'kb_fact' in fault['error'], self.copy.read_bytes()), ('permission', True, before))

    def test_a_reader_needs_the_right_of_the_owner(self):
        fault = self.refresh('--profile', 'readers', code=2)
        self.assertEqual((fault['cause'], '--grant-offline' in fault['error']), ('permission', True))
        setting = self.project.settings.read_text()
        self.switch('--grant-offline', self.reader)
        self.assertEqual(self.project.settings.read_text(), setting)        # a right changes no route
        self.assertEqual(self.refresh('--profile', 'readers')['revision'], '1.1')
        self.assertEqual(self.command('load', self.give(FACT), '--profile', 'readers', code=2)['cause'], 'permission')
        self.command('load', self.give(dict(facts=[dict(triple=['ex:Pool', 'ex:limit', '60'], object_kind='literal', passage_id='psg-b')])))
        self.sql(f'REVOKE SELECT ON {self.schema()}.kb_change FROM {self.reader}')     # a right of an earlier program: the command reads each record
        reply = self.refresh('--profile', 'readers')
        self.assertEqual((reply['revision'], reply['fetched_rows']), ('1.2', None))
        self.assertEqual(self.switch('--grant-offline', 'es_no_such_role', code=2)['cause'], 'permission')

    def test_a_changed_copy_leaves_a_record_of_its_rows_and_no_second_database(self):
        with closing(sqlite3.connect(self.copy)) as db, db:
            db.execute("UPDATE source_statement SET scope='own note' WHERE statement_id='st-b'")
        reply = self.refresh()
        record = Path(reply['changed_file'])
        header, *rows = map(json.loads, record.read_text().splitlines())
        self.assertEqual((reply['previous'], header['format'], header['file']), (None, 'kb-changed-copy', self.copy.name))
        row = next(row for row in rows if row['table'] == 'source_statement' and row['key'] == {'statement_id': 'st-b'})
        self.assertEqual(row['changed']['scope'], 'own note')
        self.assertNotEqual(row['new']['scope'], 'own note')
        self.assertEqual(self.copy.stat().st_nlink, 1)
        self.assertEqual([path.name for path in record.parent.iterdir() if path.read_bytes()[:16] == b'SQLite format 3\0'], [self.copy.name])
        self.door.shut()
        self.assertEqual(self.read()['copy']['revision'], '1.1')

    def test_an_outage_and_an_earlier_server_leave_the_copy(self):
        self.refresh()
        before = self.copy.read_bytes(), self.receipt()
        self.change('1.0')
        self.assertEqual(self.refresh(code=2)['cause'], 'revision')
        self.door.shut()
        self.assertEqual(self.refresh(code=2)['cause'], 'outage')
        self.assertEqual((self.copy.read_bytes(), self.receipt()), before)


class Outage(OutageCase):
    more = dict(test_first_seconds=0)

    def test_the_reply_names_the_cause_the_copy_and_what_is_absent(self):
        self.assertNotIn('returned', self.read()['copy'])
        self.door.shut()
        self.receipt(refreshed_at='2020-01-01T00:00:00+00:00')
        self.entry(permitted_age_hours=dict(search=10**9, record=2))
        copy = self.read()['copy']
        self.assertEqual({name: copy[name] for name in ('name', 'cause', 'revision', 'use', 'permitted_age_hours', 'age_state', 'last_server_revision', 'pending_writes')},
                         dict(name='offline_copy', cause='outage', revision='1.0', use='record', permitted_age_hours=2, age_state='older',
                              last_server_revision='1.1', pending_writes=[]))
        self.assertLessEqual({'load', 'withdraw', 'correct-literal', 'sources', 'vectors'}, set(copy['absent_operations']))
        self.assertEqual(copy['outage']['failures'], 1)
        copy = self.call('statements', kb=KB)['copy']
        self.assertEqual((copy['use'], copy['age_state'], copy['outage']['failures']), ('search', 'within', 2))
        copy = self.call('answer_goal', kb=KB, triple=['ex:Pool', 'ex:limit', '20'])['copy']
        self.assertEqual((copy['use'], copy['age_state']), ('reasoning', 'older'))
        self.assertEqual(next(row for row in self.project.statistics(**DRIVER)['collections'] if row['alias'] == KB)['copy']['outage']['failures'], 4)
        text = json.dumps([copy, [path.read_text() for path in state_files(self.project)]])
        for value in (self.server.host, str(self.door.port), self.server.database, self.writer, self.server.word):
            self.assertNotIn(value, text)

    def test_other_causes_open_no_copy(self):
        schema = self.schema()
        self.through(user=self.reader)
        self.assertEqual(self.read()['copy']['name'], 'postgresql')
        self.assertEqual([self.call('search_kbs', term=term, sources=[KB], page_size=5)['sources'][0]['copy']['name'] for term in ('zzqqxx', 'pool')], ['postgresql'] * 2)
        self.assertIn('postgresql', self.call('search_kbs', term='pool', mode='semantic', sources=[KB], page_size=5)['sources'][0]['copy']['name'])
        steps = (('permission', lambda: self.sql(f'REVOKE USAGE ON SCHEMA {schema} FROM {self.reader}'), lambda: self.sql(f'GRANT USAGE ON SCHEMA {schema} TO {self.reader}')),
                 ('schema', lambda: self.sql(f'ALTER TABLE {schema}.source_statement RENAME TO away'), lambda: self.sql(f'ALTER TABLE {schema}.away RENAME TO source_statement')),
                 ('authentication', lambda: self.server.admin.execute(f"ALTER ROLE {self.reader} PASSWORD 'other'"),
                  lambda: self.server.admin.execute(f"ALTER ROLE {self.reader} PASSWORD '{self.server.word}'")),
                 ('certificate', lambda: self.through(user=self.reader, sslmode='require'), lambda: self.through(user=self.reader)))
        for cause, change, back in steps:
            with self.subTest(cause):
                change()
                row = self.shown('check')['copy']
                self.assertEqual((row['name'], row['cause']), (None, cause))
                back()
                self.assertEqual(self.shown('check')['copy']['name'], 'postgresql')

    def test_a_refused_identity_gets_no_copy_during_a_later_outage(self):
        self.through(user=self.reader)
        self.read()
        self.sql(f'REVOKE USAGE ON SCHEMA {self.schema()} FROM {self.reader}')
        self.assertIn('gives this identity no collection', self.read())
        self.door.shut()
        self.assertIn('no offline copy answers', self.read())
        self.assertEqual(self.shown('check')['copy']['cause'], 'permission')
        self.door.open()
        self.sql(f'GRANT USAGE ON SCHEMA {self.schema()} TO {self.reader}')
        self.read()
        self.door.shut()
        self.assertEqual(self.read()['copy']['name'], 'offline_copy')

    def as_reader(self):
        """The project reads as a role without the right to write. The profile team stays the owner."""
        profile = lambda role: self.server.profile(self.project.home, role, port=self.door.port, **self.more)
        self.project.profiles(team=profile(self.writer), readers=profile(self.reader))
        self.entry(profile='readers')
        self.read()

    def refused(self):
        self.door.shut()
        self.assertIn('no offline copy answers', self.read())
        self.door.open()

    def test_a_denial_of_a_command_counts_as_a_denial_of_a_read(self):
        schema = self.schema()
        self.as_reader()
        self.switch('--grant-offline', self.reader)
        deny, back = (lambda: self.sql(f'REVOKE USAGE ON SCHEMA {schema} FROM {self.reader}')), (lambda: self.sql(f'GRANT USAGE ON SCHEMA {schema} TO {self.reader}'))
        load = self.give(FACT, 'denied.json')
        for args in (('refresh', '--save'), ('export', '--to', str(self.folder / 'other.sqlite3')), ('load', load)):
            with self.subTest(args[0]):
                self.read()
                deny()
                self.assertEqual(self.command(*args, '--profile', 'readers', code=2)['cause'], 'permission')
                self.refused()
                back()
        self.read()
        word = Path(self.server.profile(self.project.home, self.reader)['password']['file'])
        for name, call in (('status', lambda: self.command('status', '--profile', 'readers', code=2)['cause']),
                           ('accept', lambda: self.project.command('accept', '--kb', KB, *self.project.places(), **DRIVER))):
            with self.subTest(name):
                word.write_text('wrong')
                self.assertIn(call(), ('authentication', 'the server of profile readers refuses the identity'))
                self.refused()
                word.write_text(self.server.word)
                self.read()

    def test_a_denied_search_table_closes_the_copy_and_keeps_the_exact_read(self):
        schema = self.schema()
        self.as_reader()
        self.sql(f'REVOKE SELECT ON {schema}.kb_search_text FROM {self.reader}')
        for _ in range(2):          # the second answer of the server keeps the denial
            self.assertEqual(self.read()['result']['statement_id'], 'st-pool')
            state, = self.call('search_kbs', term='pool', sources=[KB])['sources']
            self.assertEqual((state['outcome'], state['cause']), ('incomplete', 'permission'))
        self.assertEqual(self.command('status', '--profile', 'readers', code=2)['cause'], 'permission')
        self.door.shut()
        reply = self.call('search_kbs', term='pool', sources=[KB])
        self.assertEqual(([row['copy']['cause'] for row in reply['sources']], reply['matches']), (['permission'], []))
        self.assertIn('no offline copy answers', self.read())
        self.door.open()
        self.sql(f'GRANT SELECT ON {schema}.kb_search_text TO {self.reader}')
        self.assertTrue(self.call('search_kbs', term='pool', sources=[KB])['matches'])
        self.door.shut()
        self.assertTrue(self.call('search_kbs', term='pool', sources=[KB])['matches'])

    def test_a_command_that_the_server_accepts_ends_a_denial(self):
        schema = self.schema()
        self.as_reader()
        for name in ('status', 'refresh'):
            with self.subTest(name):
                self.sql(f'REVOKE USAGE ON SCHEMA {schema} FROM {self.reader}')
                self.assertIn('gives this identity no collection', self.read())
                self.command('status', '--profile', 'readers', code=2)       # the login works, and the records stay refused
                self.refused()
                self.sql(f'GRANT USAGE ON SCHEMA {schema} TO {self.reader}')
                self.switch('--grant-offline', self.reader)
                self.command(name, '--profile', 'readers', *(['--save'] if name == 'refresh' else []))
                self.door.shut()
                self.assertEqual(self.read()['copy']['name'], 'offline_copy')
                self.door.open()

    def test_a_refused_write_of_a_reader_keeps_the_copy(self):
        self.as_reader()
        self.assertEqual(self.command('load', self.give(FACT), '--profile', 'readers', code=2)['cause'], 'permission')
        self.assertEqual(self.refresh('--profile', 'readers', code=2)['cause'], 'permission')
        self.door.shut()
        self.assertEqual(self.read()['copy']['name'], 'offline_copy')

    def test_a_refused_list_of_collections_is_a_denial(self):
        word = Path(self.server.profile(self.project.home, self.writer)['password']['file'])
        settings = json.loads(self.project.settings.read_text())
        self.project.settings.write_text(json.dumps(dict(settings, all_from=['team'])))
        self.read()
        word.write_text('wrong')
        self.call('statement_source', kb='unknown', id='st-pool')           # the list only: no call opens the collection
        word.write_text(self.server.word)
        self.refused()

    CALLS = dict(search_kbs=dict(term='pool', sources=[KB], page_size=5), statements=dict(kb=KB), facts=dict(kb=KB, term='pool'),
                 statement_source=dict(kb=KB, id='st-pool'), list_kbs={})
    MARKS = dict(search_kbs=(b'kb_word', b'ANY(', b'pg_attribute', b'SET LOCAL statement_timeout'), statements=(b'statement_text', b'search_path TO'),
                 facts=(b'kb_fact',), statement_source=(b'statement_text', b'kb_collection'), list_kbs=(b'pg_attribute', b'REPEATABLE'))

    @staticmethod
    def plain(reply):
        """The records of a reply without the copy and its marks."""
        drop = {'copy', 'revision', 'snapshot', 'cache_identity', 'absent_fields'}
        clean = lambda value: {key: clean(item) for key, item in value.items() if key not in drop} if isinstance(value, dict) else [
            clean(item) for item in value] if isinstance(value, list) else value
        return clean(reply)

    def copy_of(self, reply):
        return (next(row for row in reply if row['kb'] == KB) if isinstance(reply, list) else reply['sources'][0] if 'sources' in reply else reply)['copy']

    def test_a_line_that_ends_during_a_call_gives_the_reply_of_one_copy(self):
        online = {name: self.call(name, **args) for name, args in self.CALLS.items()}
        self.door.shut()
        offline = {name: self.call(name, **args) for name, args in self.CALLS.items()}
        self.door.open()
        for name, marks in self.MARKS.items():
            for mark in marks:
                for times, wanted, copy in ((1, online, 'postgresql'), (2, online, 'postgresql'), (float('inf'), offline, 'offline_copy')):
                    if times == 2 and mark not in (b'kb_collection', b'pg_attribute', b'search_path TO', b'REPEATABLE'):
                        wanted, copy = offline, 'offline_copy'      # two lost lines after the opening are an outage
                    with self.subTest(tool=name, mark=mark, times=times):
                        self.door.lose(mark, 'before', times)
                        found = self.call(name, **self.CALLS[name])
                        self.door.lose(None)
                        self.assertNotIsInstance(found, str, found)
                        self.assertEqual(self.copy_of(found)['name'], copy)
                        self.assertEqual(self.plain(found), self.plain(wanted[name]))
                        self.call('statement_source', kb=KB, id='st-pool')      # the return

    def test_a_lost_line_in_a_recall_and_in_the_statistics(self):
        self.refresh()
        for times, copy in ((1, 'postgresql'), (float('inf'), 'offline_copy')):
            self.door.lose(b'kb_word', 'before', times)
            state = next(row for row in self.project.recall('the pool limits the open connections', '--source', 'knowledge', **DRIVER)['sources'] if row['source'] == 'knowledge')
            self.assertEqual(next(row for row in state['copies'] if row['kb'] == KB)['name'], copy)
            self.door.lose(b'count(*)', 'before', times)
            stats = self.project.statistics(**DRIVER)
            row = next(row for row in stats['collections'] if row['alias'] == KB)
            counted = stats['stores'][row['store']]['metrics']['facts']['value']
            self.assertEqual((row['copy']['name'], counted), (copy, self.count('kb_fact')))
            self.door.lose(None)

    def test_without_a_copy_the_present_result_stands_and_other_work_goes_on(self):
        self.project.storage(collections={KB: dict(route='postgresql', profile='team')})
        self.door.lose(b'kb_word', 'before')
        found = self.call('search_kbs', term='fuse', page_size=5)
        states = {row['kb']: row for row in found['sources']}
        self.assertEqual((states[KB]['outcome'], states[KB]['cause'], states[KB]['match_count']), ('incomplete', 'outage', 0))
        self.door.lose(None)
        self.door.shut()
        copy = self.shown('check')['copy']
        self.assertEqual((copy['name'], copy['cause'], copy['last_server_revision'], copy['pending_writes']), (None, 'outage', '1.1', []))

    def test_a_page_of_the_server_does_not_continue_in_the_copy(self):
        search = dict(term='a', sources=[KB], page_size=2)
        first = self.call('search_kbs', **search)
        self.door.lose(b'kb_word', 'before')
        self.assertIn('snapshot mismatch', self.call('search_kbs', **search, offset=2, snapshot=first['page']['snapshot']))

    def test_a_silent_address_costs_one_wait(self):
        self.door.shut()
        self.more = dict(connect_seconds=fixture.SILENCE, test_first_seconds=86400, test_most_seconds=86400)
        with closing(socket.create_server(('127.0.0.1', self.door.port))) as silent:
            self.through()
            with self.project.session(**DRIVER) as call:
                for _ in range(4):
                    self.assertEqual(call('statement_source', kb=KB, id='st-pool')['copy']['name'], 'offline_copy')
            self.assertEqual(fixture.waiting_lines(silent), 1)

    def test_a_short_break_is_no_outage(self):
        self.door.shut()
        pauses = []

        def pause(seconds):
            pauses.append(seconds)
            if len(pauses) == 2:        # the first and the second test found a shut door
                self.door.open()
        profile = {**collection_store.PROFILE_DEFAULTS, **self.server.profile(self.project.home, self.writer, port=self.door.port), 'name': 'team'}
        import postgres_store
        with patch.object(postgres_store.time, 'sleep', pause), closing(collection_store.connect_collection(profile, KB)) as server:
            self.assertEqual((server.revision, len(pauses)), ('1.1', 2))


class Return(OutageCase):
    more = dict(test_first_seconds=0)

    def test_the_first_reply_names_the_return(self):
        with self.project.session(**DRIVER) as call:
            read = lambda: call('statement_source', kb=KB, id='st-pool')['copy']
            self.assertNotIn('returned', read())
            self.door.shut()
            since = read()['outage']['since']
            self.door.open()
            copy = read()
            self.assertEqual((copy['name'], copy['returned']['outage_since'], copy['returned']['settlement'], copy['returned']['pending_writes']),
                             ('postgresql', since, 'complete', []))
            self.assertNotIn('returned', read())
        state = self.shown()['state']
        self.assertEqual((state['outage'], state['last_outage']['since'], state['settlement']), (None, since, 'complete'))

    def test_each_process_that_read_the_copy_gets_the_return(self):
        with self.project.session(**DRIVER) as one, self.project.session(**DRIVER) as two:
            self.door.shut()
            for call in (one, two):
                self.assertEqual(call('statement_source', kb=KB, id='st-pool')['copy']['name'], 'offline_copy')
            self.door.open()
            for call in (one, two):
                self.assertIn('returned', call('statement_source', kb=KB, id='st-pool')['copy'])

    def test_a_check_tests_at_once(self):
        self.through(test_first_seconds=60)
        self.door.shut()
        self.read()
        self.door.open()
        self.assertEqual(self.read()['copy']['name'], 'offline_copy')
        self.assertIn('returned', self.shown('check')['copy'])
        self.assertEqual(self.read()['copy']['name'], 'postgresql')

    def test_an_earlier_revision_needs_an_acceptance(self):
        self.read()
        self.door.shut()
        self.read()
        self.change('1.0')
        self.door.open()
        copy = self.read()['copy']
        self.assertEqual((copy['name'], copy['cause'], copy['last_server_revision']), ('offline_copy', 'revision', '1.1'))
        accept = lambda *more: self.project.command('accept', '--kb', KB, *self.project.places(), *more, **DRIVER)
        self.assertEqual(accept(), dict(kb=KB, saved=False, before=dict(revision='1.1'), after=dict(revision='1.0')))
        self.assertEqual(self.read()['copy']['name'], 'offline_copy')
        self.assertTrue(accept('--save')['saved'])
        copy = self.read()['copy']
        self.assertEqual((copy['name'], copy['revision'], 'returned' in copy), ('postgresql', '1.0', True))

    def test_a_server_earlier_than_the_copy_without_a_state(self):
        self.refresh()
        self.change('1.0')
        accept = lambda *more: self.project.command('accept', '--kb', KB, *self.project.places(), *more, **DRIVER)
        for step in ('no state', 'an earlier read of this identity', 'an outage'):
            with self.subTest(step):
                [path.unlink() for path in state_files(self.project)]
                if step == 'an earlier read of this identity':
                    receipt = self.receipt(revision='1.0')
                    self.read()
                    self.receipt(revision=receipt['revision'])
                if step == 'an outage':
                    self.door.shut()
                    self.assertEqual(self.read()['copy']['cause'], 'outage')
                    self.door.open()
                copy = self.read()['copy']
                self.assertEqual((copy['name'], copy['cause'], copy['revision'], 'earlier than the revision 1.1 of the offline copy' in copy['reason']),
                                 ('offline_copy', 'revision', '1.1', True))
        self.assertTrue(accept('--save')['saved'])
        for _ in range(2):
            copy = self.read()['copy']
            self.assertEqual((copy['name'], copy['revision']), ('postgresql', '1.0'))

    def test_an_invalid_later_copy_stops_no_answer_of_the_server(self):
        self.receipt(revision='1.9', sha256='0' * 64)
        [path.unlink() for path in state_files(self.project)]
        self.assertEqual(self.read()['copy']['name'], 'postgresql')

    def test_another_database_under_the_same_name(self):
        self.read()
        name = self.server.database
        self.server.db.close()
        self.server.admin.execute(f'SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname=\'{name}\'')
        self.server.admin.execute(f'ALTER DATABASE {name} RENAME TO {name}_old')
        self.addCleanup(self.server_drop, f'{name}_old')
        self.server.admin.execute(f'CREATE DATABASE {name} TEMPLATE {name}_old')
        self.server.admin.execute(f'GRANT CREATE ON DATABASE {name} TO {self.writer}')
        copy = self.read()['copy']
        self.assertEqual((copy['name'], copy['cause']), ('offline_copy', 'identity'))
        self.assertEqual(self.refresh(code=2)['cause'], 'identity')
        # Without an offline copy the server answers, and the reply names the difference.
        self.project.storage(collections={KB: dict(route='postgresql', profile='team')})
        copy = self.read()['copy']
        self.assertEqual((copy['name'], copy['returned']['difference']['cause']), ('postgresql', 'identity'))

    def server_drop(self, name):
        import psycopg
        with psycopg.connect(host=self.server.host, port=self.server.port, user='postgres', dbname='postgres', sslmode='disable', autocommit=True,
                             password=Path(fixture.SECRET).read_text().strip()) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS {name} WITH (FORCE)')

    def test_a_denial_and_an_absent_table_at_the_return(self):
        self.through(user=self.reader)
        self.read()
        self.door.shut()
        self.read()
        self.sql(f'REVOKE USAGE ON SCHEMA {self.schema()} FROM {self.reader}')
        self.door.open()
        self.assertEqual((self.shown('check')['copy']['name'], self.shown('check')['copy']['cause']), (None, 'permission'))
        self.sql(f'GRANT USAGE ON SCHEMA {self.schema()} TO {self.reader}')
        self.sql(f'ALTER TABLE {self.schema()}.kb_fact RENAME TO away')
        self.assertEqual(self.shown('check')['copy']['cause'], 'schema')

    def test_an_unknown_identity_stops_nothing(self):
        self.through(user=self.reader)
        self.sql('REVOKE EXECUTE ON FUNCTION pg_control_system() FROM PUBLIC')
        self.door.shut()
        self.read()
        self.door.open()
        self.assertIn('identity', self.read()['copy']['returned']['not_verified'])

    def test_a_file_of_the_project_stays_local(self):
        fixture.knowledge_base(self.project.root / 'bench.sqlite3', 'electrical', fixture.ELECTRICAL)
        self.door.shut()
        accepted = self.door.accepted
        copy = self.call('statement_source', kb='bench', id='st-fuse')
        self.assertEqual((copy['copy']['name'], self.door.accepted), ('complete_file', accepted))
        self.assertNotIn('outage', copy['copy'])


class OpenWrites(OutageCase):
    COMMIT = dict(mark=b'COMMIT', after=b'kb_operation(operation_id')

    def lost(self, when='after', times=1, **more):
        self.door.lose(**{**self.COMMIT, **more}, when=when, times=times)

    def pending(self):
        return self.shown()['state']['pending_writes']

    def silent(self):
        """The next commit reaches the server, its answer is lost, and the address stays shut."""
        accepted, serve = self.door, self.door.forward

        def forward(source, sink):
            serve(source, sink)
            if self.door.times == 0:
                accepted.listener.close()
        self.door.forward = forward
        self.lost()

    def reopen(self):
        del self.door.forward
        self.door.shut()
        self.door.open()

    def commands(self):
        fact = self.sql(f"SELECT fact_id FROM {self.schema()}.kb_fact WHERE subject='ex:Pool' AND object='20'")[0][0]
        literal = dict(fact_id=fact, passage_id='psg-pool', before='20', after='21', reason='misread digit', source_evidence='page 2')
        return (('load', self.give(loading.LATER, 'later.json')), ('withdraw', self.give(FORM, 'form.json')), ('correct-literal', self.give(literal, 'literal.json')))

    def test_a_lost_answer_ends_with_the_receipt(self):
        for name, path in self.commands():
            with self.subTest(name):
                self.lost()
                reply = self.command(name, path)
                self.assertEqual((reply['settled'], reply['copy']), ('committed', 'postgresql'))
                self.assertEqual(reply['revision'], self.command('status')['revision'])
                self.assertTrue(reply['changes'])
                self.assertEqual(self.pending(), [])

    def test_an_open_write_is_repeated_without_a_second_effect(self):
        for name, path in self.commands():
            with self.subTest(name):
                before = self.command('status')['revision']
                self.silent()
                fault = self.command(name, path, code=2)
                self.assertEqual((fault['cause'], fault['state']), ('outage', 'open'))
                row, = self.pending()
                self.assertEqual((row['operation_id'], row['command']), (fault['operation_id'], name))
                self.door.shut()
                self.assertEqual(self.read()['copy']['pending_writes'], [row])
                self.assertEqual(self.command('settle', code=1)['open'], 1)
                self.reopen()
                self.through(test_first_seconds=0)
                copy = self.read()['copy']
                self.assertEqual((copy['returned']['settlement'], copy['returned']['pending_writes']), ('open', [row]))
                changes = self.count('kb_change')
                reply = self.command(name, path)
                self.assertEqual((reply['operation_id'], reply['settled']), (fault['operation_id'], 'committed'))
                self.assertEqual((self.count('kb_change'), self.pending()), (changes, []))
                self.assertNotEqual(self.command('status')['revision'], before)
                self.through()

    def test_settle_gives_each_state(self):
        name, path = self.commands()[0]
        self.silent()
        ident = self.command(name, path, code=2)['operation_id']
        self.reopen()
        reply = self.command('settle')
        self.assertEqual((reply['open'], [(row['operation_id'], row['state'], row['command']) for row in reply['operations']]), (0, [(ident, 'committed', name)]))
        self.assertGreater(reply['operations'][0]['changes']['kb_fact']['INSERT'], 0)
        self.assertEqual(self.command('settle'), dict(kb=KB, collection=KB, operations=[], open=0))
        self.assertEqual(self.command('settle', '--operation-id', ident)['operations'][0]['state'], 'committed')
        self.assertEqual(self.command('settle', '--operation-id', 'never')['operations'][0]['state'], 'not_committed')
        # The line ends before the commit: the server holds nothing.
        self.lost('before')
        fault = self.command('withdraw', self.commands()[1][1], code=2)
        self.assertEqual(fault['state'], 'open')
        self.assertEqual([row['state'] for row in self.command('settle')['operations']], ['not_committed'])
        self.assertEqual(self.pending(), [])
        self.assertEqual(self.command('withdraw', self.commands()[1][1])['removed']['kb_meaning_form'], 1)

    def test_a_command_without_a_server_writes_nothing(self):
        self.door.shut()
        fault = self.command('load', self.give(loading.LATER), code=2)
        self.assertEqual((fault['cause'], fault['state'], self.pending()), ('outage', 'not_started', []))
        self.assertIn('wrote nothing', fault['error'])

    def test_an_id_belongs_to_one_input(self):
        one = self.command('load', self.give(FACT), '--operation-id', 'own')
        self.assertEqual(one['operation_id'], 'own')
        self.command('load', self.give(loading.LATER, 'a.json'), '--operation-id', 'mine', code=1)
        before = self.command('status')['revision']
        for name, path in (('load', self.give(FACT, 'b.json')), ('withdraw', self.give(FORM))):
            fault = self.command(name, path, '--operation-id', 'mine', code=2)
            self.assertEqual((fault['cause'], fault['operation_id']), ('operation', 'mine'))
        self.assertEqual(self.command('status')['revision'], before)
        self.command('load', self.give(FACT), '--operation-id', '\n', code=2)

    def test_two_processes_with_one_id_write_once(self):
        path = self.give(loading.LATER)
        replies = []
        run = lambda: replies.append(self.project.run('kb/collection_load.py', 'load', '--kb', KB, *self.project.places(), path, '--operation-id', 'both', **DRIVER))
        threads = [threading.Thread(target=run) for _ in range(3)]
        [thread.start() for thread in threads]
        [thread.join() for thread in threads]
        self.assertEqual([done.returncode in (0, 1) for done in replies], [True] * 3, [done.stderr for done in replies])
        self.assertEqual(sum('settled' in json.loads(done.stdout) for done in replies), 2)
        self.assertEqual(self.count('kb_operation', "operation_id='both'"), 1)

    def test_another_project_another_server_and_a_later_writer(self):
        name, path = self.commands()[0]
        self.lost('before')
        ident = self.command(name, path, code=2)['operation_id']
        other = fixture.Project(self.folder / 'other')
        other.collection, other.home = KB, other.home
        self.team(other, port=self.door.port)
        (other.home / 'state').symlink_to(self.project.home / 'state')
        self.assertEqual(self.command('settle', project=other)['operations'], [])       # the record belongs to the first project
        file = storage_state.write_file
        with patch.dict(os.environ, XDG_STATE_HOME=str(self.project.home / 'state')):
            place = file(self.project.root, ident)
        row = json.loads(place.read_text())
        for change, cause in ((dict(identity='0' * 64), 'identity'), (dict(generation=0), 'writer')):
            with self.subTest(cause):
                place.write_text(json.dumps({**row, **change}))
                fault = self.command(name, path, code=2)
                self.assertEqual((fault['cause'], fault['state'], fault['operation_id']), (cause, 'open', ident))
                self.assertTrue(place.exists())
        self.assertEqual(self.command(name, path, '--operation-id', 'new-1', code=1)['operation_id'], 'new-1')
        place.write_text('{')
        reply = self.command('settle', code=1)
        self.assertEqual((reply['open'], reply['operations'][0]['state'], place.exists()), (1, 'open', True))

    def test_an_unreadable_record_ends_with_the_id_of_the_write(self):
        name, path = self.commands()[0]
        for number, ident in enumerate(('own-78', 'Eigen Ä 78')):
            for when, state, left in (('after', 'committed', 0), ('before', 'open', 1)):
                with self.subTest(ident, when=when):
                    given = f'{ident} {when}' if number else f'{ident}-{when}'
                    data = dict(entities=[dict(entity_id=f'ex:U{number}{when}', kind='class')])
                    path = self.give(data, f'u{number}{when}.json')
                    self.silent() if when == 'after' else self.lost('before')
                    self.assertEqual(self.command(name, path, '--operation-id', given, code=2)['state'], 'open')
                    self.reopen() if when == 'after' else self.door.lose(None)
                    place, = (file for file in state_files(self.project) if file.parent.parent.name == 'writes')
                    place.write_text('{')
                    self.assertIn('--operation-id', self.command('settle', code=1)['operations'][0]['reason'])
                    row, = self.command('settle', '--operation-id', given, code=left)['operations']
                    self.assertEqual((row['operation_id'], row['state'], len(self.pending())), (given, state, left))
                    if left:
                        self.assertIn('repeat the command', row['reason'])
                        self.command(name, path, '--operation-id', given)
                        self.assertEqual(self.pending(), [])

    def test_sources_that_stopped_between_two_transactions(self):
        args = ['sources', *loading.DirectWrites.out_folder(self), '--domain', 'd', '--domain-label', 'Reliability']
        self.lost()
        fault = self.command(*args, code=2)
        self.assertEqual(fault['state'], 'open')
        reply = self.command('settle', code=1)
        self.assertEqual((reply['open'], reply['operations'][0]['state'], len(self.pending())), (1, 'partial', 1))
        self.assertEqual(self.command(*args)['operation_id'], fault['operation_id'])
        self.assertEqual(self.command('settle', '--operation-id', fault['operation_id'])['operations'][0]['state'], 'committed')
        self.assertEqual(self.pending(), [])
        self.assertEqual(self.sql(f"SELECT locator FROM {self.schema()}.src_source_passage WHERE passage_id='psg:S-1:0001'"), [('#/texts/0 p.6',)])

    def test_the_loop_repeats_a_batch_without_a_second_effect(self):
        import test_ingest_loop as inputs
        work = self.folder / 'work'
        for name in ('pages', 'records'):
            (work / name).mkdir(parents=True)
        listing = work / 'sources.jsonl'
        listing.write_text(json.dumps(dict(id='S0', path='s.pdf', title='Title', publisher='Issuer', edition='1', url='https://example.org/', language='en',
                                           sha256=inputs.SHA)) + '\n')
        (work / 'pages/S0.jsonl').write_text(json.dumps(inputs.page('S0')) + '\n')
        data = inputs.records('S0', entity='ex:Gear0', label='gear 0', facts=[('ex:Gear0', 'rdfs:subClassOf', 'ex:Retry')])
        for row in data['meanings']:
            row['domain_id'] = 'd'
        (work / 'records/S0.records.json').write_text(json.dumps(data))
        (work / 'records/S0.done').touch()
        run = lambda: self.project.run('kb/ingest_loop.py', '--kb', KB, *self.project.places(), '--work', str(work), '--source-list', str(listing),
                                       '--error-log', str(work / 'errors.jsonl'), '--once', **DRIVER)
        self.door.lose(b'COMMIT', 'after', 1, after=b'UPDATE kb_state SET revision')
        first = run()
        self.assertEqual(self.door.times, 0, (first.stdout, first.stderr))
        self.assertNotIn('Traceback', first.stderr)
        self.assertFalse((work / 'errors.jsonl').exists())      # a lost line is no fault of a source
        self.door.lose(None)
        second = run()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(self.count('kb_fact', "subject='ex:Gear0' AND object='ex:Retry'"), 1)
        self.assertEqual(self.count('kb_change', "table_name='kb_entity' AND record_key::text LIKE '%ex:Gear0%'"), 1)

    def test_a_collection_of_an_earlier_version_gets_the_table(self):
        self.sql(f'DROP TABLE {self.schema()}.kb_operation')
        self.assertEqual(self.command('settle', '--operation-id', 'x')['operations'][0]['state'], 'not_committed')
        self.assertEqual(self.command('load', self.give(loading.LATER), code=1)['revision'], '1.2')
        self.assertEqual(self.count('kb_operation'), 1)

    def test_a_refused_state_folder_names_the_id(self):
        state = self.project.home / 'state'
        for path in sorted(state.rglob('*'), reverse=True):
            path.unlink() if path.is_file() else path.rmdir()
        state.rmdir()
        state.write_text('a file')
        self.lost('before')
        fault = self.command('load', self.give(loading.LATER), code=2)
        self.assertEqual((fault['state'], '--operation-id' in fault['error']), ('open', True))
        self.assertEqual(self.command('load', self.give(loading.LATER), '--operation-id', fault['operation_id'], code=1)['operation_id'], fault['operation_id'])


if __name__ == '__main__':
    unittest.main()
