"""Project authorized ordinary-work observations from the existing local ledgers."""

from collections import Counter, defaultdict
import math
import re

from . import incidents, workflow_usage
from .state import digest, printable


def _num(value):
    return value if type(value) is int and value >= 0 or (
        type(value) is float and math.isfinite(value) and value >= 0
    ) else None


def _label(value):
    """Return a name as it stands. A word such as `token` in the name of a rate or of a model hides nothing."""
    return value if isinstance(value, str) and value.strip() and value != "UNKNOWN" and printable(value) else None


def _owners(event):
    owners = event.get("goal_revisions")
    if isinstance(owners, dict) and owners:
        return {key: value for key, value in owners.items() if isinstance(key, str) and type(value) is int}
    goal, revision = event.get("goal_id"), event.get("goal_revision")
    return {goal: revision} if isinstance(goal, str) and type(revision) is int else {}


def _scope(store, state, row, events):
    event_ids = {ref for key in ("refs", "evidence") for ref in (row.get(key) or [])
                 if isinstance(ref, str)}
    requests = {row["request_id"]} if isinstance(row.get("request_id"), str) else set()
    goals = {row["goal_id"]} if isinstance(row.get("goal_id"), str) else set()
    for link in row.get("journal") or []:
        if not isinstance(link, dict) or not isinstance(link.get("request"), str):
            continue
        keys = workflow_usage._revision_keys(store, state, link["request"])
        event_ids.update(key for key, rev in keys.items() if rev == link.get("revision"))
    for event in events:
        if event["event_id"] in event_ids:
            if isinstance(event.get("request_id"), str):
                requests.add(event["request_id"])
            goals.update(_owners(event))
    owned = {}
    for key, goal in state.get("decision_goals", {}).items():
        if not isinstance(goal, dict) or (goal.get("project"), goal.get("actor"), goal.get("session")) != (
                store.key, store.actor, store.session):
            continue
        refs = {ref["request_id"] for ref in goal.get("request_refs", []) if isinstance(ref, dict)
                and isinstance(ref.get("request_id"), str)}
        if key in goals or refs.intersection(requests):
            owned[key] = goal, refs
    requests.update(ref for _, refs in owned.values() for ref in refs)
    return requests, owned, event_ids


def _attempt_key(event):
    return (*(event.get(key) for key in ("request_id", "operation", "stage_id", "work_revision", "caller", "target")),
            tuple(sorted(_owners(event).items())), event.get("attempt_id") or event["event_id"])


def _timing(events):
    attempts = defaultdict(list)
    for event in events:
        if event.get("kind") == "operation":
            attempts[_attempt_key(event)].append(event)
    for identity, transitions in attempts.items():
        key = digest([identity[:6], dict(identity[6]), identity[7]])
        durations = {_num(event.get("elapsed_s")) for event in transitions} - {None}
        end = transitions[-1]
        yield dict(id="operation:" + key, kind="measurement", work="ordinary",
                   attempt_id=_label(end.get("attempt_id")), status=_label(end.get("status")),
                   seconds=next(iter(durations)) if len(durations) == 1 else None,
                   measurement_status="CONFLICT" if len(durations) > 1 else None,
                   evidence=[event["event_id"] for event in transitions])


def _dispatch(attempts, events):
    by_attempt = defaultdict(list)
    for event in events:
        if event.get("kind") == "operation" and isinstance(event.get("attempt_id"), str):
            by_attempt[(event.get("request_id"), event["attempt_id"])].append(event)
    for identifier, attempt in attempts.items():
        linked = by_attempt[(attempt.get("request_id"), identifier)]
        assignments = {frozenset(_owners(event).items()) for event in [*linked, attempt] if _owners(event)}
        owners = next(iter(assignments)) if len(assignments) == 1 else frozenset()
        owner, revision = next(iter(owners)) if len(owners) == 1 else (None, None)
        rate, billing = _label(attempt.get("rate_version")), _label(attempt.get("billing"))
        usage = attempt.get("usage")
        usage = usage if isinstance(usage, dict) else {}
        row = dict(id="dispatch:" + digest(identifier), attempt_id=_label(identifier),
                   kind="measurement", work="ordinary", status=_label(attempt.get("status")),
                   goal_id=_label(owner), goal_revision=revision, unit=billing, rate_version=rate,
                   deployment_revision=_label(attempt.get("revision")), model=_label(attempt.get("actual_model")),
                   model_revision=_label(attempt.get("actual_model_version")), charge=_num(attempt.get("charge")),
                   charge_basis="recorded_dispatch_charge", retries=_num(attempt.get("retries")),
                   calls=_num(attempt.get("confirmed_calls")), evidence=[
                       "dispatch:" + digest(identifier), *(event["event_id"] for event in linked)])
        row["_owners"] = owners
        row["_attempt"] = identifier
        row["wait_seconds"] = _num(attempt.get("provider_wait_s"))
        if not linked:
            row["seconds"] = _num(attempt.get("elapsed_s"))
        for key, aliases in (("input_tokens", ("input_tokens", "prompt_tokens")),
                             ("output_tokens", ("output_tokens", "completion_tokens")),
                             ("cached_tokens", ("cached_tokens", "cached_input_tokens"))):
            values = {usage[name] for name in aliases if type(usage.get(name)) is int and usage[name] >= 0}
            row[key] = next(iter(values)) if len(values) == 1 else None
        row["dispatch_settled"] = (
            attempt.get("status") in {"VERIFIED", "FAILED", "CANCELLED", "QUARANTINED", "HELD"}
            and attempt.get("uncertain_sends") == 0 and not attempt.get("accounting_conflict")
        )
        yield row


