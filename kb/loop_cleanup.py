"""Cleanup at the end of one iteration of an improvement loop (kb/IMPROVEMENT-LOOP.md, section "Cleanup").

Command: uv run python -B kb/loop_cleanup.py [--root DIR] list --out DIR [--policy FILE] [--log DIR] [--limit N|all]
Command: uv run python -B kb/loop_cleanup.py [--root DIR] run --out DIR [--policy FILE] [--log DIR]

run does five steps: compact, measures, report, list, remove. Each one needs the proof of the step before it, and without a
proof the program removes nothing. list shows the files and changes none. Step report of kb/improve.py and the command end of
kb/engine_loop.py call end_iteration. Each command prints one JSON object. Exit code 0: done. Exit code 1: stopped or
incomplete, with the cause. Exit code 2: wrong input.

A file stays when a proof is absent: a record names it, a process holds it, its place changed in the last hours, or a program
that shows this is absent. The reply and cleanup-list.json give the reason of each file that stays, and unread_folders names
each folder that the program cannot read.
"""
import argparse
import codecs
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
import fcntl
import fnmatch
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
from datetime import datetime, timezone

PACKAGE = Path(__file__).resolve().parents[1]
sys.path[:0] = [entry for entry in (str(PACKAGE), str(PACKAGE / 'kb')) if entry not in sys.path]

import engine_loop
import improve
import loop_statistics
from checks import record_stop
from loop_statistics import relative

logbook = engine_loop.logbook
STEPS = ('compact', 'measures', 'report', 'list', 'remove')
POLICY = Path('tools/improvement-loop/cleanup.json')
OWN_POLICY = Path('_local/cleanup.json')
LOG = Path('_local/project-log')
LOCK = Path('_local/improvement-cleanup.lock')
LIST = 'cleanup-list.json'
LIMIT = 5000
PLACES = ('commit-copy', 'test-cache', 'temporary-log')
CLASSES = ('iteration-file', *PLACES, 'stale-index', 'log-segment', 'duplicate')
DEFAULTS = {'min_age_hours': 3, 'duplicate_min_bytes': 1_000_000, 'largest_index_bytes': 1_000_000, 'places': [], 'never': [],
            'not_records': [], 'database_roots': []}
OWN_KEYS = ('never', 'closed', 'database_roots')
SIDE_FILES = ('-wal', '-journal', '-shm')
BESIDE = 'a file of the database beside it, which stays'
MANY_BYTES = 200_000_000        # above it, several processes read the records
NO_POLICY = 'the repository has no cleanup policy of its own'
NAMED = 'a record or a program names this path'


class Stop(Exception):
    """A step without its proof."""


def refuse(text):
    raise improve.Refusal([text])


# The policy

def texts(value):
    return isinstance(value, list) and all(isinstance(item, str) and item for item in value)


def pattern_errors(name, value):
    parts = value.split('/')
    return [f'{name}: {value!r} is no path below the repository with * inside one part'] if (
        value.startswith(('/', '~')) or {'', '.', '..', '**'} & set(parts)) else []


def read_policy(root, file=None):
    """The policy: --policy, else the file of the repository, else the file of the package. The file _local/cleanup.json adds
    protection. The key own is False for the policy of the package: the cache of the user then stays."""
    own = file is not None or (root / POLICY).is_file()
    path = loop_statistics.within(root, file) if file is not None else root / POLICY if own else PACKAGE / POLICY
    data = improve.read_json(path, 'policy file')
    extra = improve.read_json(root / OWN_POLICY, 'policy file') if (root / OWN_POLICY).exists() else {}
    errors = []
    for name, value, keys in ((path, data, DEFAULTS), (root / OWN_POLICY, extra, OWN_KEYS)):
        if not isinstance(value, dict):
            refuse(f'policy file {name}: no JSON object')
        errors += [f'policy file {name}: key {key} unknown' for key in value if key not in keys]
        errors += [f'policy file {name}: {key} is no list of texts' for key in ('never', 'not_records', 'database_roots', 'closed')
                   if key in value and not texts(value[key])]
    policy = dict(DEFAULTS, **data)
    for key in ('min_age_hours', 'duplicate_min_bytes', 'largest_index_bytes'):
        if not loop_statistics.number(policy[key]) or policy[key] < 0:
            errors.append(f'policy file {path}: {key} is no number from 0')
    if not isinstance(policy['places'], list):
        errors.append(f'policy file {path}: places is no list')
        policy['places'] = []
    for place in policy['places']:
        if not isinstance(place, dict) or place.keys() != {'path', 'class'} or not isinstance(place['path'], str):
            errors.append(f'policy file {path}: the place {place!r} needs the keys path and class only')
        elif place['class'] not in PLACES:
            errors.append(f'policy file {path}: class {place["class"]!r} is none of {", ".join(PLACES)}')
        elif pattern_errors('places', place['path']) or not place['path'].startswith('tmp/'):
            errors.append(f'policy file {path}: the place {place["path"]!r} lies outside tmp/')
    if not errors:
        for key in ('never', 'not_records'):
            errors += [f'policy file: {text}' for value in (*policy[key], *(extra.get(key) or [])) for text in
                       pattern_errors(key, value)]
    if errors:
        raise improve.Refusal(errors)
    return dict(policy, own=own, files={os.path.realpath(path), str(root / OWN_POLICY)}, never=policy['never'] + extra.get('never', []), closed=extra.get('closed', []),
                database_roots=policy['database_roots'] + extra.get('database_roots', []))


def matches(pattern, name):
    """The path or one of its folders fits the pattern. * stays inside one part."""
    wanted, parts = pattern.split('/'), name.split('/')
    return len(parts) >= len(wanted) and all(fnmatch.fnmatchcase(part, want) for part, want in zip(parts, wanted))


# The state of the computer

def program_lines(*command):
    """The output lines of a program that shows the processes, or None when it is absent, does not start or shows nothing."""
    if shutil.which(command[0]) is None:
        return None
    try:        # In the C locale, ps and lsof write codes in place of the bytes of an accent.
        lines = subprocess.run(command, capture_output=True, stdin=subprocess.DEVNULL, env=dict(os.environ, LC_ALL='C.UTF-8')
                               ).stdout.decode('utf-8', 'surrogateescape').splitlines()
    except OSError:     # A sandbox can deny the start.
        return None
    return lines or None


