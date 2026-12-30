"""Shared local Git commit review and write service."""

import argparse
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import subprocess
import sys
import tempfile
import time
from urllib.parse import unquote

SUBJECT = re.compile(r"(?:feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)(?:\([-\w.,/ ]+\))?!?: \S.*", re.ASCII)
HASH = re.compile(r"(?<![a-fA-F0-9])[a-fA-F0-9]{40}(?:[a-fA-F0-9]{24})?(?![a-fA-F0-9])")
# The code and the documents name the settings files storage.json and workspace.json of a project, so their generic paths are public.
PRIVATE = re.compile(r"(?<![\w/])(?:_local|\.engineering-skills(?!/(?:storage|workspace)\.json(?!\.*[\w/-]))|\.codex|\.aws)/[\w./-]+")
LOCAL = re.compile(r"(?<![\w/])(?:~|/(?:home|Users|root|tmp|private)|[A-Za-z]:)/[\w./-]+")
TMP = re.compile(r"(?<![\w/])tmp/[\w./-]+")
SECRET = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY|\bgh[pousr]_[A-Za-z0-9]{30,}|\bAKIA[0-9A-Z]{16}\b")
ACTOR = "Leo Rocha (@leomrocha)"
_AUTOMATED_CREDIT = re.compile(
    r"(?im)^(?:(?:co-authored-by|signed-off-by):[^\n]*\b(?:chatgpt|codex|openai|claude|anthropic|github copilot)\b"
    r"|(?:generated|written|authored) (?:with|by) (?:chatgpt|codex|openai|claude|anthropic|github copilot)\b)"
)
# Text between these two lines is the part HUMAN of a file. The rest of the file is the part SHARED.
MARKS = ("<!-- BEGIN HUMAN-ONLY -->", "<!-- END HUMAN-ONLY -->")
PARTS = ("HUMAN", "SHARED")
# A file of code can hold a mark behind its comment sign. A mark inside a sentence or a string is no mark.
_MARK = re.compile(rb"(?:\xef\xbb\xbf)?[\s#/*;%%-]*(?:(%s)|%s)[\s#/*;%%-]*" % tuple(mark.encode() for mark in MARKS))
_PART_LINE = re.compile(r"(.+) (MODIFIED|LEFT OUT): (HUMAN, SHARED|HUMAN|SHARED)(, by an agent)?")
_TRAILER = re.compile(r"[A-Za-z0-9-]+: \S.*|\(cherry picked from commit .*")
# A client program sets one of these variables for the commands of its agent. The programs or the documents of the clients
# show the first four. No program showed the last two: these are names of a client that this computer did not have.
AGENT_SIGNS = ("AI_AGENT", "CLAUDECODE", "PI_CODING_AGENT", "CRUSH", "CODEX_THREAD_ID", "CODEX_CI")
# A shell function: true when a file that differs from the commit $1 is README.md or holds a mark. The complete text of
# both versions in one comparison needs one Git command.
_MARKED = """\
marked() {
changed="git diff --cached --no-ext-diff --no-renames"
found=$($changed --no-textconv --no-color --src-prefix=a/ --dst-prefix=b/ --unified=999999999 $1 2>/dev/null |
LC_ALL=C grep -a -o -e 'HUMAN-ONLY -->' -e '^diff --git a/README.md ' -e '^Binary files ')
case $found in *HUMAN*|*README*) return 0 ;; *Binary*) ;; *) return 1 ;; esac
# The comparison shows no text of a file that Git counts as binary, for example with the attribute -diff.
$changed --name-only -z $1 | xargs -0 sh -c '
marks() { git --literal-pathspecs grep --no-recurse-submodules --no-color -l -F -e "HUMAN-ONLY -->" "$@" 2>/dev/null; }
marks --cached -- "$@" || marks "$0" -- "$@"' "${1:-HEAD}" | grep -q .
}
# During a merge, a file that equals HEAD can lack the change of the other commit.
marked_merge() {
for head in MERGE_HEAD CHERRY_PICK_HEAD REBASE_HEAD; do
[ -e "${GIT_INDEX_FILE%/*}/$head" ] && marked $head && return 0
done
return 1
}
"""
_LEFT_OUT = "engineering-skills-left-out-"      # This file of the Git folder tells the later hooks what pre-commit took out.
# Each hook: the check of this program, and a shell line that ends the hook when the check has nothing to do. Another writer
# can stage a file or commit while a hook before the commit runs, so these hooks start Python only when it is necessary.
HOOKS = {
    "pre-commit": ("check-staged", _MARKED + f"""\
ignored= work=
new=$(git diff --cached --no-ext-diff --no-renames --diff-filter=A --name-only) && [ -z "$new" ] ||
ignored=$(git ls-files --cached --ignored --exclude-per-directory=.gitignore) && [ -z "$ignored" ] || work=1
[ -z "$work" ] && [ -n "{''.join(f'${name}' for name in AGENT_SIGNS)}" ] && {{ marked || marked_merge; }} && work=1
[ -z "$work" ] && exit 0"""),
    "commit-msg": ('check-hook --message-file "$1"', _MARKED + f"""\
if [ ! -e "${{1%/*}}/{_LEFT_OUT}$PPID" ] && ! marked && ! marked_merge &&
! LC_ALL=C grep -q -E ' (MODIFIED|LEFT OUT): (HUMAN|SHARED)' "$1"; then
# An amended commit replaces HEAD, so its lines also name the changes of HEAD.
case $(ps -ww -o args= -p $PPID) in *" --am"*) ;; *" commit"*) exit 0 ;; esac
marked "$(git rev-parse --verify -q HEAD^ || git hash-object -t tree /dev/null)" || exit 0
fi"""),
    # A rebase writes earlier commits again.
    "post-commit": ("check-commit", 'rebase=$(git rev-parse --git-path rebase-merge) && [ -d "$rebase" ] && exit 0'),
}
HOOK_MARK = "# engineering-skills commit hook "
# The digest of the hook that an earlier version installed. The installer replaces it.
EARLIER_HOOK = "cd71c2e58df05c2df9ea00401dca806017bccd23d6f9cb26f068524243487312"
OPEN_CHANGE = "open change of another agent or of the owner"        # the start of the reason of DreamOn
STOP = 97       # Exit code of a hook check that stops the commit. Each other code except 0 is a fault of the check.
_GENERIC_SCOPE = re.compile(r"(?:wave[- ]?\d+|general|misc|improvements?)", re.I)
_GENERIC_CHANGE = re.compile(
    r"(?:apply (?:a )?(?:(?:reviewed|verified) )?(?:(?:round) )?(?:corrections?|improvements?|changes?)"
    r"|(?:make|fix|update|complete) (?:various |some |the )?(?:changes|fixes|work|things|issues)"
    r"|share a reviewed correction|withdraw (?:a stopped round correction|an improvement after verification))",
    re.I,
)


class Refused(ValueError):
    """The candidate failed a check without a confirmed commit."""


class HookStop(Exception):
    """The commit must not go on: no file is left for it."""


class WrittenError(RuntimeError):
    """Git advanced the current ref and requires inspection."""


def git(root, *args, data=None, env=None, missing_ok=False):
    result = subprocess.run(
        ["git", "-C", str(root), *args], input=data, capture_output=True,
        env={**os.environ, **(env or {})},
    )
    if result.returncode and not (missing_ok and result.returncode == 1):
        # Raw diagnostics can repeat unapproved metadata.
        raise Refused("Git refused " + next(word for word in args if word[0] != "-" and "=" not in word))
    return result.stdout


def change_index(root, *args, **options):
    """Run a Git command that writes the index. Another Git command can hold the lock of the index for a moment."""
    for attempt in range(20):
        try:
            return git(root, *args, **options)
        except Refused:
            if attempt == 19:
                raise
            time.sleep(0.1)


def repo_root(root):
    root = Path(root).resolve()
    found = Path(os.fsdecode(git(root, "rev-parse", "--show-toplevel")).strip()).resolve()
    if found != root:
        raise Refused("select the repository root")
    return root


def private_reason(text, root=None, *, message=False):
    """Return the reason why a text can hold a private value or a private path, or None."""
    text = unquote(text.replace("\\", "/"))
    if SECRET.search(text):
        return "the text has the form of a private key or an access key"
    if PRIVATE.search(text):
        return "the text names a file of a private folder"
    if message and (LOCAL.search(text) or TMP.search(text)):
        return "the text names a path of this computer"
    if root is None:
        return None
    if any(str(place) in text for place in (root, Path.home()) if len(place.parts) > 2) or any(
            (root / match.group().rstrip("./")).is_file() for match in TMP.finditer(text)):
        return "the text names a path of this computer"
    return None


def private(text, root=None, *, message=False):
    return private_reason(text, root, message=message) is not None


def message_text(message):
    if not isinstance(message, str):
        raise Refused("Git message must be text")
    return message.rstrip("\n")


