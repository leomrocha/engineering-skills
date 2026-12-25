"""Give pages with two columns their text in reading order.

  page_columns.py --pages DIR --source-list FILE [FILE ...] [--dry] [--again] [--log FILE] [ID ...]

pdftotext -layout writes a line of the left column and a line of the right column as one line. A sentence of such a page
then holds words of two sentences. The command reads each PDF source of DIR/ID.jsonl again with pdftotext, which follows
the columns, and compares both texts of each page:
  1. Both texts must hold the same words (SAME_WORDS). A page whose text comes from an image reading and a page of
     the DoclingDocument (method `docling`) stay.
  2. The order of the words must differ (SAME_ORDER).
  3. The share of word pairs that occur on KNOWN_PAGES or more pages with one order must be higher in the new text by
     BETTER.
A table (kb/pdf_pages.py aligned_rows) keeps its rows and stays; the count is `table_pages`. A page that passes all three
takes the new text, its sha256, "method": "pdftotext" and "read_by": "reading_order". Its line keeps the layout text in
`layout_text` and the state of its columns in `page_layout` (`prose` or `unclear`). kb/ingest_loop.py then replaces the
stored page text. --again reads the layout of each page with "read_by": "reading_order" from the PDF and changes no other
page: a table takes its layout text back with `page_layout` `table`, and each other page gets `layout_text` and `page_layout`.
A page stays when `source_sha256` of its line, or `sha256` of the source list for a line without the key, is the digest of
another PDF. A page without any recorded digest gets its result with `pdf_identity` `not confirmed`: the equal words are the
only sign that the text comes from this PDF. The printed key `missing` names each of these pages, and each source and page
that the command could not read. --dry writes no pages
file. --log appends one JSON line for each of these sources. IDs select sources; the default is every pages file.
"""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pdf_pages  # noqa: E402

SAME_WORDS, SAME_ORDER, KNOWN_PAGES, BETTER, FEWEST_WORDS = 0.85, 0.75, 3, 0.02, 60
READING_ORDER = 'reading_order'
PROCESSES = min(5, os.cpu_count() or 1)
known = frozenset()


def words(text):
    """The words of a text in lower case. A word that a line end divides counts as one word."""
    return re.findall(r'[^\W\d_]+', re.sub(r'(\w)[-\u2010\u00ad]\s*\n\s*(\w)', r'\1\2', text).lower())


def pairs(text):
    found = words(text)
    return list(zip(found, found[1:]))


def is_mixed(stored, ordered):
    """True when both texts hold the same words in another order."""
    a, b = ([w for w in re.findall(r'\w{4,}', t.lower())] for t in (stored, ordered))
    if len(a) < FEWEST_WORDS or sum((Counter(a) & Counter(b)).values()) < SAME_WORDS * max(len(a), len(b)):
        return False
    first, second = ({*zip(t, t[1:], t[2:])} for t in (a, b))
    return len(first & second) < SAME_ORDER * len(first)


def reads_better(stored, ordered, pairs_of_text):
    def share(text):
        found = pairs(text)
        return sum(pair in pairs_of_text for pair in found) / max(1, len(found))
    return share(ordered) - share(stored) > BETTER


def read_lines(path):
    with open(path, encoding='utf-8') as lines:
        return [json.loads(line) for line in lines if line.strip()]


