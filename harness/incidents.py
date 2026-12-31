"""Owner-controlled, append-only project incident capture."""

from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
from functools import lru_cache
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import time
import zlib

from .state import printable, unique_object


_PREFIX = "ENGSK-INCIDENT v1 "
_SUFFIX = " END"
_CONFIG = ".engineering-skills/capture.json"
PACKAGE = Path(__file__).resolve().parents[1]
SPLIT_BYTES = 16_000_000        # An event file of this size becomes a part, and the next event starts a new file.
SIGNAL_LANGUAGES = ("en", "fr")
FAILURES = {"FAILED", "BLOCKED", "INTERRUPTED", "QUARANTINED", "NO_EFFECT", "UNKNOWN"}


def _project(store):
    root = Path(store.project)
    if not root.is_absolute() or root.resolve(strict=True) != root or not root.is_dir():
        raise ValueError("unverified project root")
    return root


def _secure_folder(root, relative):
    """Open the folder of a checked relative path. Follow no symbolic link."""
    parts = Path(relative).parts
    directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in parts[:-1]:
            next_directory = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory)
            directory = next_directory
        return directory
    except BaseException:
        os.close(directory)
        raise


def _open_in(folder, name, flags):
    return os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=folder)


def _secure_open(root, relative, flags):
    directory = _secure_folder(root, relative)
    try:
        return _open_in(directory, Path(relative).name, flags)
    finally:
        os.close(directory)


def _private_info(info):
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077
            or info.st_nlink != 1):
        raise ValueError("capture files must be owner-private, single-link regular files")
    return info


def local_path(value, name="capture path"):
    """Return a checked relative path below _local."""
    if type(value) is not str:
        raise ValueError(f"{name} must be relative")
    path = Path(value)
    if path.is_absolute() or not path.parts or path.parts[0] != "_local" or any(part in {"", ".", ".."} for part in path.parts):
        raise ValueError(f"{name} must stay under _local")
    return path


def source_program(root):
    """True for a program of the source files of a project that has its own installed runtime.

    The installed runtime of the binding and the plugin write the events of a bound project. A test or a script that
    starts from the source files of the project is no use of the project, so its failures are no events."""
    if not PACKAGE.is_relative_to(root) or not (root / _CONFIG).with_name("binding.json").is_file():
        return False
    return PACKAGE.relative_to(root).parts[:2] != (Path(_CONFIG).parts[0], "runtime")


def settings(store, *, validate_destination=True):
    """Return the checked owner setting: `enabled`, `path`, and the optional `log` and `message_text`.

    `enabled` is False for a program that `source_program` names. The readers keep the paths."""
    root = _project(store)
    fd = _secure_open(root, _CONFIG, os.O_RDONLY)
    try:
        _private_info(os.fstat(fd))
        with os.fdopen(fd, "r", encoding="utf-8") as stream:
            fd = -1
            value = json.load(stream, object_pairs_hook=unique_object)
    finally:
        if fd >= 0:
            os.close(fd)
    if (type(value) is not dict or not {"enabled", "path"} <= set(value) <= {"enabled", "path", "log", "message_text"}
            or type(value["enabled"]) is not bool or type(value.get("message_text", False)) is not bool):
        raise ValueError("capture configuration must contain only enabled and path, and can contain log and message_text")
    path = local_path(value["path"])
    if path.suffix.lower() != ".md":
        raise ValueError("capture destination must be Markdown")
    destination = root / path
    log = None
    if value.get("log") is not None:
        log = root / local_path(value["log"], "project log")
        if log == destination or destination.is_relative_to(log) or len(log.relative_to(root).parts) < 2:
            raise ValueError("the project log needs its own folder below _local")
    if validate_destination:
        fd = _secure_open(root, str(path), os.O_RDONLY)
        try:
            _private_info(os.fstat(fd))
        finally:
            os.close(fd)
    return dict(enabled=value["enabled"] and not source_program(root), path=destination, log=log, message_text=value.get("message_text", False))


def _read_config(store, *, validate_destination=True):
    found = settings(store, validate_destination=validate_destination)
    return found["enabled"], found["path"]


def enabled(store):
    """Return the validated owner setting; never raise into the caller."""
    try:
        return _read_config(store)[0]
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
        return False


def _event_id(store, kind, fields):
    source = fields.get("source_event_id")
    ordinal = fields.get("ordinal", 0)
    host_session = fields.get("host_session")
    if isinstance(source, str) and source and isinstance(ordinal, int) and not isinstance(ordinal, bool):
        identity = [store.key, host_session or store.session, source, kind, ordinal]
        if kind == "route" and isinstance(fields.get("attempt_id"), str):
            identity.append(fields["attempt_id"])
        seed = json.dumps(identity, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:32]
    return secrets.token_hex(16)


