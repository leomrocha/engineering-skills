"""The writer of a database file: each decision of file_place, the refusal of each write command and the line of each reader.

No server and no private record: invented knowledge bases in disposable folders."""
import argparse
from contextlib import closing, redirect_stderr
import io
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import threading
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import postgres_fixture as fixture  # noqa: E402
from test_collection_load import FACT, FileCase, KB  # noqa: E402

import collection_store as store  # noqa: E402
import one_database  # noqa: E402
import ontology  # noqa: E402
import project_catalog  # noqa: E402
import resource_mcp  # noqa: E402
import resources  # noqa: E402

ROOT = fixture.ROOT
SERVER = dict(route='postgresql', profile='team')
COPY = 'postgresql-or-offline-copy'
MEDIA = dict(provider='other', record_id='scan-1', revision='1', canonical_uri='https://example.org/scan-1', media_uri='https://example.org/scan-1.png',
             source_page_uri='https://example.org/scan-1', media_type='image', mime_type='image/png', title='Invented scan', language='en',
             creator='Invented', license_name='CC BY 4.0', license_uri='https://creativecommons.org/licenses/by/4.0/', attribution='Invented',
             observed_at='2026-01-02T03:04:05Z', source_statement_id='st-retry', passage_id='psg-retry', locator=dict(page_number=2), metadata={}, segments=[])
KEYS = {'read', 'role', 'not_read', 'collection', 'profile', 'reason', 'command'}


class PlaceCase(FileCase):
    def setUp(self):
        super().setUp()
        self.root = self.project.root
        (self.root / '.engineering-skills' / 'data.json').write_text(json.dumps(dict(data_root=str(self.project.data))))

    def route(self, alias=KB, **entry):
        self.project.storage(collections={alias: entry})

    def place(self, path=None):
        return store.file_place(path or self.file, self.root)

    def refused(self, path=None, text=''):
        with self.assertRaisesRegex(store.StoreFault, text) as found:
            store.require_writer(path or self.file, self.root)
        self.assertEqual(found.exception.cause, 'writer')
        self.assertIn('The command wrote nothing', str(found.exception))
        return str(found.exception)

    def content(self, *paths):
        return {str(path): path.read_bytes() for path in paths or [self.file]}


