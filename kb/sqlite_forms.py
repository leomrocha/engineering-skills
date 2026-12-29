"""Read the SQL of a SQLite knowledge base and give its PostgreSQL form.

parse_table reads a CREATE TABLE statement. layout gives the tables of a file and names each object without a server form.
translate changes one statement of the load path or of a reader. An SQL form without a rule raises sqlite3.NotSupportedError with its
text: no form changes its meaning without a message. The JSON functions, date() and typeof() of SQLite get the JSON operators, the dates
and the types of PostgreSQL in the statement itself.
"""
import re
import sqlite3

TOKEN = re.compile(r"""\s+|--[^\n]*|/\*.*?\*/|(?P<text>[xX]?'(?:[^']|'')*')|(?P<quoted>"(?:[^"]|"")*"|\[[^\]]*\]|`[^`]*`)|
    (?P<number>\d+(?:\.\d*)?(?:[eE][+-]?\d+)?|\.\d+)|(?P<name>[^\W\d][\w$]*)|(?P<mark>\?\d*|[:@$]\w+)|
    (?P<sign>\|\||<>|!=|<=|>=|==|<<|>>|->>|->|[-+*/%=<>(),.;~&|])""", re.X | re.S)
# Virtual tables that a program of kb/ computes from other tables.
DERIVED_INDEXES = ('statement_fts', 'resource_fts', 'discovery_fts')
CONSTRAINTS = ('constraint', 'primary', 'not', 'null', 'unique', 'check', 'default', 'collate', 'references', 'generated', 'as')
SAME_FUNCTIONS = {'count', 'min', 'max', 'sum', 'coalesce', 'nullif', 'length', 'octet_length', 'trim', 'ltrim', 'rtrim', 'lower', 'upper', 'substr', 'replace',
                  'abs', 'row_number'}
RENAMED = {'ifnull': 'coalesce', 'char': 'chr'}
# The functions of the readers that kb/postgres_search.py gives to the server. The caller names their schema.
READER_FUNCTIONS = ('normalized', 'number_test', 'same_value')
C = ' COLLATE "C"'
KEYWORDS = set('''select from where and or not in exists as on using join left inner outer cross natural group by order having limit offset union
    all except intersect values into set insert update delete with recursive distinct case when then else end is null between like glob escape
    over partition desc asc nulls first last conflict do nothing cast default true false rows range unbounded preceding current row replace
    ignore materialized lateral'''.split())
# Names of the columns that PostgreSQL gives to each table, and the length of a name on the server in bytes.
SYSTEM_COLUMNS = {'tableoid', 'xmin', 'cmin', 'xmax', 'cmax', 'ctid'}
NAME_BYTES = 63
CLAUSE_ENDS = {'limit', 'offset', 'union', 'except', 'intersect', 'returning'}


def refused(text):
    return sqlite3.NotSupportedError('the server has no form for this SQL: ' + ' '.join(text.split())[:300])


def tokens(sql):
    """[(kind, text)] without spaces and comments. A character outside the rules raises an error."""
    result, place = [], 0
    while place < len(sql):
        found = TOKEN.match(sql, place)
        if found is None:
            raise refused(sql)
        if found.lastgroup:
            result.append((found.lastgroup, found.group()))
        place = found.end()
    return result


def name_of(token):
    kind, text = token
    if kind == 'quoted':
        return text[1:-1].replace('""', '"') if text[0] == '"' else text[1:-1]
    return text


def low(row, place):
    return row[place][1].lower() if 0 <= place < len(row) and row[place][0] in ('name', 'sign') else ''


def closing(row, place):
    """The place of the parenthesis that closes the one at place."""
    depth = 0
    for index in range(place, len(row)):
        text = row[index][1] if row[index][0] == 'sign' else ''
        depth += (text == '(') - (text == ')')
        if not depth:
            return index
    raise refused(joined(row))


def split(row, sign=','):
    parts, depth = [[]], 0
    for token in row:
        text = token[1] if token[0] == 'sign' else ''
        depth += (text == '(') - (text == ')')
        if text == sign and not depth:
            parts.append([])
        else:
            parts[-1].append(token)
    return parts if parts != [[]] else []


def joined(row):
    return ' '.join(text for _, text in row)


def names_in(row):
    """The names of a column list in parentheses. A further word of an entry (COLLATE, ASC) stays out."""
    return [name_of(part[0]) for part in split(row)]


def script(text):
    """The statements of an SQL file, as SQLite stores them: one object each, without IF NOT EXISTS."""
    row, start, place, begins = [], 0, 0, False
    for found in TOKEN.finditer(text):
        if found.lastgroup is None:
            if place == start:
                start = place = found.end()
            else:
                place = found.end()
            continue
        place = found.end()
        word = found.group().lower()
        row.append(word)
        if word == 'begin' and 'trigger' in row[:3]:
            begins = True
        if word == ';' and (not begins or row[-2] == 'end'):
            yield stored_form(text[start:found.start()])
            row, start, begins = [], place, False
    if row:
        yield stored_form(text[start:])


def stored_form(text):
    return re.sub(r'(?i)^(CREATE\s+(?:(?:VIRTUAL|UNIQUE)\s+)?\w+)\s+IF\s+NOT\s+EXISTS\s+', r'\1 ', text.strip())


# Tables

def value_kind(declared):
    """The type of the server for a declared type of SQLite (https://www.sqlite.org/datatype3.html, section 3.1)."""
    text = declared.upper()
    if 'INT' in text:
        return 'bigint'
    if any(part in text for part in ('CHAR', 'CLOB', 'TEXT')):
        return 'text'
    if 'BLOB' in text or not text:
        return 'bytea'
    if any(part in text for part in ('REAL', 'FLOA', 'DOUB')):
        return 'double precision'
    return 'bigint'


