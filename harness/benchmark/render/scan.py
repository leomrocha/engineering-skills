"""Search of generated public files for private data: paths, addresses, names of this computer and private labels.

The scan reads text only. A finding names the file, the line, the kind and the matched text. It changes nothing.
"""
import getpass
import html
from pathlib import Path
import platform
import re
import socket
import subprocess

PATTERNS = (
    ('path', r'(?<![\w.<>}-])/(?:Users|home|private|var/folders|Volumes|tmp|root|opt|etc|srv|mnt)/[^\s"\'<>)]*'),
    ('path', r'(?<![\w/])~/[^\s"\'<>)]*'),
    ('path', r'\b[A-Za-z]:\\{1,2}[\w.][^\s"\'<>)]*'),
    ('path', r'\bfile:/{1,3}[^\s"\'<>)]+'),
    # The start at a word boundary keeps the time linear for one long word.
    ('email address', r'(?<![\w.+-])[\w.+-]+@(?!(?:[\w-]+\.)*(?:example\.(?:com|org|net)|invalid|test)\b)[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}'),
    ('network address', r'(?<![\d.])(?!127\.|0\.0\.0\.0|192\.0\.2\.|198\.51\.100\.|203\.0\.113\.)'
                        r'(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\d.]*\d)'),
    ('network address', r'\b(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}\b'),
    ('network address', r'\bhttps?://(?:localhost|[\w.-]+\.(?:local|lan|internal))\b[^\s"\'<>)]*'),
    ('secret', r'-----BEGIN [A-Z ]*PRIVATE KEY|\bAKIA[0-9A-Z]{16}\b|\bgh[pousr]_[A-Za-z0-9]{30,}|\bsk-[A-Za-z0-9_-]{20,}'),
    ('secret', r'(?i)\b(?:api[_-]?key|password|passwd|secret|access[_-]?token)["\']?\s*[=:]\s*["\']?[A-Za-z0-9_+/-]{12,}'),
    ('metadata', r'<metadata\b|<meta\s+name=["\'](?:author|generator)\b|\bxmlns:(?:dc|sodipodi|inkscape)\b'),
)


def local_names():
    """Names of this computer and of its user. They identify the person who exports."""
    names = {socket.gethostname(), platform.node(), Path.home().name}
    try:
        names.add(getpass.getuser())
    except (OSError, KeyError):
        pass
    for key in ('user.name', 'user.email'):
        try:
            names.add(subprocess.run(['git', 'config', '--get', key], capture_output=True, text=True, timeout=10).stdout.strip())
        except (OSError, subprocess.SubprocessError):
            pass
    names |= {name.split('.')[0] for name in list(names) if name.endswith(('.local', '.lan'))}
    return sorted(name for name in names if len(name) >= (3 if name.isascii() else 2) and name.lower() not in ('localhost', 'root', 'user', 'anonymous'))


def scan(files, terms=(), names=None, allow=()):
    """files: {name: text or bytes}. terms: private labels. Return every finding."""
    labels = [('name of this computer or user', name) for name in (local_names() if names is None else names)]
    labels += [('private label', term) for term in terms]
    compiled = [(kind, re.compile(pattern)) for kind, pattern in PATTERNS]
    compiled += [(kind, re.compile(rf'(?<![\w-]){re.escape(term)}(?![\w-])', re.IGNORECASE))
                 for kind, term in labels if term and term not in allow]
    found = []
    for name in sorted(files):
        data = files[name]
        if isinstance(data, bytes):
            try:
                data = data.decode('utf-8')
            except UnicodeDecodeError:
                found.append(dict(file=name, line=0, kind='binary file', text='the scan cannot read the content'))
                continue
        for number, line in enumerate([name, *data.split('\n')]):
            line = html.unescape(line).replace('\\/', '/')
            for kind, pattern in compiled:
                for match in pattern.finditer(line):
                    if match[0] not in allow:
                        found.append(dict(file=name, line=number, kind=kind, text=match[0]))
    return found
