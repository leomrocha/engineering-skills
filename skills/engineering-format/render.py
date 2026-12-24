"""Render a legacy template or a typed report from a local JSON record."""

import argparse
import json
from pathlib import Path
from string import Template
import sys


def main():
    directory = Path(__file__).resolve().parent / "templates"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("template", choices=["report", *sorted(path.stem for path in directory.glob("*.md"))])
    parser.add_argument("record", type=Path)
    args = parser.parse_args()
    if args.template == "report":
        sys.path.insert(0, str(directory.parents[2]))
        from harness.reporting import emit_markdown, read_settings, report
        from harness.state import Store

        try:
            store = Store()
            request = json.loads(args.record.read_text())
            result = report(request, settings=read_settings(store), store=store)
        except (ValueError, KeyError, TypeError, OSError) as error:
            parser.error(str(error))
        return emit_markdown(result, sys.stdout, sys.stderr)
    fields = json.loads(args.record.read_text())
    if fields["classification"] not in (
        "observed fact", "source claim", "assumption", "calculation",
        "proposition", "owner decision", "executed action",
    ):
        parser.error("unknown evidence class")
    print(Template((directory / (args.template + ".md")).read_text()).substitute(fields), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
