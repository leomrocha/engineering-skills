"""One bounded knowledge request. Only an owner-provided adapter can dispatch externally."""
from contextlib import contextmanager, closing
from contextvars import ContextVar
from collections import Counter
import json
import os
import sqlite3
import time
import uuid

from kb.acquisition_diagnosis import diagnose
from . import acquisition_policy as rules, acquisition_store, incidents, policy
from .engineering_review import project_evidence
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
            CREATE TABLE IF NOT EXISTS dispatches(id TEXT PRIMARY KEY, need TEXT, cursor TEXT,
                                                  status TEXT, usage BLOB);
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


def _dispatches(db, key):
    if db is None or not db.execute("SELECT 1 FROM sqlite_master WHERE name='dispatches'").fetchone():
        return []
    return [dict(id=row["id"], status=row["status"], **json.loads(row["usage"])) for row in
            db.execute("SELECT * FROM dispatches WHERE need=? ORDER BY rowid", (key,))]


def _cost(db, key, pages):
    attempts = [p for p in pages if not p.get("dispatch")] + _dispatches(db, key)
    return {k: sum(p[k] for p in attempts) if all(p.get(k) is not None for p in attempts) else None
            for k in rules.RESOURCES}


def overview(store, action):
    config = settings(store)
    if not policy.resolve(store, store.snapshot())["harness"]:
        return dict(status="disabled")
    with database(store) as db:
        gaps = []
        counts = Counter(requests=0, pages=0, queued=0, attempts=0)
        for key, request, queued in _needs(db):
            effective = rules.resolve(config, request)
            if (effective["errors"] or project_evidence(request) != request
                    or not set(request["sources"]).issubset(effective["sources"])):
                continue
            pages = _saved(db, key)
            check = acquisition_store.run(db, request, [], "verify", lambda _: False)
            if not can_read(store, request):
                continue
            counts[check["result"]] += 1
            counts["requests"] += 1
            counts["pages"] += len(pages)
            counts["queued"] += int(queued)
            attempts = _dispatches(db, key)
            for attempt in [p for p in pages if not p.get("dispatch")] + attempts:
                counts["attempts"] += 1
                counts["attempt_" + attempt["status"]] += 1
            if action == "report" or action == "gaps" and check["result"] != "PASS":
                gaps.append(dict(key=key, requirement=request["requirement"], question=request["question"],
                                 causes=diagnose(request)["causes"], queued=queued, result=check["result"], usage=_cost(db, key, pages),
                                 attempts=[{k: p[k] for k in ("status", *rules.RESOURCES) if k in p}
                                           for p in pages if not p.get("dispatch")] + attempts))
        return dict(status="READ", counts=dict(counts), gaps=gaps,
                    settings=dict(project=store.key, mode=config.get("mode", "ask"), source=SETTINGS
                                  if (store.base / SETTINGS).exists() else "read-only default"))


