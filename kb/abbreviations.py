"""Find the abbreviations that a source explains, as `long form (SHORT)`. The script writes files only.

  abbreviations.py --db FILE --out WORK [--pages DIR] [IDs]
      WORK/links/ID.abbreviation_links.jsonl         rows of src_passage_link, behind the header line of kb/links.py
      WORK/records/ID.abbreviations.records.json     proposed forms (form_type `abbreviation`) for kb/ingest_loop.py

The script reads the page text (--pages, or the pages that --db holds) and the forms of the active entities. It opens the
knowledge base read-only.

Pair: a parenthesis with 2 to 10 characters, no space and two or more capitals, and the words before it. The method
matches the characters of the short form from right to left; its first character starts a word. An accent makes no
difference: `É` matches `E`. The word `à` gives no letter.
A long form with a bracket, an operator or a slash gives no pair, and so do a long form that holds the short form, one
that starts with a conjunction, one that repeats a word of its own start, one word that only continues the short form, and one
whose last word lacks the last letter of the short form. A long form of several words gives at least half of the letters
at the starts of its words, and both letters of a short form of two. A bullet ends the search.

One row stands for one (source, short form, long form), at the first position of the short form. The target is the
entity with the long form: resolved, ambiguous, or open with the reason no_entity. Two long forms of one short form both
stay. Target key: `abbreviation:SHORT|long form in lower case`. A plural `s` leaves both parts of a pair (`PLCs`).

Proposed form: only for a resolved pair whose entity has one meaning in the same source and lacks the short form.
Two long forms of one entity give one form.
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import sqlite3
import sys
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parent))
from checks import record_stop  # noqa: E402
from collection_store import name_unread  # noqa: E402
import links  # noqa: E402
from pdf_pages import write_atomic  # noqa: E402

METHOD, VERSION = 'long_form_match', '2'
PAREN = re.compile(r'\(\s*([^\W_][\w&/.\-+\u2019\']{1,9})\s*[\u00ae\u2122]?\s*\)')
BEFORE = 300            # characters before the parenthesis: more than the longest long form
REFUSED = re.compile(r'[(){}\[\]<>=|:;—]|(?<!\w)/|/(?!\w)')
BULLET = re.compile(r'[\u2022\u2023\u25aa-\u25ff\u2043\u27a2\ue000-\uf8ff]')   # a list item starts behind it
ARTICLE = re.compile(r"^[ldLD]['\u2019](?=\w)")
NOTE = re.compile(r'(?<=[a-z]{3})\d+$')      # the number of a footnote
YEAR = re.compile(r"['\u2019]\d\d$")          # APSEC'05
TO = re.compile(r'(?<!\w)[àÀ](?!\w)')       # the word `à`: no long form starts with it
CONJUNCTION = re.compile(r'(?:and|or|et|ou|und|oder|y|e|o)(?:\s|$)', re.I)


def plain(text):
    """The text in lower case with one character for each character, without its accents: `É` gives `e`."""
    return ''.join(unicodedata.normalize('NFD', char.lower())[0] for char in text)


def long_form(short, words):
    """The shortest end of words that holds the characters of the short form in order, or None."""
    at, letters, short = len(words), plain(TO.sub(' ', words)), plain(short)
    for index in range(len(short) - 1, -1, -1):
        char = short[index]
        if not char.isalnum():
            continue
        at -= 1
        while at >= 0 and (letters[at] != char or index == 0 and at > 0 and words[at - 1].isalnum()):
            at -= 1
        if at < 0:
            return None
    return words[words.rfind(' ', 0, at) + 1:]


def initials(short, words):
    """The count of the letters of the short form that the starts of the words give, in order."""
    short, starts = [ch for ch in plain(short) if ch.isalnum()], [part[0] for part in re.findall(r'\w+', plain(words))]
    row = [0] * (len(starts) + 1)
    for letter in short:
        before = row
        row = [0]
        for index, start in enumerate(starts):
            row.append(before[index] + 1 if start == letter else max(before[index + 1], row[index]))
    return row[-1]


def pair(short, before):
    """The long form of a short form in the text before its parenthesis, or None."""
    if sum(ch.isupper() for ch in short) < 2:
        return None
    short = YEAR.sub('', short)
    core = short[:-1] if short.endswith('s') and short[:-1].isupper() and len(short) > 2 else short
    # A line number of the page (`out-of- 247 specification`) is no word.
    before = [word for word in BULLET.split(before)[-1].split() if not word.isdigit() or word in short][-min(len(short) + 5, len(short) * 2):]
    found = long_form(core, ' '.join(before))
    if not found:
        return None
    # `Parametric Polymorphism factor (PPF)`: a word before the match can give one more letter.
    left = before[:len(before) - len(found.split())]
    joint = left[-1:] if left and CONJUNCTION.fullmatch(left[-1]) else []
    longer = ' '.join([*left[-1 - len(joint):], found])
    if len(left) > len(joint) and plain(longer[0]) == plain(short[0]) and initials(core, longer) > initials(core, found):
        found = longer
    found = found.strip('\u201c\u201d"\u2018\u2019\' \u00ae\u2122,')
    found = NOTE.sub('', ARTICLE.sub('', found))
    words = plain(found).split()
    starts, letters = initials(core, found), sum(ch.isalnum() for ch in core)
    if (len(found) <= len(short) or REFUSED.search(found) or plain(short) in words or CONJUNCTION.match(found)
            or len(words) > 1 and (starts * 2 < letters or starts < letters == 2)
            or len(words) == 1 and words[0].startswith(plain(short)) or not words or words[0] in words[1:] or plain(core[-1]) not in words[-1]):
        return None
    return found


def singular(short, long):
    """The pair without a plural s and without a year."""
    short = YEAR.sub('', short)
    if short.endswith('s') and short[:-1].isupper():
        short = short[:-1]
        for ending, one in (('ies', 'y'), ('ches', 'ch'), ('shes', 'sh'), ('sses', 'ss'), ('xes', 'x'), ('ss', 'ss'), ('s', '')):
            if long.endswith(ending):
                long = long.removesuffix(ending) + one
                break
    return short, long


def pairs_of_source(pages):
    """The pairs of a source in text order: dict with line, start, end, short, long, count."""
    found = {}
    for line in pages:
        flat, place = links.flat_text(line['text'])
        for match in PAREN.finditer(flat):
            long = pair(match[1], flat[max(0, match.start() - BEFORE):match.start()])
            if not long:
                continue
            short, long = singular(match[1], long)
            key = f'abbreviation:{short}|{long.casefold()}'
            if key in found:
                found[key]['count'] += found[key]['line'] is line
            else:
                found[key] = dict(line=line, start=place(match.start(1)), end=place(match.end(1) - 1) + 1, short=short, long=long,
                                  count=1, key=key)
    return list(found.values())


def read_meanings(db):
    """(entity ID, document ID) -> [(meaning ID, passage ID)] of the current meanings, and entity ID -> its written forms."""
    meanings, written = defaultdict(list), defaultdict(set)
    for entity, meaning, passage, document in db.execute(
            'SELECT entity_id,meaning_id,passage_id,document_id FROM kb_meaning JOIN src_source_passage USING(passage_id) '
            'JOIN document_section USING(section_id) JOIN document_edition USING(edition_id) WHERE valid_until IS NULL ORDER BY 2'):
        meanings[entity, document].append((meaning, passage))
    for entity, form in db.execute('SELECT entity_id,written_form FROM kb_meaning JOIN kb_meaning_form USING(meaning_id) '
                                   'JOIN kb_lexical_form USING(form_id)'):
        written[entity].add(form)
    return meanings, written


def link_rows(pairs, forms):
    """The rows of src_passage_link of the pairs. forms: entity_forms() of kb/links.py."""
    return [links.link_row(p['line'], 'abbreviation', p['start'], p['end'], p['key'],
                           links.entity_target(links.names_of(p['long']), forms), METHOD, VERSION, p['count']) for p in pairs]


def proposed_forms(rows, pairs, document, meanings, written, languages):
    """The forms for the resolved pairs whose entity has one meaning in the document and lacks the short form."""
    out, seen = [], set()
    for row, p in zip(rows, pairs):
        found = meanings.get((row['target_entity_id'], document), ())
        if len(found) == 1 and p['short'] not in written[row['target_entity_id']] and (found[0][0], p['short']) not in seen:
            seen.add((found[0][0], p['short']))
            out.append(dict(meaning_id=found[0][0], written_form=p['short'], form_type='abbreviation',
                            language=languages.get(p['line']['page_number']) or p['line'].get('language') or 'und', passage_id=row['passage_id']))
    return sorted(out, key=lambda row: (row['meaning_id'], row['written_form']))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    links.common_arguments(parser)
    parser.add_argument('--db', type=Path, required=True, help='knowledge base, opened read-only')
    args = parser.parse_args(argv)
    name_unread(args.db)
    with links.open_read(args.db) as db:
        forms, (meanings, written) = links.entity_forms(db), read_meanings(db)

        def build(source_id, pages):
            languages = dict(db.execute('SELECT page_number,language FROM discovery_record WHERE source_id=? AND page_number IS NOT NULL', (source_id,)))
            pairs = pairs_of_source(pages)
            rows = link_rows(pairs, forms)
            proposed = proposed_forms(rows, pairs, 'doc:' + source_id, meanings, written, languages)
            write_atomic(args.out / 'links' / f'{source_id}.abbreviation_links.jsonl',
                         links.json_lines([links.header(source_id, pages, METHOD, VERSION), *rows]))
            path = args.out / 'records' / f'{source_id}.abbreviations.records.json'
            if proposed or path.exists():
                write_atomic(path, json.dumps(dict(forms=proposed), ensure_ascii=False, indent=1))
            return Counter(pages=len(pages), links=len(rows), forms=len(proposed)) + Counter(row['status'] for row in rows)
        return links.run_sources(args, db, build)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, sqlite3.Error) as error:
        record_stop(error)
        print(json.dumps({'error': f'{type(error).__name__}: {error}'}), file=sys.stderr)
        sys.exit(2)
