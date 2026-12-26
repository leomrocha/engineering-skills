"""Read session evidence without treating retrieval or storage as application."""
from collections import Counter, defaultdict
from contextlib import closing
import json
import sqlite3

from . import capture, dreamon_run, incidents, reported_work as journal, workflow_usage

ERRORS = (OSError, ValueError, TypeError, KeyError, AttributeError, sqlite3.Error)


def _ledger(store):
    links, milestones = set(), []
    with closing(dreamon_run.database(store, False)) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "work" in tables:
            for body, in db.execute("SELECT body FROM work WHERE position>=0"):
                record = json.loads(body)
                links.update(key for key in record.get("evidence", []) if isinstance(key, str))
        if "milestones" in tables:
            for body, in db.execute("SELECT body FROM milestones"):
                item = json.loads(body)
                if item["project"] == store.key:
                    milestones.append((item["revision"], item["phase"]))
    return links, milestones


def _disposition(duty, seen, ident, position, order, observed, store, by_id):
    """Check prior source, query and current decision independently. No execution authority."""
    source = duty.get("source")
    rev = duty.get("revision")
    query = seen.get("query")
    if (not isinstance(source, str) or source == ident or type(rev) is not int
            or (source, rev) not in by_id or seen.get("revision") != rev
            or not journal.readable(duty.get("requires"))):
        return "source_gap"
    record = journal.event_key(store, source, rev)
    if not isinstance(query, str) or len(observed.get(query, ())) != 1:
        return "query_gap"
    call = observed[query][0]
    if (len(observed.get(record, ())) != 1 or observed[record][0].get("kind") != "work.reported"
            or observed[record][0].get("revision") != rev or not order[record] < order[query] < position
            or call.get("kind") != "use" or call.get("family") != "recall"):
        return "order_or_identity_gap"
    if not isinstance(call.get("refs"), list) or source not in call["refs"]:
        return "reference_gap"
    if journal.digest([source, rev]) not in (call.get("returned_revisions") or []):
        return "revision_gap"
    if (not journal.readable(seen.get("evidence")) or not journal.readable(seen.get("reason"))
            or seen.get("status") != "observed" or seen.get("retrieved") is not True):
        return "decision_gap"
    return "reported_use" if seen.get("used") is True else (
        "reported_rejection" if seen.get("used") is False else "decision_gap")


