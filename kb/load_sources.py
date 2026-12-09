"""Load the source register of the ontology creation process into a new knowledge base.

Steps (all run by default, in this order):
  spans       Cut each text of ONCE/txt into spans with kb/passages.py. Write, for each text, a span map
              (ONCE/spans/NAME.spans.json: locator, anchor, key, offsets, line range, SHA-256 per span, and the
              span of each text line) and a passage map (ONCE/spans/maps/NAME.map.json: span key -> passage ID).
              Write ONCE/spans/_index.json. Add the folder to ONCE/INDEX.md. The files hold offsets and digests, no text.
  database    Create an empty knowledge base: kb/schema.sql, then the ontology layer of kb/ontology.sql
              (ontology.create). The default path is kb/ontology-creation/ontology-creation.sqlite3, the db key of
              kb/ontology-creation/checks.json; triage reads triage_rules.json from that folder. A file at that path
              moves to the archive folder first, with its -wal, -shm and -journal files under the archived name.
  seed        Fill kb_domain from SOURCES/REGISTER.md (one domain per register row, under the domain
              `ontology-engineering`) and kb_namespace from the prefixes that the .ttl, .owl and .rdf files of
              SOURCES declare.
  load        Insert source_document, document_edition, document_section and src_source_passage rows from
              ONCE/sources.json and the span maps. One document and one edition per source. One section per text.
              One passage per span, with the SHA-256 of the span and no summary.

Command: python -B kb/load_sources.py [--once DIR] [--sources DIR] [--db FILE] [--archive DIR] [STEP ...]
The output is one JSON object with the row counts per table.
"""
import argparse
import hashlib
import json
import re
import shutil
import sqlite3
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ontology  # noqa: E402
import passages  # noqa: E402
from relational import insert  # noqa: E402

DEFAULT_ONCE = ROOT / 'tmp' / 'once'
DEFAULT_SOURCES = ROOT / '_local' / 'sources'
DEFAULT_ARCHIVE = ROOT / '_local' / 'archive'
DEFAULT_DB = ontology.ROOT / 'ontology-creation' / 'ontology-creation.sqlite3'
ROOT_DOMAIN = 'ontology-engineering'
HTML_HEADING = r'^#\[h[1-6]'
HTML_MARK = re.compile(r'^\[h([1-6])(?: id=([^\]]*))?\]\s*(.*)$')
PAGE_MARK = re.compile(r'^=== page (\d+)\b')
SOURCE_ID = re.compile(r'OC-(S\d{3})')
TABLES = ('source_document', 'document_edition', 'document_section', 'src_source_passage', 'kb_namespace', 'kb_domain')
INDEX_LINE = ('- `tmp/once/spans/` | span map and span digests of each file of `tmp/once/txt/`: locator, line range, SHA-256 '
              'per span; passage maps in `tmp/once/spans/maps/`; `_index.json` | `kb/load_sources.py spans`')


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def text_format(name):
    """(format, heading expression) that cuts the text NAME. HTML texts hold heading marks '#[hN id=ID] TITLE'."""
    if name.endswith('.html.txt'):
        return 'markdown', HTML_HEADING
    if name.endswith('.md.txt'):
        return 'markdown', None
    return 'text', None


def source_texts(once):
    """The texts of sources.json: dicts with source, file, role, text, text_sha256, key. key is '' for the original
    file and the file name below the source ID for a publisher file."""
    data = json.loads((once / 'sources.json').read_text())
    out = []
    for source in data['sources']:
        for entry in source['files']:
            if not entry.get('text_output'):
                continue
            name = Path(entry['text_output']).name
            stem = entry['file'][len('OC-' + source['id']):].lstrip('-')
            out.append(dict(source=source['id'], file=entry['file'], role=entry['role'], text=name,
                            text_sha256=entry['text_sha256'], key='' if entry['role'] == 'original' else stem))
    return out


def passage_id(source, key, ordinal):
    return f"psg:{source}:{key + ':' if key else ''}{ordinal + 1:04d}"


