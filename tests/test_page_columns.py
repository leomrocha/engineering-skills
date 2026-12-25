"""kb/page_columns.py with PDF files of one page that the test writes."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'kb'))
import page_columns  # noqa: E402

LEFT = """The pump moves the coolant through the housing
and the filter removes every particle from the
stream before the coolant returns to the tank.
The operator checks the pressure of the pump
each morning and writes the value into the log.
When the pressure falls below the lower limit
the controller stops the motor and opens the
valve so that the coolant drains into the tank.""".splitlines()
RIGHT = """A bearing carries the load of the shaft while
the shaft turns inside the housing at full speed.
Grease keeps the surfaces of the bearing apart
and carries heat away from the rolling elements.
The technician replaces the grease after every
thousand hours and records the date of the work
together with the name of the grease and the
amount that the bearing received that day.""".splitlines()


def write_pdf(path, columns):
    """A PDF file of one page. columns: (x position, lines)."""
    text = ''.join(f'BT /F1 9 Tf {x} {700 - 12 * n} Td ({line}) Tj ET\n' for x, lines in columns for n, line in enumerate(lines))
    objects = ['<< /Type /Catalog /Pages 2 0 R >>', '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
               '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>',
               f'<< /Length {len(text)} >>\nstream\n{text}endstream', '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    body, places = '%PDF-1.4\n', []
    for number, item in enumerate(objects, 1):
        places.append(len(body))
        body += f'{number} 0 obj\n{item}\nendobj\n'
    table = ''.join(f'{place:010d} 00000 n \n' for place in places)
    path.write_text(f'{body}xref\n0 6\n0000000000 65535 f \n{table}trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{len(body)}\n%%EOF\n')


@unittest.skipUnless(shutil.which('pdftotext'), 'pdftotext is absent')
class PageColumns(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.pages = self.dir / 'pages'
        self.pages.mkdir()
        self.entries = []

    def source(self, name, columns, **more):
        pdf = self.dir / f'{name}.pdf'
        write_pdf(pdf, columns)
        layout = subprocess.run(['pdftotext', '-layout', str(pdf), '-'], capture_output=True, text=True, check=True).stdout
        layout = layout.split('\f')[0]
        self.entries.append(dict(id=name, path=pdf.name))
        more = dict(dict(source_sha256=self.digest(name)), **more)
        (self.pages / f'{name}.jsonl').write_text(json.dumps(dict(
            passage_id=f'psg:{name}:page-000001', page_number=1, text=layout,
            sha256=hashlib.sha256(layout.encode()).hexdigest(), **more)) + '\n')

    def digest(self, name):
        return hashlib.sha256((self.dir / f'{name}.pdf').read_bytes()).hexdigest()

    def run_all(self, **more):
        source_list = self.dir / 'sources.jsonl'
        source_list.write_text(''.join(json.dumps(e) + '\n' for e in self.entries))
        return page_columns.run(self.pages, [source_list], processes=2, **more)

    def line(self, name):
        return json.loads((self.pages / f'{name}.jsonl').read_text())

    def known_text(self):
        for number in range(page_columns.KNOWN_PAGES):
            self.source(f'K{number}', [(60, LEFT + RIGHT)])

    def test_two_columns_take_the_reading_order(self):
        self.known_text()
        self.source('S', [(40, LEFT), (320, RIGHT)])
        self.assertIn('housing', self.line('S')['text'].splitlines()[0])
        self.assertIn('A bearing', self.line('S')['text'].splitlines()[0])
        counts, errors = self.run_all()
        self.assertEqual((counts['mixed_pages'], counts['changed_pages'], errors), (1, 1, []))
        line = self.line('S')
        self.assertIn('A bearing', line['layout_text'].splitlines()[0])
        self.assertIn(line['page_layout'], ('prose', 'unclear'))
        self.assertIn('through the housing and the filter removes every particle', ' '.join(line['text'].split()))
        self.assertEqual(line['read_by'], page_columns.READING_ORDER)
        self.assertEqual(line['sha256'], hashlib.sha256(line['text'].encode()).hexdigest())
        self.assertNotIn('read_by', self.line('K0'))
        self.assertEqual(self.run_all()[0]['mixed_pages'], 0)

    def test_page_without_better_word_pairs_stays(self):
        self.source('S', [(40, LEFT), (320, RIGHT)])
        before = self.line('S')
        self.assertEqual(self.run_all()[0]['changed_pages'], 0)
        self.assertEqual(self.line('S'), before)

    def test_image_reading_and_dry_run_stay(self):
        self.known_text()
        self.source('S', [(40, LEFT), (320, RIGHT)], read_by='ocr')
        self.source('T', [(40, LEFT), (320, RIGHT)])
        before = self.line('S'), self.line('T')
        self.assertEqual(self.run_all(dry=True)[0]['changed_pages'], 1)
        self.assertEqual((self.line('S'), self.line('T')), before)

    def test_a_page_of_the_document_stays(self):
        self.known_text()
        self.source('S', [(40, LEFT), (320, RIGHT)], method='docling')
        before = self.line('S')
        self.assertEqual(self.run_all()[0]['mixed_pages'], 0)
        self.assertEqual(self.line('S'), before)

    def test_absent_pdf_gives_an_error_and_the_others_go_on(self):
        self.known_text()
        self.source('S', [(40, LEFT), (320, RIGHT)])
        (self.dir / 'K0.pdf').unlink()
        self.source('K9', [(60, LEFT + RIGHT)])
        counts, errors = self.run_all()
        self.assertEqual((counts['changed_pages'], errors), (1, [dict(source_id='K0', error='the PDF file is absent')]))


    FAULTS = [f'The fault {n} shows a blocked outlet line' if row == 0 else 'and a warm housing of the pump unit'
              for n in ('one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight') for row in (0, 1)]
    ACTIONS = [f'Clean the outlet line of the {n} pump and' if row == 0 else 'test the unit before the next start'
               for n in ('first', 'second', 'third', 'fourth', 'fifth', 'sixth', 'seventh', 'eighth') for row in (0, 1)]

    def test_a_table_keeps_its_rows(self):
        for number in range(page_columns.KNOWN_PAGES):
            self.source(f'K{number}', [(60, self.FAULTS + self.ACTIONS)])
        self.source('S', [(40, self.FAULTS), (320, self.ACTIONS)])
        before = self.line('S')
        counts, _ = self.run_all()
        self.assertEqual((counts['table_pages'], counts['mixed_pages'], self.line('S')), (1, 0, before))

    def test_again_gives_the_layout_of_the_pages_in_reading_order(self):
        self.source('T', [(40, self.FAULTS), (320, self.ACTIONS)])
        self.source('P', [(40, LEFT), (320, RIGHT)])
        layout, prose = self.line('T'), self.line('P')
        for name, line in (('T', layout), ('P', prose)):
            text = ' '.join(line['text'].split())
            (self.pages / f'{name}.jsonl').write_text(json.dumps(dict(
                line, text=text, sha256=hashlib.sha256(text.encode()).hexdigest(), method='pdftotext', read_by='reading_order')))
        counts, errors = self.run_all(again=True)
        self.assertEqual((counts['table_pages'], counts['layout_pages'], errors), (1, 1, []))
        found = self.line('T')
        self.assertEqual((found['text'].strip(), found['page_layout'], found['method']), (layout['text'].strip(), 'table', 'pdftotext -layout'))
        self.assertEqual(found['sha256'], hashlib.sha256(found['text'].encode()).hexdigest())
        self.assertNotIn('read_by', found)
        found = self.line('P')
        self.assertEqual((found['layout_text'].strip(), found['read_by']), (prose['text'].strip(), 'reading_order'))
        self.assertNotEqual(found['page_layout'], 'table')

    def test_a_page_without_a_digest_gets_a_result_with_a_mark(self):
        self.known_text()
        self.source('S', [(40, LEFT), (320, RIGHT)], source_sha256=None)
        cause = 'the pages 1 have no confirmed PDF: the page file and the source list state no digest of the PDF'
        counts, errors = self.run_all()
        self.assertEqual((counts['changed_pages'], errors), (1, [dict(source_id='S', error=cause)]))
        self.assertEqual((self.line('S')['read_by'], self.line('S')['pdf_identity']), ('reading_order', 'not confirmed'))
        # A page with its digest gets the same text and no mark.
        self.source('T', [(40, LEFT), (320, RIGHT)])
        self.run_all()
        self.assertEqual(self.line('T')['text'], self.line('S')['text'])
        self.assertNotIn('pdf_identity', self.line('T'))

    def test_a_page_of_another_pdf_keeps_its_text(self):
        for again in (False, True):
            for more, cause in ((dict(source_sha256='0' * 64), 'the pages 1 keep their text: the text comes from another PDF file'),):
                with self.subTest(again=again, cause=cause):
                    self.entries.clear()
                    self.known_text()
                    self.source('S', [(40, LEFT), (320, RIGHT)], **more, **(dict(read_by='reading_order') if again else {}))
                    before = (self.pages / 'S.jsonl').read_bytes()
                    counts, errors = self.run_all(again=again)
                    self.assertEqual(errors, [dict(source_id='S', error=cause)])
                    self.assertEqual((self.pages / 'S.jsonl').read_bytes(), before)
        result = subprocess.run([sys.executable, '-B', str(ROOT / 'kb/page_columns.py'), 'S', '--pages', str(self.pages),
                                 '--source-list', str(self.dir / 'sources.jsonl')], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(result.stdout)['missing'], errors)

    def test_the_digest_of_the_source_list_confirms_a_line_without_one(self):
        self.known_text()
        self.source('S', [(40, LEFT), (320, RIGHT)], source_sha256=None)
        self.entries[-1]['sha256'] = self.digest('S')
        self.assertEqual((self.run_all()[0]['changed_pages'], self.line('S')['read_by']), (1, 'reading_order'))


if __name__ == '__main__':
    unittest.main()
