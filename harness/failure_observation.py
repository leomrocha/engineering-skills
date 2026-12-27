"""Append operational failures to the project evidence stream with durable retry."""

from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
import os
import sqlite3
import sys

from . import incidents
from .state import digest, private

CHANNELS = frozenset({"hook", "activity", "reply", "cli", "mcp", "worker", "tool", "effect"})
FAILURES = incidents.FAILURES | {"VIOLATION", "UNAVAILABLE", "CALLBACK_MISSING"}
FAULTS = (OSError, ValueError, TypeError, KeyError, sqlite3.Error)


@contextmanager
def _pending(store):
    path = private(store.base) / "failure-observation.sqlite3"
    fd = os.open(path, os.O_CREAT | os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, 0o600)
    try:
        incidents._private_info(os.fstat(fd))
    finally:
        os.close(fd)
    with closing(sqlite3.connect(path, timeout=1)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS observation (
            id TEXT PRIMARY KEY, payload TEXT NOT NULL, delivered INTEGER NOT NULL DEFAULT 0,
            append_error TEXT
        )""")
        db.execute("BEGIN IMMEDIATE")
        yield db


def _deliver(db, store, rows, known=(), *, message_text=False):
    delivered = []
    remaining = []
    for ident, payload in rows:
        fields = json.loads(payload)
        if not message_text:
            fields.pop("message", None)
            fields.pop("excerpt_json", None)
        kind = fields.pop("_kind", "failure.observation")
        result = ident if ident in known else incidents.emit(store, kind, event_id=ident, durable=True, **fields)
        if result is None:
            db.execute("UPDATE observation SET append_error='event append failed' WHERE id=?", (ident,))
            remaining.append(ident)
        else:
            db.execute("UPDATE observation SET delivered=1 WHERE id=?", (ident,))
            delivered.append(ident)
    return delivered, remaining


def retain(store, kind, ident, fields):
    """Keep the original typed evidence when the capture append fails."""
    try:
        payload = json.dumps(dict(fields, _kind=kind), sort_keys=True)
        with _pending(store) as db:
            db.execute("INSERT OR IGNORE INTO observation(id, payload, append_error) VALUES (?, ?, ?)",
                       (ident, payload, "event append failed"))
        return True
    except FAULTS as error:
        print(f"incident capture gap: {ident} ({type(error).__name__}). Replay the original event after restoring private state.",
              file=sys.stderr, flush=True)
        return False



def queue_reply_finding(store, ident, fields):
    """Deduplicate a typed reply finding and retain contradictory evidence separately."""
    try:
        with _pending(store) as db:
            prior = db.execute("SELECT payload, delivered FROM observation WHERE id=?", (ident,)).fetchone()
            status = "PENDING"
            if prior:
                previous = json.loads(prior[0])
                evidence = ("count", "start", "end", "spans", "revision")
                if all(previous.get(name) == fields.get(name) for name in evidence):
                    return ("REPEATED" if prior[1] else "PENDING"), ident
                conflict = digest([ident, *(fields.get(name) for name in evidence)])[:32]
                fields = dict(outcome="CONFLICT", channel="reply", operation="reply.check",
                              code="finding_changed", conflicts_with=ident, source_event_id=fields["source_event_id"],
                              spans=fields["spans"], revision=fields["revision"],
                              reported_start=fields["start"], reported_end=fields["end"], reported_count=fields["count"])
                ident = conflict
                status = "CONFLICT"
            kind = "failure.observation" if status == "CONFLICT" else "reply.finding"
            payload = json.dumps(dict(fields, _kind=kind), sort_keys=True)
            inserted = db.execute("INSERT OR IGNORE INTO observation(id, payload) VALUES (?, ?)",
                                  (ident, payload)).rowcount
            return (status if inserted else "REPEATED"), ident
    except FAULTS as error:
        print(f"incident capture gap: {ident} private retry storage unavailable ({type(error).__name__}).",
              file=sys.stderr, flush=True)
        return "UNAVAILABLE", ident

def recover(store):
    """Retry pending writes by original ID after restoring the authorized destination."""
    setting = incidents.settings(store, validate_destination=False)
    if not setting["enabled"] or not (store.base / "failure-observation.sqlite3").exists():
        return dict(delivered=[], pending=[])
    with _pending(store) as db:
        rows = db.execute("SELECT id, payload FROM observation WHERE delivered=0 ORDER BY rowid").fetchall()
        if not rows:
            return dict(delivered=[], pending=[])
        try:
            known = {event["event_id"] for event, _, _ in incidents.frames(incidents.read_capture(store)) if event}
        except FAULTS:
            return dict(delivered=[], pending=[ident for ident, _ in rows])
        delivered, remaining = _deliver(db, store, rows, known, message_text=setting["message_text"])
        return dict(delivered=delivered, pending=remaining)


def observe(store, channel, outcome, *, source_event_id=None, operation=None, code=None,
            host_session=None, goal_revisions=None, case=None, retry_of=None, dispatch=True, tool_use_id=None):
    """Observe one typed outcome through the existing owner-controlled recorder."""
    if (type(channel) is not str or channel not in CHANNELS or type(outcome) is not str
            or (outcome not in FAILURES and not (outcome in {"VERIFIED", "ACKNOWLEDGED"} and retry_of))):
        return dict(status="IGNORED")
    try:
        setting = incidents.settings(store, validate_destination=False)
    except FileNotFoundError:
        return dict(status="DISABLED")
    except FAULTS as error:
        return dict(status="UNAVAILABLE", reason=type(error).__name__)
    if not setting["enabled"]:
        return dict(status="DISABLED")

    fields = dict(channel=channel, outcome=outcome)
    for key, value in dict(source_event_id=source_event_id, operation=operation, code=code,
                           host_session=host_session, case=case, retry_of=retry_of).items():
        if incidents._identifier(value):
            fields[key] = value
    if channel in {"cli", "tool"} and incidents._identifier(tool_use_id) and "host_session" in fields:
        fields["tool_use_id"] = tool_use_id
    if incidents._valid_goal_revisions(goal_revisions):
        fields["goal_revisions"] = goal_revisions
    source = fields.get("source_event_id") or incidents._event_id(store, "failure.observation", {})
    ident = digest([store.key, fields.get("host_session") or store.session, channel, fields.get("operation"), source])[:32]
    if "tool_use_id" in fields:
        ident = digest([ident, tool_use_id])[:32]
    observed_at = datetime.now(timezone.utc).isoformat()
    created = False
    try:
        # Keep the original receipt durable before trying the append.
        with _pending(store) as db:
            prior = db.execute("SELECT payload, delivered FROM observation WHERE id=?", (ident,)).fetchone()
            status = "RECORDED"
            if prior:
                previous = json.loads(prior[0])
                previous.pop("observed_at")
                if previous == fields:
                    return dict(status="REPEATED" if prior[1] else "PENDING", event_id=ident)
                original = ident
                ident = digest([ident, fields])[:32]
                fields.update(conflicts_with=original, reported_outcome=outcome, outcome="CONFLICT")
                status = "CONFLICT"
            payload = json.dumps(dict(fields, observed_at=observed_at), sort_keys=True)
            created = db.execute("INSERT OR IGNORE INTO observation(id, payload) VALUES (?, ?)",
                                 (ident, payload)).rowcount == 1
        if not created:
            return dict(status="REPEATED", event_id=ident)
        with _pending(store) as db:
            row = db.execute("SELECT payload FROM observation WHERE id=? AND delivered=0", (ident,)).fetchone()
            remaining = _deliver(db, store, [(ident, row[0])])[1] if row else []
        if remaining:
            return dict(status="PENDING", event_id=ident, recovery="restore capture destination and run eng_sk capture collect")
        if setting["log"] and dispatch:
            from .capture import start_collect

            start_collect(store, trigger=f"{channel} observation")
        return dict(status=status, event_id=ident)
    except FAULTS as error:
        recovery = ("run eng_sk capture collect with the authorized destination restored" if created
                    else "replay the original outcome with its source event ID after restoring private state")
        print(f"incident capture gap: {ident} ({type(error).__name__}). {recovery}.", file=sys.stderr, flush=True)
        return dict(status="PENDING" if created else "UNAVAILABLE", event_id=ident, recovery=recovery)


def append_operation(store, fields):
    """Preserve the existing activity or effect incident and dispatch its collection."""
    try:
        setting = incidents.settings(store, validate_destination=False)
    except FAULTS:
        return None
    if not setting["enabled"]:
        return None
    fields = dict(fields)
    ident = fields.pop("event_id", None) or incidents._event_id(store, "operation", fields)
    result = incidents.emit(store, "operation", event_id=ident, **fields)
    qualifying = fields["status"] in FAILURES or (fields["status"] == "VERIFIED" and fields.get("retry_of"))
    if not result and qualifying:
        return ident if retain(store, "operation", ident, fields) else None
    if result and qualifying and setting["log"]:
        from .capture import start_collect

        start_collect(store, trigger=f"{fields.get('channel', 'activity')} observation")
    return result


def same_scope(previous, row):
    return previous is not None and all(row.get(key) == previous.get(key) for key in
                                        ("session", "host_session", "channel", "operation", "goal_revisions",
                                         "request_id", "stage_id", "goal_id", "goal_revision", "work_revision", "target"))


def occurrence(row, first):
    """Keep distinct receipts while selecting one log case per explicit host invocation."""
    ident = row["event_id"]
    tool = row.get("tool_use_id")
    host = row.get("host_session")
    if (row.get("kind") == "failure.observation" and row.get("outcome") == "FAILED"
            and row.get("channel") in {"tool", "cli"} and not row.get("retry_of")
            and incidents._identifier(tool) and incidents._identifier(host)):
        return first.setdefault((row["project"], host, tool), ident)
    return ident


def todo(store):
    """Read the owner-private incident TODO view from the evidence stream."""
    rows = (event for event, _, _ in incidents.frames(incidents.read_capture(store))
            if event and event.get("project") == store.key and event.get("kind") in {"failure.observation", "reply.finding", "interaction.signal", "operation"})
    seen = set()
    cases, conflicts, followups = {}, [], []
    first, aliases = {}, {}
    for row in rows:
        ident = row["event_id"]
        if ident in seen:
            continue
        seen.add(ident)
        kind = row["kind"]
        outcome = row.get("status") if kind == "operation" else row.get("outcome")
        if kind == "operation":
            row = dict(row, channel=row.get("channel") or ("effect" if row.get("caller") == "direct" else "activity"),
                       code=row.get("failure_code"))
        if outcome == "CONFLICT":
            conflicts.append(dict(event_id=ident, conflicts_with=row.get("conflicts_with"),
                                  **{k: row[k] for k in ("spans", "revision", "source_event_id")
                                     if "spans" in row and k in row}))
        elif kind in {"reply.finding", "interaction.signal"}:
            cases[ident] = dict(event_id=ident, status="SIGNAL", channel="reply" if kind == "reply.finding" else "hook",
                                code=row.get("rule") if kind == "reply.finding" else row.get("signal"),
                                session=row.get("session"), verified_remedies=[], acknowledgments=[],
                                **{k: row[k] for k in ("spans", "revision", "source_event_id", "order_ref",
                                                      "start", "end", "count", "detector") if k in row})
        elif outcome in FAILURES:
            primary = occurrence(row, first)
            if row.get("tool_use_id"):
                receipt = {key: row.get(key) for key in ("event_id", "source_event_id", "operation", "channel", "code")}
                if primary != ident:
                    cases[primary]["sources"].append(receipt)
                    aliases[ident] = (primary, row)
                    continue
            cases[ident] = dict(event_id=ident, status=outcome, channel=row.get("channel"),
                                operation=row.get("operation"), code=row.get("code"), session=row.get("session"),
                                host_session=row.get("host_session"), goal_revisions=row.get("goal_revisions"),
                                recurrence_of=None, verified_remedies=[], acknowledgments=[],
                                **{key: row.get(key) for key in ("request_id", "stage_id", "goal_id", "goal_revision",
                                                                "work_revision", "target")})
            if row.get("tool_use_id"):
                cases[ident].update(tool_use_id=row["tool_use_id"], sources=[receipt])
        if row.get("retry_of") or outcome == "VERIFIED" and kind != "operation":
            followups.append((row, outcome))

    unmatched = []
    for row, outcome in followups:
        ident, prior_id = row["event_id"], row.get("retry_of")
        primary, reference = aliases.get(prior_id, (prior_id, cases.get(prior_id)))
        previous = cases.get(primary)
        consistent = primary != ident and same_scope(reference, row)
        if outcome == "VERIFIED":
            checked = row["kind"] != "operation" or not row.get("reported_status") and (
                row.get("expected") is not None and row.get("actual") is not None)
            if consistent and checked and previous["status"] in FAILURES:
                previous["verified_remedies"].append(ident)
            else:
                unmatched.append(ident)
        elif outcome == "ACKNOWLEDGED" and consistent:
            previous["acknowledgments"].append(ident)
        elif outcome in FAILURES and consistent and previous["status"] in FAILURES:
            cases[ident]["recurrence_of"] = primary
    return dict(incidents=list(cases.values()), todo=[row for row in cases.values() if not row["verified_remedies"]],
                conflicts=conflicts, unmatched_remedies=unmatched)
