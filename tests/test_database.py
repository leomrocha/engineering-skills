"""The one interface for the databases: kb/database.py with SQLite, with PostgreSQL and with both.

The classes Server and Reads need the PostgreSQL test server of postgres_fixture.py. Each one makes its own database and removes it.
Reads copies the tracked file kb/engineering/engineering.sqlite3 with its real records. Its pages and media records are invented."""
from contextlib import closing, nullcontext
import json
import os
from pathlib import Path
import shutil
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
import discovery  # noqa: E402
import table_rules  # noqa: E402

KB = 'software-engineering'
WHOLE = dict(statement_id='st-new', section_id='sec-pool', statement_kind='requirement', statement_text='A new \0statement.', scope='', limits='',
             status='active', acquisition='test')
WRONG = dict(WHOLE, statement_id='st-wrong', statement_kind='x')
DAMAGED = dict(fact_id='fact-damaged', subject='a:pool', predicate='states', object='12', object_kind='literal', origin='asserted', passage_id='psg-pool',
               annotations='{"unit":"mm","producer_note":"internal\0"')
INCOMPLETE = [dict(statement_id='st-new', statement_text='A new \0statement.', colour='red'), dict(statement_id='st-pool', statement_text='Other text.')]


def server_database(project, clean):
    """Make a database on the test server and the profile desk for it. clean registers its removal."""
    name = 'test_database_' + uuid.uuid4().hex[:8]

    def remove():
        with connect() as db:
            db.execute(f'DROP DATABASE {name} WITH (FORCE)')

    with connect() as db:
        db.execute(f'CREATE DATABASE {name}')
    clean(remove)
    host, _, port = ADDRESS.rpartition(':')
    project.profiles(desk=dict(host=host, port=int(port), database=name, user='postgres', sslmode='disable', password=dict(file=str(Path(SECRET).resolve()))))
    return name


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

    def test_list_replies_name_the_scope_of_postgresql_time_limits(self):
        from mcp_catalog import TOOL_ARGUMENTS

        identifier = {'facts': 'fact_id', 'meanings': 'meaning_id'}
        for tool, field in identifier.items():
            args = dict(kb=KB, term='pool', time_limit=0, limit=1, offset=0)
            file_reply = dict(result=[{field: 'file'}], page=dict(total=1, has_more=False, next_offset=None))
            server_reply = dict(result=[{field: 'server'}], page=dict(total=1, has_more=False, next_offset=None))
            for readers in (('postgresql',), ('sqlite', 'postgresql')):
                with self.subTest(tool=tool, readers=readers):
                    self.choose(readers[0], *readers)
                    with patch('postgres_database.PostgresDatabase') as server:
                        server.return_value.call.return_value = server_reply
                        reply = database.answer(self.project.root, tool, args, lambda *_: file_reply, lambda: None)
                        server.return_value.call.assert_called_once_with(tool, args)
                    states = {row['database']: row for row in reply['databases']}
                    self.assertEqual(states['postgresql'].get('time_limit_scope'),
                                     'The list time limit applies between batches of row details. '
                                     'The PostgreSQL profile setting statement_seconds limits each SQL statement.')
                    self.assertEqual([row[field] for row in reply['result']],
                                     ['file', 'server'] if 'sqlite' in readers else ['server'])
                    if 'sqlite' in readers:
                        self.assertNotIn('time_limit_scope', states['sqlite'])
            with self.subTest(tool=tool):
                self.assertIn('statement_seconds', TOOL_ARGUMENTS[tool]['time_limit'])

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
            case = call('answer_goal', kb=KB, triple=['a', 'b', 'c'])
        self.assertEqual({row['database'] for row in found['matches']}, {'sqlite'})
        self.assertEqual(found['outcome'], 'incomplete')
        self.assertIn('desk', found['databases'][1]['reason'])
        self.assertIn('desk', other['databases'][1]['reason'])
        self.assertIn('SQLite only', case['databases'][1]['reason'])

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
        self.assertIn('section_id has no value', printed)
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
        self.name = server_database(self.project, self.addCleanup)
        self.choose('postgresql', 'sqlite', 'postgresql')
        self.moved, _ = self.command('migrate')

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
            following = lambda reply: dict(offset=reply['page']['next_offset'], **{key: reply['page'][key] for key in ('snapshot',) if reply['page'].get(key)})
            rest = call('statements', kb=KB, limit=4, **following(listed))
            search = dict(term='', sources=[KB], kinds=['statement'], page_size=4)
            second = call('search_kbs', **search, **following(call('search_kbs', **search)))
        self.assertEqual([len({row['id'] for row in second['matches'] if row['database'] == name}) for name in database.DATABASES], [2, 2], second['databases'])
        rows = {name: [{k: v for k, v in row.items() if k != 'database'} for row in listed['result'] if row['database'] == name] for name in database.DATABASES}
        self.assertEqual(rows['sqlite'], rows['postgresql'])
        self.assertEqual((len(listed['result']), listed['page']['total'], len(rest['result']), rest['page']['next_offset']), (8, 12, 4, None))
        self.assertEqual((one['result']['database'], [row['database'] for row in one['further_results']]), ('sqlite', ['postgresql']))
        for reply in found:
            self.assertEqual({row['database'] for row in reply['matches'] if row['id'] == 'st-pool'}, set(database.DATABASES))
        self.assertEqual([row['database'] for row in inventory if row['kb'] == KB], list(database.DATABASES))

    def test_the_recall_reads_postgresql_when_the_project_reads_it_alone(self):
        self.choose('postgresql', 'postgresql')
        self.assertEqual(self.write(dict(WHOLE, statement_text='The breaker opens the circuit.'))[0]['written'], 1)
        search = 'Which statement names the breaker?', '--source', 'knowledge'
        found = self.project.recall(*search)
        self.assertEqual([row['reference']['id'] for row in found['references']], [f'{KB}/statement/st-new'], found)
        source, = (row for row in found['sources'] if row['source'] == 'knowledge')
        self.assertEqual((source['outcome'], [row['database'] for row in source['databases']]), ('complete_with_results', ['postgresql']))
        self.choose('postgresql', 'sqlite', 'postgresql')
        source, = (row for row in self.project.recall(*search)['sources'] if row['source'] == 'knowledge')
        self.assertEqual([(row['database'], row['outcome'] == 'not read') for row in source['databases']], [('sqlite', False), ('postgresql', True)])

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
            self.assertEqual((found('retry', language='en'), found('retry', language='de')), (['st-retry'], []))
            self.assertIn('subject', call('search_kbs', term='retry', subject='pumps'))
            self.assertIn('rule', call('search_kbs', term='retry', kinds=['rule']))
            for term in ('second try', 'Software', 'requirement'):      # an alias, the scope and the kind of the statement
                self.assertIn('st-retry', found(term), term)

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
        rule = dict(rule_id='rule-open', version=1, kind=None, condition='A pool shows a leak.', action='Close the valve.', passage_id=fact['passage_id'], status='active')
        self.assertEqual(self.write([rule], 'kb_inference_rule')[0]['written'], 1)
        shown = [row for entry in self.project.call('find_rules', dict(kb=KB, task='A pool shows a leak.', deterministic=True))['result']['entries'] for row in entry['rules']]
        self.assertIn(('rule-open', 'INCOMPLETE', 'kind'), [(row['rule_id'], row.get('information'), row.get('check_errors', [{}])[0].get('column')) for row in shown])
        self.assertEqual((fact['information'], [row['missing'] for row in fact['incomplete']]), ('INCOMPLETE', ['annotations']))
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

    def test_a_write_renews_the_words_of_each_record_that_reads_the_row(self):
        self.choose('postgresql', 'postgresql')
        found = lambda: [(row['kind'], row['id']) for row in self.project.call('search_kbs', dict(term='breaker', kinds=['statement', 'passage']))['matches']]
        self.assertEqual(found(), [])
        self.assertEqual(self.write(dict(label='breaker', language='en', statement_id='st-pool'), 'term_alias')[0]['written'], 1)
        self.assertEqual(sorted(found()), [('passage', 'psg-pool'), ('statement', 'st-pool')])

    def test_a_write_brings_the_copy_of_an_earlier_program_to_the_present_form(self):
        self.choose('postgresql', 'postgresql')
        with connect(self.name) as db:
            schema = 'kb_' + KB
            for view, in db.execute('SELECT viewname FROM pg_views WHERE schemaname=%s', [schema]).fetchall():
                db.execute(f'DROP VIEW IF EXISTS "{schema}"."{view}" CASCADE')
            db.execute(f"""DROP TABLE "{schema}".search_document; DROP FUNCTION "{schema}".normalized;
                ALTER TABLE "{schema}".source_statement ADD COLUMN search_text text, ALTER COLUMN statement_text TYPE text COLLATE "default" """)
        self.assertIn('an earlier program copied', self.project.call('statements', dict(kb=KB)))
        self.assertEqual(self.write(WHOLE)[0]['written'], 1)
        self.assertEqual(len(self.project.call('search_kbs', dict(term='', kinds=['statement']))['matches']), 7)
        self.assertEqual(len(self.project.call('statements', dict(kb=KB))['result']), 7)


