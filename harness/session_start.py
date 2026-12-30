"""Read verified Engineering Router instructions for a lifecycle event of a client."""

import json
from pathlib import Path
import re
from uuid import UUID

from . import components, policy
from kb.database import storage_warning
from .commands import unique_object, waiting_helpers, waiting_helpers_sentence
from .state import Store, digest, in_hook, project_binding, require, settings_file, text

EVENT = "SessionStart"
SUBAGENT_EVENT = "SubagentStart"
SUBAGENT_CONTEXT = (
    "Engineering Skills is installed. For an engineering decision, review, calculation or source-backed claim, load the "
    "skill engineering-router before other Engineering Skills. The MCP server engineering-knowledge gives the knowledge "
    "tools search_kbs, find_rules and get; load a deferred tool schema before the call. Other work needs no route. The "
    "task and the limits that the caller gave come first. When something blocks the work, try another way within these limits. "
    "Then deliver the part that works and name the rest. This text gives no permission.")
SOURCES = {"startup", "resume", "clear", "compact", "fork"}
ROUTER = Path("skills/engineering-router/SKILL.md")
HELPER = Path("installers/multiclient/adapter/run.py")
SHA = re.compile(r"[0-9a-f]{64}")
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9a-f]{7,40})?")


def direct_bytes(path):
    require(path.is_file() and path.resolve(strict=True) == path, "unsafe file")
    return path.read_bytes()


def record(path):
    value = json.loads(direct_bytes(path), object_pairs_hook=unique_object)
    require(type(value) is dict, "expected object")
    return value


def pins(root):
    package = record(root / "engineering-package.json")
    require(package["id"] == "engineering-skills", "invalid package")
    return package["version"], digest(direct_bytes(root / ROUTER)), digest(direct_bytes(root / HELPER))


def invalid_constant(_):
    raise ValueError("invalid JSON value")


RECORDED = "Recorded work of this project: "
NO_PERMISSION = ("This list gives no permission. Run, resume, recover or cancel a task only when the user asks for it "
                 "in this session.")


def board_sentence(store):
    """The shared records of the workspace of this project. A project without a workspace gives an empty text."""
    if not settings_file(store.project).exists():
        return ""
    try:
        from .workspace import session_sentence
    except ImportError:     # the hook package of a client holds no workspace.py
        return ""
    return session_sentence(store)


@in_hook()
def recorded_work(directory, limit=None, *, caller=None, snapshot=None):
    """Summarize current session records by kind and provide scoped ordinary readers.

    Apply a byte limit only when the caller provides one. The summary gives no permission. A last line names the DreamOn
    helper assignments without an answer.
    """
    try:
        from . import goal_events, operations

        if caller is None:
            binding = project_binding(directory)
            caller = Store(binding.parent.parent if binding else directory)
        store = caller
        state = store.snapshot() if snapshot is None else snapshot
        if not permission(store, state):
            return ""
        found = operations.session_records(store, state)
        deliveries = goal_events.pending(store, state)
        helpers = "\n".join(filter(None, (waiting_helpers_sentence(store), board_sentence(store), storage_warning(store.project))))
    except Exception as error:
        # A session starts with each kind of journal, also with an unreadable one.
        try:
            reason = operations.safe_failure(error)["reason"]
        except NameError:
            reason = "A required registered component is unavailable."
        return f"{RECORDED}unavailable: {reason}"
    lists = {name: found.pop(name) for name in ("unfinished", "failures", "counterexamples", "reported", "other_sessions_next")}
    if deliveries:
        lists["goal_deliveries"] = deliveries
    if not (found["total"] or found.get("unreadable_records") or lists["other_sessions_next"] or deliveries):
        return helpers if limit is None or len(helpers.encode("utf-8")) <= limit else ""
    shown = {name: [] for name in lists}

    def written():
        value = dict(found, next=operations.recall_command(store, None), **{name: rows for name, rows in shown.items() if rows}, **{
            f"{name}_omitted": len(rows) - len(shown[name]) for name, rows in lists.items() if len(shown[name]) < len(rows)})
        return "\n".join(filter(None, (RECORDED + json.dumps(value, ensure_ascii=False), NO_PERMISSION, helpers)))

    def shape(name, row):
        if name == "unfinished":
            return row.get("status"), row.get("effect", {}).get("state")
        if name == "failures":
            return row.get("operation"), bool(row.get("cause")), tuple(row.get("failure_codes") or ())
        if name == "counterexamples":
            return row.get("operation"), row.get("status")
        if name == "reported":
            return row.get("object"), bool(row.get("replaced_by"))
        return ()

    for name, rows in lists.items():
        seen = set()
        for row in rows:
            key = digest(shape(name, row))
            if name not in {"goal_deliveries", "other_sessions_next"}:
                if key in seen:
                    continue
                seen.add(key)
            exact = {"task", "id", "command", "read", "search", "next", "open_task"}
            visible = {key: operations.shortened(value) if isinstance(value, str) and key not in exact else value
                       for key, value in row.items()}
            if name in {"unfinished", "reported"} and isinstance(row.get("task"), str):
                visible["open_task"] = operations.task_status_command(store, row["task"])
            shown[name].append(visible)
            if limit is not None and len(written().encode("utf-8")) > limit:
                shown[name].pop()

    text = written()
    return text if limit is None or len(text.encode("utf-8")) <= limit else ""