class Processes:
    """The files and the folders that other processes use, from one call of lsof and one of ps."""

    def __init__(self):
        lines = program_lines('lsof', '-n', '-P', '-F', 'pfn')
        listed = program_lines('ps', '-axww', '-o', 'pid=,ppid=,command=')
        self.known = bool(lines) and any(line[:1] == 'p' for line in lines) and bool(listed)
        self.held, self.folders, self.commands = set(), {}, []
        pid = kind = None
        for line in lines or []:
            if line[:1] == 'p':
                pid = int(line[1:])
            elif line[:1] == 'f':
                kind = line[1:]
            elif line[:1] == 'n' and line[1:2] == '/' and pid != os.getpid():
                plain = os.fsdecode(logbook.lsof_name(os.fsencode(line[1:])))
                if kind == 'cwd':
                    self.folders[pid] = plain
                else:
                    self.held |= {line[1:], plain}
        rows = {}
        for line in listed or []:
            found = re.match(r'\s*(\d+)\s+(\d+)\s(.*)', line)
            if found:
                rows[int(found[1])] = int(found[2]), found[3]
        # A start program such as uv repeats the arguments of this command, and it uses none of the named files.
        own, arguments = {os.getpid()}, ' '.join(sys.argv[1:])
        parent = os.getppid()
        while parent in rows and parent not in own:
            if arguments and arguments in rows[parent][1].replace("'", '').replace('"', ''):
                own.add(parent)
            parent = rows[parent][0]
        self.commands = [(text, self.folders.get(number)) for number, (_, text) in rows.items() if number not in own]

    def holds(self, path):
        return str(path) in self.held


# The names in the records

DELIMITER = r'\s"\'`<>|()\[\]{},;*?=\\:#'
TOKEN = re.compile(rb'[^\s"\'`<>|()\[\]{},;*?=\\:#\x00]+')
SPECIAL = re.compile(rf'[{DELIMITER}]|[^\x00-\x7f]')
# Escapes of a text and the colors of a terminal. An earlier backslash of the same escape is a delimiter.
ESCAPE = re.compile(rb'(?:\x1b|\\u001[bB]|\\x1[bB]|\\033)\[[0-9;]*[A-Za-z]|\\(?:[nrtfb]|u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2})')
VARIABLE = re.compile(r'^\$\w+/')
ASCII_PART = re.compile(rb'[\x21-\x7e]+')      # a path can stand directly beside the signs of another script


def fold(name):
    """A path for a comparison. Capital letters and the two forms of an accent count as equal, as on a volume of macOS."""
    return name.lower() if name.isascii() else unicodedata.normalize('NFC', name).casefold()


def spelled(name):
    """The pattern of a name in the bytes of a text: UTF-8 and the escapes of JSON, of a link and of a shell, in both normal
    forms, with small and capital letters."""
    forms = []
    for form in ('NFC', 'NFD'):
        text = b''
        for char in unicodedata.normalize(form, name):
            signs = {spell for sign in (char, char.lower(), char.upper())
                     for spell in (sign.encode('utf-8', 'surrogateescape'), json.dumps(sign)[1:-1].encode())}
            if SPECIAL.search(char):
                signs |= {b''.join(b'%%%02X' % byte for byte in sign) for sign in signs if b'\\' not in sign}
                signs |= {b'\\' + sign for sign in signs if len(sign) == 1}
            text += b'(?:' + b'|'.join(map(re.escape, sorted(signs))) + b')' if len(signs) > 1 else re.escape(*signs)
        forms.append(text)
    return b'|'.join(dict.fromkeys(forms))


class Names:
    """The paths whose names the program looks for. files and folders: absolute paths as text."""

    def __init__(self, root, files, folders):
        self.root, self.home = str(root), str(Path.home())
        self.paths, special = {}, {}
        for kind, names in (('file', files), ('folder', folders)):
            for path in names:
                self.paths.setdefault(fold(path), []).append((path, kind))
                for part in path.removeprefix(self.root + '/').split('/'):
                    if SPECIAL.search(part):
                        special.setdefault(part, set()).add(path)
        self.last = {os.path.basename(path).encode('utf-8', 'surrogateescape') for path in self.paths}
        # The tokens end at a special character of the root path, so each text gets the path without the root.
        self.own_root = re.compile(spelled(self.root + '/'), re.IGNORECASE) if SPECIAL.search(self.root) else None
        # The longest plain word of a part stands in each of its forms, and the search for it needs less time than the pattern.
        self.special = [(max(re.findall('[a-z0-9]*', part.lower()), key=len).encode(), re.compile(spelled(part), re.IGNORECASE), paths)
                        for part, paths in special.items()]

    def resolve(self, token, base):
        """The searched paths that a token of a record in the folder base names."""
        name = VARIABLE.sub('', token).rstrip('/')
        bare = '/' not in token
        places = []
        if name.startswith('~/'):
            places.append(self.home + name[1:])
        elif name.startswith('/'):
            name = '/' + name.lstrip('/')
            places.append(name)
            if not name.startswith((self.root + '/', self.home + '/')):
                places.append(os.path.realpath(name))
            name = name[1:]
        folder = base
        while folder is not None and (folder == self.root or folder.startswith(self.root + '/')):
            places.append(f'{folder}/{name}')
            folder = os.path.dirname(folder)
        found = set()
        for place in places:
            for path, kind in self.paths.get(fold(os.path.normpath(place)), ()):
                if kind == 'file' or not bare:     # one word without a slash names a file only
                    found.add(path)
        return found

    def of(self, data, base):
        """The searched paths that the bytes of one record name. A path with a special character counts for each path that
        holds the same part."""
        found = set()
        if self.special:
            small = data.lower()
            for word, form, paths in self.special:
                if word in small and form.search(data):
                    found |= paths
        if b'\\' in data or b'\x1b' in data:
            data = ESCAPE.sub(b' ', data).replace(b'\\/', b'/')
        if self.own_root:
            data = self.own_root.sub(b' ', data)
        for token in set(TOKEN.findall(data)):
            for text in {token} if token.isascii() else {token, *ASCII_PART.findall(token)}:
                for form in {text, text.rstrip(b'.!')}:
                    if form.rstrip(b'/').rpartition(b'/')[2].lower() in self.last:
                        found |= self.resolve(form.decode('utf-8', 'surrogateescape'), base)
        return found


