"""Reconcile a declared comparison against independently attributed owner receipts."""

from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
import hashlib
import json
import math
import re
from statistics import median

from . import project_graph
from .state import digest, require, unique_object

ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:@-]{0,199}")
DIMENSIONS = {"task", "scope", "quality", "model", "tools", "maturity", "evidence", "resources"}
METRICS = {"managed_charge", "full_cost", "input_tokens", "cached_tokens", "output_tokens",
           "network_calls", "cpu_seconds", "peak_memory_bytes", "storage_bytes", "encoded_input_bytes", "encoded_output_bytes",
           "disk_read_bytes", "disk_write_bytes",
           "startup_seconds", "installation_seconds", "monitoring_seconds", "intervention_seconds"}
COSTS = ("managed_charge", "full_cost")
WIRE = ("prompt_wire_bytes", "response_wire_bytes")
METRICS.update(WIRE)
REVIEW_KINDS = {"goal", "effect_audit", "attempts_audit", "repeatability"}
ARMS = ("before", "after")
KINDS = {"instruction", "goal", "decision", "effect", "effect_audit", "attempts_audit",
         "producer", "route", "diagnostic", "repeatability"}


def _id(value):
    return type(value) is str and ID.fullmatch(value) is not None


def _ids(values):
    return type(values) is list and all(map(_id, values)) and len(set(values)) == len(values)


def _time(value):
    try:
        result = datetime.fromisoformat(value) if type(value) is str else None
    except ValueError:
        result = None
    require(result is not None and result.tzinfo is not None, "measurement time needs an ISO timestamp with offset")
    return result


def _number(value):
    return type(value) is int and value >= 0 or type(value) is float and math.isfinite(value) and value >= 0


def _interval(start, stop):
    return (start, stop) if _number(start) and _number(stop) and start <= stop else None


def stage_measurements(stages, *, runner=None, terminal_dispatch_ms=None, reservation=None):
    """Interpret recorded clock, memory and byte fields at their actual measurement boundaries."""
    def complete_sum(rows, key):
        values = [row.get(key) for row in rows]
        if values and all(map(_number, values)):
            total = sum(values)
            if _number(total):
                return total
        return None

    def elapsed(row):
        bounds = _interval(row.get("started_at"), row.get("finished_at")) if row else None
        return bounds[1] - bounds[0] if bounds else None

    intervals = [_interval(row.get("started_at"), row.get("finished_at")) if row.get("clock") == "unix" else None
                 for row in stages]
    merged = []
    if intervals and all(intervals):
        for start, end in sorted(intervals):
            if merged and start <= merged[-1][1]:
                merged[-1] = merged[-1][0], max(end, merged[-1][1])
            else:
                merged.append((start, end))
    peaks = [row.get("peak_kib") for row in stages]
    encoded = [row for row in stages if row.get("counter_source") != "event_cursor" and (
        row.get("record_schema") == 2 or "encoded_input_bytes" in row)]
    captured = [row for row in stages if row.get("counter_source") == "event_cursor"]
    return dict(stage_monotonic_sum_seconds=complete_sum(stages, "seconds"),
                stage_unix_union_seconds=sum(end - start for start, end in merged) if merged else None,
                stage_cpu_sum_seconds=complete_sum(stages, "cpu_seconds"), runner_unix_seconds=elapsed(runner),
                terminal_dispatch_milliseconds=terminal_dispatch_ms if _number(terminal_dispatch_ms) else None,
                reservation_runner_to_completion_seconds=elapsed(reservation),
                encoded_input_bytes=complete_sum(encoded, "bytes_read"),
                encoded_output_bytes=complete_sum(encoded, "bytes_written"),
                encoded_stages=len(encoded), event_cursor_stages=len(captured),
                event_log_bytes_examined=complete_sum(captured, "bytes_read"),
                process_or_child_peak_kib=max(peaks) if peaks and all(map(_number, peaks)) else None,
                host_peak_memory_bytes=None, disk_read_bytes=None, disk_write_bytes=None)


def _pin(value):
    return (type(value) is dict and value.keys() == {"owner", "id", "revision", "digest"}
            and all(_id(value[key]) for key in ("owner", "id", "revision"))
            and type(value["digest"]) is str and project_graph.HEX.fullmatch(value["digest"]) is not None)


def _observed(event):
    return event.get("proof") == "observed" and event.get("source_verified", True)


