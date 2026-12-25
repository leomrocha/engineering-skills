"""Read one knowledge collection from PostgreSQL: exact records, lists, the text search and row counts.

Only kb/collection_store.py loads this module, for a route with PostgreSQL. Each call of the knowledge server opens its own
connection with one read-only transaction, so a reply reads one revision and a removed right has effect at the next call.
kb/RESOURCES.md, section "Choose the storage of a project", describes the tables that a server must hold.
"""
from contextlib import contextmanager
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
from collection_store import StoreFault, profile_password, profiles_file
from fact_attestations import OCCURRENCE_PREFIX
from search_index import _normalize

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
TOKEN = re.compile(r'\d+(?:[.,]\d+)+|\w+')
UNSENDABLE = re.compile('[\0\ud800-\udfff]')
ENVIRONMENT = threading.Lock()


def driver():
    try:
        import psycopg
    except ImportError:
        raise StoreFault('driver', 'the PostgreSQL driver psycopg 3 is not installed for this Python; kb/RESOURCES.md names the '
                                   'package') from None
    logging.getLogger('psycopg').setLevel(logging.CRITICAL)       # its messages can hold the host and the user
    return psycopg


def probe(profile):
    """Ask the address for TLS as a client does. Return the network address that answered, or None for a socket.

    An address without an answer, or with another answer than S or N, is an outage."""
    host, port, seconds = profile['host'], profile['port'], profile['connect_seconds'] or None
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
    psycopg = driver()
    password = profile_password(profile)
    address = probe(profile)
    name, limit = profile['name'], profile['connect_seconds']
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
                client_encoding='UTF8', connect_timeout=math.ceil(limit) if limit else 2**31 - 1, options=options, autocommit=True,
                row_factory=psycopg.rows.dict_row, prepare_threshold=None)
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
    """One connection with one read-only transaction. requests counts each statement, also BEGIN and SET."""

    def __init__(self, profile):
        self.profile, self.requests = profile, 0
        self.db = connect(profile)
        try:
            self.run('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY')
        except BaseException:
            self.close()
            raise

    def run(self, query, values=None):
        psycopg = driver()
        for value in values or ():
            for text in value if isinstance(value, list) else (value,):
                if isinstance(text, str) and UNSENDABLE.search(text):
                    raise ValueError('the server cannot hold a text with a NUL character or an unpaired surrogate')
        self.requests += 1
        try:
            cursor = self.db.execute(query, values)
            return cursor.fetchall() if cursor.description else []
        except (psycopg.Error, OSError) as error:
            raise statement_fault(self.profile['name'], error) from None

    def close(self):
        self.db.close()


# The columns of a collection schema that the identity can read. An unreadable table gives one row without a column.
COLUMNS = """
SELECT c.relname::text AS name, a.attname::text AS field, has_table_privilege(c.oid, 'SELECT') AS readable
FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
WHERE n.nspname=%s AND c.relkind IN ('r','p','v','m','f')"""

COLLECTION = """
SELECT k.collection_id, k.schema_name, k.revision, k.title,
       n.oid IS NOT NULL AS present, coalesce(has_schema_privilege(n.oid, 'USAGE'), false) AS usable
FROM {}.kb_collection k LEFT JOIN pg_catalog.pg_namespace n ON n.nspname=k.schema_name"""


