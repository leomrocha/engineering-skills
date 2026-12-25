"""Verify offline handoff for an installed independent technical reviewer."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB as DB, needs_old_schema  # noqa: E402
PIN='systems-reviews-02'


class SystemsHandoff(unittest.TestCase):
    def setUp(self):
        work=tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work=Path(work.name)

    def call(self,script,*args,payload=None):
        proc=subprocess.run([sys.executable,'-B',ROOT/script,*args],input=json.dumps(payload),
                            cwd=self.work,text=True,capture_output=True,check=True)
        return json.loads(proc.stdout)

    def get(self,key):
        return self.call('kb/resources.py','--db',DB,'get',payload=dict(id=key,rev=1,snapshot=PIN))

    def evaluate(self,item,facts,scope=None):
        return self.call('kb/resources.py','--db',DB,'evaluate',payload=dict(
            id=item['id'],rev=item['rev'],snapshot=PIN,scope=scope or item['scope'],facts=facts))

    @needs_old_schema
    def test_routed_budget_and_task_review(self):
        role='independent-technical-reviewer'
        self.assertNotIn('procedure',self.call('scripts/package.py','route',role))
        discussion=self.call('scripts/package.py','route',role,'--mode','discussion')
        self.assertIn('systems-review.md',discussion['profile'])
        local=self.call('scripts/package.py','route',role,'--mode','local-retrieval')
        self.assertIn('references/systems-review.md',local['procedure']['content'])
        hits=self.call('kb/resources.py','--db',DB,'discover',payload=dict(term='memory budget',publisher='ECSS',snapshot=PIN))
        key='R-ECSS-SW-MEMORY-MARGIN'
        self.assertIn(key,[h['id'] for h in hits])
        r=self.get(key)
        def qty(v,u='B'):return dict(value=v,unit=u)
        f=dict(free_bytes=qty(1024),total_bytes=qty(4096),reported_margin=qty(.25,'1'),allowance=qty(0))
        self.assertEqual(self.evaluate(r,f)['outcome'],'PASS')
        self.assertEqual(self.evaluate(r,dict(f,free_bytes=qty(1200)))['outcome'],'FAIL')
        converted=self.evaluate(r,dict(f,total_bytes=qty(4,'KiB')))
        self.assertEqual(converted['outcome'],'PASS')
        self.assertTrue(converted['conversions'])
        self.assertEqual(self.evaluate(r,dict(f,total_bytes=qty(4,'s')))['outcome'],'UNKNOWN')
        self.assertEqual(self.evaluate(r,f,'processing unit load budget')['outcome'],'NOT_APPLICABLE')
        task=self.get('R-ECSS-TEST-REPORT-TASK')
        facts=dict(planned_task='T-7',report_task='T-3',customer_agreed_period='30 days',is_submitted_in_period=True)
        result=self.evaluate(task,facts)
        self.assertEqual(result['outcome'],'FAIL')
        self.assertTrue(result['source']['locator'])
        self.assertEqual(self.evaluate(task,dict(facts,report_task='T-7'))['outcome'],'PASS')
        common=DB
        before=hashlib.sha256(common.read_bytes()).digest()
        localdb=self.work/'private.sqlite3'
        self.call('kb/resources.py','--db',DB,'private-init',localdb)
        self.call('kb/resources.py','--db',DB,'private-add',localdb,payload=dict(id='discrepancy',rev=1,access_scope='PROJECT',kind='decision',
             content='Fixture: return T-3 for reconciliation against T-7.',
             references=[dict(id=task['id'],rev=task['rev'],snapshot=PIN)]))
        self.assertEqual(self.call('kb/resources.py','--db',DB,'private-list',localdb,payload=dict(access_scope='PRIVATE')),[])
        self.assertEqual(hashlib.sha256(common.read_bytes()).digest(),before)

    @needs_old_schema
    def test_authority_of_indexed_passage(self):
        mit=self.get('R-MIT-ASSIGNMENT-HANDOFF')
        self.assertEqual(mit['citation']['publication_type'],'university teaching')
        self.assertEqual(self.evaluate(mit,{},'industrial qualification')['outcome'],'NOT_APPLICABLE')
        iso=self.get('R-ISO-SCOPE')
        self.assertEqual(iso['citation']['publication_type'],'public-scope-only')
        self.assertFalse(iso['checks'])
        self.assertIn('Clause text unavailable',iso['citation']['limits'])
        hb=self.get('R-ECSS-HB-REVERIFICATION')
        directive=self.get('R-NPR-UPDATE')
        self.assertIn('informative',hb['scope'])
        self.assertEqual(directive['citation']['publication_type'],'procedural requirements')
        self.assertIn('Appendix A',directive['citation']['locator'])
