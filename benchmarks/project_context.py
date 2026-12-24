"""Show the context of a short request, with invented records in a disposable project.

    uv run --offline --no-sync python -B benchmarks/project_context.py [--source DIRECTORY]

Each case runs `scripts/eng_sk.py recall` or `scripts/eng_sk.py report` in a fresh process. `--source` selects another
source tree for a comparison.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from task_recall import ROOT, Project

RECORDS = (
    ("bay-failed", "Bay 04", "audit assembly", "survey photograph unreadable"),
    ("bay-valid", "Bay 04", "audit assembly", None),
    ("bay-changed", "Bay 04", "audit assembly", None),
    ("ledger-failed", "Invoice ledger import", "import table", "column currency has two formats"),
    ("ledger-valid", "Invoice ledger import", "import table", None),
    ("sensor-changed", "Humidity sensor H7", "investigate signal", None),
)
CONDITIONS = {
    "bay-valid": {"exclusions": "underground parts", "footing": "visible footing 0.4 m"},
    "ledger-valid": {"exclusions": ["rows of closed accounts"], "delimiter": "semicolon"},
}
SETUP = """
import json, sys
from pathlib import Path
from harness.state import Store, digest
store, extra = Store('.'), json.load(sys.stdin)
with store.transaction() as state:
    for ident, job in state['jobs'].items():
        if job['status'] == 'FAILED' and job['gap']:
            continue
        operation, output = job['operation'], Path(ident + '.json')
        output.write_text('{"value":1}')
        state['active'][operation] = 'method-1'
        job.pop('gap')
        job['request'].update(input={'value': 1}, output_path=output.name)
        job['request']['conditions'].update(purpose=operation, stage='review', input_revision='A', **extra.get(ident, {}))
        job.update(status='VERIFIED', revision='method-1', input_digest=digest({'value': 1}),
                   output_digest=digest(output.read_bytes()))
"""


def names(context, field, key="task"):
    return [row.get(key) for row in context.get(field, {}).get("items", ())]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT)
    source = parser.parse_args().source.resolve()
    with tempfile.TemporaryDirectory() as folder:
        project = Project(Path(folder).resolve(), source, RECORDS)
        project.env["XDG_CONFIG_HOME"] = str(project.folder.parent / "config")
        subprocess.run([sys.executable, "-B", "-c", SETUP], cwd=project.folder, input=json.dumps(CONDITIONS), text=True,
                       env=dict(project.env, PYTHONPATH=str(source)), check=True)
        for ident in ("bay-changed", "sensor-changed"):
            (project.folder / f"{ident}.json").write_text('{"value":2}')
        (project.folder / "AGENTS.md").write_text("Never write into the model file.\n")
        (project.folder / "SITE.md").write_text("Do not include the roof of Bay 04.\n")
        (project.folder / "stages.json").write_text(json.dumps(dict(steps=[dict(
            operation="Measure", location="site", unit="posts", done=["P1"], population=["P1", "P2"], denominator="posts")])))

        def context(text, *options):
            return project.run("recall", text, *options).get("context", {})

        bay = context("Audit Bay 04 again and propose fixes. Leave the model unchanged.", "--source", "tasks",
                      "--source", "documents")
        ledger = context("Repair the invoice ledger import. Do not delete a row.")
        sensor = context("Explain the drift of the humidity sensor H7.")
        absent = context("Audit Bay 77.")
        report = project.run("report", event=dict(request_id="r", original_request="Report the stages.", sections=[
            dict(kind="pipeline", record=dict(path="stages.json"))]))
        cases = [
            ("goal without the restriction", bay.get("goal", {}).get("text"), "Audit Bay 04 again and propose fixes"),
            ("exclusions of request, task and document", names(bay, "exclusions", "text"),
             ["Leave the model unchanged", "underground parts", "Do not include the roof of Bay 04."]),
            ("instruction file", names(bay, "instructions", "path"), ["AGENTS.md"]),
            ("failure and its cause", names(bay, "failures", "cause"), ["survey photograph unreadable"]),
            ("earlier work with agreeing pins", names(bay, "earlier_work"), ["bay-valid"]),
            ("changed source", names(bay, "changed_sources"), ["bay-changed"]),
            ("table import", [names(ledger, field) for field in ("failures", "earlier_work", "changed_sources")],
             [["ledger-failed"], ["ledger-valid"], []]),
            ("measurement", names(sensor, "changed_sources", "reason"), ["result artifact digest differs"]),
            ("object without a record", absent.get("subject", {}).get("state"), "not_recorded"),
            ("record that the report reads", [row["path"] for row in report.get("evidence", ())], ["stages.json"]),
        ]
    for name, found, expected in cases:
        print(f"{'ok ' if found == expected else 'BAD'} {name}: {found}")
    correct = sum(found == expected for _, found, expected in cases)
    print(f"{correct} of {len(cases)} cases correct", file=sys.stderr)
    return 0 if correct == len(cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
