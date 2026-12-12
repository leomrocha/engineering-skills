"""Test helper for a database file of the old schema of the engineering knowledge base.

The old schema holds the tables without the prefix kb_ or src_ (source_document, source_statement,
resource_revision, namespace, ...). kb/resources.py, kb/catalog.py, kb/knowledge.py and
skills/knowledge-search/c4_review.py read these tables. No tracked file holds such a database.
The caller gives the path of one file through the environment variable KB_TEST_DB.

- OLD_SCHEMA_DB: the path of KB_TEST_DB, or None when the variable is unset or empty. A value that
  names no file raises FileNotFoundError at import.
- needs_old_schema: a decorator. A test with it skips when OLD_SCHEMA_DB is None.
- fixture_database(path): writes a small synthetic SQLite file with the table fixture (label TEXT).
- RUNTIME_DATABASE: the path of the database inside a runtime folder of the package.
- add_runtime_database(runtime): puts a database at RUNTIME_DATABASE of an extracted runtime folder and
  lists it in the key files of its engineering-package.json. The database is a copy of OLD_SCHEMA_DB, or
  the synthetic fixture database when OLD_SCHEMA_DB is None.
- build_runtime(folder): builds the package archive with scripts/package.py build and extracts it.
"""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
RUNTIME_DATABASE = 'kb/engineering/engineering.sqlite3'
SKIP_REASON = 'KB_TEST_DB is unset: no database file of the old schema'


def given_database(environ=os.environ):
    """Return the path of KB_TEST_DB, or None when the variable is unset or empty.

    A value that names no file raises FileNotFoundError: a wrong path gives an error, not a skip."""
    value = environ.get('KB_TEST_DB')
    if not value:
        return None
    path = Path(value)
    if not path.is_file():
        raise FileNotFoundError(f'KB_TEST_DB names no file: {value}')
    return path.resolve()


OLD_SCHEMA_DB = given_database()
needs_old_schema = unittest.skipUnless(OLD_SCHEMA_DB, SKIP_REASON)


def fixture_database(path):
    """Write a synthetic SQLite file with the table fixture (label TEXT) at path."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    try:
        with connection:
            connection.execute('CREATE TABLE fixture (label TEXT)')
    finally:
        connection.close()
    return path


def add_runtime_database(runtime, database=None):
    """Put a database at RUNTIME_DATABASE of the runtime folder and list it in the key files.

    database: the source file. None gives OLD_SCHEMA_DB, or the synthetic fixture database when
    OLD_SCHEMA_DB is None. An existing file at RUNTIME_DATABASE gets replaced."""
    runtime = Path(runtime)
    database = database or OLD_SCHEMA_DB
    target = runtime / RUNTIME_DATABASE
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        target.unlink()
    if database is None:
        fixture_database(target)
    else:
        shutil.copyfile(database, target)
    manifest_path = runtime / 'engineering-package.json'
    manifest = json.loads(manifest_path.read_text())
    if RUNTIME_DATABASE not in manifest['files']:
        manifest['files'] = manifest['files'] + [RUNTIME_DATABASE]
        manifest_path.write_text(json.dumps(manifest, indent=2) + '\n')
    return target


def build_runtime(folder):
    """Build the package archive with scripts/package.py build in folder and extract it.

    Returns the extracted runtime folder folder/engineering-skills."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    archive = folder / 'engineering-skills.zip'
    subprocess.run([sys.executable, '-B', str(ROOT / 'scripts/package.py'), 'build', str(archive)],
                   cwd=ROOT, text=True, check=True, capture_output=True)
    runtime = folder / 'engineering-skills'
    with zipfile.ZipFile(archive) as package:
        package.extractall(runtime)
    archive.unlink()
    return runtime.resolve()

