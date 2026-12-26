"""Read-only aggregate workflow evidence from the incident log and journal."""

from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
import math
import runpy

from . import dispatch, incidents, reported_work


def _time(value):
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return result if result.tzinfo is not None else None
    except (AttributeError, TypeError, ValueError):
        return None


def report(store, state, *, request_id=None, goal_id=None):
    rows, diagnostics = incidents.events(store)
    # events() already collapses exact duplicates within a project and session.
    counts = Counter(row["event_id"] for row in rows
                     if row.get("project") == store.key and row.get("session") == store.session)
    conflicted_ids = {ident for ident, count in counts.items() if count > 1}
    goal_refs = {ref.get("request_id") for goal in state.get("decision_goals", {}).values()
                 if type(goal) is dict and goal.get("goal_id") == goal_id
                 and goal.get("session") == store.session
                 for ref in goal.get("request_refs", []) if type(ref) is dict}
    selected, used = [], []
    relevant_conflicts = set()
    for row in rows:
        if row.get("project") != store.key or row.get("session") != store.session:
            continue
        if request_id is not None and row.get("request_id") != request_id:
            continue
        if goal_id is not None:
            row_goal = row.get("goal_id")
            owners = row.get("goal_revisions", {})
            linked = (goal_id in owners if owners else
                      row_goal == goal_id or (row_goal is None and isinstance(row.get("request_id"), str)
                                              and row.get("request_id") in goal_refs))
            if not linked:
                continue
        if row.get("event_id") in conflicted_ids:
            relevant_conflicts.add(row["event_id"])
            continue
        (used if row.get("kind") == "use" else selected).append(row)

    operations = [row for row in selected if row.get("kind") == "operation"]
    operations_by_request = defaultdict(list)
    operations_by_goal = defaultdict(list)
    for row in operations:
        if isinstance(row.get("request_id"), str):
            operations_by_request[row["request_id"]].append(row)
        owners = row.get("goal_revisions", {})
        if not owners and isinstance(row.get("goal_id"), str) and row.get("goal_revision") is not None:
            owners = {row["goal_id"]: row["goal_revision"]}
        for owner, revision in owners.items():
            if goal_id is None or owner == goal_id:
                operations_by_goal[(owner, revision)].append(row)

    host = [row for row in selected if row.get("kind") in {"submission", "interaction.signal", "route"}]
    linked_requests = {row.get("request_id") for row in operations if isinstance(row.get("request_id"), str)}
    linked_goal_revs = set(operations_by_goal)
    unlinked_host = [row for row in host if row.get("request_id") not in linked_requests
                     and (row.get("goal_id"), row.get("goal_revision")) not in linked_goal_revs]
    times = [_time(row.get("captured_at")) for row in (*selected, *used)]
    times = [value for value in times if value is not None]
    statuses = Counter(row.get("status") for row in operations if isinstance(row.get("status"), str))
    interactions = [row for row in selected if row.get("kind") == "interaction.signal"]
    route_rows = [row for row in selected if row.get("kind") == "route"]
    event_links = [incidents.event_context(row, state, store) for row in selected
                   if row.get("kind") in {"operation", "goal", "question", "workflow.question"}]
    repeated_causes = _repeated_causes(operations, state, store)
    repeated_checks = _repeated_checks(operations, state, store)
    completion_findings = _completion_findings(selected)
    question_findings = _question_findings(selected)
    resource_reviews = _resource_reviews(selected, state, store)
    # Several transitions can describe the same timed attempt.
    intervals = {}
    disputed = set()
    for row in operations:
        attempt = tuple(row.get(k) for k in ("request_id", "operation", "stage_id", "goal_id",
                                              "goal_revision", "work_revision", "caller", "target")) + (
            tuple(sorted(row.get("goal_revisions", {}).items())), row.get("attempt_id") or row["event_id"])
        value = row.get("elapsed_s")
        if type(value) not in (int, float) or value < 0 or (type(value) is float and not math.isfinite(value)):
            intervals.setdefault(attempt, None)
        elif intervals.get(attempt) not in (None, value):
            disputed.add(attempt)
        else:
            intervals[attempt] = value
    elapsed_values = [value for key, value in intervals.items()
                      if key not in disputed and value is not None]
    route_ms = [row.get("duration_ms") for row in route_rows
                if type(row.get("duration_ms")) is int and row["duration_ms"] >= 0]
    response_bytes = [row.get("response_bytes") for row in route_rows
                      if type(row.get("response_bytes")) is int and row["response_bytes"] >= 0]
    failures = {}
    retries, recoveries, invalid_links = [], [], []
    for row in operations:
        link = row.get("retry_of")
        if link is not None:
            failed = failures.get(link)
            if (not failed or not row.get("request_id") or
                    any(row.get(field) != failed.get(field) for field in
                        ("request_id", "operation", "goal_id", "goal_revision", "stage_id", "work_revision",
                         "target", "caller", "goal_revisions"))):
                invalid_links.append(row["event_id"])
            else:
                retries.append(row)
                if row.get("status") == "VERIFIED":
                    recoveries.append(row)
                    del failures[link]
        if row.get("status") in incidents.FAILURES:
            failures[row["event_id"]] = row
    host_requests = {item.get("request_id") for item in host if item.get("request_id")}
    unmatched = [row["event_id"] for row in operations
                 if row.get("request_id") not in host_requests]
    submissions = [row for row in selected if row.get("kind") == "submission"]
    allowed_requests = {request_id} if request_id is not None else set()
    if goal_id is not None:
        allowed_requests.update(goal_refs)
    if request_id is None and goal_id is None:
        allowed_requests = None
    attempt_rows = {key: value for key, value in state.get("attempts", {}).items()
                    if type(value) is dict and value.get("session") == store.session
                    and (allowed_requests is None or value.get("request_id") in allowed_requests)}
    usage = dispatch.usage(dict(state, attempts=attempt_rows))
    cohorts = []
    for cohort in usage.get("cohorts", []):
        cohorts.append({key: cohort.get(key) for key in (
            "task", "billing", "rate_version", "attempts", "verified", "charge", "reserved",
            "unknown", "pending", "elapsed_s", "send_handoffs", "confirmed_calls", "uncertain_sends",
            "incomplete_answers")})
    if diagnostics and diagnostics[0] == "incident capture is disabled":
        capture_active, capture_state = False, "disabled"
    elif any(item.startswith("incident log unavailable:") for item in diagnostics):
        capture_active, capture_state = False, "unavailable"
    else:
        capture_active, capture_state = True, "active"
    missing = []
    if not any(row.get("kind") == "operation" for row in selected):
        missing.append("operation incidents")
    if invalid_links:
        missing.append("retry origin")
    if len(elapsed_values) != len(intervals):
        missing.append("operation timing")
    if not submissions:
        missing.append("submission events")
    if not route_rows:
        missing.append("route events")
    if len(route_ms) != len(route_rows):
        missing.append("route timing")
    if len(response_bytes) != len(route_rows):
        missing.append("route response size")
    if not usage.get("attempts"):
        missing.append("dispatch attempts")
    if diagnostics:
        missing.append("incident log diagnostics")
    route_outcomes = Counter(row.get("outcome") if isinstance(row.get("outcome"), str) else "UNKNOWN"
                             for row in route_rows)
    categories = Counter(row.get("signal") if isinstance(row.get("signal"), str) else "UNKNOWN"
                         for row in interactions)
    return {
        "scope": {"project": store.key, "session": store.session,
                  "request_id": request_id, "goal_id": goal_id},
        "observed_window": ({"start": min(times).isoformat(), "end": max(times).isoformat(),
                             "meaning": "incident capture interval; not delivery time"} if times else "UNKNOWN"),
        "operations": {"attempts": len(intervals), "transitions": len(operations), "statuses": dict(statuses),
                       "retries": len(retries), "recoveries": len(recoveries),
                       "elapsed_s": sum(elapsed_values) if intervals and len(elapsed_values) == len(intervals) else "UNKNOWN",
                       "observed_s": sum(elapsed_values) if elapsed_values else "UNKNOWN",
                       "time_basis": "sum of attempt durations, including any overlap",
                       "shared_transitions": sum(bool(row.get("goal_revisions")) for row in operations),
                       "invalid_retry_events": invalid_links,
                       "without_host_request": unmatched,
                       "failures_without_direct_recovery": list(failures),
                       "by_caller": dict(Counter(row.get("caller", "UNKNOWN") for row in operations
                                                 if isinstance(row.get("caller", "UNKNOWN"), str))),
                       "by_request": {key: len(value) for key, value in operations_by_request.items()},
                       "by_goal_revision": {f"{key[0]}@{key[1]}": len(value)
                                            for key, value in operations_by_goal.items()}},
        "interactions": {"count": len(interactions),
                         "categories": dict(categories),
                         "peak_severity": max((row["severity"] for row in interactions
                                                if type(row.get("severity")) is int), default="UNKNOWN"),
                         "signal_languages": list(incidents.SIGNAL_LANGUAGES)},
        "submissions": len(submissions),
        "routes": {"count": len(route_rows), "outcomes": dict(route_outcomes),
                   "response_bytes": _total(response_bytes, route_rows), "observed_bytes": _known(response_bytes),
                   "sized": len(response_bytes),
                   "duration_ms": _total(route_ms, route_rows), "observed_ms": _known(route_ms),
                   "timed": len(route_ms)},
        "unlinked_host_events": len(unlinked_host),
        "dispatch_usage": {"cohorts": cohorts, "actual_tokens": _actual_tokens(attempt_rows.values()),
                           "token_coverage": _token_coverage(attempt_rows.values())},
        "capture": {"active": capture_active, "status": capture_state},
        "goal_outcomes": [{"goal_id": row.get("goal_id"), "revision": row.get("goal_revision"),
                           "status": row.get("status", "UNKNOWN"),
                           "remaining_count": row.get("remaining_count", "UNKNOWN")}
                          for row in selected if row.get("kind") == "goal"],
        "event_links": event_links,
        "repeated_causes": repeated_causes,
        "repeated_checks": repeated_checks,
        **proposals(store, state, allowed_requests),
        "completion_findings": completion_findings,
        "question_findings": question_findings,
        "resource_reviews": resource_reviews,
        "diagnostic_coverage": {
            "interventions": "observed" if submissions else "UNKNOWN",
            "completion": "observed" if any(
                row.get("kind") == "goal" or (row.get("kind") == "operation" and row.get("status") == "VERIFIED"
                and row.get("expected") is not None and row.get("actual") is not None) for row in selected
            ) else "UNKNOWN",
            "questions": "observed" if any(row.get("kind") in {"question", "workflow.question"} for row in selected) else "UNKNOWN",
            "resource_conditions": "observed" if resource_reviews else "UNKNOWN",
            "duplicate_checks": "observed" if repeated_checks else "UNKNOWN",
        },
        "read_timing": _use_timing(used),
        "uses": _uses(used, [row for row in rows if row.get("project") == store.key and row.get("session") == store.session]),
        "missing_coverage": missing,
        "conflicts": sorted(relevant_conflicts),
    }


