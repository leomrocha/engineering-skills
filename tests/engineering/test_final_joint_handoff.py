"""Installed commissioning, simulation, review and statistical decision handoffs."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB as DB, needs_old_schema  # noqa: E402
PIN='systems-final-06'


class FinalJointHandoff(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd=Path(tmp.name)

    def call(self,script,*args,payload=None):
        p=subprocess.run([sys.executable,'-B',ROOT/script,*args],text=True,capture_output=True,
                         cwd=self.cwd,input=json.dumps(payload),check=True)
        return json.loads(p.stdout)

    def route(self,role):
        self.assertNotIn('procedure',self.call('scripts/package.py','route',role))
        for mode,expected in [('discussion','engineering-discussion'),('local-retrieval','knowledge-search')]:
            proc=self.call('scripts/package.py','route',role,'--mode',mode)
            self.assertEqual(proc['procedure']['id'],expected)

    def get(self,key,rev=1,snapshot=PIN):
        return self.call('kb/resources.py','--db',DB,'get',payload=dict(id=key,rev=rev,snapshot=snapshot))

    def check(self,r,facts,expected):
        out=self.call('kb/resources.py','--db',DB,'evaluate',payload=dict(
            id=r['id'],rev=r['rev'],snapshot=PIN,scope=r['scope'],facts=facts))
        self.assertEqual(out['outcome'],expected)
        self.assertEqual(out['source']['locator'],r['citation']['locator'])
        return out

    @needs_old_schema
    def test_building_and_energy(self):
        self.route('architect')
        self.route('simulation-expert')
        frequency=self.get('R-EP-OUTPUT-TIMESTEP')
        self.check(frequency,dict(frequency='Detailed'),'PASS')
        self.check(frequency,dict(frequency='Timestep'),'FAIL')
        acceptance=self.get('R-CX-OPR-REVISION')
        self.check(acceptance,dict(revision='OPR-B',accepted_by_owner_or_representative=True),'PASS')
        self.check(acceptance,dict(revision='OPR-B'),'UNKNOWN')
        defer=self.get('R-CX-SEASONAL-DEFER')
        self.check(defer,dict(condition='fixture cold weather',deferred_test_scheduled=True),'PASS')
        self.check(defer,dict(condition='fixture cold weather',deferred_test_scheduled=False),'FAIL')
        guide=(ROOT/'skills/engineering-discussion/references/building-programming.md').read_text()
        self.assertIn('leaves the functional test open',guide)
        md=ROOT/'kb/engineering/markdown/R-CX-SEASONAL-DEFER-v1.md'
        self.assertIn(defer['checklist'][0]['criterion'],md.read_text())

    @needs_old_schema
    def test_review_and_scatter(self):
        self.route('independent-technical-reviewer')
        old=self.get('R-MCO2-VALIDATE',1,'lineage-01')
        new=self.get('R-MCO2-VALIDATE',2)
        self.assertIn('Section 5',old['citation']['locator'])
        self.assertIn('Section 6',new['citation']['locator'])
        self.assertEqual(old['citation']['edition_id'],new['citation']['edition_id'])
        self.check(new,dict(interface_validation_process='plan Q'),'UNKNOWN')
        r=self.get('R-SPEC-25-SCATTER')
        facts=dict(pairing='matched observations',x_unit='temperature in °C',y_unit='length in mm')
        self.check(r,dict(facts,claim='association'),'PASS')
        self.check(r,dict(facts,claim='cause proved'),'FAIL')
        self.check(r,facts,'UNKNOWN')
        self.assertEqual(list(self.cwd.iterdir()),[])
