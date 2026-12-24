"""Settings of the optional local models, and the client of the one process that keeps them loaded.

Two options exist, and both are OFF until the operator turns them on: `classifier` (spaCy, question type and discipline
of a request) and `vectors` (search by meaning). The settings belong to the user of the computer. The process starts on
the first request of an option that is ON, answers on a Unix socket of the user, and ends after a time without requests.
A caller never waits for a model load: a request without an answer in time returns None, and the caller continues with
the word rules or with the word search.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
DEFAULTS = {'classifier': False, 'vectors': False, 'model': None, 'size': None, 'full_size': None}
OPTIONS = ('classifier', 'vectors')
CODE = ('harness/local_models.py', 'kb/model_worker.py', 'kb/request_model.py', 'kb/embedding.py', 'kb/vector_index.py',
        'kb/vector-models.json', 'kb/request-examples.jsonl')
MAX_REPLY = 64 * 1024 * 1024


def settings_path():
    base = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
    return base / 'engineering-skills' / 'local-models.json'


def cache_folder():
    base = Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache')
    return base / 'engineering-skills'


def settings():
    """The settings of the user. An absent file gives the defaults. An unreadable file turns both options OFF."""
    result = dict(DEFAULTS)
    try:
        value = json.loads(settings_path().read_text(encoding='utf-8'))
    except FileNotFoundError:
        return result
    except (OSError, ValueError) as error:
        return dict(result, error=str(error))
    if not isinstance(value, dict):
        return dict(result, error='the settings file holds no JSON object')
    for key in DEFAULTS:
        if key in value and (key not in OPTIONS or type(value[key]) is bool):
            result[key] = value[key]
    return result


def change(**values):
    """Write the changed settings with one rename, and return all settings."""
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    result = {key: value for key, value in {**settings(), **values}.items() if key in DEFAULTS}
    handle, name = tempfile.mkstemp(dir=path.parent, prefix='.local-models-')
    try:
        with os.fdopen(handle, 'w', encoding='utf-8') as stream:
            json.dump(result, stream, indent=1, sort_keys=True)
            stream.write('\n')
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise
    return result


def registry():
    return json.loads((ROOT / 'kb/vector-models.json').read_text(encoding='utf-8'))


def vector_index_path(source):
    """The cache file of the vectors of one knowledge base file."""
    name = hashlib.sha256(str(Path(source).resolve()).encode()).hexdigest()[:24]
    return cache_folder() / 'kb-vectors' / (name + '.sqlite3')


def vector_choice(value, source):
    """Model, first size, second size or None, and vector file of a source, from the settings or the registry."""
    models = registry()
    model = value['model'] or models['default']
    spec = models['models'].get(model)
    if spec is None:
        raise ValueError(f'unknown vector model {model}')
    size = value['size'] or spec['size']
    full_size = spec['full_size'] if value['full_size'] is None else value['full_size']
    return model, size, full_size if full_size and full_size > size else None, vector_index_path(source)


def code_version():
    """Digest of the code of the process. A process with an older digest ends and a new one starts."""
    digest = hashlib.sha256(sys.executable.encode())
    for name in CODE:
        path = ROOT / name
        digest.update(name.encode() + b'\0' + (path.read_bytes() if path.is_file() else b''))
    return digest.hexdigest()


def socket_path():
    # A Unix socket path has at most 103 bytes on macOS. A long cache path gets a folder in the temporary directory.
    folder = cache_folder() / 'worker'
    if len(os.fsencode(folder)) > 85:
        name = hashlib.sha256(os.fsencode(folder)).hexdigest()[:16]
        folder = Path('/tmp') / f'engineering-skills-{os.getuid()}-{name}'
    return folder / 'models.sock'


def private_folder(folder):
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    info = folder.lstat()
    if folder.is_symlink() or info.st_uid != os.getuid():
        raise PermissionError(f'{folder} does not belong to the user')
    if info.st_mode & 0o077:
        folder.chmod(0o700)
    return folder


def start():
    """Start the process, except when it runs or starts already. Return at once."""
    path = socket_path()
    folder = private_folder(path.parent)
    with open(folder / 'start.lock', 'a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        # The process keeps this lock file open, and thus locked, until it ends.
        with open(folder / 'worker.log', 'ab') as log:
            if log.tell() > 1_000_000:
                log.truncate(0)
            subprocess.Popen([sys.executable, '-B', str(ROOT / 'kb/model_worker.py'), str(path), str(lock.fileno())],
                             stdin=subprocess.DEVNULL, stdout=log, stderr=log, cwd='/', start_new_session=True,
                             pass_fds=(lock.fileno(),))
    return True


def exchange(message, timeout):
    """Send one message to the running process. Raise OSError without a process or without an answer in time."""
    end = time.monotonic() + timeout
    path = socket_path()
    if path.parent.is_symlink() or path.parent.stat().st_uid != os.getuid():
        raise PermissionError('the socket folder does not belong to the user')
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as link:
        link.settimeout(timeout)
        link.connect(str(path))
        link.sendall(json.dumps(message, ensure_ascii=False).encode() + b'\n')
        parts, size = [], 0
        while True:
            rest = end - time.monotonic()
            if rest <= 0:
                raise TimeoutError('no answer in time')
            link.settimeout(rest)
            part = link.recv(1 << 16)
            if not part:
                break
            parts.append(part)
            size += len(part)
            if size > MAX_REPLY:
                raise OSError('the answer is too long')
    answer = b''.join(parts)
    if not answer.endswith(b'\n'):
        raise OSError('the answer is incomplete')
    return json.loads(answer)


def request(operation, timeout=0.5, wait=False, **fields):
    """Return the answer of the process, or None without an answer in time. Start the process when none runs.

    With wait, the call repeats until the end of timeout. A refused request raises ValueError with its reason.
    """
    end = time.monotonic() + timeout
    message = dict(fields, operation=operation, version=code_version())
    while True:
        try:
            answer = exchange(message, max(0.05, end - time.monotonic()))
            if answer.get('state') not in ('other-version', 'loading'):
                if answer.get('error'):
                    raise ValueError(answer['error'])
                return answer
            if answer['state'] == 'other-version':
                start()
        except (FileNotFoundError, ConnectionError):
            try:
                start()
            except OSError:
                return None
        except (OSError, json.JSONDecodeError):
            if not wait:
                return None
        if not wait or time.monotonic() >= end:
            return None
        time.sleep(0.05)


def warm(sources):
    """Load the parts of the options that are ON, without a wait. sources() gives the knowledge base files.

    With both options OFF the call reads the settings only. An error of the catalog belongs to the calls that need it.
    """
    value = settings()
    parts = [name for name in OPTIONS if value[name]]
    if not parts:
        return
    vectors = []
    if value['vectors']:
        try:
            for source in sources():
                model, size, full_size, path = vector_choice(value, source)
                if path.is_file():
                    vectors.append(dict(index=str(path), model=model, size=size, full_size=full_size))
        except (OSError, ValueError, KeyError, TypeError):
            pass            # the search itself gives the reason
    try:
        request('warm', 0.3, wait=True, parts=parts, searches=vectors)
    except (OSError, ValueError):
        pass


def stop():
    """End the running process. Return True when a process answered."""
    try:
        exchange(dict(operation='stop'), 2)
        return True
    except (OSError, ValueError):
        return False


def status():
    """Settings, installed parts and the state of the process. The call starts no process."""
    from importlib.util import find_spec

    value = settings()
    try:
        process = exchange(dict(operation='status', version=code_version()), 0.5)
    except (OSError, ValueError):
        process = dict(state='stopped')
    return dict(settings=value, settings_file=str(settings_path()), spacy_installed=find_spec('spacy') is not None,
                process=process)




def classify(text, timeout=0.25):
    """Question type and disciplines from the model with their probabilities, or None when the option gives no answer."""
    if not settings()['classifier']:
        return None
    try:
        return request('classify', timeout, text=text)
    except ValueError:
        return None


def install(option, run=subprocess.run):
    """Install the libraries of an option with the pinned versions of uv.lock. ValueError gives the reason of a failure."""
    from importlib.util import find_spec

    needed, extra = {'classifier': (('spacy',), ['--extra', 'nlp']),
                     'vectors': (('numpy', 'tokenizers', 'safetensors', 'torch', 'transformers'), [])}[option]
    absent = [name for name in needed if find_spec(name) is None]
    if not absent:
        return []
    if not (ROOT / 'uv.lock').is_file():
        raise ValueError(f'{", ".join(absent)} absent, and {ROOT} holds no uv.lock file')
    try:
        done = run(['uv', 'sync', '--inexact', *extra], cwd=ROOT, capture_output=True, text=True, timeout=900)
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError(f'the installation failed: {error}') from error
    if done.returncode:
        raise ValueError('the installation failed: ' + (done.stderr or 'uv sync').strip()[-500:])
    return absent


def get_model(name):
    """Download the absent files of a vector model in a separate process, which compares each file with its digest."""
    done = subprocess.run([sys.executable, '-B', str(ROOT / 'kb/vector_index.py'), 'get-model', name],
                          capture_output=True, text=True, timeout=1800)
    if done.returncode:
        raise ValueError('the model download failed: ' + done.stderr.strip()[-500:])


def control(option, action, argument=None):
    """Run one command of the operator for an option, and return the settings and the state of the process."""
    result = dict(option=option)
    if action == 'on':
        result['installed'] = install(option)
        if option == 'vectors':
            value = settings()
            model, size, full_size, _ = vector_choice(value, ROOT)
            get_model(model)
            change(vectors=True, model=model, size=size, full_size=full_size)
        else:
            change(classifier=True)
        request('warm', 1.0, wait=True, parts=[option])
    elif action == 'off':
        value = change(**{option: False})
        # The process holds the models of both options. It ends, and the other option starts it again on its next call.
        stop()
        if any(value[name] for name in OPTIONS):
            request('warm', 1.0, wait=True, parts=[name for name in OPTIONS if value[name]])
    elif action == 'model':
        spec = registry()['models'].get(argument)
        if spec is None:
            raise ValueError(f'unknown vector model {argument}; known models: ' + ', '.join(sorted(registry()['models'])))
        if settings()['vectors']:
            get_model(argument)
        change(model=argument, size=spec['size'], full_size=spec['full_size'])
    elif action in ('size', 'full_size'):
        value = settings()
        model = value['model'] or registry()['default']
        sizes = registry()['models'][model]['sizes']
        if not argument.isdecimal() or int(argument) not in ([0] if action == 'full_size' else []) + sizes:
            raise ValueError(f'{model} has the sizes ' + ', '.join(map(str, sizes)))
        change(model=model, **{action: int(argument)})
    result.update(status())
    result['on'] = result['settings'][option]
    if option == 'vectors':
        result['models'] = {name: dict(sizes=spec['sizes'], languages=spec['languages'], license=spec['license'])
                            for name, spec in registry()['models'].items()}
        if action in ('model', 'size', 'full_size', 'on'):
            result['next'] = 'Build the vectors of each knowledge base: kb/vector_index.py build --db PATH'
    return result