ANSWER = "proposal-"     # The ID of the record that answers a proposal: this text and the ID of the proposal.


def proposals(store, state, requests=None):
    """Return one proposal for each repeated cause and each repeated list of steps in the records and tasks of the caller.

    A cause of two or more runs gives a `rule`. Equal steps in equal order of two or more records give a `script` when each
    step is a command, and a `procedure` in the other case. `requests` keeps the proposals that name one of these tasks.
    The function writes nothing and activates nothing. `proposals_withheld` counts the tasks with a text that no reply shows.
    """
    from . import operations

    state = operations.readable_journal(store, {"jobs": {}, "active": {}, **state})
    jobs = {ident: job for ident, job in state["jobs"].items() if isinstance(job, dict) and operations.own_job(store, job)}
    replaced, found, withheld = reported_work.replacements(store, state)[0], [], set()

    def add(kind, key, tasks, count, text, against=()):
        ident = operations.digest([kind, key])[:16]
        later = [f"{name} is replaced by {', '.join(row['task'] for row in replaced[name])}" for name in tasks if name in replaced]
        found.append(dict(id=ident, kind=kind, tasks=tasks, count=count, text=text, against=[*against, *later],
                          decided=_decided(jobs.get(reported_work.PREFIX + ANSWER + ident), operations), authority="NONE"))

    attempts = {}
    for ident, job in jobs.items():
        try:
            attempts[ident] = operations.attempt_causes(ident, job)
        except operations.RECORD_ERRORS:
            continue    # The recall names each defective record.
        if any(isinstance(value := row.get("gap"), str) and operations.withheld_text(job, value)
               for row in (job, *operations.failed_attempts(job)[0])):
            withheld.add(ident)
    for group in operations.failure_groups(store, jobs, attempts):
        if group["cause"] is None or group["runs"] < 2:
            continue
        corrections = group.get("corrections", [])
        add("rule", operations.cause_form(group["cause"]), group["tasks"], group["runs"],
            f"Before the work, check this cause: {'; '.join(group.get('causes', [group['cause']]))}. "
            + (f"Recorded correction: {' | '.join(corrections)}." if corrections else "No record gives a correction."),
            ["the records give different corrections: " + " | ".join(corrections)] if len(corrections) > 1 else ())

    groups = defaultdict(list)
    for ident, job in jobs.items():
        if not reported_work.is_view(job):
            continue
        hidden = reported_work.readable_parts(job["reported"], operations.PRIVATE_TEXT)[1]
        if any(name.startswith(("failures", "steps")) for name in hidden):
            withheld.add(ident)
        if (steps := reported_work.work_steps(job["reported"])) and not any(name.startswith("steps") for name in hidden):
            # Two commands that differ in a letter are two commands.
            groups[tuple((name, value if name == "run" else operations.cause_form(value)) for name, value in steps)].append(ident)
    for key, tasks in groups.items():
        if len(tasks) < 2:
            continue
        tasks.sort(key=lambda ident: (operations.first_clock(jobs[ident]), ident))
        steps = reported_work.work_steps(jobs[tasks[0]]["reported"])
        script = all(name == "run" for name, _ in steps)
        listed = "; ".join(f"{place}. {value.removesuffix('.')}" for place, (_, value) in enumerate(steps, 1))
        add("script" if script else "procedure", key, tasks, len(tasks),
            f"{len(tasks)} records hold these {'commands' if script else 'steps'} in this order: {listed}")
    if requests is not None:
        found = [row for row in found if requests & set(row["tasks"])]
        withheld &= requests
    found.sort(key=lambda row: (row["decided"] is not None, -row["count"], row["kind"], row["id"]))
    return dict(proposals=found, **({"proposals_withheld": len(withheld)} if withheld else {}))


