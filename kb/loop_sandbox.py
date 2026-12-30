"""Run loop-selected unittest identifiers in a sandbox: one policy and its translation for each host.

The policy: a test process reads the disposable tree, the Python runtime, the project packages and the system programs and
libraries. It writes the disposable tree and its own temporary folder. It has no network. It reads no private file of the
disposable tree. A child process stays in the same sandbox. Linux translates the policy to Bubblewrap mounts and
namespaces. macOS translates it to a Seatbelt profile of sandbox-exec. Each other host raises SandboxUnavailable.
With in_place, the tree is the project itself (a trial of DreamOn): the test process then writes its temporary folder only.
On macOS it sees each path that Git ignores as absent, as in a new clone.
"""
from contextlib import contextmanager, suppress
import ctypes
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import sysconfig
import tempfile
import time

from loop_custody import local_path, validate_test_id


BWRAP = Path('/usr/bin/bwrap')
SEATBELT = Path('/usr/bin/sandbox-exec')
# macOS: the system programs of a child process. The developer tools hold git; /usr/bin/git only forwards to them.
DARWIN_PROGRAMS = ('/Library/Developer/CommandLineTools', '/usr/bin', '/bin', '/usr/share',
                   '/sbin/sha256sum')  # The only program of /sbin: test_package checks an archive with it.
CLEAN_ENV = {'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8'}
ROOT = Path(__file__).resolve().parent.parent
TIMEOUT = 600
# The unittest runner of each test process of the loop. The text needs the variable token. After the normal output, the
# runner writes one line: the token, a space and the JSON object from test identifier to outcome. A test with several
# results (subtests, a second load) keeps the last one of ORDER. An error of setUpClass (M.C) has the key M.C.setUpClass.
OUTCOME_RUNNER = """
import json, re, sys, unittest
ORDER = ('passed', 'skipped', 'expected_failure', 'unexpected_success', 'failure', 'error')
class Outcomes(unittest.TextTestResult):
    def __init__(self, *args, **options):
        super().__init__(*args, **options)
        self.outcomes = {}
    def note(self, test, outcome):
        name = re.sub(r'^(\\w+) \\((.+)\\)$', r'\\2.\\1', getattr(test, 'test_case', test).id())
        self.outcomes[name] = max(outcome, self.outcomes.get(name, outcome), key=ORDER.index)
    def addSuccess(self, test):
        super().addSuccess(test)
        self.note(test, 'passed')
    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self.note(test, 'skipped')
    def addExpectedFailure(self, test, err):
        super().addExpectedFailure(test, err)
        self.note(test, 'expected_failure')
    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self.note(test, 'unexpected_success')
    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.note(test, 'failure')
    def addError(self, test, err):
        super().addError(test, err)
        self.note(test, 'error')
    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is not None:
            self.note(test, 'failure' if issubclass(err[0], test.failureException) else 'error')
class Runner(unittest.TextTestRunner):
    resultclass = Outcomes
    def run(self, suite):
        result = super().run(suite)
        self.stream.write('\\n' + token + ' ' + json.dumps(result.outcomes) + '\\n')
        self.stream.flush()
        return result
"""
NAMED_TESTS = "unittest.main(module=None, argv=['unittest', *sys.argv[1:]], testRunner=Runner)"


def outcome_token():
    """A new token of the outcome line: no text that a test prints equals it by accident."""
    return 'outcomes-' + secrets.token_hex(16)


def read_outcomes(text, token):
    """The text without the outcome line of the token, and its JSON object. The object is None without the line."""
    head, mark, tail = text.rpartition(f'\n{token} ')
    if not mark:
        return text, None
    line, _, rest = tail.partition('\n')
    try:
        return head + rest, json.loads(line)
    except ValueError:
        return text, None


class SandboxUnavailable(RuntimeError):
    """No supported test sandbox can run with the requested custody."""


class SandboxTimeout(SandboxUnavailable):
    """The test process reached its time limit. args: the message and the output before the stop."""

    def __str__(self):
        return self.args[0]


