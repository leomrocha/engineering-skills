"""Read engineering package metadata, resolve a component or build its distribution."""
import argparse
import hashlib
import json
import os
import posixpath
import re
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import unquote
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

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
    root = root.resolve()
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
    required = (
        'requested deliverable', 'source locators', 'owner decisions',
        'quantities, units, dependencies', 'requested structure', 'persona-only request waits',
        'The outer ', 'performs one bounded review of the rendered answer',
        'Match every requested deliverable to the passage that supplies it',
    )
    for key in ('engineering-writing', 'engineering-discussion'):
        fallback = procedure(key)
        if fallback == canonical or not all(item in fallback for item in required):
            raise ValueError(f"{key}: missing standalone owner review or deliverable passage check")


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


def runtime_state():
    """Say what the project helper found on the bytes of this runtime. Nothing without a finding."""
    state = os.environ.get('ENGINEERING_SKILLS_RUNTIME_STATE')
    if os.environ.get('ENGINEERING_SKILLS_RUNTIME') != str(ROOT) or state not in ('MODIFIED', 'NOT_RECORDED'):
        return {}
    if state == 'NOT_RECORDED':
        return {'runtime_state': state, 'runtime_message':
                'The project binding holds no digests of its code files. A changed runtime file stays unknown.'}
    changed = json.loads(os.environ.get('ENGINEERING_SKILLS_RUNTIME_CHANGED', '[]'))
    return {'runtime_state': state, 'runtime_changed_files': changed, 'runtime_message':
            f'{len(changed)} files of this runtime differ from the installed package. This reply uses the present files.'}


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


ROUTE_SECTIONS = 'contracts/route-sections.json'
ROUTE_MODES = ('wait', 'discussion', 'local-retrieval')
SOFTWARE_ARCHITECTURE_SECTIONS = ('contract-of-this-skill', 'method-selection-for-each-specialty')
SOFTWARE_CHANGE_SUBJECT = re.compile(
    r'\b(?:code|source|implement\w*|commit|patch|diff|maintenan\w*|chang\w*|refactor\w*)\b', re.I
)
FORMAL_DELIVERABLE_SUBJECT = re.compile(
    r'\b(?:plan|proposal|report|release|publish|draft|write|deliver\w*)\b', re.I
)
SHA256 = re.compile(r'[0-9a-f]{64}')


class RouteSectionError(ValueError):
    """The compact path cannot verify its section map or a selected source."""


class RouteSourceError(RouteSectionError):
    """A selected source differs from the verified section map."""


def route_path(root, name, declared):
    path = inside(root, name)
    if name not in declared or path.resolve(strict=True) != path or not path.is_file():
        raise RouteSectionError(f'unavailable direct route source: {name}')
    return path


def indexed_components(m):
    entries = {}
    for entry in m['components']:
        if entry['kind'] not in {'skill', 'profile'}:
            continue
        key = entry['id']
        if key in entries:
            raise RouteSectionError(f'ambiguous route component: {key}')
        entries[key] = entry
    return entries


def route_section_rows(entry, raw):
    text = raw.decode('utf-8')
    headings, boundaries = [], []
    offset, fence = 0, None
    for line in text.splitlines(keepends=True):
        marker = re.match(r'^ {0,3}(`{3,}|~{3,})([^\r\n]*)', line)
        if fence is not None:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                fence = None
        elif marker and (marker[1][0] == '~' or '`' not in marker[2]):
            fence = marker[1]
        elif re.match(r'^#{1,2} ', line):
            boundaries.append(offset)
            heading = re.match(r'^## ([^\r\n]+)', line)
            if heading:
                headings.append((offset, heading[1]))
        offset += len(line)

    def section_row(start, end):
        start_byte = len(text[:start].encode('utf-8'))
        end_byte = len(text[:end].encode('utf-8'))
        return dict(start_byte=start_byte, end_byte=end_byte,
                    sha256=hashlib.sha256(raw[start_byte:end_byte]).hexdigest())

    if not raw:
        raise RouteSectionError(f"{entry['id']}: empty route source")
    if 'heading' in entry:
        matches = [start for start, label in headings if label.rstrip() == entry['heading']]
        if len(matches) != 1:
            raise RouteSectionError(f"{entry['id']}: expected a unique profile heading")
        start = matches[0]
        end = next((end for end in boundaries if end > start), len(text))
        rows = {'full': section_row(start, end)}
        first = text.find('\n', start, end)
        rows['first-line'] = section_row(start, end if first < 0 else first)
        return rows
    rows = {'full': section_row(0, len(text))}
    for start, label in headings:
        key = re.sub(r'[^\w]+', '-', label.casefold()).strip('-')
        if not key or key in rows:
            raise RouteSectionError(f"{entry['id']}: ambiguous section {label}")
        end = next((end for end in boundaries if end > start), len(text))
        rows[key] = section_row(start, end)
    return rows


