"""Fresh-install check of historical NASA appendix context and scoped decisions."""
from pathlib import Path
import json
import subprocess
import sys
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB as DB, needs_old_schema  # noqa: E402
PIN='nasa-back-passages'
URL='https://ntrs.nasa.gov/api/citations/20170001761/downloads/20170001761.pdf'
SHA='3153ae2e53e29452d5997efafe280a5f05cd21b43a047e988a17e1dd5207a38e'


class AppendixHandoff(unittest.TestCase):
    def call(self,path,*args,payload=None):
        p=subprocess.run([sys.executable,'-B',ROOT/path,*args],input=json.dumps(payload),text=True,capture_output=True,check=True)
        return json.loads(p.stdout)

    @needs_old_schema
    def test_appendix_reader(self):
        route=self.call('scripts/package.py','route','independent-technical-reviewer','--mode','local-retrieval')
        self.assertEqual(route['procedure']['id'],'knowledge-search')
        cases=[
            ('G','dbe13dd01d6e2d8d','TRL2',dict(proposed_system_level=2,reviewed_element_level=2),'reviewed_element_level'),
            ('J','f9078b2c11a9ea53','MASS',dict(mass_margin_planned=True),'mass_margin_planned')]
        for appendix,passage,rule,facts,missing in cases:
            with self.subTest(appendix=appendix):
                p=dict(id='R-SEH-NTRS-PASSAGE-'+passage,rev=1,snapshot=PIN)
                ref=self.call('kb/resources.py','--db',DB,'get',payload=p)
                result=self.call('kb/resources.py','--db',DB,'evaluate',payload=dict(p,scope=ref['scope'],facts={}))
                self.assertEqual(result['outcome'],'UNKNOWN')
                src=self.call('kb/resources.py','--db',DB,'source',payload=p)
                self.assertEqual(src['original_url'],URL)
                self.assertIn((URL,SHA),[(r['url'],r['sha256']) for r in src['citation']['representations']])
                self.assertIn('Appendix '+appendix,src['citation']['locator'])
                self.assertIn('layout lines',src['citation']['locator'])
                target=dict(id='R-SEH-NTRS-APPX-'+rule,rev=1,snapshot=PIN)
                check=self.call('kb/resources.py','--db',DB,'get',payload=target)
                q=dict(target,scope=check['scope'])
                self.assertEqual(self.call('kb/resources.py','--db',DB,'evaluate',payload=dict(q,facts=facts))['outcome'],'PASS')
                without={k:v for k,v in facts.items() if k!=missing}
                outcome=self.call('kb/resources.py','--db',DB,'evaluate',payload=dict(q,facts=without))
                self.assertEqual(outcome['outcome'],'UNKNOWN')
                self.assertIn(missing,outcome['missing_facts'])
