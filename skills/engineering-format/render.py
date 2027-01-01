"""Render a legacy template or a typed report from a local JSON record."""

import argparse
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
    places = field_places(template)
    if name == "execution-status" and absent(record.get("task_id")) and not absent(record.get("wave")):
        record = {**record, "task_id": record["wave"]}
    missing = [field for field in places if absent(record.get(field))]
    values = {field: "(not supplied)" if field in missing else record[field] for field in places}
    if name == "execution-status":
        # The table uses a dash for absent cells; the evidence section still names each absence.
        text = "\n".join(Template(line).substitute(
            {field: "-" if field in missing else record[field] for field in places}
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
        print("missing fields: " + ", ".join(missing), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
