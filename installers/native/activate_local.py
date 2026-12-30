"""Install a local launcher, optional Codex project hook and verified skill deltas."""

import argparse
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
import re
from pathlib import Path
import shlex
import shutil
import stat
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from harness.checks import record_stop  # noqa: E402
from harness.commands import slash, unique_object  # noqa: E402
from harness.state import digest, private, require, save  # noqa: E402

MANIFEST = "package-manifest.json"
HOOK_OWNER = ".engineering-skills/native-hook.json"
SESSION_OWNER = ".engineering-skills/native-session-hook.json"
SESSION_ADAPTER = Path("installers/native/codex_session_start.py")
MARK = b"#!/bin/sh\n# Engineering Skills local launcher v1\n"


def direct(path):
    require(path.is_absolute() and path.resolve() == path, f"indirect path: {path}")
    if path.exists():
        info = path.stat()
        require(
            stat.S_ISREG(info.st_mode)
            and info.st_nlink == 1
            and info.st_uid == os.getuid(),
            f"expected owned regular file: {path}",
        )
        return path.read_bytes(), stat.S_IMODE(info.st_mode)
    return None, None


def package(folder):
    data, _ = direct(folder / MANIFEST)
    require(data is not None, f"missing manifest at {folder}")
    manifest = json.loads(data)
    require(manifest["skill"] == folder.name, f"skill mismatch: {folder}")
    result = {MANIFEST: data}
    for name, metadata in manifest["files"].items():
        rel = Path(name)
        require(
            not rel.is_absolute()
            and ".." not in rel.parts
            and name == rel.as_posix()
            and name != MANIFEST
            and rel.suffix.lower() not in {".sqlite3", ".sqlite", ".db"},
            f"invalid package path: {name}",
        )
        blob, _ = direct(folder / rel)
        require(
            blob is not None
            and not blob.startswith(b"SQLite format 3\x00")
            and digest(blob) == metadata["sha256"],
            f"changed package file: {folder / rel}",
        )
        result[name] = blob
    return result


def skill_hash(files):
    """Skills CLI local-copy format. Include the manifest alongside its files."""
    h = hashlib.sha256()
    for name, data in sorted(files.items()):
        if b"\0" not in data:
            data = data.replace(b"\r\n", b"\n")
        h.update(name.encode() + b"\0" + str(len(data)).encode() + b"\0" + data)
    return h.hexdigest()


def launcher(root=None):
    return _native_launcher(ROOT if root is None else root)


def _native_launcher(root):
    interpreter = root / ".venv/bin/python"
    require(interpreter.is_absolute() and interpreter.is_file(), "shared project Python is unavailable")
    return [str(interpreter), "-B", str(root / "installers/native/launch.py"), "harness"]


def legacy_launcher():
    uv = shutil.which("uv")
    require(uv and Path(uv).is_absolute(), "legacy managed uv command is unavailable")
    return [uv, "run", "--offline", "--no-sync", "--no-cache", "--project", str(ROOT),
            "python", "-B", str(ROOT / "installers/native/launch.py"), "harness"]


LIFECYCLE_EVENTS = {
    "codex": ("PostToolUse", "Stop"),
    "claude": ("PostToolUse", "PostToolUseFailure", "Stop"),
}


def hook_events(record):
    """Return the event names owned by a verified prompt registration receipt."""
    return (record["event"], *record.get("observation_events", ()))


def hook_ownership(project, command, *, allow_legacy=False, lifecycle=False):
    handler = {"type": "command", "command": f"cd {shlex.quote(str(project))} && {command} hook"}
    argv = shlex.split(command)
    if argv == launcher():
        launch_path = Path(argv[2])
    elif allow_legacy and argv == legacy_launcher():
        launch_path = Path(argv[9])
    else:
        require(False, "unrecognized native prompt launcher")
    return _hook_receipt(project, handler, launch_path, lifecycle)


