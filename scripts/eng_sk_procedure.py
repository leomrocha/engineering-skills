"""Inspect a blocked operation or stage a procedure for independent review."""

import argparse
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness import procedure
from harness.state import Store
from package import unique


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session")
    parser.add_argument("action", choices=("inspect", "stage"))
    parser.add_argument("request_id")
    args = parser.parse_args()
    store = Store(session=args.session)
    try:
        if args.action == "inspect":
            result = procedure.inspect(store, args.request_id)
        else:
            result = procedure.stage(
                store, args.request_id, json.load(sys.stdin, object_pairs_hook=unique)
            )
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    except (
        ValueError,
        KeyError,
        TypeError,
        OSError,
        AttributeError,
        sqlite3.Error,
        subprocess.SubprocessError,
    ) as exc:
        print(json.dumps(dict(status="BLOCKED", reason=str(exc))), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
