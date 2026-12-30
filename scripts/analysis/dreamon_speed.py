#!/usr/bin/env python3
"""Measure the seconds of DreamOn corrections, to compare before and after a speed change. It changes no project file."""
import collections
import json
import os
import resource
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "kb"), str(Path(__file__).resolve().parent)]

import dreamon_stats  # noqa: E402

T = "tests.test_dreamon_trials.Trials."
LOG = ("0f0ad429", "tests.test_loop_cleanup.ClassTest.test_the_write_ahead_log_of_a_database_that_stays_also_stays")
SETS = dict(
    E=[("37e12375", T + "test_the_commit_names_the_wrong_behavior_and_the_change"),
       ("44539ca5", T + "test_a_patch_that_puts_the_bug_back_proves_a_correction_of_the_first_commit"),
       ("ba2c5088", T + "test_a_repeated_trial_after_another_commit_runs_the_named_test_only")],
    L=[("d5cddccd", "tests.test_loop_cleanup.ExclusionTest.test_a_program_that_does_not_start_shows_no_process"), LOG],
    U=[LOG, ("c7ba7e16",
             "tests.test_database.Silence.test_an_export_on_a_silent_line_ends_at_the_client_limit_and_leaves_no_file")])


def cpu():
    return sum(resource.getrusage(resource.RUSAGE_CHILDREN)[:2])


def committed(data):
    """Return the named test of each correction that DreamOn committed."""
    tests = []
    for r in data.runs:
        c = r.get("correction")
        if c and c.get("checks") and any(((s.get("records") or [{}])[0].get("receipt") or {}).get("commit")
                                         for s in r["stages"] if s["stage"] == "implement"):
            if c["checks"]["failure"] not in tests:
                tests.append(c["checks"]["failure"])
    return tests


def outside(args):
    """Seconds of the parts of one correction outside its tests."""
    import loop_sandbox as sandbox
    from harness import dreamon_effect, dreamon_run
    from harness.state import Store

    store = Store(str(ROOT), session="analysis")

    def timed(name, call):
        a, c = time.monotonic(), time.process_time()
        call()
        print(f"{time.monotonic() - a:6.2f} s {time.process_time() - c:6.2f} cpu", name, flush=True)

    for _ in range(args.rounds):
        timed("snapshot", store.snapshot)
        timed("evidence of the area engine (one _current_finding)",
              lambda: dreamon_run.evidence(store, ["engine"], store.snapshot(), False, []))
        last = dict(mark={}, rows={})
        last["rows"] = dreamon_run.evidence(store, ["engine"], store.snapshot(), False, [], mark=last["mark"])
        ident = next((ident for (_, ident), row in last["rows"].items() if dreamon_run.marked(row)), None)
        timed("one _current_finding after this read, with equal sources",
              lambda: dreamon_run.present_finding(store, "engine", ident, last=last))
        timed("policy_digest", lambda: dreamon_effect.policy_digest(store))
        if hasattr(sandbox, "project_masks"):
            timed("project_masks (each test process in the repository)", lambda: sandbox.project_masks(ROOT))
    print("load", os.getloadavg()[0])


def trial(args):
    """Seconds of the tests of real corrections, one after the other and in one group."""
    import improve

    S, work = SETS[args.set], Path(args.work)
    tree, patches = work / args.set / "tree", work / (args.set + "-p")
    patches.mkdir(parents=True, exist_ok=True)
    for c, _ in S:
        (patches / c).write_text(dreamon_stats.git("diff", "--binary", c + "^", c))

    def fresh():
        if (work / args.set).exists():
            shutil.rmtree(work / args.set)
        t = time.monotonic()
        improve.copy_tracked(ROOT, tree, S[0][0] + "^")
        improve.leave_out_settings(tree)
        return time.monotonic() - t

    def put(c, *options):
        r = improve.git(tree, "apply", *options, str(patches / c))
        if r.returncode:
            raise SystemExit(f"{c}: {r.stderr}")

    def run(tests):
        outcomes = improve.run_tests(tree, tests, work / args.set / "out.txt")["outcomes"]
        return [improve.named_outcome(outcomes, t) for t in tests]

    for _ in range(args.rounds):
        with improve.child_context(sandbox=True):
            copy, rows = fresh(), []
            for c, test in S:
                t, u = time.monotonic(), cpu()
                put(c, "--include=tests/*")
                a = run([test])
                put(c, "--exclude=tests/*")
                b = run([test])
                rows.append((round(time.monotonic() - t, 1), round(cpu() - u, 1), a, b))
            copy2 = fresh()
            t, u = time.monotonic(), cpu()
            for c, _ in S:
                put(c, "--include=tests/*")
            a = run([x for _, x in S])
            for c, _ in S:
                put(c, "--exclude=tests/*")
            b = run([x for _, x in S])
            group = round(time.monotonic() - t, 1), round(cpu() - u, 1), a, b
        print(json.dumps(dict(set=args.set, copy=[round(copy, 1), round(copy2, 1)], alone=rows,
                              alone_sum=round(sum(r[0] for r in rows), 1), alone_cpu=round(sum(r[1] for r in rows), 1),
                              group=group, load=os.getloadavg()[0])), flush=True)
    shutil.rmtree(work / args.set)


