"""Goal revision events, scoped stops and delivery receipts in the project journal."""

from copy import deepcopy
import re
import time

from .state import digest, require, text

KINDS = {"created", "revised", "stopped", "resumed", "suspended", "evidence", "completed"}
EVIDENCE = {"kind", "id", "revision", "digest"}
SHA256 = re.compile(r"[0-9a-f]{64}")
DIMENSIONS = ("interaction", "activity", "discipline", "specialty", "responsibility", "intended_outcome",
              "authority", "evidence_requirements", "project_context", "resource_constraints")


SESSION = object()


def owned(store, goal, *, session=SESSION):
    if session is SESSION:
        session = store.session
    return (goal.get("project") == store.key and goal.get("actor") == store.actor
            and goal.get("session") == session)


def evidence_refs(values):
    require(type(values) is list, "goal transition evidence must be a list")
    for item in values:
        require(type(item) is dict and item.keys() == EVIDENCE and all(
            isinstance(item[key], str) and item[key] for key in ("kind", "id", "digest"))
            and type(item["revision"]) in (int, str) and SHA256.fullmatch(item["digest"]),
            "goal transition requires a scoped evidence identity, revision and digest")
    return deepcopy(values)


def retain(state, goal):
    if goal is None:
        return
    history = state.setdefault("goal_revisions", {}).setdefault(goal["goal_id"], {})
    previous = str(goal["revision"])
    if previous in history:
        require(history[previous] == goal, "goal revision changed after recording")
    else:
        history[previous] = deepcopy(goal)


def record(store, state, row, previous, kind, *, producer, reason, event_id=None, evidence=(), receiver=None):
    """Commit this transition, its prior revision and optional delivery in the caller's transaction."""
    require(kind in KINDS and owned(store, row), "invalid goal transition ownership")
    ident = event_id or digest([store.key, store.actor, store.session, row["goal_id"], row["revision"], kind])
    if receiver is not None:
        require(receiver == row["session"], "delivery receiver differs from the authorized goal session")
    event = dict(
        version=1, id=ident, producer=producer, project=store.key, actor=store.actor, session=store.session,
        origin_session=(previous or row).get("origin_session", (previous or row).get("session")),
        goal_id=row["goal_id"], goal_revision=row["revision"], kind=kind, status=row["status"], reason=reason,
        previous_revision=previous.get("revision") if previous else None,
        stage=row.get("endpoint_stage_id"), changed_evidence=evidence_refs(list(evidence)),
        dependencies=[item["request_id"] for item in row.get("request_refs", ())],
        next_operations=row.get("permitted_operations", []) if row["status"] == "ACTIVE" else [],
        level=row.get("preference", "inherit"), scope=row.get("scope"),
    )
    events = state.setdefault("goal_transitions", {})
    if ident in events:
        prior = events[ident]
        require({key: value for key, value in prior.items() if key != "recorded_at"} == event,
                "goal transition ID names different evidence")
        if previous is None and row["goal_id"] not in state["decision_goals"]:
            require(not any(item["goal_id"] == row["goal_id"] and item["id"] != ident
                            for item in events.values()), "goal has a later recorded transition")
            state["decision_goals"][row["goal_id"]] = row
        return prior
    retain(state, previous)
    events[ident] = dict(event, recorded_at=time.time())
    state["decision_goals"][row["goal_id"]] = row
    if receiver is not None:
        delivery = digest([ident, store.actor, receiver])
        state.setdefault("goal_deliveries", {})[delivery] = dict(
            id=delivery, event=ident, actor=store.actor, project=store.key, session=receiver, state="pending"
        )
    return events[ident]


def stop(store, state, goal_id, *, producer, event_id=None):
    """Narrow a stable owned goal even when the owner has revised it since the prompt."""
    current = state["decision_goals"].get(goal_id)
    require(current is not None and owned(store, current), "current owned goal unavailable")
    if current["status"] == "STOPPED":
        return current
    row = dict(current, status="STOPPED", revision=current["revision"] + 1,
               preference="stop", stopped_revision=current["revision"])
    record(store, state, row, current, "stopped", producer=producer,
           reason="the owner stopped this goal", event_id=event_id, receiver=store.session)
    return row


def pending(store, state):
    return [dict(row) for row in state.get("goal_deliveries", {}).values()
            if owned(store, row) and row["state"] == "pending"]


def acknowledge(store, state, ident, event_id):
    row = state.get("goal_deliveries", {}).get(text(ident, strict=True))
    require(row is not None and owned(store, row) and row["event"] == event_id, "delivery receipt unavailable")
    if row["state"] == "pending":
        row.update(state="acknowledged", acknowledged_at=time.time())
    return dict(row)


def projection(values):
    """Keep unknown dimensions explicit, independently of selection or authority."""
    values = {} if values is None else values
    require(type(values) is dict and values.keys() <= set(DIMENSIONS), "unsupported goal dimension")
    activities = values.get("activity")
    if activities is not None:
        require(type(activities) is dict and all(
            isinstance(key, str) and key and (strength is None or type(strength) is int and strength in range(4))
            for key, strength in activities.items()), "invalid goal activity strength")
    return {name: deepcopy(values.get(name)) for name in DIMENSIONS}


def explain_route(goal, routed):
    """Describe activity prominence independently of duties, authority and outcomes."""
    current = goal["activity"]
    strengths = {current: 3}
    for previous in goal["depends_on"]:
        supporting = routed[previous]["activity"]
        strengths.setdefault(supporting, 1)
    return dict(strengths=strengths, unspecified="unknown", responsibility=goal["owner_profile"],
                evidence_obligation=goal["evidence_obligation"], reason=goal["reason"],
                authority="NONE")
