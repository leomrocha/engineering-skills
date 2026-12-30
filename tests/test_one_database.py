"""One database file for each knowledge base: a stopped process, a full disk and a refused record leave the content of before
the command, no command writes a second file, and kb-stats --copies names each second file. Each database is invented."""
import argparse
from contextlib import closing, redirect_stderr
import hashlib
import io
import json
import os
from pathlib import Path
import re
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / 'kb'
sys.path.insert(0, str(KB))
sys.path.insert(0, str(ROOT / 'tools/improvement-loop'))
from collection_store import lock_option  # noqa: E402
import improve  # noqa: E402
import launcher_phase_git  # noqa: E402
import one_database  # noqa: E402
import ontology  # noqa: E402
import row_write  # noqa: E402
import table_rules  # noqa: E402

HEADER = b'SQLite format 3\0'
# Run one program with one fault: a stop of the process in the middle or before the last step, or a full disk.
FAULT = '''
import os, runpy, signal, sys
sys.path.insert(0, {kb!r})
import one_database
fault, program = sys.argv[1], sys.argv[2]
sys.argv = sys.argv[2:]
Base = one_database.OneConnection
begin, end, execute = Base.begin_whole, Base.end_whole, Base.execute
stop = lambda *_: os.kill(os.getpid(), signal.SIGKILL)
if fault == 'stop-before-the-end':
    Base.end_whole = stop
def begin_with_fault(db):
    begin(db)
    if fault == 'full-disk':
        pages = execute(db, 'PRAGMA page_count').fetchone()[0]
        execute(db, f'PRAGMA max_page_count={{pages + 1}}')
    if fault == 'stop-in-the-middle':
        execute(db, 'PRAGMA cache_size=1')          # SQLite writes changed pages into the file before the commit
        first = db.total_changes
        db.set_progress_handler(lambda: stop() if db.total_changes > first + 20 else 0, 50)
Base.begin_whole = begin_with_fault
runpy.run_path(program, run_name='__main__')
'''


def rows(path, sql):
    with closing(sqlite3.connect(path)) as db:
        return db.execute(sql).fetchall()


def content(path):
    """Each row of the file, read after SQLite recovered its journal."""
    with closing(sqlite3.connect(path)) as db:
        assert db.execute('PRAGMA integrity_check').fetchone() == ('ok',)
        return sorted(line for line in db.iterdump())


def databases(folder):
    return sorted(str(path.relative_to(folder)) for path in Path(folder).rglob('*') if path.is_file() and path.read_bytes()[:16] == HEADER)


def program(name, *args, fault=None, data=None):
    head = [sys.executable, '-B'] + (['-c', FAULT.format(kb=str(KB)), fault] if fault else [])
    return subprocess.run([*head, str(KB / name), *map(str, args)], input=data, capture_output=True, text=True)


class Folder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name).resolve()
        self.live = self.dir / 'kb.sqlite3'

    def base(self, path, *names, more=''):
        with closing(ontology.open_db(path, 'init')) as db:
            ontology.load(db, dict(namespaces=dict(ex='http://ex.example/'),
                                   entities=[dict(entity_id=f'ex:{name}', kind='class') for name in names]))
            with db:
                row_write.write(db, 'source_document', rows=[(f'D{name}', 'Fixture', f'Guide {name} {more}') for name in names])
        return path

    def records(self, name, value):
        path = self.dir / name
        path.write_text(json.dumps(value), encoding='utf-8')
        return path


NAMES = [f'n{number}' for number in range(60)]


