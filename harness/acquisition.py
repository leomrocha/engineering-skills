"""One bounded knowledge request. Only an owner-provided adapter can dispatch externally."""
from contextlib import contextmanager, closing
from contextvars import ContextVar
from collections import Counter
import json
import os
import sqlite3
import time

from kb.acquisition_diagnosis import diagnose
from . import acquisition_policy as rules, acquisition_store, incidents, policy
from .state import digest, encode, private, require, unique_object

_WORKER = ContextVar("knowledge_worker", default=None)


@contextmanager
def worker(adapter):
    """Bind the host's authorized search service to this execution context only."""
    token = _WORKER.set(adapter)
    try:
        yield
    finally:
        _WORKER.reset(token)


DB = "acquisition.sqlite3"
SETTINGS = "acquisition.json"
FAULTS = (OSError, sqlite3.Error, ValueError, TypeError, KeyError, AttributeError, OverflowError)
READERS = {"stats", "report", "gaps"}
FIELDS = ("discipline", "kb", "requirement", "question", "conditions", "revision",
          "sources", "target", "evidence", "expected_claim", "estimate", "date")


def settings(store):
    path = store.base / SETTINGS
    if not path.exists() and not path.is_symlink():
        return dict(project=store.key, mode="ask")
    require(store.base.resolve() == store.base and not store.base.stat().st_mode & 0o077
            and store.base.stat().st_uid == os.getuid(), "private settings directory required")
    with os.fdopen(incidents._secure_open(store.base, SETTINGS, os.O_RDONLY), "rb") as stream:
        incidents._private_info(os.fstat(stream.fileno()))
        value = json.load(stream, object_pairs_hook=unique_object)
    require(isinstance(value, dict) and value.get("project") == store.key, "wrong project policy")
    return value


