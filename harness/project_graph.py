"""Owner-scoped immutable SQLite members and atomic project graph selection."""

from contextlib import closing, contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
import stat
from tempfile import TemporaryDirectory
import time

from . import policy
from .state import digest, encode, private, require, save, unique_object
from kb.database import open_database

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


def _validate_scope(scope):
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
    return scope


def owner_scope(store):
    effective = policy.resolve(store, store.snapshot())
    require(effective["harness"] and "local" in effective["locations"], "project graph access unavailable")
    _direct_directory(store.base)
    scope = _validate_scope(_json(store.base / "project-graph-policy.json"))
    binding = digest([store.actor, store.key, store.session, scope, effective])
    declared = digest([store.key, *_source_scope(scope)])
    return scope, binding, declared




def _raw_scope(path):
    try:
        with file(path) as existing:
            return existing.read()
    except FileNotFoundError:
        return None


def configure_all_tracked(store, *, expected, exclude=None):
    """Apply an explicit owner setup decision with an exact prior policy and recovery bytes."""
    require(expected is None or isinstance(expected, str) and HEX.fullmatch(expected), "invalid prior graph policy digest")
    require(exclude is None or type(exclude) is list, "invalid graph exclusions")
    private(store.base)
    path = store.base / "project-graph-policy.json"
    with _locked(store):
        effective = policy.resolve(store, store.snapshot())
        require(effective["harness"] and "local" in effective["locations"], "project graph access unavailable")
        before = _raw_scope(path)
        prior_digest = digest(before) if before is not None else None
        require(expected == prior_digest, "graph owner policy changed; read current scope before applying")
        require(before is None or exclude is None, "retain current explicit graph exclusions on scope expansion")
        if before is None:
            prior = dict(version=1, include=["."], exclude=exclude or [])
        else:
            prior = _validate_scope(json.loads(before, object_pairs_hook=unique_object))
        candidate = _validate_scope(dict(prior, include=["."]))
        if before is not None and candidate == prior:
            return dict(status="UNCHANGED", policy_sha256=prior_digest, prior_policy_sha256=prior_digest)
        if before is not None:
            backups = private(root(store) / "owner-policy-history")
            previous = backups / (prior_digest + ".json")
            if previous.exists():
                with file(previous) as retained:
                    require(retained.read() == before, "graph policy recovery bytes differ")
            else:
                save(previous, before)
        require(_raw_scope(path) == before, "graph owner policy changed before publication")
        current = policy.resolve(store, store.snapshot())
        require(current["harness"] and "local" in current["locations"], "project graph access changed before configuration")
        raw = encode(candidate)
        save(path, raw)
        require(_json(path) == candidate, "graph owner policy readback differs")
        return dict(status="CONFIGURED", policy_sha256=digest(raw), prior_policy_sha256=prior_digest)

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



