"""Show that a recall, the hook and a result state what they found, with invented records in a disposable project.

    uv run --offline --no-sync python -B benchmarks/clear_recall.py [--source DIRECTORY]

Each case goes through `scripts/eng_sk.py` in a fresh process. `--source` selects another source tree for a comparison.
"""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

from task_recall import ROOT, Project

TOOLS = '''def rotate(shape):
    """Rotate a shape and give the statement of the result."""


def mirror(shape):
    """Mirror a statement of a shape into a list."""


def sqlite_rows(path):
    """Read each row of a SQLite file."""


def relay(port):
    """Open the relay on 127.0.0.1."""


def split(text):
    """Give part 0 and part 1 of a text of 127 letters to a relay."""
'''
ALIAS = "project.library." + hashlib.sha256(b"kb/library.sqlite3").hexdigest()[:16]
LIBRARY = """
INSERT INTO source_document(document_id,issuer,title) VALUES('D','Invented','Invented handbook');
INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES('E','D','1','fixture','urn:h');
INSERT INTO document_section(section_id,edition_id,locator) VALUES('S','E','4.2');
INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition) VALUES
  ('R1','S','recommendation','The drop of the cable is the current times the resistance.','cable','','active','invented'),
  ('R9','S','recommendation','The new rule adds the length.','other','','active','invented');
INSERT INTO statement_relationship(subject_id,predicate,object_id,scope) VALUES('R9','supersedes','R1','cable');
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT)
    source, results = parser.parse_args().source.resolve(), []

    def check(name, correct, shown):
        results.append(bool(correct))
        print(f"{'ok ' if correct else 'BAD'} {name}\n      {shown}")

    with tempfile.TemporaryDirectory() as folder:
        project = Project(Path(folder).resolve(), source, [("run-7", None, "shaft-balance", "the scale has no zero")])
        project.env.update({f"XDG_{name}_HOME": str(Path(folder) / name.lower()) for name in ("CONFIG", "CACHE")})
        (project.folder / "tools").mkdir()
        (project.folder / "tools/a.py").write_text(TOOLS)

        def helpers(text):
            page = project.run("recall", text, "--source", "helpers")
            return page, next((row for row in page.get("sources", ()) if row["source"] == "helpers"), {})

        page, row = helpers("rotate a SQLite statement into a list")
        main_words = row.get("main_words", {})
        check("the reply names the main words that no match holds together", page.get("total") == 3 and main_words.get("together") == 0
              and main_words.get("fewer") == 3, main_words)
        main_words = helpers("mirror a shape into a list")[1].get("main_words", {})
        check("a present function holds its main words together", main_words.get("together") == 1 and "note" not in main_words, main_words)
        near = helpers("a rotator for a shape")[1].get("near_words")
        check("an absent word gets the nearest words of the functions", near == {"rotator": {"words": ["rotate"], "total": 1}}, near)
        found = [(row["reference"]["id"], row["match"]["reason"]) for row in helpers("the relay on 127.0.0.1")[0].get("references", ())]
        check("an address is one word", bool(found) and found[0] == ("tools/a.py#L13", "the passage holds relay, 127.0.0.1"), found)
        page = project.run("recall", "Continue the shaft-balance work")
        found = {row["reference"]["id"]: row["match"]["reason"] for row in page.get("references", ())}
        check("the name of an operation finds its task", found == {"run-7": "the request names the operation shaft-balance"}, found)
        searched = project.run("recall", "rotor-balance").get("searched", {})
        check("an empty reply names what it compared", searched.get("compared") == ["object", "operation", "request ID"], searched)
        work = [json.dumps(project.run("hook", event=dict(hook_event_name="UserPromptSubmit", prompt=prompt)))
                for prompt in ("Review the shim. Do not edit files.", "Check the weather.")]
        check("a review of a short object gets its instructions, and ordinary conversation gets none",
              "leave-named-object-unchanged" in work[0] and work[1] == "{}", work[0][:230])
        rules = project.folder / "AGENTS.md"
        for text, limited in (("Connect the VPN before each download from the supplier.", True), ("The VPN is mandatory.", False),
                              ("The VPN is mandatory, and before a release tell the owner.", False)):
            rules.write_text(text + "\n")
            policy = project.run("inspect")["policy"]
            row, = policy["restrictions"]
            check("a VPN order " + ("keeps its condition" if limited else "without a condition holds for each request"),
                  policy["vpn"] != limited and ("condition" in row) == limited, dict(vpn=policy["vpn"], condition=row.get("condition")))
        rules.unlink()

        (project.folder / "kb").mkdir()
        with closing(sqlite3.connect(project.folder / "kb/library.sqlite3")) as db:
            for name in ("schema.sql", "ontology.sql", "discovery.sql"):
                db.executescript((source / "kb" / name).read_text())
            db.executescript(LIBRARY)
            db.commit()
        (project.folder / "tools/drop.py").write_text("import json\nprint(json.dumps({'drop': 2}))\n")
        project.run("stage", event=dict(
            operation="cable-drop", entry="tools/drop.py", role="electrical-engineer", owner="author", source="invented note",
            term="cable", conditions={}, aliases=[ALIAS], checks=["drop"], cases=[dict(input={}, expected={"drop": 2})],
            evidence_requirements=dict(basis=dict(kb=ALIAS, kind="statement", record_id="R1", term="cable"))))
        staged = subprocess.run([sys.executable, "-B", "-c", "from harness.state import Store; print(*Store('.').snapshot()['stages'])"],
                                cwd=project.folder, env=dict(project.env, PYTHONPATH=str(source)), capture_output=True, text=True)
        project.run("activate", "cable-drop", staged.stdout.strip(), "--reviewer", "independent reviewer")
        job = project.run("execute", "cable-drop", event=dict(
            request_id="drop-1", conditions={}, input=dict(object="Cable C4", purpose="check", input_revision="A")))
        check("a new result names the later statement of its source, and it stays verified",
              job.get("status") == "VERIFIED" and job.get("source_state") == [dict(kind="statement", id="R1", kb=ALIAS, superseded_by=["R9"])],
              dict(status=job.get("status"), source_state=job.get("source_state"), gap=job.get("gap")))
        context = project.run("recall", "cable C4").get("context", {})
        changed, open_pins = ([row["task"] for row in context.get(name, {}).get("items", ())] for name in ("changed_sources", "unconfirmed_work"))
        check("a verified task without a stage is no changed source", (changed, open_pins) == ([], ["drop-1"]),
              dict(changed_sources=changed, unconfirmed_work=open_pins))
    print(f"{sum(results)} of {len(results)} cases correct", file=sys.stderr)
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
