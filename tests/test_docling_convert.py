"""kb/docling_convert.py. The classes with models need the local model files; they do not run without them."""
from concurrent.futures import ThreadPoolExecutor
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'kb'), str(ROOT / 'tests')]
import acquire
import build
import docling_convert as convert
import extract
import load_sources
from test_extract import make_pdf
from test_pdf_page_scripts import write_conversion


def models_present():
    try:
        convert.snapshots()
        return True
    except Exception:
        return False


def word(text, left, line=1, conf=90, block=1, number=1, width=20, height=10):
    return SimpleNamespace(text=text, left=left, top=100 * line, width=width, height=height, conf=conf, block_num=block,
                           par_num=1, line_num=line, word_num=number)


def stop_process(job):
    if job['source_id'].startswith('stop'):
        os._exit(3)
    return job['source_id'], dict(event='converted', status='complete', pages=1, load_seconds=None), None


class LineCells(unittest.TestCase):
    def test_words_of_one_line_give_one_cell(self):
        rows, keys = convert.line_cells([word('pump', 30, number=2, conf=80), word('The', 0, number=1, conf=100)])
        self.assertEqual([(r['text'], r['conf'], r['left'], r['width']) for r in rows], [('The pump', 90, 0, 50)])
        self.assertEqual(keys, [dict(block=1, paragraph=1, line=1, words=2)])

    def test_a_wide_gap_starts_a_new_cell(self):
        rows, _ = convert.line_cells([word('Flow', 0, number=1), word('40', 41, number=2), word('55', 60, number=3)])
        self.assertEqual([r['text'] for r in rows], ['Flow', '40 55'])

    def test_a_gap_of_exactly_two_heights_keeps_the_cell(self):
        self.assertEqual(len(convert.line_cells([word('a', 0, number=1), word('b', 40, number=2)])[0]), 1)
        self.assertEqual(len(convert.line_cells([word('a', 0, number=1), word('b', 41, number=2)])[0]), 2)

    def test_lines_sort_by_block_paragraph_and_line(self):
        rows, _ = convert.line_cells([word('c', 0, line=1, block=2), word('b', 0, line=2), word('a', 0, line=1)])
        self.assertEqual([r['text'] for r in rows], ['a', 'b', 'c'])
        self.assertEqual(convert.line_cells([]), ([], []))

    def test_japanese_words_join_without_a_space(self):
        self.assertEqual(convert.line_cells([word('日本', 0, number=1), word('語', 30, number=2)])[0][0]['text'], '日本語')