@contextmanager
def _opened_source(store, scope, name):
    with _source_parent(store, scope, name) as (directory, leaf):
        fd = os.open(leaf, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            require(stat.S_ISREG(info.st_mode), "source must be a direct regular file")
            if relative(name).parts[0] in PRIVATE_SOURCE_ROOTS:
                require(info.st_nlink == 1, "private source must have one name")
            yield stream, info
            final = os.fstat(stream.fileno())
            current = os.stat(leaf, dir_fd=directory, follow_symlinks=False)
            if _stream_stamp(info) != _stream_stamp(final) or _stream_stamp(info) != _stream_stamp(current):
                raise SourceChanged("source changed during read")


def _stream_stamp(info):
    return [info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_nlink]


def inspect_source(store, scope, name, reader):
    """Read one direct permitted file and verify its identity before returning."""
    with _opened_source(store, scope, name) as (stream, info):
        return reader(stream, info.st_size)


def source_bytes(store, scope, name, maximum):
    """Read an authorized regular file within the caller's in-memory budget."""
    with _opened_source(store, scope, name) as (stream, info):
        if info.st_size > maximum:
            return None
        raw = stream.read(maximum + 1)
        return raw if len(raw) <= maximum else None


def source_page(store, scope, name, *, offset=0, maximum=8192, stamp=None, until=None):
    """Check a complete source digest using bounded memory and read one page of its bytes."""
    with _opened_source(store, scope, name) as (stream, info):
        current = _stream_stamp(info)
        require(stamp is None or stamp == current, "exact source revision changed during continuation")
        require(0 <= offset <= info.st_size and 0 <= maximum <= 1_048_576, "invalid source page position or size")
        sha256 = None
        if stamp is None:
            full = hashlib.sha256()
            for block in iter(lambda: stream.read(1_048_576), b""):
                if until is not None and time.monotonic() >= until:
                    raise TimeoutError("source byte verification reached the current deadline")
                full.update(block)
            sha256 = full.hexdigest()
        stream.seek(offset)
        return dict(data=stream.read(maximum), digest=sha256, size=info.st_size, stamp=current)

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
    def recheck(stream, original):
        require(_stream_stamp(os.fstat(stream.fileno())) == original == _stream_stamp(path.lstat()),
                f"project graph {member} snapshot changed during read")

    try:
        with file(path) as stream:
            original = _stream_stamp(os.fstat(stream.fileno()))
            require(hashlib.file_digest(stream, "sha256").hexdigest() == artifact,
                    f"project graph {member} snapshot digest mismatch")
            recheck(stream, original)
            with closing(open_database(path, 'ro', flags='&immutable=1')) as db:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA trusted_schema = OFF")
                stamp = db.execute("SELECT project,member,scope,policy_revision,version FROM graph_snapshot").fetchone()
                selected = manifest["members"][member]
                require(stamp is not None and tuple(stamp) == (store.key, member, selected["scope"], selected["policy_revision"], 1),
                        "project graph member binding mismatch")
                recheck(stream, original)
                yield db
                recheck(stream, original)
    except sqlite3.Error as error:
        raise ValueError(f"project graph {member} snapshot cannot be read") from error


def _common_members(members, scope, revision):
    return (set(members) == set(MEMBERS) and
            all(member["scope"] == scope and member["policy_revision"] == revision for member in members.values()))


def _pair_checked(store, selection, scope):
    from .project_roadmap import qualify_pair

    try:
        with open_member(store, selection, "inventory") as items, open_member(store, selection, "roadmap") as plans:
            return qualify_pair(store, scope, items, plans)
    except (OSError, ValueError):
        return False


def compatible_pair(store, manifest, scope):
    """Open the last validated common selection, independently of the current member pointers."""
    policy_scope, binding, declared = owner_scope(store)
    require(scope == declared, "project graph compatible pair unavailable")
    revision = _publication_policy(store, policy_scope)
    for member in MEMBERS:
        require(member in manifest["members"], f"project graph {member} snapshot unavailable")
    selected = manifest.get("compatible")
    require(selected and _common_members(selected["members"], scope, revision),
            "project graph compatible pair unavailable")
    if selected.get("endpoint_validation") != 1:
        require(_pair_checked(store, selected, policy_scope), "project graph compatible pair unavailable")
    require(owner_scope(store)[1] == binding, "graph access changed during pair selection")
    return selected


def pair(store, manifest, scope):
    selected = compatible_pair(store, manifest, scope)
    with open_member(store, selected, "inventory"), open_member(store, selected, "roadmap"):
        return selected["members"]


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
    with closing(open_database(path)) as db:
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
            proposal = dict(generation=generation, members=current["members"].copy())
            if _common_members(proposal["members"], scope, policy_revision):
                if _pair_checked(store, proposal, policy_scope):
                    current["compatible"] = dict(proposal, endpoint_validation=1)
                    receipt["pair_status"] = "SELECTED"
                else:
                    receipt["pair_status"] = "UNVERIFIED"
            require(owner_scope(store)[1] == binding, "graph policy changed during pair validation")
            if admit is not None:
                admit()
            current["updates"][update_id] = receipt
            current["generation"] = generation
            save(root(store) / "selection.json", encode(current))
            return receipt
