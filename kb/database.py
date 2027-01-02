"""The one place for the databases of kb/ and harness/. open_database opens a SQLite file. SqliteDatabase and PostgresDatabase
(kb/postgres_database.py) give the same operations on a knowledge base: write, search, list the knowledge bases, and call a tool of the knowledge server.

The file .engineering-skills/storage.json of a project names main (the database of each write), read (the databases of a read)
and profile (the PostgreSQL server). Without this file SQLite alone answers.

Commands (one JSON object on stdout; kb/RESOURCES.md, section "Keep a knowledge base in PostgreSQL"):
  write    insert the rows of a JSON file into one table of the main database
  migrate  copy the tables of the SQLite file into PostgreSQL. The SQLite file stays as it is
  export   write a new SQLite file from the tables in PostgreSQL
"""
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import sys

DATABASES = ('sqlite', 'postgresql')
WARNING = 'WARNING: 2 databases active. Expect duplicates. Migrate to one.'
# The tools of the knowledge server that read each database, with their operation. Each other tool reads SQLite.
SHARED = dict(search_kbs='search', list_kbs='inventory', **dict.fromkeys((
    'statements', 'passages', 'facts', 'meanings', 'statement_source', 'passage_source', 'fact_record', 'media_record', 'discovery_record',
    'discover', 'get', 'select', 'evaluate', 'source', 'find_rules', 'impact'), 'call'))
ROWS = dict(search='matches', inventory='aliases', call='result')
UNSTORED = re.compile('[\0\ud800-\udfff]')      # PostgreSQL stores no text with one of these characters


def open_database(place, mode='rwc', *, wait=None, flags='', **options):
    """A connection to the database at place: the path of a file, ':memory:', or '' for a temporary database.

    mode: ro reads, rw also writes, and rwc also creates an absent file. wait: the seconds for the lock of another program.
    flags: further words of the SQLite address, for example '&immutable=1' for a file that no program changes. options: factory,
    isolation_level and check_same_thread."""
    if wait is not None:
        options['timeout'] = wait
    if str(place) in (':memory:', ''):
        return sqlite3.connect(str(place), **options)
    return sqlite3.connect(Path(place).absolute().as_uri() + f'?mode={mode}{flags}', uri=True, **options)


def _cause(error):
    """The text of an error for a user. The text of a KeyError alone is a name without a meaning."""
    return str(error) if isinstance(error, (OSError, ValueError)) else f'{type(error).__name__}: {error}'


