"""Write one knowledge collection into PostgreSQL: tables, batches, search texts and a connection for the load path.

Only a command with a server target loads this module. ServerConnection has the methods of sqlite3.Connection that
kb/ontology.py, kb/load_sources.py and kb/row_write.py use, so one set of rules writes both stores. kb/sqlite_forms.py changes
the SQL. kb/RESOURCES.md, section "Choose the storage of a project", describes the tables.

Each write transaction holds the lock of the collection and names the generation of its writer. The server refuses the
transaction of an earlier generation (SQLSTATE ES001), also for a statement of another program.
"""
from contextlib import contextmanager, suppress
import hashlib
from itertools import islice
import json
from pathlib import Path
import re
import socket
import sqlite3
import threading

from annotation_schema import public_annotations
from collection_store import StoreFault
from postgres_store import Session, driver, probe, statement_fault
from search_index import _normalize
import sqlite_forms
from sqlite_forms import lite

ROOT = Path(__file__).resolve().parent
SETTING = 'engineering_skills.generation'
REVISION = 'engineering_skills.revision'
LATE = 'ES001'
LOCK_SECONDS = 120
# The tables of a collection schema that hold no record of the file.
OWN_TABLES = ('kb_search_text', 'kb_state', 'kb_batch', 'kb_refused', 'kb_change', 'kb_origin', 'kb_text_vector', 'kb_text_part',
              'kb_operation', 'kb_publication', 'kb_publication_member')
# grant() gives no right on these tables. PUBLICATION_TABLES gives a reader its columns.
PRIVATE_TABLES = ('kb_refused', 'kb_origin', 'kb_batch', 'kb_change', 'kb_operation', 'kb_publication', 'kb_publication_member')
# Further columns of a change that name its search texts: a deleted row does not give them later.
CHANGE_COLUMNS = {'kb_meaning': ('entity_id',), 'media_segment': ('media_reference_id',)}
RECORDS = {'source_statement': ('statement', 'statement_id'), 'src_source_passage': ('passage', 'passage_id'), 'kb_fact': ('fact', 'fact_id'),
           'resource_revision': ('resource', 'resource_id'), 'resource_detail': ('resource', 'resource_id'),
           'media_reference': ('media', 'media_reference_id'), 'media_segment': ('media', 'media_reference_id'),
           'discovery_record': ('discovery', 'discovery_id')}
SEARCHED = {'statement': ('source_statement', 'statement_id'), 'passage': ('src_source_passage', 'passage_id'), 'fact': ('kb_fact', 'fact_id')}
STATEMENT_FIELDS = ('statement_id', 'statement_text', 'statement_kind', 'scope', 'limits')
PASSAGE_FIELDS = ('passage_id', 'summary', 'locator')
FACT_FIELDS = ('fact_id', 'subject', 'predicate', 'object')
TEXTS = 50_000        # rows of kb_search_text in one COPY
PAGE = 20_000

STATE_TABLES = """
CREATE TABLE {0}.kb_search_text(kind text NOT NULL, id text COLLATE "C" NOT NULL, field text NOT NULL, text text NOT NULL);
CREATE INDEX kb_search_text_record ON {0}.kb_search_text(kind, id);
CREATE TABLE {0}.kb_state(collection_id text NOT NULL, writer text NOT NULL, generation bigint NOT NULL, revision text NOT NULL);
CREATE TABLE {0}.kb_batch(table_name text NOT NULL, batch bigint NOT NULL, last_key text NOT NULL, rows bigint NOT NULL,
  refused bigint NOT NULL, sha256 text NOT NULL, loaded_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(table_name, batch));
CREATE TABLE {0}.kb_refused(table_name text NOT NULL, record_key text NOT NULL, column_name text, cause text NOT NULL, reason text NOT NULL,
  tools text NOT NULL, record text NOT NULL, refused_at timestamptz NOT NULL DEFAULT now(), batch bigint);
CREATE TABLE {0}.kb_change(change_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, revision text NOT NULL, table_name text NOT NULL,
  record_key jsonb NOT NULL, operation text NOT NULL, changed_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX kb_change_revision ON {0}.kb_change(revision);
CREATE TABLE {0}.kb_origin(kind text NOT NULL, name text NOT NULL, content text NOT NULL, position bigint NOT NULL, table_name text,
  PRIMARY KEY(kind, name));
CREATE TABLE {0}.kb_text_vector(model text NOT NULL, definition text NOT NULL, size integer NOT NULL, digest bytea NOT NULL,
  value real[] NOT NULL, PRIMARY KEY(model, definition, size, digest));
CREATE TABLE {0}.kb_text_part(kind text NOT NULL, id text COLLATE "C" NOT NULL, revision bigint NOT NULL, part bigint NOT NULL,
  digest bytea NOT NULL, facts text NOT NULL, PRIMARY KEY(kind, id, revision, part));
CREATE INDEX kb_text_part_digest ON {0}.kb_text_part(digest);"""
# The receipt of each write command: one row for each transaction that changed records. ended is true at its last one.
OPERATION_TABLE = """
CREATE TABLE IF NOT EXISTS {0}.kb_operation(operation_id text NOT NULL, command text NOT NULL, input_sha256 text NOT NULL, base_revision text NOT NULL,
  revision text NOT NULL, ended boolean NOT NULL, committed_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(operation_id, revision));"""
STATE_TABLES += OPERATION_TABLE
# The releases of kb/publication.py. A reader gets a member row when the row rules of its record show this record, and a publication
# with a visible member. The columns audience, release_sha256 and before are for the owner of the tables only.
PUBLICATION_TABLES = """
CREATE TABLE {0}.kb_publication(publication_id text PRIMARY KEY, publisher text NOT NULL, audience jsonb NOT NULL, base_revision text,
  revision text NOT NULL, release_sha256 text NOT NULL, checks jsonb NOT NULL, replaces text, published_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE {0}.kb_publication_member(publication_id text NOT NULL REFERENCES {0}.kb_publication, position bigint NOT NULL, member text NOT NULL,
  kind text NOT NULL, record_key jsonb NOT NULL, action text NOT NULL, sha256 text, closed jsonb NOT NULL, before jsonb, content bytea,
  PRIMARY KEY(publication_id, member));
CREATE FUNCTION {0}.kb_member_visible(kind text, record_key jsonb) RETURNS boolean STABLE LANGUAGE plpgsql AS $$
DECLARE place text[]; found boolean;
BEGIN
  IF kind = 'library' THEN RETURN true; END IF;
  place := CASE kind WHEN 'fact' THEN ARRAY['kb_fact', 'fact_id'] WHEN 'meaning' THEN ARRAY['kb_meaning', 'meaning_id']
    WHEN 'entity' THEN ARRAY['kb_entity', 'entity_id'] WHEN 'domain' THEN ARRAY['kb_domain', 'domain_id']
    WHEN 'passage' THEN ARRAY['src_source_passage', 'passage_id'] WHEN 'statement' THEN ARRAY['source_statement', 'statement_id']
    WHEN 'rule' THEN ARRAY['kb_inference_rule', 'rule_id'] END;
  IF place IS NULL THEN RETURN false; END IF;
  EXECUTE format('SELECT EXISTS (SELECT 1 FROM %I.%I WHERE %I=$1' || CASE kind WHEN 'rule' THEN ' AND version=$2' ELSE ' AND $2 IS NULL' END || ')',
    {1}, place[1], place[2]) INTO found USING record_key ->> 0, (record_key ->> 1)::bigint;
  RETURN found;
EXCEPTION WHEN insufficient_privilege THEN RETURN false;
END $$;
ALTER TABLE {0}.kb_publication ENABLE ROW LEVEL SECURITY;
ALTER TABLE {0}.kb_publication_member ENABLE ROW LEVEL SECURITY;
CREATE POLICY kb_visible ON {0}.kb_publication_member FOR SELECT USING ({0}.kb_member_visible(kind, record_key));
CREATE POLICY kb_visible ON {0}.kb_publication FOR SELECT USING (EXISTS (SELECT 1 FROM {0}.kb_publication_member m
  WHERE m.publication_id = kb_publication.publication_id));
CREATE POLICY kb_written ON {0}.kb_publication_member FOR INSERT WITH CHECK (true);
CREATE POLICY kb_written ON {0}.kb_publication FOR INSERT WITH CHECK (true);
GRANT SELECT(publication_id, publisher, base_revision, revision, checks, replaces, published_at) ON {0}.kb_publication TO PUBLIC;
GRANT SELECT(publication_id, position, member, kind, record_key, action, sha256, closed, content) ON {0}.kb_publication_member TO PUBLIC;"""

