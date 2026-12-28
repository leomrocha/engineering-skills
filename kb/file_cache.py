"""Keep a value that code derives from one database file, for the life of the process.

A server answers many calls from the same files. A value that needs a full read of a table stays here until the stamp of
the file changes. The stamp holds device, inode, size and times of the database file and of its write-ahead log. A
database without a file, and a connection with an open write transaction, get no stored value.

stored_path names a file of the user cache that keeps a checked or a derived value of one database file for later processes.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import threading

MAX_ENTRIES = 320       # one file needs about 10 values; a changed file replaces its values under the same keys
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

    A row starts with device and inode, and ends with size, modification time and change time of the inode. Each write of a
    byte sets the modification time, and a file in the place of another file has its own inode. So inode, size and
    modification time decide. The device number is another one after a restart, and the change time also moves for a new
    name, a new link, a right or an extended attribute, without a change of the content.

    A program can set the modification time back after a write, and no program can set the change time. inode_time=True
    compares each field except the device number, for a check that also has to find such a write."""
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


def file_value(db, name, make):
    """Return make(db), and keep the result under name until the file changes. Callers must not change the result."""
    own = getattr(db, 'values', None)       # the values of a working copy (postgres_store.WorkingCopy) end with the copy
    if own is not None and not db.in_transaction:
        if name not in own:
            own[name] = make(db)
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
        with _LOCK:
            _VALUES.pop((path, name), None)
            while len(_VALUES) >= MAX_ENTRIES:
                del _VALUES[next(iter(_VALUES))]
            _VALUES[path, name] = stamp, value
    return value
