"""Find the figures, tables and sections of a source and the mentions that point to them. The script writes files only.

The script reads the page text of one source, in page order: the pages files of kb/pdf_pages.py (--pages DIR), or the
pages that the knowledge base --db holds. It opens the knowledge base read-only. kb/ingest_loop.py loads the files.

  links.py extract --out WORK [--pages DIR] [--db FILE] [--source-list FILE] [IDs]
      WORK/items/ID.items.jsonl: the items of the source. WORK/links/ID.links.jsonl: the mentions.
  links.py complete --db FILE [--out FILE]
      the rows with status open or ambiguous that have one target now, as JSON Lines
  links.py open --db FILE
      the rows without a target: link kind, status, reason and count, as JSON

Files: the first line is a header {"header": true, source_id, method, method_version, pages: {passage_id: text_sha256}}.
It names the pages that the script read. Each other line is one row with the columns of src_document_item or
src_passage_link (kb/ontology.sql) as fields. Offsets count characters of the page text.

Mentions: a word for a figure, a table or a section in any case, and a number (`Figure 3`, `la figure 3`, `Tabellen 3 und 4`).
A range or a list gives its first number.

Items: a caption line (Figure or Table, number, separator) and a heading line (number, title). Lines of a contents or an
index page, lines with a leader and a page number, and the entries of a numbered list give no item.

Target keys: `figure:7.13`, `table:A-1`, `section:4.7.4`, `standard:iso/iec|23008|2|2017|4.1` (issuer, number, part, year,
clause). `table:4@other` is a table of another document that the text does not name, and `table:4@standard:en|15595||2018|`
names the document.

Status of a mention: resolved (one target), ambiguous (several items, in candidates_json) or open, with a reason:
  no_item          the source has no item with this number
  other_document   the text names another document that the knowledge base does not hold, or no name of it
  no_document      no document of the knowledge base has the number of the standard
  other_edition    the knowledge base holds another edition of the standard
  heading_not_confirmed   ambiguous: the source has a line with this number, and no other heading confirms it
  several_items, several_documents, several_entities, several_definitions   ambiguous
  no_entity        no entity of the knowledge base has this form
  no_source_evidence   one entity has this form, and the source gives no evidence for it (kb/entity_links.py)
  edition_not_checked   resolved: the mention names an edition, and the title of the document names none
  target_absent    the file names a target that the database does not hold (written by kb/ingest_loop.py)
"""
import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
from contextlib import closing
from functools import partial
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from checks import record_stop  # noqa: E402
from collection_store import lock_wait, name_unread  # noqa: E402
from pdf_pages import LEADER_LINE, classify_text, text_sha256, write_atomic  # noqa: E402
from relational import identity  # noqa: E402

METHOD, VERSION = 'text_pattern', '2'
GAP = re.compile(r'(?<=[a-zà-ÿ])([-\u00ad\u2010])[ \t]*\n[ \t]*(?=[a-zà-ÿ])|\s{2,}|[^\S ]')
WIDE = re.compile(r'(?<=\S)[ \t]{3,}(?=\S)')
LINE_END = re.compile(r'\n')
QUOTE = 32              # characters of prefix and suffix
SECTION_PAGES = 20      # the first subsection of a section starts within this count of pages
LIST_LINES = 12         # two numbers in sequence with fewer lines between them are entries of one list
ITEM_KINDS = ('figure', 'table', 'section')
ITEM_COLUMNS = ('item_id', 'edition_id', 'kind', 'number', 'title', 'level', 'parent_item_id', 'passage_id', 'page_number',
                'bbox_json', 'self_ref', 'docling_sha256', 'origin', 'method', 'method_version', 'text_sha256')
LINK_COLUMNS = ('link_id', 'passage_id', 'link_kind', 'start_offset', 'end_offset', 'exact', 'prefix', 'suffix', 'text_sha256',
                'mention_count', 'target_key', 'target_item_id', 'target_document_id', 'target_entity_id', 'target_passage_id',
                'status', 'candidates_json', 'reason', 'method', 'method_version')
TARGETS = ('target_item_id', 'target_document_id', 'target_entity_id', 'target_passage_id')

NUMBER = r'(?:[A-Z][.\-‑–]?)?\d+(?:[.\-‑–]\d+)*[a-z]?(?![\w])'
WORDS = {'figure': r'Figures?|FIGURES?|Figs?\.|FIG\.|Abbildung|Abb\.|Figura', 'table': r'Tables?|TABLES?|Tableau|Tabelle|Tabla'}
SEPARATOR = r'(?=\s*[:|]|\s*[–—‐](?!\d)|\s*\.(?!\d)|\s+-|[ \t]{2,}|[ \t]+[A-ZÀ-Þ(“"]|[ \t]*$)'
CAPTION = {kind: re.compile(rf'(?m)^[ \t]*(?:(?:Appendix|Supplementary|Extended Data|\d+(?:\.\d+)+)[ \t]+)?(?P<word>{word})\s*(?P<number>{NUMBER}){SEPARATOR}') for kind, word in WORDS.items()}
# A caption in the right column of a layout text: a gap before the word and a separator after the number.
SIDE_CAPTION = {kind: re.compile(rf'(?m)(?<=\S)[ \t]{{3,}}(?P<word>{word})\s*(?P<number>{NUMBER})(?=[:–—]|\s[–—]\s|\.\s+[A-Z])')
                for kind, word in WORDS.items()}
