"""The one interface for the databases: kb/database.py with SQLite, with PostgreSQL and with both.

The class Server needs the PostgreSQL test server of postgres_fixture.py. It makes its own database and removes it."""
from contextlib import closing, nullcontext
import json
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

from postgres_fixture import ADDRESS, ROOT, SECRET, SOFTWARE, Project, connect, knowledge_base, server_reason

sys.path[:0] = [entry for entry in (str(ROOT), str(ROOT / 'kb')) if entry not in sys.path]
import database  # noqa: E402
import table_rules  # noqa: E402

KB = 'software-engineering'
WHOLE = dict(statement_id='st-new', section_id='sec-pool', statement_kind='requirement', statement_text='A new \0statement.', scope='', limits='',
             status='active', acquisition='test')
WRONG = dict(WHOLE, statement_id='st-wrong', statement_kind='x')
DAMAGED = dict(fact_id='fact-damaged', subject='a:pool', predicate='states', object='12', object_kind='literal', origin='asserted', passage_id='psg-pool',
               annotations='{"unit":"mm","producer_note":"internal\0"')
INCOMPLETE = [dict(statement_id='st-new', statement_text='A new \0statement.', colour='red'), dict(statement_id='st-pool', statement_text='Other text.')]


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Project(folder.name)
        knowledge_base(self.project.complete, 'Software', SOFTWARE)

    def choose(self, main, *read):
        self.project.settings.write_text(json.dumps(dict(main=main, read=read, profile='desk')))

    def command(self, *args, code=0):
        done = self.project.run('kb/database.py', *args, '--kb', KB, *self.project.places())
        self.assertEqual(done.returncode, code, done.stderr)
        return json.loads(done.stdout) if code == 0 else done.stderr, done.stderr

    def write(self, rows, table='source_statement'):
        file = self.project.home / 'rows.json'
        file.write_text(json.dumps(rows))
        return self.command('write', str(file), '--table', table)

    def counts(self, path):
        with closing(sqlite3.connect(path)) as db:
            return {name: db.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0] for name, in db.execute(
                "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite!_%' ESCAPE '!'").fetchall()}


