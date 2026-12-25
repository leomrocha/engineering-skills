"""Owner-controlled, append-only project incident capture."""

from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import time

from .state import printable, unique_object


_PREFIX = "ENGSK-INCIDENT v1 "
_SUFFIX = " END"
_CONFIG = ".engineering-skills/capture.json"
SIGNAL_LANGUAGES = ("en", "fr")
FAILURES = {"FAILED", "BLOCKED", "INTERRUPTED", "QUARANTINED", "NO_EFFECT", "UNKNOWN"}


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


def local_path(value, name="capture path"):
    """Return a checked relative path below _local."""
    if type(value) is not str:
        raise ValueError(f"{name} must be relative")
    path = Path(value)
    if path.is_absolute() or not path.parts or path.parts[0] != "_local" or any(part in {"", ".", ".."} for part in path.parts):
        raise ValueError(f"{name} must stay under _local")
    return path


def settings(store, *, validate_destination=True):
    """Return the checked owner setting: `enabled`, `path`, and the optional `log` and `message_text`."""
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
    return dict(enabled=value["enabled"], path=destination, log=log, message_text=value.get("message_text", False))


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
        seed = json.dumps([store.key, host_session or store.session, source, kind, ordinal], ensure_ascii=False, separators=(",", ":"))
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
        elif key in {"refs", "input_refs"}:
            if type(value) is not list or not all(map(_identifier, value)):
                raise ValueError("invalid record references")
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


def read_capture(store):
    """Return the bytes of the capture file, also while the capture is off."""
    destination = settings(store)["path"]
    fd = _secure_open(_project(store), str(destination.relative_to(store.project)), os.O_RDONLY)
    try:
        _private_info(os.fstat(fd))
        with os.fdopen(fd, "rb") as stream:
            fd = -1
            return stream.read()
    finally:
        if fd >= 0:
            os.close(fd)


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


def events(store):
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
    for event, diagnostic, _ in frames(raw):
        if diagnostic:
            diagnostics.append(diagnostic)
            continue
        event_id = event["event_id"]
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
    if family is None or not enabled(store):
        return run()
    started = time.monotonic()

    def log(outcome, total=None, reply=None):
        try:
            given_id = (given or {}).get("request_id")
            fields = _ID_FIELDS | _MORE_IDS.get(family, set())
            emit(store, "use", family=family, name=name, outcome=outcome, total=total, elapsed_s=round(time.monotonic() - started, 3),
                 refs=_identifiers(reply, fields), input_refs=_identifiers(given or {}, fields),
                 **({"request_id": given_id} if _identifier(given_id) else {}))
        except Exception:
            pass

    def finished(future):
        if future.cancelled() or future.exception() is not None:
            return log("refused")
        log(*_use(future.result()), future.result())

    try:
        value = run()
    except Exception:
        log("refused")
        raise
    if hasattr(value, "add_done_callback"):
        value.add_done_callback(finished)
    else:
        try:
            outcome = _use(value)
        except Exception:
            return value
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


