"""Read the server profiles of the user, give the wait for the lock of a file, and open a knowledge base file for a read."""
import filecmp
import ipaddress
import json
import math
import os
from pathlib import Path
import stat
from resource_store import dbopen, parse_json
from database import open_database
PROFILE_DEFAULTS = dict(port=5432, schema='engineering_skills', sslmode='verify-full', connect_seconds=10, statement_seconds=30, rest_seconds=20,
                        lock_seconds=1200, repeat_seconds=0.4, test_first_seconds=1, test_most_seconds=60, hook_seconds=1)
SECONDS = ('connect_seconds', 'statement_seconds', 'rest_seconds', 'lock_seconds', 'repeat_seconds', 'test_first_seconds', 'test_most_seconds',
           'hook_seconds')
PROFILE_FIELDS = {'host', 'database', 'user', 'sslrootcert', 'password', *PROFILE_DEFAULTS}
TLS_MODES = ('disable', 'allow', 'prefer', 'require', 'verify-ca', 'verify-full')
PLAIN_MODES = TLS_MODES[:3]     # the connection can stay without TLS, so the address must be on this computer


class StoreFault(ValueError):
    """A server or a profile that gives no answer. cause names the group of the fault. The text names no host, user, database or password."""

    def __init__(self, cause, reason):
        super().__init__(reason)
        self.cause, self.more = cause, {}       # more: further keys for the error of a command


def _text(value):
    return isinstance(value, str) and bool(value.strip()) and '\0' not in value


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


def server_profile(name, profiles):
    if isinstance(profiles, StoreFault):
        raise profiles
    profile = profiles.get(name)
    if profile is None:
        raise StoreFault('profile', f'the user file postgresql.json holds no profile {name}')
    if isinstance(profile, StoreFault):
        raise profile
    return profile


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
    """Open one knowledge base file for a read.

    answer: the connection of the catalogue tools. check: the connection of the file checks. case: a connection that can
    hold temporary tables. statistics: options are the further URI options of kb_stats_readers.Reader, and timeout is the
    argument of lock_wait.
    """
    if purpose == 'statistics':
        return open_database(Path(source).resolve(), 'ro', flags=options, wait=lock_wait(timeout))
    if purpose not in ('answer', 'check', 'case'):
        raise ValueError('unknown purpose of a collection')
    db = dbopen(source)
    if purpose != 'check':
        db.execute(f"PRAGMA query_only={'OFF' if purpose == 'case' else 'ON'}")
        db.execute('PRAGMA trusted_schema=OFF')
    return db
