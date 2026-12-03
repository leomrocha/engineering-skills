"""Qualify an exact reviewed routing patch in a disposable package installation."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile


def digest(data):
    return hashlib.sha256(data).hexdigest()


def snapshot(root):
    return {p.relative_to(root).as_posix(): digest(p.read_bytes())
            for p in root.rglob('*') if p.is_file()}


def run_cases(root, receipt, stage, corrected):
    for role in ('mechanical-engineer', 'architect'):
        for mode in ('wait', 'discussion'):
            args = ['route', role]
            if mode == 'discussion':
                args.extend(['--mode', mode])
            result = invoke(root, args)
            if corrected:
                row = json.loads(result.stdout)
                passed = (result.returncode == 0 and row['role'] == role and row['mode'] == mode
                          and row.get('procedure', {}).get('id') ==
                          ('engineering-discussion' if mode == 'discussion' else None))
            else:
                passed = result.returncode == 2 and "invalid choice: 'route'" in result.stderr
            receipt['checks'].append(dict(stage=stage, role=role, mode=mode, passed=passed))
            if not passed:
                raise ValueError(f'{stage}: unexpected result for {args}')
    result = invoke(root, ['resolve', 'mechanical-engineer'])
    if result.returncode or json.loads(result.stdout)['id'] != 'mechanical-engineer':
        raise ValueError(f'{stage}: existing resolver regression')
    receipt['checks'].append(dict(stage=stage, regression='resolve mechanical-engineer', passed=True))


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
        paths = set(review['paths'])
        if not paths or not paths <= before.keys():
            raise ValueError('expected reviewed distribution paths')
        run_cases(root, receipt, 'original', False)
        for reverse in (False, True):
            args = ['git', 'apply', '--whitespace=error']
            if reverse:
                args.append('--reverse')
            subprocess.run(args + ['-'], cwd=root, input=data, check=True, capture_output=True)
            after = snapshot(root)
            changed = {p for p in before.keys() | after.keys() if before.get(p) != after.get(p)}
            if changed != (set() if reverse else paths):
                raise ValueError('unexpected changed paths or incomplete rollback')
            run_cases(root, receipt, 'rollback' if reverse else 'replay', not reverse)
            if snapshot(root) != after:
                raise ValueError('case changed installation files')
        receipt.update(state='VERIFIED_LOCAL', review=review)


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
