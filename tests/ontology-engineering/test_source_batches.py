"""Disposable integration tests for independent source batches and serialized imports."""
import json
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

    def prepare_pdf(self):
        path = self.sources / 'window.pdf'
        test_extract.make_pdf(path, [(612, 792, 'Fixture source statement.')])
        register = self.root / 'pdf-sources.jsonl'
        acquire.write_source_list(register, [dict(id='pdf-fixture', path='sources/window.pdf',
                                                   title='PDF window fixture', publisher='Fixture publisher',
                                                   edition='pdf-edition-1', language='en')])
        batch = self.root / 'batches' / 'pdf-fixture'
        state = load_sources.prepare_batch(register, 'pdf-fixture', batch, 'revision-42')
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
