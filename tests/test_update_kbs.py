"""Row time columns of kb/row_write.py and the command update-kbs of kb/update_kbs.py."""
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'kb'))
import discovery  # noqa: E402
import ontology  # noqa: E402
import resource_store  # noqa: E402
import row_write  # noqa: E402
import update_kbs  # noqa: E402

UPDATE_KBS = str(ROOT / 'kb' / 'update_kbs.py')
ROW_WRITE = str(ROOT / 'kb' / 'row_write.py')
INSTALLED_AT = '2026-06-01T00:00:00Z'
BEFORE = '2026-01-01T00:00:00.000000Z'
USER_TIME = '2026-06-15T00:00:00.000000Z'
PACKAGE_TIME = '2026-07-01T00:00:00.000000Z'
NOW = '2026-08-01T10:20:30.400000Z'


def document(db, key, title, times):
    row_write.write(db, 'source_document', (key, 'issuer', title), times=times)


def titles(path):
    with sqlite3.connect(path) as db:
        return dict(db.execute('SELECT document_id,title FROM source_document'))


def times(path, key):
    with sqlite3.connect(path) as db:
        return db.execute('SELECT _created_at,_last_updated_at FROM source_document WHERE document_id=?',
                          (key,)).fetchone()


class RowWriteTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.db = ontology.open_db(self.dir / 'kb.sqlite3', 'init')
        self.addCleanup(self.db.close)

    def test_every_table_of_a_new_database_has_the_row_time_columns(self):
        tables = row_write.time_tables(self.db)
        self.assertIn('source_document', tables)
        self.assertIn('kb_meaning', tables)
        for table in tables:
            with self.subTest(table=table):
                names = [name for name in row_write.all_columns(self.db, table) if name != row_write.ERROR_COLUMN]
                self.assertEqual(names[-2:], list(row_write.TIME_COLUMNS))

    def test_insert_sets_both_columns_and_update_sets_the_last_update(self):
        with self.db:
            row_write.write(self.db, 'source_document', ('D', 'issuer', 'one'))
        created, updated = self.db.execute("SELECT _created_at,_last_updated_at FROM source_document").fetchone()
        self.assertEqual(created, updated)
        self.assertRegex(created, r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z$')
        with self.db:
            row_write.write(self.db, 'source_document', changes={'title': 'two'}, where='document_id=?', params=('D',),
                            times=(None, NOW))
        self.assertEqual(self.db.execute("SELECT title,_created_at,_last_updated_at FROM source_document").fetchone(),
                         ('two', created, NOW))

    def test_insert_of_a_query_result_and_delete(self):
        with self.db:
            row_write.write(self.db, 'source_document', select="SELECT 'D',?,'title',NULL", params=('issuer',),
                            times=(BEFORE, BEFORE))
        self.assertEqual(self.db.execute('SELECT * FROM source_document').fetchall(),
                         [('D', 'issuer', 'title', BEFORE, BEFORE, None)])
        with self.db:
            row_write.write(self.db, 'source_document', delete=True, where='document_id=?', params=('D',))
        self.assertIsNone(self.db.execute('SELECT 1 FROM source_document').fetchone())

    def test_ontology_load_writes_row_times(self):
        ontology.load(self.db, dict(entities=[dict(entity_id='ex:A', kind='class')]))
        self.assertIsNotNone(self.db.execute("SELECT _created_at FROM kb_entity WHERE entity_id='ex:A'").fetchone()[0])

    def test_add_time_columns_upgrades_a_database_of_before_the_columns(self):
        path = self.dir / 'old.sqlite3'
        with sqlite3.connect(path) as old:
            old.execute('CREATE TABLE source_document(document_id TEXT PRIMARY KEY,issuer TEXT NOT NULL,title TEXT NOT NULL)')
            old.execute("INSERT INTO source_document VALUES('D','issuer','title')")
        out = subprocess.run([sys.executable, '-B', ROW_WRITE, '--db', str(path), 'add-time-columns'],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout)['changed_tables'], ['source_document'])
        with sqlite3.connect(path) as old:
            self.assertEqual(old.execute('SELECT * FROM source_document').fetchall(), [('D', 'issuer', 'title', None, None)])

    def test_row_write_needs_db(self):
        out = subprocess.run([sys.executable, '-B', ROW_WRITE, 'add-time-columns'], capture_output=True, text=True)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn('--db', out.stderr)

    def test_digests_leave_out_the_row_times(self):
        self.db.executescript((ROOT / 'kb' / 'resources.sql').read_text())
        self.db.execute((ROOT / 'kb' / 'source_representation.sql').read_text())
        with self.db:
            document(self.db, 'D', 'title', (BEFORE, BEFORE))
        first = (ontology.rows_digest(self.db), resource_store.distribution_digest(self.db))
        with self.db:
            self.db.execute('UPDATE source_document SET _last_updated_at=?', (NOW,))
            self.db.execute("UPDATE kb_namespace SET _created_at=?", (NOW,))
        self.assertEqual((ontology.rows_digest(self.db), resource_store.distribution_digest(self.db)), first)

    def test_the_column_of_the_broken_rules_changes_no_load_and_no_digest_while_it_is_empty(self):
        with mock.patch.object(ontology, 'cover_new_tables'):       # the file of a program of before this column
            self.db = ontology.open_db(self.dir / 'earlier.sqlite3', 'init')
        self.addCleanup(self.db.close)
        self.db.executescript((ROOT / 'kb' / 'resources.sql').read_text())
        self.db.execute((ROOT / 'kb' / 'source_representation.sql').read_text())
        with self.db:
            document(self.db, 'D', 'title', None)
            row_write.write(self.db, 'document_edition', ('E', 'D', '1', 'fixture', 'https://example.org/doc'))
        first = resource_store.distribution_digest(self.db)
        for table in ('source_document', 'document_edition', 'kb_entity', 'src_review_gap'):
            self.db.execute(f'ALTER TABLE {table} ADD COLUMN {row_write.ERROR_COLUMN} TEXT')
        rule = ontology.NEW_ENTITY_KIND_CHECK
        self.db.execute('PRAGMA writable_schema=ON')
        changed = self.db.execute("UPDATE sqlite_schema SET sql=replace(sql,?,?) WHERE name='kb_entity' AND instr(sql,?)",
                                  (rule, f'CHECK({row_write.ERROR_COLUMN} IS NOT NULL OR ({rule[6:-1]}))', rule)).rowcount
        self.db.commit()
        self.db.execute('PRAGMA writable_schema=RESET')
        self.assertEqual(changed, 1)
        self.assertEqual(resource_store.distribution_digest(self.db), first)
        gap = dict(gap_key='g', edition_id='E', source_id='S', source_sha256='a' * 64, review_sha256='b' * 64, ordinal=0, finding_json='{}')
        records = dict(entities=[dict(entity_id='ex:A', kind='rdf_property')], review_gaps=[gap])
        self.assertEqual(ontology.load(self.db, records)['inserted'], {'kb_entity': 1, 'src_review_gap': 1})
        with self.db:
            row_write.write(self.db, 'src_review_gap', changes=dict(resolution='page 4'), where="gap_key='g'")
        ontology.load(self.db, records)
        self.assertEqual(self.db.execute('SELECT resolution,check_errors FROM src_review_gap').fetchall(), [('page 4', None)])
        for values in (('D', 'issuer', 'title'), ('D2', 'issuer', 'title'), ('D3', 'issuer', 'title', '[{"column":"title"}]')):
            ontology.insert_legacy(self.db, 'source_document', values)
        self.assertEqual(self.db.execute('SELECT document_id,check_errors FROM source_document ORDER BY 1').fetchall(),
                         [('D', None), ('D2', None), ('D3', '[{"column":"title"}]')])
        with self.db:
            self.db.execute("DELETE FROM source_document WHERE document_id<>'D'")
        self.assertEqual(resource_store.distribution_digest(self.db), first)
        with self.db:
            self.db.execute("UPDATE source_document SET check_errors='[]'")
        self.assertNotEqual(resource_store.distribution_digest(self.db), first)


