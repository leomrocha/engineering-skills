"""Rules of the tables of a SQLite knowledge base, and the reason of a row that breaks one.

A row that breaks a rule of its table can enter with its reason: the column row_write.ERROR_COLUMN of the row names the
column of the broken rule. The text of each rule then has the form

  CHECK(coalesce(instr(check_errors,'"column": "status"'),0)>0 OR (RULE OF TODAY))

A NOT NULL of a column outside the key gets the same form. A rule of the complete table has the column name "". A rule on
the form of a JSON text stays as it is, because one damaged JSON text stops a query over all rows: the program leaves the
column of such a row empty and writes the damaged text into the reason.

A new file has the column in each table. A file of an earlier version gets it with this command only:

  uv run python -B kb/table_rules.py --db FILE add-error-column
"""
from collections import Counter
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys

from database import UNSTORED, fitted, open_database, table_columns
from one_database import broken_references, finish, open_whole, plain
from row_write import ERROR_COLUMN, HISTORY_TABLE, TIME_COLUMN_EXCLUDED_TABLES, all_columns, time_tables

# The parts of a CREATE TABLE text. A text in quotes and a comment can contain each other part.
PARTS = re.compile(r"""(?P<text>'(?:[^']|'')*'|"(?:[^"]|"")*"|--[^\n]*|/\*.*?\*/)|\bCHECK\b|\bNOT\s+NULL\b|[(),]""", re.S | re.I)
COMMENT = re.compile(r'--[^\n]*|/\*.*?\*/', re.S)
# The first word of a declaration that belongs to the complete table and to no column.
TABLE_WORDS = frozenset({'CHECK', 'CONSTRAINT', 'FOREIGN', 'PRIMARY', 'UNIQUE'})


def _parts(text, start=0):
    """Each bracket, comma, CHECK and NOT NULL of the text with the count of the open brackets around it."""
    depth = 0
    for part in PARTS.finditer(text, start):
        if part['text']:
            continue
        depth -= part[0] == ')'
        yield part, depth
        depth += part[0] == '('


def close(text, start):
    """The position after the bracket that closes the one at start."""
    for part, depth in _parts(text, start):
        if part[0] == ')' and not depth:
            return part.end()
    raise ValueError('a bracket of the table text stays open: ' + text[start:start + 80])


def rules(text):
    """[(start, end, expression)] of each CHECK rule in the text."""
    found, end = [], 0
    for part, _ in _parts(text):
        if part[0].upper() == 'CHECK' and part.start() >= end:
            start = text.index('(', part.end())
            end = close(text, start)
            found.append((part.start(), end, text[start + 1:end - 1]))
    return found


def declarations(sql):
    """[(start, end, column)] of each declaration in a CREATE TABLE text. The column is '' for a rule of the complete table."""
    found, start = [], None
    for part, depth in _parts(sql):
        if part[0] == '(' and not depth:
            start = part.end()
        elif (part[0], depth) in ((',', 1), (')', 0)):
            name = re.match(r'\s*(?:"([^"]+)"|\[([^]]+)\]|(\w+))', COMMENT.sub(' ', sql[start:part.start()]))
            word = next(filter(None, name.groups()))
            found.append((start, part.start(), '' if name[3] and word.upper() in TABLE_WORDS else word))
            start = part.end()
            if part[0] == ')':
                break
    return found


def accepts(column):
    """The SQL condition that a row holds a reason for this column. It reads the text form of error_text."""
    entry = f'"column": {json.dumps(column, ensure_ascii=False)}'.replace("'", "''")
    return f"coalesce(instr({ERROR_COLUMN},'{entry}'),0)>0"


def _stored(value):
    """A value that JSON and each database can store."""
    if isinstance(value, str):
        return UNSTORED.sub('', value)
    if isinstance(value, dict):
        return {_stored(key): _stored(part) for key, part in value.items()}
    return [_stored(part) for part in value] if isinstance(value, list) else plain(value)