def cut_text(path):
    """Spans of one text file with the line range and the page of each span.

    The locator and the anchor of an HTML text come from the heading mark '#[hN id=ID] TITLE'. The level of an
    HTML span is N. Lines are numbered from 1 in the file (raw) and in the normalized text of kb/passages.py (norm).
    Returns (text SHA-256, format, heading, spans, line_raw, line_span, normalized text). line_raw and line_span
    give, for each normalized line, its file line and the ordinal of its span."""
    path = Path(path)
    fmt, heading = text_format(path.name)
    text, cut = passages.spans(path, fmt, heading)
    raw = path.read_text(encoding='utf-8', errors='replace').split('\n')
    line_raw = [i + 1 for i, line in enumerate(raw) if ' '.join(line.split())]
    norm = text.split('\n')[:-1]
    if len(norm) != len(line_raw):
        raise ValueError(f'{path}: normalized text has {len(norm)} lines, file has {len(line_raw)} lines with text')
    page, pages = None, []
    for line in norm:
        match = PAGE_MARK.match(line)
        page = int(match.group(1)) if match else page
        pages.append(page)
    seen, keys, out = {}, set(), []
    line_span = [None] * len(norm)
    for item in cut:
        first = text.count('\n', 0, item['start'])
        last = text.count('\n', 0, item['end']) - 1
        locator, anchor, level = item['locator'], item['anchor'], item['level']
        if fmt == 'markdown' and heading == HTML_HEADING and not locator == '(front matter)':
            mark = HTML_MARK.match(locator)
            if mark:
                level, anchor = int(mark.group(1)), mark.group(2) or None
                locator = mark.group(3).strip() or anchor or '(untitled)'
        seen[locator] = seen.get(locator, 0) + 1
        key = anchor or (locator if seen[locator] == 1 else f'{locator} #{seen[locator]}')
        while key in keys:
            key += '+'
        keys.add(key)
        for n in range(first, last + 1):
            line_span[n] = item['ordinal']
        out.append(dict(ordinal=item['ordinal'], level=level, locator=locator, anchor=anchor, key=key,
                        start=item['start'], end=item['end'], norm_first_line=first + 1, norm_last_line=last + 1,
                        file_first_line=line_raw[first], file_last_line=line_raw[last], page=pages[first],
                        span_sha256=item['span_sha256']))
    return sha256_file(path), fmt, heading, out, line_raw, line_span, text


def write_spans(once):
    """Step spans. Returns the index (text name -> summary)."""
    once = Path(once)
    spans_dir, maps_dir = once / 'spans', once / 'spans' / 'maps'
    maps_dir.mkdir(parents=True, exist_ok=True)
    index = {}
    for entry in source_texts(once):
        path = once / 'txt' / entry['text']
        digest, fmt, heading, cut, line_raw, line_span, _ = cut_text(path)
        if digest != entry['text_sha256']:
            raise ValueError(f"{path}: SHA-256 {digest} differs from sources.json {entry['text_sha256']}")
        for item in cut:
            item['passage_id'] = passage_id(entry['source'], entry['key'], item['ordinal'])
        record = dict(source=entry['source'], file=entry['file'], text=entry['text'], format=fmt, heading=heading,
                      text_sha256=digest, span_count=len(cut), spans=cut, line_raw=line_raw, line_span=line_span)
        (spans_dir / f"{entry['text']}.spans.json").write_text(json.dumps(record, indent=1, ensure_ascii=False) + '\n')
        mapping = {item['key']: item['passage_id'] for item in cut}
        (maps_dir / f"{entry['text']}.map.json").write_text(json.dumps(mapping, indent=1, ensure_ascii=False) + '\n')
        index[entry['text']] = dict(source=entry['source'], file=entry['file'], format=fmt, heading=heading,
                                    text_sha256=digest, span_count=len(cut), lines=len(line_raw))
    (spans_dir / '_index.json').write_text(json.dumps(index, indent=1, sort_keys=True) + '\n')
    add_index_line(once)
    return index