def namespace_args():
    if not BWRAP.is_file() or not os.access(BWRAP, os.X_OK):
        raise SandboxUnavailable(f'missing executable {BWRAP}')
    args = [str(BWRAP), '--unshare-all', '--unshare-user', '--unshare-net', '--unshare-pid',
            '--disable-userns', '--die-with-parent', '--new-session', '--cap-drop', 'ALL',
            '--clearenv', '--setenv', 'PATH', '/usr/bin:/bin', '--setenv', 'LANG', 'C.UTF-8',
            '--setenv', 'HOME', '/tmp/home', '--setenv', 'TMPDIR', '/tmp',
            '--dev', '/dev', '--proc', '/proc', '--tmpfs', '/tmp', '--dir', '/tmp/home']
    for path in ('/usr/bin', '/usr/lib', '/usr/lib64', '/lib', '/lib64', '/bin'):
        item = Path(path)
        if item.is_symlink():
            args.extend(['--symlink', os.readlink(item), path])
        elif item.is_dir():
            args.extend(['--ro-bind', path, path])
    return args


def worker_policy():
    """The macOS system libraries, system files and kernel values of the procedure sandbox (harness/worker.py)."""
    spec = importlib.util.spec_from_file_location('loop_sandbox_worker', ROOT / 'harness/worker.py')
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    return worker


def run_mark(scratch):
    """A service name that only the profile of the run of scratch allows. No service has this name, so the rule grants
    nothing. It identifies the processes of the run also when the scratch folder is absent."""
    return 'loop-test-run.' + hashlib.sha256(os.fsencode(scratch)).hexdigest()


def seatbelt_args(directories=(), writable=(), masks=(), tree=None, mark=None, absent=()):
    """Translate the policy for sandbox-exec. Each path is a profile parameter, so a path needs no quoting.

    Seatbelt matches resolved paths, and a later rule replaces an earlier one. A process has no network, Mach service or
    signal to a process outside the sandbox under (deny default). Path metadata stays readable, but not for the paths absent."""
    if not SEATBELT.is_file() or not os.access(SEATBELT, os.X_OK):
        raise SandboxUnavailable(f'missing executable {SEATBELT}')
    worker = worker_policy()
    parameters = []

    def rules(kind, paths):
        found = []
        for path in paths:
            name = f'P{len(parameters) // 2}'
            parameters.extend(['-D', f'{name}={Path(path).resolve()}'])
            found.append(f'({kind} (param "{name}"))')
        return ' '.join(found)

    programs = [*DARWIN_PROGRAMS, *worker.SYSTEM_LIBRARIES['darwin'], *directories, *writable]
    readable = f"{rules('subpath', programs)} {rules('literal', [*worker.SYSTEM_FILES['darwin'], os.devnull])}"
    profile = ['(version 1)', '(deny default)', '(allow process-fork)',
               f'(allow process-exec* {readable})',
               '(allow signal (target same-sandbox))',
               '(allow file-read-metadata)',
               f'(allow file-read* file-map-executable {readable})',
               f"(allow file-write* {rules('subpath', writable)} {rules('literal', [os.devnull])})",
               f"(allow sysctl-read {' '.join(worker.SYSCTL_NAMES)})",
               '(deny process-info*)',
               '(allow process-info* (target same-sandbox))',
               # The list of the process numbers has no target. A program of a test finds its own child processes with it.
               '(allow process-info-listpids)',
               # A clone of a folder would copy a private file to a path that no rule names.
               '(deny file-clone)']
    if mark:
        profile.append(f'(allow mach-lookup (global-name "{mark}"))')
    if masks:
        profile.append(f"(deny file-read* file-write* {rules('subpath', masks)})")
        # A rename of a parent folder would give a private file a path that no rule names.
        parents = sorted({parent for mask in masks for parent in mask.parents if parent.is_relative_to(tree)})
        profile.append(f"(deny file-write-unlink {rules('literal', parents)})")
    if absent:
        profile.append(f"(deny file-read* file-read-metadata {rules('subpath', absent)} (with errno ENOENT))")
    return [str(SEATBELT), *parameters, '-p', '\n'.join(profile)]


def invoke(argv, timeout=...):
    """Run argv. timeout: seconds, None for no limit, TIMEOUT when the caller gives none. SandboxTimeout at the limit, with
    the text of the process."""
    timeout = TIMEOUT if timeout is ... else timeout
    try:
        if argv[0] == str(SEATBELT):
            return invoke_group(argv, timeout)
        return subprocess.run(argv, cwd='/', env=CLEAN_ENV, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, errors='replace', timeout=timeout)
    except subprocess.TimeoutExpired as error:
        texts = [text.decode(errors='replace') if isinstance(text, bytes) else text or ''
                 for text in (error.stdout, error.stderr)]
        raise SandboxTimeout(f'the test process timed out at its time limit of {timeout} seconds', ''.join(texts)) from error
    except OSError as error:
        raise SandboxUnavailable(f'sandbox invocation failed: {error}') from error