# The functions of SQLite that a CHECK or a statement of the load path uses. kb_key keeps an entry of a unique index short:
# PostgreSQL refuses an index entry above about 2,700 bytes.
FUNCTIONS = r"""
CREATE FUNCTION {0}.kb_json_valid(text) RETURNS boolean IMMUTABLE LANGUAGE sql AS $$ SELECT $1 IS JSON $$;
CREATE FUNCTION {0}.kb_json_type(text) RETURNS text IMMUTABLE LANGUAGE sql AS $$ SELECT CASE WHEN $1 IS JSON THEN
  CASE json_typeof($1::json) WHEN 'string' THEN 'text' WHEN 'number' THEN CASE WHEN $1 ~ '[.eE]' THEN 'real' ELSE 'integer' END
  WHEN 'boolean' THEN btrim($1, E' \t\r\n') ELSE json_typeof($1::json) END END $$;
CREATE FUNCTION {0}.kb_json_array_length(text) RETURNS bigint IMMUTABLE LANGUAGE sql AS $$ SELECT CASE WHEN $1 IS JSON ARRAY
  THEN json_array_length($1::json)::bigint WHEN $1 IS JSON THEN 0 END $$;
CREATE FUNCTION {0}.kb_json_extract(text, text[]) RETURNS text IMMUTABLE LANGUAGE sql AS $$ SELECT $1::json #>> $2 $$;
CREATE FUNCTION {0}.kb_json_inner(text, text[]) RETURNS text IMMUTABLE LANGUAGE sql AS $$ SELECT ($1::json #> $2)::text $$;
CREATE FUNCTION {0}.kb_json_array(VARIADIC text[]) RETURNS text IMMUTABLE LANGUAGE sql AS $$ SELECT array_to_json($1)::text $$;
CREATE FUNCTION {0}.kb_json_each(text) RETURNS TABLE(key text, value text) IMMUTABLE LANGUAGE sql AS $$
  SELECT (place - 1)::text, item #>> '{{}}' FROM json_array_elements(CASE WHEN $1 IS JSON ARRAY THEN $1::json ELSE '[]' END)
    WITH ORDINALITY AS list(item, place)
  UNION ALL SELECT pair.key, pair.value #>> '{{}}' FROM json_each(CASE WHEN $1 IS JSON OBJECT THEN $1::json ELSE '{{}}' END) AS pair $$;
CREATE FUNCTION {0}.kb_date(text) RETURNS text IMMUTABLE LANGUAGE sql AS $$
  SELECT CASE WHEN $1 ~ '^\d{{4}}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])($|[ T])' AND substr($1, 9, 2)::integer <= CASE
    WHEN substr($1, 6, 2) IN ('04','06','09','11') THEN 30 WHEN substr($1, 6, 2) <> '02' THEN 31
    WHEN left($1, 4)::integer % 4 = 0 AND (left($1, 4)::integer % 100 <> 0 OR left($1, 4)::integer % 400 = 0) THEN 29 ELSE 28 END
  THEN left($1, 10) END $$;
CREATE FUNCTION {0}.kb_typeof(anyelement) RETURNS text IMMUTABLE LANGUAGE sql AS $$ SELECT CASE WHEN $1 IS NULL THEN 'null'
  ELSE CASE pg_typeof($1)::text WHEN 'bigint' THEN 'integer' WHEN 'double precision' THEN 'real' WHEN 'bytea' THEN 'blob' ELSE 'text' END END $$;
CREATE FUNCTION {0}.kb_key(text) RETURNS text IMMUTABLE LANGUAGE sql AS $$ SELECT CASE WHEN octet_length($1) <= 300 THEN $1
  ELSE left($1, 20) || ' sha256 ' || encode(sha256(convert_to($1, 'UTF8')), 'hex') END $$;
CREATE FUNCTION {0}.kb_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE present text;
BEGIN
  SELECT CASE s.writer WHEN 'postgresql' THEN '' ELSE 'stage-' END || s.generation INTO present FROM {0}.kb_state s FOR SHARE;
  IF current_setting('engineering_skills.generation', true) IS DISTINCT FROM present THEN
    RAISE EXCEPTION USING ERRCODE = 'ES001', MESSAGE = 'the statement does not name the present generation of the writer';
  END IF;
  RETURN NULL;
END $$;
CREATE FUNCTION {0}.kb_note() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE old_row jsonb; new_row jsonb; old_key jsonb := '{{}}'; new_key jsonb := '{{}}'; name text;
BEGIN
  IF TG_OP <> 'INSERT' THEN old_row := to_jsonb(OLD); END IF;
  IF TG_OP <> 'DELETE' THEN new_row := to_jsonb(NEW); END IF;
  IF old_row = new_row THEN RETURN NULL; END IF;
  FOREACH name IN ARRAY TG_ARGV LOOP
    old_key := old_key || jsonb_build_object(name, old_row -> name);
    new_key := new_key || jsonb_build_object(name, new_row -> name);
  END LOOP;
  IF old_row IS NOT NULL AND (new_row IS NULL OR old_key <> new_key) THEN
    INSERT INTO {0}.kb_change(revision, table_name, record_key, operation)
      VALUES(current_setting('engineering_skills.revision'), TG_TABLE_NAME, old_key, lower(TG_OP));
  END IF;
  IF new_row IS NOT NULL THEN
    INSERT INTO {0}.kb_change(revision, table_name, record_key, operation)
      VALUES(current_setting('engineering_skills.revision'), TG_TABLE_NAME, new_key, lower(TG_OP));
  END IF;
  RETURN NULL;
END $$;"""


def quoted(name):
    from psycopg import sql
    return sql.Identifier(name)


def parameter_form(query):
    """The query for a call with values: the driver reads a percent sign in a quoted name as the start of a parameter mark."""
    from psycopg import sql
    if isinstance(query, sql.Composed):
        return sql.Composed(parameter_form(part) for part in query)
    if isinstance(query, sql.Identifier):
        text = query.as_string(None)
        return sql.SQL(text.replace('%', '%%')) if '%' in text else query
    return query


def form(text, *values, **names):
    from psycopg import sql
    return sql.SQL(text).format(*values, **names)


def short(name):
    return hashlib.sha256(name.encode()).hexdigest()[:12]


# Tables

def column_list(names):
    from psycopg import sql
    return sql.SQL(',').join(map(quoted, names))


def long_text(table, name):
    """True for a text column that no key and no reference holds: its values can be longer than an index entry."""
    held = [*table['key'], *(column for columns, _, _ in table['references'] for column in columns),
            *(column for key in table.get('referenced', ()) for column in key)]
    return name not in held and next(c['kind'] for c in table['columns'] if c['name'] == name) == 'text'


def constraint_names(table):
    """{constraint: (kind, SQLite text of the failure)} of the constraints that create_table writes."""
    name, mark = table['name'], short(table['name'])
    row = {f'k_{mark}': ('key', ', '.join(f'{name}.{column}' for column in table['key']))}
    row.update({f'u_{mark}_{place}': ('key', ', '.join(f'{name}.{column}' for column in key)) for place, key in enumerate(table['uniques'])})
    row.update({f'c_{mark}_{place}': ('check', text) for place, text in enumerate(table['checks'])})
    return row


def index_form(schema, table, name, unique, keys, condition=None):
    """The CREATE INDEX of the server for columns of a table. A long text of a plain index gets a hash index or its beginning."""
    from psycopg import sql
    parts, method = [], ''
    for column in keys:
        if not long_text(table, column):
            parts.append(quoted(column))
        elif unique:
            parts.append(form('{}.kb_key({})', quoted(schema), quoted(column)))
        elif len(keys) == 1:
            method = 'USING hash '
            parts.append(quoted(column))
        else:
            parts.append(form('left({}, 200)', quoted(column)))
    return form('CREATE {}INDEX {} ON {}.{} {}({}){}', sql.SQL('UNIQUE ' if unique else ''), quoted(name), quoted(schema),
                quoted(table['name']), sql.SQL(method), sql.SQL(',').join(parts), sql.SQL(f' WHERE {condition}' if condition else ''))