class Decision(PlaceCase):
    """One writer for each state of the settings and of the marker."""

    def test_a_project_without_a_setting_and_without_a_marker_writes(self):
        place = self.place()
        self.assertEqual((place.writer, place.reason, place.cause), (None, None, None))
        store.require_writer(self.file, self.root)
        self.assertIsNone(store.unread_store(self.file, self.root))

    def test_a_setting_with_the_file_as_the_writer_writes(self):
        self.route(route='sqlite', file=str(self.file))
        place = self.place()
        self.assertEqual((place.writer, place.role, place.writer_file, place.collection), ('sqlite', 'writer', self.file, KB))
        store.require_writer(self.file, self.root)
        self.assertIsNone(store.unread_store(self.file, self.root))

    def test_a_server_route_without_a_marker_refuses(self):
        for entry in (SERVER, dict(SERVER, route=COPY, offline_copy=str(self.folder / 'copy.sqlite3'))):
            with self.subTest(entry['route']):
                self.route(**entry)
                text = self.refused(text='PostgreSQL is the writer of the collection')
                self.assertIn(f'--kb {KB}', text)
                self.assertEqual((self.place().writer, self.place().role, self.place().profile), ('postgresql', 'earlier file', 'team'))

    def test_the_route_parallel_refuses_and_names_the_commands_for_both_stores(self):
        self.route(route='parallel', profile='team')
        text = self.refused(text='has the route parallel')
        self.assertIn('kb/collection_load.py', text)
        self.assertIn('kb/ingest_loop.py', text)

    def test_the_file_of_the_setting_is_the_one_writer(self):
        other = self.folder / 'present.sqlite3'
        shutil.copyfile(self.file, other)
        self.route(route='sqlite', file=str(other))
        self.assertIn(str(other), self.refused(text='as the one database file'))
        self.assertEqual(self.place().writer_file, other)
        store.require_writer(other, self.root)
        self.assertEqual(store.unread_store(self.file, self.root)['not_read'], str(other))
        # The marker of the earlier file names the server of before the way back: the present setting decides.
        self.marker()
        self.refused(text='as the one database file')

    def test_a_marker_refuses_without_a_setting(self):
        self.marker()
        self.refused(text='PostgreSQL is the writer')
        self.marker(state='switching')
        self.refused(text='did not end')
        self.marker(writer='sqlite')
        store.require_writer(self.file, self.root)
        self.assertEqual((self.place().writer, self.place().role), ('sqlite', 'writer'))

    def test_a_damaged_marker_a_damaged_setting_and_a_fault_of_one_alias(self):
        path = self.marker()
        path.write_text('{')
        self.refused(text='unreadable')
        self.assertEqual(self.place().writer, 'unknown')
        path.unlink()
        self.project.settings.write_text('{')
        self.refused(text='unknown')
        self.assertIsNotNone(store.unread_store(self.file, self.root)['reason'])
        self.route(route='postgresql')              # no profile
        self.refused(text='unknown')

    def test_a_damaged_setting_stops_no_file_of_another_folder(self):
        other = fixture.knowledge_base(self.folder / 'elsewhere/invented.sqlite3', 'other', fixture.ELECTRICAL)
        self.project.settings.write_text('{')
        store.require_writer(other, self.root)

    def test_an_independent_collection_writes(self):
        other = fixture.knowledge_base(self.project.data / 'kb/electrical-engineering/ontology.sqlite3', 'electrical', fixture.ELECTRICAL)
        self.route(**SERVER)
        self.refused()
        store.require_writer(other, self.root)
        self.assertIsNone(store.unread_store(other, self.root))

    def test_a_default_route_covers_a_collection_without_an_entry(self):
        self.project.storage(default=SERVER)
        self.refused(text='PostgreSQL is the writer')

    def test_a_sample_belongs_to_no_collection(self):
        fixture.knowledge_base(self.project.sample, 'sample', fixture.SOFTWARE[:1])
        self.route(**SERVER)
        store.require_writer(self.project.sample, self.root)
        self.assertIsNone(store.unread_store(self.project.sample, self.root))

    def test_a_damaged_catalogue_stops_only_an_unplaced_server_collection(self):
        (self.root / '.engineering-skills' / 'data.json').write_text('{')
        store.require_writer(self.folder / 'free.sqlite3', self.root)
        self.route('own', **SERVER)
        self.refused(self.folder / 'free.sqlite3', 'unknown')


class Match(PlaceCase):
    """Each way in which a file belongs to a collection."""

    def test_a_relative_path_and_a_symbolic_link(self):
        self.route(**SERVER)
        link = self.folder / 'link.sqlite3'
        link.symlink_to(self.file)
        self.refused(link)
        self.refused(os.path.relpath(self.file))
        self.project.settings.unlink()
        self.marker()
        self.refused(link, 'earlier copy')

    def test_a_canonical_place_in_a_second_checkout(self):
        second = self.folder / 'second'
        (second / '.git').mkdir(parents=True)
        path = fixture.knowledge_base(second / self.file.relative_to(self.project.data), 'software', fixture.SOFTWARE)
        self.route(**SERVER)
        self.refused(path)

    def test_the_offline_copy_and_a_receipt_beside_a_moved_copy(self):
        copy, moved = self.folder / 'copies/software.sqlite3', self.folder / 'moved/copy.sqlite3'
        for path in (copy, moved):
            path.parent.mkdir()
            shutil.copyfile(self.file, path)
        fixture.offline_receipt(moved, KB)
        self.route(**dict(SERVER, route=COPY, offline_copy=str(copy)))
        self.refused(copy)
        self.assertEqual(self.place(copy).role, 'offline copy')
        self.refused(moved)

    def test_a_catalogue_of_the_project(self):
        path = fixture.knowledge_base(self.root / 'own.sqlite3', 'own', fixture.ELECTRICAL)
        (self.root / 'own-catalogue.json').write_text(json.dumps(dict(own=path.name)))
        (self.root / '.engineering-skills' / 'data.json').write_text(json.dumps(dict(catalog='own-catalogue.json')))
        self.route('own', **SERVER)
        self.refused(path, 'PostgreSQL is the writer of the collection own ')

    def test_the_project_above_the_file_decides_for_a_command_of_another_folder(self):
        path = self.root / 'inside.sqlite3'
        shutil.copyfile(self.file, path)
        self.route(route='sqlite', file=str(self.folder / 'present.sqlite3'))
        fixture.offline_receipt(path, KB)
        elsewhere = self.folder / 'elsewhere'
        elsewhere.mkdir()
        with self.assertRaises(store.StoreFault):
            store.require_writer(path, elsewhere)
        store.require_writer(self.file, elsewhere)


    def test_the_letter_case_of_a_path_follows_the_file_system(self):
        self.route(**SERVER)
        other = Path(str(self.file).replace('kb/software-engineering/ontology', 'KB/Software-Engineering/ONTOLOGY'))
        one_file = other.exists()               # False on a file system with a difference between the letter cases
        second = self.folder / 'second'
        (second / '.git').mkdir(parents=True)
        clone = fixture.knowledge_base(second / self.file.relative_to(self.project.data), 'software', fixture.SOFTWARE)
        clone = clone.with_name('ONTOLOGY.sqlite3')
        for state in ('present', 'absent'):
            for path in (other, clone):
                with self.subTest(state=state, path=path.name):
                    if one_file:
                        self.refused(path, 'PostgreSQL is the writer')
                    else:
                        store.require_writer(path, self.root)
            self.file.unlink(missing_ok=True)
            clone.with_name(self.file.name).unlink(missing_ok=True)
        store.require_writer(self.file.with_name('Other.sqlite3'), self.root)

    def test_the_letter_case_of_a_discovered_file(self):
        path = self.root / 'notes/own.sqlite3'
        path.parent.mkdir()
        shutil.copyfile(self.file, path)
        self.route(project_catalog.source_name(self.root, path), **SERVER)
        self.refused(path, 'PostgreSQL is the writer')
        other = self.root / 'Notes/OWN.sqlite3'
        if other.exists():
            self.refused(other, 'PostgreSQL is the writer')


