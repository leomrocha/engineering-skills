"""Scoped hook lifecycle observations from the existing runtime owners."""

import hashlib
import json
import os
import sqlite3
from pathlib import Path

from installers.native import component_controls
from . import components, incidents, project_graph as graph
from .state import binding_damage, project_binding, project_root, require

EVENTS = {
    "SessionStart": ("harness/session_start.py", components.SESSION_HOOK),
    **{event: ("harness/cli.py", components.HOOK)
       for event in ("UserPromptSubmit", "PostToolUse", "PostToolUseFailure", "Stop")},
}
MISSING = "UNKNOWN"


def _invocations(store, name):
    """Select all eligible current-session receipts from the existing capture log."""
    if store.session is None:
        return [], "session unavailable"
    try:
        if not incidents.settings(store, validate_destination=False)["enabled"]:
            return [], "capture disabled"
        rows, diagnostics = incidents.events(store)
    except (OSError, ValueError, TypeError, KeyError):
        return [], "capture unavailable"
    submissions, matches, conflicts = {}, {}, set()
    eligible = [row for row in rows if (row.get("project"), row.get("session")) == (store.key, store.session)]
    for row in eligible:
        if row.get("kind") != "submission":
            continue
        key = row["event_id"]
        host = (row.get("source_event_id"), row.get("host_session"))
        if key in submissions and submissions[key] != host:
            conflicts.add(key)
        submissions[key] = host
    for row in eligible:
        kind, operation = row.get("kind"), row.get("operation")
        outcome = row.get("outcome")
        if name == "UserPromptSubmit":
            if kind != "route":
                continue
            submission = row.get("submission_event_id")
            host = (row.get("source_event_id"), row.get("host_session"))
            if (not isinstance(submission, str) or submission in conflicts or submissions.get(submission) != host
                    or outcome not in ("blocked", "routed", "unrouted")
                    or type(row.get("response_bytes")) is not int or row["response_bytes"] < 0):
                if not diagnostics:
                    diagnostics.append("unjoinable route")
                continue
            fields = dict(submission_event_id=submission, response_bytes=row["response_bytes"])
        elif name == "SessionStart" and (kind, operation, outcome) == ("session.start", name, "routed"):
            fields = {}
        elif name == "PostToolUseFailure" and (
                kind, row.get("channel"), row.get("code"), outcome
        ) == ("failure.observation", "tool", "host_tool_failure", "FAILED"):
            fields = {}
        elif (name in ("PostToolUse", "Stop") and kind == "host.result" and outcome == "DELIVERED"
              and row.get("hook_event_name", operation) == name):
            fields = {}
        else:
            continue
        if name in ("PostToolUse", "PostToolUseFailure"):
            fields["operation"] = operation if incidents._identifier(operation) and operation != name else MISSING
        key = row["event_id"]
        result = dict(event_id=key, outcome=outcome, runtime_revision=MISSING,
                      source_event_identity="pinned" if row.get("source_event_id") else "unavailable", **fields)
        if key in matches and matches[key] != result:
            conflicts.add(key)
        matches[key] = result
    records = [row for key, row in matches.items()
               if key not in conflicts and row.get("submission_event_id") not in conflicts]
    coverage = "incomplete capture log" if conflicts or diagnostics else "available capture log"
    return records, coverage


def _registration(store, event):
    """Read the exact event position through the existing project registration owner."""
    result = component_controls.observed_hook(store, event=event)
    return result, "project" if result in {"attached", "detached"} else MISSING


def _runtime(store, path):
    loaded = Path(__file__).resolve().parents[1]
    result = dict(packaged=MISSING, installed=MISSING, activated=MISSING)
    try:
        binding = project_binding(store.project)
        if binding is None or binding.parent.parent != store.project or project_root() != store.project or binding_damage(binding):
            return result
        data = json.loads(binding.read_bytes())
        runtime = (store.project / data["runtime_path"]).resolve(strict=True)
        require(runtime.is_relative_to(store.project), "hook runtime outside project")
        source = runtime / path
        require(source.resolve() == source and source.is_file(), "hook runtime source unavailable")
        pin = data["code_sha256"][path]
        with source.open("rb") as stream:
            require(hashlib.file_digest(stream, "sha256").hexdigest() == pin, "hook runtime source pin changed")
        package = json.loads((runtime / "engineering-package.json").read_bytes())
        if path in package["files"]:
            result["packaged"] = "PIN_MATCH"
        result["installed"] = "PIN_MATCH"
        if loaded == runtime and os.environ.get("ENGINEERING_SKILLS_RUNTIME") == str(runtime):
            result["activated"] = "LOADED"
        result["loaded_source_digest"] = pin if result["activated"] == "LOADED" else MISSING
    except (OSError, ValueError, TypeError, KeyError):
        return result
    return result


def _source(store, scope, declared, path):
    manifest = graph.selection(store)
    member = manifest["members"].get("inventory", {})
    require(member.get("scope") == declared and member.get("policy_revision") == graph._publication_policy(store, scope),
            "hook evidence requires current inventory scope")
    with graph.open_member(store, manifest, "inventory") as db:
        source = db.execute("SELECT body FROM graph_records WHERE path=? AND kind='source_file'", (path,)).fetchone()
    require(source is not None, "hook evidence unavailable")
    pinned = json.loads(source[0])
    try:
        source_pin = graph.source_page(store, scope, path, maximum=0)["digest"]
    except (OSError, ValueError):
        source_pin = None
    status = "CURRENT" if source_pin == pinned["source_sha256"] else MISSING
    return pinned["reference"], member["digest"], status


def read(store, event):
    """Report source, registration and invocation separately from host receipt."""
    require(event in EVENTS, "unknown hook event")
    path, component = EVENTS[event]
    scope, binding, declared = graph.owner_scope(store)
    require(graph.visible(scope, path), "hook evidence unavailable")
    try:
        reference, snapshot, status = _source(store, scope, declared, path)
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
        reference, snapshot, status = MISSING, MISSING, MISSING
    state = store.snapshot()
    allowed = components.effective(store, state, "hook", component)
    permission = allowed
    registration, configured_owner, runtime = MISSING, MISSING, MISSING
    routes, observation_scope = _invocations(store, event) if allowed else ([], "hook evidence permission denied")
    if allowed and event == "SessionStart":
        observed = component_controls.observed_session_hook(store, state)
        permission = observed["effective_permission"]
        registration, configured_owner = observed["registration"], observed["configured_owner"]
        if registration == "attached" and permission is True:
            runtime = observed["expected_router_sha256"]
    elif allowed:
        registration, configured_owner = _registration(store, event)
    runtime_stages = _runtime(store, path)
    require(graph.owner_scope(store)[1] == binding, "hook evidence access changed during the read")
    require(components.effective(store, store.snapshot(), "hook", component) == allowed,
            "hook authority changed during the read")
    source_digest = runtime_stages.pop("loaded_source_digest", MISSING)
    stages = {"source": status, **runtime_stages, "registered": registration,
              "invoked": "OBSERVED" if routes else MISSING, "host_acknowledged": MISSING}
    return dict(status="FOUND", operation_version="1", capability_id="project-hook-evidence", encoding="json",
                event=event, source=reference, snapshot=snapshot, scope="current project session",
                configured_owner=configured_owner, permission=permission, expected_router_sha256=runtime,
                loaded_source_digest=source_digest,
                stages=stages, first_unverified=next((key for key, value in stages.items() if value == MISSING), None),
                invocation_records=routes, invocation_scope=observation_scope)
