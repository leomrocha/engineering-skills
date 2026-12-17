"""Disposable integration tests for independent source batches and serialized imports."""
import json
import hashlib
import os
import re
import sqlite3
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'kb'))

import acquire  # noqa: E402
import load_sources  # noqa: E402
import media_reference  # noqa: E402
import mcp_catalog  # noqa: E402
import ontology  # noqa: E402
import test_extract  # noqa: E402


class SourceBatchTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.sources = self.root / 'sources'
        self.sources.mkdir()
        self.register = self.root / 'sources.jsonl'
        self.source_bytes = {}
        entries = []
        for source_id, title in (('alpha', 'Alpha source'), ('beta', 'Beta source')):
            path = self.sources / f'{source_id}.txt'
            claim = 'yes' if source_id == 'alpha' else 'no'
            path.write_text(f'Fixture claim: state is {claim}.\n', encoding='utf-8')
            self.source_bytes[source_id] = path.read_bytes()
            entries.append(dict(id=source_id, path=f'sources/{source_id}.txt', title=title,
                                publisher='Test publisher', edition='edition-1', language='en'))
        acquire.write_source_list(self.register, entries)
        self.register_bytes = self.register.read_bytes()
        self.db = self.root / 'knowledge.sqlite3'
        db = ontology.open_db(self.db, 'init')
        db.close()

    def prepare(self, source_id):
        batch = self.root / 'batches' / source_id
        load_sources.prepare_batch(self.register, source_id, batch, 'revision-42')
        return batch

    def prepare_pdf(self, selected_pages=None, page_count=None, batch_name='pdf-fixture'):
        path = self.sources / 'window.pdf'
        page_count = page_count or (5 if selected_pages else 1)
        test_extract.make_pdf(path, [(612, 792, f'Fixture source statement page {page}.')
                                     for page in range(1, page_count + 1)])
        register = self.root / 'pdf-sources.jsonl'
        acquire.write_source_list(register, [dict(id='pdf-fixture', path='sources/window.pdf',
                                                   title='PDF window fixture', publisher='Fixture publisher',
                                                   edition='pdf-edition-1', language='en')])
        self.pdf_register = register
        batch = self.root / 'batches' / batch_name
        state = load_sources.prepare_batch(register, 'pdf-fixture', batch, 'revision-42', selected_pages)
        return batch, state

    def ready(self, batch):
        load_sources.inspect_batch(batch)
        load_sources.mark_batch_ready(batch)

    def add_fixture_claim(self, batch, source_id, value):
        path = batch / 'records.json'
        path.write_text(json.dumps({'facts': [dict(
            triple=['ex:FixtureState', 'ex:reportedValue', value], object_kind='literal', language='en',
            passage_id=f'psg:{source_id}:0001')]}), encoding='utf-8')

    def import_batch(self, batch):
        return load_sources.import_batch(batch, self.db, 'revision-42')

    def add_fixture_media(self, batch, passage_id, segment_type='figure', page_number=1):
        reference = dict(provider='url', record_id='fixture-image', revision='1',
                         canonical_uri='https://example.test/fixture-image', media_type='image',
                         mime_type='image/png', title='Fixture page image', observed_at='2026-12-17T00:00:00Z',
                         passage_id=passage_id,
                         segments=[dict(segment_type=segment_type, page_number=page_number, text='Table image region')])
        (batch / 'media.jsonl').write_text(json.dumps(reference) + '\n', encoding='utf-8')
        return reference

    def complete_pdf(self, batch, state):
        for window in state['pdf_windows']:
            items = [test_extract.text_item(f'Page {page} body.', page)
                     for page in range(window['start_page'], window['end_page'] + 1)]
            test_extract.write_output(window, items,
                                      {'page': window['end_page'], 'text': f'Page {window["end_page"]} body.'},
                                      sequence_end=True)
        return load_sources.advance_batch_pdf(batch)

    def test_independent_batches_import_once_and_retry_without_duplicate_rows(self):
        with ThreadPoolExecutor(max_workers=2) as workers:
            alpha, beta = workers.map(self.prepare, ('alpha', 'beta'))
        self.assertNotEqual(alpha, beta)
        self.add_fixture_claim(alpha, 'alpha', 'yes')
        self.add_fixture_claim(beta, 'beta', 'no')
        self.assertEqual(self.counts(), {'source_document': 0, 'document_edition': 0,
                                        'document_section': 0, 'src_source_passage': 0})
        self.ready(beta)
        original_write = load_sources._batch_write
        def fail_after_source_commit(path, data):
            if Path(path).name == 'batch.json' and data.get('phase') == 'source-loaded':
                raise OSError('simulated worker interruption after source commit')
            return original_write(path, data)
        with mock.patch.object(load_sources, '_batch_write', side_effect=fail_after_source_commit):
            with self.assertRaisesRegex(OSError, 'simulated worker interruption'):
                self.import_batch(beta)
        self.assertEqual(self.counts()['source_document'], 1)
        self.import_batch(beta)
        first_counts = self.counts()
        self.assert_catalog_reads_beta()
        self.import_batch(beta)
        self.assertEqual(self.counts(), first_counts)
        beta_manifest = beta / 'batch.json'
        manifest = json.loads(beta_manifest.read_text(encoding='utf-8'))
        manifest.update(status='importing', phase='source-loaded')
        beta_manifest.write_text(json.dumps(manifest), encoding='utf-8')
        self.import_batch(beta)
        self.assertEqual(self.counts(), first_counts)
        self.ready(alpha)
        self.import_batch(alpha)
        self.import_batch(beta)
        forward_snapshot = self.snapshot()
        reverse_db = self.root / 'reverse.sqlite3'
        reverse = ontology.open_db(reverse_db, 'init')
        reverse.close()
        self.db = reverse_db
        reverse_batches = self.root / 'reverse-batches'
        shutil.copytree(alpha, reverse_batches / 'alpha')
        shutil.copytree(beta, reverse_batches / 'beta')
        for source_id in ('alpha', 'beta'):
            manifest_path = reverse_batches / source_id / 'batch.json'
            manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
            manifest.update(status='ready', phase='prepared')
            manifest_path.write_text(json.dumps(manifest), encoding='utf-8')
        self.import_batch(reverse_batches / 'alpha')
        self.import_batch(reverse_batches / 'beta')
        self.assertEqual(self.snapshot(), forward_snapshot)
        documents = forward_snapshot['documents']
        self.assertEqual([(row[0], row[2]) for row in documents],
                         [('doc:alpha', 'Alpha source'), ('doc:beta', 'Beta source')])
        facts = forward_snapshot['facts']
        self.assertEqual([(row[0], row[1], row[2], row[3], row[4]) for row in facts],
                         [('ex:FixtureState', 'ex:reportedValue', 'no', 'en', 'psg:beta:0001'),
                          ('ex:FixtureState', 'ex:reportedValue', 'yes', 'en', 'psg:alpha:0001')])
        for source_id in ('alpha', 'beta'):
            source_entry = json.loads((self.root / 'batches' / source_id / 'source.jsonl').read_text())
            self.assertEqual(source_entry['language'], 'en')
        self.assertEqual(self.register.read_bytes(), self.register_bytes)
        for source_id in ('alpha', 'beta'):
            self.assertEqual((self.sources / f'{source_id}.txt').read_bytes(), self.source_bytes[source_id])

    def test_conflicting_source_identity_stops_retry(self):
        batch = self.prepare('alpha')
        self.ready(batch)
        self.import_batch(batch)
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE source_document SET title='Changed' WHERE document_id='doc:alpha'")
        with self.assertRaisesRegex(ValueError, 'conflicts with stored metadata'):
            self.import_batch(batch)

    def test_second_batch_with_same_id_and_changed_edition_metadata_stops(self):
        first = self.prepare('alpha')
        self.ready(first)
        self.import_batch(first)
        changed = self.sources / 'alpha-changed.txt'
        changed.write_text('Changed fixture source.\n', encoding='utf-8')
        alternate_register = self.root / 'alternate-sources.jsonl'
        acquire.write_source_list(alternate_register, [dict(id='alpha', path='sources/alpha-changed.txt',
                                                             title='Changed title', publisher='Test publisher',
                                                             edition='edition-2', language='en')])
        second = self.root / 'batches' / 'alpha-changed'
        load_sources.prepare_batch(alternate_register, 'alpha', second, 'revision-42')
        load_sources.mark_batch_ready(second)
        with self.assertRaisesRegex(ValueError, 'conflicts with stored metadata'):
            load_sources.import_batch(second, self.db, 'revision-42')

    def test_ready_artifacts_cannot_change_after_review(self):
        batch = self.prepare('alpha')
        self.ready(batch)
        records = batch / 'records.json'
        records.write_text(json.dumps({'facts': []}), encoding='utf-8')
        with self.assertRaises(ValueError):
            load_sources.inspect_batch(batch)
        self.assertEqual(self.counts(), {'source_document': 0, 'document_edition': 0,
                                        'document_section': 0, 'src_source_passage': 0})

    def test_media_type_fails_before_batch_readiness_and_accepts_figure_region(self):
        invalid = self.prepare('alpha')
        self.add_fixture_media(invalid, 'psg:alpha:0001', 'table')
        with self.assertRaisesRegex(ValueError, 'unsupported media segment type'):
            load_sources.mark_batch_ready(invalid)
        invalid_manifest = json.loads((invalid / 'batch.json').read_text(encoding='utf-8'))
        self.assertEqual((invalid_manifest['status'], invalid_manifest['phase']), ('prepared', 'prepared'))
        self.assertNotIn('artifact_sha256', invalid_manifest)
        self.assertEqual(self.counts(), {'source_document': 0, 'document_edition': 0,
                                        'document_section': 0, 'src_source_passage': 0})

        batch = self.root / 'batches' / 'alpha-valid-media'
        load_sources.prepare_batch(self.register, 'alpha', batch, 'revision-42')
        self.add_fixture_claim(batch, 'alpha', 'yes')
        self.add_fixture_media(batch, 'psg:alpha:0001', 'figure')
        self.assertEqual(load_sources.mark_batch_ready(batch)['status'], 'ready')
        self.assertEqual(self.counts()['source_document'], 0)
        self.assertEqual(load_sources.import_batch(batch, self.db, 'revision-42')['status'], 'complete')
        with sqlite3.connect(self.db) as db:
            row = db.execute('SELECT passage_id FROM media_reference WHERE record_id=?',
                             ('fixture-image',)).fetchone()
            segment = db.execute('SELECT segment_type,text FROM media_segment').fetchone()
        self.assertEqual(tuple(row), ('psg:alpha:0001',))
        self.assertEqual(tuple(segment), ('figure', 'Table image region'))

    def test_media_phase_retry_uses_the_same_reviewed_batch_after_interruption(self):
        batch = self.prepare('alpha')
        self.add_fixture_claim(batch, 'alpha', 'yes')
        self.add_fixture_media(batch, 'psg:alpha:0001')
        self.ready(batch)
        original = media_reference.add_reference
        with mock.patch.object(media_reference, 'add_reference', side_effect=OSError('simulated media writer stop')):
            with self.assertRaisesRegex(OSError, 'simulated media writer stop'):
                self.import_batch(batch)
        after_failure = json.loads((batch / 'batch.json').read_text(encoding='utf-8'))
        self.assertEqual((after_failure['status'], after_failure['phase']), ('importing', 'records-loaded'))
        before_retry = self.counts()
        self.assertEqual(before_retry['source_document'], 1)
        self.assertEqual(load_sources.import_batch(batch, self.db, 'revision-42')['status'], 'complete')
        self.assertEqual(self.counts(), before_retry)
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM media_reference').fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT count(*) FROM media_segment').fetchone()[0], 1)
        self.assertEqual(media_reference.add_reference, original)

    def test_import_hashes_all_ready_artifacts_before_first_source_commit(self):
        batch = self.prepare('alpha')
        self.add_fixture_media(batch, 'psg:alpha:0001')
        self.ready(batch)
        (batch / 'media.jsonl').write_text('', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'batch artifact media changed after coordinator review'):
            self.import_batch(batch)
        manifest = json.loads((batch / 'batch.json').read_text(encoding='utf-8'))
        self.assertEqual((manifest['status'], manifest['phase']), ('ready', 'prepared'))
        self.assertEqual(self.counts(), {'source_document': 0, 'document_edition': 0,
                                        'document_section': 0, 'src_source_passage': 0})

    def test_pdf_batch_cannot_become_ready_before_window_content_exists(self):
        batch, state = self.prepare_pdf()
        self.assertEqual((state['status'], state['phase'], state['span_count']), ('awaiting-pdf', 'pdf', 0))
        self.assertEqual(len(state['pdf_windows']), 1)
        window = state['pdf_windows'][0]
        self.assertTrue(window['window_file'].startswith(str(batch)))
        self.assertTrue(Path(window['window_file']).is_file())
        self.assertFalse(Path(window['output']).exists())
        with self.assertRaisesRegex(ValueError, 'extraction must finish'):
            load_sources.mark_batch_ready(batch)

    def test_pdf_batch_uses_existing_window_assembly_and_imports_passage_content(self):
        batch, state = self.prepare_pdf()
        window = state['pdf_windows'][0]
        item = test_extract.text_item('Fixture source statement.', 1)
        test_extract.write_output(window, [item], {'page': 1, 'text': 'Fixture source statement.'},
                                  sequence_end=True)
        advanced = subprocess.run([sys.executable, str(ROOT / 'kb' / 'build.py'), 'advance-batch-pdf',
                                   '--batch', str(batch)], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(advanced.returncode, 0, advanced.stderr)
        completed = json.loads(advanced.stdout)
        self.assertEqual((completed['status'], completed['phase']), ('prepared', 'prepared'))
        self.assertGreater(completed['span_count'], 0)
        self.assertEqual(completed['pdf_windows'], [])
        out = batch / 'out'
        extraction = json.loads((out / 'manifest.json').read_text(encoding='utf-8'))['files'][0]
        self.assertIsNotNone(extraction['docling'])
        document = json.loads((out / extraction['docling']).read_text(encoding='utf-8'))
        self.assertIn('Fixture source statement.', ' '.join(item.get('text', '') for item in document['texts']))
        span_file = next((out / 'spans').glob('*.spans.json'))
        span_data = json.loads(span_file.read_text(encoding='utf-8'))
        span = span_data['spans'][0]
        record = dict(triple=['ex:PDFFixture', 'ex:reportedText', 'Fixture source statement.'],
                      object_kind='literal', language='en', passage_id=span['passage_id'])
        (batch / 'records.json').write_text(json.dumps({'facts': [record]}), encoding='utf-8')
        load_sources.mark_batch_ready(batch)
        self.assertEqual(self.import_batch(batch)['status'], 'complete')
        db = ontology.open_db(self.db, 'read')
        try:
            fact = db.execute('SELECT object,passage_id FROM kb_fact WHERE subject=?',
                              ('ex:PDFFixture',)).fetchone()
            self.assertEqual(tuple(fact), ('Fixture source statement.', span['passage_id']))
            passage = db.execute('SELECT locator,span_sha256 FROM src_source_passage WHERE passage_id=?',
                                 (span['passage_id'],)).fetchone()
            self.assertEqual(tuple(passage), (span['locator'], span['span_sha256']))
        finally:
            db.close()

    def test_manual_page_passage_imports_with_selected_source_and_rejects_bad_retries(self):
        batch, state = self.prepare_pdf('33-36', page_count=36)
        prepared = self.complete_pdf(batch, state)
        self.assertEqual(prepared['status'], 'prepared')
        manual_id = 'psg:pdf-fixture:manual-page-36-figure'
        summary = 'Manually reviewed Table 1 figure region on physical page 36.'
        passage = dict(passage_id=manual_id, section_id='sec:pdf-fixture', ordinal=9_000_036,
                       locator='PDF physical page 36', summary=summary,
                       span_sha256=hashlib.sha256(summary.encode('utf-8')).hexdigest())
        records = {'passages': [passage], 'facts': [dict(
            triple=['ex:ManualFigure', 'ex:reportedValue', 'page 36'], object_kind='literal', language='en',
            passage_id=manual_id)]}
        (batch / 'records.json').write_text(json.dumps(records), encoding='utf-8')
        self.add_fixture_media(batch, manual_id, page_number=36)
        self.assertEqual(load_sources.mark_batch_ready(batch)['status'], 'ready')
        self.assertEqual(load_sources.import_batch(batch, self.db, 'revision-42')['status'], 'complete')
        with sqlite3.connect(self.db) as db:
            saved = db.execute('SELECT section_id,locator,summary,span_sha256 FROM src_source_passage '
                               'WHERE passage_id=?', (manual_id,)).fetchone()
            fact = db.execute('SELECT passage_id FROM kb_fact WHERE subject=?', ('ex:ManualFigure',)).fetchone()
            media = db.execute('SELECT passage_id FROM media_reference WHERE record_id=?',
                               ('fixture-image',)).fetchone()
        self.assertEqual(tuple(saved), ('sec:pdf-fixture', 'PDF physical page 36', summary,
                                        passage['span_sha256']))
        self.assertEqual(tuple(fact), (manual_id,))
        self.assertEqual(tuple(media), (manual_id,))

        retry, state = self.prepare_pdf('33-36', page_count=36, batch_name='pdf-fixture-conflict')
        self.complete_pdf(retry, state)
        conflicting = {**passage, 'locator': 'PDF physical page 32'}
        (retry / 'records.json').write_text(json.dumps({'passages': [conflicting]}), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'selected physical page'):
            load_sources.mark_batch_ready(retry)
        self.assertEqual(json.loads((retry / 'batch.json').read_text())['status'], 'prepared')
        conflicting['locator'] = 'PDF physical page 35'
        (retry / 'records.json').write_text(json.dumps({'passages': [conflicting]}), encoding='utf-8')
        # Page 35 is selected, so readiness accepts the reviewed shape; import compares its stable ID to storage.
        self.assertEqual(load_sources.mark_batch_ready(retry)['status'], 'ready')
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, 'conflicts with its stored identity'):
            load_sources.import_batch(retry, self.db, 'revision-42')
        self.assertEqual(self.snapshot(), before)

    def test_selected_physical_pdf_pages_widen_without_changing_existing_passage_ids(self):
        batch, state = self.prepare_pdf('3-4')
        self.assertEqual(state['pdf_coverage'], {'status': 'PARTIAL', 'total_pages': 5, 'selected': [[3, 4]], 'inspected': [],
                                                 'unreadable': [], 'deferred': [[1, 2], [5, 5]],
                                                 'pending': [[3, 4]]})
        [window] = state['pdf_windows']
        self.assertEqual((window['start_page'], window['end_page'], window['sequence_end_page']), (3, 4, 2))
        test_extract.write_output(window, [test_extract.text_item('Page 3 heading', 3, 'section_header'),
                                           test_extract.text_item('Page 3 body.', 3),
                                           test_extract.text_item('Page 4 heading', 4, 'section_header'),
                                           test_extract.text_item('Page 4 body.', 4)],
                                  {'page': 4, 'text': 'Page 4 body.'}, sequence_end=True)
        state = load_sources.advance_batch_pdf(batch)
        self.assertEqual((state['status'], state['pdf_coverage']['status'], state['pdf_coverage']['inspected'],
                          state['pdf_coverage']['deferred']),
                         ('prepared', 'PARTIAL', [[3, 4]], [[1, 2], [5, 5]]))
        resumed = load_sources.prepare_batch(self.pdf_register, 'pdf-fixture', batch, 'revision-42', '3-4')
        self.assertEqual(resumed['pdf_coverage'], state['pdf_coverage'])
        span_path = next((batch / 'out' / 'spans').glob('*.spans.json'))
        initial = json.loads(span_path.read_text(encoding='utf-8'))
        stable = {item['page']: (item['passage_id'], item['ordinal'], item['locator'], item['span_sha256'])
                  for item in initial['spans']}
        self.assertEqual(set(stable), {3, 4})
        self.assertTrue(all(locator == f'PDF physical page {page}'
                            for page, (_, _, locator, _) in stable.items()))

        with self.assertRaisesRegex(ValueError, 'strictly contain'):
            load_sources.extend_batch_pdf(batch, '1-3')
        extended = subprocess.run([sys.executable, str(ROOT / 'kb' / 'build.py'), 'extend-batch-pdf',
                                   '--batch', str(batch), '--pages', '1-5'], cwd=self.root,
                                  capture_output=True, text=True)
        self.assertEqual(extended.returncode, 0, extended.stderr)
        state = json.loads(extended.stdout)
        self.assertEqual((state['status'], state['pdf_coverage']['selected'],
                          state['pdf_coverage']['inspected']), ('awaiting-pdf', [[1, 5]], [[3, 4]]))
        self.assertEqual([(window['start_page'], window['end_page']) for window in state['pdf_windows']],
                         [(1, 2), (5, 5)])
        for window in state['pdf_windows']:
            start = window['start_page']
            texts = []
            for page in range(start, window['end_page'] + 1):
                texts.extend([test_extract.text_item(f'Page {page} heading', page, 'section_header'),
                              test_extract.text_item(f'Page {page} body.', page)])
            test_extract.write_output(window, texts,
                                      {'page': window['end_page'], 'text': f'Page {window["end_page"]} body.'},
                                      sequence_end=True)
        state = load_sources.advance_batch_pdf(batch)
        self.assertEqual((state['status'], state['pdf_coverage']['selected'], state['pdf_coverage']['inspected'],
                          state['pdf_coverage']['deferred']),
                         ('prepared', [[1, 5]], [[1, 5]], []))
        expanded = json.loads(span_path.read_text(encoding='utf-8'))
        after = {item['page']: (item['passage_id'], item['ordinal'], item['locator'], item['span_sha256'])
                 for item in expanded['spans']}
        for page in (3, 4):
            self.assertEqual(after[page], stable[page])
        self.assertEqual({item['page'] for item in expanded['spans']}, {1, 2, 3, 4, 5})

    def test_selected_pdf_batch_can_be_ready_with_explicit_partial_coverage(self):
        batch, state = self.prepare_pdf('3-4')
        window = state['pdf_windows'][0]
        test_extract.write_output(window, [test_extract.text_item('Page 3 heading', 3, 'section_header'),
                                           test_extract.text_item('Page 3 body.', 3),
                                           test_extract.text_item('Page 4 heading', 4, 'section_header'),
                                           test_extract.text_item('Page 4 body.', 4)],
                                  {'page': 4, 'text': 'Page 4 body.'}, sequence_end=True)
        prepared = load_sources.advance_batch_pdf(batch)
        self.assertEqual(prepared['pdf_coverage']['status'], 'PARTIAL')
        ready = load_sources.mark_batch_ready(batch)
        review = json.loads((batch / 'review.json').read_text(encoding='utf-8'))
        self.assertEqual(ready['status'], 'ready')
        self.assertEqual(review['pdf_coverage']['deferred'], [[1, 2], [5, 5]])

    def test_home_serialized_pdf_outputs_assemble_and_pass_readiness(self):
        with mock.patch.dict(os.environ, {'HOME': str(self.root)}), \
                mock.patch.object(test_extract.extract.paths, '_HOME_TEXT',
                                  re.compile(re.escape(str(self.root)) + r'(?=/|$)')):
            batch, state = self.prepare_pdf('3-4')
            window = state['pdf_windows'][0]
            test_extract.write_output(window, [test_extract.text_item('Page 3 heading', 3, 'section_header'),
                                               test_extract.text_item('Page 3 body.', 3),
                                               test_extract.text_item('Page 4 heading', 4, 'section_header'),
                                               test_extract.text_item('Page 4 body.', 4)],
                                      {'page': 4, 'text': 'Page 4 body.'}, sequence_end=True)
            environment = dict(os.environ, HOME=str(self.root))
            advanced = subprocess.run([sys.executable, str(ROOT / 'kb' / 'build.py'), 'advance-batch-pdf',
                                       '--batch', str(batch)], cwd=self.root, env=environment,
                                      capture_output=True, text=True)
            self.assertEqual(advanced.returncode, 0, advanced.stderr)
            prepared = json.loads(advanced.stdout)
            progress = json.loads((batch / 'out' / 'pdf' / 'pdf-fixture' / 'progress.json').read_text())
            stitch = json.loads((batch / 'out' / 'pdf' / 'pdf-fixture' / 'stitch.json').read_text())
            self.assertTrue(progress['sequences']['1']['accepted'][0]['output'].startswith('~/'))
            self.assertTrue(stitch['outputs'][0]['output'].startswith('~/'))
            self.assertEqual((prepared['status'], prepared['span_count']), ('prepared', 2))
            marked = subprocess.run([sys.executable, str(ROOT / 'kb' / 'build.py'), 'mark-batch-ready',
                                     '--batch', str(batch)], cwd=self.root, env=environment,
                                    capture_output=True, text=True)
            self.assertEqual(marked.returncode, 0, marked.stderr)
            ready = json.loads(marked.stdout)
            self.assertEqual(ready['status'], 'ready')
            review = json.loads((batch / 'review.json').read_text(encoding='utf-8'))
            self.assertEqual(review['pdf_coverage']['status'], 'PARTIAL')
            self.assertEqual(review['pdf_coverage']['inspected'], [[3, 4]])

    def test_pdf_page_selector_rejects_ranges_outside_source(self):
        with self.assertRaisesRegex(ValueError, 'inclusive physical page range'):
            load_sources.parse_pdf_pages('94')
        with self.assertRaisesRegex(ValueError, 'page range'):
            load_sources.parse_pdf_pages('4-3')
        with self.assertRaisesRegex(ValueError, 'outside 1-5'):
            extract = __import__('extract')
            extract.sequences({'pages': 5, 'outline': []}, 4, [(2, 6)])

    def test_normal_builder_cli_resolves_batch_paths_from_another_working_directory(self):
        batch = self.root / 'batches' / 'cli-alpha'
        command = [sys.executable, str(ROOT / 'kb' / 'build.py')]
        prepare = subprocess.run(command + ['prepare-batch', '--source-list', str(self.register), '--source-id',
                                             'alpha', '--out', str(batch), '--kb-revision', 'revision-42'],
                                 cwd=self.root, capture_output=True, text=True)
        self.assertEqual(prepare.returncode, 0, prepare.stderr)
        inspect = subprocess.run(command + ['inspect-batch', '--batch', str(batch)], cwd=self.root / 'sources',
                                 capture_output=True, text=True)
        self.assertEqual(inspect.returncode, 0, inspect.stderr)
        ready = subprocess.run(command + ['mark-batch-ready', '--batch', str(batch)], cwd=self.root / 'sources',
                               capture_output=True, text=True)
        self.assertEqual(ready.returncode, 0, ready.stderr)
        imported = subprocess.run(command + ['import-batch', '--batch', str(batch), '--db', str(self.db),
                                             '--kb-revision', 'revision-42'], cwd=self.root / 'sources',
                                  capture_output=True, text=True)
        self.assertEqual(imported.returncode, 0, imported.stderr)
        self.assertEqual(self.counts()['source_document'], 1)

    def counts(self):
        with sqlite3.connect(self.db) as db:
            return {table: db.execute(f'SELECT count(*) FROM {table}').fetchone()[0]
                    for table in ('source_document', 'document_edition', 'document_section', 'src_source_passage')}

    def snapshot(self):
        db = ontology.open_db(self.db, 'read')
        try:
            return {
                'documents': db.execute('SELECT document_id,issuer,title FROM source_document ORDER BY document_id').fetchall(),
                'editions': db.execute('SELECT edition_id,document_id,revision,publication_type,url '
                                       'FROM document_edition ORDER BY edition_id').fetchall(),
                'sections': db.execute('SELECT section_id,edition_id,locator FROM document_section ORDER BY section_id').fetchall(),
                'passages': db.execute('SELECT passage_id,section_id,ordinal,locator,span_sha256 '
                                       'FROM src_source_passage ORDER BY passage_id').fetchall(),
                'facts': db.execute('SELECT subject,predicate,object,language,passage_id FROM kb_fact '
                                    'ORDER BY subject,predicate,object,passage_id').fetchall(),
            }
        finally:
            db.close()

    def assert_catalog_reads_beta(self):
        db = ontology.open_db(self.db, 'read')
        db.row_factory = sqlite3.Row
        try:
            layers, tools = mcp_catalog.capabilities(db)
            self.assertEqual(layers, ['statements', 'ontology'])
            catalog = {'fixture': {'kb': 'fixture', 'edition': 'disposable-source-batch', 'tools': tools}}
            operation = mcp_catalog.catalog_dispatch(catalog, None, providers={})
            listed = operation({'fixture': db}, 'list_kbs', {})
            self.assertIn('fixture', [item['kb'] for item in listed])
            facts = operation({'fixture': db}, 'facts', {'kb': 'fixture', 'term': 'FixtureState', 'limit': 20})['result']
            self.assertEqual({(item['object'], item['passage_id']) for item in facts},
                             {('no', 'psg:beta:0001')})
            passages = operation({'fixture': db}, 'passages', {'kb': 'fixture', 'term': 'line 1',
                                                                'limit': 10})['result']
            self.assertEqual([item['passage_id'] for item in passages], ['psg:beta:0001'])
            source = operation({'fixture': db}, 'passage_source',
                               {'kb': 'fixture', 'id': 'psg:beta:0001'})['result']
            self.assertEqual((source['edition_id'], source['locator']), ('ed:beta', 'line 1'))
            with self.assertRaises(sqlite3.OperationalError):
                db.execute("UPDATE source_document SET title='Reader write' WHERE document_id='doc:beta'")
        finally:
            db.close()


if __name__ == '__main__':
    unittest.main()
