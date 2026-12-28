"""Exercise the explicit FTS5 sidecar writer and bounded read-only search path."""
from contextlib import closing
import os
import json
from pathlib import Path
import random
import re
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'kb'))
import catalog_search
import search_index
from catalog_search import search_kbs
from mcp_catalog import catalog_dispatch, capabilities, records
from mcp_catalog import CATALOG_TOOLS
from resource_mcp import tools_list, validate_arguments
from search_index import _edit_distance_one_transposition, build_index, near_terms, search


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
    db.executescript('''
      CREATE TABLE kb_meaning(meaning_id TEXT,entity_id TEXT);
      CREATE TABLE kb_meaning_form(meaning_id TEXT,form_id TEXT);
      CREATE TABLE kb_lexical_form(form_id TEXT,written_form TEXT,language TEXT);
      INSERT INTO kb_meaning VALUES('M-OBJECT','urn:label:seal');
      INSERT INTO kb_meaning_form VALUES('M-OBJECT','LF-OBJECT');
      INSERT INTO kb_lexical_form VALUES('LF-OBJECT','渡りあご工法','ja');
      INSERT INTO kb_fact VALUES('F-JA','urn:part:frame','urn:hasMethod','urn:label:seal','ja');
      INSERT INTO subject(subject_id,name) VALUES('SUB-1','橋梁');
      INSERT INTO statement_subject(statement_id,subject_id) VALUES('S-1','SUB-1');
    ''')
    db.execute('CREATE TABLE resource_revision(resource_id TEXT,revision INTEGER,title TEXT,goal TEXT,scope TEXT,kind TEXT,statement_id TEXT)')
    db.execute("INSERT INTO resource_revision VALUES('R-1',1,'Bearing procedure','Design bearing seal','fixture','procedure','S-2')")
    db.executescript((ROOT/'kb/media_reference.sql').read_text())
    db.execute("INSERT INTO media_reference(media_reference_id,provider,record_id,canonical_uri,media_type,mime_type,title,language,observed_at,passage_id) "
               "VALUES('M-1','fixture','FIG-1','urn:media:1','document','application/pdf','Japanese figure','en','2026-12-16','P-1')")
    db.execute("INSERT INTO media_reference(media_reference_id,provider,record_id,canonical_uri,media_uri,source_page_uri,"
               "media_type,mime_type,title,language,observed_at,passage_id) VALUES("
               "'M-URI','fixture','URI-RECORD',"
               "'https://publisher.test/kadai783-canonicalfield.pdf',"
               "'https://publisher.test/kadai783-mediafield.pdf',"
               "'https://publisher.test/kadai783-sourcepagefield.html',"
               "'document','application/pdf','URI matching fixture','en','2026-12-17','P-1')")
    db.execute("INSERT INTO media_segment(segment_id,media_reference_id,segment_type,language,text) "
               "VALUES('MS-1','M-1','caption','ja','渡りあご工法 試験体')")
    db.execute("INSERT INTO media_segment(segment_id,media_reference_id,segment_type,language,text) "
               "VALUES('MS-URI','M-URI','caption','en','Figure URI caption')")
    db.commit();db.close()


def steps_of(db, call):
    """The result of a call and the count of the steps of SQLite on one connection."""
    steps=[0]
    db.set_progress_handler(lambda:steps.__setitem__(0,steps[0]+1),1)
    try: return call(),steps[0]
    finally: db.set_progress_handler(None,0)


