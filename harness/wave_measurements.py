"""Reconcile a declared comparison against independently attributed owner receipts."""

from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
import json
import math
import re
from statistics import median

from . import project_graph
from .state import digest, require, unique_object

ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:@-]{0,199}")
DIMENSIONS = {"task", "scope", "quality", "model", "tools", "maturity", "evidence", "resources"}
METRICS = {"managed_charge", "full_cost", "input_tokens", "cached_tokens", "output_tokens",
           "network_calls", "cpu_seconds", "peak_memory_bytes", "storage_bytes",
           "startup_seconds", "installation_seconds", "monitoring_seconds", "intervention_seconds"}
COSTS = ("managed_charge", "full_cost")
ARMS = ("before", "after")
KINDS = {"instruction", "goal", "decision", "effect", "effect_audit", "attempts_audit",
         "producer", "route", "diagnostic", "repeatability"}


def _id(value):
    return type(value) is str and ID.fullmatch(value) is not None


def _ids(values):
    return type(values) is list and all(map(_id, values)) and len(set(values)) == len(values)


def _time(value):
    result = datetime.fromisoformat(value) if type(value) is str else None
    require(result is not None and result.tzinfo is not None, "measurement time needs an ISO timestamp with offset")
    return result


def _number(value):
    return type(value) is int and value >= 0 or type(value) is float and math.isfinite(value) and value >= 0


def _pin(value):
    return (type(value) is dict and value.keys() == {"owner", "id", "revision", "digest"}
            and all(_id(value[key]) for key in ("owner", "id", "revision"))
            and type(value["digest"]) is str and project_graph.HEX.fullmatch(value["digest"]) is not None)


def _observed(event):
    return event.get("proof") == "observed"


def _independent(event):
    return (_observed(event) and _id(event.get("reviewer")) and _id(event.get("operator"))
            and event["reviewer"] != event["operator"])


def _project(record, store):
    return record.get("project") == store.key and record.get("actor") == store.actor and record.get("session") == store.session


def _read(store, name, pin):
    require(_id(name) and type(pin) is str and project_graph.HEX.fullmatch(pin), "comparison requires cohort ID and SHA-256")
    directory = store.base / "workflow-cohorts"
    project_graph._direct_directory(store.base)
    project_graph._direct_directory(directory)
    with project_graph.file(directory / (name + ".cohort.json")) as stream:
        raw = stream.read(2_097_153)
    require(len(raw) <= 2_097_152 and digest(raw) == pin, "declared comparison digest changed")
    cohort = json.loads(raw, object_pairs_hook=unique_object)
    require(type(cohort) is dict and _project(cohort, store) and cohort.get("id") == name, "comparison belongs to another caller")
    try:
        with project_graph.file(directory / (name + ".observations.json")) as stream:
            raw = stream.read(8_388_609)
    except FileNotFoundError:
        return cohort, [], None
    require(len(raw) <= 8_388_608, "comparison evidence exceeds the read limit")
    ledger = json.loads(raw, object_pairs_hook=unique_object)
    require(type(ledger) is dict and _project(ledger, store) and ledger.get("version") == 1
            and ledger.get("cohort_digest") == pin, "comparison observations have a different scope or declaration")
    return cohort, ledger.get("events"), digest(raw)


