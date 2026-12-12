"""Reproduce the report's member calculations using the structural engineer route."""
import json
from pathlib import Path
import unittest
from .test_installed_fhwa_civil_review import DB, call, needs_old_schema


class FloorMemberReview(unittest.TestCase):
    @needs_old_schema
    def test_published_cases(self):
        route=call('scripts/package.py','route','structural-engineer','--mode','local-retrieval')
        self.assertEqual(route['procedure']['id'],'knowledge-search')
        root=Path(__file__).resolve().parents[2]
        snapshot='structural-floor-members'
        cases=[json.loads(line) for line in (root/'kb/engineering/depth'/snapshot/'cases.jsonl').read_text().splitlines()]
        values = {'SELF-WEIGHT':(3.105,'kN/m2'), 'LEVER-ARM':(191.09,'mm'),
                  'STEEL-AREA':(471.805981825841,'mm2/m'),'REACTION':(88.4390625,'kN/m'),
                  'FIXED-END':(0.10228333333333334,'kN m/m')}
        for kind,(value,unit) in values.items():
            identifier='R-JRC-FLOOR-'+kind
            selected=[case for case in cases if case['resource_id']==identifier]
            self.assertTrue({'PASS','UNKNOWN','NOT_APPLICABLE'} <= {c['expected'] for c in selected})
            for case in selected:
                with self.subTest(case=case['id']):
                    response=call('kb/resources.py','--db',DB,'evaluate',data=dict(id=identifier,rev=1,snapshot=snapshot,
                                  scope=case['scope'],facts=case['facts']))
                    self.assertEqual(response['outcome'],case['expected'])
                    if case['expected']=='PASS':
                        self.assertAlmostEqual(value,response['calculation']['value'],places=9)
                        self.assertEqual(unit,response['calculation']['unit'])
                        self.assertTrue(response['source']['locator'])
