"""Inspect a blocked operation, stage a procedure for independent review, or read the stored procedures."""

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
    commands = parser.add_subparsers(dest="action", required=True)

    def command(name, text):
        added = commands.add_parser(name, help=text)
        added.add_argument("--session", default=argparse.SUPPRESS)
        return added

    command("inspect", "show the state and the candidates of one request").add_argument("request_id")
    command("stage", "stage a procedure from JSON on stdin").add_argument("request_id")
    listing = command("catalogue", "list the stored procedures and the registered capabilities")
    listing.add_argument("operation", nargs="?")
    listing.add_argument("--limit", type=int, help="rows of one reply; without it the reply holds every row")
    listing.add_argument("--after", metavar="CURSOR", help="continue an earlier reply")
    detail = command("show", "show the complete record of one procedure or capability")
    detail.add_argument("id")
    detail.add_argument("--revision")
    detail.add_argument("--kind", choices=("procedure", "capability"))
    args = parser.parse_args()
    store = Store(session=args.session)
    try:
        if args.action == "inspect":
            result = procedure.inspect(store, args.request_id)
        elif args.action == "catalogue":
            result = procedure.catalogue(store, args.operation, limit=args.limit, after=args.after,
                                         session=args.session)
        elif args.action == "show":
            result = procedure.show(store, args.id, revision=args.revision, kind=args.kind)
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
