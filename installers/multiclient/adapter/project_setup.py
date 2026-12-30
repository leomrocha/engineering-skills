#!/usr/bin/env python3
"""Review-gated project setup that copies the selected skill folders with Python for each client."""
from __future__ import annotations
import argparse, base64, contextlib, datetime, fcntl, hashlib, json, logging, os, re, shutil, subprocess, sys
from pathlib import Path

from bind_runtime import (version_key, read_manifest, stage_runtime, tree_hash, digest_files, sha_file, code_digests,
                          data_root_state, installed_name, driver_report, add_driver_options)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RUNTIME_DEFAULT = ROOT / 'release' / 'engineering-skills'
MAP = json.loads((HERE / 'clients.json').read_text())
FRAGMENT = (HERE / 'AGENTS.fragment.md').read_text()
MARKER_PREFIX = '<!-- Engineering Skills managed block: '
MARKER_SUFFIX = ' -->'
# LOCK_VERSION: the format version of the lockfile skills-lock.json. The format of the Skills CLI 1.10.0 has the
# same version, so a lockfile of that CLI stays readable.
LOCK_VERSION = 2
JOURNAL = Path('.engineering-skills/setup-journal.json')

def log_info(message: str) -> None:
    log = logging.getLogger('engineering-skills.setup')
    if not log.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(logging.Formatter('%(levelname)s %(message)s'))
        log.addHandler(handler); log.setLevel(logging.INFO); log.propagate = False
    log.info(message)

def utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')

def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def copy_tree_checked(src: Path, dst: Path) -> None:
    for p in src.rglob('*'):
        if p.is_symlink() or not (p.is_file() or p.is_dir()) or not p.resolve().is_relative_to(src.resolve()):
            raise ValueError(f'unsafe package entry: {p}')
    shutil.copytree(src, dst)

def checked_relative(value: str) -> Path:
    p = Path(value)
    if p.is_absolute() or '..' in p.parts or not p.parts:
        raise ValueError(f'unsafe relative path: {value}')
    return p

def ensure_no_symlink_ancestors(project: Path, rel: Path) -> None:
    cur = project
    for part in rel.parts:
        cur = cur / part
        if cur.is_symlink():
            raise ValueError(f'symlink at managed path; no write: {cur}')

def marker(client: str) -> tuple[str, str]:
    return MARKER_PREFIX + client + MARKER_SUFFIX + ' BEGIN', MARKER_PREFIX + client + MARKER_SUFFIX + ' END'

def block_for(client: str) -> str:
    begin, end = marker(client)
    return begin + '\n' + FRAGMENT.rstrip() + '\n' + end

def line_ending(data: bytes) -> bytes:
    return b'\r\n' if b'\r\n' in data and data.count(b'\n') == data.count(b'\r\n') else b'\n'

def block_bytes(client: str, newline: bytes) -> bytes:
    return block_for(client).replace('\n', newline.decode('ascii')).encode('utf-8')

def merged_instruction(old: bytes, client: str) -> tuple[bytes, bytes]:
    text = old.decode('utf-8')
    begin, end = marker(client)
    if begin in text or end in text:
        raise ValueError(f'managed instruction block already exists for {client}')
    newline = line_ending(old)
    suffix = b''
    if old:
        if not old.endswith(newline): suffix += newline
        if not (old + suffix).endswith(newline + newline): suffix += newline
    block = block_bytes(client, newline)
    suffix += block + newline
    return old + suffix, suffix

def managed_slice(data: bytes, client: str, entry: dict) -> tuple[bytes, bytes]:
    """Return the text before and after the installed instruction block. Text around the block can change."""
    begin, end = (text.encode() for text in marker(client))
    if data.count(begin) != 1 or data.count(end) != 1 or data.index(begin) > data.index(end):
        raise ValueError(f'the file holds {data.count(begin)} start lines and {data.count(end)} end lines of the managed block')
    start, stop = data.index(begin), data.index(end) + len(end)
    before, after = data[:start], data[stop:]
    # The registry holds one digest of the block with the empty lines that the setup wrote around it.
    for newline in (b'\n', b'\r\n'):
        for padding in (b'', newline, newline * 2):
            installed = padding + data[start:stop] + newline
            if (len(installed) != entry['managed_instruction_suffix_bytes']
                    or sha_bytes(installed) != entry['managed_instruction_suffix_sha256']):
                continue
            after = after.removeprefix(newline)
            rest = before.removesuffix(padding)
            if not (after and rest) or rest.endswith(b'\n'):
                before = rest
            return before, after
    raise ValueError('the text of the managed block differs from the installed bytes')

def temporary(path: Path) -> Path:
    return path.with_name(path.name + '.engineering-skills.tmp')

def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = temporary(path)
    if tmp.exists() or tmp.is_symlink():
        raise ValueError(f'temporary write collision: {tmp}')
    tmp.write_bytes(data)
    os.replace(tmp, path)

def available_skills(runtime: Path) -> set[str]:
    return {p.name for p in (runtime / 'skills').iterdir() if (p / 'SKILL.md').is_file()}

def command_skill_names(runtime: Path, manifest=None) -> set[str]:
    if manifest is None:
        manifest = json.loads((runtime / 'engineering-package.json').read_text())
    names = manifest.get('command_skills', [])
    if (not isinstance(names, list) or any(not isinstance(name, str) or
            not re.fullmatch(r'eng_sk_[a-z][a-z0-9_]*', name) for name in names) or len(set(names)) != len(names)):
        raise ValueError('invalid command skill selection in the runtime manifest')
    for name in names:
        for relative in (f'skills/{name}/SKILL.md', f'skills/{name}/agents/openai.yaml'):
            file = runtime / relative
            if relative not in manifest['files'] or file.resolve() != file or not file.is_file():
                raise ValueError(f'command skill missing from the runtime: {name}')
    return set(names)


def command_collisions(project: Path, names, lock: dict) -> list[dict]:
    """Find project paths or lock entries that already own the requested skill identities."""
    wanted = {name.casefold(): name for name in names}
    conflicts = {}
    if not wanted:
        return []
    for key in lock['skills']:
        if key.casefold() in wanted:
            conflicts[wanted[key.casefold()]] = 'skills-lock.json'
    for relative_root in (Path('.agents/skills'), Path('.codex/skills')):
        folder = project / relative_root
        if not folder.is_dir() or folder.resolve() != folder:
            continue
        for path in sorted(folder.iterdir()):
            matches = {path.name.casefold()} & wanted.keys()
            markdown = path / 'SKILL.md'
            if markdown.is_file() and markdown.resolve() == markdown:
                with markdown.open('r', encoding='utf-8', errors='replace') as stream:
                    frontmatter = stream.read(32768).splitlines()
                if frontmatter and frontmatter[0].strip() == '---':
                    for line in frontmatter[1:]:
                        if line.strip() == '---':
                            break
                        match = re.fullmatch(r"""name:\s*["']?(eng_sk_[a-z0-9_]+)["']?\s*(?:#.*)?""",
                                             line, flags=re.IGNORECASE)
                        if match and match[1].casefold() in wanted:
                            matches.add(match[1].casefold())
            for key in matches:
                conflicts[wanted[key]] = path.relative_to(project).as_posix()
    return [{'name': name, 'location': location} for name, location in sorted(conflicts.items())]


