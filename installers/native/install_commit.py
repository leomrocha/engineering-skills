"""Install one commit of this checkout in one project, or return to the version that was active before.

    uv run --offline --no-sync python -B installers/native/install_commit.py COMMIT
    uv run --offline --no-sync python -B installers/native/install_commit.py --return

The program exports the package files of the commit, adds the commit hash to the version, for example 1.2.003-0a1b2c3d,
replaces the project runtime and the registered Claude Code plugin, and starts the installed program once as a check.
It reads no file of the working tree for the installed package. Each earlier runtime folder stays, because a running
program can use it. The receipt and upgrade stage stand in private user state outside the project.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from harness.checks import record_stop  # noqa: E402
from harness.state import Store, binding_damage, digest, private, require, save  # noqa: E402
from installers.multiclient.adapter.bind_runtime import VERSION, read_manifest, stage_runtime, tree_hash  # noqa: E402
from installers.native.build import ClaudeHost, PACKAGE, direct_file, replace_claude  # noqa: E402

MANIFEST = "engineering-package.json"
UPGRADE = "installers/multiclient/adapter/project_upgrade.py"
MARKET = "engineering-local"


def git(checkout, *words):
    done = subprocess.run(["git", "-C", str(checkout), *words], capture_output=True)
    require(done.returncode == 0, "git " + words[0] + ": " + done.stderr.decode(errors="replace").strip())
    return done.stdout


def program(*words, cwd=None):
    done = subprocess.run([sys.executable, "-B", *map(str, words)], cwd=cwd, capture_output=True, text=True)
    require(done.returncode == 0, f"{Path(words[0]).name}: {done.stderr.strip() or done.stdout.strip()}")
    return json.loads(done.stdout)


def change_project(*words, cwd):
    """Run a step that writes the runtime of the project. A stop signal has its effect after the end of this step, because
    a half-written runtime blocks each installed program of the project."""
    earlier = signal.pthread_sigmask(signal.SIG_BLOCK, (signal.SIGTERM, signal.SIGHUP, signal.SIGINT))
    try:
        return program(*words, cwd=cwd)
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, earlier)


def export(checkout, commit, folder):
    """Write the package files of one commit below folder. Return the version that names the commit."""
    manifest = json.loads(git(checkout, "show", f"{commit}:{MANIFEST}"))
    require(UPGRADE in manifest["files"] and "installers/native/install_commit.py" in manifest["files"],
            "the package of this commit cannot name its commit. Install a later commit")
    archive = folder.with_suffix(".tar")
    archive.write_bytes(git(checkout, "archive", "--format=tar", commit, "--", *manifest["files"]))
    with tarfile.open(archive) as stream:
        stream.extractall(folder, filter="data")
    archive.unlink()
    return stamp(folder, commit)


def stamp(folder, commit):
    """Add the commit to the version of an exported package and renew the section map that holds this version."""
    path = folder / MANIFEST
    manifest = json.loads(path.read_text(encoding="utf-8"))
    match = VERSION.fullmatch(manifest["version"])
    require(match and match[1] == manifest["version"], "the tracked version must be major.minor.patch")
    manifest["version"] += "-" + commit[:8]
    if "route_sections" in manifest:
        package = runpy.run_path(str(folder / "scripts/package.py"))
        data = package["route_index_bytes"](package["generate_route_sections"](manifest, folder))
        (folder / manifest["route_sections"]["path"]).write_bytes(data)
        manifest["route_sections"]["sha256"] = digest(data)
    path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest["version"]


def active(project):
    """Return the version, the commit and the runtime folder that the binding of the project names."""
    path = project / ".engineering-skills" / "binding.json"
    damage = binding_damage(path)
    require(not damage, damage)
    binding = json.loads(path.read_text(encoding="utf-8"))
    version = binding["package_version"]
    return dict(version=version, commit=version.partition("-")[2] or None, runtime=binding["runtime_path"])


def place_runtime(project, source):
    """Put the new runtime beside the earlier ones. The upgrade then changes only the binding and the launcher."""
    version, files = read_manifest(source)
    home = project / ".engineering-skills" / "runtime"
    with tempfile.TemporaryDirectory(prefix=".install-", dir=home) as work:
        stage = Path(work) / "runtime"
        stage_runtime(source, files, stage)
        target = home / f"{version}-{tree_hash(stage)[:12]}"
        if not target.exists():
            os.rename(stage, target)
    return target


def check(project, version):
    """Start the installed program and compare the version that it belongs to."""
    now = active(project)
    require(now["version"] == version, f"the project uses {now['version']}, not {version}")
    status = program(project / ".engineering-skills" / "run.py", "scripts/eng_sk.py", "/eng_sk_dreamon", "status", cwd=project)
    require(status.get("status") in ("OK", "PARTIAL"), "the installed program gives no DreamOn status")
    return dict(now, dreamon=status["state"])


def registered_market(checkout, profile):
    """Return the folder of the registered local marketplace of the Claude Code plugin, or None."""
    home = profile or Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    known = home / "plugins/known_marketplaces.json"
    source = json.loads(known.read_text()).get(MARKET, {}).get("source", {}) if known.is_file() else {}
    folder = Path(source["path"]) if source.get("source") == "directory" else None
    return folder if folder and (folder / "plugins" / PACKAGE).is_dir() else None


def plugin_versions(market, profile, work):
    return sorted({row["version"] for row in ClaudeHost(market, profile, work).entries().values()})


def installation_homes(store):
    default = Path.home() / ".local/state"
    configured = Path(os.environ.get("XDG_STATE_HOME") or default)
    return tuple(state / "engineering-skills" / "installations" / store.key
                 for state in dict.fromkeys((configured, default)))


def external_path(path, project):
    return path.resolve() == path and not path.is_relative_to(project) and not project.is_relative_to(path)


def prepare_installation_home(store):
    reasons = []
    for home in installation_homes(store):
        try:
            require(external_path(home, store.project), "choose a direct state directory outside the project")
            private(home.parent)
            private(home)
            require(os.access(home, os.W_OK | os.X_OK), "the installer needs write and search access")
            return home
        except (OSError, ValueError) as error:
            reasons.append(f"{home}: {error}")
    raise ValueError("no private state directory for commit installations: " + "; ".join(reasons))


def roll_back(project, stage, plan):
    saved = json.loads(direct_file(stage / "plan.json"))
    require(saved["project"] == str(project), f"upgrade stage belongs to another project: {stage}")
    return change_project(ROOT / UPGRADE, "rollback", "--stage-dir", stage, "--approval", plan, cwd=project)


def install(project, commit, *, checkout=ROOT, plugin=True, profile=None):
    store = Store(project)
    with store.lock(f"install-{store.key}.lock", wait=False) as held:
        require(held, "another commit installation or return holds the project lock")
        return install_locked(store, commit, checkout, plugin, profile)


def install_locked(store, commit, checkout, plugin, profile):
    project = store.project
    commit = git(checkout, "rev-parse", "--verify", commit + "^{commit}").decode().strip()
    before = active(project)
    journal = project / ".engineering-skills/update-journal.json"
    require(not journal.exists() and not journal.is_symlink(), f"recover the interrupted project update first: {journal}")
    home = prepare_installation_home(store)
    with tempfile.TemporaryDirectory(prefix=".export-", dir=home) as work:
        source = Path(work).resolve() / "package"
        source.mkdir()
        version = export(checkout, commit, source)
        folder = home / version
        require(before["version"] != version, f"the project already uses {version}")
        # A receipt of an earlier installation of this commit describes another start version.
        if folder.exists() or folder.is_symlink():
            private(folder)
            folder.rename(home / f"{version}.{datetime.now(timezone.utc):%Y%m%dT%H%M%S%f}")
        folder.mkdir(mode=0o700)
        market = registered_market(checkout, profile) if plugin else None
        if market:
            candidate = source.parent / "marketplace"
            program(source / "installers/native/build.py", "claude", candidate, "--checkout", checkout)
        place_runtime(project, source)
        stage = folder / "stage"
        receipt_path = folder / "receipt.json"
        plan = program(source / UPGRADE, "stage", "--project", project, "--stage-dir", stage,
                       "--runtime", source, "--keep-runtimes", cwd=project)["plan_id"]
        try:
            change_project(source / UPGRADE, "apply", "--stage-dir", stage, "--approval", plan, cwd=project)
            after = check(project, version)
            result = replace_claude(market, candidate, profile) if market else None
            receipt = dict(status="INSTALLED", commit=commit, version=version, before=before, after=after, plan=plan,
                           plugin=None if result is None else dict(marketplace=str(market), old_version=result["old_version"],
                                                                   version=result["version"], prior_source=result["prior_source"]),
                           date=datetime.now(timezone.utc).isoformat(timespec="seconds"), receipt=str(receipt_path),
                           sessions="A running session keeps its loaded hooks, skills and agents. A new session loads the new ones.")
            save(receipt_path, json.dumps(receipt, indent=2).encode())
        except BaseException:
            if not receipt_path.exists() and not journal.exists() and active(project)["version"] == version:
                roll_back(project, stage, plan)
            raise
        # The runtime stands in the project. The stage needs no second copy for a return.
        try:
            shutil.rmtree(stage / "after")
        except OSError as error:
            receipt["stage_cleanup"] = dict(path=str(stage / "after"), reason=str(error))
    return receipt


def go_back(project, *, profile=None):
    """Return the project and the plugin to the version before the present one."""
    store = Store(project)
    with store.lock(f"install-{store.key}.lock", wait=False) as held:
        require(held, "another commit installation or return holds the project lock")
        return go_back_locked(store, profile)


def go_back_locked(store, profile):
    project = store.project
    before = active(project)
    version = before["version"]
    require(VERSION.fullmatch(version), f"invalid installed package version: {version}")
    homes = dict.fromkeys((*installation_homes(store), store.base / "installations"))
    matches = []
    unavailable = []
    for home in homes:
        folder = home / version
        path = folder / "receipt.json"
        try:
            if not external_path(folder, project) or not (path.exists() or path.is_symlink()):
                continue
            private(folder)
            receipt = json.loads(direct_file(path))
        except OSError as error:
            unavailable.append(f"{path}: {error}")
            continue
        if receipt["status"] == "INSTALLED" and receipt["version"] == version:
            matches.append((folder, receipt))
    locations = ", ".join(map(str, homes))
    if unavailable:
        locations += "; unavailable: " + "; ".join(unavailable)
    require(matches, f"no active installation receipt matches {version} in {locations}")
    require(len(matches) == 1, f"multiple active installation receipts match {version}")
    (folder, receipt), = matches
    roll_back(project, folder / "stage", receipt["plan"])
    after = check(project, receipt["before"]["version"])
    plugin = None
    if receipt["plugin"]:
        result = replace_claude(Path(receipt["plugin"]["marketplace"]), profile=profile)
        plugin = dict(old_version=result["old_version"], version=result["version"])
    save(folder / "receipt.json", json.dumps(dict(receipt, status="RETURNED"), indent=2).encode())
    return dict(status="RETURNED", before=before, after=after, plugin=plugin)


def stop(number, frame):
    """End the program with an exception, so `install` returns to the earlier version. A second signal changes nothing."""
    for name in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(name, signal.SIG_IGN)
    raise SystemExit(128 + number)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("commit", nargs="?", help="the commit to install")
    parser.add_argument("--return", dest="back", action="store_true", help="return to the version before the present one")
    parser.add_argument("--project", type=Path, default=Path.cwd(), help="project with a runtime binding (default: current directory)")
    parser.add_argument("--no-plugin", action="store_true", help="leave the registered Claude Code plugin as it is")
    parser.add_argument("--claude-home", type=Path, help="Claude Code profile folder")
    args = parser.parse_args()
    for number in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(number, stop)
    try:
        require(bool(args.commit) is not args.back, "give one commit or --return")
        project = args.project.resolve()
        profile = args.claude_home.absolute() if args.claude_home else None
        value = (go_back(project, profile=profile) if args.back else
                 install(project, args.commit, plugin=not args.no_plugin, profile=profile))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        record_stop(error)
        parser.exit(2, json.dumps(dict(status="BLOCKED", reason=str(error))) + "\n")
    print(json.dumps(value, indent=2))


if __name__ == "__main__":
    main()
