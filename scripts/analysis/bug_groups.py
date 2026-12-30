#!/usr/bin/env python3
"""Study the groups of the open findings beyond `work_groups` of DreamOn. It reads the records, the code and Git only."""
import ast
import collections
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]

import dreamon_stats  # noqa: E402
import same_bug  # noqa: E402
from harness.dreamon_evidence import MESSAGE, finding_text  # noqa: E402

git = dreamon_stats.git


def code_index():
    """Return the definitions, the line spans and the called names of each program file."""
    files = [f for f in git("ls-files", "harness", "kb", "skills", "scripts", "installers").split("\n")
             if f.endswith(".py") and "/tests/" not in f and not f.startswith("harness/benchmark/render")]
    defs, span, calls = collections.defaultdict(set), {}, collections.defaultdict(set)
    for f in files:
        try:
            tree = ast.parse((ROOT / f).read_text())
        except (OSError, SyntaxError, ValueError):
            continue
        for x in ast.walk(tree):
            if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)):
                defs[x.name].add(f)
                span[f, x.name] = x.lineno, x.end_lineno
                for y in ast.walk(x):
                    if isinstance(y, ast.Call):
                        calls[f, x.name].add(getattr(y.func, "id", getattr(y.func, "attr", None)))
    return dict(files=files, defs=defs, span=span, calls=calls)


def named_functions(text, code, defs):
    """Return the functions of the repository that a text names. `code` holds the program files of the finding."""
    found = set()
    for w in set(re.findall(r"(?<![\w/.-])(?:\w+\.)?([A-Za-z_]\w{2,})\b(?!\.(?:py|md|json)|/)", text)):
        if w not in defs:
            continue
        inside = defs[w] & set(code)
        quoted = re.search(r"`(?:[\w.]*\.)?" + w + r"(?:\([^`]*\))?`|\b" + w + r"\(|\b_?" + w
                           + r"\b(?=.{0,12}\((?:line|lines))", text) or "_" in w
        if quoted and len(inside) == 1:
            found.add((next(iter(inside)), w))
        elif quoted and "_" in w and len(defs[w]) == 1:
            found.add((next(iter(defs[w])), w))
    return sorted(found)


def features(data, index=None):
    """Return for each open finding the facts that can join it to another one."""
    index = index or code_index()
    files = set(git("ls-files").split("\n"))
    base = collections.defaultdict(set)
    for n in files:
        base[n.rsplit("/", 1)[-1]].add(n)

    def real(n):
        if n in files:
            return n
        m = base.get(n.rsplit("/", 1)[-1], ())
        return next(iter(m)) if len(m) == 1 else None

    out = {}
    for r in data.queue:
        s, found = finding_text(r), []
        for x in (str(r.get("component") or ""), s):
            for m in re.findall(r"[\w./-]+\.(?:py|md|json|sql|toml|ts|js|yaml|sh)\b", x):
                if (n := real(m.lstrip("./"))) and n not in found:
                    found.append(n)
        code = [f for f in found if f.endswith(".py") and not f.startswith("tests/")]
        defect = (r.get("defects") or [{}])[0]
        out[r["id"]] = dict(
            text=s, files=found, code=code, tests=[f for f in found if f.startswith("tests/") and f.endswith(".py")],
            functions=named_functions(s, code, index["defs"]), wf=same_bug.report_of(r), case=defect.get("case") or "",
            component=r.get("component"), state=defect.get("state"), ref=(r.get("refs") or [None])[0], first=r.get("first"),
            level=(re.match(r"\s*\[(\w+)", s) or [None, None])[1],
            norm=re.sub(r"\s+", " ", re.sub(r'`[^`]*`|\S*[\d/]\S*|"[^"]*"', "#", s)).strip().lower(),
            commits=[c for c in re.findall(r"\b[0-9a-f]{7,40}\b", s) if re.search("[a-f]", c) and re.search(r"\d", c)])
    return out


