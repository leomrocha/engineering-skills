"""Check the figure search, the PNG files, the description check and the media rows of kb/figures.py."""
import contextlib
from datetime import datetime
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))

import figures
from media_reference import add_reference, normalize


def pdf(pages, rotate=0):
    """A small PDF: each page is a content stream; /F is Helvetica and /I is a 2 x 2 picture."""
    objects = [b'<< /Type /Catalog /Pages 2 0 R >>',
               ('<< /Type /Pages /Count %d /Kids [%s] >>' % (
                   len(pages), ' '.join(f'{5 + 2 * i} 0 R' for i in range(len(pages))))).encode(),
               b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
               b'<< /Type /XObject /Subtype /Image /Width 2 /Height 2 /ColorSpace /DeviceRGB /BitsPerComponent 8 '
               b'/Length 12 >>\nstream\n' + bytes([255, 0, 0, 0, 255, 0, 0, 0, 255, 9, 9, 9]) + b'\nendstream']
    for content in pages:
        number = len(objects) + 1
        objects.append((f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] /Rotate {rotate} /Contents {number + 1} 0 R '
                        '/Resources << /Font << /F 3 0 R >> /XObject << /I 4 0 R >> >> >>').encode())
        data = content.encode('latin-1')
        objects.append(b'<< /Length %d >>\nstream\n' % len(data) + data + b'\nendstream')
    out, places = b'%PDF-1.4\n', []
    for number, body in enumerate(objects, 1):
        places.append(len(out))
        out += b'%d 0 obj\n' % number + body + b'\nendobj\n'
    start = len(out)
    out += b'xref\n0 %d\n0000000000 65535 f \n' % (len(objects) + 1)
    out += b''.join(b'%010d 00000 n \n' % place for place in places)
    return out + b'trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF' % (len(objects) + 1, start)


def text(x, y, value, size=10):
    return f'BT /F {size} Tf {x} {y} Td ({value}) Tj ET\n'


def paragraph(top, lines=4):
    line = 'The invented paragraph has words that fill the whole width of the text column of this page.'
    return ''.join(text(80, top - 13 * i, line) for i in range(lines))


DRAWING = '200 500 100 60 re S 350 500 100 60 re S 300 530 m 350 530 l S 340 535 m 350 530 l 340 525 l S\n'
PICTURE = 'q 300 0 0 200 150 300 cm /I Do Q\n'
LOGO = 'q 60 0 0 60 20 730 cm /I Do Q\n'

PAGES = [
    paragraph(700) + DRAWING + text(210, 530, 'Pump') + text(360, 530, 'Valve') + text(200, 480, 'Figure 1: Flow of a pump')
    + paragraph(440),
    paragraph(700, 3) + text(80, 661, 'and the parts of') + text(80, 648, 'Figure 1 shows the flow.') + paragraph(600),
    PICTURE + text(150, 285, 'Figure 2. Measured result') + paragraph(250),
    'q 600 0 0 800 0 0 cm /I Do Q\n',
    text(80, 700, 'Figure 3: Listing of the rule') + text(80, 680, 'if open then') + text(100, 660, 'close')
    + text(80, 560, 'end') + paragraph(530),
    text(80, 700, 'Figure 1: Flow of a pump ........ 1') + text(80, 685, 'Figure 2. Measured result ....... 3')
    + text(80, 670, 'Figure 3: Listing of the rule ..... 5'),
    'q 300 0 0 200 150 300 cm /I Do Q\n',
]


class Fixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.out = self.root / 'out'
        (self.root / 'a.pdf').write_bytes(pdf(PAGES))
        (self.root / 'b.pdf').write_bytes(pdf(PAGES))
        (self.root / 'broken.pdf').write_bytes(b'no PDF file')
        entry = {'title': 'Pump guide', 'publisher': 'Example Institute', 'edition': '1',
                 'url': 'https://example.org/pump', 'download_url': 'https://example.org/pump.pdf', 'language': 'en'}
        rows = [{**entry, 'id': 'PUMP', 'path': 'a.pdf', 'licence': 'CC BY 4.0'},
                {**entry, 'id': 'PUMP-COPY', 'path': 'b.pdf', 'licence': 'not stated'},
                {**entry, 'id': 'BROKEN', 'path': 'broken.pdf', 'licence': 'not stated'},
                {**entry, 'id': 'PAGE', 'path': 'page.html', 'licence': 'not stated'}]
        self.list = self.root / 'sources.jsonl'
        self.list.write_text(''.join(json.dumps(row) + '\n' for row in rows))

    def run_command(self, name, *more):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            figures.main([name, '--sources', str(self.list), '--out', str(self.out), *map(str, more)])
        return json.loads(stream.getvalue())

    def found(self):
        return json.loads((self.out / 'found/PUMP.json').read_text())

    def description(self, figure, **more):
        name = figure['name']
        png = self.out / f'png/PUMP/{name}.png'
        return {'figure_id': figure['figure_id'], 'source_sha256': self.found()['source_sha256'],
                'image_sha256': figures.digest(png) if png.exists() else None, 'kind': 'diagram', 'description': 'A pump feeds a valve.',
                'visible_text': ['Pump', 'Valve'], 'elements': ['Pump'],
                'relations': [{'from': 'Pump', 'to': 'Valve', 'label': ''}], 'data_points': [], 'entity_ids': [],
                'unreadable': [], 'useful': True, 'language': 'en', 'created_by': 'reader',
                'created_at': '2026-01-01T00:00:00Z', **more}, self.out / f'json/PUMP/{name}.json'