def verify_route_includes(m, *, discussion=True, software=False):
    """Keep authored mandatory compact includes independent of editable route metadata."""
    items = indexed_components(m)

    def skill(key):
        item = items.get(key)
        path = f'skills/{key}/SKILL.md'
        if (item is None or item['kind'] != 'skill' or item.get('owner') != 'engineering-skills'
                or item.get('path') != path or path not in m['files']):
            raise RouteSourceError(f'mandatory compact include unavailable: {key}')
        return item

    writing = skill('engineering-writing')
    skill('engineering-controlled-language')
    if writing.get('on_request') != ['engineering-controlled-language']:
        raise RouteSourceError('engineering-writing must include engineering-controlled-language')
    if software:
        skill('software-engineering')
        skill('knowledge-search')
    if discussion or software:
        procedure = skill('engineering-discussion')
        if m.get('profile_procedure') != procedure['path']:
            raise RouteSourceError('discussion procedure must be engineering-discussion')


def generate_route_sections(m, root=ROOT):
    """Generate the canonical map from source bytes during a reviewed build."""
    verify_route_includes(m, software=True)
    files = set(m['files'])
    index = {}
    raw_files = {}
    for key, entry in indexed_components(m).items():
        name = entry['path']
        if name not in raw_files:
            raw_files[name] = route_path(root, name, files).read_bytes()
        raw = raw_files[name]
        index[key] = dict(path=name, bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest(),
                          sections=route_section_rows(entry, raw))
    if not set(SOFTWARE_ARCHITECTURE_SECTIONS) <= index['software-engineering']['sections'].keys():
        raise RouteSourceError('software architecture route sections are unavailable')
    return dict(version=1, package_version=m['version'], components=index)


def route_index_bytes(index):
    return (json.dumps(index, ensure_ascii=False, sort_keys=True, separators=(',', ':')) + '\n').encode()


def write_route_sections(root=ROOT):
    """Write the sections of the present skills and profiles, and their digest in the package manifest."""
    path = root / 'engineering-package.json'
    source = path.read_text(encoding='utf-8')
    package = json.loads(source)
    data = route_index_bytes(generate_route_sections(package, root))
    earlier, digest = package['route_sections']['sha256'], hashlib.sha256(data).hexdigest()
    changed = (root / ROUTE_SECTIONS).read_bytes() != data or earlier != digest
    if changed:
        if source.count(earlier) != 1:
            raise ValueError('the digest of the route sections must stand one time in engineering-package.json')
        (root / ROUTE_SECTIONS).write_bytes(data)
        path.write_text(source.replace(earlier, digest), encoding='utf-8')
    return dict(status='CHANGED' if changed else 'UNCHANGED', file=ROUTE_SECTIONS, sha256=digest)


