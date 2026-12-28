"""Read one knowledge collection from PostgreSQL: a working copy of its visible records, the search candidates and row counts.

Only kb/collection_store.py loads this module, for a route with PostgreSQL. Each call of the knowledge server opens its own
connection with one read-only transaction, so a reply reads one revision and a removed right has effect at the next call.
The functions that read a file read the WorkingCopy, so both stores have one definition of the records, the order and the rules.
kb/RESOURCES.md, section "Choose the storage of a project", describes the tables that a server must hold.
"""
from collections import Counter, OrderedDict
from contextlib import closing, contextmanager, suppress
import functools
import hashlib
import importlib.util
import itertools
import json
import logging
import math
import os
from pathlib import Path
import re
import socket
import sqlite3
import struct
import threading
import time

from annotation_schema import public_annotations
from collection_store import PROFILE_DEFAULTS, StoreFault, profile_password, profiles_file
from fact_attestations import OCCURRENCE_PREFIX
import search_index
from search_index import WORD, _normalize, _unspaced

SSL_REQUEST = struct.pack('!ii', 8, 80877103)
BASE_TABLES = ('source_document', 'document_edition', 'document_section', 'source_statement')
ONTOLOGY_TABLES = ('src_source_passage', 'kb_fact')
SEARCH_TABLE = 'kb_search_text'
PUBLICATION = ('kb_publication', 'kb_publication_member')       # they hide rows of their own, and no record of the collection
# Kind -> list tool, table and ID column of its records.
KINDS = {'statement': ('statements', 'source_statement', 'statement_id'), 'passage': ('passages', 'src_source_passage', 'passage_id'),
         'fact': ('facts', 'kb_fact', 'fact_id')}
UNREAD_KINDS = {'discovery_record': 'discovery', 'resource_revision': 'resource', 'media_reference': 'media'}
LIST_KINDS = {tool: kind for kind, (tool, _, _) in KINDS.items()}
SOURCE_KINDS = {'statement_source': 'statement', 'passage_source': 'passage'}
COUNTS = {'documents': 'source_document', 'editions': 'document_edition', 'sections': 'document_section',
          'passages': 'src_source_passage', 'statements': 'source_statement', 'facts': 'kb_fact'}
# A passage is found by these search texts of its statement too, as in the word index of a file.
STATEMENT_TEXTS = ('statement_id', 'alias', 'subject')
UNSENDABLE = re.compile('[\0\ud800-\udfff]')
ENVIRONMENT = threading.Lock()
# The working copies that one process keeps for its next calls: one for each collection, identity and place. The copy of a new revision
# or of a changed right takes the place of the earlier one. With a row rule, each call compares the visible rows on the server first.
COPIES_KEPT = 20
COPIES = OrderedDict()
COPIES_LOCK = threading.Lock()
# The tables whose rows are records. Such a row keeps its stored columns, also the ID of a record that the reader cannot open.
RECORD_TABLES = {'source_document', 'document_edition', 'document_section', 'source_statement', 'src_source_passage', 'src_document_item', 'subject',
                 'kb_domain', 'kb_entity', 'kb_lexical_form', 'kb_meaning', 'kb_fact', 'kb_inference_rule', 'kb_reasoning_run', 'rule_version',
                 'resource_revision', 'resource_snapshot', 'media_reference'}
# The tables of the texts that the word index holds (_documents of kb/search_index.py).
TEXT_TABLES = {'source_statement', 'term_alias', 'statement_subject', 'subject', 'subject_alias', 'src_source_passage', 'kb_fact', 'kb_meaning',
               'kb_meaning_form', 'kb_lexical_form'}
# Columns outside the key of a table that name the other end of a link.
LINK_COLUMNS = {'kb_fact_premise': {'premise_fact_id'}, 'kb_fact_trace': {'rule_id', 'version'}, 'src_entity_occurrence': {'passage_id', 'meaning_id'},
                'src_passage_link': {'passage_id', 'target_passage_id', 'target_entity_id', 'target_document_id', 'target_item_id'}}
# The system asks an idle line for a sign of life. A lost computer then ends a statement without a time limit too.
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
    """Open a connection. An address without an answer gets further tests inside connect_seconds, and each other cause ends at once.

    repeat_seconds is the sum of the pauses before the second and the third test. 0 gives one test."""
    psycopg, started, limit, repeat = driver(), time.monotonic(), profile['connect_seconds'], profile['repeat_seconds']
    password = profile_password(profile)
    for pause in (*((repeat / 4, repeat * 3 / 4) if repeat else ()), None):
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
    return min(max(1, math.ceil(seconds * 1000)), 2**31 - 1) if seconds else 0      # the greatest value of the server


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

    def run(self, query, values=None, tuples=False):
        """The rows of a statement as dictionaries, or as tuples."""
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
                cursor = (self.db.cursor(row_factory=psycopg.rows.tuple_row) if tuples else self.db).execute(query, values)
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


