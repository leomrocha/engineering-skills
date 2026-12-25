"""Owner-controlled, append-only project incident capture."""

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat

from .state import printable, unique_object


_PREFIX = "ENGSK-INCIDENT v1 "
_SUFFIX = " END"
_CONFIG = ".engineering-skills/capture.json"
SIGNAL_LANGUAGES = ("en", "fr")


def _project(store):
    root = Path(store.project)
    if not root.is_absolute() or root.resolve(strict=True) != root or not root.is_dir():
        raise ValueError("unverified project root")
    return root


def _secure_open(root, relative, flags):
    parts = Path(relative).parts
    directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in parts[:-1]:
            next_directory = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory)
            directory = next_directory
        return os.open(parts[-1], flags | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    finally:
        os.close(directory)


def _private_info(info):
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077
            or info.st_nlink != 1):
        raise ValueError("capture files must be owner-private, single-link regular files")
    return info


def _read_config(store, *, validate_destination=True):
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
    if type(value) is not dict or set(value) != {"enabled", "path"} or type(value["enabled"]) is not bool:
        raise ValueError("capture configuration must contain only enabled and path")
    relative = value["path"]
    if type(relative) is not str:
        raise ValueError("capture path must be relative")
    path = Path(relative)
    if path.is_absolute() or not path.parts or path.parts[0] != "_local" or any(part in {"", ".", ".."} for part in path.parts):
        raise ValueError("capture path must stay under _local")
    if path.suffix.lower() != ".md":
        raise ValueError("capture destination must be Markdown")
    destination = root / path
    if validate_destination:
        fd = _secure_open(root, str(path), os.O_RDONLY)
        try:
            _private_info(os.fstat(fd))
        finally:
            os.close(fd)
    return value["enabled"], destination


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
        seed = json.dumps([store.key, host_session or store.session, source, kind, ordinal], ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:32]
    return secrets.token_hex(16)


def _append_fd(fd, store, kind, fields):
    try:
        event_id = fields.pop("event_id", None) or _event_id(store, kind, fields)
        import re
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


def _safe_fields(fields):
    import re
    result = {}
    for key, value in fields.items():
        if not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", key):
            raise ValueError("invalid incident field name")
        if key == "goal_revisions":
            if not _valid_goal_revisions(value):
                raise ValueError("invalid shared goal revisions")
        elif isinstance(value, str):
            if not printable(value):
                raise ValueError("incident fields cannot contain control characters")
        elif value is not None and type(value) not in (int, bool, float):
            raise ValueError("invalid incident field value")
        result[key] = value
    return result


def emit(store, kind, **fields):
    """Append one complete event with one O_APPEND write; return its ID or None."""
    import sys

    try:
        active, destination = _read_config(store, validate_destination=False)
        if not active:
            return None
        root = _project(store)
        fd = _secure_open(root, str(destination.relative_to(root)), os.O_WRONLY | os.O_APPEND)
        try:
            _private_info(os.fstat(fd))
            result = _append_fd(fd, store, kind, fields)
            if result is None:
                print("incident capture gap: append failed", file=sys.stderr, flush=True)
            return result
        finally:
            os.close(fd)
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as error:
        if "active" in locals() and active:
            print(f"incident capture gap: append failed ({type(error).__name__})", file=sys.stderr, flush=True)
        return None


def events(store):
    """Read complete frames on demand and collapse exact retry duplicates."""
    diagnostics = []
    try:
        active, destination = _read_config(store)
        if not active:
            return [], ["incident capture is disabled"]
        fd = _secure_open(_project(store), str(destination.relative_to(store.project)), os.O_RDONLY)
        try:
            _private_info(os.fstat(fd))
            with os.fdopen(fd, "rb") as stream:
                fd = -1
                raw = stream.read()
        finally:
            if fd >= 0:
                os.close(fd)
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as error:
        return [], [f"incident log unavailable: {error}"]
    rows = []
    by_id = {}
    for number, line in enumerate(raw.splitlines(), 1):
        if not line:
            continue
        try:
            decoded = line.decode("utf-8")
            if not decoded.startswith(_PREFIX):
                if decoded.startswith("ENGSK-INCIDENT") or _PREFIX.startswith(decoded):
                    diagnostics.append(f"line {number}: incomplete or unknown frame")
                continue
            if not decoded.endswith(_SUFFIX):
                raise ValueError("incomplete frame")
            event = json.loads(decoded[len(_PREFIX):-len(_SUFFIX)], object_pairs_hook=unique_object)
            if type(event) is not dict or not isinstance(event.get("event_id"), str):
                raise ValueError("event object has no event ID")
        except (UnicodeDecodeError, ValueError, json.JSONDecodeError) as error:
            diagnostics.append(f"line {number}: {error}")
            continue
        event_id = event["event_id"]
        invalid_ids = [key for key in ("project", "session", "request_id", "goal_id", "goal_revision", "stage_id",
                                             "operation", "input_digest", "status", "kind", "attempt_id", "retry_of",
                                             "target", "caller", "work_revision")
                       if key in event and event[key] is not None
                       and type(event[key]) not in (str, int, float, bool)]
        if "goal_revisions" in event and not _valid_goal_revisions(event["goal_revisions"]):
            diagnostics.append(f"line {number}: invalid shared goal revisions")
            continue
        if invalid_ids:
            diagnostics.append(f"line {number}: non-scalar ID field")
            continue
        identity = (event.get("project"), event.get("session"), event_id)
        previous = by_id.get(identity)
        if previous is None:
            by_id[identity] = event
            rows.append(event)
        else:
            comparable = lambda value: {key: item for key, item in value.items()
                                        if key not in {"captured_at", "received_at", "duration_ms"}}
            if comparable(previous) != comparable(event):
                diagnostics.append(f"event ID {event_id} has conflicting entries")
                rows.append(event)
    return rows, diagnostics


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


