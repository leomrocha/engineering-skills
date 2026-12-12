"""Offline installed architect handoff with synthetic observations and publisher pins."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB as DB, needs_old_schema  # noqa: E402
PIN = 'building-thermal-01'


class ThermalHandoff(unittest.TestCase):
    def setUp(self):
        work=tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work=Path(work.name)

    def call(self,script,*args,payload=None):
        result=subprocess.run([sys.executable,'-B',ROOT/script,*args],input=json.dumps(payload),
                              text=True,capture_output=True,cwd=self.work,check=True)
        return json.loads(result.stdout)

    def check(self,resource,scenarios):
        pin=dict(id='R-THERM-'+resource,rev=1,snapshot=PIN)
        rec=self.call('kb/resources.py','--db',DB,'get',payload=pin)
        for facts,outcome,scope in scenarios:
            answer=self.call('kb/resources.py','--db',DB,'evaluate',payload=dict(pin,facts=facts,scope=scope or rec['scope']))
            self.assertEqual(answer['outcome'],outcome,(resource,facts))
            self.assertEqual(answer['source']['locator'],rec['citation']['locator'])
            self.assertEqual(answer['source']['edition_id'],rec['citation']['edition_id'])
        return rec['citation']

    @needs_old_schema
    def test_installed_architect_model_input_handoff(self):
        self.assertNotIn('procedure', self.call('scripts/package.py','route','architect'))
        role=self.call('scripts/package.py','route','architect','--mode','discussion')
        self.assertIn('references/thermal-review.md',role['procedure']['content'])
        self.assertIn('thermal-review.md',role['profile'])
        self.assertEqual(self.call('scripts/package.py','route','architect','--mode','local-retrieval')['procedure']['id'],'knowledge-search')
        hits=self.call('kb/resources.py','--db',DB,'discover',payload=dict(term='weather',snapshot=PIN))
        self.assertIn('R-THERM-WEATHER-RUN',[r['id'] for r in hits])
        r=self.check('WEATHER-RUN',[
            (dict(weather_run_enabled=True,included_period='fixture July'),'PASS',None),
            (dict(weather_run_enabled=False,included_period='fixture July'),'FAIL',None),
            (dict(weather_run_enabled=True),'UNKNOWN',None)])
        self.assertEqual(r['revision'],'v24.1.0')
        self.check('OS-FRACTION',[(dict(fraction=0.4),'PASS',None),(dict(fraction=1.05),'FAIL',None)])
        self.check('B9-OUTPUTS',[(dict(all_available_specified_outputs_compared=False),'FAIL',None),
                                (dict(all_available_specified_outputs_compared=True),'NOT_APPLICABLE','unrelated site audit')])
        self.check('LBL-STANDARD',[(dict(comparison_reference='ANSI/ASHRAE Standard 140-2007'),'PASS',None),
                                   (dict(comparison_reference='ANSI/ASHRAE Addendum a to Standard 140-2017'),'FAIL',None)])
        self.assertEqual(list(self.work.iterdir()),[])

    @needs_old_schema
    def test_published_benchmark_and_project_observation(self):
        db=DB
        before=hashlib.sha256(db.read_bytes()).digest()
        def qty(v,u):return dict(annual_gas_savings=dict(value=v,unit=u))
        r=self.check('EX-AIRSEAL',[(qty(12.43,'million Btu/y'),'PASS',None),
                                   (qty(24.16,'million Btu/y'),'PASS',None),
                                   (qty(26,'million Btu/y'),'FAIL',None),
                                   (qty(19,'kW'),'UNKNOWN',None),
                                   (qty(19,'million Btu/y'),'NOT_APPLICABLE','project utility meter comparison')])
        self.assertIn('Table 1',r['locator'])
        for value in ('20.28','18.93','18.15'):self.assertIn(value,r['statement_text'])
        self.assertIn('published simulated results',(ROOT/'skills/engineering-discussion/references/thermal-review.md').read_text())
        self.assertEqual(hashlib.sha256(db.read_bytes()).digest(),before)
