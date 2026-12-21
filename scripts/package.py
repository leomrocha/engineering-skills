"""Read engineering package metadata, resolve a component or build its distribution."""
import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = ROOT / 'contracts/config.json'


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


def check_drafting_fallback(manifest):
    heading = "Draft and review in English"
    skills = {item['id']: item for item in manifest['components'] if item['kind'] == 'skill'}

    def procedure(key):
        item = skills[key]
        return section(inside(ROOT, item['path']), dict(item, heading=heading)).strip()

    canonical = procedure('engineering-controlled-language')
    for key in ('engineering-writing', 'engineering-discussion'):
        if procedure(key) != canonical:
            raise ValueError(f"{key}: drafting fallback differs from engineering-controlled-language")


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


def resolve(m, key, config, *, include_procedure=True):
    item = next((e for e in m['components'] if e['id'] == key), None)
    if item is None:
        raise ValueError(f"unknown component {key}")
    path = inside(ROOT, item['path'])
    if not path.is_file():
        raise ValueError(f"{key}: missing {item['path']}")
    result = dict(item, package_version=m['version'])
    if item['kind'] != 'operation':
        result['content'] = section(path, item) if 'heading' in item else path.read_text()
        if item['kind'] == 'profile' and include_procedure:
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
    local = binding.get('verified_entry_sha256', {})
    if not isinstance(local, dict) or not all(
            isinstance(v, str) and len(v) == 64 and set(v) <= set('0123456789abcdef') for v in local.values()):
        raise ValueError(f"{key}: set providers.{provider}.verified_entry_sha256 to a map of SHA-256 digests")
    digest = hashlib.sha256((root / op['entry']).read_bytes()).hexdigest()
    # The local binding can pin the digest of an entry that its owner verified on this machine.
    if digest not in (op['verified_entry_sha256'], local.get(key)):
        raise ValueError(f"{key}: verify changed provider entry and update its contract fingerprint")
    return dict(result, provider_root=str(root), contract=op)


def route(m, role, mode):
    """Select instructions for a caller-owned session without consulting providers."""
    if not any(e['kind'] == 'profile' and e['id'] == role for e in m['components']):
        raise ValueError(f"unknown profile {role}")
    profile = resolve(m, role, None, include_procedure=False)
    result = {'role': role, 'mode': mode, 'profile': profile['content']}
    if role == 'software-engineer':
        if mode == 'wait':
            result['profile'] = profile['content'].splitlines()[0]
        else:
            result['specialist'] = resolve(m, 'software-engineering', None)
    if mode == 'discussion':
        entry = next((e for e in m['components'] if e['kind'] == 'skill'
                      and e['path'] == m['profile_procedure']), None)
        if entry is None:
            raise ValueError("discussion procedure missing")
        result['procedure'] = resolve(m, entry['id'], None)
    if mode == 'local-retrieval':
        result['procedure'] = resolve(m, 'knowledge-search', None)
    if mode != 'wait':
        skills = {item['id']: item for item in m['components'] if item['kind'] == 'skill'}
        writing = skills['engineering-writing']
        result['drafting'] = [
            {'id': key, 'path': skills[key]['path']}
            for key in (writing['id'], *writing['on_request'])
        ]
    return result


def intake(record_path):
    """Reopen project-local UTF-8 passages and return the original handoff with checks."""
    record = read(record_path)
    for field in ('question', 'owner', 'conditions', 'applicability'):
        if not isinstance(record[field], str) or not record[field].strip():
            raise ValueError(f"missing {field}")
    if not isinstance(record['evidence'], list) or not record['evidence']:
        raise ValueError("expected evidence rows")
    checks = []
    for row in record['evidence']:
        for field in ('title', 'revision', 'path', 'variant', 'units', 'use', 'claim'):
            if not isinstance(row[field], str) or not row[field].strip():
                raise ValueError(f"missing evidence {field}")
        source = inside(record_path.resolve().parent, row['path'])
        if not source.is_file():
            status = 'MISSING'
        else:
            data = source.read_bytes()
            line = row['line']
            if hashlib.sha256(data).hexdigest() != row['sha256']:
                status = 'REVISION_MISMATCH'
            elif type(line) != int or not 1 <= line <= len(data.decode().splitlines()):
                status = 'INVALID_LINE'
            elif data.decode().splitlines()[line - 1] != row['passage']:
                status = 'PASSAGE_MISMATCH'
            else:
                status = 'MATCH'
        checks.append(status)
    return {'record': record, 'checks': checks, 'decision': 'OPEN'}


