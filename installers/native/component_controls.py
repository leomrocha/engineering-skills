"""Preview and reverse owned Codex host settings from the operator terminal."""

from copy import deepcopy
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sys
import tomllib

from harness.commands import parse, slash, unique_object
from harness.components import MCP, SESSION_HOOK
from harness.state import digest, private, require, save
from installers.multiclient.adapter.bind_runtime import tree_hash
from . import activate_local as local


PLUGIN = "engineering-skills@engineering-local"
ENGINEERING_PLUGIN_PREFIX = "engineering-skills@"
LOCK_VERSION = 2
HOOK_EVENT = "UserPromptSubmit"
SESSION_EVENT = "SessionStart"
SHA = re.compile(r"[0-9a-f]{64}")
SKILL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
HEADER = re.compile(r"(?m)^[ \t]*(\[\[[^\r\n]+?\]\]|\[[^\r\n]+?\])[ \t]*(?:#[^\r\n]*)?$")
ENABLED = re.compile(r"(?m)^([ \t]*enabled[ \t]*=[ \t]*)(?:true|false)([ \t]*(?:#[^\r\n]*)?)$")
JSON = json.JSONDecoder(object_pairs_hook=unique_object)


@dataclass(frozen=True)
class Edit:
    path: Path
    before: bytes | None
    after: bytes | None
    mode: int | None
    group: str
    action: str
    key: str
    guards: dict
    deltas: list | None = None


def info(data, mode):
    return [digest(data), mode] if data is not None else None


def read_config(path):
    raw, mode = local.direct(path)
    try:
        return raw, mode, tomllib.loads((raw or b"").decode("utf-8"))
    except (UnicodeError, tomllib.TOMLDecodeError) as exc:
        raise ValueError("invalid Codex configuration") from exc


def read_json(path):
    raw, mode = local.direct(path)
    require(raw is not None, "host ownership record is unavailable")
    return raw, mode, JSON.decode(raw.decode("utf-8"))


def profile_config():
    home = Path.home()
    profile = Path(os.environ.get("CODEX_HOME", str(home / ".codex")))
    require(profile.is_absolute() and profile.resolve() == profile and profile.is_relative_to(home)
            and profile != home, "select a direct Codex profile inside the operator home")
    return profile / "config.toml"


def host_result(store, group, action, key, status, **fields):
    return dict(status=status, component=group, action=action, id=key, scope="project",
                projects=[str(store.project)], **fields)


def unavailable(store, command, reason, *, wider=False):
    key = command.argument or "prompt-router"
    return host_result(
        store, command.family, command.action, key, "UNSUPPORTED", reason=reason,
        user_wide=wider, recovery="Use Codex client settings or the project control.",
    )


def current_record(store):
    return store.base / "host-controls"


def read_receipt(store, approval):
    require(SHA.fullmatch(approval), "invalid host approval digest")
    raw, mode, value = read_json(current_record(store) / (approval + ".json"))
    require(mode == 0o600 and digest(value) == approval and value["user"] == store.actor
            and value["project"] == str(store.project) and value["scope"] == "project",
            "host receipt belongs to a different project or operator")
    return value


def delta(before, after):
    """Keep only the changed syntax and guard both complete file revisions."""
    before, after = (before or b"").decode("utf-8"), (after or b"").decode("utf-8")
    prefix = 0
    while prefix < min(len(before), len(after)) and before[prefix] == after[prefix]:
        prefix += 1
    end = 0
    while (end < min(len(before), len(after)) - prefix
           and before[len(before) - 1 - end] == after[len(after) - 1 - end]):
        end += 1
    return dict(start=len(before[:prefix].encode("utf-8")),
                removed=before[prefix:len(before) - end], added=after[prefix:len(after) - end])


def plan_record(store, edit):
    return dict(
        schema=1, user=store.actor, project=str(store.project), scope="project",
        path=str(edit.path), group=edit.group, action=edit.action, key=edit.key,
        before=info(edit.before, edit.mode), after=info(edit.after, edit.mode),
        guards=edit.guards,
        **({"deltas": edit.deltas} if edit.deltas else {"delta": delta(edit.before, edit.after)}),
    )


def reverse_deltas(edits):
    return [dict(start=edit["start"], removed=edit["added"], added=edit["removed"]) for edit in reversed(edits)]


def apply_deltas(raw, edits):
    result = raw or b""
    for edit in edits:
        start = edit["start"]
        removed = edit["removed"].encode("utf-8")
        added = edit["added"].encode("utf-8")
        require(result[start:start + len(removed)] == removed, "owned host setting changed")
        result = result[:start] + added + result[start + len(removed):]
    return result


def recover_bytes(raw, record):
    edits = record["deltas"] if "deltas" in record else [record["delta"]]
    result = apply_deltas(raw, reverse_deltas(edits))
    if record["before"] is None:
        result = None
    mode = record["before"][1] if record["before"] is not None else None
    require(info(result, mode) == record["before"], "host restoration digest mismatch")
    return result, mode


def space(source, pos):
    while pos < len(source) and source[pos].isspace():
        pos += 1
    return pos


def json_field(source, pos, key):
    """Find a member value in a decoded direct JSON object."""
    pos = space(source, pos)
    require(source[pos] == "{", "invalid owned hook object")
    pos = space(source, pos + 1)
    while source[pos] != "}":
        name, end = JSON.raw_decode(source, pos)
        value = space(source, space(source, end) + 1)
        if name == key:
            return value
        _, end = JSON.raw_decode(source, value)
        pos = space(source, end)
        if source[pos] != ",":
            break
        pos = space(source, pos + 1)
    raise ValueError("missing owned hook field")


