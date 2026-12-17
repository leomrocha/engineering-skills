"""Public catalog allowlist tests for the in-database discovery index."""
from pathlib import Path
import sqlite3
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / 'kb'))
import resource_store


class DiscoverySchemaTests(TestCase):
    def database(self, discovery_sql=None):
        db = sqlite3.connect(':memory:')
        db.executescript((ROOT / 'kb/schema.sql').read_text(encoding='utf-8'))
        db.executescript((ROOT / 'kb/ontology.sql').read_text(encoding='utf-8'))
        db.executescript(discovery_sql or (ROOT / 'kb/discovery.sql').read_text(encoding='utf-8'))
        return db

    def test_public_only_accepts_exact_discovery_schema(self):
        with self.database() as db:
            resource_store.public_only(db)

    def test_public_only_rejects_unrecognized_discovery_table(self):
        with self.database() as db:
            db.execute('CREATE TABLE discovery_private_payload(value TEXT)')
            with self.assertRaisesRegex(ValueError, 'common knowledge database'):
                resource_store.public_only(db)

    def test_public_only_rejects_unrecognized_discovery_column(self):
        sql = (ROOT / 'kb/discovery.sql').read_text(encoding='utf-8')
        sql = sql.replace('CREATE TABLE IF NOT EXISTS discovery_record (',
                          'CREATE TABLE IF NOT EXISTS discovery_record (private_payload TEXT,', 1)
        with self.database(sql) as db:
            with self.assertRaisesRegex(ValueError, 'discovery table columns'):
                resource_store.public_only(db)


if __name__ == '__main__':
    import unittest
    unittest.main()
