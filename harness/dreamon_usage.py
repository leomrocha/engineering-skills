"""Project authorized ordinary-work observations from the existing local ledgers."""

from collections import Counter, defaultdict
import math

from . import incidents, operations, workflow_usage
from .state import digest


def _num(value):
    return value if type(value) is int and value >= 0 or (
        type(value) is float and math.isfinite(value) and value >= 0
    ) else None


def _label(value):
    return value if isinstance(value, str) and value != "UNKNOWN" and not operations.private_report(value) else None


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


def _timing(events):
    attempts = defaultdict(list)
    for event in events:
        if event.get("kind") == "operation":
            scope = [event.get(key) for key in ("request_id", "operation", "stage_id", "work_revision",
                                                "caller", "target")]
            identity = digest([scope, _owners(event), event.get("attempt_id") or event["event_id"]])
            attempts[identity].append(event)
    for key, transitions in attempts.items():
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
        if isinstance(event.get("attempt_id"), str):
            by_attempt[(event.get("request_id"), event["attempt_id"])].append(event)
    for identifier, attempt in attempts.items():
        linked = by_attempt[(attempt.get("request_id"), identifier)]
        goal_owners = {tuple(_owners(event).items())[0] for event in [*linked, attempt]
                       if len(_owners(event)) == 1}
        shared = any(len(_owners(event)) > 1 for event in [*linked, attempt])
        owner, revision = next(iter(goal_owners)) if len(goal_owners) == 1 and not shared else (None, None)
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
        if not linked:
            row["seconds"] = _num(attempt.get("elapsed_s"))
        for key, aliases in (("input_tokens", ("input_tokens", "prompt_tokens")),
                             ("output_tokens", ("output_tokens", "completion_tokens")),
                             ("cached_tokens", ("cached_tokens", "cached_input_tokens"))):
            values = {usage[name] for name in aliases if type(usage.get(name)) is int and usage[name] >= 0}
            row[key] = next(iter(values)) if len(values) == 1 else None
        row["dispatch_settled"] = (
            attempt.get("status") in {"VERIFIED", "FAILED", "CANCELLED", "QUARANTINED", "HELD"}
            and attempt.get("uncertain_sends") == 0
        )
        yield row


def _goal_rows(goals, events, dispatch, diagnostics):
    for identifier, (goal, requests) in goals.items():
        revision = goal.get("revision")
        if type(revision) is not int:
            continue
        key = f"{identifier}@{revision}"
        relevant = [row for row in events if _owners(row).get(identifier) == revision]
        completed = [row for row in relevant if row.get("kind") == "goal"
                     and row.get("status") == "complete" and row.get("remaining_count") == 0]
        verified = goal.get("status") == "COMPLETED" and bool(completed)
        record = dict(id="goal:" + digest(key), kind="goal_outcome", goal_id=_label(key),
                      eligible=True, evidence=[row["event_id"] for row in completed])
        if verified:
            record["verified"] = True
        elif goal.get("status") in {"CANCELLED", "FAILED", "WITHDRAWN"}:
            record["verified"] = False
        submissions = [row for row in relevant if row.get("kind") == "submission" and len(_owners(row)) == 1]
        if verified and len(submissions) == 1 and not diagnostics:
            started = _num(submissions[0].get("received_at"))
            if started is None and (timestamp := workflow_usage._time(submissions[0].get("received_at"))):
                started = _num(timestamp.timestamp())
            finished = _num(goal.get("completed"))
            if started is not None and finished is not None and started <= finished:
                record.update(requested_at=started, verified_at=finished, clock="unix")
                record["evidence"].append(submissions[0]["event_id"])
        related = [row for request, row in dispatch if request in requests]
        if (record.get("verified") is not None and related and not diagnostics and all(
                row["goal_id"] == identifier and row["goal_revision"] == revision and row["dispatch_settled"]
                and row["charge"] is not None and row["unit"] and row["rate_version"] for row in related)):
            record.update(managed_attribution_complete=True, attribution_attempts=[row["id"] for row in related])
        yield record


def observations(store, row) -> list[dict]:
    """Read the scoped incident, journal, operation, and managed dispatch records."""
    state = store.snapshot()
    events, diagnostics = incidents.events(store)
    scoped = [event for event in events if event.get("project") == store.key and event.get("session") == store.session]
    counts = Counter(event["event_id"] for event in scoped)
    scoped = [event for event in scoped if counts[event["event_id"]] == 1]
    requests, goals, linked = _scope(store, state, row, scoped)
    selected = [event for event in scoped if event["event_id"] in linked or event.get("request_id") in requests
                or any(goal in goals for goal in _owners(event))]
    attempts = {key: attempt for key, attempt in state.get("attempts", {}).items()
                if isinstance(attempt, dict) and attempt.get("session") == store.session
                and attempt.get("request_id") in requests}
    dispatch = list(_dispatch(attempts, selected))
    related = [(attempt["request_id"], record) for attempt, record in zip(attempts.values(), dispatch)]
    journal = [dict(id="journal:" + event["event_id"], kind="journal_revision",
                    revision=event.get("revision"), occurrences=event.get("failures"),
                    evidence=[event["event_id"]]) for event in selected if event.get("kind") == "work.reported"]
    routes = [dict(id="route:" + event["event_id"], kind="measurement", work="ordinary",
                   route_ms=event.get("duration_ms"), response_bytes=event.get("response_bytes"),
                   status=_label(event.get("outcome")), evidence=[event["event_id"]])
              for event in selected if event.get("kind") == "route"]
    return [*journal, *routes, *_timing(selected), *dispatch, *_goal_rows(goals, selected, related, diagnostics)]
