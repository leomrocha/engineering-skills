"""Installed thermal replay for the published comparative simulation exception."""
from pathlib import Path
from decimal import Decimal
import json
import subprocess
import sys
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB as DB, needs_old_schema  # noqa: E402


class ComparativeSimulation(unittest.TestCase):
    @needs_old_schema
    def test_report_exception(self):
        def run(path,*args,data=None):
            p=subprocess.run([sys.executable,'-B',ROOT/path,*args],input=json.dumps(data),text=True,capture_output=True,check=True)
            return json.loads(p.stdout)
        role=run('scripts/package.py','route','simulation-expert','--mode','local-retrieval')
        self.assertEqual(role['procedure']['id'],'knowledge-search')
        pin=dict(id='R-EP950FF-MINIMUM-ZONE-TEMPERATURE',rev=1,snapshot='energyplus-950ff')
        resource=run('kb/resources.py','--db',DB,'get',data=pin)
        src=run('kb/resources.py','--db',DB,'source',data=pin)
        self.assertIn('ASHRAE140-Envelope-8.3.0-b45b06b780.pdf',src['original_url'])
        self.assertIn('Case 950FF, printed p. 14',src['citation']['locator'])
        values=dict(minimum_zone_temperature=-20.3,comparison_lower=-20.2,comparison_upper=-17.8)
        self.assertEqual(Decimal(str(values['comparison_lower']))-Decimal(str(values['minimum_zone_temperature'])),Decimal('0.1'))
        facts={k:dict(value=v,unit='°C') for k,v in values.items()}
        def evaluate(data,scope=resource['scope']):
            return run('kb/resources.py','--db',DB,'evaluate',data=dict(pin,scope=scope,facts=data))
        self.assertIn('conditioning',evaluate(facts)['missing_facts'])
        supplied=dict(facts,conditioning='no mechanical heating or cooling')
        self.assertEqual(evaluate(supplied)['outcome'],'PASS')
        self.assertEqual(evaluate(dict(facts,conditioning='mechanical heating'))['outcome'],'FAIL')
        self.assertEqual(evaluate(supplied,'measured office temperature')['outcome'],'NOT_APPLICABLE')
        guide=(ROOT/'skills/engineering-discussion/references/thermal-review.md').read_text()
        self.assertIn('passing replay confirms the transcription',guide)
