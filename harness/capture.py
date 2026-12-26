"""Owner setting of the event capture, and the step that turns events into entries of the project log."""

from datetime import datetime, timezone
import importlib.util
import json
import os
from pathlib import Path
import secrets
import stat
import subprocess
import sys

from . import incidents
from .reply_check import CAUSES, RULE, reply_findings

PACKAGE = Path(__file__).resolve().parents[1]
LOGBOOK = PACKAGE / "skills/verified-improvement/logbook.py"
EVENTS, LOG = "_local/workflow-evidence.md", "_local/project-log"
SETTLE_SECONDS = 60     # A submission without its route event can still get a signal during this time.
_SIGNAL_KINDS = (("correction", incidents.CORRECTION_SIGNALS),
                 ("repetition", {"repeat_order"}), ("frustration", {"frustration", "rage", "insult"}))


def logbook():
    """Return the program of the project log. The harness writes entries through its append only."""
    name = "engineering_skills_logbook"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, LOGBOOK)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        sys.modules[name] = module
    return sys.modules[name]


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


def status(store):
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
    """Yield the log entry of each event that needs one, with the end position of its event.

    `rows` holds each event of the capture file with its end position. None in place of an entry marks an open submission.
    """
    seen, signals, messages, routed, failures = set(), {}, {}, set(), {}
    kept = []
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
            failures[event["event_id"]] = failures.get(event.get("retry_of"), event["event_id"])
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
        elif (kind == "work.reported" and event.get("status") == "REPORTED"
              and type(event.get("failures")) is int and event["failures"] > 0):
            yield dict(base, kind="finding", component="reported work", event_id=event["event_id"],
                       outcome="not confirmed", text=f"The writer reported {event['failures']} failures. "
                       f"Check the journal before assigning a cause. Event: {event['event_id']}."), end
        elif kind == "operation" and event["event_id"] in failures:
            name, code = event.get("operation") or "without a name", event.get("failure_code")
            entry = dict(base, kind="failure", component=str(name), event_id=event["event_id"], case=failures[event["event_id"]],
                         outcome="not fixed", text=f"The operation {name} gives the status {event['status']}. "
                         + (f"Reason code: {code}. " if code else "The event holds no reason code. ") + f"Event: {event['event_id']}.")
            if code:
                entry["cause"] = f"{name}: {code}"
            yield entry, end
        elif kind == "operation" and event.get("status") == "VERIFIED" and event.get("retry_of") in failures:
            name, case = event.get("operation") or "without a name", failures[event["retry_of"]]
            yield dict(base, kind="correction", component=str(name), event_id=event["event_id"], case=case, outcome="fixed",
                       text=f"The operation {name} gives the status VERIFIED after a retry of the event {case}."), end
        elif kind == "reply.finding" and event.get("rule") in CAUSES:
            text = (f"{CAUSES[event['rule']]}. Places in the reply: {event.get('count')}, the first one at the characters {event.get('start')} to "
                    f"{event.get('end')}. Rules: {event.get('revision')}. Event: {event['event_id']}.")
            if event.get("order_ref"):
                text += f" Entry of the order: {event['order_ref']}."
            if message_text and event.get("message"):
                text += f" Words of the reply: {event['message']}"
            yield dict(base, kind="failure", component="agent reply", event_id=event["event_id"], cause=CAUSES[event["rule"]],
                       outcome="not confirmed" if event["rule"] == "settled-point" else "not fixed", text=text), end


