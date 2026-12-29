"""Owner-local observations and replay for improvement statistics."""

from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timezone
import errno
import fcntl
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile
import zlib

from .checks import check_warning
from .state import unique_object

EVENT_DIRECTORY = "wave-events"
PRIMARY = Path("_local") / EVENT_DIRECTORY
FALLBACK = Path("tmp") / EVENT_DIRECTORY
METRICS = (
    "elapsed_seconds", "request_wire_bytes", "prompt_wire_bytes", "response_wire_bytes",
    "encoded_input_bytes", "encoded_output_bytes", "input_tokens",
    "cached_tokens", "output_tokens", "calls", "cpu_seconds",
    "peak_memory_bytes", "disk_read_bytes", "disk_write_bytes", "cost",
)
PACK = re.compile(r"wave-\d{4}-\d{2}-\d{2}\.jsonl\.gz")       # the receipts of one finished UTC day
PACK_LOCK = "pack.lock"
DAMAGE = (OSError, OverflowError, TypeError, ValueError, KeyError, RecursionError, AttributeError, EOFError, zlib.error)
IDENTITY = ("project", "kind", "attempt_id", "producer", "request_id", "thread", "scope")


def _encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _now():
    return datetime.now(timezone.utc).isoformat()


def _time(value):
    if type(value) in (float, int):
        return datetime.fromtimestamp(value, timezone.utc)
    instant = datetime.fromisoformat(value)
    if instant.utcoffset() is None:
        raise ValueError("wave event time requires a timezone")
    return instant.astimezone(timezone.utc)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _check(event):
    if event.get("version") != 1 or not all(_text(event.get(key)) for key in ("event_id", "kind", "producer", "project")):
        raise ValueError("wave event requires version, event ID, producer, project and kind")
    for key in ("attempt_id", "request_id", "thread", "consumer", "corrects"):
        if event.get(key) is not None and not _text(event[key]):
            raise ValueError(f"{key} requires a nonempty string")
    recorded = _time(event["recorded_at"])
    bounds = [_time(event[key]) for key in ("started_at", "ended_at") if event.get(key) is not None]
    if bounds != sorted(bounds) or any(value > recorded for value in bounds):
        # TODO: the code after this check must handle the missing value
        check_warning(False, "wave event times must be ordered and no later than its receipt")
    if event.get("goals") is not None:
        goals = event["goals"]
        if not isinstance(goals, dict) or not all(_text(key) and _text(value) for key, value in goals.items()):
            raise ValueError("goals requires original goal IDs and their revisions")
    if not isinstance(event["metrics"], dict):
        raise ValueError("wave event metrics require an object")
    for key, metric in event["metrics"].items():
        if not isinstance(metric, dict) or not _text(key):
            raise ValueError("wave observation requires a metric name and object")
        for label in ("basis", "status"):
            if metric.get(label) is not None and not _text(metric[label]):
                raise ValueError(f"{key} requires a text {label}")
        value = metric.get("value")
        if value is None:
            continue
        if (type(value) not in (int, float) or value < 0 or type(value) is float and not math.isfinite(value)
                or not all(_text(metric.get(field)) for field in ("unit", "source"))):
            raise ValueError(f"{key} requires a finite nonnegative value, unit and source")


def _folder(root, relative, create=False):
    place = root
    for part in relative.parts:
        place /= part
        if create:
            place.mkdir(mode=0o700, exist_ok=True)
        info = place.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
            raise ValueError(f"{relative} requires owner-controlled directories")
    info = place.stat()
    if info.st_mode & 0o077:
        raise ValueError(f"{relative} requires a private directory")
    return place


def _stable_name(record):
    return f"observation-{_digest(_subject(record))}.json"