def _search(db, request, adapter, permit, limits):
    key = request["key"]
    attempt = uuid.uuid4().hex
    with db:
        db.execute("BEGIN IMMEDIATE")
        pages = _saved(db, key)
        cursor = pages[-1].get("next") if pages else ""
        if pages and (pages[-1]["status"] != "partial" or not cursor):
            return dict(status="reuse" if pages[-1]["status"] == "complete" else "reconcile")
        spent = _cost(db, key, pages)
        if not permit("search", used=spent):
            return dict(status="denied")
        db.execute("INSERT OR IGNORE INTO needs VALUES(?,?,0)", (key, encode(request)))
        db.execute("INSERT INTO pages VALUES(?,?,?,?)", (key, cursor, "dispatching", encode(dict(dispatch=attempt))))
        db.execute("INSERT INTO dispatches VALUES(?,?,?,?,?)", (attempt, key, cursor, "dispatching", encode({})))
    # An interrupted dispatch remains unknown until its adapter can prove the outcome.
    # This check occurs after the database releases the reservation transaction and
    # immediately before handing data to the adapter.
    if not permit("search", used=spent):
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM pages WHERE id=? AND cursor=?", (key, cursor))
            db.execute("DELETE FROM dispatches WHERE id=?", (attempt,))
        return dict(status="denied")
    start = time.monotonic()
    measured = dict(calls=1, tokens=None, cost=None)
    page = {}
    try:
        # Send only the authorized question and scope. No local journal or source evidence.
        reply = adapter({k: request[k] for k in ("key", "question", "sources", "conditions", "revision")},
                        cursor, dict(limits))
        for field in ("tokens", "cost"):
            value = reply.get(field)
            if rules._amount(field, value):
                measured[field] = value
        require(all(measured[field] is not None for field in ("tokens", "cost")), "missing usage")
        rows = reply["candidates"]
        require(isinstance(rows, list) and all(acquisition_store.allowed_candidate(row, request) for row in rows), "out of scope")
        complete = reply["complete"]
        continuation = reply.get("next")
        require(type(complete) is bool and (not continuation if complete else
                isinstance(continuation, str) and continuation and continuation != cursor and
                all(p["cursor"] != continuation for p in pages)), "inconsistent continuation")
        page = dict(candidates=rows, next=continuation)
        encode(page)
        status = "complete" if complete else "partial"
    except Exception:
        # A dispatched timeout has an unknown outcome. Never issue a blind retry.
        status = "uncertain"
    measured["seconds"] = time.monotonic() - start
    dispatch_limits = dict(limits)
    with db:
        db.execute("BEGIN IMMEDIATE")
        permitted = permit("search", used=spent, reservation=True)
        if not permitted:
            status = "revoked"
        elif any(measured[k] is not None and measured[k] > min(limits[k], dispatch_limits[k])
                 for k in rules.RESOURCES):
            status = "budget_exceeded"
        db.execute("UPDATE dispatches SET status=?,usage=? WHERE id=?", (status, encode(measured), attempt))
        if status == "revoked":
            # Keep the attempt's unavoidable cost. Discard its unapproved reply and
            # leave the original page cursor available to a later authorization.
            db.execute("DELETE FROM pages WHERE id=? AND cursor=?", (key, cursor))
        else:
            body = page if status in ("complete", "partial") else {}
            db.execute("UPDATE pages SET status=?,body=? WHERE id=? AND cursor=?",
                       (status, encode(dict(body, dispatch=attempt)), key, cursor))
    receipt = dict(id=attempt, status=status, **measured)
    return dict(status=status, dispatch=receipt)


def _candidates(pages, request):
    return list({digest(c): c for p in pages if p["status"] in ("partial", "complete")
                 for c in p.get("candidates", []) if acquisition_store.allowed_candidate(c, request)}.values())


