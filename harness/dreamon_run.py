"""One DreamOn iteration per invocation. A terminal may grant repetition for this call only."""
from contextlib import closing
from collections import Counter
import json
import math
import os
import re
import resource
import stat
import sqlite3
import sys
import time
import uuid

from . import capture, dreamon, incidents, policy, reported_work, workflow_usage
from . import dreamon_milestone as milestone
from .commands import AREAS
from .state import Store, digest, encode, private, require, unique_object

STAGES = ("capture", "consolidate", "analyse", "propose", "implement")
FLAGS = dict(analyse=True, propose=False, implement=False)
KEY = "dreamon_stages"
DATABASE = "dreamon.sqlite3"
FAULTS = dreamon.FAULTS + (sqlite3.Error, IndexError, OverflowError)
LIMITS = ("seconds", "cpu_seconds", "peak_kib", "storage_bytes", "findings", "depth", "interval_seconds")


def options(state, area):
    saved = state.get(KEY, {})
    local = saved.get("areas", {}).get(area, {})
    active = saved.get("enabled") is True and local.get("enabled", True) is True
    flags = {k: local.get(k, saved.get(k, default)) is True for k, default in FLAGS.items()}
    return dict(enabled=active, capture=active, consolidate=active,
                **{k: active and v for k, v in flags.items()})


def configure(store, action, flag, area):
    on = action == "on"
    if flag in STAGES[:2]:
        flag = None
    require(not flag or flag in FLAGS, "unknown DreamOn setting")
    existing = None
    if on and not flag:
        try:
            existing = incidents.settings(store, validate_destination=False)
        except FileNotFoundError:
            existing = None
        if not existing or not existing["enabled"] or not existing["log"]:
            capture.turn_on(store)
    with store.transaction() as state:
        saved = state.setdefault(KEY, {})
        changes = saved.setdefault("areas", {}).setdefault(area, {}) if area else saved
        if on and not flag and area and not saved.get("enabled"):
            for other in AREAS:
                if other != area:
                    saved["areas"].setdefault(other, {})["enabled"] = False
            saved["enabled"] = True
        changes[flag or "enabled"] = on
        if not flag and not any(options(state, a)["enabled"] for a in AREAS):
            saved["enabled"] = False
        if on and not flag and (not existing or not existing["enabled"]):
            saved["owns_capture"] = True
        if not any(options(state, a)["enabled"] for a in AREAS) and saved.pop("owns_capture", False):
            capture.turn_off(store)
    return dict(status="RECORDED", saved=saved, effective={a: options(state, a) for a in AREAS})


def database(store, write):
    path = store.base / DATABASE
    require(not path.is_symlink(), "invalid DreamOn database")
    if not write and not path.exists():
        return sqlite3.connect(":memory:")
    private(store.base)
    db = sqlite3.connect(path.as_uri() + ("?mode=rwc" if write else "?mode=ro"), uri=True)
    if write:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS work(
          area TEXT, id TEXT, revision TEXT, position INTEGER, body TEXT, trigger_seen INTEGER,
          PRIMARY KEY(area,id));
        CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, body TEXT);
        CREATE TABLE IF NOT EXISTS milestones(id TEXT PRIMARY KEY, body TEXT);
        CREATE TABLE IF NOT EXISTS progress(area TEXT PRIMARY KEY, cursor TEXT);
        """)
    return db


def _runs(db, area=None, *, ident=None, newest=False):
    """Filter before decoding when a caller names a single receipt."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='runs'").fetchone():
        return
    if ident is not None:
        rows = db.execute("SELECT body FROM runs WHERE id=?", (ident,))
    else:
        rows = db.execute("SELECT body FROM runs ORDER BY rowid DESC" if newest
                          else "SELECT body FROM runs ORDER BY rowid")
    for body, in rows:
        run = json.loads(body)
        if run and (not area or run["area"] == area):
            yield run


def history(db, area=None):
    return list(_runs(db, area))


def _repair(row):
    proposal = row.get("proposal", {})
    return (proposal.get("status") == "REVIEW" and proposal.get("action") == "REPAIR"
            and proposal.get("implementation_candidate") is True
            and not row.get("follow_up", {}).get("reuse_invalidated"))


def _next(row):
    if row.get("eligible") is False or (row["position"] == 3 and not _repair(row)):
        return "review"
    return STAGES[row["position"]+1]


def pending(db, areas):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='work'").fetchone():
        return []
    return [dict(json.loads(body), position=pos, fresh=not seen)
            for area, pos, body, seen in db.execute("SELECT area,position,body,trigger_seen FROM work ORDER BY rowid")
            if area in areas and pos < 4]


