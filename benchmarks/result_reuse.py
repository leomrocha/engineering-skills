"""Use one verified calculation for distinct decisions, and keep a result while its evidence is unchanged.

    uv run --offline --no-sync python -B benchmarks/result_reuse.py [--source DIRECTORY]

Each call goes through `scripts/eng_sk.py` in a fresh process of a disposable project, with invented procedures and one
invented knowledge base. `--source` selects another source tree. Exit code 0 means that every case gives the expected
result. The program of each calculation adds a random mark to its result, so an equal mark proves that it did not run again.
"""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
SHOP = "project.shop." + hashlib.sha256(b"kb/shop.sqlite3").hexdigest()[:16]
PROGRAM = "import json, os, sys\ngiven = json.load(open(sys.argv[1]))\nprint(json.dumps(dict({field}={formula}, mark=os.urandom(8).hex())))\n"


def amount(value, unit):
    return dict(value=value, unit=unit)


# Operation, role, result field, input, formula, expected result, one equal input in another unit.
FLOW = ("pump-flow", "mechanical-engineer", "flow", dict(speed=amount(3, "mm")), "given['speed']['value'] * 2", 6,
        dict(speed=amount(0.3, "cm")))
DROP = ("cable-drop", "electrical-engineer", "drop", dict(length=amount(10, "m"), current=amount(2, "A")),
        "given['length']['value'] * given['current']['value']", 20, dict(current=amount(2000, "mA")))
COPY = ("table-copy", "software-engineer", "time", dict(rows=amount(5000, "count"), delay=amount(20, "ms")),
        "given['rows']['value'] * given['delay']['value']", 100000, dict(delay=amount(0.02, "s")))
RULE = ("rule-flow", *FLOW[1:])


def statement(ident, words, scope):
    return ("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition) "
            f"VALUES('{ident}','S','recommendation','{words}','{scope}','','active','invented');")


class Project:
    def __init__(self, place, source):
        self.source, self.folder, self.calls, self.seconds = source, place / "project", 0, 0
        self.shop = self.folder / "kb/shop.sqlite3"
        self.shop.parent.mkdir(parents=True)
        self.env = dict(os.environ, HOME=str(place), XDG_STATE_HOME=str(place / "state"), XDG_CONFIG_HOME=str(place / "config"))
        for name in ("ENGINEERING_SKILLS_BINDING", "ENGINEERING_SKILLS_RUNTIME"):
            self.env.pop(name, None)
        for name in ("schema.sql", "ontology.sql", "discovery.sql"):
            self.change((ROOT / "kb" / name).read_text())
        self.change("INSERT INTO source_document(document_id,issuer,title) VALUES('D','Invented','Invented pump manual');"
                    "INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES('E','D','1','x','urn:x');"
                    "INSERT INTO document_section(section_id,edition_id,locator) VALUES('S','E','2.1');"
                    + statement("S1", "The flow of the pump is the speed times the displacement.", "pump"))

    def change(self, script):
        with closing(sqlite3.connect(self.shop)) as db:
            db.executescript(script)

    def call(self, *args, data=None):
        begin = time.perf_counter()
        done = subprocess.run([sys.executable, "-B", str(self.source / "scripts/eng_sk.py"), *args],
                              cwd=self.folder, env=self.env, input=json.dumps(data), capture_output=True, text=True)
        self.calls, self.seconds = self.calls + 1, self.seconds + time.perf_counter() - begin
        return json.loads(done.stdout or done.stderr)

    def add(self, known, **more):
        name, role, field, given, formula, expected, _ = known
        (self.folder / f"{field}.py").write_text(PROGRAM.format(field=field, formula=formula))
        receipt = self.call("stage", data=dict(
            operation=name, role=role, entry=f"{field}.py", term="pump", source="Invented note", owner="author", aliases=[],
            conditions={"site": "A"}, checks=[field], cases=[dict(input=given, expected={field: expected})],
            definition=dict(goal=f"Give the {field}", outputs=[dict(name=field, type="number")],
                            inputs=[dict(name=key, type="number", unit=value["unit"]) for key, value in given.items()]),
            calculation=dict(access="read-only", deterministic=True, inputs=list(given), assumptions={}, formula=formula,
                             result_reference=field)) | more)
        self.call("activate", name, receipt["revision"], "--reviewer", "reviewer")

    def run(self, ident, known, purpose="size the part", **given):
        return self.call("execute", known[0], data=dict(request_id=ident, conditions={"site": "A"}, input=dict(
            known[3], object="part 1", purpose=purpose, input_revision="R1") | given))


def cases(project):
    """Yield (case, observed text, correct, reuse expected, program ran)."""
    def seen(reply, first, reused):
        record = reply.get("calculation_record") or {}
        same = (reply.get("result") or {}).get("mark") == first["result"]["mark"]
        text = f"{reply.get('status')}, same result {'yes' if same else 'no'}, invocation_count {record.get('invocation_count')}"
        if "not_reused" in record:
            text += f", differs {record['not_reused']['differs']}"
        if reply.get("reason"):
            text += f", {reply['reason']}"
        return text, reply.get("status") == "VERIFIED" and same == reused, reused, not same

    for known in (FLOW, DROP, COPY):
        project.add(known)
        name = known[0]
        first = project.run(name + "-1", known)
        yield f"{name}: the first decision", *seen(first, first, True)[:2], False, True
        yield f"{name}: another purpose", *seen(project.run(name + "-2", known, "order the material"), first, True)
        yield f"{name}: an equal quantity in another unit", *seen(project.run(name + "-3", known, **known[6]), first, True)
        text, right, *rest = seen(project.run(name + "-4", known, input_revision="R2"), first, False)
        yield f"{name}: a new design revision", text, right and "['input_revision']" in text, *rest
    project.add(RULE, aliases=[SHOP], require_search=True)
    first = project.run("rule-1", RULE)
    os.utime(project.shop)
    yield "a new file time, the same request", *seen(project.run("rule-1", RULE), first, True)
    project.change(statement("U1", "Paint the door of the store in blue.", "store"))
    yield "an unrelated new record, another purpose", *seen(project.run("rule-2", RULE, "select the motor"), first, True)
    project.change("UPDATE source_statement SET statement_text='The flow of the pump is 5.' WHERE statement_id='S1'")
    reply = project.run("rule-1", RULE)
    reason = reply.get("reason", "")
    yield ("a changed record, the same request", f"{reply['status']}, {reason}",
           reason == f"required knowledge changed: statement S1 of {SHOP}: content", False, False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", type=Path, default=ROOT)
    args = parser.parse_args()
    rows = []
    with tempfile.TemporaryDirectory(prefix="result-reuse-") as place:
        project = Project(Path(place).resolve(), args.source.resolve())
        for name, observed, correct, reuse, ran in cases(project):
            rows.append((correct, reuse, ran))
            print(f"{'correct' if correct else 'WRONG  '}  {name}: {observed}", flush=True)
        size = sum(path.stat().st_size for path in (Path(place) / "state").rglob("state.json"))
        print(f"{sum(row[1] and not row[2] for row in rows)} of {sum(row[1] for row in rows)} expected uses of a stored result "
              f"without a run of the program. {project.calls} commands, {project.seconds:.1f} s, {size} bytes of stored state.")
    print(f"{sum(row[0] for row in rows)} of {len(rows)} cases correct")
    return 0 if all(row[0] for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
