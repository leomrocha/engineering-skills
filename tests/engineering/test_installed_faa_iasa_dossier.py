"""Independent reviewer classifying an entry in a synthetic national dossier."""
import unittest
from .test_installed_faa_assurance_levels import DB, run, needs_old_schema


class IasaDossier(unittest.TestCase):
    @needs_old_schema
    def test_operating_regulation(self):
        role = run('scripts/package.py', 'route', 'independent-technical-reviewer', '--mode', 'local-retrieval')
        self.assertEqual(role['procedure']['id'], 'knowledge-search')
        pin = dict(id='R-FAA-IASA-DOSSIER-PRIMARY-VS-REGULATION', rev=1, snapshot='faa-iasa-regulation')
        scope = run('kb/resources.py', '--db', DB, 'get', data=pin)['scope']
        source = run('kb/resources.py', '--db', DB, 'source', data=pin)['citation']
        self.assertEqual(source['publication_type'], 'oversight program')
        self.assertEqual(source['url'], 'https://www.faa.gov/about/initiatives/iasa')
        self.assertIn('items 1–2', source['locator'])
        self.assertIn('cannot establish country compliance', source['limits'])
        observed = dict(assessed_entity='national civil aviation authority', document_role='specific operating regulation')
        complete = dict(observed, oversight_element='element 2')
        for context, facts, outcome in [(scope, complete, 'PASS'), (scope, observed, 'UNKNOWN'),
                                        (scope, dict(observed, oversight_element='element 1'), 'FAIL'),
                                        ('individual aircraft design certification', complete, 'NOT_APPLICABLE')]:
            result = run('kb/resources.py', '--db', DB, 'evaluate', data=dict(pin, scope=context, facts=facts))
            self.assertEqual(result['outcome'], outcome)
