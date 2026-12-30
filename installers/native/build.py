"""Build a code-only local marketplace for one native engineering plugin."""
import argparse
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = 'engineering-skills'
MARKETPLACE_NAME = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*')
LAUNCH = Path('installers/native/launch.py')
ROUTER = 'skills/engineering-router/SKILL.md'
PLUGIN_JSON_SCHEMAS = {'skills/knowledge-curation/agents/docling-items.json'}
PLUGIN_REFERENCE_DOCS = {'kb/SOURCE-BATCHES.md'}
PLUGIN_RUNTIME = {'skills/feature-tolerances/scripts/assess.py'}
SESSION_RUNTIME = {
    'harness/__init__.py', 'harness/checks.py', 'harness/session_start.py', 'harness/state.py', 'harness/commands.py',
    'harness/components.py', 'harness/policy.py', 'kb/database.py', 'contracts/engineering-commands.json',
    'installers/native/codex_session_start.py', 'installers/native/component_controls.py',
    'installers/native/activate_local.py', 'installers/multiclient/adapter/bind_runtime.py',
}
AGENTS = ROOT / 'installers/native/claude_agents'
# Seconds. This package sets no time limit of its own for a hook. Without a value the client applies its default. This is
# the greatest value: a client timer holds at most 2**31 - 1 milliseconds, and a greater delay ends at once.
CLAUDE_HOOK_SECONDS = (2**31 - 1) // 1000
# Claude Code adds these entries to an installed plugin folder. They are not package bytes.
CACHE_MARKS = {'.orphaned_at', '.in_use', '__pycache__'}
CLAUDE_COMMAND_SECONDS = 300
# The files of the hook that reads each shell command before it runs, and the time limit of one call in seconds.
COMMAND_HOOK = ('command_hook.py', 'command_check.py', 'command_rules.json')
COMMAND_HOOK_SECONDS = 5
# The default action of these signals ends the process without the rollback of an installation.
STOP_SIGNALS = (signal.SIGTERM, signal.SIGHUP)
# Claude Code runs this script at session start and adds its output to the context: the router loads before any other
# skill of the package, and the recorded work of the project follows it. Format: hooks/hooks.json and
# hookSpecificOutput.additionalContext of a SessionStart hook.
SESSION_START = '''import json, os, pathlib, sys
root = pathlib.Path(os.environ['CLAUDE_PLUGIN_ROOT'])
text = pathlib.Path(root, %r).read_text(encoding='utf-8')
try:
    sys.path.insert(0, str(root))
    from harness.session_start import recorded_work
    work = recorded_work(os.environ.get('CLAUDE_PROJECT_DIR') or os.getcwd())
except Exception as error:
    work = 'Recorded work of this project: unavailable: ' + type(error).__name__
if work:
    text += '\\n' + work
try:
    from harness.session_start import startup_log_line
    line = startup_log_line(os.environ.get('CLAUDE_PROJECT_DIR') or os.getcwd())
except Exception as error:
    line = 'Project log: unavailable: ' + type(error).__name__
if line:
    text += '\\n' + line
print(json.dumps({'hookSpecificOutput': {'hookEventName': 'SessionStart', 'additionalContext': text}}))
''' % ROUTER