def error_text(entries):
    """The value of ERROR_COLUMN of a row. entries: (column, rule, value, reason) of each broken rule, and one for each empty
    column that needs a value. The column is '' for a rule of the complete table. An entry can also be a dictionary."""
    return json.dumps([_stored(entry if isinstance(entry, dict) else dict(zip(('column', 'rule', 'value', 'reason'), entry, strict=True)))
                       for entry in entries], ensure_ascii=False)


def entries_of(value):
    """The entries of a value of ERROR_COLUMN. A value in another form becomes the value of one entry."""
    found = value
    if isinstance(value, str):
        try:
            found = json.loads(value)
        except ValueError:
            pass
    found = [found] if isinstance(found, dict) else found
    if isinstance(found, list) and all(isinstance(entry, dict) for entry in found):
        return found
    return [] if value is None else [dict(column=ERROR_COLUMN, rule='a list of entries', value=value, reason='the value has another form')]


def column_of(rule):
    """The column that a rule with a reason names (accepts), or None for another rule or a rule of the complete table."""
    named = re.search(r'instr\(' + ERROR_COLUMN + r""", *'"column": "([^"]+)"'""", rule)
    return named and named[1]


def with_reasons(sql, keys):
    """The CREATE TABLE text whose rules also accept a row with a reason. keys: the columns of the primary key; their
    NOT NULL stays. A text in this form stays equal."""
    for start, end, column in reversed(declarations(sql)):
        text, accepted = sql[start:end], accepts(column)
        for first, last, rule in reversed(rules(text)):
            if 'json_valid' not in rule and accepted not in rule:
                text = f'{text[:first]}CHECK({accepted} OR ({rule})){text[last:]}'
        if column and column not in keys:
            for part, depth in reversed(list(_parts(text))):
                if not depth and part[0].upper().startswith('NOT'):
                    text = f'{text[:part.start()]}{needs_value(column)}{text[part.end():]}'
        sql = sql[:start] + text + sql[end:]
    return sql


def needs_value(column):
    """The rule that takes the place of NOT NULL."""
    return f'CHECK({accepts(column)} OR ("{column}" IS NOT NULL))'


def give_reasons(sql, columns, lines):
    """Write into each line the reason of each rule that it breaks. sql: the CREATE TABLE text. columns: its rows of
    database.table_columns, with ERROR_COLUMN. lines: the values of each row in the order of columns.

    SQLite evaluates the rules, one query for each rule. A reason that a line has stays. A damaged JSON text goes from its
    column into the reason. Return the count of each broken rule."""
    names, broken, counts = [column[1] for column in columns], {}, Counter()
    text = with_reasons(sql, {column[1] for column in columns if column[5]})
    with closing(open_database(':memory:')) as db:
        db.execute('CREATE TABLE line(' + ','.join(f'"{name}" {kind}' for _, name, kind, *_ in columns) + ')')
        db.executemany(f"INSERT INTO line VALUES({','.join('?' * len(names))})", lines)
        for start, end, column in declarations(text):
            added = accepts(column) + ' OR ('
            for *_, rule in rules(text[start:end]):
                rule = rule[len(added):-1] if rule.startswith(added) else rule
                for row, in db.execute(f'SELECT _rowid_ FROM line WHERE NOT ({rule})'):
                    broken.setdefault(row - 1, []).append((column, rule))
    place, needed = names.index(ERROR_COLUMN), {column[1] for column in columns if column[3] or column[5]}
    for number, found in broken.items():
        line = lines[number]
        entries = entries_of(line[place])
        given = {entry.get('column') for entry in entries}
        for column, rule in found:
            value = line[names.index(column)] if column else {
                name: part for name, part in zip(names, line) if re.search(rf'\b{re.escape(name)}\b', rule)}
            if 'json_valid' in rule:
                line[names.index(column)] = None
            if column not in given:
                entries.append(dict(column=column, rule=rule, value=value,
                                    reason='the record gives no value' if value is None else 'the value breaks the rule'))
            if value is not None:
                counts[f"{column or 'the row'} breaks the rule {rule}: the row goes in with this reason"] += 1
            elif column not in needed:          # database.fitted names the others
                counts[f'{column} has no value'] += 1
        line[place] = error_text(entries)
    return counts