def server_name(name):
    """The name as PostgreSQL stores it: the server cuts a longer name."""
    return name.encode()[:NAME_BYTES].decode(errors='ignore')


def name_fault(name, columns, tables):
    """The reason for which the server cannot hold a table with these names beside the tables, or None."""
    cut = [server_name(column) for column in columns]
    if server_name(name) in map(server_name, tables):
        return f'another table has the same first {NAME_BYTES} bytes of its name, and the server holds no more'
    if len(set(cut)) < len(cut):
        return f'two columns have the same first {NAME_BYTES} bytes of their name, and the server holds no more'
    taken = sorted(SYSTEM_COLUMNS & set(cut))
    return f"the server uses the column name {', '.join(taken)} for itself" if taken else None


def stored_kind(source, name, column):
    """The type of the server for the values of a column. SQLite keeps whole numbers, fractions and texts in a column with
    a declared type such as DECIMAL, NUMERIC or DATE (affinity NUMERIC), so the stored values give the type."""
    if column['kind'] != 'bigint' or 'INT' in column['declared'].upper():
        return column['kind']
    counts = dict(source.execute(f"SELECT typeof({lite(column['name'])}),count(*) FROM {lite(name)} GROUP BY 1").fetchall())
    if counts.get('text', 0) > counts.get('integer', 0) + counts.get('real', 0):
        return 'text'
    return 'double precision' if counts.get('real') else 'bigint'


def parse_table(sql):
    """The columns, keys, references and checks of a CREATE TABLE statement.

    columns: dicts with name, declared, kind, notnull, default (SQL text or None) and key (place in the primary key, from 1).
    references: (columns, table, columns of the table or None). checks: SQL texts. rowid: the table has a rowid."""
    row = tokens(sql)
    opened = next((place for place, token in enumerate(row) if token == ('sign', '(')), None)
    if low(row, 0) != 'create' or 'virtual' in (low(row, 1), low(row, 2)) or opened is None:
        raise refused(sql)
    end = closing(row, opened)
    table = dict(name=name_of(row[opened - 1]), sql=sql, columns=[], key=[], uniques=[], references=[], deletes={}, checks=[], copied_index=False,
                 rowid='rowid' not in [low(row, place) for place in range(end + 1, len(row))])
    for item in split(row[opened + 1:end]):
        first = low(item, 0)
        if first == 'constraint':
            item, first = item[2:], low(item, 2)
        if first in ('primary', 'unique', 'check', 'foreign') and (low(item, 1) in ('key', '(')):
            place = next(index for index, token in enumerate(item) if token == ('sign', '('))
            inner = item[place + 1:closing(item, place)]
            if first == 'primary':
                table['key'] = names_in(inner)
            elif first == 'unique':
                table['uniques'].append(names_in(inner))
            elif first == 'check':
                table['checks'].append(joined(inner))
            else:
                table['references'].append((names_in(inner), *_target(item, closing(item, place) + 2)))
                for number in range(len(item)):
                    _deletion(table, item, number)
            continue
        _column(table, item)
    for place, name in enumerate(table['key'], 1):
        next(column for column in table['columns'] if column['name'].lower() == name.lower())['key'] = place
    return table


def with_column(sql, text):
    """The CREATE TABLE statement with one more column after its last column, as ALTER TABLE ADD COLUMN writes it."""
    depth, comma = 0, None
    for found in TOKEN.finditer(sql):
        word = found.group().lower()
        if not word.strip() or word.startswith(('--', '/*')):
            continue
        if comma is not None and depth == 1 and word in ('constraint', 'primary', 'unique', 'check', 'foreign'):
            return sql[:comma] + ',' + text + sql[comma:]
        comma = found.start() if word == ',' and depth == 1 else None
        depth += (word == '(') - (word == ')')
        if word == ')' and not depth:
            return sql[:found.start()] + ',' + text + sql[found.start():]
    raise refused(sql)


def with_empty_values(sql, column):
    """The CREATE TABLE statement whose column takes an empty value and has no default value. The other words stay."""
    return re.sub(rf"\b({re.escape(column)}\s+\w+)\s+NOT\s+NULL(\s+DEFAULT\s+(?:'\w+'|\d+))?", r'\1', sql, count=1)


def _target(item, place):
    """(table, columns or None) of the words after REFERENCES."""
    if place + 1 < len(item) and item[place + 1] == ('sign', '('):
        return name_of(item[place]), names_in(item[place + 2:closing(item, place + 1)])
    return name_of(item[place]), None


def _deletion(table, item, place):
    """Keep the action of ON DELETE at place for the last reference: the server removes or empties the same dependent rows."""
    if (low(item, place), low(item, place + 1)) == ('on', 'delete'):
        action = {'cascade': 'CASCADE', 'set': 'SET ' + str(low(item, place + 3)).upper()}.get(low(item, place + 2))
        if action in ('CASCADE', 'SET NULL', 'SET DEFAULT'):
            table['deletes'][tuple(table['references'][-1][0])] = action