def collection_rows(session, collection=None):
    from psycopg import sql
    query = sql.SQL(COLLECTION).format(sql.Identifier(session.profile['schema']))
    if collection is not None:
        return session.run(query + sql.SQL(' WHERE k.collection_id=%s'), [collection])
    return session.run(query + sql.SQL(' ORDER BY k.collection_id COLLATE "C"'))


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

    def __init__(self, profile, collection):
        self.collection, self.profile = collection, profile['name']
        self.session = session = Session(profile)
        try:
            rows = collection_rows(session, collection)
            if not rows or not rows[0]['usable']:
                # One text for both causes: the reply does not tell that a hidden collection exists.
                if rows and not rows[0]['present']:
                    raise StoreFault('schema', f'the server of profile {self.profile} has no schema for the collection')
                raise StoreFault('permission', f'the server of profile {self.profile} gives this identity no collection with the ID {collection}')
            row = rows[0]
            self.revision, self.title, schema = row['revision'], row['title'], row['schema_name']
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
            if (any(record[name].startswith(OCCURRENCE_PREFIX) for name in ('subject', 'predicate'))
                    or record['object_kind'] == 'entity' and record['object'].startswith(OCCURRENCE_PREFIX)):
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
        found = {}
        for row in self.session.run(
                f'SELECT x.id, x.field, x.text FROM {SEARCH_TABLE} x WHERE x.kind=%s '
                f'AND EXISTS (SELECT 1 FROM {table} r WHERE r.{key}=x.id) AND x.id IN (SELECT y.id FROM {SEARCH_TABLE} y WHERE y.kind=%s '
                'AND EXISTS (SELECT 1 FROM unnest(%s::text[]) AS part(word) WHERE strpos(y.text, part.word)>0))', [kind, kind, parts]):
            found.setdefault(row['id'], {}).setdefault(row['field'], []).append(row['text'] or '')
        return found

    def matching(self, kind, mode, term):
        """The matching IDs of one kind: {rule: {ID: fields with a match}}. A later rule counts only without an earlier one."""
        fields = {*self.projection(kind)[2], 'alias'}
        text = _normalize(term)
        if not text:
            return {'': {}}
        if mode != 'auto':
            text = _normalize(text.strip('" ')) or text
            test = ((lambda field, value: value == text) if mode == 'exact' else
                    (lambda field, value: text in value) if mode == 'substring' else
                    (lambda field, value: re.search(r'(?<!\w)' + re.escape(text) + r'(?!\w)', value) is not None or
                     bool(UNSPACED_SCRIPT.search(text)) and text in value))
            if mode == 'exact':
                fields = {KINDS[kind][2], 'alias'}
            found = {}
            for ident, row in self.texts(kind, [text]).items():
                hits = sorted(field for field, values in row.items() if field in fields and any(test(field, value) for value in values))
                if hits:
                    found[ident] = hits
            return {'': found}
        words = list(dict.fromkeys(TOKEN.findall(text) or text.split()))
        whole = {word for word in words if TOKEN.fullmatch(word) and not UNSPACED_SCRIPT.search(word)}
        everything, some = {}, {}
        for ident, row in self.texts(kind, words).items():
            hits, held = set(), set()
            for field, values in row.items():
                for value in values if field in fields else ():
                    tokens = set(TOKEN.findall(value))
                    known = {word for word in words if (word in tokens if word in whole else word in value)}
                    held |= known
                    hits |= {field} if known else set()
            if held:
                (everything if len(held) == len(words) else some)[ident] = sorted(hits)
        return {'all typed words': everything, 'any typed word': some}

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
            limit = milliseconds(self.session.profile['statement_seconds'])
            left = milliseconds(max(seconds, 0.001))
            self.session.run(f'SET LOCAL statement_timeout={min(limit or left, left)}')
        if mode == 'auto' and len(term.strip()) > 2 and term.strip()[0] == term.strip()[-1] == '"':
            mode = 'phrase'
        chosen, rule = {}, ''
        if term.strip():
            self.searchable()
            found = {kind: self.matching(kind, mode, term) for kind in kinds}
            # The first rule with a record in any kind counts for each kind.
            for rule in next(iter(found.values())):
                chosen = {kind: rows[rule] for kind, rows in found.items() if rows[rule]}
                if chosen:
                    break
        items = []
        for kind in kinds:
            if term.strip() and kind not in chosen:
                continue
            key = self.projection(kind)[1]
            rows = self.read(kind, f'WHERE {key}=ANY(%s)', [list(chosen[kind])]) if term.strip() else self.read(kind)
            for row in rows:
                ident = row[KINDS[kind][2]]
                items.append(dict(kb=alias, kind=kind, id=ident, revision=None, record=self.shaped(kind, row, extensions), _row=row,
                                  match_explanation=dict(mode=mode, matched_fields=chosen.get(kind, {}).get(ident, []), method=(
                                      'PostgreSQL text comparison, BM25 over the found records'), **({'words': rule} if rule else {}))))
        exact = rank(items, term)
        state.update(match_count=len(items), absent_fields=sorted({name for kind in kinds for name in ABSENT_FIELDS[kind]}),
                     outcome='complete_with_results' if items else 'complete_no_match', _repeatable=True)
        if rule and items:
            state['words'] = {rule: len(items)}
        if unsupported:
            state.update(outcome='incomplete', kinds_not_supported=unsupported,
                         reason='the copy postgresql gives no records of the kinds ' + ', '.join(unsupported))
        return ServerRanking(items, exact, self.digest), state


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