def add_command_skill_options(parser):
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument('--command-skills', action='store_const', const=True, dest='command_skills',
                        help='select the Codex project command skill layout')
    choice.add_argument('--no-command-skills', action='store_const', const=False, dest='command_skills',
                        help='omit project command skills for a separate client layout')


CAPTURE_CONFIG = Path('.engineering-skills/capture.json')
CAPTURE_PATHS = [CAPTURE_CONFIG.as_posix(), '_local/workflow-evidence.md', '_local/project-log']


HOOK_PATHS = ['.git/hooks/pre-commit', '.git/hooks/commit-msg', '.git/hooks/post-commit']


def add_capture_option(parser):
    parser.add_argument('--capture', choices=('on', 'off'),
                        help='answer of the user to the capture question of the plan; without it the setup changes no capture and an existing setting stays')


def capture_plan(project: Path, answer: str | None) -> dict:
    """Return the capture state of the project, the answer of the user, or the question for the user."""
    ensure_no_symlink_ancestors(project, CAPTURE_CONFIG)
    present = None
    if (project / CAPTURE_CONFIG).exists():
        try:
            present = 'on' if json.loads((project / CAPTURE_CONFIG).read_bytes())['enabled'] is True else 'off'
        except (ValueError, KeyError, TypeError):
            present = 'not readable'
    if answer and answer != present:
        return {'state': answer, 'existing_setting': present} if present else {'state': answer}
    if present:
        return {'state': 'existing setting stays', 'existing_setting': present}
    return {'state': 'not asked',
            'question': 'Does this project record its events (corrections, failures, use of the knowledge) in its own folder _local/, on or off?',
            'command': 'python -B .engineering-skills/run.py scripts/eng_sk.py capture on'}


def program_check(runtime: Path, project: Path, *options: str) -> str | None:
    """Run harness/programs.py of a runtime. A failure gives a warning and keeps the setup."""
    script = runtime / 'harness/programs.py'
    try:
        return subprocess.run([sys.executable, '-B', str(script), str(project), *options],
                              capture_output=True, text=True, check=True, timeout=600).stdout
    except (OSError, subprocess.SubprocessError) as error:
        log_info(f'the check of the programs did not run: {error}')
        return None


def programs_plan(runtime: Path, project: Path) -> dict:
    """Name each absent program of pyproject.toml with its installation command, for the question to the user."""
    try:
        absent = json.loads(program_check(runtime, project, '--no-save') or '')
    except ValueError:
        return {'state': 'not checked', 'command': 'python -B .engineering-skills/run.py scripts/eng_sk.py programs'}
    return {'absent': absent, **({'question': 'Ask the user to install the absent programs. The setup installs none.'} if absent else {})}


def set_capture(project: Path, plan: dict) -> dict:
    """Store the answer of the user after the setup. A failure keeps the finished setup and names the command for a retry."""
    capture = dict(plan.get('capture') or {})
    answer = capture.get('state')
    if answer not in ('on', 'off'):
        return capture
    env = {key: value for key, value in os.environ.items() if not key.startswith('ENGINEERING_SKILLS_')}
    result = subprocess.run([sys.executable, '-B', str(project / '.engineering-skills/run.py'), 'scripts/eng_sk.py', 'capture', answer],
                            cwd=project, env=env, text=True, capture_output=True)
    if result.returncode:
        message = (result.stderr or result.stdout).strip()
        log_info(f'the setup is complete and the capture setting did not change: {message}')
        return {'state': 'failed', 'message': message, 'command': f'python -B .engineering-skills/run.py scripts/eng_sk.py capture {answer}'}
    return {'state': answer, 'reply': json.loads(result.stdout)}


def add_hook_option(parser):
    parser.add_argument('--commit-hook', choices=('on', 'off'),
                        help='answer of the user to the commit hook question of the plan; without it the setup changes no Git hook')


def hook_plan(project: Path, answer: str | None) -> dict:
    """Return the answer of the user, the present state of the commit hook, or the question for the user."""
    if answer:
        return {'state': answer}
    hook = project / '.git/hooks/pre-commit'
    if hook.is_file() and b'# engineering-skills commit hook ' in hook.read_bytes():
        return {'state': 'installed hook stays'}
    return {'state': 'not asked',
            'question': 'Does this project install a Git hook that takes each file that .gitignore names out of a commit and warns about the rest, on or off?',
            'command': 'python -B .engineering-skills/run.py harness/commit_service.py install-hook --repo .'}


def set_commit_hook(project: Path, plan: dict) -> dict:
    """Install or remove the commit hook after the setup. A failure keeps the finished setup and names the command for a retry."""
    hook = dict(plan.get('commit_hook') or {})
    answer = hook.get('state')
    if answer not in ('on', 'off'):
        return hook
    verb = 'install-hook' if answer == 'on' else 'remove-hook'
    env = {key: value for key, value in os.environ.items() if not key.startswith(('ENGINEERING_SKILLS_', 'GIT_'))}
    result = subprocess.run([sys.executable, '-B', str(project / '.engineering-skills/run.py'), 'harness/commit_service.py', verb, '--repo', str(project)],
                            cwd=project, env=env, text=True, capture_output=True)
    command = f'python -B .engineering-skills/run.py harness/commit_service.py {verb} --repo .'
    if result.returncode:
        message = (result.stderr or result.stdout).strip()
        log_info(f'the setup is complete and the commit hook did not change: {message}')
        return {'state': 'failed', 'message': message, 'command': command}
    reply = json.loads(result.stdout)
    for reason in reply['warnings']:
        log_info(f'the commit hook did not change: {reason}')
    return {'state': answer, 'reply': reply}


def installing(path: Path) -> Path:
    return path.with_name(path.name + '.installing')


def copy_skills(runtime: Path, project: Path, skills_rel: Path, selected: list[str]) -> None:
    """Copy each selected skill folder of the runtime into the skill directory of the client."""
    for name in selected:
        ensure_no_symlink_ancestors(project, skills_rel / name)
        dest = project / skills_rel / name
        if dest.exists() or dest.is_symlink():
            raise ValueError(f'skill collision; no copy made: {dest}')
        dest.parent.mkdir(parents=True, exist_ok=True)
        # The complete folder gets its name in one step, so a stop leaves no file with a part of its bytes there.
        copy_tree_checked(runtime / 'skills' / name, installing(dest))
        os.replace(installing(dest), dest)