def table_forms(schema, table):
    """The statements that create one record table with its keys, checks and unique indexes. References follow after the rows."""
    from psycopg import sql
    mark, parts, after, left = short(table['name']), [], [], []
    for column in table['columns']:
        words = [quoted(column['name']), sql.SQL({'text': 'text COLLATE "C"'}.get(column['kind'], column['kind']))]
        if column['notnull']:
            words.append(sql.SQL('NOT NULL'))
        if column['default'] is not None and re.fullmatch(r"'(?:[^']|'')*'|[-+]? ?[\d.]+", column['default']):
            words.append(sql.SQL('DEFAULT ' + column['default']))
        parts.append(sql.SQL(' ').join(words))
    if table['rowid']:
        parts.append(sql.SQL('rowid bigint GENERATED BY DEFAULT AS IDENTITY UNIQUE'))
    if table['key']:
        empty = any(not c['notnull'] and not c['whole'] for c in table['columns'] if c['name'] in table['key'])
        parts.append(form('CONSTRAINT {} {} ({})', quoted(f'k_{mark}'), sql.SQL('UNIQUE' if empty else 'PRIMARY KEY'), column_list(table['key'])))
    for place, key in enumerate(table['uniques']):
        if key in table.get('referenced', ()):
            parts.append(form('CONSTRAINT {} UNIQUE ({})', quoted(f'u_{mark}_{place}'), column_list(key)))
            continue
        after.append(index_form(schema, table, f'u_{mark}_{place}', True, key))
        if long_text(table, key[0]):
            after.append(index_form(schema, table, f'h_{mark}_{place}', False, key[:1]))
    for place, text in enumerate(table['checks']):
        condition = sqlite_forms.check_text(text)
        if condition is None:
            left.append(dict(name=table['name'], kind='check', reason='the server has no form for this condition: ' + text))
        else:
            parts.append(form('CONSTRAINT {} CHECK ({})', quoted(f'c_{mark}_{place}'), sql.SQL(condition)))
    return [form('CREATE TABLE {}.{}({})', quoted(schema), quoted(table['name']), sql.SQL(', ').join(parts)), *after,
            form('CREATE TRIGGER kb_guard BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE ON {0}.{1} FOR EACH STATEMENT '
                 'EXECUTE FUNCTION {0}.kb_guard()', quoted(schema), quoted(table['name']))], left


def create_table(session, table):
    """Create one record table in the transaction of the caller. A condition that the server cannot compute with the types of
    the columns stays out with the other conditions of its table, and absent_checks names them."""
    session.run('SAVEPOINT new_table')
    try:
        for statement in table_forms(session.schema, table)[0]:
            session.send(statement)
    except driver().Error as error:
        if not table['checks'] or error.sqlstate not in ('42883', '42804', '42725', '22P02'):
            raise session.fault(error) from None
        session.run('ROLLBACK TO new_table')
        for statement in table_forms(session.schema, dict(table, checks=[]))[0]:
            session.run(statement)
    session.run('RELEASE new_table')


def absent_checks(session, tables):
    """The conditions of the tables that the server does not test."""
    held = {row['name'] for row in session.run('SELECT o.conname::text AS name FROM pg_constraint o JOIN pg_namespace n ON n.oid=o.connamespace '
                                               "WHERE n.nspname=%s AND o.contype='c'", [session.schema])}
    return [dict(name=table['name'], kind='check', reason='the server has no form for this condition: ' + text) for table in tables.values()
            for name, (kind, text) in constraint_names(table).items() if kind == 'check' and name not in held]


def same_types(session, tables):
    """True when each column on the server has the type that the values of the file need."""
    held = {(row['name'], row['field']): row['type'] for row in session.run(
        'SELECT c.relname::text AS name,a.attname::text AS field,format_type(a.atttypid,NULL) AS type FROM pg_class c '
        'JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_attribute a ON a.attrelid=c.oid WHERE n.nspname=%s AND a.attnum>0', [session.schema])}
    cut = sqlite_forms.server_name
    return all(held.get((cut(name), cut(column['name']))) == column['kind'] for name, table in tables.items() for column in table['columns'])


def next_rowid(session, table):
    """The number that the next row without a rowid gets, or None for the start value of a new table."""
    name, end = form('{}.{}', quoted(session.schema), quoted(table['name'])), 2**63 - 1
    last = session.one(form('SELECT max(rowid) FROM {}', name))
    if last == end:         # SQLite then takes a free number. Here it is the first one after the last gap
        last = session.one(form('SELECT max(rowid) FROM (SELECT rowid,lead(rowid) OVER (ORDER BY rowid) AS next FROM {}) r '
                                'WHERE next::numeric-rowid>1', name))
    return int(last) + 1 if last is not None and last > 0 else None


def reference_forms(schema, table):
    """The references of a table. NOT VALID keeps a stored row without its target, and a later write needs the target."""
    from psycopg import sql
    mark, actions = short(table['name']), {columns: sql.SQL('ON DELETE ' + action) for columns, action in table['deletes'].items()}
    return [form('ALTER TABLE {0}.{1} ADD CONSTRAINT {2} FOREIGN KEY ({3}) REFERENCES {0}.{4} ({5}) {6} DEFERRABLE INITIALLY IMMEDIATE NOT VALID',
                 quoted(schema), quoted(table['name']), quoted(f"f_{mark}_{short(' '.join((*columns, parent, *targets)))}"), column_list(columns), quoted(parent), column_list(targets),
                 actions.get(tuple(columns), sql.SQL('')))
            for columns, parent, targets in table['references']]


def note_columns(table):
    return list(dict.fromkeys((*(table['key'] or ['rowid']), *CHANGE_COLUMNS.get(table['name'], ()))))


def note_form(schema, table):
    from psycopg import sql
    return form('CREATE TRIGGER kb_note AFTER INSERT OR UPDATE OR DELETE ON {0}.{1} FOR EACH ROW EXECUTE FUNCTION {0}.kb_note({2})',
                quoted(schema), quoted(table['name']), sql.SQL(',').join(sql.Literal(sqlite_forms.server_name(name)) for name in note_columns(table)))


def plain_index(schema, tables, statement):
    """The server form of a CREATE INDEX statement of the file, or None."""
    name, owner, unique, parts, condition = sqlite_forms.parse_index(statement)
    table = tables.get(owner)
    if table is None or any(len(part) != 1 or part[0][0] == 'mark' for part in parts):
        return None
    keys = [sqlite_forms.name_of(part[0]) for part in parts]
    if not set(keys) <= {column['name'] for column in table['columns']}:
        return None
    condition = condition and sqlite_forms.check_text(sqlite_forms.joined(condition))
    return index_form(schema, table, name, unique, keys, condition)


# The session of a writer

