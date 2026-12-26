"""Share one isolated, writable SQLite fixture across a module's mutating tests. The source is a small invented database."""
from contextlib import closing, contextmanager
import fcntl
import os
from pathlib import Path
import sqlite3
import stat
import tempfile
import unittest


def _snapshot(source, target):
    # SQLite's backup API includes committed WAL data. A file copy can miss it.
    with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as reader:
        with closing(sqlite3.connect(target)) as writer:
            reader.backup(writer)


@contextmanager
def mutable_fixture(source):
    """Serialize mutating suites for this user. Keep only the lock between runs."""
    source = Path(source).resolve(strict=True)
    if source.is_relative_to(Path(__file__).resolve().parents[1] / 'kb'):
        raise ValueError(f'{source} is the one database file of a knowledge base: read it with mode=ro, or use an invented database')
    # Use a common lock even when different runners override TMPDIR.
    root = Path('/tmp') / f'engineering-db-fixture-{os.getuid()}'
    root.mkdir(mode=0o700, exist_ok=True)
    owner = root.lstat()
    if not stat.S_ISDIR(owner.st_mode) or owner.st_uid != os.getuid() or owner.st_mode & 0o077:
        raise PermissionError(f'Expected a private fixture directory: {root}')
    fd = os.open(root / 'mutation.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'r+b') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # A killed test may leave an orphan. Never accumulate copies or erase
        # files of unknown origin on a later invocation.
        if any(root.glob('run-*')):
            raise RuntimeError(f'Inspect abandoned fixture before reuse: {root}')
        with tempfile.TemporaryDirectory(dir=root, prefix='run-') as folder:
            target = Path(folder) / 'fixture.sqlite3'
            _snapshot(source, target)
            yield target


class ModuleFixture:
    """Open lazily. unittest runs module cleanups even after setup errors."""

    def __init__(self):
        self.path = None
        self.source = None

    def _reset(self):
        self.path = self.source = None

    def writable(self, source):
        source = Path(source).resolve(strict=True)
        if self.path is None:
            self.path = unittest.enterModuleContext(mutable_fixture(source))
            self.source = source
            unittest.addModuleCleanup(self._reset)
        if self.source != source:
            raise ValueError('A test module may mutate one fixture only')
        return self.path
