"""Installed reviewer check of source arithmetic, repeated locators and decision scope."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB as DB, needs_old_schema  # noqa: E402
PIN='esa-13'


class EquationHandoff(unittest.TestCase):
    def call(self,script,*args,data=None):
        p=subprocess.run([sys.executable,'-B',ROOT/script,*args],input=json.dumps(data),text=True,capture_output=True,check=True)
        return json.loads(p.stdout)

    def get(self,key):
        return self.call('kb/resources.py','--db',DB,'get',data=dict(id=key,rev=1,snapshot=PIN))

    def calc(self,r,facts):
        return self.call('kb/resources.py','--db',DB,'evaluate',data=dict(id=r['id'],rev=1,snapshot=PIN,scope=r['scope'],facts=facts))

    @needs_old_schema
    def test_equations(self):
        role=self.call('scripts/package.py','route','independent-technical-reviewer','--mode','local-retrieval')
        self.assertEqual(role['procedure']['id'],'knowledge-search')
        availability=self.get('R-ESA-SR-ITEMS-AVAILABILITY')
        facts=dict(formula_basis='stated prose',mtbf=dict(value=30,unit='h'),mttr=dict(value=10,unit='h'))
        result=self.calc(availability,facts)
        self.assertEqual((result['calculation']['value'],result['calculation']['unit']),(.75,'1'))
        self.assertIn('2.4.12',result['source']['locator'])
        converted=self.calc(availability,dict(facts,mttr=dict(value=10,unit='min')))
        self.assertEqual(converted['outcome'],'PASS')
        self.assertAlmostEqual(converted['calculation']['value'],30/(30+10/60),places=12)
        self.assertTrue(converted['conversions'])
        for mttr in [None,dict(value=10,unit='m')]:
            self.assertEqual(self.calc(availability,dict(facts,mttr=mttr))['outcome'],'UNKNOWN')
        cyclo=self.get('R-ESA-AD-ITEMS-CYCLOMATIC')
        result=self.calc(cyclo,dict(formula_basis='stated prose',connected_single_component=True,
                                   edges=dict(value=4,unit='count'),nodes=dict(value=4,unit='count')))
        self.assertEqual((result['calculation']['value'],result['calculation']['unit']),(2,'count'))
        self.assertIn('+1',self.get('R-ESA-AD-ITEMS-CYCLO')['details']['interpretation'])
        practice=self.get('R-ESA-SR-ITEMS-PRACTICE-1')
        self.assertIn('does not establish current project compliance',practice['details']['interpretation'])

    @needs_old_schema
    def test_nasa_locator_and_example_shares(self):
        for tail in ('5','6'):
            for group,page in [('MANAGEMENT','165'),('AUDIT','174')]:
                r=self.get('R-SEH-NTRS-DETAIL-'+group+'-6-4-1-2-'+tail)
                self.assertIn('6.4.1.2.'+tail,r['citation']['locator'])
                self.assertIn(page,r['citation']['locator'])
                self.assertEqual(r['details']['source_representation_sha256'],'3153ae2e53e29452d5997efafe280a5f05cd21b43a047e988a17e1dd5207a38e')
        for kind,value in [('SPENT',30),('COMMITTED',150)]:
            r=self.get('R-SEH-NTRS-DETAIL-ILLUSTRATIVE-'+kind)
            facts=dict(example_budget=dict(value=200,unit='USD'),budget_basis='life-cycle cost',reported_cost=dict(value=value,unit='USD'))
            self.assertEqual(self.calc(r,facts)['outcome'],'PASS')
            self.assertEqual(self.calc(r,dict(facts,reported_cost=dict(value=1,unit='USD')))['outcome'],'FAIL')
