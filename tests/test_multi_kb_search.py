"""Exercise complete multi-source results and exact cross-source links."""
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'kb'),str(ROOT/'tools/kb-identity')]
from mcp_catalog import catalog_dispatch, records
from resources import query
from resource_private import SCHEMA
from test_engineering_consolidation import fixture
from test_mcp_catalog import client


class MultiSourceTests(unittest.TestCase):
    def test_nasa_link_expansion_follows_both_pinned_revisions(self):
        with client('mcp') as send:
            response = send('tools/call', {
                'name': 'search_kbs',
                'arguments': {'sources': ['engineering'], 'term': 'R-SEH-VERIFY-READY', 'access': 'local', 'mode': 'auto'},
            })
        self.assertFalse(response['isError'])
        result = response['structuredContent']['result']
        self.assertEqual(result['outcome'], 'complete', result['links'])
        self.assertEqual(
            [(edge['source'][2:], edge['relation'], edge['target'][2:], edge['outcome'])
             for edge in result['links'] if edge['relation'] in ('depends_on', 'uses')],
            [(['R-SEH-VERIFY-READY', 1], 'depends_on', ['R-SEH-VERIFY-MATRIX', 1], 'resolved'),
             (['R-SEH-VERIFY-MATRIX', 1], 'uses', ['R-SEH-REQ-TRACE', 1], 'resolved')],
        )
        self.assertEqual(
            [(row['id'], row['revision'], row['record']['title'])
             for row in result['linked'] if row['kind'] == 'resource'],
            [('R-SEH-VERIFY-MATRIX', 1, 'Plan verification for a shall requirement'),
             ('R-SEH-REQ-TRACE', 1, 'Trace an allocated requirement to its source')],
        )

    def test_more_than_100_matches_link_cycles_and_unavailable_sources(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript((ROOT/'kb/schema.sql').read_text())
            db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('d','Fixture','Fixture')")
            db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) "
                       "VALUES('e','d','1','fixture','urn:fixture')")
            db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('s','e','§1')")
            db.executemany("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,"
                           "scope,limits,status,acquisition) VALUES(?,'s','definition','match','fixture','','active','fixture')",
                           [(f'record-{i:03}',) for i in range(125)])
            db.executemany('INSERT INTO statement_relationship(subject_id,predicate,object_id,scope) VALUES(?,?,?,?)',
                           [('record-000','related','record-001','fixture'),('record-001','related','record-000','fixture')])
            db.row_factory = sqlite3.Row
            catalog = {'visible': {'tools':['statements','statement_source']},
                       'empty': {'tools':['statements','statement_source']}, 'unavailable':{'error':'missing file'}}
            with closing(sqlite3.connect(':memory:')) as empty:
                empty.executescript((ROOT/'kb/schema.sql').read_text())
                empty.row_factory = sqlite3.Row
                databases = {'visible':db,'empty':empty}
                search = catalog_dispatch(catalog,query)
                answer = search(databases,'search_kbs',{'term':'match','sources':['visible','empty','unavailable']})
                self.assertEqual(len(answer['matches']),125)
                self.assertEqual([r['outcome'] for r in answer['sources']],
                                 ['complete_with_results','complete_no_match','unavailable'])
                self.assertEqual(len(answer['links']),2)
                self.assertEqual(answer['outcome'],'incomplete')
                self.assertEqual(len(records(db,'statements',{'term':'match','limit':111})),111)
                default = search(databases,'search_kbs',{'term':'record-000'})
                self.assertEqual(default['requested'],[])
                self.assertEqual(default['selected'],list(catalog))
                self.assertEqual(default['linked'][0]['id'],'record-001')

    def test_private_typed_link_retrieves_unselected_resource(self):
        with closing(sqlite3.connect(':memory:',isolation_level=None)) as resources, closing(
                sqlite3.connect(':memory:')) as private:
            fixture(resources)
            resources.row_factory = sqlite3.Row
            private.executescript(SCHEMA)
            private.execute("INSERT INTO private_record(record_id,revision,access_scope,kind,content) "
                            "VALUES('note',1,'PROJECT','decision','private needle')")
            private.execute("INSERT INTO private_reference(record_id,revision,resource_id,resource_revision,snapshot) "
                            "VALUES('note',1,'P',1,'review')")
            private.row_factory = sqlite3.Row
            catalog = {'private-location':{'tools':['private_records']},
                       'resource-location':{'tools':['discover','get','statement_source']}}
            databases = {'private-location':private,'resource-location':resources}

            def dispatch(_, name, args):
                from mcp_catalog import private_candidates, private_records
                if name=='private_candidates':
                    return {'result':private_candidates(private,args['term'],args['limit'])}
                if name=='private_record_exact':
                    return {'result':private_records(private,{'term':args['id']})[0]}
                if name in ('get','discover'):
                    return {'result':query(resources,name,{k:v for k,v in args.items() if k!='kb'})}
                return {'result':records(resources,name,{'id':args['id']})}
            from catalog_search import search_kbs
            outcome = search_kbs(databases,catalog,dict(sources=['private-location'],term='needle'),dispatch,records)
            self.assertEqual(outcome['outcome'],'complete')
            self.assertEqual(outcome['selected'],['private-location'])
            self.assertEqual([(x['kb'],x['id']) for x in outcome['linked']],
                             [('resource-location','P'),('resource-location','resource')])