def process(args):
    """Seconds of the named tests at HEAD: one process for each test, one for each test file, and one for all."""
    import improve

    tests, work = committed(dreamon_stats.records()), Path(args.work) / "head"
    tree = work / "tree"
    if work.exists():
        shutil.rmtree(work)
    t = time.monotonic()
    improve.copy_tracked(ROOT, tree)
    improve.leave_out_settings(tree)
    print("copy", round(time.monotonic() - t, 1), "load", os.getloadavg()[0], "tests", len(tests), flush=True)

    def run(names):
        t, u = time.monotonic(), cpu()
        o = improve.run_tests(tree, names, work / "out.txt")["outcomes"] or {}
        return (round(time.monotonic() - t, 1), round(cpu() - u, 1),
                dict(collections.Counter(improve.named_outcome(o, n) for n in names)))

    with improve.child_context(sandbox=True):
        alone = {}
        for n in tests:
            alone[n] = run([n])
            print(alone[n], n, flush=True)
        good, files = [n for n in tests if alone[n][2] == {"passed": 1}], collections.defaultdict(list)
        for n in good:
            files[n.rsplit(".", 2)[0]].append(n)
        for k, v in files.items():
            if len(v) > 1:
                print("FILE", k, len(v), "alone", round(sum(alone[n][0] for n in v), 1), "s",
                      round(sum(alone[n][1] for n in v), 1), "cpu; together", run(v), flush=True)
        for limit in (15, 40):
            v = [n for n in good if alone[n][0] <= limit]
            print("ALL up to", limit, "s:", len(v), "alone", round(sum(alone[n][0] for n in v), 1), "s",
                  round(sum(alone[n][1] for n in v), 1), "cpu; together", run(v), "load", os.getloadavg()[0], flush=True)
    shutil.rmtree(work)


def start(args):
    """CPU seconds of one Python process that only imports the test module of a real correction, in the repository."""
    modules = dict.fromkeys(m for t in committed(dreamon_stats.records())
                            if "ontology" not in (m := t.rsplit(".", 2)[0]))

    def go(code):
        t, u = time.monotonic(), cpu()
        p = subprocess.run([str(ROOT / ".venv/bin/python"), "-B", "-c",
                            "import sys;sys.path[:0]=['tests','kb','.'];" + code], cwd=ROOT, capture_output=True, text=True)
        return round(time.monotonic() - t, 2), round(cpu() - u, 2), p.returncode

    print("empty process", [go("pass") for _ in range(3)])
    values = []
    for m in modules:
        a = sorted(go("import " + m) for _ in range(2))[0]
        values.append(a[1])
        print(a, m)
    if values:
        values.sort()
        print("modules", len(values), "median cpu", values[len(values) // 2], "sum", round(sum(values), 1))


def main(argv=None):
    p = dreamon_stats.parser(__doc__)
    p.add_argument("command", choices=["outside", "trial", "process", "start"])
    p.add_argument("--set", choices=sorted(SETS), default="E", help="trial: the set of corrections")
    p.add_argument("--rounds", type=int, default=2, help="outside and trial: number of measurements")
    p.add_argument("--work", help="folder for the test trees (default: a new temporary folder)")
    args = p.parse_args(argv)
    args.work = args.work or tempfile.mkdtemp(prefix="dreamon-speed-")
    os.chdir(ROOT)
    dict(outside=outside, trial=trial, process=process, start=start)[args.command](args)


if __name__ == "__main__":
    main()