def add_index_line(once):
    path = Path(once) / 'INDEX.md'
    lines = path.read_text().split('\n')
    if any('tmp/once/spans/' in line and line.startswith('- ') for line in lines):
        return False
    last = None
    for i, line in enumerate(lines):
        if line.startswith('## '):
            break
        if line.startswith('- `tmp/once/'):
            last = i
    if last is None:
        raise ValueError(f'{path}: no list of outputs')
    lines.insert(last + 1, INDEX_LINE)
    path.write_text('\n'.join(lines))
    return True


def create_database(db_path, archive):
    """Step database. Moves a file at db_path to archive, then creates the empty layers. Returns the archived path."""
    db_path, archive = Path(db_path), Path(archive)
    sides = [Path(str(db_path) + suffix) for suffix in ('-wal', '-shm', '-journal')]
    moved = None
    if db_path.exists() or any(side.exists() for side in sides):
        archive.mkdir(parents=True, exist_ok=True)
        target = archive / db_path.name
        if target.exists() or any(Path(str(target) + side.name[len(db_path.name):]).exists() for side in sides):
            target = archive / f'{db_path.stem}-{date.today():%Y%m%d}{db_path.suffix}'
        for path in [target] + [Path(str(target) + side.name[len(db_path.name):]) for side in sides]:
            if path.exists():
                raise ValueError(f'{path} exists')
        if db_path.exists():
            shutil.move(str(db_path), str(target))
            moved = target
        for side in sides:
            if side.exists():
                shutil.move(str(side), str(target) + side.name[len(db_path.name):])
    with sqlite3.connect(db_path) as db:
        db.execute('PRAGMA foreign_keys=ON')
        db.executescript((ontology.ROOT / 'schema.sql').read_text())
        ontology.create(db)
    return moved


def register_rows(sources):
    """Rows of the table of REGISTER.md: dicts with id, file, title, publisher, edition, url, licence, format, sha256."""
    rows = []
    for line in (Path(sources) / 'REGISTER.md').read_text().split('\n'):
        cells = [c.strip() for c in line.strip().strip('|').split('|')]
        if len(cells) == 9 and re.fullmatch(r'S\d{3}', cells[0]):
            rows.append(dict(zip(('id', 'file', 'title', 'publisher', 'edition', 'url', 'licence', 'format', 'sha256'),
                                 [c.strip('`') for c in cells])))
    return rows


TURTLE_PREFIX = re.compile(r'(?im)^\s*(?:@prefix|prefix)\s+([A-Za-z0-9_.-]*):\s*<([^>]*)>')
XML_ENTITY = re.compile(r'<!ENTITY\s+([A-Za-z0-9_.-]+)\s+["\']([^"\']*)["\']')
XML_PREFIX = re.compile(r'xmlns:([A-Za-z0-9_.-]+)\s*=\s*["\']([^"\']+)["\']')
SKIPPED_PREFIXES = {'', 'xml', 'xmlns'}


def declared_prefixes(sources):
    """Prefix declarations of the .ttl, .owl and .rdf files of SOURCES: list of (file, prefix, iri), file order."""
    out = []
    for path in sorted(Path(sources).glob('OC-*')):
        suffix = path.suffix.lower()
        if suffix not in ('.ttl', '.owl', '.rdf'):
            continue
        text = path.read_text(encoding='utf-8', errors='replace')
        pattern = TURTLE_PREFIX if suffix == '.ttl' else XML_PREFIX
        entities = dict(XML_ENTITY.findall(text)) if suffix != '.ttl' else {}
        for prefix, iri in pattern.findall(text):
            iri = re.sub(r'&([A-Za-z0-9_.-]+);', lambda m: entities.get(m.group(1), m.group(0)), iri).strip()
            if prefix not in SKIPPED_PREFIXES and iri and '&' not in iri:
                out.append((path.name, prefix, iri))
    return out