def reasons(data, o):
    """Count the groups of the open findings for each reason alone."""
    def show(name, keys):
        g = collections.defaultdict(set)
        for i, ks in keys.items():
            for k in ks:
                g[k].add(i)
        multi = {k: v for k, v in g.items() if len(v) > 1}
        inside = set().union(*multi.values()) if multi else set()
        left, used, count = set(keys), 0, 0      # Each finding goes to its largest group one time.
        for k, v in sorted(multi.items(), key=lambda kv: -len(kv[1])):
            w = v & left
            if len(w) > 1:
                used, count = used + 1, count + len(w)
                left -= w
        print(f"{name}: with this fact {sum(bool(k) for k in keys.values())} of {len(keys)}; groups of 2+ {len(multi)}; "
              f"findings in them {len(inside)}; each finding one time: {count} findings in {used} groups, "
              f"{count - used} fewer; largest {sorted(map(len, multi.values()), reverse=True)[:12]}")

    facts = dict(same_text_other_values=lambda x: [x["norm"]] if len(x["norm"]) > 12 else [],
                 same_file=lambda x: x["code"][:1], any_same_file=lambda x: x["code"],
                 same_function=lambda x: x["functions"], same_test_file=lambda x: x["tests"],
                 same_report=lambda x: [x["wf"]] if x["wf"] else [],
                 same_component=lambda x: [x["component"]] if x["component"] else [],
                 same_commit_named=lambda x: x["commits"],
                 same_file_same_report=lambda x: [(x["wf"], x["code"][0])] if x["wf"] and x["code"] else [])
    for label, ids in dict(all=list(o), code=[i for i, x in o.items() if x["code"]]).items():
        print("==", label, len(ids))
        for name, f in facts.items():
            show(name, {i: f(o[i]) for i in ids})


def calls(data, o, index=None):
    """What a call graph and `git blame` add for the open findings and for the corrections."""
    index = index or code_index()
    defs, span = index["defs"], index["span"]
    fn = {i: set(map(tuple, x["functions"])) for i, x in o.items() if x["functions"]}
    by = collections.defaultdict(set)
    for i, k in fn.items():
        for z in k:
            by[z].add(i)
    multi = {k: v for k, v in by.items() if len(v) > 1}
    print("findings that name a function", len(fn), "of", len(o))
    print("functions named by 2+ findings", len(multi), "findings in them", len(set().union(*multi.values()) if multi else ()),
          "sizes", sorted(((len(v), k[1]) for k, v in multi.items()), reverse=True)[:15])
    edge = set()      # A call to a name with one definition.
    for (f, n), c in index["calls"].items():
        for m in c:
            d = defs.get(m) or ()
            if len(d) == 1 and (next(iter(d)), m) != (f, n):
                edge.add(((f, n), (next(iter(d)), m)))
    print("files", len(index["files"]), "call edges with one definition", len(edge), "of calls",
          sum(len(c) for c in index["calls"].values()))
    pairs = {}
    for i in fn:
        for j in fn:
            if i != j and not fn[i] & fn[j]:
                for a in fn[i]:
                    for b in fn[j]:
                        if (a, b) in edge:
                            pairs[tuple(sorted((i, j)))] = a, b
    new = {k: v for k, v in pairs.items() if not set(o[k[0]]["code"]) & set(o[k[1]]["code"])}
    print("finding pairs joined by one call", len(pairs), "of them with no common file", len(new))
    for (i, j), (a, b) in list(new.items())[:25]:
        print(i[:9], a, "->", j[:9], b, "\n    ", o[i]["text"][:150].replace("\n", " "), "\n    ",
              o[j]["text"][:150].replace("\n", " "))
    C, linked = dreamon_stats.corrections(data), []
    for a in range(len(C)):
        for b in range(a + 1, len(C)):
            A, B = ({x for x in C[n]["functions"] if not x[0].startswith("tests/")} for n in (a, b))
            link = [(x, y) for x in A for y in B if (x, y) in edge or (y, x) in edge]
            if link:
                linked.append((C[a]["item"][:10], C[b]["item"][:10], bool(set(C[a]["code"]) & set(C[b]["code"])), link[0]))
    print("correction pairs joined by one call", len(linked))
    for x in linked:
        print("   ", *x)
    started, blame = time.time(), collections.defaultdict(set)
    for z in by:
        r = git("blame", "--porcelain", "-L", f"{span[z][0]},{span[z][1]}", "--", z[0])
        c = collections.Counter(re.findall(r"^([0-9a-f]{40}) ", r, re.M))
        if c:
            blame[c.most_common(1)[0][0][:8]] |= by[z]
    m = {k: len(v) for k, v in blame.items() if len(v) > 1}
    print("git blame s", round(time.time() - started, 1), "functions", len(by))
    print("commits that wrote most lines of the named function, with 2+ findings", len(m),
          sorted(m.items(), key=lambda kv: -kv[1])[:12])