def _direct(store, state, events, consolidated, milestones, detail, inventory, waiting=()):
    observed = defaultdict(list)
    for row in events:
        observed[row["event_id"]].append(row)
    traces, commits, by_id = [], Counter(), {}
    counts, duties = Counter(), []
    order = {r["event_id"]: i for i, r in enumerate(events)}
    for ident, entry in journal.entries(state).items():
        if not isinstance(entry, dict) or not journal.owned(store, entry):
            continue
        try:
            journal.check_entry(entry)
        except ERRORS:
            counts["damaged"] += 1
            continue
        given = {}
        for revision in entry["revisions"]:
            given.update(revision["given"])
            rev = revision["revision"]
            key = journal.event_key(store, ident, rev)
            rows = observed[key]
            event = rows[0] if len(rows) == 1 else {}
            if not rows:
                link = "capture_not_observed"
            elif event.get("kind") != "work.reported" or event.get("revision") != rev:
                link = "conflicting_capture"
            elif key in waiting:
                link = "awaiting_collection"
            elif event.get("failures") == 0:
                link = "no_finding_required"
            elif consolidated is None:
                link = "consolidation_unknown"
            elif key in consolidated:
                link = "consolidated"
            else:
                link = "consolidation_not_observed"
            counts[link] += 1
            decisions = journal.parts(given, "decisions")
            reason = any(journal.readable(v.get("decision")) and journal.readable(v.get("reason"))
                         for _, v in decisions)
            missing = [k for k in ("object", "goal", "result") if not journal.readable(given.get(k))]
            if not reason:
                missing.append("decision_reason")
            if not isinstance(given.get("checks"), dict) or not any(
                    isinstance(given["checks"].get(k), list) and any(map(journal.readable, given["checks"][k]))
                    for k in ("passed", "failed")):
                missing.append("check_evidence")
            trace = dict(event_id=key, revision=rev, collection=link, missing=missing,
                         decision_reason=reason, authority="NONE")
            current = revision["given"]
            observations = current.get("observations")
            observations = observations if isinstance(observations, dict) else {}
            if isinstance(given.get("duties"), dict):
                for name in (given["duties"] if "duties" in current else observations):
                    seen = observations.get(name)
                    duty = given["duties"].get(name)
                    if isinstance(duty, dict) and duty.get("kind") == "memory":
                        duties.append((ident, duty, seen if isinstance(seen, dict) else {}, trace))
            traces.append(trace)
            by_id[ident, rev] = (given.get("commit"), trace)
        if isinstance(given.get("commit"), str):
            commits[given["commit"]] += 1
    # A revision link alone can never identify the task or verify the solution.
    coverage = dict(eligible=None, qualifying=None, submitted=None)
    if inventory is not None:
        tasks, excluded = defaultdict(set), 0
        for item in inventory:
            if item.get("eligible") is False:
                excluded += 1
                continue
            if (not isinstance(item.get("id"), str) or not item["id"] or type(item.get("revision")) is not int
                    or item["revision"] < 1 or not isinstance(item.get("commit"), str) or not item["commit"]):
                raise ValueError("independent inventory needs a task ID, revision and source commit")
            tasks[item["id"]].add((item["revision"], item["commit"]))
        matched, qualified, conflicts, broken = 0, 0, 0, 0
        for ident, links in tasks.items():
            if len(links) != 1:
                conflicts += 1
                continue
            rev, expected = next(iter(links))
            found = by_id.get((ident, rev))
            if found:
                if found[0] != expected:
                    broken += 1
                    continue
                matched += 1
                qualified += int(not found[1]["missing"])
        coverage = dict(eligible=len(tasks), submitted=matched, qualifying=qualified, excluded=excluded,
                        conflicting=conflicts, wrong_commit=broken,
                        absent=len(tasks)-matched-conflicts-broken)
    out = dict(records=len({k for k, _ in by_id}), revisions=len(traces), links=dict(counts),
               reason_coverage=sum(bool(t["decision_reason"]) for t in traces), inventory=coverage,
               project_milestones=None if milestones is None else dict(
                   phases=dict(Counter(phase for _, phase in milestones)),
                   matching_commit=sum(bool(commits[c]) for c, _ in milestones)))
    dispositions = Counter()
    for ident, duty, seen, trace in duties:
        event = trace["event_id"]
        link = (_disposition(duty, seen, ident, order[event], order, observed, store, by_id)
                if len(observed[event]) == 1 and trace["collection"] != "conflicting_capture"
                and trace["decision_reason"] else "decision_gap")
        dispositions[link] += 1
        trace.setdefault("recall", []).append(link)
    out["recall_dispositions"] = dict(dispositions)
    if detail:
        out["rows"] = traces
    return out


def read(store, *, detail=False, inventory=None):
    """Callers can supply a task inventory from an independent work queue."""
    from . import memory_trace
    state = store.snapshot()
    offsets = {}
    events, diagnostics = incidents.events(store, offsets=offsets)
    rows = [e for e in events if e.get("project") == store.key and e.get("session") == store.session]
    gaps, waiting = [], set()
    if rows:
        try:
            setting = incidents.settings(store)
            cursor = capture._position(capture._log_state(setting), setting, offsets["size"])
            waiting = {e["event_id"] for e in rows
                       if offsets[store.key, store.session, e["event_id"]] > cursor}
        except ERRORS:
            gaps.append("collection cursor")
    try:
        consolidated, milestones = _ledger(store)
    except ERRORS:
        gaps.append("DreamOn ledger")
        consolidated = milestones = None
    try:
        direct = _direct(store, state, rows, consolidated, milestones, detail, inventory, waiting)
    except ERRORS:
        gaps.append("journal or independent inventory")
        direct = None
    try:
        managed = memory_trace.report(store, state, events=rows, diagnostics=diagnostics, consolidated=consolidated)
        if not detail:
            managed = {k: v for k, v in managed.items() if k not in ("rows", "references")}
    except ERRORS:
        gaps.append("managed operations")
        managed = None
    try:
        collector = capture.collector_status(store)
    except ERRORS:
        gaps.append("collector receipts")
        collector = None
    counts = Counter(r["event_id"] for r in rows)
    calls = [r for r in rows if r.get("kind") == "use" and counts[r["event_id"]] == 1]
    return dict(scope="current session, project collector and milestones", direct=direct, managed=managed,
                collector=collector, capture_diagnostics=len(diagnostics), gaps=gaps,
                read_timing=workflow_usage._use_timing(calls),
                later_references=workflow_usage._uses(calls, [r for r in rows if counts[r["event_id"]] == 1]))
