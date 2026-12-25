"""Change one input of a route, name the affected and the unaffected stages, and keep the result of an unaffected stage.

    uv run --offline --no-sync python -B benchmarks/change_impact.py [--source DIRECTORY]

Each call goes through `scripts/eng_sk.py` in a fresh process of a disposable project, with invented procedures. `--source`
selects another source tree. Exit code 0 means that every case gives the expected result. The program of each stage adds a
random mark to its result, so an equal mark proves that it did not run again.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from harness.state import digest  # noqa: E402

PROGRAM = "import json, os, sys\nx = json.load(open(sys.argv[1]))['x']\nprint(json.dumps(dict(value={formula}, mark=os.urandom(8).hex())))\n"
# The first stage gives the second one its input. The third stage is independent. The last stage needs the second and the third one.
SUBJECTS = {"beam": ("load", "strength", "finish", "report"), "cable": ("current", "drop", "colour", "report"),
            "table": ("read", "join", "names", "report")}


class Project:
    def __init__(self, place, source, names, mode="local"):
        self.source, self.folder, self.names, self.route, self.calls, self.seconds = source, place / "project", names, 0, 0, 0
        (self.folder / ".engineering-skills").mkdir(parents=True)
        self.env = {key: value for key, value in os.environ.items() if not key.startswith("ENGINEERING_")}
        self.env.update(HOME=str(place), XDG_STATE_HOME=str(place / "state"), XDG_CONFIG_HOME=str(place / "config"))
        journal = place / "state/engineering-skills" / digest([str(os.getuid()), str(self.folder)])
        self.write(".engineering-skills/policy.json", dict(stage_control=dict(
            project="demo", operator_uid=os.getuid(), journal=str(journal), versions_path="versions.json",
            governed_operations=dict.fromkeys(names, mode), reviewer_records={})))

    def write(self, name, value):
        path = self.folder / name
        path.write_text(value if isinstance(value, str) else json.dumps(value))
        path.chmod(0o600)

    def call(self, *args, data=None):
        begin = time.perf_counter()
        done = subprocess.run([sys.executable, "-B", str(self.source / "scripts/eng_sk.py"), *args],
                              cwd=self.folder, env=self.env, input=json.dumps(data), capture_output=True, text=True)
        self.calls, self.seconds = self.calls + 1, self.seconds + time.perf_counter() - begin
        try:
            return json.loads(done.stdout or done.stderr)
        except ValueError:
            return dict(status="CRASH", reason=done.stderr.strip().splitlines()[-1])

    def procedure(self, name):
        self.write(name + ".py", PROGRAM.format(formula="x * 2"))
        receipt = self.call("stage", data=dict(
            operation=name, role="mechanical-engineer", entry=name + ".py", term=name, source="Invented note", owner="author", aliases=[],
            conditions={}, checks=["value"], cases=[dict(input=dict(x=1), expected=dict(value=2))],
            calculation=dict(access="read-only", deterministic=True, inputs=["x"], assumptions={}, formula="value = 2 x", result_reference="value")))
        self.call("activate", name, receipt["revision"], "--reviewer", "reviewer")

    def choose(self, version):
        self.route += 1
        needs = {self.names[1]: self.names[:1], self.names[-1]: self.names[1:3]} if len(self.names) == 4 else {}
        inputs = {self.names[0]: {"first": version}, **({self.names[2]: {"side": "A"}} if len(self.names) == 4 else {})}
        stages = [dict(id=name, operation=name, method="Calculate " + name, output=name, protocol="Invented protocol", approval_rule="None",
                       failure_action="Return the missing observation", stop_condition="Stop at this output", reviewer_roles=[],
                       required_observations=[], prerequisites=list(needs.get(name, ())), input_versions=inputs.get(name, {}))
                  for name in self.names]
        self.write("versions.json", dict(first=version, side="A"))
        self.write("case.json", dict(
            version=1, project="demo", request_id="case", revision="R1", purpose="check the part", decision="release the part",
            intended_result=self.names[-1], stop_condition="At the decision", routes=[dict(
                id="main", revision=self.route, kind="procedure", scope="part", outcome=self.names[-1], rationale="Invented",
                first_useful_output=self.names[0], stop_condition="At the decision", stages=stages, targets=[self.names[-1]])]))
        plan = self.call("plan", "case.json")
        self.decide(self.names[-1], "choose", f"choose-{self.route}", case="case.json", plan_digest=plan["digest"],
                    route_digest=plan["alternatives"][0]["digest"])

    def decide(self, stage, disposition, event, **more):
        return self.call("decide", data=dict(self.ref(stage), scope="part", disposition=disposition, event_id=event, **more))

    def ref(self, stage):
        return dict(project="demo", route_id="main", route_revision=self.route, artifact_revision="R1", stage_id=stage)

    def permit(self, name, x, effects=()):
        ident, given = f"{name}-{self.route}", dict(x=x)
        self.decide(name, "authorize", "permit-" + ident, operation=name, request_id=ident, input_digest=digest(given), effects=list(effects))
        return dict(request_id=ident, input=given, stage_ref=dict(self.ref(name), authorization_event_id="permit-" + ident))

    def run(self, name, x):
        return self.call("execute", name, data=self.permit(name, x))


def changed_input(subject, project):
    """Yield (case, observed text, correct, uses expected, uses seen)."""
    first, second, side, last = project.names
    for name in project.names:
        project.procedure(name)
    project.choose("A")
    before = {name: project.run(name, 3) for name in project.names}

    def view(title):
        task = project.call("status", f"{last}-1", "--detail", "task")
        affected, unaffected = ([row["stage"] for row in task.get(name, ())] for name in ("impact", "unaffected"))
        coverage = task.get("impact_coverage", {})
        text = f"affected {affected}, unaffected {unaffected}, run again {coverage.get('rerun')}, retained {coverage.get('retained')}"
        yield (f"{subject}: {title}", text, (affected, unaffected, coverage.get("rerun"), coverage.get("retained"))
               == ([first, second, last], [side], [first, second, last], [side]), 0, 0)

    project.write("versions.json", dict(first="B", side="A"))
    yield from view(f"version B of the input of {first}")
    project.choose("B")
    yield from view("the new route revision")
    after = {name: project.run(name, 3 if name == side else 5) for name in project.names}
    same = [name for name in project.names if after[name].get("result") == before[name]["result"]]
    source = after[side].get("calculation_record", {}).get("reused_from", {})
    values = [after[name].get("result", {}).get("value") for name in project.names]
    failed = "".join(f", {name} {row.get('status')}: {row.get('reason') or row.get('gap')}"
                     for name, row in after.items() if "result" not in row)
    yield (f"{subject}: the stages of the new route revision",
           f"values {values}, same result {same}, source {source.get('request_id')} of route revision {source.get('route_revision')}{failed}",
           (values, same, source.get("route_revision")) == ([10, 10, 6, 10], [side], 1), 1, len(same))


def requested_value(project):
    project.choose("A")
    target = dict(document_id="editor", revision=1)
    effects = [dict(effect_id="colour", target=target, payload_digest="a" * 64),
               dict(effect_id="load", target=target, payload_digest="a" * 64, expected_effect=dict(
                   target="bracket", artifact_revision="R1", checks=dict(load=dict(value=5, unit="kN"))))]
    given = project.permit("cut", 1, effects)
    project.call("prepare", "cut", data=given)
    seen = dict(target="bracket", artifact_revision="R1", values=dict(load=dict(value=5000, unit="N")), evidence="readback 1")
    for effect in effects:
        own = {key: effect[key] for key in ("effect_id", "target", "payload_digest")}
        hand = project.call("stage-check", data=dict(own, request_id=given["request_id"], operation="cut", stage_ref=given["stage_ref"]))
        reply = project.call("stage-result", data=dict(
            own, request_id=given["request_id"], handoff_id=hand["handoff_id"], software_status="PASS", result_digest=digest(seen),
            **(dict(observed_effect=seen) if "expected_effect" in effect else {})))
        if "expected_effect" in effect:
            check = reply.get("effect_check", {}).get("status")
            yield "effect: 5 kN requested, 5000 N observed", f"{check}", check == "VERIFIED", 0, 0
        else:
            named = reply.get("effects_without_value_check")
            yield "effect: no requested value", f"effects without a value check {named}", named == ["colour"], 0, 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", type=Path, default=ROOT)
    source, rows, calls, seconds, size = parser.parse_args().source.resolve(), [], 0, 0, 0
    parts = [(names, "local", lambda project, name=name: changed_input(name, project)) for name, names in SUBJECTS.items()]
    for names, mode, cases in [*parts, (("cut",), "cad", requested_value)]:
        with tempfile.TemporaryDirectory(prefix="change-impact-") as place:
            project = Project(Path(place).resolve(), source, names, mode)
            for name, observed, correct, expected, used in cases(project):
                rows.append((correct, expected, used))
                print(f"{'correct' if correct else 'WRONG  '}  {name}: {observed}", flush=True)
            calls, seconds = calls + project.calls, seconds + project.seconds
            size += sum(path.stat().st_size for path in (Path(place) / "state").rglob("state.json"))
    runs = 8 * len(SUBJECTS)
    used = sum(row[2] for row in rows)
    print(f"{runs} authorized stage requests: {runs - used} runs of a program, {used} of {sum(row[1] for row in rows)} expected uses of a "
          f"stored result. {calls} commands, {seconds:.1f} s, {size} bytes of stored state.")
    print(f"{sum(row[0] for row in rows)} of {len(rows)} cases correct")
    return 0 if all(row[0] for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