SEARCH = None


def start_search(names):
    global SEARCH
    SEARCH = names


def start_worker(names, parent):
    """The search of one process. It ends with its parent, also after a kill of the parent."""
    def watch():
        while os.getppid() == parent:
            time.sleep(1)
        os._exit(1)

    threading.Thread(target=watch, daemon=True).start()
    start_search(names)


def search_file(path):
    """(record, named paths, reason why the record is not readable). A file with a zero byte at its start is no text."""
    try:
        with open(path, 'rb') as stream:
            data = stream.read(8192)
            wide = data[:2] in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)
            if b'\0' in data and not wide:
                return path, set(), None
            data += stream.read()
    except FileNotFoundError:
        return path, set(), None
    except OSError as error:
        return path, set(), str(error)
    if wide:
        data = data.decode('utf-16', 'replace').encode('utf-8')
    return path, SEARCH.of(data, os.path.dirname(path)), None


def search_batch(paths):
    return [search_file(path) for path in paths]


def batches(records):
    """Lists of paths with similar work, the largest records first."""
    batch, size = [], 0
    for path, length in sorted(records, key=lambda item: -item[1]):
        batch.append(path)
        size += length + 20_000             # the opening of a file has its own cost
        if size > MANY_BYTES // 20:
            yield batch
            batch, size = [], 0
    if batch:
        yield batch


def search_records(names, records):
    """The named paths of each record. records: (path, bytes)."""
    start_search(names)
    if sum(size for _, size in records) < MANY_BYTES:
        return [search_file(path) for path, _ in records]
    workers = min(8, os.cpu_count() or 1)
    context = multiprocessing.get_context('spawn')
    with ProcessPoolExecutor(workers, mp_context=context, initializer=start_worker, initargs=(names, os.getpid())) as pool:
        return [row for rows in pool.map(search_batch, batches(records)) for row in rows]


# The selection

def identity(path):
    row = os.lstat(path)
    return [row.st_dev, row.st_ino, row.st_size, row.st_mtime_ns]


def database_of(path):
    """The database beside a -wal, -journal or -shm file, or None. Such a file can hold committed rows of this database."""
    return next((path.removesuffix(end) for end in SIDE_FILES if path.endswith(end) and os.path.lexists(path.removesuffix(end))), None)


def is_database(path):
    try:
        with open(path, 'rb') as stream:
            return stream.read(16) == b'SQLite format 3\0'
    except OSError:
        return True


