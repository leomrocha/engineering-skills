"""Run the same requests at the terminal, at the action service and from a Python program, with invented procedures.

    uv run --offline --no-sync python -B benchmarks/host_interface.py [--source DIRECTORY]

Each call runs in a fresh process in a disposable project. `--source` selects another source tree for a comparison. Exit code 0
means that every case gives the expected result.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import procedure_catalogue as fixture

ROOT = Path(__file__).resolve().parents[1]
LIBRARY = """
import json, sys
sys.path.insert(0, sys.argv[1])
name, given = json.load(sys.stdin)
try:
    from harness import interface
    from harness.state import Store
    print(json.dumps(interface.call(Store(), name, given)))
except (ImportError, ValueError) as error:
    print(json.dumps(dict(refused=str(error))))
"""
ENDED = """
import sys
sys.path.insert(0, sys.argv[1])
from harness.state import Store
with Store().transaction() as state:
    state["jobs"]["ended"].update(status="CLAIMED", claim="invented", runner_process=dict(pid=999999))
"""
GOALS = ((fixture.SHIM, "gap", "mm", "give the shim thickness for a measured gap"),
         (fixture.RETRY, "wait", "ms", "give the time of three import retries"),
         (fixture.CABLE, "current", "mA", "give the voltage drop of a cable"))


class Project(fixture.Project):
    def __init__(self, place, source):
        super().__init__(place, source)
        self.env.update(XDG_CONFIG_HOME=str(place / "config"), XDG_CACHE_HOME=str(place / "cache"))

    def start(self, *words, text=""):
        return subprocess.run([sys.executable, "-B", *words], cwd=self.folder, env=self.env, input=text, capture_output=True, text=True)

    def terminal(self, *words, data=None):
        done = self.start(str(self.source / "scripts/eng_sk.py"), *words, text=json.dumps(data))
        try:
            return done.returncode, json.loads(done.stdout or done.stderr)
        except ValueError:
            return done.returncode, dict(reason=done.stderr.strip().splitlines()[-1][:120])

    def service(self, tool, **given):
        lines = [dict(id=0, method="initialize"), dict(method="notifications/initialized"),
                 dict(id=1, method="tools/call", params=dict(name=tool, arguments=given))]
        done = self.start(str(self.source / "scripts/eng_sk.py"), "mcp",
                          text="".join(json.dumps(dict(line, jsonrpc="2.0")) + "\n" for line in lines))
        reply = json.loads(done.stdout.splitlines()[-1])
        if "error" in reply:
            return None, dict(reason=reply["error"]["message"])
        return reply["result"]["isError"], reply["result"]["structuredContent"]

    def library(self, name, **given):
        return json.loads(self.start("-c", LIBRARY, str(self.source), text=json.dumps([name, given])).stdout)


def request(ident, spec, value):
    row = next(row for row in GOALS if row[0] is spec)
    return dict(request_id=ident, conditions={}, input={row[1]: fixture.amount(value, row[2])})


def cases(project):
    """Yield (case, observed text, correct)."""
    for spec, *_ in GOALS:
        revision = project.terminal("stage", data=spec)[1]["revision"]
        project.terminal("activate", spec["operation"], revision, "--reviewer", "reviewer")
        name = spec["operation"]
        project.terminal("prepare", name, data=request(name, spec, 6))
        ran = project.library("execute", request_id=name)
        code, terminal = project.terminal("status", name)
        error, service = project.service("eng_sk_status", request_id=name)
        library = project.library("status", request_id=name)
        yield (f"{name}: a library run, then one status on three interfaces",
               f"{ran.get('status', ran.get('refused'))}, equal {terminal == service == library}",
               ran.get("status") == "VERIFIED" and terminal == service == library and (code, error) == (0, False))
    for spec, source, unit, goal in GOALS:
        found = project.library("recall", text=goal, source=["procedures"])
        names = [row["reference"]["id"] for row in found.get("references", ())]
        exact = project.library("execute", operation=names[0], data=request("goal-" + names[0], spec, 4)) if names else {}
        yield (f"goal only: {goal}", f"found {names}, then {exact.get('status')}",
               spec["operation"] in names and exact.get("status") == "VERIFIED")
    project.terminal("prepare", "shim-thickness", data=request("ended", fixture.SHIM, 9))
    project.start("-c", ENDED, str(project.source))
    code, _ = project.terminal("status", "ended")
    error, _ = project.service("eng_sk_status", request_id="ended")
    yield "claim of an ended process", f"exit code {code}, isError {error}", (code, error) == (1, True)
    _, reply = project.service("eng_sk_recall", text="shim")
    yield "operation without a tool", reply["reason"], "eng_sk recall" in reply["reason"]
    _, reply = project.service("eng_sk_status")
    yield "tool call without the request ID", reply["reason"], "request_id" in reply["reason"]
    reply = project.library("execute", operation="status", data=dict(request_id="view", input={}))
    yield "registered entry point from a program", str(reply.get("scope", reply.get("refused"))), reply.get("scope") == "project"
    code, reply = project.terminal("contract", "execute")
    sides = reply["operations"][0]["interfaces"] if code == 0 else {}
    yield ("contract of execute", json.dumps({side: row.get("required") for side, row in sides.items()}) if sides else reply["reason"],
           bool(sides) and all(row["offered"] for row in sides.values()))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", type=Path, default=ROOT)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="host-interface-") as place:
        rows = []
        for name, observed, correct in cases(Project(Path(place).resolve(), args.source.resolve())):
            rows.append(correct)
            print(f"{'correct' if correct else 'WRONG  '}  {name}: {observed}", flush=True)
    print(f"{sum(rows)} of {len(rows)} cases correct")
    return 0 if all(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
