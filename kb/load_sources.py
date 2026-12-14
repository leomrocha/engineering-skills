"""Load the sources of an ontology creation process into a knowledge base.

Input: --source-list FILE (the JSON Lines source list of kb/acquire.py), --out DIR (the output folder of
kb/extract.py: manifest.json, docling/) and --db FILE. The command reads the metadata of each source (title,
publisher, edition, URL) from the entry of the source list; a field that the entry leaves empty comes from the
manifest of kb/extract.py. It reads no register file and no path outside the source list, its files, --out and the
file kb.json in the folder of --db.
Each entry of the source list becomes a source document and an edition, also an entry without a DoclingDocument.

Steps (all run by default, in this order):
  spans       Cut each DoclingDocument file of OUT/docling into spans with kb/passages.py (format docling).
              Write, for each file, a span map (OUT/spans/NAME.spans.json: locator, anchor, key, offsets, normalized
              line range, page, SHA-256 per span) and a passage map (OUT/spans/maps/ID.json: span key -> passage ID;
              ID: the id of the entry of the source list). The locator of a span is the value of the meta key
              `source__locator` of its section header when the header holds it (a DoclingDocument file of a
              database source of an earlier version of kb/extract.py holds the key, for example
              `part {"part_id":7}`; kb/extract.py now writes a row file for a database source), else the
              document item reference of the header plus the page (for example `#/texts/12 p.3`); the anchor is the reference. Write the map index OUT/spans/maps/_index.json: ID -> root, file, format, heading, text, text_sha256 and
              span_count. root is MAP_ROOT (`out`), the name of the --out folder; file is the DoclingDocument file
              relative to that folder (docling/NAME). kb/ontology.py gate reads this index with the parameters
              --maps-index OUT/spans/maps/_index.json and --map-root out=OUT. The files hold offsets and digests, no
              text.
  seed        Write the kb_domain row of --domain (label from --domain-label, no parent) and kb_namespace rows
              from the prefixes that the .ttl, .owl and .rdf files of the source list declare. A row of table
              kb_domain whose chain of parent_domain_id ends at the row of --domain is a sub-domain of the
              knowledge base: it does not stop the step. The step stops when table kb_domain holds another row with
              another domain_id; --add-domain lets it add the row. The code that reads the chain ends on a cycle
              (sub_domains). Without --domain, the step takes the keys domain and domain_label of the file
              kb.json in the folder of --db (the KB folder).
  load        Insert source_document, document_edition, document_section and src_source_passage rows from
              the source list and the span maps. One document (`doc:ID`) and one edition (`ed:ID`) per entry. One
              section per DoclingDocument file. One passage per span, with the SHA-256 of the span and no summary.
              The passage ID comes from the ordinal of the span. The step stops when a stored passage of the same ID
              holds another span SHA-256: the span map then gives that ID to another text (for example after a
              new assembly of the DoclingDocument file of a PDF from the agent outputs, kb/extract.py assemble).

The database opens with ontology.open_db(DB, MODE). MODE `load` (default) needs an existing ontology database.
MODE `init` creates it. This command never creates, moves or deletes a database file itself.
The rows follow MODE (ontology.insert): `load` inserts new rows, keeps each existing row and reports the count of
kept rows per table under the key skipped; `update` writes the values of the source list over the existing rows.
The steps seed and load run in one transaction: an error in one of them leaves the rows of the database unchanged.

Command: uv run python -B kb/load_sources.py --source-list FILE --out DIR --db FILE [--mode MODE] [--domain ID]
         [--domain-label TEXT] [--add-domain] [--archive DIR] [STEP ...]
The output is one JSON object with the row counts per table.
"""
import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

import acquire  # noqa: E402
import ontology  # noqa: E402
import passages  # noqa: E402
import paths  # noqa: E402
from ontology import insert, insert_or_fill  # noqa: E402

KB_FILE = 'kb.json'
# Name of the root of the map index (step spans): the --out folder. kb/ontology.py gate takes --map-root out=OUT.
MAP_ROOT = 'out'
MAP_INDEX = 'spans/maps/_index.json'
UNKNOWN = 'unknown'
TABLES = ('source_document', 'document_edition', 'document_section', 'src_source_passage', 'kb_namespace', 'kb_domain')


def read_manifest(out):
    return json.loads((Path(out) / 'manifest.json').read_text())


def source_texts(out):
    """The DoclingDocument files of the manifest: dicts with source (the entry id), file (the file name of the
    source), text (the file name of the DoclingDocument file), path, text_sha256, key. key is ''."""
    texts = []
    for entry in read_manifest(out)['files']:
        if entry.get('docling'):
            texts.append(dict(source=entry['id'], file=entry['file'], text=Path(entry['docling']).name,
                              path=Path(out) / entry['docling'], text_sha256=entry['docling_sha256'], key=''))
    return texts