def _completion_revisions(state, goals):
    """Reuse only the prior revision linked by the recorded completion transition."""
    revisions = {}
    for event in state.get("goal_transitions", {}).values():
        identifier = event.get("goal_id")
        if event.get("kind") != "completed" or identifier not in goals:
            continue
        goal, _ = goals[identifier]
        if goal.get("status") != "COMPLETED" or any(
            event.get(key) != goal.get(key) for key in ("project", "actor", "session")
        ) or event.get("goal_revision") != goal["revision"]:
            continue
        previous = event.get("previous_revision")
        original = state.get("goal_revisions", {}).get(identifier, {}).get(str(previous), {})
        if (previous == goal["revision"] - 1 and original.get("status") == "ACTIVE"
                and original.get("digest") == goal.get("digest")
                and all(original.get(key) == goal.get(key) for key in ("project", "actor", "session"))):
            revisions[identifier] = previous
    return revisions


def _goal_rows(goals, events, dispatch, diagnostics, evidence_revisions=None):
    """Use the current goal revision unless its caller has already checked a completion transition."""
    if evidence_revisions is None:
        evidence_revisions = {}
    index = defaultdict(list)
    by_request = defaultdict(list)
    owners = {(key, evidence_revisions.get(key, goal.get("revision"))) for key, (goal, _) in goals.items()}
    for event in events:
        for key in _owners(event).items():
            index[key].append(event)
    for request, attempt in dispatch:
        by_request[request].append(attempt)
    for identifier, (goal, requests) in goals.items():
        revision = goal.get("revision")
        key = f"{identifier}@{revision}"
        if type(revision) is not int or revision < 1:
            continue
        evidence_revision = evidence_revisions.get(identifier, revision)
        relevant = index[(identifier, evidence_revision)]
        results = [row for row in relevant if row.get("kind") == "goal"]
        completed = [row for row in results if row.get("status") == "complete" and row.get("remaining_count") == 0]
        proof = goal.get("verification")
        proof = proof if isinstance(proof, dict) else {}
        checks = goal.get("completion_checks", [])
        targets = goal.get("targets", [])
        expected = len(checks) + len(targets) if isinstance(checks, list) and isinstance(targets, list) else 0
        check_fields = ("check_digest", "checks_expected", "checks_passed", "value_checks")
        matched = bool(proof and expected and type(proof.get("checks_expected")) is int
                       and type(proof.get("checks_passed")) is int
                       and proof["checks_expected"] == proof["checks_passed"] == expected
                       and type(proof.get("value_checks")) is int and proof["value_checks"] == len(checks) > 0
                       and isinstance(proof.get("check_digest"), str)
                       and re.fullmatch("[0-9a-f]{64}", proof["check_digest"]) and completed
                       and all(all(row.get(k) == proof.get(k) for k in check_fields) for row in completed))
        verified = goal.get("status") == "COMPLETED" and matched
        operation_rows = [row for row in relevant if row.get("kind") == "operation"]
        attempts = {_attempt_key(row) for row in operation_rows}
        related = [row for request in sorted(requests) for row in by_request[request]]
        outcome = results[-1] if results else {}
        terminal = goal.get("status") in {"CANCELLED", "FAILED", "WITHDRAWN"}
        final_checks = outcome.get("check_digest")
        traced_failure = bool(terminal and expected and outcome.get("status") in ("partial", "failed")
                              and outcome.get("checks_expected") == expected and isinstance(final_checks, str)
                              and re.fullmatch("[0-9a-f]{64}", final_checks) and type(outcome.get("checks_passed")) is int
                              and 0 <= outcome["checks_passed"] < expected)
        traced_requests = {row.get("request_id") for row in operation_rows
                           if row.get("status") in {"VERIFIED", "FAILED", "NO_EFFECT"}
                           and row.get("output_digest") and row.get("input_digest") and row.get("attempt_id")}
        record = dict(id="goal:" + digest(key), kind="goal_outcome", goal_id=_label(key) or digest(key),
                      goal_key=digest([goal.get("project"), identifier]), eligible=True,
                      evidence=[row["event_id"] for row in [*results, *operation_rows]],
                      operation_attempts=len(attempts),
                      traceable=bool((verified or traced_failure) and not diagnostics
                                     and requests and requests <= traced_requests),
                      checks_expected=expected or None, checks_passed=_num(outcome.get("checks_passed")),
                      check_digest=final_checks if matched or traced_failure else None)
        if diagnostics:
            record["capture_diagnostics"] = len(diagnostics)
        if verified:
            record["verified"] = True
        elif terminal:
            record["verified"] = False
        submissions = [row for row in relevant if row.get("kind") == "submission" and len(_owners(row)) == 1]
        original = goal.get("owner_instruction_ref")
        starts = [event for event in submissions if original and original in
                  (event["event_id"], event.get("source_event_id"))]
        if "verified" in record and (len(starts) == 1 or len(submissions) == 1) and not diagnostics:
            submissions = starts or submissions
            started = _num(submissions[0].get("received_at"))
            if started is None and (timestamp := workflow_usage._time(submissions[0].get("received_at"))):
                started = _num(timestamp.timestamp())
            finished = _num(goal.get("completed"))
            if started is not None and finished is not None and started <= finished:
                record["observed_interval_seconds"] = finished - started
                if starts:
                    record.update(requested_at=started, elapsed_seconds=finished-started, clock="unix")
                    if verified:
                        record["verified_at"] = finished
                record["evidence"].append(submissions[0]["event_id"])
        linked = [row for row in related if (identifier, evidence_revision) in row["_owners"]]
        record["dispatch_attempts"] = [row["id"] for row in linked]
        retries = {row.get("attempt_id") or row["event_id"] for row in operation_rows
                   if row.get("retry_of") is not None}
        # A retry transition and the model counter can describe the same attempt.
        retry_count = sum(r["retries"] or 0 for r in linked)
        retries.difference_update(r["_attempt"] for r in linked if r["retries"])
        record["retries"] = len(retries) + retry_count if not diagnostics and (
            operation_rows or linked) and all(r.get("retries") is not None for r in linked) else None
        record["first_pass"] = None
        if verified and record["traceable"] and record["retries"] is not None:
            record["first_pass"] = not (record["retries"] or any(
                row.get("status") in incidents.FAILURES for row in [*operation_rows, *linked])
                or any(row.get("status") != "complete" for row in results))
        if ("verified" in record and related and not diagnostics and len(linked) == len(related)
                and all(row["_owners"] <= owners and row["dispatch_settled"] and row["charge"] is not None
                        and row["unit"] and row["rate_version"] for row in linked)):
            record.update(managed_attribution_complete=True, attribution_attempts=record["dispatch_attempts"])
        yield record


