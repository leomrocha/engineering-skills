"""Build and search the vectors of one knowledge base. The vectors live in a cache file beside the word index.

The cache file holds no text and no record: it holds record keys, text digests and vectors. The table embedding has a
column size, so one text can have vectors of several sizes and of several models. A search reads the small size of all
records from memory, and the larger size of all records when the caller names one.

The settings of the user share one cache file. A model that the project of the knowledge base names has its own file.
The table vector_state holds these rows, with KEY as the name of the vectors of one model:
- ready:KEY:SIZE: each text of record_part has a vector of this size; the value is the state of the source
- incomplete:KEY:SIZE: the record kinds with a text without a vector
- pass:KEY:KIND: a build of this kind wrote a vector and did not end
- definition:KEY and definition_text:KEY: the digest and the text of the definition
- source, source_path, facts, version: the state and the path of the source, the choice of facts, the format
"""
from __future__ import annotations

import argparse
from array import array
from base64 import b64encode
from collections import OrderedDict
from contextlib import closing
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import threading
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [entry for entry in (str(ROOT), str(ROOT / 'kb')) if entry not in sys.path]

from checks import record_stop
from collection_store import lock_wait, name_unread
import embedding
import search_index
from annotation_schema import public_annotations
from harness import local_models, vector_models

VERSION = '1'
KINDS = ('discovery', 'fact', 'media', 'passage', 'resource', 'statement')
BATCH = 512
# The count of records that one read takes from the knowledge base.
READ = 50_000
RECORD_IDS = (('statement', 'source_statement', 'statement_id'), ('passage', 'src_source_passage', 'passage_id'),
              ('fact', 'kb_fact', 'fact_id'), ('resource', 'resource_revision', 'resource_id'),
              ('media', 'media_reference', 'media_reference_id'))
# all: each fact with its subject and predicate. text: the text of the facts with a language, and no other fact.
FACTS = ('all', 'text', 'names')
LABELS = ('rdfs:label', 'skos:prefLabel')
NAME_TABLES = {'kb_meaning', 'kb_meaning_form', 'kb_lexical_form'}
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


def index_path(source, key=None):
    """The cache file of the vectors of one knowledge base file."""
    return local_models.vector_index_path(source, key)


def further_names(source, subjects):
    """Map label facts to the names of their entity that no label fact holds: the forms of the current meanings.

    A name stands with the first label fact of its language, else with the first label fact of the entity. An entity
    without a label fact with a language gives no name."""
    if not NAME_TABLES <= {row[0] for row in source.execute("SELECT name FROM sqlite_schema WHERE type='table'")}:
        return {}
    chosen = json.dumps(sorted(subjects))
    plain = lambda text: ' '.join(text.split())
    labels, held, result = {}, {}, {}
    for subject, language, ident, text in source.execute(
            f"SELECT subject,lower(language),fact_id,object FROM kb_fact WHERE subject IN (SELECT value FROM json_each(?)) "
            f"AND predicate IN ({','.join('?' * len(LABELS))}) AND language IS NOT NULL ORDER BY fact_id", (chosen, *LABELS)):
        labels.setdefault(subject, {}).setdefault(language, ident)
        held.setdefault(subject, set()).add(plain(text))
    # CROSS JOIN keeps this order of the tables: the keys of each one start with the column of the join.
    for subject, text, language in source.execute(
            'SELECT m.entity_id,f.written_form,lower(f.language) FROM kb_meaning m CROSS JOIN kb_meaning_form USING(meaning_id) '
            'CROSS JOIN kb_lexical_form f USING(form_id) WHERE m.valid_until IS NULL AND '
            'm.entity_id IN (SELECT value FROM json_each(?)) ORDER BY m.entity_id,f.language,f.written_form', (chosen,)):
        own, text = labels.get(subject), plain(text)
        if own and text and text not in held[subject]:
            held[subject].add(text)
            result.setdefault(own.get(language) or min(own.values()), []).append(text)
    return result