MENTION = {kind: re.compile(rf'\b(?P<word>{word})\s*(?P<number>{NUMBER})') for kind, word in WORDS.items()}
# A word in lower case, or a plural of another language: a space and a number that starts with a digit or with `A.` follow.
PLAIN_WORDS = {'figure': r'figures?|figs?\.|figuras?|Figuras|Abbildungen', 'table': r'tables?|[Tt]ableaux|tableau|[Tt]ablas|tabla|Tabellen'}
PLAIN_MENTION = {kind: re.compile(rf'\b(?P<word>{word})(?:[ \t]+|[ \t]*\n[ \t]*)(?P<number>(?:[A-Z][.\-])?(?=\d){NUMBER})')
                 for kind, word in PLAIN_WORDS.items()}
PLURAL = re.compile(r'(?:[sS]\.?|x|en)$')
SECTION = re.compile(r'(?:(?<!critical )(?<!Critical )\b(?:[Ss]ections?|SECTION|[Cc]lauses?|[Ss]ubclauses?|[Ss]ubsections?|Abschnitte?n?)\s*§?\s*|'
                     r'§\s?)(?P<number>\d+(?:\.\d+)*)(?![\w])')
HEADING = re.compile(r'(?m)^[ \t]*(?P<number>\d{1,2}(?:\.\d{1,3})*)\.?[ \t]+(?P<title>[A-ZÀ-Þ][^\n]{2,}|(?<=\.\d[ \t])[a-z][^\n]{2,60}|(?<=\.\d\d[ \t])[a-z][^\n]{2,60})$')
NAMED_HEADING = re.compile(r'(?m)^[ \t]*(?:Section|SECTION|Clause|CLAUSE)[ \t]+(?P<number>\d{1,2}(?:\.\d+)*)[ \t]*[:.–—-]?[ \t]+'
                           r'(?P<title>[A-ZÀ-Þ][^\n]{2,80})$')
SPLIT_HEADING = re.compile(r'(?m)^[ \t]*(?P<number>\d{1,2}(?:\.\d{1,3})*)\.?[ \t]*\n\s{0,3}(?P<title>[A-ZÀ-Þ][^\n]{2,80})$')
SIDE_HEADING = re.compile(r'(?m)(?<=\S)[ \t]{3,}(?P<number>\d{1,2}(?:\.\d{1,3})*)\.?[ \t]{1,4}(?P<title>[A-ZÀ-Þ][^\n]{2,80})$')
NO_TITLE = re.compile(r'(?:We|It|If|See|Id|I|You|He|They)\b|.*(?:\b(?:Street|Avenue|Road|Blvd)\b|[{}=<>←→]|\s[+−*]\s)')
UNIT = re.compile(r'(?:[KMGT]?(?:Hz|B|bit|bps|V|W|A)|%|MiB|GiB|KiB|LOC|KLOC)\b')
PAGE_END = re.compile(r'\S[ .…]*\s(?:\d{1,4}|[ivxl]{1,6})\s*$')
# The last word of a line that a reference on the next line continues.
OPEN_END = re.compile(r'(?:\b(?:in|on|of|see|by|and|or|the|with|from|to|as|at|for|using|than|under|per|cf\.?|e\.g\.,?|i\.e\.,?|both|also|'
                      r'which|that|our|their|its|this|is|are|voir|la|le|les|des|du|dans|en|à|et|de|siehe|und|der|die|das|den|dem|'
                      r'aus|von|sections?|subsections?|clauses?|subclauses?|chapters?|parts?|figures?|tables?|pages?|versions?)|[(,§]|[^\W\d_]-)\s*$', re.I)
AUTHOR = re.compile(r"[A-ZÀ-Þ][\w'’-]+, [A-ZÀ-Þ][\w-]*(?:\.| [A-ZÀ-Þ]\.)")      # an entry of a reference list
ALONE = re.compile(r'(?m)^[ \t]*(?:SECTION|Section|CLAUSE|Clause)[ \t]+(?P<number>\d+(?:\.\d+)*)[ \t]*$')
CONTINUED = re.compile(r'\b(?:cont(?:inued|\'d|d)?\.?|suite|Fortsetzung)\b', re.I)
SPACE = re.compile(r'\s+')

ISSUER = (r'(?:NF |DIN |BS |CEI )*(?:EN )?(?:ISO|IEC|IEEE)(?:/(?:IEC|IEEE|ISO|CEI|PAS|TS|TR))*(?:/(?:FDIS|DIS|CD))?|'
          r'(?:NF |DIN |BS )?EN|ASTM|ANSI/IEEE')
STANDARD = re.compile(
    rf'(?<![\w\-.])(?:(?P<issuer>{ISSUER})[ \-/]?(?:(?:Std\.?|TS|TR|PAS|Standard)\s)?(?P<number>[A-Z]?\d{{3,6}}(?:\.\d+)?)'
    r'(?P<part>(?:-\d{1,4})*)(?::\s?(?P<year>(?:19|20)\d\d))?'
    r'|(?P<air>DO(?=-|\d{3})|ED(?=-))-?(?P<air_number>\d{2,3})(?P<air_letter>[A-Z]?)'
    r'|(?P<mil>MIL-STD|MIL-HDBK)-(?P<mil_number>\d{3,5})(?P<mil_letter>[A-Z]?)'
    r'|(?P<ecss>ECSS)-(?P<ecss_number>[EQMSU]-(?:ST|HB)-\d{2}(?:-\d{2})*)(?P<ecss_letter>[A-Z]?))(?![A-Za-z\d]|-\d)'
    r'(?:,?\s+(?:[Cc]lause|[Ss]ection|§)\s?(?P<clause>\d+(?:\.\d+)*)|,\s(?P<plain_clause>\d+(?:\.\d+)+))?')