def seed(db, sources):
    """Step seed. Returns the report: domains and namespaces added, prefixes skipped with the reason."""
    rows = register_rows(sources)
    if not rows:
        raise ValueError(f'{sources}/REGISTER.md: no register row')
    stored = dict(db.execute('SELECT prefix,iri FROM kb_namespace'))
    by_iri = {iri: prefix for prefix, iri in stored.items()}
    skipped, added = [], []
    for file, prefix, iri in declared_prefixes(sources):
        if prefix in stored and stored[prefix] == iri:
            continue
        if prefix in stored:
            skipped.append(dict(file=file, prefix=prefix, iri=iri, reason=f'prefix holds {stored[prefix]}'))
        elif iri in by_iri:
            skipped.append(dict(file=file, prefix=prefix, iri=iri, reason=f'IRI holds prefix {by_iri[iri]}'))
        else:
            stored[prefix], by_iri[iri] = iri, prefix
            added.append(prefix)
    with db:
        insert(db, 'kb_domain', (ROOT_DOMAIN, 'Ontology engineering', None, None))
        for row in rows:
            insert(db, 'kb_domain', (row['id'], row['title'], ROOT_DOMAIN, None))
        for prefix in added:
            insert(db, 'kb_namespace', (prefix, stored[prefix]))
    return dict(domains=len(rows) + 1, namespaces_added=sorted(added), namespaces_skipped=skipped)


def load(db, once):
    """Step load. Returns the count of passages inserted."""
    once = Path(once)
    data = json.loads((once / 'sources.json').read_text())
    sources = {s['id']: s for s in data['sources']}
    texts = source_texts(once)
    before = db.execute('SELECT count(*) FROM src_source_passage').fetchone()[0]
    with db:
        for entry in texts:
            source = sources[entry['source']]
            document, edition = 'doc:' + entry['source'], 'ed:' + entry['source']
            insert(db, 'source_document', (document, source['publisher'], source['title']))
            insert(db, 'document_edition', (edition, document, source['edition'], 'unclassified', source['url']))
            section = 'sec:' + entry['source'] + (':' + entry['key'] if entry['key'] else '')
            insert(db, 'document_section', (section, edition, 'whole document' if not entry['key'] else entry['key']))
            record = json.loads((once / 'spans' / f"{entry['text']}.spans.json").read_text())
            if record['text_sha256'] != entry['text_sha256']:
                raise ValueError(f"{entry['text']}: span map is stale; run step spans")
            for item in record['spans']:
                insert(db, 'src_source_passage', (item['passage_id'], section, None, item['ordinal'], item['locator'],
                                                  None, item['span_sha256']))
    return db.execute('SELECT count(*) FROM src_source_passage').fetchone()[0] - before


def counts(db):
    return {t: db.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in TABLES}


def run(once, sources, db_path, archive, steps):
    out = {}
    if 'spans' in steps:
        index = write_spans(once)
        out['spans'] = dict(texts=len(index), spans=sum(v['span_count'] for v in index.values()))
    if 'database' in steps:
        moved = create_database(db_path, archive)
        out['archived'] = str(moved) if moved else None
    if 'seed' in steps or 'load' in steps:
        with sqlite3.connect(db_path) as db:
            db.execute('PRAGMA foreign_keys=ON')
            if 'seed' in steps:
                out['seed'] = seed(db, sources)
            if 'load' in steps:
                out['passages_inserted'] = load(db, once)
            if db.execute('PRAGMA foreign_key_check').fetchall():
                raise ValueError('foreign key check fails')
            out['rows'] = counts(db)
    out['database'] = str(db_path)
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--once', type=Path, default=DEFAULT_ONCE)
    parser.add_argument('--sources', type=Path, default=DEFAULT_SOURCES)
    parser.add_argument('--db', type=Path, default=DEFAULT_DB)
    parser.add_argument('--archive', type=Path, default=DEFAULT_ARCHIVE)
    parser.add_argument('steps', nargs='*', choices=['spans', 'database', 'seed', 'load'])
    a = parser.parse_args()
    steps = a.steps or ['spans', 'database', 'seed', 'load']
    print(json.dumps(run(a.once, a.sources, a.db, a.archive, steps), indent=1, ensure_ascii=False))


if __name__ == '__main__':
    main()
