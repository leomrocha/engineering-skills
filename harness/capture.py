"""Owner setting of the event capture, and the step that turns events into entries of the project log."""

import ast
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import subprocess
import sys

from . import incidents
from .reply_check import CAUSES, RULE, reply_findings
from .state import digest, state_database

PACKAGE = Path(__file__).resolve().parents[1]
LOGBOOK = PACKAGE / "skills/verified-improvement/logbook.py"
EVENTS, LOG = "_local/workflow-evidence.md", "_local/project-log"
SETTLE_SECONDS = 60     # A submission without its route event can still get a signal during this time.
_SIGNAL_KINDS = (("correction", incidents.CORRECTION_SIGNALS),
                 ("repetition", {"repeat_order"}), ("frustration", {"frustration", "rage", "insult"}))
CHECK_KINDS = {"check.stop": ("stops the work", "Stops"), "check.warning": ("gives a warning", "Processes with this warning")}
FOUR_CASES = (" Read the place first. A stop is right in four cases: a write that damages data, a missing permission of the owner or a "
              "function that is off, an input that the program cannot read, a real external error. When this stop is one of them, change no "
              "program and append a log entry with the `case` `{0}` and the `outcome` `obsolete`. After a correction, the `outcome` is `fixed`.")
REASONS = 100           # Different reasons in the text of one place. The text states the total, and `evidence` names each event.


def _program(name, path):
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        sys.modules[name] = module
    return sys.modules[name]


def logbook():
    """Return the program of the project log. The harness writes entries through its append only."""
    return _program("engineering_skills_logbook", LOGBOOK)


def private_warnings(value, project, suspects=()):
    """Return the field, the line and the reason of each place that can hold a private value. The value stays complete."""
    return _program("engineering_skills_share", LOGBOOK.with_name("share.py")).private_warnings(value, project, suspects)


def _file(path, data):
    """Create one owner-private file. An existing file stays."""
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)


def _folder(root, relative):
    """Create the missing owner-private folders of a checked relative path. Follow no symbolic link."""
    place = root
    for part in relative.parts:
        place = place / part
        if place.is_symlink():
            raise ValueError(f"{place.relative_to(root)} is a symbolic link")
        if not place.exists():
            place.mkdir(mode=0o700)


def turn_on(store, log=None):
    """Create the absent files and turn the capture on. The content of existing events and entries stays."""
    root, config = Path(store.project), Path(store.project) / incidents._CONFIG
    created = []
    value = dict(enabled=True, path=EVENTS)
    if config.exists() or config.is_symlink():
        incidents.settings(store, validate_destination=False)
        value = json.loads(config.read_text(encoding="utf-8"))
    before = dict(value) if config.exists() else None
    value.update(enabled=True, log=str(incidents.local_path(log, "project log")) if log else value.get("log") or LOG)
    events, folder = incidents.local_path(value["path"]), incidents.local_path(value["log"], "project log")
    if len(folder.parts) < 2 or events.is_relative_to(folder):
        raise ValueError("the project log needs its own folder below _local")
    book = logbook()
    if (root / folder).exists():
        with book.directory(root / folder) as fd:
            if "state.json" not in os.listdir(fd):
                raise ValueError(f"{folder} holds no project log. Give another folder with --log")
            book.load(fd)
    _folder(root, events.parent)
    if not (root / events).exists():
        _file(root / events, b"")
        created.append(str(events))
    if not (root / folder).exists():
        _folder(root, folder.parent)
        book.create(root / folder, dict(book.PLAIN_READER))
        created.append(str(folder))
    if before != value:
        _folder(root, Path(incidents._CONFIG).parent)
        data = (json.dumps(value) + "\n").encode()
        if before is None:
            _file(config, data)
            created.append(incidents._CONFIG)
        else:
            _replace(config, data)
    return dict(status(store), created=created)


def _replace(path, data):
    # Each call has its own temporary name, so the file of a stopped call blocks no later one.
    temporary = path.with_name(f"{path.name}.{secrets.token_hex(8)}.new")
    try:
        _file(temporary, data)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def turn_off(store):
    """Stop the capture and store this setting. Each file stays."""
    config = Path(store.project) / incidents._CONFIG
    if not config.exists() and not config.is_symlink():
        _folder(Path(store.project), Path(incidents._CONFIG).parent)
        _file(config, (json.dumps(dict(enabled=False, path=EVENTS)) + "\n").encode())
    else:
        incidents.settings(store, validate_destination=False)
        value = json.loads(config.read_text(encoding="utf-8"))
        if value["enabled"]:
            _replace(config, (json.dumps(dict(value, enabled=False)) + "\n").encode())
    return status(store)


def _position(state, setting, size):
    """Return the stored position in the capture file. Another or a shorter file starts at its first byte."""
    stored = state.get("collected") or {}
    return stored["bytes"] if stored.get("path") == setting["path"].name and stored.get("bytes", 0) <= size else 0


def _log_state(setting):
    book = logbook()
    with book.directory(setting["log"]) as fd:
        return book.load(fd).state


_REQUEST = "ENGINEERING_SKILLS_COLLECTOR_ID"
_WORKER_TICKET = "ENGINEERING_SKILLS_COLLECTOR_WORKER_TICKET"
_FAULTS = (OSError, sqlite3.Error, TypeError, KeyError, ValueError, RuntimeError)


@contextmanager
def _receipts(store, write=False):
    """Keep local collection metadata out of the evidence stream that it measures."""
    with state_database(store.base, "collector.sqlite3", write=write, timeout=.1) as db:
        if db is None:
            yield None
            return
        with db:
            _prepare_receipts(db, write)
            yield db


