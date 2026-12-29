"""The storage choice of a project without a server: files, samples, offline copies, settings and refusals.

A test with the word simulated replaces the driver with a small module and the server with a local address. It does not show
the behavior of PostgreSQL. tests/test_postgres_routing.py holds the tests with a server.
"""
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from postgres_fixture import ELECTRICAL, LIMIT, ROOT, SECONDS, SOFTWARE, Project, knowledge_base, offline_receipt, waiting_lines  # noqa: E402
import collection_store  # noqa: E402
import mcp_catalog  # noqa: E402
import writing_profile  # noqa: E402

DRIVER = '''
import types
class Error(Exception): sqlstate = None
class OperationalError(Error): pass
rows = types.SimpleNamespace(dict_row=None)
def connect(*_, **given): raise OperationalError({text!r})
'''
SE = 'software-engineering'
PLACES = ('list_kbs', 'compact', 'search', 'compact search')


class Answering:
    """An address that answers the TLS question like a server. accepted counts the connections."""

    def __init__(self, answer=b'N'):
        self.listener, self.accepted = socket.create_server(('127.0.0.1', 0)), 0
        self.port, self.answer = self.listener.getsockname()[1], answer
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                line, _ = self.listener.accept()
            except OSError:
                return
            self.accepted += 1
            with line:
                if self.answer:
                    line.recv(8)
                    line.sendall(self.answer)

    def close(self):
        self.listener.close()


def closed_port():
    with socket.create_server(('127.0.0.1', 0)) as line:
        return line.getsockname()[1]


class StorageCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Project(folder.name)
        knowledge_base(self.project.root / 'bench.sqlite3', 'electrical', ELECTRICAL)
        self.driver = {}

    def complete(self):
        return knowledge_base(self.project.complete, 'software', SOFTWARE)

    def sample(self):
        return knowledge_base(self.project.sample, 'software', SOFTWARE[:1])

    def profile(self, port, **changes):
        self.project.profiles(team={**dict(host='127.0.0.1', port=port, database='private-database', user='private-user', sslmode='disable',
                                           connect_seconds=SECONDS, test_first_seconds=0), **changes})

    def simulated_driver(self, text):
        folder = self.project.home / 'driver'
        folder.mkdir(exist_ok=True)
        (folder / 'psycopg.py').write_text(DRIVER.format(text=text))
        self.driver = dict(PYTHONPATH=str(folder))

    def answering(self, answer=b'N'):
        server = Answering(answer)
        self.addCleanup(server.close)
        return server

    def route(self, route='postgresql', **more):
        self.project.storage(collections={SE: dict(route=route, profile='team', **more)})

    def copies(self, alias=SE, **environment):
        """The key copy of one alias at each place of the knowledge server and of the statistics."""
        with self.project.session(**self.driver, **environment) as call:
            found = {'list_kbs': next(row for row in call('list_kbs') if row['kb'] == alias)['copy'],
                     'compact': call('list_kbs', detail='references', aliases=[alias])['aliases'][0]['copy'],
                     'search': call('search_kbs', term='client', sources=[alias], page_size=5)['sources'][0]['copy'],
                     'compact search': call('search_kbs', term='client', sources=[alias], detail='references')['sources'][0]['copy']}
        self.errors = call.errors
        found['kb-stats'] = next(row for row in self.project.statistics(**self.driver, **environment)['collections'] if row['alias'] == alias)['copy']
        return found