def storage_settings(project):
    """The values main, read and profile of a project, or None without the file storage.json."""
    try:
        found = json.loads((Path(project) / '.engineering-skills/storage.json').read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None
    except (ValueError, RecursionError):
        raise ValueError('storage.json holds no valid JSON') from None
    main = found.get('main', 'sqlite') if isinstance(found, dict) else None
    read, profile = (found.get('read', [main]), found.get('profile')) if main in DATABASES else (None, None)
    if not isinstance(read, list) or not read or any(name not in DATABASES for name in read) or (
            'postgresql' in (main, *read) and not isinstance(profile, str)):
        raise ValueError('storage.json needs main (sqlite or postgresql), read (a list with one or both) and, for postgresql, profile '
                         '(a name of the user file postgresql.json)')
    return dict(main=main, read=[name for name in DATABASES if name in read], profile=profile)


def this_project():
    """The project of the working directory, as the knowledge server finds it."""
    import checks       # it puts the folder of harness/ on the path
    from harness.state import project_root
    try:
        return project_root()
    except Exception as error:
        raise ValueError(f'.engineering-skills/binding.json of this project has an error: {_cause(error)}') from error


def storage_warning(project):
    """The warning about two active databases for the start of a session and for the status, or an empty text."""
    try:
        found = storage_settings(project)
    except Exception as error:
        return f'WARNING: {_cause(error)}. SQLite alone answers.'
    return WARNING if found and len({found['main'], *found['read']}) > 1 else ''


def warn_sqlite_write(path):
    """The warning of a load program: it has its own SQLite statements and writes into the file, whatever main names.

    An error in the files of the project stops no write: the program then gives no warning."""
    from checks import check_warning
    try:
        found = storage_settings(this_project())
    except Exception:
        return
    check_warning(not found or found['main'] == 'sqlite', f'this program writes into the SQLite file {path}, and main of storage.json is postgresql')


def table_columns(db, table):
    """The rows (number, name, type, not null, default, key) of PRAGMA table_info. A table without a key gets its rowid as the key."""
    rows = [tuple(row) for row in db.execute('SELECT * FROM pragma_table_info(?)', (table,))]
    if not rows:
        raise ValueError(f'the knowledge base has no table {table}')
    return rows if any(row[5] for row in rows) else [(-1, 'rowid', 'INTEGER', 0, None, 1), *rows]


def fitted(rows, columns):
    """The values of each row in the order of columns, and a count of what the rows lack. An absent value stays absent."""
    from row_write import ERROR_COLUMN, TIME_COLUMNS, utc_now
    from table_rules import entries_of, error_text
    with closing(open_database(':memory:')) as db:
        absent = {name: db.execute(f'SELECT {default}').fetchone()[0] for _, name, _, _, default, _ in columns if default is not None}
    absent |= dict.fromkeys(TIME_COLUMNS, utc_now())
    names, lines, lacks = {column[1] for column in columns}, [], Counter()
    for row in rows:
        lacks.update(f'the table has no column {name}: the row goes in without this value' for name in row.keys() - names)
        line = []
        for _, name, _, needed, _, key in columns:
            value = row[name] if name in row else absent.get(name)
            if value is None and (needed or key) and name != 'rowid':
                lacks[f'{name} has no value'] += 1
            if name == ERROR_COLUMN and value is not None:
                value = error_text(entries_of(value))
            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False)
            if isinstance(value, str) and UNSTORED.search(value):
                value = UNSTORED.sub('', value)
                lacks[f'{name} held a NUL character or half of a character pair, and the stored text is without it'] += 1
            line.append(value)
        lines.append(line)
    return lines, lacks


class SqliteDatabase:
    """The SQLite part. call(tool, args) is a call of the knowledge server that reads the files. path is the file of a write."""

    name = 'sqlite'

    def __init__(self, call=None, path=None):
        self.call, self.path = call, path

    def search(self, tool, args):
        return self.call(tool, args)

    inventory = search

    def write(self, alias, table, rows):
        from one_database import open_whole
        with closing(open_whole(self.path, foreign_keys=True)) as db:
            result = self.insert(db, table, rows)
            db.end_whole()
        return result

    @staticmethod
    def insert(db, table, rows):
        """Insert the rows. A row whose key exists stays as it is. A row that breaks a rule goes in with its reason when the
        table has the column row_write.ERROR_COLUMN. Without this column, an absent value of a NOT NULL column gets an empty text.

        refused names each other row that the file does not take, with its key and the reason: a CHECK without a reason, a
        reference to an absent record, or a value that another record has and that the file permits one time."""
        from row_write import ERROR_COLUMN, write
        from table_rules import give_reasons
        columns = table_columns(db, table)
        lines, lacks = fitted(rows, columns)
        if any(column[1] == ERROR_COLUMN for column in columns):
            sql, = db.execute("SELECT sql FROM sqlite_schema WHERE type='table' AND name=?", (table,)).fetchone()
            lacks += give_reasons(sql, columns, lines)
        keys = [(place, column[1]) for place, column in enumerate(columns) if column[5]]
        stored = f'SELECT 1 FROM "{table}" WHERE ' + ' AND '.join(f'"{name}" IS ?' for _, name in keys)
        kept, refused = 0, []
        for place, line in enumerate(lines):
            try:
                write(db, table, ['' if value is None and column[3] else value for value, column in zip(line, columns)],
                      columns=[column[1] for column in columns])
            except sqlite3.IntegrityError as error:
                if db.execute(stored, [line[number] for number, _ in keys]).fetchone():
                    kept += 1
                else:
                    refused.append(dict(row=place, key={name: line[number] for number, name in keys}, reason=str(error)))
        return dict(written=len(lines) - kept - len(refused), kept=kept, refused=refused, lacks=lacks)