def _project(state, goals, selected, attempts, diagnostics):
    dispatch = list(_dispatch(attempts, selected))
    related = [(attempt.get("request_id"), record) for attempt, record in zip(attempts.values(), dispatch)]
    outcomes = list(_goal_rows(goals, selected, related, diagnostics, _completion_revisions(state, goals)))
    for record in dispatch:
        record.pop("_owners")
        record.pop("_attempt")
    return [*dispatch, *outcomes]


def accounting(store, state, selected, attempts, diagnostics, request_id, goal_id, timing):
    """Project the existing read once. No new incident reads, dispatches or state writes."""
    from .capture import private_warnings
    from kb.dreamon_report import _charges, _goal_outcomes
    from kb.wave_metrics import observed

    goals = {}
    for key, goal in state.get("decision_goals", {}).items():
        if (not isinstance(goal, dict) or type(goal.get("revision")) is not int
                or goal.get("revision") < 1 or not hasattr(store, "actor")
                or (goal.get("project"), goal.get("actor"), goal.get("session")) != (
                    store.key, store.actor, store.session) or goal_id is not None and key != goal_id):
            continue
        refs = {ref["request_id"] for ref in goal.get("request_refs", []) if isinstance(ref, dict)
                and isinstance(ref.get("request_id"), str)}
        if request_id is None or request_id in refs:
            goals[key] = goal, refs
    if request_id is not None and any(refs != {request_id} for _, refs in goals.values()):
        diagnostics = [*diagnostics, "request filter omits other goal requests"]
    records = _project(state, goals, selected, attempts, diagnostics)
    outcomes = [r for r in records if r["kind"] == "goal_outcome"]
    dispatch = [r for r in records if r["kind"] == "measurement"]
    summary = _goal_outcomes(records, incomplete=bool(diagnostics))
    verified = [r for r in outcomes if r.get("verified")]
    elapsed = observed([r.get("elapsed_seconds") for r in outcomes])
    times = observed(list(summary["time_to_verified_success"].values()))
    attributed = {key for row in outcomes for key in row["dispatch_attempts"]}
    unlinked = [row["id"] for row in dispatch if row["id"] not in attributed]
    charges = _charges(dispatch)
    group = charges["groups"][0] if len(charges["groups"]) == 1 else {}
    complete = summary["outcome_coverage_complete"]
    total = group.get("observed") if complete and not unlinked and group.get("complete") and all(
        r.get("managed_attribution_complete") for r in outcomes) else None
    ratio = summary["managed_dispatch_cost_per_verified_goal"]
    comparison = dict(schema_version=1, eligible_goals=len(outcomes), verified_goals=len(verified),
                      traceable_goals=sum(r["traceable"] for r in outcomes),
                      traceable_verified_goals=sum(r["traceable"] for r in verified),
                      outcome_coverage_complete=complete, success_rate=summary["verified_goal_rate"],
                      seconds_to_success=(times["observed"]/len(verified) if complete and verified
                                          and times["measured"] == len(verified) and times["complete"] else None),
                      elapsed_seconds=elapsed["observed"]/len(outcomes) if elapsed["complete"] else None,
                      goal_population=sorted(r["goal_key"] for r in outcomes),
                      successful_population=sorted(r["goal_key"] for r in verified),
                      source=digest([records, timing, sorted(r["event_id"] for r in selected)]),
                      cost=total, cost_per_success=ratio[0]["cost_per_verified_goal"] if ratio else None,
                      unit=group.get("unit"), rate_version=group.get("rate_version"),
                      basis="recorded_dispatch_charge")
    warnings = private_warnings({r["id"]: {k: v for k, v in r.items() if k != "id" and isinstance(v, str)} for r in records},
                                store.project)
    return dict(schema_version=1, comparison=comparison, goals=outcomes, charges=charges, **({"warnings": warnings} if warnings else {}),
                unlinked_dispatch=unlinked, capture_diagnostics=len(diagnostics),
                attempt_seconds=observed([r.get("seconds") for r in timing + dispatch if "seconds" in r]),
                provider_wait_seconds=observed([r.get("wait_seconds") for r in dispatch]),
                dispatch_ids=[r["id"] for r in dispatch],
                checks=observed([r.get("checks_passed") for r in outcomes]),
                time_to_verified_success=summary["time_to_verified_success"])


