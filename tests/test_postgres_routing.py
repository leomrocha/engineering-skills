"""The storage choice of a project with a PostgreSQL test server. tests/postgres_fixture.py names the variables of the server.

Each class makes one database and its own roles, and removes them. An outage comes from a local relay: no test stops a server.
"""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import postgres_fixture as fixture  # noqa: E402
import postgres_store  # noqa: E402
import search_index  # noqa: E402

SE = 'software-engineering'
DRIVER = dict(PYTHONPATH=os.environ.get('PYTHONPATH', ''))
REASON = fixture.server_reason()


@unittest.skipIf(REASON, REASON)
class ServerCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = fixture.Server()
        cls.addClassCleanup(cls.server.close)
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.software = fixture.knowledge_base(Path(folder.name) / 'software.sqlite3', 'software', fixture.SOFTWARE)
        cls.electrical = fixture.knowledge_base(Path(folder.name) / 'electrical.sqlite3', 'electrical', fixture.ELECTRICAL)
        cls.server.load(cls.software, SE, 'software')
        cls.server.load(cls.electrical, 'team/units', 'units')
        cls.server.load(cls.electrical, 'hidden', 'hidden')
        cls.server.load(cls.software, 'plain', 'plain', search=False)
        cls.reader = cls.server.role('reader')
        for schema in ('software', 'units', 'plain'):
            cls.server.allow(cls.reader, schema)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = fixture.Project(folder.name)
        self.project.complete.parent.mkdir(parents=True)
        self.project.complete.write_bytes(self.software.read_bytes())
        (self.project.root / 'bench.sqlite3').write_bytes(self.electrical.read_bytes())
        self.team()

    def team(self, role=None, **changes):
        self.project.profiles(team=self.server.profile(self.project.home, role or self.reader, **changes))

    def route(self, alias=SE, **entry):
        self.project.storage(collections={alias: {**dict(route='postgresql', profile='team'), **entry}})

    def session(self):
        return self.project.session(**DRIVER)

    def call(self, name, **args):
        return self.project.call(name, args, **DRIVER)


