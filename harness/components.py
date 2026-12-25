"""Resolve project component preferences and their installed skill identities."""

import json
from pathlib import Path

from . import commands, policy
from .state import digest, require

ROOT = Path(__file__).resolve().parents[1]
HOOK = "prompt-router"
SESSION_HOOK = "session-router"
HOOKS = (HOOK, SESSION_HOOK)
ACTIONS = "engineering-actions"
KNOWLEDGE = "engineering-knowledge"
MCP = (ACTIONS, KNOWLEDGE)
CAD_OWNER = "cad-ocs-engineering"
TOLERANCE_READERS = {"fit"}
ROUTER = "engineering-router"
KNOWLEDGE_SEARCH = "knowledge-search"
HOST_ONLY = {"knowledge-curation", "verified-improvement"}


def scope_preferences(state, session):
    preferences = state.get("components", {})
    return preferences.get("sessions", {}).get(session, {}) if session else preferences.get("project", {})


def settings(state, group, session):
    return scope_preferences(state, session).get(group, {})


def configured_rules(store):
    result = {}
    for original in policy.json_rule_paths(store):
        path = original.with_name("component-policy.json")
        if not path.exists() and not path.is_symlink():
            continue
        require(path.resolve() == path and path.is_file(), "invalid component policy path")
        record = json.loads(path.read_bytes(), object_pairs_hook=commands.unique_object)
        require(type(record) is dict and record.keys() == {"components"}, "invalid component policy")
        groups = record["components"]
        require(type(groups) is dict and groups.keys() <= {"skills", "hook", "mcp"},
                "invalid component policy groups")
        for group, values in groups.items():
            require(type(values) is dict, "invalid component policy preferences")
            for key, enabled in values.items():
                require(commands.IDENTIFIER.fullmatch(key) and type(enabled) is bool,
                        "invalid component policy preference")
                if group == "hook":
                    require(key in HOOKS, "unknown hook policy component")
                if group == "mcp":
                    require(key in MCP, "unknown MCP policy component")
                identity = (group, key)
                if identity in result:
                    require(result[identity][0] == enabled, "conflicting mandatory component rules")
                source = "system component policy" if original == policy.SYSTEM_POLICY else "project component policy"
                result[identity] = (enabled, source)
    return result


def requested(state, store, group, key):
    return settings(state, group, store.session).get(key, settings(state, group, None).get(key, True))


def effective(store, state, group, key):
    return configured_rules(store).get((group, key), (requested(state, store, group, key), None))[0]


def installed_cad(project, *, selected=None, errors=None, include_path=False):
    """Read CAD skill manifests attributed by local installation registries."""
    registries = (
        ("project", project / "skills-lock.json", project / ".agents/skills", "tree_sha256"),
        ("user", Path.home() / ".agents/.skill-lock.json", Path.home() / ".agents/skills", "skillFolderHash"),
    )
    result = {}
    duplicates = set()
    for source, registry, skill_root, pin in registries:
        if not registry.exists() and not registry.is_symlink():
            continue
        try:
            require(registry.is_file() and registry.resolve() == registry, "invalid registry path")
            lock = json.loads(registry.read_bytes(), object_pairs_hook=commands.unique_object)
            require(type(lock) is dict and type(lock.get("skills")) is dict, "invalid registry schema")
        except (ValueError, OSError):
            if errors is not None:
                errors.append(dict(source=source, id=None, reason="Invalid CAD skill registry"))
            continue
        for key, row in lock["skills"].items():
            if selected is not None and key != selected:
                continue
            if not key.startswith("cad-") and key != "material-catalogue":
                continue
            if not commands.IDENTIFIER.fullmatch(key) or "/" in key or ":" in key:
                continue
            path = skill_root / key / "package-manifest.json"
            try:
                require(type(row) is dict and row.get("sourceType") == "local"
                        and isinstance(row.get("source"), str) and row["source"]
                        and isinstance(row.get(pin), str), "unowned CAD package")
                require(path.is_file() and path.resolve() == path, "unowned CAD package")
                package = json.loads(path.read_bytes(), object_pairs_hook=commands.unique_object)
                require(type(package) is dict and package.get("skill") == key
                        and type(package.get("files")) is dict, "unowned CAD package")
                if pin == "skillFolderHash":
                    from installers.native.activate_local import package as installed_package, skill_hash

                    observed = skill_hash(installed_package(path.parent))
                else:
                    from installers.multiclient.adapter.bind_runtime import tree_hash

                    observed = tree_hash(path.parent)
                require(observed == row[pin], "unverified CAD package")
            except (ImportError, ValueError, KeyError, TypeError, OSError):
                if errors is not None:
                    errors.append(dict(source=source, id=key, reason="Unverified CAD skill record"))
                continue
            if key in result or key in duplicates:
                duplicates.add(key)
                result.pop(key, None)
                if errors is not None:
                    errors.append(dict(source=source, id=key, reason="Duplicate installed skill"))
                continue
            result[key] = dict(owner=key, version=package.get("version", row[pin]),
                               access="HARNESS" if key == CAD_OWNER else "HOST_ONLY")
            if include_path:
                result[key]["manifest_path"] = path
    return result


