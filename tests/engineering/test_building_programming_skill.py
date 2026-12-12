"""Exercise the architect's installed briefing and design-handoff workflow offline."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB as DB, needs_old_schema  # noqa: E402
SNAP = 'building-program-01'


class BuildingProgramming(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)

    def run_cli(self, script, *args, payload=None):
        result = subprocess.run([sys.executable, '-B', ROOT/script, *args],
            input=json.dumps(payload), capture_output=True, text=True, cwd=self.work, check=True)
        return json.loads(result.stdout)

    def evaluate(self, key, facts, scope=None):
        args = dict(id='R-ARCH-WBDG-'+key, rev=1, snapshot=SNAP)
        proc = self.run_cli('kb/resources.py','--db',DB,'get',payload=args)
        return self.run_cli('kb/resources.py','--db',DB,'evaluate',
            payload=dict(args,scope=scope or proc['scope'],facts=facts))

    @needs_old_schema
    def test_architect_decision_authority_site_and_design_release(self):
        role = self.run_cli('scripts/package.py','route','architect')
        self.assertNotIn('procedure', role)
        self.assertIn('building-programming.md', role['profile'])
        route = self.run_cli('scripts/package.py','route','architect','--mode','discussion')
        self.assertIn('references/building-programming.md', route['procedure']['content'])
        self.assertEqual(self.run_cli('scripts/package.py','route','architect','--mode','local-retrieval')['procedure']['id'],'knowledge-search')
        hits = self.run_cli('kb/resources.py','--db',DB,'discover',payload=dict(term='building program',kind='checklist',snapshot=SNAP))
        self.assertIn('R-ARCH-WBDG-HANDOFF',[r['id'] for r in hits])
        site = dict(site='fixture parcel A',access='access review T-5',topography='survey S1',utilities='utility record U4')
        missing = self.evaluate('SITE',site)
        self.assertEqual(missing['outcome'],'UNKNOWN')
        self.assertIn('restrictions',missing['missing_facts'])
        self.assertEqual(self.evaluate('SITE',dict(site,restrictions='fixture easement E-9'))['outcome'],'PASS')
        kickoff=dict(affected_users='museum operators',owner='owner board',records='meeting M1',remit='committee recommends; owner decides')
        self.assertEqual(self.evaluate('AUTH',kickoff)['outcome'],'PASS')
        release=dict(authority='owner board',design_handoff='issue H1',program_revision='B',signed=False)
        self.assertEqual(self.evaluate('HANDOFF',release)['outcome'],'FAIL')
        self.assertEqual(self.evaluate('HANDOFF',dict(release,signed=True))['outcome'],'PASS')
        self.assertEqual(self.evaluate('HANDOFF',release,scope='software architecture review')['outcome'],'NOT_APPLICABLE')
        for key in ('R-IFC-GID','R-CX-REVIEW'):
            r=self.run_cli('kb/resources.py','--db',DB,'get',payload=dict(id=key,rev=1,snapshot=SNAP))
            self.assertTrue(r['citation']['locator'])
            self.assertNotEqual(r['scope'],missing['scope'])
        self.assertEqual(list(self.work.iterdir()),[])

    @needs_old_schema
    def test_published_room_example(self):
        p=DB
        digest=hashlib.sha256(p.read_bytes()).digest()
        facts=dict(area_per_person=dict(unit='ft2/person',value=25),people=dict(unit='people',value=28))
        example=self.evaluate('EXHIBIT',facts)
        self.assertEqual(example['outcome'],'PASS')
        self.assertEqual((example['calculation']['value'],example['calculation']['unit']),(700,'ft2'))
        self.assertIn('Exhibit A',example['source']['locator'])
        self.assertEqual(self.evaluate('EXHIBIT',dict(people=facts['people']))['outcome'],'UNKNOWN')
        mismatch=dict(area_per_person=dict(unit='ft2/person',value=20),people=dict(unit='people',value=35))
        self.assertEqual(self.evaluate('EXHIBIT',mismatch)['outcome'],'FAIL')
        self.assertEqual(hashlib.sha256(p.read_bytes()).digest(),digest)