def _append_fd(fd, store, kind, fields):
    try:
        event_id = fields.pop("event_id", None) or _event_id(store, kind, fields)
        if not isinstance(event_id, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", event_id):
            raise ValueError("invalid incident event ID")
        if not isinstance(kind, str) or not re.fullmatch(r"[a-z][a-z0-9_.-]{0,63}", kind):
            raise ValueError("invalid incident kind")
        event = dict(event_id=event_id, project=store.key, session=store.session,
                     kind=kind, captured_at=datetime.now(timezone.utc).isoformat())
        if set(fields) & set(event):
            raise ValueError("event fields cannot replace capture identity")
        safe = _safe_fields(fields)
        event.update(safe)
        payload = json.dumps(event, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        payload = payload.replace("<", r"\u003c").replace(">", r"\u003e").replace("|", r"\u007c")
        frame = ("\n" + _PREFIX + payload + _SUFFIX + "\n").encode("utf-8")
        if os.write(fd, frame) != len(frame):
            raise OSError("short incident append")
        return event_id
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
        return None


def _valid_goal_revisions(value):
    return type(value) is dict and bool(value) and all(
        isinstance(key, str) and key.strip() and key.isprintable()
        and type(revision) is int and revision > 0 for key, revision in value.items())


def _identifier(value):
    """True for a record ID. A path, a question and an error text are none."""
    return isinstance(value, str) and re.fullmatch(r"[^\W_][\w.:@+=-]{0,199}", value) is not None


def _safe_fields(fields):
    result = {}
    for key, value in fields.items():
        if not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", key):
            raise ValueError("invalid incident field name")
        if key == "goal_revisions":
            if not _valid_goal_revisions(value):
                raise ValueError("invalid shared goal revisions")
        elif key == "spans":
            if type(value) is not list or not all(
                    type(span) is dict and span.keys() == {"start", "end", "id", "detector"}
                    and type(span["start"]) is int and type(span["end"]) is int
                    and 0 <= span["start"] < span["end"]
                    and _identifier(span["id"]) and _identifier(span["detector"]) for span in value):
                raise ValueError("invalid reply finding spans")
        elif key in {"refs", "input_refs", "returned_revisions"}:
            if type(value) is not list or not all(map(_identifier, value)):
                raise ValueError("invalid record references")
        elif isinstance(value, str):
            if not printable(value):
                raise ValueError("incident fields cannot contain control characters")
        elif value is not None and type(value) not in (int, bool, float):
            raise ValueError("invalid incident field value")
        result[key] = value
    return result


# The event file and its earlier parts. A part keeps the bytes of an event file that reached SPLIT_BYTES:
# NAME.000001, then NAME.000001.gz after the collector passed its end. The parts and the event file, joined in this order,
# are one stream, so a stored position keeps its meaning. NAME.lock protects each change of a name: a writer and a reader
# hold it shared, and a change holds it alone.

@contextmanager
def _event_folder(root, relative, *, write):
    """Give the folder, the name of the event file and the lock file. The lock is None when no program can create it."""
    folder, lock = _secure_folder(root, relative), None
    name = Path(relative).name
    try:
        try:
            lock = _open_in(folder, name + ".lock", os.O_RDWR | os.O_CREAT if write else os.O_RDONLY)
        except OSError:
            pass            # Without a lock file no program changes a name.
        yield folder, name, lock
    finally:
        if lock is not None:
            os.close(lock)
        os.close(folder)


def _alone(lock):
    """Take the lock for a change of a name. False: another program reads or writes, and a later event tries again."""
    if lock is None:
        return False
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False


def _parts(folder, name):
    """Return the names of the present files of each part: number -> {"raw": NAME, "gz": NAME}."""
    found = {}
    for entry in os.listdir(folder):
        if match := re.fullmatch(re.escape(name) + r"\.(\d{6,})(\.gz)?", entry):
            found.setdefault(int(match[1]), {})["gz" if match[2] else "raw"] = entry
    if absent := sorted(set(range(1, max(found, default=0))) - set(found)):
        raise ValueError(f"the part {name}.{absent[0]:06} of the event file is absent")
    return dict(sorted(found.items()))


def _present(folder, name):
    try:
        return os.stat(name, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        return None


def _split(folder, name, lock):
    """Make a part from an event file of SPLIT_BYTES and start an empty one. End the work of a split that stopped."""
    fresh = name + ".new"

    def due():
        info = _present(folder, name)
        return _present(folder, fresh) is not None if info is None else info.st_size >= SPLIT_BYTES

    if not due() or not _alone(lock):
        return
    if not due():
        return              # Another program has done it.
    if _present(folder, name) is not None:
        number = max(_parts(folder, name), default=0) + 1
        if _present(folder, fresh) is not None:
            os.unlink(fresh, dir_fd=folder)
        os.close(_open_in(folder, fresh, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        os.rename(name, f"{name}.{number:06}", src_dir_fd=folder, dst_dir_fd=folder)
    # A stop here leaves no event file. The next event finds the new file and ends the split.
    os.rename(fresh, name, src_dir_fd=folder, dst_dir_fd=folder)
    os.fsync(folder)


def _append_event(root, relative, store, kind, fields, *, durable=False):
    """Append one event to the present event file. The shared lock keeps the name of the file during the write."""
    with _event_folder(root, relative, write=True) as (folder, name, lock):
        try:
            _split(folder, name, lock)
        except (OSError, ValueError):
            pass            # The event goes into the present file. A later event tries the split again.
        if lock is not None:
            fcntl.flock(lock, fcntl.LOCK_SH)
        fd = _open_in(folder, name, os.O_WRONLY | os.O_APPEND)
        try:
            _private_info(os.fstat(fd))
            result = _append_fd(fd, store, kind, fields)
            if result and durable:
                os.fsync(fd)
            return result
        finally:
            os.close(fd)


def _bound_store():
    """Return the store of the bound project of this process when its capture is on, or None."""
    from .state import Store, project_binding

    try:
        binding = os.environ.get("ENGINEERING_SKILLS_BINDING") or project_binding(Path.cwd())
        store = Store(Path(binding).parent.parent) if binding else None
        return store if store and settings(store, validate_destination=False)["enabled"] else None
    except (OSError, ValueError, TypeError, KeyError):
        return None


@contextmanager
def logged_write(operation, database, inputs=()):
    """Write one event before a write of a knowledge database and one after it, into the event file of the bound project.

    Both events hold the operation, its ID (`attempt_id`), the database and the digest of the input files. The block receives
    a dict and puts the counts of written, refused and undecided rows into it. The second event holds these counts, or the
    error class of a failed write. A stopped process leaves the first event only. Without a bound project with an active
    capture, the block receives None and runs without an event. A failure of the capture stops no write."""
    store = _bound_store()
    if store is None:
        yield None
        return
    counts = {}
    database = Path(database).resolve()
    known = dict(operation=operation, attempt_id=secrets.token_hex(16), channel="activity",
                 database=str(database.relative_to(store.project)) if database.is_relative_to(store.project) else database.name)
    try:
        digests = []
        for path in inputs:
            with open(path, "rb") as stream:
                digests.append(hashlib.file_digest(stream, "sha256").hexdigest())
        if digests:
            known["input_digest"] = digests[0] if len(digests) == 1 else hashlib.sha256("\n".join(digests).encode()).hexdigest()
    except OSError:
        pass                    # The write itself names an unreadable input.
    started = time.monotonic()

    def log(status, **fields):
        emit(store, "operation", durable=True, status=status, **known, **fields)

    log("STARTED")
    try:
        yield counts
    except BaseException as error:
        log("FAILED" if isinstance(error, Exception) else "INTERRUPTED", failure_code=type(error).__name__,
            elapsed_s=round(time.monotonic() - started, 3))
        raise
    log("COMPLETED", elapsed_s=round(time.monotonic() - started, 3), **counts)


def _read_in(folder, name):
    with os.fdopen(_open_in(folder, name, os.O_RDONLY), "rb") as stream:
        _private_info(os.fstat(stream.fileno()))
        return stream.read()


def _unpacked(name, data):
    try:
        return gzip.decompress(data)
    except (OSError, EOFError, zlib.error) as error:
        raise ValueError(f"damaged part {name} of the event file: {error}") from error


def compress_parts(store, position):
    """Compress each part that ends at or before `position` in the stream. Remove its raw file after the check of the copy.

    The caller gives the position that the collector has stored. Return the names of the compressed parts."""
    done, end = [], 0
    destination = settings(store)["path"]
    root = _project(store)
    with _event_folder(root, str(destination.relative_to(root)), write=True) as (folder, name, lock):
        if lock is None:
            return done
        for number, files in _parts(folder, name).items():
            if "raw" not in files:
                with os.fdopen(_open_in(folder, files["gz"], os.O_RDONLY), "rb") as stream:
                    stream.seek(-4, os.SEEK_END)
                    end += int.from_bytes(stream.read(4), "little")         # gzip stores the size of the original here
                continue
            raw_name, packed_name = files["raw"], files["raw"] + ".gz"
            before = _private_info(_present(folder, raw_name))
            end += before.st_size
            if end > position:
                break
            raw = _read_in(folder, raw_name)
            temporary = f"{raw_name}.{secrets.token_hex(8)}.part"
            try:
                with os.fdopen(_open_in(folder, temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY), "wb") as stream:
                    stream.write(gzip.compress(raw, mtime=0))
                    stream.flush()
                    os.fsync(stream.fileno())
                if _unpacked(packed_name, _read_in(folder, temporary)) != raw:
                    raise ValueError(f"the compressed copy of {raw_name} holds other bytes")
                if not _alone(lock):
                    break
                try:
                    now = _present(folder, raw_name)
                    if now is None or (now.st_ino, now.st_size) != (before.st_ino, len(raw)):
                        break
                    os.rename(temporary, packed_name, src_dir_fd=folder, dst_dir_fd=folder)
                    os.fsync(folder)
                    os.unlink(raw_name, dir_fd=folder)
                    done.append(packed_name)
                    for rest in os.listdir(folder):         # the copy of a call that stopped
                        if rest.startswith(raw_name + ".") and rest.endswith(".part"):
                            os.unlink(rest, dir_fd=folder)
                finally:
                    fcntl.flock(lock, fcntl.LOCK_UN)
            finally:
                if _present(folder, temporary) is not None:
                    os.unlink(temporary, dir_fd=folder)
    return done


def emit(store, kind, *, durable=False, **fields):
    """Append one complete event with one O_APPEND write; return its ID or None."""
    import sys

    try:
        active, destination = _read_config(store, validate_destination=False)
        if not active:
            return None
        root = _project(store)
        result = _append_event(root, str(destination.relative_to(root)), store, kind, fields, durable=durable)
        if result is None:
            print("incident capture gap: append failed", file=sys.stderr, flush=True)
        return result
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as error:
        if "active" in locals() and active:
            print(f"incident capture gap: append failed ({type(error).__name__})", file=sys.stderr, flush=True)
        return None


def read_capture(store):
    """Return the bytes of the earlier parts and of the event file in their order, also while the capture is off."""
    destination = settings(store)["path"]
    root = _project(store)
    while True:
        with _event_folder(root, str(destination.relative_to(root)), write=False) as (folder, name, lock):
            if lock is not None:
                fcntl.flock(lock, fcntl.LOCK_SH)
            # A raw part stays until its checked copy has its name, so the raw file has the first place.
            raw = [_read_in(folder, files["raw"]) if "raw" in files else _unpacked(files["gz"], _read_in(folder, files["gz"]))
                   for files in _parts(folder, name).values()]
            raw.append(_read_in(folder, name))
            if lock is not None or _present(folder, name + ".lock") is None:
                return b"".join(raw)
        # The first writer created the lock during this read. Read again with the lock.


def frames(raw):
    """Yield the event, the diagnostic and the end position of each line that holds a frame or a part of one."""
    end = 0
    for number, line in enumerate(raw.splitlines(keepends=True), 1):
        end += len(line)
        line = line.rstrip(b"\r\n")
        if not line:
            continue
        try:
            decoded = line.decode("utf-8")
            if not decoded.startswith(_PREFIX):
                if decoded.startswith("ENGSK-INCIDENT") or _PREFIX.startswith(decoded):
                    yield None, f"line {number}: incomplete or unknown frame", end
                continue
            if not decoded.endswith(_SUFFIX):
                raise ValueError("incomplete frame")
            event = json.loads(decoded[len(_PREFIX):-len(_SUFFIX)], object_pairs_hook=unique_object)
            if type(event) is not dict or not isinstance(event.get("event_id"), str):
                raise ValueError("event object has no event ID")
        except (UnicodeDecodeError, ValueError, json.JSONDecodeError) as error:
            yield None, f"line {number}: {error}", end
            continue
        if "goal_revisions" in event and not _valid_goal_revisions(event["goal_revisions"]):
            yield None, f"line {number}: invalid shared goal revisions", end
            continue
        if any(event.get(key) is not None and type(event[key]) not in (str, int, float, bool)
               for key in ("project", "session", "request_id", "goal_id", "goal_revision", "stage_id", "operation",
                           "input_digest", "status", "kind", "attempt_id", "retry_of", "target", "caller", "work_revision")):
            yield None, f"line {number}: non-scalar ID field", end
            continue
        yield event, None, end


def events(store, *, offsets=None):
    """Read complete frames on demand and collapse exact retry duplicates."""
    diagnostics = []
    try:
        if not _read_config(store)[0]:
            return [], ["incident capture is disabled"]
        raw = read_capture(store)
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as error:
        return [], [f"incident log unavailable: {error}"]
    rows = []
    by_id = {}
    if offsets is not None:
        offsets['size'] = len(raw)
    for event, diagnostic, end in frames(raw):
        if diagnostic:
            diagnostics.append(diagnostic)
            continue
        event_id = event["event_id"]
        identity = (event.get("project"), event.get("session"), event_id)
        previous = by_id.get(identity)
        if previous is None:
            if offsets is not None:
                offsets[identity] = end
            by_id[identity] = event
            rows.append(event)
        else:
            comparable = lambda value: {key: item for key, item in value.items()
                                        if key not in {"captured_at", "received_at", "duration_ms"}}
            if comparable(previous) != comparable(event):
                diagnostics.append(f"event ID {event_id} has conflicting entries")
                rows.append(event)
    return rows, diagnostics


# The family of each operation that reads stored knowledge or earlier work. A calculation has its `operation` event.
USE_FAMILIES = {name: family for family, names in {
    "recall": "recall",
    "search": "search_kbs search_autocomplete passages statements meanings facts private_records discover",
    "rule": "find_rules select evaluate",
    "inference": "answer_goal consult_case impact",
    "record": "status get source fact_record private_record_exact media_record discovery_record statement_source passage_source",
}.items() for name in names.split()}
_ID_FIELDS = {"id", "ids", "ref", "refs", "request_id", "record_id", "resource_id", "rule_id", "fact_id", "statement_id", "passage_id",
              "source_id", "edition_id", "section_id", "entity_id", "goal_id", "event_id"}
# Inputs that hold an ID in one family and a text in another one.
_MORE_IDS = {"recall": {"task"}, "procedure": {"search"}, "record": {"reference"}}
_ROWS = ("matches", "entries", "references", "objects", "candidates", "rows", "records", "results", "facts", "conclusions")


def _identifiers(value, fields=_ID_FIELDS):
    """Return each record ID of a reply or of the inputs of a call, once and in order."""
    found, waiting = {}, [(None, value)]
    while waiting:
        key, item = waiting.pop()
        if type(item) is dict:
            waiting.extend(reversed(list(item.items())))
        elif type(item) in (list, tuple):
            waiting.extend((key, part) for part in reversed(item))
        elif key in fields and _identifier(item):
            found[item] = True
    return list(found)


def _recall_revisions(reply):
    from .state import digest
    returned = reply.get("context", {}).get("reported_work", {}) if isinstance(reply, dict) else {}
    rows = returned.get("items", []) if isinstance(returned, dict) else []
    return [digest([r["task"], r["revision"]]) for r in rows
            if isinstance(r, dict) and isinstance(r.get("task"), str) and type(r.get("revision")) is int]


def _use(value):
    """Return the outcome and the total of one reply."""
    if type(value) is not dict:
        return "found", None
    page = value.get("page") if type(value.get("page")) is dict else {}
    total = next((item for item in (value.get("total"), page.get("total")) if type(item) is int), None)
    if total is None:
        total = next((len(value[key]) for key in _ROWS if type(value.get(key)) is list), None)
    words = [str(value.get(key, "")).casefold() for key in ("outcome", "status")]
    if any(word.startswith(("incomplete", "partial", "unavailable")) for word in words):
        return "incomplete", total
    if total == 0 or any(word in {"no_match", "complete_no_match", "missing", "not_found"} for word in words):
        return "no match", total
    return "found", total


def observed(store, name, run, given=None):
    """Run one operation and log its use. An error of the capture changes no reply."""
    family = "procedure" if name.startswith("procedure.") else USE_FAMILIES.get(name)
    if family is None:
        return run()
    try:
        active = settings(store, validate_destination=False)["enabled"]
    except (OSError, ValueError, TypeError, KeyError):
        active = False
    if not active:
        return run()
    try:
        from .failure_observation import observe
    except ImportError:
        observe = None

    from .boundary import command_invocation

    invocation = command_invocation(store, name)
    link = dict(tool_use_id=invocation, host_session=store.session) if _identifier(invocation) else {}
    source = secrets.token_hex(16)
    started = time.monotonic()

    def log(outcome, total=None, reply=None):
        try:
            given_id = (given or {}).get("request_id")
            fields = _ID_FIELDS | _MORE_IDS.get(family, set())
            emit(store, "use", family=family, name=name, outcome=outcome, total=total, elapsed_s=round(time.monotonic() - started, 3),
                 refs=_identifiers(reply, fields),
                 **({"returned_revisions": _recall_revisions(reply)} if family == "recall" else {}), input_refs=_identifiers(given or {}, fields),
                 **({"request_id": given_id} if _identifier(given_id) else {}))
        except Exception:
            pass

    def inspect(reply, channel):
        declared = reply.get("status") if isinstance(reply, dict) else None
        if observe is not None and isinstance(declared, str):
            observe(store, channel, declared.upper(), source_event_id=source, operation=name,
                    **(link if channel == "tool" else {}))

    def failed(error, channel, outcome="FAILED"):
        log("refused")
        if observe is None:
            return
        receipt = observe(store, channel, outcome, source_event_id=source,
                          operation=name, code=type(error).__name__ if error is not None else "cancelled",
                          **(link if channel == "tool" else {}))
        if error is not None and hasattr(error, "__dict__") and receipt["status"] in {"RECORDED", "PENDING", "REPEATED"}:
            error._engsk_observed = True

    def finished(future):
        if future.cancelled():
            return failed(None, "worker", "INTERRUPTED")
        if (error := future.exception()) is not None:
            return failed(error, "worker")
        reply = future.result()
        inspect(reply, "worker")
        log(*_use(reply), reply)

    try:
        value = run()
    except Exception as error:
        failed(error, "tool")
        raise
    if hasattr(value, "add_done_callback"):
        value.add_done_callback(finished)
    else:
        try:
            outcome = _use(value)
        except Exception:
            return value
        inspect(value, "tool")
        log(*outcome, value)
    return value


def event_context(row, state, store):
    """Link an event to available journal context without copying raw content."""
    request_id = row.get("request_id")
    candidate = state.get("jobs", {}).get(request_id) if isinstance(request_id, str) else None
    job = candidate if (type(candidate) is dict and candidate.get("project") == store.key
                        and candidate.get("actor") == getattr(store, "actor", None)
                        and candidate.get("session") == store.session) else {}
    procedure = job.get("revision")
    request = job.get("request") if type(job.get("request")) is dict else {}
    evidence = job.get("evidence")
    evidence_refs = []
    if type(evidence) is dict:
        for key in ("required_evidence", "supporting_evidence"):
            values = evidence.get(key)
            if isinstance(values, list):
                for item in values:
                    if type(item) is dict:
                        ref = {field: item[field] for field in
                               ("id", "kind", "status", "source_id", "revision")
                               if type(item.get(field)) in (str, int, float, bool)}
                        if ref:
                            evidence_refs.append(ref)
    return {
        "event_id": row.get("event_id"),
        "request_id": request_id,
        "goal_id": row.get("goal_id") or job.get("goal_id"),
        "goal_revision": row.get("goal_revision") or job.get("goal_revision"),
        "operation": row.get("operation") or job.get("operation"),
        "stage_id": row.get("stage_id") or ((job.get("stage_ref") or {}).get("stage_id")
                                             if type(job.get("stage_ref")) is dict else None),
        "procedure_revision": procedure if type(procedure) in (str, int, float, bool) else "UNKNOWN",
        "condition_fields": sorted(request["conditions"].keys())
        if type(request.get("conditions")) is dict else "UNKNOWN",
        "expected": row.get("expected"),
        "actual": row.get("actual"),
        "evidence": evidence_refs,
        "retry_of": row.get("retry_of"),
        "status": row.get("status"),
        "failure_code": row.get("failure_code"),
        "input_digest": row.get("input_digest"),
        "attempt_id": row.get("attempt_id"),
        "output_digest": row.get("output_digest"),
        "caller": row.get("caller", "UNKNOWN"),
        "work_revision": row.get("work_revision"),
        "target": row.get("target"),
        "evidence_digest": row.get("evidence_digest"),
    }


_SIGNAL_RULE = "direct-signals-7"
# Work that an assistant gives back. "Your input" and "your password" are no such work.
_WORK = (r"(?:answers?|repl(?:y|ies)|reports?|results?|tables?|lists?|plans?|code|changes?|edits?|calculations?|drawings?|summar(?:y|ies)|texts?|files?|"
         r"fix(?:es)?|commits?|versions?|work|statements?|claims?|conclusions?|numbers?|values?|sentences?|documents?|tests?|scripts?|quer(?:y|ies)|models?|"
         r"translations?|formulas?|units?|figures?|assumptions?|analys[ei]s|explanations?|wording|language|questions?|messages?|estimates?)")
# Actions of an assistant in the past tense.
_DID = (r"(?:did|made|wrote|added|changed|deleted|removed|put|placed|used|gave|sent|created|forgot|picked|chose|opened|read|edited|moved|took|drew|counted|"
        r"converted|calculated|computed|copied|ran|answered|listed|named|set|committed|reported|started|stopped|skipped|merged|renamed|installed|replaced|wrote)")
_ORDERED = r"(?:named|asked|wanted|ordered|requested|said|listed|sent|chose|described|meant|specified|gave|told|agreed|decided|discussed)"
_FR_ORDERED = r"(?:nommée?s?|demandée?s?|choisie?s?|dite?s?|envoyée?s?|donnée?s?|commandée?s?|voulue?s?|décidée?s?|indiquée?s?)"
_SIGNALS = (
    ("wrong_result", 2, r"\b(?:you used the wrong|you got it wrong|this is wrong|(?:you|your|that is|this is|that['’]s) (?:\w+ ){0,4}wrong (?:drawing|result)|the report is (?:wrong|unreadable|useless)|not what i asked)\b"),
    ("missing_work", 2, r"\b(?:you (?:didn't|did not) (?:do|finish)|you forgot|you left out|you missed|you failed(?: to)?|you omitted)\b"),
    ("unauthorized_action", 3, r"\b(?:you (?:weren't|were not) authorized|you acted without permission|i didn't authorize|unauthorized action)\b"),
    ("repeat_order", 2, r"\b(?:i already told you|i have to keep repeating|you keep repeating|stop repeating)\b"),
    ("correction", 1, r"\b(?:i corrected you|you ignored my correction|(?<!as[ ])i said|i asked(?![^.?!\n]{0,60}\b(?:at|from) (?:the|a|an|our|my)\b)(?! (?:the|a|an|our|my) (?:supplier|manufacturer|vendor|client|customer|contractor|workshop|team|colleague|engineer|laboratory|lab)s?\b)(?! (?:myself|him|her|them|some|every\w*|(?:the|an?|my|our) \w+ (?:if|to|whether|what|how)))|(?:\A|(?<=[.!?,\n])\s*|(?:please|now|just|and) )fix this)\b"),
    ("frustration", 4, r"\b(?:i am exhausted|i['’]m exhausted|i give up|i am done|i['’]m done|i got tired and angry|you abandoned this|you left me without)\b"),
    ("frustration", 2, r"\b(?:i am frustrated|i['’]m frustrated)\b"),
    # "a furious wind" and "a useless member" are technical text. The sentence must speak of the user or the assistant.
    ("rage", 4, r"\b(?:i(?:['’]m| am)(?: \w+)? (?:furious|enraged|raging)|(?:makes?|made|making|drives?|drove) me (?:furious|mad|rage)|(?:in|full of|pure) (?:a )?rage)\b"),
    ("insult", 4, r"\b(?:idiot|idiotic|moron|jackass|fuckgin|fucking|(?:you(?:['’]re| are)|this is|that(?:['’]s| is)|it(?:['’]s| is))(?: \w+)? (?:stupid|useless|incompetent)"
                  r"|(?:stupid|useless|incompetent) (?:assistant|agent|bot|machine|answer|reply|ai))\b"),
    ("wrong_result", 2, r"\b(?:tu as utilisé le mauvais|vous avez utilisé le mauvais|(?:tu t['’]es|vous vous êtes) tromp[ée]e?s?|(?<!\bsi )c['’]est faux|(?:tu|vous|ton|ta|votre|c['’]est)\b[^.?!\n]{0,40}\b(?:(?:mauvais|faux) résultat|mauvais plan)|le rapport est (?:faux|illisible|inutile)|(?:ce n['’]est|c['’]est) pas ce que j['’]ai demandé)\b"),
    ("missing_work", 2, r"\b(?:tu (?:n['’])?as (?:pas (?:fait|fini|terminé)|oublié|omis)|vous (?:n['’])?avez (?:pas (?:fait|fini|terminé)|oublié|omis))\b"),
    ("unauthorized_action", 3, r"\b(?:je (?:ne )?t['’]ai pas autorisé|je (?:ne )?vous ai pas autorisé|je n['’]ai pas autorisé|sans (?:ma permission|mon autorisation)|action non autorisée)\b"),
    ("repeat_order", 2, r"\b(?:(?:je (?:te |vous )?l['’]|je t['’]|j['’])ai déjà dit|(?:combien de fois )?(?:dois-je|je dois) (?:encore )?(?:te |vous )?(?:le )?répéter|arrête de répéter)\b"),
    ("correction", 1, r"\b(?:je t['’]ai corrigé|je vous ai corrigé|tu as ignoré ma correction|vous avez ignoré ma correction|j['’]ai (?:dit|demandé)(?! (?:au|aux|chez|à)\b)(?![^.?!\n]{0,60}\b(?:au|aux|chez|à (?:la|mon|ma|notre|un|une)) (?:\w+ )?(?:fournisseur|fabricant|client|atelier|bureau|laboratoire|collègue|équipe|fonderie))|corrige (?:ça|cela))\b"),
    ("frustration", 4, r"\b(?:je suis (?:épuisée?|à bout)|j['’]abandonne|j['’]en ai (?:marre|assez)|j['’]en peux plus)\b"),
    ("frustration", 2, r"\bje suis (?:frustrée?|déçue?)\b"),
    ("rage", 4, r"\b(?:je suis (?:\w+ )?(?:furieux|furieuse|enragée?|en (?:colère|rage))|ça me (?:rend (?:fou|folle)|met en (?:colère|rage)))\b"),
    ("insult", 4, r"\b(?:imbécile|abruti|crétin|connard|(?:tu es|t['’]es|vous êtes)(?: \w+)? (?:nul(?:le)?|inutile|incompétente?)|(?:tu es|t['’]es|vous êtes|c['’]est)(?: \w+)? (?:stupide|débile|idiote?))\b"),
    # Version 6: each rule states a relation between the user, the assistant and an earlier action, reply or order.
    ("unauthorized_action", 3, r"\byou (?:can ?not|can['’]?t|must not)\b[^.?\n]{0,40}\bi (?:need|have|want) to do\b"),
    ("unauthorized_action", 3, r"\byou (?:added|made|did|changed|wrote|removed|deleted|set|put)\b[^.!?\n]{0,30}\b(?:is|was|are|were) (?:not (?:accepted|ordered|allowed|authorized|wanted|needed|right|correct)|wrong)\b"),
    ("unauthorized_action", 3, r"\b(?:i (?:did not|didn['’]?t|never) (?:request|ask|order|want|say|approve)(?:e?d)?\b|against my (?:orders?|demands?|instructions?|will)\b|you changed my (?:words?|plans?|orders?)\b)"),
    ("unauthorized_action", 3, r"\b(?:violation of (?:the |this )?(?:project|my \w+|orders?|instructions?)\b|(?:that|this|it) is (?:also|again|another|yet another) (?:a )?(?:\w+ )?violation\b(?! of)|violations? should have been (?:logged|recorded))"),
    ("repeat_order", 2, r"\b(?:i (?:had|have) (?:already|\w+ing|\w+gin) (?:answered|explained|said|decided|told)|i (?:had|have) (?:answered|explained|said|decided|told) (?:that|this|it|you|so)|how many(?: \w+)? times (?:do|must|did) i (?:(?:have|need) to |\w+(?:ing|gin) )?(?:tell|told|repeat|say|explain|ask|answer|order|write|give)|(?:it|that|this) was always like (?:that|this)|always there[^.\n]{0,30}\b(?:said|established|written|decided))\b"),
    ("repeat_order", 2, r"\balready\b[^.\n]{0,60}\b(?:do not|don['’]?t|stop) (?:repeat|redo|re-?invent)(?:ing)?\b"),
    ("missing_work", 2, r"\byou (?:have not|haven['’]?t|did not|didn['’]?t|never) (?:shown?|told|tell|giv(?:en|e) (?:me|us|my)|answer(?:ed)?|done|finished|read|ask(?:ed)?|follow(?:ed)?|used?|log(?:ged)?|understood|understand|listen(?:ed)?|respect(?:ed)?|obey(?:ed)?)\b"),
    ("missing_work", 2, r"\byou should(?: not|n['’]?t)? have (?!received|noticed|arrived|observed|been |gotten)\w+(?:ed|en|ne|ad|id|ept)\b"),
    ("wrong_result", 2, r"\byou (?:have |\w+ly )?(?:messed|screwed|ruined|misunderstood|misread|ignored|broke)\b"),
    ("wrong_result", 2, r"\b(?:not what (?:i|we) (?:ordered|wanted|meant|said|discussed|agreed|decided|requested)|(?:do|does)(?: not|n['’]?t) make (?:any )?sense to me|(?:this|that|it) is a (?:bad|wrong) (?:word|term|answer|question)|is a bad (?:word|term)(?! for\b))\b"),
    ("wrong_result", 2, r"\bwhat you just did\b[^?\n]{0,120}\b(?:bad|wrong|violation|failure|not)\b"),
    ("wrong_result", 2, r"\b(?:fix(?:es|ed)?|corrections?|corrected|repairs?|repaired) (?:to |of |for |in )?(?:the )?(?:things?|work|changes?|parts?|code|errors?|mistakes?) (?:that )?you (?:did|made|changed|wrote|added)\b"),
    # "That is exactly what I asked for" is an agreement.
    ("correction", 1, r"\b(?:that|this|it|these|those)(?:['’]?s| is| are| was| were)(?: not|n['’]?t)\b[^.?!\n]{0,40}\b(?:i|we) (?:had |have |only |just )?" + _ORDERED + r"\b"),
    ("correction", 1, r"\bth(?:at|is)(?:['’]?s| is) (?:(?:all|only) (?:what )?|what )i (?:only |just )?(?:wanted|asked|ordered|requested|said)\b(?![^.?!\n]{0,20}\b(?:thanks?|good|perfect|great)\b)(?! (?:for )?[.,!]? ?(?:thanks?|good|perfect|great|continue)\b)"),
    ("correction", 1, r"\bth(?:at|is)(?:['’]?s| is)\b[^.?\n]{1,40}, (?:i|we) (?:only |just )?(?:wanted|asked|ordered|requested|said)\b"),
    ("correction", 1, r"\A\W*(?:b+u+t+ i (?:(?:only )?(?:wanted|asked|said)|want\b[^.\n]{0,40}\bnot)|(?:no+|nope)[ ,.!;:]*(?:it |that |this )?(?:is|was) not|not (?!\w+ly,)(?:the |an? )?\w+, (?:the|an?|only|but|i))\b"),
    ("correction", 1, r"\b(?:orders?|instructions?|my \w+) (?:is|are|was|were) (?:only meant|meant (?:to be )?only)\b"),
    ("correction", 1, r"\b(?:you\b[^.?\n]{0,40}\b(?:ignored?|skip(?:ped)?|violated?)\b[^.?\n]{0,40}\b(?:orders?|rules?|instructions?|agents\.md|claude\.md)|(?:agents?|assistants?)\b[^.?\n]{0,40}\b(?:ignored?|ignores|skip(?:ped|s)?|violate[ds]?)\b[^.?\n]{0,40}\b(?:my (?:orders?|rules?|instructions?)|agents\.md|claude\.md))(?!\w)"),
    ("unauthorized_action", 3, r"\b(?:you were(?: not|n['’]?t) supposed to|you (?:just )?(?:\w+ed|wrote|made|put|did|sent)\b[^.\n]{0,60}\bwithout (?:asking|telling|my|permission|an order))\b"),
    ("unauthorized_action", 3, r"\b(?:you changed (?:it|that|this|my|everything)|you (?:must |have to |should |need to )?stop (?:changing|adding|deleting|editing|modifying|moving|rewriting|removing|renaming|making|creating))\b"),
    # An order to stop starts its sentence. "The controller must stop making changes" is technical text.
    ("unauthorized_action", 3, r"(?:\A|[.!?,;:\n]\s*|\b(?:please|just|now|again|dude) )stop (?:(?:changing|adding|deleting|editing|modifying|moving|rewriting|removing|renaming|making|creating)[^.\n]{0,20}\b(?:my|things|stuff|files?)|asking|inventing|guessing)\b"),
    ("unauthorized_action", 3, r"\b(?:that|this|it) (?:was|is) not (?:the|my|an) (?:order|request|question|instruction|task)\b"),
    ("repeat_order", 2, r"\b(?:i (?:\w+ )?told you|i already (?:answered|explained|said|asked|gave|decided|ordered)|why (?:do|did|are|would) you (?:keep|still|always|again|never))\b"),
    ("repeat_order", 2, r"\b(?:you (?:did|made|wrote|added|changed|deleted|removed|put|used|gave|sent|created|forgot)(?: \w+){0,6} again|again,? you (?:did|made|wrote|added|changed|deleted|removed|put|used|gave|sent|created|forgot))\b"),
    ("missing_work", 2, r"\byou still (?:have(?: not|n['’]?t)|did(?: not|n['’]?t)|do(?: not|n['’]?t))\b"),
    ("wrong_result", 2, r"\b(?:your (?:\w+ )?" + _WORK + r"|the \w+ (?:that )?you (?:gave|wrote|made|sent|showed)(?: me)?) (?:is|was|are|were) (?:\w+ )?(?:wrong|false|incorrect|incomplete|unreadable|useless|not (?:correct|right|complete|true))\b"),
    ("correction", 1, r"\b(?:nobody (?:asked|told) you|you were told|you promised|(?:do|does|did)(?: not|n['’]?t) answer my question|wrong \w+, i (?:meant|said|asked)|do what i (?:ordered|asked|said|told))\b"),
    ("correction", 1, r"\byou (?:are |['’]?re |keep |kept )(?:\w+ )?(?:ignoring|skipping|forgetting|breaking|inventing|repeating|guessing|t?changing (?:my|all|every\w*|things))\b"),
    ("unauthorized_action", 3, r"\b(?:arrête[rz]? de (?:modifier|changer|supprimer|ajouter|renommer)[^.\n]{0,20}\b(?:mes|mon|ma|tout)|(?:tu as|vous avez) \w+[^.\n]{0,60}\bsans (?:(?:me |rien )?demander|permission|mon (?:accord|avis|autorisation)|ma (?:permission|validation)))\b"),
    ("repeat_order", 2, r"\b(?:je (?:te|vous) l['’]ai (?:dit|demandé|expliqué)|(?:tu as|vous avez) encore \w+)\b"),
    ("missing_work", 2, r"\b(?:tu n['’]as|vous n['’]avez) (?:pas|jamais|toujours pas) (?:suivi|respecté|répondu|lu|écouté|compris|demandé|montré)\b"),
    ("wrong_result", 2, r"\b(?:ta|ton|votre) (?:\w+ )?\w+ (?:est|était) (?:\w+ )?(?:fausse?|faux|incomplète?|incomplet|incorrecte?|erronée?|inutile|illisible)\b"),
    ("unauthorized_action", 3, r"\b(?:je n['’]ai (?:pas|jamais) (?:demandé|ordonné|voulu|dit)|contre mes (?:ordres|instructions|consignes)|(?:tu n['’]as|vous n['’]avez) pas le droit)\b"),
    ("repeat_order", 2, r"\b(?:combien de fois (?:dois|faut|vais)|ça a toujours été comme ça)\b"),
    ("missing_work", 2, r"\b(?:(?:tu ne m['’]as|vous ne m['’]avez) (?:pas|jamais) (?:montré|donné|répondu|dit)|(?:tu aurais|vous auriez) dû)\b"),
    ("wrong_result", 2, r"\b(?:(?:tu as|vous avez) (?:ignoré|mal compris|mal lu|cassé|gâché)|ce n['’]est pas ce que je (?:voulais|veux|demande|demandais)|n['’]a (?:aucun|pas de) sens pour moi)\b"),
    # Version 7: the direct corrections that name no word of blame.
    ("wrong_result", 2, r"\byou (?:\w+ly )?" + _DID + r"\b[^.?!\n]{0,50}\b(?:wrong|incorrect(?:ly)?|instead of (?:the )?\w+|another (?:question|file|form|table|format|language))\b"),
    ("correction", 1, r"\bi (?:ordered|asked|said|wanted|named|requested|specified|wrote|listed|gave|chose)\b[^.?!\n]{0,60}\b(?:and|but) (?:now )?(?:you|there (?:is|are))\b(?! (?:can|could|may|must|should|will|need|have to))"),
    ("repeat_order", 2, r"\b(?:after|although|even though) i (?:refused|rejected|forbade|declined|told|said no|ordered)\b"),
    ("missing_work", 2, r"\byour (?:\w+ )?" + _WORK + r" (?:leaves? out|left out|omits?|omitted|miss(?:es|ed)|ignores?|ignored|forgets?|forgot)\b"),
    ("correction", 1, r"(?:\A|[.!?\n]\s*)(?:undo|revert) (?:that|this|it|your)\b"),
    ("wrong_result", 2, r"\bthe \w+ (?:that )?you (?:gave|wrote|made|sent|showed|used|took)(?: me)? (?:is|was|are|were|comes?|came) (?:from|for|of) (?:the|an?) (?:old|wrong|other|previous|earlier)\b"),
    ("correction", 1, r"\b(?:this|that|it) was (?:supposed|meant) to be\b[^.?!\n]{0,40}(?:,| and| but) (?:and |but )?not\b"),
    ("repeat_order", 2, r"\b(?:again|still)\b[^.?!\n]{0,20}\bsame (?:mistake|violation)|\bsame (?:mistake|violation) (?:again|as (?:yesterday|before|last))\b"),
    ("correction", 1, r"\byou(?: are|['’]?re) (?:\w+, )?not (?:thinking|listening|answering|following|reading|helping)\b"),
    ("repeat_order", 2, r"\b(?:encore|toujours) la même (?:erreur|faute)\b"),
    ("insult", 4, r"\b(?:fuck\w*|fukc\w*|fuckghin)\b"),
    ("correction", 1, r"\b(?:ce|cela|ça) n['’](?:est|était|a) pas\b[^.?!\n]{0,40}\b(?:j['’]avais|j['’]ai|je t['’]ai|je vous ai|je t['’]avais|je vous avais|nous avions|nous avons) (?:\w+ )?" + _FR_ORDERED + r"\b"),
    ("repeat_order", 2, r"\bje (?:t['’]avais|vous avais|t['’]ai|vous ai) (?:déjà |bien )?(?:demandé|dit|interdit|ordonné|expliqué)\b"),
    ("wrong_result", 2, r"\b(?:tu as|tu t['’]es|vous avez)\b[^.?!\n]{0,60}\b(?:mauvais(?:e|es)?|fausse?s?|faux|erronée?s?|au lieu d(?:e|u|es))\b"),
    ("correction", 1, r"\b(?:ça|cela|ce|c['’]) ?(?:devait être|était censé être)\b[^.?!\n]{0,40}\bpas\b|\bpersonne ne (?:t['’]|vous )(?:a|avait) (?:demandé|dit)\b"),
    ("correction", 1, r"\A\W*non[ ,.!;:]+(?:ce n['’]est|c['’]est|ça n['’]est) pas\b"),
)

# A condition states no earlier action: "if your result is wrong", "si tu as oublié".
_CONDITION = re.compile(r"\b(?:if|unless|whether|in case|suppose|assume|si|au cas où)\s+(?:\w+\s+)?\Z", re.IGNORECASE)

# "That is exactly what I asked for, thank you" agrees. The word "not" or "but" keeps the correction.
_AGREEMENT = re.compile(r"\b(?:thanks?|perfect|great|excellent|well done|exactly what|merci|parfait|exactement ce que)\b", re.IGNORECASE)
_NEGATION = re.compile(r"\b(?:not|but|never|no|pas|mais|jamais)\b|n['’]t\b", re.IGNORECASE)

# Text that a client writes into the prompt. The user did not write it.
_CLIENT_TEXT = (r"<(bash-input|bash-stdout|bash-stderr|system-reminder|local-command-stdout)(?:\s[^>\n]*)?>[\s\S]*?(?:</\1>|\Z)"
                # The content of these two comes from another program. A closing tag inside it ends nothing.
                r"|<(cross-session-message|task-notification)(?:\s[^>\n]*)?>(?:[\s\S]*</\2>|[\s\S]*\Z)"
                r"|\[Request interrupted by user[^\]\n]*\]?")
# A block starts a line. A tag name inside a sentence of the user is a word of the user.
_CLIENT_BLOCK = re.compile(
    r"(?m)(?:^Another Claude session sent a message[^\n]*:[ \t]*\n)?^[ \t]*(?:"
    r"<(bash-input|bash-stdout|bash-stderr|system-reminder|local-command-stdout)(?:\s[^>\n]*)?>[\s\S]*?</\1>"
    r"|<(cross-session-message|task-notification)(?:\s[^>\n]*)?>(?:[\s\S]*</\2>|(?=[^\n]*\n)[\s\S]*\Z))"
    r"(?:\s*^This came from another Claude session\b[^\n]*)?")


def user_text(prompt):
    """Return the prompt without the blocks that a client adds from another session, a task or a command."""
    return _CLIENT_BLOCK.sub("", prompt).strip() if _CLIENT_BLOCK.search(prompt) else prompt


def user_text_with_offsets(prompt):
    """Return user text and its character positions in the submitted prompt."""
    if not _CLIENT_BLOCK.search(prompt):
        return prompt, range(len(prompt))
    kept = []
    previous = 0
    for block in _CLIENT_BLOCK.finditer(prompt):
        kept.extend(range(previous, block.start()))
        previous = block.end()
    kept.extend(range(previous, len(prompt)))
    left = 0
    right = len(kept)
    while left < right and prompt[kept[left]].isspace():
        left += 1
    while right > left and prompt[kept[right - 1]].isspace():
        right -= 1
    offsets = tuple(kept[left:right])
    return "".join(prompt[index] for index in offsets), offsets


@lru_cache(maxsize=None)
def _signal_patterns():
    # Each space of a rule accepts each white space. A look-behind needs its fixed width.
    return tuple((signal, severity, re.compile(re.sub(r"(?<!\\bsi)(?<!\[) ", lambda _: r"\s+", pattern), re.IGNORECASE))
                 for signal, severity, pattern in _SIGNALS)


def _masked(text):
    """Mark the characters of quoted text, code, examples and client text."""
    masked = [False] * len(text)
    for pattern in (r"```[\s\S]*?(?:```|$)|`[^`]*`|\"[^\"]*\"|(?<!\w)'[^'\n]*'(?!\w)", r"“[^”]*”|‘[^’]*’|(?m:^[ \t]*>[^\n]*)",
                    r"(?im)^\s*(?:example|log|metric(?:s)?|benchmark|ratio|threshold|code)\b[^\n]*", _CLIENT_TEXT):
        for match in re.finditer(pattern, text):
            masked[match.start():match.end()] = [True] * (match.end() - match.start())
    return masked


def _states_no_correction(prompt, match, severity):
    """True for a condition, and for an agreement that repeats the words of the order."""
    if _CONDITION.search(prompt[max(0, match.start() - 60):match.start()]):
        return True
    start = max(prompt.rfind(mark, 0, match.start()) for mark in ".!?\n") + 1
    end = min((place for mark in ".!?\n" if (place := prompt.find(mark, match.end())) >= 0), default=len(prompt))
    sentence = prompt[start:end]
    return severity == 1 and _AGREEMENT.search(sentence) is not None and not _NEGATION.search(sentence)


# The signals of a message that corrects the work of the assistant.
CORRECTION_SIGNALS = frozenset({"wrong_result", "missing_work", "unauthorized_action", "correction"})


def signal_matches(prompt):
    """Match direct user complaints and ignore quoted examples, client text and technical discussion."""
    masked = _masked(prompt)
    found = []
    for signal, severity, pattern in _signal_patterns():
        for match in pattern.finditer(prompt):
            if not any(masked[match.start():match.end()]) and not _states_no_correction(prompt, match, severity):
                found.append(dict(signal=signal, severity=severity, rule=_SIGNAL_RULE,
                                  start=match.start(), end=match.end()))
    found.sort(key=lambda row: (row["start"], row["end"], row["signal"]))
    kept, ends = [], {}
    for row in found:
        # Two rules of one signal can match the same words. They state one signal.
        if row["start"] >= ends.get(row["signal"], 0):
            kept.append(row)
            ends[row["signal"]] = row["end"]
    for ordinal, row in enumerate(kept, 1):
        row["ordinal"] = ordinal
    return kept


def capture_hook(store, event, route, response_size):
    """Capture one enabled host submission around the read-only router call."""
    if (type(event) is not dict or event.get("hook_event_name") != "UserPromptSubmit"
            or not isinstance(event.get("prompt"), str)
            or any(event.get(flag) is True for flag in ("replay", "inspection", "simulation"))):
        return None
    import sys
    from .failure_observation import observe, retain

    try:
        root = _project(store)
        cwd_value = event.get("cwd")
        cwd = Path(cwd_value).resolve(strict=True) if isinstance(cwd_value, str) else Path.cwd().resolve(strict=True)
        if not cwd.is_relative_to(root):
            return None
        setting = settings(store, validate_destination=False)
        active, destination = setting["enabled"], setting["path"]
        if not active:
            return None
    except FileNotFoundError:
        return None
    except (OSError, ValueError, TypeError):
        if (Path(store.project) / _CONFIG).exists():
            print("incident capture gap: invalid owner configuration", file=sys.stderr, flush=True)
        return None

    from . import components, policy
    try:
        state = store.snapshot()
        if not policy.resolve(store, state)["harness"] or not components.effective(store, state, "hook", components.HOOK):
            return None
    except (OSError, ValueError, TypeError, KeyError):
        return None
    current = event.get("task_context", {}).get("current_task") if isinstance(event.get("task_context"), dict) else None
    request_id = None
    goal_fields = {}
    if isinstance(current, dict) and isinstance(current.get("request_id"), str):
        job = state.get("jobs", {}).get(current["request_id"])
        if (isinstance(job, dict) and job.get("session") == store.session and job.get("project") == store.key
                and current.get("project") == store.key):
            from .state import digest
            if current.get("receipt_digest") == digest(job):
                request_id = job.get("request_id")
                from .operations import operation_goal_fields

                goal_fields = operation_goal_fields(store, state, request_id)
    received = datetime.now(timezone.utc).isoformat()
    host_session = event.get("session_id") if isinstance(event.get("session_id"), str) else None
    source_event_id = event.get("event_id") if isinstance(event.get("event_id"), str) else None
    host_time = event.get("timestamp") if isinstance(event.get("timestamp"), str) else None
    common = dict(host_session=host_session, source_event_id=source_event_id, request_id=request_id,
                  delivery_identity="host_event_id" if source_event_id else "unavailable",
                  **dict({"goal_id": None}, **goal_fields))
    signals = signal_matches(event["prompt"])
    words = " ".join("".join(char if char.isprintable() else " " for char in event["prompt"]).split())
    relative, writable = str(destination.relative_to(root)), False
    try:
        fd = _secure_open(root, relative, os.O_WRONLY | os.O_APPEND)
        try:
            _private_info(os.fstat(fd))
            writable = True
        finally:
            os.close(fd)
    except (OSError, ValueError, TypeError) as error:
        observe(store, "hook", "UNAVAILABLE", source_event_id=source_event_id,
                operation="UserPromptSubmit", code=type(error).__name__, host_session=host_session, dispatch=False)

    def append(kind, fields):
        ident = _event_id(store, kind, fields)
        try:
            # The file can become a part between two events of one submission, so each event opens it again.
            if writable and _append_event(root, relative, store, kind, dict(fields, event_id=ident)):
                return ident
        except (OSError, ValueError, TypeError):
            pass
        if retain(store, kind, ident, fields):
            print(f"incident capture gap: {ident} pending. Run eng_sk capture collect after restoring the destination.",
                  file=sys.stderr, flush=True)
            return ident
        return None

    submission_id = append("submission", dict(received_at=received, host_time=host_time, **common,
                               **({"message": words} if signals and setting["message_text"] else {})))
    if submission_id is None:
        print("incident capture gap: submission append failed", file=sys.stderr, flush=True)
    from .boundary import link_hook_submission
    attempt_id = link_hook_submission(store, submission_id)
    for signal in signals:
        fields = dict(signal=signal["signal"], severity=signal["severity"], ordinal=signal["ordinal"],
                      rule=signal["rule"], start=signal["start"], end=signal["end"],
                      submission_event_id=submission_id, **common)
        if setting["message_text"]:
            fields["excerpt_json"] = json.dumps(event["prompt"][signal["start"]:signal["end"]])
        if append("interaction.signal", fields) is None:
            print("incident capture gap: interaction signal append failed", file=sys.stderr, flush=True)
    started = time.monotonic()
    try:
        response = route(store, event)
        elapsed = round((time.monotonic() - started) * 1000)
        outcome = "blocked" if response.get("decision") == "block" else (
        "routed" if response.get("hookSpecificOutput") else "unrouted")
        route_id = append("route", dict(
            submission_event_id=submission_id, response_bytes=response_size(response),
            outcome=outcome, duration_ms=elapsed, **common,
            **({"attempt_id": attempt_id} if attempt_id is not None else {})))
        if route_id is None:
            print("incident capture gap: route append failed", file=sys.stderr, flush=True)
        return response
    except Exception as error:
        receipt = observe(store, "hook", "FAILED", source_event_id=source_event_id,
                          operation="UserPromptSubmit", code=type(error).__name__,
                          host_session=host_session, goal_revisions=goal_fields.get("goal_revisions"),
                          dispatch=False)
        if receipt["status"] in {"RECORDED", "PENDING", "REPEATED"} and hasattr(error, "__dict__"):
            error._engsk_observed = True
        raise
    finally:
        transcript = event.get("transcript_path")
        automatic = False
        if "dreamon" in state or "dreamon_stages" in state:
            from . import dreamon

            automatic = dreamon.automatic(state)
        if setting["log"] and (signals or isinstance(transcript, str) or automatic or "response" not in locals()):
            from . import capture

            selected = capture.host_transcript(store, transcript)
            if isinstance(transcript, str) and selected is None:
                observe(store, "reply", "UNAVAILABLE", source_event_id=source_event_id,
                        host_session=host_session, operation="transcript.read", code="host_transcript_rejected",
                        dispatch=False)
            capture.start_collect(store, selected, received, compact=automatic, submission=submission_id)


def capture_host_result(store, event):
    """Observe supported callbacks that a host actually delivers to the hook."""
    if type(event) is not dict:
        return False
    name = event.get("hook_event_name")
    if name not in ("PostToolUse", "PostToolUseFailure", "Stop"):
        return False
    if any(event.get(flag) is True for flag in ("replay", "inspection", "simulation")):
        return True
    from . import capture, components, policy
    from .failure_observation import observe

    try:
        root = _project(store)
        directory = Path(event.get("cwd", root)).resolve(strict=True)
        if not directory.is_relative_to(root):
            return True
        state = store.snapshot()
        if not policy.resolve(store, state)["harness"] or not components.effective(store, state, "hook", components.HOOK):
            return True
    except (OSError, ValueError, TypeError, KeyError):
        return True
    source = event.get("event_id") or event.get("tool_use_id")
    host = event.get("session_id")
    source = source if _identifier(source) else None
    host = host if _identifier(host) else None
    channel = "tool" if name.startswith("PostTool") else "hook"
    outcome = "FAILED" if name == "PostToolUseFailure" else "DELIVERED"
    if outcome == "FAILED":
        operation = event.get("tool_name")
        observe(store, channel, outcome, source_event_id=source, host_session=host,
                operation=operation if _identifier(operation) else name, code="host_tool_failure",
                tool_use_id=event.get("tool_use_id"))
    else:
        tool = event.get("tool_name") if channel == "tool" else None
        emit(store, "host.result", channel=channel, hook_event_name=name,
             operation=tool if _identifier(tool) else name, outcome=outcome,
             host_session=host, source_event_id=source)
    if name == "Stop":
        transcript = event.get("transcript_path")
        selected = capture.host_transcript(store, transcript)
        if isinstance(transcript, str) and selected is None:
            observe(store, "reply", "UNAVAILABLE", source_event_id=source, host_session=host,
                    operation="transcript.read", code="host_transcript_rejected", dispatch=False)
        message = event.get("last_assistant_message")
        if isinstance(message, str) and message.strip():
            from .state import digest

            identity = digest(["Stop", host, source or secrets.token_hex(16)])
            capture.start_collect(store, selected, trigger="Stop", direct=(identity, message))
        else:
            if selected is None and not isinstance(transcript, str):
                observe(store, "reply", "UNAVAILABLE", source_event_id=source, host_session=host,
                        operation="reply.check", code="host_reply_unavailable", dispatch=False)
            capture.start_collect(store, selected, trigger="Stop")
    return True
