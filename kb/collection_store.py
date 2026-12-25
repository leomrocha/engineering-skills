"""Select the copy that answers for each knowledge collection of a project, and open it.

.engineering-skills/storage.json gives the choice of a project: SQLite, PostgreSQL, or PostgreSQL with an offline copy.
A project without this file uses its SQLite files, and no call loads a database driver or opens a network connection.
kb/RESOURCES.md, section "Choose the storage of a project", describes the files, the reply key copy and the causes.
"""
from datetime import datetime
import filecmp
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import sqlite3
import stat

from project_catalog import project_binding, write_project_file
from resource_store import dbopen, parse_json

ROUTES = ('sqlite', 'postgresql', 'postgresql-or-offline-copy')
ALIAS = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}')
SETTINGS_FIELDS = {'version', 'project', 'default', 'collections', 'all_from'}
ENTRY_FIELDS = {'route', 'profile', 'collection', 'offline_copy', 'file'}
PROFILE_DEFAULTS = dict(port=5432, schema='engineering_skills', sslmode='verify-full', connect_seconds=10, statement_seconds=30)
PROFILE_FIELDS = {'host', 'database', 'user', 'sslrootcert', 'password', *PROFILE_DEFAULTS}
TLS_MODES = ('disable', 'allow', 'prefer', 'require', 'verify-ca', 'verify-full')
PLAIN_MODES = TLS_MODES[:3]     # the connection can stay without TLS, so the address must be on this computer
RECEIPT = 'engineering-skills-offline-copy'
WRITER = 'engineering-skills-writer'
WRITERS = ('sqlite', 'postgresql')
CAUSES = ('absent', 'sample', 'receipt', 'outage', 'driver', 'profile', 'authentication', 'certificate', 'permission',
          'schema', 'server', 'writer')


class StoreFault(ValueError):
    """A copy that gives no answer. cause is one of CAUSES. The text names no host, user, database or password."""

    def __init__(self, cause, reason):
        super().__init__(reason)
        self.cause = cause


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


def require_writer(path):
    """Stop a write to a file whose collection has another writer."""
    marker = read_writer(path)
    if marker is not None and marker['state'] == 'switching':
        raise StoreFault('writer', (f"a change of the writer of the collection {marker['collection']} did not end: run kb/collection_load.py switch "
                                    'again. The command wrote nothing'))
    if marker is not None and marker['writer'] != 'sqlite':
        raise StoreFault('writer', (f"PostgreSQL is the writer of the collection {marker['collection']} (generation {marker['generation']}), and this "
                                    'file is its earlier copy. Write with kb/collection_load.py. The command wrote nothing'))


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
    for field in ('connect_seconds', 'statement_seconds'):
        if not _seconds(row[field]):
            return f'profile {name}: {field} must be a number of seconds, and 0 sets no limit'
    secret = row.get('password')
    if secret is not None and not (isinstance(secret, dict) and len(secret) == 1 and secret.keys() <= {'file', 'env'}
                                   and all(map(_text, secret.values()))):
        return f'profile {name}: password must be {{"file": PATH}} or {{"env": NAME}}, and never the password itself'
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
                 file=None):
        self.kb, self.route, self.collection, self.profile = kb, route, collection or kb, profile
        self.offline_copy, self.source, self.fault, self.file = offline_copy, source, fault, file

    @property
    def local(self):
        """True when a file of the catalogue answers."""
        return self.fault is None and self.route == 'sqlite'

    def stamp(self):
        return [self.kb, self.route, self.collection, self.profile, str(self.offline_copy), str(self.fault or ''),
                *([str(self.file)] if self.file else [])]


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
    for name in ENTRY_FIELDS - {'route'}:
        if name in given and not _text(given[name]):
            return refused(f'{name} must be a nonempty text')
    if given['route'] != 'sqlite' and 'profile' not in given:
        return refused('the route needs the name of a profile')
    if 'file' in given and given['route'] != 'sqlite':
        return refused('only the route sqlite takes file')
    if 'offline_copy' in given and given['route'] != 'postgresql-or-offline-copy':
        return refused('only the route postgresql-or-offline-copy takes offline_copy')
    offline, file = given.get('offline_copy'), given.get('file')
    return Route(alias, given['route'], collection=given.get('collection'), profile=given.get('profile'), source=source,
                 offline_copy=None if offline is None else Path(project or '.') / offline, file=None if file is None else Path(project or '.') / file)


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
            route.fault = StoreFault('absent', 'storage.json gives the route sqlite, and the catalogue holds no file of this alias')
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
        if route.fault is None and not route.local:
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
        if self.name == 'offline_copy':
            row['refreshed_at'] = self.refreshed_at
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


