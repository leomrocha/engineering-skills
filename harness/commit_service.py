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
_HOOK = (b'#!/bin/sh\nset -eu\nroot=$(git rev-parse --show-toplevel)\n'
         b'git -C "$root" ls-files --error-unmatch -- harness/commit_service.py >/dev/null 2>&1 || exit 2\n'
         b'if ! git -C "$root" diff --quiet --no-ext-diff HEAD -- harness/commit_service.py harness/release_checks.py; then\n'
         b'  printf "%s\\n" "Commit guard code differs from HEAD. Review it through the shared Git service." >&2\n'
         b'  exit 2\nfi\n'
         b'exec python3 -B "$root/harness/commit_service.py" check-hook --repo "$root" --message-file "$1"\n')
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


class WrittenError(RuntimeError):
    """Git advanced the current ref and requires inspection."""


def git(root, *args, data=None, env=None, missing_ok=False):
    result = subprocess.run(
        ["git", "-C", str(root), *args], input=data, capture_output=True,
        env={**os.environ, **(env or {})},
    )
    if result.returncode and not (missing_ok and result.returncode == 1):
        # Raw diagnostics can repeat unapproved metadata.
        raise Refused("Git refused " + args[0])
    return result.stdout


def repo_root(root):
    root = Path(root).resolve()
    found = Path(os.fsdecode(git(root, "rev-parse", "--show-toplevel")).strip()).resolve()
    if found != root:
        raise Refused("select the repository root")
    return root


def private(text, root=None, *, message=False):
    text = unquote(text.replace("\\", "/"))
    if PRIVATE.search(text) or SECRET.search(text):
        return True
    if message and (LOCAL.search(text) or TMP.search(text)):
        return True
    if root is None:
        return False
    return any(str(place) in text for place in (root, Path.home()) if len(place.parts) > 2) or any(
        (root / match.group().rstrip("./")).is_file() for match in TMP.finditer(text)
    )


def validate_message(message, *, root=None, public_ids=(), tag=False):
    if not isinstance(message, str):
        raise Refused("Git message must be text")
    value = message.rstrip("\n")
    lines = value.split("\n")
    if any(ord(c) < 32 and c != "\n" for c in value) or not lines[0].strip():
        raise Refused("invalid Git message text")
    if not tag and not SUBJECT.fullmatch(lines[0]):
        raise Refused("subject does not match the conventional commit format")
    if len(lines) > 1 and lines[1]:
        raise Refused("separate subject and body with a blank line")
    if private(value, root, message=True):
        raise Refused("Git message contains a private reference or value")
    if _AUTOMATED_CREDIT.search(value):
        raise Refused("Git message contains automated authorship attribution")
    if set(HASH.findall(value)) - set(public_ids):
        raise Refused("Git message contains an unclassified object ID or digest")
    return value



def _check_what(message, *, checkpoint=False):
    subject = message.splitlines()[0]
    command, summary = subject.split(": ", 1)
    before, _, scope = command.rstrip("!").partition("(")
    scope = scope.removesuffix(")")
    if scope and _GENERIC_SCOPE.fullmatch(scope):
        raise Refused("name the affected public component in the commit scope")
    if checkpoint:
        if before != "chore" or not scope or not summary.startswith("record ") or summary in {
            "record state", "record the state", "record current state", "record the current state",
        }:
            raise Refused("an empty checkpoint must name the existing component state it records")
    elif (_GENERIC_CHANGE.fullmatch(summary.rstrip("."))
          or re.fullmatch(r"(?:correct|restore|apply the selected change to) \S*[/.]\S+(?: and \d+ other files?)?",
                          summary.rstrip("."), flags=re.IGNORECASE)
          or summary.lower().startswith(("checkpoint ", "record checkpoint"))
          or not any(character.isspace() for character in summary)):
        raise Refused("name the concrete action and its affected component in the commit subject")
    return message


def public_message(kind, scope, summary, *, cause="", effect="", verification="", body="", breaking=False,
                   checkpoint=False, public_ids=()):
    """Format the concrete action and any independently supported public details."""
    if any(not isinstance(value, str) or "\n" in value for value in (kind, scope or "", summary)):
        raise Refused("commit type, scope and action must each fit one line")
    prefix = kind + (f"({scope})" if scope else "") + ("!" if breaking else "")
    details = "\n\n".join(text.strip() for text in (cause, effect, verification, body) if text.strip())
    value = validate_message(f"{prefix}: {summary}" + (f"\n\n{details}" if details else ""), public_ids=public_ids)
    return _check_what(value, checkpoint=checkpoint)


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
    return validate_message("\n\n".join(part.strip() for part in sections if part.strip()))


