"""Exercise the explicit FTS5 sidecar writer and bounded read-only search path."""
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'kb'))
from catalog_search import search_kbs
from mcp_catalog import catalog_dispatch, records
from mcp_catalog import CATALOG_TOOLS
from resource_mcp import tools_list, validate_arguments
from search_index import build_index, search


def make_source(path):
    db=sqlite3.connect(path)
    db.executescript((ROOT/'kb/schema.sql').read_text())
    db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('doc','Test','Test document')")
    db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) "
                "VALUES('edition','doc','1','test','urn:test')")
    db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('section','edition','1')")
    rows=[('S-1','definition','Café bearing design'),('S-2','definition','Bearing bearing bearing support'),
          ('S-3','recommendation','Thermal analysis procedure')]
    db.executemany("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition) "
                   "VALUES(?,'section',?,?,'test','','active','fixture')",rows)
    db.execute("INSERT INTO term_alias(label,language,statement_id,source_section_id) VALUES('palier','fr','S-1','section')")
    db.execute("INSERT INTO term_alias(label,language,statement_id,source_section_id) VALUES('roulement','fr','S-2','section')")
    db.execute('CREATE TABLE src_source_passage(passage_id TEXT,statement_id TEXT,locator TEXT,summary TEXT)')
    db.execute("INSERT INTO src_source_passage VALUES('P-1','S-1','§1','Café bearing maintenance')")
    db.execute('CREATE TABLE kb_fact(fact_id TEXT,subject TEXT,predicate TEXT,object TEXT,language TEXT)')
    db.execute("INSERT INTO kb_fact VALUES('F-1','urn:part:seal','urn:hasLabel','café bearing seal','fr')")
    db.execute('CREATE TABLE resource_revision(resource_id TEXT,revision INTEGER,title TEXT,goal TEXT,scope TEXT,kind TEXT,statement_id TEXT)')
    db.execute("INSERT INTO resource_revision VALUES('R-1',1,'Bearing procedure','Design bearing seal','fixture','procedure','S-2')")
    db.commit();db.close()


class SearchIndexTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.db_path=self.root/'source.sqlite3'
        make_source(self.db_path)
        self.cache=self.root/'cache'
        self.env=patch.dict(os.environ,XDG_CACHE_HOME=str(self.cache),PYTHONDONTWRITEBYTECODE='1')
        self.env.start()
        build_index(self.db_path)
        self.db=sqlite3.connect(self.db_path.as_uri()+'?mode=ro',uri=True)
        self.db.row_factory=sqlite3.Row
        self.db.execute('PRAGMA query_only=ON')

    def tearDown(self):
        self.db.close();self.env.stop();self.tmp.cleanup()

    def test_phrase_prefix_substring_wildcard_alias_and_identifier(self):
        for mode,term,expected in (
            ('phrase','"bearing design"','S-1'),('prefix','bear','S-1'),
            ('substring','afé bear','S-1'),('wildcard','bear* des?gn','S-1'),
            ('exact','palier','S-1'),('exact','S-2','S-2'),('exact','roulement','R-1')):
            rows,state=search(self.db,'fixture',dict(term=term,mode=mode,page_size=10))
            self.assertEqual(state['index'],'ready',state)
            self.assertIn(expected,[row['id'] for row in rows],(mode,term))

    def test_trailing_wildcard_uses_token_prefix_and_keeps_fallback_semantics(self):
        rows,_=search(self.db,'fixture',dict(term='bear*',mode='wildcard',page_size=10))
        self.assertIn('S-1',[row['id'] for row in rows])
        rows,_=search(self.db,'fixture',dict(term='ear*',mode='wildcard',page_size=10))
        self.assertNotIn('S-1',[row['id'] for row in rows])
        from search_index import bounded_fallback,_cache_path
        _cache_path(self.db_path).unlink()
        rows,_=bounded_fallback(self.db,'fixture',dict(term='bear* des?gn',mode='wildcard',kinds=['statement']),
                                time.monotonic()+2)
        self.assertIn('S-1',[row['id'] for row in rows])
        rows,_=bounded_fallback(self.db,'fixture',dict(term='ear*',mode='wildcard',kinds=['statement']),
                                time.monotonic()+2)
        self.assertNotIn('S-1',[row['id'] for row in rows])

    def test_bm25_uses_field_term_frequency_and_stable_identifier_ties(self):
        rows,_=search(self.db,'fixture',dict(term='bearing',page_size=10))
        ids=[row['id'] for row in rows]
        self.assertLess(ids.index('S-2'),ids.index('S-1'))
        self.assertEqual(ids, [row['id'] for row in sorted(rows,key=lambda row:(row['score'],row['kind'],row['id']))])

    def test_typo_mode_uses_nearby_vocabulary_terms(self):
        rows,state=search(self.db,'fixture',dict(term='bearng',mode='typo',page_size=10))
        self.assertEqual(state['index'],'ready',state)
        candidate=next(row for row in rows if row['id']=='S-1')
        self.assertIn('body',candidate['matches'])

    def test_language_filter_and_autocomplete_use_sidecar(self):
        rows,_=search(self.db,'fixture',dict(term='palier',mode='exact',language='fr',page_size=10))
        self.assertEqual({row['id'] for row in rows},{'P-1','S-1'})
        from search_index import autocomplete
        result=autocomplete(self.db,'fixture','bear',10)
        self.assertEqual(result['index'],'ready')
        self.assertIn('bearing',[row['term'] for row in result['suggestions']])
        self.assertEqual(build_index(self.db_path)['status'],'current')

    def test_passage_fact_and_resource_are_indexed_with_subject_filter(self):
        cases=[('passage','maintenance','P-1',None),('fact','seal','F-1','urn:part:seal'),
               ('resource','procedure','R-1',None)]
        for kind,term,expected,subject in cases:
            args=dict(term=term,kind=kind,page_size=10)
            if subject: args['subject']=subject
            rows,state=search(self.db,'fixture',args)
            self.assertEqual(state['index'],'ready',state)
            self.assertIn(expected,[row['id'] for row in rows],kind)

    def test_missing_index_uses_visible_bounded_read_only_fallback(self):
        from search_index import _cache_path
        _cache_path(self.db_path).unlink()
        catalog={'fixture':{'tools':['statements','statement_source']}}
        dispatch=catalog_dispatch(catalog,lambda db,name,args:{'result':[]})
        result=search_kbs({'fixture':self.db},catalog,{'term':'cafe','page_size':5},dispatch,records)
        self.assertEqual(result['matches'][0]['id'],'S-1')
        self.assertEqual(result['sources'][0]['index'],'bounded-readonly-fallback')
        from search_index import autocomplete
        self.assertEqual(autocomplete(self.db,'fixture','pa',5)['index'],'bounded-readonly-fallback')
        self.assertTrue(self.db.execute('PRAGMA query_only').fetchone()[0])
        self.assertFalse(self.db.in_transaction)
        exact=search_kbs({'fixture':self.db},catalog,{'term':'S-1','mode':'exact','page_size':5},dispatch,records)
        self.assertEqual(exact['matches'][0]['id'],'S-1')
        self.assertEqual(exact['sources'][0]['index'],'bounded-readonly-fallback')

    def test_paginated_search_hydrates_only_selected_results_and_exposes_interface(self):
        catalog={'fixture':{'tools':['statements','statement_source']}}
        dispatch=catalog_dispatch(catalog,lambda db,name,args:{'result':[]})
        first=search_kbs({'fixture':self.db},catalog,{'term':'bearing','page_size':1},dispatch,records)
        self.assertEqual(len(first['matches']),1)
        self.assertEqual(first['matches'][0]['id'],'S-2')
        self.assertTrue(first['page']['has_more'])
        self.assertEqual(first['matches'][0]['match_explanation']['method'],'SQLite FTS5 BM25')
        second=search_kbs({'fixture':self.db},catalog,{'term':'bearing','page_size':1,'offset':1},dispatch,records)
        self.assertEqual(len(second['matches']),1)
        self.assertNotEqual(first['matches'][0]['id'],second['matches'][0]['id'])
        self.assertFalse(self.db.in_transaction)
        names={tool['name'] for tool in tools_list(CATALOG_TOOLS)}
        self.assertIn('search_autocomplete',names)
        validate_arguments('search_kbs',{'term':'bearing','page_size':10,'mode':'auto','kinds':['statement']},CATALOG_TOOLS)
        validate_arguments('search_autocomplete',{'term':'be','limit':5},CATALOG_TOOLS)

    def test_stale_index_requires_explicit_incremental_refresh(self):
        with sqlite3.connect(self.db_path) as writer:
            writer.execute("UPDATE source_statement SET statement_text='copper bearing housing' WHERE statement_id='S-3'")
        rows,state=search(self.db,'fixture',dict(term='copper',page_size=10))
        self.assertEqual(state['index'],'stale')
        self.assertEqual(rows,[])
        result=build_index(self.db_path)
        self.assertGreater(result['changed_documents'],0)
        rows,state=search(self.db,'fixture',dict(term='copper',page_size=10))
        self.assertEqual(state['index'],'ready')
        self.assertEqual([row['id'] for row in rows],['S-3'])

    def test_private_records_use_authorized_bounded_candidates_and_page_hydration(self):
        path=self.root/'private.sqlite3'
        with sqlite3.connect(path) as writer:
            writer.executescript('CREATE TABLE private_record(record_id TEXT,revision INTEGER,access_scope TEXT,kind TEXT,content TEXT);'
                                 'CREATE TABLE private_reference(record_id TEXT,revision INTEGER,resource_id TEXT,resource_revision INTEGER,snapshot TEXT);')
            writer.executemany('INSERT INTO private_record VALUES(?,?,?,?,?)',[
                ('P-1',1,'project','note','bearing maintenance'),('P-2',1,'project','note','bearing service')])
        db=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True);db.row_factory=sqlite3.Row
        db.execute('PRAGMA query_only=ON')
        stat=path.stat();project=self.root
        catalog={'private':{'tools':['private_records']}}
        from mcp_catalog import catalog_dispatch
        with patch('mcp_catalog.authorized_private',return_value=True):
            dispatch=catalog_dispatch(catalog,lambda *a,**k:None,access={'private':(project,path,(stat.st_dev,stat.st_ino))})
            result=search_kbs({'private':db},catalog,{'term':'bearing','page_size':1},dispatch,records)
        self.assertEqual(len(result['matches']),1)
        self.assertEqual(result['matches'][0]['kind'],'private')
        self.assertTrue(result['page']['has_more'])
        self.assertEqual(result['sources'][0]['index'],'bounded-private-scan')
        self.assertFalse(db.in_transaction)
        db.close()


if __name__=='__main__':
    unittest.main()
