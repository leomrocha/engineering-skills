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
import sys
import tempfile

HELPER = 'installers/multiclient/adapter/run.py'


class BindError(ValueError):
    pass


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
    if not re.fullmatch(r'\d+\.\d+\.\d+', version):
        raise BindError('package version must be major.minor.patch')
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
            if handle.read(16) == b'SQLite format 3\0':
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
            if header == b'SQLite format 3\0':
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
        runtime = project / runtime_rel
        helper_bytes = (stage / HELPER).read_bytes()
        helper_sha = hashlib.sha256(helper_bytes).hexdigest()
        helper_path = home / 'run.py'
        binding = dict(package_version=version, runtime_path=runtime_rel.as_posix(),
                       code_binding_version=1,
                       installed_at=datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
                       scope='project',
                       runtime_helper_sha256=helper_sha, clients=[], selected_skills=[])
        if existing is not None:
            if any(existing.get(k) != binding[k] for k in ('package_version', 'runtime_path', 'code_binding_version')):
                raise BindError('existing binding names another runtime; no overwrite')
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
                helper='.engineering-skills/run.py')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--project', type=Path, default=Path.cwd(), help='project root (default: current directory)')
    parser.add_argument('--runtime', type=Path, required=True,
                        help='local package root that holds engineering-package.json, '
                             'for example the path of a cloned repository')
    args = parser.parse_args(argv)
    result = bind(args.project, args.runtime)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (BindError, OSError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        sys.exit(2)
