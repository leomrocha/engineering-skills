#!/usr/bin/env python3
"""Stage and replay a byte-verified update of installer-owned project paths."""
from __future__ import annotations

import argparse
import contextlib
import fcntl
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
JOURNAL = STATE / 'update-journal.json'
# PACKAGE_DATABASE: the copy of the package database in the stage directory for the choice update.
PACKAGE_DATABASE = 'package-database.sqlite3'
# UPDATE_KBS: the command update-kbs of the package of this adapter. It adds the new package rows to a database of
# the user (see the text of kb/update_kbs.py).
UPDATE_KBS = setup.ROOT.parent.parent / 'kb' / 'update_kbs.py'
# DATABASE_CHOICES: the answers to the question about the database of the new runtime folder.
# update: the new runtime folder gets the current database with the new package rows (command update-kbs).
# override: the new runtime folder gets the package database.
# leave: the new runtime folder gets a copy of the current database.
DATABASE_CHOICES = ('update', 'override', 'leave')
DATABASE_DEFAULT = 'update'
DATABASE_QUESTION = (
    'The database changed since install. Select the database of the new runtime folder:\n'
    '  1. update: keep the current database and add the new package rows (update-kbs)\n'
    '  2. override: use the package database\n'
    '  3. leave: keep the current database\n'
    'Answer [1, 2, 3 or empty for update]: ')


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
    if not fingerprint(root, rel) or not (root / rel).is_file():
        raise ValueError(f'required installer file is missing: {rel}')
    return json.loads((root / rel).read_text())


def package_version(runtime):
    value = json.loads((runtime / 'engineering-package.json').read_text())['version']
    if not re.fullmatch(r'\d+\.\d+\.\d+', value):
        raise ValueError(f'unsupported package version: {value}')
    return value, tuple(map(int, value.split('.')))


def safe_runtime(value):
    rel = setup.checked_relative(value)
    if rel.parent != STATE / 'runtime':
        raise ValueError(f'invalid bound runtime path: {rel}')
    return rel


def runtime_database(runtime):
    """Return the database file of a runtime folder.

    A runtime of a package before the folder kb/engineering/ holds the database file in kb/.
    """
    path = runtime / setup.DATABASE
    return path if path.is_file() else runtime / 'kb' / 'engineering.sqlite3'


def legacy_codex(project, binding, runtime):
    legacy = setup.ROOT.parent / 'codex-cli' / 'adapter'
    if (binding.get('client'), binding.get('scope')) != ('codex', 'project'):
        raise ValueError('legacy binding is not from the Codex CLI setup adapter')
    if runtime.name != binding['package_version']:
        raise ValueError('legacy runtime path does not match its version')
    fingerprint(project, Path('AGENTS.md'))
    data = (project / 'AGENTS.md').read_bytes()
    marker = b'<!-- Engineering Skills project setup -->'
    suffix = b'\n' + marker + b'\n' + (legacy / 'AGENTS.fragment.md').read_bytes() + b'\n'
    if data.count(marker) != 1 or not data.endswith(suffix):
        raise ValueError('legacy Codex instructions differ from the installed bytes')
    prefix = data[:-len(suffix)]
    return {'codex-cli': (binding['selected_skills'], prefix or None)}


def installed_clients(project, binding, runtime):
    if fingerprint(project, REGISTRY) is None:
        return legacy_codex(project, binding, runtime)
    registry = read_json(project, REGISTRY)
    clients = registry['clients']
    if not clients or sorted(clients) != sorted(binding['clients']):
        raise ValueError('runtime binding and client registry disagree')
    # A registry entry written before the runtime folder checksum left out the database holds the checksum with the database.
    expected_runtime = (setup.tree_hash(project / runtime), setup.tree_hash(project / runtime, with_database=True))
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
                or entry['runtime_tree_sha256'] not in expected_runtime
                or entry['package_version'] != binding['package_version']):
            raise ValueError(f'client registry differs from the project runtime: {name}')
        if setup.installed_kb_sha256(entry) != setup.installed_kb_sha256(binding):
            setup.log_info(f'database changed since install: registry entry {name} records another database checksum')
        fingerprint(project, instruction)
        data = (project / instruction).read_bytes()
        n = entry['prior_instruction_bytes']
        prefix, suffix = data[:n], data[n:]
        if (len(suffix) != entry['managed_instruction_suffix_bytes']
                or setup.sha_bytes(suffix) != entry['managed_instruction_suffix_sha256']
                or (setup.sha_bytes(prefix) if entry['prior_instruction_present'] else None)
                != entry['prior_instruction_sha256']
                or (not entry['prior_instruction_present'] and prefix)):
            raise ValueError(f'project instructions changed: {instruction}')
        result[name] = (entry['selected_skills'], prefix if entry['prior_instruction_present'] else None)
    return result