# (key, source, digest, page, title, text, status) of the invented pages, and (key, type, title, language) of the media records
PAGES = [
    ('p1', 'manual', 'a', 1, 'Seals', 'A flexible coupling accommodates the misalignment of two shafts. Check the seal of the shaft each month.', 'ready'),
    ('p2', 'manual', 'a', 2, 'Naïve Größe', 'The ÉLÉVATION of the pump-housing and the café façade: state-of-the-art seals, 12.5 mm wide.', 'ready'),
    ('p3', 'copy', 'a', 1, 'Seals', 'A flexible coupling accommodates the misalignment of two shafts. Check the seal of the shaft each month.', 'ready'),
    ('p5', 'manual', 'a', 4, 'Removed', 'This page holds the coupling of a removed chapter.', 'excluded'),
    ('p7', 'guide', 'b', 2, 'Dichtung', 'Die Dichtung der Welle: 軸の密封 and the seal αβγ of the ﬁrst stage.', 'ready')]
MEDIA = [('m1', 'image', 'Drawing of the shaft seal', 'en'), ('m2', 'video', 'Assembly of the coupling', 'en')]
TIME = '2026-01-01T00:00:00Z'
REAL = 'engineering'


def add_records(path):
    """Add the pages and the media records to a copy of a real file."""
    with closing(sqlite3.connect(path)) as db, db:
        def put(table, **row):
            db.execute(f"INSERT INTO {table}({','.join(row)}) VALUES({','.join('?' * len(row))})", list(row.values()))
        for name in ('discovery', 'media_reference'):
            db.executescript((ROOT / f'kb/{name}.sql').read_text(encoding='utf-8'))
        common = dict(edition_id='e', source_kind='pdf', text_status='native_text_verified', ocr_status='not_needed')
        for source, digest in sorted({row[1:3] for row in PAGES}):
            put('discovery_source', source_id=source, source_sha256=digest * 64, title=source, discovery_status='ready', updated_at=TIME, **common)
        for key, source, digest, number, title, text, status in PAGES:
            put('discovery_record', discovery_id=key, source_id=source, source_sha256=digest * 64, page_number=number, locator=f'page {number}', title=title, source_title=source,
                metadata_text=f'{source} handbook', content=text, ngram_text=discovery._ngram_text(text), language='de' if key == 'p7' else 'en',
                discovery_status=status, created_at=TIME, **common)
        statement, = db.execute('SELECT min(statement_id) FROM src_source_passage').fetchone()
        for key, kind, title, language in MEDIA:
            put('media_reference', media_reference_id=key, provider='invented', record_id=key, revision='', canonical_uri=f'urn:invented:{key}', media_type=kind,
                mime_type='text/plain', title=title, language=language, observed_at=TIME, source_statement_id=statement)
        put('media_segment', segment_id='s1', media_reference_id='m2', segment_type='transcript', start_ms=0, end_ms=10, text='Place the coupling on the shaft.')