def json_file(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')


def command_filter(checkout):
    """Return the shell script that starts the command hook for an event with the words of a rule.

    Most commands hold no such words. The start of Python takes more time than this test."""
    rules = json.loads((ROOT / 'harness/command_rules.json').read_text(encoding='utf-8'))
    # Without -B, Python keeps the compiled module in hooks/__pycache__, and the next start takes less time.
    python = shlex.join([str(checkout / '.venv/bin/python3'), '-I', '-S'])
    lines = ['# build.py writes this file from command_rules.json.', 'read -r event',
             'case $event in *}) ;; *) event=$event$(cat) ;; esac', 'found=']
    for groups in (option for rule in rules['rules'] for option in rule['words']):
        test = 'found=1'
        for group in reversed(groups):
            test = 'case $event in ' + '|'.join(f'*{shlex.quote(word)}*' for word in group) + f') {test} ;; esac'
        lines.append(test)
    lines.append('[ -z "$found" ] || printf %s "$event" | ' + python
                 + f' "${{CLAUDE_PLUGIN_ROOT}}/hooks/command_hook.py" claude {shlex.quote(str(checkout))}')
    return '\n'.join(lines) + '\n'


def build(destination, host, *, actions=False, prompt_hook=None, command_skills=False, session_hook=False,
          marketplace_name="engineering-local", checkout=None):
    """Build from ROOT. The plugin starts the programs of `checkout`, which is ROOT or the checkout of an exported commit."""
    checkout = ROOT if checkout is None else checkout.absolute()
    if checkout.resolve() != checkout or not (checkout / LAUNCH).is_file():
        raise ValueError('the checkout holds no launcher: ' + str(checkout))
    if not MARKETPLACE_NAME.fullmatch(marketplace_name):
        raise ValueError("invalid marketplace name")
    destination = destination.absolute()
    if destination.exists() or destination.is_symlink() or destination.is_relative_to(ROOT):
        raise ValueError('use a new marketplace directory outside the engineering checkout')
    if destination.parent.resolve() != destination.parent:
        raise ValueError('marketplace parent must be a direct directory')
    package = json.loads((ROOT / 'engineering-package.json').read_text(encoding='utf-8'))
    from installers.native.command_skills import verify
    from scripts.package import broken_links, verify_route_sections

    verify_route_sections(package, ROOT)
    generated = verify(ROOT, package) if 'command_skills' in package else {}
    if command_skills and (host != 'codex' or not generated):
        raise ValueError('command skill bundling requires a Codex package with generated command skills')
    if session_hook and host != 'codex':
        raise ValueError('the optional session-hook layout is a Codex build setting')
    if prompt_hook is None:
        prompt_hook = host == 'claude'
    extension = '.codex-plugin' if host == 'codex' else '.claude-plugin'
    marketplace_dir = '.agents/plugins' if host == 'codex' else extension
    launcher = str(checkout / LAUNCH)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        stage = Path(temp) / 'marketplace'
        plugin = stage / 'plugins' / PACKAGE
        manifest = dict(name=PACKAGE, version=package['version'],
                        description='Engineering roles, writing, and source-backed knowledge tools.')
        if host == 'codex':
            manifest['mcpServers'] = './.mcp.json'
            if session_hook:
                manifest['hooks'] = './hooks/hooks.json'
        json_file(plugin / extension / 'plugin.json', manifest)
        json_file(plugin / '.mcp.json', dict(mcpServers={
            'engineering-knowledge': dict(command='uv', args=['run', '--no-sync', '--offline', '--no-cache',
                                                               '--project', str(checkout), 'python', '-B', launcher, 'mcp'])}))
        if actions:
            servers = json.loads((plugin / '.mcp.json').read_text())
            servers["mcpServers"]["engineering-actions"] = dict(
                command="uv", args=["run", "--no-sync", "--offline", "--no-cache",
                                    "--project", str(checkout), "python", "-B", launcher, "actions"])
            json_file(plugin / ".mcp.json", servers)
        source = {'source': 'local', 'path': './plugins/' + PACKAGE} if host == 'codex' else './plugins/' + PACKAGE
        json_file(stage / marketplace_dir / 'marketplace.json', dict(
            name=marketplace_name, owner={'name': PACKAGE}, plugins=[dict(name=PACKAGE, source=source)]))
        files = set(package['files'])
        runtime = PLUGIN_RUNTIME | {'LICENSE'} | (SESSION_RUNTIME if session_hook else set())
        missing_runtime = runtime.difference(files)
        if missing_runtime:
            raise ValueError(f'plugin runtime missing from the package files: {sorted(missing_runtime)}')
        skill_dirs = [Path(component['path']).parent for component in package['components']
                      if component['kind'] == 'skill']
        for entry in sorted(files):
            path = Path(entry)
            instructions = any(path.is_relative_to(parent) for parent in skill_dirs)
            references = path.parts[0] in {'profiles', 'docs'} or entry in PLUGIN_REFERENCE_DOCS
            skill_schema = entry in PLUGIN_JSON_SCHEMAS and entry in files and instructions
            skill_runtime = entry in runtime
            command_entry = command_skills and entry in generated
            # The Claude plugin is a complete package: a skill starts scripts that import harness/ and kb/, and
            # bind_runtime.py takes the plugin folder as its --runtime.
            packaged = host == 'claude'
            if not (packaged or path.suffix == '.md' and (instructions or references)
                    or skill_schema or skill_runtime or command_entry):
                continue
            if path.is_absolute() or (ROOT/path).resolve() != ROOT/path:
                raise ValueError('skill path must be direct and repository relative')
            target = plugin / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT/path, target)
            if host == 'claude' and entry in generated and path.name == 'SKILL.md':
                # The user can start the command. The model receives no description of it.
                opening, separator, rest = target.read_bytes().partition(b'---\n')
                if opening or not separator:
                    raise ValueError(f'command skill without frontmatter: {entry}')
                target.write_bytes(separator + b'disable-model-invocation: true\n' + rest)
        if not (plugin / ROUTER).is_file():
            raise ValueError(f'router skill missing from the package files: {ROUTER}')
        links = {}
        if host == 'claude':
            # The plugin copy of a command skill differs from its generator, so the copy of the package names none.
            json_file(plugin / 'engineering-package.json',
                      {key: value for key, value in package.items() if key != 'command_skills'})
            links = dict(broken_links=broken_links(
                package['files'], lambda name: (plugin / name).read_text(encoding='utf-8')))
            from installers.native.activate_local import launcher_change

            # The same script as the user launcher. The plugin folder is a home without an installed launcher.
            program = plugin / 'bin/eng_sk'
            program.parent.mkdir()
            program.write_bytes(launcher_change(plugin.resolve(), checkout)[1])
            program.chmod(0o755)
            (plugin / 'agents').mkdir()
            for agent in sorted(AGENTS.glob('*.md')):
                shutil.copyfile(agent, plugin / 'agents' / agent.name)
            (plugin / 'hooks').mkdir()
            (plugin / 'hooks/session_start.py').write_text(SESSION_START, encoding='utf-8')
            json_file(plugin / 'hooks/hooks.json', dict(hooks=dict(SessionStart=[dict(hooks=[dict(
                type='command', command=' '.join(
                    ['uv', 'run', '--no-sync', '--offline', '--no-cache', '--project', shlex.quote(str(checkout)),
                     'python', '-B', '"${CLAUDE_PLUGIN_ROOT}/hooks/session_start.py"']))])])))
        if session_hook:
            from harness.session_start import pins
            from installers.native.activate_local import session_handler

            json_file(plugin / "hooks/hooks.json", {"hooks": {"SessionStart": [
                {"hooks": [session_handler(ROOT, "plugin", pins(ROOT))]}]}})
        if prompt_hook:
            hooks = plugin / "hooks/hooks.json"
            hooks.parent.mkdir(exist_ok=True)
            spec = json.loads(hooks.read_text()) if hooks.exists() else {"hooks": {}}
            from installers.native.activate_local import LIFECYCLE_EVENTS, launcher as prompt_launcher

            command = shlex.join([*prompt_launcher(checkout), "hook"])
            if host == 'claude':
                # Exit code 2 of a Claude Code hook blocks the prompt or the stop. A launcher failure must not.
                command += " || exit 1"
            for event in ("UserPromptSubmit", *LIFECYCLE_EVENTS[host]):
                spec["hooks"][event] = [dict(hooks=[dict(type="command", command=command)])]
            if host == 'claude':
                spec["hooks"]["SubagentStart"] = [dict(hooks=[dict(type="command", command=command)])]
            json_file(hooks, spec)
        if host == 'claude':
            hooks = plugin / "hooks/hooks.json"
            spec = json.loads(hooks.read_text())
            for groups in spec["hooks"].values():
                groups[0]["hooks"][0]["timeout"] = CLAUDE_HOOK_SECONDS
            if prompt_hook:
                for name in COMMAND_HOOK:
                    shutil.copyfile(ROOT / 'harness' / name, plugin / 'hooks' / name)
                (plugin / 'hooks/command_hook.sh').write_text(command_filter(checkout), encoding='utf-8')
                script = '"${CLAUDE_PLUGIN_ROOT}/hooks/command_hook.sh"'
                # A missing or damaged file ends some shells with code 2, and code 2 stops the command of the agent.
                # The brackets keep such an end inside, and `exit 0` follows.
                spec["hooks"]["PreToolUse"] = [dict(matcher="Bash", hooks=[dict(
                    type="command", timeout=COMMAND_HOOK_SECONDS, command=f'([ -r {script} ] && . {script}); exit 0')])]
            json_file(hooks, spec)
        stage.rename(destination)
    return dict(host=host, marketplace=marketplace_name, plugin=PACKAGE, version=package['version'],
                command_skills=package.get('command_skills', []) if command_skills or host == 'claude' else [],
                **links)