def _hook_receipt(project, handler, launch_path, lifecycle):
    require(launch_path.is_absolute() and launch_path.resolve() == launch_path and launch_path.is_file(),
            "invalid project launcher file")
    receipt = dict(schema=2 if lifecycle else 1, owner="engineering-skills native installer", project=str(project),
                   user=os.getuid(), event="UserPromptSubmit", handler=handler,
                   launcher_sha256=digest(launch_path.read_bytes()))
    if lifecycle:
        receipt["observation_events"] = list(LIFECYCLE_EVENTS["codex"])
    return receipt


def verify_hook_ownership(project, record, *, allow_legacy=False):
    argv = shlex.split(record["handler"]["command"])
    prefix = argv[3:-1]
    require(argv[:3] == ["cd", str(project), "&&"] and argv[-1] == "hook",
            "invalid project hook command")
    lifecycle = record.get("schema") == 2
    try:
        expected = hook_ownership(project, shlex.join(prefix), allow_legacy=allow_legacy, lifecycle=lifecycle)
    except (OSError, ValueError):
        # The installed copy has no checkout virtual environment. Only the exact
        # owning project's verified runtime may examine the checkout's launcher.
        from harness.state import binding_damage, project_binding, project_root

        binding = project_binding(project)
        if binding is None or binding.parent.parent != project or not ROOT.is_relative_to(binding.parent):
            raise
        require(project_root() == project and not binding_damage(binding), "project prompt launcher requires a verified project binding")
        data = json.loads(binding.read_bytes())
        require((project / data["runtime_path"]).resolve(strict=True) == ROOT,
                "project prompt launcher requires the loaded bound runtime")
        command = _native_launcher(project)
        require(prefix == command, "unrecognized project prompt launcher")
        handler = {"type": "command", "command": f"cd {shlex.quote(str(project))} && {shlex.join(command)} hook"}
        expected = _hook_receipt(project, handler, Path(command[2]), lifecycle)
    require(record == expected, "project hook ownership differs from its launcher")


def session_handler(root, owner, pins, *, interpreter=None):
    script = ('"${PLUGIN_ROOT:?}/installers/native/codex_session_start.py"'
              if owner == "plugin" else shlex.quote(str(root / SESSION_ADAPTER)))
    python = shlex.quote(str(interpreter or Path(sys.executable).resolve()))
    return dict(type="command", command=f"{python} -I -B {script} " + shlex.join((owner, *pins)),
                timeout=5)


def session_ownership(project, root, pins, *, interpreter=None):
    return dict(schema=1, owner="engineering-skills native installer", project=str(project),
                user=os.getuid(), event="SessionStart", handler=session_handler(root, "project", pins, interpreter=interpreter),
                package_version=pins[0], router_sha256=pins[1], runtime_helper_sha256=pins[2],
                adapter_sha256=digest(direct(root / SESSION_ADAPTER)[0]))


def verify_session_ownership(project, record, *, current=True):
    from harness.session_start import SHA, VERSION

    argv = shlex.split(record["handler"]["command"])
    require(len(argv) == 8 and argv[1:3] == ["-I", "-B"] and argv[4] == "project",
            "invalid project SessionStart command")
    path = Path(argv[3])
    interpreter = Path(argv[0])
    require(interpreter.is_absolute() and interpreter.resolve() == interpreter
            and re.fullmatch(r"python(?:3(?:\.[0-9]+)?)?", interpreter.name),
            "invalid recorded SessionStart interpreter")
    root = path.parents[2]
    version, router_sha, helper_sha = argv[5:]
    require(path == root / SESSION_ADAPTER and path.resolve() == path
            and VERSION.fullmatch(version) and SHA.fullmatch(router_sha) and SHA.fullmatch(helper_sha),
            "invalid project SessionStart receipt")
    expected = session_ownership(project, root, (version, router_sha, helper_sha), interpreter=interpreter)
    if not current:
        require(SHA.fullmatch(record["adapter_sha256"]), "invalid prior SessionStart receipt")
        expected["adapter_sha256"] = record["adapter_sha256"]
    require(record == expected, "invalid project SessionStart receipt")
    return root, (version, router_sha, helper_sha)


