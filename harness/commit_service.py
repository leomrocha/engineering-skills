"""Shared local Git commit review and write service."""

import argparse
from dataclasses import asdict, dataclass
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import secrets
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
# Each hook: the check of this program, and a shell line that ends the hook when the check has nothing to do. Another writer
# can stage a file or commit while a hook before the commit runs, so these hooks start Python only when it is necessary.
HOOKS = {
    "pre-commit": ("check-staged", """\
new=$(git diff --cached --no-ext-diff --no-renames --diff-filter=A --name-only) && [ -z "$new" ] && exit 0
ignored=$(git ls-files --cached --ignored --exclude-per-directory=.gitignore) && [ -z "$ignored" ] && exit 0"""),
    "commit-msg": ('check-hook --message-file "$1"', "git diff --cached --quiet --no-ext-diff -- README.md && exit 0"),
    # A rebase writes earlier commits again.
    "post-commit": ("check-commit", 'rebase=$(git rev-parse --git-path rebase-merge) && [ -d "$rebase" ] && exit 0'),
}
HOOK_MARK = "# engineering-skills commit hook "
# The digest of the hook that an earlier version installed. The installer replaces it.
EARLIER_HOOK = "cd71c2e58df05c2df9ea00401dca806017bccd23d6f9cb26f068524243487312"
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


class ReadmeOwnerRequired(Refused):
    """A protected README edit requires confirmation at the ordinary operator terminal."""

    def __init__(self, reason, pair):
        super().__init__(reason)
        self.pair = pair


class HookStop(Exception):
    """The commit must not go on: no file is left for it, or the owner did not confirm a protected README edit."""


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


def warning_text(row):
    """One line for a warning: name, lines when they exist, reason."""
    name = "".join(c if c.isprintable() else ascii(c)[1:-1] for c in row["file"])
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


def take_out_ignored(root, base, env=None):
    """Take each new staged file that a .gitignore names out of the index of the commit. Return (the status and the name
    of each file that stays, warnings, the .gitignore of each ignored file that stays)."""
    rows = staged_rows(root, base, env)
    ignored = ignored_files(root, [name for status, name in rows if status != "D"], env)
    out = left_out(root, [name for status, name in rows if status == "A"], base, env, ignored)
    if not out:
        return rows, [], ignored
    # The object ID of a staged content that the disk does not hold: without it, nobody finds this content again.
    changed = git(root, "diff", "--no-ext-diff", "--no-renames", "--no-abbrev", "--raw", "-z", env=env).split(b"\0")
    blobs = {os.fsdecode(name): row.split()[2].decode() for row, name in zip(*[iter(changed)] * 2)}
    try:
        change_index(root, "update-index", "--force-remove", "-z", "--stdin", env=env,
                     data=b"".join(os.fsencode(name) + b"\0" for name in out))
    except Refused:
        return rows, [dict(file=name, reason=f"{source} names it, and Git could not take it out of the index. The file stays "
                           "in the commit.") for name, source in out.items()], {}
    index = (env or os.environ).get("GIT_INDEX_FILE", "")
    # "git commit -- FILE" commits a second index, and the index of the repository keeps the file.
    second = Path(index).name.startswith("next-index-")
    return ([row for row in rows if row[1] not in out],
            [_left_out_warning(root, name, source, blob=blobs.get(name, ""), staged=second) for name, source in out.items()],
            {name: source for name, source in ignored.items() if name not in out})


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


def readme_approval(root, base, paths, *, env=None, owner_readme=None):
    """Return the digest of the owner approval of a protected README edit, or an empty text without such an edit."""
    options = ["diff", "--cached", "--no-ext-diff", "--no-textconv", "--no-renames"]
    approval_digest = ""
    if "README.md" in paths:
        package_paths = git(root, "ls-tree", "--name-only", base, "--", "engineering-package.json", env=env)
        if package_paths:
            try:
                package = json.loads(git(root, "show", base + ":engineering-package.json", env=env))
            except (ValueError, UnicodeError) as error:
                raise Refused("cannot determine the README ownership contract") from error
            if not isinstance(package, dict):
                raise Refused("cannot determine the README ownership contract")
            if package.get("id") == "engineering-skills":
                if __package__:
                    from . import release_checks
                else:
                    import release_checks
                if git(root, *options, "--summary", base, "--", "README.md", env=env):
                    raise Refused("the owner protects README file identity and mode")
                original = git(root, "show", base + ":README.md", env=env)
                staged = git(root, "show", ":README.md", env=env)
                if owner_readme is not None:
                    try:
                        approval_digest = release_checks.check_owner_readme(original, staged, owner_readme)
                    except ValueError as error:
                        raise Refused(str(error)) from error
                else:
                    try:
                        approval, approval_digest = release_checks.readme_policy(root)
                        release_checks.check_readme(original, staged, approval)
                    except ValueError as error:
                        pair = (hashlib.sha256(original).hexdigest(), hashlib.sha256(staged).hexdigest())
                        raise ReadmeOwnerRequired(str(error), pair) from error
    return approval_digest


def review_index(root, *, allowed, base="HEAD", env=None, allow_empty=False, owner_readme=None, strict=False):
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
    approval_digest = readme_approval(root, base, paths, env=env, owner_readme=owner_readme)
    return Review(base, hashlib.sha256(entries + approval_digest.encode("ascii")).hexdigest(), paths)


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


def _confirm_readme_owner(challenge):
    try:
        with open("/dev/tty", "r", encoding="utf-8") as terminal_in, \
                open("/dev/tty", "w", encoding="utf-8") as terminal_out:
            print("A protected README edit requires the owner. Review the exact staged README first.", file=terminal_out)
            print(f"Type {challenge} to approve this staged commit: ", end="", file=terminal_out, flush=True)
            if terminal_in.readline().strip() != challenge:
                raise Refused("protected README owner confirmation did not match")
    except OSError:
        raise Refused("protected README owner confirmation needs an interactive local terminal") from None