def sandboxed_processes(scratch):
    """The processes that run under the profile of this run: each one is sandboxed, can look up the service name of the
    run of scratch and cannot look up a second name. A child keeps the profile when it starts its own session. The check
    reads no file, so it also holds after the loss of the scratch folder."""
    system, processes = ctypes.CDLL('/usr/lib/libSystem.B.dylib'), ctypes.CDLL('/usr/lib/libproc.dylib')
    check = system.sandbox_check
    check.argtypes, check.restype = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int], ctypes.c_int
    # Filter type 2 is a global service name. The flag stops the violation report.
    name_filter = 2 | ctypes.c_int.in_dll(system, 'SANDBOX_CHECK_NO_REPORT').value
    mark = run_mark(scratch)
    allowed, denied = (ctypes.c_char_p(name.encode()) for name in (mark, mark + '.outside'))
    pids = (ctypes.c_int * 100000)()
    count = processes.proc_listallpids(pids, ctypes.sizeof(pids))
    if count <= 0:
        raise OSError('cannot list the processes of the test sandbox')
    return {pid for pid in pids[:count] if pid > 0 and pid != os.getpid() and check(pid, None, 0) == 1
            and check(pid, b'mach-lookup', name_filter, allowed) == 0
            and check(pid, b'mach-lookup', name_filter, denied) == 1}


def stop_sandboxed(scratch):
    """Suspend each process of the run until no new one appears, so none can start another. Then kill them."""
    found = set()
    for _ in range(100):
        new = sandboxed_processes(scratch) - found
        if not new:
            break
        found |= new
        for pid in new:
            with suppress(ProcessLookupError):
                os.kill(pid, signal.SIGSTOP)
    else:
        raise OSError('processes of the test sandbox stay alive')
    for pid in found:
        with suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)


@contextmanager
def guarded():
    """macOS: start a process that ends the run when this launcher ends for any cause, also with SIGKILL. The function that
    the context gives takes each temporary folder of the run, the folder of the test process first. The guard holds one end
    of a pipe. When the pipe closes, the guard stops the processes of the run and removes these folders. Linux ends the
    processes with --die-with-parent, and the folders stay there."""
    if sys.platform != 'darwin':
        yield lambda folder: None
        return
    try:
        guard = subprocess.Popen([sys.executable, '-E', '-s', '-S', '-B', str(Path(__file__).resolve()), 'guard'], cwd='/',
                                 env=CLEAN_ENV, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 start_new_session=True)
    except OSError as error:
        raise SandboxUnavailable(f'the guard of the test run did not start: {error}') from error

    def keep(folder):
        try:
            guard.stdin.write(json.dumps(str(Path(folder).resolve())).encode() + b'\n')
            guard.stdin.flush()
        except OSError as error:
            raise SandboxUnavailable(f'the guard of the test run ended: {error}') from error

    try:
        yield keep
    finally:
        guard.kill()  # Before the end of the pipe: the guard acts after that end only.
        guard.wait()
        with suppress(OSError):
            guard.stdin.close()


def guard_run(lines):
    """Wait for the end of the launcher, then stop the processes of its run and remove the folders that it named."""
    folders = [json.loads(line) for line in lines if line.endswith('\n')]
    try:
        for pause in (0.3, 1, 0) if folders else ():
            # A process that starts at the end of the launcher gets its profile some milliseconds later.
            stop_sandboxed(Path(folders[0]))
            time.sleep(pause)
    finally:
        for folder in folders:
            shutil.rmtree(folder, ignore_errors=True)


def invoke_group(argv, timeout):
    """Run argv in its own session. At the end, stop the process group and each process that left it and keeps the
    profile: macOS has no --die-with-parent. The output goes to files, so a child process cannot hold the caller."""
    scratch = next((Path(a[len('TMPDIR='):]) for a in argv if a.startswith('TMPDIR=')), None)
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        process = subprocess.Popen(argv, cwd='/', env=CLEAN_ENV, stdin=subprocess.DEVNULL,
                                   stdout=out, stderr=err, start_new_session=True)
        limit = None
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired as error:
            limit = error
        finally:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass  # No process of the group remains.
            process.wait()
            if scratch is not None:  # The probe of available() runs no proposed code.
                stop_sandboxed(scratch)
        texts = []
        for stream in (out, err):
            stream.seek(0)
            texts.append(stream.read().decode(errors='replace'))
    if limit is not None:
        limit.stdout, limit.stderr = texts
        raise limit
    return subprocess.CompletedProcess(argv, process.returncode, *texts)