def session_changes(project, prior, mode, owner_raw, owner_mode):
    from harness.session_start import pins, verified_runtime, ROUTER
    from harness.state import project_binding
    from installers.native.component_controls import add_session_hook, ensure_no_other_session_hooks

    require(project.is_dir() and project.resolve() == project, "choose a direct project")
    binding = project_binding(project)
    identity = pins(ROOT)
    require(binding == project / ".engineering-skills/binding.json", "project SessionStart requires a binding")
    runtime = verified_runtime(binding, identity[0], identity[2])
    require(digest(direct(runtime / ROUTER)[0]) == identity[1], "review the project runtime upgrade")
    ownership = session_ownership(project, ROOT, identity)
    if owner_raw is not None:
        require(owner_mode == 0o600, "invalid SessionStart receipt mode")
        previous = json.loads(owner_raw, object_pairs_hook=unique_object)
        prior_root, _ = verify_session_ownership(project, previous, current=False)
        require(prior_root == ROOT, "select the existing project SessionStart launcher for upgrade")
    else:
        previous = None
    ensure_no_other_session_hooks(project, previous["handler"] if previous else None)
    after = add_session_hook(prior, ownership["handler"], previous["handler"] if previous else None)
    owner_data = (json.dumps(ownership, indent=2) + "\n").encode()
    return after, mode if mode is not None else 0o600, owner_data


def launcher_change(home, root=ROOT):
    command = shlex.join(launcher(root))
    binary = home / ".local/bin/eng_sk"
    before, _ = direct(binary)
    old_script = 'case "${1-}" in /eng_sk_*) set -- control "$*" ;; esac\n'
    prior_script = (
        'case "${1-}" in\n'
        '    /eng_sk_plan) shift; set -- plan "$@" ;;\n'
        '    /eng_sk_*) set -- control "$*" ;;\n'
        "esac\n"
    )
    prior_session_script = (
        'session_selected=false\n'
        'if [ "${1-}" = --session ]; then\n'
        '    case "${2-}" in ""|-*|/eng_sk_*) printf "%s\\n" "supply a session ID" >&2; exit 2 ;; esac\n'
        '    session_selected=true\n'
        '    session_id=$2\n'
        '    shift 2\n'
        'fi\n'
        'case "${1-}" in\n'
        f'    {slash("plan")}) shift; set -- plan "$@" ;;\n'
        '    /eng_sk_*) set -- control "$*" ;;\n'
        "esac\n"
        'if [ "$session_selected" = true ]; then set -- --session "$session_id" "$@"; fi\n'
    )
    script = prior_session_script.replace(
        '    /eng_sk_*)', f'    {slash("dreamon")}) ;;\n    /eng_sk_*)'
    )

    def managed_scripts(command):
        launch = "exec " + command + ' "$@"\n'
        return tuple(MARK + (body + launch).encode()
                     for body in (old_script, prior_script, prior_session_script, script))

    current_versions = managed_scripts(command)
    if before is not None and before not in current_versions:
        legacy = managed_scripts(shlex.join(legacy_launcher()))
        require(before in legacy, "unmanaged eng_sk executable")
    return binary, current_versions[-1], 0o700


