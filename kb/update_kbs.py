"""Command update-kbs: add the new package rows to a knowledge base database of the user.

Terms:
  user database: a knowledge base database of the user, for example the database file of a knowledge
    base in the runtime folder of a project.
  package database: the database file with the same path in a new package.
  installed_at: the UTC time of the install of the user database (key installed_at of the binding file
    .engineering-skills/binding.json).
  package_time: the newest row time of the package database that gave the user database (option --package-time). Without
    the option, update-kbs takes the newest _created_at of the user database that is not after installed_at.
  row times: the columns _created_at and _last_updated_at of each table (kb/row_write.py). A null _created_at of a
    package row counts as a time before every install. The discovery tables have no row times: a package row without
    a user row enters the user database, and a user row with another content stays and is listed as a conflict. A null _last_updated_at of a user row means that the user
    database holds no row time for the row: the tools before the row time columns wrote no row time.

For each table of the package database, update-kbs compares each package row with the user row with the same
primary key:
  1. A package row without a user row, with _created_at after package_time: update-kbs adds the row.
  2. A package row without a user row, with _created_at at or before package_time, or without a _created_at: the
     installed package held the row, and the user deleted it. update-kbs does not add the row back, and the result lists
     its table and key under deleted_by_user.
  3. A user row with _last_updated_at before installed_at (the user did not change the row since the install):
     update-kbs writes the content and the row times of the package row into the user row.
  4. A user row with _last_updated_at at or after installed_at (the user changed the row since the install):
     update-kbs keeps the user row. A user row with another content than the package row is a conflict, and the
     result lists it.
  5. A user row with a null _last_updated_at and another content than the package row: update-kbs cannot tell a
     user change from a package change. update-kbs keeps the user row, and the result lists it as a conflict.
The merge deletes no row.

Broken references: when a row of the result names an absent row, and the user database had no such row before, update-kbs
writes nothing. The result keys error and foreign_key_problems name the rows, and the exit code is 2.

Passages that state one fact (src_fact_passage): when both databases assert a fact with different passages, the user
database keeps both. The passage of a kb_fact row without a row in src_fact_passage counts as such a row, with the row
times of the kb_fact row, and rules 1 to 5 apply to it. update-kbs then writes the passage, the dates and the annotations
of kb_fact from these rows (ontology.settle_fact), so these columns of kb_fact give no conflict. A package row whose fact
or passage the user database does not hold stays out and counts as deleted_by_user. A user table that this merge creates
holds no deleted row: each package row enters it. The result key reasoning states that the last reasoning run is earlier
than a changed assertion or rule.

A package table that the user database does not hold: update-kbs creates it. A package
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

Next package time (next_package_time): the newest _created_at of the package database. The caller gives it as
--package-time of the next update-kbs. package_time_source is `given`, `derived` (from the user database) or
`installed_at` (the user database holds no row time of an install).

One file: update-kbs writes into USER_DB, in one transaction for each database. An error, a full disk or a stopped process
leaves the content of before the command. update-kbs writes no second database file.

Several databases: a refusal or an error of one database stops this database only. Its record in the reply holds db,
package_db, written (false) and error, standard error names it too, and the exit code is 2.

Commands (one value of --db, --package-db and --output for each database, in the same order):
  update_kbs.py --db USER_DB --package-db PACKAGE_DB --installed-at TIME [--package-time TIME]
                [--deleted COUNT|all] [--output USER_DB]
--package-time: one value for each --db, in the same order. --deleted: the number of printed keys of deleted_by_user for
each database (default 1000); deleted_by_user_total gives the number of all keys.
--output: with another file than USER_DB, update-kbs computes the result, writes no database and leaves USER_DB
unchanged; the reply then holds "written": false. Without --output, update-kbs writes into USER_DB.
"""
import argparse
from datetime import timedelta
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from checks import record_stop  # noqa: E402
import one_database  # noqa: E402
from row_write import (ERROR_COLUMN, HISTORY_TABLE, TIME_COLUMNS, TIME_FORMAT, add_time_columns, all_columns, content_columns, has_times,  # noqa: E402
                       parse_time, time_tables, utc_now, write)

