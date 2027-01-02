"""Render DreamOn reports from saved stage observations without executing stages."""

from collections import Counter, defaultdict
from html import escape
import json
import math
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

try:
    from . import goal_comparison
    from .dreamon_analysis import NEXT_OPERATIONS, OBSERVATION_CONSTRAINTS, REMEDY_SCOPE
    from .wave_metrics import observed, union_seconds, reliability
except ImportError:  # Callers that put kb on sys.path use top-level modules.
    import goal_comparison
    from dreamon_analysis import NEXT_OPERATIONS, OBSERVATION_CONSTRAINTS, REMEDY_SCOPE
    from wave_metrics import observed, union_seconds, reliability


RESULTS = Path("tmp/architecture-results")
REPORTS = RESULTS / "dreamon"
FILENAME_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z")
COUNT_FIELDS = (
    "inputs", "outputs", "received", "examined", "unique", "duplicates", "excluded",
    "pending", "diagnostics", "calls", "retries", "input_tokens", "output_tokens",
    "cached_tokens", "bytes_read", "bytes_written", "bytes_retained", "bytes_transferred",
    "peak_kib", "remaining", "occurrences", "response_bytes", "route_ms",
)
TIME_FIELDS = ("seconds", "cpu_seconds", "wait_seconds", "repair_seconds", "monitor_seconds")
METRICS = (*TIME_FIELDS, *COUNT_FIELDS)
TEXT_FIELDS = ("action", "id", "area", "stage", "status", "revision", "output_revision", "stop",
               "trigger", "model", "model_revision", "rate_version", "charge_basis", "clock",
               "goal_id", "attempt_id", "iteration_id", "wave_id", "kind", "work", "commit", "unit",
               "measurement_status", "deployment_revision")
FAILED = {"failed", "fail", "error", "interrupted", "timeout", "aborted", "cancelled"}
LEGACY_READINESS = "proposal requires evidence or a decision"
OBSERVATION_ID = re.compile(r"observation:[0-9a-f]{64}\Z")
OBSERVATION_STAGES = ("analyse", "propose")
DISPOSITIONS = {
    "VERIFIED_REMEDY": "An applicable check supports the reported remedy.",
    "CLAIMED_REMEDY": "The source reports a remedy and lacks applicable passing proof.",
    "NO_REMEDY": "The source reports a cause and supplies no remedy.",
    "CONFLICT": "Applicable checks give conflicting results.",
    "UNRESOLVED": "The source lacks evidence or a reported cause.",
}
NEXT_FACTS = (
    *REMEDY_SCOPE, *OBSERVATION_CONSTRAINTS,
    *("remedy scope." + field for field in (*REMEDY_SCOPE, *OBSERVATION_CONSTRAINTS)),
    "resolve conflicting verification results", "resolve conflicting scope", "remedy scope agreement",
    "explain failed verification", "applicable passing verification", "check the reported cause",
    "observation evidence", "reported cause",
)
PUBLIC_EFFECT_REASONS = {
    "current Git HEAD differs from the grant",
    "current policy denies local implementation",
    "current project policy differs from the grant",
    "current settings disable automatic implementation",
    "DreamOn implementation grant expired",
    "implementation requires a current Git HEAD",
    "implementation requires the active DreamOn project lock",
    "implementation requires the project Git root",
    "incomplete proposal",
    "patch content differs from the grant",
    "proposal content differs from the grant",
    "recovered commit from the interrupted apply receipt",
    "this area has no supported correction apply procedure",
}


def _token(value):
    if type(value) is int:
        value = str(value)
    if isinstance(value, str) and len(value) <= 200 and re.fullmatch(r"[\w.:@+=/#-]+", value):
        if not value.startswith("/") and ".." not in value.split("/"):
            return value
    return None


def _number(value, *, count=False):
    if type(value) is int:
        return value if value >= 0 else None
    if not count and type(value) is float and math.isfinite(value) and value >= 0:
        return value
    return None


EFFECT_COUNTS = ("exposures", "verified_successes", "known_success_results",
                 "recurrences", "known_recurrence_results")
EFFECT_COMPARISONS = {"success_rate": "Verified success fraction", "seconds_per_exposure": "Seconds per exposure",
                      "cost_per_exposure": "Cost per exposure",
                      "cost_per_verified_success": "Cost per verified success",
                      "seconds_to_first_verified_success": "Mean time to first verified success",
                      "seconds_per_verified_success": "Effort seconds per verified success"}
EFFECT_GAPS = {"correction_revision", "baseline ordinary exposure", "later ordinary exposure",
               "verified success results", "later recurrence results", "monitoring_cost", "verification_cost",
               "repair_cost", "elapsed_seconds", "complete cost attribution", "comparable cost currency"}
UNSETTLED_STATUSES = {"CLAIMED", "SENT", "RESULT", "UNKNOWN", "RUNNING", "PREPARED", "HANDED_OFF"}


def _fraction(value):
    value = _number(value)
    return value if value is not None and value <= 1 else None


def _ordinary_effect(value):
    """Project aggregate observations without exposing exposure IDs or source details."""
    if not isinstance(value, dict):
        return None
    periods = {}
    for period in ("baseline", "later"):
        row = value.get(period)
        if isinstance(row, dict):
            periods[period] = {key: _number(row.get(key), count=True) for key in EFFECT_COUNTS}
            if isinstance(row.get("reliability"), dict):
                values = row["reliability"]
                periods[period]["reliability"] = {
                    field: (_fraction(values.get(field)) if field == "all_correct_fraction"
                            else _number(values.get(field), count=True)) for field in reliability([])}
    if not periods:
        return None
    comparisons = {}
    items = value.get("comparisons")
    if isinstance(items, dict):
        for key in EFFECT_COMPARISONS:
            pair = items.get(key)
            if not isinstance(pair, dict):
                continue
            check = _fraction if key == "success_rate" else _number
            before, after = check(pair.get("baseline")), check(pair.get("later"))
            if before is None or after is None:
                continue
            entry = dict(baseline=before, later=after)
            if key.startswith("cost_per_"):
                currency = pair.get("currency")
                if not isinstance(currency, str) or not re.fullmatch("[A-Z]{3}", currency):
                    continue
                entry["currency"] = currency
            comparisons[key] = entry
    if isinstance(items, dict) and isinstance(items.get("axes"), dict):
        assessment = items.get("assessment")
        current = (items.get("assessment_version") == goal_comparison.VERSION and isinstance(assessment, dict)
                   and assessment.get("version") == goal_comparison.VERSION
                   and assessment.get("axes") == items["axes"] and isinstance(assessment.get("metrics"), dict))
        comparisons["axes" if current else "historical_axes"] = {
            key: items["axes"].get(key) if type(items["axes"].get(key)) is bool else None
            for key in goal_comparison.AXES}
        if current:
            metrics = {}
            for key in goal_comparison.METRICS:
                source = assessment["metrics"].get(key)
                if not isinstance(source, dict):
                    continue
                unit = source.get("unit")
                change = source.get("change")
                relation, status = source.get("relation"), source.get("compliance")
                metrics[key] = dict(before=_number(source.get("before")), after=_number(source.get("after")),
                                    change=change if type(change) in (float,int) and math.isfinite(change) else None,
                                    unit=unit if isinstance(unit, str) and re.fullmatch("s|fraction|[A-Z]{3}",unit) else None,
                                    relation=relation if relation in ("UPPER","LOWER","EQUIVALENT","INCONCLUSIVE") else "UNKNOWN",
                                    compliance=status if status in ("PASS","FAIL","INCONCLUSIVE","NOT_APPLICABLE") else "UNKNOWN")
            reasons = assessment.get("reasons")
            matched = assessment.get("success_constraints")
            comparisons.update(assessment_version=goal_comparison.VERSION, metrics=metrics,
                               reasons=[r for r in goal_comparison.REASONS if isinstance(reasons,list) and r in reasons],
                               success_constraints=[k for k in ("cost","elapsed_seconds")
                                                    if isinstance(matched,list) and k in matched])
    missing, excluded = value.get("missing"), value.get("excluded")
    return dict(**periods, comparisons=comparisons, recurrence_rate=_fraction(value.get("recurrence_rate")),
                excluded_count=len(excluded) if isinstance(excluded, list) else None,
                missing=[item for item in missing if isinstance(item, str) and item in EFFECT_GAPS]
                if isinstance(missing, list) else [])


