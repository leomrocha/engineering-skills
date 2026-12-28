"""One DreamOn iteration per invocation. A terminal may grant repetition for this call only."""
from contextlib import closing
from collections import Counter
from decimal import Decimal
import json
import math
import os
from pathlib import Path
import re
import resource
import stat
import sqlite3
import sys
import time
import uuid

from . import capture, dreamon, incidents, policy, reported_work, workflow_usage
from . import dreamon_milestone as milestone
from . import dreamon_assistance as assistance
from .commands import AREAS
from .state import Store, digest, encode, private, project_binding, require, unique_object

STAGES = ("capture", "consolidate", "analyse", "propose", "implement")
FLAGS = dict(analyse=True, propose=False, implement=False)
KEY = "dreamon_stages"
DATABASE = "dreamon.sqlite3"
FAULTS = dreamon.FAULTS + (sqlite3.Error, IndexError, OverflowError)
LIMITS = ("seconds", "cpu_seconds", "peak_kib", "storage_bytes", "findings", "depth", "interval_seconds")
SEARCH_CAPS = {"calls": "model_calls", "tokens": "tokens", "cost": "cost"}


def options(state, area):
    saved = state.get(KEY, {})
    local = saved.get("areas", {}).get(area, {})
    active = saved.get("enabled") is True and local.get("enabled", True) is True
    flags = {k: local.get(k, saved.get(k, default)) is True for k, default in FLAGS.items()}
    return dict(enabled=active, capture=active, consolidate=active,
                **{k: active and v for k, v in flags.items()})


def configure(store, action, flag, area):
    if flag and flag.removeprefix("ask-") in assistance.FLAGS:
        require(not flag.startswith("ask-") or action == "on", "use on ask- for confirmation")
        return assistance.configure(store, area, flag.removeprefix("ask-"), "ask" if flag.startswith("ask-") else action)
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
        key = flag or "enabled"
        if changes.get(key) is not on:
            changes["worker_generation"] = changes.get("worker_generation", 0) + 1
        changes[key] = on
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
        CREATE TABLE IF NOT EXISTS run_work(
          runner TEXT PRIMARY KEY, reservation TEXT, generation INTEGER, area TEXT, id TEXT,
          revision TEXT, position INTEGER, body TEXT, active INTEGER);
        CREATE INDEX IF NOT EXISTS run_work_active ON run_work(area,id,revision) WHERE active=1;
        """)
    return db


def _runs(db, area=None, *, ident=None, newest=False, missing_rows=None):
    """Filter before decoding when a caller names a single receipt."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='runs'").fetchone():
        return
    if ident is not None:
        rows = db.execute("SELECT body,rowid FROM runs WHERE id=?", (ident,))
    else:
        rows = db.execute("SELECT body,rowid FROM runs ORDER BY rowid DESC" if newest
                          else "SELECT body,rowid FROM runs ORDER BY rowid")
    for body, rowid in rows:
        try:
            run = json.loads(body, object_pairs_hook=unique_object)
            if missing_rows is not None:
                require(isinstance(run, dict) and isinstance(run.get("id"), str)
                        and isinstance(run.get("area"), str) and isinstance(run.get("stages"), list),
                        "invalid run record")
            if run and (not area or run["area"] == area):
                yield run
        except FAULTS:
            if missing_rows is None or ident is not None:
                raise
            missing_rows.append(rowid)


def history(db, area=None, *, missing_rows=None):
    return list(_runs(db, area, missing_rows=missing_rows))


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
                                   automatic_depth=min(resource_policy.get("depth", 3), 3),
                                   automatic_search=dict.fromkeys(SEARCH_CAPS.values(), 0))
            return dict(status="OK", saved=saved, effective=effective,
                        assistance={a: assistance.settings(state, a) for a in areas},
                        assistance_saved=state.get("dreamon", {}).get("agent_assistance", {}),
                        assistance_channel="ordinary manual run or review, then host dispatch and record",
                        assistance_usage=dict(Counter(item["outcome"] for r in queue for item in r.get("assistance", [])
                                                      if isinstance(item, dict) and "outcome" in item)),
                        automatic_full=saved.get("automatic_full") is True, legacy=dreamon.settings(state),
                        source="project journal and area overrides", readers=readers, missing=missing,
                        remaining=len(queue), current=current, resources=resource_policy,
                        last_stop=latest.get("stop"),
                        stages=[dict(id=r["id"], next=_next(r)) for r in queue])
        if action == "review":
            decisions = [stage for run in _runs(db, area) for stage in run["stages"]
                         if stage["stage"] == "implement"]
            rows = pending(db, areas)
            return dict(status="OK", pending=rows, decisions=decisions,
                        pending_assignments=assistance.pending_deliveries(store, rows, state=state))
        selected_id = selector if selector and selector not in STAGES else None
        missing_rows = []
        runs = list(_runs(db, area, ident=selected_id, missing_rows=missing_rows))
        if selector in STAGES:
            runs = [dict(r, stages=[s for s in r["stages"] if s["stage"] == selector]) for r in runs
                    if any(s["stage"] == selector for s in r["stages"])]
        elif selector:
            require(runs, "unknown DreamOn iteration")
        report = render(store.project, runs, missing_rows=missing_rows)
        if action == "report" and not selected_id:
            report["markdown"] = report["cumulative_markdown"]
        response = dict(status="OK", **(report if action == "report" else {"stats": report["stats"]}))
        if selected_id and action == "report" and runs[0].get("receiver") == digest([store.key, store.actor, store.session]):
            response["deliveries"] = runs[0].get("deliveries", {})
        return response


def limits(store):
    """Read project limits. Only an independently authorized adapter can dispatch."""
    path = store.base / "dreamon-limits.json"
    values = {}
    if not path.exists() and not path.is_symlink():
        return dict(dict.fromkeys(SEARCH_CAPS.values(), 0), workers=1, charges={}, retention="preserve")
    try:
        info = path.lstat()
        require(path.resolve() == path and stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                and info.st_uid == os.getuid() and not info.st_mode & 0o077, "unsafe limits file")
        values = json.loads(path.read_text(), object_pairs_hook=unique_object)
    except (OSError, ValueError, UnicodeError) as exc:
        # Unreadable policy cannot grant paid operations. Local evidence remains available.
        return dict.fromkeys(SEARCH_CAPS.values(), 0) | {"paid_limits_gap": str(exc)}
    require(type(values) is dict and values.keys() <= {*LIMITS, *SEARCH_CAPS.values()}, "invalid resource policy")
    paid_gap = None
    for key, value in values.items():
        valid = (type(value) in (float, int) and math.isfinite(value) and value >= 0
                 and (key not in ("depth", "findings", "model_calls", "tokens") or type(value) is int))
        if not valid:
            if key in SEARCH_CAPS.values():
                paid_gap = "invalid limit " + key
            else:
                raise ValueError("invalid limit " + key)
    budget = dict({**dict.fromkeys(SEARCH_CAPS.values(), 0), **values}, workers=1, charges={}, retention="preserve")
    if paid_gap:
        budget.update(dict.fromkeys(SEARCH_CAPS.values(), 0), paid_limits_gap=paid_gap)
    return budget


