"""Tests of the page scripts of a knowledge base: page files, selection, duplicates, languages and the curator queue."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
from unittest import TestCase, main, mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
import detect_languages  # noqa: E402
import find_duplicates  # noqa: E402
import pdf_pages  # noqa: E402
import select_passages  # noqa: E402

LEFT = ['A widget controller is defined as', 'the part that starts each widget', 'and stops it after the last job',
        'of the day. The controller keeps', 'a list of the jobs and writes one', 'line for each job into its report',
        'file. A reader of the report sees', 'the start time and the stop time.']
RIGHT = ['The second column speaks about a', 'different subject, the storage of', 'widgets in a dry room. Each shelf',
         'holds ten widgets and one label.', 'The label names the owner of the', 'shelf and the date of the delivery',
         'so that a visitor finds the right', 'person without a long telephone call.']


def pdf_bytes(texts):
    """Return a PDF file with one page per text. ``None`` gives an empty page and ``'#'`` a page with a filled box."""
    objects, kids = [b'', b'', b'<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>'], []
    for text in texts:
        stream = (b'' if text is None else b'100 100 300 300 re f' if text == '#' else
                  b'BT /F1 12 Tf 14 TL 50 700 Td ' + b' '.join(b'(' + line.encode() + b") '" for line in text.split('\n'))
                  + b' ET')
        objects.append(b'<</Length %d>>stream\n%s\nendstream' % (len(stream), stream))
        objects.append(b'<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 3 0 R>>>>/Contents %d 0 R>>'
                       % len(objects))
        kids.append(b'%d 0 R' % len(objects))
    objects[0] = b'<</Type/Catalog/Pages 2 0 R>>'
    objects[1] = b'<</Type/Pages/Kids[%s]/Count %d>>' % (b' '.join(kids), len(kids))
    body, offsets = b'%PDF-1.4\n', []
    for number, value in enumerate(objects, 1):
        offsets.append(len(body))
        body += b'%d 0 obj\n%s\nendobj\n' % (number, value)
    table = b''.join(b'%010d 00000 n \n' % offset for offset in offsets)
    return body + b'xref\n0 %d\n0000000000 65535 f \n%strailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF' % (
        len(objects) + 1, table, len(objects) + 1, len(body))


def page(number, text, kind='body'):
    return {'page_number': number, 'text': text, 'page_kind': kind, 'sha256': pdf_pages.text_sha256(text)}


class Folder(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def source_list(self, **files):
        rows = []
        for name, (content, extra) in files.items():
            file = self.root / extra.pop('file', f'{name}.pdf')
            file.write_bytes(content)
            rows.append({'id': name, 'path': file.name, 'title': name, **extra})
        path = self.root / 'sources.jsonl'
        path.write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8')
        return path

    def run_main(self, module, *arguments):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = module.main([str(argument) for argument in arguments])
        return code, json.loads(output.getvalue())


class PdfPagesTests(Folder):
    def test_stored_page_keeps_its_text_and_missing_page_comes_from_the_file(self):
        content = pdf_bytes(['First page of the invented widget manual', 'Second page of the invented widget manual', None, '#'])
        listed = self.source_list(WIDGET=(content, {}), BROKEN=(b'no pdf', {}))
        database = self.root / 'kb.sqlite3'
        with contextlib.closing(sqlite3.connect(database)) as db, db:
            db.execute('CREATE TABLE discovery_record(source_id, page_number, content, source_sha256)')
            db.execute('INSERT INTO discovery_record VALUES(?,?,?,?)',
                       ('WIDGET', 1, 'Stored text of the first page, longer than the limit', hashlib.sha256(content).hexdigest()))
        arguments = ('--sources', listed, '--database', database, '--out', self.root, '--jobs', 1,
                     '--scan-pages', self.root / 'scan.json')
        code, counts = self.run_main(pdf_pages, *arguments)
        self.assertEqual((code, counts['written'], counts['failed'], counts['pages_added']), (1, 1, 1, 3))
        rows = select_passages.read_jsonl(self.root / 'pages/WIDGET.jsonl')
        self.assertEqual([row['page_kind'] for row in rows], ['body', 'body', 'blank', 'no_text'])
        self.assertEqual([row['in_discovery'] for row in rows], [True, False, False, False])
        self.assertTrue(rows[0]['text'].startswith('Stored text'))
        self.assertEqual(rows[1], {
            'passage_id': 'psg:WIDGET:page-000002', 'section_id': 'sec:WIDGET', 'ordinal': 2,
            'locator': 'PDF physical page 2', 'page_number': 2, 'text': 'Second page of the invented widget manual',
            'sha256': pdf_pages.text_sha256('Second page of the invented widget manual'), 'in_discovery': False,
            'page_kind': 'body', 'source_sha256': hashlib.sha256(content).hexdigest(), 'method': 'pdftotext -layout'})
        self.assertEqual([row['method'] for row in rows], ['discovery_record'] + ['pdftotext -layout'] * 3)
        meta = json.loads((self.root / 'pages/WIDGET.meta.json').read_text())
        self.assertEqual((meta['source_id'], meta['source_sha256'], meta['page_count'], meta['pages_sha256']), (
            'WIDGET', hashlib.sha256(content).hexdigest(), 4,
            hashlib.sha256((self.root / 'pages/WIDGET.jsonl').read_bytes()).hexdigest()))
        self.assertIn('pypdfium2', meta['tools'])
        self.assertEqual(json.loads((self.root / 'scan.json').read_text()), {'WIDGET': [4]})
        log = select_passages.read_jsonl(self.root / 'logs/pdf-pages.jsonl')
        self.assertEqual({(line['source_id'], line['stage']) for line in log}, {('BROKEN', 'source')})
        self.assertEqual(self.run_main(pdf_pages, *arguments)[1]['skipped'], 1)

    def test_mismatched_register_and_page_digests_keep_prior_files(self):
        for i in range(3):
            source = self.root / f'input{i}.pdf'
            source.write_bytes(pdf_bytes([f'Page {i} of the file that the reader checks.']))
            row = dict(id=f'R{i}', file=str(source), sha256=hashlib.sha256(source.read_bytes()).hexdigest())
            self.assertFalse(pdf_pages.build_source(row, None, self.root)['failed'])
            target = self.root / 'pages' / f'R{i}.jsonl'
            before = target.read_bytes()
            source.write_bytes(b'changed')
            self.assertTrue(pdf_pages.build_source(row, None, self.root, force=bool(i))['failed'])
            self.assertEqual(target.read_bytes(), before)

    def test_text_layer_replaces_a_failed_command(self):
        file = self.root / 'a.pdf'
        file.write_bytes(pdf_bytes(['A page that the text layer returns']))
        log = []
        with mock.patch.object(pdf_pages.discovery.subprocess, 'run', side_effect=OSError('no command')):
            texts = pdf_pages.read_missing(file, [1], 'pdftotext', lambda *line: log.append(line[:2]))
        self.assertEqual(texts, ({1: 'A page that the text layer returns'}, {1: 'pypdfium2 text layer'}, {}))
        self.assertEqual(log, [(1, 'range'), (1, 'page')])

    def build(self, content, source_id='CHANGE', **more):
        file = self.root / f'{source_id}.pdf'
        file.write_bytes(content)
        result = pdf_pages.build_source(dict(id=source_id, file=str(file)), None, self.root, **more)
        return result, select_passages.read_jsonl(self.root / f'pages/{source_id}.jsonl')

    def test_changed_pdf_gives_the_pages_of_the_new_file(self):
        first = ['The first edition of the widget manual, page one']
        cases = {'more': ['The second edition of the widget manual', 'Its second page names each widget', 'Its third page ends it'],
                 'equal': ['The second edition of the widget manual, page one'], 'empty': [None]}
        for name, texts in cases.items():
            with self.subTest(name):
                _, before = self.build(pdf_bytes(first), name)
                result, after = self.build(pdf_bytes(texts), name)
                self.assertEqual((result['skipped'], result['failed'], len(after)), (False, False, len(texts)))
                self.assertEqual([row['text'] for row in after], [text or '' for text in texts])
                kept, = (self.root / 'pages/earlier').glob(f'{name}.*.jsonl')
                self.assertEqual(select_passages.read_jsonl(kept), before)
                self.assertTrue(self.build(pdf_bytes(texts), name)[0]['skipped'])

    def test_text_of_another_reader_stays_and_a_missing_page_comes_back(self):
        content = pdf_bytes(['The first page of the widget manual', 'The second page of the widget manual', '#'])
        _, rows = self.build(content)
        target = self.root / 'pages/CHANGE.jsonl'
        text = 'Words that a reader took from the picture'
        rows[2].update(text=text, sha256=pdf_pages.text_sha256(text), read_by='ocr')
        target.write_text(''.join(json.dumps(row) + '\n' for row in rows))
        with mock.patch.object(pdf_pages, 'tool_versions', return_value={'pdftotext': 'another version'}):
            result, after = self.build(content)
            self.assertEqual((result['skipped'], after), (True, rows))
            target.write_text(''.join(json.dumps(row) + '\n' for row in rows[1:]))
            result, after = self.build(content)
        self.assertEqual((result['skipped'], result['added'], after), (False, 1, rows))
        rows[1]['text'] = 'Words without a digest of their own'
        target.write_text(''.join(json.dumps(row) + '\n' for row in rows))
        result, after = self.build(content)
        self.assertEqual((result['failed'], after), (True, rows))

    def test_page_file_without_a_record_of_its_pdf(self):
        content = pdf_bytes(['The first page of the widget manual', 'The second page of the widget manual'])
        target = self.root / 'pages/CHANGE.jsonl'
        old = [page(1, 'An earlier text of page one'), page(2, 'An earlier text of page two')]
        pdf_pages.write_atomic(target, ''.join(json.dumps(row) + '\n' for row in old))
        result, after = self.build(content)
        self.assertEqual((result['skipped'], after), (True, old))
        self.assertEqual(json.loads((self.root / 'pages/CHANGE.meta.json').read_text())['options'], {'method': 'unknown'})
        result, after = self.build(content + b'\n')
        self.assertEqual((result['skipped'], after[0]['text']), (False, 'The first page of the widget manual'))

    def test_page_that_no_reader_reads_keeps_its_error(self):
        import pypdfium2
        with mock.patch.object(pdf_pages.discovery.subprocess, 'run', side_effect=OSError('no command')), \
                mock.patch.object(pdf_pages, 'tool_versions', return_value={}), \
                mock.patch.object(pypdfium2.PdfPage, 'get_textpage', side_effect=[RuntimeError('broken page'), mock.DEFAULT]) as read:
            read.return_value.get_text_range.return_value = 'The second page of the widget manual'
            result, rows = self.build(pdf_bytes(['The first page of the widget manual', 'The second page of the widget manual']))
        self.assertFalse(result['failed'])
        self.assertEqual([(row['text'], row.get('error'), row['method']) for row in rows], [
            ('', 'RuntimeError: broken page', 'pypdfium2 text layer'),
            ('The second page of the widget manual', None, 'pypdfium2 text layer')])

    def test_page_kinds(self):
        contents = 'Contents\n' + '\n'.join(f'{n} Chapter about widgets {"." * 20} {n * 7}' for n in range(1, 9))
        index = 'Index\n' + '\n'.join(f'widget part {n}, {n}, {n + 20}-{n + 22}' for n in range(1, 25))
        self.assertEqual(pdf_pages.classify_text(contents, 2, 100), 'contents')
        self.assertEqual(pdf_pages.classify_text(index, 99, 100), 'index')
        self.assertEqual(pdf_pages.classify_text('This page intentionally left blank', 3, 100), 'blank')
        self.assertEqual(pdf_pages.classify_text('\n'.join(LEFT), 3, 100), 'body')

    def test_reading_text_puts_the_left_column_first(self):
        lines = [f'{left:<40}{right}' for left, right in zip(LEFT * 2, RIGHT * 2)]
        text, columns = pdf_pages.reading_text('\n'.join(lines))
        self.assertEqual(columns, 2)
        self.assertIn(' '.join(LEFT), ' '.join(text.split()))
        self.assertIn(' '.join(RIGHT), ' '.join(text.split()))
        self.assertEqual(sorted(text.split()), sorted(' '.join(lines).split()))
        plain = '\n'.join(LEFT * 3)
        self.assertEqual(pdf_pages.reading_text(plain), (plain, 1))


class SelectPassagesTests(Folder):
    def test_reasons_for_each_language(self):
        texts = {'en': 'A widget is defined as a part. It shall start.', 'fr': 'Un module désigne une pièce. Il doit démarrer.',
                 'de': 'Ein Modul wird als Teil definiert. Es muss starten.', 'es': 'Se define como una pieza. Debe arrancar.',
                 'it': 'Si definisce come una parte. Deve partire.', 'pt': 'Define-se como uma peça. Deve arrancar.'}
        for language, text in texts.items():
            with self.subTest(language=language):
                passages, _ = select_passages.select([page(1, text)], language)
                self.assertLessEqual({'definition', 'requirement'}, set(passages[0]['reasons']))

    def test_headers_and_page_kinds_stay_out(self):
        rows = [page(n, f'Widget manual   edition 4\nThe widget must start job {"abcdefgh"[n]}.\nPage {n}') for n in range(1, 6)]
        rows += [page(6, 'Contents', 'contents'), page(7, '', 'blank'), page(8, 'plain words only')]
        passages, dropped = select_passages.select(rows)
        self.assertEqual(passages[0]['text'], 'The widget must start job b.')
        self.assertEqual(passages[0]['sha256'], rows[0]['sha256'])
        self.assertEqual(dropped, {'contents': [6], 'blank': [7], 'no_mark': [8]})

    def test_limit_keeps_the_best_pages_and_names_the_others(self):
        filler = ' plain words' * 20
        rows = [page(1, 'It should run.' + filler), page(2, 'A job is defined as a task. It means the work.' + filler),
                page(3, 'It should stop.' + filler)]
        passages, dropped = select_passages.select(rows, limit=300)
        self.assertEqual([passage['page_number'] for passage in passages], [2])
        self.assertEqual(dropped['limit'], [1, 3])

    def test_heading_at_the_end_selects_the_next_page(self):
        rows = [page(1, 'one line\ntwo lines\nthree lines\n4.2 Widget Storage'), page(2, 'Dry rooms keep the parts.')]
        passages, _ = select_passages.select(rows)
        self.assertIn('after_heading', passages[1]['reasons'])

    def test_glossary_and_source_terms(self):
        rows = [page(1, 'Glossary\nWidget: a part\nShelf: a place\nLabel: a name'), page(2, 'gizmo ' * 9), page(3, 'common ' * 9)]
        passages, _ = select_passages.select(rows, frequency={'gizmo': 1, 'common': 50}, sources=50)
        reasons = {passage['page_number']: passage['reasons'] for passage in passages}
        self.assertIn('glossary', reasons[1])
        self.assertIn('source_terms', reasons[2])
        self.assertNotIn(3, reasons)

    def test_glossary_with_a_full_stop_after_the_term_comes_first(self):
        entries = 'Fault. The manifestation of an error.\nFailure. The behavior of a system.\nTest Suite. A set of tests.\n'
        rows = [page(1, 'The team shall record each test. ' * 8), page(2, 'Appendix A. Definitions\n' + entries),
                page(3, entries * 2)]
        passages, _ = select_passages.select(rows, 'en', limit=len(entries) * 3 + 60)
        self.assertEqual([p['page_number'] for p in passages], [2, 3])

    def test_language_without_patterns_keeps_its_pages(self):
        passages, _ = select_passages.select([page(1, 'слово ' * 40)], 'ru')
        self.assertIn('language_without_patterns', passages[0]['reasons'])

    def test_pack_follows_ranks_and_limits(self):
        sizes = {'a': 5, 'b': 5, 'c': 5, 'd': 1}
        self.assertEqual(select_passages.pack(sizes, {'a': 2, 'b': 1, 'c': 1, 'd': 3}, 3, 10), [['b', 'c'], ['a', 'd']])
        self.assertEqual(select_passages.pack(sizes, dict.fromkeys(sizes, 1), 1, 100), [['a'], ['b'], ['c'], ['d']])

    def test_commands_write_selection_and_queue(self):
        listed = self.source_list(A=(b'', {'title': 'Widget testing'}), B=(b'', {'title': 'Widget standard'}),
                                  COPY=(b'', {}), EMPTY=(b'', {}))
        for source_id in ('A', 'B', 'COPY'):
            pdf_pages.write_atomic(self.root / f'pages/{source_id}.jsonl', json.dumps(page(1, 'The widget must start.')) + '\n')
        pdf_pages.write_atomic(self.root / 'pages/EMPTY.jsonl', json.dumps(page(1, '', 'no_text')) + '\n')
        (self.root / 'duplicates.json').write_text(json.dumps({'same_file': [{'keep': 'A', 'skip': ['COPY']}]}))
        (self.root / 'order.json').write_text(json.dumps([{'name': 'standards', 'rank': 0, 'pattern': 'standard'},
                                                          {'name': 'testing', 'rank': 1, 'pattern': 'testing'}]))
        shared = ('--sources', listed, '--duplicates', self.root / 'duplicates.json')
        code, counts = self.run_main(select_passages, 'select', *shared, '--pages', self.root / 'pages',
                                     '--out', self.root / 'selection', '--jobs', 1)
        self.assertEqual((code, counts['sources'], counts['sources_with_text']), (0, 3, 2))
        queue = ('queue', *shared, '--selection', self.root / 'selection', '--out', self.root / 'queue',
                 '--order', self.root / 'order.json')
        self.assertEqual(self.run_main(select_passages, *queue, '--max-sources', 1, '--max-files', 1)[0], 1)
        self.assertFalse((self.root / 'queue').exists())
        self.assertEqual(self.run_main(select_passages, *queue)[1]['files'], 1)
        self.assertEqual(json.loads((self.root / 'queue/0000.json').read_text()), ['B', 'A'])


class DuplicatesTests(TestCase):
    def test_same_file_prefers_the_used_source_and_same_title_skips_nothing(self):
        rows = [{'id': source_id, 'digest': digest, 'title': title} for source_id, digest, title in (
            ('A', '1', 'Widget Guide'), ('B', '1', 'Other name'), ('C', '2', 'Widget guide (copy)'), ('D', '3', 'Widget guide'))]
        text = ' '.join(LEFT + RIGHT)
        texts = {'A': [text], 'B': [text], 'C': [text], 'D': ['another text with other words in each place']}
        result = find_duplicates.find(rows, {'B'}, texts.get)
        self.assertEqual(result['same_file'], [{'sha256': '1', 'keep': 'B', 'skip': ['A']}])
        self.assertEqual(result['same_title'], [])
        result = find_duplicates.find(rows, set(), texts.get)
        self.assertEqual(result['same_file'], [{'sha256': '1', 'keep': 'A', 'skip': ['B']}])
        self.assertEqual(result['same_title'], [{'title': 'widget guide', 'keep': 'A', 'others': ['C'], 'similarity': 1.0}])


class LanguageTests(Folder):
    def test_detection(self):
        cases = {'en': 'The widget is a part of the machine and it starts with the first job of the day in that room. ',
                 'fr': 'Le module est une partie de la machine et il démarre avec la première tâche du jour dans les salles. ',
                 'de': 'Das Modul ist ein Teil der Maschine und es startet mit der ersten Aufgabe des Tages in dem Raum. ',
                 'pt': 'O módulo é uma parte da máquina e não para com a primeira tarefa do dia, que está em uma das salas. ',
                 'ja': 'この部品は機械の一部であり、最初の作業とともに起動する。' * 3}
        for language, text in cases.items():
            with self.subTest(language=language):
                self.assertEqual(detect_languages.detect(text * 3)[0], language)
        self.assertEqual(detect_languages.detect('42 17'), ('', 'none', 0.0))
        self.assertEqual(detect_languages.detect('Berlin Paris Madrid Lisbon Vienna ' * 30)[0], '')

    def test_command_reports_undeclared_sources_only(self):
        listed = self.source_list(A=(b'', {}), B=(b'', {'language': 'en'}))
        before = listed.read_bytes()
        pdf_pages.write_atomic(self.root / 'pages/A.jsonl', json.dumps(page(1, 'The part is in the room and it is on. ' * 5)) + '\n')
        code, _ = self.run_main(detect_languages, '--sources', listed, '--pages', self.root / 'pages', '--out', self.root / 'l.json')
        rows = json.loads((self.root / 'l.json').read_text())
        self.assertEqual((code, [(row['source_id'], row['language'], row['method']) for row in rows]), (0, [('A', 'en', 'stopwords')]))
        self.assertEqual(listed.read_bytes(), before)


if __name__ == '__main__':
    main()
