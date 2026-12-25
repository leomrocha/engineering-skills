"""Show how a procedure ends, what its sandbox denies and what a refusal says, in a disposable project with invented data.

    uv run --offline --no-sync python -B benchmarks/host_isolation.py [--source DIRECTORY]

The run starts and stops its own processes only. It uses no network service and no key. `--source` selects another source tree for
a comparison. Exit code 0 means that every case gives the expected result. Exit code 3 means that this host has no sandbox
program and that no case ran.
"""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
PROGRAM = {"linux": "/usr/bin/setpriv", "darwin": "/usr/bin/sandbox-exec"}.get(sys.platform, "")
PROCEDURE = """import json, sys, time
given = json.load(open(sys.argv[1]))
if given["thickness"] < 0:
    open("negative.log", "w").write("negative thickness")
if "record" in given:
    open(given["record"]).read()
if "lines" in given:
    print(" " * given["lines"])
time.sleep(given.get("seconds", 0))
print(json.dumps({"area": given["width"] * given["thickness"]}))
"""


class Project:
    def __init__(self, base, source):
        self.base, self.source, self.folder, self.scratch = base, source, base / "project", base / "scratch"
        self.folder.mkdir()
        self.scratch.mkdir()
        (self.folder / "area.py").write_text(PROCEDURE)
        self.env = dict(HOME=str(base), PATH="/usr/bin:/bin", TMPDIR=str(self.scratch), XDG_STATE_HOME=str(base / "state"),
                        XDG_CONFIG_HOME=str(base / "config"), XDG_CACHE_HOME=str(base / "cache"))

    def start(self, *args, data=None):
        process = subprocess.Popen([sys.executable, "-B", str(self.source / "scripts/eng_sk.py"), *args], cwd=self.folder, env=self.env,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        process.stdin.write(json.dumps(data))
        process.stdin.close()
        process.stdin = None
        return process

    def call(self, *args, data=None):
        out, err = self.start(*args, data=data).communicate()
        return json.loads(out or err)

    def stage(self, name, **fields):
        return self.call("stage", data=dict(dict(
            operation=name, role="mechanical-engineer", entry="area.py", dependencies=[], term=name, source="Invented note", owner="author",
            conditions={}, checks=["area"], cases=[dict(input=dict(width=4, thickness=3), expected=dict(area=12))]), **fields))

    def request(self, ident, **given):
        return dict(request_id=ident, conditions={}, input=dict(dict(width=4, thickness=2), **given))

    def procedures(self):
        rows = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True).stdout.splitlines()
        return [int(row.split()[0]) for row in rows if str(self.scratch) in row and "worker.py" in row]

    def running(self, ident):
        launcher, end = self.start("execute", "area", data=self.request(ident, seconds=20)), time.monotonic() + 30
        while not self.procedures() and time.monotonic() < end:
            time.sleep(0.05)
        return launcher

    def left(self):
        """Wait up to 3 s for the end. Return what stays, and stop it."""
        end = time.monotonic() + 3
        while (self.procedures() or any(self.scratch.iterdir())) and time.monotonic() < end:
            time.sleep(0.05)
        found = self.procedures(), len(list(self.scratch.iterdir()))
        for pid in found[0]:
            os.kill(pid, signal.SIGKILL)
        for folder in list(self.scratch.iterdir()) if found[0] else ():
            subprocess.run(["/bin/rm", "-rf", str(folder)], check=True)
        return f"{len(found[0])} processes, {found[1]} folders"


def cases(project):
    """Yield (case, observed text, correct)."""
    staged = project.stage("area", output_limit=1000)
    project.call("activate", "area", staged["revision"], "--reviewer", "reviewer")
    reply = project.call("execute", "area", data=project.request("normal"))
    yield ("normal run with the name of its sandbox", json.dumps([reply["status"], reply.get("result"), reply.get("isolation")]),
           reply.get("result") == {"area": 8} and reply.get("isolation") == Path(PROGRAM).name)
    (project.base / "record.txt").write_text("invented")
    for name, given, resource in (("write", dict(thickness=-1), "negative.log"),
                                  ("read", dict(record=str(project.base / "record.txt")), "record.txt")):
        reply = project.call("execute", "area", data=project.request(name, **given))
        text = reply["gap"].replace(str(project.base), "FOLDER")
        yield f"denied {name}", " ".join(text.split())[:230], resource in text and "Rule: a procedure" in text and "Traceback" not in text
    reply = project.stage("refusal", definition=dict(goal="Give an area", counterexamples=[
        dict(input=dict(width=4, thickness=-1), reason="a thickness is not negative")]))
    yield ("counterexample that only the sandbox stops", "accepted" if "revision" in reply else reply["reason"][:150],
           "the sandbox stopped the procedure" in reply.get("reason", ""))
    reply = project.call("execute", "area", data=project.request("long", lines=2000))
    yield "output above the limit of 1000 bytes", f"{reply['status']}: {reply.get('gap')}"[:150], "output_limit" in reply.get("gap", "")
    bystander = subprocess.Popen(["/bin/sleep", "300"], start_new_session=True)
    try:
        for number in (signal.SIGTERM, signal.SIGKILL):
            launcher = project.running(number.name)
            launcher.send_signal(number)
            launcher.communicate()
            left = project.left()
            yield f"after {number.name} of the launcher", left, left == "0 processes, 0 folders"
        launcher, began = project.running("cancelled"), time.monotonic()
        status = project.call("cancel", "cancelled")["status"]
        left = project.left()
        launcher.communicate()
        yield (f"after a cancellation: {status}", f"{left}, end of the run after {time.monotonic() - began:.1f} s",
               left == "0 processes, 0 folders" and status == "CANCELLED")
        yield "process of another session", "runs" if bystander.poll() is None else "ended", bystander.poll() is None
    finally:
        bystander.kill()
        bystander.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", type=Path, default=ROOT)
    args = parser.parse_args()
    if not os.access(PROGRAM, os.X_OK):
        print(f"no case ran: this host has no sandbox program {PROGRAM or 'for ' + sys.platform}")
        return 3
    print(f"{sys.platform}, {PROGRAM}")
    rows = []
    with tempfile.TemporaryDirectory() as folder:
        for name, observed, correct in cases(Project(Path(folder).resolve(), args.source.resolve())):
            rows.append(correct)
            print(f"{'correct' if correct else 'WRONG  '}  {name}: {observed}", flush=True)
    print(f"{sum(map(bool, rows))} of {len(rows)} cases correct")
    return 0 if all(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