class Creation(PlaceCase):
    def test_a_new_file_of_a_server_collection_is_refused_with_the_command_for_a_copy(self):
        self.file.unlink()
        self.route(**SERVER)
        self.assertIn(f'export --kb {KB} --to FILE', self.refused())
        done = self.project.run('kb/ontology.py', '--db', str(self.file), 'init')
        self.assertEqual(done.returncode, 2)
        self.assertIn('PostgreSQL is the writer', done.stderr)
        self.assertFalse(self.file.exists())
        self.route(**dict(SERVER, route=COPY, offline_copy=str(self.folder / 'copy.sqlite3')))
        self.assertIn(f'refresh --kb {KB} --save', self.refused())

    def test_a_second_file_in_the_folder_of_the_collection(self):
        self.route(**SERVER)
        (self.file.parent / 'kb.json').write_text('{}')
        self.refused(self.file.with_name('second.sqlite3'))
        store.require_writer(self.folder / 'free.sqlite3', self.root)

    def test_a_new_file_of_a_free_collection(self):
        with closing(ontology.open_db(self.folder / 'free.sqlite3', 'init')) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM kb_fact').fetchone(), (0,))


class Commands(PlaceCase):
    """The programs themselves, in the project of the settings."""

    def writers(self):
        batch = self.folder / 'merges.json'
        batch.write_text('[]')
        plan = str(batch)
        file = str(self.file)
        return [('kb/row_write.py', '--db', file, 'add-time-columns'), ('kb/ontology.py', '--db', file, 'load', self.give(FACT)),
                ('kb/media_reference.py', '--db', file, 'add'), ('kb/catalog.py', '--db', file, 'reindex'),
                ('kb/catalog.py', '--db', file, 'restore', plan), ('kb/knowledge.py', '--db', file, 'build', '--seed', plan),
                ('kb/index_structures.py', file, '--apply'), ('kb/merge_entities.py', file, plan), ('kb/rdfimport.py', 'remove-added', '--db', file, 'r'),
                ('kb/discovery.py', 'remove-source', '--db', file, '--source-id', 's', '--edition-id', 'e', '--confirm', 'x')]

    def test_each_writer_refuses_and_leaves_every_file_as_it_is(self):
        self.route(**SERVER)
        before, names = self.content(), sorted(path.name for path in self.file.parent.iterdir())
        for script, *args in self.writers():
            with self.subTest(script=script, args=args):
                done = self.project.run(script, *args)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn('PostgreSQL is the writer', done.stderr + done.stdout)
                self.assertNotIn('Traceback', done.stderr)
        self.assertEqual(self.content(), before)
        self.assertEqual(sorted(path.name for path in self.file.parent.iterdir()), names)       # no lock file and no report

    def readers(self):
        file = str(self.file)
        return [('kb/ontology.py', '--db', file, 'counts'), ('kb/knowledge.py', '--db', file, 'navigate', 'st-retry'), ('kb/index_structures.py', file),
                ('kb/export_entities.py', '--db', file, '--out', str(self.folder / 'entities.jsonl'))]

    def test_each_reader_answers_and_names_the_unread_store(self):
        plain = [self.project.run(script, *args) for script, *args in self.readers()]
        self.route(**SERVER)
        for (script, *args), old in zip(self.readers(), plain):
            with self.subTest(script=script):
                new = self.project.run(script, *args)
                self.assertEqual((new.returncode, new.stdout), (old.returncode, old.stdout), new.stderr)
                line, *rest = new.stderr.splitlines()
                self.assertEqual('\n'.join(rest), old.stderr.rstrip('\n'))
                row = json.loads(line)
                self.assertEqual(row.keys(), KEYS)
                self.assertEqual((row['not_read'], row['collection'], row['profile'], row['role']), ('postgresql', KB, 'team', 'earlier file'))
                self.assertIn('export', row['command'])

    def test_a_damaged_setting_stops_no_reader(self):
        self.project.settings.write_text('{')
        done = self.project.run('kb/ontology.py', '--db', str(self.file), 'counts')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('reason', json.loads(done.stderr.splitlines()[0]))

    def test_a_reply_of_rows_and_a_reply_of_one_record(self):
        row = dict(not_read='postgresql')
        self.assertEqual(resources.with_copy(dict(a=1), row), dict(a=1, copy=row))
        self.assertEqual(resources.with_copy(dict(a=1), None), dict(a=1))
        from resource_store import Hits
        reply = resource_mcp.tool_result(resources.with_copy(Hits([dict(a=1)]), row))
        self.assertEqual(reply['structuredContent']['copy'], row)
        self.assertNotIn('copy', resource_mcp.tool_result(Hits([dict(a=1)]))['structuredContent'])


    def test_a_refusal_of_one_database_stops_no_update_of_another_one(self):
        electrical = self.project.data / 'kb/electrical-engineering/ontology.sqlite3'
        packages = [fixture.knowledge_base(self.folder / f'package{number}.sqlite3', f'new{number}', fixture.ELECTRICAL) for number in (1, 2)]
        with closing(sqlite3.connect(packages[0])) as db:           # a row of after the installation
            db.execute("UPDATE source_document SET _created_at='2030-01-01T00:00:00.000000Z'")
            db.commit()
        self.route(**SERVER)
        before = self.content()
        for order in (1, -1):
            with self.subTest(order=order):
                electrical.unlink(missing_ok=True)
                fixture.knowledge_base(electrical, 'electrical', fixture.SOFTWARE)
                pairs = [(electrical, packages[0]), (self.file, packages[1])][::order]
                done = self.project.run('kb/update_kbs.py', *(str(word) for db, package in pairs for word in ('--db', db, '--package-db', package)),
                                        '--installed-at', '2020-01-01T00:00:00Z')
                self.assertEqual(done.returncode, 2, done.stderr)
                replies = {row['db']: row for row in json.loads(done.stdout)}
                self.assertEqual(list(replies), [str(db) for db, _ in pairs])
                self.assertTrue(replies[str(electrical)]['written'])
                refused = replies[str(self.file)]
                self.assertFalse(refused['written'])
                self.assertIn('PostgreSQL is the writer', refused['error'])
                self.assertIn('wrote nothing into this file', refused['error'])
                self.assertEqual(json.loads(done.stderr), refused)
                with closing(sqlite3.connect(electrical)) as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM source_document WHERE document_id='doc-new1'").fetchone(), (1,))
        self.assertEqual(self.content(), before)