_SIGNAL_RULE = "direct-signals-6"
_SIGNALS = (
    ("wrong_result", 2, r"\b(?:you used the wrong|you got it wrong|this is wrong|wrong drawing|wrong result|the report is (?:wrong|unreadable|useless)|not what i asked)\b"),
    ("missing_work", 2, r"\b(?:you (?:didn't|did not) (?:do|finish)|you forgot|you left out|you missed|you failed(?: to)?|you omitted)\b"),
    ("unauthorized_action", 3, r"\b(?:you (?:weren't|were not) authorized|you acted without permission|i didn't authorize|unauthorized action)\b"),
    ("repeat_order", 2, r"\b(?:i already told you|i have to keep repeating|you keep repeating|stop repeating)\b"),
    ("correction", 1, r"\b(?:i corrected you|you ignored my correction|i said|i asked(?! (?:the|a|an|our|my) (?:supplier|manufacturer|vendor|client|customer|contractor|workshop|team|colleague|engineer|laboratory|lab)s?\b)|fix this)\b"),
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
    # Version 6: each rule states a relation between the user, the assistant and an earlier action, reply or order.
    ("unauthorized_action", 3, r"\byou (?:can ?not|can['’]?t|must not)\b[^.?\n]{0,40}\bi (?:need|have|want) to do\b"),
    ("unauthorized_action", 3, r"\byou (?:added|made|did|changed|wrote|removed|deleted|set|put)\b[^.!?\n]{0,30}\b(?:is|was|are|were) (?:not (?:accepted|ordered|allowed|authorized|wanted|needed|right|correct)|wrong)\b"),
    ("unauthorized_action", 3, r"\b(?:i (?:did not|didn['’]?t|never) (?:request|ask|order|want|say)(?:ed)?\b|against my (?:orders?|demands?|instructions?|will)\b|you changed my (?:words?|plans?|orders?)\b)"),
    ("unauthorized_action", 3, r"\b(?:violation of (?:the |this )?(?:project|my \w+|orders?|instructions?)\b|(?:that|this|it) is (?:also|again|another|yet another) (?:a )?(?:\w+ )?violation\b(?! of)|violations? should have been (?:logged|recorded))"),
    ("repeat_order", 2, r"\b(?:i (?:had|have)(?: already| \w+ing| \w+gin)? (?:answered|explained|said|decided|told)|how many(?: \w+)? times (?:do|must|did) i|(?:it|that|this) was always like (?:that|this)|always there[^.\n]{0,30}\b(?:said|established|written|decided))\b"),
    ("repeat_order", 2, r"\balready\b[^.\n]{0,60}\b(?:do not|don['’]?t|stop) (?:repeat|redo|re-?invent|duplicat)(?:e|ing)?\b"),
    ("missing_work", 2, r"\byou (?:have not|haven['’]?t|did not|didn['’]?t|never) (?:shown?|told|tell|given?|answer(?:ed)?|done|finished|read|ask(?:ed)?|follow(?:ed)?|used?|log(?:ged)?)\b"),
    ("missing_work", 2, r"\byou should(?: not|n['’]?t)? have \w+(?:ed|en|ne|ad|id|ept)\b"),
    ("wrong_result", 2, r"\byou (?:have |\w+ly )?(?:messed|screwed|ruined|misunderstood|misread|ignored|broke)\b"),
    ("wrong_result", 2, r"\b(?:not what (?:i|we) (?:ordered|wanted|meant|said|discussed|agreed|decided|requested)|(?:do|does)(?: not|n['’]?t) make (?:any )?sense to me|is a (?:bad|wrong) (?:word|term|answer|question))\b"),
    ("wrong_result", 2, r"\bwhat you just did\b[^?\n]{0,120}\b(?:bad|wrong|violation|failure|not)\b"),
    ("wrong_result", 2, r"\b(?:fix(?:es|ed)?|corrections?|corrected|repairs?|repaired) (?:to |of |for |in )?(?:the )?(?:things?|work|changes?|parts?|code|errors?|mistakes?) (?:that )?you (?:did|made|changed|wrote|added)\b"),
    ("correction", 1, r"\bth(?:at|is)(?:['’]?s| is)\b[^.?\n]{0,40}\b(?:i|we) (?:only |just )?(?:wanted|asked|ordered|requested|said)\b"),
    ("correction", 1, r"\A\W*(?:b+u+t+ i (?:(?:only )?(?:wanted|asked|said)|want\b[^.\n]{0,40}\bnot)|(?:no+|nope)[ ,.!;:]*(?:it |that |this )?(?:is|was) not|not (?:the |an? )?\w+, (?:the|an?|only|but|i))\b"),
    ("correction", 1, r"\b(?:orders?|rules?|instructions?) (?:is|are|was|were) (?:only meant|meant (?:to be )?only)\b"),
    ("correction", 1, r"\b(?:you|agents?|assistants?)\b[^.?\n]{0,40}\b(?:ignored?|ignores|skip(?:ped|s)?|violate[ds]?)\b[^.?\n]{0,40}\b(?:orders?|rules?|instructions?|agents\.md|claude\.md)(?!\w)"),
    ("unauthorized_action", 3, r"\b(?:you were(?: not|n['’]?t) supposed to|you (?:just )?(?:\w+ed|wrote|made|put|did|sent)\b[^.\n]{0,60}\bwithout (?:asking|telling|my|permission|an order))\b"),
    ("unauthorized_action", 3, r"\b(?:you changed (?:it|that|this|my|everything)|stop (?:changing|adding|deleting|editing|modifying|moving|rewriting|removing|renaming|making|creating)[^.\n]{0,20}\b(?:my|things|stuff|files?)|stop (?:asking|inventing|guessing))\b"),
    ("unauthorized_action", 3, r"\b(?:that|this|it) (?:was|is) not (?:the|my|an) (?:order|request|question|instruction|task)\b"),
    ("repeat_order", 2, r"\b(?:i (?:\w+ )?told you|i already (?:answered|explained|said|asked|gave|decided|ordered)|why (?:do|did|are|would) you (?:keep|still|always|again|never))\b"),
    ("repeat_order", 2, r"\b(?:you (?:did|made|wrote|added|changed|deleted|removed|put|used|gave|sent|created|forgot)(?: \w+){0,6} again|again,? you (?:did|made|wrote|added|changed|deleted|removed|put|used|gave|sent|created|forgot))\b"),
    ("missing_work", 2, r"\byou still (?:have(?: not|n['’]?t)|did(?: not|n['’]?t)|do(?: not|n['’]?t))\b"),
    ("wrong_result", 2, r"\b(?:your (?:\w+ )?\w+|the \w+ (?:that )?you (?:gave|wrote|made|sent|showed)(?: me)?) (?:is|was|are|were) (?:\w+ )?(?:wrong|false|incorrect|incomplete|unreadable|useless|not (?:correct|right|complete|true))\b"),
    ("correction", 1, r"\b(?:nobody (?:asked|told) you|you were told|you promised|(?:do|does|did)(?: not|n['’]?t) answer my question|wrong \w+, i (?:meant|said|asked)|do what i (?:ordered|asked|said|told))\b"),
    ("correction", 1, r"\byou (?:are |['’]?re |keep |kept )(?:\w+ )?(?:ignoring|skipping|forgetting|breaking|inventing|repeating|guessing|t?changing (?:my|all|every\w*|things))\b"),
    ("unauthorized_action", 3, r"\b(?:arrête[rz]? de (?:modifier|changer|supprimer|ajouter|renommer)[^.\n]{0,20}\b(?:mes|mon|ma|tout)|(?:tu as|vous avez) \w+[^.\n]{0,60}\bsans (?:demander|me demander|permission))\b"),
    ("repeat_order", 2, r"\b(?:je (?:te|vous) l['’]ai (?:dit|demandé|expliqué)|(?:tu as|vous avez) encore \w+)\b"),
    ("missing_work", 2, r"\b(?:tu n['’]as|vous n['’]avez) (?:pas|jamais|toujours pas) (?:suivi|respecté|répondu|lu|écouté|compris|demandé|montré)\b"),
    ("wrong_result", 2, r"\b(?:ta|ton|votre) (?:\w+ )?\w+ (?:est|était) (?:\w+ )?(?:fausse?|faux|incomplète?|incomplet|incorrecte?|erronée?|inutile|illisible)\b"),
    ("unauthorized_action", 3, r"\b(?:je n['’]ai (?:pas|jamais) (?:demandé|ordonné|voulu|dit)|contre mes (?:ordres|instructions|consignes)|(?:tu n['’]as|vous n['’]avez) pas le droit)\b"),
    ("repeat_order", 2, r"\b(?:combien de fois (?:dois|faut|vais)|ça a toujours été comme ça)\b"),
    ("missing_work", 2, r"\b(?:(?:tu ne m['’]as|vous ne m['’]avez) (?:pas|jamais) (?:montré|donné|répondu|dit)|(?:tu aurais|vous auriez) dû)\b"),
    ("wrong_result", 2, r"\b(?:(?:tu as|vous avez) (?:ignoré|mal compris|mal lu|cassé|gâché)|ce n['’]est pas ce que je (?:voulais|veux|demande|demandais)|n['’]a (?:aucun|pas de) sens pour moi)\b"),
    ("correction", 1, r"\A\W*non[ ,.!;:]+(?:ce n['’]est|c['’]est|ça n['’]est) pas\b"),
)