@unittest.skipIf(server_reason(), server_reason())
class Reads(unittest.TestCase):
    """Each tool gives the same reply from the file and from PostgreSQL."""
    maxDiff = 2000

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.project = project = Project(folder.name)
        file = project.data / f'kb/{REAL}/{REAL}.sqlite3'
        file.parent.mkdir(parents=True)
        shutil.copy(ROOT / f'kb/{REAL}/{REAL}.sqlite3', file)
        add_records(file)
        server_database(project, cls.addClassCleanup)
        cls.read('postgresql')
        moved = project.run('kb/database.py', 'migrate', '--kb', REAL, *project.places())
        if moved.returncode:
            raise RuntimeError(moved.stderr)
        with closing(sqlite3.connect(file)) as db:
            one = lambda sql: db.execute(sql).fetchone()
            cls.resource = one('SELECT resource_id, revision, kind, scope, goal FROM resource_revision ORDER BY 1 LIMIT 1 OFFSET 40')
            cls.compared = [row[0] for row in db.execute('SELECT DISTINCT resource_id FROM reasoning_comparison ORDER BY 1 LIMIT 5')]
            cls.derived, cls.statement, cls.passage = (one(sql)[0] for sql in (
                "SELECT fact_id FROM kb_fact WHERE origin='derived'", 'SELECT statement_id FROM source_statement', 'SELECT passage_id FROM src_source_passage'))

    @classmethod
    def read(cls, *databases):
        cls.project.settings.write_text(json.dumps(dict(main=databases[0], read=databases, profile='desk')))

    def both(self, calls):
        """The replies of the file and of PostgreSQL, without the values that name a database, a score or the state of the source."""
        def plain(value):
            if isinstance(value, dict):
                return {key: plain(item) for key, item in value.items() if key not in (
                    'database', 'databases', 'recovery', 'snapshot', 'score', 'cache_identity', 'copy', 'subset', 'vectors')}
            return [plain(item) for item in value] if isinstance(value, list) else value
        replies = []
        for name in database.DATABASES:
            self.read(name)
            with self.project.session() as call:
                replies.append([plain(call(tool, **args)) for tool, args in calls])
        for reply in [reply for part in replies for reply in part if isinstance(reply, dict)]:
            reply.pop('revision', None)
        return replies

    def test_each_tool_gives_the_reply_of_the_file(self):
        ident, revision, kind, scope, goal = self.resource
        refused = [('get', dict(id='absent')), ('source', dict(id='absent')), ('media_record', dict(id='absent'))]
        calls = [(tool, dict(args, kb=REAL)) for tool, args in (
            *refused, ('get', dict(id=ident)), ('get', dict(id=ident, rev=revision)), ('source', dict(id=ident)),
            ('discover', dict(kind=kind, limit=5)), ('discover', dict(term='absentword')), ('select', dict(kind=kind, scope=scope, goal=goal)),
            *(('evaluate', dict(id=key, facts={})) for key in self.compared),
            ('media_record', dict(id='m2')), ('discovery_record', dict(source_id='manual', record_id='p2')),
            ('discovery_record', dict(source_id='manual')), ('discovery_record', dict(source_id='absent')),
            ('find_rules', dict(task='A client retries a failed request without a limit.')), ('find_rules', dict(task='version number', as_of='2026-12-01', limit=3)),
            ('meanings', dict(term='bearing')), ('meanings', dict(term='event', as_of='2026-01-01')), ('statements', dict(term='bearing', limit=20)),
            ('passages', dict(term='design', limit=20)), ('facts', dict(term='class', limit=20)), ('fact_record', dict(id=self.derived)),
            ('statement_source', dict(id=self.statement)), ('passage_source', dict(id=self.passage)),
            ('impact', dict(kind='statement', id=self.statement)), ('impact', dict(kind='fact', id=self.derived)), ('impact', dict(kind='resource', id=ident, rev=revision)))]
        file, server = self.both(calls)
        for (tool, args), one, two in zip(calls, file, server):
            with self.subTest(tool=tool, **args):
                self.assertEqual(one, two)
                self.assertEqual(isinstance(two, dict), (tool, {key: item for key, item in args.items() if key != 'kb'}) not in refused, two)
        # The rank of the words differs, and the found records are the same.
        file, server = self.both([('discover', dict(kb=REAL, term='verification preparation')), ('select', dict(kb=REAL, kind=kind, scope='another scope', goal=goal))])
        self.assertEqual(*({row['id'] for row in reply[0]['result']} for reply in (file, server)))
        self.assertEqual(file[1]['search'], server[1]['search'])
        self.assertTrue(server[0]['result'] and server[1]['result'])

    def test_a_search_finds_each_kind(self):
        self.read('postgresql')
        with self.project.session() as call:
            found = lambda term, *kinds, **more: [row['id'] for row in call('search_kbs', term=term, sources=[REAL], kinds=list(kinds), **more)['matches']]
            self.assertEqual(sorted(found('misalignment', 'discovery')), ['p1', 'p3'])
            self.assertEqual([found(term, 'discovery') for term in ('elevation cafe', '密封', 'removed chapter')], [['p2'], ['p7'], []])
            self.assertEqual(found('coupling', 'media'), ['m2'])
            self.assertEqual(found(self.resource[0], 'resource', mode='exact'), [self.resource[0]])
            self.assertIn(self.resource[0], found(self.resource[4], 'resource'))
            page, = call('search_kbs', term='elevation', sources=[REAL], kinds=['discovery'], detail='references')['matches']
            record = call(page['expand']['tool'], **page['expand']['arguments'])['result']['records'][0]
            self.assertEqual((page['expand']['tool'], record['discovery_id']), ('discovery_record', 'p2'))
            listed, = (row for row in call('list_kbs') if row['kb'] == REAL)
        self.assertLessEqual({'discover', 'find_rules', 'media_record', 'discovery_record'}, {*listed['tools']})
        self.assertNotIn('answer_goal', listed['tools'])

    def test_both_databases_answer_a_tool_with_a_list_and_with_one_record(self):
        self.read(*database.DATABASES)
        with self.project.session() as call:
            listed = call('discover', kb=REAL, term='verification preparation')
            one = call('get', kb=REAL, id=self.resource[0])
        self.assertEqual({row['database'] for row in listed['result']}, set(database.DATABASES))
        self.assertEqual(listed['databases'][0]['total'], listed['databases'][1]['total'])
        self.assertEqual((one['result']['database'], one['further_results'][0]['database']), database.DATABASES)

    def test_the_retrieval_of_the_harness_reads_the_server(self):
        from harness import knowledge_retrieval
        from harness.state import Store
        import mcp_catalog
        found = {}
        for name in database.DATABASES:
            self.read(name)
            with patch.dict(os.environ, self.project.environment(), clear=True), patch.object(mcp_catalog, 'launch_paths', return_value=(self.project.catalog, self.project.data)):
                store = Store(self.project.root)
                found[name] = (knowledge_retrieval.find_records(store, [REAL, 'absent'], 'verification preparation', seconds=600),
                               knowledge_retrieval.read_record(store, REAL, 'statement_source', self.statement, seconds=600))
        (_, file), (reply, record) = found.values()
        self.assertTrue(reply['matches'], reply)
        self.assertIn(dict(kb='absent', status='source absent'), reply['unavailable'])
        self.assertEqual((record['status'], record['record']['statement_text']), ('read', file['record']['statement_text']))


if __name__ == '__main__':
    unittest.main()