def passage_id(source, key, ordinal):
    return f"psg:{source}:{key + ':' if key else ''}{ordinal + 1:04d}"


def cut_text(path):
    """Spans of one DoclingDocument file with the normalized line range and the page of each span.
    Returns (file SHA-256, format, heading, spans, normalized text)."""
    path = Path(path)
    text, cut = passages.spans(path, 'docling')
    out = []
    for item in cut:
        first = text.count('\n', 0, item['start'])
        last = text.count('\n', 0, item['end']) - 1
        out.append(dict(ordinal=item['ordinal'], level=item['level'], locator=item['locator'],
                        anchor=item['anchor'], key=item['key'], start=item['start'], end=item['end'],
                        norm_first_line=first + 1, norm_last_line=last + 1, page=item.get('page'),
                        span_sha256=item['span_sha256']))
    return acquire.sha256_file(path), 'docling', None, out, text


def write_spans(out):
    """Step spans. Returns the map index (source ID -> summary), which the step writes to OUT/spans/maps/_index.json
    (MAP_INDEX) in the format of kb/ontology.py gate."""
    out = Path(out)
    spans_dir, maps_dir = out / 'spans', out / 'spans' / 'maps'
    maps_dir.mkdir(parents=True, exist_ok=True)
    index = {}
    for entry in source_texts(out):
        digest, fmt, heading, cut, _ = cut_text(entry['path'])
        if digest != entry['text_sha256']:
            raise ValueError(f"{entry['path']}: SHA-256 {digest} differs from manifest.json {entry['text_sha256']}")
        for item in cut:
            item['passage_id'] = passage_id(entry['source'], entry['key'], item['ordinal'])
        record = dict(source=entry['source'], file=entry['file'], text=entry['text'], format=fmt, heading=heading,
                      text_sha256=digest, span_count=len(cut), spans=cut)
        (spans_dir / f"{entry['text']}.spans.json").write_text(paths.dumps(record, indent=1, ensure_ascii=False) + '\n')
        mapping = {item['key']: item['passage_id'] for item in cut}
        (maps_dir / f"{entry['source']}.json").write_text(paths.dumps(mapping, indent=1, ensure_ascii=False) + '\n')
        index[entry['source']] = dict(root=MAP_ROOT, file=f"docling/{entry['text']}", format=fmt, heading=heading,
                                      text=entry['text'], text_sha256=digest, span_count=len(cut))
    (out / MAP_INDEX).write_text(paths.dumps(index, indent=1, sort_keys=True) + '\n')
    return index


TURTLE_PREFIX = re.compile(r'(?im)^\s*(?:@prefix|prefix)\s+([A-Za-z0-9_.-]*):\s*<([^>]*)>')
XML_ENTITY = re.compile(r'<!ENTITY\s+([A-Za-z0-9_.-]+)\s+["\']([^"\']*)["\']')
XML_PREFIX = re.compile(r'xmlns:([A-Za-z0-9_.-]+)\s*=\s*["\']([^"\']+)["\']')
SKIPPED_PREFIXES = {'', 'xml', 'xmlns'}


def declared_prefixes(paths):
    """Prefix declarations of the .ttl, .owl and .rdf files in paths: list of (file name, prefix, iri), in the order
    of the file names."""
    out = []
    for path in sorted((Path(p) for p in paths), key=lambda p: p.name):
        suffix = path.suffix.lower()
        if suffix not in ('.ttl', '.owl', '.rdf') or not path.is_file():
            continue
        text = path.read_text(encoding='utf-8', errors='replace')
        pattern = TURTLE_PREFIX if suffix == '.ttl' else XML_PREFIX
        entities = dict(XML_ENTITY.findall(text)) if suffix != '.ttl' else {}
        for prefix, iri in pattern.findall(text):
            iri = re.sub(r'&([A-Za-z0-9_.-]+);', lambda m: entities.get(m.group(1), m.group(0)), iri).strip()
            if prefix not in SKIPPED_PREFIXES and iri and '&' not in iri:
                out.append((path.name, prefix, iri))
    return out


def kb_domain(db_path, domain=None, label=None):
    """The domain and its label for step seed: (domain, label). The file KB_FILE in the folder of db_path holds the
    keys domain and domain_label of the knowledge base. domain replaces the key domain. label replaces the key
    domain_label. Without label, the label is the key domain_label when domain equals the key domain, else domain.
    ValueError when domain is None and the file holds no key domain."""
    path = Path(db_path).parent / KB_FILE
    values = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
    if domain is None:
        domain = values.get('domain')
        if domain is None:
            raise ValueError(f'step seed needs --domain or the key domain of {path}')
    if label is None and domain == values.get('domain'):
        label = values.get('domain_label')
    return domain, label or domain