def available():
    # This probe runs only a fixed system executable. Never use the proposed test as the probe.
    if sys.platform == 'darwin':
        args = seatbelt_args()
    elif sys.platform.startswith('linux'):
        args = namespace_args()
    else:
        raise SandboxUnavailable(f'no supported test sandbox on {sys.platform}')
    result = invoke([*args, '--', '/usr/bin/true'])
    if result.returncode:
        raise SandboxUnavailable(f'{Path(args[0]).name} unavailable: {result.stderr.strip()[:500]}')
    return args


def environment_root():
    """Find the checkout or the project that pins this exact runtime directory."""
    if ROOT.parent.name != "runtime" or ROOT.parent.parent.name != ".engineering-skills":
        return ROOT
    state = ROOT.parent.parent
    project = state.parent
    binding = state / "binding.json"
    try:
        if binding.resolve(strict=True) != binding or not binding.is_file():
            raise ValueError("binding must be a direct file")
        data = json.loads(binding.read_text())
        if (data.get("code_binding_version") != 1
                or not isinstance(data.get("package_version"), str)
                or data.get("scope") != "project"
                or data.get("runtime_path") != ROOT.relative_to(project).as_posix()
                or json.loads((ROOT / "engineering-package.json").read_text()).get("version")
                != data.get("package_version")):
            raise ValueError("binding does not pin the loaded project runtime")
    except (OSError, ValueError, TypeError, AttributeError) as error:
        raise SandboxUnavailable(f"project runtime binding unavailable: {error}") from error
    return project


def project_uv_runtime(base, project=None):
    """Recognize only the running checkout's uv CPython installation, never an arbitrary home directory."""
    root = Path.home() / '.local/share/uv/python'
    if base.parent != root or not re.fullmatch(r'cpython-3\.\d+\.\d+-linux-[a-zA-Z0-9_]+-(gnu|musl)', base.name):
        return False
    try:
        environment = ((environment_root() if project is None else project) / '.venv').resolve(strict=True)
        exe = Path(sys._base_executable).resolve(strict=True)
        return (Path(sys.prefix).resolve(strict=True) == environment
                and (environment / 'bin/python').resolve(strict=True) == exe
                and exe.parent == base / 'bin' and exe.is_file()
                and all(part.is_dir() and part.resolve(strict=True) == part for part in (base / 'bin', base / 'lib')))
    except (OSError, RuntimeError):
        return False