def inspect(store, action, area, selector):
    from kb.dreamon_report import render
    state = store.snapshot()
    areas = [area] if area else AREAS
    with closing(database(store, False)) as db:
        if action == "status":
            queue = pending(db, areas)
            latest = next(_runs(db, area, newest=True), {})
            saved = state.get(KEY, {})
            readers = {}
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='progress'").fetchone():
                readers = dict(db.execute("SELECT area,cursor FROM progress"))
            missing = []
            try:
                setting = incidents.settings(store)
                if not setting["enabled"] or not setting["log"] or not (setting["log"] / "state.json").exists():
                    missing.append("active capture and project log")
            except FAULTS as exc:
                missing.append(str(exc))
            effective = {a: options(state, a) for a in areas}
            if missing or not policy.resolve(store, state)["harness"]:
                effective = {a: dict.fromkeys(flags, False) for a, flags in effective.items()}
            current = dreamon.running(store)
            resource_policy = limits(store)
            resource_policy.update(automatic_findings=min(resource_policy.get("findings", 1), 1),
                                   automatic_depth=min(resource_policy.get("depth", 3), 3))
            return dict(status="OK", saved=saved, effective=effective,
                        automatic_full=saved.get("automatic_full") is True, legacy=dreamon.settings(state),
                        source="project journal and area overrides", readers=readers, missing=missing,
                        remaining=len(queue), current=current, resources=resource_policy,
                        last_stop=latest.get("stop"),
                        stages=[dict(id=r["id"], next=_next(r)) for r in queue])
        if action == "review":
            decisions = [stage for run in _runs(db, area) for stage in run["stages"]
                         if stage["stage"] == "implement"]
            return dict(status="OK", pending=pending(db, areas), decisions=decisions)
        selected_id = selector if selector and selector not in STAGES else None
        runs = list(_runs(db, area, ident=selected_id))
        if selector in STAGES:
            runs = [dict(r, stages=[s for s in r["stages"] if s["stage"] == selector]) for r in runs
                    if any(s["stage"] == selector for s in r["stages"])]
        elif selector:
            require(runs, "unknown DreamOn iteration")
        report = render(store.project, runs)
        if action == "report" and not selected_id:
            report["markdown"] = report["cumulative_markdown"]
        return dict(status="OK", **(report if action == "report" else {"stats": report["stats"]}))


def limits(store):
    """Only private project state can set expenditure limits. This runner has no provider."""
    path = store.base / "dreamon-limits.json"
    values = {}
    if path.exists() or path.is_symlink():
        info = path.lstat()
        require(path.resolve() == path and stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                and info.st_uid == os.getuid() and not info.st_mode & 0o077, "unsafe limits file")
        values = json.loads(path.read_text(), object_pairs_hook=unique_object)
        require(type(values) is dict and values.keys() <= set(LIMITS), "invalid resource policy")
        for key, value in values.items():
            require(type(value) in (float, int) and math.isfinite(value) and value >= 0
                    and (key not in ("depth", "findings") or type(value) is int), "invalid limit " + key)
    return dict(values, workers=1, model_calls=0, tokens=0, charges={}, retention="preserve")


def peak():
    return max(resource.getrusage(who).ru_maxrss for who in (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN)) // (
        1024 if sys.platform == "darwin" else 1)


def usage(store):
    path = store.base / DATABASE
    children = resource.getrusage(resource.RUSAGE_CHILDREN)
    return dict(seconds=time.monotonic(), cpu_seconds=time.process_time() + children.ru_utime + children.ru_stime,
                storage_bytes=path.stat().st_size if path.exists() else 0)


def elapsed(store, start):
    return {k: value-start[k] for k, value in usage(store).items()}


def exhausted(store, start, config, count, depth):
    used = dict(elapsed(store, start), peak_kib=peak(), findings=count, depth=depth)
    return next((k for k in used if k in config and used[k] >= config[k]), None)


def journal_links(store, state):
    for ident in state.get("reported_work", {}):
        for key, revision in workflow_usage._revision_keys(store, state, ident).items():
            given = state["reported_work"][ident]["revisions"][revision-1]["given"]
            evidence = dict(request=ident, revision=revision)
            files = given.get("files")
            if isinstance(files, list) and len(files) == 1 and isinstance(files[0], str):
                evidence["reported_file"] = files[0]
            yield key, evidence


