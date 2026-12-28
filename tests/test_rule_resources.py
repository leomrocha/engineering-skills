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
                r['dates']=dict(applicable_from='2015-01-01')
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
        cls.database=base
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

    def layer(self,folder,name,*tables):
        """A copy of the database with one record of bridge-start version 1 in each named table: {table: (status, start, end)}."""
        path=Path(folder)/name
        with contextlib.closing(sqlite3.connect(self.database)) as source,contextlib.closing(sqlite3.connect(path)) as db:
            source.backup(db)
            for table,status,start,end in tables:
                db.execute(f'CREATE TABLE {table}(rule_id,version,kind,status,valid_from,valid_until,passage_id)')
                db.execute(f"INSERT INTO {table} VALUES('bridge-start',1,'case',?,?,?,'psg:one')",(status,start,end))
            db.commit()
        def call(op,**params):
            run=subprocess.run([sys.executable,KB/'resources.py','--db',path,op],input=json.dumps(params),text=True,capture_output=True)
            self.assertEqual(run.returncode,0,run.stderr)
            return json.loads(run.stdout)
        return call

    def test_a_withdrawn_rule_gives_no_pass_and_the_reply_names_it(self):
        case=dict(id='bridge-dates-v1',scope='event')
        both=dict(start=True,end=True)
        with tempfile.TemporaryDirectory() as folder:
            for table in ('kb_inference_rule','inference_rule'):
                with self.subTest(table=table):
                    call=self.layer(folder,table+'.sqlite3',(table,'active',None,None))
                    found=call('evaluate',**case,facts=both)
                    self.assertEqual([step['citation'].get('passage_id') for step in found['rule_proof']['derivation']],['psg:one',None])
                    self.assertEqual((found['outcome'],found['withdrawn_records']),('PASS',[]))
                    call=self.layer(folder,table+'-w.sqlite3',(table,'withdrawn',None,None))
                    found=call('evaluate',**case,facts=both)
                    self.assertEqual((found['outcome'],found['result_with_withdrawn_records'],found['information']),('UNKNOWN','PASS','INCOMPLETE'))
                    self.assertEqual([(row['id'],row['version'],row['status']) for row in found['withdrawn_records']],[('bridge-start',1,'withdrawn')])
                    for text in (found['text'],found['next_action']):
                        self.assertIn('Rule bridge-start version 1 is withdrawn.',text)
                    self.assertEqual(found['rule_proof']['citation'].get('passage_id'),None)
                    self.assertEqual(found['rule_proof']['derivation'][0]['citation']['passage_id'],'psg:one')
            # The record of the present table decides, and a failed premise stays visible.
            call=self.layer(folder,'two.sqlite3',('kb_inference_rule','withdrawn',None,None),('inference_rule','active',None,None))
            self.assertEqual(call('evaluate',**case,facts=both)['outcome'],'UNKNOWN')
            found=call('evaluate',**case,facts=dict(start=True,end=False))
            self.assertEqual(found['outcome'],'FAIL')
            self.assertIn('Rule bridge-start version 1 is withdrawn.',found['text'])
            found=call('evaluate',**case,facts=dict(end=True))
            self.assertEqual((found['outcome'],found['missing_facts']),('UNKNOWN',['start']))
            for part in ('start is missing.','Rule bridge-start version 1 is withdrawn.'):
                self.assertIn(part,found['text'])
            # The other candidates and the record stay readable.
            rows={row['id']:row['outcome'] for row in call('select',kind='reasoning_check',scope='event',goal='review dates',facts=dict(both,new_start=True))}
            self.assertEqual(rows,{'bridge-start-v1':'UNKNOWN','bridge-start-v2':'PASS','bridge-dates-v1':'UNKNOWN'})
            rules={(rule['id'],rule['version']):rule['status'] for rule in call('get',id='bridge-dates-v1')['rule_contract']['rules']}
            self.assertEqual(rules,{('bridge-start',1):'withdrawn',('bridge-dates',1):None})

    def test_the_dates_of_a_rule_keep_the_result_and_enter_the_validity(self):
        case=dict(id='bridge-dates-v1',scope='event',facts=dict(start=True,end=True))
        with tempfile.TemporaryDirectory() as folder:
            call=self.layer(folder,'dates.sqlite3',('kb_inference_rule','active','2015-01-01','2021-01-01'))
            for day,word in (('2020-12-31','VALID'),('2021-01-01','EXPIRED'),('2012-01-01','NOT_YET_VALID'),(None,'NO_DATE_IN_QUESTION')):
                with self.subTest(day=day):
                    found=call('evaluate',**case,**({'as_of':day} if day else {}))
                    rows={row['source']:row for row in found['validity']}
                    self.assertEqual((found['outcome'],rows['rule bridge-start version 1']['validity']),('PASS',word))
                    self.assertEqual(rows['rule bridge-dates version 1']['validity'],'NO_DATE_IN_SOURCE')
                    if day:
                        expected='outside' if word in ('EXPIRED','NOT_YET_VALID') else 'unknown'
                        self.assertEqual(found['date_applicability'],expected)
                    else:
                        self.assertNotIn('date_applicability',found)
                    for part in (word,'2015-01-01','last valid day 2020-12-31'):
                        self.assertIn(part,found['text'])

            selected=call('select',kind='reasoning_check',scope='event',goal='review dates',
                          facts=case['facts'],as_of='2021-01-01')
            target=next(row for row in selected if row['id']==case['id'])
            self.assertEqual((target['outcome'],target['date_applicability']),('PASS','outside'))
            with contextlib.closing(sqlite3.connect(Path(folder)/'dates.sqlite3')) as db:
                db.execute("INSERT INTO kb_inference_rule VALUES('bridge-dates',1,'case','active','2015-01-01',NULL,'psg:two')")
                db.commit()
            self.assertEqual(call('evaluate',**case,as_of='2020-12-31')['date_applicability'],'inside')
            self.assertEqual(call('evaluate',**case,as_of='2021-01-01')['date_applicability'],'outside')

    def test_a_citation_that_a_withdrawn_statement_supersedes_is_named(self):
        with tempfile.TemporaryDirectory() as folder:
            call=self.layer(folder,'doubt.sqlite3')
            path=Path(folder)/'doubt.sqlite3'
            with contextlib.closing(sqlite3.connect(path)) as db:
                db.execute("UPDATE source_statement SET status='withdrawn' WHERE statement_id='NASA-VR'")
                db.execute("INSERT INTO statement_relationship(subject_id,predicate,object_id,scope) VALUES('NASA-VR','supersedes','FHWA-METHOD','event')")
                db.commit()
            sys.path.insert(0,str(KB))
            from resource_store import dbopen
            from resources import query
            with contextlib.closing(dbopen(path)) as db:        # the changed rows have no seal, so the command line stops
                found=query(db,'evaluate',dict(id='bridge-start-v1',scope='event',facts=dict(start=True)))
        self.assertEqual((found['outcome'],found['information'],found['withdrawn_records']),('UNKNOWN','INCOMPLETE',[]))
        for part in ('NASA-VR','supersedes','FHWA-METHOD'):
            self.assertIn(part,found['text'])

    def test_a_withdrawn_source_of_a_rule_keeps_the_result_of_the_premises(self):
        sys.path.insert(0,str(KB))
        from resource_store import dbopen
        from resources import query
        both=dict(start=True,end=True)
        names=('withdrawn source','withdrawn statement that supersedes')
        for name,sql,named in zip(names,(
                ["UPDATE source_statement SET status='withdrawn' WHERE statement_id='FHWA-METHOD'"],
                ["UPDATE source_statement SET status='withdrawn' WHERE statement_id='NASA-VR'",
                 "INSERT INTO statement_relationship(subject_id,predicate,object_id,scope) VALUES('NASA-VR','supersedes','FHWA-METHOD','event')"]),
                (['FHWA-METHOD'],[])):
            with self.subTest(name),tempfile.TemporaryDirectory() as folder:
                self.layer(folder,'one.sqlite3')
                path=Path(folder)/'one.sqlite3'
                with contextlib.closing(sqlite3.connect(path)) as db:
                    for line in sql:
                        db.execute(line)
                    db.commit()
                with contextlib.closing(dbopen(path)) as db:        # the changed rows have no seal, so the command line stops
                    def ask(facts,ident='bridge-dates-v1',scope='event'):
                        return query(db,'evaluate',dict(id=ident,scope=scope,facts=facts))
                    # bridge-dates reads the result of bridge-start, and only bridge-start cites the statement.
                    for ident,facts,outcome,kept in (
                            ('bridge-start-v1',dict(start=True),'UNKNOWN','PASS'),('bridge-start-v1',dict(start=False),'FAIL','FAIL'),
                            ('bridge-start-v1',dict(start=[True,False]),'CONFLICT','CONFLICT'),('bridge-start-v1',{},'UNKNOWN','UNKNOWN'),
                            ('bridge-dates-v1',both,'UNKNOWN','PASS'),('bridge-dates-v1',dict(both,start=False),'FAIL','FAIL'),
                            ('bridge-dates-v1',dict(both,end=False),'FAIL','FAIL'),('bridge-dates-v1',dict(end=True),'UNKNOWN','UNKNOWN')):
                        with self.subTest(ident=ident,facts=facts):
                            found=ask(facts,ident)
                            self.assertEqual((found['outcome'],found['result_with_withdrawn_records'],found['information']),(outcome,kept,'INCOMPLETE'))
                            self.assertEqual([row['id'] for row in found['withdrawn_records']],named)
                            for part in ('FHWA-METHOD',f'the result is {kept}.'):
                                self.assertIn(part,found['text'])
                            self.assertIn(found['text'],found['next_action'])
                            self.assertEqual('obtain missing facts' in found['next_action'],bool(found['missing_facts']))
                    # A fact that is absent stays named, and the scope keeps its own result.
                    self.assertIn('start is missing.',ask(dict(end=True))['text'])
                    step=ask(both)['rule_proof']['derivation'][0]
                    self.assertEqual((step['result'],step['result_with_withdrawn_records']),('UNKNOWN','PASS'))
                    for scope,word in (('unknown','UNKNOWN'),('conflict','CONFLICT'),('outside','NOT_APPLICABLE')):
                        self.assertEqual(ask(both,scope=scope)['outcome'],word)

    def test_a_missing_rule_input_makes_the_information_incomplete(self):
        found=self.evaluate({'end':True})
        self.assertEqual((found['outcome'],found['information']),('UNKNOWN','INCOMPLETE'))
        self.assertIn('start is missing.',found['text'])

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
