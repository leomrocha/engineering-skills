"""Helper tests/old_schema.py and the package file list after the change of the readers of the old engineering
database. No test of this module reads a database of the old schema: each fixture lies in a temporary folder."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
import old_schema  # noqa: E402


class OldSchemaHelperTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)

    def runtime(self, files):
        runtime = self.work / 'runtime'
        runtime.mkdir()
        (runtime / 'engineering-package.json').write_text(json.dumps({'version': '0.0.1', 'files': files}))
        return runtime

    def test_given_database_names_only_an_existing_file(self):
        database = old_schema.fixture_database(self.work / 'given.sqlite3')
        self.assertIsNone(old_schema.given_database({}, self.work))
        self.assertIsNone(old_schema.given_database({'KB_TEST_DB': ''}))
        with self.assertRaises(FileNotFoundError):
            old_schema.given_database({'KB_TEST_DB': str(self.work / 'absent.sqlite3')})
        self.assertEqual(old_schema.given_database({'KB_TEST_DB': str(database)}), database.resolve())

    def test_the_database_of_the_checkout_is_the_default(self):
        path = self.work / old_schema.RUNTIME_DATABASE
        old_schema.fixture_database(path)
        self.assertIsNone(old_schema.given_database({}, self.work), 'the file holds other tables')
        db = sqlite3.connect(path)
        db.executescript('CREATE TABLE source_statement (id TEXT); CREATE TABLE resource_revision (id TEXT)')
        db.close()
        before = path.read_bytes()
        self.assertEqual(old_schema.given_database({}, self.work), path.resolve())
        self.assertEqual(path.read_bytes(), before)
        self.assertIsNone(old_schema.given_database({'KB_TEST_DB': ''}, self.work))
        path.write_bytes(b'no database')
        self.assertIsNone(old_schema.given_database({}, self.work))

    def test_fixture_database_holds_the_table_fixture(self):
        path = old_schema.fixture_database(self.work / 'a' / 'fixture.sqlite3')
        with sqlite3.connect(path) as db:
            names = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        db.close()
        self.assertEqual(names, ['fixture'])

    def test_add_runtime_database_copies_the_given_file_and_lists_it_one_time(self):
        source = self.work / 'source.sqlite3'
        with sqlite3.connect(source) as db:
            db.execute('CREATE TABLE source_document (document_id TEXT)')
        db.close()
        runtime = self.runtime(['engineering-package.json'])
        for _ in range(2):
            target = old_schema.add_runtime_database(runtime, source)
        with self.assertRaisesRegex(ValueError, 'one database file'):
            old_schema.add_runtime_database(runtime, old_schema.ROOT / 'kb/schema.sql')
        self.assertEqual(target, runtime / old_schema.RUNTIME_DATABASE)
        self.assertEqual(target.read_bytes(), source.read_bytes())
        files = json.loads((runtime / 'engineering-package.json').read_text())['files']
        self.assertEqual(files, ['engineering-package.json', old_schema.RUNTIME_DATABASE])

    def test_add_runtime_database_writes_the_synthetic_database_by_default(self):
        runtime = self.runtime([])
        target = old_schema.add_runtime_database(runtime)
        with sqlite3.connect(target) as db:
            names = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        db.close()
        self.assertEqual(names, ['fixture'])
        self.assertEqual(json.loads((runtime / 'engineering-package.json').read_text())['files'],
                         [old_schema.RUNTIME_DATABASE])


class OldDatabaseReaderTests(unittest.TestCase):
    def test_package_lists_no_database_of_the_old_schema(self):
        files = json.loads((ROOT / 'engineering-package.json').read_text())['files']
        self.assertNotIn(old_schema.RUNTIME_DATABASE, files)
        self.assertFalse([name for name in files if name.endswith('engineering.sqlite3')])

    def test_tests_name_no_tracked_database_of_the_old_schema(self):
        # A test takes a database of the old schema from old_schema.OLD_SCHEMA_DB, or writes a synthetic database at
        # the runtime path inside a temporary folder. No test names the path of the repository itself.
        listed = subprocess.run(['git', 'ls-files', '*.py'], cwd=ROOT, capture_output=True, text=True)
        if listed.returncode:
            self.skipTest('git ls-files is unavailable: ' + listed.stderr.strip())
        names = [name for name in listed.stdout.splitlines()
                 if name.startswith('tests/') or '/tests/' in name]
        self.assertTrue(names)
        for name in names:
            text = (ROOT / name).read_text(encoding='utf-8')
            with self.subTest(file=name):
                self.assertNotRegex(text, r"\b(ROOT|PKG|PACKAGE)\b[^\n]*engineering\.sqlite3")
                self.assertNotIn("os.environ.get('KB_TEST_DB'" + ',', text)

    def test_package_ships_the_helper_of_the_old_schema(self):
        files = json.loads((ROOT / 'engineering-package.json').read_text())['files']
        self.assertIn('tests/old_schema.py', files)
        with tempfile.TemporaryDirectory() as tmp:
            runtime = old_schema.build_runtime(Path(tmp) / 'build')
            self.assertTrue((runtime / 'tests' / 'old_schema.py').is_file())


if __name__ == '__main__':
    unittest.main()