def fact_texts(source, part, facts):
    """Yield the text of each fact of a list of IDs. facts='text' gives the facts with a language, by their text alone.
    facts='names' also gives a label fact the further names of its entity: the body is then a tuple of texts."""
    noted = 'annotations' in {row[1] for row in source.execute('PRAGMA table_info(kb_fact)')}
    rows = source.execute(
        f"SELECT fact_id,subject,predicate,object,{'annotations' if noted else 'NULL'} FROM kb_fact WHERE fact_id IN "
        f"(SELECT value FROM json_each(?)){' AND language IS NOT NULL' if facts != 'all' else ''} ORDER BY fact_id",
        (json.dumps(part),)).fetchall()
    names = further_names(source, {row[1] for row in rows if row[2] in LABELS}) if facts == 'names' else {}
    for ident, subject, predicate, text, raw in rows:
        if facts != 'all':
            if text.strip() or ident in names:
                yield 'fact', ident, 0, '', (text, *names[ident]) if ident in names else text
            continue
        notes = public_annotations(raw) or {}
        yield 'fact', ident, 0, '', ' '.join(str(value) for value in (
            subject, predicate, text, ' '.join(str(notes[key]) for key in sorted(notes))) if value)


def record_texts(source, kinds, facts='all'):
    """Yield kind, ID, revision, title and text of each record, in a fixed order. A tuple holds several texts."""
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