class Parity(ServerCase):
    def both(self, calls):
        """The replies of the file and of the server for the same calls."""
        with self.session() as call:
            files = [call(name, **args) for name, args in calls]
        self.route()
        with self.session() as call:
            return files, [call(name, **args) for name, args in calls]

    def test_the_lists_and_the_exact_reads_give_equal_records(self):
        calls = [(tool, dict(kb=SE, **args)) for tool in ('statements', 'passages', 'facts') for args in (
            {}, dict(limit=2), dict(limit=2, offset=2), dict(term='BUILD'), dict(term='a'), dict(term='absent'), dict(term='second try'))]
        calls += [('statement_source', dict(kb=SE, id='st-a-1')), ('passage_source', dict(kb=SE, id='psg-B')), ('fact_record', dict(kb=SE, id='fact-a1'))]
        for (name, args), file, server in zip(calls, *self.both(calls)):
            with self.subTest(name=name, args=args):
                self.assertNotIn('absent_fields', server)
                self.assertEqual(json.dumps(file['result']), json.dumps(server['result']))
                self.assertEqual(file.get('page'), server.get('page'))
                self.assertEqual(server['copy']['name'], 'postgresql')
        self.assertEqual([row['statement_id'] for row in self.call('statements', kb=SE)['result']], ['st-B', 'st-a-1', 'st-a1', 'st-b', 'st-pool', 'st-retry'])

    def test_a_list_of_facts_uses_the_time_limit(self):
        self.route()
        reply = self.call('facts', kb=SE, limit=2, time_limit=5)
        self.assertEqual(len(reply['result']), 2)
        self.assertNotIn('filters_not_applied', reply)

    def test_an_absent_record_has_the_same_refusal(self):
        calls = [('statement_source', dict(kb=SE, id='x')), ('passage_source', dict(kb=SE, id='x')), ('fact_record', dict(kb=SE, id='x')),
                 ('statements', dict(kb=SE, offset=-1))]
        files, server = self.both(calls)
        self.assertEqual(files, server)

    def test_a_search_finds_the_same_records_with_the_same_digest(self):
        calls = [('search_kbs', dict(sources=[SE], page_size=0, **args)) for args in (
            dict(term='client delay'), dict(term='connections'), dict(term='st-pool', mode='exact'), dict(term='open conn', mode='substring'),
            dict(term='"the open connections"'), dict(term='absentword'), dict(term='pool', kinds=['fact']))]
        for (_, args), file, server in zip(calls, *self.both(calls)):
            with self.subTest(args=args):
                found = [{(row['kind'], row['id'], row['record_sha256']) for row in reply['matches']} for reply in (file, server)]
                self.assertEqual(*found)
                self.assertEqual((file['page']['total'], file['outcome']), (server['page']['total'], server['outcome']))

    def test_a_search_uses_the_words_of_the_file_index(self):
        rows = [('w1', 'Set max_connections before the start of the pool.', 'max_connections'),
                ('w2', 'The value of shared_buffers changes the cache.', 'shared_buffers'),
                ('w3', 'The method __init__ of the class opens a file.', '__init__'),
                ('w4', 'La valeur humidit\u00e9_relative reste sous 3.5 %.', 'humidit\u00e9_relative'),
                ('w5', 'Plain words about connections.', 'plain'), ('w6', '\u63a5\u7d9a\u30d7\u30fc\u30eb\u306e\u4e0a\u9650', 'limit')]
        words = fixture.knowledge_base(self.project.home / 'words.sqlite3', 'multi', rows)
        self.server.load(words, 'words', 'words')
        self.server.allow(self.reader, 'words')
        self.project.complete.write_bytes(words.read_bytes())
        terms = ['connections', 'max connections', 'max_connections', 'buffers', 'init', 'humidit\u00e9', 'relative', 'cache_size', 'shared-buffers',
                 'st-w1', 'st_w5', 'w1', 'sec-w1', 'psg-w1', 'multi handbook', 'Section 1', 'second try', 'requirement', 'multi',
                 'the class', 'What is the pool?', 'connect', 'connection plain absent', 'absent conn', '3.5', '%', '\u30d7\u30fc\u30eb', 'the']
        calls = [('search_kbs', dict(sources=[SE], page_size=0, term=term)) for term in terms]
        calls += [('search_kbs', dict(sources=[SE], page_size=0, term=term, mode=mode)) for mode, term in (
            ('phrase', 'max connections'), ('phrase', 'shared-buffers'), ('phrase', 'connections max'), ('exact', 'st-w1'), ('exact', 'ST-W1'),
            ('exact', 'Second Try'), ('substring', 'nect'), ('substring', 'x_conn'))]
        with self.session() as call:
            scanned = [call(name, **args) for name, args in calls]
        built = self.project.run('kb/search_index.py', 'build', '--db', str(self.project.complete))
        self.assertEqual(built.returncode, 0, built.stderr)
        with self.session() as call:
            indexed = [call(name, **args) for name, args in calls]
        self.assertEqual({reply['sources'][0]['index'] for reply in indexed}, {'ready'})
        self.route(collection='words')
        with self.session() as call:
            server = [call(name, **args) for name, args in calls]
        for (_, args), scan, index, reply in zip(calls, scanned, indexed, server):
            view = lambda found: (sorted((row['kind'], row['id'], row['match_explanation'].get('words')) for row in found['matches']),
                                  found['page']['total'], {rule: count for rule, count in found['sources'][0].get('words', {}).items() if count},
                                  found['sources'][0].get('subject_words_omitted'))
            with self.subTest(term=args['term'], mode=args.get('mode')):
                self.assertEqual(view(index), view(reply))
                if args['term'] != 'ST-W1':       # the word index compares the case of an ID, and the scan of a file does not
                    self.assertEqual(view(scan), view(reply))

    def test_a_word_that_the_server_holds_gets_no_correction_in_a_file(self):
        near = self.project.root / 'near.sqlite3'
        with closing(sqlite3.connect(fixture.knowledge_base(near, 'electrical', fixture.ELECTRICAL))) as db:
            db.execute("UPDATE source_statement SET statement_text='The poll of the voters.' WHERE statement_id='st-fuse'")
            db.commit()
        with patch.dict(os.environ, self.project.environment(), clear=True):
            search_index.build_index(near)
        self.project.catalog.write_text(json.dumps({'near': 'near.sqlite3'}))
        self.route()
        with self.session() as call:
            alone = call('search_kbs', term='pool', sources=['near'], mode='auto')
            self.assertIsInstance(alone, dict, alone)
            self.assertEqual(alone['sources'][0]['corrected']['words'], dict(pool='poll'))
            for sources in (['near', SE], [SE, 'near']):
                both = call('search_kbs', term='pool', sources=sources, mode='auto')
                state, = [row for row in both['sources'] if row['kb'] == 'near']
                self.assertNotIn('corrected', state)
                self.assertEqual({row['kb'] for row in both['matches']}, {SE})

    def test_units_keep_their_case_and_the_exact_unit_stands_first(self):
        self.project.storage(all_from=['team'])
        found = self.call('search_kbs', term='5 mΩ', sources=['team.units'], page_size=0, kinds=['passage'])
        self.assertEqual([row['id'] for row in found['matches']], ['psg-coil', 'psg-line'])
        self.assertIn('warnings', found['matches'][1]['match_explanation'])

    def test_a_reference_leads_to_its_record_and_its_links(self):
        self.route()
        with self.session() as call:
            found = call('search_kbs', term='client', sources=[SE], kinds=['fact', 'passage'], detail='references')
            row = found['matches'][0]
            exact = call(row['expand']['tool'], **row['expand']['arguments'])
            self.assertEqual(exact['source_revision'], row['source_revision'])
            self.assertIn('revision changed', call('passage_source', kb=SE, id='psg-pool', source_revision='0' * 64))
            full = call('search_kbs', term='20 connections', sources=[SE], kinds=['fact'], page_size=1)
        self.assertEqual([(edge['target'][1:3], edge['outcome']) for edge in full['links']], [(['passage', 'psg-pool'], 'resolved'), (['statement', 'st-pool'], 'resolved')])


