"""Keep a value that code derives from one database file, for the life of the process.

A server answers many calls from the same files. A value that needs a full read of a table stays here until the stamp of
the file changes. The stamp holds device, inode, size and times of the database file and of its write-ahead log. A
database without a file, and a connection with an open write transaction, get no stored value.

stored_path names a file of the user cache that keeps a checked or a derived value of one database file for later processes.
"""
from __future__ import annotations

from collections import OrderedDict
import hashlib
import json
import os
from pathlib import Path
import threading

MAX_ENTRIES = 320       # one file needs about 10 values; a changed file replaces its values under the same keys
LIST_ENTRIES = 4_000    # kept totals and places of the lists of one file; a list without an entry reads its keys again
LIST_KEYS = 200_000     # kept keys of the ordered lists of one file; the last list stays at each length
_VALUES: dict = {}
_LOCK = threading.Lock()


def file_stamp(db):
    """Return the path and the stamp of the main database file, or None when the value must not stay."""
    path = next((row[2] for row in db.execute('PRAGMA database_list') if row[1] == 'main'), '')
    if not path or db.in_transaction:
        return None
    stamps = []
    for name in (path, path + '-wal'):
        try:
            row = os.stat(name)
        except FileNotFoundError:
            stamps.append(None)
        except OSError:
            return None
        else:
            stamps.append((row.st_dev, row.st_ino, row.st_size, row.st_mtime_ns, row.st_ctime_ns))
    return path, tuple(stamps)


def same_file(stored, stamp, *, inode_time=False):
    """True when two stamps name one content of one file. A stamp holds a row for the file and a row for its write-ahead log.

    A row starts with device and inode, and ends with size, modification time and change time of the inode. The device number
    is another one after a restart, so no comparison uses it. Each write of a byte sets the modification time and the change
    time, and a file in the place of another file has its own inode.

    inode_time=True compares each field except the device number: the content is the same content. Without it, inode, size
    and modification time decide. The change time also moves for a new name, a new link, a right or an extended attribute,
    without a change of the content. But a program can write bytes and then set the modification time back. No program can
    set the change time, so a pair that differs only there needs a new check beside its use."""
    def part(row):
        return row and (tuple(row[1:]) if inode_time else (row[1], row[-3], row[-2]))
    try:
        return len(stored) == len(stamp) and stored[0] is not None and all(
            part(old) == part(new) for old, new in zip(stored, stamp))
    except (TypeError, IndexError, KeyError):
        return False


def stored_path(path, suffix):
    """The file of the user cache for one database file and one kind of value."""
    root = Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache') / 'engineering-skills' / 'kb-checks'
    return root / (hashlib.sha256(str(Path(path).resolve()).encode()).hexdigest()[:24] + suffix)


def store(target, content):
    """Write a file of the user cache in one step, so that a reader never finds a part of it."""
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(f'{target.name}.{os.getpid()}.part')
    try:
        part.write_bytes(content)
        os.replace(part, target)
    finally:
        part.unlink(missing_ok=True)


def file_value(db, name, make, across_calls=False):
    """Return make(db), and keep the result under name until the file changes. Callers must not change the result.

    The values of a server collection (postgres_store.ServerReader) end with the call. With across_calls the process keeps this one value
    until the revision, the rights or the activated rules change. A reader with a row rule keeps none."""
    own = getattr(db, 'values', None)
    if own is not None and not db.in_transaction:
        if name not in own:
            kept = across_calls and db.kept_mark
            with _LOCK:
                known = _VALUES.get((kept[0], name)) if kept else None
            own[name] = known[1] if known is not None and known[0] == kept[1] else make(db)
            if kept:
                _keep_value(kept[0], name, kept[1], own[name])
        return own[name]
    before = file_stamp(db)
    if before is None:
        return make(db)
    path, stamp = before
    with _LOCK:
        known = _VALUES.get((path, name))
        if known is not None and known[0] == stamp:
            return known[1]
    value = make(db)
    if file_stamp(db) == before:
        _keep_value(path, name, stamp, value)
    return value


def _keep_value(path, name, stamp, value):
    with _LOCK:
        _VALUES.pop((path, name), None)
        while len(_VALUES) >= MAX_ENTRIES:
            del _VALUES[next(iter(_VALUES))]
        _VALUES[path, name] = stamp, value


def _list_entries(db):
    """The totals and the places of the lists of one state of the file."""
    return file_value(db, 'lists', lambda _: OrderedDict())