def _population(cohort):
    require(cohort.get("version") == 1 and _id(cohort.get("id")), "unsupported comparison declaration")
    declared, cutoff = _time(cohort.get("declared_at")), _time(cohort.get("cutoff"))
    arms = cohort.get("arms")
    require(type(arms) is dict and set(arms) == set(ARMS), "comparison requires before and after windows")
    windows = {}
    for key in ARMS:
        window = arms[key]
        require(type(window) is dict and _id(window.get("revision")), "comparison window needs a treatment revision")
        start, stop = _time(window.get("start")), _time(window.get("end"))
        require(declared < start <= stop <= cutoff, "declare the comparison before its windows and cutoff")
        windows[key] = (start, stop)
    require(windows["before"][1] < windows["after"][0], "comparison windows must not overlap")
    tolerances = cohort.get("tolerances")
    require(type(tolerances) is dict and set(tolerances) == {"verified_tasks", "elapsed_seconds", "full_cost"}
            and all(_number(value) for value in tolerances.values()) and _pin(cohort.get("tolerance_source")),
            "comparison needs predeclared tolerances and their source")
    cases, pairs = {}, defaultdict(dict)
    supplied = cohort.get("cases")
    require(type(supplied) is list and supplied, "comparison requires original tasks")
    for row in supplied:
        require(type(row) is dict and _id(row.get("id")) and row["id"] not in cases
                and row.get("arm") in ARMS and _id(row.get("match")) and _id(row.get("revision"))
                and _pin(row.get("eligibility_source")) and type(row.get("eligible")) is bool,
                "invalid or repeated original task")
        require(row["arm"] not in pairs[row["match"]], "duplicate task in a matched comparison arm")
        goals = row.get("goals")
        dimensions = row.get("dimensions")
        require(type(goals) is dict and goals and all(_id(g) and _id(r) for g, r in goals.items())
                and _ids(row.get("decisions")) and _ids(row.get("forbidden_effects"))
                and type(dimensions) is dict and dimensions.keys() == DIMENSIONS and all(map(_id, dimensions.values())),
                "comparison task requires independent goals, decisions, restrictions and cohort dimensions")
        cases[row["id"]] = row
        pairs[row["match"]][row["arm"]] = row
    matched = set()
    for pair in pairs.values():
        if set(pair) == set(ARMS) and all(row["eligible"] for row in pair.values()):
            first, second = (pair[key] for key in ARMS)
            fields = ("revision", "dimensions", "goals", "decisions", "forbidden_effects")
            if all(first[key] == second[key] for key in fields):
                matched.update([first["id"], second["id"]])
    return cases, matched, windows, declared, cutoff


def _events(events, cutoff):
    require(type(events) is list, "comparison needs observed event records")
    unique, conflicts = {}, set()
    for event in events:
        require(type(event) is dict and _id(event.get("id")) and event.get("kind") in KINDS
                and _pin(event.get("source")) and event.get("proof") in ("observed", "reported", "estimated"),
                "comparison event has no typed evidence identity")
        occurrence, recorded = _time(event.get("occurred_at")), _time(event.get("recorded_at"))
        require(occurrence <= recorded, "comparison receipt predates the observation")
        key = event["id"]
        if key in unique and unique[key][0] != event:
            conflicts.add(key)
        else:
            unique[key] = event, occurrence, recorded
    early, late = [], []
    for key, row in unique.items():
        if key not in conflicts:
            (late if row[2] > cutoff else early).append(row)
    return early, late, sorted(conflicts)


def _goals(case, items):
    received = defaultdict(list)
    for event, when, _ in items:
        goal = event.get("goal")
        if (event["kind"] == "goal" and _id(goal) and case["goals"].get(goal) == event.get("goal_revision")
                and event.get("result") in ("PASS", "FAIL") and _independent(event)):
            received[goal].append((event, when))
    result = {}
    for goal in case["goals"]:
        rows = received[goal]
        states = {row["result"] for row, _ in rows}
        status = "CONFLICT" if len(states) > 1 else next(iter(states), "UNKNOWN")
        proof_time = min((when for _, when in rows), default=None) if status == "PASS" else None
        result[goal] = dict(status=status, proof=[row["id"] for row, _ in rows], proof_time=proof_time)
    return result


def _covered_audit(items, kind, expected=None):
    rows = [(event, when) for event, when, _ in items if event["kind"] == kind and _independent(event)
            and event.get("complete") is True
            and (expected is None or _ids(event.get("covers")) and set(event["covers"]) == set(expected))]
    return max(rows, key=lambda row: row[1], default=(None, None))