def lock_entry(runtime: Path, runtime_rel: Path, name: str) -> dict:
    """Return the lockfile entry of one skill copy.

    source: the project-relative path of the runtime folder that holds the skill folder.
    tree_sha256: the tree_hash checksum of the skill folder.
    """
    return {'source': runtime_rel.as_posix(), 'sourceType': 'local',
            'tree_sha256': tree_hash(runtime / 'skills' / name)}


def read_skill_lock(path: Path) -> dict:
    data = json.loads(path.read_text())
    if not isinstance(data, dict) or data.get('version') != LOCK_VERSION or not isinstance(data.get('skills'), dict):
        raise ValueError(f'expected a skills-lock.json lockfile version {LOCK_VERSION}: {path}')
    return data


def json_bytes(value) -> bytes:
    return (json.dumps(value, indent=2) + '\n').encode()


def interrupted_setup(project: Path) -> dict | None:
    """Return the journal of a setup that stopped before its end, or None."""
    ensure_no_symlink_ancestors(project, JOURNAL)
    path = project / JOURNAL
    return json.loads(path.read_text()) if path.is_file() else None


def refuse_interrupted_setup(project: Path) -> None:
    journal = interrupted_setup(project)
    if journal:
        raise ValueError(f"the setup with plan ID {journal['plan_id']} stopped before its end. "
                         f'{HERE / "project_setup.py"} recover --project {project} restores the earlier files; '
                         f"apply with the same plan ID restores them and applies the plan again")


def file_digests(folder: Path) -> dict:
    return {path.relative_to(folder).as_posix(): sha_file(path) for path in sorted(folder.rglob('*')) if path.is_file()}


def remove_copy(project: Path, name: str, recorded: dict | None) -> list[dict]:
    """Delete each file of a copied folder that holds the copied bytes. Return each other file: it stays."""
    folder, kept = project / checked_relative(name), []
    ensure_no_symlink_ancestors(project, Path(name))
    if not folder.exists():
        return kept
    for path in sorted([folder, *folder.rglob('*')], reverse=True):  # The content of a folder comes before the folder.
        if path.is_dir() and not path.is_symlink():
            with contextlib.suppress(OSError):
                path.rmdir()  # A folder with other files stays.
            continue
        digest = (recorded or {}).get(path.relative_to(folder).as_posix())
        if digest and path.is_file() and not path.is_symlink() and sha_file(path) == digest:
            path.unlink()
            continue
        reason = ('the file changed after the stop of the setup' if digest else
                  'no record of the copied bytes exists' if recorded is None else 'the setup did not write this file')
        kept.append({'path': path.relative_to(project).as_posix(), 'reason': reason + '; it stays as it is'})
    return kept[::-1]


def roll_back(project: Path, journal: dict) -> list[dict]:
    """Restore the state before a setup from its journal. Return each file that holds later edits."""
    kept = []
    copied = journal.get('copied')
    if copied is None:  # The journal of an earlier adapter names the folders only. The stage holds the same files.
        staged = Path(journal['stage_dir']) / 'runtime'
        sources = {name: staged / 'skills' / Path(name).name for name in journal['skills']}
        if journal['runtime']:
            sources[journal['runtime']] = staged
        copied = {name: file_digests(folder) if folder.is_dir() else None for name, folder in sources.items()}
    for name, recorded in copied.items():
        kept += remove_copy(project, name, recorded)
        shutil.rmtree(installing(project / name), ignore_errors=True)
    for name, row in journal['files'].items():
        rel = checked_relative(name)
        ensure_no_symlink_ancestors(project, rel)
        path = project / rel
        temporary(path).unlink(missing_ok=True)
        old = None if row['before'] is None else base64.b64decode(row['before'])
        now = path.read_bytes() if path.is_file() else None
        if now == old:
            continue
        if now is not None and sha_bytes(now) != row['after_sha256']:
            try:
                # The user edited the instruction file after the stop: only the block goes away.
                before, after = managed_slice(now, journal['client'], journal['instruction'])
            except ValueError:
                before = after = None
            if name != journal['instruction_file'] or before is None:
                kept.append({'path': name, 'reason': 'the file changed after the stop of the setup; it stays as it is'})
                continue
            old = before + after or None
        if old is None:
            path.unlink(missing_ok=True)
        else:
            atomic_write(path, old)
    temporary(Path(journal['stage_dir']) / 'plan.json').unlink(missing_ok=True)
    (project / JOURNAL).unlink()
    for name in journal['folders']:
        with contextlib.suppress(OSError):
            (project / checked_relative(name)).rmdir()  # A folder with other files stays.
    return kept


def verify_compact_runtime(runtime, manifest=None):
    if manifest is None:
        manifest = json.loads((runtime / 'engineering-package.json').read_text())
    if 'route_sections' not in manifest and 'contracts/route-sections.json' not in manifest.get('files', ()):
        return
    from runpy import run_path

    # Load the verifier beside this trusted adapter, never from the runtime under review.
    verifier = HERE.parents[2] / 'scripts/package.py'
    if not verifier.is_file() or verifier.resolve() != verifier:
        raise ValueError('trusted route section verifier is unavailable')
    run_path(str(verifier))['verify_route_sections'](manifest, runtime)


