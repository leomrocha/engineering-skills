"""Load the sources of an ontology creation process into a knowledge base.

Input: --out DIR, the output folder of kb/extract.py (manifest.json, txt/), and --sources DIR, the folder of the
source files. The command reads the metadata of each source (title, publisher, edition, URL) from the manifest of
kb/extract.py. It reads no register file and no path outside these two folders. Each file of the manifest becomes
a source document: option --exclude NAME of kb/extract.py keeps a file out of the manifest.

Steps (all run by default, in this order):
  spans       Cut each text of OUT/txt into spans with kb/passages.py. Write, for each text, a span map
              (OUT/spans/NAME.spans.json: locator, anchor, key, offsets, line range, SHA-256 per span, and the
              span of each text line) and a passage map (OUT/spans/maps/NAME.map.json: span key -> passage ID).
              Write OUT/spans/_index.json. The files hold offsets and digests, no text.
  seed        Write the kb_domain row of --domain (default `ontology-engineering`, label from --domain-label, no
              parent) and kb_namespace rows from the prefixes that the .ttl, .owl and .rdf files of the manifest
              declare. Table kb_domain then holds two rows: `general`, which ontology.create writes for the
              meanings without subject domain, and the row of --domain. The step stops when the table holds another
              domain than `general` and --domain; --add-domain lets it add the row.
  load        Insert source_document, document_edition, document_section and src_source_passage rows from
              the manifest and the span maps. One document and one edition per source file. One section per text.
              One passage per span, with the SHA-256 of the span and no summary. The source ID is the file name.

The database opens with ontology.open_db(DB, MODE). MODE `load` (default) needs an existing ontology database.
MODE `init` creates it. This command never creates, moves or deletes a database file itself.
The rows follow MODE (ontology.insert): `load` inserts new rows, keeps each existing row and reports the count of
kept rows per table under the key skipped; `update` writes the values of the manifest over the existing rows.
The steps seed and load run in one transaction: an error in one of them leaves the rows of the database unchanged.

Command: uv run python -B kb/load_sources.py --sources DIR --out DIR --db FILE [--mode MODE] [--domain ID]
         [--domain-label TEXT] [--add-domain] [--archive DIR] [STEP ...]
The output is one JSON object with the row counts per table.
"""
import argparse
import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ontology  # noqa: E402
import passages  # noqa: E402
from ontology import insert, insert_or_fill  # noqa: E402

DEFAULT_DOMAIN = 'ontology-engineering'
DEFAULT_DOMAIN_LABEL = 'Ontology engineering'
UNKNOWN = 'unknown'
HTML_HEADING = r'^#\[h[1-6]'
HTML_MARK = re.compile(r'^\[h([1-6])(?: id=([^\]]*))?\]\s*(.*)$')
PAGE_MARK = re.compile(r'^=== page (\d+)\b')
TABLES = ('source_document', 'document_edition', 'document_section', 'src_source_passage', 'kb_namespace', 'kb_domain')


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def text_format(name):
    """(format, heading expression) that cuts the text NAME. HTML texts hold heading marks '#[hN id=ID] TITLE'."""
    if name.endswith(('.html.txt', '.htm.txt')):
        return 'markdown', HTML_HEADING
    if name.endswith('.md.txt'):
        return 'markdown', None
    return 'text', None


def read_manifest(out):
    return json.loads((Path(out) / 'manifest.json').read_text())


def source_texts(out):
    """The texts of the manifest: dicts with source (the file name), file, text, text_sha256, key. key is ''."""
    texts = []
    for entry in read_manifest(out)['files']:
        if entry.get('output'):
            texts.append(dict(source=entry['file'], file=entry['file'], text=Path(entry['output']).name,
                              text_sha256=entry['output_sha256'], key=''))
    return texts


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


def write_spans(out):
    """Step spans. Returns the index (text name -> summary)."""
    out = Path(out)
    spans_dir, maps_dir = out / 'spans', out / 'spans' / 'maps'
    maps_dir.mkdir(parents=True, exist_ok=True)
    index = {}
    for entry in source_texts(out):
        path = out / 'txt' / entry['text']
        digest, fmt, heading, cut, line_raw, line_span, _ = cut_text(path)
        if digest != entry['text_sha256']:
            raise ValueError(f"{path}: SHA-256 {digest} differs from manifest.json {entry['text_sha256']}")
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
    return index


TURTLE_PREFIX = re.compile(r'(?im)^\s*(?:@prefix|prefix)\s+([A-Za-z0-9_.-]*):\s*<([^>]*)>')
XML_ENTITY = re.compile(r'<!ENTITY\s+([A-Za-z0-9_.-]+)\s+["\']([^"\']*)["\']')
XML_PREFIX = re.compile(r'xmlns:([A-Za-z0-9_.-]+)\s*=\s*["\']([^"\']+)["\']')
SKIPPED_PREFIXES = {'', 'xml', 'xmlns'}


def declared_prefixes(sources, names=None):
    """Prefix declarations of the .ttl, .owl and .rdf files of SOURCES: list of (file, prefix, iri), file order.
    names: the file names to read (the files of the manifest); None reads each file of SOURCES."""
    out = []
    for path in sorted(p for p in Path(sources).iterdir() if p.is_file()):
        suffix = path.suffix.lower()
        if suffix not in ('.ttl', '.owl', '.rdf') or (names is not None and path.name not in names):
            continue
        text = path.read_text(encoding='utf-8', errors='replace')
        pattern = TURTLE_PREFIX if suffix == '.ttl' else XML_PREFIX
        entities = dict(XML_ENTITY.findall(text)) if suffix != '.ttl' else {}
        for prefix, iri in pattern.findall(text):
            iri = re.sub(r'&([A-Za-z0-9_.-]+);', lambda m: entities.get(m.group(1), m.group(0)), iri).strip()
            if prefix not in SKIPPED_PREFIXES and iri and '&' not in iri:
                out.append((path.name, prefix, iri))
    return out


