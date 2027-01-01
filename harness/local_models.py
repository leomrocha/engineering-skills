"""Settings of the optional local models, and the client of the processes that keep them loaded.

Two options exist: `classifier` (spaCy, question type and discipline of a request) defaults ON, while `vectors`
(search by meaning) defaults OFF. The settings belong to the user of the computer. A project can name the
vector model of its own knowledge base (harness/vector_models.py). Each option has its own process. It starts on the
first request of an option that is ON, answers on a Unix socket of the user, and ends after a time without requests.
A caller never waits for a model load: a request without an answer in time returns None, and the caller continues with
the word rules or with the word search.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import socket
import subprocess
import sys
import tempfile
import time

from .vector_models import cache_folder, declared, further, missing_files, registry, resolve
from kb.database import open_database

ROOT = Path(__file__).resolve().parents[1]
DEFAULTS = {'classifier': True, 'vectors': False, 'model': None, 'size': None, 'full_size': None,
            'discipline_results': 3, 'template_results': 3, 'input_characters': 40000, 'timeout_ms': 250}
INTEGER_SETTINGS = ('discipline_results', 'template_results', 'input_characters', 'timeout_ms')
DISABLED_DEFAULTS = {**DEFAULTS, 'classifier': False, 'vectors': False}
OPTIONS = ('classifier', 'vectors')
CLASSIFIER_FILES = ('kb/request_model.py', 'kb/request-examples.jsonl')
CODE = ('harness/local_models.py', 'harness/vector_models.py', 'kb/model_worker.py', 'kb/embedding.py',
        'kb/vector_index.py', *CLASSIFIER_FILES)
# Package copies with one PROTOCOL and equal library versions share the vector process. Raise the number with each change
# of a message, of the calculation of a vector or of the list CODE.
PROTOCOL = 4
LIBRARIES = {'classifier': ('spacy',), 'vectors': ('numpy', 'tokenizers', 'safetensors', 'torch', 'transformers')}
# The socket of the versions before PROTOCOL 2.
EARLIER_SOCKET = 'models.sock'
# The import shows more than the metadata: psycopg without a libpq library is installed and does not work.
DRIVER_TEST = """import json, sys
result = dict(interpreter=sys.executable)
try:
    import psycopg
    result['driver'] = psycopg.__version__
except ImportError as error:
    result['reason'] = 'the import of psycopg fails: ' + str(error).strip()[-500:]