class Settings(Case):
    def test_a_project_without_the_file_reads_sqlite_alone(self):
        reply = dict(result=[])
        self.assertIs(database.answer(self.project.root, 'statements', {}, lambda tool, args: reply, None), reply)
        self.assertEqual(reply, dict(result=[]))
        self.assertEqual(database.storage_warning(self.project.root), '')
        code = "import mcp_catalog, database, sys; sys.exit(bool({'psycopg', 'postgres_database'} & sys.modules.keys()))"
        self.assertEqual(subprocess.run([sys.executable, '-B', '-c', code], cwd=ROOT / 'kb').returncode, 0)

    def test_the_warning_names_two_active_databases(self):
        for main, read, expected in (('sqlite', ['sqlite'], ''), ('postgresql', ['postgresql'], ''), ('sqlite', ['sqlite', 'postgresql'], database.WARNING),
                                     ('postgresql', ['sqlite'], database.WARNING)):
            self.choose(main, *read)
            self.assertEqual(database.storage_warning(self.project.root), expected)
        from harness.session_start import recorded_work
        self.assertIn(database.WARNING, recorded_work(self.project.root))
        status = self.project.run('scripts/eng_sk.py', '/eng_sk_status')
        self.assertIn(database.WARNING, status.stdout)

    def test_settings_with_an_error_leave_sqlite_available(self):
        for text in ('{', '[]', '[' * 100000, '{"main": "other"}', '{"main": "postgresql"}', '{"read": []}'):
            self.project.settings.write_text(text)
            self.assertIn('SQLite alone answers', database.storage_warning(self.project.root))
            reply = database.answer(self.project.root, 'statements', {}, lambda tool, args: dict(result=[1]), None)
            self.assertEqual((reply['result'], reply['databases'][1]['outcome']), ([1], 'unavailable'))

    def test_sqlite_answers_without_the_server(self):
        self.choose('sqlite', 'sqlite', 'postgresql')
        with self.project.session() as call:
            found = call('search_kbs', term='retry', sources=[KB])
            other = call('impact', kb=KB, kind='statement', id='st-retry')
        self.assertEqual({row['database'] for row in found['matches']}, {'sqlite'})
        self.assertEqual(found['outcome'], 'incomplete')
        self.assertIn('desk', found['databases'][1]['reason'])
        self.assertIn('SQLite only', other['databases'][1]['reason'])

    def test_a_write_into_sqlite(self):
        self.choose('sqlite', 'sqlite')
        whole = dict(statement_id='st-new', section_id='sec-pool', statement_kind='requirement', statement_text='A new \0statement.', acquisition='test')
        reply, printed = self.write([whole, *INCOMPLETE[1:], dict(whole, statement_id='st-pool'), dict(whole, statement_id='st-3', statement_kind='x')])
        self.assertEqual((reply['database'], reply['written'], reply['kept'], [row['row'] for row in reply['refused']]), ('sqlite', 1, 2, [3]))
        self.assertIn('NUL character', printed)
        self.assertIn('stays outside the file', printed)
        self.assertEqual(self.project.call('statement_source', dict(kb=KB, id='st-new'))['result']['statement_text'], 'A new statement.')

    def test_a_row_that_breaks_a_rule_goes_into_a_file_with_the_column_of_the_reasons(self):
        self.choose('sqlite', 'sqlite')
        with closing(sqlite3.connect(self.project.complete)) as db, db:
            db.execute('BEGIN')
            table_rules.add_error_column(db, table_rules.reason_tables(db))
        reply, printed = self.write([WHOLE, WRONG, dict(statement_id='st-short', statement_text='Short.'), dict(WHOLE, statement_id='st-ref', section_id='absent')])
        self.assertEqual((reply['written'], reply['kept'], [row['row'] for row in reply['refused']]), (3, 0, [3]))
        self.assertIn('statement_kind breaks the rule', printed)
        found = self.project.call('statement_source', dict(kb=KB, id='st-wrong'))['result']
        self.assertEqual([(entry['column'], entry['value']) for entry in found['check_errors']], [('statement_kind', 'x')])
        short = self.project.call('statement_source', dict(kb=KB, id='st-short'))['result']['check_errors']
        self.assertEqual({entry['column'] for entry in short}, {'section_id', 'scope', 'limits', 'status', 'acquisition'})
        self.assertNotIn('check_errors', self.project.call('statement_source', dict(kb=KB, id='st-new'))['result'])
        self.assertEqual(self.write([DAMAGED], 'kb_fact')[0]['written'], 1)
        fact, = [row for row in self.project.call('facts', dict(kb=KB, term='a:pool'))['result']]
        self.assertEqual([(entry['column'], entry.get('value')) for entry in fact['check_errors']], [('annotations', None)])

    def test_a_load_program_names_its_file_when_main_is_postgresql(self):
        records = self.project.home / 'records.json'
        records.write_text(json.dumps({'domains': [{'domain_id': 'test', 'label': 'Test'}]}))
        for main, expected in (('sqlite', False), ('postgresql', True)):
            self.choose(main, main)
            done = self.project.run('kb/ontology.py', '--db', str(self.project.complete), 'load', str(records))
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(f'writes into the SQLite file {self.project.complete}' in done.stderr, expected, done.stderr)


    def test_a_load_writes_its_rows_with_a_damaged_binding_or_settings_file(self):
        records, binding = self.project.home / 'records.json', self.project.settings.with_name('binding.json')
        for number, (bound, stored) in enumerate((('{}', None), ('{', None), ('[]', '{'), (None, '[' * 100000))):
            for file, text in ((binding, bound), (self.project.settings, stored)):
                file.unlink(missing_ok=True)
                if text is not None:
                    file.write_text(text)
            records.write_text(json.dumps({'domains': [{'domain_id': f'test-{number}', 'label': 'Test'}]}))
            done = self.project.run('kb/ontology.py', '--db', str(self.project.complete), 'load', str(records))
            self.assertEqual((done.returncode, json.loads(done.stdout or '{}').get('inserted')), (0, {'kb_domain': 1}), done.stderr)
        binding.write_text('{}')
        self.project.settings.unlink()
        records.write_text('[]')
        self.assertIn('binding.json: the field package_version is absent', self.command('write', str(records), '--table', 'kb_domain')[1])


