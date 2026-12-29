"""The word index of a server collection: its words, its counts, its row rules and its form in a collection of an earlier program.

The tests use the invented collections of benchmarks/cases/storage/questions.json and a disposable server (postgres_fixture)."""
import ast
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import threading
import time
import unicodedata
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'benchmarks'), str(ROOT / 'tests'), str(ROOT / 'kb'), str(ROOT)]
import postgres_fixture as fixture  # noqa: E402
import postgres_rules  # noqa: E402
import postgres_search  # noqa: E402
import rule_search  # noqa: E402
import search_index  # noqa: E402
import server_search  # noqa: E402
from server_search import DRIVER, EL, plain  # noqa: E402
import word_rules  # noqa: E402

REASON = fixture.server_reason()
# The characters that the Unicode version of this Python knows. A later version of the server can know the form of a further one.
CHARACTERS = [chr(code) for code in range(1, 0x110000) if unicodedata.category(chr(code)) not in ('Cs', 'Cn')]
ids = lambda reply: [row['id'] for row in reply['matches']]


def in_words(size=64):
    """Normalized texts that hold each character at the start, inside and at the end of a word."""
    return [word_rules._normalize(text) for text in raw_texts(size)]


def raw_texts(size):
    return [' '.join(f'{sign}a{sign}b{sign}' for sign in CHARACTERS[start:start + size]) for start in range(0, len(CHARACTERS), size)]


def fixture_collection(place, **more):
    """The collection as its reader opens it, in this process. more: further fields of the profile."""
    import postgres_store
    from collection_store import PROFILE_DEFAULTS
    return postgres_store.Collection({**PROFILE_DEFAULTS, **place.server.profile(place.project.home, place.reader), 'name': 'reader', **more}, EL)


def index_file_words(texts):
    """The words that the word index of a file makes of each text."""
    with closing(sqlite3.connect(':memory:')) as db:
        search_index._schema(db)
        db.execute("CREATE VIRTUAL TABLE temp.word USING fts5vocab(main, search_fts, 'instance')")
        db.executemany('INSERT INTO search_fts(rowid,body) VALUES(?,?)', enumerate(texts, 1))
        found = [[] for _ in texts]
        for doc, term in db.execute('SELECT doc,term FROM temp.word ORDER BY doc,"offset"'):
            found[doc - 1].append(term)
    return found