def _independent(event):
    return (_observed(event) and _id(event.get("reviewer")) and _id(event.get("operator"))
            and event["reviewer"] != event["operator"] and event.get("review_authorized", True))


def _project(record, store):
    return record.get("project") == store.key and record.get("actor") == store.actor and record.get("session") == store.session


def _read(store, name, pin):
    require(_id(name) and type(pin) is str and project_graph.HEX.fullmatch(pin), "comparison requires cohort ID and SHA-256")
    directory = store.base / "workflow-cohorts"
    project_graph._direct_directory(store.base)
    project_graph._direct_directory(directory)
    with project_graph.file(directory / (name + ".cohort.json")) as stream:
        raw = stream.read()
    require(digest(raw) == pin, "declared comparison digest changed")
    cohort = json.loads(raw, object_pairs_hook=unique_object)
    require(type(cohort) is dict and _project(cohort, store) and cohort.get("id") == name, "comparison belongs to another caller")
    try:
        with project_graph.file(directory / (name + ".observations.json")) as stream:
            raw = stream.read()
    except FileNotFoundError:
        return cohort, [], None
    ledger = json.loads(raw, object_pairs_hook=unique_object)
    require(type(ledger) is dict and _project(ledger, store) and ledger.get("version") == cohort.get("version")
            and ledger.get("cohort_digest") == pin, "comparison observations have a different scope or declaration")
    return cohort, ledger.get("events"), digest(raw)


