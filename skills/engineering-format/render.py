"""Render a legacy template or a typed report from a local JSON record."""

import argparse
from collections import Counter
from html import escape
import json
from pathlib import Path
import re
from string import Template
import subprocess
import sys

TEMPLATES = Path(__file__).resolve().parent / "templates"
HELPER = Path(".engineering-skills") / "run.py"
CLASSES = ("observed fact", "source claim", "assumption", "calculation",
           "proposition", "owner decision", "executed action")
STATUS_FIELDS = ("task_id", "component", "what", "action", "todo", "problems", "model", "state")
WORK_STATES = frozenset({"DONE", "RUNNING", "WAITING", "READY", "BACKLOG", "BLOCKED", "STOPPED",
                         "FAILED", "SUPERSEDED", "DEPRECATED", "UNKNOWN"})
EXECUTED_STATES = frozenset({"DONE", "RUNNING", "STOPPED", "FAILED"})


def field_places(template):
    """Map each field of a template to the item or the table column that shows it."""
    places, heads = {}, []
    for line in template.splitlines():
        if line.startswith("|"):
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            heads = heads or cells
            parts = [(cell, f"column {head}") for cell, head in zip(cells, heads)]
        else:
            name = re.match(r"\d+\. (.+?) — ", line)
            parts = [(line, name[1] if name else "result line")]
        for text, place in parts:
            for field in Template(text).get_identifiers():
                rows = places.setdefault(field, [])
                if place not in rows:
                    rows.append(place)
    return places


def shown(value):
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def absent(value):
    return value is None or isinstance(value, str) and not value.strip()


def status_text(value):
    return isinstance(value, str) and bool(value.strip()) and value.strip() != "-"


def status_cell(value):
    """Keep record text inside one Markdown cell, including literal pipes and line breaks."""
    if absent(value):
        return "-"
    return "<br>".join(re.sub(r"([\\|`*_\[\]~])", r"\\\1", escape(line, quote=False))
                      for line in shown(value).splitlines())


def status_rows(items, kind, diagnostics):
    """Index the independent inventory or the supplied draft, retaining distinct eligible IDs."""
    if not isinstance(items, list):
        diagnostics.append(f"{kind} requires a list of task records.")
        return {}, Counter()
    rows = {}
    counts = Counter()
    for position, row in enumerate(items, start=1):
        ident = row.get("task_id") if isinstance(row, dict) else None
        if not status_text(ident) or ident.strip() != ident or len(ident.splitlines()) != 1:
            diagnostics.append(f"{kind} item {position} lacks a usable task ID.")
            continue
        counts[ident] += 1
        rows.setdefault(ident, row)
    for ident, count in counts.items():
        if count > 1:
            diagnostics.append(f"{kind} repeats task ID {ident}.")
    return rows, counts


def checked_status_row(ident, task, row, period, scope, revision, duplicate):
    """Keep independently supported fields and classify only the applicable task record."""
    gap = None
    data = {"task_id": ident, **{key: task.get(key) for key in ("component", "what")}}
    if row is None:
        gap = ("Duplicate draft rows leave the execution receipt unresolved." if duplicate
               else "Missing execution receipt for this task.")
        row = {}
    if row:
        evidence = row.get("evidence")
        evidence = evidence if isinstance(evidence, dict) else {}
        expected = {"task_id": ident, "period": period, "scope": scope}
        if revision is not None:
            expected["inventory_revision"] = revision
        mismatches = [key for key, value in expected.items() if status_text(value)
                      and status_text(evidence.get(key)) and evidence[key] != value]
        missing = [key for key in ("locator", *expected) if not status_text(evidence.get(key))]
        missing_report = [key for key in ("period", "scope") if not status_text(expected[key])]
        if mismatches:
            gap = "Execution receipt conflicts with the report on " + ", ".join(
                name.replace("_", " ") for name in mismatches) + "."
            row = {}
        elif missing_report:
            gap = "Report lacks " + ", ".join(missing_report) + " for matching the execution receipt."
            row = {}
        elif missing:
            gap = "Execution receipt lacks " + ", ".join(name.replace("_", " ") for name in missing) + "."
            if missing != ["inventory_revision"]:
                row = {}
    for key in STATUS_FIELDS[1:-1]:
        if absent(data.get(key)) and not absent(row.get(key)):
            data[key] = row[key]
    state = row.get("state")
    if gap is None:
        if not status_text(state):
            gap = "The execution receipt lacks a work state."
        elif state not in WORK_STATES:
            gap = f"Invalid work state {state}."
        elif state == "READY" and not status_text(row.get("assignee")):
            gap = "READY requires a named assignee."
        elif state == "WAITING" and not status_text(row.get("dependency")):
            gap = "WAITING requires a named dependency."
        elif state == "UNKNOWN" and not status_text(data.get("problems")):
            gap = "The execution receipt does not establish a work state."
    if gap:
        problem = data.get("problems")
        data["problems"] = f"{shown(problem)}\n{gap}" if not absent(problem) and problem != "-" else gap
    elif state == "READY":
        todo = data.get("todo")
        data["todo"] = f"Assignee: {row['assignee']}" + (f"\n{shown(todo)}" if not absent(todo) and todo != "-" else "")
    elif state == "WAITING":
        problem = data.get("problems")
        data["problems"] = f"Dependency: {row['dependency']}" + (
            f"\n{shown(problem)}" if not absent(problem) and problem != "-" else "")
    data["state"] = "UNKNOWN" if gap else state
    executed = (row.get("executed") is True or isinstance(state, str) and state in EXECUTED_STATES
                or status_text(data.get("action")))
    if executed and not status_text(data.get("model")):
        data["model"] = "UNKNOWN"
    return data, gap, bool(row)