def read_route_sections(m, root=ROOT):
    """Validate metadata and its distribution pin before opening a selected source."""
    try:
        pin = m['route_sections']
        if pin.keys() != {'path', 'sha256'} or pin['path'] != ROUTE_SECTIONS:
            raise RouteSectionError('invalid route section map locator')
        raw = route_path(root, ROUTE_SECTIONS, m['files']).read_bytes()
        if hashlib.sha256(raw).hexdigest() != pin['sha256']:
            raise RouteSectionError('route section map differs from its manifest pin')
        index = json.loads(raw, object_pairs_hook=unique)
        if (index.keys() != {'version', 'package_version', 'components'}
                or type(index['version']) is not int or index['version'] != 1
                or index['package_version'] != m['version']):
            raise RouteSectionError('route section map version differs from its package')
        components = indexed_components(m)
        if index['components'].keys() != components.keys():
            raise RouteSectionError('route section map component coverage differs from its package')
        for key, row in index['components'].items():
            if (row.keys() != {'path', 'bytes', 'sha256', 'sections'}
                    or row['path'] != components[key]['path'] or row['path'] not in m['files']
                    or type(row['bytes']) is not int or row['bytes'] <= 0
                    or not SHA256.fullmatch(row['sha256']) or 'full' not in row['sections']):
                raise RouteSectionError(f'{key}: invalid route section source')
            for name, section in row['sections'].items():
                if (not name or section.keys() != {'start_byte', 'end_byte', 'sha256'}
                        or type(section['start_byte']) is not int or type(section['end_byte']) is not int
                        or not 0 <= section['start_byte'] < section['end_byte'] <= row['bytes']
                        or not SHA256.fullmatch(section['sha256'])):
                    raise RouteSectionError(f'{key}/{name}: invalid route section bounds or digest')
        return index
    except (OSError, KeyError, TypeError, AttributeError, ValueError) as error:
        raise RouteSectionError(f'compact route unavailable: {error}') from error


def verify_route_sections(m, root=ROOT):
    """Require exact regenerated coverage for an indexed package at build or installation."""
    if 'route_sections' not in m and ROUTE_SECTIONS not in m['files']:
        return None  # Packages published before compact routing.
    verify_route_includes(m)
    stored = read_route_sections(m, root)
    generated = generate_route_sections(m, root)
    encoded = route_index_bytes(generated)
    if stored != generated or hashlib.sha256(encoded).hexdigest() != m['route_sections']['sha256']:
        raise RouteSectionError('route section map differs from current source sections')
    return encoded


def scan_route_source(m, root, row, *, bounds=None):
    """Verify all source bytes and retain only the requested byte range."""
    try:
        path = route_path(root, row['path'], m['files'])
        digest = hashlib.sha256()
        body = bytearray()
        buffer = memoryview(bytearray(64 * 1024))
        offset = 0
        with path.open('rb', buffering=0) as stream:
            while count := stream.readinto(buffer[:row['bytes'] - offset + 1]):
                next_offset = offset + count
                if next_offset > row['bytes']:
                    raise RouteSourceError(f"route source changed: {row['path']}")
                digest.update(buffer[:count])
                if bounds is not None:
                    start = max(bounds[0], offset)
                    end = min(bounds[1], next_offset)
                    if start < end:
                        body.extend(buffer[start - offset:end - offset])
                offset = next_offset
        if offset != row['bytes'] or digest.hexdigest() != row['sha256']:
            raise RouteSourceError(f"route source changed: {row['path']}")
        return bytes(body)
    except RouteSourceError:
        raise
    except (OSError, ValueError) as error:
        raise RouteSourceError(f"route source unavailable: {row['path']}") from error


def verified_route_bytes(m, root, row):
    return scan_route_source(m, root, row, bounds=(0, row['bytes']))


def section_reference(index, skill, section):
    try:
        entry = index['components'][skill]
        bounds = entry['sections'][section]
    except KeyError as error:
        raise RouteSectionError(f'unavailable route section: {skill}/{section}') from error
    return dict(skill_id=skill, section=section, revision=index['package_version'],
                path=entry['path'], **bounds)