# The columns of a collection schema, in their order. readable: the identity can read the table. limited: a row rule holds for it, or it
# is a view, so its rows can change without a new revision.
COLUMNS = """
SELECT c.relname::text AS name, a.attname::text AS field, format_type(a.atttypid, NULL) AS type,
  has_table_privilege(c.oid, 'SELECT') AS readable, c.relkind NOT IN ('r','p') OR row_security_active(c.oid) AS limited
FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
WHERE n.nspname=%s AND c.relkind IN ('r','p','v','m','f') ORDER BY c.relname, a.attnum"""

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
        self.project = None         # the project whose activations of published rules count; None: the project of this process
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
            # {table: {column: type}} of the readable tables, the names of the other tables, and the tables with a row rule.
            self.fields, self.hidden, self.limited = {}, set(), set()
            for column in session.run(COLUMNS, [schema]):
                if column['readable']:
                    self.fields.setdefault(column['name'], {})[column['field']] = column['type']
                else:
                    self.hidden.add(column['name'])
                if column['limited'] and column['name'] not in PUBLICATION:
                    self.limited.add(column['name'])
            self.published = staged is None and PUBLICATION[1] in self.fields.keys() | self.hidden
            hidden = self.hidden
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
            self.survey()
        except BaseException:
            session.close()
            raise
        from catalog_search import _token
        self.token = _token(['postgresql', collection, *(profile[name] for name in ('host', 'port', 'database', 'schema')), self.revision])
        self.database = None
        self.slot = [collection, *(profile[name] for name in ('host', 'port', 'database', 'schema', 'user'))]
        self.owner = [self.token, profile['user'], {name: list(fields) for name, fields in self.fields.items()}, sorted(self.limited), sorted(self.hidden)]

    @property
    def requests(self):
        return self.session.requests

    def activations(self):
        """The digest of the activated rules of the project, or None for a collection without a publication. The token of the reader then holds
        it too, because an activation gives other replies without a new revision."""
        if not self.published:
            return None
        import publication
        from catalog_search import _token
        if self.project is None:
            from resources import current_project
            self.project = current_project()
        active = publication.active_rules(self.project, self.collection, self.identity)
        digest = _token(['activations', {name: sorted(filter(None, found)) for name, found in sorted(active.items())}])
        self.token = _token([self.owner[0], digest]) if active else self.owner[0]
        return digest

    def visible(self):
        """The count and two sums over the visible rows of each table with a row rule and of each view. Equal values and an equal revision
        mean equal rows, so a working copy of an earlier call can answer."""
        from postgres_writer import OWN_TABLES
        tables = sorted(self.limited & self.fields.keys() - set(OWN_TABLES))
        query = ("SELECT '{}' AS name, count(*)::text AS count, sum(hashtextextended(r::text, 0))::text AS first, "
                 'sum(hashtextextended(r::text, 1))::text AS second FROM {} r')
        return self.session.run(' UNION ALL '.join(query.format(name.replace("'", "''"), named(name)) for name in tables) + ' ORDER BY 1') if tables else []

    def close(self):
        if self.database is not None:
            self.database.leave()
        self.session.close()

    def copy(self, place=None):
        """The working copy of this call. place: the path of the collection in the catalogue, which can name a file that does not exist."""
        if self.database is None:
            self.database = WorkingCopy.of(self, place)
        return self.database

    def survey(self):
        """Set tools, in the order of capabilities of kb/mcp_catalog.py, and unread_kinds, the kinds of records that the collection holds
        and that no tool reads from a server."""
        import mcp_catalog
        held, self.tools = self.fields.keys(), ['statements', 'statement_source']
        cases = self.ontology and mcp_catalog.case_tables(held)
        asked = {kind: f'SELECT 1 FROM {table}' for table, kind in UNREAD_KINDS.items() if table in held}
        if cases:
            asked['rule'] = "SELECT 1 FROM kb_inference_rule WHERE kind='case'"
        row = self.session.run('SELECT ' + ', '.join(f'EXISTS ({query}) AS {name}' for name, query in asked.items()))[0] if asked else {}
        self.unread_kinds = [kind for kind in asked if kind != 'rule' and row[kind]]
        if self.ontology:
            self.tools += ['facts', 'passages', 'passage_source', *(mcp_catalog.CASE_TOOLS if cases else ()),
                           *(mcp_catalog.rule_search.TOOLS if row.get('rule') else ())]
            if 'kb_domain' in held and all(columns <= self.fields.get(table, {}).keys() for table, columns in mcp_catalog.MEANING_COLUMNS.items()):
                self.tools.append('meanings')

    @property
    def supported(self):
        return [*self.tools, *(['fact_record'] if self.ontology else []), 'impact', 'search_kbs', 'search_autocomplete']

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

    def searchable(self):
        if self.denied:
            raise StoreFault('permission', f'the identity of profile {self.profile} has no right to read the table {SEARCH_TABLE}, so a search text '
                                           'finds no record; the exact tools and the lists without a term work')
        if not {'kind', 'id', 'field', 'text'} <= self.fields.get(SEARCH_TABLE, {}).keys():
            raise StoreFault('schema', f'the collection on the server of profile {self.profile} has no readable table {SEARCH_TABLE}, so '
                                       'a search text finds no record; the exact tools and the lists without a term work')

    def listed(self, tool, args, extensions=None, count=False):
        """The rows of a list tool from the search texts, or their number. kb/collection_load.py compares them with the lists of the file.
        The tools read the working copy: a search text can come from a row that a row rule hides."""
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

    def counts(self):
        """{count: rows} for each table that the collection holds."""
        return {name: self.session.run(f'SELECT count(*) AS total FROM {table}')[0]['total']
                for name, table in COUNTS.items() if table in self.fields}

    # Search

    def candidates(self, parts):
        """{kind: IDs} of the records whose search texts hold one of the parts. A candidate can be a hidden record: only its visible rows count."""
        self.searchable()
        found = {kind: set() for kind in (*KINDS, 'source')}         # source: the statements whose passages are candidates
        for row in self.session.run(
                f'SELECT kind, id, bool_or(field=ANY(%s)) AS source FROM {SEARCH_TABLE} x WHERE EXISTS '
                '(SELECT 1 FROM unnest(%s::text[]) AS part(word) WHERE strpos(x.text, part.word)>0) GROUP BY kind, id', [list(STATEMENT_TEXTS), parts]):
            if row['kind'] in KINDS:
                found[row['kind']].add(row['id'])
                if row['kind'] == 'statement' and row['source']:
                    found['source'].add(row['id'])
        return found


