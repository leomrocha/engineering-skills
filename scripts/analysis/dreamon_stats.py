#!/usr/bin/env python3
"""Count the DreamOn records of this repository. It reads the records only and writes its files into --out."""
import argparse
import ast
import collections
import datetime
import glob
import json
import random
import re
import statistics as st
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]


def parser(description):
    """Return a command line with the options that each analysis program has."""
    found = argparse.ArgumentParser(description=description)
    found.add_argument("--out", default="tmp/analysis", help="folder for the result files (default: %(default)s)")
    return found


def write(out, name, value):
    """Write one result file. A result holds texts of the private log, so it goes into the folder of the caller."""
    folder = ROOT / out
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(json.dumps(value, indent=0))


def git(*words):
    return subprocess.run(["git", *words], cwd=ROOT, capture_output=True, text=True).stdout


def records():
    """Read the DreamOn records: the open and closed findings, the other reports of a bug, the runs and the passes."""
    from harness import dreamon_run as d
    from harness.dreamon_evidence import local_search
    from harness.state import Store

    store = Store(str(ROOT), None)
    db = d.database(store, False)
    has = db.execute("SELECT 1 FROM sqlite_master WHERE name='work'").fetchone()
    return argparse.Namespace(
        store=store, search=local_search(store), queue=d.pending(db, d.AREAS), occurrences=d.occurrences(db),
        positions=dict(db.execute("SELECT position,count(*) FROM work GROUP BY 1").fetchall()) if has else {},
        closed=[json.loads(b) for b, in db.execute("SELECT body FROM work WHERE position=4")] if has else [],
        runs=d.history(db),
        passes=[json.loads(b) for b, in db.execute("SELECT body FROM passes ORDER BY rowid")] if has else [])


def moment(seconds, form="%m-%d %H:%M:%S"):
    return datetime.datetime.fromtimestamp(seconds).strftime(form) if seconds else None


def read(data, args):
    from harness.dreamon_evidence import group_key

    q = data.queue
    for row in q:
        row["_key"] = group_key(row)
        row["_occ"] = len(data.occurrences.get((row["area"], row["id"]), ()))
    for name in ("queue", "closed", "runs", "passes"):
        write(args.out, name + ".json", getattr(data, name))
    print("open", len(q), "groups", len({r["_key"] for r in q}), "occurrences", sum(map(len, data.occurrences.values())),
          "for", len(data.occurrences), "bugs")
    print("positions", data.positions)
    print("closed", len(data.closed), "iteration records", len(data.runs), "passes", len(data.passes),
          collections.Counter((x["action"], x["trigger"]) for x in data.passes))
    print("fields", collections.Counter(k for r in q for k in r).most_common(60))


def groups(data, args):
    found = data.search.work_groups(data.queue)
    write(args.out, "work-groups.json", [[reason, name, [r["id"] for r in rows]] for reason, name, rows in found])
    print("findings", len(data.queue), "readings", len(found), dict(collections.Counter(g[0] for g in found)))
    for reason, name, rows in sorted(found, key=lambda g: -len(g[2]))[:args.top]:
        print(f"  {len(rows):4} {reason}: {str(name)[:100]}")


def times(data, args):
    steps = collections.defaultdict(list)
    for r in data.runs:
        for s in r.get("stages", []):
            if s.get("finished_at") and s.get("started_at"):
                steps[r.get("trigger"), s["stage"]].append(s["finished_at"] - s["started_at"])
    for k, v in sorted(steps.items(), key=str):
        print(k, "n", len(v), "sum min", round(sum(v) / 60, 1), "median s", round(st.median(v), 2), "max", round(max(v), 1))
    print("--- manual runs")
    total, count = collections.defaultdict(float), collections.Counter()
    for p in data.passes:
        total[p["action"]] += (p["finished_at"] or p["started_at"]) - p["started_at"]
        count[p["action"]] += 1
        if p["action"] == "run" and p["finished_at"]:
            print(p["id"][:8], moment(p["started_at"], "%m-%d %H:%M"), round((p["finished_at"] - p["started_at"]) / 60, 1),
                  "min ex", p["examined"], "/", p["total"], p["ended_by"], "fixes", len(p.get("fixes") or ()), dict(p["stops"]))
    print({k: (count[k], round(v / 60, 1)) for k, v in total.items()})


