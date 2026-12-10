"""Review verification control documentation at the installed read-only entry point."""
from hashlib import sha256
from .test_installed_ecss_reverification import DB, ROOT, run
import unittest


class ReportReview(unittest.TestCase):
    def test_control_records(self):
        db = ROOT / 'kb/engineering/engineering.sqlite3'
        before = sha256(db.read_bytes()).digest()
        role = run('scripts/package.py', 'route', 'independent-technical-reviewer', '--mode', 'local-retrieval')
        self.assertEqual(role['procedure']['id'], 'knowledge-search')
        records = [
            ('EVIDENCE-ACCESS', '5.4.4.2(a)', dict(available_material='cited supporting evidence',
                                                   consultation_access='available to customer')),
            ('REPORT-UPDATE', '5.4.4.1(b)', dict(update_sequence='after report approval',
                                                 update_timing='within agreed plan timescale')),
            ('BOARD-REQUEST', '5.4.4.1(c)', dict(interim_issue='available to board',
                                                 status_basis='current database status')),
            ('FINAL-SUBMISSION', '5.4.4.1(e)', dict(last_report='approved before submission',
                 recipient='verification control board', submission_timing='within customer-agreed timeframe')),
        ]
        for label, clause, facts in records:
            pin = dict(id='R-ECSS-VERIFICATION-CONTROL-' + label, rev=1, snapshot='ecss-report-control')
            source = run('kb/resources.py', '--db', DB, 'source', data=pin)['citation']
            self.assertEqual(source['locator'], '§' + clause + ', printed p. 26')
            scope = run('kb/resources.py', '--db', DB, 'get', data=pin)['scope']
            for inputs, expected in [(facts, 'PASS'), ({'project_closed': True}, 'UNKNOWN')]:
                result = run('kb/resources.py', '--db', DB, 'evaluate', data=dict(pin, scope=scope, facts=inputs))
                self.assertEqual(result['outcome'], expected)
        self.assertEqual(sha256(db.read_bytes()).digest(), before)