def array_members(source, pos):
    pos = space(source, pos)
    require(source[pos] == "[", "invalid owned hook list")
    result = []
    pos = space(source, pos + 1)
    while source[pos] != "]":
        _, end = JSON.raw_decode(source, pos)
        result.append((pos, end))
        pos = space(source, end)
        if source[pos] != ",":
            break
        pos = space(source, pos + 1)
    return result


def drop_array_item(source, members, index):
    start, end = members[index]
    if index + 1 < len(members):
        end = members[index + 1][0]
    elif index:
        start = members[index - 1][1]
    return source[:start] + source[end:]


def hook_groups(config, event=HOOK_EVENT):
    require(type(config) is dict and type(config.get("hooks", {})) is dict,
            "invalid hook configuration")
    entries = config.get("hooks", {}).get(event, [])
    require(type(entries) is list and all(
        type(group) is dict and type(group.get("hooks")) is list
        and all(type(handler) is dict for handler in group["hooks"])
        for group in entries
    ), f"invalid {event} hook configuration")
    return entries


def handler_positions(config, handler, event=HOOK_EVENT):
    return [(g, h) for g, group in enumerate(hook_groups(config, event))
            for h, candidate in enumerate(group["hooks"]) if candidate == handler]


def detach_hook(raw, prior, position, event_name=HOOK_EVENT):
    source = raw.decode("utf-8")
    event = json_field(source, json_field(source, 0, "hooks"), event_name)
    groups = array_members(source, event)
    group, handler = position
    nested = array_members(source, json_field(source, groups[group][0], "hooks"))
    after = drop_array_item(source, nested, handler) if len(nested) > 1 else drop_array_item(source, groups, group)
    expected = deepcopy(prior)
    selected = expected["hooks"][event_name]
    if len(nested) > 1:
        selected[group]["hooks"].pop(handler)
    else:
        selected.pop(group)
    require(JSON.decode(after) == expected, "unrelated hook content would change")
    return after.encode("utf-8")


def has_matching_hook(config, command, event=HOOK_EVENT):
    return any(item.get("command") == command
               for group in hook_groups(config, event) for item in group["hooks"])


def enabled_engineering_marketplaces(layers):
    marketplaces = set()
    for layer in layers:
        plugins = layer.get("plugins", {})
        require(type(plugins) is dict, "invalid Codex plugin registrations")
        for plugin_id, registration in plugins.items():
            if not plugin_id.startswith(ENGINEERING_PLUGIN_PREFIX):
                continue
            require(type(registration) is dict and type(registration.get("enabled", False)) is bool,
                    "invalid Engineering Skills plugin registration")
            if registration.get("enabled", False):
                marketplace = plugin_id.removeprefix(ENGINEERING_PLUGIN_PREFIX)
                require(SKILL.fullmatch(marketplace), "invalid Engineering Skills marketplace name")
                marketplaces.add(marketplace)
    return sorted(marketplaces)


def plugin_hook_possible(profile, marketplace, event=HOOK_EVENT):
    cache = profile / "plugins/cache" / marketplace / "engineering-skills"
    require(cache.resolve() == cache, "invalid Engineering Skills plugin cache path")
    versions = sorted(cache.glob("*/.codex-plugin/plugin.json"))
    if not versions:
        return True
    for manifest_path in versions:
        _, _, manifest = read_json(manifest_path)
        require(type(manifest) is dict, "invalid Codex plugin manifest")
        if manifest.get("name") != "engineering-skills":
            return True
        rel = Path(manifest.get("hooks", "./hooks/hooks.json"))
        require(not rel.is_absolute() and ".." not in rel.parts, "invalid Codex plugin hooks path")
        hook_path = manifest_path.parent.parent / rel
        if hook_path.exists() or hook_path.is_symlink():
            _, _, spec = read_json(hook_path)
            if any(group["hooks"] for group in hook_groups(spec, event)):
                return True
    return False


def session_handler_positions(config, handler=None):
    handlers = [(g, h, candidate) for g, group in enumerate(hook_groups(config, SESSION_EVENT))
                for h, candidate in enumerate(group["hooks"])]
    return [(g, h) for g, h, candidate in handlers
            if candidate == handler or "codex_session_start.py" in candidate.get("command", "")]


def project_config_dirs(project, cwd=None):
    if cwd is None:
        return (project,)
    require(cwd.is_relative_to(project), "Codex cwd escapes the project")
    parts = cwd.relative_to(project).parts
    return (project, *(project.joinpath(*parts[:end]) for end in range(1, len(parts) + 1)))


def codex_layers(project, cwd=None):
    paths = (profile_config(), *(p / ".codex/config.toml" for p in project_config_dirs(project, cwd)))
    return [(path, read_config(path)[2]) for path in paths]


def enabled_plugin_manifests(profile, layers, active_root=None):
    combined = {}
    for config in layers:
        require(not config.get("profile"), "Codex profile overlay is unresolved")
        plugins = config.get("plugins", {})
        require(type(plugins) is dict, "invalid Codex plugin settings")
        for key, entry in plugins.items():
            if key.startswith(ENGINEERING_PLUGIN_PREFIX):
                require(type(entry) is dict, "invalid Engineering Skills plugin registration")
                combined[key] = {**combined.get(key, {}), **entry}
    require(all("enabled" in entry for entry in combined.values()), "unresolved Codex plugin enable setting")
    for marketplace in enabled_engineering_marketplaces([{"plugins": combined}]):
        cache = profile / "plugins/cache" / marketplace / "engineering-skills"
        require(cache.resolve() == cache, "invalid Codex plugin cache path")
        manifests = sorted(cache.glob("*/.codex-plugin/plugin.json"))
        if active_root is not None and active_root.parent == cache:
            manifests = [path for path in manifests if path.parent.parent == active_root]
        require(manifests, "unresolved Codex plugin version")
        yield from manifests


