"""Discovery schema stays exact during a normal ontology source import and retry."""
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
import discovery
import ontology
import resource_store
import row_write


class DiscoveryCurationTests(TestCase):
    def test_normal_source_import_after_discovery_preserves_index_and_retry(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / 'source.txt'
            source.write_text('Source evidence remains external.\n', encoding='utf-8')
            digest = hashlib.sha256(source.read_bytes()).hexdigest()
            source_list = root / 'sources.jsonl'
            source_list.write_text(json.dumps({'id': 'src-test', 'path': source.name, 'title': 'Bearing guide',
                                               'sha256': digest}) + '\n', encoding='utf-8')
            pages = root / 'pages.jsonl'
            pages.write_text(json.dumps({'locator': 'page 3', 'page_number': 3,
                                         'content': 'Bearing load limits and fatigue.',
                                         'text_status': 'native_text_verified',
                                         'evidence': {'review': 'fixture'}}) + '\n', encoding='utf-8')
            batch = root / 'discovery-batch'
            discovery.prepare_batch(source_list, 'src-test', batch, edition_id='ed-1', page_records=pages)
            db_path = root / 'canonical.sqlite3'
            (root / 'checks.json').write_text(json.dumps({'as_of': '2026-01-01'}), encoding='utf-8')
            db = ontology.open_db(db_path, 'init')
            try:
                discovery.import_batch(db_path, batch)
                discovery_schema = {
                    table: tuple(row_write.all_columns(db, table))
                    for table in ('discovery_source', 'discovery_record')
                }
                discovery_rows = {
                    table: tuple(tuple(row) for row in db.execute(f'SELECT * FROM {table} ORDER BY 1'))
                    for table in ('discovery_source', 'discovery_record')
                }
                fts_shadows = [row[0] for row in db.execute(
                    "SELECT name FROM sqlite_schema WHERE type='table' AND name LIKE 'discovery_fts_%' ORDER BY name")]
                fts_rows = {
                    table: tuple(tuple(row) for row in db.execute(f'SELECT * FROM {table}'))
                    for table in fts_shadows
                }
                source_ids = tuple(row[0] for row in db.execute(
                    'SELECT discovery_id FROM discovery_record ORDER BY discovery_id'))
                self.assertIn('discovery_source', row_write.time_tables(db))
                self.assertIn('discovery_record', row_write.time_tables(db))
                resource_store.public_only(db)
                db.execute('CREATE TABLE independent_timed (item_id TEXT PRIMARY KEY)')

                # This is the normal ontology import path: load() calls create(), which applies table upgrades.
                ontology.load(db, {'entities': [{'entity_id': 'ex:Imported', 'kind': 'class'}]})
                ontology.load(db, {'entities': [{'entity_id': 'ex:Imported', 'kind': 'class'}]})

                self.assertEqual(discovery_schema, {
                    table: tuple(row_write.all_columns(db, table))
                    for table in ('discovery_source', 'discovery_record')
                })
                self.assertEqual(discovery_rows, {
                    table: tuple(tuple(row) for row in db.execute(f'SELECT * FROM {table} ORDER BY 1'))
                    for table in ('discovery_source', 'discovery_record')
                })
                self.assertEqual(fts_rows, {
                    table: tuple(tuple(row) for row in db.execute(f'SELECT * FROM {table}'))
                    for table in fts_shadows
                })
                self.assertEqual(source_ids, tuple(row[0] for row in db.execute(
                    'SELECT discovery_id FROM discovery_record ORDER BY discovery_id')))
                self.assertNotIn('_created_at', discovery_schema['discovery_source'])
                self.assertNotIn('_last_updated_at', discovery_schema['discovery_record'])
                self.assertIn('independent_timed', row_write.time_tables(db))
                self.assertEqual(row_write.all_columns(db, 'independent_timed')[-3:], [*row_write.TIME_COLUMNS, row_write.ERROR_COLUMN])
                self.assertEqual(db.execute('SELECT entity_id FROM kb_entity WHERE entity_id=?',
                                            ('ex:Imported',)).fetchone()[0], 'ex:Imported')
                self.assertEqual(db.execute('SELECT count(*) FROM kb_entity WHERE entity_id=?',
                                            ('ex:Imported',)).fetchone()[0], 1)

                db.execute("INSERT INTO discovery_fts(discovery_fts) VALUES('integrity-check')")
                db.row_factory = sqlite3.Row
                rows, state = discovery.search_discoveries(db, {'query': 'Bearing load limits', 'mode': 'phrase',
                                                                   'page_size': 10})
                self.assertEqual(state['index'], 'ready')
                self.assertEqual([row['source_sha256'] for row in rows], [digest])
                self.assertEqual(rows[0]['discovery_id'], discovery._stable_id('src-test', 'ed-1', 'page 3'))

                # Attached schemas remain enumerable for merge callers, while timestamp upgrades skip the two
                # discovery tables and continue to upgrade an ordinary table.
                db.execute("ATTACH DATABASE ':memory:' AS attached")
                db.execute('CREATE TABLE attached.discovery_source (source_id TEXT)')
                db.execute('CREATE TABLE attached.discovery_record (discovery_id TEXT)')
                db.execute('CREATE TABLE attached.discovery_source_copy (id TEXT)')
                attached_names = row_write.time_tables(db, 'attached')
                self.assertIn('discovery_source', attached_names)
                self.assertIn('discovery_record', attached_names)
                self.assertEqual(row_write.add_time_columns(db, 'attached'), ['discovery_source_copy'])
                self.assertEqual(row_write.all_columns(db, 'attached.discovery_source'), ['source_id'])
                self.assertEqual(row_write.all_columns(db, 'attached.discovery_record'), ['discovery_id'])
            finally:
                db.close()


if __name__ == '__main__':
    import unittest
    unittest.main()