def ask_database_choice(args):
    """Return the database choice of the option --database, of the user, or the default.

    The question goes to stderr, because stdout carries the plan.
    A run without a terminal and without the option gets DATABASE_DEFAULT.
    """
    if getattr(args, 'database', None):
        return args.database
    if not sys.stdin.isatty():
        return DATABASE_DEFAULT
    answers = {'': DATABASE_DEFAULT, '1': 'update', '2': 'override', '3': 'leave'}
    answers.update({choice: choice for choice in DATABASE_CHOICES})
    while True:
        print(DATABASE_QUESTION, end='', file=sys.stderr, flush=True)
        line = sys.stdin.readline()
        if not line:
            return DATABASE_DEFAULT
        answer = line.strip().lower()
        if answer in answers:
            return answers[answer]


def update_kbs(current_db, package_db, target_db, installed_at):
    """Write into target_db the current database with the new package rows added (command update-kbs).

    installed_at: the install time of the binding. Return the result record of update-kbs.
    A binding without an install time gives no merge: target_db gets a copy of the current database, and the
    function returns None. Each row that the user changed since the install stays; the INFO lines list the
    conflicts.
    """
    target_db = Path(target_db)
    if not installed_at:
        setup.log_info('the binding holds no install time; update-kbs does not run and the new runtime folder '
                       'keeps the current database')
        shutil.copy2(current_db, target_db)
        return None
    target_db.unlink(missing_ok=True)
    run = subprocess.run([sys.executable, '-B', str(UPDATE_KBS), '--db', str(current_db), '--package-db',
                          str(package_db), '--installed-at', installed_at, '--output', str(target_db)],
                         capture_output=True, text=True)
    if run.returncode != 0:
        raise ValueError(f'update-kbs failed: {run.stderr.strip()}')
    result = json.loads(run.stdout)
    totals = result['totals']
    setup.log_info(f"update-kbs: {totals.get('added', 0)} rows added, {totals.get('updated', 0)} rows updated, "
                   f"{totals.get('kept', 0)} rows that the user changed kept, {len(result['conflicts'])} conflicts")
    for conflict in result['conflicts']:
        setup.log_info(f"update-kbs conflict: {conflict['table']} {json.dumps(conflict['key'], sort_keys=True)}: "
                       f"{conflict['reason']}")
    return result