def groups(store, state, errors):
    folder = dreamon.log_folder(store)
    if not (folder / "state.json").is_file():
        errors.append("missing project log")
        return []
    with dreamon.open_log(store) as (book, log):
        data = book.groups_reply(log, None, 0, None)
        links = dict(journal_links(store, state))
        event_ids, reported = {}, {}
        for ref, row in log.after(None):
            if row.get("event_id"):
                event_ids[ref] = row["event_id"]
            if row.get("kind") == "finding" and row.get("component") == "reported work":
                # Older collectors stored the delta only in this exact generated sentence.
                count = re.fullmatch(r"The writer reported ([0-9]+) failures\. Check the journal before "
                                     r"assigning a cause\. Event: " + re.escape(str(row.get("event_id"))) + r"\.",
                                     str(row.get("text")))
                reported[ref] = int(count[1]) if count else None
        refs = {ref: dict(links[key], capture_count=reported[ref])
                for ref, key in event_ids.items() if key in links and ref in reported}
    errors.extend(data["damaged"])
    result = []
    for group in data["groups"]:
        if group["states"] and set(group["states"]).issubset(book.ENDED):
            continue
        if not group["defects"] and not group["candidate"]:
            continue
        result.append(dict(group, id=group["refs"][0], kind="failure", occurrences=group["count"],
                           unresolved_journal_refs=[k for k in group["refs"] if k in reported and k not in refs],
                           journal=[dict(refs[k], log_ref=k, event_id=event_ids[k]) for k in group["refs"] if k in refs],
                           evidence=group["refs"] + [event_ids[k] for k in group["refs"] if k in event_ids]))
    return result


def ordinary_findings(store, state, errors):
    """Reuse the workflow reader's checks. No report or DreamOn event can feed this queue."""
    for ident, entry in state.get("reported_work", {}).items():
        try:
            if not reported_work.owned(store, reported_work.check_entry(entry)):
                continue
            given = reported_work.present(entry)
            for check in reported_work.duty_checks(given):
                if check["finding"] in ("evidence reported", "awaiting condition", "review applicability"):
                    continue
                revision = len(entry["revisions"])
                ref = reported_work.event_key(store, ident, revision)
                yield dict(check, id="duty:" + digest([ident, check["field"]]), kind="duty",
                           risk="correctness", evidence=[ref], refs=[],
                           journal=[dict(request=ident, revision=revision)])
        except FAULTS as exc:
            errors.append(str(exc))
    if not (store.project / incidents._CONFIG).exists():
        return
    events, diagnostics = incidents.events(store)
    if diagnostics != ["incident capture is disabled"]:
        errors.extend(diagnostics)
    events = [r for r in events if r.get("session") == store.session and r.get("project") == store.key
              and r.get("origin") != "dreamon" and r.get("kind") in ("goal", "operation", "question", "workflow.question")]
    counts = Counter(r["event_id"] for r in events)
    unique = [r for r in events if counts[r["event_id"]] == 1]
    for ident, count in counts.items():
        if count > 1:
            yield dict(id="conflict:" + ident, risk="correctness", evidence=[ident], kind="conflict", refs=[])
    for finding in workflow_usage._completion_findings(unique) + workflow_usage._question_findings(unique):
        ident = finding["event_id"]
        risk = "correctness" if finding["finding"] in ("unsupported completion", "premature completion") else None
        yield dict(finding, id="review:" + ident, evidence=[ident], kind="omission", risk=risk, refs=[])
    operations = [r for r in unique if r["kind"] == "operation"]
    for repeat in workflow_usage._repeated_checks(operations, state, store):
        yield dict(repeat, id="repeat:" + repeat["event_ids"][0], evidence=repeat["event_ids"],
                   kind="repeat", occurrences=len(repeat["event_ids"]), refs=[])


def attach_investigation(folder, source, ident):
    # Only caller-generated digests may name files. Journal IDs can contain path separators.
    details = folder / "investigations" / (ident + ".json")
    if details.exists() or details.is_symlink():
        require(details.resolve() == details and details.is_file(), "unsafe investigation file")
        extra = json.loads(details.read_bytes(), object_pairs_hook=unique_object)
        require(isinstance(extra, dict) and extra.keys() <= {
            "finding_revision", "scope", "investigation", "transfer", "effect_review", "context_retrieval",
            "observation_reviews"
        } and extra.get("finding_revision") == source["finding_revision"], "stale investigation")
        if "observation_reviews" in extra:
            from .dreamon_evidence import apply_reviews
            require(source.get("observations"), "no journal observation to review")
            apply_reviews(source, extra.pop("observation_reviews"))
        source.update(extra)


def local_source(store, state, area, row):
    from .dreamon_evidence import enrich
    source = dict(row)
    if row.get("journal") or row.get("unresolved_journal_refs"):
        source = enrich(store, source, state)
    ident = digest([area, source["kind"], source["id"]])
    source.update(finding_revision=digest(source), investigation_id=ident)
    try:
        attach_investigation(store.project / dreamon.loop_folder(store, area), source, ident)
    except FAULTS as exc:
        # Keep the original observations visible even if a companion cannot supply proof.
        source["investigation_error"] = str(exc)
        source["eligible"] = False
    return source