def enabled_session_plugins(profile, layers, active_root=None):
    paths = []
    for manifest_path in enabled_plugin_manifests(profile, layers, active_root):
        _, _, manifest = read_json(manifest_path)
        require(manifest["name"] == "engineering-skills", "invalid engineering plugin identity")
        root = manifest_path.parent.parent
        rel = Path(manifest.get("hooks", "./hooks/hooks.json"))
        require(not rel.is_absolute() and ".." not in rel.parts, "invalid Codex plugin hook path")
        hooks = root / rel
        if hooks.exists() or hooks.is_symlink():
            _, _, spec = read_json(hooks)
            if session_handler_positions(spec):
                require(len(session_handler_positions(spec)) == 1, "duplicate plugin SessionStart owners")
                paths.append(hooks)
    return paths


def session_locations(project, cwd=None, active_root=None):
    profile = profile_config()
    layers = codex_layers(project, cwd)
    others = enabled_session_plugins(profile.parent, [spec for _, spec in layers], active_root)
    for path, config in layers:
        if session_handler_positions(config):
            others.append(path)
    folders = (profile.parent, *(p / ".codex" for p in project_config_dirs(project, cwd)[1:]))
    for folder in folders:
        hooks = folder / "hooks.json"
        if hooks.exists() or hooks.is_symlink():
            _, _, config = read_json(hooks)
            if session_handler_positions(config):
                others.append(hooks)
    target = project / ".codex/hooks.json"
    _, _, config = optional_json(target)
    return target, config, others


def optional_json(path):
    raw, mode = local.direct(path)
    return raw, mode, JSON.decode(raw.decode()) if raw is not None else {"hooks": {}}


def ensure_no_other_session_hooks(project, previous):
    target, config, others = session_locations(project)
    require(not others, f"SessionStart ownership conflict: {target} and {others[0]}" if others else "")
    require(session_handler_positions(config) == (handler_positions(config, previous, SESSION_EVENT) if previous else [])
            and len(session_handler_positions(config)) <= 1, "ambiguous project SessionStart registration")


def router_host_enabled(project, router_paths, cwd=None, active_root=None):
    profile = profile_config()
    paths = {*router_paths, project / ".agents/skills/engineering-router/SKILL.md",
             Path.home() / ".agents/skills/engineering-router/SKILL.md"}
    layers = codex_layers(project, cwd)
    paths.update(manifest.parent.parent / "skills/engineering-router/SKILL.md"
                 for manifest in enabled_plugin_manifests(profile.parent, [spec for _, spec in layers], active_root))
    settings = {}
    for _, data in layers:
        require(not data.get("profile"), "Codex profile overlay is unresolved")
        skills = data.get("skills", {})
        require(type(skills) is dict and type(skills.get("config", [])) is list, "invalid host skill settings")
        seen = set()
        for entry in skills.get("config", []):
            path = Path(entry["path"]).expanduser()
            require(path.is_absolute() and type(entry.get("enabled", True)) is bool
                    and path not in seen, "ambiguous host skill setting")
            seen.add(path)
            settings[path] = entry.get("enabled", True)
    return all(settings.get(path, True) for path in paths)


def verify_session_registration(store, owner, root, pins, cwd=None):
    _, config, others = session_locations(store.project, cwd, root if owner == "plugin" else None)
    if owner == "project":
        raw, mode, receipt = read_json(store.project / local.SESSION_OWNER)
        require(raw is not None and mode == 0o600 and local.verify_session_ownership(store.project, receipt) == (root, pins),
                "project SessionStart receipt differs from the invoked command")
        require(not others and len(session_handler_positions(config, receipt["handler"])) == 1
                and len(handler_positions(config, receipt["handler"], SESSION_EVENT)) == 1,
                "project SessionStart ownership is unresolved")
    else:
        require(len(others) == 1 and others[0].is_relative_to(root) and not session_handler_positions(config),
                "plugin SessionStart ownership is unresolved")
        _, _, manifest = read_json(root / ".codex-plugin/plugin.json")
        _, _, spec = read_json(others[0])
        require(manifest.get("version") == pins[0], "plugin SessionStart version is unresolved")
        require(len(handler_positions(spec, local.session_handler(root, owner, pins), SESSION_EVENT)) == 1,
                "plugin SessionStart command is unresolved")


def json_members(source, obj):
    """Return each direct member name and its exclusive value end."""
    pos = space(source, space(source, obj) + 1)
    while source[pos] != "}":
        name, key_end = JSON.raw_decode(source, pos)
        _, end = JSON.raw_decode(source, space(source, space(source, key_end) + 1))
        yield name, end
        pos = space(source, end)
        if source[pos] != ",":
            break
        pos = space(source, pos + 1)


def insert_json_member(source, obj, key, value):
    start = space(source, obj) + 1
    fields = list(json_members(source, obj))
    end = fields[-1][1] if fields else start
    member = json.dumps(key) + ": " + json.dumps(value)
    return source[:end] + (", " if fields else "") + member + source[end:]


