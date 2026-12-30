"""Check bounded graph reads and random origins against an immutable SQLite fixture."""
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import os
from unittest.mock import patch
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))

from catalog_search import IMPACT_DEFAULT, graph_neighbors, impact, random_graph_start
from collection_store import open_collection
from mcp_catalog import records


class GraphExplorationTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.db.executescript((ROOT / 'kb/schema.sql').read_text())
        self.db.execute("INSERT INTO source_document VALUES('D','Fixture','Graph fixture',NULL,NULL)")
        self.db.execute("INSERT INTO document_edition VALUES('E','D','1','fixture','urn:graph',NULL,NULL)")
        self.db.execute("INSERT INTO document_section VALUES('S','E','1',NULL,NULL)")
        self.db.executemany(
            "INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition) "
            "VALUES(?,'S','definition',?,'fixture','','active','fixture')",
            [('A','Origin record'),('B','Neighbor record'),('C','Other record')])
        self.db.execute("INSERT INTO statement_relationship VALUES('A','depends_on','B','fixture',NULL,NULL)")
        self.db.execute("INSERT INTO statement_relationship VALUES('A','uses','C','fixture',NULL,NULL)")
        self.db.execute("INSERT INTO subject VALUES('SUBJECT','Fixture subject',NULL,NULL,NULL)")
        self.db.execute("INSERT INTO statement_subject VALUES('B','SUBJECT',NULL,NULL)")
        self.db.commit()
        self.db.execute('PRAGMA query_only=ON')
        self.catalog = {'fixture': {'tools':['statements','statement_source']}}
        self.databases = {'fixture':self.db}

    def tearDown(self):
        self.db.close()

    def dispatch(self, databases, name, args):
        return {'result':records(self.db, name, args)}

    def test_graph_neighbors_read_both_directions_without_writes_or_held_transactions(self):
        outgoing = graph_neighbors(self.databases, self.catalog, self.dispatch, records,
                                   {'kb':'fixture','kind':'statement','id':'A','direction':'outgoing'})
        self.assertEqual([(edge['relation'],edge['target'][2]) for edge in outgoing['links']],
                         [('depends_on','B'),('uses','C')])
        incoming = graph_neighbors(self.databases, self.catalog, self.dispatch, records,
                                   {'kb':'fixture','kind':'statement','id':'B','direction':'incoming'})
        self.assertEqual([(edge['source'][2],edge['relation'],edge['target'][2])
                          for edge in incoming['links']], [('A','depends_on','B')])
        self.assertEqual([row['id'] for row in incoming['neighbors']], ['A'])
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.db.execute('SELECT count(*) FROM statement_relationship').fetchone()[0], 2)

    def test_graph_neighbor_limit_caps_edges_and_nodes(self):
        result=graph_neighbors(self.databases,self.catalog,self.dispatch,records,
                               {'kb':'fixture','kind':'statement','id':'A','direction':'outgoing','limit':1})
        self.assertLessEqual(len(result['links']),1)
        self.assertLessEqual(len(result['neighbors']),1)

    def test_graph_neighbor_pages_interleave_and_continue_both_directions(self):
        self.db.execute('PRAGMA query_only=OFF')
        out_ids=['OUT-00','out-01','OUT-02','OUT-03','OUT-04']
        in_ids=['IN-00','in-01','IN-02','IN-03','IN-04']
        statements=[(ident,f'Outgoing {index}') for index,ident in enumerate(out_ids)] + \
                   [(ident,f'Incoming {index}') for index,ident in enumerate(in_ids)]
        self.db.executemany(
            "INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition) "
            "VALUES(?,'S','definition',?,'fixture','','active','fixture')",statements)
        self.db.executemany("INSERT INTO statement_relationship VALUES('A','outgoing',?,'fixture',NULL,NULL)",
                            [(ident,) for ident in out_ids])
        self.db.executemany("INSERT INTO statement_relationship VALUES(?,'incoming','A','fixture',NULL,NULL)",
                            [(ident,) for ident in in_ids])
        self.db.commit()
        self.db.execute('PRAGMA query_only=ON')
        pages=[];offset=0
        while True:
            page=graph_neighbors(self.databases,self.catalog,self.dispatch,records,
                                 {'kb':'fixture','kind':'statement','id':'A','direction':'both','limit':2,'offset':offset})
            pages.append(page)
            if not page['page']['has_more']:
                break
            self.assertEqual(page['outcome'],'incomplete')
            offset=page['page']['next_offset']
        first=[edge for edge in pages[0]['links']]
        self.assertEqual({edge['source'][2]=='A' for edge in first},{True,False})
        flattened=[(edge['source'][2],edge['relation'],edge['target'][2])
                   for page in pages for edge in page['links']]
        expected={('A','outgoing',ident) for ident in out_ids} | \
                 {(ident,'incoming','A') for ident in in_ids} | \
                 {('A','depends_on','B'),('A','uses','C')}
        self.assertEqual(set(flattened),expected)
        self.assertEqual(len(flattened),len(expected))
        self.assertEqual(pages[-1]['outcome'],'complete')
        self.assertFalse(self.db.in_transaction)

    def test_graph_neighbor_pages_reach_the_last_of_many_links(self):
        self.db.execute('PRAGMA query_only=OFF')
        ids=[f'EDGE-{index:05d}' for index in range(10205)]
        self.db.executemany(
            "INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition) "
            "VALUES(?,'S','definition','Edge fixture','fixture','','active','fixture')",((ident,) for ident in ids))
        self.db.executemany("INSERT INTO statement_relationship VALUES('A','edge',?,'fixture',NULL,NULL)",
                            ((ident,) for ident in ids))
        self.db.commit()
        self.db.execute('PRAGMA query_only=ON')
        seen=[];offset=9800
        while offset is not None:
            page=graph_neighbors(self.databases,self.catalog,self.dispatch,records,
                                 {'kb':'fixture','kind':'statement','id':'A','direction':'outgoing','limit':200,'offset':offset})
            self.assertEqual(page['page']['total'],10207)
            seen+=[link['target'][2] for link in page['links']]
            offset=page['page']['next_offset']
        self.assertEqual((len(seen),len(set(seen)),ids[-1] in seen),(407,407,True))
        self.assertEqual(page['outcome'],'complete')
        self.assertFalse(self.db.in_transaction)

    def test_random_start_filters_source_kind_and_subject(self):
        result = random_graph_start(self.databases, self.catalog, self.dispatch, records,
                                    {'sources':['fixture'],'kinds':['statement'],'subject':'SUBJECT'})
        self.assertEqual(result['outcome'],'complete_with_results')
        self.assertEqual((result['selected']['kb'],result['selected']['kind'],result['selected']['id']),
                         ('fixture','statement','B'))
        empty = random_graph_start(self.databases, self.catalog, self.dispatch, records,
                                   {'sources':['fixture'],'kinds':['statement'],'subject':'MISSING'})
        self.assertEqual(empty, {'outcome':'complete_no_match','selected':None})
        self.assertFalse(self.db.in_transaction)

    def test_graph_neighbor_limits_and_direction_are_validated(self):
        for args, message in [({'direction':'sideways'},'direction must'),({'limit':-1},'limit must'),
                              ({'offset':-1},'offset must')]:
            with self.subTest(args=args), self.assertRaisesRegex(ValueError,message):
                graph_neighbors(self.databases,self.catalog,self.dispatch,records,
                                {'kb':'fixture','kind':'statement','id':'A',**args})
        whole = graph_neighbors(self.databases,self.catalog,self.dispatch,records,
                                {'kb':'fixture','kind':'statement','id':'A','limit':0})
        self.assertEqual((whole['page']['limit'], whole['page']['next_offset']), (0, None))


