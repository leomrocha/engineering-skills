"""Show where the recorded work of an agent outside the launcher appears later, with invented records.

    uv run --offline --no-sync python -B benchmarks/reported_work.py [--source DIRECTORY]

Each case runs `scripts/eng_sk.py` in a fresh process, in a disposable project. `--source` selects another source tree for a
comparison.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from task_recall import ROOT, Project, context

OBJECT = "Harbor gate winch"
CAUSE = "the limit switch reads the raw count and not the angle"
CORRECTION = "convert the count with the gear ratio"
REFUTED = "a gate at 0 degrees gives no movement"
WORK = dict(
    id="winch-angle", object=OBJECT, goal="Stop the gate at 90 degrees", kind="correction", files=["src/winch.py"],
    result="The gate stops at 90 degrees.",
    checks=dict(passed=["test_winch, 4 of 4"], failed=[]),
    failures=[dict(failure="the gate stops at 12 degrees", cause=CAUSE, correction=CORRECTION), "the log is empty"],
    decisions=[dict(decision="keep the switch", reason="the angle sensor has no reading below 5 degrees")],
    counterexamples=[dict(reason=REFUTED, input={"angle": 0})], open_points=["no test with a load"])
START = """
import sys
from pathlib import Path
from harness.session_start import recorded_work
print(recorded_work(Path.cwd()))
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT)
    source = parser.parse_args().source.resolve()
    with tempfile.TemporaryDirectory() as folder:
        place = Path(folder).resolve()
        project = Project(place, source, ())
        project.env["XDG_CONFIG_HOME"] = str(place / "config")
        request = f"Audit the {OBJECT}."
        first = project.run("record", event=WORK)
        again = project.run("record", event=WORK)
        second = project.run("record", event=dict(id="winch-angle", commit="0a1b2c3"))
        ident = first.get("id", "reported:winch-angle")
        shown = project.run("status", ident)
        stored = [row["record"]["revisions"] for row in project.run("status", ident, "--detail", "record").get("records", ())]
        found = project.run("recall", request).get("context", {})
        items = found.get("reported_work", {}).get("items", ())
        groups = found.get("failures", {}).get("groups", {}).get("items", ())
        prompt = json.dumps(context(project.run("hook", event=dict(hook_event_name="UserPromptSubmit", prompt=request))))
        handed = json.dumps(project.run("delegate", event=dict(
            request=request, task="Audit the winch.", inputs=[], outputs=[])).get("assignment", {}))
        start = subprocess.run([sys.executable, "-B", "-c", START], cwd=project.folder, text=True, capture_output=True, check=True,
                               env=dict(project.env, PYTHONPATH=str(source))).stdout
        fields = [row["field"] for row in first.get("missing", ())]
        cases = [
            ("first record", [first.get(key) for key in ("status", "revision", "state", "authority")], ["REPORTED", 1, "RECORDED", "NONE"]),
            ("absent information has a name", [name in fields for name in ("commit", "date", "checks.not_run", "failures[1].cause")], [True] * 4),
            ("same call again", again.get("state"), "UNCHANGED"),
            ("correction", [second.get("revision"), second.get("state")], [2, "CORRECTED"]),
            ("present record joins both revisions", [shown.get("commit"), shown.get("result")], ["0a1b2c3", WORK["result"]]),
            ("both revisions stay", [len(rows) for rows in stored], [2]),
            ("recall by the object", [(row["status"], row["task"], row["authority"]) for row in items], [("REPORTED", ident, "NONE")]),
            ("cause with its correction", [row.get("corrections") for row in groups if row["cause"] == CAUSE], [[CORRECTION]]),
            ("failure without a cause", [row.get("failures") for row in groups if row["cause"] is None], [["the log is empty"]]),
            ("no verified result", found.get("earlier_work", {}).get("total"), 0),
            ("prompt hook", [part in prompt for part in ("REPORTED", CAUSE)], [True, True]),
            ("start text", [part in start for part in ("REPORTED", CAUSE, REFUTED)], [True] * 3),
            ("delegated part", [part in handed for part in ("REPORTED", CAUSE, CORRECTION)], [True] * 3),
        ]
    for name, value, expected in cases:
        print(f"{'ok ' if value == expected else 'BAD'} {name}: {value}")
    correct = sum(value == expected for _, value, expected in cases)
    print(f"{correct} of {len(cases)} cases correct", file=sys.stderr)
    return 0 if correct == len(cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
