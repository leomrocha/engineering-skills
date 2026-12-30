"""The PostgreSQL part of kb/database.py: write, read, search and list on a knowledge base, and its way in and out.

The schema kb_ALIAS holds one knowledge base: the tables of its SQLite file with the same names and columns. No column refuses an
absent value. The table sqlite_object holds the SQL texts of the file, so that export makes the same tables, indexes and views.

Each table has the column check_errors (jsonb): the rules that a row breaks, each with its column, value and reason. write tests
the rules in the text of the table and writes the reasons (kb/table_rules.py). export gives the file this column and the rules
that accept a reason when a row has one. Without a reason, the file has the texts of sqlite_object."""
from collections import Counter, namedtuple
from contextlib import closing, contextmanager
from pathlib import Path
import re

from catalog_search import REFERENCE_DEFAULT, SEARCH_DEFAULT, SEARCH_WIRE_LIMIT, compact_page, reference_row, reply_bytes
from collection_store import StoreFault, read_profiles, server_profile
from database import SqliteDatabase, fitted, open_database, table_columns
from excerpts import _patterns, cut, excerpt_size
from mcp_catalog import CASE_LIMIT, FACTS_WITH_ANNOTATIONS, LIST_TABLES, SEARCH, list_page, list_range, public_annotations, with_errors
from postgres_store import Session, WriteSession, driver, form, quoted, statement_fault
from row_write import ERROR_COLUMN, TIME_COLUMNS, shown_row
from search_index import ANY, ANY_BEGINNING, WORD, _normalize, word_steps
from server_admin import require_kind
from settings import count_limit
from table_rules import add_error_column, give_reasons, reason_tables, takes_reasons

SCHEMA = 'kb_'
BATCH = 5000        # rows of one round trip
KINDS = dict(statements='statement', passages='passage', facts='fact')
READS = dict(statement_source='statements', passage_source='passages', fact_record='facts')
TABLES = {tool: table.split()[1] for tool, table in LIST_TABLES.items()}
TEXTS = {TABLES[tool]: [field.rpartition('.')[2] for field in fields] for tool, (_, _, fields) in SEARCH.items()}
FILTERS = ('language', 'subject', 'annotation_filters', 'media_types', 'source_id', 'edition_id', 'source_kind', 'discovery_status', 'text_status')
# The fields that the search index of a SQLite file holds (_documents of kb/search_index.py) and that search_words does not hold.
NOT_SEARCHED = dict(statement='kind, scope, limits, alias, subject', passage='statement ID, alias, subject',
                    fact='names of the subject and the object, annotations')
# One object of the SQLite file. reasons: the table on the server has the column ERROR_COLUMN.
Stored = namedtuple('Stored', 'kind text reasons', defaults=(False,))
SEARCHED = 250_000      # characters of one record that the search reads: the server takes at most 1 MB for one tsvector


def server_type(declared):
    kind = declared.upper()
    return 'bigint' if 'INT' in kind else 'double precision' if re.search('REAL|FLOA|DOUB', kind) else 'bytea' if 'BLOB' in kind else 'text'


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


def lexemes(text):
    """The words of a normalized text as a tsvector: the same words as in the search index of SQLite."""
    return ' '.join(f"'{word[:500]}':{min(place, 16383)}" for place, word in enumerate(WORD.findall(text[:SEARCHED]), 1))


def word_query(groups):
    return ' & '.join('(' + ' | '.join(f"'{word[:500]}'" + (':*' if begins else '') for word, begins in group) + ')' for group in groups)


