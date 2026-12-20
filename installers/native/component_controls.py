"""Preview and reverse owned Codex host settings from the operator terminal."""

from copy import deepcopy
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tomllib

from harness.commands import parse, slash, unique_object
from harness.components import MCP
from harness.state import digest, private, require, save
from installers.multiclient.adapter.bind_runtime import tree_hash
from . import activate_local as local


PLUGIN = "engineering-skills@engineering-local"
ENGINEERING_PLUGIN_PREFIX = "engineering-skills@"
LOCK_VERSION = 2
HOOK_EVENT = "UserPromptSubmit"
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


def delta(edit):
    """Keep only the changed syntax and guard both complete file revisions."""
    before, after = (edit.before or b"").decode("utf-8"), (edit.after or b"").decode("utf-8")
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
        guards=edit.guards, delta=delta(edit),
    )


def recover_bytes(raw, record):
    edit = record["delta"]
    start = edit["start"]
    added = edit["added"].encode("utf-8")
    removed = edit["removed"].encode("utf-8")
    require((raw or b"")[start:start + len(added)] == added, "owned host setting changed")
    result = ((raw or b"")[:start] + removed + (raw or b"")[start + len(added):]
              if record["before"] is not None else None)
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


def prompt_hook_groups(config):
    require(type(config) is dict and type(config.get("hooks", {})) is dict,
            "invalid hook configuration")
    entries = config.get("hooks", {}).get(HOOK_EVENT, [])
    require(type(entries) is list and all(
        type(group) is dict and type(group.get("hooks")) is list
        and all(type(handler) is dict for handler in group["hooks"])
        for group in entries
    ), "invalid UserPromptSubmit hook configuration")
    return entries


def handler_positions(config, handler):
    return [(g, h) for g, group in enumerate(prompt_hook_groups(config))
            for h, candidate in enumerate(group["hooks"]) if candidate == handler]


def detach_hook(raw, prior, position):
    source = raw.decode("utf-8")
    event = json_field(source, json_field(source, 0, "hooks"), HOOK_EVENT)
    groups = array_members(source, event)
    group, handler = position
    nested = array_members(source, json_field(source, groups[group][0], "hooks"))
    after = drop_array_item(source, nested, handler) if len(nested) > 1 else drop_array_item(source, groups, group)
    expected = deepcopy(prior)
    selected = expected["hooks"][HOOK_EVENT]
    if len(nested) > 1:
        selected[group]["hooks"].pop(handler)
    else:
        selected.pop(group)
    require(JSON.decode(after) == expected, "unrelated hook content would change")
    return after.encode("utf-8")


def has_matching_hook(config, command):
    return any(item.get("command") == command
               for group in prompt_hook_groups(config) for item in group["hooks"])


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


def plugin_hook_possible(profile, marketplace):
    cache = profile / "plugins/cache" / marketplace / "engineering-skills"
    require(cache.resolve() == cache, "invalid Engineering Skills plugin cache path")
    versions = sorted(cache.glob("*/.codex-plugin/plugin.json"))
    if not versions:
        return True
    for manifest_path in versions:
        _, _, manifest = read_json(manifest_path)
        require(type(manifest) is dict, "invalid Codex plugin manifest")
        if manifest.get("name") != "engineering-skills" or manifest.get("hooks"):
            return True
        hook_path = manifest_path.parent.parent / "hooks/hooks.json"
        if hook_path.exists() or hook_path.is_symlink():
            _, _, spec = read_json(hook_path)
            if any(group["hooks"] for group in prompt_hook_groups(spec)):
                return True
    return False