def direct_file(path):
    if path.resolve() != path or not path.is_file():
        raise ValueError(f"expected a direct file: {path}")
    return path.read_bytes()


def plugin_version(path, extension=".codex-plugin"):
    manifest = json.loads(direct_file(path / extension / "plugin.json"))
    version = manifest.get("version")
    from installers.multiclient.adapter.bind_runtime import VERSION

    if manifest.get("name") != PACKAGE or not isinstance(version, str) or not VERSION.fullmatch(version):
        raise ValueError(f"unexpected Engineering Skills plugin manifest: {path}")
    return version


def version_key(version):
    from installers.multiclient.adapter.bind_runtime import version_key as numbers

    return numbers(version)


def staged_plugin(source, staged, marketplace):
    """Return the plugin folder of a staged marketplace that matches the registered one."""
    if json.loads(direct_file(source / marketplace)) != json.loads(direct_file(staged / marketplace)):
        raise ValueError("the staged marketplace does not match the registered local marketplace")
    if source / "plugins" / PACKAGE == staged / "plugins" / PACKAGE:
        raise ValueError("use a separate staged marketplace")
    return staged / "plugins" / PACKAGE


def recovery_folder(source):
    recovery = source / ".engineering-skills-recovery"
    if recovery.resolve() != recovery or (recovery.exists() and not recovery.is_dir()):
        raise ValueError("unsafe Engineering Skills source recovery directory")
    recovery.mkdir(mode=0o700, exist_ok=True)
    return recovery