def tests(term, mode, key):
    """The conditions of a search in their order, as (rule, condition, its values, query of the typed words, query of the rank)."""
    text = _normalize(term)
    if not term.strip():
        return [('every record', 'true', [], '', '')]
    if mode == 'exact':
        return [('exact ID', f'{key}=%s', [term.strip()], '', '')]
    if mode == 'substring':
        return [('substring', 'position(%s IN search_text)>0', [text], '', '')]
    if mode == 'phrase':
        query = ' <-> '.join(f"'{word}'" for word in WORD.findall(text))
        return [('phrase', 'search_words @@ %s::tsquery', [query], query, query)]
    steps = [(rule, word_query(groups)) for rule, groups in word_steps(term)]
    every, some = ([step for step in steps if (step[0] in (ANY, ANY_BEGINNING)) == loose] for loose in (False, True))
    return [(part[-1][0], 'search_words @@ %s::tsquery', [part[-1][1]], part[0][1], part[-1][1]) for part in (every, some) if part]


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

    # The four operations

    def write(self, alias, table, rows):
        with self.writer(alias) as session, closing(open_database(':memory:')) as db:
            stored = self.enter(session, alias).get(table)
            if stored is None or stored.kind != 'table':
                raise ValueError(f'the knowledge base {alias} has no table {table}')
            db.execute(stored.text)
            columns = server_columns(table_columns(db, table), table, stored.text)
            if not stored.reasons:
                self.make(session, table, columns)      # an earlier program made this table
            return self.insert(session, table, columns, rows, stored.text)

    def insert(self, session, table, columns, rows, text=None):
        """Insert the rows. A row whose key exists stays as it is, and it gets an absent reason when its values are equal.
        text: the CREATE TABLE text whose rules the function tests. Without it, the rows come from a file that tested them."""
        from psycopg import sql
        lines, lacks = fitted(rows, columns)
        names = [column[1] for column in columns]
        place = names.index(ERROR_COLUMN) if ERROR_COLUMN in names else None
        if text and place is not None:
            lacks += give_reasons(text, columns, lines)
        if table in TEXTS:
            places = [names.index(name) for name in TEXTS[table]]
            for line in lines:
                text = _normalize(' '.join(str(line[place]) for place in places if line[place] is not None))
                lacks['the search reads the first 250,000 characters of a longer text'] += len(text) > SEARCHED
                line += [text, lexemes(text)]
            names += ['search_text', 'search_words']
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

    def records(self, session, objects, tool, tail, values):
        """The rows of a list tool with the columns that SQLite gives. place is the position of the row in its table."""
        select, key, _ = SEARCH[tool]
        if TABLES[tool] not in objects:
            raise ValueError(f'this knowledge base has no table {TABLES[tool]}')
        if tool == 'facts' and re.search(r'\bannotations\b', objects['kb_fact'].text):
            select = FACTS_WITH_ANNOTATIONS
        if objects[TABLES[tool]].reasons:
            select = with_errors(select, tool)
        rows = [shown_row(row) for row in session.run(
            select.replace('SELECT ', f"SELECT {key.rpartition('.')[0] or 'kb_fact'}.ctid::text AS place, ", 1) + tail, values)]
        for row in rows:
            public = public_annotations(row.pop('annotations', None))
            if public:
                row['annotations'] = public
        return rows

    def read(self, tool, args):
        with self.reader() as session:
            found = self.records(session, self.enter(session, args['kb']), READS[tool], f' WHERE {SEARCH[READS[tool]][1]}=%s', [args['id']])
        if not found:
            raise ValueError('unknown source ID')
        del found[0]['place']
        return dict(kb=args['kb'], result=found[0])

    def list(self, tool, args):
        limit, offset = list_range(args, CASE_LIMIT if tool == 'facts' else None)
        where, values = (' WHERE position(%s IN search_text)>0', [_normalize(args['term'])]) if args.get('term') else ('', [])
        with self.reader() as session:
            objects = self.enter(session, args['kb'])
            rows = self.records(session, objects, tool, f'{where} ORDER BY {SEARCH[tool][1]} COLLATE "C" LIMIT %s OFFSET %s',
                                [*values, None if limit < 0 else limit, offset])
            total = session.run(f'SELECT count(*) AS n FROM {TABLES[tool]}{where}', values)[0]['n']
        for row in rows:
            del row['place']
        return dict(kb=args['kb'], result=rows, page=list_page(args, rows, lambda: total, CASE_LIMIT if tool == 'facts' else None))

    def search(self, tool, args):
        """The matches of the records with the full-text search and the rank of PostgreSQL."""
        from psycopg import sql
        unknown = [name for name in FILTERS if args.get(name)]
        if unknown:
            raise ValueError(f"the search in PostgreSQL has no filter {', '.join(unknown)}")
        compact, term, mode = args.get('detail') == 'references', args.get('term') or '', args.get('mode') or 'auto'
        size, offset = count_limit(args.get('page_size'), REFERENCE_DEFAULT if compact else SEARCH_DEFAULT), args.get('offset', 0)
        kinds = args.get('kinds') or ([args['kind']] if args.get('kind') else [*KINDS.values()])
        with self.reader() as session:
            held = self.aliases(session)
            asked = args.get('sources') or ([] if compact else held)        # a compact search names its sources
            objects = {alias: self.enter(session, alias) for alias in asked if alias in held}
            places = [(alias, name) for alias in objects for name, kind in KINDS.items() if kind in kinds and TABLES[name] in objects[alias]]
            total, found = 0, []
            for number in range(len(tests(term, mode, ''))) if places else ():
                parts, values = [], []
                for alias, name in places:
                    key = SEARCH[name][1].rpartition('.')[2]
                    rule, condition, given, typed, ranked = tests(term, mode, key)[number]
                    parts.append(form('SELECT {}::text AS kb, {}::text AS tool, {} AS id, ctid::text AS place, search_words @@ %s::tsquery AS typed, '
                                      'ts_rank_cd(search_words, %s::tsquery) AS rank FROM {}.{} WHERE ', alias, name, quoted(key), quoted(SCHEMA + alias),
                                      quoted(TABLES[name])) + form(condition))
                    values += [typed, ranked, *given]
                union = sql.SQL(' UNION ALL ').join(parts)
                total = session.run(form('SELECT count(*) AS n FROM ({}) f', union), values)[0]['n']
                if total:
                    found = session.run(form('SELECT * FROM ({}) f ORDER BY typed DESC, rank DESC, kb, tool, id COLLATE "C" LIMIT %s OFFSET %s', union),
                                        [*values, size, offset])
                    break
            records = {}
            for alias, name in {(row['kb'], row['tool']) for row in found}:
                self.enter(session, alias)
                for row in self.records(session, objects[alias], name, f" WHERE {SEARCH[name][1].rpartition('.')[0] or 'kb_fact'}.ctid=ANY(%s::tid[])",
                                        [[row['place'] for row in found if (row['kb'], row['tool']) == (alias, name)]]):
                    records[alias, name, row.pop('place')] = row
        hits = [dict(kb=row['kb'], kind=KINDS[row['tool']], id=row['id'], revision=None, record=records[row['kb'], row['tool'], row['place']],
                     match_explanation=dict(method=f'PostgreSQL full text: {rule}', matched_fields=[])) for row in found]
        more = offset + len(hits) < total
        missed = [] if mode == 'exact' or not term.strip() else [f'{kind} ({NOT_SEARCHED[kind]})' for kind in KINDS.values() if kind in kinds]
        reply = dict(requested=asked, selected=asked, sources=[dict(kb=alias, outcome='incomplete' if missed else 'complete', index='ready') if alias in objects else dict(
            kb=alias, outcome='unavailable', reason=f'PostgreSQL holds no knowledge base {alias}') for alias in asked], linked=[], links=[],
            outcome='complete' if len(objects) == len(asked) and not missed else 'incomplete', searched=dict(
                kinds=[kind for kind in KINDS.values() if kind in kinds], not_there=[alias for alias in asked if alias not in objects],
                **(dict(outcome='incomplete', reason='the search in PostgreSQL does not read these fields: ' + '; '.join(missed)) if missed else {})),
            page=dict(offset=offset, page_size=size or 0, total=total, has_more=more, next_offset=offset + len(hits) if more and hits else None, snapshot=None))
        if not compact:
            return dict(reply, matches=hits)
        patterns, length, rows = _patterns(term), excerpt_size(args), []
        for hit in hits:
            fields = TEXTS[TABLES[next(name for name, kind in KINDS.items() if kind == hit['kind'])]][1:]
            rows.append(dict(reference_row(hit), excerpt=cut(' '.join(hit['record'][name] or '' for name in fields), patterns, length)))
        return compact_page(dict(reply, detail='references'), rows, 'matches', wire_limit=reply_bytes(args, SEARCH_WIRE_LIMIT))

    def inventory(self, tool, args):
        """The knowledge bases on the server, on the first page of the list."""
        with self.reader() as session:
            held = [alias for alias in self.aliases(session) if not args.get('aliases') or alias in args['aliases']]
        tools = ['search_kbs', *KINDS, *READS]
        rows = [] if args.get('offset') else [dict(kb=alias, availability='available', kinds=[*KINDS.values()], tools=tools, revision=None) for alias in held]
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
            session.run('CREATE TABLE IF NOT EXISTS sqlite_object(position bigint, type text, name text, sql text, PRIMARY KEY (type, name))')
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
        return dict(tables=tables, refused=[], lacks=lacks)

    def make(self, session, table, columns):
        """Make an absent table, its absent columns, the index of its key and the index of its words."""
        from psycopg import sql
        wanted = [(column[1], 'jsonb' if column[1] == ERROR_COLUMN else server_type(column[2])) for column in columns] + ([('search_text', 'text'), ('search_words', 'tsvector')] if table in TEXTS else [])
        session.run(form('CREATE TABLE IF NOT EXISTS {} ()', quoted(table)))
        session.run(form('ALTER TABLE {} {}', quoted(table), sql.SQL(', ').join(
            form('ADD COLUMN IF NOT EXISTS {} ', quoted(name)) + sql.SQL(kind) for name, kind in wanted)))
        key = [column[1] for column in sorted(columns, key=lambda column: column[5]) if column[5]]
        session.run(form('CREATE UNIQUE INDEX IF NOT EXISTS {} ON {} ({})', quoted(table + '_key'), quoted(table), sql.SQL(',').join(map(quoted, key))))
        if table in TEXTS:
            session.run(form('CREATE INDEX IF NOT EXISTS {} ON {} USING gin (search_words)', quoted(table + '_words'), quoted(table)))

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
                for table in [name for name, stored in objects.items() if stored.kind == 'table' and not outside_content(stored.text)]:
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
