"""Read-only aggregate workflow evidence from the incident log and journal."""

from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
import math
import runpy

from . import dispatch, incidents, reported_work
from .checks import check_warning


def _time(value):
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return result if result.tzinfo is not None else None
    except (AttributeError, TypeError, ValueError):
        return None


def _revision_keys(store, state, request_id):
    """Resolve only a requested journal record owned by this caller."""
    if not request_id or not request_id.startswith(reported_work.PREFIX):
        return {}
    try:
        entry = reported_work.check_entry(reported_work.entries(state).get(request_id))
        if reported_work.owned(store, entry):
            return {reported_work.event_key(store, request_id, n): n for n in range(1, len(entry["revisions"]) + 1)}
    except (ValueError, KeyError, TypeError, AttributeError):
        pass
    return {}


def report(store, state, *, request_id=None, goal_id=None, cohort=None, cohort_digest=None):
    """Report the ordinary usage window and optionally the independent declared comparison."""
    from .state import require

    require((cohort is None) == (cohort_digest is None), "comparison requires cohort ID and SHA-256")
    # TODO: the code after this check must handle the missing value
    check_warning(cohort is None or request_id is None and goal_id is None, "a declared comparison has its own population")
    result = _report(store, state, request_id=request_id, goal_id=goal_id)
    if cohort is not None:
        from . import wave_measurements

        result["declared_comparison"] = wave_measurements.report(store, cohort, cohort_digest)
    return result


def _report(store, state, *, request_id=None, goal_id=None):
    rows, diagnostics = incidents.events(store)
    revisions = _revision_keys(store, state, request_id)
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
        if request_id is not None and row.get("kind") == "work.reported":
            number = row.get("revision")
            if type(number) is not int or revisions.get(row["event_id"]) != number:
                continue
        elif request_id is not None and row.get("request_id") != request_id:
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
    from . import dreamon_usage
    intervals = list(dreamon_usage._timing(operations))
    elapsed_values = [row["seconds"] for row in intervals if row["seconds"] is not None]
    route_ms = [row.get("duration_ms") for row in route_rows
                if type(row.get("duration_ms")) is int and row["duration_ms"] >= 0]
    response_bytes = [row.get("response_bytes") for row in route_rows
                      if type(row.get("response_bytes")) is int and row["response_bytes"] >= 0]
    retries, recoveries, invalid_links, failures = _retry_links(operations)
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
    dispatch_usage = _dispatch_usage(attempt_rows)
    goal_accounting = dreamon_usage.accounting(
        store, state, selected, attempt_rows, [*diagnostics, *relevant_conflicts, *invalid_links],
        request_id, goal_id, intervals)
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
    if not attempt_rows:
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
                       "by_operation": _operation_summary(operations, intervals),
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
        "dispatch_usage": dispatch_usage,
        "goal_accounting": goal_accounting,
        "capture": {"active": capture_active, "status": capture_state},
        "decision_coverage": decision_coverage(store, state, {request_id} if request_id else None, goal_id),
        "reported_revisions": sum(row.get("kind") == "work.reported" for row in selected),
        "reported_links": [dict(event_id=row["event_id"], revision=row["revision"]) for row in selected
                           if revisions and row.get("kind") == "work.reported"],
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