def run(store, action, data=None, *, trigger="manual", adapter=None, budget=None, check=None):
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
        if project_evidence(request) != request:
            return dict(status="source_scope_error")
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
        if any(not acquisition_store.allowed_candidate(c, request) for c in supplied):
            return dict(result, status="source_scope_error")
        with database(store) as db:
            prior = _saved(db, key) if accessible else []
            if prior:
                diagnosis["proposal"] = None
            spent = _cost(db, key, prior)
            known = db is not None and db.execute("SELECT id FROM needs WHERE id=?", (key,)).fetchone()
            if (db is not None and accessible and action in ("investigate", "search", "improve")
                    and not supplied and mode != "off"):
                present = acquisition_store.run(db, request, [], "verify", lambda _: False)
                if present["retrieved"]:
                    diagnosis["proposal"] = None
                    if not can_read(store, request):
                        return dict(status="source_scope_error", key=key)
                    pending_publication = (action == "improve" and trigger != "dreamon"
                                           and key in config.get("method_publications", {})
                                           and key in config.get("reviewed", {}))
                    if present["result"] == "PASS" and not present["gaps"] and not pending_publication:
                        return dict(result, status="local_reuse", verification=present)
                    if present["result"] == "CONFLICT":
                        return dict(result, status="conflict", verification=present)
            if action == "verify":
                if db is None or not set(request["sources"]).issubset(current["sources"]):
                    return dict(result, status="no_accessible_index")
                verification = acquisition_store.run(db, request, supplied, "verify", lambda _: False)
                if not can_read(store, request):
                    return dict(status="source_scope_error", key=key)
                return dict(result, status="verification", verification=verification)
        limits = {}

        def permit(effect, *, used=None, reservation=False):
            try:
                reason = check() if check is not None else None
                if reason:
                    result["denials"][effect] = reason
                    return False
                effective = policy.resolve(store, store.snapshot())
                latest = settings(store)
            except FAULTS:
                result["denials"][effect] = "unavailable policy"
                return False
            if not effective["harness"]:
                result["denials"][effect] = "harness off"
                return False
            if (effect == "search" and ("external" not in effective["locations"] or
                    policy.vpn_state(effective, request["question"]) == "on, not confirmed")
                    or effect != "search" and "local" not in effective["locations"]):
                result["denials"][effect] = "current project location or VPN policy"
                return False
            if effect in ("authority", "procedure", "ingest", "index"):
                if latest.get("reviewed", {}).get(key, []) != request.get("reviewed", []):
                    return False
                if effect in ("authority", "procedure") and latest.get("promote", {}).get(key) != effect:
                    return False
            total = dict(spent if used is None else used)
            if not reservation and total["seconds"] is not None:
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
                remaining = decision["remaining"]
                if budget is not None:
                    try:
                        caps = budget(reservation) if callable(budget) else budget
                    except FAULTS:
                        result["denials"][effect] = "unavailable investigation budget"
                        return False
                    if not isinstance(caps, dict):
                        result["denials"][effect] = "invalid investigation budget"
                        return False
                    for resource in rules.RESOURCES:
                        cap = caps.get(resource, 0)
                        if cap is None:
                            result["denials"][effect] = "unmeasured investigation usage for " + resource
                            return False
                        if not rules._amount(resource, cap):
                            result["denials"][effect] = "invalid investigation budget"
                            return False
                        remaining[resource] = min(remaining[resource], cap)
                    estimate = request.get("estimate", {}).get("search", {})
                    if (remaining["calls"] < 1 or remaining["seconds"] <= 0
                            or any(amount > remaining[resource] for resource, amount in estimate.items())
                            or any(remaining[unit] == 0 and estimate.get(unit) != 0 for unit in ("tokens", "cost"))):
                        result["denials"][effect] = "investigation budget exhausted"
                        return False
                limits.update(remaining)
            return True

        if known and "search" not in current["approvals"]:
            diagnosis["proposal"] = None
            result["status"] = "previous_request"
        eligible = diagnosis["eligible"] and mode != "off"
        queue = eligible and trigger != "dreamon" and mode == "dreamon" and permit("queue")
        log = action in ("investigate", "improve") and permit("diagnose")
        local = supplied or _candidates(prior, request)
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
            elif search:
                result["status"] = "missing_adapter"
            elif prior:
                result["status"] = "reuse" if prior[-1]["status"] == "complete" else "waiting"
            if prior and can_read(store, request):
                result.update(usage=spent, continuation=prior[-1].get("next"), candidates=local)
            elif action == "integrate" and not supplied:
                result["status"] = "review_required"
            return result
        if integrate and not (stage or log or queue or search) and not (store.base / DB).exists():
            return dict(result, status="missing_stage")
        with database(store, True) as db:
            if queue or log:
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    queued = queue and permit("queue")
                    if queued or (log and permit("diagnose")):
                        db.execute("""INSERT INTO needs VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET
                                      body=excluded.body,queued=MAX(needs.queued,excluded.queued)""", (key, encode(request), int(queued)))
                        result["status"] = "queued" if queued else "recorded"
            if action == "investigate" or result["status"] == "queued":
                return result
            if search:
                if adapter is None:
                    result["status"] = "missing_adapter"
                else:
                    outcome = _search(db, request, adapter, permit, limits)
                    result["status"] = outcome["status"]
                    result["search"] = {"status": outcome["status"]}
                    if "dispatch" in outcome:
                        result["dispatch"] = outcome["dispatch"]
                prior = _saved(db, key)
                spent = _cost(db, key, prior)
                start = time.monotonic()
                local = _candidates(prior, request)
                if result["status"] == "revoked" or not can_read(store, request):
                    return dict(status="revoked", key=key, denials=result["denials"], usage=spent,
                                **{k: result[k] for k in ("dispatch",) if k in result})
            elif supplied:
                result["status"] = "supplied"
            elif prior:
                result["status"] = "reuse" if prior[-1]["status"] == "complete" else "reconcile"
            if prior or "dispatch" in result:
                result["usage"] = spent
            if prior:
                result["continuation"] = prior[-1].get("next")
            if action == "search":
                return dict(result, candidates=local) if can_read(store, request) else dict(
                    status="source_scope_error", key=key,
                    **{k: result[k] for k in ("dispatch", "usage") if k in result})
            if prior and not supplied and prior[-1]["status"] != "complete":
                integrate = False
            if action == "improve" and local and permit("stage"):
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    result["stage"] = acquisition_store.run(db, request, local, "stage", permit)
            if integrate:
                reviewed_method = key in config.get("method_publications", {})
                requested_effect = config.get("promote", {}).get(key)
                # The owning writer records the method's authoritative effect only after its scope check.
                private_effect = None if reviewed_method and requested_effect == "authority" else requested_effect
                request.update(reviewed=config["reviewed"][key], promote=private_effect)
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    result["integration"] = acquisition_store.run(db, request, local, "integrate", permit)
                if reviewed_method:
                    from .method_publication import publish_and_reselect

                    publication = publish_and_reselect(store, config, request, result["integration"], permit)
                    if publication is not None:
                        result["publication"] = publication
            if trigger == "dreamon" and ((result.get("stage") and not result["stage"]["gaps"]) or
                                         (not local and result["status"] in ("complete", "reuse"))):
                if not result.get("continuation"):
                    with db:
                        db.execute("BEGIN IMMEDIATE")
                        if permit("queue"):
                            db.execute("UPDATE needs SET queued=0 WHERE id=?", (key,))
            if any(k in result for k in ("stage", "integration")) and not can_read(store, request):
                return dict(status="revoked", key=key, denials=result["denials"],
                            **{k: result[k] for k in ("dispatch", "usage") if k in result})
            return result
    except FAULTS as exc:
        return dict(status="incomplete", error=type(exc).__name__, recovery="Check scope, private policy and stored evidence.")


