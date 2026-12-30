"""The PostgreSQL part of kb/database.py: write, search and the calls of the knowledge server on a knowledge base, and its way in and out.

The schema kb_ALIAS holds one knowledge base: the tables and the views of its SQLite file with the same names and columns. No column
refuses an absent value. The table sqlite_object holds the SQL texts of the file, so that export makes the same tables, indexes and views.

Reader has the methods of a SQLite connection that the reading programs use. So the programs of the files read the server too: resources,
rules, proofs, meanings, media and page text. FUNCTIONS gives the server the functions of SQLite that their statements call.

The table search_document holds the words of each record, as kb/search_index.py collects them for a file. PostgreSQL ranks the matches.

Each table has the column check_errors (jsonb): the rules that a row breaks, each with its column, value and reason. write tests
the rules in the text of the table and writes the reasons (kb/table_rules.py). export gives the file this column and the rules
that accept a reason when a row has one. Without a reason, the file has the texts of sqlite_object."""
from collections import Counter, namedtuple
from contextlib import closing, contextmanager
import functools
import hashlib
import json
from pathlib import Path
import re
import sqlite3

from catalog_search import ID, REFERENCE_DEFAULT, SEARCH_DEFAULT, SEARCH_WIRE_LIMIT, compact_page, reference_row, reply_bytes, resolve
from collection_store import StoreFault, read_profiles, server_profile
from database import SqliteDatabase, fitted, open_database, table_columns
from discovery import describe_discoveries
from excerpts import _patterns, cut, excerpt_size
from file_cache import file_value
from mcp_catalog import CASE_TOOLS, capabilities, catalog_dispatch, records
from postgres_store import Session, WriteSession, driver, form, number, quoted, statement_fault
from resources import query as resource_query
from row_write import ERROR_COLUMN, TIME_COLUMNS
from search_index import ANY, ANY_BEGINNING, WORD, _documents, _normalize, documents_of, language_condition, word_steps
from server_admin import require_kind
from settings import count_limit
from table_rules import add_error_column, give_reasons, reason_tables, takes_reasons
from word_rules import folded

SCHEMA = 'kb_'
BATCH = 5000        # rows of one round trip
KINDS = ('statement', 'passage', 'fact', 'resource', 'media', 'discovery')
FILTERS = ('subject', 'annotation_filters', 'media_types', 'source_id', 'edition_id', 'source_kind', 'discovery_status', 'text_status')
# One object of the SQLite file. reasons: the table on the server has the column ERROR_COLUMN.
Stored = namedtuple('Stored', 'kind text reasons', defaults=(False,))
SEARCHED = 250_000      # characters of one record that the search reads: the server takes at most 1 MB for one tsvector
# The functions of SQLite and of the reading programs that PostgreSQL does not have under the same name. NORMALIZED adds normalized(text).
FUNCTIONS = """
CREATE OR REPLACE FUNCTION instr(text, text) RETURNS integer IMMUTABLE STRICT PARALLEL SAFE LANGUAGE sql AS $$ SELECT position($2 IN $1) $$;
CREATE OR REPLACE FUNCTION substr(text, bigint, bigint) RETURNS text IMMUTABLE STRICT PARALLEL SAFE LANGUAGE sql AS $$ SELECT substr($1, $2::integer, $3::integer) $$;
CREATE OR REPLACE FUNCTION json_extract(text, text) RETURNS text IMMUTABLE STRICT PARALLEL SAFE LANGUAGE sql AS $$
  SELECT jsonb_path_query_first($1::jsonb, $2::jsonpath) #>> '{}' $$;
CREATE OR REPLACE FUNCTION json_each(text) RETURNS TABLE(key bigint, value text) IMMUTABLE STRICT PARALLEL SAFE LANGUAGE sql AS $$
  SELECT place - 1, item #>> '{}' FROM jsonb_array_elements($1::jsonb) WITH ORDINALITY AS list(item, place) $$;
CREATE OR REPLACE FUNCTION as_of_date() RETURNS text STABLE PARALLEL SAFE LANGUAGE sql AS $$ SELECT nullif(current_setting('kb.as_of', true), '') $$;
CREATE OR REPLACE FUNCTION date(text) RETURNS text STABLE STRICT PARALLEL SAFE LANGUAGE sql AS $$
  SELECT CASE WHEN $1 ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}' AND pg_input_is_valid(left($1, 10), 'date') THEN left($1, 10) END $$;
CREATE OR REPLACE FUNCTION joined(text, text, text) RETURNS text IMMUTABLE PARALLEL SAFE LANGUAGE sql AS $$ SELECT concat_ws(coalesce($3, ''), $1, $2) $$;
CREATE OR REPLACE FUNCTION joined(text, text) RETURNS text IMMUTABLE PARALLEL SAFE LANGUAGE sql AS $$ SELECT concat_ws(',', $1, $2) $$;
CREATE OR REPLACE AGGREGATE group_concat(text, text) (SFUNC = joined, STYPE = text);
CREATE OR REPLACE AGGREGATE group_concat(text) (SFUNC = joined, STYPE = text);
CREATE COLLATION IF NOT EXISTS nocase (provider = icu, locale = 'und-u-ks-level2', deterministic = false)"""
# The changes of a SQLite statement for the server. The texts in quotes stay outside.
CHANGES = [(re.compile(pattern, re.I | re.S), text) for pattern, text in (
    (r'\bIS\s+NOT\s+(?!NULL\b|TRUE\b|FALSE\b|DISTINCT\b)', 'IS DISTINCT FROM '),
    (r'\bIS\s+(?!NOT\b|NULL\b|TRUE\b|FALSE\b|DISTINCT\b|JSON\b)', 'IS NOT DISTINCT FROM '),
    (r'\bCROSS\s+JOIN(?=\s+[\w.]+(?:\([^()]*\))?(?:\s+(?:AS\s+)?(?!ON\b|USING\b)\w+)?\s+(?:ON|USING)\b)', 'JOIN'),
    (r'\bLIMIT\s+([^\s)]+)', r'LIMIT nullif(\1, -1)'),
    (r'(\w+\.value)->>', r'(\1::jsonb)->>'),
    (r'\bchar\((\d+)\)', r'chr(\1)'),
    (r'\bjson_object\(', 'json_build_object('),
    (r'\browid\s*=\s*\?', 'ctid=?::tid'),     # a table on the server keeps the order of the file
    (r'\browid\b', 'ctid'),
    (r'\bmain\.', ''))]
