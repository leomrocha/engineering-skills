#!/usr/bin/env python3
"""Bind project code from an explicitly selected package manifest."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

HELPER = 'installers/multiclient/adapter/run.py'
CODE_FOLDERS = {'contracts', 'harness', 'installers', 'profiles', 'scripts', 'skills', 'tools'}
CODE_SUFFIXES = {'.json', '.md', '.py', '.sql'}
CODE_INPUTS = {'kb/request-examples.jsonl'}
CATALOG = 'kb/mcp-catalog.json'
SQLITE_HEADER = b'SQLite format 3\0'
# A build of one commit adds the commit hash, for example 1.2.003-0a1b2c3d.
VERSION = re.compile(r'(\d+\.\d+\.\d+)(?:-[0-9a-f]{7,40})?')


class BindError(ValueError):
    pass


def version_key(version):
    """Order two versions by their three numbers. The commit of a build gives no order."""
    match = VERSION.fullmatch(version) if isinstance(version, str) else None
    if match is None:
        raise BindError(f'package version must be major.minor.patch with an optional commit: {version}')
    return tuple(map(int, match[1].split('.')))


def sha_file(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def digest_files(root, files):
    h = hashlib.sha256()
    for rel in sorted(files):
        path = root / rel
        if path.resolve() != path.absolute() or not path.is_file():
            raise BindError(f'manifest file missing or not a regular direct file: {rel}')
        name = rel.as_posix().encode()
        data = path.read_bytes()
        h.update(len(name).to_bytes(4, 'big')); h.update(name)
        h.update(len(data).to_bytes(8, 'big')); h.update(data)
    return h.hexdigest()


def tree_hash(root):
    if any(p.is_symlink() or not (p.is_file() or p.is_dir()) for p in root.rglob('*')):
        raise BindError('unsafe runtime tree')
    return digest_files(root, (p.relative_to(root) for p in root.rglob('*') if p.is_file()))


def code_digests(runtime, files):
    """Return the SHA-256 of each code file, by path. run.py compares them before each command."""
    return {rel.as_posix(): sha_file(runtime / rel) for rel in sorted(map(Path, files))
            if rel.parts[0] in CODE_FOLDERS or len(rel.parts) == 1 or rel.as_posix() in CODE_INPUTS
            or (rel.parts[0] == 'kb' and len(rel.parts) == 2 and rel.suffix in CODE_SUFFIXES)}


def installed_name(root, name):
    """The path that the server reads below root: name, or its subset mini-NAME when nothing exists at name."""
    mini = Path(name).with_name('mini-' + Path(name).name)
    return mini.as_posix() if not os.path.lexists(root / name) and (root / mini).is_file() else name


def is_database(path):
    try:
        with path.open('rb') as handle:
            return handle.read(16) == SQLITE_HEADER
    except OSError:
        return False


def data_root_state(project, runtime):
    """Report which knowledge bases of the package this project can read, with a sentence for the user."""
    owner_file = project / '.engineering-skills/data.json'
    name = '.engineering-skills/data.json'
    catalog = runtime / CATALOG
    files = json.loads(catalog.read_text()) if catalog.is_file() else {}
    result = dict(state='none', readable=[], unreadable=sorted(files))
    affected = f" This project cannot read these knowledge bases: {', '.join(sorted(files))}." if files else ''
    form = f' The key data_root of {name} holds the path of a data checkout.'
    if not owner_file.exists() and not owner_file.is_symlink():
        return dict(result, message=f'{name} is absent.' + affected + form)
    try:
        if owner_file.is_symlink() or not owner_file.is_file():
            raise ValueError('it is not a regular file')
        spec = json.loads(owner_file.read_text(encoding='utf-8'))
        if not isinstance(spec, dict):
            raise ValueError('it holds no JSON object')
        value = spec.get('data_root')
        if value is None:
            return dict(result, message=f'{name} has no key data_root.' + affected + form)
        if not isinstance(value, str) or not value.strip():
            raise ValueError('data_root is not a path')
        root = project / value
        if not root.is_dir():
            raise ValueError(f'the folder of data_root is absent: {root}')
        if not (root / '.git').exists():
            raise ValueError(f'the folder of data_root is no Git checkout: {root}')
    except (OSError, ValueError) as error:
        return dict(result, state='invalid', message=f'{name} names no usable data checkout: {error}.' + affected + form)
    files = {alias: installed_name(root, path) for alias, path in files.items()}
    absent = sorted(alias for alias, path in files.items() if not (root / path).is_file())
    other = sorted(alias for alias in set(files) - set(absent) if not is_database(root / files[alias]))
    readable = sorted(set(files) - set(absent) - set(other))
    message = f"The data checkout {root} holds these knowledge bases: {', '.join(readable) or 'none'}."
    subsets = [alias for alias in readable if Path(files[alias]).name.startswith('mini-')]
    if subsets:
        message += ' These files are subsets of the complete database: ' + ', '.join(f'{files[a]} ({a})' for a in subsets) + '.'
    for aliases, text in ((absent, 'are absent'), (other, 'hold no SQLite database that this command can read')):
        if aliases:
            message += f' These files {text}: ' + ', '.join(f'{files[alias]} ({alias})' for alias in aliases) + '.'
    return dict(state='designated', data_root=str(root), readable=readable, unreadable=sorted(absent + other),
                message=message)


# The package of the runtime states and installs the driver, so the binder needs no module of its own for it.
DRIVER_CALL = """import json, sys
sys.path.insert(0, sys.argv[1])
from harness.local_models import driver_state, install_driver
fault, options = None, dict(root=sys.argv[1], **({} if sys.argv[3] == '-' else dict(seconds=float(sys.argv[3]))))
if sys.argv[2] == 'install':
    try:
        install_driver(**options)
    except ValueError as error:
        fault = str(error)