def plan_stage(args) -> None:
    client = MAP['clients'].get(args.client)
    if not client:
        raise ValueError(f'unsupported setup client: {args.client}')
    project, stage_dir = Path(args.project).resolve(), Path(args.stage_dir).resolve()
    if not project.is_dir():
        raise ValueError('project directory must already exist')
    if project == stage_dir or project in stage_dir.parents or stage_dir in project.parents:
        raise ValueError('staging directory must be outside the project tree and not its ancestor')
    if stage_dir.exists():
        raise ValueError('staging directory already exists')
    runtime = Path(args.runtime).resolve()
    manifest = json.loads((runtime / 'engineering-package.json').read_text())
    version_key(manifest.get('version'))
    known = available_skills(runtime)
    commands = command_skill_names(runtime, manifest)
    choice = getattr(args, 'command_skills', None)
    if args.client != 'codex-cli' and (choice or (set(args.skill or ()) & commands)):
        raise ValueError('desktop command skills use the Codex project layout')
    selected = list(args.skill) if args.skill is not None else sorted(known - commands)
    if choice is False and set(selected) & commands:
        raise ValueError('explicit command skill selection conflicts with --no-command-skills')
    if args.client == 'codex-cli' and (choice is True or (choice is None and args.skill is None)):
        selected.extend(sorted(commands - set(selected)))
    if len(selected) != len(set(selected)) or set(selected) - known:
        raise ValueError('unknown or repeated selected skill')
    _, files = read_manifest(runtime)
    verify_compact_runtime(runtime, manifest)
    runtime_sha = digest_files(runtime, files)
    runtime_rel = Path('.engineering-skills') / 'runtime' / f"{manifest['version']}-{runtime_sha[:12]}"
    binding = project / '.engineering-skills' / 'binding.json'
    ensure_no_symlink_ancestors(project, Path('.engineering-skills/binding.json'))
    existing = None
    if binding.exists():
        try:
            existing = json.loads(binding.read_text())
        except Exception as e:
            raise ValueError(f'existing runtime binding is invalid: {e}')
    instruction_rel = checked_relative(client['instruction_file'])
    skills_dir_rel = checked_relative(client['skills_dir'])
    lock_path = project / 'skills-lock.json'
    ensure_no_symlink_ancestors(project, Path('skills-lock.json'))
    if lock_path.exists() and not lock_path.is_file():
        raise ValueError('skills-lock.json is not a regular file')
    skill_lock = read_skill_lock(lock_path) if lock_path.is_file() else {'version': LOCK_VERSION, 'skills': {}}
    conflicts = command_collisions(project, commands & set(selected), skill_lock)
    conflicting_names = {row['name'] for row in conflicts}
    selected = [name for name in selected if name not in conflicting_names]
    reg_path = project / '.engineering-skills' / 'registry.json'
    ensure_no_symlink_ancestors(project, Path('.engineering-skills/registry.json'))
    registry_hash = sha_file(reg_path) if reg_path.is_file() else None
    if reg_path.exists() and registry_hash is None:
        raise ValueError('registry path is not a regular file')
    registry = json.loads(reg_path.read_text()) if registry_hash else {'schema': 1, 'clients': {}}
    if args.client in registry.get('clients', {}):
        raise ValueError(f'client already registered: {args.client}. {HERE / "project_upgrade.py"} stage prepares the update of an installed project')
    shared_target = [name for name, item in registry.get('clients', {}).items()
                     if item.get('skills_dir') == client['skills_dir']]
    if shared_target:
        raise ValueError('another registered client shares this project skill directory: ' + ','.join(shared_target))
    for rel in (instruction_rel, skills_dir_rel, runtime_rel, Path('.engineering-skills/binding.json'), Path('.engineering-skills/run.py')):
        ensure_no_symlink_ancestors(project, rel)
    instruction_path = project / instruction_rel
    if instruction_path.exists() and not instruction_path.is_file():
        raise ValueError(f'instruction path is not a regular file: {instruction_path}')
    old_instruction_hash = sha_file(instruction_path) if instruction_path.exists() else None
    old_instruction = instruction_path.read_text() if instruction_path.exists() else ''
    begin, _ = marker(args.client)
    if begin in old_instruction:
        raise ValueError('existing managed block needs review before install')
    adopt = getattr(args, 'adopt_installed', False)
    adopted = {}
    new_skills = []
    other_skill_dirs = {checked_relative(c['skills_dir']) for c in MAP['clients'].values()} - {skills_dir_rel}
    for name in selected:
        rel = skills_dir_rel / name
        ensure_no_symlink_ancestors(project, rel)
        installed = project / rel
        if not installed.exists():
            new_skills.append(name)
            continue
        if not adopt or not installed.is_dir():
            raise ValueError(f'skill collision; no writes staged: {installed}')
        digest = tree_hash(installed)
        if digest != tree_hash(runtime / 'skills' / name):
            raise ValueError(f'cannot adopt skill with different installed bytes: {installed}')
        if any((project / directory / name).exists() for directory in other_skill_dirs):
            raise ValueError(f'cannot adopt shared lock entry for a skill in another client directory: {name}')
        adopted[name] = digest
    if adopt and not adopted:
        raise ValueError('no matching installed skills to adopt')
    target_paths = [skills_dir_rel / name for name in new_skills]
    runtime_path = project / runtime_rel
    if runtime_path.exists() and tree_hash(runtime_path) != runtime_sha:
        raise ValueError(f'versioned runtime path exists with different bytes: {runtime_path}')
    if existing is not None:
        if (existing.get('package_version') != manifest['version']
                or existing.get('runtime_path') != runtime_rel.as_posix()):
            raise ValueError('existing runtime binding differs; stage a separate versioned runtime')
        if existing.get('code_binding_version') != 1:
            raise ValueError('legacy binding requires a separately reviewed transition')
    helper = project / '.engineering-skills' / 'run.py'
    helper_sha = sha_file(HERE / 'run.py')
    if helper.exists() and not helper.is_file():
        raise ValueError('existing runtime helper is not a regular file')
    if helper.is_file() and sha_file(helper) != helper_sha:
        log_info('runtime helper differs from the current version; apply installs the current runtime helper')
    stage_dir.mkdir(parents=True)
    stage_runtime(runtime, files, stage_dir / 'runtime')
    adopted_entries = {name: lock_entry(runtime, runtime_rel, name) for name in adopted}
    plan = {
        'status': 'STAGED', 'client': args.client,
        'client_label': client['label'], 'project': str(project), 'stage_dir': str(stage_dir),
        'runtime_source': str(runtime), 'runtime_relative': runtime_rel.as_posix(),
        'runtime_tree_sha256': runtime_sha, 'package_version': manifest['version'],
        'code_binding_version': 1, 'selected_skills': selected,
        'command_skills': sorted(commands & set(selected)), 'command_skill_conflicts': conflicts,
        'skills_dir': skills_dir_rel.as_posix(), 'instruction_file': instruction_rel.as_posix(),
        'existing_instruction_sha256': old_instruction_hash,
        'existing_registry_sha256': registry_hash,
        'existing_binding_sha256': sha_file(binding) if binding.is_file() else None,
        'existing_helper_sha256': sha_file(helper) if helper.is_file() else None,
        'staged_helper_sha256': helper_sha,
        'existing_lock_sha256': sha_file(lock_path) if lock_path.is_file() else None,
        'adopted_skill_hashes': adopted, 'adopted_lock_entries': adopted_entries,
        'adopted_paths': [(skills_dir_rel / name).as_posix() for name in adopted],
        'planned_paths': [runtime_rel.as_posix(), '.engineering-skills/binding.json', '.engineering-skills/run.py', '.engineering-skills/registry.json', instruction_rel.as_posix(), 'skills-lock.json'] + [p.as_posix() for p in target_paths],
        'scope': 'project', 'telemetry': 'disabled', 'activation_note': 'Reopen or refresh the selected client; file installation alone does not prove skill activation.'
    }
    plan['project_graph'] = {
        'offered': 'all eligible tracked files', 'decision': 'eng_sk decide',
        'action': 'project_graph_scope', 'selection': ['.'], 'owner_confirmation': 'separate',
        'preserves_existing_policy': True, 'refresh': 'manual',
    }
    plan['capture'] = capture_plan(project, getattr(args, 'capture', None))
    plan['programs'] = programs_plan(runtime, project)
    if plan['capture']['state'] == 'on':
        plan['planned_paths'] += CAPTURE_PATHS
    elif plan['capture']['state'] == 'off':
        plan['planned_paths'].append(CAPTURE_CONFIG.as_posix())
    plan['commit_hook'] = hook_plan(project, getattr(args, 'commit_hook', None))
    if plan['commit_hook']['state'] == 'on':
        plan['planned_paths'] += HOOK_PATHS
    plan['plan_id'] = sha_bytes(json.dumps(plan, sort_keys=True, separators=(',', ':')).encode())[:24]
    atomic_write(stage_dir / 'plan.json', (json.dumps(plan, indent=2) + '\n').encode())
    shutil.copy2(HERE / 'run.py', stage_dir / 'run.py')
    print(json.dumps(plan, indent=2))

