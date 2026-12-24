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

    def test_registered_language_then_detected_language_and_page_identity(self):
        import hashlib
        import json
        import tempfile
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            content = b'fixture'
            sha = hashlib.sha256(content).hexdigest()
            (root/'file.pdf').write_bytes(content)
            names = list('ABCDEFG')
            (root/'sources').write_text('\n'.join(json.dumps(dict(id=k, path='file.pdf',
                language='de' if k=='A' else None, sha256='wrong' if k=='D' else sha)) for k in names))
            (root/'languages').write_text(json.dumps([dict(source_id=k, language='fr') for k in 'AB']))
            (root/'scan').write_text(json.dumps({k:[1] for k in names}))
            for k in 'ABCDE':
                (root/f'{k}.jsonl').write_text(json.dumps(dict(page_number=1, source_sha256='wrong' if k=='E' else sha)))
            (root/'F.jsonl').write_text('{')
            with patch.object(ocr_pages, 'installed_languages', return_value={'eng','deu','fra'}), patch.object(
                    ocr_pages, 'ProcessPoolExecutor') as pool:
                run = pool.return_value.__enter__.return_value.map
                run.side_effect = lambda fn, jobs: [(k, 1, 'read '*12, 95, None) for k,*_ in jobs]
                ocr_pages.main(['--pages',name,'--scan-pages',str(root/'scan'),'--source-list',str(root/'sources'),
                                '--languages',str(root/'languages'),'--report',str(root/'report')])
                self.assertEqual([job[3] for job in run.call_args.args[1]][:3], ['deu','fra','eng'])
            report = json.loads((root/'report').read_text())
            self.assertEqual({k for k in names if 'error' in report[k]}, set('DEFG'))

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