class FigureTests(Fixture):
    def test_partial_run_keeps_other_sources_and_rejects_mismatched_identity(self):
        self.run_command('find', '--workers', 1)
        for name in ('FIRST', 'SECOND', 'THIRD'):
            figures.write_lines(self.out / 'refs' / (name + '.media.jsonl'), [dict(record_id=name)])
            figures.write_json(self.out / 'imported' / (name + '.json'), [])
        self.run_command('refs')
        windows = self.root / 'windows.json'
        windows.write_text('[]')
        self.run_command('import', '--windows', windows, '--root', self.root)
        for name in ('FIRST', 'SECOND', 'THIRD'):
            self.assertEqual(figures.read_lines(self.out / 'refs' / (name + '.media.jsonl')), [dict(record_id=name)])
            self.assertTrue((self.out / 'imported' / (name + '.json')).exists())
        self.run_command('render', '--workers', 1)
        first = self.found()['figures'][0]
        for field in ('source_sha256','image_sha256','edition_id','region'):
            value, path = self.description(first, **{field: 'wrong'})
            figures.write_json(path, value)
            self.assertGreater(self.run_command('check', '--fill')['blocking_errors'], 0)

    def test_find_render_check_and_refs(self):
        result = self.run_command('find', '--workers', 2)
        self.assertEqual((result['sources'], result['pages'], result['duplicates']), (1, 7, 1))
        self.assertEqual([row['source_id'] for row in figures.read_lines(self.out / 'errors.jsonl')], ['BROKEN'])
        self.assertEqual(figures.read_lines(self.out / 'duplicates.jsonl'),
                         [{'source_id': 'PUMP-COPY', 'same_file_as': 'PUMP'}])
        self.assertEqual(figures.read_lines(self.out / 'scans.jsonl'), [{'source_id': 'PUMP', 'page_number': 4}])

        rows = {(row['page_number'], row['figure_label']): row for row in self.found()['figures']}
        self.assertEqual(set(rows), {(1, 'Figure 1'), (3, 'Figure 2'), (5, 'Figure 3'), (7, '')})
        first = rows[1, 'Figure 1']
        self.assertEqual((first['figure_id'], first['caption'], first['region_method'], first['mentioned_on_pages']),
                         ('fig:PUMP:p000001-f01', 'Figure 1: Flow of a pump', 'drawing', [2]))
        region = first['region']
        self.assertLessEqual(region['x'], 200)
        self.assertLessEqual(region['y'], 240)                     # the drawing ends at y=560 of 800 from the bottom
        self.assertGreaterEqual(region['x'] + region['width'], 450)
        self.assertGreaterEqual(region['y'] + region['height'], 300)
        self.assertLess(region['height'], 100)                     # no running text
        self.assertEqual(rows[3, 'Figure 2']['region_method'], 'image')
        self.assertEqual(rows[5, 'Figure 3']['region_method'], 'area_below_caption')

        self.assertEqual(self.run_command('render', '--workers', 1)['images'], 4)
        png = self.out / 'png/PUMP/p000001-f01.png'
        stamp = png.stat().st_mtime_ns
        self.run_command('render', '--workers', 1)                 # a restart keeps the finished files
        self.assertEqual(png.stat().st_mtime_ns, stamp)

        for figure, more in ((first, {'entity_ids': ['ex:unknown']}), (rows[3, 'Figure 2'], {'kind': 'poem'})):
            value, path = self.description(figure, **more)
            figures.write_json(path, value)
        broken = self.out / 'json/PUMP/p000005-f01.json'
        broken.write_text('{')
        entities = self.root / 'entities.jsonl'
        entities.write_text('{"entity_id": "ex:Pump"}\n')
        result = self.run_command('check', '--fill', '--entities', entities)
        self.assertEqual((result['files'], result['valid'], result['blocking_errors'], result['field_errors']), (3, 1, 2, 1))
        filled = json.loads((self.out / 'json/PUMP/p000001-f01.json').read_text())
        self.assertEqual(filled['passage_id'], 'psg:PUMP:page-000001')
        self.assertEqual(filled['image_sha256'], figures.digest(png))
        states = {row['figure_id']: row['state'] for row in figures.read_lines(self.out / 'index.jsonl')}
        self.assertEqual(sorted(states.values()), ['described', 'open', 'open', 'open'])
        self.assertIn('Figures: 4', (self.out / 'README.md').read_text())

        result = self.run_command('queue', '--size', 1)
        self.assertEqual(result, {'command': 'queue', 'files': 2, 'figures': 2})
        item = json.loads((self.out / 'queue/0000.json').read_text())[0]
        self.assertEqual((item['page_number'], item['caption']), (3, 'Figure 2. Measured result'))
        self.assertEqual((item['source_sha256'], item['image_sha256']), (
            figures.digest(self.root / 'a.pdf'), figures.digest(self.out / 'png/PUMP/p000003-f01.png')))
        with self.assertRaises(SystemExit):
            self.run_command('queue')

        result = self.run_command('refs')
        self.assertEqual((result['rows'], result['with_description'], result['without_text']), (3, 1, 1))
        rows = figures.read_lines(self.out / 'refs/PUMP.media.jsonl')
        self.assertEqual([s['segment_type'] for s in rows[0]['segments']], ['figure', 'caption', 'description'])
        self.assertEqual((rows[0]['license_name'], rows[0]['creator']), ('CC BY 4.0', None))
        self.assertIn('Example Institute', rows[0]['attribution'])

    def test_render_upgrades_an_output_folder_without_source_digests(self):
        self.run_command('find', '--workers', 1)
        first = self.found()['figures'][0]
        extra = {**first, 'name': 'p000001-a01', 'figure_id': 'fig:PUMP:p000001-a01', 'region_method': 'imported'}
        added = self.out / 'imported/PUMP.json'
        figures.write_json(added, [extra])                         # an earlier version wrote no source_sha256
        self.run_command('render', '--workers', 1)
        for figure in (first, extra):
            value, path = self.description(figure)
            figures.write_json(path, value)
        self.assertEqual(self.run_command('check', '--fill')['valid'], 2)
        records = self.out / 'rendered/PUMP.json'
        old = json.loads(records.read_text())
        for record in old.values():
            del record['source_sha256']
        figures.write_json(records, old)

        self.assertEqual(self.run_command('check')['valid'], 0)
        messages = {row['error'] for row in figures.read_lines(self.out / 'errors.jsonl') if row.get('field') == 'image_sha256'}
        self.assertEqual(len(messages), 1)
        self.assertIn('run render', messages.pop())
        self.run_command('render', '--workers', 1)
        self.assertEqual(self.run_command('check')['valid'], 2)

        (self.root / 'a.pdf').write_bytes(pdf(PAGES[1:]))          # another source file under the same name
        self.run_command('find', '--workers', 1)
        self.run_command('render', '--workers', 1)
        self.assertEqual(self.run_command('check')['valid'], 0)

    def test_a_later_description_keeps_the_row_that_the_database_holds(self):
        self.run_command('find', '--workers', 2)
        self.run_command('refs')
        path = self.out / 'refs/PUMP.media.jsonl'
        before = figures.read_lines(path)[0]
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript('CREATE TABLE source_statement(source_statement_id TEXT PRIMARY KEY);'
                         'CREATE TABLE src_source_passage(passage_id TEXT PRIMARY KEY);'
                         "INSERT INTO src_source_passage VALUES('psg:PUMP:page-000001');")
        db.row_factory = sqlite3.Row
        add_reference(db, before)
        value, file = self.description(self.found()['figures'][0])
        figures.write_json(file, value)
        self.run_command('find', '--workers', 2, '--force')        # a second search has a later time
        self.run_command('check', '--fill')
        self.run_command('refs')
        after = figures.read_lines(path)[0]
        self.assertTrue(add_reference(db, after)['idempotent'])
        self.assertEqual([tuple(row) for row in db.execute('SELECT segment_type FROM media_segment ORDER BY 1')],
                         [('caption',), ('description',), ('figure',)])

    def test_fill_binds_no_description_to_the_present_picture(self):
        self.run_command('find', '--workers', 1)
        self.run_command('render', '--workers', 1)
        first = self.found()['figures'][0]
        value, path = self.description(first)
        del value['source_sha256'], value['image_sha256']
        figures.write_json(path, value)
        (self.root / 'a.pdf').write_bytes(pdf(PAGES) + b'\n')      # another PDF file
        self.run_command('find', '--workers', 1)
        self.run_command('render', '--workers', 1)
        result = self.run_command('check', '--fill')
        self.assertEqual((result['valid'], result['digest_not_confirmed'], result['blocking_errors'], result['field_errors']), (1, 1, 0, 1))
        filled = json.loads(path.read_text())
        self.assertEqual((filled['source_sha256'], filled['image_sha256'], filled['page_number']), (None, None, 1))
        errors = [row for row in figures.read_lines(self.out / 'errors.jsonl') if row['stage'] == 'check']
        self.assertEqual([row['file'] for row in errors], ['json/PUMP/p000001-f01.json'])
        self.assertIn('digest not confirmed', errors[0]['error'])
        row = figures.read_lines(self.out / 'index.jsonl')[0]
        self.assertEqual((row['state'], row['digest_state']), ('described', 'not confirmed'))
        self.assertEqual(self.run_command('refs')['digest_not_confirmed'], 1)
        value, path = self.description(first, source_sha256=None, image_sha256='0' * 64)
        figures.write_json(path, value)
        self.assertEqual(self.run_command('check', '--fill')['blocking_errors'], 1)

    def test_a_description_and_a_made_label_get_no_language_of_the_source(self):
        self.list.write_text(self.list.read_text().replace('"language": "en"', '"language": "fr"'))
        self.run_command('find', '--workers', 1)
        by_page = {row['page_number']: row for row in self.found()['figures']}
        for number, more in ((1, {}), (3, {'description_language': 'en'}), (7, {})):
            value, path = self.description(by_page[number], **more)
            figures.write_json(path, value)
        self.assertEqual(self.run_command('check')['field_errors'] > 0, True)
        self.run_command('refs')
        path = self.out / 'refs/PUMP.media.jsonl'
        rows = figures.read_lines(path)
        def languages(rows):
            return {row['locator']['page_number']: {s['segment_type']: s['language'] for s in normalize(row)['segments']} for row in rows}
        self.assertEqual({k: v for k, v in languages(rows).items() if k != 5}, {
            1: dict(figure='fr', caption='fr', description=None), 3: dict(figure='fr', caption='fr', description='en'),
            7: dict(figure=None, description=None)})
        # A row of an earlier version keeps its segment; --rebuild writes the language of the description file.
        for row in rows:
            for segment in row['segments']:
                segment.pop('language', None)
        figures.write_lines(path, rows)
        self.assertEqual(self.run_command('refs')['descriptions_with_source_language'], 3)
        self.assertEqual(languages(figures.read_lines(path))[1]['description'], 'fr')
        self.run_command('refs', '--rebuild')
        self.assertEqual(languages(figures.read_lines(path))[1]['description'], None)

    def test_each_graphic_object_counts_and_a_limit_is_named(self):
        small = ''.join(f'{5 + n % 590} {5 + n // 590} .6 .6 re S\n' for n in range(31000))
        (self.root / 'a.pdf').write_bytes(pdf([small + DRAWING + text(200, 480, 'Figure 1: Flow of a pump') + paragraph(440)]))
        result = self.run_command('find', '--workers', 1)
        figure, = self.found()['figures']
        self.assertEqual((figure['region_method'], self.found()['errors'], result['figures_partial']), ('drawing', [], 0))
        result = self.run_command('find', '--workers', 1, '--force', '--max-objects', 100)
        error, = self.found()['errors']
        self.assertEqual(error['page_number'], 1)
        self.assertRegex(error['error'], r'^309\d\d graphic objects are not read \(limit --max-objects 100, 0: no limit')
        self.assertEqual({row.get('region_state') for row in self.found()['figures']}, {'partial'})
        self.assertEqual(result['figures_partial'], len(self.found()['figures']))
        self.assertEqual(self.run_command('find', '--workers', 1, '--force', '--max-objects', 0)['figures_partial'], 0)

    def test_forms_inside_forms_are_read_or_counted(self):
        from unittest import mock
        def nested(levels):
            raw = mock.MagicMock(FPDF_PAGEOBJ_FORM=5, FPDF_PAGEOBJ_PATH=2)
            raw.FPDFPageObj_GetType.side_effect = lambda item: 5 if item else 2
            raw.FPDFPage_CountObjects.return_value = raw.FPDFFormObj_CountObjects.return_value = 1
            raw.FPDFPage_GetObject.return_value = levels
            raw.FPDFFormObj_GetObject.side_effect = lambda form, index: form - 1
            raw.FS_MATRIX.side_effect = lambda: mock.Mock(a=1, b=0, c=0, d=1, e=0, f=0)
            raw.FPDFPageObj_GetBounds.return_value = False
            result = figures.read_graphics(raw, None, (1, 0, 0, 1, 0, 0), 600, 800)
            return result[1], raw.FPDFPageObj_GetBounds.call_count
        self.assertEqual((nested(8), nested(figures.MAX_DEPTH + 1)), ((0, 1), (1, 0)))

    def test_import_converts_window_pages_and_marks_a_logo(self):
        self.run_command('find', '--workers', 2)
        def picture(page, box, words):
            return {'prov': [{'page_no': page, 'bbox': dict(zip('ltrb', box), coord_origin='TOPLEFT')}],
                    'meta': {'description': {'text': words, 'created_by': 'reader'}}}
        output = self.root / 'window.json'
        output.write_text(json.dumps({'texts': [], 'pictures': [
            picture(2, (150, 300, 450, 500), 'Bar chart of a result, beside a logo.'),
            picture(1, (10, 10, 60, 60), 'Logo of the institute.'), picture(9, (0, 0, 9, 9), 'Outside.')]}))
        windows = self.root / 'windows.json'
        windows.write_text(json.dumps([{'source_id': 'PUMP', 'start_page': 2, 'end_page': 3, 'output': 'window.json',
                                        'page_sizes': [[600, 800], [600, 800]]},
                                       {'source_id': 'PUMP', 'start_page': 4, 'end_page': 4, 'output': 'missing.json',
                                        'page_sizes': [[600, 800]]}]))
        result = self.run_command('import', '--windows', windows, '--root', self.root)
        self.assertEqual((result['matched'], result['added_region'], result['errors']), (1, 1, 1))
        chart = json.loads((self.out / 'json/PUMP/p000003-f01.json').read_text())
        self.assertEqual((chart['kind'], chart['useful'], chart['caption']), ('chart', True, 'Figure 2. Measured result'))
        self.assertEqual((chart['origin']['window_page'], chart['created_by']), (2, 'reader'))
        self.assertEqual((chart['language'], chart['created_at']), (None, None))
        self.assertEqual(datetime.fromisoformat(chart['origin']['file_time']).timestamp(), int(output.stat().st_mtime))
        logo = json.loads((self.out / 'json/PUMP/p000002-a01.json').read_text())
        self.assertEqual((logo['kind'], logo['useful'], logo['page_number']), ('decoration', False, 2))
        result = self.run_command('check')
        self.assertEqual((result['valid'], result['blocking_errors'], result['field_errors']), (2, 0, 0))

    def test_repeated_picture_is_no_figure(self):
        (self.root / 'a.pdf').write_bytes(pdf([LOGO.replace('60 0 0 60', '300 0 0 200') + paragraph(400)] * 6))
        self.run_command('find', '--workers', 2)
        self.assertEqual((self.found()['figures'], self.found()['skipped']), ([], {'repeated': 6}))

    def test_rotated_page_uses_the_displayed_page(self):
        (self.root / 'a.pdf').write_bytes(pdf([PICTURE], rotate=90))
        self.run_command('find', '--workers', 2)
        region = self.found()['figures'][0]['region']
        self.assertEqual((region['frame_width'], region['frame_height']), (800, 600))
        self.assertAlmostEqual(region['x'], 295, delta=2)          # user space y 300 becomes x 300
        self.assertAlmostEqual(region['y'], 145, delta=2)
        self.assertAlmostEqual(region['width'], 210, delta=2)


