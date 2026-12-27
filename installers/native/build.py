"""Build a code-only local marketplace for one native engineering plugin."""
import argparse
import json
from pathlib import Path
import re
import shlex
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = 'engineering-skills'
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
    from harness.session_start import SESSION_TEXT, recorded_work
    work = recorded_work(os.environ.get('CLAUDE_PROJECT_DIR') or os.getcwd(), SESSION_TEXT - len(text) - 1)
except Exception as error:
    work = 'Recorded work of this project: unavailable: ' + type(error).__name__
if work:
    text += '\\n' + work
print(json.dumps({'hookSpecificOutput': {'hookEventName': 'SessionStart', 'additionalContext': text}}))
''' % ROUTER


def json_file(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')


def build(destination, host, *, actions=False, prompt_hook=False, command_skills=False, session_hook=False):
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
            name='engineering-local', owner={'name': PACKAGE}, plugins=[dict(name=PACKAGE, source=source)]))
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
    return dict(host=host, marketplace='engineering-local', plugin=PACKAGE, version=package['version'],
                command_skills=package.get('command_skills', []) if command_skills else [], **links)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('host', choices=('codex', 'claude'))
    parser.add_argument('destination', type=Path)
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
        print(json.dumps(build(args.destination, args.host, actions=args.actions,
                               prompt_hook=args.prompt_hook, command_skills=args.command_skills,
                               session_hook=args.session_hook)))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, f'native plugin: {exc}\n')


if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))
    main()
