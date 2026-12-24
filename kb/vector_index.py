"""Build and search the vectors of one knowledge base. The vectors live in a cache file beside the word index.

The cache file holds no text and no record: it holds record keys, text digests and vectors. The table embedding has a
column size, so one text can have vectors of several sizes and of several models. A search reads the small size of all
records from memory, then compares the best candidates again with the larger size when the caller names one.
"""
from __future__ import annotations

import argparse
from array import array
from base64 import b64encode
from collections import OrderedDict
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import threading
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [entry for entry in (str(ROOT), str(ROOT / 'kb')) if entry not in sys.path]

import embedding
import search_index
from annotation_schema import public_annotations
from harness import local_models

VERSION = '1'
KINDS = ('discovery', 'fact', 'media', 'passage', 'resource', 'statement')
BATCH = 512
# The count of records that one read takes from the knowledge base.
READ = 50_000
RECORD_IDS = (('statement', 'source_statement', 'statement_id'), ('passage', 'src_source_passage', 'passage_id'),
              ('fact', 'kb_fact', 'fact_id'), ('resource', 'resource_revision', 'resource_id'),
              ('media', 'media_reference', 'media_reference_id'))
# all: each fact with its subject and predicate. text: the text of the facts with a language, and no other fact.
FACTS = ('all', 'text')
QUERIES = 256
# The part number of the vector of a picture. The text parts of a record count from 0.
PICTURE_PART = 1_000_000
SCHEMA = """
CREATE TABLE IF NOT EXISTS vector_state(key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS record_part(
  kind TEXT NOT NULL, id TEXT NOT NULL, revision INTEGER NOT NULL, part INTEGER NOT NULL, digest BLOB NOT NULL,
  PRIMARY KEY(kind, id, revision, part)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS embedding(
  model TEXT NOT NULL, size INTEGER NOT NULL CHECK(size > 0), digest BLOB NOT NULL,
  dtype TEXT NOT NULL CHECK(dtype = 'float16'), value BLOB NOT NULL CHECK(length(value) = 2 * size));
CREATE UNIQUE INDEX IF NOT EXISTS embedding_key ON embedding(model, size, digest);
"""


def index_path(source):
    """The cache file of the vectors of one knowledge base file."""
    return local_models.vector_index_path(source)


def fact_texts(source, part, facts):
    """Yield the text of each fact of a list of IDs. facts='text' gives the facts with a language, by their text alone."""
    noted = 'annotations' in {row[1] for row in source.execute('PRAGMA table_info(kb_fact)')}
    rows = source.execute(
        f"SELECT fact_id,subject,predicate,object,{'annotations' if noted else 'NULL'} FROM kb_fact WHERE fact_id IN "
        f"(SELECT value FROM json_each(?)){' AND language IS NOT NULL' if facts == 'text' else ''} ORDER BY fact_id",
        (json.dumps(part),)).fetchall()
    for ident, subject, predicate, text, raw in rows:
        if facts == 'text':
            if text.strip():
                yield 'fact', ident, 0, '', text
            continue
        notes = public_annotations(raw) or {}
        yield 'fact', ident, 0, '', ' '.join(str(value) for value in (
            subject, predicate, text, ' '.join(str(notes[key]) for key in sorted(notes))) if value)


