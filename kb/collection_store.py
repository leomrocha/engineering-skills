"""Select the copy that answers for each knowledge collection of a project, and open it.

.engineering-skills/storage.json gives the choice of a project: SQLite, PostgreSQL, or PostgreSQL with an offline copy.
A project without this file uses its SQLite files, and no call loads a database driver or opens a network connection.
kb/RESOURCES.md, section "Choose the storage of a project", describes the files, the reply key copy and the causes.
"""
from contextlib import contextmanager, suppress
from datetime import datetime
import filecmp
import hashlib
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
import time
import unicodedata

from file_cache import store as store_cache, stored_path
from one_database import FOLDER_FILES
from project_catalog import current_project, project_binding, read_project_data, source_name, write_project_file
from resource_store import dbopen, end_stopped_write, parse_json

ROUTES = ('sqlite', 'postgresql', 'postgresql-or-offline-copy', 'parallel')
ALIAS = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}')
SETTINGS_FIELDS = {'version', 'project', 'default', 'collections', 'all_from'}
ENTRY_FIELDS = {'route', 'profile', 'collection', 'offline_copy', 'file', 'permitted_age_hours'}
USES = ('search', 'record', 'reasoning')
PERMITTED_AGE_HOURS = 168       # one week, for each use
PROFILE_DEFAULTS = dict(port=5432, schema='engineering_skills', sslmode='verify-full', connect_seconds=10, statement_seconds=30, rest_seconds=20,
                        lock_seconds=1200, repeat_seconds=0.4, test_first_seconds=1, test_most_seconds=60)
SECONDS = ('connect_seconds', 'statement_seconds', 'rest_seconds', 'lock_seconds', 'repeat_seconds', 'test_first_seconds', 'test_most_seconds')
PROFILE_FIELDS = {'host', 'database', 'user', 'sslrootcert', 'password', 'programs', *PROFILE_DEFAULTS}
PROGRAMS = ('pg_dump', 'pg_restore')      # the programs that kb/server_admin.py starts
TLS_MODES = ('disable', 'allow', 'prefer', 'require', 'verify-ca', 'verify-full')
PLAIN_MODES = TLS_MODES[:3]     # the connection can stay without TLS, so the address must be on this computer
RECEIPT = 'engineering-skills-offline-copy'
WRITER = 'engineering-skills-writer'
WRITERS = ('sqlite', 'postgresql')
CAUSES = ('absent', 'sample', 'receipt', 'outage', 'driver', 'profile', 'authentication', 'certificate', 'permission',
          'schema', 'server', 'writer', 'identity', 'revision', 'operation', 'release')
FALLBACK_CAUSES = ('outage', 'identity', 'revision')        # the causes that permit an offline copy
# The commands that an offline copy never gives: the server stays the writer.
WRITE_OPERATIONS = ('load', 'withdraw', 'correct-literal', 'sources', 'vectors')
RUNS = 3        # runs of one call: a lost line starts the call again


class StoreFault(ValueError):
    """A copy that gives no answer. cause is one of CAUSES. The text names no host, user, database or password."""

    def __init__(self, cause, reason):
        super().__init__(reason)
        self.cause, self.more = cause, {}       # more: further keys for the error of a command


def _text(value):
    return isinstance(value, str) and bool(value.strip()) and '\0' not in value


# The writer of a collection

def writer_file(path):
    return Path(path).with_name(Path(path).name + '.writer.json')


def read_writer(path):
    """The marker FILE.writer.json of a database file, or None without the marker: the file then has no other writer."""
    file = writer_file(path)
    try:
        row = file.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return None
    try:
        marker = parse_json(file.read_text(encoding='utf-8')) if stat.S_ISREG(row.st_mode) else None
    except (OSError, ValueError):
        marker = None
    if (not isinstance(marker, dict) or marker.get('format') != WRITER or type(marker.get('version')) is not int or marker['version'] != 1
            or marker.get('writer') not in WRITERS or type(marker.get('generation')) is not int or marker.get('state') not in ('switching', 'done')
            or not _text(marker.get('collection'))):
        raise StoreFault('writer', f'the file {file.name} that names the writer of this database is unreadable, so the command writes nothing')
    return marker


def marker_reason(marker):
    """The sentence for a marker that names another writer than its file, or None."""
    if marker['state'] == 'switching':
        return f"a change of the writer of the collection {marker['collection']} did not end: run kb/collection_load.py switch again"
    if marker['writer'] != 'sqlite':
        return (f"PostgreSQL is the writer of the collection {marker['collection']} (generation {marker['generation']}), and this "
                'file is its earlier copy')
    return None


def require_marker(path):
    """Stop a write to a file whose marker names another writer. The change of the writer itself uses this check: the server
    decides there. Each other program calls require_writer."""
    marker = read_writer(path)
    reason = marker and marker_reason(marker)
    if reason:
        raise StoreFault('writer', reason + ('' if marker['state'] == 'switching' else '. Write with kb/collection_load.py') + '. The command wrote nothing')


# The place of a database file

CATALOGUE = Path(__file__).resolve().with_name('mcp-catalog.json')      # the canonical aliases, with a path from the root of a checkout


def server_commands(alias):
    return f'kb/collection_load.py load, withdraw, correct-literal or sources, each with --kb {alias}'


class Place:
    """What the settings of a project, its catalogue and the files beside a database file say about this file.

    writer: sqlite, postgresql, parallel, unknown, or None when no setting and no marker names a writer. writer_file: the
    file that takes the writes. role: writer, earlier file, offline copy, other file, or None for an absent file and for a
    file of no collection. cause: the fault of a setting. reason: why this file takes no write, or None. advice: the
    sentence that names the command for the write."""

    def __init__(self, path):
        self.path, self.alias, self.collection, self.route, self.profile, self.writer = path, None, None, None, None, None
        self.writer_file, self.offline_copy, self.role, self.cause = None, None, None, None
        self.reason, self.advice = None, ''

    def copy_command(self):
        """The command that brings the present state of the server into a file."""
        alias = self.alias or 'ALIAS'
        if self.offline_copy is None:
            return f'kb/collection_load.py export --kb {alias} --to FILE'
        try:
            original = 'file_mode' in (read_writer(self.offline_copy) or {})       # refresh leaves the original file of a switch as it is
        except (OSError, ValueError):
            original = False
        return f"kb/collection_load.py refresh --kb {alias} {'--to FILE ' if original else ''}--save"


def _leads_to(path, other):
    """True when both paths name one file, or will name one file that does not exist yet."""
    if other is None:
        return False
    try:
        return os.path.samefile(path, other)
    except OSError:
        one, two = (Path(os.path.realpath(name)) for name in (path, other))
    if one == two:
        return True
    if _folded(one) != _folded(two) or os.path.lexists(one) or os.path.lexists(two):
        return False
    # The names differ in the letter case only. They name one file when the nearest existing folder takes both forms.
    folder, second = one.parent, two.parent
    while not folder.exists():
        folder, second = folder.parent, second.parent
    try:
        return os.path.samefile(folder, second) and _any_letter_case(folder)
    except OSError:
        return False


def _folded(path):
    """The text of a path for a file system without a difference between letter cases and between forms of one letter."""
    return unicodedata.normalize('NFC', str(path)).casefold()


def _any_letter_case(folder):
    """True when the file system finds an entry of the folder, or the folder, also with the other letter case of its name."""
    with os.scandir(folder) as entries:
        known = next((Path(entry.path) for entry in entries if entry.name.swapcase() != entry.name), folder)
    return known.name.swapcase() != known.name and os.path.lexists(known.with_name(known.name.swapcase())) and os.path.samefile(
        known, known.with_name(known.name.swapcase()))