ABOUT = re.compile(r'\b(?:Training|Tutorial|Course|Slides|Introduction (?:to|on))\b', re.I)      # a text about a standard
# The text before a mention that names the document of the target, and the text behind it.
NAME_BEFORE = re.compile(r'(?:\[[^\[\]\n]{1,40}(?:\](?!\s*\()|,)|\b(?:19|20)\d\d[a-z]?\)?,|\bId\.\s+at|\bRFC\s?\d+|\bNPR\s?[\d.]+\w?|\bCFR(?:\s+Part)?(?:\s+\d+)?|\bFile|\bAct|\bUSC|\b[A-Z][A-Za-z]+\s(?:RM|Manual|Handbook|Specification|Standard),?|\bChap\.\s?\d+(?:\s*\([^()\n]{1,40}\))?,|\btheir|\bSUBSET-\d+)'
                         r'\s*[,:;–-]?\s*(?:\(?see\s+)?\(?$')
NAME_AFTER = re.compile(r'\s*(?:,\s*)?(?:of|in|from|de|du|der|des|to)\s+(?:the\s+|la\s+|l[\'’])?(?:\[|Annex|Annexe|Chapter|Part\s|RFC|NPR|Directive|'
                        r'Regulation|Règlement|Act\b|CFR|Title|Appendix|SUBSET-|NIST|FIPS|Volume|(?:[A-Z][\w-]+\s+){1,6}(?:Act|Law|Code|Directive|Regulation|Convention|Treaty)\b|[A-Z]{2,}-[\w-]*\d|[A-Z]{2,}\s?\d)')
LAW_AFTER = re.compile(r'[A-Za-z]?\s?(?:\([a-z0-9]{1,3}\)|(?:Abs\.|Absatz|[A-Z]{2,5}[A-Z][a-z]?\b\s*(?:V|I|X)*\b))')


# Reading
def read_pages(path):
    """The page lines of one pages file, in page order."""
    lines = [json.loads(line) for line in Path(path).read_text(encoding='utf-8').split('\n') if line.strip()]
    return in_order(lines)


def in_order(lines):
    return sorted((dict(line, text=line.get('text') or '') for line in lines if type(line.get('page_number')) is int),
                  key=lambda line: line['page_number'])


def open_read(database):
    return closing(sqlite3.connect(Path(database).resolve().as_uri() + '?mode=ro', uri=True, timeout=lock_wait()))


def stored_lines(db, source_id):
    """The page lines of a source from the knowledge base, with the passage IDs of kb/pdf_pages.py."""
    return in_order([dict(page_number=page, text=text, passage_id=f'psg:{source_id}:page-{page:06d}') for page, text in db.execute(
        'SELECT page_number,content FROM discovery_record WHERE source_id=? AND page_number IS NOT NULL', (source_id,))])


def edition_of(db, source_id):
    row = db.execute("SELECT edition_id FROM discovery_source WHERE source_id=? ORDER BY edition_id<>'ed:'||source_id,edition_id "
                     'LIMIT 1', (source_id,)).fetchone() if db else None
    return row[0] if row else 'ed:' + source_id


def header(source_id, pages, method=METHOD, version=VERSION, **more):
    return dict(header=True, source_id=source_id, method=method, method_version=version,
                pages={line['passage_id']: text_sha256(line['text']) for line in pages}, **more)


def body_text(line, total):
    """The page text without the lines of a contents list. The offsets stay: a blank takes the place of each character."""
    text = line['text']
    kind = line.get('page_kind') or classify_text(text, line['page_number'], total)
    if kind in ('contents', 'index'):
        return ''
    rows, out = text.split('\n'), []
    numbered = [bool(PAGE_END.search(row[-80:])) and any(p.match(row) for p in (*CAPTION.values(), HEADING)) for row in rows]
    listed = sum(numbered) >= 3
    for row, entry in zip(rows, numbered):
        out.append(' ' * len(row) if LEADER_LINE.search(row.rstrip()[-60:]) or listed and entry else row)
    return '\n'.join(out)


def clean_number(number, word=''):
    """The number with plain hyphens. `Tables 1–4` gives the first number of the range."""
    if PLURAL.search(word) and re.fullmatch(r'\d+–\d+', number):
        return number.partition('–')[0]
    return re.sub('[‑–]', '-', number)


def line_before(text, start):
    """The last line with text before the line of an offset, when no empty line comes between them."""
    end = text.rfind('\n', 0, start)
    return text[text.rfind('\n', 0, max(end, 0)) + 1:end].strip() if end > 0 else ''


def title_of(text, end):
    line = text[end:text.find('\n', end) if '\n' in text[end:] else len(text)]
    return re.split(r'\s{3,}', line.strip(' \t:.|–—-‐'))[0].strip()


