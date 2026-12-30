"""Rules of the tables of a knowledge base file and the reason of a row that breaks one (kb/table_rules.py)."""
from contextlib import closing, redirect_stdout
import io
import json
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'kb'), str(ROOT / 'tests')]
import catalog  # noqa: E402
import catalog_search  # noqa: E402
import consult  # noqa: E402
import explain  # noqa: E402
import fact_attestations  # noqa: E402
import improve  # noqa: E402
import ingestion  # noqa: E402
import media_reference  # noqa: E402
import merge_kbs  # noqa: E402
import ontology  # noqa: E402
import reasoning  # noqa: E402
import relational  # noqa: E402
import resource_store  # noqa: E402
import rule_search  # noqa: E402
import table_rules  # noqa: E402
import update_kbs  # noqa: E402
from row_write import ERROR_COLUMN, TIME_COLUMN_EXCLUDED_TABLES, TIME_COLUMNS, all_columns, time_tables, write  # noqa: E402
from test_consult import P, rule, seen  # noqa: E402
from test_consult_fresh import kb, record  # noqa: E402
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


def insert(db, table, *entries, **values):
    """Insert one row with the plain statement, so SQLite alone decides."""
    if entries:
        values[ERROR_COLUMN] = table_rules.error_text(entries)
    db.execute(f'INSERT INTO {table}({",".join(values)}) VALUES({",".join("?" * len(values))})', list(values.values()))


def build_earlier(path):
    """The file that a program of before ERROR_COLUMN makes."""
    with mock.patch.object(ontology, 'cover_new_tables'):
        build(path, 'p-1', dict(entities=[dict(entity_id='a:x', kind='class')]))


def lacking(db):
    return [table for table in table_rules.reason_tables(db) if ERROR_COLUMN not in all_columns(db, table)]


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
                insert(db, 't', ('data', 'json_valid(data)', '{bad', 'damaged'), id='2', data='{bad again')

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
        build_earlier(self.earlier)
        shutil.copyfile(self.earlier, self.changed)
        self.assertIn('kb_fact', add_column(self.changed))

    def open(self, path):
        db = sqlite3.connect(path)
        self.addCleanup(db.close)
        db.execute('PRAGMA foreign_keys=ON')
        return db

    def test_a_wrong_row_enters_with_the_reason_of_each_broken_rule_only(self):
        db = self.open(self.changed)
        refused = lambda *entries, **values: self.assertRaises(sqlite3.IntegrityError, insert, db, 'kb_fact', *entries, **values)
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
                insert(db, 'kb_entity', entity_id='a:w', kind='wrong')

    def test_write_gives_a_wrong_row_its_reason_and_a_correct_value_removes_it(self):
        db = self.open(self.changed)
        row = lambda: dict(zip(all_columns(db, 'kb_fact'), db.execute("SELECT * FROM kb_fact WHERE fact_id='f1'").fetchone()))
        columns = lambda: [entry['column'] for entry in table_rules.entries_of(row()[ERROR_COLUMN])]
        write(db, 'kb_fact', list({**FACT, 'object_kind': 'thing', 'subject': None, 'passage_id': None}.values()), columns=list(FACT))
        self.assertEqual(columns(), ['subject', 'object_kind', ''])
        change = lambda **changes: write(db, 'kb_fact', changes=changes, where='fact_id=?', params=('f1',)).rowcount
        self.assertEqual((change(subject='a:x'), columns()), (1, ['object_kind', '']))
        self.assertEqual((change(passage_id='p-1'), columns()), (1, ['object_kind']))
        self.assertEqual((change(object_kind='literal', annotations='{"n":1}'), row()[ERROR_COLUMN]), (1, None))
        self.assertEqual((change(annotations='{bad'), columns(), row()['annotations']), (1, ['annotations'], None))
        self.assertEqual((change(valid_from='2020-01-01'), columns()), (1, ['annotations']))
        self.assertEqual((change(annotations='{}'), row()[ERROR_COLUMN]), (1, None))
        write(db, 'kb_domain', ('d', ['a', 'list'], None, None))
        label, errors = db.execute(f"SELECT label,{ERROR_COLUMN} FROM kb_domain WHERE domain_id='d'").fetchone()
        self.assertEqual((label, table_rules.entries_of(errors)[0]['value']), ('["a", "list"]', ['a', 'list']))
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'NOT NULL constraint failed: kb_meaning_form.form_type'):
            write(db, 'kb_meaning_form', ('m', 'f', None, None))
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'UNIQUE'):
            write(db, 'kb_fact', list({**FACT, 'object_kind': 'thing'}.values()), columns=list(FACT))
        with closing(sqlite3.connect(self.earlier)) as earlier, self.assertRaisesRegex(sqlite3.IntegrityError, 'CHECK constraint'):
            write(earlier, 'kb_fact', list({**FACT, 'object_kind': 'thing'}.values()), columns=list(FACT))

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
                    insert(db, 'kb_entity', entity_id='a:other', kind='thing')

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


