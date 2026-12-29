"""State the absent indexes of the ontology tables of one knowledge base file, and add them on request.

.venv/bin/python kb/index_structures.py DB [--apply]

Without --apply the command reads the file and changes nothing. The reply names each index of INDEXES with its table, its
columns, the statement that needs it, its state (present, absent, or no table), the rows and the bytes that it would add.
The bytes are an estimate from SAMPLES rows of the table. derived_files names the word index and the vector files of the
knowledge base and their state.

With --apply the command holds the lock file DB.source-batch.lock and creates each absent index in one transaction. A
new index changes no record, but it gives the file another size, time and schema version. Each derived file that was
ready before the change therefore gets the token of the changed file: it stays ready, without a rebuild. A derived file
that was stale stays stale. The command does not mark a derived file when the database uses a write-ahead log or when
another program wrote between the two steps, and the reply says so.
"""
import argparse
from contextlib import closing
import fcntl
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from checks import record_stop  # noqa: E402
from collection_store import lock_option, lock_wait, name_unread, require_writer  # noqa: E402
import search_index  # noqa: E402

# name: (table, columns, condition of a partial index or '', the statements that need the index)
INDEXES = {
    'kb_fact_passage': ('kb_fact', ('passage_id',), '', 'facts of a passage; foreign key of a deleted passage'),
    'kb_meaning_entity': ('kb_meaning', ('entity_id',), '', 'names and definitions of an entity'),
    'kb_meaning_passage': ('kb_meaning', ('passage_id',), '', 'meanings of a passage; foreign key of a deleted passage'),
    'kb_meaning_form_form': ('kb_meaning_form', ('form_id',), '', 'meanings of a name; foreign key of a deleted name'),
    'kb_meaning_form_passage': ('kb_meaning_form', ('passage_id',), '', 'names of a passage; foreign key of a deleted passage'),
    'kb_lexical_form_normalized': ('kb_lexical_form', ('normalized', 'language'), '', 'name of a candidate term or of a form decision'),
    'kb_fact_premise_premise': ('kb_fact_premise', ('premise_fact_id',), '',
                                'conclusions that use a fact; foreign key of a deleted or renamed fact'),
    'kb_fact_trace_rule': ('kb_fact_trace', ('rule_id', 'version'), '', 'conclusions of a rule; foreign key of a deleted rule'),
    'kb_inference_rule_passage': ('kb_inference_rule', ('passage_id',), '', 'rules of a passage; foreign key of a deleted passage'),
    'kb_rule_exception_passage': ('kb_rule_exception', ('passage_id',), '', 'exceptions of a passage; foreign key of a deleted passage'),
    'kb_vocabulary_gap_record': ('kb_vocabulary_gap', ('record_table', 'record_id'), '', 'marks of a meaning'),
    'kb_entity_replaced': ('kb_entity', ('replaced_by',), 'replaced_by IS NOT NULL', 'entities that an entity replaced'),
    'src_entity_occurrence_form': ('src_entity_occurrence', ('form_id',), '', 'occurrences of a name; foreign key of a deleted name'),
    'src_entity_occurrence_meaning': ('src_entity_occurrence', ('meaning_id',), 'meaning_id IS NOT NULL', 'foreign key of a deleted meaning'),
}
SAMPLES = 2000
# A vector file of the rules compares the digest of each text, so a change of the file does not concern it.
NO_TOKEN = 'independent of the file state'


def statement(name):
    """The CREATE INDEX statement of one index of INDEXES."""
    table, columns, condition, _ = INDEXES[name]
    return f'CREATE INDEX IF NOT EXISTS {name} ON {table}({",".join(columns)})' + (f' WHERE {condition}' if condition else '')


def served(db, table, columns, partial):
    """The name of an index of the table that starts with the columns, or None. A partial index serves only a partial need."""
    for _, name, _, _, limited in db.execute(f'PRAGMA main.index_list({table})').fetchall():
        found = [row[2] for row in db.execute(f'PRAGMA main.index_info({name})')]
        if tuple(found[:len(columns)]) == columns and (partial or not limited):
            return name
    return None


