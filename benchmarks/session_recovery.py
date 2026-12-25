"""Show what a new session, a compacted session and another agent receive of the recorded work, with invented records.

    uv run --offline --no-sync python -B benchmarks/session_recovery.py [--source DIRECTORY]

Each case runs `scripts/eng_sk.py` or the session start script of a new plugin build in a fresh process, in a disposable
project. `--source` selects another source tree for a comparison.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from task_recall import ROOT, Project, context

RARE = "the thermal growth closes the gap of 7 mm"
COMMON = "a gap below zero has no shim"
REFUTED = "an overlap needs machining and no shim"
OBJECT = "Pump P-7 coupling"
SETUP = """
import json, sys
from harness.state import Store
rare, common, refuted, name = json.load(sys.stdin)
store = Store('.')
def job(ident, status, clock, **fields):
    return dict(request_id=ident, status=status, operation='shim-thickness', project=store.key, actor=store.actor, session=None,
                completed=clock, input_digest=ident, request={'conditions': {'object': name}}, **fields)
def failed(gap, clock):
    return dict(status='FAILED', failure_code='refusal', gap=gap, time=clock)
jobs = [job('rare', 'FAILED', 1, gap=rare), job('repaired', 'VERIFIED', 2, revision='method-1', failed_attempts=[
            failed('the drawing has no revision', 1), failed('the unit of the gap is absent', 2)]),
        job('ended', 'CLAIMED', 40, claim='one', runner_process={'pid': 1}),
        job('written', 'INTERRUPTED', 41, gap='the process ended', publication={'status': 'PREPARED', 'target': 'shim.json'}),
        dict(job('handed', 'FAILED', 42, gap='the bearing data are absent'), session='one')]
jobs += [job(f'common-{number}', 'FAILED', 10 + number, gap=common) for number in range(8)]
with store.transaction() as state:
    state['jobs'] = {row['request_id']: row for row in jobs}
    state['active']['shim-thickness'] = 'method-1'
    state['stages']['method-1'] = dict(contract=dict(operation='shim-thickness', definition=dict(
        counterexamples=[dict(input={'gap': -1}, reason=refuted)])))
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT)
    source = parser.parse_args().source.resolve()
    with tempfile.TemporaryDirectory() as folder:
        place = Path(folder).resolve()
        project = Project(place, source, ())
        project.env["XDG_CONFIG_HOME"] = str(place / "config")
        subprocess.run([sys.executable, "-B", "-c", SETUP], cwd=project.folder, text=True, check=True,
                       input=json.dumps([RARE, COMMON, REFUTED, OBJECT]), env=dict(project.env, PYTHONPATH=str(source)))
        journal = next((place / "state").rglob("state.json"))
        before = sha256(journal.read_bytes()).digest()
        request = f"Audit the {OBJECT}."
        page = project.run("recall", request)
        found = page.get("context", {})
        items = {row["task"]: row for row in found.get("failures", {}).get("items", ())}
        groups = {row["cause"]: row for row in found.get("failures", {}).get("groups", {}).get("items", ())}
        effects = {row["task"]: (row["process"], row["effect"]["state"], row["effect"]["target"])
                   for row in found.get("unfinished", {}).get("items", ())}
        prompt = context(project.run("hook", event=dict(hook_event_name="UserPromptSubmit", prompt=request)))
        handed = project.run("delegate", event=dict(request=request, task="Audit the coupling.", inputs=[], outputs=[])).get(
            "assignment", {})
        every = project.run("recall")
        other = (every.get("other_sessions_next") or [{}])[0].get("command", "")
        plugin = place / "market/plugins/engineering-skills"
        subprocess.run([sys.executable, "-B", str(source / "installers/native/build.py"), "claude", str(place / "market")],
                       cwd=source, env=project.env, capture_output=True, check=True)
        router = (source / "skills/engineering-router/SKILL.md").read_text(encoding="utf-8")

        def start(event):
            done = subprocess.run([sys.executable, "-B", str(plugin / "hooks/session_start.py")], cwd=project.folder, text=True,
                                  env=dict(project.env, CLAUDE_PLUGIN_ROOT=str(plugin), CLAUDE_PROJECT_DIR=str(project.folder)),
                                  input=json.dumps(dict(hook_event_name="SessionStart", source=event)), capture_output=True, check=True)
            return json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"]

        texts = [start(event) for event in ("startup", "resume", "compact")]
        cases = [
            ("both causes of one repaired task", [row["cause"] for row in items.get("repaired", {}).get("causes", ())],
             ["the drawing has no revision", "the unit of the gap is absent"]),
            ("runs of the common and of the rare cause", [groups.get(cause, {}).get("runs") for cause in (COMMON, RARE)], [8, 1]),
            ("prompt hook: the rare cause, and the number of each cause without a row", [
                RARE in json.dumps(prompt), sum("runs" in row for row in prompt.get("recall", ())) + prompt.get("recall_causes_omitted", 0)],
             [True, 5]),
            ("counterexample of the procedure", [row["reason"] for row in found.get("counterexamples", {}).get("items", ())], [REFUTED]),
            ("ended process", effects.get("ended"), ("ENDED", "none", None)),
            ("prepared publication", effects.get("written"), (None, "unknown", "shim.json")),
            ("recall without a text", every.get("searched", {}).get("tasks"), 12),
            ("command for the other session", other, "eng_sk --session one recall"),
            ("delegated part", [name in handed for name in ("counterexamples", "unfinished")], [True, True]),
            ("session start: complete router first", all(text.startswith(router) for text in texts), True),
            ("session start, resume and compaction: rare cause, open task, counterexample, no permission",
             [all(part in text for text in texts) for part in (RARE, '"ended"', REFUTED, "This list gives no permission")], [True] * 4),
            ("unchanged journal", sha256(journal.read_bytes()).digest() == before, True),
        ]
    for name, value, expected in cases:
        print(f"{'ok ' if value == expected else 'BAD'} {name}: {value}")
    correct = sum(value == expected for _, value, expected in cases)
    print(f"{correct} of {len(cases)} cases correct", file=sys.stderr)
    return 0 if correct == len(cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
