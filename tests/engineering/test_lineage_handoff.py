"""Installed discipline handoffs with a fixed snapshot and private synthetic inputs."""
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
PIN='lineage-01'


class LineageHandoff(unittest.TestCase):
    def setUp(self):
        scratch=tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.cwd=Path(scratch.name)

    def cmd(self,script,*args,payload=None,ok=True):
        r=subprocess.run([sys.executable,'-B',ROOT/script,*args],input=json.dumps(payload),text=True,
                         capture_output=True,cwd=self.cwd)
        self.assertEqual(r.returncode==0,ok,r.stderr)
        return json.loads(r.stdout) if ok else r.stderr

    def resource(self,op,payload):
        return self.cmd('kb/resources.py','--db',DB,op,payload=payload)

    def get(self,key,snapshot=PIN):
        return self.resource('get',dict(id=key,rev=1,snapshot=snapshot))

    def evaluate(self,resource,facts):
        return self.resource('evaluate',dict(id=resource['id'],rev=resource['rev'],snapshot=PIN,
                                            scope=resource['scope'],facts=facts))

    @needs_old_schema
    def test_discipline_decisions_and_history(self):
        for role in ('mechanical-engineer','civil-engineer','independent-technical-reviewer'):
            self.assertNotIn('procedure',self.cmd('scripts/package.py','route',role))
            route=self.cmd('scripts/package.py','route',role,'--mode','discussion')
            self.assertEqual(route['procedure']['id'],'engineering-discussion')
            route=self.cmd('scripts/package.py','route',role,'--mode','local-retrieval')
            self.assertEqual(route['procedure']['id'],'knowledge-search')
        mass=self.get('R-SPEC-27-MASS')
        self.assertEqual(self.get(mass['id'],'specialists-01')['citation'],mass['citation'])
        result=self.evaluate(mass,dict(std_unc=dict(value=.35,unit='mg'),factor=dict(value=2,unit='1')))
        self.assertEqual((result['outcome'],result['calculation']['value'],result['calculation']['unit']),('PASS',.7,'mg'))
        bridge=self.get('R-SPEC-34-CORRECT')
        case=dict(complete_event=True,original_start='20250614',replacement_start='20250615',original_type='routine',replacement_type='routine')
        self.assertEqual(self.evaluate(bridge,case)['outcome'],'FAIL')
        self.assertEqual(self.evaluate(bridge,dict(case,replacement_start='20250614'))['outcome'],'PASS')
        rfc=self.get('R-SPEC-43-URI')
        uri=dict(base_uri='https://api.example.org/widget/456',instance_reference='example-instance',
                 resolved_uri='https://api.example.org/widget/example-instance')
        self.assertEqual(self.evaluate(rfc,uri)['outcome'],'PASS')
        self.assertEqual(self.evaluate(rfc,dict(uri,resolved_uri='https://api.example.org/foo/example-instance'))['outcome'],'FAIL')
        self.assertTrue(rfc['citation']['locator'])

    @needs_old_schema
    def test_lineage_authority_and_private_export_guard(self):
        nasa=self.get('L-NASA-representations')
        self.assertIn('One handbook edition',nasa['details']['source_count'])
        esa=self.get('L-ESA-PSS-lineage')
        self.assertIn('one named publishing series',esa['details']['source_count'])
        pair=self.get('L-source-trace-NASA-ECSS')
        self.assertEqual(pair['kind'],'reference')
        self.assertIn('unverified',pair['details']['independence'])
        self.assertEqual(self.evaluate(pair,{})['outcome'],'UNKNOWN')
        self.assertIn('agrees_with',[link['relation'] for link in pair['links']])
        primary=self.get('R-ECSS-SYSTEM-TRACE')
        self.assertTrue(primary['checks'])
        self.assertIn('adopts',primary['scope'])
        private=self.cwd/'private.sqlite3'
        common=DB
        before=hashlib.sha256(common.read_bytes()).digest()
        self.cmd('kb/resources.py','--db',DB,'private-init',private)
        self.cmd('kb/resources.py','--db',DB,'private-add',private,payload=dict(id='event',rev=1,kind='decision',access_scope='PROJECT',
            content='synthetic bridge discrepancy',references=[dict(id='R-SPEC-34-CORRECT',rev=1,snapshot=PIN)]))
        error=self.cmd('kb/catalog.py','--db',private,'jsonl',ok=False)
        self.assertIn('common',error)
        self.assertEqual(hashlib.sha256(common.read_bytes()).digest(),before)