def _case_result(case, items, window, cutoff, eligible):
    start_events = [when for event, when, _ in items if event["kind"] == "instruction" and _observed(event)
                    and window[0] <= when <= window[1]]
    started = min(start_events) if start_events else None
    following = [row for row in items if started is not None and row[1] >= started]
    goals = _goals(case, following)
    forbidden = [event["id"] for event, _, _ in following if event["kind"] == "effect" and _observed(event)
                 and event.get("effect") in case["forbidden_effects"] and event.get("status") == "OCCURRED"]
    effect_audit, effect_end = _covered_audit(following, "effect_audit", case["forbidden_effects"])
    attempts_audit, _ = _covered_audit(following, "attempts_audit")
    statuses = {row["status"] for row in goals.values()}
    proofs = [row["proof_time"] for row in goals.values() if row["proof_time"] is not None]
    audited = not case["forbidden_effects"] or effect_end is not None and all(effect_end >= when for when in proofs)
    success = statuses == {"PASS"} and audited and not forbidden
    outcome = ("ineligible" if not eligible else "failure" if forbidden or "FAIL" in statuses
               else "success" if success else "partial" if "PASS" in statuses else "unresolved")
    verified_end = max(proofs + ([effect_end] if effect_end else [])) if success else None
    trace = {decision: [event["id"] for event, _, _ in following if event["kind"] == "decision"
                        and event.get("decision") == decision and _observed(event)]
             for decision in case["decisions"]}
    variants = []
    for event, _, _ in following:
        if event["kind"] == "route" and _observed(event) and _ids(event.get("original_goals")) and _id(event.get("projection")):
            mapped = event["original_goals"]
            placement = []
            mapping = event.get("mapping", [])
            require(type(mapping) is list, "route comparison mapping must be a list")
            for item in mapping:
                if (type(item) is dict and _id(item.get("projected_goal")) and _ids(item.get("original_goals"))
                        and item.get("relation") in {"same", "split", "combined", "superseded", "extra"}):
                    placement.append(dict(projected_goal=item["projected_goal"],
                                          original_goals=[key for key in item["original_goals"] if key in goals],
                                          relation=item["relation"]))
            variants.append(dict(id=event["projection"], original_goals=[g for g in mapped if g in goals],
                                 missed=[g for g in goals if g not in mapped], extra=[g for g in mapped if g not in goals],
                                 mapping=placement))
    return dict(id=case["id"], arm=case["arm"], match=case["match"], status=outcome,
                goals={goal: {key: value for key, value in row.items() if key != "proof_time"}
                       for goal, row in goals.items()},
                decision_trace=trace, route_mapping=variants, forbidden_effects=forbidden,
                effect_audit=effect_audit["id"] if effect_audit else None,
                attempts_audit=attempts_audit["id"] if attempts_audit else None,
                elapsed_seconds=((verified_end - started).total_seconds() if outcome == "success" else None),
                censored_elapsed_seconds=((cutoff - started).total_seconds()
                                          if started and outcome in ("partial", "unresolved") else None),
                evidence=[event["id"] for event, _, _ in following],
                diagnostics=[dict(id=event["id"], category=event["category"], phase=event["phase"],
                                  recurrence_of=event.get("recurrence_of") if _id(event.get("recurrence_of")) else None)
                             for event, _, _ in following if event["kind"] == "diagnostic"
                             and _id(event.get("category")) and _id(event.get("phase"))],
                repeatability=[event["id"] for event, _, _ in following if event["kind"] == "repeatability"
                               and _independent(event) and event.get("status") in ("MATCH", "DIFFERS")])


def _amount(value):
    return (type(value) is dict and value.keys() == {"value", "unit", "basis", "status"}
            and _number(value["value"]) and _id(value["unit"]) and _id(value["basis"])
            and value["status"] in ("measured", "estimated"))


