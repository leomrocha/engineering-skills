"""Scoped hook lifecycle observations from the existing runtime owners."""

import json
import os
from pathlib import Path

from installers.native import component_controls
from . import components, incidents, project_graph as graph
from .state import digest, project_binding, project_root, require

EVENTS = {
    "SessionStart": ("harness/session_start.py", components.SESSION_HOOK),
    "UserPromptSubmit": ("harness/cli.py", components.HOOK),
}
MAX_LOG_BYTES = 1024 * 1024
MISSING = "UNKNOWN"


def _prompt_routes(store):
    if store.session is None:
        return [], "session unavailable"
    try:
        setting = incidents.settings(store)
        if not setting["enabled"]:
            return [], "capture disabled"
        root = incidents._project(store)
        file = incidents._secure_open(root, str(setting["path"].relative_to(root)), os.O_RDONLY)
        with os.fdopen(file, "rb") as stream:
            info = os.fstat(stream.fileno())
            incidents._private_info(info)
            offset = max(0, info.st_size - MAX_LOG_BYTES)
            stream.seek(offset)
            prefix = stream.read(MAX_LOG_BYTES)
    except (OSError, ValueError, TypeError, KeyError):
        return [], "capture unavailable"
    if offset:
        prefix = prefix.partition(b"\n")[2]
    submissions, routes, failed, diagnostic = {}, {}, set(), False
    for event, error, _ in incidents.frames(prefix):
        if error:
            diagnostic = True
        if not event or (event.get("project"), event.get("session")) != (store.key, store.session):
            continue
        key = event["event_id"]
        host = (event.get("source_event_id"), event.get("host_session"))
        if event.get("kind") == "submission":
            if key in submissions and submissions[key] != host:
                failed.add(key)
            submissions[key] = host
            continue
        if event.get("kind") != "route":
            continue
        submission = event.get("submission_event_id")
        if (not isinstance(submission, str) or submission not in submissions or submission in failed
                or submissions[submission] != host
                or event.get("outcome") not in ("blocked", "routed", "unrouted")
                or type(event.get("response_bytes")) is not int or event["response_bytes"] < 0):
            diagnostic = True
            continue
        details = dict(event_id=key, submission_event_id=submission, outcome=event["outcome"],
                       response_bytes=event["response_bytes"],
                       source_event_identity="pinned" if host[0] else "unavailable",
                       runtime_revision=MISSING)
        if key in routes and routes[key] != details:
            failed.add(key)
        routes[key] = details
    safe = [record for key, record in routes.items()
            if key not in failed and record["submission_event_id"] not in failed]
    scope = "bounded or incomplete log" if offset or failed or diagnostic else "available capture log"
    return safe[-10:], scope


def _runtime(store, path):
    loaded = Path(__file__).resolve().parents[1]
    result = dict(packaged=MISSING, installed=MISSING, activated=MISSING)
    try:
        binding = project_binding(store.project)
        if binding is None or binding.parent.parent != store.project or project_root() != store.project:
            return result
        data = json.loads(binding.read_bytes())
        runtime = (store.project / data["runtime_path"]).resolve(strict=True)
        require(runtime.is_relative_to(store.project), "hook runtime outside project")
        source = runtime / path
        require(source.resolve() == source and source.stat().st_size <= MAX_LOG_BYTES,
                "hook runtime source unavailable")
        pin = data["code_sha256"][path]
        require(digest(source.read_bytes()) == pin, "hook runtime source pin changed")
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


def read(store, event):
    """Report source, registration and invocation separately from host receipt."""
    require(event in EVENTS, "unknown hook event")
    path, component = EVENTS[event]
    scope, binding, declared = graph.owner_scope(store)
    require(graph.visible(scope, path), "hook evidence unavailable")
    manifest = graph.selection(store)
    member = manifest["members"].get("inventory", {})
    require(member.get("scope") == declared and member.get("policy_revision") == graph._publication_policy(store, scope),
            "hook evidence requires current inventory scope")
    with graph.open_member(store, manifest, "inventory") as db:
        source = db.execute("SELECT body FROM graph_records WHERE path=? AND kind='source_file'", (path,)).fetchone()
    require(source is not None, "hook evidence unavailable")
    pinned = json.loads(source[0])
    try:
        content = graph.source_bytes(store, scope, path, MAX_LOG_BYTES)
    except (OSError, ValueError):
        content = None
    status = "CURRENT" if content is not None and digest(content) == pinned["source_sha256"] else MISSING
    state = store.snapshot()
    allowed = components.effective(store, state, "hook", component)
    permission = allowed
    registration, configured_owner, runtime = MISSING, MISSING, MISSING
    routes, observation_scope = [], "hook invocation receipt unavailable"
    if permission and event == "SessionStart":
        observed = component_controls.observed_session_hook(store, state)
        permission = observed["effective_permission"]
        registration, configured_owner = observed["registration"], observed["configured_owner"]
        if registration == "attached" and permission is True:
            runtime = observed["expected_router_sha256"]
    elif permission:
        registration = component_controls.observed_hook(store)
        configured_owner = "project" if registration in {"attached", "detached"} else MISSING
        routes, observation_scope = _prompt_routes(store)
    runtime_stages = _runtime(store, path)
    require(graph.owner_scope(store)[1] == binding, "hook evidence access changed during the read")
    require(components.effective(store, store.snapshot(), "hook", component) == allowed,
            "hook authority changed during the read")
    source_digest = runtime_stages.pop("loaded_source_digest", MISSING)
    stages = {"source": status, **runtime_stages, "registered": registration,
              "invoked": "OBSERVED" if routes else MISSING, "host_acknowledged": MISSING}
    return dict(status="FOUND", operation_version="1", capability_id="project-hook-evidence", encoding="json",
                event=event, source=pinned["reference"], snapshot=member["digest"], scope="current project session",
                configured_owner=configured_owner, permission=permission, expected_router_sha256=runtime,
                loaded_source_digest=source_digest,
                stages=stages, first_unverified=next((key for key, value in stages.items() if value == MISSING), None),
                invocation_records=routes, invocation_scope=observation_scope)