def open_columns(errors, row):
    """The columns of a stored row that a later record can complete: each column that an entry of errors names. An entry for
    a rule of the complete table names its columns without a value. row: column -> stored value."""
    found = set()
    for entry in entries_of(errors):
        if entry.get('column'):
            found.add(entry['column'])
        elif isinstance(entry.get('value'), dict):
            found.update(name for name in entry['value'] if name in row and row[name] is None)
    return found


def _table(db, table):
    """(columns, CREATE TABLE text) of a table of the main database."""
    name = table.removeprefix('main.')
    sql, = db.execute("SELECT sql FROM main.sqlite_schema WHERE type='table' AND name=?", (name,)).fetchone()
    return table_columns(db, name), sql


def _is_rule(error):
    """True for the error of a rule of the table. An absent reference and a repeated key are no such error."""
    return str(error).startswith(('CHECK constraint', 'NOT NULL constraint'))


def tell(db, table, row):
    """Keep the entries of a written row in row_errors of the connection, for the reply of a load: (table, key of the row) ->
    entries. A later write of the same row takes the place of its entries. row: column -> value."""
    if getattr(db, 'row_errors', None) is not None:
        key = table, *(row.get(column[1]) for column in table_columns(db, table.removeprefix('main.')) if column[5])
        db.row_errors.pop(key, None)
        if row.get(ERROR_COLUMN) is not None:
            db.row_errors[key] = entries_of(row[ERROR_COLUMN])


def _name(text):
    """The name of a column that a statement holds with or without quotes."""
    return text[1:-1].replace('""', '"') if text.startswith('"') else text


def insert_with_reason(db, table, verb, row, error):
    """Insert the row again, with the reason of each rule that it breaks, after SQLite refused it with error. An error without a
    broken rule stays an error. verb: the words of the INSERT before the columns. row: column -> value. Return the cursor.

    A list or an object in a column goes in as JSON text, with a reason too."""
    row = {_name(name): value for name, value in row.items()}
    other = [name for name, value in row.items() if isinstance(value, (dict, list, tuple))]
    if not other and not _is_rule(error):
        raise error
    if other:
        row[ERROR_COLUMN] = error_text(entries_of(row.get(ERROR_COLUMN)) + [dict(
            column=name, rule='one text or one number', value=row[name], reason='the value is a list or an object') for name in other])
    columns, sql = _table(db, table)
    lines, _ = fitted([row], columns)
    give_reasons(sql, columns, lines)
    names = [column[1] for column in columns]
    cursor = db.execute(f'{verb}({",".join(map(quoted, names))}) VALUES ({",".join("?" * len(names))})', lines[0])
    tell(db, table, dict(zip(names, lines[0])))
    return cursor