def signal_matches(prompt):
    """Match direct user complaints and ignore quoted examples and technical discussion."""
    import re

    revision = "direct-signals-5"
    patterns = (
        ("wrong_result", 2, r"\b(?:you used the wrong|you got it wrong|this is wrong|wrong drawing|wrong result|the report is (?:wrong|unreadable|useless)|not what i asked)\b"),
        ("missing_work", 2, r"\b(?:you (?:didn't|did not) (?:do|finish)|you forgot|you left out|you missed|you failed(?: to)?|you omitted)\b"),
        ("unauthorized_action", 3, r"\b(?:you (?:weren't|were not) authorized|you acted without permission|i didn't authorize|unauthorized action)\b"),
        ("repeat_order", 2, r"\b(?:i already told you|i have to keep repeating|you keep repeating|stop repeating)\b"),
        ("correction", 1, r"\b(?:i corrected you|you ignored my correction|i said|i asked|fix this)\b"),
        ("frustration", 4, r"\b(?:i am exhausted|i['’]m exhausted|i give up|i am done|i['’]m done|i got tired and angry|you abandoned this|you left me without)\b"),
        ("frustration", 2, r"\b(?:i am frustrated|i['’]m frustrated)\b"),
        # "a furious wind" and "a useless member" are technical text. The sentence must speak of the user or the assistant.
        ("rage", 4, r"\b(?:i(?:['’]m| am)(?: \w+)? (?:furious|enraged|raging)|(?:makes?|made|making|drives?|drove) me (?:furious|mad|rage)|(?:in|full of|pure) (?:a )?rage)\b"),
        ("insult", 4, r"\b(?:idiot|idiotic|moron|jackass|fuckgin|fucking|(?:you(?:['’]re| are)|this is|that(?:['’]s| is)|it(?:['’]s| is))(?: \w+)? (?:stupid|useless|incompetent)"
                      r"|(?:stupid|useless|incompetent) (?:assistant|agent|bot|machine|answer|reply|ai))\b"),
        ("wrong_result", 2, r"\b(?:tu as utilisé le mauvais|vous avez utilisé le mauvais|(?:tu t['’]es|vous vous êtes) tromp[ée]e?s?|(?<!\bsi )c['’]est faux|(?:mauvais|faux) résultat|mauvais plan|le rapport est (?:faux|illisible|inutile)|(?:ce n['’]est|c['’]est) pas ce que j['’]ai demandé)\b"),
        ("missing_work", 2, r"\b(?:tu (?:n['’])?as (?:pas (?:fait|fini|terminé)|oublié|omis)|vous (?:n['’])?avez (?:pas (?:fait|fini|terminé)|oublié|omis))\b"),
        ("unauthorized_action", 3, r"\b(?:je (?:ne )?t['’]ai pas autorisé|je (?:ne )?vous ai pas autorisé|je n['’]ai pas autorisé|sans (?:ma permission|mon autorisation)|action non autorisée)\b"),
        ("repeat_order", 2, r"\b(?:(?:je (?:te |vous )?l['’]|je t['’]|j['’])ai déjà dit|(?:combien de fois )?(?:dois-je|je dois) (?:encore )?(?:te |vous )?(?:le )?répéter|arrête de répéter)\b"),
        ("correction", 1, r"\b(?:je t['’]ai corrigé|je vous ai corrigé|tu as ignoré ma correction|vous avez ignoré ma correction|j['’]ai (?:dit|demandé)|corrige (?:ça|cela))\b"),
        ("frustration", 4, r"\b(?:je suis (?:épuisée?|à bout)|j['’]abandonne|j['’]en ai (?:marre|assez)|j['’]en peux plus)\b"),
        ("frustration", 2, r"\bje suis (?:frustrée?|déçue?)\b"),
        ("rage", 4, r"\b(?:je suis (?:\w+ )?(?:furieux|furieuse|enragée?|en (?:colère|rage))|ça me (?:rend (?:fou|folle)|met en (?:colère|rage)))\b"),
        ("insult", 4, r"\b(?:imbécile|abruti|crétin|connard|(?:tu es|t['’]es|vous êtes)(?: \w+)? (?:nul(?:le)?|inutile|incompétente?)|(?:tu es|t['’]es|vous êtes|c['’]est)(?: \w+)? (?:stupide|débile|idiote?))\b"),
    )
    masked = [False] * len(prompt)
    spans = list(re.finditer(r"```[\s\S]*?(?:```|$)|`[^`]*`|\"[^\"]*\"|(?<!\w)'[^'\n]*'(?!\w)", prompt))
    spans += list(re.finditer(r"“[^”]*”|‘[^’]*’|(?m:^[ \t]*>[^\n]*)", prompt))
    spans += list(re.finditer(r"(?im)^\s*(?:example|log|metric(?:s)?|benchmark|ratio|threshold|code)\b[^\n]*", prompt))
    for match in spans:
        masked[match.start():match.end()] = [True] * (match.end() - match.start())
    found = []
    for signal, severity, pattern in patterns:
        for match in re.finditer(pattern, prompt, re.IGNORECASE):
            if not any(masked[match.start():match.end()]):
                found.append(dict(signal=signal, severity=severity, rule=revision,
                                  start=match.start(), end=match.end()))
    found.sort(key=lambda row: (row["start"], row["end"], row["signal"]))
    for ordinal, row in enumerate(found, 1):
        row["ordinal"] = ordinal
    return found