def previous_hook(project, stage_name, approval):
    """Prove the old receipt from an approved installation and pin the replacement to the project runtime."""
    from harness.session_start import pins, verified_runtime

    stage = Path(stage_name)
    check_scope(stage, project)
    require(stage.is_dir(), "missing previous activation stage")
    private(stage)
    require(not os.path.lexists(stage / "rollback.json"), "previous activation has a rollback receipt")

    def evidence(name):
        raw, mode = direct(stage / name)
        require(mode == 0o600, f"missing or non-private previous activation evidence: {name}")
        return json.loads(raw, object_pairs_hook=unique_object)

    plan = evidence("plan.json")
    command = launcher()
    require(digest(plan) == approval and plan.get("project_only") == str(project)
            and plan["home"] == str(Path.home()) and plan["host"] == "local" and plan["launcher"] == command,
            "previous activation does not match approval, project or launcher")
    applied = evidence("apply.json")
    require(evidence("commenced.json") == {"approval": approval} and applied["approval"] == approval
            and applied["action"] == "apply" and applied["verified"] == len(plan["files"]),
            "previous activation lacks a matching application receipt")
    old = plan["guards"][command[2]]
    expected = hook_ownership(project, shlex.join(command), lifecycle=True)
    new = expected["launcher_sha256"]
    require(isinstance(old, str) and re.fullmatch("[0-9a-f]{64}", old) and old != new,
            "expected a previous launcher digest")
    entries = [item["after"] for item in plan["files"] if item["path"] == str(project / HOOK_OWNER)]
    require(len(entries) == 1 and entries[0] and entries[0][1] == 0o600, "missing previous hook receipt")
    name = entries[0][0]
    require(re.fullmatch("[0-9a-f]{64}", name) and current(stage / name) == entries[0]
            and evidence(name) == dict(expected, launcher_sha256=old), "previous hook ownership differs")

    binding = project / ".engineering-skills/binding.json"
    version, _, helper = pins(ROOT)
    runtime = verified_runtime(binding, version, helper)
    data = json.loads(direct(binding)[0], object_pairs_hook=unique_object)
    path = "installers/native/launch.py"
    require(data.get("code_sha256", {}).get(path) == new and direct(runtime / path)[0] == direct(ROOT / path)[0],
            "replacement launcher differs from the bound runtime")
    return entries[0]