def change_rows(db, table, changes, where, params):
    """Update rows of a table with ERROR_COLUMN. changes: column -> value. Return the cursor.

    The reasons of a changed row belong to its new values: the entry of a changed column and the entry of the complete row go
    out, and each rule that the row breaks gets its entry. A value of ERROR_COLUMN in changes takes the place of the entries."""
    condition = f' WHERE {where}' if where else ''
    if ERROR_COLUMN not in changes and not db.execute(
            f'SELECT 1 FROM {table} WHERE ({where or 1}) AND {ERROR_COLUMN} IS NOT NULL LIMIT 1', tuple(params)).fetchone():
        try:
            return db.execute(f'UPDATE {table} SET ' + ','.join(f'{name}=?' for name in changes) + condition,
                              [*changes.values(), *params])
        except sqlite3.IntegrityError as error:
            if not _is_rule(error):
                raise
    changes = {_name(name): value for name, value in changes.items()}
    columns, sql = _table(db, table)
    names, keys = [column[1] for column in columns], [column[1] for column in columns if column[5]]
    stored = [dict(zip(names, row)) for row in db.execute(
        f'SELECT {",".join(map(quoted, names))} FROM {table}{condition}', tuple(params)).fetchall()]
    lines = []
    for row in stored:
        if ERROR_COLUMN in changes:
            kept = entries_of(changes[ERROR_COLUMN])
        else:       # an entry stays when the change gives no value for its empty column
            kept = [entry for entry in entries_of(row[ERROR_COLUMN]) if (name := entry.get('column')) and (
                name not in changes or changes[name] is None and row[name] is None)]
        row = {**row, **changes, ERROR_COLUMN: error_text(kept) if kept else None}
        lines.append([row[name] for name in names])
    give_reasons(sql, columns, lines)
    written = list(dict.fromkeys([*changes, ERROR_COLUMN]))
    cursor = db.executemany(
        f'UPDATE {table} SET ' + ','.join(f'{quoted(name)}=?' for name in written) + ' WHERE ' + ' AND '.join(f'{quoted(key)} IS ?' for key in keys),
        [[line[names.index(name)] for name in written] + [row[key] for key in keys] for line, row in zip(lines, stored)])
    for line in lines:
        tell(db, table, dict(zip(names, line)))
    return cursor


def change_texts(db, texts):
    """Give tables of the main database another CREATE TABLE text. texts: table -> text. The step changes the declaration
    only (https://www.sqlite.org/lang_altertable.html, section 8): each row, index and view stays. An open transaction of the
    caller stays open."""
    if not texts:
        return
    info = lambda connection, table: connection.execute(f'PRAGMA main.table_info("{table}")').fetchall()
    expected = {}
    with closing(open_database(':memory:')) as trial:       # a text with an error makes the complete file unreadable
        for table, text in texts.items():
            trial.execute(text)
            expected[table] = info(trial, table)
    own = not db.in_transaction
    if own:
        db.execute('BEGIN IMMEDIATE')
    try:
        version = db.execute('PRAGMA main.schema_version').fetchone()[0]
        db.execute('PRAGMA writable_schema=ON')
        db.executemany("UPDATE main.sqlite_schema SET sql=? WHERE type='table' AND name=?",
                       [(text, table) for table, text in texts.items()])
        db.execute(f'PRAGMA main.schema_version={version + 1}')
        db.execute('PRAGMA writable_schema=RESET')
        for table, columns in expected.items():
            if [tuple(row) for row in info(db, table)] != columns:
                raise ValueError(f'the declaration of the table {table} did not change')
        if own:
            db.execute('COMMIT')
    except BaseException:
        if own and db.in_transaction:
            db.execute('ROLLBACK')
        db.execute('PRAGMA writable_schema=RESET')
        raise


def takes_reasons(table, sql):
    """True for a table that gets ERROR_COLUMN: each ordinary table without a fixed definition."""
    return table not in TIME_COLUMN_EXCLUDED_TABLES and table != HISTORY_TABLE and not re.match(r'\s*CREATE\s+VIRTUAL', sql, re.I)


def reason_tables(db):
    """The tables of a SQLite file that get ERROR_COLUMN."""
    return [table for table in time_tables(db) if table not in TIME_COLUMN_EXCLUDED_TABLES]


def add_error_column(db, tables):
    """Add ERROR_COLUMN to each of these tables without it, and let the rules of each table accept a row with a reason. The
    caller holds the transaction. Return the names of the changed tables."""
    texts, added = {}, []
    for table in tables:
        if ERROR_COLUMN not in all_columns(db, table):
            added.append(table)
            db.execute(f'ALTER TABLE main."{table}" ADD COLUMN {ERROR_COLUMN} TEXT')
        sql, = db.execute("SELECT sql FROM main.sqlite_schema WHERE type='table' AND name=?", (table,)).fetchone()
        text = with_reasons(sql, {row[1] for row in db.execute(f'PRAGMA main.table_info("{table}")') if row[5]})
        if text != sql:
            texts[table] = text
    change_texts(db, texts)
    return [table for table in tables if table in texts or table in added]