def resolve_section(m, skill, section, expected_sha, root=ROOT):
    index = read_route_sections(m, root)
    reference = section_reference(index, skill, section)
    if not SHA256.fullmatch(expected_sha) or reference['sha256'] != expected_sha:
        raise RouteSectionError(f'route section digest differs: {skill}/{section}')
    body = scan_route_source(m, root, index['components'][skill],
                             bounds=(reference['start_byte'], reference['end_byte']))
    if hashlib.sha256(body).hexdigest() != expected_sha:
        raise RouteSectionError(f'route section changed while reading: {skill}/{section}')
    return dict(**reference, content=body.decode('utf-8'))


def route_skill_ids(m, role, mode, extra=()):
    if mode not in ROUTE_MODES:
        raise ValueError(f'unknown route mode {mode}')
    if role is not None and not any(r['id'] == role and r['kind'] == 'profile' for r in m['components']):
        raise ValueError(f'unknown profile {role}')
    if mode == 'wait':
        return ('engineering-router',)
    software = role == 'software-engineer' or 'software-engineering' in extra
    verify_route_includes(m, discussion=mode == 'discussion', software=software)
    ids = ['engineering-router']
    if mode == 'discussion' or software:
        ids.append('engineering-discussion')
    if software:
        ids.append('software-engineering')
    if mode == 'local-retrieval' or software:
        ids.append('knowledge-search')
    ids.extend(extra)
    ids.extend(('engineering-writing', 'engineering-controlled-language'))
    return tuple(dict.fromkeys(ids))


def compact_references(m, role, mode, skills, root=ROOT, *, operation=None, subject=None):
    index = read_route_sections(m, root)
    bounded_answer = not FORMAL_DELIVERABLE_SUBJECT.search(subject or '')
    architecture = operation == 'review architecture' and not SOFTWARE_CHANGE_SUBJECT.search(subject or '')
    direct_archive_answer = (operation == 'search project archive' and mode == 'local-retrieval'
                             and bounded_answer)
    bounded_discussion = mode == 'discussion' and operation in {
        'discuss engineering input', 'review engineering input', 'review architecture',
    } and bounded_answer and not SOFTWARE_CHANGE_SUBJECT.search(subject or '')
    wanted = []
    if role:
        wanted.append((role, 'first-line' if mode == 'wait' else 'full'))
    if mode != 'wait':
        for skill in skills:
            if skill == 'software-engineering' and architecture:
                sections = SOFTWARE_ARCHITECTURE_SECTIONS
            elif skill == 'knowledge-search' and mode == 'local-retrieval':
                sections = ('follow-a-compact-retrieval-route',)
            elif skill == 'engineering-discussion' and bounded_discussion:
                sections = ('general-engineering-practice',)
            elif skill == 'engineering-writing' and operation == 'review engineering plan':
                sections = ('check-before-delivery',)
            elif skill == 'engineering-controlled-language' and bounded_answer and (direct_archive_answer or architecture or bounded_discussion):
                sections = ('draft-and-review-in-english',)
            elif skill == 'engineering-writing' and bounded_answer and (direct_archive_answer or architecture or bounded_discussion):
                sections = ('check-before-delivery',)
            else:
                sections = ('full',)
            wanted.extend((skill, section) for section in sections)
    else:
        # Keep wait role-only, and still verify the required router source.
        router = index['components']['engineering-router']
        scan_route_source(m, root, router)
    seen_files = set()
    references = []
    for skill, section in wanted:
        reference = section_reference(index, skill, section)
        if reference['path'] not in seen_files:
            scan_route_source(m, root, index['components'][skill])
            seen_files.add(reference['path'])
        references.append(reference)
    return references