class Faults(Folder):
    def test_each_fault_leaves_the_content_and_one_file(self):
        other = self.base(self.dir / 'other.sqlite3', *(f'm{number}' for number in range(60)), more='y' * 200)
        load = self.records('load.json', dict(entities=[dict(entity_id=f'ex:k{number}', kind='class') for number in range(60)]))
        for name, command in dict(overwrite=('ontology.py', '--db', self.live, '--overwrite', 'load', load),
                                  merge=('merge_kbs.py', '--into', self.live, '--from', other),
                                  update=('update_kbs.py', '--db', self.live, '--package-db', other, '--installed-at', '2000-01-01T00:00:00Z')).items():
            self.live.unlink(missing_ok=True)
            self.base(self.live, *NAMES, more='x' * 200)
            before, files = content(self.live), databases(self.dir)
            for fault in ('stop-in-the-middle', 'stop-before-the-end', 'full-disk'):
                with self.subTest(command=name, fault=fault):
                    done = program(*command, fault=fault)
                    if fault == 'full-disk':
                        self.assertEqual(done.returncode, 2, done.stderr)
                        self.assertIn('full', done.stderr)
                    else:
                        self.assertEqual(done.returncode, -signal.SIGKILL, done.stderr)
                    self.assertEqual(content(self.live), before)
                    self.assertEqual(databases(self.dir), files)
            with self.subTest(command=name, fault=None):
                done = program(*command)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertNotEqual(content(self.live), before)
                self.assertEqual(databases(self.dir), files)

    def test_a_refused_import_of_resources_and_a_stop_leave_the_content(self):
        done = program('knowledge.py', '--db', self.live, 'build', '--seed', KB / 'seed.json')
        self.assertEqual(done.returncode, 0, done.stderr)
        before = content(self.live)
        row = dict(id='Fixture', rev=1, kind='definition', title='Fixture', goal='explain', scope='fixture', source='FHWA-TRACE')
        sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
        review = dict(snapshot='v1', parent=None, author='a', reviewer='b', scope='COMMON', reviewed_at='2026-12-03T00:00:00+00:00', content_checked=True,
                      rights_checked=True, dependencies_checked=True, rights_basis='Invented data.', base_sha256=sha(self.live))
        for source, message in (('absent-source', None), ('FHWA-TRACE', 'stop')):
            given = self.records('rows', dict(row, source=source))
            given.write_text(given.read_text() + '\n')
            command = ('resources.py', '--db', self.live, 'build', self.live, given, self.records('review', dict(review, input_sha256=sha(given))))
            with self.subTest(source=source):
                done = program(*command, fault='stop-before-the-end' if message else None)
                self.assertNotEqual(done.returncode, 0)
                self.assertEqual(content(self.live), before)
                self.assertEqual(databases(self.dir), ['kb.sqlite3'])
        self.assertEqual(program(*command).returncode, 0)
        self.assertEqual(rows(self.live, 'SELECT count(*) FROM resource_revision'), [(1,)])


class OverwriteHistory(Folder):
    def test_each_replaced_row_stays_as_a_row_and_an_equal_row_has_no_second_form(self):
        self.base(self.live, 'one', 'two')
        with closing(sqlite3.connect(self.live)) as db, db:
            db.execute('CREATE TABLE own_note(note_id TEXT PRIMARY KEY, body BLOB, amount REAL)')
            db.execute("INSERT INTO own_note VALUES('n',x'00ff',0.1)")
        digest = hashlib.sha256(self.live.read_bytes()).hexdigest()
        load = self.records('load.json', dict(namespaces=dict(ex='http://ex.example/'), entities=[dict(entity_id='ex:one', kind='class')]))
        done = program('ontology.py', '--db', self.live, '--overwrite', '--archive', self.dir / 'archive', 'load', load)
        self.assertEqual(done.returncode, 0, done.stderr)
        reply = json.loads(done.stdout)
        self.assertEqual((reply['replaced_rows']['source_document'], reply['replaced_rows']['kb_entity']), (2, 1))
        self.assertIn('no program wrote a copy', reply['archive'])
        self.assertEqual((databases(self.dir), (self.dir / 'archive').exists()), (['kb.sqlite3'], False))
        kept = [(table, json.loads(record), source) for table, record, source in
                rows(self.live, "SELECT table_name,record,source_sha256 FROM hist_replaced_row WHERE table_name IN ('kb_entity','own_note')")]
        self.assertEqual({source for *_, source in kept}, {digest})
        self.assertEqual([record['entity_id'] for table, record, _ in kept if table == 'kb_entity'], ['ex:two'])
        self.assertEqual([(record['note_id'], record['body'], record['amount']) for table, record, _ in kept if table == 'own_note'],
                         [('n', {'blob': '00ff'}, 0.1)])
        self.assertEqual(rows(self.live, 'SELECT entity_id FROM kb_entity'), [('ex:one',)])
        # A second overwrite keeps the rows of the first one.
        done = program('ontology.py', '--db', self.live, '--overwrite', 'init')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual({row[0] for row in rows(self.live, "SELECT json_extract(record,'$.entity_id') FROM hist_replaced_row WHERE table_name='kb_entity'")},
                         {'ex:one', 'ex:two'})


