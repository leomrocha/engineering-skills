"""Installed selection, complete C.4 iteration, Appendix I routing and ESA paragraph retrieval."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB as DB, needs_old_schema  # noqa: E402
PIN='nasa-tolerance-22'


class FullC4(unittest.TestCase):
    def cmd(self,path,*args,data=None):
        r=subprocess.run([sys.executable,'-B',ROOT/path,*args],input=json.dumps(data),text=True,capture_output=True,check=True)
        return json.loads(r.stdout)

    @needs_old_schema
    def test_checklist_workflow(self):
        role=self.cmd('scripts/package.py','route','independent-technical-reviewer','--mode','local-retrieval')
        self.assertEqual(role['procedure']['id'],'knowledge-search')
        results=self.cmd('kb/resources.py','--db',DB,'discover',data=dict(term='R-SEH-NTRS-C4-ORDERED',method='exact',kind='checklist',snapshot=PIN))
        self.assertEqual(results[0]['id'],'R-SEH-NTRS-C4-ORDERED')
        req=dict(snapshot=PIN,items={'c4-q01':dict(facts=dict(ambiguity='criterion met'),evidence='fixture wording review R9/B'),
                                    'c4-q02':dict(reason='Fixture review limited to unresolved ambiguity.')})
        report=self.cmd('skills/knowledge-search/c4_review.py','--db',DB,data=req)
        rows=report['items']
        self.assertEqual([r['item'] for r in rows],['c4-q%02d'%i for i in range(1,54)])
        self.assertEqual(len({r['pin']['id'] for r in rows}),53)
        self.assertTrue(all(r['section'] and r['pin']['rev']==1 for r in rows))
        self.assertEqual([r['outcome'] for r in rows],['PASS','NOT_APPLICABLE']+['UNKNOWN']*51)
        self.assertTrue(rows[1]['skip_reason'])
        self.assertTrue(rows[-1]['missing'])
        key='R-SEH-NTRS-DETAIL-VV-ROUTE-6-1-2-1'
        pin=dict(id=key,rev=1,snapshot=PIN)
        resource=self.cmd('kb/resources.py','--db',DB,'get',data=pin)
        facts=dict(method='test',outline_entry='6.1.2.1',product_boundary='end item',purpose='verification')
        out=self.cmd('kb/resources.py','--db',DB,'evaluate',data=dict(pin,scope=resource['scope'],facts=facts))
        self.assertEqual(out['outcome'],'PASS')
        self.assertIn('Appendix I',out['source']['locator'])

    @needs_old_schema
    def test_esa_paragraph_to_primary(self):
        results=self.cmd('kb/resources.py','--db',DB,'discover',data=dict(term='required behavior independently of implementation',method='keyword',publisher='ESA',snapshot=PIN))
        hit=next(r for r in results if r['id']=='R-ESA-SR-PASSAGE-ccfaa1642e49da')
        pin=dict(id=hit['id'],rev=hit['rev'],snapshot=PIN)
        paragraph=self.cmd('kb/resources.py','--db',DB,'get',data=pin)
        original=self.cmd('kb/resources.py','--db',DB,'source',data=pin)
        digest=paragraph['details']['source_representation_sha256']
        self.assertEqual(digest,'9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22')
        self.assertIn((original['original_url'],digest),[(r['url'],r['sha256']) for r in original['citation']['representations']])
        link=next(l for l in paragraph['links'] if l['relation']=='related_to')
        target=self.cmd('kb/resources.py','--db',DB,'get',data=dict(id=link['target'],rev=link['rev'],snapshot=PIN))
        self.assertEqual(target['id'],'R-ESA-SR-ITEMS-MODEL-STRUCTURE')
        self.assertTrue(target['citation']['locator'])