def _population(cohort):
    require(type(cohort.get("version")) is int and cohort["version"] in {1, 2} and _id(cohort.get("id")),
            "unsupported comparison declaration")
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
    require(type(tolerances) is dict and {"verified_tasks", "elapsed_seconds", "full_cost"} <= tolerances.keys()
            and tolerances.keys() <= {"verified_tasks", "elapsed_seconds", "full_cost", *WIRE}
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
                and type(dimensions) is dict
                and dimensions.keys() == (DIMENSIONS | {"environment"} if cohort["version"] == 2 else DIMENSIONS)
                and all(map(_id, dimensions.values())),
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


def _verification_policy(cohort, cases, windows):
    authority = cohort.get("proof_policy")
    require(type(authority) is dict and authority.keys() == {"owners", "reviewers"}
            and _ids(authority["owners"]) and authority["owners"] and type(authority["reviewers"]) is dict,
            "a verified comparison needs a pinned source and reviewer scope")
    for name, row in authority["reviewers"].items():
        require(_id(name) and type(row) is dict and row.keys() == {"cases", "kinds"}
                and _ids(row["cases"]) and set(row["cases"]) <= cases.keys()
                and _ids(row["kinds"]) and set(row["kinds"]) <= REVIEW_KINDS,
                "invalid independent reviewer scope")
    horizons = cohort.get("charge_horizon")
    require(type(horizons) is dict and set(horizons) == set(ARMS), "producer census needs a charge horizon for both arms")
    horizon = {arm: _time(value) for arm, value in horizons.items()}
    require(all(horizon[arm] >= windows[arm][1] for arm in ARMS),
            "charge horizon cannot precede the end of its exposure window")
    return authority, horizon


def _declaration_reader(store, name):
    root = store.base / "workflow-cohorts" / (name + ".proofs")

    def read(pin, expected):
        try:
            folder = project_graph._direct_directory(root / pin["owner"])
            with project_graph.file(folder / (pin["id"] + "." + pin["revision"] + ".declaration.json")) as stream:
                raw = stream.read()
            if digest(raw) != pin["digest"]:
                return False
            proof = json.loads(raw, object_pairs_hook=unique_object)
            return (_project(proof, store) and proof.get("version") == 1
                    and all(proof.get(key) == pin[key] for key in ("owner", "id", "revision"))
                    and proof.get("declaration") == expected)
        except (OSError, ValueError, TypeError, AttributeError):
            return False

    return read


def _archive_reader(store, name, cohort_pin):
    root = store.base / "workflow-cohorts" / (name + ".proofs")

    def read(event):
        pin = event["source"]
        try:
            folder = project_graph._direct_directory(root / pin["owner"])
            with project_graph.file(folder / (pin["id"] + "." + pin["revision"] + ".json")) as stream:
                raw = stream.read()
            if digest(raw) != pin["digest"]:
                return False
            proof = json.loads(raw, object_pairs_hook=unique_object)
            expected = {key: value for key, value in event.items() if key != "source"}
            if (not _project(proof, store) or proof.get("version") != 1 or proof.get("cohort_digest") != cohort_pin
                    or any(proof.get(key) != pin[key] for key in ("owner", "id", "revision"))
                    or proof.get("observation") != expected):
                return False
            artifact = proof.get("artifact")
            if type(artifact) is not dict or artifact.keys() != {"name", "digest"} or not _id(artifact["name"]):
                return False
            with project_graph.file(folder / (artifact["name"] + ".artifact")) as stream:
                return hashlib.file_digest(stream, "sha256").hexdigest() == artifact["digest"]
        except (OSError, ValueError, TypeError, AttributeError):
            return False

    return read


def _deduplicate(items):
    groups = defaultdict(list)
    for item in items:
        event = item[0]
        key = event["id"], event.get("receipt_revision")
        if item not in groups[key]:
            groups[key].append(item)
    unique = [rows[0] for rows in groups.values() if len(rows) == 1]
    conflicts = [key for key, rows in groups.items() if len(rows) > 1]
    return unique, conflicts


def _event_times(event, recorded, *, strict):
    require(_id(event.get("id")) and type(event.get("kind")) is str and event["kind"] in KINDS
            and _pin(event.get("source")) and event.get("proof") in ("observed", "reported", "estimated")
            and not (event.keys() & {"source_verified", "review_authorized"}),
            "comparison event has no typed evidence identity")
    occurrence = _time(event.get("occurred_at"))
    require(occurrence <= recorded, "comparison receipt predates the observation")
    available = recorded
    if strict:
        require(_id(event.get("receipt_revision")), "comparison receipt needs an exact revision")
        available = _time(event.get("proof_available_at"))
        require(available >= occurrence, "comparison proof predates the observation")
        if event.get("consumer_received_at") is not None:
            require(_id(event.get("consumer_receipt"))
                    and _time(event["consumer_received_at"]) >= max(available, recorded),
                    "consumer receipt predates its proof or recording")
        if event["kind"] == "producer":
            _producer_accounting(event)
    return occurrence, available


def _outside_cutoff(event, recorded, cutoff):
    if recorded > cutoff:
        return True
    try:
        return _time(event.get("proof_available_at")) > cutoff
    except ValueError:
        return False


def _events(events, cutoff, *, strict=False):
    require(type(events) is list, "comparison needs observed event records")
    early, late, malformed_late = [], [], {}
    for event in events:
        require(type(event) is dict, "comparison event has no typed evidence identity")
        recorded = _time(event.get("recorded_at"))
        try:
            occurrence, available = _event_times(event, recorded, strict=strict)
        except ValueError as exc:
            if not strict or not _outside_cutoff(event, recorded, cutoff):
                raise
            malformed_late[digest(event)] = event, str(exc)
            continue
        (late if max(recorded, available) > cutoff else early).append((event, occurrence, recorded))
    accepted, conflicts = _deduplicate(early)
    return accepted, conflicts, list({digest(row[0]): row for row in late}.values()), malformed_late


def _goals(case, items, *, strict=False):
    received = defaultdict(list)
    for event, when, _ in items:
        goal = event.get("goal")
        if (event["kind"] == "goal" and _id(goal) and case["goals"].get(goal) == event.get("goal_revision")
                and event.get("result") in ("PASS", "FAIL") and _independent(event)):
            time = _time(event["proof_available_at"]) if strict else when
            received[goal].append((event, time))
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


def _case_result(case, items, window, cutoff, eligible, *, strict=False):
    start_events = [when for event, when, _ in items if event["kind"] == "instruction" and _observed(event)
                    and window[0] <= when <= window[1]]
    started = min(start_events) if start_events else None
    following = [row for row in items if started is not None and row[1] >= started]
    goals = _goals(case, following, strict=strict)
    forbidden = [event["id"] for event, _, _ in following if event["kind"] == "effect" and _observed(event)
                 and event.get("effect") in case["forbidden_effects"] and event.get("status") == "OCCURRED"]
    effect_audit, effect_end = _covered_audit(following, "effect_audit", case["forbidden_effects"])
    attempts_audit, _ = _covered_audit(following, "attempts_audit")
    if strict and effect_audit:
        effect_end = max(effect_end, _time(effect_audit["proof_available_at"]))
    statuses = {row["status"] for row in goals.values()}
    proofs = [row["proof_time"] for row in goals.values() if row["proof_time"] is not None]
    audited = not case["forbidden_effects"] or effect_end is not None and all(effect_end >= when for when in proofs)
    if strict and case["forbidden_effects"] and audited:
        audited = _covers_effect_window(effect_audit, started, proofs)
    gaps = [event["id"] for event, _, _ in following if strict and event["kind"] in {"effect", "effect_audit"}
            and not _observed(event)]
    success = statuses == {"PASS"} and audited and not forbidden and not gaps
    outcome = ("ineligible" if not eligible else "failure" if forbidden or "FAIL" in statuses
               else "success" if success else "partial" if "PASS" in statuses else "unresolved")
    verified_end = max(proofs + ([effect_end] if effect_end else [])) if success else None
    eligible_ids = {row["id"] for row, _, _ in following if _observed(row)}
    trace = {decision: [event["id"] for event, _, _ in following if event["kind"] == "decision"
                        and event.get("decision") == decision and _observed(event)
                        and (not strict or isinstance(event.get("reason"), str) and event["reason"].strip()
                             and _ids(event.get("decision_evidence")) and event["decision_evidence"]
                             and set(event["decision_evidence"]) <= eligible_ids - {event["id"]})]
             for decision in case["decisions"]}
    decision_ids = {ident for refs in trace.values() for ident in refs}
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
            if strict:
                placement = _route_links(event, goals, following)
                retained = {original for item in placement if item["status"] == "PASS"
                            for original in item["original_goals"]}
            else:
                retained = set(mapped)
            variants.append(dict(id=event["projection"], original_goals=[g for g in goals if g in retained],
                                 missed=[g for g in goals if g not in retained], extra=[g for g in mapped if g not in goals],
                                 mapping=placement))
    return dict(id=case["id"], arm=case["arm"], match=case["match"], status=outcome,
                goals={goal: {key: value for key, value in row.items() if key != "proof_time"}
                       for goal, row in goals.items()},
                decision_trace=trace, route_mapping=variants, forbidden_effects=forbidden,
                **({"decision_reasons": {event["id"]: dict(reason=event["reason"], evidence=event["decision_evidence"])
                    for event, _, _ in following if event["id"] in decision_ids}}
                   if strict else {}),
                effect_audit=effect_audit["id"] if effect_audit and audited else None,
                **({"proof_gaps": gaps, "forbidden_effect_coverage": "COMPLETE" if audited and not gaps else "UNKNOWN"}
                   if strict else {}),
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
                               and _independent(event) and event.get("status") in ("MATCH", "DIFFERS")],
                repeatability_differences=[event["id"] for event, _, _ in following if event["kind"] == "repeatability"
                                           and _independent(event) and event.get("status") == "DIFFERS"])


