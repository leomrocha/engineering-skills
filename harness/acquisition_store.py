"""Store reviewed passages and exact-question answers in a private project database.

The caller supplies current permissions and owns the transaction. An effect writes
one immutable row. A retry can only fill a missing step. Nothing executes source
text, publishes a collection or edits an installed procedure.
"""
from collections import Counter
import json
import sqlite3

from . import acquisition_policy, flags
from .state import digest, encode, require

_EFFECTS = ("stage", "ingest", "index", "authority", "procedure")
_REQUIRED = ("source", "edition", "locator", "original", "claim", "rights", "question", "requirement")


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _within_sources(value, allowed):
    if isinstance(value, dict):
        source = value.get("source")
        if isinstance(source, str) and source not in allowed:
            return False
        return all(_within_sources(child, allowed) for child in value.values())
    if isinstance(value, (list, tuple)):
        return all(_within_sources(child, allowed) for child in value)
    return True


def allowed_candidate(item, request):
    from .engineering_review import project_evidence

    return (isinstance(item, dict) and item.get("source") in request["sources"]
            and _within_sources(item, request["sources"]) and project_evidence(item) == item)


def _gaps(item, request):
    """Keep the original passage intact and never infer an engineering unit."""
    missing = [k for k in _REQUIRED if not _text(item.get(k))]
    for k in ("requirement", "question"):
        if k not in missing and item[k] != request[k]:
            missing.append(k + " differs")
    if item.get("source") not in request["sources"]:
        missing.append("source outside scope")
    if "claim" not in missing and "original" not in missing:
        from kb.check_records import holds
        if item["claim"] not in item["original"] or not holds(item["original"], item["claim"]):
            missing.append("exact passage")
    if _text(item.get("rights")) and item["rights"].strip().casefold() in {"unknown", "restricted", "denied", "none"}:
        missing.append("permission for local use")
    if "opposing" in item and not isinstance(item["opposing"], list):
        missing.append("opposing evidence list")
    if "derivation" in item and not _text(item["derivation"]):
        missing.append("derivation")
    if "supersedes" in item:
        proof = item.get("supersession_evidence")
        if not (_text(item["supersedes"]) and _text(proof) and _text(item.get("original")) and proof in item["original"]):
            missing.append("supersession evidence")
    if flags.unread_date(request.get("date")):
        missing.append("question date")
    else:
        dates = flags.validity(item, request.get("date"))
        missing.extend(dates.get("unread", []))
        if dates["validity"] in {"EXPIRED", "NOT_YET_VALID"}:
            missing.append(dates["validity"])
        if request.get("date") and dates["validity"] == "NO_DATE_IN_SOURCE":
            missing.append("source validity")
        if dates["start"] and dates["last_valid_day"] and not dates.get("unread"):
            if dates["start"][:10] > dates["last_valid_day"]:
                missing.append("validity interval")
    return missing


def _prior(db, scope):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='acquisition_steps'").fetchone():
        return {}
    rows = {}
    for key, effect, content in db.execute(
            "SELECT candidate,effect,body FROM acquisition_steps WHERE scope=? ORDER BY rowid", (scope,)):
        try:
            rows.setdefault(key, {})[effect] = json.loads(content)
        except (ValueError, TypeError):
            rows.setdefault(key, {})[effect] = None
    return rows


def _visible(rows, request):
    return {key: parts for key, parts in rows.items() if not isinstance(parts.get("stage"), dict)
            or allowed_candidate(parts["stage"], request)}


def _write(db, scope, key, effect, body, permit, counts):
    """Recheck policy for each missing effect inside the caller’s write scope."""
    db.execute("SAVEPOINT acquisition_step")
    try:
        # SQLite grants a write reservation on the first write. The primary key also
        # serializes identical submissions from connections with separate snapshots.
        if permit(effect) is not True:
            return False
        db.execute("""CREATE TABLE IF NOT EXISTS acquisition_steps(
                      scope TEXT, candidate TEXT, effect TEXT, body BLOB NOT NULL,
                      PRIMARY KEY(scope,candidate,effect))""")
        result = db.execute("""INSERT INTO acquisition_steps VALUES(?,?,?,?)
                               ON CONFLICT(scope,candidate,effect) DO NOTHING""",
                            (scope, key, effect, encode(body)))
        counts[effect] += result.rowcount
        return True
    except BaseException:
        db.execute("ROLLBACK TO acquisition_step")
        raise
    finally:
        db.execute("RELEASE acquisition_step")


def _index(request, key, item):
    return dict(reference=key, question=request["question"], requirement=request["requirement"],
                revision=request["revision"], target=request["target"], supersedes=item.get("supersedes"))


def _ingested(item):
    return {k: item[k] for k in (*_REQUIRED, "valid_from", "valid_until", "opposing", "derivation",
                                 "supersedes", "supersession_evidence") if k in item}