def add_hook(raw, event, handler, previous=None):
    group = {"hooks": [handler]}
    if raw is None:
        return (json.dumps({"hooks": {event: [group]}}, indent=2) + "\n").encode()
    source = raw.decode("utf-8")
    config = JSON.decode(source)
    entries = hook_groups(config, event)
    expected = deepcopy(config)
    expected_hooks = expected.setdefault("hooks", {})
    if previous:
        matches = handler_positions(config, previous, event)
        require(len(matches) == 1, "restore the detached hook before upgrading")
        g, h = matches[0]
        if handler == previous:
            return raw
        start = json_field(source, json_field(source, 0, "hooks"), event)
        group_start = array_members(source, start)[g][0]
        member = array_members(source, json_field(source, group_start, "hooks"))[h]
        after = source[:member[0]] + json.dumps(handler) + source[member[1]:]
        expected_hooks[event][g]["hooks"][h] = handler
    elif "hooks" not in config:
        after = insert_json_member(source, 0, "hooks", {event: [group]})
        expected_hooks[event] = [group]
    elif event not in config["hooks"]:
        after = insert_json_member(source, json_field(source, 0, "hooks"), event, [group])
        expected_hooks[event] = [group]
    else:
        start = json_field(source, json_field(source, 0, "hooks"), event)
        members = array_members(source, start)
        index = members[-1][1] if members else space(source, start) + 1
        after = source[:index] + (", " if entries else "") + json.dumps(group) + source[index:]
        expected_hooks[event].append(group)
    require(JSON.decode(after) == expected, "unrelated hook content would change")
    return after.encode()


def add_session_hook(raw, handler, previous=None):
    return add_hook(raw, SESSION_EVENT, handler, previous)


def startup_rebase(project, raw, mode, expected):
    """Prove that removing the native installer insertion recovers the exact receipt bytes."""
    if raw is None or expected is None or mode != expected[1]:
        return None
    prior, receipt_mode, owner = optional_json(project / local.SESSION_OWNER)
    if prior is None:
        return None
    require(receipt_mode == 0o600, "invalid project SessionStart receipt mode")
    local.verify_session_ownership(project, owner)
    handler = owner["handler"]
    source = raw.decode("utf-8")
    config = JSON.decode(source)
    entries = hook_groups(config, SESSION_EVENT)
    if not entries or entries[-1] != {"hooks": [handler]}:
        return None
    matches = handler_positions(config, handler, SESSION_EVENT)
    if matches != [(len(entries) - 1, 0)]:
        return None
    candidates = [detach_hook(raw, config, matches[0], SESSION_EVENT)]
    hooks = json_field(source, 0, "hooks")
    fields = list(json_members(source, hooks))
    if len(entries) == 1 and len(fields) > 1 and fields[-1][0] == SESSION_EVENT:
        candidates.append((source[:fields[-2][1]] + source[fields[-1][1]:]).encode())
    for candidate in candidates:
        if info(candidate, mode) == expected and add_session_hook(candidate, handler) == raw:
            return candidate, handler
    return None


def recover_hook_bytes(store, raw, mode, record, message):
    if info(raw, mode) == record["after"]:
        return recover_bytes(raw, record)
    rebased = startup_rebase(store.project, raw, mode, record["after"]) if record["key"] == "prompt-router" else None
    require(rebased is not None, message)
    candidate, handler = rebased
    restored, restored_mode = recover_bytes(candidate, record)
    return add_session_hook(restored, handler), restored_mode


def hook_target(session):
    return ((SESSION_EVENT, local.SESSION_OWNER, "session-hook-detach.json", SESSION_HOOK) if session
            else (HOOK_EVENT, local.HOOK_OWNER, "hook-detach.json", "prompt-router"))


def hook_edit(store, command, common, project_config):
    project = store.project
    session = command.argument == SESSION_HOOK
    event, owner_rel, pointer_name, key = hook_target(session)
    owner_path = project / owner_rel
    owner_raw, owner_mode = local.direct(owner_path)
    profile = profile_config().parent
    layers = (common[2], project_config[2])
    owner = JSON.decode(owner_raw.decode("utf-8")) if owner_raw is not None else None
    if owner is not None:
        require(owner_mode == 0o600, "project hook has no installer ownership record")
        if session:
            local.verify_session_ownership(project, owner)
            ensure_no_other_session_hooks(project, owner["handler"])
        else:
            local.verify_hook_ownership(project, owner)
    events = local.hook_events(owner) if owner else (event,)
    if command.action == "attach" or owner is None:
        for marketplace in enabled_engineering_marketplaces(layers):
            if any(plugin_hook_possible(profile, marketplace, name) for name in events):
                return unavailable(store, command, "Review the plugin-owned hook in Codex /hooks.", wider=True)
    require(owner is not None, "project hook has no installer ownership record")
    handler = owner["handler"]
    require(not any(has_matching_hook(config, handler["command"], name) for config in layers for name in events),
            "an inline Codex hook duplicates the project handler")
    guards = {str(owner_path): info(owner_raw, owner_mode)}
    if command.action == "attach":
        profile_hook = profile / "hooks.json"
        profile_raw, profile_mode = local.direct(profile_hook)
        if profile_raw is not None:
            profile_config_data = JSON.decode(profile_raw.decode("utf-8"))
            require(not any(has_matching_hook(profile_config_data, handler["command"], name) for name in events),
                    "a profile Codex hook duplicates the project handler")
        guards[str(profile_hook)] = info(profile_raw, profile_mode)
    target = project / ".codex/hooks.json"
    raw, mode, config = read_json(target)
    matches = {name: handler_positions(config, handler, name) for name in events}
    require(all(len(positions) <= 1 for positions in matches.values()), "duplicate owned hook registrations")
    attached = all(matches.values())
    require(attached or not any(matches.values()), "owned hook registrations are incomplete")
    pointer = current_record(store) / pointer_name
    marker, _ = local.direct(pointer)
    if command.action == "detach" and not attached:
        require(marker is not None, "owned project hook is missing")
        record = read_receipt(store, JSON.decode(marker.decode())["approval"])
        require(record["key"] == key and record["action"] == "detach", "owned project hook is missing")
        recover_hook_bytes(store, raw, mode, record, "owned project hook is missing")
        return host_result(store, "hook", "detach", key, "NO_CHANGE", configured="detached")
    if command.action == "attach" and attached:
        return host_result(store, "hook", "attach", key, "NO_CHANGE", configured="attached")
    edits = []
    if command.action == "detach":
        after = raw
        for name, positions in matches.items():
            prior = after
            after = detach_hook(prior, JSON.decode(prior.decode("utf-8")), positions[0], name)
            edits.append(delta(prior, after))
    else:
        require(marker is not None, "no detach restoration record")
        record = read_receipt(store, JSON.decode(marker.decode())["approval"])
        require(record["path"] == str(target) and record["group"] == "hook" and record["action"] == "detach"
                and record["key"] == key, "project hook changed after detach")
        after, mode = recover_hook_bytes(store, raw, mode, record, "project hook changed after detach")
        if "deltas" in record:
            edits = reverse_deltas(record["deltas"])
            require(apply_deltas(raw, edits) == after, "hook restoration changed unrelated bytes")
        restored = JSON.decode(after.decode("utf-8"))
        require(all(len(handler_positions(restored, handler, name)) == 1 for name in events),
                "hook restore is ambiguous")
    return Edit(target, raw, after, mode, "hook", command.action, key, guards, edits if len(edits) > 1 else None)