TYPES = {str: '::text', bool: '::bigint', int: '::bigint', float: '::double precision', bytes: '::bytea'}
ABSENT = {'42P01': 'no such table', '42703': 'no such column', '42883': 'no such function'}      # the words of SQLite: the programs read them
WEIGHTS = (('A', 1), ('D', 2), ('B', 0, 3), ('C', 4))       # title, text, identifier and alias, subject


@functools.cache
def normalized_function():
    """normalized(text): _normalize of kb/word_rules.py on the server."""
    single, several, marks = folded()
    code = lambda number: f'\\u{number:04x}' if number < 0x10000 else f'\\U{number:08x}'
    text = "translate(normalize($1, NFKD), '" + ''.join(single) + "', '" + ''.join(single.values()) + "')"
    for char, small in several:
        text = f"replace({text}, '{char}', '{small}')"
    # A fold can change a mark into a letter (U+0345), so the marks go after the folds, as in _normalize.
    text = f"regexp_replace({text}, '[" + ''.join(f'{code(first)}-{code(last)}' for first, last in marks) + "]+', '', 'g')"
    space = r'[\t-\r\u1680\u001c-\u0020\u0085\u2028\u2029]+'
    return (r"""CREATE OR REPLACE FUNCTION normalized(text) RETURNS text IMMUTABLE STRICT PARALLEL SAFE LANGUAGE sql AS $kb$ SELECT CASE WHEN $1 ~ '^[ -~]*$'
  THEN btrim(regexp_replace(translate($1, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), ' +', ' ', 'g'), ' ')
  ELSE btrim(regexp_replace(""" + text + f", '{space}', ' ', 'g'), ' ') END $kb$")


@functools.lru_cache(maxsize=4000)
def server_sql(sql, types=()):
    """(the text of a SQLite statement for the server, the number of its value for a word search or None).

    types: the types of the values. PostgreSQL compares no text with a number, so each value gets its type."""
    texts, count = [], iter(range(1, len(types) + 1))

    def kept(match):
        texts.append(match[0].replace('%', '%%') if types else match[0])
        return f'\0{len(texts) - 1}\0'

    def value(match):
        place = int(match[1] or next(count))
        # A recursive query needs the order of the columns for its first text.
        order = ' COLLATE "C"' if types[place - 1] is str and re.search(r'\bSELECT\s+(\?\d*\s*,\s*)*$', match.string[:match.start()], re.I) else ''
        return f"%(p{place})s{TYPES.get(types[place - 1], '')}{order}"

    sql = re.sub(r"""'(?:[^']|'')*'|"(?:[^"]|"")*\"""", kept, sql)
    if types:
        sql = sql.replace('%', '%%')
    words = re.search(r'\bresource_fts\s+MATCH\s+\?', sql)
    if words:       # the word search of the resources: search_document has their words
        words = sql.count('?', 0, words.start()) + 1
        sql = re.sub(r'\bresource_fts\s+MATCH\s+\?', 'resource_fts.words @@ ?::tsquery', sql).replace('resource_fts.rank', f'-ts_rank_cd(resource_fts.words, ?{words}::tsquery)')
        sql = re.sub(r'\bJOIN\s+resource_fts\b', "JOIN (SELECT id AS resource_id, revision, words FROM search_document WHERE kind='resource') resource_fts", sql)
    for pattern, text in CHANGES:
        sql = pattern.sub(text, sql)
    return re.sub('\0(\\d+)\0', lambda match: texts[int(match[1])], re.sub(r'\?(\d+)?', value, sql) if types else sql), words


