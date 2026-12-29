"""Join managed prepare calls to exact reuse decisions without replaying work.

The operation's pin comparison establishes the independent receipt set. Recall
ranking, prepare response inclusion and use each have separate evidence.
"""
from collections import Counter, defaultdict
import json

from . import decision_memory, incidents
from .state import digest, encode

NAME = "prepare.recall"


def _owned(store, row):
    return isinstance(row, dict) and (row.get("project"), row.get("actor"), row.get("session")) == (
        store.key, store.actor, store.session)


def observe(store, state, job, ranked, reply, comparison, seconds):
    """Emit one optional use observation. Do not copy prompts, labels, reasons or results."""
    try:
        if not incidents.enabled(store):
            return
        request = job["request_id"]
        response = reply.get("recall", {})
        delivered = len(response.get("references", ()))
        candidates = []
        for rank, row in enumerate(ranked, 1):
            ref = row["reference"]
            if ref["kind"] not in ("case-memory", "failure"):
                continue
            candidates.append([ref["digest"], rank, "phase1.references" in row["provenance"],
                               row["eligibility"]])
        eligible, refused = [], []
        if comparison is not None:
            for prior in comparison["candidates"]:
                if _owned(store, prior) and prior["request_id"] != request:
                    eligible.append(digest(prior))
            for exclusion in comparison["excluded"]:
                prior = state["jobs"].get(exclusion["id"])
                if (_owned(store, prior) and prior.get("execution_key") == job.get("execution_key")
                        and job.get("execution_key") and prior.get("request_id") != request):
                    refused.append([digest(prior), digest(exclusion["reason"])])
        data = dict(candidates=candidates, applicable=eligible, refused=refused,
                    checked=comparison is not None and bool(job.get("execution_key")), shown=delivered)
        fields = {"request_id": request} if incidents._identifier(request) else {}
        incidents.emit(store, "use", family="recall", name=NAME, outcome="found" if ranked else "no match",
                       elapsed_s=seconds, total=len(ranked), response_bytes=len(encode(response)) if response else 0,
                       query_key=job["fingerprint"], receipt_refs=encode(data).decode(),
                       trace_digest=digest([job["fingerprint"], data]), **fields)
    except (AttributeError, KeyError, TypeError, ValueError, OSError):
        # The independent journal still counts this request and exposes the missing observation.
        return


def _read(event):
    try:
        data = json.loads(event["receipt_refs"])
        if (event["trace_digest"] != digest([event["query_key"], data])
                or type(data["shown"]) is not int or not 0 <= data["shown"] <= event["total"]
                or type(data["checked"]) is not bool):
            return None
        candidates = {}
        for ref, rank, indexed, eligibility in data["candidates"]:
            if (not isinstance(ref, str) or type(rank) is not int or not 1 <= rank <= event["total"]
                    or type(indexed) is not bool or not isinstance(eligibility, str) or ref in candidates):
                return None
            candidates[ref] = dict(rank=rank, indexed=indexed, delivered=rank <= data["shown"],
                                   eligibility=eligibility)
        applicable = set(data["applicable"])
        refused = dict(data["refused"])
        if applicable.intersection(refused) or not all(isinstance(k, str) for k in (*applicable, *refused)):
            return None
        return dict(candidates=candidates, applicable=applicable, refused=refused, checked=data["checked"])
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def _goals(store, state, events, diagnostics):
    from . import dreamon_usage
    owners = {}
    for key, goal in state.get("decision_goals", {}).items():
        if not _owned(store, goal) or type(goal.get("revision")) is not int:
            continue
        refs = {r["request_id"] for r in goal.get("request_refs", [])
                if isinstance(r, dict) and isinstance(r.get("request_id"), str)}
        owners[key] = goal, refs
    checks = defaultdict(list)
    by_key = {digest([store.key, name]): item for name, item in owners.items()}
    for result in dreamon_usage._project(state, owners, events, {}, diagnostics):
        if result.get("kind") == "goal_outcome":
            goal, refs = by_key[result["goal_key"]]
            direct = {item.get("request_id") for item in goal.get("completion_checks", ())
                      if isinstance(item, dict)}
            for request in refs:
                proof = (result.get("check_digest") if result.get("verified") and not diagnostics
                         and request in direct else None)
                checks[request].append(proof)
    return checks