def refuse_unfinished(source):
    """Stop before a change while an earlier replacement left a source folder outside its place."""
    recovery = recovery_folder(source)
    left = sorted(str(path) for pattern in ("update-*/previous", "restore-*/held") for path in recovery.glob(pattern))
    if left:
        current = source / "plugins" / PACKAGE
        raise ValueError(f"an earlier replacement did not finish and kept a source folder: {', '.join(left)}; "
                         f"put the wanted folder at {current}, move the others out of {recovery}, then run again")


def replace_source(source, incoming, extension, install):
    """Replace the registered package folder, call install(previous_hash) and keep the previous folder."""
    current = source / "plugins" / PACKAGE
    refuse_unfinished(source)
    plugin_version(current, extension)
    plugin_version(incoming, extension)
    if json.loads(direct_file(current / ".mcp.json")) != json.loads(direct_file(incoming / ".mcp.json")):
        raise ValueError("the staged package changes MCP registration")
    if any(path.is_symlink() for path in incoming.rglob("*")):
        raise ValueError("the staged plugin contains a symbolic link")
    recovery = recovery_folder(source)
    backup, seal = recovery / "previous", recovery / "previous.sha256"
    if backup.exists() or backup.is_symlink() or seal.exists() or seal.is_symlink():
        if installed_tree(backup) != direct_file(seal).decode():
            raise ValueError("existing Engineering Skills source recovery differs from its receipt")
    previous_hash = installed_tree(current)
    scratch = Path(tempfile.mkdtemp(prefix="update-", dir=recovery))
    saved, candidate = scratch / "previous", scratch / "candidate"
    shutil.copytree(incoming, candidate)
    candidate_hash = installed_tree(candidate)
    current.rename(saved)
    try:
        candidate.rename(current)
        result = install(previous_hash)
    except BaseException as exc:
        try:
            if current.exists() or current.is_symlink():
                if installed_tree(current) != candidate_hash:
                    raise ValueError("the current local source changed during replacement")
                current.rename(candidate)
            saved.rename(current)
        except (OSError, ValueError) as restore_error:
            raise ValueError(f"{restore_error}; source rollback is retained at {saved}") from exc
        shutil.rmtree(scratch)
        raise
    if candidate_hash == previous_hash:
        # The source did not change. The kept folder stays the source of the last change.
        shutil.rmtree(scratch)
        return dict(result, prior_source=str(backup) if backup.exists() else None)
    if backup.exists():
        shutil.rmtree(backup)
    saved.rename(backup)
    seal.write_text(previous_hash)
    scratch.rmdir()
    return dict(result, prior_source=str(backup))


def replace_codex(source, staged, profile):
    """Update only the package inside the existing local registration."""
    source, staged = source.absolute(), staged.absolute()
    incoming = staged_plugin(source, staged, ".agents/plugins/marketplace.json")
    return replace_source(source, incoming, ".codex-plugin",
                          lambda previous: install_codex(source, profile, prior_source_hash=previous))


def replace_claude(source, staged=None, profile=None):
    """Replace the registered Claude Code package by a staged one, or by the previous one without `staged`."""
    source = source.absolute()
    if staged is None:
        refuse_unfinished(source)
        recovery = recovery_folder(source)
        incoming = recovery / "previous"
        if installed_tree(incoming) != direct_file(recovery / "previous.sha256").decode():
            raise ValueError("existing Engineering Skills source recovery differs from its receipt")
    else:
        incoming = staged_plugin(source, staged.absolute(), ".claude-plugin/marketplace.json")
    result = replace_source(source, incoming, ".claude-plugin",
                            lambda previous: install_claude(source, profile, downgrade=staged is None))
    command = [sys.executable, "-B", str(Path(__file__).resolve()), "install-claude", str(source), "--restore"]
    if profile is not None:
        command += ["--claude-home", str(profile.absolute())]
    return dict(result, recovery=shlex.join(command) if result["prior_source"] else None)