def reads_server_alone(project):
    try:
        chosen = storage_settings(project)
    except Exception:       # SQLite alone answers then, as in answer
        return False
    return chosen is not None and 'sqlite' not in chosen['read']


def server_only(project):
    """The PostgreSQL part of a project that reads PostgreSQL alone, or None."""
    if not reads_server_alone(project):
        return None
    from postgres_database import PostgresDatabase
    return PostgresDatabase(storage_settings(project)['profile'])


def answer(project, tool, args, call, permitted):
    """The reply of one call of the knowledge server. call(tool, args) reads the SQLite files.

    Each database of read gives its rows, one after the other, and each row names its database. A record that two databases hold
    stands there two times. databases names each database with its count, or with the reason why it gives no row."""
    try:
        chosen = storage_settings(project)
    except Exception as error:
        return marked(call(tool, args), [_state('sqlite'), _state('postgresql', 'unavailable', reason=_cause(error))])
    if chosen is None or 'postgresql' not in chosen['read']:
        return call(tool, args)
    if tool not in SHARED or args.get('access') not in (None, 'local'):
        return marked(call(tool, args), [_state('sqlite'), _state('postgresql', 'not read', reason='this call reads SQLite only')])
    permitted()
    replies, states, faults, snapshots = [], [], [], str(args.get('snapshot') or '').split(':')
    for place, name in enumerate(chosen['read']):
        given = dict(args, snapshot=snapshots[place]) if 1 < len(snapshots) == len(chosen['read']) else args
        try:
            if name == 'sqlite':
                part = SqliteDatabase(call)
            else:
                from postgres_database import PostgresDatabase
                part = PostgresDatabase(chosen['profile'])
            reply = getattr(part, SHARED[tool])(tool, given)
        except Exception as error:       # the other database still answers
            faults.append(error)
            states.append(_state(name, 'no result', reason=_cause(error)))
            continue
        page = reply.get('page') or reply.get('search') or {} if isinstance(reply, dict) else {}
        coverage = {key: page[key] for key in ('total', 'next_offset') if page.get(key) is not None}
        if name == 'postgresql' and tool in ('facts', 'meanings'):
            coverage['time_limit_scope'] = (
                'The list time limit applies between batches of row details. '
                'The PostgreSQL profile setting statement_seconds limits each SQL statement.'
            )
        states.append(_state(name, **coverage))
        replies.append((name, reply))
    if not replies:
        raise faults[0]
    return joined(replies, states, ROWS[SHARED[tool]])


def _state(name, outcome='complete', **more):
    return dict(database=name, outcome=outcome, **more)


def marked(reply, states):
    if isinstance(reply, dict):
        reply['databases'] = states
    return reply


def joined(replies, states, key):
    """One reply with the rows of each reply. The other keys come from the first reply, and each page starts at the same offset."""
    first = replies[0][1]
    rows = [dict(row, database=name) for name, reply in replies for body in [reply if isinstance(reply, list) else reply[key]]
            for row in (body if isinstance(body, list) else [body])]
    if isinstance(first, list):         # list_kbs with full detail
        return rows + [dict(kb=state['database'], tools=[], error=state['reason']) for state in states if 'reason' in state]
    if not isinstance(first[key], list):        # an exact read
        return marked(dict(first, **{key: rows[0]}, **({'further_results': rows[1:]} if rows[1:] else {})), states)
    pages = [reply.get('page') for _, reply in replies]
    if None in pages:       # discover gives the totals of its steps in the key search
        return marked(dict(first, **{key: rows}), states)
    following = [page['next_offset'] for page in pages if page.get('next_offset') is not None]
    page = dict(pages[0], has_more=any(page['has_more'] for page in pages), next_offset=min(following, default=None))
    if len(pages) == len(states) > 1 and all(page.get('snapshot') for page in pages):       # answer gives each database its own part back
        page['snapshot'] = ':'.join(page['snapshot'] for page in pages)
    if all('total' in page for page in pages):
        page['total'] = sum(page['total'] for page in pages)
    if 'outcome' in first and any('reason' in state for state in states):
        first = dict(first, outcome='incomplete')
    return marked(dict(first, **{key: rows}, page=page), states)


