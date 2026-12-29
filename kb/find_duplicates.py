"""Find sources with the same file and sources with the same title and nearly the same text.

The output file has two lists. ``same_file`` holds the groups with the same SHA-256 digest of the file: a reader skips
the sources in ``skip``. ``same_title`` holds the groups with the same normalized title and nearly the same text: no
source of that list is skipped, a reviewer decides. In each group ``keep`` names the first source with records or
passages, else the first source of the lists.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import sys
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collection_store import name_unread  # noqa: E402
import detect_languages  # noqa: E402
import discovery  # noqa: E402
import pdf_pages  # noqa: E402

SHINGLE = 5


def normal_title(title):
    """Return the title without case, accents, punctuation and the text in brackets."""
    title = unicodedata.normalize('NFKD', re.sub(r'\([^()]*\)', ' ', title))
    title = ''.join(char for char in title if not unicodedata.combining(char))
    return ' '.join(re.findall(r'\w+', title.casefold()))


def shingles(texts):
    words = re.findall(r'\w+', ' '.join(texts).casefold())
    return {hash(tuple(words[start:start + SHINGLE])) for start in range(max(1, len(words) - SHINGLE + 1))} if words else set()


def similarity(first, second):
    """Return the share of common word sequences (Jaccard index)."""
    return len(first & second) / len(first | second) if first and second else 0.0


def group(ids, used):
    """Return one group. ``ids`` keeps the order of the lists."""
    keep = next((source_id for source_id in ids if source_id in used), ids[0])
    return {'keep': keep, 'skip': [source_id for source_id in ids if source_id != keep]}


def used_sources(database, records):
    """Return the IDs of the sources with passages in the database or a record file."""
    used = {path.name.split('.records.json')[0] for path in Path(records).glob('*.records.json')} if records else set()
    if database:
        used |= {document_id.removeprefix('doc:') for document_id, in database.execute(
            'SELECT DISTINCT e.document_id FROM src_source_passage p JOIN document_section s USING(section_id) '
            'JOIN document_edition e USING(edition_id)')}
    return used


def find(rows, used, texts, threshold=.9):
    """Return both lists of groups. ``texts`` returns the texts of a source ID."""
    digests, titles = defaultdict(list), defaultdict(list)
    for row in rows:
        digests[row['digest']].append(row['id'])
        titles[normal_title(row.get('title') or '')].append(row['id'])
    same_file = [{'sha256': digest, **group(ids, used)} for digest, ids in digests.items() if digest and len(ids) > 1]
    skipped = {source_id for item in same_file for source_id in item['skip']}
    same_title = []
    for title, ids in titles.items():
        ids = [source_id for source_id in ids if source_id not in skipped]
        if not title or len(ids) < 2:
            continue
        sets = {source_id: shingles(texts(source_id)) for source_id in ids}
        while ids:
            first, *rest = ids
            near = {other: round(similarity(sets[first], sets[other]), 3) for other in rest}
            near = {other: value for other, value in near.items() if value >= threshold}
            if near:
                item = group([first, *near], used)
                same_title.append({'title': title, 'keep': item['keep'], 'others': item['skip'],
                                   'similarity': min(near.values())})
            ids = [other for other in rest if other not in near]
    return {'same_file': same_file, 'same_title': same_title}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--sources', type=Path, nargs='+', required=True, help='source lists (JSON Lines)')
    parser.add_argument('--pages', type=Path, help='folder with SOURCE_ID.jsonl page files')
    parser.add_argument('--records', type=Path, help='folder with SOURCE_ID.records.json files')
    parser.add_argument('--database', type=Path, help='knowledge base, opened read-only')
    parser.add_argument('--threshold', type=float, default=.9, help='smallest similarity of the second list')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args(argv)
    if args.database:
        name_unread(args.database)
    rows, unread = pdf_pages.read_sources(args.sources), []
    for row in rows:
        try:
            row['digest'] = discovery._digest(row['file'])
        except OSError as error:
            row['digest'] = row.get('sha256')
            unread.append({'source_id': row['id'], 'error': f'{type(error).__name__}: {error}'})
    with closing(detect_languages.open_readonly(args.database) if args.database else sqlite3.connect(':memory:')) as db:
        database = args.database and db
        result = find(rows, used_sources(database, args.records),
                      lambda source_id: detect_languages.source_text(source_id, args.pages, database), args.threshold)
    result['unread_files'] = unread
    pdf_pages.write_atomic(args.out, json.dumps(result, ensure_ascii=False, indent=1) + '\n')
    print(json.dumps({'sources': len(rows), 'same_file_groups': len(result['same_file']),
                      'skipped_sources': sum(len(item['skip']) for item in result['same_file']),
                      'same_title_groups': len(result['same_title']), 'unread_files': len(unread)}))
    return 0


if __name__ == '__main__':
    sys.exit(main())
