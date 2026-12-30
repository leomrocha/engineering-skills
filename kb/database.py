"""One function opens each database of kb/ and harness/. A caller names the place and gets a connection."""
from pathlib import Path
import sqlite3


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