def _decided(answer, operations):
    """Return the last decision of the record that answers a proposal, or None."""
    if answer is None or not reported_work.is_view(answer):
        return None
    shown = reported_work.readable_parts(answer["reported"], operations.PRIVATE_TEXT)[0]
    rows = [item for _, item in reported_work.parts(shown, "decisions") if reported_work.readable(item.get("decision"))]
    return dict(rows[-1], task=answer["request_id"], revision=answer["revision"]) if rows else None


def _use_timing(calls):
    """Sum observed call durations. Concurrent reads can overlap."""
    groups = defaultdict(list)
    for row in calls:
        groups[str(row.get("family"))].append(row)

    def totals(rows):
        values = [value for row in rows if type(value := row.get("elapsed_s")) in (int, float)
                  and value >= 0 and (type(value) is int or math.isfinite(value))]
        return dict(calls=len(rows), timed=len(values), observed_s=_known(values), elapsed_s=_total(values, rows))

    return dict(**totals(calls), by_family={key: totals(rows) for key, rows in groups.items()})


def _uses(calls, rows):
    """Count the calls of each family. `used_later` needs a later event that names an ID of the reply."""
    later, named = {}, set()
    for row in reversed(rows):
        if row.get("kind") == "use":
            later[row["event_id"]] = any(ref in named for ref in row.get("refs") or ())
        named.update(row.get("input_refs") or ())
        named.update(row[key] for key in ("request_id", "reused_from") if isinstance(row.get(key), str))
    result = {}
    for row in calls:
        family = result.setdefault(str(row.get("family")), dict(calls=0, outcomes={}, used_later=0, not_observed=0))
        family["calls"] += 1
        outcome = str(row.get("outcome"))
        family["outcomes"][outcome] = family["outcomes"].get(outcome, 0) + 1
        family["used_later" if later.get(row["event_id"]) else "not_observed"] += 1
    return result


