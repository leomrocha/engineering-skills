"""Compare saved synthetic solver results to their independent analytical references."""
import json
from pathlib import Path
import unittest
from .test_installed_fhwa_civil_review import call
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB as DB, needs_old_schema  # noqa: E402


class SoftwareReview(unittest.TestCase):
    def test_saved_open_sees_and_lammps_results(self):
        route = call('scripts/package.py','route','structural-engineer','--mode','local-retrieval')
        self.assertEqual(route['procedure']['id'],'knowledge-search')
        folder=ROOT/'benchmarks'
        bar=json.loads((folder/'opensees-result.json').read_text())
        self.assertEqual(bar['python_package'],'3.8.0.0')
        self.assertEqual(bar['computed_displacement_mm'],10000*1000/(100*200000))
        self.assertEqual(bar['support_reaction_N'],-10000)
        pair=json.loads((folder/'lammps-result.json').read_text())
        self.assertEqual(pair['python_package'],'2025.7.22.4.0')
        self.assertAlmostEqual(pair['potential_energy_over_epsilon'],4*((1/1.5)**12-(1/1.5)**6),places=14)

    @needs_old_schema
    def test_published_case_and_local_run_have_distinct_status(self):
        snapshot='software-reference-cases'
        cases=[json.loads(line) for line in (ROOT/'kb/engineering/depth'/snapshot/'cases.jsonl').read_text().splitlines()]
        for resource in ('R-SIM-OPENSEES-EX11','R-SIM-LAMMPS-PERI-HOWTO'):
            subset=[c for c in cases if c['resource_id']==resource]
            self.assertEqual({c['expected'] for c in subset},{'PASS','UNKNOWN','FAIL','NOT_APPLICABLE'})
            for case in subset:
                with self.subTest(case=case['id']):
                    result=call('kb/resources.py','--db',DB,'evaluate',data=dict(id=resource,rev=1,snapshot=snapshot,
                                scope=case['scope'],facts=case['facts']))
                    self.assertEqual(result['outcome'],case['expected'])
                    self.assertTrue(result['source']['locator'])