def _prepare_receipts(db, write):
    if write:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS receipts (
            id TEXT PRIMARY KEY, project TEXT, trigger TEXT, submission TEXT,
            requested TEXT, finished TEXT, state TEXT, reply TEXT,
            collected INTEGER, waiting INTEGER, truncated INTEGER, error TEXT, linguistic_detector TEXT)""")
        if "linguistic_detector" not in {row[1] for row in db.execute("PRAGMA table_info(receipts)")}:
            db.execute("ALTER TABLE receipts ADD COLUMN linguistic_detector TEXT")
        if "detector_checks" not in {row[1] for row in db.execute("PRAGMA table_info(receipts)")}:
            db.execute("ALTER TABLE receipts ADD COLUMN detector_checks TEXT")
    db.row_factory = sqlite3.Row


def collector_status(store):
    """Read one project's launch and completion counts. A missing receipt may still arrive."""
    result = dict(requested=0, completed=0, failed=0, missing_receipts=0, unreadable=0,
                  project_identity_mismatch=False, reply_checks={}, linguistic_detectors={}, triggers={}, last=None)
    try:
        with _receipts(store) as db:
            if db is None:
                return result
            result["project_identity_mismatch"] = bool(db.execute(
                "SELECT EXISTS (SELECT 1 FROM receipts WHERE project <> ?)", (store.key,)
            ).fetchone()[0])
            for row in db.execute("""SELECT state, trigger, reply, count(*) AS n FROM receipts
                                     WHERE project=? GROUP BY state, trigger, reply""", (store.key,)):
                result["requested"] += row["n"]
                result[row["state"]] += row["n"]
                for key, field in (("reply_checks", "reply"), ("triggers", "trigger")):
                    if row[field]:
                        counts = result[key]
                        counts[row[field]] = counts.get(row[field], 0) + row["n"]
            detector = "NULL"
            if "linguistic_detector" in {row[1] for row in db.execute("PRAGMA table_info(receipts)")}:
                detector = "linguistic_detector"
                result["linguistic_detectors"] = dict(db.execute(
                    "SELECT linguistic_detector, count(*) FROM receipts WHERE project=? "
                    "AND linguistic_detector IS NOT NULL GROUP BY linguistic_detector", (store.key,)))
            checks = "detector_checks" if "detector_checks" in {r[1] for r in db.execute("PRAGMA table_info(receipts)")} else "NULL"
            last = db.execute(f"""SELECT id, trigger, submission, requested, finished, state, reply,
                                        {checks} AS detector_checks,
                                        collected, waiting, truncated, error, {detector} AS linguistic_detector FROM receipts
                                 WHERE project=? ORDER BY rowid DESC LIMIT 1""", (store.key,)).fetchone()
            if last:
                result["last"] = dict(last)
                if last["detector_checks"]:
                    result["last"]["detector_checks"] = json.loads(last["detector_checks"])
    except _FAULTS:
        return dict.fromkeys(result) | dict(unreadable=1)
    return result


def _request(store, trigger, submission=None):
    token = secrets.token_hex(16)
    try:
        with _receipts(store, True) as db:
            db.execute("""INSERT INTO receipts (id, project, trigger, submission, requested, state)
                          VALUES (?,?,?,?,?,'missing_receipts')""",
                       (token, store.key, trigger, submission, datetime.now(timezone.utc).isoformat()))
        return token
    except _FAULTS as exc:
        print(f"incident capture gap: collector request ({type(exc).__name__})", file=sys.stderr, flush=True)


def _finish(store, token, result=None, error=None):
    if not token:
        return
    result = result or {}
    if error is None and (result.get("status") == "PARTIAL" or result.get("conflicts")
                          or result.get("dreamon", {}).get("status") == "PARTIAL"):
        error = "partial_collection"
    try:
        with _receipts(store, True) as db:
            db.execute("""UPDATE receipts SET finished=?, state=?, reply=?, collected=?, waiting=?, truncated=?, error=?, linguistic_detector=?, detector_checks=?
                          WHERE id=? AND project=? AND state='missing_receipts'""",
                       (datetime.now(timezone.utc).isoformat(), "failed" if error else "completed",
                        result.get("reply_status", "no_transcript"), result.get("collected"), result.get("waiting"),
                        result.get("truncated"), error, result.get("linguistic_detector"),
                        json.dumps(result["detector_checks"]) if result.get("detector_checks") else None, token, store.key))
    except _FAULTS as exc:
        print(f"incident capture gap: collector receipt ({type(exc).__name__})", file=sys.stderr, flush=True)


def status(store):
    return dict(_status(store), collector=collector_status(store))


def _status(store):
    """Return the setting, the count of events, the events that no log entry step has read, and the last submission."""
    empty = dict(capture="not configured", events=None, log=None, waiting=None, last_submission=None)
    try:
        setting = incidents.settings(store)
    except FileNotFoundError as error:
        if not (Path(store.project) / incidents._CONFIG).exists():
            return dict(empty, text="No owner setting exists. eng_sk capture on creates it.")
        if not incidents.settings(store, validate_destination=False)["enabled"]:
            return dict(empty, capture="off", text="The owner turned the capture off. The project holds no event file.")
        return dict(empty, capture="unavailable", text=f"The file {Path(str(error.filename)).name} is absent.")
    except (OSError, ValueError, TypeError) as error:
        return dict(empty, capture="unavailable", text=str(error) if isinstance(error, ValueError) else type(error).__name__)
    raw = incidents.read_capture(store)
    rows = [(event, end) for event, _, end in incidents.frames(raw) if event]
    last = max((event["captured_at"] for event, _ in rows if event.get("kind") == "submission"
                and isinstance(event.get("captured_at"), str)), default=None)
    root = Path(store.project)
    result = dict(capture="on" if setting["enabled"] else "off", events=len(rows), path=str(setting["path"].relative_to(root)),
                  log=None, waiting=None, last_submission=last, message_text=setting["message_text"])
    texts = [] if last else ["The prompt hook has sent no submission event."]
    if setting["log"]:
        result["log"] = str(setting["log"].relative_to(root))
        try:
            start = _position(_log_state(setting), setting, len(raw))
            result["waiting"] = sum(end > start for _, end in rows)
        except (OSError, ValueError, KeyError) as error:
            texts.append(f"The project log gives no state: {error if isinstance(error, ValueError) else type(error).__name__}.")
    else:
        texts.append("The setting names no project log, so no event becomes a log entry.")
    return dict(result, text=" ".join(texts)) if texts else result


def _age(event):
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(event["captured_at"])).total_seconds()
    except (KeyError, TypeError, ValueError):
        return SETTLE_SECONDS


