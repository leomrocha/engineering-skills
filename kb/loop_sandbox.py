"""Run loop-selected unittest identifiers in a disposable Linux mount namespace."""
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import sysconfig
import tempfile

from loop_custody import local_path, validate_test_id


BWRAP = Path('/usr/bin/bwrap')
CLEAN_ENV = {'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8'}
ROOT = Path(__file__).resolve().parent.parent
TIMEOUT = 600


class SandboxUnavailable(RuntimeError):
    """No supported test sandbox can run with the requested custody."""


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


def invoke(argv):
    try:
        return subprocess.run(argv, cwd='/', env=CLEAN_ENV, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, errors='replace', timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise SandboxUnavailable(f'sandbox invocation failed: {error}') from error


def available():
    # This probe runs only a fixed system executable. Never use the proposed test as the probe.
    args = namespace_args()
    result = invoke([*args, '--', '/usr/bin/true'])
    if result.returncode:
        raise SandboxUnavailable(f'bwrap namespace unavailable: {result.stderr.strip()[:500]}')
    return args


def command(args, tree, ids, verbose):
    tree = Path(tree)
    if tree != tree.resolve() or not tree.is_dir() or tree == ROOT or ROOT.is_relative_to(tree):
        raise SandboxUnavailable('expected a disposable test tree')
    for name in ids:
        validate_test_id(tree, name)
    base = Path(sys.base_prefix).resolve()
    if not any(base.is_relative_to(p) for p in (Path('/usr'), Path('/opt'))):
        raise SandboxUnavailable('Python base runtime lies outside supported system directories')
    exe = Path(sys._base_executable).resolve()
    if not exe.is_relative_to(base):
        raise SandboxUnavailable('Python executable lies outside its base runtime')
    interpreter = str(Path('/runtime') / exe.relative_to(base))
    # Mount two runtime subtrees. A broad system prefix can include unrelated files.
    runtime = ['--ro-bind', str(base/'bin'), '/runtime/bin',
               '--ro-bind', str(base/'lib'), '/runtime/lib']
    packages = Path(sysconfig.get_path('purelib')).resolve()
    if packages.is_relative_to(base):
        site = str(Path('/runtime') / packages.relative_to(base))
    elif packages.is_relative_to(ROOT / '.venv'):
        # Mount only the project's installed Python packages. Exclude the owning worktree.
        runtime += ['--ro-bind', str(packages), '/packages']
        site = '/packages'
    else:
        raise SandboxUnavailable('project dependencies would require mounting an unrelated workspace')
    # Load the unittest runner and add only the project test locations and installed
    # packages. -I -S prevents user site, .pth startup, and environment customization.
    bootstrap = ("import sys, unittest; "
                 f"sys.path.extend([{site!r}, '/trial', '/trial/tests', '/trial/installers/multiclient/tests']); "
                 "unittest.main(module=None, argv=['unittest', *sys.argv[1:]])")
    return [*args, *runtime, '--bind', str(tree), '/trial', '--chdir', '/trial', '--remount-ro', '/', '--',
            interpreter, '-I', '-S', '-B', '-c', bootstrap, *(['-v'] if verbose else []), *ids]


def has_private_name(path):
    name = path.name.lower()
    if any(suffix in name for suffix in ('.sqlite', '.db-wal', '.db-shm', '.db-journal')):
        return True
    return (any(part in ('_local', 'tmp', '.git', '.ssh', '.aws', '.config') for part in path.parts)
            or name in ('.netrc', '.git-credentials', '.npmrc', '.pypirc', 'credentials', 'credentials.json',
                        'secrets.json', 'token.json', 'id_rsa', 'id_ed25519')
            or path.suffix.lower() in ('.db', '.key', '.pem', '.p12', '.pfx') or path.name.startswith('.env'))


@contextmanager
def current_tree(root):
    """Snapshot tracked working files and new loop/test code. Exclude all ignored private state."""
    root = Path(root).resolve()
    tracked = subprocess.check_output(['git', '-C', str(root), 'ls-files', '-z'])
    extra = subprocess.check_output(['git', '-C', str(root), 'ls-files', '-z', '-o', '--exclude-standard',
                                     '--', 'tests', 'tools/improvement-loop', 'kb'])
    with tempfile.TemporaryDirectory(prefix='loop-selected-tests-') as temp:
        tree = Path(temp)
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


def isolated_test(argv):
    # A host can permit namespaces but deny a particular mount. Check the full
    # mount layout and interpreter before loading any test code.
    split = argv.index('--')
    probe = invoke([*argv[:split+2], '-I', '-S', '-B', '-c', 'pass'])
    if probe.returncode:
        raise SandboxUnavailable(f'test runtime unavailable: {probe.stderr.strip()[:500]}')
    result = invoke(argv)
    if result.returncode and result.stderr.startswith('bwrap:'):
        raise SandboxUnavailable(f'test runtime unavailable: {result.stderr.strip()[:500]}')
    return result


def run(tree, ids, *, verbose=False, snapshot=False):
    args = available()
    if snapshot:
        with current_tree(tree) as copy:
            return isolated_test(command(args, copy, ids, verbose))
    # improve.trial builds an independent Git repository using checkout-index.
    tree = Path(tree)
    if (tree.name != 'tree' or tree != tree.resolve() or not (tree / '.git').is_dir()
            or tree == ROOT or ROOT.is_relative_to(tree)):
        raise SandboxUnavailable('proposal test requires its disposable trial checkout')
    argv = command(args, tree, ids, verbose)
    masks = []
    for child in tree.rglob('*'):
        if child.is_symlink() or child.is_file() and child.stat().st_nlink != 1:
            raise SandboxUnavailable('linked file in disposable trial checkout')
        relative = child.relative_to(tree)
        if has_private_name(relative) and not any(has_private_name(parent) for parent in relative.parents):
            dest = str(Path('/trial') / relative)
            masks.extend(['--tmpfs', dest] if child.is_dir() else ['--ro-bind', '/dev/null', dest])
    index = argv.index('--chdir')
    return isolated_test(argv[:index] + masks + argv[index:])
