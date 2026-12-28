"""Run the common Engineering Skills operation from the client's project."""
import argparse
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]


def arguments(operation, remaining, cwd, selected=None):
    """Return the command of one operation.

    `selected` is the runtime that the caller approved: the SHA-256 of a binding file, or `none` for this package. Without it,
    the binding of the project selects the runtime.
    """
    paths = {
        'mcp': ('kb/resources.py', 'mcp'),
        'actions': ('scripts/eng_sk.py', 'mcp'),
        'harness': ('scripts/eng_sk.py',),
        'route': ('scripts/package.py', 'route'),
        'writing-brief': ('kb/writing_profile.py',),
    }
    sys.path.insert(0, str(ROOT))
    from harness.state import digest, project_binding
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
        binding = json.loads(data)
        if (runner.resolve() != runner or not runner.is_file()
                or digest(runner.read_bytes()) != binding.get("runtime_helper_sha256")):
            raise ValueError('project Engineering Skills binding is unavailable')
        return [sys.executable, '-B', str(runner), *paths[operation], *remaining]
    path, *flags = paths[operation]
    if operation == 'writing-brief':
        flags = ['--project', str(cwd), *flags]
    return [sys.executable, '-B', str(ROOT / path), *flags, *remaining]


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, allow_abbrev=False,
        epilog='Terminal delegation: eng_sk delegate reads a JSON assignment on stdin; '
               'eng_sk delegate --check reads its receipt and return on stdin. '
               'The project binding and owner authorization still apply.',
    )
    parser.add_argument('operation', choices=('mcp', 'route', 'writing-brief', 'actions', 'harness'))
    parser.add_argument('--binding', metavar='SHA256',
                        help='run the runtime of the binding file with this SHA-256 only, or this package for the value none')
    args, remaining = parser.parse_known_args()
    try:
        argv = arguments(args.operation, remaining, Path.cwd().resolve(), args.binding)
        env = dict(os.environ)
        env.pop("ENGINEERING_SKILLS_BINDING", None)
        env.pop("ENGINEERING_SKILLS_RUNTIME", None)
        os.execve(sys.executable, argv, env)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, f'engineering runtime: {exc}\n')


if __name__ == '__main__':
    main()
