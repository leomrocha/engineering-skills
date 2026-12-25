"""Offline tests through the installed knowledge commands."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB, needs_old_schema  # noqa: E402


class Knowledge(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.db = OLD_SCHEMA_DB

    def cli(self, *args):
        return json.loads(subprocess.check_output(
            [sys.executable,'-B',ROOT/'kb/knowledge.py','--db',self.db,*args],cwd=self.work))

    @needs_old_schema
    def test_citations(self):
        self.check_citations()

    def check_citations(self):
        seed = json.loads((ROOT/'kb/seed.json').read_text())
        for record in seed['evidence']:
            self.assertEqual(self.cli('search',record['id']),[{k:v for k,v in record.items() if k!='statement_kind'}])
        self.assertIn('FHWA-METHOD',[r['id'] for r in self.cli('search','verification')])

    def test_rebuild(self):
        self.db = self.work/'new.sqlite3'
        seed = json.loads((ROOT/'kb/seed.json').read_text())
        build=('build','--seed',ROOT/'kb/seed.json')
        self.assertEqual(self.cli(*build)['inserted'],len(seed['evidence'])+len(seed['rules']))
        self.assertEqual(self.cli(*build)['inserted'],0)
        self.check_citations()

    @needs_old_schema
    def test_chain(self):
        # kb/promote.py gives the rule versions of the previous snapshot: a new version can need another input.
        case = dict(json.loads((ROOT/'kb/example.json').read_text()),
                    rule_versions=json.loads(os.environ.get('KB_TEST_RULE_VERSIONS') or '{}'))
        path = self.work/'case.json'
        for values,scope,expected in [([True],'applicable','PASS'),([False],'applicable','FAIL'),
                                      ([],'applicable','UNKNOWN'),([True,False],'applicable','CONFLICT'),
                                      ([True],'unknown','UNKNOWN'),([True],'not_applicable','NOT_APPLICABLE')]:
            case['facts']['method_assigned'] = values
            case['scopes']['its'] = scope
            path.write_text(json.dumps(case))
            result = self.cli('infer',path)
            self.assertEqual(result,self.cli('infer',path))
            rows = {r['rule']['id']:r for r in result['proof']}
            self.assertEqual(rows['method']['result'],expected)
            self.assertEqual(rows['trace']['premises']['method_documented'],expected)
            self.assertEqual(rows['trace']['result'],expected)
            self.assertEqual(result['decision'],'OPEN')

    @needs_old_schema
    def test_oversight_and_enrichment(self):
        case = self.work/'case.json'
        case.write_text(json.dumps(dict(subject='aircraft_design',scopes={'national_oversight':'applicable'},facts={})))
        proof = self.cli('infer',case)['proof']
        self.assertEqual(next(r for r in proof if r['rule']['id']=='iasa')['result'],'NOT_APPLICABLE')
        for identity in ('DBP-SE','WIKI-SE'):
            row, = self.cli('search',identity)
            primary, = self.cli('search',row['related_primary'])
            self.assertEqual((primary['issuer'],primary['revision']),('NASA','NASA/SP-2016-6105 Rev 2'))
            seed = dict(evidence=[primary,row],rules=[dict(id='invalid',version=1,citation=identity,
                        inputs=['some_fact'],scope='its',output='invalid')])
            path = self.work/'seed.json'
            path.write_text(json.dumps(seed))
            proc = subprocess.run([sys.executable,ROOT/'kb/knowledge.py','--db',self.work/'bad.db',
                                   'build','--seed',path],capture_output=True,text=True)
            self.assertNotEqual(proc.returncode,0)
            self.assertIn('cannot support',proc.stderr)
        for identity in ('FAA-AC','IAEA-GOV','MIT-TRADE','NSPE-COMP','ISO-SCOPE','NIST-HIST'):
            self.assertTrue(self.cli('search',identity)[0]['behavior'])