class WriteSession(Session):
    """One connection for a writer. transaction() is one READ WRITE transaction with the lock of the collection.

    generation: the text that the guard of the record tables compares. A None opens no write to a record table."""

    opening = 'SET default_transaction_read_only=off'

    def __init__(self, profile, collection, schema=None, generation=None):
        self.collection, self.schema, self.generation, self.broken, self.lock_seconds = collection, schema, generation, None, LOCK_SECONDS
        super().__init__(profile)
        self.db.prepare_threshold = 5
        psycopg = driver()

        class Unknown(psycopg.adapt.Dumper):
            """A number without a type: the column gives it, as in SQLite."""

            def dump(self, value):
                return repr(int(value) if isinstance(value, bool) else value).encode()

            def quote(self, value):
                return self.dump(value)

        for kind in (int, float, bool):
            self.db.adapters.register_dumper(kind, Unknown)
        if schema:
            self.enter(schema)

    def enter(self, schema):
        self.schema = schema
        self.send(form('SET search_path TO {}, pg_temp', quoted(schema)))

    def fault(self, error):
        state = getattr(error, 'sqlstate', None) or ''
        name = self.profile['name']
        if state == LATE:
            return StoreFault('writer', 'another writer took the collection during this command: the server refused the write of the earlier generation')
        if state == '42501':
            return StoreFault('permission', f'the identity of profile {name} has no right to write a table of the collection')
        return statement_fault(name, error)

    def send(self, query, values=None, *, many=False, rows=None):
        """Run one statement and return its cursor. Errors of the driver stay errors of the driver, and a lost line is a StoreFault.

        rows: the class of the rows; the default is a dict."""
        psycopg = driver()
        if self.broken is not None:
            raise self.broken
        self.requests += 1
        if values is not None:
            query = parameter_form(query)
        cursor = self.db.cursor(row_factory=rows) if rows else self.db.cursor()
        try:
            with self.watch() as ended:
                return cursor.executemany(query, values) or cursor if many else cursor.execute(query, values)
        except (psycopg.Error, OSError) as error:
            state = getattr(error, 'sqlstate', None) or ''
            if ended.is_set():
                self.broken = self.silence()
            elif isinstance(error, OSError) or self.db.closed or state == LATE or state[:2] == '08' or state in ('57P01', '57P02', '57P03', '42501'):
                self.broken = self.fault(error)
            if self.broken is not None:
                raise self.broken from None
            raise

    def run(self, query, values=None):
        """The rows of a statement. Each error is a StoreFault."""
        try:
            cursor = self.send(query, values)
            return cursor.fetchall() if cursor.description else []
        except driver().Error as error:
            raise self.fault(error) from None

    def one(self, query, values=None):
        rows = self.run(query, values)
        return next(iter(rows[0].values())) if rows else None

    @contextmanager
    def watch(self):
        """A statement without a time limit goes on while the address of the server answers. Without an answer its line ends."""
        if self.seconds is not None:
            with super().watch() as ended:
                yield ended
            return
        ended, done = threading.Event(), threading.Event()

        def look():
            while not done.wait(self.grace):
                try:
                    probe(self.profile)
                except StoreFault:
                    if done.is_set():
                        return
                    ended.set()
                    with suppress(OSError):
                        self.line.shutdown(socket.SHUT_RDWR)
                    return

        thread = threading.Thread(target=look, daemon=True)
        thread.start()
        try:
            yield ended
        finally:
            done.set()

    def silence(self):
        if self.seconds is not None:
            return super().silence()
        self.profile['silent'], self.profile['outage'] = True, f"the server of profile {self.profile['name']} gives no answer"
        return StoreFault('outage', self.profile['outage'])

    @contextmanager
    def unlimited(self):
        """Give the statements of the block no time limit: an index or a comparison of a large table needs its time."""
        before, self.seconds = self.seconds, None
        limit = self.one("SELECT current_setting('statement_timeout')")
        self.run('SET statement_timeout=0')
        try:
            yield
        finally:
            self.seconds = before
            if self.broken is None and self.db.info.transaction_status.name != 'INERROR':
                self.run("SELECT set_config('statement_timeout', %s, false)", [limit])

    def begin(self):
        self.run('BEGIN ISOLATION LEVEL READ COMMITTED READ WRITE')
        try:
            before, self.seconds = self.seconds, None
            self.run(f"SET LOCAL statement_timeout={max(1, round(self.lock_seconds * 1000))}")
            self.run('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', [f"{self.profile['schema']} {self.collection}"])
            self.run('SET LOCAL statement_timeout TO DEFAULT')
            self.seconds = before
            if self.generation is not None:
                self.run('SELECT set_config(%s, %s, true)', [SETTING, str(self.generation)])
        except StoreFault as fault:
            self.rollback()
            if fault.cause == 'server' and self.broken is None:
                raise StoreFault('server', f'another writer holds the collection for more than {self.lock_seconds:g} s') from None
            raise

    def rollback(self):
        if self.broken is None:
            self.run('ROLLBACK')

    @contextmanager
    def transaction(self):
        self.begin()
        try:
            yield self
        except BaseException:
            self.rollback()
            raise
        self.run('COMMIT')

    def parts(self, table, columns, rows):
        """Write rows with one COPY for each part. rows can read the server: a part is complete before its COPY starts."""
        rows = iter(rows)
        while part := list(islice(rows, TEXTS)):
            self.lines(table, columns, part)

    def lines(self, table, columns, rows):
        """Write rows with COPY. No row can come from this connection."""
        psycopg = driver()
        if self.broken is not None:
            raise self.broken
        self.requests += 1
        try:
            with self.watch() as ended, self.db.cursor() as cursor, cursor.copy(
                    form('COPY {} ({}) FROM STDIN', table, column_list(columns))) as line:
                for row in rows:
                    line.write_row(row)
        except (psycopg.Error, OSError) as error:
            if ended.is_set():
                self.broken = self.silence()
            elif isinstance(error, OSError) or self.db.closed:
                self.broken = self.fault(error)
            if self.broken is not None:
                raise self.broken from None
            raise


# Batches of a file

class Undecoded(bytes):
    """A text of the file that is no UTF-8."""


def source_text(raw):
    try:
        return raw.decode()
    except UnicodeDecodeError:
        return Undecoded(raw)


def read_rows(db, query, values=()):
    """The rows of a file. A text that is no UTF-8 comes as Undecoded."""
    try:
        return db.execute(query, values).fetchall()
    except sqlite3.OperationalError as error:
        if 'decode' not in str(error).lower():
            raise
    before, db.text_factory = db.text_factory, source_text
    try:
        return db.execute(query, values).fetchall()
    finally:
        db.text_factory = before


def plain(value):
    """The JSON form of a value that JSON does not hold."""
    if isinstance(value, Undecoded):
        return {'text_bytes': value.hex()}
    return {'bytes': bytes(value).hex()}


def row_text(row):
    return json.dumps(row, default=plain, separators=(',', ':'))


def digest(rows):
    total = hashlib.sha256()
    for row in rows:
        total.update(row_text(row).encode() + b'\n')
    return total.hexdigest()


FORMS = {'text': str, 'bigint': int, 'double precision': (float, int), 'bytea': bytes}
REASONS = {'nul': 'the server cannot hold a text with a NUL character', 'encoding': 'the text is no valid UTF-8',
           'type': 'the server column holds another type', 'check': 'a condition of the table refuses the record',
           'key': 'the server cannot hold this key'}
CAUSES = {'23514': 'check', '23502': 'check', '23505': 'key', '54000': 'key', '22P05': 'nul', '22021': 'encoding', '22P02': 'type', '22003': 'type'}


def value_cause(kind, value):
    """The cause for which a column of the server cannot hold a value of the file, or None."""
    if value is None:
        return None
    if isinstance(value, Undecoded):
        return 'encoding'
    if not isinstance(value, FORMS[kind]):
        return 'type'
    if kind == 'text' and '\0' in value:
        return 'nul'
    if kind == 'double precision' and isinstance(value, int) and int(float(value)) != value:
        return 'type'
    return 'type' if kind == 'bigint' and not -2**63 <= value < 2**63 else None


def tools_of(table):
    """The tools of the knowledge server that lose a refused record of a table."""
    if table in ('source_document', 'document_edition', 'document_section'):
        return 'statements statement_source passages passage_source search_kbs'
    return {'source_statement': 'statements statement_source passages search_kbs', 'src_source_passage': 'passages passage_source search_kbs',
            'kb_fact': 'facts fact_record search_kbs', 'term_alias': 'statements search_kbs', 'subject': 'search_kbs', 'subject_alias': 'search_kbs',
            'statement_subject': 'search_kbs', 'kb_meaning': 'facts search_kbs', 'kb_meaning_form': 'facts search_kbs',
            'kb_lexical_form': 'facts search_kbs'}.get(table, '')


def stored_names(table):
    """The columns of the server rows of a table, in the order of the digest. The rowid stands first."""
    return (['rowid'] if table['rowid'] else []) + [column['name'] for column in table['columns']]


def order_columns(table):
    return ['rowid'] if table['rowid'] else table['key']


