"""Owner-scoped immutable SQLite members and atomic project graph selection."""

from contextlib import closing, contextmanager
import fcntl
import json
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
import stat
from tempfile import TemporaryDirectory

from . import policy
from .state import digest, encode, private, require, save, unique_object

MEMBERS = {"inventory": "project-inventory.sqlite3", "roadmap": "project-roadmap.sqlite3"}
HEX = re.compile(r"[0-9a-f]{64}")
DENIED = {".git", ".engineering-skills", ".aws", ".ssh", ".codex", ".venv", "__pycache__", "node_modules"}
PRIVATE_SOURCE_ROOTS = {"_local", "tmp"}


class SourceChanged(OSError):
    """Report a source race without treating it as a stable unreadable input."""


def relative(name):
    require(type(name) is str and name and "\\" not in name and ":" not in name
            and all(part not in ("", ".", "..") for part in name.split("/"))
            and all(char.isprintable() for char in name), "invalid project-relative path")
    return PurePosixPath(name)


def _contains(prefix, name):
    return prefix == name or name.startswith(prefix + "/")


def _protected(parts):
    return any(part.casefold() in DENIED or part.casefold().startswith(".env")
               or part.casefold() == "project-graph"
               or any(part.casefold() == name or part.casefold().startswith(name + "-") for name in MEMBERS.values())
               for part in parts)


def visible(scope, name):
    try:
        path = relative(name)
    except ValueError:
        return False
    return (not _protected(path.parts)
            and (path.parts[0] not in PRIVATE_SOURCE_ROOTS or name in scope.get("private_sources", ()))
            and any(prefix == "." or _contains(prefix, name) for prefix in scope["include"])
            and not any(_contains(prefix, name) for prefix in scope["exclude"]))