def review_case(record):
    """Compare observed resource use with the owner's decision conditions."""
    for key in ('case', 'stage', 'owner', 'decision'):
        if not isinstance(record[key], str) or not record[key].strip():
            raise ValueError(f'missing {key}')
    inputs = record['inputs']
    if not isinstance(inputs, dict):
        raise ValueError('expected named inputs')
    assessments = []
    for resource in record['resources']:
        if type(resource['severe']) is not bool or not resource['needed_detail']:
            raise ValueError('expected severity and required detail')
        net_minutes = None
        if 'avoided_rework_minutes' in resource and 'cost_minutes' in resource:
            values = [resource[key] for key in ('avoided_rework_minutes', 'cost_minutes')]
            if any(type(v) not in (int, float) or not (0 <= v < float('inf')) for v in values):
                raise ValueError('expected finite nonnegative minutes')
            net_minutes = values[0] - values[1]
        conditions = resource['when']
        if not isinstance(conditions, dict) or not conditions:
            raise ValueError('expected explicit use conditions')
        known = [key for key in conditions if key in inputs and inputs[key] is not None]
        applies = 'applicable'
        if any(inputs[key] != conditions[key] for key in known):
            applies = 'inapplicable'
        elif len(known) != len(conditions):
            applies = 'unknown'
        use = resource['observed']
        if use not in ('unused', 'on_time', 'early', 'late'):
            raise ValueError('invalid observed timing')
        finding = 'consistent'
        if applies == 'unknown':
            finding = 'resolve conditions'
        elif applies == 'inapplicable' and use != 'unused':
            finding = 'unnecessary'
        elif applies == 'applicable':
            if use == 'unused':
                finding = 'missed'
            elif use != 'on_time':
                finding = use
            elif resource.get('observed_detail') != resource['needed_detail']:
                finding = 'wrong detail'
        assessments.append(dict(resource=resource['id'], applicability=applies,
                                finding=finding, net_minutes=net_minutes, investigate_now=resource['severe'] is True
                                and finding != 'consistent'))
    prior = {}
    for item in record['prior_decisions']:
        ident = item['id']
        if ident in prior:
            raise ValueError(f'duplicate decision {ident}')
        prior[ident] = item
    done = {}
    visiting = set()

    def compare(ident):
        if ident in visiting:
            raise ValueError(f'decision dependency cycle at {ident}')
        if ident in done:
            return done[ident]
        visiting.add(ident)
        item = prior[ident]
        pinned = item['input_versions']
        if not isinstance(pinned, dict):
            raise ValueError('expected decision dependency pins')
        dependencies = item.get('dependencies', {})
        if not isinstance(dependencies, dict) or not (pinned or dependencies):
            raise ValueError('expected decision dependency pins')
        changed = [key for key, value in pinned.items()
                   if value is None or key not in inputs or inputs[key] != value]
        upstream = []
        for dependency, revision in dependencies.items():
            previous = prior.get(dependency)
            if (not previous or revision is None or previous.get('revision') != revision
                    or compare(dependency)['disposition'] == 'reopen'):
                upstream.append(dependency)
        visiting.remove(ident)
        result = dict(id=ident, disposition='reopen' if changed or upstream else 'carry',
                      changed_inputs=changed)
        if dependencies:
            result['changed_decisions'] = upstream
        done[ident] = result
        return result

    # Check every declared edge for cycles, including stale revision edges.
    visiting.clear()
    ordered = set()

    def validate(ident):
        if ident in visiting:
            raise ValueError(f'decision dependency cycle at {ident}')
        if ident in ordered or ident not in prior:
            return
        visiting.add(ident)
        for dependency in prior[ident].get('dependencies', {}):
            validate(dependency)
        visiting.remove(ident)
        ordered.add(ident)

    for ident in prior:
        validate(ident)
    decisions = [compare(ident) for ident in prior]
    return dict(classification='PROJECT', record=record, resources=assessments,
                prior_decisions=decisions)


