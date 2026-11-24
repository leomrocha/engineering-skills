"""Read engineering package metadata, resolve a component or build its distribution."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]


def unique(pairs):
    values = {}
    for key, value in pairs:
        if key in values:
            raise ValueError(f"duplicate key {key}")
        values[key] = value
    return values


def read(path):
    return json.loads(path.read_text(), object_pairs_hook=unique)


def inside(root, name):
    path = Path(name)
    if path.is_absolute() or '..' in path.parts or not (root / path).resolve().is_relative_to(root):
        raise ValueError(f"expected a relative path inside {root.name}: {name}")
    return root / path


def manifest():
    m = read(ROOT / 'engineering-package.json')
    if type(m['format_version']) is not int or m['format_version'] != 1:
        raise ValueError("unsupported manifest format_version")
    ids = set()
    for item in m['components']:
        key = item['id']
        if key in ids:
            raise ValueError(f"ambiguous component {key}")
        ids.add(key)
        if item['path'] not in m['files']:
            raise ValueError(f"{key}: locator missing from distribution")
    if len(set(m['files'])) != len(m['files']):
        raise ValueError("duplicate distribution file")
    for item in m['components']:
        for dependency in item.get('on_request', []):
            if dependency not in ids:
                raise ValueError(f"{item['id']}: unknown dependency {dependency}")
    return m


def section(path, item):
    lines = path.read_text().splitlines(keepends=True)
    wanted = '## ' + item['heading']
    hits = [i for i, line in enumerate(lines) if line.rstrip() == wanted]
    if len(hits) != 1:
        raise ValueError(f"{item['id']}: expected one heading {wanted} in {path.name}")
    start = hits[0]
    end = next((i for i in range(start + 1, len(lines))
                if lines[i].startswith(('# ', '## '))), len(lines))
    return ''.join(lines[start:end])


def mapping(config, group, key):
    hint = f"set {group}.{key} in {config}"
    if not config.is_file():
        raise ValueError(hint)
    value = read(config).get(group, {}).get(key)
    raw = value.get('path') if group == 'providers' and isinstance(value, dict) else value
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(hint)
    path = (config.parent / raw).resolve()
    if not path.is_dir():
        raise ValueError(f"{hint}: directory missing: {path}")
    return path, value


def resolve(m, key, config):
    item = next((e for e in m['components'] if e['id'] == key), None)
    if item is None:
        raise ValueError(f"unknown component {key}")
    path = inside(ROOT, item['path'])
    if not path.is_file():
        raise ValueError(f"{key}: missing {item['path']}")
    result = dict(item, package_version=m['version'])
    if item['kind'] != 'operation':
        result['content'] = section(path, item) if 'heading' in item else path.read_text()
        if item['kind'] == 'profile':
            procedure = m['profile_procedure']
            if procedure not in m['files']:
                raise ValueError(f"{key}: discussion procedure missing from distribution")
            instructions = inside(ROOT, procedure).read_text()
            result['content'] += '\n' + instructions
        return result
    op = read(path)
    provider = item['owner']
    if (op['id'], op['provider'], op['version']) != (key, provider, item['contract_version']):
        raise ValueError(f"{key}: bundled operation contract mismatch")
    root, binding = mapping(config, 'providers', provider)
    version = binding.get('contracts', {}).get(key)
    if type(version) is not int or version != op['version']:
        raise ValueError(f"{key}: set providers.{provider}.contracts.{key} to compatible version {op['version']}")
    for name in [op['entry'], op['guide'], *op['data']]:
        if not inside(root, name).is_file():
            raise ValueError(f"{key}: missing {provider}/{name}")
    digest = hashlib.sha256((root / op['entry']).read_bytes()).hexdigest()
    if digest != op['verified_entry_sha256']:
        raise ValueError(f"{key}: verify changed provider entry and update its contract fingerprint")
    return dict(result, provider_root=str(root), contract=op)


def build(m, destination):
    if destination.exists():
        raise ValueError(f"archive already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=destination.parent) as tmp:
        with ZipFile(tmp, 'w', ZIP_DEFLATED) as archive:
            for name in m['files']:
                archive.write(inside(ROOT, name), name)
        tmp.flush()
        # Publish only the completed archive, without overwriting an existing release.
        os.link(tmp.name, destination)
    return {'archive': str(destination), 'version': m['version'], 'files':len(m['files'])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=ROOT / '_local/config.json')
    commands = parser.add_subparsers(dest='action', required=True)
    commands.add_parser('resolve').add_argument('id')
    loc = commands.add_parser('location')
    loc.add_argument('group', choices=['projects','collections'])
    loc.add_argument('id')
    commands.add_parser('build').add_argument('archive', type=Path)
    args = parser.parse_args()
    try:
        m = manifest()
        if args.action == 'build':
            result = build(m, args.archive)
        elif args.action == 'location':
            path, _ = mapping(args.config, args.group, args.id)
            result = {'id':args.id, 'path':str(path)}
        else:
            result = resolve(m, args.id, args.config)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
        parser.exit(2, f"{getattr(args, 'id', 'package')}: {exc}\n")


if __name__ == '__main__':
    main()
