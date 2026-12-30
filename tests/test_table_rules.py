"""Rules of the tables of a knowledge base file and the reason of a row that breaks one (kb/table_rules.py)."""
from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'kb'), str(ROOT / 'tests')]
import ingestion  # noqa: E402
import merge_kbs  # noqa: E402
import ontology  # noqa: E402
import relational  # noqa: E402
import resource_store  # noqa: E402
import table_rules  # noqa: E402
import update_kbs  # noqa: E402
from row_write import ERROR_COLUMN, TIME_COLUMN_EXCLUDED_TABLES, TIME_COLUMNS, all_columns, time_tables, write  # noqa: E402
from test_merge_kbs import build  # noqa: E402

LIST = "object_kind IN ('entity','literal')"
FACT = dict(fact_id='f1', subject='a:x', predicate='a:is', object='a:y', object_kind='entity', origin='asserted', passage_id='p-1')


def add_column(path):
    """Give each table of a file ERROR_COLUMN and the rules that accept a row with a reason."""
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        return table_rules.add_error_column(db, [t for t in time_tables(db) if t not in TIME_COLUMN_EXCLUDED_TABLES])


def store(db, table, *entries, **values):
    """Write one row and its reasons."""
    if entries:
        values[ERROR_COLUMN] = table_rules.error_text(entries)
    write(db, table, list(values.values()), columns=list(values))


