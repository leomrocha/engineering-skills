"""PDF recovery retry tests through the source-batch CLI and disposable files."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'kb'))
sys.path.insert(0, str(ROOT / 'tests'))

import acquire  # noqa: E402
import extract  # noqa: E402
import load_sources  # noqa: E402
import test_extract  # noqa: E402


class PdfRecoveryRetryTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / 'sources').mkdir()
        self.source = self.root / 'sources' / 'recovery.pdf'
        pages = [(612, 792, f'Original page {page}.') for page in range(1, 7)]
        outline = [(f'Section {page}', page, []) for page in (1, 2, 4, 5, 6)]
        test_extract.make_pdf(self.source, pages, outline=outline)
        self.register = self.root / 'sources.jsonl'
        acquire.write_source_list(self.register, [dict(id='recovery-fixture', path='sources/recovery.pdf',
                                                        title='Recovery fixture', publisher='Fixture',
                                                        edition='edition-1', language='en')])
        self.command = [sys.executable, str(ROOT / 'kb' / 'build.py')]

    def cli(self, *args):
        result = subprocess.run(self.command + list(args), cwd=self.root, capture_output=True, text=True,
                                env=dict(os.environ, PYTHONPATH=str(ROOT / 'kb')))
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def prepare_accepted(self, name, failed_pages=(1, 5)):
        batch = self.root / 'batches' / name
        state = load_sources.prepare_batch(self.register, 'recovery-fixture', batch, 'revision-1')
        self.assertEqual([(w['start_page'], w['end_page']) for w in state['pdf_windows']],
                         [(1, 1), (2, 3), (4, 4), (5, 5), (6, 6)])
        for window in state['pdf_windows']:
            page = window['start_page']
            if page in failed_pages:
                test_extract.write_output(window, [], {'page': page, 'text': 'missing'}, sequence_end=True)
                self.assertTrue(extract.check_output(window))
                continue
            texts = [item for number in range(window['start_page'], window['end_page'] + 1) for item in
                     (test_extract.text_item(f'Original page {number}', number, 'section_header'),
                      test_extract.text_item(f'Original body {number}.', number))]
            test_extract.write_output(window, texts,
                                      {'page': window['end_page'], 'text': f'Original body {window["end_page"]}.'},
                                      sequence_end=True)
            self.assertEqual(extract.check_output(window), [])
        return batch

    def test_inspection_of_a_pending_retry_without_a_recorded_recovery_names_the_next_command(self):
        batch = self.root / 'batches' / 'stopped'
        load_sources.prepare_batch(self.register, 'recovery-fixture', batch, 'revision-1')
        load_sources.write_spans(batch / 'out')
        manifest = json.loads((batch / 'batch.json').read_text())
        manifest.update(phase='prepared', status='prepared',
                        pdf_recovery_retry=dict(status='pending', from_phase='prepared'))
        (batch / 'batch.json').write_text(json.dumps(manifest))
        state = load_sources.inspect_batch(batch)
        self.assertEqual((state['pdf_recovery_errors'], state['next_action']), ([], 'retry-batch-pdf-recovery'))

    def write_recovery(self, recovery, window_names):
        items, not_found = [], []
        for side, window_name in zip(recovery['outputs'], window_names):
            page = side['window_pages'][0]
            original_page = side['failed_page']
            item = test_extract.text_item(f'Recovered original page {original_page}.', page, 'section_header')
            item['orig'] = item['text']
            item['meta'] = {extract.WINDOW_META: window_name}
            items.append(item)
            not_found.append({'window_file': window_name, 'page': page,
                              'description': 'A separate diagram region needs manual review.'})
        payload = {'producer': 'fixture-agent', 'source_id': 'recovery-fixture', 'texts': items,
                   'tables': [], 'pictures': [], 'not_found': not_found}
        Path(recovery['output']).write_text(json.dumps(payload), encoding='utf-8')
        return [side['window_file'] for side in recovery['outputs']]

    def span_rows(self, batch):
        rows = {}
        for path in (batch / 'out' / 'spans').glob('*.spans.json'):
            data = json.loads(path.read_text(encoding='utf-8'))
            for span in data['spans']:
                rows.setdefault(span['page'], []).append((span['passage_id'], span['key'], span['span_sha256']))
        return rows

    def test_corrected_recovery_retries_legacy_prepared_batch_and_preserves_prior_state(self):
        control = self.prepare_accepted('control', failed_pages=())
        control_result = self.cli('advance-batch-pdf', '--batch', str(control))
        self.assertEqual((control_result['status'], control_result['phase']), ('prepared', 'prepared'))
        control_manifest = json.loads((control / 'out' / 'manifest.json').read_text(encoding='utf-8'))
        self.assertNotIn('pdf_page_selection', next(row for row in control_manifest['files']
                                                       if row['id'] == 'recovery-fixture'))
        control_rows = self.span_rows(control)
        self.assertTrue(control_rows)
        self.assertTrue(all(row[0].startswith('psg:recovery-fixture:')
                            for rows in control_rows.values() for row in rows))

        batch = self.prepare_accepted('reported-recovery')
        first = self.cli('advance-batch-pdf', '--batch', str(batch))
        self.assertIn('pdf_recovery', first)
        recovery = first['pdf_recovery']
        self.assertEqual([side['failed_page'] for side in recovery['outputs']], [1, 5])
        actual_windows = [side['window_file'] for side in recovery['outputs']]
        wrong_names = [str(Path(path).with_name(Path(path).stem + f'.{index}.pdf'))
                       for index, path in enumerate(actual_windows, 1)]
        self.write_recovery(recovery, wrong_names)

        rejected = self.cli('advance-batch-pdf', '--batch', str(batch))
        self.assertTrue(rejected['pdf_recovery_errors'])
        self.assertEqual((rejected['status'], rejected['phase']), ('prepared', 'prepared'))
        self.assertEqual(rejected['pdf_recovery_retry'], 'retry-batch-pdf-recovery')
        legacy_inspect = self.cli('inspect-batch', '--batch', str(batch))
        self.assertEqual(legacy_inspect['pdf_recovery_retry'], 'retry-batch-pdf-recovery')
        stale_gap_records = [item for item in json.loads((batch / 'review.json').read_text())['evidence_gaps']
                             if isinstance(item, dict) and item.get('source_id') == 'recovery-fixture' and
                             set(item) == {'source_id', 'pdf_gaps'}]

        records = batch / 'records.json'
        manual_records = {'facts': [], 'passages': [{'passage_id': 'psg:recovery-fixture:manual-1',
                          'section_id': 'sec:recovery-fixture', 'ordinal': 900, 'locator': 'PDF physical page 3',
                          'summary': 'Retain this manual review.'}]}
        records.write_text(json.dumps(manual_records), encoding='utf-8')
        media = batch / 'media.jsonl'
        media.write_text('', encoding='utf-8')
        review = json.loads((batch / 'review.json').read_text(encoding='utf-8'))
        review['conflicts'] = ['Keep this review note.']
        (batch / 'review.json').write_text(json.dumps(review), encoding='utf-8')
        records_digest = hashlib.sha256(records.read_bytes()).hexdigest()
        media_digest = hashlib.sha256(media.read_bytes()).hexdigest()
        progress = json.loads((batch / 'out' / 'pdf' / 'recovery-fixture' / 'progress.json').read_text())
        accepted_output = next(item['output'] for state in progress['sequences'].values()
                               for item in state['accepted'])
        accepted_path = Path(accepted_output).expanduser()
        accepted_digest = hashlib.sha256(accepted_path.read_bytes()).hexdigest()

        manifest_path = batch / 'batch.json'
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        previous_rows = self.span_rows(batch)
        previous_index_digest = manifest['span_index_sha256']

        still_invalid = self.cli('retry-batch-pdf-recovery', '--batch', str(batch))
        self.assertTrue(still_invalid['pdf_recovery_errors'])
        self.assertEqual((still_invalid['status'], still_invalid['phase']), ('prepared', 'prepared'))
        self.assertEqual(acquire.sha256_file(batch / 'out' / load_sources.MAP_INDEX), previous_index_digest)

        retry_path = Path(recovery['output']).expanduser()
        corrected = json.loads(retry_path.read_text(encoding='utf-8'))
        for item, actual_window in zip(corrected['texts'], actual_windows):
            item['meta'][extract.WINDOW_META] = actual_window
        for point, actual_window in zip(corrected['not_found'], actual_windows):
            point['window_file'] = actual_window
        retry_path.write_text(json.dumps(corrected), encoding='utf-8')
        check_recovery = extract.check_recovery

        def check_then_interrupt(*args):
            defects = check_recovery(*args)
            if not defects:
                raise RuntimeError('simulated interruption after successful recovery check')
            return defects

        with mock.patch.object(extract, 'check_recovery', side_effect=check_then_interrupt):
            with self.assertRaisesRegex(RuntimeError, 'simulated interruption'):
                load_sources.retry_batch_pdf_recovery(batch)
        pending = json.loads((batch / 'batch.json').read_text(encoding='utf-8'))
        self.assertEqual(pending['pdf_recovery_retry']['status'], 'pending')
        self.assertEqual((pending['status'], pending['phase']), ('prepared', 'prepared'))
        recovery_state = extract.recovery_state(batch / 'out', 'recovery-fixture')
        self.assertEqual(recovery_state['defects'], [])
        self.assertEqual(self.cli('inspect-batch', '--batch', str(batch))['pdf_recovery_retry'],
                         'retry-batch-pdf-recovery')
        completed = self.cli('retry-batch-pdf-recovery', '--batch', str(batch))
        self.assertEqual((completed['status'], completed['phase']), ('prepared', 'prepared'))
        self.assertGreater(completed['span_count'], 0)
        result_rows = self.span_rows(batch)
        prior_ids = {row[0] for rows in previous_rows.values() for row in rows}
        control_ids = {row[0] for rows in control_rows.values() for row in rows}
        result_ids = {row[0] for rows in result_rows.values() for row in rows}
        self.assertTrue(control_ids)
        self.assertTrue(prior_ids)
        self.assertTrue(control_ids <= result_ids)
        docling = json.loads((batch / 'out' / 'docling' / 'recovery-fixture.json').read_text(encoding='utf-8'))
        self.assertEqual({item.get('text') for item in docling['texts'] if item.get('label') == 'section_header'},
                         {'Original page 2', 'Original page 3', 'Original page 4', 'Original page 6',
                          'Recovered original page 1.', 'Recovered original page 5.'})
        for page in (None, 2, 3, 4, 6):
            previous_content_ids = {row[2]: row[0] for row in previous_rows.get(page, [])}
            retried_content_ids = {row[2]: row[0] for row in result_rows.get(page, [])}
            self.assertEqual(previous_content_ids, retried_content_ids)
        self.assertEqual(hashlib.sha256(records.read_bytes()).hexdigest(), records_digest)
        self.assertEqual(hashlib.sha256(media.read_bytes()).hexdigest(), media_digest)
        final_review = json.loads((batch / 'review.json').read_text(encoding='utf-8'))
        self.assertEqual(final_review['conflicts'], ['Keep this review note.'])
        extraction_entry = next(item for item in json.loads((batch / 'out' / 'manifest.json').read_text())['files']
                                if item['id'] == 'recovery-fixture')
        current_gap_record = {'source_id': 'recovery-fixture', 'pdf_gaps': extraction_entry.get('pdf_gaps')}
        self.assertIn(current_gap_record, final_review['evidence_gaps'])
        for old in stale_gap_records:
            if old != current_gap_record:
                self.assertNotIn(old, final_review['evidence_gaps'])
        self.assertEqual(hashlib.sha256(accepted_path.read_bytes()).hexdigest(), accepted_digest)
        ready = self.cli('mark-batch-ready', '--batch', str(batch))
        self.assertEqual(ready['status'], 'ready')
        self.assertEqual((batch / 'records.json').read_bytes(), records.read_bytes())
        self.assertEqual((batch / 'media.jsonl').read_bytes(), media.read_bytes())

    def test_retry_rejects_ready_and_complete_control_requires_no_recovery(self):
        control = self.prepare_accepted('independent-control', failed_pages=())
        complete = self.cli('advance-batch-pdf', '--batch', str(control))
        self.assertEqual((complete['status'], complete['phase']), ('prepared', 'prepared'))
        with self.assertRaisesRegex(ValueError, 'rejected recovery artifact'):
            load_sources.retry_batch_pdf_recovery(control)
        manifest_path = control / 'batch.json'
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        manifest['status'] = 'ready'
        manifest_path.write_text(json.dumps(manifest), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'not ready'):
            load_sources.retry_batch_pdf_recovery(control)


if __name__ == '__main__':
    unittest.main()
