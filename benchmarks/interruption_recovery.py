"""Stop a request at its output file, and lose the response of another program, in a disposable project.

    uv run --offline --no-sync python -B benchmarks/interruption_recovery.py [--source DIRECTORY]

Each call goes through `scripts/eng_sk.py` in a fresh process, with invented procedures and an invented editor. The
process ends with SIGKILL at one file replacement. `--source` selects another source tree. Exit code 0 means that every
case gives the expected result.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
# The process ends before or after it replaces the file that STOP names.
STOP = """import os, signal
replace = os.replace
def stop(source, target, **options):
    name, side = os.environ["STOP"].split(":")
    hit = os.path.basename(os.fspath(target)) == name
    if hit and side == "before":
        os.kill(os.getpid(), signal.SIGKILL)
    replace(source, target, **options)
    if hit and side == "after":
        os.kill(os.getpid(), signal.SIGKILL)
os.replace = stop
"""
PROGRAM = """import json, sys
given = json.load(open(sys.argv[1]))
print(json.dumps(dict(value={formula})))
"""
SUBJECTS = {"torque": ("mechanical-engineer", "given['force'] * given['arm']", dict(force=2, arm=3), 6),
            "import-time": ("software-engineer", "given['rows'] / given['rate']", dict(rows=5000, rate=250), 20.0),
            "voltage-drop": ("electrical-engineer", "given['current'] * given['ohms']", dict(current=4, ohms=0.5), 2.0)}


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


class Project:
    def __init__(self, place, source):
        self.source, self.place, self.folder = source, place, place / "project"
        (self.folder / ".engineering-skills").mkdir(parents=True)
        (place / "stop").mkdir()
        (place / "stop/sitecustomize.py").write_text(STOP)
        self.env = dict(os.environ, HOME=str(place), XDG_STATE_HOME=str(place / "state"), XDG_CONFIG_HOME=str(place / "config"))
        for name in ("ENGINEERING_SKILLS_BINDING", "ENGINEERING_SKILLS_RUNTIME"):
            self.env.pop(name, None)

    def call(self, *args, data=None, stop=None):
        env = dict(self.env, **({"PYTHONPATH": str(self.place / "stop"), "STOP": stop} if stop else {}))
        done = subprocess.run([sys.executable, "-B", str(self.source / "scripts/eng_sk.py"), *args], cwd=self.folder, env=env,
                              input=json.dumps(data), capture_output=True, text=True)
        if stop and done.returncode != -signal.SIGKILL:
            raise SystemExit(f"the process did not stop at {stop}: {done.stdout or done.stderr}")
        try:
            return done.returncode, json.loads(done.stdout or done.stderr)
        except ValueError:
            return done.returncode, {}

    def write(self, name, value):
        path = self.folder / name
        path.write_bytes(encode(value))
        path.chmod(0o600)
        return path

    def journal(self):
        return next((self.place / "state/engineering-skills").glob("*/state.json"))

    def add(self, name):
        role, formula, given, value = SUBJECTS[name]
        (self.folder / f"{name}.py").write_text(PROGRAM.format(formula=formula))
        _, receipt = self.call("stage", data=dict(
            operation=name, role=role, entry=f"{name}.py", dependencies=[], term=name.replace("-", " "), source="Invented note",
            owner="author", conditions={"object": "sample 1"}, checks=["value"], cases=[dict(input=given, expected=dict(value=value))]))
        self.call("activate", name, receipt["revision"], "--reviewer", "reviewer")

    def run(self, ident, name, side=None, **changes):
        return self.call("execute", name, stop=side and f"{ident}.json:{side}", data=dict(
            request_id=ident, conditions={"object": "sample 1"}, input=SUBJECTS[name][2] | changes, output_path=f"{ident}.json"))


def outputs(project):
    """Yield (case, observed text, correct) for a request that stops at its output file."""
    for name, (_, _, _, value) in SUBJECTS.items():
        project.add(name)
        project.run(name, name, "after")
        code, shown = project.call("status", name)
        state = shown.get("output_reading", {}).get("state")
        code, reply = project.call("resume", name)
        yield (f"{name}: a stop behind the publication", f"file {state}, resume exit {code}, status {reply.get('status')}",
               (state, code, reply.get("result")) == ("PUBLISHED", 0, dict(value=value)))
    for ident, side, change, expected in (
            ("edited", "after", lambda path: path.write_bytes(b'{"value":1}'), "CHANGED"),
            ("deleted", "after", lambda path: path.unlink(), "ABSENT"),
            ("other-writer", "before", lambda path: path.write_bytes(b'{"value":5}'), "CHANGED")):
        project.run(ident, "torque", side, force=len(ident))
        path = project.folder / f"{ident}.json"
        change(path)
        before = path.read_bytes() if path.exists() else None
        code, reply = project.call("resume", ident)
        state = reply.get("output_reading", {}).get("state")
        kept = (path.read_bytes() if path.exists() else None) == before
        yield (f"{ident}: the file changed after the stop", f"file {state}, kept {kept}, resume exit {code}, "
               f"cause {reply.get('gap') or reply.get('reason')}", (state, kept, code) == (expected, True, 1))
    path = project.folder / "copy.json"
    project.run("copy", "torque", "after", force=70)
    content = path.read_bytes()
    path.unlink()
    path.write_bytes(content)
    code, reply = project.call("resume", "copy")
    yield ("copy: another file with equal bytes", f"resume exit {code}, status {reply.get('status')}", (code, reply.get("status")) == (0, "VERIFIED"))
    code, reply = project.run("torque", "torque", force=9)
    yield ("a request ID with another input", f"exit {code}, {reply.get('reason')}", code == 2 and "input.force" in reply.get("reason", ""))


def effects(project):
    """Yield (case, observed text, correct) for an effect of an editor whose response is lost."""
    scope, sample, output = "sample plate", dict(intent="insert a bracket"), "Bracket receipt"
    phase = dict(id="insert", method="Insert the bracket", output=output, protocol="Read the plate", approval_rule="None",
                 failure_action="Return the missing reading", stop_condition="Stop at this output", prerequisites=[],
                 required_observations=[], reviewer_roles=[], operation="editor-insert", input_versions={"plate": "A"})
    case = dict(version=1, project="sample", request_id="decision-1", revision="R1", purpose="Hold the cable", decision="Is the bracket there?",
                intended_result=output, stop_condition="At the decision", routes=[dict(
                    id="r", kind="procedure", scope=scope, outcome=output, rationale="One effect", first_useful_output=output,
                    stop_condition="At the decision", stages=[phase], targets=["insert"])])
    project.write("case.json", case)
    project.write("versions.json", {"plate": "A"})
    project.write(".engineering-skills/policy.json", dict(stage_control=dict(
        project="sample", operator_uid=os.getuid(), journal=str(project.journal().parent), versions_path="versions.json",
        governed_operations={"editor-insert": "cad"}, reviewer_records={})))
    _, plan = project.call("plan", data=case)
    ref = dict(project="sample", route_id="r", route_revision=1, artifact_revision="R1", stage_id="insert")
    project.call("decide", data=dict(ref, disposition="choose", event_id="choose", case="case.json", scope=scope,
                                     plan_digest=plan["digest"], route_digest=plan["alternatives"][0]["digest"]))
    brackets = []

    def request(ident, target="plate-a", revision=3):
        effect = dict(effect_id=ident, target=dict(document_id=target, revision=revision), payload_digest=digest("bracket 4"))
        expected = dict(target="bracket-4", artifact_revision="R1", checks={"brackets": 1})
        project.call("decide", data=dict(ref, disposition="authorize", event_id="auth-" + ident, scope=scope, request_id=ident,
                                         operation="editor-insert", input_digest=digest(sample), effects=[dict(effect, expected_effect=expected)]))
        pin = dict(ref, authorization_event_id="auth-" + ident)
        project.call("prepare", "editor-insert", data=dict(request_id=ident, input=sample, stage_ref=pin))
        return dict(effect, operation="editor-insert", request_id=ident, stage_ref=pin)

    def insert(handoff):
        """The editor works only after the reply AUTHORIZED."""
        code, reply = project.call("stage-check", data=handoff)
        if reply.get("status") == "AUTHORIZED":
            brackets.append(handoff["target"]["document_id"])
        return code, reply

    def send(handoff, ident, status, count=None):
        observed = dict(target="bracket-4", artifact_revision="R1", values=dict(brackets=count), evidence="reading 1")
        return project.call("stage-result", data=dict(
            {key: handoff[key] for key in ("request_id", "effect_id", "target", "payload_digest")}, handoff_id=ident,
            software_status=status, result_digest=digest(observed), **({} if count is None else dict(observed_effect=observed))))

    first, second = request("first"), request("second")
    ident = insert(first)[1]["handoff_id"]
    code, reply = insert(second)
    yield ("the same effect after a lost response", f"exit {code}, brackets on the plate {brackets.count('plate-a')}",
           (code, brackets.count("plate-a")) == (1, 1))
    code, reply = insert(request("raised", revision=4))
    yield ("the same effect on the next revision of the document", f"exit {code}, brackets on the plate {brackets.count('plate-a')}",
           (code, brackets.count("plate-a")) == (1, 1))
    code, reply = project.call("status", "first")
    row = (reply.get("open_effects") or [{}])[0]
    yield ("the missing fact", str(row.get("missing")), row.get("handoff_id") == ident and "plate-a" in row.get("missing", ""))
    code, _ = insert(request("other", "plate-b"))
    yield "an independent target", f"exit {code}", code == 0
    send(first, ident, "UNKNOWN")
    code, reply = send(first, ident, "PASS", brackets.count("plate-a"))
    status = project.call("status", "first")[1].get("status")
    yield ("a reading of the target after the answer UNKNOWN", f"exit {code}, request {status}", (code, status) == (0, "VERIFIED"))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", type=Path, default=ROOT)
    args = parser.parse_args()
    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="interruption-recovery-") as place:
        project, rows = Project(Path(place).resolve(), args.source.resolve()), []
        for group in (outputs, effects):
            for name, observed, correct in group(project):
                rows.append(correct)
                print(f"{'correct' if correct else 'WRONG  '}  {name}: {observed}", flush=True)
        folder = project.journal().parent
        left = [path for path in folder.rglob("*") if path.name.startswith(("tmp", ".state")) or path.suffix == ".lock" and path.parent != folder]
        size = sum(path.stat().st_size for path in left)
        rows.append(not left)
        print(f"{'WRONG  ' if left else 'correct'}  files of stopped processes: {len(left)}, {size} bytes")
        journal = project.journal().stat().st_size
    print(f"{sum(rows)} of {len(rows)} cases correct, {time.monotonic() - start:.1f} s, journal {journal} bytes")
    return 0 if all(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
