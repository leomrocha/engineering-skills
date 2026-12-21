"""Run the common Engineering Skills operation from the client's project."""
import argparse
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]


def arguments(operation, remaining, cwd):
    paths = {
        'mcp': ('kb/resources.py', 'mcp'),
        'actions': ('scripts/eng_sk.py', 'mcp'),
        'harness': ('scripts/eng_sk.py',),
        'route': ('scripts/package.py', 'route'),
        'writing-brief': ('kb/writing_profile.py',),
    }
    sys.path.insert(0, str(ROOT))
    from harness.state import digest, project_binding

    candidate = project_binding(cwd)
    if candidate:
        import json

        runner = candidate.with_name('run.py')
        binding = json.loads(candidate.read_bytes())
        if (runner.resolve() != runner or not runner.is_file()
                or digest(runner.read_bytes()) != binding.get("runtime_helper_sha256")):
            raise ValueError('project Engineering Skills binding is unavailable')
        return [sys.executable, '-B', str(runner), *paths[operation], *remaining]
    path, *flags = paths[operation]
    if operation == 'writing-brief':
        flags = ['--project', str(cwd), *flags]
    return [sys.executable, '-B', str(ROOT / path), *flags, *remaining]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('mcp', 'route', 'writing-brief', 'actions', 'harness'))
    args, remaining = parser.parse_known_args()
    if args.operation in ('mcp', 'actions') and remaining:
        parser.error('MCP accepts no path or command overrides')
    try:
        argv = arguments(args.operation, remaining, Path.cwd().resolve())
        env = dict(os.environ)
        env.pop("ENGINEERING_SKILLS_BINDING", None)
        env.pop("ENGINEERING_SKILLS_RUNTIME", None)
        os.execve(sys.executable, argv, env)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, f'engineering runtime: {exc}\n')


if __name__ == '__main__':
    main()
