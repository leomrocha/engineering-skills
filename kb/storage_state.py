"""What this computer knows about the PostgreSQL servers of its profiles and about the open writes of its projects.

Folder: $XDG_STATE_HOME/engineering-skills/storage (default ~/.local/state). Only a project with a server route and a write
command with a server profile use it. A file holds digests, revisions, times and operation IDs, and no host, user, database
or password. A folder that refuses a write stops no call: each call then tests the server.
kb/RESOURCES.md, section "Choose the storage of a project", describes the keys of a reply.
"""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import random
import re
import secrets

VERSION = 1
PLACE = ('host', 'port', 'database', 'schema', 'user')
DENIALS = ('authentication', 'permission')
SIMPLE_ID = re.compile(r'[a-z0-9][a-z0-9-]{0,79}')
REVISION = re.compile(r'(\d+)\.(\d+)')


def now():
    return datetime.now(timezone.utc)


def text_of(moment):
    return moment.isoformat(timespec='milliseconds')


def moment_of(text):
    """The time of a text with a time zone, or None."""
    try:
        found = datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None
    return found if found.tzinfo else found.replace(tzinfo=timezone.utc)


def folder():
    return Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local/state') / 'engineering-skills' / 'storage'


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


def make_folder(place):
    for part in (place.parent, place):
        part.mkdir(mode=0o700, parents=True, exist_ok=True)


@contextmanager
def locked(place):
    """One process at a time reads, changes and replaces a file of the folder. A folder without a lock stops no call."""
    handle = None
    try:
        make_folder(place)
        handle = os.open(place, os.O_RDONLY)
        fcntl.flock(handle, fcntl.LOCK_EX)
    except OSError:
        pass
    try:
        yield
    finally:
        if handle is not None:
            os.close(handle)


def store(path, content):
    """Write one JSON file with the mode 600 in one step, and wait for the disk. Return False when the folder refuses it."""
    part = path.with_name(f'.{path.name}.{os.getpid()}.{secrets.token_hex(4)}.part')
    try:
        make_folder(path.parent)
        with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w', encoding='utf-8') as file:
            json.dump(content, file, ensure_ascii=False, indent=1, sort_keys=True)
            file.flush()
            os.fsync(file.fileno())
        os.replace(part, path)
    except OSError:
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass
        return False
    return True


def read(path):
    """The object of a state file of this version, or None for an absent and for an unreadable file."""
    try:
        found = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) and found.get('version') == VERSION else None


def earlier(revision, other):
    """True when revision stands before other. Only two revisions of the form GENERATION.NUMBER have an order."""
    one, two = (REVISION.fullmatch(text or '') for text in (revision, other))
    return bool(one and two) and tuple(map(int, one.groups())) < tuple(map(int, two.groups()))


# The server of a profile