print(json.dumps(dict(driver_state(**options), **(dict(fault=fault) if fault else {}))))
"""


def driver_report(source, install=False, seconds=None):
    """The PostgreSQL driver in the environment of the package at source, whose interpreter runs the project runtime.

    install also adds the extra postgresql there. fault gives the reason of a failed installation. The binding never needs the driver."""
    if not (source / 'harness/local_models.py').is_file():
        return dict(driver=None, reason=f'{source} holds no harness/local_models.py', **(dict(fault='the package cannot install the driver') if install else {}))
    done = subprocess.run([sys.executable, '-B', '-c', DRIVER_CALL, str(source), 'install' if install else 'state', '-' if seconds is None else str(seconds)],
                          cwd=source, capture_output=True, text=True)
    try:
        return json.loads(done.stdout.splitlines()[-1])
    except (ValueError, IndexError):
        reason = 'the test of the driver failed: ' + done.stderr.strip()[-500:]
        return dict(driver=None, reason=reason, **(dict(fault=reason) if install else {}))


def add_driver_options(parser):
    parser.add_argument('--postgresql', action='store_true',
                        help='also install the extra postgresql into the environment of the package, for a collection on a PostgreSQL server')
    parser.add_argument('--postgresql-seconds', type=float, metavar='SECONDS',
                        help='time limit for the test and for the installation of the driver; 0 sets no limit (default: 1200 for a test, 9000 for each command of an installation)')


def other_runtime(project, existing, binding, source):
    """Name both runtimes and the commands that move the project to the new one."""
    current = existing.get('code_binding_version') == binding['code_binding_version']
    command = 'stage' if current else 'stage-transition'
    data = '' if current else ' --data-root DATA_CHECKOUT'
    adapter = source / 'installers/multiclient/adapter/project_upgrade.py'
    return (f"existing binding names another runtime; no overwrite. Present runtime: {existing.get('runtime_path')} "
            f"(version {existing.get('package_version')}). Requested runtime: {binding['runtime_path']} "
            f"(version {binding['package_version']}). The upgrade to the same or a newer version has two commands: "
            f"{adapter} {command} --project {project} --stage-dir DIR --runtime {source}{data}, "
            f"then {adapter} apply --stage-dir DIR --approval PLAN_ID.")


def relative(name):
    p = Path(name)
    if p.is_absolute() or '..' in p.parts or not p.parts:
        raise BindError(f'unsafe manifest path: {name}')
    return p


def read_manifest(source):
    try:
        manifest = json.loads((source / 'engineering-package.json').read_text())
    except (OSError, ValueError) as e:
        raise BindError(f'package manifest unavailable in {source}: {e}')
    if not isinstance(manifest, dict):
        raise BindError('package manifest must be an object')
    version = str(manifest.get('version'))
    version_key(version)
    files = manifest.get('files')
    if (not isinstance(files, list) or any(not isinstance(f, str) for f in files)
            or len(set(files)) != len(files)):
        raise BindError('manifest file list is missing or repeated')
    for required in (HELPER, 'engineering-package.json'):
        if required not in files:
            raise BindError(f'manifest does not list {required}')
    code = []
    for name in files:
        rel = relative(name)
        if rel.suffix.lower() in {'.db', '.sqlite', '.sqlite3'} or rel.name.endswith(('-wal', '-shm', '-journal')):
            continue
        if any(part.startswith('.') for part in rel.parts):
            continue
        path = source / rel
        if path.resolve() != path.absolute() or not path.is_file():
            raise BindError(f'manifest file missing or not a regular direct file: {rel}')
        with path.open('rb') as handle:
            if handle.read(16) == SQLITE_HEADER:
                raise BindError(f'unexpected SQLite file in code manifest: {rel}')
        code.append(rel)
    return version, code


def stage_runtime(source, files, stage):
    for rel in files:
        src = source / rel
        if src.resolve() != src.absolute() or not src.is_file():
            raise BindError(f'manifest file missing or not a regular file: {rel}')
        dst = stage / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        with src.open('rb') as reader:
            header = reader.read(16)
            if header == SQLITE_HEADER:
                raise BindError(f'unexpected SQLite file in code manifest: {rel}')
            with dst.open('xb') as writer:
                writer.write(header)
                shutil.copyfileobj(reader, writer)
        shutil.copymode(src, dst)


def no_symlink_path(project, rel):
    cur = project
    for part in rel.parts:
        cur = cur / part
        if cur.is_symlink():
            raise BindError(f'symlink at managed path: {cur}')


def write_new(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    with os.fdopen(fd, 'wb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def registered(home):
    """The clients and the skills that the project setup recorded, for a binding that somebody writes again."""
    try:
        clients = json.loads((home / 'registry.json').read_text())['clients']
        return dict(clients=sorted(clients), selected_skills=sorted({name for row in clients.values() for name in row['selected_skills']}))
    except FileNotFoundError:
        return dict(clients=[], selected_skills=[])
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise BindError(f'no program can read the clients in {home / "registry.json"}: {type(error).__name__}: {error}')


def bind(project, source):
    project = project.resolve()
    if not project.is_dir():
        raise BindError(f'project directory missing: {project}')
    source = source.resolve()
    version, files = read_manifest(source)
    home = project / '.engineering-skills'
    for rel in (Path('.engineering-skills/runtime'), Path('.engineering-skills/run.py'),
                Path('.engineering-skills/binding.json')):
        no_symlink_path(project, rel)
    (home / 'runtime').mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.binding-', dir=home / 'runtime') as tmp:
        stage = Path(tmp) / 'runtime'
        stage_runtime(source, files, stage)
        digest = tree_hash(stage)
        runtime_rel = Path('.engineering-skills') / 'runtime' / f'{version}-{digest[:12]}'
        binding_path = home / 'binding.json'
        existing = None
        if binding_path.exists():
            try:
                existing = json.loads(binding_path.read_text())
            except ValueError as e:
                raise BindError(f'existing binding is invalid: {e}')
            if not isinstance(existing, dict):
                raise BindError('existing binding is invalid: expected a JSON object')
        runtime = project / runtime_rel
        helper_bytes = (stage / HELPER).read_bytes()
        helper_sha = hashlib.sha256(helper_bytes).hexdigest()
        helper_path = home / 'run.py'
        binding = dict(package_version=version, runtime_path=runtime_rel.as_posix(),
                       code_binding_version=1,
                       installed_at=datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
                       scope='project',
                       runtime_helper_sha256=helper_sha, code_sha256=code_digests(stage, files),
                       **registered(home))
        if existing is not None:
            if any(existing.get(k) != binding[k] for k in ('package_version', 'runtime_path', 'code_binding_version')):
                raise BindError(other_runtime(project, existing, binding, source))
        if helper_path.exists() and sha_file(helper_path) != helper_sha:
            raise BindError('existing runtime helper differs; no overwrite')
        if runtime.exists():
            if tree_hash(runtime) != digest:
                raise BindError(f'runtime path exists with different bytes: {runtime}')
            created_runtime = False
        else:
            os.rename(stage, runtime)
            created_runtime = True
    created = []
    if created_runtime:
        created.append(runtime_rel.as_posix())
    if not helper_path.exists():
        write_new(helper_path, helper_bytes)
        created.append('.engineering-skills/run.py')
    if not binding_path.exists():
        write_new(binding_path, (json.dumps(binding, indent=2) + '\n').encode())
        created.append('.engineering-skills/binding.json')
    return dict(status='BOUND' if created else 'UNCHANGED', project=str(project),
                package_version=version, runtime_path=runtime_rel.as_posix(),
                runtime_tree_sha256=digest, created=created,
                helper='.engineering-skills/run.py', data=data_root_state(project, runtime))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--project', type=Path, default=Path.cwd(), help='project root (default: current directory)')
    parser.add_argument('--runtime', type=Path, required=True,
                        help='local package root that holds engineering-package.json, '
                             'for example the path of a cloned repository')
    add_driver_options(parser)
    args = parser.parse_args(argv)
    result = bind(args.project, args.runtime)
    driver = result['postgresql'] = driver_report(args.runtime.resolve(), args.postgresql, args.postgresql_seconds)
    print(json.dumps(result, indent=2))
    print(result['data']['message'], file=sys.stderr)
    if driver.get('fault'):
        print(f"The project is bound, and the PostgreSQL driver is not installed: {driver['fault']}", file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (BindError, OSError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        sys.exit(2)