def _summary(rows):
    from kb.wave_metrics import observed
    counts = dict(tasks=len(rows))
    for key in ("traced", "opportunity", "retrieval_missed", "delivery_missed", "justified_skip",
                "unnecessary_read", "applied", "rejected", "correct_reuse", "avoidable_rediscovery"):
        known = [row[key] for row in rows if row[key] is not None]
        counts[key] = dict(yes=sum(known), known=len(known), unknown=len(rows)-len(known))
    counts["unknown_use"] = sum(row["applied"] is None for row in rows)
    for key in ("calls", "repeated_calls", "elapsed_s", "response_bytes"):
        counts[key] = observed([row[key] for row in rows])
    return counts


def report(store, state, *, events=None, diagnostics=(), consolidated=None):
    """Read each job once. Leave the effect of unobserved, incomplete or stale work unknown."""
    from . import dreamon_usage
    if events is None:
        events, diagnostics = incidents.events(store)
    scoped = [e for e in events if e.get("project") == store.key and e.get("session") == store.session]
    ids = Counter(e.get("event_id") for e in scoped if isinstance(e.get("event_id"), str))
    unique = {e["event_id"]: e for e in scoped if isinstance(e.get("event_id"), str) and ids[e["event_id"]] == 1}
    if any(v > 1 for v in ids.values()):
        diagnostics = [*diagnostics, "conflicting event IDs"]
    calls = defaultdict(list)
    for event in unique.values():
        if event.get("kind") == "use" and event.get("name") == NAME and isinstance(event.get("query_key"), str):
            calls[event["query_key"]].append(event)
    jobs = {k: v for k, v in state.get("jobs", {}).items() if _owned(store, v) and k == v.get("request_id")}
    decisions = defaultdict(list)
    for key, row in state.get("decision_records", {}).items():
        if (_owned(store, row) and row.get("action") == "select" and row.get("id") == key
                and row.get("reason") and decision_memory.record_is_intact(row)):
            decisions[row.get("request_id")].append(row)
    checks = _goals(store, state, list(unique.values()), diagnostics)
    rows, references = [], []
    sources = None
    for request, job in jobs.items():
        key = job.get("fingerprint")
        attempts = calls.get(key, []) if isinstance(key, str) else []
        # The first preparation precedes the outcome. A later replay cannot repair a missed retrieval.
        first = attempts[0] if attempts else {}
        trace = _read(first) if first else None
        label = dreamon_usage._label(request) or digest(request)
        def total(field):
            values = [dreamon_usage._num(e.get(field)) for e in attempts]
            return sum(values) if values and None not in values else None
        method = state.get("stages", {}).get(job.get("revision"), {}).get("contract", {})
        conditions = job.get("request", {}).get("conditions", {})
        row = dict(request_id=label, revision=job.get("input_digest"), task=dreamon_usage._label(job.get("operation")),
                   discipline=dreamon_usage._label(conditions.get("domain")) or dreamon_usage._label(method.get("role")),
                   access="owner session", method="exact scope" if trace else None,
                   history=None, traced=bool(trace), calls=len(attempts) or None,
                   repeated_calls=len(attempts)-1 if attempts else None,
                   elapsed_s=total("elapsed_s"), response_bytes=total("response_bytes"),
                   query_event=first.get("event_id"), first_missing="query observation" if not trace else None,
                   opportunity=None, retrieval_missed=None, delivery_missed=None, applied=None, rejected=None,
                   correct_reuse=None, justified_skip=None, unnecessary_read=None, avoidable_rediscovery=None)
        rows.append(row)
        if not trace:
            continue
        candidates = trace["candidates"]
        eligible = trace["applicable"]
        refused = trace["refused"]
        row["history"] = "prior receipt" if candidates or eligible or refused else "no matching receipt"
        if trace["checked"]:
            row["opportunity"] = bool(eligible)
        if eligible:
            retrieved = {key for key, candidate in candidates.items() if candidate["eligibility"] == "ELIGIBLE"}
            row["retrieval_missed"] = not bool(eligible.intersection(retrieved))
            row["delivery_missed"] = not any(candidates.get(k, {}).get("delivered") for k in eligible)
            row["justified_skip"] = bool(job.get("request", {}).get("recheck"))
        if candidates or refused:
            row["rejected"] = True if refused else None
        used = job.get("reuse") or {}
        calculation = (job.get("calculation_record") or {}).get("reused_from") or {}
        chosen = used.get("id") or calculation.get("request_id")
        chosen_digest = used.get("digest") or calculation.get("receipt_digest")
        decision = next((d for d in decisions[request] if d.get("choice") == chosen
                         and (d.get("input") or {}).get("digest") == job.get("input_digest")), None)
        if sources is None and (eligible or candidates or refused or chosen):
            sources = {digest(item): item for item in jobs.values()}
        linked = isinstance(chosen_digest, str) and chosen_digest in (sources or {}) and sources[chosen_digest]["request_id"] == chosen and decision
        if linked:
            row["applied"] = True
            row["avoidable_rediscovery"] = False
            if len(attempts) == 1 and chosen_digest in eligible.intersection(candidates):
                row["unnecessary_read"] = False
            if checks[request] and all(checks[request]) and job.get("status") == "VERIFIED":
                row["correct_reuse"] = True
        elif row["justified_skip"] or (refused and not eligible and not chosen):
            row["applied"] = False
            if row["justified_skip"]:
                row["avoidable_rediscovery"] = False
        # Surface candidates for review. Pinned checks and legitimate retries can require repeats.
        row["repeated_query"] = len(attempts) > 1
        row["duplicate_result"] = bool(
            eligible and not chosen and job.get("status") == "VERIFIED" and job.get("output_digest")
            and any((sources or {}).get(k, {}).get("output_digest") == job["output_digest"] for k in eligible))
        for ref in sorted(set(candidates) | eligible | set(refused) | ({chosen_digest} if linked else set())):
            source = (sources or {}).get(ref, {})
            info = candidates.get(ref, {})
            capture = source.get("operation_incident_refs", {}).get("last_event_id")
            event = unique.get(capture, {})
            if (event.get("request_id") != source.get("request_id") or event.get("kind") != "operation"
                    or event.get("input_digest") != source.get("input_digest")):
                capture = None
            applied = bool(linked and chosen_digest == ref)
            rejected = ref in refused
            chain = dict(source=bool(source), capture=bool(capture),
                         consolidation=capture in consolidated if consolidated is not None and capture else None,
                         index=info.get("indexed"), query=bool(first), rank=bool(info),
                         delivery=info.get("delivered"), disposition=applied or rejected,
                         decision=applied or rejected, verification=applied and row["correct_reuse"])
            missing = next((k for k, v in chain.items() if not v), None)
            references.append(dict(request_id=label, receipt_digest=ref, source_event=capture,
                                   query_event=first["event_id"], rank=info.get("rank"),
                                   delivered=info.get("delivered"), applicable=ref in eligible,
                                   eligibility=info.get("eligibility"), use="applied" if applied else
                                   "rejected" if rejected else "unknown", rejection_digest=refused.get(ref),
                                   decision=decision["id"] if applied else None,
                                   verification=checks[request] if applied else [], stages=chain, first_missing=missing))
            if row["first_missing"] is None and missing:
                row["first_missing"] = missing
    groups = {}
    for field in ("task", "discipline", "access", "history", "method"):
        bins = defaultdict(list)
        for row in rows:
            bins[row[field] or "unknown"].append(row)
        groups[field] = {key: _summary(group) for key, group in bins.items()}
    return dict(rows=rows, counts=_summary(rows), references=references, groups=groups,
                scope="managed prepare, exact receipt comparison, first query per request plus repeat counters",
                capture_diagnostics=len(diagnostics))
