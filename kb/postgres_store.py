"""The connection to PostgreSQL. The message board and the command setup use it. Only a call for a server loads this program."""
from contextlib import contextmanager, suppress
import logging
import math
import os
from pathlib import Path
import queue
import re
import socket
import struct
import threading
import time

from collection_store import PROFILE_DEFAULTS, StoreFault, profile_password, profiles_file

SSL_REQUEST = struct.pack('!ii', 8, 80877103)
UNSENDABLE = re.compile('[\0\ud800-\udfff]')
ENVIRONMENT = threading.Lock()
# The system asks an idle line for a sign of life. A lost computer then ends a statement without a time limit too.
SILENT = {}         # {(host, port): the time until which connect tests this address with test_first_seconds}
KEEPALIVE = dict(keepalives=1, keepalives_idle=30, keepalives_interval=10, keepalives_count=3)


def driver():
    try:
        import psycopg
    except ImportError:
        raise StoreFault('driver', 'the PostgreSQL driver psycopg 3 is not installed for this Python; kb/RESOURCES.md names the '
                                   'package') from None
    logging.getLogger('psycopg').setLevel(logging.CRITICAL)       # its messages can hold the host and the user
    return psycopg


def addresses(host, port, seconds):
    """The addresses of a host name. The system sets no time limit for a name server, so a thread asks and this call waits for seconds."""
    found = queue.SimpleQueue()

    def ask():
        try:
            found.put(socket.getaddrinfo(host, port, type=socket.SOCK_STREAM))
        except (OSError, UnicodeError):
            found.put([])

    threading.Thread(target=ask, daemon=True).start()
    try:
        return found.get(timeout=seconds)
    except queue.Empty:
        return []


def probe(profile, seconds=None):
    """Ask the address for TLS as a client does. Return the network address that answered, or None for a socket.

    An address without an answer, or with another answer than S or N, is an outage. seconds: the limit; default connect_seconds."""
    host, port, seconds = profile['host'], profile['port'], seconds or profile['connect_seconds'] or None
    end = None if seconds is None else time.monotonic() + seconds
    silent = StoreFault('outage', f"the server of profile {profile['name']} gives no answer")
    if host.startswith('/'):
        targets = [(socket.AF_UNIX, socket.SOCK_STREAM, 0, f'{host}/.s.PGSQL.{port}')]
    else:
        targets = [(family, kind, number, address) for family, kind, number, _, address in addresses(host, port, seconds)]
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
    profile get its cause in this call without a second wait. For test_most_seconds after an outage, each call of this process
    first tests the address for test_first_seconds only. An address that answers then gets the complete connect_seconds."""
    if 'outage' in profile:
        raise StoreFault('outage', profile['outage'])
    place, started = (profile['host'], profile['port']), time.monotonic()
    known = started < SILENT.get(place, 0)
    try:
        if known:
            probe(profile, min(profile['test_first_seconds'], profile['connect_seconds'] or math.inf))
        line = login(profile)
    except StoreFault as fault:
        if fault.cause == 'outage':
            profile['outage'] = str(fault)
            if not known:
                SILENT[place] = time.monotonic() + profile['test_most_seconds']
        raise
    SILENT.pop(place, None)
    return line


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
        self.temporary, self.owner, self.file_rows = set(), None, None      # the temporary objects, the collection that they belong to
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

    def parts(self, query, size):
        """The rows of a long result in lists of at most size rows. The time limit of a statement holds for each list."""
        cursor = self.db.cursor(name='parts')

        def wait(call, *args):
            try:
                with self.watch() as ended:
                    return call(*args)
            except (driver().Error, OSError):
                if ended.is_set():
                    self.lost = self.silence()
                    raise self.lost from None
                raise

        wait(cursor.execute, query)
        while part := wait(cursor.fetchmany, size):
            yield part
        wait(cursor.close)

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

    def close(self):
        self.line.close()
        self.db.close()


def number(text):
    """A number of the type numeric as int or as float, as SQLite gives a sum or a mean."""
    return int(text) if text.lstrip('-').isdigit() else float(text)
SETTING = 'engineering_skills.generation'
LATE = 'ES001'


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


class WriteSession(Session):
    """One connection for a writer. transaction() is one READ WRITE transaction with the lock of the collection.

    generation: the text that the guard of the record tables compares. A None opens no write to a record table."""

    opening = 'SET default_transaction_read_only=off'

    def __init__(self, profile, collection, schema=None, generation=None):
        self.collection, self.schema, self.generation, self.broken, self.lock_seconds = collection, schema, generation, None, profile['lock_seconds']
        self.ruled = {}         # {table: True when a row rule limits this role}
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
            self.run(f"SET LOCAL statement_timeout={milliseconds(self.lock_seconds)}")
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