def cache_tree(root):
    """Digest of an installed Claude Code plugin folder, without the entries that the host adds."""
    from installers.multiclient.adapter.bind_runtime import digest_files

    if root.resolve() != root or not root.is_dir():
        raise ValueError(f"expected a direct plugin directory: {root}")
    paths = [path.relative_to(root) for path in root.rglob("*")]
    paths = [path for path in paths if not CACHE_MARKS.intersection(path.parts)]
    if any((root / path).is_symlink() for path in paths):
        raise ValueError(f"invalid plugin tree: {root}")
    return digest_files(root, (path for path in paths if (root / path).is_file()))


class ClaudeHost:
    """The `claude plugin` commands and the installation records of one profile. This code writes no record."""

    def __init__(self, source, profile, work):
        self.work = work
        self.env = None if profile is None else dict(os.environ, CLAUDE_CONFIG_DIR=str(profile.absolute()))
        home = profile or Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
        self.home = home.absolute()
        self.records = self.home / "plugins"
        market = json.loads(direct_file(source / ".claude-plugin/marketplace.json"))
        self.market = market.get("name")
        if not isinstance(self.market, str) or not MARKETPLACE_NAME.fullmatch(self.market):
            raise ValueError("invalid marketplace name")
        matches = [entry for entry in market["plugins"] if entry["name"] == PACKAGE]
        if len(matches) != 1 or matches[0]["source"] != f"./plugins/{PACKAGE}":
            raise ValueError("expected one local Engineering Skills marketplace entry")
        known = self.records / "known_marketplaces.json"
        registered = json.loads(known.read_bytes()) if known.is_file() else {}
        if registered.get(self.market, {}).get("source") != {"source": "directory", "path": str(source)}:
            raise ValueError(f"Claude Code marketplace {self.market} has a different registered source")
        self.selector = f"{PACKAGE}@{self.market}"
        self.cache = self.records / "cache" / self.market / PACKAGE

    def run(self, *args, cwd=None):
        result = subprocess.run(["claude", "plugin", *args], cwd=cwd or self.work, env=self.env,
                                capture_output=True, text=True, timeout=CLAUDE_COMMAND_SECONDS)
        if result.returncode:
            detail = (result.stderr.strip() or result.stdout.strip())
            raise ValueError(f"claude plugin {' '.join(args)} failed: {detail}")
        return result.stdout

    def entries(self):
        """Return the installation records by (scope, project path)."""
        record = self.records / "installed_plugins.json"
        rows = json.loads(record.read_bytes())["plugins"].get(self.selector, []) if record.is_file() else []
        return {(row["scope"], row.get("projectPath")): row for row in rows}

    def loaded_skill_copies(self, plugin):
        """Return the profile skills that repeat a command skill of the plugin with its description in the model context."""
        return [str(copy.parent) for skill in sorted(plugin.glob("skills/eng_sk_*"))
                if (copy := self.home / "skills" / skill.name / "SKILL.md").is_file()
                and b"\ndisable-model-invocation: true\n" not in copy.read_bytes()]

    def enabled(self, key):
        scope, project = key
        rows = json.loads(self.run("list", "--json", cwd=project))
        return next((row["enabled"] for row in rows if row["id"] == self.selector and row["scope"] == scope
                     and row.get("projectPath") == project), True)

    def tree(self, row):
        path = Path(row["installPath"])
        if path != self.cache / row["version"]:
            raise ValueError(f"unexpected Claude Code installation path: {path}")
        return cache_tree(path)

    def add(self, key, enabled):
        scope, project = key
        self.run("install", self.selector, "--scope", scope, "--json", cwd=project)
        if not enabled:
            self.run("disable", self.selector, "--scope", scope, cwd=project)

    def align(self, targets, version, digest):
        """Make each target installation hold the source bytes. targets maps (scope, project) to its enabled state."""
        self.run("marketplace", "update", self.market)
        for key, enabled in targets.items():
            row = self.entries().get(key)
            if row is None:
                self.add(key, enabled)
            elif row["version"] != version:
                self.run("update", self.selector, "--scope", key[0], "--json", cwd=key[1])
        # Claude Code keeps the cache of an unchanged version. A new installation copies the source again.
        stale = [key for key in targets if (row := self.entries().get(key)) is None
                 or row["version"] != version or self.tree(row) != digest]
        for key in stale:
            if key in self.entries():
                self.run("uninstall", self.selector, "--scope", key[0], "--keep-data", "--json", cwd=key[1])
        for key in stale:
            self.add(key, targets[key])
        for key in targets:
            row = self.entries().get(key)
            if row is None or row["version"] != version or self.tree(row) != digest:
                raise ValueError("installed plugin differs from the verified local source")