def stage_upgrade(args):
    project, stage = Path(args.project).resolve(), Path(args.stage_dir).resolve()
    if not project.is_dir() or stage.exists() or project == stage or project in stage.parents or stage in project.parents:
        raise ValueError('use an existing project and a new stage directory outside it')
    if fingerprint(project, JOURNAL):
        raise ValueError('recover the interrupted project update first')
    source = Path(args.runtime).resolve()
    new_version, new_version_key = package_version(source)
    binding = read_json(project, BINDING)
    fingerprint(project, HELPER)
    old_runtime = safe_runtime(binding['runtime_path'])
    old_fingerprint = fingerprint(project, old_runtime)
    old_version, old_version_key = package_version(project / old_runtime)
    old_db_path = runtime_database(project / old_runtime)
    old_db = setup.sha_file(old_db_path)
    new_db = setup.sha_file(source / setup.DATABASE)
    if old_version != binding['package_version']:
        raise ValueError('existing runtime version differs from its binding')
    database_changed = old_db != setup.installed_kb_sha256(binding)
    if new_version_key < old_version_key:
        raise ValueError('update requires the same or a newer package version')
    new_tree = setup.tree_hash(source)
    new_runtime = STATE / 'runtime' / (new_version + '-' + new_tree[:12])
    if new_runtime == old_runtime:
        raise ValueError('the project already uses this runtime')
    new_fingerprint = fingerprint(project, new_runtime)
    if new_fingerprint and new_fingerprint != ['directory', new_tree]:
        raise ValueError(f'new runtime path already has different bytes: {new_runtime}')
    clients = installed_clients(project, binding, old_runtime)
    if setup.sha_file(project / HELPER) != setup.sha_file(setup.HERE / 'run.py'):
        setup.log_info('runtime helper differs from the current version; the update installs the current runtime helper')
    lock = read_json(project, LOCK)
    paths = {REGISTRY, BINDING, HELPER, LOCK, new_runtime}
    for name, (skills, prefix) in clients.items():
        client = setup.MAP['clients'][name]
        paths.add(setup.checked_relative(client['instruction_file']))
        if not skills or len(set(skills)) != len(skills) or set(skills) - setup.available_skills(source):
            raise ValueError(f'new runtime does not provide the selected skills for {name}')
        for skill in skills:
            if len(setup.checked_relative(skill).parts) != 1:
                raise ValueError(f'invalid installed skill name: {skill}')
            rel = setup.checked_relative(client['skills_dir']) / skill
            if (fingerprint(project, rel) != fingerprint(project, old_runtime / 'skills' / skill)
                    or not (project / rel).is_dir()):
                raise ValueError(f'installed skill changed: {rel}')
            entry = lock['skills'].get(skill, {})
            if entry.get('sourceType') != 'local' or (project / entry.get('source', '')).resolve() != project / old_runtime:
                raise ValueError(f'lockfile entry differs from the installed runtime: {skill}')
            paths.add(rel)
    # database_choice: None when the database did not change; the new runtime folder then gets the package database.
    # The question comes after the validations, so a stop of a validation comes before the question.
    database_choice = None
    if database_changed:
        setup.log_info('database changed since install')
        database_choice = ask_database_choice(args)
        setup.log_info(f'database choice for the new runtime folder: {database_choice}')
    before = {str(rel): fingerprint(project, rel) for rel in sorted(paths)}
    stage.mkdir(mode=0o700)
    shadow = stage / 'after'
    shadow.mkdir()
    runtime_source = source
    merged = None
    if database_choice in ('update', 'leave'):
        # The new runtime folder gets the package files and the database of the choice.
        runtime_source = stage / 'runtime-source'
        setup.copy_tree_checked(source, runtime_source)
        target_db = runtime_source / setup.DATABASE
        if database_choice == 'leave':
            shutil.copy2(old_db_path, target_db)
        else:
            # apply runs update_kbs again with this copy when the database changes after stage.
            shutil.copy2(source / setup.DATABASE, stage / PACKAGE_DATABASE)
            merged = update_kbs(old_db_path, stage / PACKAGE_DATABASE, target_db, binding.get('installed_at'))
    runtime_db = setup.sha_file(runtime_source / setup.DATABASE)
    original_lock = json.loads(json.dumps(lock))
    for skills, _ in clients.values():
        for skill in skills:
            lock['skills'].pop(skill, None)
    (shadow / LOCK).write_bytes(dump(lock))
    for name, (skills, prefix) in clients.items():
        instruction = shadow / setup.MAP['clients'][name]['instruction_file']
        if prefix is not None:
            instruction.parent.mkdir(parents=True, exist_ok=True)
            instruction.write_bytes(prefix)
        plan_dir = stage / ('install-' + name)
        options = dict(client=name, project=str(shadow), stage_dir=str(plan_dir),
                       runtime=str(runtime_source), skill=skills, cli=args.cli)
        with contextlib.redirect_stdout(sys.stderr):
            setup.plan_stage(SimpleNamespace(**options))
            info = json.loads((plan_dir / 'plan.json').read_text())
            setup.apply_stage(SimpleNamespace(**options, approval=info['plan_id']))
        shutil.rmtree(plan_dir)
    if runtime_source != source:
        shutil.rmtree(runtime_source)
        # leave: the new runtime folder holds the current database, so the install record of the binding and of
        # each registry entry stays the record of the previous install.
        # update: the install record holds the checksum of the merged database and the next install time of
        # update-kbs (key next_installed_at), so the next update-kbs compares the rows with this merge.
        install_record = {'installed_kb_sha256': setup.installed_kb_sha256(binding)}
        if binding.get('installed_at'):
            install_record['installed_at'] = binding['installed_at']
        if merged is not None:
            install_record = {'installed_kb_sha256': runtime_db, 'installed_at': merged['next_installed_at']}
        shadow_binding = read_json(shadow, BINDING)
        shadow_binding.update(install_record)
        (shadow / BINDING).write_bytes(dump(shadow_binding))
        shadow_registry = read_json(shadow, REGISTRY)
        for entry in shadow_registry['clients'].values():
            entry.update(install_record)
        (shadow / REGISTRY).write_bytes(dump(shadow_registry))
    result_lock = read_json(shadow, LOCK)
    installed = {skill for skills, _ in clients.values() for skill in skills}
    for skill in installed:
        if result_lock['skills'][skill].get('sourceType') != 'local' or Path(result_lock['skills'][skill].get('source', '')) != new_runtime:
            raise ValueError(f'new lockfile entry is not project-relative: {skill}')
    for name, entry in original_lock['skills'].items():
        if name not in installed and result_lock['skills'].get(name) != entry:
            raise ValueError(f'upgrade changed an unrelated lockfile entry: {name}')
    if fingerprint(project, old_runtime) != old_fingerprint:
        raise ValueError('previous runtime changed while preparing the update')
    for rel in sorted(paths):
        current = fingerprint(project, rel)
        if current != before[str(rel)]:
            raise ValueError(f'project changed while preparing the update: {rel}')
        if current is not None and (shadow / rel).is_file():
            (shadow / rel).chmod(current[2])
    plan = {
        'project': str(project), 'clients': sorted(clients),
        'old_runtime': str(old_runtime), 'old_runtime_fingerprint': old_fingerprint,
        'old_version': old_version, 'new_version': new_version,
        'old_database_sha256': old_db, 'new_database_sha256': new_db,
        'database_changed': database_changed, 'database_choice': database_choice,
        'runtime_database_sha256': runtime_db,
        'paths': [{'path': str(rel), 'before': before[str(rel)], 'after': fingerprint(shadow, rel)}
                  for rel in sorted(paths)],
    }
    for row in plan['paths']:
        if row['before'] is not None and row['before'] != row['after']:
            rel = Path(row['path'])
            copy_item(project / rel, stage / 'before' / rel)
            if fingerprint(stage / 'before', rel) != row['before']:
                raise ValueError(f'project changed while copying the update backup: {rel}')
    plan['plan_id'] = plan_id(plan)
    (stage / 'plan.json').write_bytes(dump(plan))
    print(dump(plan).decode(), end='')