def form_findings(value, *, root=None, public_ids=(), tag=False):
    """List what the form and the text of a message do not meet."""
    lines, found = value.split("\n"), []
    if any(ord(c) < 32 and c != "\n" for c in value) or not lines[0].strip():
        found.append("invalid Git message text")
    if not tag and not SUBJECT.fullmatch(lines[0]):
        found.append("subject does not match the conventional commit format")
    if len(lines) > 1 and lines[1]:
        found.append("separate subject and body with a blank line")
    if reason := private_reason(value, root, message=True):
        found.append("Git message contains a private reference or value: " + reason)
    if _AUTOMATED_CREDIT.search(value):
        found.append("Git message contains automated authorship attribution")
    if set(HASH.findall(value)) - set(public_ids):
        found.append("Git message contains an unclassified object ID or digest")
    return found


def what_findings(value, *, checkpoint=False):
    """List what the subject does not name. A subject of another form gives no finding here."""
    subject = value.split("\n")[0]
    if not SUBJECT.fullmatch(subject):
        return []
    found = []
    command, summary = subject.split(": ", 1)
    before, _, scope = command.rstrip("!").partition("(")
    scope = scope.removesuffix(")")
    if scope and _GENERIC_SCOPE.fullmatch(scope):
        found.append("name the affected public component in the commit scope")
    if checkpoint:
        if before != "chore" or not scope or not summary.startswith("record ") or summary in {
            "record state", "record the state", "record current state", "record the current state",
        }:
            found.append("an empty checkpoint must name the existing component state it records")
    elif (_GENERIC_CHANGE.fullmatch(summary.rstrip("."))
          or re.fullmatch(r"(?:correct|restore|apply the selected change to) \S*[/.]\S+(?: and \d+ other files?)?",
                          summary.rstrip("."), flags=re.IGNORECASE)
          or summary.lower().startswith(("checkpoint ", "record checkpoint"))
          or not any(character.isspace() for character in summary)):
        found.append("name the concrete action and its affected component in the commit subject")
    return found


def validate_message(message, *, root=None, public_ids=(), tag=False):
    """Refuse a message for a text that leaves this computer: an export branch or release notes."""
    value = message_text(message)
    if found := form_findings(value, root=root, public_ids=public_ids, tag=tag):
        raise Refused(found[0])
    return value


def _check_what(message, *, checkpoint=False):
    if found := what_findings(message, checkpoint=checkpoint):
        raise Refused(found[0])
    return message


def message_warnings(value, *, root=None, public_ids=(), checkpoint=False, tag=False):
    found = form_findings(value, root=root, public_ids=public_ids, tag=tag)
    return [dict(file="commit message", reason=reason)
            for reason in found + ([] if tag else what_findings(value, checkpoint=checkpoint))]


def shown_name(name):
    return "".join(c if c.isprintable() else ascii(c)[1:-1] for c in name)


def warning_text(row):
    """One line for a warning: name, lines when they exist, reason."""
    name = shown_name(row["file"])
    lines = ":" + ",".join(map(str, row["lines"])) if row.get("lines") else ""
    return f"WARNING {name}{lines}: {row['reason']}"


def show_warnings(rows):
    for row in rows:
        print(warning_text(row), file=sys.stderr, flush=True)


def public_message(kind, scope, summary, *, cause="", effect="", verification="", body="", breaking=False):
    """Format the concrete action and any independently supported public details. The commit checks the message."""
    if any(not isinstance(value, str) or "\n" in value for value in (kind, scope or "", summary)):
        raise Refused("commit type, scope and action must each fit one line")
    prefix = kind + (f"({scope})" if scope else "") + ("!" if breaking else "")
    details = "\n\n".join(text.strip() for text in (cause, effect, verification, body) if text.strip())
    return f"{prefix}: {summary}" + (f"\n\n{details}" if details else "")


def file_change_message(kind, files, action, *, cause="", effect="", verification=""):
    """Build a prospective message from the reviewed public component paths."""
    ordered = sorted({path_name(name) for name in files})
    if not ordered:
        raise Refused("name the files of the automated change")
    production = [name for name in ordered if not name.startswith("tests/")]
    # A document explains the change, so a program or a configuration names the component.
    programs = [name for name in production if PurePosixPath(name).suffix not in {".md", ".rst"}]
    first = PurePosixPath((programs or production or ordered)[0])
    name = first.stem if len(first.parts) == 1 else first.parts[0]
    scope = re.sub(r"[^a-z0-9._-]+", "-", name.lower()).strip("-.") or "source"
    if _GENERIC_SCOPE.fullmatch(scope):
        scope = re.sub(r"[^a-z0-9._-]+", "-", first.stem.lower()).strip("-.") + "-source"
    component = {
        "harness/dreamon_run.py": "DreamOn iteration and evidence recovery",
        "harness/dreamon_effect.py": "DreamOn correction verification",
        "harness/operations.py": "request execution and recovery",
        "harness/commit_service.py": "local commit review",
    }.get(str(first))
    if component is None:
        component = re.sub(r"[_-]+", " ", first.stem).strip() or scope
        if not production:
            component = component.removeprefix("test ") + " tests"
        elif first.suffix in {".md", ".rst"}:
            component += " guidance"
        elif first.suffix in {".json", ".toml", ".yaml", ".yml"}:
            component += " configuration"
    verb = {"correct": "repair", "restore": "restore prior", "apply the selected change to": "export corrections for"}.get(action)
    if verb is None:
        raise Refused("name the supported automated commit action")
    return public_message(kind, scope, f"{verb} {component}", cause=cause, effect=effect,
                          verification=verification, body="Affected paths\n" + "\n".join(f"- {path}" for path in ordered))

def legacy_file_change_message(kind, files, action, *, cause="", effect="", verification=""):
    """Reconstruct the exact pre-correction message for a historical receipt."""
    ordered = sorted({path_name(name) for name in files})
    if not ordered:
        raise Refused("name the files of the automated change")
    first = PurePosixPath(ordered[0])
    name = first.stem if len(first.parts) == 1 else first.parts[0]
    scope = re.sub(r"[^a-z0-9._-]+", "-", name.lower()).strip("-.") or "source"
    if _GENERIC_SCOPE.fullmatch(scope):
        scope = re.sub(r"[^a-z0-9._-]+", "-", first.stem.lower()).strip("-.") + "-source"
    other = len(ordered) - 1
    suffix = f" and {other} other {'files' if other != 1 else 'file'}" if other else ""
    sections = [f"{kind}({scope}): {action} {first}{suffix}", cause, effect, verification,
                "Affected paths\n" + "\n".join(f"- {path}" for path in ordered)]
    return "\n\n".join(part.strip() for part in sections if part.strip())


def path_name(path):
    """Return a path that Git can hold in a commit of the repository."""
    item = PurePosixPath(path)
    if not item.parts or item.is_absolute() or path != item.as_posix() or ".." in item.parts or item.parts[0] == ".git":
        raise Refused("staged candidate names an invalid path")
    return path


def path_reason(path):
    """Return the reason why a path can name a private file, or None."""
    parts = PurePosixPath(path).parts
    if parts[0] in {"tmp", "_local", ".engineering-skills", ".codex", ".aws"}:
        return f"{parts[0]}/ is a folder for files of this computer"
    if path != ".env" and any(part in {".env", ".env.local"} for part in parts):
        return "a settings file with this name can hold private values"
    if any(ord(c) < 32 for c in path):
        return "the name holds a control character"
    return None


@dataclass(frozen=True)
class Review:
    base: str
    staged_digest: str
    paths: tuple