def install_claude(source, profile=None, *, downgrade=False):
    """Install or update the registered Claude Code plugin in each scope that holds it, or in the user scope."""
    source = source.absolute()
    if any(path.resolve() != path or not path.is_dir() for path in (source, *([profile.absolute()] if profile else []))):
        raise ValueError("expected direct local marketplace and Claude Code profile directories")
    plugin = source / "plugins" / PACKAGE
    version = plugin_version(plugin, ".claude-plugin")
    digest = cache_tree(plugin)
    work = Path(tempfile.mkdtemp(prefix="engineering-skills-claude-")).resolve()
    keep_work = False
    try:
        host = ClaudeHost(source, profile, work)
        # A `claude plugin` command of a project or local scope starts in the project folder.
        records = host.entries()
        before = {key: row for key, row in records.items() if key[1] is None or Path(key[1]).is_dir()}
        skipped = [dict(scope=key[0], projectPath=key[1], version=row["version"], reason="project folder is absent")
                   for key, row in records.items() if key not in before]
        if not downgrade and any(version_key(row["version"]) > version_key(version) for row in before.values()):
            raise ValueError("replacement would downgrade the installed plugin")
        targets = {key: host.enabled(key) for key in before} or {("user", None): True}
        snapshots = {}
        for key, row in before.items():
            installed = Path(row["installPath"])
            if installed.is_dir() and row["version"] not in snapshots:
                host.tree(row)
                snapshots[row["version"]] = work / row["version"]
                shutil.copytree(installed, snapshots[row["version"]], ignore=shutil.ignore_patterns(*CACHE_MARKS))
        try:
            host.align(targets, version, digest)
        except BaseException as exc:
            try:
                restore_claude(host, source, before, targets, snapshots)
            except (OSError, ValueError, subprocess.SubprocessError) as restore_error:
                keep_work = True
                raise ValueError(f"{exc}; {restore_error}; installed plugin snapshots are retained at {work}") from exc
            raise
        after = host.entries()
    finally:
        if not keep_work:
            shutil.rmtree(work)
    rows = [dict(scope=scope, projectPath=project, enabled=targets[scope, project],
                 old_version=before.get((scope, project), {}).get("version"),
                 installedPath=after[scope, project]["installPath"]) for scope, project in targets]
    changed = any(before.get(key) != after[key] for key in targets)
    return dict(status="INSTALLED" if changed else "UNCHANGED", pluginId=host.selector, version=version,
                old_version=rows[0]["old_version"], installations=rows, skipped=skipped,
                user_skill_copies=host.loaded_skill_copies(plugin), prior_source=None, recovery=None)


def restore_claude(host, source, before, targets, snapshots):
    """Return each installation to its prior version with the same commands, from a snapshot of its prior bytes."""
    for key in targets:
        if key not in before and key in host.entries():
            host.run("uninstall", host.selector, "--scope", key[0], "--keep-data", "--json", cwd=key[1])
    current = source / "plugins" / PACKAGE
    for version, snapshot in snapshots.items():
        chosen = {key: targets[key] for key, row in before.items() if row["version"] == version}
        digest = cache_tree(snapshot)
        entries = host.entries()
        if all(key in entries and entries[key]["version"] == version and host.tree(entries[key]) == digest
               for key in chosen):
            continue
        scratch = Path(tempfile.mkdtemp(prefix="restore-", dir=recovery_folder(source)))
        held, lent = scratch / "held", scratch / "lent"
        shutil.copytree(snapshot, lent)
        current.rename(held)
        try:
            lent.rename(current)
            host.align(chosen, version, digest)
        finally:
            if current.exists():
                current.rename(lent)
            held.rename(current)
        shutil.rmtree(scratch)


def installed_tree(root):
    from installers.multiclient.adapter.bind_runtime import BindError, tree_hash

    if root.resolve() != root or not root.is_dir():
        raise ValueError(f"expected a direct plugin directory: {root}")
    try:
        return tree_hash(root)
    except BindError as exc:
        raise ValueError(f"invalid plugin tree: {root}") from exc


