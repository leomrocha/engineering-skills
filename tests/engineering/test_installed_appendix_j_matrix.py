"""Review identified NASA examples and ECSS cells through the installed local interface."""
import unittest
from .test_installed_fhwa_civil_review import DB, call, needs_old_schema


class AppendixAndMatrix(unittest.TestCase):
    def review(self, rid, snapshot, locator, observations, *, wrong, missing, outside):
        route = call('scripts/package.py', 'route', 'independent-technical-reviewer', '--mode', 'local-retrieval')
        self.assertEqual(route['procedure']['id'], 'knowledge-search')
        pin = dict(id=rid, rev=1, snapshot=snapshot)
        record = call('kb/resources.py', '--db', DB, 'get', data=pin)
        source = call('kb/resources.py', '--db', DB, 'source', data=pin)['citation']
        self.assertIn(locator, source['locator'])
        scope = record['scope']
        for context, facts, expected in [
            (scope, observations, 'PASS'),
            (scope, dict(observations, **wrong), 'FAIL'),
            (scope, {k:v for k,v in observations.items() if k != missing}, 'UNKNOWN'),
            (outside, observations, 'NOT_APPLICABLE')
        ]:
            result = call('kb/resources.py', '--db', DB, 'evaluate', data=dict(pin, scope=context, facts=facts))
            self.assertEqual(result['outcome'], expected)
            if expected == 'UNKNOWN':
                self.assertIn(missing, result['missing_facts'])
        return source

    @needs_old_schema
    def test_contractor_integration(self):
        for number, review, printed in [
            (1, 'MCR', 'Define acquisitions needed'),
            (2, 'SRR', 'blank'),
            (7, 'ORR', 'Define sustaining insight/ oversight through end of program'),
        ]:
            citation = self.review(f'R-SEH-NTRS-DETAIL-SEMP-CONTRACTOR-CELL-{number}',
                                   'nasa-contractor-readings', f'Contractor Integration, {review}, printed p. 280',
                                   dict(printed_maturity=printed), wrong=dict(printed_maturity='no work required'),
                                   missing='printed_maturity', outside='project acquisition approval')
            self.assertEqual(citation['issuer'], 'NASA')

    @needs_old_schema
    def test_annex_j_supplier_responsibility(self):
        address = call('kb/table72.py', 'Annex J', 'space segment equipment')
        self.assertEqual(address['page'], 51)
        pins = {p['id']: p['snapshot'] for p in address['resource_pins']}
        for branch, assignment, result in [
            ('ORDINARY', 'at least one lower-level element is within supplier engineering responsibility', 'applicable'),
            ('EXCLUSION', 'no lower-level element is within supplier engineering responsibility', 'excluded by comment 1'),
        ]:
            rid = 'R-ECSS-MATRIX-ANNEX-J-C3-' + branch
            source = self.review(rid, pins[rid], 'space segment equipment column, comment 1',
                                 dict(supplier_assignment=assignment, recorded_disposition=result),
                                 wrong=dict(recorded_disposition='opposite reading'), missing='supplier_assignment',
                                 outside='blanket project tailoring approval')
            self.assertEqual(source['issuer'], 'ECSS')

    @needs_old_schema
    def test_annex_k_launch_class(self):
        column = 'launch segment element and subsystem'
        address = call('kb/table72.py', 'Annex K', column)
        pins = {p['id']:p['snapshot'] for p in address['resource_pins']}
        for branch, observations, omitted in [
            ('ELEMENT', dict(document_register_route='covered', reviewed_product_class='element'), 'reviewed_product_class'),
            ('SUBSYSTEM', dict(document_register_route='deferred to tailoring', reviewed_product_class='subsystem',
                               tailoring_basis='heritage, complexity and industrialization context'), 'tailoring_basis'),
        ]:
            rid = 'R-ECSS-MATRIX-ANNEX-K-C4-' + branch
            self.review(rid, pins[rid], column, observations, wrong=dict(document_register_route='approved without review'),
                        missing=omitted, outside='physical design certification')

    @needs_old_schema
    def test_adopted_contractor_plan(self):
        stages = [
            ('MCR', 'MCR', 'Our library needs a scan vendor and a catalogue license.',
             'records of contractor acquisitions needed', None),
            ('SDR-MDR', 'SDR/MDR', 'The librarian will review vendor progress and witness acceptance through SIR.',
             'defined insight and oversight arrangements', 'SIR'),
            ('ORR', 'ORR', 'The library lead reviews vendor reports and oversees issue closure through program end.',
             'defined sustaining insight and oversight arrangements', 'end of program'),
        ]
        for suffix, stage, excerpt, interpretation, endpoint in stages:
            facts = dict(review_stage=stage, project_plan_excerpt=excerpt, observed_content=interpretation)
            if endpoint:
                facts['coverage_endpoint'] = endpoint
            self.review('R-SEH-NTRS-DETAIL-CONTRACTOR-PLAN-' + suffix, 'nasa-contractor-plan',
                        f'Contractor Integration, {stage}, printed p. 280', facts,
                        wrong=dict(review_stage='another stage'), missing='project_plan_excerpt',
                        outside='project without adoption of this guidance')

    @needs_old_schema
    def test_support_row_navigation(self):
        route = call('scripts/package.py', 'route', 'independent-technical-reviewer', '--mode', 'local-retrieval')
        self.assertEqual(route['procedure']['id'], 'knowledge-search')
        pin = dict(id='R-SEH-SUPPORT-INTEGRATION-ROW', rev=1, snapshot='nasa-support-row')
        record = call('kb/resources.py', '--db', DB, 'get', data=pin)
        self.assertEqual(record['kind'], 'reference')
        self.assertEqual(record['details']['source_representation_sha256'],
                         '3153ae2e53e29452d5997efafe280a5f05cd21b43a047e988a17e1dd5207a38e')
        self.assertIn('printed pp. 280–281; PDF pp. 293–294', record['citation']['locator'])
        for link in record['links']:
            target = call('kb/resources.py','--db',DB,'get', data=dict(pin,id=link['target'],rev=link['rev']))
            self.assertIn('Support Integration', target['citation']['locator'])
        self.assertEqual(call('kb/resources.py','--db',DB,'evaluate',data=dict(pin,scope=record['scope'],
                            facts={'project_plan_excerpt':'synthetic proposal'}))['outcome'], 'UNKNOWN')
