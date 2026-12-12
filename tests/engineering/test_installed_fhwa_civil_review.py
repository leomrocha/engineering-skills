"""Reproduce scoped document reviews through the installed civil-engineer route."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB as DB, needs_old_schema  # noqa: E402


def call(script, *args, data=None):
    result = subprocess.run([sys.executable, '-B', ROOT/script, *args], input=json.dumps(data),
                            capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


class CivilReview(unittest.TestCase):
    def setUp(self):
        route = call('scripts/package.py', 'route', 'civil-engineer', '--mode', 'local-retrieval')
        self.assertEqual(route['procedure']['id'], 'knowledge-search')

    def scoped(self, resource, snapshot, locator):
        pin = dict(id=resource, rev=1, snapshot=snapshot)
        source = call('kb/resources.py', '--db', DB, 'source', data=pin)['citation']
        self.assertEqual(source['issuer'], 'FHWA')
        self.assertIn(locator, source['locator'])
        scope = call('kb/resources.py', '--db', DB, 'get', data=pin)['scope']
        return lambda facts: call('kb/resources.py', '--db', DB, 'evaluate', data=dict(pin, scope=scope, facts=facts))

    @needs_old_schema
    def test_authoring_method_and_wording(self):
        author = self.scoped('R-FHWA-REQUIREMENTS-METHOD-AT-AUTHORING', 'fhwa-verification-method',
                             'Document Requirements')
        stage = {'assignment_stage': 'requirements documentation'}
        self.assertEqual(author(dict(stage, planned_method='inspection'))['outcome'], 'PASS')
        missing = author(stage)
        self.assertEqual(missing['outcome'], 'UNKNOWN')
        self.assertIn('planned_method', missing['missing_facts'])
        review = self.scoped('R-FHWA-REQUIREMENTS-METHOD-HUMAN', 'fhwa-verification-method', 'Table 5, Verifiable')
        method = {'assigned_method': 'present'}
        self.assertEqual(review(method)['outcome'], 'UNKNOWN')
        self.assertEqual(review(dict(method, wording_assessment='human review found ambiguous wording'))['outcome'], 'FAIL')
        self.assertEqual(review(dict(method, wording_assessment='human review supports verifiability'))['outcome'], 'PASS')

    def test_ecss_change_log(self):
        rows = (ROOT/'kb/rework/continuation/source-use.jsonl').read_text().splitlines()
        records = [record for row in rows if (record := json.loads(row)).get('handbook', {}).get('identifier') == 'ECSS-E-HB-10']
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertEqual(record['source_sha256'], '4356c749a03d77013a70fc3dce622dd2e0fc29702316f527a2b37fd29f4ded8a')
        self.assertEqual(record['locator'], 'Change log, PDF p. 3')
        self.assertEqual(record['standard_first_issue'], {'identifier':'ECSS-E-10A','date':'1996-04-19'})
        self.assertEqual(record['handbook']['status_at_source_revision'], 'planned, never issued, subsequently dropped')
        self.assertIn('separate ESA-issued general handbook remains open', (ROOT/'SOURCE-REGISTER.md').read_text())

    @needs_old_schema
    def test_trace_validity_and_coverage(self):
        trace = self.scoped('R-FHWA-REQUIREMENTS-TRACE-VALIDITY', 'fhwa-trace-review', 'Table 5, Necessary')
        linked = {'parent_link': 'present'}
        self.assertEqual(trace(linked)['outcome'], 'UNKNOWN')
        self.assertEqual(trace(dict(linked, relationship_review='reviewer rejected link'))['outcome'], 'FAIL')
        self.assertEqual(trace(dict(linked, relationship_review='person reviewed and confirmed the link'))['outcome'], 'PASS')
        coverage = self.scoped('R-FHWA-REQUIREMENTS-NEED-COVERAGE', 'fhwa-trace-review', 'Table 5, Complete')
        records = {'linked_requirements': 'one or more'}
        self.assertEqual(coverage(records)['outcome'], 'UNKNOWN')
        self.assertEqual(coverage(dict(records, coverage_assessment='stakeholder confirmed full coverage'))['outcome'], 'PASS')

    @needs_old_schema
    def test_equipment_omission(self):
        check = self.scoped('R-FHWA-NBI-EVENT-NO-LISTED-EQUIPMENT', 'fhwa-bridge-equipment-record', 'B.IE.12 Inspection Equipment')
        omitted = {'submission_observation': 'B.IE.12 omitted'}
        self.assertEqual(check(omitted)['outcome'], 'UNKNOWN')
        self.assertEqual(check(dict(omitted, equipment_review='listed equipment was used'))['outcome'], 'FAIL')
        result = check(dict(omitted, equipment_review='confirmed no listed equipment was used'))
        self.assertEqual(result['outcome'], 'PASS')
        self.assertIn('does not assess inspection adequacy', result['source']['limits'])

    def test_civil_review_permission_boundary(self):
        self.assertNotIn('procedure', call('scripts/package.py', 'route', 'civil-engineer'))
        discussion = call('scripts/package.py', 'route', 'civil-engineer', '--mode', 'discussion')
        self.assertEqual(discussion['procedure']['id'], 'engineering-discussion')
        with self.assertRaises(subprocess.CalledProcessError):
            call('scripts/package.py', 'route', 'civil-engineer', '--mode', 'execute-provider')

    @needs_old_schema
    def test_iaea_revision_approval_level(self):
        pin = dict(id='R-IAEA-MANAGEMENT-REVISION-APPROVAL', rev=1, snapshot='iaea-document-approval')
        citation = call('kb/resources.py', '--db', DB, 'source', data=pin)['citation']
        self.assertEqual(citation['issuer'], 'IAEA')
        self.assertEqual(citation['locator'], 'Requirement 8, para. 4.18, printed p. 12')
        self.assertIn('approval level only', citation['limits'])
        scope = call('kb/resources.py', '--db', DB, 'get', data=pin)['scope']
        for observations, expected in [
            (dict(initial_approval_level='division', revision_approval_level='division'), 'PASS'),
            (dict(initial_approval_level='board', revision_approval_level='board'), 'PASS'),
            (dict(initial_approval_level='board', revision_approval_level='division'), 'FAIL'),
            (dict(initial_approval_level='board'), 'UNKNOWN'),
        ]:
            result = call('kb/resources.py', '--db', DB, 'evaluate', data=dict(pin, scope=scope, facts=observations))
            self.assertEqual(result['outcome'], expected)
