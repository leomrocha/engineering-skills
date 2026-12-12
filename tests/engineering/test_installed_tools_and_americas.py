"""Qualify edition-scoped engineering review and published inventory attribution."""
from pathlib import Path
import json
import unittest
from .test_installed_fhwa_civil_review import DB, call, needs_old_schema


class ToolsAndAmericas(unittest.TestCase):
    def assessment(self, role, snapshot, resource):
        route = call('scripts/package.py', 'route', role, '--mode', 'local-retrieval')
        self.assertEqual(route['procedure']['id'], 'knowledge-search')
        pin = dict(id=resource, rev=1, snapshot=snapshot)
        record = call('kb/resources.py', '--db', DB, 'get', data=pin)
        citation = call('kb/resources.py', '--db', DB, 'source', data=pin)['citation']
        self.assertTrue(citation['locator'] and citation['issuer'])

        def check(facts, expected, scope=None):
            result = call('kb/resources.py','--db',DB,'evaluate',data=dict(pin,facts=facts,scope=record['scope'] if scope is None else scope))
            self.assertEqual(result['outcome'],expected)
            return result

        return citation, check

    @needs_old_schema
    def test_civil_plan_horizon(self):
        _, check = self.assessment('independent-technical-reviewer','nasa-methods-tools','R-SEH-CIVIL-METHODS-TOOLS-MCR')
        facts = dict(process_coverage='through critical design review', project_plan_passage='Methods and tools are planned through CDR in project plan section 4.')
        check(facts,'PASS')
        check(dict(facts,process_coverage='through preliminary design review'),'FAIL')
        self.assertIn('project_plan_passage',check(dict(process_coverage=facts['process_coverage']),'UNKNOWN')['missing_facts'])
        check(facts,'NOT_APPLICABLE','tool execution approval')

    @needs_old_schema
    def test_annex_o_equipment_tailoring(self):
        product = 'space segment equipment'
        cell = call('kb/table72.py','Annex O',product)
        pin = next(p for p in cell['resource_pins'] if p['id']=='R-ECSS-MATRIX-ANNEX-O-C3-REGISTER')
        _, check = self.assessment('independent-technical-reviewer',pin['snapshot'],pin['id'])
        facts = dict(register_product_type=product, annex_disposition='determine in tailoring for next lower level', product_heritage='considered',engineering_complexity='considered',industrialisation_context='considered')
        check(facts,'PASS')
        check(dict(facts,annex_disposition='applicable in this matrix'),'FAIL')
        del facts['engineering_complexity']
        self.assertIn('engineering_complexity',check(facts,'UNKNOWN')['missing_facts'])

    @needs_old_schema
    def test_ceren_mona_chavin_scope(self):
        examples = [
            ('CEREN', 'settlement_context', 'farming community','ceremonial centre', dict(fabric='earth')),
            ('MONA','event_dated_1681','estate establishment','house construction',dict(style='Jamaican Georgian')),
            ('CHAVIN','reported_context','ceremonial complex','present hydraulic assessment',dict(fabric='quarried stone')),
        ]
        for site, field, published, wrong, other in examples:
            with self.subTest(site=site):
                _, check = self.assessment('architect','americas-heritage-context',f'R-ARCH-{site}-CONTEXT')
                check(dict(other,**{field:published}),'PASS')
                check(dict(other,**{field:wrong}),'FAIL')
                self.assertIn(field,check(other,'UNKNOWN')['missing_facts'])
                check(other,'NOT_APPLICABLE','different property')

    @needs_old_schema
    def test_us_and_mexico_published_registers(self):
        root = Path(__file__).resolve().parents[2]
        selections = [
            ('us-building-survey','R-ARCH-US-HABS-COLLECTION-CONTEXT'),
            ('us-building-survey','R-ARCH-US-HABS-EMIL-BACH-1915-ATTRIBUTION'),
            ('mexico-building-record','R-ARCH-INAH-I-09-04027-ATTRIBUTION'),
        ]
        for snapshot, resource in selections:
            with self.subTest(snapshot=snapshot):
                citation, check = self.assessment('architect',snapshot,resource)
                self.assertTrue(citation['locator'])
                path = root / 'kb/engineering/depth' / snapshot / 'cases.jsonl'
                cases = [json.loads(line) for line in path.read_text().splitlines()]
                selected = [case for case in cases if case['resource_id']==resource]
                self.assertTrue({'PASS','FAIL','UNKNOWN'} <= {case['expected'] for case in selected})
                if resource.endswith('-ATTRIBUTION'):
                    complete = next(case['facts'] for case in selected if case['expected']=='PASS')
                    for field in ('engineering_claim', 'item_rights' if 'HABS' in resource else 'source_reuse'):
                        incomplete = dict(complete)
                        del incomplete[field]
                        self.assertIn(field,check(incomplete,'UNKNOWN')['missing_facts'])
                for case in selected:
                    check(case['facts'],case['expected'],case['scope'])
                check({},'NOT_APPLICABLE','survey of current structural condition')
