"""kb/index_structures.py on small databases with invented records. No test reads a knowledge base of the repository."""
from contextlib import closing, redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'kb'), str(ROOT / 'tests'), str(ROOT)]
import index_structures  # noqa: E402
import search_index  # noqa: E402
import vector_index  # noqa: E402

FACTS = 1500


def write_records(path):
    """A database with FACTS facts, names and meanings, and one row of each kind that no other row uses."""
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript((ROOT / 'kb/schema.sql').read_text() + (ROOT / 'kb/ontology.sql').read_text())
        db.execute('PRAGMA foreign_keys=ON')
        db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('d','i','t')")
        db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES('e','d','1','standard','u')")
        db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('s','e','1')")
        db.execute("INSERT INTO kb_domain(domain_id,label) VALUES('dom','Domain')")
        numbers = range(FACTS)
        db.executemany("INSERT INTO src_source_passage(passage_id,section_id,ordinal,locator,summary) VALUES(?,'s',?,'l','a pump')",
                       [(f'psg:{i}', i) for i in range(FACTS + 1)])
        db.executemany("INSERT INTO kb_entity(entity_id,kind) VALUES(?,'class')", [(f'ex:{i}',) for i in numbers])
        db.executemany("INSERT INTO kb_meaning(meaning_id,entity_id,domain_id,definition,authority,passage_id) "
                       "VALUES(?,?,'dom','d','domain_passage',?)", [(f'm:{i}', f'ex:{i}', f'psg:{i}') for i in numbers])
        db.executemany("INSERT INTO kb_lexical_form(form_id,written_form,language,normalized) VALUES(?,?,'en',?)",
                       [(f'f:{i}', f'Name {i}', f'name {i}') for i in range(FACTS + 1)])
        db.executemany("INSERT INTO kb_meaning_form(meaning_id,form_id,form_type) VALUES(?,?,'canonical')", [(f'm:{i}', f'f:{i}') for i in numbers])
        db.executemany("INSERT INTO kb_fact(fact_id,subject,predicate,object,origin,passage_id) VALUES(?,?,'ex:near',?,'asserted',?)",
                       [(f'fact:{i}', f'ex:{i}', f'ex:{i + 1}', f'psg:{i}') for i in numbers])


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def steps(db, sql, *params):
    count = [0]

    def tick():
        count[0] += 10
        return 0
    db.set_progress_handler(tick, 10)
    try:
        rows = db.execute(sql, params).fetchall()
    finally:
        db.set_progress_handler(None, 0)
    return count[0], rows


