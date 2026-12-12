"""Installed book procedures and source representation pins. All case facts are synthetic."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB as DB, needs_old_schema  # noqa: E402
PIN='esa-10'
ESA='https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/'
SR=(ESA+'PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf','9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22')
AD=(ESA+'PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf','eba6481faac578f25f6e7ce7695e0e6004c41cfde85f61755341be42acd19a93')
NASA=('https://ntrs.nasa.gov/api/citations/20170001761/downloads/20170001761.pdf','3153ae2e53e29452d5997efafe280a5f05cd21b43a047e988a17e1dd5207a38e')


class BookWorkflows(unittest.TestCase):
    def call(self,script,*args,data=None):
        p=subprocess.run([sys.executable,'-B',ROOT/script,*args],input=json.dumps(data),text=True,
                         capture_output=True,check=True)
        return json.loads(p.stdout)

    def read_resource(self,id_,official):
        pin=dict(id=id_,rev=1,snapshot=PIN)
        rec=self.call('kb/resources.py','--db',DB,'get',data=pin)
        source=self.call('kb/resources.py','--db',DB,'source',data=pin)
        url,digest=official
        self.assertEqual(source['original_url'],url)
        self.assertIn((url,digest),[(r['url'],r['sha256']) for r in source['citation']['representations']])
        self.assertEqual(source['citation']['locator'],rec['citation']['locator'])
        return pin,rec

    @needs_old_schema
    def test_appendix_stakeholders_and_design(self):
        role=self.call('scripts/package.py','route','independent-technical-reviewer','--mode','local-retrieval')
        self.assertEqual(role['procedure']['id'],'knowledge-search')
        examples=[
            ('APP-C-OPEN-VALUE',dict(close_action='specified',estimate_basis='recorded',responsibility='assigned',target_date='set')),
            ('LAYER-CUSTOMER',dict(customer_boundary='current product layer',stakeholder_population='affected parties')),
            ('DESIGN-4-2-1-1',dict(input_version='agreed baseline'))]
        for name,facts in examples:
            pin,r=self.read_resource('R-SEH-NTRS-DETAIL-'+name,NASA)
            out=self.call('kb/resources.py','--db',DB,'evaluate',data=dict(pin,scope=r['scope'],facts=facts))
            self.assertEqual(out['outcome'],'PASS')
            if name=='APP-C-OPEN-VALUE':
                md=ROOT/'kb/engineering/markdown'/(pin['id']+'-v1.md')
                self.assertIn(r['checklist'][0]['criterion'],md.read_text())
                del facts['target_date']
                missing=self.call('kb/resources.py','--db',DB,'evaluate',data=dict(pin,scope=r['scope'],facts=facts))
                self.assertEqual(missing['outcome'],'UNKNOWN')
                self.assertIn('target_date',missing['missing_facts'])
                self.assertTrue(missing['next_step'])

    @needs_old_schema
    def test_historical_esa_concept_and_protocols(self):
        _,concept=self.read_resource('R-ESA-SR-DETAIL-PHASE-DEFINITION',SR)
        self.assertEqual(concept['kind'],'concept')
        self.assertFalse(concept['checks'])
        checks=[
            ('SR-DETAIL-COVERAGE-CARDINALITY',dict(decision_basis='all user requirements covered'),SR),
            ('AD-DETAIL-IO-TIME-BASIS',dict(evidence_for_time_confirmation='prototype measurement'),AD),
            ('SR-DETAIL-EXTERNAL-ICD',dict(internal_interface_description='SRD'),SR)]
        for key,facts,official in checks:
            pin,r=self.read_resource('R-ESA-'+key,official)
            for scope,values,expected in [(r['scope'],facts,'PASS'),(r['scope'],{},'UNKNOWN'),('unadopted current project',facts,'NOT_APPLICABLE')]:
                out=self.call('kb/resources.py','--db',DB,'evaluate',data=dict(pin,scope=scope,facts=values))
                self.assertEqual(out['outcome'],expected)
