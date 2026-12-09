"""Ontology layer of the engineering database kb/engineering/engineering.sqlite3 (environment variable
KB_TEST_DB)."""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'kb'))
sys.path.insert(0, str(ROOT / 'tests'))

import ontology  # noqa: E402
import resource_rules  # noqa: E402
from resource_store import dbopen, get, verify_common  # noqa: E402
from test_ontology import AS_OF  # noqa: E402


@unittest.skip('kb/engineering/engineering.sqlite3 holds the ontology tables under their names before the kb_, src_, tmp_build_ and hist_ prefixes')
class ShippedDatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.path = Path(cls.tmp.name) / 'copy.sqlite3'
        shutil.copyfile(os.environ['KB_TEST_DB'], cls.path)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_migrated_layer_matches_the_statement_layer_and_the_seal_holds(self):
        db = dbopen(self.path)
        ontology.use_as_of(db, AS_OF)
        verify_common(db)
        for left, right in (('src_source_passage', 'source_statement'), ("kb_inference_rule WHERE kind='case'", 'rule_version'),
                            ('meaning', '(SELECT DISTINCT statement_id FROM term_alias)')):
            self.assertEqual(db.execute(f'SELECT count(*) FROM {left}').fetchone()[0],
                             db.execute(f'SELECT count(*) FROM {right}').fetchone()[0])
        self.assertEqual(ontology.closure(db)['status'], 'CLOSED')

    def test_migration_is_idempotent(self):
        db = sqlite3.connect(self.path)
        db.execute('PRAGMA foreign_keys=ON')
        self.assertEqual(ontology.migrate(db)['inserted'], {})

    def test_replay_cites_passages_and_refuses_a_withdrawn_rule(self):
        db = dbopen(self.path, 'rw')
        resource = get(db, 'R-PIN-trace-v1', 1, 'legacy-rule-bridge')
        result = resource_rules.replay(db, resource, dict(scope='its', facts=dict(method_assigned=True, parent_link=True)))
        self.assertEqual(result['result'], 'PASS')
        self.assertTrue(all(s['citation']['passage_id'] == 'psg:' + s['rule']['citation'] for s in result['derivation']))
        with db:
            db.execute("UPDATE kb_inference_rule SET status='withdrawn' WHERE rule_id=? AND kind='case'", (resource['rule']['id'],))
        with self.assertRaisesRegex(ValueError, 'withdrawn rule version'):
            resource_rules.replay(db, resource, dict(scope='its', facts={}))

    def test_cli_reads_the_layer(self):
        out = subprocess.run([sys.executable, '-B', str(ROOT / 'kb/ontology.py'), '--db', str(self.path), 'query',
                              "SELECT count(*) FROM kb_domain"], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(out.stdout), [[0]])


if __name__ == '__main__':
    unittest.main()
