"""Appendix T maintenance handoff on the fixed common checkpoint."""
from pathlib import Path
import json
import subprocess
import sys
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB as DB, needs_old_schema  # noqa: E402


class OperationsWindow(unittest.TestCase):
    @needs_old_schema
    def test_coordination_evidence(self):
        def call(path,*args,req=None):
            result=subprocess.run([sys.executable,'-B',ROOT/path,*args],input=json.dumps(req),text=True,capture_output=True,check=True)
            return json.loads(result.stdout)
        role=call('scripts/package.py','route','independent-technical-reviewer','--mode','local-retrieval')
        self.assertEqual(role['procedure']['id'],'knowledge-search')
        pin=dict(id='R-SEH-NTRS-OPS-DOWNTIME',rev=1,snapshot='nasa-t-operations')
        record=call('kb/resources.py','--db',DB,'get',req=pin)
        lookup=dict(pin,scope=record['scope'])
        missing=call('kb/resources.py','--db',DB,'evaluate',req=dict(lookup,facts={}))
        self.assertEqual(missing['outcome'],'UNKNOWN')
        self.assertIn('maintenance_coordinated',missing['missing_facts'])
        observed=call('kb/resources.py','--db',DB,'evaluate',req=dict(lookup,facts={'maintenance_coordinated':True}))
        self.assertEqual(observed['outcome'],'PASS')
        self.assertIn('Appendix T',observed['source']['locator'])