def entries(rows, project, message_text=False):
    """Order materialized entries by the last event needed to support each one."""
    return iter(sorted(_materialized(rows, project, message_text),
                       key=lambda item: (item[1], item[0] is not None and item[0]["kind"] == "correction")))


def _materialized(rows, project, message_text=False):
    """Yield the log entry of each event that needs one, with the end position of its event.

    `rows` holds each event of the capture file with its end position. None in place of an entry marks an open submission.
    """
    from .failure_observation import FAILURES, occurrence, same_scope

    seen, signals, messages, routed, failures, observations = set(), {}, {}, set(), {}, {}
    kept = []
    first, primary = {}, {}
    for event, end in rows:
        if event["event_id"] in seen:
            continue
        seen.add(event["event_id"])
        kept.append((event, end))
        kind, submission = event.get("kind"), event.get("submission_event_id")
        if kind == "interaction.signal":
            signals.setdefault(submission or event["event_id"], []).append(event)
        elif kind == "route" and submission:
            routed.add(submission)
        elif kind == "submission":
            messages[event["event_id"]] = event.get("message")
        elif kind == "operation" and event.get("status") in incidents.FAILURES:
            previous = failures.get(event.get("retry_of"))
            consistent = previous and same_scope(previous[0], event)
            failures[event["event_id"]] = (event, end, previous[2] if consistent else event["event_id"])
        elif kind == "failure.observation" and event.get("outcome") in FAILURES:
            observations[event["event_id"]] = (event, end)
            primary[event["event_id"]] = occurrence(event, first)
    started = set()
    for event, end in kept:
        kind = event.get("kind")
        base = dict(author="event capture", project=project)
        if kind == "submission" and event["event_id"] not in routed and _age(event) < SETTLE_SECONDS:
            yield None, end
        elif kind == "interaction.signal":
            ident = event.get("submission_event_id") or event["event_id"]
            if ident in started:
                continue
            started.add(ident)
            names = list(dict.fromkeys(str(row.get("signal")) for row in signals[ident]))
            signal = next((name for name, group in _SIGNAL_KINDS if group & set(names)), "correction")
            text = (f"A user message gives the signals {', '.join(names)} with the rules {event.get('rule')}. "
                    f"Client session: {event.get('host_session') or 'absent'}. Event: {ident}.")
            if message_text and messages.get(ident):
                text += f" Words of the message: {messages[ident]}"
            yield dict(base, kind="interaction", component="user message", event_id=ident, signal=signal, repair="open",
                       refs=dict(request=ident), outcome="not confirmed", text=text), end
        elif kind == "failure.observation":
            outcome = event.get("outcome")
            ident = event["event_id"]
            channel = str(event.get("channel") or "unknown channel")
            name = str(event.get("operation") or channel)
            code = event.get("code")
            description = f"The {channel} observer for {name} reports {outcome}."
            if code:
                description += f" Outcome code: {code}."
            description += f" Evidence event: {ident}."
            previous, prior_end = observations.get(event.get("retry_of"), (None, 0))
            consistent = same_scope(previous, event)
            if outcome in FAILURES and primary[ident] == ident:
                yield dict(base, kind="failure", component=name, event_id=ident, case=event.get("case") or ident,
                           outcome="not fixed", text=description), end
            elif outcome == "CONFLICT":
                yield dict(base, kind="conflict", component=name, event_id=ident, outcome="not confirmed",
                           text=f"{description} Earlier evidence: {event.get('conflicts_with')}."), end
            elif outcome == "VERIFIED" and consistent:
                yield dict(base, kind="correction", component=name, event_id=ident,
                           case=previous.get("case") or primary[previous["event_id"]], outcome="fixed",
                           text=f"{description} Prior failure: {previous['event_id']}."), max(end, prior_end)
        elif (kind == "work.reported" and event.get("status") == "REPORTED"
              and type(event.get("failures")) is int and event["failures"] > 0):
            yield dict(base, kind="finding", component="reported work", event_id=event["event_id"],
                       outcome="not confirmed", text=f"The writer reported {event['failures']} failures. "
                       f"Check the journal before assigning a cause. Event: {event['event_id']}."), end
        elif kind == "operation" and event["event_id"] in failures:
            name, code = event.get("operation") or "without a name", event.get("failure_code")
            entry = dict(base, kind="failure", component=str(name), event_id=event["event_id"], case=failures[event["event_id"]][2],
                         outcome="not fixed", text=f"The operation {name} gives the status {event['status']}. "
                         + (f"Reason code: {code}. " if code else "The event holds no reason code. ") + f"Event: {event['event_id']}.")
            if code and not event.get("channel"):
                entry["cause"] = f"{name}: {code}"
            yield entry, end
        elif kind == "operation" and event.get("status") == "VERIFIED" and event.get("retry_of") in failures:
            previous, prior_end, case = failures[event["retry_of"]]
            typed = previous.get("channel") or event.get("channel")
            if not same_scope(previous, event):
                continue
            if typed and (event.get("reported_status") or event.get("expected") is None or event.get("actual") is None):
                continue
            name = event.get("operation") or "without a name"
            yield dict(base, kind="correction", component=str(name), event_id=event["event_id"], case=case, outcome="fixed",
                       text=f"The operation {name} gives the status VERIFIED after a retry of the event {case}."), max(end, prior_end)
        elif kind == "reply.finding" and event.get("rule") in CAUSES:
            text = (f"{CAUSES[event['rule']]}. Places in the reply: {event.get('count')}, the first one at the characters {event.get('start')} to "
                    f"{event.get('end')}. Rules: {event.get('revision')}. Event: {event['event_id']}.")
            if event.get("order_ref"):
                text += f" Entry of the order: {event['order_ref']}."
            if event.get("spans"):
                text += " Character ranges [start, end) " + ", ".join(
                    f"{span['start']}–{span['end']} ({span['id']})" for span in event["spans"])
            if message_text and event.get("excerpt_json"):
                text += f" Reply excerpts {event['excerpt_json']}"
            elif message_text and event.get("message"):
                text += f" Words of the reply: {event['message']}"
            yield dict(base, kind="failure", component="agent reply", event_id=event["event_id"], cause=CAUSES[event["rule"]],
                       outcome="not confirmed" if event["rule"] == "settled-point" else "not fixed", text=text), end


