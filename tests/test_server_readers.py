"""Check read-only MCP catalog connections against concurrent SQLite writers."""
from contextlib import ExitStack, closing
import json
import os
from pathlib import Path
import queue
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))

import collection_store
import mcp_catalog
from mcp_catalog import catalog_dispatch, open_catalog, records
from resource_store import dbopen
from resources import query


def make_source(path, journal='delete', rows=2500):
    db = sqlite3.connect(path)
    if journal == 'wal':
        db.execute('PRAGMA journal_mode=WAL')
    db.executescript((ROOT / 'kb/schema.sql').read_text())
    db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('d','Fixture','Reader test')")
    db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) "
               "VALUES('e','d','1','test','urn:reader-test')")
    db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('s','e','1')")
    db.executemany(
        "INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition) "
        "VALUES(?,'s','definition',?,'fixture','','active','fixture')",
        [(f'S-{i:05d}', f'fixture filler row {i:05d}') for i in range(rows)],
    )
    db.commit()
    db.close()


class PauseState:
    def __init__(self, interrupt=False):
        self.entered = threading.Event()
        self.release = threading.Event()
        self.search_done = threading.Event()
        self.followup = threading.Event()
        self.interrupt = interrupt
        self.connection = None
        self.result = None
        self.rows_after_write = None
        self.reader_state = None
        self.error = None


class PausingConnection(sqlite3.Connection):
    pause_state = None

    def set_progress_handler(self, handler, instructions):
        state = self.pause_state
        if handler is None or state is None:
            return super().set_progress_handler(handler, instructions)
        fired = False

        def guarded():
            nonlocal fired
            if not fired:
                fired = True
                state.entered.set()
                if not state.release.wait(10):
                    return 1
                if state.interrupt:
                    state.interrupt = False
                    return 1
            return handler()

        return super().set_progress_handler(guarded, instructions)