def sources(store, area, state, common, errors, compact=False):
    """Use saved evidence only. A malformed row does not discard its neighbours."""
    if area == "knowledge":
        from . import acquisition
        try:
            for need in acquisition.findings(store):
                yield local_source(store, state, area, need)
        except FAULTS as exc:
            errors.append("knowledge queue: " + type(exc).__name__)
    if area == "memory":
        for row in workflow_usage.proposals(store, state)["proposals"]:
            if row["decided"] is None:
                try:
                    yield local_source(store, state, area, dict(row, evidence=row["tasks"], occurrences=row["count"]))
                except FAULTS as exc:
                    errors.append(f"memory source {row['id']}: {exc}")
        return
    folder = store.project / dreamon.loop_folder(store, area)
    path = folder / "findings.jsonl"
    owned_area = area == ("engine" if (store.project / dreamon.TARGETS).is_file() else "project")
    local, scoped, resolved = [], {}, set()
    if owned_area:
        from . import dreamon_observations
        for row in common:
            try:
                local.append(local_source(store, state, area, row))
            except FAULTS as exc:
                errors.append(f"source {row['id']}: {exc}")
        try:
            scoped, resolved = dreamon_observations.project(store, area, local, compact, errors)
        except FAULTS as exc:
            errors.append(f"journal import: {exc}")
    private_refs = {ref for row in local if row.get("journal") or row.get("observation_gaps")
                    for ref in row["refs"]}
    covered = set()
    if path.exists() or path.is_symlink():
        if path.resolve() != path or not path.is_file():
            errors.append("indirect findings file")
        else:
            with path.open("rb") as stream:
                for n, line in enumerate(stream, 1):
                    try:
                        row = json.loads(line, object_pairs_hook=unique_object)
                        require(type(row) is dict and row.get("item") is not None, "missing finding item")
                        if row.get("status") in dreamon.ENDED or row.get("origin") == "dreamon":
                            continue
                        ident = digest([row.get("kb"), row.get("check"), row["item"]])
                        source = dict(row, id=ident, kind=row.get("kind", "failure"), finding_revision=digest(row),
                                      evidence=row.get("evidence") or [dreamon.relative(store, path) + "#" + str(n)])
                        for reserved in ("observations", "observation_dispositions", "investigation_id",
                                         "investigation_error", "journal", "journal_links", "reservation", "journal_consumed"):
                            source.pop(reserved, None)
                        if "journal_links" in row or re.fullmatch(r"journal-[0-9a-f]{64}", str(row["item"])):
                            expected = scoped.get(row["item"])
                            if not expected:
                                # Older, superseded projections cannot consume live observations.
                                continue
                            require(row == expected[0], "journal projection differs from its owned observations")
                            source.update(journal_links=row["journal_links"], observations=expected[1],
                                          scope=expected[1][0]["scope"], investigation_id=ident)
                        else:
                            require(not private_refs.intersection(row.get("refs", [])),
                                    "file references cannot establish journal ownership")
                        attach_investigation(folder, source, ident)
                        if "journal_links" in source:
                            resolved.update(obs["id"] for obs in source["observations"])
                        else:
                            covered.update(row.get("refs", []))
                        yield source
                    except FAULTS as exc:
                        errors.append(f"{path.name} line {n}: {exc}")
    if owned_area:
        for row in ordinary_findings(store, state, errors):
            try:
                yield local_source(store, state, area, row)
            except FAULTS as exc:
                errors.append(f"source {row['id']}: {exc}")
        for row in local:
            if row.get("observations"):
                remaining = [obs for obs in row["observations"] if obs["id"] not in resolved]
                row = dict(row, observations=remaining)
                if not remaining and not row.get("observation_gaps"):
                    # Retain this parent in SQLite but retire it from the candidate queue.
                    row.update(eligible=False, journal_consumed=True)
            elif not row.get("observation_gaps") and set(row["refs"]).issubset(covered):
                continue
            yield row