class CaptionTests(unittest.TestCase):
    def test_caption_forms(self):
        for line, number in (('Figure 4: Overview', '4'), ('Fig. 2-1. Test levels', '2-1'), ('FIGURE 6.4-4 Risk', '6.4-4'),
                             ('Abbildung 3: Ablauf', '3'), ('Figura 7 – Proceso', '7'), ('Рис. 5. Схема', '5'),
                             ('図 3.3-1 安全制約', '3.3-1'), ('Şekil 2: Akış', '2'), ('4. ábra: Folyamat', '4'),
                             ('Figure A-2 Context', 'a-2'), ('Figure 9', '9')):
            with self.subTest(line=line):
                self.assertEqual((figures.parse_caption(line) or (0, None))[1], number)
        for line in ('Figure 4 shows the flow', 'Figures 3 and 4 show', 'Fig. 2, and the text', 'figure skating 4 all',
                     'Fig. 7-2 110', '図 3.3-1 は、安全', 'Configure 4: no'):
            with self.subTest(line=line):
                self.assertIsNone(figures.parse_caption(line))

    def test_mentions(self):
        self.assertEqual(figures.find_mentions('See Figures 3, 4 and 5-1, Fig. 7a and Abbildung 8.'),
                         {'3', '4', '5-1', '7a', '8'})

    def test_reference_needs_an_https_address(self):
        figure = {'figure_id': 'fig:X:p000001-f01', 'source_id': 'X', 'edition_id': 'ed:X', 'source_sha256': 'a' * 64,
                  'page_number': 1, 'passage_id': 'psg:X:page-000001', 'figure_label': '', 'caption': 'Figure 1',
                  'region': figures.region_of((0, 0, 600.017, 800.013), 600.017, 800.013), 'found_at': figures.now(),
                  'image_file': 'png/X/p000001-f01.png', 'region_method': 'full_page', 'mentioned_on_pages': []}
        entry = {'title': 'T', 'url': 'http://example.org/', 'licence': 'not stated'}
        with self.assertRaises(ValueError):
            figures.reference_of(figure, entry)
        row = figures.reference_of(figure, {**entry, 'download_url': 'https://example.org/t.pdf'})
        self.assertIsNone(row['license_name'])
        self.assertEqual(normalize(row)['canonical_uri'], 'https://example.org/t.pdf')