def record_texts(source, kinds, facts='all'):
    """Yield kind, ID, revision and text of each record, in a fixed order."""
    if 'discovery' in kinds and source.execute(
            "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='discovery_record'").fetchone():
        last = ''
        while True:         # short reads, so that a writer of the file can commit between them
            rows = source.execute(
                "SELECT discovery_id, source_title, title, content FROM discovery_record WHERE discovery_id>? "
                "AND discovery_status<>'excluded' ORDER BY discovery_id LIMIT 500", (last,)).fetchall()
            for ident, source_title, title, content in rows:
                yield 'discovery', ident, 0, source_title or title, content
            if not rows:
                break
            last = rows[-1][0]
    tables = {row[0] for row in source.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    for kind, table, column in RECORD_IDS:
        if kind not in kinds or table not in tables:
            continue
        last = ''
        while True:         # the memory holds the texts of one part of the records only
            part = [row[0] for row in source.execute(
                f'SELECT DISTINCT {column} FROM {table} WHERE {column}>? ORDER BY {column} LIMIT ?', (last, READ))]
            if not part:
                break
            if kind == 'fact':
                yield from fact_texts(source, part, facts)
            else:
                for row in list(search_index._documents(source, {kind: part})):
                    yield row[0], row[1], row[2] or 0, row[6], row[7]
            last = part[-1]


def text_parts(title, body):
    """The texts that get one vector each: the title and one part of the body."""
    title = ' '.join((title or '').split())[:200]
    parts = embedding.split_text(body or '')
    return [f'{title}\n{part}' if title else part for part in parts] or ([title] if title else [])


def picture_files(source, folder):
    """Yield the media ID and the image file of each media record with an image below folder, in the order of the ID."""
    if not source.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='media_reference'").fetchone():
        return
    folder = Path(folder).resolve(strict=True)
    for ident, name in source.execute(
            "SELECT media_reference_id, json_extract(metadata_json,'$.image_file') FROM media_reference "
            "WHERE json_valid(metadata_json) ORDER BY media_reference_id").fetchall():
        path = (folder / name).resolve() if name else None
        if path is not None and path.is_relative_to(folder) and path.is_file():
            yield ident, path


def open_index(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=30)
    db.executescript(SCHEMA)
    version = db.execute("SELECT value FROM vector_state WHERE key='version'").fetchone()
    if version is None:
        with db:
            db.execute("INSERT INTO vector_state VALUES('version',?)", (VERSION,))
    elif version[0] != VERSION:
        db.close()
        raise ValueError(f'{path} has the version {version[0]}, this program reads version {VERSION}')
    return db


def build(source_path, model, sizes, *, kinds=KINDS, target=None, device=None, seconds=None, report=None, encoder=None,
          images=None, facts=None):
    """Add the absent vectors of a knowledge base. A stopped build continues at the next call.

    Only a text without a vector goes through the model. Each batch is one transaction. The records of the search change
    in one transaction at the end of a complete pass. images names the folder of the picture files: a model for text and
    images then gives each media record one more vector, from its picture. A damaged picture gets no vector and a report.
    facts is one of FACTS; None takes the choice of the last build of this file, at first 'all'.
    """
    source_path = Path(source_path).resolve(strict=True)
    spec = embedding.registry()['models'][model]
    sizes = sorted(set(sizes))
    if not sizes or not set(sizes) <= set(spec['sizes']):
        raise ValueError(f'{model} has the sizes ' + ', '.join(map(str, spec['sizes'])))
    started = time.monotonic()
    key = f"{model}@{spec['commit']}"
    encoded = reused = 0
    failed = []
    with closing(open_index(target or index_path(source_path))) as db, \
            closing(sqlite3.connect(source_path.as_uri() + '?mode=ro', uri=True, timeout=30)) as source:
        source.execute('PRAGMA query_only=ON')
        token = search_index._source_token(source)
        row = db.execute("SELECT value FROM vector_state WHERE key='facts'").fetchone()
        facts = facts or (row[0] if row else 'all')
        if facts not in FACTS:
            raise ValueError('facts is one of ' + ', '.join(FACTS))
        db.execute('CREATE TEMP TABLE found AS SELECT * FROM record_part LIMIT 0')
        known = None
        for size in sizes:
            have = {row[0] for row in db.execute('SELECT digest FROM embedding WHERE model=? AND size=?', (key, size))}
            known = have if known is None else known & have
        waiting, keys = OrderedDict(), []

        def write():
            nonlocal encoder, encoded
            if waiting:
                if encoder is None:
                    encoder = embedding.load(model, device)
                full = encoder.texts(list(waiting.values()))
                with db:
                    for size in sizes:
                        rows = embedding.cut(full, size).astype('<f2')
                        db.executemany("INSERT OR IGNORE INTO embedding VALUES(?,?,?,'float16',?)",
                                       ((key, size, digest, row.tobytes()) for digest, row in zip(waiting, rows)))
                known.update(waiting)
                encoded += len(waiting)
                waiting.clear()
                if report:
                    report(dict(encoded=encoded, reused=reused, seconds=round(time.monotonic() - started)))
            db.executemany('INSERT INTO found VALUES(?,?,?,?,?)', keys)
            keys.clear()

        complete = True
        for kind, ident, revision, title, body in record_texts(source, kinds, facts):
            for part, text in enumerate(text_parts(title, body)):
                digest = hashlib.sha256(text.encode()).digest()[:16]
                keys.append((kind, ident, revision, part, digest))
                if digest in known or digest in waiting:
                    reused += 1
                else:
                    waiting[digest] = text
                if len(waiting) >= BATCH or len(keys) >= 20000:
                    write()
            if seconds is not None and time.monotonic() - started > seconds:
                complete = False
                break
        write()
        if complete and images is not None:
            if spec['type'] != 'image_text':
                raise ValueError(f'{model} reads no images')
            for ident, path in picture_files(source, images):
                digest = hashlib.sha256(b'image\0' + path.read_bytes()).digest()[:16]
                if digest in known:
                    reused += 1
                else:
                    if encoder is None:
                        encoder = embedding.load(model, device)
                    try:
                        full = encoder.pictures([path])
                    except (OSError, ValueError) as error:
                        failed.append(dict(id=ident, reason=str(error)))
                        continue
                    with db:
                        for size in sizes:
                            db.execute("INSERT OR IGNORE INTO embedding VALUES(?,?,?,'float16',?)",
                                       (key, size, digest, embedding.cut(full, size).astype('<f2')[0].tobytes()))
                    known.add(digest)
                    encoded += 1
                db.execute("INSERT INTO found VALUES('media',?,0,?,?)", (ident, PICTURE_PART, digest))
                if seconds is not None and time.monotonic() - started > seconds:
                    complete = False
                    break
        db.commit()
        if complete:
            with db:
                marks = ','.join('?' * len(kinds))
                db.execute(f'DELETE FROM record_part WHERE kind IN ({marks})', tuple(kinds))
                db.execute('INSERT INTO record_part SELECT * FROM found')
                db.execute('INSERT OR REPLACE INTO vector_state VALUES(?,?)', ('source', token))
                if 'fact' in kinds:
                    db.execute('INSERT OR REPLACE INTO vector_state VALUES(?,?)', ('facts', facts))
                for size in sizes:
                    db.execute('INSERT OR REPLACE INTO vector_state VALUES(?,?)', (f'ready:{key}:{size}', token))
                db.execute('DELETE FROM embedding WHERE digest NOT IN (SELECT digest FROM record_part)')
        parts = db.execute('SELECT count(*) FROM record_part').fetchone()[0]
    return dict(status='ready' if complete else 'partial', model=model, sizes=sizes, encoded=encoded, reused=reused,
                parts=parts, failed=failed, seconds=round(time.monotonic() - started, 1), index=str(target or index_path(source_path)))


class Matrix:
    """The vectors of one model and one size in the order kind, ID, revision, part."""

    def __init__(self, path, key, size):
        import numpy as np

        with closing(sqlite3.connect(Path(path).as_uri() + '?mode=ro', uri=True, timeout=5)) as db:
            ready = db.execute('SELECT value FROM vector_state WHERE key=?', (f'ready:{key}:{size}',)).fetchone()
            if ready is None:
                raise ValueError(f'the vector index holds no complete set of size {size} for {key}')
            self.token = ready[0]
            count = db.execute('SELECT count(*) FROM record_part').fetchone()[0]
            self.values = np.zeros((count, size), dtype=np.float32)
            self.records, self.digests = [], []
            owner = array('l')
            last = None
            rows = db.execute(
                'SELECT p.kind,p.id,p.revision,p.digest,e.value FROM record_part p LEFT JOIN embedding e '
                'ON e.model=? AND e.size=? AND e.digest=p.digest ORDER BY p.kind,p.id,p.revision,p.part', (key, size))
            for number, (kind, ident, revision, digest, value) in enumerate(rows):
                if value is not None:
                    self.values[number] = np.frombuffer(value, dtype='<f2')
                if (kind, ident, revision) != last:
                    last = kind, ident, revision
                    self.records.append(last)
                owner.append(len(self.records) - 1)
                self.digests.append(digest)
        self.owner = np.array(owner, dtype=np.int64)
        kinds = np.array([record[0] for record in self.records])
        self.kinds = {kind: kinds[self.owner] == kind for kind in sorted(set(kinds.tolist()))}


class Searcher:
    """Matrices and encoders of the resident process. Each one loads once for each state of its file."""

    def __init__(self):
        self.lock = threading.Lock()
        self.queries = OrderedDict()

    def query(self, encoder, model, text):
        with self.lock:         # one encoder answers one text at a time
            if (model, text) in self.queries:
                self.queries.move_to_end((model, text))
                return self.queries[model, text]
            value = encoder.texts([text], 'query')
            self.queries[model, text] = value
            while len(self.queries) > QUERIES:
                self.queries.popitem(last=False)
            return value

    def search(self, parts, index, model, size, text, kinds=None, limit=None, full_size=None,
               numbers=False):
        """Return records with their similarity, the highest first, or None during a load. Equal values sort by key.

        Each size compares every record of the kinds. limit gives the count that the caller asks for; None gives all.
        numbers=True gives the place of each record in the order kind, ID, revision of the file, as packed integers,
        with the similarities as packed floats. known is then the count of the records of the file."""
        import numpy as np

        spec = embedding.registry()['models'].get(model)
        if spec is None:
            raise ValueError(f'unknown vector model {model}')
        key = f"{model}@{spec['commit']}"
        info = os.stat(index)
        name = f'{index}|{key}|{size}'
        stamp = f'{info.st_ino}.{info.st_size}.{info.st_mtime_ns}'
        with parts.lock:        # an older state of the same file leaves the memory
            for table in (parts.values, parts.threads, parts.errors, parts.seconds):
                for old in [old for old in table if old.startswith(f'{index}|') and not old.endswith('|' + stamp)]:
                    if table is not parts.threads or not table[old].is_alive():
                        del table[old]
        encoder = parts.get('encoder|' + key, lambda: embedding.load(model, 'cpu'))
        matrix = parts.get(f'{name}|{stamp}', lambda: Matrix(index, key, size))
        if encoder is None or matrix is None:
            return None
        whole = self.query(encoder, model, text)
        scores = matrix.values @ embedding.cut(whole, size)[0]
        if kinds is not None:
            allowed = np.zeros(len(scores), dtype=bool)
            for kind in kinds:
                if kind in matrix.kinds:
                    allowed |= matrix.kinds[kind]
            scores = np.where(allowed, scores, -2)
        # Six decimals: the order must not depend on the last bits of a sum.
        scores = np.round(scores, 6)
        source, final = matrix, scores
        if full_size and full_size != size:
            larger = parts.get(f'{index}|{key}|{full_size}|{stamp}', lambda: Matrix(index, key, full_size))
            if larger is None:
                full_size = None        # the larger size loads: the first size answers until then
            else:
                final = np.where(scores > -2, np.round(larger.values @ embedding.cut(whole, full_size)[0], 6), -2)
        rows = np.flatnonzero(final > -2)
        if numbers:
            rows = rows[np.lexsort((rows, -final[rows]))]
            first = np.sort(np.unique(matrix.owner[rows], return_index=True)[1])[:limit]
            return dict(numbers=b64encode(matrix.owner[rows[first]].astype(np.int32).tobytes()).decode(),
                        similarities=b64encode(final[rows[first]].astype(np.float32).tobytes()).decode(),
                        known=len(matrix.records), size=size, full_size=full_size, source=matrix.token)
        if limit is not None and len(rows) > limit * 8:
            # A record can have several parts. Take more rows until the page is full or no row is left.
            take = limit * 8
            while take < len(rows):
                border = np.partition(final[rows], len(rows) - take)[len(rows) - take]
                part = rows[final[rows] >= border]
                if len(np.unique(source.owner[part])) >= limit:
                    rows = part
                    break
                take *= 4
        rows = rows[np.lexsort((rows, -final[rows]))]
        final = final[rows]
        result, seen = [], set()
        for row, score in zip(rows.tolist(), final.tolist()):
            owner = int(matrix.owner[row])
            if owner not in seen:
                seen.add(owner)
                kind, ident, revision = matrix.records[owner]
                result.append([kind, ident, revision or None, score])
                if len(result) == limit:
                    break
        return dict(records=result, size=size, full_size=full_size, source=matrix.token)


def get_model(name, opener=urllib.request.urlopen, report=None):
    """Download the files of one model at its fixed commit, and compare each file with its SHA-256 before use."""
    spec = embedding.registry()['models'][name]
    folder = embedding.model_folder(name)
    for row in spec['files']:
        target = folder / row['path']
        if target.is_file() and target.stat().st_size == row['bytes'] and embedding.file_sha256(target) == row['sha256']:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + '.part')
        digest = hashlib.sha256()
        url = f"https://huggingface.co/{spec['repository']}/resolve/{spec['commit']}/{row['path']}"
        with opener(urllib.request.Request(url, headers={'User-Agent': 'python'}), timeout=60) as answer, open(part, 'wb') as out:
            while block := answer.read(1 << 20):
                digest.update(block)
                out.write(block)
        if digest.hexdigest() != row['sha256']:
            part.unlink()
            raise ValueError(f"{row['path']} of {name} has another SHA-256 than kb/vector-models.json states")
        os.replace(part, target)
        if report:
            report(dict(file=row['path'], bytes=row['bytes']))
    return str(folder)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('models', help='list the models of the registry')
    command = commands.add_parser('get-model', help='download one model at its fixed commit')
    command.add_argument('name', nargs='?')
    command = commands.add_parser('build', help='add the absent vectors of a knowledge base')
    command.add_argument('--db', required=True, type=Path)
    command.add_argument('--model')
    command.add_argument('--size', type=int, action='append', help='repeat the option for several sizes')
    command.add_argument('--kind', choices=KINDS, action='append')
    command.add_argument('--facts', choices=FACTS, help='all facts, or only the text of the facts with a language; '
                         'without the option: the choice of the last build')
    command.add_argument('--device', choices=('cpu', 'mps', 'cuda'))
    command.add_argument('--images', type=Path, help='folder of the picture files, for a model of text and images')
    command.add_argument('--seconds', type=float, help='stop after this time; the next call continues')
    args = parser.parse_args(argv)
    models = embedding.registry()
    chosen = local_models.settings()

    def report(value):
        print(json.dumps(value), file=sys.stderr, flush=True)

    if args.command == 'models':
        result = {name: dict({key: spec[key] for key in ('repository', 'license', 'languages', 'sizes')},
                             downloaded=not embedding.missing_files(name)) for name, spec in models['models'].items()}
    elif args.command == 'get-model':
        result = get_model(args.name or chosen['model'] or models['default'], report=report)
    else:
        name = args.model or chosen['model'] or models['default']
        spec = models['models'][name]
        sizes = args.size or [size for size in (chosen['size'] or spec['size'], chosen['full_size'] or spec['full_size'])
                              if size]
        result = build(args.db, name, sizes, kinds=tuple(args.kind or KINDS), device=args.device, seconds=args.seconds,
                       report=report, images=args.images, facts=args.facts)
    print(json.dumps(result, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