def enabled_text(source, header, end, value, old_value):
    new = "true" if value else "false"
    body = source[header.end():end]
    matches = list(ENABLED.finditer(body))
    if old_value is None:
        require(not matches, "ambiguous enabled setting")
        return source[:header.end()] + "\nenabled = " + new + source[header.end():]
    require(len(matches) == 1, "use the client settings for this config layout")
    match = matches[0]
    start, end = header.end() + match.start(), header.end() + match.end()
    return source[:start] + match[1] + new + match[2] + source[end:]


def headers(source):
    found = list(HEADER.finditer(source))
    return [(entry, found[i + 1].start() if i + 1 < len(found) else len(source))
            for i, entry in enumerate(found)]


def verified_skill(project, key):
    require(SKILL.fullmatch(key), "select an exact project skill ID")
    registry_path = project / ".engineering-skills/registry.json"
    lock_path = project / "skills-lock.json"
    registry_raw, registry_mode, registry = read_json(registry_path)
    lock_raw, lock_mode, lock = read_json(lock_path)
    require(registry.get("schema") == 1 and lock.get("version") == LOCK_VERSION, "unsupported project skill registry")
    owned = [client for client in registry["clients"].values()
             if client.get("skills_dir") == ".agents/skills" and key in client.get("selected_skills", [])]
    require(len(owned) == 1, "skill has no unique project installation owner")
    folder = project / ".agents/skills" / key
    path = folder / "SKILL.md"
    content, mode = local.direct(path)
    record = lock["skills"].get(key, {})
    require(content is not None and record.get("sourceType") == "local"
            and tree_hash(folder) == record.get("tree_sha256"), "project skill does not match the installation lock")
    return path, {str(registry_path): info(registry_raw, registry_mode), str(lock_path): info(lock_raw, lock_mode),
                  str(path): info(content, mode)}


def skill_edit(store, command, config_path, common, project_config):
    key = command.argument
    if "/" in key or ":" in key:
        return unavailable(store, command, "Use client settings for a non-project skill.", wider=True)
    try:
        path, guards = verified_skill(store.project, key)
    except (ValueError, KeyError, TypeError, OSError):
        # The profile may contain a standalone user or plugin skill with this name.
        user_skill = Path.home() / ".agents/skills" / key
        if (user_skill.exists() or (profile_config().parent / "skills" / key).exists()
                or common[2].get("plugins", {}).get(PLUGIN)):
            return unavailable(store, command, "Use client settings for a skill without a verified project path.", wider=True)
        raise
    raw, mode, data = common
    source = (raw or b"").decode("utf-8")
    rows = data.get("skills", {}).get("config", [])
    require(type(rows) is list, "unsupported Codex skill settings")
    require(not any(row.get("path") == str(path) or row.get("name") == key
                    for row in project_config[2].get("skills", {}).get("config", [])),
            "a project configuration layer overrides this skill")
    matches = [row for row in rows if row.get("path") == str(path)]
    require(len(matches) <= 1 and not any(row.get("name") == key for row in rows),
            "ambiguous Codex skill selector")
    value = command.action == "enable"
    prior = matches[0].get("enabled") if matches else None
    require(prior is None or type(prior) is bool, "invalid skill enabled setting")
    if value == (True if prior is None else prior):
        return host_result(store, "skills", command.action, key, "NO_CHANGE", configured=value)
    expected = deepcopy(data)
    expected_rows = expected.setdefault("skills", {}).setdefault("config", [])
    if matches:
        explicit = []
        for header, end in headers(source):
            if header[1] != "[[skills.config]]":
                continue
            part = tomllib.loads(source[header.start():end])["skills"]["config"][0]
            if part.get("path") == str(path):
                explicit.append((header, end))
        require(len(explicit) == 1, "use Codex skill settings for this configuration layout")
        after = enabled_text(source, *explicit[0], value, prior)
        expected_rows[rows.index(matches[0])]["enabled"] = value
    else:
        row = dict(path=str(path), enabled=value)
        expected_rows.append(row)
        after = source + ("\n" if source and not source.endswith("\n") else "")
        after += f'[[skills.config]]\npath = {json.dumps(str(path), ensure_ascii=False)}\nenabled = false\n'
    require(tomllib.loads(after) == expected, "unrelated Codex skill settings would change")
    return Edit(config_path, raw, after.encode("utf-8"), mode if raw is not None else 0o600,
                "skills", command.action, key, guards)