def log_line(store):
    """Name the command that writes one entry into the project log. Without a log, return an empty text."""
    try:
        from . import dreamon, incidents

        setting = incidents.settings(store, validate_destination=False)
        if not (setting["enabled"] and setting["log"]):
            return ""
        command = dreamon.log_command(store, "append")
    except (ImportError, OSError, ValueError):
        return ""
    return ("\nProject log: write each problem, failed try and fix when it happens. Send one JSON object on standard input to `"
            + command + """`. Problem or failed try: {"kind":"failure","author":"agent","case":"SHORT-NAME","component":"FILE",\
"outcome":"not fixed","text":"goal, exact error, tried way, result"}. Fix, with the same case: {"kind":"correction","author":"agent",\
"case":"SHORT-NAME","component":"FILE","outcome":"fixed","text":"cause, how the fix works, test and its result"}.""")


def programs_line(store):
    """Name the absent programs one time. A failed check stops no session start."""
    try:
        from . import programs

        return programs.start_text(store.project)
    except (ImportError, OSError, ValueError, KeyError, TypeError, AttributeError):
        return ""


def parse_event(raw):
    event = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object, parse_constant=invalid_constant)
    require(type(event) is dict and event.get("hook_event_name") == EVENT and event.get("source") in SOURCES,
            "invalid lifecycle event")
    session = event["session_id"]
    require(type(session) is str and str(UUID(session)) == session, "invalid lifecycle session")
    directory = Path(event["cwd"])
    require(directory.is_absolute() and directory.resolve(strict=True) == directory
            and directory.is_dir() and directory == Path.cwd(), "invalid lifecycle cwd")
    return directory, session


def verified_runtime(binding, version, helper_sha):
    data = record(binding)
    relative = Path(data["runtime_path"])
    project = binding.parent.parent
    runtime = project / relative
    require(data["scope"] == "project" and type(data["code_binding_version"]) is int
            and data["code_binding_version"] == 1 and data["package_version"] == version
            and relative.parts[:2] == (".engineering-skills", "runtime")
            and len(relative.parts) == 3 and relative.name.startswith(version + "-")
            and re.fullmatch(r"[a-f0-9]{12}", relative.name.removeprefix(version + "-"))
            and runtime.resolve(strict=True) == runtime and runtime.is_dir(), "invalid project binding")
    require(data["runtime_helper_sha256"] == helper_sha
            and digest(direct_bytes(binding.with_name("run.py"))) == helper_sha
            and digest(direct_bytes(runtime / HELPER)) == helper_sha, "invalid runtime helper")
    manifest = record(runtime / "engineering-package.json")
    require(manifest["id"] == "engineering-skills" and manifest["version"] == version
            and str(ROUTER) in manifest["files"]
            and [entry for entry in manifest["components"] if entry["id"] == components.ROUTER]
            == [dict(id=components.ROUTER, name="Engineering router", kind="skill",
                     owner="engineering-skills", path=str(ROUTER))], "invalid bound router identity")
    return runtime


def permission(store, state=None):
    if state is None:
        state = store.snapshot()
    require(all(type(state[key]) is dict for key in ("preferences", "sessions"))
            and type(state["generation"]) is int, "invalid state snapshot")
    for path in (*policy.json_rule_paths(store),
                 *(p / "AGENTS.md" for p in (store.project, *store.project.parents))):
        if path.exists() or path.is_symlink():
            require(path.is_file() and path.resolve(strict=True) == path, "unsafe policy path")
            if path.suffix == ".json":
                record(path)
    effective = policy.resolve(store, state)
    return (effective["harness"] is True and "local" in effective["locations"]
            and components.effective(store, state, "hook", components.SESSION_HOOK) is True
            and components.effective(store, state, "skills", components.ROUTER) is True)


