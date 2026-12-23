"""Read-only aggregate workflow evidence from the incident log and journal."""

from collections import Counter, defaultdict
from datetime import datetime
import re

from . import dispatch, incidents


def _time(value):
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return result if result.tzinfo is not None else None
    except (AttributeError, TypeError, ValueError):
        return None


def report(store, state, *, request_id=None, goal_id=None):
    rows, diagnostics = incidents.events(store)
    conflicted_ids = {match.group(1) for item in diagnostics
                      if (match := re.search(r"event ID ([A-Za-z0-9_-]+) has conflicting entries", item))}
    goal_refs = {ref.get("request_id") for goal in state.get("decision_goals", {}).values()
                 if type(goal) is dict and goal.get("goal_id") == goal_id
                 and goal.get("session") == store.session
                 for ref in goal.get("request_refs", []) if type(ref) is dict}
    selected = []
    relevant_conflicts = set()
    for row in rows:
        if row.get("project") != store.key or row.get("session") != store.session:
            continue
        if request_id is not None and row.get("request_id") != request_id:
            continue
        if goal_id is not None:
            row_goal = row.get("goal_id")
            linked = (row_goal == goal_id or
                      (row_goal is None and isinstance(row.get("request_id"), str)
                       and row.get("request_id") in goal_refs))
            if not linked:
                continue
        if row.get("event_id") in conflicted_ids:
            relevant_conflicts.add(row["event_id"])
            continue
        selected.append(row)

    operations = [row for row in selected if row.get("kind") == "operation"]
    operations_by_request = defaultdict(list)
    operations_by_goal = defaultdict(list)
    for row in operations:
        if isinstance(row.get("request_id"), str):
            operations_by_request[row["request_id"]].append(row)
        if isinstance(row.get("goal_id"), str) and row.get("goal_revision") is not None:
            operations_by_goal[(row["goal_id"], row["goal_revision"])].append(row)

    host = [row for row in selected if row.get("kind") in {"submission", "interaction.signal", "route"}]
    linked_requests = {row.get("request_id") for row in operations if isinstance(row.get("request_id"), str)}
    linked_goal_revs = {(row.get("goal_id"), row.get("goal_revision")) for row in operations
                        if isinstance(row.get("goal_id"), str) and row.get("goal_revision") is not None}
    unlinked_host = [row for row in host if row.get("request_id") not in linked_requests
                     and (row.get("goal_id"), row.get("goal_revision")) not in linked_goal_revs]
    times = [_time(row.get("captured_at")) for row in selected]
    times = [value for value in times if value is not None]
    statuses = Counter(row.get("status") for row in operations if isinstance(row.get("status"), str))
    interactions = [row for row in selected if row.get("kind") == "interaction.signal"]
    route_rows = [row for row in selected if row.get("kind") == "route"]
    elapsed_values = [row.get("elapsed_s") for row in operations
                      if type(row.get("elapsed_s")) in (int, float) and row["elapsed_s"] >= 0]
    route_ms = [row.get("duration_ms") for row in route_rows
                if type(row.get("duration_ms")) is int and row["duration_ms"] >= 0]
    response_bytes = [row.get("response_bytes") for row in route_rows
                      if type(row.get("response_bytes")) is int and row["response_bytes"] >= 0]
    retries = [row for row in operations if isinstance(row.get("retry_of"), str)]
    recoveries = [row for row in operations if row.get("status") == "VERIFIED"
                  and isinstance(row.get("retry_of"), str)]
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
            "unknown", "pending", "elapsed_s", "send_handoffs", "confirmed_calls", "uncertain_sends")})
    if diagnostics and diagnostics[0] == "incident capture is disabled":
        capture_active, capture_state = False, "disabled"
    elif any(item.startswith("incident log unavailable:") for item in diagnostics):
        capture_active, capture_state = False, "unavailable"
    else:
        capture_active, capture_state = True, "active"
    missing = []
    if not any(row.get("kind") == "operation" for row in selected):
        missing.append("operation incidents")
    if not submissions:
        missing.append("submission events")
    if not route_rows:
        missing.append("route events")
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
        "operations": {"attempts": len(operations), "statuses": dict(statuses),
                       "retries": len(retries), "recoveries": len(recoveries),
                       "elapsed_s": sum(elapsed_values) if elapsed_values else "UNKNOWN",
                       "by_request": {key: len(value) for key, value in operations_by_request.items()},
                       "by_goal_revision": {f"{key[0]}@{key[1]}": len(value)
                                            for key, value in operations_by_goal.items()}},
        "interactions": {"count": len(interactions),
                         "categories": dict(categories),
                         "peak_severity": max((row["severity"] for row in interactions
                                                if type(row.get("severity")) is int), default="UNKNOWN")},
        "submissions": len(submissions),
        "routes": {"count": len(route_rows), "outcomes": dict(route_outcomes),
                   "response_bytes": sum(response_bytes) if response_bytes else "UNKNOWN",
                   "duration_ms": sum(route_ms) if route_ms else "UNKNOWN"},
        "unlinked_host_events": len(unlinked_host),
        "dispatch_usage": {"cohorts": cohorts, "actual_tokens": _actual_tokens(attempt_rows.values()),
                           "token_coverage": _token_coverage(attempt_rows.values())},
        "capture": {"active": capture_active, "status": capture_state},
        "goal_outcomes": [{"goal_id": row.get("goal_id"), "revision": row.get("goal_revision"),
                           "status": row.get("status", "UNKNOWN"),
                           "remaining_count": row.get("remaining_count", "UNKNOWN")}
                          for row in selected if row.get("kind") == "goal"],
        "missing_coverage": missing,
        "conflicts": sorted(relevant_conflicts),
    }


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