class WholeBorder(unittest.TestCase):
    """The border of a figure cuts no line of text. The box of the drawing is 100 to 200 in both directions."""

    def border(self, *lines, outside=()):
        return figures.whole_border((100, 100, 200, 200), [(line, 'text') for line in lines], set(outside), 600, 800)

    def test_without_text_the_border_is_the_margin(self):
        self.assertEqual(self.border(), (95, 95, 205, 205))

    def test_a_label_below_the_axis_comes_in_whole(self):
        self.assertEqual(self.border((120, 202, 140, 230)), (95, 95, 205, 235))

    def test_a_label_that_crosses_the_side_comes_in_whole(self):
        self.assertEqual(self.border((80, 140, 120, 150)), (75, 95, 205, 205))

    def test_a_caption_and_body_text_stay_outside(self):
        self.assertEqual(self.border((100, 203, 200, 215), (100, 85, 200, 97), outside=(0, 1)), (95, 97, 205, 203))

    def test_a_headline_wider_than_the_figure_stays_outside(self):
        self.assertEqual(self.border((20, 80, 400, 98)), (95, 98, 205, 205))

    def test_a_paragraph_does_not_come_in_line_by_line(self):
        self.assertEqual(self.border(*[(100, y, 200, y + 10) for y in range(202, 400, 12)]), (95, 95, 205, 214))

    def test_a_scanned_list_is_no_page_with_columns(self):
        def region(lines):
            caption = {'box': (200, 700, 400, 712), 'lines': {len(lines)}, 'label': 'Figure 1', 'number': '1',
                       'text': 'Figure 1. Contents'}
            lines = lines + [((200, 700, 400, 712), 'Figure 1. Contents')]
            return figures.caption_regions([caption], [], lines, set(), 250, True, 600, 800)[0][0]
        text = 'a line of a list with more than 25 letters'
        rows = range(100, 680, 20)
        whole = region([((100, y, 480, y + 12), text) for y in rows])
        self.assertLess(whole[0], 101)
        self.assertGreater(whole[2], 479)
        halves = [((x, y, x + 240, y + 12), text) for y in rows for x in (40, 320)]
        caption = {'box': (60, 700, 250, 712), 'lines': {len(halves)}, 'label': 'Figure 1', 'number': '1',
                   'text': 'Figure 1. Contents'}
        half = figures.caption_regions([caption], [], halves + [((60, 700, 250, 712), 'Figure 1. Contents')], set(),
                                       250, True, 600, 800)[0][0]
        self.assertLess(half[2], 310)

    def test_a_large_text_block_is_no_label(self):
        self.assertEqual(self.border((100, 202, 200, 400)), (95, 95, 205, 202))

    def test_the_border_stays_on_the_page(self):
        self.assertEqual(figures.whole_border((0, 0, 600, 800), [((10, 795, 90, 810), 'text')], set(), 600, 800), (0, 0, 600, 800))


if __name__ == '__main__':
    unittest.main()