def _column(table, item):
    name, place, declared = name_of(item[0]), 1, []
    while place < len(item) and low(item, place) not in CONSTRAINTS:
        end = closing(item, place) + 1 if item[place][1] == '(' else place + 1
        declared += item[place:end]
        place = end
    column = dict(name=name, declared=''.join(text if text in '(),' else ' ' + text for _, text in declared).strip(), notnull=False,
                  default=None, key=0, whole=False)
    column['kind'] = value_kind(column['declared'])
    table['columns'].append(column)
    while place < len(item):
        word = low(item, place)
        if word == 'constraint':
            place += 2
        elif word == 'primary':
            table['key'], column['whole'] = [name], column['declared'].upper() == 'INTEGER'
            place += 2
        elif word == 'not':
            column['notnull'] = True
            place += 2
        elif word == 'unique':
            table['uniques'].append([name])
            place += 1
        elif word == 'collate':
            place += 2
        elif word == 'check':
            end = closing(item, place + 1)
            table['checks'].append(joined(item[place + 2:end]))
            place = end + 1
        elif word == 'default':
            end = closing(item, place + 1) + 1 if item[place + 1][1] == '(' else place + 2 + (item[place + 1][1] in '+-')
            column['default'] = joined(item[place + 1:end])
            place = end
        elif word == 'references':
            parent, columns = _target(item, place + 1)
            table['references'].append(([name], parent, columns))
            place += 2 if columns is None else 1 + closing(item, place + 2) - place
        elif word in ('generated', 'as'):
            raise refused(f'{table["name"]}.{name}: a generated column')
        else:       # NULL, AUTOINCREMENT, ASC, ON CONFLICT and DEFERRABLE change no stored value
            _deletion(table, item, place)
            place += 1


def parse_index(sql):
    """(name, table, unique, column tokens, condition tokens or None) of a CREATE INDEX statement."""
    row = tokens(sql)
    unique = low(row, 1) == 'unique'
    place = 2 + unique
    opened = next(index for index, token in enumerate(row) if token == ('sign', '('))
    end = closing(row, opened)
    return name_of(row[place]), name_of(row[opened - 1]), unique, split(row[opened + 1:end]), row[end + 2:] if low(row, end + 1) == 'where' else None


def lite(name):
    """A quoted name. The two stores read the same form."""
    return '"' + name.replace('"', '""') + '"'


def table_columns(db, table):
    return [row[1] for row in db.execute('SELECT * FROM pragma_table_info(?)', (table,))]


def layout(source):
    """({table: parse_table}, [objects without a server form]) of an open SQLite file.

    An FTS5 table with its own text that no program computes is a record table: it gets the text columns of the index."""
    tables, left = {}, []
    objects = source.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY rowid").fetchall()
    virtual = [name for kind, name, _, sql in objects if kind == 'table' and re.match(r'(?i)CREATE\s+VIRTUAL', sql or '')]
    shadows = {name for kind, name, _, _ in objects for index in virtual if kind == 'table' and name.startswith(index + '_')
               and name[len(index) + 1:] in ('data', 'idx', 'content', 'docsize', 'config', 'node', 'parent', 'rowid')}
    for kind, name, owner, sql in objects:
        if kind == 'table':
            if name in shadows:
                continue
            if name.lower().startswith('sqlite_'):
                left.append(dict(name=name, kind='internal table', reason='SQLite writes this table for its own use'))
            elif name in virtual:
                words = re.sub(r'\s+', '', sql.lower())
                if name in DERIVED_INDEXES:
                    reason = 'a command of kb/ computes this index from the records; the server has kb_search_text'
                elif 'usingfts5(' not in words:
                    reason = 'the server has no form for this module of SQLite, and its content stays in the file only'
                elif 'content=' in words:
                    reason = 'the index holds no text of its own'
                else:
                    columns = [dict(name=column, declared='', kind='text', notnull=False, default=None, key=0, whole=False)
                               for column in table_columns(source, name)]
                    tables[name] = dict(name=name, sql=sql, columns=columns, key=[], uniques=[], references=[], deletes={}, checks=[], rowid=True,
                                        copied_index=True)
                    left.append(dict(name=name, kind='index', reason='the server holds the rows of this FTS5 table and not its word index'))
                    continue
                left.append(dict(name=name, kind='virtual table', reason=reason))
            else:
                try:
                    table = parse_table(sql)
                    if [column['name'] for column in table['columns']] != table_columns(source, name):
                        raise refused(sql)
                    if table['rowid'] and any(column['name'].lower() == 'rowid' for column in table['columns']):
                        raise refused(f'{name}: a column has the name rowid')
                    fault = name_fault(name, [column['name'] for column in table['columns']], tables)
                except (sqlite3.NotSupportedError, StopIteration) as error:
                    left.append(dict(name=name, kind='table', reason=str(error) or 'the statement of the table has an unknown form'))
                    continue
                if fault:
                    left.append(dict(name=name, kind='table', reason=fault))
                    continue
                for column in table['columns']:
                    column['kind'] = stored_kind(source, name, column)
                tables[name] = dict(table, name=name)
        elif kind in ('view', 'trigger'):
            left.append(dict(name=name, kind=kind, reason='the file keeps it, and an export writes it again; the server does not run it'))
    return tables, left


def resolve(tables):
    """Give each reference its target columns. Return the references and defaults without a server form."""
    left = []
    for table in tables.values():
        kept, kinds = [], {column['name'].lower(): column['kind'] for column in table['columns']}
        for columns, parent, targets in table['references']:
            other = next((value for name, value in tables.items() if name.lower() == parent.lower()), None)
            targets = targets or (other and other['key'])
            wanted = other and {column['name'].lower(): column['kind'] for column in other['columns']}
            unique = other and next((key for key in (other['key'], *other['uniques'])
                                     if key and [name.lower() for name in key] == [name.lower() for name in targets or ()]), None)
            if unique and [kinds.get(name.lower()) for name in columns] == [wanted.get(name.lower()) for name in targets]:
                kept.append((columns, other['name'], targets))
                other.setdefault('referenced', []).append(unique)
            else:
                left.append(dict(name=f"{table['name']}.{','.join(columns)}", kind='reference', reason=(
                    f'the table {parent} is absent, or it has no key with these columns and types')))
        table['references'] = kept
        for column in table['columns']:
            if column['default'] is not None and not re.fullmatch(r"'(?:[^']|'')*'|[-+]? ?[\d.]+|(?i:null)", column['default']):
                left.append(dict(name=f"{table['name']}.{column['name']}", kind='default', reason='the default value is no literal'))
    return left