def _public_dispositions(values):
    """Expose typed observation facts. The private ledger owns payload and component text."""
    if not isinstance(values, list):
        return None
    dispositions = {}
    conflicts = set()
    for value in values:
        if not isinstance(value, dict):
            continue
        index = _number(value.get("observation_index"), count=True)
        identity = value.get("observation_id")
        if not isinstance(identity, str) or not OBSERVATION_ID.fullmatch(identity):
            identity = None
        if index is None and identity is None:
            continue
        key = identity if identity is not None else index
        code = value.get("disposition")
        next_fact = value.get("next_fact")
        code = code if isinstance(code, str) and code in DISPOSITIONS else None
        row = dict(observation_id=identity, observation_index=index, disposition=code,
                   reason=DISPOSITIONS.get(code),
                   next_fact=next_fact if isinstance(next_fact, str) and next_fact in NEXT_FACTS else None,
                   component_status="private" if value.get("component") else "unavailable",
                   authority="NONE")
        for field in ("has_source_statement", "has_reported_cause", "has_observation_evidence"):
            entry = value.get(field)
            row[field] = entry if type(entry) is bool else None
        if key in dispositions and dispositions[key] != row:
            conflicts.add(key)
        dispositions[key] = row
    for key in conflicts:
        row = dispositions[key]
        row.update(disposition="CONFLICT", has_observation_evidence=None,
                   reason="The ledger disagrees on the disposition of this observation.",
                   next_fact="resolve conflicting source records")
    return sorted(dispositions.values(), key=lambda row: (
        row["observation_index"] is None, row["observation_index"] or 0, row["observation_id"] or "",
    ))


def _selection(record):
    """Expose controlled labels only. Raw reasons can contain private material."""
    rank = record.get("ranking")
    result = {}
    if isinstance(rank, dict):
        risks = rank.get("risk")
        result["risk"] = [name for name in ("correctness", "safety", "authority", "privacy", "recovery")
                          if isinstance(risks, list) and name in risks]
        for key in ("interrupted_effect", "serious", "valid_exception"):
            if rank.get(key) is True:
                result[key] = True
        if rank.get("comparison") in ("TRADE_OFF", "CONSISTENT_ORDER", "INCOMPLETE_SCOPE", "NO_COMPARABLE_PEER"):
            result["comparison"] = rank["comparison"]
        if _number(rank.get("priority")) is not None:
            result["priority"] = rank["priority"]
    proposal = record.get("proposal")
    if isinstance(proposal, dict) and proposal.get("action") in (
            "REUSE", "REPAIR", "CONTROLLED_RESEARCH", "PROCEDURE_PROPOSAL", "NO_ACTION"):
        result["choice"] = proposal["action"]
        draft = proposal.get("draft")
        if isinstance(draft, dict) and isinstance(draft.get("recommendation"), dict):
            operation = draft["recommendation"].get("operation")
            if isinstance(operation, str) and operation in NEXT_OPERATIONS:
                result["draft_operation"] = operation
            if isinstance(draft.get("unresolved"), list):
                result["unresolved_count"] = len(draft["unresolved"])
            if isinstance(draft.get("observations"), list):
                result["draft_observations"] = len(draft["observations"])
        if proposal.get("disposition") in ("verified_remedy", "justified_no_action", "evidence_required",
                "resolve_conflict", "check_grant", "observe_cost", "review_reuse", "review_controlled_research",
                "review_procedure_proposal"):
            result["disposition"] = proposal["disposition"]
    review = record.get("follow_up")
    if isinstance(review, dict) and review.get("decision") in ("REVIEW", "KEEP_OBSERVING"):
        result["follow_up"] = review["decision"]
        total = _number(review.get("later_exposures"), count=True)
        repeated = _number(review.get("recurrences"), count=True)
        if total is not None and repeated is not None and repeated <= total:
            result.update(exposures=total, recurrences=repeated)
    return result