def render_status(template, record, note):
    """Render one checked table from a scoped inventory and task receipts."""
    diagnostics = [note] if note else []
    period, scope = record.get("period"), record.get("scope")
    source = record.get("inventory_source")
    inventory_gap = record.get("inventory_gap")
    if not isinstance(source, dict) or status_text(inventory_gap):
        source = {}
    known_scope = all(status_text(value) for value in (period, scope))
    missing_pins = [key for key in ("locator", "revision") if not status_text(source.get(key))]
    has_inventory = isinstance(record.get("inventory"), list) and not status_text(inventory_gap)
    inventory, inventory_counts = {}, Counter()
    if has_inventory:
        inventory, inventory_counts = status_rows(record["inventory"], "Inventory", diagnostics)
    inventory_complete = has_inventory and known_scope and not missing_pins and len(inventory) == len(record["inventory"])
    revision = source.get("revision") if status_text(source.get("revision")) else None
    if not inventory_complete:
        diagnostics.append("Task coverage is unknown.")
        if status_text(inventory_gap):
            diagnostics.append(inventory_gap)
        else:
            missing = [field for field, present in (("period", status_text(period)), ("scope", status_text(scope)),
                       ("inventory task list", has_inventory)) if not present]
            missing.extend(f"inventory source {key}" for key in missing_pins)
            if missing:
                diagnostics.append("The report record lacks " + ", ".join(missing) + ".")
    rows, counts = status_rows(record.get("rows"), "Draft", diagnostics)
    if inventory_complete:
        diagnostics.extend(f"Unexpected task ID {ident}." for ident in rows if ident not in inventory)
    missing_rows = [f"Missing draft task ID {ident}." for ident in inventory if ident not in rows]
    header, separator, row_template = [line for line in template.splitlines() if line.startswith("|")]
    text = ["# Execution Status", ""]
    if status_text(record.get("result")):
        text.extend([status_cell(record["result"]), ""])
    text.extend([f"Period: {status_cell(period)}", f"Scope: {status_cell(scope)}"])
    if source:
        text.append(f"Inventory source: {status_cell(source.get('locator'))} ({status_cell(revision)})")
    text.extend(["", header, separator])
    row_gaps = []
    for ident in inventory if inventory_complete else dict.fromkeys((*inventory, *rows)):
        task = inventory.get(ident, {}) if inventory_counts[ident] == 1 else {}
        row = rows.get(ident) if counts[ident] == 1 else None
        data, gap, supported = checked_status_row(ident, task, row, period, scope, revision, counts[ident] > 1)
        if gap:
            row_gaps.append(f"Task {ident}: {gap}")
        if ident not in inventory and not supported:
            continue
        text.append(Template(row_template).substitute({key: status_cell(data.get(key)) for key in STATUS_FIELDS}))
    if diagnostics:
        text.extend(["", "## Execution-status diagnostics", "", *(f"- {status_cell(item)}" for item in diagnostics)])
    return "\n".join(text) + "\n", [*diagnostics, *missing_rows, *row_gaps]


