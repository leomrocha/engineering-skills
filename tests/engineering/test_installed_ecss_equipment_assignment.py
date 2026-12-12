"""Select a pinned ECSS branch using synthetic equipment assignment observations."""
import unittest
from .test_installed_faa_assurance_levels import DB, run, needs_old_schema


class EquipmentAssignment(unittest.TestCase):
    @needs_old_schema
    def test_assignment_branches(self):
        route = run('scripts/package.py', 'route', 'independent-technical-reviewer', '--mode', 'local-retrieval')
        self.assertIn('If assignment evidence is missing, report UNKNOWN', route['procedure']['content'])
        address = run('kb/table72.py', '5.2.1b', 'space segment equipment')
        self.assertEqual(address['source_edition'], 'ECSS-E-ST-10C Rev.1, 2017-02-15')
        self.assertEqual(address['page'], 40)
        pins = {p['id']: p for p in address['resource_pins']}
        cases = [
            ('R-ECSS-MATRIX-5-2-1B-EQUIPMENT', 'ecss-matrix-equipment', 'lower_elements_under_supplier',
             dict(lower_elements_under_supplier='none', disposition='excluded by comment')),
            ('R-ECSS-MATRIX-5-2-1B-EQUIPMENT-ORDINARY', 'ecss-equipment-ordinary', 'lower_element_assignment',
             dict(lower_element_assignment='at least one lower-level element within supplier engineering responsibility',
                  recorded_disposition='applicable at the equipment level')),
        ]
        for rid, snapshot, assignment, observations in cases:
            pin = pins[rid]
            self.assertEqual((pin['snapshot'], pin['rev']), (snapshot, 1))
            scope = run('kb/resources.py', '--db', DB, 'get', data=pin)['scope']
            for facts, expected in [(observations, 'PASS'),
                                    ({k: v for k, v in observations.items() if k != assignment}, 'UNKNOWN')]:
                result = run('kb/resources.py', '--db', DB, 'evaluate', data=dict(pin, scope=scope, facts=facts))
                self.assertEqual(result['outcome'], expected)
                if expected == 'UNKNOWN':
                    self.assertIn(assignment, result['missing_facts'])
