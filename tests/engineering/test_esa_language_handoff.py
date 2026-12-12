"""Installed reviewer reproduces two historical ESA design-trade checks."""
from pathlib import Path
import json
import subprocess
import sys
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB as DB, needs_old_schema  # noqa: E402


class EsaLanguage(unittest.TestCase):
    @needs_old_schema
    def test_design_criteria_and_source(self):
        def run(path,*args,data=None):
            p=subprocess.run([sys.executable,'-B',ROOT/path,*args],input=json.dumps(data),text=True,capture_output=True,check=True)
            return json.loads(p.stdout)
        role=run('scripts/package.py','route','independent-technical-reviewer','--mode','local-retrieval')
        self.assertEqual(role['procedure']['id'],'knowledge-search')
        for key,keep,needed,value,locator in [
            ('MAINTENANCE-EXTENSION',dict(maintenance_basis='requirement compared'),'portability_impact','assessed','§2.4.5, printed p. 30, ESAC PDF p. 38, final paragraph'),
            ('MIXED-LANGUAGES',dict(platform_need='evaluated'),'maintenance_comparison','evaluated','§2.4.5, printed p. 30, ESAC PDF p. 38, paragraph beginning “While it may”')]:
            pin=dict(id='R-ESA-AD-DESIGN-TRADE-'+key,rev=1,snapshot='esa-ad-language')
            rec=run('kb/resources.py','--db',DB,'get',data=pin)
            original=run('kb/resources.py','--db',DB,'source',data=pin)
            self.assertEqual(original['citation']['locator'],locator)
            self.assertEqual(original['citation']['revision'],'PSS-05-04 Issue 1 Revision 1 (March 1995)')
            self.assertTrue(original['original_url'].startswith('https://archives.esac.esa.int/'))
            self.assertIn((original['original_url'],'eba6481faac578f25f6e7ce7695e0e6004c41cfde85f61755341be42acd19a93'),
                          [(r['url'],r['sha256']) for r in original['citation']['representations']])
            for facts,scope,expected in [(keep,rec['scope'],'UNKNOWN'),(dict(keep,**{needed:value}),rec['scope'],'PASS'),
                    (dict(keep,**{needed:'other'}),rec['scope'],'FAIL'),(keep,'building architecture','NOT_APPLICABLE')]:
                result=run('kb/resources.py','--db',DB,'evaluate',data=dict(pin,scope=scope,facts=facts))
                self.assertEqual(result['outcome'],expected)
                if expected=='UNKNOWN':self.assertIn(needed,result['missing_facts'])