def digest_of(path):
    with open(path, 'rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


NOT_CONFIRMED = 'not confirmed'


def confirmed_lines(lines, registered, digest):
    """Return (the numbers of the lines that no digest assigns to another PDF, the numbers among them without a digest, text on
    the other PDF and the absent digests or None)."""
    known = [line.get('source_sha256') or registered for line in lines]
    causes = []
    for effect, cause, open_lines in (
            ('keep their text', 'the text comes from another PDF file', [n for n, value in enumerate(known) if value and value != digest]),
            ('have no confirmed PDF', 'the page file and the source list state no digest of the PDF', [n for n, value in enumerate(known) if not value])):
        if open_lines:
            pages = ', '.join(str(lines[n].get('page_number')) for n in open_lines)
            causes.append(f'the pages {pages} {effect}: {cause}')
    absent = {n for n, value in enumerate(known) if not value}
    return {n for n, value in enumerate(known) if value == digest} | absent, absent, '; '.join(causes) or None


def compare_source(job):
    """Return (source ID, {line number: (new text, state of the columns, True without a digest)} of the mixed pages, word pairs of the other pages,
    count of the tables among the mixed pages, error)."""
    source, pages, pdf, registered = job
    counts, tables = Counter(), 0
    lines, digest = read_lines(pages), digest_of(pdf)
    confirmed, absent, cause = confirmed_lines(lines, registered, digest)
    result = subprocess.run(['pdftotext', '-enc', 'UTF-8', str(pdf), '-'], capture_output=True)
    if result.returncode:
        return source, {}, counts, 0, result.stderr.decode(errors='replace').strip()[:300] or 'pdftotext failed'
    if digest_of(pdf) != digest:
        return source, {}, counts, 0, 'the PDF file changed during the reading'
    ordered = result.stdout.decode('utf-8', errors='replace').split('\f')
    mixed = {}
    for number, line in enumerate(lines):
        page, text = line.get('page_number'), line.get('text') or ''
        if number not in confirmed or line.get('read_by') or line.get('text_changed') or type(page) is not int or not 0 < page <= len(ordered):
            continue
        if line.get('method') == 'docling':     # the text follows the reading order already
            counts.update(set(pairs(text)))
            continue
        if is_mixed(text, ordered[page - 1]):
            state = pdf_pages.reading_text(text)[2]
            if state != 'table':
                mixed[number] = ordered[page - 1].strip('\n'), state or 'unclear', number in absent
                continue
            tables += 1
        counts.update(set(pairs(text)))
    return source, mixed, counts, tables, cause


def write_lines(pages, lines):
    part = Path(str(pages) + '.part')
    part.write_text(''.join(json.dumps(line, ensure_ascii=False) + '\n' for line in lines), encoding='utf-8')
    os.replace(part, pages)


def layout_again(job):
    """Read the layout of the pages in reading order from the PDF. Return (source ID, count of the tables, count of the other
    pages, error)."""
    source, pages, pdf, registered, dry = job
    lines = read_lines(pages)
    wanted = {number: line for number, line in enumerate(lines) if line.get('read_by') == READING_ORDER}
    if not wanted:
        return source, 0, 0, None
    digest = digest_of(pdf)
    confirmed, unknown, _ = confirmed_lines(lines, registered, digest)
    *_, cause = confirmed_lines(list(wanted.values()), registered, digest)
    unknown = {line['page_number'] for number, line in wanted.items() if number in unknown}
    wanted = {line['page_number']: line for number, line in wanted.items() if number in confirmed}
    texts, methods, _ = pdf_pages.read_missing(pdf, wanted, shutil.which('pdftotext'), lambda *problem: None)
    if digest_of(pdf) != digest:
        return source, 0, 0, 'the PDF file changed during the reading'
    absent = [page for page in wanted if methods.get(page) != pdf_pages.LAYOUT]
    if absent:
        cause = '; '.join(filter(None, (cause, f"pdftotext gives no layout of the pages {', '.join(map(str, absent))}")))
    tables = others = 0
    for page, line in wanted.items():
        if page in absent:
            continue
        text, state = texts[page], pdf_pages.reading_text(texts[page])[2] or 'unclear'
        line.update(page_layout=state, **(dict(pdf_identity=NOT_CONFIRMED) if page in unknown else {}))
        if state == 'table':
            line.update(text=text, sha256=hashlib.sha256(text.encode()).hexdigest(), method=pdf_pages.LAYOUT)
            line.pop('read_by')
            line.pop('layout_text', None)
            tables += 1
        else:
            line.update(layout_text=text)
            others += 1
    if tables + others and not dry:
        write_lines(pages, lines)
    return source, tables, others, cause


def use_pairs(found):
    global known
    known = found


def choose(job):
    """Write the better text into the pages file. Return the count of changed pages."""
    pages, mixed, dry = job
    lines = read_lines(pages)
    changed = 0
    for number, (text, state, unknown) in mixed.items():
        line = lines[number]
        if reads_better(line['text'], text, known):
            line.update(layout_text=line['text'], page_layout=state, text=text,
                        sha256=hashlib.sha256(text.encode()).hexdigest(), method='pdftotext', read_by=READING_ORDER,
                        **(dict(pdf_identity=NOT_CONFIRMED) if unknown else {}))
            changed += 1
    if changed and not dry:
        write_lines(pages, lines)
    return changed


def pdf_paths(source_lists):
    """Source ID -> (path of the PDF file, its sha256 in the list or None). A path of a list is relative to the folder of the list."""
    found = {}
    for source_list in source_lists:
        for entry in read_lines(source_list):
            path = Path(source_list).resolve().parent / str(entry.get('path') or '')
            if path.suffix.lower() == '.pdf':
                found[entry['id']] = path, entry.get('sha256')
    return found


def run(pages_dir, source_lists, selected=(), *, dry=False, again=False, processes=PROCESSES):
    """Return (counts, errors)."""
    paths, errors = pdf_paths(source_lists), []
    jobs = []
    for pages in sorted(Path(pages_dir).glob('*.jsonl')):
        if pages.stem in paths and (not selected or pages.stem in selected):
            path, registered = paths[pages.stem]
            if path.is_file():
                jobs.append((pages.stem, pages, path, registered))
            else:
                errors.append(dict(source_id=pages.stem, error='the PDF file is absent'))
    if again:
        with ProcessPoolExecutor(processes) as pool:
            results = list(pool.map(layout_again, [(*job, dry) for job in jobs]))
        errors += [dict(source_id=source, error=error) for source, _, _, error in results if error]
        return dict(sources=len(jobs), table_pages=sum(row[1] for row in results), layout_pages=sum(row[2] for row in results),
                    changed_sources=sum(bool(row[1] + row[2]) for row in results), errors=len(errors), dry=dry), errors
    counts, found, table_pages = Counter(), {}, 0
    with ProcessPoolExecutor(processes) as pool:
        for source, mixed, seen, tables, error in pool.map(compare_source, jobs):
            counts.update(seen)
            table_pages += tables
            if mixed:
                found[source] = mixed
            if error:
                errors.append(dict(source_id=source, error=error))
    common = frozenset(pair for pair, count in counts.items() if count >= KNOWN_PAGES)
    with ProcessPoolExecutor(processes, initializer=use_pairs, initargs=(common,)) as pool:
        changed = list(pool.map(choose, [(Path(pages_dir) / f'{s}.jsonl', m, dry) for s, m in found.items()]))
    return dict(sources=len(jobs), mixed_pages=sum(map(len, found.values())), changed_pages=sum(changed),
                table_pages=table_pages, changed_sources=sum(map(bool, changed)), errors=len(errors), dry=dry), errors


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('ids', nargs='*')
    parser.add_argument('--pages', type=Path, required=True)
    parser.add_argument('--source-list', type=Path, nargs='+', action='extend', required=True)
    parser.add_argument('--dry', action='store_true')
    parser.add_argument('--again', action='store_true', help='read the layout of the pages in reading order from the PDF')
    parser.add_argument('--log', type=Path)
    args = parser.parse_args(argv)
    counts, errors = run(args.pages, args.source_list, set(args.ids), dry=args.dry, again=args.again)
    if args.log and errors:
        with args.log.open('a', encoding='utf-8') as log:
            log.writelines(json.dumps(error, ensure_ascii=False) + '\n' for error in errors)
    print(json.dumps(dict(counts, missing=errors) if errors else counts, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
