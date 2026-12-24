"""Evidence suite: text, order, tables, units, figures, pages, duplicates and absent sources of documents with known content."""
import hashlib
import json
import re
import shutil
import sys

from harness.benchmark.model import Comparison, Observation, Variant, digest
from harness.benchmark.suite import CASES, ROOT, Suite
from harness.benchmark.suites import _knowledge as kb

DATA = CASES / 'evidence/documents.json'
CHARACTERS = 0.02       # largest share of wrong characters of a correct page text
SCAN = 0.05             # the same limit for a page image


def pdf_bytes(pages, draw=()):
    """PDF file from blocks of lines. A block gives x, y, size and lines; draw gives the drawing commands of each page."""
    count = len(pages)
    objects = [b'<< /Type /Catalog /Pages 2 0 R >>',
               f'<< /Type /Pages /Count {count} /Kids [{" ".join(f"{4 + 2 * n} 0 R" for n in range(count))}] >>'.encode(),
               b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>']
    for number, blocks in enumerate(pages):
        content = draw[number] if number < len(draw) else ''
        for block in blocks:
            for row, line in enumerate(block['lines']):
                value = re.sub(r'([\\()])', r'\\\1', line)
                content += f'BT /F1 {block["size"]} Tf {block["x"]} {block["y"] - (block["size"] + 3) * row} Td ({value}) Tj ET\n'
        data = content.encode('cp1252')
        objects.append(f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {len(objects) + 2} 0 R '
                       '/Resources << /Font << /F1 3 0 R >> >> >>'.encode())
        objects.append(b'<< /Length %d >>\nstream\n' % len(data) + data + b'\nendstream')
    body, places = b'%PDF-1.4\n', []
    for number, item in enumerate(objects, 1):
        places.append(len(body))
        body += b'%d 0 obj\n' % number + item + b'\nendobj\n'
    table = b''.join(b'%010d 00000 n \n' % place for place in places)
    return body + b'xref\n0 %d\n0000000000 65535 f \n' % (len(objects) + 1) + table + (
        b'trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n' % (len(objects) + 1, len(body)))


def distance(first, second):
    """Edit distance: the fewest insertions, deletions and replacements."""
    row = list(range(len(second) + 1))
    for place, left in enumerate(first, 1):
        before, row[0] = row[0], place
        for column, right in enumerate(second, 1):
            before, row[column] = row[column], min(row[column] + 1, row[column - 1] + 1, before + (left != right))
    return row[-1]


def plain(text):
    return ' '.join(text.split())


def sequences(text):
    words = plain(text).split()
    return {tuple(words[place:place + 3]) for place in range(len(words) - 2)}


def table_rows(text, header):
    """Cells of a layout text: each word group belongs to the header cell with the nearest start."""
    lines = [line for line in text.splitlines() if line.strip()]
    start = next((place for place, line in enumerate(lines) if line.split() == header), None)
    if start is None:
        return []
    columns = [lines[start].index(name) for name in header]
    rows = []
    for line in lines[start:]:
        row = [''] * len(header)
        for match in re.finditer(r'\S+(?: \S+)*', line):
            row[min(range(len(columns)), key=lambda n: abs(columns[n] - match.start()))] = match[0]
        rows.append(row)
    return rows


class Evidence(Suite):
    id = 'evidence'
    title = 'Evidence from documents'
    question = 'Does the extraction keep the text, the order, the cells, the figures and the page numbers of a document?'
    variants = (
        Variant('layout', 'Layout text', 'pdftotext -layout without another step.', dict(reader='layout')),
        Variant('layer', 'Text layer', 'Text layer of the PDF library, in the order of the file.', dict(reader='layer')),
        Variant('pipeline', 'Product pipeline', 'pdf_pages.py and page_columns.py; figures.py and find_duplicates.py for their cases.',
                dict(reader='pipeline')),
        Variant('ocr', 'Page image reading', 'ocr_pages.py of the product with the local engine.', dict(reader='ocr')))
    comparisons = (
        Comparison('pipeline-against-layout', 'Do the steps of the product give a better text than the layout text?', 'layout', 'pipeline',
                   ['outcome.correct_answers', 'evidence.character_error', 'evidence.word_sequences', 'time.run'], ['reader']),
        Comparison('pipeline-against-text-layer', 'Does the pipeline give a better text than the text layer?', 'layer', 'pipeline',
                   ['outcome.correct_answers', 'evidence.character_error', 'evidence.word_sequences', 'time.run'], ['reader']),
        Comparison('image-reading-against-pipeline', 'What does the image reading add on a page without a text layer?', 'pipeline', 'ocr',
                   ['outcome.correct_answers', 'evidence.character_error', 'time.run'], ['reader']))
    metrics = (
        kb.metric('evidence.character_error', 'Character errors', 'How many characters differ from the known text?', 'share (0 to 1)', 'rate',
                  'lower', 'edit distance of the characters / characters of the known text', 'edits', 'characters of the known text',
                  source='definition of the character error rate'),
        kb.metric('evidence.word_error', 'Word errors', 'How many words differ from the known text?', 'share (0 to 1)', 'rate', 'lower',
                  'edit distance of the words / words of the known text', 'edits', 'words of the known text',
                  source='definition of the word error rate'),
        kb.metric('evidence.word_sequences', 'Reading order', 'Does the text keep each sequence of three words?', 'share (0 to 1)', 'rate',
                  'higher', 'kept sequences / sequences of the known text', 'kept sequences', 'sequences of the known text'),
        kb.metric('evidence.cells', 'Table cells', 'Does each value stay in its row and column?', 'share (0 to 1)', 'rate', 'higher',
                  'correct cells / cells of the known table', 'correct cells', 'cells of the known table, empty cells included'),
        kb.metric('evidence.exact_pages', 'Exact pages', 'Does a true quote lead to its page, and a changed quote to no page?',
                  'share (0 to 1)', 'rate', 'higher', 'correct answers / quotes', 'correct answers', 'quotes'),
        kb.metric('evidence.figures', 'Figures', 'Does each figure have its number, page, caption and mention?', 'share (0 to 1)', 'rate',
                  'higher', 'correct figures / known figures', 'correct figures', 'known figures'),
        kb.metric('evidence.duplicate_groups', 'Duplicate groups', 'Does the tool find each group of duplicates and no other?',
                  'share (0 to 1)', 'rate', 'higher', 'correct groups / known and reported groups', 'groups in both lists',
                  'groups in one of the lists'),
        kb.metric('evidence.hidden_sources', 'Hidden absent sources', 'How many unread sources does the tool not name?', 'sources', 'count',
                  'lower', 'unread sources without a message'))
    repetitions = {'standard': 2, 'full': 3}

    def cases(self, profile):
        data = json.loads(DATA.read_text(encoding='utf-8'))
        files = {'benchmarks/cases/evidence/documents.json': digest(DATA.read_bytes())}
        rows = []
        for item in data['cases']:
            if profile == 'quick' and item['id'] != 'single-column':
                continue
            expected = {name: item[name] for name in ('rows', 'figures', 'same_file', 'same_title', 'read', 'unread') if name in item}
            if item['pages']:
                expected['text'] = item.get('text') or ' '.join(line for page in item['pages'] for block in page for line in block['lines'])
                expected['quotes'] = item.get('quotes', [])
            rows.append(kb.case(
                item['id'], item['title'], 'Find text, order, cells or pages that the extraction loses.',
                'Extract the document. Give the text of each page and the records that the case names.',
                dict(kind=item['kind'], language=item.get('language', 'en'), pages=len(item['pages']),
                     quotes=[row['text'] for row in item.get('quotes', [])], sources=[row['id'] for row in item.get('sources', [])]),
                expected, f'The share of wrong characters is at most {CHARACTERS} ({SCAN} for a page image) and the text keeps 95 % of the '
                'sequences of three words. Each cell, figure, group, page number and absent source equals the known record.',
                item['reason'], domain='mechanical engineering', input_files=files,
                profiles=kb.ALL if item['id'] == 'single-column' else kb.FIXED, timeout_s=300, task_group=item['kind']))
        return rows

    def variants_of(self, case):
        names = {'text': ('layout', 'layer', 'pipeline'), 'table': ('layout', 'layer', 'pipeline'), 'scan': ('layout', 'pipeline', 'ocr')
                 }.get(case.input['kind'], ('pipeline',))
        return [row for row in self.variants if row.id in names]

    def prerequisites(self, case, variant):
        from importlib.util import find_spec

        rows = [f'the program {name} is absent' for name in ('pdftotext',) if variant.id != 'layer' and not shutil.which(name)]
        if find_spec('pypdfium2') is None:
            rows.append('the Python package pypdfium2 is absent')
        if variant.id == 'ocr' and not shutil.which('tesseract'):
            rows.append('the local OCR engine tesseract is absent')
        return rows

    def prepare(self, ctx, case):
        item = next(row for row in json.loads(DATA.read_text(encoding='utf-8'))['cases'] if row['id'] == case.id)
        sources = item.get('sources') or [dict(id='document', title=item['title'], pages=item['pages'], draw=item.get('draw', ()))] + [
            dict(id=f'known-{number}', title=f'Known text {number}', pages=pages) for number, pages in
            enumerate([[page] for page in item.get('known', [])])]
        rows = []
        for source in sources:
            path = ctx.shared / f'{source["id"]}.pdf'
            if source.get('same_as'):
                shutil.copyfile(ctx.shared / f'{source["same_as"]}.pdf', path)
            elif source.get('damaged'):
                path.write_bytes(b'%PDF-1.4\nnot a document\n')
            elif source.get('pages'):
                path.write_bytes(pdf_bytes(source['pages'], source.get('draw', ())))
            if case.input['kind'] == 'scan':
                import pypdfium2

                with pypdfium2.PdfDocument(path) as document:
                    images = [page.render(scale=200 / 72).to_pil().convert('L') for page in document]
                images[0].save(path, 'PDF', resolution=200, save_all=True, append_images=images[1:])
            value = hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else '0' * 64
            rows.append(dict(id=source['id'], path=path.name, sha256='1' * 64 if source.get('wrong_digest') else value,
                             title=source['title'], language=case.input['language']))
        (ctx.shared / 'sources.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8')

    def run(self, ctx, case, variant, state):
        kind, pdf = case.input['kind'], ctx.shared / 'document.pdf'
        if variant.id == 'layout':
            text = ctx.launch(['pdftotext', '-layout', '-enc', 'UTF-8', pdf, '-'], timeout=60).stdout
            return self.answer(case, text.split('\f')[:-1])
        if variant.id == 'layer':
            import pypdfium2

            with pypdfium2.PdfDocument(pdf) as document:
                return self.answer(case, [page.get_textpage().get_text_range().replace('\r', '') for page in document])
        out = ctx.folder / f'out-{ctx.phase}-{ctx.repetition}'
        shutil.rmtree(out, ignore_errors=True)
        sources = ctx.shared / 'sources.jsonl'

        def tool(name, *args):
            done = ctx.launch([sys.executable, '-B', ROOT / 'kb' / name, *args], timeout=240)
            if done.returncode not in (0, 1):
                raise RuntimeError(f'{name}: {done.stderr[-500:]}')
            return done
        if kind == 'figures':
            tool('figures.py', 'find', '--sources', sources, '--out', out, '--workers', 1)
            found = json.loads((out / 'found/document.json').read_text(encoding='utf-8'))
            return dict(figures=[{name: row.get(name) for name in ('number', 'caption', 'page_number', 'mentioned_on_pages')}
                                 for row in found['figures']], raw=found)
        first = tool('pdf_pages.py', '--sources', sources, '--out', out, '--scan-pages', out / 'scan.json', '--jobs', 1)
        if kind == 'duplicates':
            tool('find_duplicates.py', '--sources', sources, '--pages', out / 'pages', '--out', out / 'groups.json')
            groups = json.loads((out / 'groups.json').read_text(encoding='utf-8'))
            return {name: sorted(sorted([row['keep'], *(row.get('skip') or row.get('others') or ())]) for row in groups[name])
                    for name in ('same_file', 'same_title')}
        if kind == 'missing':
            log = [json.loads(line) for line in (out / 'logs/pdf-pages.jsonl').read_text(encoding='utf-8').splitlines()]
            return dict(read=sorted(path.stem for path in (out / 'pages').glob('*.jsonl')), exit_code=first.returncode,
                        unread=sorted({row['source_id'] for row in log}))
        if variant.id == 'ocr':
            tool('ocr_pages.py', '--scan-pages', out / 'scan.json', '--pages', out / 'pages', '--source-list', sources,
                 '--report', out / 'ocr.json', '--workers', 1)
        else:
            tool('page_columns.py', '--pages', out / 'pages', '--source-list', sources)
        pages = [json.loads(line) for line in (out / 'pages/document.jsonl').read_text(encoding='utf-8').splitlines()]
        scans = json.loads((out / 'scan.json').read_text(encoding='utf-8')).get('document', [])
        return dict(self.answer(case, [row['text'] for row in pages]), scan_pages=scans)

    @staticmethod
    def answer(case, pages):
        """Page texts, and the pages that hold each quote after the removal of line ends."""
        texts = [plain(re.sub(r'(\w)-\s*\n\s*(\w)', r'\1\2', page)) for page in pages]
        return dict(pages=pages, quotes=[[number for number, text in enumerate(texts, 1) if quote in text] for quote in case.input['quotes']])

    def score(self, ctx, case, variant, output):
        kind, expected = case.input['kind'], case.expected
        if kind == 'figures':
            found = {row['number']: row for row in output['figures'] if row['number']}
            good = []
            for figure in expected['figures']:
                row = found.get(figure['number'], {})
                got = dict(number=row.get('number'), page=row.get('page_number'), caption=row.get('caption'), mentions=row.get('mentioned_on_pages') or [])
                good.append((f'figure {figure["number"]}', got == figure, figure, got))
            good.append(('count of figures', len(output['figures']) == len(expected['figures']), len(expected['figures']), len(output['figures'])))
            return kb.verdict(good, [kb.rate('evidence.figures', sum(row[1] for row in good[:-1]), len(expected['figures']))], partial=True)
        if kind == 'duplicates':
            checks, same, every = [], 0, 0
            for name in ('same_file', 'same_title'):
                known, got = {tuple(row) for row in expected[name]}, {tuple(row) for row in output[name]}
                checks.append((name, known == got, sorted(known), sorted(got)))
                same, every = same + len(known & got), every + len(known | got)
            return kb.verdict(checks, [kb.rate('evidence.duplicate_groups', same, every)], partial=True)
        if kind == 'missing':
            hidden = [name for name in expected['unread'] if name not in output['unread']]
            return kb.verdict([('sources that the tool reads', output['read'] == expected['read'], expected['read'], output['read']),
                               ('sources that the tool names as unread', not hidden, expected['unread'], output['unread']),
                               ('exit code', output['exit_code'] == 1, 1, output['exit_code'])],
                              [Observation('evidence.hidden_sources', len(hidden))])
        text = plain(re.sub(r'(\w)-\s*\n\s*(\w)', r'\1\2', '\n'.join(output['pages'])))
        known = plain(expected['text'])
        if kind == 'table':
            rows = table_rows('\n'.join(output['pages']), expected['rows'][0])
            cells = [(r, c, value, rows[r][c] if r < len(rows) else None) for r, row in enumerate(expected['rows']) for c, value in enumerate(row)]
            wrong = [cell for cell in cells if cell[2] != cell[3]]
            return kb.verdict([('table cells (row, column, known value, found value)', not wrong, [], wrong)],
                              [kb.rate('evidence.cells', len(cells) - len(wrong), len(cells))])
        edits, words = distance(known, text), distance(known.split(), text.split())
        kept, every = len(sequences(known) & sequences(text)), len(sequences(known))
        limit = SCAN if kind == 'scan' else CHARACTERS
        rows = [kb.rate('evidence.character_error', edits, len(known)), kb.rate('evidence.word_error', words, len(known.split())),
                kb.rate('evidence.word_sequences', kept, every)]
        checks = [('characters', edits <= limit * len(known), f'at most {limit} wrong', f'{edits} edits of {len(known)}'),
                  ('order of the words', kept >= 0.95 * every, f'{every} sequences', f'{kept} sequences')]
        if expected['quotes']:
            wanted = [[row['page']] if row['page'] else [] for row in expected['quotes']]
            good = sum(a == b for a, b in zip(wanted, output['quotes']))
            checks.append(('pages of the quotes', good == len(wanted), wanted, output['quotes']))
            rows.append(kb.rate('evidence.exact_pages', good, len(wanted)))
        if kind == 'scan' and variant.id == 'pipeline' and output['scan_pages'] == [1]:
            score = kb.verdict(checks, rows)
            score.outcome = 'abstained'    # the pipeline names the page as a page without text
            return score
        return kb.verdict(checks, rows)


SUITES = [Evidence()]