def replace_item(project, rel, source, expected, reviewed, scratch, prepare=None):
    """Replace the managed path rel of project with the reviewed bytes of source.

    prepare: None, or a function that changes the prepared copy before the rename.
    """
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
        if prepare is not None:
            prepare(prepared)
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


def database_refresh(project, stage, plan, rows):
    """Check the staged database of the new runtime folder and return the prepare function of apply.

    The staged database must match runtime_database_sha256 of the plan.
    When the database of the previous runtime folder changed after stage, the choices leave and update
    give the new runtime folder the current database. The other choices write an INFO line.
    Return a dictionary from the path of the new runtime folder to its prepare function.
    """
    runtime_rows = [row for row in rows if row['after'] is not None
                    and row['path'].startswith(str(STATE / 'runtime') + '/')]
    for row in runtime_rows:
        if setup.sha_file(stage / 'after' / row['path'] / setup.DATABASE) != plan['runtime_database_sha256']:
            raise ValueError(f"update snapshot differs: {row['path']}/{setup.DATABASE}")
    old_runtime = safe_runtime(plan['old_runtime'])
    current_db = runtime_database(project / old_runtime)
    if setup.sha_file(current_db) == plan['old_database_sha256']:
        return {}
    choice = plan.get('database_choice')
    if choice not in ('leave', 'update'):
        setup.log_info(f'database changed since stage; the previous runtime folder {old_runtime} keeps the current '
                       'database; run rollback, then stage, to select the database of the new runtime folder')
        return {}
    setup.log_info('database changed since stage; the new runtime folder gets the current database')
    installed_at = read_json(project, BINDING).get('installed_at')

    def prepare(prepared):
        target = prepared / setup.DATABASE
        if choice == 'leave':
            shutil.copy2(current_db, target)
        else:
            if setup.sha_file(stage / PACKAGE_DATABASE) != plan['new_database_sha256']:
                raise ValueError(f'update snapshot differs: {PACKAGE_DATABASE}')
            update_kbs(current_db, stage / PACKAGE_DATABASE, target, installed_at)
    return {row['path']: prepare for row in runtime_rows}


