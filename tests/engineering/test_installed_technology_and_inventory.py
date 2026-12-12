"""Use the installed reviewer and architect roles on scoped documentation questions."""
import unittest
from .test_installed_fhwa_civil_review import DB, call, needs_old_schema


class TechnologyAndInventory(unittest.TestCase):
    def pinned(self, role, snapshot, rid):
        route = call('scripts/package.py', 'route', role, '--mode', 'local-retrieval')
        self.assertEqual(route['procedure']['id'], 'knowledge-search')
        pin = dict(id=rid, rev=1, snapshot=snapshot)
        rec = call('kb/resources.py', '--db', DB, 'get', data=pin)
        citation = call('kb/resources.py', '--db', DB, 'source', data=pin)['citation']
        def assess(facts, expected, scope=None):
            result = call('kb/resources.py', '--db', DB, 'evaluate',
                          data=dict(pin,scope=rec['scope'] if scope is None else scope,facts=facts))
            self.assertEqual(result['outcome'], expected)
            return result
        return citation, assess

    @needs_old_schema
    def test_review_technology_plan(self):
        source, assess = self.pinned('independent-technical-reviewer','nasa-technology-insertion',
                                     'R-SEH-NTRS-DETAIL-TECHNOLOGY-INSERTION-SDR-MDR')
        self.assertIn('Technology Insertion, SDR/MDR, printed p. 281',source['locator'])
        givens = dict(project_plan_passage='The project plan describes proposal and retirement review criteria.',
                      technology_entry_decision_process='defined')
        self.assertIn('technology_exit_decision_process',assess(givens,'UNKNOWN')['missing_facts'])
        assess(dict(givens,technology_exit_decision_process='defined'),'PASS')
        assess(dict(givens,technology_exit_decision_process='not defined'),'FAIL')
        assess(givens,'NOT_APPLICABLE','authorization to acquire a technology')

    @needs_old_schema
    def test_annex_l_conditional_register(self):
        product = 'launch segment element and subsystem'
        row = call('kb/table72.py','Annex L',product)
        pin = next(p for p in row['resource_pins'] if p['id']=='R-ECSS-MATRIX-ANNEX-L-C4-REGISTER')
        source, assess = self.pinned('independent-technical-reviewer',pin['snapshot'],pin['id'])
        self.assertIn('Annex L.1.2 p. 94',source['locator'])
        fields = dict(annex_disposition='element applicable; subsystem follows note 2',register_product_type=product)
        self.assertIn('tailoring_factors',assess(fields,'UNKNOWN')['missing_facts'])
        complete = dict(fields,tailoring_factors='heritage, engineering complexity and industrialisation context')
        assess(complete,'PASS')
        assess(dict(complete,annex_disposition='element and subsystem always applicable'),'FAIL')
        assess(complete,'NOT_APPLICABLE','owner approval of a design')

    @needs_old_schema
    def test_english_legacy_record_omission(self):
        source, assess = self.pinned('architect','nhle-legacy-descriptions','R-HE-NHLE-LEGACY-DETAILS')
        self.assertEqual(source['issuer'],'Historic England')
        self.assertIn('History and Details',source['locator'])
        assess(dict(details_reviewed=True,claim_from_omission='undetermined'),'PASS')
        assess(dict(details_reviewed=True,claim_from_omission='feature is absent'),'FAIL')
        absent = assess(dict(claim_from_omission='undetermined'),'UNKNOWN')
        self.assertIn('details_reviewed',absent['missing_facts'])
        assess(dict(details_reviewed=True,claim_from_omission='undetermined'),'NOT_APPLICABLE','physical condition survey')

    @needs_old_schema
    def test_canadian_program_revision_handoff(self):
        wait = call('scripts/package.py','route','architect')
        self.assertNotIn('procedure',wait)
        discussion = call('scripts/package.py','route','architect','--mode','discussion')
        self.assertEqual(discussion['procedure']['id'],'engineering-discussion')
        source, assess = self.pinned('architect','raic-handoff-revisions','R-ARCH-RAIC-62-HANDOFF-REVISION')
        self.assertIn('Design Meetings and Approvals',source['locator'])
        current = dict(current_program_revision='LAB-27', approval_program_revision='LAB-27',
                       handoff_program_revision='LAB-27',owner_approved=True)
        assess(current,'PASS')
        assess(dict(current,approval_program_revision='LAB-26'),'FAIL')
        assess(dict(current,handoff_program_revision='LAB-26'),'FAIL')
        assess(dict(current,approval_program_revision=['LAB-26','LAB-27']),'CONFLICT')
        incomplete = dict(current)
        del incomplete['approval_program_revision']
        assess(incomplete,'UNKNOWN')
        assess(current,'NOT_APPLICABLE','software release')

    @needs_old_schema
    def test_museum_work_list(self):
        for resource, name, year, place in [
            ('FERRAMOSCA-1568','Villa Ferramosca (1568)','1568','Barbano di Grisignano di Zocco (VI)'),
            ('PISANI-1574','Villa Pisani, detta La Rocca (1574)','1574','Bagnolo di Lonigo (VI)'),
        ]:
            source, assess = self.pinned('architect','scamozzi-catalogue',
                                         'R-ARCH-IT-CISA-SCAMOZZI-'+resource+'-ATTRIBUTION')
            self.assertIn('Elenco opere',source['locator'])
            fields = dict(record_identity=source['issuer']+' — Vincenzo Scamozzi work list',
                          source_title=name,listed_date=year,listed_place=place,
                          record_limits='Museum work-list attribution only; no materials, condition survey, or image reuse rights established')
            assess(fields,'PASS')
            assess(dict(fields,listed_date='2003'),'FAIL')
            del fields['listed_place']
            assess(fields,'UNKNOWN')

    @needs_old_schema
    def test_unesco_design_trend_attribution(self):
        for component, trend, wrong, key in [
            ('Cité Frugès','Purism','Brutalism','FRUGES'),
            ('Unité d’habitation, Marseille','Brutalism','Purism','MARSEILLE'),
        ]:
            source, assess = self.pinned('architect','modern-movement-components','R-UNESCO-1321-'+key)
            self.assertEqual(source['issuer'],'UNESCO World Heritage Centre')
            self.assertIn('Brief synthesis',source['locator'])
            assess(dict(component=component,trend=trend),'PASS')
            assess(dict(component=component,trend=wrong),'FAIL')
            assess(dict(component=component),'UNKNOWN')
            assess(dict(component=component,trend=trend),'NOT_APPLICABLE','style classification of any new building')
