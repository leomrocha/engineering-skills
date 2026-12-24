"""Read the pages without a text layer with the local Tesseract program and update the page files.

Input: the scan page list of kb/pdf_pages.py ({source_id: [page, ...]}), the page files (pages/SOURCE_ID.jsonl) and
the source lists. Each page is rendered with pypdfium2 and read by `tesseract`. A page with a mean word confidence
of --min-confidence or more receives the text, page_kind `body`, read_by `ocr`, ocr_confidence and text_changed
true. A page below the limit keeps its row and goes to the report as `low_confidence`. The script writes no
database.
"""
import argparse
import csv
import hashlib
import io
import json
import os
import subprocess
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

TESSERACT_LANGUAGES = {'en': 'eng', 'fr': 'fra', 'de': 'deu', 'es': 'spa', 'it': 'ita', 'pt': 'por', 'nl': 'nld',
                       'ja': 'jpn', 'ru': 'rus', 'zh': 'chi_sim'}


def installed_languages():
    out = subprocess.run(['tesseract', '--list-langs'], capture_output=True, text=True, check=True).stdout
    return set(out.split('\n')[1:]) - {''}


def tesseract_language(tag, installed):
    """Tesseract code of a language tag; English when the tag is unknown or its data is not installed."""
    code = TESSERACT_LANGUAGES.get((tag or '').split('-')[0].lower(), 'eng')
    return code if code in installed else 'eng'


def text_of_tsv(tsv):
    """Text with line and paragraph breaks, and the mean word confidence, of a Tesseract TSV output."""
    lines, confidences = {}, []
    for row in csv.DictReader(io.StringIO(tsv), delimiter='\t', quoting=csv.QUOTE_NONE):
        word = (row.get('text') or '').strip()
        if row.get('level') != '5' or not word:
            continue
        key = tuple(int(row[k]) for k in ('block_num', 'par_num', 'line_num'))
        lines.setdefault(key, []).append(word)
        confidences.append(float(row['conf']))
    out, previous = [], None
    for key in sorted(lines):
        if previous is not None and key[:2] != previous[:2]:
            out.append('')
        out.append(' '.join(lines[key]))
        previous = key
    return '\n'.join(out), round(sum(confidences) / len(confidences), 1) if confidences else 0.0


def read_page(job):
    """(source_id, page, text, confidence, error) of one page."""
    source_id, path, page, language, dpi = job
    try:
        import pypdfium2
        document = pypdfium2.PdfDocument(path)
        image = document[page - 1].render(scale=dpi / 72).to_pil().convert('L')
        buffer = io.BytesIO()
        image.save(buffer, 'PNG')
        run = subprocess.run(['tesseract', '-', '-', '-l', language, '--dpi', str(dpi), 'tsv'], input=buffer.getvalue(),
                             capture_output=True, timeout=300, check=True, env={**os.environ, 'OMP_THREAD_LIMIT': '1'})
        text, confidence = text_of_tsv(run.stdout.decode('utf-8', 'replace'))
        return source_id, page, text, confidence, None
    except Exception as error:  # one page stops no other page
        return source_id, page, '', 0.0, f'{type(error).__name__}: {error}'


def update_rows(rows, results, min_confidence, min_characters=30):
    """Update the rows of one source in place. Return the page numbers per state."""
    states = {'read': [], 'low_confidence': [], 'no_text': [], 'failed': []}
    for row in rows:
        result = results.get(row.get('page_number'))
        if result is None:
            continue
        text, confidence, error = result
        state = ('failed' if error else 'no_text' if len(text.strip()) < min_characters
                 else 'low_confidence' if confidence < min_confidence else 'read')
        states[state].append(row['page_number'])
        if state == 'read':
            row.update(text=text, sha256=hashlib.sha256(text.encode()).hexdigest(), page_kind='body', read_by='ocr',
                       ocr_confidence=confidence, text_changed=True)
    return states


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--scan-pages', type=Path, required=True)
    parser.add_argument('--pages', type=Path, required=True, help='folder of the page files')
    parser.add_argument('--source-list', type=Path, action='append', required=True)
    parser.add_argument('--languages', type=Path, help='output of kb/detect_languages.py')
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--dpi', type=int, default=300)
    parser.add_argument('--min-confidence', type=float, default=70.0)
    parser.add_argument('--workers', type=int, default=os.cpu_count())
    args = parser.parse_args(argv)
    sources, registered = {}, {}
    for source_list in args.source_list:
        for line in source_list.read_text(encoding='utf-8').splitlines():
            if line.strip():
                entry = json.loads(line)
                registered.setdefault(entry['id'], entry.get('sha256'))
                sources.setdefault(entry['id'], (os.path.normpath(source_list.parent / entry['path']), entry.get('language')))
    detected = {row['source_id']: row.get('language') for row in
                (json.loads(args.languages.read_text(encoding='utf-8')) if args.languages else [])}
    installed = installed_languages()
    wanted, jobs, report, revisions = json.loads(args.scan_pages.read_text()), [], {}, {}
    for source_id, pages in wanted.items():
        if source_id not in sources:
            report[source_id] = {'error': 'absent in the source lists'}
            continue
        path, tag = sources[source_id]
        try:
            with open(path, 'rb') as pdf:
                revisions[source_id] = hashlib.file_digest(pdf, 'sha256').hexdigest()
            if registered[source_id] and registered[source_id] != revisions[source_id]:
                raise ValueError('the PDF differs from the register')
        except (ValueError, OSError) as exc:
            report[source_id] = {'error': str(exc)}
            continue
        tag = tag or detected.get(source_id)
        tag = tag[0] if isinstance(tag, list) and tag else tag
        jobs += [(source_id, path, page, tesseract_language(tag, installed), args.dpi) for page in pages]
    results = {}
    with ProcessPoolExecutor(args.workers) as pool:
        for source_id, page, text, confidence, error in pool.map(read_page, jobs):
            results.setdefault(source_id, {})[page] = (text, confidence, error)
    for source_id, pages in results.items():
        target = args.pages / f'{source_id}.jsonl'
        try:
            rows = [json.loads(line) for line in target.read_text(encoding='utf-8').splitlines()]
            with open(sources[source_id][0], 'rb') as pdf:
                if hashlib.file_digest(pdf, 'sha256').hexdigest() != revisions[source_id]:
                    raise ValueError('the PDF changed during OCR')
            if any(row.get('source_sha256') != revisions[source_id] for row in rows):
                raise ValueError('the cached pages lack a matching source digest')
        except (OSError, ValueError, AttributeError) as exc:
            report[source_id] = {'error': str(exc)}
            continue
        report[source_id] = update_rows(rows, pages, args.min_confidence)
        errors = {page: value[2] for page, value in pages.items() if value[2]}
        if errors:
            report[source_id]['errors'] = errors
        temporary = target.with_suffix('.jsonl.tmp')
        temporary.write_text(''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in rows), encoding='utf-8')
        os.replace(temporary, target)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print(json.dumps({state: sum(len(r.get(state, [])) for r in report.values())
                      for state in ('read', 'low_confidence', 'no_text', 'failed')}))


if __name__ == '__main__':
    main()