def cover_new_tables(db, new=False):
    """Give each further table of a file ERROR_COLUMN when a table of this file has it. Another file stays as it is.
    new: True for a file that the program makes now, so each table gets it. An open transaction of the caller stays open."""
    tables = reason_tables(db)
    lacking = [table for table in tables if ERROR_COLUMN not in all_columns(db, table)]
    if not lacking or len(lacking) == len(tables) and not new:
        return
    own = not db.in_transaction
    if own:
        db.execute('BEGIN IMMEDIATE')
    try:
        add_error_column(db, lacking)
        if own:
            db.commit()
    except BaseException:
        if own:
            db.rollback()
        raise


def row_digests(db, columns):
    """The SHA-256 of the rows of each table. columns: table -> the names of its columns."""
    found, factory = {}, db.text_factory
    db.text_factory = bytes         # also reads a text that is no valid UTF-8
    try:
        for table, names in columns.items():
            state = hashlib.sha256()
            for row in db.execute(f'SELECT {",".join(map(quoted, names))} FROM main.{quoted(table)} NOT INDEXED'):
                state.update(repr(tuple(row)).encode())
            found[table] = state.hexdigest()
    finally:
        db.text_factory = factory
    return found


def faults(db):
    """The count of each finding of quick_check: a damaged page, or a row that breaks a rule."""
    return Counter(text for text, in db.execute(f'PRAGMA main.quick_check({2 ** 31 - 1})'))


def quoted(name):
    return '"' + name.replace('"', '""') + '"'


def add_to_file(path, lock_seconds=None):
    """Give each table of the knowledge base file at path ERROR_COLUMN in one transaction, without a copy and without a rebuild.

    The command compares each row with the row before. A changed row, a further finding of quick_check or a further broken
    reference gives the earlier content back. A later load adds absent tables, and cover_new_tables gives them the column."""
    with closing(open_whole(path, lock_seconds=lock_seconds)) as db:
        if db.execute("SELECT 1 FROM sqlite_schema WHERE name='snapshot_export_seal'").fetchone():
            raise ValueError(f'{path} has a seal over the definition of its tables (snapshot_export_seal). An earlier program version '
                             'refuses this file with a further column, so the file stays as it is')
        references, earlier = broken_references(db), faults(db)
        tables = reason_tables(db)
        columns = {table: all_columns(db, table) for table in tables}
        rows = row_digests(db, columns)
        result = dict(changed_tables=add_error_column(db, tables), tables=len(tables))
        if changed := [table for table, digest in row_digests(db, columns).items() if digest != rows[table]]:
            raise ValueError(f'the rows of {", ".join(changed)} changed, so the file stays as it is')
        if added := faults(db) - earlier - Counter(['ok']):
            raise ValueError(f'quick_check finds {", ".join(added)}, so the file stays as it is')
        finish(db, path, None, result, '', references)
    return result


def main(argv=None):
    import argparse
    from collection_store import lock_option
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--db', type=Path, required=True, help='database file')
    commands = parser.add_subparsers(dest='action', required=True)
    commands.add_parser('add-error-column', help='add the column check_errors to each table, and let each rule accept a row with a reason')
    lock_option(parser)
    args = parser.parse_args(argv)
    if not args.db.is_file():
        raise ValueError(f'{args.db}: no such file')
    result = add_to_file(args.db, args.lock_seconds)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result['written'] else 2


if __name__ == '__main__':
    from checks import record_stop
    try:
        sys.exit(main())
    except (OSError, ValueError, sqlite3.Error) as error:
        record_stop(error)
        print(json.dumps({'error': str(error)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
