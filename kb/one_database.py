"""One database file for each knowledge base.

A knowledge base has exactly one database file. A write of the complete content runs in one transaction on this file
(OneConnection.begin_whole), and the rollback journal of SQLite gives the earlier content back after an error, a full
disk or a stopped process. No program writes a second complete database, on disk or in memory.

Parts:
  OneConnection      a connection whose nested transactions and scripts stay inside one transaction
  replace_content    empties the file inside the transaction and keeps each earlier row in hist_replaced_row
  settle_replaced    removes the kept rows that the new content holds with equal values
  write_changes      the record of the differences between a changed offline copy and its new export (JSON Lines)
  require_only       stops a program before the first byte of a second knowledge base file
  copies             lists each second file and each second name of a knowledge base; kb/kb_stats.py --copies

Form of a stored row: a JSON object from column name to value. {"blob": HEX} holds a BLOB, {"real": "inf"} an infinite
number and {"text_bytes": HEX} a text that is no valid UTF-8.
"""
from collections import Counter
from contextlib import closing
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import stat

from row_write import HISTORY_TABLE, TIME_COLUMNS, all_columns, time_tables, utc_now

ROOT = Path(__file__).resolve().parent
HEADER = b'SQLite format 3\0'
HISTORY = f"""CREATE TABLE IF NOT EXISTS {HISTORY_TABLE}(
  replaced_id INTEGER PRIMARY KEY, replaced_at TEXT NOT NULL, source_sha256 TEXT NOT NULL,
  table_name TEXT NOT NULL, record TEXT NOT NULL)"""
# A folder with one of these files is the folder of one knowledge base.
FOLDER_FILES = ('kb.json', 'checks.json', 'sources.jsonl')
RUN_TABLE = 'inference_run'         # a project run file (kb/project.sql)
USED_ROWS_TABLE = 'used_rule'       # a run file with this table holds the used rows only
SIDE_FILES = ('-journal', '-wal', '-shm')


# One transaction

class OneConnection(sqlite3.Connection):
    """A connection that can put every step of a program into one transaction.

    Between begin_whole and end_whole, BEGIN, COMMIT and commit() have no effect, a nested `with db:` is a savepoint,
    and a script runs statement by statement. close() without end_whole gives the earlier content back."""
    depth = None            # count of the open savepoints, or None outside of begin_whole
    before_end = None       # a function that runs as the last step of the transaction
    held = ()               # open file handles: a closed handle would end the SQLite locks of this process

    @property
    def whole(self):
        return self.depth is not None

    def begin_whole(self):
        self.commit()
        self.execute('BEGIN IMMEDIATE')
        self.depth = 0

    def end_whole(self):
        """Commit every step. An error leaves the transaction open: close() then gives the earlier content back."""
        if self.before_end is not None:
            self.before_end()
        self._require_open()
        self.depth = self.before_end = None
        super().commit()

    def _require_open(self):
        if not self.in_transaction:
            raise sqlite3.OperationalError('SQLite ended the transaction after an earlier error, so the command wrote nothing')

    def _waits(self, sql):
        """True for a statement that end_whole replaces."""
        if self.depth is None:
            return False
        self._require_open()
        return sql.lstrip().upper().startswith(('BEGIN', 'COMMIT', 'END'))

    def execute(self, sql, *values):
        return self.cursor() if self._waits(sql) else super().execute(sql, *values)

    def executemany(self, sql, *values):
        return self.cursor() if self._waits(sql) else super().executemany(sql, *values)

    def executescript(self, script):
        if self.depth is None:
            return super().executescript(script)
        statement = ''
        for piece in script.split(';'):
            statement += piece + ';'
            if sqlite3.complete_statement(statement):
                self.execute(statement)
                statement = ''
        return self.cursor()

    def commit(self):
        if self.depth is None:
            super().commit()

    def __enter__(self):
        if self.depth is None:
            return super().__enter__()
        self.depth += 1
        self.execute(f'SAVEPOINT nested_{self.depth}')
        return self

    def __exit__(self, kind, value, trace):
        if self.depth is None:
            return super().__exit__(kind, value, trace)
        name, self.depth = f'nested_{self.depth}', self.depth - 1
        if not self.in_transaction:         # SQLite ended the transaction itself, for example after a full disk
            return False
        if kind is not None:
            super().execute(f'ROLLBACK TO {name}')
        super().execute(f'RELEASE {name}')
        return False

    def close(self):
        super().close()
        for handle in self.held:
            handle.close()
        self.held = ()


