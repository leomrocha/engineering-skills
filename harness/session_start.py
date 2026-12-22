"""Read verified Engineering Router instructions for a Codex lifecycle event."""

import json
from pathlib import Path
import re
from uuid import UUID

from . import components, policy
from .commands import unique_object
from .state import Store, digest, project_binding, require

EVENT = "SessionStart"
SOURCES = {"startup", "resume", "clear", "compact", "fork"}
ROUTER = Path("skills/engineering-router/SKILL.md")
HELPER = Path("installers/multiclient/adapter/run.py")
SHA = re.compile(r"[0-9a-f]{64}")
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")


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


def context(root, raw, owner, version, router_sha, helper_sha):
    require(owner in {"plugin", "project"} and VERSION.fullmatch(version)
            and SHA.fullmatch(router_sha) and SHA.fullmatch(helper_sha), "invalid startup pins")
    directory, session = parse_event(raw)
    binding = project_binding(directory)
    project = binding.parent.parent if binding else unbound_project(directory)
    require(owner != "project" or binding is not None, "project hook requires a binding")
    store = Store(project, session)
    if not permission(store):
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
    return {"hookSpecificOutput": {"hookEventName": EVENT, "additionalContext": body}}