def private_lines(diff, root):
    """Give the file, the line number and the reason of each private line that a unified diff adds."""
    name, number, old, new = "", 0, 0, 0
    # A line without one of these texts meets no rule of private_reason. This test keeps a large diff fast.
    marks = [mark for mark in ("_local/", ".engineering-skills/", ".codex/", ".aws/", "tmp/", " PRIVATE KEY", "ghp_", "gho_", "ghu_", "ghs_",
                               "ghr_", "AKIA", "%", "\\", str(root), str(Path.home())) if mark in diff]
    for line in diff.split("\n"):       # A form feed inside a line ends no line of a diff.
        if old > 0 or new > 0:
            if marks and line.startswith("+") and any(mark in line for mark in marks) and (reason := private_reason(line[1:], root)):
                yield name, number, reason
            if not line.startswith("\\"):
                old -= not line.startswith("+")
                new -= not line.startswith("-")
                number += not line.startswith("-")
        elif hunk := re.match(r"@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line):
            old, number, new = int(hunk[1] or 1), int(hunk[2]), int(hunk[3] or 1)
        elif line.startswith("+++ "):
            name = line[4:].split("\t")[0].strip('"').removeprefix("b/")


def ignored_files(root, names, env=None):
    """Map each name that a .gitignore of the repository names to this .gitignore. A personal rule of the user does not count."""
    if not names:
        return {}
    # --no-index: Git tests the rules also for a file that the index holds. "./" keeps a name with a colon at its start literal.
    try:
        found = git(root, "-c", "core.excludesFile=", "check-ignore", "--no-index", "-v", "-z", "--stdin",
                    data=b"".join(b"./" + os.fsencode(name) + b"\0" for name in names), env=env, missing_ok=True).split(b"\0")
    except Refused:     # One name below a link or in a submodule: check-ignore refuses the complete list. ls-files names no source.
        found = git(root, "ls-files", "--cached", "--ignored", "--exclude-per-directory=.gitignore", "-z", env=env).split(b"\0")
        return dict.fromkeys(set(map(os.fsdecode, found)) & set(names), ".gitignore")
    return {os.fsdecode(name[2:]): os.fsdecode(source) for source, _, pattern, name in zip(*[iter(found)] * 4)
            if PurePosixPath(os.fsdecode(source)).name == ".gitignore" and not pattern.startswith(b"!")}


def left_out(root, names, base, env=None, ignored=None):
    """Map each name that a commit on base leaves out to its .gitignore: a .gitignore names it, and neither base nor a
    commit that Git integrates now holds it."""
    found = ignored_files(root, names, env) if ignored is None else {name: ignored[name] for name in names if name in ignored}
    for commit in (base, "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD^", "REBASE_HEAD"):
        if not found:
            break
        if commit == base or git(root, "rev-parse", "--verify", "-q", commit, missing_ok=True):
            # All names of the commit: thousands of names do not fit into the arguments of a command.
            held = git(root, "ls-tree", "-r", "-z", "--name-only", commit, env=env)
            for name in held.split(b"\0"):
                found.pop(os.fsdecode(name), None)
    return found


def _left_out_warning(root, name, source, *, blob="", staged=False):
    place = "The file is still on the disk" if os.path.lexists(root / name) else "The file is not on the disk"
    return dict(file=name, reason=f"left out of the commit. {source} names it. {place}{' and in the index' if staged else ''}."
                + (f" The staged content differs from the disk: git cat-file -p {blob} shows it." if blob else ""))


def _change(base, commit):
    """The arguments of git diff for the change from base to the index or to a commit."""
    return [base, commit] if commit else ["--cached", base]


def staged_rows(root, base, env=None, commit=None):
    """The status and the name of each file that the index, or the given commit, changes against base."""
    fields = git(root, "diff", "--no-ext-diff", "--no-renames", "--name-status", "-z", *_change(base, commit), "--", env=env).split(b"\0")
    return [(status.decode(), os.fsdecode(name)) for status, name in zip(*[iter(fields)] * 2)]


def _only_staged(root, env=None):
    """Map each staged file that differs from the disk to its object ID. Without this ID, nobody finds the content of a file
    again that leaves the index."""
    changed = git(root, "diff", "--no-ext-diff", "--no-renames", "--no-abbrev", "--raw", "-z", env=env).split(b"\0")
    return {os.fsdecode(name): row.split()[2].decode() for row, name in zip(*[iter(changed)] * 2)}


def _second_index(env=None):
    """True for "git commit -- FILE": Git commits a second index, and the index of the repository keeps the file."""
    return Path((env or os.environ).get("GIT_INDEX_FILE", "")).name.startswith("next-index-")


def take_out_ignored(root, base, env=None):
    """Take each new staged file that a .gitignore names out of the index of the commit. Return (the status and the name
    of each file that stays, warnings, the .gitignore of each ignored file that stays)."""
    rows = staged_rows(root, base, env)
    ignored = ignored_files(root, [name for status, name in rows if status != "D"], env)
    out = left_out(root, [name for status, name in rows if status == "A"], base, env, ignored)
    if not out:
        return rows, [], ignored
    blobs = _only_staged(root, env)
    try:
        change_index(root, "update-index", "--force-remove", "-z", "--stdin", env=env,
                     data=b"".join(os.fsencode(name) + b"\0" for name in out))
    except Refused:
        return rows, [dict(file=name, reason=f"{source} names it, and Git could not take it out of the index. The file stays "
                           "in the commit.") for name, source in out.items()], {}
    return ([row for row in rows if row[1] not in out],
            [_left_out_warning(root, name, source, blob=blobs.get(name, ""), staged=_second_index(env)) for name, source in out.items()],
            {name: source for name, source in ignored.items() if name not in out})


_PROGRAM = ContextVar("a program of an agent writes", default=False)


@contextmanager
def as_agent():
    """The commits inside this block count as commits of an agent. No other program gets the sign."""
    token = _PROGRAM.set(True)
    try:
        yield
    finally:
        _PROGRAM.reset(token)


def by_agent():
    """True when an agent writes: its client program sets a variable of AGENT_SIGNS, or its program uses as_agent. Without
    a sign, a person writes."""
    return _PROGRAM.get() or any(os.environ.get(name) for name in AGENT_SIGNS)


def mark_ranges(lines):
    """Return (the line range of each part HUMAN, the number of the first line whose mark has no partner or 0)."""
    ranges, start = [], None
    for index, line in enumerate(lines):
        mark = _MARK.fullmatch(line) if b"HUMAN-ONLY" in line else None
        if mark and mark[1]:
            if start is not None:
                break
            start = index
        elif mark:
            if start is None:
                return ranges, index + 1
            ranges.append((start, index + 1))
            start = None
    return ranges, 0 if start is None else start + 1


def _same_places(before, ranges, after):
    """The ranges of another version of a text, at the places that a comparison of the lines gives."""
    from difflib import SequenceMatcher

    first = next((i for i, pair in enumerate(zip(before, after)) if pair[0] != pair[1]), min(len(before), len(after)))
    last = next((i for i, pair in enumerate(zip(reversed(before[first:]), reversed(after[first:]))) if pair[0] != pair[1]),
                min(len(before), len(after)) - first)
    steps = [("equal", 0, first, 0, first)]
    middle = SequenceMatcher(None, before[first:len(before) - last], after[first:len(after) - last], autojunk=False)
    steps += [(kind, *(first + place for place in places)) for kind, *places in middle.get_opcodes()]
    steps.append(("equal", len(before) - last, len(before), len(after) - last, len(after)))

    def place(index, end):
        kind, i1, _, j1, j2 = next(step for step in steps if step[1] <= index < step[2])
        return j1 + index - i1 + end if kind == "equal" else j2 if end else j1
    return [(place(start, 0), place(end - 1, 1)) for start, end in ranges]


@dataclass(frozen=True)
class Version:
    """The lines of one version of a file, the ranges of its parts HUMAN and the line of a mark without a partner."""
    lines: list
    ranges: list
    broken: int = 0

    def human(self):
        return [self.lines[start:end] for start, end in self.ranges]


def _content(root, place, name, env=None):
    """The bytes of a file in a commit, or in the index for the place ":0". An absent file and a submodule give no bytes."""
    try:
        return git(root, "cat-file", "blob", f"{place}:{name}", env=env) if place else b""
    except Refused:
        return b""


def _version(root, content, *, before=None, commit=None, name=None):
    """Read the marks. When a mark has no partner, the last version without such a mark gives the places: the version
    before, or an earlier version of the file in the history of commit."""
    lines = content.split(b"\n")
    ranges, broken = mark_ranges(lines)
    if broken and before:
        ranges = _same_places(before.lines, before.ranges, lines)
    elif broken:
        try:
            history = git(root, "--literal-pathspecs", "log", "--format=%H", commit, "--", name).decode().split()
        except Refused:         # No commit exists.
            history = []
        ranges = []
        for earlier in history:
            good = _content(root, earlier, name).split(b"\n")
            found, wrong = mark_ranges(good)
            if not wrong:
                ranges = _same_places(good, found, lines)
                break
    return Version(lines, ranges, broken)


def changed_parts(before, after):
    """The parts that differ between two versions of a file. The version before decides what is HUMAN: a new pair of marks
    around other text changes SHARED. A mark that is removed or moved changes HUMAN."""
    if before.lines == after.lines:
        return set()
    kept, rest = [], list(after.ranges)
    for block in before.human():
        while rest and after.lines[slice(*rest[0])] != block:
            rest.pop(0)
        if not rest:
            break
        kept.append(rest.pop(0))
    parts = set()
    if len(kept) < len(before.ranges):
        parts.add("HUMAN")
        count = len(before.ranges)
        kept = after.ranges[:count] if len(after.ranges) >= count else _same_places(before.lines, before.ranges, after.lines)

    def shared(lines, ranges):
        edges = [0, *(edge for pair in ranges for edge in pair), len(lines)]
        return [lines[start:end] for start, end in zip(edges[::2], edges[1::2])]
    old, new = shared(before.lines, before.ranges), shared(after.lines, kept)
    same = sum(old, []) == sum(new, [])
    if not same:
        parts.add("SHARED")
    if "HUMAN" not in parts and before.ranges:
        # The same text around the marks at another place, or a line that stands on the other side of a part HUMAN now.
        if same or _crossed(old, new):
            parts.add("HUMAN")
    return parts


def _crossed(old, new):
    from collections import Counter

    places = []
    for pieces in (old, new):
        count = Counter(line for piece in pieces for line in piece)
        places.append({line: number for number, piece in enumerate(pieces) for line in piece
                       if count[line] == 1 and re.search(rb"\w", line)})
    return any(places[1].get(line, number) != number for line, number in places[0].items())


def _marked_files(root, places, names, env=None):
    """README.md and each file of names whose text holds a mark in one of the places. The names can be thousands."""
    names, found = set(names), set()
    paths = sorted(names) if sum(len(name) for name in names) < 50_000 else []
    for place in places if names else ():
        held = git(root, "--literal-pathspecs", "grep", "--no-recurse-submodules", "--no-color", "-l", "-z", "-F", "-e", MARKS[0], "-e", MARKS[1],
                   place, "--", *paths, env=env, missing_ok=True).split(b"\0")
        found |= {os.fsdecode(name).removeprefix(place + ":") for name in held}
    return sorted(names & (found | {"README.md"}))


@dataclass(frozen=True)
class Integration:
    """The commit that a merge, a pull, a cherry-pick or a rebase brings now, the commit before its change, the tree that Git
    gives for the merge, and the files with a conflict in this tree. An earlier Git gives no tree."""
    commit: str
    origin: str
    tree: str
    conflicts: frozenset


def _integration(root):
    for marker in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REBASE_HEAD"):
        if commit := git(root, "rev-parse", "--verify", "-q", marker, missing_ok=True).decode().strip():
            merge = marker == "MERGE_HEAD"
            query = ("merge-base", "HEAD", commit) if merge else ("rev-parse", "--verify", "-q", commit + "^")
            origin = git(root, *query, missing_ok=True).decode().strip()
            done = subprocess.run(["git", "-C", str(root), "merge-tree", "--write-tree", "-z", "--name-only", "--no-messages",
                                   *([] if merge else ["--merge-base=" + origin]), "HEAD", commit], capture_output=True)
            tree, *conflicts = done.stdout.split(b"\0") if done.returncode in (0, 1) else [b""]
            return Integration(commit, origin, tree.decode(), frozenset(os.fsdecode(name) for name in conflicts if name))
    return None


@dataclass(frozen=True)
class Change:
    """The parts of a file that differ from the commit before, and those that no other commit brings: the writer changed them.
    place holds the version for the commit when the file stays out. absent names the commit whose change of the file is then
    absent, and dropped is true when the index does not hold the change of HUMAN of this commit."""
    parts: set
    own: set
    broken: int
    place: str
    absent: str = ""
    dropped: bool = False


def own_changes(root, base, env=None):
    """Map README.md and each file with marks to its Change from base to the index."""
    result, joined = {}, _integration(root)
    rows = {name for _, name in staged_rows(root, base, env)}
    # A file that equals base can lack the change of the other commit.
    other = {name for _, name in staged_rows(root, joined.tree, env)} if joined and joined.tree else set()
    for name in _marked_files(root, ["--cached", base, *([joined.tree] if other else [])], rows | other, env):
        before = _version(root, _content(root, base, name, env), commit=base, name=name)
        clean = joined and joined.tree and name not in joined.conflicts
        merged = _version(root, _content(root, joined.tree, name), before=before) if joined and joined.tree else before
        after = _version(root, _content(root, ":0", name, env), before=merged if clean else before)
        if name != "README.md" and not any(version.ranges or version.broken for version in (before, merged, after)):
            continue            # The file names a mark inside a sentence.
        # Without a changed line, only the mode of the file differs.
        parts = changed_parts(before, after) or ({"SHARED"} if name in rows else set())
        if not joined:
            result[name] = Change(parts, parts, after.broken, base)
        elif clean:
            own = changed_parts(merged, after) or ({"SHARED"} if name in other else set())
            result[name] = Change(parts, own, after.broken, joined.tree)
        else:
            theirs, origin = (_version(root, _content(root, place, name), commit=place or joined.commit, name=name)
                              for place in (joined.commit, joined.origin))
            brings = theirs.human() != origin.human()       # An older branch without the marks brings no change of HUMAN.
            sources = [before, merged] + ([theirs] if brings else [])
            own = set.intersection(*(changed_parts(source, after) for source in (before, merged, theirs))) & {"SHARED"}
            if (any("HUMAN" in changed_parts(source, after) for source in sources)
                    and not any(source.human() == after.human() and "HUMAN" not in changed_parts(source, after) for source in sources)):
                own.add("HUMAN")
            result[name] = Change(parts, own, after.broken, base, joined.commit, brings and theirs.human() != after.human())
    return result


def human_changes(root, base, env=None):
    """Map each file whose part HUMAN an agent changes in the index to its Change. A person can change each part."""
    return {name: change for name, change in own_changes(root, base, env).items() if "HUMAN" in change.own} if by_agent() else {}


def _broken_warning(name, line):
    return dict(file=name, lines=[line], reason="this mark of a part HUMAN has no pair. The last version with complete pairs gives the "
                "place of the part HUMAN. Without such a version, the complete file is the part SHARED.")


def _staged_ids(root, names, env=None):
    """Map each name to its object ID in the index. An absent file has an empty text."""
    rows = git(root, "--literal-pathspecs", "ls-files", "--stage", "-z", "--", *names, env=env).split(b"\0")
    found = {os.fsdecode(row.partition(b"\t")[2]): row.split()[1].decode() for row in rows if row}
    return {name: found.get(name, "") for name in names}        # A name can be a folder in the index.


def _restore(root, places, env=None):
    """Give each file of the index its version of a commit or a tree. places maps the name to the commit or the tree. A file
    that is absent there leaves the index."""
    entries, absent = [], b"0 " + b"0" * len(git(root, "rev-parse", next(iter(places.values()))).strip()) + b"\t"
    for name, place in places.items():
        entry = git(root, "--literal-pathspecs", "ls-tree", "-z", place, "--", name, env=env)
        entries.append(entry or absent + os.fsencode(name) + b"\0")
    change_index(root, "update-index", "--add", "--replace", "-z", "--index-info", env=env, data=b"".join(entries))


def take_out_human(root, base, rows, env=None):
    """Take each file whose part HUMAN an agent changes out of the index of the commit. During a merge, the file gets the text
    that Git gives for the merge, else its version of base. Return (the status and the name of each file that the commit
    changes, warnings, the object ID of each version that stays out)."""
    out = human_changes(root, base, env)
    if not out:
        return rows, [], {}
    warnings = [_broken_warning(name, change.broken) for name, change in out.items() if change.broken]
    blobs, left = _only_staged(root, env), _staged_ids(root, list(out), env)
    try:
        _restore(root, {name: change.place for name, change in out.items()}, env)
    except Refused:
        return rows, warnings + [dict(file=name, reason="an agent changed the part HUMAN, and Git could not take the file out of the "
                                      "index. The change stays in the commit.") for name in out], {}
    for name, change in out.items():
        held = "the version of HEAD" if change.place == base else "the text that Git gives for the merge"
        warnings.append(dict(file=name, reason="left out of the commit. An agent changed the part HUMAN: the marks or the text between them. "
                             f"The commit holds {held} of this file. "
                             + (f"The change of this file in commit {change.absent[:12]} is absent. " if change.absent else "")
                             + "The change of the agent is still on the disk."
                             + (f" The staged content differs from the disk: git cat-file -p {blobs[name]} shows it." if name in blobs else "")))
    return staged_rows(root, base, env), warnings, left


def part_lines(root, base, env=None, *, left=(), without=(), parent=None, earlier=""):
    """Return (the lines for the commit message about the parts that change, warnings). left names the files that stay out.
    An amended commit replaces HEAD: parent names the commit before it. earlier is a message with lines about the parts
    that this writer did not change."""
    agent, lines, warnings = by_agent(), [], []
    own = {name: change for name, change in own_changes(root, base, env).items() if name not in without}
    writers = {(line[1], part): bool(line[4]) for line in map(_PART_LINE.fullmatch, earlier.split("\n")) if line and line[2] == "MODIFIED"
               for part in line[3].split(", ")}
    for name, change in (own if parent is None else own_changes(root, parent, env)).items():
        groups = {}
        for part in PARTS:
            if part in change.parts:
                mine = name in own and part in own[name].own
                groups.setdefault(agent if mine else writers.get((shown_name(name), part), False), []).append(part)
        lines += [(name, "MODIFIED", parts, writer) for writer, parts in groups.items()]
    for name, change in own.items():
        if change.broken:
            warnings.append(_broken_warning(name, change.broken))
        if change.dropped and name not in left and "HUMAN" not in change.own:
            warnings.append(dict(file=name, reason=f"the change of the part HUMAN in commit {change.absent[:12]} is absent."))
        if agent and change.own:
            parts = [part for part in PARTS if part in change.own]
            warnings.append(dict(file=name, reason=f"an agent changed the part {' and the part '.join(parts)}. The change stays in the commit."))
    lines += [(name, "LEFT OUT", ["HUMAN"], True) for name in left]
    return [f"{shown_name(name)} {verb}: {', '.join(parts)}{', by an agent' if writer else ''}" for name, verb, parts, writer in lines], warnings


def add_lines(message, lines, *, amended=False, comment=None):
    """Put the lines of part_lines at the end of the text of a message, before its trailers. They replace the earlier lines.
    An amended commit keeps an earlier line about a file that stayed out. comment is the comment sign of a message from an
    editor."""
    rows, tail = message.split("\n"), []
    if comment:
        end = next((number for number, row in enumerate(rows) if re.fullmatch(re.escape(comment) + r" -+ >8 -+", row)), len(rows))
        while end and (not rows[end - 1].strip() or rows[end - 1].startswith(comment)):
            end -= 1
        rows, tail = rows[:end], rows[end:]
    else:
        while rows and not rows[-1].strip():
            tail.insert(0, rows.pop())
    if not any(row.strip() and not (comment and row.startswith(comment)) and not row.startswith("Signed-off-by: ") for row in rows):
        return message          # Git stops a commit without a text. A line of this program must not start it.
    human = {line[1] for line in map(_PART_LINE.fullmatch, lines) if line[2] == "LEFT OUT" or "HUMAN" in line[3]}
    text, removed = [], False
    for row in [*rows, None]:
        line = _PART_LINE.fullmatch(row) if row else None
        if line and not (line[2] == "LEFT OUT" and amended and line[1] not in human):
            removed = True
            continue
        # The blank line before the earlier lines leaves with them. The other blank lines are text of the writer.
        if removed and text and not text[-1].strip() and not (row or "").strip():
            text.pop()
        removed = False
        if row is not None:
            text.append(row)
    start = next((number + 1 for number in range(len(text) - 1, -1, -1) if not text[number].strip()), 0)
    trailers = start and _TRAILER.fullmatch(text[start]) and all(row[:1].isspace() or _TRAILER.fullmatch(row) for row in text[start:])
    end = start - 1 if trailers else len(text)
    if lines:
        text[end:end] = ([] if end and _PART_LINE.fullmatch(text[end - 1]) else [""]) + lines
    return "\n".join(text + tail)


def same_message(written, issued):
    """True when the message of a commit is the issued message, with or without the lines about the parts."""
    return add_lines(issued, [row for row in written.split("\n") if _PART_LINE.fullmatch(row)]) == written


def human_left_out(root, commit, names):
    """The files of names that a finished commit leaves out for their part HUMAN. Its message names them."""
    text = git(root, "log", "-1", "--no-show-signature", "--encoding=UTF-8", "--format=%B", commit).decode("utf-8", "replace")
    out = {line[1] for line in map(_PART_LINE.fullmatch, text.split("\n")) if line and line[2] == "LEFT OUT"}
    return {name for name in names if shown_name(name) in out}


def staged_warnings(root, base, rows, ignored, env=None, commit=None, merged=()):
    """Warn about the files and the added lines that stay in a commit: the index, or the given commit with its merged parents.
    ignored maps each ignored file to its .gitignore."""
    present = [(status, name) for status, name in rows if status != "D"]
    if not commit and git(root, "rev-parse", "--verify", "-q", "MERGE_HEAD", missing_ok=True):
        merged = ("MERGE_HEAD",)
    for other in merged:
        # The other branch already holds the files that equal its version.
        own = {name for _, name in staged_rows(root, other, env, commit)}
        present = [row for row in present if row[1] in own]
    if not present:
        return []
    warnings = []
    for status, name in present:
        if name in ignored:
            warnings.append(dict(file=name, reason=f"{ignored[name]} names it, and Git already holds it. The file stays in the commit."))
        elif status == "A":
            reason = "Git does not track this settings file yet, and it can hold private values" if name == ".env" else path_reason(name)
            if reason:
                warnings.append(dict(file=name, reason=reason + ". The file stays in the commit."))
    changes = git(root, "-c", "core.quotePath=false", "diff", "--no-ext-diff", "--no-textconv", "--no-renames",
                  "--no-color", "--src-prefix=a/", "--dst-prefix=b/", "--unified=0", *_change(base, commit), "--", env=env)
    places, names = {}, {name for _, name in present}
    for name, number, reason in private_lines(changes.decode("utf-8", "surrogateescape"), root):
        if not merged or name in names:
            places.setdefault((name, reason), []).append(number)
    return warnings + [dict(file=name, lines=lines, reason=reason + ". The line stays in the commit.")
                       for (name, reason), lines in places.items()]


def check_files(root, base, paths, env=None):
    """Refuse a private file for an export: a private path, a file that an ignore rule names, and a new .env. The removal of
    an ignored file passes."""
    if any(path_reason(path) for path in paths):
        raise Refused("staged candidate names a private or invalid path")
    if ".env" in paths and not git(root, "ls-tree", "--name-only", base, "--", ".env", env=env):
        raise Refused("Git does not track .env in this repository, so it can hold private values")
    present = git(root, "diff", "--cached", "--no-ext-diff", "--no-renames", "--name-only", "--diff-filter=d", "-z", base, "--", env=env)
    # --no-index: Git tests the rules also for a file that the index holds. The rules of the repository count, not those of the user.
    ignored = git(root, "-c", "core.excludesFile=", "check-ignore", "--no-index", "-z", "--stdin", data=present, missing_ok=True) if present else b""
    if ignored:
        names = ", ".join(os.fsdecode(name) for name in ignored.split(b"\0") if name)
        raise Refused(f"an ignore rule of the repository names a staged file: {names}. Correct the rule, or leave the file out")


def review_index(root, *, allowed, base="HEAD", env=None, allow_empty=False, strict=False):
    """Read the staged candidate. It holds only approved paths. An approved path without a change is absent from the result.
    strict refuses each private file and line, for a branch that leaves this computer. A local commit warns instead."""
    root = repo_root(root)
    base = git(root, "rev-parse", "--verify", base + "^{commit}", env=env).decode().strip()
    options = ["diff", "--cached", "--no-ext-diff", "--no-textconv", "--no-renames"]
    raw_paths = git(root, *options, "--name-only", "-z", base, "--", env=env)
    paths = tuple(sorted(path_name(os.fsdecode(value)) for value in raw_paths.split(b"\0") if value))
    approved = {path_name(name) for name in allowed}
    if set(paths) - approved or strict and set(paths) != approved:
        raise Refused("staged paths differ from the approved paths")
    if not paths and not allow_empty:
        raise Refused("staged candidate is empty")
    if strict:
        check_files(root, base, paths, env)
        changes = git(root, *options, "--unified=0", "--text", base, "--", env=env)
        for name, number, _ in private_lines(changes.decode("utf-8", "replace"), root):
            # The place without the text: the message can reach a log.
            raise Refused(f"staged candidate contains a private reference or value: {name}:{number}")
    entries = git(root, "ls-files", "--stage", "-z", env=env)
    for row in entries.split(b"\0"):
        if row and row.partition(b"\t")[0].split()[-1] != b"0":
            raise Refused("staged candidate has unresolved paths")
    return Review(base, hashlib.sha256(entries).hexdigest(), paths)


def identity(env=None):
    return {**(env or {}), "GIT_AUTHOR_NAME": ACTOR, "GIT_AUTHOR_EMAIL": "",
            "GIT_COMMITTER_NAME": ACTOR, "GIT_COMMITTER_EMAIL": ""}


def lock(root):
    where = git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").decode().strip()
    descriptor = os.open(Path(where) / "engineering-skills-commit.lock",
                         os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    stream = os.fdopen(descriptor, "r+b")
    try:
        fcntl.flock(stream, fcntl.LOCK_EX)
    except OSError:
        stream.close()
        raise
    return stream


def _same_tree(root, commit, expected_tree, message):
    tree = git(root, "rev-parse", commit + "^{tree}").decode().strip()
    actual = git(root, "log", "-1", "--no-show-signature", "--encoding=UTF-8", "--format=%B", commit).decode().rstrip("\n")
    if tree != expected_tree or actual != message:
        raise WrittenError("Git wrote an object that differs from the review; preserve it for inspection")


def _own_commit(root, base, tree, message):
    """The commit on base with this tree and this message, or None. Another writer can commit before it or after it."""
    for row in git(root, "rev-list", "--parents", base + "..HEAD").decode().splitlines():
        commit, *parents = row.split()
        if parents == [base]:
            _same_tree(root, commit, tree, message)
            return commit
    return None


def _hook_program(path, commands):
    path.write_text("#!/bin/sh\n" + "\n".join(commands) + "\n", encoding="utf-8")
    path.chmod(0o700)


def hook_text(name, root):
    """The Git hook NAME of a project. It runs the earlier hook of the project first. A fault of its own check stops no commit."""
    program, launcher = Path(__file__).resolve(), root / ".engineering-skills" / "run.py"
    command = [str(program)]
    if program.is_relative_to(root / ".engineering-skills" / "runtime") and launcher.is_file():
        command = [str(launcher), "harness/commit_service.py"]      # An update of the project changes the runtime folder.
    check, end = HOOKS[name]
    body = f"""earlier="${{0%/*}}/{name}.project"
if [ -x "$earlier" ]; then "$earlier" "$@" || exit $?; fi
{end}
python={shlex.quote(sys.executable)}
[ -x "$python" ] || python=python3
ENGINEERING_SKILLS_COMMIT_PID=$PPID "$python" -E -S -B {shlex.join(command)} {check}
code=$?
[ "$code" -eq {STOP} ] && exit 1
[ "$code" -eq 0 ] || echo "WARNING {name} hook: the check has a fault (exit code $code). The commit goes on without the check." >&2
exit 0
"""
    return f"#!/bin/sh\n{HOOK_MARK}{hashlib.sha256(body.encode()).hexdigest()}\n{body}"


def _owned_commit_hook(path):
    """True for a hook that this service wrote and nobody changed."""
    if path.is_symlink() or not path.is_file():
        return False
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() == EARLIER_HOOK:
        return True
    _, mark, body = (content.split(b"\n", 2) + [b"", b""])[:3]
    return mark == HOOK_MARK.encode() + hashlib.sha256(body).hexdigest().encode()


def _project_hook(path):
    """The hook of the project itself for a hook path, or None."""
    path = path.with_name(path.name + ".project") if _owned_commit_hook(path) else path
    return path if path.is_file() and os.access(path, os.X_OK) else None


def _hook_folder(root):
    """Return (the normal hook folder of the repository, the reason why the installer cannot use it or None)."""
    common, effective = (Path(line) for line in os.fsdecode(git(
        root, "rev-parse", "--path-format=absolute", "--git-common-dir", "--git-path", "hooks")).splitlines())
    folder = common / "hooks"
    if effective != folder:
        return folder, f"core.hooksPath names another hook folder: {effective}"
    if folder.is_symlink() or folder.exists() and not folder.is_dir():
        return folder, "the hook folder is a link or a file"
    return folder, None


def install_commit_hook(root):
    """Install the hooks of HOOKS in one project. A hook that the project has stays, gets the name
    NAME.project and runs first. When one hook cannot be combined, nothing changes. Return the status and the reasons."""
    root = repo_root(root)
    folder, reason = _hook_folder(root)
    reasons, texts = [reason] if reason else [], {name: hook_text(name, root) for name in HOOKS}
    with lock(root):
        present = {name: folder / name for name in HOOKS if os.path.lexists(folder / name)}
        for name, hook in {} if reason else present.items():
            if _owned_commit_hook(hook):
                continue
            if not hook.is_file():
                reasons.append(f"{hook} is no file")
            elif b"\n" + HOOK_MARK.encode() in hook.read_bytes()[:200]:
                reasons.append(f"{hook} is a changed copy of the installed hook")
            elif os.path.lexists(folder / (name + ".project")):
                reasons.append(f"{hook} and {name}.project both exist")
        if reasons:
            return dict(status="NOT_INSTALLED", warnings=reasons)
        changed = [name for name in HOOKS if name not in present or not os.access(present[name], os.X_OK)
                   or present[name].read_bytes() != texts[name].encode()]
        folder.mkdir(exist_ok=True)
        moved = []
        try:
            with tempfile.TemporaryDirectory(prefix="engineering-skills-hook-", dir=folder) as work:
                for name in changed:
                    incoming = Path(work) / name
                    incoming.write_text(texts[name], encoding="utf-8")
                    incoming.chmod(0o755)
                for name in changed:
                    if name in present and not _owned_commit_hook(present[name]):
                        os.rename(folder / name, folder / (name + ".project"))
                        moved.append(name)
                    os.replace(Path(work) / name, folder / name)
        except OSError:
            for name in moved:
                os.replace(folder / (name + ".project"), folder / name)
            raise
    return dict(status="INSTALLED" if changed else "UNCHANGED", warnings=[])


def remove_commit_hook(root):
    """Remove the installed hooks and give each earlier hook of the project its name again."""
    root = repo_root(root)
    folder, reason = _hook_folder(root)
    removed = []
    with lock(root):
        for name in () if reason else HOOKS:
            hook, earlier = folder / name, folder / (name + ".project")
            if not _owned_commit_hook(hook):
                continue
            os.replace(earlier, hook) if os.path.lexists(earlier) else hook.unlink()
            removed.append(name)
    return dict(status="REMOVED" if removed else "UNCHANGED", warnings=[reason] if reason else [])


def _hook_base(root):
    """The commit under the new commit, or the empty tree in a repository without a commit."""
    head = git(root, "rev-parse", "--verify", "-q", "HEAD", missing_ok=True).decode().strip()
    return head or git(root, "hash-object", "-t", "tree", "--stdin", data=b"").decode().strip()


def _commit_process(field):
    """A field of the git commit that runs this hook. An empty text without the program ps."""
    try:
        return subprocess.run(["ps", "-ww", "-o", field + "=", "-p", os.environ.get("ENGINEERING_SKILLS_COMMIT_PID", "")],
                              capture_output=True, text=True).stdout
    except OSError:
        return ""


def _commit_options():
    """The command line of the git commit that runs this hook, with the text of a Git alias."""
    line = _commit_process("args")
    if " commit" not in line:
        for word in line.split()[1:]:
            line += " " + git(Path.cwd(), "config", "--get", "alias." + word, missing_ok=True).decode() if re.fullmatch(r"[\w-]+", word) else ""
    return line


def _amends(root, message):
    """True when this commit replaces HEAD."""
    line, option = _commit_options(), r"\s--am[end]*(?=\s|$)"
    given = len(re.findall(option, line))
    if line and given != len(re.findall(option, message)):
        return given > 0
    if line and not given:
        return False
    # The command line can hold the text of the message, and a message can name the option. An amended commit keeps the date of its author.
    return os.environ.get("GIT_AUTHOR_DATE") == "@" + git(root, "log", "-1", "--format=%ad", "--date=raw", missing_ok=True).decode().strip()


def _left_out_file(root):
    folder = Path(os.fsdecode(git(root, "rev-parse", "--absolute-git-dir")).strip())
    return folder / (_LEFT_OUT + os.environ.get("ENGINEERING_SKILLS_COMMIT_PID", ""))


def _left_out(root):
    """Map each file that the pre-commit hook of this commit took out to the object ID of its version."""
    place = _left_out_file(root)
    if not place.is_file():
        return {}
    started, left = json.loads(place.read_text(encoding="utf-8"))
    return left if started == _commit_process("lstart") else {}         # An earlier process can have the same number.


def check_staged_hook():
    """The pre-commit hook: take each new ignored file and each agent change of a part HUMAN out of the commit."""
    root = Path.cwd()           # Git starts a hook in the top folder of the worktree.
    base = _hook_base(root)
    rows, ignored, _ = take_out_ignored(root, base)
    show_warnings(ignored)
    rows, human, left = take_out_human(root, base, rows)
    show_warnings(human)
    if (ignored or left) and not rows and not git(root, "rev-parse", "--verify", "-q", "MERGE_HEAD", missing_ok=True):
        # Git makes an empty commit here. Only these options ask for a commit without a file.
        if not re.search(r"\s--(?:am[end]*|allow-empty)(?:\s|$)", _commit_options()):
            reason = _reason_without_file(ignored, human) if left else ".gitignore names each staged file"
            raise HookStop(reason[0].upper() + reason[1:] + ", so no file is left for the commit.")
    if left:
        place = _left_out_file(root)
        for earlier in place.parent.glob(_LEFT_OUT + "*"):      # A commit that stopped after this hook leaves its file.
            if earlier.stat().st_mtime < time.time() - 86400:
                earlier.unlink(missing_ok=True)
        place.write_text(json.dumps([_commit_process("lstart"), left]), encoding="utf-8")


def check_commit_hook():
    """The post-commit hook: warn about the files, the lines and the message of the finished commit. Git holds no lock now."""
    root = Path.cwd()
    # After "git commit -- FILE", the index of the repository still holds the version that stays out of the commit.
    left = _left_out(root)
    _left_out_file(root).unlink(missing_ok=True)
    if names := [name for name, staged in _staged_ids(root, list(left)).items() if staged == left[name]] if left else []:
        _restore(root, dict.fromkeys(names, "HEAD"))
    parents = git(root, "rev-list", "--parents", "-1", "HEAD").decode().split()[1:]
    base = parents[0] if parents else git(root, "hash-object", "-t", "tree", "--stdin", data=b"").decode().strip()
    rows = staged_rows(root, base, commit="HEAD")
    show_warnings(staged_warnings(root, base, rows, ignored_files(root, [name for status, name in rows if status != "D"]),
                                  commit="HEAD", merged=parents[1:]))
    text = git(root, "log", "-1", "--no-show-signature", "--encoding=UTF-8", "--format=%B").decode("utf-8", "replace")
    # Git writes the list of the conflicts of a merge as comment lines.
    value = "\n".join(line for line in text.split("\n") if not line.startswith("#")).strip("\n")
    # A commit without a file can be a new message for an earlier commit, so its subject names no checkpoint here.
    show_warnings(message_warnings(value, root=root) if rows else
                  [dict(file="commit message", reason=reason) for reason in form_findings(value, root=root)])


def _comment_sign(root, message):
    """The comment sign of a message from an editor. Without an editor, Git keeps each line, and the result is None."""
    if os.environ.get("GIT_EDITOR") == ":":
        return None
    sign = ""
    for key in ("core.commentString", "core.commentChar"):
        sign = sign or git(root, "config", "--get", key, missing_ok=True).decode().rstrip("\n")
    if sign == "auto":
        last = message.rstrip().rpartition("\n")[2]
        sign = last[:1] if last[:1] in tuple("#;@!$%^&|:") else ""
    return sign or "#"


def _unchanged_template(root, message, comment):
    """True when a person closes the editor without a change of the template. Git then stops the commit."""
    path = os.fsdecode(git(root, "config", "--path", "--get", "commit.template", missing_ok=True)).rstrip("\n")
    given = re.findall(r"\s(?:-t|--template)[ =]?(\S+)", _commit_options())
    for template in (given or [path] if comment else []):
        def text(value):
            return [row.rstrip() for row in value.split("\n") if row.strip() and not row.startswith(comment)]
        place = root / template
        if template and place.is_file() and text(place.read_text(encoding="utf-8", errors="surrogateescape")) == text(message):
            return True
    return False


def check_hook(root, message_file):
    """The commit-msg hook: write the lines about the parts HUMAN and SHARED into the message."""
    root = Path(root or Path.cwd()).resolve()
    base = _hook_base(root)
    message = message_file.read_bytes().decode("utf-8", "surrogateescape")
    amended = _amends(root, message)
    parent, earlier = None, message
    if amended:
        parent = (git(root, "rev-parse", "--verify", "-q", "HEAD^", missing_ok=True).decode().strip()
                  or git(root, "hash-object", "-t", "tree", "--stdin", data=b"").decode().strip())
        earlier = git(root, "log", "-1", "--no-show-signature", "--encoding=UTF-8", "--format=%B").decode("utf-8", "surrogateescape")
    lines, warnings = part_lines(root, base, left=_left_out(root), parent=parent, earlier=earlier)
    show_warnings(warnings)
    comment = _comment_sign(root, message)
    if _unchanged_template(root, message, comment):
        return
    changed = add_lines(message, lines, amended=amended, comment=comment)
    if changed != message:
        message_file.write_bytes(changed.encode("utf-8", "surrogateescape"))


def _guarded_hooks(root, folder, candidate, value):
    """Run existing hooks at their own paths, then check the final Git input."""
    original = Path(os.fsdecode(git(root, "rev-parse", "--path-format=absolute", "--git-path", "hooks")).strip())
    approved = folder / "approved.json"
    approved.write_text(json.dumps({"review": asdict(candidate), "message_digest": hashlib.sha256(value.encode()).hexdigest()}),
                        encoding="utf-8")
    hooks = folder / "hooks"
    hooks.mkdir(mode=0o700)
    if original.is_dir():
        for path in original.iterdir():
            if path.name != "commit-msg" and path.suffix != ".project" and (program := _project_hook(path)):
                _hook_program(hooks / path.name, [f'exec {shlex.quote(str(program))} "$@"'])
    message_hook = _project_hook(original / "commit-msg")
    invoke = shlex.join([sys.executable, "-B", str(Path(__file__).resolve()), "check-final", "--repo", str(root),
                         "--approved-file", str(approved)])
    commands = []
    if message_hook:
        commands.append(f'{shlex.quote(str(message_hook))} "$@" || exit $?')
    commands.append(f'exec {invoke} --message-file "$1"')
    _hook_program(hooks / "commit-msg", commands)
    return hooks


def _check_final(root, approved_file, message_file):
    given = json.loads(approved_file.read_text(encoding="utf-8"))
    review = given["review"]
    approved = Review(review["base"], review["staged_digest"], tuple(review["paths"]))
    current = review_index(root, allowed=approved.paths, allow_empty=not approved.paths)
    message = message_file.read_text(encoding="utf-8").rstrip("\n")
    if current != approved or hashlib.sha256(message.encode()).hexdigest() != given["message_digest"]:
        raise Refused("a Git hook or another writer changed the approved commit candidate")


def _commit_staged(root, candidate, value, *, env=None):
    for marker in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD"):
        if git(root, "rev-parse", "--verify", "-q", marker, missing_ok=True):
            raise Refused("an integration is in progress; review its final candidate separately")
    current = review_index(root, allowed=candidate.paths, env=env, allow_empty=not candidate.paths)
    if current != candidate:
        raise Refused("HEAD or staged candidate changed since review")
    tree = git(root, "write-tree", env=env).decode().strip()
    if review_index(root, allowed=candidate.paths, env=env, allow_empty=not candidate.paths) != candidate:
        raise Refused("HEAD or staged candidate changed before commit")
    flags = ["--allow-empty"] if not candidate.paths else []
    try:
        with tempfile.TemporaryDirectory() as folder:
            hooks = _guarded_hooks(root, Path(folder), candidate, value)
            git(root, "-c", f"core.hooksPath={hooks}", "-c", "i18n.commitEncoding=UTF-8",
                "commit", "--cleanup=verbatim", *flags, "-F", "-",
                data=(value + "\n").encode(), env=identity(env))
    except Refused:
        try:
            written = _own_commit(root, candidate.base, tree, value)
        except WrittenError:        # The commit of another writer.
            written = None
        if written:
            raise WrittenError("Git advanced HEAD during a failed commit; preserve it for inspection") from None
        raise
    head = _own_commit(root, candidate.base, tree, value)
    if head is None:
        raise WrittenError("Git wrote an unexpected parent; preserve it for inspection")
    return head


def _reason_without_file(ignored, human):
    """The reason why no file is left for a commit, from the warnings about the files that stay out."""
    names = [", ".join(row["file"] for row in rows) for rows in (ignored, human)]
    if not human:
        return ".gitignore names each file of the commit: " + names[0]
    return (f".gitignore names {names[0]}, and " if ignored else "") + "an agent changed the part HUMAN of " + names[1]


def _no_file(ignored, human=()):
    return Refused("no commit: " + _reason_without_file(ignored, human))


def commit_staged(root, candidate, message, *, public_ids=(), warn=show_warnings):
    """Commit the reviewed index. A new file that .gitignore names leaves the index and stays on the disk. warn gets the rows
    of all warnings."""
    root = repo_root(root)
    value = message_text(message)
    with lock(root):
        if review_index(root, allowed=candidate.paths, allow_empty=not candidate.paths) != candidate:
            raise Refused("HEAD or staged candidate changed since review")
        rows, warnings, ignored = take_out_ignored(root, candidate.base)
        rows, human, left = take_out_human(root, candidate.base, rows)
        if warnings or human:
            warn(warnings + human)
            if not rows:
                raise _no_file(warnings, human)
            candidate = review_index(root, allowed=[name for _, name in rows])
        lines, changes = part_lines(root, candidate.base, left=left)
        warn(staged_warnings(root, candidate.base, rows, ignored) + changes
             + message_warnings(value, root=root, public_ids=public_ids, checkpoint=not candidate.paths))
        return _commit_staged(root, candidate, add_lines(value, lines))


def commit_paths(root, paths, message, *, warn=show_warnings):
    """Review supplied working paths in a separate index before writing. A new file that .gitignore names stays out of the
    commit and on the disk. warn gets the rows of all warnings."""
    root = repo_root(root)
    value = message_text(message)
    chosen = sorted({path_name(path) for path in paths})
    if not chosen:
        raise Refused("supply the approved files")
    said = []

    def warn_once(rows):
        rows = [row for row in rows if row not in said]
        said.extend(rows)
        warn(rows)

    with lock(root):
        for attempt in range(5):
            base = git(root, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
            try:
                return _commit_paths(root, base, chosen, value, warn_once)
            except Refused:
                # Another writer moved HEAD, and this commit is not written. The work starts again on the new HEAD.
                if attempt == 4 or git(root, "rev-parse", "HEAD").decode().strip() == base:
                    raise


def _commit_paths(root, base, chosen, value, warn):
    with tempfile.TemporaryDirectory() as folder:
        out = left_out(root, chosen, base)
        if out:
            warnings = [_left_out_warning(root, name, source) for name, source in out.items()]
            warn(warnings)
            chosen = [name for name in chosen if name not in out]
            if not chosen:
                raise _no_file(warnings)
        index = {"GIT_INDEX_FILE": str(Path(folder) / "index")}
        query = ["--literal-pathspecs", "ls-files", "--stage", "-z", "--", *chosen]
        before = git(root, *query)
        if git(root, "--literal-pathspecs", "diff", "--cached", "--name-only", "-z", "--", *chosen):
            raise Refused("approved paths already have staged edits")
        git(root, "read-tree", base, env=index)
        git(root, "--literal-pathspecs", "add", "-A", "--", *chosen, env=index)
        candidate = review_index(root, allowed=chosen, base=base, env=index)
        rows, _, ignored = take_out_ignored(root, base, env=index)
        rows, human, left = take_out_human(root, base, rows, env=index)
        lines, changes = part_lines(root, base, env=index, left=left)
        warn([dict(file=name, reason="this file has no change, so the commit does not hold it")
              for name in chosen if name not in candidate.paths] + human
             + staged_warnings(root, base, rows, ignored, env=index) + changes + message_warnings(value, root=root))
        if human:
            if not rows:
                raise _no_file([_left_out_warning(root, name, source) for name, source in out.items()], human)
            candidate = review_index(root, allowed=[name for _, name in rows], base=base, env=index)
        head = _commit_staged(root, candidate, add_lines(value, lines), env=index)
        if git(root, *query) != before:
            raise WrittenError("Git wrote the commit and the original index changed; preserve it for inspection")
        try:
            change_index(root, "--literal-pathspecs", "reset", "-q", head, "--", *chosen)
        except Refused:
            raise WrittenError("Git wrote the commit but the selected index entries could not refresh") from None
        return head


def commit_branch(root, *, base, branch, allowed, message, env, legacy_message=None, legacy_messages=(), warn=show_warnings):
    """Write an independently staged export branch without altering the working checkout. It leaves this computer, so a
    private file, line or message stops it. warn gets the rows of the warnings."""
    root = repo_root(root)
    value = _check_what(validate_message(message, root=root))
    ref = f"refs/heads/{branch}"
    git(root, "check-ref-format", ref)
    with lock(root):
        candidate = review_index(root, allowed=allowed, base=base, env=env, strict=True)
        warn([dict(file=name, reason="an agent changed the part HUMAN. The export holds the change.")
              for name in human_changes(root, candidate.base, env)])
        tree = git(root, "write-tree", env=env).decode().strip()
        present = git(root, "rev-parse", "--verify", "-q", ref, missing_ok=True).decode().strip()
        if present:
            if git(root, "rev-parse", "--verify", "-q", present + "^", missing_ok=True).decode().strip() != candidate.base:
                raise Refused("branch exists with another base")
            messages = [value, *legacy_messages, *([legacy_message] if legacy_message is not None else [])]
            for previous in messages:
                try:
                    _same_tree(root, present, tree, previous.rstrip("\n"))
                except WrittenError:
                    continue
                return present
            raise Refused("branch exists with another candidate")
        if review_index(root, allowed=allowed, base=base, env=env, strict=True) != candidate:
            raise Refused("branch candidate changed since review")
        commit = git(root, "-c", "i18n.commitEncoding=UTF-8", "commit-tree", tree, "-p", candidate.base,
                     data=(value + "\n").encode(),
                     env=identity(env)).decode().strip()
        _same_tree(root, commit, tree, value)
        git(root, "update-ref", ref, commit, "0" * len(commit))
        return commit


def create_tag(root, name, target, *, message=None, actor=None, warn=show_warnings):
    root = repo_root(root)
    git(root, "check-ref-format", f"refs/tags/{name}")
    value = None if message is None else message_text(message)
    reason = private_reason(name, root, message=True)
    warn(([dict(file="tag name", reason=reason)] if reason else [])
         + ([] if value is None else [dict(row, file="tag message") for row in message_warnings(value, root=root, tag=True)]))
    target = git(root, "rev-parse", "--verify", target + "^{commit}").decode().strip()
    with lock(root):
        if message is None:
            git(root, "tag", "--no-sign", "--", name, target, env=identity())
        else:
            git(root, "tag", "--no-sign", "--cleanup=verbatim", "-a", "-F", "-", "--", name, target,
                data=(value + "\n").encode(), env={**identity(), **(actor or {})})


def _run_hook(check, *args):
    """Run the check of a hook. Only HookStop stops the commit; a fault of the check is a warning."""
    try:
        check(*args)
    except HookStop as stop:
        print(f"NO COMMIT. {stop}", file=sys.stderr)
        raise SystemExit(STOP) from None
    except Exception as error:
        print(f"WARNING commit hook: the check has a fault ({type(error).__name__}: {error}). "
              "The commit goes on without the rest of the check.", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("verb", choices=["compose", "review", "commit", "check-message", "check-final", "check-staged", "check-hook",
                                         "check-commit", "install-hook", "remove-hook"])
    parser.add_argument("--repo", type=Path)
    parser.add_argument("--path", action="append", default=[])
    parser.add_argument("--allow-empty", action="store_true")
    parser.add_argument("--message-file", type=Path)
    parser.add_argument("--approved-file", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--expect-head")
    parser.add_argument("--expect-index")
    parser.add_argument("--public-id", action="append", default=[])
    parser.add_argument("--type")
    parser.add_argument("--scope")
    parser.add_argument("--what")
    parser.add_argument("--cause", default="")
    parser.add_argument("--effect", default="")
    parser.add_argument("--verification", default="")
    parser.add_argument("--checkpoint", action="store_true")
    parser.add_argument("--breaking", action="store_true")
    args = parser.parse_args()
    if args.verb == "check-staged":
        return _run_hook(check_staged_hook)
    if args.verb == "check-commit":
        return _run_hook(check_commit_hook)
    if args.verb == "check-hook":
        if args.message_file is None:
            parser.error("--message-file is required")
        return _run_hook(check_hook, args.repo, args.message_file)
    args.repo = args.repo or Path.cwd()
    try:
        if args.verb == "compose":
            if args.type is None or args.what is None:
                parser.error("--type and --what are required to compose a message")
            draft = public_message(args.type, args.scope, args.what, cause=args.cause, effect=args.effect,
                                   verification=args.verification, breaking=args.breaking)
            show_warnings(message_warnings(draft, root=repo_root(args.repo), public_ids=args.public_id, checkpoint=args.checkpoint))
            print(draft)
        elif args.verb == "check-final":
            if args.message_file is None or args.approved_file is None:
                parser.error("--message-file and --approved-file are required")
            _check_final(args.repo, args.approved_file, args.message_file)
        elif args.verb == "install-hook":
            result = install_commit_hook(args.repo)
            show_warnings([dict(file="commit hook", reason=reason) for reason in result["warnings"]])
            print(json.dumps(result))
        elif args.verb == "remove-hook":
            print(json.dumps(remove_commit_hook(args.repo)))
        elif args.verb == "check-message":
            if args.message_file is None:
                parser.error("--message-file is required")
            found = message_warnings(message_text(args.message_file.read_text()), root=repo_root(args.repo),
                                     public_ids=args.public_id, checkpoint=args.checkpoint)
            show_warnings(found)
            print(json.dumps({"result": "FAIL" if found else "PASS", "warnings": [row["reason"] for row in found]}))
        else:
            candidate = review_index(args.repo, allowed=args.path, allow_empty=args.allow_empty)
            if args.verb == "review":
                root = repo_root(args.repo)
                ignored = ignored_files(root, candidate.paths)
                out = left_out(root, candidate.paths, candidate.base, ignored=ignored)
                human = human_changes(root, candidate.base)
                rows = [row for row in staged_rows(root, candidate.base) if row[1] not in out and row[1] not in human]
                changes = part_lines(root, candidate.base, without=human)[1]
                show_warnings([dict(file=name, reason=f"{source} names it. The commit leaves it out.") for name, source in out.items()]
                              + [dict(file=name, reason="an agent changed the part HUMAN. The commit leaves the file out.") for name in human]
                              + staged_warnings(root, candidate.base, rows, ignored) + changes)
                print(json.dumps(asdict(candidate)))
                return
            if (candidate.base, candidate.staged_digest) != (args.expect_head, args.expect_index):
                raise Refused("the supplied review does not match HEAD and the exact index")
            if args.message_file is None:
                parser.error("--message-file is required")
            revision = commit_staged(args.repo, candidate, args.message_file.read_text(), public_ids=args.public_id)
            print(json.dumps({"commit": revision}))
    except UnicodeError:
        print("Git message or staged metadata is not valid UTF-8", file=sys.stderr)
        raise SystemExit(2) from None
    except (OSError, Refused, WrittenError) as error:
        print(str(error) if not isinstance(error, OSError) else "cannot read or write Git candidate", file=sys.stderr)
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()