class FileTests(unittest.TestCase):
    """The column in a new file and in a file of an earlier version."""
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.path = self.dir / 'ontology.sqlite3'

    def test_a_new_file_has_the_column_and_each_later_table_gets_it(self):
        with closing(ontology.open_db(self.path, 'init')) as db:
            self.assertEqual(lacking(db), [])
            with db:
                media_reference._ensure_schema(db)
            self.assertEqual((lacking(db), 'media_segment' in table_rules.reason_tables(db)), ([], True))
        with closing(ontology.open_db(self.path, 'overwrite')) as db:
            db.end_whole()
            self.assertEqual(lacking(db), [])
            resource_store.public_only(db)
        earlier = self.dir / 'earlier.sqlite3'
        build_earlier(earlier)
        with closing(ontology.open_db(earlier, 'load')) as db:
            ontology.create(db)
            self.assertEqual(lacking(db), table_rules.reason_tables(db))

    def digests(self):
        with closing(sqlite3.connect(self.path)) as db, closing(improve.RecordIndex(self.path)) as index:
            return ontology.rows_digest(db), ontology.table_digests(db), index.record_digests()

    def test_the_command_changes_a_file_and_the_file_then_takes_wrong_rows(self):
        build_earlier(self.path)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('DROP TABLE src_review_gap')
            before = {t: db.execute(f'SELECT * FROM {t}').fetchall() for t in time_tables(db)}
        digests = self.digests()
        for changed in (len(before), 0):
            with redirect_stdout(io.StringIO()) as reply:
                self.assertEqual(table_rules.main(['--db', str(self.path), 'add-error-column']), 0)
            reply = json.loads(reply.getvalue())
            self.assertEqual((len(reply['changed_tables']), reply['written'], reply['foreign_key_problems']), (changed, True, []))
        self.assertEqual(self.digests(), digests)
        with closing(ontology.open_db(self.path, 'load')) as db:
            self.assertEqual({t: [row[:-1] for row in db.execute(f'SELECT * FROM {t}')] for t in before}, before)
            ontology.create(db)
            self.assertIn('src_review_gap', table_rules.reason_tables(db))
            self.assertEqual(lacking(db), [])
            refused = lambda *entries, **values: self.assertRaises(sqlite3.IntegrityError, insert, db, 'kb_fact', *entries, **values)
            fact = {**FACT, 'passage_id': 'p-17'}
            refused(**fact)
            absent = [(c, 'NOT NULL', None, 'no source gives this passage') for c in ('section_id', 'locator')]
            store(db, 'src_source_passage', *absent, passage_id='p-17', ordinal=0, section_id=None, locator=None)
            store(db, 'kb_fact', **fact)
            store(db, 'kb_fact', ('annotations', 'json_valid(annotations)', '{bad', 'damaged JSON'), **{**fact, 'fact_id': 'f2', 'object': 'a:z'})
            unknown = {**fact, 'fact_id': 'f3', 'object': 'a:w', 'object_kind': 'thing'}
            refused(**unknown)
            store(db, 'kb_fact', ('object_kind', LIST, 'thing', 'unknown word'), **unknown)
            write(db, 'src_source_passage', changes=dict(section_id='S1', locator='page 4', **{ERROR_COLUMN: None}),
                  where='passage_id=?', params=('p-17',))
            db.commit()
            self.assertEqual((db.execute('PRAGMA quick_check').fetchall(), db.execute('PRAGMA foreign_key_check').fetchall()), ([('ok',)], []))

    def test_a_failed_check_gives_the_earlier_content_back(self):
        build_earlier(self.path)
        with closing(sqlite3.connect(self.path)) as db, db:
            write(db, 'kb_fact', list(FACT.values()), columns=list(FACT))
        before, original = self.path.read_bytes(), table_rules.with_reasons

        def other_text(old, new):
            """with_reasons with a further change of the table texts: each check must see it before the end of the transaction."""
            return mock.patch.object(table_rules, 'with_reasons', lambda sql, keys: original(sql, keys).replace(old, new))

        with other_text("'class'", "'other'"), self.assertRaisesRegex(ValueError, 'CHECK constraint failed in kb_entity'):
            table_rules.add_to_file(self.path)
        self.assertEqual(self.path.read_bytes(), before)
        with other_text('REFERENCES src_source_passage', 'REFERENCES source_document'):
            result = table_rules.add_to_file(self.path)
        self.assertFalse(result['written'])
        self.assertIn('kb_fact -> source_document', result['error'])
        self.assertEqual(self.path.read_bytes(), before)

        def with_a_changed_row(db, tables):
            write(db, 'kb_entity', changes=dict(kind='individual'), where="entity_id='a:x'")
        with mock.patch.object(table_rules, 'add_error_column', with_a_changed_row), \
                self.assertRaisesRegex(ValueError, 'the rows of kb_entity changed'):
            table_rules.add_to_file(self.path)
        self.assertEqual(self.path.read_bytes(), before)

    def test_the_command_leaves_a_file_with_a_seal(self):
        build_earlier(self.path)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('CREATE TABLE snapshot_export_seal(snapshot_id TEXT PRIMARY KEY)')
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'has a seal'):
            table_rules.add_to_file(self.path)
        self.assertEqual(self.path.read_bytes(), before)

    def catalog(self, path, *args):
        with mock.patch.object(sys, 'argv', ['catalog.py', '--db', str(path), *map(str, args)]):
            catalog.main()

    def test_an_export_and_a_restore_keep_the_reason(self):
        build(self.path, 'p-1', {})
        with closing(sqlite3.connect(self.path)) as db, db:
            store(db, 'document_section', ('locator', 'NOT NULL', None, 'the source names no locator'), section_id='S2', edition_id='E1', locator=None)
        stream, restored = self.dir / 'records.jsonl', self.dir / 'other' / 'restored.sqlite3'
        restored.parent.mkdir()
        with redirect_stdout(io.StringIO()) as records:
            self.catalog(self.path, 'jsonl')
        stream.write_text(records.getvalue())
        with redirect_stdout(io.StringIO()), mock.patch.object(catalog, 'require_no_copy'):
            self.catalog(restored, 'restore', stream)
        with closing(sqlite3.connect(restored)) as db:
            text, = db.execute(f"SELECT {ERROR_COLUMN} FROM document_section WHERE section_id='S2'").fetchone()
            self.assertEqual(json.loads(text)[0]['column'], 'locator')
            self.assertEqual(lacking(db), [])


