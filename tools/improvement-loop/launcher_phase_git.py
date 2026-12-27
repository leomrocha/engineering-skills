"""Local Git operations for the improvement round. Only the coordinator selects a verb."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'kb'))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from harness import commit_service
from loop_custody import patch_file_errors
import loop_sandbox


WORK = Path('tmp/improvement-loop')
HASH = re.compile(r'[0-9a-f]{40}')


def confined(root, relative):
    path = Path(relative)
    if path.is_absolute() or '..' in path.parts or (root / path).resolve() != root / path:
        raise ValueError(f'unsafe path: {relative}')
    result = root / path
    if result.is_file() and result.stat().st_nlink != 1:
        raise ValueError(f'refusing a hard-linked file: {relative}')
    return result


def store(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', dir=path.parent, delete=False) as handle:
        json.dump(value, handle, indent=2)
        handle.write('\n')
        temp = handle.name
    os.replace(temp, path)


def git(root, *args, index=None):
    return subprocess.run(['git', '-c', 'core.hooksPath=/dev/null', '-c', 'commit.gpgSign=false',
                           '-c', 'tag.gpgSign=false', *args], cwd=root,
                          capture_output=True, check=True,
                          env=dict(os.environ, GIT_INDEX_FILE=str(index)) if index else None).stdout


def add_worktree(root, tree, head):
    """A detached worktree of the commit head without the databases kb/**/*.sqlite3: a knowledge base has one database file,
    and it stays in root. The index of the worktree marks each database (skip-worktree), so Git reports no removed file."""
    git(root, 'worktree', 'add', '--no-checkout', '--detach', str(tree), head)
    git(tree, 'read-tree', head)
    databases = paths(tree, 'ls-files', '--cached', ':(top,glob)kb/**/*.sqlite3')
    if databases:
        git(tree, 'update-index', '--skip-worktree', '--', *databases)
    git(tree, 'checkout-index', '-a', '-q', '-u')


def paths(root, *args):
    return [os.fsdecode(entry) for entry in git(root, args[0], '-z', *args[1:]).split(b'\0') if entry]


def allowed_change(path):
    if path == "tools/improvement-loop/custody.json":
        return False
    # A round-stop "change" repairs the loop. A KB or generic proposal uses kb/improve.py apply.
    parts = Path(path).parts
    if not parts or parts[-1] in {'AGENTS.md', 'CLAUDE.md', '.gitignore'}:
        return False
    return (path == 'kb/improve.py' or
            path.startswith('tools/improvement-loop/') and path.endswith(('.py', '.js', '.json')) or
            path.startswith('tests/') and path.endswith('.py') or
            path == 'kb/IMPROVEMENT-LOOP.md')


def changed(root):
    names = paths(root, 'ls-files', '--modified', '--deleted', '--others', '--exclude-standard')
    values = {}
    for name in names:
        file = confined(root, name)
        if file.is_file():
            with file.open('rb') as handle:
                values[name] = [hashlib.file_digest(handle, 'sha256').hexdigest(), file.stat().st_mode]
        elif file.exists():
            raise ValueError(f'non-file change: {name}')
        else:
            values[name] = None
    return values


def candidate_path(root, number, launch, slot):
    return confined(root, WORK / 'rounds' / f'round-{number}' / f'launch-{launch}' / f'worktree-{slot}')


def candidate_patch(tree, head, added, folder):
    # Use an isolated Git index. Include new files without modifying the worktree index.
    with tempfile.TemporaryDirectory(dir=folder) as temporary:
        index = Path(temporary) / 'index'
        git(tree, 'read-tree', head, index=index)
        if added:
            git(tree, '--literal-pathspecs', 'add', '-A', '--', *added, index=index)
        return git(tree, 'diff', '--cached', '--no-ext-diff', '--no-textconv',
                   '--full-index', '--binary', '--no-renames', head, '--', index=index)


def reviewed_digest(root, number, launch, slot):
    tree = candidate_path(root, number, launch, slot)
    folder = tree.parent
    record = confined(root, (folder / f'custody-{slot}.json').relative_to(root))
    reviewed = confined(root, (folder / f'reviewed-{slot}.json').relative_to(root))
    base = json.loads(record.read_text())
    allow = json.loads(reviewed.read_text())
    delta = changed(tree)
    if delta != allow['files'] or git(tree, 'rev-parse', 'HEAD').decode().strip() != base['head']:
        raise ValueError('candidate files differ from reviewed test input')
    digest = hashlib.sha256(candidate_patch(tree, base['head'], sorted(delta), folder)).hexdigest()
    if digest != allow['sha256']:
        raise ValueError('candidate patch differs from reviewed test input')
    return digest


def executed_tests(result):
    """The count of the tests that ran: the key executed. A result of an earlier version gives tests minus skips."""
    if isinstance(result.get('executed'), int):
        return result['executed']
    return (result.get('tests') or 0) - (result.get('skips') or 0)


def clean_tests(result):
    """True when at least one test ran and the run holds no failure and no error."""
    return (result.get('exit_code') == 0 and result.get('failures') == 0 and result.get('errors') == 0
            and executed_tests(result) > 0)


def require_test_receipt(root, number, launch, slot, digest):
    op = 'test-run-stop-2' if slot == '7' else f'round-change-{slot}-tests'
    rel = WORK / 'dispatch' / f'round-{number}-L{launch}' / 'operations' / f'{op}.json'
    path = confined(root, rel)
    receipt = json.loads(path.read_text()) if path.is_file() else {}
    result = receipt.get('result', {})
    if (receipt.get('status') != 'done' or result.get('candidate_sha256') != digest or
            result.get('sandbox_unavailable') or not clean_tests(result)):
        raise ValueError('no successful secured test receipt for the reviewed patch')


def custody(root, folder, slot, verb):
    record = confined(root, (folder / f'custody-{slot}.json').relative_to(root))
    tree = confined(root, (folder / f'worktree-{slot}').relative_to(root))
    if git(root, 'diff', '--cached', '--name-only'):
        raise ValueError('the Git index contains staged paths')
    baseline = dict(head=git(root, 'rev-parse', 'HEAD').decode().strip(), changes=changed(root))
    if verb == 'snapshot':
        try:
            loop_sandbox.available()
        except loop_sandbox.SandboxUnavailable as error:
            return {'ok': False, 'reason': str(error)}
        if tree.exists() or record.exists():
            raise ValueError('candidate or custody record already exists; inspect the original operation')
        folder.mkdir(parents=True, exist_ok=True)
        add_worktree(root, tree, baseline['head'])
        store(record, baseline)
        return {'ok': True}
    if baseline != json.loads(record.read_text()):
        raise ValueError('existing work changed during the review cycle')
    if (git(tree, 'rev-parse', 'HEAD').decode().strip() != baseline['head'] or
            git(tree, 'rev-parse', '--show-toplevel').decode().strip() != str(tree) or
            git(tree, 'diff', '--cached', '--name-only')):
        raise ValueError('candidate worktree baseline or index changed')
    delta = changed(tree)
    if any(name in baseline['changes'] or not allowed_change(name) for name in delta):
        raise ValueError('change outside round-stop repair scope or overlaps existing work')
    added = sorted(delta)
    contents = candidate_patch(tree, baseline['head'], added, folder)
    digest = hashlib.sha256(contents).hexdigest()
    inspected = confined(root, (folder / f'reviewed-{slot}.json').relative_to(root))
    patch = confined(root, (folder / f'change-{slot}.patch').relative_to(root))
    if verb == 'review':
        writer_patch = confined(root, (folder / f'writer-{slot}.patch').relative_to(root))
        writer_patch.write_bytes(contents)
        if added:
            errors = patch_file_errors(root, writer_patch, added)
            if errors:
                raise ValueError('; '.join(errors))
        return {'changed': bool(added), 'patch_sha256': digest}
    if verb == 'inspect':
        patch.write_bytes(contents)
        if added:
            errors = patch_file_errors(root, patch, added)
            if errors:
                raise ValueError('; '.join(errors))
        store(inspected, dict(files=delta, sha256=digest))
        return {'changed': bool(added), 'patch_sha256': digest}
    if (not inspected.is_file() or json.loads(inspected.read_text()) != dict(files=delta, sha256=digest) or
            patch.read_bytes() != contents):
        raise ValueError('candidate differs from the reviewed test input')
    if not added:
        return {'committed': False, 'no_change': True, 'hash': ''}
    # Apply only the reviewed bytes. The coordinator has already checked the secured test result.
    number = int(folder.parent.name.removeprefix('round-'))
    launch = int(folder.name.removeprefix('launch-'))
    require_test_receipt(root, number, launch, slot, digest)
    git(root, 'apply', '--check', '--index', '--', str(patch))
    git(root, 'apply', '--index', '--', str(patch))
    if set(paths(root, 'diff', '--cached', '--name-only', '--no-renames')) != set(added):
        raise ValueError('the staged paths differ from the reviewed paths')
    candidate = commit_service.review_index(root, allowed=added)
    message = commit_service.file_change_message('fix', added, 'correct',
                                                 verification='The exact staged change passed the approved test run.')
    return {'committed': True, 'no_change': False, 'hash': commit_service.commit_staged(root, candidate, message)}


def run(root, verb, number, launch, value):
    if number < 1 or launch < 1 or Path(os.fsdecode(git(root, 'rev-parse', '--show-toplevel')).strip()) != root:
        raise ValueError('invalid round or repository root')
    folder = confined(root, WORK / 'rounds' / f'round-{number}' / f'launch-{launch}')
    if verb == 'tag':
        if value:
            raise ValueError('tag takes no operand')
        commit_service.create_tag(root, f'round-start/improvement-loop-{number}-L{launch}', 'HEAD')
        return {'ok': True, 'hash': git(root, 'rev-parse', 'HEAD').decode().strip()}
    if verb in {'snapshot', 'review', 'inspect', 'commit'} and value in set('1234567'):
        return custody(root, folder, value, verb)
    if verb == 'revert' and HASH.fullmatch(value or ''):
        # The coordinator resolves prior stop receipts and supplies a full hash. Check again at execution.
        receipts = confined(root, WORK / 'rounds').glob('round-*/launch-*/applied-*.json')
        if not any(json.loads(confined(root, p.relative_to(root)).read_text()).get('hash') == value for p in receipts):
            raise ValueError('no round-stop receipt for revert')
        if git(root, 'diff', '--cached', '--name-only') or git(root, 'diff', '--name-only'):
            raise ValueError('revert requires a clean index and tracked working tree')
        git(root, 'merge-base', '--is-ancestor', value, 'HEAD')
        changed = commit_service.git(root, 'diff-tree', '--no-commit-id', '--no-renames',
                                     '--name-only', '-r', '-z', value)
        approved = [os.fsdecode(name) for name in changed.split(b'\0') if name]
        git(root, 'revert', '--no-commit', value)
        candidate = commit_service.review_index(root, allowed=approved)
        message = commit_service.file_change_message('revert', approved, 'restore',
                                                     cause='The operator authorized withdrawal of the stopped change.',
                                                     effect='Restore the previous content at the reviewed paths.')
        return {'committed': True, 'hash': commit_service.commit_staged(root, candidate, message)}
    raise ValueError('invalid verb or operand')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('verb', choices=['tag', 'snapshot', 'review', 'inspect', 'commit', 'revert'])
    parser.add_argument('round', type=int)
    parser.add_argument('launch', type=int)
    parser.add_argument('value', nargs='?')
    args = parser.parse_args()
    print(json.dumps(run(Path.cwd(), args.verb, args.round, args.launch, args.value)))
