"""Run the read-only Codex SessionStart handler using the trusted installation root."""

import json
from pathlib import Path
import sys


def main():
    entry = Path(__file__).absolute()
    root = entry.parents[2]
    try:
        if entry.resolve(strict=True) != entry:
            raise ValueError("indirect launcher")
        # The registered command uses -I. The event cwd never enters sys.path.
        sys.path.insert(0, str(root))
        from harness.session_start import context

        owner, version, router_sha, helper_sha = sys.argv[1:]
        data = sys.stdin.buffer.read(1_048_577)
        if len(data) > 1_048_576:
            raise ValueError("oversized event")
        result = context(root, data, owner, version, router_sha, helper_sha)
        if result is not None:
            print(json.dumps(result, ensure_ascii=True))
    except (ImportError, OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError):
        print("ENGINEERING_SESSION_START_UNAVAILABLE", file=sys.stderr)


if __name__ == "__main__":
    main()
