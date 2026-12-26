"""Summarize one development wave from existing engine reports and local evidence."""
import argparse
import json
from pathlib import Path
from wave_metrics import summarize


def build(root, spec):
    root = root.resolve()
    rows, seen, clocks, files, missing = [], set(), [], {}, []
    for case in spec["iterations"]:
        number = case["iteration"]
        if type(number) is not int or number < 1 or number in seen:
            raise ValueError("expected a distinct positive iteration number")
        seen.add(number)
        report = root / "tmp/improvement-loop/loops/engine" / f"iteration-{number}" / "report.json"
        item = dict(iteration=number, goal=case["goal"], result=case["result"], evidence=[],
                    identity=None, measures={}, missing=[], models=case.get("models", []))
        rows.append(item)
        times = []
        paths = [report.relative_to(root).as_posix(), *case["evidence"]]
        for name in dict.fromkeys(paths):
            path = (root / name).resolve()
            if Path(name).is_absolute() or not path.is_relative_to(root):
                raise ValueError("expected evidence within this checkout")
            if path.suffix == ".time":
                times.append(path)
                clocks.append(path)
            if not path.is_file():
                item["missing"].append(name)
                missing.append(name)
                continue
            stat = path.stat()
            files[stat.st_dev, stat.st_ino] = stat.st_size
            item["evidence"].append(dict(path=name, bytes=stat.st_size))
            if name == paths[0]:
                data = json.loads(path.read_text())
                identity = data["identity"]
                if identity["iteration"] != number or identity["area"] != "engine":
                    raise ValueError("wrong engine iteration")
                item["identity"] = identity
                item["measures"] = {m["name"]: m["value"] for m in data["statistics"]["measure"]
                                    if m["moment"] == "after"}
        item["resources"] = summarize(times)
        item["bytes"] = sum(f["bytes"] for f in item["evidence"])
    return dict(iterations=rows, files=len(files), bytes=sum(files.values()), missing=sorted(set(missing)),
                resources=summarize(clocks), host_tokens=None, charge=None)


def markdown(data):
    def show(value):
        return "unknown" if value is None else str(value)

    def usage(r):
        return (f"{r['measured']} timed commands, {r['failed']} failures. "
                f"Command duration sum {show(r['elapsed_s'])} s. CPU {show(r['cpu_s'])} s. "
                f"Peak memory {show(r['max_rss_kib'])} KiB.")

    lines = ["# Engineering Skills development wave", "",
             f"The evidence covers {len(data['iterations'])} iterations and {data['files']} distinct files "
             f"({data['bytes']} bytes). {usage(data['resources'])}", "",
             "The totals cover listed evidence only. Command times include failed attempts and can overlap. "
             "Memory shows the highest command peak. File sizes measure stored evidence. "
             "The host supplied no complete token or billing ledger. Total expenditure in money remains unknown.", ""]
    for item in data["iterations"]:
        ident = item["identity"] or {}
        lines += [f"## Iteration {item['iteration']} · {item['goal']}", "", item["result"], "",
                  f"Engine interval {show(item['measures'].get('development_elapsed_s'))} s. "
                  f"End revision `{show(ident.get('commit_at_end'))}`. "
                  f"Models — {', '.join(item['models']) or 'unknown'}.", "",
                  usage(item["resources"]), "",
                  f"Evidence covers {len(item['evidence'])} files ({item['bytes']} bytes).", "",
                  "| Evidence path | Bytes |", "|---|---:|"]
        lines.extend(f"| `{f['path']}` | {f['bytes']} |" for f in item["evidence"])
        lines.extend(f"| `{name}` | missing |" for name in item["missing"])
        lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    data = build(Path.cwd(), json.loads(args.spec.read_text()))
    print(json.dumps(data, indent=2, allow_nan=False) if args.json else markdown(data))