class TableSource:
    """The rows of one table of a file in the order of its key, by range."""

    def __init__(self, db, table):
        self.db, self.table, self.keys, self.names = db, table, order_columns(table), stored_names(table)
        columns = ','.join(name if name == 'rowid' else lite(name) for name in self.names)
        self.query, self.order = f'SELECT {columns} FROM {lite(table["name"])}', ','.join(name if name == 'rowid' else lite(name) for name in self.keys)

    def key(self, row):
        return [row[self.names.index(name)] for name in self.keys]

    def between(self, after, last=None, limit=-1):
        """The rows after a key, up to and with a last key."""
        where, values = [], []
        for sign, key in (('>', after), ('<=', last)):
            if key is not None:
                where.append(f"({self.order}){sign}({','.join('?' * len(key))})")
                values += key
        return read_rows(self.db, self.query + (' WHERE ' + ' AND '.join(where) if where else '') + f' ORDER BY {self.order} LIMIT ?', (*values, limit))

    def count(self):
        return self.db.execute(f'SELECT count(*) FROM {lite(self.table["name"])}').fetchone()[0]


def refusal(table, row, column, cause, reason=None):
    names = stored_names(table)
    key = [row[names.index(name)] for name in (table['key'] or order_columns(table))]
    return dict(table_name=table['name'], record_key=row_text(key), column_name=column, cause=cause, reason=reason or REASONS[cause],
                tools=tools_of(table['name']), record=row_text(dict(zip(names, row))))


def checked_rows(table, rows):
    """(rows that the types of the server can hold, refusals)."""
    kinds = (['bigint'] if table['rowid'] else []) + [column['kind'] for column in table['columns']]
    names, good, refusals = stored_names(table), [], []
    for row in rows:
        fault = next(((name, cause) for name, kind, value in zip(names, kinds, row) if (cause := value_cause(kind, value))), None)
        if fault is None:
            good.append(row)
        else:
            refusals.append(refusal(table, row, *fault))
    return good, refusals


def write_rows(session, table, rows):
    """Write rows with COPY. Return the refusals of the server: the rows of a refused part go in halves down to one row."""
    if not rows:
        return []
    psycopg, target = driver(), form('{}.{}', quoted(session.schema), quoted(table['name']))
    session.run('SAVEPOINT part')
    try:
        session.lines(target, stored_names(table), rows)
    except psycopg.Error as error:
        session.run('ROLLBACK TO part')
        state, detail = getattr(error, 'sqlstate', None) or '', getattr(error, 'diag', None)
        if state and state not in CAUSES or not state and not isinstance(error, psycopg.DataError):
            raise session.fault(error) from None
        if len(rows) == 1:
            _, text = constraint_names(table).get(getattr(detail, 'constraint_name', None) or '', ('', ''))
            found = re.findall(r'\w+', text) if state != '23505' else [part.rpartition('.')[2] for part in text.split(', ')]
            column = getattr(detail, 'column_name', None) or next((word for word in found if word in stored_names(table)), None)
            cause = CAUSES.get(state, 'type')
            reason = {'23514': f'CHECK constraint failed: {text}', '23502': f"NOT NULL constraint failed: {table['name']}.{column}",
                      '23505': f'UNIQUE constraint failed: {text}', '54000': 'the key is longer than an index of the server can hold'}.get(state)
            return [refusal(table, rows[0], column, cause, reason)]
        half = len(rows) // 2
        return write_rows(session, table, rows[:half]) + write_rows(session, table, rows[half:])
    session.run('RELEASE part')
    return []


def range_where(table, after, last):
    """(condition, values) of a key range of a server table."""
    from psycopg import sql
    keys, parts, values = column_list(order_columns(table)), [], []
    for sign, key in (('>', after), ('<=', last)):
        if key is not None:
            parts.append(form(f"({{}}) {sign} ({','.join(['%s'] * len(key))})", keys))
            values += key
    return (sql.SQL(' WHERE ') + sql.SQL(' AND ').join(parts) if parts else sql.SQL('')), values


def store_batch(session, table, number, after, last, rows, found):
    """Replace the rows of one key range and the row of kb_batch in one transaction."""
    name = table['name']
    good, refusals = checked_rows(table, rows)
    with session.transaction():
        where, values = range_where(table, after, last)
        session.run(form('DELETE FROM {}.{}', quoted(session.schema), quoted(name)) + where, values)
        refusals += write_rows(session, table, good)
        session.run('DELETE FROM kb_refused WHERE table_name=%s AND batch=%s', [name, number])
        if refusals:
            session.send('INSERT INTO kb_refused(table_name,record_key,column_name,cause,reason,tools,record,batch) VALUES(%(table_name)s,'
                         '%(record_key)s,%(column_name)s,%(cause)s,%(reason)s,%(tools)s,%(record)s,%(batch)s)',
                         [dict(row, batch=number) for row in refusals], many=True)
        session.run('INSERT INTO kb_batch(table_name,batch,last_key,rows,refused,sha256) VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT (table_name,batch) '
                    'DO UPDATE SET last_key=EXCLUDED.last_key, rows=EXCLUDED.rows, refused=EXCLUDED.refused, sha256=EXCLUDED.sha256, loaded_at=now()',
                    [name, number, row_text(last), len(rows), len(refusals), found])
        session.run("UPDATE kb_state SET revision='' WHERE revision<>''")
    return refusals


def forget_changed(source, session, tables, known):
    """Remove the rows of each stored range that the file changed. A record that moved to another range then finds its key free."""
    for name, batches in known.items():
        after, changed = None, []
        for stored in batches:
            last = json.loads(stored['last_key'])
            found = TableSource(source, tables[name]).between(after, last)
            if stored['sha256'] and (len(found) != stored['rows'] or digest(found) != stored['sha256']):
                changed.append((stored, after, last))
            after = last
        for stored, first, last in changed:
            with session.transaction():
                where, values = range_where(tables[name], first, last)
                session.run(form('DELETE FROM {}.{}', quoted(session.schema), quoted(name)) + where, values)
                session.run("UPDATE kb_batch SET sha256='' WHERE table_name=%s AND batch=%s", [name, stored['batch']])
                session.run("UPDATE kb_state SET revision='' WHERE revision<>''")
            stored['sha256'] = ''


def copy_batches(source, session, tables, batch_rows, report=None):
    """Bring each table of the server to the state of the open read transaction of a file.

    A stored batch keeps its key range. A range with another digest is written again, and rows after the last range give new
    batches. Return ({table: {rows, loaded, refused}}, {written, unchanged}). report gets the refusals of each written batch."""
    counts, batches = {}, dict(written=0, unchanged=0)
    known = {}
    for row in session.run('SELECT table_name,batch,last_key,rows,refused,sha256 FROM kb_batch ORDER BY table_name,batch'):
        known.setdefault(row['table_name'], []).append(row)
    forget_changed(source, session, tables, known)
    for name, table in tables.items():
        rows, after, number, total, refused = TableSource(source, table), None, 0, 0, 0

        def take(found, last, stored=None):
            nonlocal refused, total
            value = digest(found)
            total += len(found)
            if stored is not None and stored['sha256'] == value and stored['rows'] == len(found):
                refused += stored['refused']
                batches['unchanged'] += 1
                return
            refusals = store_batch(session, table, number, after, last, found, value)
            refused += len(refusals)
            batches['written'] += 1
            if report is not None and refusals:
                report(refusals)

        for stored in known.get(name, ()):
            last, number = json.loads(stored['last_key']), stored['batch']
            take(rows.between(after, last), last, stored)
            after = last
        while found := rows.between(after, limit=batch_rows or -1):
            number, last = number + 1, rows.key(found[-1])
            take(found, last)
            after = last
            if not batch_rows:
                break
        counts[name] = dict(rows=total, loaded=total - refused, refused=refused)
    return counts, batches


# Search texts

def search_texts(run, only=None):
    """The rows (kind, id, field, text) of kb_search_text: the texts of the word index of a file, one row for each text.

    run executes SQL of SQLite, on a file or on a ServerConnection. only: {kind: IDs}; without it the function reads each
    record in pages. The text has the form of search_index._normalize, and an empty text gives no row."""
    tables = {row[0] for row in run("SELECT name FROM sqlite_schema WHERE type='table'").fetchall()}
    for kind, (table, key) in SEARCHED.items():
        if table not in tables:
            continue
        if only is not None:
            ids = sorted(only.get(kind, ()))
            pages = (ids[place:place + PAGE] for place in range(0, len(ids), PAGE))
        else:
            pages = id_pages(run, table, key)
        for page in pages:
            yield from _texts(run, kind, table, key, json.dumps(page), tables)


