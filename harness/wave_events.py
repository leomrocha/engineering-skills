"""Owner-local observations and replay for improvement statistics."""

from collections import defaultdict
from datetime import datetime, timezone
import errno
import hashlib
import json
import math
import os
from pathlib import Path
import stat
from tempfile import NamedTemporaryFile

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
        raise ValueError("wave event times must be ordered and no later than its receipt")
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


def _read_record(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("wave event requires an owner-private regular file")
        data = stream.read()
    value = json.loads(data, object_pairs_hook=unique_object)
    if path.name.startswith("observation-"):
        event = value["event"]
        receipt_digest = _digest(_encode(event))
        if path.name != _stable_name(event) or value["digest"] != receipt_digest:
            raise ValueError("wave observation identity or receipt digest differs")
    else:
        event = value
        receipt_digest = _digest(data)
        if path.stem != receipt_digest:
            raise ValueError("wave event digest does not match its filename")
    _check(event)
    return event, receipt_digest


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
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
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
                earlier, _ = _read_record(existing)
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
    root = Path(project_root).resolve(strict=True)
    records, unreadable = [], []
    for relative in (PRIMARY, FALLBACK):
        try:
            folder = _folder(root, relative)
            paths = sorted(folder.iterdir())
        except FileNotFoundError:
            continue
        except (OSError, ValueError) as error:
            unreadable.append(dict(path=str(relative), reason=str(error)))
            continue
        for path in paths:
            if path.suffix != ".json":
                continue
            try:
                event, receipt_digest = _read_record(path)
                if event["project"] != str(root):
                    raise ValueError("wave event belongs to another project")
                records.append(dict(path=str(path.relative_to(root)), digest=receipt_digest, event=event))
            except (OSError, OverflowError, TypeError, ValueError, KeyError, RecursionError, AttributeError) as error:
                unreadable.append(dict(path=str(path.relative_to(root)), reason=str(error)))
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


def _attempts(events, conflicted_events):
    attempts, uncertain = defaultdict(list), defaultdict(set)
    for event in events:
        if event.get("attempt_id"):
            attempts[event["attempt_id"]].append(event)
    for event in conflicted_events:
        if event.get("attempt_id"):
            uncertain[event["attempt_id"]].update(event["metrics"])
            attempts[event["attempt_id"]]
    result = []
    for attempt_id, rows in sorted(attempts.items()):
        candidates = defaultdict(dict)
        for row in rows:
            for name, metric in row["metrics"].items():
                if metric.get("value") is not None:
                    key = (metric["value"], metric["unit"], metric.get("basis"), metric.get("status", "observed"))
                    candidates[name][key] = metric
        # A conflicting receipt cannot erase values from independent events of the same attempt.
        conflicts = uncertain.get(attempt_id, set()) | {name for name, values in candidates.items() if len(values) > 1}
        metrics = {name: next(iter(values.values())) for name, values in sorted(candidates.items()) if name not in conflicts}
        goals = {(key, value) for row in rows for key, value in (row.get("goals") or {}).items()}
        events = [row["event_id"] for row in rows]
        terminal = [row for row in rows if row.get("outcome") != "STARTED"]
        excluded = set()
        if (len(terminal) == 1 and terminal[0]["kind"] == "mcp" and attempt_id not in uncertain
                and isinstance(terminal[0].get("source"), dict)
                and terminal[0]["source"].get("response_expected") is False
                and "response_wire_bytes" not in candidates):
            excluded.add("response_wire_bytes")
        result.append(dict(attempt_id=attempt_id, event_ids=events, metrics=metrics, metric_conflicts=sorted(conflicts),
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


def summarize(records, *, cutoff=None):
    """Reconstruct known attempt totals. The ledger does not prove a complete Wave census."""
    cutoff_time = _time(cutoff) if cutoff is not None else None
    groups, late, fallbacks = defaultdict(dict), [], []
    for entry in sorted(records, key=lambda row: (_time(row["event"]["recorded_at"]), row["path"])):
        event = entry["event"]
        if event.get("capture_errors"):
            fallbacks.append(dict(event_id=event["event_id"], path=entry["path"], errors=event["capture_errors"]))
        if cutoff_time is not None and _time(event["recorded_at"]) > cutoff_time:
            late.append(dict(event_id=event["event_id"], path=entry["path"], recorded_at=event["recorded_at"]))
        else:
            groups[event["event_id"]].setdefault(_subject(event), event)
    events, conflicts, unresolved = _effective(groups)
    conflicted = [event for key in conflicts for event in groups[key].values()]
    # Branches do not pick a correction as the current fact. The prior event remains visible.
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
    return dict(cutoff=cutoff, receipts=len(records), effective_events=len(events), conflicts=conflicts,
                unresolved_corrections=unresolved, late=late, capture_fallbacks=fallbacks, scopes=scopes,
                whole_wave_totals=None, coverage="recorded_observations_only")