def apply_stage(args) -> int:
    stage = Path(args.stage_dir).resolve()
    plan_path = stage / 'plan.json'
    plan = json.loads(plan_path.read_text())
    project = Path(plan['project'])
    if stage == project or stage in project.parents or project in stage.parents:
        raise ValueError('staging directory must be outside the project tree and not its ancestor')
    claimed_id = plan.get('plan_id')
    unsigned_plan = dict(plan); unsigned_plan.pop('plan_id', None)
    expected_id = sha_bytes(json.dumps(unsigned_plan, sort_keys=True, separators=(',', ':')).encode())[:24]
    if claimed_id != expected_id:
        raise ValueError('staged plan changed after review')
    client = MAP['clients'][plan['client']]
    if args.approval != plan['plan_id']:
        raise ValueError('approval token does not match staged plan')
    if plan['status'] != 'STAGED':
        raise ValueError('plan is no longer staged')
    source, runtime = stage / 'runtime', project / plan['runtime_relative']
    if tree_hash(source) != plan['runtime_tree_sha256']:
        raise ValueError('staged runtime digest changed')
    verify_compact_runtime(source)
    if plan.get('code_binding_version') != 1:
        raise ValueError('stage a code-only install with this adapter')
    instruction_rel = checked_relative(plan['instruction_file'])
    skills_rel = checked_relative(plan['skills_dir'])
    registry_rel = Path('.engineering-skills/registry.json')
    binding_rel = Path('.engineering-skills/binding.json')
    helper_rel = Path('.engineering-skills/run.py')
    for rel in (instruction_rel, skills_rel, Path(plan['runtime_relative']), registry_rel, binding_rel, helper_rel, Path('skills-lock.json')):
        ensure_no_symlink_ancestors(project, rel)
    temporary(project / JOURNAL).unlink(missing_ok=True)
    instruction = project / instruction_rel
    got_instr = sha_file(instruction) if instruction.is_file() else None
    if got_instr != plan['existing_instruction_sha256']:
        raise ValueError('instruction file changed since plan; no writes made')
    reg = project / registry_rel
    got_reg = sha_file(reg) if reg.is_file() else None
    if got_reg != plan['existing_registry_sha256']:
        raise ValueError('project registry changed since plan; no writes made')
    lock = project / 'skills-lock.json'
    got_lock = sha_file(lock) if lock.is_file() else None
    if got_lock != plan['existing_lock_sha256']:
        raise ValueError('skills-lock.json changed since plan; no writes made')
    lock_data = read_skill_lock(lock) if lock.is_file() else {'version': LOCK_VERSION, 'skills': {}}
    new_conflicts = command_collisions(project, plan.get('command_skills', []), lock_data)
    if new_conflicts:
        raise ValueError(f"command skill appeared since plan: {new_conflicts[0]['name']}")
    adopted = plan.get('adopted_skill_hashes', {})
    new_skills = [name for name in plan['selected_skills'] if name not in adopted]
    for name in plan['selected_skills']:
        ensure_no_symlink_ancestors(project, skills_rel / name)
        dest = project / skills_rel / name
        if name in adopted:
            if not dest.is_dir() or tree_hash(dest) != adopted[name] or adopted[name] != tree_hash(source / 'skills' / name):
                raise ValueError(f'adopted skill changed since plan; no writes made: {dest}')
            other_skill_dirs = {checked_relative(c['skills_dir']) for c in MAP['clients'].values()} - {skills_rel}
            if any((project / directory / name).exists() for directory in other_skill_dirs):
                raise ValueError(f'adopted skill now shares a lock entry with another client: {name}')
        elif dest.exists() or installing(dest).exists():
            present = dest if dest.exists() else installing(dest)
            raise ValueError(f'skill path changed since plan; no writes made: {present}')
    if runtime.exists() and tree_hash(runtime) != plan['runtime_tree_sha256']:
        raise ValueError('versioned runtime path collision; no writes made')
    binding_path, helper_path = project / binding_rel, project / helper_rel
    for path, expected in ((binding_path, plan['existing_binding_sha256']),
                           (helper_path, plan['existing_helper_sha256'])):
        if path.exists() and not path.is_file():
            raise ValueError(f'managed path is not a regular file: {path}')
        if (sha_file(path) if path.is_file() else None) != expected:
            raise ValueError(f'managed file changed since plan: {path}')
    if (stage / 'run.py').is_symlink() or sha_file(stage / 'run.py') != plan['staged_helper_sha256']:
        raise ValueError('staged runtime helper changed')
    # Each new file content is known before the first write, so the journal can name it.
    instruction_before = instruction.read_bytes() if instruction.is_file() else b''
    instruction_data, instruction_suffix = merged_instruction(instruction_before, plan['client'])
    entries = {name: lock_entry(source, Path(plan['runtime_relative']), name) for name in new_skills}
    lock_data['skills'].update(entries | plan['adopted_lock_entries'])
    binding = json.loads(binding_path.read_text()) if binding_path.exists() else {
        'package_version': plan['package_version'], 'runtime_path': plan['runtime_relative'],
        'code_binding_version': 1, 'installed_at': utc_now(), 'scope': 'project', 'clients': []
    }
    if binding.get('package_version') != plan['package_version']:
        raise ValueError('existing binding changed during apply')
    registry = json.loads(reg.read_text()) if reg.exists() else {'schema': 1, 'clients': {}}
    managed = {'managed_instruction_suffix_bytes': len(instruction_suffix),
               'managed_instruction_suffix_sha256': sha_bytes(instruction_suffix)}
    registry['clients'][plan['client']] = {
        'label': plan['client_label'],
        'skills_dir': plan['skills_dir'], 'instruction_file': plan['instruction_file'],
        'selected_skills': plan['selected_skills'], 'command_skills': plan.get('command_skills', []),
        'package_version': plan['package_version'],
        'runtime_tree_sha256': plan['runtime_tree_sha256'],
        'prior_instruction_present': plan['existing_instruction_sha256'] is not None,
        'prior_instruction_bytes': len(instruction_before),
        'prior_instruction_sha256': plan['existing_instruction_sha256'],
        **managed
    }
    binding['runtime_helper_sha256'] = plan['staged_helper_sha256']
    _, files = read_manifest(source)
    binding['code_sha256'] = code_digests(source, files)
    binding['clients'] = sorted(registry['clients'])
    binding['selected_skills'] = sorted({s for item in registry['clients'].values() for s in item['selected_skills']})
    # A project installed with another runtime helper gets the current runtime helper.
    helper_replaced = helper_path.is_file() and sha_file(helper_path) != plan['staged_helper_sha256']
    writes = {instruction: instruction_data, lock: json_bytes(lock_data), reg: json_bytes(registry),
              binding_path: json_bytes(binding), helper_path: (stage / 'run.py').read_bytes()}
    created_runtime = not runtime.exists()
    skill_paths = [skills_rel / name for name in new_skills]
    folders = {parent for rel in [runtime.relative_to(project), *skill_paths, *(p.relative_to(project) for p in writes)]
               for parent in rel.parents if not (project / parent).exists()}
    journal = {
        'plan_id': plan['plan_id'], 'client': plan['client'], 'stage_dir': str(stage),
        'instruction_file': plan['instruction_file'], 'instruction': managed,
        'files': {path.relative_to(project).as_posix(): {
            'before': base64.b64encode(path.read_bytes()).decode() if path.is_file() else None,
            'after_sha256': sha_bytes(data)} for path, data in writes.items()},
        'skills': [rel.as_posix() for rel in skill_paths],
        'copied': {rel.as_posix(): file_digests(source / 'skills' / rel.name) for rel in skill_paths}
                  | ({plan['runtime_relative']: file_digests(source)} if created_runtime else {}),
        'runtime': plan['runtime_relative'] if created_runtime else None,
        'folders': [rel.as_posix() for rel in sorted(folders, key=lambda rel: len(rel.parts), reverse=True)]}
    atomic_write(project / JOURNAL, json_bytes(journal))
    try:
        if created_runtime:
            runtime.parent.mkdir(parents=True, exist_ok=True)
            temp = installing(runtime)
            if temp.is_symlink() or temp.is_file():
                raise ValueError(f'runtime temporary collision: {temp}')
            if temp.exists():
                shutil.rmtree(temp)  # A setup without a journal stopped during its copy.
            copy_tree_checked(source, temp)
            os.replace(temp, runtime)
        copy_skills(runtime, project, skills_rel, new_skills)
        for name in plan['selected_skills']:
            dest = project / skills_rel / name
            if not dest.is_dir() or dest.is_symlink() or tree_hash(dest) != tree_hash(runtime / 'skills' / name):
                raise RuntimeError(f'installed skill failed exact tree verification: {dest}')
        for path, data in writes.items():
            if not path.is_file() or path.read_bytes() != data:
                atomic_write(path, data)
        plan['status'] = 'APPLIED'
        plan['installed_paths'] = plan['planned_paths']
        plan['managed_skill_paths'] = [str(skills_rel / name) for name in plan['selected_skills']]
        atomic_write(plan_path, json_bytes(plan))
        (project / JOURNAL).unlink()
    except Exception:
        # Remove only newly created package copies; restore every pre-existing managed file byte-for-byte.
        report_kept(roll_back(project, journal))
        raise
    if helper_replaced:
        log_info('runtime helper replaced with the current version')
    return report_applied(project, plan, getattr(args, 'data_project', None), getattr(args, 'postgresql', False), getattr(args, 'postgresql_seconds', None))