def decision_coverage(store, state, requests=None, goal_id=None):
    """Reconcile the journal even when no event reached capture. Never turn evidence presence into approval."""
    from . import operations

    gaps, counts, reported = [], Counter(), []

    def records(name):
        values = state.get(name, {})
        if type(values) is not dict:
            counts["unreadable"] += 1
            return {}
        return values

    def locator(value):
        return value if incidents._identifier(value) and not operations.private_report(value) else "withheld"

    jobs = records("jobs")
    for goal in records("decision_goals").values():
        if (type(goal) is not dict or not hasattr(store, "actor") or not reported_work.owned(store, goal)
                or goal_id is not None and goal.get("goal_id") != goal_id
                or goal.get("status") not in ("ACTIVE", "COMPLETED")):
            continue
        refs = defaultdict(list)
        def items(name):
            entries = goal.get(name, [])
            if not isinstance(entries, list):
                counts["unreadable"] += 1
                return ()
            return entries

        for ref in items("request_refs"):
            if type(ref) is dict and isinstance(ref.get("request_id"), str):
                refs[ref["request_id"]].append(ref)
        for field in ("completion_checks", "targets"):
            for index, duty in enumerate(items(field)):
                if type(duty) is not dict or not reported_work.readable(duty.get("id")):
                    counts["unreadable"] += 1
                    continue
                ident = duty.get("request_id", duty.get("id"))
                if not reported_work.readable(ident):
                    counts["unreadable"] += 1
                    continue
                if requests is not None and ident not in requests:
                    continue
                job = jobs.get(ident)
                counts["declared"] += 1
                reason = "no task evidence"
                if type(job) is dict and reported_work.owned(store, job):
                    ref = refs[ident][0] if len(refs[ident]) == 1 else {}
                    stage = job.get("stage_ref") or {}
                    if (not ref or type(stage) is not dict or type(job.get("request")) is not dict
                            or ref.get("operation") != job.get("operation")
                            or not ref.get("input_digest") or ref["input_digest"] != job.get("input_digest")
                            or ref.get("request_digest") != operations.digest(job["request"])
                            or ref.get("stage_id") is not None and ref["stage_id"] != stage.get("stage_id")):
                        reason = "missing or different request reference"
                    elif job.get("status") != "VERIFIED":
                        reason = "no verified job"
                    elif field == "completion_checks" and (type(job.get("checks")) is not list
                            or not reported_work.readable(duty.get("check_id", duty["id"]))
                            or not operations.evaluate_goal_condition(duty, job)[0]):
                        reason = "stored check does not establish the required result"
                    elif field == "targets" and not operations._goal_target(store, duty, job, job)["status"] == "PASS":
                        reason = "stored target differs"
                    else:
                        counts["matching_job"] += 1
                        continue
                gaps.append(dict(goal=locator(goal.get("goal_id")), revision=goal.get("revision"), field=field,
                                 index=index, request_id=locator(ident), status=reason, completed=goal["status"] == "COMPLETED"))
    if hasattr(store, "actor") and goal_id is None:
        for ident, entry in records("reported_work").items():
            if requests is not None and ident not in requests:
                continue
            if not isinstance(entry, dict) or not reported_work.owned(store, entry) or operations.private_report(ident):
                continue
            try:
                given = reported_work.present(reported_work.check_entry(entry))
            except operations.RECORD_ERRORS:
                counts["unreadable"] += 1
                continue
            if "duties" not in given and "observations" not in given:
                counts["without_duties"] += 1
                continue
            # Keep raw observations, quantities and cause text in the private record.
            checks = list(reported_work.duty_checks(given))
            for index, row in enumerate(checks):
                # The field name itself might contain a private path or a user value.
                row["field"] = f"duty {index + 1}"
            reported.append(dict(task=locator(ident), revision=len(entry["revisions"]), status=reported_work.STATUS,
                                 checks=checks, coverage="declared" if checks else "no usable duties"))
    return dict(authority="NONE", declared=counts["declared"], matching_job=counts["matching_job"],
                gaps=gaps, reported=reported, without_duties=counts["without_duties"], unreadable=counts["unreadable"])


ANSWER = "proposal-"     # The ID of the record that answers a proposal: this text and the ID of the proposal.


LEARNING_PINS = ("discipline", "protocol", "protocol_revision")


def _learning_scope(job, event=None):
    """Read exact scope pins without inferring a discipline or a protocol from work text."""
    from . import operations

    fields = ("object", *LEARNING_PINS)
    if reported_work.is_view(job):
        record = job["reported"]
        sources = (record,)
        method_revision = None  # The revision of the record is not a procedure revision.
    else:
        request = job.get("request", {})
        if not isinstance(request, dict):
            return None
        sources = (job, request, request.get("input"), request.get("conditions"))
        method_revision = job.get("revision")
    if event is not None:
        event_revision = event.get("procedure_revision")
        if ((event_revision is not None and event_revision != method_revision) or
                (job.get("input_digest") is not None and job["input_digest"] != event.get("input_digest"))):
            sources = ()
            method_revision = event_revision
        sources = (*sources, event)
    scope = {}
    for field in fields:
        values = [source[field] for source in sources
                  if isinstance(source, dict) and source.get(field) is not None]
        if not values:
            scope[field] = None
            continue
        if any(not isinstance(value, str) or not value.strip() or operations.private_report(value)
               for value in values) or len(set(values)) != 1:
            return None
        scope[field] = values[0]
    if method_revision is not None and (not isinstance(method_revision, str)
                                        or not method_revision.strip()
                                        or operations.private_report(method_revision)):
        return None
    method_operation = (event or job).get("operation") if method_revision is not None else None
    if method_operation is not None and (not isinstance(method_operation, str)
                                         or operations.private_report(method_operation)):
        return None
    return dict(scope, method_revision=method_revision, method_operation=method_operation)