def _catalogue_entries(file):
    """[(alias, file)] of a catalogue file with one JSON object."""
    entries = parse_json(file.read_text(encoding='utf-8'))
    if not isinstance(entries, dict):
        raise ValueError(f'{file.name} must hold one JSON object of aliases')
    rows = [(alias, item.get('path') if isinstance(item, dict) else item) for alias, item in entries.items()]
    return [(alias, name) for alias, name in rows if _text(name)]


def _catalogue(project, canonical):
    """([(alias, place of its file)] for a project, the fault of data.json or of the catalogue, or None)"""
    import settings
    places, fault = [(alias, settings.ROOT / name) for alias, name in canonical], None
    try:
        data, given = read_project_data(project_binding(project)), settings.value('MCP_CATALOG', '')
        if 'data_root' in data:
            places += [(alias, project / data['data_root'] / name) for alias, name in canonical]
        for file in ([project / data['catalog']] if 'catalog' in data else []) + ([settings.path('MCP_CATALOG', given)] if given else []):
            places += [(alias, file.parent / name) for alias, name in _catalogue_entries(file)]
    except (OSError, ValueError) as error:
        fault = f'the catalogue of the project is unreadable: {error}'
    return places, fault


def _checkout_place(real, name):
    """True for the place of a canonical file in a checkout: a second clone holds the same collection."""
    count = len(Path(name).parts)
    if len(real.parts) <= count or _folded(Path(*real.parts[-count:])) != _folded(Path(name)):
        return False
    root = Path(*real.parts[:-count])
    return os.path.lexists(root / '.git') and _leads_to(real, root / name)


def _stored_form(project, file):
    """The path of a file of the project with the letter case that its folders hold: a discovered alias comes from this path."""
    with suppress(OSError):
        folder = next((folder for folder in file.parents if os.path.samefile(folder, project)), None)
        if folder is not None:
            place = project
            for part in file.relative_to(folder).parts:
                names = os.listdir(place)
                place /= part if part in names else next(
                    (name for name in names if _folded(name) == _folded(part) and os.path.samefile(place / name, place / part)), part)
            return place
    return file


def _named_collections(paths):
    """The collections that the marker and the receipt of a file name. An unreadable file names none."""
    found = set()
    for path in paths:
        for file, form in ((writer_file(path), WRITER), (receipt_file(path), RECEIPT)):
            with suppress(OSError, ValueError):
                row = parse_json(file.read_text(encoding='utf-8'))
                if isinstance(row, dict) and row.get('format') == form and _text(row.get('collection')):
                    found.add(row['collection'])
    return found


def _projects(path, real, project):
    """The project of the command and the nearest project above the file, when they have the file storage.json."""
    folders = []
    with suppress(OSError):         # a removed working directory
        folders.append(Path(project) if project is not None else current_project())
    for file in (path, real):
        folders.append(next((folder for folder in file.parents if os.path.lexists(folder / '.engineering-skills' / 'storage.json')), None))
    found = [folder.resolve() for folder in folders if folder is not None and os.path.lexists(folder / '.engineering-skills' / 'storage.json')]
    return list(dict.fromkeys(found))


# The order of the decisions of require_writer: the first one that holds gives the reason.
_OTHER_FILE, _MARKER, _PARALLEL, _FAULT, _SERVER, _WRITES = range(6)


def _setting_places(path, real, project, collections):
    """[(decision, Place)] of each alias of one project that names the file."""
    canonical = _catalogue_entries(CATALOGUE)
    entries, fault = _catalogue(project, canonical)
    absent, sidefiles = not os.path.lexists(real), any((real.parent / name).is_file() for name in FOLDER_FILES)

    def beside(other):
        """True for a new file in the folder of the knowledge base of another file."""
        return absent and sidefiles and other is not None and _leads_to(real.parent, Path(other).parent)
    named = {alias: True for alias, file in entries if _leads_to(path, file)}
    named.update({alias: True for alias, name in canonical if _checkout_place(real, name)})
    near = {alias for alias, file in entries if beside(file)} | {
        alias for alias, name in canonical if absent and sidefiles and _checkout_place(real.parent / Path(name).name, name)}

    def place(alias, collection, writer, reason, advice='', **given):
        one = Place(path)
        one.alias, one.collection, one.writer, one.reason, one.advice = alias, collection, writer, reason, advice
        one.__dict__.update(given)
        return one
    try:
        settings = read_storage(project)
        forms = {path, real}
        if any(name.startswith('project.') for name in settings.get('collections', {})):
            forms.add(_stored_form(project, real))
        discovered = [name for name in {source_name(project, file) for file in forms} if name in settings.get('collections', {})]
        chosen = routes(settings, dict.fromkeys(alias for alias, _ in [*canonical, *entries]), discovered, project)
    except (OSError, ValueError) as error:
        cause = str(error)
        rows = [(_FAULT, place(alias, alias, 'unknown', f'the writer of the collection {alias} is unknown: {cause}', cause=cause)) for alias in named]
        return rows or [(_WRITES, place(None, None, None, None, cause=cause))]
    default, rows, unplaced = settings.get('default'), [], []
    known = {alias for alias, _ in entries}
    for alias, route in chosen.items():
        given = {name: value for name, value in (default if isinstance(default, dict) else {}).items() if name in ('route', 'profile')} \
            if route.source != 'no setting' else {}
        entry = settings.get('collections', {}).get(alias)
        given.update(entry if isinstance(entry, dict) else {})
        mode, collection = given.get('route'), given['collection'] if _text(given.get('collection')) else alias
        file, copy = (project / given[name] if _text(given.get(name)) else None for name in ('file', 'offline_copy'))
        if not (alias in named or alias in discovered or alias in near or _leads_to(path, file) or _leads_to(path, copy) or beside(file) or beside(copy)
                or collection in collections and (mode != 'sqlite' or file is not None)):
            if fault and mode is not None and mode != 'sqlite' and alias not in known:
                unplaced.append(alias)
            continue
        same = dict(route=mode if isinstance(mode, str) else None, profile=given['profile'] if _text(given.get('profile')) else None, offline_copy=copy,
                    role=None if absent else 'offline copy' if _leads_to(path, copy) else 'earlier file' if alias in named or alias in discovered else 'other file')
        if route.fault is None and mode == 'sqlite' and file is not None and not _leads_to(path, file):
            rows.append((_OTHER_FILE, place(alias, collection, 'sqlite', f'storage.json names the file {file} as the one database file of the collection '
                                            f'{collection}, and this file is another one', 'Give the file of storage.json to the command', writer_file=file, **same)))
        elif mode == 'parallel':
            rows.append((_PARALLEL, place(alias, collection, 'parallel', f'the collection {collection} has the route parallel, and this command uses one store only',
                                          f'These commands write both stores: {server_commands(alias)}, and kb/ingest_loop.py --kb {alias}', **{**same, 'role': same['role'] and 'writer'})))
        elif route.fault is not None:
            rows.append((_FAULT, place(alias, collection, 'unknown', f'the writer of the collection {collection} is unknown: {route.fault}', 'Correct storage.json',
                                       cause=str(route.fault), **same)))
        elif not route.local:
            rows.append((_SERVER, place(alias, collection, 'postgresql', f'PostgreSQL is the writer of the collection {collection} (storage.json gives the route '
                                        f'{mode}), and this file takes no write', f'Write with {server_commands(alias)}', **same)))
        elif route.source != 'no setting':
            rows.append((_WRITES, place(alias, collection, 'sqlite', None, writer_file=file or path, **{**same, 'role': same['role'] and 'writer'})))
    if unplaced and not rows:
        rows.append((_FAULT, place(None, None, 'unknown', f"storage.json names a server for {', '.join(unplaced)}, and {fault}. So the writer of this file is unknown",
                                   'Correct the catalogue', cause=fault)))
    return rows