def owns_mcp(project, key, entry):
    from .build import LAUNCH

    if not isinstance(entry, dict) or entry.keys() - {
        "command", "args", "enabled", "startup_timeout_sec", "tool_timeout_sec",
    }:
        return False
    operation = "actions" if key == "engineering-actions" else "mcp"
    argv = entry.get("args")
    runner = project / ".engineering-skills/run.py"
    if argv == [str(runner), *(["scripts/eng_sk.py", "mcp"] if operation == "actions" else ["kb/resources.py", "mcp"])]:
        binding_path = runner.with_name("binding.json")
        _, _, binding = read_json(binding_path)
        pin = local.current(runner)
        return (entry.get("command") in {"python", str(Path(sys.executable))}
                and pin is not None and pin[0] == binding.get("runtime_helper_sha256")
                and binding.get("scope") == "project" and binding.get("code_binding_version") == 1)
    flags = {"--offline", "--no-sync", "--no-cache"}
    return (entry.get("command") in {"uv", shutil.which("uv")} and isinstance(entry.get("command"), str)
            and isinstance(argv, list)
            and len(argv) == 10 and argv[0] == "run" and set(argv[1:4]) == flags
            and argv[4:] == ["--project", str(LAUNCH.parents[2]), "python", "-B", str(LAUNCH), operation])


def mcp_edit(store, command, config_path, common, project_config):
    key = command.argument
    require(key in MCP, "unknown Engineering Skills server")
    raw, mode, data = project_config
    entry = data.get("mcp_servers", {}).get(key)
    if entry is None:
        return unavailable(store, command, "Codex has no independently owned project registration for this server.")
    require(key not in common[2].get("mcp_servers", {}), "project server duplicates a user-wide registration")
    require(not any(config.get("plugins", {}).get(PLUGIN, {}).get("enabled", False)
                    for config in (common[2], data)), "plugin and project registration may duplicate the server")
    require(owns_mcp(store.project, key, entry), "MCP server has no verified Engineering Skills owner")
    prior = entry.get("enabled")
    require(prior is None or type(prior) is bool, "invalid server enabled setting")
    value = command.action == "enable"
    if value == (True if prior is None else prior):
        return host_result(store, "mcp", command.action, key, "NO_CHANGE", configured=value)
    # Codex reads this setting from project config. Its RPC writer accepts only user config.
    source = raw.decode("utf-8")
    matches = [(header, end) for header, end in headers(source) if header[1] in {
        f'[mcp_servers.{key}]', f'[mcp_servers."{key}"]', f"[mcp_servers.'{key}']",
    }]
    require(len(matches) == 1, "use Codex MCP settings for this configuration layout")
    after = enabled_text(source, *matches[0], value, prior)
    expected = deepcopy(data)
    expected["mcp_servers"][key]["enabled"] = value
    require(tomllib.loads(after) == expected, "unrelated MCP settings would change")
    runner = store.project / ".engineering-skills/run.py"
    paths = (runner, runner.with_name("binding.json"))
    guards = {str(path): local.current(path) for path in paths if path.is_file()}
    return Edit(config_path, raw, after.encode("utf-8"), mode, "mcp", command.action, key, guards)


def prepared(store, command):
    require(store.session is None, "host settings affect the project across sessions")
    profile = profile_config()
    project_config = store.project / ".codex/config.toml"
    require(profile != project_config, "ambiguous Codex project and profile scope")
    common = read_config(profile)
    project = read_config(project_config)
    require(not any(data.get("profile") for _, _, data in (common, project)),
            "select the Codex component in client settings when profile overlays are present")
    if command.family == "hook":
        edit = hook_edit(store, command, common, project)
    elif command.family == "skills":
        edit = skill_edit(store, command, profile, common, project)
    else:
        edit = mcp_edit(store, command, project_config, common, project)
    if isinstance(edit, Edit):
        require(edit.mode is None or edit.mode & 0o200, "owner write permission is required")
        for path, (raw, mode, _) in ((profile, common), (project_config, project)):
            if path != edit.path:
                edit.guards[str(path)] = info(raw, mode)
    return edit


def observed_hook(store, event=None):
    """Report all owned registrations, or the requested owned event alone."""
    try:
        _, _, ownership = read_json(store.project / local.HOOK_OWNER)
        local.verify_hook_ownership(store.project, ownership)
        events = local.hook_events(ownership)
        if event is not None and event not in events:
            return "UNKNOWN"
        raw, mode, config = read_json(store.project / ".codex/hooks.json")
        matches = [handler_positions(config, ownership["handler"], name)
                   for name in ((event,) if event is not None else events)]
        if all(len(positions) == 1 for positions in matches):
            return "attached"
        if not any(matches):
            _, _, marker = read_json(current_record(store) / "hook-detach.json")
            record = read_receipt(store, marker["approval"])
            require(record["key"] == "prompt-router" and record["action"] == "detach", "invalid prompt hook receipt")
            recover_hook_bytes(store, raw, mode, record, "project hook changed after detach")
            return "detached"
    except (ValueError, KeyError, TypeError, OSError):
        pass
    return "UNKNOWN"