class Files(StorageCase):
    def test_a_project_without_a_setting_loads_no_driver_and_opens_no_connection(self):
        self.complete()
        server = self.answering()
        self.profile(server.port)
        trap = self.project.home / 'trap'
        trap.mkdir()
        (trap / 'psycopg.py').write_text('raise SystemExit("the driver module loaded")')
        with self.project.session(PYTHONPATH=str(trap)) as call:
            rows = call('list_kbs')
            found = call('search_kbs', term='client', page_size=5)
            exact = call('statement_source', kb=SE, id='st-retry')
        self.assertFalse([row for row in rows if 'copy' in row or 'passed_over' in row])
        self.assertNotIn('copy', exact)
        self.assertEqual(found['matches'][0]['kb'], SE)
        self.assertNotIn('postgres', json.dumps([rows, found, exact]).casefold())
        self.assertEqual((server.accepted, call.errors), (0, ''))
        self.assertFalse([row for row in self.project.statistics(PYTHONPATH=str(trap))['collections'] if 'copy' in row])

    def test_the_complete_file_answers_and_the_sample_stands_in_passed_over(self):
        self.complete()
        self.sample()
        self.project.storage()
        rows = self.project.call('list_kbs')
        row = next(row for row in rows if row['kb'] == SE)
        self.assertEqual((row['copy']['name'], row['copy']['cause'], len(row['copy']['revision'])), ('complete_file', None, 64))
        self.assertEqual([(item['name'], item['cause']) for item in row['passed_over']], [('sample_file', 'sample')])
        exact = self.project.call('passage_source', dict(kb=SE, id='psg-pool'))
        self.assertEqual(exact['copy']['revision'], exact['revision'])

    def test_the_sample_file_is_named_at_each_place(self):
        self.sample()
        self.project.storage()
        for place, copy in self.copies().items():
            with self.subTest(place=place):
                self.assertEqual((copy['name'], copy['cause']), ('sample_file', 'absent'))
                self.assertIn('does not show', copy['reason'])
        for name, args in (('statements', dict(term='absent')), ('statement_source', dict(id='st-retry')), ('fact_record', dict(id='fact-retry')),
                           ('meanings', dict(term='x')), ('impact', dict(kind='fact', id='fact-retry')),
                           ('impact', dict(kind='fact', id='fact-retry', detail='references'))):
            self.assertEqual(self.project.call(name, dict(kb=SE, **args))['copy']['name'], 'sample_file', name)
        self.assertEqual(self.project.call('search_autocomplete', dict(term='re', sources=[SE]))['sources'][0]['copy']['name'], 'sample_file')

    def test_an_absent_file_and_a_damaged_file_have_different_causes(self):
        self.project.storage()
        self.assertEqual({copy['cause'] for copy in self.copies().values()}, {'absent'})
        self.project.complete.parent.mkdir(parents=True)
        self.project.complete.write_text('no database')
        self.sample()       # a damaged complete file stays selected
        for place, copy in self.copies().items():
            self.assertEqual((copy['name'], copy['cause']), (None, 'schema'), place)

    def test_the_writing_brief_reads_the_storage_choice(self):
        knowledge_base(self.project.data / 'kb/controlled-language/ontology.sqlite3', 'language', SOFTWARE[:1])

        def lookup():
            with patch.object(writing_profile, 'launch_paths', return_value=(self.project.catalog, self.project.data)), \
                    patch.dict(os.environ, XDG_CONFIG_HOME=str(self.project.home / 'config'), XDG_CACHE_HOME=str(self.project.home / 'cache')):
                try:
                    return writing_profile.lookup_evidence('client', self.project.root)
                except (OSError, ValueError, KeyError) as fault:
                    return writing_profile.lookup_diagnostic(fault)
        file = lookup()
        self.assertNotIn('storage', str(file))
        self.project.storage()
        self.assertEqual(lookup(), file)
        self.project.storage(collections={'controlled-language': dict(route='postgresql', profile='absent')})
        code, reason = lookup()
        self.assertEqual(code, 'lookup_failed')
        self.assertIn('holds no profile absent', reason)

    def test_a_found_sample_has_a_mark(self):
        knowledge_base(self.project.root / 'kb/mini-shop.sqlite3', 'mechanical', SOFTWARE[:1])
        self.project.storage()
        row = next(row for row in self.project.call('list_kbs') if row['kb'].startswith('project.'))
        self.assertEqual((row['copy']['name'], row['copy']['cause']), ('sample_file', None))

    def test_a_setting_that_changes_in_one_session_has_effect_at_the_next_call(self):
        self.complete()
        with self.project.session() as call:
            self.assertNotIn('copy', call('statement_source', kb=SE, id='st-pool'))
            page = call('search_kbs', term='a', page_size=1, sources=[SE])['page']
            self.project.storage()
            self.assertEqual(call('statement_source', kb=SE, id='st-pool')['copy']['name'], 'complete_file')
            refused = call('search_kbs', term='a', page_size=1, sources=[SE], offset=1, snapshot=page['snapshot'])
            self.assertIn('snapshot mismatch', refused)
            self.project.storage(collections={SE: dict(route='postgresql', profile='absent')})
            self.assertIn('holds no profile absent', call('statement_source', kb=SE, id='st-pool'))
            self.project.settings.unlink()
            self.assertNotIn('copy', call('statement_source', kb=SE, id='st-pool'))


