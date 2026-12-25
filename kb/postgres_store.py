"""Read one knowledge collection from PostgreSQL: exact records, lists, the text search and row counts.

Only kb/collection_store.py loads this module, for a route with PostgreSQL. Each call of the knowledge server opens its own
connection with one read-only transaction, so a reply reads one revision and a removed right has effect at the next call.
kb/RESOURCES.md, section "Choose the storage of a project", describes the tables that a server must hold.
"""
from contextlib import contextmanager, suppress
import hashlib
import logging
import math
import os
from pathlib import Path
import re
import socket
import struct
import threading
import time

from annotation_schema import public_annotations
from catalog_ranking import UNSPACED_SCRIPT, rank
from collection_store import PROFILE_DEFAULTS, StoreFault, profile_password, profiles_file
from fact_attestations import OCCURRENCE_PREFIX
from search_index import ANY, ANY_BEGINNING, WORD, _normalize, _unspaced, word_steps

SSL_REQUEST = struct.pack('!ii', 8, 80877103)
BASE_TABLES = ('source_document', 'document_edition', 'document_section', 'source_statement')
ONTOLOGY_TABLES = ('src_source_passage', 'kb_fact')
SEARCH_TABLE = 'kb_search_text'
# Kind -> list tool, table and ID column of its records.
KINDS = {'statement': ('statements', 'source_statement', 'statement_id'), 'passage': ('passages', 'src_source_passage', 'passage_id'),
         'fact': ('facts', 'kb_fact', 'fact_id')}
LIST_KINDS = {tool: kind for kind, (tool, _, _) in KINDS.items()}
SOURCE_KINDS = {'statement_source': 'statement', 'passage_source': 'passage'}
COUNTS = {'documents': 'source_document', 'editions': 'document_edition', 'sections': 'document_section',
          'passages': 'src_source_passage', 'statements': 'source_statement', 'facts': 'kb_fact'}
# The parts of a record that a file gives and that this copy does not read. A reply names them: they are not empty.
ABSENT_FIELDS = {
    'statement': ('ontology_meanings', 'replaced_by_editions', 'record_state'),
    'passage': ('ingestion_outputs', 'source_digest', 'replaced_by_editions', 'record_state'),
    'fact': ('object_entity', 'direct_attestations', 'inferred_support', 'derivation', 'conflicts', 'replaced_by_editions', 'record_state'),
}
MODES = ('auto', 'exact', 'phrase', 'substring')
FILTERS = ('language', 'subject', 'media_types', 'annotation_filters', 'source_id', 'edition_id', 'source_kind',
           'discovery_status', 'text_status', 'vector_models')
# A passage is found by these search texts of its statement too, as in the word index of a file.
STATEMENT_TEXTS = ('statement_id', 'alias', 'subject')
UNSENDABLE = re.compile('[\0\ud800-\udfff]')
ENVIRONMENT = threading.Lock()
# The system asks an idle line for a sign of life. A lost computer then ends a statement without a time limit too.
REPEAT_SECONDS = 0.1, 0.3       # the pauses before the second and the third test of an address that gives no answer
KEEPALIVE = dict(keepalives=1, keepalives_idle=30, keepalives_interval=10, keepalives_count=3)


def driver():
    try:
        import psycopg
    except ImportError:
        raise StoreFault('driver', 'the PostgreSQL driver psycopg 3 is not installed for this Python; kb/RESOURCES.md names the '
                                   'package') from None
    logging.getLogger('psycopg').setLevel(logging.CRITICAL)       # its messages can hold the host and the user
    return psycopg