def _report_log_revision(log, paths):
    """Detect restoration of a pending log range without rereading committed entries."""
    facts = {}
    for path in paths:
        try:
            details = log.info(path)
            identity = (details.st_dev, details.st_ino, details.st_size, details.st_ctime_ns, details.st_mtime_ns)
        except (OSError, ValueError):
            identity = None
        name = path.removesuffix(".gz")
        facts[path] = (identity, log.state["cursors"].get(name), log.state["archives"].get(name),
                       log.state.get("pending_archive", {}).get("name") == name)
    return digest(facts)


def _recover_report_links(book, log, candidates, gaps, before_write):
    """Append earlier report events only after the committed log proves their absence."""
    matches = {entry["event_id"]: [] for entry, _ in candidates}
    for ref, row in log.after(None, diagnostics=gaps):
        if row.get("event_id") in matches:
            matches[row["event_id"]].append((ref, {key: value for key, value in row.items() if key != "date"}))
    ranges = [{key: gap[key] for key in ("first", "last")} for gap in gaps if gap["state"] == "pending"]
    for entry, end in candidates:
        existing = matches[entry["event_id"]]
        if existing:
            if len(existing) != 1 or existing[0][1] != book.storable(entry)[0]:
                yield entry, end, {}, "retry event differs", [dict(first=ref, last=ref) for ref, _ in existing]
        elif ranges:
            yield entry, end, {}, "unreadable project log range prevents checking the report event ID", ranges
        else:
            if before_write is not None:
                before_write()
            log.finish_boundary()
            receipt = log.append(entry, book.tokenizer(log.state["reader"]))
            yield entry, end, receipt, None, []


