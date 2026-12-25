"""Exercise the public CLI and MCP with a disposable two-step rule graph."""
import contextlib
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

KB=Path(__file__).resolve().parents[1]/'kb'


class PinnedRuleResources(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        work=Path(temp.name)
        base=work/'catalog.sqlite3'
        seed=json.loads((KB/'seed.json').read_text())
        seed['rules']=[
            dict(id='bridge-start',version=1,scope='event',inputs=['start'],output='start_present',citation='FHWA-METHOD'),
            dict(id='bridge-dates',version=1,scope='event',inputs=['start_present','end'],output='dates_present',citation='FHWA-TRACE'),
            dict(id='bridge-start',version=2,scope='event',inputs=['new_start'],output='start_present',citation='FHWA-METHOD')]
        (work/'seed').write_text(json.dumps(seed))
        subprocess.run([sys.executable,KB/'knowledge.py','--db',base,'build','--seed',work/'seed'],check=True,capture_output=True)
        resources=[]
        for rule in seed['rules']:
            rid=rule['id']+'-v'+str(rule['version'])
            r=dict(id=rid,rev=1,source=rule['citation'],kind='reasoning_check',scope='event',title=rid,goal='review dates',
                   rule={'id':rule['id'],'version':rule['version']})
            if rule['id']=='bridge-dates':
                r['links']=[dict(relation='depends_on',target='bridge-start-v1',rev=1)]
            resources.append(r)
        source=work/'resources'
        source.write_text(''.join(json.dumps(r)+'\n' for r in resources))
        sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
        receipt=dict(snapshot='test',scope='COMMON',author='test author',reviewer='test reviewer',
                     reviewed_at='2026-12-03T00:00:00+00:00',rights_basis='Synthetic fixture graph.',
                     content_checked=True,rights_checked=True,dependencies_checked=True,
                     base_sha256=sha(base),input_sha256=sha(source))
        (work/'receipt').write_text(json.dumps(receipt))
        cls.database=work/'common.sqlite3'
        subprocess.run([sys.executable,KB/'resources.py','--db',base,'build',cls.database,source,work/'receipt'],
                       check=True,capture_output=True)

    def call(self,op,params,must_succeed=True):
        result=subprocess.run([sys.executable,KB/'resources.py','--db',self.database,op],
                              input=json.dumps(params),text=True,capture_output=True)
        self.assertEqual(result.returncode==0,must_succeed,result.stderr)
        return json.loads(result.stdout) if must_succeed else result.stderr

    def evaluate(self,facts,scope='event'):
        return self.call('evaluate',dict(id='bridge-dates-v1',rev=1,scope=scope,facts=facts))

    def test_pinned_transitive_proof_and_selection(self):
        hits=self.call('discover',dict(term='bridge-start',method='exact'))
        self.assertEqual([v['id'] for v in hits],['bridge-start-v1','bridge-start-v2'])
        case=dict(start=True,end=True)
        result=self.evaluate(case)
        self.assertEqual(result['outcome'],'PASS')
        self.assertFalse(result['provider_execution'])
        self.assertEqual(result['approval'],'owner decision required')
        proof=result['rule_proof']
        self.assertEqual([(v['rule']['id'],v['rule']['version']) for v in proof['derivation']],
                         [('bridge-start',1),('bridge-dates',1)])
        self.assertEqual([v['citation']['id'] for v in proof['derivation']],['FHWA-METHOD','FHWA-TRACE'])
        self.assertTrue(all(v['citation']['section_id'] and v['citation']['locator'] for v in proof['derivation']))
        self.assertEqual(proof['primitive_observations'],{'start':[True],'end':[True]})
        self.assertEqual(result,self.evaluate(case))
        candidates=self.call('select',dict(kind='reasoning_check',scope='event',goal='review dates',facts=case))
        target=next(v for v in candidates if v['id']=='bridge-dates-v1')
        self.assertEqual(target['outcome'],'PASS')
        self.assertEqual(target['unmodeled_constraints'],[])

    def test_a_withdrawn_rule_stops_the_replay_with_each_table_name(self):
        case=dict(id='bridge-dates-v1',scope='event',facts=dict(start=True,end=True))
        for table in ('kb_inference_rule','inference_rule'):
            with self.subTest(table=table),tempfile.TemporaryDirectory() as folder:
                path=Path(folder)/'rules.sqlite3'
                with contextlib.closing(sqlite3.connect(self.database)) as source,contextlib.closing(sqlite3.connect(path)) as db:
                    source.backup(db)
                    db.execute(f'CREATE TABLE {table}(rule_id,version,kind,status,valid_from,valid_until,passage_id)')
                    db.execute(f"INSERT INTO {table} VALUES('bridge-start',1,'case','active',NULL,NULL,'psg:one')")
                    db.commit()
                def evaluate():
                    return subprocess.run([sys.executable,KB/'resources.py','--db',path,'evaluate'],input=json.dumps(case),
                                          text=True,capture_output=True)
                proof=json.loads(evaluate().stdout)['rule_proof']
                self.assertEqual([step['citation'].get('passage_id') for step in proof['derivation']],['psg:one',None])
                with contextlib.closing(sqlite3.connect(path)) as db:
                    db.execute(f"UPDATE {table} SET status='withdrawn'")
                    db.commit()
                self.assertIn('withdrawn rule version: bridge-start',evaluate().stderr)

    def test_leaf_and_scope_states(self):
        result=self.evaluate({'end':True})
        self.assertEqual((result['outcome'],result['missing_facts']),('UNKNOWN',['start']))
        self.assertEqual(self.evaluate({'start':False,'end':True})['outcome'],'FAIL')
        self.assertEqual(self.evaluate({'start':[True,False],'end':True})['outcome'],'CONFLICT')
        for scope,expected in [('unknown','UNKNOWN'),('conflict','CONFLICT'),('outside','NOT_APPLICABLE')]:
            result=self.evaluate({},scope)
            self.assertEqual(result['outcome'],expected)
            self.assertEqual(result['rule_proof']['result'],expected)

    def test_reject_derived_and_ignore_retrieval_scores(self):
        for scope in ('event','outside'):
            error=self.call('evaluate',dict(id='bridge-dates-v1',scope=scope,facts={'start_present':True}),False)
            self.assertIn('supplied derived fact',error)
        self.assertEqual(self.evaluate({'bm25':-10})['outcome'],'UNKNOWN')
        r=self.call('get',{'id':'bridge-dates-v1'})
        self.assertEqual(r['rule_contract']['primitive_inputs'],['end','start'])

    def test_mcp_matches_cli(self):
        args=dict(id='bridge-dates-v1',scope='event',facts=dict(start=True,end=True))
        msgs=[dict(id=1,method='initialize',params={'protocolVersion':'2025-06-18'}),
              dict(method='notifications/initialized'),dict(id=2,method='tools/call',params=dict(name='evaluate',arguments=args))]
        raw=''.join(json.dumps(dict(jsonrpc='2.0',**m))+'\n' for m in msgs)
        proc=subprocess.run([sys.executable,KB/'resources.py','--db',self.database,'mcp'],input=raw,
                            capture_output=True,text=True,check=True)
        res=json.loads(proc.stdout.splitlines()[-1])['result']
        self.assertFalse(res['isError'])
        self.assertEqual(res['structuredContent']['result'],self.call('evaluate',args))
