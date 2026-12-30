"""Default paths of the repository: the files .env and .env.local at the repository root and a default value in the
code.

The repository root is the folder above kb/. In an installed runtime, the root is the runtime folder.
The file .env holds one pair KEY=VALUE on each line. An empty line and a line that starts with # hold no pair.
A value is a path relative to the root. The name of a key is the name of the constant that holds the path.
Git tracks .env, and .env holds the generic values. Git ignores .env.local: it holds the values of one computer, in
the format of .env. The code reads .env.local after .env, and a value of .env.local wins over the value of .env
(read_env). Example: the line MCP_CATALOG=_local/mcp-catalog.json of .env.local names the catalog of the knowledge
bases outside the repository (kb/mcp_catalog.py launch_paths).
The order of the sources of a path: the command option (the caller gives it), then the value of .env.local, then
the value of .env, then the default value in the code. When both files are absent or hold no value for the key, the
code uses the default value.

The key APPLY_CHANGES holds the value true or false (function flag): the setting apply_changes of the improvement loop
(kb/IMPROVEMENT-LOOP.md, section "Changes to code, skills, scripts, instructions and commands"). The order of the
sources of the value: the option --apply-changes of kb/improve.py, then the key APPLY_CHANGES of .env, then the default
value false.

The benchmark reads ENG_SK_BENCHMARK_DEPLOYMENT from the operator environment and requires a registered deployment.
"""
from pathlib import Path
import warnings

ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = ROOT / '.env'
ENV_LOCAL_FILE = ROOT / '.env.local'  # git-ignored values of one computer; a value of this file wins over .env
APPLY_CHANGES = 'APPLY_CHANGES'


def read_env(path=None):
    """The pairs of the file path as a dict. An empty dict when the file is absent. ValueError for a line with no
    pair. With path None: the pairs of ENV_FILE, then the pairs of ENV_LOCAL_FILE; a value of ENV_LOCAL_FILE wins. The test
    sandbox denies the read of ENV_LOCAL_FILE. A warning then says that its values do not count."""
    if path is None:
        pairs = read_env(ENV_FILE)
        try:
            return {**pairs, **read_env(ENV_LOCAL_FILE)}
        except PermissionError as error:
            warnings.warn(f'the values of {ENV_LOCAL_FILE.name} do not count: {error}', stacklevel=2)
            return pairs
    path = Path(path)
    pairs = {}
    if not path.is_file():
        return pairs
    for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        key, sep, value = line.partition('=')
        if not sep or not key.strip():
            raise ValueError(f'{path}:{number}: the line holds no pair KEY=VALUE')
        pairs[key.strip()] = value.strip()
    return pairs


def value(key, default):
    """The text of key: the value of .env.local, else the value of .env, else default."""
    return read_env().get(key) or default


def path(key, default):
    """The path of key: the value of .env.local, else the value of .env, else default, as an absolute path. A relative
    value starts at ROOT."""
    return (ROOT / value(key, default)).resolve()


def flag(key, option=False, pairs=None, default=False):
    """The value true or false of key: true with option, else the value true or false of key in pairs (default: the
    pairs of .env and .env.local, read_env), else default. An empty value takes default. ValueError for another value
    of the key."""
    if option:
        return True
    pairs = read_env() if pairs is None else pairs
    text = (pairs.get(key) or '').strip().lower()
    if text == '':
        return default
    if text in ('true', 'false'):
        return text == 'true'
    raise ValueError(f'.env {key}={pairs.get(key)}: the value is neither true nor false')


def engineering_layout(path):
    """Identify the two official Engineering paths in a checkout that completed consolidation."""
    import json

    path = Path(path).resolve()
    if path.parent.name != 'engineering' or path.parent.parent.name != 'kb':
        return None
    catalog = path.parent.parent/'mcp-catalog.json'
    if not catalog.is_file():
        return None
    entries = json.loads(catalog.read_text())
    if entries.get('engineering') != 'kb/engineering/engineering.sqlite3' or 'engineering-resources' in entries:
        return None
    return {'ontology.sqlite3':'retired', 'engineering.sqlite3':'unified'}.get(path.name)


def require_engineering_path(path, *, allow_unified=True):
    state = engineering_layout(path)
    if state == 'retired':
        raise ValueError('the Engineering ontology path has retired; use kb/engineering/engineering.sqlite3')
    if state == 'unified' and not allow_unified:
        raise ValueError('use the in-place Knowledge Curation procedure for the unified Engineering database')


def count_limit(value, default=None):
    """The count that a caller asks for: None gives default, 0 gives None (no limit), and a positive integer stays."""
    if value is None:
        return default
    if type(value) is not int or value < 0:
        raise ValueError('a limit must be 0 for no limit or a positive integer')
    return value or None
