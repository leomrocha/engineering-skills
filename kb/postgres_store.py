"""Read one knowledge collection from PostgreSQL: the records of the list tools, row counts and the reader of the other tools.

Only kb/collection_store.py loads this module, for a route with PostgreSQL. Each call of the knowledge server opens its own
connection with one read-only transaction, so a reply reads one revision and a removed right has effect at the next call.
The functions that read a file read the ServerReader, so both stores have one definition of the records, the order and the rules.
PostgreSQL runs each statement, and the process holds no table of the collection.
kb/RESOURCES.md, section "Choose the storage of a project", describes the tables that a server must hold.
"""
from collections import OrderedDict, namedtuple
from contextlib import contextmanager, suppress
import functools
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import select
import socket
import struct
import sys
import threading
import time

from annotation_schema import public_annotations
from collection_store import PROFILE_DEFAULTS, StoreFault, profile_password, profiles_file
from fact_attestations import OCCURRENCE_PREFIX
import postgres_search
import sqlite_forms
from store_errors import Refused, Stopped
from word_rules import _normalize

SSL_REQUEST = struct.pack('!ii', 8, 80877103)
BASE_TABLES = ('source_document', 'document_edition', 'document_section', 'source_statement')
ONTOLOGY_TABLES = ('src_source_passage', 'kb_fact')
SEARCH_TABLE = 'kb_search_text'
PUBLICATION = ('kb_publication', 'kb_publication_member')
# Kind -> list tool, table and ID column of its records.
KINDS = {'statement': ('statements', 'source_statement', 'statement_id'), 'passage': ('passages', 'src_source_passage', 'passage_id'),
         'fact': ('facts', 'kb_fact', 'fact_id')}
# Further kinds: the record tables, the layer, and the tables of the word search that the collection of an earlier program does not have.
FURTHER_KINDS = {'resource': (('resource_revision', 'source_statement'), 'resources', postgres_search.SEARCH_TABLES),
                 'media': (('media_reference', 'media_segment'), 'media', postgres_search.SEARCH_TABLES),
                 'discovery': (('discovery_record', 'discovery_source'), 'discovery', postgres_search.PAGE_TABLES)}
LIST_KINDS = {tool: kind for kind, (tool, _, _) in KINDS.items()}
SOURCE_KINDS = {'statement_source': 'statement', 'passage_source': 'passage'}
COUNTS = {'documents': 'source_document', 'editions': 'document_edition', 'sections': 'document_section',
          'passages': 'src_source_passage', 'statements': 'source_statement', 'facts': 'kb_fact'}
UNSENDABLE = re.compile('[\0\ud800-\udfff]')
NORMALIZED = re.compile(r'\bnormalized\s*\(')
ENVIRONMENT = threading.Lock()
# The tables whose rows are records. Such a row keeps its stored columns, also the ID of a record that the reader cannot open.
RECORD_TABLES = {'source_document', 'document_edition', 'document_section', 'source_statement', 'src_source_passage', 'src_document_item', 'subject',
                 'kb_domain', 'kb_entity', 'kb_lexical_form', 'kb_meaning', 'kb_fact', 'kb_inference_rule', 'kb_reasoning_run', 'rule_version',
                 'resource_revision', 'resource_snapshot', 'media_reference'}
# Columns outside the key of a table that name the other end of a link.
LINK_COLUMNS = {'kb_fact_premise': {'premise_fact_id'}, 'kb_fact_trace': {'rule_id', 'version'}, 'src_entity_occurrence': {'passage_id', 'meaning_id'},
                'src_passage_link': {'passage_id', 'target_passage_id', 'target_entity_id', 'target_document_id', 'target_item_id'}}
# The system asks an idle line for a sign of life. A lost computer then ends a statement without a time limit too.
KEEPALIVE = dict(keepalives=1, keepalives_idle=30, keepalives_interval=10, keepalives_count=3)


def own_tables():
    """The tables of a collection schema that hold no record. They hide rows of their own, and no record of the collection."""
    from postgres_writer import OWN_TABLES
    return OWN_TABLES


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
        self.seconds, self.test = profile['statement_seconds'] + self.grace if profile['statement_seconds'] else None, None
        self.full_seconds, self.process = self.seconds, os.getpid()
        self.temporary, self.owner, self.file_rows = set(), None, None      # the temporary objects, the collection that they belong to, and the rows of a file (kb/parallel_read.py)
        self.db = connect(profile)
        self.line = socket.fromfd(self.db.fileno(), -1, -1)
        try:
            self.run(self.opening)
        except BaseException:
            self.close()
            raise

    def run(self, query, values=None, tuples=False):
        """The rows of a statement as dictionaries, or as tuples."""
        for value in values or ():
            for text in value if isinstance(value, list) else (value,):
                if isinstance(text, str) and UNSENDABLE.search(text):
                    raise ValueError('the server cannot hold a text with a NUL character or an unpaired surrogate')
        try:
            cursor = self.send(query, values, tuples)
            return cursor.fetchall() if cursor.description else []
        except driver().Error as error:
            raise statement_fault(self.profile['name'], error) from None

    def send(self, query, values=None, tuples=True):
        """The cursor of a statement. An outage is a StoreFault, and another error stays an error of the driver."""
        psycopg = driver()
        if self.profile.get('silent'):
            self.lost = StoreFault('outage', self.profile['outage'])
            raise self.lost
        self.requests += 1
        try:
            with self.watch() as ended:
                return (self.db.cursor(row_factory=psycopg.rows.tuple_row) if tuples else self.db).execute(query, values)
        except (psycopg.Error, OSError) as error:
            fault = self.silence() if ended.is_set() else statement_fault(self.profile['name'], error)
            if fault.cause == 'outage':
                self.lost = fault
                raise fault from None
            raise

    def make(self, text, collection, fill=None):
        """Make temporary objects between two read-only transactions. fill: a function that writes rows which stay for the later calls. A change of the collection between them ends the call, and it runs again."""
        self.run('COMMIT')
        self.run('BEGIN READ WRITE')
        try:
            self.run(text)
            if fill is not None:
                fill()
        except StoreFault as fault:
            if fault.cause == 'permission':
                raise StoreFault('permission', f"the identity of profile {self.profile['name']} has no right TEMP on the database. A question on a case needs it, and "
                                               'a search in a collection of an earlier program too: the next kb/collection_load.py load gives such a collection its word index') from None
            raise
        self.run('COMMIT')
        self.run(self.opening)
        self.place(collection.schema)
        if collection.revision and [row['revision'] for row in collection_rows(self, collection.collection)] != [collection.revision]:
            self.lost = StoreFault('outage', f"another program changed the collection on the server of profile {self.profile['name']} during the call; the next call reads the new revision")
            raise self.lost

    def place(self, schema):
        from psycopg import sql
        self.run(sql.SQL('SET LOCAL search_path TO {}, pg_temp').format(sql.Identifier(schema)))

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
            probe(self.profile, self.test)
        except StoreFault:
            self.profile['silent'] = True
        return fault

    def within(self, seconds=None):
        """Give each further statement this time at most, or the time of the profile.

        A search gives a source a part of its time. The wait for a line without an answer and the test of its address then take one half of
        this part each, and one twentieth of connect_seconds at least, so the other sources of the search keep their time."""
        left, grace, self.test = milliseconds(self.profile['statement_seconds']), self.grace, None
        if seconds is not None:
            left = min(left or 2**31 - 1, milliseconds(max(seconds, 0.001)))
            self.test = grace = min(grace, max(left / 2000, grace / 20))
        self.run(f'SET LOCAL statement_timeout={left}')
        self.seconds = left / 1000 + grace if left else None

    def close(self):
        self.line.close()
        self.db.close()