def each(data, args):
    """Time of each implement step before and after its commit."""
    total = collections.Counter()
    for r in data.runs:
        for s in r.get("stages", []):
            if s["stage"] != "implement":
                continue
            receipt = (s.get("records") or [{}])[0].get("receipt") or {}
            seconds, commit, before, after, files = s["finished_at"] - s["started_at"], receipt.get("commit"), None, None, []
            if commit:
                at = int(git("show", "-s", "--format=%ct", commit).strip() or 0)
                files = git("show", "--name-only", "--format=", commit).split()
                before, after = at - s["started_at"], s["finished_at"] - at
            total["applied" if commit else "refused"] += seconds
            print(moment(s["started_at"]), r["item"][:12], receipt.get("status"), round(seconds, 1), "to commit",
                  before and round(before, 1), "after", after and round(after, 1), "cpu", s.get("cpu_seconds"),
                  files if commit else str(receipt.get("cause") or s.get("missing"))[:160])
    print(total)


def closures(data, args):
    """Time of the proofs of an earlier correction, share of the wall time of each manual run, and the automatic events."""
    runs, found = data.runs, []
    for r in runs:
        if r.get("stop") == "already_corrected" and r.get("finished_at"):
            last = max((s["finished_at"] for s in r["stages"]), default=r["started_at"])
            found.append((r["finished_at"] - last, r["item"][:12], moment(last)))
    if found:
        print("already_corrected", len(found), "sum min", round(sum(x[0] for x in found) / 60, 1),
              "median s", round(st.median(x[0] for x in found), 1))
        print([(round(a, 1), b, c) for a, b, c in found[-16:]])
    for p in data.passes:
        if p["action"] != "run" or not p["finished_at"] or p["finished_at"] - p["started_at"] < 60:
            continue
        a, b, c, n = p["started_at"], p["finished_at"], collections.Counter(), 0
        for r in runs:
            stages = r.get("stages", [])
            for s in stages:
                if a <= s["started_at"] <= b:
                    c[s["stage"]] += s["finished_at"] - s["started_at"]
            if r.get("stop") == "already_corrected" and r.get("finished_at") and a <= r["finished_at"] <= b:
                c["verify_earlier"] += r["finished_at"] - max((s["finished_at"] for s in stages), default=r["started_at"])
                n += 1
        print(p["id"][:8], moment(a), "wall", round(b - a), {k: round(x) for k, x in c.items()},
              "other", round(b - a - sum(c.values())), "fixes", len(p.get("fixes") or ()), "closed", n)
    events = sorted((p["started_at"], p["finished_at"] or p["started_at"]) for p in data.passes
                    if p["action"] in ("after_event", "background"))
    if events:
        d = [b - a for a, b in events]
        gaps = [events[i + 1][0] - events[i][1] for i in range(len(events) - 1)]
        print("events", len(events), "sum min", round(sum(d) / 60, 1), "median", round(st.median(d), 1),
              "max", round(max(d), 1), *[f"gap<{limit}s {sum(g < limit for g in gaps)}" for limit in (30, 120, 600)])
        print("hours covered", round((events[-1][1] - events[0][0]) / 3600, 1))


def size(value):
    return len(json.dumps(value, ensure_ascii=False))


def parts(value):
    """Each text record or plain value of an evidence packet, so that a repeated one counts one time."""
    if isinstance(value, dict):
        if isinstance(value.get("text"), str):
            yield json.dumps(value, sort_keys=True, ensure_ascii=False)
            return
        for y in value.values():
            yield from parts(y)
    elif isinstance(value, list):
        for y in value:
            yield from parts(y)
    else:
        yield json.dumps(value, ensure_ascii=False)


