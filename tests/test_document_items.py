import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'kb'), str(ROOT / 'tests')]
import docling_convert
import document_items as items
from test_extract import make_pdf


def text(value, page=1, top=100, label='text', **more):
    return dict(label=label, text=value, children=[], prov=[dict(
        page_no=page, bbox=dict(l=50, t=top, r=300, b=top + 10, coord_origin='TOPLEFT'), charspan=[0, len(value)])], **more)


def table(rows, page=1, top=200, **more):
    cells = [dict(text=value, start_row_offset_idx=r, start_col_offset_idx=c) for r, row in enumerate(rows)
             for c, value in enumerate(row) if value is not None]
    return dict(text('', page, top, 'table'), data=dict(table_cells=cells), captions=[], **more)


def document(texts, tables=(), pictures=(), pages=1, order=None):
    lists = dict(texts=list(texts), tables=[dict(value) for value in tables], pictures=list(pictures), groups=[])
    order = order or [f'#/{name}/{n}' for name in ('texts', 'tables', 'pictures') for n in range(len(lists[name]))]
    return dict(lists, body=dict(children=[{'$ref': ref} for ref in order]),
                pages={str(n): dict(size=dict(width=600, height=800)) for n in range(1, pages + 1)})


def record(pages=1, **more):
    return dict(source_id='S', docling_sha256='d' * 64, lines_sha256=None,
                pages=[dict(page=n, route='text', error=None, **more) for n in range(1, pages + 1)])


def found(texts, outline=(), second=None, pages=9):
    parts = items.page_parts(document(texts, pages=pages))
    return [(row['number'], row['title'], row['level'], row['method']) for row in items.headings(parts, second or {}, outline)]


class Words(unittest.TestCase):
    def test_divided_words_count_as_present(self):
        self.assertEqual(items.missing_words('the maintenance of pumps', 'the mainte- nance of pumps'), (1.0, []))
        self.assertEqual(items.missing_words('main tenance', 'maintenance'), (1.0, []))

    def test_absent_words_keep_their_order_and_count(self):
        share, absent = items.missing_words('a pump', 'a red pump and a pump')
        self.assertEqual((share, sorted(absent)), (round(2 / 6, 4), ['a', 'and', 'pump', 'red']))

    def test_boundaries(self):
        self.assertEqual(items.missing_words('text', ''), (None, []))
        self.assertEqual(items.missing_words('', 'one two'), (0.0, ['one', 'two']))
        self.assertEqual(items.missing_words('ﬁne ＡＢ', 'fine ab'), (1.0, []))
        self.assertEqual(items.missing_words('日本語', '日 本 語 文'), (.75, ['文']))

    def test_absent_lines(self):
        second = 'The pump runs.\nThe valve opens at once.\nx'
        self.assertEqual(items.absent_lines(second, ['valve', 'opens', 'at', 'once']), ['The valve opens at once.'])
        self.assertEqual(items.absent_lines(second, ['x']), [])


class ReadingLanguage(unittest.TestCase):
    def test_an_image_page_names_the_language_of_its_reading(self):
        run = record(2)
        run['pages'][0].update(route='ocr', ocr_state='read', ocr_confidence=90.0)
        texts = document([text('Tekst strony po polsku', 1), text('Text of the layer', 2)], pages=2)
        for more, expected in (
                (dict(ocr_languages=['eng'], ocr_language_absent='pol'), ('eng', 'pol')),
                (dict(ocr_languages=['eng'], notes=['OCR language data absent: pol; used: eng']), ('eng', 'pol')),
                (dict(ocr_languages=['eng'], notes=[]), ('eng', None)), ({}, (None, None))):
            lines = items.lines_of(dict(run, **more), texts, {})
            self.assertEqual((lines[1].get('ocr_language'), lines[1].get('ocr_language_absent')), expected)
            self.assertEqual('ocr_language' in lines[1], bool(more))
            self.assertNotIn('ocr_language', lines[2])


class Units(unittest.TestCase):
    def test_number_before_the_unit(self):
        for value, start in (('Flow 40 I/min now', 8), ('40I/h', 2), ('Flow\t2,5\tI/s', 9)):
            unit = value[start:].split()[0]
            self.assertEqual(items.unit_candidates(value), [dict(printed=unit, candidate='l' + unit[1:], start=start)])
        self.assertEqual(len(items.unit_candidates('40 I/min and 6 I/min')), 2)

    def test_other_text_gives_no_candidate(self):
        for value in ('40 l/min', 'the I/O port 3 I/O', 'class I/II', '3 I/hour', 'type I/s', '40 I/min2', ''):
            self.assertEqual(items.unit_candidates(value), [], value)

    def test_a_page_with_a_text_layer_gives_no_candidate(self):
        lines = items.lines_of(record(), document([text('Flow 40 I/min')]), {})
        self.assertNotIn('unit_candidates', lines[1])


