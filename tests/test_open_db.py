"""open_db of kb/ontology.py: modes, load and update rows, overwrite of the one file, required --db."""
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
        db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('D','t','T')")
        db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES('E','D','1','t','u')")
        db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('S','E','s')")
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
        db.execute("INSERT INTO kb_domain(domain_id,label,parent_domain_id,subject_id) VALUES('general','General',NULL,NULL)")
        seed_passage(db)
        db.close()

    def test_read_mode_keeps_persistent_database_read_only_and_allows_temporary_work(self):
        self.make()
        db = ontology.open_db(self.path, 'read')
        self.addCleanup(db.close)
        self.assertEqual(db.execute('PRAGMA query_only').fetchone()[0], 0)
        self.assertFalse(db.in_transaction)
        db.execute('CREATE TEMP TABLE read_only_work(value TEXT)')
        db.execute("INSERT INTO read_only_work VALUES('temporary')")
        self.assertEqual(db.execute('SELECT value FROM read_only_work').fetchone()[0], 'temporary')
        with self.assertRaisesRegex(sqlite3.OperationalError, 'readonly'):
            db.execute("UPDATE kb_domain SET label='changed' WHERE domain_id='general'")

    def test_explicit_wal_option_applies_only_to_writer_commands(self):
        command = [sys.executable, '-B', ONTOLOGY_PY, '--db', self.path, '--wal', 'init']
        created = subprocess.run(list(map(str, command)), capture_output=True, text=True)
        self.assertEqual(created.returncode, 0, created.stderr)
        with sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True) as db:
            self.assertEqual(db.execute('PRAGMA journal_mode').fetchone()[0].casefold(), 'wal')
        read = subprocess.run([sys.executable, '-B', ONTOLOGY_PY, '--db', self.path, '--wal', 'counts'],
                              capture_output=True, text=True)
        self.assertNotEqual(read.returncode, 0)
        self.assertIn('--wal applies only to a write command', read.stderr)
        with sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True) as db:
            self.assertEqual(db.execute('PRAGMA journal_mode').fetchone()[0].casefold(), 'wal')

    def rows(self):
        with sqlite3.connect(self.path) as db:
            return [db.execute(f'SELECT * FROM {t} ORDER BY 1').fetchall()
                    for t in ('kb_entity', 'kb_meaning', 'kb_fact', 'kb_namespace')]

    def test_every_command_without_db_fails(self):
        """Each command that needs --db stops without it and names --db on stderr. knowledge.py and catalog.py:
        every command."""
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
            [kb / 'knowledge.py', 'search', 'x'],
            [kb / 'knowledge.py', 'navigate', 'x'],
            [kb / 'knowledge.py', 'infer', 'x.json'],
            [kb / 'catalog.py', 'find', 'x'],
            [kb / 'catalog.py', 'links', 'x'],
            [kb / 'catalog.py', 'jsonl'],
            [kb / 'catalog.py', 'triples'],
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

    def test_overwrite_load_with_a_refused_record_leaves_the_file_unchanged(self):
        self.make()
        before = digest(self.path)
        refused = self.dir / 'refused.json'
        refused.write_text(json.dumps(dict(triage_rules=[])))
        done = self.overwrite_load(refused)
        self.assertEqual(done.returncode, 2)
        self.assertIn('wrote nothing', done.stderr)
        self.assertEqual(digest(self.path), before)
        self.assertEqual({path.name for path in self.dir.iterdir()}, {self.path.name, 'refused.json'})

    def test_overwrite_load_with_a_good_file_replaces_the_content(self):
        self.make()
        good = self.dir / 'good.json'
        good.write_text(json.dumps(dict(namespaces=dict(ex='http://ex.example/'))))
        done = self.overwrite_load(good)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertGreater(json.loads(done.stdout)['replaced_rows']['source_document'], 0)
        self.assertEqual({path.name for path in self.dir.iterdir()}, {self.path.name, 'good.json'})
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT iri FROM kb_namespace WHERE prefix='ex'").fetchone()[0],
                             'http://ex.example/')
            self.assertEqual(db.execute('SELECT count(*) FROM source_document').fetchone()[0], 0)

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

    def test_migrate_adds_the_general_domain_for_a_term_alias_without_subject(self):
        import owl2rl
        import relational
        seed = owl2rl.source_seed()
        seed['evidence'].append(dict(
            id='TEST-ALIAS-S1', issuer='Org', title='Guide', revision='1', type='method guide',
            url='https://org.example/guide', scope='test', limits='test fixture', status='active',
            acquisition='local reading', statement_kind='recommendation', locator='Section 1',
            claim='A term alias without a subject.'))
        db = sqlite3.connect(':memory:')
        db.execute('PRAGMA foreign_keys=ON')
        relational.build(db, seed)
        section = db.execute("SELECT section_id FROM source_statement WHERE statement_id='TEST-ALIAS-S1'").fetchone()[0]
        with db:
            db.execute('INSERT INTO term_alias(label,language,statement_id,source_section_id) VALUES (?,?,?,?)', ('alias', 'en', 'TEST-ALIAS-S1', section))
        ontology.migrate(db)
        self.assertEqual(db.execute("SELECT domain_id FROM kb_meaning WHERE meaning_id='mng:TEST-ALIAS-S1'").fetchone(),
                         ('general',))
        self.assertEqual(db.execute("SELECT count(*) FROM kb_domain WHERE domain_id='general'").fetchone()[0], 1)

    def test_init_refuses_an_existing_file(self):
        self.make()
        with self.assertRaises(ValueError):
            ontology.open_db(self.path, 'init')

    def test_foreign_keys_are_on(self):
        self.make()
        for mode in ('load', 'update', 'read'):
            with self.subTest(mode=mode):
                db = ontology.open_db(self.path, mode)
                self.assertEqual(db.execute('PRAGMA foreign_keys').fetchone()[0], 1)
                db.close()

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

    def test_overwrite_keeps_each_replaced_row_in_the_one_file(self):
        self.make()
        before = digest(self.path)
        with sqlite3.connect(self.path) as db:
            titles = db.execute('SELECT document_id,title FROM source_document').fetchall()
        db.close()
        db = ontology.open_db(self.path, 'overwrite', self.dir / 'archive')
        db.end_whole()
        db.close()
        self.assertEqual([path.name for path in self.dir.iterdir()], [self.path.name])
        self.assertNotEqual(digest(self.path), before)
        with sqlite3.connect(self.path) as db:
            kept = db.execute("SELECT record,source_sha256 FROM hist_replaced_row WHERE table_name='source_document'").fetchall()
            self.assertEqual([(row['document_id'], row['title']) for row in (json.loads(text) for text, _ in kept)], titles)
            self.assertEqual({found for _, found in kept}, {before})
            self.assertEqual(db.execute('SELECT domain_id FROM kb_domain').fetchall(), [])
            self.assertEqual(db.execute('SELECT count(*) FROM source_document').fetchone()[0], 0)

    def test_an_overwrite_that_ends_before_its_last_step_changes_nothing(self):
        self.make()
        before = digest(self.path)
        ontology.open_db(self.path, 'overwrite').close()
        self.assertEqual(digest(self.path), before)

    def test_the_init_command_creates_the_file_and_refuses_an_existing_one(self):
        base = [sys.executable, '-B', ONTOLOGY_PY, '--db', str(self.path)]
        self.assertEqual(subprocess.run(base + ['init'], capture_output=True, text=True).returncode, 0)
        done = subprocess.run(base + ['init'], capture_output=True, text=True)
        self.assertEqual(done.returncode, 2)
        done = subprocess.run(base + ['--overwrite', '--archive', str(self.dir / 'a'), 'init'], capture_output=True,
                              text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([path.name for path in self.dir.iterdir()], [self.path.name])


if __name__ == '__main__':
    unittest.main()