def acquisition_budget(store, initial, started, attempts, *, automatic=False, reservation=False):
    """Deduct each completed attempt once across one manual invocation."""
    current = run_budget(store, automatic)
    result = {}
    for unit, name in SEARCH_CAPS.items():
        usage_values = [receipt.get(unit) for receipt in attempts.values()]
        cap = min(initial.get(name, 0), current.get(name, 0))
        if any(type(value) not in (int, float) or not math.isfinite(value) or value < 0
               or unit != "cost" and type(value) is not int for value in usage_values):
            result[unit] = None
        elif unit == "cost":
            result[unit] = float(max(0, Decimal(str(cap)) - sum(Decimal(str(value)) for value in usage_values)))
        else:
            result[unit] = max(0, cap - sum(usage_values))
    wall_cap = min(initial.get("seconds", 0), current.get("seconds", 0))
    left = max(0, wall_cap - elapsed(store, started)["seconds"])
    # Charge wall time once. On return reject an elapsed deadline, then
    # compare the response against the duration reserved before dispatch.
    result["seconds"] = wall_cap if reservation and left else left
    return result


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



def journal_event_scope(store, state, events):
    """Match exact capture events to owner journal revisions without opening foreign contents."""
    access = policy.resolve(store, state)
    if not access["harness"] or "local" not in access["locations"]:
        return dict.fromkeys(events, {"status": "local journal access denied"})
    matches = {event: [] for event in events}
    for ident, entry in reported_work.entries(state).items():
        try:
            entry = reported_work.check_entry(entry)
        except (ValueError, KeyError, TypeError):
            continue
        if entry.get("project") != store.key or entry.get("actor") != store.actor:
            continue
        for revision in range(1, len(entry["revisions"]) + 1):
            event = digest([store.key, entry.get("session"), ident, revision])
            if event in matches:
                if reported_work.owned(store, entry) and reported_work.event_key(store, ident, revision) == event:
                    matches[event].append(dict(status="owned journal revision located", record=ident,
                                               revision=revision))
                else:
                    matches[event].append(dict(status="journal revision belongs to another session"))
    return {event: values[0] if len(values) == 1 else
            dict(status="conflicting journal revision" if values else "owned journal revision not found")
            for event, values in matches.items()}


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
                           unresolved_journal_events={k: event_ids[k] for k in group["refs"]
                                                      if k in reported and k not in refs and k in event_ids},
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
    if row.get("journal") or row.get("unresolved_journal_refs") or row.get("refs"):
        # A correction draft and its grant name the finding by item, check and knowledge base.
        source.setdefault("item", source["id"])
        source.setdefault("check", "log.issue")
        source.setdefault("kb", None)
    from .dreamon_evidence import finalize_checks
    return finalize_checks(store, state, source)


def sources(store, area, state, common, errors, compact=False, before_write=None):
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
            scoped, resolved = dreamon_observations.project(store, area, local, compact, errors, before_write=before_write)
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
                                         "investigation_error", "journal", "journal_links", "unresolved_journal_events",
                                         "reservation", "journal_consumed"):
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
                            from .dreamon_evidence import finalize_checks
                            source = finalize_checks(store, state, source)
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


def evidence(store, areas, state, compact, errors, permission=None):
    common = []
    owner_area = "engine" if (store.project / dreamon.TARGETS).is_file() else "project"
    if (compact and owner_area in areas and (permission is None or permission(owner_area) is None)
            and (dreamon.log_folder(store) / "state.json").is_file()):
        try:
            def check_compaction():
                denial = permission(owner_area)
                require(denial is None, denial)

            done = capture.logbook().compact(dreamon.log_folder(store),
                                             before_write=check_compaction if permission else None)
            if done["state"] == "running":
                errors.append("another compaction holds the reader position")
        except FAULTS as exc:
            errors.append(str(exc))
    if owner_area in areas and (permission is None or permission(owner_area) is None):
        try:
            common = groups(store, state, errors)
        except FAULTS as exc:
            errors.append(str(exc))
    rows = {}
    for area in areas:
        def before_write():
            denial = permission(area)
            require(denial is None, denial)

        if permission is not None and permission(area) is not None:
            continue
        try:
            for source in sources(store, area, state, common, errors, compact,
                                  before_write=before_write if permission is not None else None):
                try:
                    ident = str(source["id"])
                    if source.get("investigation_error"):
                        errors.append(f"source {ident}: {source['investigation_error']}")
                    # Imported evidence can never supply an effect receipt or stage position.
                    for field in ("follow_up", "interrupted_effect", "effect_state", "assistance", "agent_response"):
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


def pin_work(db, run, row, pos, claim):
    value = {key: value for key, value in row.items() if key not in ("position", "fresh")}
    saved = db.execute("""INSERT INTO run_work VALUES(?,?,?,?,?,?,?,?,1)
                          ON CONFLICT(runner) DO UPDATE SET position=excluded.position, body=excluded.body
                          WHERE run_work.active=1 AND run_work.generation=excluded.generation
                            AND run_work.reservation IS excluded.reservation AND run_work.area=excluded.area
                            AND run_work.id=excluded.id AND run_work.revision=excluded.revision""",
                       (run["id"], run.get("reservation"), claim["generation"] if claim else 1,
                        row["area"], row["id"], row["revision"], pos, encode(value)))
    require(saved.rowcount == 1, "stale work writer")


def pinned_work(db, run, claim=None, *, inactive=False):
    row = db.execute("""SELECT reservation,generation,area,id,revision,position,body
                        FROM run_work WHERE runner=? AND (active=1 OR ?)""", (run["id"], inactive)).fetchone()
    require(row and row[:5] == (run.get("reservation"), claim["generation"] if claim else 1,
                                run["area"], run["item"], run["revision"]),
            "reconcile interrupted work before resume")
    return dict(json.loads(row[6], object_pairs_hook=unique_object), position=row[5])


def observe(stage, rows, start, clock, store, errors, records, *, ordinary=(), dispatch=None, **extra):
    finish = time.time()
    all_records = [*records, *ordinary]
    result = dict(id=uuid.uuid4().hex, stage=stage, status="PARTIAL" if errors else "COMPLETE",
                  inputs=len(rows), outputs=len(all_records), records=all_records, missing=list(errors),
                  primary_outputs=len(records), ordinary_outputs=len(ordinary), record_schema=2,
                  received=len(rows), examined=len(rows), unique=len(all_records), failed=len(errors),
                  bytes_read=len(encode(rows)), bytes_written=len(encode(all_records)),
                  revision=digest([r["revision"] for r in rows]), output_revision=digest(all_records),
                  primary_output_revision=digest(records), clock="unix", started_at=clock, finished_at=finish,
                  peak_kib=peak(), calls=0 if dispatch is None else dispatch.get("calls"),
                  evidence=[r["id"] for r in rows], **elapsed(store, start), **extra)
    result.update(encoded_input_bytes=result["bytes_read"], encoded_output_bytes=result["bytes_written"],
                  stage_monotonic_seconds=result["seconds"], process_or_child_peak_kib=result["peak_kib"])
    if dispatch is not None:
        result["dispatch"] = dispatch
    return result


def read_inputs(db, store, areas, compact, errors, permission=None):
    state = store.snapshot()
    rows = (evidence(store, areas, state, compact, errors) if permission is None
            else evidence(store, areas, state, compact, errors, permission))
    if permission is not None:
        areas = [area for area in areas if permission(area) is None]
        rows = {key: row for key, row in rows.items() if key[0] in areas}
    new = []
    if compact:
        if not db.in_transaction:
            db.execute("BEGIN")
        for area in areas:
            area_rows = [row for key, row in rows.items() if key[0] == area]
            area_new = []
            db.execute("SAVEPOINT area_progress")
            for row in area_rows:
                if permission is not None and permission(area) is not None:
                    break
                key = (area, row["id"])
                previous = db.execute("SELECT revision FROM work WHERE area=? AND id=?", key).fetchone()
                if not previous or previous[0] != row["revision"]:
                    consumed = row.get("journal_consumed") is True
                    save_work(db, row, 4 if consumed else 1, consumed)
                    if not consumed:
                        area_new.append(row)
            if permission is None or permission(area) is None:
                cursor = digest([row["revision"] for row in area_rows])
                db.execute("INSERT INTO progress VALUES(?,?) ON CONFLICT(area) DO UPDATE SET cursor=excluded.cursor "
                           "WHERE cursor<>excluded.cursor", (area, cursor))
                new.extend(area_new)
            else:
                db.execute("ROLLBACK TO area_progress")
                for row in area_rows:
                    rows.pop((area, row["id"]))
            db.execute("RELEASE area_progress")
    return rows, new


