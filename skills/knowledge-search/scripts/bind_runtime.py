#!/usr/bin/env python3
"""Bind a project to an Engineering Skills runtime after a Skills CLI install.

The Skills CLI copies only the skill directory. The knowledge commands live in the
package runtime (kb/, scripts/, tests/) and run through .engineering-skills/run.py.
This script creates that runtime binding in the project:

1. Read engineering-package.json from a package root (a repository checkout or an
   extracted package archive). With --clone, obtain the package root with git.
2. Copy exactly the files listed in the manifest to
   .engineering-skills/runtime/VERSION-TREEHASH12 in the project.
3. Copy the runtime helper installers/multiclient/adapter/run.py to .engineering-skills/run.py.
4. Write .engineering-skills/binding.json with the package version, runtime path,
   installed SQLite database checksum (installed_kb_sha256) and install time in UTC
   (installed_at).

The runtime folder checksum TREEHASH leaves out the SQLite database file. A binding
written before this rule names the runtime folder with the checksum with the database
file. The script keeps that runtime folder name. When an existing binding records
another database checksum, the script writes the INFO line
"database changed since install" and continues.

The script never replaces an existing runtime, helper or binding with different bytes.
A rerun with the same package returns status UNCHANGED.
Dependencies: Python 3.9 or later; git only for --clone.
"""
import argparse
import datetime
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

DEFAULT_REPOSITORY = 'https://github.com/leomrocha/engineering-skills.git'
HELPER = 'installers/multiclient/adapter/run.py'
DATABASE = 'kb/engineering/engineering.sqlite3'


class BindError(ValueError):
    pass


def log_info(message):
    log = logging.getLogger('engineering-skills.bind')
    if not log.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(logging.Formatter('%(levelname)s %(message)s'))
        log.addHandler(handler); log.setLevel(logging.INFO); log.propagate = False
    log.info(message)


def sha_file(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def tree_hash(root, with_database=False):
    """Same tree digest as the multi-client project setup adapter.

    The digest leaves out DATABASE. with_database=True gives the digest that
    bindings written before this rule use in the runtime folder name.
    """
    h = hashlib.sha256()
    for p in sorted(root.rglob('*')):
        if p.is_symlink():
            raise BindError(f'symlink in package tree: {p}')
        if p.is_file() and (with_database or p.relative_to(root).as_posix() != DATABASE):
            rel = p.relative_to(root).as_posix().encode()
            data = p.read_bytes()
            h.update(len(rel).to_bytes(4, 'big')); h.update(rel)
            h.update(len(data).to_bytes(8, 'big')); h.update(data)
    return h.hexdigest()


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
    version = str(manifest.get('version'))
    if not re.fullmatch(r'\d+\.\d+\.\d+', version):
        raise BindError('package version must be major.minor.patch')
    files = manifest.get('files')
    if not isinstance(files, list) or len(set(files)) != len(files):
        raise BindError('manifest file list is missing or repeated')
    for required in (DATABASE, HELPER, 'engineering-package.json'):
        if required not in files:
            raise BindError(f'manifest does not list {required}')
    return version, [relative(name) for name in files]


def stage_runtime(source, files, stage):
    for rel in files:
        src = source / rel
        if src.is_symlink() or not src.is_file():
            raise BindError(f'manifest file missing or not a regular file: {rel}')
        dst = stage / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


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
            legacy_rel = runtime_rel.with_name(f'{version}-{tree_hash(stage, with_database=True)[:12]}')
            if existing.get('runtime_path') == legacy_rel.as_posix():
                runtime_rel = legacy_rel
        runtime = project / runtime_rel
        database_sha = sha_file(stage / DATABASE)
        helper_bytes = (stage / HELPER).read_bytes()
        helper_sha = hashlib.sha256(helper_bytes).hexdigest()
        helper_path = home / 'run.py'
        binding = dict(package_version=version, runtime_path=runtime_rel.as_posix(),
                       installed_kb_sha256=database_sha,
                       installed_at=datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
                       scope='project',
                       runtime_helper_sha256=helper_sha, clients=[], selected_skills=[])
        if existing is not None:
            if any(existing.get(k) != binding[k] for k in ('package_version', 'runtime_path')):
                raise BindError('existing binding names another runtime; no overwrite')
            # A binding written before the key installed_kb_sha256 existed holds the checksum in database_sha256.
            if existing.get('installed_kb_sha256', existing.get('database_sha256')) != database_sha:
                log_info('database changed since install')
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
                runtime_tree_sha256=digest, installed_kb_sha256=database_sha, created=created,
                helper='.engineering-skills/run.py')


def clone(url, ref, destination):
    command = ['git', 'clone', '--quiet', '--depth', '1']
    if ref:
        command += ['--branch', ref]
    try:
        subprocess.run(command + [url, str(destination)], check=True)
    except FileNotFoundError:
        raise BindError('git is required for --clone')
    except subprocess.CalledProcessError as e:
        raise BindError(f'git clone failed with code {e.returncode}')
    return destination


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--project', type=Path, default=Path.cwd(), help='project root (default: current directory)')
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--runtime', type=Path, help='local package root that holds engineering-package.json')
    group.add_argument('--clone', nargs='?', const=DEFAULT_REPOSITORY, metavar='URL',
                       help=f'clone the package root with git (default: {DEFAULT_REPOSITORY})')
    parser.add_argument('--ref', help='branch or tag for --clone')
    args = parser.parse_args(argv)
    if args.ref and not args.clone:
        parser.error('--ref requires --clone')
    if args.runtime:
        result = bind(args.project, args.runtime)
    else:
        with tempfile.TemporaryDirectory(prefix='engineering-skills-clone-') as tmp:
            result = bind(args.project, clone(args.clone, args.ref, Path(tmp) / 'package'))
            result['source'] = args.clone + (f'@{args.ref}' if args.ref else '')
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (BindError, OSError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        sys.exit(2)
