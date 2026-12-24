"""Show how a request finds earlier work, with invented records in a disposable project.

    uv run --offline --no-sync python -B benchmarks/task_recall.py [--source DIRECTORY] [--json]

Each request goes through `scripts/eng_sk.py hook` in a fresh process. The program then follows the command that the
reply gives and counts the references of every page. `--source` selects another source tree for a comparison.
"""
import argparse
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
RECONSTRUCTION = "request CAD reconstruction correction execution"
# (request ID, object, operation, recorded gap)
RECORDS = (
    ("import-1", "Supplier price table import", "import table", "column currency has two formats"),
    ("audit-1", "Gearbox GX-12 housing", "audit assembly", "bolt preload has no source"),
    ("sensor-1", "Humidity sensor H7 drift", "investigate signal", "reference instrument unavailable"),
    ("bay-1", "EXECUTE the Bay 04 IFC reconstruction correction", RECONSTRUCTION, "footing level unresolved"),
    ("fan-2", "Fan 2", "audit assembly", "balance report absent"),
)
REQUESTS = (
    ("recorded wording", "EXECUTE the Bay 04 IFC reconstruction correction", "bay-1"),
    ("letter case", "EXECUTE the bay 04 IFC reconstruction correction", "bay-1"),
    ("other operation", "Review the drawing of bay 4.", "bay-1"),
    ("restriction", "Audit the gearbox GX12 housing again. Do not change the model.", "audit-1"),
    ("spelling", "Why did the suplier price table import fail?", "import-1"),
    ("paraphrase", "Explain the software behind the drifting humidity sensor H7.", "sensor-1"),
    ("middle of a list", "Review the mechanical design of fans 1, 2 and 3.", "fan-2"),
    ("middle of a range", "Review the mechanical design of fans 1 to 3.", "fan-2"),
    ("other object", "Review the drawing of Bay 05.", None),
    ("name in a restriction", "Explain the software design. Do not touch the gearbox GX-12 housing.", None),
    ("ordinary conversation", "Thank you, see you tomorrow.", None),
)


def context(reply):
    text = reply.get("hookSpecificOutput", {}).get("additionalContext", "")
    for lead in ("Earlier work: ", "Routing decision: "):
        if lead in text:
            return json.loads(text.split(lead, 1)[1])
    return {}


class Project:
    """A disposable project with its own private journal."""

    def __init__(self, place, source, records):
        self.source = source
        self.folder = place / "project"
        self.folder.mkdir(parents=True)
        self.env = dict(os.environ, HOME=str(place), XDG_STATE_HOME=str(place / "state"))
        for name in ("ENGINEERING_SKILLS_BINDING", "ENGINEERING_SKILLS_RUNTIME"):
            self.env.pop(name, None)
        code = ("import json, sys; from harness.state import Store, save, private, encode; store = Store('.'); "
                "state = store.empty(); rows = json.load(sys.stdin); "
                "[row.update(project=store.key, actor=store.actor, session=None) for row in rows]; "
                "state['jobs'] = {row['request_id']: row for row in rows}; "
                "save(private(store.base) / 'state.json', encode(state))")
        rows = [dict(request_id=ident, status="FAILED", operation=operation, gap=gap, completed=100 + number,
                     request={"conditions": {"object": name}})
                for number, (ident, name, operation, gap) in enumerate(records)]
        subprocess.run([sys.executable, "-B", "-c", code], cwd=self.folder, input=json.dumps(rows), text=True,
                       env=dict(self.env, PYTHONPATH=str(source)), check=True)

    def run(self, *arguments, event=None):
        done = subprocess.run([sys.executable, "-B", str(self.source / "scripts/eng_sk.py"), *arguments],
                              cwd=self.folder, env=self.env, input=json.dumps(event) if event else None,
                              capture_output=True, text=True, timeout=60)
        return json.loads(done.stdout or "{}")

    def ask(self, prompt):
        start = time.perf_counter()
        reply = self.run("hook", event=dict(hook_event_name="UserPromptSubmit", prompt=prompt))
        return context(reply), round(time.perf_counter() - start, 3)

    def follow(self, command):
        """Read every page and return the identity of each reference."""
        found = []
        while command:
            page = self.run(*shlex.split(command)[1:])
            found += [(row["reference"]["kind"], row["reference"]["id"]) for row in page.get("references", ())]
            command = page.get("next")
        return found


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    source, results = args.source.resolve(), []
    with tempfile.TemporaryDirectory() as folder:
        place = Path(folder).resolve()
        project = Project(place / "subjects", source, RECORDS)
        for case, prompt, expected in REQUESTS:
            reply, seconds = project.ask(prompt)
            rows = reply.get("recall", [])
            tasks = sorted({row.get("task", row["reference"]["id"]) for row in rows})
            results.append(dict(case=case, request=prompt, expected=[expected] if expected else [], found=tasks,
                                match=next((row["match"] for row in rows if "match" in row), None),
                                correct=tasks == ([expected] if expected else []), seconds=seconds))
        many = Project(place / "many", source, [
            (f"run-{number:03}", RECORDS[3][1], RECONSTRUCTION, "footing level unresolved") for number in range(205)])
        reply, seconds = many.ask(RECORDS[3][1])
        pages = many.follow(reply.get("recall_next"))
        results.append(dict(case="205 failed runs", shown=len(reply.get("recall", [])), total=reply.get("recall_total"),
                            command=reply.get("recall_next"), reached=len(set(pages)), repeated=len(pages) - len(set(pages)),
                            correct=len(set(pages)) == 410 == reply.get("recall_total"), seconds=seconds))
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=1))
    else:
        for row in results[:-1]:
            print(f"{'ok ' if row['correct'] else 'BAD'} {row['case']}: {row['request']}\n"
                  f"      found {row['found']}; {row['match'] or 'no match'}")
        row = results[-1]
        print(f"{'ok ' if row['correct'] else 'BAD'} {row['case']}: the reply shows {row['shown']} of {row['total']} references\n"
              f"      {row['command']}\n      pages reach {row['reached']} references, {row['repeated']} repeated")
    print(f"{sum(row['correct'] for row in results)} of {len(results)} cases correct", file=sys.stderr)
    return 0 if all(row["correct"] for row in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