class Search(unittest.TestCase):
    def test_the_reply_names_the_fields_that_the_search_in_postgresql_does_not_read(self):
        from types import SimpleNamespace
        from postgres_database import PostgresDatabase as Server, TABLES
        session = SimpleNamespace(run=lambda *_: [dict(n=0)])

        def outcomes(**args):
            reply = database.answer(None, 'search_kbs', dict(args, sources=['plant']), None, lambda: None)
            state, = reply['databases']
            return {reply['outcome'], reply['sources'][0]['outcome'], state['outcome']}, state.get('reason')

        with patch.multiple(Server, __init__=lambda self, profile: None, reader=lambda self: nullcontext(session), aliases=lambda *_: ['plant'],
                            enter=lambda *_: dict.fromkeys(TABLES.values())), patch.object(
                database, 'storage_settings', return_value=dict(main='postgresql', read=['postgresql'], profile='desk')):
            for more in ({}, dict(detail='references')):
                found, reason = outcomes(term='second try', **more)
                self.assertEqual(found, {'incomplete'})
                for field in ('alias', 'subject', 'scope', 'limits', 'kind', 'annotations'):
                    self.assertIn(field, reason)
            self.assertNotIn('annotations', outcomes(term='second try', kinds=['statement'])[1])
            for args in (dict(term='st-retry', mode='exact'), dict(term='')):
                self.assertEqual(outcomes(**args), ({'complete'}, None))


class SilentLine:
    """A cursor on a line that sends nothing. It gives no row when nobody ends the line in 5 seconds."""

    def __init__(self, line):
        self.line = line

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def execute(self, query):
        pass

    def fetchmany(self, size):
        import psycopg
        try:
            self.line.recv(1)
        except TimeoutError:
            return []
        raise psycopg.OperationalError('server closed the connection')

    def close(self):
        pass


class Silence(unittest.TestCase):
    def test_an_export_on_a_silent_line_ends_at_the_client_limit_and_leaves_no_file(self):
        import postgres_database
        import postgres_store
        one, other = socket.socketpair()
        self.addCleanup(one.close)
        self.addCleanup(other.close)
        one.settimeout(5)
        session = object.__new__(postgres_store.Session)
        session.profile, session.seconds, session.test, session.lost, session.line = dict(name='desk'), 0.2, None, None, one
        session.db = type('Line', (), dict(cursor=lambda self, name: SilentLine(one)))()
        server = object.__new__(postgres_database.PostgresDatabase)
        with tempfile.TemporaryDirectory() as folder, patch.object(postgres_store, 'probe'), patch.object(
                server, 'reader', lambda: nullcontext(session), create=True), patch.object(
                server, 'enter', lambda *_: dict(seal=postgres_database.Stored('table', 'CREATE TABLE seal(size)')), create=True):
            out = Path(folder) / 'out.sqlite3'
            with self.assertRaisesRegex(postgres_store.StoreFault, 'gave no answer to a statement within 0.2 s'):
                server.export('plant', out)
            self.assertFalse(out.exists())

    def test_a_silent_server_costs_the_complete_wait_one_time(self):
        from types import SimpleNamespace
        import collection_store
        import postgres_store
        silent, limits = postgres_store.StoreFault('outage', 'no answer'), []

        def call(fault):
            """The limits of the address tests of one call, in seconds. Each call reads the profile again."""
            limits.clear()
            profile = dict(collection_store.PROFILE_DEFAULTS, name='desk', host='127.0.0.1', port=5432, user='reader', database='plant')

            def probe(_, seconds=None):
                limits.append(round(seconds))
                if fault:
                    raise fault

            with patch.object(postgres_store, 'probe', probe), patch.object(postgres_store.time, 'sleep'):
                try:
                    return postgres_store.connect(profile), list(limits)
                except postgres_store.StoreFault:
                    return None, list(limits)

        driver = SimpleNamespace(connect=lambda *_, **more: more['connect_timeout'], rows=SimpleNamespace(dict_row=None), Error=OSError)
        with patch.object(postgres_store, 'SILENT', {}, create=True), patch.object(postgres_store, 'driver', return_value=driver):
            line, first = call(silent)
            self.assertEqual((line, set(first)), (None, {10}))
            self.assertEqual([call(silent) for _ in range(2)], [(None, [1])] * 2)
            self.assertEqual(call(None), (10, [1, 10]))         # the server answers again
            self.assertEqual(call(None), (10, [10]))


