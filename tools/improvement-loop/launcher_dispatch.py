"""Local, single-writer dispatch journal for the improvement-loop coordinator.

The trusted Work runner claims one request before starting a worker. After an
interruption it recovers that worker's response or reports the outstanding
claim. Neither an unanswered claim nor a command with an unknown outcome
authorizes a second execution.
"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile


class DispatchError(RuntimeError):
    """The coordinator cannot advance safely."""


class Paused(DispatchError):
    """Stop before starting the next operation."""


class Waiting(DispatchError):
    def __init__(self, request):
        self.request = request
        super().__init__(f"waiting for {request.stem}")


ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}\Z")
TYPES = {t.__name__: t for t in (bool, int, str, list, dict, float)}
# workflow.js defaults, including failure writers and generalization checks.
ROLE_LIMIT = {"level-1": 20, "level-2": 136, "level-3": 644, "level-4": 1}
MAX_BYTES = 1024 * 1024
TOOLS = 'tools/improvement-loop/'
TARGETS = TOOLS + 'targets.json'


def _encode(value):
    try:
        data = json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
                          separators=(',', ':')).encode()
    except (TypeError, ValueError, OverflowError, RecursionError) as error:
        raise DispatchError("invalid JSON value") from error
    if len(data) > MAX_BYTES:
        raise DispatchError("journal value exceeds size limit")
    return data


def _fingerprint(record):
    return hashlib.sha256(_encode(record)).hexdigest()


def _safe(path):
    """Reject links anywhere in an absolute private workspace path."""
    if '..' in path.parts or any(p.is_symlink() for p in [*path.parents, path]):
        raise DispatchError(f"unsafe path: {path}")
    return path


def _read(path):
    _safe(path)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, 'rb') as stream:
        st = os.fstat(stream.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > MAX_BYTES:
            raise DispatchError(f"invalid journal file: {path.name}")
        try:
            value = json.loads(stream.read(MAX_BYTES + 1))
        except (ValueError, RecursionError) as error:
            raise DispatchError(f"malformed journal file: {path.name}") from error
        if not isinstance(value, dict):
            raise DispatchError(f"invalid journal object: {path.name}")
        return value


def _save(path, value):
    """Publish a complete file and persist both its bytes and directory entry."""
    _safe(path)
    data = _encode(value)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(tmp, path)
            fd = os.open(path.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            tmp.unlink(missing_ok=True)


def _stable_id(identifier):
    if not isinstance(identifier, str) or not ID.fullmatch(identifier):
        raise DispatchError("invalid operation ID")
    return identifier


def _validate_result(schema, result):
    _encode(result)
    if type(result) is not dict or set(result) != set(schema):
        raise DispatchError("worker result keys differ from request schema")
    for key, name in schema.items():
        if name not in TYPES or type(result[key]) is not TYPES[name]:
            raise DispatchError(f"worker result field {key!r} must be {name}")


def _checked_argv(root, argv, round_number, launch):
    """Match the project-owned helper and its fixed positional argument grammar."""
    if not isinstance(argv, (list, tuple)) or any(type(v) is not str for v in argv):
        raise DispatchError("command must be a list of strings")
    if list(argv[:4]) != ['uv', 'run', 'python', '-B'] or len(argv) < 5:
        raise DispatchError("unsupported command prefix")
    script = argv[4]
    if not re.fullmatch(r'tools/improvement-loop/[a-z_]+\.py', script):
        raise DispatchError("unsupported helper path")
    tag = f'round-{round_number}-L{launch}'
    run = tag + r'-target-[0-8]'
    work = 'tmp/improvement-loop/'
    logs = work + 'logs/' + tag + '/'
    args = list(argv[5:])
    patterns = {
        'targets': [['check', TARGETS]],
        'probe_sets': [[TARGETS]],
        'round_collect': [[TARGETS, str(round_number)]],
        'iteration_file': [[TARGETS, '[0-8]', run, '--add-sources', '[0-3]', '--pages',
                            '(?:[0-9]|[1-5][0-9]|60)', '--variant', '[1-3]']],
        'loop_call': [[TARGETS, '[0-8]', run, logs + run + r'-call-(?:[1-9]|1[0-3])', *extra]
                      for extra in ([], ['--end-wait'])],
        'empty_outputs': [[TARGETS, 'index:[0-8]']],
        'test_ids': [[work+'test-ids/'+tag+'/stop', logs+r'tests-stop-[12]\.txt'],
                     *[[work+'test-ids/'+tag+'/stop', logs+f'tests-stop-item-{i}'+r'\.txt',
                        '--candidate', str(i)] for i in range(1, 7)],
                     [work+'test-ids/'+tag+'/stop', logs+r'tests-stop-2\.txt', '--candidate', '7']],
        'clean_rounds': [[str(round_number), '--keep', '3']],
        'apply_proposal': [[work+r'loops/[a-z0-9-]+/iteration-[0-9]+/proposals/P-[0-9]+\.json',
                            logs+r'apply-[1-6]', '--targets', TARGETS]],
        'launcher_phase_git': [['tag', str(round_number), str(launch)],
                               ['commit', str(round_number), str(launch), '[1-7]'],
                               ['snapshot', str(round_number), str(launch), '[1-7]'],
                               ['inspect', str(round_number), str(launch), '[1-7]'],
                               ['review', str(round_number), str(launch), '[1-7]'],
                               ['revert', str(round_number), str(launch), '[0-9a-f]{7,40}']],
    }
    helper = Path(script).stem
    if helper == 'launcher_benchmark':
        base = [str(round_number), str(launch), '[1-3]', '(?:before|after)']
        patterns[helper] = [[verb, *base] for verb in ('prepare', 'suite')]
        if len(args) == 7 and args[0] == 'build':
            config = _read(root / TARGETS)
            if not config or not isinstance(config.get('kbs'), list):
                raise DispatchError("benchmark needs the registered knowledge bases")
            names = [row.get('name') for row in config['kbs'] if isinstance(row, dict)]
            if args[5] in names and re.fullmatch(r'[a-z0-9][a-z0-9-]*', args[5]):
                patterns[helper].append(['build', *base, re.escape(args[5]), '(?:[1-9]|1[0-2])'])
    if helper == 'load_batches' and 6 <= len(args) <= 21:
        patterns[helper] = [[TARGETS, 'index:[0-8]', logs + run + '-load(?:/fixed)?', '[0-9]{1,4}',
                             *(['[0-9]{1,6}'] * (len(args)-5)), '--json']]
    matched = any(len(form) == len(args) and all(re.fullmatch(re.escape(TARGETS) if pattern == TARGETS else pattern, v)
                                                  for pattern, v in zip(form, args))
                  for form in patterns.get(helper, []))
    if not matched:
        raise DispatchError(f"unsupported arguments for {helper}")
    if helper in ('iteration_file', 'loop_call') and args[2] != f'{tag}-target-{args[1]}':
        raise DispatchError("target index does not match run directory")
    if helper in ('loop_call', 'load_batches'):
        index = args[1].removeprefix('index:')
        prefix = logs + f'{tag}-target-{index}-'
        if not args[3 if helper == 'loop_call' else 2].startswith(prefix):
            raise DispatchError("target index does not match log path")
    for item in [script, *args]:
        if '/' in item:
            _safe(root / item)
    if not (root / script).is_file():
        raise DispatchError(f"missing helper {script}")
    return list(argv)


class Context:
    def __init__(self, root, state_dir, round=1, launch=1, seed=1):
        self.root = _safe(Path(root).absolute())
        path = Path(state_dir)
        self.state_dir = _safe(path if path.is_absolute() else self.root / path)
        if not any(self.state_dir.is_relative_to(self.root / prefix) and self.state_dir != self.root / prefix
                   for prefix in ('tmp/improvement-loop', '_local')):
            raise DispatchError("state directory must be inside the private loop workspace")
        self.round, self.launch, self.seed = round, launch, seed
        if any(type(n) is not int for n in (round, launch, seed)) or min(round, launch) < 1:
            raise DispatchError("invalid round, launch, or seed")
        self._lock = None
        self._digest_cache = {}
        self._verified_pins = None

    def __enter__(self):
        self._digest_cache.clear()
        self._verified_pins = None
        probe = subprocess.run(['git', 'rev-parse', '--show-toplevel'], cwd=self.root,
                               capture_output=True, text=True)
        if probe.returncode or Path(probe.stdout.strip()) != self.root:
            raise DispatchError("invalid Git worktree root")
        lock_dir = _safe(self.root / 'tmp/improvement-loop')
        lock_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = _safe(lock_dir / '.launcher.lock')
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        self._lock = os.fdopen(fd, 'r+b')
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode) or os.fstat(fd).st_nlink != 1:
                raise DispatchError("invalid lock file")
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise DispatchError("another coordinator owns the worktree") from error
            for folder in ('requests', 'responses', 'claims', 'operations'):
                _safe(self.state_dir / folder).mkdir(mode=0o700, parents=True, exist_ok=True)
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def __exit__(self, *exc):
        if self._lock is not None:
            self._lock.close()
            self._lock = None

    def _path(self, directory, identifier):
        if self._lock is None:
            raise DispatchError("acquire the worktree lock first")
        return _safe(self.state_dir / directory / (_stable_id(identifier) + '.json'))

    def _request(self, identifier):
        request = _read(self._path('requests', identifier))
        if not request or request.get('id') != identifier:
            raise DispatchError("unknown request")
        body = {k: v for k, v in request.items() if k != 'fingerprint'}
        if request.get('fingerprint') != _fingerprint(body):
            raise DispatchError("request fingerprint mismatch")
        return request

    def _digest(self, path):
        path = _safe(path)
        # ctime changes even when a writer restores the earlier length and mtime.
        try:
            st = path.stat()
        except FileNotFoundError as error:
            raise DispatchError(f"missing custody input or output: {path.name}") from error
        if not stat.S_ISREG(st.st_mode):
            raise DispatchError(f"expected a regular file: {path}")
        identity = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
        if identity not in self._digest_cache:
            with path.open('rb') as stream:
                self._digest_cache[identity] = hashlib.file_digest(stream, 'sha256').hexdigest()
        return self._digest_cache[identity]

    def _versions(self):
        executable = shutil.which('uv')
        if not executable:
            raise DispatchError("uv is unavailable")
        binary = Path(executable).resolve()
        if binary.is_relative_to(self.root):
            raise DispatchError("repository-local uv executable refused")
        run_config = TOOLS + 'run-config.json'
        names = {TARGETS, run_config}
        names.update(str(p.relative_to(self.root)) for pattern in (TOOLS+'*.py', 'kb/*.py')
                     for p in self.root.glob(pattern))
        for name in ('.env', 'pyproject.toml', 'kb/IMPROVEMENT-LOOP.md'):
            if (self.root / name).exists():
                names.add(name)
        envfile = self.root / '.env'
        if '.env' in names:
            for line in _safe(envfile).read_text().splitlines():
                key, sep, value = line.partition('=')
                if sep and key.strip() == 'IMPROVEMENT_LOOP_RUN_CONFIG' and value.strip():
                    cfg = _safe(self.root / value.strip())
                    if not cfg.is_relative_to(self.root):
                        raise DispatchError("run config outside the worktree")
                    run_config = str(cfg.relative_to(self.root))
                    names.add(run_config)
        return {'executable': str(binary), 'executable_sha256': self._digest(binary), 'run_config': run_config,
                'files': {name: self._digest(self.root / name) for name in sorted(names)}}

    def _pins(self, *, fresh=False):
        if self._verified_pins is not None and not fresh:
            return self._verified_pins
        path = _safe(self.state_dir / 'input-pins.json')
        old = _read(path)
        current = self._versions()
        if old is None:
            if any(any((self.state_dir / name).glob('*.json')) for name in ('operations', 'requests')):
                raise DispatchError("missing input pins for an existing operation journal")
            _save(path, current)
        elif old != current:
            # A crash can occur between durable operation completion and publication
            # of the newly authorized pins. A matching receipt reconciles that gap.
            transition = [_fingerprint(old), _fingerprint(current)]
            if not any(record.get('status') == 'done' and record.get('pin_transition') == transition
                       for p in (self.state_dir / 'operations').glob('*.json')
                       if (record := _read(p))):
                changed = sorted(k for k in old.get('files', {}).keys() | current['files'].keys()
                                 if old.get('files', {}).get(k) != current['files'].get(k))
                raise DispatchError(f"code/config custody changed: {', '.join(changed) or 'uv executable'}")
            _save(path, current)
        self._verified_pins = current
        return current

    def _immutable_outputs(self, argv):
        tool = Path(argv[4]).stem
        if tool == 'round_collect':
            paths = [f'tmp/improvement-loop/rounds/round-{self.round}/collect.json']
        elif tool == 'iteration_file':
            config = _read(self.root / TARGETS)
            target = config['targets'][int(argv[6])]
            kb = next(row for row in config['kbs'] if row['name'] == target['kb'])
            folder = Path(kb['loop_dir']) / argv[7]
            if folder.is_absolute() or not folder.is_relative_to('tmp/improvement-loop/loops'):
                raise DispatchError("iteration outputs outside loop directory")
            paths = [str(folder / name) for name in ('iteration.json', 'run-config.json')]
        else:
            paths = []
        return {p: self._digest(self.root / p) for p in paths}

    def _verify_outputs(self, outputs):
        for name, digest in outputs.items():
            path = Path(name)
            if path.is_absolute() or not path.is_relative_to('tmp/improvement-loop'):
                raise DispatchError("invalid recorded output path")
            if self._digest(self.root / path) != digest:
                raise DispatchError(f"immutable helper output changed: {path}")

    def _verify_worker_inputs(self):
        self._pins(fresh=True)
        for p in (self.state_dir / 'operations').glob('*.json'):
            record = _read(p)
            if record.get('status') == 'done':
                self._verify_outputs(record.get('outputs', {}))

    def _pin_transition(self, result, before, after, prior_head):
        if before == after:
            return None
        if (not prior_head or not (result.get('committed') is True or result.get('applied') is True) or
                before['executable'] != after['executable'] or
                before['executable_sha256'] != after['executable_sha256']):
            raise DispatchError("helper changed code/config outside a reviewed commit")
        def git(*args):
            return subprocess.check_output(['git', *args], cwd=self.root)
        head, parent = git('rev-list', '--parents', '-n', '1', 'HEAD').decode().split()
        claimed = result.get('hash', '')
        if parent != prior_head or not re.fullmatch('[0-9a-f]{7,40}', claimed) or not head.startswith(claimed):
            raise DispatchError("helper's commit does not match the authorized transition")
        changed = {k for k in before['files'].keys() | after['files'].keys()
                   if before['files'].get(k) != after['files'].get(k)}
        committed = set(os.fsdecode(git('diff-tree', '--no-commit-id', '--name-only', '--no-renames',
                                        '-r', '-z', head)).split('\0'))
        if not changed <= committed:
            raise DispatchError("code/config changes outside the authorized commit")
        for name in changed:
            if name in after['files'] and hashlib.sha256(git('show', f'{head}:{name}')).hexdigest() != after['files'][name]:
                raise DispatchError(f"working file differs from approved commit: {name}")
        return [_fingerprint(before), _fingerprint(after)]

    def _check_stop(self):
        if _safe(self.state_dir / 'stop-request.json').exists():
            raise Paused('coordinator stop requested')

    def _lease(self, identifier, kind):
        path = self.root / 'tmp/improvement-loop/.launcher-owner.json'
        return path, dict(state=str(self.state_dir.relative_to(self.root)), id=identifier, kind=kind)

    def _acquire(self, identifier, kind):
        path, own = self._lease(identifier, kind)
        active = _read(path)
        if active:
            raise DispatchError(f"worktree operation remains outstanding: {active.get('id')}; recover it first")
        _save(path, own)

    def _release(self, identifier, kind):
        path, own = self._lease(identifier, kind)
        if _read(path) == own:
            _save(path, {})

    def claim(self, identifier):
        self._check_stop()
        self._verify_worker_inputs()
        request = self._request(identifier)
        path = self._path('claims', identifier)
        if _read(path) is not None:
            raise DispatchError("already claimed; recover the original worker before continuing")
        self._acquire(identifier, 'worker')
        _save(path, {'fingerprint': request['fingerprint']})
        return request

    def submit(self, identifier, fingerprint, result):
        self._verify_worker_inputs()
        request = self._request(identifier)
        if request['fingerprint'] != fingerprint or _read(self._path('claims', identifier)) != {'fingerprint': fingerprint}:
            raise DispatchError("response does not match the claimed request")
        _validate_result(request['schema'], result)
        response = {'id': identifier, 'fingerprint': fingerprint, 'result': result}
        path = self._path('responses', identifier)
        old = _read(path)
        if old is None:
            _save(path, response)
        elif old != response:
            raise DispatchError("refusing to replace a completed response")
        self._release(identifier, 'worker')
        return response

    def call(self, identifier, role, brief, schema):
        path = self._path('requests', identifier)
        if role not in ROLE_LIMIT or not isinstance(brief, str) or not brief.strip():
            raise DispatchError("invalid role or empty work request")
        if not isinstance(schema, dict) or any(type(k) is not str or v not in TYPES.values() for k, v in schema.items()):
            raise DispatchError("invalid response schema")
        body = dict(id=identifier, round=self.round, launch=self.launch, seed=self.seed, role=role, brief=brief,
                    schema={k: v.__name__ for k, v in schema.items()})
        request = dict(body, fingerprint=_fingerprint(body))
        old = _read(path)
        if old is None:
            self._check_stop()
            self._verify_worker_inputs()
            if sum(_read(p).get('role') == role for p in path.parent.glob('*.json')) >= ROLE_LIMIT[role]:
                raise DispatchError(f"{role} request limit reached")
            _save(path, request)
        elif old != request:
            raise DispatchError("operation ID reused with changed request")
        else:
            self._pins()
        response = _read(self._path('responses', identifier))
        if response is None:
            self._check_stop()
            if old is not None:
                self._verify_worker_inputs()
            raise Waiting(path)
        expected = {'id': identifier, 'fingerprint': request['fingerprint'], 'result': response.get('result')}
        if response != expected or _read(self._path('claims', identifier)) != {'fingerprint': request['fingerprint']}:
            raise DispatchError("response does not match the claimed request")
        _validate_result(request['schema'], response['result'])
        self._release(identifier, 'worker')
        return response['result']

    def fixed(self, identifier, argv):
        argv = _checked_argv(self.root, argv, self.round, self.launch)
        path = self._path('operations', identifier)
        stamp = _fingerprint({'argv': argv, 'round': self.round, 'launch': self.launch})
        old = _read(path)
        pins = self._pins()
        if old is not None:
            if old.get('fingerprint') != stamp:
                raise DispatchError("operation ID reused with changed argv")
            if old.get('status') == 'done':
                self._verify_outputs(old['outputs'])
                self._release(identifier, 'command')
                return old['result']
            raise DispatchError(f"operation {identifier}: {old.get('status')}; inspect custody before recovery")
        self._check_stop()
        self._verify_worker_inputs()
        pins = self._verified_pins
        can_commit = (argv[4] == TOOLS+'apply_proposal.py' or
                      argv[4] == TOOLS+'launcher_phase_git.py' and argv[5] in ('commit', 'revert'))
        prior_head = (subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=self.root).decode().strip()
                      if can_commit else None)
        self._acquire(identifier, 'command')
        record = dict(fingerprint=stamp, argv=argv, input_fingerprint=_fingerprint(pins),
                      executable=pins['executable'], executable_sha256=pins['executable_sha256'],
                      input_files={name: pins['files'][name] for name in (argv[4], TARGETS, pins['run_config'])})
        _save(path, dict(record, status='started'))
        try:
            env = dict(os.environ, IMPROVEMENT_LOOP_PRESERVE_HISTORY='1', UV_NO_SYNC='1', UV_OFFLINE='1')
            proc = subprocess.run([pins['executable'], *argv[1:]], cwd=self.root, env=env, stdin=subprocess.DEVNULL,
                                  capture_output=True, text=True, check=False)
            lines = proc.stdout.strip().splitlines()
            if not lines or len(lines[-1]) > MAX_BYTES:
                raise ValueError("missing or oversized output")
            result = json.loads(lines[-1])
            if not isinstance(result, dict):
                raise ValueError("helper did not return an object")
            # targets.py emits a structured ok=false with exit 2.
            if proc.returncode and not (argv[4] == TOOLS+'targets.py' and proc.returncode == 2 and result.get('ok') is False):
                raise ValueError(f"helper exited with code {proc.returncode}")
            after = self._versions()
            transition = self._pin_transition(result, pins, after, prior_head)
            _save(path, dict(record, status='done', result=result,
                             outputs=self._immutable_outputs(argv), pin_transition=transition))
            if transition:
                _save(self.state_dir / 'input-pins.json', after)
                self._verified_pins = after
            self._release(identifier, 'command')
            return result
        except (OSError, ValueError, DispatchError) as error:
            _save(path, dict(record, status='failed', error=str(error)[:500]))
            # A failed helper can have changed the workspace before returning.
            # Preserve custody until the coordinator has reconciled the result.
            raise DispatchError(f"operation {identifier} failed: {error}") from error
