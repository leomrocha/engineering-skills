"""Share a reviewed COMMON change: write a patch file and its text, then open or prepare a pull request. It pushes nothing."""
import argparse
import functools
import hashlib
import importlib.util
import ipaddress
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from urllib.parse import quote, unquote
from zipfile import BadZipFile, ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FILES = dict(patch='improvement.patch', text='pull-request.md', receipt='share.json')
# A caller such as a Git hook sets these names, and they would send a command to another repository.
CALLER = ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_PREFIX', 'GIT_COMMON_DIR', 'GIT_OBJECT_DIRECTORY')
HEADER = re.compile(r'diff --git .+|index [0-9a-f]+\.\.[0-9a-f]+(?: \d{6})?|(?:old|new|new file|deleted file) mode \d{6}'
                    r'|(?:dis)?similarity index \d+%|(?:rename|copy) (?:from|to) .+|(?:---|\+\+\+) .+')
HUNK = re.compile(r'@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@')


class Refused(Exception):
    def __init__(self, reason, private=None, message=''):
        super().__init__(reason)
        self.private, self.message = private, message


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return (json.dumps(value, indent=2, ensure_ascii=False) + '\n').encode()


def checker():
    spec = importlib.util.spec_from_file_location('verified_improvement_check', HERE / 'check.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Privacy test.

# The scripts that write no space between words, or that join a particle to a name: the signs beside a name end no word there.
UNSPACED = ('\u0e00-\u0fff\u1000-\u109f\u1780-\u17ff\u3005-\u3007\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff'
            '\U00020000-\U0003ffff')
LINE_FORMS = (
    ('path', re.compile(r'(?<![\w-])-[A-Za-z]+/(?:Users|home|root|private|Volumes|var/folders)/')),  # An option such as -I before a path.
    ('path', re.compile(r'(?<![\w\\])(?:\\\\[A-Za-z][\w.$-]+\\[\w.$-]+|\\{4}[A-Za-z][\w.$-]+\\\\[\w.$-]+)')),  # A share of a server.
    ('network address', re.compile(r'(?<![\w.@/-])(?:(?:[a-z0-9-]+\.)+(?:internal|lan|corp|intranet)|(?=[a-z]*[0-9-])[a-z0-9-]+\.local)(?![\w(-]|\.\w)', re.I)),
    ('secret', re.compile(r'\beyJ[\w-]{8,}\.[\w-]{8,}\.')),  # A JSON web token.
)
NETWORK_6 = re.compile(r'(?<![\w:.])(?:[23][0-9a-f]{3}|f[c-f][0-9a-f]{2}):[0-9a-f:]+(?!\w)', re.I)


def fold(text):
    return unicodedata.normalize('NFKC', unicodedata.normalize('NFKC', text).casefold())


def name_forms(text):
    """The text for the search of a name: without a difference of the letter case, with and without its invisible signs."""
    plain = fold(text)
    return {plain, ''.join(sign for sign in plain if unicodedata.category(sign) != 'Cf')} if not plain.isascii() else {plain}


def name_pattern(name):
    """Match the words of a name in a result of name_forms, with any signs that are no letter and no digit between them, or none."""
    name = re.sub(r'^[\s._-]+|[\s._-]+$', '', unicodedata.normalize('NFKC', name))
    words = [fold(word) for word in re.split(r'(?<=[^\W_])[\W_]+(?=[^\W_])|(?<=[a-z0-9])(?=[A-Z])', name) if word]
    if not words:
        return None
    before, after = ('' if re.match(f'[{UNSPACED}]', sign) else edge for sign, edge in (
        (words[0][0], rf'(?<![^\W_{UNSPACED}])'), (words[-1][-1], rf'(?![^\W_{UNSPACED}])')))
    return re.compile(before + r'[\W_]*'.join(map(re.escape, words)) + after)


def project_names(name):
    """The name of a project as a private term. A short name and the ID of this package are none."""
    return [name] if len(name) >= (3 if name.isascii() else 2) and re.sub(r'[\W_]', '', name).lower() != 'engineeringskills' else []


def project_folders(project):
    """The folder, and the project above it that holds .git or .engineering-skills."""
    project = Path(project).resolve()
    root = next((path for path in (project, *project.parents) if any((path / name).exists() for name in ('.git', '.engineering-skills'))), project)
    return list(dict.fromkeys((project, root)))


def network_6(text):
    """True for an IPv6 address of a network. The addresses for documentation and of the computer itself are none."""
    for match in NETWORK_6.finditer(text):
        value = match[0] if match[0].endswith('::') else match[0].rstrip(':')
        try:
            if ipaddress.IPv6Address(value) not in ipaddress.ip_network('2001:db8::/32'):
                return True
        except ValueError:
            continue
    return False


@functools.lru_cache(maxsize=8)
def computer_names(home):
    """Read the names of the computer and of its user once for each home folder. Each read starts Git twice."""
    from harness.benchmark.render.scan import local_names
    return tuple(local_names())


def private_text(files, project, terms=()):
    """files: {name: [(line, path, content)] or text}. Return a row for each private text, without the text itself.
    An ImportError names the absent privacy functions of the package."""
    for name in ('harness/library.py', 'harness/benchmark/render/scan.py'):
        if not (ROOT / name).is_file():
            raise ImportError(f'{name} is absent')
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from harness.benchmark.render.scan import scan
    from harness.library import LOCAL, OWN, own_places, private_findings
    if not all(map(name_pattern, terms)):
        raise ValueError('a private term is empty')
    folders = project_folders(project)
    names = [(name, 'a name of this computer or of its user') for name in computer_names(os.environ.get('HOME'))]
    names += [(name, 'the name of the project folder') for folder in folders for name in project_names(folder.name)]
    names += [(term, 'a private term') for term in terms]
    patterns = [(pattern, rule) for name, rule in names if (pattern := name_pattern(name))]
    kinds = {'path': LOCAL, 'email address': 'an email address', 'network address': 'a network address', 'secret': 'an access value'}
    places, rows = sorted({place for folder in folders for place in own_places(folder)}), []

    def findings(name, contents):
        """{(line, rule): the patterns of the found names}, also for a text with percent signs such as %2F."""
        found, decoded = {}, [unquote(content).replace('\n', ' ') for content in contents]
        for lines in (contents, decoded) if decoded != contents else (contents,):
            text = '\n'.join(lines)
            for row in private_findings(name, text.encode(), places):
                found.setdefault((row['line'], row['rule']), set())
            for row in scan({name: text}, names=()):
                if row['line'] and row['kind'] in kinds:
                    found.setdefault((row['line'], kinds[row['kind']]), set())
            for index, content in enumerate(lines, 1):
                for kind, pattern in LINE_FORMS:
                    if pattern.search(content):
                        found.setdefault((index, kinds[kind]), set())
                if network_6(content):
                    found.setdefault((index, kinds['network address']), set())
                forms = name_forms(content)
                for pattern, rule in patterns:
                    if any(map(pattern.search, forms)):
                        found.setdefault((index, rule), set()).add(pattern.pattern)
        return found

    for name, lines in files.items():
        if isinstance(lines, str):
            lines = [(number, None, line) for number, line in enumerate(lines.split('\n'), 1)]
        paths = list(dict.fromkeys(path for _, path, _ in lines if path))
        hidden = {paths[index - 1] for index, _ in findings('path', paths)}
        found = findings(name, [content for _, _, content in lines])
        for (index, rule), matched in sorted(found.items(), key=lambda item: item[0]):
            if rule == LOCAL and (index, OWN) in found:
                continue
            number, path, content = lines[index - 1]
            # The code covers the line and each found name, so a new private term on the same line needs a new code.
            rows.append(dict(file=name, line=number, path=None if path in hidden else path, rule=rule,
                             accept=None if rule == OWN else digest(json.dumps([rule, content, *sorted(matched)]).encode())[:16]))
    return rows


WITHHELD = '[withheld: private text]'
KEPT_FIELDS = ('same_cause_as', 'date')        # The logbook permits no free text in these two fields.
IDENTIFIERS = ('event_id', 'case', 'refs')      # A program compares these values.


TYPES = r'(?:string|str|bytes|int|integer|number|float|bool|boolean|object|array|any|none|null|true|false)'
QUOTED = r"""(?P<sign>\\*["'`])(?:(?!(?P=sign)).)+(?:(?P=sign)|$)"""
# A word that looks like a value: it holds a digit, a sign or a capital letter. `stale` and `read-only` do not.
VALUE_WORD = r"""(?-i:(?=\S*[^\sa-z'’/,.;:!?)\]}"-]|\S*[a-z][.:@]\w)\S*[^\s.,;:!?)\]}"'`])"""
# A word of 8 or more characters with a letter and a digit. A commit ID, a file name and the name of a test are no such word.
STRONG_WORD = r"""(?-i:(?=[^\s\d]*\d)(?=\S*[A-Za-z])(?![0-9a-f]{7,12}(?![\w-]))[^\s.,;:!?()\[\]{}"'`/_]{8,})(?=[\s.,;:!?)\]}"'`]|$)"""
# The words after `the password is` that state a condition. Another single word there can be the password.
STATE_WORD = (r'(?:[a-z-]*(?:ed|ing|ble|less|ent|ant|al|ic|id|ful|ous|ive|own|ary|ory|ly|en|ct|ng|ty|only)'
              r'|default|random|unique|secret|always|private|simple|separate|before|inside|outside|unsafe|insecure|secure|obsolete)')
KEY_FORM = re.compile(r'\b(?:eyJ|AKIA|gh[oprsu]_|github_pat_|glpat[_-]|xox[abprs]-|(?:sk|pk|rk)-)[\w.-]{6,}')


def value_patterns(secret):
    """The patterns of an access value after its name. secret: the pattern of the names. The group value holds the value."""
    name = secret + r"""[\\"'`]*"""
    typed = rf'(?:{TYPES}\s*=+\s*)?'
    return (re.compile(name + rf"""(?P<sign_of_value>\s*[:=]+)(?!\s*{typed}\[withheld)(?!\s*{TYPES}\b[\s"'`]*(?:[.,;)\]}}]|$))\s*{typed}"""
                       rf'(?P<value>{QUOTED}|\S.*)'),
            re.compile(name + rf'\s+(?:is|are|was|were|est|sont)\b[\s:=]+(?!\[withheld)(?P<value>{QUOTED}|{VALUE_WORD}(?:\s+{VALUE_WORD})*)'),
            re.compile(name + rf"\s+(?:is|are|was|were|est|sont)\s+(?:[a-z'’-]+\s+){{1,6}}?(?P<value>{STRONG_WORD})"),
            re.compile(rf"""(?i)(?:pass(?:word|wd|phrase)|pwd)(?![a-z0-9])[\\"'`]*\s+(?:is|was)\s+(?!{STATE_WORD}(?![\w-]))"""
                       r"""(?P<value>[a-z][a-z-]{5,})(?=\s*(?:[.,;:!?)\]}]|$))"""),
            re.compile(name + r'\s+(?P<value>(?=\S*\d)\S{8,})'),
            re.compile(r'\bmysql\w*\s(?:.*?\s)?-p(?P<value>[^\s\[]\S*)'))


def hide_values(line, patterns):
    """Return the line with WITHHELD in place of each access value after its name. The other text of the line stays."""
    for number, pattern in enumerate(patterns):
        kept, place = [], 0
        while found := pattern.search(line, place):
            start, end = found.span('value')
            if number == 0 and line[start] in '{[' and (closed := re.compile(r'.*[}\]]').match(line, start)):
                end = closed.end()        # The value is an object or a list.
            elif number == 0 and not found['sign']:
                # A line of a settings file holds only the name and the value. In a sentence, the value ends before the next clause.
                if not re.fullmatch(r"""[\s"'`{,>#*-]*[\w.-]*""", line[:found.start()][-200:]) or place:
                    tight = '=' in found['sign_of_value'] and not line[found.end('sign_of_value')].isspace()
                    end = re.compile(r'\s|$' if tight else r"""[.,;:!?)\]}"'`]+(?=\s|$)|$""").search(line, start + 1).start()
            kept += [line[place:start], WITHHELD]
            place = end
        line = ''.join(kept) + line[place:]
    return line


def without_private(event, project, withheld=None):
    """Return a log entry without its private values. A path below the home folder starts with ~. The text WITHHELD replaces
    an access value after its name, a key and an email address, and the sentence around it stays. It replaces the complete line for
    a line below the name of an access value, for a key block and for a private text without a known end. An identifier
    with private text becomes a digest, so equal identifiers stay equal and different ones stay different. The list withheld
    receives the field, the line and the reason of each replaced text. An ImportError names the absent privacy functions of the package."""
    if not (ROOT / 'harness/dreamon_evidence.py').is_file():
        raise ImportError('harness/dreamon_evidence.py is absent')
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from harness.dreamon_evidence import SECRET, protected_lines
    from harness.library import EMAIL, LOCAL, OWN
    # A sentence that only names a secret holds no value.
    patterns = value_patterns(SECRET)
    home, texts, fields = re.compile(re.escape(str(Path.home())) + r'(?![\w.-])'), [], []

    def visit(value, change, field=''):
        if isinstance(value, str):
            return change(value, field)
        if isinstance(value, dict):
            return {key: visit(entry, change, f'{field}.{key}' if field else str(key)) for key, entry in value.items()}
        return [visit(entry, change, f'{field}[{place}]') for place, entry in enumerate(value)] if isinstance(value, list) else value

    def collect(text, field):
        texts.append(home.sub('~', text))
        fields.append(field)
        return text

    def private_lines(texts):
        found = {}
        # `token: str.` ends a sentence. With a comma, the check of the package reads the type name.
        texts = [re.sub(rf'(?i)(:\s*{TYPES})\.(?=\s|$)', r'\1,', text) for text in texts]
        for row in private_text({str(index): text for index, text in enumerate(texts)}, project):
            if row['rule'] not in places:
                found.setdefault((int(row['file']), row['line']), row['rule'])
        return found

    open_fields = {key: value for key, value in event.items() if key not in KEPT_FIELDS + IDENTIFIERS}
    visit(open_fields, collect)
    identifiers = {key: event[key] for key in IDENTIFIERS if key in event}
    first = len(texts)
    visit(identifiers, collect)
    # A path of the project says where the fault is. The review of an extract decides on a network address.
    places = (LOCAL, OWN, 'the name of the project folder', 'a network address')
    found, reasons, rows = private_lines(texts), {}, []
    for index, text in enumerate(texts):
        lines = text.split('\n')
        below = protected_lines(lines)
        for number, line in enumerate(lines, 1):
            rule = found.get((index, number))
            changed = WITHHELD if number in below else hide_values(line, patterns)
            if rule and changed != WITHHELD:
                changed = EMAIL.sub(WITHHELD, KEY_FORM.sub(WITHHELD, changed))
            if changed != line:
                reasons[index, number] = rule or ('a line below the name of an access value' if number in below else 'an access value')
            lines[number - 1] = changed
        rows.append(lines)
    # A private text that no pattern finds alone takes its complete line.
    for (index, number), rule in (private_lines(['\n'.join(lines) for lines in rows]) if found else {}).items():
        rows[index][number - 1], reasons[index, number] = WITHHELD, rule
    cleaned = ['\n'.join(lines) for lines in rows]
    if withheld is not None:
        withheld.extend(dict(field=fields[index], line=number, reason=rule) for (index, number), rule in sorted(reasons.items()))
    for index in range(first, len(texts)):
        if cleaned[index] != texts[index]:
            cleaned[index] = 'withheld-' + digest(texts[index].encode())[:16]
    rest = iter(cleaned)
    return {**event, **visit(open_fields, lambda *_: next(rest)), **visit(identifiers, lambda *_: next(rest))}


def refuse_private(files, project, terms, accept):
    """Stop at each private text that no code accepts. Return the accepted rows."""
    try:
        rows = private_text(files, project, terms)
    except ImportError as error:
        raise Refused(f'the privacy test did not run: {error}') from error
    if left := [row for row in rows if row['accept'] not in accept]:
        raise Refused('private text. Remove it from the named lines. The action patch takes --accept CODE for a line that is not private', left)
    return rows


def patch_lines(text):
    """Return (line, changed file, content without the first sign) of each line of a unified diff. Refuse each other line."""
    rows, path, old, new = [], None, 0, 0
    lines = text.split('\n')
    for number, line in enumerate(lines, 1):
        content = line
        if old > 0 or new > 0:
            if number == len(lines) and not line:
                raise Refused('the patch ends inside a hunk')
            if line[:1] not in ('', ' ', '+', '-', '\\'):
                raise Refused(f'line {number} of the patch stands outside the diff')
            old -= line[:1] not in ('+', '\\')
            new -= line[:1] not in ('-', '\\')
            content = line[1:]
        elif hunk := HUNK.match(line):
            old, new = (1 if count is None else int(count) for count in hunk.groups())
        elif re.match(r'GIT binary patch|Binary files ', line):
            raise Refused(f'line {number} of the patch starts a binary change. Only a text change can become a contribution')
        elif HEADER.fullmatch(line.rstrip('\r')):
            name = re.fullmatch(r'(?:---|\+\+\+) "?[ab]/(.+?)"?(?:\t.*)?\r?', line)
            if name:
                path = name[1]
            elif line.startswith(('diff --git ', '--- ')):  # The line of an absent new file keeps the name of the old one.
                path = None
        elif not line.startswith('\\ ') and (line or number != len(lines)):
            raise Refused(f'line {number} of the patch stands outside the diff')
        rows.append((number, path, content))
    if old > 0 or new > 0:
        raise Refused('the patch ends inside a hunk')
    return rows


def decoded(data, name):
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError as error:
        raise Refused(f'{name} is no UTF-8 text') from error


# Action patch.

def reviewed_text(path):
    """Return the title and the body of TEXT: a plain text, or the reply of `logbook.py extract`."""
    text = decoded(path.read_bytes(), 'TEXT')
    try:
        reply = json.loads(text)
    except ValueError:
        reply = None
    if isinstance(reply, dict):
        text = reply.get('text')
        if reply.get('classification') != 'COMMON' or not isinstance(text, str) or digest(text.encode()) != reply.get('sha256'):
            raise Refused('TEXT is no reply of extract with the classification COMMON and the digest of its text')
    title, _, body = text.replace('\r\n', '\n').partition('\n')
    if not title.strip():
        raise Refused('the first line of TEXT holds the title, and it is empty')
    return text, title.strip(), body.strip('\n')


def contribution_text(title, body, review, receipt, version, patch_sha256):
    base = f"version {version}" if version else 'version not stated by the package'
    changed = ', '.join(f'`{path}`' for path in receipt['changed_paths']['replay'])
    return '\n\n'.join(part for part in (
        title, body.rstrip(), '## Applicability', review['applicability'].strip(),
        f"- Base package: {base}, SHA-256 `{review['base_sha256']}`\n- Changed files: {changed}\n"
        f"- Local replay: {receipt['effect']}\n- SHA-256 of the patch: `{patch_sha256}`") if part) + '\n'


def advice(project, terms):
    folders = [folder.name for folder in project_folders(project)]
    short = [name for name in folders if len(name) < (3 if name.isascii() else 2)]
    return (f"The privacy test used {len(terms)} private terms and the project folder {' and '.join(folders)}. "
            + (f"It did not search {' and '.join(short)}: the name is too short. Give it with --private-term. " if short else '')
            + 'It finds no name of a person, a client or a project that nobody gave. '
            f"Read {FILES['patch']} and {FILES['text']} before you share them. {FILES['receipt']} is private.")


def write_patch(args):
    if os.path.lexists(args.out):
        raise Refused('OUT exists. Name a new folder')
    data, review, project = args.patch.read_bytes(), json.loads(args.review.read_bytes()), (args.project or Path()).resolve()
    text, title, body = reviewed_text(args.text)
    lines = patch_lines(decoded(data, 'the patch'))
    refuse_private(dict(patch=lines, text=text), project, args.private_term, args.accept)
    receipt = dict(state='BLOCKED', checks=[])
    checker().qualify(args.package, args.patch, review, receipt)
    if digest(data) != review['patch_sha256']:
        raise Refused('the patch changed during the check')
    with ZipFile(args.package) as archive:
        version = json.loads(archive.read('engineering-package.json')).get('version')
    content = contribution_text(title, body, review, receipt, version, digest(data)).encode()
    accepted = refuse_private(dict(patch=lines, text=content.decode()), project, args.private_term, args.accept)
    record = dict(patch_sha256=digest(data), text_sha256=digest(content), changed_paths=receipt['changed_paths']['replay'],
                  effect=receipt['effect'], accepted=accepted)
    out = args.out.absolute()
    stage = Path(tempfile.mkdtemp(prefix='.share-', dir=out.parent))
    try:
        for name, value in (('patch', data), ('text', content),
                            ('receipt', encode(dict(record, project=str(project), private_terms=args.private_term, receipt=receipt, opened=[])))):
            (stage / FILES[name]).write_bytes(value)
        (stage / FILES['receipt']).chmod(0o600)
        if os.path.lexists(out):
            raise Refused('OUT exists. Name a new folder')
        stage.rename(out)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    codes = {row['accept'] for row in accepted}
    return dict(state='WRITTEN', files={key: str(out / name) for key, name in FILES.items()}, **record,
                unused_codes=[code for code in args.accept if code not in codes], review=advice(project, args.private_term))


# Action pr.

def last_message(error):
    lines = [line for line in (error or '').splitlines() if line.strip()]
    return lines[-1].strip() if lines else 'no message'


def run(command, folder, *, data=None, env=None, passed=(0,)):
    done = subprocess.run(command, cwd=folder, input=data, capture_output=True, timeout=300,
                          env={**os.environ, 'TZ': 'UTC', 'GIT_TERMINAL_PROMPT': '0', 'GH_PROMPT_DISABLED': '1', **(env or {})})
    if done.returncode not in passed:
        message = done.stderr.decode(errors='replace')
        raise Refused(f"{' '.join(command[:2])}: {last_message(message)}", message=message)
    return done.stdout


def patched_files(clone, base, data, paths, place):
    """Apply the patch on the files of the base commit in a temporary folder. Return {path: (mode, content) or None}."""
    root = Path(tempfile.mkdtemp(dir=place))
    for path in paths:
        entry = run(['git', '--literal-pathspecs', 'ls-tree', '-z', base, '--', path], clone).decode()
        if entry:
            mode, kind, blob = entry.split('\t')[0].split()
            if mode not in ('100644', '100755'):
                raise Refused(f'{path} is no regular file in the base branch')
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_bytes(run(['git', 'cat-file', kind, blob], clone))
            (root / path).chmod(int(mode[-3:], 8))
    program = checker()
    before = program.snapshot(root)
    try:
        program.apply_patch(root, data, set(paths), False)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        message = last_message(error.stderr.decode(errors='replace')) if isinstance(error, subprocess.CalledProcessError) else str(error)
        raise Refused(f"the patch does not apply on the base branch. Files: {', '.join(paths)}. {message}") from error
    after = program.snapshot(root)
    if {path for path in before.keys() | after.keys() if before.get(path) != after.get(path)} != set(paths):
        raise Refused(f"the patch does not change exactly these files on the base branch: {', '.join(paths)}")
    return {path: ('100755' if after[path][0] & 0o111 else '100644', (root / path).read_bytes()) if path in after else None
            for path in paths}


def make_branch(clone, base, branch, message, files, place):
    """Make one commit on the base commit and one new branch. The index, the files and the present branch of the user stay."""
    index = dict(GIT_INDEX_FILE=str(Path(place) / 'index'))
    run(['git', 'read-tree', base], clone, env=index)
    for path, content in files.items():
        if content is None:
            run(['git', 'update-index', '--force-remove', '--', path], clone, env=index)
        else:
            blob = run(['git', 'hash-object', '-w', '--stdin'], clone, data=content[1]).decode().strip()
            run(['git', 'update-index', '--add', '--cacheinfo', f'{content[0]},{blob},{path}'], clone, env=index)
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from harness import commit_service

    subject = commit_service.file_change_message(
        'fix', files, 'apply the selected change to',
        verification='The export verifies the selected tree against the reviewed Git candidate.')
    previous = commit_service.legacy_file_change_message(
        'fix', files, 'apply the selected change to',
        verification='The export verifies the selected tree against the reviewed Git candidate.')
    try:
        return commit_service.commit_branch(clone, base=base, branch=branch, allowed=files, message=subject,
                                            env=index, legacy_message=message,
                                            legacy_messages=('fix(improvement): share a reviewed correction', previous))
    except (commit_service.Refused, commit_service.WrittenError) as error:
        raise Refused(str(error)) from error


def pull_request(args):
    out, clone = args.out.absolute(), args.clone.absolute()
    stored = json.loads((out / FILES['receipt']).read_bytes())
    data, content = ((out / FILES[key]).read_bytes() for key in ('patch', 'text'))
    for key, value in (('patch', data), ('text', content)):
        if digest(value) != stored[f'{key}_sha256']:
            raise Refused(f'{FILES[key]} differs from {FILES["receipt"]}. Repeat the action patch with a review of the new content')
    branch, text = args.head.rpartition(':')[2], content.decode()
    terms = [*stored['private_terms'], *args.private_term]
    # The clone can be the present folder, so the test keeps the project of the action patch.
    for project in dict.fromkeys(str(path) for path in (stored.get('project', '.'), args.project) if path):
        refuse_private(dict(patch=patch_lines(data.decode()), text=text), project, terms, {row['accept'] for row in stored['accepted']})
        # No action takes a code for a branch name. Another name solves the finding.
        if rows := private_text(dict(branch=branch), project, terms):
            raise Refused('private text in the name of the branch. Name another branch', [dict(row, line=None, accept=None) for row in rows])
    title, _, body = text.partition('\n')
    title, body = title.strip(), body.strip('\n')
    target = dict(repository=args.repository, base=args.base, head=args.head)
    for row in stored['opened']:
        if {key: row[key] for key in target} == target:
            return dict(state='OPENED', title=title, body=body, approval=row['approval'], branch=branch, commit=row['commit'], url=row['url'])
    for name in (args.base, branch):
        run(['git', 'check-ref-format', '--branch', name], clone)
    if args.remote not in run(['git', 'remote'], clone).decode().split('\n'):
        raise Refused(f'the clone has no remote {args.remote}')
    base = run(['git', 'rev-parse', '--verify', '--quiet', f'refs/remotes/{args.remote}/{args.base}^{{commit}}'],
               clone, passed=(0, 1)).decode().strip()
    if not base:
        raise Refused(f'the clone holds no branch {args.remote}/{args.base}. Fetch it first')
    approval = digest(json.dumps([target, args.remote, base, title, body, stored['patch_sha256']], sort_keys=True).encode())
    result = dict(title=title, body=body, approval=approval)
    with tempfile.TemporaryDirectory() as place:
        files = patched_files(clone, base, data, stored['changed_paths'], place)
        if args.approve is None:
            return dict(state='WAITING_FOR_APPROVAL', **result, diff=data.decode())
        if args.approve != approval:
            raise Refused('the approval belongs to another text, diff, base commit or target. Run the command without --approve and read them again')
        commit = make_branch(clone, base, branch, f'{title}\n\n{body}\n', files, place)
    result.update(branch=branch, commit=commit)
    push = shlex.join(['git', '-C', str(clone), 'push', args.remote, f'refs/heads/{branch}:refs/heads/{branch}'])
    program = shutil.which('gh')
    if not program:
        return dict(state='PREPARED', **result, push=push, files={key: str(out / FILES[key]) for key in ('patch', 'text')},
                    form=f"https://github.com/{args.repository}/compare/{quote(args.base, safe='/')}...{quote(args.head, safe='/:')}?expand=1")
    there = run(['git', 'ls-remote', args.remote, f'refs/heads/{branch}'], clone).decode().split('\t')[0].strip()
    if not there:
        return dict(state='BRANCH_NOT_AT_REMOTE', **result, push=push)
    if there != commit:
        raise Refused(f'the branch {branch} of the remote {args.remote} holds another commit')
    try:
        reply = run([program, 'pr', 'create', '--repo', args.repository, '--base', args.base, '--head', args.head,
                     '--title', title, '--body-file', '-'], clone, data=body.encode()).decode(errors='replace')
        url = next((line.strip() for line in reversed(reply.splitlines()) if re.match(r'\s*https?://\S+\s*$', line)), None)
    except Refused as error:
        # A stop after an earlier gh call leaves a pull request without its address in share.json. gh then names it.
        address = re.search(rf'https?://\S+/{re.escape(args.repository)}/pull/\d+', error.message, re.I)
        if not address or 'already exists' not in error.message:
            raise
        url = address[0]
        result['note'] = 'gh reports that this pull request exists. The program did not compare its title and its text with the approved ones'
    stored['opened'].append(dict(target, approval=approval, commit=commit, url=url))
    fresh = out / (FILES['receipt'] + '.new')
    fresh.write_bytes(encode(stored))
    fresh.chmod(0o600)
    fresh.replace(out / FILES['receipt'])
    return dict(state='OPENED', **result, url=url)


def shaped(pattern, form):
    def value(text):
        if not re.fullmatch(pattern, text):
            raise argparse.ArgumentTypeError(f'expected {form}')
        return text
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    write = actions.add_parser('patch', help='write the patch file, the text and the private receipt of a reviewed change')
    for name in ('package', 'patch', 'review', 'text', 'out'):
        write.add_argument(name, type=Path, metavar=name.upper())
    write.add_argument('--accept', action='append', default=[], metavar='CODE', help='accept one finding of the privacy test')
    request = actions.add_parser('pr', help='show, then open or prepare the pull request; push nothing')
    request.add_argument('out', type=Path, metavar='OUT')
    request.add_argument('--repository', required=True, type=shaped(r'[\w.-]+/[\w.-]+', 'OWNER/NAME'), metavar='OWNER/NAME')
    request.add_argument('--base', required=True, metavar='BRANCH')
    request.add_argument('--head', required=True, type=shaped(r'(?:[\w.-]+:)?[^:]+', '[OWNER:]BRANCH'), metavar='[OWNER:]BRANCH')
    request.add_argument('--clone', required=True, type=Path, metavar='DIR')
    request.add_argument('--remote', default='origin', metavar='NAME')
    request.add_argument('--approve', metavar='DIGEST', help='the value approval of the reply without this option')
    for action in (write, request):
        action.add_argument('--project', type=Path, metavar='DIR', help='default: the current folder for patch, the project of patch for pr')
        action.add_argument('--private-term', action='append', default=[], metavar='TEXT', help='a name that no shared text holds')
    args = parser.parse_args()
    for name in CALLER:
        os.environ.pop(name, None)
    try:
        result = write_patch(args) if args.action == 'patch' else pull_request(args)
    except Refused as error:
        result = dict(state='REFUSED', reason=str(error), **({} if error.private is None else dict(private=error.private)))
    except subprocess.CalledProcessError as error:
        result = dict(state='REFUSED', reason=last_message((error.stderr or b'').decode(errors='replace')))
    except (OSError, ValueError, KeyError, TypeError, BadZipFile, subprocess.SubprocessError) as error:
        result = dict(state='REFUSED', reason=f'{type(error).__name__}: {error}' if isinstance(error, (KeyError, TypeError)) else str(error))
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return int(result['state'] == 'REFUSED')


if __name__ == '__main__':
    sys.exit(main())