def _known(values):
    return sum(values) if values else "UNKNOWN"


def _total(values, rows):
    """The sum when each row has a value. A partial sum is no total."""
    return _known(values) if len(values) == len(rows) else "UNKNOWN"


def _repeated_causes(operations, state, store):
    groups = defaultdict(list)
    jobs = state.get("jobs", {})
    for row in operations:
        cause = row.get("failure_code")
        candidate = jobs.get(row.get("request_id")) if type(jobs) is dict else None
        job = candidate if (type(candidate) is dict and candidate.get("project") == store.key
                            and candidate.get("actor") == getattr(store, "actor", None)
                            and candidate.get("session") == store.session) else {}
        procedure = job.get("revision")
        if not isinstance(cause, str) or not cause:
            continue
        key = (row.get("operation"), row.get("stage_id"), procedure,
               row.get("input_digest"), cause, row.get("status"))
        groups[key].append(row)
    result = []
    for key, rows in groups.items():
        if len(rows) < 2:
            continue
        result.append({"operation": key[0], "stage_id": key[1], "procedure_revision": key[2],
                       "input_digest": key[3], "cause": key[4], "outcome": key[5],
                       "event_ids": [row.get("event_id") for row in rows],
                       "retry_links": [{"event_id": row.get("event_id"), "retry_of": row.get("retry_of")}
                                       for row in rows],
                       "classification": "repeated cause; distinct event IDs retained"})
    return result