class UnderTheLock(PlaceCase):
    """The writer of the collection changes after the first check of a command and before its first write."""

    def setUp(self):
        super().setUp()
        with closing(sqlite3.connect(self.file)) as db:             # a file of an earlier version
            db.create_function('as_of_date', 0, lambda: None, deterministic=True)
            db.execute('DROP INDEX kb_fact_passage')
            db.execute('ALTER TABLE document_section DROP COLUMN _last_updated_at')
            db.commit()
        self.other = fixture.knowledge_base(self.folder / 'other.sqlite3', 'other', fixture.ELECTRICAL)
        self.seed, self.merges = self.folder / 'seed.json', self.folder / 'merges.json'
        self.seed.write_text(json.dumps(dict(evidence=[], rules=[])))
        self.merges.write_text('[]')
        self.next = self.marker(self.folder / 'next')               # the marker that a change of the writer puts beside the file
        self.change = ['cp', str(self.next), str(store.writer_file(self.file))]

    def commands(self):
        file = str(self.file)
        return [(('kb/row_write.py', '--db', file, 'add-time-columns'), ''), (('kb/media_reference.py', '--db', file, 'add'), json.dumps(MEDIA)),
                (('kb/catalog.py', '--db', file, 'reindex'), ''), (('kb/knowledge.py', '--db', file, 'build', '--seed', str(self.seed)), ''),
                (('kb/ontology.py', '--db', file, 'load', self.give(FACT)), ''), (('kb/ontology.py', '--db', file, '--wal', 'load', self.give(FACT)), ''),
                (('kb/index_structures.py', file, '--apply'), ''), (('kb/merge_entities.py', file, str(self.merges)), ''), (('kb/merge_kbs.py', '--into', file, '--from', str(self.other)), ''),
                (('kb/update_kbs.py', '--db', file, '--package-db', str(self.other), '--installed-at', '2020-01-01T00:00:00Z'), '')]

    def finish(self, process, text=''):
        out, error = process.communicate(text, timeout=fixture.LIMIT)
        return process.returncode, out, error

    def test_each_command_refuses_and_leaves_the_file(self):
        before = self.content()
        for command, text in self.commands():
            with self.subTest(script=command[0], action=command[-2:]):
                code, out, error = self.finish(self.project.between(self.change, *command), text)
                self.assertNotEqual(code, 0, out)
                self.assertIn('PostgreSQL is the writer', error)
                self.assertIn(store.NOTHING, error)
                self.assertNotIn('Traceback', error)
                self.assertEqual(self.content(), before)
                store.writer_file(self.file).unlink()
                # The same command without a change of the writer writes.
                code, out, error = self.finish(self.project.between(['true'], *command), text)
                self.assertEqual(code, 0, error)
                if command[0] != 'kb/merge_entities.py':            # an empty list of merges changes no record
                    self.assertNotEqual(self.content(), before)
                self.file.write_bytes(before[str(self.file)])
                for end in one_database.SIDE_FILES:
                    Path(str(self.file) + end).unlink(missing_ok=True)

    def test_a_command_that_waits_for_the_lock_of_the_change_refuses(self):
        before, signal = self.content(), self.folder / 'checked'
        for command, text in self.commands()[:4]:
            with self.subTest(script=command[0]), closing(sqlite3.connect(self.file, isolation_level=None)) as holder:
                holder.execute('BEGIN IMMEDIATE')
                process = self.project.between(['touch', str(signal)], *command)
                while not signal.exists() and process.poll() is None:
                    time.sleep(0.01)
                self.assertIsNone(process.poll())           # it passed the first check, and this lock stops its write
                self.marker()
                holder.execute('ROLLBACK')
                code, out, error = self.finish(process, text)
                self.assertNotEqual(code, 0, out)
                self.assertIn('PostgreSQL is the writer', error)
            self.assertEqual(self.content(), before)
            signal.unlink()
            store.writer_file(self.file).unlink()

    def test_a_refused_new_file_leaves_no_file(self):
        self.file.unlink()
        self.route(**SERVER)
        ready = self.folder / 'storage.json'
        shutil.move(self.project.settings, ready)
        change = ['cp', str(ready), str(self.project.settings)]
        records = self.folder / 'records.jsonl'
        records.write_text('')
        file = str(self.file)
        for command in (('kb/knowledge.py', '--db', file, 'build', '--seed', str(self.seed)), ('kb/catalog.py', '--db', file, 'restore', str(records)),
                        ('kb/ontology.py', '--db', file, 'init')):
            with self.subTest(script=command[0]):
                code, out, error = self.finish(self.project.between(change, *command))
                self.assertNotEqual(code, 0, out)
                self.assertIn('PostgreSQL is the writer', error)
                self.assertFalse(self.file.exists())
                self.project.settings.unlink()

    def test_a_statement_outside_a_transaction_and_a_script_ask_first(self):
        with closing(ontology.open_db(self.file, 'load')) as db:
            before = self.content()
            self.marker()
            for sql in ('ALTER TABLE document_section ADD COLUMN _last_updated_at TEXT', 'CREATE TABLE late(a)', 'DROP VIEW IF EXISTS main.relation',
                        'PRAGMA user_version=99'):
                with self.subTest(sql), self.assertRaisesRegex(store.StoreFault, store.NOTHING):
                    db.execute(sql)
                self.assertFalse(db.in_transaction)
            with self.assertRaises(store.StoreFault):
                db.executescript('CREATE TABLE late(a); INSERT INTO late VALUES(1);')
            self.assertFalse(db.in_transaction or db.whole)
            db.execute('CREATE TEMP TABLE own(a)')          # no change of the file
            db.execute('DROP TABLE IF EXISTS temp.own')
            self.assertEqual(self.content(), before)

    def test_a_refusal_after_a_finished_transaction_names_it(self):
        with closing(ontology.open_db(self.file, 'load')) as db:
            db.execute('CREATE TABLE early(a)')
            db.executescript('CREATE TABLE second(a); INSERT INTO second VALUES(1);')
            self.marker()
            with self.assertRaises(store.StoreFault) as found:
                db.execute('INSERT INTO early VALUES(1)')
            self.assertIn(store.KEPT, str(found.exception))
            self.assertNotIn(store.NOTHING, str(found.exception))
            self.assertEqual(db.execute('SELECT (SELECT count(*) FROM early),(SELECT count(*) FROM second)').fetchone(), (0, 1))