# One open connection for each profile: the next call of this process uses it. {settings of the profile: session}
IDLE, IDLE_LOCK = {}, threading.Lock()


def profile_key(profile):
    return json.dumps({name: value for name, value in profile.items() if name not in ('outage', 'silent', 'returned', 'counted')}, sort_keys=True, default=str)


def take_session(profile):
    """The kept connection of a profile, or a new one. release_session gave the kept one the role, the search_path and the settings of a new one."""
    with IDLE_LOCK:
        session = IDLE.pop(profile_key(profile), None)
    if session is None or 'outage' in profile or os.getpid() != session.process:
        return Session(profile)
    session.profile, session.requests, session.lost, session.test = profile, 0, None, None
    full, session.seconds = session.full_seconds, session.grace
    try:
        if select.select([session.line], [], [], 0)[0]:     # the server ended the line, or it says something that no call asked
            raise StoreFault('outage', 'the kept connection ended')
        session.run(session.opening)
    except (StoreFault, OSError, ValueError):
        session.close()
        if profile.get('silent'):
            raise StoreFault('outage', profile['outage']) from None
        profile.pop('outage', None)         # the address answers, so only the kept line ended
        return Session(profile)
    session.seconds = full
    return session


def release_session(session):
    """Keep the connection of a call for the next one of its profile, or close it: after an outage, and beside another kept one.
    The word index that a call builds for the collection of an earlier program ends with its connection."""
    if 'words' not in session.temporary and session.lost is None and not session.db.closed and not session.profile.get('silent'):
        try:
            for text in ('ROLLBACK', 'RESET ROLE', 'RESET ALL'):
                session.run(text)
            if session.db.info.transaction_status.name == 'IDLE':
                session.process = os.getpid()
                with IDLE_LOCK:
                    other = IDLE.setdefault(profile_key(session.profile), session)
                if other is session:
                    return
        except (StoreFault, OSError):
            pass
    session.close()


# The columns of a collection schema, in their order. readable: the identity can read the table. limited: a row rule holds for it, or it
# is a view, so its rows can change without a new revision.
COLUMNS = """
SELECT c.relname::text AS name, a.attname::text AS field, format_type(a.atttypid, NULL) AS type,
  has_table_privilege(c.oid, 'SELECT') AS readable, c.relkind NOT IN ('r','p') OR row_security_active(c.oid) AS limited,
  a.attcollation NOT IN (0, 'pg_catalog."C"'::regcollation) AS foreign_order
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

    def __init__(self, profile, collection, staged=None):
        """staged: the schema of a copy that no reader sees yet. kb/collection_load.py compares it with its file."""
        self.collection, self.profile = collection, profile['name']
        self.project = None         # the project whose activations of published rules count; None: the project of this process
        self.session = session = take_session(profile)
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
            self.fields, self.hidden, self.limited, self.schema = {}, set(), set(), schema
            self.foreign = set()        # the columns whose order is another one than the order of SQLite
            for column in session.run(COLUMNS, [schema]):
                if column['readable']:
                    self.fields.setdefault(column['name'], {})[column['field']] = column['type']
                else:
                    self.hidden.add(column['name'])
                if column['foreign_order']:
                    self.foreign.add((column['name'], column['field']))
                if column['limited'] and column['name'] not in own_tables():
                    self.limited.add(column['name'])
            owner = [collection, schema, self.fields]
            if session.temporary and session.owner != owner:        # the temporary objects of a kept connection belong to another form of a collection
                session.close()
                return self.__init__(profile, collection, staged)
            session.owner = owner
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
            session.place(schema)
            self.survey()
        except BaseException:
            session.close()
            raise
        from catalog_search import _token
        self.token = _token(['postgresql', collection, *(profile[name] for name in ('host', 'port', 'database', 'schema')), self.revision])
        self.database = None
        self.owner = [self.token, profile['user'], {name: list(fields) for name, fields in self.fields.items()}, sorted(self.limited), sorted(self.hidden)]

    @property
    def requests(self):
        return self.session.requests

    @property
    def earlier(self):
        """True for a collection without the word index of this program: an earlier program or another one wrote it."""
        return not set(postgres_search.SEARCH_TABLES) <= self.fields.keys() or 'revision' not in self.fields['kb_word_record']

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

    def close(self):
        if self.database is not None:
            self.database.close()
        release_session(self.session)

    def copy(self, place=None):
        """The reader of this call. place: the path of the collection in the catalogue, which can name a file that does not exist."""
        if self.database is None:
            self.database = ServerReader(self, place)
        return self.database

    def survey(self):
        """Set tools and layers, in the order of capabilities of kb/mcp_catalog.py, and unread_kinds, the kinds of records that the collection
        of an earlier program holds and that no tool reads before its next load. denied_kinds holds the kinds with a table that the role has no
        right to read."""
        import mcp_catalog
        held, self.tools = self.fields.keys(), ['statements', 'statement_source']
        cases = self.ontology and mcp_catalog.case_tables(held)
        self.layers = ['statements', *(['ontology'] if self.ontology else [])]
        further = {kind: not (self.earlier and kind != 'discovery') and set(index) <= held for kind, (tables, _, index) in FURTHER_KINDS.items() if set(tables) <= held}
        asked = {kind: f'SELECT 1 FROM {FURTHER_KINDS[kind][0][0]}' for kind, read in further.items() if not read}
        if cases:
            asked['rule'] = "SELECT 1 FROM kb_inference_rule WHERE kind='case'"
        self.denied_kinds = [kind for kind, (tables, *_) in FURTHER_KINDS.items() if set(tables) & self.hidden and set(tables) <= held | self.hidden]
        row = self.session.run('SELECT ' + ', '.join(f'EXISTS ({query}) AS {name}' for name, query in asked.items()))[0] if asked else {}
        self.unread_kinds = [kind for kind in asked if kind != 'rule' and row[kind]]
        if self.ontology:
            self.tools += ['facts', 'passages', 'passage_source', *(mcp_catalog.CASE_TOOLS if cases else ()),
                           *(mcp_catalog.rule_search.TOOLS if row.get('rule') else ())]
            if 'kb_domain' in held and all(columns <= self.fields.get(table, {}).keys() for table, columns in mcp_catalog.MEANING_COLUMNS.items()):
                self.tools.append('meanings')
        for kind in (kind for kind, read in further.items() if read):
            self.tools += {'resource': mcp_catalog.SCHEMAS, 'media': ['media_record'], 'discovery': ['discovery_record']}[kind]
            self.layers.append(FURTHER_KINDS[kind][1])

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
        The tools of the knowledge server read the tables of the records (ServerReader)."""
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