def file_place(path, project=None):
    """The Place of a database file: its collection, its route and its writer. The call opens no connection and writes no file.

    It reads the marker FILE.writer.json, the receipt FILE.copy.json, and storage.json with the catalogue of two projects: the
    project of the command (project, or current_project), and the nearest project above the file. When one of them names another
    writer than this file, the Place names this writer. A sample (mini-NAME) belongs to no collection."""
    path = Path(path).absolute()
    real = Path(os.path.realpath(path))
    files, rows = list(dict.fromkeys([path, real])), []
    if not path.name.startswith('mini-') and not real.name.startswith('mini-'):
        collections = _named_collections(files)
        for folder in _projects(path, real, project):
            rows += _setting_places(path, real, folder, collections)
    decision, place = min(rows, key=lambda row: (row[0], row[1].writer is None, row[1].cause is None)) if rows else (_WRITES, Place(path))
    if decision < _MARKER:
        return place
    for file in files:
        try:
            marker = read_writer(file)
        except StoreFault:
            place.writer, place.writer_file, place.advice = 'unknown', None, ''
            place.reason = place.cause = f'the file {writer_file(file).name} that names the writer of this database is unreadable'
            return place
        if marker is None:
            continue
        reason = marker_reason(marker)
        if reason is None and place.writer is not None:
            continue
        place.collection, place.writer = marker['collection'], 'unknown' if marker['state'] == 'switching' else marker['writer']
        if os.path.lexists(real) and place.role is None:
            place.role = 'writer' if reason is None else 'earlier file' if 'file_mode' in marker else 'offline copy'
        if reason is None:
            place.writer_file = path
            continue
        place.writer_file, place.reason = None, reason
        place.cause = reason if marker['state'] == 'switching' else None
        place.advice = '' if marker['state'] == 'switching' else 'Write with ' + (server_commands(place.alias) if place.alias else 'kb/collection_load.py')
        return place
    return place


# The files that a command of kb/parallel_store.py writes now: this process also writes the server.
_BOTH_STORES = []


@contextmanager
def both_stores(path):
    """This process writes the file and the server collection of the route parallel in the block, so require_writer lets the file take the write."""
    _BOTH_STORES.append(Path(path).resolve())
    try:
        yield
    finally:
        _BOTH_STORES.pop()


NOTHING = 'The command wrote nothing'
KEPT = 'The open transaction wrote nothing, and the file keeps each earlier transaction of the command'


def require_writer(path, project=None, result=NOTHING):
    """Stop a write to a file whose collection has another writer, and the creation of a file for such a collection.

    Each program calls this function before its first change, also before a lock file. A connection of one_database.OneConnection
    with writer_path repeats the call under the lock of each transaction. project: see file_place. result: the last sentence
    of the refusal."""
    place = file_place(path, project)
    if place.reason is None or place.writer == 'parallel' and Path(path).resolve() in _BOTH_STORES:
        return
    parts = [place.reason, place.advice]
    if place.writer == 'postgresql' and not os.path.lexists(path):
        parts.append('This command brings a copy of the collection into a file: ' + place.copy_command())
    raise StoreFault('writer', '. '.join(part for part in [*parts, result] if part))


def unread_store(path, project=None):
    """The store that a reader of a file does not read, as the object of name_unread, or None when the file is the present writer
    and when nothing names another one."""
    row = dict.fromkeys(('read', 'role', 'not_read', 'collection', 'profile', 'reason', 'command'))
    row['read'] = str(path)
    try:
        place = file_place(path, project)
    except (OSError, ValueError) as error:
        return dict(row, reason=str(error))
    if place.reason is None and place.cause is None:
        return None
    server = place.writer in ('postgresql', 'parallel')
    return dict(row, role=place.role, collection=place.collection, profile=place.profile, reason=place.reason or place.cause,
                not_read='postgresql' if server else str(place.writer_file) if place.writer_file else None,
                command=place.copy_command() if place.writer == 'postgresql' else None)


def name_unread(path, project=None):
    """Write one JSON line to standard error when a reader of a file does not read the store that takes the writes."""
    row = unread_store(path, project)
    if row is not None:
        print(json.dumps(row, ensure_ascii=False), file=sys.stderr, flush=True)
    return row


# The settings of a project

def storage_file(project):
    return project_binding(project).with_name('storage.json')


def _settings(text, name='project storage.json'):
    try:
        data = parse_json(text)
    except ValueError as error:
        raise ValueError(f'{name} holds invalid JSON: {error}') from None
    if not isinstance(data, dict):
        raise ValueError(f'{name} must hold one JSON object')
    if type(data.get('version')) is not int or data['version'] != 1:
        raise ValueError(f'{name} must have the version 1')
    unknown = sorted(data.keys() - SETTINGS_FIELDS)
    if unknown:
        raise ValueError(f'{name} has unknown fields: ' + ', '.join(unknown))
    if 'project' in data and not _text(data['project']):
        raise ValueError(f'{name}: project must be a nonempty text')
    if not isinstance(data.get('collections', {}), dict):
        raise ValueError(f'{name}: collections must be an object of aliases')
    if not isinstance(data.get('all_from', []), list) or not all(map(_text, data.get('all_from', []))):
        raise ValueError(f'{name}: all_from must be a list of profile names')
    return data


def read_storage_text(project):
    """The text of storage.json, or None for a project without the file. The absent file costs one look at the disk."""
    path = storage_file(project)
    try:
        row = path.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return None
    if not stat.S_ISREG(row.st_mode):
        raise ValueError('project storage.json must be a regular file, not a link')
    try:
        return path.read_text(encoding='utf-8')
    except UnicodeDecodeError:
        raise ValueError('project storage.json is no UTF-8 text') from None


def read_storage(project):
    """The storage settings of a project, or {} without the file. A fault of the file raises ValueError and names the file."""
    text = read_storage_text(project)
    return {} if text is None else _settings(text)


# The connection profiles of the user

def profiles_file():
    return Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'engineering-skills' / 'postgresql.json'


def local_address(host):
    """True for the folder of a socket and for a loopback address."""
    if host.startswith('/') or host == 'localhost':
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _seconds(value):
    return type(value) in (int, float) and 0 <= value < 2**31


