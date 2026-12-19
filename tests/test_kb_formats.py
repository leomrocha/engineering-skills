"""Offline checks for source integrity, item locators and local manuscript dependencies."""
from email.message import Message
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
import acquire
import extract
import passages
import source_locations
import tex_source


class Formats(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def cli(self, name, *args, status=0):
        result = subprocess.run([sys.executable, '-B', ROOT / 'kb' / name, *args],
                                text=True, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, status, result.stderr)
        return json.loads(result.stdout)

    def test_partial_https_receipt_does_not_publish(self):
        url = 'https://publisher.example/edition'
        path = self.root / 'file'
        for status, size in [(206, '2'), (200, '3'), (200, 'invalid')]:
            response = io.BytesIO(b'ab')
            response.headers = Message()
            response.url = url
            response.status = status
            response.headers['Content-Length'] = size
            with patch.object(acquire.urllib.request, 'build_opener') as opener:
                opener.return_value.open.return_value = response
                with self.assertRaises(acquire.InvalidSource):
                    acquire.acquire(url, path)
            self.assertFalse(path.exists())

    def test_multipart_and_host_recovery(self):
        url = 'https://publisher.example/'
        source = self.root / 'sources'
        source.mkdir()
        (source / 'part1').write_bytes(b'one')
        (source / 'part2.part').write_bytes(b'tw')
        contract = dict(parts=[
            dict(id='one', url=url+'1', path='part1', bytes=3),
            dict(id='two', url=url+'2', path='part2.part', bytes=3),
            dict(id='image', url=url+'3', access='metadata-only')],
            attempts=[dict(url=url+'1', bytes=3), dict(url=url+'2', bytes=2, http_status=429)],
            folder_limit_bytes=8)
        manifest = self.root / 'inventory.json'
        manifest.write_text(json.dumps(contract))
        result = self.cli('acquire.py', 'audit', manifest, '--root', source, status=2)
        self.assertEqual(result['parts'][1]['issues'], ['partial file', 'byte count mismatch'])
        self.assertTrue(result['parts'][1]['retry_held'])
        self.assertTrue(result['parts'][0]['complete'])
        self.assertEqual(result['parts'][2]['issues'], ['metadata-only'])
        self.assertEqual(result['remaining_bytes'], 3)
        (source / 'part2').write_bytes(b'two')
        contract['parts'][1]['path'] = 'part2'
        contract['attempts'].append(dict(url=url+'2', bytes=3, host_resumed=True))
        result = acquire.audit_acquisition(contract, source)
        self.assertEqual(result['paused_hosts'], [])
        self.assertTrue(result['parts'][1]['complete'])
        self.assertFalse(result['complete'])
        self.assertEqual(result['transferred_bytes'], 8)
        contract['parts'][0]['path'] = '../other'
        with self.assertRaises(ValueError):
            acquire.audit_acquisition(contract, source)

    def test_image_selection_and_pdf_extent(self):
        from PIL import Image
        image = self.root / 'edition.png'
        Image.new('RGB', (12, 8)).save(image)
        part = dict(id='image', url='https://publisher.example/i', path=image.name,
                    sha256=acquire.sha256_file(image), dimensions_px=[12, 8], original=False)
        self.assertFalse(acquire.audit_acquisition(dict(parts=[part]), self.root)['complete'])
        part.update(original=True)
        self.assertTrue(acquire.audit_acquisition(dict(parts=[part]), self.root)['complete'])
        part.update(pages=48)
        self.assertFalse(acquire.audit_acquisition(dict(parts=[part]), self.root)['complete'])

    def test_original_anchors_and_cell_offsets(self):
        path = self.root / 'document.html'
        path.write_text('<p id="a">Value</p><p id="b">Value</p>')
        data = source_locations.inventory(path, 'paper', acquire.sha256_file(path), {})
        paragraphs = [item for item in data['items'] if item['kind'] == 'paragraph']
        self.assertEqual([item['locator'] for item in paragraphs], ['#a', '#b'])
        self.assertNotEqual(paragraphs[0]['passage_id'], paragraphs[1]['passage_id'])
        path = self.root / 'table.md'
        row = r'|a\|b|same|same|'
        path.write_text('a | b | c\n---|---|---\n' + row)
        cells = [i for i in source_locations._markdown(path)['items']
                 if i['kind'] == 'cell' and i['row'] == 2]
        self.assertEqual([row[slice(*i['line_charspan'])] for i in cells], [r'a\|b', 'same', 'same'])
        self.assertNotEqual(cells[1]['locator'], cells[2]['locator'])

    def test_tex_members_and_cycle(self):
        files = {'paper.tex': r'\input{body}\bibliography{refs}',
                 'paper.bbl': r'\bibitem{key} Author.',
                 'body.tex': ''.join(r'\includegraphics{fig%d.png}' % i for i in range(12))}
        files.update({f'fig{i}.png': str(i) for i in range(12)})
        for name, value in files.items():
            (self.root / name).write_text(value)
        pins = {name: acquire.sha256_file(self.root / name) for name in files}
        manifest = self.root / 'pins.json'
        manifest.write_text(json.dumps(pins))
        result = self.cli('tex_source.py', 'paper.tex', manifest, '--root', self.root)
        self.assertFalse(result['gaps'])
        self.assertEqual(set(result['members']), set(files))
        body = self.root / 'body.tex'
        body.write_text(r'\input{paper}\input{missing}')
        self.assertIn('digest changed', str(tex_source.review_tree(self.root, 'paper.tex', pins)['gaps']))
        pins[body.name] = acquire.sha256_file(body)
        self.assertEqual(tex_source.review_tree(self.root, 'paper.tex', pins)['gaps'],
                         ['paper.tex: cyclic input', 'missing.tex: missing member'])

    def test_changed_item_inventory_keeps_the_document(self):
        src = self.root / 'article.pdf'
        doc = self.root / 'article.json'
        doc.write_bytes(b'{}')
        prior = dict(id='sample', file=src.name, source_sha256='digest', pdf=dict(path=src.name),
                     docling=doc.name, docling_sha256=extract.sha256_file(doc),
                     pdf_content=dict(path='missing.json', sha256='digest'))
        prior['class'] = 'docling'
        result = extract.kept_entry(prior, {}, src, 'digest', 'docling', self.root)
        self.assertIn('content_review_gap', result)
        self.assertEqual(result['docling'], doc.name)
        self.assertNotIn('pdf_content', result)

    def test_pdf_controls(self):
        document = dict(texts=[
            dict(prov=[dict(page_no=1)], label='list_item', marker='4.', text='The result.'),
            dict(prov=[dict(page_no=2)], label='code', text='Running footer'),
            dict(prov=[dict(page_no=3)], label='footnote', text='Variant')],
            pictures=[dict(prov=[dict(page_no=2)], label='picture', meta=dict(description=dict(text='Frame')))],
            tables=[dict(prov=[dict(page_no=3)], label='table',
                         data=dict(table_cells=[dict(text='Second URL')]))])
        target = self.root / 'document.json'
        target.write_text(json.dumps(document))
        checks = [dict(page=1, text='4. The result.'), dict(page=2, text='Running footer', label='page_footer'),
                  dict(page=2, source_limit='clipped'), dict(page=2, label='picture', text='Frame'),
                  dict(page=3, text='Variant', anchor='#/texts/2'), dict(page=3, text='Missing heading'),
                  dict(page=3, text='First URL', label='table')]
        manifest = dict(files=[dict(id='paper', source_sha256='0'*64, pdf=dict(page_count=3),
                                    docling=target.name, docling_sha256=acquire.sha256_file(target))])
        (self.root / 'manifest.json').write_text(json.dumps(manifest))
        path = self.root / 'checks.json'
        path.write_text(json.dumps(checks))
        result = self.cli('extract.py', 'review-pdf', '--out', self.root, '--source-id', 'paper',
                          '--checks', path, status=2)
        self.assertEqual([item['text'] for item in result['evidence_gaps']],
                         ['Running footer', 'Missing heading', 'First URL'])
        self.assertEqual(len(result['verified']), 3)
        self.assertEqual(result['source_limits'], [checks[2]])
        self.assertEqual(len({item['passage_id'] for item in result['items']}), 5)
        self.assertEqual(extract.pdf_content_review(document)['outcome'], 'unverified')
        self.assertEqual(extract.pdf_content_review(document, checks[:1])['outcome'], 'checked')


    def test_budget_and_publisher_hold(self):
        source = self.root / 'sources'
        source.mkdir()
        (source / 'partial.part').write_bytes(b'old')
        policy = self.root / 'policy.json'
        policy.write_text(json.dumps(dict(folder_limit_bytes=6)))
        url = 'https://publisher.example/spec'
        listing = self.root / 'sources.jsonl'

        def fetch(name, endpoint=url):
            return acquire.fetch(endpoint, source / name, listing, name, policy=policy, root=source)

        def response(data, size=None):
            content = io.BytesIO(data)
            content.headers = Message()
            if size:
                content.headers['Content-Length'] = str(size)
            content.url = url
            return content

        with patch.object(acquire.urllib.request, 'build_opener') as opener:
            opener.return_value.open.return_value = response(b'body', 4)
            self.assertIn('allowance', fetch('first')['entry']['reason'])
            opener.return_value.open.return_value = response(b'body')
            self.assertIn('allowance', fetch('first')['entry']['reason'])
            self.assertFalse((source / 'first').exists())
            self.assertEqual(acquire._occupied(source), 3)
            opener.return_value.open.side_effect = acquire.urllib.error.HTTPError(url, 429, 'hold', {}, None)
            self.assertEqual(fetch('first')['entry']['reason'], 'HTTP status 429')
            with self.assertRaisesRegex(ValueError, '429 hold'):
                fetch('other', url + '2')
            self.assertEqual(opener.return_value.open.call_count, 3)
            opener.return_value.open.side_effect = None
            opener.return_value.open.return_value = response(b'x')
            self.assertTrue(fetch('other', 'https://independent.example/item')['downloaded'])
            updated = json.loads(policy.read_text())
            updated['attempts'].append(dict(url=url, host_resumed=True, bytes=0))
            policy.write_text(json.dumps(updated))
            opener.return_value.open.return_value = response(b'ab')
            self.assertTrue(fetch('first')['downloaded'])
            with self.assertRaisesRegex(ValueError, 'allowance'):
                fetch('third')
            self.assertEqual(opener.return_value.open.call_count, 5)
        self.assertEqual(acquire._occupied(source), 6)
        self.assertEqual((source / 'partial.part').read_bytes(), b'old')
        state = json.loads(policy.read_text())
        self.assertEqual(acquire._attempts(state), (set(), 7))
        state.update(folder_limit_bytes=5, parts=[dict(id='first', url=url, path='first', bytes=2)])
        audit = acquire.audit_acquisition(state, source)
        self.assertTrue(audit['complete'])
        self.assertFalse(audit['within_budget'])

    def test_budget_during_unpack_and_recovery(self):
        import zipfile
        source = self.root / 'sources'
        source.mkdir()
        policy = self.root / 'policy.json'
        archive = source / 'articles.zip'
        with zipfile.ZipFile(archive, 'w') as stream:
            stream.writestr('large.txt', b'1234')
            stream.writestr('small.txt', b'12')
        size = archive.stat().st_size
        policy.write_text(json.dumps(dict(folder_limit_bytes=size + 2)))
        def audit(expected):
            return self.cli('acquire.py', 'https://example.org/archive', '--path', archive,
                            '--source-list', self.root / 'sources.jsonl', '--id', 'archive',
                            '--policy', policy, '--root', source, status=expected)
        result = audit(2)
        self.assertEqual(result['refused'][0]['member'], 'large.txt')
        self.assertFalse((source / 'articles/large.txt').exists())
        self.assertEqual((source / 'articles/small.txt').read_bytes(), b'12')
        self.assertEqual(acquire._occupied(source), size + 2)
        policy.write_text(json.dumps(dict(folder_limit_bytes=size + 6)))
        self.assertFalse(audit(0)['refused'])
        self.assertEqual(acquire._occupied(source), size + 6)

    def test_list_marker_search_preserves_passages(self):
        from docling_core.types.doc import DoclingDocument
        document = DoclingDocument(name='review')
        document.add_heading(text='First')
        group = document.add_list_group()
        item = document.add_list_item(text='An observation', enumerated=True, marker='4.', parent=group)
        document.add_list_item(text='5. Already printed', enumerated=True, marker='5.', parent=group)
        document.add_heading(text='Second')
        document.add_list_item(text='Another observation', enumerated=True, marker='4.')
        path = self.root / 'review.json'
        document.save_as_json(path)
        text, spans = passages.spans(path)
        self.assertNotIn('4. An observation', text)
        found, = self.cli('passages.py', 'list-items', path, '--query', '4. an observation')
        self.assertEqual(found['anchor'], item.self_ref)
        self.assertEqual(found['span_sha256'], spans[0]['span_sha256'])
        self.assertEqual(text[found['start']:found['end']], 'An observation')
        self.assertEqual(found['passage_offset'], found['start'] - spans[0]['start'])
        self.assertEqual(passages.item_index(path)[1]['content'], '5. Already printed')
        self.assertEqual(passages.spans(path), (text, spans))
