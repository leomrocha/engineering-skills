"""Paths in stored files: relative to the repository root, never with the folder of the machine.

The commands of kb/ and tools/ run from the repository root (ROOT). A file that a command writes (a build state, a
step record, a loop state, a gate result, a manifest, a printed JSON line) holds each path inside ROOT relative to
ROOT, for example tmp/build-engineering/build-state.json. A relative path then resolves from the working folder ROOT
on each computer, and no stored file names the home folder of a user.

portable(value) returns a copy of a JSON value: in each text, the command replaces ROOT followed by / with nothing
and ROOT alone with '.'. Then it replaces the home folder of the user with ~ (a path outside ROOT, for example the
Python interpreter of a command line). dumps(value, ...) is json.dumps of portable(value). local(text) gives the path
of a stored text: a leading ~ expands to the user's home folder, an absolute path stays absolute, and a relative
path starts at ROOT."""
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
_ROOT_TEXT = re.compile(re.escape(str(ROOT)) + r'(/|(?![\w.\-]))')
HOME = str(Path.home())
_HOME_TEXT = re.compile(re.escape(HOME) + r'(?=/|(?![\w.\-]))') if len(HOME) > 1 else None


def portable_text(text, root=None):
    """text with each occurrence of the root path made relative (see the module text)."""
    pattern = _ROOT_TEXT if root is None else re.compile(re.escape(str(root)) + r'(/|(?![\w.\-]))')
    text = pattern.sub(lambda match: '' if match.group(1) == '/' else '.', text)
    return _HOME_TEXT.sub('~', text) if _HOME_TEXT is not None and root is None else text


def portable(value, root=None):
    """A copy of the JSON value value with each text made portable (portable_text)."""
    if isinstance(value, str):
        return portable_text(value, root)
    if isinstance(value, dict):
        return {portable(key, root) if isinstance(key, str) else key: portable(item, root) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [portable(item, root) for item in value]
    if isinstance(value, Path):
        return portable_text(str(value), root)
    return value


def stored(path):
    """The text of path for a stored file: relative to ROOT when path lies inside ROOT, else the path as given."""
    return portable_text(str(path))


def dumps(value, **options):
    """json.dumps of portable(value)."""
    return json.dumps(portable(value), **options)


def local(text):
    """The path of a stored text: expand `~`, keep absolute paths, and resolve relative paths from ROOT."""
    path = Path(text).expanduser()
    return path if path.is_absolute() else ROOT / path
