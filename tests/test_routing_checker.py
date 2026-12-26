"""Routing-patch qualification on synthetic, disposable packages."""
import difflib
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / 'skills/verified-improvement/check.py'
spec = importlib.util.spec_from_file_location('routing_checker', CHECK)
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)
WRITING = 'skills/engineering-writing/SKILL.md'
CLI = 'scripts/package.py'
LEGACY = """import argparse,json
p=argparse.ArgumentParser()
c=p.add_subparsers(dest='action',required=True)
c.add_parser('resolve').add_argument('role')
a=p.parse_args()
print(json.dumps({'id':a.role}))
"""
CURRENT = LEGACY.replace('a=p.parse_args()', """r=c.add_parser('route')
r.add_argument('role')
r.add_argument('--mode',default='wait')
a=p.parse_args()
if a.action=='route':
    row={'role':a.role,'mode':a.mode}
    if a.mode=='discussion':
        row['procedure']={'id':'engineering-discussion'}
    print(json.dumps(row))
    raise SystemExit""")
TEXT='---\nname: writing\ndescription: Write clearly.\n---\nBody.\n'


class RoutingCheckerTests(unittest.TestCase):
    def fixture(self, program=CURRENT, next_program=None):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        work=Path(temp.name)
        package=work/'base.zip'
        files={CLI:program, WRITING:TEXT}
        files['engineering-package.json']=json.dumps({'files':[*files,'engineering-package.json']})
        with ZipFile(package,'w') as archive:
            for name, value in files.items():
                archive.writestr(name,value)
        change=work/'change.patch'
        if next_program is None:
            path=WRITING
            change.write_text(f'--- a/{path}\n+++ b/{path}\n@@ -1,3 +1,4 @@\n'
                              ' ---\n name: writing\n description: Write clearly.\n+audit-fixture: true\n')
        else:
            path=CLI
            change.write_text(''.join(difflib.unified_diff(
                program.splitlines(True),next_program.splitlines(True),'a/'+path,'b/'+path)))
        review=dict(classification='COMMON',reviewer='Synthetic fixture',applicability='Test current baseline rejection',
                    patch_sha256=hashlib.sha256(change.read_bytes()).hexdigest(),
                    base_sha256=hashlib.sha256(package.read_bytes()).hexdigest(),paths=[path])
        return package,change,review

    def execute(self,fixture,ok):
        package,change,review=fixture
        review_path=package.parent/'review.json'
        review_path.write_text(json.dumps(review))
        result=subprocess.run([sys.executable,'-IB',CHECK,package,change,review_path],
                              text=True,capture_output=True,timeout=30)
        receipt=json.loads(result.stdout)
        self.assertEqual(result.returncode,0 if ok else 1,receipt)
        return receipt

    def test_current_and_legacy_replay(self):
        for fixture,capability,path,effect in (
                (self.fixture(),'supported',WRITING,'no regression, no improvement shown'),
                (self.fixture(LEGACY,CURRENT),'absent',CLI,'route added')):
            with self.subTest(capability=capability):
                r=self.execute(fixture,True)
                self.assertEqual(r['baseline_route'],capability)
                self.assertEqual(r['effect'],effect)
                self.assertTrue(r['rollback_exact'])
                self.assertEqual(r['changed_paths'],{'replay':[path],'rollback':[]})
                self.assertEqual(len(r['checks']),15)
                self.assertTrue(all(row['passed'] for row in r['checks']))

    def test_broken_route_and_resolver(self):
        broken=CURRENT.replace("'id':'engineering-discussion'","'id':'other'")
        for fixture,stage in ((self.fixture(broken),'original'),(self.fixture(CURRENT,broken),'replay'),
                (self.fixture(CURRENT,CURRENT.replace("{'id':a.role}","{'id':'bad'}")),'replay')):
            with self.subTest(stage=stage):
                r=self.execute(fixture,False)
                self.assertEqual(r['checks'][-1]['stage'],stage)
                self.assertFalse(r['checks'][-1]['passed'])
                self.assertNotIn('effect',r)

    def test_skill_description_names_the_logbook_and_the_routing_replay(self):
        text=(ROOT/'skills/verified-improvement/SKILL.md').read_text()
        description=next(line for line in text.splitlines() if line.startswith('description: '))
        self.assertIn('logbook',description)
        self.assertIn('routing',description)

    def replayed(self, cases, after=None):
        """A review with replay cases for a patch of the program that resolves a role."""
        package,change,review=self.fixture(CURRENT,after or CURRENT.replace("json.dumps({'id':a.role})","json.dumps({'id':a.role.strip()})"))
        return package,change,dict(review,replay=cases)

    CASE=dict(id='role with a space',args=[CLI,'resolve',' architect '],returncode=0,stdout='{"id": "architect"}\n')
    SAME=dict(id='plain role',args=[CLI,'resolve','architect'],returncode=0,stdout='{"id": "architect"}\n')

    def test_replay_cases_show_the_improvement_and_the_rollback(self):
        r=self.execute(self.replayed([self.CASE,self.SAME]),True)
        self.assertEqual((r['effect'],r['state']),('improvement shown: role with a space','VERIFIED_LOCAL'))
        self.assertEqual([(row['stage'],row['id'],row['passed']) for row in r['replay_cases']],
                         [('original','role with a space',False),('original','plain role',True),('replay','role with a space',True),
                          ('replay','plain role',True),('rollback','role with a space',False),('rollback','plain role',True)])
        self.assertEqual(len(r['checks']),15)
        code=dict(id='exit code',args=[CLI,'resolve'],returncode=0)
        after=CURRENT.replace("add_argument('role')\nr=","add_argument('role',nargs='?')\nr=")
        self.assertNotEqual(after,CURRENT)
        self.assertEqual(self.execute(self.replayed([code],after),True)['effect'],'improvement shown: exit code')

    def test_replay_without_a_gain_or_with_a_failure_blocks(self):
        wrong=dict(self.CASE,stdout='other\n')
        for cases,reason in (([self.SAME],'shows no improvement'),([self.CASE,wrong|dict(id='wrong')],'cases fail on the patched package: wrong'),
                             ([],'expected a list'),([self.CASE]*2,'two times'),([dict(self.CASE,args=['absent.py'])],'no Python file'),
                             ([dict(self.CASE,returncode='0')],'a case holds'),([dict(self.CASE,more=1)],'a case holds')):
            with self.subTest(reason=reason):
                r=self.execute(self.replayed(cases),False)
                self.assertIn(reason,r['reason'])
                self.assertNotIn('effect',r)

    def test_a_replay_with_another_result_after_the_rollback_blocks(self):
        real=checker.run_replay
        def changed(root,receipt,stage,cases):
            results=real(root,receipt,stage,cases)
            return {} if stage=='rollback' else results
        with patch.object(checker,'run_replay',side_effect=changed), self.assertRaisesRegex(ValueError,'after the rollback differ'):
            checker.qualify(*self.replayed([self.CASE]),{'checks':[]})

    def test_malformed_and_nonobject_resolver_output(self):
        for output in ("print('broken-json')", "print('null')", "print('[]')"):
            with self.subTest(output=output):
                fixture=self.fixture(CURRENT,CURRENT.replace("print(json.dumps({'id':a.role}))",output))
                result=self.execute(fixture,False)
                self.assertEqual(result['checks'][-1],dict(stage='replay',
                                 regression='resolve mechanical-engineer',passed=False))

    def test_review_gates(self):
        package,change,review=self.fixture()
        for k,v in [('reviewer',''),('classification','PROJECT'),('base_sha256','wrong'),
                    ('patch_sha256','wrong'),('paths',[CLI])]:
            with self.subTest(field=k):
                self.execute((package,change,dict(review,**{k:v})),False)

    def test_incomplete_rollback_blocks(self):
        fixture=self.fixture()
        real=checker.apply_patch
        def damaged(root,data,paths,reverse):
            real(root,data,paths,reverse)
            if reverse:
                (root/WRITING).write_text('incomplete rollback')
        with patch.object(checker,'apply_patch',side_effect=damaged):
            with self.assertRaisesRegex(ValueError,'incomplete rollback'):
                checker.qualify(*fixture,{'checks':[]})
