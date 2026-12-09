"""open_db of kb/ontology.py: modes, marker, load and update rows, overwrite archive, required --db."""
import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'kb'))
import ontology  # noqa: E402

ONTOLOGY_PY = str(ROOT / 'kb' / 'ontology.py')
P = 'psg:t1'


def records(definition='first'):
    return dict(entities=[dict(entity_id='ex:A', kind='class')],
                meanings=[dict(meaning_id='mA', entity_id='ex:A', domain_id='general', authority='domain_passage',
                               definition=definition, passage_id=P)])


def seed_passage(db):
    with db:
        db.execute("INSERT INTO source_document VALUES('D','t','T')")
        db.execute("INSERT INTO document_edition VALUES('E','D','1','t','u')")
        db.execute("INSERT INTO document_section VALUES('S','E','s')")
        db.execute("INSERT INTO src_source_passage(passage_id,section_id,ordinal,locator) VALUES(?,?,?,?)",
                   (P, 'S', 0, 'l'))


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class OpenDbTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.path = self.dir / 'kb.sqlite3'

    def make(self):
        db = ontology.open_db(self.path, 'init')
        seed_passage(db)
        db.close()

    def rows(self):
        with sqlite3.connect(self.path) as db:
            return [db.execute(f'SELECT * FROM {t} ORDER BY 1').fetchall()
                    for t in ('kb_entity', 'kb_meaning', 'kb_fact', 'kb_namespace')]

    def test_every_command_without_db_fails(self):
        out = subprocess.run([sys.executable, '-B', ONTOLOGY_PY, 'counts'], capture_output=True, text=True)
        self.assertEqual(out.returncode, 2)
        self.assertIn('--db', out.stderr)
        out = subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'rdfimport.py'), 'write', 'x.ttl', 'S'],
                             capture_output=True, text=True)
        self.assertNotEqual(out.returncode, 0)

    def test_init_writes_the_marker_and_refuses_an_existing_file(self):
        self.make()
        with sqlite3.connect(self.path) as db:
            meta = dict(db.execute('SELECT key,value FROM kb_meta'))
        self.assertEqual(meta, dict(kind='ontology', schema_digest=digest(ROOT / 'kb' / 'ontology.sql')))
        with self.assertRaises(ValueError):
            ontology.open_db(self.path, 'init')

    def test_foreign_keys_are_on(self):
        self.make()
        for mode in ('load', 'update', 'read'):
            with self.subTest(mode=mode):
                db = ontology.open_db(self.path, mode)
                self.assertEqual(db.execute('PRAGMA foreign_keys').fetchone()[0], 1)
                db.close()

    def test_an_empty_sqlite_file_without_the_marker_is_refused(self):
        sqlite3.connect(self.path).close()
        for mode in ('load', 'update', 'overwrite', 'read'):
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, 'kb_meta'):
                ontology.open_db(self.path, mode, self.dir / 'archive')
        self.assertEqual(self.path.stat().st_size, 0)

    def test_a_file_with_another_marker_is_refused(self):
        with sqlite3.connect(self.path) as db:
            db.execute('CREATE TABLE kb_meta(key TEXT PRIMARY KEY, value TEXT)')
            db.execute("INSERT INTO kb_meta VALUES('kind','other')")
        with self.assertRaisesRegex(ValueError, 'kb_meta'):
            ontology.open_db(self.path, 'load')

    def test_two_load_runs_give_the_same_rows(self):
        self.make()
        db = ontology.open_db(self.path, 'load')
        first = ontology.load(db, records())
        db.close()
        rows = self.rows()
        db = ontology.open_db(self.path, 'load')
        second = ontology.load(db, records())
        db.close()
        self.assertEqual(first['inserted']['kb_entity'], 1)
        self.assertEqual(second['inserted'], {})
        self.assertEqual(second['skipped']['kb_entity'], 1)
        self.assertEqual(second['skipped']['kb_meaning'], 1)
        self.assertEqual(self.rows(), rows)

    def test_load_skips_a_changed_row_and_update_changes_it(self):
        self.make()
        db = ontology.open_db(self.path, 'load')
        ontology.load(db, records('first'))
        result = ontology.load(db, records('second'))
        db.close()
        self.assertEqual(result['skipped']['kb_meaning'], 1)
        self.assertEqual(self.rows()[1][0][3], 'first')
        db = ontology.open_db(self.path, 'update')
        ontology.load(db, records('second'))
        db.close()
        self.assertEqual(self.rows()[1][0][3], 'second')

    def test_update_without_the_parameter_changes_nothing(self):
        self.make()
        data = self.dir / 'a.json'
        data.write_text(json.dumps(records('first')))
        base = [sys.executable, '-B', ONTOLOGY_PY, '--db', str(self.path)]
        self.assertEqual(subprocess.run(base + ['load', str(data)], capture_output=True, text=True).returncode, 0)
        before = self.rows()
        data.write_text(json.dumps(records('changed')))
        done = subprocess.run(base + ['load', str(data)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)['skipped']['kb_meaning'], 1)
        self.assertEqual(self.rows(), before)
        done = subprocess.run(base + ['--update', 'load', str(data)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.rows()[1][0][3], 'changed')

    def test_overwrite_leaves_an_archive_copy_with_the_same_digest(self):
        self.make()
        before = digest(self.path)
        archive = self.dir / 'archive'
        db = ontology.open_db(self.path, 'overwrite', archive)
        db.close()
        copies = list(archive.glob('kb.*.sqlite3'))
        self.assertEqual(len(copies), 1)
        self.assertEqual(digest(copies[0]), before)
        self.assertEqual(copies[0].name, f'kb.{before[:12]}.sqlite3')
        self.assertNotEqual(digest(self.path), before)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT value FROM kb_meta WHERE key='kind'").fetchone()[0], 'ontology')
            self.assertEqual(db.execute('SELECT count(*) FROM source_document').fetchone()[0], 0)

    def test_overwrite_needs_an_archive_folder(self):
        self.make()
        before = digest(self.path)
        with self.assertRaises(ValueError):
            ontology.open_db(self.path, 'overwrite')
        self.assertEqual(digest(self.path), before)

    def test_the_engineering_database_opens_in_no_write_mode(self):
        for mode in ('load', 'update', 'overwrite', 'init'):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                ontology.open_db(ontology.ENGINEERING_DB, mode, self.dir / 'archive')

    def test_the_init_command_creates_the_file_and_refuses_an_existing_one(self):
        base = [sys.executable, '-B', ONTOLOGY_PY, '--db', str(self.path)]
        self.assertEqual(subprocess.run(base + ['init'], capture_output=True, text=True).returncode, 0)
        done = subprocess.run(base + ['init'], capture_output=True, text=True)
        self.assertEqual(done.returncode, 2)
        done = subprocess.run(base + ['--overwrite', '--archive', str(self.dir / 'a'), 'init'], capture_output=True,
                              text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(list((self.dir / 'a').glob('*.sqlite3'))), 1)


if __name__ == '__main__':
    unittest.main()
