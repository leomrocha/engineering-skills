"""The project entry point binds a pending request to the original branch and settings."""
import json
from pathlib import Path
import unittest

import test_launcher_fixture


class PendingRoundCustodyTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_launcher_fixture.LauncherFixtureTest()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        status = json.loads(self.fixture.cli('review-inputs', '--execute', code=3))
        self.job = status['id']

    def claim(self, code):
        return self.fixture.cli('claim', '--input-review', '--id', self.job, code=code)

    def test_setting_change_holds_claim_until_restored(self):
        config = self.fixture.repo / Path('tools/improvement-loop/targets.json')
        original = config.read_bytes()
        config.write_bytes(original + b'\n')
        self.assertIn('configuration changed', self.claim(2))
        config.write_bytes(original)
        self.assertEqual(json.loads(self.claim(0))['id'], self.job)

    def test_branch_switch_holds_claim_until_restored(self):
        self.fixture.git('switch', '-qc', 'other')
        self.assertIn('branch differs', self.claim(2))
        self.fixture.git('switch', '-q', 'master')
        self.assertEqual(json.loads(self.claim(0))['id'], self.job)
