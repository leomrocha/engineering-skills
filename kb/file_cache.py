"""Keep a value that code derives from one database file, for the life of the process.

A server answers many calls from the same files. A value that needs a full read of a table stays here until the stamp of
the file changes. The stamp holds device, inode, size and times of the database file and of its write-ahead log. A
database without a file, and a connection with an open write transaction, get no stored value.
"""
from __future__ import annotations

import os
import threading

MAX_ENTRIES = 32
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


def file_value(db, name, make):
    """Return make(db), and keep the result under name until the file changes. Callers must not change the result."""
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
        with _LOCK:
            _VALUES.pop((path, name), None)
            while len(_VALUES) >= MAX_ENTRIES:
                del _VALUES[next(iter(_VALUES))]
            _VALUES[path, name] = stamp, value
    return value