NAMES = re.compile(r'[A-Za-z_]\w*')
TYPES = {'bigint': 'INTEGER', 'integer': 'INTEGER', 'smallint': 'INTEGER', 'boolean': 'INTEGER', 'double precision': 'REAL', 'real': 'REAL', 'bytea': 'BLOB'}


def named(name):
    return '"' + name.replace('"', '""') + '"'


@functools.lru_cache(maxsize=1)
def layout():
    """The keys, the indexes, the links and the views of the tables that the SQL files of this folder define, and the statements of the
    tables: of those that each knowledge base file holds, and of all."""
    keys, indexes, links, views, base = {}, {}, {}, {}, {}
    with sqlite3.connect(':memory:') as db:
        for name in ('schema.sql', 'ontology.sql', 'resources.sql', 'media_reference.sql'):
            db.executescript(Path(__file__).with_name(name).read_text(encoding='utf-8'))
            base = base or dict(db.execute("SELECT name,sql FROM sqlite_schema WHERE type='table'"))
        rows = db.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema WHERE sql IS NOT NULL ORDER BY rowid").fetchall()
        for kind, name, table, sql in rows:
            if kind == 'table':
                keys[name] = [row[1] for row in sorted(db.execute(f'PRAGMA table_info({named(name)})'), key=lambda row: row[5]) if row[5]]
                for _, index, unique, origin, *_ in db.execute(f'PRAGMA index_list({named(name)})').fetchall():
                    if origin == 'u':       # a UNIQUE rule of the table makes an index without a statement
                        columns = [row[2] for row in db.execute(f'PRAGMA index_info({named(index)})')]
                        if all(columns):
                            indexes.setdefault(name, []).append(f"CREATE INDEX {named('rule_' + index)} ON {named(name)}({','.join(map(named, columns))})")
            elif kind == 'index':
                indexes.setdefault(table, []).append(sql)
            elif kind == 'view':
                views[name] = sql
        for table in keys.keys() - RECORD_TABLES:
            found = {}
            for number, _, parent, column, target, *_ in db.execute(f'PRAGMA foreign_key_list({named(table)})'):
                found.setdefault(number, (parent, [], []))
                found[number][1].append(column)
                found[number][2].append(target)
            links[table] = [(parent, columns, targets if all(targets) else keys[parent]) for parent, columns, targets in found.values()
                            if set(columns) <= {*keys[table], *LINK_COLUMNS.get(table, ())}]
    db.close()
    return keys, indexes, links, views, base, {name: sql for kind, name, _, sql in rows if kind == 'table'}


