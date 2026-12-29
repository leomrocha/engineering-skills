"""The route parallel: one write into the SQLite file and into the PostgreSQL collection, and one reply from both, on a real server."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import unittest
import unittest.mock
from contextlib import closing

import postgres_fixture as fixture  # noqa: F401  puts kb/ on the path of Python
import test_postgres_loading as loading
from test_postgres_loading import KB, REASON, base

# The command ends like after kill -9 when it reaches a function: argv holds the assignment and then the arguments of the command.
STOPPED = '''import os, sys
sys.path[:0] = [sys.argv[1], sys.argv[1] + '/kb']
import collection_load, parallel_store, storage_state
exec(sys.argv[2])
sys.argv = ['collection_load.py', *sys.argv[3:]]
sys.exit(collection_load.main())'''
END = 'os._exit(9)'
STOPS = {
    'before the end of the file': f'kept = storage_state.begin_write\ndef stop(*a):\n    kept(*a); {END}\nstorage_state.begin_write = stop',
    'after the file': f'parallel_store.deliver = lambda *a: {END}',
    'before the end of the server': f'apply = parallel_store.Delivery.apply\ndef stop(*a):\n    apply(*a); {END}\nparallel_store.Delivery.apply = stop',
    'after the server': f'storage_state.end_write = lambda *a: {END}'}


def fact(name, text='A limit of the pool.', passage='psg-pool', **more):
    return dict(entities=[dict(entity_id=name, kind='class')], facts=[dict(triple=[name, 'ex:states', text], object_kind='literal', language='en', passage_id=passage, **more)])


@unittest.skipIf(REASON, REASON)
class ParallelCase(loading.LoadCase):
    prefix = 'pg_05'

    def setUp(self):
        super().setUp()
        self.door = fixture.Door((self.server.host, self.server.port))
        self.addCleanup(self.door.close)
        self.team(port=self.door.port, lock_seconds=1)
        self.before = loading.records(self.file)
        self.selected = self.command('switch', '--to', 'parallel', '--save')

    def load(self, data, *more, code=0):
        return self.command('load', *more, self.give(data), code=code)

    def of_file(self, sql, *values):
        with closing(sqlite3.connect(self.file)) as db:
            return db.execute(sql, values).fetchall()

    def of_server(self, table, where='true'):
        return self.sql(f'SELECT count(*) FROM {self.schema()}.{table} WHERE {where}')[0][0]

    def held(self, name):
        """(count in the file, count on the server) of the facts of a subject."""
        return self.of_file('SELECT count(*) FROM kb_fact WHERE subject=?', name)[0][0], self.of_server('kb_fact', f"subject='{name}'")

    def stopped(self, where, data):
        arguments = ['load', '--kb', KB, '--profile', 'team', '--collection', KB, *self.project.places(), self.give(data)]
        done = subprocess.run([sys.executable, '-B', '-c', STOPPED, str(fixture.ROOT), STOPS[where], *arguments], cwd=self.project.root,
                              env=self.project.environment(**loading.DRIVER), text=True, capture_output=True, timeout=fixture.LIMIT)
        self.assertEqual(done.returncode, 9, done.stderr[-1500:])


class Selection(ParallelCase):
    def test_the_selection_copies_no_record(self):
        self.assertEqual((self.selected['server'], self.selected['copied']), ('created empty', 0))
        self.assertEqual(loading.records(self.file), self.before)
        self.assertEqual([self.of_server(name) for name in ('source_statement', 'src_source_passage', 'kb_meaning')], [0, 0, 0])
        self.assertTrue(os.access(self.file, os.W_OK))
        self.assertEqual([path.name for path in self.file.parent.glob('*.writer.json')], [])
        self.assertEqual(json.loads(self.project.settings.read_text())['collections'][KB]['route'], 'parallel')
        self.assertEqual(self.command('switch', '--to', 'parallel', '--save')['server'], 'present')


class Writes(ParallelCase):
    def test_a_new_fact_takes_the_records_that_it_needs(self):
        reply = self.load(fact('ex:New'))
        self.assertEqual(reply['stores']['file'], {'state': 'committed'})
        self.assertEqual(reply['stores']['server']['written'], {'kb_entity': 1, 'kb_fact': 1})
        self.assertLessEqual({'src_source_passage': 1, 'document_section': 1, 'document_edition': 1, 'source_document': 1}.items(), reply['stores']['server']['needed'].items())
        self.assertEqual((self.held('ex:New'), self.of_server('src_source_passage')), ((1, 1), 1))
        again = self.load(fact('ex:New'))
        self.assertEqual((again['stores']['server']['written'], again['revision']), ({}, reply['revision']))

    def test_a_second_passage_becomes_a_second_source_in_both_stores(self):
        self.load(fact('ex:New'))
        self.load(fact('ex:New', passage='psg-retry'))
        self.assertEqual(self.held('ex:New'), (1, 1))
        supports = {row[0] for row in self.of_file("SELECT s.passage_id FROM src_fact_passage s JOIN kb_fact USING(fact_id) WHERE subject='ex:New'")}
        self.assertEqual({row[0] for row in self.sql(f'SELECT passage_id FROM {self.schema()}.src_fact_passage')}, supports)
        self.assertIn('psg-retry', supports)

    def test_another_content_on_the_server_stays_and_update_replaces_it(self):
        meaning = dict(loading.RECORDS['meanings'][0])
        self.load(dict(meanings=[meaning]))
        self.change(f"UPDATE kb_meaning SET definition='Another text' WHERE meaning_id='{meaning['meaning_id']}'")
        found = self.load(dict(meanings=[meaning]))['stores']['server']['different'][0]
        self.assertEqual((found['result'], found['table'], found['columns']), ('CONFLICT', 'kb_meaning', ['definition']))
        self.load(dict(meanings=[dict(meaning, definition='A corrected text.')]), '--update')
        self.assertEqual(self.sql(f'SELECT definition FROM {self.schema()}.kb_meaning'), [('A corrected text.',)])

    def test_compare_counts_the_records_of_each_store(self):
        self.load(fact('ex:New'))
        found = self.command('compare')
        self.assertEqual((found['status'], found['tables']['kb_fact']['both'], found['counts']['server_only'], found['counts']['different']), ('equal', 1, 0, 0))
        self.assertEqual(found['tables']['kb_fact']['file_only'], self.of_file('SELECT count(*) FROM kb_fact')[0][0] - 1)
        self.change("UPDATE kb_fact SET valid_from='2020-01-01' WHERE subject='ex:New'", "UPDATE kb_entity SET _last_updated_at='2020' WHERE entity_id='ex:New'")
        found = self.command('compare', code=1)
        self.assertEqual((found['status'], found['counts']['different'], len(found['differences'])), ('different', 1, 1))

    def test_a_withdrawal_names_a_store_without_the_record(self):
        form = dict(meaning_id='m-retry', written_form='nouvel essai', language='fr')
        reply = self.command('withdraw', self.give(dict(reason='wrong form', forms=[form])))
        self.assertIn('kb_meaning_form', {row['table'] for row in reply['stores']['server']['absent']})
        self.assertEqual(reply['removed']['kb_meaning_form'], 1)
        nowhere = self.command('withdraw', self.give(dict(reason='wrong form', forms=[form])))
        self.assertEqual(nowhere['stores']['server']['in_no_store'], [dict(list='forms', item=form)])

    def test_a_private_text_stays_in_the_file(self):
        reply = self.load(fact('ex:Private', f'The file stands in {Path.home()}/notes/plan.txt.'))
        self.assertEqual([row['table'] for row in reply['stores']['server']['held']], ['kb_fact'])
        self.assertEqual(self.held('ex:Private'), (1, 0))

    def test_an_id_names_one_input(self):
        first = self.load(fact('ex:One'), '--operation-id', 'one')
        again = self.load(fact('ex:One'), '--operation-id', 'one')
        self.assertEqual((again['settled'], again['revision']), ('committed', first['revision']))
        self.assertIn('another input', self.load(fact('ex:Two'), '--operation-id', 'one', code=2)['error'])
        self.assertEqual(self.held('ex:Two'), (0, 0))

    def test_the_loop_of_the_source_batches(self):
        import test_ingest_loop as inputs
        work, listing = self.folder / 'work', self.folder / 'loop.jsonl'
        listing.write_text(json.dumps(dict(id='S0', path='s0.pdf', title='Title', publisher='Issuer', edition='1', url='https://example.org/', language='en', sha256=inputs.SHA)) + '\n')
        for name in ('pages', 'records'):
            (work / name).mkdir(parents=True)
        (work / 'pages/S0.jsonl').write_text(json.dumps(inputs.page('S0')) + '\n')
        with closing(sqlite3.connect(self.file)) as db, db:
            db.execute("INSERT OR IGNORE INTO kb_domain(domain_id,label) VALUES('general','General')")
        (work / 'records/S0.records.json').write_text(json.dumps(inputs.records('S0', facts=[('ex:Gear', 'rdfs:subClassOf', 'ex:Gear')])))
        (work / 'records/S0.done').touch()
        done = self.project.run('kb/ingest_loop.py', '--kb', KB, *self.project.places(), '--work', str(work), '--source-list', str(listing),
                                '--error-log', str(self.folder / 'errors.jsonl'), '--once', **loading.DRIVER)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        reply = json.loads(done.stdout.splitlines()[-1])
        self.assertEqual((reply['copy'], reply['open_writes']), ('parallel', 0), reply)
        for table in ('kb_meaning', 'src_source_passage', 'discovery_record'):
            where = "meaning_id='m-ex:Gear-S0'" if table == 'kb_meaning' else "passage_id LIKE '%S0%'" if table != 'discovery_record' else 'true'
            self.assertEqual(self.of_server(table, where), self.of_file(f'SELECT count(*) FROM {table} WHERE {where}')[0][0], table)
            self.assertGreater(self.of_server(table, where), 0, table)


class OpenWrites(ParallelCase):
    def test_a_lost_server_gets_the_write_later_with_the_same_id(self):
        self.load(fact('ex:First'))
        self.door.shut()
        lost = self.load(fact('ex:Lost'))
        self.assertEqual((lost['open_store'], lost['stores']['file']['state'], lost['stores']['server']['cause']), ('postgresql', 'committed', 'outage'))
        self.assertEqual(self.held('ex:Lost'), (1, 0))
        self.assertEqual(self.command('settle', code=1)['open'], 1)
        self.door.open()
        after = self.load(fact('ex:After'))
        self.assertEqual([row['operation_id'] for row in after['sent_now']], [lost['operation_id']])
        self.assertEqual((self.held('ex:Lost'), self.held('ex:After')), ((1, 1), (1, 1)))
        self.assertEqual(self.command('settle')['operations'], [])

    def test_a_locked_file_gets_the_write_later_with_the_same_id(self):
        with closing(sqlite3.connect(self.file, isolation_level=None)) as other:
            other.execute('BEGIN IMMEDIATE')
            reply = self.load(fact('ex:Locked'))
            self.assertEqual((reply['open_store'], reply['stores']['file']['cause']), ('sqlite', 'lock'))
            self.assertEqual(self.held('ex:Locked'), (0, 1))
            repeated = self.load(fact('ex:Locked'))
            self.assertEqual((repeated['operation_id'], repeated['settled']), (reply['operation_id'], 'open'))
            self.door.shut()
            self.assertEqual(self.load(fact('ex:Neither'), code=2)['state'], 'not_started')
            self.door.open()
        settled = self.command('settle')['operations']
        self.assertEqual([(row['operation_id'], row['state']) for row in settled], [(reply['operation_id'], 'committed')])
        self.assertEqual((self.held('ex:Locked'), self.held('ex:Neither')), ((1, 1), (0, 0)))

    def test_a_stop_at_each_write_point(self):
        for number, where in enumerate(STOPS):
            with self.subTest(where):
                name = f'ex:Stop{number}'
                self.stopped(where, fact(name))
                state = self.command('settle')['operations'][0]['state']
                self.assertEqual((state, self.held(name)), ('not_committed', (0, 0)) if number == 0 else ('committed', (1, 1)))
                self.assertEqual(self.load(fact(name))['stores']['server']['state'], 'committed')
                self.assertEqual(self.held(name), (1, 1))


class Reads(ParallelCase):
    """The file holds the records of the test base, and the server the records that these tests load."""

    def setUp(self):
        super().setUp()
        self.load(fact('ex:Both', 'A limit of the pool that both stores hold.'))

    def only_server(self, data):
        """Load records into the server collection alone, like another project of the team."""
        text = self.project.settings.read_text()
        self.project.settings.write_text(text.replace('"parallel"', '"postgresql"'))
        self.load(data)
        self.project.settings.write_text(text)

    def session(self):
        return self.project.session(**loading.DRIVER)

    def found(self, call, **more):
        """{ID: match} of each page of one search."""
        args, matches = dict(term='pool', sources=[KB], page_size=2, **more), {}
        while True:
            reply = call('search_kbs', **args)
            for match in reply['matches']:
                self.assertNotIn(match['id'], matches)
                matches[match['id']] = match
            if not reply['page']['has_more']:
                self.assertEqual(len(matches), reply['page']['total'])
                return matches, reply
            args.update(offset=reply['page']['next_offset'], snapshot=reply['page']['snapshot'])

    def fact_id(self, name, server=False):
        text = f"SELECT fact_id FROM {self.schema() + '.' if server else ''}kb_fact WHERE subject='{name}' AND predicate='ex:states'"
        return (self.sql(text) if server else self.of_file(text))[0][0]

    def test_each_record_stands_one_time_and_names_its_store(self):
        self.only_server(fact('ex:Server', 'A limit of the pool that the server holds.'))
        both, server = self.fact_id('ex:Both'), self.fact_id('ex:Server', server=True)
        file = self.of_file("SELECT fact_id FROM kb_fact WHERE subject='ex:Pool'")[0][0]
        with self.session() as call:
            for detail in ('full', 'references'):
                matches, reply = self.found(call, detail=detail)
                self.assertEqual((matches[both]['store'], matches[server]['store'], matches[file]['store']), ('both', 'server', 'file'))
                self.assertEqual([row['kb'] for row in reply['sources']], [KB])
                self.assertEqual({name: row['outcome'] for name, row in reply['sources'][0]['stores'].items()}, dict.fromkeys(('file', 'server'), 'complete_with_results'))
                self.assertNotIn('@server', json.dumps(reply))
            rows = {row['fact_id']: row['store'] for row in call('facts', kb=KB, term='pool')['result']}
            self.assertEqual((rows[both], rows[server]), ('both', 'server'))
            self.assertEqual(call('fact_record', kb=KB, id=server)['result']['store'], 'server')
            self.assertEqual(call('fact_record', kb=KB, id=file)['result']['store'], 'file')
            page = call('search_kbs', term='pool', sources=[KB], page_size=2)['page']
            self.only_server(fact('ex:Later', 'A further limit of the pool.'))
            self.assertIn('snapshot mismatch', call('search_kbs', term='pool', sources=[KB], page_size=2, offset=2, snapshot=page['snapshot']))

    def test_two_passages_of_one_fact_are_two_sources(self):
        self.only_server(fact('ex:Shared', 'A limit of the pool with two sources.', passage='psg-pool'))
        with closing(sqlite3.connect(self.file)) as db, db:
            import ontology
            ontology.load(db, fact('ex:Shared', 'A limit of the pool with two sources.', passage='psg-b'))
        ident = self.fact_id('ex:Shared')
        with self.session() as call:
            for row in (self.found(call)[0][ident], call('fact_record', kb=KB, id=ident)['result']):
                self.assertEqual((row['store'], row.get('result')), ('both', None))
                self.assertEqual(row['source_passages'], [dict(passage_id='psg-b', store='file'), dict(passage_id='psg-pool', store='server')])

    def test_another_content_gives_both_versions(self):
        ident = self.fact_id('ex:Both')
        self.change(f"UPDATE kb_fact SET valid_from='2020-01-01' WHERE fact_id='{ident}'")
        with self.session() as call:
            match = self.found(call)[0][ident]
            self.assertEqual((match['store'], match['result'], match['columns']), ('both', 'CONFLICT', ['valid_from']))
            self.assertEqual({name: row['valid_from'] for name, row in match['versions'].items()}, dict(file='2020-01-01', server=None))
            short = self.found(call, detail='references')[0][ident]
            self.assertEqual((short['result'], len({row['record_sha256'] for row in short['versions'].values()})), ('CONFLICT', 2))
            self.assertEqual(call('fact_record', kb=KB, id=ident)['result']['result'], 'CONFLICT')

    def test_the_server_computes_over_the_facts_and_rules_of_both_stores(self):
        import build
        import ontology
        with closing(ontology.open_db(self.file, 'load')) as db:
            build.write_owl2rl_statements(db)
            ontology.load_owl2rl(db)
            ontology.load(db, dict(entities=[dict(entity_id=name, kind='class') for name in ('ex:A', 'ex:B')],
                                   facts=[dict(triple=['ex:A', 'rdfs:subClassOf', 'ex:B'], object_kind='entity', passage_id='psg-pool')]))
            db.commit()
        self.only_server(dict(entities=[dict(entity_id=name, kind='class') for name in ('ex:B', 'ex:C')],
                              facts=[dict(triple=['ex:B', 'rdfs:subClassOf', 'ex:C'], object_kind='entity', passage_id='psg-pool')]))
        goal = dict(kb=KB, triple=['ex:A', 'rdfs:subClassOf', 'ex:C'])
        with self.session() as call:
            reply = call('answer_goal', **goal)
            self.assertEqual((reply['result']['status'], reply['result']['why'][0]['rule_id']), ('holds', 'owl2rl:scm-sco'))
            records = reply['stores']['records']
            premises = reply['result']['why'][0]['premises']
            self.assertEqual(sorted(store for name in premises for store, ids in records.items() if name in ids), ['file', 'server'])
            self.door.shut()
            alone = call('answer_goal', **goal)
            self.assertEqual((alone['result']['status'], alone['outcome'], alone['stores']['server']['outcome']), ('does_not_hold', 'incomplete', 'unavailable'))

    def test_a_lost_server_leaves_the_records_of_the_file_and_its_notice(self):
        self.only_server(fact('ex:Server', 'A limit of the pool that the server holds.'))
        server = self.fact_id('ex:Server', server=True)
        with self.session() as call:
            self.assertIn(server, self.found(call)[0])
            self.door.shut()
            matches, reply = self.found(call)
            self.assertNotIn(server, matches)
            self.assertEqual({row['store'] for row in matches.values()}, {'file'})
            state = reply['sources'][0]
            self.assertEqual((state['outcome'], state['stores']['server']['outcome'], state['stores']['server']['copy']['cause']), ('incomplete', 'unavailable', 'outage'))
            notice = call('facts', kb=KB, term='pool')
            self.assertEqual(notice['outcome'], 'incomplete')
            self.assertTrue(notice['server_copy']['outage']['since'])
            self.assertIn('The store server gave no answer', call('fact_record', kb=KB, id=server))
            self.door.open()
            self.assertIn(server, self.found(call)[0])

    def test_the_connection_of_a_call_serves_the_next_call(self):
        with self.session() as call:
            call('fact_record', kb=KB, id=self.fact_id('ex:Both'))
            process = "SELECT pid FROM pg_stat_activity WHERE datname=current_database() AND application_name LIKE 'engineering%' ORDER BY 1"
            first = self.sql(process)
            for _ in range(3):
                call('search_kbs', term='pool', sources=[KB], page_size=2)
            self.assertEqual((len(first), self.sql(process)), (1, first))
            self.sql(f'SELECT pg_terminate_backend({first[0][0]})')
            self.assertEqual(call('fact_record', kb=KB, id=self.fact_id('ex:Both'))['stores']['server']['outcome'], 'complete')

    def test_a_kept_connection_starts_with_the_settings_of_a_new_one(self):
        import collection_store
        import postgres_store
        with unittest.mock.patch.dict(os.environ, self.project.environment()):
            profile = collection_store.server_profile('team', collection_store.read_profiles())
            session = postgres_store.take_session(dict(profile))
            shown = lambda one: [one.run(f'SHOW {name}')[0][name] for name in ('role', 'search_path', 'statement_timeout', 'transaction_isolation')]
            before = shown(session)
            for text in (f'SET SESSION ROLE {self.writer}', 'SET SESSION search_path TO pg_catalog', "SET SESSION statement_timeout TO '7s'"):
                session.run(text)
            postgres_store.release_session(session)
            again = postgres_store.take_session(dict(profile))
            self.addCleanup(again.close)
            self.assertIs(again, session)
            self.assertEqual(shown(again), before)


if __name__ == '__main__':
    unittest.main()
