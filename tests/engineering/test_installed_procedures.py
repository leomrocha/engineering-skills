"""Exercise the installed role handoff against published NASA and ESA procedure versions."""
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
SNAPSHOT = 'nasa-base-03'


class InstalledProcedures(unittest.TestCase):
    def command(self, script, *args, payload=None):
        proc = subprocess.run(
            [sys.executable, '-B', ROOT / script, *args],
            input=json.dumps(payload) if payload is not None else '',
            text=True, capture_output=True, cwd=self.work, check=True)
        return json.loads(proc.stdout)

    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)

    def resource(self, op, **args):
        return self.command('kb/resources.py', '--db', DB, op, payload=args)

    @needs_old_schema
    def test_nasa_readiness_and_private_handoff(self):
        route = self.command('scripts/package.py', 'route', 'mechanical-engineer')
        self.assertEqual(route['mode'], 'wait')
        self.assertNotIn('procedure', route)
        discussion = self.command('scripts/package.py', 'route', 'mechanical-engineer', '--mode', 'discussion')
        self.assertIn('--mode local-retrieval', discussion['procedure']['content'])
        route = self.command('scripts/package.py', 'route', 'mechanical-engineer', '--mode', 'local-retrieval')
        self.assertIn('R-SEH-VERIFY-READY', route['procedure']['content'])
        opts = dict(kind='checklist', publisher='NASA', snapshot=SNAPSHOT)
        hits = self.resource('discover', term='verification preparation', **opts)
        hit = next(h for h in hits if h['id'] == 'R-SEH-VERIFY-READY')
        pin = dict(id=hit['id'], rev=hit['rev'], snapshot=SNAPSHOT)
        procedure = self.resource('get', **pin)
        facts = dict(article='fixture article A', plan_ref='fixture VP-9/3', available=True)
        decision = self.resource('evaluate', **pin, scope=hit['scope'], facts=facts)
        self.assertEqual((decision['outcome'], decision['next_step']), ('UNKNOWN', 'procedure_approved'))
        self.assertIn('procedure_approved', decision['missing_facts'])
        selected = self.resource('select', goal=hit['goal'], scope=hit['scope'], facts=facts, **opts)
        self.assertIn(hit['id'], [s['id'] for s in selected])
        facts['procedure_approved'] = True
        self.assertEqual(self.resource('evaluate', **pin, scope=hit['scope'], facts=facts)['outcome'], 'PASS')
        self.assertIn('5.3.1.2.1', procedure['citation']['locator'])
        md = ROOT / 'kb/engineering/markdown' / (pin['id'] + '-v1.md')
        self.assertIn(procedure['checklist'][-1]['criterion'], md.read_text())
        original = self.resource('source', **pin)
        self.assertEqual(original['citation']['edition_id'], decision['source']['edition_id'])
        common = DB
        before = hashlib.sha256(common.read_bytes()).digest()
        private = self.work / 'private.sqlite3'
        self.command('kb/resources.py', '--db', DB, 'private-init', private)
        self.command('kb/resources.py', '--db', DB, 'private-add', private, payload=dict(
            access_scope='PROJECT', kind='decision', id='case-9', rev=1,
            content='Request missing procedure approval from the project owner.', references=[pin]))
        disposition = self.command('kb/resources.py', '--db', DB, 'private-impact', private, payload=dict(
            access_scope='PROJECT', snapshot=SNAPSHOT))
        self.assertEqual(disposition[0]['disposition'], 'carry')
        self.assertEqual(self.command('kb/resources.py', '--db', DB, 'private-list', private,
                                     payload=dict(access_scope='PRIVATE')), [])
        self.assertEqual(hashlib.sha256(common.read_bytes()).digest(), before)

    @needs_old_schema
    def test_esa_procedures_via_offline_mcp(self):
        ids = ['R-ESA-SR-USER-TRACE', 'R-ESA-AD-DESIGN-TRADE']
        facts = [dict(software_id='fixture SR-18', user_id='fixture UR-2'),
                 dict(alternatives='fixture A and B', priority='fixture latency target', trade_record='fixture TR-3')]
        expected_editions = ['PSS-05-03', 'PSS-05-04']
        for key, actual, edition in zip(ids, facts, expected_editions):
            with self.subTest(id=key):
                pin = dict(id=key, rev=1, snapshot=SNAPSHOT)
                r = self.resource('get', **pin)
                calls = [
                    dict(id=1, method='initialize', params=dict(protocolVersion='2025-06-18')),
                    dict(method='notifications/initialized'),
                    dict(id=2, method='tools/call', params=dict(name='evaluate', arguments=dict(
                        **pin, scope=r['scope'], facts=actual))),
                    dict(id=3, method='tools/call', params=dict(name='evaluate', arguments=dict(
                        **pin, scope='current contract with no adoption of the historical method', facts=actual)))]
                stdin = ''.join(json.dumps(dict(jsonrpc='2.0', **c))+'\n' for c in calls)
                result = subprocess.run([sys.executable,'-B', ROOT/'kb/resources.py','--db',DB,'mcp'],
                                        input=stdin, capture_output=True, text=True, cwd=self.work, check=True)
                messages = [json.loads(line) for line in result.stdout.splitlines()]
                passed, outside = [row['result']['structuredContent']['result'] for row in messages[1:]]
                self.assertEqual((passed['outcome'], outside['outcome']), ('PASS', 'NOT_APPLICABLE'))
                self.assertEqual(passed['source']['issuer'], 'ESA')
                self.assertIn(edition, passed['source']['revision'])
                self.assertTrue(all(s['outcome']=='PASS' for s in passed['steps']))
                self.assertEqual(self.resource('evaluate', **pin, scope=r['scope'], facts=actual), passed)