HALTED, STEPS = 'interrupted', 10000        # the text of SQLite for a statement that a handler ends, and the steps between two calls of it


class WordForms(dict):
    """The form of each character in a word of FTS5, for str.translate: a space for a character that stands in no word.

    FTS5 itself gives the forms, because its Unicode version and its classes differ from those of Python. One question asks for the 256
    characters of a block."""

    def __missing__(self, code):
        block = [number for number in range(code & ~255, (code | 255) + 1) if number and not 0xd800 <= number < 0xe000]
        with closing(sqlite3.connect(':memory:')) as db:
            search_index._schema(db)
            db.execute("CREATE VIRTUAL TABLE temp.form USING fts5vocab(main, search_fts, 'instance')")
            db.executemany('INSERT INTO search_fts(rowid,body) VALUES(?,?)', ((number, f'x{chr(number)}x') for number in block))
            found = dict(db.execute('SELECT doc,term FROM temp.form WHERE "offset"=0'))
        self.update((number, ' ' if found[number] == 'x' else found[number][1:-1]) for number in block)
        return self.setdefault(code, ' ')


WORD_FORMS = WordForms()


class WorkingCopy(sqlite3.Connection):
    """The visible records of one server collection in an SQLite database in memory. It never reaches the disk.

    A table arrives at the first statement that names it. The functions that read a file then read this connection. word_index holds
    the functions of kb/search_index.py for the search candidates of the server. limited: a row rule or an absent right can hide a
    record. A row rule can change without a new revision of the collection, so Collection.visible decides on the next use of such a copy. A row of a link table
    that points to a hidden record is absent, and cut_proofs holds the facts whose proof lost a step in this way."""

    @classmethod
    def of(cls, collection, place):
        slot, key = (*collection.slot, str(place)), json.dumps([collection.owner, collection.visible(), collection.activations()], sort_keys=True)
        with COPIES_LOCK:
            copy = COPIES.pop(slot, None)
        if copy is not None and copy.key != key:        # no later call can use the records of an earlier revision or right
            copy.end()
            copy = None
        if copy is None:
            copy = sqlite3.connect(':memory:', factory=cls, check_same_thread=False)
            copy.prepare(collection, place)
        elif SEARCH_TABLE in collection.limited:
            copy.parts = set()          # the next search asks for its candidates again
        copy.slot, copy.key, copy.collection, copy.partial = slot, key, collection, None
        return copy

    def prepare(self, collection, place):
        from postgres_writer import OWN_TABLES
        self.collection, self.place, self.token = collection, place, collection.token
        self.withheld = []          # the published rules without an activation of the project (kb/publication.py)
        self.row_factory = sqlite3.Row
        super().execute('PRAGMA foreign_keys=OFF')
        super().execute('PRAGMA trusted_schema=OFF')
        self.word_index, self.values, self.stop, self.cut_proofs = searcher(), {}, None, set()
        self.limited = bool(collection.limited or collection.hidden - set(OWN_TABLES))
        keys, _, _, views, base, empty = layout()
        self.waiting, self.members, self.read = set(), {}, set()
        for table, fields in collection.fields.items():
            if table in OWN_TABLES or table.startswith('discovery_') or table.endswith('_fts'):
                continue
            columns = ','.join(f'{named(name)} {TYPES.get(kind, "TEXT")}' for name, kind in fields.items() if name != 'rowid')
            super().execute(f'CREATE TABLE {named(table)}({columns})')
            self.waiting.add(table)
            self.members[table] = {table}
        for table in base.keys() - self.members.keys():     # a reader of a file expects these tables; an absent one has no visible row
            super().execute(base[table])
            self.members[table] = set()
        for table in collection.hidden & empty.keys() - self.members.keys():
            super().execute(empty[table])
            self.members[table] = set()
        for view, sql in views.items():
            used = set(NAMES.findall(sql)) & (keys.keys() | views.keys()) - {view}
            if view not in self.members and all(name in self.members for name in used):
                super().execute(sql)
                self.members[view] = set().union(*(self.members[name] for name in used))
        self.commit()
        self.documents, self.index, self.parts, self.statistics, self.counting, self.trigrams = {}, None, set(), None, None, False
        # partial: the counted and the visible records when this call uses an unfinished count. named: search_term holds each word.
        self.partial, self.named = None, False

    @property
    def keep(self):
        """True when the token alone tells that a later call can use a value of this copy."""
        return not self.limited and bool(self.collection.revision)

    def leave(self):
        """End the use of this copy in one call."""
        self.set_progress_handler(None, 0)
        if self.collection.revision and not self.in_transaction:
            self.collection = None
            with COPIES_LOCK:
                ended = [COPIES.pop(self.slot)] if self.slot in COPIES else []      # a call at the same time left its own copy
                COPIES[self.slot] = self
                ended += [COPIES.popitem(last=False)[1] for _ in range(len(COPIES) - COPIES_KEPT)]
        else:
            ended = [self]
        for copy in ended:
            copy.end()

    def end(self):
        """Free the records and the word index."""
        if self.index is not None:
            self.index.end()
        self.close()
        self.documents, self.values, self.statistics, self.counting = {}, {}, None, None

    # Records

    def execute(self, sql, *values):
        if self.waiting and sql not in self.read:
            if not sql.lstrip()[:6].upper().startswith('PRAGMA'):
                self.arrive(set().union(*(self.members[name] for name in set(NAMES.findall(sql)) & self.members.keys())))
            self.read.add(sql)
        return super().execute(sql, *values)

    def set_progress_handler(self, handler, steps):
        self.stop = handler
        super().set_progress_handler(handler, steps)

    def halt(self):
        if self.stop is not None and self.stop():
            raise sqlite3.OperationalError(HALTED)

    def arrive(self, tables):
        for table in sorted(tables & self.waiting):
            self.halt()
            keys, indexes, links, *_ = layout()
            # A collection can lack a table. The records come before the links to them, so an interruption leaves no link to a hidden record.
            linked = [link for link in links.get(table, ()) if link[0] in self.members] if self.limited else []
            published = table == 'kb_inference_rule' and self.collection.published
            self.arrive({parent for parent, *_ in linked} - {table})
            if table not in self.waiting:       # a link table brought it
                continue
            if self.in_transaction:
                raise RuntimeError(f'the table {table} cannot arrive during a transaction')
            fields = list(self.collection.fields[table])
            key = [name for name in keys.get(table, ()) if name in fields]
            order = ['rowid'] if 'rowid' in fields else key
            column = lambda name: named(name) + (' COLLATE "C"' if self.collection.fields[table][name] in ('text', 'character varying') else '')
            rows = self.collection.session.run(
                f"SELECT {','.join(map(named, fields))} FROM {named(table)}" + (f" ORDER BY {','.join(map(column, order))}" if order else ''), tuples=True)
            names = ','.join('rowid' if name == 'rowid' else named(name) for name in fields)
            super().set_progress_handler(None, 0)       # a table arrives complete or not at all
            try:
                self.executemany(f"INSERT INTO {named(table)}({names}) VALUES({','.join('?' * len(fields))})", rows)
                for sql in ([f"CREATE INDEX {named('key_' + table)} ON {named(table)}({','.join(map(named, key))})"] if key else []) + indexes.get(table, []):
                    with suppress(sqlite3.OperationalError):        # a table of an earlier version can lack a column of an index
                        super().execute(sql)
                self.cut(table, linked)
                if published:
                    import publication
                    self.waiting.discard(table)
                    publication.withhold_copy(self)
                self.commit()
            except BaseException:
                self.rollback()
                self.waiting.add(table)
                raise
            finally:
                super().set_progress_handler(self.stop, STEPS)
            self.waiting.discard(table)

    def cut(self, table, links):
        """Remove the rows of a link table that point to a record without a visible row."""
        for parent, columns, targets in links:
            held = ' AND '.join(f't.{named(target)}={named(table)}.{named(column)}' for column, target in zip(columns, targets))
            absent = ' AND '.join(f'{named(column)} IS NOT NULL' for column in columns) + f' AND NOT EXISTS (SELECT 1 FROM {named(parent)} t WHERE {held})'
            if table in ('kb_fact_premise', 'kb_fact_trace'):
                self.cut_proofs |= {row[0] for row in super().execute(f'SELECT fact_id FROM {table} WHERE {absent}')}
            super().execute(f'DELETE FROM {named(table)} WHERE {absent}')

    @contextmanager
    def case(self):
        """This connection for a call of kb/consult.py, which makes temporary tables. The next call finds none of them."""
        self.arrive({name for name in self.members if name in self.waiting and not name.startswith(('resource_', 'media_', 'tmp_', 'hist_'))})
        waiting, self.waiting = self.waiting, set()
        try:
            yield self
        finally:
            self.waiting = waiting
            self.rollback()
            for kind, name in super().execute("SELECT type,name FROM temp.sqlite_schema WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%'").fetchall():
                super().execute(f'DROP {kind} IF EXISTS temp.{named(name)}')
            self.commit()

    # The word index

    def count_words(self):
        """The count of the visible documents, the count of their words and of their trigrams, and the documents of each word.

        A call whose time ends keeps the counted part, and the next call goes on from there."""
        if self.statistics is None:
            self.arrive(TEXT_TABLES)        # before the count, because an interrupted table ends the iterator
            if self.counting is None:
                self.counting = search_index._documents(self, kinds=tuple(KINDS)), [0, 0, 0, Counter()]
            documents, counts = self.counting
            super().set_progress_handler(None, 0)       # an interrupted statement ends the iterator
            try:
                while part := list(itertools.islice(documents, 1024)):
                    for document in part:
                        texts = [_normalize(str(value)) for value in document[5:10] if value]
                        found = ' '.join(texts).translate(WORD_FORMS).split()
                        counts[0] += 1
                        counts[1] += len(found)
                        counts[2] += sum(len(text) - 2 for text in texts if len(text) > 2)
                        counts[3].update(set(found))
                    self.halt()
            except sqlite3.OperationalError as error:
                if str(error) != HALTED:
                    self.counting = None
                raise
            except BaseException:
                self.counting = None
                raise
            finally:
                super().set_progress_handler(self.stop, STEPS)
            self.statistics, self.counting = tuple(counts), None
        return self.statistics

    def count_until(self, end):
        """Count the words until a time. The finished part stays for the next step and for the next call. True: the count is complete."""
        before = self.stop
        self.set_progress_handler(lambda: int(time.monotonic() > end or before is not None and before()), STEPS)
        try:
            self.count_words()
        except sqlite3.OperationalError as error:
            if str(error) != HALTED or before is not None and before():
                raise
        finally:
            self.set_progress_handler(before, STEPS)
        return self.statistics is not None

    def first_read(self, end, cancelled):
        """Bring the texts and count their words until a time. The search goes on with the finished part."""
        with suppress(sqlite3.OperationalError):        # the next step of a cancelled call stops too
            self.set_progress_handler(lambda: int(cancelled()), STEPS)
            try:
                self.count_until(end)
            finally:
                self.set_progress_handler(None, 0)

    def estimate(self, end):
        """Count the words in half of the time that is left. When records stay without a count, this call uses the mean text length of the
        counted records. The number of the visible records and the number of the records with a searched word are exact in each case."""
        if self.statistics is None and self.partial is None:
            self.arrive(TEXT_TABLES)
            if not self.count_until((time.monotonic() + end) / 2):
                self.partial = self.counting[1][0], sum(self.execute(f'SELECT count(*) FROM {table}').fetchone()[0]
                                                        for _, table, _ in KINDS.values() if table in self.members)

    def words(self):
        """The index of the documents that the searches of this copy asked for. Its totals count each visible document."""
        if self.partial is None:
            self.count_words()
        if self.index is None:
            self.index = sqlite3.connect(':memory:', factory=WordIndex, check_same_thread=False)
            search_index._schema(self.index)
        if not self.named and self.partial is None:
            self.index.execute('DELETE FROM search_term')
            self.index.executemany('INSERT INTO search_term VALUES(?,?)', self.statistics[3].items())
            self.named = True
            self.total()
        return self.index

    def total(self):
        """Write the totals of all visible documents into the index: bm25 of FTS5 and word_weights of kb/catalog_search.py read them."""
        index = self.index
        index.execute("DELETE FROM search_meta WHERE kind=''")
        if self.partial is None:
            count, words, trigrams, _ = self.statistics
        else:
            counted, count = self.partial
            words, trigrams = (round(number * count / max(counted, 1)) for number in self.counting[1][1:3])
            index.execute('DELETE FROM search_term')        # the index holds each record with a searched word, so these numbers are exact
            index.execute('INSERT INTO search_term SELECT term,doc FROM search_vocab')
        index.commit()
        if count > len(self.documents):
            index.execute("INSERT INTO search_meta(rowid,kind,ident) VALUES(?,'','')", (count,))
        for table, tokens in (('search_fts', words), ('search_tri', trigrams)):
            index.execute(f'UPDATE {table}_data SET block=? WHERE id=1', (b''.join(map(varint, (count, tokens, 0, 0, 0, 0))),))
        index.commit()

    def hold(self, parts=(), records=None, trigrams=False):
        """Bring each visible document with one of the parts into the index, and each document of records ({kind: IDs}). The part '' brings all."""
        wanted = sorted({part for part in parts if not any(known in part for known in self.parts)})
        only = {kind: set(ids) for kind, ids in (records or {}).items() if kind in KINDS}
        index = self.words()
        if '' in wanted:
            only = None
        elif wanted:
            found = self.collection.candidates(wanted)
            source = found.pop('source')
            for kind, ids in found.items():
                only.setdefault(kind, set()).update(ids)
            if source and 'src_source_passage' in self.members:
                only['passage'].update(row[0] for row in self.execute(
                    'SELECT passage_id FROM src_source_passage WHERE statement_id IN (SELECT value FROM json_each(?))', (json.dumps(sorted(source)),)))
        if only is not None:
            only = {kind: absent for kind, ids in only.items() if (absent := {ident for ident in ids if (kind, ident) not in self.documents})}
        new = [] if only == {} else [document for document in search_index._documents(self, only, tuple(KINDS)) if document[:2] not in self.documents]
        if new or trigrams and not self.trigrams or self.partial and wanted:
            texts = 'INSERT INTO {}(rowid,identifier,title,body,alias,subject) VALUES(?,?,?,?,?,?)'
            index.execute("DELETE FROM search_meta WHERE kind=''")
            try:
                if trigrams and not self.trigrams:
                    index.executemany(texts.format('search_tri'), index.execute('SELECT rowid,identifier,title,body,alias,subject FROM search_fts').fetchall())
                    self.trigrams = True
                for start in range(0, len(new), 4096):      # a call whose time ends keeps the documents of its complete parts
                    rows = []
                    for document in new[start:start + 4096]:
                        kind, ident, revision, language, subject, notes = *document[:5], document[12] if len(document) > 12 else ''
                        row = self.documents[kind, ident] = len(self.documents) + 1
                        rows.append((row, *(_normalize(str(value)) for value in document[5:10])))
                        language = ','.join(sorted({_normalize(part) for part in language.split(',') if part}))
                        index.execute('INSERT INTO search_meta(rowid,kind,ident,revision,language,subject,annotations) VALUES(?,?,?,?,?,?,?)',
                                      (row, kind, ident, revision, language, _normalize(subject), notes or ''))
                        search_index._store_annotation_index(index, row, kind, notes or '')
                        index.executemany('INSERT INTO search_alias VALUES(?,?,?,?,?,?)', [(label, lang, kind, ident, revision, _normalize(label)) for label, lang in document[10]])
                    index.executemany(texts.format('search_fts'), rows)
                    if self.trigrams:
                        index.executemany(texts.format('search_tri'), rows)
                    self.halt()
            finally:
                self.total()
        self.parts.update(wanted)

    # Vectors

    def nearest(self, record, text, kinds, limit, seconds):
        """The nearest visible records by the stored vectors of a model, and further keys of the state. A StoreFault or a ValueError gives the reason of
        their absence. The server compares each vector, so a hidden record takes no place."""
        from harness import local_models
        session, fields = self.collection.session, self.collection.fields
        load = 'kb/collection_load.py vectors takes the vectors of an index file'
        if not {'kb_text_vector', 'kb_text_part'} <= fields.keys():
            raise StoreFault('semantic-missing', 'the collection holds no readable table of vectors; ' + load)
        extension = session.run("SELECT n.nspname::text AS name FROM pg_catalog.pg_extension e JOIN pg_catalog.pg_namespace n ON n.oid=e.extnamespace WHERE e.extname='vector'")
        if not extension:
            raise StoreFault('semantic-extension', 'the database has no extension vector. The administrator of the database adds it: CREATE EXTENSION vector')
        definitions = [record['digest'], '']         # an index file of an earlier version names no definition
        sizes = {row['size'] for row in session.run('SELECT DISTINCT size FROM kb_text_vector WHERE model=%s AND definition=ANY(%s)', [record['key'], definitions])}
        size = next((size for size in (record['full_size'], record['size']) if size in sizes), None)
        if size is None:
            raise StoreFault('semantic-missing', f"the collection holds no vectors of the model {record['name']} with this definition; {load}")
        answer = local_models.request('encode', seconds, wait=True, model=record, texts=[text])
        if answer is None:
            raise StoreFault('semantic-loading', 'the local model process loads the model')
        asked = answer['vectors'][0][:size]
        length = math.sqrt(sum(value * value for value in asked)) or 1.0
        operator = f"OPERATOR({named(extension[0]['name'])}.<#>)"
        vector = f"{named(extension[0]['name'])}.vector({int(size)})"
        kinds = [kind for kind in kinds if kind in KINDS and KINDS[kind][1] in fields]
        visible = ' OR '.join(f"p.kind='{kind}' AND EXISTS (SELECT 1 FROM {KINDS[kind][1]} r WHERE r.{KINDS[kind][2]}=p.id)" for kind in kinds) or 'false'
        rows = session.run(
            f'SELECT p.kind, p.id, p.digest, p.facts, round((-(v.value::{vector} {operator} %s::{vector}))::numeric, 6)::float8 AS near FROM kb_text_part p '
            f'JOIN kb_text_vector v ON v.digest=p.digest AND v.model=%s AND v.definition=ANY(%s) AND v.size=%s WHERE {visible}',
            ['[' + ','.join(repr(value / length) for value in asked) + ']', record['key'], definitions, size], tuples=True)
        if self.limited and rows:
            import vector_index
            # The text of a visible record can hold a hidden written form. Such a vector gives no place.
            present = {(kind, ident, hashlib.sha256(part.encode()).digest()[:16]) for kind, ident, _, title, body in vector_index.record_texts(self, kinds, rows[0][3])
                       for one in (body if isinstance(body, tuple) else (body,)) for part in vector_index.text_parts(title, one)}
            rows = [row for row in rows if (row[0], row[1], bytes(row[2])) in present]
        best = {}
        for kind, ident, _, _, near in rows:
            best[kind, ident] = max(near, best.get((kind, ident), -2.0))
        order = sorted(best.items(), key=lambda row: (-row[1], row[0]))
        records = sum(self.execute(f'SELECT count(*) FROM {KINDS[kind][1]}').fetchone()[0] for kind in kinds)
        state = dict(count=min(limit, len(order)), total=len(order), source=self.token, full_size=size if size != record['size'] else None, method='exact')
        if records > len(order):
            state['behind'] = f'{records - len(order)} visible records have no vector of this model; the word search finds them'
        return [(kind, ident, None, near) for (kind, ident), near in order[:limit]], state


