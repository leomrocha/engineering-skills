"""Show one search over the tasks, documents and scripts of a project, with invented records in a disposable project.

    uv run --offline --no-sync python -B benchmarks/source_recall.py [--source DIRECTORY]

Each case runs `scripts/eng_sk.py recall` in a fresh process. `--source` selects another source tree for a comparison.
"""
import argparse
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

from task_recall import ROOT, Project

SETUP = """
import sys
from harness import operations
from harness.state import Store
store = Store('.')
job = store.snapshot()['jobs']['mixer-1']
operations.record_conflict(store, dict(conflict=True, fingerprint='f' * 64, differing_fields=['speed'], alternatives=[
    dict(outcome_digest=mark * 64, outcome={'speed': speed}, sources=[dict(id='run-' + mark, digest=mark * 64)])
    for mark, speed in (('a', 90), ('b', 120))]), job=job)
operations.record_conflict_decision(store, dict(event_id='approve', action='rule_approve', rule_id='speed-source', rule=dict(
    project=store.key, domain='engineering', operation='audit mixer', field='speed', purpose='unspecified',
    conditions={'object': 'Mixer M-20'}, exclusions=[], source_priority=['nameplate'], continuation_limit='draft',
    revision=1, expiry=4102444800, rationale='The nameplate has the tested value.', owner='operator')))
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT)
    source, results = parser.parse_args().source.resolve(), []

    def check(name, correct, shown):
        results.append(correct)
        print(f"{'ok ' if correct else 'BAD'} {name}\n      {shown}")

    with tempfile.TemporaryDirectory() as folder:
        project = Project(Path(folder).resolve(), source, [("mixer-1", "Mixer M-20", "audit mixer", "speed has two values")])
        subprocess.run([sys.executable, "-B", "-c", SETUP], cwd=project.folder, check=True,
                       env=dict(project.env, PYTHONPATH=str(source)))
        (project.folder / "docs").mkdir()
        (project.folder / "scripts").mkdir()
        note = project.folder / "docs/mixer.md"
        note.write_text("# Mixer M-20\n\nThe mixer M20 runs at 90 rpm.\nThe mixer M-21 is new.\n" + "Mixer M-20 log.\n" * 300)
        (project.folder / "scripts/mixer_m20_speed.py").write_text("def mixer_m20_speed():\n    return 90\n")
        question = "Why does the mixer M20 stop?"

        def ask(*options):
            return project.run("recall", question, *options)

        def names(reply, kind):
            return [row["reference"]["id"] for row in reply.get("references", ()) if row["reference"]["kind"] == kind]

        page = ask()
        required = [row["reference"]["kind"] for row in page.get("required", ())]
        check("the owner rule and the open conflict are in the reply", required == ["decision-rule", "conflict"], required)
        skipped = [row["source"] for row in page.get("sources", ()) if row["outcome"] == "not_searched"]
        check("the reply names each source that it did not search", len(skipped) == 5, skipped)
        options = ("--source", "tasks", "--source", "documents", "--source", "helpers")
        page = ask(*options)
        found = names(page, "document")
        check("a document line has its file, line and text", "docs/mixer.md#L3" in found and "docs/mixer.md#L4" not in found,
              next((row["finding"] for row in page.get("references", ()) if row["reference"]["id"] == "docs/mixer.md#L3"), None))
        reached = project.follow(shlex.join(["eng_sk", "recall", question, *options])) if page else []
        check("the pages reach every match one time",
              bool(page) and len(set(reached)) == len(reached) == page["total"] and ("helper", "scripts/mixer_m20_speed.py") in reached,
              f"{len(reached)} of {page.get('total')}")
        note.write_text(note.read_text() + "One more line.\n")
        stale = project.run(*shlex.split(page["next"])[1:]) if page else {}
        check("a changed document ends the old cursor", stale.get("status") == "UNKNOWN", stale.get("reason"))
        (project.folder / "scripts/broken.py").write_text("def (")
        row = next((row for row in ask(*options).get("sources", ()) if row["source"] == "helpers"), {})
        check("a file that cannot be read makes its source incomplete", row.get("outcome") == "incomplete", row.get("reason"))
        (project.folder / "docs/oven.md").write_text("# Bakery\n\n| Bread | Heat |\n| --- | --- |\n| Rye | 230 degrees |\n\nLet the dough rest\n"
                                                     "for one night in the cold room.\n")
        (project.folder / "tests").mkdir()
        (project.folder / "tests/check.py").write_text("pass\n")
        (project.folder / "tests/dough.md").write_text("The dough rests one night in the cold room.\n")
        (project.folder / "bakery.py").write_text("def proof_time(mass):\n    \"\"\"Return the hours that a dough needs before the oven.\"\"\"\n")
        page = project.run("recall", "How long does the dough rest in the cold?", "--source", "documents")
        rows = page.get("references", ())
        found = [(row["reference"]["id"], row.get("locator"), row.get("origin")) for row in rows]
        check("a question in other words finds the paragraph, and test data stands after it",
              found == [("docs/oven.md#L7", "L7-L8", None), ("tests/dough.md#L1", "L1", "test data")], found)
        page = project.run("recall", "the function that calculates the hours of a dough before the oven", "--source", "helpers")
        found = [(row["reference"]["id"], row.get("finding")) for row in page.get("references", ())]
        check("a description finds a function with its file and line", [ident for ident, _ in found] == ["bakery.py#L1"], found)
        words = [row.get("absent_words") for row in page.get("sources", ()) if row["source"] == "helpers"]
        check("the reply names the words that no function holds", words == [["function", "calculates"]], words)
        page = project.run("recall", "Why does the kettle whistle?", "--source", "documents")
        check("another object gives no match", (page.get("status"), page.get("total")) == ("EMPTY", 0), page.get("status"))
    print(f"{sum(results)} of {len(results)} cases correct", file=sys.stderr)
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