def _wave_enabled(store):
    try:
        return incidents.settings(store, validate_destination=False)["enabled"]
    except FAULTS:
        return False


def _wave_observations(store, run, known):
    """Project saved DreamOn evidence without reflecting private prompt or response text."""
    from . import wave_events
    from .wave_measurements import stage_measurements

    if not _wave_enabled(store) or run.get("wave_capture_enabled") is False:
        return
    scope = dict(measurement="dreamon", area=run["area"])
    common = dict(request_id=run["id"], thread=store.session, consumer=run.get("receiver"))
    advice = store.snapshot().get("dreamon_advice", {})
    results = []

    def emit(kind, identity, *, attempt, source, **fields):
        if identity in known:
            return
        receipt = wave_events.capture(store.project, kind, event_id=identity, attempt_id=attempt,
                                      scope=dict(scope, boundary=kind), source=dict(source, database=DATABASE),
                                      once=True, **common, **fields)
        results.append(receipt)
        if receipt["status"] == "RECORDED":
            known.add(identity)
        else:
            print(f"DreamOn Wave capture unavailable for {kind}", file=sys.stderr)

    for assignment in run.get("continued_assignments", ()):
        ident = assignment["assignment"]
        saved = advice.get(ident, {})
        host = assignment.get("dispatch_state")
        emit("dreamon-helper", "dreamon-helper-return-" + assignment["receipt"], attempt=ident,
             producer="host-helper", outcome="executed and returned" if host == "executed" else "returned",
             source=dict(receipt=assignment["receipt"], host_state=host),
             model=saved.get("model"))
    for stage in run["stages"]:
        ident = stage["id"]
        locator = dict(stage_id=ident, stage=stage["stage"])
        boundaries = stage_measurements([stage])
        values = (
            ("elapsed_seconds", boundaries["stage_monotonic_sum_seconds"], "s", "stage monotonic timer"),
            ("cpu_seconds", boundaries["stage_cpu_sum_seconds"], "s", "stage CPU counter"),
            ("encoded_input_bytes", boundaries["encoded_input_bytes"], "bytes", "encoded stage input"),
            ("encoded_output_bytes", boundaries["encoded_output_bytes"], "bytes", "encoded stage output"),
            ("event_log_bytes_examined", boundaries["event_log_bytes_examined"], "bytes", "event cursor read"),
            ("peak_memory_kib", boundaries["process_or_child_peak_kib"], "KiB", "process-or-child high-water memory"),
            ("calls", stage.get("calls"), "calls", "stage-managed calls"),
        )
        metrics = {name: dict(value=value, unit=unit, source="DreamOn stage receipt", basis=basis)
                   for name, value, unit, basis in values if value is not None}
        emit("dreamon-stage", "dreamon-stage-" + ident, attempt=ident, producer=stage["stage"],
             source=locator, started_at=stage.get("started_at"), ended_at=stage.get("finished_at"),
             outcome=stage.get("status"), metrics=metrics)
        for record in stage.get("records", ()):
            if not isinstance(record, dict):
                continue
            if stage["stage"] == "implement" and isinstance(effect := record.get("receipt"), dict):
                status = effect.get("status")
                if isinstance(status, str):
                    emit("dreamon-effect", "dreamon-effect-" + digest([ident, record.get("id"), status]),
                         attempt=None, producer="dreamon-implementation", source=dict(locator, related_attempt=ident),
                         outcome=status, effect={k: effect[k] for k in ("commit", "status") if k in effect})
            for used in record.get("assistance_receipts", ()):
                emit("dreamon-helper-use", "dreamon-helper-use-" + digest([ident, used["receipt"]]),
                     attempt=None, producer="dreamon-investigation",
                     source=dict(locator, receipt=used["receipt"], related_attempt=used["assignment"]), actual_use=used.get("receiver_event"),
                     independent_check=used.get("independent_outcome"))
    return results


def recover_wave(store, ident):
    """Retry only Wave receipts from an exactly selected and owned saved run."""
    from . import wave_events

    require(isinstance(ident, str) and re.fullmatch(r"[a-f0-9]{32}", ident), "choose an exact DreamOn iteration ID")
    require(policy.resolve(store, store.snapshot())["harness"]
            and _wave_enabled(store), "Wave capture is disabled")
    with closing(database(store, False)) as db:
        require(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='runs'").fetchone(),
                "no saved DreamOn iterations")
        run = next(_runs(db, ident=ident), None)
    require(run is not None and run.get("receiver") == digest([store.key, store.actor, store.session]),
            "DreamOn iteration is unavailable in this owner and session scope")
    existing, _ = wave_events.replay(store.project)
    prior = [event for row in existing if (event := row["event"]).get("request_id") == ident
             and event.get("thread") in (None, store.session)
             and event.get("consumer") in (None, run["receiver"])]
    original = run.get("wave_capture_enabled")
    stage_ids = {stage["id"]: stage for stage in run["stages"]}
    def matches_stage(event):
        stage = stage_ids.get(event.get("attempt_id"))
        if stage is None or stage.get("started_at") is None or stage.get("finished_at") is None:
            return False
        # The retained and pilot writers prefixed the stage name in earlier receipts.
        return (event.get("kind") in ("dreamon-stage", "pilot-observation", "retained-observation")
                and event.get("producer") in (stage["stage"], "dreamon-" + stage["stage"])
                and event.get("started_at") == stage["started_at"]
                and event.get("ended_at") == stage["finished_at"])

    observed = any(matches_stage(event) for event in prior)
    require(original is True or (original is None and observed),
            "No enabled Wave capture evidence belongs to this saved iteration")
    # Earlier receipts may use another event ID. Match immutable attempt/commit facts.
    known = set()
    for event in prior:
        if event.get("kind") not in {"pilot-observation", "retained-observation"} or not isinstance(event.get("scope"), str):
            continue
        attempt = event.get("attempt_id")
        if matches_stage(event):
            known.add("dreamon-stage-" + attempt)
        for stage in run["stages"]:
            commit = (event.get("effect") or {}).get("commit")
            if commit and event.get("producer") == "dreamon-implementation" and event.get("outcome") == "applied":
                for record in stage.get("records", ()):
                    effect = record.get("receipt") or {}
                    if effect.get("commit") == commit and effect.get("status") == "applied":
                        known.add("dreamon-effect-" + digest([stage["id"], record.get("id"), "applied"]))
        if (event.get("producer") == "host-helper" and event.get("actual_use")
                and isinstance((event.get("source") or {}).get("receipts"), dict)):
            known.update("dreamon-helper-return-" + assignment["receipt"]
                         for assignment in run.get("continued_assignments", ()) if assignment["assignment"] == attempt)
    receipts = _wave_observations(store, run, known)
    require(receipts is not None, "Wave capture is disabled")
    return dict(iteration=ident, status="PARTIAL" if any(item["status"] != "RECORDED" for item in receipts) else "RECORDED",
                receipts=receipts)


def _capture_wave(store, run, known):
    try:
        _wave_observations(store, run, known)
    except FAULTS + (AttributeError,) as error:
        print(f"DreamOn Wave capture unavailable: {type(error).__name__}", file=sys.stderr)


def checkpoint(db, run):
    with db:
        db.execute("INSERT OR REPLACE INTO runs VALUES(?,?)", (run["id"], encode(run)))