def _repeated_checks(operations, state, store):
    groups = defaultdict(list)
    jobs = state.get("jobs", {})
    for row in operations:
        if (row.get("status") != "VERIFIED" or row.get("retry_of") is not None
                or row.get("reused_from") is not None):
            continue
        candidate = jobs.get(row.get("request_id")) if type(jobs) is dict else None
        job = candidate if (type(candidate) is dict and candidate.get("project") == store.key
                            and candidate.get("actor") == getattr(store, "actor", None)
                            and candidate.get("session") == store.session) else {}
        procedure = job.get("revision")
        output = row.get("output_digest")
        if not isinstance(procedure, str) or not isinstance(row.get("input_digest"), str) or not isinstance(output, str):
            continue
        key = (row.get("operation"), row.get("stage_id"), procedure, row["input_digest"], output)
        groups[key].append(row)
    return [{"operation": key[0], "stage_id": key[1], "procedure_revision": key[2],
             "input_digest": key[3], "output_digest": key[4],
             "event_ids": [row.get("event_id") for row in rows],
             "classification": "suspected redundant check; identical verified inputs and output, no retry link or reason recorded"}
            for key, rows in groups.items() if len(rows) > 1]


def _completion_findings(rows):
    findings = []
    for row in rows:
        if row.get("kind") == "operation" and row.get("status") == "VERIFIED":
            expected, actual = row.get("expected"), row.get("actual")
            if expected is None or actual is None:
                findings.append({"event_id": row.get("event_id"), "finding": "completion support unknown",
                                 "basis": "no check observed this completion"})
            elif expected != actual:
                findings.append({"event_id": row.get("event_id"), "finding": "unsupported completion",
                                 "basis": "recorded expected and actual values differ"})
        if row.get("kind") == "goal" and str(row.get("status", "")).upper() in {"COMPLETE", "COMPLETED", "DONE"}:
            remaining = row.get("remaining_count")
            if type(remaining) is int and remaining > 0:
                findings.append({"event_id": row.get("event_id"), "finding": "premature completion",
                                 "basis": "recorded remaining_count is positive"})
            elif remaining == "UNKNOWN" or remaining is None:
                findings.append({"event_id": row.get("event_id"), "finding": "completion support unknown",
                                 "basis": "remaining_count unavailable"})
    return findings


