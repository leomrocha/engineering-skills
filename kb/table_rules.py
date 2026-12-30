"""Rules of the tables of a SQLite knowledge base, and the reason of a row that breaks one.

A row that breaks a rule of its table can enter with its reason: the column row_write.ERROR_COLUMN of the row names the
column of the broken rule. The text of each rule then has the form

  CHECK(coalesce(instr(check_errors,'"column": "status"'),0)>0 OR (RULE OF TODAY))

A NOT NULL of a column outside the key gets the same form. A rule of the complete table has the column name "". A rule on
the form of a JSON text stays as it is, because one damaged JSON text stops a query over all rows: the program leaves the
column of such a row empty and writes the damaged text into the reason.
"""
import json
import re
import sqlite3

from row_write import ERROR_COLUMN, all_columns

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


def error_text(entries):
    """The value of ERROR_COLUMN of a row. entries: (column, rule, value, reason) of each broken rule, and one for each empty
    column that needs a value. The column is '' for a rule of the complete table."""
    return json.dumps([dict(zip(('column', 'rule', 'value', 'reason'), entry, strict=True)) for entry in entries],
                      ensure_ascii=False)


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
    return f'CHECK({accepts(column)} OR "{column}" IS NOT NULL)'


def change_texts(db, texts):
    """Give tables of the main database another CREATE TABLE text. texts: table -> text. The step changes the declaration
    only (https://www.sqlite.org/lang_altertable.html, section 8): each row, index and view stays. An open transaction of the
    caller stays open."""
    if not texts:
        return
    info = lambda connection, table: connection.execute(f'PRAGMA main.table_info("{table}")').fetchall()
    expected = {}
    trial = sqlite3.connect(':memory:')         # a text with an error in the schema makes the complete file unreadable
    try:
        for table, text in texts.items():
            trial.execute(text)
            expected[table] = info(trial, table)
    finally:
        trial.close()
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


def add_error_column(db, tables):
    """Add ERROR_COLUMN to each of these tables without it, and let the rules of each table accept a row with a reason. The
    caller holds the transaction. Return the names of the changed tables."""
    texts = {}
    for table in tables:
        if ERROR_COLUMN not in all_columns(db, table):
            db.execute(f'ALTER TABLE main."{table}" ADD COLUMN {ERROR_COLUMN} TEXT')
        sql, = db.execute("SELECT sql FROM main.sqlite_schema WHERE type='table' AND name=?", (table,)).fetchone()
        text = with_reasons(sql, {row[1] for row in db.execute(f'PRAGMA main.table_info("{table}")') if row[5]})
        if text != sql:
            texts[table] = text
    change_texts(db, texts)
    return list(texts)
