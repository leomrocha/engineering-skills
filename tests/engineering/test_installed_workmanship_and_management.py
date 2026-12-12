"""Installed desk reviews using synthetic observations and the released local interface."""
import unittest
from .test_installed_fhwa_civil_review import DB, call, needs_old_schema


class DocumentationReview(unittest.TestCase):
    def scenario(self, role, snapshot, resource, issuer, locator):
        route = call('scripts/package.py', 'route', role, '--mode', 'local-retrieval')
        self.assertEqual(route['procedure']['id'], 'knowledge-search')
        pin = dict(id=resource, rev=1, snapshot=snapshot)
        source = call('kb/resources.py', '--db', DB, 'source', data=pin)['citation']
        self.assertEqual(source['issuer'], issuer)
        self.assertIn(locator, source['locator'])
        scope = call('kb/resources.py', '--db', DB, 'get', data=pin)['scope']

        def evaluate(facts, expected, context=scope):
            result = call('kb/resources.py', '--db', DB, 'evaluate', data=dict(pin, scope=context, facts=facts))
            self.assertEqual(result['outcome'], expected)
            return result

        return source, evaluate

    @needs_old_schema
    def test_harness_assembly_trace(self):
        source, evaluate = self.scenario('electrical-engineer', 'nasa-harness-trace',
                                        'R-NASA-HARNESS-ASSEMBLY-LINK', 'NASA', '§18.2.5, printed p. 75')
        self.assertIn('one trace only', source['limits'])
        assembly = {'assembly_being_reviewed': 'EDU-104'}
        evaluate(dict(assembly, test_record_assembly='EDU-104'), 'PASS')
        evaluate(dict(assembly, test_record_assembly='EDU-140'), 'FAIL')
        missing = evaluate(assembly, 'UNKNOWN')
        self.assertIn('test_record_assembly', missing['missing_facts'])
        evaluate(dict(assembly, test_record_assembly='EDU-104'), 'NOT_APPLICABLE', 'reviewing physical workmanship')

    @needs_old_schema
    def test_workplace_dashboard(self):
        source, evaluate = self.scenario('independent-technical-reviewer', 'osha-program-indicators',
                                        'R-OSHA-PROGRAM-INDICATOR-MIX', 'OSHA', 'Action item 1')
        self.assertEqual(source['publication_type'], 'recommended practices')
        self.assertIn('does not assess workplace safety', source['limits'])
        counts = {'past_injury_count': 'lagging'}
        evaluate(dict(counts, timely_action_completion='leading'), 'PASS')
        evaluate(dict(counts, timely_action_completion='lagging'), 'FAIL')
        evaluate(counts, 'UNKNOWN')
        evaluate(dict(counts, timely_action_completion='leading'), 'NOT_APPLICABLE', 'site regulatory compliance')

    @needs_old_schema
    def test_document_revision_trigger(self):
        source, evaluate = self.scenario('civil-engineer', 'doe-document-revision-trigger',
                                        'R-DOE-DOCUMENT-BACKLOG-PROCEDURE', 'U.S. Department of Energy',
                                        '§5.3 Timeliness, first paragraph, printed p. 5-3')
        self.assertIn('no universal backlog threshold', source['limits'])
        basis = {'limit_basis': 'outstanding changes before revision'}
        evaluate(dict(basis, limit_source='applicable document-control procedure'), 'PASS')
        evaluate(dict(basis, limit_source='assumed universal numerical threshold'), 'FAIL')
        evaluate(basis, 'UNKNOWN')
        evaluate(dict(basis, limit_source='applicable document-control procedure'),
                 'NOT_APPLICABLE', 'inspection of a finished structure')

    @needs_old_schema
    def test_historical_opinion_attribution(self):
        source, evaluate = self.scenario('independent-technical-reviewer', 'nspe-historical-opinions',
                                        'R-NSPE-HISTORICAL-QUESTION-TWO', 'NSPE', 'approved May 9, 1995')
        self.assertIn('Minority Conclusion on Question 2, printed p. 5', source['locator'])
        self.assertIn('Historical educational case summary only', source['limits'])
        board = {'board_conclusion': 'ethical to give the opinion'}
        both = dict(board, minority_conclusion='unethical on the facts stated')
        evaluate(both, 'PASS')
        evaluate(dict(board, minority_conclusion='ethical to give the opinion'), 'FAIL')
        evaluate(board, 'UNKNOWN')
        evaluate(both, 'NOT_APPLICABLE', 'present professional licensing decision')