def profile_fault(name, item):
    """The fault of one profile as a text that names the field and never its value, or None."""
    if not isinstance(item, dict):
        return f'profile {name} must be an object'
    unknown = sorted(item.keys() - PROFILE_FIELDS)
    if unknown:
        return f'profile {name} has unknown fields: ' + ', '.join(unknown)
    row = {**PROFILE_DEFAULTS, **item}
    for field in ('host', 'database', 'user', 'schema'):
        if not _text(row.get(field)):
            return f'profile {name}: {field} must be a nonempty text'
    if ',' in row['host']:
        return f'profile {name}: host names one address'
    if type(row['port']) is not int or not 0 < row['port'] < 65536:
        return f'profile {name}: port must be a number from 1 to 65535'
    if row['sslmode'] not in TLS_MODES:
        return f'profile {name}: sslmode must be one of ' + ', '.join(TLS_MODES)
    if row['sslmode'] in PLAIN_MODES and not local_address(row['host']):
        return f'profile {name}: sslmode disable, allow and prefer are for a socket and a loopback address only'
    if 'sslrootcert' in row and not _text(row['sslrootcert']):
        return f'profile {name}: sslrootcert must be a path'
    for field in SECONDS:
        if not _seconds(row[field]):
            return f"profile {name}: {field} must be a number of seconds, and 0 sets no {'wait' if field.startswith(('test', 'repeat')) else 'limit'}"
    secret = row.get('password')
    if secret is not None and not (isinstance(secret, dict) and len(secret) == 1 and secret.keys() <= {'file', 'env'}
                                   and all(map(_text, secret.values()))):
        return f'profile {name}: password must be {{"file": PATH}} or {{"env": NAME}}, and never the password itself'
    programs = row.get('programs', {})
    if not isinstance(programs, dict) or programs.keys() - set(PROGRAMS) or not all(isinstance(words, list) and words and all(map(_text, words)) for words in programs.values()):
        return f'profile {name}: programs must give a list of words for ' + ' and '.join(PROGRAMS)
    return None