class Settings(StorageCase):
    def test_a_fault_of_the_file_refuses_each_collection_and_names_the_file(self):
        self.complete()
        for text in ('{', '[]', '{"version": 2}', '{"version": true}', '{"version": 1, "colections": {}}', '{"version": 1, "all_from": "team"}'):
            self.project.settings.write_text(text)
            for name, args in (('list_kbs', {}), ('search_kbs', dict(term='client')), ('statement_source', dict(kb=SE, id='st-pool'))):
                with self.subTest(text=text, name=name):
                    self.assertIn('storage.json', self.project.call(name, args))
        self.project.settings.unlink()
        self.project.settings.symlink_to(self.project.catalog)
        self.assertIn('not a link', self.project.call('list_kbs'))

    def test_a_fault_of_one_entry_refuses_this_alias_only(self):
        self.complete()
        faults = (dict(route='mysql'), dict(route='postgresql'), dict(route='sqlite', offline_copy='x'), dict(route='postgresql', profile='team', port=1),
                  'postgresql', dict(route='postgresql', profile='team', offline_copy='x'))
        for entry in faults:
            with self.subTest(entry=entry):
                self.project.storage(collections={SE: entry})
                with self.project.session() as call:
                    self.assertIn('storage.json, collections', call('statement_source', kb=SE, id='st-pool'))
                    found = call('search_kbs', term='fuse', page_size=5)
                self.assertEqual((found['outcome'], {row['kb'] for row in found['matches']}), ('incomplete', {'bench'}))
                state = next(row for row in found['sources'] if row['kb'] == SE)
                self.assertEqual((state['outcome'], state['copy']['name'], state['copy']['cause']), ('unavailable', None, 'profile'))

    def test_default_covers_the_catalogue_and_an_entry_stands_above_it(self):
        self.complete()
        knowledge_base(self.project.root / 'kb/shop.sqlite3', 'mechanical', SOFTWARE[:1])
        self.profile(closed_port())
        self.project.storage(default=dict(route='postgresql', profile='team'), collections={'bench': dict(route='sqlite')})
        rows = {row['kb']: row for row in self.project.command('show')['collections']}
        self.assertEqual((rows[SE]['route'], rows[SE]['source'], rows[SE]['copy']['name']), ('postgresql', 'default', 'postgresql'))
        self.assertEqual((rows['bench']['route'], rows['bench']['source']), ('sqlite', 'collections'))
        shop = next(row for alias, row in rows.items() if alias.startswith('project.'))
        self.assertEqual((shop['route'], shop['source'], shop['copy']['name']), ('sqlite', 'no setting', 'complete_file'))

    def test_two_aliases_of_one_server_collection_refuse_the_second_alias(self):
        found = collection_store.routes(dict(collections={
            'one': dict(route='postgresql', profile='team', collection='units'), 'two': dict(route='postgresql', profile='team', collection='units'),
            'three': dict(route='postgresql', profile='other', collection='units')}), ['one'])
        self.assertEqual([alias for alias, route in found.items() if route.fault], ['two'])

    def test_an_alias_that_differs_in_case_is_no_new_collection(self):
        found = collection_store.routes(dict(collections={'BENCH': dict(route='postgresql', profile='team')}), ['bench'])
        self.assertIn('only in case', str(found['BENCH'].fault))
        self.assertTrue(found['bench'].local)

    def test_a_profile_fault_names_the_field_and_no_value(self):
        faults = (('password', 'secret-word'), ('host', ''), ('port', '5432'), ('sslmode', 'off'), ('connect_seconds', -1), ('lock_seconds', -1), ('rest_seconds', -1), ('repeat_seconds', '1'), ('password', dict(text='secret-word')))
        for field, value in faults:
            text = collection_store.profile_fault('team', {**dict(host='127.0.0.1', database='d', user='u'), field: value})
            self.assertIn(field, text)
            self.assertNotIn('secret-word', text)
        for mode in ('disable', 'allow', 'prefer'):
            self.assertIn('sslmode', collection_store.profile_fault('team', dict(host='db.example', database='d', user='u', sslmode=mode)))
        self.assertIsNone(collection_store.profile_fault('team', dict(host='db.example', database='d', user='u')))
        self.assertIsNone(collection_store.profile_fault('team', dict(host='/tmp', database='d', user='u', sslmode='disable')))

    def test_the_wait_for_the_lock_of_a_file(self):
        most = (2**31 - 1) // 1000
        self.assertEqual([collection_store.lock_wait(value) for value in (None, 7, 0, 2**31 - 1)], [1200, 7, most, most])
        path = self.project.home / 'locked.sqlite3'
        for value in (0.001, 0):
            with closing(sqlite3.connect(path, timeout=collection_store.lock_wait(value))) as db:
                self.assertEqual(db.execute('PRAGMA busy_timeout').fetchone(), (most * 1000 if not value else 1,))

    def test_the_profile_sets_the_count_of_tests_of_an_address_without_an_answer(self):
        self.simulated_driver('no text')
        for repeat, tests in ((0, 1), (0.004, 3)):
            with self.subTest(repeat_seconds=repeat):
                address = self.answering(b'')       # it ends each line without an answer
                self.profile(address.port, repeat_seconds=repeat)
                self.route()
                self.assertIn('gives no answer', self.project.call('statement_source', dict(kb=SE, id='x'), **self.driver))
                self.assertEqual(address.accepted, tests)

    def test_a_password_file_that_others_can_read_is_refused(self):
        secret = self.project.home / 'secret'
        secret.write_text('secret-word\n')
        secret.chmod(0o644)
        self.simulated_driver('no text')
        self.profile(self.answering().port, password=dict(file=str(secret)))
        self.route()
        copy = self.copies()['search']
        self.assertEqual((copy['name'], copy['cause']), (None, 'profile'))
        self.assertIn('mode to 600', copy['reason'])

    def test_the_document_names_each_tool(self):
        text = (ROOT / 'docs/storage-parity.md').read_text(encoding='utf-8')
        self.assertEqual([name for name in mcp_catalog.CATALOG_TOOLS if f'`{name}`' not in text], [])


