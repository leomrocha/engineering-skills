"""Build a code-only local marketplace for one native engineering plugin."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = 'engineering-skills'
LAUNCH = ROOT / 'installers/native/launch.py'
ROUTER = Path(__file__).with_name('router.md')


def json_file(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')


def build(destination, host):
    destination = destination.absolute()
    if destination.exists() or destination.is_symlink() or destination.is_relative_to(ROOT):
        raise ValueError('use a new marketplace directory outside the engineering checkout')
    if destination.parent.resolve() != destination.parent:
        raise ValueError('marketplace parent must be a direct directory')
    package = json.loads((ROOT / 'engineering-package.json').read_text(encoding='utf-8'))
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
        json_file(plugin / extension / 'plugin.json', manifest)
        json_file(plugin / '.mcp.json', dict(mcpServers={
            'engineering-knowledge': dict(command='uv', args=['run', '--no-sync', '--offline', '--no-cache',
                                                               '--project', str(ROOT), 'python', '-B', launcher, 'mcp'])}))
        source = {'source': 'local', 'path': './plugins/' + PACKAGE} if host == 'codex' else './plugins/' + PACKAGE
        json_file(stage / marketplace_dir / 'marketplace.json', dict(
            name='engineering-local', owner={'name': PACKAGE}, plugins=[dict(name=PACKAGE, source=source)]))
        files = set(package['files'])
        skill_dirs = [Path(component['path']).parent for component in package['components']
                      if component['kind'] == 'skill']
        for entry in sorted(files):
            path = Path(entry)
            instructions = any(path.is_relative_to(parent) for parent in skill_dirs)
            references = path.parts[0] in {'profiles', 'docs'}
            if path.suffix != '.md' or not (instructions or references):
                continue
            if path.is_absolute() or (ROOT/path).resolve() != ROOT/path:
                raise ValueError('skill path must be direct and repository relative')
            target = plugin / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT/path, target)
        router = plugin / 'skills/engineering-router/SKILL.md'
        router.parent.mkdir(parents=True)
        shutil.copyfile(ROUTER, router)
        stage.rename(destination)
    return dict(host=host, marketplace='engineering-local', plugin=PACKAGE, version=package['version'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('host', choices=('codex', 'claude'))
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(build(args.destination, args.host)))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, f'native plugin: {exc}\n')


if __name__ == '__main__':
    main()