class Pages(unittest.TestCase):
    def test_an_item_on_two_pages_gives_each_page_its_part(self):
        item = text('First part. Second part.')
        item['prov'] = [dict(item['prov'][0], charspan=[0, 11]), dict(item['prov'][0], page_no=2, charspan=[12, 24])]
        parts = items.page_parts(document([item], pages=2))
        self.assertEqual([items.page_text(parts[page]) for page in (1, 2)], ['First part.', 'Second part.'])

    def test_marker_table_rows_and_caption_above(self):
        body = document([text('Table 1. Limits', top=180, label='caption'), text('step', marker='1.', label='list_item', top=20)],
                        [table([['Name', 'Value'], ['Flow', '40 l/min']])], order=['#/texts/1', '#/tables/0'])
        body['tables'][0]['children'] = [{'$ref': '#/texts/0'}]
        self.assertEqual(items.page_text(items.page_parts(body)[1]), '1. step\nTable 1. Limits\nName\tValue\nFlow\t40 l/min')

    def test_box_from_the_bottom_left(self):
        item = text('a')
        item['prov'][0]['bbox'] = dict(l=1.04, t=700, r=2, b=690, coord_origin='BOTTOMLEFT')
        self.assertEqual(items.page_parts(document([item]))[1][0][3], dict(l=1.0, t=100, r=2, b=110, coord_origin='TOPLEFT'))

    def test_a_page_without_items_and_a_failed_page_keep_the_second_reading(self):
        run = record(2)
        run['pages'][1].update(error='ValueError: x', route='failed', second_text='The valve opens.')
        with mock.patch.object(items, 'pdf_texts', return_value={1: 'The pump runs.'}):
            lines = items.lines_of(run, document([], pages=2), {}, 'a.pdf')
        self.assertEqual([lines[n]['text'] for n in (1, 2)], ['The pump runs.', 'The valve opens.'])
        self.assertEqual([lines[n]['text_state'] for n in (1, 2)], ['incomplete'] * 2)
        self.assertEqual(lines[2]['error'], 'ValueError: x')

    def test_ocr_lines_are_the_second_reading(self):
        run = record(ocr_state='low_confidence', ocr_confidence=51.0)
        run['pages'][0]['route'] = 'ocr'
        lines = items.lines_of(run, document([text('The pump runs.')]), {1: [dict(text='The pump runs.'), dict(text='The lost line here')]})
        self.assertEqual((lines[1]['text'], lines[1]['added_lines']), ('The pump runs.\nThe lost line here', ['The lost line here']))
        self.assertEqual((lines[1]['ocr_state'], lines[1]['ocr_confidence'], lines[1]['read_by']), ('low_confidence', 51.0, 'ocr'))


class Headings(unittest.TestCase):
    def test_paragraphs_fill_the_sequence_of_the_headers(self):
        self.assertEqual(found([text('1. Purpose', label='section_header'), text('2. Scope. This part names the pumps' + ' and the valves' * 8 + '.', 2),
                                text('3. Terms: the list of the terms' + ' and the units' * 8 + '.', 2), text('4. Use', 3, label='section_header')]),
                         [('1', 'Purpose', 1, 'header'), ('2', 'Scope', 1, 'number_sequence'), ('3', 'Terms', 1, 'number_sequence'),
                          ('4', 'Use', 1, 'header')])

    def test_a_list_without_a_header_gives_no_heading(self):
        self.assertEqual(found([text('1. Open the valve'), text('2. Close the valve')]), [])

    def test_a_reference_list_gives_no_heading(self):
        self.assertEqual(found([text('5 Results', label='section_header'), text('References', 2, label='section_header'),
                                text('6. Author One. A title.', 2), text('7. Author Two. A title.', 2)]),
                         [('5', 'Results', 1, 'header'), (None, 'References', 1, 'header')])

    def test_header_without_number_has_no_level_and_a_lost_number_comes_back(self):
        texts = [text('Notes', label='section_header'), text('Safety rules', 2, label='section_header')]
        self.assertEqual(found(texts, second={2: ' 9.  Safety   rules\nText'}),
                         [(None, 'Notes', None, 'header'), ('9', 'Safety rules', 1, 'header')])

    def test_outline_gives_the_level_and_joins_a_divided_title(self):
        outline = [dict(title='1 Pump rules', level=1, page=1), dict(title='Annex on valves', level=2, page=2),
                   dict(title='Absent title', level=1, page=2)]
        self.assertEqual(found([text('1 Pump'), text('rules'), text('Annex on valves', 2)], outline),
                         [('1', 'Pump rules', 1, 'outline'), (None, 'Absent title', 1, 'outline_only'),
                          (None, 'Annex on valves', 2, 'outline')])

    def test_page_header_and_measure_give_no_heading(self):
        self.assertEqual(found([text('1. Pump rules', label='page_header'), text('12.5 bar')]), [])


