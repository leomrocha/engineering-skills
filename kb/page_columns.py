"""Give pages with two columns their text in reading order.

  page_columns.py --pages DIR --source-list FILE [FILE ...] [--dry] [--log FILE] [ID ...]

pdftotext -layout writes a line of the left column and a line of the right column as one line. A sentence of such a page
then holds words of two sentences. The command reads each PDF source of DIR/ID.jsonl again with pdftotext, which follows
the columns, and compares both texts of each page:
  1. Both texts must hold the same words (SAME_WORDS). A page whose text comes from an image reading and a page of
     the DoclingDocument (method `docling`) stay.
  2. The order of the words must differ (SAME_ORDER).
  3. The share of word pairs that occur on KNOWN_PAGES or more pages with one order must be higher in the new text by
     BETTER. A table reads better in the layout text and stays.
A page that passes all three takes the new text, its sha256, "method": "pdftotext" and "read_by": "reading_order". kb/ingest_loop.py then
replaces the stored page text. The PDF file gives the layout text again at any time. --dry writes no pages file. --log appends one
JSON line for each source that the command cannot read. IDs select sources; the default is every pages file.
"""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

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


def compare_source(job):
    """Return (source ID, {line number: new text} of the mixed pages, word pairs of the other pages, error)."""
    source, pages, pdf = job
    counts = Counter()
    lines = read_lines(pages)
    result = subprocess.run(['pdftotext', '-enc', 'UTF-8', str(pdf), '-'], capture_output=True)
    if result.returncode:
        return source, {}, counts, result.stderr.decode(errors='replace').strip()[:300] or 'pdftotext failed'
    ordered = result.stdout.decode('utf-8', errors='replace').split('\f')
    mixed = {}
    for number, line in enumerate(lines):
        page, text = line.get('page_number'), line.get('text') or ''
        if line.get('read_by') or line.get('text_changed') or type(page) is not int or not 0 < page <= len(ordered):
            continue
        if line.get('method') == 'docling':     # the text follows the reading order already
            counts.update(set(pairs(text)))
            continue
        if is_mixed(text, ordered[page - 1]):
            mixed[number] = ordered[page - 1].strip('\n')
        else:
            counts.update(set(pairs(text)))
    return source, mixed, counts, None


def use_pairs(found):
    global known
    known = found


def choose(job):
    """Write the better text into the pages file. Return the count of changed pages."""
    pages, mixed, dry = job
    lines = read_lines(pages)
    changed = 0
    for number, text in mixed.items():
        line = lines[number]
        if reads_better(line['text'], text, known):
            line.update(text=text, sha256=hashlib.sha256(text.encode()).hexdigest(), method='pdftotext',
                        read_by=READING_ORDER)
            changed += 1
    if changed and not dry:
        part = Path(str(pages) + '.part')
        part.write_text(''.join(json.dumps(line, ensure_ascii=False) + '\n' for line in lines), encoding='utf-8')
        os.replace(part, pages)
    return changed


def pdf_paths(source_lists):
    """Source ID -> path of the PDF file. A path of a list is relative to the folder of the list."""
    found = {}
    for source_list in source_lists:
        for entry in read_lines(source_list):
            path = Path(source_list).resolve().parent / str(entry.get('path') or '')
            if path.suffix.lower() == '.pdf':
                found[entry['id']] = path
    return found


def run(pages_dir, source_lists, selected=(), *, dry=False, processes=PROCESSES):
    """Return (counts, errors)."""
    paths, errors = pdf_paths(source_lists), []
    jobs = []
    for pages in sorted(Path(pages_dir).glob('*.jsonl')):
        if pages.stem in paths and (not selected or pages.stem in selected):
            if paths[pages.stem].is_file():
                jobs.append((pages.stem, pages, paths[pages.stem]))
            else:
                errors.append(dict(source_id=pages.stem, error='the PDF file is absent'))
    counts, found = Counter(), {}
    with ProcessPoolExecutor(processes) as pool:
        for source, mixed, seen, error in pool.map(compare_source, jobs):
            counts.update(seen)
            if mixed:
                found[source] = mixed
            if error:
                errors.append(dict(source_id=source, error=error))
    common = frozenset(pair for pair, count in counts.items() if count >= KNOWN_PAGES)
    with ProcessPoolExecutor(processes, initializer=use_pairs, initargs=(common,)) as pool:
        changed = list(pool.map(choose, [(Path(pages_dir) / f'{s}.jsonl', m, dry) for s, m in found.items()]))
    return dict(sources=len(jobs), mixed_pages=sum(map(len, found.values())), changed_pages=sum(changed),
                changed_sources=sum(map(bool, changed)), errors=len(errors), dry=dry), errors


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('ids', nargs='*')
    parser.add_argument('--pages', type=Path, required=True)
    parser.add_argument('--source-list', type=Path, nargs='+', action='extend', required=True)
    parser.add_argument('--dry', action='store_true')
    parser.add_argument('--log', type=Path)
    args = parser.parse_args(argv)
    counts, errors = run(args.pages, args.source_list, set(args.ids), dry=args.dry)
    if args.log and errors:
        with args.log.open('a', encoding='utf-8') as log:
            log.writelines(json.dumps(error, ensure_ascii=False) + '\n' for error in errors)
    print(json.dumps(counts))
    return 0


if __name__ == '__main__':
    sys.exit(main())