class RuleTextTests(unittest.TestCase):
    def test_the_rules_of_each_schema_file_accept_a_row_with_a_reason(self):
        for name in ('schema.sql', 'ontology.sql', 'resources.sql', 'media_reference.sql'):
            with self.subTest(name), closing(sqlite3.connect(':memory:')) as db:
                db.executescript((ROOT / 'kb' / name).read_text())
                tables, earlier = time_tables(db), {}
                for table in tables:
                    earlier[table], = db.execute("SELECT sql FROM sqlite_schema WHERE type='table' AND name=?", (table,)).fetchone()
                    self.assertEqual([c for *_, c in table_rules.declarations(earlier[table]) if c], all_columns(db, table))
                self.assertTrue(table_rules.add_error_column(db, tables))
                self.assertEqual(table_rules.add_error_column(db, tables), [])
                for table in tables:
                    needed = [r[1] for r in db.execute(f'PRAGMA table_info({table})') if r[3] and not r[5]]
                    self.assertEqual(needed, [], table)

    def test_quotes_comments_and_brackets_stay_part_of_their_rule(self):
        sql = """CREATE TABLE t(id TEXT PRIMARY KEY NOT NULL, -- the key, NOT NULL and CHECK(x)
            "a b" TEXT NOT NULL DEFAULT 'it''s (one)', word TEXT CHECK(word IN ('a)','b,c')) /* NOT NULL, */,
            data TEXT NOT NULL CHECK(json_valid(data)), CONSTRAINT both CHECK((word IS NOT NULL)+(data IS NOT NULL)=1))"""
        self.assertEqual([c for *_, c in table_rules.declarations(sql)], ['id', 'a b', 'word', 'data', ''])
        self.assertEqual([rule for *_, rule in table_rules.rules(sql)],
                         ["word IN ('a)','b,c')", 'json_valid(data)', '(word IS NOT NULL)+(data IS NOT NULL)=1'])
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute(sql)
            self.assertEqual(table_rules.add_error_column(db, ['t']), ['t'])
            changed, = db.execute("SELECT sql FROM sqlite_schema WHERE name='t'").fetchone()
            self.assertIn('id TEXT PRIMARY KEY NOT NULL,', changed)
            self.assertIn('CHECK(json_valid(data))', changed)
            store(db, 't', ('a b', 'NOT NULL', None, 'absent'), ('data', 'json_valid(data)', '{bad', 'damaged'), id='1',
                  **{'"a b"': None}, word='a)')
            with self.assertRaisesRegex(sqlite3.IntegrityError, 'json_valid'):
                store(db, 't', ('data', 'json_valid(data)', '{bad', 'damaged'), id='2', data='{bad again')

    def test_an_error_in_the_new_text_leaves_the_table(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('CREATE TABLE t(a TEXT)')
            with self.assertRaises(sqlite3.OperationalError):
                table_rules.change_texts(db, dict(t='CREATE TABLE t(a TEXT'))
            db.execute("INSERT INTO t VALUES('x')")


class RowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.earlier, self.changed = self.dir / 'earlier.sqlite3', self.dir / 'changed.sqlite3'
        build(self.earlier, 'p-1', dict(entities=[dict(entity_id='a:x', kind='class')]))
        shutil.copyfile(self.earlier, self.changed)
        self.assertIn('kb_fact', add_column(self.changed))

    def open(self, path):
        db = sqlite3.connect(path)
        self.addCleanup(db.close)
        db.execute('PRAGMA foreign_keys=ON')
        return db

    def test_a_wrong_row_enters_with_the_reason_of_each_broken_rule_only(self):
        db = self.open(self.changed)
        refused = lambda *entries, **values: self.assertRaises(sqlite3.IntegrityError, store, db, 'kb_fact', *entries, **values)
        wrong = ('object_kind', LIST, 'thing', 'unknown word')
        store(db, 'kb_fact', **FACT)
        refused(**{**FACT, 'fact_id': 'f2', 'object_kind': 'thing'})
        refused(('subject', 'NOT NULL', None, 'a reason for another column'), **{**FACT, 'fact_id': 'f2', 'object_kind': 'thing'})
        store(db, 'kb_fact', wrong, **{**FACT, 'fact_id': 'f2', 'object': 'a:z', 'object_kind': 'thing'})
        # The reason of one column permits no second error.
        refused(wrong, **{**FACT, 'fact_id': 'f3', 'object': 'a:w', 'object_kind': 'thing', 'subject': None})
        store(db, 'kb_fact', wrong, ('subject', 'NOT NULL', None, 'absent in the source'),
              **{**FACT, 'fact_id': 'f3', 'object': 'a:w', 'object_kind': 'thing', 'subject': None})
        # A rule of the complete table has an empty column name.
        refused(**{**FACT, 'fact_id': 'f4', 'object': 'a:v', 'passage_id': None})
        store(db, 'kb_fact', ('', 'origin with passage_id', None, 'the source names no passage'),
              **{**FACT, 'fact_id': 'f4', 'object': 'a:v', 'passage_id': None})
        # A value cannot stand for a column name, because JSON escapes its quotes.
        refused(('object', 'x', '"column": "origin"', 'y'), **{**FACT, 'fact_id': 'f5', 'object': 'a:u', 'origin': 'other'})
        refused(**{**FACT, 'fact_id': 'f6', 'object': 'a:t', 'passage_id': 'absent'})
        self.assertEqual(db.execute(f"SELECT fact_id,json_array_length({ERROR_COLUMN}) FROM kb_fact ORDER BY 1").fetchall(),
                         [('f1', None), ('f2', 1), ('f3', 2), ('f4', 1)])
        self.assertEqual((db.execute('PRAGMA quick_check').fetchall(), db.execute('PRAGMA foreign_key_check').fetchall()),
                         ([('ok',)], []))

    def test_a_load_works_on_a_changed_file_with_the_kind_rules_of_an_earlier_version(self):
        with closing(sqlite3.connect(self.earlier)) as db, db:
            texts = {}
            for table, column in relational.KIND_COLUMNS.items():
                sql, = db.execute('SELECT sql FROM sqlite_schema WHERE name=?', (table,)).fetchone()
                texts[table] = sql.replace(f'{column} TEXT', f'{column} TEXT NOT NULL', 1)
            texts['kb_entity'] = texts['kb_entity'].replace(ontology.NEW_ENTITY_KINDS, ontology.OLD_ENTITY_KINDS)
            table_rules.change_texts(db, texts)
        add_column(self.earlier)
        with closing(sqlite3.connect(self.earlier)) as db:
            self.assertEqual(len(relational.allow_empty_kinds(db)), 3)
            self.assertEqual(relational.allow_empty_kinds(db), [])
        with closing(ontology.open_db(self.earlier, 'load')) as db:
            ontology.create(db)
            added = ontology.load(db, dict(entities=[dict(entity_id='a:new', kind='rdf_property'), dict(entity_id='a:none', kind=None)]))
            self.assertEqual(added['inserted'], {'kb_entity': 2})
            self.assertEqual(db.execute("SELECT kind FROM kb_entity WHERE entity_id='a:x'").fetchone(), ('class',))
            with self.assertRaises(sqlite3.IntegrityError):
                write(db, 'kb_entity', ('a:w', 'wrong'), columns=('entity_id', 'kind'))

    def wrong_package(self):
        """A changed file with a wrong entity, a wrong passage and a correct fact that names this passage."""
        package = self.dir / 'package.sqlite3'
        shutil.copyfile(self.changed, package)
        with closing(sqlite3.connect(package)) as db, db:
            store(db, 'kb_entity', ('kind', 'kind IN', 'thing', 'unknown word'), entity_id='a:wrong', kind='thing')
            store(db, 'src_source_passage', ('section_id', 'NOT NULL', None, 'the source names no section'),
                  ('locator', 'NOT NULL', None, 'absent'), ('ordinal', 'NOT NULL', None, 'absent'), passage_id='p-2', section_id=None,
                  locator=None, ordinal=None)
            store(db, 'kb_fact', **{**FACT, 'passage_id': 'p-2'})
        return package

    def test_an_update_and_a_merge_give_an_earlier_file_the_column_the_rules_and_the_rows(self):
        package = self.wrong_package()
        for name in ('update', 'merge'):
            with self.subTest(name):
                target = self.dir / f'{name}.sqlite3'
                shutil.copyfile(self.earlier, target)
                result = (update_kbs.update(target, package, '2030-01-01T00:00:00Z', package_time='2000-01-01T00:00:00Z')
                          if name == 'update' else merge_kbs.merge(target, package))
                self.assertEqual((result['written'], result['conflicts'], result['foreign_key_problems']), (True, [], []))
                self.assertIn(f'kb_entity.{ERROR_COLUMN}', result['columns_added'])
                db = self.open(target)
                text, = db.execute(f"SELECT {ERROR_COLUMN} FROM kb_entity WHERE entity_id='a:wrong'").fetchone()
                self.assertEqual(json.loads(text)[0]['value'], 'thing')
                self.assertEqual(db.execute("SELECT passage_id FROM kb_fact WHERE fact_id='f1'").fetchall(), [('p-2',)])
                with self.assertRaises(sqlite3.IntegrityError):
                    store(db, 'kb_entity', entity_id='a:other', kind='thing')

    def test_a_merge_with_a_broken_reference_writes_nothing(self):
        package = self.wrong_package()
        with closing(sqlite3.connect(package)) as db, db:
            db.execute("DELETE FROM src_source_passage WHERE passage_id='p-2'")
        before = self.earlier.read_bytes()
        for result in (merge_kbs.merge(self.earlier, package),
                       update_kbs.update(self.earlier, package, '2030-01-01T00:00:00Z', package_time='2000-01-01T00:00:00Z')):
            self.assertFalse(result['written'])
            self.assertRegex(result['error'], r'rows? name an absent row \(kb_fact -> src_source_passage\)')
            self.assertEqual({(p['table'], p['parent']) for p in result['foreign_key_problems']}, {('kb_fact', 'src_source_passage')})
            self.assertEqual(self.earlier.read_bytes(), before)

    def test_a_load_adds_no_column_to_a_table_with_a_fixed_definition(self):
        with closing(sqlite3.connect(self.earlier)) as db, db:
            ingestion.install(db, ontology=True)
            db.execute(resource_store.MERGE_RECEIPT)
        with closing(ontology.open_db(self.earlier, 'load')) as db:
            ontology.create(db)
            ontology.load(db, dict(entities=[dict(entity_id='a:new', kind='class')]))
            present = TIME_COLUMN_EXCLUDED_TABLES & set(time_tables(db))
            self.assertEqual(present, {'kb_merge_receipt', *ingestion.EXTRACTION_TABLES})
            for table in present:
                self.assertEqual(set(TIME_COLUMNS) & set(all_columns(db, table)), set(), table)
            resource_store.public_only(db)


if __name__ == '__main__':
    unittest.main()
