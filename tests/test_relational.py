from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]


class Relational(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work=Path(folder.name)
        self.seed=json.loads((ROOT/'kb/seed.json').read_text())

    def call(self,script,*args):
        return subprocess.check_output([sys.executable,'-B',ROOT/'kb'/script,*args],cwd=self.work,text=True)

    def test_revision_review_and_reported_result(self):
        old=dict(self.seed['evidence'][0],id='fixture-observation',statement_kind='reported_result',
                 title='Synthetic trial',revision='A',claim='Fixture returned 2 mm at idle.')
        new=dict(old,id='fixture-observation-B',revision='B',claim='Fixture returned 3 mm at idle.')
        r=dict(id='fixture-review',version=1,citation=old['id'],inputs=['measured'],output='ready',scope='test')
        db=self.work/'fixture.sqlite3';path=self.work/'seed.json'
        seed=dict(evidence=[old,new],rules=[r])
        path.write_text(json.dumps(seed))
        self.call('knowledge.py','--db',db,'build','--seed',path)
        with sqlite3.connect(db) as conn:
            editions=[v for v, in conn.execute('SELECT edition_id FROM document_edition ORDER BY revision')]
        seed['edition_successor']=[editions]
        path.write_text(json.dumps(seed))
        self.call('knowledge.py','--db',db,'build','--seed',path)
        with sqlite3.connect(db) as conn:
            self.assertEqual(conn.execute('SELECT statement_id,next_edition_id FROM rule_review').fetchone(),(old['id'],editions[1]))
            self.assertEqual(conn.execute('SELECT count(*) FROM reported_result').fetchone(),(2,))
            self.assertEqual(conn.execute('SELECT cited_statement_id FROM rule_version').fetchone(),(old['id'],))

    def test_a_withdrawn_statement_that_supersedes_two_statements_reaches_both_rules(self):
        template=dict(self.seed['evidence'][0],status='active',locator='fixture section')
        first=[dict(template,id=key,claim=f'claim {key}') for key in ('S1','S2')]
        last=dict(template,id='S3',claim='claim S3',status='withdrawn',supersedes=['S1','S2'])
        rules=[dict(id=f'R{n}',version=1,citation=f'S{n}',inputs=['seen'],output=f'ok{n}',scope='test') for n in (1,2)]
        case=self.work/'case.json'
        case.write_text(json.dumps(dict(facts=dict(seen=[True]),scopes=dict(test='applicable'))))
        seen={}
        for name,objects in (('both',['S1','S2']),('one','S1'),('none',None)):
            db=self.work/f'{name}.sqlite3';path=self.work/f'{name}.json'
            entry={k:v for k,v in dict(last,supersedes=objects).items() if v is not None}
            path.write_text(json.dumps(dict(evidence=first+[entry],rules=rules)))
            self.call('knowledge.py','--db',db,'build','--seed',path)
            proof=json.loads(self.call('knowledge.py','--db',db,'infer',case))['proof']
            seen[name]={row['rule']['id']:row['result'] for row in proof}
            if name=='both':
                self.assertIn('The withdrawn statement S3 supersedes the cited statement S2',proof[1]['reason'])
                [found]=[r for r in json.loads(self.call('knowledge.py','--db',db,'search','S3')) if r['id']=='S3']
                self.assertEqual((found['relations'],found['supersedes']),({'supersedes':['S1','S2']},'S1'))
        self.assertEqual(seen,dict(both=dict(R1='UNKNOWN',R2='UNKNOWN'),one=dict(R1='UNKNOWN',R2='PASS'),
                                   none=dict(R1='PASS',R2='PASS')))

    def test_a_statement_without_a_kind_in_the_seed_is_named_in_the_reply(self):
        template={k:v for k,v in self.seed['evidence'][0].items() if k!='statement_kind'}
        path=self.work/'seed.json'
        path.write_text(json.dumps(dict(evidence=[dict(template,id='X1'),dict(template,id='X2',
                                                                                 statement_kind='definition')],rules=[])))
        reply=json.loads(self.call('knowledge.py','--db',self.work/'kind.sqlite3','build','--seed',path))
        self.assertEqual((reply['inserted'],reply['statement_kind_not_stated']),(2,['X1']))
        self.assertIn('states no statement_kind for X1. The kind of these statements is unknown',reply['note'])
        with closing(sqlite3.connect(self.work/'kind.sqlite3')) as db:
            self.assertEqual(dict(db.execute('SELECT statement_id,statement_kind FROM source_statement')),
                             dict(X1=None,X2='definition'))

    def test_bm25_import_restore_and_ranking(self):
        db = self.work/'fixture.sqlite3'
        seed = self.work/'seed.json'
        template = dict(self.seed['evidence'][0], title='Fixture',
                        scope='fixture scope', locator='fixture section', issuer='Fixture')
        def add(records):
            seed.write_text(json.dumps(dict(evidence=records,rules=[])))
            self.call('knowledge.py','--db',db,'build','--seed',seed)
        def find(database,term,*args):
            return json.loads(self.call('catalog.py','--db',database,'find',term,*args))
        add([dict(template,id='A',claim='brass plain plate')])
        self.assertEqual(find(db,'brass')[0]['statement_id'],'A')
        add([dict(template,id=key,claim='brass plate brass brass') for key in ['Z','B']])
        ranked=find(db,'brass')
        self.assertEqual([r['statement_id'] for r in ranked],['B','Z','A'])
        self.assertLess(ranked[0]['score'],ranked[-1]['score'])
        self.assertEqual(ranked[0]['score'],ranked[1]['score'])
        self.assertEqual([r['statement_id'] for r in find(db,'"brass-plate"','--method','phrase')],['B','Z'])
        self.assertEqual(find(db,'*** : ""'),[])
        self.assertEqual(find(db,'brass OR unrelated'),[])
        stream=self.work/'export.jsonl'
        stream.write_text(self.call('catalog.py','--db',db,'jsonl'))
        restored=self.work/'restored.sqlite3'
        self.call('catalog.py','--db',restored,'restore',stream)
        self.assertEqual(find(restored,'brass'),ranked)