def _question_findings(rows):
    findings = []
    for row in rows:
        if row.get("kind") not in {"question", "workflow.question"}:
            continue
        if row.get("explicit_answer_available") is True or row.get("answer_available") is True:
            findings.append({"event_id": row.get("event_id"), "finding": "unnecessary question",
                             "basis": "event records an explicit available answer"})
    return findings


def _resource_reviews(rows, state, store):
    records = []
    jobs = state.get("jobs", {})
    seen_requests = set()
    review_case = None
    for row in rows:
        request_id = row.get("request_id")
        if not isinstance(request_id, str) or request_id in seen_requests:
            continue
        seen_requests.add(request_id)
        candidate = jobs.get(request_id) if isinstance(request_id, str) and type(jobs) is dict else None
        job = candidate if (type(candidate) is dict and candidate.get("project") == store.key
                            and candidate.get("actor") == getattr(store, "actor", None)
                            and candidate.get("session") == store.session) else None
        if type(job) is not dict:
            continue
        request = job.get("request") if type(job.get("request")) is dict else {}
        supplied = request.get("input") if type(request.get("input")) is dict else {}
        record = supplied.get("review_case") if type(supplied.get("review_case")) is dict else None
        if record is None and supplied.keys() >= {"case", "stage", "owner", "decision", "inputs", "resources", "prior_decisions"}:
            record = supplied
        if type(record) is not dict:
            continue
        try:
            if review_case is None:
                review_case = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/package.py"))["review_case"]
            reviewed = review_case(record)
        except (KeyError, TypeError, ValueError, OSError):
            records.append({"event_id": row.get("event_id"), "request_id": request_id,
                            "status": "UNKNOWN", "reason": "supplied resource conditions unavailable or invalid"})
            continue
        records.append({"event_id": row.get("event_id"), "request_id": request_id,
                        "status": "reviewed", "resources": reviewed["resources"]})
    return records


def _actual_tokens(attempts):
    attempts = list(attempts)
    totals = Counter()
    total_values = []
    for attempt in attempts:
        usage = attempt.get("usage")
        usage = usage if type(usage) is dict else {}
        for key, aliases in (("input_tokens", ("input_tokens", "prompt_tokens")),
                             ("output_tokens", ("output_tokens", "completion_tokens"))):
            value = next((usage[name] for name in aliases
                          if type(usage.get(name)) is int and usage[name] >= 0), None)
            if value is not None:
                totals[key] += value
        total = usage.get("total_tokens")
        total_values.append(total if type(total) is int and total >= 0 else None)
    if _token_coverage(attempts) != "complete":
        return "UNKNOWN"
    if total_values and all(value is not None for value in total_values):
        totals["total_tokens"] = sum(total_values)
    return dict(totals) if totals else "UNKNOWN"


def _token_coverage(attempts):
    attempts = list(attempts)
    if not attempts:
        return "UNKNOWN"
    return "complete" if all(type(item.get("usage")) is dict and
                             any(type(item["usage"].get(key)) is int and item["usage"][key] >= 0
                                 for key in ("input_tokens", "prompt_tokens")) and
                             any(type(item["usage"].get(key)) is int and item["usage"][key] >= 0
                                 for key in ("output_tokens", "completion_tokens")) for item in attempts) else "incomplete"