def _verify(request, rows, gaps):
    """Reconstruct the answer from the index, rechecking passage and source revision."""
    available = {}
    for key, parts in rows.items():
        item = parts.get("stage")
        if not isinstance(item, dict) or digest(item) != key:
            gaps.append(dict(id=key, missing=["intact stage"]))
            continue
        missing = _gaps(item, request)
        if missing:
            gaps.append(dict(id=key, missing=missing))
            continue
        if parts.get("ingest") != _ingested(item) or parts.get("index") != _index(request, key, item):
            gaps.append(dict(id=key, missing=["ingest" if parts.get("ingest") != _ingested(item) else "index"]))
            continue
        available[key] = item
    invalidated = {c["supersedes"] for c in available.values() if "supersedes" in c}
    current = {key: item for key, item in available.items() if key not in invalidated}
    expected = request.get("expected_claim")
    if not _text(expected):
        gaps.append(dict(missing=["independent expected_claim"]))
    claims = {item["claim"] for item in current.values()}
    if not current:
        gaps.append(dict(missing=["indexed answer"]))
    if len(claims) > 1 or any(item.get("opposing") for item in current.values()):
        result = "CONFLICT"
    elif not claims or not _text(expected):
        result = "UNKNOWN"
    else:
        result = "PASS" if expected in claims else "FAIL"
    return current, sorted(invalidated), result


def run(db, request, candidates, action, permit):
    """Process a single scoped request. A read never attempts a write or calls permit."""
    require(action in ("stage", "integrate", "verify"), "invalid acquisition store action")
    require(all(_text(request.get(k)) for k in (*acquisition_policy.SCOPE, "key"))
            and isinstance(request.get("conditions"), dict) and request.get("revision") is not None
            and isinstance(request.get("sources"), list) and all(map(_text, request["sources"])),
            "incomplete acquisition scope")
    scope = digest([request["key"], acquisition_policy.key(request), request.get("date")])
    reviewed = request.get("reviewed", [])
    require(isinstance(reviewed, (list, tuple, set)), "reviewed must list exact candidate digests")
    gaps, counts, supplied = [], Counter(), {}
    for item in candidates or ():
        if not isinstance(item, dict):
            gaps.append(dict(missing=["candidate object"]))
            continue
        if not allowed_candidate(item, request):
            gaps.append(dict(missing=["source outside scope"]))
            continue
        supplied[digest(item)] = item
    prior = _visible(_prior(db, scope), request)
    if action == "integrate" and not supplied and not gaps:
        supplied = {key: row["stage"] for key, row in prior.items() if key in reviewed and "stage" in row}
    for key, item in supplied.items():
        previous = prior.get(key, {})
        if action == "verify":
            if previous.get("stage") != item:
                gaps.append(dict(id=key, missing=["matching stage"]))
            continue
        if action == "stage":
            steps = [("stage", item)]
        else:
            if not isinstance(item, dict) or digest(item) != key or key not in reviewed or previous.get("stage") != item:
                gaps.append(dict(id=key, missing=["exact review and stage"]))
                continue
            if _gaps(item, request):
                continue
            old = item.get("supersedes")
            if old:
                parent = prior.get(old, {})
                source = parent.get("stage") or {}
                if (not isinstance(source, dict) or digest(source) != old or source.get("source") != item["source"]
                        or source.get("edition") == item["edition"] or parent.get("index") != _index(request, old, source)
                        or parent.get("ingest") != _ingested(source)):
                    gaps.append(dict(id=key, missing=["indexed predecessor from an earlier edition"]))
                    continue
            steps = [("ingest", _ingested(item)), ("index", _index(request, key, item))]
        for effect, body in steps:
            if effect in previous:
                if previous[effect] != body:
                    gaps.append(dict(id=key, missing=["intact " + effect]))
                    break
                continue
            try:
                if _write(db, scope, key, effect, body, permit, counts):
                    continue
                gaps.append(dict(id=key, denied=effect))
            except sqlite3.Error as error:
                gaps.append(dict(id=key, interrupted=effect, reason=type(error).__name__))
            break
    rows = _visible(_prior(db, scope), request) if counts else prior
    if action == "stage":
        for key, item in supplied.items():
            missing = _gaps(item, request)
            if missing:
                gaps.append(dict(id=key, missing=missing))
        current, invalidated, result = {}, [], "UNDETERMINED"
    else:
        current, invalidated, result = _verify(request, rows, gaps)
    promote = request.get("promote")
    if action == "integrate" and promote in ("authority", "procedure") and result == "PASS" and not gaps:
        for key in sorted(current.keys() & supplied.keys()):
            if key in reviewed and promote not in rows[key]:
                try:
                    if not _write(db, scope, key, promote, _index(request, key, current[key]), permit, counts):
                        gaps.append(dict(id=key, denied=promote))
                except sqlite3.Error as error:
                    gaps.append(dict(id=key, interrupted=promote, reason=type(error).__name__))
    # A previously correct answer cannot validate a different revision that failed review.
    if action != "stage" and result == "PASS" and supplied and not current.keys() & supplied.keys():
        result = "UNKNOWN"
    missing = [v for gap in gaps for v in gap.get("missing", [gap.get("denied") or gap.get("interrupted")])]
    checks = flags.flags(result, missing, [dict(item, label=key) for key, item in current.items()], request.get("date"))
    evidence = {key: {k: item[k] for k in ("source", "edition", "locator", "rights", "claim", "opposing",
                                           "derivation", "supersedes") if k in item}
                for key, item in current.items()}
    return dict(action=action, ids=list(supplied) or list(rows), retrieved=list(current), evidence=evidence,
                writes={effect: counts[effect] for effect in _EFFECTS}, gaps=gaps,
                invalidated=invalidated, **checks)