print(json.dumps(result))
"""
MAX_REPLY = 64 * 1024 * 1024


def settings_path():
    base = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
    return base / 'engineering-skills' / 'local-models.json'


def settings():
    """The settings of the user. An absent file gives the defaults. An unreadable or invalid file turns both options OFF."""
    result = dict(DEFAULTS)
    try:
        value = json.loads(settings_path().read_text(encoding='utf-8'))
    except FileNotFoundError:
        return result
    except (OSError, ValueError) as error:
        return dict(DISABLED_DEFAULTS, error=str(error))
    if not isinstance(value, dict):
        return dict(DISABLED_DEFAULTS, error='the settings file holds no JSON object')
    for key in DEFAULTS:
        if key in INTEGER_SETTINGS and key in value and (type(value[key]) is not int or value[key] < 1):
            result.setdefault('invalid_settings', {})[key] = dict(value=value[key], fallback=DEFAULTS[key])
        elif key in value and (key not in OPTIONS or type(value[key]) is bool):
            result[key] = value[key]
    return result


def change(**values):
    """Write the changed settings with one rename, and return all settings."""
    for key in INTEGER_SETTINGS:
        if key in values and (type(values[key]) is not int or values[key] < 1):
            raise ValueError(f'{key} must be a positive integer')
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        original = json.loads(path.read_text(encoding='utf-8'))
        original = original if isinstance(original, dict) else {}
    except (OSError, ValueError):
        original = {}
    result = {**original, **{key: value for key, value in {**settings(), **values}.items() if key in DEFAULTS}}
    handle, name = tempfile.mkstemp(dir=path.parent, prefix='.local-models-')
    try:
        with os.fdopen(handle, 'w', encoding='utf-8') as stream:
            json.dump(result, stream, indent=1, sort_keys=True)
            stream.write('\n')
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise
    return settings()


def vector_index_path(source, key=None):
    """The cache file of the vectors of one knowledge base file. A key sha256:<32> of a choice has its own file."""
    name = hashlib.sha256(str(Path(source).resolve()).encode()).hexdigest()[:24]
    own = '-' + key.removeprefix('sha256:') if key and key.startswith('sha256:') else ''
    return cache_folder() / 'kb-vectors' / (name + own + '.sqlite3')


def user_model(value):
    """The record of the model of the settings, or of the default of the registry, with its sizes."""
    record = resolve(value['model'] or registry()['default'])
    size = value['size'] or record['size']
    full_size = record['full_size'] if value['full_size'] is None else value['full_size']
    return dict(record, size=size, full_size=full_size if full_size and full_size > size else None)


def named_model(value, name):
    """The record of a name of the registry. The sizes of the settings stand when the model has them, else its own sizes."""
    own = resolve(name)
    record = user_model(dict(value, model=name))
    sizes = own['definition']['sizes']
    return record if record['size'] in sizes and record['full_size'] in (None, *sizes) else own


def _placed(record, source):
    return dict(record, model=record['label'], index=str(vector_index_path(source, record['key'])))


def vector_model(value, source):
    """The record of the model of one knowledge base file, with index, the path of its vectors.

    The choice of the project in kb.json comes first, then the settings of the user, then the default of the registry.
    ValueError gives the fault of a choice. The caller reads the option `vectors` before this call."""
    return _placed(declared(source) or user_model(value), source)


def declared_models(value, source):
    """The placed record of each entry of further_vectors, with weight and named, or its fault as a state of a search."""
    return [dict(model=row['named'], named=row['named'], index='semantic-definition', reason=row['fault']) if 'fault' in row else
            dict(_placed(row['record'] if row['sized'] else named_model(value, row['named']), source),
                 named=row['named'], weight=row['weight']) for row in further(source)]


def vectors_ready(record, marks=None):
    """True when a placed record has its model files and the marks of complete vectors for each size of a search.

    marks keeps the marks of each vector file that the calls read."""
    import sqlite3      # most callers of this module read no vector file

    marks, path = {} if marks is None else marks, record['index']
    if missing_files(record):
        return False
    if path not in marks:
        try:
            db = open_database(Path(path), 'ro', wait=1)
            try:
                marks[path] = dict(db.execute("SELECT key,value FROM vector_state WHERE key GLOB 'ready:*' OR key GLOB 'definition:*'"))
            finally:
                db.close()
        except (sqlite3.Error, ValueError):
            marks[path] = {}        # an absent or unreadable file gives no vectors
    return marks[path].get(f"definition:{record['key']}", record['digest']) == record['digest'] and all(
        f"ready:{record['key']}:{size}" in marks[path] for size in (record['size'], record['full_size']) if size)


def further_models(value, source, names):
    """The models that a search uses beside the model of the knowledge base, for the names of the caller.

    The word all selects each entry of further_vectors, and each model of the registry with its files and its vectors.
    A name is a label or a name of these entries, or a name of the registry. The function compares a name with these texts
    only and opens no file of this name. A row is a placed record with weight and named, or it holds index and reason
    for an entry with a fault and for an unknown name. The model of the knowledge base is in no row, and a model with an
    equal digest counts once. The name of the model of the knowledge base selects another model with this name."""
    try:
        default = vector_model(value, source)
    except ValueError:
        default = {}
    entries, known, marks, result = declared_models(value, source), registry()['models'], {}, []
    registered = lambda name: dict(_placed(named_model(value, name), source), named=name, weight=1)
    for name in dict.fromkeys(names):
        if name == 'all':
            result += entries + [row for row in map(registered, known) if vectors_ready(row, marks)]
            continue
        if name == default.get('label'):
            continue
        found = [row for row in entries if row.get('label') == name] or [
            row for row in entries if name in (row.get('name'), row['named'] if 'reason' in row else None)]
        if not found and name in known:
            found = [registered(name)]
        if not found and name == default.get('name'):
            continue
        faults = ''.join('. ' + row['reason'] for row in entries if 'reason' in row)
        result += found or [dict(model=name, named=name, index='semantic-model-unknown', reason=(
            f'neither further_vectors of kb.json nor the registry names the model {name}{faults}'))]
    seen, rows = {default.get('digest')}, []
    for row in result:
        key = row.get('digest') or (row['model'], row['reason'])
        if key not in seen:
            seen.add(key)
            rows.append(row)
    return rows


def with_model(text, record):
    """A reason or an instruction with the command that builds the vectors of a further model.

    A command with --db alone names the model of the knowledge base. A further model needs --model and its sizes."""
    command = 'kb/vector_index.py build --db "$KB_PATH"'
    if text == 'the source has no vector index':
        text += f'. Build them: {command}'
    options = f" --model {shlex.quote(record['named'])}" + ''.join(
        f' --size {size}' for size in (record['size'], record['full_size']) if size)
    return text.replace(command, command + options)


def code_version():
    """Digest of the code of the process. A caller of the same package copy with another digest ends the process."""
    digest = hashlib.sha256()
    for name in CODE:
        path = ROOT / name
        digest.update(name.encode() + b'\0' + (path.read_bytes() if path.is_file() else b''))
    return digest.hexdigest()


_VERSIONS = {}      # option -> the state of the folders of sys.path, and the versions


def _folder_times():
    result = []
    for name in sys.path:
        try:
            result.append((name, os.stat(name or '.').st_mtime_ns))
        except OSError:
            result.append((name, None))
    return result


def environment(option):
    """12 characters for the Python version and the library versions of an option, and for the files of the classifier."""
    folders = _folder_times()
    if _VERSIONS.get(option, (None,))[0] != folders:
        from importlib import metadata      # most callers of this module need no process, and the import takes time

        versions = ['.'.join(map(str, sys.version_info[:3]))]
        for name in LIBRARIES[option]:
            try:
                versions.append(f'{name} {metadata.version(name)}')
            except metadata.PackageNotFoundError:
                versions.append(f'{name} absent')
        _VERSIONS[option] = folders, versions
    digest = hashlib.sha256(json.dumps(_VERSIONS[option][1]).encode())
    if option == 'classifier':
        for name in CLASSIFIER_FILES:
            path = ROOT / name
            digest.update(hashlib.sha256(path.read_bytes() if path.is_file() else b'').digest())
    return digest.hexdigest()[:12]


def socket_folder():
    # A Unix socket path has at most 103 bytes on macOS, and a socket name has at most 30. A long cache path gets a
    # folder in the temporary directory.
    folder = cache_folder() / 'worker'
    if len(os.fsencode(folder)) > 70:
        name = hashlib.sha256(os.fsencode(folder)).hexdigest()[:16]
        folder = Path('/tmp') / f'engineering-skills-{os.getuid()}-{name}'
    return folder


def bound_classifier_identity():
    """Use a separate classifier for the currently verified project runtime."""
    folder = ROOT.parent
    if folder.name != 'runtime' or folder.parent.name != '.engineering-skills':
        return None
    binding = folder.parent / 'binding.json'
    try:
        if binding.resolve() != binding:
            return None
        value = json.loads(binding.read_bytes())
        project = binding.parent.parent
        pins = value['code_sha256']
        if (value.get('scope') != 'project' or value.get('code_binding_version') != 1
                or project / value['runtime_path'] != ROOT
                or any(hashlib.sha256((ROOT / path).read_bytes()).hexdigest() != pins.get(path)
                       for path in ('harness/local_models.py', 'kb/model_worker.py', *CLASSIFIER_FILES))):
            return None
    except (OSError, ValueError, TypeError, KeyError, AttributeError):     # a damaged binding verifies nothing
        return None
    return hashlib.sha256(os.fsencode(ROOT) + code_version().encode()).hexdigest()


def socket_path(option):
    namespace = environment(option)
    if option == 'classifier' and (project := bound_classifier_identity()):
        namespace = hashlib.sha256((namespace + project).encode()).hexdigest()[:12]
    return socket_folder() / f'{option}-{PROTOCOL}-{namespace}.sock'


def private_folder(folder):
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    info = folder.lstat()
    if folder.is_symlink() or info.st_uid != os.getuid():
        raise PermissionError(f'{folder} does not belong to the user')
    if info.st_mode & 0o077:
        folder.chmod(0o700)
    return folder


def start(option, *, expected=None):
    """Start the process of an option, except when it runs or starts already. Return at once."""
    path = socket_path(option)
    if expected is not None and path != expected:
        raise ValueError('project classifier namespace changed')
    cache_folder().mkdir(parents=True, exist_ok=True)       # The process ends when this folder is absent.
    folder = private_folder(path.parent)
    with open(path.with_suffix('.lock'), 'a') as lock:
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


def exchange(path, message, timeout):
    """Send one message to the process of a socket. Raise OSError without a process or without an answer in time."""
    end = time.monotonic() + timeout
    if path.parent.is_symlink() or path.parent.stat().st_uid != os.getuid():
        raise PermissionError('the socket folder does not belong to the user')
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as link:
        link.settimeout(timeout)
        link.connect(str(path))
        link.sendall(json.dumps(dict(message, root=str(ROOT)), ensure_ascii=False).encode() + b'\n')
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


def request(operation, timeout=0.5, wait=False, *, option=None, loading=None, missing=False, **fields):
    """Return the answer of the process, or None without an answer in time. Start the process when none runs.

    With wait, the call repeats until the end of timeout. loading is a shorter time for the start of the process and for
    a load: the call then waits for a calculation until timeout, and for a load until loading. A refused request raises
    ValueError with its reason. The answer `missing` raises ValueError too, or returns with missing=True.
    model is a record of vector_models.resolve or a name of the registry.
    """
    begin = time.monotonic()
    end, load_end = begin + timeout, begin + (timeout if loading is None else min(loading, timeout))
    option = option or ('classifier' if operation == 'classify' else 'vectors')
    if fields.get('model') is not None:
        fields['model'] = resolve(fields['model'])
    message = dict(fields, operation=operation, version=code_version())
    while True:
        try:
            remaining = end - time.monotonic()
            if remaining <= 0:
                return None
            answer = exchange(socket_path(option), message, remaining)
            state = answer.get('state')
            if state not in ('other-version', 'loading'):
                if answer.get('error') or state == 'missing' and not missing:
                    raise ValueError(answer.get('error') or answer['reason'])
                return answer
            if state == 'other-version':
                start(option)
        except (FileNotFoundError, ConnectionError):
            try:
                start(option)
            except OSError:
                return None
        except (OSError, json.JSONDecodeError):
            if not wait:
                return None
        if not wait or time.monotonic() >= load_end:
            return None
        time.sleep(min(0.05, max(0, load_end - time.monotonic())))


def warm(sources):
    """Load the parts of the options that are ON, without a wait. sources() gives the knowledge base files.

    With both options OFF the call reads the settings only. An error of the catalog belongs to the calls that need it.
    """
    value = settings()
    if value['classifier']:
        _warm('classifier')
    if not value['vectors']:
        return
    searches = []
    try:
        paths = list(sources())
    except (OSError, ValueError, KeyError, TypeError):
        paths = []
    for source in paths:
        try:
            record = vector_model(value, source)
            if Path(record['index']).is_file() and not missing_files(record):
                searches.append(dict(index=record['index'], model=record, size=record['size'], full_size=record['full_size']))
        except (OSError, ValueError, KeyError, TypeError):
            pass            # the search itself gives the reason, and the other sources load
    _warm('vectors', searches=searches)


def _warm(option, timeout=0.3, **fields):
    try:
        request('warm', timeout, wait=True, option=option, parts=[option], **fields)
    except (OSError, ValueError):
        pass


def sockets(option=None):
    """The sockets of an option, or of both, that the folder holds, and the socket of the earlier versions."""
    folder = socket_folder()
    try:
        info = folder.lstat()
    except OSError:
        return []
    if folder.is_symlink() or info.st_uid != os.getuid():
        return []
    return [path for name in ((option,) if option else OPTIONS) for path in sorted(folder.glob(f'{name}-*.sock'))] + [
        path for path in [folder / EARLIER_SOCKET] if path.exists()]


def stop(option=None):
    """End each process of an option, or of both, and a process of an earlier version. True when a process answered."""
    answered = False
    for path in sockets(option):
        try:
            exchange(path, dict(operation='stop'), 2)
            answered = True
        except (OSError, ValueError):
            pass
    return answered


def status():
    """Settings, installed parts, the state of the vector process and of each process. The call starts no process."""
    from importlib.util import find_spec

    def ask(path):
        try:
            return exchange(path, dict(operation='status', version=code_version()), 0.5)
        except (OSError, ValueError):
            return dict(state='stopped')
    value, own = settings(), socket_path('vectors')
    processes = {path.name: ask(path) for path in sockets()}
    return dict(settings=value, settings_file=str(settings_path()), spacy_installed=find_spec('spacy') is not None,
                process=processes.get(own.name, dict(state='stopped')), processes=processes)


def classify(text, timeout=0.25, *, context=None):
    """Question type and disciplines from the model with their probabilities, or None when the option gives no answer."""
    if not settings()['classifier']:
        return None
    try:
        return request('classify', timeout, text=text, **({'context': context} if context is not None else {}))
    except ValueError:
        return None


def classify_detailed(text, context=None, *, timeout=None, offset=0, continuation=None):
    """Classify transport-safe batches and return their scores and exact character coverage.

    Context is advisory and separate from the text. An incomplete result carries an offset for the same text and context.
    The operation never trains weights and grants no authority.
    """
    if not isinstance(text, str) or type(offset) is not int or not 0 <= offset <= len(text):
        raise ValueError('expected text and a valid character offset')
    value = settings()
    started = time.monotonic()
    wait = value['timeout_ms'] / 1000 if timeout is None else timeout
    if not isinstance(wait, (int, float)) or isinstance(wait, bool) or wait <= 0:
        raise ValueError('timeout must be positive')
    deadline = started + wait
    context = {} if context is None else context
    if not isinstance(context, dict):
        raise ValueError('context must be an object')
    try:
        context_bytes = json.dumps(context, ensure_ascii=False, sort_keys=True).encode()
    except (TypeError, ValueError) as error:
        raise ValueError('context must contain JSON values') from error
    text_digest = hashlib.sha256(text.encode()).hexdigest()
    context_digest = hashlib.sha256(context_bytes).hexdigest()
    revision = code_version()
    pinned_weight = None
    if continuation is not None:
        if (not isinstance(continuation, dict) or continuation.get('text_sha256') != text_digest
                or continuation.get('context_sha256') != context_digest
                or continuation.get('worker_revision') != revision
                or type(continuation.get('offset')) is not int or not 0 <= continuation['offset'] <= len(text)):
            raise ValueError('continuation does not match the text, context and worker revision')
        offset = continuation['offset']
        pinned_weight = continuation.get('weight_identity')
    elif offset:
        raise ValueError('continuation pins are required for a nonzero offset')
    rows, split_terms, position, state, reason, first_overrun = [], [], offset, 'success', None, None
    def frame(chunk):
        return dict(operation='classify_v2', inference_version=2, version=revision, text=chunk, context=context)
    def fits(chunk):
        message = dict(frame(chunk), root=str(ROOT))
        return len(json.dumps(message, ensure_ascii=False).encode()) + 1 <= (1 << 20)
    if not value['classifier']:
        state, reason = 'disabled', value.get('error', 'classifier is off')
    elif not fits(''):
        state, reason = 'failure', 'context and framing exceed the worker envelope'
    while state == 'success' and position < len(text):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            state, reason = 'timeout', 'classification wait elapsed'
            first_overrun = round((time.monotonic() - started) * 1000, 3)
            break
        end = min(len(text), position + value['input_characters'])
        if not fits(text[position:end]):
            low, high = position, end
            while low < high:
                mid = (low + high + 1) // 2
                if fits(text[position:mid]):
                    low = mid
                else:
                    high = mid - 1
            end = low
        if end < len(text) and end > position and not text[end - 1].isspace() and not text[end].isspace():
            boundary = end
            while boundary > position and not text[boundary - 1].isspace():
                boundary -= 1
            if boundary > position:
                end = boundary
            else:
                next_space = re.search(r'\s', text[end:])
                term_end = end + next_space.start() if next_space else len(text)
                if fits(text[position:term_end]):
                    end = term_end
                else:
                    split_terms.append(dict(start=position, end=term_end, split_at=end))
        if end == position:
            state, reason = 'failure', 'one term exceeds the configured batch or transport envelope'
            break
        try:
            answer = exchange(socket_path('classifier'), frame(text[position:end]), remaining)
        except (FileNotFoundError, ConnectionError):
            try:
                start('classifier')
                state, reason = 'loading', 'classifier worker started; retry the same continuation'
            except OSError as error:
                state, reason = 'failure', str(error)
            break
        except TimeoutError:
            state, reason = 'timeout', 'classifier did not answer before the deadline'
            first_overrun = round((time.monotonic() - started) * 1000, 3)
            break
        except (OSError, ValueError) as error:
            state, reason = 'failure', str(error)
            break
        if time.monotonic() > deadline:
            state, reason = 'timeout', 'classifier answer arrived after the deadline'
            first_overrun = round((time.monotonic() - started) * 1000, 3)
            break
        status = answer.get('state')
        if status != 'ready' or answer.get('inference_version') != 2:
            state = {'loading': 'loading', 'missing': 'missing', 'other-version': 'incompatible',
                     'ready': 'incompatible'}.get(status, 'failure')
            reason = answer.get('reason') or answer.get('error') or f'worker state: {status}'
            break
        scores = (answer.get('kinds'), answer.get('disciplines'))
        if not all(isinstance(group, dict) and all(isinstance(name, str) and type(score) in (int, float)
                       and math.isfinite(score) and 0 <= score <= 1 for name, score in group.items()) for group in scores):
            state, reason = 'failure', 'worker returned invalid classification scores'
            break
        weight = answer.get('weight_identity')
        if not isinstance(weight, str) or not weight or pinned_weight is not None and weight != pinned_weight:
            state, reason = 'incompatible', 'classifier weight identity changed during the request'
            break
        pinned_weight = weight
        rows.append(dict(start=position, end=end, weight_identity=answer.get('weight_identity'),
                         kinds=answer.get('kinds', {}), disciplines=answer.get('disciplines', {}),
                         context_evidence=answer.get('context_evidence')))
        position = end
    elapsed = round((time.monotonic() - started) * 1000, 3)
    if first_overrun is None and elapsed > wait * 1000:
        first_overrun = elapsed
    next_batch = None if position == len(text) else dict(offset=position, text_sha256=text_digest, context_sha256=context_digest,
                                                         worker_revision=revision, weight_identity=pinned_weight)
    return dict(inference_version=2, state=state, reason=reason, batches=rows,
                coverage=dict(start=offset, examined_end=position, total=len(text),
                              complete=position == len(text), whole_terms=not split_terms,
                              split_terms=split_terms, continuation=next_batch),
                elapsed_ms=elapsed, first_overrun_ms=first_overrun, worker_revision=revision)


def classify_loaded(text, timeout=0.25, *, context=None):
    """Use a ready classifier, without starting a worker or directing it to train."""
    if not settings()['classifier']:
        return None
    try:
        version = code_version()
        path = socket_path('classifier')
        deadline = time.monotonic() + timeout
        ready = exchange(path, dict(operation='status', version=version), timeout)
        remaining = deadline - time.monotonic()
        if ready.get('same_code') is not True or remaining <= 0:
            return None
        answer = exchange(path, dict(operation='classify_loaded', text=text, version=version,
                                     **({'context': context} if context is not None else {})), remaining)
    except (OSError, ValueError):
        return None
    if answer.get('state') != 'ready':
        return None
    return dict(answer, worker_revision=version)


def cached_classifier_directory():
    """Resolve the existing cache ABI without entering the model's training loader."""
    from importlib.metadata import version

    digest = hashlib.sha256((ROOT / 'kb/request-examples.jsonl').read_bytes()
                            + (ROOT / 'kb/request_model.py').read_bytes() + version('spacy').encode())
    target = cache_folder() / 'models' / ('request-' + digest.hexdigest()[:16])
    if not all(path.is_dir() and path.resolve() == path and path.stat().st_uid == os.getuid()
               for path in (target, target / 'kinds', target / 'roles')):
        raise ValueError('matching owner-local classifier cache unavailable')
    return target