# Text that a client writes into the prompt. The user did not write it.
_CLIENT_TEXT = (r"<(bash-input|bash-stdout|bash-stderr|system-reminder|task-notification|local-command-stdout)>[\s\S]*?(?:</\1>|\Z)"
                r"|\[Request interrupted by user[^\]\n]*\]?")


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


def signal_matches(prompt):
    """Match direct user complaints and ignore quoted examples, client text and technical discussion."""
    masked = _masked(prompt)
    found = []
    for signal, severity, pattern in _signal_patterns():
        for match in pattern.finditer(prompt):
            if not any(masked[match.start():match.end()]):
                found.append(dict(signal=signal, severity=severity, rule=_SIGNAL_RULE,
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
    signals = signal_matches(event["prompt"])
    words = " ".join("".join(char if char.isprintable() else " " for char in event["prompt"]).split())
    submission_id = _append_fd(log_fd, store, "submission", dict(received_at=received, host_time=host_time, **common,
                               **({"message": words} if signals and setting["message_text"] else {})))
    if submission_id is None:
        print("incident capture gap: submission append failed", file=sys.stderr, flush=True)
    for signal in signals:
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
        transcript = event.get("transcript_path")
        if setting["log"] and (signals or isinstance(transcript, str)):
            from . import capture

            capture.start_collect(store, transcript if isinstance(transcript, str) else None, received)