NAMES = re.compile(r'[A-Za-z_]\w*')


def named(name):
    return '"' + name.replace('"', '""') + '"'


Layout = namedtuple('Layout', 'columns keys rowids links views base')


@functools.lru_cache(maxsize=1)
def layout():
    """The tables and the views that the SQL files of this folder define: {table: {column: type}}, {table: key}, the tables with a rowid,
    {table: [(parent, columns, columns of the parent)]}, {view: statement} and the tables that each knowledge base file holds."""
    tables, views, base = {}, {}, None
    for name in ('schema.sql', 'ontology.sql', 'resources.sql', 'media_reference.sql', 'discovery.sql'):
        for text in sqlite_forms.script(Path(__file__).with_name(name).read_text(encoding='utf-8')):
            if re.match(r'(?i)CREATE\s+TABLE', text):
                table = sqlite_forms.parse_table(text)
                tables[table['name']] = table
            elif found := re.match(r'(?i)CREATE\s+VIEW\s+(\w+)', text):
                views[found[1]] = text
        base = base or set(tables)
    sqlite_forms.resolve(tables)
    links = {name: [(parent, columns, targets) for columns, parent, targets in table['references']
                    if set(columns) <= {*table['key'], *LINK_COLUMNS.get(name, ())}] for name, table in tables.items() if name not in RECORD_TABLES}
    return Layout({name: {column['name']: column['kind'] for column in table['columns']} for name, table in tables.items()},
                  {name: table['key'] for name, table in tables.items()}, {name for name, table in tables.items() if table['rowid']}, links, views, base)


class Row(tuple):
    """A row with the access of sqlite3.Row: by number, by slice and by name."""

    __slots__ = ()
    places = {}

    def keys(self):
        return list(self.places)

    def __getitem__(self, key):
        if isinstance(key, str):
            place = self.places.get(key)
            if place is None:
                place = next((place for name, place in self.places.items() if name.lower() == key.lower()), None)
            if place is None:
                raise IndexError('No item with that key')
            key = place
        return tuple.__getitem__(self, key)


@functools.lru_cache(maxsize=2000)
def row_class(names):
    return type('Row', (Row,), dict(__slots__=(), places={name: place for place, name in reversed(list(enumerate(names)))} if len(set(names)) < len(names)
                                    else {name: place for place, name in enumerate(names)}))


class Rows:
    """The result of a statement, with the methods of sqlite3.Cursor that the readers and the load path use."""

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
        return self

    def __next__(self):
        row = self.fetchone()
        if row is None:
            raise StopIteration
        return row


class Watch:
    """One thread that asks the handler of a reader while a statement runs, and stops the statement on the server."""

    def __init__(self, line):
        self.line, self.lock, self.ended, self.handler = line, threading.Lock(), threading.Event(), None
        threading.Thread(target=self.look, daemon=True).start()

    def look(self):
        while not self.ended.wait(LOOK_SECONDS):
            with self.lock:         # no statement ends while its stop is on the way, so the stop meets no later statement
                if self.handler is not None and self.handler():
                    with suppress(Exception):
                        self.line.cancel_safe()

    @contextmanager
    def over(self, handler):
        with self.lock:
            self.handler = handler
        try:
            yield
        finally:
            with self.lock:
                self.handler = None


# The time between two looks at the handler of a running statement.
LOOK_SECONDS = 0.02
# The translated statements of the last layouts that this process read: {layout: {(statement, types of its values): text}}.
FORMS, FORMS_KEPT, FORMS_LOCK = OrderedDict(), 20, threading.Lock()
KIND_OF = {bool: 'bigint', int: 'bigint', float: 'float8', str: 'text', bytes: 'bytea', type(None): 'null'}
# The temporary tables of one call of kb/consult.py. PostgreSQL makes a temporary table outside a read-only transaction only.
CASE_TABLES = ('active_fact', 'list_gap', 'list_node')


# The count of functions that ServerReader.together runs side by side. A longer list runs in several groups.
SIDE_BY_SIDE = 1000


class Turns:
    """The functions of ServerReader.together: which one waits with which statement, and the answer of each one."""

    def __init__(self, waiting, back, go):
        self.waiting, self.back, self.go, self.answers, self.own = waiting, back, go, {}, threading.local()
        self.ended = None       # the error that ended the group

    def ask(self, query, values, handler):
        if self.ended is not None:
            raise self.ended
        number = self.own.number
        self.waiting[number] = query, values, handler
        self.back.release()
        self.go[number].acquire()
        if self.ended is not None:
            raise self.ended
        rows, error = self.answers.pop(number)
        if error is not None:
            raise error
        return rows


def outcome_of(task):
    try:
        return task(), None
    except Exception as error:
        return None, error