def id_pages(run, table, key):
    pages = getattr(getattr(run, '__self__', None), 'key_pages', None)
    if pages is not None:
        yield from pages(table, key, PAGE)
        return
    last = ''
    while page := [row[0] for row in run(f'SELECT {key} FROM {table} WHERE {key}>? ORDER BY {key} LIMIT ?', (last, PAGE)).fetchall()]:
        yield page
        last = page[-1]


def _texts(run, kind, table, key, page, tables):
    chosen, found = f'{key} IN (SELECT value FROM json_each(?))', set()

    def add(ident, field, value):
        text = _normalize(str(value)) if value is not None else ''
        if text:
            found.add((kind, ident, field, text))

    fields = {'statement': STATEMENT_FIELDS, 'passage': PASSAGE_FIELDS, 'fact': FACT_FIELDS}[kind]
    noted = kind == 'fact' and 'annotations' in [row[1] for row in run('PRAGMA table_info(kb_fact)').fetchall()]
    for row in run(f"SELECT {','.join(fields)}{',annotations' if noted else ''} FROM {table} WHERE {chosen}", (page,)).fetchall():
        for field, value in zip(fields, row):
            add(row[0], field, value)
        notes = public_annotations(row[-1]) if noted else None
        if notes:
            add(row[0], 'annotations', ' '.join(str(notes[name]) for name in sorted(notes)))
    further = []
    if kind == 'statement':
        if 'term_alias' in tables:
            further.append(('alias', f'SELECT statement_id,label FROM term_alias WHERE {chosen}'))
        if {'statement_subject', 'subject'} <= tables:
            further.append(('subject', f'SELECT x.statement_id,s.name FROM statement_subject x JOIN subject s ON s.subject_id=x.subject_id WHERE x.{chosen}'))
            if 'subject_alias' in tables:
                further.append(('subject', f'SELECT x.statement_id,a.label FROM statement_subject x JOIN subject_alias a ON a.subject_id=x.subject_id WHERE x.{chosen}'))
    elif kind == 'fact' and {'kb_meaning', 'kb_meaning_form', 'kb_lexical_form'} <= tables:
        further = [('alias', f'SELECT DISTINCT t.fact_id,l.written_form FROM kb_fact t JOIN kb_meaning m ON m.entity_id=t.{side} JOIN kb_meaning_form f ON '
                             f'f.meaning_id=m.meaning_id JOIN kb_lexical_form l ON l.form_id=f.form_id WHERE t.{chosen}') for side in ('subject', 'object')]
    for field, query in further:
        for ident, value in run(query, (page,)).fetchall():
            add(ident, field, value)
    yield from sorted(found)


def dependents(db, changes):
    """({kind: IDs whose search texts can differ}, {kind: IDs of changed records}) for the rows (table, key) of kb_change."""
    by_table = {}
    for table, key in changes:
        by_table.setdefault(table, []).append(key)
    records, texts = {}, {kind: set() for kind in SEARCHED}
    for table, (kind, column) in RECORDS.items():
        records.setdefault(kind, set()).update(key[column] for key in by_table.get(table, ()) if key.get(column))
    for kind in SEARCHED:
        texts[kind] |= records[kind]
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'").fetchall()}

    def linked(query, values):
        return {row[0] for row in db.execute(query, (json.dumps(sorted(values)),)).fetchall()} if values else set()

    values = lambda table, column: {key[column] for key in by_table.get(table, ()) if key.get(column)}
    texts['statement'] |= values('term_alias', 'statement_id') | values('statement_subject', 'statement_id')
    if 'statement_subject' in tables:
        texts['statement'] |= linked('SELECT statement_id FROM statement_subject WHERE subject_id IN (SELECT value FROM json_each(?))',
                                     values('subject', 'subject_id') | values('subject_alias', 'subject_id'))
    if {'kb_fact', 'kb_meaning', 'kb_meaning_form', 'kb_lexical_form'} <= tables:
        meanings = values('kb_meaning_form', 'meaning_id') | linked(
            'SELECT meaning_id FROM kb_meaning_form WHERE form_id IN (SELECT value FROM json_each(?))', values('kb_lexical_form', 'form_id'))
        entities = values('kb_meaning', 'entity_id') | linked('SELECT entity_id FROM kb_meaning WHERE meaning_id IN (SELECT value FROM json_each(?))', meanings)
        for side in ('subject', 'object'):
            texts['fact'] |= linked(f'SELECT fact_id FROM kb_fact WHERE {side} IN (SELECT value FROM json_each(?))', entities)
    return texts, records


# The connection of the load path

class Rows:
    """The result of a statement, with the methods of sqlite3.Cursor that the load path uses."""

    lastrowid = None

    def __init__(self, rows=(), rowcount=-1, description=None):
        self.rows, self.rowcount, self.description, self.place = list(rows), rowcount, description, 0

    def fetchone(self):
        self.place += 1
        return self.rows[self.place - 1] if self.place <= len(self.rows) else None

    def fetchall(self):
        rows, self.place = self.rows[self.place:], len(self.rows)
        return rows

    def fetchmany(self, size=1):
        rows = self.rows[self.place:self.place + size]
        self.place += len(rows)
        return rows

    def __iter__(self):
        return iter(self.fetchone, None)


