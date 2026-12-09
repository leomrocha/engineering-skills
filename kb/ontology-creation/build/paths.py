"""Paths of the build scripts of the ontology of ontology creation.

Each build script imports this module. The module holds no local path.

- SOURCE_DIR: folder of the source files. The variable SOURCE_DIR sets it. The build reads sources only from this
  folder and fetches no URL. Value on the build machine: see kb/ontology-creation/BUILD.md.
- WORK_DIR: folder of the work files. The variable WORK_DIR sets it. Default: tmp/build-it3 of the repository.
- MAP_DIR: folder of the passage maps that the scripts read and write. The variable MAP_DIR sets it.
  Default: WORK_DIR/maps.
- REPO: root of the repository. The module finds it above its own file: the first folder that holds kb/ontology.py.
- AS_OF: as-of date (YYYY-MM-DD) of the current views of kb/ontology.sql and of `reason`. The variable AS_OF sets it.
  Else the key as_of of kb/ontology-creation/checks.json sets it. Else BUILD_AS_OF, the date of `reason --as-of` of
  the builds of iterations 1 to 3. The scripts pass AS_OF to `--as-of` of kb/ontology.py and kb/passages.py.
- connect(path): sqlite3 connection with the as-of date AS_OF. A script reads the current views through it.
"""
import json
import os
import sqlite3
import sys
from datetime import date
from pathlib import Path


def _repo():
    for folder in Path(__file__).resolve().parents:
        if (folder / 'kb' / 'ontology.py').is_file():
            return folder
    sys.exit(f'paths.py: no folder above {__file__} holds kb/ontology.py')


def _source_dir():
    value = os.environ.get('SOURCE_DIR')
    if not value:
        sys.exit('paths.py: set the variable SOURCE_DIR to the folder of the source files (kb/ontology-creation/BUILD.md)')
    folder = Path(value)
    if not folder.is_dir():
        sys.exit(f'paths.py: SOURCE_DIR {value} is no folder')
    return folder


REPO = _repo()
KB = REPO / 'kb'
OUT = KB / 'ontology-creation'
SOURCE_DIR = _source_dir()
WORK_DIR = Path(os.environ.get('WORK_DIR') or REPO / 'tmp' / 'build-it3')
MAP_DIR = Path(os.environ.get('MAP_DIR') or WORK_DIR / 'maps')
ROOTS = {'SOURCE_DIR': SOURCE_DIR, 'WORK_DIR': WORK_DIR}
BUILD_AS_OF = '2026-12-07'
CHECKS = OUT / 'checks.json'


def _as_of():
    value, origin = os.environ.get('AS_OF'), 'variable AS_OF'
    if not value and CHECKS.is_file():
        checks = json.loads(CHECKS.read_text())
        if 'as_of' not in checks:
            sys.exit(f'paths.py: {CHECKS} holds no key as_of')
        value, origin = checks['as_of'], f'key as_of of {CHECKS}'
    if not value:
        return BUILD_AS_OF
    try:
        if date.fromisoformat(value).isoformat() == value:
            return value
    except (TypeError, ValueError):
        pass
    sys.exit(f'paths.py: {origin}: {value!r} is not a date YYYY-MM-DD')


AS_OF = _as_of()


def connect(path):
    """sqlite3 connection to the database file path. The connection reads the current views at the date AS_OF
    (kb/ontology.py use_as_of). On a database that stores other views than kb/ontology.sql, the connection reads the
    views of kb/ontology.sql as temporary views (kb/ontology.py schema_views). The database file stays unchanged."""
    if str(KB) not in sys.path:
        sys.path.insert(0, str(KB))
    import ontology
    db = sqlite3.connect(path)
    ontology.use_as_of(db, AS_OF)
    if ontology.has_layer(db):
        ontology.schema_views(db)
    return db


def index_path(entry):
    """Path of the file of one entry of MAP_DIR/_index.json. The entry names a root (SOURCE_DIR or WORK_DIR) and a
    file name relative to that root."""
    return str(ROOTS[entry['root']] / entry['file'])


def index_entry(path):
    """Entry fields root and file for a path below SOURCE_DIR or WORK_DIR."""
    path = Path(path).resolve()
    for root, folder in ROOTS.items():
        try:
            return {'root': root, 'file': str(path.relative_to(folder.resolve()))}
        except ValueError:
            continue
    raise ValueError(f'{path} lies outside SOURCE_DIR and WORK_DIR')