def active_cad_owner(state):
    from . import registry
    from .procedure import CAD_OPERATIONS

    for operation in state["active"]:
        name = operation.removeprefix("cad-")
        if operation != f"cad-{name}" or name not in CAD_OPERATIONS:
            continue
        try:
            revision, snapshot = registry.snapshot_for(state, operation)
        except (ValueError, KeyError, TypeError):
            continue
        reader = snapshot["contract"].get("cad_reader")
        if type(reader) is dict and reader.get("operation") == name:
            return dict(owner=CAD_OWNER, version=reader["revision"], access="HARNESS")
    return None


def skill_map(store, state, *, include_cad=True, selected=None, errors=None):
    manifest = json.loads((ROOT / "engineering-package.json").read_bytes(),
                          object_pairs_hook=commands.unique_object)
    require(manifest["format_version"] == 1, "unsupported skill map version")
    result = {}
    for row in manifest["components"]:
        if row["kind"] != "skill":
            continue
        key = row["id"]
        require(key not in result, f"duplicate installed skill {key}")
        require(row["owner"] == manifest["id"], f"unowned skill {key}")
        result[key] = dict(owner=row["owner"], version=manifest["version"],
                           access="HOST_ONLY" if key in HOST_ONLY else "HARNESS")
    if include_cad and selected not in result:
        result.update(installed_cad(store.project, selected=selected, errors=errors))
        if selected in (None, CAD_OWNER):
            owner = active_cad_owner(state)
            if owner is not None:
                result[CAD_OWNER] = owner
    return result


def require_skills(store, state, *keys, trusted=()):
    registered = skill_map(store, state, include_cad=False)
    rules = configured_rules(store)
    for key in dict.fromkeys(keys):
        enabled = rules.get(("skills", key), (requested(state, store, "skills", key), None))[0]
        require(enabled, f"required skill is disabled: {key}")
        if key not in registered and key not in trusted and key.startswith("cad-"):
            registered.update(skill_map(store, state, selected=key))
        require(key in registered or key in trusted, f"missing required skill: {key}")


def reader_skills(operation):
    """Return the components that a CAD reader operation needs. Another operation needs none of them."""
    from .procedure import CAD_OPERATIONS

    require(isinstance(operation, str), "operation: expected text")
    name = operation.removeprefix("cad-")
    if operation == name or name not in CAD_OPERATIONS:
        return ()
    return ("feature-tolerances", CAD_OWNER) if name in TOLERANCE_READERS else (CAD_OWNER,)


def require_reader(store, state, operation, *, reviewed=False):
    if required := reader_skills(operation):
        require_skills(store, state, *required, trusted=(CAD_OWNER,) if reviewed else ())


