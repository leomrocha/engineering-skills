"""Detect pending writes that would violate another active goal's exact artifact rule."""

import os
from pathlib import Path, PurePosixPath
import unicodedata


def same_entry(first, second):
    """Compare two paths as files. Two spellings name one file on a system without letter case.

    Two present files have the answer of the file system. While none exists, the names decide: Unicode NFC, without letter case.
    """
    first, second = first.resolve(), second.resolve()
    present = first.exists(), second.exists()
    if all(present):
        return os.path.samefile(first, second)
    if any(present):
        return False
    names = (unicodedata.normalize("NFC", str(path)).casefold() for path in (first, second))
    return next(names) == next(names)


def _project_path(value):
    """Normalize a repository-relative artifact path without following the filesystem."""
    if not isinstance(value, str) or not value or "\\" in value:
        return None
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        return None
    return path.as_posix()


def _same_target(store, protected, target):
    """Tell that a write target is the protected file. A store without a project compares the texts."""
    project = getattr(store, "project", None)
    if protected == target or project is None:
        return protected == target
    try:
        return same_entry(Path(project, protected), Path(project, target))
    except (OSError, RuntimeError, ValueError):
        return False  # A text that names no readable place is no spelling of the protected file.


def same_effect_target(store, first, second):
    """Tell that two effect targets name one document or one output file.

    The document revision and the source digest do not count: an effect can change both.
    """
    for key in ("document_id", "output_target"):
        if key in first and key in second:
            return (unicodedata.normalize("NFC", first[key]) == unicodedata.normalize("NFC", second[key])
                    or key == "output_target" and _same_target(store, first[key], second[key]))
    return False


def pending_write(state, job, effect=None):
    """Return the target and the known digest of the local output of a job, or the target of one declared effect."""
    if effect is not None:
        target = (effect.get("target") or {}).get("output_target")
        return (target, None) if isinstance(target, str) and target else None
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


def write_conflicts(store, state, job, goal_id=None, *, effect=None):
    """Return active cross-goal artifact conflicts for a pending local write, or for one declared effect of another program.

    A goal constrains a write only through an exact `preserve_artifact` digest or
    an exact target `artifact_path` plus `output_digest`. A target name or a
    completion check's expected observation alone does not grant or block a write.
    """
    pending = pending_write(state, job, effect)
    if pending is None:
        return []
    target, output_digest = pending
    request_id = job.get("request_id")
    action = job.get("operation") or "write"
    conflicts = []
    for goal in state.get("decision_goals", {}).values():
        if (goal.get("goal_id") == goal_id or goal.get("status") not in {"ACTIVE", "STOPPED", "SUSPENDED"}
                or goal.get("project") != store.key or goal.get("actor") != store.actor
                or goal.get("session") != store.session):
            continue
        # A goal's assignment to this same request is not a cross-request guard.
        if any(ref.get("request_id") == request_id for ref in goal.get("request_refs", ())):
            continue
        for protected_path, protected_digest, reason in _goal_artifact_rules(goal):
            if not _same_target(store, protected_path, target):
                continue
            if output_digest is not None and output_digest == protected_digest:
                continue
            conflicts.append(dict(
                goal_id=goal["goal_id"],
                target=protected_path,
                **(dict(write=target) if target != protected_path else {}),
                action=action,
                reason=(reason + ("; pending write has a different known output digest"
                                  if output_digest is not None else
                                  "; pending write has no known output digest")),
            ))
    return conflicts
