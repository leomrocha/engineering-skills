import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class Selection(unittest.TestCase):
    def test_source_successor_handoff(self):
        route = json.loads(subprocess.check_output([sys.executable,'-B',ROOT/'scripts/package.py',
                            'route','architect','--mode','local-retrieval']))
        self.assertIn('original citation',route['procedure']['content'])
        case = dict(facts={},scopes={},rule_versions={'step-comparison-fields':1})
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)/'case.json'
            p.write_text(json.dumps(case))
            proof=json.loads(subprocess.check_output([sys.executable,'-B',ROOT/'kb/knowledge.py','--db',ROOT/'kb/engineering/engineering.sqlite3','infer',p]))
        row=next(r for r in proof['proof'] if r['rule']['id']=='step-comparison-fields')
        self.assertEqual(row['citation']['id'],'STEP-PROP')
        hits=json.loads(subprocess.check_output([sys.executable,'-B',ROOT/'kb/catalog.py','--db',ROOT/'kb/engineering/engineering.sqlite3','find',
                        'STEP7-PROP','--method','exact','--latest']))
        self.assertEqual(hits[0]['statement_id'],'STEP7-PROP')