class SecondFile(Folder):
    """A folder with sources.jsonl belongs to one knowledge base, and a program stops before the first byte of a second one."""

    def test_each_program_names_the_existing_file(self):
        self.base(self.live, 'one')
        (self.dir / 'sources.jsonl').write_text('')
        second, stream = self.dir / 'second.sqlite3', self.records('stream', {})
        before = {path.name: path.read_bytes() for path in self.dir.iterdir()}
        for command in (('ontology.py', '--db', second, 'init'), ('knowledge.py', '--db', second, 'build', '--seed', KB / 'seed.json'),
                        ('catalog.py', '--db', second, 'restore', stream),
                        ('resources.py', '--db', self.live, 'build', second, stream, stream)):
            with self.subTest(command=command[:4]):
                done = program(*command)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn('no second database file', done.stderr)
                self.assertIn(str(self.live), done.stderr)
                self.assertEqual({path.name: path.read_bytes() for path in self.dir.iterdir()}, before)

    def test_a_restore_into_another_folder_names_the_existing_file(self):
        home, other = self.dir / 'home', self.dir / 'other'
        home.mkdir()
        other.mkdir()
        (home / 'sources.jsonl').write_text('')
        live, stream = self.base(home / 'kb.sqlite3', 'one', 'two', 'three'), self.dir / 'stream.jsonl'
        done = program('catalog.py', '--db', live, 'jsonl')
        self.assertEqual(done.returncode, 0, done.stderr)
        stream.write_text(done.stdout)
        with closing(sqlite3.connect(live)) as db, db:      # an earlier state of the file is a second file too
            row_write.write(db, 'source_document', ('Dlater', 'Fixture', 'Later'), columns=('document_id', 'issuer', 'title'))
        done = program('catalog.py', '--db', other / 'second.sqlite3', 'restore', stream)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('no second database file', done.stderr)
        self.assertIn(str(live), done.stderr)
        self.assertEqual(list(other.iterdir()), [])
        # Records of another knowledge base, and the records of a file that is gone, get their file.
        live.rename(self.dir / 'away')
        self.base(live, 'four')
        self.assertEqual(program('catalog.py', '--db', other / 'second.sqlite3', 'restore', stream).returncode, 0)
        self.assertEqual(rows(other / 'second.sqlite3', "SELECT count(*) FROM source_document WHERE document_id LIKE 'D%'"), [(3,)])

    def test_a_folder_of_no_knowledge_base_and_a_sample_stay_allowed(self):
        self.base(self.live, 'one')
        self.assertEqual(program('ontology.py', '--db', self.dir / 'other.sqlite3', 'init').returncode, 0)
        (self.dir / 'other.sqlite3').rename(self.dir / 'mini-kb.sqlite3')
        (self.dir / 'checks.json').write_text('{}')
        self.assertEqual(one_database.existing(self.dir / 'mini-kb.sqlite3'), None)
        self.assertEqual(one_database.existing(self.live), None)
        self.assertEqual(one_database.existing(self.dir / 'new.sqlite3'), self.live)


