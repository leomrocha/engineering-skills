"""Invented knowledge bases, a disposable project, and the connection to a PostgreSQL test server.

The server tests need ENG_SK_TEST_POSTGRES (HOST:PORT) and ENG_SK_TEST_POSTGRES_PASSWORD_FILE of a disposable server, and
psycopg 3 on the path.

ENG_SK_TEST_SECONDS sets each time limit of these tests: 30 by default for a connection and for a statement, and 40 times this
value for a process or a thread. 0 sets no limit. The counts and the replies decide a test, and its elapsed time decides nothing.
"""
import contextlib
from contextlib import closing
import json
import math
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import threading
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [entry for entry in (str(ROOT / 'kb'),) if entry not in sys.path]
ADDRESS = os.environ.get('ENG_SK_TEST_POSTGRES')
SECRET = os.environ.get('ENG_SK_TEST_POSTGRES_PASSWORD_FILE')
SECONDS = float(os.environ.get('ENG_SK_TEST_SECONDS') or 30)
LIMIT = SECONDS * 40 or None            # for a process or a thread
SILENCE = (SECONDS or 30) / 3           # a test of an address or a line that never answers waits until this limit ends
TABLES = {'source_document': 'document_id issuer title', 'document_edition': 'edition_id document_id revision publication_type url',
          'document_section': 'section_id edition_id locator',
          'source_statement': 'statement_id section_id statement_kind statement_text scope limits status acquisition',
          'term_alias': 'label language statement_id source_section_id',
          'src_source_passage': 'passage_id section_id statement_id ordinal locator summary span_sha256',
          'kb_fact': 'fact_id subject predicate object object_kind datatype language origin passage_id run_id valid_from valid_until annotations'}
SOFTWARE = [('retry', 'A client retries a request with a delay.', 'delay before each retry'),
            ('pool', 'A pool limits the open connections.', '20 connections'), ('B', 'Backup before a release.', 'backup'),
            ('a-1', 'Audit one.', 'audit'), ('a1', 'Audit two.', 'audit'), ('b', 'Build without a network.', 'build')]
ELECTRICAL = [('fuse', 'A fuse protects the motor cable of 4 mm2.', '16 A'), ('coil', 'The coil has a resistance of 5 mΩ.', '5 mΩ'),
              ('line', 'The line has an insulation of 5 MΩ.', '5 MΩ')]

RECALL = '''
import sys
from pathlib import Path
root, catalog, data, *words = sys.argv[1:]
sys.path[:0] = [root, root + '/kb']
import mcp_catalog
mcp_catalog.launch_paths = lambda config, data_root: (Path(catalog), Path(data))
from harness import cli
sys.argv = ['eng_sk', *words]
cli.main(words)
'''


def knowledge_base(path, subject, rows):
    """One ontology file with a statement, a passage and a fact for each row (key, statement, fact object). The file has no
    column check_errors, as the files of the earlier versions."""
    import ontology
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with mock.patch.object(ontology, 'cover_new_tables'):
        db = ontology.open_db(path, 'init')
    with closing(db):
        def put(table, *values):
            names = TABLES[table].split()[:len(values)]
            db.execute(f"INSERT INTO {table}({','.join(names)}) VALUES({','.join('?' * len(values))})", values)
        put('source_document', f'doc-{subject}', 'Invented', f'{subject} handbook')
        put('document_edition', f'ed-{subject}', f'doc-{subject}', 'R1', 'fixture', f'urn:invented:{subject}')
        for number, (key, text, value) in enumerate(rows, 1):
            put('document_section', f'sec-{key}', f'ed-{subject}', f'Section {number}')
            put('source_statement', f'st-{key}', f'sec-{key}', 'requirement', text, subject, '', 'active', 'fixture')
            put('src_source_passage', f'psg-{key}', f'sec-{key}', f'st-{key}', 0, f'Page {number}', text)
            put('kb_fact', f'fact-{key}', f'{subject} {key}', 'states', value, 'literal', None, None, 'asserted', f'psg-{key}')
        put('term_alias', 'second try', 'en', f'st-{rows[0][0]}', f'sec-{rows[0][0]}')
        db.commit()
    return path


