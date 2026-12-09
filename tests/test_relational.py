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