class RunFile(Folder):
    def test_a_run_holds_its_inputs_results_rule_identity_and_used_rows_only(self):
        program('knowledge.py', '--db', self.live, 'build', '--seed', KB / 'seed.json')
        with closing(sqlite3.connect(self.live)) as db, db:
            db.executemany('INSERT INTO source_document(document_id,issuer,title) VALUES(?,?,?)', [(name, 'x', 'unused') for name in NAMES])
        table_rules.add_to_file(self.live)
        reason = table_rules.error_text([('limits', 'NOT NULL', None, 'the source states no limit')])
        with closing(sqlite3.connect(self.live)) as db, db:
            db.execute('UPDATE source_statement SET limits=NULL,check_errors=?', (reason,))
        before, run = self.live.read_bytes(), self.dir / 'run.sqlite3'
        done = program('knowledge.py', '--db', self.live, 'infer', KB / 'example.json', '--project-run', run)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.live.read_bytes(), before)
        self.assertEqual(rows(run, 'SELECT snapshot_sha256 FROM inference_run'), [(hashlib.sha256(before).hexdigest(),)])
        used, results = rows(run, 'SELECT rule_id,version FROM used_rule'), rows(run, 'SELECT rule_id,version FROM inference_conclusion')
        self.assertTrue(results)
        self.assertEqual(sorted(used), sorted(results))
        self.assertTrue(all(re.fullmatch('[0-9a-f]{64}', value) for value, in rows(run, 'SELECT sha256 FROM used_rule')))
        self.assertEqual(rows(run, "SELECT count(*) FROM source_document WHERE title='unused'"), [(0,)])
        self.assertGreater(rows(self.live, 'SELECT count(*) FROM source_statement')[0][0], rows(run, 'SELECT count(*) FROM source_statement')[0][0])
        self.assertTrue(rows(run, 'SELECT * FROM project_observation'))
        self.assertEqual(rows(run, 'SELECT DISTINCT limits,check_errors FROM source_statement'), [(None, reason)])
        # The name of a run belongs to one run.
        kept = run.read_bytes()
        self.assertNotEqual(program('knowledge.py', '--db', self.live, 'infer', KB / 'example.json', '--project-run', run).returncode, 0)
        self.assertEqual(run.read_bytes(), kept)


class Limit(Folder):
    """The wait for the lock of another program (collection_store.lock_wait)."""

    def test_the_option_for_the_lock(self):
        parser = argparse.ArgumentParser()
        lock_option(parser)
        self.assertEqual([parser.parse_args(args).lock_seconds for args in ([], ['--lock-seconds', '0'], ['--lock-seconds', '2.5'])], [None, 0, 2.5])
        for text in ('-1', 'nan', 'inf', 'x'):
            with self.subTest(text), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parser.parse_args(['--lock-seconds', text])

    def test_a_held_file_gives_the_limit_of_the_caller_and_no_limit_waits(self):
        self.base(self.live, 'one')
        with closing(sqlite3.connect(self.live, isolation_level=None)) as holder:
            holder.execute('BEGIN IMMEDIATE')
            done = program('ontology.py', '--db', self.live, '--lock-seconds', '0.01', 'load', self.records('new.json', dict(entities=[dict(entity_id='ex:New', kind='class')])))
            self.assertNotEqual(done.returncode, 0)
            self.assertIn('locked', done.stderr)
            result, asked = [], threading.Event()

            def write():
                with closing(ontology.open_db(self.live, 'load', lock_seconds=0)) as db:
                    db.set_trace_callback(lambda sql: asked.set())          # SQLite calls it at the start of BEGIN, before the lock
                    db.execute('BEGIN IMMEDIATE')
                    result.append('written')
                    db.rollback()
            thread = threading.Thread(target=write)
            thread.start()
            self.assertTrue(asked.wait(600))
            self.assertEqual(result, [])
            holder.rollback()
            thread.join(600)
            self.assertEqual(result, ['written'])


