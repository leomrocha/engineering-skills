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
from contextlib import closing
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'kb'), str(ROOT / 'tests')]

import acquire  # noqa: E402
import load_sources  # noqa: E402
import media_reference  # noqa: E402
import mcp_catalog  # noqa: E402
import ontology  # noqa: E402
import test_extract  # noqa: E402


class SourceBatchTest(unittest.TestCase):
    def setUp(self):
        # These tests give the window files to an agent.
        route = mock.patch.dict(os.environ, {'ENG_SK_PDF_ROUTE': 'windows'})
        route.start()
        self.addCleanup(route.stop)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.sources = self.root / 'sources'
        self.sources.mkdir()
        self.register = self.root / 'sources.jsonl'
        self.source_bytes = {}
        entries = []
        for source_id, title in (('alpha', 'Alpha source'), ('beta', 'Beta source')):
            path = self.sources / f'{source_id}.txt'
            claim = 'yes' if source_id == 'alpha' else 'no'
            path.write_text(f'Fixture claim: state is {claim}.\n{claim}\n', encoding='utf-8')
            self.source_bytes[source_id] = path.read_bytes()
            entries.append(dict(id=source_id, path=f'sources/{source_id}.txt', title=title,
                                publisher='Test publisher', edition='edition-1', language='en'))
        acquire.write_source_list(self.register, entries)
        self.register_bytes = self.register.read_bytes()
        self.db = self.root / 'knowledge.sqlite3'
        db = ontology.open_db(self.db, 'init')
        db.close()

    def test_temporary_failure_and_legacy_empty_batch_can_retry(self):
        import extract
        scan = self.sources / 'scan.pdf'
        shutil.copyfile(ROOT / 'tests/fixtures/image_only.pdf',scan)
        acquire.write_source_list(self.register,[dict(id='scan',path='sources/scan.pdf')])
        for legacy in (False,True):
            batch = self.root / str(legacy)
            args = self.register,'scan',batch,'rev1'
            with mock.patch.object(extract,'pdf_record',side_effect=RuntimeError('transient failure')):
                with self.assertRaisesRegex(ValueError,'transient failure'):
                    load_sources.prepare_batch(*args)
            path = batch / 'batch.json'
            state = json.loads(path.read_text())
            self.assertEqual(state['status'],'preparing')
            if legacy:
                state.update(status='prepared',phase='prepared',prepared_source_sha256=state['source_sha256'])
                load_sources.write_spans(batch/'out')
                state['span_index_sha256'] = acquire.sha256_file(batch/'out'/load_sources.MAP_INDEX)
                path.write_text(json.dumps(state))
                (batch/'records.json').write_text('{"domains": []}')
                with self.assertRaises(ValueError):
                    load_sources.prepare_batch(*args)
                (batch/'records.json').write_text('{}')
            with mock.patch.object(extract,'pdf_record',wraps=extract.pdf_record) as reader:
                self.assertEqual(load_sources.prepare_batch(*args)['status'],'awaiting-pdf')
                self.assertEqual(reader.call_count,1)
            self.assertEqual(extract.read_manifest(batch/'out')['files'][0]['source_sha256'],acquire.sha256_file(scan))
            with self.assertRaisesRegex(ValueError,'identity'):
                load_sources.prepare_batch(*args[:3],'rev2')

    def test_mixed_cli_keeps_independent_sources(self):
        (self.sources/'broken.pdf').write_bytes(b'%PDF-1.6\ninvalid\n')
        (self.sources/'table.csv').write_text('A,B\n12,34\n')
        shutil.copyfile(ROOT/'tests/fixtures/image_only.pdf',self.sources/'image.pdf')
        acquire.write_source_list(self.register,[dict(id=Path(name).stem,path='sources/'+name)
                                                 for name in ('broken.pdf','table.csv','image.pdf')])
        subprocess.run([sys.executable,'-B',ROOT/'kb/extract.py','extract','--source-list',self.register,
                        '--out',self.root/'out','--extractions',self.root/'copies'],check=True,capture_output=True)
        result = json.loads((self.root/'out/manifest.json').read_text())
        self.assertEqual([item['id'] for item in result['files']],['table','image'])
        self.assertIn('broken',(self.root/'out/errors.jsonl').read_text())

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

    def test_wording_checks_each_language_and_preserves_decimal_and_label_case(self):
        pid = 'psg:alpha:0001'
        projected = [dict(passage_id=pid, summary='3.5 mm\nMW\nFull definition.', locator='line')]
        meaning = dict(authority='domain_passage', passage_id=pid)
        values = [{'@value': 'Full definition.', '@language': 'en'}, {'@value': 'Unsupported', '@language': 'fr'}]
        for field, row in (
                ('meanings', dict(meaning, definition='Unsupported')),
                ('meanings', dict(meaning, definitions=values)),
                ('meanings', dict(meaning, definition='Full definition.', definitions=values)),
                ('forms', dict(passage_id=pid, form_type='canonical', written_form='mW')),
                ('forms', dict(passage_id=pid, form_type='variant', written_form='invented label')),
                *(('facts', dict(passage_id=pid, object_kind='literal', language='en',
                                triple=['ex:A', 'ex:B', value])) for value in ('3.', '5 mm'))):
            with self.subTest(row=row):
                review = {}
                if field == 'forms':
                    review['wording_reviews'] = {load_sources._digest(field, row):
                                                 dict(quote='Full definition.', reason='Unrelated quotation')}
                with self.assertRaisesRegex(ValueError, 'source wording'):
                    load_sources._check_source_wording(None, 'alpha', {field: [row]}, review, {}, projected)
        for value in ('3.', '5 mm'):
            self.assertFalse(load_sources._whole_claim('3.5 mm', value))
            self.assertFalse(load_sources._claim_match('3.5 mm', value, whole=False))

    def test_cited_wording_before_source_import(self):
        batch = self.prepare('alpha')
        pid = 'psg:alpha:0001'
        form = dict(meaning_id='m:state', written_form='proposed state', language='en',
                    form_type='canonical', passage_id=pid)
        fact = dict(triple=['ex:Item', 'ex:claim', 'state is'], object_kind='literal',
                    datatype='rdf:langString', language='en', passage_id=pid)
        path = batch / 'records.json'
        for record, field in ((form, 'forms'), (fact, 'facts')):
            with self.subTest(field=field):
                path.write_text(json.dumps({field: [record]}))
                with self.assertRaisesRegex(ValueError, 'source wording.*alpha:0001'):
                    load_sources.mark_batch_ready(batch)
        fact['triple'][2] = 'state'
        decision = dict(quote='Fixture claim: state is yes.', reason='The predicate requests the attribute name.')
        review_path = batch / 'review.json'
        review = json.loads(review_path.read_text())
        review['wording_reviews'] = {load_sources._digest('facts', fact): decision}
        review_path.write_text(json.dumps(review))
        changed = dict(fact, triple=['ex:Item', 'ex:other', 'state'])
        path.write_text(json.dumps(dict(facts=[changed])))
        with self.assertRaisesRegex(ValueError, 'source wording'):
            load_sources.mark_batch_ready(batch)
        complete = dict(fact, triple=['ex:Item', 'ex:text', decision['quote']])
        path.write_text(json.dumps(dict(facts=[fact, complete])))
        self.assertEqual(load_sources.mark_batch_ready(batch)['status'], 'ready')
        self.assertEqual(self.import_batch(batch)['status'], 'complete')

    def test_exact_json_pointer_projection_preserves_distinct_paths_and_retries(self):
        source_id = 'pointer-fixture'
        payload = {'@graph': [{'label': '樽', 'description': ['同じ文', '同じ文', '別の文'],
                               'a/b~c': 'escaped key'}]}
        source_path = self.sources / 'pointer.json'
        source_path.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
        source_digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
        register = self.root / 'pointer-sources.jsonl'
        acquire.write_source_list(register, [dict(id=source_id, path='sources/pointer.json',
                                                  title='Pointer fixture', publisher='Fixture publisher',
                                                  edition='pointer-edition', language='ja', sha256=source_digest)])
        batch = self.root / 'batches' / source_id
        load_sources.prepare_batch(register, source_id, batch, 'revision-42')
        selected = [('/@graph/0/description/0', '同じ文'),
                    ('/@graph/0/description/1', '同じ文'),
                    ('/@graph/0/description/2', '別の文'),
                    ('/@graph/0/a~1b~0c', 'escaped key')]
        projection_rows = [{'pointer': pointer, 'value': value} for pointer, value in selected]
        projection_digest = hashlib.sha256(json.dumps(
            projection_rows, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()
        projection = {'source_sha256': source_digest, 'projection_sha256': projection_digest,
                      'rows': projection_rows}

        def pointer_passage(pointer):
            suffix = hashlib.sha256(pointer.encode('utf-8')).hexdigest()[:24]
            return f'psg:{source_id}:json-pointer-{suffix}'

        facts = [dict(triple=[f'ex:PointerFixture{index}', 'ex:sourceText', value], object_kind='literal',
                      language='ja', passage_id=pointer_passage(pointer))
                 for index, (pointer, value) in enumerate(selected)]
        records = {'source_projection': projection, 'facts': facts}
        (batch / 'records.json').write_text(json.dumps(records, ensure_ascii=False), encoding='utf-8')
        reviewed = load_sources.mark_batch_ready(batch)
        self.assertEqual(len(reviewed['annotation_warnings']), 0)
        stored_records = json.loads((batch / 'records.json').read_text(encoding='utf-8'))
        passages = stored_records['passages']
        self.assertEqual(len(passages), 4)
        self.assertEqual(len({row['passage_id'] for row in passages}), 4)
        self.assertEqual(len({row['locator'] for row in passages}), 4)
        self.assertEqual(passages[0]['locator'], 'JSON Pointer /@graph/0/description/0')
        self.assertEqual(passages[0]['summary'], passages[1]['summary'])
        self.assertNotEqual(passages[0]['passage_id'], passages[1]['passage_id'])

        result = load_sources.import_batch(batch, self.db, 'revision-42')
        self.assertEqual(result['status'], 'complete')
        first_snapshot = self.snapshot()
        load_sources.import_batch(batch, self.db, 'revision-42')
        self.assertEqual(self.snapshot(), first_snapshot)
        with closing(sqlite3.connect(self.db)) as db, db:
            saved = db.execute('SELECT passage_id,locator,summary FROM src_source_passage '
                               'WHERE section_id=? ORDER BY locator', ('sec:' + source_id,)).fetchall()
            facts_saved = db.execute('SELECT object,passage_id FROM kb_fact WHERE subject LIKE ? '
                                     'ORDER BY object,passage_id', ('ex:PointerFixture%',)).fetchall()
        self.assertEqual(len(saved), 4)
        self.assertEqual(len({row[1] for row in saved}), 4)
        self.assertEqual(len(facts_saved), 4)
        self.assertEqual(len({row[1] for row in facts_saved}), 4)

    def test_projection_rejects_source_or_projection_digest_change_before_write(self):
        source_id = 'pointer-digest-fixture'
        payload = {'items': [{'text': 'original'}]}
        source_path = self.sources / 'pointer-digest.json'
        source_path.write_text(json.dumps(payload), encoding='utf-8')
        source_digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
        register = self.root / 'pointer-digest-sources.jsonl'
        acquire.write_source_list(register, [dict(id=source_id, path='sources/pointer-digest.json',
                                                  title='Pointer digest fixture', publisher='Fixture publisher',
                                                  edition='pointer-edition', language='en', sha256=source_digest)])
        batch = self.root / 'batches' / source_id
        load_sources.prepare_batch(register, source_id, batch, 'revision-42')
        rows = [{'pointer': '/items/0/text', 'value': 'original'}]
        projection = {'source_sha256': source_digest, 'projection_sha256': '0' * 64, 'rows': rows}
        (batch / 'records.json').write_text(json.dumps({'source_projection': projection}), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'projection digest'):
            load_sources.mark_batch_ready(batch)
        self.assertEqual(self.counts()['source_document'], 0)
        self.assertEqual(json.loads((batch / 'batch.json').read_text())['status'], 'prepared')

        changed_id = 'pointer-original-change'
        changed_source = self.sources / 'pointer-original-change.json'
        changed_source.write_text(json.dumps({'items': [{'text': 'original'}]}), encoding='utf-8')
        changed_digest = hashlib.sha256(changed_source.read_bytes()).hexdigest()
        changed_register = self.root / 'pointer-original-change-sources.jsonl'
        acquire.write_source_list(changed_register, [dict(id=changed_id, path='sources/pointer-original-change.json',
                                                          title='Original digest fixture', publisher='Fixture',
                                                          edition='edition-1', language='en', sha256=changed_digest)])
        changed_batch = self.root / 'batches' / changed_id
        load_sources.prepare_batch(changed_register, changed_id, changed_batch, 'revision-42')
        changed_rows = [{'pointer': '/items/0/text', 'value': 'original'}]
        changed_projection = {'source_sha256': changed_digest,
                              'projection_sha256': hashlib.sha256(json.dumps(
                                  changed_rows, ensure_ascii=False, sort_keys=True,
                                  separators=(',', ':')).encode('utf-8')).hexdigest(),
                              'rows': changed_rows}
        (changed_batch / 'records.json').write_text(
            json.dumps({'source_projection': changed_projection}), encoding='utf-8')
        load_sources.mark_batch_ready(changed_batch)
        changed_source.write_text(json.dumps({'items': [{'text': 'changed'}]}), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'source bytes differ'):
            load_sources.import_batch(changed_batch, self.db, 'revision-42')
        self.assertEqual(self.counts()['source_document'], 0)

    def test_annotation_schema_warnings_preserve_incomplete_and_private_fact_data(self):
        batch = self.prepare('alpha')
        fact = dict(triple=['ex:AnnotationFixture', 'ex:reportedValue', 'Fixture claim: state is yes.'],
                    object_kind='literal', language='en', passage_id='psg:alpha:0001',
                    annotations={'unit': 4, 'producer_private': {'retained': True}})
        private_fact = dict(triple=['ex:PrivateAnnotationFixture', 'ex:reportedValue', 'yes'],
                            object_kind='literal', language='en', passage_id='psg:alpha:0001',
                            annotations={'producer_private': {'retained': True}})
        (batch / 'records.json').write_text(json.dumps({'facts': [fact, private_fact]}), encoding='utf-8')
        self.assertEqual(load_sources.inspect_batch(batch)['annotation_warnings'],
                         [{'fact_index': 0, 'invalid_fields': ['unit']}])
        readiness = load_sources.mark_batch_ready(batch)
        self.assertEqual(readiness['annotation_warnings'], [{'fact_index': 0, 'invalid_fields': ['unit']}])
        retained = json.loads((batch / 'records.json').read_text(encoding='utf-8'))['facts']
        self.assertEqual(retained[0]['annotations'], fact['annotations'])
        self.assertEqual(retained[1]['annotations'], private_fact['annotations'])
        self.assertEqual(load_sources.import_batch(batch, self.db, 'revision-42')['status'], 'complete')
        with closing(sqlite3.connect(self.db)) as db, db:
            stored = db.execute('SELECT object,annotations FROM kb_fact WHERE subject=?',
                                ('ex:AnnotationFixture',)).fetchone()
            private_stored = db.execute('SELECT annotations FROM kb_fact WHERE subject=?',
                                        ('ex:PrivateAnnotationFixture',)).fetchone()
        self.assertEqual(stored[0], 'Fixture claim: state is yes.')
        self.assertEqual(json.loads(stored[1]), fact['annotations'])
        self.assertEqual(json.loads(private_stored[0]), private_fact['annotations'])

    def import_batch(self, batch):
        return load_sources.import_batch(batch, self.db, 'revision-42')

    def run_batch_cli(self, *arguments):
        return subprocess.run([sys.executable, str(ROOT / 'kb' / 'build.py'), *map(str, arguments)],
                              capture_output=True, text=True, check=False)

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
            items = [item for page in range(window['start_page'], window['end_page'] + 1)
                     for item in (test_extract.text_item(f'Page {page} heading', page, 'section_header'),
                                  test_extract.text_item(f'Page {page} body.', page))]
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
        reverse_db = self.root / 'reverse/knowledge.sqlite3'
        reverse_db.parent.mkdir()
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
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE source_document SET title='Changed' WHERE document_id='doc:alpha'")
        with self.assertRaisesRegex(ValueError, 'conflicts with stored metadata'):
            self.import_batch(batch)

    def test_a_batch_that_states_no_title_keeps_the_stored_title(self):
        first = self.prepare('alpha')
        self.ready(first)
        self.import_batch(first)
        register = self.root / 'no-title.jsonl'
        entry = next(e for e in acquire.read_source_list(self.register) if e['id'] == 'alpha')
        acquire.write_source_list(register, [{k: v for k, v in entry.items() if k != 'title'}])
        second = self.root / 'batches' / 'alpha-no-title'
        load_sources.prepare_batch(register, 'alpha', second, 'revision-42')
        self.ready(second)
        done = load_sources.import_batch(second, self.db, 'revision-42')
        with closing(sqlite3.connect(self.db)) as db, db:
            [(title,)] = db.execute("SELECT title FROM source_document WHERE document_id='doc:alpha'")
        self.assertNotIn(title, ('unknown', 'alpha'))
        self.assertEqual((done['status'], done['not_stated'], done['kept']),
                         ('complete', dict(title=['alpha']), dict(title={'alpha': title})))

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

    def load_list(self, register):
        """Step load of the source list register into the database. Returns the result."""
        out = register.with_suffix('.out')
        import extract
        extract.main(register, out)
        return load_sources.run(out, register, self.db, ['spans', 'load'])

    def test_a_batch_of_another_file_with_new_passages_stops_and_names_both_digests(self):
        first = self.prepare('alpha')
        self.ready(first)
        self.import_batch(first)
        before, old = self.snapshot(), acquire.sha256_file(self.sources / 'alpha.txt')
        path = self.sources / 'alpha.html'
        path.write_text('<html><body><h1>One</h1><p>x</p><h1>Two</h1><p>rated 16 bar</p></body></html>')
        entry = dict(acquire.read_source_list(self.register)[0], path='sources/alpha.html')
        register = self.root / 'other.jsonl'
        acquire.write_source_list(register, [entry])
        second = self.root / 'batches' / 'second'
        load_sources.prepare_batch(register, 'alpha', second, 'revision-42')
        load_sources.mark_batch_ready(second)
        spans = load_sources._batch_span_rows(second / 'out', 'alpha')
        with closing(sqlite3.connect(self.db)) as db, db:
            # The first passage of the new file has the text of the stored passage. The second one is new.
            db.execute('UPDATE src_source_passage SET span_sha256=?,locator=?,ordinal=?',
                       [spans['psg:alpha:0001'][k] for k in ('span_sha256', 'locator', 'ordinal')])
        with self.assertRaisesRegex(ValueError, f'file SHA-256 {old}. .*file SHA-256 {acquire.sha256_file(path)}'):
            self.import_batch(second)
        self.assertEqual(self.snapshot()['editions'], before['editions'])
        with closing(sqlite3.connect(self.db)) as db, db:
            self.assertEqual(db.execute('SELECT count(*) FROM src_source_passage').fetchone(), (1,))

    def test_a_batch_after_a_load_of_its_source_list_keeps_the_stored_evidence(self):
        entries = acquire.read_source_list(self.register)
        for entry in entries:
            del entry['language']
        acquire.write_source_list(self.register, entries)
        self.load_list(self.register)
        batch = self.prepare('alpha')
        self.add_fixture_claim(batch, 'alpha', 'yes')
        (batch / 'review.json').write_text(json.dumps(dict(language_tags=dict(alpha='fr'), evidence_gaps=[],
                                                           conflicts=[])))
        self.ready(batch)
        done = self.import_batch(batch)
        self.assertEqual(done['status'], 'complete')
        self.assertEqual(done['evidence_differs'], dict(language=dict(stored='und', batch='fr')))
        self.assertEqual(self.import_batch(batch)['status'], 'complete')

    def test_inspection_names_the_open_points_of_a_text_and_of_a_table(self):
        (self.sources / 'alpha.txt').write_bytes(b'Bore 20 \xb5m\n')
        (self.sources / 'beta.csv').write_text('code,desc,n\nB,"3/4 in,2\nC,y,3\n')
        entries = acquire.read_source_list(self.register)
        entries[1]['path'] = 'sources/beta.csv'
        acquire.write_source_list(self.register, entries)
        for source_id, text in (('alpha', 'bytes that are no UTF-8'), ('beta', 'a quotation mark opens a cell')):
            with self.subTest(source_id=source_id):
                result = load_sources.inspect_batch(self.prepare(source_id))
                self.assertEqual(result['extraction_status'], 'partial')
                [error] = [e for e in result['extraction_errors'] if e['step'] == 'extract']
                self.assertIn(text, error['reason'])

    def test_a_source_without_a_title_imports_and_the_reply_names_it(self):
        entries = acquire.read_source_list(self.register)
        for entry in entries:
            del entry['title']
        acquire.write_source_list(self.register, entries)
        batch = self.prepare('alpha')
        self.ready(batch)
        self.assertEqual(self.import_batch(batch)['not_stated'], dict(title=['alpha']))
        with closing(sqlite3.connect(self.db)) as db, db:
            self.assertEqual(db.execute('SELECT title FROM source_document').fetchall(), [('unknown',)])
            # A database of an earlier version holds the source ID as the title.
            db.execute("UPDATE source_document SET title='alpha'")
        again = self.root / 'batches' / 'again'
        load_sources.prepare_batch(self.register, 'alpha', again, 'revision-42')
        self.ready(again)
        self.assertEqual(self.import_batch(again)['status'], 'complete')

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
        with closing(sqlite3.connect(self.db)) as db, db:
            row = db.execute('SELECT passage_id FROM media_reference WHERE record_id=?',
                             ('fixture-image',)).fetchone()
            segment = db.execute('SELECT segment_type,text FROM media_segment').fetchone()
        self.assertEqual(tuple(row), ('psg:alpha:0001',))
        self.assertEqual(tuple(segment), ('figure', 'Table image region'))

    def test_readiness_rejects_unsupported_explicit_relation_kinds(self):
        for value in ('entity', 'literal', None):
            batch = self.root / 'batches' / f'relation-{value or "default"}'
            load_sources.prepare_batch(self.register, 'alpha', batch, 'revision-42')
            fact = dict(triple=['ex:RelationFixture', 'ex:value', 'yes'],
                        language='en', passage_id='psg:alpha:0001')
            if value is not None:
                fact['object_kind'] = value
            (batch / 'records.json').write_text(json.dumps({'facts': [fact]}), encoding='utf-8')
            self.assertEqual(load_sources.mark_batch_ready(batch)['status'], 'ready')

        invalid = self.root / 'batches' / 'relation-invalid-iri'
        load_sources.prepare_batch(self.register, 'beta', invalid, 'revision-42')
        fact = dict(triple=['ex:UnsupportedRelation', 'ex:value', 'source value'], object_kind='iri',
                    language='en', passage_id='psg:beta:0001')
        (invalid / 'records.json').write_text(json.dumps({'facts': [fact]}), encoding='utf-8')
        rejected = self.run_batch_cli('mark-batch-ready', '--batch', invalid)
        self.assertEqual(rejected.returncode, 2, rejected.stdout + rejected.stderr)
        self.assertIn("records.facts[0] ex:UnsupportedRelation ex:value source value: object_kind must be 'entity' or "
                      "'literal'", rejected.stderr)
        manifest = json.loads((invalid / 'batch.json').read_text(encoding='utf-8'))
        self.assertEqual((manifest['status'], manifest['phase']), ('prepared', 'prepared'))
        self.assertNotIn('artifact_sha256', manifest)

        legacy_ready = self.root / 'batches' / 'relation-legacy-ready-iri'
        load_sources.prepare_batch(self.register, 'beta', legacy_ready, 'revision-42')
        self.ready(legacy_ready)
        (legacy_ready / 'records.json').write_text(json.dumps({'facts': [fact]}), encoding='utf-8')
        legacy_manifest = json.loads((legacy_ready / 'batch.json').read_text(encoding='utf-8'))
        legacy_manifest['artifact_sha256']['records'] = hashlib.sha256(
            (legacy_ready / 'records.json').read_bytes()).hexdigest()
        (legacy_ready / 'batch.json').write_text(json.dumps(legacy_manifest), encoding='utf-8')
        rejected_import = self.run_batch_cli('import-batch', '--batch', legacy_ready, '--db', self.db,
                                             '--kb-revision', 'revision-42')
        # The import loads the source and names the one record that it left out.
        self.assertEqual(rejected_import.returncode, 0, rejected_import.stdout + rejected_import.stderr)
        done = json.loads(rejected_import.stdout)
        self.assertEqual((done['status'], done['next_action']), ('complete_with_refusals', 'mark-batch-ready'))
        self.assertIn("object_kind must be 'entity' or 'literal'", done['records_error'])
        self.assertEqual(self.counts()['source_document'], 1)
        with closing(sqlite3.connect(self.db)) as db, db:
            self.assertEqual(db.execute("SELECT count(*) FROM kb_fact WHERE origin='asserted'").fetchone(), (0,))

    def test_media_canonical_passage_dependencies_allow_extension_and_block_missing_ids(self):
        original = self.prepare('alpha')
        self.ready(original)
        self.import_batch(original)

        declared = self.root / 'batches' / 'alpha-declared-media-target'
        load_sources.prepare_batch(self.register, 'alpha', declared, 'revision-42')
        declared_id = 'psg:alpha:manual-new-passage'
        passage = dict(passage_id=declared_id, section_id='sec:alpha', ordinal=900000,
                       locator='fixture declared passage', summary='New source-backed page region.')
        (declared / 'records.json').write_text(json.dumps({'passages': [passage]}), encoding='utf-8')
        self.add_fixture_media(declared, declared_id)
        declared_media = json.loads((declared / 'media.jsonl').read_text(encoding='utf-8'))
        declared_media['record_id'] = 'fixture-image-declared'
        (declared / 'media.jsonl').write_text(json.dumps(declared_media) + '\n', encoding='utf-8')
        declared_ready = self.run_batch_cli('mark-batch-ready', '--batch', declared)
        self.assertEqual(declared_ready.returncode, 0, declared_ready.stdout + declared_ready.stderr)
        self.assertEqual(json.loads(declared_ready.stdout)['catalog_preflight'], {
            'status': 'not_required', 'passage_ids': [], 'source_statement_ids': []})
        declared_import = self.run_batch_cli('import-batch', '--batch', declared, '--db', self.db,
                                             '--kb-revision', 'revision-42')
        self.assertEqual(declared_import.returncode, 0, declared_import.stdout + declared_import.stderr)
        with closing(sqlite3.connect(self.db)) as db, db:
            declared_link = db.execute('SELECT passage_id FROM media_reference WHERE record_id=?',
                                       ('fixture-image-declared',)).fetchone()
        self.assertEqual(declared_link[0], declared_id)

        canonical_only = 'psg:alpha:canonical-extension-page'
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute('INSERT INTO src_source_passage(passage_id,section_id,ordinal,locator,summary) '
                       'VALUES(?,?,?,?,?)', (canonical_only, 'sec:alpha', 900001,
                                            'fixture canonical extension page', 'Previously imported page.'))

        extension = self.root / 'batches' / 'alpha-extension'
        load_sources.prepare_batch(self.register, 'alpha', extension, 'revision-42')
        self.add_fixture_media(extension, canonical_only)
        ready_cli = self.run_batch_cli('mark-batch-ready', '--batch', extension)
        self.assertEqual(ready_cli.returncode, 0, ready_cli.stdout + ready_cli.stderr)
        ready = json.loads(ready_cli.stdout)
        self.assertEqual(ready['catalog_preflight'], {
            'status': 'required_before_import', 'passage_ids': [canonical_only], 'source_statement_ids': []})
        imported = self.run_batch_cli('import-batch', '--batch', extension, '--db', self.db,
                                      '--kb-revision', 'revision-42')
        self.assertEqual(imported.returncode, 0, imported.stdout + imported.stderr)
        self.assertEqual(json.loads(imported.stdout)['status'], 'complete')
        self.assertEqual(load_sources.inspect_batch(extension)['catalog_preflight'], {
            'status': 'verified', 'passage_ids': [canonical_only], 'source_statement_ids': []})
        with closing(sqlite3.connect(self.db)) as db, db:
            linked = db.execute('SELECT passage_id FROM media_reference WHERE record_id=?',
                                ('fixture-image',)).fetchone()
        self.assertEqual(linked[0], canonical_only)

        missing = self.root / 'batches' / 'alpha-missing-media-target'
        load_sources.prepare_batch(self.register, 'alpha', missing, 'revision-42')
        missing_id = 'psg:alpha:not-in-batch-or-catalog'
        self.add_fixture_media(missing, missing_id)
        missing_media = json.loads((missing / 'media.jsonl').read_text(encoding='utf-8'))
        missing_media['record_id'] = 'fixture-image-missing'
        (missing / 'media.jsonl').write_text(json.dumps(missing_media) + '\n', encoding='utf-8')
        missing_ready = load_sources.mark_batch_ready(missing)
        self.assertEqual(missing_ready['catalog_preflight'], {
            'status': 'required_before_import', 'passage_ids': [missing_id], 'source_statement_ids': []})
        before = self.counts()
        rejected = self.run_batch_cli('import-batch', '--batch', missing, '--db', self.db,
                                      '--kb-revision', 'revision-42')
        self.assertEqual(rejected.returncode, 2, rejected.stdout + rejected.stderr)
        self.assertIn('media passage_id must identify a stored or prepared source passage', rejected.stderr)
        self.assertEqual(self.counts(), before)
        self.assertEqual(load_sources.inspect_batch(missing)['catalog_preflight']['status'],
                         'required_before_import')
        with closing(sqlite3.connect(self.db)) as db, db:
            self.assertIsNone(db.execute('SELECT 1 FROM media_reference WHERE record_id=?',
                                         ('fixture-image-missing',)).fetchone())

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
        with closing(sqlite3.connect(self.db)) as db, db:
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

    def test_same_page_pdf_continuation_keeps_each_accepted_output_immutable(self):
        batch, state = self.prepare_pdf('1-2')
        first = state['pdf_windows'][0]
        test_extract.write_output(first, [test_extract.text_item('Fixture title', 1, 'title'),
                                          test_extract.text_item('First abstract sentence.', 1)],
                                  {'page': 1, 'text': 'First abstract sentence.'})
        next_state = load_sources.advance_batch_pdf(batch)
        self.assertEqual(len(next_state['pdf_windows']), 1)
        continuation = next_state['pdf_windows'][0]
        self.assertIsNotNone(continuation['start'])
        self.assertNotEqual(Path(first['output']).resolve(), Path(continuation['output']).resolve())
        self.assertTrue(Path(first['output']).is_file())
        first_bytes = Path(first['output']).read_bytes()
        test_extract.write_output(continuation,
                                  [test_extract.text_item('Continuation sentence.', 1),
                                   test_extract.text_item('Page two body.', 2)],
                                  {'page': 2, 'text': 'Page two body.'}, sequence_end=True)
        prepared = load_sources.advance_batch_pdf(batch)
        self.assertEqual(prepared['status'], 'prepared', json.dumps(prepared, ensure_ascii=False))
        self.assertGreater(prepared['span_count'], 0)
        self.assertEqual(Path(first['output']).read_bytes(), first_bytes)
        manifest = json.loads((batch / 'out' / 'manifest.json').read_text(encoding='utf-8'))
        docling = json.loads((batch / 'out' / manifest['files'][0]['docling']).read_text(encoding='utf-8'))
        text = ' '.join(item.get('text', '') for item in docling['texts'])
        self.assertIn('Fixture title', text)
        self.assertIn('First abstract sentence.', text)
        self.assertIn('Continuation sentence.', text)

    def test_manual_page_passage_imports_with_selected_source_and_rejects_bad_retries(self):
        batch, state = self.prepare_pdf('33-36', page_count=36)
        prepared = self.complete_pdf(batch, state)
        self.assertEqual(prepared['status'], 'prepared')
        manual_id = 'psg:pdf-fixture:manual-page-36-figure'
        summary = 'Printed p. 22, Figure 7, lower-right mortise detail.'
        passage = dict(passage_id=manual_id, section_id='sec:pdf-fixture', ordinal=9_000_036,
                       locator='PDF physical page 36', summary=summary,
                       span_sha256=hashlib.sha256(summary.encode('utf-8')).hexdigest())
        suffixed = {**passage, 'locator': 'PDF physical page 36, Figure 7, lower-right mortise detail'}
        (batch / 'records.json').write_text(json.dumps({'passages': [suffixed]}), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'selected physical page'):
            load_sources.mark_batch_ready(batch)
        self.assertEqual(json.loads((batch / 'batch.json').read_text())['status'], 'prepared')
        records = {'passages': [passage], 'facts': [dict(
            triple=['ex:ManualFigure', 'ex:describes', 'Figure 7 lower-right mortise detail'],
            object_kind='literal', language='en', datatype='rdf:langString',
            passage_id=manual_id)]}
        key = load_sources._digest('facts', records['facts'][0])
        review_path = batch / 'review.json'
        review = json.loads(review_path.read_text())
        (batch / 'records.json').write_text(json.dumps(records), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'source wording needs review'):
            load_sources.mark_batch_ready(batch)
        review['wording_reviews'] = {key: dict(quote=summary, reason='The reviewer checked the figure on page 36.')}
        review_path.write_text(json.dumps(review))
        media = self.add_fixture_media(batch, manual_id, page_number=36)
        media['segments'][0].update(
            source_locator='Printed p. 22, Figure 7, lower-right mortise detail',
            region={'x': 220, 'y': 310, 'width': 160, 'height': 90, 'frame_width': 612, 'frame_height': 792})
        (batch / 'media.jsonl').write_text(json.dumps(media) + '\n', encoding='utf-8')
        self.assertEqual(load_sources.mark_batch_ready(batch)['status'], 'ready')
        self.assertEqual(load_sources.import_batch(batch, self.db, 'revision-42')['status'], 'complete')
        with closing(sqlite3.connect(self.db)) as db, db:
            saved = db.execute('SELECT section_id,locator,summary,span_sha256 FROM src_source_passage '
                               'WHERE passage_id=?', (manual_id,)).fetchone()
            fact = db.execute('SELECT passage_id FROM kb_fact WHERE subject=?', ('ex:ManualFigure',)).fetchone()
            media = db.execute('SELECT m.passage_id,s.source_locator,s.page_number,s.region_json '
                               'FROM media_reference m JOIN media_segment s USING(media_reference_id) '
                               'WHERE m.record_id=?', ('fixture-image',)).fetchone()
        self.assertEqual(tuple(saved), ('sec:pdf-fixture', 'PDF physical page 36', summary,
                                        passage['span_sha256']))
        self.assertEqual(tuple(fact), (manual_id,))
        self.assertEqual(tuple(media[:3]),
                         (manual_id, 'Printed p. 22, Figure 7, lower-right mortise detail', 36))
        self.assertEqual(json.loads(media[3]),
                         {'x': 220, 'y': 310, 'width': 160, 'height': 90, 'frame_width': 612, 'frame_height': 792})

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

    def test_independent_pdf_selections_import_distinct_spans_on_the_same_page(self):
        def prepare(name, title, body, top):
            batch, state = self.prepare_pdf('2-2', batch_name=name)
            texts = [test_extract.text_item(title, 2, 'section_header', top=top),
                     test_extract.text_item(body, 2, top=top + 20)]
            window, = state['pdf_windows']
            test_extract.write_output(window, texts, {'page': 2, 'text': body}, sequence_end=True)
            self.assertEqual(load_sources.advance_batch_pdf(batch)['status'], 'prepared')
            self.ready(batch)
            spans = load_sources._batch_span_rows(batch / 'out', 'pdf-fixture')
            return batch, next(row for row in spans.values() if row['page'] == 2)

        first, left = prepare('first-selection', 'First heading', 'First evidence.', 20)
        second, right = prepare('second-selection', 'Second heading', 'Second evidence.', 150)
        repeated, exact = prepare('repeat-selection', 'First heading', 'First evidence.', 20)
        self.assertNotEqual(left['passage_id'], right['passage_id'])
        self.assertNotEqual(left['ordinal'], right['ordinal'])
        self.assertEqual(left['locator'], right['locator'])
        self.assertEqual(left['passage_id'], exact['passage_id'])
        self.assertEqual(left['ordinal'], exact['ordinal'])
        for batch in (first, second, repeated):
            self.assertEqual(self.import_batch(batch)['status'], 'complete')
        with closing(sqlite3.connect(self.db)) as db, db:
            rows = db.execute('SELECT passage_id,ordinal,locator FROM src_source_passage').fetchall()
            self.assertEqual(set(rows), {(item['passage_id'], item['ordinal'], item['locator']) for item in (left, right)})
            self.assertFalse(db.execute('PRAGMA foreign_key_check').fetchall())

    def test_selected_pdf_span_change_appends_a_new_identity_and_retains_prior_evidence(self):
        batch, state = self.prepare_pdf('2-3')
        self.complete_pdf(batch, state)
        span_path = next((batch / 'out' / 'spans').glob('*.spans.json'))
        initial = json.loads(span_path.read_text(encoding='utf-8'))
        prior = next((item for item in initial['spans'] if item.get('page') == 2), None)
        self.assertIsNotNone(prior, json.dumps(initial['spans'], ensure_ascii=False))
        manifest_path = batch / 'out' / 'manifest.json'
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        docling_path = batch / 'out' / manifest['files'][0]['docling']
        document = json.loads(docling_path.read_text(encoding='utf-8'))
        page_two = next(item for item in document['texts'] if item['text'] == 'Page 2 body.')
        page_two['text'] = 'Page 2 body with continuation.'
        docling_path.write_text(json.dumps(document), encoding='utf-8')
        manifest['files'][0]['docling_sha256'] = acquire.sha256_file(docling_path)
        manifest_path.write_text(json.dumps(manifest), encoding='utf-8')

        load_sources.write_spans(batch / 'out')
        updated = json.loads(span_path.read_text(encoding='utf-8'))['spans']
        self.assertIn(prior, updated)
        revised = [item for item in updated if item['page'] == 2 and item['span_sha256'] != prior['span_sha256']]
        self.assertEqual(len(revised), 1)
        self.assertNotEqual(revised[0]['passage_id'], prior['passage_id'])
        span_map = json.loads((batch / 'out' / 'spans' / 'maps' / 'pdf-fixture.json').read_text(encoding='utf-8'))
        self.assertEqual(span_map[revised[0]['key']], revised[0]['passage_id'])
        self.assertEqual(prior['document_sha256'], initial['text_sha256'])
        self.assertEqual(revised[0]['document_sha256'], manifest['files'][0]['docling_sha256'])
        self.assertGreater(len(updated), len(initial['spans']))

    def test_selected_pdf_repeated_equal_spans_keep_distinct_page_local_ids(self):
        batch, state = self.prepare_pdf('1-1')
        window = state['pdf_windows'][0]
        repeated = [test_extract.text_item('Repeated heading', 1, 'section_header', top=30),
                    test_extract.text_item('Same body.', 1, top=50),
                    test_extract.text_item('Repeated heading', 1, 'section_header', top=90),
                    test_extract.text_item('Same body.', 1, top=110)]
        test_extract.write_output(window, repeated, {'page': 1, 'text': 'Same body.'}, sequence_end=True)
        self.assertEqual(load_sources.advance_batch_pdf(batch)['status'], 'prepared')
        span_path = next((batch / 'out' / 'spans').glob('*.spans.json'))
        initial = json.loads(span_path.read_text(encoding='utf-8'))['spans']
        duplicates = [item for item in initial if item['page'] == 1 and item['span_sha256'] ==
                      next(span['span_sha256'] for span in initial if span['page'] == 1)]
        self.assertEqual(len(duplicates), 2)
        self.assertNotEqual(duplicates[0]['passage_id'], duplicates[1]['passage_id'])

        load_sources.write_spans(batch / 'out')
        refreshed = json.loads(span_path.read_text(encoding='utf-8'))['spans']
        refreshed_ids = [item['passage_id'] for item in refreshed if item['span_sha256'] == duplicates[0]['span_sha256']]
        self.assertEqual(refreshed_ids, [item['passage_id'] for item in duplicates])

    def test_selected_pdf_span_offsets_refresh_when_earlier_pages_are_added(self):
        batch, state = self.prepare_pdf('2-3')
        self.complete_pdf(batch, state)
        span_path = next((batch / 'out' / 'spans').glob('*.spans.json'))
        initial = json.loads(span_path.read_text(encoding='utf-8'))['spans']
        old_page_two = next((item for item in initial if item.get('page') == 2), None)
        self.assertIsNotNone(old_page_two, json.dumps(initial, ensure_ascii=False))
        extended = load_sources.extend_batch_pdf(batch, '1-3')
        self.complete_pdf(batch, extended)
        updated = json.loads(span_path.read_text(encoding='utf-8'))['spans']
        current_page_two = next(item for item in updated if item['passage_id'] == old_page_two['passage_id'])
        self.assertEqual(current_page_two['span_sha256'], old_page_two['span_sha256'])
        self.assertGreater(current_page_two['norm_first_line'], old_page_two['norm_first_line'])

    def test_selected_pdf_front_matter_refresh_preserves_identity_and_source_binding(self):
        batch, state = self.prepare_pdf('1-1')
        window = state['pdf_windows'][0]
        texts = [test_extract.text_item('Opening body.', 1),
                 test_extract.text_item('Section heading', 1, 'section_header', top=80),
                 test_extract.text_item('Section body.', 1, top=110)]
        test_extract.write_output(window, texts, {'page': 1, 'text': 'Section body.'}, sequence_end=True)
        self.assertEqual(load_sources.advance_batch_pdf(batch)['status'], 'prepared')
        span_path = next((batch / 'out' / 'spans').glob('*.spans.json'))
        initial = json.loads(span_path.read_text(encoding='utf-8'))
        front = next(item for item in initial['spans'] if item.get('page') is None)
        load_sources.write_spans(batch / 'out')
        repeated = json.loads(span_path.read_text(encoding='utf-8'))['spans']
        self.assertEqual(len([item for item in repeated if item['passage_id'] == front['passage_id']]), 1)

        manifest_path = batch / 'out' / 'manifest.json'
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        docling_path = batch / 'out' / manifest['files'][0]['docling']
        document = json.loads(docling_path.read_text(encoding='utf-8'))
        opening = next(item for item in document['texts'] if item['text'] == 'Opening body.')
        opening['text'] = 'Opening body revised.'
        docling_path.write_text(json.dumps(document), encoding='utf-8')
        manifest['files'][0]['docling_sha256'] = acquire.sha256_file(docling_path)
        manifest_path.write_text(json.dumps(manifest), encoding='utf-8')
        load_sources.write_spans(batch / 'out')
        updated_record = json.loads(span_path.read_text(encoding='utf-8'))
        updated = updated_record['spans']
        self.assertIn(front, updated)
        current_front = next(item for item in updated if item.get('page') is None and
                             item['span_sha256'] != front['span_sha256'])
        self.assertNotEqual(current_front['passage_id'], front['passage_id'])
        current_map = json.loads((batch / 'out' / 'spans' / 'maps' / 'pdf-fixture.json').read_text(encoding='utf-8'))
        self.assertEqual(current_map[current_front['key']], current_front['passage_id'])
        self.assertEqual(updated_record['source_sha256'], manifest['files'][0]['source_sha256'])
        changed = json.loads(span_path.read_text(encoding='utf-8'))
        changed['source_sha256'] = '0' * 64
        span_path.write_text(json.dumps(changed), encoding='utf-8')
        corrupt_bytes = span_path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'different source digest'):
            load_sources.write_spans(batch / 'out')
        self.assertEqual(span_path.read_bytes(), corrupt_bytes)

    def test_page_boundary_passage_history_imports_and_retries_without_duplicates(self):
        batch, state = self.prepare_pdf('2-2')
        first = state['pdf_windows'][0]
        test_extract.write_output(first, [test_extract.text_item('Page two heading', 2, 'section_header'),
                                          test_extract.text_item('Page two body.', 2)],
                                  {'page': 2, 'text': 'Page two body.'}, sequence_end=True)
        prepared = load_sources.advance_batch_pdf(batch)
        span_path = next((batch / 'out' / 'spans').glob('*.spans.json'))
        first_spans = json.loads(span_path.read_text(encoding='utf-8'))['spans']
        prior = next(item for item in first_spans if item.get('page') == 2)

        extended = load_sources.extend_batch_pdf(batch, '2-3')
        [third] = extended['pdf_windows']
        third_texts = [test_extract.text_item('Continued section text.', 3),
                       test_extract.text_item('Page three heading', 3, 'section_header', top=80),
                       test_extract.text_item('Page three body.', 3, top=110)]
        test_extract.write_output(third, third_texts, {'page': 3, 'text': 'Page three body.'}, sequence_end=True)
        prepared = load_sources.advance_batch_pdf(batch)
        self.assertEqual(prepared['status'], 'prepared')
        all_spans = json.loads(span_path.read_text(encoding='utf-8'))['spans']
        self.assertTrue(any(item['passage_id'] == prior['passage_id'] and
                            item['span_sha256'] == prior['span_sha256'] for item in all_spans))
        revised = [item for item in all_spans if item.get('page') == 2 and item['passage_id'] != prior['passage_id']]
        self.assertTrue(revised)
        old_fact = dict(triple=['ex:Boundary', 'ex:reportedValue', 'Page two body.'], object_kind='literal',
                        language='en', passage_id=prior['passage_id'])
        (batch / 'records.json').write_text(json.dumps({'facts': [old_fact]}), encoding='utf-8')
        load_sources.mark_batch_ready(batch)
        self.assertEqual(self.import_batch(batch)['status'], 'complete')
        first_snapshot = self.snapshot()
        self.assertEqual(self.import_batch(batch)['status'], 'complete')
        self.assertEqual(self.snapshot(), first_snapshot)
        with closing(sqlite3.connect(self.db)) as db, db:
            self.assertTrue(db.execute('SELECT 1 FROM src_source_passage WHERE passage_id=?',
                                       (prior['passage_id'],)).fetchone())
            self.assertTrue(db.execute('SELECT 1 FROM kb_fact WHERE subject=? AND passage_id=?',
                                       ('ex:Boundary', prior['passage_id'])).fetchone())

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

    def test_inspect_gives_each_pdf_page_one_stage_and_shows_a_corrected_page_alone(self):
        path = self.sources / 'stages.pdf'
        test_extract.make_pdf(path, [(612, 792, f'Page {page}.') for page in range(1, 7)],
                              outline=[('A', 1, []), ('B', 4, []), ('C', 5, [])])
        register = self.root / 'stages.jsonl'
        acquire.write_source_list(register, [dict(id='stages', path='sources/stages.pdf', edition='e1')])
        batch = self.root / 'batches' / 'stages'
        state = load_sources.prepare_batch(register, 'stages', batch, 'revision-42')
        self.assertEqual(state['page_stages'], {'pending': {'pages': [[1, 6]], 'action': 'advance-batch-pdf'}})
        first, unreadable, last = state['pdf_windows']
        picture = {'label': 'picture', 'prov': test_extract.text_item('x', 2)['prov']}
        test_extract.write_output(first, [test_extract.text_item('Title only', 1, 'title')],
                                  {'page': 1, 'text': 'Title only'}, pictures=[picture], empty_pages=[3],
                                  sequence_end=True)
        Path(unreadable['output']).write_text('{}')
        test_extract.write_output(last, [test_extract.text_item('Head', 5, 'section_header'),
                                         test_extract.text_item('Body five.', 5),
                                         test_extract.text_item('Head six', 6, 'section_header'),
                                         test_extract.text_item('Body six.', 6)],
                                  {'page': 6, 'text': 'Body six.'}, sequence_end=True)
        state = load_sources.advance_batch_pdf(batch)
        for window in state['pdf_windows']:
            Path(window['output']).write_text('{}')
        recovery = load_sources.advance_batch_pdf(batch)['pdf_recovery']
        Path(recovery['output']).write_text(json.dumps(dict(
            producer='fixture', source_id='stages', texts=[], tables=[], pictures=[],
            not_found=[dict(window_file=side['window_file'], page=side['window_pages'][0],
                            description='The page image is black.') for side in recovery['outputs']])))
        state = load_sources.advance_batch_pdf(batch)
        stages = {name: row['pages'] for name, row in state['page_stages'].items()}
        self.assertEqual(stages, {'passage_not_cited': [[1, 1], [5, 6]], 'without_passage': [[2, 2]],
                                  'blank': [[3, 3]], 'unreadable': [[4, 4]]})
        self.assertEqual(state['page_errors'][0]['page'], 4)
        self.assertIn('The page image is black.', state['page_errors'][0]['defects'])
        spans = load_sources._batch_span_rows(batch / 'out', 'stages')
        page_five = next(key for key, span in spans.items() if span['page'] == 5)
        records = {'occurrences': [dict(passage_id=page_five, written_form='bank', language='en', method='manual',
                                        candidate_meaning_ids=['ex:river', 'ex:money'])],
                   'passages': [dict(passage_id='psg:stages:manual-4', section_id='sec:stages',
                                     locator='PDF physical page 4', summary='Reviewed transcription.')],
                   'facts': [dict(triple=['ex:A', 'ex:states', 'B'], object_kind='literal',
                                  passage_id='psg:stages:manual-4')]}
        (batch / 'records.json').write_text(json.dumps(records))
        corrected = load_sources.inspect_batch(batch)
        stages = {name: row['pages'] for name, row in corrected['page_stages'].items()}
        self.assertEqual((stages['cited'], stages['subject_unresolved']), ([[4, 4]], [[5, 5]]))
        self.assertEqual(stages['without_passage'], [[2, 2]])
        self.assertEqual(corrected['page_errors'], [])
        self.assertEqual(corrected['unresolved_subjects'][0]['candidate_meaning_ids'], ['ex:river', 'ex:money'])
        self.assertEqual(corrected['record_counts'],
                         {'literal_facts': 1, 'relation_facts': 0, 'facts_without_passage': 0, 'rules': 0})
        self.assertEqual(corrected['next_action'], 'mark-batch-ready')

    ROW = dict(passage_id='psg:alpha:0001', written_form='state', language='en')

    def test_readiness_refuses_a_batch_without_a_record_that_the_import_can_load(self):
        batch = self.prepare('alpha')
        for occurrence, message in ((self.ROW, "lacks the key 'method'"),
                                    (dict(self.ROW, method='review'), 'CHECK constraint')):
            (batch / 'records.json').write_text(json.dumps({'occurrences': [occurrence]}))
            with self.assertRaisesRegex(ValueError, message):
                load_sources.mark_batch_ready(batch)
            self.assertEqual(load_sources.inspect_batch(batch)['next_action'], 'mark-batch-ready')
        (batch / 'records.json').write_text(json.dumps({'occurrences': [dict(self.ROW, method='manual')]}))
        self.assertEqual(load_sources.mark_batch_ready(batch)['next_action'], 'import-batch')
        done = self.import_batch(batch)
        self.assertEqual((done['status'], done['next_action']), ('complete', None))

    def manifest(self, batch):
        return json.loads((batch / 'batch.json').read_text(encoding='utf-8'))

    def write_records(self, batch, records):
        (batch / 'records.json').write_text(json.dumps(records))

    def entities(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            return dict(db.execute("SELECT entity_id,kind FROM kb_entity WHERE entity_id LIKE 'ex:%'"))

    def gap_batch(self):
        """A batch with good records, one entity without kind and one meaning of this entity."""
        batch = self.prepare('alpha')
        self.add_fixture_claim(batch, 'alpha', 'yes')
        records = json.loads((batch / 'records.json').read_text())
        records['entities'] = [dict(entity_id='ex:Good', kind='class'), dict(entity_id='ex:Bare')]
        records['domains'] = [dict(domain_id='fixture', label='Fixture')]
        records['meanings'] = [dict(meaning_id='mng:bare', entity_id='ex:Bare', domain_id='fixture', definition='Fixture claim: state is yes.', authority='domain_passage',
                                    passage_id='psg:alpha:0001')]
        self.write_records(batch, records)
        return batch, records

    def test_one_record_without_a_key_leaves_out_this_record_only_and_the_text_names_it(self):
        batch, records = self.gap_batch()
        ready = load_sources.mark_batch_ready(batch)
        self.assertEqual((ready['status'], ready['next_action']), ('ready', 'import-batch'))
        self.assertEqual([(r['list'], r['index'], r['record_id'], r['field']) for r in ready['refused_records']],
                         [('entities', 1, 'ex:Bare', 'kind')])
        self.assertIn('1 records stay out of the database', ready['records_error'])
        self.assertIn("records.entities[1] ex:Bare: the record lacks the key 'kind'", ready['records_error'])
        for _ in range(2):
            # A second import without a correction gives the same list and no new row.
            done = self.import_batch(batch)
            self.assertEqual((done['status'], done['phase'], done['next_action']),
                             ('complete_with_refusals', 'complete', 'mark-batch-ready'))
            self.assertEqual([(r['list'], r['index'], r['waiting']) for r in done['refused_records']],
                             [('entities', 1, False), ('meanings', 0, True)])
            for part in ('ex:Bare: kind is missing', 'mng:bare: entity_id ex:Bare is not stored'):
                self.assertIn(part, done['records_error'])
            self.assertEqual(self.entities().keys() & {'ex:Good', 'ex:Bare'}, {'ex:Good'})
            self.assertEqual([row[2] for row in self.snapshot()['facts']], ['yes'])
            state = load_sources.inspect_batch(batch)
            self.assertEqual((state['status'], state['next_action']), ('complete_with_refusals', 'mark-batch-ready'))
            self.assertEqual(load_sources.prepare_batch(self.register, 'alpha', batch, 'revision-42')['status'],
                             'complete_with_refusals')
        changed = json.loads(json.dumps(records))
        changed['facts'][0]['triple'][2] = 'no'
        self.write_records(batch, changed)
        before = self.manifest(batch)
        with self.assertRaisesRegex(ValueError, 'changes or lacks 1 records that a destination holds, of the lists facts'):
            load_sources.mark_batch_ready(batch)
        self.assertEqual(self.manifest(batch), before)
        # The corrected file can hold the records in another order.
        records['entities'] = [dict(entity_id='ex:Bare', kind='class'), records['entities'][0]]
        self.write_records(batch, records)
        with self.assertRaisesRegex(ValueError, 'records changed after coordinator review'):
            self.import_batch(batch)
        state = load_sources.mark_batch_ready(batch)
        self.assertEqual((state['status'], state['next_action']), ('importing', 'import-batch'))
        self.assertNotIn('records_error', state)
        done = self.import_batch(batch)
        self.assertEqual((done['status'], done['next_action']), ('complete', None))
        self.assertNotIn('refused_records', done)
        self.assertEqual(self.entities()['ex:Bare'], 'class')
        with self.assertRaisesRegex(ValueError, 'extraction must finish'):
            load_sources.mark_batch_ready(batch)

    def test_a_defective_record_leaves_out_this_record_only(self):
        db = ontology.open_db(self.db, 'load')
        db.close()
        beta = self.prepare('beta')
        self.ready(beta)
        self.import_batch(beta)
        good = dict(triple=['ex:Good', 'ex:reportedValue', 'yes'], object_kind='literal', language='en',
                    passage_id='psg:alpha:0001')
        cases = {
            'text': ('a text', None, 'the record is no JSON object'), 'null': (None, None, 'the record is no JSON object'),
            'kind': (dict(good, object_kind='iri'), 'object_kind', "object_kind must be 'entity' or 'literal'"),
            # The destination holds the passage of the other source.
            'source': (dict(good, triple=['ex:Other', 'ex:reportedValue', 'no'], passage_id='psg:beta:0001'), 'passage_id',
                       'the record cites a passage outside the source of the batch: psg:beta:0001'),
        }
        for name, (record, field, text) in cases.items():
            with self.subTest(name):
                batch = self.root / 'batches' / f'defect-{name}'
                load_sources.prepare_batch(self.register, 'alpha', batch, 'revision-42')
                records = dict(facts=[record, good], entities=[dict(entity_id='ex:Good', kind='class'), 3])
                self.write_records(batch, records)
                wanted = [('entities', 1, None, 'the record is no JSON object'), ('facts', 0, field, text)]

                def refused(state):
                    self.assertIn('2 records stay out of the database. The other records load.', state['records_error'])
                    self.assertIn(text, state['records_error'])
                    return sorted((r['list'], r['index'], r['field'], r['error']) for r in state['refused_records'])
                self.assertEqual(refused(load_sources.inspect_batch(batch)), wanted)
                ready = load_sources.mark_batch_ready(batch)
                self.assertEqual((ready['status'], refused(ready)), ('ready', wanted))
                for _ in range(2):
                    done = self.import_batch(batch)
                    self.assertEqual((done['status'], refused(done)), ('complete_with_refusals', wanted))
                    self.assertEqual([row[2] for row in self.snapshot()['facts']], ['yes'])
                    self.assertEqual(self.entities()['ex:Good'], 'class')
                # The corrected file completes the batch.
                self.write_records(batch, dict(facts=[good], entities=records['entities'][:1]))
                load_sources.mark_batch_ready(batch)
                done = self.import_batch(batch)
                self.assertEqual(done['status'], 'complete')
                self.assertNotIn('records_error', done)

    def test_a_fact_of_a_passage_that_no_database_holds_waits_and_the_other_fact_loads(self):
        batch = self.prepare('alpha')
        self.add_fixture_claim(batch, 'alpha', 'yes')
        records = json.loads((batch / 'records.json').read_text())
        records['facts'].append(dict(records['facts'][0], triple=['ex:X', 'ex:reportedValue', 'no'], passage_id='psg:alpha:0999'))
        self.write_records(batch, records)
        self.ready(batch)
        done = self.import_batch(batch)
        [refused] = done['refused_records']
        self.assertEqual((refused['list'], refused['index'], refused['waiting'], refused['error']),
                         ('facts', 1, True, 'passage_id psg:alpha:0999 is not stored'))
        self.assertEqual([row[2] for row in self.snapshot()['facts']], ['yes'])

    def test_a_media_reference_to_a_refused_passage_waits_and_the_other_reference_loads(self):
        batch = self.prepare('alpha')
        records = dict(entities=[dict(entity_id='ex:Good', kind='class')])
        self.write_records(batch, records)
        rows = [dict(provider='other', record_id=name, revision='1', canonical_uri=f'https://example.org/{name}',
                     media_type='image', mime_type='image/png', title=name, observed_at='2026-01-01T00:00:00Z',
                     passage_id=f'psg:alpha:{number}') for name, number in (('one', '0001'), ('two', '0002'))]
        (batch / 'media.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in rows))
        catalog = {'passage_ids': [], 'source_statement_ids': []}
        with mock.patch.object(load_sources, '_validate_batch_media', return_value=catalog):
            self.ready(batch)
            for _ in range(2):
                done = self.import_batch(batch)
                self.assertEqual((done['status'], done['phase']), ('complete_with_refusals', 'complete'))
                [refused] = done['refused_records']
                self.assertEqual((refused['list'], refused['index'], refused['waiting']), ('media', 1, True))
                self.assertIn('media.jsonl[1] two: passage_id psg:alpha:0002 is not stored', done['records_error'])
                with closing(sqlite3.connect(self.db)) as db, db:
                    self.assertEqual(db.execute('SELECT title FROM media_reference').fetchall(), [('one',)])

    def refused_batch(self):
        """A batch whose fact is loaded and whose entity conflicts with a stored entity."""
        db = ontology.open_db(self.db, 'load')
        ontology.load(db, {'entities': [dict(entity_id='ex:Thing', kind='class')]})
        db.close()
        batch = self.prepare('alpha')
        self.add_fixture_claim(batch, 'alpha', 'yes')
        records = json.loads((batch / 'records.json').read_text())
        records['entities'] = [dict(entity_id='ex:Thing', kind='individual')]
        self.write_records(batch, records)
        self.ready(batch)
        done = self.import_batch(batch)
        self.assertEqual(done['status'], 'complete_with_refusals')
        self.assertIn('ex:Thing', done['records_error'])
        records['entities'][0]['kind'] = 'class'
        return batch, records

    def test_corrected_records_complete_a_batch_with_a_conflict(self):
        batch, corrected = self.refused_batch()
        before, loaded = self.manifest(batch), self.snapshot()
        self.assertEqual([row[2] for row in loaded['facts']], ['yes'])
        self.write_records(batch, corrected)
        load_sources.mark_batch_ready(batch)
        after = self.manifest(batch)
        self.assertEqual({k: after['artifact_sha256'][k] for k in ('review', 'media')},
                         {k: before['artifact_sha256'][k] for k in ('review', 'media')})
        self.assertEqual((after['source_sha256'], after['output_sha256']),
                         (before['source_sha256'], before['output_sha256']))
        self.assertEqual([(c['refused_sha256'], c['records_sha256']) for c in after['record_corrections']],
                         [(before['artifact_sha256']['records'], after['artifact_sha256']['records'])])
        for _ in range(2):
            self.assertEqual(self.import_batch(batch)['status'], 'complete')
            self.assertEqual(self.snapshot(), loaded)
        with closing(sqlite3.connect(self.db)) as db, db:
            self.assertEqual(db.execute('SELECT count(*) FROM src_edition_evidence').fetchone(), (1,))

    def test_a_receipt_of_an_earlier_version_with_a_refusal_stays_readable(self):
        batch, records = self.gap_batch()
        load_sources.mark_batch_ready(batch)
        with mock.patch.object(ontology.RecordLoader, 'load', side_effect=ValueError('fixture stop')):
            with self.assertRaisesRegex(ValueError, 'fixture stop'):
                self.import_batch(batch)
        manifest = self.manifest(batch)
        [state] = manifest['import_targets'].values()
        self.assertEqual((state['phase'], state['status']), ('source-loaded', 'importing'))
        manifest.pop('refused_records')
        state['records_refused'] = dict(records_sha256=manifest['artifact_sha256']['records'], error='IntegrityError: x')
        (batch / 'batch.json').write_text(json.dumps(manifest))
        seen = load_sources.inspect_batch(batch)
        self.assertEqual((seen['records_error'], seen['refused_records'], seen['next_action']),
                         ('IntegrityError: x', [], 'mark-batch-ready'))
        records['entities'][1]['kind'] = 'class'
        records['facts'][0]['triple'][2] = 'no'
        self.write_records(batch, records)
        with self.assertRaisesRegex(ValueError, 'source wording'):
            load_sources.mark_batch_ready(batch)
        corrected = 'Fixture claim: state is yes.'
        records['facts'][0]['triple'][2] = corrected
        self.write_records(batch, records)
        load_sources.mark_batch_ready(batch)
        self.assertEqual(self.import_batch(batch)['status'], 'complete')
        self.assertEqual([row[2] for row in self.snapshot()['facts']], [corrected])

    def test_a_correction_changes_the_records_only(self):
        batch, corrected = self.refused_batch()
        self.write_records(batch, corrected)
        before = self.manifest(batch)
        span = next(p for p in sorted((batch / 'out' / 'spans').iterdir()) if p.name.endswith('.spans.json'))
        for path in (span, batch / 'review.json', batch / 'media.jsonl', batch / 'source.jsonl',
                     self.sources / 'alpha.txt'):
            with self.subTest(path=path.name):
                content = path.read_bytes()
                path.write_bytes(content.replace(b'yes', b'no') + b'\n' if path.suffix == '.txt' else content + b' \n\n'
                                 if path.name != 'source.jsonl' else content.replace(b'edition-1', b'edition-2'))
                with self.assertRaises(ValueError):
                    load_sources.mark_batch_ready(batch)
                path.write_bytes(content)
                self.assertEqual(self.manifest(batch), before)
        load_sources.mark_batch_ready(batch)
        self.assertEqual(self.import_batch(batch)['status'], 'complete')

    def test_a_correction_needs_a_receipt_of_the_loaded_records(self):
        batch, corrected = self.refused_batch()
        self.write_records(batch, corrected)
        load_sources.mark_batch_ready(batch)
        original = load_sources._batch_write

        def stop_after_the_record_commit(path, data):
            if data.get('phase') == 'records-loaded':
                raise OSError('simulated stop after the record commit')
            return original(path, data)
        with mock.patch.object(load_sources, '_batch_write', side_effect=stop_after_the_record_commit):
            with self.assertRaisesRegex(OSError, 'simulated stop'):
                self.import_batch(batch)
        # The database holds the records of this review. A new correction would leave them as unreviewed rows.
        accepted = (batch / 'records.json').read_bytes()
        self.write_records(batch, {'facts': []})
        with self.assertRaisesRegex(ValueError, 'run import-batch'):
            load_sources.mark_batch_ready(batch)
        (batch / 'records.json').write_bytes(accepted)
        self.assertEqual(self.import_batch(batch)['status'], 'complete')
        self.assertEqual([row[2] for row in self.snapshot()['facts']], ['yes'])

    def test_a_correction_keeps_the_records_of_another_destination(self):
        first = self.db
        batch = self.prepare('alpha')
        self.add_fixture_claim(batch, 'alpha', 'yes')
        records = json.loads((batch / 'records.json').read_text())
        records['entities'] = [dict(entity_id='ex:Thing', kind='individual')]
        self.write_records(batch, records)
        self.ready(batch)
        self.assertEqual(self.import_batch(batch)['status'], 'complete')
        self.db = self.root / 'other/knowledge.sqlite3'
        self.db.parent.mkdir()
        db = ontology.open_db(self.db, 'init')
        ontology.load(db, {'entities': [dict(entity_id='ex:Thing', kind='class')]})
        db.close()
        self.assertEqual(self.import_batch(batch)['status'], 'complete_with_refusals')
        self.write_records(batch, dict(records, entities=[dict(entity_id='ex:Thing', kind='class')]))
        with self.assertRaisesRegex(ValueError, 'a destination holds, of the lists entities'):
            load_sources.mark_batch_ready(batch)
        self.write_records(batch, records)
        self.db = first
        self.assertEqual(self.import_batch(batch)['status'], 'complete')

    def test_batch_folder_below_a_symbolic_link_keeps_the_source_path(self):
        (self.root / 'deep' / 'er').mkdir(parents=True)
        (self.root / 'link').symlink_to(self.root / 'deep' / 'er')
        state = load_sources.prepare_batch(self.register, 'alpha', self.root / 'link' / 'batch', 'revision-42')
        self.assertEqual(state['status'], 'prepared')

    def test_interrupted_preparation_names_its_recovery_and_keeps_the_page_selection(self):
        import extract
        with mock.patch.object(extract, 'plan', side_effect=OSError('disk full')):
            with self.assertRaisesRegex(OSError, 'disk full'):
                self.prepare_pdf('2-3')
        batch = self.root / 'batches' / 'pdf-fixture'
        with self.assertRaisesRegex(ValueError, 'run prepare-batch again'):
            load_sources.inspect_batch(batch)
        state = load_sources.prepare_batch(self.pdf_register, 'pdf-fixture', batch, 'revision-42')
        self.assertEqual(state['pdf_coverage']['selected'], [[2, 3]])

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
        with closing(sqlite3.connect(self.db)) as db, db:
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