class Refusals(ServerCase):
    def setUp(self):
        super().setUp()
        self.file = self.project.root / 'copy.sqlite3'
        self.file.write_bytes(self.software.read_bytes())
        fixture.offline_receipt(self.file, SE)

    def refused(self, cause, **entry):
        """The state of the alias at each place. No other copy answers."""
        self.route(**{**dict(route='postgresql-or-offline-copy', offline_copy='copy.sqlite3'), **entry})
        with self.session() as call:
            row = next(row for row in call('list_kbs') if row['kb'] == SE)
            found = call('search_kbs', term='client', page_size=5)
            text = call('statement_source', kb=SE, id='st-pool')
        state = next(row for row in found['sources'] if row['kb'] == SE)
        self.assertEqual((row['copy']['name'], row['copy']['cause'], state['copy']['cause'], found['outcome']), (None, cause, cause, 'incomplete'))
        self.assertFalse([row for row in found['matches'] if row['kb'] == SE])
        self.assertTrue(text.startswith(SE + ': '), text)
        store = next(row for row in self.project.statistics(**DRIVER)['collections'] if row['alias'] == SE)
        self.assertEqual((store['copy']['cause'], store['store']), (cause, None))
        return row['copy']['reason']

    def test_a_wrong_password(self):
        secret = self.project.home / 'wrong'
        secret.write_text('wrong')
        secret.chmod(0o600)
        self.team(password=dict(file=str(secret)))
        self.refused('authentication')

    def test_an_absent_database_and_a_server_without_tls(self):
        self.team(database='pg_01_absent')
        self.refused('permission')
        self.team(sslmode='require')
        self.refused('certificate')

    def test_a_hidden_collection_has_the_text_of_an_absent_collection(self):
        texts = []
        for collection in ('hidden', 'absent'):
            fixture.offline_receipt(self.file, collection)
            texts.append(self.refused('permission', collection=collection).replace(collection, 'ID'))
        self.assertEqual(*texts)

    def test_an_absent_table_and_a_table_without_a_right(self):
        self.server.db.execute('CREATE SCHEMA broken; CREATE TABLE broken.source_statement(statement_id text)')
        self.server.db.execute("INSERT INTO engineering_skills.kb_collection VALUES('broken','broken','r1',NULL)")
        self.addCleanup(self.server.db.execute, "DELETE FROM engineering_skills.kb_collection WHERE collection_id='broken'; DROP SCHEMA broken CASCADE")
        self.server.allow(self.reader, 'broken')
        fixture.offline_receipt(self.file, 'broken')
        self.assertIn('source_document', self.refused('schema', collection='broken'))
        role = self.server.role('partial')
        self.server.allow(role, 'software')
        self.server.db.execute(f'REVOKE SELECT ON software.kb_fact FROM {role}')
        self.team(role)
        fixture.offline_receipt(self.file, SE)
        self.refused('permission')

    def test_the_environment_of_the_caller_changes_no_connection(self):
        self.route()
        copy = self.project.call('statement_source', dict(kb=SE, id='st-pool'), **DRIVER, PGHOST='192.0.2.1', PGPORT='1', PGSSLMODE='require',
                                 PGOPTIONS='-c search_path=nowhere', PGSERVICE='absent', PGPASSWORD='x', PGUSER='x')['copy']
        self.assertEqual(copy['name'], 'postgresql')

    def test_a_value_that_the_copy_does_not_support_is_named(self):
        self.route()
        with self.session() as call:
            for args, name in ((dict(mode='semantic'), 'vector search is OFF'), (dict(kinds=['resource']), 'resource'), (dict(kinds=['discovery']), 'discovery'),
                               (dict(kinds=['media']), 'media')):
                found = call('search_kbs', term='client', sources=[SE], page_size=5, **args)
                self.assertEqual((found['outcome'], found['matches']), ('incomplete', []))
                self.assertIn(name, found['sources'][0]['reason'])
            for name, args in (('meanings', dict(term='x')), ('get', dict(id='R')), ('discovery_record', dict(source_id='x'))):
                text = call(name, kb=SE, **args)
                self.assertIn(f'does not support {name}', text)
                self.assertIn('passage_source', text)

    def test_a_collection_without_search_texts_answers_exact_reads(self):
        self.project.storage(collections={'plain': dict(route='postgresql', profile='team')})
        with self.session() as call:
            self.assertEqual(call('statement_source', kb='plain', id='st-pool')['result']['statement_id'], 'st-pool')
            self.assertEqual(call('statements', kb='plain')['page']['total'], 6)
            state = call('search_kbs', term='client', sources=['plain'], page_size=5)['sources'][0]
            self.assertEqual((state['outcome'], state['cause']), ('incomplete', 'schema'))
            self.assertIn('kb_search_text', call('statements', kb='plain', term='client'))