def report_applied(project: Path, plan: dict, data_project=None, install_driver=False, seconds=None) -> int:
    """Print the result, and return the exit code. data_project is the project of the owner when project is the preparation folder of an update.

    A failed installation of the PostgreSQL driver keeps the finished setup and gives the exit code 2."""
    data = data_root_state(Path(data_project or project), project / plan['runtime_relative'])
    capture, commit_hook = set_capture(project, plan), set_commit_hook(project, plan)
    if not data_project:
        program_check(project / plan['runtime_relative'], project)
    driver = {} if data_project else driver_report(Path(plan['runtime_source']), install_driver, seconds)
    print(json.dumps({'status': 'APPLIED', 'client': plan['client'], 'scope': 'project', 'runtime': plan['runtime_relative'], 'skills': plan['selected_skills'], 'command_skills': plan.get('command_skills', []),
                      'command_skill_conflicts': plan.get('command_skill_conflicts', []),
                      'instruction': plan['instruction_file'], 'activation': plan['activation_note'], 'data': data, 'capture': capture,
                      'commit_hook': commit_hook,
                      **({} if data_project else {'postgresql': driver})}, indent=2))
    log_info(data['message'])
    if driver.get('fault'):
        log_info(f"the project setup is complete, and the PostgreSQL driver is not installed: {driver['fault']}")
        return 2
    return 0

def apply_or_resume(args) -> int:
    """Apply a plan. After a stop in the middle of the same plan, restore the earlier files first."""
    plan = json.loads((Path(args.stage_dir) / 'plan.json').read_text())
    project = Path(plan['project'])
    journal = interrupted_setup(project)
    if journal and journal['plan_id'] != plan.get('plan_id'):
        refuse_interrupted_setup(project)
    if journal and args.approval != journal['plan_id']:
        raise ValueError('approval token does not match staged plan')
    if journal and plan['status'] == 'APPLIED':
        # The stop came after the last managed write.
        (project / JOURNAL).unlink()
        return report_applied(project, plan, getattr(args, 'data_project', None), getattr(args, 'postgresql', False), getattr(args, 'postgresql_seconds', None))
    if journal:
        report_recovery(project, journal, roll_back(project, journal))
    return apply_stage(args)

def report_kept(kept: list[dict]) -> None:
    for row in kept:
        log_info(f"{row['path']}: {row['reason']}")

def report_recovery(project: Path, journal: dict, kept: list[dict]) -> None:
    log_info(f"the setup with plan ID {journal['plan_id']} had stopped; the earlier files of {project} are back")
    report_kept(kept)