def _project(record):
    data = {field: _token(record.get(field)) for field in TEXT_FIELDS if field in record}
    if record.get("record_schema") == 2:
        data["record_schema"] = 2
        for field in ("primary_outputs", "ordinary_outputs"):
            data[field] = _number(record.get(field), count=True)
        data["primary_output_revision"] = _token(record.get("primary_output_revision"))
    elif record.get("stage") == "analyse" and record.get("output_revision"):
        data["output_revision_coverage"] = "historical primary records"
    delivery = record.get("delivery")
    if (isinstance(delivery, dict) and delivery.get("state") in ("dispatching", "unknown", "acknowledged")
            and isinstance(delivery.get("id"), str) and re.fullmatch("[0-9a-f]{64}", delivery["id"])):
        data["delivery"] = dict(id=delivery["id"], state=delivery["state"])
    for field in METRICS + ("charge", "started_at", "finished_at"):
        if field in record:
            data[field] = _number(record[field], count=field in COUNT_FIELDS)
    if record.get("action") in ("run", "capture", "consolidate", "analyse", "propose", "implement"):
        data["action"] = record["action"]
    if isinstance(record.get("measurement_boundaries"), dict):
        from harness.wave_measurements import stage_measurements

        supported = stage_measurements([])
        data["measurement_boundaries"] = {key: _number(record["measurement_boundaries"].get(key)) for key in supported}
    for key in ("stage_monotonic_seconds", "process_or_child_peak_kib", "encoded_input_bytes", "encoded_output_bytes",
                "event_log_bytes_examined"):
        if key in record:
            data[key] = _number(record[key])
    currency = record.get("currency")
    if isinstance(currency, str) and re.fullmatch("[A-Z]{3}", currency):
        data["currency"] = currency
    if type(record.get("storage_bytes")) is int:
        data["storage_bytes_delta"] = record["storage_bytes"]
    if isinstance(record.get("missing"), list):
        data["missing_count"] = len(record["missing"])
    elif "missing_count" in record:
        data["missing_count"] = _number(record["missing_count"], count=True)
    dispositions = _public_dispositions(record.get("observation_dispositions"))
    if dispositions:
        data["observation_dispositions"] = dispositions
    for key in ("checks_expected", "checks_passed", "operation_attempts", "capture_diagnostics"):
        if key in record:
            data[key] = _number(record[key], count=True)
    for key in ("goal_key", "check_digest"):
        if isinstance(record.get(key), str) and re.fullmatch("[a-f0-9]{64}", record[key]):
            data[key] = record[key]
    if "observed_interval_seconds" in record:
        data["observed_interval_seconds"] = _number(record["observed_interval_seconds"])
    if isinstance(record.get("assistance"), list):
        data["assistance"] = [{k: item[k] for k in ("stage", "outcome")}
            for item in record["assistance"] if type(item) is dict
            and item.get("stage") in ("investigate", "propose", "fix")
            and item.get("outcome") in ("policy_off", "code_sufficient", "owner_confirmation",
                                        "awaiting_agent", "advice_requires_check", "advice_used")]
    if "elapsed_seconds" in record:
        data["elapsed_seconds"] = _number(record["elapsed_seconds"])
    for key in ("traceable", "first_pass", "eligible", "verified", "managed_attribution_complete", "dispatch_settled"):
        if type(record.get(key)) is bool:
            data[key] = record[key]
    for key in ("requested_at", "verified_at"):
        if key in record:
            data[key] = _number(record[key])
    if isinstance(record.get("attribution_attempts"), list):
        data["attribution_attempts"] = list(dict.fromkeys(filter(None, map(_token, record["attribution_attempts"]))))
    evidence = record.get("evidence")
    if isinstance(evidence, str):
        evidence = [evidence]
    if isinstance(evidence, list):
        refs = (_token(value.get("ref") or value.get("path") or value.get("id"))
                if isinstance(value, dict) else _token(value) for value in evidence)
        data["evidence"] = list(dict.fromkeys(filter(None, refs)))
    selection = _selection(record)
    if selection:
        data["selection"] = selection
    effect = _ordinary_effect(record.get("ordinary_effect"))
    if effect is not None:
        data["ordinary_effect"] = effect
    receipt = record.get("receipt")
    if isinstance(receipt, dict):
        data["receipt"] = {key: _token(receipt.get(key)) for key in ("status", "commit") if key in receipt}
        for key in ("cause", "reason"):
            value = receipt.get(key)
            if isinstance(value, str) and value in PUBLIC_EFFECT_REASONS:
                data["receipt"][key] = value
        if isinstance(receipt.get("remaining"), list):
            data["receipt"]["remaining_count"] = len(receipt["remaining"])
        elif "remaining_count" in receipt:
            data["receipt"]["remaining_count"] = _number(receipt["remaining_count"], count=True)
        if any(isinstance(receipt.get(key), str) and not data["receipt"].get(key) for key in ("cause", "reason")):
            data["receipt"]["reason_detail"] = "See the saved implementation receipt"
    return data


def _normalize(runs):
    from harness.engineering_review import project_evidence

    iterations = []
    for index, original in enumerate(runs):
        run = project_evidence(original, texts=False)
        if not isinstance(run, dict):
            continue
        row = _project(run)
        if run.get("readiness_stop") is True:
            row["readiness_stop"] = True
        rows = run.get("stages")
        row["malformed_stages"] = 0
        row["stages"] = []
        row["id"] = row.get("id") or f"unidentified-{index + 1}"
        if not isinstance(rows, list):
            row["malformed_stages"] = 1
            rows = []
        for stage in rows:
            if not isinstance(stage, dict):
                row["malformed_stages"] += 1
                continue
            fields = _project(stage)
            if type(stage.get("execution_error")) is bool:
                fields["execution_error"] = stage["execution_error"]
            if "diagnostics" not in fields and "failed" in stage:
                # Earlier runners called their diagnostic counter "failed".
                fields["diagnostics"] = _number(stage["failed"], count=True)
            if (run.get("stop") == "decision_required" and stage.get("stage") == "implement"
                    and stage.get("status") == "PARTIAL" and stage.get("outputs") == 0
                    and stage.get("records") == [] and stage.get("missing") == [LEGACY_READINESS]):
                fields["readiness_only"] = True
                row["readiness_stop"] = True
            if stage.get("stage") == "capture" and "capture" in stage and "counter_source" not in stage:
                # Earlier runners counted a placeholder list. Keep the original receipt intact.
                for field in ("inputs", "received", "examined", "bytes_read", "bytes_written"):
                    fields.pop(field, None)
            if fields.get("work") not in {"ordinary", "improvement"}:
                fields["work"] = "improvement"
            records = stage.get("records", [])
            fields["malformed_records"] = 0
            if not isinstance(records, list):
                fields["malformed_records"] = 1
                records = []
            fields["malformed_records"] += sum(not isinstance(record, dict) for record in records)
            fields["records"] = [_project(record) for record in records if isinstance(record, dict)]
            row["stages"].append(fields)
        row["observed_host_executions"] = sorted({
            packet["assignment"] for key in ("pending_assignments", "continued_assignments")
            for packet in (run.get(key) if isinstance(run.get(key), list) else ())
            if isinstance(packet, dict) and isinstance(packet.get("assignment"), str)
            and re.fullmatch(r"[a-f0-9]{64}", packet["assignment"])
            and isinstance(packet.get("host_events"), dict)
            and isinstance(packet["host_events"].get("executed"), dict)
            and packet["host_events"]["executed"] == packet["host_events"].get("dispatched")
            and isinstance(packet["host_events"]["executed"].get("worker"), str)
            and packet["host_events"]["executed"]["worker"].strip()
        })
        if any(record.get("receipt", {}).get("status") == "applied"
               for stage in row["stages"] if stage.get("stage") == "implement" and stage.get("status") == "COMPLETE"
               for record in stage["records"]):
            row.pop("readiness_stop", None)
        latest = row["stages"][-1] if row["stages"] else {}
        if latest.get("stage") == "implement" and any(
                record.get("receipt", {}).get("status") == "refused" for record in latest["records"]):
            row.pop("readiness_stop", None)
        if row.get("readiness_stop"):
            row["readiness_reason"] = {
                "evidence_required": "DreamOn needs the next fact in the observation table before it can propose a repair.",
                "verified_remedy": "A matching receipt supports the previous remedy. No new repair follows.",
                "resolve_conflict": "Applicable evidence disagrees. Review the conflicting observations.",
                "justified_no_action": "The investigation explains why the behavior should stay unchanged.",
                "observe_cost": "The economic comparison needs ordinary cost observations.",
            }.get(row.get("stop"), "The proposal needs evidence or a decision before DreamOn can attempt a patch.")
        consolidation = [stage for stage in row["stages"] if stage.get("stage") == "consolidate"]
        if len(consolidation) == 1 and (consolidation[0].get("status") or "").upper() == "COMPLETE":
            row["new_input_revisions"] = consolidation[0].get("outputs")
        iterations.append(row)
    return iterations


def _enrich_ordinary(earlier, later):
    """Reconcile compatible partial observations of one ordinary attempt or goal."""
    kind = earlier.get("kind")
    if kind != later.get("kind"):
        return None
    dispatch = kind == "measurement" and earlier["id"].startswith("dispatch:")
    if kind != "goal_outcome" and not dispatch:
        if (not earlier.get("revision") or earlier.get("revision") != later.get("revision")
                or kind in ("measurement", "journal_revision")):
            return None
    result = dict(earlier)
    for key, value in later.items():
        current = result.get(key)
        if value is None or value == current:
            continue
        if key == "evidence":
            result[key] = list(dict.fromkeys([*(current or []), *value]))
        elif current is None:
            result[key] = value
        elif key == "selection" and isinstance(current, dict) and isinstance(value, dict):
            if any(current[field] != value[field] for field in current.keys() & value.keys()):
                return None
            result[key] = {**current, **value}
        elif dispatch and key == "status" and current.upper() in UNSETTLED_STATUSES:
            result[key] = value
        elif dispatch and key == "status" and value.upper() in UNSETTLED_STATUSES:
            continue
        elif dispatch and key == "dispatch_settled":
            result[key] = current or value
        elif dispatch and key in ("calls", "retries") and (
                earlier.get("dispatch_settled") is not True or later.get("dispatch_settled") is not True):
            result[key] = max(current, value)
        else:
            return None
    return result