def install_codex(source, profile, *, prior_source_hash=None):
    """Replace one locally registered Engineering Skills plugin."""
    source, profile = source.absolute(), profile.absolute()
    if any(path.resolve() != path or not path.is_dir() for path in (source, profile)):
        raise ValueError("expected direct local marketplace and Codex profile directories")
    market = json.loads(direct_file(source / ".agents/plugins/marketplace.json"))
    name = market.get("name")
    if not isinstance(name, str) or not MARKETPLACE_NAME.fullmatch(name):
        raise ValueError("invalid marketplace name")
    relative = f"./plugins/{PACKAGE}"
    matches = [entry for entry in market["plugins"] if entry["name"] == PACKAGE]
    if len(matches) != 1 or matches[0]["source"] != {"source": "local", "path": relative}:
        raise ValueError("expected one local Engineering Skills marketplace entry")
    config = tomllib.loads(direct_file(profile / "config.toml").decode())
    registration = config.get("marketplaces", {}).get(name, {})
    if registration.get("source_type") != "local" or registration.get("source") != str(source):
        raise ValueError(f"Codex marketplace {name} has a different registered source")
    plugin = source / relative
    version = plugin_version(plugin)
    cache = profile / "plugins/cache" / name / PACKAGE
    if cache.resolve() != cache or (cache.exists() and not cache.is_dir()):
        raise ValueError("unsafe Engineering Skills plugin cache")
    installed = cache / version
    source_hash = installed_tree(plugin)
    prior = {}
    for previous in sorted(cache.iterdir()) if cache.exists() else ():
        if previous.name != plugin_version(previous):
            raise ValueError("cached directory name differs from its plugin version")
        if version_key(previous.name) > version_key(version):
            raise ValueError("replacement would downgrade the installed plugin")
        prior[previous] = installed_tree(previous)
    recovery = profile / "engineering-skills-recovery"
    if recovery.resolve() != recovery or (recovery.exists() and not recovery.is_dir()):
        raise ValueError("unsafe Engineering Skills recovery directory")
    selector = f"{PACKAGE}@{name}"
    expected = {"pluginId": selector, "name": PACKAGE, "marketplaceName": name,
                "version": version, "installedPath": str(installed)}
    work = Path(tempfile.mkdtemp(prefix="engineering-skills-codex-"))
    snapshots = work / "previous"
    for previous in prior:
        shutil.copytree(previous, snapshots / previous.name)
        if installed_tree(snapshots / previous.name) != prior[previous]:
            raise ValueError("prior cache changed while it was being preserved")
    try:
        result = subprocess.run(["codex", "plugin", "add", selector, "--json"],
                                cwd=work, env=dict(os.environ, CODEX_HOME=str(profile)), capture_output=True, text=True)
        if result.returncode:
            raise ValueError(f"local Codex plugin installation failed: {result.stderr.strip()}")
        receipt = json.loads(result.stdout)
        if any(receipt.get(key) != value for key, value in expected.items()):
            raise ValueError("Codex installation receipt differs from the verified local source")
        if installed_tree(installed) != source_hash:
            raise ValueError("installed plugin tree differs from the verified local source")
        remaining = [path for path in prior if path != installed and (path.exists() or path.is_symlink())]
        if any(installed_tree(path) != prior[path] for path in remaining):
            raise ValueError("prior cache bytes changed during installation")
    except BaseException as exc:
        try:
            if prior:
                if cache.resolve() != cache:
                    raise
                cache.mkdir(parents=True, exist_ok=True)
                for previous in prior:
                    if previous.exists() or previous.is_symlink():
                        if installed_tree(previous) == prior[previous]:
                            continue
                        recovery.mkdir(mode=0o700, exist_ok=True)
                        folder = Path(tempfile.mkdtemp(prefix=f"{name}-failed-", dir=recovery))
                        previous.rename(folder / previous.name)
                    shutil.copytree(snapshots / previous.name, previous)
            if installed not in prior and installed.exists() and installed_tree(installed) == source_hash:
                shutil.rmtree(installed)
        except (OSError, ValueError) as restore_error:
            raise ValueError(f"{restore_error}; cache rollback snapshots are retained at {snapshots}") from exc
        shutil.rmtree(work)
        raise
    shutil.rmtree(work)
    retired = []
    for previous in remaining:
        identity = prior[previous]
        if installed_tree(previous) != identity:
            raise ValueError("prior cache bytes changed before retirement")
        if identity == prior_source_hash:
            shutil.rmtree(previous)
            continue
        recovery.mkdir(mode=0o700, exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix=f"{name}-", dir=recovery))
        destination = folder / previous.name
        previous.rename(destination)
        retired.append(str(destination))
    cleanup = ("retired" if remaining else "retired_by_codex"
               if any(path != installed for path in prior) else "not_needed")
    return dict(status="INSTALLED", **expected, prior_cache=cleanup, retired_paths=retired)


class Stopped(BaseException):
    """A stop signal. Each installation step undoes its change and raises this again."""


def stop(signum, frame):
    for name in STOP_SIGNALS:
        signal.signal(name, lambda *_: None)  # a second signal must not stop the rollback
    raise Stopped(signal.Signals(signum))