def changes(home, project, source, stamp, session_project=None, *, project_only=False, previous_activation=None):
    require(previous_activation is None or project_only and project, "launcher upgrade requires project-only prompt activation")
    if not project_only:
        yield launcher_change(home)
    else:
        require(source is None and len({project, session_project} - {None}) == 1,
                "project-only activation requires hook options for one project and no skills")
    if project:
        require(
            project.is_dir() and project.resolve() == project, "choose a direct project"
        )
        target = project / ".codex/hooks.json"
        ownership = hook_ownership(project, shlex.join(launcher()), lifecycle=True)
        owner_path = project / HOOK_OWNER
        owner_data = (json.dumps(ownership, indent=2) + "\n").encode()
        prior_owner, prior_owner_mode = direct(owner_path)
        prior_record = None
        if previous_activation is not None:
            require(prior_owner is not None and [digest(prior_owner), prior_owner_mode]
                    == previous_hook(project, *previous_activation), "live hook receipt differs from previous activation")
        if prior_owner is not None:
            require(prior_owner_mode == 0o600, "invalid native hook ownership mode")
            prior_record = json.loads(prior_owner, object_pairs_hook=unique_object)
            if previous_activation is None:
                verify_hook_ownership(project, prior_record, allow_legacy=True)
        events = hook_events(ownership)
        config = {"hooks": {event: [{"hooks": [ownership["handler"]]}] for event in events}}
        prior, _ = direct(target)
        data = (json.dumps(config, indent=2) + "\n").encode()
        prompt_update = None
        if prior is not None:
            from installers.native.component_controls import add_hook, handler_positions, hook_groups

            config = json.loads(prior, object_pairs_hook=unique_object)
            previous_events = hook_events(prior_record) if prior_record else ()
            if prior_record is None:
                startup_raw, startup_mode = direct(project / SESSION_OWNER)
                require(startup_raw is not None and startup_mode == 0o600
                        and not hook_groups(config, ownership["event"]),
                        "existing hooks.json requires manual integration")
                startup = json.loads(startup_raw, object_pairs_hook=unique_object)
                verify_session_ownership(project, startup)
                require(len(handler_positions(config, startup["handler"], startup["event"])) == 1,
                        "existing hooks.json requires manual integration")
            candidate = prior
            for event in events:
                previous = prior_record["handler"] if event in previous_events else None
                if previous:
                    require(len(handler_positions(config, previous, event)) == 1,
                            f"use the host controls menu to recover the managed {event} hook")
                else:
                    require(not handler_positions(config, ownership["handler"], event),
                            f"review existing {event} ownership before activation")
                candidate = add_hook(candidate, event, ownership["handler"], previous)
            if candidate != prior or previous_activation is not None:
                prompt_update = candidate, direct(target)[1]
        elif prior is None:
            require(prior_owner is None, "use the host controls menu to recover the managed prompt hook")
            prompt_update = data, 0o600
        if prompt_update and project != session_project:
            yield target, *prompt_update
        yield owner_path, owner_data, 0o600
    if session_project:
        target = session_project / ".codex/hooks.json"
        owner_path = session_project / SESSION_OWNER
        prior, mode = direct(target)
        if session_project == project and prompt_update:
            prior, mode = prompt_update
        updated, updated_mode, owner_data = session_changes(
            session_project, prior, mode, *direct(owner_path))
        yield target, updated, updated_mode
        yield owner_path, owner_data, 0o600
    if not source:
        return
    lock = home / ".agents/.skill-lock.json"
    old, mode = direct(lock)
    require(old is not None, "no local skills registry")
    content = json.loads(old)
    changed = False
    packages = sorted(source.glob("*/" + MANIFEST))
    require(packages, "no skill manifests under source")
    for path in packages:
        name = path.parent.name
        live = home / ".agents/skills" / name
        if not live.exists():
            continue
        row = content["skills"][name]
        require(
            row["sourceType"] == "local"
            and row["installMode"] == "copy"
            and row["source"] == str(source.parent),
            f"other installation owner: {name}",
        )
        current, new = package(live), package(path.parent)
        require(
            row["skillFolderHash"] == skill_hash(current), f"local changes in {name}"
        )
        require(
            current.keys() <= new.keys(), f"retirement requires explicit review: {name}"
        )
        if current == new:
            continue
        for key in sorted(new, key=lambda x: (x == MANIFEST, x)):
            target = live / key
            prior, old_mode = direct(target)
            require(current.get(key) == prior, f"unmanaged collision: {target}")
            yield (
                target,
                new[key],
                old_mode
                if prior is not None
                else stat.S_IMODE((path.parent / key).stat().st_mode),
            )
        row.update(skillFolderHash=skill_hash(new), updatedAt=stamp)
        changed = True
    if changed:
        yield (
            lock,
            (json.dumps(content, indent=2, ensure_ascii=False) + "\n").encode(),
            mode,
        )


def check_scope(stage, project):
    from installers.native.component_controls import profile_config

    require(project and project.is_dir() and project.resolve() == project and project != Path.home()
            and project / ".codex" != profile_config().parent and project.parent != project,
            "choose a direct project distinct from the user profile")
    require(stage.is_relative_to(project) and stage != project and stage.resolve() == stage,
            "choose a direct stage inside the project")


def automation_guard(project):
    """Fingerprint settings only. New activity is not a change of authorization."""
    from harness.state import Store

    store = Store(project)
    state = store.snapshot()
    return digest([str(store.base), state.get("dreamon"), state.get("dreamon_stages"),
                   current(project / ".engineering-skills/capture.json")])


