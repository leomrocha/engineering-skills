"""Goal revision events, scoped stops and delivery receipts in the project journal."""

from contextlib import contextmanager
from copy import deepcopy
import fcntl
import json
import os
import re
import stat
import time

from .state import digest, encode, require, save, text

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
    """Record the owner stop and queue its session notice. Neither confirms worker cancellation."""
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
    return [dict(row, receipt_scope="goal_notice", worker_cancellation="unobserved")
            for row in state.get("goal_deliveries", {}).values()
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


ADVICE_LIFETIME_SECONDS = 900


@contextmanager
def advisory_lock(store, *, create=False):
    """Use the same owner-private volatile root as prompt continuation."""
    from .disclosure import _runtime

    try:
        path = _runtime(store, create=create).with_suffix(".advice")
        fd = os.open(path.with_suffix(".advice.lock"), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    except (OSError, ValueError):
        if create:
            raise
        yield None
        return
    with os.fdopen(fd, "rb") as lock:
        info = os.fstat(lock.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077
                and info.st_nlink == 1, "advisory lock unavailable")
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield path


def _advisory_snapshot(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077
                and info.st_nlink == 1, "advisory scope unavailable")
        value = json.load(stream)
    require(type(value) is dict and value.get("version") == 1 and type(value.get("tasks")) is dict,
            "advisory projection is unavailable")
    return value


def advisory_reference(goal):
    """Keep the exact current revision and object without copying a prompt."""
    return {key: deepcopy(goal[key]) for key in ("task_id", "goal_id", "revision", "object_ref")}


def _advice_policy(store, state):
    from .policy import resolve

    policy = resolve(store, state)
    require(policy["harness"] and "local" in policy["locations"], "local advisory scope unavailable")
    return digest({key: policy.get(key) for key in ("project", "actor", "session", "harness", "locations", "rule_files", "stage_control")})


def question_context(store, state):
    """Identify advisory scope only. Never infer an active job or a grant from a prompt."""
    from .disclosure import _runtime

    snapshot = _advisory_snapshot(_runtime(store).with_suffix(".advice"))
    if not snapshot or snapshot["policy"] != _advice_policy(store, state):
        return ""
    now = time.time()
    candidates = [(task, row) for task, row in snapshot["tasks"].items()
                  if now < row["expires_at"] and row["goals"]]
    if not candidates:
        return ""
    guidance = ("Answer the question directly. The question grants no new assignment, design, edit or "
                "delegation. Preserve the existing deliverables. Resume only previously authorized "
                "unfinished work at its prior step if still active.")
    if len(candidates) != 1:
        return guidance
    task, row = candidates[0]
    goals = row["goals"]
    require(re.fullmatch(r"task-[0-9a-f]{20}", task) and type(goals) is dict
            and all(re.fullmatch(r"goal-[0-9a-f]{20}", key) for key in goals),
            "invalid advisory identity")
    return f"{guidance} Prior advice only {task} {' '.join(goals)}."


def publish_advice(store, state, task_id, revision, goals):
    """Save only goal identity and scope pins in volatile storage."""
    with advisory_lock(store, create=True) as path:
        snapshot = _advisory_snapshot(path)
        policy = _advice_policy(store, state)
        tasks = {key: value for key, value in snapshot["tasks"].items() if time.time() < value["expires_at"]} if (
            snapshot and snapshot["policy"] == policy) else {}
        prior = tasks.get(task_id)
        parent = (prior["parent_revision"] if prior["revision"] == revision else prior["revision"]) if prior else None
        rows = [advisory_reference(goal) for goal in goals if goal["source_spans"]
                and goal["object_ref"] is not None and goal["mode"] in {"discussion", "planning", "local-retrieval"}]
        withdrawn = prior.get("withdrawn", {}) if prior else {}
        current = {row["goal_id"]: row for row in rows if withdrawn.get(row["goal_id"]) != row["revision"]}
        tasks[task_id] = dict(revision=revision, parent_revision=parent, expires_at=time.time() + ADVICE_LIFETIME_SECONDS,
                              withdrawn=withdrawn, goals=current,
                              activities={goal["goal_id"]: goal["activity"] for goal in goals
                                          if goal["goal_id"] in current})
        save(path, encode(dict(version=1, policy=policy, tasks=tasks)))
    return parent, current.keys()


def amend_plan(store, state, prompt, render):
    """Revise exactly one planning reference. Save only pins after the reply fits."""
    with advisory_lock(store) as path:
        if path is None:
            return None
        snapshot = _advisory_snapshot(path)
        if not snapshot or snapshot["policy"] != _advice_policy(store, state):
            return None
        now = time.time()
        active = [task for task in snapshot["tasks"].values()
                  if now < task["expires_at"] and task["goals"]]
        if len(active) != 1:
            return None
        task, = active
        plans = [row for key, row in task["goals"].items()
                 if task.get("activities", {}).get(key) == "planning"]
        if len(plans) != 1:
            return None
        plan, = plans
        require(re.fullmatch(r"task-[0-9a-f]{20}", plan["task_id"])
                and re.fullmatch(r"goal-[0-9a-f]{20}", plan["goal_id"]), "invalid advisory identity")
        check_advisory(store, state, path, dict(advisory_ref=plan, object_ref=plan["object_ref"]))
        raw = prompt.encode("utf-8")
        span = dict(start_byte=0, end_byte=len(raw), digest=digest(raw))
        if task.get("last_amendment") != span:
            task["last_amendment"] = span
            task["parent_revision"] = task["revision"]
            plan["revision"] = digest([plan["revision"], span])
            task["revision"] = digest([task["parent_revision"], plan])
            reply = render(plan)
            if reply:
                save(path, encode(snapshot))
            return reply
        return render(plan)


def check_advisory(store, state, path, goal):
    """Accept only the current advice in the owner-confirmed execution scope."""
    reference = goal["advisory_ref"]
    require(type(reference) is dict and reference.keys() == {"task_id", "goal_id", "revision", "object_ref"}
            and type(reference["task_id"]) is str and type(reference["goal_id"]) is str
            and reference["object_ref"] is not None and goal.get("object_ref") == reference["object_ref"],
            "goal requires the exact approved advisory object")
    snapshot = _advisory_snapshot(path) if path is not None else None
    policy = _advice_policy(store, state)
    require(snapshot is not None and snapshot["policy"] == policy, "current advisory scope is unavailable")
    current = snapshot["tasks"].get(reference["task_id"])
    require(current is not None and time.time() < current["expires_at"], "current advisory scope is unavailable")
    require(current["goals"].get(reference["goal_id"]) == reference,
            "advisory revision is stale or outside the current scope")
    return snapshot, current


def withdraw_advice(store, state, path, reference):
    """Withdraw one current advisory revision without affecting sibling scopes."""
    require(type(reference) is dict, "advisory withdrawal requires an exact reference")
    snapshot, current = check_advisory(store, state, path,
                                       dict(advisory_ref=reference, object_ref=reference.get("object_ref")))
    current["withdrawn"][reference["goal_id"]] = reference["revision"]
    del current["goals"][reference["goal_id"]]
    save(path, encode(snapshot))