def warm_cached_classifier(timeout=30):
    """Explicitly warm the bound project classifier using only its verified existing cache."""
    identity = bound_classifier_identity()
    if not identity or not settings()['classifier']:
        raise ValueError('bound project classifier is disabled or unverifiable')
    cached = cached_classifier_directory()
    path = socket_path('classifier')
    revision = code_version()
    message = dict(operation='warm_cached_classifier', cache_identity=cached.name, version=revision)
    deadline = time.monotonic() + timeout
    while (remaining := deadline - time.monotonic()) > 0:
        if bound_classifier_identity() != identity:
            raise ValueError('project classifier runtime changed')
        try:
            response = exchange(path, message, min(remaining, 1))
        except (FileNotFoundError, ConnectionError):
            start('classifier', expected=path)
        except (OSError, ValueError):
            pass
        else:
            if response.get('state') == 'ready' and response.get('cache_identity') == cached.name:
                return dict(response, project_classifier=identity, worker_revision=revision)
            if response.get('error') or response.get('state') == 'other-version':
                raise ValueError('cached project classifier refused the verified load')
        time.sleep(min(0.05, remaining))
    raise ValueError('cached project classifier did not become ready')


def driver_state(run=subprocess.run, *, root=None, seconds=1200):
    """The driver of PostgreSQL in the interpreter that the MCP registration starts, which can differ from this one.

    driver is the version of psycopg, or None with the reason. install is the command that adds the driver. root is the package
    that the registration names (default: ROOT). seconds is the time limit of the test, and 0 sets no limit.
    The call changes nothing: without an environment in root, uv run would make an empty one, so the call ends before it."""
    root = Path(root or ROOT)
    install = ['uv', 'sync', '--locked', '--inexact', '--extra', 'postgresql', '--project', str(root)]
    result = dict(driver=None, interpreter=None, install=shlex.join(install))
    environment = root / (os.environ.get('UV_PROJECT_ENVIRONMENT') or '.venv')
    if not environment.is_dir():
        return dict(result, reason=f'the environment {environment} is absent')
    # The start of the registration in installers/native/build.py.
    command = ['uv', 'run', '--no-sync', '--offline', '--no-cache', '--project', str(root), 'python', '-B', '-c', DRIVER_TEST]
    try:
        done = run(command, cwd=root, capture_output=True, text=True, timeout=seconds or None)
        if done.returncode:
            return dict(result, reason='the interpreter of the registration does not start: ' + (done.stderr or '').strip()[-500:])
        return dict(result, **json.loads(done.stdout.splitlines()[-1]))
    except FileNotFoundError:
        return dict(result, reason='the command uv is absent')
    except (OSError, subprocess.SubprocessError, ValueError, IndexError) as error:
        return dict(result, reason=f'the test of the driver failed: {error}')


