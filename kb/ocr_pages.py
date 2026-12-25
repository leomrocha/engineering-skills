"""Read the pages without a text layer into the page files, through a DoclingDocument file for each source.

Input: the scan page list of kb/pdf_pages.py ({source_id: [page, ...]}), the page files (pages/SOURCE_ID.jsonl) and the
source lists. kb/docling_convert.py converts each source of the list one time (folder --converted, with Tesseract for the
scan pages). A source with a finished conversion needs no new run. kb/document_items.py gives the text of each page.

Each page keeps its OCR text, ocr_confidence (0 to 100), ocr_state, docling_sha256 and read_by `ocr`:
  read              the confidence is --min-confidence or more. The page receives page_kind `body`.
  low_confidence    the confidence is below the limit. The page keeps its page kind.
  short             the text has fewer than 30 characters. The page keeps its page kind.
                    A reading without a text also has this state in the page file; the report lists it under no_text.
  failed            the page keeps its text and receives ocr_error.
A page with the OCR text also has text_state, word_share, missing_words and, when present, added_lines and unit_candidates
(kb/document_items.py). ocr_language names the language data of the reading. ocr_language_absent names the language of the
source when the computer has no data for it. The report lists the pages of each state. Its key `texts` holds page,
ocr_state, ocr_confidence and text of each page with the state low_confidence or short and a text. The printed key `missing`
names these pages and each absent language. The script writes no database.
"""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path

TESSERACT_LANGUAGES = {'en': 'eng', 'fr': 'fra', 'de': 'deu', 'es': 'spa', 'it': 'ita', 'pt': 'por', 'nl': 'nld',
                       'ja': 'jpn', 'ru': 'rus', 'zh': 'chi_sim'}

# Fields of a page line that describe its text. A row takes them with the text.
TEXT_FIELDS = ('text_state', 'word_share', 'missing_words', 'added_lines', 'unit_candidates')
# Fields of a page line that describe its reading. A row takes them with each reading.
READING_FIELDS = 'ocr_language', 'ocr_language_absent'
MIN_CONFIDENCE = 70.0
MIN_CHARACTERS = 30


def tesseract_language(tag, installed):
    """Tesseract code of a language tag; English when the tag is unknown or its data is not installed."""
    code = TESSERACT_LANGUAGES.get((tag or '').split('-')[0].lower(), 'eng')
    return code if code in installed else 'eng'


CJK = re.compile(r'[\u3000-\u30ff\u3400-\u9fff\uf900-\ufaff\uff00-\uffef]')


def join_words(words):
    """Join the words of one line. Two words that meet at Japanese or Chinese characters get no space."""
    text = ''
    for word in words:
        text += word if not text or CJK.match(text[-1]) and CJK.match(word[:1]) else ' ' + word
    return text


def ocr_state(text, confidence, min_confidence=MIN_CONFIDENCE, min_characters=MIN_CHARACTERS):
    """`short` for a text below the character limit, `low_confidence` below the confidence limit, else `read`."""
    return ('short' if len(text.strip()) < min_characters else 'low_confidence' if confidence < min_confidence
            else 'read')


def update_rows(rows, results, min_confidence=MIN_CONFIDENCE, min_characters=MIN_CHARACTERS, docling_sha256=None):
    """Update the rows of one source in place. Return the page numbers per state, and `texts`: page, ocr_state,
    ocr_confidence and text of each page whose reading has a text and the state `low_confidence` or `short`.

    Each page keeps its OCR text, its confidence and its `ocr_state`. Only a page with the state `read` receives the page
    kind `body`. A page with the state `low_confidence` or `short` keeps its page kind. When such a page holds a text, the
    OCR text goes to `ocr_text`. A text that the OCR text replaces goes to `replaced_text`. A failed page keeps its text
    and receives the error. A result can hold a fourth value: the READING_FIELDS, and the TEXT_FIELDS of the OCR text. The
    row takes the TEXT_FIELDS when it holds that text.
    """
    states = {'read': [], 'low_confidence': [], 'short': [], 'no_text': [], 'failed': [], 'texts': []}
    for row in rows:
        result = results.get(row.get('page_number'))
        if result is None:
            continue
        text, confidence, error, *fields = result
        if error:
            states['failed'].append(row['page_number'])
            row.update(ocr_state='failed', ocr_error=error)
            continue
        state = ocr_state(text, confidence, min_confidence, min_characters)
        states[state if text.strip() else 'no_text'].append(row['page_number'])
        if state != 'read' and text.strip():
            states['texts'].append(dict(page=row['page_number'], ocr_state=state, ocr_confidence=confidence, text=text))
        row.pop('ocr_error', None)
        row.update(ocr_state=state, ocr_confidence=confidence, read_by='ocr')
        if docling_sha256:
            row.update(docling_sha256=docling_sha256, method='docling')
        found = fields[0] if fields else {}
        row.update({name: found[name] for name in READING_FIELDS if name in found})
        if state == 'read':
            row['page_kind'] = 'body'
        prior = row.get('text') or ''
        if state != 'read' and prior.strip():
            row['ocr_text'] = text
        elif text.strip() and text != prior:
            if prior.strip():
                row['replaced_text'] = prior
            row.update(text=text, sha256=hashlib.sha256(text.encode()).hexdigest(), text_changed=True)
        if fields and row.get('text', '') == text:
            for name in TEXT_FIELDS:
                row.pop(name, None)
            row.update({name: found[name] for name in TEXT_FIELDS if name in found})
    return states


