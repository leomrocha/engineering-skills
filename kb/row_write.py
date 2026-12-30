"""Row write function of the knowledge base databases.

Row time columns (TIME_COLUMNS): every table of a knowledge base database has the columns `_created_at` and
`_last_updated_at`. `_created_at` holds the UTC time of the insert of the row. `_last_updated_at` holds the UTC time
of the last insert or update of the row. Both values have the form YYYY-MM-DDTHH:MM:SS.ffffffZ.

The function `write` sets both columns. Every tool writes rows through `write`. A table without the row time
columns (an FTS5 index table, a table of an earlier schema) gets its rows without them.

A row that breaks a rule of its table goes in with its reason, when the table has the column ERROR_COLUMN
(kb/table_rules.py). A later change of the row that keeps the rule removes the reason.

The function `add_time_columns` adds the row time columns to each table of an existing database that has no row
time columns. The existing rows keep null in both columns: the database holds no time for them. `update_kbs.py`
reads null as a time before every install.

Command:
  row_write.py --db FILE add-time-columns
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import sys

from checks import record_stop

TIME_COLUMNS = ('_created_at', '_last_updated_at')
# The JSON list of the rules that a row breaks, each with its column, value and reason. Null: the row breaks no rule.
ERROR_COLUMN = 'check_errors'
# Tables with a definition that the readers compare as a whole (resource_store.public_only, ingestion.validate_layout). They get
# no row time columns and no ERROR_COLUMN.
TIME_COLUMN_EXCLUDED_TABLES = frozenset({'discovery_source', 'discovery_record', 'src_ingestion_run', 'src_passage_ingestion',
                                         'resource_date_observation', 'kb_merge_receipt'})
# The rows that an overwrite replaced (kb/one_database.py). They are no present content: no merge and no comparison reads them.
HISTORY_TABLE = 'hist_replaced_row'
TIME_FORMAT = '%Y-%m-%dT%H:%M:%S.%fZ'
TIME_DEFINITION = '_created_at TEXT,_last_updated_at TEXT'


def utc_now():
    """The current UTC time in the form of the row time columns."""
    return datetime.now(timezone.utc).strftime(TIME_FORMAT)


def parse_time(text):
    """A UTC datetime of a row time or of the binding key installed_at. None for None."""
    if text is None:
        return None
    value = datetime.fromisoformat(text.replace('Z', '+00:00'))
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _split(table):
    schema, _, name = table.rpartition('.')
    return (schema or 'main'), name


def all_columns(db, table):
    """The names of all columns of a table, in table order. table: NAME or SCHEMA.NAME."""
    schema, name = _split(table)
    name = name.replace('"', '""')
    return [r[1] for r in db.execute(f'PRAGMA {schema}.table_info("{name}")')]


def content_columns(db, table):
    """The names of the columns of a table without the row time columns, in table order. ERROR_COLUMN is content: a
    copy of a row keeps it."""
    return [c for c in all_columns(db, table) if c not in TIME_COLUMNS]


def value_columns(db, table, values):
    """The columns of the values of one row that a call gives by position: content_columns, and without ERROR_COLUMN when the
    call gives one value less. A row that breaks no rule needs no value for this column."""
    columns = content_columns(db, table)
    return columns if len(values) == len(columns) else [c for c in columns if c != ERROR_COLUMN]


def digest_columns(db, table):
    """The columns of a table that a digest of its rows covers: content_columns, with ERROR_COLUMN only when a row holds a
    value there. A file keeps its digest when it gets the empty column."""
    return [c for c in content_columns(db, table) if c != ERROR_COLUMN
            or db.execute(f'SELECT 1 FROM {table} WHERE {c} IS NOT NULL LIMIT 1').fetchone()]


def shown_row(row):
    """A row of a reply. ERROR_COLUMN stands in it only with a value: the rules that the row breaks. An entry for annotations
    has no value: the damaged text can contain private fields."""
    row = dict(row)
    errors = row.pop(ERROR_COLUMN, None)
    if errors is not None:
        try:
            errors = [{**{k: v for k, v in entry.items() if k != 'value'}, 'value_withheld': True}
                      if entry.get('column') == 'annotations' else entry for entry in (
                          json.loads(errors) if isinstance(errors, str) else errors)]
        except (ValueError, TypeError, AttributeError):
            pass
        row[ERROR_COLUMN] = errors
    return row


def has_times(db, table):
    return set(TIME_COLUMNS) <= set(all_columns(db, table))


def time_tables(db, schema='main'):
    """The tables of a schema that take row time columns: each ordinary table. FTS5 index tables, their shadow
    tables, the tables of SQLite and HISTORY_TABLE stay out."""
    return [r[1] for r in db.execute(f'PRAGMA {schema}.table_list')
            if r[2] == 'table' and not r[1].startswith('sqlite_') and r[1] != HISTORY_TABLE]


def write(db, table, values=None, *, columns=None, rows=None, select=None, params=(), changes=None, where=None,
          delete=False, conflict=None, times=None):
    """Write rows into a table and set the row time columns. Return the cursor.

    Insert of one row: values (a sequence). columns: the column names of values; default: value_columns.
    Insert of many rows: rows (a sequence of sequences), with columns as for values.
    Insert of the result of a query: select (an SQL SELECT statement) and params; columns as for values, but the default
    holds ERROR_COLUMN: the query copies it.
    conflict: None, 'IGNORE' or 'REPLACE' (the conflict clause of the insert).
    Update: changes (a dictionary column -> value), where (SQL condition) and params (values of the condition).
    Delete: delete=True, where and params.
    times: (_created_at, _last_updated_at) of the written rows; default: the current UTC time in both columns.
    An update sets _last_updated_at to the second value of times. An insert sets both columns.

    In a table with ERROR_COLUMN, an insert of one row and an update write a row that breaks a rule with its reason. A
    reference to an absent record, an absent key and a repeated key stay an error.
    """
    present = all_columns(db, table)
    timed = set(TIME_COLUMNS) <= set(present)
    created, updated = times or (utc_now(),) * 2
    if delete:
        return db.execute(f'DELETE FROM {table}' + (f' WHERE {where}' if where else ''), tuple(params))
    if changes is not None:
        names = list(changes)
        values = [changes[c] for c in names]
        if timed and '_last_updated_at' not in changes:
            names.append('_last_updated_at')
            values.append(updated)
        if ERROR_COLUMN in present:
            from table_rules import change_rows
            return change_rows(db, table, dict(zip(names, values)), where, params)
        sql = f'UPDATE {table} SET ' + ','.join(f'{c}=?' for c in names)
        if where:
            sql += f' WHERE {where}'
        return db.execute(sql, values + list(params))
    if columns is None:
        columns = [c for c in present if c not in TIME_COLUMNS]
        if select is None and (values is None or len(values) != len(columns)):
            columns = [c for c in columns if c != ERROR_COLUMN]
    columns = list(columns)
    added = [c for c in TIME_COLUMNS if timed and c not in columns]
    stamp = {'_created_at': created, '_last_updated_at': updated}
    verb = 'INSERT' + (f' OR {conflict}' if conflict else '') + f' INTO {table}'
    target = f'{verb}({",".join(columns + added)})'
    if select is not None:
        tail = ''.join(',?' for _ in added)
        # The row time parameters come before the parameters of select in the SQL text.
        sql = f'{target} SELECT *{tail} FROM ({select})'
        return db.execute(sql, [stamp[c] for c in added] + list(params))
    marks = ','.join('?' for _ in columns + added)
    extra = [stamp[c] for c in added]
    if rows is not None:
        return db.executemany(f'{target} VALUES ({marks})', [list(r) + extra for r in rows])
    if len(values) != len(columns):
        raise ValueError(f'{table}: {len(values)} values for {len(columns)} columns')
    values = list(values) + extra
    try:
        cursor = db.execute(f'{target} VALUES ({marks})', values)
    except (sqlite3.IntegrityError, sqlite3.InterfaceError, sqlite3.ProgrammingError) as error:
        if ERROR_COLUMN not in present:
            raise
        from table_rules import insert_with_reason
        return insert_with_reason(db, table, verb, dict(zip(columns + added, values)), error)
    if ERROR_COLUMN in columns and getattr(db, 'row_errors', None) is not None:
        from table_rules import tell
        tell(db, table, dict(zip(columns + added, values)))
    return cursor


def add_time_columns(db, schema='main'):
    """Add the row time columns to each table of time_tables that has no row time column. The existing rows keep
    null in both columns. Return the names of the changed tables."""
    changed = []
    for table in time_tables(db, schema):
        # time_tables() names these tables for the programs that copy or merge a file.
        if table in TIME_COLUMN_EXCLUDED_TABLES:
            continue
        present = all_columns(db, f'{schema}.{table}')
        missing = [c for c in TIME_COLUMNS if c not in present]
        for column in missing:
            db.execute(f'ALTER TABLE {schema}.{table} ADD COLUMN {column} TEXT')
        if missing:
            changed.append(table)
    return changed


def main(argv=None):
    from collection_store import lock_option  # this module imports row_write
    from one_database import open_writer

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--db', type=Path, required=True, help='database file')
    sub = parser.add_subparsers(dest='action', required=True)
    sub.add_parser('add-time-columns', help='add the row time columns to each table without them')
    lock_option(parser)
    args = parser.parse_args(argv)
    if not args.db.is_file():
        raise ValueError(f'{args.db}: no such file')
    with open_writer(args.db, args.lock_seconds) as db:
        db.execute('BEGIN IMMEDIATE')
        changed = add_time_columns(db)
    print(json.dumps(dict(db=str(args.db), changed_tables=changed), indent=2))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, sqlite3.Error) as error:
        record_stop(error)
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        sys.exit(2)