class Overwrite(Folder):
    """An overwrite accepts each file that a load accepts, and loses no row."""

    def overwrite(self, *statements):
        self.base(self.live, 'one')
        with closing(sqlite3.connect(self.live)) as db:
            db.executescript(';'.join(statements))
        done = program('ontology.py', '--db', self.live, '--overwrite', 'load', self.records('new.json', dict(entities=[dict(entity_id='ex:New', kind='class')])))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(program('ontology.py', '--db', self.live, 'load', self.dir / 'new.json').returncode, 0)
        kept = {}
        for table, record in rows(self.live, "SELECT table_name,record FROM hist_replaced_row WHERE table_name<>'sqlite_schema' ORDER BY 1,2"):
            kept.setdefault(table, []).append(json.loads(record))
        self.live.unlink()
        return kept

    def test_a_table_with_a_counter_statistics_and_names_with_quotes(self):
        for name, table, statements in (
                ('counter', 'seq', ('CREATE TABLE seq(a INTEGER PRIMARY KEY AUTOINCREMENT, b)', "INSERT INTO seq(b) VALUES('z')")),
                ('statistics', 'note', ('CREATE TABLE note(b)', "INSERT INTO note VALUES('z')", 'ANALYZE')),
                ('space', 'own notes', ('CREATE TABLE "own notes"(b)', """INSERT INTO "own notes" VALUES('z')""")),
                ('dash', 'own-notes', ('CREATE TABLE "own-notes"(b)', """INSERT INTO "own-notes" VALUES('z')""")),
                ('keyword', 'order', ('CREATE TABLE "order"(b)', """INSERT INTO "order" VALUES('z')""")),
                ('quote', 'a"b', ('CREATE TABLE "a""b"(b)', """INSERT INTO "a""b" VALUES('z')"""))):
            with self.subTest(name):
                self.assertEqual([row['b'] for row in self.overwrite(*statements)[table]], ['z'])

    def test_the_text_of_an_own_word_index_stays(self):
        kept = self.overwrite('CREATE VIRTUAL TABLE own_fts USING fts5(body)', "INSERT INTO own_fts VALUES('own words')")
        self.assertEqual(kept['own_fts'], [dict(rowid=1, body='own words')])
        # An index without its text keeps the tables of its words.
        kept = self.overwrite("CREATE VIRTUAL TABLE bare USING fts5(body, content='')", "INSERT INTO bare(rowid,body) VALUES(7,'own words')")
        self.assertTrue(kept['bare_data'])
        # The rows of the content table hold the text of an index that names it.
        kept = self.overwrite('CREATE TABLE text(body)', "CREATE VIRTUAL TABLE linked USING fts5(body, content='text')", "INSERT INTO text VALUES('own words')")
        self.assertEqual((kept['text'][0]['body'], [name for name in kept if name.startswith('linked')]), ('own words', []))

    def test_the_work_grows_with_the_count_of_the_entities_and_the_check_of_each_row_stays(self):
        steps = {}
        for count in (500, 2000):
            path = self.base(self.dir / f'n{count}.sqlite3', *(f'n{number}' for number in range(count)))
            with closing(one_database.open_whole(path, foreign_keys=True)) as db:
                seen = []
                db.set_progress_handler(lambda: seen.append(1), 1000)
                one_database.replace_content(db, 'fixture')
                steps[count] = len(seen)
                self.assertEqual(db.execute('PRAGMA foreign_keys').fetchone(), (1,))
        self.assertLess(steps[2000], 8 * steps[500], steps)

    def test_an_absent_reference_stops_the_overwrite(self):
        self.base(self.live, 'one')
        before = content(self.live)
        done = program('ontology.py', '--db', self.live, '--overwrite', 'load', self.records('bad.json', dict(
            entities=[dict(entity_id='ex:x', kind='class')], facts=[dict(triple=['ex:x', 'rdfs:label', 'x'], object_kind='literal', passage_id='absent')])))
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(content(self.live), before)


class StoppedWrite(Folder):
    def test_a_read_only_reader_gets_the_earlier_content(self):
        from resource_store import dbopen
        self.base(self.live, *NAMES, more='x' * 200)
        load = self.records('load.json', dict(entities=[dict(entity_id='ex:k', kind='class')]))
        for fault in ('stop-in-the-middle', 'stop-before-the-end'):
            with self.subTest(fault):
                self.assertEqual(program('ontology.py', '--db', self.live, '--overwrite', 'load', load, fault=fault).returncode, -signal.SIGKILL)
                self.assertTrue(Path(f'{self.live}-journal').exists())
                with closing(dbopen(self.live)) as db:
                    self.assertEqual(db.execute('SELECT count(*) FROM kb_entity').fetchone()[0], len(NAMES))