@contextmanager
def database(store, write=False):
    path = store.base / DB
    if write:
        private(store.base)
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            pass
    elif not path.exists() and not path.is_symlink():
        yield None
        return
    require(path.parent.resolve() == store.base and not store.base.stat().st_mode & 0o077
            and store.base.stat().st_uid == os.getuid(), "private knowledge state required")
    incidents._private_info(path.lstat())
    with closing(sqlite3.connect(path.as_uri() + ("?mode=rw" if write else "?mode=ro"), uri=True,
                                 timeout=1)) as db:
        db.row_factory = sqlite3.Row
        if write:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS needs(id TEXT PRIMARY KEY, body BLOB, queued INTEGER);
            CREATE TABLE IF NOT EXISTS pages(id TEXT, cursor TEXT, status TEXT, body BLOB,
                                             PRIMARY KEY(id,cursor));
            """)
        yield db


def _saved(db, key):
    if db is None:
        return []
    return [dict(cursor=r["cursor"], status=r["status"], **json.loads(r["body"]))
            for r in db.execute("SELECT * FROM pages WHERE id=? ORDER BY rowid", (key,))]


def _needs(db):
    if db is not None:
        for row in db.execute("SELECT * FROM needs ORDER BY rowid"):
            yield row["id"], json.loads(row["body"]), bool(row["queued"])


def overview(store, action):
    config = settings(store)
    with database(store) as db:
        gaps = []
        counts = Counter(requests=0, pages=0, queued=0, attempts=0)
        for key, request, queued in _needs(db):
            effective = rules.resolve(config, request)
            if effective["errors"] or not set(request["sources"]).issubset(effective["sources"]):
                counts["inaccessible"] += 1
                continue
            pages = _saved(db, key)
            check = acquisition_store.run(db, request, [], "verify", lambda _: False)
            counts[check["result"]] += 1
            counts["requests"] += 1
            counts["pages"] += len(pages)
            counts["queued"] += int(queued)
            if action == "report" or action == "gaps" and check["result"] != "PASS":
                gaps.append(dict(key=key, requirement=request["requirement"], question=request["question"],
                                 causes=diagnose(request)["causes"], queued=queued, result=check["result"], usage=_cost(pages),
                                 attempts=[{k: v for k, v in p.items() if k != "candidates"} for p in pages]))
        if db is not None:
            for status, n in db.execute("SELECT status,count(*) FROM pages GROUP BY status"):
                counts["attempts"] += n
                counts["attempt_" + status] = n
        return dict(status="READ", counts=dict(counts), gaps=gaps,
                    settings=dict(project=store.key, mode=config.get("mode", "ask"), source=SETTINGS
                                  if (store.base / SETTINGS).exists() else "read-only default"))


def _search(db, request, pages, adapter, permit, spent):
    key = request["key"]
    cursor = pages[-1].get("next") if pages else ""
    if pages and (pages[-1]["status"] != "partial" or not cursor):
        return dict(status="reuse" if pages[-1]["status"] == "complete" else "reconcile",
                    page=pages[-1]["status"])
    if adapter is None:
        return dict(status="missing_adapter")
    with db:
        db.execute("BEGIN IMMEDIATE")
        if not permit("search"):
            return dict(status="denied")
        if not db.execute("INSERT OR IGNORE INTO pages VALUES(?,?,?,?)",
                          (key, cursor, "reserved", encode({}))).rowcount:
            return dict(status="joined")
    if not permit("search"):
        with db:
            db.execute("DELETE FROM pages WHERE id=? AND cursor=? AND status='reserved'", (key, cursor))
        return dict(status="denied")
    start = time.monotonic()
    try:
        # Send only the authorized question and scope. No local journal or source evidence.
        reply = adapter({k: request[k] for k in ("key", "question", "sources", "conditions", "revision")},
                        cursor, dict(spent))
        rows = reply["candidates"]
        require(isinstance(rows, list) and all(isinstance(r, dict) and r.get("source") in request["sources"]
                                               for r in rows), "out of scope")
        complete = reply["complete"]
        continuation = reply.get("next")
        require(type(complete) is bool and (not continuation if complete else
                isinstance(continuation, str) and continuation and continuation != cursor and
                all(p["cursor"] != continuation for p in pages)), "inconsistent continuation")
        values = {k: reply.get(k) for k in ("tokens", "cost")}
        require(all(type(v) in (float, int) and 0 <= v < float("inf") for v in values.values()),
                "missing usage")
        require(type(values["tokens"]) is int, "invalid token count")
        result = dict(candidates=rows, next=continuation, calls=1, **values)
        encode(result)
        status = "complete" if complete else "partial"
    except Exception as exc:
        # A dispatched timeout has an unknown outcome. Never issue a blind retry.
        result = dict(calls=1, error=type(exc).__name__)
        status = "uncertain"
    result["seconds"] = time.monotonic() - start
    if status != "uncertain" and any(result[k] > spent[k] for k in rules.RESOURCES):
        status = "budget_exceeded"
    with db:
        db.execute("UPDATE pages SET status=?,body=? WHERE id=? AND cursor=?",
                   (status, encode(result), key, cursor))
    return dict(status=status, **result)


def _cost(pages):
    return {k: sum(p[k] for p in pages) if all(p.get(k) is not None for p in pages) else None
            for k in ("calls", "seconds", "tokens", "cost")}


def _candidates(pages):
    return list({digest(c): c for p in pages if p["status"] in ("partial", "complete") for c in p.get("candidates", [])}.values())

def run(store, action, data=None, *, trigger="manual", adapter=None):
    """The host binds a trusted, budget-aware search worker. CLI input cannot select code."""
    try:
        if adapter is None:
            adapter = _WORKER.get()
        if action in READERS:
            return overview(store, action)
        require(action in ("investigate", "search", "improve", "integrate", "verify"), "invalid knowledge command")
        if not isinstance(data, dict):
            return dict(status="request_required", fields=list(FIELDS))
        start = time.monotonic()
        require(data.get("project", store.key) == store.key, "wrong project")
        request = {k: data[k] for k in FIELDS if k in data}
        request["project"] = store.key
        if isinstance(request.get("conditions"), dict) and "date" in request["conditions"]:
            date = request["conditions"]["date"]
            require(request.setdefault("date", date) == date, "inconsistent validity dates")
        key = request["key"] = rules.key(request)
        require(data.get("key", key) == key, "changed request")
        config = settings(store)
        current = rules.resolve(config, request)
        diagnosis = diagnose(request)
        mode = current["mode"]
        if mode != "ask" or data.get("candidates") or current["errors"] or "search" in current["refusals"]:
            diagnosis["proposal"] = None
        result = dict(status="diagnosed", key=key, policy=current, diagnosis=diagnosis, denials={})
        if current["errors"] or not policy.resolve(store, store.snapshot())["harness"]:
            diagnosis["proposal"] = None
            return dict(result, status="disabled_or_invalid")
        request["sources"] = sorted(set(request["sources"]))
        supplied = data.get("candidates", []) or config.get("provided", {}).get(key, [])
        accessible = set(request["sources"]).issubset(current["sources"])
        if supplied or "search" in current["approvals"] or action in ("verify", "integrate"):
            diagnosis["proposal"] = None
        if not accessible and action not in ("investigate",):
            return dict(result, status="source_scope_error")
        require(isinstance(supplied, list), "candidates must be a list")
        if any(not isinstance(c, dict) or c.get("source") not in request["sources"] for c in supplied):
            return dict(result, status="source_scope_error")
        with database(store) as db:
            prior = _saved(db, key) if accessible else []
            if prior:
                diagnosis["proposal"] = None
            known = db is not None and db.execute("SELECT id FROM needs WHERE id=?", (key,)).fetchone()
            if (db is not None and accessible and action in ("investigate", "search", "improve")
                    and not supplied and mode != "off"):
                present = acquisition_store.run(db, request, [], "verify", lambda _: False)
                if present["retrieved"]:
                    diagnosis["proposal"] = None
                    if present["result"] == "PASS" and not present["gaps"]:
                        return dict(result, status="local_reuse", verification=present)
                    if present["result"] == "CONFLICT":
                        return dict(result, status="conflict", verification=present)
            if action == "verify":
                if db is None or not set(request["sources"]).issubset(current["sources"]):
                    return dict(result, status="no_accessible_index")
                return dict(result, status="verification", verification=acquisition_store.run(
                    db, request, supplied, "verify", lambda _: False))
        spent = _cost(prior)
        limits = {}
        def permit(effect):
            snapshot = store.snapshot()
            if not policy.resolve(store, snapshot)["harness"]:
                return False
            latest = settings(store)
            if effect in ("authority", "procedure", "ingest", "index"):
                if latest.get("reviewed", {}).get(key, []) != request.get("reviewed", []):
                    return False
                if effect in ("authority", "procedure") and latest.get("promote", {}).get(key) != effect:
                    return False
            total = dict(spent)
            if total["seconds"] is not None:
                total["seconds"] += time.monotonic() - start
            decision = rules.check(latest, request, effect, trigger, total)
            if effect == "search" and not all(k in decision["remaining"] for k in rules.RESOURCES):
                if decision["allowed"]:
                    result["denials"][effect] = "missing search budget"
                    return False
            if not decision["allowed"]:
                result["denials"][effect] = decision["reason"]
                return False
            if effect == "search":
                limits.update(decision["remaining"])
            return True

        if known and "search" not in current["approvals"]:
            diagnosis["proposal"] = None
            result["status"] = "previous_request"
        eligible = diagnosis["eligible"] and mode != "off"
        queue = eligible and trigger != "dreamon" and mode == "dreamon" and action == "investigate" and permit("queue")
        log = action in ("investigate", "improve") and permit("diagnose")
        local = supplied or _candidates(prior)
        stage = action == "improve" and bool(local) and permit("stage")
        search = (action in ("search", "improve") and eligible and not supplied and
                  (not prior or prior[-1]["status"] == "partial") and permit("search"))
        integrate = trigger != "dreamon" and action in ("integrate", "improve") and bool(config.get("reviewed", {}).get(key))
        if mode == "off":
            if not log:
                return dict(result, status="off")
            supplied, local, prior = [], [], []
            integrate = False
        if prior and prior[-1]["status"] not in ("complete", "partial") and not supplied:
            return dict(result, status="reconcile", usage=spent)
        if not any((queue, log, stage, search and adapter is not None, integrate)):
            if supplied:
                result["status"] = "supplied"
            elif prior:
                result.update(status="reuse" if prior[-1]["status"] == "complete" else "reconcile",
                              usage=spent, continuation=prior[-1].get("next"), candidates=local)
            elif search:
                result["status"] = "missing_adapter"
            elif action == "integrate":
                result["status"] = "review_required"
            return result
        if integrate and not (stage or log or queue or search) and not (store.base / DB).exists():
            return dict(result, status="missing_stage")
        with database(store, True) as db:
            if queue or log:
                with db:
                    queued = queue and permit("queue")
                    if queued or (log and permit("diagnose")):
                        db.execute("""INSERT INTO needs VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET
                                      body=excluded.body,queued=MAX(needs.queued,excluded.queued)""", (key, encode(request), int(queued)))
                        result["status"] = "queued" if queued else "recorded"
            if action == "investigate":
                return result
            if search:
                result["search"] = _search(db, request, prior, adapter, permit, limits)
                if not set(request["sources"]).issubset(rules.resolve(settings(store), request)["sources"]):
                    result.pop("search")
                    return dict(result, status="source_scope_error")
                result["status"] = result["search"]["status"]
                prior = _saved(db, key)
                spent = _cost(prior)
                start = time.monotonic()
                local = _candidates(prior)
            elif supplied:
                result["status"] = "supplied"
            elif prior:
                result["status"] = "reuse" if prior[-1]["status"] == "complete" else "reconcile"
            if prior:
                result.update(usage=spent, continuation=prior[-1].get("next"))
            if action == "search":
                return dict(result, candidates=local)
            if prior and not supplied and prior[-1]["status"] != "complete":
                integrate = False
            if action == "improve" and local and permit("stage"):
                with db:
                    result["stage"] = acquisition_store.run(db, request, local, "stage", permit)
            if integrate:
                request.update(reviewed=config["reviewed"][key], promote=config.get("promote", {}).get(key))
                with db:
                    result["integration"] = acquisition_store.run(db, request, local, "integrate", permit)
            if trigger == "dreamon" and ((result.get("stage") and not result["stage"]["gaps"]) or
                                         (not local and result["status"] in ("complete", "reuse"))):
                if permit("queue") and not result.get("continuation"):
                    with db:
                        db.execute("UPDATE needs SET queued=0 WHERE id=?", (key,))
            return result
    except FAULTS as exc:
        return dict(status="incomplete", error=type(exc).__name__, recovery="Check scope, private policy and stored evidence.")


def findings(store):
    with database(store) as db:
        for key, request, queued in _needs(db):
            current = rules.resolve(settings(store), request)
            if (queued and request.get("key") == key == rules.key(request)
                    and current["mode"] == "dreamon" and not current["errors"]
                    and set(request["sources"]).issubset(current["sources"])):
                yield dict(id="knowledge-" + key, kind="knowledge", component="knowledge acquisition",
                           evidence=[key], occurrences=1, acquisition_key=key)


def process(store, key, *, adapter=None):
    with database(store) as db:
        request = next((record for ident, record, queued in _needs(db) if queued and ident == key), None)
    if not request or rules.key(request) != key or rules.resolve(settings(store), request)["mode"] != "dreamon":
        return dict(status="stale")
    return run(store, "improve", request, trigger="dreamon", adapter=adapter)


def needed(store, request, *, adapter=None):
    """Use only the current active task. A missing method alone never suffices."""
    data = dict(request)
    data.setdefault("project", store.key)
    if isinstance(data.get("conditions"), dict) and "date" in data["conditions"]:
        data.setdefault("date", data["conditions"]["date"])
    data.setdefault("key", rules.key(data))
    mode = rules.resolve(settings(store), data)["mode"]
    return run(store, "improve" if mode == "on-demand" else "investigate",
               data, trigger="on-demand", adapter=adapter)

def method_gap(store, goal, conditions, revision):
    """Reuse the owner's evidence for this exact catalogue lookup only."""
    try:
        config = settings(store)
        identifier = digest([goal, conditions, revision])
        request = config.get("method_needs", {}).get(identifier)
        if request and (request.get("requirement"), request.get("conditions"), request.get("revision")) == (
                goal, conditions, revision):
            return needed(store, request)
    except FAULTS as exc:
        return dict(status="incomplete", error=type(exc).__name__)