def prompt_inputs(project):
    """Check all prompt registration layers without adopting an unowned handler."""
    from installers.native import component_controls as controls
    from harness.state import project_binding

    profile = controls.profile_config()
    configs = [config for _, config in controls.codex_layers(project)]
    # Require explicit enablement and a discoverable version for each active plugin.
    list(controls.enabled_plugin_manifests(profile.parent, configs))
    markets = controls.enabled_engineering_marketplaces(configs)
    configs.append(controls.optional_json(profile.with_name("hooks.json"))[2])
    project_hooks = controls.optional_json(project / ".codex/hooks.json")[2]
    for event in (controls.HOOK_EVENT, *LIFECYCLE_EVENTS["codex"]):
        for market in markets:
            require(not controls.plugin_hook_possible(profile.parent, market, event),
                    f"review plugin {event} ownership before project activation")
        for config in configs:
            require(not any(all(word in entry.get("command", "") for word in ("launch.py", "harness", "hook"))
                            for group in controls.hook_groups(config, event) for entry in group["hooks"]),
                    f"another Codex {event} hook owns this operation")
        native = [entry for group in controls.hook_groups(project_hooks, event) for entry in group["hooks"]
                  if all(word in entry.get("command", "") for word in ("launch.py", "harness", "hook"))]
        require(len(native) <= 1, f"duplicate native {event} owners")
    binding = project / ".engineering-skills/binding.json"
    require(project_binding(project) in (None, binding), "parent project owns the runtime")
    paths = [profile, profile.with_name("hooks.json"), project / ".codex/config.toml",
             binding, binding.with_name("run.py")]
    if binding.exists():
        from harness.session_start import HELPER, ROUTER, pins, verified_runtime

        version, router, helper = pins(ROOT)
        runtime = verified_runtime(binding, version, helper)
        router_info = current(runtime / ROUTER)
        require(router_info and router_info[0] == router, "review the project runtime upgrade")
        paths.extend([runtime / HELPER, runtime / ROUTER, runtime / "engineering-package.json"])
    return {str(path): current(path) for path in paths}


def preview(stage, *, project=None, source=None, session_project=None, project_only=False, previous_activation=None):
    if previous_activation is not None:
        require(project_only and project, "launcher upgrade requires project-only prompt activation")
        previous_activation = [str(Path(previous_activation[0]).absolute()), previous_activation[1]]
    if project_only:
        check_scope(stage, project or session_project)
        require(source is None and len({project, session_project} - {None}) == 1,
                "project-only activation requires hook options for one project and no skills")
    stage.mkdir(mode=0o700)
    private(stage)
    plan = dict(
        launcher=launcher(),
        host="local",
        home=str(Path.home()),
        files=[],
        guards={},
        stamp=datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z"),
    )
    for name in ("installers/native/launch.py", "installers/native/codex_session_start.py", "scripts/eng_sk.py"):
        plan["guards"][str(ROOT / name)] = digest((ROOT / name).read_bytes())
    for module in (ROOT / "harness").glob("*.py"):
        plan["guards"][str(module)] = digest(module.read_bytes())
    if session_project:
        from harness.session_start import HELPER, ROUTER, pins, verified_runtime
        from installers.native.component_controls import profile_config

        binding = session_project / ".engineering-skills/binding.json"
        identity = pins(ROOT)
        runtime = verified_runtime(binding, identity[0], identity[2])
        profile = profile_config()
        paths = (binding, binding.with_name("run.py"), runtime / ROUTER, runtime / HELPER,
                 runtime / "engineering-package.json", profile, profile.with_name("hooks.json"),
                 session_project / ".codex/config.toml")
        plan["session_guards"] = {str(path): current(path) for path in paths}
        plan["session_project"] = str(session_project)
    if project_only:
        for name in ("installers/native/activate_local.py", "installers/native/component_controls.py",
                     "contracts/engineering-commands.json"):
            plan["guards"][str(ROOT / name)] = digest((ROOT / name).read_bytes())
        plan["project_only"] = str(project or session_project)
        plan["automation_guard"] = automation_guard(project or session_project)
        if project:
            plan["prompt_guards"] = prompt_inputs(project)
            require(direct(project / HOOK_OWNER)[0] is not None
                    or direct(project / ".codex/hooks.json")[0] is None
                    or direct(project / SESSION_OWNER)[0] is not None,
                    "existing hooks.json requires manual integration")
        plan["unchanged"] = {}
        if previous_activation is not None:
            plan["previous_activation"] = previous_activation
    for target, new, mode in changes(Path.home(), project, source, plan["stamp"], session_project,
                                     project_only=project_only, previous_activation=previous_activation):
        old, prior_mode = direct(target)
        if old == new and prior_mode == mode:
            if project_only:
                plan["unchanged"][str(target)] = [digest(old), mode]
            continue
        item = dict(path=str(target))
        for key, data, permissions in (
            ("after", new, mode),
            ("before", old, prior_mode),
        ):
            item[key] = None
            if data is not None:
                sha = digest(data)
                save(stage / sha, data)
                item[key] = [sha, permissions]
        plan["files"].append(item)
    save(stage / "plan.json", (json.dumps(plan, indent=2) + "\n").encode())
    return dict(
        approval=digest(plan),
        files=len(plan["files"]),
        preview=str(stage / "plan.json"),
    )


