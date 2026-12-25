"""Run engineering tasks through the installed Pi host in a disposable project, with a synthetic model on 127.0.0.1.

    uv run --offline --no-sync python -B benchmarks/pi_execution.py [--source DIRECTORY] [--view]

The run needs `pi` and `node` on the PATH. It uses its own home, configuration and session folder, no key and no network service.
`--source` selects another source tree for a comparison. `--view` also prints the view of the first calculation. Exit code 0 means
that every case gives the expected result. Exit code 3 means that Pi or Node is absent and that no case ran.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys

import procedure_catalogue as fixture

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests/fixtures"))

import pi_host  # noqa: E402
from pi_host import say, texts, tools  # noqa: E402

WORK = ((fixture.SHIM, fixture.HALF, 6, {"shim": 3.0}), (fixture.RETRY, fixture.DELAY, 200, {"total": 600}),
        (fixture.CABLE, fixture.DROP, 4, {"drop": 20}))


def results(done):
    """Return the results that the tools gave, or the texts of the refused calls."""
    rows = []
    for call in done["calls"]:
        try:
            value = json.loads(call["text"])
            rows.append(value.get("result", value.get("status")))
        except ValueError:
            rows.append(call["text"][:60])
    return rows


def stored(host):
    """Return the view of the last session. A source tree without the view gives no state."""
    try:
        return host.view()[1]
    except ValueError:
        return dict(session=dict(settled=None), runs=[dict(queued=None, completed=None, engineering=[dict(verified=None)])], absent="no view")


def cases(host, model, show):
    """Yield (case, observed text, correct)."""
    for spec, script, value, expected in WORK:
        name = spec["operation"]
        host.install(spec, script)
        host.prepare(spec, name, value)
        model.answers = [say("I run the prepared request.", ("eng_sk_execute", dict(request_id=name))), say("The result is there.")]
        found = results(host.pi(f"Review the {name} calculation. Do not edit files."))
        yield f"calculation {name}", json.dumps(found), found == [expected]
        if name == "shim-thickness":
            view = stored(host)
            yield ("four states of this session", json.dumps([view["runs"][0]["queued"], view["runs"][0]["completed"], view["session"]["settled"],
                                                              view["runs"][0]["engineering"][0]["verified"]]),
                   view["runs"][0]["queued"] and view["runs"][0]["completed"] and view["session"]["settled"]
                   and view["runs"][0]["engineering"][0]["verified"])
            if show:
                print(json.dumps(view, indent=1))
            text = json.dumps(view)
            yield "private prompt in the view", str("Review the" in text), "Review the" not in text and "absent" not in view
            sent = texts(model.seen[0])
            yield "context of the prompt hook in the request", str("leave-named-object-unchanged" in sent[-1][1]), "leave-named-object-unchanged" in sent[-1][1]
    model.answers = [say("", ("eng_sk_inspect", {}), ("eng_sk_procedure_find", dict(goal="give the shim thickness")),
                         ("eng_sk_recall", dict(text="shim thickness", source=["procedures"]))), say("ok")]
    done = host.pi("hello")
    yield "inspection, search and recall", json.dumps([[row["tool"], row["error"]] for row in done["calls"]]), (
        len(done["calls"]) == 3 and not any(row["error"] for row in done["calls"]))
    rows = [row for row in texts(model.seen[-1]) if "Work instructions" in row[1]]
    yield "context for ordinary conversation", f"{len(rows)} messages", not rows and "eng_sk_inspect" in tools(model.seen[-1])
    host.prepare(fixture.SHIM, "ended", 8)
    host.end_claim("ended")
    model.answers = [say("", ("eng_sk_resume", dict(request_id="ended"))), say("The process ended.")]
    first = host.pi("continue")
    host.launcher("recover", "ended")
    model.answers = [say("", ("eng_sk_resume", dict(request_id="ended"))), say("done")]
    found = [bool(first["calls"] and first["calls"][0]["error"]), *results(host.pi("continue"))]
    yield "task of a killed process: refused, then recovered by the operator", json.dumps(found), found == [True, {"shim": 4.0}]
    model.answers = [say("", ("eng_sk_execute", dict(request_id="nobody"))), say("ok")]
    found = results(host.pi("run it"))
    yield "request that no operator prepared", json.dumps(found), found == ["prepared job unavailable"] or found == ["BLOCKED"]
    model.answers = [say("half an ans", cut=True)]
    done = host.pi("run it")
    run = stored(host)["runs"][0]
    yield "cut answer", f"exit code {done['code']}, completed {run['completed']}", run["completed"] is False
    mark = host.bind()
    done = host.pi("hello")
    yield "runtime of the project without an approval", f"ran {mark.exists()}, named {'--engineering-trust' in done['error']}", (
        not mark.exists() and "--engineering-trust" in done["error"])
    host.pi("hello", "--engineering-trust")
    yield "runtime of the project with an approval for one run", f"ran {mark.exists()}", mark.exists()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--view", action="store_true")
    args = parser.parse_args()
    if pi_host.ABSENT:
        print(f"no case ran: {pi_host.ABSENT} is absent from the PATH")
        return 3
    version = subprocess.run([pi_host.NODE, "-p", "require(process.argv[1]).version", str(Path(pi_host.PI).resolve().parents[1] / "package.json")],
                             capture_output=True, text=True).stdout.strip()
    print(f"Pi {version or 'of an unknown version'}, synthetic model on 127.0.0.1")
    model = pi_host.Model()
    host = pi_host.Host(model, args.source.resolve())
    rows, found = [], cases(host, model, args.view)
    try:
        while True:
            try:
                name, observed, correct = next(found)
            except StopIteration:
                break
            rows.append(correct)
            print(f"{'correct' if correct else 'WRONG  '}  {name}: {observed}", flush=True)
    finally:
        host.close()
        model.close()
    print(f"{sum(map(bool, rows))} of {len(rows)} cases correct")
    return 0 if all(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
