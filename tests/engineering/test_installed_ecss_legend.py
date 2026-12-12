"""Exercise the installed reviewer workflow using synthetic matrix observations."""
import json
from pathlib import Path
import re
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB as DB, needs_old_schema  # noqa: E402


def run(script, *args, data=None):
    result = subprocess.run([sys.executable, '-B', str(ROOT / script), *args],
                            input=json.dumps(data), capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


class InstalledLegend(unittest.TestCase):
    @needs_old_schema
    def test_matrix(self):
        role = run('scripts/package.py', 'route', 'independent-technical-reviewer',
                   '--mode', 'local-retrieval')
        self.assertEqual(role['procedure']['id'], 'knowledge-search')
        guide = (ROOT / 'skills/knowledge-search/SKILL.md').read_text()
        self.assertIn('cannot modify the requirement', guide)
        self.assertIn('keep the project decision open', guide)
        resources = dict(re.findall(r'^\| (\S+) \| (R-ECSS-MATRIX-[A-Z-]+) \|', guide, re.M))
        cases = [
            ('X', {'legend_disposition': 'applicable at this product type'}),
            ('-', {'legend_disposition': 'not applicable at this product type'}),
            ('//', {'legend_disposition': 'determine during tailoring'}),
            ('>>', {'applicable_level': 'lower product type',
                    'tailoring_owner_if_needed': 'customer of the lower product type'}),
            ('X1', {'legend_disposition': 'applicable except in the specified case',
                    'comment_use': 'use the matching numbered comment to identify exclusion criteria'}),
            ('//2', {'legend_disposition': 'determine during tailoring',
                     'comment_use': 'use the matching numbered comment as tailoring guidance'}),
        ]
        for cell, facts in cases:
            family = re.sub(r'\d+$', '#', cell)
            pin = dict(id=resources[family], rev=1, snapshot='ecss-legend')
            info = run('kb/resources.py', '--db', DB, 'get', data=pin)
            source = run('kb/resources.py', '--db', DB, 'source', data=pin)['citation']
            self.assertIn('Table 7-1', source['locator'])
            self.assertIn('2017', source['revision'])
            def evaluate(inputs):
                return run('kb/resources.py', '--db', DB, 'evaluate',
                           data=dict(pin, scope=info['scope'], facts=inputs))['outcome']
            self.assertEqual(evaluate(facts), 'PASS', cell)
            if cell == '//':
                self.assertEqual(evaluate({'legend_disposition': 'applicable at this product type'}), 'FAIL')
            if cell == '//2':
                self.assertEqual(evaluate({'legend_disposition': 'determine during tailoring'}), 'UNKNOWN')
                self.assertEqual(evaluate(dict(facts, comment_use='modify requirement')), 'FAIL')