def current(path):
    data, mode = direct(path)
    return [digest(data), mode] if data is not None else None


def replace_bytes(path, data, mode, expected):
    require(current(path) == expected, f"stale target: {path}")
    if data is None:
        path.unlink()
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            try:
                f.write(data)
                f.flush()
                os.fchmod(f.fileno(), mode)
                os.fsync(f.fileno())
                require(current(path) == expected, f"target changed: {path}")
                os.replace(tmp, path)
                directory = os.open(path.parent, os.O_DIRECTORY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
            finally:
                tmp.unlink(missing_ok=True)
    require(current(path) == ([digest(data), mode] if data is not None else None),
            f"result changed: {path}")


def replace(path, info, stage, expected):
    if info is None:
        replace_bytes(path, None, None, expected)
        return
    sha, mode = info
    data = (stage / sha).read_bytes()
    require(digest(data) == sha, "changed staged content")
    replace_bytes(path, data, mode, expected)


@contextmanager
def project_guard(project):
    """Serialize project hook writers without creating state in the user profile."""
    fd = os.open(project, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


@contextmanager
def activation_guard(*projects):
    with ExitStack() as stack:
        for project in sorted({*projects, Path.home()}):    # The lock of the home folder protects its shared files.
            stack.enter_context(project_guard(project))
        yield


def install(stage, approval, rollback=False):
    private(stage)
    plan = json.loads((stage / "plan.json").read_bytes())
    require(
        digest(plan) == approval and plan["home"] == str(Path.home()),
        "wrong preview or user",
    )
    source, target = ("after", "before") if rollback else ("before", "after")
    mode = "rollback" if rollback else "apply"
    projects = {Path(item["path"]).parents[1] for item in plan["files"]
                if Path(item["path"]).parts[-2:] in ((".codex", "hooks.json"), Path(HOOK_OWNER).parts,
                                                     Path(SESSION_OWNER).parts)}
    if "project_only" in plan:
        project = Path(plan["project_only"])
        check_scope(stage, project)
        allowed = {project / ".codex/hooks.json", project / HOOK_OWNER, project / SESSION_OWNER}
        require(all(Path(item["path"]) in allowed for item in plan["files"]),
                "project-only plan contains a shared target")
        guard = project_guard(project)
    else:
        guard = activation_guard(*projects)
    with guard:
        if "project_only" in plan:
            for path, state in plan["unchanged"].items():
                require(current(Path(path)) == state, f"project input changed: {path}")
            if not rollback:
                require(automation_guard(project) == plan["automation_guard"],
                        "DreamOn settings changed since preview")
            if not rollback and "prompt_guards" in plan:
                require(prompt_inputs(project) == plan["prompt_guards"], "prompt inputs changed")
            if not rollback and "previous_activation" in plan:
                before = [item["before"] for item in plan["files"] if item["path"] == str(project / HOOK_OWNER)]
                require(before == [previous_hook(project, *plan["previous_activation"])],
                        "previous activation no longer matches the upgrade")
        if not rollback:
            for path, sha in plan["guards"].items():
                require(
                    digest(direct(Path(path))[0]) == sha, f"launcher changed: {path}"
                )
        if not rollback and "session_project" in plan:
            from installers.native.component_controls import session_locations, session_handler_positions

            for path, state in plan["session_guards"].items():
                require(current(Path(path)) == state, f"startup input changed: {path}")
            hook_path, config, others = session_locations(Path(plan["session_project"]))
            require(not others, f"SessionStart ownership conflict: {hook_path} and {others[0]}" if others else "")
            require(len(session_handler_positions(config)) <= 1, "multiple project SessionStart owners")
        pending = []
        for item in plan["files"]:
            path = Path(item["path"])
            status = current(path)
            if status == item[target]:
                continue
            require(status == item[source], f"changed target: {path}")
            if item[target]:
                sha = item[target][0]
                require(
                    digest((stage / sha).read_bytes()) == sha, "changed staged content"
                )
            pending.append(item)
        if not rollback and pending and not (stage / "commenced.json").exists():
            require(
                len(pending) == len(plan["files"]),
                "target appeared or changed since preview",
            )
            save(stage / "commenced.json", json.dumps({"approval": approval}).encode())
        if rollback:
            require((stage / "commenced.json").exists(), "no installation to reverse")
        attempted = []
        receipt_path = stage / f"{mode}.json"
        before_receipt, before_receipt_mode = direct(receipt_path)
        try:
            for item in reversed(pending) if rollback else pending:
                attempted.append(item)
                replace(Path(item["path"]), item[target], stage, item[source])
            receipt = dict(action=mode, approval=approval, changed=len(pending), verified=len(plan["files"]))
            save(receipt_path, json.dumps(receipt).encode())
        except Exception:
            if "session_project" in plan or "project_only" in plan:
                for item in reversed(attempted):
                    path = Path(item["path"])
                    if current(path) == item[target]:
                        replace(path, item[source], stage, item[target])
                receipt_state = current(receipt_path)
                before_receipt_state = ([digest(before_receipt), before_receipt_mode]
                                        if before_receipt is not None else None)
                if receipt_state != before_receipt_state:
                    replace_bytes(receipt_path, before_receipt, before_receipt_mode, receipt_state)
            raise
        return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    cmd = subs.add_parser("preview")
    cmd.add_argument("--hook-project", type=Path,
                     help="register project-owned prompt, tool result and stop callbacks")
    cmd.add_argument("--project-only", action="store_true",
                     help="limit hook activation and receipts to one project and omit the shared launcher")
    cmd.add_argument("--session-hook-project", type=Path)
    cmd.add_argument("--previous-activation", nargs=2, metavar=("STAGE", "APPROVAL"),
                     help="verify the earlier project-only prompt activation for a launcher upgrade")
    cmd.add_argument("--skills", type=Path)
    for action in ("apply", "rollback"):
        cmd = subs.add_parser(action)
        cmd.add_argument("--approval", required=True)
    parser.add_argument("--stage", type=Path, required=True)
    args = parser.parse_args()
    stage = args.stage.absolute()
    try:
        if args.action == "preview":
            result = preview(
                stage,
                project_only=args.project_only,
                previous_activation=args.previous_activation,
                project=args.hook_project.absolute() if args.hook_project else None,
                source=args.skills.absolute() if args.skills else None,
                session_project=args.session_hook_project.absolute() if args.session_hook_project else None,
            )
        else:
            result = install(stage, args.approval, args.action == "rollback")
        print(json.dumps(result))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        record_stop(exc)
        parser.exit(2, f"activation: {exc}\n")


if __name__ == "__main__":
    main()