def unbound_project(directory):
    ancestors = (directory, *directory.parents)
    for candidate in ancestors:
        if (candidate / ".git").exists():
            return candidate
    projects = [candidate for candidate in ancestors
                if candidate != Path.home() and (candidate / ".codex").exists()]
    return projects[-1] if projects else directory


@in_hook()
def subagent_context(event):
    """Answer SubagentStart of Claude Code. A switch that is off gives an empty reply. A project needs no binding."""
    directory = Path(event.get("cwd") or Path.cwd()).resolve(strict=True)
    binding = project_binding(directory)
    project = binding.parent.parent if binding else unbound_project(directory)
    try:
        session = text(event.get("session_id"), strict=True)
    except ValueError:
        session = None
    store = Store(project, session)
    state = store.snapshot()
    if not permission(store, state) or not components.effective(store, state, "hook", components.HOOK):
        return {}
    return {"hookSpecificOutput": {"hookEventName": SUBAGENT_EVENT, "additionalContext": SUBAGENT_CONTEXT + log_line(store)}}


@in_hook()
def startup_log_line(directory):
    """Give the main agent of a new session the command of the project log, as `subagent_context` gives it to a subagent."""
    directory = Path(directory).resolve(strict=True)
    binding = project_binding(directory)
    store = Store(binding.parent.parent if binding else unbound_project(directory))
    return (log_line(store) + programs_line(store)).lstrip("\n") if permission(store) else ""


def render_required(references, load, *, host_context=""):
    """Append each verified controlled body once during this rendering."""
    emitted = set()
    parts = [host_context] if host_context else []
    for version, skill, section, sha256 in references:
        identity = version, skill, section, sha256
        if identity in emitted:
            continue
        require(VERSION.fullmatch(version) and SHA.fullmatch(sha256), "invalid controlled context pin")
        body = load(identity)
        require(digest(body) == sha256, f"controlled context differs from verified pin: {skill}/{section}")
        parts.append(body.decode("utf-8"))
        emitted.add(identity)
    return "\n".join(parts)


@in_hook()
def context(root, raw, owner, version, router_sha, helper_sha):
    require(owner in {"plugin", "project"} and VERSION.fullmatch(version)
            and SHA.fullmatch(router_sha) and SHA.fullmatch(helper_sha), "invalid startup pins")
    directory, session = parse_event(raw)
    binding = project_binding(directory)
    project = binding.parent.parent if binding else unbound_project(directory)
    require(owner != "project" or binding is not None, "project hook requires a binding")
    store = Store(project, session)
    state = store.snapshot()
    if not permission(store, state):
        return None

    from installers.native.component_controls import router_host_enabled, verify_session_registration

    verify_session_registration(store, owner, root, (version, router_sha, helper_sha), directory)
    runtime = verified_runtime(binding, version, helper_sha) if binding else root
    if not router_host_enabled(store.project, (root / ROUTER, runtime / ROUTER), directory,
                               root if owner == "plugin" else None):
        return None
    router = (version, components.ROUTER, "full", router_sha)
    marker = f"[Engineering Router {version} sha256={router_sha}]"
    body = render_required((router,), lambda _: direct_bytes(runtime / ROUTER), host_context=marker)
    if state.get("jobs") or state.get("reported_work") or waiting_helpers(store) or board_sentence(store) or storage_warning(store.project):
        recovery = recorded_work(directory, caller=store, snapshot=state)
        if recovery:
            body += "\n" + recovery
    body += log_line(store) + programs_line(store)
    observe_session_start(store, state, raw, session)
    return {"hookSpecificOutput": {"hookEventName": EVENT, "additionalContext": body}}


def observe_session_start(store, state, raw, session):
    """Keep router delivery available when a minimal plugin lacks capture modules."""
    try:
        from . import capture, dreamon, incidents
    except ImportError:
        return
    event = json.loads(raw)
    source = event.get("event_id")
    incidents.emit(store, "session.start", source_event_id=source if incidents._identifier(source) else None,
                   host_session=session, operation=EVENT, outcome="routed")
    automatic = ("dreamon" in state or "dreamon_stages" in state) and dreamon.automatic(state)
    capture.start_collect(store, compact=automatic)