def evidence(store, areas, state, compact, errors):
    common = []
    if compact and (dreamon.log_folder(store) / "state.json").is_file():
        try:
            done = capture.logbook().compact(dreamon.log_folder(store))
            if done["state"] == "running":
                errors.append("another compaction holds the reader position")
        except FAULTS as exc:
            errors.append(str(exc))
    if ("engine" if (store.project / dreamon.TARGETS).is_file() else "project") in areas:
        try:
            common = groups(store, state, errors)
        except FAULTS as exc:
            errors.append(str(exc))
    rows = {}
    for area in areas:
        try:
            for source in sources(store, area, state, common, errors, compact):
                try:
                    ident = str(source["id"])
                    if source.get("investigation_error"):
                        errors.append(f"source {ident}: {source['investigation_error']}")
                    # Imported evidence can never supply an effect receipt or stage position.
                    for field in ("follow_up", "interrupted_effect", "effect_state"):
                        source.pop(field, None)
                    if "effect_review" in source:
                        from .dreamon_usage import follow_up
                        source = follow_up(store, source)
                    clean = {k: v for k, v in source.items() if k not in
                             ("position", "fresh", "proposal", "receipt", "revision", "ranking",
                              "ordinary_effect", "work", "managed_attribution_complete")}
                    row = dict(clean, area=area, id=ident, revision=digest(source))
                    key = (area, ident)
                    if key in rows and row != rows[key]:
                        errors.append("conflicting revisions for " + ident)
                        rows[key] = None
                    else:
                        rows[key] = row
                except FAULTS as exc:
                    errors.append(str(exc))
        except FAULTS as exc:
            errors.append(str(exc))
    return {k: v for k, v in rows.items() if v}


def save_work(db, row, pos, seen):
    value = {k: v for k, v in row.items() if k not in ("position", "fresh")}
    db.execute("INSERT OR REPLACE INTO work VALUES(?,?,?,?,?,?)",
               (row["area"], row["id"], row["revision"], pos, encode(value), seen))


def observe(stage, rows, start, clock, store, errors, records, **extra):
    finish = time.time()
    return dict(id=uuid.uuid4().hex, stage=stage, status="PARTIAL" if errors else "COMPLETE",
                inputs=len(rows), outputs=len(records), records=records, missing=list(errors),
                received=len(rows), examined=len(rows), unique=len(records), failed=len(errors),
                bytes_read=len(encode(rows)), bytes_written=len(encode(records)),
                revision=digest([r["revision"] for r in rows]), output_revision=digest(records),
                clock="unix", started_at=clock, finished_at=finish, peak_kib=peak(), calls=0,
                evidence=[r["id"] for r in rows], **elapsed(store, start), **extra)


def read_inputs(db, store, areas, compact, errors):
    rows = evidence(store, areas, store.snapshot(), compact, errors)
    new = []
    if compact:
        if not db.in_transaction:
            db.execute("BEGIN")
        for key, row in rows.items():
            previous = db.execute("SELECT revision FROM work WHERE area=? AND id=?", key).fetchone()
            if not previous or previous[0] != row["revision"]:
                consumed = row.get("journal_consumed") is True
                save_work(db, row, 4 if consumed else 1, consumed)
                if not consumed:
                    new.append(row)
        for area in areas:
            cursor = digest([v["revision"] for k, v in rows.items() if k[0] == area])
            db.execute("INSERT INTO progress VALUES(?,?) ON CONFLICT(area) DO UPDATE SET cursor=excluded.cursor "
                       "WHERE cursor<>excluded.cursor", (area, cursor))
    return rows, new


def checkpoint(db, run):
    with db:
        db.execute("INSERT OR REPLACE INTO runs VALUES(?,?)", (run["id"], encode(run)))


def collect_once(store):
    start, clock = usage(store), time.time()
    counters, errors = {}, []
    try:
        reply = capture.collect(store, dispatch=False, accounting=counters)
        errors.extend(reply.get("conflicts", []))
    except FAULTS as exc:
        errors.append(str(exc))
        reply = dict(status="PARTIAL", reason=str(exc))
    stage = observe("capture", [], start, clock, store, errors, [], capture=dict(reply))
    for key in ("inputs", "received", "examined", "outputs", "unique", "bytes_read", "bytes_written"):
        stage[key] = counters.get(key)
    stage.update(counters)
    stage["counter_source"] = "event_cursor"
    return reply, stage


def prior_receipt(db, action, areas, claim, auto, budget):
    """Select only evidence that can affect this invocation, without reusing stale state."""
    if claim:
        return next(_runs(db, ident=claim["runner"]), None) if claim["runner"] else None
    if auto:
        return next(_runs(db, newest=True), None) if budget.get("interval_seconds") else None
    return next((row for row in _runs(db, newest=True)
                 if row["stop"] == "interrupted" and row.get("action") == action
                 and row["area"] in areas and row.get("reservation") is None), None)