# Items
def captions(text, kind):
    """(start, end, number, title) of the caption lines of a page."""
    found = {}
    for pattern in (CAPTION[kind], SIDE_CAPTION[kind]):
        for match in pattern.finditer(text):
            start, end = match.start('word'), match.end('number')
            if pattern is CAPTION[kind]:
                after = re.match(r'[\s.:|–—-]*(?:\([a-z]\)\s*)?(\S?)', text[end:end + 200])[1]
                if OPEN_END.search(line_before(text, start)) or after.islower() and text[end:end + 1] in ('\n', ' '):
                    continue
            found[start] = start, end, clean_number(match['number']), title_of(text, end)
    return [found[start] for start in sorted(found)]


def headings(text, patterns=(NAMED_HEADING, HEADING)):
    """(start, end, number, title) of the lines of a page that can be headings."""
    found = {}
    for pattern in patterns:
        for match in pattern.finditer(text):
            title = re.split(r'\s{3,}', match['title'].strip())[0]
            single, below = '.' not in match['number'], text[match.end() + 1:match.end() + 200].split('\n')[0].strip()
            depth = match['number'].count('.')
            if depth and title[0].islower() and (depth < 2 or title[-1] == '.' or len(title.split()) > 6):
                continue
            title = title[:90] if depth > 1 else title
            if (len(title) > (90 if depth else 60) or len(re.findall(r'(?<!\S)[\d.,/]+(?!\S)', title)) > 2 or UNIT.match(title) or len(re.findall(r'[^\W\d_]', title)) < 3 or NO_TITLE.match(title)
                    or title[-1] in ',;:' or AUTHOR.match(title) or OPEN_END.search(line_before(text, match.start('number')))):
                continue
            if single and pattern is not NAMED_HEADING and (
                    title[-1] == '.' or below[:1].islower() and title[-1] != '-'
                    or pattern is not HEADING and title.upper() != title):
                continue
            found.setdefault(match.start('number'), (match.start('number'), match.end('number'), match['number'], title))
    return [found[start] for start in sorted(found)]


def without_lists(found):
    """Leave out the entries of numbered lists: numbers of one part in sequence on near lines of one page, without a
    subsection between them. found: (page, line, number, ...) in text order."""
    out = set()
    whole = [(i, row) for i, row in enumerate(found) if '.' not in row[2]]
    for (i, a), (j, b) in zip(whole, whole[1:]):
        if a[0] == b[0] and abs(int(b[2]) - int(a[2])) <= 1 and b[1] - a[1] <= LIST_LINES and j == i + 1:
            out |= {i, j}
    return [row for i, row in enumerate(found) if i not in out]


def without_running_heads(found):
    """Leave out a heading that repeats the number and the title of a heading at most three pages before it."""
    last, out = {}, []
    for row in found:
        key = row[2], SPACE.sub(' ', row[3]).casefold()
        if row[0] - last.get(key, -9) > 3:
            out.append(row)
        last[key] = row[0]
    return out


def items_of_pages(pages, edition_id):
    """The items of one source: rows of src_document_item in the order of the text. A number on a line of its own and a
    number in the right column give a heading only when no line of the source starts with this number and a title."""
    total, rows, sections, others = max((line['page_number'] for line in pages), default=1), [], [], []
    for line in pages:
        text = body_text(line, total)
        if not text.strip():
            continue
        starts = [0] + [match.end() for match in re.finditer('\n', text)]
        for kind in CAPTION:
            seen = set()
            for start, _, number, title in captions(text, kind):
                if number not in seen:
                    seen.add(number)
                    rows.append((line, start, kind, number, title))
        for out, found in ((sections, headings(text)), (others, headings(text, (SPLIT_HEADING, SIDE_HEADING)))):
            out.extend((line['page_number'], bisect_right(starts, start), number, title, line, start)
                       for start, _, number, title in found
                       # The page number and the running title at the top of a page are no heading.
                       if number != str(line['page_number']) or number == '1' or text[:start].strip())
    seen, sections = set(), without_lists(sections)
    first = {row[2] for row in sections}
    sections = sorted(sections + [row for row in without_lists(others) if row[2] not in first], key=lambda row: (row[0], row[5]))
    for page, _, number, title, line, start in without_running_heads(sections):
        if (page, number) not in seen:
            seen.add((page, number))
            rows.append((line, start, 'section', number, title))
    rows.sort(key=lambda row: (row[0]['page_number'], row[1], row[2]))
    items, latest = [], {}
    for line, start, kind, number, title in rows:
        ident = identity('item', edition_id, kind, number, line['page_number'], text_sha256(title))
        parent = latest.get(number.rpartition('.')[0]) if kind == 'section' else None
        if kind == 'section':
            latest[number] = ident
        items.append(dict(zip(ITEM_COLUMNS, (
            ident, edition_id, kind, number, title, number.count('.') + 1 if kind == 'section' else None, parent,
            line['passage_id'], line['page_number'], None, None, None, 'page_text', METHOD, VERSION, text_sha256(line['text'])))))
    return items


