"""Write the text of each PDF page as JSON Lines files. The script writes no database.

For each PDF source of the source lists the script writes ``OUT/pages/SOURCE_ID.jsonl`` with one line per physical
page. A page that ``discovery_record`` holds keeps the stored text and gets the method ``discovery_record``. Each other page
gets its text from the DoclingDocument of the source (``kb/document_items.py`` page_lines): the text in reading order, with
the rows of the tables. Its line has the method ``docling`` and the fields ``docling_sha256``, ``text_state``,
``word_share``, ``missing_words`` and, when present, ``second_text``, ``added_lines``, ``unit_candidates``, ``error`` and the
fields of an OCR page.

The script converts each PDF source that needs a page and has no finished conversion of its digest, with
``kb/docling_convert.py`` and into the folder ``--converted`` (default ``OUT/converted``). One conversion runs at a time.
A PDF without a usable conversion, and a page that the document lacks, get the method of ``kb/discovery.py``
(``pdftotext -layout``), and the log names the cause. When that command fails on a page, the script reads the PDF text layer
with ``pypdfium2`` and logs the page. The field ``method`` of a line names the reader. A page that no reader can read has an
empty text and the field ``error``.

Page kinds: ``body``, ``contents``, ``index``, ``blank`` and ``no_text``. A ``no_text`` page has fewer than 30
characters and shows an image or a drawing, or an OCR text with the state ``low_confidence``, ``short`` or ``failed``. A ``blank`` page shows nothing except a page number or a blank notice.

After the page file, the script writes ``OUT/pages/SOURCE_ID.meta.json``: ``source_id``, ``source_sha256``,
``page_count``, ``pages_sha256``, ``tools`` (name to version) and ``options`` (with ``methods``: the count of the pages of
each reader, and ``docling_sha256``). A page file without a meta file gets one
with ``method`` ``unknown``.

A restart reads the PDF again only for the pages without a verified line. A line is verified when its ``source_sha256``
is the digest of the PDF and its ``sha256`` is the digest of its text. Text of kb/ocr_pages.py or kb/page_columns.py
stays too, and so does the text of an earlier tool version: the meta file keeps the versions of the reading.
``--force`` reads each page again. After a change of the PDF, the script moves the earlier page file to
``OUT/pages/earlier/`` and reads all pages. A line whose text differs from its ``sha256`` stops the source.

The script writes a temporary name first and renames it.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collection_store import lock_wait, name_unread  # noqa: E402
import discovery  # noqa: E402

SHORT_TEXT = 30
CHUNK = 100
IMAGE_AREA = 0.02   # smallest part of the page that an image covers when the page shows an image
LAYOUT, TEXT_LAYER, STORED = 'pdftotext -layout', 'pypdfium2 text layer', 'discovery_record'   # values of method
INK_AREA = 0.01     # smallest part of the page with drawn pixels when the page shows a drawing

BLANK_NOTICE = re.compile(
    r'(intentionally (left )?blank|laiss[ée]e? (intentionnellement )?(en )?(blanche?|vide)|absichtlich (frei|leer)|'
    r'dejada? en blanco|lasciata (intenzionalmente )?(in )?bianc[ao]|deixada em branco)', re.I)
CONTENTS_TITLE = re.compile(
    r'^\s*(table of )?contents\s*(\(?continued\)?)?\s*$|^\s*(list of (figures|tables)|table des mati[èe]res|sommaire|'
    r'liste des (figures|tableaux)|inhalt(sverzeichnis)?|(abbildungs|tabellen)verzeichnis|[íi]ndice( general| geral)?|'
    r'tabla de contenidos?|contenidos?|sommario|indice generale|sum[áa]rio|lista de (figuras|tablas|tabelas))\s*$', re.I)
INDEX_TITLE = re.compile(
    r'^\s*(\d{1,4}[\s|■•]+)?((subject |general |main |author |alphabetical )?index|索引|(stichwort|sach)(verzeichnis|register)|sachregister|'
    r'index alphab[ée]tique|[íi]ndice (alfab[ée]tico|anal[íi]tico|remissivo|onom[áa]stico)|indice analitico)([\s|■•]+\d{1,4})?\s*$', re.I)
CONTENTS_LINE = re.compile(r'(\.{3}|(\. ){3}|…|\s{3})\s*(\d{1,4}|[ivxl]{1,7}|\d+-\d+)\s*$')
LEADER_LINE = re.compile(r'(\.{4}|(\. ){4}|…{2})\s*(\d{1,4}|[ivxl]{1,7}|\d+-\d+)\s*$')
INDEX_LINE = re.compile(r'[^\d\s,][,\s]\s*\d{1,4}([-–]\d{1,4})?(\s*,\s*\d{1,4}([-–]\d{1,4})?)*$')
PAGE_NUMBERS = re.compile(r'[,\s]\s*\d{1,4}([-–]\d{1,4})?(\s*,\s*\d{1,4}([-–]\d{1,4})?)*$')
ORDER_SHARE, OTHER_NUMBERS, DIFFERENT_WORDS = .6, .3, .3      # measured on 163 stored index pages without a title
COLUMN_GAP = re.compile(r'(?:^|(?<=\S)) {2,}(?=\S)')
TABLE_SHARE, PROSE_SHARE, ENTRIES = .7, .3, 4      # measured on 470 stored pages with two columns
BULLETS = '•–*▪'
RUNNING_TEXT = re.compile(r'[^\W\d_]{2,}[.;:?!] +[^\W\d_]|[^\W\d_]{2,}[-‐]$')
LINE_END = 60       # characters at the end of a line that the line patterns read; long gaps stay cheap


def utc_now():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def text_sha256(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def read_sources(paths):
    """Return the source rows of the lists in their order. The first row of a repeated ID stays."""
    rows = {}
    for path in map(Path, paths):
        for line in path.read_text(encoding='utf-8').splitlines():
            if line.strip():
                row = json.loads(line)
                row['file'] = str((path.parent / row['path']).resolve())
                rows.setdefault(row['id'], row)
    return list(rows.values())


def is_pdf(row):
    return row['file'].lower().endswith('.pdf')


def is_index_list(text):
    """True for the entries of an index without a title. The rows of a table (`M10 steel 120`) also end with a number.

    The entries of an index have different words, few of them hold a number before the page numbers, and their first letters
    follow the alphabet down each column. A subentry breaks the order, so ORDER_SHARE is far below 1.
    """
    lines = text.expandtabs(8).split('\n')
    middle, columns, other, words = .4 * max(map(len, lines)), ([], []), 0, []
    for line in lines:
        for entry in re.finditer(r'\S+(?:\s{1,2}\S+)*', line):
            if len(entry[0]) < 70 and INDEX_LINE.search(entry[0][-LINE_END:]):
                name = PAGE_NUMBERS.sub('', entry[0])
                other += any(map(str.isdigit, name))
                folded = ''.join(c for c in unicodedata.normalize('NFKD', name.casefold()) if c.isalpha())
                if folded:
                    words.append(folded)
                    columns[entry.start() > middle].append(folded[0])
    pairs = [pair for column in columns for pair in zip(column, column[1:])]
    return bool(pairs) and (sum(a <= b for a, b in pairs) >= ORDER_SHARE * len(pairs) and other <= OTHER_NUMBERS * len(words)
                            and len(set(words)) >= DIFFERENT_WORDS * len(words))


def classify_text(text, page=1, total=1):
    """Return the kind of a page from its text. The caller handles pages with almost no text."""
    lines = [line for line in text.splitlines() if line.strip()]
    if len(text) < 200 and BLANK_NOTICE.search(text):
        return 'blank'
    if len(lines) < 4:
        return 'body'
    head = lines[:4]
    leaders = sum(bool(LEADER_LINE.search(line.rstrip()[-LINE_END:])) for line in lines) / len(lines)
    numbered = sum(bool(CONTENTS_LINE.search(line.rstrip()[-LINE_END:])) for line in lines) / len(lines)
    if leaders >= .4 or any(map(CONTENTS_TITLE.search, head)) and max(leaders * 2, numbered) >= .4:
        return 'contents'
    entries = [part for line in lines for part in re.split(r'\s{3,}', line.strip()) if part]
    indexed = sum(len(entry) < 70 and bool(INDEX_LINE.search(entry[-LINE_END:])) for entry in entries) / len(entries)
    if any(map(INDEX_TITLE.search, head)) and indexed >= .3 or (
            page > total * .7 and indexed >= .6 and len(entries) > 20 and is_index_list(text)):
        return 'index'
    return 'body'


def aligned_rows(pairs):
    """Return ``(state, share)`` for the lines of two columns, given as (left text, right text).

    A side starts an entry when its text starts with a capital letter, a digit or a bullet mark, or after a line that is
    empty on both sides. ``share`` is the number of lines where both sides start an entry, divided by the number of lines
    where one side or both sides start one.
      table    both columns hold the cells of the same rows: a share of TABLE_SHARE or more and ENTRIES common starts.
      prose    two independent columns: a share below PROSE_SHARE or fewer than ENTRIES common starts, a script with capital
               letters, and running text on both sides (a sentence that ends inside a line, or a hyphen at a line end).
      unclear  each other page.
    """
    both = one = cased = 0
    running, before = [0, 0], ('', '')
    for pair in pairs:
        if any(pair):
            after_gap = before is not None and not any(before)
            starts = [bool(side) and (after_gap or side[0].isupper() or side[0].isdigit() or side[0] in BULLETS) for side in pair]
            both += all(starts)
            one += any(starts)
            cased += all(side and (side[0].isdigit() or side[0].lower() != side[0].upper()) for side in pair)
            running = [count + bool(side and RUNNING_TEXT.search(side)) for count, side in zip(running, pair)]
        before = pair
    share = both / one if one else 0.0
    if share >= TABLE_SHARE and both >= ENTRIES:
        return 'table', share
    prose = (share < PROSE_SHARE or both < ENTRIES) and 2 * cased >= sum(map(all, pairs)) and min(running) >= 2
    return 'prose' if prose else 'unclear', share


def reading_text(text):
    """Return ``(text, columns, state)`` with the left column before the right column on a page with two text columns.

    ``pdftotext -layout`` writes both columns on one line, so a sentence of one column has parts of the other column
    between its lines. The state is the one of ``aligned_rows``. A table keeps its rows: the function returns its text
    without a change and ``columns`` 1. The state ``unclear`` says that the reader needs the text of the layout too. Each
    page without two columns returns without a change, with ``columns`` 1 and an empty state.
    """
    lines = [line.rstrip() for line in text.expandtabs(8).split('\n')]
    width = max(map(len, lines), default=0)
    used = [line for line in lines if len(line) > width * .3]
    if width < 60 or len(used) < 12:
        return text, 1, ''
    starts = Counter()
    for line in used:
        starts.update({gap.end() for gap in COLUMN_GAP.finditer(line) if .35 * width <= gap.end() <= .65 * width})
    if not starts:
        return text, 1, ''
    start = max(starts, key=lambda column: sum(starts[column + step] for step in (-1, 0, 1)))

    def split(line):
        gaps = [gap for gap in COLUMN_GAP.finditer(line) if abs(gap.end() - start) <= 6]
        if not gaps:
            return None
        gap = min(gaps, key=lambda found: abs(found.end() - start))
        return line[:gap.start()], line[gap.end():]
    pairs = [pair for pair in map(split, used) if pair and pair[0].strip()]
    if len(pairs) < .5 * len(used) or min(
            sum(len(' '.join(pair[side].split())) for pair in pairs) / len(pairs) for side in (0, 1)) < start * .5:
        return text, 1, ''
    rows = [split(line) or ((line, '') if len(line) <= start else None) for line in lines]
    state = aligned_rows([tuple(side.strip() for side in row) for row in rows if row])[0]
    if state == 'table':
        return text, 1, state
    result, left, right = [], [], []

    def flush():
        result.extend(left + right)
        left.clear()
        right.clear()
    for line in lines:
        pair = split(line)
        if pair:
            left.append(pair[0])
            right.append(pair[1])
        elif len(line) <= start:
            left.append(line)
            right.append('')
        else:
            flush()
            result.append(line)
    flush()
    return '\n'.join(result), 2, state


def shows_picture(document, page_number):
    """Return true when the page shows an image or a drawing. A page rule or a page number is no drawing."""
    import pypdfium2.raw as raw
    page = document[page_number - 1]
    try:
        width, height = page.get_size()
        kinds, image_area = set(), 0
        for item in page.get_objects(max_depth=3):
            kinds.add(item.type)
            if item.type == raw.FPDF_PAGEOBJ_IMAGE:
                left, bottom, right, top = item.get_bounds() if hasattr(item, 'get_bounds') else item.get_pos()
                image_area += max(0, right - left) * max(0, top - bottom)
        if not kinds & {raw.FPDF_PAGEOBJ_IMAGE, raw.FPDF_PAGEOBJ_PATH, raw.FPDF_PAGEOBJ_SHADING, raw.FPDF_PAGEOBJ_FORM}:
            return False
        bitmap = page.render(scale=min(1, 400 / max(width, height, 1)), grayscale=True)
        counts = bitmap.to_pil().convert('L').histogram()
        ink = 1 - max(sum(counts[max(0, level - 8):level + 9]) for level in range(256)) / max(sum(counts), 1)
        return ink >= INK_AREA or image_area >= IMAGE_AREA * width * height and ink >= INK_AREA / 5
    finally:
        page.close()


def read_missing(path, pages, method, log):
    """Return ``(texts, methods, errors)`` by page. ``method`` is the pdftotext command, or None for the PDF text layer.
    ``methods`` holds the reader of each page. A page without a readable text has an error and no text."""
    texts, errors = {}, {}
    pages = sorted(pages)
    runs = []
    for page in pages if method else []:
        if runs and page == runs[-1][-1] + 1 and len(runs[-1]) < CHUNK:
            runs[-1].append(page)
        else:
            runs.append([page])
    for run in runs:
        try:
            texts.update(discovery._range_page_text(path, run[0], run[-1], method))
        except Exception as range_error:
            log(run[0], 'range', range_error, f'pages {run[0]}-{run[-1]}, each page read alone')
            for page in run:
                try:
                    texts[page] = discovery._single_page_text(path, page, method)
                except Exception as error:
                    log(page, 'page', error, 'PDF text layer read')
    methods = dict.fromkeys(texts, LAYOUT)
    left = [page for page in pages if page not in texts]
    if left:
        import pypdfium2
        with pypdfium2.PdfDocument(path) as document:
            for page in left:
                methods[page] = TEXT_LAYER
                try:
                    handle = document[page - 1]
                    texts[page] = handle.get_textpage().get_text_range().replace('\r\n', '\n').strip()
                    handle.close()
                except Exception as error:
                    log(page, 'page', error, 'no text')
                    errors[page] = f'{type(error).__name__}: {error}'[:500]
    return texts, methods, errors


def stored_pages(database, source_id, source_sha256=None):
    """Return the stored page texts of a source. A stored page of another file digest does not count."""
    if not database:
        return {}
    with closing(sqlite3.connect(Path(database).resolve().as_uri() + '?mode=ro', uri=True, timeout=lock_wait())) as db:
        rows = db.execute('SELECT page_number, content, source_sha256 FROM discovery_record '
                          'WHERE source_id=? AND page_number IS NOT NULL ORDER BY page_number', (source_id,)).fetchall()
    return {page: content for page, content, sha in rows if not source_sha256 or sha == source_sha256}


def write_atomic(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f'.{path.name}.{os.getpid()}.tmp')
    temporary.write_text(text, encoding='utf-8')
    os.replace(temporary, path)


def tool_versions(seconds=300):
    """Name to version of the readers of this computer. seconds: the time limit of pdftotext, and 0 sets no limit."""
    import pypdfium2
    versions, command = {'pypdfium2': str(pypdfium2.version.PYPDFIUM_INFO)}, shutil.which('pdftotext')
    if command:
        answer = subprocess.run([command, '-v'], capture_output=True, text=True, timeout=seconds or None)
        versions['pdftotext'] = ((answer.stderr or answer.stdout).splitlines() or ['unknown'])[0].strip()
    return versions


def verified_lines(target, digest):
    """Return the lines of a page file by page number, or None when the file belongs to another PDF. A line without
    ``source_sha256`` has no recorded PDF. A line whose text differs from its digest raises ValueError."""
    lines, known = {}, set()
    for text in target.read_text(encoding='utf-8').split('\n'):
        if text.strip():
            line = json.loads(text)
            if line.get('sha256', text_sha256(line['text'])) != text_sha256(line['text']):
                raise ValueError('page identity differs; review the source before using --force')
            known.add(line.get('source_sha256', digest))
            lines[line['page_number']] = line
    return lines if known <= {digest} else None


def meta_path(target):
    return target.with_name(target.name.removesuffix('.jsonl') + '.meta.json')


def write_meta(target, source_id, digest, total, tools, options):
    write_atomic(meta_path(target), json.dumps(dict(
        source_id=source_id, source_sha256=digest, page_count=total, pages_sha256=discovery._digest(target),
        tools=tools, options=options), ensure_ascii=False, indent=1) + '\n')


def read_state(row, database, target, force):
    """The state of one source before the reading: digest, kept lines by page (None for the page file of another PDF),
    meta, page count, stored texts by page and the pages without a text."""
    import pypdfium2
    digest = discovery._digest(row['file'])
    if row.get('sha256') and digest != row['sha256']:
        raise ValueError('the file digest differs from the source list')
    kept, meta = {}, None
    if target.exists() and not force:
        kept = verified_lines(target, digest)
        meta = json.loads(meta_path(target).read_text(encoding='utf-8')) if meta_path(target).exists() else None
        if meta and meta['source_sha256'] != digest:
            kept, meta = None, None
    with pypdfium2.PdfDocument(row['file']) as document:
        total = len(document)
    pages = set(range(1, total + 1))
    if kept is not None and kept.keys() == pages:
        return digest, kept, meta, total, {}, []
    if kept and (kept.keys() - pages or not any('source_sha256' in line for line in kept.values())):
        kept = None
    stored = stored_pages(database, row['id'], digest)
    return digest, kept, meta, total, stored, sorted(pages - stored.keys() - (kept or {}).keys())


def conversion_digest(row, database, out, converted, force):
    """The digest of a source that needs a page and has no finished conversion, else None. A source that no reader opens
    needs no conversion: build_source reports it."""
    import docling_convert
    try:
        digest, *_, missing = read_state(row, database, Path(out) / 'pages' / f"{row['id']}.jsonl", force)
    except Exception:
        return None
    return digest if missing and docling_convert.finished(converted, row['id'], digest=digest) is None else None


def convert_sources(rows, database, out, converted, force, pool, languages=None, workers=1, device='auto'):
    """Convert the sources that need it with the local models. Return the counts of the runs and {source ID: error}."""
    import docling_convert
    digests = pool.map(conversion_digest, rows, *([value] * len(rows) for value in (database, out, converted, force)))
    jobs, errors = [], {}
    for row, digest in zip(rows, digests):
        if digest:
            language = row.get('language') or (languages or {}).get(row['id'])
            jobs.append(dict(path=row['file'], source_id=row['id'], out=str(converted), registered=digest, device=device,
                             language=(language[0] if isinstance(language, list) and language else language) or None))
    if not jobs:
        return dict(converted=0, partial=0, failed=0), errors
    path = Path(converted) / 'logs' / 'docling-convert.jsonl'
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8') as stream:
        def log(record):
            stream.write(json.dumps(dict(time=utc_now(), **record), ensure_ascii=False) + '\n')
            stream.flush()
            if record['event'] == 'error':
                errors[record['source_id']] = record['error']
        return docling_convert.run_jobs(jobs, workers, log), errors


def docling_lines(row, converted, digest, total):
    """({page: line}, run record, {page: layout text}) of the finished conversion of a source, or empty values. A page that
    failed without a text gives no line: the other readers get it."""
    import docling_convert
    import document_items
    record = docling_convert.finished(converted, row['id'], digest=digest)
    if record is None:
        return {}, None, {}
    lines = document_items.page_lines(converted, row['id'], row['file'], digest)
    lines = {page: line for page, line in lines.items() if line['text'].strip() or line.get('read_by') or not line.get('error')}
    return lines, record, document_items.pdf_texts(row['file'], total)


def renew_index_kinds(lines, path, total):
    """Classify the kept pages of the kind index again. Return the count of the pages that get another kind. The kinds of
    an image reading stay. A page of a conversion needs its layout text, which the function reads from the PDF file."""
    import document_items
    layout, changed = None, 0
    for line in lines:
        if line.get('page_kind') != 'index' or line.get('ocr_state') or line.get('read_by') not in (None, 'reading_order'):
            continue
        kind = classify_text(line.get('layout_text') or line['text'], line['page_number'], total)
        if kind != 'index' and line.get('method') == 'docling':
            layout = document_items.pdf_texts(path, total) if layout is None else layout
            kind = classify_text(layout.get(line['page_number']) or line['text'], line['page_number'], total)
        if kind != 'index':
            line['page_kind'] = kind
            changed += 1
    return changed


def build_source(row, database, out, force=False, converted=None):
    """Write the page file of one source. Return its counts and its log lines. converted: the output folder of
    kb/docling_convert.py (default: OUT/converted). The function reads a finished conversion and starts none; the key
    conversion_error of row names the cause of an absent one."""
    import pypdfium2
    from document_items import NO_TEXT_STATES
    converted = Path(converted or Path(out) / 'converted')
    source_id, target = row['id'], Path(out) / 'pages' / f"{row['id']}.jsonl"
    result = {'source_id': source_id, 'pages': 0, 'added': 0, 'incomplete': 0, 'kinds_changed': 0,
              'skipped': False, 'failed': False, 'log': []}

    def log(page, stage, error, action):
        result['log'].append({'time': utc_now(), 'script': 'pdf_pages.py', 'source_id': source_id, 'page_number': page,
                              'stage': stage, 'error': f'{type(error).__name__}: {error}'[:500], 'action': action})
    try:
        digest, kept, meta, total, stored, missing = read_state(row, database, target, force)
        renewed = result['kinds_changed'] = renew_index_kinds((kept or {}).values(), row['file'], total)
        if kept is not None and len(kept) == total:
            if renewed:
                write_atomic(target, ''.join(json.dumps(line, ensure_ascii=False) + '\n' for line in kept.values()))
            if not meta or meta.get('pages_sha256') != discovery._digest(target):
                write_meta(target, source_id, digest, total, (meta or {}).get('tools', {}),
                           (meta or {}).get('options', {'method': 'unknown'}))
            return {**result, 'skipped': not renewed}
        with pypdfium2.PdfDocument(row['file']) as document:
            if kept is None:
                earlier = target.parent / 'earlier' / f'{source_id}.{discovery._digest(target)[:12]}.jsonl'
                earlier.parent.mkdir(exist_ok=True)
                shutil.copyfile(target, earlier)
                log(None, 'source', ValueError('the page file belongs to another PDF file or page count'),
                    f'all pages read again, earlier file kept as earlier/{earlier.name}')
                kept = {}
            found, run, layout = {}, None, {}
            if missing:
                try:
                    found, run, layout = docling_lines(row, converted, digest, total)
                except Exception as error:
                    log(None, 'conversion', error, 'the document is not readable, the pages read from the PDF file')
                else:
                    absent = [page for page in missing if page not in found]
                    if absent:
                        log(None if run is None else absent[0], 'conversion', ValueError(
                            row.get('conversion_error') or 'no finished conversion of this file digest' if run is None
                            else f'the document lacks the pages {absent}'), 'the pages read from the PDF file')
            missing_layout = [page for page in missing if page not in found]
            read, methods, errors = read_missing(row['file'], missing_layout, shutil.which('pdftotext'), log)
            read.update({page: found[page]['text'] for page in missing if page in found})
            texts = stored | read
            lines = []
            for page in range(1, total + 1):
                if page in kept:
                    lines.append(kept[page])
                    continue
                text = texts.get(page, '')
                line = found[page] if page in found and page not in stored else {}
                # The layout text keeps the leaders and the gaps of a contents page or an index page.
                kind = classify_text(text if line.get('read_by') else layout.get(page) or text if line else text, page, total)
                if line.get('ocr_state') in NO_TEXT_STATES:
                    kind = 'no_text'
                elif len(text) < SHORT_TEXT:
                    try:
                        picture = shows_picture(document, page)
                    except Exception as error:
                        log(page, 'picture', error, 'page kept as a page with a picture')
                        picture = True
                    kind = 'no_text' if picture else 'body' if re.search(r'[^\W\d_]{3}', text) else 'blank'
                lines.append({'passage_id': f'psg:{source_id}:page-{page:06d}', 'section_id': f'sec:{source_id}',
                              'ordinal': page, 'locator': f'PDF physical page {page}', 'page_number': page, 'text': text,
                              'source_sha256': digest, 'sha256': text_sha256(text), 'in_discovery': page in stored, 'page_kind': kind,
                              'method': methods.get(page, STORED), **({'error': errors[page]} if page in errors else {}),
                              **line})
        if discovery._digest(row['file']) != digest:
            raise ValueError('source changed during extraction')
        write_atomic(target, ''.join(json.dumps(line, ensure_ascii=False) + '\n' for line in lines))
        methods = Counter(line.get('method', 'unknown') for line in lines)
        write_meta(target, source_id, digest, total, {**tool_versions(), **(run['tools'] if methods['docling'] and run else {})},
                   {'method': 'docling' if methods['docling'] else LAYOUT, 'methods': dict(sorted(methods.items())),
                    'short_text': SHORT_TEXT, **({'docling_sha256': run['docling_sha256']} if methods['docling'] and run else {})})
        result.update(pages=total, added=len(missing), incomplete=sum(line.get('text_state') == 'incomplete' for line in lines))
    except Exception as error:
        log(None, 'source', error, 'no page file written')
        result['failed'] = True
    return result


def scan_pages(out, source_ids):
    """Return the page numbers with almost no text and a picture, per source."""
    found = {}
    for source_id in source_ids:
        path = Path(out) / 'pages' / f'{source_id}.jsonl'
        if path.exists():
            rows = map(json.loads, path.read_text(encoding='utf-8').split('\n')[:-1])
            pages = [row['page_number'] for row in rows if row.get('page_kind') == 'no_text']
            if pages:
                found[source_id] = pages
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--sources', type=Path, nargs='+', required=True, help='source lists (JSON Lines)')
    parser.add_argument('--database', type=Path, help='knowledge base with discovery_record, opened read-only')
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--log', type=Path, help='default: OUT/logs/pdf-pages.jsonl')
    parser.add_argument('--scan-pages', type=Path, help='write the pages with a picture and almost no text')
    parser.add_argument('--converted', type=Path, help='folder --out of kb/docling_convert.py (default: OUT/converted)')
    parser.add_argument('--languages', type=Path, help='output of kb/detect_languages.py: OCR language of a source without one')
    parser.add_argument('--workers', type=int, choices=(1, 2, 3), default=1, help='processes that hold the conversion models')
    parser.add_argument('--device', choices=('auto', 'cpu', 'mps', 'cuda'), default='auto', help='device of the models')
    parser.add_argument('--jobs', type=int, default=os.cpu_count(), help='processes that write page files, without a model')
    parser.add_argument('--force', action='store_true', help='write each page file again')
    args = parser.parse_args(argv)
    if args.database:
        name_unread(args.database)
    rows = [row for row in read_sources(args.sources) if is_pdf(row)]
    log = args.log or args.out / 'logs/pdf-pages.jsonl'
    log.parent.mkdir(parents=True, exist_ok=True)
    converted = args.converted or args.out / 'converted'
    languages = {row['source_id']: row.get('language') for row in
                 (json.loads(args.languages.read_text(encoding='utf-8')) if args.languages else [])}
    counts = dict(sources=len(rows), written=0, skipped=0, failed=0, pages=0, pages_added=0, pages_incomplete=0,
                  kinds_changed=0, log_lines=0)
    with ProcessPoolExecutor(args.jobs) as pool, log.open('a', encoding='utf-8') as stream:
        runs, errors = convert_sources(rows, args.database, args.out, converted, args.force, pool, languages, args.workers,
                                       args.device)
        counts.update(converted=runs['converted'], conversions_partial=runs['partial'], conversions_failed=runs['failed'],
                      language_unknown=runs.get('language_unknown', 0))
        jobs = [pool.submit(build_source, dict(row, conversion_error=errors.get(row['id'])), args.database, args.out,
                            args.force, converted) for row in rows]
        for job in as_completed(jobs):
            result = job.result()
            for line in result['log']:
                stream.write(json.dumps(line, ensure_ascii=False) + '\n')
            stream.flush()
            counts['log_lines'] += len(result['log'])
            counts['pages'] += result['pages']
            counts['pages_added'] += result['added']
            counts['kinds_changed'] += result['kinds_changed']
            counts['pages_incomplete'] += result['incomplete']
            counts['skipped' if result['skipped'] else 'failed' if result['failed'] else 'written'] += 1
    if args.scan_pages:
        found = scan_pages(args.out, [row['id'] for row in rows])
        write_atomic(args.scan_pages, json.dumps(found, ensure_ascii=False, indent=1) + '\n')
        counts.update(scan_sources=len(found), scan_pages=sum(map(len, found.values())))
    print(json.dumps(counts))
    return 1 if counts['failed'] else 0


if __name__ == '__main__':
    sys.exit(main())