@contextmanager
def _opened(path):
    """Open one owner-private regular file."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("wave event requires an owner-private regular file")
        yield stream


def _record(name, data):
    """Check the bytes of one receipt against its file name."""
    value = json.loads(data, object_pairs_hook=unique_object)
    if name.startswith("observation-"):
        event = value["event"]
        receipt_digest = _digest(_encode(event))
        if name != _stable_name(event) or value["digest"] != receipt_digest:
            raise ValueError("wave observation identity or receipt digest differs")
    else:
        event = value
        receipt_digest = _digest(data)
        if name.removesuffix(".json") != receipt_digest:
            raise ValueError("wave event digest does not match its filename")
    _check(event)
    return event, receipt_digest


def _read_record(path):
    with _opened(path) as stream:
        data = stream.read()
    return _record(path.name, data)


def _packed(path):
    """Yield the file name and the bytes of each receipt of a packed day. The names stand in reverse order, so each name of
    `capture(once=True)` (`observation-...`) comes before the other ones."""
    with _opened(path) as stream, gzip.open(stream) as lines:
        for line in lines:
            row = json.loads(line, object_pairs_hook=unique_object)
            yield row["name"], row["data"].encode("utf-8")


def _packs(folder):
    return sorted(path for path in folder.iterdir() if PACK.fullmatch(path.name))


def _packed_observation(folder, name):
    """Return the packed receipt with this name, or None."""
    for path in reversed(_packs(folder)):
        try:
            for found, data in _packed(path):
                if not found.startswith("observation-"):
                    break
                if found == name:
                    return _record(name, data)[0]
        except DAMAGE:
            continue        # `replay` names the damaged file.
    return None


def _sync(folder):
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def pack(project_root, before=None):
    """Put the receipts of each finished UTC day into one file `wave-DATE.jsonl.gz` and remove the single files.

    The date is the UTC date of the file time. `before` is the first date that stays as single files, today by default. Each
    line holds the name and the exact bytes of one file. The program writes the new file, reads it back, compares each digest
    and removes a single file last. A damaged receipt stays as a single file. `replay` reads both forms."""
    root = Path(project_root).resolve(strict=True)
    before = before or datetime.now(timezone.utc).date()
    result = dict(days=0, files=0, bytes_before=0, bytes_after=0, errors=[])
    for relative in (PRIMARY, FALLBACK):
        try:
            _pack_folder(_folder(root, relative), relative, before, result)
        except FileNotFoundError:
            continue
        except DAMAGE as error:
            result["errors"].append(f"{relative}: {error}")
    return result


def _pack_folder(folder, relative, before, result):
    lock = os.open(folder / PACK_LOCK, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("another program packs this folder") from None
        days = defaultdict(list)
        for path in folder.iterdir():
            if path.name.startswith("wave-") and path.suffix == ".part":
                path.unlink()       # The rest of a stopped call. The lock shows that no other call uses it.
            elif path.suffix == ".json":
                day = datetime.fromtimestamp(path.lstat().st_mtime, timezone.utc).date()
                if day < before:
                    days[day].append(path)
        for day, paths in sorted(days.items()):
            try:
                _pack_day(folder, folder / f"wave-{day}.jsonl.gz", paths, result)
            except DAMAGE as error:
                result["errors"].append(f"{relative}/wave-{day}.jsonl.gz: {error}")
    finally:
        os.close(lock)


def _pack_day(folder, target, paths, result):
    kept = dict(_packed(target)) if target.exists() else {}     # a file of this day can arrive after its first pack
    present = target.stat().st_size if kept else 0
    singles, rows = [], dict(kept)
    for path in paths:
        try:
            with _opened(path) as stream:
                info, data = os.fstat(stream.fileno()), stream.read()
            _record(path.name, data)
            data.decode("utf-8")
        except DAMAGE as error:
            result["errors"].append(f"{path.name}: {error}")
            continue
        if rows.setdefault(path.name, data) == data:
            singles.append((path, info))
    if not singles:
        return
    if rows != kept:
        part = None
        try:
            with NamedTemporaryFile(dir=folder, prefix="wave-", suffix=".part", delete=False) as stream:
                part = Path(stream.name)
                with gzip.GzipFile(filename="", fileobj=stream, mode="wb", mtime=0) as packed:
                    for name in sorted(rows, reverse=True):
                        packed.write(_encode(dict(name=name, data=rows[name].decode("utf-8"))) + b"\n")
                stream.flush()
                os.fsync(stream.fileno())
            if {name: _digest(data) for name, data in _packed(part)} != {name: _digest(data) for name, data in rows.items()}:
                raise ValueError("the packed file holds other bytes")
            os.replace(part, target)
            _sync(folder)
        finally:
            if part is not None:
                part.unlink(missing_ok=True)
    result["days"] += 1
    result["bytes_after"] += target.stat().st_size - present
    for path, info in singles:
        now = path.lstat()
        if (now.st_ino, now.st_size, now.st_mtime_ns) == (info.st_ino, info.st_size, info.st_mtime_ns):
            path.unlink()
            result["files"] += 1
            result["bytes_before"] += info.st_size
    _sync(folder)


def _write(root, relative, record, *, once=False):
    folder = _folder(root, relative, create=True)
    data = _encode(record)
    if once:
        target = folder / _stable_name(record)
        data = _encode(dict(event=record, digest=_digest(data)))
    else:
        target = folder / f"{_digest(data)}.json"
    part = None
    try:
        with NamedTemporaryFile(dir=folder, suffix=".part", delete=False) as stream:
            part = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(part, target)
        except FileExistsError:
            _read_record(target)
        _sync(folder)
    finally:
        if part is not None:
            part.unlink(missing_ok=True)
    return str(target.relative_to(root))


def capture(project_root, kind, *, event_id, attempt_id=None, producer, consumer=None,
            request_id=None, thread=None, goals=None, contract=None, scope=None,
            started_at=None, ended_at=None, outcome=None, error=None, metrics=None,
            source=None, corrects=None, model=None, effort=None, caller=None,
            actual_use=None, independent_check=None, intervention=None, effect=None, once=False):
    """Persist metadata at an observed boundary. Capture failure never stops its producer."""
    try:
        root = Path(project_root).resolve(strict=True)
        record = dict(version=1, project=str(root), kind=kind, event_id=event_id, attempt_id=attempt_id,
                      producer=producer, consumer=consumer, request_id=request_id, thread=thread, goals=goals,
                      contract=contract, scope=scope, started_at=started_at, ended_at=ended_at, outcome=outcome,
                      error=error, metrics={} if metrics is None else metrics, source=source, corrects=corrects,
                      model=model, effort=effort, caller=caller, actual_use=actual_use,
                      independent_check=independent_check, intervention=intervention, effect=effect,
                      recorded_at=_now())
        _check(record)
        _encode(record)
    except (OSError, OverflowError, TypeError, ValueError, RecursionError, AttributeError) as failure:
        return dict(status="UNAVAILABLE", event_id=event_id, capture_error=str(failure))
    if once:
        for location in (PRIMARY, FALLBACK):
            try:
                existing = _folder(root, location) / _stable_name(record)
                try:
                    earlier, _ = _read_record(existing)
                except FileNotFoundError:
                    earlier = _packed_observation(existing.parent, existing.name)
                    if earlier is None:
                        continue
            except (OSError, OverflowError, ValueError, TypeError, KeyError, RecursionError, AttributeError):
                continue
            return dict(status="RECORDED", event_id=event_id, path=str(existing.relative_to(root)),
                        capture_errors=earlier.get("capture_errors", []))
    problems = []
    for path in (PRIMARY, FALLBACK):
        try:
            if problems:
                record["capture_errors"] = problems.copy()
            location = _write(root, path, record, once=True) if once else _write(root, path, record)
            return dict(status="RECORDED", event_id=event_id, path=location, capture_errors=problems)
        except (OSError, OverflowError, ValueError, TypeError, KeyError, RecursionError, AttributeError) as failure:
            name = type(failure).__name__
            problems.append(dict(path=str(path), reason=str(failure),
                                 code=errno.errorcode.get(failure.errno) if isinstance(failure, OSError) else None,
                                 error_class=name if type(failure).__module__ == "builtins" else "Exception"))
    return dict(status="UNAVAILABLE", event_id=event_id, capture_errors=problems)


def replay(project_root):
    """Read each receipt once, from its single file or from its packed day. A packed receipt keeps the path of its single file."""
    root = Path(project_root).resolve(strict=True)
    records, unreadable = [], []
    for relative in (PRIMARY, FALLBACK):
        found, faults, gone = {}, {}, {}

        def read(name, data):
            event, receipt_digest = _record(name, data)
            if event["project"] != str(root):
                raise ValueError("wave event belongs to another project")
            return dict(path=str(relative / name), digest=receipt_digest, event=event)

        try:
            folder = _folder(root, relative)
            for path in folder.iterdir():
                if path.suffix != ".json":
                    continue
                try:
                    with _opened(path) as stream:
                        data = stream.read()
                    found[path.name] = read(path.name, data)
                except FileNotFoundError as error:
                    gone[path.name] = str(error)        # `pack` has moved it after the list of this folder.
                except DAMAGE as error:
                    faults[path.name] = str(error)
            # The program lists the packed days after the single files, so a receipt that `pack` moves now stands in one of them.
            for path in _packs(folder):
                try:
                    for name, data in _packed(path):
                        gone.pop(name, None)
                        if name in found or name in faults:
                            continue
                        try:
                            found[name] = read(name, data)
                        except DAMAGE as error:
                            faults[name] = str(error)
                except DAMAGE as error:
                    faults[path.name] = str(error)
        except FileNotFoundError:
            pass                # The project has no such folder.
        except (OSError, ValueError) as error:
            unreadable.append(dict(path=str(relative), reason=str(error)))
        records.extend(found[name] for name in sorted(found))
        unreadable.extend(dict(path=str(relative / name), reason=reason) for name, reason in sorted({**faults, **gone}.items()))
    return records, unreadable


def _subject(event):
    return _encode({key: value for key, value in event.items() if key not in {"recorded_at", "capture_errors"}})


def _effective(groups):
    unique = {key: next(iter(items.values())) for key, items in groups.items() if len(items) == 1}
    conflicts = sorted(key for key, items in groups.items() if len(items) > 1)
    corrections, unresolved = defaultdict(list), []
    for event in unique.values():
        target = event.get("corrects")
        if target is None:
            continue
        original = unique.get(target)
        if (original is None or any(event.get(key) != original.get(key) for key in IDENTITY)
                or event.get("goals") != original.get("goals")
                or _time(event["recorded_at"]) < _time(original["recorded_at"])):
            unresolved.append(event["event_id"])
        else:
            corrections[target].append(event)
    effective = []
    reached = set()
    for event in unique.values():
        if event.get("corrects") is not None:
            continue
        seen = {event["event_id"]}
        while len(revisions := corrections[event["event_id"]]) == 1:
            event = revisions[0]
            seen.add(event["event_id"])
        effective.append(event)
        reached.update(seen)
    unresolved.extend(key for key, event in unique.items() if event.get("corrects") and key not in reached)
    return effective, conflicts, sorted(set(unresolved))


def _connection(event):
    source = event.get("source")
    return source.get("connection_id") if isinstance(source, dict) else None


def _attempt_key(event):
    scope = event.get("scope")
    transport = isinstance(scope, dict) and scope.get("measurement") == "transport"
    identity = [event.get(k) for k in ("project", "kind", "producer", "thread", "scope")]
    return event.get("attempt_id"), _encode([*identity, _connection(event)]) if transport else b""


def _transport_operation(event, operation):
    source = event.get("source")
    return (event.get("caller") == operation
            or isinstance(source, dict) and source.get("tool") == operation)


def _attempts(events, conflicted_events):
    attempts, uncertain = defaultdict(list), defaultdict(set)
    for event in events:
        if event.get("attempt_id"):
            attempts[_attempt_key(event)].append(event)
    for event in conflicted_events:
        if event.get("attempt_id"):
            uncertain[_attempt_key(event)].update(event["metrics"])
            attempts[_attempt_key(event)]
    result = []
    for key_id, rows in sorted(attempts.items()):
        attempt_id, transport = key_id
        candidates = defaultdict(dict)
        for row in rows:
            for name, metric in row["metrics"].items():
                if metric.get("value") is not None:
                    key = (metric["value"], metric["unit"], metric.get("basis"), metric.get("status", "observed"))
                    candidates[name][key] = metric
        # A conflicting receipt cannot erase values from independent events of the same attempt.
        conflicts = uncertain.get(key_id, set()) | {name for name, values in candidates.items() if len(values) > 1}
        metrics = {name: next(iter(values.values())) for name, values in sorted(candidates.items()) if name not in conflicts}
        goals = {(key, value) for row in rows for key, value in (row.get("goals") or {}).items()}
        events = [row["event_id"] for row in rows]
        terminal = [row for row in rows if row.get("outcome") != "STARTED"]
        excluded = set()
        if (len(terminal) == 1 and terminal[0]["kind"] == "mcp" and key_id not in uncertain
                and isinstance(terminal[0].get("source"), dict)
                and terminal[0]["source"].get("response_expected") is False
                and "response_wire_bytes" not in candidates):
            excluded.add("response_wire_bytes")
        detail = {}
        if transport:
            last = terminal[0] if len(terminal) == 1 and key_id not in uncertain else {}
            detail["transport"] = dict(thread=rows[0].get("thread") if rows else None,
                                       connection_id=_connection(rows[0]) if rows else None,
                                       starts=len(rows) - len(terminal), terminals=len(terminal),
                                       terminal=last.get("outcome"), caller=last.get("caller"))
        result.append(dict(**detail, attempt_id=attempt_id, event_ids=events, metrics=metrics, metric_conflicts=sorted(conflicts),
                           not_applicable=sorted(excluded),
                           unavailable=sorted(set(METRICS) - metrics.keys() - conflicts - excluded),
                           original_goals=[dict(id=key, revision=value) for key, value in sorted(goals)],
                           goal_mapping="observed" if goals else "unavailable"))
    return result


def _totals(attempts):
    totals = {}
    names = set(METRICS) | {name for row in attempts for name in row["metrics"]}
    for name in sorted(names):
        groups = defaultdict(list)
        count = 0
        for attempt in attempts:
            if value := attempt["metrics"].get(name):
                key = (value["unit"], value.get("basis"), value.get("status", "observed"))
                groups[key].append(value["value"])
                count += 1
        known = []
        for (unit, basis, status), amounts in sorted(groups.items(), key=lambda item: _encode(item[0])):
            amount = max(amounts) if name in {"peak_memory_bytes", "peak_memory_kib"} else sum(amounts)
            if type(amount) is int or math.isfinite(amount):
                known.append(dict(amount=amount, unit=unit, basis=basis, status=status, attempts=len(amounts)))
        eligible = sum(name not in row["not_applicable"] for row in attempts)
        totals[name] = dict(known=known, attempts_with_values=count, recorded_attempts=len(attempts),
                            eligible_attempts=eligible,
                            status="NOT_APPLICABLE" if attempts and not eligible else
                            "UNAVAILABLE" if not known else "PARTIAL" if count < eligible else "OBSERVED")
    return totals


def native_usage(root, path, session, turns, cutoff):
    """Read selected native counters without retaining message bodies or adding cumulative counters."""
    from .capture import host_transcript
    from .incidents import _identifier
    from .state import Store
    from .workflow_usage import _token_values

    limit = _time(cutoff)
    if not _identifier(session) or not turns or not all(map(_identifier, turns)):
        raise ValueError("specify the session and selected turns")
    if not host_transcript(Store(root), str(path)):
        raise ValueError("expected an owned absolute transcript in the project or host session directory")
    fields = {name: (name,) for name in ("input_tokens", "cached_input_tokens", "cache_write_input_tokens",
                                          "output_tokens", "reasoning_output_tokens", "total_tokens")}
    contexts, counters, records, conflicts, gaps = {}, {}, {}, set(), []
    requested = set(turns)
    provider = role = None
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            raise ValueError("expected an owned regular transcript")
        for line, raw in enumerate(stream, 1):
            try:
                entry = json.loads(raw, object_pairs_hook=unique_object)
                kind, data = entry["type"], entry["payload"]
                if not isinstance(data, dict):
                    raise ValueError
                if _time(entry["timestamp"]) > limit:
                    continue
            except (ValueError, KeyError, TypeError, RecursionError, OverflowError):
                gaps.append(line)
                continue
            if kind == "session_meta":
                if data.get("id") != session or data.get("session_id", session) != session:
                    raise ValueError("native session identity differs")
                provider = data.get("model_provider") if _identifier(data.get("model_provider")) else None
                role = "coordinator" if data.get("thread_source") == "user" else "worker_or_unknown"
                continue
            turn = data.get("turn_id")
            if kind == "turn_context" and _text(turn) and turn in requested:
                contexts[turn] = (data.get("model"), data.get("effort"))
                continue
            if kind == "token_usage_record":
                if data.get("thread_id") != session or data.get("session_id") != session:
                    continue
                actor, model, usage = role, data.get("model"), data.get("usage")
            elif kind == "event_msg" and data.get("type") == "raw_response_completed" and isinstance(data.get("guardian"), dict):
                guardian = data["guardian"]
                turn, actor = guardian.get("parent_turn_id"), "automatic_review"
                model, usage = guardian.get("model"), data.get("token_usage")
            else:
                continue
            if not _text(turn) or turn not in requested:
                continue
            ident = data.get("response_id")
            if not actor or not _identifier(ident) or not _identifier(model):
                gaps.append(line)
                continue
            context = contexts.get(turn)
            effort = context[1] if context and context[0] == model and _identifier(context[1]) else None
            key = actor, turn, model, effort
            values = {k: v if type(v) is int or v is None else "invalid"
                      for k in fields for v in [usage.get(k)]} if isinstance(usage, dict) else None
            if ident in records:
                if _encode(records[ident][:2]) != _encode((key, values)):
                    conflicts.add(ident)
                continue
            records[ident] = (key, values, line)
            if actor != "automatic_review":
                total = data.get("turn_token_usage")
                counters[turn] = (line, {k: total[k] for k in fields if type(total.get(k)) is int and total[k] >= 0}
                                  if isinstance(total, dict) else None)
    if not role:
        raise ValueError("no matching native session metadata before cutoff")
    groups = defaultdict(list)
    for ident, (key, usage, line) in records.items():
        groups[key].append((ident, usage, line))
    result = dict(session=session, cutoff=cutoff, provider=provider, coordinator=[], automatic_review=[],
                  worker_or_unknown=[], conflicting_ids=sorted(conflicts), unreadable_lines=gaps,
                  missing_turns=sorted(requested - counters.keys()), charge=None, currency=None)
    for (actor, turn, model, effort), rows in groups.items():
        metrics = {}
        for ident, usage, _ in rows:
            _token_values(dict(usage=None if ident in conflicts else usage), metrics, fields)
        line, counter = counters.get(turn, (None, None)) if actor != "automatic_review" else (None, None)
        status = "UNAVAILABLE"
        if (isinstance(counter, dict) and not gaps and not conflicts
                and sum(k[:2] == (actor, turn) for k in groups) == 1
                and all(type(counter.get(k)) is int and counter[k] >= 0 and metrics[k]["measured"] == len(rows)
                        for k in fields)):
            status = "MATCH" if all(metrics[k]["observed"] == counter[k] for k in fields) else "MISMATCH"
        result[actor].append(dict(turn=turn, model=model, effort=effort, responses=len(rows), metrics=metrics,
                                  response_lines={i: n for i, _, n in rows}, reconciliation=status, counter_line=line,
                                  turn_counter={k: counter.get(k) for k in fields} if isinstance(counter, dict) else None))
    return result


def summarize(records, *, cutoff=None, since=None, scopes=None, operation=None, thread=None):
    """Reconstruct known attempt totals. The ledger does not prove a complete Wave census."""
    cutoff_time = _time(cutoff) if cutoff is not None else None
    start = _time(since) if since is not None else None
    if start and cutoff_time and start > cutoff_time:
        # TODO: the code after this check must handle the missing value
        check_warning(False, "receipt interval starts after the cutoff")
    selected = []
    labels = tuple(scopes or ())

    def matches(event, *, late_receipt=False):
        scope = event.get("scope")
        return ((not labels or scope in labels)
                and (thread is None or event.get("thread") == thread)
                and (operation is None or isinstance(scope, dict) and (
                    scope.get("operation") == operation or _attempt_key(event) in linked
                    or ((late_receipt or event["event_id"] in ambiguous) and _transport_operation(event, operation))))
                and (start is None or _time(event["recorded_at"]) >= start))

    groups, late, fallbacks = defaultdict(dict), [], []
    ordered = sorted(records, key=lambda row: (_time(row["event"]["recorded_at"]), row["path"]))
    for entry in ordered:
        event = entry["event"]
        after = cutoff_time is not None and _time(event["recorded_at"]) > cutoff_time
        if not after:
            # Resolve identity across the whole ledger before narrowing the view.
            groups[event["event_id"]].setdefault(_subject(event), event)
    events, conflicts, unresolved = _effective(groups)
    linked = set()
    ambiguous = set(conflicts) | set(unresolved)
    if operation is not None:
        for event in events:
            if event.get("attempt_id") and _transport_operation(event, operation):
                key = _attempt_key(event)
                if key[1]:
                    linked.add(key)
    for entry in ordered:
        event = entry["event"]
        after = cutoff_time is not None and _time(event["recorded_at"]) > cutoff_time
        # A late terminal can identify itself, but never changes attribution at the cutoff.
        if not matches(event, late_receipt=after):
            continue
        selected.append(entry)
        if event.get("capture_errors"):
            fallbacks.append(dict(event_id=event["event_id"], path=entry["path"], errors=event["capture_errors"]))
        if after:
            late.append(dict(event_id=event["event_id"], path=entry["path"], recorded_at=event["recorded_at"]))
    events = [event for event in events if matches(event)]
    conflicts = [key for key in conflicts if any(map(matches, groups[key].values()))]
    unresolved = [key for key in unresolved if any(map(matches, groups[key].values()))]
    conflicted = [event for key in conflicts for event in groups[key].values() if matches(event)]
    # Branches do not pick a correction as the current fact. The prior event remains visible.
    selection = {}
    if labels or operation is not None or start is not None or thread is not None:
        selection = dict(selection=dict(scopes=list(labels), operation=operation, since=since, thread=thread),
                         events=[r for r in selected if not cutoff_time or _time(r["event"]["recorded_at"]) <= cutoff_time])
    scopes = []
    scope_keys = {_encode(event.get("scope")) for event in events + conflicted}
    for key in sorted(scope_keys):
        rows, rejected = ([event for event in group if _encode(event.get("scope")) == key]
                          for group in (events, conflicted))
        attempts = _attempts(rows, rejected)
        scopes.append(dict(scope=json.loads(key), attempts=attempts, metrics=_totals(attempts),
                           unassigned_events=[row["event_id"] for row in rows if not row.get("attempt_id")],
                           scope_observations=[dict(event_id=row["event_id"], metrics=row["metrics"])
                                               for row in rows if not row.get("attempt_id") and row["metrics"]]))
    return dict(**selection, cutoff=cutoff, receipts=len(selected), effective_events=len(events), conflicts=conflicts,
                unresolved_corrections=unresolved, late=late, capture_fallbacks=fallbacks, scopes=scopes,
                whole_wave_totals=None, coverage="recorded_observations_only")
