"""The storage choice of a project with a PostgreSQL test server. tests/postgres_fixture.py names the variables of the server.

Each class makes one database and its own roles, and removes them. An outage comes from a local relay: no test stops a server.
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import postgres_fixture as fixture  # noqa: E402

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
                absent = set(server['absent_fields'])
                plain = lambda row: {key: value for key, value in row.items() if key not in absent}
                rows = lambda reply: [plain(row) for row in ([reply['result']] if isinstance(reply['result'], dict) else reply['result'])]
                self.assertEqual(json.dumps(rows(file)), json.dumps(rows(server)))
                self.assertEqual(file.get('page'), server.get('page'))
                self.assertEqual(server['copy']['name'], 'postgresql')
        self.assertEqual([row['statement_id'] for row in self.call('statements', kb=SE)['result']], ['st-B', 'st-a-1', 'st-a1', 'st-b', 'st-pool', 'st-retry'])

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
            for args, name in ((dict(mode='semantic'), 'semantic'), (dict(kinds=['resource']), 'resource'), (dict(language='en'), 'language'),
                               (dict(kinds=['rule']), 'rule'), (dict(mode='typo'), 'typo')):
                found = call('search_kbs', term='client', sources=[SE], page_size=5, **args)
                self.assertEqual((found['outcome'], found['matches']), ('incomplete', []))
                self.assertIn(name, found['sources'][0]['reason'])
            for name, args in (('impact', dict(kind='fact', id='fact-pool')), ('meanings', dict(term='x')), ('get', dict(id='R')), ('discovery_record', dict(source_id='x'))):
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

    def test_an_exact_read_uses_five_requests(self):
        self.route()
        reply = self.call('statement_source', kb=SE, id='st-pool')
        self.assertEqual(reply['copy']['requests'], 5)      # BEGIN, the collection, its columns, the search path and the record


if __name__ == '__main__':
    unittest.main()
