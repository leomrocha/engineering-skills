"""Offline desk review of an agreement after unplanned disassembly."""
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
    result = subprocess.run(command, input=json.dumps(data), capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


class Reverification(unittest.TestCase):
    @needs_old_schema
    def test_agreement(self):
        route = run('scripts/package.py', 'route', 'independent-technical-reviewer',
                    '--mode', 'local-retrieval')
        self.assertEqual(route['procedure']['id'], 'knowledge-search')
        pin = dict(id='R-ECSS-REVERIFICATION-UNPLANNED-DISASSEMBLY', rev=1,
                   snapshot='ecss-reverification')
        record = run('kb/resources.py', '--db', DB, 'get', data=pin)
        citation = run('kb/resources.py', '--db', DB, 'source', data=pin)['citation']
        self.assertEqual(citation['locator'], '§5.4.3(a), item 2, printed p. 25')
        complete = dict(customer_agreement='recorded', extent_set_by='supplier')
        for observations, outcome in [(complete, 'PASS'), ({'extent_set_by': 'supplier'}, 'UNKNOWN'),
                                      (dict(complete, extent_set_by='customer'), 'FAIL'),
                                      ({'test_run': True, 'closed': True}, 'UNKNOWN')]:
            response = run('kb/resources.py', '--db', DB, 'evaluate', data=dict(pin, scope=record['scope'],
                                                                     facts=observations))
            self.assertEqual(response['outcome'], outcome)
