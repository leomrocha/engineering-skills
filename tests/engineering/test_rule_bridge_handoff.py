"""Replay resource and historical rule pins at the installed consumer entry points."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB as DB, needs_old_schema  # noqa: E402
PIN='legacy-rule-bridge'


class RuleBridgeHandoff(unittest.TestCase):
    def call(self,script,*args,data=None):
        r=subprocess.run([sys.executable,'-B',ROOT/script,*args],text=True,capture_output=True,
                         input=json.dumps(data),check=True)
        return json.loads(r.stdout)

    def resource(self,op,**args):
        return self.call('kb/resources.py','--db',DB,op,data=args)

    @needs_old_schema
    def test_fhwa_trace_from_observations(self):
        route=self.call('scripts/package.py','route','civil-engineer','--mode','local-retrieval')
        self.assertIn('R-PIN-trace-v1',route['procedure']['content'])
        pin=dict(id='R-PIN-trace-v1',rev=1,snapshot=PIN)
        hits=self.resource('discover',term=pin['id'],method='exact',snapshot=PIN)
        self.assertIn(pin['id'],[r['id'] for r in hits])
        q=dict(pin,scope='its',facts=dict(method_assigned=True,parent_link=True))
        a=self.resource('evaluate',**q)
        self.assertEqual(a['outcome'],'PASS')
        proof=a['rule_proof']
        steps=proof['derivation']
        self.assertEqual([(s['rule']['id'],s['rule']['version']) for s in steps],[('method',1),('trace',1)])
        self.assertTrue(all(s['citation']['section_id'] and s['citation']['edition_id'] for s in steps))
        self.assertEqual(a,self.resource('evaluate',**q))
        unknown=self.resource('evaluate',**dict(q,facts=dict(parent_link=True)))
        self.assertEqual(unknown['outcome'],'UNKNOWN')
        self.assertIn('method_assigned',unknown['missing_facts'])

    @needs_old_schema
    def test_two_nist_thresholds_and_earlier_snapshot(self):
        self.call('scripts/package.py','route','independent-technical-reviewer','--mode','local-retrieval')
        def check(id_,facts,expected):
            pin=dict(id=id_,rev=1,snapshot=PIN)
            r=self.resource('get',**pin)
            q=dict(pin,scope=r['scope'],facts=facts)
            now=self.resource('evaluate',**q)
            then=self.resource('evaluate',**dict(q,snapshot='nist-eda-02'))
            self.assertEqual(now['outcome'],expected)
            self.assertEqual(now,then)
            return now['source']['locator']
        ch2=check('R-SPEC-25-CHECK-BASE',dict(historical_check_standard_count=100,baseline_statistic='historical mean'),'PASS')
        q=dict(independent_observations=100,period_covers_relevant_process_variation=True,time_ordered_location_and_spread='stable')
        ch6=check('R-SPEC-25-STABILITY',q,'FAIL')
        check('R-SPEC-25-STABILITY',dict(q,independent_observations=101),'PASS')
        self.assertNotEqual(ch2,ch6)