class OfflineCopy(StorageCase):
    def setUp(self):
        super().setUp()
        self.simulated_driver('not used')
        self.profile(closed_port())
        self.file = knowledge_base(self.project.root / 'kb/copy.sqlite3', 'software', SOFTWARE)

    def test_an_outage_gives_the_offline_copy_with_its_receipt(self):
        self.complete()
        offline_receipt(self.file, SE)
        self.route('postgresql-or-offline-copy', offline_copy='kb/copy.sqlite3')
        for place, copy in self.copies().items():
            with self.subTest(place=place):
                self.assertEqual((copy['name'], copy['revision'], copy['cause'], copy['refreshed_at']),
                                 ('offline_copy', 'copy-7', 'outage', '2026-01-02T03:04:05+00:00'))
        found = self.project.call('search_kbs', dict(term='client', kind='statement', page_size=5), **self.driver)
        self.assertEqual([(row['kb'], row['id']) for row in found['matches']], [(SE, 'st-retry')])      # no second alias opens the copy
        self.assertEqual(self.project.call('meanings', dict(kb=SE, term='x'), **self.driver)['result'], [])

    def test_the_route_postgresql_uses_no_file_during_an_outage(self):
        self.complete()
        self.sample()
        self.route()
        for place, copy in self.copies().items():
            self.assertEqual((copy['name'], copy['cause']), (None, 'outage'), place)
        row = next(row for row in self.project.call('list_kbs', **self.driver) if row['kb'] == SE)
        self.assertEqual([(item['name'], item['cause']) for item in row['passed_over']], [('complete_file', 'route'), ('sample_file', 'route')])

    def test_a_silent_address_costs_one_wait_for_each_profile(self):
        """simulated: a local address accepts each connection and never answers."""
        hole = socket.create_server(('127.0.0.1', 0))
        self.addCleanup(hole.close)
        self.profile(hole.getsockname()[1], connect_seconds=1)
        self.project.storage(collections={f'team-{number}': dict(route='postgresql', profile='team') for number in range(6)})
        with self.project.session(**self.driver) as call:
            for name, args in (('list_kbs', {}), ('search_kbs', dict(term='client', page_size=5))):
                reply = call(name, **args)
                rows = reply if name == 'list_kbs' else reply['sources']
                self.assertEqual([row['copy']['cause'] for row in rows if row['kb'].startswith('team-')], ['outage'] * 6)
        self.assertEqual(waiting_lines(hole), 2)      # one wait for the six collections of each call

    def test_a_recall_names_the_copy_of_each_collection(self):
        offline_receipt(self.file, SE)
        text = 'a client retries a request with a delay'
        knowledge = lambda: next(row for row in self.project.recall(text, '--source', 'knowledge', **self.driver)['sources'] if row['source'] == 'knowledge')
        self.sample()
        self.assertNotIn('copies', knowledge())
        self.project.storage()
        self.assertEqual({row['kb']: row['name'] for row in knowledge()['copies'] if row['name']}[SE], 'sample_file')
        self.route('postgresql-or-offline-copy', offline_copy='kb/copy.sqlite3')
        copy = next(row for row in knowledge()['copies'] if row['kb'] == SE)
        self.assertEqual((copy['name'], copy['revision'], copy['cause']), ('offline_copy', 'copy-7', 'outage'))
        self.assertIn('no answer', copy['reason'])
        self.route()
        copy = next(row for row in knowledge()['copies'] if row['kb'] == SE)
        self.assertEqual((copy['name'], copy['cause']), (None, 'outage'))

    def test_a_sample_is_never_an_offline_copy(self):
        sample = self.sample()
        renamed = self.project.root / 'renamed.sqlite3'
        shutil.copyfile(sample, renamed)
        linked = self.project.root / 'linked.sqlite3'
        os.link(sample, linked)
        found = knowledge_base(self.project.root / 'mini-other.sqlite3', 'software', SOFTWARE)
        for path in (sample, renamed, linked, found):
            with self.subTest(path=path.name):
                offline_receipt(path, SE)
                self.route('postgresql-or-offline-copy', offline_copy=str(path))
                row = next(row for row in self.project.call('list_kbs', **self.driver) if row['kb'] == SE)
                self.assertEqual((row['copy']['name'], row['copy']['cause'], row['passed_over'][0]['cause']), (None, 'outage', 'sample'))

    def test_a_receipt_that_does_not_fit_refuses_the_copy(self):
        self.route('postgresql-or-offline-copy', offline_copy='kb/copy.sqlite3')
        def cause():
            row = next(row for row in self.project.call('list_kbs', **self.driver) if row['kb'] == SE)
            self.assertEqual((row['copy']['name'], row['copy']['cause'], row['tools']), (None, 'outage', []))
            return row['passed_over'][0]['cause']
        self.assertEqual(cause(), 'receipt')        # no receipt
        for change in (dict(collection='bench'), dict(coverage='partial'), dict(bytes=1), dict(version=2), dict(refreshed_at='yesterday'), dict(revision='')):
            with self.subTest(change=change):
                offline_receipt(self.file, SE, **change)
                self.assertEqual(cause(), 'receipt')
        self.file.write_bytes(b'x' * self.file.stat().st_size)
        offline_receipt(self.file, SE)
        self.assertEqual(cause(), 'receipt')        # a damaged file with a valid receipt
        self.file.unlink()
        self.assertEqual(cause(), 'absent')

    def test_no_other_cause_permits_the_offline_copy(self):
        """simulated: the module of the driver gives the texts of a server."""
        offline_receipt(self.file, SE)
        self.route('postgresql-or-offline-copy', offline_copy='kb/copy.sqlite3')
        self.profile(self.answering().port)
        texts = {'authentication': 'connection to server at "h" failed: FATAL:  password authentication failed for user "shutting down"',
                 'permission': 'FATAL:  database "starting up" does not exist', 'certificate': 'SSL error: certificate verify failed',
                 'server': 'FATAL:  eine andere Meldung'}
        for cause, text in texts.items():
            with self.subTest(cause=cause):
                self.simulated_driver(text)
                copy = self.copies()['search']
                self.assertEqual((copy['name'], copy['cause']), (None, cause))
        shutil.rmtree(self.project.home / 'state')      # a refused identity stays known, and no copy answers it during a later outage
        self.simulated_driver('FATAL:  the database system is starting up')
        self.assertEqual(self.copies()['search']['name'], 'offline_copy')

    def test_an_absent_driver_is_no_outage(self):
        offline_receipt(self.file, SE)
        self.route('postgresql-or-offline-copy', offline_copy='kb/copy.sqlite3')
        folder = self.project.home / 'absent'
        folder.mkdir()
        (folder / 'psycopg.py').write_text('raise ImportError("no driver")')
        self.driver = dict(PYTHONPATH=str(folder))
        copy = self.copies()['list_kbs']
        self.assertEqual((copy['name'], copy['cause']), (None, 'driver'))

    def test_an_address_without_the_protocol_is_an_outage(self):
        for answer in (b'', b'H'):
            self.profile(self.answering(answer).port)
            self.route()
            self.assertEqual(self.copies()['search']['cause'], 'outage')

    def test_no_reply_and_no_error_text_holds_the_address_or_the_user(self):
        """simulated: the text of the driver holds each private value."""
        secret = 'private-word'
        self.simulated_driver('connection to server at "private-host", user "private-user", database "private-database" failed: ' + secret)
        self.profile(self.answering().port, password=dict(env='TEAM_WORD'))
        self.route()
        with self.project.session(**self.driver, TEAM_WORD=secret) as call:
            replies = [call('list_kbs'), call('search_kbs', term='client'), call('statement_source', kb=SE, id='st-pool')]
        shown = json.dumps(replies) + call.errors + json.dumps(self.project.command('check', **self.driver, TEAM_WORD=secret))
        self.assertIn('server of profile team', shown)
        for value in ('private-', '127.0.0.1'):
            self.assertNotIn(value, shown.replace('private/var', ''))