def execute(store, db, held, action, areas, auto, budget, deliver, limit, stop, captured, claim=None):
    from kb.dreamon_analysis import analyse, propose
    from kb.dreamon_report import render

    start, clock = usage(store), time.time()
    errors, stages, results = [], [], []
    if claim:
        milestone.guard(db, claim)
    previous = prior_receipt(db, action, areas, claim, auto, budget)
    blocked = exhausted(store, start, budget, 0, 0)
    if auto and previous and clock-previous.get("finished_at", 0) < budget.get("interval_seconds", 0):
        blocked = "interval_seconds"
    if blocked or stop and stop():
        if claim and claim["runner"]:
            raise ValueError("resume awaits budget or permission to continue")
        return dict(status="PARTIAL", stop="budget_" + blocked if blocked else "user_stop",
                    iterations=[], remaining=len(pending(db, areas)), report=None if claim else render(store.project, []))
    full = action in ("run", "background")
    compact = full or action == "consolidate"
    if captured:
        stages.append(captured)
        errors.extend(captured["missing"])
    if claim and claim["runner"]:
        original = milestone.interrupted_input(db, claim)
        live, new = {(original["area"], original["id"]): original}, []
        if original["position"] == 4:
            run = previous
            run.update(stop="recovered_effect", finished_at=time.time(), remaining=len(pending(db, areas)))
            result = dict(status="COMPLETE", stop=run["stop"], iterations=[run], missing=[], remaining=run["remaining"])
            db.execute("UPDATE runs SET body=? WHERE id=?", (encode(run), run["id"]))
            milestone.outcome(store, db, claim, result)
            return result
    elif action == "capture":
        reply, measure = collect_once(store)
        errors.extend(measure["missing"])
        stages.append(measure)
        live, new = {}, []
    else:
        live, new = read_inputs(db, store, areas, compact, errors)
        if compact:
            stages.append(observe("consolidate", list(live.values()), start, clock, store, errors, new))
    queue = pending(db, areas)
    resumed = None if auto else previous
    if claim and claim["runner"]:
        require(resumed and resumed["id"] == claim["runner"] and resumed["stop"] == "interrupted"
                and resumed["area"] in areas and resumed.get("action") == action
                and resumed.get("reservation") == claim["id"], "unresolved milestone progress")
    candidates = []
    fresh = {(x["area"], x["id"]) for x in new}
    for row in queue:
        if claim and claim["runner"] and (row["area"], row["id"]) not in live:
            continue
        if row.get("eligible") is False:
            continue
        if full and not resumed and row["position"] == 3 and not _repair(row):
            continue
        if action in STAGES[:2]:
            continue
        current = live.get((row["area"], row["id"]))
        if not current or row["revision"] != current["revision"]:
            if (resumed and not auto and row["position"] == 3 and row["id"] == resumed["item"]
                    and row["revision"] == resumed["revision"] and row["area"] == resumed["area"]):
                # Implementation reconciles the private receipt first. It must recheck the
                # current source before a new effect, even when the previous call stopped.
                candidates.append(row)
                continue
            errors.append("stale input " + row["id"] + " requires consolidation")
            continue
        if not full and STAGES[row["position"]+1] != action:
            continue
        if auto and (row["area"], row["id"]) not in fresh:
            continue
        candidates.append(row)
    if action == "capture" and not reply.get("collected"):
        return dict(status="PARTIAL" if errors else "IDLE", iterations=[], stages=stages,
                    stop="idle", missing=errors, remaining=len(queue), report=None if claim else render(store.project, []))
    if auto:
        db.executemany("UPDATE work SET trigger_seen=1 WHERE area=? AND id=?", fresh)
    if not candidates and not new and not stages and not errors:
        errors.append("no current output from " + STAGES[STAGES.index(action)-1] if not full else "idle")
    if not candidates and not new and action != "capture" and not resumed:
        if not claim:
            db.commit()
        return dict(status="PARTIAL" if errors and errors != ["idle"] else "IDLE", iterations=[],
                    stop="idle", missing=errors, stages=stages, remaining=len(queue),
                    report=None if claim else render(store.project, []))
    if auto and not new:
        return dict(status="IDLE", iterations=[], stop="idle", missing=errors, remaining=len(queue))
    count = 0
    active = store.snapshot()
    if (action in ("analyse", "implement") or full and
            (not auto or any(options(active, r["area"])["analyse"] for r in candidates))):
        from kb.dreamon_analysis import rank_inputs
        from .dreamon_effect import interrupted
        for candidate in candidates:
            if candidate["position"] == 3:
                candidate["interrupted_effect"] = interrupted(store, candidate)
        candidates = rank_inputs(candidates, include_ranking=True)
    if resumed:
        prior = next((r for r in candidates if r["id"] == resumed["item"] and
                      r["area"] == resumed["area"] and r["revision"] == resumed["revision"]), None)
        if prior is None:
            errors.append("interrupted input changed or its final stage already returned")
            candidates = []
        else:
            candidates.remove(prior)
            candidates.insert(0, prior)
    while True:
        reason = "complete"
        if results and stop and stop():
            reason = "user_stop"
            break
        if results and (key := exhausted(store, start, budget, count, 0)):
            reason = "budget_" + key
            break
        row = candidates.pop(0) if candidates else None
        area = row["area"] if row else (areas[0] if len(areas) == 1 else "project")
        run = resumed or dict(id=uuid.uuid4().hex, area=area, revision=row["revision"] if row else digest(stages),
                              item=row["id"] if row else None, trigger="automatic" if auto else "manual",
                              action=action, stages=[], stop="interrupted")
        if resumed and not row:
            reason = "reconcile_interruption"
        run["stages"].extend(stages)
        stages = []
        if claim:
            run["reservation"] = claim["id"]
            run["wave_id"] = str(claim["wave"])
            milestone.advance(db, claim, runner=run["id"])
        checkpoint(db, run)
        depth, resource_stop = 0, None
        if row:
            for pos in range(row["position"]+1, 5):
                stage = STAGES[pos]
                if not full and stage != action:
                    break
                state = store.snapshot()
                if auto and not options(state, area)["enabled"]:
                    reason = "automatic_off"
                    break
                if action == "background" and pos > 2:
                    reason = "background_complete"
                    break
                if auto and action == "run" and not automatic_full(state):
                    reason = "automatic_full_off"
                    break
                if auto and not options(state, area)[stage]:
                    reason = "automatic_" + stage + "_off"
                    break
                if stop and stop():
                    reason = "user_stop"
                    break
                if (key := exhausted(store, start, budget, count, depth)):
                    reason = "budget_" + key
                    break
                if stage == "implement" and not _repair(row):
                    run["readiness_stop"] = True
                    reason = "decision_required"
                    errors.append("proposal requires evidence or a decision")
                    break
                before, timestamp = usage(store), time.time()
                missing, records, execution_error = [], [], False
                try:
                    require(policy.resolve(store, state)["harness"], "harness off")
                    if stage == "analyse":
                        records = analyse([row])
                        if records and "ranking" in row:
                            records[0]["ranking"] = row["ranking"]
                    elif stage == "propose":
                        records = propose([row])
                        if area == "knowledge" and row.get("acquisition_key") and records:
                            from . import acquisition
                            if isinstance(row["acquisition_key"], str) and row["id"] == "knowledge-" + row["acquisition_key"]:
                                decision = acquisition.process(store, row["acquisition_key"])
                                records[0]["knowledge"] = {k: decision[k] for k in
                                    ("status", "key", "denials", "usage") if k in decision}
                    else:
                        from .dreamon_effect import implement

                        def check():
                            if claim:
                                milestone.guard(db, claim)
                                if milestone.head(store) != claim["revision"]:
                                    return "revision_changed"
                            if stop and stop():
                                return "user_stop"
                            return exhausted(store, start, budget, count, depth)

                        deadline = budget.get("seconds")
                        effect_input = row
                        if claim:
                            milestone.guard(db, claim)
                            effect_input = dict(row, reservation=claim["id"])
                        receipt = implement(store, effect_input, held, automatic=auto, resource_check=check,
                                            remaining_seconds=None if deadline is None else
                                            max(0, deadline - elapsed(store, start)["seconds"]))
                        records = [dict(row, receipt=receipt)]
                        if receipt["status"] != "applied":
                            resource_stop = receipt.get("resource")
                            missing.append(receipt.get("cause") or "effect unverified")
                    if not records:
                        missing.append("no eligible output")
                except FAULTS as exc:
                    execution_error = True
                    missing.append(str(exc))
                ordinary = []
                if stage == "analyse":
                    from .dreamon_usage import observations
                    try:
                        ordinary = observations(store, row)
                    except FAULTS as exc:
                        errors.append("ordinary evidence: " + str(exc))
                measurement = observe(stage, [row], before, timestamp, store, missing, records,
                                      execution_error=execution_error)
                measurement["records"] = [*records, *ordinary]
                run["stages"].append(measurement)
                with db:
                    if claim:
                        milestone.guard(db, claim)
                    if not missing:
                        row = records[0]
                        save_work(db, row, pos, True)
                    db.execute("INSERT OR REPLACE INTO runs VALUES(?,?)", (run["id"], encode(run)))
                depth += 1
                if missing:
                    reason = "decision_required"
                    errors.extend(missing)
                    break
        over = exhausted(store, start, budget, count, 0)
        if over:
            reason = "budget_" + over
        if resource_stop:
            reason = "user_stop" if resource_stop == "user_stop" else "budget_" + resource_stop
        count += 1
        if reason == "complete" and full and (not candidates or limit is not None and count >= limit):
            reason = "iteration_limit" if candidates else "no_distinct_work"
        run.update(stop=reason, finished_at=time.time(), missing=list(errors), remaining=len(pending(db, areas)))
        if claim:
            result = dict(status="PARTIAL" if errors or reason.startswith("budget_") else "COMPLETE",
                          stop=reason, iterations=[run], missing=errors, remaining=run["remaining"])
            db.execute("INSERT OR REPLACE INTO runs VALUES(?,?)", (run["id"], encode(run)))
            milestone.outcome(store, db, claim, result)
            return result
        checkpoint(db, run)
        try:
            report = render(store.project, history(db), persist=True)
            result = dict(id=run["id"], area=area, stop=reason, report=report["markdown"],
                          readiness_stop=run.get("readiness_stop", False), paths=report["paths"], stages=[s["stage"] for s in run["stages"]])
            results.append(result)
            if deliver:
                deliver(result)
        except FAULTS as exc:
            errors.append("report delivery: " + str(exc))
            reason = "report_failed"
            run.update(stop=reason, missing=list(errors))
            checkpoint(db, run)
            if results and results[-1]["id"] == run["id"]:
                results[-1]["stop"] = reason
            break
        if (reason not in ("complete", "decision_required") or not full or not candidates
                or (limit is not None and count >= limit) or depth == 0):
            break
        resumed = None
    return dict(status="PARTIAL" if errors or reason.startswith("budget_") else "COMPLETE",
                stop=reason, iterations=results, missing=errors, remaining=len(pending(db, areas)))


