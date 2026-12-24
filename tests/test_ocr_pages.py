import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kb'))
import docling_convert
import ocr_pages

class OcrPages(unittest.TestCase):
    def test_words_of_a_line_join(self):
        self.assertEqual(ocr_pages.join_words(['go', 'to', '"next']), 'go to "next')
        self.assertEqual(ocr_pages.join_words(['日本', '語', 'PDF', 'を']), '日本語 PDF を')
        self.assertEqual(ocr_pages.join_words([]), '')

    def test_state_at_the_limits(self):
        self.assertEqual([ocr_pages.ocr_state(*value) for value in (('a' * 30, 70), ('a' * 29, 99), ('a' * 30, 69.9), ('', 0))],
                         ['read', 'short', 'low_confidence', 'short'])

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
            seen = []

            def run_jobs(jobs, workers, log):
                seen.extend(jobs)
                log(dict(event='error', source_id='C', error='ConversionError: x'))
            with patch.object(docling_convert, 'run_jobs', side_effect=run_jobs), patch.object(
                    ocr_pages, 'page_results', return_value=({1: ('read '*12, 95, None)}, 'd'*64)):
                ocr_pages.main(['--pages',name,'--scan-pages',str(root/'scan'),'--source-list',str(root/'sources'),
                                '--languages',str(root/'languages'),'--report',str(root/'report')])
            self.assertEqual([job['language'] for job in seen][:3], ['de','fr',None])
            self.assertEqual({job['registered'] for job in seen}, {sha})
            report = json.loads((root/'report').read_text())
            self.assertEqual({k for k in names if 'error' in report[k]}, set('CDEFG'))
            self.assertEqual(json.loads((root/'A.jsonl').read_text())['docling_sha256'], 'd'*64)

    def test_each_page_keeps_its_ocr_text(self):
        rows = [{'page_number': n, 'text': '', 'sha256': 'x', 'page_kind': 'no_text'} for n in (1, 2, 3, 4)]
        long = 'a text of more than thirty characters'
        states = ocr_pages.update_rows(rows, {1: (long, 90, None), 2: (long, 40, None), 3: ('ab', 90, None),
                                              4: ('', 0, 'ValueError: x')}, 70)
        self.assertEqual(states, {'read': [1], 'low_confidence': [2], 'no_text': [3], 'failed': [4]})
        self.assertEqual([(r['page_kind'], r['ocr_state'], r['text']) for r in rows],
                         [('body', 'read', long), ('no_text', 'low_confidence', long), ('no_text', 'short', 'ab'), ('no_text', 'failed', '')])
        self.assertEqual((rows[0]['read_by'], rows[0]['text_changed'], rows[1]['ocr_confidence']), ('ocr', True, 40))
        self.assertEqual((rows[3]['ocr_error'], rows[3]['sha256']), ('ValueError: x', 'x'))

    def test_a_row_takes_the_fields_with_the_text(self):
        long = 'a text of more than thirty characters'
        fields = dict(text_state='incomplete', word_share=.9, missing_words=['40'])
        rows = [dict(page_number=n, text=text, page_kind='no_text', unit_candidates=['old']) for n, text in ((1, ''), (2, 'page 12'), (3, ''))]
        ocr_pages.update_rows(rows, {1: (long, 90, None, fields), 2: (long, 40, None, fields), 3: ('', 0, 'ValueError: x', fields)})
        self.assertEqual({k: rows[0].get(k) for k in ocr_pages.TEXT_FIELDS},
                         dict(fields, added_lines=None, unit_candidates=None))
        self.assertEqual([('text_state' in row, row['ocr_state']) for row in rows], [(True, 'read'), (False, 'low_confidence'), (False, 'failed')])

    def test_a_text_of_the_page_stays(self):
        rows = [{'page_number': n, 'text': 'page 12', 'sha256': 'x', 'page_kind': 'no_text'} for n in (1, 2, 3)]
        long = 'a text of more than thirty characters'
        ocr_pages.update_rows(rows, {1: (long, 90, None), 2: (long, 40, None)})
        self.assertEqual((rows[0]['text'], rows[0]['replaced_text']), (long, 'page 12'))
        self.assertEqual((rows[1]['text'], rows[1]['ocr_text'], rows[1]['sha256']), ('page 12', long, 'x'))
        self.assertNotIn('ocr_state', rows[2])


if __name__ == '__main__':
    unittest.main()
