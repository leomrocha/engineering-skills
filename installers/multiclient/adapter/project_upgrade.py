#!/usr/bin/env python3
"""Stage and replay a byte-verified update of installer-owned project paths."""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import project_setup as setup

STATE = Path('.engineering-skills')
BINDING = STATE / 'binding.json'
REGISTRY = STATE / 'registry.json'
HELPER = STATE / 'run.py'
LOCK = Path('skills-lock.json')
DATA = STATE / 'data.json'
LEGACY_DB = Path('kb/engineering/engineering.sqlite3')
JOURNAL = STATE / 'update-journal.json'
def dump(value):
    return (json.dumps(value, indent=2) + '\n').encode()


def plan_id(plan):
    return setup.sha_bytes(json.dumps(plan, sort_keys=True, separators=(',', ':')).encode())[:24]


def fingerprint(root, rel):
    setup.ensure_no_symlink_ancestors(root, rel)
    path = root / rel
    if path.is_file():
        return ['file', setup.sha_file(path), stat.S_IMODE(path.stat().st_mode)]
    if path.is_dir():
        return ['directory', setup.tree_hash(path)]
    if path.exists():
        raise ValueError(f'unsupported object at managed path: {path}')
    return None


def copy_item(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        setup.copy_tree_checked(source, destination)
    else:
        shutil.copy2(source, destination)


def read_json(root, rel):
    setup.ensure_no_symlink_ancestors(root, rel)
    if not (root / rel).is_file() or (root / rel).stat().st_nlink != 1:
        raise ValueError(f'required installer file is missing: {rel}')
    return json.loads((root / rel).read_text())


def package_version(runtime):
    value = json.loads((runtime / 'engineering-package.json').read_text())['version']
    return value, setup.version_key(value)


def safe_runtime(value):
    rel = setup.checked_relative(value)
    if rel.parent != STATE / 'runtime':
        raise ValueError(f'invalid bound runtime path: {rel}')
    return rel


def runtime_stamp(project, runtime, transition):
    if not transition:
        return fingerprint(project, runtime)
    # Detect changes to the retained tree without opening old files.
    setup.ensure_no_symlink_ancestors(project, runtime)
    root = project / runtime
    if not root.is_dir():
        raise ValueError('old runtime directory is missing')
    digest = hashlib.sha256()
    for path in [root, *sorted(root.rglob('*'))]:
        st = path.lstat()
        digest.update(dump([path.relative_to(root).as_posix(), st.st_mode, st.st_dev,
                            st.st_ino, st.st_size, st.st_ctime_ns]))
    return digest.hexdigest()


def cache_identity(project, runtime):
    """Recognize only complete, unmodified code-only installer trees."""
    setup.ensure_no_symlink_ancestors(project, runtime)
    folder = project / runtime
    if not folder.is_dir():
        raise ValueError('runtime cache is missing')
    manifest_info = (folder / 'engineering-package.json').lstat()
    if not stat.S_ISREG(manifest_info.st_mode) or manifest_info.st_nlink != 1:
        raise ValueError('runtime cache manifest is not a direct regular file')
    version, files = setup.read_manifest(folder)
    directories = {parent for rel in files for parent in rel.parents if parent != Path('.')}
    actual = set()
    layout = []
    for path in sorted(folder.rglob('*')):
        info = path.lstat()
        rel = path.relative_to(folder)
        layout.append([rel.as_posix(), stat.S_IMODE(info.st_mode)])
        if stat.S_ISDIR(info.st_mode) and rel in directories and not os.path.ismount(path):
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_mode & 0o7000:
            raise ValueError('runtime cache has an unmanaged filesystem object')
        actual.add(rel)
    if actual != set(files) or os.path.ismount(folder):
        raise ValueError('runtime cache has missing or additional files')
    digest = setup.digest_files(folder, files)
    if folder.name != f'{version}-{digest[:12]}':
        raise ValueError('runtime cache differs from its installation digest')
    return version, ['directory', digest], layout


def cache_references(project, lock=None):
    if lock is None:
        lock = (setup.read_skill_lock(project / LOCK) if fingerprint(project, LOCK) is not None
                else {'skills': {}})
    references = set()
    for entry in lock['skills'].values():
        source = entry.get('source')
        if not isinstance(source, str):
            continue
        resolved = (project / source).resolve()
        references.add(resolved)
    return references


def cache_referenced(project, runtime, references):
    location = project / runtime
    return any(reference == location or reference.is_relative_to(location) for reference in references)


def cache_candidates(project, old_runtime, new_runtime, new_version, references):
    reviewed = []
    retained = []
    roots = project / old_runtime.parent
    for folder in sorted(roots.iterdir()):
        rel = folder.relative_to(project)
        if rel in (old_runtime, new_runtime) or not re.fullmatch(r'\d+\.\d+\.\d+(?:-[0-9a-f]{7,40})?-[0-9a-f]{12}', folder.name):
            continue
        if cache_referenced(project, rel, references):
            retained.append({'path': str(rel), 'reason': 'local skill lock reference'})
            continue
        try:
            version, identity, _ = cache_identity(project, rel)
            if setup.version_key(version) > setup.version_key(new_version):
                raise ValueError('runtime version exceeds the replacement version')
            stamp = runtime_stamp(project, rel, True)
        except (OSError, ValueError) as error:
            retained.append({'path': str(rel), 'reason': str(error)})
        else:
            reviewed.append({'path': str(rel), 'fingerprint': identity, 'stamp': stamp})
    return reviewed, retained


def transition_root(raw, retained):
    root = Path(raw)
    if (not root.is_absolute() or root != root.resolve() or STATE.name in root.parts
            or not root.is_dir() or (root / '.git').is_symlink()
            or not ((root / '.git').is_file() or (root / '.git').is_dir())):
        raise ValueError('select a direct absolute data checkout outside installed runtime directories')
    paths = json.loads((setup.ROOT.parents[1] / 'kb/mcp-catalog.json').read_text())
    status = {}
    for alias, relative in paths.items():
        name = setup.installed_name(root, relative)
        setup.ensure_no_symlink_ancestors(root, Path(name))
        target = root / name
        if target.exists() and not target.is_file():
            raise ValueError(f'canonical target is not a regular file: {alias}')
        if target.is_file() and retained.is_file() and target.samefile(retained):
            raise ValueError(f'canonical target shares the retained legacy file: {alias}')
        status[alias] = 'missing' if not target.is_file() else 'subset' if name != relative else 'present'
    # Missing knowledge limits lookup. The code transition retains the previous data independently.
    return status


def transition_settings(project, root):
    setup.ensure_no_symlink_ancestors(project, DATA)
    path = project / DATA
    if not path.exists():
        return dump({'data_root': root})
    if not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError('unsafe owner data.json')
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError('duplicate owner data.json field')
        return result
    spec = json.loads(path.read_text(), object_pairs_hook=unique)
    if (not isinstance(spec, dict) or spec.keys() - {'data_root', 'catalog'}
            or any(not isinstance(v, str) or not v.strip() for v in spec.values())):
        raise ValueError('owner data.json needs separate review')
    if 'data_root' in spec:
        if project / spec['data_root'] != Path(root):
            raise ValueError('owner data.json already designates a different root')
        return path.read_bytes()
    return dump(dict(spec, data_root=root))


def legacy_codex(project, binding, runtime, transition=False):
    legacy = setup.ROOT.parent / 'codex-cli' / 'adapter'
    if (binding.get('client'), binding.get('scope')) != ('codex', 'project'):
        raise ValueError('legacy binding is not from the Codex CLI setup adapter')
    if runtime.name != binding['package_version']:
        raise ValueError('legacy runtime path does not match its version')
    instruction = Path('AGENTS.md')
    setup.ensure_no_symlink_ancestors(project, instruction)
    path = project / instruction
    if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
        raise ValueError('unsafe Codex instruction file')
    data = path.read_bytes() if path.exists() else b''
    marker = b'<!-- Engineering Skills project setup -->'
    if transition and marker not in data:
        # The Codex remove adapter retains the original binding after disable.
        skills = binding.get('selected_skills')
        if not isinstance(skills, list) or not skills:
            raise ValueError('cannot establish disabled Codex skill selection')
        lock = read_json(project, LOCK)
        for skill in skills:
            if not isinstance(skill, str) or len(setup.checked_relative(skill).parts) != 1:
                raise ValueError('invalid legacy skill name')
            rel = Path('.agents/skills') / skill
            setup.ensure_no_symlink_ancestors(project, rel)
            if (project / rel).exists() or skill in lock['skills']:
                raise ValueError('Codex registration and installed skills need owner review')
        return {}
    suffix = b'\n' + marker + b'\n' + (legacy / 'AGENTS.fragment.md').read_bytes() + b'\n'
    if transition and data.count(marker) == 1:
        prefix, sep, tail = data.partition(b'\n' + marker + b'\n')
        # Exact fragment shipped with the pre-contract Codex installer.
        if sep and tail.endswith(b'\n') and setup.sha_bytes(tail[:-1]) == 'aebe092bf2bbb3fd08c3f908b228746242ae2b6f57d32456a5dbfb328c5f0ad4':
            return {'codex-cli': (binding['selected_skills'], prefix or None, b'')}
    if data.count(marker) != 1 or not data.endswith(suffix):
        raise ValueError('legacy Codex instructions differ from the installed bytes')
    prefix = data[:-len(suffix)]
    return {'codex-cli': (binding['selected_skills'], prefix or None, b'')}


def installed_clients(project, binding, runtime, transition=False):
    setup.ensure_no_symlink_ancestors(project, REGISTRY)
    if not (project / REGISTRY).exists():
        if (binding.get('code_binding_version') == 1 and binding.get('scope') == 'project'
                and binding.get('clients') == [] and binding.get('selected_skills') == []
                and 'client' not in binding):
            return {}
        if transition and binding.get('clients') == [] and binding.get('selected_skills') == []:
            return {}
        return legacy_codex(project, binding, runtime, transition)
    registry = read_json(project, REGISTRY)
    clients = registry['clients']
    if not clients and binding.get('selected_skills'):
        raise ValueError('disabled registry and bound skill selection disagree')
    if sorted(clients) != sorted(binding['clients']):
        raise ValueError('runtime binding and client registry disagree')
    result = {}
    seen = set()
    for name, entry in sorted(clients.items()):
        client = setup.MAP['clients'][name]
        instruction = setup.checked_relative(client['instruction_file'])
        skill_dir = setup.checked_relative(client['skills_dir'])
        if instruction in seen or skill_dir in seen:
            raise ValueError('registered clients share a managed instruction or skill directory')
        seen.update((instruction, skill_dir))
        if (entry['instruction_file'] != str(instruction) or entry['skills_dir'] != str(skill_dir)
                or (not transition and entry['runtime_tree_sha256'] != setup.tree_hash(project / runtime))
                or entry['package_version'] != binding['package_version']):
            raise ValueError(f'client registry differs from the project runtime: {name}')
        setup.ensure_no_symlink_ancestors(project, instruction)
        if not (project / instruction).is_file() or (project / instruction).stat().st_nlink != 1:
            raise ValueError(f'unsafe client instruction file: {instruction}')
        data = (project / instruction).read_bytes()
        try:
            before, after = setup.managed_slice(data, name, entry)
        except ValueError as error:
            raise ValueError(f'project instructions changed: {instruction}: {error}')
        result[name] = (entry['selected_skills'],
                        before if before or entry['prior_instruction_present'] else None, after)
    return result


def stage_upgrade(args):
    project, stage = Path(args.project).resolve(), Path(args.stage_dir).resolve()
    if not project.is_dir() or stage.exists() or project == stage or project in stage.parents or stage in project.parents:
        raise ValueError('use an existing project and a new stage directory outside it')
    if fingerprint(project, JOURNAL):
        raise ValueError('recover the interrupted project update first')
    setup.refuse_interrupted_setup(project)
    source = Path(args.runtime).resolve()
    binding = read_json(project, BINDING)
    initial_binding = fingerprint(project, BINDING)
    if read_json(project, BINDING) != binding:
        raise ValueError('binding changed during preview')
    setup.ensure_no_symlink_ancestors(project, HELPER)
    if not (project / HELPER).is_file() or (project / HELPER).stat().st_nlink != 1:
        raise ValueError('expected a regular project launcher')
    transition = getattr(args, 'data_root', None) is not None
    if transition:
        for value in (args.project, args.runtime, args.stage_dir):
            if Path(value).absolute() != Path(value).resolve():
                raise ValueError('transition paths must be direct paths without symlinks or ..')
        allowed = {'scope', 'installed_at', 'package_version', 'clients', 'client', 'selected_skills',
                   'runtime_helper_sha256', 'runtime_path', 'installed_kb_sha256', 'database_sha256', 'code_sha256'}
        if binding.keys() - allowed:
            raise ValueError('unrecognized legacy binding fields need owner review')
        recorded_helper = binding.get('runtime_helper_sha256')
        known_helpers = {recorded_helper} if recorded_helper else {
            'b96172129b9623a221c9ea558c4cfc7374d55b39bffbe46d3a4089528e0e7e2b',
            'b3651143ca1ce4f167aead4b4f2f172282f96731aeacb8aa6545bb1588b89c1a'}
        if setup.sha_file(project / HELPER) not in known_helpers:
            raise ValueError('legacy launcher differs from its installation; preserve owner edits')
        checksum = binding.get('installed_kb_sha256', binding.get('database_sha256'))
        if ('code_binding_version' in binding or binding.get('scope') != 'project'
                or not isinstance(checksum, str) or not re.fullmatch('[0-9a-f]{64}', checksum)):
            raise ValueError('expected a legacy project binding with an installed DB checksum')
    elif binding.get('code_binding_version') != 1:
        raise ValueError('legacy data-bearing binding requires stage-transition with a designated data root')
    old_runtime = safe_runtime(binding['runtime_path'])
    old_fingerprint = runtime_stamp(project, old_runtime, transition)
    if transition:
        setup.ensure_no_symlink_ancestors(project, old_runtime / LEGACY_DB)
        if source.is_relative_to(project / STATE):
            raise ValueError('select trusted code outside the installed project runtime')
        if (project / old_runtime / LEGACY_DB).exists() and not (project / old_runtime / LEGACY_DB).is_file():
            raise ValueError('old DB path is not a regular file; owner review required')
        canonical_status = transition_root(args.data_root, project / old_runtime / LEGACY_DB)
        setup.ensure_no_symlink_ancestors(project, DATA)
        owner_path = project / DATA
        if owner_path.exists() and (not owner_path.is_file() or owner_path.stat().st_nlink != 1):
            raise ValueError('unsafe owner data.json')
        initial_settings = fingerprint(project, DATA)
        owner_settings = transition_settings(project, args.data_root)
        manifest = old_runtime / 'engineering-package.json'
        setup.ensure_no_symlink_ancestors(project, manifest)
        if not (project / manifest).is_file() or (project / manifest).stat().st_nlink != 1:
            raise ValueError('expected a direct legacy package manifest')
    old_version, old_version_key = package_version(project / old_runtime)
    if old_version != binding['package_version']:
        raise ValueError('existing runtime version differs from its binding')
    new_version, new_version_key = package_version(source)
    if new_version_key < old_version_key:
        raise ValueError('update requires the same or a newer package version')
    _, files = setup.read_manifest(source)
    setup.verify_compact_runtime(source)
    if transition:
        implementation = setup.ROOT.parents[1]
        for name in ('installers/multiclient/adapter/run.py', 'kb/resources.py', 'kb/mcp_catalog.py', 'kb/mcp-catalog.json'):
            if Path(name) not in files or setup.sha_file(source / name) != setup.sha_file(implementation / name):
                raise ValueError('use the matching code-only launcher and catalog from this release')
    new_tree = setup.digest_files(source, files)
    new_runtime = STATE / 'runtime' / (new_version + '-' + new_tree[:12])
    if transition and (project / new_runtime).exists():
        raise ValueError('new code runtime path already exists; preserve the existing directory')
    new_fingerprint = fingerprint(project, new_runtime)
    if new_fingerprint and new_fingerprint != ['directory', new_tree]:
        raise ValueError(f'new runtime path already has different bytes: {new_runtime}')
    clients = installed_clients(project, binding, old_runtime, transition)
    if setup.sha_file(project / HELPER) != setup.sha_file(setup.HERE / 'run.py'):
        setup.log_info('runtime helper differs from the current version; the update installs the current runtime helper')
    prior_clients = dict(clients)
    choice = getattr(args, 'command_skills', None)
    old_commands = setup.command_skill_names(project / old_runtime) if choice is False else set()
    commands = setup.command_skill_names(source)
    need_lock = bool(prior_clients or (choice is True and commands))
    initial_lock = fingerprint(project, LOCK) if need_lock else None
    lock = (setup.read_skill_lock(project / LOCK) if initial_lock is not None
            else {'version': setup.LOCK_VERSION, 'skills': {}})
    conflicts = []
    new_commands = set()
    if choice is True:
        prior_skills, prefix, after = clients.get('codex-cli', ([], None, b''))
        candidate = commands - set(prior_skills)
        conflicts = setup.command_collisions(project, candidate, lock)
        new_commands = candidate - {row['name'] for row in conflicts}
        if new_commands:
            if 'codex-cli' not in clients:
                client = setup.MAP['clients']['codex-cli']
                if any(setup.MAP['clients'][name]['instruction_file'] == client['instruction_file']
                       or setup.MAP['clients'][name]['skills_dir'] == client['skills_dir']
                       for name in clients):
                    raise ValueError('another registered client owns the Codex project instruction or skill directory')
                instruction = setup.checked_relative(client['instruction_file'])
                setup.ensure_no_symlink_ancestors(project, instruction)
                original = project / instruction
                if original.exists() and (not original.is_file() or original.stat().st_nlink != 1):
                    raise ValueError('unsafe Codex project instruction file')
                prefix = original.read_bytes() if original.is_file() else None
            clients['codex-cli'] = ([*prior_skills, *sorted(new_commands)], prefix, after)
    elif choice is False and 'codex-cli' in clients:
        skills, prefix, after = clients['codex-cli']
        clients['codex-cli'] = ([skill for skill in skills if skill not in old_commands], prefix, after)
    if new_runtime == old_runtime and clients == prior_clients:
        raise ValueError('the project already uses this runtime and command skill layout')
    paths = {BINDING, HELPER, new_runtime}
    if clients:
        paths.update((REGISTRY, LOCK))
    if transition:
        paths.add(DATA)
    for name, (skills, *_) in clients.items():
        client = setup.MAP['clients'][name]
        paths.add(setup.checked_relative(client['instruction_file']))
        if len(set(skills)) != len(skills) or set(skills) - setup.available_skills(source):
            raise ValueError(f'new runtime does not provide the selected skills for {name}')
        for skill in skills:
            if len(setup.checked_relative(skill).parts) != 1:
                raise ValueError(f'invalid selected skill name: {skill}')
            paths.add(setup.checked_relative(client['skills_dir']) / skill)
    for name, (skills, *_) in prior_clients.items():
        client = setup.MAP['clients'][name]
        for skill in skills:
            if len(setup.checked_relative(skill).parts) != 1:
                raise ValueError(f'invalid installed skill name: {skill}')
            rel = setup.checked_relative(client['skills_dir']) / skill
            if transition:
                allowed = {p.relative_to(Path('skills') / skill) for p in files
                           if p.is_relative_to(Path('skills') / skill)}
                for directory in (rel, old_runtime / 'skills' / skill):
                    setup.ensure_no_symlink_ancestors(project, directory)
                    folder = project / directory
                    if any(item.is_symlink() or (not item.is_dir() and
                           (not item.is_file() or item.stat().st_nlink != 1 or item.relative_to(folder) not in allowed))
                           for item in folder.rglob('*')):
                        raise ValueError(f'owner or unrecognized skill files need separate review: {directory}')
            if (fingerprint(project, rel) != fingerprint(project, old_runtime / 'skills' / skill)
                    or not (project / rel).is_dir()):
                raise ValueError(f'installed skill changed: {rel}')
            entry = lock['skills'].get(skill, {})
            if entry.get('sourceType') != 'local' or (project / entry.get('source', '')).resolve() != project / old_runtime:
                raise ValueError(f'lockfile entry differs from the installed runtime: {skill}')
            paths.add(rel)
    before = {str(rel): fingerprint(project, rel) for rel in sorted(paths)}
    if (before[str(BINDING)] != initial_binding or (transition and before[str(DATA)] != initial_settings)
            or (LOCK in paths and before[str(LOCK)] != initial_lock)):
        raise ValueError('project settings changed during preview; stage again')
    stage.mkdir(mode=0o700)
    shadow = stage / 'after'
    shadow.mkdir()
    original_lock = json.loads(json.dumps(lock))
    retired = set()
    for skills, *_ in prior_clients.values():
        for skill in skills:
            lock['skills'].pop(skill, None)
            retired.add(skill)
    if clients:
        (shadow / LOCK).write_bytes(dump(lock))
    else:
        from bind_runtime import bind
        bind(shadow, source)
    if transition:
        (shadow / DATA).parent.mkdir(exist_ok=True)
        (shadow / DATA).write_bytes(owner_settings)
    for name, (skills, prefix, after) in clients.items():
        instruction = shadow / setup.MAP['clients'][name]['instruction_file']
        if prefix is not None:
            instruction.parent.mkdir(parents=True, exist_ok=True)
            instruction.write_bytes(prefix)
        plan_dir = stage / ('install-' + name)
        options = dict(client=name, project=str(shadow), stage_dir=str(plan_dir),
                       runtime=str(source), skill=skills, data_project=str(shadow if transition else project))
        with contextlib.redirect_stdout(sys.stderr):
            setup.plan_stage(SimpleNamespace(**options))
            info = json.loads((plan_dir / 'plan.json').read_text())
            setup.apply_stage(SimpleNamespace(**options, approval=info['plan_id']))
        shutil.rmtree(plan_dir)
        if after:
            with instruction.open('ab') as stream:
                stream.write(after)
    result_lock = read_json(shadow, LOCK) if clients else None
    installed = {skill for skills, *_ in clients.values() for skill in skills}
    for skill in installed:
        if result_lock['skills'][skill].get('sourceType') != 'local' or Path(result_lock['skills'][skill].get('source', '')) != new_runtime:
            raise ValueError(f'new lockfile entry is not project-relative: {skill}')
    for name, entry in (original_lock['skills'].items() if clients else []):
        if name not in installed | retired and result_lock['skills'].get(name) != entry:
            raise ValueError(f'upgrade changed an unrelated lockfile entry: {name}')
    if runtime_stamp(project, old_runtime, transition) != old_fingerprint:
        raise ValueError('previous runtime changed while preparing the update')
    cache_plan = {'previous': None, 'stale': [], 'retained': []}
    if getattr(args, 'keep_runtimes', False):
        cache_plan['retained'].append({'path': str(old_runtime), 'reason': 'kept for running programs and for a return'})
    elif not transition and old_runtime != new_runtime:
        references = cache_references(project, result_lock)
        if cache_referenced(project, old_runtime, references):
            cache_plan['retained'].append({'path': str(old_runtime), 'reason': 'local skill lock reference'})
        else:
            try:
                _, identity, layout = cache_identity(project, old_runtime)
                if identity != old_fingerprint:
                    raise ValueError('previous runtime differs from its reviewed bytes')
            except (OSError, ValueError) as error:
                cache_plan['retained'].append({'path': str(old_runtime), 'reason': str(error)})
            else:
                paths.add(old_runtime)
                before[str(old_runtime)] = old_fingerprint
                cache_plan['previous'] = str(old_runtime)
                cache_plan['previous_layout'] = layout
        stale, retained = cache_candidates(project, old_runtime, new_runtime, new_version, references)
        cache_plan['stale'] = stale
        cache_plan['retained'].extend(retained)
    for rel in sorted(paths):
        current = fingerprint(project, rel)
        if current != before[str(rel)]:
            raise ValueError(f'project changed while preparing the update: {rel}')
        if current is not None and (shadow / rel).is_file():
            (shadow / rel).chmod(current[2])
    plan = {
        'project': str(project), 'clients': sorted(clients),
        'old_runtime': str(old_runtime), 'old_runtime_fingerprint': old_fingerprint,
        'runtime_cache': cache_plan,
        'code_binding_version': 1, 'old_version': old_version, 'new_version': new_version,
        'new_command_skills': sorted(new_commands), 'command_skill_conflicts': conflicts,
        'paths': [{'path': str(rel), 'before': before[str(rel)], 'after': fingerprint(shadow, rel)}
                  for rel in sorted(paths)],
        'capture': setup.capture_plan(project, getattr(args, 'capture', None)),
    }
    if transition:
        plan['transition'] = {'data_root': args.data_root, 'canonical_files': canonical_status,
                              'database_errors': {alias: 'missing database and subset, lookup unavailable'
                                                  for alias, status in canonical_status.items() if status == 'missing'},
                              'retained_path': str(old_runtime / LEGACY_DB),
                              'legacy_data': ('possible owner-only records; retain for separate reconciliation'
                                              if (project / old_runtime / LEGACY_DB).exists()
                                              else 'old DB file missing; no recovery attempted')}
    for row in plan['paths']:
        if row['before'] is not None and row['before'] != row['after']:
            rel = Path(row['path'])
            copy_item(project / rel, stage / 'before' / rel)
            if fingerprint(stage / 'before', rel) != row['before']:
                raise ValueError(f'project changed while copying the update backup: {rel}')
    plan['plan_id'] = plan_id(plan)
    (stage / 'plan.json').write_bytes(dump(plan))
    print(dump(plan).decode(), end='')


def replace_item(project, rel, source, expected, reviewed, scratch):
    """Replace a managed path only while its bytes match the review."""
    target = project / rel
    current = fingerprint(project, rel)
    if current != reviewed:
        raise ValueError(f'managed path changed during the update: {rel}')
    if current == expected:
        return
    if expected is not None:
        if fingerprint(source, rel) != expected:
            raise ValueError(f'update snapshot differs: {rel}')
        prepared = scratch / 'next' / rel
        copy_item(source / rel, prepared)
        if fingerprint(scratch / 'next', rel) != expected:
            raise ValueError(f'prepared replacement differs from the reviewed bytes: {rel}')
    if fingerprint(project, rel) != reviewed:
        raise ValueError(f'managed path changed during the update: {rel}')
    displaced = scratch / 'previous' / rel
    if current is not None:
        displaced.parent.mkdir(parents=True, exist_ok=True)
        target.rename(displaced)
    if expected is not None:
        target.parent.mkdir(parents=True, exist_ok=True)
        prepared.rename(target)


def verify_replacement(project, paths, previous):
    for row in paths:
        if row['path'] != previous and fingerprint(project, Path(row['path'])) != row['after']:
            raise ValueError(f"replacement verification failed: {row['path']}")


def apply_cache_retirement(project, cache_plan, scratch):
    """Retire reviewed disposable caches after the replacement is visible."""
    result = {'retired': [], 'retained': list(cache_plan.get('retained', []))}
    if not cache_plan.get('stale') and not cache_plan.get('previous'):
        return result
    bound = safe_runtime(read_json(project, BINDING)['runtime_path'])
    references = cache_references(project)
    for row in cache_plan.get('stale', []):
        rel = safe_runtime(row['path'])
        try:
            if rel == bound or cache_referenced(project, rel, references):
                raise ValueError('runtime acquired an active binding or local skill lock reference')
            if runtime_stamp(project, rel, True) != row['stamp']:
                raise ValueError('runtime cache changed since review')
            if cache_identity(project, rel)[1] != row['fingerprint']:
                raise ValueError('runtime cache differs from its reviewed bytes')
            replace_item(project, rel, scratch, None, row['fingerprint'], scratch)
        except (OSError, ValueError) as error:
            result['retained'].append({'path': str(rel), 'reason': str(error)})
        else:
            result['retired'].append(str(rel))
    previous = cache_plan.get('previous')
    if previous:
        result['retired'].insert(0, previous)
    return result


def update_order(row, destination):
    path = row['path']
    runtime = path.startswith(str(STATE / 'runtime') + '/')
    if runtime:
        return 0 if row[destination] is not None else 3
    return 2 if path == str(BINDING) else 1


def execute(args):
    stage = Path(args.stage_dir).resolve()
    plan = json.loads((stage / 'plan.json').read_text())
    token = plan.pop('plan_id')
    if args.approval != token or plan_id(plan) != token:
        raise ValueError('update approval does not match the reviewed plan')
    if plan.get('code_binding_version') != 1:
        raise ValueError('this update plan predates code-only binding')
    project = Path(plan['project']).resolve()
    if stage == project or stage in project.parents or project in stage.parents:
        raise ValueError('update stage escaped its project boundary')
    rows = [row for row in plan['paths'] if row['before'] != row['after']]
    operation = args.command
    destination = 'after' if operation == 'apply' else 'before'
    source_side = 'before' if operation == 'apply' else 'after'
    cache_plan = plan.get('runtime_cache', {})
    previous = cache_plan.get('previous')
    rows.sort(key=lambda row: update_order(row, destination))
    journal_path = project / JOURNAL
    scratch = project / STATE / ('update-' + token)
    descriptor = os.open(project, os.O_RDONLY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        setup.refuse_interrupted_setup(project)
        active = read_json(project, JOURNAL) if fingerprint(project, JOURNAL) else None
        if active and active.get('plan_id') != token:
            raise ValueError('a different project update is interrupted')
        if operation == 'recover' and not active:
            raise ValueError('no interrupted update matches this plan')
        if operation != 'recover' and active:
            raise ValueError('recover the interrupted project update first')
        transition = plan.get('transition')
        if transition and operation == 'apply':
            if not getattr(args, 'retain_legacy_data', False):
                raise ValueError('apply this transition with --retain-legacy-data and the reviewed approval')
            retained = project / safe_runtime(plan['old_runtime']) / LEGACY_DB
            if transition_root(transition['data_root'], retained) != transition['canonical_files']:
                raise ValueError('designated canonical files changed availability; stage again')
        if (previous != plan['old_runtime'] and
                runtime_stamp(project, safe_runtime(plan['old_runtime']), bool(transition)) != plan['old_runtime_fingerprint']):
            raise ValueError('previous runtime changed; update or rollback stopped')
        reviewed_paths = {}
        for row in plan['paths']:
            rel = setup.checked_relative(row['path'])
            current = fingerprint(project, rel)
            allowed = [row[source_side]] if operation != 'recover' else [row['before'], row['after']]
            if operation == 'recover' and current is None and row['path'] in active.get('in_flight', []):
                allowed.append(None)
            if current not in allowed:
                raise ValueError(f'managed path changed since the reviewed update: {rel}')
            reviewed_paths[row['path']] = current
            if (row['before'] != row['after'] and row[destination] is not None
                    and fingerprint(stage / destination, rel) != row[destination]):
                raise ValueError(f'update snapshot differs: {rel}')
        lock_base = stage / destination if any(row['path'] == str(LOCK) for row in rows) else project
        lock = (setup.read_skill_lock(lock_base / LOCK) if fingerprint(lock_base, LOCK) is not None
                else {'skills': {}})
        references = cache_references(project, lock)
        for row in rows:
            rel = Path(row['path'])
            if (rel.parent == STATE / 'runtime' and row[destination] is None
                    and reviewed_paths[row['path']] is not None and cache_referenced(project, rel, references)):
                raise ValueError(f'runtime still has a local skill lock reference: {rel}')
        if previous:
            prior = safe_runtime(previous)
            reviewed_cache = plan['old_runtime_fingerprint'], cache_plan['previous_layout']
            if cache_identity(stage / 'before', prior)[1:] != reviewed_cache:
                raise ValueError('previous runtime backup differs from its reviewed bytes or permissions')
            if operation == 'apply' and cache_identity(project, prior)[1:] != reviewed_cache:
                raise ValueError('previous runtime no longer matches the reviewed cache')
        if operation == 'apply' and plan.get('new_command_skills'):
            lock = (setup.read_skill_lock(project / LOCK) if (project / LOCK).is_file()
                    else {'version': setup.LOCK_VERSION, 'skills': {}})
            collisions = setup.command_collisions(project, plan['new_command_skills'], lock)
            if collisions:
                raise ValueError(f"command skill appeared since plan: {collisions[0]['name']}")
        if not active:
            if scratch.exists() or scratch.is_symlink():
                raise ValueError(f'update scratch path already exists: {scratch}')
            active = {'plan_id': token, 'in_flight': []}
            setup.atomic_write(journal_path, dump(active))
        if scratch.exists():
            if scratch.is_symlink() or not scratch.is_dir():
                raise ValueError(f'unsafe update scratch: {scratch}')
            shutil.rmtree(scratch)
        scratch.mkdir(mode=0o700)
        for row in rows:
            rel = Path(row['path'])
            removes_runtime = (rel.parent == STATE / 'runtime' and row[destination] is None
                               and reviewed_paths[row['path']] is not None)
            if removes_runtime:
                if (safe_runtime(read_json(project, BINDING)['runtime_path']) == rel
                        or cache_referenced(project, rel, cache_references(project))):
                    raise ValueError(f'runtime still has an active binding or local skill lock reference: {rel}')
            if row['path'] == previous and operation == 'apply':
                verify_replacement(project, plan['paths'], previous)
                prior = safe_runtime(previous)
                if cache_identity(project, prior)[1:] != (row['before'], cache_plan['previous_layout']):
                    raise ValueError('previous runtime no longer matches the reviewed cache')
            if row['path'] not in active['in_flight']:
                active['in_flight'].append(row['path'])
                setup.atomic_write(journal_path, dump(active))
            replace_item(project, Path(row['path']), stage / destination, row[destination],
                         reviewed_paths[row['path']], scratch)
        if operation == 'apply' and cache_plan.get('stale') and not previous:
            verify_replacement(project, plan['paths'], previous)
        cache_result = apply_cache_retirement(project, cache_plan, scratch) if operation == 'apply' and cache_plan else None
        shutil.rmtree(scratch)
        journal_path.unlink()
    finally:
        os.close(descriptor)
    result = {'status': 'APPLIED' if operation == 'apply' else 'ROLLED_BACK', 'project': str(project), 'plan_id': token}
    if operation == 'apply':
        result['capture'] = setup.set_capture(project, plan)
        if cache_result is not None:
            result['runtime_cache'] = cache_result
    print(json.dumps(result))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('stage', 'stage-transition'):
        stage = commands.add_parser(name)
        for option in ('project', 'stage-dir', 'runtime'):
            stage.add_argument('--' + option, required=True)
        if name == 'stage-transition':
            stage.add_argument('--data-root', required=True)
        else:
            setup.add_command_skill_options(stage)
            stage.add_argument('--keep-runtimes', action='store_true',
                               help='retire no earlier runtime folder, because a running program can use it')
        setup.add_capture_option(stage)
        stage.set_defaults(run=stage_upgrade)
    for name in ('apply', 'rollback', 'recover'):
        command = commands.add_parser(name)
        command.add_argument('--stage-dir', required=True)
        command.add_argument('--approval', required=True)
        if name == 'apply':
            command.add_argument('--retain-legacy-data', action='store_true')
        command.set_defaults(run=execute)
    args = parser.parse_args()
    try:
        args.run(args)
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        parser.exit(2, f'project upgrade failed: {error}\n')


if __name__ == '__main__':
    main()