class Command(StorageCase):
    def test_set_writes_only_with_save(self):
        self.complete()
        shown = self.project.command('set', '--kb', SE, '--route', 'postgresql', '--profile', 'team')
        self.assertEqual((shown['before'], shown['saved'], self.project.settings.exists()), (None, False, False))
        saved = self.project.command('set', '--kb', SE, '--route', 'postgresql', '--profile', 'team', '--save')
        self.assertEqual((saved['saved'], json.loads(self.project.settings.read_text())), (True, saved['after']))
        row = next(row for row in self.project.command('show', '--kb', SE)['collections'])
        self.assertEqual((row['route'], row['copy']['name'], row['source']), ('postgresql', 'postgresql', 'collections'))
        self.assertIn('no connection', row['copy']['reason'])
        removed = self.project.command('unset', '--kb', SE, '--save')
        self.assertEqual(removed['after'], {'version': 1})
        self.assertIn('no choice', self.project.command('unset', '--kb', SE, '--save'))

    def test_an_invalid_choice_is_not_written(self):
        self.assertIn('profile', self.project.command('set', '--kb', SE, '--route', 'postgresql', '--save'))
        self.assertIn('offline_copy', self.project.command('set', '--kb', SE, '--route', 'sqlite', '--offline-copy', 'x', '--save'))
        self.assertIn('invalid KB alias', self.project.command('set', '--kb', 'a b', '--route', 'sqlite', '--save'))
        self.assertFalse(self.project.settings.exists())
        self.project.settings.write_text('{')
        self.assertIn('invalid JSON', self.project.command('set', '--kb', SE, '--route', 'sqlite', '--save'))
        self.assertEqual(self.project.settings.read_text(), '{')

    def test_processes_that_save_at_the_same_time_keep_each_choice(self):
        names = [f'kb-{number}' for number in range(6)]
        running = [subprocess.Popen([sys.executable, '-B', str(ROOT / 'kb/resources.py'), 'storage', 'set', '--kb', name, '--route', 'postgresql',
                                     '--profile', 'team', '--save'], cwd=self.project.root, env=self.project.environment(), stdout=subprocess.DEVNULL)
                   for name in names]
        self.assertEqual([process.wait(timeout=LIMIT) for process in running], [0] * 6)
        self.assertEqual(sorted(json.loads(self.project.settings.read_text())['collections']), names)

    def test_show_gives_the_copy_of_a_project_without_a_setting(self):
        self.sample()
        shown = self.project.command('show')
        row = next(row for row in shown['collections'] if row['kb'] == SE)
        self.assertEqual((shown['settings'], row['source'], row['copy']['name'], row['copy']['cause']), (None, 'no setting', 'sample_file', 'absent'))
        checked = next(row for row in self.project.command('check', '--kb', SE)['collections'])
        self.assertEqual((checked['copy']['name'], len(checked['copy']['revision'])), ('sample_file', 64))


if __name__ == '__main__':
    unittest.main()