class Copies(Folder):
    def setUp(self):
        super().setUp()
        self.project, self.place = self.dir / 'project', self.dir / 'place'
        (self.project / '.engineering-skills').mkdir(parents=True)
        self.catalog = self.records('catalog.json', dict(fixture='kb.sqlite3'))
        self.place.mkdir()
        self.base(self.live, 'one', 'two')

    def stats(self, *args, code=0):
        done = subprocess.run([sys.executable, '-B', str(KB / 'kb_stats.py'), '--copies', '--project', str(self.project), '--config', str(self.catalog), '--data-root', str(self.dir),
                               *map(str, args)], capture_output=True, text=True, cwd=self.dir, env=dict(os.environ, XDG_CONFIG_HOME=str(self.dir / 'config')))
        self.assertEqual(done.returncode, code, done.stderr)
        return done.stdout

    def test_the_rows_of_a_write_ahead_log_count(self):
        second = self.place / 'second.sqlite3'
        with closing(sqlite3.connect(second, isolation_level=None)) as db, closing(sqlite3.connect(self.live)) as live:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('PRAGMA wal_autocheckpoint=0')
            for table in ('kb_entity', 'source_document'):
                db.execute(live.execute('SELECT sql FROM sqlite_schema WHERE name=?', (table,)).fetchone()[0])
            db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('Done','Fixture','Guide')")
            size = second.stat().st_size, Path(f'{second}-wal').stat().st_size
            found = json.loads(self.stats('--in', self.place, '--json'))
            self.assertEqual([(Path(row['path']).name, row['relation']) for row in found['copies']], [('second.sqlite3', 'other_content')])
            self.assertEqual((second.stat().st_size, Path(f'{second}-wal').stat().st_size), size)
        second.unlink()
        # The shared row stands in the log of the live file.
        self.base(self.place / 'other.sqlite3', 'later')
        with closing(sqlite3.connect(self.live, isolation_level=None)) as live:
            live.execute('PRAGMA journal_mode=WAL')
            live.execute('PRAGMA wal_autocheckpoint=0')
            live.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('Dlater','Fixture','Guide')")
            found = json.loads(self.stats('--in', self.place, '--json'))
            self.assertEqual([(Path(row['path']).name, row['relation']) for row in found['copies']], [('other.sqlite3', 'other_content')])

    def test_a_long_search_names_its_progress(self):
        said, before = [], one_database.PROGRESS_SECONDS
        one_database.PROGRESS_SECONDS = 0
        try:
            one_database.copies([self.live], [self.dir], lambda count, place: said.append(count))
        finally:
            one_database.PROGRESS_SECONDS = before
        self.assertEqual(said, list(range(1, len(said) + 1)))
        self.assertGreater(len(said), 1)

    def test_each_relation_and_each_file_that_is_no_copy(self):
        data = self.live.read_bytes()
        (self.place / 'equal.bin').write_bytes(data)
        os.link(self.live, self.place / 'linked.db')
        (self.place / 'pointer.db').symlink_to(self.live)
        (self.place / 'mini-kb.sqlite3').write_bytes(data)
        self.base(self.place / 'other.sqlite3', 'two', 'three')
        self.base(self.place / 'stranger.sqlite3', 'four')
        (self.place / 'text.sqlite3').write_text('no database')
        (self.place / 'broken.sqlite3').write_bytes(HEADER + b'x' * 5000)
        with closing(sqlite3.connect(self.place / 'cache.sqlite3')) as db, db:
            db.execute('CREATE TABLE page(body)')
        before = {path.name: (path.lstat().st_mtime_ns, path.lstat().st_ino) for path in self.place.iterdir()}
        reply = json.loads(self.stats('--in', self.place, '--json'))
        self.assertEqual((reply['format'], reply['version'], reply['total']), ('kb-stats-copies', 1, 4))
        self.assertEqual(reply['live'], [dict(path=str(self.live), size_bytes=len(data))])
        self.assertEqual({Path(row['path']).name: row['relation'] for row in reply['copies']},
                         {'equal.bin': 'equal_content', 'linked.db': 'second_name', 'pointer.db': 'second_name', 'other.sqlite3': 'other_content'})
        self.assertEqual({row['live'] for row in reply['copies']}, {str(self.live)})
        self.assertEqual([Path(row['path']).name for row in reply['not_checked']], ['broken.sqlite3'])
        self.assertEqual({path.name: (path.lstat().st_mtime_ns, path.lstat().st_ino) for path in self.place.iterdir()}, before)
        text = self.stats('--in', self.place, '--path', self.live)
        self.assertIn('4 copies of 1 live databases', text)
        self.assertIn('second name of', text)

    def test_no_copy_gives_an_empty_list_and_a_wrong_call_the_code_2(self):
        reply = json.loads(self.stats('--in', self.place, '--path', self.live, '--json'))
        self.assertEqual((reply['copies'], reply['total'], reply['not_checked']), ([], 0, []))
        self.stats('--in', self.dir / 'absent', '--path', self.live, code=2)
        self.stats('--in', self.place, '--path', self.dir / 'absent', code=2)
        self.stats('--db', 'alias', code=2)

    def test_a_run_file_with_the_used_rows_is_no_copy_and_a_complete_run_file_is_one(self):
        live = self.dir / 'seed.sqlite3'
        program('knowledge.py', '--db', live, 'build', '--seed', KB / 'seed.json')
        program('knowledge.py', '--db', live, 'infer', KB / 'example.json', '--project-run', self.place / 'run.sqlite3')
        self.assertEqual(json.loads(self.stats('--in', self.place, '--path', live, '--json'))['total'], 0)
        with closing(sqlite3.connect(self.place / 'earlier.sqlite3')) as db:
            db.executescript((KB / 'schema.sql').read_text())
            db.executescript((KB / 'project.sql').read_text())
            db.execute('DROP TABLE used_rule')
            db.execute('ATTACH DATABASE ? AS live', (str(live),))
            db.execute('INSERT INTO source_document SELECT * FROM live.source_document')
            db.commit()
        reply = json.loads(self.stats('--in', self.place, '--path', live, '--json'))
        self.assertEqual([(Path(row['path']).name, row['relation']) for row in reply['copies']], [('earlier.sqlite3', 'other_content')])