def file_digest(path):
    with open(path, 'rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def below(path, folder):
    return path == folder or path.startswith(folder.rstrip('/') + '/')


def noted(unread):
    """The reply to an error of os.walk: add the folder that the program cannot read. An absent folder holds no file."""
    def note(error):
        if not isinstance(error, FileNotFoundError):
            unread[str(error.filename)] = error.strerror
    return note


def database_name(name):
    return 'sqlite' in name.lower() or name.lower().endswith('.db')


def tree_files(top, unread=None):
    """(plain files, symbolic links, folders) of a path. The walk follows no symbolic link. unread gets each folder that the
    program cannot read."""
    top = str(top)
    files, links, folders = [], [], []
    if os.path.islink(top):
        return files, [top], folders
    if not os.path.isdir(top):
        return [top] if os.path.lexists(top) else files, links, folders
    for folder, names, plain in os.walk(top, onerror=noted({} if unread is None else unread)):
        folders.append(folder)
        links += [os.path.join(folder, name) for name in names if os.path.islink(os.path.join(folder, name))]
        for name in plain:
            path = os.path.join(folder, name)
            (links if os.path.islink(path) else files).append(path)
    return files, links, folders


def expand(root, pattern):
    """The present paths of a pattern. A symbolic link gives itself and no path below it."""
    found = [str(root)]
    for part in pattern.split('/'):
        following = []
        for folder in found:
            if os.path.islink(folder) or not os.path.isdir(folder):
                continue
            names = sorted(os.listdir(folder)) if any(mark in part for mark in '*?[') else [part]
            following += [os.path.join(folder, name) for name in names if fnmatch.fnmatchcase(name, part)
                          and os.path.lexists(os.path.join(folder, name))]
        found = following
    return found


def changed_at(path):
    row = os.lstat(path)
    return max(row.st_mtime, row.st_ctime)


class Selection:
    """The files that go and the files that stay, each with its class and its reason. It changes no file."""

    def __init__(self, root, out, iteration, context, policy, log):
        self.root, self.out, self.iteration, self.context = root, out, iteration, context
        self.policy, self.log = policy, log
        self.items, self.stays, self.repositories = {}, {}, {}
        self.places = {}            # path of a file to the folder of its place
        self.running = set()        # files that a running workflow can change
        self.unread = {}            # folder that the program cannot read to the reason
        self.catalog = None
        self.now = time.time()
        self.processes = Processes()

    def keep(self, path, reason):
        path = str(path)
        self.items.pop(path, None)
        self.stays.setdefault(path, reason)

    def add(self, path, name, reason, place, **more):
        path = str(path)
        if path not in self.items and path not in self.stays:
            self.items[path] = dict({'class': name, 'reason': reason}, **more)
            self.places[path] = str(place)

    def name(self, path):
        path, start = str(path), f'{self.root}/'
        if path.startswith(start):
            return path.removeprefix(start)
        return relative(self.root, path)

    def never(self, path):
        name = self.name(path)
        return any(matches(pattern, name) for pattern in self.policy['never'])

    def in_use(self, place, paths=None):
        """The reason why a running workflow can use a place, or None. paths: its files and folders, else the place alone."""
        if not self.processes.known:
            return 'no program can show the processes of this computer'
        newest = 0
        for path in paths if paths is not None else [place]:
            try:
                newest = max(newest, changed_at(path))
            except FileNotFoundError:
                continue
        if self.now - newest < self.policy['min_age_hours'] * 3600:
            return f'a change in the last {self.policy["min_age_hours"]} hours'
        held = next((path for path in self.processes.held if below(path, place)), None)
        if held or any(below(folder, place) for folder in self.processes.folders.values()):
            return 'a process uses it'
        return None

    # The classes

    def iteration_files(self):
        rows, self.kept_before_loop = improve.iteration_files(self.context)
        build_out = (self.context.get('entry') or {}).get('build_out')
        bases = [str(self.out), str(improve.measure_store(self.context)),
                 *([str(improve.repo_path(self.root, build_out))] if build_out else [])]
        self.selected = [str(path) for path, _ in rows]
        for path, reason in rows:
            path = Path(os.path.abspath(path))
            files, links, _ = tree_files(path)
            place = next((base for base in bases if below(str(path), base)), str(path.parent))
            for file in files:
                self.add(file, 'iteration-file', reason, place)
            for link in links:
                self.keep(link, 'a symbolic link')

    def place_files(self):
        history = end = None
        for place in self.policy['places']:
            for top in expand(self.root, place['path']):
                files, links, folders = tree_files(top)
                for link in links:
                    self.keep(link, 'a symbolic link')
                reason = self.in_use(top, [*files, *folders])
                if place['class'] == 'commit-copy' and history is None:
                    history = git_blobs(self.root)
                if place['class'] == 'temporary-log' and end is None:
                    end = report_end(self.out)
                for file in files:
                    text = 'a cache of a test' if place['class'] == 'test-cache' else None
                    why = reason
                    if why is None and place['class'] == 'commit-copy':
                        text = 'the Git history of the repository holds these bytes'
                        why = None if in_history(file, history) else 'not in the Git history'
                    elif why is None and place['class'] == 'temporary-log':
                        text = 'the stored report covers the time of this log'
                        why = ('no stored report gives the end of an iteration' if not end else
                               'newer than the end of the iteration of the stored report' if os.lstat(file).st_mtime > end else None)
                    if why:
                        self.keep(file, why)
                        self.running |= {file} if reason else set()
                    else:
                        self.add(file, place['class'], text, top)

    def cache_files(self):
        import kb_stats
        rows = kb_stats.leftover_files(())
        if not rows:
            return
        groups = {}
        for row in rows:
            groups.setdefault(row['path'].name[:24], []).append(row)
        left = {}
        for key, group in groups.items():
            folder = group[0]['path'].parent
            reason = None
            if not self.policy['own']:
                reason = NO_POLICY
            elif not re.fullmatch('[0-9a-f]{24}', key):
                reason = 'the name holds no digest of a path'
            elif any(row['path'].name.startswith(name) for name in self.policy['closed'] for row in group):
                reason = 'a closed knowledge base'
            elif any(os.path.islink(path) for path in (folder, folder.parent)):
                reason = 'a symbolic link leads to this folder'
            elif any(os.path.islink(row['path']) for row in group):
                reason = 'a symbolic link'
            elif any(row['bytes'] > self.policy['largest_index_bytes'] for row in group):
                reason = 'larger than the largest index that the cleanup removes'
            else:
                reason = next((why for row in group if (why := self.in_use(str(row['path'])))), None)
            if reason:
                for row in group:
                    self.keep(row['path'], reason)
            else:
                left[key] = group
        if not left:
            return
        known, fault = self.databases()
        for key, group in left.items():
            for row in group:
                if fault or key in known:
                    self.keep(row['path'], fault or 'its database exists')
                else:
                    self.add(row['path'], 'stale-index', 'the searched folders hold no database with the digest of this name',
                             row['path'])

    def catalogs(self):
        """The database paths of the catalogs, and the reason why the list is incomplete."""
        if self.catalog is None:
            self.catalog = self.read_catalogs()
        return self.catalog

    def read_catalogs(self):
        import kb_stats
        from external_sources import registered_sources
        paths = set()
        try:
            scopes = [kb_stats.scope_of(self.root)]
            config, data_root = kb_stats.mcp_catalog.launch_paths(None, None)
            scopes.append(dict(project=None, config=config, data_root=data_root))
            for scope in scopes:
                _, found, _, _, data = kb_stats.mcp_catalog.catalog_metadata(
                    scope['config'], scope['data_root'], project=scope['project'], compact=True)
                paths |= {path for path in found.values() if path is not None}
                if scope['project'] is not None and data.get('providers'):
                    paths |= {item['path'] for item in registered_sources(scope['project'], data['providers']).values()}
        except (OSError, ValueError, KeyError) as error:
            return set(), f'the catalog of the knowledge bases is not readable: {error}'
        return paths, None

    def databases(self):
        """The first 24 characters of the digest of each known database path, and the reason why the list is incomplete."""
        found, fault = self.catalogs()
        if fault:
            return set(), fault
        paths, roots = set(found), [self.root.parent]
        for value in self.policy['database_roots']:
            folder = loop_statistics.within(self.root, value)
            if not folder.is_dir():
                return set(), f'the folder {value} of database_roots is absent'
            roots.append(folder)
        # Other programs own folders of the temporary folders. Only an unreadable folder of the other places stops the class.
        needed = [str(folder.resolve()) for folder in roots]
        roots = {folder.resolve() for folder in (*roots, Path(tempfile.gettempdir()), Path('/tmp')) if folder.is_dir()}
        unread = {}
        for top in roots:
            if any(top != other and top.is_relative_to(other) for other in roots):
                continue
            for folder, names, files in os.walk(top, onerror=noted(unread)):
                names[:] = [name for name in names if name != '.git']
                paths |= {os.path.join(folder, name) for name in files if database_name(name)}
        self.unread.update(unread)
        for folder, reason in unread.items():
            if any(below(folder, top) for top in needed):
                return set(), f'the folder {self.name(folder)} can hold its database and is not readable: {reason}'
        return {hashlib.sha256(str(Path(path).resolve()).encode('utf-8', 'surrogateescape')).hexdigest()[:24] for path in paths}, None

    def log_files(self, keep=()):
        if self.log is None:
            return
        try:
            with logbook.directory(self.log) as fd:
                plan = logbook.load(fd).preview(keep)
        except (OSError, ValueError, KeyError, TypeError, EOFError) as error:
            self.keep(self.log, f'the project log gives no cleanup plan: {error}')
            return
        for item in plan['items']:
            self.add(self.log / item['path'], 'log-segment', f'{item["backup"]} holds its content after a check', self.log)
        for item in plan['blocked']:
            self.keep(self.log / item['path'], item['reason'])

    def duplicates(self, tree, stable):
        """One file of each group of equal bytes stays. stable: reason of a path that stays in each case, or None."""
        loops = [str(self.out), *(str(folder.parent) for folder in loop_statistics.loop_folders(self.root))]
        work = str(self.root / 'tmp')
        sizes = {}
        for path in tree:
            if path in self.items or any(below(path, folder) for folder in loops):
                continue            # step report selects the files of a loop, and an item of another class goes
            try:
                row = os.lstat(path)
            except FileNotFoundError:
                continue
            if row.st_size >= max(1, self.policy['duplicate_min_bytes']):
                sizes.setdefault(row.st_size, {}).setdefault((row.st_dev, row.st_ino), []).append(path)
        groups = {}
        for inodes in sizes.values():
            if len(inodes) < 2:
                continue
            for paths in inodes.values():
                try:
                    groups.setdefault(file_digest(paths[0]), []).append(paths)
                except OSError as error:
                    self.keep(paths[0], f'not readable: {error}')
        for digest, inodes in groups.items():
            if len(inodes) < 2:
                continue
            free, fixed = [], []
            for paths in inodes:
                path = paths[0]
                reason = ('another Git repository holds it' if self.in_repository(path) else
                          'a second name of the same file' if len(paths) > 1 or os.lstat(path).st_nlink > 1 else
                          self.stays.get(path) or stable(path) or
                          ('outside tmp/' if not below(path, work) else None) or
                          (NO_POLICY if not self.policy['own'] else None) or
                          (BESIDE if database_of(path) else None) or
                          ('a database with an open journal' if any(os.path.lexists(path + end) for end in SIDE_FILES[:2]) else None))
                running = self.in_use(path) or (self.stays.get(path) if path in self.running else None)
                if reason or running:
                    for name in paths:
                        self.keep(name, reason or running)
                    if reason and not running:
                        fixed.append(path)
                else:
                    free.append(path)
            order = sorted(fixed or free, key=lambda path: (below(path, work), os.lstat(path).st_mtime_ns, path))
            if not order:
                continue
            keeper = order[0]
            for path in free:
                if path == keeper:
                    self.keep(path, 'the file that stays of a group of equal files')
                else:
                    self.add(path, 'duplicate', 'another file holds equal bytes', path, keeps=keeper, sha256=digest)

    def in_repository(self, path):
        """True for a file of a Git repository or a working tree below the root."""
        folder = os.path.dirname(path)
        if folder == str(self.root) or not below(folder, str(self.root)):
            return False
        if folder not in self.repositories:
            self.repositories[folder] = os.path.lexists(f'{folder}/.git') or self.in_repository(folder)
        return self.repositories[folder]

    # The exclusions

    def protect(self):
        """Move each protected file from items to stays, and add the class duplicate."""
        tree, links, records = [], [], []
        unread = {}
        for name in ('tmp', '_local'):
            files, found, _ = tree_files(self.root / name, unread)
            tree += files
            links += found
        for name in sorted(os.listdir(self.root)):
            if name not in ('tmp', '_local', '.git'):
                links += tree_files(self.root / name, unread)[1]
        targets = {target for link in links if not below(str(self.root), target := os.path.realpath(link))}
        cache = str(Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache').resolve())
        tracked = {str(self.root / name) for name in git_names(self.root)}
        limit = self.policy['duplicate_min_bytes']
        sizes, candidates = {}, set(self.items)
        for path in tree:
            try:
                row = os.lstat(path)
            except FileNotFoundError:
                continue
            except OSError as error:
                unread[path] = error.strerror
                continue
            if not stat.S_ISREG(row.st_mode):
                continue
            if row.st_size >= limit:
                sizes.setdefault(row.st_size, []).append(path)
            if path not in tracked and self.is_record(path):
                records.append((path, row.st_size))
        candidates |= {path for paths in sizes.values() if len(paths) > 1 for path in paths}
        for path in tracked:
            if os.path.isfile(path) and not os.path.islink(path) and self.is_record(path):
                records.append((path, os.path.getsize(path)))
        self.unread.update(unread)
        named = self.named(candidates, records, unread) if candidates else {}
        found, fault = self.catalogs() if candidates else (set(), None)
        live = {fold(os.path.realpath(path)) for path in found}

        def stable(path):
            if path in tracked:
                return 'Git tracks this file'
            if self.never(path):
                return 'the policy keeps this path'
            if any(path == target or not below(path, cache) and below(path, target) for target in targets):
                return 'the target of a symbolic link'
            if fold(path) in live:
                return 'a catalog names this database'
            if fault and is_database(path):
                return fault
            return named.get(path)

        for path, item in list(self.items.items()):
            reason = stable(path)
            if item['class'] == 'iteration-file':
                reason = reason or ('a process uses it' if self.processes.holds(path) else None)
            elif reason is None and not below(path, str(self.root / 'tmp')) and item['class'] not in ('stale-index', 'log-segment'):
                reason = 'outside tmp/'
            if reason:
                self.keep(path, reason)
        for path in list(self.items):
            if (base := database_of(path)) and base not in self.items:
                self.keep(path, BESIDE)
        segments = [os.path.basename(path) for path, reason in self.stays.items()
                    if self.log is not None and os.path.dirname(path) == str(self.log) and reason in (NAMED, 'the policy keeps this path')]
        self.kept_segments = segments
        self.duplicates(tree, stable)

    def is_record(self, path):
        """The program opens no database as a record."""
        return not database_name(os.path.basename(path)) and not self.no_record(self.name(path))

    def no_record(self, name):
        if name.endswith((f'/report/{improve.CLEANUP_FILE}', f'/report/{LIST}')) and name.split('/')[-3].startswith('iteration-'):
            return True
        # The policy names its places, and that name protects none of them.
        return str(self.root / name) in self.policy['files'] or any(matches(pattern, name) for pattern in self.policy['not_records'])

    def named(self, candidates, records, unread):
        """The reason of each candidate that a record, a program or a command line names. unread: folders with unknown records."""
        folders = {}
        for path in candidates:
            place = self.places.get(path)
            loop = self.items.get(path, {}).get('class') == 'iteration-file'
            folder = os.path.dirname(path)
            while folder.startswith(str(self.root) + '/'):
                parts = folder.removeprefix(str(self.root) + '/').split('/')
                # The folders of a loop stand in many records. Only a folder below them names its raw files.
                if len(parts) < 3 or parts[0] not in ('tmp', '_local') or loop and (
                        below(place, folder) or re.fullmatch(r'iteration-\d+', parts[-1])):
                    break
                folders.setdefault(folder, []).append(path)
                folder = os.path.dirname(folder)
        names = Names(self.root, candidates, folders)
        found = {}
        unreadable = next((f'the folder {self.name(folder)} can hold a record and is not readable: {reason}'
                           for folder, reason in unread.items()), None)

        def take(record, paths, process=False):
            for path in paths:
                for file in [path] if path in candidates else folders.get(path, []):
                    place = self.places.get(file)
                    if record == file or place and record and below(record, place):
                        continue
                    if process and self.items.get(file, {}).get('class') == 'iteration-file':
                        continue        # the program that runs the loop names its folder
                    found.setdefault(file, 'a process uses it' if process else NAMED)
                    if process:
                        self.running.add(file)

        for record, paths, reason in search_records(names, records):
            if reason:
                unreadable = unreadable or f'the record {self.name(record)} is not readable: {reason}'
            take(record, paths)
        text, fault = self.log_text()
        unreadable = unreadable or fault
        take(None if self.log is None else str(self.log / 'state.json'), names.of(text, str(self.root)))
        tags = improve.git(self.root, 'for-each-ref', 'refs/tags', '--format=%(contents)')
        take(None, names.of(tags.stdout.encode('utf-8', 'surrogateescape'), str(self.root)))
        for command, folder in self.processes.commands:
            take(None, names.of(command.encode('utf-8', 'surrogateescape'), folder or str(self.root)), True)
        take(None, {folder for folder in self.processes.folders.values() if folder in folders}, True)
        if unreadable:
            for path in candidates:
                if below(path, str(self.root / 'tmp')) or below(path, str(self.root / '_local')):
                    found.setdefault(path, unreadable)
        return found

    def log_text(self):
        """The bytes of each entry of the log, also of a segment that stands in its gzip file only."""
        if self.log is None:
            return b'', None
        parts = []
        try:
            with logbook.directory(self.log) as fd:
                store = logbook.load(fd)
                for number in range(1, store.state['active'] + 1):
                    parts += store.committed(number)
                parts += [store.read(name) for name in store.state['objects']]
        except (OSError, ValueError, KeyError, TypeError) as error:
            return b''.join(parts), f'the project log is not readable: {error}'
        return b'\n'.join(parts), None

    def unread_folders(self):
        return [dict(path=self.name(path), reason=reason) for path, reason in sorted(self.unread.items())]

    def select(self):
        self.iteration_files()
        self.place_files()
        self.cache_files()
        self.log_files()
        self.protect()
        rows = []
        for path in sorted(self.items):
            try:
                rows.append(dict(path=self.name(path), bytes=os.lstat(path).st_size, **self.items[path], identity=identity(path)))
            except FileNotFoundError:
                continue
            if 'keeps' in rows[-1]:
                rows[-1].update(keeps=self.name(rows[-1]['keeps']), keeps_identity=identity(self.items[path]['keeps']))
        stays = []
        for path, reason in sorted(self.stays.items()):
            if os.path.lexists(path):
                stays.append(dict(path=self.name(path), bytes=os.lstat(path).st_size, reason=reason))
        return rows, stays


def git_names(root):
    done = subprocess.run(['git', '-C', str(root), 'ls-files', '-z'], capture_output=True)
    if done.returncode:
        raise Stop(f'git ls-files failed: {done.stderr.decode("utf-8", "replace").strip()}')
    return [os.fsdecode(name) for name in done.stdout.split(b'\0') if name]


def git_blobs(root):
    """(hash name, object IDs of the history) of the repository. An empty set keeps each file."""
    form = improve.git(root, 'rev-parse', '--show-object-format').stdout.strip() or 'sha1'
    done = improve.git(root, 'rev-list', '--objects', '--all')
    return form, {line.split(' ', 1)[0] for line in done.stdout.splitlines()} if done.returncode == 0 else set()


def in_history(path, history):
    form, known = history
    if not known:
        return False
    with open(path, 'rb') as stream:
        data = stream.read()
    return hashlib.new(form, b'blob %d\0' % len(data) + data).hexdigest() in known


def report_end(out):
    """The end of the last iteration of DIR with a stored report, as seconds, or 0."""
    for number in sorted((int(path.name[10:]) for path in out.glob('iteration-*') if path.name[10:].isdecimal()), reverse=True):
        report = improve.stored_value(out / f'iteration-{number}' / improve.REPORT_FILE)
        if report is not None:
            end = ((report.get('statistics') or {}).get('iteration') or {}).get('end')
            try:
                stamp = datetime.fromisoformat(end)
            except (TypeError, ValueError):
                return 0
            return (stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)).timestamp()
    return 0


def sums(rows):
    found = {name: [0, 0] for name in CLASSES}
    for row in rows:
        found[row['class']][0] += 1
        found[row['class']][1] += row['bytes']
    return [{'class': name, 'files': files, 'bytes': size} for name, (files, size) in found.items() if files]


def reasons(stays):
    found = {}
    for row in stays:
        item = found.setdefault(row['reason'], [0, 0])
        item[0] += 1
        item[1] += row['bytes']
    return [dict(reason=reason, files=files, bytes=size) for reason, (files, size) in sorted(found.items())]


# The five steps

def log_of(root, out, log):
    """The project log: --log, else the log of DIR/engine.json, else the default. None for a repository without a log."""
    if log is None:
        stored = (improve.stored_value(out / 'engine.json') or {}).get('log')
        path = improve.repo_path(root, stored or LOG)
        return path.resolve() if (path / 'state.json').is_file() else None
    path = loop_statistics.within(root, log)
    if not (path / 'state.json').is_file():
        refuse(f'--log {log}: no project log')
    return path.resolve()


def compact(log):
    """Step 1. The proof is the pointer compaction at the last entry of the log or after it."""
    if log is None:
        return 'not applicable', dict(reason='the repository has no project log')
    with logbook.directory(log) as fd:
        last = logbook.load(fd).last()
    for _ in range(60):     # another process can compact the log now
        reply = logbook.compact(log)
        if reply['state'] != 'running':
            break
        time.sleep(0.5)
    with logbook.directory(log) as fd:
        pointer = logbook.load(fd).pointer('compaction')
    if logbook.position(pointer) < logbook.position(last):
        raise Stop(f'the pointer compaction stands at {pointer} and the last entry is {last}')
    return 'done', dict(last=last, pointer=pointer)


def measures(root, folder):
    """Step 2. The proof is a second read of the stored rows."""
    path = folder / improve.REPORT_FILE
    if not path.is_file():
        raise Stop(f'{relative(root, path)} is absent')
    rows, digest = loop_statistics.read_report(root, path)
    file = root / loop_statistics.FILE
    counts = loop_statistics.store(file, relative(root, folder), rows)
    return 'done', dict(file=relative(root, file), rows=counts, report_sha256=digest)


def report_files(root, folder):
    """Step 3. The proof is the digest of both report files."""
    proof = {}
    for name in (improve.REPORT_FILE, improve.REPORT_TEXT):
        path = folder / name
        if path.is_symlink() or not path.is_file() or not path.stat().st_size:
            raise Stop(f'{relative(root, path)} is absent or empty')
        proof[name] = file_digest(path)
    return 'done', proof


def full(root, name):
    path = Path(name).expanduser()
    return path if path.is_absolute() else root / path


def remove_listed(root, rows, log, kept_segments, processes):
    """Step 5. Remove each listed file that did not change after the list. Result: (removed, stays, errors)."""
    removed, stays, errors = [], [], []
    segments = {full(root, row['path']).name: row for row in rows if row['class'] == 'log-segment'}

    def plain(row):
        return {key: row[key] for key in ('path', 'bytes', 'class', 'reason')}

    for row in rows:
        if row['class'] == 'log-segment':
            continue
        path = full(root, row['path'])
        try:
            if row['class'] != 'iteration-file' and not processes.known:
                raise Stop('no program can show the processes of this computer')
            if processes.holds(path):
                raise Stop('a process uses it')
            if any(os.path.islink(folder) for folder in path.parents if folder != root and folder.is_relative_to(root)):
                raise Stop('a symbolic link leads to this folder')
            if identity(path) != row['identity']:
                raise Stop('the file changed after the list')
            if 'keeps' in row and identity(full(root, row['keeps'])) != row['keeps_identity']:
                raise Stop('the file that stays changed after the list')
            os.unlink(path)
            removed.append(plain(row))
        except FileNotFoundError:
            stays.append(dict(plain(row), reason='absent after the list'))
        except Stop as stop:
            stays.append(dict(plain(row), reason=str(stop)))
        except OSError as error:
            errors.append(f'{row["path"]}: {error}')
    if segments:
        try:
            with logbook.directory(log) as fd:
                store = logbook.load(fd)
                plan = store.preview(kept_segments)
                if any(item['path'] not in segments for item in plan['items']):
                    plan = store.preview(sorted({*kept_segments, *(item['path'] for item in plan['items'] if item['path'] not in segments)}))
                gone = set(store.apply(plan)['removed'])
            removed += [plain(row) for name, row in segments.items() if name in gone]
            stays += [dict(plain(row), reason='the log changed after the list') for name, row in segments.items() if name not in gone]
        except (OSError, ValueError, KeyError, TypeError) as error:
            errors.append(f'{relative(root, log)}: {error}')
    return removed, stays, errors


def remove_empty(tops):
    """Remove the folders without a file. A folder that held none before the cleanup goes with its place."""
    for top in tops:
        if os.path.isdir(top) and not os.path.islink(top):
            for folder, _, _ in os.walk(top, topdown=False):
                try:
                    os.rmdir(folder)
                except OSError:
                    continue


@contextmanager
def only_run(root):
    path = root / LOCK
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a') as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Stop('another cleanup runs in this repository') from None
        yield


def end_iteration(root, out, iteration, context=None, log=None, policy=None):
    """The five steps for DIR/iteration-N, whose report files exist. Result: the reply of the command run."""
    root, out = Path(root).resolve(), Path(out).resolve()
    folder = out / f'iteration-{iteration}'
    file, list_file = folder / 'report' / improve.CLEANUP_FILE, folder / 'report' / LIST
    rules = read_policy(root, policy)
    log = log_of(root, out, log)
    steps, stopped, reason = [], None, None
    reply = dict(status='done', stopped_at=None, reason=None, steps=steps, removed=0, bytes=0, classes=[], errors=[],
                 cleanup=relative(root, file), list=relative(root, list_file))
    try:
        with only_run(root):
            earlier = improve.stored_value(file) or {}
            state = dict(iteration=iteration, keep_iterations=improve.KEEP_ITERATIONS,
                         removed=[dict({'class': 'iteration-file', 'reason': None}, **row) for row in earlier.get('removed') or []],
                         bytes=0, errors=[], at=None, kept_before_loop=earlier.get('kept_before_loop'), classes=[], steps=steps,
                         stays=earlier.get('stays') or [], finished_list=earlier.get('finished_list'))
            fresh = []

            def save():
                state.update(bytes=sum(row['bytes'] for row in state['removed']), classes=sums(state['removed']), at=improve.now())
                improve.write_json(file, state)

            def step(name, call):
                nonlocal stopped
                stopped = name
                result, proof = call()
                steps.append(dict(step=name, state=result, proof=proof))
                save()
                return proof

            try:
                step('compact', lambda: compact(log))
                step('measures', lambda: measures(root, folder))
                digests = step('report', lambda: report_files(root, folder))
                if os.environ.get('IMPROVEMENT_LOOP_PRESERVE_HISTORY') == '1':
                    state['retained'] = 'coordinator preserves earlier records'
                    steps += [dict(step=name, state='not run', proof=None) for name in ('list', 'remove')]
                    save()
                else:
                    found = None

                    def make_list():
                        nonlocal found
                        # A stop between the list and the end of the removal: an absent file of that list went in that run.
                        old = improve.stored_value(list_file)
                        if old is not None and file_digest(list_file) != state['finished_list']:
                            gone = [{key: row[key] for key in ('path', 'bytes', 'class', 'reason')} for row in old.get('items') or []
                                    if not os.path.lexists(full(root, row['path']))]
                            state['removed'] += gone
                            state['finished_list'] = file_digest(list_file)
                            save()
                        found = Selection(root, out, iteration, context or improve.stored_context(root, out, iteration), rules, log)
                        items, stays = found.select()
                        state.update(kept_before_loop=found.kept_before_loop, stays=reasons(stays))
                        state['unread_folders'] = found.unread_folders()
                        improve.write_json(list_file, dict(iteration=iteration, at=improve.now(), items=items, stays=stays,
                                                           classes=sums(items), unread_folders=state['unread_folders']))
                        # The file gives the rows of the removal, so the removal takes the listed files only.
                        return 'done', dict(file=relative(root, list_file), sha256=file_digest(list_file), files=len(items),
                                            build_folder=(found.context.get('entry') or {}).get('build_out'))

                    listed = step('list', make_list)

                    def remove():
                        if report_files(root, folder)[1] != digests:
                            raise Stop('a report file changed after its proof')
                        if file_digest(list_file) != listed['sha256']:
                            raise Stop(f'{relative(root, list_file)} changed after its proof')
                        items = json.loads(list_file.read_text(encoding='utf-8'))['items']
                        gone, changed, errors = remove_listed(root, items, log, found.kept_segments, Processes())
                        fresh.extend(gone)
                        state['removed'] += gone
                        state['errors'] = errors
                        state['stays'] = reasons([*json.loads(list_file.read_text(encoding='utf-8'))['stays'], *changed])
                        state['finished_list'] = listed['sha256']
                        remove_empty({*found.selected, *(found.places[path] for path, item in found.items.items()
                                                         if item['class'] in PLACES)})
                        return 'done' if not errors else 'incomplete', dict(removed=len(gone), bytes=sum(row['bytes'] for row in gone),
                                                                            changed_after_list=changed)

                    step('remove', remove)
                loop_statistics.store(root / loop_statistics.FILE, relative(root, folder), dict(cleanup=loop_statistics.read_cleanup(root, file)))
                stopped = None
            except (Stop, OSError, ValueError, KeyError, TypeError, loop_statistics.sqlite3.Error) as error:
                reason = str(error) if isinstance(error, Stop) else f'{type(error).__name__}: {error}'
                steps.append(dict(step=stopped, state='stopped', proof=None, reason=reason))
                save()
            reply.update(removed=len(fresh), bytes=sum(row['bytes'] for row in fresh), classes=sums(fresh), errors=state['errors'])
    except Stop as stop:
        return dict(reply, status='stopped', reason=str(stop))
    if stopped:
        reply.update(status='stopped', stopped_at=stopped, reason=reason)
    elif reply['errors']:
        reply['reason'] = f'{len(reply["errors"])} files gave an error; errors names them'
    return reply


def exit_code(reply):
    return 1 if reply['status'] == 'stopped' or reply['errors'] else 0


def last_iteration(out):
    """The highest iteration with a report. A later iteration without a report still runs. Without a report, the highest one."""
    numbers = [int(path.name[10:]) for path in out.glob('iteration-*') if path.name[10:].isdecimal()]
    ended = [number for number in numbers if (out / f'iteration-{number}' / improve.REPORT_FILE).is_file()]
    return max(ended or numbers, default=None)


def command_list(root, out, a):
    rules = read_policy(root, a.policy)
    number = last_iteration(out) or 1
    found = Selection(root, out, number, improve.stored_context(root, out, number), rules, log_of(root, out, a.log))
    items, stays = found.select()
    items = [{key: row[key] for key in ('path', 'bytes', 'class', 'reason', 'keeps') if key in row} for row in items]
    shown = [rows if a.limit is None else rows[:a.limit] for rows in (items, stays)]
    more = None
    if len(shown[0]) < len(items) or len(shown[1]) < len(stays):
        options = ''.join(f' {name} {shlex.quote(str(value))}' for name, value in (('--policy', a.policy), ('--log', a.log)) if value)
        more = f'list --out {shlex.quote(relative(root, out))}{options} --limit all'
    return 0, dict(status='listed', items=shown[0], stays=shown[1], classes=sums(items), total=len(items), shown=len(shown[0]),
                   next=more, stays_total=len(stays), stays_reasons=reasons(stays), unread_folders=found.unread_folders())


def command_run(root, out, a):
    number = last_iteration(out)
    if number is None:
        refuse(f'--out {a.out}: the folder holds no iteration-N')
    reply = end_iteration(root, out, number, log=a.log, policy=a.policy)
    return exit_code(reply), reply


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--root', type=Path, default=PACKAGE, metavar='DIR', help='Git repository of the loop')
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('list', 'run'):
        sub = commands.add_parser(name)
        sub.add_argument('--out', required=True, metavar='DIR', help='folder of the loop')
        sub.add_argument('--policy', metavar='FILE', help=f'default {POLICY}')
        sub.add_argument('--log', metavar='DIR', help=f'project log (default {LOG})')
        if name == 'list':
            sub.add_argument('--limit', type=loop_statistics.count, default=LIMIT, metavar='N|all')
    a = parser.parse_args(argv)
    try:
        root = a.root.resolve()
        if improve.git(root, 'rev-parse', '--show-toplevel').stdout.strip() != str(root):
            refuse(f'--root {a.root}: no root folder of a Git repository')
        code, reply = dict(list=command_list, run=command_run)[a.command](root, improve.out_dir(root, a.out), a)
    except improve.Refusal as refusal:
        record_stop(refusal)
        code, reply = 2, dict(status='refused', cause='; '.join(refusal.messages))
    except (Stop, OSError, ValueError, KeyError, TypeError) as error:
        record_stop(error)
        code, reply = 1, dict(status='stopped', cause=f'{type(error).__name__}: {error}')
    print(json.dumps(reply, ensure_ascii=False))
    return code


if __name__ == '__main__':
    sys.exit(main())