class Project:
    """A disposable project, a data checkout and the user folders of one computer. No call reads the settings of this checkout."""

    def __init__(self, folder):
        self.home = Path(folder).resolve()
        self.data, self.root = self.home / 'data', self.home / 'project'
        (self.data / '.git').mkdir(parents=True)
        (self.root / '.engineering-skills').mkdir(parents=True)
        self.catalog = self.root / 'catalog.json'
        self.catalog.write_text(json.dumps({'bench': 'bench.sqlite3'}))
        self.complete = self.data / 'kb/software-engineering/ontology.sqlite3'
        self.sample = self.complete.with_name('mini-ontology.sqlite3')
        self.settings = self.root / '.engineering-skills/storage.json'
        # The classifier is on by default. Its process stays for hours after the last request, one for each disposable project.
        models = self.home / 'config/engineering-skills/local-models.json'
        models.parent.mkdir(parents=True)
        models.write_text(json.dumps(dict(classifier=False, vectors=False)))

    def profiles(self, **profiles):
        file = self.home / 'config/engineering-skills/postgresql.json'
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(dict(version=1, profiles=profiles)))
        return file

    def environment(self, **more):
        keep = {key: value for key, value in os.environ.items() if not key.startswith(('ENG', 'XDG_', 'PG'))}
        return {**keep, 'HOME': str(self.home), 'XDG_CACHE_HOME': str(self.home / 'cache'), 'XDG_CONFIG_HOME': str(self.home / 'config'),
                'XDG_STATE_HOME': str(self.home / 'state'), 'PYTHONDONTWRITEBYTECODE': '1', **more}

    def places(self):
        return ['--config', str(self.catalog), '--data-root', str(self.data)]

    def run(self, script, *args, **environment):
        return subprocess.run([sys.executable, '-B', str(ROOT / script), *args], cwd=self.root, env=self.environment(**environment),
                              text=True, capture_output=True, timeout=LIMIT)

    def recall(self, text, *options, **environment):
        """The reply of eng_sk recall in a fresh process of this project.

        RECALL gives the command the catalogue of this project. Without it the command reads the catalogue of the checkout."""
        if not (self.root / '.git').exists():
            subprocess.run(['git', 'init', '-q', str(self.root)], check=True)
        done = subprocess.run([sys.executable, '-B', '-c', RECALL, str(ROOT), str(self.catalog), str(self.data), 'recall', text, *options],
                              cwd=self.root, env=self.environment(**environment), text=True, capture_output=True, timeout=LIMIT)
        return json.loads(done.stdout)

    def session(self, **environment):
        return Session(self, environment)

    def call(self, name, args=None, **environment):
        """The reply of one tool call in a fresh server process."""
        with self.session(**environment) as session:
            return session(name, **(args or {}))