def _keep_entry(entries, name, value):
    with _LOCK:
        entries[name] = value
        entries.move_to_end(name)
        while len(entries) > LIST_ENTRIES:
            entries.popitem(last=False)


def _all_rows(db):
    return lambda sql, values: db.execute(sql, values).fetchall()


def kept_keys(db, name, make):
    """make() returns a sized value, for example the keys of a list. The value stays until the file changes. The last value
    stays at each length, and the oldest ones leave when all kept values together hold more than LIST_KEYS keys. make returns
    None when a time limit ended it, and the function then keeps nothing."""
    entries = file_value(db, 'ordered lists', lambda _: OrderedDict())
    with _LOCK:
        if name in entries:
            entries.move_to_end(name)
            return entries[name]
    value = make()
    if value is None:
        return None
    with _LOCK:
        entries[name] = value
        entries.move_to_end(name)
        while len(entries) > 1 and sum(map(len, entries.values())) > LIST_KEYS:
            entries.popitem(last=False)
    return value


def ordered_rows(db, columns, table, key, order, where='', values=(), limit=-1, offset=0):
    """The rows of one page of a list in an order that no index gives, for example with an expression or a descending part.

    The first page reads its rows in this order. The first call with an offset reads the keys of the complete list one time,
    and the process keeps them until the file changes. Each page after it reads its own rows by key.
    table names one table with its alias, and key the columns of its unique key."""
    if not offset:
        return db.execute(f'SELECT {columns} FROM {table}{where} ORDER BY {order} LIMIT ?', (*values, limit)).fetchall()
    keys = kept_keys(db, (table, where, order, *values), lambda: [tuple(row) for row in db.execute(
        f"SELECT {','.join(key)} FROM {table}{where} ORDER BY {order}", values)])
    page = keys[offset:] if limit < 0 else keys[offset:offset + limit]
    match = ' AND '.join(f'{name} IS j.value->>{place}' for place, name in enumerate(key))
    return db.execute(f'SELECT {columns} FROM json_each(?) j CROSS JOIN {table} ON {match} ORDER BY j.key', (json.dumps(page),)).fetchall()


def list_total(db, sql, values, read=None):
    """The number that a count query gives. read(sql, values) returns its rows, and no row when a time limit ends the read."""
    entries, name = _list_entries(db), (sql, *values)
    if name not in entries:
        rows = (read or _all_rows(db))(sql, values)
        if not rows:
            return None
        _keep_entry(entries, name, rows[0][0])
    return entries[name]


def list_rows(db, select, source, key, where='', values=(), limit=-1, offset=0, *, first='', first_values=(), place=None, read=None):
    """The rows of one page of a list in the order of its key: from offset, at most limit, -1 for each row.

    A page starts after the last key of the page before it. The process keeps this key, so the next page reads its own rows
    only. For another offset the call reads the keys of the rows before the page, and not their joined tables.
    select gives the columns and all tables. source names the one table that holds the key and the columns of where. No other
    table adds or removes a row. key holds the columns of a unique key, first a WITH part and first_values its values.
    place(row) returns the key of a row, and read(sql, values) the rows of a query up to a time limit."""
    read, columns = read or _all_rows(db), ','.join(key)
    place = place or (lambda row: tuple(row[name.rpartition('.')[2]] for name in key))
    entries, name = _list_entries(db), (first, select, columns, where, *first_values, *values)
    order = f' ORDER BY {columns}'
    after = None
    if offset:
        after = entries.get((name, offset))
        if after is None:
            # With LIMIT 1 beside the order, SQLite sorts the complete table and reads no index in its order.
            before = read(f'{first}SELECT * FROM (SELECT {columns}{source}{where}{order} LIMIT 1000 OFFSET ?) LIMIT 1',
                          (*first_values, *values, offset - 1))
            if not before:
                return []
            after = tuple(before[0])
        if None in after:       # no comparison finds the rows after a key without a value
            return read(first + select + where + order + ' LIMIT ? OFFSET ?', (*first_values, *values, limit, offset))
        marks = ','.join('?' * len(key))
        where += (' AND ' if where else ' WHERE ') + (f'({columns})>({marks})' if len(key) > 1 else f'{columns}>?')
    rows = read(first + select + where + order + ' LIMIT ?', (*first_values, *values, *(after or ()), limit))
    if rows and len(rows) == limit:
        _keep_entry(entries, (name, offset + limit), tuple(place(rows[-1])))
    return rows