class ResultTests(unittest.TestCase):
    """A result that uses a row with an error names it, and no program evaluates a rule with an error."""
    GOAL = ['ex:fan', 'ex:needs', 'ex:Balance']

    def setUp(self):
        self.db = kb([record('ex:pump', 'ex:shows', 'ex:Vibration')], [
            rule('balance', [['?x', 'ex:shows', 'ex:Vibration']], ['?x', 'ex:needs', 'ex:Balance']),
            rule('idle', [['?x', 'ex:shows', 'ex:Vibration']], ['?x', 'ex:state', 'ex:Idle'], [[['?x', 'ex:has', 'ex:Load']]])], run=False)
        self.addCleanup(self.db.close)
        table_rules.cover_new_tables(self.db, new=True)
        section, = self.db.execute('SELECT section_id FROM src_source_passage WHERE passage_id=?', (P,)).fetchone()
        store(self.db, 'src_source_passage', ('locator', 'NOT NULL', 'private text', 'no locator'), passage_id='p-bad', section_id=section, ordinal=0)
        write(self.db, 'kb_fact', ['f-fan', *self.GOAL[:1], 'ex:shows', 'ex:Vibration', 'entity', 'asserted', 'p-bad'],
              columns=['fact_id', 'subject', 'predicate', 'object', 'object_kind', 'origin', 'passage_id'])
        self.db.commit()

    def add_rule(self, *entries, **changes):
        columns = ('version', 'kind', 'condition', 'action', 'head_predicate', 'body_pattern', 'body_sql', 'passage_id', 'status')
        row = dict(zip(columns, self.db.execute(f"SELECT {','.join(columns)} FROM kb_inference_rule WHERE rule_id='kb:balance'").fetchone()))
        store(self.db, 'kb_inference_rule', *entries, **{**row, **changes})

    def test_each_reader_names_the_error_of_the_passage_of_a_used_fact(self):
        reasoning.reason(self.db, '2026-10-01', leave_out_unstratified=True)
        derived, = self.db.execute("SELECT fact_id FROM kb_fact WHERE origin='derived' AND subject='ex:fan' AND predicate='ex:needs'").fetchone()
        for day in (None, '2026-10-01'):
            with consult.Case(self.db, day, proofs=True) as case:
                answer, other = explain.answer(case, self.GOAL), explain.answer(case, ['ex:pump', *self.GOAL[1:]])
            self.assertEqual((answer['status'], answer['information']), ('holds', 'INCOMPLETE'))
            self.assertEqual([(m['record_table'], m['record_id'], m['fact_id'], m['missing'], m['reason']) for m in answer['incomplete']],
                             [('src_source_passage', 'p-bad', 'f-fan', 'locator', 'no locator')])
            self.assertIn('error in src_source_passage p-bad', explain.as_text(answer))
            self.assertNotIn('information', other)
        records = [dict(fact_id=ident, origin=origin) for ident, origin in ((derived, 'derived'), ('f-fan', 'asserted'))]
        self.db.row_factory = sqlite3.Row
        proof = reasoning.ProofReader(self.db)
        for found in (*fact_attestations.add_attestations(self.db, records, 'k', pins=()), reasoning.explain(self.db, derived)):
            self.assertEqual((found['information'], [m['record_id'] for m in found['incomplete']]), ('INCOMPLETE', ['p-bad']))
        reader = mock.Mock(db=self.db, tables={'kb_fact'}, derived=True, today=None, proof=proof)
        self.assertIn('p-bad', [m.get('record_id') for m in catalog_search._Reader.read_marks(reader, 'fact', derived)])
        self.assertNotIn('private text', json.dumps(answer))

    def test_a_consultation_names_the_error_at_the_conclusion_that_uses_it(self):
        ontology.load(self.db, dict(rules=[rule('stop', [['?x', 'ex:shows', 'ex:Vibration'], ['?x', 'ex:has', 'ex:Crack']], ['?x', 'ex:needs', 'ex:Stop'])]))
        result = consult.consult(self.db, [seen(f'o{n}', name, 'ex:has', 'ex:Crack') for n, name in enumerate(('ex:fan', 'ex:pump'))], '2026-10-01')
        stops = {row['triple'][0]: row for row in result['conclusions'] if row['triple'][2] == 'ex:Stop'}
        self.assertEqual((stops['ex:fan']['information'], stops['ex:fan']['incomplete']), ('INCOMPLETE', ['p-bad']))
        self.assertNotIn('information', stops['ex:pump'])
        self.assertEqual([m['used_by'] for m in result['incomplete']], [[['ex:fan', 'ex:needs', 'ex:Stop']]])

    def test_a_search_shows_a_rule_with_an_error_and_no_run_evaluates_it(self):
        absent = lambda column: (column, 'NOT NULL', None, f'no {column}')
        self.add_rule(absent('action'), rule_id='r-action', action=None, body_sql=self.db.execute(
            "SELECT replace(body_sql,'ex:needs','ex:gets') FROM kb_inference_rule WHERE rule_id='kb:balance'").fetchone()[0], head_predicate='ex:gets',
            body_pattern=None)
        body = ('', 'kind with body_sql', None, 'no kind for a rule without body_sql')
        case = dict(head_predicate=None, body_pattern=None, body_sql=None)
        self.add_rule(absent('kind'), body, rule_id='r-kind', kind=None, condition='The pump shows vibration.', **case)
        self.add_rule(absent('condition'), rule_id='r-condition', kind='case', condition=None, **case)
        self.add_rule(('', 'kind with body_sql', None, 'no body_sql'), rule_id='r-body', **case)
        self.add_rule(absent('action'), rule_id='r-old', action=None, status='withdrawn')
        found = {row['rule_id']: row for row in rule_search.read_rules(self.db)}
        self.assertEqual({name: [e['column'] for e in row['check_errors']] for name, row in found.items()},
                         {'r-action': ['action'], 'r-body': [''], 'r-condition': ['condition'], 'r-kind': ['kind', '']})
        self.assertEqual(catalog_search.count_rules(self.db), 4)
        first = rule_search.search(list(found.values()), 'The pump shows vibration.')['entries'][0]['rules'][0]
        self.assertEqual((first['rule_id'], first['information']), ('r-kind', 'INCOMPLETE'))
        self.db.commit()
        for leave_out in (True, False):
            summary = reasoning.reason(self.db, '2026-10-01', leave_out_unstratified=leave_out)
            self.assertEqual([row['rule_id'] for row in summary['excluded_rules']], ['r-action', 'r-body'])
            derived = {tuple(row) for row in self.db.execute("SELECT subject,predicate FROM kb_fact WHERE origin='derived' AND subject LIKE 'ex:%'")}
            # The rule with an exception goes on: r-body names no conclusion.
            self.assertLessEqual({('ex:fan', 'ex:needs'), ('ex:fan', 'ex:state')}, derived)
            self.assertNotIn(('ex:fan', 'ex:gets'), derived)
        with consult.Case(self.db, None, proofs=True) as case:
            self.assertEqual(set(case.left_out), {'r-action', 'r-body'})
            answer = explain.answer(case, ['ex:fan', 'ex:gets', 'ex:Balance'])
        self.assertIn(('r-action', 'INCOMPLETE'), {(m['record_id'], answer['information']) for m in answer['incomplete']})

    def test_the_turtle_export_leaves_an_absent_part_out_and_names_it(self):
        write(self.db, 'kb_entity', ['ex:thing', 'class', 'active'], columns=['entity_id', 'kind', 'status'])
        store(self.db, 'kb_entity', ('kind', 'kind IN', 'thing', 'unknown word'), entity_id='ex:other', kind='thing', status='active')
        self.db.execute("INSERT OR IGNORE INTO kb_domain(domain_id,label) VALUES('general','General')")
        meaning = dict(meaning_id='m', entity_id='ex:thing', domain_id='general', definition='A thing.', authority='domain_passage', passage_id=P)
        write(self.db, 'kb_meaning', list(meaning.values()), columns=list(meaning))
        store(self.db, 'kb_meaning', ('entity_id', 'NOT NULL', None, 'no entity'), **{**meaning, 'meaning_id': 'm-bad', 'entity_id': None})
        store(self.db, 'kb_lexical_form', ('written_form', 'NOT NULL', None, 'no text'), form_id='l-bad', language='en', normalized='x')
        write(self.db, 'kb_meaning_form', ['m', 'l-bad', 'canonical'], columns=['meaning_id', 'form_id', 'form_type'])
        store(self.db, 'kb_fact', ('object', 'NOT NULL', None, 'no object'), fact_id='f-bad', subject='ex:fan', predicate='ex:shows',
              object_kind='entity', origin='asserted', passage_id=P)
        left_out = []
        text = ontology.export_turtle(self.db, left_out=left_out)
        self.assertEqual([(row['table'], row['record']) for row in left_out],
                         [('kb_entity', 'ex:other'), ('entity_label', 'ex:thing'), ('kb_meaning', 'm-bad'), ('kb_fact', 'f-bad')])
        self.assertRegex(text, 'fan> <.*shows> <.*Vibration> [.]\n')
        self.assertEqual(ontology.review_lists(self.db)['phrase_form']['count'], 0)


if __name__ == '__main__':
    unittest.main()
