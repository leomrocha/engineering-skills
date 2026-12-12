"""Follow ESA's shared-change practice in a synthetic civilian study."""
from .test_installed_ecss_reverification import DB, run, needs_old_schema
import unittest


class SharedChange(unittest.TestCase):
    @needs_old_schema
    def test_collective_assessment(self):
        role = run('scripts/package.py', 'route', 'independent-technical-reviewer', '--mode', 'local-retrieval')
        self.assertEqual(role['procedure']['id'], 'knowledge-search')
        pin = dict(id='R-ESA-CDF-PRACTICE-SHARED-CHANGE', rev=1, snapshot='esa-cdf-shared-change')
        origin = run('kb/resources.py', '--db', DB, 'source', data=pin)
        self.assertEqual(origin['original_url'], 'https://www.esa.int/articles/what-is-concurrent-engineering')
        self.assertEqual(origin['citation']['publication_type'], 'practice description')
        self.assertIn('no mandatory workflow or approval', origin['citation']['limits'])
        scope = run('kb/resources.py', '--db', DB, 'get', data=pin)['scope']
        inputs = dict(cross_discipline_effect='identified', impact_assessment='collective')
        for context, facts, expected in [
            (scope, inputs, 'PASS'),
            (scope, {'cross_discipline_effect': 'identified'}, 'UNKNOWN'),
            (scope, dict(inputs, impact_assessment='single discipline'), 'FAIL'),
            ('different study practice', inputs, 'NOT_APPLICABLE'),
        ]:
            result = run('kb/resources.py', '--db', DB, 'evaluate', data=dict(pin, scope=context, facts=facts))
            self.assertEqual(result['outcome'], expected)