def _producers(events, cases, matched):
    events_by_id, conflict = {}, set()
    for event, _, _ in events:
        if event["kind"] != "producer":
            continue
        key = event.get("attempt")
        links = event.get("consumers")
        require(_id(key) and type(links) is list and links and type(event.get("metrics")) is dict
                and event["metrics"].keys() <= METRICS and all(map(_amount, event["metrics"].values())),
                "invalid producer accounting receipt")
        require(all(type(row) is dict and _id(row.get("case")) and row["case"] in cases
                    and _id(row.get("goal")) and cases[row["case"]]["goals"].get(row["goal"]) == row.get("goal_revision")
                    and _id(row.get("consumer")) for row in links), "producer consumer has a different original goal revision")
        require(event.get("allocations") is None or
                type(event["allocations"]) is dict and event["allocations"].keys() <= METRICS
                and all(type(split) is dict and split.keys() <= set(ARMS) and all(map(_number, split.values()))
                        for split in event["allocations"].values()), "invalid producer allocation")
        projected = {name: event[name] for name in ("status", "agent", "caller", "model", "tool", "stage", "activity")
                     if _id(event.get(name))}
        metrics = {name: dict(value, status=value["status"] if _observed(event) else "estimated")
                   for name, value in event["metrics"].items()}
        projected.update(metrics=metrics, allocations=event.get("allocations"), source=event["source"])
        receipt = events_by_id.get(key)
        if receipt is not None and receipt["reported"] != projected:
            conflict.add(key)
        elif receipt is None:
            events_by_id[key] = dict(reported=projected, receipts=[], links=set())
        receipt = events_by_id[key]
        receipt["receipts"].append(event["id"])
        receipt["links"].update((row["case"], row["goal"], row["goal_revision"], row["consumer"]) for row in links)
    result = []
    for key, row in sorted(events_by_id.items()):
        links = sorted(row["links"])
        if key not in conflict and any(case in matched for case, _, _, _ in links):
            result.append(dict(attempt=key, receipts=row["receipts"], **row["reported"],
                               consumers=[dict(case=case, goal=goal, goal_revision=revision, consumer=consumer)
                                          for case, goal, revision, consumer in links]))
    return result, sorted(conflict)


def _metric(rows, name, cases, matched, arm=None):
    values = []
    missing = 0
    non_additive = False
    for row in rows:
        consumer_cases = {link["case"] for link in row["consumers"]}
        attributed = {cases[case]["arm"] for case in consumer_cases}
        if arm is not None and arm not in attributed:
            continue
        field = row["metrics"].get(name)
        if field is None:
            missing += 1
            continue
        amount = field["value"]
        if arm is not None and any(case not in matched for case in consumer_cases):
            non_additive = True
            missing += 1
            continue
        if arm is not None and len(attributed) > 1:
            allocations = row.get("allocations") or {}
            split = allocations.get(name) if type(allocations) is dict else None
            if (type(split) is not dict or set(split) != attributed or not all(map(_number, split.values()))
                    or sum(Decimal(str(value)) for value in split.values()) != Decimal(str(amount))):
                non_additive = True
                missing += 1
                continue
            amount = split[arm]
        values.append((field["unit"], field["basis"], field["status"], amount))
    bases = defaultdict(list)
    for unit, basis, status, amount in values:
        bases[(unit, basis, status)].append(amount)
    totals = [dict(unit=unit, basis=basis, status=status,
                   amount=(max(amounts) if name == "peak_memory_bytes" else sum(amounts)))
              for (unit, basis, status), amounts in sorted(bases.items())]
    return dict(known=totals, omitted=missing, overlap_non_additive=non_additive,
                coverage="incomplete" if missing or not totals else "observed")


def _arm(cases, results, producers, matched, arm, conflicts, ledger_available):
    selected = [row for row in results if row["arm"] == arm]
    good = [row for row in selected if row["status"] == "success"]
    eligible = [row for row in selected if row["status"] != "ineligible"]
    counts = dict(Counter(row["status"] for row in selected))
    audits = bool(eligible) and all(row["attempts_audit"] for row in eligible) and not conflicts and ledger_available
    metrics = {name: _metric(producers, name, cases, matched, arm) for name in sorted(METRICS)}
    ratios = {}
    for name in COSTS:
        metric = metrics[name]
        known, = metric["known"] if len(metric["known"]) == 1 else [None]
        ratios[name] = (dict(amount=known["amount"] / len(good), unit=known["unit"], basis=known["basis"])
                        if audits and good and known and known["status"] == "measured"
                        and metric["coverage"] == "observed" else None)
    if audits and not any(cases[link["case"]]["arm"] == arm for row in producers for link in row["consumers"]):
        for value in metrics.values():
            value["coverage"] = "observed_no_attempt"
    return dict(cases=counts, eligible=len(eligible), verified=len(good),
                original_goals=dict(required=sum(len(row["goals"]) for row in eligible),
                                    covered=sum(goal["status"] == "PASS" for row in eligible for goal in row["goals"].values())),
                decisions=dict(required=sum(len(row["decision_trace"]) for row in eligible),
                               traced=sum(bool(links) for row in eligible for links in row["decision_trace"].values())),
                elapsed_seconds=(median(row["elapsed_seconds"] for row in good) if good else None),
                unresolved_elapsed_seconds=[row["censored_elapsed_seconds"] for row in eligible
                                            if row["censored_elapsed_seconds"] is not None],
                metrics=metrics, per_verified=ratios, attempts_coverage="complete" if audits else "unknown")


