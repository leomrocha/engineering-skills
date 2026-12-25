"""Qualify an exact reviewed routing patch in a disposable package installation."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
from zipfile import ZipFile


def digest(data):
    return hashlib.sha256(data).hexdigest()


def snapshot(root):
    contents = {}
    for path in root.rglob('*'):
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            continue
        if not stat.S_ISREG(mode):
            raise ValueError('unexpected nonregular package entry')
        contents[path.relative_to(root).as_posix()] = (stat.S_IMODE(mode), digest(path.read_bytes()))
    return contents


def route_capability(root):
    help_text = invoke(root, ['--help'])
    choices = re.search(r'^  \{([\w,-]+)\}\s*$', help_text.stdout, re.MULTILINE)
    if help_text.returncode or not choices or 'resolve' not in choices[1].split(','):
        raise ValueError('cannot establish CLI subcommands from --help')
    return 'supported' if 'route' in choices[1].split(',') else 'absent'


def run_cases(root, receipt, stage, capability):
    for role in ('mechanical-engineer', 'architect'):
        for mode in ('wait', 'discussion'):
            args = ['route', role]
            if mode == 'discussion':
                args.extend(['--mode', mode])
            result = invoke(root, args)
            if capability == 'supported':
                try:
                    row = json.loads(result.stdout)
                except ValueError:
                    row = None
                passed = (result.returncode == 0 and isinstance(row, dict)
                          and row.get('role') == role and row.get('mode') == mode)
                if passed and mode == 'wait':
                    passed = 'procedure' not in row
                elif passed:
                    procedure = row.get('procedure')
                    passed = isinstance(procedure, dict) and procedure.get('id') == 'engineering-discussion'
            else:
                passed = (result.returncode == 2 and
                          re.search(r"argument action: invalid choice: 'route' \(choose from ", result.stderr) is not None)
            receipt['checks'].append(dict(stage=stage, role=role, mode=mode,
                                          route_capability=capability, passed=passed))
            if not passed:
                raise ValueError(f'{stage}: {capability} route failed for {role} in {mode}')
    result = invoke(root, ['resolve', 'mechanical-engineer'])
    try:
        resolver = json.loads(result.stdout)
    except ValueError:
        resolver = None
    passed = result.returncode == 0 and isinstance(resolver, dict) and resolver.get('id') == 'mechanical-engineer'
    receipt['checks'].append(dict(stage=stage, regression='resolve mechanical-engineer', passed=passed))
    if not passed:
        raise ValueError(f'{stage}: existing resolver regression')


def exact_header_patch(root, data, paths, reverse):
    """Allow a single reviewed header insertion with leading context and no trailing context."""
    lines = data.splitlines(keepends=True)
    if len(paths) != 1 or len(lines) < 5:
        return None
    path, = paths
    if lines[:2] != [f'--- a/{path}\n'.encode(), f'+++ b/{path}\n'.encode()]:
        return None
    hunk = re.fullmatch(rb'@@ -1,(\d+) \+1,(\d+) @@\n', lines[2])
    if not hunk:
        return None
    context = int(hunk[1])
    added = int(hunk[2]) - context
    body = lines[3:]
    if (context < 1 or added < 1 or len(body) != context + added
            or not all(line.startswith(b' ') for line in body[:context])
            or not all(line.startswith(b'+') for line in body[context:])):
        return None
    prefix = b''.join(line[1:] for line in body[:context])
    insertion = b''.join(line[1:] for line in body[context:])
    old, new = prefix, prefix + insertion
    if reverse:
        old, new = new, old
    source = (root / path).read_bytes()
    if not source.startswith(old):
        raise ValueError('reviewed header context differs at its declared position')
    return path, new + source[len(old):]


def apply_patch(root, data, paths, reverse):
    args = ['git', 'apply', '--whitespace=error']
    if reverse:
        args.append('--reverse')
    expected = exact_header_patch(root, data, paths, reverse)
    if expected:
        # This exact format ends at the insertion. Git normally requires trailing
        # context. Limit its relaxed parser to the prevalidated prefix and verify output.
        args.append('--unidiff-zero')
    subprocess.run(args + ['-'], cwd=root, input=data, check=True, capture_output=True)
    if expected and (root / expected[0]).read_bytes() != expected[1]:
        raise ValueError('result differs from reviewed header change')


def invoke(root, args):
    return subprocess.run([sys.executable, '-IB', str(root / 'scripts/package.py'), *args],
                          cwd=root, capture_output=True, text=True, timeout=15)


def qualify(package, patch, review, receipt):
    data = patch.read_bytes()
    if review['classification'] != 'COMMON':
        raise ValueError('only COMMON patches qualify')
    if not all(isinstance(review[k], str) and review[k].strip() for k in ('reviewer', 'applicability')):
        raise ValueError('reviewer and applicability required')
    if digest(data) != review['patch_sha256'] or digest(package.read_bytes()) != review['base_sha256']:
        raise ValueError('reviewed patch or baseline digest differs')
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        with ZipFile(package) as archive:
            manifest = json.loads(archive.read('engineering-package.json'))
            names = archive.namelist()
            if sorted(names) != sorted(set(manifest['files'])):
                raise ValueError('unexpected baseline package contents')
            for name in names:
                if Path(name).is_absolute() or '..' in Path(name).parts or '_local' in Path(name).parts:
                    raise ValueError('invalid distribution path')
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(name))
        before = snapshot(root)
        if not isinstance(review['paths'], list) or not all(isinstance(p, str) for p in review['paths']):
            raise ValueError('expected a list of reviewed paths')
        paths = set(review['paths'])
        if not paths or not paths <= before.keys():
            raise ValueError('expected reviewed distribution paths')
        baseline = route_capability(root)
        receipt['baseline_route'] = baseline
        run_cases(root, receipt, 'original', baseline)
        if snapshot(root) != before:
            raise ValueError('original checks changed installation files')
        for reverse in (False, True):
            apply_patch(root, data, paths, reverse)
            after = snapshot(root)
            changed = {p for p in before.keys() | after.keys() if before.get(p) != after.get(p)}
            if changed != (set() if reverse else paths):
                raise ValueError('unexpected changed paths or incomplete rollback')
            stage = 'rollback' if reverse else 'replay'
            receipt.setdefault('changed_paths', {})[stage] = sorted(changed)
            expected = baseline if reverse else 'supported'
            if route_capability(root) != expected:
                raise ValueError(f'{stage}: expected {expected} route')
            run_cases(root, receipt, stage, expected)
            if snapshot(root) != after:
                raise ValueError('case changed installation files')
        receipt.update(state='VERIFIED_LOCAL', review=review, rollback_exact=True,
                       effect='route added' if baseline == 'absent' else 'no regression, no improvement shown')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('package', 'patch', 'review'):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    receipt = {'state': 'BLOCKED', 'checks': []}
    try:
        qualify(args.package, args.patch, json.loads(args.review.read_text()), receipt)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        receipt['reason'] = str(error)
    print(json.dumps(receipt, indent=2))
    return int(receipt['state'] == 'BLOCKED')


if __name__ == '__main__':
    sys.exit(main())