class WordIndex(sqlite3.Connection):
    """The word index of a working copy. The functions of kb/search_index.py close the index after each search, and it stays for the next one."""

    def close(self):
        self.set_progress_handler(None, 0)

    def end(self):
        super().close()


def varint(number):
    """The bytes of a number in a record of FTS5."""
    result = [number & 0x7f]
    while number := number >> 7:
        result.append(0x80 | number & 0x7f)
    return bytes(reversed(result))


def longest(text):
    """The longest part of a text without a space, or no part. Each text that holds the complete text holds this part."""
    parts = text.split()
    return [max(parts, key=len)] if parts else []


@functools.lru_cache(maxsize=1)
def searcher():
    """kb/search_index.py with the word index of a working copy in the place of its index file.

    The module loads a second time under another name, so the search of a file stays as it is, and each rule has one definition."""
    spec = importlib.util.spec_from_file_location('working_copy_search', search_index.__file__)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    match_keys, records_with, hits = module.match_keys, module.records_with, module.Hits

    class Hits(hits):
        def fields(self, source, rows):
            """The rows can come from the index of an earlier copy, so the identity of a record gives its place."""
            records = {}
            for _, _, kind, ident, *_ in rows:
                records.setdefault(kind, set()).add(ident)
            source.hold(records=records)
            return super().fields(source, [(0, source.documents[row[2], row[3]], *row[2:]) for row in rows if (row[2], row[3]) in source.documents])

    def parts_of(source, args):
        """The texts of which a match of the request holds at least one."""
        term, mode = args.get('term', ''), args.get('mode') or 'auto'
        if not isinstance(term, str) or not term.strip():
            return ['']
        text = _normalize(term.replace('\0', ' '))
        if mode == 'auto' and term.strip()[0] == term.strip()[-1] == '"' or mode in ('phrase', 'prefix'):
            return longest(' '.join(WORD.findall(text)))
        if mode in ('auto', 'question', 'runs'):
            steps = module.word_steps(term) + (module.question_steps(term) if mode == 'question' else [])
            return sorted({word for _, groups in steps for group in groups for word, _ in group})
        if mode == 'typo':
            return re.findall(r'"([^"]+)"', module._typo_query([lambda: open_words(source)], term, lambda: False) or '')
        if mode == 'wildcard':
            return longest(max(re.findall(r'[^*?%_]+', text), key=lambda part: len(part.strip()), default=''))
        return longest(text)

    @contextmanager
    def open_words(source):
        yield source.words()

    def searched(source, alias, args, deadline=None, *, changes=False):
        cancelled, before = args.get('_cancel_event'), source.stop
        source.set_progress_handler(lambda: int(deadline is not None and time.monotonic() > deadline or cancelled is not None and cancelled.is_set()), STEPS)
        try:
            term, mode = args.get('term', ''), args.get('mode') or 'auto'
            if deadline not in (None, math.inf) and mode != 'typo':     # the mode typo compares each stored word
                source.estimate(deadline)
            source.hold(parts_of(source, args), trigrams=mode in ('substring', 'wildcard', 'runs') or
                        mode in ('auto', 'question') and isinstance(term, str) and any(map(_unspaced, WORD.findall(_normalize(term)))))
            return match_keys(source, alias, args, deadline)
        finally:
            source.set_progress_handler(before, STEPS)

    def found_with(source, match):
        source.hold(re.findall(r'"([^"]+)"', match))
        return records_with(source, match)

    module._open_index = lambda source, stale=False: (source.words(), 'ready')
    module.match_keys, module.records_with, module.Hits = searched, found_with, Hits
    return module
