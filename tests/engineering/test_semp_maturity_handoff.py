"""Installed reviewer distinguishes blank, conditional and absent source observations."""
from pathlib import Path
import json
import subprocess
import sys
import unittest

ROOT=Path(__file__).resolve().parents[2]
DB=ROOT/'kb/engineering/engineering.sqlite3'


class SempMaturity(unittest.TestCase):
    def test_read_two_example_cells(self):
        def run(path,*args,data=None):
            r=subprocess.run([sys.executable,'-B',ROOT/path,*args],input=json.dumps(data),capture_output=True,text=True,check=True)
            return json.loads(r.stdout)
        procedure=run('scripts/package.py','route','independent-technical-reviewer','--mode','local-retrieval')['procedure']
        self.assertEqual(procedure['id'],'knowledge-search')
        locators=[]
        for n,printed,wrong in [(7,'blank','As required'),(9,'As required','blank')]:
            pin=dict(id=f'R-SEH-NTRS-DETAIL-SEMP-CELL-{n}',rev=1,snapshot='nasa-j-maturity')
            rec=run('kb/resources.py','--db',DB,'get',data=pin)
            locators.append(rec['citation']['locator'])
            for scope,facts,expected in [
                (rec['scope'],dict(printed_maturity=printed),'PASS'),
                (rec['scope'],dict(printed_maturity=wrong),'FAIL'),
                (rec['scope'],{},'UNKNOWN'),
                ('project-specific PDR release decision',dict(printed_maturity=printed),'NOT_APPLICABLE')]:
                result=run('kb/resources.py','--db',DB,'evaluate',data=dict(pin,scope=scope,facts=facts))
                self.assertEqual(result['outcome'],expected)
            self.assertEqual(rec['details']['source_representation_sha256'],'3153ae2e53e29452d5997efafe280a5f05cd21b43a047e988a17e1dd5207a38e')
        self.assertNotEqual(*locators)