def word_match(text):
    """The word search of a full-text table ("one word" AND "another word") as a query of the server, without aliases and subjects."""
    parts = re.split(r'"((?:[^"]|"")*)"', text)
    phrases = ['(' + ' <-> '.join(f"'{word[:500]}':AD" for word in WORD.findall(_normalize(part.replace('""', '"')))) + ')' for part in parts[1::2]]
    return ''.join(phrase + dict(AND=' & ', OR=' | ').get(between.strip(), '') for phrase, between in zip(phrases, parts[2::2]))


class Row(tuple):
    """A row with the access of sqlite3.Row: by number, by slice and by name."""

    __slots__ = ()
    names = {}

    def keys(self):
        return list(self.names)

    def __getitem__(self, key):
        return tuple.__getitem__(self, self.names[key] if isinstance(key, str) else key)


def row_class(cursor):
    names = {}
    for place, column in enumerate(cursor.description or ()):
        names.setdefault(column.name, place)
    return type('Row', (Row,), dict(__slots__=(), names=names))


def shape_of(objects):
    """An empty SQLite database with the tables, columns and views of the server. It answers each question on the schema."""
    db = open_database(':memory:')
    db.row_factory = sqlite3.Row
    for name, count in (('as_of_date', 0), ('normalized', 1)):
        db.create_function(name, count, lambda *_: None, deterministic=True)
    for name, stored in objects.items():
        db.execute(stored.text)
        if stored.reasons and all(column[1] != ERROR_COLUMN for column in table_columns(db, name)):
            db.execute(f'ALTER TABLE "{name}" ADD COLUMN {ERROR_COLUMN} TEXT')
    return db


class Reader:
    """One knowledge base on the server with the methods of a SQLite connection that the reading programs use.

    revision names the state of the knowledge base: each write changes it. The programs keep a value of the server for one state."""

    in_transaction = False

    def __init__(self, session, alias, objects):
        from psycopg.adapt import Loader
        self.session, self.alias, self.shape, self.as_of = session, alias, shape_of(objects), ''
        self.start()
        for kind, change in ((16, lambda text: int(text == 't')), (1700, number), (114, str), (3802, str)):       # boolean, numeric, json, jsonb
            session.db.adapters.register_loader(kind, type('Changed', (Loader,), dict(load=lambda self, data, change=change: change(bytes(data).decode()))))

    def start(self):
        """Select the schema and read the revision in the present transaction."""
        self.session.run(form('SET LOCAL search_path TO {}', quoted(SCHEMA + self.alias)))
        revision, = self.session.run("SELECT set_config('kb.as_of', %s, true), obj_description(current_schema()::regnamespace, 'pg_namespace') AS text", [self.as_of])
        place = f"{self.session.profile['host']}:{self.session.profile['port']}/{self.session.profile['database']}/{self.alias}"
        self.revision = hashlib.sha256(f"{place} {revision['text']}".encode()).hexdigest()
        self.stamp = place, (self.revision,)

    def set_progress_handler(self, handler, steps):
        """Nothing: statement_seconds of the profile limits each statement on the server."""

    def create_function(self, name, count, function, deterministic=False):
        """The server has the functions of the reading programs. as_of_date() gets its date."""
        if name == 'as_of_date':
            self.as_of = function() or ''
            self.session.run("SELECT set_config('kb.as_of', %s, true)", [self.as_of])

    def execute(self, sql, values=()):
        if re.search(r'^\s*PRAGMA\b|\b(sqlite_schema|sqlite_master|pragma_\w+)\b|\bLIMIT 0\s*$', sql, re.I):
            return self.shape.execute(sql, values)
        text, words = server_sql(sql, tuple(map(type, values)))
        given = {f'p{place}': word_match(value) if place == words else value for place, value in enumerate(values, 1)}
        try:
            cursor = self.session.send(text, given or None)
        except driver().Error as error:
            if isinstance(self.session, WriteSession):
                raise
            for text in ('ROLLBACK', self.session.opening):     # the server ends a transaction at each error, and SQLite goes on
                self.session.run(text)
            self.start()
            raise sqlite3.OperationalError(f"{ABSENT.get(error.sqlstate, 'PostgreSQL refuses a statement')}: {error}") from error
        cursor.row_factory = row_class
        return cursor


def server_type(declared):
    kind = declared.upper()
    return 'bigint' if 'INT' in kind else 'double precision' if re.search('REAL|FLOA|DOUB', kind) else 'bytea' if 'BLOB' in kind else 'text COLLATE "C"'      # SQLite orders a text by its bytes


def server_columns(columns, table, text):
    """The columns of a table on the server: the columns of the file, and ERROR_COLUMN for each table that takes a reason."""
    if not takes_reasons(table, text) or any(column[1] == ERROR_COLUMN for column in columns):
        return columns
    return [*columns, (len(columns), ERROR_COLUMN, 'TEXT', 0, None, 0)]