def _comparison(arms, tolerances, complete, evidence):
    a, b = (arms[key] for key in ARMS)
    before, after = a["per_verified"]["full_cost"], b["per_verified"]["full_cost"]
    price = (before and after and (before["unit"], before["basis"]) == (after["unit"], after["basis"]))
    rows = {
        "verified_tasks": (a["verified"], b["verified"], b["verified"] - a["verified"] if complete else None),
        "elapsed_seconds": (a["elapsed_seconds"], b["elapsed_seconds"], None),
        "full_cost": (before, after, after["amount"] - before["amount"] if price and complete else None),
    }
    if complete and a["verified"] == b["verified"] == a["eligible"] and a["elapsed_seconds"] is not None:
        rows["elapsed_seconds"] = (a["elapsed_seconds"], b["elapsed_seconds"], b["elapsed_seconds"] - a["elapsed_seconds"])
    return {name: dict(before=left, after=right, change=change, tolerance=tolerances[name],
                       evidence=evidence, assessment=("unknown" if change is None else "within_tolerance"
                                   if abs(change) <= tolerances[name] else "difference_observed"))
            for name, (left, right, change) in rows.items()}


def evaluate(cohort, events, *, evidence_digest=None):
    """Keep immutable denominators, late evidence and one charge per producer."""
    cases, matched, windows, declared, cutoff = _population(cohort)
    early, late, event_conflicts = _events(events, cutoff)
    by_case = defaultdict(list)
    for event, when, captured in early:
        if event["kind"] == "producer":
            continue
        case = cases.get(event["case"]) if _id(event.get("case")) else None
        if case and captured >= declared and event.get("case_revision") == case["revision"]:
            by_case[case["id"]].append((event, when, captured))
    producers, producer_conflicts = _producers([row for row in early if row[1] >= declared], cases, matched)
    results = [_case_result(case, by_case[key], windows[case["arm"]], cutoff, key in matched)
               for key, case in cases.items()]
    conflicts = event_conflicts + producer_conflicts
    arms = {arm: _arm(cases, results, producers, matched, arm, conflicts, evidence_digest is not None) for arm in ARMS}
    complete = bool(matched and evidence_digest and not conflicts and all(row["status"] in ("success", "failure")
                    for row in results if row["id"] in matched))
    evidence_ids = {ident for result in results for ident in result["evidence"]}
    evidence_ids.update(ident for producer in producers for ident in producer["receipts"])
    return dict(id=cohort["id"], cutoff=cohort["cutoff"], windows=cohort["arms"],
                tolerance_source=cohort["tolerance_source"], matched_tasks=len(matched), cases=results, arms=arms,
                producer_attempts=producers, producer_count=len(producers),
                producer_totals={name: _metric(producers, name, cases, matched) for name in sorted(METRICS)},
                evidence_digest=evidence_digest, conflicts=conflicts,
                evidence_index={event["id"]: dict(kind=event["kind"], proof=event["proof"], source=event["source"])
                                for event, _, _ in early
                                if event["id"] in evidence_ids},
                late_evidence=[dict(id=row["id"], kind=row["kind"], case=row.get("case") if _id(row.get("case")) else None, source=row["source"],
                                   recorded_at=row["recorded_at"]) for row, _, _ in late],
                comparison=_comparison(arms, cohort["tolerances"], complete, evidence_digest),
                comparable_complete=complete, measured_benefit="unestablished", owner_acceptance="UNRECORDED")


def report(store, name, pin):
    cohort, events, observed = _read(store, name, pin)
    return dict(evaluate(cohort, events, evidence_digest=observed), cohort_digest=pin)
