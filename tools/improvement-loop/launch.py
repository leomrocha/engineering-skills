"""Run one authorized improvement round. See kb/IMPROVEMENT-LOOP.md."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import stat
import tempfile

from launcher_dispatch import Context, DispatchError, Waiting


TOOLS = Path('tools/improvement-loop')
WORK = Path('tmp/improvement-loop')
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'kb'))


def git(*args):
    return subprocess.run(['git', *args], check=True, cwd=ROOT, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.strip()


def inside(path, prefix=None):
    candidate = Path(path)
    if candidate.is_absolute() or '..' in candidate.parts or not candidate.parts:
        raise ValueError(f'invalid repository path: {path}')
    if prefix is not None and not candidate.is_relative_to(prefix):
        raise ValueError(f'{path} lies outside {prefix}')
    target = ROOT / candidate
    if target.resolve() != target:
        raise ValueError(f'path crosses a symbolic link: {path}')
    return target


def read_json(path):
    if path.is_symlink():
        raise ValueError(f'symbolic link: {path}')
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 64 * 1024 * 1024:
        raise ValueError(f'invalid JSON file: {path}')
    return json.loads(path.read_text(encoding='utf-8'))


def save(path, record):
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as stream:
        json.dump(record, stream, indent=2)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(stream.name, path)
    descriptor = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def check_root():
    if Path.cwd().resolve() != ROOT or Path(git('rev-parse', '--show-toplevel')).resolve() != ROOT:
        raise ValueError('run from the repository worktree root')
    git('ls-files', '--error-unmatch', str(TOOLS / 'workflow.js'), str(TOOLS / 'targets.json'))
    git('check-ignore', '--quiet', str(WORK / 'dispatch/round-1-L1/run.json'))


def preflight():
    import settings

    errors, missing_held_out, missing_probes = [], [], []
    config = read_json(inside(TOOLS / 'targets.json'))
    entries = {entry['name']: entry for entry in config['kbs']}
    if settings.path('IMPROVEMENT_LOOP_WORK', str(WORK)) != ROOT / WORK:
        errors.append(f'the Python launcher currently requires work directory {WORK}')
    if settings.flag('APPLY_CHANGES'):
        errors.append('APPLY_CHANGES enables direct iteration changes; the round requires reviewed proposals')
    config_path = settings.path('IMPROVEMENT_LOOP_RUN_CONFIG', str(TOOLS / 'run-config.json'))
    inside(config_path.relative_to(ROOT))
    if not config_path.is_file():
        errors.append(f'missing run configuration: {config_path}')
    if os.environ.get('AGENT_COMMAND') or settings.read_env().get('AGENT_COMMAND'):
        errors.append('an external AGENT_COMMAND is configured; the file dispatch uses the current Work runner')
    held = settings.path('IMPROVEMENT_LOOP_HELD_OUT', '_local/held-out')
    if not held.is_relative_to(ROOT):
        raise ValueError('held-out folder lies outside this worktree')
    git('check-ignore', '--quiet', str(held.relative_to(ROOT) / '.custody-check'))
    for entry in config['kbs']:
        name = entry['name']
        if not re.fullmatch(r'[a-z0-9][a-z0-9-]*', name):
            raise ValueError('invalid knowledge base name')
        kb = inside(entry['kb'], 'kb')
        db = inside(entry['db'], entry['kb'])
        out = inside(entry['build_out'], 'tmp')
        inside(entry['loop_dir'], WORK)
        inside(entry['files_dir'], '_local')
        if entry.get('staging'):
            inside(entry['staging'], entry['kb'])
        for path in (kb / 'kb.json', kb / 'checks.json', db, kb / 'sources.jsonl', out / 'build-state.json'):
            if not inside(path.relative_to(ROOT)).is_file():
                errors.append(f'missing {path.relative_to(ROOT)}')
        register = kb / 'sources.jsonl'
        if register.is_file():
            available = False
            for line in register.read_text(encoding='utf-8').splitlines():
                if not line.strip():
                    continue
                source = json.loads(line)
                locator = (kb / source.get('path', '')).resolve()
                if (not source.get('status') and locator.is_relative_to(ROOT)
                        and locator.suffix.lower() in {'.md', '.htm', '.html'} and locator.is_file()):
                    available = True
                    break
            if not available:
                missing_probes.append(name)
        state_file = out / 'build-state.json'
        if state_file.is_file():
            state = read_json(state_file)
            try:
                import improve
                improve.build_rerun_command(state, out, db, None)
                source_list = inside(state['source_list'])
                if not source_list.is_file():
                    errors.append(f'missing {source_list.relative_to(ROOT)}')
            except (ValueError, KeyError, TypeError) as error:
                errors.append(f'{name}: {error}')
    for target in config['targets']:
        if target['kb'] not in entries or not re.fullmatch(r'[a-z0-9][a-z0-9-]*', target['name']):
            raise ValueError('invalid target in targets.json')
        # The measure belongs to the target. Never open the held-out questions here.
        if not (held / target['kb'] / (target['name'] + '.sql')).is_file():
            missing_held_out.append(target['name'])
    import loop_sandbox
    try:
        loop_sandbox.available()
        test_sandbox = {'available': True}
    except loop_sandbox.SandboxUnavailable as error:
        test_sandbox = {'available': False, 'reason': str(error)}
    from launcher_benchmark import probe_runtime_error
    cause = probe_runtime_error(ROOT)
    probe_runtime = {'available': False, 'reason': cause} if cause else {'available': True}
    return {'errors': errors, 'missing_optional_held_out': missing_held_out,
            'missing_benchmark_probes': missing_probes, 'candidate_test_sandbox': test_sandbox,
            'probe_runtime': probe_runtime}


def config_identity():
    """Pin paths and run settings across Work runner pauses."""
    import settings

    files = [inside(TOOLS / 'targets.json'), inside('.env')]
    config = settings.path('IMPROVEMENT_LOOP_RUN_CONFIG', str(TOOLS / 'run-config.json'))
    files.append(inside(config.relative_to(ROOT)))
    return {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
            for path in files}


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    for name in ('check', 'start', 'resume', 'status', 'stop', 'claim', 'submit', 'review-inputs'):
        cmd = sub.add_parser(name)
        cmd.add_argument('--round', type=int, default=1)
        cmd.add_argument('--launch', type=int, default=1)
        if name in ('start', 'review-inputs'):
            cmd.add_argument('--execute', action='store_true', required=True)
        if name == 'start':
            cmd.add_argument('--seed', type=int, default=1)
        if name in ('claim', 'submit'):
            cmd.add_argument('--id', required=True)
        if name == 'submit':
            cmd.add_argument('--fingerprint', required=True)
        if name == 'resume':
            cmd.add_argument('--continue-stopped', action='store_true')
        if name in ('resume', 'status', 'stop', 'claim', 'submit'):
            cmd.add_argument('--input-review', action='store_true')
    return parser.parse_args()


def handle(a):
    check_root()
    if a.round < 1 or a.launch < 1:
        raise ValueError('round and launch must be positive')
    if a.action == 'check':
        checks = preflight()
        return (2 if checks['errors'] else 0), checks
    review = a.action == 'review-inputs' or getattr(a, 'input_review', False)
    lane = 'input-review' if review else 'dispatch'
    directory = inside(WORK / lane / f'round-{a.round}-L{a.launch}')
    manifest = directory / 'coordinator.json'
    if not manifest.exists() and a.action not in ('start', 'review-inputs'):
        return 2, {'status': 'absent'}
    stop_file = directory / 'stop-request.json'
    if a.action in ('stop', 'status'):
        state = read_json(manifest)
        if a.action == 'stop' and state['status'] != 'complete':
            save(stop_file, {'round': a.round, 'launch': a.launch})
        if stop_file.exists() and state['status'] != 'complete':
            state.update(status='stopped', stop_boundary='before next operation')
        return 0, state
    with Context(ROOT, directory, round=a.round, launch=a.launch, seed=getattr(a, 'seed', 1)) as ctx:
        if manifest.exists():
            state = read_json(manifest)
            ctx.seed = state['seed']
            if a.action in ('start', 'review-inputs'):
                raise ValueError('this launch exists; use resume')
        else:
            state = dict(status='new', seed=ctx.seed, baseline=git('rev-parse', 'HEAD'),
                         branch=git('rev-parse', '--abbrev-ref', 'HEAD'))
            save(manifest, state)
        if state['status'] == 'complete':
            return 0, state
        if stop_file.exists():
            if getattr(a, 'continue_stopped', False):
                stop_file.unlink()
            elif a.action != 'submit':
                return 4, {**state, 'status': 'stopped'}
        if state.get('branch') != git('rev-parse', '--abbrev-ref', 'HEAD'):
            raise ValueError('the worktree branch differs from the saved round branch')
        git('merge-base', '--is-ancestor', state['baseline'], 'HEAD')
        import settings
        if not review and (os.environ.get('AGENT_COMMAND') or settings.read_env().get('AGENT_COMMAND')
                           or settings.flag('APPLY_CHANGES')):
            raise ValueError('execution policy changed: round requires Work dispatch and reviewed proposals')
        if ('config' in state and state['config'] != config_identity()
                and state['status'] not in ('blocked', 'new')):
            raise ValueError('round configuration changed across a pause; restore the recorded configuration')
        if a.action in ('claim', 'submit'):
            if state.get('status') != 'waiting' or state.get('id') != a.id:
                raise ValueError('the request does not match the waiting operation')
            if a.action == 'claim':
                ctx.claim(a.id)
            else:
                body = sys.stdin.buffer.read(1048577)
                if len(body) > 1048576:
                    raise ValueError('response exceeds 1 MiB')
                ctx.submit(a.id, a.fingerprint, json.loads(body))
            return 0, {'status': 'claimed' if a.action == 'claim' else 'submitted', 'id': a.id}
        # Validate round inputs before the first action. Later phases can legitimately
        # change source lists and build state. Replaying them uses the journal.
        if 'inputs' not in state or state['status'] == 'blocked':
            state['inputs'] = preflight()
            state['config'] = config_identity()
            if state['inputs']['errors'] and not review:
                state['status'] = 'blocked'
                save(manifest, state)
                return 2, state
        if not review:
            ownership = inside(WORK / 'active-round.json')
            identity = {'round': a.round, 'launch': a.launch}
            if ownership.exists():
                owner = read_json(ownership)
                if owner != identity:
                    prior = inside(WORK / 'dispatch' / f"round-{int(owner['round'])}-L{int(owner['launch'])}" /
                                   'coordinator.json')
                    if not prior.exists() or read_json(prior).get('status') != 'complete':
                        raise ValueError('another unfinished round owns this worktree')
            save(ownership, identity)
        state.update(status='running')
        save(manifest, state)
        try:
            if review:
                result = ctx.call('review-build-inputs', 'level-3',
                                  'Read only the improvement-loop procedure and check the existence of the three '
                                  'target build-state files. Do not read held-out questions. Do not change any file. '
                                  'Report the number of missing build states and the evidence. This task does not '
                                  'authorize a round. Return missing_build_states (integer), note and error (strings).',
                                  {'missing_build_states': int, 'note': str, 'error': str})
            else:
                from launcher_phases import run_round
                result = run_round(ctx)
        except Waiting as wait:
            request = read_json(Path(wait.request))
            state.update(status='waiting', request=str(Path(wait.request).relative_to(ROOT)),
                         id=request['id'], fingerprint=request['fingerprint'])
            save(manifest, state)
            return 3, state
        except (DispatchError, ValueError, OSError, subprocess.SubprocessError, ImportError) as error:
            if stop_file.exists():
                return 4, {**state, 'status': 'stopped'}
            state.update(status='failed', error=str(error))
            save(manifest, state)
            return 2, state
        state.update(status='complete', result=result)
        for key in ('request', 'id', 'fingerprint', 'error'):
            state.pop(key, None)
        save(manifest, state)
        return 0, state


if __name__ == '__main__':
    try:
        code, response = handle(arguments())
    except (DispatchError, OSError, ValueError, KeyError, TypeError, ImportError, subprocess.SubprocessError) as exc:
        code, response = 2, {'status': 'refused', 'error': str(exc)}
    print(json.dumps(response, ensure_ascii=False))
    sys.exit(code)