def _distinct(rows, *, reconcile=False):
    groups = {}
    unique = []
    duplicates = 0
    for row in rows:
        identity = row.get("id")
        if identity is None:
            unique.append(row)
            continue
        if (reconcile and row.get("revision") and row.get("kind") not in
                (None, "measurement", "goal_outcome", "journal_revision")):
            identity = f"{identity}@{row['revision']}"
        group = groups.setdefault(identity, [])
        if row in group:
            duplicates += 1
        else:
            group.append(row)
    conflicts = sorted(identity for identity, group in groups.items() if len(group) > 1)
    if reconcile:
        for identity in tuple(conflicts):
            group = groups[identity]
            merged = group[0]
            for observation in group[1:]:
                merged = _enrich_ordinary(merged, observation)
                if merged is None:
                    break
            if merged is not None:
                groups[identity] = [merged]
                conflicts.remove(identity)
    unique.extend(group[0] for group in groups.values() if len(group) == 1)
    return unique, duplicates, conflicts


def _charges(stages):
    groups = defaultdict(list)
    for stage in stages:
        currency = stage.get("currency") or ""
        fields = (stage.get("unit") or currency, stage.get("rate_version"), stage.get("charge_basis"))
        if all(fields) and stage.get("charge") is not None:
            groups[(*fields, currency)].append(stage["charge"])
    rows = [dict(currency=currency or None, unit=unit, rate_version=rate, basis=basis, **observed(amounts))
            for (unit, rate, basis, currency), amounts in sorted(groups.items())]
    return dict(groups=rows, measured=sum(row["measured"] for row in rows), expected=len(stages))


def _resources(stages):
    metrics = {key: observed([row.get(key) for row in stages], peak=key == "peak_kib")
               for key in METRICS}
    metrics["storage_bytes_delta"] = observed([row.get("storage_bytes_delta") for row in stages])
    clocks = defaultdict(list)
    for stage in stages:
        start, end = stage.get("started_at"), stage.get("finished_at")
        if start is not None and end is not None and end >= start and stage.get("clock"):
            clocks[stage["clock"]].append((start, end))
    return dict(stages=len(stages), metrics=metrics, charges=_charges(stages),
                statuses=dict(Counter(stage.get("status") or "unknown" for stage in stages)),
                clock_coverage=dict(measured=sum(map(len, clocks.values())), expected=len(stages)),
                wall_seconds={clock: union_seconds(times) for clock, times in sorted(clocks.items())},
                models=[dict(name=name, revision=(revision or None)) for name, revision in
                        sorted({(s["model"], s.get("model_revision") or "") for s in stages
                                if s.get("model")})],
                models_measured=sum(bool(stage.get("model")) for stage in stages))


def _goal_outcomes(records, *, incomplete=False):
    outcomes = defaultdict(list)
    for row in records:
        if row.get("kind") == "goal_outcome" and row.get("goal_id"):
            outcomes[row.get("goal_key") or row["goal_id"]].append(row)
    for identity, rows in outcomes.items():
        if len(rows) < 2:
            continue
        revisions = [r["goal_id"].rpartition("@")[2] for r in rows]
        if all(r.isdecimal() for r in revisions) and len(set(revisions)) == len(revisions):
            # Report current requirements once. Preserve all revision evidence and charges.
            current = dict(rows[revisions.index(max(revisions, key=int))])
            current["managed_attribution_complete"] = all(r.get("managed_attribution_complete") for r in rows)
            current["attribution_attempts"] = list(dict.fromkeys(
                key for r in rows for key in r.get("attribution_attempts", [])))
            current["first_pass"] = None
            outcomes[identity] = [current]
    verified = [rows[0] for rows in outcomes.values() if len(rows) == 1
                and rows[0].get("eligible") is True and rows[0].get("verified") is True]
    eligible = sum(len(rows) == 1 and rows[0].get("eligible") is True for rows in outcomes.values())
    complete = not incomplete and bool(outcomes) and all(
        len(rows) == 1 and rows[0].get("capture_diagnostics", 0) == 0 and ("eligible" in rows[0]) and
        (not rows[0]["eligible"] or "verified" in rows[0]) for rows in outcomes.values()
    )
    durations = {}
    for row in verified:
        start, end = row.get("requested_at"), row.get("verified_at")
        if row.get("clock") and start is not None and end is not None and end >= start:
            durations[row["goal_id"]] = end - start
    managed = []
    measurements = {row["id"]: row for row in records if row.get("kind") == "measurement" and row.get("id")}
    if complete and verified:
        goal_rows = [rows[0] for rows in outcomes.values() if rows[0].get("eligible")]
        if all(row.get("managed_attribution_complete") and row.get("attribution_attempts") for row in goal_rows):
            # A shared dispatch contributes its charge once. Include unsuccessful goals too.
            keys = list(dict.fromkeys(key for row in goal_rows for key in row["attribution_attempts"]))
            dispatches = {key for key in measurements if key.startswith("dispatch:")}
            if (dispatches == set(keys)
                    and all(measurements[key].get("dispatch_settled") is True for key in keys)):
                charges = _charges([measurements[key] for key in keys])
                if charges["measured"] == len(keys) and len(charges["groups"]) == 1:
                    group = charges["groups"][0]
                    if group["observed"] is not None:
                        managed.append(dict(unit=group["unit"], rate_version=group["rate_version"],
                                            basis=group["basis"], charge=group["observed"],
                                            verified_goals=len(verified), attempts=len(keys),
                                            cost_per_verified_goal=group["observed"] / len(verified)))
    unique = [rows[0] for rows in outcomes.values() if len(rows) == 1 and rows[0].get("eligible")]
    return dict(traceable_goals=sum(row.get("traceable") is True for row in unique),
                traceability_known=sum(type(row.get("traceable")) is bool for row in unique),
                traceable_verified_goals=sum(row.get("traceable") is True for row in verified),
                first_pass_verified=sum(row.get("first_pass") is True for row in verified),
                verified_after_repair=sum(row.get("first_pass") is False and bool(row.get("retries"))
                                          for row in verified),
                first_pass_known=sum(type(row.get("first_pass")) is bool for row in verified),
                observed_eligible_goals=eligible, observed_verified_goals=len(verified),
                managed_dispatch_cost_per_verified_goal=managed,
                outcome_coverage_complete=complete, time_to_verified_success=durations,
                verified_goal_rate=len(verified) / eligible if complete and eligible else None,
                cost_per_verified_goal=None)


