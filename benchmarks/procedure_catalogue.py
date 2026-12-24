"""Show what a stored procedure states and how a run treats units, with invented procedures in a disposable project.

    uv run --offline --no-sync python -B benchmarks/procedure_catalogue.py [--source DIRECTORY]

Each call goes through `scripts/eng_sk.py` or `scripts/eng_sk_procedure.py` in a fresh process. `--source` selects
another source tree for a comparison. Exit code 0 means that every case gives the expected result.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
HALF = """import json, sys
gap = json.load(open(sys.argv[1]))["gap"]
gap = gap["value"] if isinstance(gap, dict) else gap
if gap < 0:
    raise SystemExit("a gap is not negative")
print(json.dumps({"shim": gap / 2}))
"""
DELAY = """import json, sys
wait = json.load(open(sys.argv[1]))["wait"]
print(json.dumps({"total": 3 * (wait["value"] if isinstance(wait, dict) else wait)}))
"""
DROP = """import json, sys
current = json.load(open(sys.argv[1]))["current"]
print(json.dumps({"drop": 5 * (current["value"] if isinstance(current, dict) else current)}))
"""


def amount(value, unit):
    return dict(value=value, unit=unit)


def contract(name, role, script, given, result, value, expected, goal):
    source, unit = given
    return dict(
        operation=name, role=role, entry=script, dependencies=[], term=name, source=f"Invented note for {name}",
        owner="author", conditions={}, checks=[result[0]],
        cases=[dict(input={source: amount(value, unit)}, expected={result[0]: expected})],
        definition=dict(goal=goal, effects=[], inputs=[dict(name=source, type="number", unit=unit)],
                        outputs=[dict(name=result[0], type="number", unit=result[1])],
                        interface=dict(revision=1, supports=[1])))


SHIM = contract("shim-thickness", "mechanical-engineer", "half.py", ("gap", "mm"), ("shim", "mm"), 4, 2.0,
                "Give the shim thickness for a measured gap")
RETRY = contract("retry-time", "software-engineer", "delay.py", ("wait", "ms"), ("total", "ms"), 100, 300,
                 "Give the time of three import retries")
CABLE = contract("cable-drop", "electrical-engineer", "drop.py", ("current", "mA"), ("drop", "mV"), 2, 10,
                 "Give the voltage drop of a cable")


class Project:
    def __init__(self, place, source):
        self.source, self.folder = source, place / "project"
        self.folder.mkdir()
        self.env = dict(os.environ, HOME=str(place), XDG_STATE_HOME=str(place / "state"))
        for name in ("ENGINEERING_SKILLS_BINDING", "ENGINEERING_SKILLS_RUNTIME"):
            self.env.pop(name, None)
        for name, script in (("half.py", HALF), ("delay.py", DELAY), ("drop.py", DROP),
                             ("other.py", HALF.replace('"shim"', '"thickness"'))):
            (self.folder / name).write_text(script)
        self.runs = 0

    def call(self, *args, data=None, script="eng_sk"):
        done = subprocess.run([sys.executable, "-B", str(self.source / "scripts" / (script + ".py")), *args],
                              cwd=self.folder, env=self.env, input=json.dumps(data), capture_output=True, text=True)
        try:
            return json.loads(done.stdout or done.stderr)
        except ValueError:
            return dict(status="NO COMMAND", reason=done.stderr.strip().splitlines()[-1:])

    def run(self, operation, **given):
        self.runs += 1
        reply = self.call("execute", operation, data=dict(request_id=f"r{self.runs}", conditions={}, input=given))
        return reply["result"] if reply.get("status") == "VERIFIED" else "refused: " + str(reply.get("gap"))


def cases(project):
    """Yield (case, observed text, correct)."""
    first = {}
    for spec in (SHIM, RETRY, CABLE):
        first[spec["operation"]] = project.call("stage", data=spec)["revision"]
        project.call("activate", spec["operation"], first[spec["operation"]], "--reviewer", "reviewer")
    for name, operation, given, expected in (
        ("1 inch for a gap in mm", "shim-thickness", dict(gap=amount(1, "inch")), dict(shim=12.7)),
        ("2 s for a wait in ms", "retry-time", dict(wait=amount(2, "s")), dict(total=6000)),
        ("0.004 A for a current in mA", "cable-drop", dict(current=amount(0.004, "A")), dict(drop=20)),
        ("5 mm for a gap in mm", "shim-thickness", dict(gap=amount(5, "mm")), dict(shim=2.5)),
        ("5 s for a gap in mm", "shim-thickness", dict(gap=amount(5, "s")), None),
        ("a wait without a unit", "retry-time", dict(wait=5), None),
        ("a text as a current", "cable-drop", dict(current=amount("high", "mA")), None),
    ):
        result = project.run(operation, **given)
        yield name, json.dumps(result), result == expected if expected else str(result).startswith("refused: input")
    wrong = dict(SHIM, definition=dict(SHIM["definition"], counterexamples=[
        dict(input=dict(gap=amount(3, "mm")), reason="this invented gap has no shim")]))
    reply = project.call("stage", data=wrong)
    yield "counterexample that the procedure accepts", reply.get("reason", "stored"), "revision" not in reply
    other = dict(SHIM, entry="other.py", checks=["thickness"],
                 cases=[dict(input=dict(gap=amount(4, "mm")), expected=dict(thickness=2.0))],
                 definition=dict(SHIM["definition"], outputs=[dict(name="thickness", type="number", unit="mm")]))
    revision = project.call("stage", data=other)["revision"]
    reply = project.call("activate", "shim-thickness", revision, "--previous", first["shim-thickness"],
                         "--reviewer", "reviewer")
    yield "another output in the same interface revision", reply.get("reason", "activated"), "revision" not in reply
    reply = project.call("catalogue", "shim-thickness", script="eng_sk_procedure")
    rows = reply.get("procedures", [])
    yield ("catalogue of the stored revisions", f"{len(rows)} rows",
           {row["revision"] for row in rows} == {first["shim-thickness"], revision})
    reply = project.call("show", "retry-time", script="eng_sk_procedure")
    yield ("goal and absent fields of a procedure", f"{reply.get('goal')}; absent: {reply.get('absent')}",
           reply.get("goal") == RETRY["definition"]["goal"] and "steps" in reply.get("absent", [])
           and "effects" not in reply.get("absent", []))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", type=Path, default=ROOT)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="procedure-catalogue-") as place:
        rows = []
        for name, observed, correct in cases(Project(Path(place).resolve(), args.source.resolve())):
            rows.append(correct)
            print(f"{'correct' if correct else 'WRONG  '}  {name}: {observed}", flush=True)
    print(f"{sum(rows)} of {len(rows)} cases correct")
    return 0 if all(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