def command(args, tree, ids, verbose, *, scratch=None, masks=(), token='outcomes', in_place=False):
    """Return the test command under the sandbox of args, the result of available(). On macOS, scratch is the temporary
    folder of the test process and masks are the private paths of tree. On Linux, run() adds the masks as mounts. token
    starts the outcome line (OUTCOME_RUNNER). in_place: tree is the project, and the test process cannot write it."""
    seatbelt = args[0] == str(SEATBELT)
    tree = Path(tree)
    project = environment_root()
    if tree != tree.resolve() or not tree.is_dir() or not in_place and (
            tree in (ROOT, project) or ROOT.is_relative_to(tree) or project.is_relative_to(tree)):
        raise SandboxUnavailable('expected a disposable test tree')
    for name in ids:
        validate_test_id(tree, name)
    base = Path(sys.base_prefix).resolve()
    # Linux mounts the runtime, so it limits the source. The macOS profile names the two runtime folders where they are.
    if not seatbelt and not any(base.is_relative_to(p) for p in (Path('/usr'), Path('/opt'))) and not project_uv_runtime(base, project):
        raise SandboxUnavailable('Python base runtime lies outside supported system directories and the project uv runtime')
    exe = Path(sys._base_executable).resolve()
    if not exe.is_relative_to(base):
        raise SandboxUnavailable('Python executable lies outside its base runtime')
    packages = Path(sysconfig.get_path('purelib')).resolve()
    # The environment folder of a checkout can be a link, for example in a second git worktree.
    if not packages.is_relative_to(base) and not packages.is_relative_to((project / '.venv').resolve()):
        raise SandboxUnavailable('project dependencies would require mounting an unrelated workspace')
    if seatbelt:
        if scratch is None:
            raise SandboxUnavailable('the macOS sandbox needs a temporary folder')
        interpreter, trial, site = str(exe), str(tree), str(packages)
    else:
        interpreter = str(Path('/runtime') / exe.relative_to(base))
        # Mount two runtime subtrees. A broad system prefix can include unrelated files.
        runtime = ['--ro-bind', str(base/'bin'), '/runtime/bin',
                   '--ro-bind', str(base/'lib'), '/runtime/lib']
        trial = '/trial'
        if packages.is_relative_to(base):
            site = str(Path('/runtime') / packages.relative_to(base))
        else:
            # Mount only the project's installed Python packages. Exclude the owning worktree.
            runtime += ['--ro-bind', str(packages), '/packages']
            site = '/packages'
    # Load the unittest runner and add only the project test locations and installed
    # packages. -I -S prevents user site, .pth startup, and environment customization.
    paths = f"{site!r}, {trial!r}, {trial + '/tests'!r}, {trial + '/installers/multiclient/tests'!r}"
    # macOS has no --chdir option: the bootstrap enters the tree.
    enter = f'import os; os.chdir({trial!r}); ' if seatbelt else ''
    bootstrap = (f"import sys; {enter}sys.path.extend([{paths}]); token = {token!r}\n"
                 f"{OUTCOME_RUNNER}{NAMED_TESTS}")
    python = [interpreter, '-I', '-S', '-B', '-c', bootstrap, *(['-v'] if verbose else []), *ids]
    if seatbelt:
        scratch = Path(scratch).resolve()
        # As on Linux, HOME lies below TMPDIR: kb/paths.py writes a path below HOME with "~".
        home = scratch / 'home'
        home.mkdir(exist_ok=True)
        profile = seatbelt_args([base/'bin', base/'lib', packages, *([tree] if in_place else [])],
                                [scratch] if in_place else [tree, scratch], masks, tree, run_mark(scratch),
                                [path for path in masks if path.name != '.git'] if in_place else ())
        path = '/Library/Developer/CommandLineTools/usr/bin:/usr/bin:/bin:/sbin'
        return [*profile, '--', '/usr/bin/env', '-i', f'PATH={path}', 'LANG=C.UTF-8',
                f'HOME={home}', f'TMPDIR={scratch}', f'PYTHONPATH={site}', *python]  # -I ignores it; a child reads it.
    # The isolated parent uses the bootstrap. Children need the same mounted site directory.
    return [*args, *runtime, '--setenv', 'PYTHONPATH', site, '--ro-bind' if in_place else '--bind', str(tree), '/trial',
            '--chdir', '/trial', '--remount-ro', '/', '--', *python]


# A tracked file with example values. It holds no setting of a user, and scripts/package.py needs it.
EXAMPLE_SETTINGS = Path('.env.example')


def has_private_name(path):
    """True for a private file or folder. path is relative to the root of the project."""
    if path == EXAMPLE_SETTINGS:
        return False
    name = path.name.lower()
    if any(suffix in name for suffix in ('.sqlite', '.db-wal', '.db-shm', '.db-journal')):
        return True
    return (any(part in ('_local', 'tmp', '.git', '.ssh', '.aws', '.config') for part in path.parts)
            or name in ('.netrc', '.git-credentials', '.npmrc', '.pypirc', 'credentials', 'credentials.json',
                        'secrets.json', 'token.json', 'id_rsa', 'id_ed25519')
            or path.suffix.lower() in ('.db', '.key', '.pem', '.p12', '.pfx') or path.name.startswith('.env'))


@contextmanager
def current_tree(root, keep=lambda folder: None):
    """Snapshot tracked working files and new loop/test code. Exclude all ignored private state. keep receives the folder
    before the copy (guarded)."""
    root = Path(root).resolve()
    tracked = subprocess.check_output(['git', '-C', str(root), 'ls-files', '-z'])
    extra = subprocess.check_output(['git', '-C', str(root), 'ls-files', '-z', '-o', '--exclude-standard',
                                     '--', 'tests', 'tools/improvement-loop', 'kb'])
    with tempfile.TemporaryDirectory(prefix='loop-selected-tests-') as temp:
        keep(temp)
        tree = Path(temp).resolve()
        for files, new in ((tracked, False), (extra, True)):
            for raw in filter(None, files.split(b'\0')):
                name = Path(os.fsdecode(raw))
                if has_private_name(name) or (new and name.suffix != '.py'):
                    continue
                src = local_path(root, name)
                if not src.exists():  # Uncommitted deletion.
                    continue
                if not stat.S_ISREG(src.lstat().st_mode):
                    raise SandboxUnavailable(f'unsupported file in test snapshot: {name}')
                dest = tree / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
        yield tree