def _source_coverage(records):
    """Count linked journal observations once across stages and ledger replays."""
    journals, _, conflicts = _distinct(record for record in records if record.get("kind") == "journal_revision")
    counts = [None] * len(conflicts)
    journal_refs = {ref for record in records if record.get("kind") == "journal_revision"
                    for ref in record.get("evidence", [])}
    counts.extend(record.get("occurrences") for record in journals)
    unlinked = {}
    for record in records:
        if record.get("kind") in ("journal_revision", "measurement", "goal_outcome") or record.get("receipt"):
            continue
        if journal_refs.intersection(record.get("evidence", [])):
            continue
        key = (record.get("id"), record.get("revision"))
        observations = record.get("observation_dispositions")
        if observations:
            unlinked.setdefault(key, set()).update(row["observation_id"] or row["observation_index"]
                                                 for row in observations)
        else:
            unlinked.setdefault(key, set())
    counts.extend(len(indexes) or None for indexes in unlinked.values())
    return observed(counts)


def _effect_coverage(stages):
    receipts = [record["receipt"] for stage in stages if stage.get("stage") == "implement"
                for record in stage["records"] if record.get("receipt")]
    commits = {receipt["commit"] for receipt in receipts
               if receipt.get("status") == "applied" and receipt.get("commit")}
    return dict(verified_effects=len(commits), effect_receipts=len(receipts),
                unconfirmed_effect_receipts=sum(receipt.get("status") == "applied" and not receipt.get("commit")
                                                or not receipt.get("status") for receipt in receipts))


def _summary(iterations, malformed_iterations=0):
    runs, repeated_runs, conflicting_runs = _distinct(iterations)
    all_stages = [stage for run in runs for stage in run["stages"]]
    stages, repeated_stages, conflicting_stages = _distinct(all_stages)
    records, repeated_records, conflicting_records = _distinct(
        (dict(record, id="effect:" + record["id"]) if record.get("receipt") and record.get("id") else record
         for stage in stages for record in stage["records"]),
        reconcile=True,
    )
    ordinary_effects, _, effect_conflicts = _distinct(
        dict(id=f"{record['id']}@{record.get('revision') or 'unrecorded'}",
             finding=record["id"], revision=record.get("revision"), **record["ordinary_effect"])
        for stage in stages for record in stage["records"] if record.get("ordinary_effect") and record.get("id")
    )
    evidence = sorted({ref for row in [*runs, *stages, *records] for ref in row.get("evidence", [])})
    ordinary = [stage for stage in stages if stage["work"] == "ordinary"]
    ordinary.extend(record for record in records if record.get("work") == "ordinary"
                    and record.get("kind") == "measurement" and record.get("id"))
    sources = _source_coverage([
        record for stage in stages if stage.get("stage") in OBSERVATION_STAGES for record in stage["records"]
    ])
    return dict(iterations=len(runs), duplicated_iterations=repeated_runs,
                conflicting_iterations=conflicting_runs, malformed_iterations=malformed_iterations,
                source_observations=sources["observed"], source_observation_coverage=sources,
                stage_attempts=len(stages), duplicated_stages=repeated_stages,
                readiness_stops=sum(run.get("readiness_stop") is True for run in runs),
                observed_host_executions=len({assignment for run in runs for assignment in run.get("observed_host_executions", ())}),
                readiness_only_stages=sum(stage.get("readiness_only") is True for stage in stages),
                execution_errors=sum(stage.get("execution_error") is True
                                     or ("execution_error" not in stage and (stage.get("status") or "").lower()
                                         in {"failed", "fail", "error"})
                                     for stage in stages),
                partial_stages=sum((stage.get("status") or "").upper() == "PARTIAL" for stage in stages),
                unknown_stage_statuses=sum(not stage.get("status") for stage in stages),
                **_effect_coverage(stages),
                conflicting_stages=conflicting_stages,
                malformed_stages=sum(run["malformed_stages"] for run in runs),
                failures=sum((stage.get("status") or "").lower() in FAILED for stage in stages),
                stage_statuses=dict(Counter(stage.get("status") or "unknown" for stage in stages)),
                records=len(records), duplicated_records=repeated_records, conflicting_records=conflicting_records,
                malformed_records=sum(stage["malformed_records"] for stage in stages), evidence=evidence,
                record_kinds=dict(Counter(record.get("kind") or "unknown" for record in records)),
                ordinary_effects=ordinary_effects, conflicting_ordinary_effects=effect_conflicts,
                work={"ordinary": _resources(ordinary),
                      "improvement": _resources([stage for stage in stages if stage["work"] == "improvement"])},
                **_goal_outcomes(records, incomplete=bool(
                    conflicting_runs or conflicting_stages or malformed_iterations
                    or any(key.startswith(("goal:", "dispatch:")) for key in conflicting_records)
                    or any(run["malformed_stages"] for run in runs)
                    or any(stage["malformed_records"] for stage in stages))))


def _cell(value):
    if value is None:
        return "Unavailable"
    return escape(str(value)).replace("|", "&#124;")