class Gate(Folder):
    def test_the_asserted_facts_come_from_the_one_file_without_a_copy_in_memory(self):
        with closing(ontology.open_db(self.live, 'init')) as db:
            with db:
                db.execute("INSERT INTO kb_reasoning_run(run_id,as_of,rule_digest,derived,inconsistencies) VALUES('r','2026-01-01','x',1,0)")
                db.execute("INSERT INTO kb_entity(entity_id,kind) VALUES('ex:a','class'),('ex:b','class')")
                db.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,origin,run_id) VALUES('f','ex:a','rdfs:subClassOf','ex:b','derived','r')")
        before = self.live.read_bytes()
        with closing(ontology.open_db(self.live, 'read')) as db:
            ontology.use_as_of(db, '2026-06-01')
            self.assertEqual(db.execute('SELECT count(*) FROM kb_fact').fetchone(), (1,))
            ontology.leave_out_derived(db)
            self.assertEqual([db.execute(f'SELECT count(*) FROM {name}').fetchone()[0] for name in ('kb_fact', 'current_fact', 'kb_reasoning_run', 'kb_entity')], [0, 0, 0, 2])
        self.assertEqual(self.live.read_bytes(), before)


class Trees(Folder):
    def setUp(self):
        super().setUp()
        self.repo = self.dir / 'repo'
        for name, text in {'kb/tool.py': 'x', 'kb/demo/ontology.sqlite3': 'one', 'kb/top.sqlite3': 'two', 'tests/data.sqlite3': 'three'}.items():
            (self.repo / name).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / name).write_text(text)
        self.git(self.repo, 'init', '-q')
        self.git(self.repo, 'add', '.')
        self.git(self.repo, '-c', 'user.name=a', '-c', 'user.email=a@example.org', 'commit', '-q', '-m', 'first')

    def git(self, folder, *args):
        return subprocess.run(['git', '-C', str(folder), *args], check=True, capture_output=True, text=True).stdout

    def files(self, tree):
        return sorted(str(path.relative_to(tree)) for path in tree.rglob('*') if path.is_file() and '.git' not in path.relative_to(tree).parts)

    def test_a_trial_tree_and_a_worktree_hold_no_knowledge_base(self):
        config = (self.repo / '.git/config').read_text()
        trial, tree = self.dir / 'trial' / 'tree', self.dir / 'worktree'
        improve.copy_tracked(self.repo, trial)
        launcher_phase_git.add_worktree(self.repo, tree, self.git(self.repo, 'rev-parse', 'HEAD').strip())
        for folder in (trial, tree):
            self.assertEqual(self.files(folder), ['kb/tool.py', 'tests/data.sqlite3'])
        self.assertEqual((self.git(tree, 'status', '--porcelain'), launcher_phase_git.changed(tree)), ('', {}))
        self.assertEqual((self.git(self.repo, 'status', '--porcelain'), (self.repo / '.git/config').read_text()), ('', config))
        (tree / 'kb/tool.py').write_text('y')
        head = self.git(tree, 'rev-parse', 'HEAD').strip()
        self.assertEqual(sorted(launcher_phase_git.changed(tree)), ['kb/tool.py'])
        patch = launcher_phase_git.candidate_patch(tree, head, ['kb/tool.py'], self.dir).decode()
        self.assertEqual(re.findall('^diff --git a/(\\S+)', patch, re.M), ['kb/tool.py'])

    def test_an_export_of_a_commit_leaves_the_knowledge_bases_out(self):
        for name in ('kb/engineering/engineering.sqlite3', 'kb/a/b/c.sqlite3', 'kb/x.sqlite3'):
            self.assertEqual(self.git(ROOT, 'check-attr', 'export-ignore', name).split()[-1], 'set')
        for name in ('kb/ontology.py', 'tests/x.sqlite3'):
            self.assertEqual(self.git(ROOT, 'check-attr', 'export-ignore', name).split()[-1], 'unspecified')