def recover(args) -> None:
    project = Path(args.project).resolve()
    journal = interrupted_setup(project)
    if not journal:
        temporary(project / JOURNAL).unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            (project / JOURNAL).parent.rmdir()  # A stop before the first managed write leaves an empty folder.
        print(json.dumps({'status': 'UNCHANGED', 'project': str(project), 'message': 'No interrupted setup exists in this project.'}, indent=2))
        return
    kept = roll_back(project, journal)
    print(json.dumps({'status': 'ROLLED_BACK', 'project': str(project), 'plan_id': journal['plan_id'],
                      'client': journal['client'], 'kept': kept}, indent=2))
    report_recovery(project, journal, kept)

def preview_disable(args) -> None:
    project, stage = Path(args.project).resolve(), Path(args.stage_dir).resolve()
    if project == stage or project in stage.parents or stage in project.parents:
        raise ValueError('staging directory must be outside the project tree and not its ancestor')
    registry_path = project / '.engineering-skills/registry.json'
    ensure_no_symlink_ancestors(project, Path('.engineering-skills/registry.json'))
    if registry_path.is_symlink() or not registry_path.is_file():
        raise ValueError('project registry is missing or unsafe')
    registry = json.loads(registry_path.read_text())
    entry = registry.get('clients', {}).get(args.client)
    if not entry:
        raise ValueError(f'client not registered in this project: {args.client}')
    config = MAP['clients'][args.client]
    same_dir = [k for k,v in registry['clients'].items() if k != args.client and v['skills_dir'] == entry['skills_dir']]
    if same_dir:
        raise ValueError('cannot disable one client while another registered client shares its skill directory: ' + ','.join(same_dir))
    binding_rel = Path('.engineering-skills/binding.json')
    ensure_no_symlink_ancestors(project, binding_rel)
    binding_path = project / binding_rel
    if binding_path.is_symlink() or not binding_path.is_file():
        raise ValueError('runtime binding is missing or unsafe')
    runtime_rel = checked_relative(json.loads(binding_path.read_text())['runtime_path'])
    runtime = project / runtime_rel
    ensure_no_symlink_ancestors(project, runtime_rel)
    removable, preserve = [], []
    skills_dir = project / checked_relative(entry['skills_dir'])
    for name in entry['selected_skills']:
        dest, canonical = skills_dir / name, runtime / 'skills' / name
        ensure_no_symlink_ancestors(project, checked_relative(Path(entry['skills_dir']).as_posix() + '/' + name))
        if dest.is_symlink() or not dest.is_dir() or tree_hash(dest) != tree_hash(canonical):
            preserve.append({'path': dest.relative_to(project).as_posix(), 'reason': 'missing, symlinked, or owner-modified; preserve'})
        else:
            removable.append({'name': name, 'tree_sha256': tree_hash(dest)})
    inst_rel = checked_relative(entry['instruction_file']); inst_path = project / inst_rel
    ensure_no_symlink_ancestors(project, inst_rel)
    if inst_path.exists() and not inst_path.is_file():
        raise ValueError('instruction path is not a regular file')
    suffix_len = entry.get('managed_instruction_suffix_bytes')
    if not isinstance(suffix_len, int):
        raise ValueError('registry lacks byte-preserving instruction metadata; no disable plan created')
    instruction_kept = None
    try:
        if not inst_path.is_file():
            raise ValueError('the file is absent')
        managed_slice(inst_path.read_bytes(), args.client, entry)
    except ValueError as error:
        instruction_kept = f'{inst_rel}: {error}. The disable leaves this file as it is and removes the other managed files.'
    if stage.exists():
        raise ValueError('disable staging directory already exists')
    stage.mkdir(parents=True)
    plan = {'status': 'STAGED_DISABLE', 'client': args.client,
        'project': str(project),
        'skills_dir': entry['skills_dir'], 'instruction_file': entry['instruction_file'],
        'removable_skills': removable, 'preserve': preserve,
        'registry_sha256': sha_file(registry_path), 'instruction_sha256': sha_file(inst_path) if inst_path.is_file() else None,
        'binding_sha256': sha_file(project/'.engineering-skills/binding.json'),
        'lock_sha256': sha_file(project/'skills-lock.json') if (project/'skills-lock.json').is_file() else None,
        'instruction_kept': instruction_kept,
        'prior_instruction_present': entry.get('prior_instruction_present'),
        'managed_instruction_suffix_bytes': suffix_len,
        'managed_instruction_suffix_sha256': entry.get('managed_instruction_suffix_sha256'),
        'removable_skills': removable,
        'runtime_path': runtime_rel.as_posix(), 'scope': 'project',
        'planned_remove_paths': [str((Path(entry['skills_dir'])/row['name'])) for row in removable] + ([] if instruction_kept else [inst_rel.as_posix()]),
        'runtime_retained': True}
    plan['plan_id'] = sha_bytes(json.dumps(plan, sort_keys=True, separators=(',', ':')).encode())[:24]
    atomic_write(stage/'plan.json', (json.dumps(plan, indent=2)+'\n').encode())
    print(json.dumps(plan, indent=2))
    if instruction_kept:
        log_info(instruction_kept)