def sub_domains(db, domain):
    """The domain_id of each kb_domain row whose chain of parent_domain_id ends at the row of domain: the sub-domains
    of domain. The walk of a chain ends at a row without a parent, at domain or at a row that the chain holds already
    (a cycle)."""
    parents = dict(db.execute('SELECT domain_id,parent_domain_id FROM kb_domain'))
    found = set()
    for start in parents:
        seen, current = set(), start
        while current is not None and current != domain and current not in seen:
            seen.add(current)
            current = parents.get(current)
        if current == domain and start != domain:
            found.add(start)
    return found


def seed(db, paths, domain, label=None, add_domain=False):
    """Step seed. Returns the report: domain, namespaces added, prefixes skipped with the reason. The caller holds
    the transaction. A kb_domain row whose chain of parent_domain_id ends at the row of domain is a sub-domain
    (sub_domains) and does not stop the step. ValueError when kb_domain holds another row with another domain_id,
    unless add_domain."""
    if label is None:
        label = domain
    subs = sub_domains(db, domain)
    others = [d for d, in db.execute('SELECT domain_id FROM kb_domain WHERE domain_id<>? ORDER BY 1', (domain,))
              if d not in subs]
    if others and not add_domain:
        raise ValueError(f"kb_domain holds the domain {', '.join(others)}; --add-domain adds the domain {domain}")
    stored = dict(db.execute('SELECT prefix,iri FROM kb_namespace'))
    by_iri = {iri: prefix for prefix, iri in stored.items()}
    skipped, added = [], []
    for file, prefix, iri in declared_prefixes(paths):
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


def load(db, out, entries):
    """Step load. Returns the count of passages inserted. The caller holds the transaction."""
    out = Path(out)
    files = {e['id']: e for e in read_manifest(out)['files']}
    texts = {t['source']: t for t in source_texts(out)}
    before = db.execute('SELECT count(*) FROM src_source_passage').fetchone()[0]
    for item in entries:
        name = item['id']
        meta = dict((files.get(name) or {}).get('metadata') or {})
        meta.update({k: v for k, v in item.items() if v})
        document, edition = 'doc:' + name, 'ed:' + name
        insert(db, 'source_document', (document, meta.get('publisher') or UNKNOWN,
                                       meta.get('title') or name))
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
        for span in record['spans']:
            stored = db.execute('SELECT span_sha256 FROM src_source_passage WHERE passage_id=?',
                                (span['passage_id'],)).fetchone()
            if stored and stored[0] and stored[0] != span['span_sha256']:
                raise ValueError(f"passage {span['passage_id']}: the database holds span SHA-256 {stored[0]}, the span "
                                 f"map gives {span['span_sha256']}; the span map gives this passage ID to another text")
            insert_or_fill(db, 'src_source_passage', (span['passage_id'], section, None, span['ordinal'],
                                                      span['locator'], None, span['span_sha256']))
    return db.execute('SELECT count(*) FROM src_source_passage').fetchone()[0] - before


def counts(db):
    return {t: db.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in TABLES}


def run(out, source_list, db_path, steps, mode='load', domain=None, domain_label=None, archive=None,
        add_domain=False):
    """Run the steps. seed and load run in one transaction of the connection of ontology.open_db(db_path, mode).
    Step seed takes the domain and its label from kb_domain(db_path, domain, domain_label)."""
    result = {}
    if 'seed' in steps:
        domain, domain_label = kb_domain(db_path, domain, domain_label)
    entries = acquire.read_source_list(source_list)
    if 'spans' in steps:
        index = write_spans(out)
        result['spans'] = dict(texts=len(index), spans=sum(v['span_count'] for v in index.values()))
    if 'seed' in steps or 'load' in steps:
        db = ontology.open_db(db_path, mode, archive)
        try:
            with db:
                db.execute('BEGIN IMMEDIATE')
                if 'seed' in steps:
                    result['seed'] = seed(db, [acquire.entry_path(source_list, e) for e in entries], domain,
                                          domain_label, add_domain)
                if 'load' in steps:
                    result['passages_inserted'] = load(db, out, entries)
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
    parser.add_argument('--source-list', type=Path, required=True, metavar='FILE')
    parser.add_argument('--db', type=Path, required=True)
    parser.add_argument('--mode', choices=['init', 'load', 'update', 'overwrite'], default='load')
    parser.add_argument('--domain', help='kb_domain row of step seed; default: the key domain of kb.json in the '
                                         'folder of --db')
    parser.add_argument('--domain-label')
    parser.add_argument('--add-domain', action='store_true',
                        help='add the row of --domain to a database that holds another domain')
    parser.add_argument('--archive', type=Path, help='archive folder; MODE overwrite requires it')
    parser.add_argument('steps', nargs='*', choices=['spans', 'seed', 'load'])
    a = parser.parse_args()
    steps = a.steps or ['spans', 'seed', 'load']
    print(paths.dumps(run(a.out, a.source_list, a.db, steps, a.mode, a.domain, a.domain_label, a.archive, a.add_domain),
                     indent=1, ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, sqlite3.Error) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        sys.exit(2)