@unittest.skipIf(server_reason(), server_reason())
class Server(Case):
    def setUp(self):
        super().setUp()
        self.name = 'test_database_' + uuid.uuid4().hex[:8]
        with connect() as db:
            db.execute(f'CREATE DATABASE {self.name}')
        self.addCleanup(self.remove)
        host, _, port = ADDRESS.rpartition(':')
        self.project.profiles(desk=dict(host=host, port=int(port), database=self.name, user='postgres', sslmode='disable', password=dict(file=str(Path(SECRET).resolve()))))
        self.choose('postgresql', 'sqlite', 'postgresql')
        self.moved, _ = self.command('migrate')

    def remove(self):
        with connect() as db:
            db.execute(f'DROP DATABASE {self.name} WITH (FORCE)')

    def test_migrate_and_export_keep_each_row(self):
        counts = self.counts(self.project.complete)
        self.assertEqual({name: row['written'] for name, row in self.moved['tables'].items()}, counts)
        again, _ = self.command('migrate')
        self.assertEqual({name: row['kept'] for name, row in again['tables'].items()}, counts)
        out = self.project.home / 'out.sqlite3'
        self.command('export', '--to', str(out))
        with closing(sqlite3.connect(self.project.complete)) as one, closing(sqlite3.connect(out)) as two:
            for query in ('SELECT type, name, sql FROM sqlite_schema ORDER BY 1, 2', 'PRAGMA user_version', *(f'SELECT * FROM "{name}" ORDER BY 1, 2' for name in counts)):
                self.assertEqual(one.execute(query).fetchall(), two.execute(query).fetchall(), query)
        self.assertIn('writes over no file', self.command('export', '--to', str(out), code=2)[0])

    def test_each_read_gives_the_rows_of_both_databases(self):
        with self.project.session() as call:
            listed = call('statements', kb=KB, limit=4)
            one = call('passage_source', kb=KB, id='psg-pool')
            found = [call('search_kbs', term='open connections', sources=[KB], **more) for more in ({}, dict(detail='references'))]
            inventory = call('list_kbs')
            rest = call('statements', kb=KB, limit=4, offset=listed['page']['next_offset'])
        rows = {name: [{k: v for k, v in row.items() if k != 'database'} for row in listed['result'] if row['database'] == name] for name in database.DATABASES}
        self.assertEqual(rows['sqlite'], rows['postgresql'])
        self.assertEqual((len(listed['result']), listed['page']['total'], len(rest['result']), rest['page']['next_offset']), (8, 12, 4, None))
        self.assertEqual((one['result']['database'], [row['database'] for row in one['further_results']]), ('sqlite', ['postgresql']))
        for reply in found:
            self.assertEqual({row['database'] for row in reply['matches'] if row['id'] == 'st-pool'}, set(database.DATABASES))
        self.assertEqual([row['database'] for row in inventory if row['kb'] == KB], list(database.DATABASES))

    def test_the_search_words_of_postgresql(self):
        self.choose('postgresql', 'postgresql')
        with self.project.session() as call:
            def found(term, **more):
                return [row['id'] for row in call('search_kbs', term=term, kinds=['statement'], **more)['matches']]
            self.assertEqual(found('limits the open'), ['st-pool'])
            self.assertEqual(found('connection zebra'), ['st-pool'])
            self.assertEqual(found('st-a1', mode='exact'), ['st-a1'])
            self.assertEqual(found('open connections', mode='phrase'), ['st-pool'])
            self.assertEqual(found('pen conn', mode='substring'), ['st-pool'])
            self.assertEqual((found("' & | !"), len(found(''))), ([], 6))
            self.assertIn('language', call('search_kbs', term='retry', language='en'))

    def test_a_row_that_breaks_a_rule_keeps_its_reason_on_the_server_and_in_the_file(self):
        reply, printed = self.write([WRONG, WHOLE])
        self.assertEqual((reply['written'], reply['refused']), (2, []))
        self.assertIn('statement_kind breaks the rule', printed)
        self.assertEqual(self.write([DAMAGED], 'kb_fact')[0]['written'], 1)
        self.choose('postgresql', 'postgresql')
        found = self.project.call('statement_source', dict(kb=KB, id='st-wrong'))['result']
        self.assertEqual((found['statement_kind'], [(entry['column'], entry['value']) for entry in found['check_errors']]), ('x', [('statement_kind', 'x')]))
        self.assertNotIn('check_errors', self.project.call('statement_source', dict(kb=KB, id='st-new'))['result'])
        fact, = self.project.call('facts', dict(kb=KB, term='a:pool'))['result']
        self.assertEqual([(entry['column'], entry.get('value'), entry['value_withheld']) for entry in fact['check_errors']], [('annotations', None, True)])
        out = self.project.home / 'out.sqlite3'
        entity = dict(entity_id='one', iri='urn:invented:one', label='One', kind='class')
        self.assertEqual(self.write([entity, dict(entity, entity_id='two')], 'kb_entity')[0]['written'], 2)
        exported, _ = self.command('export', '--to', str(out))
        self.assertEqual([(row['table'], row['key'], row['reason']) for row in exported['refused']],
                         [('kb_entity', dict(entity_id='two'), 'UNIQUE constraint failed: kb_entity.iri')])
        with closing(sqlite3.connect(out)) as db:
            self.assertEqual(db.execute("SELECT statement_id,json_extract(check_errors,'$[0].value') FROM source_statement WHERE check_errors IS NOT NULL").fetchall(), [('st-wrong', 'x')])
            self.assertEqual(db.execute("SELECT annotations,json_extract(check_errors,'$[0].value') FROM kb_fact WHERE fact_id='fact-damaged'").fetchall(),
                             [(None, DAMAGED['annotations'].replace('\0', ''))])
            self.assertEqual([db.execute(f'PRAGMA {check}').fetchall() for check in ('quick_check', 'foreign_key_check')], [[('ok',)], []])
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE source_statement SET status=NULL WHERE statement_id='st-wrong'")
        self.command('migrate')         # the file has no column, and the server keeps its reasons
        self.assertTrue(self.project.call('statement_source', dict(kb=KB, id='st-wrong'))['result'].get('check_errors'))
        # A file with a reason gives it to the equal row on the server, and to no other row.
        with closing(sqlite3.connect(self.project.complete)) as db, db:
            db.execute('BEGIN')
            table_rules.add_error_column(db, table_rules.reason_tables(db))
            db.execute("UPDATE source_statement SET check_errors=? WHERE statement_id IN ('st-pool','st-b')", (table_rules.error_text([('limits', 'r', '', 'open')]),))
            db.execute("UPDATE source_statement SET limits='other' WHERE statement_id='st-b'")
        again, printed = self.command('migrate')
        self.assertIn('it has the reason now', printed)
        self.assertEqual(again['tables']['source_statement']['written'], 0)
        rows = {row['statement_id']: row.get('check_errors') for row in self.project.call('statements', dict(kb=KB))['result']}
        self.assertEqual({key for key, errors in rows.items() if errors}, {'st-wrong', 'st-pool'})

    def test_an_incomplete_record_goes_in_with_a_warning(self):
        reply, printed = self.write(INCOMPLETE)
        self.assertEqual((reply['database'], reply['written'], reply['kept'], reply['refused']), ('postgresql', 1, 1, []))
        for text in ('section_id has no value', 'NUL character', 'no column colour'):
            self.assertIn(text, printed)
        found = self.project.call('statement_source', dict(kb=KB, id='st-new'))
        self.assertEqual((found['result']['statement_text'], found['result']['section_id'], found['result']['database']), ('A new statement.', None, 'postgresql'))
        self.assertEqual([row['id'] for row in self.project.call('search_kbs', dict(term='new statement', kinds=['statement']))['matches']][-1], 'st-new')
        self.assertNotIn('st-new', self.project.call('search_kbs', dict(term='', kinds=['statement'], sources=['bench']))['matches'])


if __name__ == '__main__':
    unittest.main()
