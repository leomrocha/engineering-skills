"""Read the pages, headings, tables, figures, formulas and reference entries of a DoclingDocument file.

Input: the files of kb/docling_convert.py in the folder --converted. The script writes files only and no database:

  OUT/docling-pages/ID.jsonl          one line for each physical page, with the fields of kb/pdf_pages.py and with
                                      docling_sha256, word_share, missing_words, text_state and, for a page with the state
                                      `incomplete`, second_text. unit_candidates names a unit that the OCR program can have
                                      read wrong.
  OUT/items/ID.docling.items.jsonl    a header line, then one row for each item with the columns of src_document_item.

Text of a page: the items in reading order. Tabs separate the cells of a table row. An item that continues on the next page
gives each page its own part (`prov.charspan`).

Second reading: `pdftotext -layout` for a page with a text layer, the OCR lines for an OCR page. `word_share` is the share
of its words that the page text holds. A word that one reading divides counts as present. Below 0.98 the page has the
state `incomplete`. A line of the second reading that the document lacks goes behind the page text and into `added_lines`.
`word_share` counts the document only.

A document without page numbers (HTML, Markdown, DOCX, text) gives no page line and no item, because each row names a page.
The script then writes no file; the count `without_pages` and one line of OUT/logs/document-items.jsonl name the source.

Heading levels come from the PDF outline or from the count of the number parts. Another header keeps an empty level.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parent))
import docling_convert  # noqa: E402
from relational import identity  # noqa: E402

METHOD, VERSION = 'docling_items', '1'
MIN_WORD_SHARE = .98
ABSENT_SHARE = .6
OUTLINE_ENTRIES = 5     # an outline with fewer entries does not replace the other heading rules
TITLE_LENGTH = 120
SKIP_PENALTY = .5       # cost of a gap in the sequence of the section numbers
FURNITURE = ('page_header', 'page_footer')
ITEM_COLUMNS = ('item_id', 'edition_id', 'kind', 'number', 'title', 'level', 'parent_item_id', 'passage_id', 'page_number',
                'bbox_json', 'self_ref', 'docling_sha256', 'origin', 'method', 'method_version', 'text_sha256')
WORD = re.compile(r'[\u3040-\u30ff\u3400-\u9fff]|[^\W_\u3040-\u30ff\u3400-\u9fff]+')
NUMBER = re.compile(r'(?P<number>\d{1,2}(?:\.\d{1,3})*)\.?(?:\s+|(?=[A-ZÀ-Þ\u3040-\u9fff]))(?P<title>[A-ZÀ-Þ\u3040-\u9fff"“‘«„(].*)', re.S)
LETTER = re.compile(r'(?:(?P<number>[A-Z](?:\.\d{1,3})+)\.?|(?P<listed>[A-Za-z](?:\.\d{1,3})*)\.?\))\s+(?P<title>\S.*)', re.S)
NAMED = re.compile(r'(?:Section|Clause|Chapter|Appendix|Annex|Annexe|Chapitre|Anhang|Kapitel)\s+(?P<number>[A-Z]|\d{1,2}(?:\.\d+)*)\b'
                   r'\s*[.:–—-]?\s*(?P<title>.*)', re.S | re.I)
CAPTION = {
    'table': re.compile(r'\s*(?:Table|Tableau|Tabelle|Tabla|表)\s*(?P<number>(?:[A-Z][.\-]?)?\d+(?:[.\-]\d+)*|[IVXL]+\b)', re.I),
    'figure': re.compile(r'\s*(?:Figure|Fig\.|Abbildung|Abb\.|Figura|図)\s*(?P<number>(?:[A-Z][.\-]?)?\d+(?:[.\-]\d+)*)', re.I)}
FORMULA_NUMBER = re.compile(r'\((?P<number>(?:[A-Z]\.)?\d+(?:\.\d+)*)\)\s*$')
REFERENCES = re.compile(r'(?:references?|bibliograph(?:y|ie)|r[ée]f[ée]rences|literatur(?:verzeichnis)?|参考文献)\s*$', re.I)
ENTRY = re.compile(r'\s*\[(?P<number>[^\[\]\s]{1,20})\]\s*(?P<title>\S.*)', re.S)


# `I` is no unit symbol: between a number and a unit of time, the printed letter can be the symbol of the litre.
LITRE = re.compile(r'(?<=\d)\s*(?P<printed>I/(?P<time>min|h|s))(?!\w)')
NO_TEXT_STATES = ('low_confidence', 'short', 'failed')   # values of ocr_state that give the page kind no_text


def words(text):
    return WORD.findall(unicodedata.normalize('NFKC', text).casefold())


def plain(text):
    """The letters and digits of a text, for the comparison of two titles."""
    return ''.join(words(text))


def missing_words(text, second):
    """(share, words) : the share of the words of `second` that `text` holds, and the absent words in their order.

    A line end or a column end can divide a word. Two absent parts that form one more word of `text` count as present, and
    so does an absent word that two more words of `text` form.
    """
    wanted, held = words(second), Counter(words(text))
    if not wanted:
        return None, []
    absent, more = Counter(wanted) - held, held - Counter(wanted)
    for left, right, joined in ((absent, absent, more), (more, more, absent)):
        for word in sorted(joined):
            for cut in range(1, len(word)):
                a, b = word[:cut], word[cut:]
                while joined[word] > 0 and left[a] > 0 and right[b] > (a == b):
                    joined[word] -= 1
                    left[a] -= 1
                    right[b] -= 1
    out = []
    for word in reversed(wanted):
        if absent[word] > 0:
            absent[word] -= 1
            out.append(word)
    return round(1 - len(out) / len(wanted), 4), out[::-1]


def absent_lines(second, absent):
    """The lines of the second reading that the page text lacks: two or more words, and at least ABSENT_SHARE of the words
    of the line in the list of the absent words."""
    left, out = Counter(absent), []
    for line in second.split('\n') if len(absent) > 1 else ():
        found = Counter(words(line))
        both = found & left
        if both.total() >= max(2, ABSENT_SHARE * found.total()):
            left -= both
            out.append(' '.join(line.split()))
    return out


def unit_candidates(text):
    """The units of an OCR text that have a second reading: a list of {printed, candidate, start}. The text stays."""
    return [dict(printed=match['printed'], candidate='l/' + match['time'], start=match.start('printed'))
            for match in LITRE.finditer(text)]


# Reading order
def box_of(document, prov):
    """The box with 1 decimal, measured from the top left of the page."""
    box, page = prov['bbox'], document['pages'].get(str(prov['page_no']))
    top, bottom = box['t'], box['b']
    if box.get('coord_origin') == 'BOTTOMLEFT' and page:
        top, bottom = page['size']['height'] - top, page['size']['height'] - bottom
    return dict(l=round(box['l'], 1), t=round(top, 1), r=round(box['r'], 1), b=round(bottom, 1), coord_origin='TOPLEFT')


def table_text(item):
    rows = {}
    for cell in (item.get('data') or {}).get('table_cells', []):
        rows.setdefault(cell['start_row_offset_idx'], []).append((cell['start_col_offset_idx'], cell['text']))
    return '\n'.join('\t'.join(' '.join(text.split()) for _, text in sorted(rows[row])) for row in sorted(rows))


def item_text(item):
    if 'data' in item:
        return table_text(item)
    text, marker = item.get('text') or '', item.get('marker')
    return f'{marker} {text}' if marker and not text.startswith(marker) else text


def reading_order(document):
    """Yield (reference, item) in reading order. A caption above its table comes before the table."""
    lists = {name: value for name, value in document.items() if isinstance(value, list)}

    def resolve(ref):
        _, name, index = ref['$ref'].split('/')
        return lists[name][int(index)]

    def top(item):
        return box_of(document, item['prov'][0])['t'] if item.get('prov') else None

    stack = [(ref['$ref'], False) for ref in reversed(document['body']['children'])]
    seen = set()
    while stack:
        ref, ready = stack.pop()
        item = resolve({'$ref': ref})
        if ready:
            yield ref, item
            continue
        if ref in seen:
            continue
        seen.add(ref)
        inside = {cell['ref']['$ref'] for cell in (item.get('data') or {}).get('table_cells', []) if cell.get('ref')}
        children = [child['$ref'] for child in item.get('children', []) if child['$ref'] not in inside]
        own = top(item) if 'data' in item or ref.startswith('#/pictures/') else None
        before = [child for child in children if own is not None and (top(resolve({'$ref': child})) or own) < own]
        after = [child for child in children if child not in before]
        stack.extend((child, False) for child in reversed(after))
        if not ref.startswith('#/groups/'):
            stack.append((ref, True))
        stack.extend((child, False) for child in reversed(before))


def page_parts(document):
    """{page: [(reference, item, text, box)]} in reading order. An item without a page gives no part."""
    pages = {int(page): [] for page in document.get('pages', {})}
    for ref, item in reading_order(document):
        text, provs = item_text(item), item.get('prov') or []
        shift = len(text) - len(item.get('text') or '') if 'data' not in item else 0
        whole = len(provs) < 2 or 'data' in item or provs[-1]['charspan'][1] > len(text) - shift + 1
        for index, prov in enumerate(provs):
            if whole:
                part = text if index == 0 else ''
            else:
                first, last = prov['charspan']
                part = text[0 if index == 0 else first + shift:len(text) if index == len(provs) - 1 else last + shift].strip()
            pages.setdefault(prov['page_no'], []).append((ref, item, part, box_of(document, prov)))
    return dict(sorted(pages.items()))


def page_text(parts):
    return '\n'.join(part for _, _, part, _ in parts if part.strip())


# Pages
def read_converted(converted, source_id, source_sha256=None):
    """(run record, document, OCR lines by page) of a finished conversion, or None. A conversion of another file digest
    does not count."""
    record = docling_convert.finished(converted, source_id, digest=source_sha256)
    if record is None:
        return None
    converted, lines = Path(converted), {}
    document = json.loads((converted / 'docling' / f'{source_id}.json').read_text(encoding='utf-8'))
    if record['lines_sha256']:
        for line in (converted / 'ocr' / f'{source_id}.lines.jsonl').read_text(encoding='utf-8').split('\n'):
            if line:
                row = json.loads(line)
                lines.setdefault(row['page'], []).append(row)
    return record, document, lines


def pdf_texts(path, total):
    """The pdftotext reading of each page of a PDF. A page that the program does not give has no entry."""
    try:
        run = subprocess.run(['pdftotext', '-layout', str(path), '-'], capture_output=True, timeout=600, check=True)
    except (OSError, subprocess.SubprocessError):
        return {}
    found = run.stdout.decode('utf-8', 'replace').split('\f')
    return {page: text for page, text in enumerate(found[:total], 1)}


def page_lines(converted, source_id, path=None, source_sha256=None):
    """The page lines of a source: {page number: line}. {} without a finished conversion of this file digest.

    A line has the fields text, sha256, method, docling_sha256, word_share, missing_words and text_state. An OCR page also
    has read_by `ocr`, ocr_state, ocr_confidence, ocr_language (the language data of the reading) and ocr_language_absent (the
    language of the source without data on the computer, or null). A page with the state `incomplete` has second_text. A page with absent
    lines has added_lines, and its text ends with them. An OCR page has unit_candidates when a unit has a second reading. A page that the conversion could not read has the lines of the
    second reading, `error` and the state `incomplete`.
    `path` is the PDF file for the second reading.
    """
    found = read_converted(converted, source_id, source_sha256)
    if found is None:
        return {}
    record, document, ocr = found
    return lines_of(record, document, ocr, path)


def reading_language(record):
    """{ocr_language, ocr_language_absent} of a run record, or {} for a record without them. An earlier record names the absent
    language in its notes only."""
    if 'ocr_languages' not in record:
        return {}
    noted = re.search(r'OCR language data absent: ([^;]+);', '\n'.join(record.get('notes') or ()))
    return dict(ocr_language='+'.join(record['ocr_languages']) or None,
                ocr_language_absent=record.get('ocr_language_absent') or (noted[1] if noted else None))


def lines_of(record, document, ocr, path=None):
    from pdf_pages import reading_text
    parts, states = page_parts(document), {page['page']: page for page in record['pages']}
    texts = pdf_texts(path, max(parts, default=0)) if path and str(path).lower().endswith('.pdf') else {}
    lines = {}
    for page in sorted(parts):
        state = states.get(page, {})
        route = state.get('route', 'text')
        text = page_text(parts[page])
        if route.startswith('ocr') and ocr.get(page):
            second = '\n'.join(row['text'] for row in ocr[page])
        else:
            second = state.get('second_text') or texts.get(page)
        line = dict(page_number=page, method='docling', docling_sha256=record['docling_sha256'])
        if route.startswith('ocr'):
            line.update(read_by='ocr', ocr_state=state.get('ocr_state'), ocr_confidence=state.get('ocr_confidence'),
                        **reading_language(record))
        if state.get('error'):
            line['error'] = state['error']
        share, absent = missing_words(text, second) if second is not None else (None, [])
        complete = not state.get('error') and (share is None or share >= MIN_WORD_SHARE)
        line.update(word_share=share, missing_words=absent,
                    text_state='unchecked' if complete and second is None else 'complete' if complete else 'incomplete')
        if not complete and second:
            line['second_text'] = second
        added = absent_lines(second if route.startswith('ocr') else reading_text(second)[0], absent) if absent else []
        if added:
            line['added_lines'] = added
            text = '\n'.join([text, *added]).strip('\n')
        units = unit_candidates(text) if route.startswith('ocr') else []
        if units:
            line['unit_candidates'] = units
        lines[page] = dict(line, text=text, sha256=hashlib.sha256(text.encode()).hexdigest())
    return lines


# Headings
def heading_number(text):
    """(number, title, kind) at the start of a text, or None."""
    for kind, pattern in (('digit', NUMBER), ('letter', LETTER), ('named', NAMED)):
        match = pattern.match(text.strip())
        if match:
            groups = match.groupdict()
            return groups['number'] or groups['listed'], ' '.join(match['title'].split()), kind
    return None


def short_title(text):
    """The title at the start of a paragraph: the whole text, else its first sentence, else None."""
    text = ' '.join(text.split())
    if len(text) <= TITLE_LENGTH:
        return text
    match = re.match(r'(.{3,%d}?)(?<!\b[^\W\d_])[.:](?=\s)' % TITLE_LENGTH, text)
    return match[1] if match else None


def number_chain(found):
    """The positions of the numbered items that form the section sequence.

    found: (number, weight) in reading order. A weight of 1 marks a header item. The sequence can skip numbers only at a
    header item. The result holds the sequence with the largest sum of weights, and nothing without a header item.
    """
    ready, best, back = {}, {}, {}

    def offer(table, key, value):
        if key not in table or value[0] > table[key][0]:
            table[key] = value
    for index, (number, weight) in enumerate(found):
        parts = tuple(map(int, number.split('.')))
        choices = [ready[parts]] if parts in ready else []
        if weight == 1 or parts in ((1,), (0,)):
            choices.append((0, None))
        if weight == 1:
            choices += [(score - SKIP_PENALTY, last) for end, (score, last) in best.items() if end < parts]
        if not choices:
            continue
        score, last = max(choices, key=lambda choice: (choice[0], -1 if choice[1] is None else choice[1]))
        back[index] = last
        value = (score + weight, index)
        offer(best, parts, value)
        for size in range(1, len(parts) + 1):
            offer(ready, (*parts[:size - 1], parts[size - 1] + 1), value)
        offer(ready, (*parts, 1), value)
        offer(ready, (*parts, 0), value)
    if not best:
        return set()
    _, index = max(best.values(), key=lambda value: (value[0], -value[1]))
    chain = set()
    while index is not None:
        chain.add(index)
        index = back[index]
    return chain if any(found[i][1] == 1 for i in chain) else set()


def contents_pages(texts):
    import pdf_pages
    total = max(texts, default=1)
    return {page for page, text in texts.items() if pdf_pages.classify_text(text, page, total) in ('contents', 'index')}


def headings(parts, texts, outline=()):
    """The headings: dicts with page, ref, box, number, title, level and method, in reading order.

    `outline` holds title, level and page of the PDF bookmarks. `texts` holds the second reading of each page, which gives a
    number that the document lost.
    """
    skip = contents_pages(texts)
    flat = [(page, place, ref, item, text, box) for page in sorted(parts) for place, (ref, item, text, box)
            in enumerate(parts[page]) if text.strip() and item.get('label') not in FURNITURE and 'data' not in item]
    found, used = {}, set()
    by_page = {}
    for index, row in enumerate(flat):
        by_page.setdefault(row[0], []).append(index)
    outline = [entry for entry in outline if entry.get('page') and plain(entry.get('title') or '')]
    for order, entry in enumerate(outline):
        title = ' '.join(entry['title'].split())
        numbered = heading_number(title)
        wanted = [plain(title)] + ([plain(numbered[1])] if numbered and plain(numbered[1]) else [])
        match = outline_match(flat, by_page.get(entry['page'], []), wanted, used)
        if match is None:
            found[len(flat), order] = dict(page=entry['page'], place=-1, ref=None, box=None, title=title,
                                           number=numbered[0] if numbered else None, level=entry['level'], method='outline_only')
            continue
        used.update(match)
        page, place, ref, item, text, box = flat[match[0]]
        own = heading_number(text)
        found[match[0], 0] = dict(page=page, place=place, ref=ref, box=box, title=numbered[1] if numbered else title,
                                  number=(numbered or own or (None,))[0], level=entry['level'], method='outline')
    numbers, listed = [], False
    for index, (page, _, ref, item, text, box) in enumerate(flat):
        if index in used or page in skip:
            continue
        label, own = item.get('label'), heading_number(text)
        header = label in ('section_header', 'title')
        known = header and bool(REFERENCES.match(own[1] if own else text))
        listed = known or listed and not (header and own)  # a numbered paragraph below this header is a reference entry
        if header and not own:
            lost = lost_number(text, texts.get(page, ''))
            own = (lost, ' '.join(text.split()), 'digit') if lost else None
        if own and own[2] == 'digit' and label in ('section_header', 'title', 'text', 'list_item', 'paragraph'):
            title = own[1] if header else short_title(own[1])
            if title and (header or not listed):
                numbers.append((index, own[0], title, 1 if header else .4 if label != 'list_item' else .1))
                if not header:
                    continue
        if header:
            titled = own[1] if own and own[1] else ' '.join(text.split())
            found[index, 0] = dict(page=page, place=flat[index][1], ref=ref, box=box, title=titled,
                                   number=own[0] if own else None, level=own[0].count('.') + 1 if own else 1 if known else None,
                                   method='header')
    if len(outline) < OUTLINE_ENTRIES:
        chain = number_chain([(number, weight) for _, number, _, weight in numbers])
        for position, (index, number, title, weight) in enumerate(numbers):
            if weight < 1 and position in chain:
                page, place, ref, _, _, box = flat[index]
                found[index, 0] = dict(page=page, place=place, ref=ref, box=box, title=title, number=number,
                                       level=number.count('.') + 1, method='number_sequence')
    return sorted(found.values(), key=lambda row: (row['page'], row['place']))


def outline_match(flat, indexes, wanted, used):
    """The indexes of the items of a page that hold an outline title from the start of an item, or None."""
    texts = {index: plain(flat[index][4]) for index in indexes}
    choices = []
    for index_place, index in enumerate(indexes):
        if index in used:
            continue
        joined, taken = '', []
        for following in indexes[index_place:]:
            joined += texts[following]
            taken.append(following)
            for rank, title in enumerate(wanted):
                own = heading_number(flat[index][4])
                starts = joined.startswith(title) or rank and own and plain(own[1] + ''.join(
                    flat[i][4] for i in taken[1:])).startswith(title)
                if starts:
                    exact = joined == title
                    choices.append((not exact, flat[index][3].get('label') not in ('section_header', 'title'), rank, index, taken[:]))
            if choices and choices[-1][3] == index or not any(title.startswith(joined) for title in wanted) or len(taken) > 5:
                break
    return min(choices)[4] if choices else None


def lost_number(title, second):
    """The section number before a title in the second reading of the page, or None."""
    body = r'\s+'.join(map(re.escape, title.split()[:8]))
    match = re.search(r'(?m)^[ \t]*(\d{1,2}(?:\.\d{1,3})*)\.?[ \t]+' + body, second) if body else None
    return match[1] if match else None


# Captions, formulas and references
def captions(document, parts):
    """The tables and figures: dicts with kind, page, ref, box, number, title and method. A caption without an object gives
    an item too."""
    out, used = [], set()
    texts = {f'#/texts/{index}': item for index, item in enumerate(document.get('texts', []))}
    objects = [(page, place, ref, item, box) for page in sorted(parts) for place, (ref, item, _, box) in enumerate(parts[page])
               if ref.startswith(('#/tables/', '#/pictures/'))]
    rows = []
    for page, place, ref, item, box in objects:
        kind = 'table' if ref.startswith('#/tables/') else 'figure'
        linked = [caption['$ref'] for caption in item.get('captions', []) if caption['$ref'] in texts]
        title = ' '.join(' '.join(texts[name]['text'].split()) for name in linked)
        number = next((CAPTION[other].match(texts[name]['text']) for name in linked for other in (kind, 'table', 'figure')
                       if CAPTION[other].match(texts[name]['text'])), None)
        rows.append([page, place, ref, box, kind, title or None, number['number'] if number else None,
                     'docling_caption' if linked else 'no_caption'])
        used.update(linked)
    free = {}
    for page in parts:
        for place, (ref, item, text, box) in enumerate(parts[page]):
            if ref in used or 'data' in item or item.get('label') in FURNITURE:
                continue
            for kind, pattern in CAPTION.items():
                match = pattern.match(text)
                if match and is_caption(text, match, item):
                    free.setdefault((page, kind), []).append((ref, place, text, match['number'], box))
    # The nearest pairs join first. A table prefers a caption above it, a figure prefers a caption below it.
    pairs = []
    for position, row in enumerate(rows):
        if row[6] is None:
            for ref, place, text, number, box in free.get((row[0], row[4]), []):
                above = box['t'] < row[3]['t']
                gap = max(0, row[3]['t'] - box['b'] if above else box['t'] - row[3]['b'])
                pairs.append((above != (row[4] == 'table'), round(gap, 1), int(row[2].rsplit('/', 1)[1]), position, ref, text, number))
    joined = set()
    for _, _, _, position, ref, text, number in sorted(pairs):
        if ref not in used and position not in joined:
            joined.add(position)
            used.add(ref)
            rows[position][5:8] = ' '.join(text.split()), number, 'nearest_caption'
    for (page, kind), entries in free.items():
        rows += [[page, place, ref, box, kind, ' '.join(text.split()), number, 'caption_only']
                 for ref, place, text, number, box in entries if ref not in used]
    for page, place, ref, box, kind, title, number, method in sorted(rows, key=lambda row: (row[0], row[1])):
        out.append(dict(page=page, place=place, ref=ref, box=box, kind=kind, title=title, number=number, level=None, method=method))
    return out


def is_caption(text, match, item):
    """A caption has the label `caption`, or a separator, a capital letter or the end of the text after its number."""
    rest = text[match.end():]
    return item.get('label') == 'caption' or bool(re.match(r'\s*$|\s*[.:|–—-]|\s+[A-ZÀ-Þ\u3040-\u9fff]', rest)) and len(text) <= 400


def numbered_formulas(parts):
    out = []
    for page in sorted(parts):
        for place, (ref, item, text, box) in enumerate(parts[page]):
            match = FORMULA_NUMBER.search(text) if item.get('label') == 'formula' else None
            if match:
                out.append(dict(page=page, place=place, ref=ref, box=box, kind='equation', title=' '.join(text.split()),
                                number=match['number'], level=None, method='formula_number'))
    return out


def reference_entries(parts, found):
    """The items that start with `[N]` inside a section of references. found: the result of headings()."""
    starts = {(row['page'], row['place']): row for row in found if row['place'] >= 0}
    out, inside, depth = [], False, None
    for page in sorted(parts):
        for place, (ref, item, text, box) in enumerate(parts[page]):
            head = starts.get((page, place))
            if head:
                if REFERENCES.match(head['title']):
                    inside, depth = True, head['level']
                elif inside and not ENTRY.match(text) and (head['level'] is None or depth is None or head['level'] <= depth):
                    inside = False
            if not inside or 'data' in item:
                continue
            for part in re.split(r'(?m)\n(?=\s*\[[^\[\]\s]{1,20}\])', text):
                match = ENTRY.match(part)
                if match:
                    out.append(dict(page=page, place=place, ref=ref, box=box, kind='reference', number=match['number'],
                                    title=' '.join(match['title'].split()), level=None, method='reference_list'))
    return out


def document_items(record, document, lines, path=None, outline=None, edition_id=None, text_sha256=None):
    """The rows of src_document_item in reading order. lines: the result of lines_of()."""
    import extract
    source_id, parts = record['source_id'], page_parts(document)
    pdf = path and str(path).lower().endswith('.pdf')
    if outline is None:
        outline = extract.pdf_outline(path) if pdf else []
    second = pdf_texts(path, max(parts, default=0)) if pdf else {}
    texts = {page: second.get(page) or line['text'] for page, line in lines.items()}
    found = headings(parts, texts, outline)
    rows = [dict(row, kind='section') for row in found] + captions(document, parts) + numbered_formulas(parts) \
        + reference_entries(parts, found)
    rows.sort(key=lambda row: (row['page'], row['place'], row['kind'], row['number'] or ''))
    edition, out, last, notes, seen = edition_id or f'ed:{source_id}', [], {}, [], Counter()
    text_sha256 = text_sha256 or {page: line['sha256'] for page, line in lines.items()}
    for row in rows:
        page, title = row['page'], row['title']
        key = edition, row['kind'], row['number'], page, hashlib.sha256((title or '').encode()).hexdigest(), row['ref']
        seen[key] += 1
        ident = identity('item', *key, *([seen[key]] if seen[key] > 1 else []))
        parent = None
        if row['kind'] == 'section' and row['level']:
            above = [level for level in last if level < row['level']]
            parent = last[max(above)] if above else None
            if row['level'] > 1 and not parent:
                notes.append(dict(source_id=source_id, page_number=page, item_id=ident, note='heading without a parent'))
            last = {level: value for level, value in last.items() if level < row['level']} | {row['level']: ident}
        out.append(dict(zip(ITEM_COLUMNS, (
            ident, edition, row['kind'], row['number'], title, row['level'], parent, f'psg:{source_id}:page-{page:06d}', page,
            json.dumps(row['box'], sort_keys=True) if row['box'] else None, row['ref'], record['docling_sha256'], 'docling',
            f"{METHOD}:{row['method']}", VERSION, text_sha256.get(page) or lines[page]['sha256']))))
    return out, notes


def write_source(converted, source_id, path, out, pages=None, edition_id=None):
    """Write the page file and the item file of one source. Return its counts, or None without a finished conversion. A
    document without pages gives no file and the count without_pages."""
    digest = docling_convert.file_sha256(path)
    found = read_converted(converted, source_id, digest)
    if found is None:
        return None
    import pdf_pages
    record, document, ocr = found
    lines = lines_of(record, document, ocr, path)
    if not lines:
        return dict(without_pages=1), [dict(source_id=source_id, note='the document has no page numbers: no page line and no item')]
    stored = {}
    if pages and (Path(pages) / f'{source_id}.jsonl').exists():
        for text in (Path(pages) / f'{source_id}.jsonl').read_text(encoding='utf-8').split('\n'):
            if text.strip():
                row = json.loads(text)
                stored[row['page_number']] = hashlib.sha256((row.get('text') or '').encode()).hexdigest()
    items, notes = document_items(record, document, lines, path, edition_id=edition_id, text_sha256=stored)
    total, rows = max(lines, default=0), []
    for page, line in lines.items():
        rows.append(dict(passage_id=f'psg:{source_id}:page-{page:06d}', section_id=f'sec:{source_id}', ordinal=page,
                         locator=f'PDF physical page {page}' if str(path).lower().endswith('.pdf') else f'page {page}',
                         source_sha256=digest, page_kind='no_text' if line.get('ocr_state') in NO_TEXT_STATES
                         else pdf_pages.classify_text(line['text'], page, total), **line))
    header = dict(header=True, source_id=source_id, method=METHOD, method_version=VERSION, docling_sha256=record['docling_sha256'],
                  pages={row['passage_id']: stored.get(row['page_number'], row['sha256']) for row in rows})
    out = Path(out)
    for target, values in ((out / 'docling-pages' / f'{source_id}.jsonl', rows),
                           (out / 'items' / f'{source_id}.docling.items.jsonl', [header, *items])):
        docling_convert.write_atomic(target, ''.join(json.dumps(value, ensure_ascii=False) + '\n' for value in values))
    return dict(pages=len(rows), items=len(items), incomplete=sum(row['text_state'] == 'incomplete' for row in rows),
                headings_without_parent=len(notes), **{f'{kind}s': count for kind, count in sorted(Counter(
                    item['kind'] for item in items).items())}), notes


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--source-list', type=Path, action='append', required=True)
    parser.add_argument('--converted', type=Path, required=True, help='folder --out of kb/docling_convert.py')
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--pages', type=Path, help='folder of the page files whose text the items refer to')
    parser.add_argument('--ids', nargs='+')
    args = parser.parse_args(argv)
    counts, seen = Counter(), set()
    log = args.out / 'logs' / 'document-items.jsonl'
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open('a', encoding='utf-8') as stream:
        for source_list in args.source_list:
            for text in source_list.read_text(encoding='utf-8').split('\n'):
                entry = json.loads(text) if text.strip() else None
                if not entry or entry['id'] in seen or args.ids and entry['id'] not in args.ids:
                    continue
                seen.add(entry['id'])
                path = os.path.normpath(source_list.parent / entry['path'])
                try:
                    result = write_source(args.converted, entry['id'], path, args.out, args.pages)
                except Exception as error:  # one source stops no other source
                    counts['failed'] += 1
                    stream.write(json.dumps(dict(source_id=entry['id'], error=f'{type(error).__name__}: {error}')) + '\n')
                    continue
                if result is None:
                    counts['without_conversion'] += 1
                    continue
                counts.update(sources=1, **result[0])
                for note in result[1]:
                    stream.write(json.dumps(note, ensure_ascii=False) + '\n')
    print(json.dumps(dict(sorted(counts.items()))))
    return 1 if counts['failed'] else 0


if __name__ == '__main__':
    sys.exit(main())