def outside_content(text):
    """True for a full-text table that reads its content from another table: SQLite builds it again."""
    return bool(re.match(r'CREATE VIRTUAL', text, re.I) and re.search(r'\bcontent\s*=', text, re.I))


def stored_objects(db):
    """The rows (position, type, name, sql) of a SQLite file. The tables that a full-text table makes itself stay out."""
    own = {row[0] for row in db.execute("SELECT name FROM pragma_table_list WHERE schema='main' AND type='shadow'")}
    rows = [tuple(row) for row in db.execute("SELECT rowid,type,name,sql FROM sqlite_schema WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite!_%' ESCAPE '!'")]
    version = f"PRAGMA user_version={db.execute('PRAGMA user_version').fetchone()[0]}"
    return [row for row in rows if row[2] not in own] + [(0, 'pragma', 'user_version', version)]


def documents(source, only=None):
    """(kind, ID, revision, languages, texts) of each search document of a file or of a Reader. only: {kind: IDs}."""
    for kind, ident, revision, languages, _, *texts in _documents(source, only):
        yield kind, ident, revision or 0, languages, texts[:5]
    if source.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='discovery_record'").fetchone():
        import json
        chosen = '' if only is None else ' AND discovery_id IN (SELECT value FROM json_each(?))'
        for ident, language, title, *texts in source.execute('SELECT discovery_id,language,title,metadata_text,content,ngram_text FROM discovery_record '
                                                             "WHERE discovery_status<>'excluded'" + chosen,
                                                             () if only is None else (json.dumps(sorted(only.get('discovery', ()))),)):
            yield 'discovery', ident, 0, language or '', [ident, title or '', ' '.join(text or '' for text in texts), '', '']


def lexemes(texts):
    """The words of the texts of a record as a tsvector: the same words as in the search index of SQLite, with the weight of their text."""
    found = [(word, weight) for weight, *places in WEIGHTS for place in places for word in WORD.findall(_normalize(texts[place])[:SEARCHED])]
    return ' '.join(f"'{word[:500]}':{min(place, 16383)}{weight}" for place, (word, weight) in enumerate(found, 1))


def word_query(groups):
    return ' & '.join('(' + ' | '.join(f"'{word[:500]}'" + (':*' if begins else '') for word, begins in group) + ')' for group in groups)


def tests(term, mode):
    """The conditions of a search in their order, as (rule, condition, its values, query of the typed words, query of the rank)."""
    text = _normalize(term)
    if not term.strip():
        return [('every record', 'true', [], '', '')]
    if mode == 'exact':
        return [('exact ID', 'id=%s', [term.strip()], '', '')]
    if mode == 'substring':
        return [('substring', 'position(%s IN text)>0', [text], '', '')]
    if mode == 'phrase':
        query = ' <-> '.join(f"'{word}'" for word in WORD.findall(text))
        return [('phrase', 'words @@ %s::tsquery', [query], query, query)]
    steps = [(rule, word_query(groups)) for rule, groups in word_steps(term)]
    every, some = ([step for step in steps if (step[0] in (ANY, ANY_BEGINNING)) == loose] for loose in (False, True))
    return [(part[-1][0], 'words @@ %s::tsquery', [part[-1][1]], part[0][1], part[-1][1]) for part in (every, some) if part]


