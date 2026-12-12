"""Review scoped civilian planning records and published architectural inventory descriptions."""
import unittest
import json
from pathlib import Path
from .test_installed_fhwa_civil_review import DB, call, needs_old_schema


class CivilAndHeritage(unittest.TestCase):
    def select(self, role, snapshot, resource):
        route = call('scripts/package.py','route',role,'--mode','local-retrieval')
        self.assertEqual(route['procedure']['id'],'knowledge-search')
        pin = dict(id=resource,rev=1,snapshot=snapshot)
        record = call('kb/resources.py','--db',DB,'get',data=pin)
        origin = call('kb/resources.py','--db',DB,'source',data=pin)['citation']
        def evaluate(facts, expected, scope=None):
            result = call('kb/resources.py','--db',DB,'evaluate',
                          data=dict(pin,scope=record['scope'] if scope is None else scope,facts=facts))
            self.assertEqual(result['outcome'],expected)
            return result
        return origin, evaluate

    @needs_old_schema
    def test_churchill_register_dates(self):
        source, assess = self.select('architect','canadian-station-register','R-CRHP-6727-CHRONOLOGY')
        self.assertIn('Recognition > Recognition Date',source['locator'])
        fields = dict(construction_period='1929–1930',formal_recognition='1992-04-01',register_listing='2007-02-21')
        assess(fields,'PASS')
        assess(dict(fields,formal_recognition=fields['register_listing'],register_listing=fields['formal_recognition']),'FAIL')
        del fields['formal_recognition']
        self.assertIn('formal_recognition',assess(fields,'UNKNOWN')['missing_facts'])
        assess(fields,'NOT_APPLICABLE','present building condition')

    @needs_old_schema
    def test_civil_science_plan(self):
        source, assess = self.select('independent-technical-reviewer','nasa-civil-safety','R-SEH-CIVIL-SYSTEM-SAFETY-ORR')
        self.assertIn('System Safety, ORR, printed p. 281',source['locator'])
        facts = dict(sustaining_roles='identified',sustaining_responsibilities='identified',
                     project_plan_passage='The observatory plan assigns safety record review to the operations lead through program close.',
                     coverage_horizon='through end of program')
        assess(facts,'PASS')
        assess(dict(facts,coverage_horizon='first month only'),'FAIL')
        del facts['project_plan_passage']
        self.assertIn('project_plan_passage',assess(facts,'UNKNOWN')['missing_facts'])
        assess(facts,'NOT_APPLICABLE','certification that equipment is safe to operate')

    @needs_old_schema
    def test_annex_n_lower_components(self):
        product = 'space segment equipment'
        address = call('kb/table72.py','Annex N',product)
        pin = next(p for p in address['resource_pins'] if p['id']=='R-ECSS-MATRIX-ANNEX-N-C3-REGISTER')
        source, assess = self.select('independent-technical-reviewer',pin['snapshot'],pin['id'])
        self.assertIn('Annex N.1.2 p. 98',source['locator'])
        for assigned in (True,False):
            facts = dict(register_product_type=product,lower_components_in_supplier_scope=assigned,
                         recorded_annex_applicable=assigned)
            assess(facts,'PASS')
            assess(dict(facts,recorded_annex_applicable=not assigned),'FAIL')
        missing = assess(dict(register_product_type=product,recorded_annex_applicable=False),'UNKNOWN')
        self.assertIn('lower_components_in_supplier_scope',missing['missing_facts'])

    @needs_old_schema
    def test_volklingen_area_and_condition(self):
        source, assess = self.select('architect','volklingen-heritage','R-ARCH-UNESCO-VOELKLINGEN-RECORD-CONTEXT')
        self.assertEqual(source['issuer'],'UNESCO World Heritage Centre')
        facts = dict(
            site_identity='Völklingen Ironworks, Germany', inscription_year='1994',
            historic_scope='Integrated pig-iron production site; 19th and early 20th centuries',
            production_scope='Raw-material handling through blast-furnace production and ancillary gas/blowing equipment',
            description_area='some 6 ha — approximate wording in the English description',
            property_extent='7.46 ha — separately labeled World Heritage property metadata',
            management_statement='UNESCO reports that the local conservation unit conducts regular inspections and evaluations and has site security/protection responsibilities',
            engineering_limit='No current condition survey, structural-capacity result, or engineering inspection is established by this page',
            reuse_note='English overview description: CC BY-SA IGO 3.0; nomination file and third-party images require separate rights review')
        assess(facts,'PASS')
        assess(dict(facts,description_area=facts['property_extent']),'FAIL')
        del facts['engineering_limit']
        assess(facts,'UNKNOWN')
        assess(facts,'NOT_APPLICABLE','capacity of an existing building')

    @needs_old_schema
    def test_curzon_drawings_and_signatures(self):
        snapshot = 'curzon-drawings'
        root = Path(__file__).resolve().parents[2]
        path = root/'kb/engineering/depth'/snapshot/'cases.jsonl'
        rows = {row['id']:row for line in path.read_text().splitlines() if (row:=json.loads(line))}
        for number, feature in [(1,'basement walls'),(6,'roof trusses')]:
            case = rows[f'curzon-{number}-complete']
            source, assess = self.select('architect',snapshot,case['resource_id'])
            self.assertEqual(source['issuer'],'Science Museum Group Collection')
            self.assertIn('Identifier',source['locator'])
            fields = case['facts']
            self.assertEqual(fields['item_id'],f'CZNST/{number}')
            self.assertIn(feature,fields['depiction'].lower())
            self.assertEqual(fields['item_date'],'January 1837')
            assess(fields,'PASS')
            assess(dict(fields,item_date='1837–1855'),'FAIL')
            incomplete = dict(fields)
            del incomplete['signatures']
            self.assertIn('signatures',assess(incomplete,'UNKNOWN')['missing_facts'])
            assess(fields,'NOT_APPLICABLE','physical as-built survey')
