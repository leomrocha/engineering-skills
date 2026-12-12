"""Installed civilian project desk review of a double-chevron ECSS matrix cell."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB as DB, needs_old_schema  # noqa: E402


class LowerProduct(unittest.TestCase):
    @needs_old_schema
    def test_cell(self):
        def run(path,*args,data=None):
            p=subprocess.run([sys.executable,'-B',ROOT/path,*args],input=json.dumps(data),text=True,capture_output=True,check=True)
            return json.loads(p.stdout)
        route=run('scripts/package.py','route','independent-technical-reviewer','--mode','local-retrieval')
        self.assertEqual(route['procedure']['id'],'knowledge-search')
        pin=dict(id='R-ECSS-MATRIX-LOWER-PRODUCT',rev=1,snapshot='ecss-lower-product')
        rec=run('kb/resources.py','--db',DB,'get',data=pin)
        src=run('kb/resources.py','--db',DB,'source',data=pin)
        self.assertEqual(src['citation']['locator'],'§7, Table 7-1, applicability status, printed p. 39')
        self.assertIn('2017',src['citation']['revision'])
        facts=dict(applicable_level='lower product type')
        complete=dict(facts,tailoring_owner_if_needed='customer of the lower product type')
        wrong=dict(facts,tailoring_owner_if_needed='supplier of the lower product type')
        cases=[(rec['scope'],complete,'PASS'),(rec['scope'],facts,'UNKNOWN'),(rec['scope'],wrong,'FAIL')]
        for other in ('X','-','//','X1','//1'):
            cases.append((rec['scope'].replace('>>',other),complete,'NOT_APPLICABLE'))
        for scope,observations,expected in cases:
            result=run('kb/resources.py','--db',DB,'evaluate',data=dict(pin,scope=scope,facts=observations))
            self.assertEqual(result['outcome'],expected)
            if expected=='UNKNOWN':self.assertIn('tailoring_owner_if_needed',result['missing_facts'])
