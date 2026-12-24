"""Find, judge and choose a stored procedure by its goal, with invented procedures in a disposable project.

    uv run --offline --no-sync python -B benchmarks/method_selection.py [--source DIRECTORY]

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
SCRIPT = """import json, sys
given = json.load(open(sys.argv[1]))["{source}"]["value"]
print(json.dumps({{"{result}": given * {factor}}}))
"""


def amount(value, unit):
    return dict(value=value, unit=unit)


def contract(name, role, goal, given, result, factor, conditions, **definition):
    (source, unit), (output, output_unit) = given, result
    spec = dict(
        operation=name, role=role, entry=name.replace("-", "_") + ".py", dependencies=[], term=name.replace("-", " "),
        source=f"Invented note for {name}", owner="author", conditions=conditions, checks=[output],
        cases=[dict(input={source: amount(4, unit)}, expected={output: 4 * factor})],
        definition=dict(goal=goal, effects=[], inputs=[dict(name=source, type="number", unit=unit)],
                        outputs=[dict(name=output, type="number", unit=output_unit)], **definition))
    return spec, SCRIPT.format(source=source, result=output, factor=factor)


CLEAN = "The faces are clean."
SHIM = contract("shim-sizing", "mechanical-engineer", "Give the spacer thickness that closes a measured opening",
                ("gap", "mm"), ("shim", "mm"), 0.5, {"joint": "flange"}, prerequisites=[CLEAN])
RETRY = contract("backoff-total", "software-engineer", "Give the longest delay of a repeated table import",
                 ("wait", "ms"), ("total", "ms"), 3, {"service": "import"})
CABLE = contract("cable-drop", "electrical-engineer", "Give the voltage loss along a supply cable",
                 ("current", "mA"), ("drop", "mV"), 5, {})
TABLE = contract("spacer-table", "mechanical-engineer", "Read the spacer thickness for an opening from a table",
                 ("gap", "mm"), ("shim", "mm"), 0.5, {"joint": "flange"})
SPACER = "find the spacer thickness that closes a measured opening"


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

    def find(self, goal, **given):
        return self.call("find", "-", data=dict(goal=goal, **given), script="eng_sk_procedure")

    def add(self, definition):
        spec, script = definition
        (self.folder / spec["entry"]).write_text(script)
        revision = self.call("stage", data=spec)["revision"]
        return revision, self.call("activate", spec["operation"], revision, "--reviewer", "reviewer")


def candidate(reply, ident):
    return next((row for row in reply.get("candidates", []) if row["id"] == ident), {})


def state(reply, ident):
    return candidate(reply, ident).get("applicability", {}).get("state", "no candidate")


def usable(reply):
    return [row["id"] for row in reply.get("usable", [])]


def cases(project):
    """Yield (case, observed text, correct)."""
    miss = project.find(SPACER)
    yield "a goal before a procedure exists", str(miss.get("status")), miss.get("status") == "NO_MATCH"
    revision, receipt = project.add(SHIM)
    named = [row["search"] for row in receipt.get("affected_searches", [])]
    yield "the activation names the earlier miss", f"{len(named)} searches", bool(named) and named == [miss.get("search")]
    for spec in (RETRY, CABLE):
        project.add(spec)
    given = dict(conditions={"joint": "flange"}, input=dict(gap=amount(3, "mm")))
    reply = project.find(SPACER, **given)
    questions = [row["condition"] for row in reply.get("questions", [])]
    yield "an open condition gives a question", f"{state(reply, 'shim-sizing')}, {questions}", (
        state(reply, "shim-sizing") == "open" and questions == [CLEAN] and not usable(reply))
    reply = project.find(SPACER, conditions={"joint": "weld"})
    yield "a different condition", state(reply, "shim-sizing"), state(reply, "shim-sizing") == "excluded"
    answers = [dict(condition=CLEAN, answer=True, evidence="invented inspection note 7")]
    chosen = None
    for goal, ident, conditions, source, data, expected, more in (
        (SPACER, "shim-sizing", {"joint": "flange"}, "gap", amount(3, "mm"), dict(shim=1.5), dict(answers=answers)),
        ("what is the longest delay when a table import is repeated", "backoff-total", {"service": "import"}, "wait",
         amount(2, "s"), dict(total=6000), {}),
        ("voltage loss of a supply cable", "cable-drop", {}, "current", amount(4, "mA"), dict(drop=20), {}),
    ):
        reply = project.find(goal, conditions=conditions, input={source: data}, **more)
        choice = project.call("choose", str(reply.get("search")), ident, "--reason", "it gives the requested quantity",
                              script="eng_sk_procedure")
        chosen = chosen or choice
        result = project.call("execute", ident, data=dict(request_id="run-" + ident, conditions=conditions,
                                                          input={source: data})).get("result")
        yield (f"goal, choice and run: {goal}", f"usable {usable(reply)}, result {json.dumps(result)}",
               usable(reply) == [ident] and choice.get("usable") is True and result == expected)
    _, receipt = project.add(TABLE)
    reply = project.call("searches", str(chosen.get("search")), script="eng_sk_procedure")
    row = reply.get("searches", [{}])[0]
    selection = row.get("selection") or {}
    yield ("a new procedure stands beside the choice", f"{row.get('status')}, choice {selection.get('id')}, "
           f"alternatives {[item['id'] for item in selection.get('alternatives', [])]}, runs {len(selection.get('runs', []))}",
           row.get("status") == "CHANGED" and selection.get("id") == "shim-sizing" and len(selection["runs"]) == 1
           and [item["id"] for item in selection["alternatives"]] == ["spacer-table"])
    project.call("rollback", "shim-sizing", "--to-inactive", "--previous", revision, "--reviewer", "reviewer")
    reply = project.call("searches", str(chosen.get("search")), script="eng_sk_procedure")
    selection = reply.get("searches", [{}])[0].get("selection") or {}
    yield ("a rollback of the chosen revision", str(selection.get("problem")),
           selection.get("id") == "shim-sizing" and selection.get("usable") is False)
    project.call("control", "/eng_sk_skills disable software-engineering")
    reply = project.find("longest delay of a repeated table import", conditions={"service": "import"},
                         input=dict(wait=amount(2, "ms")))
    row = candidate(reply, "backoff-total")
    yield ("a component that the user disabled", str(row.get("authority")),
           row.get("authority", {}).get("state") == "REFUSED" and row["availability"]["available"]
           and state(reply, "backoff-total") == "applies" and not usable(reply))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", type=Path, default=ROOT)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="method-selection-") as place:
        rows = []
        for name, observed, correct in cases(Project(Path(place).resolve(), args.source.resolve())):
            rows.append(correct)
            print(f"{'correct' if correct else 'WRONG  '}  {name}: {observed}", flush=True)
    print(f"{sum(rows)} of {len(rows)} cases correct")
    return 0 if all(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