def install_driver(run=subprocess.run, *, root=None, seconds=9000):
    """Install the driver of PostgreSQL for the interpreter of driver_state. Return the installed names. seconds: as in driver_state."""
    root = Path(root or ROOT)
    before = driver_state(run, root=root, seconds=seconds)
    if before['driver']:
        return []
    if not (root / 'uv.lock').is_file():
        raise ValueError(f'psycopg absent, and {root} holds no uv.lock file')
    try:
        done = run(shlex.split(before['install']), cwd=root, capture_output=True, text=True, timeout=seconds or None)
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError(f'the installation failed: {error}') from error
    if done.returncode:
        raise ValueError('the installation failed: ' + (done.stderr or 'uv sync').strip()[-500:])
    after = driver_state(run, root=root, seconds=seconds)
    if not after['driver']:
        raise ValueError(f"psycopg absent in {after['interpreter'] or root} after uv sync: {after['reason']}")
    return ['psycopg']


def install(option, run=subprocess.run, *, seconds=9000):
    """Install the libraries of an option with the pinned versions of uv.lock. ValueError gives the reason of a failure.

    postgresql is the driver of the knowledge server. Only a request of the user starts this installation. seconds: as in driver_state."""
    from importlib import invalidate_caches
    from importlib.util import find_spec

    if option == 'postgresql':
        return install_driver(run, seconds=seconds)
    extra = {'classifier': ['--extra', 'nlp'], 'vectors': []}[option]
    absent = [name for name in LIBRARIES[option] if find_spec(name) is None]
    if not absent:
        return []
    if not (ROOT / 'uv.lock').is_file():
        raise ValueError(f'{", ".join(absent)} absent, and {ROOT} holds no uv.lock file')
    try:
        done = run(['uv', 'sync', '--inexact', *extra], cwd=ROOT, capture_output=True, text=True, timeout=seconds or None)
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError(f'the installation failed: {error}') from error
    if done.returncode:
        raise ValueError('the installation failed: ' + (done.stderr or 'uv sync').strip()[-500:])
    invalidate_caches()
    left = [name for name in absent if find_spec(name) is None]
    if left:
        raise ValueError(f'{", ".join(left)} absent in {sys.executable} after uv sync in {ROOT}')
    return absent


def get_model(name, seconds=18000):
    """Download the absent files of a vector model in a separate process, which compares each file with its digest.

    name is a name of the registry or the path of a definition file. seconds: as in driver_state."""
    done = subprocess.run([sys.executable, '-B', str(ROOT / 'kb/vector_index.py'), 'get-model', str(name)],
                          capture_output=True, text=True, timeout=seconds or None)
    if done.returncode:
        raise ValueError('the model download failed: ' + done.stderr.strip()[-500:])


def control(option, action, argument=None):
    """Run one command of the operator for an option, and return the settings and the state of the process."""
    result = dict(option=option)
    if action == 'on':
        result['installed'] = install(option)
        if option == 'vectors':
            record = user_model(settings())
            get_model(record['name'])
            change(vectors=True, model=record['name'], size=record['size'], full_size=record['full_size'])
        else:
            change(classifier=True)
        _warm(option, 1.0)
    elif action == 'off':
        change(**{option: False})
        stop(option)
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