# Standards
def standard_key(match):
    """(issuer, number, part, year, clause) of a match of STANDARD, or None when the text names no standard."""
    clause = match['clause'] or match['plain_clause'] or ''
    for name in ('air', 'mil', 'ecss'):
        if match[name]:
            return match[name].lower(), match[name + '_number'] + match[name + '_letter'], '', '', clause
    issuer, number, part, year = match['issuer'].lower(), match['number'], (match['part'] or '').strip('-'), match['year'] or ''
    issuer = '/'.join(x for x in re.split(r'[ /]', issuer) if x not in ('ts', 'tr', 'pas', 'fdis', 'dis', 'cd', 'bs', 'din', 'nf', 'cei', 'ansi'))
    pieces = part.split('-') if part else []
    if not year and pieces and re.fullmatch(r'(?:19|20)\d\d', pieces[-1]):
        year = pieces.pop()
    if not pieces and not year and re.fullmatch(r'(?:19|20)\d\d', number):
        return None
    return issuer, number, '-'.join(pieces), year, clause


def key_text(key):
    return 'standard:' + '|'.join(key)


def split_letter(issuer, number):
    """Number and revision letter: DO-178C names revision C of DO-178."""
    return (number.rstrip('ABCDEFGHIJKLMNOPQRSTUVWXYZ'), number[-1:] if number[-1:].isalpha() else '') if issuer in (
        'do', 'ed', 'mil-std', 'mil-hdbk', 'ecss') else (number, '')


def same_standard(wanted, held):
    """'yes', 'edition' (another edition) or None. A mention without a year or a revision names no edition."""
    a, b = split_letter(*wanted[:2]), split_letter(*held[:2])
    issuers = [set(key[0].split('/')) for key in (wanted, held)]
    if a[0] != b[0] or wanted[2] != held[2] or not issuers[0] & issuers[1] or ('en' in issuers[0]) != ('en' in issuers[1]):
        return None
    return 'edition' if a[1] and b[1] and a[1] != b[1] or wanted[3] and held[3] and wanted[3] != held[3] else 'yes'


def document_keys(titles):
    """document_id -> standard key, for the documents whose title starts with the name of a standard. titles: pairs of
    document_id and title. A name with a further number (`IEC 61499 101`) is the name of a text about the standard, and so is a training."""
    keys = {}
    for ident, title in titles:
        match = STANDARD.match(re.sub(r'^(?:RTCA|EUROCAE)[ /]', '', title.strip()))
        if match and not re.match(r'\s+\d', title.strip()[match.end():]) and not ABOUT.search(title):
            key = standard_key(match)
            if key:
                keys[ident] = key[:4] + ('',)
    return keys


def documents_of(db):
    return document_keys(db.execute('SELECT document_id,title FROM source_document ORDER BY document_id'))


def standard_target(key, documents):
    """(document ID or None, candidate IDs, reason) of a standard key."""
    found = {ident: same_standard(key, held) for ident, held in documents.items()}
    exact = sorted(ident for ident, state in found.items() if state == 'yes')
    if len(exact) == 1:
        held = documents[exact[0]]
        unknown = key[3] and not held[3] or split_letter(*key[:2])[1] and not split_letter(*held[:2])[1]
        return exact[0], [], 'edition_not_checked' if unknown else None
    if exact:
        return None, exact, 'several_documents'
    return None, [], 'other_edition' if 'edition' in found.values() else 'no_document'


# Mentions
def references(pages):
    """The mentions of one source in page order: dict(line, kind, start, end, key)."""
    total, out = max((line['page_number'] for line in pages), default=1), []
    for line in pages:
        text = body_text(line, total)
        if not text.strip():
            continue
        standards = []
        for match in STANDARD.finditer(text):
            key = standard_key(match)
            if key:
                standards.append((match.start(), match.end(), key))
                out.append(dict(line=line, kind='standard', start=match.start(), end=match.end(), key=key_text(key)))
        own = {start for kind in CAPTION for start, *_ in captions(text, kind)}
        own |= {match.start('word') for pattern in CAPTION.values() for match in pattern.finditer(text)
                if CONTINUED.match(title_of(text, match.end('number')))}
        own |= {match.start('number') for pattern in (NAMED_HEADING, ALONE) for match in pattern.finditer(text)}
        for kind, pattern in (*MENTION.items(), *PLAIN_MENTION.items(), ('section', SECTION)):
            for match in pattern.finditer(text):
                if match.start() in own or match.start('number') in own:
                    continue
                start, end = match.span()
                inside = [entry for entry in standards if entry[0] <= start < entry[1]]
                if inside:
                    continue
                key = f"{kind}:{clean_number(match['number'], match['word'] if kind != 'section' else '')}"
                document = other_document(text, start, end, standards, kind, match['number'])
                out.append(dict(line=line, kind=kind, start=start, end=end, key=key + (f'@{document}' if document else '')))
    out.sort(key=lambda row: (row['line']['page_number'], row['start'], row['kind'], row['key']))
    return out


def other_document(text, start, end, standards, kind, number):
    """The document that the text around a mention names: a standard key, 'other' without a known name, or None."""
    near = [entry for entry in standards if entry[1] <= start and re.fullmatch(
        r'[\s,;:()]*(?:[A-Z]{1,3})?(?:\s*\d\w\w\s+Ed(?:ition|\.)?)?[\s,;:(–-]*(?:see\s+)?', text[entry[1]:start]) and '\n\n' not in text[entry[1]:start]]
    after = [entry for entry in standards if entry[0] >= end and re.fullmatch(
        r'\s*(?:,\s*)?(?:of|in|from|de|du|der|des)\s+(?:the\s+|la\s+|l[\'’])?(?:[A-Z]+/)?', text[end:entry[0]])]
    if near or after:
        return key_text((*(after or near[-1:])[0][2][:4], ''))
    if NAME_AFTER.match(text, end) or NAME_BEFORE.search(text[max(0, start - 60):start]):
        return 'other'
    if kind == 'section' and (LAW_AFTER.match(text, end) or '.' not in number and int(number) > 99):
        return 'other'
    return None