def page_results(converted, source_id, path, digest, pages):
    """({page: (text, confidence, error, TEXT_FIELDS and READING_FIELDS of the line)}, SHA-256 of the DoclingDocument) from the finished conversion of a source."""
    import document_items
    lines = document_items.page_lines(converted, source_id, path, digest)
    if not lines:
        raise ValueError('no finished conversion of this file')
    results = {}
    for page in pages:
        line = lines.get(page)
        if line is None:
            results[page] = '', 0.0, 'the document has no such page'
        else:
            results[page] = (line['text'], line.get('ocr_confidence') or 0.0, line.get('error'),
                             {name: line[name] for name in (*TEXT_FIELDS, *READING_FIELDS) if name in line})
    return results, next(iter(lines.values()))['docling_sha256']


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--scan-pages', type=Path, required=True)
    parser.add_argument('--pages', type=Path, required=True, help='folder of the page files')
    parser.add_argument('--source-list', type=Path, action='append', required=True)
    parser.add_argument('--languages', type=Path, help='output of kb/detect_languages.py')
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--converted', type=Path, help='folder --out of kb/docling_convert.py (default: converted beside --pages)')
    parser.add_argument('--min-confidence', type=float, default=MIN_CONFIDENCE)
    parser.add_argument('--workers', type=int, choices=(1, 2, 3), default=1)
    parser.add_argument('--device', choices=('auto', 'cpu', 'mps', 'cuda'), default='auto')
    args = parser.parse_args(argv)
    import docling_convert
    converted = args.converted or args.pages.parent / 'converted'
    sources, registered = {}, {}
    for source_list in args.source_list:
        for line in source_list.read_text(encoding='utf-8').split('\n'):
            if line.strip():
                entry = json.loads(line)
                registered.setdefault(entry['id'], entry.get('sha256'))
                sources.setdefault(entry['id'], (os.path.normpath(source_list.parent / entry['path']), entry.get('language')))
    detected = {row['source_id']: row.get('language') for row in
                (json.loads(args.languages.read_text(encoding='utf-8')) if args.languages else [])}
    wanted, jobs, report, revisions, missing = json.loads(args.scan_pages.read_text()), [], {}, {}, []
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
        jobs.append(dict(path=path, source_id=source_id, out=str(converted), language=tag or None,
                         registered=revisions[source_id], device=args.device, scan_pages=tuple(pages)))

    def log(record):
        if record['event'] == 'error':
            report[record['source_id']] = {'error': record['error']}
    docling_convert.run_jobs(jobs, args.workers, log)
    for source_id in (job['source_id'] for job in jobs):
        if source_id in report:
            continue
        target, path = args.pages / f'{source_id}.jsonl', sources[source_id][0]
        try:
            rows = [json.loads(line) for line in target.read_text(encoding='utf-8').split('\n') if line.strip()]
            with open(path, 'rb') as pdf:
                if hashlib.file_digest(pdf, 'sha256').hexdigest() != revisions[source_id]:
                    raise ValueError('the PDF changed during OCR')
            if any(row.get('source_sha256') != revisions[source_id] for row in rows):
                raise ValueError('the cached pages lack a matching source digest')
            pages, document = page_results(converted, source_id, path, revisions[source_id], wanted[source_id])
        except (OSError, ValueError, AttributeError) as exc:
            report[source_id] = {'error': str(exc)}
            continue
        report[source_id] = update_rows(rows, pages, args.min_confidence, docling_sha256=document)
        language = next((value[3] for value in pages.values() if len(value) > 3 and 'ocr_language' in value[3]), {})
        report[source_id].update({name: language[name] for name in READING_FIELDS if name in language})
        if language.get('ocr_language_absent'):
            missing.append(f"{source_id}: the computer has no OCR data for the language {language['ocr_language_absent']}; "
                           f"the reading used {language['ocr_language'] or 'none'}")
        if report[source_id]['texts']:
            missing.append(f"{source_id}: the text of the pages {', '.join(str(row['page']) for row in report[source_id]['texts'])} "
                           'is short or has a low confidence; the report gives each text under texts')
        errors = {page: value[2] for page, value in pages.items() if value[2]}
        if errors:
            report[source_id]['errors'] = errors
        docling_convert.write_atomic(target, ''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in rows))
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print(json.dumps({**{state: sum(len(r.get(state, [])) for r in report.values())
                         for state in ('read', 'low_confidence', 'short', 'no_text', 'failed')},
                      **({'missing': missing} if missing else {})}, ensure_ascii=False))


if __name__ == '__main__':
    main()