class ManyMatches(unittest.TestCase):
    """The first matches, the count and the later pages of words that very many records hold."""

    def setUp(self):
        work=tempfile.TemporaryDirectory();self.addCleanup(work.cleanup)
        root=Path(work.name);path=root/'source.sqlite3'
        make_source(path)
        with closing(sqlite3.connect(path)) as db,db:
            db.executemany("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition) "
                           "VALUES(?,'section','definition',?,'test','','active','fixture')",
                           [(f'T-{number:03}','type '*(number%4+1)+f'of part number {number}'+(' insulin' if number%40==0 else '')) for number in range(200)])
            db.execute("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition) "
                       "VALUES('Z-NAME','section','definition','type','test','','active','fixture')")
            db.executemany("INSERT INTO kb_fact VALUES(?,'urn:part:seal','urn:hasLabel',?,?)",
                           [(f'F-{number:03}',f'type of value {number}','fr' if number%2 else None) for number in range(60)])
        env=patch.dict(os.environ,XDG_CACHE_HOME=str(root/'cache'),PYTHONDONTWRITEBYTECODE='1')
        env.start();self.addCleanup(env.stop)
        build_index(path)
        self.db=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True);self.addCleanup(self.db.close)
        self.db.row_factory=sqlite3.Row

    def ask(self,**args):
        catalog={'fixture':{'tools':['statements','statement_source','facts']}}
        reply=search_kbs({'fixture':self.db},catalog,{'mode':'auto','page_size':10,**args},
                         catalog_dispatch(catalog,lambda db,name,args:{'result':[]}),records)
        return [row['id'] for row in reply['matches']],reply

    def test_a_page_of_the_word_search_reads_its_own_rows_and_keeps_the_count(self):
        complete,_=search_index.match_keys(self.db,'fixture',{'term':'type'})
        self.assertEqual(len(complete.rows),261)
        for offset in (0,30,255):
            with self.subTest(offset=offset),patch.object(search_index,'Hits',wraps=search_index.Hits) as hits:
                rows,state=search(self.db,'fixture',{'term':'type','page_size':10,'offset':offset})
                self.assertEqual([(row['kind'],row['id']) for row in rows],[row[2:4] for row in complete.rows[offset:offset+10]])
                self.assertEqual((state['total'],state['has_more']),(261,offset<251))
                self.assertLessEqual(max(len(call.args[0]) for call in hits.call_args_list),offset+10 if offset<251 else 261)

    def test_each_page_and_the_count_stay_with_a_part_of_the_matches(self):
        for asked in ({'term':'type'},{'term':'type','kinds':['fact']},{'term':'type of part'},{'term':'type','language':'fr'},{'term':'part number'}):
            with patch.object(catalog_search,'FIRST_MATCHES',10_000):
                expected=[self.ask(**asked,offset=offset) for offset in range(0,280,10)]
            catalog_search.RANKINGS.clear()
            with patch.object(catalog_search,'FIRST_MATCHES',5):
                for offset in (0,10,200,20,250,270):
                    with self.subTest(asked=asked,offset=offset):
                        found,reply=self.ask(**asked,offset=offset)
                        before,complete=expected[offset//10]
                        self.assertEqual(found,before)
                        self.assertEqual(reply['page']['total'],complete['page']['total'])
                        self.assertEqual(reply['sources'][0].get('language_unknown'),complete['sources'][0].get('language_unknown'))
            catalog_search.RANKINGS.clear()

    def test_the_record_that_the_request_names_comes_first_from_outside_the_first_matches(self):
        with patch.object(catalog_search,'FIRST_MATCHES',3):
            found,reply=self.ask(term='type',page_size=3,kinds=['statement'])
        self.assertEqual(found[0],'Z-NAME')
        self.assertEqual(reply['page']['total'],201)

    def test_a_common_word_selects_no_record_alone_and_the_reply_says_so(self):
        question={'term':'insulin type','mode':'question'}
        complete,state=search_index.match_keys(self.db,'fixture',question)
        self.assertNotIn('common_words',state)
        self.assertEqual(len(complete.rows),261)
        with patch.object(search_index,'COMMON_DOCUMENTS',50):
            part,state=search_index.match_keys(self.db,'fixture',question)
        rare={'T-000','T-040','T-080','T-120','T-160'}
        self.assertEqual({row[3] for row in part.rows},rare)
        self.assertEqual([row[3] for row in part.rows],[row[3] for row in complete.rows if row[3] in rare])
        scores={row[3]:row[5] for row in complete.rows}
        for row in part.rows: self.assertAlmostEqual(row[5],scores[row[3]],places=9)
        self.assertEqual((state['common_words'],state['count_is_minimum']),([{'word':'type','documents':261}],True))

    def test_a_caller_sets_the_count_of_a_common_word_and_asks_for_every_match(self):
        question={'term':'insulin type absentword','page_size':20,'kinds':['statement']}
        complete,whole=self.ask(**question)
        self.assertEqual((whole['page']['total'],whole['sources'][0].get('common_words')),(201,None))
        catalog_search.RANKINGS.clear()
        part,reply=self.ask(**question,common_documents=50)
        self.assertEqual((len(part),reply['page']['total'],reply['sources'][0]['count_is_minimum']),(5,5,True))
        self.assertIn('"common_documents": 0',reply['sources'][0]['action'])
        with patch.object(search_index,'COMMON_DOCUMENTS',50):
            self.assertEqual(self.ask(**question)[0],part)
            found,offset=[],0
            while offset is not None:       # the kept ranking of the call without the argument does not serve these pages
                ids,reply=self.ask(**question,common_documents=0,offset=offset)
                found+=ids;offset=reply['page']['next_offset']
                self.assertEqual((reply['page']['total'],reply['query']['common_documents']),(201,0))
            self.assertEqual(found[:20],complete)
        self.assertEqual(found,[row[3] for row in search_index.match_keys(self.db,'fixture',{'term':question['term'],'kinds':['statement']})[0].rows])
        for value in (-1,True,'50'):
            with self.assertRaisesRegex(ValueError,'common_documents'): self.ask(**question,common_documents=value)

    def steps(self,call):
        """The steps of the word index in a call."""
        done,real=[0],search_index._open_index
        class Counting(sqlite3.Connection):
            def set_progress_handler(self,handler,count): super().set_progress_handler(lambda:done.__setitem__(0,done[0]+1),1)
        def opened(source,stale=False):
            index,state=real(source,stale)
            path=index.execute('PRAGMA database_list').fetchone()[2];index.close()
            return sqlite3.connect(Path(path).as_uri()+'?mode=ro',uri=True,factory=Counting),state
        with patch.object(search_index,'_open_index',opened): result=call()
        return done[0],result

    def test_a_walk_through_all_pages_reads_the_matches_one_time(self):
        for asked in ({'term':'type'},{'term':'part type'}):
            asked={**asked,'kinds':['statement']}
            with self.subTest(asked=asked):
                catalog_search.RANKINGS.clear()
                with patch.object(catalog_search,'FIRST_MATCHES',10_000):
                    once,(_,reply)=self.steps(lambda:self.ask(**asked))
                catalog_search.RANKINGS.clear()
                total=reply['page']['total'];found=[]
                with patch.object(catalog_search,'FIRST_MATCHES',100):
                    for offset in range(0,total,10):
                        steps,(ids,_)=self.steps(lambda:self.ask(**asked,offset=offset))
                        found+=[(steps,ids)]
                self.assertEqual(len({ident for _,ids in found for ident in ids}),total)
                self.assertLess(sum(steps for steps,_ in found),2*once,[steps for steps,_ in found])

    def test_a_question_reads_the_identity_of_its_first_matches_only(self):
        for mode in ('auto','question'):
            question={'term':'insulin type absentword','mode':mode}
            whole,(complete,state)=self.steps(lambda:search_index.match_keys(self.db,'fixture',question))
            part,(first,again)=self.steps(lambda:search_index.match_keys(self.db,'fixture',{**question,'_window':10}))
            self.assertEqual((len(first.rows),first.total),(10,261))
            self.assertEqual(first.rows,[tuple(row) for row in complete.rows[:10]])
            self.assertEqual(again['words'],state['words'])
            self.assertLess(part,whole)
            more,(longer,_)=self.steps(lambda:search_index.match_keys(self.db,'fixture',{**question,'_window':30,'_counted':first.counted}))
            self.assertEqual(longer.rows,[tuple(row) for row in complete.rows[:30]])
            self.assertLess(3*more,part)

    def test_words_that_are_all_common_select_their_records(self):
        with patch.object(search_index,'COMMON_DOCUMENTS',50):
            for term,count in (('type',261),('type of part',263)):
                hits,state=search_index.match_keys(self.db,'fixture',{'term':term,'mode':'question'})
                self.assertEqual((len(hits.rows),state.get('common_words')),(count,None))

    def test_a_common_word_selects_its_records_when_the_filters_leave_out_the_rarer_word(self):
        for mode in ('auto','question'):
            asked={'term':'insulin type','mode':mode,'kinds':['fact']}
            whole,_=search_index.match_keys(self.db,'fixture',{**asked,'common_documents':0})
            self.assertGreater(len(whole.rows),0)
            for more in ({},{'_window':1000}):
                with self.subTest(mode=mode,more=more):
                    part,state=search_index.match_keys(self.db,'fixture',{**asked,**more,'common_documents':50})
                    self.assertEqual([tuple(row) for row in part.rows],[tuple(row) for row in whole.rows])
                    self.assertEqual((state['count'],state.get('common_words'),state.get('count_is_minimum')),(len(whole.rows),None,None))
            # The chosen records are no filter: a record with the common word only is no match of the complete search.
            chosen,_=search_index.match_keys(self.db,'fixture',{'term':'insulin type','mode':mode,'common_documents':50,'_any':True,'_records':{('statement','T-001')}})
            self.assertEqual(chosen.rows,[])
        catalog_search.RANKINGS.clear()
        _,reply=self.ask(term='insulin type',kinds=['fact'],common_documents=50)
        self.assertEqual((reply['sources'][0]['outcome'],reply['page']['total']),('complete_with_results',len(whole.rows)))

    def test_a_repeated_word_counts_again_in_each_way_to_read_the_matches(self):
        catalog={'term':'type part type type'}
        plain,_=search_index.match_keys(self.db,'fixture',catalog)
        self.assertGreater(len(plain.rows),1)
        single,_=search_index.match_keys(self.db,'fixture',{'term':'type part'})
        self.assertNotEqual([row[5] for row in plain.rows],[row[5] for row in single.rows])
        first,_=search_index.match_keys(self.db,'fixture',{**catalog,'_window':1000})
        self.assertEqual([tuple(row) for row in first.rows],[tuple(row) for row in plain.rows])
        ident=plain.rows[0][2:4]
        chosen,_=search_index.match_keys(self.db,'fixture',{**catalog,'_records':{ident}})
        self.assertEqual([tuple(row) for row in chosen.rows],[tuple(plain.rows[0])])
        # The same index beside a changed source.
        empty=search_index.Changes(sqlite3.connect(':memory:'),frozenset(),0,True)
        search_index._schema(empty.memory)
        index=lambda source:(search_index._open_index(source)[0],'stale',empty)
        with patch.object(search_index,'_open_layers',index):
            stale,state=search_index.match_keys(self.db,'fixture',{**catalog,'_window':1000},changes=True)
        self.assertEqual(state['index'],'stale-with-changes')
        self.assertEqual([tuple(row) for row in stale.rows],[tuple(row) for row in plain.rows])

    def test_the_reply_names_the_common_words_and_the_call_that_finds_their_records(self):
        with patch.object(search_index,'COMMON_DOCUMENTS',50):
            _,reply=self.ask(term='insulin type absentword')
        source=reply['sources'][0]
        self.assertEqual((source['common_words'],source['count_is_minimum']),([{'word':'type','documents':261}],True))
        self.assertIn('type (in 261 records)',source['action'])

    def test_the_names_of_the_entities_of_the_facts_are_read_one_time(self):
        plan=[]
        class Read:
            def execute(_,sql,values=()):
                if 'FROM kb_fact f' in sql: plan.extend(row[3] for row in self.db.execute('EXPLAIN QUERY PLAN '+sql,values))
                return self.db.execute(sql,values)
        texts={row[1]:row for row in search_index._documents(Read(),kinds=('fact',))}
        self.assertIn('渡りあご工法',str(texts['F-JA']))
        self.assertEqual(len(re.findall(r'(?:SCAN|SEARCH) (?:kb_lexical_form|lf|f2|l)\b',' ; '.join(plan))),1,plan)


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

    def test_typo_mode_compares_the_whole_vocabulary(self):
        for term in ('tearing','baering','bexring','earing','bearinng'):
            with self.subTest(term=term):
                rows,state=search(self.db,'fixture',dict(term=term,mode='typo',page_size=10))
                self.assertEqual(state['index'],'ready',state)
                self.assertIn('S-1',[row['id'] for row in rows])
        for term in ('xxxring','be','motorcycle'):
            with self.subTest(term=term):
                self.assertEqual(search(self.db,'fixture',dict(term=term,mode='typo',page_size=10))[0],[])

    def test_the_walk_through_the_sorted_terms_finds_each_near_term(self):
        chance=random.Random(3)
        for letters in ('ab','abcdefgh','a\u00e9\u8a9e\ud7ff\ue000\U0010ffff'):
            def word(longest): return ''.join(chance.choice(letters) for _ in range(chance.randint(1,longest)))
            terms=sorted({word(7) for _ in range(300)})
            with closing(sqlite3.connect(':memory:')) as db:
                db.execute('CREATE TABLE search_term(term TEXT PRIMARY KEY,documents INTEGER NOT NULL)')
                db.executemany('INSERT INTO search_term VALUES(?,1)',[(term,) for term in terms])
                for typed in [word(9) for _ in range(20)]:
                    for maximum in range(4):
                        with self.subTest(typed=ascii(typed),maximum=maximum):
                            distances=[(term,_edit_distance_one_transposition(typed,term)) for term in terms]
                            self.assertEqual(list(near_terms(db,typed,maximum)),[pair for pair in distances if pair[1]<=maximum])

    def test_the_walk_reads_a_small_part_of_a_large_vocabulary_and_stops_on_request(self):
        reads=[]
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('CREATE TABLE search_term(term TEXT PRIMARY KEY,documents INTEGER NOT NULL)')
            db.executemany('INSERT INTO search_term VALUES(?,1)',[(f'{number:06d}',) for number in range(100000)])
            db.set_trace_callback(reads.append)
            self.assertEqual(len(list(near_terms(db,'054321',1))),1+5*9+4)      # itself, a replaced digit after the first 0, an exchange after it
            self.assertLess(len(reads),1000)
            reads.clear()
            list(near_terms(db,'054321',2,lambda: True))
            self.assertLess(len(reads),300)

    def test_object_entity_forms_are_indexed_for_fact_search(self):
        rows,state=search(self.db,'fixture',dict(term='渡りあご工法',mode='exact',language='ja',page_size=10))
        self.assertEqual(state['index'],'ready',state)
        self.assertIn('F-JA',[row['id'] for row in rows])

    def test_media_segment_search_matches_in_index_and_fallback(self):
        from search_index import bounded_fallback,_cache_path
        args=dict(term='りあご工',mode='substring',kind='media',language='JA',page_size=10)
        indexed,state=search(self.db,'fixture',args)
        self.assertEqual(state['index'],'ready',state)
        self.assertIn('M-1',[row['id'] for row in indexed])
        _cache_path(self.db_path).unlink()
        fallback,state=bounded_fallback(self.db,'fixture',args,time.monotonic()+2)
        self.assertEqual(state['index'],'bounded-readonly-fallback',state)
        self.assertIn('M-1',[row['id'] for row in fallback])

    def test_publisher_uri_fields_match_in_index_and_fallback(self):
        from search_index import bounded_fallback,_cache_path
        probes=('kadai783','canonicalfield','mediafield','sourcepagefield',
                'URI matching fixture','M-URI','Figure URI caption')
        indexed_ids={}
        for term in probes:
            rows,state=search(self.db,'fixture',dict(term=term,mode='substring',kind='media',page_size=10))
            self.assertEqual(state['index'],'ready',state)
            indexed_ids[term]={row['id'] for row in rows}
            self.assertIn('M-URI',indexed_ids[term],term)
        _cache_path(self.db_path).unlink()
        for term in probes:
            rows,state=bounded_fallback(self.db,'fixture',dict(term=term,mode='substring',kind='media',page_size=10),
                                        time.monotonic()+2)
            self.assertEqual(state['index'],'bounded-readonly-fallback',state)
            fallback_ids={row['id'] for row in rows}
            self.assertIn('M-URI',fallback_ids,term)
            self.assertEqual(fallback_ids,indexed_ids[term],term)

    def test_fallback_finds_a_fact_through_the_written_form_of_its_object(self):
        from search_index import bounded_fallback,_cache_path
        cases=[dict(term='渡りあご',mode='substring'),dict(term='渡りあご工法',mode='exact'),
               dict(term='渡りあご工法',mode='auto',language='ja')]
        indexed=[[row['id'] for row in search(self.db,'fixture',dict(case,kind='fact',page_size=10))[0]] for case in cases]
        _cache_path(self.db_path).unlink()
        for case,expected in zip(cases,indexed):
            with self.subTest(case=case):
                rows,state=bounded_fallback(self.db,'fixture',dict(case,kind='fact'),time.monotonic()+2)
                self.assertEqual([row['id'] for row in rows],['F-JA'])
                self.assertEqual(expected,['F-JA'])
                self.assertEqual(state['outcome'],'complete')
        rows,_=bounded_fallback(self.db,'fixture',dict(term='absent form',mode='substring',kind='fact'),time.monotonic()+2)
        self.assertEqual(rows,[])

    def test_fallback_kind_filter_skips_subject_map_prepass(self):
        from search_index import bounded_fallback,_cache_path
        _cache_path(self.db_path).unlink()
        statements=[]
        self.db.set_trace_callback(statements.append)
        try:
            rows,_=bounded_fallback(self.db,'fixture',dict(term='seal',mode='auto',kind='fact'),
                                    time.monotonic()+2)
        finally:
            self.db.set_trace_callback(None)
        self.assertIn('F-1',[row['id'] for row in rows])
        self.assertFalse(any('FROM statement_subject ss JOIN subject s' in sql for sql in statements),statements)

    def test_fallback_kind_and_subject_filter_skip_other_record_kinds(self):
        from search_index import bounded_fallback,_cache_path
        _cache_path(self.db_path).unlink()
        statements=[]
        self.db.set_trace_callback(statements.append)
        try:
            rows,_=bounded_fallback(self.db,'fixture',dict(term='bearing',mode='auto',kind='statement',subject='橋梁'),
                                    time.monotonic()+2)
        finally:
            self.db.set_trace_callback(None)
        self.assertIn('S-1',[row['id'] for row in rows])
        self.assertFalse(any('SELECT ss.statement_id,group_concat(s.name' in sql for sql in statements),statements)
        self.assertFalse(any('SELECT fact_id,subject,predicate,object,language' in sql for sql in statements),statements)
        self.assertFalse(any('FROM media_reference m LEFT JOIN media_segment s' in sql for sql in statements),statements)

    def test_typo_pages_reach_every_match(self):
        with closing(sqlite3.connect(self.db_path)) as writer, writer:
            writer.executemany("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition) "
                               "VALUES(?,'section','definition','bearing','test','','active','fixture')",
                               [(f'TYPO-{n:04d}',) for n in range(510)])
        build_index(self.db_path)
        rows,state=search(self.db,'fixture',dict(term='bearng',mode='typo',page_size=500))
        self.assertEqual(state['index'],'ready',state)
        self.assertEqual((len(rows),state['total']),(500,515))
        self.assertTrue(state['has_more'])
        rest,state=search(self.db,'fixture',dict(term='bearng',mode='typo',page_size=500,offset=500))
        self.assertEqual(len({row['id'] for row in rows+rest}),515)
        self.assertFalse(state['has_more'])

    def test_cancelled_index_query_reports_gap_and_keeps_following_query_available(self):
        from threading import Event
        cancelled=Event();cancelled.set()
        rows,state=search(self.db,'fixture',dict(term='bearing',page_size=10,_cancel_event=cancelled))
        self.assertEqual(rows,[])
        self.assertEqual(state['index'],'cancelled')
        self.assertEqual(state['outcome'],'incomplete')
        rows,state=search(self.db,'fixture',dict(term='bearing',page_size=10))
        self.assertEqual(state['index'],'ready')
        self.assertIn('S-1',[row['id'] for row in rows])

    def test_expired_index_deadline_remains_distinct_from_cancellation(self):
        rows,state=search(self.db,'fixture',dict(term='bearing',page_size=10),time.monotonic()-1)
        self.assertEqual(rows,[])
        self.assertEqual(state['index'],'deadline-exceeded')
        self.assertEqual(state['reason'],'search deadline reached')
        rows,state=search(self.db,'fixture',dict(term='bearing',page_size=10))
        self.assertEqual(state['index'],'ready')
        self.assertIn('S-1',[row['id'] for row in rows])

    def test_page_search_cancellation_preserves_following_catalog_search(self):
        from threading import Event
        cancelled=Event();cancelled.set()
        catalog={'fixture':{'tools':['statements','statement_source','facts','passages','resources','media_record']}}
        dispatch=catalog_dispatch(catalog,lambda db,name,args:{'result':[]})
        result=search_kbs({'fixture':self.db},catalog,
                          {'term':'bearing','page_size':10,'_cancel_event':cancelled},dispatch,records)
        self.assertEqual(result['outcome'],'incomplete')
        self.assertEqual(result['matches'],[])
        self.assertEqual(result['sources'][0]['reason'],'search cancelled')
        next_result=search_kbs({'fixture':self.db},catalog,{'term':'bearing','page_size':10},dispatch,records)
        self.assertIn('S-1',[row['id'] for row in next_result['matches']])
        self.assertFalse(self.db.in_transaction)

    def test_discovery_search_and_exact_source_read_share_the_selected_alias(self):
        import discovery

        self.db.close()
        self.db_path=self.root/'discovery-canonical.sqlite3'
        with closing(sqlite3.connect(self.db_path)) as writer, writer:
            writer.executescript((ROOT/'kb/schema.sql').read_text())
            writer.executescript((ROOT/'kb/ontology.sql').read_text())
            writer.commit()
        source = self.root/'matsushiro.txt'
        source.write_text('Source bytes remain external.\n',encoding='utf-8')
        source_list = self.root/'discovery-sources.jsonl'
        source_list.write_text(json.dumps({'id':'src-japanese','path':source.name,'title':'Matsushiro guide',
            'edition':'rev-1','sha256':discovery._digest(source)})+'\n',encoding='utf-8')
        page_file = self.root/'page.jsonl'
        page_file.write_text('\n'.join(json.dumps(row,ensure_ascii=False) for row in [
            {'locator':'PDF physical page 12','page_number':12,
             'content':'床下の礎石や束石には安山岩を使用する。','language':'ja',
             'text_status':'native_text_verified','evidence':{'review':'checked against source page'}},
            {'locator':'PDF physical page 13','page_number':13,
             'content':'礎石の位置を図面で確認する。','language':'ja',
             'text_status':'native_text_verified','evidence':{'review':'checked against source page'}}])+'\n',
            encoding='utf-8')
        batch = self.root/'discovery-batch'
        discovery.prepare_batch(source_list,'src-japanese',batch,edition_id='rev-1',page_records=page_file,
            source_kind='pdf',text_status='metadata_only',ocr_status='not_applicable')
        (self.root/'checks.json').write_text(json.dumps({'as_of':'2026-01-01'}),encoding='utf-8')
        discovery.import_batch(self.db_path,batch)

        metadata_source=self.root/'metadata-only.txt'
        metadata_source.write_text('Metadata source bytes remain external.\n',encoding='utf-8')
        source_list.write_text(json.dumps({'id':'src-metadata','path':metadata_source.name,
            'title':'Matsushiro Quarry Guide','edition':'catalogue-2',
            'sha256':discovery._digest(metadata_source)})+'\n',encoding='utf-8')
        metadata_batch=self.root/'metadata-batch'
        discovery.prepare_batch(source_list,'src-metadata',metadata_batch,edition_id='catalogue-2',
            source_kind='image',text_status='metadata_only',ocr_status='pending')
        discovery.import_batch(self.db_path,metadata_batch)

        with closing(sqlite3.connect(self.db_path)) as writer, writer:
            writer.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('fact-doc','Fixture','Fact source')")
            writer.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) "
                           "VALUES('fact-ed','fact-doc','1','fixture','https://fixture.test/fact')")
            writer.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('fact-sec','fact-ed','page 1')")
            writer.execute("INSERT INTO src_source_passage(passage_id,section_id,locator,summary) "
                           "VALUES('fact-pass','fact-sec','page 1','fixture fact evidence')")
            writer.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,origin,passage_id,annotations) "
                           "VALUES('fact-filter','part:beam','has:width','30','literal','asserted','fact-pass',?)",
                           (json.dumps({'schema_version':1,'verification_status':'verified',
                                        'quantities':[{'name':'width','value':30,'unit':'mm','status':'measured'}]}),))
        build_index(self.db_path)

        self.db=sqlite3.connect(self.db_path.as_uri()+'?mode=ro',uri=True)
        self.db.row_factory=sqlite3.Row
        self.db.execute('PRAGMA query_only=ON')
        self.assertIn('discovery_record',capabilities(self.db)[1])
        validate_arguments('search_kbs',{'term':'礎石','kind':'discovery','page_size':10,
                                         'mode':'substring','source_id':'src-japanese'},CATALOG_TOOLS)
        validate_arguments('discovery_record',{'kb':'fixture','source_id':'src-japanese',
                                                'edition_id':'rev-1','page':12},CATALOG_TOOLS)
        listed={tool['name']:tool for tool in tools_list(CATALOG_TOOLS)}
        self.assertIn('discovery_record',listed)
        self.assertIn('source_id',listed['discovery_record']['inputSchema']['properties'])
        tools=['statements','statement_source','facts','passages','passage_source','discovery_record']
        catalog={'fixture':{'tools':tools}}
        dispatch=catalog_dispatch(catalog,lambda db,name,args:{'result':[]})
        databases={'fixture':self.db}
        before=self.db.execute('SELECT count(*) FROM kb_fact').fetchone()[0]

        plain=search_kbs(databases,catalog,{'term':'','annotation_filters':{'verification_status':'verified'}},dispatch,records)
        self.assertEqual([row['id'] for row in plain['matches']],['fact-filter'])
        filtered=search_kbs(databases,catalog,{'term':'','page_size':10,
            'annotation_filters':{'verification_status':'verified'}},dispatch,records)
        self.assertEqual([row['id'] for row in filtered['matches']],['fact-filter'])
        self.assertEqual(filtered['matches'][0]['record']['annotations']['verification_status'],'verified')
        self.assertEqual(filtered['sources'][0]['discovery']['index'],'annotation-filter-unsupported')
        self.assertEqual(filtered['sources'][0]['outcome'],'incomplete')

        results=search_kbs(databases,catalog,{'term':'礎石','kind':'discovery','mode':'substring','page_size':1},
                           dispatch,records)
        self.assertEqual(results['outcome'],'complete',results['sources'])
        self.assertTrue(results['page']['has_more'])
        japanese=results['matches'][0]
        self.assertEqual(japanese['record']['source_id'],'src-japanese')
        self.assertEqual(japanese['kind'],'discovery')
        seen_pages={japanese['record']['page_number']}
        self.assertEqual(japanese['record']['source_sha256'],discovery._digest(source))
        self.assertEqual(japanese['record']['text_status'],'native_text_verified')
        next_page=search_kbs(databases,catalog,{'term':'礎石','kind':'discovery','mode':'substring',
            'page_size':1,'offset':results['page']['next_offset']},dispatch,records)
        seen_pages.add(next_page['matches'][0]['record']['page_number'])
        self.assertEqual(seen_pages,{12,13})
        exact=dispatch(databases,'discovery_record',{'kb':'fixture','source_id':'src-japanese',
            'edition_id':'rev-1','page':12})['result']
        self.assertEqual(exact['source_sha256'],discovery._digest(source))
        self.assertEqual(exact['records'][0]['content'],'床下の礎石や束石には安山岩を使用する。')
        self.assertEqual(exact['records'][0]['evidence']['review'],'checked against source page')

        invalid=search_kbs(databases,catalog,{'term':'literal?wildcard','kind':'discovery',
            'mode':'wildcard','page_size':10},dispatch,records)
        self.assertEqual(invalid['outcome'],'incomplete')
        self.assertEqual(invalid['sources'][0]['discovery']['index'],'unsupported-mode')
        self.assertIn('plain text',invalid['sources'][0]['reason'])

        title=search_kbs(databases,catalog,{'term':'Matsushiro Quarry Guide','kind':'discovery',
            'page_size':10},dispatch,records)
        metadata=next(row for row in title['matches'] if row['record']['source_id']=='src-metadata')
        self.assertEqual(metadata['record']['text_status'],'metadata_only')
        self.assertEqual(metadata['record']['ocr_status'],'pending')
        self.assertEqual(metadata['record']['source_kind'],'image')
        self.assertEqual(self.db.execute('SELECT count(*) FROM kb_fact').fetchone()[0],before)
        self.assertTrue(self.db.execute('PRAGMA query_only').fetchone()[0])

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

    def test_annotation_filter_media_status_tracks_requested_kinds(self):
        annotations=json.dumps({'schema_version':1,
            'quantities':[{'name':'width','value':30,'unit':'mm','status':'measured'}],
            'unit':'mm'})
        with closing(sqlite3.connect(self.db_path)) as writer, writer:
            for name,definition in (('object_kind','TEXT'),('datatype','TEXT'),('origin','TEXT'),
                                    ('passage_id','TEXT'),('run_id','TEXT'),('valid_from','TEXT'),
                                    ('valid_until','TEXT'),('annotations','TEXT')):
                writer.execute(f'ALTER TABLE kb_fact ADD COLUMN {name} {definition}')
            writer.execute("UPDATE kb_fact SET object_kind='literal',origin='asserted',annotations=? WHERE fact_id='F-1'",
                           (annotations,))
            writer.executemany("INSERT INTO kb_fact(fact_id,subject,predicate,object,language,object_kind,origin,annotations) "
                               "VALUES(?,?,'urn:hasWidth','30 mm','en','literal','asserted',?)",
                               [('F-2','urn:part:beam',annotations),('F-3','urn:part:post',annotations)])
        build_index(self.db_path)
        self.db.close()
        self.db=sqlite3.connect(self.db_path.as_uri()+'?mode=ro',uri=True)
        self.db.row_factory=sqlite3.Row
        self.db.execute('PRAGMA query_only=ON')

        tools=['statements','statement_source','facts','passages','passage_source','discover','get',
               'media_record','discovery_record','private_records']
        catalog={'fixture':{'kb':'fixture','tools':tools}}
        dispatch=catalog_dispatch(catalog,lambda *args,**kwargs:{'result':[]})
        filters={'unit':'mm','minimum':30,'maximum':30}

        exact=search_kbs({'fixture':self.db},catalog,{'sources':['fixture'],'term':'F-1','mode':'exact',
            'page_size':10,'kinds':['fact'],'annotation_filters':filters},dispatch,records)
        source=exact['sources'][0]
        self.assertEqual([row['id'] for row in exact['matches']],['F-1'])
        self.assertEqual(source['indexes'],['ready'])
        self.assertEqual(source['outcome'],'complete_with_results')
        self.assertEqual(exact['outcome'],'complete')

        page_results=[]
        for offset in range(3):
            result=search_kbs({'fixture':self.db},catalog,{'sources':['fixture'],'term':'','page_size':1,
                'offset':offset,'kinds':['fact'],'annotation_filters':filters},dispatch,records)
            page_results.append(result)
            self.assertEqual(len(result['matches']),1)
            self.assertEqual(result['page']['offset'],offset)
            self.assertEqual(result['page']['page_size'],1)
            self.assertEqual(result['sources'][0]['indexes'],['ready'])
            self.assertEqual(result['sources'][0]['outcome'],'complete_with_results')
            self.assertEqual(result['outcome'],'complete')
            self.assertEqual(result['page']['next_offset'],offset+1 if offset<2 else None)
            self.assertEqual(result['page']['has_more'],offset<2)
        page_ids=[result['matches'][0]['id'] for result in page_results]
        self.assertEqual(page_ids,['F-1','F-2','F-3'])
        self.assertEqual(len(set(page_ids)),3)
        self.assertGreater(page_results[0]['sources'][0]['match_count'],
                           len(page_results[0]['matches']))

        negative=search_kbs({'fixture':self.db},catalog,{'sources':['fixture'],'term':'','page_size':10,
            'kinds':['fact'],'annotation_filters':{'unit':'mm','quantity_name':'absent'}},dispatch,records)
        self.assertEqual(negative['matches'],[])
        self.assertEqual(negative['sources'][0]['indexes'],['ready'])
        self.assertEqual(negative['sources'][0]['outcome'],'complete_no_match')
        self.assertEqual(negative['outcome'],'complete')

        other_kinds=search_kbs({'fixture':self.db},catalog,{'sources':['fixture'],'term':'','page_size':10,
            'kinds':['fact','passage','statement'],'annotation_filters':filters},dispatch,records)
        self.assertEqual(other_kinds['sources'][0]['indexes'],['ready'])
        self.assertEqual(other_kinds['outcome'],'complete')
        self.assertEqual({row['kind'] for row in other_kinds['matches']},{'fact'})

        with_media=search_kbs({'fixture':self.db},catalog,{'sources':['fixture'],'term':'','page_size':10,
            'kinds':['fact','media'],'annotation_filters':filters},dispatch,records)
        self.assertIn('media-annotation-filter-unsupported',with_media['sources'][0]['indexes'])
        self.assertEqual(with_media['sources'][0]['outcome'],'incomplete')
        self.assertEqual(with_media['outcome'],'incomplete')
        self.assertEqual({row['id'] for row in with_media['matches']},{'F-1','F-2','F-3'})

        without_kinds=search_kbs({'fixture':self.db},catalog,{'sources':['fixture'],'term':'','page_size':10,
            'annotation_filters':filters},dispatch,records)
        self.assertIn('media-annotation-filter-unsupported',without_kinds['sources'][0]['indexes'])
        self.assertEqual(without_kinds['sources'][0]['outcome'],'incomplete')

        with self.assertRaisesRegex(ValueError,'require fact records'):
            search_kbs({'fixture':self.db},catalog,{'sources':['fixture'],'term':'','page_size':10,
                'kinds':['media'],'annotation_filters':filters},dispatch,records)

    def test_public_annotation_filters_use_same_quantity_and_support_filter_only(self):
        tool_schema=next(tool for tool in tools_list(CATALOG_TOOLS) if tool['name']=='search_kbs')
        self.assertEqual(tool_schema['inputSchema']['properties']['annotation_filters']['type'],'object')
        validate_arguments('search_kbs',{'term':'','page_size':10,
            'annotation_filters':{'quantity_name':'width','unit':'mm','minimum':25}},CATALOG_TOOLS)
        with self.assertRaisesRegex(ValueError,'invalid type for annotation_filters'):
            validate_arguments('search_kbs',{'term':'','page_size':10,'annotation_filters':[]},CATALOG_TOOLS)
        writable=sqlite3.connect(self.db_path)
        writable.execute('ALTER TABLE kb_fact ADD COLUMN annotations TEXT')
        writable.execute("UPDATE kb_fact SET annotations=? WHERE fact_id='F-1'",(json.dumps({
            'schema_version':1,
            'quantities':[{'name':'width','value':30,'unit':'mm','status':'measured'},
                          {'name':'load','value':200,'unit':'kN','status':'verified'},
                          {'name':'temperature','range':[20,30],'unit':'°C','status':'source_reported'}],
            'numbers':[35],'unit':'mm',
            'verification_status':'verified','figure':{'type':'experimental curve'},
            'figure_role':'test_result','axis':'load','source_scope':'figure 4','unresolved':['temperature']}),))
        writable.commit();writable.close()
        build_index(self.db_path)
        self.db.close()
        self.db=sqlite3.connect(self.db_path.as_uri()+'?mode=ro',uri=True)
        self.db.row_factory=sqlite3.Row;self.db.execute('PRAGMA query_only=ON')
        rows,state=search(self.db,'fixture',{'term':'','page_size':10,
            'annotation_filters':{'quantity_name':'width','unit':'mm','minimum':25,'maximum':40,'status':'measured'}})
        self.assertEqual(state['index'],'ready',state)
        self.assertEqual([row['id'] for row in rows],['F-1'])
        rows,_=search(self.db,'fixture',{'term':'','mode':'exact','page_size':10,
            'annotation_filters':{'quantity_name':'width','unit':'mm','minimum':25,'maximum':40}})
        self.assertEqual([row['id'] for row in rows],['F-1'])
        rows,_=search(self.db,'fixture',{'term':'','page_size':10,
            'annotation_filters':{'quantity_name':'temperature','unit':'°C','minimum':25,'maximum':27,'status':'source_reported'}})
        self.assertEqual([row['id'] for row in rows],['F-1'])
        rows,_=search(self.db,'fixture',{'term':'','page_size':10,
            'annotation_filters':{'unit':'mm','minimum':35,'maximum':35}})
        self.assertEqual([row['id'] for row in rows],['F-1'])
        rows,_=search(self.db,'fixture',{'term':'','page_size':10,
            'annotation_filters':{'quantity_name':'width','unit':'MM','minimum':25,'maximum':40}})
        self.assertEqual(rows,[])
        # F-JA records neither unresolved nor verification_status, so the filter gives it for no value.
        for value,expected in ((False,[]),(True,['F-1'])):
            rows,_=search(self.db,'fixture',{'term':'','page_size':10,'annotation_filters':{'unresolved':value}})
            self.assertEqual([row['id'] for row in rows],expected)
        with closing(sqlite3.connect(self.db_path)) as writer, writer:
            writer.execute("UPDATE kb_fact SET annotations=? WHERE fact_id='F-JA'",
                           (json.dumps({'schema_version':1,'verification_status':'verified'}),))
        build_index(self.db_path)
        rows,_=search(self.db,'fixture',{'term':'','page_size':10,'annotation_filters':{'unresolved':False}})
        self.assertEqual([row['id'] for row in rows],['F-JA'])
        from search_index import _cache_path
        index=sqlite3.connect(_cache_path(self.db_path))
        plan=index.execute("EXPLAIN QUERY PLAN SELECT m.rowid FROM search_meta m WHERE m.kind='fact' "
            "AND m.rowid IN (SELECT q.rowid FROM search_quantity q WHERE q.name='width' AND q.unit='mm' "
            "AND (q.value_numeric>=25 OR q.range_upper>=25) AND (q.value_numeric<=40 OR q.range_lower<=40)) "
            "AND m.rowid IN (SELECT rowid FROM search_annotation_facet WHERE key='verification_status' AND value='verified')").fetchall()
        details=' '.join(row[3] for row in plan)
        self.assertTrue('search_quantity_name_unit_value' in details or 'search_quantity_name_unit_range' in details,details)
        self.assertIn('search_annotation_facet_lookup',details,details)
        index.close()
        rows,_=search(self.db,'fixture',{'term':'','page_size':10,
            'annotation_filters':{'quantity_name':'width','unit':'kN','minimum':25,'maximum':40}})
        self.assertEqual(rows,[])
        rows,_=search(self.db,'fixture',{'term':'','page_size':10,
            'annotation_filters':{'verification_status':'verified','figure_type':'experimental curve',
                                  'figure_role':'test_result','axis':'load','source_scope':'figure 4','unresolved':True}})
        self.assertEqual([row['id'] for row in rows],['F-1'])
        with self.assertRaisesRegex(ValueError,'minimum exceeds maximum'):
            search(self.db,'fixture',{'term':'','page_size':10,'annotation_filters':{'minimum':40,'maximum':25}})
        with self.assertRaisesRegex(ValueError,'explicit unit'):
            search(self.db,'fixture',{'term':'','page_size':10,'annotation_filters':{'quantity_name':'width','minimum':25}})
        with self.assertRaisesRegex(ValueError,'unsupported annotation filter'):
            search(self.db,'fixture',{'term':'','page_size':10,'annotation_filters':{'private_note':'x'}})
        with self.assertRaisesRegex(ValueError,'unsupported annotation status'):
            search(self.db,'fixture',{'term':'','page_size':10,'annotation_filters':{'status':'invented'}})
        rows,_=search(self.db,'fixture',{'term':'*','mode':'wildcard','page_size':10,
            'annotation_filters':{'verification_status':'verified'}})
        self.assertEqual(rows,[])
        sidecar=_cache_path(self.db_path)
        with closing(sqlite3.connect(sidecar)) as index, index:
            index.execute('DROP TABLE search_quantity')
            index.execute('DROP TABLE search_annotation_facet')
            index.execute('ALTER TABLE search_meta DROP COLUMN annotations')
            index.execute("UPDATE search_state SET value='5' WHERE key='version'")
        rebuilt=build_index(self.db_path)
        self.assertEqual(rebuilt['status'],'ready')
        self.assertEqual(rebuilt['changed_documents'],2)        # the two facts with annotations
        rows,state=search(self.db,'fixture',{'term':'','page_size':10,
            'annotation_filters':{'quantity_name':'width','unit':'mm','minimum':25,'maximum':40}})
        self.assertEqual(state['index'],'ready',state)
        self.assertEqual([row['id'] for row in rows],['F-1'])
        with closing(sqlite3.connect(self.db_path)) as writer, writer:
            writer.execute("DELETE FROM source_statement WHERE statement_id='S-3'")
        self.assertEqual(search(self.db,'fixture',{'term':'steel','page_size':10})[1]['index'],'stale')
        build_index(self.db_path)
        self.assertNotIn('S-3',[row['id'] for row in search(self.db,'fixture',{'term':'steel','page_size':10})[0]])

    def test_another_device_number_keeps_the_index_and_a_change_does_not(self):
        import search_index
        path=search_index._cache_path(self.db_path)
        with closing(sqlite3.connect(path)) as index, index:
            saved=dict(index.execute("SELECT key,value FROM search_state WHERE key IN ('source','names')"))
            for key,value in saved.items():
                index.execute('UPDATE search_state SET value=? WHERE key=?',('987654321:'+value.split(':',1)[1],key))
        before=path.read_bytes()
        self.assertEqual(search(self.db,'fixture',{'term':'steel','page_size':10})[1]['index'],'ready')
        self.assertIsNotNone(search_index.name_rows(self.db,'form_meanings',[]))
        result=build_index(self.db_path)
        self.assertEqual((result['status'],result['changed_documents']),('current',0))
        self.assertEqual(path.read_bytes(),before)
        first=search_index._source_token(self.db)
        for part in range(1,len(first.split(':'))):
            other=first.split(':'); other[part]+='1'
            self.assertFalse(search_index.same_source(':'.join(other),first),part)
        self.assertFalse(search_index.same_source('stale:'+first,first))
        self.assertFalse(search_index.same_source(None,first))
        with closing(sqlite3.connect(self.db_path)) as writer, writer:
            writer.execute("DELETE FROM source_statement WHERE statement_id='S-3'")
        self.assertEqual(search(self.db,'fixture',{'term':'steel','page_size':10})[1]['index'],'stale')

    def test_missing_index_uses_visible_bounded_read_only_fallback(self):
        from search_index import _cache_path
        _cache_path(self.db_path).unlink()
        catalog={'fixture':{'tools':['statements','statement_source']}}
        dispatch=catalog_dispatch(catalog,lambda db,name,args:{'result':[]})
        result=search_kbs({'fixture':self.db},catalog,{'term':'cafe','page_size':5},dispatch,records)
        self.assertEqual(result['matches'][0]['id'],'S-1')
        self.assertEqual(result['sources'][0]['index'],'bounded-readonly-fallback')
        self.assertEqual(result['sources'][0]['index_cause'],'missing')
        self.assertEqual(result['sources'][0]['reason'],'search index is missing; bounded read-only fallback used')
        from search_index import autocomplete
        self.assertEqual(autocomplete(self.db,'fixture','pa',5)['index'],'bounded-readonly-fallback')
        self.assertTrue(self.db.execute('PRAGMA query_only').fetchone()[0])
        self.assertFalse(self.db.in_transaction)
        exact=search_kbs({'fixture':self.db},catalog,{'term':'S-1','mode':'exact','page_size':5},dispatch,records)
        self.assertEqual(exact['matches'][0]['id'],'S-1')
        self.assertEqual(exact['sources'][0]['index'],'bounded-readonly-fallback')
        structured=search_kbs({'fixture':self.db},catalog,{'term':'','page_size':5,
            'annotation_filters':{'verification_status':'verified'}},dispatch,records)
        self.assertEqual(structured['sources'][0]['index'],'missing')
        self.assertEqual(structured['sources'][0]['outcome'],'incomplete')
        self.assertEqual(structured['matches'],[])
        index_path=_cache_path(self.db_path)
        index_path.write_bytes(b'corrupt sidecar')
        unavailable=search_kbs({'fixture':self.db},catalog,{'term':'cafe','page_size':5},dispatch,records)
        self.assertEqual(unavailable['sources'][0]['index'],'bounded-readonly-fallback')
        self.assertEqual(unavailable['sources'][0]['index_cause'],'unavailable')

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
        with closing(sqlite3.connect(self.db_path)) as writer, writer:
            writer.execute("UPDATE source_statement SET statement_text='copper bearing housing' WHERE statement_id='S-3'")
        rows,state=search(self.db,'fixture',dict(term='copper',page_size=10))
        self.assertEqual(state['index'],'stale')
        self.assertEqual(rows,[])
        catalog={'fixture':{'tools':['statements','statement_source']}}
        dispatch=catalog_dispatch(catalog,lambda db,name,args:{'result':[]})
        fallback=search_kbs({'fixture':self.db},catalog,{'term':'copper','page_size':10},dispatch,records)
        self.assertEqual(fallback['sources'][0]['index'],'stale-with-changes')
        self.assertEqual(fallback['sources'][0]['index_cause'],'stale')
        self.assertEqual(fallback['sources'][0]['outcome'],'complete_with_results')
        self.assertIn('S-3',[row['id'] for row in fallback['matches']])
        result=build_index(self.db_path)
        self.assertGreater(result['changed_documents'],0)
        rows,state=search(self.db,'fixture',dict(term='copper',page_size=10))
        self.assertEqual(state['index'],'ready')
        self.assertEqual([row['id'] for row in rows],['S-3'])

    def test_private_records_use_authorized_bounded_candidates_and_page_hydration(self):
        path=self.root/'private.sqlite3'
        with closing(sqlite3.connect(path)) as writer, writer:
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
