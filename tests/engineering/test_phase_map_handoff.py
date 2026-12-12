"""Installed research and review paths over two independently scoped books."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB as DB, needs_old_schema  # noqa: E402
PIN='nasa-map-14'


class PhaseMapHandoff(unittest.TestCase):
    def cmd(self,script,*args,data=None):
        run=subprocess.run([sys.executable,'-B',ROOT/script,*args],input=json.dumps(data),capture_output=True,text=True,check=True)
        return json.loads(run.stdout)

    def get(self,key,rev=1,snapshot=PIN):
        return self.cmd('kb/resources.py','--db',DB,'get',data=dict(id=key,rev=rev,snapshot=snapshot))

    def evaluate(self,item,facts):
        return self.cmd('kb/resources.py','--db',DB,'evaluate',data=dict(id=item['id'],rev=item['rev'],snapshot=PIN,
                         scope=item['scope'],facts=facts))

    @needs_old_schema
    def test_historical_phase_gates(self):
        role=self.cmd('scripts/package.py','route','independent-technical-reviewer','--mode','local-retrieval')
        self.assertEqual(role['procedure']['id'],'knowledge-search')
        sr=self.get('R-ESA-SR-ITEMS-OPEN-ACTIONS')
        ad=self.get('R-ESA-AD-ITEMS-RID-CLOSURE')
        sr_facts=dict(accepted_residual_action_basis='minor or agreed solution',review_cycle_decision='explicit meeting decision')
        ad_facts=dict(all_RIDs='agreed disposition',next_phase='explicit review decision')
        self.assertEqual(self.evaluate(sr,sr_facts)['outcome'],'PASS')
        self.assertEqual(self.evaluate(ad,ad_facts)['outcome'],'PASS')
        self.assertEqual(self.evaluate(ad,sr_facts)['outcome'],'UNKNOWN')
        self.assertIn('all_RIDs',self.evaluate(ad,dict(next_phase='explicit review decision'))['missing_facts'])
        self.assertIn('PSS-05-03',sr['citation']['revision'])
        self.assertIn('PSS-05-04',ad['citation']['revision'])

    @needs_old_schema
    def test_map_navigation_and_authority(self):
        role=self.cmd('scripts/package.py','route','research-clerk','--mode','local-retrieval')
        self.assertEqual(role['procedure']['id'],'knowledge-search')
        key='R-SEH-NTRS-DETAIL-CAPTION-26'
        current=self.get(key,2)
        prior=self.get(key,1,'nasa-caption-13')
        self.assertEqual(current['citation']['section_id'],prior['citation']['section_id'])
        self.assertFalse({'uses','produces'} & {link['relation'] for link in prior['links']})
        expected={'uses':'Customer flowdown requirements','produces':'Validated stakeholder expectations'}
        linked={}
        for edge in current['links']:
            if edge['relation'] in expected:
                target=self.get(edge['target'],edge['rev'])
                linked[edge['relation']]=target['title']
                self.assertTrue(target['citation']['locator'])
                self.assertEqual(target['citation']['edition_id'],current['citation']['edition_id'])
        self.assertEqual(linked,expected)
        authority=self.get('R-SEH-INTRO-AUTHORITY')
        decision=self.evaluate(authority,dict(applicable_directive_checked=True))
        self.assertIn('center_instructions_checked',decision['missing_facts'])
        self.assertEqual(decision['outcome'],'UNKNOWN')