class AbsentValue(ServerCase):
    def test_an_absent_value_of_one_record_ends_no_search(self):
        """The columns of this table take NULL. The record keeps the absent value, and the other records answer."""
        self.server.load(self.software, 'empty', 'empty')
        self.server.allow(self.reader, 'empty')
        self.route(collection='empty')
        for table, key, tool, names in (
                ('kb_fact', 'fact_id', 'fact_record', 'subject predicate object object_kind passage_id annotations'),
                ('source_statement', 'statement_id', 'statement_source', 'statement_text scope status'),
                ('src_source_passage', 'passage_id', 'passage_source', 'summary locator statement_id ordinal')):
            ident = {'fact_id': 'fact-pool', 'statement_id': 'st-pool', 'passage_id': 'psg-pool'}[key]
            for name in names.split():
                with self.subTest(table=table, column=name):
                    self.server.db.execute(f'CREATE TABLE empty.kept AS SELECT * FROM empty.{table}; UPDATE empty.{table} SET {name}=NULL WHERE {key}=%s'.replace('%s', f"'{ident}'"))
                    with self.session() as call:
                        exact = call(tool, kb=SE, id=ident)
                        found = call('search_kbs', term='pool', page_size=0)
                        listed = call({'fact_record': 'facts', 'statement_source': 'statements', 'passage_source': 'passages'}[tool], kb=SE)
                    self.server.db.execute(f'DELETE FROM empty.{table}; INSERT INTO empty.{table} SELECT * FROM empty.kept; DROP TABLE empty.kept')
                    self.assertIsNone(exact['result'].get(name))
                    self.assertEqual(listed['page']['total'], 6)
                    self.assertIn(ident, [row['id'] for row in found['matches']])
                    self.assertEqual(next(row for row in found['sources'] if row['kb'] == SE)['outcome'], 'complete_with_results')