class WithoutServer(unittest.TestCase):
    def test_the_words_of_each_character_are_those_of_the_word_index_of_a_file(self):
        texts = in_words()
        for number, (text, words) in enumerate(zip(texts, index_file_words(texts))):
            self.assertEqual(word_rules.index_words(text), words, hex(ord(text[0])) + f', text {number}')

    def test_no_reader_of_a_server_collection_imports_sqlite(self):
        for name in ('postgres_store', 'postgres_search', 'postgres_rules', 'word_rules'):
            tree = ast.parse((ROOT / f'kb/{name}.py').read_text(encoding='utf-8'))
            names = {alias.name for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names} | {
                node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
            self.assertNotIn('sqlite3', names, name)
            self.assertFalse([node.lineno for node in ast.walk(tree) if isinstance(node, ast.Name) and node.id == 'sqlite3'], name)

    def test_a_list_of_any_size_runs_side_by_side_in_groups_and_leaves_no_thread(self):
        """One thread for each record stopped a reply with all records at the thread limit of the computer, and each later call of the process too."""
        import postgres_store
        reader, most, start = postgres_store.ServerReader.__new__(postgres_store.ServerReader), [], threading.Thread.start
        before = threading.active_count()

        def answer(asked, answers):
            most.append(threading.active_count() - before)
            answers.update({number: (query, None) for number, (query, _, _) in asked.items()})
        reader.answer = answer
        tasks = [lambda number=number: reader.fetch(f'{number}a') + reader.fetch(f'{number}b') for number in range(2 * postgres_store.SIDE_BY_SIDE + 5)]
        wanted = [(f'{number}a{number}b', None) for number in range(len(tasks))]
        self.assertEqual(reader.together(tasks), wanted)
        self.assertLessEqual(max(most), postgres_store.SIDE_BY_SIDE)

        def limited(thread):
            if threading.active_count() - before >= 3:
                raise RuntimeError("can't start new thread")
            start(thread)
        with mock.patch.object(threading.Thread, 'start', limited):
            self.assertEqual(reader.together(tasks[:10]), wanted[:10])

        def stopped(asked, answers):
            raise postgres_store.Stopped()
        reader.answer = stopped
        with self.assertRaises(postgres_store.Stopped):
            reader.together(tasks[:10])
        self.assertIsNone(reader.turns)
        self.assertEqual(threading.active_count(), before)

    def test_a_match_has_the_structure_of_the_word_index_of_a_file(self):
        found, phrases = postgres_search.parse_match('{title body} : ^"a b" AND ("c"* OR "d ""e""") NOT ("f")')
        self.assertEqual(found, ('AND', 0, ('NOT', ('OR', 1, 2), 3)))
        self.assertEqual(phrases, [('a b', False, True, (1, 2)), ('c', True, False, None), ('d "e"', False, False, None), ('f', False, False, None)])
        for text in ('"a', 'a', '("a"', '"a" "b"', 'NEAR("a" "b")'):
            with self.subTest(text=text), self.assertRaises(sqlite3.OperationalError):
                postgres_search.parse_match(text)


    def test_a_changed_record_names_the_rules_whose_words_can_differ(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript("""CREATE TABLE document_edition(edition_id, document_id); INSERT INTO document_edition VALUES('e1','d1'),('e2','d2');
                CREATE TABLE document_section(section_id, edition_id); INSERT INTO document_section VALUES('s1','e1'),('s2','e1'),('s3','e2');
                CREATE TABLE source_statement(statement_id, section_id); INSERT INTO source_statement VALUES('t1','s1'),('t2','s2'),('t3','s3');
                CREATE TABLE kb_inference_rule(rule_id, passage_id); INSERT INTO kb_inference_rule VALUES('r1','p1'),('r2','p2');""")
            for table, key, statements, found in (
                    ('source_statement', dict(statement_id='gone'), {'gone'}, set()), ('document_section', dict(section_id='s2'), {'t2'}, set()),
                    ('document_edition', dict(edition_id='e2'), {'t3'}, set()), ('source_document', dict(document_id='d1'), {'t1', 't2'}, set()),
                    ('kb_inference_rule', dict(rule_id='gone', version=1), set(), {'gone'}), ('kb_rule_exception', dict(rule_id='r2', version=1, position=1), set(), {'r2'}),
                    ('src_source_passage', dict(passage_id='p1'), set(), {'r1'}), ('kb_entity', dict(entity_id='x'), set(), set())):
                with self.subTest(table):
                    self.assertEqual(postgres_rules.changed_rules(db, [(table, key)]), dict(statement=statements, rule=found))


# The index of a collection as sets of values, without the numbers of the rows.
STATE = dict(
    words='SELECT r.kind, r.id, t.field, t.text, w.word, w.weight FROM {0}.kb_word w JOIN {0}.kb_word_record r USING(record) JOIN {0}.kb_search_text t USING(text_id)',
    sizes='SELECT r.kind, r.id, s.size, s.runs FROM {0}.kb_word_size s JOIN {0}.kb_word_record r USING(record)',
    vocabulary='SELECT word, documents FROM {0}.kb_vocabulary', total='SELECT documents, size, runs FROM {0}.kb_word_total')


class Place(unittest.TestCase):
    maxDiff, more = None, 0

    @classmethod
    def setUpClass(cls):
        if REASON:
            raise unittest.SkipTest(REASON)
        cls.place = server_search.Place(cls.more)
        cls.addClassCleanup(cls.place.close)
        cls.place.move(EL)
        cls.db, cls.schema = cls.place.server.db, cls.place.schema(EL)

    def state(self):
        return {name: sorted(self.db.execute(query.format(self.schema)).fetchall()) for name, query in STATE.items()}

    def rule_texts(self):
        columns = ', '.join(postgres_rules.TEXT_COLUMNS)
        return sorted(self.db.execute(f'SELECT {columns} FROM {self.schema}.kb_rule_text').fetchall())

    def pairs_of_texts(self):
        """The rows of the table of the pairs, and the rows that the table of the texts gives."""
        return [sorted(self.db.execute(query.format(self.schema)).fetchall()) for query in (
            'SELECT pair, text_id FROM {0}.kb_rule_pair', 'SELECT DISTINCT unnest(pairs), text_id FROM {0}.kb_rule_text')]

    def ask(self, *calls):
        return self.place.ask([('search_kbs', dict(dict(sources=[EL], page_size=0), **args)) for args in calls])[0]

    def direct(self, query):
        """The rows that the role of the readers gets with SQL of its own."""
        with self.db.transaction():
            self.db.execute(f'SET LOCAL ROLE {self.place.reader}')
            return self.db.execute(query.format(self.schema)).fetchall()

    def hide(self, **rules):
        """Row rules for the readers: {table: condition of the hidden rows}."""
        for table, rule in rules.items():
            self.db.execute(f'ALTER TABLE {self.schema}.{table} ENABLE ROW LEVEL SECURITY; CREATE POLICY seen ON {self.schema}.{table} FOR SELECT USING (({rule}) IS NOT TRUE)')
            self.addCleanup(self.db.execute, f'DROP POLICY seen ON {self.schema}.{table}; ALTER TABLE {self.schema}.{table} DISABLE ROW LEVEL SECURITY')


class Server(Place):
    def test_the_server_makes_the_words_and_the_normalized_form_of_the_program(self):
        texts, raw = in_words(256), raw_texts(256)
        rows = self.db.execute(f'SELECT {self.schema}.kb_words(t), {self.schema}.normalized(r) FROM unnest(%s::text[], %s::text[]) WITH ORDINALITY AS u(t, r, n) ORDER BY n', (texts, raw)).fetchall()
        for text, words, source, (own, normalized) in zip(texts, index_file_words(texts), raw, rows):
            self.assertEqual(own, words, hex(ord(text[0])))
            self.assertEqual(normalized, word_rules._normalize(source), hex(ord(source[0])))

    def test_each_form_of_a_match_gives_the_records_and_the_scores_of_the_file(self):
        """Phrases, repeated words, beginnings, one column, the start of a column, AND, OR, NOT and the parts of a word."""
        matches = [('search_fts', text) for text in (
            '"fuse"', '"fuse" OR "fuse"', '"motor cable"', '"motor cable" OR "relay"', '("fuse" OR "rel"*) AND "note"*', '("fuse") NOT ("motor")', '"motor cab"*', '{title body} : "fuse"',
            '{identifier title} : ^"st fuse"', '{body} : ^"the"*', '^"fuse"', '"st fuse"', '"value 7"', '"absent word"', '"the" AND "a"')]
        matches += [('search_tri', text) for text in ('"fus"', '"motor c"', '"st-fuse"', '"st-"', '"5 m"', '"100%"', '"alue 7 "')]
        path = self.place.project.home / 'words.sqlite3'
        search_index.build_index(self.place.files[EL], path)
        old = sqlite3.connect(path)
        self.addCleanup(old.close)
        # Questions of many words: the statement reads them together, and the process counts a long phrase.
        body, = max(old.execute('SELECT body FROM search_fts'), key=lambda row: len(word_rules.index_words(row[0])))
        words = word_rules.index_words(body)[:40]
        self.assertGreater(len(words), postgres_search.PATTERN_WORDS)
        long = ' '.join(words)
        matches += [('search_fts', text) for text in (
            f'"{long}"', f'"{long[:-1]}"*', f'^"{long}"', f'{{body}} : ^"{long}"', f'{{title}} : "{long}"', f'"{long} absent"', f'"{long[:-1]}"', ' OR '.join(f'"{word}"' for word in words),
            ' OR '.join(f'"{word[:3]}"*' for word in words) + f' OR "motor cable" OR "{long}"', ' AND '.join(f'"{word}"' for word in words))]
        for role in ('all records', 'visible records'):
            if role != 'all records':       # the rule hides no record, so the counts of the visible records equal the stored counts
                self.hide(source_statement='false')
            with closing(fixture_collection(self.place)) as collection:
                index = collection.copy().open_index()
                self.assertEqual(index.stored, role == 'all records')
                for table, text in matches:
                    with self.subTest(role=role, match=text, table=table):
                        query = (f'SELECT m.kind,m.ident,bm25({table},8.0,5.0,1.0,6.0,4.0) FROM {table} JOIN search_meta m ON m.rowid={table}.rowid WHERE {table} MATCH ? ORDER BY 1,2')
                        wanted, found = (sorted((kind, ident, float(f'{score:.12g}')) for kind, ident, score in db.execute(query, (text,))) for db in (old, index))
                        self.assertEqual(found, wanted)

    def test_a_language_filter_gives_the_records_of_the_file_and_reads_the_tags_one_time(self):
        """A statement part for each record did not end on a collection with many records."""
        path = self.place.project.home / 'languages.sqlite3'
        search_index.build_index(self.place.files[EL], path)
        with closing(sqlite3.connect(path)) as old, closing(fixture_collection(self.place)) as collection:
            index = collection.copy().open_index()
            tags = 'SELECT m.kind,m.ident,m.revision{} FROM search_meta m{} ORDER BY 1,2,3'
            rows = old.execute(tags.format(",coalesce(m.language,'')", '')).fetchall()
            self.assertGreater(len({row[3] for row in rows}), 1)
            self.assertEqual([tuple(row) for row in index.execute(tags.format(",coalesce(m.language,'')", ''))], rows)
            one = index.run(f"SELECT kind, ident, revision, coalesce(language, '') FROM {index.meta()} AS m", dict(annotations='{}')).fetchall()      # the form for a few records
            self.assertEqual(sorted(map(str, map(tuple, one))), sorted(map(str, rows)))
            for language in sorted({tag for row in rows for tag in row[3].split(',') if tag}) + ['und', 'xx']:
                condition, values = search_index.language_condition('lower(m.language)', language)
                query = tags.format('', f' WHERE {condition}')
                with self.subTest(language=language):
                    self.assertEqual([tuple(row) for row in index.execute(query, values)], old.execute(query, values).fetchall())
                    with self.db.transaction():
                        self.db.execute(f'SET LOCAL search_path TO {self.schema}, public')
                        plan = self.db.execute('EXPLAIN ' + index.translate(query)[0], dict({f'p{number}': value for number, value in enumerate(values, 1)}, annotations='{}')).fetchall()
                    self.assertNotIn('SubPlan', '\n'.join(row[0] for row in plan))

    def test_a_match_joins_the_texts_of_a_column_and_reads_each_sign_as_itself(self):
        long = 'z' * 600
        rows = [('st-one', 'statement_text', 'the end of the first'), ('st-one', 'limits', 'second text begins'), ('st-two', 'statement_text', 'first and second text'),
                ('st-two', 'scope', '100%_x (a|b)* \\d+'), ('st-three', 'statement_text', f'{long}a stands here'), ('st-three', 'limits', 'first'), ('st-three', 'alias', 'second')]
        with self.db.cursor() as cursor:
            cursor.executemany(f"INSERT INTO {self.schema}.kb_search_text(kind,place,id,field,text) VALUES('statement',%s,%s,%s,%s)", [(place, *row) for place, row in enumerate(rows, 1)])
        self.addCleanup(self.db.execute, f"DELETE FROM {self.schema}.kb_search_text WHERE id IN ('st-one','st-two','st-three')")
        with closing(fixture_collection(self.place)) as collection:
            index = collection.copy().open_index()
            for table, text, wanted in (('search_fts', '"first second"', ['st-one']), ('search_fts', '"first second te"*', ['st-one']), ('search_fts', '"text begins first"', []),
                                        ('search_tri', '"rst sec"', ['st-one']), ('search_tri', '"100%_x"', ['st-two']), ('search_tri', '"100_%x"', []), ('search_tri', '"(a|b)*"', ['st-two']),
                                        ('search_tri', '"\\d+"', ['st-two']), ('search_fts', f'"{long}a"', ['st-three']), ('search_fts', f'"{long}a stands"', ['st-three']),
                                        ('search_tri', f'"{long}a st"', ['st-three'])):
                with self.subTest(table=table, match=text[:40]):
                    found = index.execute(f'SELECT m.ident FROM {table} JOIN search_meta m ON m.rowid={table}.rowid WHERE {table} MATCH ? ORDER BY 1', (text,)).fetchall()
                    self.assertEqual([row[0] for row in found], wanted)

    def test_the_process_keeps_the_general_rules_until_the_revision_changes_and_none_for_a_role_with_a_row_rule(self):
        import file_cache
        made = []
        def ask():
            with closing(fixture_collection(self.place)) as collection:
                return file_cache.file_value(collection.copy(), 'test_value', lambda db: made.append(1) or len(made), across_calls=True)
        self.assertEqual([ask(), ask()], [1, 1])
        change = 'UPDATE engineering_skills.kb_collection SET revision = {} WHERE collection_id = %s'
        self.addCleanup(self.db.execute, change.format('left(revision, -1)'), (EL,))
        self.db.execute(change.format("revision || '+'"), (EL,))
        self.assertEqual([ask(), ask()], [2, 2])
        self.hide(source_statement="statement_id='st-coil'")
        self.assertEqual([ask(), ask()], [3, 4])

    def test_each_write_leaves_the_counts_of_a_new_count(self):
        table = f'{self.schema}.kb_search_text'
        before, held = self.state(), self.db.execute(f"SELECT kind, id, field, text FROM {table} WHERE id = 'st-fuse' ORDER BY place").fetchall()
        writes = (
            f"INSERT INTO {table}(kind,id,field,text) VALUES('statement','st-new','statement_text','a new fuse of a new cable'),('fact','f-new','subject','fuse')",
            f"UPDATE {table} SET text = 'another text with a fuse' WHERE id = 'st-new'", f"UPDATE {table} SET id = 'st-other' WHERE id = 'st-new'",
            f"DELETE FROM {table} WHERE id = 'st-fuse'", f"INSERT INTO {table}(kind,id,field,text) VALUES('statement','st-other','alias','fuse holder')",
            f"DELETE FROM {table} WHERE id IN ('st-other','f-new')")
        for write in writes:
            with self.subTest(write=write):
                self.db.execute(write)
                kept = self.state()
                self.db.execute(f'SELECT {self.schema}.kb_count_all()')
                self.assertEqual(kept, self.state())
        with self.db.cursor() as cursor:
            cursor.executemany(f'INSERT INTO {table}(kind,id,field,text) VALUES(%s,%s,%s,%s)', held)
        self.assertEqual(before, self.state())

    def test_a_write_that_ends_without_a_commit_changes_no_count(self):
        before = self.state()
        with self.assertRaises(ZeroDivisionError), self.db.transaction():
            self.db.execute(f"INSERT INTO {self.schema}.kb_search_text(kind,id,field,text) VALUES('statement','st-new','statement_text','fuse')")
            self.assertNotEqual(before, self.state())
            raise ZeroDivisionError
        self.assertEqual(before, self.state())

    def test_direct_sql_shows_no_hidden_text_and_no_count_of_all_records(self):
        texts = lambda: self.direct("SELECT id, text FROM {0}.kb_search_text WHERE id IN ('st-coil','psg-coil') OR text LIKE '%bobine%'")
        self.assertTrue(texts())
        self.assertTrue(self.direct('SELECT 1 FROM {0}.kb_vocabulary'))
        self.db.execute(f"INSERT INTO {self.schema}.kb_text_part(kind,id,revision,part,digest,facts) VALUES('statement','st-coil',0,0,'\\x01','complete'),('statement','st-fuse',0,0,'\\x02','complete')")
        self.addCleanup(self.db.execute, f'DELETE FROM {self.schema}.kb_text_part')
        self.hide(source_statement="statement_id='st-coil'", src_source_passage="passage_id='psg-coil'", kb_lexical_form="written_form='bobine'")
        self.assertEqual(texts(), [])
        self.assertEqual(self.direct("SELECT 1 FROM {0}.kb_word WHERE word = 'bobine'"), [])
        self.assertEqual([row[0] for row in self.direct('SELECT id FROM {0}.kb_text_part')], ['st-fuse'])
        for table in ('kb_vocabulary', 'kb_word_total', 'kb_word_size'):       # these counts hold the hidden records too
            self.assertEqual(self.direct('SELECT 1 FROM {0}.' + table), [], table)
        self.assertTrue(self.direct("SELECT 1 FROM {0}.kb_search_text WHERE id='st-fuse'"))

    def test_a_right_that_the_owner_removes_hides_the_texts_of_the_table(self):
        self.db.execute(f'REVOKE SELECT ON {self.schema}.kb_lexical_form FROM {self.place.reader}')
        self.addCleanup(self.db.execute, f'GRANT SELECT ON {self.schema}.kb_lexical_form TO {self.place.reader}')
        self.assertEqual(self.direct("SELECT 1 FROM {0}.kb_search_text WHERE text LIKE '%bobine%'"), [])
        self.assertTrue(self.direct("SELECT 1 FROM {0}.kb_search_text WHERE id='st-fuse'"))

    def test_a_right_on_some_columns_shows_no_text(self):
        table = f'{self.schema}.source_statement'
        self.db.execute(f'REVOKE SELECT ON {table} FROM {self.place.reader}; GRANT SELECT(statement_id, section_id) ON {table} TO {self.place.reader}')
        self.addCleanup(self.db.execute, f'REVOKE SELECT(statement_id, section_id) ON {table} FROM {self.place.reader}; GRANT SELECT ON {table} TO {self.place.reader}')
        for name in ('kb_search_text', 'kb_word_record', 'kb_text_part', 'kb_rule_text'):
            self.assertEqual(self.direct("SELECT 1 FROM {0}.%s WHERE kind = 'statement'" % name), [], name)
        self.assertTrue(self.direct("SELECT 1 FROM {0}.kb_search_text WHERE kind = 'passage'"))
        self.assertEqual(self.direct('SELECT 1 FROM {0}.kb_rule_pair'), [])

    def test_direct_sql_shows_no_words_of_a_hidden_rule(self):
        self.assertTrue(self.direct('SELECT 1 FROM {0}.kb_rule_pair'))
        rule, = self.db.execute(f'SELECT rule_id FROM {self.schema}.kb_inference_rule ORDER BY 1 LIMIT 1').fetchone()
        rows = lambda: {row[0] for row in self.direct('SELECT id FROM {0}.kb_rule_text')}
        self.assertLessEqual({'st-coil', rule}, rows())
        self.hide(source_statement="statement_id='st-coil'", kb_inference_rule=f"rule_id='{rule}'")
        self.assertFalse({'st-coil', rule} & rows())
        self.assertIn('st-fuse', rows())
        self.assertEqual(self.direct('SELECT 1 FROM {0}.kb_rule_pair'), [])

    def test_two_writers_that_change_the_same_words_both_end(self):
        """Each writer writes two words, the second one in the other order."""
        write, table, faults = "INSERT INTO {0}(kind,id,field,text) VALUES('statement','{1}','statement_text','{2}')", f'{self.schema}.kb_search_text', []
        self.addCleanup(self.db.execute, f"DELETE FROM {table} WHERE id LIKE 'st-writer%'")
        with closing(fixture.connect(self.place.server.database)) as one, closing(fixture.connect(self.place.server.database)) as two:
            number, = two.execute('SELECT pg_backend_pid()').fetchone()

            def second():
                try:
                    with two.transaction():
                        two.execute(write.format(table, 'st-writer-3', 'betaword'))
                        two.execute(write.format(table, 'st-writer-4', 'alphaword'))
                except Exception as error:
                    faults.append(error)
            other = threading.Thread(target=second)
            with one.transaction():
                one.execute(write.format(table, 'st-writer-1', 'alphaword'))
                other.start()
                while other.is_alive() and not self.db.execute('SELECT 1 FROM pg_locks WHERE pid = %s AND NOT granted', (number,)).fetchone():
                    time.sleep(0.01)
                one.execute(write.format(table, 'st-writer-2', 'betaword'))
            other.join()
        self.assertEqual(faults, [])
        self.assertEqual(self.db.execute(f"SELECT word, documents FROM {self.schema}.kb_vocabulary WHERE word IN ('alphaword', 'betaword') ORDER BY 1").fetchall(),
                         [('alphaword', 2), ('betaword', 2)])

    def test_a_question_of_200_words_sends_statements_of_a_bounded_size(self):
        """The time of the plan grew with the third power of the count of words, and a pattern held 104 million characters."""
        with closing(fixture_collection(self.place)) as collection:
            index, sent = collection.copy().open_index(), []
            run = index.run
            index.run = lambda query, values=None: sent.append((query, values)) or run(query, values)
            words = [f'word{number}' for number in range(200)]
            for text in (' OR '.join(f'"{word}"' for word in words), '"the ' + ' '.join(words) + '"'):
                index.execute('SELECT rowid,bm25(search_fts,8.0,5.0,1.0,6.0,4.0) FROM search_fts WHERE search_fts MATCH ?', (text,)).fetchall()
            self.assertLess(max(query.count('UNION ALL') for query, _ in sent), postgres_search.BRANCHES)
            self.assertLess(max(len(str(values)) for _, values in sent), 1_000_000)

    def test_a_reader_process_opens_no_table_in_its_memory(self):
        project = self.place.project
        calls = [('search_kbs', dict(sources=[EL], term='bobinne')), ('meanings', dict(kb=EL, term='fuse')), ('impact', dict(kb=EL, kind='passage', id='psg-fuse')),
                 ('find_rules', dict(kb=EL, task='the fuse opens again')), ('answer_goal', dict(kb=EL, triple=['el:F1', 'rdf:type', 'el:Fuse'])),
                 ('consult_case', dict(kb=EL, observations=[dict(id='o', triple=['el:F2', 'rdf:type', 'el:Fuse'], origin='log', evidence_id='l')]))]
        lines = [dict(jsonrpc='2.0', id=0, method='initialize', params=dict(protocolVersion='2025-06-18', capabilities={}, clientInfo=dict(name='test', version='1'))),
                 dict(jsonrpc='2.0', method='notifications/initialized'),
                 *(dict(jsonrpc='2.0', id=n, method='tools/call', params=dict(name=name, arguments=args)) for n, (name, args) in enumerate(calls, 1))]
        done = subprocess.run([sys.executable, '-B', '-c', WATCHED, str(ROOT), 'mcp', *project.places()], cwd=project.root, env=project.environment(**DRIVER), text=True,
                              input=''.join(json.dumps(line) + '\n' for line in lines), capture_output=True, timeout=fixture.LIMIT)
        replies = [json.loads(line)['result'] for line in done.stdout.splitlines()][1:]
        self.assertEqual([reply.get('isError', False) for reply in replies], [False] * len(calls), done.stdout[-3000:])
        self.assertEqual(re.findall(r'^opened (.*)$', done.stderr, re.M), [], done.stderr[-2000:])

    def test_the_index_of_postgresql_finds_the_records_of_a_word(self):
        with_word = f"SELECT DISTINCT id FROM {self.schema}.kb_search_text WHERE words @@ 'fuse'::tsquery"
        self.assertEqual(set(self.db.execute(with_word).fetchall()), set(self.db.execute(
            f"SELECT DISTINCT r.id FROM {self.schema}.kb_word w JOIN {self.schema}.kb_word_record r USING(record) WHERE w.word = 'fuse'").fetchall()))
        with self.db.transaction():
            self.db.execute('SET LOCAL enable_seqscan = off')
            self.assertIn('kb_search_text_words', '\n'.join(row[0] for row in self.db.execute('EXPLAIN ' + with_word).fetchall()))


class Larger(Place):
    """A collection with more records than a page: its rules, and a search whose time ended."""

    more = 150
    MODES = dict(phrase='invented note', prefix='inven', substring='nvente', wildcard='inve*', typo='invnted', exact='invented note 7 of the notes with the value 7.', auto='invented value')

    def keys(self, hits):
        return [row[2:4] for row in hits.rows]

    def found(self, reader, deadline=None, **args):
        hits, state = search_index.match_keys(reader, EL, args, deadline)
        return self.keys(hits), state

    def test_a_search_after_its_time_limit_gives_matches_of_its_mode_only(self):
        for role in ('all records', 'visible records'):
            if role != 'all records':
                self.hide(source_statement="statement_id='st-more-1'")
            with closing(fixture_collection(self.place)) as collection:
                reader = collection.copy()
                for mode, term in (*self.MODES.items(), ('phrase', 'note invented'), ('phrase', 'the coil'), ('auto', '"note invented"')):
                    with self.subTest(role=role, mode=mode, term=term):
                        wanted, state = self.found(reader, term=term, mode=mode)
                        self.assertEqual(state['index'], 'ready')
                        found, state = self.found(reader, 0, term=term, mode=mode, _page=5)
                        self.assertEqual((state['index'], state['outcome']), ('deadline-exceeded', 'incomplete'))
                        self.assertLessEqual(set(found), set(wanted))
                        self.assertGreaterEqual(len(found), min(5, len(wanted)))

    def test_ranges_of_records_give_the_matches_when_the_complete_statements_do_not_end(self):
        """The first 20 records hold no match, so the search goes on with further ranges."""
        with closing(fixture_collection(self.place, rest_seconds=0)) as collection, mock.patch.object(search_index, 'WHOLE_SHARE', -1):
            reader = collection.copy()
            for mode, term in (*self.MODES.items(), ('phrase', 'note invented')):
                with self.subTest(mode=mode, term=term):
                    wanted, _ = self.found(reader, term=term, mode=mode)
                    found, state = self.found(reader, 0, term=term, mode=mode, _page=10_000)
                    self.assertEqual(set(found), set(wanted))       # without a limit after the time limit the ranges reach the last record
                    self.assertRegex(state['reason'], r'in (\d+) of \1 records')
                    one, state = self.found(reader, 0, term=term, mode=mode, _page=1)
                    self.assertLessEqual(set(one), set(wanted))
                    self.assertEqual(bool(one), bool(wanted))
            self.assertIsNone(self.reads(reader))

    def reads(self, reader):
        """The next search of the same reader reads the complete index again."""
        self.assertIsNone(reader.open_index().numbers)

    def test_the_time_after_the_limit_is_a_field_of_the_profile(self):
        for value, wanted in ((None, 20), (3, 3), (0, float('inf'))):
            with self.subTest(value), closing(fixture_collection(self.place, **{} if value is None else dict(rest_seconds=value))) as collection:
                self.assertEqual(collection.copy().rest_seconds, wanted)
        with closing(fixture_collection(self.place, rest_seconds=0.000_1)) as collection:
            found, state = self.found(collection.copy(), 0, term='invented', mode='auto', _page=5)
        self.assertEqual((found, state['index']), ([], 'deadline-exceeded'))

    def test_the_rules_of_a_reply_equal_those_of_the_file_and_the_reader_gets_these_rules_only(self):
        with closing(sqlite3.connect(self.place.files[EL])) as file, closing(fixture_collection(self.place)) as collection:
            file.row_factory = sqlite3.Row
            reader, names = collection.copy(), ('statement_id', 'statement_text', 'scope')
            statements = [('statement', row[0], dict(zip(names, row))) for row in file.execute(f"SELECT {','.join(names)} FROM source_statement ORDER BY 1")]
            facts = [('fact', row[0], dict(zip(('subject', 'predicate', 'object', 'passage_id'), row[1:]))) for row in file.execute(
                'SELECT fact_id, subject, predicate, object, passage_id FROM kb_fact ORDER BY 1')]
            passages = [('passage', row[0], dict(zip(('statement_id', 'summary', 'title'), row[1:]), section_locator='')) for row in file.execute(
                'SELECT passage_id, statement_id, summary, NULL FROM src_source_passage ORDER BY 1 LIMIT 5')]
            for name, found, term in (('statements', statements[:12], 'fuse'), ('one record', statements[-1:], 'value'), ('facts', facts, 'relay'), ('passages', passages, ''),
                                      ('all kinds', statements[:3] + facts + passages, 'note'), ('one word', [('resource', 'r', dict(title='fuse'))], ''),
                                      ('no word', [('resource', 'r', dict(title='zyxwv'))], ''), ('no record', [], 'fuse')):
                shown = [(kind, ident) for kind, ident, _ in found]
                for limit in (None, 1, 7):
                    with self.subTest(name, limit=limit):
                        (wanted, state), rows = rule_search.related_rules(file, found, term, shown, limit=limit), []
                        fetch = reader.fetch
                        with mock.patch.object(reader, 'fetch', lambda *args: rows.append(fetch(*args)) or rows[-1]):
                            given, own = rule_search.related_rules(reader, found, term, shown, limit=limit)
                        plain_points = lambda rows: [(rank, float(f'{points:.12g}'), row) for rank, points, row in rows]
                        self.assertEqual(plain_points(given), plain_points(wanted))
                        self.assertEqual({**own, 'relations': dict(own['relations'])}, {**state, 'relations': dict(state['relations'])})
                        self.assertEqual(list(own['relations']), list(state['relations']))
                        if limit:
                            self.assertLess(max(len(part.rows) for part in rows), 60)       # the collection holds more than 150 statements

    def test_a_hidden_rule_gives_no_relation_and_no_count(self):
        found = [('resource', 'r', dict(title='invented note of a fuse and the relay coil'))]

        def related():
            with closing(fixture_collection(self.place)) as collection:
                return rule_search.related_rules(collection.copy(), found, 'note')
        rows, state = related()
        hidden = rows[0][2]['id']
        self.hide(source_statement=f"statement_id='{hidden}'")
        self.assertTrue(collection_limited(self.place))
        after, less = related()
        self.assertNotIn(hidden, [row[2]['id'] for row in after])
        self.assertEqual([row[2]['id'] for row in after], [row[2]['id'] for row in rows if row[2]['id'] != hidden])
        self.assertEqual((less['rules'], sum(less['relations'].values())), (state['rules'] - 1, sum(state['relations'].values()) - 1))

    def test_words_of_a_rule_that_plain_sql_deleted_give_no_relation(self):
        words = f"INSERT INTO {self.schema}.kb_rule_text(kind, id, version, origin, place, titled, pairs, words) VALUES('statement', 'st-gone', 0, 'own', 0, false, %s, %s) RETURNING text_id"
        pair = postgres_rules.number('quartz', 'resonator')
        number, = self.db.execute(words, ([pair], [postgres_rules.number('quartz'), postgres_rules.number('resonator')])).fetchone()
        self.db.execute(f'INSERT INTO {self.schema}.kb_rule_pair VALUES(%s, %s)', (pair, number))
        self.addCleanup(self.db.execute, f'DELETE FROM {self.schema}.kb_rule_pair WHERE text_id = {number}; DELETE FROM {self.schema}.kb_rule_text WHERE text_id = {number}')
        with closing(fixture_collection(self.place)) as collection:
            rows, _ = rule_search.related_rules(collection.copy(), [('resource', 'r', dict(title='quartz resonator'))], 'quartz')
        self.assertEqual(rows, [])

    def test_the_words_of_the_rules_on_the_server_are_those_of_the_records(self):
        with closing(sqlite3.connect(self.place.files[EL])) as file:
            self.assertEqual(self.rule_texts(), sorted(postgres_rules.rule_texts(file.execute)))
        self.assertEqual(*self.pairs_of_texts())


def collection_limited(place):
    with closing(fixture_collection(place)) as collection:
        return collection.copy().limited


class Earlier(Place):
    def test_a_collection_of_an_earlier_program_answers_and_a_load_gives_it_the_index(self):
        calls = [dict(term=term) for term in ('fuse', 'relay coil', 'bobinne', '5 MΩ', 'noise of a drive')] + [dict(term='sulat', mode='substring'), dict(term='ferr*', mode='wildcard')]
        before, state, texts = self.ask(*calls), self.state(), self.rule_texts()
        rows = self.db.execute(f'SELECT kind, id, field, text FROM {self.schema}.kb_search_text').fetchall()
        self.db.execute(f'DROP TABLE {", ".join(f"{self.schema}.{name}" for name in postgres_search.SEARCH_TABLES)} CASCADE')
        self.db.execute(f'CREATE TABLE {self.schema}.kb_search_text(kind text, id text, field text, text text); ALTER TABLE {self.schema}.kb_search_text OWNER TO {self.place.writer}; '
                        f'GRANT SELECT ON {self.schema}.kb_search_text TO PUBLIC')       # the right of every role goes to each table that a load adds
        for name in ('kb_open()', 'kb_origin_visible(text[])', 'normalized(text)', 'kb_vector(text)', 'kb_words(text)', 'kb_count(text[],text[])', 'kb_count_records(bigint[])',
                     'kb_count_all()', 'kb_count_change()', 'kb_count_none()'):
            self.db.execute(f'DROP FUNCTION {self.schema}.{name} CASCADE')
        with self.db.cursor() as cursor:
            cursor.executemany(f'INSERT INTO {self.schema}.kb_search_text VALUES(%s,%s,%s,%s)', rows)
        self.assertEqual(plain(self.ask(*calls)), plain(before))
        self.place.load('load', EL, self.place.files[EL].with_suffix('.json'))
        self.assertEqual(plain(self.ask(*calls)), plain(before))
        self.assertEqual((self.state(), self.rule_texts()), (state, texts))
        self.a_load_changes_the_words_of_its_rules()
        self.a_collection_without_the_words_of_its_rules()
        self.an_earlier_condition_and_a_right_of_each_role()
        self.a_collection_without_a_table_that_a_later_schema_added()

    def a_collection_without_a_table_that_a_later_schema_added(self):
        """The passages of a derived fact come from its proof, also when the collection has no table src_fact_passage, as each file of an earlier schema."""
        fact, = self.db.execute(f"SELECT fact_id FROM {self.schema}.kb_fact WHERE origin = 'derived' ORDER BY 1 LIMIT 1").fetchone()
        read = lambda: self.place.ask([('fact_record', dict(kb=EL, id=fact))])[0][0]['result']['inferred_support']
        before = read()
        self.assertTrue(before)
        self.db.execute(f'DROP TABLE {self.schema}.src_fact_passage CASCADE')
        self.assertEqual(read(), before)

    def a_load_changes_the_words_of_its_rules(self):
        """A load of a further rule writes its words."""
        path = self.place.project.home / 'further.json'
        rule = dict(rule_id='case-further', version=1, kind='case', condition='The quartz oscillator drifts.', action='Measure the oven current.', passage_id='psg-fuse')
        path.write_text(json.dumps(dict(rules=[rule])))
        before = self.rule_texts()
        self.place.load('load', EL, path)
        added = [row for row in self.rule_texts() if row not in before]
        self.assertEqual({row[:4] for row in added}, {('rule', 'case-further', 1, 'own')})
        self.assertIn(postgres_rules.number('oscillator', 'quartz'), next(row for row in added if row[3] == 'own')[postgres_rules.TEXT_COLUMNS.index('pairs')])
        self.assertEqual(*self.pairs_of_texts())

    def a_collection_without_the_words_of_its_rules(self):
        """The collection of a program with the word index and without these tables answers, and a load adds them."""
        calls, texts = [dict(term='fuse'), dict(term='note relay', related_limit=2, related_offset=1)], self.rule_texts()
        before = self.ask(*calls)
        self.db.execute(f'DROP TABLE {self.schema}.kb_rule_text, {self.schema}.kb_rule_pair')
        self.assertEqual(plain(self.ask(*calls)), plain(before))
        self.place.load('load', EL, self.place.files[EL].with_suffix('.json'))
        self.assertEqual(self.rule_texts(), texts)
        self.assertEqual(plain(self.ask(*calls)), plain(before))

    def an_earlier_condition_and_a_right_of_each_role(self):
        """A load of the program gives a condition of an earlier program its present form, drops the function of it, and keeps a right of PUBLIC."""
        name, form = self.db.execute("SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid = %s::regclass AND contype = 'c' AND conname LIKE 'c\\_%%' "
                                     'ORDER BY 1 LIMIT 1', (f'{self.schema}.source_statement',)).fetchone()
        self.db.execute(f"""CREATE FUNCTION {self.schema}.kb_typeof(anyelement) RETURNS text IMMUTABLE LANGUAGE sql AS $$ SELECT 'text' $$;
            ALTER TABLE {self.schema}.source_statement DROP CONSTRAINT {name}, ADD CONSTRAINT {name} CHECK ({self.schema}.kb_typeof(statement_kind) = 'text');
            DROP TABLE {self.schema}.kb_rule_text, {self.schema}.kb_rule_pair; REVOKE SELECT ON {self.schema}.kb_search_text FROM {self.place.reader};
            GRANT SELECT ON {self.schema}.kb_search_text TO PUBLIC; ALTER FUNCTION {self.schema}.kb_typeof(anyelement) OWNER TO {self.place.writer}""")
        self.place.load('load', EL, self.place.files[EL].with_suffix('.json'))
        self.assertEqual(self.db.execute('SELECT to_regprocedure(%s)', (f'{self.schema}.kb_typeof(anyelement)',)).fetchone()[0], None)
        self.assertEqual(self.db.execute("SELECT replace(pg_get_constraintdef(oid), ' NOT VALID', '') FROM pg_constraint WHERE conname = %s AND conrelid = %s::regclass",
                                         (name, f'{self.schema}.source_statement')).fetchall(), [(form,)])
        self.assertTrue(self.direct('SELECT 1 FROM {0}.kb_rule_text'))
        self.assertEqual(self.ask(dict(term='fuse'))[0]['outcome'], 'complete')


WATCHED = '''
import sys
root, *words = sys.argv[1:]
sys.path[:0] = [root, root + '/kb']
def look(event, args):
    if event == 'sqlite3.connect' and str(args[0]) in ('', ':memory:'):
        print('opened', args[0], file=sys.stderr)
sys.addaudithook(look)
import resources
sys.argv = ['resources.py', *words]
raise SystemExit(resources.main())
'''


if __name__ == '__main__':
    unittest.main()
