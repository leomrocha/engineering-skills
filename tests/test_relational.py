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

    def test_exchange_and_search(self):
        export=self.call('catalog.py','--db',ROOT/'kb/engineering/engineering.sqlite3','jsonl')
        stream=self.work/'fixture.jsonl'
        stream.write_text(export)
        dest=self.work/'restored.sqlite3'
        self.call('catalog.py','--db',dest,'restore',stream)
        self.assertEqual(self.call('catalog.py','--db',dest,'jsonl'),export)
        triples=self.call('catalog.py','--db',ROOT/'kb/engineering/engineering.sqlite3','triples')
        self.assertIn('NASA-VR',triples)
        self.assertEqual(self.call('catalog.py','--db',dest,'triples'),triples)
        def find(*args):return json.loads(self.call('catalog.py','--db',ROOT/'kb/engineering/engineering.sqlite3','find',*args))
        self.assertEqual(find('Ingénierie des systèmes','--method','exact')[0]['statement_id'],'DBP-SE')
        self.assertGreater(len({r['issuer'] for r in find('--subject','verification')}),1)
        for mode in ('keyword','phrase','vector'):
            self.assertIn('NASA-VR',{r['statement_id'] for r in find('verification report','--method',mode)})
            self.assertEqual(find('abcdefghixyz','--method',mode),[])
        self.assertEqual(find('--source','doc-cacb209bedba9bca24a25638','--latest')[0]['statement_id'],'NASA-VR')
        historical=find('--publisher','NASA','--as-of','2010-01-01')
        self.assertTrue({'MCO-IMPULSE', 'MCO2-VALIDATE', 'NASA-VER-2007'} <= {r['statement_id'] for r in historical})
        old=find('--source','doc-cacb209bedba9bca24a25638','--as-of','2010-01-01')
        self.assertEqual([r['statement_id'] for r in old],['NASA-VER-2007'])
        self.assertEqual(old[0]['applicability'],'unknown')
        self.assertEqual(json.loads(self.call('catalog.py','--db',ROOT/'kb/engineering/engineering.sqlite3','links','DBP-SE'))[0]['object_id'],'NASA-VR')

    def test_project_and_historical_rules(self):
        case=json.loads((ROOT/'kb/example.json').read_text())
        case['scopes']['historical_esa_software']='applicable'
        case['facts'].update(user_requirements_covered=[True],architecture_coverage_recorded=[False])
        path=self.work/'case.json';path.write_text(json.dumps(case))
        project=self.work/'run.sqlite3'
        self.call('knowledge.py','--db',ROOT/'kb/engineering/engineering.sqlite3','infer',path,'--project-run',project)
        with sqlite3.connect(project) as db:
            self.assertEqual(db.execute("SELECT upstream_rule_id FROM conclusion_trace WHERE rule_id='trace' AND predicate='method_documented'").fetchone(),('method',))
            self.assertEqual(db.execute("SELECT rule_id,result FROM inference_conclusion WHERE rule_id LIKE 'pss-%' ORDER BY rule_id").fetchall(),[('pss-05-03','PASS'),('pss-05-04','FAIL')])
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(),[])
        with sqlite3.connect((ROOT/'kb/engineering/engineering.sqlite3').as_uri()+'?mode=ro',uri=True) as db:
            self.assertFalse(db.execute("SELECT name FROM sqlite_schema WHERE name IN ('evidence','project_observation')").fetchall())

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

    def test_bm25_historical_filters_and_corpus(self):
        rows=json.loads(self.call('catalog.py','--db',ROOT/'kb/engineering/engineering.sqlite3','find','verification','--subject','verification',
                        '--publisher','NASA','--as-of','2010-01-01','--applicability','unknown'))
        self.assertEqual([r['statement_id'] for r in rows],['NASA-VER-2007'])
        ed=rows[0]['edition_id']
        self.assertEqual(json.loads(self.call('catalog.py','--db',ROOT/'kb/engineering/engineering.sqlite3','find','verification','--edition',ed)),rows)
        self.assertEqual(self.call('catalog.py','--db',ROOT/'kb/engineering/engineering.sqlite3','jsonl'),(ROOT/'kb/corpus.jsonl').read_text())
        db=self.work/'fresh.sqlite3'
        self.call('catalog.py','--db',db,'restore',ROOT/'kb/corpus.jsonl')
        self.assertEqual(self.call('catalog.py','--db',db,'find','verification'),
                         self.call('catalog.py','--db',ROOT/'kb/engineering/engineering.sqlite3','find','verification'))