class ServerReaderTests(unittest.TestCase):
    def test_dbopen_enforces_query_only_without_changing_journal_mode(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder).resolve() / 'source.sqlite3'
            make_source(path)
            with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as raw:
                before = raw.execute('PRAGMA journal_mode').fetchone()[0]
            with closing(dbopen(path)) as reader:
                cursor = reader.execute('PRAGMA query_only')
                try:
                    self.assertEqual(cursor.fetchone()[0], 1)
                finally:
                    cursor.close()
                self.assertFalse(reader.in_transaction)
                cursor = reader.execute('PRAGMA journal_mode')
                try:
                    self.assertEqual(cursor.fetchone()[0], before)
                finally:
                    cursor.close()
                with self.assertRaisesRegex(sqlite3.OperationalError, 'readonly'):
                    reader.execute("UPDATE source_statement SET statement_text='changed' WHERE statement_id='S-00000'")

    def test_catalog_stdio_writer_commits_while_server_is_idle_and_after_tool_error(self):
        for journal in ('delete', 'wal'):
            with self.subTest(journal=journal), tempfile.TemporaryDirectory() as folder:
                root = Path(folder).resolve()
                path = root / 'source.sqlite3'
                make_source(path, journal=journal, rows=2)
                config = root / 'catalog.json'
                config.write_text(json.dumps({'fixture': path.name}))
                command = [sys.executable, '-B', str(ROOT / 'kb/resources.py'), 'mcp', '--config', str(config)]
                server = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          stderr=subprocess.PIPE, text=True)

                def send(message):
                    server.stdin.write(json.dumps({'jsonrpc': '2.0', **message}) + '\n')
                    server.stdin.flush()
                    if 'id' in message:
                        reply = json.loads(server.stdout.readline())
                        self.assertEqual(reply.get('id'), message['id'])
                        return reply

                try:
                    send(dict(id=1, method='initialize', params={'protocolVersion': '2025-06-18'}))
                    send(dict(method='notifications/initialized'))
                    bad = send(dict(id=2, method='tools/call', params={'name': 'not-a-tool', 'arguments': {}}))
                    self.assertIn('error', bad)
                    with closing(sqlite3.connect(path, timeout=1)) as writer:
                        writer.execute("UPDATE source_statement SET statement_text='idle writer marker' "
                                       "WHERE statement_id='S-00000'")
                        writer.commit()
                    found = send(dict(id=3, method='tools/call', params={
                        'name': 'statements', 'arguments': {'kb': 'fixture', 'term': 'idle writer marker'}}))
                    rows = found['result']['structuredContent']['result']['result']
                    self.assertEqual([row['statement_id'] for row in rows], ['S-00000'])
                finally:
                    server.stdin.close()
                    status = server.wait(timeout=15)
                    error_text = server.stderr.read()
                    server.stdout.close()
                    server.stderr.close()
                    self.assertEqual(status, 0, error_text)

    def _active_search_and_writer(self, journal, interrupt):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        path = root / 'source.sqlite3'
        make_source(path, journal=journal)
        config = root / 'catalog.json'
        config.write_text(json.dumps({'fixture': path.name}))
        cache = root / 'cache'
        state = PauseState(interrupt)
        connections = []
        outcome = queue.Queue()

        def reader_open(filename, mode='ro'):
            db = sqlite3.connect(Path(filename).resolve().as_uri() + '?mode=' + mode, uri=True,
                                 timeout=1, factory=PausingConnection)
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA foreign_keys=ON')
            if mode == 'ro':
                db.execute('PRAGMA query_only=ON')
            connections.append(db)
            return db

        def serve_search():
            try:
                PausingConnection.pause_state = state
                with patch.object(collection_store, 'dbopen', reader_open), \
                     patch.dict(os.environ, XDG_CACHE_HOME=str(cache)), ExitStack() as stack:
                    catalog, databases = open_catalog(config, stack)
                    db = databases['fixture']
                    state.connection = db
                    self.assertFalse(db.in_transaction)
                    dispatch = catalog_dispatch(catalog, query)
                    state.result = dispatch(databases, 'search_kbs', {
                        'sources': ['fixture'], 'term': 'nohitcustomtoken', 'page_size': 5,
                    })
                    state.search_done.set()
                    if not state.followup.wait(10):
                        raise TimeoutError('follow-up read was not released')
                    if journal == 'wal' and not interrupt:
                        state.retry = dispatch(databases, 'search_kbs', {
                            'sources': ['fixture'], 'term': 'nohitcustomtoken', 'page_size': 5, 'offset': 0,
                        })
                    state.rows_after_write = records(db, 'statements', {'term': 'writer committed marker'})
                    state.reader_state = (
                        db.execute('PRAGMA query_only').fetchone()[0],
                        db.execute('PRAGMA journal_mode').fetchone()[0],
                        db.in_transaction,
                    )
            except BaseException as exc:
                outcome.put(exc)
            finally:
                PausingConnection.pause_state = None
                outcome.put('done')

        thread = threading.Thread(target=serve_search, name='catalog-reader')
        thread.start()
        try:
            self.assertTrue(state.entered.wait(10), 'search did not enter a source SELECT')
            with closing(sqlite3.connect(path, timeout=.05)) as writer:
                writer.execute('BEGIN IMMEDIATE')
                writer.execute("UPDATE source_statement SET statement_text='writer committed marker' "
                               "WHERE statement_id='S-00000'")
                started = time.monotonic()
                commit_error = None
                try:
                    writer.commit()
                except sqlite3.OperationalError as exc:
                    commit_error = exc
                commit_s = time.monotonic() - started

                if journal == 'wal':
                    self.assertIsNone(commit_error, str(commit_error))
                    self.assertLess(commit_s, .2)
                else:
                    self.assertIsNotNone(commit_error, 'rollback journal committed during an active reader lock')
                    self.assertIn('locked', str(commit_error).casefold())
                    self.assertGreaterEqual(commit_s, .03)

                state.release.set()
                self.assertTrue(state.search_done.wait(10), 'search did not finish after releasing the reader lock')
                if commit_error is not None:
                    writer.commit()
                state.followup.set()
                thread.join(10)
                self.assertFalse(thread.is_alive())
                entries = [outcome.get(timeout=1) for _ in range(outcome.qsize())]
                errors = [item for item in entries if isinstance(item, BaseException)]
                self.assertEqual(errors, [])
                self.assertEqual([row['statement_id'] for row in state.rows_after_write], ['S-00000'])
                self.assertEqual(state.reader_state, (1, journal, False))
                if interrupt:
                    self.assertEqual(state.result['sources'][0]['outcome'], 'incomplete')
                    self.assertTrue(state.result['sources'][0].get('reason') or state.result['sources'][0].get('index'))
                elif journal == 'wal':
                    self.assertEqual(state.result['sources'][0]['outcome'], 'incomplete')
                    self.assertEqual(state.result['sources'][0]['reason'],
                                     'source or cache changed during search, restart at offset 0')
                    self.assertIsNone(state.result['page']['snapshot'])
                    self.assertEqual(state.retry['sources'][0]['outcome'], 'complete_no_match')
                    self.assertTrue(state.retry['page']['snapshot'])
                else:
                    self.assertEqual(state.result['sources'][0]['outcome'], 'complete_no_match')
                return commit_s
        finally:
            state.release.set()
            state.followup.set()
            thread.join(10)

    def test_writer_commit_during_active_search_in_rollback_and_wal(self):
        rollback_s = self._active_search_and_writer('delete', interrupt=False)
        wal_s = self._active_search_and_writer('wal', interrupt=False)
        self.assertGreater(rollback_s, wal_s)

    def test_writer_commit_after_search_error_in_rollback_and_wal(self):
        rollback_s = self._active_search_and_writer('delete', interrupt=True)
        wal_s = self._active_search_and_writer('wal', interrupt=True)
        self.assertGreater(rollback_s, wal_s)


if __name__ == '__main__':
    unittest.main()