class WithoutModels(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.out = self.tmp / 'out'

    def source(self, name, text):
        path = self.tmp / name
        path.write_text(text, encoding='utf-8')
        return path

    def test_markdown_and_text_need_no_model(self):
        with mock.patch.object(convert, 'converter', side_effect=AssertionError('model load')):
            one = convert.convert_file(self.source('a.md', '# Head\n\nBody.\n'), 'a', self.out)
            two = convert.convert_file(self.source('b.txt', '# no head\n\nBody.\n'), 'b', self.out)
        self.assertEqual((one['status'], two['status'], one['pages']), ('complete', 'complete', []))
        text = json.loads((self.out / 'docling/b.json').read_text())
        self.assertEqual([item['text'] for item in text['texts']], ['# no head', 'Body.'])

    def test_docx_and_pptx(self):
        import docx
        import pptx
        document = docx.Document()
        document.add_heading('Pump', 1)
        table = document.add_table(rows=1, cols=2)
        table.cell(0, 0).text, table.cell(0, 1).text = 'Flow', '40 l/min'
        document.save(self.tmp / 'd.docx')
        slides = pptx.Presentation()
        slides.slides.add_slide(slides.slide_layouts[0]).shapes.title.text = 'Valve'
        slides.save(self.tmp / 'p.pptx')
        for name in ('d.docx', 'p.pptx'):
            convert.convert_file(self.tmp / name, name[0], self.out)
        found = json.loads((self.out / 'docling/d.json').read_text())
        self.assertEqual([cell['text'] for cell in found['tables'][0]['data']['table_cells']], ['Flow', '40 l/min'])
        slide = json.loads((self.out / 'docling/p.json').read_text())
        self.assertEqual((slide['texts'][0]['text'], slide['texts'][0]['prov'][0]['page_no']), ('Valve', 1))

    def test_equal_key_skips_and_a_changed_file_converts_again(self):
        path = self.source('a.md', '# One\n')
        first = convert.convert_file(path, 'a', self.out)
        self.assertTrue(convert.convert_file(path, 'a', self.out)['skipped'])
        path.write_text('# Two\n')
        self.assertIsNone(convert.finished(self.out, 'a', digest=convert.file_sha256(path)))
        second = convert.convert_file(path, 'a', self.out)
        self.assertFalse(second['skipped'])
        self.assertNotEqual(first['source_sha256'], second['source_sha256'])

    def test_a_changed_file_with_a_registered_digest_keeps_the_earlier_result(self):
        path = self.source('a.md', '# One\n')
        first = convert.convert_file(path, 'a', self.out)
        path.write_text('# Two\n')
        with self.assertRaisesRegex(convert.ConversionError, 'differs from the source list'):
            convert.convert_file(path, 'a', self.out, registered=first['source_sha256'])
        self.assertEqual(convert.finished(self.out, 'a')['source_sha256'], first['source_sha256'])

    def test_a_stop_before_the_run_file_gives_no_finished_result(self):
        path, real = self.source('a.md', '# One\n'), convert.write_atomic

        def stop(target, text):
            if str(target).endswith('.run.json'):
                raise KeyboardInterrupt
            real(target, text)
        with mock.patch.object(convert, 'write_atomic', side_effect=stop), self.assertRaises(KeyboardInterrupt):
            convert.convert_file(path, 'a', self.out)
        self.assertTrue((self.out / 'docling/a.json').exists())
        self.assertIsNone(convert.finished(self.out, 'a'))
        self.assertFalse(convert.convert_file(path, 'a', self.out)['skipped'])
        self.assertIsNotNone(convert.finished(self.out, 'a'))

    def test_a_damaged_document_is_not_finished(self):
        convert.convert_file(self.source('a.md', '# One\n'), 'a', self.out)
        (self.out / 'docling/a.json').write_text('{}')
        self.assertIsNone(convert.finished(self.out, 'a'))

    def test_refused_names_and_formats(self):
        for name, ident, text in (('a.zip', 'a', 'no reader'), ('a.md', '../a', 'no file name'), ('a.md', '', 'no file name')):
            with self.assertRaisesRegex(convert.ConversionError, text):
                convert.convert_file(self.source(name, 'x'), ident, self.out)

    def test_absent_language_data_is_named(self):
        with mock.patch.object(convert, 'tesseract', return_value=dict(version='5', languages=['eng', 'fra'], folder='')):
            self.assertEqual(convert.ocr_languages('ja-JP'), (['eng'], 'jpn'))
            self.assertEqual(convert.ocr_languages('fr'), (['fra'], None))
            self.assertEqual(convert.ocr_languages(None), (['eng'], None))
            self.assertEqual(convert.ocr_languages('uk'), (['eng'], 'uk'))
        with mock.patch.object(convert, 'tesseract', return_value=dict(version='5', languages=['fra'], folder='')):
            self.assertEqual(convert.ocr_languages('en'), ([], 'eng'))
            for tag in (None, '', 'und', 'und-Latn'):       # no language is known: no language data is absent
                self.assertEqual(convert.ocr_languages(tag), ([], None))
        with mock.patch.object(convert, 'tesseract', return_value=dict(version='5', languages=[], folder='')):
            self.assertEqual(convert.ocr_languages('fr'), ([], 'fra'))
        with mock.patch.object(convert, 'tesseract', return_value=None):
            self.assertEqual(convert.ocr_languages('fr'), ([], None))

    def test_an_image_format_without_a_media_type_gets_a_note_and_no_other_format(self):
        self.assertEqual(convert.image_type('PNG', 'image/png'), ('image/png', None))
        for name, media_type, words in (('CUR', None, 'image format CUR: media type unknown'),
                                        ('WIDGET', 'image/x-widget', 'image format WIDGET: media type image/x-widget')):
            found, note = convert.image_type(name, media_type)
            self.assertEqual(found, 'application/octet-stream')
            self.assertIn(words, note)

    def test_a_file_with_an_unknown_image_format_converts_with_its_note(self):
        from PIL import Image
        Image.new('RGB', (40, 30), 'white').save(self.tmp / 'x.dds', format='DDS')
        (self.tmp / 'x.dds').rename(self.tmp / 'x.png')
        page = dict(page=1, route='ocr', error=None, ocr_state='short', ocr_confidence=0.0)
        with mock.patch.object(convert, 'converter'), mock.patch.object(convert, 'snapshots', return_value={}), \
                mock.patch.object(convert, 'convert_pages', return_value=([], [page], {})), \
                mock.patch.object(convert, 'ocr_languages', return_value=(['eng'], 'pol')):
            record = convert.convert_file(self.tmp / 'x.png', 'x', self.out, language='pl', device='cpu')
        stored = json.loads((self.out / 'docling/x.json').read_text())
        self.assertEqual(stored['origin']['mimetype'], 'application/octet-stream')
        self.assertIn('image format DDS: media type unknown', record['notes'][0])
        self.assertEqual((record['ocr_languages'], record['ocr_language_absent']), (['eng'], 'pol'))

    def test_the_reply_counts_the_sources_without_a_known_language(self):
        def work(job):
            return job['source_id'], dict(event='converted', status='complete', pages=1, load_seconds=None, notes=job['notes']), None
        jobs = [dict(source_id=name, notes=notes) for name, notes in (
            ('a', [f'{convert.LANGUAGE_UNKNOWN}; OCR language used: eng']), ('b', []),
            ('c', ['OCR language data absent: jpn; used: eng']))]
        with mock.patch.object(convert, 'ProcessPoolExecutor', lambda width, mp_context: ThreadPoolExecutor(width)):
            counts = convert.run_jobs(jobs, 1, lambda record: None, work=work)
        self.assertEqual((counts['converted'], counts['language_unknown']), (3, 1))

    def test_a_process_that_stops_leaves_the_other_sources(self):
        records = []
        jobs = [dict(source_id=name) for name in ('a', 'stop', 'b', 'c')]
        counts = convert.run_jobs(jobs, 2, records.append, work=stop_process)
        self.assertEqual((counts['converted'], counts['failed']), (3, 1))
        self.assertEqual([r['source_id'] for r in records if r['event'] == 'error'], ['stop'])
        self.assertEqual(sorted(r['source_id'] for r in records if r['event'] == 'converted'), ['a', 'b', 'c'])

    def test_command_reports_each_failure_and_continues(self):
        self.source('a.md', '# One\n')
        rows = [dict(id='a', path='a.md'), dict(id='absent', path='b.md'), dict(id='t', path='t.csv')]
        self.source('sources.jsonl', ''.join(json.dumps(row) + '\n' for row in rows))
        code = convert.main(['--source-list', str(self.tmp / 'sources.jsonl'), '--out', str(self.out),
                             '--ids', 'a', 'absent', 'unknown'])
        log = [json.loads(line) for line in (self.out / 'logs/docling-convert.jsonl').read_text().splitlines()]
        self.assertEqual(code, 1)
        self.assertEqual({r['source_id'] for r in log if r['event'] == 'error'}, {'absent', 'unknown'})
        self.assertEqual([r['source_id'] for r in log if r['event'] == 'converted'], ['a'])

    def test_extract_sends_a_failed_pdf_to_the_windows(self):
        make_pdf(self.tmp / 'p.pdf', [(612, 792, 'Page one')])
        self.source('sources.jsonl', json.dumps(dict(id='p', path='p.pdf')) + '\n')
        with mock.patch.object(convert, 'convert_file', side_effect=convert.ConversionError('model absent')):
            entry = extract.main(self.tmp / 'sources.jsonl', self.out, pdf_route='docling')['files'][0]
        self.assertEqual((entry['docling'], entry['conversion']['status']), (None, 'failed'))
        self.assertIn('model absent', entry['conversion']['error'])
        self.assertEqual(extract.plan(self.out), {'p': 1})
        self.assertEqual(len(extract.next_windows(self.out)), 1)
        self.assertIn('model absent', (self.out / 'errors.jsonl').read_text())
        with self.assertRaisesRegex(ValueError, 'PDF route'):
            extract.main(self.tmp / 'sources.jsonl', self.out, pdf_route='other')


class BatchRoute(unittest.TestCase):
    """prepare-batch of a PDF with a conversion that the test writes."""
    TEXTS = ['The pump delivers 40 litres per minute.', 'The operator closes the inlet valve.', 'The seal needs a check.']

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        self.listing = self.tmp / 'sources.jsonl'
        environment = mock.patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop(extract.PDF_ROUTE_VARIABLE, None)

    def prepare(self, *more, pages=None, texts=None, status='complete', error=None, name='batch', row=None, ocr=None):
        texts = self.TEXTS if texts is None else texts
        make_pdf(self.tmp / 'paper.pdf', [(612, 792, text) for text in texts])
        acquire.write_source_list(self.listing, [dict(id='paper', path='paper.pdf', **(row or {}))])

        def convert_file(path, source_id, out, language=None, registered=None, **options):
            if error:
                raise error
            write_conversion(Path(out), source_id, registered, [[text] for text in texts] if pages is None else pages,
                             status=status, ocr=ocr)
            return convert.finished(out, source_id, digest=registered)
        with mock.patch.object(convert, 'convert_file', side_effect=convert_file) as self.conversion:
            return self.command('prepare-batch', '--source-list', self.listing, '--source-id', 'paper', '--out',
                                self.tmp / name, '--kb-revision', 'test', *more)

    def command(self, *arguments):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(build.main(list(map(str, arguments))), 0)
        return json.loads(out.getvalue())

    def review(self, name='batch'):
        return json.loads((self.tmp / name / 'review.json').read_text())

    def test_whole_pdf_is_prepared_without_a_window(self):
        for count in (1, 2, 3):
            with self.subTest(pages=count):
                name = f'batch{count}'
                state = self.prepare(texts=self.TEXTS[:count], name=name)
                self.assertEqual((state['status'], state['next_action'], state['extraction_errors']), ('prepared', 'mark-batch-ready', []))
                self.assertGreater(state['span_count'], 0)
                self.assertEqual(state['pdf_windows'], [])
                self.assertEqual((state['pdf_coverage']['status'], state['pdf_coverage']['inspected']), ('COMPLETE', [[1, count]]))
                spans = json.loads((self.tmp / name / 'out/spans/paper.json.spans.json').read_text())['spans']
                self.assertEqual({page for span in spans for page in span['physical_pages']}, set(range(1, count + 1)))
                self.assertEqual([sorted(gap) for gap in self.review(name)['evidence_gaps']], [['pdf_gaps', 'source_id']])
                self.assertEqual(self.command('mark-batch-ready', '--batch', self.tmp / name)['status'], 'ready')

    def test_page_selection_and_the_variable_give_windows(self):
        state = self.prepare('--pdf-pages', '2-3', name='selected')
        self.assertEqual((state['status'], len(state['pdf_windows']), state['pdf_coverage']['deferred']), ('awaiting-pdf', 1, [[1, 1]]))
        self.conversion.assert_not_called()
        os.environ[extract.PDF_ROUTE_VARIABLE] = 'windows'
        self.assertEqual(self.prepare(name='variable')['next_action'], 'advance-batch-pdf')
        self.conversion.assert_not_called()

    def test_failed_and_partial_conversions_give_windows(self):
        failed = [[self.TEXTS[0]], dict(route='failed', error='ValueError: no page'), [self.TEXTS[2]]]
        for name, options in (('error', dict(error=RuntimeError('model absent'))), ('memory', dict(error=MemoryError('x'))),
                              ('partial', dict(pages=failed, status='partial'))):
            with self.subTest(name):
                state = self.prepare(name=name, **options)
                self.assertEqual((state['status'], state['next_action']), ('awaiting-pdf', 'advance-batch-pdf'))
                self.assertTrue(state['pdf_windows'])
                entry = json.loads((self.tmp / name / 'out/manifest.json').read_text())['files'][0]
                self.assertEqual(entry['conversion']['status'], 'partial' if name == 'partial' else 'failed')

    def test_a_document_without_text_names_the_cause_and_the_next_batch(self):
        pages = [dict(route='ocr', ocr_state='short', ocr_confidence=10.0, texts=[]) for _ in self.TEXTS]
        state = self.prepare(pages=pages)
        self.assertEqual((state['status'], state['pdf_coverage']['status'], state['extraction_status'], state['next_action']),
                         ('prepared', 'COMPLETE', 'unavailable', 'prepare-batch'))
        self.assertIn('--pdf-pages 1-3', state['extraction_errors'][-1]['reason'])
        with self.assertRaisesRegex(ValueError, 'gave no text'):
            load_sources.mark_batch_ready(self.tmp / 'batch')
        self.assertEqual(self.prepare('--pdf-pages', '1-3', name='second')['next_action'], 'advance-batch-pdf')

    def test_a_page_with_lost_text_goes_to_the_review(self):
        state = self.prepare(pages=[['The pump delivers litres per minute.'], [self.TEXTS[1]], [self.TEXTS[2]]])
        self.assertEqual(state['status'], 'prepared')
        (gap,), = [self.review()['evidence_gaps']]
        (page,), = [gap['pdf_gaps']['page_review']]
        self.assertEqual((page['page'], page['text_state'], page['missing_words']), (1, 'incomplete', ['40']))
        self.assertEqual(self.command('mark-batch-ready', '--batch', self.tmp / 'batch')['status'], 'ready')

    def test_a_blank_page_is_named(self):
        state = self.prepare(texts=[self.TEXTS[0], ' ', self.TEXTS[2]], pages=[[self.TEXTS[0]], [], [self.TEXTS[2]]])
        self.assertEqual((state['status'], state['pdf_coverage']['status']), ('prepared', 'COMPLETE'))
        self.assertIn([2, 2], [r for stage in state['page_stages'].values() for r in stage['pages']])

    def test_an_equal_command_gives_an_equal_state(self):
        first = self.prepare()
        self.assertEqual(self.prepare(), first)
        self.assertEqual(len(self.review()['evidence_gaps']), 1)

    def test_a_registered_document_of_a_pdf_is_prepared(self):
        self.prepare(name='first')
        shutil.copyfile(self.tmp / 'first/out/docling/paper.json', self.tmp / 'paper.docling.json')
        state = self.prepare(name='registered', row=dict(extraction='paper.docling.json'))
        self.conversion.assert_not_called()
        self.assertEqual((state['status'], state['pdf_coverage']['status']), ('prepared', 'COMPLETE'))
        self.assertEqual(self.command('mark-batch-ready', '--batch', self.tmp / 'registered')['status'], 'ready')


@unittest.skipUnless(models_present() and convert.tesseract(), 'needs the local layout and table models and Tesseract')
class WithModels(unittest.TestCase):
    """One process converts all files of the class, with one load of the models."""
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.tmp = Path(folder.name)
        make_pdf(cls.tmp / 'text.pdf', [(612, 792, 'The pump shall deliver at least 40 litres per minute.'),
                                        (612, 792, 'The operator closes the inlet valve before maintenance.')])
        import pypdfium2
        with pypdfium2.PdfDocument(cls.tmp / 'text.pdf') as pdf:
            images = [pdf[n].render(scale=200 / 72).to_pil().convert('RGB') for n in (0, 1)]
        images[0].save(cls.tmp / 'scan.pdf', save_all=True, append_images=images[1:], resolution=200)
        images[0].save(cls.tmp / 'image.png')
        (cls.tmp / 'broken.pdf').write_bytes(b'%PDF-1.4\nno object')
        rows = [dict(id=name, path=file, language=language) for name, file, language in (
            ('text', 'text.pdf', 'en'), ('broken', 'broken.pdf', 'en'), ('scan', 'scan.pdf', 'en'), ('image', 'image.png', 'en'))]
        (cls.tmp / 'sources.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in rows))
        cls.runs = []
        for name in ('one', 'two'):
            subprocess.run([sys.executable, '-B', str(ROOT / 'kb/docling_convert.py'), '--source-list',
                            str(cls.tmp / 'sources.jsonl'), '--out', str(cls.tmp / name)], capture_output=True, timeout=600)
            cls.runs.append([json.loads(line) for line in
                             (cls.tmp / name / 'logs/docling-convert.jsonl').read_text().splitlines()])

    def read(self, name, run='one'):
        return json.loads((self.tmp / run / 'docling' / name).read_text())

    def test_one_load_and_equal_documents_in_two_processes(self):
        for run in self.runs:
            self.assertEqual([r['event'] for r in run].count('load'), 1)
        digests = [{r['source_id']: r['docling_sha256'] for r in run if r['event'] == 'converted'} for run in self.runs]
        self.assertEqual(set(digests[0]), {'text', 'scan', 'image'})
        self.assertEqual(*digests)

    def test_a_broken_pdf_stops_no_other_source(self):
        self.assertEqual([r['source_id'] for r in self.runs[0] if r['event'] == 'error'], ['broken'])
        self.assertFalse((self.tmp / 'one/docling/broken.json').exists())

    def test_routes_boxes_and_confidence(self):
        self.assertEqual([p['route'] for p in self.read('text.run.json')['pages']], ['text', 'text'])
        run, scan = self.read('scan.run.json'), self.read('scan.json')
        self.assertEqual([(p['route'], p['ocr_state']) for p in run['pages']], [('ocr', 'read')] * 2)
        item = next(t for t in scan['texts'] if 'operator closes' in t['text'])
        self.assertEqual(item['prov'][0]['page_no'], 2)
        self.assertEqual((item['meta']['ocr__engine'], item['meta']['ocr__languages']), ('tesseract', 'eng'))
        self.assertGreater(item['meta']['ocr__confidence'], 70)
        line = json.loads((self.tmp / 'one/ocr/scan.lines.jsonl').read_text().splitlines()[0])
        self.assertTrue(0 < line['bbox'][0] < line['bbox'][2] < 612 and 0 < line['bbox'][1] < line['bbox'][3] < 792)

    def test_document_loads_with_the_library(self):
        from docling_core.types.doc import DoclingDocument
        for name in ('text', 'scan', 'image'):
            document = DoclingDocument.load_from_json(self.tmp / f'one/docling/{name}.json')
            self.assertEqual(document.name, name)
            self.assertEqual(document.origin.binary_hash, int(self.read(f'{name}.run.json')['source_sha256'][:16], 16))

    def test_absent_ocr_language_is_a_note_and_the_page_keeps_its_text(self):
        folder = self.tmp / 'tessdata'
        folder.mkdir()
        for name in ('eng.traineddata', 'osd.traineddata', 'configs', 'tessconfigs'):
            os.symlink(Path(convert.tesseract()['folder']) / name, folder / name)
        (self.tmp / 'ja.jsonl').write_text(json.dumps(dict(id='ja', path='image.png', language='ja')) + '\n')
        subprocess.run([sys.executable, '-B', str(ROOT / 'kb/docling_convert.py'), '--source-list', str(self.tmp / 'ja.jsonl'),
                        '--out', str(self.tmp / 'ja')], capture_output=True, timeout=600,
                       env={**os.environ, 'TESSDATA_PREFIX': str(folder)})
        run = self.read('ja.run.json', 'ja')
        self.assertEqual((run['ocr_languages'], run['notes']), (['eng'], ['OCR language data absent: jpn; used: eng']))
        self.assertIn('pump', self.read('ja.json', 'ja')['texts'][0]['text'])

    def test_extract_command_uses_the_conversion_and_opens_no_window(self):
        (self.tmp / 'pdf.jsonl').write_text(json.dumps(dict(id='text', path='text.pdf', language='en')) + '\n')
        out = self.tmp / 'extract'
        command = [sys.executable, '-B', str(ROOT / 'kb/extract.py')]
        done = subprocess.run([*command, 'extract', '--source-list', str(self.tmp / 'pdf.jsonl'), '--out', str(out),
                               '--extractions', str(self.tmp / 'copies'), '--pdf-route', 'docling'],
                              capture_output=True, text=True, timeout=600)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        entry = extract.read_manifest(out)['files'][0]
        self.assertEqual((entry['docling'], entry['conversion']['status']), ('docling/text.json', 'complete'))
        self.assertEqual(extract.sha256_file(self.tmp / 'copies/text.json'), entry['docling_sha256'])
        self.assertEqual(extract.plan(out), {'text': 0})
        self.assertEqual(extract.next_windows(out), [])
        self.assertEqual(extract.stitch(out, 'text')['outputs'], [])
        self.assertIsNone(extract.recovery_input(out, 'text'))
        self.assertEqual(extract.assemble(out, 'text'), entry['pdf_gaps'])
        with mock.patch.object(convert, 'convert_file', side_effect=AssertionError('second conversion')):
            again = extract.main(self.tmp / 'pdf.jsonl', out, pdf_route='docling')
        self.assertEqual(again['kept'], ['text'])


if __name__ == '__main__':
    unittest.main()
