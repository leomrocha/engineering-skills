"""In-memory regression for disjoint page selections from one PDF source."""
import hashlib
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'kb'))
sys.path.insert(0, str(ROOT / 'tests' / 'ontology-engineering'))
sys.path.insert(0, str(ROOT / 'tests'))

import acquire  # noqa: E402
import extract  # noqa: E402
import load_sources  # noqa: E402
import ontology  # noqa: E402
import test_extract  # noqa: E402


class MemoryConnection(ontology.OntologyConnection):
    """Keep the shared test connection open when import_batch closes its handle."""

    def close(self):
        pass


class DisjointPDFBatchTest(unittest.TestCase):
    source_id = 'disjoint-pdf-fixture'
    independent_id = 'independent-pdf-fixture'
    revision = 'fixture-kb-revision'

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='es-disjoint-pdf-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.sources = self.root / 'sources'
        self.sources.mkdir()
        self.register = self.root / 'sources.jsonl'
        self.source_pdf = self.sources / 'disjoint.pdf'
        self.independent_pdf = self.sources / 'independent.pdf'
        test_extract.make_pdf(
            self.source_pdf,
            [(612, 792, f'Selected PDF fixture body page {page}.') for page in range(1, 17)],
            title='Disjoint selection fixture')
        test_extract.make_pdf(
            self.independent_pdf,
            [(612, 792, f'Independent PDF control page {page}.') for page in range(1, 5)],
            title='Independent control fixture')
        entries = []
        for source_id, path, title in (
                (self.source_id, 'sources/disjoint.pdf', 'Disjoint PDF fixture'),
                (self.independent_id, 'sources/independent.pdf', 'Independent PDF control')):
            entries.append(dict(id=source_id, path=path, title=title, publisher='Fixture publisher',
                                edition='fixture-edition-1', language='en'))
        acquire.write_source_list(self.register, entries)
        self.source_sha256 = hashlib.sha256(self.source_pdf.read_bytes()).hexdigest()
        self.independent_sha256 = hashlib.sha256(self.independent_pdf.read_bytes()).hexdigest()

        self.db_path = self.root / 'memory-only.sqlite3'
        self.assertFalse(self.db_path.exists())
        self.db = sqlite3.connect(':memory:', factory=MemoryConnection)
        self.addCleanup(sqlite3.Connection.close, self.db)
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.executescript((ROOT / 'kb' / 'schema.sql').read_text(encoding='utf-8'))
        ontology.create(self.db, sources={})
        self.db.write_mode = 'load'
        ontology.use_as_of(self.db, '2026-12-17')

    def prepare_selection(self, source_id, pages, label):
        batch = self.root / 'batches' / label
        state = load_sources.prepare_batch(self.register, source_id, batch, self.revision, pages)
        self.assertEqual(state['source_sha256'], self.source_sha256 if source_id == self.source_id
                         else self.independent_sha256)
        self.assertEqual(state['status'], 'awaiting-pdf')
        batch_manifest = json.loads((batch / 'batch.json').read_text(encoding='utf-8'))
        plan = extract.read_json(extract.pdf_folder(batch / batch_manifest['out'], source_id) / 'plan.json')
        sequence_ends = {part['sequence']: part['end_page'] for part in plan['sequences']}
        prepared = state
        for _ in range(100):
            if prepared['status'] == 'prepared':
                break
            windows = prepared['pdf_windows']
            self.assertTrue(windows, f'{label} needs a worker window before it can advance')
            for window in windows:
                items = [test_extract.text_item(
                    f'{label} body page {page}.', page, top=100 + ((page - window['start_page']) % 30) * 15)
                    for page in range(window['start_page'], window['end_page'] + 1)]
                test_extract.write_output(
                    window, items,
                    {'page': window['end_page'], 'text': f'{label} body page {window["end_page"]}.'},
                    sequence_end=(window['end_page'] == sequence_ends[window['sequence']]))
            prepared = load_sources.advance_batch_pdf(batch)
        self.assertEqual((prepared['status'], prepared['phase']), ('prepared', 'prepared'),
                         json.dumps(prepared, ensure_ascii=False))
        output = batch / json.loads((batch / 'batch.json').read_text(encoding='utf-8'))['out']
        text = next(item for item in load_sources.source_texts(output) if item['source'] == source_id)
        span_path = output / 'spans' / f"{text['text']}.spans.json"
        spans = json.loads(span_path.read_text(encoding='utf-8'))['spans']
        page_less = [span for span in spans if span.get('page') is None]
        self.assertTrue(page_less, f'{label} must exercise a page-less span')
        return batch, output, spans, page_less

    def snapshot_passages(self):
        return self.db.execute(
            'SELECT passage_id,section_id,statement_id,ordinal,locator,summary,span_sha256 '
            'FROM src_source_passage ORDER BY passage_id').fetchall()

    def import_in_memory(self, batch):
        self.db.write_mode = 'load'
        with mock.patch.object(load_sources.ontology, 'open_db', return_value=self.db):
            return load_sources.import_batch(batch, self.db_path, self.revision)

    def test_completed_source_accepts_disjoint_selections_and_preserves_prior_rows(self):
        first, first_output, first_spans, first_page_less = self.prepare_selection(
            self.source_id, '1-8', 'source-pages-1-8')
        self.assertEqual(load_sources.mark_batch_ready(first)['status'], 'ready')
        self.assertEqual(self.import_in_memory(first)['status'], 'complete')
        first_rows = self.snapshot_passages()
        first_source_rows = [row for row in first_rows if row[1] == f'sec:{self.source_id}']
        self.assertTrue(first_source_rows)
        first_ids = {row[0] for row in first_source_rows}
        first_digests = {row[0]: row[6] for row in first_source_rows}
        legacy_front_matter = next(span for span in first_page_less
                                   if span['passage_id'].endswith(':(front matter):0001'))
        self.assertEqual(legacy_front_matter['ordinal'], 0)
        self.assertIn(legacy_front_matter['passage_id'], first_ids)
        self.assertEqual(json.loads((first / 'batch.json').read_text())['status'], 'complete')

        second, second_output, second_spans, second_page_less = self.prepare_selection(
            self.source_id, '9-12', 'source-pages-9-12')
        self.assertEqual(load_sources.mark_batch_ready(second)['status'], 'ready')
        second_ids = {span['passage_id'] for span in second_spans}
        self.assertTrue(first_ids.isdisjoint(second_ids))
        self.assertTrue(all(span['passage_id'].startswith(
            f'psg:{self.source_id}:pdf-selection-0009-0012:') for span in second_page_less))
        self.assertTrue(all(span['passage_id'] not in first_ids for span in second_page_less))

        manifest = json.loads((second / 'batch.json').read_text(encoding='utf-8'))
        _, entries, source_digest = load_sources._batch_source(second, manifest)
        self.assertEqual(source_digest, self.source_sha256)
        load_sources.preflight_batch_source(self.db, second_output, entries)
        self.assertEqual(self.import_in_memory(second)['status'], 'complete')
        after_second = self.snapshot_passages()
        self.assertEqual({row[0]: row[6] for row in after_second if row[0] in first_ids}, first_digests)
        self.assertTrue(first_ids.issubset({row[0] for row in after_second}))
        second_source_rows = [row for row in after_second if row[1] == f'sec:{self.source_id}']
        self.assertEqual(len({row[3] for row in second_source_rows}), len(second_source_rows),
                         'disjoint page-less ranges must not reuse a source-section ordinal')

        third, _, third_spans, third_page_less = self.prepare_selection(
            self.source_id, '13-16', 'source-pages-13-16')
        self.assertEqual(load_sources.mark_batch_ready(third)['status'], 'ready')
        third_ids = {span['passage_id'] for span in third_spans}
        self.assertTrue(first_ids.isdisjoint(third_ids))
        self.assertTrue(second_ids.isdisjoint(third_ids))
        self.assertTrue(all(span['passage_id'].startswith(
            f'psg:{self.source_id}:pdf-selection-0013-0016:') for span in third_page_less))
        third_manifest = json.loads((third / 'batch.json').read_text(encoding='utf-8'))
        _, third_entries, third_digest = load_sources._batch_source(third, third_manifest)
        self.assertEqual(third_digest, self.source_sha256)
        load_sources.preflight_batch_source(self.db, third / third_manifest['out'], third_entries)
        self.assertEqual(self.import_in_memory(third)['status'], 'complete')
        after_third = self.snapshot_passages()
        self.assertEqual({row[0]: row[6] for row in after_third if row[0] in first_ids}, first_digests)
        self.assertEqual(len({row[3] for row in after_third if row[1] == f'sec:{self.source_id}'}),
                         len([row for row in after_third if row[1] == f'sec:{self.source_id}']))

        before_retry = after_third
        self.assertEqual(self.import_in_memory(second)['status'], 'complete')
        self.assertEqual(self.snapshot_passages(), before_retry)
        self.assertEqual(self.import_in_memory(third)['status'], 'complete')
        self.assertEqual(self.snapshot_passages(), before_retry)

        independent, independent_output, independent_spans, independent_page_less = self.prepare_selection(
            self.independent_id, '1-4', 'independent-control-pages-1-4')
        self.assertEqual(load_sources.mark_batch_ready(independent)['status'], 'ready')
        self.assertTrue(all(span['passage_id'].startswith(f'psg:{self.independent_id}:')
                            for span in independent_page_less))
        independent_manifest = json.loads((independent / 'batch.json').read_text(encoding='utf-8'))
        _, independent_entries, independent_digest = load_sources._batch_source(independent, independent_manifest)
        self.assertEqual(independent_digest, self.independent_sha256)
        load_sources.preflight_batch_source(self.db, independent_output, independent_entries)
        self.assertEqual(self.import_in_memory(independent)['status'], 'complete')
        final_rows = self.snapshot_passages()
        self.assertTrue({span['passage_id'] for span in independent_spans}.issubset(
            {row[0] for row in final_rows}))
        self.assertEqual({row[0]: row[6] for row in final_rows if row[0] in first_ids}, first_digests)

        self.assertEqual(hashlib.sha256(self.source_pdf.read_bytes()).hexdigest(), self.source_sha256)
        self.assertEqual(hashlib.sha256(self.independent_pdf.read_bytes()).hexdigest(), self.independent_sha256)
        self.assertFalse(self.db_path.exists(), 'the in-memory import must not create a database file')
        self.assertEqual(self.db.execute('PRAGMA database_list').fetchone()[2], '')
        self.assertEqual(self.db.execute('PRAGMA foreign_key_check').fetchall(), [])
        self.assertEqual(self.db.execute('SELECT count(*) FROM source_document').fetchone()[0], 2)


if __name__ == '__main__':
    unittest.main()