def collect(store, *, dispatch=True, accounting=None, before_write=None):
    """Append one log entry for each new signal, failure, recovery and finding. A repeated call adds none."""
    setting = incidents.settings(store)
    if not setting["log"]:
        raise ValueError("the capture setting names no project log. eng_sk capture on --log FOLDER sets it")
    if incidents.source_program(Path(store.project)):
        raise ValueError("a program of the source files writes no entry into the project log of this project")
    from .failure_observation import recover

    recovery = recover(store)
    capture_bytes = incidents.read_capture(store)
    # The capture appends complete lines. A line without its end waits for the next call.
    raw = capture_bytes[:capture_bytes.rfind(b"\n") + 1]
    book, place = logbook(), setting["path"].name
    rows, diagnostics, seen_events, report_conflicts = [], {}, {}, set()

    def diagnose(end, reason, event=None, kind="frame", **details):
        start = raw.rfind(b"\n", 0, end - 1) + 1
        diagnostics[end, kind] = dict(start=start, end=end, reason=reason, kind=kind, event=event,
                                      sha256=digest(raw[start:end]), **details)

    for event, error, end in incidents.frames(raw):
        if error:
            diagnose(end, error)
        if event and event.get("project") == store.key:
            ident = event["event_id"]
            previous, first_end = seen_events.get(ident, (None, end))
            if previous is not None and previous != event:
                reason = "capture event ID has conflicting complete frames"
                diagnose(end, reason, ident, "conflict")
                if "work.reported" in (previous.get("kind"), event.get("kind")):
                    report_conflicts.add(ident)
                    diagnose(first_end, reason, ident, "conflict")
            else:
                seen_events.setdefault(ident, (event, end))
                rows.append((event, end))
    def position(state):
        end = _position(state, setting, len(raw))
        cursor = state.get("collected") or {}
        slot = cursor.get("slot", float("inf")) if cursor.get("bytes") == end else float("inf")
        return end, slot

    initial = _log_state(setting)
    start, start_slot = position(initial)
    coverage = initial.get("capture_coverage") or {}
    retry_ends = {item["end"] for item in coverage.get("pending", ())
                  if coverage.get("path") == place and item["end"] <= len(raw)}
    retry_ends.update(item["end"] for item in initial.get("capture_pending", {}).values()
                      if item["path"] == place and item["end"] <= len(raw))
    report_scope = dict(project=store.key, path=str(setting["path"].relative_to(store.project)))
    check_earlier_reports = coverage.get("report_links_checked") != report_scope
    earlier_reports, recovered_reports = [], []
    added, conflicts, reached, due = {}, sorted(report_conflicts), len(raw), False
    delivered, warnings = [], []

    def open_log(work):
        with book.directory(setting["log"]) as fd:
            if before_write is not None:
                before_write()
            log = book.load(fd)
            log.inspect()
            log.recover()
            if before_write is not None:
                before_write()
            return work(log)

    def save_diagnostics(log):
        history = log.state.setdefault("capture_diagnostics", {})
        records = {digest([place, item]): dict(path=place, **item) for item in diagnostics.values()}
        if any(key not in history for key in records):
            history.update(records)
            log.state.setdefault("capture_pending", {}).update(records)
            log.save()

    def received_entry(receipt, entry):
        if ref := receipt.get("ref"):
            warnings.extend(dict(ref=ref, **row) for row in receipt.get("warnings", ()))
            if accounting is not None:
                delivered.append((ref, entry))
            added[entry["kind"]] = added.get(entry["kind"], 0) + 1
        return ref

    entries_to_add = list(entries(rows, Path(store.project).name, setting["message_text"]))
    for entry, end in entries_to_add:
        if entry is None:
            diagnose(end, "submission still awaits a route event", kind="submission")
    if diagnostics:
        open_log(save_diagnostics)

    last_end, slot = None, 0
    for entry, end in entries_to_add:
        slot = slot + 1 if last_end == end else 0
        last_end = end
        if entry is None or entry["event_id"] in report_conflicts:
            continue
        if (end, slot) <= (start, start_slot):
            if entry["kind"] == "finding" and entry["component"] == "reported work":
                if check_earlier_reports or end in retry_ends:
                    earlier_reports.append((entry, end))
                continue
            if end not in retry_ends:
                continue

        def add(log):
            previous = position(log.state) >= (end, slot)
            if previous:
                if end not in retry_ends:
                    return {}, False
                matches = [saved for _, saved in log.after(None) if saved.get("event_id") == entry["event_id"]]
                if matches:
                    original = book.storable(entry)[0]
                    if any({key: value for key, value in saved.items() if key != "date"} != original
                           for saved in matches):
                        raise ValueError("retry event differs")
                    return {}, False
            log.finish_boundary()
            cursor = None if previous else dict(path=place, bytes=end, slot=slot)
            receipt = log.append(entry, book.tokenizer(log.state["reader"]), cursor)
            return receipt, book.compaction_due(log)

        try:
            receipt, due_now = open_log(add)
        except ValueError as error:
            if str(error) != "retry event differs":
                raise
            conflicts.append(entry["event_id"])
            diagnose(end, str(error), entry["event_id"], "conflict")
            open_log(save_diagnostics)
            continue
        due = due or due_now
        received_entry(receipt, entry)

    def store_position(log):
        nonlocal due
        watch = coverage.get("report_link_watch", {}) if not check_earlier_reports else {}
        unchanged = watch and watch["revision"] == _report_log_revision(log, watch["paths"])
        if earlier_reports:
            prior = {item["end"]: item for item in coverage.get("pending", ())
                     if unchanged and item["kind"] == "report_link"}
            candidates = []
            for entry, end in earlier_reports:
                previous = prior.get(end)
                if previous and previous["event"] == entry["event_id"] and digest(raw[previous["start"]:end]) == previous["sha256"]:
                    diagnostics[end, "report_link"] = previous
                    if previous["reason"] == "retry event differs":
                        conflicts.append(entry["event_id"])
                else:
                    candidates.append((entry, end))
            if candidates:
                gaps = []
                for entry, end, receipt, error, ranges in _recover_report_links(book, log, candidates, gaps, before_write):
                    if error:
                        diagnose(end, error, entry["event_id"], "report_link", log_ranges=ranges)
                        if error == "retry event differs":
                            conflicts.append(entry["event_id"])
                    elif ref := received_entry(receipt, entry):
                        recovered_reports.append(ref)
                ranges = [item["log_ranges"] for item in diagnostics.values() if item["kind"] == "report_link"]
                if ranges:
                    paths = set(watch.get("paths", ())) if unchanged else set()
                    paths.update(failure["path"] for gap in gaps if gap["state"] == "pending" for failure in gap["failures"])
                    segments = {book.seg(book.position(row["first"])[0]) for group in ranges for row in group}
                    paths = sorted(paths | segments | {name + ".gz" for name in segments})
                    watch = dict(paths=paths, revision=_report_log_revision(log, paths))
            if recovered_reports:
                due = due or book.compaction_due(log)
            if before_write is not None:
                before_write()
            save_diagnostics(log)
        pending = sorted(diagnostics.values(), key=lambda item: (item["start"], item["end"], item["kind"]))
        verified, cursor = [], 0
        for item in pending:
            if item["start"] > cursor:
                verified.append([cursor, item["start"]])
            cursor = max(cursor, item["end"])
        if cursor < reached:
            verified.append([cursor, reached])
        latest = dict(path=place, pending=pending, verified_ranges=verified,
                      contiguous=pending[0]["start"] if pending else reached,
                      partial_start=reached if len(capture_bytes) > reached else None,
                      report_links_checked=report_scope)
        if any(item["kind"] == "report_link" for item in pending):
            latest["report_link_watch"] = watch
        changed = log.state.get("capture_coverage") != latest
        if log.state.get("capture_pending"):
            log.state["capture_pending"] = {key: item for key, item in log.state["capture_pending"].items()
                                            if item["path"] != place}
            changed = True
        if _position(log.state, setting, len(raw)) < reached:
            log.state["collected"] = dict(path=place, bytes=reached)
            changed = True
        if changed:
            log.state["capture_coverage"] = latest
            log.save()
        return latest

    progress = open_log(store_position)
    result = dict(collected=sum(added.values()), kinds=added, log=str(setting["log"].relative_to(store.project)),
                  waiting=len(progress["pending"]) + (progress["partial_start"] is not None), coverage=progress)
    if recovered_reports:
        result["recovered_report_links"] = len(recovered_reports)
    try:
        if parts := incidents.compress_parts(store, progress["contiguous"]):
            result["compressed_parts"] = parts
    except (OSError, ValueError) as error:      # The raw part stays, and the next collection tries again.
        print(f"incident capture gap: compress an event part ({error})", file=sys.stderr, flush=True)
    if conflicts:
        result["conflicts"] = conflicts
    if warnings:
        result["warnings"] = warnings
    if recovery["delivered"] or recovery["pending"]:
        result["failure_recovery"] = recovery
    if accounting is not None:
        from .state import encode

        earlier_ends = {end for _, end in earlier_reports}
        examined_ends = retry_ends | earlier_ends
        received = [event for event, end in rows if end <= reached and (start < end or end in examined_ends)]
        ids = [event["event_id"] for event in received]
        source = b"".join(raw[raw.rfind(b"\n", 0, end - 1) + 1:end] for end in sorted(earlier_ends)) + raw[start:reached]
        accounting.update(inputs=len(ids), received=len(ids) + result["waiting"], examined=len(ids),
                          outputs=len(delivered), unique=len(set(ids)), duplicates=len(ids)-len(set(ids)),
                          pending=result["waiting"], failed=len(progress["pending"]), revision=digest(source),
                          output_revision=digest(delivered), evidence=[ref for ref, _ in delivered],
                          bytes_read=len(source), bytes_written=sum(len(encode(row)) for _, row in delivered))
    if due and dispatch:
        if before_write is not None:
            before_write()
        result["compaction"] = book.dispatch(setting["log"], "compact")
    return result


def _functions(path):
    """Return the first line, the last line and the name of each function and class of a program. An inner one follows its outer one."""
    found = []

    def visit(node, names):
        for child in ast.iter_child_nodes(node):
            inner = names
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                inner = (*names, child.name)
                found.append((child.lineno, child.end_lineno, ".".join(inner)))
            visit(child, inner)

    try:
        visit(ast.parse(path.read_bytes()), ())
    except (OSError, SyntaxError, ValueError, RecursionError):
        return []           # The place keeps its line.
    return found