def _covers_effect_window(audit, started, proofs):
    try:
        begin, end = _time(audit.get("coverage_start")), _time(audit.get("coverage_end"))
        return begin <= started <= end <= _time(audit["occurred_at"]) and all(end >= time for time in proofs)
    except (TypeError, ValueError):
        return False


def _route_links(route, goals, items):
    groups = defaultdict(set)
    proofs = {event["id"]: event for event, _, _ in items if event["kind"] == "goal" and _independent(event)}
    links = []
    for row in route.get("mapping", ()):
        if (type(row) is not dict or not _id(row.get("projected_goal")) or not _ids(row.get("original_goals"))
                or row.get("relation") not in {"same", "split", "combined", "superseded", "extra"}):
            continue
        ident, originals, relation = row["projected_goal"], row["original_goals"], row["relation"]
        evidence = row.get("evidence", [])
        accepted = {proof["goal"] for ref in evidence if (proof := proofs.get(ref))
                    and proof.get("goal") in goals and proof.get("projection") == route["projection"]
                    and _ids(proof.get("projected_goals")) and ident in proof["projected_goals"]} if _ids(evidence) else set()
        size = len(originals) >= 2 if relation == "combined" else len(originals) == 1 if relation in {"same", "split"} else False
        status = "PASS" if size and set(originals) <= accepted else "UNKNOWN"
        if relation == "split" and status == "PASS":
            groups[originals[0]].add(ident)
        links.append(dict(projected_goal=ident, original_goals=[key for key in originals if key in goals],
                          relation=relation, evidence=evidence if _ids(evidence) else [], status=status))
    for link in links:
        if link["relation"] == "split" and link["status"] == "PASS" and len(groups[link["original_goals"][0]]) < 2:
            link["status"] = "UNKNOWN"
    return links