def execute(args):
    stage = Path(args.stage_dir).resolve()
    plan = json.loads((stage / 'plan.json').read_text())
    token = plan.pop('plan_id')
    if args.approval != token or plan_id(plan) != token:
        raise ValueError('update approval does not match the reviewed plan')
    project = Path(plan['project']).resolve()
    if stage == project or stage in project.parents or project in stage.parents:
        raise ValueError('update stage escaped its project boundary')
    rows = [row for row in plan['paths'] if row['before'] != row['after']]
    rows.sort(key=lambda row: (row['path'] == str(BINDING), not row['path'].startswith(str(STATE / 'runtime') + '/')))
    operation = args.command
    destination = 'after' if operation == 'apply' else 'before'
    source_side = 'before' if operation == 'apply' else 'after'
    journal_path = project / JOURNAL
    scratch = project / STATE / ('update-' + token)
    descriptor = os.open(project, os.O_RDONLY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        active = read_json(project, JOURNAL) if fingerprint(project, JOURNAL) else None
        if active and active.get('plan_id') != token:
            raise ValueError('a different project update is interrupted')
        if operation == 'recover' and not active:
            raise ValueError('no interrupted update matches this plan')
        if operation != 'recover' and active:
            raise ValueError('recover the interrupted project update first')
        if fingerprint(project, safe_runtime(plan['old_runtime'])) != plan['old_runtime_fingerprint']:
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
        prepare = database_refresh(project, stage, plan, rows) if operation == 'apply' else {}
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
            if row['path'] not in active['in_flight']:
                active['in_flight'].append(row['path'])
                setup.atomic_write(journal_path, dump(active))
            replace_item(project, Path(row['path']), stage / destination, row[destination],
                         reviewed_paths[row['path']], scratch, prepare.get(row['path']))
        shutil.rmtree(scratch)
        journal_path.unlink()
    finally:
        os.close(descriptor)
    print(json.dumps({'status': 'APPLIED' if operation == 'apply' else 'ROLLED_BACK',
                      'project': str(project), 'plan_id': token}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    stage = commands.add_parser('stage')
    for option in ('project', 'stage-dir', 'runtime', 'cli'):
        stage.add_argument('--' + option, required=True)
    stage.add_argument('--database', choices=DATABASE_CHOICES,
                       help='database of the new runtime folder when the database changed since install; '
                            'without this option a terminal run asks the user, and another run uses update')
    stage.set_defaults(run=stage_upgrade)
    for name in ('apply', 'rollback', 'recover'):
        command = commands.add_parser(name)
        command.add_argument('--stage-dir', required=True)
        command.add_argument('--approval', required=True)
        command.set_defaults(run=execute)
    args = parser.parse_args()
    try:
        args.run(args)
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        parser.exit(2, f'project upgrade failed: {error}\n')


if __name__ == '__main__':
    main()