_EVENTS = {}


def _events(store):
    """Read the event file again only after a change. One run asks for the same file once for each finding."""
    try:
        marks = []
        for path in (store.project / incidents._CONFIG, incidents.settings(store, validate_destination=False)["path"]):
            info = path.stat()
            marks.append((info.st_ino, info.st_mtime_ns, info.st_size))
    except (AttributeError, OSError, ValueError, KeyError, TypeError):
        return incidents.events(store)
    key = str(store.project), store.key
    if _EVENTS.get(key, (None,))[0] != marks:
        _EVENTS[key] = marks, incidents.events(store)
    events, diagnostics = _EVENTS[key][1]
    return list(events), list(diagnostics)


def _read(store, row):
    """Read the scoped incident, journal, operation, and managed dispatch records."""
    state = store.snapshot()
    events, diagnostics = _events(store)
    scoped = [event for event in events if event.get("project") == store.key and event.get("session") == store.session]
    counts = Counter(event["event_id"] for event in scoped)
    if any(v > 1 for v in counts.values()):
        diagnostics = [*diagnostics, "conflicting event IDs"]
    scoped = [event for event in scoped if counts[event["event_id"]] == 1]
    requests, goals, linked = _scope(store, state, row, scoped)
    selected = [event for event in scoped if event["event_id"] in linked or event.get("request_id") in requests
                or any(goal in goals for goal in _owners(event))]
    attempts = {key: attempt for key, attempt in state.get("attempts", {}).items()
                if isinstance(attempt, dict) and attempt.get("session") == store.session
                and attempt.get("request_id") in requests}
    _, _, invalid_links, _ = workflow_usage._retry_links([r for r in selected if r.get("kind") == "operation"])
    records = _project(state, goals, selected, attempts, [*diagnostics, *invalid_links])
    return selected, records