def capture_hook(store, event, route, response_size):
    """Capture one enabled host submission around the read-only router call."""
    if (type(event) is not dict or event.get("hook_event_name") != "UserPromptSubmit"
            or not isinstance(event.get("prompt"), str)
            or any(event.get(flag) is True for flag in ("replay", "inspection", "simulation"))):
        return None
    import sys
    import time

    try:
        root = _project(store)
        cwd_value = event.get("cwd")
        cwd = Path(cwd_value).resolve(strict=True) if isinstance(cwd_value, str) else Path.cwd().resolve(strict=True)
        if not cwd.is_relative_to(root):
            return None
        active, destination = _read_config(store, validate_destination=False)
        if not active:
            return None
        log_fd = None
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
    try:
        log_fd = _secure_open(root, str(destination.relative_to(root)), os.O_WRONLY | os.O_APPEND)
        _private_info(os.fstat(log_fd))
    except (OSError, ValueError, TypeError):
        if "log_fd" in locals() and log_fd is not None:
            os.close(log_fd)
        print("incident capture gap: invalid destination or append open failed", file=sys.stderr, flush=True)
        return None
    current = event.get("task_context", {}).get("current_task") if isinstance(event.get("task_context"), dict) else None
    request_id = None
    goal_id = None
    if isinstance(current, dict) and isinstance(current.get("request_id"), str):
        job = state.get("jobs", {}).get(current["request_id"])
        if (isinstance(job, dict) and job.get("session") == store.session and job.get("project") == store.key
                and current.get("project") == store.key):
            from .state import digest
            if current.get("receipt_digest") == digest(job):
                request_id = job.get("request_id")
                candidate_goal = job.get("goal_id")
                if isinstance(candidate_goal, str) and candidate_goal in state.get("decision_goals", {}):
                    goal_id = candidate_goal
    received = datetime.now(timezone.utc).isoformat()
    host_session = event.get("session_id") if isinstance(event.get("session_id"), str) else None
    source_event_id = event.get("event_id") if isinstance(event.get("event_id"), str) else None
    host_time = event.get("timestamp") if isinstance(event.get("timestamp"), str) else None
    common = dict(host_session=host_session, source_event_id=source_event_id, request_id=request_id, goal_id=goal_id,
                  delivery_identity="host_event_id" if source_event_id else "unavailable")
    submission_id = _append_fd(log_fd, store, "submission", dict(received_at=received, host_time=host_time, **common))
    if submission_id is None:
        print("incident capture gap: submission append failed", file=sys.stderr, flush=True)
    for signal in signal_matches(event["prompt"]):
        fields = dict(signal=signal["signal"], severity=signal["severity"], ordinal=signal["ordinal"],
                      rule=signal["rule"], start=signal["start"], end=signal["end"],
                      source_event_id=source_event_id, host_session=host_session, request_id=request_id,
                      goal_id=goal_id, submission_event_id=submission_id,
                      delivery_identity="host_event_id" if source_event_id else "unavailable")
        if _append_fd(log_fd, store, "interaction.signal", fields) is None:
            print("incident capture gap: interaction signal append failed", file=sys.stderr, flush=True)
    started = time.monotonic()
    try:
        response = route(store, event)
        elapsed = round((time.monotonic() - started) * 1000)
        outcome = "blocked" if response.get("decision") == "block" else (
        "routed" if response.get("hookSpecificOutput") else "unrouted")
        route_id = _append_fd(log_fd, store, "route", dict(source_event_id=source_event_id,
            host_session=host_session, request_id=request_id, goal_id=goal_id, submission_event_id=submission_id,
            delivery_identity="host_event_id" if source_event_id else "unavailable",
            response_bytes=response_size(response), outcome=outcome, duration_ms=elapsed))
        if route_id is None:
            print("incident capture gap: route append failed", file=sys.stderr, flush=True)
        return response
    finally:
        os.close(log_fd)