def read_profiles():
    """Each profile of postgresql.json with its defaults, or a StoreFault in the place of an invalid one."""
    path = profiles_file()
    try:
        data = parse_json(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    except OSError:
        raise StoreFault('profile', 'the user file postgresql.json gives no read access') from None
    except ValueError:
        raise StoreFault('profile', 'the user file postgresql.json holds invalid JSON') from None
    if (not isinstance(data, dict) or data.keys() - {'version', 'profiles'} or type(data.get('version')) is not int
            or data['version'] != 1 or not isinstance(data.get('profiles', {}), dict)):
        raise StoreFault('profile', 'the user file postgresql.json must hold version 1 and the object profiles')
    result = {}
    for name, item in data.get('profiles', {}).items():
        fault = profile_fault(name, item)
        result[name] = StoreFault('profile', fault) if fault else {**PROFILE_DEFAULTS, **item, 'name': name}
    return result


def profile_password(profile):
    """The password of a profile, read for each connection, or None when the profile names none."""
    source, name = profile.get('password'), profile['name']
    if source is None:
        return None
    if 'env' in source:
        value = os.environ.get(source['env'])
        if not value:
            raise StoreFault('profile', f'profile {name}: the environment variable of password has no value')
        return value
    path = profiles_file().parent / Path(source['file']).expanduser()
    try:
        row = path.stat()
        if not stat.S_ISREG(row.st_mode):
            raise StoreFault('profile', f'profile {name}: the file of password is not a regular file')
        if row.st_mode & 0o077:
            raise StoreFault('profile', f'profile {name}: other users can read the file of password; set its mode to 600')
        value = path.read_text(encoding='utf-8').rstrip('\r\n')
    except (OSError, UnicodeDecodeError):
        raise StoreFault('profile', f'profile {name}: the file of password gives no text') from None
    if not value:
        raise StoreFault('profile', f'profile {name}: the file of password is empty')
    return value


# The route of each alias

class Route:
    """The choice for one alias. fault holds the StoreFault of an invalid choice, and such a route opens no copy."""

    def __init__(self, kb, route='sqlite', *, collection=None, profile=None, offline_copy=None, source='no setting', fault=None,
                 file=None, permitted_age=None, setting=None):
        self.setting = setting or route         # the route that the setting names: the server part of parallel is a route postgresql
        self.kb, self.route, self.collection, self.profile = kb, route, collection or kb, profile
        self.offline_copy, self.source, self.fault, self.file = offline_copy, source, fault, file
        self.permitted_age = permitted_age or dict.fromkeys(USES, PERMITTED_AGE_HOURS)

    @property
    def local(self):
        """True when a file of the catalogue answers. The route parallel reads this file and a server collection."""
        return self.fault is None and self.route in ('sqlite', 'parallel')

    def stamp(self):
        return [self.kb, self.route, self.collection, self.profile, str(self.offline_copy), str(self.fault or ''),
                *([str(self.file)] if self.file else [])]


def permitted_age(*given):
    """{use: hours} from the values of default and of the entry, or None for an invalid value."""
    found = dict.fromkeys(USES, PERMITTED_AGE_HOURS)
    for value in given:
        value = dict.fromkeys(USES, value) if not isinstance(value, dict) else value
        if not value or value.keys() - set(USES) or not all(
                type(hours) in (int, float) and 0 <= hours < math.inf for hours in value.values()):
            return None
        found.update(value)
    return found


def entry_route(alias, entry, source, default=None, project=None):
    """The route of one entry of storage.json. default gives the route and the profile that the entry leaves out."""
    def refused(reason):
        return Route(alias, source=source, fault=StoreFault('profile', f'storage.json, {source}: {reason}'))
    if not isinstance(entry, dict):
        return refused('the choice must be an object')
    unknown = sorted(entry.keys() - ENTRY_FIELDS)
    if unknown:
        return refused('unknown fields: ' + ', '.join(unknown))
    given = {**{name: value for name, value in (default or {}).items() if name in ('route', 'profile')}, **entry}
    if given.get('route') not in ROUTES:
        return refused('route must be one of ' + ', '.join(ROUTES))
    ages = permitted_age(*(row['permitted_age_hours'] for row in (default or {}, entry) if 'permitted_age_hours' in row))
    if ages is None:
        return refused('permitted_age_hours must be a number of hours, or an object with ' + ', '.join(USES) + ' and a number of hours for each')
    for name in ENTRY_FIELDS - {'route', 'permitted_age_hours'}:
        if name in given and not _text(given[name]):
            return refused(f'{name} must be a nonempty text')
    if given['route'] != 'sqlite' and 'profile' not in given:
        return refused('the route needs the name of a profile')
    if 'file' in given and given['route'] not in ('sqlite', 'parallel'):
        return refused('only the routes sqlite and parallel take file')
    if 'offline_copy' in given and given['route'] != 'postgresql-or-offline-copy':
        return refused('only the route postgresql-or-offline-copy takes offline_copy')
    offline, file = given.get('offline_copy'), given.get('file')
    return Route(alias, given['route'], collection=given.get('collection'), profile=given.get('profile'), source=source,
                 permitted_age=ages, offline_copy=None if offline is None else Path(project or '.') / offline, file=None if file is None else Path(project or '.') / file)


def routes(settings, aliases, discovered=(), project=None):
    """{alias: Route}. aliases holds the names that default covers, and discovered the names that only an entry covers."""
    entries, default, result = settings.get('collections', {}), settings.get('default'), {}
    base = default if isinstance(default, dict) else {}
    known = {alias.casefold(): alias for alias in (*aliases, *discovered)}
    for alias, entry in entries.items():
        route = entry_route(alias, entry, 'collections', base, project)
        if not ALIAS.fullmatch(alias) or alias.casefold() == 'engineering-resources':
            route.fault = StoreFault('profile', 'storage.json, collections: the alias has an invalid or a retired name')
        elif known.setdefault(alias.casefold(), alias) != alias:
            route.fault = StoreFault('profile', f'storage.json, collections: the alias differs only in case from {known[alias.casefold()]}')
        elif route.local and route.file is None and alias not in aliases and alias not in discovered:
            route.fault = StoreFault('absent', 'storage.json gives the route ' + route.route + ', and the catalogue holds no file of this alias')
        result[alias] = route
    for alias in aliases:
        if alias not in result:
            result[alias] = Route(alias) if default is None else entry_route(alias, default, 'default', None, project)
            if isinstance(default, dict) and default.keys() & {'collection', 'offline_copy', 'file'}:
                result[alias].fault = StoreFault('profile', 'storage.json, default: only an entry of collections takes collection, offline_copy and file')
    for alias in discovered:
        result.setdefault(alias, Route(alias))
    first = {}
    for alias, route in result.items():
        if route.fault is None and route.route != 'sqlite':
            other = first.setdefault((route.profile, route.collection), alias)
            if other != alias:
                route.fault = StoreFault('profile', f'storage.json: the alias {other} names the same collection of profile {route.profile}')
    return result


# The copy that answers

class Copy:
    """One copy of a collection, or the reason why no copy answers. passed_over names the other copies that exist."""

    def __init__(self, route, name=None, *, path=None, server=None, reason='', cause=None, passed_over=(), revision=None,
                 refreshed_at=None, fault=None, project=None):
        self.route, self.name, self.path, self.server, self.reason, self.cause = route, name, path, server, reason, cause
        self.passed_over, self.revision, self.refreshed_at, self.fault = list(passed_over), revision, refreshed_at, fault
        self.project = project
        # age: the keys of an offline copy. outage: the keys of a reply without the server. returned: the first reply of the server after an outage.
        self.age, self.outage, self.returned, self.stamp = {}, {}, None, None

    def unchanged(self):
        """True while the file of the offline copy is the one that its receipt described."""
        return self.stamp is None or path_stamp(self.path) == self.stamp

    def refuse(self, error, cause):
        """The selected file gives no answer. The reply keeps the text of the error."""
        if self.name == 'offline_copy':
            self.passed_over.insert(0, dict(name='offline_copy', cause='receipt', reason=str(error)))
        else:
            self.cause = cause
        self.name, self.revision, self.refreshed_at, self.reason = None, None, None, str(error)

    def identity(self):
        """The parts that a page snapshot covers: a page of another copy or another project does not continue."""
        return [self.name, self.project, self.route.collection, self.route.profile if self.server else None]

    def public(self, file_revision=None):
        """The key copy of a reply. file_revision is the revision that the catalogue gives for an open file."""
        row = dict(name=self.name, collection=self.route.collection, revision=self.revision or (file_revision if self.name else None),
                   reason=self.reason, cause=self.cause)
        if self.name == 'postgresql':
            row['profile'] = self.route.profile
            if self.server is not None:
                row['requests'] = self.server.requests
            if self.returned is not None:
                row['returned'] = self.returned
            return row
        if self.name == 'offline_copy':
            row.update(refreshed_at=self.refreshed_at, **self.age)
        row.update(self.outage)
        return row


def same_file(path, others):
    """True when a path of others leads to the file at path."""
    for other in others:
        try:
            if other is not None and (path == other or os.path.samefile(path, other)):
                return True
        except OSError:
            continue
    return False


def is_sample(path, samples=()):
    """True for a mini-* file, for a sample file of the catalogue under another name, and for a copy of its bytes."""
    if path.name.startswith('mini-') or same_file(path, samples):
        return True
    for sample in samples:
        try:
            if path.stat().st_size == sample.stat().st_size and filecmp.cmp(path, sample, shallow=False):
                return True
        except OSError:
            continue
    return False


def receipt_file(path):
    return path.with_name(path.name + '.copy.json')


def path_stamp(path):
    """The place, size and times of a file, or None for an absent one."""
    try:
        row = path.stat()
    except OSError:
        return None
    return [row.st_dev, row.st_ino, row.st_size, row.st_mtime_ns, row.st_ctime_ns]


def file_sha256(path):
    total = hashlib.sha256()
    with open(path, 'rb') as file:
        while part := file.read(1 << 20):
            total.update(part)
    return total.hexdigest()


def file_digest(path):
    """The SHA-256 of a file. The user cache keeps it with the stamp of the file, so an unchanged file is read once."""
    stamp, kept = path_stamp(path), stored_path(path, '.sha256.json')
    try:
        known = json.loads(kept.read_text(encoding='utf-8'))
        if known['stamp'] == stamp:
            return known['sha256']
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        value = file_sha256(path)
    except OSError:
        return None
    if path_stamp(path) == stamp:
        with suppress(OSError):
            store_cache(kept, json.dumps(dict(stamp=stamp, sha256=value)).encode())
    return value


REFRESH_SECONDS = 32        # a reader tests a file that a refresh writes again during this time


def write_mark(head):
    """The text that names one write of a file: the change counter and the application ID of the first 100 bytes of SQLite. A
    refresh gives each write its own random application ID, and each later write of any program raises the counter."""
    return (head[24:28] + head[68:72]).hex()


def describes(part, path):
    """True when a part of a receipt describes the content of the file at path: its size, then its write_mark and its sha256."""
    try:
        with open(path, 'rb') as file:
            head = file.read(100)
            size = os.fstat(file.fileno()).st_size
    except OSError:
        return False
    return (part.get('bytes') == size and ('write_mark' not in part or part['write_mark'] == write_mark(head))
            and part.get('sha256', '') in ('', file_digest(path)))


def offline_copy(route, samples=(), seconds=REFRESH_SECONDS):
    """The receipt of a valid offline copy of a route. Another file raises a StoreFault with the cause absent, sample or receipt.

    A refresh writes into the file in one transaction. A stopped refresh gives the earlier content back first, and a reader
    that meets the end of a running one tests the file again. seconds: the time for these tests, and 0 sets no limit."""
    path = route.offline_copy
    state = lambda: path and (path_stamp(path), path_stamp(receipt_file(path)))
    wait, waited = 0.05, 0
    while True:
        if path is not None:
            end_stopped_write(path)
        before = state()
        try:
            return _offline_copy(route, samples)
        except StoreFault as fault:
            if fault.cause != 'receipt' or seconds and waited >= seconds or before == state() and not os.path.exists(f'{path}-journal'):
                raise
        time.sleep(wait)
        wait, waited = min(2 * wait, 1.6), waited + wait


def _offline_copy(route, samples):
    path = route.offline_copy
    if path is None:
        raise StoreFault('absent', 'the setting names no offline copy')
    try:
        if path.absolute() != path.resolve() or not stat.S_ISREG(path.lstat().st_mode):
            raise StoreFault('absent', 'the offline copy is no direct regular file')
    except OSError:
        raise StoreFault('absent', 'the file of the offline copy is absent') from None
    if is_sample(path, samples):
        raise StoreFault('sample', 'a sample file is never an offline copy')
    file = receipt_file(path)
    try:
        if not stat.S_ISREG(file.lstat().st_mode):
            raise StoreFault('receipt', 'the receipt of the offline copy is no regular file')
        receipt = parse_json(file.read_text(encoding='utf-8'))
    except OSError:
        raise StoreFault('receipt', 'the offline copy has no receipt FILE.copy.json') from None
    except StoreFault:
        raise
    except ValueError:
        raise StoreFault('receipt', 'the receipt of the offline copy holds invalid JSON') from None
    if not isinstance(receipt, dict) or receipt.get('format') != RECEIPT or type(receipt.get('version')) is not int or receipt['version'] != 1:
        raise StoreFault('receipt', f'the receipt of the offline copy must have the format {RECEIPT} and the version 1')
    if receipt.get('collection') != route.collection:
        raise StoreFault('receipt', 'the receipt of the offline copy names another collection')
    if receipt.get('coverage') != 'complete':
        raise StoreFault('receipt', 'the receipt states no complete coverage of the collection')
    if not _text(receipt.get('revision')):
        raise StoreFault('receipt', 'the receipt of the offline copy names no revision')
    try:
        datetime.fromisoformat(receipt.get('refreshed_at'))
    except (TypeError, ValueError):
        raise StoreFault('receipt', 'the receipt of the offline copy gives no valid time in refreshed_at') from None
    stamp = path_stamp(path)
    # During a refresh the receipt names the new content and, in the key earlier, the content that it replaces.
    parts = [part for part in (receipt, receipt.get('earlier')) if isinstance(part, dict) and _text(part.get('revision'))
             and _text(part.get('refreshed_at')) and stamp
             and type(part.get('bytes')) is int and part['bytes'] == stamp[2]]
    if not parts:
        raise StoreFault('receipt', 'the size of the offline copy differs from its receipt')
    found = next((part for part in parts if describes(part, path)), None)
    if found is None:
        raise StoreFault('receipt', 'the content of the offline copy differs from the SHA-256 of its receipt')
    return dict(found, verified=next((test for test in ('sha256', 'write_mark') if test in found), 'size'), stamp=stamp)


def connect_collection(profile, collection):
    """Open one server collection. The driver module loads here and nowhere else.

    A line that ends during the opening is no confirmed outage: the opening starts again, RUNS times at most."""
    import postgres_store
    for run in range(1, RUNS + 1):
        try:
            return postgres_store.Collection(profile, collection)
        except StoreFault as fault:
            if fault.cause != 'outage' or 'outage' in profile or run == RUNS:
                raise


def server_profile(name, profiles):
    if isinstance(profiles, StoreFault):
        raise profiles
    profile = profiles.get(name)
    if profile is None:
        raise StoreFault('profile', f'the user file postgresql.json holds no profile {name}')
    if isinstance(profile, StoreFault):
        raise profile
    return profile


def earlier_state(file):
    """A sentence for a file that another writer left behind, or an empty text."""
    try:
        marker = read_writer(file) if file is not None else None
    except StoreFault as fault:
        return f' {fault}.'
    if marker is None or marker['writer'] == 'sqlite':
        return ''
    return f" PostgreSQL is the writer of the collection {marker['collection']}, so this file holds an earlier state."


def file_copies(file, complete, samples):
    """(name, path) of each present file of an alias: the selected file, the complete file and its sample file."""
    found = {}
    for path in (file, complete, complete and complete.with_name('mini-' + complete.name)):
        if path is not None and path not in found and os.path.lexists(path):
            found[path] = 'sample_file' if path.name.startswith('mini-') or same_file(path, samples) else 'complete_file'
    return [(name, path) for path, name in found.items()]


def age_of(receipt, route, use):
    """The age of an offline copy for one use, and what the copy does not give. No age refuses a copy."""
    from storage_state import moment_of, now
    hours, permitted = (now() - moment_of(receipt['refreshed_at'])).total_seconds() / 3600, route.permitted_age[use]
    operations = receipt.get('operations')
    absent = operations.get('absent') if isinstance(operations, dict) else None
    return dict(age_hours=None if hours < 0 else round(hours, 2), use=use, permitted_age_hours=permitted,
                age_state='unknown' if hours < 0 else 'older' if hours > permitted else 'within', verified=receipt['verified'],
                absent_operations=absent if isinstance(absent, list) else list(WRITE_OPERATIONS))


def resolve_copy(route, file=None, *, complete=None, samples=(), connect=None, project=None, use='search'):
    """Select the one copy of a collection that answers.

    file is the file that the catalogue selects for the alias, and complete the place of the complete file. connect(route)
    opens the server collection and raises a StoreFault. Without connect the call opens no connection and says so. Only an
    outage, and a server that is not the known one, permit the offline copy (FALLBACK_CAUSES).
    """
    files = file_copies(file, complete, samples)
    if route.fault is not None:
        return Copy(route, reason=str(route.fault), cause=route.fault.cause, fault=route.fault, project=project, passed_over=[
            dict(name=name, cause='route', reason='the invalid setting opens no copy') for name, _ in files])
    if route.local:
        chosen = 'no setting names this collection' if route.source == 'no setting' else f'storage.json, {route.source}, gives the route {route.route}'
        name = next((name for name, path in files if path == file), 'complete_file')
        if route.file is not None:
            chosen += ' and its file'
        others = [dict(name=other, cause='sample' if other == 'sample_file' else 'route', reason='the complete file answers' if
                       other == 'sample_file' else 'the catalogue selects another file') for other, path in files if path != file]
        if name == 'sample_file' and complete is not None and complete != file:
            return Copy(route, name, path=file, cause='absent', project=project, passed_over=others, reason=(
                f'{chosen}. The complete file is absent, so its sample file answers. An empty result does not show that the '
                'complete collection has no record.'))
        text = ('The file is a sample. An empty result does not show that the complete collection has no record.'
                if name == 'sample_file' else 'The complete file answers.' + earlier_state(file))
        return Copy(route, name, path=file, reason=f'{chosen}. {text}', project=project, passed_over=others)
    excluded = [dict(name=name, cause='route', reason=f'the setting gives the route {route.route}, which reads no local file of the '
                                                      'catalogue') for name, _ in files if name]
    fallback = route.route == 'postgresql-or-offline-copy'
    unused = ([dict(name='offline_copy', cause='route', reason='the server is the first copy of the route')]
              if fallback and route.offline_copy is not None and os.path.lexists(route.offline_copy) else [])
    chosen = f'storage.json, {route.source}, gives the route {route.setting}'
    if connect is None:
        return Copy(route, 'postgresql', project=project, passed_over=unused + excluded, reason=(
            f'{chosen}. This command opened no connection: storage check tests the server.'))
    try:
        server = connect(route)
    except StoreFault as fault:
        if fault.cause not in FALLBACK_CAUSES or not fallback:
            return Copy(route, reason=str(fault), cause=fault.cause, fault=fault, project=project, passed_over=[
                {**row, 'reason': 'only an outage of the server permits the offline copy'} for row in unused] + excluded)
        try:
            receipt = offline_copy(route, samples)
        except StoreFault as other:
            text = f'{fault}. Offline copy: {other}'
            return Copy(route, reason=text, cause=fault.cause, fault=StoreFault(fault.cause, text), project=project,
                        passed_over=[dict(name='offline_copy', cause=other.cause, reason=str(other))] + excluded)
        copy = Copy(route, 'offline_copy', path=route.offline_copy, revision=receipt['revision'], cause=fault.cause, project=project,
                    refreshed_at=receipt['refreshed_at'], passed_over=excluded,
                    reason=f"{fault}. The offline copy of {receipt['refreshed_at']} answers.")
        copy.age, copy.stamp = age_of(receipt, route, use), receipt['stamp']
        if copy.age['age_state'] == 'older':
            copy.reason += f" It is {copy.age['age_hours']:g} h old, and the setting permits {copy.age['permitted_age_hours']:g} h for the use {use}."
        return copy
    return Copy(route, 'postgresql', server=server, revision=server.revision, project=project, passed_over=unused + excluded,
                reason=f'{chosen}, and the server answers.')


def lock_wait(seconds=None):
    """The timeout of sqlite3.connect: the time that a connection waits for the lock of another program on the file.

    None gives the default of lock_seconds. 0 gives the greatest value of SQLite, 24 days, which stands for no limit."""
    most = (2**31 - 1) // 1000
    return min((PROFILE_DEFAULTS['lock_seconds'] if seconds is None else seconds) or most, most)


def lock_seconds(text):
    """The value of the option --lock-seconds."""
    value = float(text)
    if not 0 <= value < math.inf:
        raise ValueError(text)
    return value


def lock_option(parser):
    parser.add_argument('--lock-seconds', type=lock_seconds, metavar='N', help=(
        f"wait at most N seconds for the lock of another program on the file; default {PROFILE_DEFAULTS['lock_seconds']}, and 0 sets no limit"))


def open_collection(source, purpose='answer', *, options='', timeout=None):
    """Open one collection for a read. source is a Copy or the path of a file.

    answer: the connection of the catalogue tools. check: the connection of the file checks. case: a connection that can
    hold temporary tables. statistics: options are the further URI options of kb_stats_readers.Reader, and timeout is the
    argument of lock_wait. A server copy gives
    its postgres_store.Collection for the purposes answer and statistics.
    """
    if isinstance(source, Copy):
        if source.server is not None:
            return source.server
        source = source.path
    if purpose == 'statistics':
        return sqlite3.connect(Path(source).resolve().as_uri() + '?mode=ro' + options, uri=True, timeout=lock_wait(timeout))
    if purpose not in ('answer', 'check', 'case'):
        raise ValueError('unknown purpose of a collection')
    db = dbopen(source)
    if purpose != 'check':
        db.execute(f"PRAGMA query_only={'OFF' if purpose == 'case' else 'ON'}")
        db.execute('PRAGMA trusted_schema=OFF')
        if os.path.lexists(receipt_file(Path(source))):     # an offline copy: a published rule waits for the activation of the project
            from publication import withhold_file
            withhold_file(db, source, current_project())
    return db


def refusal_cause(error, denied=False):
    """The cause for a file that the catalogue refuses."""
    text = str(error)
    if denied or isinstance(error, PermissionError):
        return 'permission'
    if isinstance(error, FileNotFoundError) or any(part in text for part in (
            'missing file', 'no designated canonical', 'lacks a Git', 'is unavailable')):
        return 'absent'
    return 'permission' if isinstance(error, OSError) or 'unable to open' in text else 'schema'


class Attempt:
    """One run of a call. A line that ends during the call starts the call again, so a reply never joins two states of a store.

    use: one of USES. excluded: {profile: text} of the profiles that count as an outage in this run."""

    def __init__(self, use='search', number=1, excluded=None):
        self.use, self.number, self.excluded = use, number, excluded or {}
        self.servers, self.replaced = [], False     # (profile name, server collection, function that tests its offline copy)

    def next(self):
        """The next run, or None when the result of this run stands.

        The second run opens a new line. A line that ends again, and an address without an answer, are an outage: an offline
        copy then answers for the profile. Without such a copy the present result stands."""
        lost = {name: server for name, server, _ in self.servers if server.session.lost}
        if self.number == RUNS or not (lost or self.replaced):
            return None
        gone = {name: str(server.session.lost) for name, server in lost.items() if self.number == RUNS - 1 or server.session.profile.get('silent')}
        if lost and lost.keys() == gone.keys() and not any(eligible() for name, _, eligible in self.servers if name in gone):
            return None
        return Attempt(self.use, self.number + 1, {**self.excluded, **gone})


# (state file, collection) -> start of the outage in which another copy or no copy answered this process.
_WITHOUT_SERVER = {}


class Storage:
    """The storage settings of one project for one call. False for a project without storage.json, except in a report."""

    def __init__(self, project, *, report=False):
        self.project, self.report = project, report
        self.text = None if project is None else read_storage_text(project)
        self.settings = {} if self.text is None else _settings(self.text)
        self.identity = self.settings.get('project') or str(project)
        self.routes, self.samples, self.complete = {}, [], {}
        self._profiles, self.unlisted, self._states, self.attempt, self.test_now = None, [], {}, Attempt(), False

    def __bool__(self):
        return self.report or self.text is not None

    def for_call(self, attempt=None):
        """The same settings and routes with profiles and states that the next call reads again."""
        other = object.__new__(Storage)
        other.__dict__.update(self.__dict__, routes=dict(self.routes), _profiles=None, unlisted=[], _states={}, attempt=attempt or Attempt())
        return other

    @property
    def profiles(self):
        if self._profiles is None:
            try:
                self._profiles = read_profiles()
            except StoreFault as fault:
                self._profiles = fault
        return self._profiles

    def plan(self, named, paths, discoveries, complete):
        """Give each alias its route. Add the server collections to paths, and take out the files of a server route.

        named: the aliases of the canonical and the project catalogue. complete: {alias: place of the complete file}."""
        self.complete = complete
        self.samples = [path.with_name('mini-' + path.name) for path in complete.values()]
        self.routes = routes(self.settings, list(named), list(discoveries), self.project)
        held = []
        for alias, route in self.routes.items():
            if route.local and route.file is not None:      # the file that answers in the place of the file of the catalogue
                held += [paths.get(alias), route.file]
                paths[alias] = route.file
            if not route.local:
                place = complete.get(alias)
                held += [paths.get(alias), place, place and place.with_name('mini-' + place.name), route.offline_copy]
        for alias in list(discoveries):
            if self.routes[alias].source == 'no setting' and same_file(paths[alias], held):
                del discoveries[alias], paths[alias], self.routes[alias]
        for alias in self.routes:
            paths.setdefault(alias, None)

    def list_all(self, paths):
        """Add each collection that the profiles of all_from can read. A profile without a list gives one row with its cause."""
        import postgres_store
        for name in dict.fromkeys(self.settings.get('all_from', ())):
            named = {route.collection for route in self.routes.values() if route.profile == name}
            try:
                found = postgres_store.collections(server_profile(name, self.profiles))
            except StoreFault as fault:
                for route in [route for route in self.routes.values() if route.profile == name and self.state(route)]:
                    self.state(route).denied(route.collection, fault.cause)
                self.unlisted.append(f'the list of profile {name} is unavailable: {fault}')
                self.add(f'{name}.all_from', name, None, paths, StoreFault(fault.cause, self.unlisted[-1]))
                continue
            for collection in found:
                if collection in named:
                    continue
                alias = re.sub(r'[^A-Za-z0-9_.-]', '.', collection)
                if not ALIAS.fullmatch(alias):
                    alias = self.short(name, collection)
                other = next((known for known in paths if known.casefold() == alias.casefold()), None)
                if other is not None:
                    self.add(self.short(name, collection), name, collection, paths, StoreFault('profile', (
                        f'the alias {other} exists already; an entry of collections in storage.json can give the collection '
                        f'{collection} of profile {name} another alias')))
                else:
                    self.add(alias, name, collection, paths)

    @staticmethod
    def short(profile, collection):
        label = re.sub(r'[^A-Za-z0-9_-]', '-', profile)[:40].lstrip('-_') or 'profile'
        return f'{label}.{hashlib.sha256(collection.encode()).hexdigest()[:16]}'

    def add(self, alias, profile, collection, paths, fault=None):
        self.routes[alias] = Route(alias, 'postgresql', collection=collection, profile=profile, source='all_from', fault=fault)
        paths[alias] = None

    def needs_list(self, aliases, paths):
        """True when a call for these aliases (None: each one) needs the list of the server collections."""
        return bool(self.settings.get('all_from')) and (aliases is None or any(alias not in paths for alias in aliases))

    def server_of(self, route):
        """The Copy of the server collection of a route parallel (kb/parallel_read.py)."""
        server = Route(route.kb, 'postgresql', collection=route.collection, profile=route.profile, source=route.source, setting=route.route)
        copy = resolve_copy(server, connect=self.connect, project=self.identity, use=self.attempt.use)
        self.note(copy)
        return copy

    def resolve(self, alias, file, *, connect=True):
        route = self.routes.get(alias) or Route(alias)
        copy = resolve_copy(route, file, complete=self.complete.get(alias), samples=self.samples, connect=self.connect if connect else None,
                            project=self.identity, use=self.attempt.use)
        if connect and route.fault is None and not route.local:
            self.note(copy)
        return copy

    # The state of the servers (kb/storage_state.py)

    def state(self, route):
        """The state of the profile of a route, read once for each call, or None for an invalid profile."""
        from storage_state import ProfileState
        if route.profile not in self._states:
            try:
                self._states[route.profile] = ProfileState(server_profile(route.profile, self.profiles))
            except StoreFault:
                return None
        return self._states[route.profile]

    def eligible(self, route):
        """True when an outage lets the offline copy of the route answer."""
        state = self.state(route)
        if route.route != 'postgresql-or-offline-copy' or state is None or state.denial(route.collection):
            return False
        try:
            return bool(offline_copy(route, self.samples))
        except StoreFault:
            return False

    def later_copy(self, route, revision):
        """The revision of the offline copy when it is later than the one of the server and the copy is valid, or None."""
        from storage_state import earlier
        if route.route != 'postgresql-or-offline-copy' or route.offline_copy is None:
            return None
        try:        # the receipt first: the check of the copy can read the complete file
            receipt = parse_json(receipt_file(route.offline_copy).read_text(encoding='utf-8'))
            if not isinstance(receipt, dict) or not _text(receipt.get('revision')) or not earlier(revision, receipt['revision']):
                return None
            found = offline_copy(route, self.samples)['revision']
        except (OSError, ValueError):
            return None
        return found if earlier(revision, found) else None

    def connect(self, route):
        """Open the server collection of a route, or raise the StoreFault that says why another copy or no copy answers.

        During a known outage the server gets its next test after a wait, when an offline copy can answer in the meantime."""
        profile, state = server_profile(route.profile, self.profiles), self.state(route)
        name = route.profile
        if name in self.attempt.excluded:
            profile.setdefault('outage', self.attempt.excluded[name])
        elif 'outage' not in profile and not self.test_now:
            outage = state.waiting()
            if outage is not None and self.eligible(route):
                raise StoreFault('outage', f"the server of profile {name} gave no answer since {outage['since']}. Its next test is at {outage['next_test_at']}")
        try:
            server = connect_collection(profile, route.collection)
        except StoreFault as fault:
            if fault.cause == 'outage':
                if not profile.get('counted'):
                    profile['counted'] = True
                    state.failed()
                denial = state.denial(route.collection) if route.route == 'postgresql-or-offline-copy' else None
                if denial:
                    raise StoreFault(denial['cause'], (f"{fault}. Its last answer of {denial['at']} refused this identity, so no offline copy "
                                                       'answers')) from None
            state.denied(route.collection, fault.cause)
            raise
        server.project = self.project
        difference = state.difference(route.collection, server.identity, server.revision, self.later_copy(route, server.revision))
        if difference and self.eligible(route):
            server.close()
            raise StoreFault(difference[0], f'the server of profile {name} answers, but {difference[1]}. The command storage accept takes the present server')
        known = state.collection(route.collection)
        ended = state.answered(route.collection, server.identity, server.revision, denied=server.denied)
        earlier_answer = _WITHOUT_SERVER.pop((state.path, route.collection), None)
        since = ended['since'] if ended else earlier_answer or profile.get('returned')
        if since:
            profile['returned'] = since
        if since or difference:
            server.returned = self.returned(route, since, difference, [
                name for name, value in (('identity', server.identity), ('revision', server.revision)) if not value or not known.get(name)])
        self.attempt.servers.append((name, server, lambda: self.eligible(route)))
        return server

    def returned(self, route, since, difference, not_verified):
        """The key returned of the first reply of the server: the service and the end of the settlement are two facts."""
        from storage_state import now, text_of
        pending = self.pending(route)
        return dict(outage_since=since, returned_at=text_of(now()), settlement='open' if pending else 'complete', pending_writes=pending,
                    **({'difference': dict(cause=difference[0], reason=difference[1])} if difference else {}),
                    **({'not_verified': not_verified} if not_verified else {}))

    def pending(self, route):
        from storage_state import pending
        return [] if self.project is None else pending(self.project, route.collection)

    def note(self, copy):
        """Give a resolved copy the facts on the outage."""
        route, state = copy.route, self.state(copy.route)
        if copy.server is not None:
            copy.returned = copy.server.returned
        elif state is not None and (copy.name == 'offline_copy' or copy.cause in FALLBACK_CAUSES):
            outage = state.outage()
            copy.outage = dict(last_server_revision=state.collection(route.collection).get('revision'), pending_writes=self.pending(route), outage=outage)
            if outage:
                _WITHOUT_SERVER[state.path, route.collection] = outage['since']

    def report_state(self, alias):
        """The key state of storage show and check. The call opens no connection."""
        route = self.routes[alias]
        state, pending = self.state(route), self.pending(route)
        return dict(outage=state and state.outage(), last_outage=state and state.row['last_outage'], pending_writes=pending,
                    settlement='open' if pending else 'complete')

    def accept(self, alias, *, save=False):
        """Take the present server of an alias as the known one."""
        route = self.routes[alias]
        if route.fault is not None:
            raise route.fault
        if route.local:
            raise ValueError(f'{alias} reads a file: storage accept is for a route with a server')
        profile, state = server_profile(route.profile, self.profiles), self.state(route)
        try:
            server = connect_collection(profile, route.collection)
        except StoreFault as fault:
            state.denied(route.collection, fault.cause)
            raise
        server.close()
        before = state.collection(route.collection).get('revision')
        if save:
            state.answered(route.collection, server.identity, server.revision, accept=True, ends=False, denied=server.denied, copy=self.later_copy(route, server.revision))
            state.test_now()
            if not state.stored:
                raise ValueError('the state folder of the user refuses a write, so no server is known')
        return dict(kb=alias, saved=save, before=dict(revision=before), after=dict(revision=server.revision))


# The command kb/resources.py storage

def change_settings(project, alias, entry=None, *, save=False):
    """Set or remove the choice of one alias. Without save the call writes nothing and shows the change."""
    if not ALIAS.fullmatch(alias):
        raise ValueError('invalid KB alias: ' + alias)
    owner_file = storage_file(project)

    def changed():
        text = read_storage_text(project)
        before = None if text is None else _settings(text)
        after = json.loads(json.dumps(before)) if before else {'version': 1}
        if entry is None:
            if alias not in after.get('collections', {}):
                raise ValueError(f'storage.json holds no choice for {alias}')
            del after['collections'][alias]
            if not after['collections']:
                del after['collections']
        else:
            route = entry_route(alias, entry, 'collections', project=project)
            if route.fault is not None:
                raise ValueError(str(route.fault))
            after.setdefault('collections', {})[alias] = entry
        return before, _settings(json.dumps(after))

    if save:
        before, after = write_project_file(owner_file, changed)
    else:
        before, after = changed()
    return dict(settings=str(owner_file), kb=alias, before=before, after=after, saved=save)
