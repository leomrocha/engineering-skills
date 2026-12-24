"""Command update-kbs: add the new package rows to a knowledge base database of the user.

Terms:
  user database: a knowledge base database of the user, for example the database file of a knowledge
    base in the runtime folder of a project.
  package database: the database file with the same path in a new package.
  installed_at: the UTC time of the install of the user database (key installed_at of the binding file
    .engineering-skills/binding.json).
  row times: the columns _created_at and _last_updated_at of each table (kb/row_write.py). A null _created_at of a
    package row counts as a time before every install. The discovery tables have no row times: a package row without
    a user row enters the user database, and a user row with another content stays and is listed as a conflict. A null _last_updated_at of a user row means that the user
    database holds no row time for the row: the tools before the row time columns wrote no row time.

For each table of the package database, update-kbs compares each package row with the user row with the same
primary key:
  1. A package row without a user row, with _created_at after installed_at: update-kbs adds the row.
  2. A package row without a user row, with _created_at before installed_at: the user deleted the row.
     update-kbs does not add the row back.
  3. A user row with _last_updated_at before installed_at (the user did not change the row since the install):
     update-kbs writes the content and the row times of the package row into the user row.
  4. A user row with _last_updated_at at or after installed_at (the user changed the row since the install):
     update-kbs keeps the user row. A user row with another content than the package row is a conflict, and the
     result lists it.
  5. A user row with a null _last_updated_at and another content than the package row: update-kbs cannot tell a
     user change from a package change. update-kbs keeps the user row, and the result lists it as a conflict.
The merge deletes no row. A package table that the user database does not hold: update-kbs creates it. A package
column that a user table does not hold: update-kbs adds it. A package index or view that the user database does not
hold: update-kbs creates it after the tables and the columns.

Ontology layer of an earlier package: a user table kb_meaning with the column definition_status, without the column
definition_mark, or with a column definition_mark without a foreign key (ontology.marks_upgrade_needed) gets the
current layer after the merge (ontology.create): the column definition_status goes, the column definition_mark gets
its foreign key to kb_entity, and each meaning with the definition '' gets the mark of the case definition_missing or
a kb_vocabulary_gap row (kb/marks.py). The step deletes no meaning. The result key marks_upgrade is true when the step
ran. ontology.create runs every step of ontology.upgrade. Two of these steps can delete rows of an earlier layer:
drop_removed_tables drops the tables that left the layer. upgrade_decisions moves the form decisions to their new key.
It deletes each lexical form of a decision that no meaning uses, and each occurrence without a meaning of such a form.
hist_record_withdrawal keeps each row of a dropped table and each deleted occurrence. A deleted lexical form gets no
copy: the form decision keeps its written form, its normalized form and its language.

Next install time (next_installed_at): the result gives the next whole UTC second after the merge. update-kbs sets
_last_updated_at of each user row that the user changed since the install to this time. The caller writes it as
installed_at of the binding file. The next update-kbs then reads these rows as changed rows, and reads the rows of
this merge as rows of the install.

Commands (one value of --db, --package-db and --output for each database, in the same order):
  update_kbs.py --db USER_DB --package-db PACKAGE_DB --installed-at TIME [--output TARGET_DB]
--output: write the merged database to a new file and keep USER_DB. Without --output, update-kbs writes into
USER_DB.
"""
import argparse
from contextlib import closing
from datetime import timedelta
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from row_write import (TIME_COLUMNS, TIME_FORMAT, add_time_columns, all_columns, content_columns, has_times,  # noqa: E402
                       parse_time, time_tables, utc_now, write)

PACKAGE = 'package'


def next_second(text):
    """The next whole UTC second after the time text, in the form of the row time columns."""
    value = parse_time(text).replace(microsecond=0) + timedelta(seconds=1)
    return value.strftime(TIME_FORMAT)


def binding_time(text):
    """A row time in the form of the binding key installed_at (YYYY-MM-DDTHH:MM:SSZ)."""
    return parse_time(text).strftime('%Y-%m-%dT%H:%M:%SZ')


def _key_columns(db, table):
    """The primary key columns of a table of the package database; all content columns for a table without a
    primary key."""
    info = sorted((r for r in db.execute(f'PRAGMA {PACKAGE}.table_info({table})') if r[5]), key=lambda r: r[5])
    return [r[1] for r in info] or content_columns(db, f'{PACKAGE}.{table}')


