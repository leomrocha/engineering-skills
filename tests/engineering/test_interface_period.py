"""Read the third historical interface example from a clean offline installation."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB as DB, needs_old_schema  # noqa: E402


class InterfacePeriod(unittest.TestCase):
    @needs_old_schema
    def test_transcribed_period_and_units(self):
        def call(path,*args,data=None):
            p=subprocess.run([sys.executable,'-B',ROOT/path,*args],input=json.dumps(data),text=True,capture_output=True,check=True)
            return json.loads(p.stdout)
        self.assertEqual(call('scripts/package.py','route','independent-technical-reviewer','--mode','local-retrieval')['procedure']['id'],'knowledge-search')
        pin=dict(id='R-ESA-SR-INTERFACE-EXAMPLE-PERIOD',rev=1,snapshot='esa-interface-examples')
        r=call('kb/resources.py','--db',DB,'get',data=pin)
        src=call('kb/resources.py','--db',DB,'source',data=pin)
        self.assertEqual(src['citation']['locator'],'§2.4.3, interface requirement examples, printed p. 12, ESAC PDF p. 18')
        self.assertEqual(src['citation']['revision'],'PSS-05-03 Issue 1 Revision 1 (March 1995)')
        self.assertTrue(src['original_url'].startswith('https://archives.esac.esa.int/'))
        self.assertIn((src['original_url'],'9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22'),
                      [(s['url'],s['sha256']) for s in src['citation']['representations']])
        for scope,facts,result in [
            (r['scope'],{'report_period':{'unit':'s','value':15}},'PASS'),
            (r['scope'],{'report_period':{'unit':'s','value':16}},'FAIL'),
            # 15 min are 900 s, above the 15 s of the source. A length is no period.
            (r['scope'],{'report_period':{'unit':'min','value':15}},'FAIL'),
            (r['scope'],{'report_period':{'unit':'min','value':0.25}},'PASS'),
            (r['scope'],{'report_period':{'unit':'m','value':15}},'UNKNOWN'),
            (r['scope'],{},'UNKNOWN'),
            ('another project',{'report_period':{'unit':'s','value':15}},'NOT_APPLICABLE')]:
            response=call('kb/resources.py','--db',DB,'evaluate',data=dict(pin,scope=scope,facts=facts))
            self.assertEqual(response['outcome'],result)
            if facts.get('report_period',{}).get('unit')=='min':self.assertTrue(response['conversions'])
