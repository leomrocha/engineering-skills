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
        (self.pages / f'{name}.jsonl').write_text(json.dumps(dict(
            passage_id=f'psg:{name}:page-000001', page_number=1, text=layout,
            sha256=hashlib.sha256(layout.encode()).hexdigest(), **more)) + '\n')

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


if __name__ == '__main__':
    unittest.main()