def claude_json(path):
    """Read one Claude Code JSON file. An absent file gives an empty object. This module never writes these files."""
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return {}
    value = JSON.decode(raw.decode("utf-8"))
    require(type(value) is dict, "expected object")
    return value


def claude_hook_events(spec, accepts=lambda command: True):
    """Return the events of `spec` that hold a command handler which `accepts` selects."""
    hooks = spec.get("hooks", {})
    require(type(hooks) is dict, "invalid hook configuration")
    return [event for event in hooks
            if any(accepts(str(handler.get("command", "")))
                   for group in hook_groups(spec, event) for handler in group["hooks"])]


def engineering_command(command):
    return (all(word in command for word in ("launch.py", "harness", "hook")) or "codex_session_start.py" in command
            or re.search(r"\beng_sk(\.py)?\b.*\bhook\b", command) is not None)


def observed_claude_hooks(store):
    """Report the Claude Code registration of this project. A file that cannot be read appears in `unread`."""
    home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    local_files = [store.project / ".claude/settings.json", store.project / ".claude/settings.local.json"]
    sources, unread, enabled, disabled, settings_of = [], [], {}, False, {}

    def read(path, load):
        try:
            return load(claude_json(path))
        except (ValueError, KeyError, TypeError, OSError, AttributeError):
            unread.append(str(path))
            return None

    for path in dict.fromkeys((home / "settings.json", *local_files)):
        data = read(path, lambda value: (dict(value.get("enabledPlugins", {})), value.get("disableAllHooks"), value))
        if data is None:
            continue
        enabled.update(data[0])
        disabled = disabled if data[1] is None else data[1] is True
        settings_of[path] = data[2]
    for path in local_files:
        if path in settings_of:
            events = read(path, lambda value: claude_hook_events(value, engineering_command))
            if events:
                sources.append(dict(source=str(path), events=events))
    registry = home / "plugins/installed_plugins.json"
    installed = read(registry, lambda value: dict(value.get("plugins", {}))) or {}
    for plugin, value in enabled.items():
        if not plugin.startswith(ENGINEERING_PLUGIN_PREFIX) or value is not True:
            continue
        rows = installed.get(plugin)
        rows = [row for row in rows if type(row) is dict and isinstance(row.get("installPath"), str)
                and row.get("projectPath") in (None, str(store.project))] if type(rows) is list else []
        if not rows:
            unread.append(f"{registry}: {plugin}")
        for row in rows:
            path = Path(row["installPath"]) / "hooks/hooks.json"
            events = read(path, claude_hook_events)
            if events is not None:
                sources.append(dict(source=str(path), plugin=plugin, version=row.get("version", "UNKNOWN"), events=events))
    events = list(dict.fromkeys(event for row in sources for event in row["events"]))
    registration = ("disabled by disableAllHooks" if disabled else "registered" if events
                    else "UNKNOWN" if unread else "not registered")
    return dict(registration=registration, events=events, sources=sources, host_delivery="UNKNOWN",
                **({"unread": unread} if unread else {}))


def observed_session_hook(store, state=None):
    from harness.session_start import ROUTER, permission, verified_runtime
    from harness.state import project_binding

    result = dict(configured_owner="UNKNOWN", effective_permission="UNKNOWN", registration="UNKNOWN",
                  host_trust="UNKNOWN", expected_router_sha256="UNKNOWN",
                  recovery="Use Codex /hooks to review startup trust. Start a fresh session to discard existing context.")
    try:
        allowed = permission(store, state)
        result["effective_permission"] = False if not allowed else "UNKNOWN"
        directory = Path.cwd()
        cwd = directory if directory.is_relative_to(store.project) else None
        target, config, others = session_locations(store.project, cwd)
        raw, mode, receipt = optional_json(store.project / local.SESSION_OWNER)
        if raw is not None:
            require(mode == 0o600, "invalid SessionStart receipt mode")
            root, pins = local.verify_session_ownership(store.project, receipt)
            result.update(configured_owner="project", expected_router_sha256=pins[1])
            binding = project_binding(store.project)
            require(binding is not None, "project SessionStart binding is missing")
            runtime = verified_runtime(binding, pins[0], pins[2])
            result["effective_permission"] = allowed and router_host_enabled(
                store.project, (root / ROUTER, runtime / ROUTER), cwd)
            count = len(handler_positions(config, receipt["handler"], SESSION_EVENT))
            if count == 1 and not others and len(session_handler_positions(config)) == 1:
                result["registration"] = "attached"
            elif not count and not others:
                _, _, marker = read_json(current_record(store) / "session-hook-detach.json")
                raw, mode = local.direct(target)
                if read_receipt(store, marker["approval"])["after"] == info(raw, mode):
                    result["registration"] = "detached"
        elif len(others) == 1 and others[0].is_relative_to(profile_config().parent / "plugins/cache"):
            _, _, spec = read_json(others[0])
            group, position = session_handler_positions(spec)[0]
            args = shlex.split(hook_groups(spec, SESSION_EVENT)[group]["hooks"][position]["command"])
            if len(args) == 8 and SHA.fullmatch(args[-2]) and not session_handler_positions(config):
                root = others[0].parents[1]
                binding = project_binding(store.project)
                runtime = verified_runtime(binding, args[-3], args[-1]) if binding else root
                result.update(configured_owner="plugin", registration="attached", expected_router_sha256=args[-2],
                              effective_permission=allowed and router_host_enabled(
                                  store.project, (root / ROUTER, runtime / ROUTER), cwd))
        elif not others and not session_handler_positions(config):
            result.update(configured_owner="none", registration="absent", effective_permission=allowed)
    except (ValueError, KeyError, TypeError, OSError, AttributeError, IndexError):
        pass
    return result