def seed(db, sources, domain=DEFAULT_DOMAIN, label=None, add_domain=False, names=None):
    """Step seed. Returns the report: domain, namespaces added, prefixes skipped with the reason. The caller holds
    the transaction. ValueError when kb_domain holds another domain than `general` and domain, unless add_domain."""
    if label is None:
        label = DEFAULT_DOMAIN_LABEL if domain == DEFAULT_DOMAIN else domain
    others = [d for d, in db.execute('SELECT domain_id FROM kb_domain WHERE domain_id NOT IN (?,?) ORDER BY 1',
                                     (ontology.GENERAL, domain))]
    if others and not add_domain:
        raise ValueError(f"kb_domain holds the domain {', '.join(others)}; --add-domain adds the domain {domain}")
    stored = dict(db.execute('SELECT prefix,iri FROM kb_namespace'))
    by_iri = {iri: prefix for prefix, iri in stored.items()}
    skipped, added = [], []
    for file, prefix, iri in declared_prefixes(sources, names):
        if prefix in stored and stored[prefix] == iri:
            continue
        if prefix in stored:
            skipped.append(dict(file=file, prefix=prefix, iri=iri, reason=f'prefix holds {stored[prefix]}'))
        elif iri in by_iri:
            skipped.append(dict(file=file, prefix=prefix, iri=iri, reason=f'IRI holds prefix {by_iri[iri]}'))
        else:
            stored[prefix], by_iri[iri] = iri, prefix
            added.append(prefix)
    insert(db, 'kb_domain', (domain, label, None, None))
    for prefix in added:
        insert(db, 'kb_namespace', (prefix, stored[prefix]))
    return dict(domain=domain, namespaces_added=sorted(added), namespaces_skipped=skipped)


def load(db, out):
    """Step load. Returns the count of passages inserted. The caller holds the transaction."""
    out = Path(out)
    files = {e['file']: e for e in read_manifest(out)['files']}
    texts = {t['source']: t for t in source_texts(out)}
    before = db.execute('SELECT count(*) FROM src_source_passage').fetchone()[0]
    for name, entry in files.items():
        meta = entry.get('metadata') or {}
        document, edition = 'doc:' + name, 'ed:' + name
        insert(db, 'source_document', (document, meta.get('publisher') or UNKNOWN,
                                       meta.get('title') or Path(name).stem))
        insert(db, 'document_edition', (edition, document, meta.get('edition') or UNKNOWN, 'unclassified',
                                        meta.get('download_url') or meta.get('url') or ''))
        text = texts.get(name)
        if not text:
            continue
        section = 'sec:' + name
        insert(db, 'document_section', (section, edition, 'whole document'))
        record = json.loads((out / 'spans' / f"{text['text']}.spans.json").read_text())
        if record['text_sha256'] != text['text_sha256']:
            raise ValueError(f"{text['text']}: span map is stale; run step spans")
        for item in record['spans']:
            insert_or_fill(db, 'src_source_passage', (item['passage_id'], section, None, item['ordinal'],
                                                      item['locator'], None, item['span_sha256']))
    return db.execute('SELECT count(*) FROM src_source_passage').fetchone()[0] - before


def counts(db):
    return {t: db.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in TABLES}


def run(out, sources, db_path, steps, mode='load', domain=DEFAULT_DOMAIN, domain_label=None, archive=None,
        add_domain=False):
    """Run the steps. seed and load run in one transaction of the connection of ontology.open_db(db_path, mode)."""
    result = {}
    if 'spans' in steps:
        index = write_spans(out)
        result['spans'] = dict(texts=len(index), spans=sum(v['span_count'] for v in index.values()))
    if 'seed' in steps or 'load' in steps:
        db = ontology.open_db(db_path, mode, archive)
        try:
            names = {e['file'] for e in read_manifest(out)['files']}
            with db:
                db.execute('BEGIN IMMEDIATE')
                if 'seed' in steps:
                    result['seed'] = seed(db, sources, domain, domain_label, add_domain, names)
                if 'load' in steps:
                    result['passages_inserted'] = load(db, out)
                if db.execute('PRAGMA foreign_key_check').fetchall():
                    raise ValueError('foreign key check fails')
            result['skipped'] = dict(db.skipped or {})
            result['rows'] = counts(db)
        finally:
            db.close()
    result['database'] = str(db_path)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--sources', type=Path, required=True)
    parser.add_argument('--db', type=Path, required=True)
    parser.add_argument('--mode', choices=['init', 'load', 'update', 'overwrite'], default='load')
    parser.add_argument('--domain', default=DEFAULT_DOMAIN)
    parser.add_argument('--domain-label')
    parser.add_argument('--add-domain', action='store_true',
                        help='add the row of --domain to a database that holds another domain than general')
    parser.add_argument('--archive', type=Path, help='archive folder; MODE overwrite requires it')
    parser.add_argument('steps', nargs='*', choices=['spans', 'seed', 'load'])
    a = parser.parse_args()
    steps = a.steps or ['spans', 'seed', 'load']
    print(json.dumps(run(a.out, a.sources, a.db, steps, a.mode, a.domain, a.domain_label, a.archive, a.add_domain),
                     indent=1, ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, sqlite3.Error) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        sys.exit(2)