def hook_edit(store, command, common, project_config):
    project = store.project
    owner_path = project / local.HOOK_OWNER
    owner_raw, owner_mode = local.direct(owner_path)
    profile = profile_config().parent
    layers = (common[2], project_config[2])
    if command.action == "attach" or owner_raw is None:
        for marketplace in enabled_engineering_marketplaces(layers):
            if owner_raw is None or plugin_hook_possible(profile, marketplace):
                return unavailable(store, command, "Review the plugin-owned hook in Codex /hooks.", wider=True)
    require(owner_raw is not None and owner_mode == 0o600, "project hook has no installer ownership record")
    owner = JSON.decode(owner_raw.decode("utf-8"))
    local.verify_hook_ownership(project, owner)
    handler = owner["handler"]
    require(not any(has_matching_hook(config, handler["command"]) for config in layers),
            "an inline Codex hook duplicates the project handler")
    guards = {str(owner_path): info(owner_raw, owner_mode)}
    if command.action == "attach":
        profile_hook = profile / "hooks.json"
        profile_raw, profile_mode = local.direct(profile_hook)
        if profile_raw is not None:
            require(not has_matching_hook(JSON.decode(profile_raw.decode("utf-8")), handler["command"]),
                    "a profile Codex hook duplicates the project handler")
        guards[str(profile_hook)] = info(profile_raw, profile_mode)
    target = project / ".codex/hooks.json"
    raw, mode, config = read_json(target)
    matches = handler_positions(config, handler)
    require(len(matches) <= 1, "duplicate owned prompt hooks")
    pointer = current_record(store) / "hook-detach.json"
    marker, _ = local.direct(pointer)
    if command.action == "detach" and not matches:
        require(marker is not None and read_receipt(store, JSON.decode(marker.decode())["approval"])["after"]
                == info(raw, mode), "owned project hook is missing")
        return host_result(store, "hook", "detach", "prompt-router", "NO_CHANGE", configured="detached")
    if command.action == "attach" and matches:
        return host_result(store, "hook", "attach", "prompt-router", "NO_CHANGE", configured="attached")
    if command.action == "detach":
        after = detach_hook(raw, config, matches[0])
    else:
        require(marker is not None, "no detach restoration record")
        record = read_receipt(store, JSON.decode(marker.decode())["approval"])
        require(record["path"] == str(target) and record["group"] == "hook" and record["action"] == "detach"
                and info(raw, mode) == record["after"], "project hook changed after detach")
        after, mode = recover_bytes(raw, record)
        require(len(handler_positions(JSON.decode(after.decode()), handler)) == 1, "hook restore is ambiguous")
    return Edit(target, raw, after, mode, "hook", command.action, "prompt-router", guards)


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


def observed_hook(store):
    """Report the project registration without exposing hook commands."""
    try:
        _, _, ownership = read_json(store.project / local.HOOK_OWNER)
        local.verify_hook_ownership(store.project, ownership)
        raw, mode, config = read_json(store.project / ".codex/hooks.json")
        matches = handler_positions(config, ownership["handler"])
        if len(matches) == 1:
            return "attached"
        if not matches:
            _, _, marker = read_json(current_record(store) / "hook-detach.json")
            if read_receipt(store, marker["approval"])["after"] == info(raw, mode):
                return "detached"
    except (ValueError, KeyError, TypeError, OSError):
        pass
    return "UNKNOWN"


def preview(store, command):
    edit = prepared(store, command)
    if not isinstance(edit, Edit):
        return edit
    return host_result(
        store, edit.group, edit.action, edit.key, "PREVIEW",
        approval=digest(plan_record(store, edit)), user_wide=False,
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
        allowed.update((project / local.HOOK_OWNER, profile_config().with_name("hooks.json")))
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
        save(folder / "hook-detach.json", json.dumps({"approval": approval}).encode("utf-8"))


def result_after_write(store, record, approval, *, action=None):
    return host_result(store, record["group"], action or record["action"], record["key"], "RELOAD_REQUIRED",
                       approval=approval, observed="UNKNOWN",
                       recovery="Reload Codex and inspect the selected component. In eng_sk menu, use rollback "
                                + approval + " to restore the prior host setting.")


def apply(store, command, approval):
    require(store.session is None and SHA.fullmatch(approval), "invalid project host approval")
    with local.activation_guard():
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


def rollback_preview(store, approval):
    require(store.session is None, "host settings affect the project across sessions")
    record = read_receipt(store, approval)
    guard_record(store, record)
    current = local.current(Path(record["path"]))
    if current == record["before"]:
        return host_result(store, record["group"], "rollback", record["key"], "NO_CHANGE")
    require(current == record["after"], "host setting changed after apply")
    if record["group"] == "hook" and record["action"] == "detach":
        restored = prepared(store, parse(f'{slash("hook")} attach'))
        require(isinstance(restored, Edit) and info(restored.after, restored.mode) == record["before"],
                "hook restoration ownership or registration changed")
    return host_result(store, record["group"], "rollback", record["key"], "PREVIEW", approval=approval,
                       recovery="Restore the prior owned setting and reload Codex.")


def rollback(store, approval):
    with local.activation_guard():
        preview_data = rollback_preview(store, approval)
        if preview_data["status"] == "NO_CHANGE":
            return preview_data
        record = read_receipt(store, approval)
        path = Path(record["path"])
        raw, mode = local.direct(path)
        require(info(raw, mode) == record["after"], "host setting changed after apply")
        prior, prior_mode = recover_bytes(raw, record)
        if record["group"] == "hook" and record["action"] == "detach":
            restored = prepared(store, parse(f'{slash("hook")} attach'))
            require(isinstance(restored, Edit) and restored.after == prior,
                    "hook restoration ownership or registration changed")
        local.replace_bytes(path, prior, prior_mode, record["after"])
        result = result_after_write(store, record, approval, action="rollback")
        result["recovery"] = "Reload Codex and inspect the selected component."
        return result