def open_whole(path, *attached, foreign_keys=False):
    """Open the live file at path in one transaction. foreign_keys: True for the immediate check of each row. attached: (schema name, file) of each file that the
    connection reads. A second writer waits, and a file whose writer is a server gives an error."""
    from collection_store import require_writer
    from ontology import LOCK_WAIT
    require_writer(path)
    db = sqlite3.connect(Path(path).resolve().as_uri() + '?mode=rw', uri=True, factory=OneConnection, timeout=LOCK_WAIT)
    try:
        db.execute(f'PRAGMA foreign_keys={int(foreign_keys)}')
        for name, file in attached:
            db.execute(f'ATTACH DATABASE ? AS {name}', (Path(file).resolve().as_uri() + '?mode=ro',))
        db.begin_whole()
    except BaseException:
        db.close()
        raise
    return db


def finish(db, live, output, result, call):
    """End the transaction of open_whole. An output that is another file than live writes nothing: the transaction goes back."""
    result.update(output=str(live), written=output is None or Path(output).exists() and os.path.samefile(output, live))
    if result['written']:
        db.end_whole()
    else:
        db.rollback()
        result['written_reason'] = (f'{output} is not the database file of the knowledge base, and no program writes a second one. '
                                    f'The file {live} is unchanged. This call writes the result into it: {call}')


def file_sha256(db, path):
    """The SHA-256 of the main file of the open connection db. The handle stays open until db closes: POSIX ends every
    lock of a process on a file when the process closes one handle of it."""
    handle = open(path, 'rb')
    db.held = (*db.held, handle)
    return hashlib.file_digest(handle, 'sha256').hexdigest()


# Rows as JSON

class _Bytes(bytes):
    """A stored text that is no valid UTF-8."""


def _text(data):
    try:
        return data.decode()
    except UnicodeDecodeError:
        return _Bytes(data)


def quoted(name):
    return '"' + name.replace('"', '""') + '"'


def plain(value):
    if isinstance(value, _Bytes):
        return dict(text_bytes=value.hex())
    if isinstance(value, bytes):
        return dict(blob=value.hex())
    if isinstance(value, float) and math.isinf(value):
        return dict(real=str(value))
    return value


def row_text(names, row):
    return json.dumps({name: plain(value) for name, value in zip(names, row)}, ensure_ascii=False, separators=(',', ':'))


def rows_of(db, sql, params=()):
    """The rows of a query, also with a text that is no valid UTF-8."""
    earlier, db.text_factory = db.text_factory, _text
    factory, db.row_factory = db.row_factory, None
    try:
        cursor = sqlite3.Connection.execute(db, sql, params)
    finally:
        db.row_factory = factory
    try:
        for row in cursor:
            yield row
    finally:
        db.text_factory = earlier


# Replacement of the complete content

def replace_content(db, digest):
    """Keep each row and each object of the database in hist_replaced_row and drop the objects. db is inside begin_whole.
    Return the first replaced_id of this replacement."""
    db.execute(HISTORY)
    first = db.execute(f'SELECT coalesce(max(replaced_id),0)+1 FROM {HISTORY_TABLE}').fetchone()[0]
    moment = utc_now()
    insert = f'INSERT INTO {HISTORY_TABLE}(replaced_at,source_sha256,table_name,record) VALUES(?,?,?,?)'
    objects = db.execute("SELECT type,name,tbl_name,sql FROM main.sqlite_schema WHERE sql IS NOT NULL AND tbl_name<>? AND "
                         "name NOT LIKE 'sqlite\\_%' ESCAPE '\\'", (HISTORY_TABLE,)).fetchall()
    shadow = {row[1] for row in db.execute('PRAGMA main.table_list') if row[2] == 'shadow'}
    objects = [row for row in map(tuple, objects) if row[1] not in shadow and row[2] not in shadow]
    for table in time_tables(db):
        names = all_columns(db, table)
        found = rows_of(db, f"SELECT {','.join(map(quoted, names))} FROM main.{quoted(table)}")
        db.executemany(insert, ((moment, digest, table, row_text(names, row)) for row in found))
    fields = ('type', 'name', 'tbl_name', 'sql')
    db.executemany(insert, [(moment, digest, 'sqlite_schema', row_text(fields, row)) for row in objects])
    db.execute('PRAGMA defer_foreign_keys=ON')
    # A virtual table drops its own tables, and a dropped table takes its indexes and triggers along.
    order = {'view': 0, 'trigger': 1, 'index': 2, 'table': 4}
    for kind, name, _, sql in sorted(objects, key=lambda row: 3 if row[3].upper().startswith('CREATE VIRTUAL') else order[row[0]]):
        db.execute(f'DROP {kind} IF EXISTS main.{quoted(name)}')
    db.execute('PRAGMA defer_foreign_keys=OFF')
    db.execute('PRAGMA user_version=0')
    return first