def skill_gaps(store, state, keys, *, trusted=()):
    """Return the reason of a disabled component and the reason of a missing component. None states no gap."""
    registered = set(skill_map(store, state, include_cad=False)) | set(trusted)
    disabled = [key for key in keys if not effective(store, state, "skills", key)]
    missing = [key for key in keys if key not in registered
               and not (key.startswith("cad-") and key in skill_map(store, state, selected=key))]
    return ("required skill is disabled: " + " and ".join(disabled) if disabled else None,
            "missing required skill: " + " and ".join(missing) if missing else None)


def components_for(store, state, group, key=None, *, errors=None):
    if group == "skills":
        return skill_map(store, state, selected=key, errors=errors)
    keys = MCP if group == "mcp" else HOOKS
    return {key: dict(owner="engineering-skills", access="HARNESS") for key in keys}


def describe(store, state, group, key=None):
    errors = []
    records = components_for(store, state, group, key, errors=errors)
    if key is not None:
        if key not in records and errors and (key.startswith("cad-") or key == "material-catalogue"):
            return dict(status="BLOCKED", component=group, entries=[], changed=False,
                        affected_sessions=[], registry_errors=errors)
        require(key in records, f"unknown {group} component: {key}")
        records = {key: records[key]}
    rules = configured_rules(store)
    result = []
    for key, record in records.items():
        wanted = requested(state, store, group, key)
        allowed, restriction = rules.get((group, key), (wanted, None))
        turn_on = f"{commands.slash(group)} enable {key}"
        mode = None
        if group == "hook":
            turn_on = f"{commands.slash(group)} on"
            mode = "routing" if allowed else "controls-only"
            if key == SESSION_HOOK:
                turn_on = f"{commands.slash(group)} session on. Use a fresh session to discard existing context."
                mode = "injection-enabled" if allowed else "injection-disabled"
        elif record["access"] == "HOST_ONLY":
            turn_on = "Use the host's supported skill setting."
        elif group == "mcp" and allowed:
            turn_on = "Refresh tool discovery or reconnect if the client caches the list."
        result.append(dict(id=key, **record, requested=wanted, effective=allowed,
                           restriction=restriction, scope="session" if store.session else "project",
                           observation="UNKNOWN", mode=mode, recovery=turn_on))
    response = dict(status="OK", component=group, entries=result, changed=False, affected_sessions=[])
    if group == "skills":
        response["registry_errors"] = errors
    return response


def preference_key(command):
    return (command.argument or HOOK) if command.family == "hook" else command.argument


def affected_sessions(store, state, group, key):
    if store.session:
        return []
    if group in {"skills", "hook", "mcp"}:
        return sorted(session for session in state.get("components", {}).get("sessions", {})
                      if key in settings(state, group, session))
    return sorted(session for session, values in state["sessions"].items() if key in values)


def change(store, state, command):
    group = command.family
    key = preference_key(command)
    current = describe(store, state, group, key)
    if current["status"] == "BLOCKED":
        return current
    if current["entries"][0]["access"] == "HOST_ONLY":
        return dict(current, status="HOST_ONLY")
    enabled = command.action in {"on", "enable"}
    overrides = affected_sessions(store, state, group, key)
    before = scope_preferences(state, store.session).get(group, {}).get(key)
    inherited = requested(state, store, group, key)
    changed = bool(overrides or inherited != enabled or (store.session and before is None and not enabled))
    if changed:
        root = state.setdefault("components", {})
        target = (root.setdefault("sessions", {}).setdefault(store.session, {})
                  if store.session else root.setdefault("project", {}))
        target.setdefault(group, {})[key] = enabled
        for session in overrides:
            root["sessions"][session][group].pop(key)
        state["component_generation"] = state.get("component_generation", 0) + 1
    return dict(describe(store, state, group, key), changed=changed, affected_sessions=overrides)


def preview_revision(store, state, command=None):
    rules = sorted((group, key, enabled, source)
                   for (group, key), (enabled, source) in configured_rules(store).items())
    selected = (components_for(store, state, "skills", command.argument).get(command.argument)
                if command is not None and command.family == "skills" else None)
    effective = policy.resolve(store, state)
    return digest([store.actor, store.key, store.session, effective["revision"], effective["vpn"], effective["vpn_confirmed"],
                   state.get("component_generation", 0), rules, selected])