def broken_links(names, read_text):
    """List each relative link of the Markdown files in names whose target is not in names."""
    present = set(names) | {parent.as_posix() for name in names for parent in Path(name).parents}
    rows = []
    for name in sorted(names):
        if not name.endswith('.md'):
            continue
        text = re.sub(r'```.*?```|`[^`\n]*`', '', read_text(name), flags=re.S)
        # Three forms: [text](target), a line [name]: target, and an HTML attribute. <> can enclose a target with spaces.
        for link in (re.findall(r'\]\((?=[^\s<])([^)\s]+)', text) + re.findall(r'\]\(<([^>\n]+)>', text)
                     + re.findall(r'^ {0,3}\[(?!\^)[^\]\n]+\]:[ \t]*(?=[^\s<])(\S+)', text, flags=re.M)
                     + re.findall(r'^ {0,3}\[(?!\^)[^\]\n]+\]:[ \t]*<([^>\n]+)>', text, flags=re.M)
                     + [value for _, value in re.findall(r'''(?:src|href)=(["'])(.+?)\1''', text)]):
            target = unquote(link.split('#')[0])
            if (target and not re.match(r'[\w+.-]+:', target)
                    and posixpath.normpath(posixpath.join(posixpath.dirname(name), target)) not in present):
                rows.append({'file': name, 'link': link})
    return {'count': len(rows), 'items': rows}


FIXED_DATE = (1980, 1, 1, 0, 0, 0)


def free_places(destination):
    """Return the path of the digest receipt. An existing archive or receipt stays, and the build stops."""
    receipt = destination.with_name(destination.name + '.sha256')
    if destination.exists():
        raise ValueError(f"archive already exists: {destination}")
    if receipt.exists():
        raise ValueError(f'digest receipt already exists: {receipt}')
    return receipt


def write_archive(destination, entries):
    """Write (name, file or bytes) entries and a digest receipt, without overwriting. Bytes get a fixed date and mode."""
    receipt = free_places(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=destination.parent) as tmp:
        with ZipFile(tmp, 'w', ZIP_DEFLATED) as archive:
            for name, content in entries:
                if isinstance(content, Path):
                    archive.write(content, name)
                else:
                    entry = ZipInfo(name, FIXED_DATE)
                    entry.create_system, entry.external_attr = 3, 0o100644 << 16
                    archive.writestr(entry, content, ZIP_DEFLATED)
        tmp.flush()
        # Publish only the completed archive, without overwriting an existing release.
        os.link(tmp.name, destination)
        try:
            tmp.seek(0)
            checksum = hashlib.file_digest(tmp, 'sha256').hexdigest()
            with NamedTemporaryFile(mode='w', dir=destination.parent) as proof:
                proof.write(f"{checksum}  {destination.name}\n")
                proof.flush()
                os.link(proof.name, receipt)
        except BaseException:
            destination.unlink()
            raise
    return {'receipt': str(receipt), 'sha256': checksum}


def build(m, destination):
    generated_index = verify_route_sections(m)
    check_drafting_fallback(m)
    if 'command_skills' in m:
        sys.path.insert(0, str(ROOT))
        from installers.native.command_skills import verify

        verify(ROOT, m)
    if 'contracts/vocabulary.json' in m['files']:
        sys.path.insert(0, str(ROOT))
        from harness import vocabulary

        vocabulary.verify()
    if m.get('libraries'):
        sys.path.insert(0, str(ROOT))
        from harness.library import verify_package

        verify_package(ROOT, set(m['files']))
    receipt = free_places(destination)
    candidates=[read(ROOT/'installers'/client/'CANDIDATE.json') for client in ('codex-cli','multiclient')]
    if destination.name == candidates[0]['candidate_archive'] and any(
            c['candidate_archive'] != destination.name or c['candidate_archive_receipt'] != receipt.name
            for c in candidates):
        raise ValueError('candidate digest receipt mismatch')
    reserved = {'.engineering-skills', '.git', '__pycache__', 'node_modules'}
    local = [name for name in m['files'] if Path(name).name in ('.env', '.env.local')]
    if local:
        raise ValueError(f"the package holds no local settings file: {', '.join(local)}. It holds .env.example")
    entries = []
    for name in m['files']:
        source = inside(ROOT, name)
        if (Path(name).as_posix() != name or reserved.intersection(Path(name).parts)
                or source.is_symlink() or not source.is_file()):
            raise ValueError(f"expected a distributable source file: {name}")
        entries.append((name, generated_index if name == ROUTE_SECTIONS and generated_index is not None else source))
    written = write_archive(destination, entries)
    links = broken_links(m['files'], lambda name: inside(ROOT, name).read_text(encoding='utf-8'))
    return {'archive': str(destination), **written, 'version': m['version'],
            'files': len(m['files']), 'broken_links': links}