# Statements

class Translation:
    """The state of one statement: the numbers of its marks, the date of as_of_date() and the views and columns that it can name."""

    def __init__(self, sql, views=None, columns=None, as_of=None, relations=None, kinds=None, temporary=(), functions=None):
        self.sql, self.views, self.columns, self.as_of, self.marks = sql, views or {}, columns or {}, as_of, 0
        self.relations, self.kinds, self.temporary, self.functions = relations or {}, kinds, temporary, functions or {}
        # PostgreSQL compares the collations of the two parts of a recursive query, so a text without a column needs one there.
        self.recursive = re.search(r'(?i)\brecursive\b', sql) is not None

    def mark(self, name):
        """The mark of a value. With a known type the mark names it: the server cannot derive each type from the statement."""
        kind = None if self.kinds is None else self.kinds.get(name)
        if kind == 'null':
            return 'NULL'
        text = f'%({name})s' + (f'::{kind}' if kind else '')
        return f'({text}{C})' if kind == 'text' and self.recursive else text

    def refuse(self):
        return refused(self.sql)

    def primary(self, row, place):
        """The converted literal, mark, name or parenthesis at place, and the next place."""
        if place >= len(row):
            raise self.refuse()
        end = place + 1
        if row[place][1] == '(':
            end = closing(row, place) + 1
        elif row[place][0] == 'name' and end < len(row) and row[end][1] == '(':
            end = closing(row, end) + 1
        return self.convert(row[place:end]), end

    def path(self, row):
        """The text array of a path literal of json_extract."""
        text = row[0][1][1:-1].replace("''", "'") if len(row) == 1 and row[0][0] == 'text' else ''
        parts = re.findall(r'\."([^"]+)"|\.(\w+)|\[(\d+)\]', text)
        if not text.startswith('$') or '$' + ''.join(found.group() for found in re.finditer(r'\."[^"]+"|\.\w+|\[\d+\]', text)) != text:
            raise self.refuse()
        return 'ARRAY[' + ','.join("'" + ''.join(part).replace("'", "''") + "'" for part in parts) + ']::text[]'

    def call(self, row, place, before):
        """The converted function call at place, and the next place."""
        name, end = row[place][1].lower(), closing(row, place + 1)
        inner = row[place + 2:end]
        values = split(inner)
        if name == 'as_of_date':
            if self.as_of is None:
                raise sqlite3.OperationalError('no such function: as_of_date')
            value = self.as_of[0]
            return 'NULL::text' if value is None else "'" + value.replace("'", "''") + "'::text", end + 1
        if name in JSON_FORMS:
            source = [low(row, index) for index in range(end + 2, closing(row, end + 2))] if low(row, end + 1) == 'from' and low(row, end + 2) == '(' else []
            self.sorted_values = 'distinct' in source and 'union' not in source or 'union' in source and 'all' not in source
            text = getattr(self, 'form_' + name)(values)
            if text is None:
                raise self.refuse()
            return text, end + 1
        if name in READER_FUNCTIONS and name in self.functions:
            return f'{self.functions[name]}({self.convert(inner)})', end + 1
        if name == 'date' and len(values) == 1:
            text = self.convert(inner)
            return (f"(CASE WHEN {text} ~ '^\\d{{4}}-\\d{{2}}-\\d{{2}}($|[ T])' AND pg_input_is_valid(left({text}, 10), 'date') THEN left({text}, 10) END)"), end + 1
        if name == 'typeof' and len(values) == 1:
            text = self.convert(inner)
            return (f"(CASE WHEN {text} IS NULL THEN 'null' ELSE CASE pg_typeof({text})::text WHEN 'bigint' THEN 'integer' WHEN 'integer' THEN 'integer' "
                    "WHEN 'double precision' THEN 'real' WHEN 'bytea' THEN 'blob' ELSE 'text' END END)"), end + 1
        if name == 'sum' and len(values) == 1 and self.compared(inner):
            return f'sum(({self.convert(inner)})::integer)', end + 1
        if name == 'group_concat' and len(values) <= 2:
            mark = self.convert(values[1]) if len(values) == 2 else "','"
            first = values[0]
            distinct = 'DISTINCT ' if low(first, 0) == 'distinct' else ''
            return f'string_agg({distinct}({self.convert(first[bool(distinct):])})::text, {mark})', end + 1
        if name == 'instr' and len(values) == 2:
            text = f'strpos({self.convert(values[0])}, {self.convert(values[1])})'
            after = low(row, end + 1)
            alone = before in ('', 'where', 'and', 'or', 'not', '(') and after in ('', 'and', 'or', ')')
            return (f'({text} > 0)' if alone else text), end + 1
        if name == 'substr' and self.kinds is not None:       # the places are integers of 4 bytes on the server
            return f"substr({self.convert(values[0])}, {', '.join(f'({self.convert(value)})::integer' for value in values[1:])})", end + 1
        if name in ('coalesce', 'ifnull') and len(values) == 2 and values[1] in ([('number', '0')], [('number', '1')]):
            if self.compared(values[0]):        # a condition is a number in SQLite and a boolean on the server
                return f"coalesce({self.convert(values[0])}, {'true' if values[1][0][1] == '1' else 'false'})", end + 1
        if name in ('min', 'max') and len(values) > 1:
            name = {'min': 'least', 'max': 'greatest'}[name]
        elif name in RENAMED:
            name = RENAMED[name]
        elif name not in SAME_FUNCTIONS:
            raise self.refuse()
        return f'{name}({self.convert(inner)})', end + 1

    @staticmethod
    def compared(row):
        """True when an expression is a condition: a number in SQLite and a boolean on the server."""
        depth = 0
        for kind, text in row:
            depth += (text == '(') - (text == ')')
            if kind == 'sign' and not depth and text in ('=', '==', '<>', '!=', '<', '<=', '>', '>='):
                return True
        return False

    # JSON. The type json keeps the text of an object, and jsonb gives its type and its length.

    def form_json(self, values):
        return f'({self.convert(values[0])})::json' if len(values) == 1 else None

    def form_json_valid(self, values):
        return f'({self.convert(values[0])} IS JSON)' if len(values) == 1 else None

    def part(self, values):
        """The JSON text of the first value, or of the part that a path names."""
        text = self.convert(values[0])
        return text if len(values) == 1 else f'(({text})::json #> {self.path(values[1])})::text' if len(values) == 2 else None

    def form_json_type(self, values):
        text = self.part(values)
        return text and (f"(CASE WHEN {text} IS JSON THEN CASE jsonb_typeof(({text})::jsonb) WHEN 'string' THEN 'text' WHEN 'number' THEN CASE WHEN {text} ~ '[.eE]' "
                         f"THEN 'real' ELSE 'integer' END WHEN 'boolean' THEN ({text})::jsonb::text ELSE jsonb_typeof(({text})::jsonb) END END)")

    def form_json_array_length(self, values):
        text = self.part(values)
        return text and f'(CASE WHEN {text} IS JSON ARRAY THEN jsonb_array_length(({text})::jsonb)::bigint WHEN {text} IS JSON THEN 0 END)'

    def form_json_extract(self, values):
        return f'(({self.convert(values[0])})::json #>> {self.path(values[1])}){C}' if len(values) == 2 else None

    def form_json_each(self, values):
        text = self.part(values)
        return text and (f"(SELECT (place - 1)::text{C} AS key, (item #>> '{{}}'){C} AS value FROM json_array_elements(CASE WHEN {text} IS JSON ARRAY THEN ({text})::json "
                         f"ELSE '[]' END) WITH ORDINALITY AS list(item, place) UNION ALL SELECT pair.key{C}, (pair.value #>> '{{}}'){C} FROM "
                         f"json_each(CASE WHEN {text} IS JSON OBJECT THEN ({text})::json ELSE '{{}}' END) AS pair)")

    def form_json_array(self, values):
        return f"array_to_json(ARRAY[{', '.join(map(self.convert, values))}]::text[])::text{C}"

    def form_json_group_array(self, values):
        if len(values) != 1:
            return None
        ordered = self.sorted_values
        text = self.convert(values[0])
        # SQLite gives the distinct values of UNION in their order.
        return f"coalesce(json_agg({text}{f' ORDER BY ({text})::text' if ordered else ''})::text, '[]'){C}"

    def form_json_quote(self, values):
        return f'to_json({self.convert(values[0])})::text{C}' if len(values) == 1 else None

    def form_json_object(self, values):
        if len(values) % 2:
            return None
        return f"json_build_object({', '.join(map(self.convert, values))})::text{C}"

    def form_json_insert(self, values):
        """A value at the end of a list. No reader uses another path."""
        if len(values) != 3 or values[1] != [('text', "'$[#]'")]:
            return None
        return f"replace((({self.convert(values[0])})::jsonb || to_jsonb({self.convert(values[2])}))::text, '\", \"', '\",\"'){C}"

    def form_json_remove(self, values):
        return f'(({self.convert(values[0])})::jsonb #- {self.path(values[1])})::text{C}' if len(values) == 2 else None

    def form_json_set(self, values):
        return (f'jsonb_set(({self.convert(values[0])})::jsonb, {self.path(values[1])}, ({self.convert(values[2])})::jsonb)::text{C}' if len(values) == 3 else None)

    sorted_values = False

    def view(self, name):
        """The query of a view of the file in the form of the server."""
        text = re.sub(r'(?is)^\s*CREATE\s+(?:TEMP\w*\s+)?VIEW\s+(?:IF\s+NOT\s+EXISTS\s+)?\S+\s+AS\s+', '', self.views[name])
        other = Translation(text, {key: value for key, value in self.views.items() if key != name}, self.columns, self.as_of, self.relations,
                            temporary=self.temporary, functions=self.functions)
        return other.convert(self.single_names(tokens(text)))

    def single_names(self, row):
        """The tokens of a view that gives each column name once. SQLite gives a second column with one name another name, and PostgreSQL refuses the name."""
        end = next((place for place in range(len(row)) if low(row, place) == 'from'), 0)
        parts = split(row[1:end]) if low(row, 0) == 'select' else []
        given = {name_of(part[-1]) for part in parts if part and part[-1][1] != '*'}
        for number, part in enumerate(parts):
            if len(part) == 3 and part[1][1] == '.' and part[2][1] == '*':
                alias = low(part, 0)
                columns = next((self.columns.get(name_of(row[place - 1])) for place in range(end + 2, len(row)) if low(row, place) == alias and row[place - 1][0] == 'name'), None)
                if columns and given & set(columns):
                    parts[number] = [token for name in columns if name not in given for token in (('sign', ','), part[0], part[1], ('name', name))][1:]
                    return [row[0], *[token for one in parts for token in (('sign', ','), *one)][1:], *row[end:]]
        return row

    def table(self, row, place):
        """The converted table name after FROM, JOIN or a comma of FROM, and the next place."""
        schema = None
        if low(row, place + 1) == '.':
            schema = low(row, place)
            if schema not in ('main', 'temp'):
                raise self.refuse()
            place += 2
        name = name_of(row[place])
        if schema == 'temp':
            if name.lower() == 'sqlite_schema':
                known = [(other, 'table') for other in self.temporary] + [(other, 'view') for other in self.views if other not in self.columns]
                rows = ', '.join(f"('{kind}', '{other}', '{other}', NULL)" for other, kind in known) or 'NULL'
                text, name = (f'(SELECT * FROM (VALUES {rows}) AS s(type, name, tbl_name, sql))' if known else
                              "(SELECT NULL AS type, NULL AS name, NULL AS tbl_name, NULL AS sql WHERE false)"), 'sqlite_schema'
            elif name in self.temporary:
                text = f'pg_temp.{name}'
            else:
                raise self.refuse()
        elif name in self.relations and (schema != 'main' or name not in self.temporary):
            text = self.relations[name]
        elif name.lower() in ('sqlite_schema', 'sqlite_master'):
            text = "(SELECT kind AS type,name,table_name AS tbl_name,content AS sql FROM kb_origin WHERE kind IN ('table','index','view'))"
            name = 'sqlite_schema'
        elif name in self.views:
            text = f'({self.view(name)})'
        else:
            return row[place][1] if row[place][0] == 'name' else '"' + name.replace('"', '""') + '"', place + 1
        alias = low(row, place + 1) == 'as' or place + 1 < len(row) and row[place + 1][0] in ('name', 'quoted') and low(row, place + 1) not in KEYWORDS
        return text if alias else f'{text} AS {name}', place + 1

    def order(self, row):
        """The entries of ORDER BY. SQLite sorts NULL first, and PostgreSQL last."""
        return ', '.join(self.convert(part) + (' NULLS LAST' if low(part, len(part) - 1) == 'desc' else ' NULLS FIRST') for part in split(row))

    def convert(self, row):
        out, place, last = [], 0, ''
        while place < len(row):
            kind, text = row[place]
            word, after = low(row, place), low(row, place + 1)
            step = 1
            if kind == 'mark':
                if text[0] == '?':
                    self.marks = int(text[1:]) if text[1:] else self.marks + 1
                    text = self.mark(f'p{self.marks}')
                else:
                    text = self.mark(text[1:])
            elif kind == 'text':
                if text[0] in 'xX':
                    raise self.refuse()
                text = text.replace('%', '%%') + (C if self.recursive else '')
            elif kind == 'quoted':
                text = '"' + name_of(row[place]).replace('"', '""').replace('%', '%%') + '"'
            elif word == '(':
                end = closing(row, place)
                inner = self.convert(row[place + 1:end])
                truth = low(row, end - 1) == 'null' and low(row, end - 2) in ('is', 'not') and (last == '+' or low(row, end + 1) == '+')
                text, step = f"({inner}){'::integer' if truth else ''}", end + 1 - place
            elif word == '==':
                text = '='
            elif word == '%':
                text = '%%'
            elif word in ('->', '->>', '~', '&', '|', '<<', '>>', ';'):
                raise self.refuse()
            elif word == 'select' and (bare := self.ungrouped(row, place)):
                values, words = self.listed(row, place), []
                for part in values:
                    name = '.'.join(sign for _, sign in part if sign != '.')
                    words.append(f'min({name}) AS {name.rpartition(".")[2]}' if name in bare else self.convert(part))
                text, step = 'SELECT ' + ', '.join(words), sum(map(len, values)) + len(values)
            elif word in ('main', 'temp') and after == '.':
                if word == 'temp':
                    if low(row, place + 2) not in self.temporary:
                        raise self.refuse()
                    text, step = 'pg_temp.' + low(row, place + 2), 3
                else:
                    text, step = '', 2
            elif word in ('from', 'join') or word == 'cross' and after == 'join':
                step = 2 if word == 'cross' else 1
                if word == 'cross':         # CROSS JOIN with a condition keeps the order of the tables in SQLite only
                    ahead = [low(row, index) for index in range(place + 3, min(place + 5, len(row)))]
                    text = 'JOIN' if {'using', 'on'} & set(ahead) else 'CROSS JOIN'
                if place + step < len(row) and row[place + step][1] != '(':
                    found, place = (self.each if low(row, place + step) == 'json_each' else self.table)(row, place + step)
                    text, step = f'{text} {found}', 0
            elif word == ',' and after == 'json_each' and self.in_from(row, place):
                found, place = self.each(row, place + 1)
                text, step = ', ' + found, 0
            elif word == ',' and self.in_from(row, place) and place + 1 < len(row) and self.other_name(row, place + 1):
                found, place = self.table(row, place + 1)
                text, step = ', ' + found, 0
            elif word == 'select' and after == '*' and low(row, place + 2) == 'from' and row[place + 3][1] != '(':
                name = name_of(row[place + 5] if low(row, place + 4) == '.' else row[place + 3])
                if name not in self.views and name.lower() not in ('sqlite_schema', 'sqlite_master') and (name in self.columns or name not in self.defined()):
                    if name not in self.columns:
                        raise self.refuse()
                    text, step = 'SELECT ' + ','.join('"' + column.replace('"', '""') + '"' for column in self.columns[name]), 2
            elif word == 'using' and after == '(' and self.doubled(row, place):
                end = closing(row, place + 1)
                text, step = self.shared(self.joined_tables(row, place), names_in(row[place + 2:end])), end + 1 - place
            elif word == 'where' and place + 1 < len(row) and row[place + 1][0] == 'number' and low(row, place + 2) in ('', *CLAUSE_ENDS):
                text, step = 'WHERE ' + ('false' if row[place + 1][1] == '0' else 'true'), 2
            elif (word in ('and', 'or', 'on', 'not') and place + 1 < len(row) and row[place + 1] in (('number', '0'), ('number', '1'))
                  and low(row, place + 2) in ('', 'and', 'or', ')', 'then', 'group', 'order', *CLAUSE_ENDS)):
                text, step = f"{word.upper()} {'false' if row[place + 1][1] == '0' else 'true'}", 2
            elif word == 'limit' and after == '?' or word == 'limit' and place + 1 < len(row) and row[place + 1][0] == 'mark':
                value, end = self.primary(row, place + 1)       # -1 is no limit in SQLite, and PostgreSQL takes NULL for it
                text, step = f'LIMIT nullif({value}::bigint, -1)', end - place
            elif word == 'is':
                negated = after == 'not'
                following = low(row, place + 1 + negated)
                if following not in ('null', 'true', 'false'):
                    text, step = 'IS DISTINCT FROM' if negated else 'IS NOT DISTINCT FROM', 1 + negated
            elif word == 'glob' or word == 'not' and after == 'glob':
                end = place + 1 + (word == 'not')
                if end >= len(row) or row[end][0] != 'text':
                    raise self.refuse()
                text, step = f"{'!' if word == 'not' else ''}~ {glob_text(row[end][1])}", end + 1 - place
            elif word == 'collate' and after == 'nocase' and len(out) > 2 and out[-2] == '=':      # equal letters of ASCII in both cases
                first = len(out) - (5 if out[-4:-3] == ['.'] else 3)
                out[first:] = [f'lower({" ".join(out[first:-2])} {C.strip()})', '=', f'lower({out[-1]} {C.strip()})']
                text, step = '', 2
            elif word in ('match', 'regexp') and out:
                raise self.refuse()
            elif word == 'like':
                value, end = self.primary(row, place + 1)
                sign = "''"
                if low(row, end) == 'escape':
                    sign, end = row[end + 1][1], end + 2
                    if sign != "'\\'":
                        raise self.refuse()
                text, step = f"ILIKE {value} ESCAPE {sign}", end - place
            elif word == 'rowid' and [low(row, place + step) for step in range(1, 6)] == ['in', '(', 'select', 'value', 'from'] and low(row, place + 6) == 'json_each':
                end = closing(row, place + 2)       # a value of json_each is a text on the server
                text, step = f'rowid IN (SELECT value::bigint {self.convert(row[place + 5:end])})', end + 1 - place
            elif word == 'order' and after == 'by':
                end, depth = place + 2, 0
                while end < len(row) and (depth or low(row, end) not in CLAUSE_ENDS):
                    depth += (row[end][1] == '(') - (row[end][1] == ')')
                    end += 1
                text, step = 'ORDER BY ' + self.order(row[place + 2:end]), end - place
            elif word == 'insert' and after == 'or':
                raise self.refuse()     # convert_insert handles the first words of a statement
            elif kind == 'name' and after == '(' and word not in KEYWORDS and last not in ('into', 'table'):
                end = closing(row, place + 1)
                if low(row, end + 1) == 'as' and low(row, end + 2) in ('(', 'materialized'):       # the name of a WITH query with its columns
                    text = word
                else:
                    text, step = self.call(row, place, last)
                    step -= place
            out.append(text)
            place += step
            last = low(row, place - 1)
        return ' '.join(part for part in out if part)

    @staticmethod
    def listed(row, place):
        """The values between SELECT at place and its FROM."""
        end, depth = place + 1, 0
        while end < len(row) and (depth or low(row, end) not in ('from', ')', *CLAUSE_ENDS)):
            depth += (row[end][1] == '(') - (row[end][1] == ')')
            end += 1
        return split(row[place + 1:end])

    def ungrouped(self, row, place):
        """The columns of a SELECT that stand alone beside an aggregate and outside GROUP BY. SQLite takes the value of one row of the group.

        PostgreSQL refuses such a column. min() gives the value when the group holds one, as in the rule owl2rl:prp-spo2 of stored files."""
        values = self.listed(row, place)
        if not any(len(part) > 1 and low(part, 0) in ('count', 'sum', 'max', 'min') and part[1][1] == '(' for part in values):
            return ()
        end = place + sum(map(len, values)) + len(values)
        depth, group = 0, None
        while end < len(row) and depth >= 0 and (depth or low(row, end) not in CLAUSE_ENDS):
            if not depth and low(row, end) == 'group':
                group = end + 2
                break
            depth += (row[end][1] == '(') - (row[end][1] == ')')
            end += 1
        if group is None:
            return ()
        end = group
        while end < len(row) and (depth or low(row, end) not in (')', 'having', 'order', *CLAUSE_ENDS)):
            depth += (row[end][1] == '(') - (row[end][1] == ')')
            end += 1
        name = lambda part: '.'.join(word for _, word in part if word != '.')
        grouped = {name(part) for part in split(row[group:end])}
        if any(not all(kind in ('name', 'quoted') or word == '.' for kind, word in part) for part in split(row[group:end])):
            return ()       # a number or an expression can name a value of the list
        return {name(part) for part in values if len(part) in (1, 3) and all(kind in ('name', 'quoted') or word == '.' for kind, word in part)
                and low(part, 0) not in KEYWORDS} - grouped

    def other_name(self, row, place):
        """True when the name of a table in a list of FROM needs another form."""
        name = name_of(row[place])
        return name in self.views or name in self.relations or low(row, place) in ('main', 'temp') and low(row, place + 1) == '.'

    def defined(self):
        """The names of the WITH queries of the statement."""
        return re.findall(r'(?i)(?:\bwith\s+(?:recursive\s+)?|,\s*)(\w+)\s*(?:\([^()]*\)\s*)?as\s*(?:materialized\s*)?\(', self.sql)

    def each(self, row, place):
        """json_each in FROM: a query with the columns key and value, which can name the tables before it."""
        text, end = self.call(row, place, 'from')
        if low(row, end) == 'as':
            end += 1
        alias = 'json_each'
        if end < len(row) and row[end][0] in ('name', 'quoted') and low(row, end) not in KEYWORDS:
            alias, end = row[end][1], end + 1
        return f'LATERAL {text} AS {alias}', end

    @staticmethod
    def joined_tables(row, place):
        """(alias, table) of each named table between FROM and place."""
        start, depth = place, 0
        while start >= 0 and (depth or low(row, start) != 'from'):
            depth += (row[start][1] == ')') - (row[start][1] == '(')
            start -= 1
        found, index = [], start
        while index < place:
            if low(row, index) in ('from', 'join', ',') and row[index + 1][0] in ('name', 'quoted'):
                name = index + 1 + 2 * (low(row, index + 2) == '.')
                alias = name + 1 + (low(row, name + 1) == 'as')
                named = alias < place and row[alias][0] in ('name', 'quoted') and low(row, alias) not in KEYWORDS
                found.append((name_of(row[alias if named else name]), name_of(row[name])))
            index = closing(row, index) + 1 if row[index][1] == '(' else index + 1
        return found

    def doubled(self, row, place):
        """True when a column of USING stands in two earlier tables that no USING joined: the server refuses this name."""
        tables = self.joined_tables(row, place)[:-1]
        merged = [name for index in range(place) if low(row, index) == 'using' and low(row, index + 1) == '('
                  for name in names_in(row[index + 2:closing(row, index + 1)])]
        return any(sum(name in self.columns.get(table, ()) for _, table in tables) - merged.count(name) > 1
                   for name in names_in(row[place + 2:closing(row, place + 1)]))

    def shared(self, tables, names):
        """The ON condition of USING behind two or more tables: SQLite takes the column of the first table that has it."""
        parts = []
        for name in names:
            left = next((alias for alias, table in tables[:-1] if name in self.columns.get(table, ())), None)
            if left is None:
                raise self.refuse()
            parts.append(f'{left}.{name} = {tables[-1][0]}.{name}')
        return 'ON ' + ' AND '.join(parts)

    @staticmethod
    def in_from(row, place):
        """True when the comma at place separates two tables."""
        for index in range(place - 1, -1, -1):
            word = low(row, index)
            if word in ('select', 'where', 'by', 'set', 'on', 'values'):
                return False
            if word in ('from', 'join'):
                return True
        return False