def _hook_base(root):
    """The commit under the new commit, or the empty tree in a repository without a commit."""
    head = git(root, "rev-parse", "--verify", "-q", "HEAD", missing_ok=True).decode().strip()
    return head or git(root, "hash-object", "-t", "tree", "--stdin", data=b"").decode().strip()


def _commit_options():
    """The command line of the git commit that runs this hook. An empty text without the program ps."""
    try:
        return subprocess.run(["ps", "-ww", "-o", "args=", "-p", os.environ.get("ENGINEERING_SKILLS_COMMIT_PID", "")],
                              capture_output=True, text=True).stdout
    except OSError:
        return ""


def check_staged_hook():
    """The pre-commit hook: take each new ignored file out of the commit."""
    root = Path.cwd()           # Git starts a hook in the top folder of the worktree.
    base = _hook_base(root)
    rows, warnings, _ = take_out_ignored(root, base)
    show_warnings(warnings)
    if warnings and not rows and not git(root, "rev-parse", "--verify", "-q", "MERGE_HEAD", missing_ok=True):
        # Git makes an empty commit here. Only these options ask for a commit without a file.
        if not re.search(r"\s--(?:am[end]*|allow-empty)(?:\s|$)", _commit_options()):
            raise HookStop(".gitignore names each staged file, so no file is left for the commit.")


def check_commit_hook():
    """The post-commit hook: warn about the files, the lines and the message of the finished commit. Git holds no lock now."""
    root = Path.cwd()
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


def check_hook(root, message_file):
    """The commit-msg hook: a protected README edit needs the local decision of the owner."""
    root = Path(root or Path.cwd()).resolve()
    base = _hook_base(root)
    message = message_file.read_bytes()
    raw_paths = git(root, "diff", "--cached", "--no-ext-diff", "--no-textconv", "--no-renames", "--name-only", "-z", base, "--")
    paths = [os.fsdecode(name) for name in raw_paths.split(b"\0") if name]
    if "README.md" not in paths:
        return
    for commit in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REBASE_HEAD"):
        # A pull or a merge brings the text that the integrated commit already holds. Nobody edits it here.
        if (git(root, "rev-parse", "--verify", "-q", commit, missing_ok=True)
                and not git(root, "diff", "--cached", "--no-ext-diff", "--no-renames", "--name-only", commit, "--", "README.md")):
            return
    entries = git(root, "ls-files", "--stage", "-z")
    try:
        readme_approval(root, base, paths)
    except ReadmeOwnerRequired as required:
        proof = hashlib.sha256(entries + base.encode() + message + str(required.pair).encode()).hexdigest()
        try:
            _confirm_readme_owner("approve " + proof[:16] + "-" + secrets.token_hex(4))
        except Refused as error:
            raise HookStop(f"README.md is in this commit: {error}. A commit without README.md needs no confirmation.") from error
        # The confirmation covers exactly the content that the owner read.
        if (git(root, "rev-parse", "HEAD").decode().strip() != base or git(root, "ls-files", "--stage", "-z") != entries
                or message_file.read_bytes() != message):
            raise HookStop("the staged files or the message changed during the confirmation of the owner") from None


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


def _no_file(warnings):
    return Refused("no commit: .gitignore names each file of the commit: " + ", ".join(row["file"] for row in warnings))


def commit_staged(root, candidate, message, *, public_ids=(), warn=show_warnings):
    """Commit the reviewed index. A new file that .gitignore names leaves the index and stays on the disk. warn gets the rows
    of all warnings."""
    root = repo_root(root)
    value = message_text(message)
    with lock(root):
        if review_index(root, allowed=candidate.paths, allow_empty=not candidate.paths) != candidate:
            raise Refused("HEAD or staged candidate changed since review")
        rows, warnings, ignored = take_out_ignored(root, candidate.base)
        if warnings:
            warn(warnings)
            if not rows:
                raise _no_file(warnings)
            candidate = review_index(root, allowed=[name for _, name in rows])
        warn(staged_warnings(root, candidate.base, rows, ignored)
             + message_warnings(value, root=root, public_ids=public_ids, checkpoint=not candidate.paths))
        return _commit_staged(root, candidate, value)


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
        warn([dict(file=name, reason="this file has no change, so the commit does not hold it")
              for name in chosen if name not in candidate.paths]
             + staged_warnings(root, base, rows, ignored, env=index) + message_warnings(value, root=root))
        head = _commit_staged(root, candidate, value, env=index)
        if git(root, *query) != before:
            raise WrittenError("Git wrote the commit and the original index changed; preserve it for inspection")
        try:
            change_index(root, "--literal-pathspecs", "reset", "-q", head, "--", *chosen)
        except Refused:
            raise WrittenError("Git wrote the commit but the selected index entries could not refresh") from None
        return head


def commit_branch(root, *, base, branch, allowed, message, env, legacy_message=None, legacy_messages=()):
    """Write an independently staged export branch without altering the working checkout. It leaves this computer, so a
    private file, line or message stops it."""
    root = repo_root(root)
    value = _check_what(validate_message(message, root=root))
    ref = f"refs/heads/{branch}"
    git(root, "check-ref-format", ref)
    with lock(root):
        candidate = review_index(root, allowed=allowed, base=base, env=env, strict=True)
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
                rows = [row for row in staged_rows(root, candidate.base) if row[1] not in out]
                show_warnings([dict(file=name, reason=f"{source} names it. The commit leaves it out.") for name, source in out.items()]
                              + staged_warnings(root, candidate.base, rows, ignored))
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