class ServerConnection:
    """The collection of a WriteSession behind the methods of sqlite3.Connection that the load path uses.

    folder: a folder with the files kb.json, checks.json and sources.jsonl of the collection. A statement outside a transaction
    commits by itself, a write opens a transaction, and commit writes the search texts and the revision of the change."""

    server = True
    row_factory = None

    def __init__(self, session, folder=None, write_mode='load'):
        self.session, self.folder, self.write_mode = session, folder, write_mode
        self.skipped, self.closed_statements, self.skipped_dates, self.replaced_rows = {}, [], [], None
        self.total_changes, self.in_transaction, self.revision, self.as_of, self.further = 0, False, None, None, {}
        self.known, self.version = None, 0
        self.always = False         # True: a transaction without a changed record gets a revision too
        self.operation = None       # the write command of kb/collection_load.py whose receipt each transaction writes
        self.read_layout()

    # The tables

    def read_layout(self):
        self.origin = self.session.run('SELECT kind,name,content,position,table_name,xmin::text AS change FROM kb_origin ORDER BY position')
        self.layout_mark = hashlib.md5(' '.join(row['change'] for row in sorted(self.origin, key=lambda row: (row['kind'], row['name']))).encode()).hexdigest()
        self.tables = {row['name']: dict(sqlite_forms.parse_table(row['content']), name=row['name']) for row in self.origin if row['kind'] == 'table'}
        sqlite_forms.resolve(self.tables)
        self.views = {row['name']: row['content'] for row in self.origin if row['kind'] == 'view'}
        self.names = {name: [column['name'] for column in table['columns']] for name, table in self.tables.items()}
        self.names['kb_origin'] = ['kind', 'name', 'content', 'position', 'table_name']
        self.keys = {name: table['key'] for name, table in self.tables.items()}
        self.failures = {name: value for table in self.tables.values() for name, value in constraint_names(table).items()}
        self.translated = {}

    def pragma(self, sql):
        found = re.fullmatch(r'(?is)\s*PRAGMA\s+(?:(\w+)\.)?(\w+)\s*(?:\(\s*["\']?([^"\')]+)["\']?\s*\)|=\s*(\S+))?\s*;?\s*', sql)
        schema, name, value, change = found.groups() if found else (None,) * 4
        name = (name or '').lower()
        if found is None or schema not in (None, 'main'):
            raise sqlite_forms.refused(sql)
        table = self.tables.get(value) if value else None
        if name == 'table_info' and value:
            return Rows((place, column['name'], column['declared'], int(column['notnull']), column['default'], column['key'])
                        for place, column in enumerate(table['columns'])) if table else Rows()
        if name == 'foreign_key_list' and value:
            return Rows((number, place, parent, column, target, 'NO ACTION', 'NO ACTION', 'NONE') for number, (columns, parent, targets) in
                        enumerate(table['references']) for place, (column, target) in enumerate(zip(columns, targets))) if table else Rows()
        if name == 'table_list' and not value:
            return Rows([('main', name, 'table', len(table['columns']), 0, 0) for name, table in self.tables.items()] +
                        [('main', name, 'view', 0, 0, 0) for name in self.views])
        if name == 'database_list':
            return Rows([(0, 'main', str(Path(self.folder) / 'collection') if self.folder else '')])
        if name == 'user_version':
            if change is None:
                return Rows([(int(next((row['content'] for row in self.origin if row['kind'] == 'pragma' and row['name'] == name), '0')),)])
            self.write_origin('pragma', name, str(int(change)))
            return Rows()
        if name == 'data_version':
            return Rows([(self.look(self.session.one('SELECT revision FROM kb_state')),)])
        if name == 'query_only' and change is None:
            return Rows([(0,)])
        if name == 'foreign_keys' and (change is None or change.lower() in ('on', '1')):
            return Rows([(1,)] if change is None else [])
        if name == 'defer_foreign_keys' and (change or '').lower() in ('on', '1'):
            self.start()
            self.send('SET CONSTRAINTS ALL DEFERRED')
            return Rows()
        if name == 'foreign_key_check':
            # The server refuses each new row without its target. The rows that came without a target stay, and compare counts them.
            if self.in_transaction:
                self.send('SET CONSTRAINTS ALL IMMEDIATE')
            return Rows()
        if name in ('busy_timeout', 'cache_size'):
            return Rows()
        raise sqlite_forms.refused(sql)

    def look(self, revision):
        """A number that changes when another connection changed the collection, as PRAGMA data_version."""
        if revision != self.known:
            self.known, self.version = revision, self.version + 1
        return self.version

    def identity(self):
        """The name of this collection for the receipts of kb/ingest_loop.py. A change of the writer keeps it."""
        return f"postgresql:{self.session.profile['name']}:{self.session.collection}"

    @contextmanager
    def held(self):
        """Hold the lock of the source batches of this collection over several transactions."""
        name = [f"source batch {self.session.profile['schema']} {self.session.collection}"]
        with self.session.unlimited():
            self.session.run('SELECT pg_advisory_lock(hashtextextended(%s, 0))', name)
        try:
            yield
        finally:
            if self.session.broken is None:
                self.session.run('SELECT pg_advisory_unlock(hashtextextended(%s, 0))', name)

    def write_origin(self, kind, name, content, table=None):
        self.start()
        self.send('INSERT INTO kb_origin(kind,name,content,position,table_name) VALUES(%s,%s,%s,(SELECT coalesce(max(position),0)+1 FROM kb_origin),%s) '
                  'ON CONFLICT (kind,name) DO UPDATE SET content=EXCLUDED.content', [kind, name, content, table])
        self.read_layout()

    # Statements

    def failure(self, error, sql):
        """The sqlite3 error with the text of SQLite for an error of the server."""
        psycopg = driver()
        state, detail = getattr(error, 'sqlstate', None) or '', getattr(error, 'diag', None)
        kind, text = self.failures.get(getattr(detail, 'constraint_name', None) or '', ('', ''))
        if state == '23503':
            return sqlite3.IntegrityError('FOREIGN KEY constraint failed')
        if state == '23505':
            return sqlite3.IntegrityError('UNIQUE constraint failed: ' + text)
        if state == '23514':
            return sqlite3.IntegrityError('CHECK constraint failed: ' + text)
        if state == '23502':
            return sqlite3.IntegrityError(f'NOT NULL constraint failed: {detail.table_name}.{detail.column_name}')
        if state == '54000':
            return sqlite3.IntegrityError('the value is longer than a key of the server can hold')
        if state[:2] == '22' or state == '42804' or not state and isinstance(error, psycopg.DataError):
            return sqlite3.DataError('the server cannot hold a text with a NUL character' if not state else
                                     'a value has another type than its column on the server')
        if not state and isinstance(error, psycopg.ProgrammingError):
            return sqlite3.InterfaceError('a value has a type that a table cannot hold')
        if state[:2] == '42':
            return sqlite_forms.refused(f'{sql} (SQLSTATE {state})')
        self.session.broken = self.session.fault(error)     # no fault of a record: each later statement gives it again
        return self.session.broken

    def send(self, query, values=None, *, many=False, sql=''):
        psycopg = driver()
        try:
            cursor = self.session.send(query, values, many=many, rows=psycopg.rows.tuple_row)
            return Rows(cursor.fetchall() if cursor.description and not many else (), cursor.rowcount, cursor.description)
        except psycopg.Error as error:
            raise self.failure(error, sql or str(query)) from None

    def start(self):
        """Open the transaction of a change with the lock and the generation of the writer."""
        if self.in_transaction:
            return
        if self.operation is not None:
            self.operation.begin()
        self.session.begin()
        self.in_transaction = True
        try:
            if self.operation is not None:
                self.operation.require_new()
            # Another process can have changed the tables before this transaction got the lock.
            if self.session.one('SELECT md5(string_agg(xmin::text,\' \' ORDER BY kind COLLATE "C",name COLLATE "C")) FROM kb_origin') != self.layout_mark:
                self.read_layout()
            state = self.session.run('SELECT writer,generation,revision FROM kb_state')[0]
            if state['writer'] == 'postgresql':
                if str(state['generation']) != str(self.session.generation):
                    raise StoreFault('writer', f"the present writer of the collection has the generation {state['generation']}, and this command "
                                               f'has {self.session.generation}: the command wrote nothing')
                self.look(state['revision'])
                generation, _, number = state['revision'].partition('.')
                self.revision = f'{generation}.{int(number) + 1}'
                self.session.run('SELECT set_config(%s,%s,true)', [REVISION, self.revision])
        except BaseException:
            self.rollback()
            raise

    def translate(self, sql):
        found = self.translated.get((sql, self.as_of))
        if found is None:
            views = {**self.views, **self.further}
            found = self.translated[sql, self.as_of] = sqlite_forms.translate(sql, views, self.names, self.as_of, self.keys)
        return found

    @staticmethod
    def named(values):
        return dict(values) if isinstance(values, dict) else {f'p{place}': value for place, value in enumerate(values, 1)}

    def execute(self, sql, values=()):
        word = sql.split(None, 1)[0].upper().rstrip(';') if sql.strip() else ''
        if word == 'PRAGMA':
            return self.pragma(sql)
        if word in ('BEGIN', 'COMMIT', 'END', 'ROLLBACK', 'SAVEPOINT', 'RELEASE'):
            return self.control(word, sql)
        query, first = self.translate(sql)
        change = first not in ('select', 'with')
        if change and not self.in_transaction:
            self.start()
            query, _ = self.translate(sql)
        found = self.send(query, self.named(values), sql=sql)
        if change:
            self.total_changes += max(found.rowcount, 0)
        return found

    def control(self, word, sql):
        name = re.fullmatch(r'(?i)\s*(?:SAVEPOINT|RELEASE(?:\s+SAVEPOINT)?|ROLLBACK(?:\s+TRANSACTION)?\s+TO(?:\s+SAVEPOINT)?)\s+(\w+)\s*;?\s*', sql)
        if name:
            if word == 'SAVEPOINT':
                self.start()
            self.send({'SAVEPOINT': 'SAVEPOINT ', 'RELEASE': 'RELEASE SAVEPOINT ', 'ROLLBACK': 'ROLLBACK TO SAVEPOINT '}[word] + name[1])
        elif word == 'BEGIN':
            if self.in_transaction:
                raise sqlite3.OperationalError('cannot start a transaction within a transaction')
            self.start()
        elif word == 'ROLLBACK':
            self.rollback()
        else:
            self.commit()
        return Rows()

    def executemany(self, sql, rows):
        rows = [self.named(row) for row in rows]
        if not rows:
            return Rows(rowcount=0)
        query, first = self.translate(sql)
        if first in ('select', 'with'):
            raise sqlite3.ProgrammingError('executemany takes a statement that changes rows')
        if not self.in_transaction:
            self.start()
            query, _ = self.translate(sql)
        found = self.send(query, rows, many=True, sql=sql)
        self.total_changes += max(found.rowcount, 0)
        return found

    def executescript(self, _):
        raise sqlite3.NotSupportedError('a collection of the server takes no SQL script')

    def create_function(self, name, count, function, deterministic=False):
        """as_of_date() gets a value for the later statements. The other functions of the reasoner have no caller on the server."""
        if name == 'as_of_date':
            self.as_of = (function(),)

    def key_pages(self, table, key, size):
        """The IDs of a table in pages, in the order of its key."""
        last = ''
        while page := [row[0] for row in self.send(form('SELECT {0} FROM {1} WHERE {0} > %s ORDER BY {0} LIMIT %s', quoted(key), quoted(table)),
                                                   [last, size]).rows]:
            yield page
            last = page[-1]

    def validate_rule(self, text):
        """Test the SQL of a rule body against the tables of the server. The function returns the count of its columns."""
        self.further = {'active_fact': 'CREATE VIEW active_fact AS SELECT * FROM kb_fact'}
        try:
            return len(self.execute('SELECT * FROM (' + text.strip().rstrip(';') + ') r LIMIT 0').description)
        except sqlite3.Error as error:
            raise ValueError('invalid rule body: ' + str(error)) from error
        finally:
            self.further = {}

    # The end of a transaction

    def finish(self):
        """Write the search texts of the changed records and the revision of this transaction."""
        self.send('SET CONSTRAINTS ALL IMMEDIATE')
        if self.revision is None:
            return
        changes = [(row[0], row[1]) for row in self.send('SELECT DISTINCT table_name,record_key FROM kb_change WHERE revision=%s', [self.revision]).rows]
        if not changes and not self.always:
            return
        texts, records = dependents(self, changes)
        for kind, ids in texts.items():
            if ids:
                self.session.run('DELETE FROM kb_search_text WHERE kind=%s AND id=ANY(%s)', [kind, sorted(ids)])
        self.session.parts(quoted('kb_search_text'), ('kind', 'id', 'field', 'text'), search_texts(self.execute, texts))
        for kind, ids in records.items():
            if ids:
                self.session.run('DELETE FROM kb_text_part WHERE kind=%s AND id=ANY(%s)', [kind, sorted(ids)])
        if texts['fact']:       # the text of a label fact can hold the further names of its entity
            self.session.run("DELETE FROM kb_text_part WHERE kind='fact' AND facts='names' AND id=ANY(%s)", [sorted(texts['fact'])])
        self.session.run('UPDATE kb_state SET revision=%s', [self.revision])
        self.session.run(form('UPDATE {}.kb_collection SET revision=%s WHERE collection_id=%s', quoted(self.session.profile['schema'])),
                         [self.revision, self.session.collection])
        if self.operation is not None:
            self.operation.receipt(self.revision)
        self.written = True

    def commit(self):
        if not self.in_transaction:
            return
        try:
            self.written = False
            self.finish()
            self.session.run('COMMIT')
        except BaseException:
            self.rollback()
            raise
        self.in_transaction = False
        if self.written:
            self.known = self.revision
            if self.operation is not None:
                self.operation.committed(self.revision)

    def rollback(self):
        if self.in_transaction:
            self.in_transaction = False
            self.session.rollback()
            self.read_layout() if self.session.broken is None else None

    def __enter__(self):
        return self

    def __exit__(self, kind, *_):
        self.commit() if kind is None else self.rollback()

    def close(self):
        self.session.close()

    # The present layer

    def update_layer(self, script=None):
        """Add the absent tables, columns, indexes and views of kb/schema.sql and kb/ontology.sql, or of another script.

        The server keeps the text of a word index and of a trigger for an export, and runs none of them.

        A table that needs a change of its stored rows stops the command with the name of the step. The transaction begins
        before the comparison of the tables, so two processes do not add the same table."""
        self.start()
        texts = [script] if script else [(ROOT / file).read_text() for file in ('schema.sql', 'ontology.sql')]
        statements, wanted = [text for part in texts for text in sqlite_forms.script(part)], {}
        for text in statements:
            if re.match(r'(?i)CREATE\s+TABLE', text):
                table = sqlite_forms.parse_table(text)
                wanted[table['name']] = table
        self.require_present_form(wanted)
        for name, table in wanted.items():
            stored = self.tables.get(name)
            if stored is None:
                continue
            for column in table['columns']:
                if column['name'] not in self.names[name]:
                    self.add_column(stored, column, next((r for r in table['references'] if r[0] == [column['name']]), None), wanted)
        absent = {name: table for name, table in wanted.items() if name not in self.tables}
        if absent:
            self.start()
            install(self.session, {**self.tables, **wanted}, absent)
            for name, table in absent.items():
                self.write_origin('table', name, table['sql'], name)
        held = {(row['kind'], row['name']): row['content'] for row in self.origin}
        for text in statements:
            other = re.match(r'(?i)CREATE\s+(VIRTUAL\s+TABLE|TRIGGER)\s+(\w+)', text)
            if other:
                kind = 'trigger' if other[1].lower() == 'trigger' else 'virtual'
                if (kind, other[2]) not in held:
                    self.write_origin(kind, other[2], text)
                continue
            found = re.match(r'(?i)CREATE\s+(?:UNIQUE\s+)?(INDEX|VIEW)\s+(\w+)(?:\s+ON\s+(\w+))?', text)
            if found is None or held.get((found[1].lower(), found[2])) == text:
                continue
            if found[1].lower() == 'index':
                if ('index', found[2]) in held:
                    continue
                self.start()
                index = plain_index(self.session.schema, self.tables, text)
                if index is not None:
                    self.session.run(index)
            self.write_origin(found[1].lower(), found[2], text, found[3] or found[2])

    def add_column(self, table, column, reference, wanted):
        from psycopg import sql
        self.start()
        words = [quoted(column['name']), sql.SQL('text COLLATE "C"' if column['kind'] == 'text' else column['kind'])]
        words += [sql.SQL('NOT NULL')] * column['notnull'] + ([sql.SQL('DEFAULT ' + column['default'])] if column['default'] else [])
        self.session.run(form('ALTER TABLE {}.{} ADD COLUMN {}', quoted(self.session.schema), quoted(table['name']), sql.SQL(' ').join(words)))
        text = f"{column['name']} {column['declared']}" + ' NOT NULL' * column['notnull'] + (f" DEFAULT {column['default']}" if column['default'] else '')
        text += f' REFERENCES {reference[1]}' if reference else ''
        action = wanted[table['name']]['deletes'].get((column['name'],)) if reference else None
        text += f' ON DELETE {action}' if action else ''
        self.write_origin('table', table['name'], sqlite_forms.with_column(table['sql'], text))
        table.update(self.tables[table['name']])
        if reference:
            place = next(place for place, row in enumerate(table['references']) if row[0] == [column['name']])
            self.session.run(reference_forms(self.session.schema, table)[place])

    def require_present_form(self, wanted):
        """Refuse a layer of an earlier version whose rows need a change that only kb/ontology.py makes on a file."""
        for name, table in wanted.items():
            stored = self.tables.get(name)
            if stored is None:
                continue
            columns, reasons = {column['name']: column for column in table['columns']}, []
            if stored['key'] != table['key'] or stored['uniques'] != table['uniques']:
                reasons.append('another key')
            reasons += [f"the column {column['name']} takes no empty value" for column in stored['columns']
                        if column['notnull'] and column['name'] in columns and not columns[column['name']]['notnull']]
            reasons += [f"the earlier column {column['name']}" for column in stored['columns']
                        if column['name'] not in columns and (name, column['name']) in (('kb_meaning', 'definition_status'), ('tmp_build_form_decision', 'form_id'))]
            reasons += [f"no column {column['name']}" for column in table['columns']
                        if column['name'] not in self.names[name] and column['notnull'] and column['default'] is None]
            reasons += ['an earlier condition of kind'] if name == 'kb_entity' and "'rdf_property'" not in stored['sql'] else []
            if reasons:
                raise StoreFault('schema', (
                    f"the table {name} of the collection has the form of an earlier version ({'; '.join(dict.fromkeys(reasons))}). The server takes no direct "
                    'write to it. Export the collection, make the file the writer, run kb/ontology.py --db FILE init or load once, and stage the file again'))


def install(session, tables, chosen, indexes=()):
    """Create tables of a collection whose writer is the server, with their references and triggers. Return the objects without a form."""
    left = []
    sqlite_forms.resolve(tables)
    for table in chosen.values():
        statements, without = table_forms(session.schema, table)
        left += without
        for statement in statements:
            session.run(statement)
    for table in chosen.values():
        for statement in (*reference_forms(session.schema, table), note_form(session.schema, table)):
            session.run(statement)
    for text in indexes:
        index = plain_index(session.schema, tables, text)
        if index is not None:
            session.run(index)
    return left