def item_index(items):
    """(kind, number) -> the items, in page order. Items of docling come first, and then no other item counts."""
    found = defaultdict(list)
    for item in items:
        found[item['kind'], item['number']].append(item)
    for key, rows in found.items():
        best = [row for row in rows if row['origin'] == 'docling'] or rows
        found[key] = sorted(best, key=lambda row: (row['page_number'], row['item_id']))
    return found


def confirmed(number, page, index):
    """True when section N on this page has a subsection N.1 or N.2 behind it, or its two neighbours in page order."""
    def pages(name):
        return [row['page_number'] for row in index.get(('section', name), ())]
    below = pages(f'{number}.1') + pages(f'{number}.2')
    return any(page <= other <= page + SECTION_PAGES for other in below) or (
        any(other >= page for other in pages(str(number + 1))) and (number == 1 or any(other <= page for other in pages(str(number - 1)))))


def item_target(kind, number, index):
    """(item ID or None, candidates, reason). A letter behind the number (`Figure 4a`) names a part of the item. A repeated
    caption, for example of a table that continues, names the item of the first page."""
    rows = index.get((kind, number)) or index.get((kind, re.sub(r'(?<=\d)[a-z]$', '', number))) or []
    if kind == 'section' and '.' not in number:
        # A line `4 Words` can be an entry of a list. Its subsections, or the sections before and behind it, confirm a heading.
        sure = [row for row in rows if row['origin'] == 'docling' or confirmed(int(number), row['page_number'], index)]
        if rows and not sure:
            return None, [dict(item_id=row['item_id'], page=row['page_number']) for row in rows], 'heading_not_confirmed'
        rows = sure
    if len(rows) > 1:
        first = SPACE.sub(' ', (rows[0]['title'] or '')).casefold()
        if first and kind != 'section':
            rows = [rows[0]] + [row for row in rows[1:] if not CONTINUED.search(row['title'] or '')
                                and SPACE.sub(' ', (row['title'] or '')).casefold() != first]
    if len(rows) == 1:
        return rows[0]['item_id'], [], None
    if rows:
        return None, [dict(item_id=row['item_id'], page=row['page_number']) for row in rows], 'several_items'
    return None, [], 'no_item'


def target_of(key, index, documents, other_index=None):
    """The target fields of a key: dict with status, reason, candidates_json and the target columns.
    other_index: function document ID -> item index of the source of that document."""
    out = dict.fromkeys(TARGETS)
    key, _, other = key.partition('@')
    kind, _, number = key.partition(':')
    if kind == 'standard':
        out['target_document_id'], candidates, reason = standard_target(tuple(number.split('|')), documents)
        candidates = [dict(document_id=ident) for ident in candidates]
    elif other:
        ident, candidates, reason = None, [], 'other_document'
        if other != 'other':
            document, _, _ = standard_target(tuple(other.partition(':')[2].split('|')), documents)
            if document and other_index:
                out['target_item_id'], candidates, reason = item_target(kind, number, other_index(document))
    else:
        out['target_item_id'], candidates, reason = item_target(kind, number, index)
    status = 'resolved' if any(out.values()) else 'ambiguous' if candidates else 'open'
    return dict(out, status=status, reason=reason, candidates_json=json.dumps(candidates, ensure_ascii=False))


def link_row(line, kind, start, end, key, target, method=METHOD, version=VERSION, count=1):
    text = line['text']
    row = dict(link_id=identity('link', line['passage_id'], kind, start, key, method), passage_id=line['passage_id'], link_kind=kind,
               start_offset=start, end_offset=end, exact=text[start:end], prefix=text[max(0, start - QUOTE):start],
               suffix=text[end:end + QUOTE], text_sha256=text_sha256(text), mention_count=count, target_key=key, **target,
               method=method, method_version=version)
    return {name: row[name] for name in LINK_COLUMNS}


def resolve(mentions, items, documents, other_index=None):
    """The rows of src_passage_link of the mentions."""
    index, known = item_index(items), {}
    rows = []
    for m in mentions:
        if m['key'] not in known:
            known[m['key']] = target_of(m['key'], index, documents, other_index)
        rows.append(link_row(m['line'], m['kind'], m['start'], m['end'], m['key'], known[m['key']]))
    return rows