def collect_once(store, *, before_write=None):
    start, clock = usage(store), time.time()
    counters, errors = {}, []
    try:
        reply = capture.collect(store, dispatch=False, accounting=counters, before_write=before_write)
        errors.extend(reply.get("conflicts", []))
    except FAULTS as exc:
        errors.append(str(exc))
        reply = dict(status="PARTIAL", reason=str(exc))
    stage = observe("capture", [], start, clock, store, errors, [], capture=dict(reply))
    for key in ("inputs", "received", "examined", "outputs", "unique", "bytes_read", "bytes_written"):
        stage[key] = counters.get(key)
    stage.update(counters)
    stage["event_log_bytes_examined"] = counters.get("bytes_read")
    for field in ("record_schema", "primary_outputs", "ordinary_outputs", "primary_output_revision",
                  "encoded_input_bytes", "encoded_output_bytes"):
        stage.pop(field, None)
    stage["counter_source"] = "event_cursor"
    return reply, stage


def prior_receipt(db, action, areas, claim, auto, budget, store=None, selected=None):
    """Select only evidence that can affect this invocation, without reusing stale state."""
    if claim:
        return next(_runs(db, ident=claim["runner"]), None) if claim["runner"] else None
    if auto:
        return next(_runs(db, newest=True), None) if budget.get("interval_seconds") else None
    receiver = digest([store.key, store.actor, store.session]) if store else None
    settings = store.snapshot() if store else {}
    advice = settings.get("dreamon_advice", {})
    stopped = settings.get("dreamon_stops", {})
    return next((row for row in _runs(db, newest=True)
                 if not stopped.get(row["id"]) and (row["stop"] == "interrupted" or (
                     receiver is not None and row.get("receiver") == receiver
                     and (row["stop"] == "effect_ready" or row["stop"] == "assistance_pending"
                          and any(assignment["assignment"] in advice
                                  for assignment in row.get("pending_assignments", ())))
                 )) and row.get("action") == action
                 and row["area"] in areas and row.get("reservation") is None
                 and (selected is None or selected == row.get("item"))), None)