def _sync_schema(db, schema=PACKAGE):
    """Create each table, view and index of the attached database schema (default: the package database) that the
    user database does not hold, and add each column of that schema that a user table does not hold. Return the
    created objects and the added columns. kb/merge_kbs.py uses this function for the from database."""
    created, columns = [], []
    present = {r[0] for r in db.execute('SELECT name FROM main.sqlite_schema')}
    shadow = {r[1] for r in db.execute(f'PRAGMA {schema}.table_list') if r[2] == 'shadow'}
    order = {'table': 0, 'index': 1, 'view': 2}
    objects = db.execute(f"SELECT type,name,sql FROM {schema}.sqlite_schema WHERE type IN ('table','index','view') "
                         "AND sql IS NOT NULL AND name NOT LIKE 'sqlite_%'").fetchall()
    objects = [r for r in sorted(objects, key=lambda r: (order[r[0]], r[1])) if r[1] not in present | shadow]
    # An index or a view can name a package column of a user table. update-kbs creates the tables, then adds the
    # columns, then creates the indexes and the views.
    for kind, name, sql in objects:
        if kind == 'table':
            db.execute(sql)
            created.append(name)
    for table in time_tables(db, schema):
        mine = set(all_columns(db, table))
        for cid, name, kind, notnull, default, pk in db.execute(f'PRAGMA {schema}.table_info({table})').fetchall():
            if name in mine:
                continue
            definition = f'{name} {kind}'.strip()
            if default is not None:
                definition += f' DEFAULT {default}'
            db.execute(f'ALTER TABLE main.{table} ADD COLUMN {definition}')
            columns.append(f'{table}.{name}')
    for kind, name, sql in objects:
        if kind != 'table':
            db.execute(sql)
            created.append(name)
    return created, columns


def _merge_table(db, table, installed, next_time, result):
    columns = content_columns(db, f'{PACKAGE}.{table}')
    key = _key_columns(db, table)
    index = [columns.index(k) for k in key]
    count = len(columns)
    package_times = has_times(db, f'{PACKAGE}.{table}')
    select = ','.join(columns)
    times = ',' + ','.join(TIME_COLUMNS)
    user = {}
    # The discovery tables hold no row times. Their rows of the user count as rows without a time.
    user_times = has_times(db, table)
    for row in db.execute(f'SELECT {select}{times if user_times else ",NULL,NULL"} FROM main.{table}'):
        user[tuple(row[i] for i in index)] = (tuple(row[:count]), row[count], row[count + 1])
    counts = dict(added=0, updated=0, unchanged=0, kept=0, conflicts=0, deleted_by_user=0)
    where = ' AND '.join(f'{k} IS ?' for k in key)
    # written: the keys of the user rows that this merge wrote from the package rows.
    written = set()
    for row in db.execute(f'SELECT {select}{times if package_times else ""} FROM {PACKAGE}.{table}').fetchall():
        content = tuple(row[:count])
        created, updated = (row[count], row[count + 1]) if package_times else (None, None)
        key_values = tuple(content[i] for i in index)
        mine = user.get(key_values)
        if mine is None:
            if not (user_times or package_times) or created is not None and parse_time(created) > installed:
                try:
                    write(db, table, content, columns=columns, times=(created, updated) if package_times else None)
                except sqlite3.IntegrityError as error:
                    counts['conflicts'] += 1
                    result['conflicts'].append(dict(table=table, key=dict(zip(key, key_values)), reason=str(error)))
                    continue
                counts['added'] += 1
            else:
                counts['deleted_by_user'] += 1
            continue
        user_content, _, user_updated = mine
        if user_content == content:
            counts['unchanged'] += 1
            continue
        if user_updated is None or parse_time(user_updated) >= installed:
            counts['kept'] += 1
            counts['conflicts'] += 1
            reason = ('the user changed the row since the install' if user_updated is not None else
                      'the user row has no row time (_last_updated_at is null), and its content differs from the '
                      'package row')
            result['conflicts'].append(dict(table=table, key=dict(zip(key, key_values)), reason=reason))
            continue
        changes = dict(zip(columns, content))
        changes.update(_created_at=created if created is not None else mine[1], _last_updated_at=updated)
        try:
            write(db, table, changes=changes, where=where, params=key_values)
        except sqlite3.IntegrityError as error:
            counts['conflicts'] += 1
            result['conflicts'].append(dict(table=table, key=dict(zip(key, key_values)), reason=str(error)))
            continue
        written.add(key_values)
        counts['updated'] += 1
    # Each user row that the user changed since the install gets the next install time, so that the next
    # update-kbs reads it as a changed row.
    for key_values, (_, _, user_updated) in user.items():
        if key_values not in written and user_updated is not None and parse_time(user_updated) >= installed:
            write(db, table, changes={}, where=where, params=key_values, times=(None, next_time))
    if any(counts[k] for k in ('added', 'updated', 'kept', 'conflicts', 'deleted_by_user')):
        result['tables'][table] = counts
    for name in counts:
        result['totals'][name] = result['totals'].get(name, 0) + counts[name]


