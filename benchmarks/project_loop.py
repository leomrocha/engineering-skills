"""Show how the memory and the knowledge bases of a project improve from one task to the next, with invented projects.

    uv run --offline --no-sync python -B benchmarks/project_loop.py [--source DIRECTORY]

Three projects: a machine part, a printed 3D model and a subject knowledge base. In each one a first task stores its result, the user
corrects it, and a second task about the same object asks the memory first. A step is one call of the memory or one trial of a value.
The tasks follow a fixed rule and no model runs: the count shows the calls that the stored result saves, and no quality of an answer.
`--source` selects another source tree for a comparison.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from task_recall import ROOT, Project, context

# object, unit, values that a task without memory tries in this order, first stored value, right value, values of two sources that disagree
SUBJECTS = {
    "mechanics": ("Conveyor shaft seat", "um", [4, 8, 25, 12, 18], 25, 18, (6, 9)),
    "3D model": ("Lamp bracket shell", "mm", [1.2, 1.6, 3.2, 2.0, 2.4], 3.2, 2.4, (0.8, 1.0)),
    "subject knowledge base": ("Peat moss sample", "pH", [7.0, 6.5, 5.5, 5.0, 4.5], 5.5, 4.5, (3.9, 4.2)),
}
CAUSE = "the first reading used the wrong reference"
STEPS = [{"run": "read-drawing --part"}, {"run": "measure --repeat 3"}]


def workshop(place, source):
    project = Project(place, source, ())
    project.env["XDG_CONFIG_HOME"] = str(place / "config")
    return project


def task(project, name, values, right, recall):
    """The steps until the right value. With recall, the first call reads the memory, and its values without `replaced_by` come first."""
    steps, order = 0, list(values)
    if recall:
        steps = 1
        items = project.run("recall", f"Set the {name}.").get("context", {}).get("reported_work", {}).get("items", ())
        known = [float(re.search(r"is ([\d.]+) ", row["result"])[1]) for row in items if not row.get("replaced_by") and row.get("result")]
        order = [*known, *order]
    for value in order:
        steps += 1
        if value == right:
            return steps
    return None


def subject(place, source, label):
    name, unit, values, first, right, claims = SUBJECTS[label]
    project, other = workshop(place / "first", source), workshop(place / "claims", source)
    result = lambda value: f"The value is {value} {unit}."
    record = lambda ident, value, **more: project.run("record", event=dict(id=ident, object=name, result=result(value), **more))
    alone = task(project, name, values, right, False)
    record("first", first, steps=STEPS)
    told = context(project.run("hook", event=dict(
        hook_event_name="UserPromptSubmit", prompt=f"You used the wrong value for the {name}: it is {right} {unit}.")))
    record("second", right, replaces="first", steps=STEPS, failures=[dict(failure="wrong value", cause=CAUSE, correction="read the label")])
    project.run("record", event=dict(id="first", commit="0a1b2c3"))     # the earlier record gets its commit later, and is the newest one
    second = task(project, name, values, right, True)
    found = project.run("recall", f"Review the {name}.").get("context", {}).get("reported_work", {}).get("items", ())
    marks = [(row["task"], [later["task"] for later in row.get("replaced_by", ())]) for row in found]
    record("third", first, failures=[dict(failure="wrong value again", cause=CAUSE[0].upper() + CAUSE[1:] + ".")])
    proposals = {row["kind"]: row["count"] for row in project.run("workflow-usage").get("proposals", ())}
    for ident, value in zip(("source-a", "source-b"), claims):
        other.run("record", event=dict(id=ident, object=name, result=result(value)))
    both = other.run("recall", f"Review the {name}.").get("context", {}).get("reported_work", {}).get("items", ())
    return [
        ("steps without the memory, steps of the second task", [alone, second], [5, 2]),
        ("the message of the user asks for a record", "store_correction" in json.dumps(told), True),
        ("the later result first, the earlier one marked", marks, [("reported:second", []), ("reported:first", ["reported:second"])]),
        ("proposals from repeated work", proposals, dict(rule=2, script=2)),
        ("two claims that disagree stay without a mark", sorted((row["result"], "replaced_by" in row) for row in both),
         sorted((result(value), False) for value in claims)),
    ]


def bases(place, source):
    """Two knowledge bases: one of the project and one of its neighbour."""
    project = workshop(place, source)
    run = lambda program, *words: subprocess.run([sys.executable, "-B", str(source / "kb" / program), *map(str, words)],
                                                 cwd=place, env=project.env, capture_output=True, text=True, timeout=120)
    for path in (project.folder / "kb/mosses/mosses.sqlite3", place / "neighbour/theirs.sqlite3"):
        path.parent.mkdir(parents=True)
        run("ontology.py", "--db", path, "init").check_returncode()
    (project.folder / ".engineering-skills").mkdir(exist_ok=True)
    (project.folder / "catalogue.json").write_text(json.dumps(dict(mosses="kb/mosses/mosses.sqlite3", theirs="../neighbour/theirs.sqlite3")))
    (project.folder / ".engineering-skills/data.json").write_text(json.dumps(dict(catalog="catalogue.json")))
    targets = run("improve.py", "--root", project.folder, "targets")
    gaps = run("gaps.py", "--project", project.folder)
    reply = json.loads(targets.stdout) if not targets.returncode else {}
    return [
        ("targets from the catalogue", [row["db"] for row in reply.get("kbs", ())], ["kb/mosses/mosses.sqlite3"]),
        ("the base of the neighbour stays out", [row["name"] for row in reply.get("left_out", ())], ["theirs"]),
        ("gaps of the project", [row["kb"] for row in json.loads(gaps.stdout)] if not gaps.returncode else None, ["mosses"]),
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", type=Path, default=ROOT)
    source, right, total = parser.parse_args().source.resolve(), 0, 0
    with tempfile.TemporaryDirectory() as folder:
        place = Path(folder).resolve()
        groups = {label: subject(place / str(number), source, label) for number, label in enumerate(SUBJECTS)}
        groups["knowledge bases of a project"] = bases(place / "bases", source)
    for label, cases in groups.items():
        print(label)
        for name, value, expected in cases:
            print(f"  {'ok ' if value == expected else 'BAD'} {name}: {value}")
            right, total = right + (value == expected), total + 1
    print(f"{right} of {total} cases correct", file=sys.stderr)
    return 0 if right == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