class Access(ServerCase):
    def test_a_row_rule_of_the_server_covers_totals_matches_and_counts(self):
        role = self.server.role('row')
        self.server.load(self.software, 'rows', 'rows')
        self.server.allow(role, 'rows')
        for table, key in (('source_statement', 'statement_id'), ('src_source_passage', 'passage_id'), ('kb_fact', 'fact_id')):
            self.server.db.execute(f"ALTER TABLE rows.{table} ENABLE ROW LEVEL SECURITY; CREATE POLICY seen ON rows.{table} FOR SELECT USING ({key} NOT LIKE '%pool')")
        self.team(role)
        self.route(collection='rows')
        with self.session() as call:
            for tool in ('statements', 'passages', 'facts'):
                self.assertEqual(call(tool, kb=SE)['page']['total'], 5)
                self.assertEqual(call(tool, kb=SE, term='pool')['page']['total'], 0)
            found = call('search_kbs', term='pool connections', sources=[SE], page_size=5)
            self.assertEqual((found['page']['total'], found['sources'][0]['match_count']), (0, 0))
            self.assertEqual(call('statement_source', kb=SE, id='st-pool'), 'unknown source ID')
        stats = self.project.statistics(**DRIVER)
        row = next(row for row in stats['collections'] if row['alias'] == SE)
        metrics = stats['stores'][row['store']]['metrics']
        self.assertEqual([metrics[name]['value'] for name in ('documents', 'editions', 'sections', 'passages', 'statements', 'facts')], [1, 1, 6, 5, 5, 5])
        self.assertEqual((metrics['entities']['reason'], row['state'], stats['reasons']['server_copy'][:14]), ('server_copy', 'partial', 'the collection'))

    def test_a_removed_right_and_a_new_revision_have_effect_in_a_running_session(self):
        role = self.server.role('later')
        self.server.load(self.software, 'later', 'later')
        self.server.allow(role, 'later')
        self.team(role)
        self.route(collection='later')
        with self.session() as call:
            search = dict(term='a', sources=[SE], page_size=2)
            first = call('search_kbs', **search)
            second = call('search_kbs', **search, offset=2, snapshot=first['page']['snapshot'])
            self.assertEqual(second['page']['order'], 'checked')
            self.assertFalse({row['id'] for row in first['matches']} & {row['id'] for row in second['matches']})
            self.server.db.execute("UPDATE engineering_skills.kb_collection SET revision='r2' WHERE collection_id='later'")
            self.assertIn('snapshot mismatch', call('search_kbs', **search, offset=2, snapshot=first['page']['snapshot']))
            self.assertEqual(call('statement_source', kb=SE, id='st-pool')['copy']['revision'], 'r2')
            self.server.db.execute(f'REVOKE USAGE ON SCHEMA later FROM {role}')
            self.assertIn('gives this identity no collection', call('statement_source', kb=SE, id='st-pool'))

    def test_all_from_reads_each_permitted_collection_and_changes_no_alias(self):
        self.project.storage(all_from=['team'], collections={SE: dict(route='postgresql', profile='team')})
        with self.session() as call:
            names = [row['kb'] for row in call('list_kbs')]
            self.assertIn('team.units', names)
            self.assertNotIn('hidden', names)
            self.assertEqual(names.count(SE), 1)
            self.assertEqual(call('fact_record', kb='team.units', id='fact-fuse')['result']['object'], '16 A')
            self.server.load(self.electrical, 'bench', 'bench')
            self.server.allow(self.reader, 'bench')
            self.addCleanup(self.server.db.execute, "DELETE FROM engineering_skills.kb_collection WHERE collection_id='bench'")
            rows = call('list_kbs')
        self.assertEqual(next(row for row in rows if row['kb'] == 'bench')['copy']['name'], 'complete_file')
        fault = next(row for row in rows if row['copy']['collection'] == 'bench' and row['kb'] != 'bench')
        self.assertIn('the alias bench exists already', fault['error'])

    def test_two_projects_of_one_user_read_their_own_store(self):
        other = fixture.Project(tempfile.mkdtemp(dir=self.project.home))
        other.home, other_settings = self.project.home, other.root / '.engineering-skills/storage.json'
        other.catalog.write_text(json.dumps({'bench': str(self.project.root / 'bench.sqlite3')}))
        self.route()
        found = [project.call('statement_source', dict(kb=alias, id=ident), **DRIVER) for project, alias, ident in (
            (self.project, SE, 'st-pool'), (other, 'bench', 'st-fuse'))]
        self.assertEqual((found[0]['copy']['name'], 'copy' in found[1], other_settings.exists()), ('postgresql', False, False))


