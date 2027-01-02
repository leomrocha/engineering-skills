"""Show the instructions of each kind of work and the check of delegated work, with invented records in a disposable project.

    uv run --offline --no-sync python -B benchmarks/conditional_instructions.py [--source DIRECTORY]

Each case runs `scripts/eng_sk.py` in a fresh process. `--source` selects another source tree for a comparison.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile

from task_recall import RECORDS, ROOT, Project, context

LEAD = "Work instructions: "
PNG = b"\x89PNG\r\n\x1a\nsynthetic"
# (case, request, kinds, permissions that the request states, obligations of these conditions)
REQUESTS = (
    ("measurement", "Measure the start time of the parser and compare it with revision A.", ["measurement"], {},
     {"state-measurement-conditions"}),
    ("investigation", "Investigate why the coolant pump P-12 loses pressure.", ["investigation"], {}, {"keep-each-possible-cause"}),
    ("review and advice", "Review the wiring of panel E4 and propose fixes. Do not edit any file.", ["review"],
     {"advice": "requested", "audit": "requested", "edit": "refused"},
     {"define-checks-before-inspection", "label-proposals", "leave-named-object-unchanged"}),
    ("writing", "Write a report on the release tests of the importer.", ["writing"], {}, {"give-source-beside-claim"}),
    ("execution", "Fix the software parser. Do not change the tests.", ["execution"], {"edit": "limited"},
     {"check-authorization-before-effect", "leave-named-object-unchanged"}),
    ("cancellation", "Stop the review of panel E4.", [], {"cancellation": "requested"}, {"stop-named-work-only"}),
    ("memory", "Remember that panel E4 uses 24 V.", [], {"memory": "requested"}, {"keep-named-fact-only"}),
    ("memory refused", "Verify the relay K3. Do not save anything to memory.", ["review"], {"audit": "requested", "memory": "refused"},
     {"define-checks-before-inspection", "keep-nothing-in-memory"}),
    ("ordinary conversation", "Thank you, see you tomorrow.", None, None, None),
)


def instructions(reply):
    """Return the field `work` of a hook reply, from its line or from its route."""
    text = reply.get("hookSpecificOutput", {}).get("additionalContext", "")
    if LEAD in text:
        return json.loads(text.split(LEAD, 1)[1].splitlines()[0])
    return context(reply).get("work")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT)
    source, cases = parser.parse_args().source.resolve(), []
    with tempfile.TemporaryDirectory() as folder:
        place = Path(folder).resolve()
        project = Project(place / "work", source, RECORDS)
        project.env["XDG_CONFIG_HOME"] = str(place / "config")
        files = project.folder
        (files / "AGENTS.md").write_text("Never write into the model file.\n")
        (files / "wiring.md").write_text("Panel E4 uses 24 V.\n")
        (files / "front.png").write_bytes(PNG)

        for case, request, kinds, stated, wanted in REQUESTS:
            work = instructions(project.run("hook", event=dict(hook_event_name="UserPromptSubmit", prompt=request)))
            found = work and (work["kinds"], {name: row["state"] for name, row in work["permissions"].items()},
                              sorted(row["id"] for row in work["obligations"] if row["applies"] != "route"),
                              all(row["text"] for row in work["obligations"]))
            cases.append((case, found, None if kinds is None else (kinds, stated, sorted(wanted), True)))

        def pin(name):
            return hashlib.sha256((files / name).read_bytes()).hexdigest()

        def check(result, receipt):
            reply = project.run("delegate", "--check", event=dict(receipt=receipt, result=result))
            return reply.get("result"), [row["id"] for row in reply.get("obligations", ()) if row["state"] != "verified"]

        request = "Review the wiring of panel E4. Do not edit any file."
        wide = project.run("delegate", event=dict(request=request, task="Fix the wiring of panel E4."))
        cases.append(("task wider than the request", (wide.get("status"), [row["permission"] for row in wide.get("conflicts", ())]),
                      ("CONFLICT", ["edit"])))
        sent = project.run("delegate", event=dict(request=request, task="Review panel E4 and write a report.",
                                                  inputs=["wiring.md"], outputs=["report.md"]))
        assignment, receipt = sent.get("assignment", {}), sent.get("receipt", {})
        (files / "report.md").write_text("Check 1: the voltage of panel E4. Source: wiring.md, 24 V.\n")
        proof = [dict(path="report.md", sha256=pin("report.md"))]
        result = dict(assignment_digest=assignment.get("digest"), read={name: pin(name) for name in ("AGENTS.md", "wiring.md")},
                      obligations=[dict(id=row["id"], state="used", evidence=proof) for row in assignment.get("work", {}).get("obligations", ())],
                      written=["report.md"], retained=[])
        cases.append(("return that used each instruction", check(result, receipt), ("PASS", [])))
        cases.append(("return without the instruction file", check(dict(result, read={"wiring.md": pin("wiring.md")}), receipt), ("UNKNOWN", [])))
        cases.append(("return without one obligation", check(dict(result, obligations=result["obligations"][:-1]), receipt),
                      ("UNKNOWN", [row["id"] for row in result["obligations"][-1:]])))
        cases.append(("return that kept a fact in memory", check(dict(result, retained=["Panel E4 uses 24 V."]), receipt), ("FAIL", [])))
        (files / "wiring.md").write_text("Panel E4 uses 12 V.\n")
        cases.append(("unattributed change of the reviewed file", check(result, receipt), ("UNKNOWN", [])))
        cases.append(("worker reports a refused write to the reviewed file",
                      check(dict(result, written=[*result["written"], "wiring.md"]), receipt), ("FAIL", [])))

        words, images = {"roof support": "roof bearing"}, [dict(path="front.png"), dict(path="side.png")]
        report = project.run("report", event=dict(request_id="r", original_request="Show the roof.", sections=[
            dict(kind="claim", vocabulary=words, images=images, data=dict(
                subject="roof support", kind="inference", evidence_class="inference", answer="The roof support carries it.",
                locator="plan A"))]))
        section = report.get("sections", [{}])[0]
        cases.append(("report words in prose only", section.get("markdown"), "roof support — The roof bearing carries it. (plan A)"))
        cases.append(("linked images", [row["state"] for row in report.get("image_links", ())], ["verified", "failed"]))
    for name, found, expected in cases:
        print(f"{'ok ' if found == expected else 'BAD'} {name}: {found}")
    correct = sum(found == expected for _, found, expected in cases)
    print(f"{correct} of {len(cases)} cases correct", file=sys.stderr)
    return 0 if correct == len(cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