def apply_disable(args) -> None:
    stage=Path(args.stage_dir).resolve(); plan_path=stage/'plan.json'; plan=json.loads(plan_path.read_text())
    project=Path(plan['project']); reg_rel=Path('.engineering-skills/registry.json'); reg_path=project/reg_rel
    if stage == project or stage in project.parents or project in stage.parents:
        raise ValueError('staging directory must be outside the project tree and not its ancestor')
    claimed_id=plan.get('plan_id'); unsigned_plan=dict(plan); unsigned_plan.pop('plan_id',None)
    expected_id=sha_bytes(json.dumps(unsigned_plan,sort_keys=True,separators=(',',':')).encode())[:24]
    if claimed_id != expected_id:
        raise ValueError('disable plan changed after review')
    binding_rel=Path('.engineering-skills/binding.json'); lock_rel=Path('skills-lock.json')
    for rel in (reg_rel, binding_rel, lock_rel, checked_relative(plan['instruction_file']),
                checked_relative(plan['skills_dir']), checked_relative(plan['runtime_path'])):
        ensure_no_symlink_ancestors(project, rel)
    if reg_path.is_symlink() or not reg_path.is_file():
        raise ValueError('project registry is missing or unsafe')
    if args.approval != plan['plan_id'] or plan['status'] != 'STAGED_DISABLE':
        raise ValueError('disable approval token or plan state is invalid')
    if sha_file(reg_path) != plan['registry_sha256']:
        raise ValueError('registry changed since disable preview; no writes made')
    instruction=project/checked_relative(plan['instruction_file'])
    current_instr_hash=sha_file(instruction) if instruction.is_file() else None
    if current_instr_hash != plan['instruction_sha256']:
        raise ValueError('instruction file changed since disable preview; no writes made')
    binding_path=project/binding_rel
    if binding_path.is_symlink():
        raise ValueError('runtime binding is unsafe')
    if not binding_path.is_file() or sha_file(binding_path) != plan['binding_sha256']:
        raise ValueError('runtime binding changed since disable preview; no writes made')
    lock_path=project/lock_rel
    if lock_path.is_symlink():
        raise ValueError('skills-lock.json is unsafe')
    got_lock=sha_file(lock_path) if lock_path.is_file() else None
    if got_lock != plan['lock_sha256']:
        raise ValueError('skills-lock.json changed since disable preview; no writes made')
    skills_dir=project/checked_relative(plan['skills_dir'])
    runtime=project/checked_relative(plan['runtime_path'])
    for row in plan['removable_skills']:
        dest=skills_dir/row['name']
        ensure_no_symlink_ancestors(project, checked_relative(Path(plan['skills_dir']).as_posix() + '/' + row['name']))
        if dest.is_symlink() or not dest.is_dir() or tree_hash(dest)!=row['tree_sha256'] or tree_hash(dest)!=tree_hash(runtime/'skills'/row['name']):
            raise ValueError(f'skill changed since preview: {dest}')
    old_lock=lock_path.read_bytes() if lock_path.is_file() else None
    old_registry=reg_path.read_bytes(); old_instruction=instruction.read_bytes() if instruction.is_file() else None
    old_binding=binding_path.read_bytes()
    new_instruction=old_instruction
    # A plan of an earlier adapter has no key instruction_kept: that adapter staged only an unchanged block.
    if not plan.get('instruction_kept'):
        before,after=managed_slice(old_instruction or b'',plan['client'],plan)
        new_instruction=before+after
        if not new_instruction and not plan['prior_instruction_present']:
            new_instruction=None
    try:
        for row in plan['removable_skills']:
            shutil.rmtree(skills_dir/row['name'])
        # The lockfile keeps the entries of the removed skills. Each entry names the
        # retained runtime folder, so a new setup can copy the same skill folder again.
        if new_instruction is None: instruction.unlink(missing_ok=True)
        elif new_instruction != old_instruction: atomic_write(instruction,new_instruction)
        reg=json.loads(reg_path.read_text());reg['clients'].pop(plan['client'])
        atomic_write(reg_path,(json.dumps(reg,indent=2)+'\n').encode())
        binding=json.loads(binding_path.read_text())
        binding['clients']=sorted(reg['clients'])
        binding['selected_skills']=sorted({s for item in reg['clients'].values() for s in item['selected_skills']})
        atomic_write(binding_path,(json.dumps(binding,indent=2)+'\n').encode())
        plan['status']='DISABLED'; atomic_write(plan_path,(json.dumps(plan,indent=2)+'\n').encode())
        print(json.dumps({'status':'DISABLED','client':plan['client'],'runtime_retained':True,'preserved':plan['preserve'],'instruction_kept':plan.get('instruction_kept')},indent=2))
    except Exception:
        if old_lock is None: lock_path.unlink(missing_ok=True)
        else: atomic_write(lock_path,old_lock)
        # A removal that stopped partway leaves a part of the skill folder. The copy
        # writes each missing file into the remaining folder. The checksum then
        # confirms that the folder equals the runtime folder again.
        restore_errors=[]
        for row in plan['removable_skills']:
            dest=skills_dir/row['name']
            source=runtime/'skills'/row['name']
            if dest.is_symlink(): continue
            try:
                if not dest.exists() or tree_hash(dest) != tree_hash(source):
                    shutil.copytree(source,dest,dirs_exist_ok=True)
                if tree_hash(dest) != tree_hash(source):
                    restore_errors.append(f'{dest}: checksum differs after restore')
            except Exception as error:
                restore_errors.append(f'{dest}: {error}')
        atomic_write(reg_path,old_registry)
        atomic_write(binding_path,old_binding)
        if old_instruction is None: instruction.unlink(missing_ok=True)
        else: atomic_write(instruction,old_instruction)
        if restore_errors:
            raise RuntimeError('rollback did not restore skill folders: ' + '; '.join(restore_errors))
        raise

def main() -> int:
    parser=argparse.ArgumentParser(); sub=parser.add_subparsers(dest='cmd',required=True)
    p=sub.add_parser('stage');p.add_argument('--client',choices=sorted(MAP['clients']),required=True);p.add_argument('--project',required=True);p.add_argument('--stage-dir',required=True);p.add_argument('--runtime',default=str(RUNTIME_DEFAULT));p.add_argument('--skill',action='append');p.add_argument('--adopt-installed',action='store_true',help='Adopt exact existing skill copies and rebind their lock entries');p.set_defaults(fn=plan_stage);add_command_skill_options(p);add_capture_option(p);add_hook_option(p)
    p=sub.add_parser('apply');p.add_argument('--stage-dir',required=True);p.add_argument('--approval',required=True);add_driver_options(p);p.set_defaults(fn=apply_or_resume)
    p=sub.add_parser('stage-disable');p.add_argument('--project',required=True);p.add_argument('--client',choices=sorted(MAP['clients']),required=True);p.add_argument('--stage-dir',required=True);p.set_defaults(fn=preview_disable)
    p=sub.add_parser('apply-disable');p.add_argument('--stage-dir',required=True);p.add_argument('--approval',required=True);p.set_defaults(fn=apply_disable)
    p=sub.add_parser('recover',help='Restore the files of a project after a setup that stopped before its end');p.add_argument('--project',required=True);p.set_defaults(fn=recover)
    args=parser.parse_args()
    try:
        if args.cmd in ('apply', 'apply-disable', 'recover'):
            project = Path(args.project).resolve() if args.cmd == 'recover' else Path(json.loads((Path(args.stage_dir) / 'plan.json').read_text())['project'])
            descriptor = os.open(project, os.O_RDONLY)
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                journal = Path('.engineering-skills/update-journal.json')
                ensure_no_symlink_ancestors(project, journal)
                if (project / journal).exists():
                    raise ValueError('recover the interrupted project update first')
                if args.cmd == 'apply-disable':
                    refuse_interrupted_setup(project)
                code = args.fn(args)
            finally:
                os.close(descriptor)
        else:
            refuse_interrupted_setup(Path(args.project).resolve())
            code = args.fn(args)
    except Exception as e: print(f'project setup failed: {e}',file=sys.stderr); return 2
    return code or 0

if __name__ == '__main__': raise SystemExit(main())
