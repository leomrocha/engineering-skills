"""Exercise the structural engineer's offline reproduction of the JRC B2 example."""
import json
from pathlib import Path
import unittest
from .test_installed_fhwa_civil_review import call
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB as DB, needs_old_schema  # noqa: E402
SNAPSHOT = 'structural-footing-b2'


class StructuralFooting(unittest.TestCase):
    @needs_old_schema
    def test_worked_quantities_and_limits(self):
        role = call('scripts/package.py','route','structural-engineer','--mode','local-retrieval')
        self.assertEqual(role['procedure']['id'],'knowledge-search')
        folder = ROOT / 'kb/engineering/depth' / SNAPSHOT
        cases = [json.loads(line) for line in (folder / 'cases.jsonl').read_text().splitlines()]
        outputs = {'PRESSURE':(1.05,'MPa'), 'ROTATION':(8.5/6000,'1'), 'ELASTIC':(2.772,'mm')}
        for kind, (number, unit) in outputs.items():
            resource = 'R-JRC-B2-' + kind
            selected = [c for c in cases if c['resource_id']==resource]
            self.assertEqual(len(selected),6)
            for case in selected:
                with self.subTest(id=case['id']):
                    result = call('kb/resources.py','--db',DB,'evaluate',data=dict(id=resource,rev=1,snapshot=SNAPSHOT,scope=case['scope'],facts=case['facts']))
                    self.assertEqual(result['outcome'],case['expected'])
                    if case['expected']=='PASS':
                        self.assertAlmostEqual(result['calculation']['value'],number,places=12)
                        self.assertEqual(result['calculation']['unit'],unit)
                        self.assertIn('5.5',result['source']['locator'])
        scope = (folder/'scope.md').read_text()
        self.assertIn('0.0023',scope)
        self.assertIn('2.8 mm',scope)
        self.assertIn('national annex',scope.lower())