def _content(record):
    """The values of a stored row without the row times and without the empty columns."""
    return hashlib.sha256(json.dumps({name: value for name, value in record.items() if value is not None and name not in TIME_COLUMNS},
                                     sort_keys=True).encode()).digest()


def settle_replaced(db, first):
    """Remove from hist_replaced_row each row since `first` that the new content holds with equal values. The row times do
    not count. Return the count of the remaining rows for each table."""
    tables = [row[0] for row in db.execute(f'SELECT DISTINCT table_name FROM {HISTORY_TABLE} WHERE replaced_id>=? ORDER BY 1', (first,))]
    present, counts = set(time_tables(db)), {}
    for table in tables:
        if table == 'sqlite_schema':
            names, source = ('type', 'name', 'tbl_name', 'sql'), 'SELECT type,name,tbl_name,sql FROM main.sqlite_schema WHERE sql IS NOT NULL'
        else:
            names = all_columns(db, table) if table in present else ()
            source = f"SELECT {','.join(map(quoted, names))} FROM main.{quoted(table)}" if names else None
        held = Counter(_content(json.loads(row_text(names, row))) for row in rows_of(db, source)) if source else Counter()
        equal = []
        for number, record in db.execute(f'SELECT replaced_id,record FROM {HISTORY_TABLE} WHERE replaced_id>=? AND table_name=?', (first, table)):
            key = _content(json.loads(record))
            if held[key]:
                held[key] -= 1
                equal.append((number,))
        db.executemany(f'DELETE FROM {HISTORY_TABLE} WHERE replaced_id=?', equal)
        left = db.execute(f'SELECT count(*) FROM {HISTORY_TABLE} WHERE replaced_id>=? AND table_name=?', (first, table)).fetchone()[0]
        if left:
            counts[table] = left
    return counts


# Record of the differences of two files

def _key(db, schema, table):
    rows = sorted((row for row in db.execute(f'PRAGMA {schema}.table_info({quoted(table)})') if row[5]), key=lambda row: row[5])
    return [row[1] for row in rows]


def _differences(db, changed, new):
    """Each difference between the attached files: {table, key, changed, new}. Rows of virtual tables stay out: programs
    compute them from the other rows."""
    schema = "SELECT type,name,sql FROM {}.sqlite_schema WHERE sql IS NOT NULL"
    objects = [{(row[0], row[1]): row[2] for row in db.execute(schema.format(name))} for name in (changed, new)]
    shadow = {row[1] for name in (changed, new) for row in db.execute(f'PRAGMA {name}.table_list') if row[2] == 'shadow'}
    for key in sorted(objects[0].keys() | objects[1].keys()):
        one, other = objects[0].get(key), objects[1].get(key)
        if one != other and key[1] not in shadow:
            yield dict(table='sqlite_schema', key=dict(type=key[0], name=key[1]), changed=one and dict(sql=one), new=other and dict(sql=other))
    tables = [set(time_tables(db, name)) | {HISTORY_TABLE} & {key[1] for key in found} for name, found in ((changed, objects[0]), (new, objects[1]))]
    for table in sorted(tables[0] | tables[1]):
        columns = [all_columns(db, f'{name}.{table}') if table in tables[place] else [] for place, name in enumerate((changed, new))]
        names = columns[0] + [name for name in columns[1] if name not in columns[0]]
        key = _key(db, changed, table) or _key(db, new, table)

        def select(place, schema_name):
            given = ','.join(f'{quoted(name)} COLLATE BINARY' if name in columns[place] else 'NULL' for name in names)
            return f'SELECT {given} FROM {schema_name}.{quoted(table)}' if columns[place] else f"SELECT {','.join('NULL' for _ in names)} WHERE 0"
        mine, theirs = select(0, changed), select(1, new)
        if not key:
            # A row without a key has its complete content as its key, and equal rows count.
            left, right = (Counter(row_text(names, row) for row in rows_of(db, sql)) for sql in (mine, theirs))
            for text in sorted((left - right).elements()):
                yield dict(table=table, key=json.loads(text), changed=json.loads(text), new=None)
            for text in sorted((right - left).elements()):
                yield dict(table=table, key=json.loads(text), changed=None, new=json.loads(text))
            continue
        places = [names.index(name) for name in key]
        pairs = {}
        for side, sql in (('changed', f'{mine} EXCEPT {theirs}'), ('new', f'{theirs} EXCEPT {mine}')):
            for row in rows_of(db, sql):
                pairs.setdefault(row_text(key, [row[place] for place in places]), {})[side] = json.loads(row_text(names, row))
        for text in sorted(pairs):
            yield dict(table=table, key=json.loads(text), changed=pairs[text].get('changed'), new=pairs[text].get('new'))