def knowledge_file(project, alias, config, data_root):
    """The SQLite file of an alias, from the catalogue that the knowledge server reads with these options."""
    from mcp_catalog import catalog_metadata, launch_paths
    path = catalog_metadata(*launch_paths(config, data_root), project=project, compact=True)[1].get(alias)
    if path is None or not path.is_file():
        raise ValueError(f'this project has no SQLite file for the knowledge base {alias}')
    return path


def run(args):
    project = this_project()
    chosen = storage_settings(project) or dict(main='sqlite', profile=None)
    server = None
    if args.action != 'write' or chosen['main'] == 'postgresql':
        if chosen['profile'] is None:
            raise ValueError('this command needs .engineering-skills/storage.json with the key profile')
        from postgres_database import PostgresDatabase
        server = PostgresDatabase(chosen['profile'])
    if args.action == 'migrate':
        return dict(database='postgresql', kb=args.kb, **server.migrate(args.kb, knowledge_file(project, args.kb, args.config, args.data_root)))
    if args.action == 'export':
        return dict(database='sqlite', kb=args.kb, file=str(args.to), **server.export(args.kb, args.to))
    rows = json.loads(args.file.read_text(encoding='utf-8'))
    rows = rows if isinstance(rows, list) else [rows]
    if not all(isinstance(row, dict) for row in rows):
        raise ValueError(f'{args.file} must hold one JSON object for each row')
    part = server or SqliteDatabase(path=knowledge_file(project, args.kb, args.config, args.data_root))
    return dict(database=part.name, kb=args.kb, table=args.table, **part.write(args.kb, args.table, rows))


def main(argv=None):
    import argparse
    from checks import check_warning, record_stop
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='action', required=True)
    for name, text in (('write', 'insert rows into the main database'), ('migrate', 'copy the SQLite file into PostgreSQL'),
                       ('export', 'write a new SQLite file from PostgreSQL')):
        command = commands.add_parser(name, help=text)
        command.add_argument('--kb', required=True, metavar='ALIAS', help='an alias of list_kbs')
        command.add_argument('--config', type=Path, metavar='FILE', help='the catalogue of further aliases, as for kb/resources.py mcp')
        command.add_argument('--data-root', type=Path, metavar='DIR', help='the checkout with the files, as for kb/resources.py mcp')
    commands.choices['write'].add_argument('--table', required=True, metavar='NAME', help='the table that gets the rows')
    commands.choices['write'].add_argument('file', type=Path, metavar='FILE.json', help='one JSON object, or a list with one object for each row')
    commands.choices['export'].add_argument('--to', required=True, type=Path, metavar='FILE', help='the new file; an existing file stops the command')
    try:
        reply = run(parser.parse_args(argv))
    except (OSError, ValueError, sqlite3.Error) as error:
        record_stop(error)
        print(json.dumps({'error': str(error)}, ensure_ascii=False), file=sys.stderr)
        return 2
    lacks = reply.pop('lacks') + Counter(f"{row.get('table', reply.get('table'))}: a row stays outside the file, because {row['reason']}" for row in reply['refused'])
    reply['warnings'] = [f"{count} {'row' if count == 1 else 'rows'}: {reason}" for reason, count in sorted(lacks.items())]
    for warning in reply['warnings']:
        check_warning(False, warning)
    print(json.dumps(reply, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