def build(m, destination):
    check_drafting_fallback(m)
    if 'command_skills' in m:
        sys.path.insert(0, str(ROOT))
        from installers.native.command_skills import verify

        verify(ROOT, m)
    if destination.exists():
        raise ValueError(f"archive already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    candidates=[read(ROOT/'installers'/client/'CANDIDATE.json') for client in ('codex-cli','multiclient')]
    identity=candidates[0]
    write_receipt=destination.name==identity['candidate_archive']
    if write_receipt:
        receipt=destination.with_name(destination.name+'.sha256')
        if any(c['candidate_archive']!=destination.name or c['candidate_archive_receipt']!=receipt.name for c in candidates):
            raise ValueError('candidate digest receipt mismatch')
        if receipt.exists():
            raise ValueError('candidate digest receipt already exists')
    reserved = {'.engineering-skills', '.git', '__pycache__', 'node_modules'}
    with NamedTemporaryFile(dir=destination.parent) as tmp:
        with ZipFile(tmp, 'w', ZIP_DEFLATED) as archive:
            for name in m['files']:
                source = inside(ROOT, name)
                if (Path(name).as_posix() != name or reserved.intersection(Path(name).parts)
                        or source.is_symlink() or not source.is_file()):
                    raise ValueError(f"expected a distributable source file: {name}")
                archive.write(source, name)
        tmp.flush()
        # Publish only the completed archive, without overwriting an existing release.
        os.link(tmp.name, destination)
        if write_receipt:
            try:
                tmp.seek(0)
                checksum=hashlib.file_digest(tmp,'sha256').hexdigest()
                with NamedTemporaryFile(mode='w', dir=destination.parent) as proof:
                    proof.write(f"{checksum}  {destination.name}\n")
                    proof.flush()
                    os.link(proof.name,receipt)
            except BaseException:
                destination.unlink()
                raise
    return {'archive': str(destination), 'version': m['version'], 'files':len(m['files'])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=DEFAULT_CONFIG)
    commands = parser.add_subparsers(dest='action', required=True)
    commands.add_parser('resolve').add_argument('id')
    routing = commands.add_parser('route', help='Select a role and optional procedure and drafting skills')
    routing.add_argument('role')
    routing.add_argument('--mode', choices=['wait', 'discussion', 'local-retrieval'], default='wait')
    commands.add_parser('intake').add_argument('record', type=Path)
    commands.add_parser('review-case').add_argument('record', type=Path)
    loc = commands.add_parser('location')
    loc.add_argument('group', choices=['projects','collections'])
    loc.add_argument('id')
    commands.add_parser('build').add_argument('archive', type=Path)
    args = parser.parse_args()
    try:
        m = manifest()
        if args.action == 'build':
            result = build(m, args.archive)
        elif args.action == 'review-case':
            result = review_case(read(args.record))
        elif args.action == 'intake':
            result = intake(args.record)
        elif args.action == 'route':
            sys.path.insert(0, str(ROOT))
            from harness.operations import route as project_route
            from harness.state import Store

            selection = project_route(args.role, args.mode, store=Store())
            result = selection['route']
            if 'specialist' in result:
                result['skill_digests'] = selection['skill_digests']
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