def isolated_test(argv, timeout=...):
    # A host can permit namespaces but deny a particular mount. Check the full
    # mount layout and interpreter before loading any test code.
    split = argv.index('--')
    probe = invoke([*argv[:argv.index('-c', split)+1], 'pass'])
    if probe.returncode:
        raise SandboxUnavailable(f'test runtime unavailable: {probe.stderr.strip()[:500]}')
    result = invoke(argv, timeout)
    if result.returncode and result.stderr.startswith(Path(argv[0]).name + ':'):
        raise SandboxUnavailable(f'test runtime unavailable: {result.stderr.strip()[:500]}')
    return result


def private_paths(tree):
    """Return each private file or folder of a disposable tree. Refuse a linked file."""
    found = []
    for child in tree.rglob('*'):
        if child.is_symlink() or child.is_file() and child.stat().st_nlink != 1:
            raise SandboxUnavailable('linked file in disposable trial checkout')
        relative = child.relative_to(tree)
        if has_private_name(relative) and not any(has_private_name(parent) for parent in relative.parents):
            found.append(child)
    return found


def project_masks(root):
    """Return the paths of the project root that its tests cannot read in place: the folder .git, each path that Git ignores
    and each file with a private name. These paths stay readable: the installed packages, a compiled Python file, the databases of the
    knowledge bases (kb/**/*.sqlite3) and a settings file .env that Git tracks. A new clone lacks a database that Git ignores."""
    def listed(*options):
        found = subprocess.run(['git', '-C', str(root), 'ls-files', '-z', *options], capture_output=True)
        if found.returncode:
            raise SandboxUnavailable(f'Git cannot list the files of the project: {found.stderr.decode(errors="replace").strip()}')
        return {Path(os.fsdecode(name)) for name in found.stdout.split(b'\0') if name}

    root, packages = Path(root), Path(sysconfig.get_path('purelib')).resolve()
    tracked, ignored = listed(), listed('-o', '-i', '--exclude-standard', '--directory')
    named = {name for name in tracked | listed('-o', '--exclude-standard') if has_private_name(name) and name != Path('.env')}
    if Path('.env') not in tracked:
        named.add(Path('.env'))
    return sorted(root / name for name in {Path('.git'), *ignored, *named}
                  if name.name != '__pycache__' and not (name in tracked and name.parts[0] == 'kb' and name.suffix == '.sqlite3')
                  and os.path.lexists(root / name) and not packages.is_relative_to((root / name).resolve()))


def run(tree, ids, *, verbose=False, snapshot=False, timeout=..., in_place=False):
    """Run the tests ids. timeout: see invoke. in_place: tree is the project itself. Its tests read the project files without
    project_masks and write their temporary folder only. Result: the completed process with two more keys: outcomes (read_outcomes, the text then holds
    no outcome line) and isolation (the name of the sandbox program)."""
    args = available()
    token = outcome_token()

    def finish(argv):
        result = isolated_test(argv, timeout)
        result.stderr, result.outcomes = read_outcomes(result.stderr, token)
        result.isolation = Path(args[0]).name
        return result

    # Linux mounts an empty temporary folder. macOS gives the test process a new folder of the host.
    with guarded() as keep, tempfile.TemporaryDirectory(prefix='loop-test-scratch-') as scratch:
        keep(scratch)
        if snapshot:
            with current_tree(tree, keep) as copy:
                return finish(command(args, copy, ids, verbose, scratch=scratch, token=token))
        # improve.trial builds an independent Git repository using checkout-index.
        tree = Path(tree)
        if not in_place and (tree.name != 'tree' or tree != tree.resolve() or not (tree / '.git').is_dir()
                             or tree == ROOT or ROOT.is_relative_to(tree)):
            raise SandboxUnavailable('proposal test requires its disposable trial checkout')
        private = project_masks(tree) if in_place else private_paths(tree)
        argv = command(args, tree, ids, verbose, scratch=scratch, masks=private, token=token, in_place=in_place)
        if args[0] != str(SEATBELT):
            masks = []
            for child in private:
                dest = str(Path('/trial') / child.relative_to(tree))
                masks.extend(['--tmpfs', dest] if child.is_dir() else ['--ro-bind', '/dev/null', dest])
            index = argv.index('--chdir')
            argv = argv[:index] + masks + argv[index:]
        return finish(argv)


if __name__ == '__main__' and sys.argv[1:] == ['guard']:
    guard_run(sys.stdin)