def material(data, rows):
    found = {}
    for row in rows:
        try:
            found[row["id"]] = data.search.material(row)
        except Exception as error:
            found[row["id"]] = dict(error=str(error))
    return found


def one_packet(packets):
    return sum(map(len, {p for m in packets for p in parts(m)}))


def text(data, args):
    """Characters that an agent reads for each finding alone and for each group."""
    if args.chain:
        import bug_groups

        chain = bug_groups.chain(data, bug_groups.features(data))
        repeated = list(chain["repeated"].values())
        found = [("alone", [i]) for i in chain["alone"]]
        for name, v in chain["tasks"].items():
            found.append((name.split(" | ")[0], [*v, *(m for g in repeated if set(g) & set(v) for m in g if m not in v)]))
    else:
        found = [(reason, [r["id"] for r in rows]) for reason, _, rows in data.search.work_groups(data.queue)]
    if args.sample:
        found = random.Random(3).sample(found, min(args.sample, len(found)))
    wanted = {i for _, v in found for i in v}
    started = time.time()
    packets = material(data, [r for r in data.queue if r["id"] in wanted])
    print("read s", round(time.time() - started, 1), "findings", len(packets), "of", len(data.queue))
    if not packets:
        return
    one = sorted(map(size, packets.values()))
    print("one finding: median", one[len(one) // 2], "mean", sum(one) // len(one), "max", one[-1])
    total = collections.defaultdict(lambda: [0, 0, 0, 0])
    for reason, v in found:
        t = total[reason]
        alone = sum(size(packets[i]) for i in v)
        t[0] += 1
        t[1] += len(v)
        t[2] += alone
        t[3] += alone if len(v) == 1 else one_packet(packets[i] for i in v)
    for reason, (tasks, findings, alone, group) in total.items():
        print(reason, "tasks", tasks, "findings", findings, "each packet", alone, "one packet", group,
              "factor", round(alone / group, 2))
    print("all characters: alone", sum(t[2] for t in total.values()), "in groups", sum(t[3] for t in total.values()))


def samples(data, args):
    """Parts of one evidence packet, 60 random findings, and 12 groups by report and by file."""
    import bug_groups

    if not data.queue:
        return
    rows, feature = {r["id"]: r for r in data.queue}, bug_groups.features(data)
    pick = random.Random(3)
    first = material(data, data.queue[:1])[data.queue[0]["id"]]
    print("parts", {k: size(v) for k, v in first.items()})
    sizes = sorted(map(size, material(data, pick.sample(data.queue, min(60, len(rows)))).values()))
    print(len(sizes), "random findings: median", sizes[len(sizes) // 2], "mean", sum(sizes) // len(sizes), "max", sizes[-1])
    found = collections.defaultdict(list)
    for i, x in feature.items():
        if x["wf"]:
            found["report " + x["wf"]].append(i)
        if x["code"]:
            found["file " + x["code"][0]].append(i)
    for kind in ("report", "file"):
        names = [k for k, v in found.items() if k.startswith(kind) and len(v) >= 4]
        total = unique = count = 0
        for k in pick.sample(names, min(12, len(names))):
            packets = list(material(data, [rows[i] for i in found[k]]).values())
            a, u = sum(map(size, packets)), one_packet(packets)
            total, unique, count = total + a, unique + u, count + len(packets)
            print("  ", k[:60], len(packets), "each packet", a, "one packet", u)
        if unique:
            print(kind, "findings", count, "characters of all packets", total, "of one packet for each group", unique,
                  "factor", round(total / unique, 2))


def look(data, args):
    q, C = data.queue, collections.Counter
    for name in ("check", "kind"):
        print(C(r.get(name) for r in q).most_common(10))
    print(C(r.get("area") for r in q))
    print(C(json.dumps(r.get("bug_level"))[:60] for r in q))
    print(C(len(r.get("refs") or ()) for r in q).most_common(8), C(r.get("occurrences") for r in q).most_common(8))
    print(C(bool(r.get("text")) for r in q), C(str(r.get("component"))[:60] for r in q).most_common(40))
    for r in random.Random(1).sample(q, min(14, len(q))):
        print("-", r["id"][:14], r["position"], "|", r.get("component"), "|",
              (str(r.get("cause")) + " ## " + str(r.get("text")))[:420].replace("\n", " "), "|", r.get("defects", [{}])[:1])


def sample(data, args):
    """Groups with the same text with other values, and groups with the same function."""
    import bug_groups

    o = bug_groups.features(data)

    def grouped(keys):
        g = collections.defaultdict(list)
        for i, x in o.items():
            for k in keys(x):
                g[k if isinstance(k, str) else tuple(k)].append(i)
        return {k: v for k, v in g.items() if len(v) > 1}

    print("#### same text other values")
    for k, v in grouped(lambda x: [x["norm"]] if len(x["norm"]) > 12 else []).items():
        print("==", len(v), k[:80])
        for i in v[:3]:
            print("   ", i[:12], o[i]["ref"], o[i]["component"], "|", o[i]["text"][:170])
    print("#### same function")
    for k, v in grouped(lambda x: x["functions"]).items():
        print("==", len(v), k)
        for i in v:
            print("   ", i[:12], str(o[i]["first"])[:10], o[i]["state"], "|", o[i]["text"][:330])


def functions_of(commit):
    """Return the functions that one commit changed."""
    out = set()
    for n in git("show", "--name-only", "--format=", commit).split():
        if not n.endswith(".py"):
            continue
        try:
            tree = ast.parse(git("show", f"{commit}:{n}"))
        except (SyntaxError, ValueError):
            continue
        lines = set()
        for m in re.finditer(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@", git("show", "-U0", "--format=", commit, "--", n), re.M):
            a, b = int(m[1]), int(m[2] or 1)
            lines |= set(range(a, a + max(b, 1)))
        for x in tree.body:
            for y in [x] if not isinstance(x, ast.ClassDef) else x.body:
                if isinstance(y, (ast.FunctionDef, ast.AsyncFunctionDef)) and lines & set(range(y.lineno, y.end_lineno + 1)):
                    out.add((n, y.name))
    return out


def corrections(data):
    """Return each correction that DreamOn committed."""
    found = []
    for r in data.runs:
        for s in r.get("stages", []):
            if s["stage"] != "implement":
                continue
            c = ((s.get("records") or [{}])[0].get("receipt") or {}).get("commit")
            if not c:
                continue
            p = next((p["id"][:8] for p in data.passes if p["action"] == "run"
                      and p["started_at"] <= s["started_at"] <= (p["finished_at"] or 0)), None)
            files = git("show", "--name-only", "--format=", c).split()
            found.append(dict(item=r["item"], commit=c[:8], run=p, sec=s["finished_at"] - s["started_at"],
                              code=[f for f in files if f.endswith(".py") and not f.startswith("tests/")],
                              tests=[f for f in files if f.startswith("tests/")],
                              functions=sorted(functions_of(c)), at=s["started_at"]))
    return found


def fixes(data, args):
    """Groups of the corrections that DreamOn committed, and of the closures, for each reason and inside one run."""
    C = corrections(data)
    print("corrections", len(C))

    def show(name, keys, within):
        d = collections.defaultdict(list)
        for x in C:
            for k in keys(x):
                d[(x["run"], k) if within else k].append(x)
        left, n, j, out = {x["commit"] for x in C}, 0, 0, []
        for k, v in sorted(d.items(), key=lambda kv: -len(kv[1])):
            w = [x for x in v if x["commit"] in left]
            if len(w) > 1:
                n, j = n + 1, j + len(w)
                left -= {x["commit"] for x in w}
                out.append((k, [x["item"][:9] + " " + x["commit"] for x in w]))
        print(f'{name} {"in one run" if within else "all"}: {j} corrections in {n} groups')
        for o in out:
            print("    ", *o)

    for within in (0, 1):
        show("same code file", lambda x: x["code"], within)
        show("same test file", lambda x: x["tests"], within)
        show("same function", lambda x: [k for k in x["functions"] if not k[0].startswith("tests/")], within)
    write(args.out, "fixes.json", C)
    print("closures", sum(r.get("stop") == "already_corrected" for r in data.runs))
    k = [x["closure"] for x in data.closed if x.get("closure")]
    print("proof", len(k), "distinct commits", len({x.get("commit") for x in k}), "distinct tests",
          len({x.get("test") for x in k}), "by patch", sum("patch" in x for x in k))
    print(collections.Counter(x["commit"][:8] if x.get("commit") else "patch" for x in k).most_common(12))
    print(collections.Counter((x.get("test") or "").rsplit(".", 2)[0] for x in k).most_common(12))
    print("assistance groups", len({r.get("assistance_group") for r in data.queue if r.get("assistance_group")}),
          collections.Counter(a.get("outcome") for r in data.queue for a in r.get("assistance") or ()))
    for folder in args.packets:
        L = sorted(len(Path(f).read_text()) for f in glob.glob(f"{ROOT / folder}/*.json"))
        if L:
            print(folder, "packets", len(L), "characters median", L[len(L) // 2], "max", L[-1], "sum", sum(L))


def inrun(data, args):
    """Groups by file among the findings that each manual run examined."""
    rows = {r["id"]: r for r in [*data.closed, *data.queue]}
    old = set(git("ls-files").split("\n")) | set(git("ls-tree", "-r", "--name-only", args.since).split("\n"))

    def code(r):
        s, out = " ".join(str(r.get(k) or "") for k in ("component", "cause", "text")), []
        for m in re.findall(r"[\w./-]+\.py\b", s):
            m = m.lstrip("./")
            if m in old and not m.startswith("tests/") and m not in out:
                out.append(m)
        return out

    total = collections.Counter()
    for p in data.passes:
        if p["action"] != "run" or not p["finished_at"]:
            continue
        items = list(dict.fromkeys(r["item"] for r in data.runs
                                   if r.get("item") and p["started_at"] <= r["started_at"] <= p["finished_at"]))
        items = [i for i in items if i in rows]
        if len(items) < 9 or p["finished_at"] - p["started_at"] < 120:
            continue
        g = collections.defaultdict(list)
        for i in items:
            for f in code(rows[i])[:1]:
                g[f].append(i)
        m = {k: v for k, v in g.items() if len(v) > 1}
        total.update({"findings": len(items), "in groups": sum(map(len, m.values())), "groups": len(m)})
        print(p["id"][:8], "findings", len(items), "with a file", sum(map(len, g.values())), "groups", len(m),
              {k: [x[:7] for x in v] for k, v in m.items()})
    print(total)


COMMANDS = dict(read=read, groups=groups, times=times, text=text, each=each, closures=closures, samples=samples,
                look=look, sample=sample, fixes=fixes, inrun=inrun)


def main(argv=None):
    p = parser(__doc__)
    p.add_argument("command", nargs="?", choices=["summary", *COMMANDS], default="summary",
                   help="summary (default) runs read, groups, times and text")
    p.add_argument("--top", type=int, default=20, help="groups: number of largest groups to print")
    p.add_argument("--sample", type=int, default=0, help="text: number of random groups to measure (default: all)")
    p.add_argument("--chain", action="store_true", help="text: use the wider grouping of bug_groups.py chain")
    p.add_argument("--since", default="b128bc4d", help="inrun: earlier commit whose files also count")
    p.add_argument("--packets", nargs="*", default=["tmp/dreamon-high/pk", "tmp/dreamon-focus/pk"],
                   help="fixes: folders with assignment packets")
    args = p.parse_args(argv)
    data = records()
    for name in ("read", "groups", "times", "text") if args.command == "summary" else (args.command,):
        print("=====", name)
        COMMANDS[name](data, args)


if __name__ == "__main__":
    main()
