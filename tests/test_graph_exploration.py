"""Check bounded graph reads and random origins against an immutable SQLite fixture."""
from pathlib import Path
import sqlite3
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))

from catalog_search import graph_neighbors, random_graph_start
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

    def test_graph_neighbor_offset_ceiling_reports_unavailable_continuation(self):
        self.db.execute('PRAGMA query_only=OFF')
        ids=[f'EDGE-{index:05d}' for index in range(10205)]
        self.db.executemany(
            "INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition) "
            "VALUES(?,'S','definition','Edge fixture','fixture','','active','fixture')",((ident,) for ident in ids))
        self.db.executemany("INSERT INTO statement_relationship VALUES('A','edge',?,'fixture',NULL,NULL)",
                            ((ident,) for ident in ids))
        self.db.commit()
        self.db.execute('PRAGMA query_only=ON')
        page=graph_neighbors(self.databases,self.catalog,self.dispatch,records,
                             {'kb':'fixture','kind':'statement','id':'A','direction':'outgoing','limit':200,'offset':10000})
        self.assertEqual(page['page']['has_more'],False)
        self.assertIsNone(page['page']['next_offset'])
        self.assertEqual(page['outcome'],'incomplete')
        self.assertIn('offset limit reached',page['reason'])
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
        for args, message in [({'direction':'sideways'},'direction must'),({'limit':201},'limit must'),
                              ({'offset':10001},'offset must')]:
            with self.subTest(args=args), self.assertRaisesRegex(ValueError,message):
                graph_neighbors(self.databases,self.catalog,self.dispatch,records,
                                {'kb':'fixture','kind':'statement','id':'A',**args})


if __name__ == '__main__':
    unittest.main()