def registered_checkout(source, checkout=None):
    """The checkout whose environment the MCP registration starts: `checkout`, or the one that the plugin of the marketplace names."""
    if checkout is not None:
        return checkout
    try:
        words = json.loads((source / 'plugins' / PACKAGE / '.mcp.json').read_text())['mcpServers']['engineering-knowledge']['args']
        return Path(words[words.index('--project') + 1])
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        return ROOT


def reply(result, root, install=False, seconds=None):
    """Print the result with the state of the PostgreSQL driver. Return the reason when its requested installation failed.

    A collection in a file needs no driver, so an absent driver changes no other result. seconds: a time limit, and 0 sets none."""
    from harness.local_models import driver_state, install_driver

    fault, options = None, dict(root=root, **({} if seconds is None else dict(seconds=seconds)))
    if install:
        try:
            install_driver(**options)
        except ValueError as exc:
            fault = exc
    print(json.dumps(dict(result, postgresql=driver_state(**options))))
    return fault


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('host', choices=('codex', 'claude', 'install-codex', 'install-claude'))
    parser.add_argument('destination', type=Path)
    parser.add_argument('--marketplace-name', default='engineering-local')
    parser.add_argument('--codex-home', type=Path)
    parser.add_argument('--claude-home', type=Path, help="Claude Code profile folder for install-claude")
    parser.add_argument('--restore', action='store_true', help="install-claude: install the previous source again")
    parser.add_argument("--staged-marketplace", type=Path)
    parser.add_argument("--checkout", type=Path, help="checkout whose launcher the plugin starts (default: this package)")
    parser.add_argument("--actions", action="store_true")
    parser.add_argument("--prompt-hook", action=argparse.BooleanOptionalAction, default=None,
                        help="include prompt routing and the host callbacks (default: claude on, codex off)")
    parser.add_argument("--command-skills", action="store_true", help="bundle the separate Codex plugin command layout")
    parser.add_argument("--postgresql", action="store_true",
                        help="also install the driver of PostgreSQL into the environment that the MCP registration starts")
    parser.add_argument("--postgresql-seconds", type=float, metavar="SECONDS",
                        help="time limit for the test and for the installation of the driver; 0 sets no limit")
    startup = parser.add_mutually_exclusive_group()
    startup.add_argument("--session-hook", dest="session_hook", action="store_true",
                         help="include the Codex SessionStart layout for a qualified host")
    startup.add_argument("--no-session-hook", dest="session_hook", action="store_false",
                         help="omit Codex SessionStart (default)")
    parser.set_defaults(session_hook=False)
    args = parser.parse_args()
    if args.host.startswith("install-"):
        for name in STOP_SIGNALS:
            if signal.getsignal(name) != signal.SIG_IGN:
                signal.signal(name, stop)
    try:
        if args.host.startswith("install-") and (
                args.actions or args.prompt_hook is not None or args.command_skills or args.session_hook
                or args.marketplace_name != "engineering-local"):
            raise ValueError("pass build flags when generating the marketplace")
        if args.host != "install-claude" and (args.claude_home is not None or args.restore):
            raise ValueError("--claude-home and --restore apply to install-claude")
        if args.host == "install-claude":
            if args.codex_home is not None or (args.restore and args.staged_marketplace is not None):
                raise ValueError("install-claude takes --staged-marketplace or --restore, without --codex-home")
            result = (replace_claude(args.destination, args.staged_marketplace, args.claude_home)
                      if args.staged_marketplace or args.restore
                      else install_claude(args.destination, args.claude_home))
        elif args.host == "install-codex":
            profile = args.codex_home or Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
            result = (replace_codex(args.destination, args.staged_marketplace, profile)
                      if args.staged_marketplace else install_codex(args.destination, profile))
        else:
            if args.checkout is not None and (args.host != 'claude'):
                raise ValueError("--checkout applies to a Claude Code build")
            if args.codex_home is not None or args.staged_marketplace is not None:
                raise ValueError("--codex-home applies to install-codex; --staged-marketplace applies to an installation")
            result = build(args.destination, args.host, actions=args.actions,
                           prompt_hook=args.prompt_hook, command_skills=args.command_skills,
                           session_hook=args.session_hook, marketplace_name=args.marketplace_name,
                           checkout=args.checkout)
        fault = reply(result, registered_checkout(args.destination, args.checkout), args.postgresql, args.postgresql_seconds)
        if fault:
            parser.exit(2, f'native plugin: {args.host} is complete, and the PostgreSQL driver is not installed: {fault}\n')
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as exc:
        from harness.checks import record_stop
        record_stop(exc)
        parser.exit(2, f'native plugin: {exc}\n')
    except Stopped as exc:
        signum, = exc.args
        parser.exit(128 + signum, f'native plugin: stopped by {signum.name}\n')


if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))
    main()