def _correction(store, source):
    """Match the original runner, verified Git change and application clock."""
    from contextlib import closing
    import sqlite3
    import json
    from . import dreamon_effect, dreamon_run
    review = source["effect_review"]
    runner = review.get("correction_runner")
    if not isinstance(runner, str) or not re.fullmatch("[a-f0-9]{32}", runner):
        return None
    try:
        with closing(dreamon_run.database(store, False)) as db:
            record = db.execute("SELECT reservation,body FROM run_work WHERE runner=? AND position=4",
                                (runner,)).fetchone()
        if not record:
            return None
        row = dict(json.loads(record[1]), runner=runner, reservation=record[0])
        if not row.get("scope") or row["scope"] != source.get("scope"):
            return None
        receipt = dreamon_effect.read_receipt(store, row)
        commit = dreamon_effect.validate_receipt(store, row, receipt)
        if (receipt.get("status") != "applied" or not commit or commit != review.get("correction_revision")
                or receipt.get("applied_at") != review.get("correction_at") or not receipt.get("applied_at")):
            return None
        periods = {}
        for side in ("baseline", "later"):
            for exposure in review.get(side, []):
                key = exposure["check_receipt"]
                if periods.setdefault(key, side) != side:
                    return None
        return dict(baseline=receipt["head"], later=commit, periods=periods)
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error):
        return None


def follow_up(store, source):
    """Match only ordinary local goal checks in the current project, actor and session."""
    from kb import ordinary_review

    keys = ordinary_review.receipt_ids(source.get("effect_review"))
    receipts = {}
    if keys:
        events, records = _read(store, {"refs": sorted(keys)})
        correction = _correction(store, source)
        owner_goals = store.snapshot().get("decision_goals", {})
        by_id = {event["event_id"]: event for event in events}
        for outcome in records:
            if outcome.get("kind") != "goal_outcome" or not outcome.get("traceable"):
                continue
            linked = [by_id[key] for key in outcome["evidence"]]
            if any(row.get("origin") == "dreamon" or row.get("work", "ordinary") != "ordinary"
                   for row in linked):
                continue
            for event in linked:
                if (event["kind"] == "goal" and event["event_id"] in keys and len(_owners(event)) == 1
                        and event.get("check_digest") == outcome["check_digest"]
                        and event.get("status") in (("complete",) if outcome["verified"] else ("partial", "failed"))):
                    goal_id, revision = next(iter(_owners(event).items()))
                    goal = owner_goals.get(goal_id, {})
                    if goal.get("revision") != revision:
                        continue
                    # The verified job owns the scope and the applied correction. A review
                    # cannot relabel a genuine outcome from another activity.
                    matches = [op for op in linked if op.get("kind") == "operation"
                               and op.get("request_id") == event.get("request_id")
                               and op.get("status") in ("VERIFIED", "FAILED")]
                    if not correction:
                        continue
                    side = correction["periods"].get(event["event_id"])
                    pins = [op for op in matches if op.get("scope_digest") == digest(source.get("scope"))
                            and op.get("artifact_revision") == correction.get(side)]
                    if side and len(pins) == 1:
                        receipts[event["event_id"]] = dict(outcome, original_goal=goal_id,
                            recurrence=pins[0].get("recurrence"), independent=pins[0].get("independent"),
                            allocation=pins[0].get("allocation_digest"))
    return ordinary_review.follow_up(source, receipts)


def observations(store, row) -> list[dict]:
    selected, records = _read(store, row)
    journal = [dict(id="journal:" + event["event_id"], kind="journal_revision",
                    revision=event.get("revision"), occurrences=event.get("failures"),
                    evidence=[event["event_id"]]) for event in selected if event.get("kind") == "work.reported"]
    routes = [dict(id="route:" + event["event_id"], kind="measurement", work="ordinary",
                   route_ms=event.get("duration_ms"), response_bytes=event.get("response_bytes"),
                   status=_label(event.get("outcome")), evidence=[event["event_id"]])
              for event in selected if event.get("kind") == "route"]
    return [*journal, *routes, *_timing(selected), *records]
