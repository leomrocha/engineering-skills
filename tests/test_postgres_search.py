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
import unicodedata
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'benchmarks'), str(ROOT / 'tests'), str(ROOT / 'kb'), str(ROOT)]
import postgres_fixture as fixture  # noqa: E402
import postgres_search  # noqa: E402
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


def fixture_collection(place):
    """The collection as its reader opens it, in this process."""
    import postgres_store
    from collection_store import PROFILE_DEFAULTS
    return postgres_store.Collection({**PROFILE_DEFAULTS, **place.server.profile(place.project.home, place.reader), 'name': 'reader'}, EL)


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
        for name in ('postgres_store', 'postgres_search', 'word_rules'):
            tree = ast.parse((ROOT / f'kb/{name}.py').read_text(encoding='utf-8'))
            names = {alias.name for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names} | {
                node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
            self.assertNotIn('sqlite3', names, name)
            self.assertFalse([node.lineno for node in ast.walk(tree) if isinstance(node, ast.Name) and node.id == 'sqlite3'], name)

    def test_a_match_has_the_structure_of_the_word_index_of_a_file(self):
        found, phrases = postgres_search.parse_match('{title body} : ^"a b" AND ("c"* OR "d ""e""") NOT ("f")')
        self.assertEqual(found, ('AND', 0, ('NOT', ('OR', 1, 2), 3)))
        self.assertEqual(phrases, [('a b', False, True, (1, 2)), ('c', True, False, None), ('d "e"', False, False, None), ('f', False, False, None)])
        for text in ('"a', 'a', '("a"', '"a" "b"', 'NEAR("a" "b")'):
            with self.subTest(text=text), self.assertRaises(sqlite3.OperationalError):
                postgres_search.parse_match(text)


# The index of a collection as sets of values, without the numbers of the rows.
STATE = dict(
    words='SELECT r.kind, r.id, t.field, t.text, w.word, w.weight FROM {0}.kb_word w JOIN {0}.kb_word_record r USING(record) JOIN {0}.kb_search_text t USING(text_id)',
    sizes='SELECT r.kind, r.id, s.size, s.runs FROM {0}.kb_word_size s JOIN {0}.kb_word_record r USING(record)',
    vocabulary='SELECT word, documents FROM {0}.kb_vocabulary', total='SELECT documents, size, runs FROM {0}.kb_word_total')


class Place(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        if REASON:
            raise unittest.SkipTest(REASON)
        cls.place = server_search.Place()
        cls.addClassCleanup(cls.place.close)
        cls.place.move(EL)
        cls.db, cls.schema = cls.place.server.db, cls.place.schema(EL)

    def state(self):
        return {name: sorted(self.db.execute(query.format(self.schema)).fetchall()) for name, query in STATE.items()}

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


class Earlier(Place):
    def test_a_collection_of_an_earlier_program_answers_and_a_load_gives_it_the_index(self):
        calls = [dict(term=term) for term in ('fuse', 'relay coil', 'bobinne', '5 MΩ', 'noise of a drive')] + [dict(term='sulat', mode='substring'), dict(term='ferr*', mode='wildcard')]
        before, state = self.ask(*calls), self.state()
        rows = self.db.execute(f'SELECT kind, id, field, text FROM {self.schema}.kb_search_text').fetchall()
        self.db.execute(f'DROP TABLE {", ".join(f"{self.schema}.{name}" for name in postgres_search.SEARCH_TABLES)} CASCADE')
        self.db.execute(f'CREATE TABLE {self.schema}.kb_search_text(kind text, id text, field text, text text); ALTER TABLE {self.schema}.kb_search_text OWNER TO {self.place.writer}; '
                        f'GRANT SELECT ON {self.schema}.kb_search_text TO {self.place.reader}')
        for name in ('kb_open()', 'kb_origin_visible(text[])', 'normalized(text)', 'kb_vector(text)', 'kb_words(text)', 'kb_count(text[],text[])', 'kb_count_records(bigint[])',
                     'kb_count_all()', 'kb_count_change()', 'kb_count_none()'):
            self.db.execute(f'DROP FUNCTION {self.schema}.{name} CASCADE')
        with self.db.cursor() as cursor:
            cursor.executemany(f'INSERT INTO {self.schema}.kb_search_text VALUES(%s,%s,%s,%s)', rows)
        self.assertEqual(plain(self.ask(*calls)), plain(before))
        self.place.load('load', EL, self.place.files[EL].with_suffix('.json'))
        self.assertEqual(plain(self.ask(*calls)), plain(before))
        self.assertEqual(self.state(), state)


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
