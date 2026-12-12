"""Simulated desk review of an integration inventory and one identified fixture part."""
from pathlib import Path
import json
import subprocess
import sys
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB as DB, needs_old_schema  # noqa: E402
PIN='nasa-h-integration'


class IntegrationInventory(unittest.TestCase):
    @needs_old_schema
    def test_h2_h3(self):
        def run(path,*args,req=None):
            out=subprocess.run([sys.executable,'-B',ROOT/path,*args],input=json.dumps(req),capture_output=True,text=True,check=True)
            return json.loads(out.stdout)
        self.assertEqual(run('scripts/package.py','route','mechanical-engineer','--mode','local-retrieval')['procedure']['id'],'knowledge-search')
        def check(number,facts,expected):
            pin=dict(id='R-SEH-NTRS-DETAIL-INTEGRATION-FIELD-'+str(number),rev=1,snapshot=PIN)
            r=run('kb/resources.py','--db',DB,'get',req=pin)
            ans=run('kb/resources.py','--db',DB,'evaluate',req=dict(pin,scope=r['scope'],facts=facts))
            self.assertEqual(ans['outcome'],expected)
            self.assertIn('H.'+('2' if number==1 else '3'),ans['source']['locator'])
            return ans
        check(1,dict(purchased_subsystems='included',developed_subsystems='included'),'PASS')
        self.assertIn('developed_subsystems',check(1,dict(purchased_subsystems='included'),'UNKNOWN')['missing_facts'])
        # The project fixture provides two trays, each requiring three copies of P-7.
        expected=2*3
        def listed(tags):
            return dict(value=sum(t=='P-7' for t in tags),unit='pieces')
        planned=dict(part_number='identified',expected_quantity=dict(value=expected,unit='pieces'))
        counted=['P-7']*6+['P-9']
        check(7,dict(planned,listed_quantity=listed(counted)),'PASS')
        check(7,dict(planned,listed_quantity=listed(counted[1:])),'FAIL')
        self.assertIn('listed_quantity',check(7,planned,'UNKNOWN')['missing_facts'])
