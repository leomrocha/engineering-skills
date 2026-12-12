"""Offline review of the level-rationale portion of a proposed civilian plan."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB as DB, needs_old_schema  # noqa: E402


def run(script, *args, data=None):
    result = subprocess.run([sys.executable, '-B', ROOT / script, *args], input=json.dumps(data),
                            text=True, capture_output=True, check=True)
    return json.loads(result.stdout)


class AssurancePlan(unittest.TestCase):
    @needs_old_schema
    def test_proposal_record(self):
        role = run('scripts/package.py', 'route', 'independent-technical-reviewer', '--mode', 'local-retrieval')
        self.assertEqual(role['procedure']['id'], 'knowledge-search')
        pin = dict(id='R-FAA-ASSURANCE-LEVEL-RATIONALE', rev=1, snapshot='faa-assurance-rationale')
        citation = run('kb/resources.py', '--db', DB, 'source', data=pin)['citation']
        self.assertEqual(citation['revision'], 'AC 20-174, 2011-09-30')
        self.assertEqual(citation['locator'], '§3(b), printed and PDF p. 2')
        self.assertIn('neither concurrence nor certification', citation['limits'])
        scope = run('kb/resources.py', '--db', DB, 'get', data=pin)['scope']
        levels = dict(functional_level='proposed in plan', item_level='proposed in plan')
        complete = dict(levels, basis='justification recorded')
        for context, facts, outcome in [(scope, complete, 'PASS'), (scope, levels, 'UNKNOWN'),
                                        (scope, dict(levels, basis='unjustified'), 'FAIL'),
                                        ('national authority oversight', complete, 'NOT_APPLICABLE')]:
            response = run('kb/resources.py', '--db', DB, 'evaluate', data=dict(pin, scope=context, facts=facts))
            self.assertEqual(response['outcome'], outcome)
            if outcome == 'UNKNOWN':
                self.assertIn('basis', response['missing_facts'])