def path_name(path):
    item = PurePosixPath(path)
    if not item.parts or item.is_absolute() or path != item.as_posix() or ".." in item.parts or (
        item.parts[0] in {".git", "tmp", "_local", ".engineering-skills", ".codex", ".aws"}
    ) or path != ".env" and any(part in {".env", ".env.local"} for part in item.parts) or any(ord(c) < 32 for c in path):
        raise Refused("staged candidate names a private or invalid path")
    return path


@dataclass(frozen=True)
class Review:
    base: str
    staged_digest: str
    paths: tuple


def private_line(diff, root):
    """Return FILE:LINE of the first private line that a unified diff adds, or None."""
    name, number, old, new = "", 0, 0, 0
    for line in diff.split("\n"):       # A form feed inside a line ends no line of a diff.
        if old > 0 or new > 0:
            if line.startswith("+") and private(line[1:], root):
                return f"{name}:{number}"
            if not line.startswith("\\"):
                old -= not line.startswith("+")
                new -= not line.startswith("-")
                number += not line.startswith("-")
        elif hunk := re.match(r"@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line):
            old, number, new = int(hunk[1] or 1), int(hunk[2]), int(hunk[3] or 1)
        elif line.startswith("+++ "):
            name = line[4:].split("\t")[0].strip('"').removeprefix("b/")
    return None


def check_files(root, base, paths, env=None):
    """Refuse a staged file that an ignore rule names, and a new .env. The removal of such a file passes."""
    if ".env" in paths and not git(root, "ls-tree", "--name-only", base, "--", ".env", env=env):
        raise Refused("Git does not track .env in this repository, so it can hold private values")
    present = git(root, "diff", "--cached", "--no-ext-diff", "--no-renames", "--name-only", "--diff-filter=d", "-z", base, "--", env=env)
    # --no-index: Git tests the rules also for a file that the index holds. The rules of the repository count, not those of the user.
    ignored = git(root, "-c", "core.excludesFile=", "check-ignore", "--no-index", "-z", "--stdin", data=present, missing_ok=True) if present else b""
    if ignored:
        names = ", ".join(os.fsdecode(name) for name in ignored.split(b"\0") if name)
        raise Refused(f"an ignore rule of the repository names a staged file: {names}. Correct the rule, or leave the file out")


def review_index(root, *, allowed, base="HEAD", env=None, allow_empty=False, owner_readme=None):
    root = repo_root(root)
    base = git(root, "rev-parse", "--verify", base + "^{commit}", env=env).decode().strip()
    options = ["diff", "--cached", "--no-ext-diff", "--no-textconv", "--no-renames"]
    raw_paths = git(root, *options, "--name-only", "-z", base, "--", env=env)
    paths = tuple(sorted(path_name(os.fsdecode(value)) for value in raw_paths.split(b"\0") if value))
    if paths != tuple(sorted({path_name(name) for name in allowed})):
        raise Refused("staged paths differ from the approved paths")
    if not paths and not allow_empty:
        raise Refused("staged candidate is empty")
    check_files(root, base, paths, env)
    changes = git(root, *options, "--unified=0", "--text", base, "--", env=env)
    if place := private_line(changes.decode("utf-8", "replace"), root):
        # The place without the text: the message can reach a log.
        raise Refused(f"staged candidate contains a private reference or value: {place}")
    entries = git(root, "ls-files", "--stage", "-z", env=env)
    for row in entries.split(b"\0"):
        if row and row.partition(b"\t")[0].split()[-1] != b"0":
            raise Refused("staged candidate has unresolved paths")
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


def _hook_program(path, commands):
    path.write_text("#!/bin/sh\n" + "\n".join(commands) + "\n", encoding="utf-8")
    path.chmod(0o700)


def _owned_commit_hook(path):
    return (not path.is_symlink() and path.is_file() and path.stat().st_size == len(_HOOK)
            and path.read_bytes() == _HOOK and os.access(path, os.X_OK))


def install_commit_hook(root):
    """Install the project-local check without overwriting an existing or shared hook."""
    root = repo_root(root)
    expected = root / ".git" / "hooks"
    effective = Path(os.fsdecode(git(root, "rev-parse", "--path-format=absolute", "--git-path", "hooks")).strip())
    require_default = effective == expected and not expected.is_symlink() and expected.resolve() == expected
    if not require_default or not expected.is_dir():
        raise Refused("the current hook directory is custom, linked or unavailable; preserve it")
    hook = expected / "commit-msg"
    with lock(root):
        if _owned_commit_hook(hook):
            return "UNCHANGED"
        if hook.exists() or hook.is_symlink():
            raise Refused("an existing commit message hook is preserved; use the shared service check")
        with tempfile.TemporaryDirectory(prefix="engineering-skills-hook-", dir=expected) as work:
            incoming = Path(work) / "commit-msg"
            incoming.write_bytes(_HOOK)
            incoming.chmod(0o700)
            os.link(incoming, hook, follow_symlinks=False)
        if not _owned_commit_hook(hook):
            raise Refused("the installed commit message hook differs from its reviewed bytes")
    return "INSTALLED"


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


def check_hook(root, message_file):
    """Validate the normal Git candidate and stop for an exact, local owner decision when required."""
    root = repo_root(root)
    base = git(root, "rev-parse", "--verify", "-q", "HEAD", missing_ok=True).decode().strip()
    if not base:
        raise Refused("initialize an explicitly reviewed repository before enabling its project hook")
    entries = git(root, "ls-files", "--stage", "-z")
    raw_paths = git(root, "diff", "--cached", "--no-ext-diff", "--no-textconv", "--no-renames",
                    "--name-only", "-z", base, "--")
    paths = [os.fsdecode(name) for name in raw_paths.split(b"\0") if name]
    message = message_file.read_bytes()
    _check_what(validate_message(message.decode(), root=root), checkpoint=not paths)
    owner_readme = None
    try:
        reviewed = review_index(root, allowed=paths, base=base, allow_empty=not paths)
    except ReadmeOwnerRequired as required:
        proof = hashlib.sha256(entries + base.encode() + message + str(required.pair).encode()).hexdigest()
        _confirm_readme_owner("approve " + proof[:16] + "-" + secrets.token_hex(4))
        owner_readme = required.pair
        reviewed = review_index(root, allowed=paths, base=base, owner_readme=owner_readme)
    if (git(root, "rev-parse", "HEAD").decode().strip() != base
            or git(root, "ls-files", "--stage", "-z") != entries
            or message_file.read_bytes() != message
            or review_index(root, allowed=paths, base=base, allow_empty=not paths, owner_readme=owner_readme) != reviewed):
        raise Refused("the final candidate changed during hook review; review the new staged candidate")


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
            if path.name != "commit-msg" and path.is_file() and os.access(path, os.X_OK):
                _hook_program(hooks / path.name, [f'exec {shlex.quote(str(path))} "$@"'])
    message_hook = original / "commit-msg"
    invoke = shlex.join([sys.executable, "-B", str(Path(__file__).resolve()), "check-final", "--repo", str(root),
                         "--approved-file", str(approved)])
    commands = []
    if message_hook.is_file() and os.access(message_hook, os.X_OK) and not _owned_commit_hook(message_hook):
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
        if git(root, "rev-parse", "HEAD").decode().strip() != candidate.base:
            raise WrittenError("Git advanced HEAD during a failed commit; preserve it for inspection") from None
        raise
    head = git(root, "rev-parse", "HEAD").decode().strip()
    parent = git(root, "rev-parse", head + "^").decode().strip()
    if parent != candidate.base:
        raise WrittenError("Git wrote an unexpected parent; preserve it for inspection")
    _same_tree(root, head, tree, value)
    return head


def commit_staged(root, candidate, message, *, public_ids=()):
    root = repo_root(root)
    value = _check_what(validate_message(message, root=root, public_ids=public_ids), checkpoint=not candidate.paths)
    with lock(root):
        return _commit_staged(root, candidate, value)


def commit_paths(root, paths, message):
    """Review supplied working paths in a separate index before writing."""
    root = repo_root(root)
    value = _check_what(validate_message(message, root=root))
    chosen = tuple(sorted({path_name(path) for path in paths}))
    if not chosen:
        raise Refused("supply the approved files")
    with lock(root), tempfile.TemporaryDirectory() as folder:
        index = {"GIT_INDEX_FILE": str(Path(folder) / "index")}
        query = ["--literal-pathspecs", "ls-files", "--stage", "-z", "--", *chosen]
        before = git(root, *query)
        if git(root, "--literal-pathspecs", "diff", "--cached", "--name-only", "-z", "--", *chosen):
            raise Refused("approved paths already have staged edits")
        git(root, "read-tree", "HEAD", env=index)
        git(root, "--literal-pathspecs", "add", "-A", "--", *chosen, env=index)
        candidate = review_index(root, allowed=chosen, env=index)
        head = _commit_staged(root, candidate, value, env=index)
        if git(root, *query) != before:
            raise WrittenError("Git wrote the commit and the original index changed; preserve it for inspection")
        try:
            git(root, "--literal-pathspecs", "reset", "-q", head, "--", *chosen)
        except Refused:
            raise WrittenError("Git wrote the commit but the selected index entries could not refresh") from None
        return head


def commit_branch(root, *, base, branch, allowed, message, env, legacy_message=None, legacy_messages=()):
    """Write an independently staged export branch without altering the working checkout."""
    root = repo_root(root)
    value = _check_what(validate_message(message, root=root))
    ref = f"refs/heads/{branch}"
    git(root, "check-ref-format", ref)
    with lock(root):
        candidate = review_index(root, allowed=allowed, base=base, env=env)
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
        if review_index(root, allowed=allowed, base=base, env=env) != candidate:
            raise Refused("branch candidate changed since review")
        commit = git(root, "-c", "i18n.commitEncoding=UTF-8", "commit-tree", tree, "-p", candidate.base,
                     data=(value + "\n").encode(),
                     env=identity(env)).decode().strip()
        _same_tree(root, commit, tree, value)
        git(root, "update-ref", ref, commit, "0" * len(commit))
        return commit


def create_tag(root, name, target, *, message=None, actor=None):
    root = repo_root(root)
    git(root, "check-ref-format", f"refs/tags/{name}")
    if private(name, root, message=True):
        raise Refused("tag name contains a private reference")
    target = git(root, "rev-parse", "--verify", target + "^{commit}").decode().strip()
    with lock(root):
        if message is None:
            git(root, "tag", "--no-sign", "--", name, target, env=identity())
        else:
            value = validate_message(message, root=root, tag=True)
            git(root, "tag", "--no-sign", "--cleanup=verbatim", "-a", "-F", "-", "--", name, target,
                data=(value + "\n").encode(), env={**identity(), **(actor or {})})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("verb", choices=["compose", "review", "commit", "check-message", "check-final", "check-hook", "install-hook"])
    parser.add_argument("--repo", type=Path, default=Path.cwd())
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
    try:
        if args.verb == "compose":
            if args.type is None or args.what is None:
                parser.error("--type and --what are required to compose a message")
            draft = public_message(args.type, args.scope, args.what, cause=args.cause, effect=args.effect,
                                   verification=args.verification, checkpoint=args.checkpoint, breaking=args.breaking,
                                   public_ids=args.public_id)
            print(validate_message(draft, root=repo_root(args.repo), public_ids=args.public_id))
        elif args.verb == "check-final":
            if args.message_file is None or args.approved_file is None:
                parser.error("--message-file and --approved-file are required")
            _check_final(args.repo, args.approved_file, args.message_file)
        elif args.verb == "install-hook":
            print(json.dumps({"status": install_commit_hook(args.repo)}))
        elif args.verb == "check-hook":
            if args.message_file is None:
                parser.error("--message-file is required")
            check_hook(args.repo, args.message_file)
        elif args.verb == "check-message":
            if args.message_file is None:
                parser.error("--message-file is required")
            _check_what(validate_message(args.message_file.read_text(), root=repo_root(args.repo),
                                         public_ids=args.public_id), checkpoint=args.checkpoint)
            print(json.dumps({"result": "PASS"}))
        else:
            candidate = review_index(args.repo, allowed=args.path, allow_empty=args.allow_empty)
            if args.verb == "review":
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