def _markdown(title, iterations, summary):
    if iterations:
        latest = iterations[-1]
        name = latest.get("action") or "review"
        area = latest.get("area") or "unspecified area"
        reason = latest.get("stop") or "no stop reason"
        remaining = latest.get("remaining")
        new_input = latest.get("new_input_revisions")
        input_text = (
            "Consolidation found no new input revisions." if new_input == 0 else
            f"Consolidation found {_cell(new_input)} new input revisions." if new_input is not None else
            "The ledger gives no new input revision count."
        )
        pending = (
            "The queue had no pending work." if remaining == 0 else
            f"The queue retained {_cell(remaining)} pending items." if remaining is not None else
            "The ledger gives no pending work count."
        )
        intention = (f"DreamOn reviewed {_cell(area)} work during {_cell(name)} to identify evidence, decisions and verified effects. "
                     f"Stop condition — {_cell(reason.replace('_', ' '))}. {input_text} {pending}")
        if latest.get("readiness_stop"):
            intention += " " + latest["readiness_reason"]
    else:
        intention = "DreamOn found no iteration evidence for this selection."
    sources = summary["source_observation_coverage"]
    lines = [f"# {title}", "", intention, "",
             f"Source observations — {_cell(summary['source_observations'])} "
             f"({sources['measured']}/{sources['expected']} analysed source groups with counts). "
             f"Iterations — {summary['iterations']}. Stage attempts — {summary['stage_attempts']}. "
             f"Readiness stops — {summary['readiness_stops']}. Execution errors — {summary['execution_errors']}. "
             f"Verified effects — {summary['verified_effects']}.",
             f"Failed or interrupted attempts — {summary['failures']}. "
             f"Partial attempts — {summary['partial_stages']}.",
             f"The report counts {summary['records']} distinct stage records and "
             f"{len(summary['evidence'])} distinct evidence references.", "",
             "Stage duration sums can include overlapping work. Wall coverage uses the union of intervals "
             "within each recorded clock. Peak memory uses the maximum observed value.", ""]
    for iteration in iterations:
        decisions = [r["selection"] for stage in iteration["stages"] if stage.get("stage") in
                     ("analyse", "propose", "implement") for r in stage["records"] if r.get("selection")]
        if not decisions:
            continue
        decision = decisions[-1]
        factors = list(decision.get("risk", []))
        for key in ("interrupted_effect", "serious", "valid_exception"):
            if decision.get(key):
                factors.append(key.replace("_", " "))
        if "priority" in decision:
            factors.append(f"owner priority {decision['priority']}")
        if "comparison" in decision:
            factors.append(decision["comparison"].lower().replace("_", " "))
        lines.append(f"**Selection for {_cell(iteration['id'])}**")
        if factors:
            lines.append("Selection factors — " + ", ".join(factors) + ".")
        if "draft_operation" in decision:
            lines.append("Draft recommendation — " + NEXT_OPERATIONS[decision["draft_operation"]] +
                         ". The proposal grants no permission.")
            if "unresolved_count" in decision:
                lines.append(f"Unresolved draft requirements — {decision['unresolved_count']}.")
            if "draft_observations" in decision:
                lines.append(f"Observation drafts — {decision['draft_observations']}.")
        elif "choice" in decision:
            lines.append("Proposed action — " + decision["choice"].lower().replace("_", " ") +
                         ". The proposal grants no permission.")
        if "follow_up" in decision:
            lines.append("Later work — " + decision["follow_up"].lower().replace("_", " ") + ".")
            if "exposures" in decision:
                lines.append(f"Ordinary exposures — {decision['exposures']}. Recurrences — {decision['recurrences']}.")
        lines.append("")
    if summary["readiness_only_stages"]:
        lines.extend(["Older receipts include the proposal readiness check as a partial implementation "
                      "stage invocation. The check stopped before any patch attempt.", ""])
    if summary["unknown_stage_statuses"] or summary["unconfirmed_effect_receipts"]:
        lines.extend([f"Stages without a recorded status — {summary['unknown_stage_statuses']}. "
                      f"Effect receipts without a confirmed result — {summary['unconfirmed_effect_receipts']}.", ""])
    dispositions = {}
    unique_runs, _, _ = _distinct(iterations)
    for run in unique_runs:
        for stage in run["stages"]:
            if stage.get("stage") not in OBSERVATION_STAGES:
                continue
            for record in stage["records"]:
                for item in record.get("observation_dispositions", []):
                    locator = item["observation_id"] or item["observation_index"]
                    key = (run["id"], record.get("id"), record.get("revision"), locator)
                    dispositions[key] = item
    if dispositions:
        lines.extend(["## Source observations and prior remedies", "",
                      "| Iteration | Finding | Source observation | Evidence | Component | Prior remedy or resolution | Next eligible fact |",
                      "|---|---|---|---|---|---|---|"])
        for (identity, finding, _, _), item in dispositions.items():
            evidence = {True: "Source evidence available", False: "Source evidence missing"}.get(
                item.get("has_observation_evidence"))
            component = {"private": "See saved observation", "unavailable": "Unavailable"}.get(
                item.get("component_status"))
            locator = item["observation_id"] or item["observation_index"]
            cells = (identity, finding, locator, evidence, component, item.get("reason"), item.get("next_fact"))
            lines.append("| " + " | ".join(map(_cell, cells)) + " |")
        lines.extend(["", "Observation dispositions confer no implementation authority.", ""])
    elif sources["observed"]:
        lines.extend(["The source receipt gives counts. The saved analysis gives no per-observation disposition, "
                      "verified prior remedy or responsible component.", ""])
    assistance = Counter((request["stage"], request["outcome"]) for run in unique_runs
                         for stage in run["stages"] if stage.get("stage") == "propose"
                         for item in stage["records"] for request in item.get("assistance", []))
    if assistance or summary["observed_host_executions"]:
        lines.extend(["## Agent assistance", "",
                      f"Observed host executions — {summary['observed_host_executions']}.",
                      "", "| Stage | Outcome | Decisions |", "|---|---|---:|"])
        for (stage, outcome), count in sorted(assistance.items()):
            lines.append(f"| {stage} | {outcome.replace('_', ' ')} | {count} |")
        lines.extend(["", "Each row counts decisions. A request alone establishes no model use.", ""])
    for work, data in summary["work"].items():
        if not data["stages"]:
            lines.extend([f"## {work.capitalize()} work", "", "The ledger contains no observations for this work.", ""])
            continue
        lines.extend([f"## {work.capitalize()} work", "",
                      "| Measurement | Observed value | Coverage (observations) |", "|---|---:|---:|"])
        for key, result in data["metrics"].items():
            if not result["measured"]:
                continue
            label = key.replace("_", " ").capitalize().replace("Cpu ", "CPU ").replace("kib", "KiB")
            lines.append(f"| {label} | {_cell(result['observed'])} | {result['measured']}/{result['expected']} |")
        coverage = data["clock_coverage"]
        lines.append(f"| Wall seconds by clock | {_cell(data['wall_seconds'] or None)} | "
                     f"{coverage['measured']}/{coverage['expected']} |")
        charges = data["charges"]
        lines.append(f"| Charge attribution | {_cell(None) if not charges['groups'] else 'See charge groups'} | "
                     f"{charges['measured']}/{charges['expected']} |")
        for group in charges["groups"]:
            lines.append(f"| {_cell(group['unit'])} / {_cell(group['rate_version'])} / "
                         f"{_cell(group['basis'])} | {_cell(group['observed'])} | "
                         f"{group['measured']}/{charges['expected']} |")
        names = ", ".join(f"{_cell(model['name'])} ({_cell(model['revision'])})" for model in data["models"])
        lines.append(f"| Models | {names or 'Unavailable'} | {data['models_measured']}/{data['stages']} |")
        statuses = ", ".join(f"{key} {count}" for key, count in data["statuses"].items())
        lines.append(f"| Observation statuses | {_cell(statuses or None)} | {data['stages']}/{data['stages']} |")
        missing = [key.replace("_", " ") for key, result in data["metrics"].items() if not result["measured"]]
        if missing:
            lines.extend(["", "Unavailable measurements — " + ", ".join(missing) + "."])
        lines.append("")
    lines.extend(["## Iterations and stages", "",
                  "| Iteration | Area | Input revision | Trigger | Stop | Remaining | Ledger gaps |",
                  "|---|---|---|---|---|---:|---:|"])
    for run in iterations:
        lines.append("| " + " | ".join(_cell(run.get(key)) for key in ("id", "area", "revision", "trigger", "stop", "remaining", "missing_count")) + " |")
    lines.extend(["", "| Iteration | Stage | Status | Seconds | CPU s | Peak KiB | Inputs | Outputs |",
                  "|---|---|---|---:|---:|---:|---:|---:|"])
    for run in iterations:
        for stage in run["stages"]:
            cells = [_cell(run["id"]), *(_cell(stage.get(key)) for key in
                     ("stage", "status", "seconds", "cpu_seconds", "peak_kib", "inputs", "outputs"))]
            lines.append("| " + " | ".join(cells) + " |")
    effects = [(run["id"], record["receipt"]) for run in iterations for stage in run["stages"]
               for record in stage["records"] if record.get("receipt")]
    if effects:
        lines.extend(["", "## Implementation effects", "", "| Iteration | Status | Reason | Commit | Remaining |",
                      "|---|---|---|---|---:|"])
        for identity, effect in effects:
            reason = effect.get("cause") or effect.get("reason") or effect.get("reason_detail")
            cells = (identity, effect.get("status"), reason, effect.get("commit"), effect.get("remaining_count"))
            lines.append("| " + " | ".join(map(_cell, cells)) + " |")
    if summary["ordinary_effects"]:
        lines.extend(["", "## Ordinary work after corrections", "",
                      "| Finding | Input revision | Baseline exposures | Later exposures | Later recurrence |",
                      "|---|---|---:|---:|---:|"])
        for effect in summary["ordinary_effects"]:
            cells = (effect["finding"], effect.get("revision"), effect.get("baseline", {}).get("exposures"),
                     effect.get("later", {}).get("exposures"), effect["recurrence_rate"])
            lines.append("| " + " | ".join(map(_cell, cells)) + " |")
        for effect in summary["ordinary_effects"]:
            lines.extend(["", f"### Finding `{_cell(effect['finding'])}` · `{_cell(effect.get('revision'))}`", "",
                          "| Measurement | Baseline | Later | Unit |", "|---|---:|---:|---|"])
            for key, label in EFFECT_COMPARISONS.items():
                values = effect["comparisons"].get(key, {})
                unit = values.get("currency") if key.startswith("cost_per_") else (
                    "s" if key.startswith("seconds_") else "fraction")
                lines.append("| " + " | ".join(map(_cell, (
                    label, values.get("baseline"), values.get("later"), unit))) + " |")
            lines.append("")
            for period in ("baseline", "later"):
                counts = effect.get(period, {}).get("reliability")
                if counts:
                    lines.append(f"{period.capitalize()} independent occasions per group "
                                 f"{_cell(counts['required_k'])}. Groups correct every time "
                                 f"{_cell(counts['all_correct'])}/{_cell(counts['complete_groups'])}. "
                                 f"Incomplete groups {_cell(counts['incomplete_groups'])}. "
                                 f"Failed occasions {_cell(counts['failed'])}. "
                                 f"First-attempt successes {_cell(counts['first_correct'])} of "
                                 f"{_cell(counts['first_known'])} known. After repair {_cell(counts['after_repair'])}.")
            comparison = effect["comparisons"]
            if "historical_axes" in comparison:
                lines.append("Earlier direction labels lack a current assessment. The report retains the original measurements.")
            if "metrics" in comparison:
                lines.extend(["", "Assessment version 2", "",
                              "| Measurement | Before | After | Change | Unit | Assessment | Compliance |",
                              "|---|---:|---:|---:|---|---|---|"])
                for key, values in comparison["metrics"].items():
                    lines.append("| " + " | ".join(map(_cell, (key.replace("_"," "), *values.values()))) + " |")
                lines.extend(["", *comparison["reasons"]])
                lines.append("Equivalent constraints — " + (", ".join(comparison["success_constraints"]) or "none"))
            for axis, achieved in comparison.get("axes", {}).items():
                label = "Unavailable" if achieved is None else ("Yes" if achieved else "No")
                lines.append(f"- {axis.replace('_', ' ').capitalize()} — {label}")
            lines.append(f"Excluded observations {_cell(effect['excluded_count'])}.")
            if effect["missing"]:
                lines.append("Missing evidence — " + ", ".join(effect["missing"]) + ".")
    lines.extend(["", "## Ledger coverage", "",
                  f"Observed eligible goals {summary['observed_eligible_goals']}. "
                  f"Observed verified goals {summary['observed_verified_goals']}. "
                  f"Verified fraction among eligible goals in the ledger {_cell(summary['verified_goal_rate'])}.",
                  f"Time to verified success by goal in seconds {_cell(summary['time_to_verified_success'] or None)}.",
                  f"Trace evidence covers {summary['traceability_known']} eligible goals. "
                  f"{summary['traceable_goals']} have a complete trace, including "
                  f"{summary['traceable_verified_goals']} verified goals.",
                  f"First-attempt evidence covers {summary['first_pass_known']} verified goals. "
                  f"{summary['first_pass_verified']} succeeded immediately and "
                  f"{summary['verified_after_repair']} succeeded after repair.",
                  "Total cost per verified goal requires complete attribution across eligible attempts.", ""])
    for group in summary["managed_dispatch_cost_per_verified_goal"]:
        lines.append(f"Managed dispatch cost per verified goal {_cell(group['cost_per_verified_goal'])} "
                     f"{_cell(group['unit'])}. The observed rate {_cell(group['rate_version'])} covers "
                     f"{group['attempts']} managed attempts and {group['verified_goals']} verified goals.")
        lines.append("")
    for field in ("duplicated_iterations", "duplicated_stages", "duplicated_records",
                  "conflicting_iterations", "conflicting_stages", "conflicting_records", "conflicting_ordinary_effects",
                  "malformed_iterations", "malformed_stages", "malformed_records", "record_kinds"):
        lines.append(f"- {field.replace('_', ' ').capitalize()} — {_cell(summary[field])}")
    for ref in summary["evidence"]:
        lines.append(f"- Evidence reference `{_cell(ref)}`")
    return "\n".join(lines) + "\n"


