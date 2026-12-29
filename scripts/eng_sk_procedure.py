"""Find a procedure by its goal, inspect a blocked operation, stage a procedure for review, or read the stored ones."""

import argparse
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness.checks import record_stop
from harness import incidents, interface, procedure
from harness.state import Store, require
from package import unique


def count(value):
    """Return the number of rows, or None for all."""
    try:
        return None if value == "all" else int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected a positive number or all: {value!r}") from None


def run(store, args):
    """Run one command and return its reply."""
    if args.action == "inspect":
        return procedure.inspect(store, args.request_id)
    if args.action == "catalogue":
        return procedure.catalogue(store, args.operation, limit=args.limit, after=args.after,
                                     session=args.session)
    if args.action == "show":
        return procedure.show(store, args.id, revision=args.revision, kind=args.kind)
    if args.action == "find":
        given = dict(goal=args.goal)
        if args.goal == "-":
            given = json.load(sys.stdin, object_pairs_hook=unique)
            require(type(given) is dict, "expected a JSON object with goal, conditions, input and answers")
            unknown = sorted(given.keys() - set(procedure.SEARCH_FIELDS))
            require(not unknown, "unknown field " + ", ".join(unknown))
            require(args.search is None, "give a goal or --search")
            given["data"] = given.pop("input", None)
        require(args.limit == "all" or args.limit.isdecimal(), "--limit: expected a positive integer or all")
        return procedure.find(store, **given, search=args.search, after=args.after,
                                partial_after=args.partial_after, limit=None if args.limit == "all" else int(args.limit))
    if args.action == "searches":
        return procedure.searches(store, args.search)
    if args.action == "choose":
        return procedure.choose(store, args.search, args.id, revision=args.revision, kind=args.kind, reason=args.reason)
    return procedure.stage(store, args.request_id, json.load(sys.stdin, object_pairs_hook=unique))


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
    listing.add_argument("--limit", type=count, help="rows of one reply, or all; without it the reply holds every row")
    listing.add_argument("--after", metavar="CURSOR", help="continue an earlier reply")
    detail = command("show", "show the complete record of one procedure or capability")
    detail.add_argument("id")
    detail.add_argument("--revision")
    detail.add_argument("--kind", choices=("procedure", "capability"))
    search = command("find", "find the stored procedures and capabilities for a goal")
    search.add_argument("goal", nargs="?", help="the goal, or - for JSON with goal, conditions, input and answers on stdin")
    search.add_argument("--search", help="repeat a stored search with the present catalogue")
    search.add_argument("--limit", default=str(procedure.PAGE),
                        help="candidates and stored step results of one reply, or all; default %(default)s")
    search.add_argument("--after", metavar="CURSOR", help="continue the candidates of an earlier reply")
    search.add_argument("--partial-after", metavar="CURSOR", help="continue the steps and stored results of an earlier reply")
    command("searches", "list the stored searches and their changes").add_argument("search", nargs="?")
    choice = command("choose", "record the selection of the owner for one search")
    choice.add_argument("search")
    choice.add_argument("id")
    choice.add_argument("--revision")
    choice.add_argument("--kind", choices=("procedure", "capability"))
    choice.add_argument("--reason", required=True)
    args = parser.parse_args()
    store = Store(session=args.session)
    try:
        given = {name: getattr(args, name, None) for name in ("request_id", "id", "search")}
        result = incidents.observed(store, "procedure." + args.action, lambda: run(store, args), given)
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
        record_stop(exc)
        print(json.dumps(dict(status="BLOCKED", reason=str(exc))), file=sys.stderr)
        return 2
    return int(interface.failed("procedure." + args.action, result))


if __name__ == "__main__":
    raise SystemExit(main())
