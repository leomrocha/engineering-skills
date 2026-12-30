#!/usr/bin/env python3
"""Find two reports of the same bug: equal words from 0.7 in one report or one file. It reads the DreamOn records only."""
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]

from harness.dreamon_evidence import SAME_BUG, finding_text, joined, record_text, report_of, same_bug_pairs  # noqa: E402


def main(argv=None):
    import dreamon_stats

    p = dreamon_stats.parser(__doc__)
    p.add_argument("--threshold", type=float, default=SAME_BUG, help="lowest value of equal words (default: %(default)s)")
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