class PackageTimeTests(unittest.TestCase):
    """Package one has rows of January. The user installs it in March. Package two adds a row of February."""
    MARCH = '2026-03-01T00:00:00Z'
    FEBRUARY = '2026-02-01T00:00:00.000000Z'

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.user, self.package = self.dir / 'user.sqlite3', self.dir / 'package.sqlite3'
        rows = {'D-one': (BEFORE, BEFORE), 'D-deleted': (BEFORE, BEFORE), 'D-february': (self.FEBRUARY,) * 2}
        for path, names in ((self.user, ['D-one']), (self.package, rows)):
            with ontology.open_db(path, 'init') as db:
                for table in row_write.time_tables(db):       # the rows of init have the time of the package
                    db.execute(f'UPDATE {table} SET _created_at=?,_last_updated_at=?', (BEFORE, BEFORE))
                for name in names:
                    document(db, name, 'title', rows[name])
            db.close()

    def test_a_row_between_the_package_and_the_install_enters(self):
        for given, source in ((None, 'derived'), (BEFORE, 'given')):
            with self.subTest(source):
                output = self.dir / f'{source}.sqlite3'
                output.write_bytes(self.user.read_bytes())
                result = update_kbs.update(output, self.package, self.MARCH, now=NOW, package_time=given)
                self.assertEqual(set(titles(output)), {'D-one', 'D-february'})
                self.assertEqual((result['package_time'], result['package_time_source'], result['next_package_time']),
                                 (BEFORE, source, self.FEBRUARY))
                self.assertEqual(result['deleted_by_user'], [dict(table='source_document', key={'document_id': 'D-deleted'})])

    def test_a_second_update_after_an_own_row(self):
        first = update_kbs.update(self.user, self.package, self.MARCH, now='2026-03-10T00:00:00Z')
        with closing(sqlite3.connect(self.user)) as db, db:
            document(db, 'D-own', 'own', ('2026-03-05T00:00:00.000000Z',) * 2)
        with closing(sqlite3.connect(self.package)) as db, db:
            document(db, 'D-late', 'late', ('2026-03-04T00:00:00.000000Z',) * 2)
        result = update_kbs.update(self.user, self.package, first['next_installed_at'], now=NOW, package_time=first['next_package_time'])
        self.assertEqual(set(titles(self.user)), {'D-one', 'D-february', 'D-own', 'D-late'})
        self.assertEqual([row['key']['document_id'] for row in result['deleted_by_user']], ['D-deleted'])

    def test_command_prints_the_keys_and_their_total(self):
        def run(*more):
            return json.loads(subprocess.run([sys.executable, '-B', UPDATE_KBS, '--db', str(self.user), '--package-db',
                                              str(self.package), '--installed-at', self.MARCH, *more], capture_output=True, text=True, check=True).stdout)
        before = self.user.read_bytes()
        for count, shown in (('0', 0), ('1', 1), ('all', 1)):
            result = run('--deleted', count, '--output', str(self.dir / 'other.sqlite3'))
            self.assertEqual((result['written'], result['output'], self.user.read_bytes()), (False, str(self.user), before))
            self.assertFalse((self.dir / 'other.sqlite3').exists())
            self.assertEqual((len(result['deleted_by_user']), result['deleted_by_user_total']), (shown, 1))