class ImpactTests(unittest.TestCase):
    """Records A, B and C, where B cites A and C cites B, plus one passage, fact chain."""

    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.db.executescript((ROOT / 'kb/schema.sql').read_text())
        self.db.executescript((ROOT / 'kb/ontology.sql').read_text())
        self.db.execute("INSERT INTO source_document VALUES('D','Fixture','Impact fixture',NULL,NULL)")
        self.db.execute("INSERT INTO document_edition VALUES('E','D','1','fixture','urn:impact',NULL,NULL)")
        self.db.execute("INSERT INTO document_section VALUES('S','E','1',NULL,NULL)")
        self.db.executemany(
            "INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition) "
            "VALUES(?,'S','definition',?,'fixture','','active','fixture')",
            [('A','Changed record'),('B','Record that cites A'),('C','Record that cites B'),('U','Record that uses A'),
             ('ST','Statement of the passage')])
        self.db.executemany("INSERT INTO statement_relationship VALUES(?,?,?,'fixture',NULL,NULL)",
                            [('B','depends_on','A'),('C','depends_on','B'),('U','uses','A')])
        self.db.execute("INSERT INTO src_source_passage(passage_id,section_id,statement_id,ordinal,locator) "
                        "VALUES('P','S','ST',1,'page 1')")
        self.db.execute("INSERT INTO kb_reasoning_run(run_id,as_of,rule_digest) VALUES('R','2026-01-01','digest')")
        self.db.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,origin,passage_id,valid_until) "
                        "VALUES('F','x:a','x:p','x:b','asserted','P','2000-01-01')")
        self.db.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,origin,run_id) "
                        "VALUES('G','x:a','x:q','x:b','derived','R')")
        self.db.execute("INSERT INTO kb_fact_trace(fact_id,rule_id,version,run_id,round) VALUES('G','rule',1,'R',1)")
        self.db.execute("INSERT INTO kb_fact_premise(fact_id,position,premise_fact_id) VALUES('G',1,'F')")
        self.db.commit()
        self.db.execute('PRAGMA query_only=ON')
        self.catalog = {'fixture': {'tools':['statements','statement_source','passages','passage_source','facts']}}
        self.databases = {'fixture':self.db}
        self.changes = self.db.total_changes

    def tearDown(self):
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.db.total_changes, self.changes)
        self.db.close()

    def dispatch(self, databases, name, args):
        return {'result':records(self.db, name, args)}

    def impact(self, **args):
        options = {key: args.pop(key) for key in ('max_nodes', 'max_edges') if key in args}
        return impact(self.databases, self.catalog, self.dispatch, records,
                      {'kb':'fixture','kind':'statement','id':'A',**args}, **options)

    def test_private_frontier_limits_forward_reverse_and_selected_paths(self):
        from harness.state import Store

        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        home = Path(temporary.name).resolve()
        env = patch.dict(os.environ, XDG_STATE_HOME=str(home / 'state'))
        self.addCleanup(env.stop)
        env.start()
        self.db.execute('PRAGMA query_only=OFF')
        self.db.executemany(
            "INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition)"
            " VALUES(?,'S','definition','fixture','fixture','','active','fixture')",
            [(f'Z{index:03d}',) for index in range(518)])
        expected = ['B', 'U', *[f'Z{index:03d}' for index in range(518)]]
        self.db.executemany("INSERT INTO statement_relationship VALUES(?,'uses','A','fixture',NULL,NULL)",
                            [(ident,) for ident in expected if ident != 'U'])
        self.db.executemany("INSERT INTO statement_relationship VALUES(?,'uses',?,'fixture',NULL,NULL)",
                            [('C', 'B'), ('C', 'U'), ('A', 'C')])
        self.db.commit()
        self.db.execute('PRAGMA query_only=ON')
        self.changes = self.db.total_changes
        store = Store(home, session='knowledge-graph')
        base = dict(kb='fixture', kind='statement', id='A', relations=['uses'], frontier=True,
                    direction='reverse', depth=1, work=1100, reply_bytes=2_000_000, milliseconds=8_000)

        def search(args):
            args = {key: value for key, value in args.items() if key != 'operation_version'}
            return impact(self.databases, self.catalog, self.dispatch, records, args, cursor_store=store)

        for field, reason, bounds in (('nodes', 'node-page', (199, 200, 201)),
                                      ('limit', 'edge-page', (499, 500, 501))):
            for bound in bounds:
                with self.subTest(budget=field, boundary=bound):
                    query = dict(base, limit=521)
                    query[field] = bound
                    seen = []
                    while query:
                        page = search(query)
                        if not seen:
                            self.assertEqual((page['limit_reason'], len(page['edges'])), (reason, bound))
                        seen.extend(edge['source'][2] for edge in page['edges'])
                        query = page.get('next', {}).get('arguments')
                    self.assertEqual(seen, expected)
        forward = search(dict(base, direction='forward', limit=4))
        self.assertEqual([(edge['source'][2], edge['target'][2]) for edge in forward['edges']], [('A', 'C')])
        query = dict(base, depth=3, limit=525, path_targets=['C'], path_work=2, work=2_000)
        by_path = {}
        for _ in range(15):
            page = search(query)
            for segment in page['paths']:
                chain = by_path.setdefault(segment['id'], [])
                self.assertEqual(segment['edge_offset'], len(chain))
                chain.extend(segment['edges'])
            query = page.get('next', {}).get('arguments')
            if not query:
                break
        self.assertFalse(query)
        self.assertEqual({tuple(edge['source'][2] for edge in chain) for chain in by_path.values()},
                         {('B', 'C'), ('U', 'C')})

    def ids(self, result):
        return [(row['id'], row['depth']) for row in result['dependents']]

    def test_private_forward_fact_links_continue_across_proof_kinds(self):
        from harness.state import Store

        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, XDG_STATE_HOME=folder):
            store = Store(Path(folder), session='forward-proof')
            query = dict(kb='fixture', kind='fact', id='G', direction='forward', frontier=True,
                         relations=['proof-premise-N', 'asserted-passage'], limit=1)
            links = []
            while query:
                args = {key: value for key, value in query.items() if key != 'operation_version'}
                result = impact(self.databases, self.catalog, self.dispatch, records, args, cursor_store=store)
                links.extend((row['source'][2], row['relation'], row['target'][2]) for row in result['edges'])
                query = result.get('next', {}).get('arguments')
            self.assertEqual(links, [('G', 'proof-premise-1', 'F'), ('F', 'asserted-passage', 'P')])

    def test_depth_one_gives_b_and_reports_the_depth_limit(self):
        result = self.impact(relations=['depends_on'], depth=1)
        self.assertEqual(self.ids(result), [('B', 1)])
        self.assertEqual(result['outcome'], 'incomplete')
        self.assertIn('depth limit', result['reasons'])

    def test_no_depth_gives_b_and_c_with_one_path(self):
        result = self.impact(relations=['depends_on'])
        self.assertEqual(self.ids(result), [('B', 1), ('C', 2)])
        self.assertEqual(result['outcome'], 'complete')
        path = result['dependents'][1]['path']
        self.assertEqual([(link['source'][2], link['relation'], link['target'][2]) for link in path],
                         [('B', 'depends_on', 'A'), ('C', 'depends_on', 'B')])
        self.assertEqual(result['relations'], ['depends_on'])

    def test_depth_without_further_dependent_is_complete(self):
        result = self.impact(relations=['depends_on'], depth=2)
        self.assertEqual(self.ids(result), [('B', 1), ('C', 2)])
        self.assertEqual(result['outcome'], 'complete')

    def test_cycle_ends_and_lists_each_record_once(self):
        self.db.execute('PRAGMA query_only=OFF')
        self.db.execute("INSERT INTO statement_relationship VALUES('A','depends_on','C','fixture',NULL,NULL)")
        self.db.commit()
        self.db.execute('PRAGMA query_only=ON')
        self.changes = self.db.total_changes
        result = self.impact(relations=['depends_on'])
        self.assertEqual(self.ids(result), [('B', 1), ('C', 2)])
        self.assertEqual(result['outcome'], 'complete')

    def test_node_limit_gives_incomplete(self):
        result = self.impact(relations=['depends_on'], max_nodes=1)
        self.assertEqual(self.ids(result), [('B', 1)])
        self.assertEqual(result['outcome'], 'incomplete')
        self.assertIn('node limit of 1 reached', result['reasons'])

    def test_edge_limit_gives_incomplete(self):
        result = self.impact(relations=['depends_on'], max_edges=1)
        self.assertEqual(self.ids(result), [('B', 1)])
        self.assertIn('edge limit of 1 reached', result['reasons'])

    def test_link_filter_leaves_out_a_dependent_of_another_link(self):
        self.assertNotIn('U', [row['id'] for row in self.impact(relations=['depends_on'])['dependents']])
        both = self.impact(relations=['depends_on', 'uses'])
        self.assertEqual(self.ids(both), [('B', 1), ('U', 1), ('C', 2)])
        self.assertEqual(both['relations'], ['depends_on', 'uses'])

    def test_replay_and_snapshot_require_same_query_and_database(self):
        default = self.impact()
        self.assertNotIn('relations', default['request'])
        self.assertEqual(self.impact(**default['request'])['total'], 0)
        first = self.impact(relations=['depends_on', 'uses'], limit=1)
        self.assertEqual(self.impact(**first['request'])['total'], 3)
        args = dict(first['request'], offset=1)
        with self.assertRaisesRegex(ValueError, 'restart'):
            self.impact(**args)
        args['snapshot'] = first['page']['snapshot']
        self.assertEqual(self.ids(self.impact(**args)), [('U', 1)])
        with self.assertRaisesRegex(ValueError, 'restart'):
            self.impact(**dict(args, relations=['depends_on']))
        self.write(("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,"
                    "limits,status,acquisition) VALUES('AB','S','definition','new','fixture','','active','fixture')", ()),
                   ("INSERT INTO statement_relationship VALUES('AB','uses','A','fixture',NULL,NULL)", ()))
        with self.assertRaisesRegex(ValueError, 'restart'):
            self.impact(**args)

    def test_stream_bounds_and_edge_limit(self):
        # Without the function of the views, each read of the table list of a database in memory reads every view again.
        self.db.create_function('as_of_date', 0, lambda: None, deterministic=True)
        self.write(*[("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,"
                      "limits,status,acquisition) VALUES(?,'S','definition','wide','fixture','','active','fixture')",
                      (f'X{i:05}',)) for i in range(2500)],
                   *[("INSERT INTO statement_relationship VALUES(?,'uses','C','fixture',NULL,NULL)", (f'X{i:05}',))
                     for i in range(2500)])
        reads = 0

        def count(cursor, row):
            nonlocal reads
            if tuple(column[0] for column in cursor.description) == ('ident', 'revision', 'variant') and row[2] == 'uses':
                reads += 1
            return sqlite3.Row(cursor, row)
        self.db.row_factory = count
        wide = self.impact(id='C', relations=['uses'], limit=200)
        self.assertEqual((wide['total'], wide['page']['next_offset']), (2500, 200))
        self.assertTrue(wide['total_complete'])
        seen = []
        while wide['page']['next_offset']:
            seen += self.ids(wide)
            wide = self.impact(id='C', relations=['uses'], limit=200, offset=wide['page']['next_offset'],
                               snapshot=wide['page']['snapshot'])
        self.assertEqual(len(set(seen + self.ids(wide))), 2500)
        self.assertEqual(wide['outcome'], 'complete')
        reads = 0
        self.assertEqual(self.impact(id='C', relations=['uses'], max_nodes=200)['total'], 200)
        self.assertEqual(reads, 201)
        self.assertEqual(self.impact(relations=['depends_on'], max_nodes=2)['outcome'], 'complete')
        self.write(("INSERT INTO statement_relationship VALUES('B','uses','A','fixture',NULL,NULL)", ()))
        self.assertEqual(self.impact(relations=['depends_on','uses'], max_edges=4)['total'], 3)
        self.assertIn('edge limit of 3 reached',
                      self.impact(relations=['depends_on','uses'], max_edges=3)['reasons'])

    def test_fact_boundary_and_public_link_status(self):
        self.db.execute('PRAGMA trusted_schema=OFF')
        for day, expired, status in [('1999-12-31',False,'verified'), ('2000-01-01',True,'unrecognised_status'),
                                     ('2000-01-02',True,None)]:
            self.write(("UPDATE kb_fact SET annotations=json_object('verification_status',?) WHERE fact_id='F'",
                        (status,)))
            result = impact(self.databases, self.catalog, self.dispatch, records,
                            dict(kb='fixture', kind='passage', id='P', relations=['asserted-passage']), today=day)
            row = result['dependents'][0]
            self.assertEqual('valid_until_passed' in row, expired)
            self.assertEqual(row['path'][0].get('verification_status'), 'verified' if status == 'verified' else None)

    def test_second_page_starts_at_next_offset(self):
        first = self.impact(relations=['depends_on'], limit=1)
        self.assertEqual(self.ids(first), [('B', 1)])
        self.assertEqual(first['page']['next_offset'], 1)
        self.assertEqual(first['outcome'], 'incomplete')
        second = self.impact(relations=['depends_on'], limit=1, offset=first['page']['next_offset'],
                             snapshot=first['page']['snapshot'])
        self.assertEqual(self.ids(second), [('C', 2)])
        self.assertIsNone(second['page']['next_offset'])
        self.assertEqual(second['outcome'], 'complete')

    def test_unknown_link_name_names_the_accepted_names(self):
        with self.assertRaisesRegex(ValueError, 'unknown link names cites; accepted names: .*depends_on'):
            self.impact(relations=['cites'])

    def test_private_record_and_invalid_depth_are_refused(self):
        with self.assertRaisesRegex(ValueError, 'private-impact'):
            self.impact(kind='private')
        with self.assertRaisesRegex(ValueError, 'depth must'):
            self.impact(depth=0)

    def test_default_set_follows_evidence_links_and_no_statement_predicate(self):
        self.assertEqual(self.impact()['dependents'], [])
        result = self.impact(id='ST')
        self.assertEqual(result['relations'], sorted(IMPACT_DEFAULT))
        self.assertFalse(result['statement_predicates'])
        rows = {row['id']: row for row in result['dependents']}
        self.assertEqual(self.ids(result), [('P', 1), ('F', 2), ('G', 2)])
        self.assertEqual(rows['F']['path'][-1]['relation'], 'asserted-passage')
        self.assertEqual(rows['F']['path'][-1]['origin'], 'asserted')
        # The request gives no date: the reply gives the end date and compares it with no other date.
        self.assertIsNone(result['as_of'])
        self.assertEqual(rows['F']['valid_until'], '2000-01-01')
        self.assertEqual((result['validity'], [row['id'] for row in result['dated']]), ('NO_DATE_IN_QUESTION', ['F']))
        self.assertIn('F until 2000-01-01', result['dated_text'])
        self.assertEqual(rows['G']['path'][-1]['relation'], 'inferred_support')
        self.assertFalse({'valid_until', 'valid_until_passed'} & rows['G'].keys())
        dated = self.impact(id='ST', as_of='2026-01-01')
        self.assertNotIn('dated', dated)
        self.assertEqual({row['id']: row.get('valid_until_passed') for row in dated['dependents']},
                         {'P': None, 'F': '2000-01-01', 'G': None})

    def test_a_compact_page_gives_the_dates_of_its_dependents(self):
        row = ("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,origin,passage_id,valid_until) "
               "VALUES(?,'x:s','x:p',?,'entity','asserted','P',?)")
        self.write(*[(row, (f'N{number:04}', f'x:o{number}', '2001-01-01' if number else None)) for number in range(90)])
        whole = self.impact(kind='passage', id='P', relations=['asserted-passage'], limit=0)
        for limit in (80, 0):
            seen, more = [], {}
            while True:
                reply = self.impact(kind='passage', id='P', relations=['asserted-passage'], detail='references', limit=limit,
                                    reply_bytes=30000, **more)
                shown = [item['id'] for item in reply['dependents']]
                self.assertTrue(shown, reply.get('diagnostic'))
                self.assertEqual([item['id'] for item in reply['dated']], [name for name in shown if name != 'N0000'])
                seen += shown
                if not reply['page']['has_more']:
                    break
                more = dict(offset=reply['page']['next_offset'], snapshot=reply['page']['snapshot'])
            self.assertEqual(seen, [item['id'] for item in whole['dependents']])

    def test_missing_media_and_completeness_keep_independent_facts(self):
        result = self.impact(kind='passage', id='P', relations=['media-source-passage','asserted-passage'])
        self.assertEqual(self.ids(result), [('F',1)])
        self.assertEqual(result['outcome'], 'incomplete')
        self.assertIn('media_reference unavailable', result['reasons'])
        self.assertNotIn('media-source-passage',result['scope']['passage'])
        self.write(('DROP TABLE kb_meaning', ()))
        result = self.impact(kind='fact', id='F')
        self.assertIn('completeness check failed',result['reasons'])
        self.assertEqual(self.ids(result), [('G',1)])
        self.assertEqual(result['dependents'][0]['incomplete'][0]['missing'],'completeness check')

    def test_a_further_passage_of_a_fact_reaches_the_fact(self):
        self.write(("INSERT INTO src_source_passage(passage_id,section_id,ordinal,locator) VALUES('P2','S',2,'page 2'),"
                    "('P3','S',3,'page 3')", ()),
                   ("INSERT INTO src_fact_passage(fact_id,passage_id,status,support_key) VALUES('F','P2','active',''),"
                    "('F','P2','active','later'),('F','P3','withdrawn','')", ()))
        for detail in ('full', 'references'):
            result = self.impact(kind='passage', id='P2', detail=detail)
            self.assertEqual(self.ids(result), [('F', 1), ('G', 2)])
            self.assertEqual(result['dependents'][0]['path'][0]['relation'], 'asserted-passage')
        self.assertEqual(self.ids(self.impact(kind='passage', id='P')), [('F', 1), ('G', 1)])
        self.assertEqual(self.impact(kind='passage', id='P3')['total'], 0)       # the correction ended this support
        near = graph_neighbors(self.databases, self.catalog, self.dispatch, records,
                               {'kb': 'fixture', 'kind': 'passage', 'id': 'P2', 'direction': 'incoming'})
        self.assertEqual([row['id'] for row in near['neighbors']], ['F'])
        near = graph_neighbors(self.databases, self.catalog, self.dispatch, records,
                               {'kb': 'fixture', 'kind': 'fact', 'id': 'F', 'direction': 'outgoing'})
        self.assertEqual({row['id'] for row in near['neighbors']}, {'P', 'P2'})
        self.write(('DROP TABLE src_fact_passage', ()))        # a file of an earlier version
        self.assertEqual(self.ids(self.impact(kind='passage', id='P', relations=['asserted-passage'])), [('F', 1)])

    def test_premise_link_reaches_the_derived_fact(self):
        result = impact(self.databases, self.catalog, self.dispatch, records,
                        {'kb':'fixture','kind':'fact','id':'F'})
        self.assertEqual(self.ids(result), [('G', 1)])
        self.assertEqual(result['dependents'][0]['path'][0]['relation'], 'proof-premise-1')

    def test_dependent_of_an_incomplete_record_carries_the_mark_of_the_missing_part(self):
        self.db.execute('PRAGMA query_only=OFF')
        self.db.execute('PRAGMA trusted_schema=OFF')
        self.db.execute('DROP VIEW marked_meaning')
        self.db.execute("INSERT INTO kb_domain(domain_id,label) VALUES('d','fixture')")
        self.db.executemany("INSERT INTO kb_entity(entity_id,kind) VALUES(?,'concept')",
                            [('x:a',), ('obo:IAO_0000123',)])
        self.db.execute("INSERT INTO kb_meaning(meaning_id,entity_id,domain_id,definition,authority,passage_id,"
                        "definition_mark) VALUES('M','x:a','d','','domain_passage','P','obo:IAO_0000123')")
        self.db.commit()
        self.db.execute('PRAGMA query_only=ON')
        self.changes = self.db.total_changes
        result = impact(self.databases, self.catalog, self.dispatch, records,
                        {'kb':'fixture','kind':'fact','id':'F'}, today='2026-12-20')
        marks = result['dependents'][0]['incomplete']
        self.assertEqual({(mark['premise_fact_id'], mark['missing'], mark['meaning_id'], mark['mark']) for mark in marks},
                         {('F', 'definition', 'M', 'obo:IAO_0000123'), ('G', 'definition', 'M', 'obo:IAO_0000123')})
        again = impact(self.databases, self.catalog, self.dispatch, records,
                       {'kb':'fixture','kind':'fact','id':'F'}, today='2026-12-20')
        self.assertEqual(again['dependents'][0]['incomplete'], marks)

    def stored_impact(self, **args):
        """The reply of impact on a file, with the connection that the server opens."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder).resolve() / 'fixture.sqlite3'
            self.db.commit()
            with closing(sqlite3.connect(path)) as target:
                self.db.backup(target)
            with closing(open_collection(path)) as db:
                return impact({'fixture': db}, self.catalog, lambda _, name, given: {'result': records(db, name, given)}, records,
                              {'kb': 'fixture', 'kind': 'passage', 'id': 'P', **args})

    def test_impact_of_a_passage_answers_on_the_connection_of_the_server(self):
        self.write(("INSERT INTO src_source_passage(passage_id,section_id,statement_id,ordinal,locator) "
                    "VALUES('RP','S','ST',2,'page 2')", ()),
                   ("INSERT INTO src_source_passage(passage_id,section_id,statement_id,ordinal,locator) "
                    "VALUES('NP','S','ST',3,'page 3')", ()),
                   ("INSERT INTO kb_inference_rule(rule_id,version,kind,condition,action,body_sql,passage_id) "
                    "VALUES('rule',1,'kb','x','y','SELECT 1','RP')", ()),
                   ("INSERT INTO kb_reasoning_run(run_id,as_of,rule_digest) VALUES('R2','2026-01-02','digest')", ()),
                   ("INSERT INTO kb_fact(fact_id,subject,predicate,object,origin,run_id) "
                    "VALUES('K','x:a','x:r','x:b','derived','R')", ()),
                   ("INSERT INTO kb_fact_trace(fact_id,rule_id,version,run_id,round) VALUES('K','other',1,'R',2)", ()),
                   ("INSERT INTO kb_fact_premise(fact_id,position,premise_fact_id) VALUES('K',1,'G')", ()))
        for day in ({}, {'as_of': '2026-01-01'}, {'as_of': '1999-01-01'}):
            with self.subTest(day=day):
                premise = self.stored_impact(relations=['inferred_support'], **day)
                self.assertEqual((self.ids(premise), premise['outcome']), ([('G', 1), ('K', 1)], 'complete'))
                self.assertEqual({row['path'][0]['relation'] for row in premise['dependents']}, {'inferred_support'})
                rule = self.stored_impact(id='RP', **day)
                self.assertEqual([row['id'] for row in rule['dependents']], ['G', 'K'])
        self.assertEqual(self.stored_impact(id='NP')['dependents'], [])
        statement = self.stored_impact(kind='statement', id='ST')
        self.assertEqual({row['id'] for row in statement['dependents']}, {'P', 'RP', 'NP', 'F', 'G', 'K'})

    def test_date_of_an_impact_query_names_the_argument(self):
        for value in ('yesterday', '2026-13-01', ''):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, f'^as_of must be a date in the form YYYY-MM-DD.* gives {value!r}$'):
                self.impact(as_of=value)

    def write(self, *statements):
        self.db.execute('PRAGMA query_only=OFF')
        for sql, params in statements:
            self.db.execute(sql, params)
        self.db.commit()
        self.db.execute('PRAGMA query_only=ON')
        self.changes = self.db.total_changes

    def test_rows_of_an_unselected_predicate_leave_the_depth_limit_check_exact(self):
        self.write(*[("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,"
                      "status,acquisition) VALUES(?,'S','definition','Related record','fixture','','active','fixture')",
                      (ident,)) for ident in ('AA', 'AB', 'AC')],
                   *[("INSERT INTO statement_relationship VALUES(?,'related_to','B','fixture',NULL,NULL)", (ident,))
                     for ident in ('AA', 'AB', 'AC')])
        result = self.impact(relations=['depends_on'], depth=1)
        self.assertEqual(self.ids(result), [('B', 1)])
        self.assertEqual(result['outcome'], 'incomplete')
        self.assertIn('depth limit', result['reasons'])
        full = self.impact(relations=['depends_on'], max_edges=2)
        self.assertEqual(self.ids(full), [('B', 1), ('C', 2)])
        self.assertEqual(full['outcome'], 'complete')

    def test_unconfirmed_attestation_candidate_reaches_no_limit(self):
        from fact_attestations import OCCURRENCE_PREFIX
        self.write(("INSERT INTO kb_fact(fact_id,subject,predicate,object,origin,passage_id) "
                    "VALUES('O',?,'rdf:subject','x:z','asserted','P')", (OCCURRENCE_PREFIX + 'q',)),
                   ("INSERT INTO src_source_passage(passage_id,section_id,statement_id,ordinal,locator) "
                    "VALUES('P2','S','ST',2,'page 2')", ()),
                   ("INSERT INTO kb_fact(fact_id,subject,predicate,object,origin,passage_id) "
                    "VALUES('H','x:z','x:p','x:c','asserted','P2')", ()))
        args = dict(kind='passage', id='P', relations=['asserted-passage', 'direct_attestations'])
        wide = self.impact(**args)
        self.assertEqual([row['id'] for row in wide['dependents']], ['F', 'O'])
        self.assertEqual(wide['outcome'], 'complete')
        narrow = self.impact(**args, max_nodes=2)
        self.assertEqual([row['id'] for row in narrow['dependents']], ['F', 'O'])
        self.assertEqual(narrow['outcome'], 'complete')


class ImpactResourceTests(unittest.TestCase):
    """Resource T in two revisions, with one resource_link row to revision 2 for each link of the default set."""

    LINKS = (('DEP', 'depends_on'), ('USE', 'uses'), ('VER', 'verifies'), ('APP', 'applies_to'), ('REL', 'related_to'))

    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.db.executescript((ROOT / 'kb/schema.sql').read_text())
        self.db.executescript((ROOT / 'kb/resources.sql').read_text())
        self.db.execute("INSERT INTO source_document VALUES('D','Fixture','Impact fixture',NULL,NULL)")
        self.db.execute("INSERT INTO document_edition VALUES('E','D','1','fixture','urn:impact',NULL,NULL)")
        self.db.execute("INSERT INTO document_section VALUES('S','E','1',NULL,NULL)")
        self.db.execute(
            "INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,"
            "acquisition) VALUES('ST','S','definition','Source of the resources','fixture','','active','fixture')")
        revisions = [('T', 1), ('T', 2), ('OLD', 1)] + [(ident, 3) for ident, _ in self.LINKS]
        self.db.executemany("INSERT INTO resource_revision(resource_id,revision,kind,title,scope,goal,statement_id,"
                            "content_sha256) VALUES(?,?,'protocol','Fixture','fixture','fixture','ST',?)",
                            [(ident, rev, str(rev) * 64) for ident, rev in revisions])
        self.db.executemany("INSERT INTO resource_dates(resource_id,revision,applicable_until) VALUES(?,?,?)",
                            [(ident, rev, '2000-01-01' if ident == 'DEP' else None) for ident, rev in revisions])
        self.db.executemany("INSERT INTO resource_link(resource_id,revision,relation,target_id,target_revision) "
                            "VALUES(?,3,?,'T',2)", self.LINKS)
        self.db.execute("INSERT INTO resource_link(resource_id,revision,relation,target_id,target_revision) "
                        "VALUES('OLD',1,'depends_on','T',1)")
        self.db.commit()
        self.db.execute('PRAGMA query_only=ON')
        self.catalog = {'fixture': {'tools':['statements','statement_source','discover']}}
        self.databases = {'fixture':self.db}
        self.changes = self.db.total_changes

    def tearDown(self):
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.db.total_changes, self.changes)
        self.db.close()

    def dispatch(self, databases, name, args):
        if name == 'get':
            from resource_store import get
            return {'result':get(self.db, args['id'], args.get('rev'))}
        return {'result':records(self.db, name, args)}

    def test_default_set_follows_each_resource_link_to_the_target_revision(self):
        result = impact(self.databases, self.catalog, self.dispatch, records,
                        {'kb':'fixture','kind':'resource','id':'T','rev':2}, today='2026-12-20')
        self.assertEqual(result['root']['revision'], 2)
        self.assertEqual(result['outcome'], 'complete')
        rows = {row['id']: row for row in result['dependents']}
        self.assertEqual(sorted(rows), ['APP', 'DEP', 'USE', 'VER'])
        for ident, relation in self.LINKS[:4]:
            self.assertEqual(rows[ident]['revision'], 3)
            self.assertEqual(rows[ident]['depth'], 1)
            self.assertEqual([(link['source'], link['relation'], link['target']) for link in rows[ident]['path']],
                             [(('fixture', 'resource', ident, 3), relation, ('fixture', 'resource', 'T', 2))])
        self.assertEqual(rows['DEP']['valid_until_passed'], '2000-01-01')
        self.assertNotIn('valid_until_passed', rows['USE'])

    def test_private_forward_resource_links_continue_to_exact_revision(self):
        from harness.state import Store

        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, XDG_STATE_HOME=folder):
            query = dict(kb='fixture', kind='resource', id='DEP', rev=3, frontier=True, direction='forward',
                         depth=1, limit=1)
            store = Store(Path(folder), session='forward-resource')
            observed = []
            for _ in range(5):
                args = {key: value for key, value in query.items() if key != 'operation_version'}
                result = impact(self.databases, self.catalog, self.dispatch, records, args, cursor_store=store)
                observed.extend((row['relation'], row['target'][2], row['target'][3]) for row in result['edges'])
                query = result.get('next', {}).get('arguments')
                if not query:
                    break
            self.assertEqual(observed, [('source-statement', 'ST', None), ('depends_on', 'T', 2)])
            self.assertFalse(query)

    def test_resource_includes_last_day(self):
        for day, expired in [('1999-12-31',False), ('2000-01-01',False), ('2000-01-02',True)]:
            result = impact(self.databases, self.catalog, self.dispatch, records,
                            dict(kb='fixture', kind='resource', id='T', rev=2), today=day)
            row = next(item for item in result['dependents'] if item['id'] == 'DEP')
            self.assertEqual('valid_until_passed' in row, expired)

    def test_first_revision_and_selected_relation(self):
        first = impact(self.databases, self.catalog, self.dispatch, records,
                       {'kb':'fixture','kind':'resource','id':'T','rev':1})
        self.assertEqual([(row['id'], row['revision']) for row in first['dependents']], [('OLD', 1)])
        related = impact(self.databases, self.catalog, self.dispatch, records,
                         {'kb':'fixture','kind':'resource','id':'T','rev':2,'relations':['related_to']})
        self.assertEqual([(row['id'], row['revision']) for row in related['dependents']], [('REL', 3)])


if __name__ == '__main__':
    unittest.main()
