"""Synthetic tests for offline acquisition discovery and the read-only FTS helper."""
import hashlib
import json
from pathlib import Path
import sqlite3
from threading import Event
from tempfile import TemporaryDirectory
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]
import sys
from unittest.mock import patch
sys.path.insert(0, str(ROOT / 'kb'))
import collection_store
import discovery


class DiscoveryIndexTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'manual.txt'
        self.source.write_text('Source bytes remain external.\n', encoding='utf-8')
        self.source_list = self.root / 'sources.jsonl'
        self.source_list.write_text(json.dumps({'id': 'src-one', 'path': 'manual.txt', 'title': 'Bearing guide',
                                                'edition': 'rev A', 'language': 'ja',
                                                'sha256': discovery._digest(self.source)}) + '\n',
                                    encoding='utf-8')
        self.db_path = self.root / 'canonical.sqlite3'
        with sqlite3.connect(self.db_path) as db:
            db.execute('CREATE TABLE asserted_fact(subject TEXT, predicate TEXT, object TEXT)')
            db.execute("INSERT INTO asserted_fact VALUES('s','p','o')")
            db.commit()

    def _batch(self, edition='rev A', content='A bearing guide defines thermal limits.'):
        pages = self.root / (edition.replace(' ', '_') + '.jsonl')
        pages.write_text(json.dumps({'locator': 'PDF physical page 3', 'page_number': 3,
                                     'content': content, 'language': 'en',
                                     'text_status': 'native_text_verified',
                                     'evidence': {'review': 'compared with rendered page 3'}}) + '\n',
                         encoding='utf-8')
        output = self.root / ('batch-' + edition.replace(' ', '_'))
        discovery.prepare_batch(self.source_list, 'src-one', output, edition_id=edition,
                                page_records=pages, source_kind='pdf', text_status='metadata_only',
                                ocr_status='not_applicable')
        return output

    def _ontology_view_target(self, as_of='2026-12-23'):
        """Add the minimum ontology view and checks date needed to exercise writer setup."""
        checks = self.db_path.parent / 'checks.json'
        checks.write_text(json.dumps({'as_of': as_of}), encoding='utf-8')
        with sqlite3.connect(self.db_path) as db:
            db.execute('CREATE VIEW current_meaning AS SELECT as_of_date() AS evaluated_on')
        return checks

    def test_import_batch_registers_as_of_before_schema_install(self):
        batch = self._batch()
        self._ontology_view_target()
        original = discovery._install_schema

        def verify_date_registered(db):
            self.assertEqual(db.execute('SELECT evaluated_on FROM current_meaning').fetchone()[0], '2026-12-23')
            return original(db)

        with patch.object(discovery, '_install_schema', side_effect=verify_date_registered):
            discovery.import_batch(self.db_path, batch)
        with sqlite3.connect(self.db_path) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM discovery_record').fetchone()[0], 2)

    def test_a_file_with_another_writer_gets_no_record_and_a_named_cause(self):
        discovery.import_batch(self.db_path, self._batch())
        preview = discovery.remove_source(self.db_path, 'src-one', 'rev A')['preview']
        batch = self._batch('rev B')
        selection = self.root / 'selection.json'
        selection.write_text(json.dumps({'schema': 'engineering-skills-discovery-selection/1', 'items': []}))
        marker = dict(format=collection_store.WRITER, version=1, collection='widgets', writer='postgresql', generation=1, state='done')
        collection_store.writer_file(self.db_path).write_text(json.dumps(marker))
        before = self.db_path.read_bytes(), selection.read_bytes()
        for name, call in (('import_batch', lambda: discovery.import_batch(self.db_path, batch)),
                           ('import_many', lambda: discovery.import_many(self.db_path, selection)),
                           ('remove_source', lambda: discovery.remove_source(self.db_path, 'src-one', 'rev A', confirm=preview))):
            with self.subTest(name), self.assertRaisesRegex(collection_store.StoreFault, 'PostgreSQL is the writer of the collection widgets'):
                call()
        self.assertTrue((self.db_path.read_bytes(), selection.read_bytes()) == before, 'a file changed')
        self.assertEqual(discovery.remove_source(self.db_path, 'src-one', 'rev A')['outcome'], 'preview')
        collection_store.writer_file(self.db_path).write_text(json.dumps(dict(marker, writer='sqlite', generation=2)))
        discovery.import_batch(self.db_path, batch)
        self.assertEqual(discovery.remove_source(self.db_path, 'src-one', 'rev A', confirm=preview)['outcome'], 'removed')

    def test_import_many_registers_as_of_before_schema_and_replay_adds_no_rows(self):
        batch = self._batch()
        self._ontology_view_target()
        manifest = json.loads((batch / 'discovery-batch.json').read_text(encoding='utf-8'))
        selection_path = self.root / 'selection-with-ontology.json'
        selection_path.write_text(json.dumps({
            'schema': 'engineering-skills-discovery-selection/1',
            'items': [{'entry_sha256': 'entry-one', 'entry': {'id': 'src-one'},
                       'edition_id': manifest['edition_id']}],
            'prepared': {'entry-one': {'selection_status': 'prepared', 'batch': str(batch)}},
        }), encoding='utf-8')
        original = discovery._install_schema

        def verify_date_registered(db):
            self.assertEqual(db.execute('SELECT evaluated_on FROM current_meaning').fetchone()[0], '2026-12-23')
            return original(db)

        with patch.object(discovery, '_install_schema', side_effect=verify_date_registered):
            result = discovery.import_many(self.db_path, selection_path)
        self.assertEqual(result['imported'], 1)
        replay = discovery.import_many(self.db_path, selection_path)
        self.assertEqual(replay['attempted'], 0)
        with sqlite3.connect(self.db_path) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM discovery_record').fetchone()[0], 2)

    def test_import_batch_with_an_invalid_as_of_fails_before_schema_writes(self):
        self._ontology_view_target().write_text(json.dumps({'as_of': 'not-a-date'}), encoding='utf-8')
        with self.assertRaises(ValueError):
            discovery.import_batch(self.db_path, self._batch())
        with sqlite3.connect(self.db_path) as db:
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                                         "AND name='discovery_record'").fetchone())

    def test_import_batch_without_an_as_of_date_stores_the_records(self):
        phrase = 'bearing\u2028軸受\u2029limits\u0085verified'
        batch, checks = self._batch(content=phrase), self._ontology_view_target()
        self.assertIn(phrase.encode(), (batch / 'discovery-records.jsonl').read_bytes())
        checks.unlink()
        discovery.import_batch(self.db_path, batch)
        with sqlite3.connect(self.db_path) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM discovery_record WHERE content=?',
                                        (phrase,)).fetchone()[0], 1)

    def test_import_failed_http_metadata_retains_attempt_evidence_and_replay_has_no_duplicates(self):
        with sqlite3.connect(self.db_path) as db:
            old_schema = discovery.SCHEMA.read_text(encoding='utf-8')
            start = old_schema.index('source_sha256 TEXT CHECK((source_sha256')
            end = old_schema.index('  kind TEXT', start)
            db.executescript(old_schema[:start] +
                             'source_sha256 TEXT NOT NULL CHECK(length(source_sha256)=64),\n' +
                             old_schema[end:])
        discovery.import_batch(self.db_path, self._batch())
        with sqlite3.connect(self.db_path) as db:
            source_digest = next(row for row in db.execute('PRAGMA table_info(discovery_record)')
                                 if row[1] == 'source_sha256')
            self.assertEqual(source_digest[3], 1)
        failed_list = self.root / 'failed-sources.jsonl'
        failed_entry = {'id': 'src-http-failed', 'path': 'missing.pdf', 'title': 'Unavailable manual',
                        'status': discovery.acquire.INVALID_SOURCE,
                        'reason': 'HTTP 503 Service Unavailable'}
        failed_list.write_text(json.dumps(failed_entry) + '\n', encoding='utf-8')
        batch = self.root / 'failed-batch'
        discovery.prepare_batch(failed_list, 'src-http-failed', batch, discovery_status='failed',
                                source_kind='pdf', text_status='metadata_only', ocr_status='pending')
        self._ontology_view_target()
        discovery.import_batch(self.db_path, batch)
        with sqlite3.connect(self.db_path) as db:
            source_digest = next(row for row in db.execute('PRAGMA table_info(discovery_record)')
                                 if row[1] == 'source_sha256')
            self.assertEqual(source_digest[3], 0)
        discovery.import_batch(self.db_path, batch)
        with sqlite3.connect(self.db_path) as db:
            source = db.execute('SELECT source_sha256,discovery_status,evidence_json FROM discovery_source '
                                'WHERE source_id=?', ('src-http-failed',)).fetchone()
            self.assertIsNone(source[0])
            self.assertEqual(source[1], 'failed')
            self.assertIn('HTTP 503 Service Unavailable', source[2])
            self.assertEqual(db.execute('SELECT count(*) FROM discovery_record WHERE source_id=?',
                                        ('src-http-failed',)).fetchone()[0], 1)

    def test_import_search_pagination_filter_and_same_file_readonly(self):
        batch = self._batch()
        result = discovery.import_batch(self.db_path, batch)
        self.assertEqual(result['records'], 2)  # one metadata row and one physical page
        # A retry keeps the original row, and a widened batch adds the next page.
        pages = self.root / 'widen.jsonl'
        pages.write_text(json.dumps({'locator': 'PDF physical page 4', 'page_number': 4,
                                     'content': 'Fatigue resistance under cyclic loading.',
                                     'text_status': 'native_text_candidate'}) + '\n', encoding='utf-8')
        widened = self.root / 'batch-widened'
        discovery.prepare_batch(self.source_list, 'src-one', widened, edition_id='rev A', page_records=pages,
                                source_kind='pdf', text_status='metadata_only', ocr_status='not_applicable')
        discovery.import_batch(self.db_path, widened)
        uri = f'file:{self.db_path}?mode=ro'
        with sqlite3.connect(uri, uri=True) as db:
            db.row_factory = sqlite3.Row
            rows, state = discovery.search_discoveries(db, {'query': 'thermal limits', 'page_size': 1})
            self.assertEqual(state['count'], 1)
            self.assertFalse(state['has_more'])
            self.assertEqual(rows[0]['page_number'], 3)
            self.assertEqual(rows[0]['matches']['method'], 'sqlite-fts5-bm25')
            exact, exact_state = discovery.search_discoveries(
                db, {'query': rows[0]['discovery_id'], 'page_size': 10})
            self.assertEqual(exact_state['outcome'], 'complete')
            self.assertEqual(exact_state['count'], 1)
            self.assertEqual(exact[0]['discovery_id'], rows[0]['discovery_id'])
            self.assertGreater(rows[0]['score'], 0.0)
            self.assertLess(rows[0]['score'], 1.0)
            self.assertNotIn('ngram_text', rows[0])
            page = discovery.get_discovery(db, 'src-one', 'rev A', page=3)
            self.assertEqual(page['records'][0]['evidence']['review'], 'compared with rendered page 3')
            self.assertEqual(db.execute('SELECT count(*) FROM asserted_fact').fetchone()[0], 1)
            with self.assertRaises(sqlite3.OperationalError):
                db.execute("INSERT INTO discovery_source VALUES('x','y','" + '0' * 64 + "','pdf','','{}','ready','metadata_only','pending','{}','now')")

    def test_pdf_source_evidence_labels_last_window_and_page_rows_cover_widened_source(self):
        pdf = self.root / 'windowed.pdf'
        pdf.write_bytes(b'synthetic PDF bytes; extraction is controlled by the test')
        digest = discovery._digest(pdf)
        source_list = self.root / 'windowed-sources.jsonl'
        source_list.write_text(''.join(json.dumps({'id': source_id, 'path': pdf.name,
                                                    'title': source_id, 'sha256': digest}) + '\n'
                                       for source_id in ('src-widened', 'src-single')),
                               encoding='utf-8')
        original_rows = {}

        def fake_pdf_records(source_path, page_range, language='', page_status=None, payload_path=None,
                             source_id=None, source_sha256=None, language_overrides=None,
                             expected_payload_sha256=None):
            first, last = page_range
            rows = [{'locator': f'PDF physical page {page}', 'page_number': page,
                     'content': f'{source_id} physical page {page}', 'language': 'en',
                     'text_status': 'native_text_candidate', 'ocr_status': 'pending',
                     'evidence': {'synthetic_fixture': True}}
                    for page in range(first, last + 1)]
            return rows, {'selected': [first, last], 'total_pages': 4,
                           'payload_pages': [], 'fallback_pages': list(range(first, last + 1))}

        with patch.object(discovery, '_pdf_records', side_effect=fake_pdf_records):
            widened_out = self.root / 'widened-selection'
            first = discovery.prepare_many(source_list, widened_out, limit=1, offset=0,
                                           source_kinds=['pdf'], pdf_pages='1-2')
            self.assertEqual(first['prepared'], 1)
            widened_batch = Path(first['items'][0]['batch'])
            first_manifest = json.loads((widened_batch / 'discovery-batch.json').read_text(encoding='utf-8'))
            first_rows_path = widened_batch / 'discovery-records.jsonl'
            first_rows_bytes = first_rows_path.read_bytes()
            first_rows = [json.loads(line) for line in first_rows_bytes.decode('utf-8').splitlines()]
            self.assertEqual(first_manifest['records_sha256'], hashlib.sha256(first_rows_bytes).hexdigest())
            original_rows = {row['page_number']: row for row in first_rows if row['page_number'] is not None}
            self.assertEqual(first_manifest['evidence']['pdf_coverage']['selected'], [1, 2])
            discovery.import_batch(self.db_path, widened_batch)
            with sqlite3.connect(f'file:{self.db_path}?mode=ro', uri=True) as db:
                db.row_factory = sqlite3.Row
                first_source = discovery.get_discovery(db, 'src-widened')
                self.assertEqual(first_source['evidence']['last_import_window'], {
                    'first_physical_page': 1, 'last_physical_page': 2, 'total_physical_pages': 4})
                self.assertEqual(first_source['evidence']['pdf_coverage']['selected'], [1, 2])

            widened = discovery.prepare_many(source_list, widened_out, limit=1, offset=0,
                                               source_kinds=['pdf'], pdf_pages='3-4', resume=True)
            self.assertEqual(widened['prepared'], 1)
            widened_batch = Path(widened['items'][0]['batch'])
            widened_manifest = json.loads((widened_batch / 'discovery-batch.json').read_text(encoding='utf-8'))
            widened_rows_bytes = (widened_batch / 'discovery-records.jsonl').read_bytes()
            widened_rows = [json.loads(line) for line in widened_rows_bytes.decode('utf-8').splitlines()]
            self.assertEqual(widened_manifest['records_sha256'], hashlib.sha256(widened_rows_bytes).hexdigest())
            self.assertEqual(widened_manifest['source_sha256'], digest)
            for row in widened_rows:
                if row.get('page_number') in original_rows:
                    self.assertEqual(row, original_rows[row['page_number']])
            evidence = widened_manifest['evidence']
            self.assertEqual(evidence['pdf_coverage']['selected'], [3, 4])
            discovery.import_batch(self.db_path, widened_batch)

            single_out = self.root / 'single-selection'
            single = discovery.prepare_many(source_list, single_out, limit=1, offset=1,
                                            source_kinds=['pdf'], pdf_pages='1-4')
            self.assertEqual(single['prepared'], 1)
            single_batch = Path(single['items'][0]['batch'])
            single_manifest = json.loads((single_batch / 'discovery-batch.json').read_text(encoding='utf-8'))
            self.assertEqual(single_manifest['evidence']['pdf_coverage']['selected'], [1, 4])
            discovery.import_batch(self.db_path, single_batch)

        with sqlite3.connect(f'file:{self.db_path}?mode=ro', uri=True) as db:
            db.row_factory = sqlite3.Row
            widened_record = discovery.get_discovery(db, 'src-widened')
            widened_pages = sorted(record['page_number'] for record in widened_record['records']
                                   if record['page_number'] is not None)
            self.assertEqual(widened_pages, [1, 2, 3, 4])
            self.assertEqual(widened_record['evidence']['pdf_coverage']['selected'], [3, 4])
            self.assertEqual(widened_record['evidence']['last_import_window'], {
                'first_physical_page': 3, 'last_physical_page': 4, 'total_physical_pages': 4})
            self.assertEqual(widened_record['evidence']['cumulative_coverage_authority']['page_field'],
                             'page_number')
            single_record = discovery.get_discovery(db, 'src-single')
            single_pages = sorted(record['page_number'] for record in single_record['records']
                                  if record['page_number'] is not None)
            self.assertEqual(single_pages, [1, 2, 3, 4])
            self.assertEqual(single_record['evidence']['last_import_window'], {
                'first_physical_page': 1, 'last_physical_page': 4, 'total_physical_pages': 4})
            self.assertEqual(db.execute('SELECT count(*) FROM asserted_fact').fetchone()[0], 1)

    def test_same_source_digest_can_have_two_editions_and_exact_source_lookup(self):
        first = self._batch('rev A', 'text for first edition')
        discovery.import_batch(self.db_path, first)
        second = self._batch('rev B', 'text for second edition')
        discovery.import_batch(self.db_path, second)
        with sqlite3.connect(f'file:{self.db_path}?mode=ro', uri=True) as db:
            db.row_factory = sqlite3.Row
            response = discovery.get_discovery(db, 'src-one')
            self.assertEqual(response['status'], 'edition-required')
            exact, state = discovery.search_discoveries(db, {'query': 'src-one', 'page_size': 1})
            self.assertEqual(exact[0]['source_id'], 'src-one')
            self.assertEqual(exact[0]['score'], 1.0)
            self.assertTrue(state['has_more'])
            next_page, next_state = discovery.search_discoveries(db, {'query': 'src-one', 'page_size': 1, 'offset': 1})
            self.assertEqual(len(next_page), 1)
            self.assertFalse(next_state['has_more'])

    def test_metadata_title_exact_id_and_two_character_japanese_substrings(self):
        pages = self.root / 'ja.jsonl'
        pages.write_text(json.dumps({'locator': 'PDF physical page 12', 'page_number': 12,
                                     'content': '床下の礎石や束石には安山岩を使用する。',
                                     'language': 'ja', 'text_status': 'native_text_candidate'}) + '\n',
                         encoding='utf-8')
        batch = self.root / 'ja-batch'
        discovery.prepare_batch(self.source_list, 'src-one', batch, edition_id='ed:src-one',
                                page_records=pages, source_kind='pdf', text_status='metadata_only',
                                ocr_status='pending')
        discovery.import_batch(self.db_path, batch)
        with sqlite3.connect(f'file:{self.db_path}?mode=ro', uri=True) as db:
            db.row_factory = sqlite3.Row
            for term in ('床下の礎石や束石', '安山岩', '礎石', '束石'):
                rows, state = discovery.search_discoveries(db, {'term': term, 'page_size': 10, 'language': 'ja'})
                self.assertEqual(state['outcome'], 'complete', term)
                self.assertTrue(any(row['page_number'] == 12 for row in rows), term)
            title, _ = discovery.search_discoveries(db, {'query': 'Bearing guide', 'page_size': 10,
                                                          'text_status': 'metadata_only'})
            self.assertTrue(any(row['locator'] == 'source metadata' for row in title))
            exact, _ = discovery.search_discoveries(db, {'query': 'src-one', 'page_size': 10})
            self.assertTrue(any(row['source_id'] == 'src-one' for row in exact))

    def test_preparation_rejects_unproven_verified_text_and_changed_retry(self):
        pages = self.root / 'bad.jsonl'
        pages.write_text(json.dumps({'locator': 'page 1', 'content': 'unreviewed',
                                     'text_status': 'native_text_verified'}) + '\n', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'review evidence'):
            discovery.prepare_batch(self.source_list, 'src-one', self.root / 'bad-batch', page_records=pages)

    def test_prepare_many_initializes_fresh_structured_source_directory(self):
        source = self.root / 'catalog.json'
        source.write_text(json.dumps({'items': [{'name': 'mortise', 'use': 'post connection'},
                                                 {'name': 'tenon', 'use': 'member end'}]}),
                          encoding='utf-8')
        source_list = self.root / 'structured-sources.jsonl'
        source_list.write_text(json.dumps({'id': 'src-structured', 'path': source.name,
                                           'title': 'Joinery catalog',
                                           'sha256': discovery._digest(source)}) + '\n', encoding='utf-8')
        output = self.root / 'fresh-output'
        result = discovery.prepare_many(source_list, output, limit=1, source_kinds=['structured'])
        item, = result['items']
        self.assertEqual(item['selection_status'], 'prepared')
        batch = Path(item['batch'])
        manifest = json.loads((batch / 'discovery-batch.json').read_text(encoding='utf-8'))
        rows = [json.loads(line) for line in (batch / 'discovery-records.jsonl').read_text(encoding='utf-8').splitlines()]
        self.assertEqual(manifest['source_kind'], 'structured')
        self.assertEqual(manifest['source_sha256'], discovery._digest(source))
        self.assertEqual(sum(bool(row['content']) for row in rows), 2)
        self.assertTrue(all(row['row_locator'] for row in rows if row['locator'] != 'source metadata'))

    def _prepared(self, name, text, **entry):
        source = self.root / name
        source.write_text(text, encoding='utf-8')
        source_list = self.root / f'{name}.jsonl'
        source_list.write_text(json.dumps({'id': 'src-text', 'path': source.name, 'title': 'Joinery text',
                                           'sha256': discovery._digest(source), **entry}) + '\n', encoding='utf-8')
        batch = Path(discovery.prepare_many(source_list, self.root / f'{name}-out', limit=1)['items'][0]['batch'])
        return (json.loads((batch / 'discovery-batch.json').read_text(encoding='utf-8')),
                [json.loads(line) for line in (batch / 'discovery-records.jsonl').read_text(encoding='utf-8').splitlines()])

    def test_a_data_table_in_a_text_file_gives_no_page(self):
        tables = {'tabs': 'code\tname\tuse\n' + ''.join(f'J{n}\tjoint {n}\tuse {n}\n' for n in range(60)),
                  'bars': ''.join(f'J{n}|joint|{n * n}|post\n' for n in range(60)),
                  'fixed': ''.join(f'J{n:<9}joint number {n:<9}post connection\n' for n in range(60))}
        for name, text in tables.items():
            with self.subTest(name):
                manifest, rows = self._prepared(f'{name}.txt', text)
                self.assertFalse([row for row in rows if row['locator'] != 'source metadata'])
                self.assertIn('table_import.py', json.dumps(manifest))

    def test_rst_discovery_preserves_note_and_repeated_heading_locations(self):
        note = '.. note::\n\n   Late middleware caveat.'
        _, rows = self._prepared('note.rst', note)
        self.assertIn(note, [row['content'] for row in rows])
        text = 'API\n===\n\nfirst\n\nAPI\n===\n\nsecond middleware caveat'
        manifest, rows = self._prepared('guide.rst', text)
        pages = [row for row in rows if row['locator'] != 'source metadata']
        self.assertEqual(len(pages), 2)
        self.assertEqual(len({row['locator'] for row in pages}), 2)
        self.assertEqual({row['source_sha256'] for row in pages}, {hashlib.sha256(text.encode()).hexdigest()})
        self.assertEqual({row['evidence']['heading'] for row in pages}, {'API', 'API #2'})

    def test_reading_text_is_no_table_and_a_long_text_gives_pages_without_loss(self):
        lines = [f'The joint {n} holds' + ' a post and a beam' * (n % 7 + 1) + '.' for n in range(2000)]
        text = '\n'.join(lines) + '\n' + 'x' * (discovery.PAGE_TEXT * 2 + 5) + '\n'
        _, rows = self._prepared('long.txt', text)
        pages = [row for row in rows if row['locator'] != 'source metadata']
        self.assertGreater(len(pages), 3)
        self.assertLessEqual(max(len(row['content']) for row in pages), discovery.PAGE_TEXT)
        self.assertEqual(len({row['locator'] for row in pages}), len(pages))
        pages.sort(key=lambda row: int(row['locator'].rsplit(' ', 1)[1]))
        self.assertEqual(''.join(row['content'] for row in pages), text)
        self.assertEqual(discovery.table_shape(self.root / 'long.txt'), '')

    def test_the_source_list_can_say_that_a_file_is_reading_text(self):
        text = ''.join(f'post | beam | brace of frame {n}\n' for n in range(60))
        self.assertEqual(len(self._prepared('frame.txt', text)[1]), 1)
        _, rows = self._prepared('frame-text.txt', text, data_table=False)
        self.assertIn('brace of frame 59', ''.join(row['content'] for row in rows))

    def test_an_absent_record_of_a_present_source_gives_a_reason(self):
        discovery.import_batch(self.db_path, self._batch())
        with sqlite3.connect(f'file:{self.db_path}?mode=ro', uri=True) as db:
            db.row_factory = sqlite3.Row
            known = discovery.get_discovery(db, 'src-one')
            self.assertNotIn('reason', known)
            for old in ({'record_id': 'disc:' + '0' * 64}, {'page': 9999}):
                reply = discovery.get_discovery(db, 'src-one', **old)
                self.assertEqual((reply['status'], reply['records']), ('record-missing', []))
                self.assertIn('lists the present records', reply['reason'])

    def test_the_form_of_a_long_text_equals_the_form_of_its_characters(self):
        part = 'Écrou à œillet, Straße İzmir ½ Å ﬁn Σίσυφος Ꭰ ＡＢ 日本 ガ \ud800 x\u0301 '
        text = (part + 'post and beam connection ' * 40) * 200
        self.assertGreater(len(text), discovery.FOLD_BYTES)
        self.assertEqual(discovery._fold(text), text.translate(discovery.FOLDS))

    def test_invalid_pattern_reports_incomplete_and_cancelled_query_stays_cancelled(self):
        batch = self._batch()
        discovery.import_batch(self.db_path, batch)
        with sqlite3.connect(f'file:{self.db_path}?mode=ro', uri=True) as db:
            db.row_factory = sqlite3.Row
            _, invalid = discovery.search_discoveries(db, {'query': '*', 'page_size': 5})
            self.assertEqual(invalid['outcome'], 'incomplete')
            event = Event()
            event.set()
            rows, cancelled = discovery.search_discoveries(db, {'query': 'thermal',
                                                                  '_cancel_event': event},
                                                            deadline=None)
            self.assertEqual(rows, [])
            self.assertEqual(cancelled['index'], 'cancelled')
            self.assertEqual(cancelled['outcome'], 'incomplete')

    def test_native_payload_language_candidate_survives_reviewed_override(self):
        source_digest = discovery._digest(self.source)
        content = 'Texte français de cette page.'
        extraction_digest = discovery.hashlib.sha256(content.encode('utf-8')).hexdigest()
        payload = self.root / 'native.jsonl'
        payload.write_text(json.dumps({'page_number': 1, 'locator': 'PDF physical p.1',
                                       'content': content, 'language': 'fr',
                                       'text_status': 'native_text_candidate',
                                       'evidence': {'source_sha256': source_digest,
                                                    'native_extraction_sha256': extraction_digest}}) + '\n',
                           encoding='utf-8')
        payload_digest = discovery._digest(payload)
        rows = discovery._read_native_payload(payload, 'src-one', source_digest, (1, 1), payload_digest, ['native_text_candidate'])
        row = rows[1]
        self.assertEqual(row['language_candidate'], 'fr')
        overrides = {('src-one', source_digest, 1, extraction_digest): {
            'observed_page_language': 'mul', 'registry_language': 'en',
            'heuristic_candidate': 'fr', 'notes': 'reviewed page'}}
        discovery._apply_page_language(row, 'src-one', source_digest, 'en', overrides)
        self.assertEqual(row['language'], 'mul')
        self.assertEqual(row['language_candidate'], 'fr')
        self.assertEqual(row['language_declared'], 'en')
        self.assertEqual(row['language_reviewed'], 'mul')
        self.assertEqual(row['language_status'], 'reviewed')

    def test_intentionally_unindexed_payload_keeps_raw_digest_with_receipt(self):
        source_digest = discovery._digest(self.source)
        raw_digest = 'f' * 64
        payload = self.root / 'omitted.jsonl'
        payload.write_text(json.dumps({'page_number': 1, 'locator': 'PDF physical p.1',
                                       'content': '', 'language': 'fr',
                                       'text_status': 'short_text_review',
                                       'evidence': {'source_sha256': source_digest,
                                                    'native_extraction_sha256': raw_digest}}) + '\n',
                           encoding='utf-8')
        rows = discovery._read_native_payload(payload, 'src-one', source_digest, (1, 1),
                                               discovery._digest(payload), ['short_text_review'])
        row = rows[1]
        self.assertEqual(row['content'], '')
        self.assertEqual(row['evidence']['native_extraction_sha256'], raw_digest)
        self.assertEqual(row['evidence']['payload_content_sha256'], discovery.hashlib.sha256(b'').hexdigest())
        self.assertTrue(row['evidence']['payload_content_omitted'])
        with self.assertRaisesRegex(ValueError, 'UTF-8 content'):
            discovery._read_native_payload(payload, 'src-one', source_digest, (1, 1), None,
                                           ['short_text_review'])

    def test_import_many_uses_one_schema_install_and_resumes_with_digest_checks(self):
        first = self._batch('rev A', 'first\u2028source page')
        second = self._batch('rev B', 'second source page')
        selection_path = self.root / 'discovery-selection.json'
        entries = []
        for i, batch in enumerate((first, second)):
            manifest = json.loads((batch / 'discovery-batch.json').read_text(encoding='utf-8'))
            key = f'entry-{i}'
            entries.append({'entry_sha256': key, 'entry': {'id': 'src-one'},
                            'edition_id': manifest['edition_id']})
        selection_path.write_text(json.dumps({'schema': 'engineering-skills-discovery-selection/1',
                                              'items': entries,
                                              'prepared': {'entry-0': {'selection_status': 'prepared',
                                                                       'batch': str(first)},
                                                           'entry-1': {'selection_status': 'prepared',
                                                                       'batch': str(second)}}}),
                                  encoding='utf-8')
        original = discovery._install_schema
        with patch.object(discovery, '_install_schema', wraps=original) as install:
            first_result = discovery.import_many(self.db_path, selection_path, limit=1)
            self.assertEqual(first_result['imported'], 1)
            second_result = discovery.import_many(self.db_path, selection_path, limit=1)
            self.assertEqual(second_result['imported'], 1)
            self.assertEqual(install.call_count, 2)  # one install for each bounded command
        with sqlite3.connect(self.db_path) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM discovery_source').fetchone()[0], 2)
            self.assertEqual(db.execute('SELECT count(*) FROM discovery_record').fetchone()[0], 4)
            self.assertEqual(db.execute('SELECT count(DISTINCT discovery_id) FROM discovery_record').fetchone()[0], 4)
            self.assertEqual(db.execute('SELECT count(*) FROM asserted_fact').fetchone()[0], 1)
        replay = discovery.import_many(self.db_path, selection_path, limit=100)
        self.assertEqual(replay['attempted'], 0)
        with sqlite3.connect(self.db_path) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM discovery_record').fetchone()[0], 4)
            self.assertEqual(db.execute('SELECT count(DISTINCT discovery_id) FROM discovery_record').fetchone()[0], 4)
            self.assertEqual(db.execute('SELECT count(*) FROM asserted_fact').fetchone()[0], 1)
        manifest_path = first / 'discovery-batch.json'
        row_path = first / 'discovery-records.jsonl'
        original_rows = row_path.read_text(encoding='utf-8')
        row_path.write_text(original_rows + '\n', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'JSONL digest'):
            discovery._validated_batch(first)

    def test_import_many_skips_a_bad_batch_and_retries_it_after_repair(self):
        batches = [self._batch('rev A', 'first source page'), self._batch('rev B', 'second source page')]
        selection_path = self.root / 'discovery-selection.json'
        items, prepared = [], {}
        for i, batch in enumerate(batches):
            manifest = json.loads((batch / 'discovery-batch.json').read_text(encoding='utf-8'))
            key = f'entry-{i}'
            items.append({'entry_sha256': key, 'entry': {'id': 'src-one'}, 'edition_id': manifest['edition_id']})
            prepared[key] = {'selection_status': 'prepared', 'batch': str(batch)}
        selection_path.write_text(json.dumps({'schema': 'engineering-skills-discovery-selection/1',
                                              'items': items, 'prepared': prepared}), encoding='utf-8')
        rows_path = batches[0] / 'discovery-records.jsonl'
        good_bytes = rows_path.read_bytes()
        rows_path.write_bytes(good_bytes + b'{}\n')
        first = discovery.import_many(self.db_path, selection_path, limit=2)
        self.assertEqual(first['attempted'], 2)
        self.assertEqual(first['failed'], 1)
        self.assertEqual(first['imported'], 1)
        rows_path.write_bytes(good_bytes)
        resumed = discovery.import_many(self.db_path, selection_path, limit=2)
        self.assertEqual(resumed['attempted'], 1)
        self.assertEqual(resumed['imported'], 1)
        with sqlite3.connect(self.db_path) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM discovery_record').fetchone()[0], 4)
            self.assertEqual(db.execute('SELECT count(DISTINCT discovery_id) FROM discovery_record').fetchone()[0], 4)
            self.assertEqual(db.execute('SELECT count(*) FROM asserted_fact').fetchone()[0], 1)


if __name__ == '__main__':
    import unittest
    unittest.main()