class Outage(ServerCase):
    def test_an_outage_selects_the_offline_copy_and_the_server_answers_again(self):
        relay = fixture.Relay((self.server.host, self.server.port))
        file = self.project.root / 'kb/copy.sqlite3'
        file.parent.mkdir()
        file.write_bytes(self.software.read_bytes())
        fixture.offline_receipt(file, SE)
        self.team(port=relay.port)
        self.route(route='postgresql-or-offline-copy', offline_copy='kb/copy.sqlite3')
        with self.session() as call:
            search = dict(term='a', sources=[SE], page_size=2)
            first = call('search_kbs', **search)
            self.assertEqual(first['sources'][0]['copy']['name'], 'postgresql')
            relay.close()
            during = call('search_kbs', **search)
            self.assertEqual((during['sources'][0]['copy']['name'], during['sources'][0]['copy']['cause']), ('offline_copy', 'outage'))
            self.assertTrue(during['matches'])
            self.assertIn('snapshot mismatch', call('search_kbs', **search, offset=2, snapshot=first['page']['snapshot']))
            self.team()
            self.assertEqual(call('statement_source', kb=SE, id='st-pool')['copy']['name'], 'postgresql')

    def silent(self, mark, **entry):
        """The project reads through a line that forwards nothing after a statement with the mark."""
        relay = fixture.SilentRelay((self.server.host, self.server.port), mark)
        self.addCleanup(relay.close)
        self.team(port=relay.port, connect_seconds=fixture.SILENCE, statement_seconds=fixture.SILENCE, test_first_seconds=0)
        self.route(**entry)
        return relay

    def waited_once(self, relay, lines):
        """The call waited for one statement and then for one test of the address, and it opened no further line.

        lines: the logins before the silence, each with a test of the address on a line of its own. The statement with the mark
        reached the server, so the test of the address is the one message after it beside the ends of the lines."""
        end = b'X\0\0\0\4'
        self.assertEqual((relay.accepted, [part for part in relay.unheard if part != end]), (2 * lines + 1, [postgres_store.SSL_REQUEST]))

    def test_a_silent_line_at_the_opening_gives_the_offline_copy(self):
        file = self.project.root / 'copy.sqlite3'
        file.write_bytes(self.software.read_bytes())
        fixture.offline_receipt(file, SE)
        relay = self.silent(b'kb_collection', route='postgresql-or-offline-copy', offline_copy='copy.sqlite3')
        with self.session() as call:
            reply = call('statement_source', kb=SE, id='st-pool')
            self.waited_once(relay, 1)
            self.assertEqual((reply['copy']['name'], reply['copy']['cause']), ('offline_copy', 'outage'))
            self.assertIn(f'gave no answer to a statement within {2 * fixture.SILENCE:g} s', reply['copy']['reason'])
            self.assertEqual(call('statement_source', kb='bench', id='st-fuse')['result']['statement_id'], 'st-fuse')
            relay.mark = b'no statement holds this text'
            relay.silent.clear()
            self.assertEqual(call('statement_source', kb=SE, id='st-pool')['copy']['name'], 'postgresql')

    def test_a_silent_line_during_a_search_ends_one_source_only(self):
        relay = self.silent(b'kb_vocabulary')
        with self.session() as call:
            found = call('search_kbs', term='fuse', page_size=5)
        self.waited_once(relay, 1)
        states = {row['kb']: row for row in found['sources']}
        self.assertEqual((states[SE]['outcome'], states[SE]['cause'], states['bench']['outcome']), ('incomplete', 'outage', 'complete_with_results'))
        self.assertIn('bench', {row['kb'] for row in found['matches']})

    def test_a_silent_server_costs_one_wait_for_the_open_lines(self):
        relay = self.silent(b'kb_vocabulary')
        self.project.storage(collections={alias: dict(route='postgresql', profile='team', collection=collection) for alias, collection in (
            (SE, SE), ('units', 'team/units'), ('other', 'plain'))})
        with self.session() as call:
            found = call('search_kbs', term='fuse', sources=[SE, 'units', 'other'], page_size=5)
        self.waited_once(relay, 3)
        self.assertEqual([row['outcome'] for row in found['sources']], ['incomplete'] * 3)

    def test_a_long_statement_of_an_answering_server_is_no_outage(self):
        self.server.load(self.software, 'slow', 'slow')
        self.server.allow(self.reader, 'slow')
        columns = [row[0] for row in self.server.db.execute("SELECT attname FROM pg_attribute WHERE attrelid='slow.source_statement'::regclass AND attnum>0 ORDER BY attnum").fetchall()]
        self.server.db.execute('ALTER TABLE slow.source_statement RENAME TO texts; CREATE VIEW slow.source_statement AS SELECT ' + ','.join(
            'statement_text||(pg_sleep(1))::text AS statement_text' if name == 'statement_text' else name for name in columns) + ' FROM slow.texts')
        self.server.allow(self.reader, 'slow')
        self.team(statement_seconds=1)
        self.route(collection='slow')
        reply = self.call('search_kbs', term='pool', sources=[SE], page_size=5)
        state = reply['sources'][0]
        self.assertEqual((state['outcome'], state['cause']), ('incomplete', 'server'))
        self.assertIn('statement_seconds', state['reason'])
        self.assertEqual(reply['recovery']['steps'], [])        # each step is a further search with the same limit
        self.assertIn('the server ended the search of this source', ' '.join(row['reason'] for row in reply['recovery']['causes']))

    def test_a_recall_names_the_copy(self):
        self.route()
        reply = self.project.recall('the pool limits the open connections', '--source', 'knowledge', **DRIVER)
        self.assertIn(SE + '/passage/psg-pool', [row['reference']['id'] for row in reply['references']])
        state = next(row for row in reply['sources'] if row['source'] == 'knowledge')
        self.assertEqual([(row['name'], row['revision']) for row in state['copies'] if row['kb'] == SE], [('postgresql', 'r1')])

    def test_an_exact_read_uses_a_fixed_count_of_requests(self):
        self.route()
        with self.session() as call:
            first, second = (call('statement_source', kb=SE, id='st-pool') for _ in range(2))
        self.assertEqual(first['result'], second['result'])
        # BEGIN, the collection, its columns, the search path and a savepoint. Each read then takes the present rows of the record:
        # the record, the names of the tables, its editions and its three source rows. The process keeps no row for a later call.
        self.assertEqual((first['copy']['requests'], second['copy']['requests']), (11, 11))


if __name__ == '__main__':
    unittest.main()