def execute(store, db, held, action, areas, auto, budget, deliver, limit, stop, captured, claim=None, ticket=None,
            selected=None, host_available=False):
    from kb.dreamon_analysis import analyse, propose
    from kb.dreamon_report import render

    start, clock = usage(store), time.time()
    errors, stages, results = [], [], []
    dispatches, wave_known = {}, set()
    active_run = None

    def record_dispatch(receipt):
        if isinstance(receipt, dict) and isinstance(receipt.get("id"), str):
            ident = receipt["id"]
            prior = dispatches.setdefault(ident, receipt)
            if prior != receipt:
                dispatches[ident] = dict(id=ident, status="conflicting measurements")

    def permission(area=None, stage=None, *, check_budget=True):
        state = store.snapshot()
        resolved = policy.resolve(store, state)
        if not resolved["harness"]:
            return "harness_off"
        if (stop and stop()) or (active_run and state.get("dreamon_stops", {}).get(active_run)):
            return "user_stop"
        if claim:
            milestone.guard(db, claim)
        if auto:
            denial, _ = worker_access(store, action, ticket, [area] if area else areas, state, resolved)
            if denial:
                return denial
            if stage and area and not options(state, area)[stage]:
                return "automatic_" + stage + "_off"
        if check_budget:
            over = exhausted(store, start, run_budget(store, auto) if auto else budget, 0, 0)
            if over:
                return "budget_" + over
        return None

    if claim:
        milestone.guard(db, claim)
    previous = prior_receipt(db, action, areas, claim, auto, budget, store, selected)
    if previous:
        active_run = previous["id"]
    blocked = permission()
    if auto and previous and clock-previous.get("finished_at", 0) < budget.get("interval_seconds", 0):
        blocked = "budget_interval_seconds"
    if blocked:
        if claim and claim["runner"]:
            raise ValueError("resume awaits budget or permission to continue")
        return dict(status="PARTIAL", stop=blocked,
                    iterations=[], remaining=len(pending(db, areas)), report=None if claim else render(store.project, []))
    full = action in ("run", "background")
    compact = full or action == "consolidate"
    if captured:
        stages.append(captured)
        errors.extend(captured["missing"])
    resumed = None if auto else previous
    original = None
    if resumed and resumed.get("item") is not None:
        original = milestone.interrupted_input(db, claim) if claim else pinned_work(db, resumed)
    if original is not None:
        live, new = ({}, []) if claim else read_inputs(db, store, areas, compact, errors)
        if resumed["stop"] == "assistance_pending":
            if claim:
                state = store.snapshot()
                require(resumed["receiver"] == digest([store.key, store.actor, store.session])
                        and not state.get("dreamon_stops", {}).get(resumed["id"]), "milestone assistance stopped or out of scope")
                live = evidence(store, areas, state, False, errors)
                require(assistance._matches_finding(original, live.get((original["area"], original["id"]))),
                        "stale milestone assistance input")
                waiting = [packet for packet in resumed["pending_assignments"]
                           if packet["assignment"] not in state.get("dreamon_advice", {})]
                if waiting:
                    return dict(stop="assistance_pending", pending_assignments=waiting)
            fresh = live.get((original["area"], original["id"]))
            if not assistance._matches_finding(original, fresh):
                original = None
                resumed.update(stop="stale_assistance_input")
                with db:
                    db.execute("UPDATE run_work SET active=0 WHERE runner=?", (resumed["id"],))
                    checkpoint(db, resumed)
                resumed = None
            else:
                resumed["stop"] = "interrupted"
                used = list(resumed.pop("pending_assignments", []))
                resumed.setdefault("continued_assignments", []).extend(used)
                if original["position"] == 3 and not _repair(original):
                    original["position"] = 2
        if original is not None and original["position"] == 4:
            from .dreamon_effect import read_receipt, validate_receipt

            work = dict(original, runner=resumed["id"], reservation=resumed.get("reservation"))
            receipt = read_receipt(store, work)
            effect = validate_receipt(store, work, receipt)
            require(effect and any(stage["stage"] == "implement" and any(
                rec.get("receipt", {}).get("commit") == effect for rec in stage["records"])
                for stage in resumed["stages"]), "reconcile missing implementation progress")
            resumed.pop("readiness_stop", None)
            resumed.update(stop="recovered_effect", finished_at=time.time(), remaining=len(pending(db, areas)))
            if claim:
                result = dict(status="COMPLETE", stop=resumed["stop"], iterations=[resumed], missing=[],
                              remaining=resumed["remaining"])
                db.execute("UPDATE runs SET body=? WHERE id=?", (encode(resumed), resumed["id"]))
                milestone.outcome(store, db, claim, result)
                _capture_wave(store, resumed, wave_known)
                return result
    elif action == "capture":
        reply, measure = collect_once(store)
        errors.extend(measure["missing"])
        stages.append(measure)
        live, new = {}, []
    else:
        live, new = (read_inputs(db, store, areas, compact, errors, permission) if auto
                     else read_inputs(db, store, areas, compact, errors))
        if compact:
            stages.append(observe("consolidate", list(live.values()), start, clock, store, errors, new))
    receiver = digest([store.key, store.actor, store.session])
    reconnect = []
    if not auto and not claim:
        for prior in _runs(db, newest=True):
            if prior.get("reservation") or prior["stop"] != "assistance_pending" or prior["area"] not in areas:
                continue
            current = live.get((prior["area"], prior["item"]))
            if store.snapshot().get("dreamon_stops", {}).get(prior["id"]):
                prior["stop"] = "user_stop"
                with db:
                    db.execute("UPDATE run_work SET active=0 WHERE runner=?", (prior["id"],))
                    checkpoint(db, prior)
            elif current is not None and current["revision"] != prior["revision"]:
                prior["stop"] = "stale_assistance_input"
                with db:
                    db.execute("UPDATE run_work SET active=0 WHERE runner=?", (prior["id"],))
                    checkpoint(db, prior)
            elif (previous is None and prior.get("receiver") == receiver and prior.get("action") == action
                  and (not selected or selected == prior["item"]) and current is not None):
                reconnect.append(prior)
    queue = pending(db, areas)
    protected = set(db.execute("SELECT area,id,revision FROM run_work WHERE active=1"))
    queue = [row for row in queue if (row["area"], row["id"], row["revision"]) not in protected]
    if original is not None:
        queue.insert(0, original)
    if claim and claim["runner"]:
        require(resumed and resumed["id"] == claim["runner"] and resumed["stop"] == "interrupted"
                and resumed["area"] in areas and resumed.get("action") == action
                and resumed.get("reservation") == claim["id"], "unresolved milestone progress")
    candidates = []
    fresh = {(row["area"], row["id"]) for row in new}
    stops = store.snapshot().get("dreamon_stopped_findings", {})
    for row in queue:
        if digest([row["area"], row["id"], row["revision"]]) in stops:
            continue
        if selected and row["id"] != selected:
            continue
        if claim and claim["runner"] and row is not original:
            continue
        if auto and permission(row["area"]) is not None:
            continue
        if row.get("eligible") is False:
            continue
        if (row["position"] == 3 and not _repair(row) and not resumed and not auto and action in ("run", "propose")
                and (selected or assistance.has_return(store, row))):
            row = dict(row, position=2)
        if full and not resumed and row["position"] == 3 and not _repair(row):
            continue
        if action in STAGES[:2]:
            continue
        current = original if row is original else live.get((row["area"], row["id"]))
        if not current or row["revision"] != current["revision"]:
            if (resumed and not auto and row["position"] == 3 and row["id"] == resumed["item"]
                    and row["revision"] == resumed["revision"] and row["area"] == resumed["area"]):
                # Implementation reconciles the private receipt first. It must recheck the
                # current source before a new effect, even when the previous call stopped.
                candidates.append(row)
                continue
            errors.append("stale input " + row["id"] + " requires consolidation")
            continue
        if not full and (row["position"] == 4 or STAGES[row["position"]+1] != action):
            continue
        if auto and (row["area"], row["id"]) not in fresh:
            continue
        candidates.append(row)
    if reconnect and (selected or host_available and not candidates):
        # Keep independent work eligible. Reconnect only a live, still authorized request.
        state = store.snapshot()
        # Prefer the least selected eligible iteration. Break ties in original queue order.
        for prior in sorted(reversed(reconnect), key=lambda run: run.get("reconnect_selections", 0)):
            pinned = pinned_work(db, prior)
            if not assistance._matches_finding(pinned, live.get((prior["area"], prior["item"]))):
                continue
            allowed = {packet["receipt"] for request in pinned.get("assistance", ())
                       if (packet := assistance.delivery(store, pinned, request, state=state))}
            packets = [packet for packet in prior["pending_assignments"] if packet["receipt"] in allowed]
            if packets:
                if host_available and not selected:
                    # Persist selection before releasing the lock, even if lookup later loses its reply.
                    prior["reconnect_selections"] = prior.get("reconnect_selections", 0) + 1
                    checkpoint(db, prior)
                else:
                    db.commit()
                return dict(status="PARTIAL", stop="assistance_pending", iterations=[], iteration=prior["id"],
                            pending_assignments=packets, remaining=len(pending(db, areas)), missing=errors)
    if action == "implement" and not candidates and not resumed:
        earlier = next((prior for prior in _runs(db, newest=True)
                        if prior["stop"] == "assistance_pending" and prior.get("receiver") == receiver
                        and prior["area"] in areas and prior.get("action") in ("run", "propose")), None)
        if earlier is not None:
            return dict(status="PARTIAL", stop="assistance_pending", iterations=[], stages=[],
                        continuation=dict(iteration=earlier["id"], finding_id=earlier["item"],
                                          action=earlier["action"]), remaining=len(queue))
    if selected and not candidates and not resumed:
        if db.in_transaction:
            db.commit()
        return dict(status="PARTIAL" if errors else "IDLE", stop="selected_finding_unavailable",
                    iterations=[], missing=errors, stages=stages, remaining=len(queue))
    if action == "capture" and not reply.get("collected"):
        return dict(status="PARTIAL" if errors else "IDLE", iterations=[], stages=stages,
                    stop="idle", missing=errors, remaining=len(queue), report=None if claim else render(store.project, []))
    if not candidates and not new and not stages and not errors:
        errors.append("no current output from " + STAGES[STAGES.index(action)-1] if not full else "idle")
    if not candidates and not new and action != "capture" and not resumed:
        if not claim:
            db.commit()
        return dict(status="PARTIAL" if errors and errors != ["idle"] else "IDLE", iterations=[],
                    stop="idle", missing=errors, stages=stages, remaining=len(queue),
                    report=None if claim else render(store.project, []))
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
                              action=action, stages=[], stop="interrupted", wave_capture_enabled=_wave_enabled(store),
                              receiver=digest([store.key, store.actor, store.session]) if not auto else None,
                              started_at=time.time() if results else clock)
        active_run = run["id"]
        if resumed and not row:
            reason = "reconcile_interruption"
        if row and row["position"] == 4:
            reason = "recovered_effect"
        run["stages"].extend(stages)
        for previous_stage in run["stages"]:
            record_dispatch(previous_stage.get("dispatch"))
        stages = []
        if auto and (denial := permission(area if row else None)):
            return dict(status="PARTIAL", stop=denial, iterations=results, missing=list(errors), remaining=len(queue))
        with db:
            if claim:
                run["reservation"] = claim["id"]
                run["wave_id"] = str(claim["wave"])
                milestone.advance(db, claim, runner=run["id"])
            if row is not None:
                pin_work(db, run, row, row["position"], claim)
                if auto:
                    db.execute("UPDATE work SET trigger_seen=1 WHERE area=? AND id=? AND revision=?",
                               (row["area"], row["id"], row["revision"]))
            checkpoint(db, run)
        if run["stages"] or run.get("continued_assignments"):
            _capture_wave(store, run, wave_known)
        depth, resource_stop, effect_pending = 0, None, False
        if row:
            for pos in range(row["position"]+1, 5):
                stage = STAGES[pos]
                if not full and stage != action:
                    break
                if action == "background" and pos > 2:
                    reason = "background_complete"
                    break
                if (denial := permission(area, stage)):
                    reason = denial
                    break
                if (key := exhausted(store, start, budget, count, depth)):
                    reason = "budget_" + key
                    break
                if stage == "implement" and not _repair(row) and not run.get("scoped_effect"):
                    reason = row.get("proposal", {}).get("disposition", "evidence_required")
                    run["readiness_stop"] = reason not in ("verified_remedy", "justified_no_action")
                    if reason not in ("verified_remedy", "justified_no_action"):
                        errors.append(reason)
                    break
                before, timestamp = usage(store), time.time()
                missing, records, execution_error, dispatch, continuation = [], [], False, None, False
                try:
                    if stage == "analyse":
                        records = analyse([row])
                        if records and "ranking" in row:
                            records[0]["ranking"] = row["ranking"]
                    elif stage == "propose":
                        from .dreamon_evidence import finalize_checks, verify_route_observations
                        try:
                            receipts = verify_route_observations(store, row, permit=lambda: permission(area, stage))
                            if receipts:
                                row, = analyse([finalize_checks(store, store.snapshot(), row)])
                        except FAULTS as exc:
                            errors.append("route inventory unavailable: " + type(exc).__name__)
                        from .knowledge_retrieval import investigate as retrieve
                        deadline = budget.get("seconds")

                        def remaining():
                            return max(0, deadline - elapsed(store, start)["seconds"]) if deadline is not None else 2

                        questions = assistance.investigation_questions(row)
                        retrieval = {}
                        scope = row.get("scope") or {}
                        ordinary = next((q["lookup"] for q in questions
                                         if q["wake"] != "matching journal revision"), None)
                        local_input = row
                        if ordinary and not scope.get("knowledge"):
                            local_input = dict(row, scope=dict(scope, knowledge=dict(recall=ordinary)))
                        try:
                            local = retrieve(store, local_input, seconds=remaining())
                        except FAULTS as exc:
                            local = dict(status="local lookup failed", error=type(exc).__name__)
                        retrieval["local_retrieval"] = local

                        original_query = (local_input.get("scope") or {}).get("knowledge")
                        lookup_results = {}
                        events = row.get("unresolved_journal_events", {})
                        event_results = journal_event_scope(store, store.snapshot(), set(events.values())) if events else {}
                        for question in questions:
                            if question["wake"] != "matching journal revision":
                                continue
                            lookup = question["lookup"]
                            if lookup in lookup_results:
                                continue
                            recall = dict(recall=lookup)
                            if original_query == recall:
                                reply = local
                            elif denial := permission(area, stage, check_budget=False):
                                reply = dict(status=denial)
                            elif not (seconds := remaining()):
                                reply = dict(status="time budget exhausted")
                            else:
                                # Keep the original catalogue and software inventory reads on their own path.
                                try:
                                    reply = retrieve(store, dict(revision=row["revision"], scope=dict(knowledge=recall)),
                                                     seconds=seconds)
                                except FAULTS as exc:
                                    reply = dict(status="local lookup failed", error=type(exc).__name__)
                            ref = question["observation"]
                            lookup_results[lookup] = dict(
                                question=lookup, log_ref=ref, result=reply,
                                journal=event_results.get(events.get(ref), {"status": "no capture event available"}),
                                continuation=dict(finding=row["id"], revision=row["revision"], recall=lookup),
                            )
                        if lookup_results:
                            retrieval["journal_retrieval"] = list(lookup_results.values())
                        records = [assistance.investigate(store, row, retrieval=retrieval)]
                        if area == "knowledge" and row.get("acquisition_key") and records:
                            from . import acquisition
                            if isinstance(row["acquisition_key"], str) and row["id"] == "knowledge-" + row["acquisition_key"]:
                                decision = acquisition.process(
                                    store, row["acquisition_key"],
                                    budget=lambda reservation: acquisition_budget(
                                        store, budget, start, dispatches, automatic=auto, reservation=reservation),
                                    check=lambda: permission(area, "propose"))
                                dispatch = decision.get("dispatch")
                                record_dispatch(dispatch)
                                continuation = decision.get("pending") is True
                                records[0]["knowledge"] = {k: decision[k] for k in
                                    ("status", "key", "denials", "pending", "usage") if k in decision}
                    else:
                        from .dreamon_effect import implement, read_receipt

                        def check():
                            denied = permission(area, "implement")
                            if denied:
                                return denied.removeprefix("budget_")
                            current_budget = run_budget(store, auto) if auto else budget
                            return exhausted(store, start, current_budget, count, depth)

                        def guard_effect(grant):
                            assistance.guard_fix(store, row, aid, grant)
                            if claim:
                                milestone.guard(db, claim)
                                require(milestone.head(store) == (claim["checkpoint"] or claim["revision"])
                                        == grant["head"], "revision changed before the reserved correction")
                                with db:
                                    milestone.advance(db, claim, checkpoint=grant["head"])

                        from .dreamon_effect import interrupted
                        aid, review_gap = assistance.fix_review(store, row)
                        if review_gap and not interrupted(store, row):
                            run["fix_assistance"] = aid
                            row["assistance"] = [q for q in row.get("assistance", []) if q["stage"] != "fix"] + [aid]
                            with db:
                                save_work(db, row, 3, True)
                                pin_work(db, run, row, 3, claim)
                            reason = "independent_review_required"
                            errors.append(review_gap)
                            break
                        deadline = budget.get("seconds")
                        effect_input = dict(row, runner=run["id"], scoped_effect=bool(run.get("scoped_effect")))
                        if claim:
                            milestone.guard(db, claim)
                            effect_input["reservation"] = claim["id"]
                        receipt = implement(store, effect_input, held, automatic=auto, resource_check=check,
                                            before_effect=guard_effect,
                                            recovery_check=lambda: permission(area, "implement", check_budget=False),
                                            remaining_seconds=None if deadline is None else
                                            max(0, deadline - elapsed(store, start)["seconds"]))
                        if aid["outcome"] == "check_at_replay" and receipt["status"] == "applied":
                            aid["outcome"] = "counterexample_verified"
                        records = [dict(row, receipt=receipt, fix_assistance=aid)]
                        # An implementation receipt supersedes the earlier proposal stop, even on refusal.
                        run.pop("readiness_stop", None)
                        if receipt["status"] != "applied":
                            try:
                                private_effect = read_receipt(store, effect_input)
                                effect_pending = (private_effect.get("runner") == run["id"]
                                                  and private_effect.get("reservation") == run.get("reservation"))
                            except (OSError, ValueError, TypeError, AttributeError):
                                pass
                            resource_stop = receipt.get("resource")
                            missing.append(receipt.get("cause") or "effect unverified")
                    if not records:
                        missing.append("no eligible output")
                except FAULTS as exc:
                    execution_error = True
                    missing.append(str(exc))
                if (denial := permission(area, stage, check_budget=False)):
                    reason = denial
                    errors.append(denial)
                    break
                ordinary = []
                if stage == "analyse":
                    from .dreamon_usage import observations
                    try:
                        ordinary = observations(store, row)
                    except FAULTS as exc:
                        errors.append("ordinary evidence: " + str(exc))
                if (denial := permission(area, stage, check_budget=False)):
                    reason = denial
                    errors.append(denial)
                    break
                measurement = observe(stage, [row], before, timestamp, store, missing, records,
                                      ordinary=ordinary, dispatch=dispatch, execution_error=execution_error)
                run["stages"].append(measurement)
                with db:
                    if claim:
                        milestone.guard(db, claim)
                    if not missing:
                        row = records[0]
                        position = pos - 1 if continuation else pos
                        if stage == "propose" and row["proposal"]["disposition"] in ("verified_remedy", "justified_no_action"):
                            position = 4
                        pin_work(db, run, row, position, claim)
                        latest = db.execute("SELECT revision FROM work WHERE area=? AND id=?",
                                            (row["area"], row["id"])).fetchone()
                        if latest is not None and latest[0] == row["revision"]:
                            save_work(db, row, position, True)
                    db.execute("INSERT OR REPLACE INTO runs VALUES(?,?)", (run["id"], encode(run)))
                _capture_wave(store, run, wave_known)
                depth += 1
                if continuation:
                    reason = "knowledge_pending"
                    break
                if missing:
                    reason = ("authority_required" if stage == "implement" and any(
                        "dreamon-authority.json is absent" in item for item in missing) else "decision_required")
                    errors.extend(missing)
                    break
        over = exhausted(store, start, budget, count, 0)
        if over:
            reason = "budget_" + over
        if resource_stop:
            reason = "budget_" + resource_stop if resource_stop in LIMITS else resource_stop
        if row and not auto and (not claim or host_available) and action in ("run", "propose", "implement"):
            stages_for_action = {"run": assistance.METHODS, "propose": ("investigate", "propose"),
                                 "implement": ("fix",)}
            pending_requests = [request for request in row.get("assistance", ())
                                if request.get("outcome") == "awaiting_agent"
                                and request.get("stage") in stages_for_action[action]]
            packets = [packet for request in pending_requests
                       if (packet := assistance.delivery(store, row, request)) is not None]
            if packets:
                reason = "assistance_pending"
                run["receiver"] = digest([store.key, store.actor, store.session])
                run["pending_assignments"] = [dict(packet, iteration=run["id"], dispatch_state="requested")
                                              for packet in packets]
        count += 1
        if reason == "complete" and full and (not candidates or limit is not None and count >= limit):
            reason = "iteration_limit" if candidates else "no_distinct_work"
        run.update(stop=reason, finished_at=time.time(), missing=list(errors), remaining=len(pending(db, areas)))
        from .wave_measurements import stage_measurements

        run["measurement_boundaries"] = stage_measurements(run["stages"], runner=run)
        if (row and not auto and not claim and action == "run" and reason == "evidence_required"
                and run.get("continued_assignments") and not run.get("scoped_effect") and not effect_pending):
            from .dreamon_effect import worker_draft
            try:
                draft = worker_draft(store, db, run, row)
                if draft:
                    run["correction"] = draft
            except FAULTS as exc:
                run["correction"] = dict(status="REFUSED", reason=str(exc), authority="NONE")
        if effect_pending:
            run.update(stop="interrupted", effect_recovery="required")
            checkpoint(db, run)
            return dict(status="PARTIAL", stop="reconcile_effect", iterations=[], missing=errors,
                        remaining=run["remaining"], resume_required=True)
        if claim and reason == "assistance_pending":
            checkpoint(db, run)
            return dict(stop=reason, pending_assignments=run["pending_assignments"])
        if claim:
            waiting = errors or reason.startswith("budget_") or reason == "knowledge_pending"
            result = dict(status="PARTIAL" if waiting else "COMPLETE",
                          stop=reason, iterations=[run], missing=errors, remaining=run["remaining"])
            db.execute("INSERT OR REPLACE INTO runs VALUES(?,?)", (run["id"], encode(run)))
            milestone.outcome(store, db, claim, result)
            return result
        with db:
            if reason != "assistance_pending":
                db.execute("UPDATE run_work SET active=0 WHERE runner=?", (run["id"],))
            db.execute("INSERT OR REPLACE INTO runs VALUES(?,?)", (run["id"], encode(run)))
        if (denial := permission(area if row else None, check_budget=False)):
            return dict(status="PARTIAL", stop=denial, iterations=results, missing=list(errors), remaining=len(queue))
        try:
            report = render(store.project, [run], persist=True, selected=True)
            result = dict(id=run["id"], area=area, stop=reason, report=report["markdown"],
                          readiness_stop=run.get("readiness_stop", False), paths=report["paths"], stages=[s["stage"] for s in run["stages"]])
            if run.get("correction") and not run.get("scoped_effect"):
                result["correction"] = run["correction"]
            if run.get("pending_assignments"):
                result["pending_assignments"] = run["pending_assignments"]
            if not auto:
                result_digest = digest(result)
                delivery_id = digest([store.key, run["id"], result_digest])
                deliveries = run.setdefault("deliveries", {})
                deliveries.setdefault(delivery_id, dict(digest=result_digest, acknowledged=False))
                result.update(delivery_id=delivery_id, delivery_digest=result_digest)
                checkpoint(db, run)
            results.append(result)
            if deliver:
                delivery_id = result.get("delivery_id") or digest([store.key, run["id"]])
                run["delivery"] = dict(id=delivery_id, state="dispatching")
                checkpoint(db, run)
                deliver(dict(result, delivery_id=delivery_id))
                run["delivery"]["state"] = "acknowledged"
                checkpoint(db, run)
        except FAULTS as exc:
            errors.append("report delivery: " + str(exc))
            reason = "report_failed"
            if run.get("delivery", {}).get("state") == "dispatching":
                run["delivery"]["state"] = "unknown"
            run.update(stop=reason, missing=list(errors))
            checkpoint(db, run)
            if results and results[-1]["id"] == run["id"]:
                results[-1]["stop"] = reason
            break
        if (reason not in ("complete", "decision_required", "evidence_required", "resolve_conflict",
                           "verified_remedy", "justified_no_action", "assistance_pending", "review_reuse",
                           "review_procedure_proposal", "review_controlled_research", "knowledge_pending") or not full or not candidates
                or (limit is not None and count >= limit) or depth == 0):
            break
        resumed = None
    waiting = errors or reason.startswith("budget_") or reason in ("knowledge_pending", "assistance_pending")
    return dict(status="PARTIAL" if waiting else "COMPLETE",
                stop=reason, iterations=results, missing=errors, remaining=len(pending(db, areas)))