def _write(root, relative, contents):
    path = root / relative
    if path.resolve() != path:
        raise ValueError(f"DreamOn report destination leaves its project: {relative}")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_text(encoding="utf-8") == contents:
        return
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(contents)
            handle.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def _pair(root, base, content, stats):
    _write(root, base.parent / f"{base.name}.md", content)
    _write(root, base.parent / f"{base.name}.json",
           json.dumps(stats, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def _batch_coverage(batch, attempts, decisions):
    """Reconcile the populations without inferring the membership of a historical pass."""
    def key(item):
        return item.get("area"), item.get("finding") or item.get("finding_id"), item.get("revision")

    identity = {key(attempt) for attempt in attempts}
    scheduled = batch.get("selected_inputs")
    eligible = {key(row) for row in scheduled} if isinstance(scheduled, list) else None
    states = {}
    for attempt in attempts:
        states[key(attempt)] = attempt["outcome"]
    for item in batch.get("unexamined", ()):
        states.setdefault(key(item), "unexamined")
    for item in batch.get("stale_inputs", ()):
        states.setdefault(key(item), "stale source")
    distinct = None if eligible is None else len(eligible)
    disposition = None if eligible is None else Counter(states.get(item, "unknown") for item in eligible)
    hosts = defaultdict(set)
    for value in decisions:
        assignment = value.get("assignment")
        if not assignment:
            continue
        if value.get("outcome") == "offered":
            hosts["offered"].add(assignment)
        for event in value.get("host_events") or ():
            hosts[event].add(assignment)
        if value.get("answer"):
            hosts["returned"].add(assignment)
    for attempt in attempts:
        for check in attempt.get("answer_checks", ()):
            if check.get("assignment") and check.get("independent_outcome") not in (None, "UNKNOWN"):
                hosts["checked"].add(check["assignment"])
        for request in attempt.get("requests", ()):
            if request.get("assignment") and request.get("outcome") == "advice_used":
                hosts["used"].add(request["assignment"])
    return dict(
        eligible_findings=distinct, observed_finding_revisions=len(identity), attempts=batch.get("examined"),
        retained_attempts=len(attempts), finding_dispositions=dict(disposition) if disposition is not None else None,
        missing_selected_findings=None if eligible is None else [
            dict(area=area, finding=ident, revision=revision) for area, ident, revision in
            sorted((part for part in eligible if part not in states), key=repr)],
        repeated_attempts=len(attempts) - len(identity),
        helpers={event: len(ids) for event, ids in sorted(hosts.items())},
        correction_commits=len(batch["fixes"]) if "fixes" in batch else None,
        verified_earlier_remedies=len(batch["already_corrected"]) if "already_corrected" in batch else None,
        missing_attempts=batch.get("unreadable_attempts") or [],
        ordinary_evidence_records=sum(attempt.get("ordinary_records", 0) for attempt in attempts),
    )


def batch_report(batch, attempts, *, decisions=()):
    """Render every retained attempt in order, together with the original pass totals."""
    ident = batch["id"]
    coverage = _batch_coverage(batch, attempts, decisions)
    lines = [f"# DreamOn batch `{ident}`", "",
             f"DreamOn examined {batch.get('examined', 0)} attempts and offered "
             f"{batch.get('helpers_started', 0)} helper assignments.", ""]
    if len(attempts) != batch.get("examined"):
        lines += [f"The ledger contains {len(attempts)} attempt records. The pass total comes from the original summary.", ""]
    distinct = coverage["eligible_findings"]
    lines += [f"The ledger identifies {coverage['observed_finding_revisions']} distinct finding revisions. " +
              (f"The initial selection contains {distinct} finding revisions." if distinct is not None
               else "The historical pass gives no complete selection."), ""]
    if coverage["missing_attempts"]:
        lines += ["Unreadable attempt sequences — " +
                  ", ".join(str(item["sequence"]) for item in coverage["missing_attempts"]) + ".", ""]
    if batch.get("stops"):
        lines += ["| Outcome | Attempts |", "|---|---:|",
                  *(f"| `{outcome}` | {count} |" for outcome, count in sorted(batch["stops"].items())), ""]
    if attempts:
        lines += ["| Attempt | Finding | Revision | Operation | Stages | Outcome | Proposal | Iteration |",
                  "|---:|---|---|---|---|---|---|---|"]
        for item in attempts:
            operation = item.get("draft_operation")
            proposal = NEXT_OPERATIONS.get(operation) if isinstance(operation, str) else None
            if proposal is None:
                proposal = item.get("proposal_action")
            reason = (item.get("proposal_reason") or "").replace("|", r"\|").replace("\n", " ")
            lines.append(f"| {item['sequence']} | `{item['area']}/{item['finding_id']}` | `{item['revision']}` | "
                         f"`{item['operation']}` | {', '.join(item['stages']) or '-'} | `{item['outcome']}` | "
                         f"{proposal or '-'} {reason} | {item.get('iteration', '-')} |")
    if decisions:
        lines += ["", "| Finding | Stage | Request | Caller | Places occupied / limit | Decision | Host execution | Answer |",
                  "|---|---|---|---|---:|---|---|---|"]
        for decision in decisions:
            host = ", ".join(sorted(decision.get("host_events", ()))) or "-"
            answer = (decision.get("answer") or {}).get("outcome") or "-"
            outcome = decision["outcome"]
            if decision.get("delivery"):
                outcome += f" ({decision['delivery']})"
            lines.append(f"| `{decision['area']}/{decision['finding_id']}` | `{decision['stage']}` | "
                         f"{decision.get('assignment') or '-'} | {decision['caller_mode']} | "
                         f"{decision['occupied']} / {decision['limit']} | {outcome} | {host} | {answer} |")
    if batch.get("stale_inputs"):
        lines += ["", "DreamOn skipped these inputs because the current finding source or revision did not match.", ""]
        lines.extend(f"- `{row['area']}/{row['id']}` revision `{row['revision']}`" for row in batch["stale_inputs"])
    if batch.get("resume_from"):
        row = batch["resume_from"]
        lines += ["", f"Continue `{row['operation']}` for `{row['area']}/{row['finding']}` revision "
                  f"`{row['revision']}` after resolving `{row['reason']}`."]
    for recovery in batch.get("report_recovery") or ():
        lines += ["", f"Recover iteration `{recovery['iteration']}` with `{recovery['command']}`."]
    return dict(status="OK", batch_id=ident, batch=batch, attempts=attempts, helper_decisions=decisions, coverage=coverage,
                markdown="\n".join(lines) + "\n")


def render(root: Path, runs: list[dict], *, persist=False, selected=False, missing_rows=()) -> dict:
    """Render the ordered ledger. The last row supplies the immediate report."""
    iterations = _normalize(runs)
    summary = _summary(iterations, len(runs) - len(iterations) + len(missing_rows))
    if missing_rows:
        summary["unreadable_runs"] = list(missing_rows)
    latest = iterations[-1] if iterations else None
    current = [latest] if latest else []
    current_summary = _summary(current)
    stats = dict(schema_version=1, iteration=latest, iterations=iterations, summary=summary,
                 iteration_summary=current_summary)
    markdown = _markdown("DreamOn iteration", current, current_summary)
    cumulative = _markdown("DreamOn cumulative report", iterations, summary)
    if missing_rows:
        cumulative += "\nHistory coverage is incomplete. Unreadable run rows: " + ", ".join(
            str(row) for row in missing_rows) + ".\n"
    result = dict(markdown=markdown, stats=stats, cumulative_markdown=cumulative)
    if persist:
        root = root.resolve()
        if selected:
            if latest is None or len(iterations) != 1 or not FILENAME_ID.fullmatch(latest["id"]):
                raise ValueError("Selected DreamOn report requires one valid iteration")
            base = REPORTS / "iterations" / latest["id"]
            _pair(root, base, markdown, dict(schema_version=1, iteration=latest, summary=current_summary))
            result["paths"] = dict(iteration=f"{base}.md", iteration_json=f"{base}.json")
            return result
        bases = {}
        for run in iterations:
            key = run["id"]
            if not FILENAME_ID.fullmatch(key):
                raise ValueError("DreamOn iteration ID cannot name a report file")
            bases[key] = REPORTS / "iterations" / key
        unique_runs, _, conflicts = _distinct(iterations)
        for run in unique_runs:
            base = bases[run["id"]]
            if run is latest or not all((root / base.parent / f"{base.name}.{suffix}").is_file()
                                        for suffix in ("md", "json")):
                measures = _summary([run])
                _pair(root, base, _markdown("DreamOn iteration", [run], measures),
                      dict(schema_version=1, iteration=run, summary=measures))
        _pair(root, REPORTS / "cumulative", cumulative, stats)
        index = ["# DreamOn reports", "", "[Cumulative Markdown](cumulative.md) · [Cumulative JSON](cumulative.json)", ""]
        for key in (run["id"] for run in unique_runs):
            index.append(f"- Iteration `{key}` · [Markdown](iterations/{key}.md) · [JSON](iterations/{key}.json)")
        _write(root, REPORTS / "README.md", "\n".join(index) + "\n")
        parent_index = RESULTS / "README.md"
        link = "[DreamOn iteration and cumulative reports](dreamon/README.md)"
        if (root / parent_index).resolve() != root / parent_index:
            raise ValueError(f"DreamOn results index uses a symbolic link: {parent_index}")
        initial = (root / parent_index).read_text(encoding="utf-8") if (root / parent_index).is_file() else ""
        if link not in initial:
            existing = initial or "# Engineering Skills implementation results"
            _write(root, parent_index, f"{existing.rstrip()}\n\n{link}\n")
        result["paths"] = dict(index=str(REPORTS / "README.md"), cumulative=str(REPORTS / "cumulative.md"),
                               cumulative_json=str(REPORTS / "cumulative.json"))
        if latest and latest["id"] not in conflicts:
            base = bases[latest["id"]]
            result["paths"].update(iteration=f"{base}.md", iteration_json=f"{base}.json")
    return result