class Captions(unittest.TestCase):
    def rows(self, body):
        return [(r['kind'], r['number'], r['ref'], r['method']) for r in items.captions(body, items.page_parts(body))]

    def test_link_of_docling_then_the_nearest_caption(self):
        body = document([text('Table 1. Limits', top=180), text('Table 2: Speeds', top=380), text('Table 9 shows the limits.', top=395)],
                        [table([['a']], top=200), table([['b']], top=400)])
        body['tables'][0]['captions'] = [{'$ref': '#/texts/0'}]
        self.assertEqual(self.rows(body), [('table', '1', '#/tables/0', 'docling_caption'), ('table', '2', '#/tables/1', 'nearest_caption')])

    def test_a_figure_takes_the_caption_below_it(self):
        body = document([text('Figure 1. Above', top=80), text('Figure 2. Below', top=120)], pictures=[text('', top=100, label='picture')])
        self.assertIn(('figure', '2', '#/pictures/0', 'nearest_caption'), self.rows(body))
        self.assertIn(('figure', '1', '#/texts/0', 'caption_only'), self.rows(body))

    def test_an_object_without_a_caption_stays(self):
        self.assertEqual(self.rows(document([], [table([['a']])])), [('table', None, '#/tables/0', 'no_caption')])


class Items(unittest.TestCase):
    def test_reference_entries_formulas_and_parents(self):
        body = document([text('2 Method', label='section_header'), text('2.1 Pump', 1, 120, 'section_header'),
                         text('p = m / a (3)', 1, 140, 'formula'), text('[1] outside', 1, 150), text('References', 2, label='section_header'),
                         text('[1] One, A. A title.\n[Two20] Two, B. A title.', 2, 120)], pages=2)
        rows, notes = items.document_items(record(2), body, items.lines_of(record(2), body, {}), outline=[])
        self.assertEqual([(r['kind'], r['number'], r['page_number']) for r in rows],
                         [('section', '2', 1), ('section', '2.1', 1), ('equation', '3', 1), ('section', None, 2),
                          ('reference', '1', 2), ('reference', 'Two20', 2)])
        self.assertEqual(rows[1]['parent_item_id'], rows[0]['item_id'])
        self.assertEqual(len({r['item_id'] for r in rows}), 6)
        self.assertEqual(notes, [])
        self.assertEqual(items.document_items(record(2), body, items.lines_of(record(2), body, {}), outline=[])[0], rows)

    def test_files_and_a_changed_pdf(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            pdf, converted = root / 'S.pdf', root / 'converted'
            make_pdf(pdf, [(612, 792, 'The pump runs.')])
            body = json.dumps(document([text('The pump runs.')]))
            docling_convert.write_atomic(converted / 'docling/S.json', body)
            run = dict(record(), key='k', status='complete', source_sha256=docling_convert.file_sha256(pdf),
                       docling_sha256=docling_convert.file_sha256(converted / 'docling/S.json'))
            docling_convert.write_atomic(converted / 'docling/S.run.json', json.dumps(run))
            (root / 'list').write_text('\n'.join(json.dumps(dict(id=i, path='S.pdf')) for i in ('S', 'other')))
            self.assertEqual(items.main(['--source-list', str(root / 'list'), '--converted', str(converted), '--out', name]), 0)
            line = json.loads((root / 'docling-pages/S.jsonl').read_text())
            self.assertEqual((line['passage_id'], line['text'], line['text_state']), ('psg:S:page-000001', 'The pump runs.', 'complete'))
            header = json.loads((root / 'items/S.docling.items.jsonl').read_text().splitlines()[0])
            self.assertEqual(header['pages'], {'psg:S:page-000001': line['sha256']})
            self.assertEqual(items.page_lines(converted, 'S', pdf)[1]['docling_sha256'], run['docling_sha256'])
            make_pdf(pdf, [(612, 792, 'Another text.')])
            self.assertIsNone(items.write_source(converted, 'S', pdf, root))
            self.assertEqual(items.page_lines(converted, 'S', pdf, docling_convert.file_sha256(pdf)), {})

    def test_document_without_pages_is_named(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root / 'a.md').write_text('# Pumps\n\nThe pump runs.\n')
            (root / 'b.txt').write_text('The pump runs.\n')
            # A title can hold a line separator that JSON leaves without an escape.
            (root / 'list').write_text('\n'.join(json.dumps(dict(id=i, path=f, title='One\u2028Two\x85'), ensure_ascii=False)
                                                 for i, f in (('A', 'a.md'), ('B', 'b.txt'))), encoding='utf-8')
            self.assertEqual(docling_convert.main(['--source-list', str(root / 'list'), '--out', str(root / 'converted')]), 0)
            self.assertEqual(items.main(['--source-list', str(root / 'list'), '--converted', str(root / 'converted'), '--out', name]), 0)
            log = [json.loads(line) for line in (root / 'logs/document-items.jsonl').read_text().splitlines()]
            self.assertEqual([(row['source_id'], 'no page numbers' in row['note']) for row in log], [('A', True), ('B', True)])
            self.assertEqual(list(root.glob('items/*')) + list(root.glob('docling-pages/*')), [])


if __name__ == '__main__':
    unittest.main()