class ServerReader:
    """One server collection behind the methods of sqlite3.Connection that the readers of a file use. It holds no table.

    execute gives a statement of a file its form for PostgreSQL (kb/sqlite_forms.py), so one text serves both stores. relations names a
    query for each table whose stored rows are not the rows of a reader: a link to a record that a row rule hides, a published rule
    that the project did not activate, and a table that the collection or the role does not have. word search: kb/postgres_search.py.
    limited: a row rule or an absent right can hide a record. cut_proofs: the facts whose proof lost a step in this way."""

    row_factory = trace = turns = None
    rest_most = math.inf

    def __init__(self, collection, place=None):
        self.collection, self.place, self.fields = collection, place, collection.fields
        collection.activations()
        self.token = collection.token
        self.limited = bool(collection.limited or collection.hidden - set(own_tables()))
        self.values, self.stop, self.index, self.as_of, self.further = {}, None, None, None, {}
        self.held, self.known, self.temporary, self.views, self.shown, self.in_transaction = {}, {}, collection.session.temporary, {}, set(), False
        self.file = None        # kb/parallel_read.py: the rows of the local file that this reader also gives
        self.rules = self._cut = self.watch = None
        for kind, change in ((16, int), (1700, number)):
            collection.session.db.adapters.register_loader(kind, loader(change))
        known = layout()
        hidden = collection.hidden & known.columns.keys()
        self.absent = (known.base | hidden) - self.fields.keys()
        # The tables of a file reader: those with a readable form, and those that a reader of a file expects.
        self.names = {name: [column for column in fields if column != 'rowid'] for name, fields in self.fields.items() if name not in own_tables()}
        self.names.update({name: list(known.columns[name]) for name in self.absent})
        for view, sql in known.views.items():
            used = set(NAMES.findall(sql)) & (known.columns.keys() | known.views.keys()) - {view}
            if view not in self.names and used <= self.names.keys() | self.held.keys():
                self.held[view] = sql
        collection.session.run('SAVEPOINT reader')

    @property
    def keep(self):
        """True when the token alone tells that a later call can use a value of this call."""
        return not self.limited and bool(self.collection.revision) and self.file is None

    @property
    def kept_mark(self):
        """(place, state) of a value that a later call can use (file_cache.file_value), or None. A new state replaces the value of the earlier one."""
        owner = self.collection
        return (('server', owner.profile, owner.collection, owner.owner[1]), json.dumps([self.token, owner.owner])) if self.keep else None

    def close(self):
        if self.watch is not None:
            self.watch.ended.set()
        self.values, self.index = {}, None

    # Relations

    def relation(self, name, rowid=False):
        """The name of a table, or the query that gives the rows of this reader."""
        return self.relations(rowid).get(name) or named(name)

    def relations(self, rowid=False):
        found = self.known.get(rowid)
        if found is None:
            found = self.known[rowid] = {}
            for name in self.names:
                text = self.query(name, rowid)
                if text is not None:
                    found[name] = text
            tables = ', '.join(f"('table', {literal(name)}, {literal(name)}, NULL)" for name in sorted(self.names))
            tables += ''.join(f", ('table', '{name}', '{name}', NULL)" for name, tool in (('discovery_fts', 'discovery_record'), ('resource_fts', 'discover'))
                              if tool in self.collection.tools)
            views = ''.join(f", ('view', {literal(name)}, {literal(name)}, NULL)" for name in sorted(self.held))
            found['sqlite_schema'] = found['sqlite_master'] = f'(SELECT * FROM (VALUES {tables}{views}) AS s(type, name, tbl_name, sql))'
        return found

    def query(self, name, rowid):
        """The rows of a table for this reader, or None for the plain table."""
        text = self.stored(name, rowid)
        return text if self.file is None else self.file.joined(self, name, rowid, text)

    def stored(self, name, rowid):
        known, fields = layout(), self.fields.get(name)
        kinds = known.columns.get(name, {})
        if fields is None:
            return '(SELECT ' + ', '.join(f'NULL::{kind} AS {named(column)}' for column, kind in kinds.items()) + ', NULL::bigint AS rowid WHERE false)'
        plain, columns = True, []
        for column, kind in fields.items():
            wanted, text = kinds.get(column, kind), named(column)
            if kind != wanted and {kind, wanted} <= {'text', 'bigint', 'integer', 'double precision', 'character varying'}:
                text, plain = f'{text}::{wanted}', False
            if wanted == 'text' and (name, column) in self.collection.foreign:
                text, plain = f'{text} COLLATE "C"', False
            columns.append(f'{text} AS {named(column)}')
        if rowid and 'rowid' not in fields and name in known.rowids:
            key = [column for column in known.keys.get(name, ()) if column in fields]
            columns.append(f"row_number() OVER (ORDER BY {', '.join(map(named, key)) or '1'}) AS rowid")
            plain = False
        conditions, source = [], 't'
        if self.limited:
            for parent, own, targets in known.links.get(name, ()):
                if parent in self.names and parent != name and set(own) <= fields.keys():
                    conditions.append(f"({' OR '.join(f't.{named(column)} IS NULL' for column in own)} OR {self.linked(parent, own, targets)})")
        if name == 'kb_inference_rule' and self.changed_rules():
            columns = [f't.{named(column)}' if column != 'valid_until' else 'CASE WHEN w.ends THEN w.valid_until ELSE t.valid_until END AS valid_until' for column in fields]
            source = (f"t LEFT JOIN json_to_recordset({literal(json.dumps(self.rules[1]))}::json) AS w(id text, number bigint, gone boolean, ends boolean, valid_until text) "
                      'ON w.id = t.rule_id AND w.number = t.version')
            conditions.append('w.gone IS NOT TRUE')
            plain = False
        if plain and not conditions:
            return None
        return f"(SELECT {', '.join(columns)} FROM {named(name)} {source}{' WHERE ' + ' AND '.join(conditions) if conditions else ''})"

    def linked(self, parent, own, targets, alias='t'):
        held = ' AND '.join(f'p.{named(target)} = {alias}.{named(column)}' for column, target in zip(own, targets))
        return f'EXISTS (SELECT 1 FROM {self.query(parent, False) or named(parent)} p WHERE {held})'

    def changed_rules(self):
        """The changes that the activations of the project make in the published rules (kb/publication.py)."""
        if self.rules is None:
            import publication
            self.rules = publication.withheld_rules(self.collection) if self.collection.published else ([], [])
        return self.rules[1]

    @property
    def withheld(self):
        """The published rules without an activation of the project."""
        self.changed_rules()
        return self.rules[0]

    @property
    def cut_proofs(self):
        if self._cut is None:
            self._cut = set()
            for name in ('kb_fact_premise', 'kb_fact_trace') if self.limited else ():
                for parent, own, targets in layout().links[name]:
                    if name in self.fields and parent in self.names:
                        self._cut |= {row[0] for row in self.fetch(
                            f"SELECT fact_id FROM {name} t WHERE {' AND '.join(f't.{named(column)} IS NOT NULL' for column in own)} AND NOT {self.linked(parent, own, targets)}")}
        return self._cut

    # Statements

    def set_progress_handler(self, handler, steps):
        self.stop = handler

    def set_trace_callback(self, callback):
        self.trace = callback

    def set_authorizer(self, _):
        pass

    def create_function(self, name, count, function, deterministic=False):
        """The server has its own form of each function of the readers. as_of_date() gets a value for the later statements."""
        if name == 'as_of_date':
            self.as_of = (function(),)

    def translate(self, sql, relations=None, kinds=None):
        """The text of a statement for the server. relations: further queries for the names of tables."""
        if 'normalized' in sql and NORMALIZED.search(sql):
            self.normalized()
        rowid = 'rowid' in sql.lower()
        names = {**self.relations(rowid), **(relations or {})}
        for name in CASE_TABLES:
            if name in self.shown:
                names[name] = f'pg_temp.{name}'
        columns = {**self.names, 'active_fact': self.names.get('kb_fact', [])}
        return sqlite_forms.translate(sql, {**self.held, **self.views}, columns, self.as_of, layout().keys, relations=names, kinds=kinds, temporary=self.shown,
                                      functions=self.functions())[0]

    def functions(self):
        """The schema of each function that the server computes."""
        place = 'pg_temp.' if 'normalized' in self.temporary else ''
        return dict(normalized=place + 'normalized', number_test='pg_temp.number_test', same_value='pg_temp.same_value')

    def form(self, sql, values):
        if self.file is not None:
            self.file.load(self, sql)
        kinds = {name: KIND_OF.get(type(value), 'text') for name, value in values.items()}
        shape = json.dumps([self.collection.owner[2:], self.collection.schema, self.limited, self.rules and self.rules[1], sorted(self.shown), sorted(self.temporary), self.views, self.file is not None,
                            self.as_of], sort_keys=True)
        key = sql, tuple(kinds.values())
        with FORMS_LOCK:
            known = FORMS.setdefault(shape, {})
            FORMS.move_to_end(shape)
            while len(FORMS) > FORMS_KEPT:
                FORMS.popitem(last=False)
        text = known.get(key)
        if text is None:
            before = len(self.temporary)
            text = self.translate(sql, kinds=kinds)
            if len(self.temporary) == before and len(known) < FORMS_KEPT * 1000:
                known[key] = text
        return text

    @staticmethod
    def numbered(values):
        return dict(values) if isinstance(values, dict) else {f'p{place}': value for place, value in enumerate(values, 1)}

    def execute(self, sql, values=()):
        word = sql.split(None, 1)[0].upper().rstrip(';') if sql.strip() else ''
        if word == 'PRAGMA':
            return self.pragma(sql)
        if word in ('CREATE', 'DROP'):
            return self.define(sql)
        if word in ('BEGIN', 'COMMIT', 'END', 'ROLLBACK', 'SAVEPOINT', 'RELEASE'):
            return self.control(word, sql)
        values = self.numbered(values)
        if 'sqlite_schema' in sql or 'sqlite_master' in sql:        # the names of the tables stay equal during a call
            key = 'names', sql, json.dumps(values)
            if key not in self.values:
                found = self.fetch(self.form(sql, values), values)
                self.values[key] = found.fetchall(), found.description
            rows, description = self.values[key]
            return Rows(iter(rows), len(rows), description)
        if name := next((name for name in ('discovery_fts', 'resource_fts') if name in sql), None):
            return self.full_text(name).execute(sql, tuple(values.values()))
        found = self.fetch(self.form(sql, values), values)
        if word not in ('SELECT', 'WITH'):
            self.mark()
        return found

    def executemany(self, sql, rows):
        rows = [self.numbered(row) for row in rows]
        for row in rows:
            self.fetch(self.form(sql, row), row)
        if rows:
            self.mark()
        return Rows(rowcount=len(rows))

    def together(self, tasks):
        """(value, None) or (None, error) of each function of a list. The functions run side by side up to their next statement, and the equal
        statements of all of them go to the server as one. One function runs at a time, so they share this reader as one after the other does."""
        if self.turns is not None or len(tasks) < 2 or self.file is not None:
            return [outcome_of(task) for task in tasks]
        found = []
        while len(found) < len(tasks):      # a computer starts a limited count of threads, and a request can ask for any count of records
            found += self.side_by_side(tasks[len(found):len(found) + SIDE_BY_SIDE])
        return found

    def side_by_side(self, tasks):
        """The outcomes of the first tasks, one thread for each. The list is shorter than tasks when the computer starts fewer threads."""
        found, waiting = [None] * len(tasks), {}
        back = threading.Semaphore(0)
        self.turns = turns = Turns(waiting, back, [threading.Semaphore(0) for _ in tasks])

        def run(number):
            turns.go[number].acquire()
            if turns.ended is None:
                turns.own.number = number
                found[number] = outcome_of(tasks[number])
                back.release()
        threads = []
        try:
            for number in range(len(tasks)):
                thread = threading.Thread(target=run, args=(number,), daemon=True)
                try:
                    thread.start()
                except RuntimeError:        # no further thread
                    break
                threads.append(thread)
            ready = range(len(threads))
            while ready:
                for number in ready:
                    turns.go[number].release()
                    back.acquire()
                asked = dict(waiting)
                waiting.clear()
                self.turns = None
                try:
                    self.answer(asked, turns.answers)
                finally:
                    self.turns = turns
                ready = list(asked)
        except BaseException as error:
            turns.ended = error if isinstance(error, Exception) else Stopped()
            for number, thread in enumerate(threads):
                turns.go[number].release()
                thread.join()
            raise
        finally:
            self.turns = None
        return found[:len(threads)] or [outcome_of(tasks[0])]

    def answer(self, asked, answers):
        """Read the statements of {number: (statement, values, handler)}, each group of equal texts with one statement."""
        groups = {}
        for number, (query, values, handler) in asked.items():
            groups.setdefault((query, handler) if isinstance(query, str) and re.match(r'\s*(?:SELECT|WITH)\b', query, re.I) else number, {}).setdefault(
                json.dumps(values, sort_keys=True, default=repr), []).append(number)
        for same in groups.values():
            query, _, handler = asked[next(iter(same.values()))[0]]
            each = [asked[numbers[0]][1] for numbers in same.values()]
            kinds = {name: type(value) for name, value in (each[0] or {}).items()}
            if len(each) > 1 and set(kinds.values()) <= {str, int} and all({name: type(value) for name, value in values.items()} == kinds for values in each):
                text = query
                for name in kinds:
                    text = text.replace(f'%({name})s', f'k.{named(name)}')
                arrays = ', '.join(f"%({name})s::{'text' if kind is str else 'bigint'}[]" for name, kind in kinds.items())
                try:
                    rows = self.fetch(f"SELECT q.*, k.asked FROM unnest({arrays}) WITH ORDINALITY AS k({', '.join(map(named, kinds))}, asked) "
                                      f'CROSS JOIN LATERAL (SELECT q.*, row_number() OVER () AS place FROM ({text}) q) q ORDER BY k.asked, q.place',
                                      {name: [values[name] for values in each] for name in kinds}, handler)
                except (Refused, StoreFault):       # one of them has a refused value, so each one gets its own statement
                    rows = None
                if rows is not None:
                    parts, names = [[] for _ in each], [column[0] for column in rows.description[:-2]]
                    for row in rows:
                        parts[row[-1] - 1].append(tuple(row)[:-2])
                    for numbers, part in zip(same.values(), parts):
                        answers.update({number: (self.rows(part, names), None) for number in numbers})
                    continue
            for numbers, values in zip(same.values(), each):
                rows, error = outcome_of(lambda: self.fetch(query, values, handler))
                kept = None if error else rows.fetchall()
                for number in numbers:
                    answers[number] = (None, error) if error else (Rows(iter(kept), rows.rowcount, rows.description), None)

    def fetch(self, query, values=None, handler=None):
        """The rows of a statement of the server. A handler that gives a true value ends the statement."""
        if self.turns is not None:
            return self.turns.ask(query, values, handler)
        handler, session = handler or self.stop, self.collection.session
        if handler is not None and handler():
            raise Stopped()
        if self.trace is not None:
            self.trace(query)
        if handler is not None and self.watch is None:
            self.watch = Watch(session.db)
        values = {name: UNSENDABLE.sub('\uffff', value) if isinstance(value, str) else value for name, value in values.items()} if values else values
        try:
            with self.watch.over(handler) if handler is not None else suppress():
                cursor = session.send(query, values or None)
            if cursor.description is None:
                return Rows((), cursor.rowcount)
            names = tuple(column.name for column in cursor.description)
            return Rows(map(row_class(names), cursor.fetchall()), cursor.rowcount, [(name,) + (None,) * 6 for name in names])
        except driver().Error as error:
            state = getattr(error, 'sqlstate', None) or ''
            fault = statement_fault(session.profile['name'], error)
            if session.lost is None:
                session.run('ROLLBACK TO SAVEPOINT reader')
            if state == '57014' and handler is not None and handler():
                raise Stopped() from None
            if state[:2] == '22':       # the value comes from the request, so the reply names no statement
                raise Refused(f'the server refuses a value of the request (SQLSTATE {state})') from None
            if state[:2] in ('42', '21') and state != '42501':
                raise Refused(f'the server refuses the statement (SQLSTATE {state}): ' + ' '.join(str(query).split())[:300]) from None
            raise fault from None

    @staticmethod
    def rows(rows, names):
        return Rows(map(row_class(tuple(names)), rows), len(rows), [(name,) + (None,) * 6 for name in names])

    def mark(self):
        """A later refused statement keeps the temporary rows up to here."""
        self.collection.session.run('RELEASE SAVEPOINT reader; SAVEPOINT reader')

    def control(self, word, sql):
        name = re.fullmatch(r'(?i)\s*(?:SAVEPOINT|RELEASE(?:\s+SAVEPOINT)?|ROLLBACK(?:\s+TRANSACTION)?\s+TO(?:\s+SAVEPOINT)?)\s+(\w+)\s*;?\s*', sql)
        if name:        # no other savepoint of this call stands above the one of the reader
            text = {'SAVEPOINT': 'RELEASE SAVEPOINT reader; SAVEPOINT {0}; SAVEPOINT reader', 'RELEASE': 'RELEASE SAVEPOINT {0}; SAVEPOINT reader',
                    'ROLLBACK': 'ROLLBACK TO SAVEPOINT {0}; SAVEPOINT reader'}[word]
            self.collection.session.run(text.format(name[1]))
        return Rows()

    def commit(self):
        pass

    rollback = commit

    def pragma(self, sql):
        found = re.fullmatch(r'(?is)\s*PRAGMA\s+(?:(\w+)\.)?(\w+)\s*(?:\(\s*["\']?([^"\')]+)["\']?\s*\)|=\s*(\S+))?\s*;?\s*', sql)
        if found is None:
            raise sqlite_forms.refused(sql)
        name, value = found[2].lower(), found[3]
        if name == 'table_info':
            kinds, keys = self.fields.get(value) or layout().columns.get(value, {}), layout().keys.get(value, [])
            return self.rows([(place, column, kinds.get(column, 'text'), 0, None, keys.index(column) + 1 if column in keys else 0)
                              for place, column in enumerate(self.names.get(value, ()))], ('cid', 'name', 'type', 'notnull', 'dflt_value', 'pk'))
        if name == 'table_list':
            return self.rows([('main', name, 'table', len(columns), 0, 0) for name, columns in self.names.items()] +
                             [('main', name, 'view', 0, 0, 0) for name in self.held], ('schema', 'name', 'type', 'ncol', 'wr', 'strict'))
        return self.rows({'database_list': [(0, 'main', '')], 'query_only': [(1,)], 'foreign_keys': [(0,)]}.get(name, []) if value is None and found[4] is None else [],
                         ('seq', 'name', 'file') if name == 'database_list' else (name,))

    # Temporary tables

    def make(self, name, text):
        """Make temporary objects outside the read-only transaction, once for this connection."""
        if name not in self.temporary:
            self.collection.session.make(text, self.collection)
            self.collection.session.run('SAVEPOINT reader')
            self.temporary.add(name)

    def normalized(self):
        if self.collection.earlier:
            self.make('normalized', postgres_search.normalized_function().format('pg_temp').replace('CREATE FUNCTION', 'CREATE OR REPLACE FUNCTION'))

    @contextmanager
    def case(self):
        """This connection for a call of kb/consult.py, which writes temporary tables. The next call finds none of their rows."""
        columns = ', '.join(f'{named(name)} {"text COLLATE " + chr(34) + "C" + chr(34) if kind in ("text", "character varying") else kind}'
                            for name, kind in ((name, layout().columns['kb_fact'].get(name) or self.fields['kb_fact'][name]) for name in self.names['kb_fact']))
        self.make('case', f'CREATE TEMP TABLE active_fact(rowid bigint PRIMARY KEY, {columns});' + postgres_search.case_text())
        try:
            yield self
        finally:
            self.shown.clear()
            self.views.clear()

    def define(self, sql):
        """CREATE and DROP of the temporary tables of a case: the tables exist, so a statement fills or empties one."""
        text = ' '.join(sql.split()).rstrip(';')
        if re.match(r'(?i)CREATE (UNIQUE )?INDEX temp\.', text):
            return Rows()
        if found := re.fullmatch(r'(?i)DROP (?:TABLE|VIEW) (?:IF EXISTS )?temp\.(\w+)', text):
            self.shown.discard(found[1])
            self.views.pop(found[1], None)
            return Rows()
        if found := re.fullmatch(r'(?i)CREATE TEMP VIEW (\w+) AS (SELECT .*)', text):
            self.views[found[1]] = text
            return Rows()
        if 'case' in self.temporary and (found := re.fullmatch(r'(?i)CREATE TEMP TABLE (?:IF NOT EXISTS )?(\w+) ?(?:AS (SELECT .*)|\(.*)', text)) and found[1] in CASE_TABLES:
            name, rows = found[1], found[2]
            if rows is None and name in self.shown:
                return Rows()
            query = rows and self.form(rows, {})
            self.fetch(f'DELETE FROM pg_temp.{name}')
            self.shown.add(name)
            if query:
                columns = ', '.join(map(named, self.names['kb_fact']))
                self.fetch(f'INSERT INTO pg_temp.{name}(rowid, {columns}) SELECT row_number() OVER (), {columns} FROM ({query}) AS q')
                self.fetch(f'ANALYZE pg_temp.{name}')
            self.mark()
            return Rows()
        raise sqlite_forms.refused(sql)

    def copy_rows(self, table, columns, rows):
        with self.collection.session.db.cursor() as cursor, cursor.copy(f'COPY {table}({columns}) FROM STDIN') as line:
            for row in rows:
                line.write_row(row)
        self.mark()

    # The word index

    def open_index(self):
        """The word index of the server (kb/postgres_search.py)."""
        if self.index is None:
            self.collection.searchable()
            if self.collection.earlier:
                self.make('words', postgres_search.TEMPORARY)
                index = postgres_search.ServerIndex(self, 'pg_temp.')
                postgres_search.fill(self)
            else:
                index = postgres_search.ServerIndex(self, stored=bool(self.fetch('SELECT kb_open()').fetchone()[0]))
            self.index = index
        return self.index

    def full_text(self, name):
        """The full-text index of the pages or of the resources (kb/postgres_pages.py)."""
        if name not in self.further:
            import postgres_pages
            kind = postgres_pages.PageIndex if name == 'discovery_fts' else postgres_pages.ResourceIndex
            self.further[name] = kind(self, bool(self.fetch('SELECT kb_pages_open()').fetchone()[0]))
        return self.further[name]

    @property
    def rest_seconds(self):
        """The time for the matches and their records after the time limit of a search. rest_most limits it in a call with several sources."""
        return min(self.collection.session.profile['rest_seconds'] or math.inf, self.rest_most)

    def begin_rest(self):
        """The time limit of the search ended: give each further statement the time of rest_seconds."""
        self.collection.session.within(self.rest_seconds if self.rest_seconds < math.inf else None)

    @contextmanager
    def index_part(self, part):
        """The word index part in the place of the complete one."""
        before, self.index = self.index, part
        try:
            yield
        finally:
            self.index = before

    # Vectors

    def nearest(self, record, text, kinds, limit, seconds, words=None):
        """The nearest visible records by the stored vectors of a model, and further keys of the state. A StoreFault or a ValueError gives the reason of
        their absence. The server compares each vector, so a hidden record takes no place. words (catalog_search.ServerWords): the server joins this
        order with its own and gives a ServerOrder."""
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
        tables = {**{kind: (table, key) for kind, (_, table, key) in KINDS.items()}, **postgres_search.SEARCHED, 'discovery': ('discovery_record', 'discovery_id')}
        kinds = [kind for kind in kinds if kind in tables and tables[kind][0] in fields]
        visible = ' OR '.join(f"p.kind='{kind}' AND EXISTS (SELECT 1 FROM {tables[kind][0]} r WHERE r.{tables[kind][1]}=p.id"
                              + (' AND r.revision=p.revision)' if kind == 'resource' else ')') for kind in kinds) or 'false'
        near = f'round((-(v.value::{vector} {operator} %(asked)s::{vector}))::numeric, 6)::float8'
        source = f'FROM kb_text_part p JOIN kb_text_vector v ON v.digest=p.digest AND v.model=%(model)s AND v.definition=ANY(%(definitions)s) AND v.size=%(size)s WHERE {visible}'
        values = dict(asked='[' + ','.join(repr(value / length) for value in asked) + ']', model=record['key'], definitions=definitions, size=size)
        revision = "CASE WHEN p.kind='resource' THEN p.revision END"
        if self.limited:
            import vector_index
            rows = self.fetch(f'SELECT p.kind, p.id, {revision}, p.digest, p.facts, {near} {source}', values).fetchall()
            # The text of a visible record can hold a hidden written form. Such a vector gives no place.
            present = {(kind, ident, hashlib.sha256(part.encode()).digest()[:16]) for kind, ident, _, title, body in vector_index.record_texts(self, kinds, rows[0][4])
                       for one in (body if isinstance(body, tuple) else (body,)) for part in vector_index.text_parts(title, one)} if rows else ()
            best = {}
            for kind, ident, number, digest, _, value in rows:
                if (kind, ident, bytes(digest)) in present:
                    best[kind, ident, number] = max(value, best.get((kind, ident, number), -2.0))
            order = sorted(best.items(), key=lambda row: (-row[1], row[0][:2], row[0][2] or 0))
            found, total = [(*key, value) for key, value in order[:limit]], len(order)
        else:
            best = f'SELECT p.kind, p.id, {revision} AS revision, max({near}) AS near {source} GROUP BY 1, 2, 3'
            values['limit'] = limit
            if words is None:
                rows = self.fetch(f'SELECT kind, id, revision, near, count(*) OVER () FROM ({best}) AS n ORDER BY near DESC, kind COLLATE "C", id, revision LIMIT %(limit)s', values).fetchall()
                found, total = [tuple(row)[:4] for row in rows], rows[0][4] if rows else 0
            else:
                found, total = self.ordered(best, values, words)
        records = sum(self.execute(f'SELECT count(*) FROM {tables[kind][0]}').fetchone()[0] for kind in kinds)
        state = dict(count=min(limit, total), total=total, source=self.token, full_size=size if size != record['size'] else None, method='exact')
        if records > total:
            state['behind'] = f'{records - total} visible records have no vector of this model; the word search finds them'
        return found, state

    def ordered(self, best, values, words):
        """(ServerOrder, records with a vector) of the vectors of a query and the word order of catalog_search.ServerWords, as catalog_search.rank_source
        and Ranking join them: the exact quantities first, then the record that the request names, then the points of the two places."""
        import catalog_search
        import discovery
        lists = [(words.weight / (words.base + place), key) for place, key in enumerate(words.keys, 1)]
        lists += [(words.weight / (words.base + place), ('discovery', ident, None)) for place, ident in enumerate(words.pages, 1)]
        marks = {key: [0, 0] for key in (*words.exact, *words.named)}
        for place, counts in enumerate((words.exact, words.named)):
            for key, count in counts.items():
                marks[key][place] = count
        for name, rows in (('word', [(*key, points) for points, key in lists]), ('mark', [(*key, *counts) for key, counts in marks.items()])):
            columns = list(zip(*rows)) or [()] * (4 if name == 'word' else 5)
            values.update({f'{name}_{number}': list(column) for number, column in enumerate(columns)})
        pages = "SELECT NULL::text AS id, NULL::bigint AS number, NULL::text AS digest, NULL::text AS locator WHERE false"
        if 'discovery_record' in self.fields:
            pages = self.form('SELECT r.discovery_id AS id,r.rowid AS number,d.source_sha256 AS digest,r.locator FROM discovery_record r LEFT JOIN ('
                              f'{discovery.SHARED_DIGESTS}) d ON d.source_sha256=r.source_sha256 WHERE {discovery._record_filter({})[0]}', {})
        columns = 'ORDER BY {}points DESC, level DESC, kind COLLATE "C", id, revision'.format
        rows = self.fetch(f"""WITH near AS MATERIALIZED ({best}), page AS MATERIALIZED ({pages}),
            nearest AS MATERIALIZED (SELECT n.*, row_number() OVER (ORDER BY near DESC, kind COLLATE "C", id, revision) AS place FROM near n ORDER BY place LIMIT %(limit)s),
            word AS MATERIALIZED (SELECT * FROM unnest(%(word_0)s::text[], %(word_1)s::text[], %(word_2)s::bigint[], %(word_3)s::float8[]) WITH ORDINALITY AS w(kind, id, revision, points, place)),
            mark AS MATERIALIZED (SELECT * FROM unnest(%(mark_0)s::text[], %(mark_1)s::text[], %(mark_2)s::bigint[], %(mark_3)s::bigint[], %(mark_4)s::bigint[]) AS m(kind, id, revision, count, level)),
            -- Two sources can hold one page. The first of its copies stands for all of them.
            copy AS (SELECT DISTINCT ON (digest, locator) digest, locator, id FROM (
                SELECT p.*, 0 AS list, w.place FROM word w JOIN page p ON p.id = w.id WHERE w.kind = 'discovery' AND p.digest IS NOT NULL
                UNION ALL SELECT p.*, 1, n.place FROM nearest n JOIN page p ON p.id = n.id WHERE n.kind = 'discovery' AND p.digest IS NOT NULL) AS c ORDER BY digest, locator, list, place),
            vector AS (SELECT kind, id, revision, max(near) AS near, row_number() OVER (ORDER BY min(place)) AS place FROM (
                SELECT n.kind, coalesce(c.id, n.id) AS id, n.revision, n.near, n.place FROM nearest n LEFT JOIN page p ON n.kind = 'discovery' AND p.id = n.id
                  LEFT JOIN copy c ON c.digest = p.digest AND c.locator = p.locator WHERE n.kind <> 'discovery' OR p.id IS NOT NULL) AS v GROUP BY 1, 2, 3),
            joined AS (SELECT kind, id, nullif(revision, 0) AS revision, coalesce(w.points, 0) + coalesce(1.0::float8 / (%(base)s + v.place), 0) AS points, near, v.place FROM
                (SELECT kind, id, coalesce(revision, 0) AS revision, points FROM word) AS w FULL JOIN (SELECT kind, id, coalesce(revision, 0) AS revision, near, place FROM vector) AS v
                USING (kind, id, revision)),
            marked AS (SELECT j.*, coalesce(m.count, 0) AS count, coalesce(m.level, 0) AS level FROM joined j
                LEFT JOIN mark m ON m.kind = j.kind AND m.id = j.id AND coalesce(m.revision, 0) = coalesce(j.revision, 0)),
            -- The first of the records that the request names, with the highest level, comes before the others with its count of quantities.
            named AS (SELECT kind, id, revision, (SELECT max(points) + 1 FROM marked) AS points FROM marked WHERE level > 0
                ORDER BY count DESC, level DESC, points DESC, kind COLLATE "C", id, revision LIMIT 1),
            final AS (SELECT m.kind, m.id, m.revision, coalesce(n.points, m.points) AS points, count, level, near, place FROM marked m
                LEFT JOIN named n ON n.kind = m.kind AND n.id = m.id AND n.revision IS NOT DISTINCT FROM m.revision)
            SELECT f.*, p.number FROM (SELECT f.*, row_number() OVER ({columns('count DESC, ')}) AS at, count(*) OVER () AS total, count(*) FILTER (WHERE count > 0) OVER () AS first,
                (SELECT count(*) FROM near) AS known FROM final f) AS f LEFT JOIN page p ON f.kind = 'discovery' AND p.id = f.id
            WHERE at <= %(rows)s OR place <= %(check)s ORDER BY at""",
                          dict(values, base=words.base, rows=words.rows or sys.maxsize, check=catalog_search.NEAREST_CHECK)).fetchall()
        if not rows:
            return catalog_search.ServerOrder([], 0, 0, 0), 0
        shown = sum(row[8] <= (words.rows or sys.maxsize) for row in rows)
        return catalog_search.ServerOrder([((row[0], row[1], row[2]), row[3], row[4], row[5], row[6], row[7], row[12]) for row in rows], shown, rows[0][9], rows[0][10]), rows[0][11]


def loader(change):
    from psycopg.adapt import Loader

    class Changed(Loader):
        def load(self, data):
            text = bytes(data)
            return int(text == b't') if change is int else change(text.decode())
    return Changed


def number(text):
    """A number of the type numeric as int or as float, as SQLite gives a sum or a mean."""
    return int(text) if text.lstrip('-').isdigit() else float(text)


def literal(text):
    """A text as a literal in a statement with values."""
    return "'" + text.replace("'", "''").replace('%', '%%') + "'"