def can_read(store, request):
    try:
        current = rules.resolve(settings(store), request)
        effective = policy.resolve(store, store.snapshot())
        return (effective["harness"] and "local" in effective["locations"] and not current["errors"]
                and set(request["sources"]).issubset(current["sources"]))
    except FAULTS:
        return False


def findings(store):
    with database(store) as db:
        for key, request, queued in _needs(db):
            current = rules.resolve(settings(store), request)
            if (queued and request.get("key") == key == rules.key(request)
                    and current["mode"] == "dreamon" and not current["errors"]
                    and set(request["sources"]).issubset(current["sources"])):
                yield dict(id="knowledge-" + key, kind="knowledge", component="knowledge acquisition",
                           evidence=[key], occurrences=1, acquisition_key=key)


def process(store, key, *, adapter=None, budget=None, check=None):
    with database(store) as db:
        request = next((record for ident, record, queued in _needs(db) if queued and ident == key), None)
    if not request or rules.key(request) != key or rules.resolve(settings(store), request)["mode"] != "dreamon":
        return dict(status="stale")
    outcome = run(store, "improve", request, trigger="dreamon", adapter=adapter, budget=budget, check=check)
    if outcome["status"] == "local_reuse":
        with database(store, True) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if can_read(store, request) and (check is None or not check()) and rules.check(
                    settings(store), request, "queue", "dreamon", dict.fromkeys(rules.RESOURCES, 0))["allowed"]:
                db.execute("UPDATE needs SET queued=0 WHERE id=?", (key,))
    with database(store) as db:
        pending = db is not None and db.execute("SELECT queued FROM needs WHERE id=?", (key,)).fetchone()
    return dict(outcome, pending=bool(pending and pending["queued"]))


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

def indexed_method(store, request, candidate=None):
    """Reopen the original private index and one verified candidate under the subscriber's scope."""
    if not can_read(store, request):
        return None, None
    proof, evidence = None, None
    with database(store) as db:
        if db is not None:
            db.execute("BEGIN")
            proof = acquisition_store.run(db, request, [], "verify", lambda _: False)
            if candidate in proof["retrieved"] and proof["result"] == "PASS" and not proof["gaps"]:
                scope = digest([request["key"], rules.key(request), request.get("date")])
                evidence = acquisition_store._prior(db, scope)[candidate]["stage"]
    return (proof, evidence) if can_read(store, request) else (None, None)


def method_gap(store, goal, conditions, revision, *, allow_acquisition=True):
    """Read indexed sources for this exact scoped method question through its caller."""
    try:
        config = settings(store)
        from .method_publication import approved_binding, request_for

        identifier, binding = approved_binding(config, goal, conditions, revision)
        if binding is None:
            return None
        request = request_for(store, binding)
        if not can_read(store, request):
            return dict(status="source_scope_error")
        proof, _ = indexed_method(store, request)
        if settings(store).get("method_needs", {}).get(identifier) != binding or not can_read(store, request):
            return dict(status="source_scope_error")
        if proof is not None and proof["retrieved"]:
            return dict(status="local_retrieval", scope=request["key"], revision=revision, verification=proof)
        return needed(store, request) if allow_acquisition else dict(status="no_accessible_index")
    except FAULTS as exc:
        return dict(status="incomplete", error=type(exc).__name__)