def automatic_full(state):
    # Neither a legacy area flag nor an enabled stage grants full dispatch.
    return state.get(KEY, {}).get("automatic_full") is True


def background(store, measurement):
    action = "run" if automatic_full(store.snapshot()) else "background"
    return command(store, [action], automatic=True, captured=measurement)


def command(root, args, *, manual=False, deliver=None, stop=None, automatic=False, captured=None, milestone_request=None):
    """The CLI supplies manual=True only after a fresh interactive user confirmation."""
    store = root if isinstance(root, Store) else Store(root)
    words = list(args)
    if milestone_request is not None:
        require(type(milestone_request) is milestone.Milestone and manual is True and not automatic
                and words == ["run"], "controlled round needs one explicit manual project run")
    action = words.pop(0) if words else "run"
    area = words.pop() if words and words[-1] in AREAS else None
    require(captured is None or automatic, "only the collector supplies capture measurements")
    require(not automatic or action in ("run", "background"), "invalid automatic stage")
    require(action != "background" or automatic, "collector only")
    if action in ("on", "off"):
        require(action == "off" or policy.resolve(store, store.snapshot())["harness"], "harness off")
        require(len(words) <= 1, "invalid setting")
        return configure(store, action, words[0] if words else None, area)
    if action in ("status", "stats", "review", "report"):
        require(not words or action == "report" and len(words) == 1, "invalid report arguments")
        return inspect(store, action, area, words[0] if words else None)
    action = "implement" if action == "fix" else action
    require(action in STAGES or action in ("run", "background"), "unknown DreamOn stage")
    limit = 1
    if words:
        require(action == "run", "unexpected argument for " + action)
        require(manual is True and not automatic, "only a current manual user can request repetition")
        if words == ["--until-idle"]:
            limit = None
        else:
            require(len(words) == 2 and words[0] == "--iterations" and words[1].isascii()
                    and words[1].isdecimal() and int(words[1]) > 0, "expected --iterations N or --until-idle")
            limit = int(words[1])
    state = store.snapshot()
    require(policy.resolve(store, state)["harness"], "harness off")
    areas = [a for a in AREAS if (not area or a == area) and (not automatic or options(state, a)["enabled"])]
    if automatic and action == "run" and not automatic_full(state):
        return dict(status="IDLE", stop="automatic_full_off", iterations=[])
    if automatic and areas:
        setting = incidents.settings(store)
        if not setting["enabled"] or not setting["log"]:
            return dict(status="PARTIAL", stop="capture_off", iterations=[])
    if not areas:
        return dict(status="IDLE", stop="off", iterations=[])
    config = limits(store)
    if automatic:
        # Without a provider or a change grant the full automatic cost is one local
        # finding and at most the three post-consolidation steps of this pipeline.
        config["findings"] = min(1, config.get("findings", 1))
        config["depth"] = min(3, config.get("depth", 3))
    try:
        with dreamon.only_run(store, area or "project") as held, closing(database(store, True)) as db:
            if automatic and action == "run" and not automatic_full(store.snapshot()):
                return dict(status="IDLE", stop="automatic_full_off", iterations=[])
            if milestone_request is not None:
                def invoke(claim):
                    return execute(store, db, held, action, areas, False, config, None, 1, stop, None, claim)
                return milestone.dispatch(store, db, milestone_request, areas, invoke, deliver)
            return execute(store, db, held, action, areas, automatic, config, deliver, limit, stop, captured)
    except sqlite3.Error as exc:
        raise ValueError(f"DreamOn progress database unavailable: {exc}") from exc