def _form(reason):
    """The reason without its quoted texts, numbers and paths, so equal refusals of different inputs have one form."""
    return re.sub(r"""(?<!\w)'[^']*'(?!\w)|"[^"]*"|\S*[\d/\\]\S*""", "#", reason)


def _time(text):
    try:
        found = datetime.fromisoformat(text)
        return found if found.tzinfo else found.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def check_ends(store, *, diagnostics=None):
    """Return verified check closures. An optional diagnostics list receives archive fallbacks and unresolved ranges."""
    from . import dreamon

    if not (dreamon.log_folder(store) / "state.json").is_file():
        return {}
    ends = {}
    diagnostics = [] if diagnostics is None else diagnostics
    with dreamon.open_log(store) as (book, log):
        for _, row in log.after(None, diagnostics=diagnostics):
            if str(row.get("case")).startswith("check:") and (state := book.defect_state(row)) in book.ENDED:
                ends.setdefault(row["case"], []).append((_time(row["date"]), state))
    return ends


def _open_events(found, ends):
    """Split the events after the last end of a finding into open ones and permitted ones.

    An `obsolete` entry says that the stop is right. A later event with a reason of the same form is permitted too."""
    forms, start = set(), None
    for end, state in ends:
        if state == "obsolete":
            forms |= {_form(str(event.get("reason"))) for event in found
                      if (at := _time(event.get("captured_at"))) and at <= end and (start is None or at > start)}
        start = end
    later = [event for event in found if start is None or not (at := _time(event.get("captured_at"))) or at > start]
    split = [], []
    for event in later:
        split[event.get("permitted") is True or _form(str(event.get("reason"))) in forms].append(event)
    return split


def check_findings(events, ends=None):
    """Return one finding for each function whose check stopped or warned, with the count of its events. The highest count comes first.

    An event holds the function. An earlier event holds the line only, and the present program gives the function of the line.
    `ends` holds the log entries of `check_ends`. The permitted stops of a function are a finding of their own that no run takes."""
    programs, places = {}, {}
    for event in events:
        if event.get("kind") not in CHECK_KINDS:
            continue
        place, name = str(event.get("place") or "unknown place"), event.get("function")
        file, _, line = place.rpartition(":")
        if name is None and file and line.isdecimal():
            if file not in programs:
                programs[file] = _functions(PACKAGE / file)
            name = next((name for first, last, name in reversed(programs[file]) if first <= int(line) <= last), None)
        if file and name is not None:
            place = f"{name} in {file}" if name else file
        places.setdefault((event["kind"], file or place, place), {}).setdefault(event["event_id"], event)
    rows = []
    for (kind, file, place), found in places.items():
        ident = "check:" + digest([kind, place])
        verb, counted = CHECK_KINDS[kind]
        for permitted, group in zip((False, True), _open_events(list(found.values()), (ends or {}).get(ident, ()))):
            if not group:
                continue
            reasons = Counter(str(event.get("reason")) for event in group)
            text = f"{counted}: {len(group)}. Reasons: " + "; ".join(
                f"{reason} ({count})" for reason, count in reasons.most_common(REASONS)) + "."
            if len(reasons) > REASONS:
                text += f" The text shows {REASONS} of {len(reasons)} reasons. The events of `evidence` hold each one."
            if kind == "check.stop" and not permitted:
                text += FOUR_CASES.format(ident)
            # A warning lets the work go on, so its priority puts it after each stop.
            key = ident + ":permitted" if permitted else ident
            rows.append(dict(id=key, item=key, check=kind, kb=None, kind="failure", component=file, cause=f"{place} {verb}.",
                             text=text, occurrences=len(group), priority=-1 if kind == "check.warning" else 0, refs=[],
                             evidence=[event["event_id"] for event in group], **({"permitted": True} if permitted else {})))
    return sorted(rows, key=lambda row: ("permitted" in row, -row["priority"], -row["occurrences"]))


def orders(setting):
    """Return the reference and the words of each owner decision in the project log."""
    if not setting["log"]:
        return []
    book = logbook()
    with book.directory(setting["log"]) as fd:
        return [(ref, row.get("subject") or row["text"]) for ref, row in book.load(fd).after(None) if row["kind"] == "decision"]


def check_reply(store, text, *, source=None):
    """Check one reply of the assistant and log each finding when the capture is on."""
    problem, setting = None, None
    try:
        setting = incidents.settings(store, validate_destination=False)
        settled = orders(setting)
    except (OSError, ValueError, KeyError, TypeError) as error:
        settled, problem = [], str(error) if isinstance(error, ValueError) else type(error).__name__
    from .reply_linguistics import passive_findings
    from .state import digest

    found = reply_findings(text, settled)
    linguistic, detector = passive_findings(text)
    ran = detector == "spacy-en-dependency"
    checks = dict(deterministic=dict(ran=True, revision=RULE, languages=["en", "fr"]),
                  linguistic=dict(ran=ran, language="en", status=detector,
                                  version=getattr(sys.modules.get("spacy"), "__version__", None) if ran else None))
    deterministic = list(found)
    for row in linguistic:
        if not any(other["rule"] == row["rule"] and row["start"] < other["end"] and other["start"] < row["end"]
                   for other in deterministic):
            found.append(row)
    found.sort(key=lambda row: (row["start"], row["end"], row["rule"]))
    groups = {}
    for row in found:
        groups.setdefault((row["rule"], row.get("order")), []).append(row)
    logged = 0
    pending, unavailable, conflicts, queued = [], [], [], {}
    for (rule, order), rows in groups.items():
        first = rows[0]
        fields = dict(rule=rule, revision=RULE, count=len(rows), start=first["start"], end=first["end"])
        fields["detector"] = first.get("detector", "deterministic")
        if order:
            fields["order_ref"] = order
        if source:
            fields["source_event_id"] = source
        if setting and setting["message_text"]:
            fields["excerpt_json"] = json.dumps([text[row["start"]:row["end"]] for row in rows])
        ident = incidents._event_id(store, "reply.finding", fields)
        if source and setting and setting["enabled"]:
            from .failure_observation import queue_reply_finding

            ident = digest([store.key, store.session, "reply.finding", source, rule, order])[:32]
        fields["spans"] = [dict(start=row["start"], end=row["end"], detector=row.get("detector", "deterministic"),
                                id=digest([ident, row["start"], row["end"]])[:32]) for row in rows]
        if source and setting and setting["enabled"]:
            state, identity = queue_reply_finding(store, ident, fields)
            if state in {"PENDING", "CONFLICT"}:
                queued[identity] = state
            elif state == "UNAVAILABLE":
                if incidents.emit(store, "reply.finding", event_id=ident, **fields):
                    logged += 1
                else:
                    unavailable.append(ident)
            continue
        if incidents.emit(store, "reply.finding", event_id=ident, **fields):
            logged += 1
        elif setting and setting["enabled"]:
            from .failure_observation import retain

            if retain(store, "reply.finding", ident, fields):
                pending.append(ident)
    if queued:
        from .failure_observation import recover

        try:
            recovery = recover(store)
        except _FAULTS:
            pending.extend(sorted(queued))
        else:
            for ident in recovery["delivered"]:
                if queued.get(ident) == "PENDING":
                    logged += 1
                elif queued.get(ident) == "CONFLICT":
                    conflicts.append(ident)
            pending.extend(ident for ident in recovery["pending"] if ident in queued)
    result = dict(total=len(found), linguistic_detector=detector, detector_checks=checks,
                  findings=[dict(row, cause=CAUSES[row["rule"]], words=text[row["start"]:row["end"]]) for row in found],
                  orders_read=len(settled), logged=logged)
    if pending:
        result["pending"] = pending
    if conflicts:
        result["conflicts"] = conflicts
    if unavailable:
        result["unavailable"] = unavailable
    return dict(result, text=f"No owner order stands in the comparison: {problem}.") if problem else result