class Limit(PlaceCase):
    def test_the_option_for_the_lock(self):
        parser = argparse.ArgumentParser()
        store.lock_option(parser)
        self.assertEqual([parser.parse_args(args).lock_seconds for args in ([], ['--lock-seconds', '0'], ['--lock-seconds', '2.5'])], [None, 0, 2.5])
        for text in ('-1', 'nan', 'inf', 'x'):
            with self.subTest(text), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parser.parse_args(['--lock-seconds', text])

    def test_a_held_file_gives_the_limit_of_the_caller_and_no_limit_waits(self):
        with closing(sqlite3.connect(self.file, isolation_level=None)) as holder:
            holder.execute('BEGIN IMMEDIATE')
            done = self.project.run('kb/ontology.py', '--db', str(self.file), '--lock-seconds', '0.01', 'load', self.give(FACT))
            self.assertNotEqual(done.returncode, 0)
            self.assertIn('locked', done.stderr)
            result, asked = [], threading.Event()

            def write():
                with closing(ontology.open_db(self.file, 'load', lock_seconds=0)) as db:
                    db.set_trace_callback(lambda sql: asked.set())          # SQLite calls it at the start of BEGIN, before the lock
                    db.execute('BEGIN IMMEDIATE')
                    result.append('written')
                    db.rollback()
            thread = threading.Thread(target=write)
            thread.start()
            self.assertTrue(asked.wait(fixture.LIMIT))
            self.assertEqual(result, [])
            holder.rollback()
            thread.join(fixture.LIMIT)
            self.assertEqual(result, ['written'])


