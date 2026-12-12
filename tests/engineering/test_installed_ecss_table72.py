"""Installed independent reviewer performing a synthetic ECSS Table 7-2 desk check."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB as DB, needs_old_schema  # noqa: E402


def run(script, *args, data=None):
    command = [sys.executable, '-B', str(ROOT / script), *args]
    result = subprocess.run(command, input=json.dumps(data), text=True, capture_output=True, check=True)
    return json.loads(result.stdout)


class TableAddress(unittest.TestCase):
    @needs_old_schema
    def test_lookup_and_subitem_selection(self):
        route = run('scripts/package.py', 'route', 'independent-technical-reviewer', '--mode', 'local-retrieval')
        self.assertIn('authorized project owner decides tailoring', route['procedure']['content'])
        def lookup(row, product):
            return run('kb/table72.py', row, product)
        product = 'space segment equipment'
        address = lookup('5.2.2a', product)
        self.assertEqual((address['page'], address['status']), (40, 'tested_passage'))
        self.assertEqual(lookup('5.2.2a', 'space system')['status'], 'inventory_only')
        for column in ('ground segment equipment', 'ground segment element and subsystem'):
            blank = lookup('5.2.3.7a', column)
            self.assertEqual((blank['page'], blank['status']), (42, 'blank_unknown'))
            expected = ['R-ECSS-MATRIX-5-2-3-7A-GROUND'] if column == 'ground segment equipment' else []
            self.assertEqual(blank['resource_ids'], expected)
        sources = address['resource_ids']
        self.assertEqual(sources, ['R-ECSS-MATRIX-5-2-2A1-EQUIPMENT', 'R-ECSS-MATRIX-5-2-2A2-EQUIPMENT'])
        cases = [(sources[0], dict(upper_trace_source='provided by upper layer', disposition='subitem 1 excluded by comment')),
                 (sources[1], dict(lower_requirements='none', disposition='subitem 2 excluded by comment'))]
        for rid, facts in cases:
            pin = dict(id=rid, rev=1, snapshot='ecss-matrix-exceptions')
            scope = run('kb/resources.py', '--db', DB, 'get', data=pin)['scope']
            for observed, outcome in [(facts, 'PASS'), ({'disposition': facts['disposition']}, 'UNKNOWN')]:
                self.assertEqual(run('kb/resources.py', '--db', DB, 'evaluate', data=dict(pin, scope=scope, facts=observed))['outcome'], outcome)
        later = lookup('5.2.3.1c', 'launch segment equipment')
        self.assertEqual(later['page'], 41)
        new = dict(id=later['resource_ids'][0], rev=1, snapshot='ecss-matrix-exceptions')
        self.assertIn('5.2.3.1c', run('kb/resources.py', '--db', DB, 'source', data=new)['citation']['locator'])
        with self.assertRaises(subprocess.CalledProcessError):
            run('kb/resources.py', '--db', DB, 'get', data=dict(new, snapshot='ecss-matrix-equipment'))

    @needs_old_schema
    def test_annex_product_columns(self):
        scenarios = [
            ('Annex P', 'space system', '-', 'not applicable in this matrix cell'),
            ('Annex P', 'space segment element and subsystem', 'X', 'applicable in this matrix cell'),
            ('Annex P', 'space segment equipment', '//', 'resolve during project tailoring'),
            ('5.2.3.7a', 'ground segment equipment', 'visibly blank', 'seek clarification; no cell disposition'),
        ]
        for row, column, mark, reading in scenarios:
            address = run('kb/table72.py', row, column)
            pin = dict(id=address['resource_ids'][0], rev=1, snapshot='ecss-annex-product-manual')
            scope = run('kb/resources.py', '--db', DB, 'get', data=pin)['scope']
            source = run('kb/resources.py', '--db', DB, 'source', data=pin)['citation']
            self.assertIn(str(address['page']), source['locator'])
            facts = dict(observed_cell=mark, recorded_disposition=reading)
            value = run('kb/resources.py', '--db', DB, 'evaluate', data=dict(pin, scope=scope, facts=facts))
            self.assertEqual(value['outcome'], 'PASS')
            if mark == 'visibly blank':
                wrong = dict(observed_cell='-', recorded_disposition='not applicable in this matrix cell')
                value = run('kb/resources.py', '--db', DB, 'evaluate', data=dict(pin, scope=scope, facts=wrong))
                self.assertEqual(value['outcome'], 'FAIL')
