"""Check a NASA Pre-Phase A scenario with and without its evidence stage."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB as DB, needs_old_schema  # noqa: E402


class NasaDetailHandoff(unittest.TestCase):
    @needs_old_schema
    def test_degraded_concept_scenario(self):
        def run(script,*args,data=None):
            proc=subprocess.run([sys.executable,'-B',ROOT/script,*args],input=json.dumps(data),
                                text=True,capture_output=True,check=True)
            return json.loads(proc.stdout)
        role=run('scripts/package.py','route','independent-technical-reviewer','--mode','local-retrieval')
        self.assertEqual(role['procedure']['id'],'knowledge-search')
        pin=dict(id='R-SEH-NTRS-DETAIL-DEGRADED-CONOPS',rev=1,snapshot='nasa-detail-01')
        rec=run('kb/resources.py','--db',DB,'get',data=pin)
        self.assertEqual(rec['citation']['revision'],'NASA/SP-2016-6105 Rev 2')
        self.assertIn('§2.3, printed pp. 10–11 in NTRS 20170001761 PDF',rec['citation']['locator'])
        def evaluate(facts):
            return run('kb/resources.py','--db',DB,'evaluate',data=dict(pin,scope=rec['scope'],facts=facts))
        self.assertEqual(evaluate(dict(scenario_coverage='included',evidence_stage='concept feasibility'))['outcome'],'PASS')
        incomplete=evaluate(dict(scenario_coverage='included'))
        self.assertEqual(incomplete['outcome'],'UNKNOWN')
        self.assertIn('evidence_stage',incomplete['missing_facts'])