def host_transcript(store, path):
    """Accept an owner-owned JSONL transcript from the project or a host transcript directory."""
    if not isinstance(path, str):
        return None
    try:
        candidate = Path(path)
        root = Path.home()
        allowed = (store.project, root / ".codex" / "sessions", root / ".claude" / "projects")
        if candidate.suffix == ".jsonl" and candidate.is_absolute() and candidate.resolve(strict=True) == candidate:
            if any(candidate.is_relative_to(directory) for directory in allowed) and candidate.stat().st_uid == os.getuid():
                return path
    except (OSError, ValueError):
        pass
    return None


def last_reply(path, before=None, *, diagnostics=None):
    """Read a bounded tail. Ignore earlier fragments and intermediate assistant commentary."""
    info_out = diagnostics if diagnostics is not None else {}
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            raise ValueError("the transcript is no regular file of this user")
        offset = max(0, info.st_size - 8_000_000)
        info_out.update(truncated=bool(offset), reply_status="empty")
        stream.seek(max(0, offset - 1))
        previous = stream.read(1) if offset else b""
        data = stream.read(info.st_size - offset)
        if previous and previous != b"\n":
            data = data.partition(b"\n")[2]
            info_out["reply_status"] = "truncated"
    limit = datetime.fromisoformat(before) if before else None
    for line in reversed(data.splitlines()):
        try:
            row = json.loads(line)
            if limit and datetime.fromisoformat(row["timestamp"]) > limit:
                info_out["reply_status"] = "outside_window"
                continue
            if (row.get("type") == "user" or
                    row.get("type") == "response_item" and row["payload"].get("role") == "user" or
                    row.get("type") == "event_msg" and row["payload"].get("type") in ("user_message", "task_started")):
                info_out["reply_status"] = "no_current_reply"
                return None
            if row.get("type") == "assistant":
                message = row["message"]
            elif row.get("type") == "response_item" and row["payload"].get("role") == "assistant":
                message = row["payload"]
                if message.get("type") != "message" or message.get("phase") not in (None, "final_answer"):
                    continue
            else:
                info_out["reply_status"] = "unsupported"
                continue
            content = message["content"]
            text = content if isinstance(content, str) else "\n\n".join(
                part["text"] for part in content if part.get("type") in ("text", "output_text"))
            if text.strip():
                from .state import digest

                ident = row.get("uuid") or message.get("id")
                info_out["reply_status"] = "checked"
                if not isinstance(ident, str) or not incidents._identifier(ident):
                    ident = digest([os.fspath(path), row.get("timestamp"), message])
                return ident, text
            info_out["reply_status"] = "unsupported"
            return None
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            info_out["reply_status"] = "unsupported"
    return None


_DIRECT_REPLY = "ENGINEERING_SKILLS_DIRECT_REPLY"


def detach(store, words, *, stdin=subprocess.DEVNULL, output=subprocess.DEVNULL, env=None, held=()):
    """Start one eng_sk command of this session as its own process. The caller waits for no result.

    The process holds the open locks of `held` until its end."""
    session = ["--session", str(store.session)] if store.session else []
    return subprocess.Popen([sys.executable, "-B", str(PACKAGE / "scripts/eng_sk.py"), *session, *words], cwd=store.project,
                            stdin=stdin, stdout=output, stderr=output, close_fds=True, start_new_session=True,
                            pass_fds=held, env={**os.environ, **(env or {})})


def start_collect(store, transcript=None, before=None, compact=False, *, submission=None, trigger=None, direct=None):
    """Start the collection as a detached process. The hook waits for no result."""
    if not incidents.enabled(store):
        return
    token = _request(store, trigger or ("UserPromptSubmit" if before else "SessionStart"), submission)
    worker_ticket = ""
    if compact:
        from .dreamon_run import worker_ticket as ticket

        worker_ticket = json.dumps(ticket(store)) if store.snapshot().get("dreamon_stages", {}).get("enabled") else ""
    command = ["capture", "collect"]
    if transcript:
        command += ["--transcript", transcript]
        if before:
            command += ["--before", before]
    if compact:
        command.append("--compact")
    try:
        worker = detach(store, command, stdin=subprocess.PIPE if direct else subprocess.DEVNULL,
                        env={_REQUEST: token or "", _WORKER_TICKET: worker_ticket, _DIRECT_REPLY: "1" if direct else ""})
        if direct:
            # Close the private pipe before the detached collector starts checking the text.
            with worker.stdin as stream:
                stream.write(json.dumps(direct).encode("ascii"))
    except _FAULTS as error:
        from .failure_observation import observe

        _finish(store, token, error=type(error).__name__)
        observe(store, "worker", "FAILED", source_event_id=token, operation="capture.collect",
                code=type(error).__name__, dispatch=False)
        print(f"incident capture gap: collection start failed ({type(error).__name__})", file=sys.stderr, flush=True)


