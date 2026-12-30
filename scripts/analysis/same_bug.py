#!/usr/bin/env python3
"""Find two reports of the same bug: equal words from 0.7 in one report or one file. It reads the DreamOn records only."""
import collections
import json
import math
import random
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]

from harness.dreamon_evidence import MESSAGE, finding_text, record_text  # noqa: E402

THRESHOLD = 0.7
REPORT = r"^workflow-wf_[0-9a-f-]+?(?=-[0-9a-f]{12}$)"


def report_of(row):
    """Return the workflow report of a finding, or None."""
    case = str((row.get("defects") or [{}])[0].get("case") or "")
    found = re.match(REPORT, case)
    return found[0] if found else None


def same_bug_pairs(rows, files, threshold=THRESHOLD, *, any_place=False, messages=False):
    """Return (equal words, id, id) of the findings that report the same bug, the highest value first.

    `files(row)` returns the program files of a finding. Two findings need one report or one file, except with `any_place`.
    A generated message states no cause, so it joins nothing, except with `messages`. The word weights come from `rows`.
    """
    rows = {r["id"]: r for r in rows}
    texts = {i: finding_text(r) for i, r in rows.items()}
    docs = {i: collections.Counter(re.findall(r"[a-z_]{3,}", t.lower())) for i, t in texts.items()}
    df = collections.Counter(w for d in docs.values() for w in d)
    inverse = collections.defaultdict(list)
    vectors = {}
    for i, d in docs.items():
        v = {w: (1 + math.log(c)) * math.log(len(docs) / df[w]) for w, c in d.items()}
        n = math.sqrt(sum(x * x for x in v.values())) or 1
        vectors[i] = {w: x / n for w, x in v.items()}
        for w, x in vectors[i].items():
            inverse[w].append((i, x))
    place = {i: (report_of(r), set(files(r))) for i, r in rows.items()}
    skip = set() if messages else {i for i, t in texts.items() if MESSAGE.search(t)}
    pairs = []
    for i, v in vectors.items():
        c = collections.Counter()
        for w, x in v.items():
            for j, y in inverse[w]:
                if j > i:
                    c[j] += x * y
        for j, x in c.items():
            x = round(x, 2)
            if x < threshold or i in skip or j in skip:
                continue
            (a, one), (b, other) = place[i], place[j]
            if any_place or (a and a == b) or one & other:
                pairs.append((x, i, j))
    return sorted(pairs, reverse=True)


def joined(pairs):
    """Return the groups that the pairs connect, the largest first."""
    par = {}

    def root(x):
        while par.setdefault(x, x) != x:
            x = par[x]
        return x

    for _, i, j in pairs:
        par[root(i)] = root(j)
    found = collections.defaultdict(list)
    for i in list(par):
        found[root(i)].append(i)
    return sorted(found.values(), key=len, reverse=True)


def main(argv=None):
    import dreamon_stats

    p = dreamon_stats.parser(__doc__)
    p.add_argument("--threshold", type=float, default=THRESHOLD, help="lowest value of equal words (default: %(default)s)")
    p.add_argument("--any-place", action="store_true", help="join findings of different reports and files too")
    p.add_argument("--messages", action="store_true", help="join generated messages too")
    p.add_argument("--list", nargs=2, type=float, metavar=("LOW", "HIGH"), help="print the pairs from LOW to HIGH")
    p.add_argument("--groups", action="store_true", help="print the groups from --threshold")
    p.add_argument("--bands", action="store_true", help="print random pairs of 4 value ranges")
    p.add_argument("--full", action="store_true", help="write the complete text of each finding into full.json")
    args = p.parse_args(argv)
    data = dreamon_stats.records()
    rows = {r["id"]: r for r in data.queue}
    started = time.time()
    floor = min([args.threshold, 0.35, *(args.list or ())[:1]])
    import bug_groups  # It names the program files of a finding, also a test file outside `tests/`.

    named = bug_groups.features(data)
    every = same_bug_pairs(data.queue, lambda r: named[r["id"]]["code"], floor, any_place=args.any_place,
                           messages=args.messages)
    pairs = [x for x in every if x[0] >= args.threshold]
    dreamon_stats.write(args.out, "pairs.json", every)
    print("findings", len(rows), "seconds", round(time.time() - started, 1))
    for level in (.9, .8, .7, .6, .5, .4):
        g = joined(x for x in every if x[0] >= level)
        print(level, "pairs", sum(x[0] >= level for x in every), "groups", len(g), "findings", sum(map(len, g)),
              "fewer", sum(map(len, g)) - len(g), "largest", [len(v) for v in g[:8]])

    def line(i, width=230):
        return f'{i[:12]} {report_of(rows[i]) and report_of(rows[i])[-12:]} {str(rows[i].get("component"))[:30]} | ' \
            + finding_text(rows[i])[:width].replace("\n", " ")

    if args.list:
        for x, i, j in every:
            if args.list[0] <= x < args.list[1]:
                print(x, line(i), "\n        ", line(j))
    if args.groups:
        for v in joined(pairs):
            print("==", len(v))
            for i in v[:14]:
                print("   ", line(i, 240))
    if args.bands:
        pick = random.Random(7)
        for a, b, n in ((.8, 1.01, 14), (.65, .8, 14), (.5, .65, 16), (.4, .5, 12)):
            band = [x for x in every if a <= x[0] < b]
            print(f"######## {a}-{b}: {len(band)} pairs")
            for x, i, j in pick.sample(band, min(n, len(band))):
                print(x, line(i, 210), "\n    ", line(j, 210))
    if args.full:
        records, full = data.search.log().records, {}
        for i, r in rows.items():
            refs = [x for x in data.search.own_refs(r) if x in records]
            full[i] = record_text(records[refs[0]]) if refs else (r.get("cause") or "") + " " + (r.get("text") or "")
        dreamon_stats.write(args.out, "full.json", full)
        lengths = sorted(map(len, full.values()))
        print("complete texts", len(full), "median characters", lengths[len(lengths) // 2] if lengths else 0,
              "cut in the queue", sum(len(full[i]) > len(finding_text(rows[i])) + 20 for i in full))


if __name__ == "__main__":
    main()
