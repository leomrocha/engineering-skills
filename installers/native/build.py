"""Build a code-only local marketplace for one native engineering plugin."""
import argparse
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = 'engineering-skills'
MARKETPLACE_NAME = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*')
PLUGIN_VERSION = re.compile(r'[0-9]+\.[0-9]+\.[0-9]+')
LAUNCH = ROOT / 'installers/native/launch.py'
ROUTER = 'skills/engineering-router/SKILL.md'
COMMAND_LINK = re.compile(rb'\[([^\]\n]+)\]\((?:\.\./)*(skills/[^)\s]+)\)')
PLUGIN_JSON_SCHEMAS = {'skills/knowledge-curation/agents/docling-items.json'}
PLUGIN_REFERENCE_DOCS = {'kb/SOURCE-BATCHES.md'}
PLUGIN_RUNTIME = {'skills/feature-tolerances/scripts/assess.py'}
SESSION_RUNTIME = {
    'harness/__init__.py', 'harness/session_start.py', 'harness/state.py', 'harness/commands.py',
    'harness/components.py', 'harness/policy.py', 'contracts/engineering-commands.json',
    'installers/native/codex_session_start.py', 'installers/native/component_controls.py',
    'installers/native/activate_local.py', 'installers/multiclient/adapter/bind_runtime.py',
}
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
print(json.dumps({'hookSpecificOutput': {'hookEventName': 'SessionStart', 'additionalContext': text}}))
''' % ROUTER


def json_file(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')


def build(destination, host, *, actions=False, prompt_hook=False, command_skills=False, session_hook=False,
          marketplace_name="engineering-local"):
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
    extension = '.codex-plugin' if host == 'codex' else '.claude-plugin'
    marketplace_dir = '.agents/plugins' if host == 'codex' else extension
    launcher = str(LAUNCH)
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
                                                               '--project', str(ROOT), 'python', '-B', launcher, 'mcp'])}))
        if actions:
            servers = json.loads((plugin / '.mcp.json').read_text())
            servers["mcpServers"]["engineering-actions"] = dict(
                command="uv", args=["run", "--no-sync", "--offline", "--no-cache",
                                    "--project", str(ROOT), "python", "-B", launcher, "actions"])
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
            # bind_runtime.py takes the plugin folder as its --runtime. Codex alone lists the command skills.
            packaged = host == 'claude' and entry not in generated
            if not (packaged or path.suffix == '.md' and (instructions or references)
                    or skill_schema or skill_runtime or command_entry):
                continue
            if path.is_absolute() or (ROOT/path).resolve() != ROOT/path:
                raise ValueError('skill path must be direct and repository relative')
            target = plugin / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT/path, target)
            if packaged and path.suffix == '.md':
                # A page names a command skill that this plugin leaves out, without a link to its absent file.
                text = target.read_bytes()
                named = COMMAND_LINK.sub(lambda m: m[1] if m[2].decode() in generated else m[0], text)
                if named != text:
                    target.write_bytes(named)
        if not (plugin / ROUTER).is_file():
            raise ValueError(f'router skill missing from the package files: {ROUTER}')
        links = {}
        if host == 'claude':
            contents = [name for name in package['files'] if name not in generated]
            json_file(plugin / 'engineering-package.json', dict(
                {key: value for key, value in package.items() if key != 'command_skills'}, files=contents))
            links = dict(broken_links=broken_links(contents, lambda name: (plugin / name).read_text(encoding='utf-8')))
            (plugin / 'hooks').mkdir()
            (plugin / 'hooks/session_start.py').write_text(SESSION_START, encoding='utf-8')
            json_file(plugin / 'hooks/hooks.json', dict(hooks=dict(SessionStart=[dict(hooks=[dict(
                type='command', command=' '.join(
                    ['uv', 'run', '--no-sync', '--offline', '--no-cache', '--project', shlex.quote(str(ROOT)),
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

            command = shlex.join([*prompt_launcher(), "hook"])
            for event in ("UserPromptSubmit", *LIFECYCLE_EVENTS[host]):
                spec["hooks"][event] = [dict(hooks=[dict(type="command", command=command)])]
            json_file(hooks, spec)
        stage.rename(destination)
    return dict(host=host, marketplace=marketplace_name, plugin=PACKAGE, version=package['version'],
                command_skills=package.get('command_skills', []) if command_skills else [], **links)


def direct_file(path):
    if path.resolve() != path or not path.is_file():
        raise ValueError(f"expected a direct file: {path}")
    return path.read_bytes()


def plugin_version(path):
    manifest = json.loads(direct_file(path / ".codex-plugin/plugin.json"))
    version = manifest.get("version")
    if manifest.get("name") != PACKAGE or not isinstance(version, str) or not PLUGIN_VERSION.fullmatch(version):
        raise ValueError(f"unexpected Engineering Skills plugin manifest: {path}")
    return version


def replace_codex(source, staged, profile):
    """Update only the package inside the existing local registration."""
    source, staged = source.absolute(), staged.absolute()
    marketplace = ".agents/plugins/marketplace.json"
    if json.loads(direct_file(source / marketplace)) != json.loads(direct_file(staged / marketplace)):
        raise ValueError("the staged marketplace does not match the registered local marketplace")
    current, incoming = (root / "plugins" / PACKAGE for root in (source, staged))
    if current == incoming:
        raise ValueError("use a separate staged marketplace")
    plugin_version(current)
    plugin_version(incoming)
    if json.loads(direct_file(current / ".mcp.json")) != json.loads(direct_file(incoming / ".mcp.json")):
        raise ValueError("the staged package changes MCP registration")
    if any(path.is_symlink() for path in incoming.rglob("*")):
        raise ValueError("the staged plugin contains a symbolic link")
    recovery = source / ".engineering-skills-recovery"
    if recovery.resolve() != recovery or (recovery.exists() and not recovery.is_dir()):
        raise ValueError("unsafe Engineering Skills source recovery directory")
    recovery.mkdir(mode=0o700, exist_ok=True)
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
        result = install_codex(source, profile, prior_source_hash=previous_hash)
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
    if backup.exists():
        shutil.rmtree(backup)
    saved.rename(backup)
    seal.write_text(previous_hash)
    scratch.rmdir()
    return dict(result, prior_source=str(backup))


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
        if tuple(map(int, previous.name.split("."))) > tuple(map(int, version.split("."))):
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('host', choices=('codex', 'claude', 'install-codex'))
    parser.add_argument('destination', type=Path)
    parser.add_argument('--marketplace-name', default='engineering-local')
    parser.add_argument('--codex-home', type=Path)
    parser.add_argument("--staged-marketplace", type=Path)
    parser.add_argument("--actions", action="store_true")
    parser.add_argument("--prompt-hook", action="store_true",
                        help="include prompt routing and the selected host's tool and stop callbacks")
    parser.add_argument("--command-skills", action="store_true", help="bundle the separate Codex plugin command layout")
    startup = parser.add_mutually_exclusive_group()
    startup.add_argument("--session-hook", dest="session_hook", action="store_true",
                         help="include the Codex SessionStart layout for a qualified host")
    startup.add_argument("--no-session-hook", dest="session_hook", action="store_false",
                         help="omit Codex SessionStart (default)")
    parser.set_defaults(session_hook=False)
    args = parser.parse_args()
    try:
        if args.host == "install-codex":
            if args.actions or args.prompt_hook or args.command_skills or args.session_hook or args.marketplace_name != "engineering-local":
                raise ValueError("pass build flags when generating the marketplace")
            profile = args.codex_home or Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
            result = (replace_codex(args.destination, args.staged_marketplace, profile)
                      if args.staged_marketplace else install_codex(args.destination, profile))
            print(json.dumps(result))
            return
        if args.codex_home is not None or args.staged_marketplace is not None:
            raise ValueError("--codex-home and --staged-marketplace apply to install-codex")
        print(json.dumps(build(args.destination, args.host, actions=args.actions,
                               prompt_hook=args.prompt_hook, command_skills=args.command_skills,
                               session_hook=args.session_hook, marketplace_name=args.marketplace_name)))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        parser.exit(2, f'native plugin: {exc}\n')


if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))
    main()
