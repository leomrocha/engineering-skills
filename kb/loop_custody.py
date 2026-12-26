"""Validate workflow-controlled patch files and test identifiers before invoking Git or unittest."""
import ast
import json
from pathlib import Path
import re
import subprocess

import paths


def local_path(root, path):
    """Require a canonical path inside root without a symbolic link in any component."""
    root = Path(root).resolve()
    path = Path(path)
    path = path if path.is_absolute() else root / path
    if not path.is_relative_to(root) or '..' in path.parts or path.resolve() != path:
        raise ValueError(f'path outside custody or through a symbolic link: {path}')
    return path


def sibling_patch(root, record, value):
    """The builder and proposal writers each own a .patch file next to their JSON record."""
    record = local_path(root, record)
    if not isinstance(value, str) or not value:
        raise ValueError('patch is not a path')
    path = Path(value)
    # Older records hold an absolute path. A portable record holds a path of paths.portable or a path relative to root.
    if not path.is_absolute():
        path = (record.parent / path if len(path.parts) == 1 else
                paths.local(value) if paths.local(value) == record.with_suffix('.patch') else Path(root) / path)
    path = local_path(root, path)
    if path != record.with_suffix('.patch') or not path.is_file():
        raise ValueError(f'expected sibling patch {record.with_suffix(".patch")}')
    return path


def patch_file_errors(root, patch, files):
    """Compare Git's destinations with the parsed patch and check the custody of each file."""
    errors = []
    policy = Path(__file__).resolve().parents[1] / 'tools/improvement-loop/custody.json'
    try:
        protected = set(json.loads(policy.read_text(encoding='utf-8'))['instruction_files'])
    except (OSError, ValueError, KeyError, TypeError):
        return ['repository instruction-file custody register unavailable']
    for name in files:
        p = Path(name)
        if (any(part.startswith('.') or part in protected for part in p.parts)
                or p.as_posix() == 'tools/improvement-loop/custody.json'
                or p.suffix.lower() in {'.sqlite3', '.sqlite', '.db'} or p.parts[:1] in {('tmp',), ('_local',)}
                or any(c in name for c in ':*?[\\') or any(ord(c) < 32 for c in name)):
            errors.append(f'protected or nonliteral patch destination: {name}')
        try:
            local_path(root, p)
        except ValueError as error:
            errors.append(str(error))
    if errors:
        return errors
    output = subprocess.run(['git', '-C', str(root), 'apply', '--numstat', '-z', '--', str(patch)],
                            capture_output=True)
    if output.returncode:
        return ['Git could not list the patch destinations']
    names = []
    for entry in output.stdout.rstrip(b'\0').split(b'\0'):
        parts = entry.split(b'\t', 2)
        if len(parts) != 3 or not all(v.isdigit() for v in parts[:2]):
            return ['the patch must describe text files with literal paths']
        names.append(parts[2].decode('utf-8', errors='surrogateescape'))
    if set(names) != set(files):
        return ['Git patch destinations differ from the declared files']
    for line in Path(patch).read_bytes().splitlines():
        if re.fullmatch(rb'(?:new file mode|old mode|new mode|deleted file mode) (?:120000|160000)', line):
            return ['the patch changes a symbolic link or Git submodule']
    return []


def test_search_roots(root):
    return [Path(root), Path(root) / 'tests', Path(root) / 'installers/multiclient/tests']


def validate_test_id(root, name):
    """Accept a repository test module, its test class, or a test method, as unittest input."""
    if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z_][\w-]*(?:\.[A-Za-z_][\w-]*)*', name, re.ASCII):
        raise ValueError(f'invalid unittest identifier: {name!r}')
    parts = name.split('.')
    for i, part in enumerate(parts):
        if not part.startswith('test_') or i + 3 < len(parts):
            continue
        members = parts[i+1:]
        if members and not re.fullmatch(r'[A-Z][A-Za-z0-9_]*', members[0]):
            continue
        if len(members) == 2 and not re.fullmatch(r'test_[A-Za-z0-9_]+', members[1]):
            continue
        for base in test_search_roots(root):
            path = local_path(root, base.joinpath(*parts[:i+1]).with_suffix('.py'))
            if not path.is_file():
                continue
            if 'tests' not in path.relative_to(root).parts[:-1]:
                raise ValueError(f'unittest module shadows the project tests: {name}')
            if members:
                # unittest can resolve and call arbitrary imported attributes. A named class must
                # belong to the selected test source, not to an object imported by that module.
                classes = {node.name for node in ast.parse(path.read_text(encoding='utf-8')).body
                           if isinstance(node, ast.ClassDef)}
                if members[0] not in classes:
                    raise ValueError(f'unittest class is not declared by the project test: {name}')
            return
    raise ValueError(f'unittest identifier does not name a project test: {name}')