def offline_copy(route, samples=()):
    """The receipt of a valid offline copy of a route. Another file raises a StoreFault with the cause absent, sample or receipt."""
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
    if type(receipt.get('bytes')) is not int or receipt['bytes'] != path.stat().st_size:
        raise StoreFault('receipt', 'the size of the offline copy differs from its receipt')
    return receipt


def connect_collection(route, profiles):
    """Open the server collection of a route. The driver module loads here and nowhere else."""
    import postgres_store
    return postgres_store.Collection(server_profile(route.profile, profiles), route.collection)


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


def resolve_copy(route, file=None, *, complete=None, samples=(), connect=None, project=None):
    """Select the one copy of a collection that answers.

    file is the file that the catalogue selects for the alias, and complete the place of the complete file. connect(route)
    opens the server collection and raises a StoreFault. Without connect the call opens no connection and says so. Only the
    cause outage permits the offline copy.
    """
    files = file_copies(file, complete, samples)
    if route.fault is not None:
        return Copy(route, reason=str(route.fault), cause=route.fault.cause, fault=route.fault, project=project, passed_over=[
            dict(name=name, cause='route', reason='the invalid setting opens no copy') for name, _ in files])
    if route.route == 'sqlite':
        chosen = 'no setting names this collection' if route.source == 'no setting' else f'storage.json, {route.source}, gives the route sqlite'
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
    chosen = f'storage.json, {route.source}, gives the route {route.route}'
    if connect is None:
        return Copy(route, 'postgresql', project=project, passed_over=unused + excluded, reason=(
            f'{chosen}. This command opened no connection: storage check tests the server.'))
    try:
        server = connect(route)
    except StoreFault as fault:
        if fault.cause != 'outage' or not fallback:
            return Copy(route, reason=str(fault), cause=fault.cause, fault=fault, project=project, passed_over=[
                {**row, 'reason': 'only an outage of the server permits the offline copy'} for row in unused] + excluded)
        try:
            receipt = offline_copy(route, samples)
        except StoreFault as other:
            text = f'{fault}. Offline copy: {other}'
            return Copy(route, reason=text, cause='outage', fault=StoreFault('outage', text), project=project,
                        passed_over=[dict(name='offline_copy', cause=other.cause, reason=str(other))] + excluded)
        return Copy(route, 'offline_copy', path=route.offline_copy, revision=receipt['revision'], cause='outage', project=project,
                    refreshed_at=receipt['refreshed_at'], passed_over=excluded,
                    reason=f"{fault}. The offline copy of {receipt['refreshed_at']} answers.")
    return Copy(route, 'postgresql', server=server, revision=server.revision, project=project, passed_over=unused + excluded,
                reason=f'{chosen}, and the server answers.')


def open_collection(source, purpose='answer', *, options='', timeout=None):
    """Open one collection for a read. source is a Copy or the path of a file.

    answer: the connection of the catalogue tools. check: the connection of the file checks. case: a connection that can
    hold temporary tables. statistics: options are the further URI options of kb_stats_readers.Reader. A server copy gives
    its postgres_store.Collection for the purposes answer and statistics.
    """
    if isinstance(source, Copy):
        if source.server is not None:
            return source.server
        source = source.path
    if purpose == 'statistics':
        return sqlite3.connect(Path(source).resolve().as_uri() + '?mode=ro' + options, uri=True, timeout=timeout or 5.0)
    if purpose not in ('answer', 'check', 'case'):
        raise ValueError('unknown purpose of a collection')
    db = dbopen(source)
    if purpose != 'check':
        db.execute(f"PRAGMA query_only={'OFF' if purpose == 'case' else 'ON'}")
        db.execute('PRAGMA trusted_schema=OFF')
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


class Storage:
    """The storage settings of one project for one call. False for a project without storage.json, except in a report."""

    def __init__(self, project, *, report=False):
        self.project, self.report = project, report
        self.text = None if project is None else read_storage_text(project)
        self.settings = {} if self.text is None else _settings(self.text)
        self.identity = self.settings.get('project') or str(project)
        self.routes, self.samples, self.complete = {}, [], {}
        self._profiles, self.unlisted = None, []

    def __bool__(self):
        return self.report or self.text is not None

    def for_call(self):
        """The same settings and routes with profiles that the next call reads again."""
        other = object.__new__(Storage)
        other.__dict__.update(self.__dict__, routes=dict(self.routes), _profiles=None, unlisted=[])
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

    def resolve(self, alias, file, *, connect=True):
        return resolve_copy(self.routes.get(alias) or Route(alias), file, complete=self.complete.get(alias), samples=self.samples,
                            connect=(lambda route: connect_collection(route, self.profiles)) if connect else None,
                            project=self.identity)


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