def probe(profile, seconds=None):
    """Ask the address for TLS as a client does. Return the network address that answered, or None for a socket.

    An address without an answer, or with another answer than S or N, is an outage. seconds: the limit; default connect_seconds."""
    host, port, seconds = profile['host'], profile['port'], seconds or profile['connect_seconds'] or None
    end = None if seconds is None else time.monotonic() + seconds
    silent = StoreFault('outage', f"the server of profile {profile['name']} gives no answer")
    if host.startswith('/'):
        targets = [(socket.AF_UNIX, socket.SOCK_STREAM, 0, f'{host}/.s.PGSQL.{port}')]
    else:
        try:
            targets = [(family, kind, number, address) for family, kind, number, _, address in
                       socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
        except (OSError, UnicodeError):
            raise silent from None
    for place, (family, kind, number, address) in enumerate(targets):
        left = None if end is None else (end - time.monotonic()) / (len(targets) - place)
        if left is not None and left <= 0:
            break
        try:
            with socket.socket(family, kind, number) as line:
                line.settimeout(left)
                line.connect(address)
                line.sendall(SSL_REQUEST)
                if line.recv(1) in (b'S', b'N'):
                    return None if host.startswith('/') else address[0]
        except OSError:
            continue
    raise silent


@contextmanager
def without_environment():
    """Hide the PG* variables: libpq and the driver read each of them for a value that the call leaves out."""
    with ENVIRONMENT:
        hidden = {name: os.environ.pop(name) for name in list(os.environ) if name.startswith('PG')}
        try:
            yield
        finally:
            os.environ.update(hidden)


CONNECTION_CAUSES = (
    ('certificate', ('certificate', 'does not support ssl', 'ssl error', 'tlsv1', 'ssl was required')),
    ('authentication', ('authentication', 'no password supplied', 'pg_hba.conf', 'not permitted to log in', 'role does not exist')),
    ('permission', ('database does not exist', 'permission denied')),
    ('outage', ('starting up', 'shutting down', 'in recovery', 'recovery mode', 'not yet accepting connections', 'terminating connection',
                'closed the connection', 'connection refused', 'connection reset', 'timeout', 'timed out', 'eof detected',
                'broken pipe', 'could not receive data', 'could not send data', 'network is unreachable', 'no route to host')),
)
CONNECTION_REASONS = {
    'certificate': 'the TLS connection to the server of profile {} is not trusted or not possible',
    'authentication': 'the server of profile {} refuses the identity',
    'permission': 'the database of profile {} is absent or gives this identity no access',
    'outage': 'the server of profile {} gives no answer',
    'server': 'the server of profile {} refuses the connection for a cause that this program does not know',
}


def connection_fault(name, error):
    """The cause of a failed connection. The driver gives no code, and its text names the host and the user."""
    text = ' '.join(re.sub(r'"[^"]*"|\'[^\']*\'', ' ', str(error)).casefold().split())
    cause = next((cause for cause, parts in CONNECTION_CAUSES if any(part in text for part in parts)), 'server')
    return StoreFault(cause, CONNECTION_REASONS[cause].format(name))


def connect(profile):
    """Open a connection. The profiles are read again for each call: after an outage, the other collections of the same
    profile get its cause in this call without a second wait."""
    if 'outage' in profile:
        raise StoreFault('outage', profile['outage'])
    try:
        return login(profile)
    except StoreFault as fault:
        if fault.cause == 'outage':
            profile['outage'] = str(fault)
        raise


def login(profile):
    """Open a connection. An address without an answer gets further tests inside connect_seconds, and each other cause ends at once."""
    psycopg, started, limit = driver(), time.monotonic(), profile['connect_seconds']
    password = profile_password(profile)
    for pause in (*REPEAT_SECONDS, None):
        left = limit - (time.monotonic() - started) if limit else None
        try:
            return login_once(psycopg, profile, password, left)
        except StoreFault as fault:
            if fault.cause != 'outage' or pause is None or limit and time.monotonic() - started + pause >= limit:
                raise
        time.sleep(pause)


def login_once(psycopg, profile, password, seconds):
    started, name = time.monotonic(), profile['name']
    address = probe(profile, seconds)
    left = max(1, math.ceil(seconds - (time.monotonic() - started))) if seconds else 2**31 - 1
    certificate = profile.get('sslrootcert')
    if certificate not in (None, 'system'):
        certificate = str(profiles_file().parent / Path(certificate).expanduser())
    options = f"-c statement_timeout={milliseconds(profile['statement_seconds'])} -c default_transaction_read_only=on -c search_path=pg_catalog"
    try:
        with without_environment():
            return psycopg.connect(
                '', host=profile['host'], hostaddr=address, port=profile['port'], dbname=profile['database'], user=profile['user'],
                password=password or '', passfile=os.path.join(os.sep, 'nonexistent', 'pgpass'), sslmode=profile['sslmode'],
                sslrootcert=certificate, gssencmode='disable', target_session_attrs='any', application_name='engineering-skills',
                client_encoding='UTF8', connect_timeout=left, options=options, autocommit=True,
                row_factory=psycopg.rows.dict_row, prepare_threshold=None, **KEEPALIVE)
    except (psycopg.Error, OSError, UnicodeError) as error:
        raise connection_fault(name, error) from None


def milliseconds(seconds):
    return max(1, math.ceil(seconds * 1000)) if seconds else 0


def statement_fault(name, error):
    state = getattr(error, 'sqlstate', None) or ''
    if not state and isinstance(error, (OSError, driver().OperationalError)) or state[:2] == '08' or state in ('57P01', '57P02', '57P03'):
        return StoreFault('outage', f'the server of profile {name} ended the connection during the call; the next call selects a copy again')
    if state == '42501':
        return StoreFault('permission', f'the identity of profile {name} has no right to read a table of the collection')
    if state in ('42P01', '42703', '3F000', '42883', '42804'):
        return StoreFault('schema', f'the tables of the collection on the server of profile {name} differ from the tables that this reader knows')
    if state == '57014':
        return StoreFault('server', f'the server of profile {name} stopped a statement at its time limit; statement_seconds of the profile sets it')
    return StoreFault('server', f"the server of profile {name} refuses a statement (SQLSTATE {state or 'unknown'})")


class Session:
    """One connection with one read-only transaction. requests counts each statement, also BEGIN and SET.

    seconds is the time that the client waits for one statement, or None without a limit. statement_timeout works on the
    server only, so it ends no wait on a line that forwards nothing."""

    opening = 'BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY'

    def __init__(self, profile):
        self.profile, self.requests, self.lost = profile, 0, None      # lost: the outage that ended the line
        # The server stops a statement after statement_seconds. The client waits longer for the message that says so.
        self.grace = profile['connect_seconds'] or PROFILE_DEFAULTS['connect_seconds']
        self.seconds = profile['statement_seconds'] + self.grace if profile['statement_seconds'] else None
        self.db = connect(profile)
        self.line = socket.fromfd(self.db.fileno(), -1, -1)
        try:
            self.run(self.opening)
        except BaseException:
            self.close()
            raise

    def run(self, query, values=None):
        psycopg = driver()
        for value in values or ():
            for text in value if isinstance(value, list) else (value,):
                if isinstance(text, str) and UNSENDABLE.search(text):
                    raise ValueError('the server cannot hold a text with a NUL character or an unpaired surrogate')
        if self.profile.get('silent'):
            self.lost = StoreFault('outage', self.profile['outage'])
            raise self.lost
        self.requests += 1
        try:
            with self.watch() as ended:
                cursor = self.db.execute(query, values)
                return cursor.fetchall() if cursor.description else []
        except (psycopg.Error, OSError) as error:
            fault = self.silence() if ended.is_set() else statement_fault(self.profile['name'], error)
            if fault.cause == 'outage':
                self.lost = fault
            raise fault from None

    @contextmanager
    def watch(self):
        """End the line when the block needs more than self.seconds. The event is set then."""
        ended = threading.Event()
        if self.seconds is None:
            yield ended
            return

        def end():
            ended.set()
            with suppress(OSError):
                self.line.shutdown(socket.SHUT_RDWR)

        timer = threading.Timer(self.seconds, end)
        timer.daemon = True
        timer.start()
        try:
            yield ended
        finally:
            timer.cancel()

    def silence(self):
        """The outage of a line without an answer. The open lines of the profile end too when its address is silent."""
        fault = StoreFault('outage', f"the server of profile {self.profile['name']} gave no answer to a statement within {self.seconds:g} s")
        self.profile['outage'] = str(fault)
        try:
            probe(self.profile)
        except StoreFault:
            self.profile['silent'] = True
        return fault

    def within(self, seconds):
        """Give each further statement this time at most."""
        limit, left = milliseconds(self.profile['statement_seconds']), milliseconds(max(seconds, 0.001))
        left = min(limit or left, left)
        self.run(f'SET LOCAL statement_timeout={left}')
        self.seconds = left / 1000 + self.grace

    def close(self):
        self.line.close()
        self.db.close()


# The columns of a collection schema that the identity can read. An unreadable table gives one row without a column.
COLUMNS = """
SELECT c.relname::text AS name, a.attname::text AS field, has_table_privilege(c.oid, 'SELECT') AS readable
FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
WHERE n.nspname=%s AND c.relkind IN ('r','p','v','m','f')"""

# The number of the server and of its database, or NULL without the right on the function. query_to_xml reads the function only
# when the right exists, so the value needs no statement of its own.
IDENTITY = r"""(SELECT CASE WHEN has_function_privilege('pg_catalog.pg_control_system()', 'EXECUTE') THEN
  substring(query_to_xml('SELECT system_identifier FROM pg_catalog.pg_control_system()', false, true, '')::text from '<system_identifier>(\d+)<')
  || ' ' || (SELECT oid FROM pg_catalog.pg_database WHERE datname=current_database())::text END)"""

COLLECTION = """
SELECT k.collection_id, k.schema_name, k.revision, k.title, {} AS identity,
       n.oid IS NOT NULL AS present, coalesce(has_schema_privilege(n.oid, 'USAGE'), false) AS usable
FROM {}.kb_collection k LEFT JOIN pg_catalog.pg_namespace n ON n.nspname=k.schema_name"""


def collection_rows(session, collection=None):
    from psycopg import sql
    query = sql.SQL(COLLECTION).format(sql.SQL(IDENTITY), sql.Identifier(session.profile['schema']))
    if collection is not None:
        return session.run(query + sql.SQL(' WHERE k.collection_id=%s'), [collection])
    return session.run(query + sql.SQL(' ORDER BY k.collection_id COLLATE "C"'))


def identity_digest(text):
    return None if text is None else hashlib.sha256(text.encode()).hexdigest()


def collections(profile):
    """The ID of each collection that the identity of a profile can read."""
    session = Session(profile)
    try:
        return [row['collection_id'] for row in collection_rows(session) if row['usable']]
    finally:
        session.close()


class Collection:
    """One readable collection. The methods return the records of kb/mcp_catalog.py with the same columns and order."""

    layers = ('statements', 'ontology')

    def __init__(self, profile, collection, staged=None):
        """staged: the schema of a copy that no reader sees yet. kb/collection_load.py compares it with its file."""
        self.collection, self.profile = collection, profile['name']
        self.session = session = Session(profile)
        try:
            rows = ([dict(usable=True, revision='', title=None, schema_name=staged, identity=None)] if staged else
                    collection_rows(session, collection))
            if not rows or not rows[0]['usable']:
                # One text for both causes: the reply does not tell that a hidden collection exists.
                if rows and not rows[0]['present']:
                    raise StoreFault('schema', f'the server of profile {self.profile} has no schema for the collection')
                raise StoreFault('permission', f'the server of profile {self.profile} gives this identity no collection with the ID {collection}')
            row = rows[0]
            self.revision, self.title, schema = row['revision'], row['title'], row['schema_name']
            self.identity, self.returned = identity_digest(row['identity']), None
            self.fields, hidden = {}, set()
            for column in session.run(COLUMNS, [schema]):
                (self.fields.setdefault(column['name'], set()).add(column['field']) if column['readable'] else hidden.add(column['name']))
            needed = BASE_TABLES + (ONTOLOGY_TABLES if any(name in self.fields or name in hidden for name in ONTOLOGY_TABLES) else ())
            if any(name in hidden for name in needed):
                raise StoreFault('permission', f'the identity of profile {self.profile} has no right to read a table of the collection')
            absent = [name for name in needed if name not in self.fields]
            if absent:
                raise StoreFault('schema', f'the collection on the server of profile {self.profile} has no table ' + ', '.join(absent))
            self.ontology = ONTOLOGY_TABLES[0] in needed
            # The exact tools work without the search table. The offline copy holds its text, so the denial counts for the copy.
            self.denied = 'permission' if SEARCH_TABLE in hidden else None
            from psycopg import sql
            session.run(sql.SQL('SET LOCAL search_path TO {}, pg_temp').format(sql.Identifier(schema)))
        except BaseException:
            session.close()
            raise
        from catalog_search import _token
        self.token = _token(['postgresql', collection, *(profile[name] for name in ('host', 'port', 'database', 'schema')), self.revision])

    @property
    def requests(self):
        return self.session.requests

    def close(self):
        self.session.close()

    @property
    def tools(self):
        return ['statements', 'statement_source', *(('facts', 'passages', 'passage_source') if self.ontology else ())]

    @property
    def supported(self):
        return [*self.tools, *(['fact_record'] if self.ontology else []), 'search_kbs']

    def kinds(self):
        return [kind for kind, (tool, _, _) in KINDS.items() if tool in self.tools]

    # Records

    def projection(self, kind):
        """The fixed SELECT, the key expression and the searched field names of one kind."""
        import mcp_catalog
        query, key, fields = mcp_catalog.SEARCH[KINDS[kind][0]]
        if kind == 'fact' and 'annotations' in self.fields['kb_fact']:
            query = mcp_catalog.FACTS_WITH_ANNOTATIONS
        return query, key, [field.rpartition('.')[2] for field in fields]

    def read(self, kind, where='', values=(), limit=None, offset=0):
        query, key, _ = self.projection(kind)
        return self.session.run(f'{query} {where} ORDER BY {key} COLLATE "C" LIMIT %s OFFSET %s', [*values, limit, offset])

    def shaped(self, kind, row, extensions=None):
        """The public record of one stored row."""
        record = dict(row)
        if kind == 'fact':
            if 'annotations' in record:
                annotations = public_annotations(record.pop('annotations'), extensions)
                if annotations is not None:
                    record['annotations'] = annotations
            # The server can lack the rule of the file that forbids an absent value.
            if (any((record[name] or '').startswith(OCCURRENCE_PREFIX) for name in ('subject', 'predicate'))
                    or record['object_kind'] == 'entity' and (record['object'] or '').startswith(OCCURRENCE_PREFIX)):
                record['record_role'] = 'source-evidence-occurrence'
        return record

    def digest(self, kind, row):
        """record_digest of kb/catalog_search.py for a row of read: equal content in a file has the same digest."""
        from catalog_search import record_digest
        tables = {KINDS[kind][1]: row, 'document_section': dict(row, locator=row.get('section_locator', row.get('locator'))),
                  'document_edition': row}
        return record_digest(None, kind, row[KINDS[kind][2]], rows=lambda table, key, columns, value, version=None: [
            {name: tables[table].get(name) for name in columns.split()}])

    def exact(self, kind, ident):
        """The stored row of one ID, or None."""
        rows = self.read(kind, f'WHERE {self.projection(kind)[1]}=%s', [ident])
        return rows[0] if len(rows) == 1 else None

    def searchable(self):
        if self.denied:
            raise StoreFault('permission', f'the identity of profile {self.profile} has no right to read the table {SEARCH_TABLE}, so a search text '
                                           'finds no record; the exact tools and the lists without a term work')
        if not {'kind', 'id', 'field', 'text'} <= self.fields.get(SEARCH_TABLE, set()):
            raise StoreFault('schema', f'the collection on the server of profile {self.profile} has no readable table {SEARCH_TABLE}, so '
                                       'a search text finds no record; the exact tools and the lists without a term work')

    def listed(self, tool, args, extensions=None, count=False):
        """The rows of a list tool, or their number. The term is a literal part of a field, as in the lists of a file."""
        from mcp_catalog import list_range
        kind = LIST_KINDS[tool]
        limit, offset = list_range(args)
        query, key, fields = self.projection(kind)
        where, values = '', []
        if args.get('term'):
            self.searchable()
            text = _normalize(args['term'])
            # The alias of a statement needs the complete text. The other names of a fact hold a part of it.
            alias = 'x.text=%s' if kind == 'statement' else 'strpos(x.text, %s)>0'
            where = (f'WHERE EXISTS (SELECT 1 FROM {SEARCH_TABLE} x WHERE x.kind=%s AND x.id={key} AND '
                     f"(x.field=ANY(%s) AND strpos(x.text, %s)>0 OR x.field='alias' AND {alias}))")
            values = [kind, fields, text, text]
        if count:
            return self.session.run(f'SELECT count(*) AS total FROM ({query} {where}) r', values)[0]['total']
        return [self.shaped(kind, row, extensions) for row in self.read(kind, where, values, None if limit < 0 else limit, offset)]

    def reply(self, name, args, extensions=None):
        """The result part of the reply of a tool that supported names."""
        from mcp_catalog import list_page
        if name in LIST_KINDS and name in self.tools:
            rows = self.listed(name, args, extensions)
            page = list_page(args, rows, lambda: self.listed(name, args, count=True))
            return dict(result=rows, page=page, revision=self.token, absent_fields=list(ABSENT_FIELDS[LIST_KINDS[name]]))
        kind = 'fact' if name == 'fact_record' and self.ontology else SOURCE_KINDS.get(name) if name in self.tools else None
        if kind is None:
            raise ValueError('unknown tool of a server collection: ' + name)
        row = self.exact(kind, args['id'])
        if row is None:
            raise ValueError('exact fact identity unavailable or ambiguous' if kind == 'fact' else 'unknown source ID')
        return dict(result=self.shaped(kind, row, extensions), revision=self.token, record_sha256=self.digest(kind, row),
                    absent_fields=list(ABSENT_FIELDS[kind]))

    def counts(self):
        """{count: rows} for each table that the collection holds."""
        return {name: self.session.run(f'SELECT count(*) AS total FROM {table}')[0]['total']
                for name, table in COUNTS.items() if table in self.fields}

    # Search

    def texts(self, kind, parts):
        """{ID: {field: [normalized text]}} of each visible record with one of the parts in its search text."""
        _, table, key = KINDS[kind]
        source = f'SELECT x.id, x.field, x.text FROM {SEARCH_TABLE} x JOIN {table} r ON r.{key}=x.id WHERE x.kind=%s'
        values = [kind]
        if kind == 'passage':
            source += (f' UNION ALL SELECT r.passage_id, x.field, x.text FROM {table} r JOIN source_statement s ON s.statement_id=r.statement_id '
                       f"JOIN {SEARCH_TABLE} x ON x.kind='statement' AND x.id=s.statement_id AND x.field=ANY(%s)")
            values.append(list(STATEMENT_TEXTS))
        found = {}
        for row in self.session.run(
                f'WITH texts AS NOT MATERIALIZED ({source}) SELECT id, field, text FROM texts WHERE id IN (SELECT id FROM texts '
                'WHERE EXISTS (SELECT 1 FROM unnest(%s::text[]) AS part(word) WHERE strpos(texts.text, part.word)>0))', [*values, parts]):
            found.setdefault(row['id'], {}).setdefault(row['field'], []).append(row['text'] or '')
        return found

    def matching(self, kind, mode, term):
        """[(rule, {ID: fields with a match})] of one kind, with the word rules and the words of the index of a file."""
        text = _normalize(term)
        if mode == 'auto':
            steps = word_steps(term)
            words = list(dict.fromkeys(word for _, groups in steps for group in groups for word, _ in group))
            records = {ident: [(field, value, set(WORD.findall(value))) for field, values in row.items() for value in values]
                       for ident, row in (self.texts(kind, words) if words else {}).items()}
            result = []
            for rule, groups in steps:
                found = {}
                for ident, texts in records.items():
                    hits = [{field for field, value, tokens in texts if any(holds(item, value, tokens) for item in group)} for group in groups]
                    if hits and all(hits):
                        found[ident] = sorted(set().union(*hits))
                result.append((rule, found))
            return result
        if mode == 'exact':
            test = lambda ident, field, value: field in (KINDS[kind][2], 'alias') and value == text
        elif mode == 'substring':
            text = _normalize(text.strip('" ')) or text
            test = lambda ident, field, value: text in value
        else:
            text = _normalize(text.strip('" ')) or text
            words, run = WORD.findall(text), bool(UNSPACED_SCRIPT.search(text))
            test = lambda ident, field, value: follows(words, WORD.findall(value)) or (run or not words) and text in value
        parts = WORD.findall(text) or [text] if mode == 'phrase' else [text]
        found = {}
        for ident, row in (self.texts(kind, parts) if text else {}).items():
            hits = sorted(field for field, values in row.items() if any(test(ident, field, value) for value in values))
            if hits:
                found[ident] = hits
        return [('', found)]

    def search(self, args, alias, extensions=None, seconds=None):
        """The complete order of the matches and the state of this source, as search_source of kb/catalog_search.py gives them."""
        state = dict(kb=alias, access='local', attempted=True, queried=True, index='postgresql', indexes=['postgresql'], match_count=0)
        def stop(reason, **more):
            return ServerRanking([]), dict(state, outcome='incomplete', reason=reason, _repeatable=True, **more)
        mode, term = args.get('mode') or 'auto', args.get('term', '')
        if mode not in MODES:
            return stop(f'the copy postgresql does not support the mode {mode}; it supports ' + ', '.join(MODES))
        filters = [name for name in FILTERS if args.get(name)]
        if filters:
            return stop('the copy postgresql does not support ' + ', '.join(filters) + ', so it gives no match')
        asked_kinds = args.get('kinds') or ([args['kind']] if args.get('kind') else None)
        kinds = [kind for kind in self.kinds() if asked_kinds is None or kind in asked_kinds]
        unsupported = sorted(set(asked_kinds or ()) - set(self.kinds()))
        if not kinds:
            return stop('the copy postgresql gives no records of the kinds ' + ', '.join(unsupported), kinds_not_supported=unsupported)
        if seconds is not None and seconds < math.inf:
            self.session.within(seconds)
        if mode == 'auto' and len(term.strip()) > 2 and term.strip()[0] == term.strip()[-1] == '"':
            mode = 'phrase'
        chosen, places, counts, omitted = {kind: {} for kind in kinds}, {}, {}, []
        if term.strip():
            self.searchable()
            # The rules of match_keys in kb/search_index.py: a record keeps its first rule, and a record with only some of the
            # words counts only when no record holds more.
            for place, steps in enumerate(zip(*(self.matching(kind, mode, term) for kind in kinds))):
                rule = steps[0][0]
                new = {(kind, ident): hits for kind, (_, found) in zip(kinds, steps) for ident, hits in found.items()
                       if ident not in chosen[kind]}
                if rule in (ANY, ANY_BEGINNING) and places:
                    if new and not omitted:
                        omitted = [word for word, _ in dict(word_steps(term))[ANY][0]]
                    continue
                counts[rule] = len(new)
                for (kind, ident), hits in new.items():
                    chosen[kind][ident] = hits
                    places[kind, ident] = place, rule
        items = []
        for kind in kinds:
            if term.strip() and not chosen[kind]:
                continue
            key = self.projection(kind)[1]
            rows = self.read(kind, f'WHERE {key}=ANY(%s)', [list(chosen[kind])]) if term.strip() else self.read(kind)
            for row in rows:
                ident = row[KINDS[kind][2]]
                _, rule = places.get((kind, ident), (0, ''))
                items.append(dict(kb=alias, kind=kind, id=ident, revision=None, record=self.shaped(kind, row, extensions), _row=row,
                                  match_explanation=dict(mode=mode, matched_fields=chosen[kind].get(ident, []), method=(
                                      'PostgreSQL text comparison, BM25 over the found records'), **({'words': rule} if rule else {}))))
        exact = rank(items, term)
        items.sort(key=lambda item: (-exact.get(id(item), 0), places.get((item['kind'], item['id']), (0,))[0]))
        state.update(match_count=len(items), absent_fields=sorted({name for kind in kinds for name in ABSENT_FIELDS[kind]}),
                     outcome='complete_with_results' if items else 'complete_no_match', _repeatable=True)
        if '' not in counts and counts:
            state['words'] = counts
        if omitted:
            state['subject_words_omitted'] = omitted
        if unsupported:
            state.update(outcome='incomplete', kinds_not_supported=unsupported,
                         reason='the copy postgresql gives no records of the kinds ' + ', '.join(unsupported))
        return ServerRanking(items, exact, self.digest), state


def holds(item, value, tokens):
    """True when a text holds a word of word_steps: a whole word, the beginning of a word, or a part of a run without spaces."""
    word, begins = item
    return word in tokens or begins and any(token.startswith(word) for token in tokens) or _unspaced(word) and word in value


def follows(words, tokens):
    """True when the words stand one after the other in tokens."""
    return bool(words) and any(tokens[place:place + len(words)] == words for place in range(len(tokens) - len(words) + 1))


class ServerRanking:
    """The order of the matches of one server collection, in the form that search_bounded reads from its class Ranking."""

    def __init__(self, items, exact=None, digest=None):
        from catalog_search import RANK_BASE
        self.items, self.digest, self.final = {}, digest, []
        for place, item in enumerate(items, 1):
            key = item['kind'], item['id'], None
            self.items[key] = item
            self.final.append(((-(exact or {}).get(id(item), 0), -1 / (RANK_BASE + place)), item['kind'], str(item['id']), 0, key))
        self.order, self.first = self.final, sum(row[0][0] < 0 for row in self.final)
        self.models, self.little = [], None

    def __len__(self):
        return len(self.final)

    def match(self, key, place):
        """The match of a reply at a place of this source."""
        from catalog_search import RANK_BASE
        item = {name: value for name, value in self.items[key].items() if name != '_row'}
        return dict(item, bm25=item.get('bm25', 0.0), rank_score=1.0 / (RANK_BASE + place), match_explanation=dict(
            item['match_explanation'], source_rank=place), record_sha256=self.digest(key[0], self.items[key]['_row']))
