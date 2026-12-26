"""Show that a recall finds the right function and task, and that the VPN setting holds no process, with invented records.

    uv run --offline --no-sync python -B benchmarks/right_recall.py [--source DIRECTORY]

Each case goes through `scripts/eng_sk.py` in a fresh process. `--source` selects another source tree for a comparison.
"""
import argparse
from pathlib import Path
import sys
import tempfile

from task_recall import ROOT, Project

SCRIPT = '''/** Read each reading of a sensor file. */
export function readSensorRows(path: string): string[] {
  return [];
}
'''
PYTHON = '''def stop_group(process):
    """Stop a process group after its launcher ended."""


def stop_agent(name):
    """Stop the agent."""


def write_zip(path):
    """Write a zip archive without overwriting an existing file."""
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT)
    source, results = parser.parse_args().source.resolve(), []

    def check(name, correct, shown):
        results.append(bool(correct))
        print(f"{'ok ' if correct else 'BAD'} {name}\n      {shown}")

    with tempfile.TemporaryDirectory() as folder:
        project = Project(Path(folder).resolve(), source, [("run-7", "task recall", "review records", "no owner")])
        project.env.update({f"XDG_{name}_HOME": str(Path(folder) / name.lower()) for name in ("CONFIG", "CACHE")})
        (project.folder / "tools").mkdir()
        (project.folder / "tools/reader.ts").write_text(SCRIPT)
        (project.folder / "tools/work.py").write_text(PYTHON)
        for number in range(45):
            (project.folder / f"tools/copy{number}.py").write_text(
                f'def digest_{number}(path):\n    """Give the SHA-256 of the file."""\n')
        (project.folder / "tools/seal.py").write_text(
            'def seal(path):\n    """Compare the SHA-256 of an archive with its manifest."""\n')

        def recall(text, *more):
            page = project.run("recall", text, "--source", "helpers", *more)
            return page, [row["reference"]["id"].split("#")[0] for row in page.get("references", ())]

        def vpn():
            policy = project.run("inspect")["policy"]
            return policy["vpn"], policy.get("vpn_confirmed")

        def hook(prompt):
            return str(project.run("hook", event=dict(hook_event_name="UserPromptSubmit", prompt=prompt)))

        page, found = recall("read the rows of a sensor file")
        check("a TypeScript function is found", "tools/reader.ts" in found, found[:3])
        page, found = recall("SHA-256 of an archive and its manifest")
        reason = next((row["match"]["reason"] for row in page.get("references", ())), None)
        check("the first of 46 functions with one common name states its other words",
              found[:1] == ["tools/seal.py"] and "the passage also holds" in (reason or ""), dict(first=found[:1], reason=reason))
        page, found = recall("stop a process group after its launcher ended")
        permissions = page.get("context", {}).get("work", {}).get("permissions", {})
        check("the description of a function gives no stop order", found[:1] == ["tools/work.py"] and "stop" not in str(permissions).lower(),
              dict(first=found[:1], permissions=permissions))
        page, _ = recall("Stop the pump test")
        check("a stop order on a definite object stays an order", "Stop the pump test" in str(page.get("context")),
              page.get("context", {}).get("work", {}).get("permissions"))
        page = project.run("recall", "su-02-recall-replies")
        subject = page.get("context", {}).get("subject", {})
        check("one common word of a recorded name gives no complete name", subject.get("state") == "not_recorded",
              dict(state=subject.get("state"), match=[row.get("match", {}).get("reason") for row in page.get("references", ())]))

        rules = project.folder / "AGENTS.md"
        rules.write_text("Connect the VPN before web access.\n")
        first, second = hook("Good morning"), hook("Good morning")
        check("the first prompt names an open VPN order once", "VPN" in first and "VPN" not in second, first[:330])
        hook("I am on the VPN.")
        check("one sentence of the user confirms the VPN for the project", vpn() == (True, True), vpn())
        hook("/eng_sk_vpn off")
        check("the command in the prompt sets the VPN check to off", vpn()[0] is False, vpn())
    print(f"{sum(results)} of {len(results)} cases correct", file=sys.stderr)
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
