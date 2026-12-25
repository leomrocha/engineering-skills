"""Reuse the finished steps of a procedure and find the usable part of a plan, in a disposable project.

    uv run --offline --no-sync python -B benchmarks/partial_reuse.py [--source DIRECTORY]

Each call goes through `scripts/eng_sk.py` or `scripts/eng_sk_procedure.py` in a fresh process, with invented
procedures. `--source` selects another source tree. A tree that refuses a step with its own file runs the same
calculation as one file with stated steps. Exit code 0 means that every case gives the expected result.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
WAIT = 3.0  # Seconds of the first step of each procedure. A run below this time did not repeat the step.
LOAD = "import json, sys, time\ngiven = json.load(open(sys.argv[1]))\nused = given.get('steps', {})\n"


def amount(value, unit):
    return dict(value=value, unit=unit)


def step(ident, action, inputs, needs, output, formula, check=None):
    return dict(id=ident, action=action, inputs=inputs, needs=needs, output=output, formula=formula, check=check)


# Three invented procedures. {name} is an input and [step] the result of an earlier step.
PLATE = ("plate-load", "mechanical-engineer", "Give the permitted load of a plate with a hole",
         dict(width=amount(100, "mm"), thickness=amount(10, "mm"), stress=amount(200, "MPa"), hole=amount(20, "mm")), [
             step("area", "Compute the gross section area.", ["width", "thickness"], [], "area", "{width} * {thickness}"),
             step("load", "Compute the gross load.", ["stress"], ["area"], "load", "[area] * {stress}"),
             step("net", "Reduce the load for the hole.", ["width", "hole"], ["load"], "net",
                  "[load] * (1 - {hole} / {width})", ("{hole} >= {width}", "the hole is larger than the plate"))], 160000.0)
IMPORT = ("import-time", "software-engineer", "Give the time of a table import",
          dict(rows=amount(5000, "count"), delay=amount(20, "ms")), [
              step("batches", "Count the batches of 500 rows.", ["rows"], [], "batches", "{rows} / 500"),
              step("total", "Add the delay of each batch.", ["delay"], ["batches"], "total", "[batches] * {delay}")], 200.0)
CABLE = ("cable-loss", "electrical-engineer", "Give the lost power of a supply cable",
         dict(length=amount(10, "m"), current=amount(2, "A")), [
             step("ohms", "Compute the resistance of the conductor.", ["length"], [], "ohms", "{length} * 0.5"),
             step("loss", "Compute the lost power.", ["current"], ["ohms"], "loss", "[ohms] * {current} ** 2")], 20.0)


def program(steps):
    """Write one file for these steps. A step that runs alone reads the earlier results from its input."""
    text = LOAD
    for row in steps:
        names = {name: f"given['{name}']['value']" for name in row["inputs"]}
        fill = lambda source: source.format(**names)
        formula = fill(row["formula"])
        for name in row["needs"]:
            formula = formula.replace(f"[{name}]", f"used['{name}']['{name}']")
        if row["check"]:
            text += f"if {fill(row['check'][0])}:\n    raise SystemExit({row['check'][1]!r})\n"
        text += ("" if row["needs"] else f"time.sleep({WAIT})\n") + f"used['{row['id']}'] = {{'{row['output']}': {formula}}}\n"
    return text + f"print(json.dumps(used['{steps[-1]['id']}']))\n"


class Project:
    def __init__(self, place, source):
        self.source, self.folder = source, place / "project"
        self.folder.mkdir()
        self.env = dict(os.environ, HOME=str(place), XDG_STATE_HOME=str(place / "state"), XDG_CONFIG_HOME=str(place / "config"))
        for name in ("ENGINEERING_SKILLS_BINDING", "ENGINEERING_SKILLS_RUNTIME"):
            self.env.pop(name, None)

    def call(self, *args, data=None, script="eng_sk"):
        done = subprocess.run([sys.executable, "-B", str(self.source / "scripts" / (script + ".py")), *args],
                              cwd=self.folder, env=self.env, input=json.dumps(data), capture_output=True, text=True)
        try:
            return json.loads(done.stdout or done.stderr)
        except ValueError:
            return dict(status="NO COMMAND")

    def add(self, known):
        name, role, goal, given, steps, expected = known
        entry = f"{steps[-1]['id']}.py"
        spec = dict(operation=name, role=role, entry=entry, dependencies=[f"{row['id']}.py" for row in steps[:-1]],
                    term=name.replace("-", " "), source="Invented note", owner="author", conditions={"object": "sample 1"},
                    checks=[steps[-1]["output"]], cases=[dict(input=given, expected={steps[-1]["output"]: expected})],
                    definition=dict(goal=goal, effects=[], outputs=[dict(name=steps[-1]["output"], type="number")],
                                    inputs=[dict(name=key, type="number", unit=value["unit"]) for key, value in given.items()],
                                    steps=[dict(id=row["id"], action=row["action"], entry=f"{row['id']}.py", inputs=row["inputs"],
                                                needs=row["needs"], outputs=[dict(name=row["output"], type="number")])
                                           for row in steps]))
        for row in steps:
            (self.folder / f"{row['id']}.py").write_text(program([row]))
        receipt = self.call("stage", data=spec)
        if "revision" not in receipt:
            spec["definition"]["steps"] = [dict(id=row["id"], action=row["action"]) for row in steps]
            spec["dependencies"] = []
            (self.folder / entry).write_text(program(steps))
            receipt = self.call("stage", data=spec)
        self.call("activate", name, receipt["revision"], "--reviewer", "reviewer")

    def run(self, ident, known, **changes):
        return self.call("execute", known[0], data=dict(request_id=ident, conditions={"object": "sample 1"},
                                                        input=known[3] | changes))


def states(reply):
    return [row["state"] for row in reply.get("steps", [])]


def cases(project):
    """Yield (case, observed text, correct)."""
    for known in (PLATE, IMPORT, CABLE):
        project.add(known)
    failed = project.run("plate-1", PLATE, hole=amount(120, "mm"))
    found = failed.get("failed_step", {})
    yield ("the third step refuses its input", f"step {found.get('id')}, condition {found.get('condition')}, "
           f"completed {found.get('completed')}", (found.get("id"), found.get("condition"), found.get("completed"))
           == ("net", "the hole is larger than the plate", ["area", "load"]))
    for name, known, changes, expected in (
            ("a corrected input after the failure", PLATE, {}, 160000.0),
            ("an import with another delay", IMPORT, dict(delay=amount(1, "s")), 10000.0),
            ("a cable with another current", CABLE, dict(current=amount(4000, "mA")), 80.0)):
        if known is not PLATE:
            project.run(known[0] + "-1", known)
        reply = project.run(known[0] + "-2", known, **changes)
        result, seconds = (reply.get("result") or {}).get(known[4][-1]["output"]), reply.get("elapsed_s", 0)
        yield (name, f"result {result}, first step repeated: {'yes' if seconds >= WAIT else 'no'}, steps {states(reply)}",
               result == expected and seconds < WAIT and states(reply)[0] == "reused" and states(reply)[-1] == "verified")
    project.call("prepare", "plate-load", data=dict(request_id="plate-3", conditions={"object": "sample 1"},
                                                    input=PLATE[3] | dict(hole=amount(30, "mm"))))
    shown = states(project.call("inspect", "plate-3", script="eng_sk_procedure"))
    yield "the steps of a request before its run", str(shown), shown == ["reusable", "reusable", "to_run"]
    reply = project.call("find", "gross section area", script="eng_sk_procedure")
    row = next((row for row in reply.get("partial", []) if row["step"] == "area"), {})
    values = [item["result"] for item in row.get("results", [])]
    yield "a goal that one step answers", f"step {row.get('step')}, results {values}", values == [dict(area=1000)]
    common = dict(protocol="p", approval_rule="a", failure_action="f", stop_condition="s", scope="s", source_refs=["note"])
    plan = project.call("plan", data=dict(
        version=1, project="sample", request_id="plan-1", revision="A", purpose="repair", decision="repair or replace",
        intended_result="report", stop_condition="s", evidence=[dict(id="note", revision=1, applicable=True)],
        procedures=[dict(common, id="measure", method="gauge", output="readings"),
                    dict(common, id="write", method="form", output="report", prerequisites=["measure", "assess"])]))
    row = (plan.get("partial") or [{}])[0]
    yield ("a plan with an absent stage", f"usable {row.get('usable')}, open {[item['id'] for item in row.get('open', [])]}, "
           f"waiting {row.get('waiting')}", (row.get("usable"), row.get("waiting")) == (["measure"], ["write"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", type=Path, default=ROOT)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="partial-reuse-") as place:
        rows = []
        for name, observed, correct in cases(Project(Path(place).resolve(), args.source.resolve())):
            rows.append(correct)
            print(f"{'correct' if correct else 'WRONG  '}  {name}: {observed}", flush=True)
    print(f"{sum(rows)} of {len(rows)} cases correct")
    return 0 if all(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