def check_release(m, version, notes, *, breaking=False, binding=None, root=ROOT):
    """Validate an explicit release candidate without publishing or writing package files."""
    sys.path.insert(0, str(root))
    from harness import commit_service, release_checks
    from harness.checks import check_warning

    if m['version'] != version:
        raise ValueError('requested release differs from the public package version')
    versions = release_checks.version_metadata(root, m)
    if 'CHANGELOG.md' not in m['files']:
        raise ValueError('package omits the changelog')
    changelog = inside(root, 'CHANGELOG.md').read_text(encoding='utf-8')
    entry = release_checks.released_entry(changelog, version, notes, breaking=breaking)
    warnings = []
    try:
        commit_service.validate_message('Release notes\n\n' + entry, root=root, tag=True)
    except commit_service.Refused as error:
        warnings.append(f'release notes failed the public disclosure check: {error}')
        check_warning(False, warnings[0])
    if 'route_sections' not in m or ROUTE_SECTIONS not in m['files']:
        raise ValueError('package omits the generated route section contract')
    verify_route_sections(m, root=root)
    links = broken_links(m['files'], lambda name: inside(root, name).read_text(encoding='utf-8'))
    if links['count']:
        raise ValueError('package has broken relative links')
    bound = release_checks.binding_version(root, binding, version) if binding else 'not requested'
    return dict(status='PASS', **versions, changelog='verified', generated_routes='verified',
                relative_links='verified', bound_runtime=bound, release_effect='NONE', warnings=warnings)


def row_limit(value):
    """Read a number of rows, or None for the word all."""
    if value == 'all':
        return None
    if not value.isdecimal() or int(value) < 1:
        raise argparse.ArgumentTypeError('expected a positive integer or all')
    return int(value)


def add_library_commands(commands):
    parser = commands.add_parser('library', help='List, read, check, resolve, complete, pack, import or stage one subject library')
    actions = parser.add_subparsers(dest='library_action', required=True)
    listing = actions.add_parser('catalogue', help='List the libraries of the package and of the project, and the imports')
    listing.add_argument('--subject', help='Select the libraries with these words in one subject')
    listing.add_argument('--limit', type=row_limit, help='Number of rows, or all. The default is all')
    listing.add_argument('--after', help='Cursor of an earlier reply')
    for name, text in (('show', 'Read the statements of a library'), ('check', 'Compare the files with their digests')):
        actions.add_parser(name, help=text).add_argument('id', metavar='LIBRARY', help='ID, manifest path or archive path')
    resolving = actions.add_parser('resolve', help='Find the required libraries of a library on this computer')
    resolving.add_argument('id', metavar='LIBRARY', help='ID, manifest path or archive path')
    resolving.add_argument('--use', action='append', default=[], metavar='LIBRARY',
                           help='Choose the library for its ID: an ID, a digest, a manifest path or an archive path. Repeat it '
                                'for each library')
    resolving.add_argument('--phase', action='append', default=[], choices=('check', 'build'),
                           help='Also follow the requirements of this phase')
    filling = actions.add_parser('complete', help='Compute the digests of a manifest from its members')
    filling.add_argument('id', metavar='MANIFEST')
    filling.add_argument('--write', action='store_true', help='Replace the manifest file')
    packing = actions.add_parser('build', help='Pack one library in an archive')
    packing.add_argument('id', metavar='LIBRARY', help='ID, manifest path or archive path')
    packing.add_argument('archive', type=Path)
    packing.add_argument('--member', action='append', default=[], metavar='ID',
                         help='Pack this member only, with the files that it needs. Repeat it for each member')
    packing.add_argument('--accept', action='append', default=[], metavar='CODE',
                         help='Accept one finding of private text by its code in the message. Repeat it for each finding')
    receiving = actions.add_parser('import', help='Write the library of an archive in the project as an inactive candidate')
    receiving.add_argument('id', metavar='ARCHIVE')
    staging = actions.add_parser('stage', help='Test one procedure of a library and store it as an inactive revision')
    staging.add_argument('id', metavar='LIBRARY', help='ID, manifest path or archive path')
    staging.add_argument('member', metavar='MEMBER')
    staging.add_argument('--use', action='append', default=[], metavar='LIBRARY',
                         help='Choose a required library, as in resolve. Repeat it for each library')