def _number_bytes(value):
    """The bytes of a row number in a record: SQLite stores an integer in 1, 2, 3, 4, 6 or 8 bytes."""
    return next(size for size, top in ((1, 1 << 7), (2, 1 << 15), (3, 1 << 23), (4, 1 << 31), (6, 1 << 47), (8, 1 << 63)) if value < top)


def estimate(db, table, columns, condition):
    """(rows of the table, estimated bytes of the index). Rows at equal distances of the row number give the mean text length."""
    rows, first, last = db.execute(f'SELECT count(*),min(rowid),max(rowid) FROM main.{table}').fetchone()
    page = db.execute('PRAGMA main.page_size').fetchone()[0]
    if not rows:
        return 0, page
    lengths = '+'.join(f"ifnull(length(CAST({column} AS BLOB)),0)" for column in columns)
    step = max(1, (last - first + 1) // SAMPLES)
    total = count = held = 0
    for place in range(first, last + 1, step):
        row = db.execute(f'SELECT {lengths},{condition or 1} FROM main.{table} WHERE rowid>=? LIMIT 1', (place,)).fetchone()
        count += 1
        if row[1]:
            held += 1
            total += row[0]
    if not held:
        return rows, page
    # One entry: a pointer of 2 bytes, a length byte, a record header with a byte for its size and one or two bytes for
    # each value, the values and the row number.
    mean = total / held
    entry = 2 + 1 + 2 + sum(2 if mean / len(columns) > 57 else 1 for _ in columns) + mean + _number_bytes(last)
    return rows, max(page, round(rows * held / count * entry / page) * page)


def state(db):
    """One record for each index of INDEXES: table, columns, use, state, rows and estimated bytes."""
    result = []
    for name, (table, columns, condition, use) in INDEXES.items():
        record = dict(index=name, table=table, columns=list(columns), use=use)
        if not set(columns) <= {row[1] for row in db.execute(f'PRAGMA main.table_info({table})')}:
            result.append(dict(record, state='no table'))
            continue
        same = served(db, table, columns, bool(condition))
        if same:
            result.append(dict(record, state='present', name=same))
            continue
        rows, size = estimate(db, table, columns, condition)
        result.append(dict(record, state='absent', rows=rows, bytes_estimated=size, statement=statement(name)))
    return result


def add(db):
    """Create each absent index of INDEXES inside the transaction of the caller. Return the names."""
    absent = [record['index'] for record in state_names(db) if record['state'] == 'absent']
    for name in absent:
        db.execute(statement(name))
    return absent


def state_names(db):
    """The records of state without rows and bytes: this reads the schema only."""
    for name, (table, columns, condition, _) in INDEXES.items():
        known = set(columns) <= {row[1] for row in db.execute(f'PRAGMA main.table_info({table})')}
        yield dict(index=name, state='no table' if not known else 'present' if served(db, table, columns, bool(condition)) else 'absent')


def derived_files(path):
    """[(file, table of its state)] of the word index and the vector files of one knowledge base file."""
    import vector_index
    words = search_index._cache_path(path)
    vectors = vector_index.index_path(path)
    return [(file, 'search_state') for file in [words] if file.is_file()] + [
        (file, 'vector_state') for file in sorted(vectors.parent.glob(vectors.stem + '*.sqlite3'))]


def _tokens(file, table, mode='ro', lock_seconds=None):
    """The connection to a derived file and {key: token} of its state rows that hold a token of the source."""
    db = sqlite3.connect(file.resolve().as_uri() + f'?mode={mode}', uri=True, timeout=lock_wait(lock_seconds))
    try:
        rows = dict(db.execute(f'SELECT key,value FROM {table}'))
    except BaseException:
        db.close()
        raise
    return db, {key: value for key, value in rows.items() if key in ('source', 'names') or key.startswith(('ready:', 'pass:'))}


def derived_state(path, token, lock_seconds=None):
    """One record for each derived file: file, and ready, stale or unreadable for the token of the source."""
    result = []
    for file, table in derived_files(path):
        try:
            db, held = _tokens(file, table, lock_seconds=lock_seconds)
            db.close()
            value = held.get('source')
        except sqlite3.Error as error:
            result.append(dict(file=str(file), state='unreadable', cause=str(error)))
            continue
        result.append(dict(file=str(file), state=NO_TOKEN if value is None else
                           'ready' if search_index.same_source(value, token) else 'stale'))
    return result


def keep_derived(path, before, after, lock_seconds=None):
    """Give each token of the state before to the state after in the derived files. The records of both states are equal."""
    result = []
    for file, table in derived_files(path):
        try:
            db, held = _tokens(file, table, 'rw', lock_seconds)
            with closing(db), db:
                same = [key for key, value in held.items() if search_index.same_source(value, before)]
                db.executemany(f'UPDATE {table} SET value=? WHERE key=?', [(after, key) for key in same])
            result.append(dict(file=str(file), state=NO_TOKEN if 'source' not in held else 'ready' if 'source' in same else 'stale'))
        except sqlite3.Error as error:
            result.append(dict(file=str(file), state='stale', cause=str(error)))
    return result


def report(path, lock_seconds=None):
    """The reply without --apply. It reads the file with mode=ro. lock_seconds: see lock_wait of kb/collection_store.py."""
    path = Path(path).resolve(strict=True)
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=lock_wait(lock_seconds))) as db:
        rows = state(db)
        derived = derived_state(path, search_index._source_token(db), lock_seconds)
        journal = db.execute('PRAGMA main.journal_mode').fetchone()[0]
    absent = [row for row in rows if row['state'] == 'absent']
    effect = ('no change' if not absent else
              'the database uses a write-ahead log, so --apply leaves each derived file stale until its next refresh' if journal == 'wal' else
              '--apply changes no record: each ready derived file stays ready, and a stale one stays stale')
    return dict(database=str(path), applied=False, bytes=path.stat().st_size, indexes=rows, absent=len(absent),
                bytes_estimated=sum(row['bytes_estimated'] for row in absent), derived_files=derived, derived_effect=effect)