def preview(store, command):
    edit = prepared(store, command)
    if not isinstance(edit, Edit):
        return edit
    return host_result(
        store, edit.group, edit.action, edit.key, "PREVIEW",
        approval=digest(plan_record(store, edit)), user_wide=False,
        before=info(edit.before, edit.mode), after=info(edit.after, edit.mode),
        persistence="user profile, exact installed project path" if edit.group == "skills" else "project config",
        host_trust="Review the hook in Codex /hooks after reload." if edit.group == "hook" else "Codex project trust applies.",
        recovery="Apply in eng_sk menu. Reload Codex to observe the result.",
    )


def guard_record(store, record):
    group = record["group"]
    expected = {"hook": store.project / ".codex/hooks.json",
                "skills": profile_config(), "mcp": store.project / ".codex/config.toml"}
    require(group in expected and Path(record["path"]) == expected[group], "invalid owned host setting path")
    project = store.project
    allowed = {profile_config(), project / ".codex/config.toml"}
    if group == "hook":
        allowed.update((project / hook_target(record["key"] == SESSION_HOOK)[1],
                        profile_config().with_name("hooks.json")))
    elif group == "skills":
        verified_skill(project, record["key"])
        allowed.update((project / ".engineering-skills/registry.json", project / "skills-lock.json",
                        project / ".agents/skills" / record["key"] / "SKILL.md"))
    else:
        allowed.update((project / ".engineering-skills/run.py", project / ".engineering-skills/binding.json"))
    for path, before in record["guards"].items():
        require(Path(path) in allowed, "invalid host ownership guard")
        require(local.current(Path(path)) == before, "host ownership or configuration changed since preview")


def write_receipt(store, approval, record):
    private(store.base)
    folder = private(current_record(store))
    save(folder / (approval + ".json"), json.dumps(record, ensure_ascii=False).encode("utf-8"))
    if record["group"] == "hook" and record["action"] == "detach":
        save(folder / hook_target(record["key"] == SESSION_HOOK)[2], json.dumps({"approval": approval}).encode("utf-8"))


def result_after_write(store, record, approval, *, action=None):
    return host_result(store, record["group"], action or record["action"], record["key"], "RELOAD_REQUIRED",
                       approval=approval, observed="UNKNOWN",
                       recovery="Reload Codex and inspect the selected component. In eng_sk menu, use rollback "
                                + approval + " to restore the prior host setting.")


def apply(store, command, approval):
    require(store.session is None and SHA.fullmatch(approval), "invalid project host approval")
    with local.activation_guard(store.project):
        receipt = current_record(store) / (approval + ".json")
        if receipt.is_file():
            record = read_receipt(store, approval)
            require(record["group"] == command.family and record["action"] == command.action
                    and record["key"] == (command.argument or "prompt-router"), "approval is for a different host control")
            guard_record(store, record)
            if local.current(Path(record["path"])) == record["after"]:
                return result_after_write(store, record, approval)
        edit = prepared(store, command)
        require(isinstance(edit, Edit), "host setting changed since preview")
        record = plan_record(store, edit)
        require(digest(record) == approval, "stale host preview")
        guard_record(store, record)
        write_receipt(store, approval, record)
        local.replace_bytes(edit.path, edit.after, edit.mode, record["before"])
        return result_after_write(store, record, approval)


def rollback_values(store, record, raw, mode):
    if record["group"] != "hook":
        require(info(raw, mode) == record["after"], "host setting changed after apply")
        return recover_bytes(raw, record)
    prior, prior_mode = recover_hook_bytes(store, raw, mode, record, "host setting changed after apply")
    if record["action"] == "detach":
        selection = " session" if record["key"] == SESSION_HOOK else ""
        restored = prepared(store, parse(f'{slash("hook")}{selection} attach'))
        require(isinstance(restored, Edit) and restored.after == prior and restored.mode == prior_mode,
                "hook restoration ownership or registration changed")
    return prior, prior_mode


def rollback_preview(store, approval):
    require(store.session is None, "host settings affect the project across sessions")
    record = read_receipt(store, approval)
    guard_record(store, record)
    raw, mode = local.direct(Path(record["path"]))
    if (info(raw, mode) == record["before"]
            or (record["group"] == "hook" and record["key"] == "prompt-router"
                and startup_rebase(store.project, raw, mode, record["before"]))):
        return host_result(store, record["group"], "rollback", record["key"], "NO_CHANGE")
    rollback_values(store, record, raw, mode)
    return host_result(store, record["group"], "rollback", record["key"], "PREVIEW", approval=approval,
                       recovery="Restore the prior owned setting and reload Codex.")


def rollback(store, approval):
    with local.activation_guard(store.project):
        preview_data = rollback_preview(store, approval)
        if preview_data["status"] == "NO_CHANGE":
            return preview_data
        record = read_receipt(store, approval)
        path = Path(record["path"])
        raw, mode = local.direct(path)
        prior, prior_mode = rollback_values(store, record, raw, mode)
        local.replace_bytes(path, prior, prior_mode, info(raw, mode))
        result = result_after_write(store, record, approval, action="rollback")
        result["recovery"] = "Reload Codex and inspect the selected component."
        return result