def library_command(args):
    sys.path.insert(0, str(ROOT))
    from harness import library
    from harness.state import Store

    if args.library_action == 'complete':
        return library.complete(args.id, write=args.write)
    if args.library_action == 'catalogue':
        return library.catalogue(Store(), ROOT, args.subject, limit=args.limit, after=args.after)
    if args.library_action == 'show':
        return library.show(Store(), args.id, ROOT)
    if args.library_action == 'check':
        return library.show_check(Store(), args.id, ROOT)
    if args.library_action == 'resolve':
        return library.resolve(Store(), args.id, ROOT, args.use, args.phase)
    if args.library_action == 'import':
        return library.receive(Store(), args.id, ROOT)
    if args.library_action == 'stage':
        return library.stage(Store(), args.id, args.member, ROOT, args.use)
    return library.build(Store(), args.id, args.archive, ROOT, write_archive, args.accept, args.member)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=DEFAULT_CONFIG)
    commands = parser.add_subparsers(dest='action', required=True)
    commands.add_parser('resolve').add_argument('id')
    routing = commands.add_parser('route', help='Select a role and optional procedure and drafting skills')
    routing.add_argument('role')
    routing.add_argument('--mode', choices=ROUTE_MODES, default='wait')
    routing.add_argument('--detail', choices=('full', 'compact'), default='full')
    section = commands.add_parser('resolve-section', help='Read one exact digest-pinned route section')
    section.add_argument('skill')
    section.add_argument('section')
    section.add_argument('--sha256', required=True)
    commands.add_parser('intake').add_argument('record', type=Path)
    commands.add_parser('review-case').add_argument('record', type=Path)
    loc = commands.add_parser('location')
    loc.add_argument('group', choices=['projects','collections'])
    loc.add_argument('id')
    commands.add_parser('build').add_argument('archive', type=Path)
    commands.add_parser('sections', help='Renew the route sections and their digest after a change of a skill or a profile')
    release = commands.add_parser('check-release', help='Read and verify an exact changelog entry and package version')
    release.add_argument('--version', required=True)
    release.add_argument('--notes', required=True, type=Path, help='Approved changelog entry text')
    release.add_argument('--breaking', action='store_true')
    release.add_argument('--binding', type=Path, help='Verify selected project code against this package candidate')
    add_library_commands(commands)
    args = parser.parse_args()
    try:
        m = manifest()
        if args.action == 'build':
            result = build(m, args.archive)
        elif args.action == 'sections':
            result = write_route_sections()
        elif args.action == 'check-release':
            result = check_release(m, args.version, args.notes.read_text(encoding='utf-8'),
                                   breaking=args.breaking, binding=args.binding)
        elif args.action == 'library':
            result = library_command(args)
        elif args.action == 'review-case':
            result = review_case(read(args.record))
        elif args.action == 'intake':
            result = intake(args.record)
        elif args.action == 'route':
            sys.path.insert(0, str(ROOT))
            from harness.operations import route as project_route
            from harness.state import Store

            selection = project_route(args.role, args.mode, store=Store(), detail=args.detail)
            if args.detail == 'compact':
                result = selection
            else:
                result = selection['route']
                if 'specialist' in result:
                    result['skill_digests'] = selection['skill_digests']
            result = dict(result, **runtime_state())
        elif args.action == 'resolve-section':
            sys.path.insert(0, str(ROOT))
            from harness.operations import route_section
            from harness.state import Store

            result = route_section(Store(), m, args.skill, args.section, args.sha256)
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