class ProfileState:
    """The outage of one profile, and the last known identity, revision and denial of its collections.

    The object reads the file once, before the call opens a connection. Each change reads the file again under a
    lock, so that a call keeps the values of another process."""

    def __init__(self, profile):
        self.profile = profile
        self.path = folder() / 'profiles' / (digest([profile.get(name) for name in PLACE]) + '.json')
        self.stored = True
        self.row = self.read()

    def read(self):
        row, valid = read(self.path) or {}, lambda value: value if isinstance(value, dict) else None
        outage, last = valid(row.get('outage')), valid(row.get('last_outage'))
        if outage and not (moment_of(outage.get('since')) and type(outage.get('failures')) is int):
            outage = None
        found = {name: item for name, item in (valid(row.get('collections')) or {}).items() if isinstance(item, dict)}
        return dict(version=VERSION, outage=outage, last_outage=last, denied=valid(row.get('denied')), collections=found)

    def change(self, function):
        """Apply function(row) to the present file, and write the file when a value changed."""
        with locked(self.path.parent):
            self.row = self.read() if self.stored else self.row
            before = json.dumps(self.row, sort_keys=True)
            function(self.row)
            if json.dumps(self.row, sort_keys=True) != before:
                self.stored = store(self.path, self.row)

    def collection(self, name):
        return self.row['collections'].get(name) or {}

    def waiting(self):
        """The outage when the time of its next test lies in the future, or None. A time beyond the highest wait counts as
        passed: the clock of the computer went back."""
        outage = self.row['outage']
        following = moment_of(outage.get('next_test_at')) if outage else None
        if following is None or not self.stored or not self.profile['test_first_seconds']:      # 0 asks for a test at each call, also after a stored wait
            return None
        left = (following - now()).total_seconds()
        return outage if 0 < left <= self.profile['test_most_seconds'] else None

    def failed(self):
        """Record one failed test and the time of the next one: a growing wait with a random part."""
        def note(row):
            outage = row['outage'] or dict(since=text_of(now()), failures=0)
            first, most = self.profile['test_first_seconds'], self.profile['test_most_seconds']
            wait = min(first * 2 ** min(outage['failures'], 60), most) * random.uniform(0.5, 1)
            row['outage'] = dict(outage, failures=outage['failures'] + 1, next_test_at=text_of(now() + timedelta(seconds=wait)))
        self.change(note)

    def test_now(self):
        """The next call tests the server without a wait."""
        def note(row):
            if row['outage']:
                row['outage'] = dict(row['outage'], next_test_at=text_of(now()))
        self.change(note)

    def denied(self, collection, cause):
        """The server refused the identity: at the sign-in for each collection, else for this one. Another cause is no denial."""
        if cause not in DENIALS:
            return
        entry = dict(cause=cause, at=text_of(now()))
        def note(row):
            if cause == 'authentication':
                row['denied'] = row['denied'] or entry
            else:
                held = row['collections'].setdefault(collection, {})
                held['denied'] = held.get('denied') or entry
        self.change(note)

    def denial(self, collection):
        """The denial that was the last answer of the server for this collection, or None."""
        return self.row['denied'] or self.collection(collection).get('denied')

    def difference(self, collection, identity, revision, copy=None):
        """(cause, text) when the server is not the known one or holds an earlier revision, or None.

        copy: the revision of the offline copy. It can be later than each revision that this identity read."""
        known = self.collection(collection)
        if identity and known.get('identity') and identity != known['identity']:
            return 'identity', 'it is another server or database than the known one'
        if earlier(revision, known.get('revision')):
            return 'revision', f"its revision {revision} is earlier than its last known revision {known['revision']}"
        if copy != known.get('accepted_copy') and earlier(revision, copy):
            return 'revision', f'its revision {revision} is earlier than the revision {copy} of the offline copy'
        return None

    def answered(self, collection, identity, revision, *, accept=False, ends=True, copy=None, denied=None):
        """Record an answer of the server for a collection. Return the outage that this answer ended, or None.

        accept takes a server with a difference as the known one, also beside an offline copy with the revision copy. Without
        accept, the known values of such a server stay. denied: the cause when the server refused a part of the collection."""
        ended = []
        def note(row):
            held = row['collections'].get(collection) or {}
            known = held.get('revision')
            other = identity and held.get('identity') and identity != held['identity']
            refused = (held.get('denied') or dict(cause=denied, at=text_of(now()))) if denied else None
            if accept or not other and not earlier(revision, known):
                entry = dict(identity=identity or (None if accept else held.get('identity')), revision=revision, denied=refused,
                             accepted_copy=copy if accept else held.get('accepted_copy'))
                if any(held.get(name, 0) != value for name, value in entry.items()):
                    row['collections'][collection] = dict(entry, seen_at=text_of(now()))
            elif refused:
                row['collections'][collection] = dict(held, denied=refused)
            row['denied'] = None
            if ends and row['outage']:
                ended.append(row['outage'])
                row['last_outage'], row['outage'] = dict(since=row['outage']['since'], ended_at=text_of(now())), None
        self.change(note)
        return ended[0] if ended else None

    def outage(self):
        """The key outage of a reply, or None."""
        outage = self.row['outage']
        if not outage:
            return None
        shown = {name: outage.get(name) for name in ('since', 'failures', 'next_test_at')}
        return shown if self.stored else dict(shown, next_test_at=None, state='not stored')


# The open writes of a project

def writes_folder(project):
    return folder() / 'writes' / hashlib.sha256(str(Path(project).resolve()).encode()).hexdigest()


def write_file(project, ident):
    name = ident if SIMPLE_ID.fullmatch(ident) else 'id.' + hashlib.sha256(ident.encode()).hexdigest()
    return writes_folder(project) / f'{name}.json'


def open_writes(project, collection=None):
    """The records of the writes without an answer, the earliest first. An unreadable record stands in the list with its file name."""
    found = []
    try:
        files = sorted(writes_folder(project).glob('*.json'))
    except OSError:
        return []
    for file in files:
        row = read(file)
        if row is None or not isinstance(row.get('operation_id'), str):
            if file.exists():
                found.append(dict(operation_id=file.stem, command=None, started_at=None, unreadable=True))
        elif collection in (None, row.get('collection')):
            found.append(row)
    return sorted(found, key=lambda row: (row.get('started_at') or '', row['operation_id']))


def pending(project, collection):
    return [{name: row.get(name) for name in ('operation_id', 'command', 'started_at')} | ({'unreadable': True} if row.get('unreadable') else {})
            for row in open_writes(project, collection)]


def begin_write(project, row):
    """Store the record of a write before its transaction. Return False when the folder refuses it."""
    return store(write_file(project, row['operation_id']), dict(row, version=VERSION, state='open'))


def end_write(project, ident):
    try:
        write_file(project, ident).unlink(missing_ok=True)
    except OSError:
        pass