def flat_text(text):
    """The text with one space for each run of spaces, and a function from an offset in it to the offset in the text.
    A word that a line end divides gets its two parts together. A line end between two blocks and a gap between two
    columns stay as one line feed."""
    parts, starts, places, last, size = [], [0], [0], 0, 0
    wide = [match.span() for match in WIDE.finditer(text)]
    lines = [bisect_right(wide, (match.start(),)) for match in LINE_END.finditer(text)]
    ends = [match.start() for match in LINE_END.finditer(text)]

    def columns(at):
        # A gap inside the line before or behind the line end shows columns or a table.
        index = bisect_right(ends, at) - 1
        before = lines[index] - (lines[index - 1] if index else 0)
        behind = (lines[index + 1] if index + 1 < len(lines) else len(wide)) - lines[index]
        return before > 0 or behind > 0
    for match in GAP.finditer(text):
        gap = match[0]
        if match[1] is not None:
            space = '\n' if columns(match.start() + 1) else ''
            keep = match.start() + bool(space)
        else:
            space = '\n' if gap.count('\n') > 1 or '\n' not in gap and len(gap) > 2 or '\n' in gap and columns(
                match.start() + gap.index('\n')) else ' '
            keep = match.start()
        parts += text[last:keep], space
        size += keep - last + len(space)
        last = match.end()
        starts.append(size)
        places.append(last)
    parts.append(text[last:])

    def place(at):
        index = bisect_right(starts, at) - 1
        return min(places[index] + at - starts[index], places[index + 1] - 1 if index + 1 < len(places) else len(text))
    return ''.join(parts), place


# The rows without a target
def edition_index(db, edition_id):
    names = ('item_id', 'kind', 'number', 'title', 'page_number', 'origin')
    return item_index([dict(zip(names, row)) for row in db.execute(
        f"SELECT {','.join(names)} FROM src_document_item WHERE edition_id=?", (edition_id,))])


def index_reader(db):
    """Function edition ID -> item index. The reader keeps the last index, since the rows come in the order of the editions."""
    held = {}

    def read(edition_id):
        if edition_id not in held:
            held.clear()
            held[edition_id] = edition_index(db, edition_id)
        return held[edition_id]
    return read


def document_reader(db):
    read = index_reader(db)

    def items(document_id):
        editions = [row[0] for row in db.execute('SELECT edition_id FROM document_edition WHERE document_id=? ORDER BY 1', (document_id,))]
        return read(editions[0]) if len(editions) == 1 else {}
    return items


def entity_forms(db):
    """Written form in lower case -> the active entities that have it."""
    forms = defaultdict(set)
    for entity, form in db.execute(
            'SELECT m.entity_id,f.written_form FROM kb_meaning m JOIN kb_entity e USING(entity_id) JOIN kb_meaning_form mf USING(meaning_id) '
            "JOIN kb_lexical_form f USING(form_id) WHERE m.valid_until IS NULL AND e.status='active' AND mf.form_type<>'misspelling'"):
        forms[SPACE.sub(' ', form.strip()).casefold()].add(entity)
    return forms


def short_of(key):
    """The short form of `abbreviation:SHORT|long form`, or the form of `entity:LANGUAGE|form`."""
    first, _, rest = key.partition(':')[2].partition('|')
    return first if key.startswith('abbreviation:') else rest


def names_of(long):
    """The names of a long form: in lower case as written, and without a plural s."""
    name = SPACE.sub(' ', long).casefold()
    return [name] + ([name[:-1]] if re.search(r'[^s\W]s$', name) else [])


def entity_target(names, forms):
    """The target fields of a name of an entity. names: written forms in the order of their use."""
    out = dict.fromkeys(TARGETS)
    found = sorted(next((forms[name] for name in names if forms.get(name)), ()))
    out['target_entity_id'] = found[0] if len(found) == 1 else None
    return dict(out, status='resolved' if len(found) == 1 else 'ambiguous' if found else 'open',
                reason=None if len(found) == 1 else 'several_entities' if found else 'no_entity',
                candidates_json=json.dumps([dict(entity_id=e) for e in found] if len(found) > 1 else []))


def complete(db, held=()):
    """The rows whose target fields change with the present items, documents and entities: the rows with status open or
    ambiguous, and the rows whose entity another entity replaces. Each row has link_id and the target fields. The
    function reads no page text and writes nothing. held: document IDs whose rows stay out."""
    for ident, entity in db.execute('SELECT link_id,replaced_by FROM src_passage_link JOIN kb_entity ON entity_id=target_entity_id '
                                    'WHERE replaced_by IS NOT NULL ORDER BY 1').fetchall():
        yield dict(link_id=ident, target_entity_id=entity, status='resolved')
    documents, read, other, forms, late = documents_of(db), index_reader(db), document_reader(db), None, []
    # The long form of an acronym gives evidence for its entity: the abbreviation rows come first.
    expansions = defaultdict(lambda: defaultdict(set))
    for source, key, entity in db.execute(
            'SELECT document_id,target_key,target_entity_id FROM src_passage_link JOIN src_source_passage USING(passage_id) '
            'JOIN document_section USING(section_id) JOIN document_edition USING(edition_id) '
            "WHERE link_kind='abbreviation' AND src_passage_link.status='resolved'"):
        expansions[source][short_of(key)].add(entity)
    for ident, kind, key, edition, document, *before in db.execute(
            'SELECT link_id,link_kind,target_key,edition_id,document_id,status,reason,candidates_json FROM src_passage_link '
            'JOIN src_source_passage USING(passage_id) JOIN document_section USING(section_id) '
            'JOIN document_edition USING(edition_id) '
            "WHERE src_passage_link.status<>'resolved' ORDER BY edition_id,passage_id,start_offset,link_kind,target_key").fetchall():
        if document in held:
            continue
        if kind in ITEM_KINDS or kind == 'standard':
            target = target_of(key, read(edition) if kind != 'standard' and '@' not in key else {}, documents, other)
        elif kind == 'abbreviation':
            if forms is None:
                forms = entity_forms(db)
            target = entity_target(names_of(key.partition('|')[2]), forms)
            if target['target_entity_id']:
                expansions[document][short_of(key)].add(target['target_entity_id'])
        else:
            late.append((ident, kind, key, document, before))
            continue
        if [target['status'], target['reason'], target['candidates_json']] != before:
            yield dict(link_id=ident, **target)
    if late:
        import entity_links
        forms = entity_links.Forms(db)
        for ident, kind, key, document, before in late:
            target = forms.accept(key, document, expansions[document][short_of(key)]) if kind == 'entity' else (
                forms.definition(key.partition(':')[2], document) if kind == 'definition' else None)
            if target and [target['status'], target['reason'], target['candidates_json']] != before:
                yield dict(link_id=ident, **target)