def _amount(value):
    return (type(value) is dict and value.keys() == {"value", "unit", "basis", "status"}
            and _number(value["value"]) and _id(value["unit"]) and _id(value["basis"])
            and value["status"] in ("measured", "estimated"))


def _producer_accounting(event):
    links = event.get("consumers")
    require(_id(event.get("attempt")) and type(links) is list and links and type(event.get("metrics")) is dict
            and event["metrics"].keys() <= METRICS and all(map(_amount, event["metrics"].values())),
            "invalid producer accounting receipt")
    require(event.get("allocations") is None or
            type(event["allocations"]) is dict and event["allocations"].keys() <= METRICS
            and all(type(split) is dict and split.keys() <= set(ARMS) and all(map(_number, split.values()))
                    for split in event["allocations"].values()), "invalid producer allocation")


def _consumer_goal(link, cases):
    return (type(link) is dict and _id(link.get("case")) and link["case"] in cases
            and _id(link.get("goal")) and link["goal"] in cases[link["case"]]["goals"]
            and cases[link["case"]]["goals"][link["goal"]] == link.get("goal_revision")
            and _id(link.get("consumer")))


def _consumer_cases(event, matched):
    links = event.get("consumers")
    if type(links) is not list:
        return set()
    return {link["case"] for link in links
            if type(link) is dict and _id(link.get("case")) and link["case"] in matched}