def _rebuild_indexes(db):
    """Rebuild the FTS5 search indexes of the user database from its rows."""
    names = {r[0] for r in db.execute("SELECT name FROM main.sqlite_schema WHERE type='table'")}
    rebuilt = []
    if 'statement_fts' in names:
        from relational import rebuild_index
        rebuild_index(db)
        rebuilt.append('statement_fts')
    if 'resource_fts' in names:
        from resource_store import rebuild_resource_index
        rebuild_resource_index(db)
        rebuilt.append('resource_fts')
    return rebuilt


def _upgrade_marks(db):
    """Run ontology.create on a user database in a state of ontology.marks_upgrade_needed (see the module text).
    Return True when the step ran."""
    import ontology
    if not ontology.marks_upgrade_needed(db):
        return False
    ontology.create(db)
    return True


def update(user_db, package_db, installed_at, output=None, now=None):
    """Merge the package database into the user database (see the module text). Return the result record.

    output: the path of a new file for the merged database; the user database then stays as it is.
    now: the UTC time of the merge; default: the current time."""
    user_db, package_db = Path(user_db), Path(package_db)
    if not user_db.is_file():
        raise ValueError(f'{user_db}: no such file')
    if not package_db.is_file():
        raise ValueError(f'{package_db}: no such file')
    if not installed_at:
        raise ValueError('installed_at is missing: give the install time of the user database')
    installed = parse_time(installed_at)
    next_time = next_second(now or utc_now())
    target = user_db
    if output is not None:
        target = Path(output)
        if target.exists():
            raise ValueError(f'{target}: the file exists')
        with closing(sqlite3.connect(user_db.resolve().as_uri() + '?mode=ro', uri=True)) as source, \
                closing(sqlite3.connect(target)) as copy:
            source.backup(copy)
    result = dict(db=str(user_db), package_db=str(package_db), output=str(target), installed_at=installed_at,
                  next_installed_at=binding_time(next_time), tables={}, totals={}, conflicts=[])
    db = sqlite3.connect(target.resolve().as_uri() + '?mode=rw', uri=True)
    try:
        db.execute('PRAGMA foreign_keys=OFF')
        db.execute('ATTACH DATABASE ? AS package', (package_db.resolve().as_uri() + '?mode=ro',))
        with db:
            db.execute('BEGIN IMMEDIATE')
            result['time_columns_added'] = add_time_columns(db)
            result['created'], result['columns_added'] = _sync_schema(db)
            add_time_columns(db)
            for table in time_tables(db, PACKAGE):
                _merge_table(db, table, installed, next_time, result)
            if result['totals'].get('added') or result['totals'].get('updated'):
                result['indexes_rebuilt'] = _rebuild_indexes(db)
        result['foreign_key_problems'] = [dict(table=r[0], rowid=r[1], parent=r[2])
                                          for r in db.execute('PRAGMA main.foreign_key_check')]
        db.execute('DETACH DATABASE package')
        if _upgrade_marks(db):
            result['marks_upgrade'] = True
    except BaseException:
        db.close()
        if output is not None:
            Path(target).unlink(missing_ok=True)
        raise
    db.close()
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--db', type=Path, action='append', required=True,
                        help='database file of the user; one value for each database')
    parser.add_argument('--package-db', type=Path, action='append', required=True,
                        help='database file of the package; one value for each --db, in the same order')
    parser.add_argument('--installed-at', required=True, help='install time in UTC (key installed_at of the binding file)')
    parser.add_argument('--output', type=Path, action='append',
                        help='new file of the merged database; one value for each --db, in the same order')
    args = parser.parse_args(argv)
    if len(args.package_db) != len(args.db) or (args.output and len(args.output) != len(args.db)):
        raise ValueError('give one --package-db and one --output (when given) for each --db')
    outputs = args.output or [None] * len(args.db)
    results = [update(db, package, args.installed_at, output)
               for db, package, output in zip(args.db, args.package_db, outputs)]
    print(json.dumps(results[0] if len(results) == 1 else results, indent=2, sort_keys=True, ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, sqlite3.Error) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        sys.exit(2)
