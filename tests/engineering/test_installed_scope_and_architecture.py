"""Check installed decision routes on synthetic project records."""
import unittest
from .test_installed_fhwa_civil_review import DB, call, needs_old_schema


class InstalledScopeAndArchitecture(unittest.TestCase):
    def procedure(self, role, resource, snapshot):
        route = call('scripts/package.py', 'route', role, '--mode', 'local-retrieval')
        self.assertEqual(route['procedure']['id'], 'knowledge-search')
        pin = dict(id=resource, rev=1, snapshot=snapshot)
        record = call('kb/resources.py', '--db', DB, 'get', data=pin)
        source = call('kb/resources.py', '--db', DB, 'source', data=pin)['citation']

        def evaluate(facts, expected, scope=None):
            data = dict(pin, scope=record['scope'] if scope is None else scope, facts=facts)
            result = call('kb/resources.py', '--db', DB, 'evaluate', data=data)
            self.assertEqual(result['outcome'], expected)
            return result

        return source, evaluate

    @needs_old_schema
    def test_common_processes_at_orr(self):
        source, assess = self.procedure('independent-technical-reviewer',
                                        'R-SEH-NTRS-DETAIL-COMMON-PROCESSES-ORR','nasa-common-processes')
        self.assertIn('ORR', source['locator'])
        facts = dict(closeout_processes='defined', operations_processes='updated',
                     sustaining_engineering_processes='defined',
                     project_plan_passage='Library plan revision B updates operations and defines closeout and sustaining support.')
        assess(facts, 'PASS')
        missing = dict(facts)
        del missing['closeout_processes']
        self.assertIn('closeout_processes', assess(missing, 'UNKNOWN')['missing_facts'])
        assess(dict(facts, operations_processes='unchanged'), 'FAIL')
        assess(facts, 'NOT_APPLICABLE', 'contractor approval')
        _, reference = self.procedure('independent-technical-reviewer', 'R-SEH-COMMON-PROCESSES-ROW',
                                      'nasa-common-processes')
        reference(facts, 'UNKNOWN')

    @needs_old_schema
    def test_annex_register_at_exact_address(self):
        for annex, product, suffix, correct in [
            ('Annex J', 'ground segment equipment', 'J-C7', 'not applicable in this matrix'),
            ('Annex K', 'space system', 'K-C1', 'applicable in this matrix'),
        ]:
            address = call('kb/table72.py', annex, product)
            rid = 'R-ECSS-MATRIX-ANNEX-' + suffix + '-REGISTER'
            pin = next(row for row in address['resource_pins'] if row['id']==rid)
            source, assess = self.procedure('independent-technical-reviewer', rid, pin['snapshot'])
            self.assertIn(product, source['locator'])
            assess(dict(annex_disposition=correct, register_product_type=product), 'PASS')
            assess(dict(annex_disposition=correct), 'UNKNOWN')
            assess(dict(annex_disposition='all project work is approved', register_product_type=product), 'FAIL')

    @needs_old_schema
    def test_canadian_predesign_feasibility(self):
        wait = call('scripts/package.py', 'route', 'architect')
        self.assertEqual(wait['mode'], 'wait')
        self.assertNotIn('procedure', wait)
        discussion = call('scripts/package.py','route','architect','--mode','discussion')
        self.assertIn('building programming procedure', discussion['procedure']['content'])
        source, assess = self.procedure('architect','R-ARCH-RAIC-61-FEASIBILITY','raic-predesign-schematic')
        self.assertIn('Business Case Elements', source['locator'])
        facts = dict(project_background='Museum needs collection storage.', benefits='Controlled public access.',
                     alternatives='Adapt an existing room, extend the building, or defer.',
                     cost_basis='Estimator memo E-7, distinct from owner budget B-2.',
                     gap_analysis='Compare current accessible storage with the owner brief.',
                     risks='Survey remains due.', next_steps='Owner reviews alternatives after survey.')
        assess(facts, 'PASS')
        absent = dict(facts)
        del absent['alternatives']
        self.assertIn('alternatives', assess(absent,'UNKNOWN')['missing_facts'])
        assess(facts,'NOT_APPLICABLE','jurisdictional building-code approval')

    @needs_old_schema
    def test_schematic_handoff_revision(self):
        source, assess = self.procedure('architect','R-ARCH-RAIC-62-SD-READINESS','raic-predesign-schematic')
        self.assertIn('Design Meetings and Approvals', source['locator'])
        facts = dict(program_revision='MUSEUM-R2', site_basis='Survey 21 and existing-conditions record 5',
                     planning_basis='Planning memorandum 9', assumptions='Utility capacity review pending',
                     meeting_record='Minutes 12 reference approval of MUSEUM-R2', program_current=True,
                     owner_signoff=True)
        assess(facts,'PASS')
        missing = dict(facts)
        del missing['site_basis']
        self.assertIn('site_basis', assess(missing,'UNKNOWN')['missing_facts'])
        assess(dict(facts, owner_signoff=False),'FAIL')
        # Reviewer compared Rev 3 with the Rev 2 cited in the approval minutes.
        assess(dict(facts, program_revision='MUSEUM-R3', program_current=False),'FAIL')
        assess(facts,'NOT_APPLICABLE','statutory approval of a building')

    @needs_old_schema
    def test_french_inventory_attribution(self):
        issuer = 'Région Auvergne-Rhône-Alpes, Inventaire général du patrimoine culturel'
        for catalogue, title, place, period, fabric, rights in [
            ('IA42002152', 'Ferme (IA42002152)', 'Lézigneux; lieu-dit Mérigneux',
             '16th- and 18th-century parts; 19th-century additions dated 1856 and 1869',
             'stone masonry; shaped limestone; brick; slate or tile; timber roof construction',
             '© Région Auvergne-Rhône-Alpes; source page rights apply'),
            ('IA42003356', 'Ferme, La Grange Froide (IA42003356)', 'Magneux-Haute-Rive; lieu-dit La Grange Froide',
             'mid-18th-century documentary evidence; expansion circa 1890 and early 20th century',
             'pisé (rammed earth); lime/cement render; granite; brick; timber posts; flat and curved tiles; slate',
             '© Région Auvergne-Rhône-Alpes / Conseil général de la Loire; source page rights apply'),
        ]:
            source, assess = self.procedure('architect', f'R-ARCH-FR-{catalogue}-ATTRIBUTION', 'loire-farm-attribution')
            self.assertEqual(source['issuer'], issuer)
            self.assertIn(catalogue, source['locator'])
            fields = dict(issuer=issuer, catalogue_id=catalogue, source_title=title, commune=place,
                          period_summary=period, materials_summary=fabric, source_language='French',
                          region='Loire, Auvergne-Rhône-Alpes, France', rights_attribution=rights)
            assess(fields, 'PASS')
            absent = dict(fields)
            del absent['rights_attribution']
            assess(absent,'UNKNOWN')
            assess(dict(fields, issuer='Royal Architectural Institute of Canada'),'FAIL')
            assess(fields,'NOT_APPLICABLE','site access or building condition decision')