class UpdateKbsTests(unittest.TestCase):
    """One user database and one package database with an install at INSTALLED_AT.

    Package rows: D-same (before the install, the same in both), D-new (after the install), D-package (changed by the
    package after the install), D-user (changed by the package and by the user), D-deleted (before the install,
    deleted by the user). User rows: D-same, D-package (no user change), D-user (user change), D-own (user row).
    """

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.user = self.dir / 'user.sqlite3'
        self.package = self.dir / 'package.sqlite3'
        with ontology.open_db(self.package, 'init') as db:
            document(db, 'D-same', 'same', (BEFORE, BEFORE))
            document(db, 'D-new', 'new', (PACKAGE_TIME, PACKAGE_TIME))
            document(db, 'D-package', 'package two', (BEFORE, PACKAGE_TIME))
            document(db, 'D-user', 'package two', (BEFORE, PACKAGE_TIME))
            document(db, 'D-deleted', 'deleted', (BEFORE, BEFORE))
        db.close()
        with ontology.open_db(self.user, 'init') as db:
            document(db, 'D-same', 'same', (BEFORE, BEFORE))
            document(db, 'D-package', 'package one', (BEFORE, BEFORE))
            document(db, 'D-user', 'user change', (BEFORE, USER_TIME))
            document(db, 'D-own', 'own', (USER_TIME, USER_TIME))
        db.close()

    def merge(self):
        return update_kbs.update(self.user, self.package, INSTALLED_AT, now=NOW)

    def test_adds_a_package_row_that_is_new_since_the_install(self):
        result = self.merge()
        self.assertEqual(titles(self.user)['D-new'], 'new')
        self.assertEqual(times(self.user, 'D-new'), (PACKAGE_TIME, PACKAGE_TIME))
        self.assertEqual(result['tables']['source_document']['added'], 1)

    def test_updates_a_row_that_the_user_did_not_change(self):
        result = self.merge()
        self.assertEqual(titles(self.user)['D-package'], 'package two')
        self.assertEqual(times(self.user, 'D-package'), (BEFORE, PACKAGE_TIME))
        self.assertEqual(result['tables']['source_document']['updated'], 1)

    def test_keeps_a_row_that_the_user_changed_and_lists_the_conflict(self):
        result = self.merge()
        self.assertEqual(titles(self.user)['D-user'], 'user change')
        self.assertEqual(result['conflicts'], [dict(table='source_document', key={'document_id': 'D-user'},
                                                    reason='the user changed the row since the install')])
        # The row gets the next install time, so that the next update-kbs reads it as a changed row.
        self.assertEqual(times(self.user, 'D-user'), (BEFORE, '2026-08-01T10:20:31.000000Z'))
        self.assertEqual(result['next_installed_at'], '2026-08-01T10:20:31Z')

    def test_does_not_add_back_a_row_that_the_user_deleted(self):
        result = self.merge()
        self.assertNotIn('D-deleted', titles(self.user))
        self.assertEqual(result['tables']['source_document']['deleted_by_user'], 1)

    def test_deletes_nothing_and_writes_no_second_database(self):
        before = self.package.read_bytes()
        self.merge()
        self.assertEqual(self.package.read_bytes(), before)
        self.assertEqual({path.name for path in self.dir.iterdir()}, {'user.sqlite3', 'package.sqlite3'})
        self.assertEqual(titles(self.user)['D-own'], 'own')
        self.assertEqual(set(titles(self.user)), {'D-same', 'D-new', 'D-package', 'D-user', 'D-own'})

    def test_a_second_update_with_the_next_install_time_keeps_the_result(self):
        result = self.merge()
        with sqlite3.connect(self.user) as db:
            db.execute("DELETE FROM source_document WHERE document_id='D-new'")
        again = update_kbs.update(self.user, self.package, result['next_installed_at'],
                                  now='2026-09-01T00:00:00Z', package_time=result['next_package_time'])
        merged = titles(self.user)
        self.assertNotIn('D-new', merged)
        self.assertEqual(merged['D-user'], 'user change')
        self.assertEqual(again['totals']['added'], 0)
        self.assertEqual(len(again['conflicts']), 1)

    def test_creates_a_package_table_and_adds_the_columns_of_an_earlier_user_database(self):
        with sqlite3.connect(self.user) as db:
            db.execute('DROP TABLE kb_namespace')
        with sqlite3.connect(self.package) as db:
            row_write.write(db, 'kb_namespace', ('ex', 'http://example.org/'), times=(PACKAGE_TIME, PACKAGE_TIME))
        old = self.dir / 'old.sqlite3'
        with sqlite3.connect(old) as db:
            db.execute('CREATE TABLE source_document(document_id TEXT PRIMARY KEY,issuer TEXT NOT NULL,title TEXT NOT NULL)')
            db.execute("INSERT INTO source_document VALUES('D-same','issuer','same')")
        result = update_kbs.update(self.user, self.package, INSTALLED_AT, now=NOW)
        self.assertIn('kb_namespace', result['created'])
        with sqlite3.connect(self.user) as db:
            self.assertIn(('ex', 'http://example.org/'), db.execute('SELECT prefix,iri FROM kb_namespace').fetchall())
        merged = update_kbs.update(old, self.package, INSTALLED_AT, now=NOW)
        self.assertEqual(merged['time_columns_added'], ['source_document'])
        self.assertEqual(titles(old)['D-new'], 'new')

    def test_adds_a_package_column_before_the_package_index_on_it(self):
        with sqlite3.connect(self.package) as db:
            db.execute('ALTER TABLE source_document ADD COLUMN edition TEXT')
            db.execute('CREATE INDEX source_document_edition ON source_document(edition)')
            row_write.write(db, 'source_document', changes={'edition': 'E-1'}, where="document_id='D-new'",
                            times=(PACKAGE_TIME, PACKAGE_TIME))
        result = self.merge()
        self.assertIn('source_document.edition', result['columns_added'])
        self.assertIn('source_document_edition', result['created'])
        with sqlite3.connect(self.user) as db:
            self.assertEqual(db.execute("SELECT edition FROM source_document WHERE document_id='D-new'").fetchone(),
                             ('E-1',))
            self.assertIsNotNone(db.execute("SELECT 1 FROM sqlite_schema WHERE type='index' AND "
                                            "name='source_document_edition'").fetchone())

    def test_keeps_a_changed_user_row_without_row_time_and_lists_the_conflict(self):
        # A user row of a tool before the row time columns: null row times and a content of a user edit.
        with sqlite3.connect(self.user) as db:
            db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('D-old','issuer','user edit')")
            db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('D-old-same','issuer','same')")
        with sqlite3.connect(self.package) as db:
            db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('D-old','issuer','package')")
            db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('D-old-same','issuer','same')")
        result = self.merge()
        merged = titles(self.user)
        self.assertEqual((merged['D-old'], merged['D-old-same']), ('user edit', 'same'))
        self.assertIn(dict(table='source_document', key={'document_id': 'D-old'},
                           reason='the user row has no row time (_last_updated_at is null), and its content differs '
                                  'from the package row'), result['conflicts'])
        self.assertNotIn('D-old-same', [c['key']['document_id'] for c in result['conflicts']])
        self.assertEqual((result['tables']['source_document']['updated'],
                          result['tables']['source_document']['kept']), (1, 2))

    def test_upgrades_the_marks_of_an_earlier_ontology_layer(self):
        """A user layer with kb_meaning.definition_status: one meaning 'pointer' with the definition '', one meaning
        'defined'. The merge gives the column definition_mark with its foreign key and the mark of the case
        definition_missing."""
        script = (ROOT / 'kb' / 'ontology.sql').read_text()
        with sqlite3.connect(self.user) as db:
            db.execute("INSERT INTO kb_domain(domain_id,label) VALUES('general','General')")
            db.execute("INSERT INTO kb_entity(entity_id,kind) VALUES('ex:Term','class'),('obo:IAO_0000123','individual')")
            for meaning_id, definition in (('mP', ''), ('mD', 'A defined term.')):
                db.execute('INSERT INTO kb_meaning(meaning_id,entity_id,domain_id,definition,authority,reference_title,'
                           "reference_uri,reference_edition,reference_locator) VALUES(?,'ex:Term','general',?,"
                           "'general_reference','t','http://example.org/t','1','S1')", (meaning_id, definition))
            for name in ontology.VIEW_NAME.findall(script):
                db.execute(f'DROP VIEW IF EXISTS {name}')
            db.execute('ALTER TABLE kb_meaning DROP COLUMN definition_mark')
            db.execute("ALTER TABLE kb_meaning ADD COLUMN definition_status TEXT NOT NULL DEFAULT 'defined' "
                       "CHECK(definition_status IN ('defined','pointer'))")
            db.execute("UPDATE kb_meaning SET definition_status='pointer' WHERE definition=''")
            db.execute("CREATE VIEW pointer_meaning AS SELECT * FROM kb_meaning WHERE definition_status='pointer'")
        result = self.merge()
        self.assertTrue(result.get('marks_upgrade'))
        with sqlite3.connect(self.user) as db:
            self.assertNotIn('definition_status', [r[1] for r in db.execute('PRAGMA table_info(kb_meaning)')])
            self.assertIn(('kb_entity', 'definition_mark'),
                          [(r[2], r[3]) for r in db.execute('PRAGMA foreign_key_list(kb_meaning)')])
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_schema WHERE name='pointer_meaning'").fetchone())
            self.assertEqual(dict(db.execute('SELECT meaning_id,definition_mark FROM kb_meaning')),
                             {'mP': 'obo:IAO_0000123', 'mD': None})
        again = update_kbs.update(self.user, self.package, result['next_installed_at'],
                                  now='2026-09-01T00:00:00Z')
        self.assertNotIn('marks_upgrade', again)

    def test_merges_the_discovery_tables_which_have_no_row_times(self):
        def source(path, *rows):
            with closing(sqlite3.connect(path)) as db, db:
                db.executemany("INSERT INTO discovery_source(source_id,edition_id,source_kind,title,discovery_status,text_status,"
                               "ocr_status,updated_at) VALUES(?,'e','pdf',?,'found','none','none','2026-01-01')", rows)
        for path in (self.user, self.package):
            with closing(sqlite3.connect(path)) as db, db:
                discovery._install_schema(db)
        source(self.user, ('S-same', 'same'), ('S-user', 'user title'), ('S-own', 'own'))
        source(self.package, ('S-same', 'same'), ('S-user', 'package title'), ('S-new', 'new'))
        result = self.merge()
        with closing(sqlite3.connect(self.user)) as db:
            self.assertEqual(dict(db.execute('SELECT source_id,title FROM discovery_source')),
                             {'S-same': 'same', 'S-user': 'user title', 'S-own': 'own', 'S-new': 'new'})
        counts = result['tables']['discovery_source']
        self.assertEqual((counts['added'], counts['kept'], counts['deleted_by_user']), (1, 1, 0))
        self.assertIn('S-user', str(result['conflicts']))

    def test_command_needs_db_and_writes_the_merge(self):
        out = subprocess.run([sys.executable, '-B', UPDATE_KBS, '--package-db', str(self.package), '--installed-at',
                              INSTALLED_AT], capture_output=True, text=True)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn('--db', out.stderr)
        out = subprocess.run([sys.executable, '-B', UPDATE_KBS, '--db', str(self.user), '--package-db', str(self.package),
                              '--installed-at', INSTALLED_AT], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        result = json.loads(out.stdout)
        self.assertEqual(result['output'], str(self.user))
        self.assertEqual((result['totals']['added'], result['totals']['updated'], len(result['conflicts'])), (1, 1, 1))
        self.assertEqual(titles(self.user)['D-new'], 'new')

    def test_another_output_writes_no_database(self):
        before, other = self.user.read_bytes(), self.dir / 'merged.sqlite3'
        out = subprocess.run([sys.executable, '-B', UPDATE_KBS, '--db', str(self.user), '--package-db', str(self.package),
                              '--installed-at', INSTALLED_AT, '--output', str(other)], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        result = json.loads(out.stdout)
        self.assertEqual((result['written'], result['output'], result['totals']['added']), (False, str(self.user), 1))
        self.assertEqual((self.user.read_bytes(), other.exists()), (before, False))


if __name__ == '__main__':
    unittest.main()
