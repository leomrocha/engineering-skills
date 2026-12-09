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
        """Each command that needs --db stops without it and names --db on stderr. knowledge.py and catalog.py:
        the write commands."""
        kb = ROOT / 'kb'
        commands = [
            [kb / 'ontology.py', 'counts'],
            [kb / 'ontology.py', 'load', 'x.json'],
            [kb / 'ontology.py', 'gate', '--out', self.dir / 'gate'],
            [kb / 'rdfimport.py', 'write', 'x.ttl', 'S'],
            [kb / 'load_sources.py', '--sources', self.dir, '--out', self.dir],
            [kb / 'benchmark.py', 'run', '--out', self.dir / 'bench'],
            [kb / 'passages.py', 'quote-check', 'x.html', '--map', 'm.json'],
            [kb / 'passages.py', 'support', 'x.html', '--map', 'm.json'],
            [kb / 'passages.py', 'find', 'x.html', '--map', 'm.json'],
            [kb / 'knowledge.py', 'build', '--seed', kb / 'seed.json'],
            [kb / 'knowledge.py', 'migrate-03', 'old.sqlite3'],
            [kb / 'catalog.py', 'restore', 'x.jsonl'],
            [kb / 'catalog.py', 'reindex'],
        ]
        for command in commands:
            with self.subTest(command=' '.join(str(c) for c in command[:2])):
                out = subprocess.run([sys.executable, '-B', *map(str, command)], capture_output=True, text=True,
                                     cwd=self.dir)
                self.assertNotEqual(out.returncode, 0)
                self.assertIn('--db', out.stderr)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), [])

    def meaning(self):
        with sqlite3.connect(self.path) as db:
            return db.execute('SELECT valid_until,definition FROM kb_meaning').fetchone()

    def entity(self):
        with sqlite3.connect(self.path) as db:
            return db.execute('SELECT status,valid_until FROM kb_entity').fetchone()

    def summary(self):
        with sqlite3.connect(self.path) as db:
            return db.execute('SELECT summary FROM src_source_passage').fetchone()[0]

    def filled(self):
        data = records()
        data['meanings'][0]['valid_until'] = '2026-01-01'
        data['entities'][0].update(status='deprecated', valid_until='2026-01-01')
        data['passages'] = [dict(passage_id=P, section_id='S', locator='l', summary='sum')]
        return data

    def test_load_fills_the_null_columns_and_counts_no_skip_for_a_filled_row(self):
        self.make()
        db = ontology.open_db(self.path, 'load')
        ontology.load(db, records())
        result = ontology.load(db, self.filled())
        db.close()
        self.assertEqual(self.meaning(), ('2026-01-01', 'first'))
        self.assertEqual(self.entity(), ('deprecated', '2026-01-01'))
        self.assertEqual(self.summary(), 'sum')
        self.assertEqual(result['skipped'], {})
        db = ontology.open_db(self.path, 'load')
        again = ontology.load(db, self.filled())
        db.close()
        self.assertEqual(again['skipped'], dict(kb_meaning=1, kb_entity=1, src_source_passage=1))

    def test_load_keeps_a_filled_column_and_a_deprecated_status(self):
        self.make()
        db = ontology.open_db(self.path, 'load')
        ontology.load(db, self.filled())
        other = self.filled()
        other['meanings'][0]['valid_until'] = '2027-01-01'
        other['entities'][0]['status'] = 'active'
        other['passages'][0]['summary'] = 'other'
        result = ontology.load(db, other)
        db.close()
        self.assertEqual(self.meaning(), ('2026-01-01', 'first'))
        self.assertEqual(self.entity(), ('deprecated', '2026-01-01'))
        self.assertEqual(self.summary(), 'sum')
        self.assertEqual(result['skipped'], dict(kb_meaning=1, kb_entity=1, src_source_passage=1))

    def test_update_keeps_the_values_that_the_record_does_not_give(self):
        self.make()
        db = ontology.open_db(self.path, 'load')
        ontology.load(db, self.filled())
        db.close()
        db = ontology.open_db(self.path, 'update')
        data = records('second')
        data['passages'] = [dict(passage_id=P, section_id='S', locator='l2')]
        ontology.load(db, data)
        db.close()
        self.assertEqual(self.meaning(), ('2026-01-01', 'second'))
        self.assertEqual(self.entity(), ('deprecated', '2026-01-01'))
        self.assertEqual(self.summary(), 'sum')
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute('SELECT locator FROM src_source_passage').fetchone()[0], 'l2')

    def test_update_writes_a_status_that_the_record_gives(self):
        self.make()
        db = ontology.open_db(self.path, 'load')
        ontology.load(db, self.filled())
        db.close()
        db = ontology.open_db(self.path, 'update')
        data = records()
        data['entities'][0]['status'] = 'active'
        ontology.load(db, data)
        db.close()
        self.assertEqual(self.entity()[0], 'active')

    def overwrite_load(self, file):
        return subprocess.run([sys.executable, '-B', ONTOLOGY_PY, '--db', str(self.path), '--overwrite', '--archive',
                               str(self.dir / 'archive'), 'load', str(file)], capture_output=True, text=True)

    def test_overwrite_load_with_a_missing_or_wrong_file_keeps_the_database(self):
        self.make()
        before = digest(self.path)
        bad = self.dir / 'bad.json'
        bad.write_text('{"entities": [')
        for file in (self.dir / 'missing.json', bad):
            with self.subTest(file=file.name):
                done = self.overwrite_load(file)
                self.assertEqual(done.returncode, 2)
                self.assertEqual(digest(self.path), before)
                self.assertFalse((self.dir / 'archive').exists())

    def test_overwrite_load_with_a_refused_record_restores_the_archive_copy(self):
        self.make()
        before = digest(self.path)
        refused = self.dir / 'refused.json'
        refused.write_text(json.dumps(dict(triage_rules=[])))
        done = self.overwrite_load(refused)
        self.assertEqual(done.returncode, 2)
        self.assertIn(f'kb.{before[:12]}.sqlite3', done.stderr)
        self.assertEqual(digest(self.path), before)
        self.assertEqual(digest(self.dir / 'archive' / f'kb.{before[:12]}.sqlite3'), before)

    def test_overwrite_load_with_a_good_file_loads_into_a_new_database(self):
        self.make()
        good = self.dir / 'good.json'
        good.write_text(json.dumps(dict(namespaces=dict(ex='http://ex.example/'))))
        done = self.overwrite_load(good)
        self.assertEqual(done.returncode, 0, done.stderr)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT iri FROM kb_namespace WHERE prefix='ex'").fetchone()[0],
                             'http://ex.example/')
            self.assertEqual(db.execute('SELECT count(*) FROM source_document').fetchone()[0], 0)

    def test_open_db_reports_another_schema_digest(self):
        self.make()
        db = ontology.open_db(self.path, 'read')
        self.assertIsNone(db.schema_digest_differs)
        db.close()
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE kb_meta SET value='old' WHERE key='schema_digest'")
        done = subprocess.run([sys.executable, '-B', ONTOLOGY_PY, '--db', str(self.path), 'counts'],
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        line = json.loads(done.stderr.splitlines()[0])['schema_digest']
        self.assertEqual((line['stored'], line['current']), ('old', digest(ROOT / 'kb' / 'ontology.sql')))

    def test_passages_commands_refuse_a_file_without_the_marker(self):
        plain = self.dir / 'plain.sqlite3'
        sqlite3.connect(plain).close()
        source, mapping = self.dir / 'x.html', self.dir / 'm.json'
        source.write_text('<html><body><h1 id="a">A</h1><p>text</p></body></html>')
        mapping.write_text('{}')
        for command in ('quote-check', 'support'):
            with self.subTest(command=command):
                done = subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'passages.py'), command, str(source),
                                       '--db', str(plain), '--map', str(mapping)], capture_output=True, text=True)
                self.assertEqual(done.returncode, 2)
                self.assertIn('kb_meta', done.stderr)

    def test_terms_without_db_reads_the_checks_file(self):
        source, checks = self.dir / 'x.html', self.dir / 'checks.json'
        source.write_text('<html><body><h1 id="a">A</h1><p>text</p></body></html>')
        checks.write_text(json.dumps(dict(as_of='2026-01-01', terms=dict(min_count=7))))
        base = [sys.executable, '-B', str(ROOT / 'kb' / 'passages.py')]
        done = subprocess.run(base + ['--checks', str(checks), 'terms', str(source)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        options = json.loads(done.stderr.splitlines()[-1])['options']
        self.assertEqual(options, dict(status='STANDARD', checks_file=str(checks.resolve()), values=dict(min_count=7),
                                       nonstandard={}))
        done = subprocess.run(base + ['terms', str(source)], capture_output=True, text=True)
        options = json.loads(done.stderr.splitlines()[-1])['options']
        self.assertEqual((options['status'], options['checks_file']),
                         ('STANDARD', str(ROOT / 'kb' / 'checks.json')))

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