def automatic_full(state):
    # Neither a legacy area flag nor an enabled stage grants full dispatch.
    return state.get(KEY, {}).get("automatic_full") is True


def run_budget(store, automatic):
    budget = limits(store)
    if automatic:
        budget.update(dict.fromkeys(SEARCH_CAPS.values(), 0))
        budget["findings"] = min(1, budget.get("findings", 1))
        budget["depth"] = min(3, budget.get("depth", 3))
    return budget


def _worker_runtime_pin(store):
    loaded = Path(__file__).resolve().parents[1]
    try:
        binding = project_binding(store.project)
        current_code = digest(Path(__file__).read_bytes())
        if binding is None:
            return current_code
        raw = binding.read_bytes()
        record = json.loads(raw, object_pairs_hook=unique_object)
        if (binding.parent.parent != store.project or store.project / record["runtime_path"] != loaded
                or record["code_binding_version"] != 1
                or record["code_sha256"].get("harness/dreamon_run.py") != current_code):
            return None
        return digest([digest(raw), current_code])
    except FAULTS:
        return None


def worker_ticket(store, state=None, resolved=None):
    state = store.snapshot() if state is None else state
    resolved = policy.resolve(store, state) if resolved is None else resolved
    saved = state.get(KEY, {})
    try:
        setting = incidents.settings(store)
        info = (store.project / incidents._CONFIG).lstat()
        capture_pin = [info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size] if setting["enabled"] and setting["log"] else None
    except FAULTS:
        capture_pin = None
    return dict(policy=resolved["revision"], capture=capture_pin, full=automatic_full(state),
                runtime=_worker_runtime_pin(store), generation=saved.get("worker_generation", 0), areas={
                    area: digest([options(state, area), saved.get("areas", {}).get(area, {}).get("worker_generation", 0)])
                    for area in AREAS})


