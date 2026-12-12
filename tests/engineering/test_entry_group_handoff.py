"""Installed architect replay of the published net assignable entry-group subtotal."""
from pathlib import Path
import json
import subprocess
import sys
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB as DB, needs_old_schema  # noqa: E402


class EntryGroup(unittest.TestCase):
    @needs_old_schema
    def test_required_area(self):
        def run(path,*args,data=None):
            p=subprocess.run([sys.executable,'-B',ROOT/path,*args],input=json.dumps(data),text=True,capture_output=True,check=True)
            return json.loads(p.stdout)
        role=run('scripts/package.py','route','architect','--mode','discussion')
        self.assertIn('building-programming.md',role['procedure']['content'])
        pin=dict(id='R-ARCH-WBDG-ENTRY-GROUP-SUBTOTAL',rev=1,snapshot='wbdg-entry-subtotal')
        guide=(ROOT/'skills/engineering-discussion/references/building-programming.md').read_text()
        self.assertIn(pin['id'],guide)
        resource=run('kb/resources.py','--db',DB,'get',data=pin)
        source=run('kb/resources.py','--db',DB,'source',data=pin)
        self.assertEqual(source['original_url'],'https://legacy.wbdg.org/files/pdfs/archprogramming_exhibit_a.pdf')
        self.assertIn('rows 1.1–1.5',source['citation']['locator'])
        facts={k:dict(value=v,unit='ft2') for k,v in [('vestibule',150),('lobby',500),('admissions',50),('store',420),('store_storage',80)]}
        facts['column']='required area'
        def result(f,scope=resource['scope']):
            return run('kb/resources.py','--db',DB,'evaluate',data=dict(pin,scope=scope,facts=f))
        good=result(facts)
        self.assertEqual((good['outcome'],good['calculation']['value'],good['calculation']['unit']),('PASS',1200,'ft2'))
        wrong=result(dict(facts,lobby=dict(value=240,unit='ft2')))
        self.assertEqual((wrong['outcome'],wrong['calculation']['value']),('FAIL',940))
        self.assertEqual(result(dict(facts,column='existing area'))['outcome'],'FAIL')
        self.assertEqual(result(dict(facts,lobby=dict(value=500,unit='m2')))['outcome'],'UNKNOWN')
        self.assertEqual(result(facts,scope='another museum')['outcome'],'NOT_APPLICABLE')
