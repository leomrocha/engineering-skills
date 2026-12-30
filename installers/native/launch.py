"""Run the common Engineering Skills operation from the client's project."""
import argparse
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]


def arguments(operation, remaining, cwd, selected=None):
    """Return the command of one operation.

    `selected` is the runtime that the caller approved: the SHA-256 of a binding file, or `none` for this package. Without it,
    the binding of the project selects the runtime. A damaged binding selects none: this package then answers with a warning. A
    hook call and a call with an approved runtime stop with the text of this warning.
    """
    paths = {
        'mcp': ('kb/resources.py', 'mcp'),
        'actions': ('scripts/eng_sk.py', 'mcp'),
        'harness': ('scripts/eng_sk.py',),
        'route': ('scripts/package.py', 'route'),
        'writing-brief': ('kb/writing_profile.py',),
    }
    sys.path.insert(0, str(ROOT))
    from harness.checks import check_warning
    from harness.state import binding_command, binding_damage, digest, project_binding
    if operation in ('mcp', 'actions') and remaining:
        from harness.incidents import _identifier
        if (len(remaining) != 2 or remaining[0] != '--session'
                or not _identifier(remaining[1])):
            raise ValueError('MCP accepts only --session ID without path or command overrides')
        if operation == 'actions':
            paths[operation] = ('scripts/eng_sk.py', *remaining, 'mcp')
            remaining = []

    candidate = None if selected == 'none' else project_binding(cwd)
    if selected not in (None, 'none') and candidate is None:
        raise ValueError('the approved project binding is absent')
    if candidate:
        import json

        runner = candidate.with_name('run.py')
        data = candidate.read_bytes()
        if selected is not None and digest(data) != selected:
            raise ValueError('the project binding changed after its approval')
        damage = binding_damage(candidate)
        if damage and (selected is not None or operation == 'harness' and remaining[-1:] == ['hook']):
            raise ValueError(damage)
        if damage:      # the programs of the other operations give this warning themselves
            check_warning(operation not in ('route', 'writing-brief'), damage)
            candidate = None
    if candidate:
        binding = json.loads(data)
        if (runner.resolve() != runner or not runner.is_file()
                or digest(runner.read_bytes()) != binding.get("runtime_helper_sha256")):
            raise ValueError(f'{runner} differs from its digest in {candidate}. {binding_command(candidate, binding)}')
        return [sys.executable, '-B', str(runner), *paths[operation], *remaining]
    path, *flags = paths[operation]
    if operation == 'writing-brief':
        flags = ['--project', str(cwd), *flags]
    return [sys.executable, '-B', str(ROOT / path), *flags, *remaining]


def older_runtime():
    """Return True when the bound runtime of the project predates the hook event SubagentStart."""
    import json
    from harness.state import project_binding

    binding = project_binding(Path.cwd().resolve())
    if binding is None:
        return False
    runtime = binding.parent.parent / json.loads(binding.read_bytes())['runtime_path']
    command = runtime / 'harness/cli.py'
    return command.is_file() and b'SubagentStart' not in command.read_bytes()


def run_older_hook(argv, env, raw):
    """Run one hook call for an older runtime. That runtime rejects SubagentStart, so this package answers the event."""
    import json
    import subprocess

    try:
        event = json.loads(raw)
    except ValueError:
        event = None
    if not isinstance(event, dict) or event.get('hook_event_name') != 'SubagentStart':
        return subprocess.run(argv, env=env, input=raw).returncode
    from harness.session_start import subagent_context

    reply = subagent_context(event)
    if reply:
        print(json.dumps(reply, ensure_ascii=False))
    return 0


def hook_failure(raw, reason):
    """Report a hook call that the launcher cannot run. Exit code 2 would block a prompt or continue after Stop."""
    import json

    print(f'engineering runtime: {reason}', file=sys.stderr)
    try:
        event = json.loads(sys.stdin.buffer.read() if raw is None else raw)
    except (OSError, ValueError):
        return 0
    if isinstance(event, dict) and event.get('hook_event_name') == 'UserPromptSubmit':
        print(json.dumps(dict(systemMessage=f'Engineering Skills hook unavailable: {reason}'), ensure_ascii=False))
    return 0


def main():
    # --help after the operation belongs to the operation, and --binding belongs to the launcher in each position.
    parser = argparse.ArgumentParser(
        description=__doc__, allow_abbrev=False, add_help=False,
        epilog='Terminal delegation: eng_sk delegate reads a JSON assignment on stdin; '
               'eng_sk delegate --check reads its receipt and return on stdin. '
               'The project binding and owner authorization still apply.',
    )
    parser.add_argument('operation', choices=('mcp', 'route', 'writing-brief', 'actions', 'harness'))
    parser.add_argument('--binding', metavar='SHA256',
                        help='run the runtime of the binding file with this SHA-256 only, or this package for the value none')
    if sys.argv[1:2] in (['-h'], ['--help']):
        parser.print_help()
        return
    args, remaining = parser.parse_known_args()
    hook = args.operation == 'harness' and remaining[-1:] == ['hook']
    raw = None
    try:
        argv = arguments(args.operation, remaining, Path.cwd().resolve(), args.binding)
        env = dict(os.environ)
        env.pop("ENGINEERING_SKILLS_BINDING", None)
        env.pop("ENGINEERING_SKILLS_RUNTIME", None)
        if hook and args.binding != 'none' and older_runtime():
            raw = sys.stdin.buffer.read()
            sys.exit(run_older_hook(argv, env, raw))
        os.execve(sys.executable, argv, env)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ImportError) as exc:
        if hook:
            sys.exit(hook_failure(raw, exc))
        parser.exit(2, f'engineering runtime: {exc}\n')


if __name__ == '__main__':
    main()