def _complete_learning_scope(scope):
    return (scope["object"] is not None and scope["discipline"] is not None
            and ((scope["protocol"] is not None and scope["protocol_revision"] is not None)
                 or (scope["protocol"] is None and scope["protocol_revision"] is None
                     and scope["method_revision"] is not None and scope["method_operation"] is not None)))


def proposals(store, state, requests=None):
    """Return one proposal for each repeated cause and each repeated list of steps in the records and tasks of the caller.

    A cause of two or more runs gives a `rule`. Equal steps in equal order of two or more records give a `script` when each
    step is a command, and a `procedure` in the other case. Complete scope binds the proposal to its recorded object,
    discipline and protocol revision. Incomplete scope gives a review-only text match.
    `requests` keeps the proposals that name one of these tasks.
    The function writes nothing and activates nothing. `proposals_withheld` counts the tasks with a text that no reply shows.
    """
    from . import operations

    state = operations.readable_journal(store, {"jobs": {}, "active": {}, **state})
    jobs = {ident: job for ident, job in state["jobs"].items() if isinstance(job, dict) and operations.own_job(store, job)}
    replaced, found, withheld = reported_work.replacements(store, state)[0], [], set()

    def add(kind, key, cohort, tasks, count, text, against=()):
        ident = operations.digest([kind, key, cohort])[:16]
        scope = dict(scopes[tasks[0]], object=cohort[1])
        review_only = not _complete_learning_scope(scope)
        objects = list(dict.fromkeys(scopes[task]["object"] for task in tasks))
        if review_only:
            text = "Review only. The records do not establish an applicable object, discipline and protocol revision. " + text
        later = [f"{name} is replaced by {', '.join(row['task'] for row in replaced[name])}" for name in tasks if name in replaced]
        found.append(dict(id=ident, kind=kind, tasks=tasks, count=count, text=text, against=[*against, *later],
                          scope=dict(scope, observed_objects=objects), review_only=review_only,
                          decided=_decided(jobs.get(reported_work.PREFIX + ANSWER + ident), operations), authority="NONE"))

    scopes, cohorts, steps_by_cohort = {}, defaultdict(dict), defaultdict(list)
    for ident, job in jobs.items():
        try:
            attempts = operations.attempt_causes(ident, job)
        except operations.RECORD_ERRORS:
            continue    # The recall names each defective record.
        if any(isinstance(value := row.get("gap"), str) and operations.withheld_text(job, value)
               for row in (job, *operations.failed_attempts(job)[0])):
            withheld.add(ident)
        scope = _learning_scope(job)
        if scope is None:
            withheld.add(ident)
            continue
        scopes[ident] = scope
        pins = tuple(scope[field] for field in (*LEARNING_PINS, "method_revision", "method_operation"))
        cohort = (pins, scope["object"] if _complete_learning_scope(scope) else None)
        if cohort[1] is None:
            # A text match under incomplete scope cannot resolve different cause wording.
            attempts = [{key: value for key, value in row.items() if key != reported_work.SAME_CAUSE}
                        for row in attempts]
        cohorts[cohort][ident] = attempts
        if not reported_work.is_view(job):
            continue
        hidden = reported_work.readable_parts(job["reported"], operations.PRIVATE_TEXT)[1]
        if any(name.startswith(("failures", "steps")) for name in hidden):
            withheld.add(ident)
        if (steps := reported_work.work_steps(job["reported"])) and not any(name.startswith("steps") for name in hidden):
            # Two commands that differ in a letter are two commands.
            key = tuple((name, value if name == "run" else operations.cause_form(value)) for name, value in steps)
            steps_by_cohort[cohort, key].append(ident)
    for cohort, attempts in cohorts.items():
        scoped_jobs = {ident: jobs[ident] for ident in attempts}
        for group in operations.failure_groups(store, scoped_jobs, attempts):
            if group["cause"] is None or group["runs"] < 2:
                continue
            corrections = group.get("corrections", [])
            add("rule", operations.cause_form(group["cause"]), cohort, group["tasks"], group["runs"],
                f"The records give this cause: {'; '.join(group.get('causes', [group['cause']]))}. "
                + (f"Recorded correction: {' | '.join(corrections)}." if corrections else "No record gives a correction."),
                ["the records give different corrections: " + " | ".join(corrections)] if len(corrections) > 1 else ())
    for (cohort, key), tasks in steps_by_cohort.items():
        if len(tasks) < 2:
            continue
        tasks.sort(key=lambda ident: (operations.first_clock(jobs[ident]), ident))
        steps = reported_work.work_steps(jobs[tasks[0]]["reported"])
        script = all(name == "run" for name, _ in steps)
        listed = "; ".join(f"{place}. {value.removesuffix('.')}" for place, (_, value) in enumerate(steps, 1))
        add("script" if script else "procedure", key, cohort, tasks, len(tasks),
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


def _operation_summary(operations, intervals):
    """Use the same attempt population as timing. A returned result alone proves no effect."""
    from . import interface

    if not intervals:
        return {}
    try:
        catalogue = interface.known()
    except (OSError, ValueError, KeyError, TypeError):
        catalogue = {}
    purposes = {"report.current": "write the caller's report", "report.pipeline": "render the structured report"}
    events = {row["event_id"]: row for row in operations}
    groups = defaultdict(list)
    for interval in intervals:
        rows = [events[key] for key in interval["evidence"]]
        name = rows[0].get("operation")
        name = name if incidents._identifier(name) else "UNKNOWN"
        states = {row.get("status") for row in rows}
        final = states & {"VERIFIED", "FAILED", "CANCELLED", "NO_EFFECT", "QUARANTINED", "INTERRUPTED", "BLOCKED"}
        if final:
            outcome = next(iter(final)) if len(final) == 1 else "CONFLICT"
        elif "RETURNED" in states and "UNKNOWN" not in states:
            outcome = "RETURNED"
        elif states == {"STARTED"}:
            outcome = "UNCLOSED"
        else:
            outcome = "UNKNOWN"
        groups[name].append((outcome, interval["seconds"], len(rows)))
    result = {}
    for name, attempts in groups.items():
        durations = [duration for _, duration, _ in attempts if duration is not None]
        result[name] = dict(purpose=catalogue.get(name, {}).get("summary", purposes.get(name, "UNKNOWN")),
                            attempts=len(attempts), transitions=sum(count for _, _, count in attempts),
                            outcomes=dict(Counter(status for status, _, _ in attempts)),
                            timed=len(durations), observed_s=_known(durations), elapsed_s=_total(durations, attempts))
    return result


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
        if not isinstance(cause, str) or not cause:
            continue
        if (scope := _learning_scope(job, row)) is None:
            continue
        complete = (_complete_learning_scope(scope) and isinstance(row.get("input_digest"), str)
                    and bool(row["input_digest"]) and bool(row.get("operation")))
        request_id = row.get("request_id")
        if not complete and not request_id:
            continue
        key = (row.get("operation"), row.get("stage_id"), row.get("input_digest"), cause, row.get("status"),
               tuple(scope.items()), None if complete else request_id,
               row.get("work_revision"), row.get("target"), row.get("caller"))
        groups[key].append(row)
    result = []
    for key, rows in groups.items():
        if len(rows) < 2:
            continue
        operation, stage, given, cause, outcome, scope, request_id, revision, target, caller = key
        scope = dict(scope)
        result.append({"operation": operation, "stage_id": stage, "procedure_revision": scope["method_revision"],
                       "input_digest": given, "cause": cause, "outcome": outcome, "scope": scope,
                       "request_id": request_id, "work_revision": revision, "target": target, "caller": caller,
                       "review_only": request_id is not None,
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


_TOKEN_FIELDS = {"input_tokens": ("input_tokens", "prompt_tokens"),
                 "output_tokens": ("output_tokens", "completion_tokens"),
                 "total_tokens": ("total_tokens",)}


def _token_values(attempt, summary, fields=_TOKEN_FIELDS):
    usage = attempt.get("usage")
    values = {}
    for field, aliases in fields.items():
        row = summary.setdefault(field, dict(observed="UNKNOWN", measured=0, eligible=0,
                                             missing=0, invalid=0, conflicting=0))
        row["eligible"] += 1
        if usage is not None and type(usage) is not dict:
            row["invalid"] += 1
            continue
        supplied = [usage[key] for key in aliases if usage and key in usage and usage[key] is not None]
        if not supplied:
            row["missing"] += 1
            continue
        valid = [value for value in supplied if type(value) is int and value >= 0]
        if len(valid) != len(supplied):
            row["invalid"] += 1
        if not valid:
            continue
        if len(set(valid)) != 1:
            row["conflicting"] += 1
        # The canonical counter precedes provider aliases. Diagnostics can overlap coverage.
        values[field] = valid[0]
        row["observed"] = (row["observed"] if row["measured"] else 0) + valid[0]
        row["measured"] += 1
    return values


def _token_report(summary):
    complete = {key: row["observed"] for key, row in summary.items()
                if row["measured"] == row["eligible"]}
    covered = {"input_tokens", "output_tokens"} <= complete.keys()
    return dict(token_subtotals=summary, actual_tokens=complete if covered else "UNKNOWN",
                token_coverage="complete" if covered else "incomplete" if summary else "UNKNOWN")


def _token_summary(attempts):
    summary = {}
    for attempt in attempts:
        _token_values(attempt, summary)
    return _token_report(summary)


def _actual_tokens(attempts):
    return _token_summary(attempts)["actual_tokens"]


def _token_coverage(attempts):
    return _token_summary(attempts)["token_coverage"]


def _dispatch_usage(attempts):
    """Keep task cohorts and summarize model usage from recorded ledger values only."""
    from . import operations
    from .state import printable

    def label(value):
        if (isinstance(value, str) and value.strip() and printable(value)
                and not operations.private_report(value) and not reported_work.outside(value)):
            return value
        return "UNKNOWN"

    def integer(value):
        return value if type(value) is int and value >= 0 else None

    def elapsed(value):
        if type(value) is float and math.isfinite(value) and value >= 0:
            return value
        return integer(value)

    model_fields = ("actual_model", "actual_model_version", "deployment_revision", "billing", "rate_version")
    token_fields = _TOKEN_FIELDS
    summary = {}
    confirmed_states = {"VERIFIED", "FAILED", "QUARANTINED", "CANCELLED", "HELD"}
    summaries = defaultdict(lambda: (Counter(), Counter()))
    task_attempts = {}
    for ident, attempt in attempts.items():
        billing = label(attempt.get("billing"))
        raw_rate = attempt.get("rate_version")
        rate = label(raw_rate)
        status = label(attempt.get("status"))
        charge = integer(attempt.get("charge"))
        duration = elapsed(attempt.get("elapsed_s"))
        retries = integer(attempt.get("retries"))
        key = (label(attempt.get("actual_model")), label(attempt.get("actual_model_version")),
               label(attempt.get("revision")), billing, rate)
        counts, totals = summaries[key]
        counts["attempts"] += 1
        counts["verified"] += status == "VERIFIED"
        counts["pending"] += status not in confirmed_states
        values = _token_values(attempt, summary)
        values.update(charge=charge, elapsed_s=duration, retries=retries)
        for field, value in values.items():
            if value is not None:
                counts[field] += 1
                totals[field] += value
        # Supply only the fields needed by dispatch.usage. A damaged timing or charge does not block the other cohorts.
        task = dict(task=label(attempt.get("task")), status=status, billing=billing,
                    rate_version=None if raw_rate is None else rate, reservation=integer(attempt.get("reservation")),
                    charge=charge, complete=attempt.get("complete"))
        if duration is not None:
            task["elapsed_s"] = duration
        for field in ("send_handoffs", "confirmed_calls", "uncertain_sends"):
            task[field] = integer(attempt.get(field))
        task_attempts[ident] = task

    models = []
    qty_fields = ("charge", *token_fields, "retries", "elapsed_s")
    for key, (counts, totals) in sorted(summaries.items()):
        group = dict(zip(model_fields, key))
        attempts_count = counts["attempts"]
        complete = {field: totals[field] if counts[field] == attempts_count else "UNKNOWN" for field in qty_fields}
        comparable = all(group[name] != "UNKNOWN" for name in
                         ("actual_model", "deployment_revision", "billing", "rate_version"))
        ratio = (totals["charge"] / counts["verified"] if comparable and counts["verified"]
                 and not counts["pending"] and counts["charge"] == attempts_count else "UNKNOWN")
        models.append(dict(group, attempts=attempts_count, verified=counts["verified"], pending=counts["pending"],
                           charge=complete["charge"], cost_per_verified=ratio, retries=complete["retries"],
                           elapsed_s=complete["elapsed_s"],
                           actual_tokens={field: complete[field] for field in token_fields},
                           observed=dict(totals), coverage={field: counts[field] for field in qty_fields}))
    usage = dispatch.usage({"attempts": task_attempts})
    return dict(cohorts=usage["cohorts"], by_model=models, **_token_report(summary))


def _retry_links(operations):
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
    return retries, recoveries, invalid_links, failures