class IndexStructures(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        change = mock.patch.dict(os.environ, XDG_CACHE_HOME=str(self.folder / 'cache'))
        change.start()
        self.addCleanup(change.stop)
        self.path = self.folder / 'kb.sqlite3'
        write_records(self.path)

    def run_command(self, *options, code=0):
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as error:
            self.assertEqual(index_structures.main([str(self.path), *options]), code)
        return json.loads(out.getvalue()) if code == 0 else error.getvalue()

    def search(self):
        with closing(sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True)) as db:
            index, state = search_index._open_index(db)
            if index is not None:
                index.close()
            return state, search_index.name_rows(db, 'form_meanings', ['name 7'])

    def content(self):
        with closing(sqlite3.connect(self.path)) as db:
            tables = [row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table' ORDER BY 1")]
            return {table: db.execute(f'SELECT rowid,* FROM {table}').fetchall() for table in tables}

    def test_the_command_without_apply_changes_no_file(self):
        search_index.build_index(self.path)
        files = [path for path in self.folder.rglob('*') if path.is_file()]
        before = {path: digest(path) for path in files}
        reply = self.run_command()
        self.assertEqual({path: digest(path) for path in self.folder.rglob('*') if path.is_file()}, before)
        self.assertFalse(reply['applied'])
        self.assertEqual({row['index'] for row in reply['indexes']}, set(index_structures.INDEXES))
        self.assertEqual({row['state'] for row in reply['indexes']}, {'absent'})
        self.assertEqual(reply['bytes_estimated'], sum(row['bytes_estimated'] for row in reply['indexes']))
        self.assertEqual([row['state'] for row in reply['derived_files']], ['ready'])

    def test_apply_adds_the_indexes_and_keeps_each_record_and_the_word_index(self):
        search_index.build_index(self.path)
        words, content = self.search(), self.content()
        self.assertEqual(words[0], 'ready')
        reply = self.run_command('--apply')
        self.assertEqual((reply['applied'], set(reply['added'])), (True, set(index_structures.INDEXES)))
        self.assertEqual(self.content(), content)
        self.assertEqual(self.search(), words)
        self.assertEqual([row['state'] for row in reply['derived_files']], ['ready'])
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
        again = self.run_command('--apply')
        self.assertEqual((again['applied'], again['absent'], again['bytes_estimated']), (False, 0, 0))

    def test_a_deleted_meaning_reads_no_other_occurrence(self):
        with closing(sqlite3.connect(self.path)) as db:
            index_structures.add(db)
            db.executemany("INSERT INTO src_entity_occurrence(occurrence_id,passage_id,form_id,start_offset,method) VALUES(?,'psg:0','f:0',?,'manual')",
                           [(f'o{number}', number) for number in range(5000)])
            db.execute("DELETE FROM kb_meaning_form WHERE meaning_id='m:5'")
            db.commit()
            db.execute('PRAGMA foreign_keys=ON')
            count, _ = steps(db, "DELETE FROM kb_meaning WHERE meaning_id='m:5'")
            self.assertEqual(db.execute("SELECT count(*) FROM kb_meaning").fetchone()[0], FACTS - 1)
        self.assertLess(count, 2000)

    def test_an_index_that_was_stale_stays_stale(self):
        search_index.build_index(self.path)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO kb_entity(entity_id,kind) VALUES('ex:late','class')")
        self.assertEqual(self.search()[0], 'stale')
        self.assertEqual([row['state'] for row in self.run_command()['derived_files']], ['stale'])
        self.assertEqual([row['state'] for row in self.run_command('--apply')['derived_files']], ['stale'])
        self.assertEqual(self.search()[0], 'stale')

    def test_a_write_after_apply_makes_the_word_index_stale(self):
        search_index.build_index(self.path)
        self.run_command('--apply')
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO kb_entity(entity_id,kind) VALUES('ex:late','class')")
        self.assertEqual(self.search()[0], 'stale')

    def test_the_vector_files_keep_their_marks(self):
        target = vector_index.index_path(self.path)
        rules = target.with_name(target.stem + '-rules.sqlite3')
        target.parent.mkdir(parents=True)
        with closing(sqlite3.connect(self.path)) as db:
            token = search_index._source_token(db)
        rows = {target: [('source', token), ('ready:model:fact:4', token), ('ready:model:passage:4', 'old')], rules: [('source_path', 'x')]}
        for file, values in rows.items():
            with closing(sqlite3.connect(file)) as db, db:
                db.execute('CREATE TABLE vector_state(key TEXT PRIMARY KEY,value TEXT)')
                db.executemany('INSERT INTO vector_state VALUES(?,?)', values)
        reply = self.run_command('--apply')
        self.assertEqual({Path(row['file']): row['state'] for row in reply['derived_files']},
                         {target: 'ready', rules: index_structures.NO_TOKEN})
        with closing(sqlite3.connect(self.path)) as db:
            after = search_index._source_token(db)
        self.assertNotEqual(after, token)
        with closing(sqlite3.connect(target)) as db:
            self.assertEqual(dict(db.execute('SELECT * FROM vector_state')),
                             {'source': after, 'ready:model:fact:4': after, 'ready:model:passage:4': 'old'})

    def test_a_database_with_a_write_ahead_log_leaves_the_word_index_stale(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('PRAGMA journal_mode=WAL')
        search_index.build_index(self.path)
        self.assertIn('write-ahead log', self.run_command()['derived_effect'])
        reply = self.run_command('--apply')
        self.assertIn('write-ahead log', reply['derived_effect'])
        self.assertEqual([row['state'] for row in reply['derived_files']], ['stale'])

    def test_a_write_of_another_program_between_the_two_steps_leaves_the_word_index_stale(self):
        search_index.build_index(self.path)
        add = index_structures.add

        def add_and_write(db):
            result = add(db)
            commit = db.execute

            def execute(sql, *params):
                done = commit(sql, *params)
                if sql == 'COMMIT':
                    with closing(sqlite3.connect(self.path)) as other, other:
                        other.execute("INSERT INTO kb_entity(entity_id,kind) VALUES('ex:other','class')")
                return done
            db.execute = execute
            return result
        with mock.patch.object(index_structures, 'add', add_and_write):
            reply = self.run_command('--apply')
        self.assertIn('another program', reply['derived_effect'])
        self.assertEqual(self.search()[0], 'stale')

    def test_an_error_during_apply_leaves_the_database_unchanged(self):
        before = self.content(), digest(self.path)
        with mock.patch.object(index_structures, 'add', side_effect=sqlite3.OperationalError('disk is full')):
            self.assertIn('disk is full', self.run_command('--apply', code=1))
        self.assertEqual((self.content(), digest(self.path)), before)

    def test_an_equal_index_with_another_name_and_an_absent_table_need_no_index(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('CREATE INDEX own ON kb_fact(passage_id,fact_id)')
            db.execute('CREATE INDEX part ON kb_meaning(entity_id) WHERE definition_mark IS NOT NULL')
            db.execute('DROP TABLE kb_vocabulary_gap')
        states = {row['index']: row for row in self.run_command()['indexes']}
        self.assertEqual((states['kb_fact_passage']['state'], states['kb_fact_passage']['name']), ('present', 'own'))
        self.assertEqual(states['kb_meaning_entity']['state'], 'absent')
        self.assertEqual(states['kb_vocabulary_gap_record']['state'], 'no table')
        self.assertNotIn('kb_vocabulary_gap_record', self.run_command('--apply')['added'])

    def test_the_estimate_is_near_the_bytes_that_the_file_gains(self):
        reply = self.run_command('--apply')
        self.assertLess(abs(reply['bytes_estimated'] - reply['bytes_added']), reply['bytes_added'] * .2)

    def test_statements_and_deletes_read_no_complete_table_after_apply(self):
        cases = {
            'facts of a passage': ('SELECT fact_id FROM kb_fact WHERE passage_id=?', 'psg:7', [('fact:7',)]),
            'names of an entity': ('SELECT f.written_form FROM kb_meaning m JOIN kb_meaning_form mf USING(meaning_id) '
                                   'JOIN kb_lexical_form f USING(form_id) WHERE m.entity_id=?', 'ex:7', [('Name 7',)]),
            'meanings of a name': ('SELECT meaning_id FROM kb_meaning_form WHERE form_id=?', 'f:7', [('m:7',)]),
            'name key': ('SELECT form_id FROM kb_lexical_form WHERE normalized=?', 'name 7', [('f:7',)]),
            'delete of a fact': ('DELETE FROM kb_fact WHERE fact_id=?', 'fact:9', []),
            'delete of a name': ('DELETE FROM kb_lexical_form WHERE form_id=?', f'f:{FACTS}', []),
            'delete of a passage': ('DELETE FROM src_source_passage WHERE passage_id=?', f'psg:{FACTS}', []),
        }
        counts = {}
        for applied in (False, True):
            if applied:
                self.run_command('--apply')
            with closing(sqlite3.connect(self.path)) as db:
                db.execute('PRAGMA foreign_keys=ON')
                db.execute('SELECT count(*) FROM kb_fact').fetchone()      # reads the schema before the first count
                for name, (sql, value, expected) in cases.items():
                    count, rows = steps(db, sql, value)
                    self.assertEqual(rows, expected, name)
                    counts.setdefault(name, []).append(count)
                db.rollback()
        for name, (before, after) in counts.items():
            with self.subTest(statement=name, before=before, after=after):
                self.assertLess(after, 400)
                if name != 'delete of a fact':      # its child table kb_fact_premise is empty here
                    self.assertGreater(before, FACTS)


if __name__ == '__main__':
    unittest.main()