def collect(store, *, dispatch=True, accounting=None):
    """Append one log entry for each new signal, failure, recovery and finding. A repeated call adds none."""
    setting = incidents.settings(store)
    if not setting["log"]:
        raise ValueError("the capture setting names no project log. eng_sk capture on --log FOLDER sets it")
    raw = incidents.read_capture(store)
    # The capture appends complete lines. A line without its end waits for the next call.
    raw = raw[:raw.rfind(b"\n") + 1]
    book, place = logbook(), setting["path"].name
    rows = [(event, end) for event, _, end in incidents.frames(raw) if event and event.get("project") == store.key]
    start = _position(_log_state(setting), setting, len(raw))
    added, conflicts, reached, due = {}, [], len(raw), False
    delivered = []

    def open_log(work):
        with book.directory(setting["log"]) as fd:
            log = book.load(fd)
            log.inspect()
            log.recover()
            return work(log)

    for entry, end in entries(rows, Path(store.project).name, setting["message_text"]):
        if end <= start:
            continue
        if entry is None:
            reached = max((event_end for _, event_end in rows if event_end < end), default=start)
            break

        def add(log):
            if _position(log.state, setting, len(raw)) >= end:
                return None, False      # Another call has added it.
            log.finish_boundary()
            receipt = log.append(entry, book.tokenizer(log.state["reader"]), dict(path=place, bytes=end))
            return receipt["ref"], book.compaction_due(log)

        try:
            ref, due_now = open_log(add)
        except ValueError as error:
            if str(error) != "retry event differs":
                raise
            conflicts.append(entry["event_id"])
            continue
        due = due or due_now
        if ref:
            if accounting is not None:
                delivered.append((ref, entry))
            added[entry["kind"]] = added.get(entry["kind"], 0) + 1

    def store_position(log):
        if _position(log.state, setting, len(raw)) < reached:
            log.state["collected"] = dict(path=place, bytes=reached)
            log.save()

    open_log(store_position)
    result = dict(collected=sum(added.values()), kinds=added, log=str(setting["log"].relative_to(store.project)),
                  waiting=sum(end > reached for _, end in rows))
    if conflicts:
        result["conflicts"] = conflicts
    if accounting is not None:
        from .state import digest, encode

        received = [event for event, end in rows if start < end <= reached]
        ids = [event["event_id"] for event in received]
        accounting.update(inputs=len(ids), received=len(ids) + result["waiting"], examined=len(ids),
                          outputs=len(delivered), unique=len(set(ids)), duplicates=len(ids)-len(set(ids)),
                          pending=result["waiting"], failed=len(conflicts), revision=digest(raw[start:reached]),
                          output_revision=digest(delivered), evidence=[ref for ref, _ in delivered],
                          bytes_read=reached-start, bytes_written=sum(len(encode(row)) for _, row in delivered))
    if due and dispatch:
        result["compaction"] = book.dispatch(setting["log"], "compact")
    return result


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
        setting = incidents.settings(store)
        settled = orders(setting)
    except (OSError, ValueError, KeyError, TypeError) as error:
        settled, problem = [], str(error) if isinstance(error, ValueError) else type(error).__name__
    found = reply_findings(text, settled)
    groups = {}
    for row in found:
        groups.setdefault((row["rule"], row.get("order")), []).append(row)
    logged = 0
    for (rule, order), rows in groups.items():
        first = rows[0]
        fields = dict(rule=rule, revision=RULE, count=len(rows), start=first["start"], end=first["end"])
        if order:
            fields["order_ref"] = order
        if source:
            fields.update(source_event_id=source, ordinal=sorted(map(str, groups)).index(str((rule, order))))
        if setting and setting["message_text"]:
            fields["message"] = " ".join(text[first["start"]:first["end"]].split())
        logged += incidents.emit(store, "reply.finding", **fields) is not None
    result = dict(total=len(found), findings=[dict(row, cause=CAUSES[row["rule"]], words=text[row["start"]:row["end"]]) for row in found],
                  orders_read=len(settled), logged=logged)
    return dict(result, text=f"No owner order stands in the comparison: {problem}.") if problem else result


def last_reply(path, before=None):
    """Return the ID and the text of the last reply in a client transcript, or None. `before` leaves out later replies."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            raise ValueError("the transcript is no regular file of this user")
        stream.seek(max(0, info.st_size - 8_000_000))
        lines = stream.read().splitlines()
    limit = datetime.fromisoformat(before) if before else None
    for line in reversed(lines):
        try:
            row = json.loads(line)
            if row.get("type") != "assistant":
                continue
            if limit and datetime.fromisoformat(row["timestamp"]) > limit:
                continue
            content = row["message"]["content"]
            text = content if isinstance(content, str) else "\n\n".join(part["text"] for part in content if part.get("type") == "text")
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        if text.strip():
            ident = row.get("uuid")
            return (ident if isinstance(ident, str) and incidents._identifier(ident) else None), text
    return None


def start_collect(store, transcript=None, before=None, compact=False):
    """Start the collection as a detached process. The hook waits for no result."""
    command = [sys.executable, "-B", str(PACKAGE / "scripts/eng_sk.py")]
    if store.session:
        command += ["--session", str(store.session)]
    command += ["capture", "collect"]
    if transcript:
        command += ["--transcript", transcript, "--before", before]
    if compact:
        command.append("--compact")
    try:
        subprocess.Popen(command, cwd=store.project, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         close_fds=True, start_new_session=True)
    except OSError as error:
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
    if mode == "check":
        if not (reply or "").strip():
            raise ValueError("supply the text of the reply on standard input")
        return check_reply(store, reply)
    checked = None
    if transcript is not None:
        try:
            found = last_reply(transcript, before)
            checked = check_reply(store, found[1], source=found[0])["logged"] if found else 0
        except (OSError, ValueError) as error:
            checked = f"The transcript gives no reply: {type(error).__name__}."
    if compact and store.snapshot().get("dreamon_stages", {}).get("enabled"):
        from . import dreamon_run

        result, measurement = dreamon_run.collect_once(store)
        try:
            result["dreamon"] = dreamon_run.command(store, ["run"], automatic=True, captured=measurement)
        except dreamon_run.FAULTS as exc:
            result["dreamon"] = dict(status="PARTIAL", reason=str(exc))
        return result if transcript is None else dict(result, reply_findings=checked)
    result = collect(store, dispatch=not compact)
    if compact:
        done = logbook().compact(incidents.settings(store)["log"])
        result["compaction"] = dict(state=done["state"], read=done["read"], damaged=done.get("damaged", []))
    return result if transcript is None else dict(result, reply_findings=checked)