def worker_access(store, action, ticket, areas, state, resolved):
    current = worker_ticket(store, state, resolved)
    if not resolved["harness"]:
        return "harness_off", []
    if action == "run" and not current["full"]:
        return "automatic_full_off", []
    active = [area for area in areas if options(state, area)["enabled"]]
    if not active:
        return "off", []
    if current["capture"] is None:
        return "capture_off", []
    if current["runtime"] is None:
        return "worker_runtime_unavailable", []
    if (not ticket or any(ticket.get(key) != current[key]
                          for key in ("policy", "capture", "full", "generation", "runtime"))):
        return "worker_superseded", []
    keep = [area for area in active if ticket.get("areas", {}).get(area) == current["areas"][area]]
    return (None, keep) if keep else ("worker_superseded", [])


def background(store, measurement, *, ticket=None):
    ticket = worker_ticket(store) if ticket is None else ticket
    action = "run" if ticket.get("full") else "background"
    return command(store, [action], automatic=True, captured=measurement, ticket=ticket)



def memory_decision(store, iteration, decision, confirm):
    """Record an owner decision about one current memory proposal through the journal."""
    from . import operations

    require(decision in ("accept", "reject"), "memory decision must be accept or reject")
    receiver = digest([store.key, store.actor, store.session])
    with closing(database(store, False)) as db:
        run = next(_runs(db, ident=iteration), None)
        require(run and run.get("receiver") == receiver and run.get("area") == "memory"
                and run.get("trigger") == "manual" and not run.get("reservation"),
                "unknown memory iteration for this receiver")
        row = pinned_work(db, run, inactive=True)
    require(row["position"] == 3, "review the current memory proposal first")
    require(run["stop"] != "assistance_pending", "resolve the pending memory assignment before deciding")
    source = row["id"]
    name = workflow_usage.ANSWER + source
    ident = reported_work.PREFIX + name
    body = dict(kind="DreamOn memory proposal decision", object=source,
                decisions=[dict(decision=decision)], dreamon_iteration=iteration)

    def verify(state):
        access = policy.resolve(store, state)
        require(access["harness"] and "local" in access["locations"]
                and not state.get("dreamon_stops", {}).get(iteration), "memory decision is stopped or denied")
        existing = reported_work.entries(state).get(ident)
        if existing is not None:
            reported_work.check_entry(existing)
            require(reported_work.owned(store, existing) and reported_work.present(existing) == body,
                    "the memory proposal already has a different decision")
            return existing
        current = evidence(store, ["memory"], state, False, []).get(("memory", source))
        require(current and current["revision"] == row["revision"], "the memory proposal changed")
        return None

    existing = verify(store.snapshot())
    if existing is not None:
        return dict(status="REPORTED", iteration=iteration, decision=decision, id=ident,
                    revision=len(existing["revisions"]), recovered=True, authority="NONE")
    require(callable(confirm), "memory decision requires the trusted owner confirmation")
    if not confirm(dict(area="memory", iteration=iteration, proposal=source, revision=row["revision"],
                        decision=decision, scope=row.get("scope"))):
        return dict(status="CANCELLED")
    with dreamon.only_run(store, "memory"):
        receipt = reported_work.record(
            store, dict(body, id=name), private_text=operations.PRIVATE_TEXT, allowed=verify,
            command=lambda name: operations.task_status_command(store, name))
    return dict(receipt, iteration=iteration, decision=decision)