def glob_text(literal):
    """The regular expression of a GLOB pattern, as an SQL literal."""
    pattern, out, place = literal[1:-1].replace("''", "'"), '', 0
    while place < len(pattern):
        sign, end = pattern[place], pattern.find(']', place + 2)
        if sign == '[' and end > 0:
            out += '[' + pattern[place + 1:end].replace('\\', '\\\\').replace('[', '\\[') + ']'
            place = end
        else:
            out += {'*': '.*', '?': '.'}.get(sign, re.escape(sign) if sign not in ' ' else sign)
        place += 1
    return "'" + f'^(?:{out})$'.replace("'", "''").replace('%', '%%') + "'"


JSON_FORMS = {name[5:] for name in vars(Translation) if name.startswith('form_')}


def translate(sql, views=None, columns=None, as_of=None, keys=None, *, relations=None, kinds=None, temporary=(), functions=None):
    """(PostgreSQL text with named marks, first word) of one statement.

    views: {name: CREATE VIEW text}. columns: {table: [column]}. keys: {table: [column of the primary key]}.
    as_of: (date or None,) for a connection with the function as_of_date(), or None.
    relations: {name: query or name on the server} for the tables of a reader. kinds: {name of a mark: type of its value}.
    temporary: the names of the temporary tables. functions: {function of READER_FUNCTIONS: its name on the server}."""
    row = tokens(sql)
    while row and row[-1] == ('sign', ';'):
        row.pop()
    word = low(row, 0)
    if word not in ('select', 'with', 'insert', 'update', 'delete'):
        raise refused(sql)
    state = Translation(sql, views, columns, as_of, relations, kinds, temporary, functions)
    if word != 'insert' or low(row, 1) != 'or':
        if word == 'insert' and low(row, 2) == 'main':
            row = row[:2] + row[4:]
        return state.convert(row), word
    action, row = low(row, 2), row[:1] + row[3:]
    if low(row, 2) == 'main':
        row = row[:2] + row[4:]
    table, text = name_of(row[2]), state.convert(row)
    if action == 'ignore':
        return text + ' ON CONFLICT DO NOTHING', word
    key, names = (keys or {}).get(table), (columns or {}).get(table)
    if action != 'replace' or not key or not names:
        raise refused(sql)
    quoted = lambda name: '"' + name.replace('"', '""') + '"'
    changes = ', '.join(f'{quoted(name)}=EXCLUDED.{quoted(name)}' for name in (*names, 'rowid') if name not in key)
    return f"{text} ON CONFLICT ({','.join(map(quoted, key))}) DO UPDATE SET {changes}", word


def check_text(text):
    """The condition of a CHECK in the form of the server, or None without a rule."""
    try:
        return Translation(text).convert(tokens(text)).replace('%%', '%')
    except (sqlite3.Error, IndexError):
        return None