def render(name, record):
    """Return the filled template and the names of its fields without a value in the record.

    Sections after the template name each absent field, an evidence class outside the known classes, a language
    without a template, and each record field that the template does not show."""
    language = record.get("language")
    path, note = TEMPLATES / f"{name}.md", None
    if not absent(language):
        wanted = shown(language).split("-")[0].strip().lower()
        found = [folder for folder in TEMPLATES.iterdir() if folder.name == wanted and (folder / path.name).is_file()]
        if found:
            path = found[0] / path.name
        elif wanted != "en":
            note = f"No `{name}` template exists for the language `{shown(language)}`. The text uses the English template."
    template = path.read_text(encoding="utf-8")
    if name == "execution-status" and ("inventory" in record or "rows" in record):
        return render_status(template, record, note)
    places = field_places(template)
    if name == "execution-status" and absent(record.get("task_id")) and not absent(record.get("wave")):
        record = {**record, "task_id": record["wave"]}
    missing = [field for field in places if absent(record.get(field))]
    values = {field: "(not supplied)" if field in missing else record[field] for field in places}
    if name == "execution-status":
        # The table uses a dash for absent cells; the evidence section still names each absence.
        text = "\n".join(Template(line).substitute(
            {field: status_cell(record.get(field)) for field in places}
            if line.startswith("|") else values) for line in template.split("\n"))
    else:
        text = Template(template).substitute(values)
    sections = []
    if missing:
        sections.append(("Fields without a value in the record",
                         [f"`{field}`: no value for {', '.join(places[field])}" for field in missing]))
    notes = [note] if note else []
    if "classification" not in missing and record["classification"] not in CLASSES:
        notes.append(f"The evidence class `{shown(record['classification'])}` is outside the known classes: "
                     f"{', '.join(CLASSES)}.")
    if notes:
        sections.append(("Notes on the record", notes))
    unused = [field for field in record if field not in places and field != "language" and not (name == "execution-status" and field == "wave" and record.get("task_id") == record[field])]
    if unused:
        sections.append(("Fields outside this template", [f"`{field}`: {shown(record[field])}" for field in unused]))
    for title, lines in sections:
        text += f"\n## {title}\n\n" + "".join(f"- {line}\n" for line in lines)
    return text, missing


def bound_report(record, parser):
    """Render a typed report through the bound runtime of the project, for a copy of this skill without the package."""
    starts = (Path(__file__).absolute(), Path(__file__).resolve(), Path.cwd() / "record")
    helpers = [folder / HELPER for start in starts for folder in start.parents if (folder / HELPER).is_file()]
    # The copy inside a bound runtime gives the message: the helper would start this same copy again.
    if not helpers or HELPER.parent.name in Path(__file__).resolve().parts:
        parser.error(
            "the report template needs harness/reporting.py of the package. This copy of the skill holds no package, "
            "and no .engineering-skills/run.py of a bound project starts it. The command that binds a project: "
            "scripts/bind_runtime.py --project PROJECT --runtime PACKAGE_ROOT, in the folder of the skill "
            "knowledge-search")
    return subprocess.call([sys.executable, "-B", str(helpers[0]), "skills/engineering-format/render.py", "report",
                            str(record.absolute())])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("template", choices=["report", *sorted(path.stem for path in TEMPLATES.glob("*.md"))])
    parser.add_argument("record", type=Path)
    args = parser.parse_args()
    if args.template == "report":
        root = TEMPLATES.parents[2]
        if not (root / "harness/reporting.py").is_file():
            return bound_report(args.record, parser)
        sys.path.insert(0, str(root))
        from harness.reporting import emit_markdown, read_settings, report
        from harness.state import Store

        try:
            store = Store()
            request = json.loads(args.record.read_text())
            result = report(request, settings=read_settings(store), store=store)
        except (ValueError, KeyError, TypeError, OSError) as error:
            parser.error(str(error))
        return emit_markdown(result, sys.stdout, sys.stderr)
    try:
        record = json.loads(args.record.read_text(encoding="utf-8"))
    except (ValueError, OSError) as error:
        parser.error(f"cannot read the record: {error}")
    if not isinstance(record, dict):
        parser.error("the record is no JSON object")
    text, missing = render(args.template, record)
    print(text, end="")
    if missing:
        if args.template == "execution-status" and ("inventory" in record or "rows" in record):
            for gap in missing:
                print(gap, file=sys.stderr)
        else:
            print("missing fields: " + ", ".join(missing), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