class Programs(unittest.TestCase):
    """Each program with a database file as its argument, and each program that opens one for a write, asks for the writer."""
    TAKES = re.compile(r"mode=rw|add_argument\(\s*'(?:--)?(?:db|database|candidate|package-db)'")
    ASKS = re.compile(r'\b(?:name_unread|require_writer|require_marker|ask_writer)\(')
    ALLOWED = {
        'kb/kb_stats.py': '--db names an alias of the catalogue',
        'kb/compare.py': 'it reads two states of a comparison through kb/ontology.py, and each of its programs writes the line',
        'kb/resource_store.py': 'end_stopped_write gives a file the content of before a stopped write'}

    PINNED = re.compile(r"'rev-parse',\s*'HEAD'")       # a tool of one finished change: it stops at each commit but its own

    def test_each_program_asks_or_has_a_reason(self):
        found = set()
        for folder in ('kb', 'tools', 'skills', 'src'):
            for path in (ROOT / folder).rglob('*.py'):
                text = path.read_text(encoding='utf-8')
                pinned = path.parent.name == 'kb-identity' and path.name.startswith('stage_') and self.PINNED.search(text)
                if self.TAKES.search(text) and not self.ASKS.search(text) and not pinned:
                    found.add(str(path.relative_to(ROOT)))
        self.assertEqual(found, set(self.ALLOWED))


if __name__ == '__main__':
    unittest.main()