def chain(data, o, wide=False):
    """Put each open finding into one group by the first reason that joins it to another one.

    A function joins when a file that the finding names holds it. `wide` also takes a function of another file.
    """
    members = {i: [i] for i in o}
    for group in same_bug.joined(same_bug.same_bug_pairs(data.queue, lambda r: o[r["id"]]["code"])):
        for i in group:
            del members[i]
        members[group[0]] = group
    print("after \"same text in one report or file\":", len(o), "->", len(members))
    left = [min(v, key=lambda i: (o[i]["level"] is None, i)) for v in members.values()]
    repeated = {v[0]: v for v in members.values() if len(v) > 1}
    steps = [
        ("same message without a cause", lambda i: [re.sub(r"\s+", " ", re.split(
            r"Evidence event|(?<=signals) |Check the journal", o[i]["text"])[0])[:60]] if MESSAGE.search(o[i]["text"]) else []),
        ("same function", lambda i: [":".join(k) for k in o[i]["functions"]
                                     if k[1] != "eng_sk" and (wide or k[0] in o[i]["files"])]),
        ("same file", lambda i: [c for c in o[i]["code"][:1] if c != "harness/operations.py"]),
        ("same report", lambda i: [o[i]["wf"]] if o[i]["wf"] else [])]
    tasks = {}
    for name, key in steps:
        g = collections.defaultdict(list)
        for i in left:
            for k in key(i):
                g[k].append(i)
        done, sizes = set(), []
        for k, v in sorted(g.items(), key=lambda kv: -len(kv[1])):
            w = [i for i in v if i not in done]
            if len(w) > 1:
                tasks[name + " | " + k] = w
                done |= set(w)
                sizes.append(len(w))
        left = [i for i in left if i not in done]
        sizes.sort()
        print(name, ": findings", sum(sizes), "in groups", len(sizes), "median size",
               sizes[len(sizes) // 2] if sizes else 0, "largest", sizes[-3:])
    print("alone", len(left))
    print("reading tasks", len(tasks) + len(left), "from", len(o))
    named = ("workflow report", "discussion", "knowledge", "user message")
    print(collections.Counter(o[i]["component"] if o[i]["component"] in named else "file" if o[i]["code"] else "other"
                               for i in left))
    inside = collections.Counter(k.split(" | ")[0] for k, v in tasks.items() for i in v if o[i]["level"])
    levels = collections.Counter(x["level"].lower() for x in o.values() if x["level"])
    print("findings with a level", sum(levels.values()), dict(levels), "in groups", dict(inside))
    return dict(tasks=tasks, alone=left, repeated=repeated)


def main(argv=None):
    p = dreamon_stats.parser(__doc__)
    p.add_argument("command", nargs="?", choices=["chain", "work", "reasons", "calls"], default="chain",
                   help="chain (default): one group for each finding; work: groups of work_groups; "
                        "reasons: counts for each reason alone; calls: call graph and groups by commit")
    p.add_argument("--wide", action="store_true", help="chain: a function of a file that the finding does not name also joins")
    args = p.parse_args(argv)
    data = dreamon_stats.records()
    if args.command == "work":
        args.top = 20
        return dreamon_stats.groups(data, args)
    index = code_index()
    o = features(data, index)
    dreamon_stats.write(args.out, "features.json", o)
    if args.command == "chain":
        dreamon_stats.write(args.out, "chain.json" if args.wide else "chain-strict.json", chain(data, o, args.wide))
    elif args.command == "reasons":
        reasons(data, o)
    else:
        calls(data, o, index)


if __name__ == "__main__":
    main()