def write_changes(changed, new, target, header):
    """Write the differences between the database files changed and new into target (JSON Lines): the header, then one line
    for each difference. The file is complete on the disk when the function returns its count of differences."""
    part = target.with_name(f'.{target.name}.{os.getpid()}.part')
    count = 0
    try:
        with closing(sqlite3.connect('file:one?mode=memory', uri=True)) as db, open(part, 'x', encoding='utf-8') as out:
            for name, path in (('changed', changed), ('new', new)):
                db.execute(f'ATTACH DATABASE ? AS {name}', (Path(path).absolute().as_uri() + '?mode=ro',))
            out.write(json.dumps(header, ensure_ascii=False, sort_keys=True) + '\n')
            for row in _differences(db, 'changed', 'new'):
                out.write(json.dumps(row, ensure_ascii=False) + '\n')
                count += 1
            out.flush()
            os.fsync(out.fileno())
        os.replace(part, target)
        sync_folder(target.parent)
    finally:
        part.unlink(missing_ok=True)
    return count


def sync_folder(folder):
    handle = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(handle)
    finally:
        os.close(handle)


# Guard against a second file

def has_header(path):
    with open(path, 'rb') as stream:
        return stream.read(len(HEADER)) == HEADER


def read_only(path):
    """A connection that writes no file, also no index file of a write-ahead log."""
    return sqlite3.connect(Path(path).absolute().as_uri() + '?mode=ro&immutable=1', uri=True)


def _tables(db):
    return {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}


def _is_knowledge_base(names):
    # An earlier program copied the complete knowledge base into each run file.
    return bool({'source_statement', 'kb_entity'} & names) and not {RUN_TABLE, USED_ROWS_TABLE} <= names


def is_knowledge_base_file(path):
    """True for a SQLite file with the statement tables or the ontology tables of a knowledge base."""
    try:
        if not Path(path).is_file() or not has_header(path):
            return False
        with closing(read_only(path)) as db:
            names = _tables(db)
        return _is_knowledge_base(names) and RUN_TABLE not in names
    except (OSError, sqlite3.Error):
        return False


def existing(path):
    """The knowledge base database that the folder of path holds already, or None. The rule applies to a folder with one of
    FOLDER_FILES: such a folder belongs to one knowledge base. A sample (mini-NAME) is no complete database."""
    path = Path(path).absolute()
    if path.name.startswith('mini-') or not any((path.parent / name).is_file() for name in FOLDER_FILES):
        return None
    for file in sorted(path.parent.iterdir()):
        if file.name != path.name and not file.name.startswith(('mini-', '.')) and not file.name.endswith(SIDE_FILES) and is_knowledge_base_file(file):
            return file
    return None


def require_only(path, source=None, command=None):
    """Stop before the first byte of a second knowledge base file at path. source: the one file that the command may write.
    command: the call that writes into the existing file, with {found} in the place of its path."""
    path = Path(path)
    if source is not None:
        if path.exists() and os.path.samefile(path, source) and not path.is_symlink() or path.absolute() == Path(source).absolute():
            return
        found = Path(source)
    else:
        found = existing(path) if not path.exists() else None
        if found is None:
            return
    raise ValueError(f'{path}: the command writes no second database file of a knowledge base. The existing file is {found}'
                     + ('. This call writes into it: ' + command.replace('{found}', str(found)) if command else ''))


# List of the copies