class Program(unittest.TestCase):
    """Each place that can write a second database file has a reason here."""
    WRITES = re.compile(r"\.backup\(|VACUUM INTO|\b(?:copyfile|copy2|os\.link)\(")
    ALLOWED = {
        'kb/vector_index.py': 'a part of a search index in the cache folder', 'kb/pdf_pages.py': 'an image of a page', 'kb/acquire.py': 'an acquired source',
        'kb/project_catalog.py': 'a JSON setting', 'kb/loop_sandbox.py': 'program files; has_private_name leaves each database out',
        'kb/ocr.py': 'a page image and its result', 'kb/improve.py': 'program files and source lists; prepare_probe leaves each database out',
        'kb/extract.py': 'a document and its extraction', 'harness/comparison.py': 'a result file', 'harness/library.py': 'a member file of a library',
        'harness/wave_events.py': 'an event record',
        'harness/project_inventory.py': 'the earlier program graph of the project, in memory or in the staged graph file',
        'harness/benchmark/suites/construction.py': 'an empty invented database', 'harness/benchmark/suites/_knowledge.py': 'a cache file',
        'harness/benchmark/suites/evidence.py': 'a PDF', 'harness/benchmark/suites/scale.py': 'an invented database of the run',
        'harness/benchmark/suites/existing.py': 'an invented database in memory', 'tools/improvement-loop/iteration_file.py': 'a JSON setting',
        'scripts/package.py': 'the package archive'}

    def test_each_call_that_copies_a_file_has_a_reason(self):
        found = {str(path.relative_to(ROOT)) for folder in ('kb', 'harness', 'tools', 'scripts') for path in (ROOT / folder).rglob('*.py')
                 if self.WRITES.search(path.read_text(encoding='utf-8'))}
        self.assertEqual(found, set(self.ALLOWED))

    def test_no_test_names_a_tracked_database_as_the_source_of_a_copy(self):
        for path in (ROOT / 'tests').rglob('*.py'):
            for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
                if self.WRITES.search(line):
                    self.assertNotRegex(line, r'OLD_SCHEMA_DB|engineering\.sqlite3|ontology-engineering|\bDB\b', f'{path.name}:{number}')


if __name__ == '__main__':
    unittest.main()