def command(root, args, *, manual=False, deliver=None, stop=None, automatic=False, captured=None,
            milestone_request=None, ticket=None, confirm=None, host=None):
    """The CLI supplies manual=True only after a fresh interactive user confirmation."""
    store = root if isinstance(root, Store) else Store(root)
    words = list(args)
    if milestone_request is not None:
        require(type(milestone_request) is milestone.Milestone and manual is True and not automatic
                and words == ["run"], "controlled round needs one explicit manual project run")
    action = words.pop(0) if words else "run"
    require(host is None or action in ("run", "propose", "implement", "fix") and not automatic,
            "a host adapter requires a manual stage")
    if action == "memory-decision":
        require(not automatic and len(words) == 2, "use memory-decision ITERATION accept|reject")
        return memory_decision(store, words[0], words[1], confirm)
    if action == "prepare":
        from .dreamon_effect import prepare

        require(not automatic and len(words) >= 3, "use prepare ITERATION PATCH ROLE=TEST [ROLE=TEST ...]")
        checks = {}
        for role_test in words[2:]:
            role, separator, method = role_test.partition("=")
            require(separator and role not in checks and method, "expected one ROLE=TEST per effect check")
            checks[role] = method
        return prepare(store, words[0], words[1], checks)
    if action == "authorize":
        from .dreamon_effect import authorize

        require(not automatic and len(words) == 1, "use authorize PROPOSAL")
        return authorize(store, words[0], confirm)
    area = words.pop() if words and words[-1] in AREAS else None
    require((captured is None and ticket is None) or automatic, "only the collector supplies capture measurements")
    require(not automatic or action in ("run", "background"), "invalid automatic stage")
    require(action != "background" or automatic, "collector only")
    if action in ("on", "off"):
        require(action == "off" or policy.resolve(store, store.snapshot())["harness"], "harness off")
        require(len(words) <= 1, "invalid setting")
        return configure(store, action, words[0] if words else None, area)
    if action == "review" and words[:1] == ["--assignment"]:
        require(len(words) == 2 and area is None, "use review --assignment ASSIGNMENT_ID")
        return assistance.read_assignment(store, words[1])
    if action in ("status", "stats", "review", "report"):
        require(not words or action == "report" and len(words) == 1, "invalid report arguments")
        return inspect(store, action, area, words[0] if words else None)
    action = "implement" if action == "fix" else action
    require(action in STAGES or action in ("run", "background"), "unknown DreamOn stage")
    limit = 1
    selected = None
    if words[:1] == ["--finding"]:
        require(action == "run" and not automatic and len(words) == 2 and words[1].strip(),
                "use run --finding FINDING_ID")
        selected = words[1]
        words = []
    if words:
        require(host is None, "a host adapter requires a single iteration")
        require(action == "run", "unexpected argument for " + action)
        require(manual is True and not automatic, "only a current manual user can request repetition")
        if words == ["--until-idle"]:
            limit = None
        else:
            require(len(words) == 2 and words[0] == "--iterations" and words[1].isascii()
                    and words[1].isdecimal() and int(words[1]) > 0, "expected --iterations N or --until-idle")
            limit = int(words[1])
    state = store.snapshot()
    resolved = policy.resolve(store, state)
    require(resolved["harness"] or automatic, "harness off")
    areas = [a for a in AREAS if not area or a == area]
    if automatic:
        ticket = worker_ticket(store, state, resolved) if ticket is None else ticket
        denial, areas = worker_access(store, action, ticket, areas, state, resolved)
        if denial:
            return dict(status="IDLE", stop=denial, iterations=[])
    # Re-read limits under the project lock. Preflight can fail without opening SQLite.
    run_budget(store, automatic)
    try:
        with dreamon.only_run(store, area or "project") as held:
            state = store.snapshot()
            resolved = policy.resolve(store, state)
            config = run_budget(store, automatic)
            if automatic:
                state = store.snapshot()
                resolved = policy.resolve(store, state)
                denial, areas = worker_access(store, action, ticket, areas, state, resolved)
                if denial or stop and stop():
                    return dict(status="IDLE", stop=denial or "user_stop", iterations=[])
                blocked = exhausted(store, usage(store), config, 0, 0)
                if blocked:
                    return dict(status="PARTIAL", stop="budget_" + blocked, iterations=[])
            else:
                require(resolved["harness"], "harness off")
            with closing(database(store, True)) as db:
                if milestone_request is not None:
                    def invoke(claim):
                        return execute(store, db, held, action, areas, False, config, None, 1, stop, None, claim,
                                       host_available=host is not None)
                    result = milestone.dispatch(store, db, milestone_request, areas, invoke, deliver)
                else:
                    result = execute(store, db, held, action, areas, automatic, config, deliver, limit, stop, captured,
                                     ticket=ticket, selected=selected, host_available=host is not None)
        if host is not None:
            packets = result.get("pending_assignments", []) or [
                packet for iteration in result.get("iterations", ()) for packet in iteration.get("pending_assignments", ())
            ]
            if packets:
                progress = result["host_progress"] = []
                for packet in packets:
                    try:
                        progress.append(assistance.dispatch_host(store, packet, host))
                    except FAULTS as exc:
                        progress.append(dict(assignment=packet["assignment"], status="host_observation_unavailable",
                                             reason=type(exc).__name__, continuation="reconnect by assignment ID"))
        return result
    except sqlite3.Error as exc:
        raise ValueError(f"DreamOn progress database unavailable: {exc}") from exc