def text_parts(title, body, limit=embedding.PART_CHARACTERS):
    """The texts that get one vector each: the title and one part of the body of at most limit characters."""
    title = ' '.join((title or '').split())[:limit // 6]
    parts = embedding.split_text(body or '', limit)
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


READ_LOCK_SECONDS = 60      # a search reads a vector file, so it waits less than a build for the lock of another program


def open_index(path, lock_seconds=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=lock_wait(lock_seconds))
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

    model is a name of the registry, the path of a definition file or a record of vector_models.resolve. The status is
    `ready`, `partial` after a stop, or `incomplete` when a kind that this pass did not read has texts without a vector.
    Only a text without a vector goes through the model. Each batch is one transaction. The records of the search change
    in one transaction at the end of a complete pass. images names the folder of the picture files: a model for text and
    images then gives each media record one more vector, from its picture. A damaged picture gets no vector and a report.
    facts is one of FACTS; None takes the choice of the last build of this file, at first 'all'.
    """
    source_path = Path(source_path).resolve(strict=True)
    record = vector_models.resolve(model)
    spec, key = record['definition'], record['key']
    sizes = sorted(set(sizes))
    if not sizes or not set(sizes) <= set(spec['sizes']):
        raise ValueError(f"{record['name']} has the sizes " + ', '.join(map(str, spec['sizes'])))
    started = time.monotonic()
    if images is not None and spec['type'] != 'image_text':
        raise ValueError(f"{record['name']} reads no images")
    limit = spec.get('part_characters', embedding.PART_CHARACTERS)
    target = Path(target or index_path(source_path, key))
    encoded = reused = 0
    failed = []
    with closing(open_index(target)) as db, \
            closing(sqlite3.connect(source_path.as_uri() + '?mode=ro', uri=True, timeout=lock_wait())) as source:
        source.execute('PRAGMA query_only=ON')
        token = search_index._source_token(source)
        row = db.execute("SELECT value FROM vector_state WHERE key='facts'").fetchone()
        facts = facts or (row[0] if row else 'all')
        if facts not in FACTS:
            raise ValueError('facts is one of ' + ', '.join(FACTS))
        definition = db.execute('SELECT value FROM vector_state WHERE key=?', (f'definition:{key}',)).fetchone()
        if definition and definition[0] != record['digest']:
            raise ValueError(f"the vectors of {key} belong to another definition of {record['name']}. "
                             'Give the changed entry of the registry a new name')
        with db:
            db.executemany('INSERT OR REPLACE INTO vector_state VALUES(?,?)', [
                (f'definition:{key}', record['digest']), ('source_path', str(source_path)),
                (f'definition_text:{key}', json.dumps(dict(spec, name=record['name']), ensure_ascii=False))])
        db.execute('CREATE TEMP TABLE found AS SELECT * FROM record_part LIMIT 0')
        known = None
        for size in sizes:
            have = {row[0] for row in db.execute('SELECT digest FROM embedding WHERE model=? AND size=?', (key, size))}
            known = have if known is None else known & have
        waiting, keys = OrderedDict(), []

        def store(digests, full):
            """Write the vectors of one batch and the rows of the open pass in one transaction."""
            vectors = {size: embedding.cut(full, size).astype('<f2') for size in sizes}
            with db:
                db.executemany('INSERT OR REPLACE INTO vector_state VALUES(?,?)',
                               [(f'pass:{key}:{kind}', token) for kind in kinds])
                for size, rows in vectors.items():
                    db.executemany("INSERT OR IGNORE INTO embedding VALUES(?,?,?,'float16',?)",
                                   ((key, size, digest, row.tobytes()) for digest, row in zip(digests, rows)))
            known.update(digests)

        def write():
            nonlocal encoder, encoded
            if waiting:
                if encoder is None:
                    encoder = embedding.load(record, device)
                store(waiting, encoder.texts(list(waiting.values())))
                encoded += len(waiting)
                waiting.clear()
                if report:
                    report(dict(encoded=encoded, reused=reused, seconds=round(time.monotonic() - started)))
            db.executemany('INSERT INTO found VALUES(?,?,?,?,?)', keys)
            keys.clear()

        complete = True
        for kind, ident, revision, title, body in record_texts(source, kinds, facts):
            for part, text in enumerate(text for one in (body if isinstance(body, tuple) else (body,))
                                        for text in text_parts(title, one, limit)):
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
            for ident, path in picture_files(source, images):
                digest = hashlib.sha256(b'image\0' + path.read_bytes()).digest()[:16]
                if digest in known:
                    reused += 1
                else:
                    if encoder is None:
                        encoder = embedding.load(record, device)
                    try:
                        full = encoder.pictures([path])
                    except (OSError, ValueError) as error:
                        failed.append(dict(id=ident, reason=str(error)))
                        continue
                    store([digest], full)
                    encoded += 1
                db.execute("INSERT INTO found VALUES('media',?,0,?,?)", (ident, PICTURE_PART, digest))
                if seconds is not None and time.monotonic() - started > seconds:
                    complete = False
                    break
        db.commit()
        absent = set()
        if complete:
            with db:
                absent = finish(db, key, sizes, kinds, token)
                if 'fact' in kinds:
                    db.execute('INSERT OR REPLACE INTO vector_state VALUES(?,?)', ('facts', facts))
        parts = db.execute('SELECT count(*) FROM record_part').fetchone()[0]
    result = dict(status='incomplete' if absent else 'ready' if complete else 'partial', model=record['label'], sizes=sizes,
                  encoded=encoded, reused=reused, parts=parts, failed=failed, seconds=round(time.monotonic() - started, 1),
                  index=str(target))
    if absent:
        result['kinds_to_build'] = sorted(absent)
    return result


def finish(db, key, sizes, kinds, token):
    """Put the records of a complete pass (table found) in place. Return the kinds that have a text without a vector.

    The caller holds the transaction."""
    marks = ','.join('?' * len(kinds))
    db.execute(f'CREATE TEMP TABLE replaced AS SELECT DISTINCT digest FROM record_part WHERE kind IN ({marks})', tuple(kinds))
    db.execute(f'DELETE FROM record_part WHERE kind IN ({marks})', tuple(kinds))
    db.execute('INSERT INTO record_part SELECT * FROM found')
    db.execute('INSERT OR REPLACE INTO vector_state VALUES(?,?)', ('source', token))
    db.executemany('DELETE FROM vector_state WHERE key=?', [(f'pass:{key}:{kind}',) for kind in kinds])
    # An open pass of another kind or model has vectors whose texts stand in no row yet.
    open_pass = db.execute("SELECT 1 FROM vector_state WHERE key GLOB 'pass:*' LIMIT 1").fetchone()
    db.execute('DELETE FROM embedding WHERE digest NOT IN (SELECT digest FROM record_part)' + (
        ' AND digest IN (SELECT digest FROM replaced)' if open_pass else ''))
    result = set()
    marked = (row[0].split(':', 1)[1].rpartition(':') for row in db.execute(
        "SELECT key FROM vector_state WHERE key GLOB 'ready:*' OR key GLOB 'incomplete:*'").fetchall())
    for model, size in sorted({(key, size) for size in sizes} | {(model, int(size)) for model, _, size in marked} | set(
            db.execute('SELECT DISTINCT model,size FROM embedding').fetchall())):
        absent = [row[0] for row in db.execute(
            'SELECT DISTINCT kind FROM record_part p WHERE part<>? AND NOT EXISTS '
            '(SELECT 1 FROM embedding e WHERE e.model=? AND e.size=? AND e.digest=p.digest) ORDER BY kind',
            (PICTURE_PART, model, size))]
        ready, incomplete = f'ready:{model}:{size}', f'incomplete:{model}:{size}'
        db.executemany('DELETE FROM vector_state WHERE key=?', [(ready,), (incomplete,)])
        db.execute('INSERT INTO vector_state VALUES(?,?)', (incomplete, ', '.join(absent)) if absent else (ready, token))
        if model == key and size in sizes:
            result.update(absent)
    return result


def read_state(path, lock_seconds=READ_LOCK_SECONDS):
    """The rows of vector_state of a vector file. lock_seconds: see lock_wait of kb/collection_store.py."""
    with closing(sqlite3.connect(Path(path).as_uri() + '?mode=ro', uri=True, timeout=lock_wait(lock_seconds))) as db:
        return dict(db.execute('SELECT key,value FROM vector_state'))


def not_ready(state, record, sizes):
    """The reason why the vector file with these rows of vector_state gives no search with a model, or None."""
    key, name = record['key'], record['label']
    build_command = 'Build them: kb/vector_index.py build --db "$KB_PATH"'
    if state.get(f'definition:{key}', record['digest']) != record['digest']:
        return f'the vectors belong to another definition of {name}. Give the changed entry of the registry a new name'
    for size in sizes:
        if f'ready:{key}:{size}' not in state:
            kinds = state.get(f'incomplete:{key}:{size}')
            return f'the source has no complete vectors of size {size} for {name}' + (
                f': rows of the kind {kinds} have no vector of this model' if kinds else '') + '. ' + build_command
    return None


class Matrix:
    """The vectors of one model and one size in the order kind, ID, revision, part."""

    def __init__(self, path, key, size, lock_seconds=READ_LOCK_SECONDS):
        import numpy as np

        with closing(sqlite3.connect(Path(path).as_uri() + '?mode=ro', uri=True, timeout=lock_wait(lock_seconds))) as db:
            ready = db.execute('SELECT value FROM vector_state WHERE key=?', (f'ready:{key}:{size}',)).fetchone()
            if ready is None:
                raise ValueError(f'the vector index holds no complete set of size {size} for {key}')
            self.token = ready[0]
            count = db.execute('SELECT count(*) FROM record_part').fetchone()[0]
            self.values = np.zeros((count, size), dtype=np.float32)
            self.records = []
            first = array('l')
            last = None
            rows = db.execute(
                'SELECT p.kind,p.id,p.revision,e.value FROM record_part p LEFT JOIN embedding e '
                'ON e.model=? AND e.size=? AND e.digest=p.digest ORDER BY p.kind,p.id,p.revision,p.part', (key, size))
            for number, (kind, ident, revision, value) in enumerate(rows):
                if value is not None:
                    self.values[number] = np.frombuffer(value, dtype='<f2')
                if (kind, ident, revision) != last:
                    last = kind, ident, revision
                    self.records.append(last)
                    first.append(number)
        self.first = np.array(first, dtype=np.int64)        # the first row of each record
        kinds = np.array([record[0] for record in self.records])
        self.kinds = {kind: kinds == kind for kind in sorted(set(kinds.tolist()))}      # one value for each record


class Searcher:
    """Matrices and encoders of the resident process. Each one loads once for each state of its file.

    The digest of the definition names an encoder and its query vectors, so two definitions with one name stay apart."""

    def __init__(self):
        self.lock = threading.Lock()
        self.encoder_locks, self.states = {}, {}
        self.queries = OrderedDict()

    def encoder_lock(self, digest):
        """One encoder answers one text at a time, and two encoders work at the same time."""
        with self.lock:
            return self.encoder_locks.setdefault(digest, threading.Lock())

    def encoder(self, parts, record):
        try:
            # Two definitions can have equal vectors and other folders. The files of one folder can be absent.
            return parts.get(f"encoder|{record['digest']}|{record['folder']}", lambda: embedding.load(record, 'cpu'))
        except ValueError as error:
            raise ValueError(f"the model {record['name']} did not load: {error}") from error

    def query(self, encoder, digest, text):
        place = digest, text
        with self.encoder_lock(digest):
            with self.lock:
                if place in self.queries:
                    self.queries.move_to_end(place)
                    return self.queries[place]
            value = encoder.texts([text], 'query')
            with self.lock:
                self.queries[place] = value
                while len(self.queries) > QUERIES:
                    self.queries.popitem(last=False)
            return value

    def encode(self, parts, model, texts):
        """The full query vectors of texts, or None during the load of the encoder."""
        record = vector_models.resolve(model)
        encoder = self.encoder(parts, record)
        if encoder is None:
            return None
        with self.encoder_lock(record['digest']):
            return encoder.texts(list(texts), 'query')

    def file_state(self, index, stamp):
        """The rows of vector_state for one state of a vector file."""
        with self.lock:
            known = self.states.get(index)
        if known is None or known[0] != stamp:
            known = stamp, read_state(index)
            with self.lock:
                self.states[index] = known
        return known[1]

    def search(self, parts, index, model, size, text, kinds=None, limit=None, full_size=None,
               numbers=False):
        """Return records with their similarity, the highest first, or None during a load. Equal values sort by key.

        model is a record of vector_models.resolve or a name of the registry. Without a complete set of vectors of this
        definition the answer has the state `missing` with a reason, and no part loads.
        Each size compares every record of the kinds. limit gives the count that the caller asks for; None gives all.
        total is the count of the records of the kinds.
        numbers=True gives the place of each record in the order kind, ID, revision of the file, as packed integers,
        with the similarities as packed floats. known is then the count of the records of the file."""
        import numpy as np

        if limit is not None and (type(limit) is not int or limit < 1):
            raise ValueError('limit must be a positive whole number')
        record = vector_models.resolve(model)
        key = record['key']
        full_size = full_size if full_size and full_size != size else None
        info = os.stat(index)
        stamp = f'{info.st_ino}.{info.st_size}.{info.st_mtime_ns}'
        reason = not_ready(self.file_state(index, stamp), record, [size, full_size] if full_size else [size])
        if reason:
            return dict(state='missing', reason=reason)
        with parts.lock:        # an older state of the same file leaves the memory
            for table in (parts.values, parts.threads, parts.errors, parts.seconds):
                for old in [old for old in table if old.startswith(f'{index}|') and not old.endswith('|' + stamp)]:
                    if table is not parts.threads or not table[old].is_alive():
                        del table[old]
        encoder = self.encoder(parts, record)
        matrix = parts.get(f'{index}|{key}|{size}|{stamp}', lambda: Matrix(index, key, size))
        if encoder is None or matrix is None:
            return None
        whole = self.query(encoder, record['digest'], text)
        larger = full_size and parts.get(f'{index}|{key}|{full_size}|{stamp}', lambda: Matrix(index, key, full_size))
        if not larger:
            full_size = None        # the larger size loads: the first size answers until then
        vectors = larger or matrix
        count = len(matrix.records)
        chosen, best = np.arange(count), np.zeros(0, dtype=np.float32)
        if count:
            # Six decimals: the order must not depend on the last bits of a sum.
            scores = np.round(vectors.values @ embedding.cut(whole, full_size or size)[0], 6)
            best = np.maximum.reduceat(scores, vectors.first)       # a record has the similarity of its best part
        if kinds is not None:
            allowed = np.zeros(count, dtype=bool)
            for kind in kinds:
                if kind in matrix.kinds:
                    allowed |= matrix.kinds[kind]
            chosen = np.flatnonzero(allowed)
            best = best[chosen]
        total = len(chosen)
        if limit is not None and limit < total:
            near = best >= np.partition(best, total - limit)[total - limit]
            chosen, best = chosen[near], best[near]
        order = np.argsort(-best, kind='stable')[:limit]        # equal values keep the order of the records
        chosen, best = chosen[order], best[order]
        result = dict(size=size, full_size=full_size, source=matrix.token, total=total)
        if numbers:
            return dict(result, numbers=b64encode(chosen.astype(np.int32).tobytes()).decode(),
                        similarities=b64encode(best.astype(np.float32).tobytes()).decode(), known=count)
        rows = (matrix.records[number] for number in chosen.tolist())
        return dict(result, records=[[kind, ident, revision or None, score]
                                     for (kind, ident, revision), score in zip(rows, best.tolist())])


def equal_file(row, target):
    """A file of another model folder with the size and the SHA-256 of a file of a definition, or None."""
    for path in sorted((vector_models.cache_folder() / 'models').rglob('*')):
        if (path != target and not path.is_symlink() and path.is_file() and path.suffix != '.part'
                and path.stat().st_size == row['bytes'] and embedding.file_sha256(path) == row['sha256']):
            return path
    return None


def get_model(name, opener=urllib.request.urlopen, report=None, seconds=600):
    """Put the files of one model into its folder, and compare each file with its SHA-256 before use.

    A present file stays. A file that another model folder holds becomes a link to it, and a file with the field local
    comes from the folder of the definition file. The other files come from the repository at the fixed commit. A second
    call for the same folder waits, and takes the files of the first call."""
    record = vector_models.resolve(name)
    spec, folder = record['definition'], Path(record['folder'])

    def present(row, target):
        return target.is_file() and target.stat().st_size == row['bytes'] and embedding.file_sha256(target) == row['sha256']
    absent = []
    for row in spec['files']:
        target = folder / row['path']
        if present(row, target):
            continue
        # The program replaces a file, also a link, in its folder. Only this folder must lie in the model folder.
        if not target.parent.resolve().is_relative_to(folder.resolve()):
            raise ValueError(f"{row['path']} of {record['name']} leaves the model folder {folder}")
        absent.append((row, target, equal_file(row, target)))
    if not absent:
        return str(folder)
    if report:
        report(dict(model=record['name'], repository=spec['repository'], commit=spec['commit'], license=spec['license'],
                    folder=str(folder), files=[dict(
                        path=row['path'], bytes=row['bytes'], origin='the model folder ' + str(same.relative_to(
                            folder.parent).parts[0]) if same else 'the folder of the definition' if row.get('local') else
                        f"{row.get('repository', spec['repository'])}@{row.get('commit', spec['commit'])}")
                        for row, _, same in absent]))
    folder.mkdir(parents=True, exist_ok=True)
    lock = os.open(folder, os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        absent = [entry for entry in absent if not present(*entry[:2])]
        needed, free = sum(row['bytes'] for row, _, same in absent if not same), shutil.disk_usage(folder).free
        if needed > free:
            raise ValueError(f'the model needs {needed} bytes and the disk has {free} free. No download started')
        for row, target, same in absent:
            target.parent.mkdir(parents=True, exist_ok=True)
            part = target.with_name(target.name + '.part')
            part.unlink(missing_ok=True)
            try:
                if same:
                    try:
                        os.link(same, part)
                    except OSError:
                        shutil.copyfile(same, part)
                else:
                    fetch(record, row, part, opener, seconds)
                os.replace(part, target)
            finally:
                part.unlink(missing_ok=True)
            if report:
                report(dict(file=row['path'], bytes=row['bytes']))
    finally:
        os.close(lock)
    return str(folder)


def fetch(record, row, part, opener, seconds=600):
    """Copy or download one file of a definition into part. ValueError names a wrong size or digest.

    seconds: the time limit for each answer of the publisher, and 0 sets no limit."""
    spec, size, digest = record['definition'], 0, hashlib.sha256()
    if row.get('local'):
        path = Path(record['base'] or '', row['path'])
        if not record['base'] or path.resolve() != path or not path.is_file():
            raise ValueError(f"the folder of the definition of {record['name']} holds no regular file {row['path']}")
        answer = open(path, 'rb')
    else:
        url = (f"https://huggingface.co/{row.get('repository', spec['repository'])}/resolve/"
               f"{row.get('commit', spec['commit'])}/{row['path']}")
        answer = opener(urllib.request.Request(url, headers={'User-Agent': 'python'}), timeout=seconds or None)
    with answer, open(part, 'wb') as out:
        while block := answer.read(1 << 20):
            size += len(block)
            if size > row['bytes']:
                raise ValueError(f"{row['path']} of {record['name']}: the answer is longer than {row['bytes']} bytes. "
                                 'The program removed the part file')
            digest.update(block)
            out.write(block)
    if digest.hexdigest() != row['sha256']:
        raise ValueError(f"{row['path']} of {record['name']} has another SHA-256 than its definition states. "
                         'The program removed the part file')


VECTOR_FILE = re.compile(r'[0-9a-f]{24}((?:-[0-9a-f]{32})?(?:-rules)?\.sqlite3)')


def describe_file(path, lock_seconds=READ_LOCK_SECONDS):
    """Path, bytes, models, rows and open passes of one vector file."""
    result = dict(file=str(path), bytes=path.stat().st_size)
    try:
        state = read_state(path, lock_seconds)
        rows = lambda head: {key.removeprefix(head): value for key, value in sorted(state.items()) if key.startswith(head)}
        result.update(source_path=state.get('source_path'), models=[
            json.loads(value)['name'] for value in rows('definition_text:').values()], ready=list(rows('ready:')),
            incomplete=rows('incomplete:'), open_passes=list(rows('pass:')))
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=lock_wait(lock_seconds))) as db:
            result['vectors'] = {f'{model}:{size}': count for model, size, count in db.execute(
                'SELECT model,size,count(*) FROM embedding GROUP BY model,size ORDER BY model,size')}
            if not path.stem.endswith('-rules'):        # the file of the rules holds no record
                result['rows'] = dict(db.execute('SELECT kind,count(*) FROM record_part GROUP BY kind ORDER BY kind'))
                result['vectors_without_a_row'] = db.execute(
                    'SELECT count(*) FROM embedding WHERE digest NOT IN (SELECT digest FROM record_part)').fetchone()[0]
    except (sqlite3.Error, ValueError, KeyError) as error:
        result['fault'] = str(error)
    return result


def record_reason(record):
    """The reason why the vector file of a placed record gives no search, or None."""
    path, sizes = Path(record['index']), [size for size in (record['size'], record['full_size']) if size]
    return not_ready(read_state(path), record, sizes) if path.is_file() else 'the source has no vector index'


def further_state(row):
    """One entry of further_vectors with its files and the state of its vectors."""
    if 'reason' in row:
        return dict(model=row['model'], state='fault', reason=row['reason'])
    result = {key: row[key] for key in ('model', 'weight', 'size', 'full_size', 'folder', 'index')}
    try:
        reason = record_reason(row)
    except sqlite3.Error as error:
        return dict(result, state='fault', reason=str(error))
    return dict(result, missing_files=vector_models.missing_files(row), state='missing' if reason else 'ready',
                reason=reason and local_models.with_model(reason, row))


def describe(source, model=None):
    """The choice of a knowledge base, or a model that the caller names, with its files and vector files."""
    source, result = Path(source).resolve(strict=True), {}
    value = local_models.settings()
    try:
        record = chosen_model(value, source, model)
        origin = ('the option --model' if model else 'kb.json' if vector_models.declared(source) else
                  'the settings of the user' if value['model'] else 'the default of the registry')
        reason = record_reason(record)
        result.update({key: record[key] for key in ('model', 'key', 'size', 'full_size', 'folder', 'index')}, origin=origin,
                      missing_files=vector_models.missing_files(record), state='missing' if reason else 'ready',
                      reason=reason)
    except (ValueError, sqlite3.Error) as error:
        result.update(state='fault', reason=str(error))
    further = local_models.declared_models(value, source)
    if further:
        result['further'] = [further_state(row) for row in further]
    folder, own = index_path(source).parent, index_path(source).stem
    files = sorted(path for path in folder.glob('*.sqlite3') if VECTOR_FILE.fullmatch(path.name))
    result['files'] = [describe_file(path) for path in files if path.name.startswith(own)]
    result['other_files'] = []
    for path in files:
        if path.name.startswith(own):
            continue
        try:
            earlier = read_state(path).get('source_path')
        except sqlite3.Error as error:
            result['other_files'].append(dict(file=str(path), bytes=path.stat().st_size, note=str(error)))
            continue
        if earlier is None or not Path(earlier).exists():
            result['other_files'].append(dict(file=str(path), bytes=path.stat().st_size, note=(
                f'the source {earlier} of this vector file does not exist. When --db names the same knowledge base, keep '
                f'its vectors: kb/vector_index.py rename --from {path.name} --db PATH') if earlier else
                'the file names no source. The next build of its knowledge base writes the path'))
    return result


def rename(name, source):
    """Give a vector file the name for the present path of its knowledge base. Another source state removes its marks.

    The vectors of a knowledge base that exists at its earlier path stay there: ValueError names this path."""
    source = Path(source).resolve(strict=True)
    folder = index_path(source).parent
    path = Path(name) if Path(name).is_absolute() else folder / name
    match = VECTOR_FILE.fullmatch(path.name)
    if not match or path.resolve().parent != folder.resolve() or not path.is_file():
        raise ValueError(f'{name} is no vector file of the folder {folder}')
    target = folder / (index_path(source).stem + match[1])
    if target.exists():
        raise ValueError(f'{target} exists. The program changed no file')
    earlier = read_state(path).get('source_path')
    # Another spelling of one path can name the same file.
    if earlier and Path(earlier).exists() and not Path(earlier).samefile(source):
        raise ValueError(f'{path.name} belongs to {earlier}, and this knowledge base exists. The program changed no file')
    with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True, timeout=lock_wait())) as db:
        token = search_index._source_token(db)
    with closing(open_index(path)) as db, db:
        state = dict(db.execute('SELECT key,value FROM vector_state'))
        marks = [key for key, value in state.items() if key.startswith('ready:') and not search_index.same_source(value, token)]
        db.executemany('DELETE FROM vector_state WHERE key=?', [(key,) for key in marks])
        db.execute("INSERT OR REPLACE INTO vector_state VALUES('source_path',?)", (str(source),))
    os.rename(path, target)
    result = dict(file=str(target), removed_marks=marks)
    if not earlier:
        result['note'] = 'the vector file names no source. The program did not check the earlier path'
    return result


def chosen_model(value, source, model=None):
    """The record of vector_model, or the record of a model that the caller names, with the path of its vectors."""
    if model is None:
        return local_models.vector_model(value, source)
    record = vector_models.resolve(model)
    if not record['key'].startswith('sha256:'):
        record = local_models.named_model(value, model)
    return dict(record, model=record['label'], index=str(index_path(source, record['key'])))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest='command', required=True)
    model_help = 'a name of kb/vector-models.json, or the path of a definition file that ends with .json'
    source_help = 'the knowledge base file. kb.json beside it can name a model'
    command = commands.add_parser('models', help='list the models of the registry, or show the model and the vector files '
                                  'of a knowledge base')
    command.add_argument('--db', type=Path, help=source_help)
    command.add_argument('--model', help=model_help + '; with --db')
    command = commands.add_parser('get-model', help='download one model at its fixed commit')
    command.add_argument('name', nargs='?', help=model_help)
    command.add_argument('--db', type=Path, help=source_help)
    command = commands.add_parser('rename', help='keep the vectors of a knowledge base that has a new path')
    command.add_argument('--from', dest='file', required=True, help='the vector file of the earlier path')
    command.add_argument('--db', required=True, type=Path, help='the knowledge base file at its present path')
    command = commands.add_parser('build', help='add the absent vectors of a knowledge base')
    command.add_argument('--db', required=True, type=Path, help=source_help)
    command.add_argument('--model', help=model_help + '; without the option: the model of the knowledge base')
    command.add_argument('--size', type=int, action='append', help='repeat the option for several sizes')
    command.add_argument('--kind', choices=KINDS, action='append')
    command.add_argument('--facts', choices=FACTS, help='all facts, or only the text of the facts with a language, or '
                         'this text and the further names of each labelled entity; without the option: the choice of the last build')
    command.add_argument('--device', choices=('cpu', 'mps', 'cuda'))
    command.add_argument('--images', type=Path, help='folder of the picture files, for a model of text and images')
    command.add_argument('--seconds', type=float, help='stop after this time; the next call continues')
    args = parser.parse_args(argv)
    if args.db:
        name_unread(args.db)
    if args.command == 'models' and args.model and not args.db:
        parser.error('models --model needs --db')
    if args.command == 'get-model' and args.name and args.db:
        parser.error('get-model takes a name or --db')
    try:
        result = run(args)
    except ValueError as error:
        record_stop(error)
        parser.exit(1, f'{error}\n')
    print(json.dumps(result, ensure_ascii=False, indent=1))


def run(args):
    def report(value):
        print(json.dumps(value, ensure_ascii=False), file=sys.stderr, flush=True)

    value = local_models.settings()
    if args.command == 'models' and args.db:
        return describe(args.db, args.model)
    if args.command == 'models':
        return {name: dict({key: spec[key] for key in ('repository', 'license', 'languages', 'sizes')},
                           downloaded=not embedding.missing_files(name)) for name, spec in embedding.registry()['models'].items()}
    if args.command == 'rename':
        return rename(args.file, args.db)
    if args.command == 'get-model':
        return get_model(local_models.vector_model(value, args.db) if args.db else
                         args.name or local_models.user_model(value), report=report)
    record = chosen_model(value, args.db, args.model)
    sizes = args.size or [size for size in (record['size'], record['full_size']) if size]
    return build(args.db, record, sizes, kinds=tuple(args.kind or KINDS), device=args.device, seconds=args.seconds,
                 report=report, images=args.images, facts=args.facts)


if __name__ == '__main__':
    main()
