import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kb'))
import ocr_pages

HEADER = 'level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n'


def word(block, par, line, conf, text):
    return f'5\t1\t{block}\t{par}\t{line}\t1\t0\t0\t1\t1\t{conf}\t{text}\n'


class OcrPages(unittest.TestCase):
    def test_text_keeps_lines_and_paragraphs(self):
        tsv = HEADER + word(1, 1, 1, 90, 'go') + word(1, 1, 1, 80, 'to') + word(1, 1, 2, 70, 'statement') + word(2, 1, 1, 80, '"next')
        self.assertEqual(ocr_pages.text_of_tsv(tsv), ('go to\nstatement\n\n"next', 80.0))

    def test_empty_page(self):
        self.assertEqual(ocr_pages.text_of_tsv(HEADER), ('', 0.0))

    def test_language_falls_back_to_english(self):
        self.assertEqual(ocr_pages.tesseract_language('fr-FR', {'eng'}), 'eng')
        self.assertEqual(ocr_pages.tesseract_language('fr-FR', {'eng', 'fra'}), 'fra')
        self.assertEqual(ocr_pages.tesseract_language(None, {'eng'}), 'eng')

    def test_only_a_confident_page_changes(self):
        rows = [{'page_number': n, 'text': '', 'sha256': 'x', 'page_kind': 'no_text'} for n in (1, 2, 3, 4)]
        long = 'a text of more than thirty characters'
        states = ocr_pages.update_rows(rows, {1: (long, 90, None), 2: (long, 40, None), 3: ('ab', 90, None),
                                              4: ('', 0, 'ValueError: x')}, 70)
        self.assertEqual(states, {'read': [1], 'low_confidence': [2], 'no_text': [3], 'failed': [4]})
        self.assertEqual((rows[0]['page_kind'], rows[0]['read_by'], rows[0]['text_changed']), ('body', 'ocr', True))
        self.assertEqual(rows[1], {'page_number': 2, 'text': '', 'sha256': 'x', 'page_kind': 'no_text'})


if __name__ == '__main__':
    unittest.main()