PACKAGE = 'package'
SUPPORTS = 'src_fact_passage'
SETTLED = ('passage_id', 'valid_from', 'valid_until', 'annotations')     # columns of kb_fact that settle_fact writes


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
    user database does not hold, and add each column of that schema that a user table does not hold. With ERROR_COLUMN, the
    rules of the user table also accept a row with a reason (table_rules.add_error_column). Return the
    created objects and the added columns. A kind column of an earlier version can hold null afterwards, so that a row
    without a recorded kind enters. kb/merge_kbs.py uses this function for the from database."""
    from relational import allow_empty_kinds
    from table_rules import add_error_column
    allow_empty_kinds(db)
    created, columns, reasons = [], [], []
    present = {r[0] for r in db.execute('SELECT name FROM main.sqlite_schema')}
    shadow = {r[1] for r in db.execute(f'PRAGMA {schema}.table_list') if r[2] == 'shadow'}
    order = {'table': 0, 'index': 1, 'view': 2}
    objects = db.execute(f"SELECT type,name,sql FROM {schema}.sqlite_schema WHERE type IN ('table','index','view') "
                         "AND sql IS NOT NULL AND name NOT LIKE 'sqlite_%'").fetchall()
    objects = [r for r in sorted(objects, key=lambda r: (order[r[0]], r[1])) if r[1] not in present | shadow | {HISTORY_TABLE}]
    # An index or a view can name a package column of a user table. update-kbs creates the tables, then adds the
    # columns, then creates the indexes and the views.
    for kind, name, sql in objects:
        if kind == 'table':
            db.execute(sql)
            created.append(name)
    for table in time_tables(db, schema):
        mine = set(all_columns(db, table))
        for cid, name, kind, notnull, default, pk in db.execute(f'PRAGMA {schema}.table_info({table})').fetchall():
            if name == ERROR_COLUMN:
                reasons.append(table)
                if name not in mine:
                    columns.append(f'{table}.{name}')
                continue
            if name in mine:
                continue
            definition = f'{name} {kind}'.strip()
            if default is not None:
                definition += f' DEFAULT {default}'
            db.execute(f'ALTER TABLE main.{table} ADD COLUMN {definition}')
            columns.append(f'{table}.{name}')
    add_error_column(db, reasons)
    for kind, name, sql in objects:
        if kind != 'table':
            db.execute(sql)
            created.append(name)
    return created, columns


def _first_supports(db, created):
    """Write the row of the user passage of each fact that both databases assert and that has several passages.
    created: the names of the tables that this merge created. Return None without an ontology layer in both databases,
    else True when this merge created src_fact_passage."""
    tables = {(schema, name) for schema in ('main', PACKAGE)
              for name, in db.execute(f'SELECT name FROM {schema}.sqlite_schema')}
    if not all((schema, name) in tables for schema in ('main', PACKAGE) for name in ('kb_fact', 'src_source_passage')) \
            or 'annotations' not in content_columns(db, 'kb_fact'):
        return None
    several = ''.join(f' OR u.fact_id IN (SELECT fact_id FROM {schema}.{SUPPORTS})' for schema in ('main', PACKAGE)
                      if (schema, SUPPORTS) in tables)
    facts = [fact for fact, in db.execute(
        f"SELECT u.fact_id FROM main.kb_fact u JOIN {PACKAGE}.kb_fact p USING(fact_id) WHERE u.origin='asserted' AND "
        f"p.origin='asserted' AND (u.passage_id<>p.passage_id{several})")]
    if facts:
        import ontology
        for fact in facts:
            ontology.keep_first_support(db, fact)
    return SUPPORTS in created or ('main', SUPPORTS) not in tables


def _settled_facts(db):
    """The asserted facts of the user database with rows in src_fact_passage."""
    if not db.execute(f"SELECT 1 FROM main.sqlite_schema WHERE name='{SUPPORTS}'").fetchone():
        return set()
    return {fact for fact, in db.execute(f"SELECT DISTINCT fact_id FROM main.{SUPPORTS} JOIN main.kb_fact USING(fact_id) "
                                         "WHERE origin='asserted'")}


def _merge_supports(db, installed, package_time, next_time, now, result, created):
    """Merge the package rows of src_fact_passage and the package passages of kb_fact without such a row, then settle
    each fact with rows. created: the result of _first_supports."""
    import ontology
    if not ontology.has_support_table(db):
        return
    columns = content_columns(db, SUPPORTS)
    explicit = db.execute(f"SELECT 1 FROM {PACKAGE}.sqlite_schema WHERE name='{SUPPORTS}'").fetchone()
    given = content_columns(db, f'{PACKAGE}.{SUPPORTS}') if explicit else columns
    names = ','.join(c if c in given else 'NULL' if c == ERROR_COLUMN else "''" for c in columns)
    no_error = ',NULL' if ERROR_COLUMN in columns else ''
    rows = db.execute(f"SELECT {names},{','.join(TIME_COLUMNS)} FROM {PACKAGE}.{SUPPORTS}").fetchall() if explicit else []
    annotations = 'p.annotations' if 'annotations' in content_columns(db, f'{PACKAGE}.kb_fact') else 'NULL'
    times = ','.join('p.' + c for c in TIME_COLUMNS) if has_times(db, f'{PACKAGE}.kb_fact') else 'NULL,NULL'
    held = f' AND NOT EXISTS(SELECT 1 FROM {PACKAGE}.{SUPPORTS} s WHERE s.fact_id=p.fact_id AND s.passage_id=p.passage_id)'
    implicit = db.execute(
        f"SELECT p.fact_id,p.passage_id,'active',p.valid_from,p.valid_until,{annotations},''{no_error},{times} FROM {PACKAGE}.kb_fact p "
        f"WHERE p.origin='asserted' AND p.fact_id IN (SELECT fact_id FROM main.{SUPPORTS})"
        + (held if explicit else '')).fetchall()
    first = {row[:2] for row in implicit}

    def enters(key):
        if not db.execute('SELECT 1 FROM main.kb_fact f,main.src_source_passage p WHERE f.fact_id=? AND '
                          "f.origin='asserted' AND p.passage_id=?", key[:2]).fetchone():
            return False
        return True if created or key[:2] in first else None
    _merge_table(db, SUPPORTS, installed, package_time, next_time, result,
                 package=(columns, ['fact_id', 'passage_id', 'support_key'], rows + implicit), enters=enters)
    for fact in sorted(_settled_facts(db)):
        ontology.settle_fact(db, fact, (None, now))


def _merge_table(db, table, installed, package_time, next_time, result, package=None, enters=lambda key: None, settled=()):
    """Apply rules 1 to 5 to one table. package: (columns, key columns, rows with their row times), default the package
    table. enters: a function of the key of a package row without a user row: True adds the row, False leaves it out,
    None applies rules 1 and 2. settled: the facts whose columns SETTLED come from src_fact_passage."""
    columns = package[0] if package else content_columns(db, f'{PACKAGE}.{table}')
    key = package[1] if package else _key_columns(db, table)
    index = [columns.index(k) for k in key]
    count = len(columns)
    package_times = bool(package) or has_times(db, f'{PACKAGE}.{table}')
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
    for row in package[2] if package else db.execute(
            f'SELECT {select}{times if package_times else ""} FROM {PACKAGE}.{table}').fetchall():
        content = tuple(row[:count])
        created, updated = (row[count], row[count + 1]) if package_times else (None, None)
        key_values = tuple(content[i] for i in index)
        mine = user.get(key_values)
        if mine is None:
            entry = enters(key_values)
            if entry is None:
                entry = not (user_times or package_times) or created is not None and parse_time(created) > package_time
            if entry:
                try:
                    write(db, table, content, columns=columns, times=(created, updated) if package_times else None)
                except sqlite3.IntegrityError as error:
                    counts['conflicts'] += 1
                    result['conflicts'].append(dict(table=table, key=dict(zip(key, key_values)), reason=str(error)))
                    continue
                counts['added'] += 1
            else:
                counts['deleted_by_user'] += 1
                result['deleted_by_user'].append(dict(table=table, key=dict(zip(key, key_values))))
            continue
        user_content, _, user_updated = mine
        if key_values[0] in settled:
            # A package without this assertion takes no passage of the user away.
            content = user_content if content[columns.index('origin')] != 'asserted' else tuple(
                old if name in SETTLED else new for name, old, new in zip(columns, user_content, content))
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


def newest_row_time(db, schema='main', until=None):
    """The newest _created_at of the tables of a schema that is not after the time until, or None."""
    times = [row[0] for table in time_tables(db, schema) if has_times(db, f'{schema}.{table}')
             for row in db.execute(f'SELECT DISTINCT _created_at FROM {schema}.{table} WHERE _created_at IS NOT NULL')]
    return max((time for time in times if until is None or parse_time(time) <= until), key=parse_time, default=None)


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


def update(user_db, package_db, installed_at, output=None, now=None, package_time=None):
    """Merge the package database into the user database (see the module text). Return the result record.

    output: the user database or None. With another file, the function computes the result and writes nothing.
    now: the UTC time of the merge; default: the current time.
    package_time: the newest row time of the installed package; default: derived from the user database."""
    user_db, package_db = Path(user_db), Path(package_db)
    if not user_db.is_file():
        raise ValueError(f'{user_db}: no such file')
    if not package_db.is_file():
        raise ValueError(f'{package_db}: no such file')
    if not installed_at:
        raise ValueError('installed_at is missing: give the install time of the user database')
    installed = parse_time(installed_at)
    next_time = next_second(now or utc_now())
    result = dict(db=str(user_db), package_db=str(package_db), output=str(user_db), installed_at=installed_at,
                  next_installed_at=binding_time(next_time), tables={}, totals={}, conflicts=[], deleted_by_user=[])
    db = one_database.open_whole(user_db, (PACKAGE, package_db))
    try:
        broken = one_database.broken_references(db)
        result['time_columns_added'] = add_time_columns(db)
        result['created'], result['columns_added'] = _sync_schema(db)
        add_time_columns(db)
        derived = None if package_time else newest_row_time(db, until=installed)
        result.update(package_time=package_time or derived or installed_at,
                      package_time_source='given' if package_time else 'derived' if derived else 'installed_at',
                      next_package_time=newest_row_time(db, PACKAGE))
        packaged = parse_time(result['package_time'])
        if db.execute(f"SELECT 1 FROM main.sqlite_schema WHERE name='{SUPPORTS}'").fetchone():
            import ontology
            ontology.add_support_table(db)
        created = _first_supports(db, result['created'])
        settled = _settled_facts(db) if created is not None else ()
        for table in time_tables(db, PACKAGE):
            if table != SUPPORTS or created is None:
                _merge_table(db, table, installed, packaged, next_time, result,
                             settled=settled if table == 'kb_fact' else ())
        if created is not None:
            _merge_supports(db, installed, packaged, next_time, now or utc_now(), result, created)
        if result['totals'].get('added') or result['totals'].get('updated'):
            result['indexes_rebuilt'] = _rebuild_indexes(db)
        if _upgrade_marks(db):
            result['marks_upgrade'] = True
        if db.execute("SELECT 1 FROM main.sqlite_schema WHERE name='kb_reasoning_run'").fetchone():
            import reasoning
            result.update(reasoning.run_note(db))
        one_database.finish(db, user_db, output, result,
                            f'kb/update_kbs.py --db {user_db} --package-db {package_db} --installed-at {installed_at}', broken)
    finally:
        db.close()
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--db', type=Path, action='append', required=True,
                        help='database file of the user; one value for each database')
    parser.add_argument('--package-db', type=Path, action='append', required=True,
                        help='database file of the package; one value for each --db, in the same order')
    parser.add_argument('--installed-at', required=True, help='install time in UTC (key installed_at of the binding file)')
    parser.add_argument('--package-time', action='append',
                        help='newest row time of the installed package (next_package_time of the last update-kbs); one value for each --db')
    parser.add_argument('--deleted', default='1000', type=lambda value: None if value == 'all' else int(value),
                        help='number of printed keys of deleted_by_user, or all')
    parser.add_argument('--output', type=Path, action='append',
                        help='the file of --db; with another file the command writes no database and reports the result only; one '
                             'value for each --db, in the same order')
    args = parser.parse_args(argv)
    if len(args.package_db) != len(args.db) or any(
            given and len(given) != len(args.db) for given in (args.output, args.package_time)):
        raise ValueError('give one --package-db, one --output (when given) and one --package-time (when given) for each --db')
    outputs = args.output or [None] * len(args.db)
    results, failed = [], []
    for db, package, output, package_time in zip(args.db, args.package_db, outputs, args.package_time or [None] * len(args.db)):
        try:
            results.append(update(db, package, args.installed_at, output, package_time=package_time))
            if 'error' in results[-1]:
                failed.append({key: results[-1][key] for key in ('db', 'package_db', 'written', 'error')})
        except (OSError, ValueError, sqlite3.Error) as error:
            record_stop(error)
            if len(args.db) == 1:
                raise
            failed.append(dict(db=str(db), package_db=str(package), written=False,
                               error=str(error)))
            results.append(failed[-1])
    for result in results:
        if 'deleted_by_user' not in result:
            continue
        result['deleted_by_user_total'] = len(result['deleted_by_user'])
        result['deleted_by_user'] = result['deleted_by_user'][:args.deleted]
    print(json.dumps(results[0] if len(results) == 1 else results, indent=2, sort_keys=True, ensure_ascii=False))
    for row in failed:
        print(json.dumps(row, ensure_ascii=False), file=sys.stderr)
    return 2 if failed else 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, sqlite3.Error) as error:
        record_stop(error)
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        sys.exit(2)