def run(store, mode, *, log=None, reply=None, transcript=None, before=None, compact=False):
    """Run one form of `eng_sk capture`."""
    if log is not None and mode != "on":
        raise ValueError("--log belongs to eng_sk capture on")
    if transcript is not None and mode != "collect":
        raise ValueError("--transcript belongs to eng_sk capture collect")
    if compact and mode != "collect":
        raise ValueError("--compact belongs to eng_sk capture collect")
    if mode in ("on", "off"):
        result = turn_on(store, log) if mode == "on" else turn_off(store)
        if store.snapshot().get("dreamon_stages"):
            with store.transaction() as state:
                controls = state["dreamon_stages"]
                controls.pop("owns_capture", None)
                if mode == "off":
                    controls["enabled"] = False
        return result
    if mode == "status":
        return status(store)
    if mode == "todo":
        from .failure_observation import todo

        return todo(store)
    if mode == "check":
        if not (reply or "").strip():
            raise ValueError("supply the text of the reply on standard input")
        token = _request(store, "capture check") if incidents.enabled(store) else None
        try:
            result = check_reply(store, reply)
        except Exception as exc:
            _finish(store, token, error=type(exc).__name__)
            raise
        _finish(store, token, dict(reply_status="checked", linguistic_detector=result["linguistic_detector"],
                                   detector_checks=result["detector_checks"]))
        return result
    token = os.environ.pop(_REQUEST, None)
    launched = token
    worker_ticket = os.environ.pop(_WORKER_TICKET, None)
    if token is None and transcript is not None and incidents.enabled(store):
        token = _request(store, "capture collect")
    try:
        if token is not None and not incidents.enabled(store):
            _finish(store, token, error="capture_off_or_unavailable")
            return dict(status="SKIPPED", reason="capture_off_or_unavailable")
        direct = None
        if os.environ.pop(_DIRECT_REPLY, "") == "1" and launched is not None:
            identity, message = json.load(sys.stdin)
            if not incidents._identifier(identity) or not isinstance(message, str) or not message.strip():
                raise ValueError("invalid final reply")
            direct = identity, message
        result = _collect_reply(store, transcript, before, compact, worker_ticket=worker_ticket,
                                launched=launched, direct=direct)
    except Exception as exc:
        _finish(store, token, error=type(exc).__name__)
        raise
    _finish(store, token, result)
    return result


def _compact(store, **options):
    done = logbook().compact(incidents.settings(store)["log"], **options)
    return {key: done[key] for key in ("state", "read", "damaged", "diagnostics", "pending", "coverage", "pointer")
            if key in done}


def _collect_reply(store, transcript, before, compact, *, worker_ticket=None, launched=None, direct=None):
    if worker_ticket:
        from . import dreamon_run

        ticket = json.loads(worker_ticket)
        current = dreamon_run.worker_ticket(store)
        if current["capture"] != ticket.get("capture") or current["policy"] != ticket.get("policy"):
            return dict(status="SKIPPED", reason="worker_superseded")
    else:
        ticket = None
    diagnostics = dict(reply_status="no_transcript")
    checked = None
    if transcript is not None or direct:
        try:
            found = None
            if transcript is not None:
                try:
                    found = last_reply(transcript, before, diagnostics=diagnostics)
                except (OSError, ValueError):
                    if not direct:
                        raise
            if direct:
                # A matching transcript supplies the same ID on the next prompt.
                if not found or found[1] != direct[1]:
                    found = direct
                diagnostics["reply_status"] = "checked"
            analysis = check_reply(store, found[1], source=found[0]) if found else None
            if analysis is not None:
                diagnostics["linguistic_detector"] = analysis["linguistic_detector"]
                diagnostics["detector_checks"] = analysis["detector_checks"]
            checked = analysis["logged"] if analysis is not None else 0
        except (OSError, ValueError) as error:
            diagnostics["reply_status"] = "unavailable"
            from .failure_observation import observe

            if launched:
                observe(store, "reply", "UNAVAILABLE", source_event_id=launched,
                        operation="transcript.read", code=type(error).__name__, dispatch=False)
            checked = f"The transcript gives no reply: {type(error).__name__}."
    if compact and (ticket is not None or worker_ticket is None and
                    store.snapshot().get("dreamon_stages", {}).get("enabled")):
        from . import dreamon_run

        if ticket is None:
            ticket = dreamon_run.worker_ticket(store)

        def verify_capture():
            current = dreamon_run.worker_ticket(store)
            if (current["capture"] is None or current["capture"] != ticket["capture"]
                    or current["policy"] != ticket["policy"]):
                raise ValueError("collection permission changed")

        result = dict(status="PARTIAL", reason="capture unavailable")
        try:
            # The project log has its own lock. The capture never waits for a DreamOn run or for another DreamOn tool.
            verify_capture()
            result, measurement = dreamon_run.collect_once(store, before_write=verify_capture)
            result["dreamon"] = dreamon_run.after_event(store, measurement, ticket=ticket)
        except dreamon_run.FAULTS as exc:
            if current := dreamon_run.dreamon.running(store):
                # Another tool holds the project lock. DreamOn compact works now, and the next event consolidates.
                result["dreamon"] = dict(status="SKIPPED", reason="another run holds the project lock", current=current)
                try:
                    verify_capture()
                    result["compaction"] = _compact(store, before_write=verify_capture)
                except dreamon_run.FAULTS as error:
                    result["compaction"] = dict(state="failed", reason=str(error))
            else:
                result["dreamon"] = dict(status="PARTIAL", reason=type(exc).__name__)
        return result if transcript is None and not direct else dict(result, reply_findings=checked, **diagnostics)
    result = collect(store, dispatch=not compact)
    if compact and incidents.enabled(store):
        result["compaction"] = _compact(store)
    return result if transcript is None and not direct else dict(result, reply_findings=checked, **diagnostics)