class PostgresDatabase:
    name = 'postgresql'

    def __init__(self, profile):
        self.profile = server_profile(profile, read_profiles())

    @contextmanager
    def reader(self):
        with closing(Session(self.profile)) as session:
            try:
                yield session
            except driver().Error as error:
                raise statement_fault(self.profile['name'], error) from None

    @contextmanager
    def writer(self, alias):
        """One transaction with the lock of the knowledge base. An error leaves the server as before."""
        with closing(WriteSession(self.profile, alias)) as session:
            try:
                with session.transaction(), session.unlimited():
                    require_kind(session, 'knowledge')
                    yield session
            except driver().Error as error:
                raise session.fault(error) from None

    def aliases(self, session):
        return [row['alias'] for row in session.run(
            'SELECT substr(n.nspname::text, %s) AS alias FROM pg_namespace n JOIN pg_class c ON c.relnamespace=n.oid '
            "WHERE starts_with(n.nspname::text, %s) AND c.relname='sqlite_object' ORDER BY 1", [len(SCHEMA) + 1, SCHEMA])]

    def enter(self, session, alias):
        """Select the schema of a knowledge base and return its objects {name: Stored} in the order of the SQLite file."""
        if alias not in self.aliases(session):
            raise StoreFault('absent', f'PostgreSQL holds no knowledge base {alias}: kb/database.py migrate copies it')
        session.run(form('SET LOCAL search_path TO {}', quoted(SCHEMA + alias)))
        return {row['name']: Stored(row['type'], row['sql'], row['reasons']) for row in session.run(
            'SELECT o.type, o.name, o.sql, EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid=to_regclass(quote_ident(o.name)) '
            'AND a.attname=%s) AS reasons FROM sqlite_object o ORDER BY o.position', [ERROR_COLUMN])}

    def opened(self, session, alias):
        """The Reader of a knowledge base."""
        objects = self.enter(session, alias)
        if not self.holds(session, 'search_document'):
            raise StoreFault('schema', f'an earlier program copied the knowledge base {alias}: a call of kb/database.py migrate or write brings it to the present form')
        return Reader(session, alias, objects)

    def readers(self, stack, aliases):
        """({alias: entry of the catalogue}, {alias: Reader}) of the knowledge bases on the server. stack closes their connections."""
        found = {}
        for alias in aliases:
            session = stack.enter_context(self.reader())
            if alias in self.aliases(session):
                found[alias] = self.opened(session, alias)
        return {alias: dict(kb=alias) for alias in found}, found

    @staticmethod
    def holds(session, table):
        return session.run('SELECT to_regclass(%s) IS NOT NULL AS found', [table])[0]['found']

    # The operations

    def write(self, alias, table, rows):
        with self.writer(alias) as session, closing(open_database(':memory:')) as db:
            objects = self.enter(session, alias)
            stored, lacks = objects.get(table), Counter()
            if stored is None or stored.kind != 'table':
                raise ValueError(f'the knowledge base {alias} has no table {table}')
            db.execute(stored.text)
            if new := not self.holds(session, 'search_document'):       # an earlier program copied this knowledge base
                self.prepare(session)
                with closing(shape_of(objects)) as shape:
                    for name in self.record_tables(objects):
                        self.make(session, name, server_columns(table_columns(shape, name), name, objects[name].text))
                lacks = self.make_views(session, self.enter(session, alias))
            done = self.insert(session, table, server_columns(table_columns(db, table), table, stored.text), rows, stored.text)
            self.index(session, alias, None if new else {table})
            return dict(done, lacks=done['lacks'] + lacks)

    @staticmethod
    def record_tables(objects):
        return [name for name, stored in objects.items() if stored.kind == 'table' and not outside_content(stored.text)]

    def insert(self, session, table, columns, rows, text=None):
        """Insert the rows. A row whose key exists stays as it is, and it gets an absent reason when its values are equal.
        text: the CREATE TABLE text whose rules the function tests. Without it, the rows come from a file that tested them."""
        from psycopg import sql
        lines, lacks = fitted(rows, columns)
        names = [column[1] for column in columns]
        place = names.index(ERROR_COLUMN) if ERROR_COLUMN in names else None
        if text and place is not None:
            lacks += give_reasons(text, columns, lines)
        insert = form('INSERT INTO {} AS t ({}) VALUES ({}) ON CONFLICT ', quoted(table), sql.SQL(',').join(map(quoted, names)),
                      sql.SQL(',').join([sql.Placeholder()] * len(names)))
        done = session.send(insert + form('DO NOTHING'), lines, many=True) if lines else None
        written = done.rowcount if done else 0
        reasons = [line for line in lines if line[place] is not None] if place is not None else []
        if reasons:
            joined = lambda names, one: sql.SQL(',').join(form(one, quoted(name)) for name in names)
            values = [column[1] for column in columns if column[1] not in (ERROR_COLUMN, *TIME_COLUMNS)]
            again = session.send(insert + form('({}) DO UPDATE SET {column}=EXCLUDED.{column} WHERE t.{column} IS NULL AND ROW({}) IS NOT DISTINCT '
                                 'FROM ROW({})', joined([column[1] for column in columns if column[5]], '{}'), joined(values, 't.{}'),
                                 joined(values, 'EXCLUDED.{}'), column=quoted(ERROR_COLUMN)), reasons, many=True)
            lacks['the row was there without its reason, and it has the reason now'] += again.rowcount
        return dict(written=written, kept=len(lines) - written, refused=[], lacks=+lacks)

    def index(self, session, alias, tables, file=None):
        """Write the search documents that read a row of this transaction in one of the tables, or each one for tables=None. Give the
        knowledge base its new revision. file: the SQLite file, when each row of the knowledge base comes from it."""
        only, source = None, file or self.opened(session, alias)
        if tables is not None:
            own = form('xmin=pg_current_xact_id()::xid')
            changed = lambda table, column: {row[column] for row in session.run(form(
                'SELECT DISTINCT {column} FROM {} WHERE {column} IS NOT NULL AND ', quoted(table), column=quoted(column)) + own)} if table in tables else set()
            only = dict(documents_of(source, {row[0] for row in source.execute("SELECT name FROM sqlite_schema WHERE type='table'")}, changed)[0],
                        discovery=changed('discovery_record', 'discovery_id'))
        found = documents(source, only)
        while part := [row for row, _ in zip(found, range(BATCH))]:
            session.send('INSERT INTO search_document(kind, id, revision, language, text, words) VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (kind, id, revision) '
                         'DO UPDATE SET language=EXCLUDED.language, text=EXCLUDED.text, words=EXCLUDED.words',
                         [(kind, ident, revision, languages, _normalize(' '.join(texts))[:SEARCHED], lexemes(texts))
                          for kind, ident, revision, languages, texts in part], many=True)
        revision, = session.run('SELECT pg_current_xact_id()::text AS now')
        session.run(form('COMMENT ON SCHEMA {} IS {}', quoted(SCHEMA + alias), revision['now']))

    def call(self, tool, args):
        """The reply of a tool of the knowledge server that reads one knowledge base."""
        with self.reader() as session:
            reader = self.opened(session, args['kb'])
            return self.dispatch(args['kb'], reader)({args['kb']: reader}, tool, args)

    def dispatch(self, alias, reader):
        """The dispatcher of the knowledge server for one knowledge base."""
        layers, tools = self.abilities(reader)
        return catalog_dispatch({alias: dict(kb=alias, layers=layers, tools=tools, _search='postgresql')}, resource_query)

    @staticmethod
    def abilities(reader):
        """The layers and the tools of a knowledge base on the server. The case tools write facts of their own, so they read the file."""
        layers, tools = file_value(reader, 'capabilities', lambda db: capabilities(db, file_checked=True, sealed=True))
        return layers, [tool for tool in tools if tool not in CASE_TOOLS]

    def search(self, tool, args):
        """The matches of the records with the full-text search and the rank of PostgreSQL."""
        from psycopg import sql
        unknown = [name for name in FILTERS if args.get(name)]
        if unknown:
            raise ValueError(f"the search in PostgreSQL has no filter {', '.join(unknown)}")
        compact, term, mode = args.get('detail') == 'references', args.get('term') or '', args.get('mode') or 'auto'
        size, offset = count_limit(args.get('page_size'), REFERENCE_DEFAULT if compact else SEARCH_DEFAULT), args.get('offset', 0)
        kinds = args.get('kinds') or ([args['kind']] if args.get('kind') else list(KINDS))
        if absent := [kind for kind in kinds if kind not in KINDS]:
            raise ValueError(f"the search in PostgreSQL has no kind {', '.join(absent)}")
        spoken, languages = language_condition('lower(language)', args['language']) if args.get('language') else ('true', [])
        spoken = form(' AND ' + spoken.replace('?', '%s'))
        with self.reader() as session:
            held = self.aliases(session)
            asked = args.get('sources') or ([] if compact else held)        # a compact search names its sources
            readers = {alias: self.opened(session, alias) for alias in asked if alias in held}
            snapshot = hashlib.sha256(json.dumps([
                {alias: reader.revision for alias, reader in readers.items()}, term, mode, kinds, args.get('language')]).encode()).hexdigest()
            if args.get('snapshot') not in (None, snapshot):
                raise ValueError('search snapshot changed; restart at offset 0')
            total, found = 0, []
            for rule, condition, given, typed, ranked in tests(term, mode) if readers else ():
                union = sql.SQL(' UNION ALL ').join(
                    form('SELECT {}::text AS kb, kind, id, revision, text, words FROM {}.search_document WHERE kind=ANY(%s) AND ', alias, quoted(SCHEMA + alias))
                    + form(condition) + spoken for alias in readers)
                values = [value for _ in readers for value in (kinds, *given, *languages)]
                total = session.run(form('SELECT count(*) AS n FROM ({}) f', union), values)[0]['n']
                if total:
                    found = session.run(form('SELECT kb, kind, id, revision, text FROM ({}) f ORDER BY words @@ %s::tsquery DESC, ts_rank_cd(words, %s::tsquery) DESC, '
                                             'kb, kind, id COLLATE "C", revision LIMIT %s OFFSET %s', union), [*values, typed, ranked, size, offset])
                    break
            hits = []
            for alias, reader in readers.items():
                self.enter(session, alias)
                dispatch = self.dispatch(alias, reader)
                for row in [row for row in found if row['kb'] == alias]:
                    revision = row['revision'] or None if row['kind'] == 'resource' else None
                    row['record'] = self.page(reader, row['id'], term) if row['kind'] == 'discovery' else resolve(
                        (alias, row['kind'], row['id'], revision), {alias: reader}, dispatch, records)
                    row['shown'] = revision if row['kind'] != 'media' else row['record'].get('revision')
        hits = [dict(kb=row['kb'], kind=row['kind'], id=row['id'], revision=row['shown'], record=row['record'],
                     match_explanation=dict(method=f'PostgreSQL full text: {rule}', matched_fields=[])) for row in found]
        more = offset + len(hits) < total
        reply = dict(requested=asked, selected=asked, sources=[dict(kb=alias, outcome='complete', index='ready', revision=readers[alias].revision) if alias in readers else dict(
            kb=alias, outcome='unavailable', reason=f'PostgreSQL holds no knowledge base {alias}') for alias in asked], linked=[], links=[],
            outcome='complete' if len(readers) == len(asked) else 'incomplete',
            page=dict(offset=offset, page_size=size or 0, total=total, has_more=more, next_offset=offset + len(hits) if more and hits else None, snapshot=snapshot))
        if not compact:
            return dict(reply, matches=hits)
        patterns, length = _patterns(term), excerpt_size(args)
        rows = [dict(reference_row(hit), excerpt=cut(row['text'].removeprefix(_normalize(row['id'])).strip(), patterns, length)) for hit, row in zip(hits, found)]
        return compact_page(dict(reply, detail='references'), rows, 'matches', wire_limit=reply_bytes(args, SEARCH_WIRE_LIMIT))

    @staticmethod
    def page(reader, ident, term):
        """The page record of a search, without its complete text."""
        place = reader.execute('SELECT ctid::text FROM discovery_record WHERE discovery_id=?', (ident,)).fetchone()
        return describe_discoveries(reader, dict(query=term, groups=[], question=set(WORD.findall(_normalize(term)))), [(place[0], 0, '')])[0]

    def inventory(self, tool, args):
        """The knowledge bases on the server, on the first page of the list."""
        rows = []
        with self.reader() as session:
            for alias in self.aliases(session) if not args.get('offset') else ():
                if not args.get('aliases') or alias in args['aliases']:
                    try:
                        reader = self.opened(session, alias)
                        kinds = [row[0] for row in reader.execute('SELECT DISTINCT kind FROM search_document ORDER BY 1')]
                        rows.append(dict(kb=alias, availability='available', kinds=kinds, tools=['search_kbs', *self.abilities(reader)[1]], revision=reader.revision))
                    except StoreFault as fault:
                        rows.append(dict(kb=alias, availability='unavailable', kinds=[], tools=[], revision=None, error=str(fault)))
        if args.get('detail') != 'references':
            return rows
        return dict(aliases=rows, page=dict(offset=args.get('offset', 0), limit=0, has_more=False, next_offset=None))

    # The way in and out

    def migrate(self, alias, path):
        """Copy each table of the SQLite file at path. A repeated call adds the rows whose key PostgreSQL does not hold."""
        tables, lacks = {}, Counter()
        with closing(open_database(path, 'ro')) as db, self.writer(alias) as session:
            db.execute('BEGIN')
            session.run(form('CREATE SCHEMA IF NOT EXISTS {}', quoted(SCHEMA + alias)))
            session.enter(SCHEMA + alias)
            first, new = not self.holds(session, 'sqlite_object'), not self.holds(session, 'search_document')
            session.run('CREATE TABLE IF NOT EXISTS sqlite_object(position bigint, type text, name text, sql text, PRIMARY KEY (type, name))')
            self.prepare(session)
            objects = stored_objects(db)
            session.send('INSERT INTO sqlite_object(position, type, name, sql) VALUES (%s,%s,%s,%s) ON CONFLICT (type, name) DO UPDATE '
                         'SET position=EXCLUDED.position, sql=EXCLUDED.sql', objects, many=True)
            for table, text in [(name, text) for _, kind, name, text in objects if kind == 'table' and not outside_content(text)]:
                names = [column[1] for column in table_columns(db, table)]
                columns = server_columns(table_columns(db, table), table, text)
                self.make(session, table, columns)
                rows = db.execute('SELECT ' + ','.join(f'"{name}"' for name in names) + f' FROM "{table}"')
                tables[table] = Counter(written=0, kept=0)
                while part := rows.fetchmany(BATCH):
                    done = self.insert(session, table, columns, [dict(zip(names, row)) for row in part])
                    tables[table].update(written=done['written'], kept=done['kept'])
                    lacks.update({f'{table}: {reason}': count for reason, count in done['lacks'].items()})
            lacks += self.make_views(session, self.enter(session, alias))
            self.index(session, alias, None if new else {table for table, done in tables.items() if done['written']}, db if first else None)
        return dict(tables=tables, refused=[], lacks=lacks)

    @staticmethod
    def prepare(session):
        """Make the table of the search documents and the functions of the reading programs in the schema of a knowledge base."""
        session.run('CREATE TABLE IF NOT EXISTS search_document(kind text, id text COLLATE "C", revision bigint, language text, text text, words tsvector, '
                    'PRIMARY KEY (kind, id, revision))')
        session.run('CREATE INDEX IF NOT EXISTS search_document_words ON search_document USING gin (words)')
        for text in (normalized_function(), *FUNCTIONS.split(';\n')):
            session.send(text)

    def make_views(self, session, objects):
        """Make the views of the file and an index for the first column of each of its indexes. Return a count of the views without a form."""
        from psycopg import sql
        lacks = Counter()
        with closing(shape_of(objects)) as shape:
            names = lambda name: [column[1] for column in table_columns(shape, name) if column[1] != 'rowid']
            for name, stored in objects.items():
                if stored.kind == 'index':      # a hash index takes a text of each length
                    table, = shape.execute('SELECT tbl_name FROM sqlite_schema WHERE type=? AND name=?', ('index', name)).fetchone()
                    column = shape.execute('SELECT name FROM pragma_index_info(?)', (name,)).fetchone()[0]
                    if column and not outside_content(objects[table].text):
                        session.run(form('CREATE INDEX IF NOT EXISTS {} ON {} USING hash ({})', quoted(f'{table}_{column}'), quoted(table), quoted(column)))
            views = [name for name, stored in objects.items() if stored.kind == 'view']
            for name in views:
                session.run(form('DROP VIEW IF EXISTS {} CASCADE', quoted(name)))
            for name in views:
                text = re.sub(r'\A.*?\bAS\b', '', objects[name].text, count=1, flags=re.I | re.S)
                source = lambda alias: re.search(rf'\b(?:FROM|JOIN)\s+(\w+)\s+(?:AS\s+)?{alias}\b', text, re.I)[1]
                text = re.sub(r'\b(\w+)\.\*', lambda match: ','.join(f'{match[1]}."{column}"' for column in names(source(match[1]))), text)
                text = re.sub(r'\bSELECT\s+\*\s+FROM\s+(\w+)', lambda match: 'SELECT ' + ','.join(f'"{column}"' for column in names(match[1])) + f' FROM {match[1]}', text)
                session.run('SAVEPOINT view')
                try:
                    session.send(form('CREATE VIEW {} ({}) AS ', quoted(name), sql.SQL(',').join(map(quoted, names(name)))) + sql.SQL(server_sql(text)[0]))
                except driver().Error as error:
                    session.run('ROLLBACK TO SAVEPOINT view')
                    lacks[f'PostgreSQL has no form of the view {name}: {str(error).splitlines()[0]}'] += 1
        return lacks

    def make(self, session, table, columns):
        """Make an absent table, its absent columns and the index of its key."""
        from psycopg import sql
        wanted = [(column[1], 'jsonb' if column[1] == ERROR_COLUMN else server_type(column[2])) for column in columns]
        session.run(form('CREATE TABLE IF NOT EXISTS {} ()', quoted(table)))
        session.run(form('ALTER TABLE {} DROP COLUMN IF EXISTS search_text CASCADE, DROP COLUMN IF EXISTS search_words CASCADE', quoted(table)))      # of an earlier program
        session.run(form('ALTER TABLE {} {}', quoted(table), sql.SQL(', ').join(
            form('ADD COLUMN IF NOT EXISTS {} ', quoted(name)) + sql.SQL(kind) for name, kind in wanted)))
        for row in session.run("SELECT attname FROM pg_attribute WHERE attrelid=to_regclass(quote_ident(%s)) AND NOT attisdropped "
                               "AND attcollation='pg_catalog.default'::regcollation", [table]):
            session.run(form('ALTER TABLE {} ALTER COLUMN {} TYPE text COLLATE "C"', quoted(table), quoted(row['attname'])))     # of an earlier program
        key = [column[1] for column in sorted(columns, key=lambda column: column[5]) if column[5]]
        session.run(form('CREATE UNIQUE INDEX IF NOT EXISTS {} ON {} ({})', quoted(table + '_key'), quoted(table), sql.SQL(',').join(map(quoted, key))))

    def export(self, alias, path):
        """Write the knowledge base into a new SQLite file with the tables, the indexes and the views of the first file."""
        path, tables, lacks, refused = Path(path), {}, Counter(), []
        if path.exists():
            raise ValueError(f'{path} exists, and export writes over no file')
        from psycopg import sql
        with self.reader() as session:
            objects = self.enter(session, alias)
            reasons = [form('SELECT 1 FROM {} WHERE {} IS NOT NULL', quoted(name), quoted(ERROR_COLUMN)) for name, stored in objects.items() if stored.reasons]
            found = reasons and session.run(sql.SQL(' UNION ALL ').join(reasons) + form(' LIMIT 1'))
            db = open_database(path, 'rwc')
            try:
                db.execute('BEGIN')
                for stored in objects.values():
                    if stored.kind == 'table':
                        db.execute(stored.text)
                if found:
                    add_error_column(db, reason_tables(db))
                for table in self.record_tables(objects):
                    names = [column[1] for column in table_columns(db, table) if column[1] != ERROR_COLUMN or objects[table].reasons]
                    tables[table] = 0
                    for part in session.parts(form('SELECT {} FROM {}', sql.SQL(',').join(map(quoted, names)), quoted(table)), BATCH):
                        done = SqliteDatabase.insert(db, table, part)
                        tables[table] += done['written']
                        refused += [dict(row, table=table) for row in done['refused']]
                        lacks.update({f'{table}: {reason}': count for reason, count in done['lacks'].items()})
                for stored in objects.values():
                    if stored.kind != 'table':
                        db.execute(stored.text)
                for name in [name for name, stored in objects.items() if stored.kind == 'table' and outside_content(stored.text)]:
                    db.execute(f'INSERT INTO "{name}"("{name}") VALUES(\'rebuild\')')
                for row in db.execute('SELECT "table", parent, count(*) FROM pragma_foreign_key_check GROUP BY 1, 2'):
                    lacks[f'{row[0]}: the reference to {row[1]} names an absent record. The knowledge server opens no file with such a row'] = row[2]
                db.commit()
            except BaseException:
                db.close()
                path.unlink(missing_ok=True)        # this call made the file
                raise
            db.close()
        return dict(tables=tables, refused=refused, lacks=lacks)