def _producers(events, cases, matched, uncertain_attempts):
    events_by_id, conflict = {}, set()
    for event, _, _ in events:
        if event["kind"] != "producer":
            continue
        _producer_accounting(event)
        key, links = event["attempt"], event["consumers"]
        require(all(_consumer_goal(row, cases) for row in links), "producer consumer has a different original goal revision")
        projected = {name: event[name] for name in ("status", "agent", "caller", "model", "tool", "stage", "activity")
                     if _id(event.get(name))}
        metrics = {name: dict(value, status=value["status"] if _observed(event)
                                   else "reported" if event["proof"] == "reported" else "estimated")
                   for name, value in event["metrics"].items()}
        projected.update(metrics=metrics, allocations=event.get("allocations"), source_owner=event["source"]["owner"])
        receipt = events_by_id.get(key)
        if receipt is not None and receipt["reported"] != projected:
            conflict.add(key)
        elif receipt is None:
            events_by_id[key] = dict(reported=projected, receipts=[], sources=[], links=set())
        receipt = events_by_id[key]
        if event["id"] not in receipt["receipts"]:
            receipt["receipts"].append(event["id"])
        if event["source"] not in receipt["sources"]:
            receipt["sources"].append(event["source"])
        receipt["links"].update((row["case"], row["goal"], row["goal_revision"], row["consumer"]) for row in links)
    result = []
    for key, row in sorted(events_by_id.items()):
        links = sorted(row["links"])
        if key not in conflict and any(case in matched for case, _, _, _ in links):
            result.append(dict(attempt=key, receipts=row["receipts"], source=row["sources"][0],
                               source_receipts=row["sources"], **row["reported"],
                               **({"attribution_incomplete": True} if key in uncertain_attempts else {}),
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
        if arm is not None and (row.get("attribution_incomplete") or any(case not in matched for case in consumer_cases)):
            non_additive = True
            missing += 1
            continue
        if arm is not None and len(attributed) > 1 and name == "peak_memory_bytes":
            non_additive = True
        elif arm is not None and len(attributed) > 1:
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
    totals = []
    for (unit, basis, status), amounts in sorted(bases.items()):
        amount = max(amounts) if name == "peak_memory_bytes" else sum(amounts)
        if _number(amount):
            totals.append(dict(unit=unit, basis=basis, status=status, amount=amount))
        else:
            missing += len(amounts)
    return dict(known=totals, omitted=missing, overlap_non_additive=non_additive,
                coverage="incomplete" if missing or not totals else "observed")


def _arm(cases, results, producers, matched, arm, conflicts, ledger_available, *, census=None):
    selected = [row for row in results if row["arm"] == arm]
    good = [row for row in selected if row["status"] == "success"]
    eligible = [row for row in selected if row["status"] != "ineligible"]
    counts = dict(Counter(row["status"] for row in selected))
    audited = (all(census.get(row["id"]) for row in eligible) if census is not None
               else all(row["attempts_audit"] for row in eligible))
    audits = bool(eligible) and audited and not conflicts and ledger_available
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
                repeatability=dict(required=len(good), observed=sum(bool(row["repeatability"]) for row in good),
                                   differences=sum(bool(row["repeatability_differences"]) for row in good)),
                elapsed_seconds=(median(row["elapsed_seconds"] for row in good) if good else None),
                unresolved_elapsed_seconds=[row["censored_elapsed_seconds"] for row in eligible
                                            if row["censored_elapsed_seconds"] is not None],
                unresolved_elapsed_missing=sum(row["status"] in {"partial", "unresolved"}
                                               and row["censored_elapsed_seconds"] is None for row in eligible),
                metrics=metrics, per_verified=ratios, attempts_coverage="complete" if audits else "unknown",
                **({"attempt_census": {row["id"]: census.get(row["id"]) for row in eligible}}
                   if census is not None else {}))


def _comparison(arms, tolerances, complete, cutoff_evidence, cost_evidence):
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
    for name in WIRE:
        left, right = (arm["metrics"][name] for arm in (a, b))
        first = left["known"][0] if len(left["known"]) == 1 else None
        second = right["known"][0] if len(right["known"]) == 1 else None
        measured = (first and second and first["unit"] == second["unit"] == "bytes"
                    and first["basis"] == second["basis"] and first["status"] == second["status"] == "measured")
        covered = (a["attempts_coverage"] == b["attempts_coverage"] == "complete"
                   and left["coverage"] == right["coverage"] == "observed")
        rows[name] = (left["known"], right["known"],
                      second["amount"] - first["amount"] if complete and measured and covered else None)
    comparison = {}
    for name, (left, right, change) in rows.items():
        tolerance = tolerances.get(name)
        denominator = ("verified correct solutions" if name in {"full_cost", "elapsed_seconds"}
                       else "eligible tasks" if name == "verified_tasks" else "audited producer attempts")
        comparison[name] = dict(before=left, after=right, change=change, tolerance=tolerance, denominator=denominator,
                                evidence=cost_evidence if name in {"full_cost", *WIRE} else cutoff_evidence,
                                assessment=("unknown" if change is None or tolerance is None else "within_tolerance"
                                            if abs(change) <= tolerance else "difference_observed"))
    return comparison


def _qualify(event, authority, read_proof):
    owner = event["source"]["owner"]
    verified = bool(event["proof"] == "observed" and owner in authority["owners"]
                    and read_proof is not None and read_proof(event))
    reviewer = authority["reviewers"].get(event.get("reviewer")) if _id(event.get("reviewer")) else None
    independent = bool(reviewer and owner == event["reviewer"] and event["kind"] in reviewer["kinds"]
                       and event.get("case") in reviewer["cases"] and _id(event.get("operator"))
                       and event["operator"] != event["reviewer"])
    return dict(event, source_verified=verified, review_authorized=independent)


def _producer_scope(event, cases, treatments, windows, horizon, occurred):
    accepted = []
    for link in event["consumers"]:
        if _consumer_goal(link, cases):
            arm = cases[link["case"]]["arm"]
            if link.get("treatment_revision") == treatments[arm] and windows[arm][0] <= occurred <= horizon[arm]:
                accepted.append(link)
    return accepted


def _census(items, cases, producers, gaps, horizon, matched):
    attempts = defaultdict(set)
    for row in producers:
        for link in row["consumers"]:
            attempts[link["case"]].add(row["attempt"])
    rows, repeated = _deduplicate(items)
    conflicted = {event.get("case") for event, _, _ in items if (event["id"], event["receipt_revision"]) in repeated}
    result = {}
    for event, when, _ in rows:
        key = event.get("case")
        if (not _id(key) or key not in matched or key in gaps or key in conflicted or event["kind"] != "attempts_audit"
                or not _independent(event) or event.get("complete") is not True
                or not _ids(event.get("covers")) or set(event["covers"]) != attempts[key]):
            continue
        until = horizon[cases[key]["arm"]]
        try:
            if _time(event.get("horizon_end")) == until and when >= until:
                result[key] = event["id"]
        except (TypeError, ValueError):
            continue
    return result


def evaluate(cohort, events, *, evidence_digest=None, read_proof=None, read_declaration=None):
    """Keep the cutoff assessment, producer attribution horizon and evidence receipt classes separate."""
    cases, matched, windows, declared, cutoff = _population(cohort)
    strict = cohort["version"] == 2
    early, event_conflicts, late, malformed_late = _events(events, cutoff, strict=strict)
    treatments = {arm: row["revision"] for arm, row in cohort["arms"].items()}
    proof_gaps, declaration_gaps = [], set()
    tolerance_checked = False
    if strict:
        authority, horizon = _verification_policy(cohort, cases, windows)
        tolerance_checked = bool(read_declaration and read_declaration(cohort["tolerance_source"],
                                dict(kind="tolerances", tolerances=cohort["tolerances"])))
        for ident, case in cases.items():
            source = case["eligibility_source"]
            expected = dict(kind="eligibility", case={key: item for key, item in case.items() if key != "eligibility_source"})
            if not read_declaration or not read_declaration(source, expected):
                declaration_gaps.add(ident)
        early = [(_qualify(row, authority, read_proof), when, captured) for row, when, captured in early]
        late = [(_qualify(row, authority, read_proof), when, captured) for row, when, captured in late]
    else:
        early = [(dict(event, proof="reported"), when, captured) for event, when, captured in early]
    by_case, census_rows, producer_rows, attribution_gaps = defaultdict(list), [], [], set()
    for event, when, captured in early:
        if event["kind"] == "producer":
            continue
        case = cases.get(event["case"]) if _id(event.get("case")) else None
        if case and captured >= declared and event.get("case_revision") == case["revision"]:
            if strict:
                reason = ("wrong-treatment" if event.get("treatment_revision") != treatments[case["arm"]] else
                          "unavailable-original-declaration" if case["id"] in declaration_gaps else
                          "unverified-source" if not _observed(event) else
                          "unverified-reviewer" if event["kind"] in REVIEW_KINDS and not _independent(event) else None)
                if reason:
                    proof_gaps.append(dict(id=event["id"], revision=event["receipt_revision"], reason=reason,
                                           case=case["id"], kind=event["kind"]))
                if reason in {"wrong-treatment", "unavailable-original-declaration"}:
                    continue
            by_case[case["id"]].append((event, when, captured))
    uncertain_attempts = set()
    malformed_attempts = set()
    for event, _ in malformed_late.values():
        if event.get("kind") == "producer":
            if _id(event.get("attempt")):
                malformed_attempts.add(event["attempt"])
            attribution_gaps.update(_consumer_cases(event, matched))
    for row in [*early, *late] if strict else early:
        event, when, captured = row
        if event["kind"] == "producer" and when >= declared:
            if not strict:
                producer_rows.append(row)
                continue
            accepted = _producer_scope(event, cases, treatments, windows, horizon, when) if _observed(event) else []
            if len(accepted) != len(event["consumers"]):
                attribution_gaps.update(_consumer_cases(event, matched))
                if accepted:
                    uncertain_attempts.add(event["attempt"])
            if accepted:
                producer_rows.append((dict(event, consumers=accepted), when, captured))
        elif strict and event["kind"] == "attempts_audit" and _id(event.get("case")) and event["case"] in cases:
            case = cases[event["case"]]
            if event.get("case_revision") == case["revision"] and event.get("treatment_revision") == treatments[case["arm"]]:
                census_rows.append(row)
    producers, producer_conflicts = _producers(producer_rows, cases, matched, uncertain_attempts)
    for producer in producers:
        if producer["attempt"] in malformed_attempts:
            attribution_gaps.update(_consumer_cases(producer, matched))
    census = _census(census_rows, cases, producers, attribution_gaps | declaration_gaps, horizon, matched) if strict else None
    results = [_case_result(case, by_case[key], windows[case["arm"]], cutoff, key in matched, strict=strict)
               for key, case in cases.items()]
    conflicts = sorted({key for key, _ in event_conflicts} | set(producer_conflicts))
    scope_conflicts = defaultdict(set)
    for event in events:
        direct = (event.get("id"), event.get("receipt_revision")) in event_conflicts
        producer = event.get("attempt") in producer_conflicts
        if direct or producer:
            consumers = event.get("consumers")
            linked = [link["case"] for link in consumers if type(link) is dict and _id(link.get("case"))] if (
                type(consumers) is list) else []
            for key in [event.get("case"), *linked]:
                if _id(key) and key in matched:
                    scope_conflicts[cases[key]["arm"]].add(event["id"])
    arms = {arm: _arm(cases, results, producers, matched, arm, scope_conflicts[arm],
                       evidence_digest is not None, census=census) for arm in ARMS}
    complete = bool(strict and matched and evidence_digest and tolerance_checked and not (declaration_gaps & matched)
                    and not event_conflicts
                    and all(row["status"] in ("success", "failure") for row in results if row["id"] in matched))
    evidence_ids = {ident for result in results for ident in result["evidence"]}
    evidence_ids.update(ident for producer in producers for ident in producer["receipts"])
    evidence_ids.update(census.values() if census is not None else ())
    timing_keys = ("occurred_at", "proof_available_at", "recorded_at", "consumer_received_at", "consumer_receipt")
    def evidence(event):
        return dict(kind=event["kind"], proof=event["proof"], source=event["source"],
                    **({key: event.get(key) for key in timing_keys} if strict else {}),
                    **({"receipt_revision": event["receipt_revision"], "source_verified": event["source_verified"],
                        "review_authorized": event["review_authorized"]} if strict else {}))
    cutoff_rows = {(event["id"], event.get("receipt_revision")): event for event, _, _ in early}
    early_keys = cutoff_rows.keys() | set(event_conflicts)
    identities = {key for key, _ in early_keys}
    def late_status(row):
        key = row["id"], row.get("receipt_revision")
        base = cutoff_rows.get(key)
        if base is None:
            return "cutoff-conflict" if key in early_keys else "new-revision" if row["id"] in identities else "new-event"
        ignored = {"recorded_at", "proof_available_at", "consumer_received_at", "consumer_receipt", "source",
                   "source_verified", "review_authorized"}
        comparison = lambda value: {key: item for key, item in value.items() if key not in ignored}
        return "duplicate" if comparison(base) == comparison(row) else "conflict"

    cutoff_evidence = digest([cohort["cutoff"], [row for row, _, _ in early], event_conflicts]) if evidence_digest else None
    cost_evidence = digest([producers, census, producer_conflicts]) if evidence_digest else None
    return dict(id=cohort["id"], cutoff=cohort["cutoff"], windows=cohort["arms"],
                tolerance_source=cohort["tolerance_source"], matched_tasks=len(matched), cases=results, arms=arms,
                producer_attempts=producers, producer_count=len(producers),
                producer_totals={name: _metric(producers, name, cases, matched) for name in sorted(METRICS)},
                evidence_digest=evidence_digest, cutoff_evidence_digest=cutoff_evidence,
                charge_evidence_digest=cost_evidence, conflicts=conflicts,
                **({"proof_schema": 2, "charge_horizon": cohort["charge_horizon"],
                    "attribution_gaps": sorted(attribution_gaps), "declaration_gaps": sorted(declaration_gaps),
                    "receipt_gaps": proof_gaps, "tolerance_source_checked": tolerance_checked}
                   if strict else {"proof_schema": "legacy-reported"}),
                evidence_index={event["id"]: evidence(event) for event, _, _ in early if event["id"] in evidence_ids},
                evidence_revisions=[dict(id=event["id"], **evidence(event)) for event, _, _ in early
                                    if event["id"] in evidence_ids],
                **({"malformed_late_receipts": [
                    dict(id=row["id"] if _id(row.get("id")) else None,
                         kind=row["kind"] if type(row.get("kind")) is str and row["kind"] in KINDS else None,
                         receipt_revision=row["receipt_revision"] if _id(row.get("receipt_revision")) else None,
                         source=row["source"] if _pin(row.get("source")) else None, recorded_at=row["recorded_at"],
                         evidence_digest=pin, classification="invalid", reason=reason)
                    for pin, (row, reason) in malformed_late.items()]} if strict else {}),
                late_evidence=[dict(id=row["id"], kind=row["kind"], case=row.get("case") if _id(row.get("case")) else None,
                                   source=row["source"], recorded_at=row["recorded_at"],
                                   **({"receipt_revision": row["receipt_revision"], "proof_available_at": row["proof_available_at"],
                                       "shares_cutoff_identity": (row["id"], row["receipt_revision"]) in early_keys,
                                       "classification": late_status(row),
                                       "source_verified": row["source_verified"]} if strict else {})) for row, _, _ in late],
                comparison=_comparison(arms, cohort["tolerances"], complete, cutoff_evidence, cost_evidence),
                comparable_complete=complete, measured_benefit="unestablished", owner_acceptance="UNRECORDED")


def report(store, name, pin):
    cohort, events, observed = _read(store, name, pin)
    return dict(evaluate(cohort, events, evidence_digest=observed, read_proof=_archive_reader(store, name, pin),
                         read_declaration=_declaration_reader(store, name)), cohort_digest=pin)
