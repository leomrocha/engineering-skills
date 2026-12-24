"""Detect pending writes that would violate another active goal's exact artifact rule."""

from pathlib import PurePosixPath


def _project_path(value):
    """Normalize a repository-relative artifact path without following the filesystem."""
    if not isinstance(value, str) or not value or "\\" in value:
        return None
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        return None
    return path.as_posix()


def _pending_write(state, job):
    """Return the exact pending local output write, if this job declares one."""
    request = job.get("request") or {}
    path = request.get("output_path")
    stage = job.get("stage_ref") or {}
    authorization = stage.get("write") or {}
    path = path or authorization.get("path")
    target = _project_path(path)
    if target is None:
        return None
    expected = authorization.get("output_digest")
    if expected is None:
        expected = job.get("output_digest")
    if expected is None:
        event_id = stage.get("authorization_event_id")
        event = state.get("decision_events", {}).get(event_id, {})
        record = event.get("record", {})
        authorized_write = record.get("write") or {}
        if _project_path(authorized_write.get("path")) == target:
            expected = authorized_write.get("output_digest")
    return target, expected


def _goal_artifact_rules(goal):
    """Yield only exact path and digest rules that constrain an artifact."""
    for target in goal.get("targets", ()):
        path = _project_path(target.get("artifact_path")) if isinstance(target, dict) else None
        if path is not None and target.get("output_digest") is not None:
            yield path, target["output_digest"], "goal target requires an exact output digest"
    for choice in goal.get("decision_choices", ()):
        preserve = choice.get("preserve_artifact") if isinstance(choice, dict) else None
        if isinstance(preserve, dict):
            path = _project_path(preserve.get("path"))
            if path is not None and isinstance(preserve.get("sha256"), str):
                yield path, preserve["sha256"], "goal choice requires the preserved artifact digest"


def write_conflicts(store, state, job, goal_id=None):
    """Return active cross-goal artifact conflicts for a pending local write.

    A goal constrains a write only through an exact `preserve_artifact` digest or
    an exact target `artifact_path` plus `output_digest`. A target name or a
    completion check's expected observation alone does not grant or block a write.
    """
    pending = _pending_write(state, job)
    if pending is None:
        return []
    target, output_digest = pending
    request_id = job.get("request_id")
    action = job.get("operation") or "write"
    conflicts = []
    for goal in state.get("decision_goals", {}).values():
        if (goal.get("goal_id") == goal_id or goal.get("status") != "ACTIVE"
                or goal.get("project") != store.key or goal.get("actor") != store.actor
                or goal.get("session") != store.session):
            continue
        # A goal's assignment to this same request is not a cross-request guard.
        if any(ref.get("request_id") == request_id for ref in goal.get("request_refs", ())):
            continue
        for protected_path, protected_digest, reason in _goal_artifact_rules(goal):
            if protected_path != target:
                continue
            if output_digest is not None and output_digest == protected_digest:
                continue
            conflicts.append(dict(
                goal_id=goal["goal_id"],
                target=target,
                action=action,
                reason=(reason + ("; pending write has a different known output digest"
                                  if output_digest is not None else
                                  "; pending write has no known output digest")),
            ))
    return conflicts