def _owned(info, *, directory=False):
    mode = stat.S_ISDIR if directory else stat.S_ISREG
    require(mode(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077,
            "project graph storage must be owner-private")


def _direct_directory(path):
    require(path.resolve() == path, "project graph storage must be direct")
    _owned(path.stat(), directory=True)
    return path


def file(path):
    require(path.resolve() == path, "project graph input must be direct")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        _owned(info)
        require(info.st_nlink == 1, "project graph input must have one name")
        return os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise


def _json(path):
    with file(path) as stream:
        return json.load(stream, object_pairs_hook=unique_object)


def owner_scope(store):
    state = store.snapshot()
    effective = policy.resolve(store, state)
    require(effective["harness"] and "local" in effective["locations"], "project graph access unavailable")
    _direct_directory(store.base)
    scope = _json(store.base / "project-graph-policy.json")
    require(type(scope) is dict and scope.keys() <= {"version", "include", "exclude", "bootstrap", "identities",
                                                     "auto_refresh", "private_sources"}
            and scope.get("version") == 1, "unsupported project graph owner scope")
    for field in ("include", "exclude"):
        values = scope.get(field)
        require(type(values) is list and (field != "include" or values), "invalid graph path scope")
        for value in values:
            if value != "." or field != "include":
                relative(value)
    private_sources = scope.get("private_sources", [])
    require(type(private_sources) is list, "invalid graph private source scope")
    for name in private_sources:
        parts = relative(name).parts
        require(len(parts) > 1 and parts[0] in PRIVATE_SOURCE_ROOTS and not _protected(parts),
                "invalid graph private source scope")
    require(len(private_sources) == len(set(private_sources)), "duplicate graph private source")
    identities = scope.get("identities", {})
    require(type(identities) is dict and all(visible(scope, name) and type(ident) is str and HEX.fullmatch(ident)
                                            for name, ident in identities.items())
            and len(identities.values()) == len(set(identities.values())), "invalid owner-issued graph identities")
    binding = digest([store.actor, store.key, store.session, scope, effective])
    declared = digest([store.key, *_source_scope(scope)])
    return scope, binding, declared


def _source_scope(scope):
    included = [scope["include"], scope["exclude"]]
    return [*included, sorted(scope["private_sources"])] if scope.get("private_sources") else included


def _publication_policy(store, scope):
    effective = policy.resolve(store, store.snapshot())
    return digest([*_source_scope(scope), effective["rule_files"]])


@contextmanager
def _source_parent(store, scope, name):
    require(visible(scope, name), "project source unavailable")
    parts = relative(name).parts
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
    directory = os.open(store.project, flags)
    try:
        for part in parts[:-1]:
            child = os.open(part, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        yield directory, parts[-1]
    finally:
        os.close(directory)


def source_stamp(store, scope, name):
    """Observe a tracked path change without reading the file's contents."""
    try:
        with _source_parent(store, scope, name) as (directory, leaf):
            info = os.stat(leaf, dir_fd=directory, follow_symlinks=False)
        if stat.S_ISREG(info.st_mode):
            return info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns
    except OSError:
        pass
    return None


def source_bytes(store, scope, name, maximum):
    """Read a direct authorized source without following any path link."""
    with _source_parent(store, scope, name) as (directory, leaf):
        fd = os.open(leaf, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            require(stat.S_ISREG(info.st_mode), "source must be a direct regular file")
            if relative(name).parts[0] in PRIVATE_SOURCE_ROOTS:
                require(info.st_nlink == 1, "private source must have one name")
            if info.st_size > maximum:
                return None
            raw = stream.read(maximum + 1)
            final = os.fstat(stream.fileno())
            if (info.st_size, info.st_mtime_ns, info.st_ctime_ns) != (
                    final.st_size, final.st_mtime_ns, final.st_ctime_ns):
                raise SourceChanged("source changed during read")
            return raw if len(raw) <= maximum else None


def root(store, *, create=False):
    path = store.base / "project-graph"
    if create:
        private(path)
    return _direct_directory(path)


def selection(store):
    try:
        manifest = _json(root(store) / "selection.json")
    except FileNotFoundError:
        return {"version": 1, "project": store.key, "generation": 0, "members": {}, "updates": {}}
    require(manifest["version"] == 1 and manifest["project"] == store.key, "project graph manifest unavailable")
    return manifest


def path_for(store, member, artifact):
    require(member in MEMBERS and type(artifact) is str and HEX.fullmatch(artifact),
            "project graph member unavailable")
    path = root(store) / "objects" / artifact / MEMBERS[member]
    _direct_directory(path.parent)
    with file(path):
        pass
    return path


@contextmanager
def open_member(store, manifest, member):
    artifact = manifest["members"].get(member, {}).get("digest")
    require(bool(artifact), f"project graph {member} snapshot unavailable")
    path = path_for(store, member, artifact)
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA trusted_schema = OFF")
            stamp = db.execute("SELECT project,member,scope,policy_revision,version FROM graph_snapshot").fetchone()
            selected = manifest["members"][member]
            require(stamp is not None and tuple(stamp) == (store.key, member, selected["scope"], selected["policy_revision"], 1),
                    "project graph member binding mismatch")
            yield db
    except sqlite3.Error as error:
        raise ValueError(f"project graph {member} snapshot cannot be read") from error


def pair(store, manifest, scope):
    """Check both members when a query actually needs the joined graph."""
    policy_scope, binding, declared = owner_scope(store)
    require(scope == declared, "project graph compatible pair unavailable")
    revision = _publication_policy(store, policy_scope)
    with open_member(store, manifest, "inventory"), open_member(store, manifest, "roadmap"):
        require(all(manifest["members"][member]["scope"] == scope
                    and manifest["members"][member]["policy_revision"] == revision for member in MEMBERS),
                "project graph compatible pair unavailable")
    require(owner_scope(store)[1] == binding, "graph access changed during pair selection")
    return manifest["members"]


@contextmanager
def _locked(store, *, nonblocking=False):
    path = root(store, create=True) / "selection.lock"
    fd = os.open(path, os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR | os.O_NONBLOCK, 0o600)
    with os.fdopen(fd, "rb") as stream:
        _owned(os.fstat(stream.fileno()))
        fcntl.flock(stream, fcntl.LOCK_EX | (fcntl.LOCK_NB if nonblocking else 0))
        yield


def _file_digest(path):
    import hashlib

    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _validate_staged(path, store, member, scope, policy_revision):
    require(path.is_file() and not path.is_symlink(), "graph writer returned no SQLite member")
    os.chmod(path, 0o600)
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA trusted_schema = OFF")
        db.execute("PRAGMA journal_mode = DELETE")
        with db:
            db.execute("""CREATE TABLE graph_snapshot(project TEXT, member TEXT, scope TEXT,
                                                     policy_revision TEXT, version INTEGER)""")
            db.execute("INSERT INTO graph_snapshot VALUES (?, ?, ?, ?, 1)",
                       (store.key, member, scope, policy_revision))
        require(db.execute("PRAGMA quick_check").fetchone()[0] == "ok"
                and db.execute("PRAGMA foreign_key_check").fetchone() is None, "invalid staged graph member")
    os.chmod(path, 0o400)
    with file(path) as stream:
        os.fsync(stream.fileno())


def publish(store, *, member, expected, update_id, prepare, admit=None, nonblocking=False):
    """Prepare a fresh member and atomically select it, preserving a concurrent sibling.

    prepare(path, previous_member) creates/backs up the staged SQLite DB.
    Return None for a no-op. Return a JSON object for a report to retain with
    this update. The caller must validate the typed domain tables it owns.
    """
    require(member in MEMBERS and type(update_id) is str and HEX.fullmatch(update_id)
            and expected["project"] == store.key, "invalid project graph publication")
    policy_scope, binding, scope = owner_scope(store)
    policy_revision = _publication_policy(store, policy_scope)
    with _locked(store, nonblocking=nonblocking):
        before = selection(store)
        previous = before["members"].get(member)
        if update_id in before["updates"]:
            receipt = before["updates"][update_id]
            require(receipt["member"] == member and receipt["scope"] == scope
                    and receipt["policy_revision"] == policy_revision,
                    "graph update ID belongs to another member or scope")
            return receipt
        require(previous == expected["members"].get(member), "project graph member changed, rebase refresh")
    previous_path = path_for(store, member, previous["digest"]) if previous else None
    with TemporaryDirectory(prefix="stage-", dir=root(store)) as scratch:
        path = Path(scratch) / MEMBERS[member]
        details = prepare(path, previous_path)
        if details is None:
            with _locked(store, nonblocking=nonblocking):
                require(owner_scope(store)[1] == binding, "graph policy changed during refresh")
                if admit is not None:
                    admit()
                observed = selection(store)
                require(observed["members"].get(member) == previous,
                        "project graph member changed, rebase refresh")
                return dict(status="UNCHANGED", member=member, generation=observed["generation"],
                            digest=previous["digest"] if previous else None)
        _validate_staged(path, store, member, scope, policy_revision)
        artifact = _file_digest(path)
        with _locked(store, nonblocking=nonblocking):
            current = selection(store)
            if update_id in current["updates"]:
                receipt = current["updates"][update_id]
                require(receipt["member"] == member and receipt["scope"] == scope
                        and receipt["policy_revision"] == policy_revision,
                        "graph update ID belongs to another member or scope")
                return receipt
            require(owner_scope(store)[1] == binding, "graph policy changed during refresh")
            if admit is not None:
                admit()
            require(current["members"].get(member) == previous, "project graph member changed, rebase refresh")
            location = private(root(store) / "objects" / artifact) / MEMBERS[member]
            if location.exists() or location.is_symlink():
                with file(location):
                    require(_file_digest(location) == artifact, "existing graph artifact digest mismatch")
            else:
                os.replace(path, location)
                fd = os.open(location.parent, os.O_DIRECTORY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            require(path_for(store, member, artifact) == location, "graph artifact is not private")
            generation = current["generation"] + 1
            receipt = dict(status="PUBLISHED", member=member, generation=generation,
                           digest=artifact, scope=scope, policy_revision=policy_revision, details=details)
            current["members"][member] = dict(digest=artifact, scope=scope, policy_revision=policy_revision)
            if set(current["members"]) == set(MEMBERS) and all(
                    value["scope"] == scope and value["policy_revision"] == policy_revision
                    for value in current["members"].values()):
                current["compatible"] = dict(generation=generation, members=current["members"].copy())
            current["updates"][update_id] = receipt
            current["generation"] = generation
            save(root(store) / "selection.json", encode(current))
            return receipt