class Session:
    """One running knowledge server. A refused call returns its text."""

    def __init__(self, project, environment):
        self.process = subprocess.Popen(
            [sys.executable, '-B', str(ROOT / 'kb/resources.py'), 'mcp', *project.places()], cwd=project.root, text=True,
            env=project.environment(**environment), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.number, self.errors = 0, ''
        self.send('initialize', protocolVersion='2025-06-18', capabilities={}, clientInfo=dict(name='test', version='1'))
        self.process.stdin.write(json.dumps(dict(jsonrpc='2.0', method='notifications/initialized')) + '\n')

    def send(self, method, **params):
        self.number += 1
        self.process.stdin.write(json.dumps(dict(jsonrpc='2.0', id=self.number, method=method, params=params)) + '\n')
        self.process.stdin.flush()
        return json.loads(self.process.stdout.readline())

    def __call__(self, name, **arguments):
        result = self.send('tools/call', name=name, arguments=arguments).get('result', {})
        if result.get('isError'):
            return result['content'][0]['text']
        body = result['structuredContent']
        return body['result'] if body.keys() == {'result'} else body

    def __enter__(self):
        return self

    def __exit__(self, *_):
        _, self.errors = self.process.communicate(timeout=LIMIT)


class Relay:
    """A local address that forwards to a server until close(). It gives an outage without a change of the server."""

    def __init__(self, target):
        self.target, self.accepted, self.lines = target, 0, []
        self.listener = socket.create_server(('127.0.0.1', 0))
        self.port = self.listener.getsockname()[1]
        threading.Thread(target=self.serve, args=(self.listener,), daemon=True).start()

    def serve(self, listener):
        while True:
            try:
                line, _ = listener.accept()
            except OSError:
                return
            self.accepted += 1
            other = socket.create_connection(self.target)
            self.lines += [line, other]
            for source, sink in ((line, other), (other, line)):
                threading.Thread(target=self.forward, args=(source, sink), daemon=True).start()

    @staticmethod
    def forward(source, sink):
        try:
            while part := source.recv(65536):
                sink.sendall(part)
        except OSError:
            pass
        for end in (source, sink):
            try:
                end.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def close(self):
        # Wake blocked accept() and recv() calls before close. Otherwise PostgreSQL can
        # keep the previous session and its advisory lock while the client retries.
        for line in (self.listener, *self.lines):
            try:
                line.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass  # The peer or an earlier close already ended this socket.
            line.close()


def waiting_lines(listener):
    """The count of the lines that clients opened to a listener that accepted none of them. The call accepts and closes them."""
    listener.setblocking(False)
    count = 0
    with contextlib.suppress(BlockingIOError):
        while True:
            listener.accept()[0].close()
            count += 1
    return count


class Door(Relay):
    """A relay that shuts and opens again at one port, so the profile stays the same.

    lose(mark, when, times) ends the line of a client message with the mark: when 'before', the server never gets it; when
    'after', the server gets it and its answer is lost. after: a mark that must come first. target can change."""

    def __init__(self, target):
        self.mark, self.when, self.times, self.first = None, 'after', 0, None
        super().__init__(target)

    def lose(self, mark, when='after', times=float('inf'), after=None):
        self.mark, self.when, self.times, self.first = mark, when, times, after

    def forward(self, source, sink):
        client = source.getpeername() != self.target
        try:
            while part := source.recv(65536):
                if client:
                    if self.first and self.first in part:
                        self.first = None
                    elif self.mark and not self.first and self.mark in part and self.times > 0:
                        self.times -= 1
                        if self.when == 'after':
                            source.shutdown(socket.SHUT_RDWR)       # the answer finds no reader
                            sink.sendall(part)
                        return
                sink.sendall(part)
        except OSError:
            pass
        finally:
            for end in (source, sink):
                try:
                    end.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def shut(self):
        self.close()

    def open(self):
        self.lines = []
        self.listener = socket.create_server(('127.0.0.1', self.port))
        threading.Thread(target=self.serve, args=(self.listener,), daemon=True).start()


def connect(database='postgres'):
    """A connection of the owner of the test server. An address without an answer ends after SECONDS."""
    import psycopg
    host, _, port = ADDRESS.rpartition(':')
    return psycopg.connect(host=host, port=int(port), user='postgres', dbname=database, sslmode='disable', autocommit=True,
                           connect_timeout=math.ceil(SECONDS) or 2**31 - 1, password=Path(SECRET).read_text(encoding='utf-8').strip())


def server_reason():
    """The reason why the server tests cannot run, or None. The text holds no password and no message of the driver."""
    if not ADDRESS or not SECRET:
        return 'ENG_SK_TEST_POSTGRES and ENG_SK_TEST_POSTGRES_PASSWORD_FILE name no test server'
    try:
        import psycopg
    except ImportError:
        return 'psycopg 3 is not on the path'
    try:
        Path(SECRET).read_text(encoding='utf-8')
    except UnicodeDecodeError:
        return 'the file of ENG_SK_TEST_POSTGRES_PASSWORD_FILE is no UTF-8 text'
    except OSError:
        return 'ENG_SK_TEST_POSTGRES_PASSWORD_FILE names no readable file'
    host, _, port = ADDRESS.rpartition(':')
    if not host or not port.isdecimal() or not 0 < int(port) < 65536:
        return 'ENG_SK_TEST_POSTGRES names no HOST:PORT'
    try:
        socket.getaddrinfo(host, int(port), type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return 'this computer finds no address for the host of ENG_SK_TEST_POSTGRES'
    try:
        connect().close()
    except (psycopg.Error, OSError) as error:
        from postgres_store import connection_fault
        cause = connection_fault('test', error).cause
        return 'the server of ENG_SK_TEST_POSTGRES ' + {
            'outage': 'gives no answer', 'authentication': 'refuses the login'}.get(cause, f'refuses the connection (cause: {cause})')
    return None