def apply(path, lock_seconds=None):
    """Create the absent indexes and keep the ready derived files."""
    import ontology
    require_writer(path)        # before the lock file
    result = report(path, lock_seconds)
    path = Path(result['database'])
    if not result['absent']:
        return result
    with Path(str(path) + '.source-batch.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with closing(ontology.open_db(path, 'load', lock_seconds=lock_seconds)) as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                before = search_index._source_token(db)
                version = db.execute('PRAGMA main.data_version').fetchone()[0]
                added = add(db)
                db.execute('COMMIT')
            except BaseException:
                if db.in_transaction:
                    db.execute('ROLLBACK')
                raise
            # The second transaction stops each other writer. An equal data_version proves that none wrote in between.
            db.execute('BEGIN IMMEDIATE')
            try:
                alone = db.execute('PRAGMA main.data_version').fetchone()[0] == version
                wal = db.execute('PRAGMA main.journal_mode').fetchone()[0] == 'wal'
                after = search_index._source_token(db)
                kept = keep_derived(path, before, after, lock_seconds) if alone and not wal else derived_state(path, after, lock_seconds)
            finally:
                db.execute('ROLLBACK')
            effect = ('each derived file that was ready got the token of the changed file' if alone and not wal else
                      'the database uses a write-ahead log: the derived files are stale until their next refresh' if wal else
                      'another program wrote at the same time: the derived files are stale until their next refresh')
    return dict(result, applied=True, added=added, bytes_added=path.stat().st_size - result['bytes'],
                derived_files=kept, derived_effect=effect)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('db', type=Path)
    parser.add_argument('--apply', action='store_true', help='create the absent indexes; without it the command changes nothing')
    lock_option(parser)
    args = parser.parse_args(argv)
    try:
        if not args.apply:
            name_unread(args.db)
        result = (apply if args.apply else report)(args.db, args.lock_seconds)
    except (OSError, ValueError, sqlite3.Error) as error:
        record_stop(error)
        print(error, file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