def open_counts(db):
    return [dict(link_kind=kind, status=status, reason=reason, count=count) for kind, status, reason, count in db.execute(
        "SELECT link_kind,status,reason,count(*) FROM src_passage_link WHERE status<>'resolved' GROUP BY 1,2,3 ORDER BY 1,2,3")]


# Commands
def json_lines(rows):
    return ''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in rows)


def titles_of_lists(source_lists):
    return [('doc:' + row['id'], row.get('title') or '') for path in source_lists or ()
            for row in map(json.loads, filter(str.strip, Path(path).read_text(encoding='utf-8').split('\n')))]


def sources_of(args, db):
    """The pairs (source ID, function that reads its page lines), in the order of the source IDs. A source ID of the
    command without pages raises ValueError in its function."""
    def absent(source_id):
        raise ValueError('no pages of this source')
    if args.pages:
        found = {path.stem: partial(read_pages, path) for path in args.pages.glob('*.jsonl')}
    else:
        found = {source_id: partial(stored_lines, db, source_id) for source_id, in db.execute(
            'SELECT DISTINCT source_id FROM discovery_record WHERE page_number IS NOT NULL')}
    return [(name, found.get(name) or partial(absent, name)) for name in sorted(set(args.ids) or found)]


def run_sources(args, db, build):
    """Call build(source ID, page lines) for each source. A source that fails gives one error line, and the next one runs."""
    counts, errors = Counter(), []
    for source_id, read in sources_of(args, db):
        try:
            counts.update(build(source_id, read()))
            counts['sources'] += 1
        except (ValueError, KeyError, TypeError, AttributeError, OSError) as error:
            errors.append(dict(source_id=source_id, error=f'{type(error).__name__}: {error}'))
    for error in errors:
        print(json.dumps(error, ensure_ascii=False), file=sys.stderr)
    print(json.dumps(dict(sorted(counts.items()), errors=len(errors))))
    return 1 if errors else 0


def extract(args):
    with open_read(args.db) if args.db else closing(sqlite3.connect(':memory:')) as db:
        stored = db if args.db else None
        documents = document_keys(sorted({**dict(titles_of_lists(args.source_list)), **(dict(db.execute(
            'SELECT document_id,title FROM source_document')) if stored else {})}.items()))

        def build(source_id, pages):
            items = items_of_pages(pages, edition_of(stored, source_id))
            rows = resolve(references(pages), items, documents)
            first = header(source_id, pages)
            write_atomic(args.out / 'items' / f'{source_id}.items.jsonl', json_lines([first, *items]))
            write_atomic(args.out / 'links' / f'{source_id}.links.jsonl', json_lines([first, *rows]))
            return Counter(pages=len(pages), items=len(items), links=len(rows)) + Counter(
                f"{row['link_kind']}.{row['status']}" for row in rows)
        return run_sources(args, stored, build)


def common_arguments(command):
    command.add_argument('ids', nargs='*', help='source IDs (default: each source)')
    command.add_argument('--out', type=Path, required=True, help='work folder of kb/ingest_loop.py')
    command.add_argument('--pages', type=Path, help='folder of the pages files (default: the pages of --db)')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    command = commands.add_parser('extract')
    common_arguments(command)
    command.add_argument('--db', type=Path, help='knowledge base, opened read-only')
    command.add_argument('--source-list', type=Path, action='append', help='source list, repeatable: the titles name further documents')
    for name in ('complete', 'open'):
        command = commands.add_parser(name)
        command.add_argument('--db', type=Path, required=True, help='knowledge base, opened read-only')
    commands.choices['complete'].add_argument('--out', type=Path, help='JSON Lines file (default: stdout)')
    args = parser.parse_args(argv)
    if args.db:
        name_unread(args.db)
    if args.command == 'extract':
        if not args.pages and not args.db:
            parser.error('extract needs --pages or --db')
        return extract(args)
    with open_read(args.db) as db:
        if args.command == 'open':
            print(json.dumps(open_counts(db), ensure_ascii=False, indent=1))
            return 0
        rows = list(complete(db))
    if args.out:
        write_atomic(args.out, json_lines(rows))
        print(json.dumps(dict(rows=len(rows), resolved=sum(row['status'] == 'resolved' for row in rows))))
    else:
        sys.stdout.write(json_lines(rows))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, sqlite3.Error) as error:
        record_stop(error)
        print(json.dumps({'error': f'{type(error).__name__}: {error}'}), file=sys.stderr)
        sys.exit(2)