KEY_TABLES = (('source_document', 'document_id'), ('source_statement', 'statement_id'), ('kb_entity', 'entity_id'))
GENERAL_PREFIXES = ('rdf:', 'rdfs:', 'owl:', 'xsd:', 'skos:')


def _shared_by_all():
    """The keys that the programs write into each new knowledge base: the records of init and the source of the OWL 2 RL rules."""
    import ontology
    import owl2rl
    import relational
    with closing(sqlite3.connect(':memory:')) as db:
        relational.build(db, owl2rl.source_seed())
        ontology.migrate(db, {})
        return {(table, key) for table, column in KEY_TABLES for key, in db.execute(f'SELECT {column} FROM {table}')}


def _shares_a_key(db, live, general):
    """True when the open database db and the live file hold one equal key of KEY_TABLES that is not general."""
    with closing(read_only(live)) as other:
        for table, column in KEY_TABLES:
            if not all(connection.execute('SELECT 1 FROM sqlite_schema WHERE name=?', (table,)).fetchone() for connection in (db, other)):
                continue
            for key, in db.execute(f'SELECT {column} FROM {table}'):
                if (table, key) not in general and not str(key).startswith(GENERAL_PREFIXES) and \
                        other.execute(f'SELECT 1 FROM {table} WHERE {column}=?', (key,)).fetchone():
                    return True
    return False


def copies(live, folders):
    """List each file below folders that is a second file or a second name of a file of live. The function writes nothing.

    relation: second_name (the same file under another name), equal_content (equal bytes) or other_content (a knowledge
    base with a document, a statement or an entity of the live file). A sample (mini-NAME) stays out."""
    rows, missing, digests, general = [], [], {}, None

    def digest(path):
        if path not in digests:
            with open(path, 'rb') as stream:
                digests[path] = hashlib.file_digest(stream, 'sha256').hexdigest()
        return digests[path]

    places, seen = [], set()
    for path in live:
        path = Path(os.path.abspath(path))
        try:
            info = path.stat()
            if not has_header(path):
                raise ValueError('the file is no SQLite database')
        except (OSError, ValueError) as error:
            missing.append(dict(path=str(path), reason=getattr(error, 'strerror', None) or str(error)))
            continue
        real = Path(os.path.realpath(path))
        if real not in seen:
            seen.add(real)
            places.append((real, info))

    def compare(path):
        nonlocal general
        link = path.is_symlink()
        try:
            info = path.stat()
        except OSError as error:
            if not link:
                missing.append(dict(path=str(path), reason=error.strerror))
            return
        if not stat.S_ISREG(info.st_mode) or not link and Path(os.path.realpath(path)) in seen:
            return
        row = dict(path=str(path), size_bytes=info.st_size)
        same = next((place for place, other in places if (other.st_dev, other.st_ino) == (info.st_dev, info.st_ino)), None)
        if same is not None:
            rows.append(dict(row, relation='second_name', live=str(same)))
            return
        if link or path.name.startswith('mini-') or not info.st_size:
            return
        try:
            if not has_header(path):
                return
            equal = next((place for place, other in places if other.st_size == info.st_size and digest(place) == digest(path)), None)
            if equal is not None:
                rows.append(dict(row, relation='equal_content', live=str(equal)))
                return
            with closing(read_only(path)) as db:
                if not _is_knowledge_base(_tables(db)):
                    return
                if general is None:
                    general = _shared_by_all()
                order = sorted(places, key=lambda place: place[0].name != path.name)
                found = next((place for place, _ in order if _shares_a_key(db, place, general)), None)
        except (OSError, sqlite3.Error) as error:
            missing.append(dict(path=str(path), reason=getattr(error, 'strerror', None) or str(error)))
            return
        if found is not None:
            rows.append(dict(row, relation='other_content', live=str(found)))

    visited = set()
    for folder in folders:
        folder = Path(os.path.abspath(folder))
        if not folder.is_dir():
            missing.append(dict(path=str(folder), reason='no such folder'))
            continue
        for place, names, files in os.walk(folder, onerror=lambda error: missing.append(dict(path=str(error.filename), reason=error.strerror))):
            names.sort()
            if place in visited:
                names[:] = []
                continue
            visited.add(place)
            for name in sorted(files):
                compare(Path(place, name))
    rows.sort(key=lambda row: row['path'])
    return dict(format='kb-stats-copies', version=1, live=[dict(path=str(path), size_bytes=info.st_size) for path, info in places],
                copies=rows, total=len(rows), not_checked=missing)
