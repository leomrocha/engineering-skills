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
    from .wave_metrics import observed, union_seconds
except ImportError:  # Callers that put kb on sys.path use top-level modules.
    from wave_metrics import observed, union_seconds


RESULTS = Path("tmp/architecture-results")
REPORTS = RESULTS / "dreamon"
FILENAME_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z")
COUNT_FIELDS = (
    "inputs", "outputs", "received", "examined", "unique", "duplicates", "excluded",
    "pending", "failed", "calls", "retries", "input_tokens", "output_tokens",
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
        comparisons["axes"] = {key: items["axes"].get(key) if type(items["axes"].get(key)) is bool else None
                               for key in ("faster_at_equal_cost_and_success", "cheaper_at_equal_success",
                                           "more_success_at_equal_cost_or_time")}
    missing, excluded = value.get("missing"), value.get("excluded")
    return dict(**periods, comparisons=comparisons, recurrence_rate=_fraction(value.get("recurrence_rate")),
                excluded_count=len(excluded) if isinstance(excluded, list) else None,
                missing=[item for item in missing if isinstance(item, str) and item in EFFECT_GAPS]
                if isinstance(missing, list) else [])


def _project(record):
    data = {field: _token(record.get(field)) for field in TEXT_FIELDS if field in record}
    for field in METRICS + ("charge", "started_at", "finished_at"):
        if field in record:
            data[field] = _number(record[field], count=field in COUNT_FIELDS)
    if record.get("action") in ("run", "capture", "consolidate", "analyse", "propose", "implement"):
        data["action"] = record["action"]
    currency = record.get("currency")
    if isinstance(currency, str) and re.fullmatch("[A-Z]{3}", currency):
        data["currency"] = currency
    if type(record.get("storage_bytes")) is int:
        data["storage_bytes_delta"] = record["storage_bytes"]
    if isinstance(record.get("missing"), list):
        data["missing_count"] = len(record["missing"])
    for key in ("eligible", "verified", "managed_attribution_complete", "dispatch_settled"):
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
    effect = _ordinary_effect(record.get("ordinary_effect"))
    if effect is not None:
        data["ordinary_effect"] = effect
    receipt = record.get("receipt")
    if isinstance(receipt, dict):
        data["receipt"] = {key: _token(receipt.get(key)) for key in ("status", "commit", "cause", "reason")
                           if key in receipt}
        for key in ("cause", "reason"):
            value = receipt.get(key)
            if isinstance(value, str) and value in PUBLIC_EFFECT_REASONS:
                data["receipt"][key] = value
        if isinstance(receipt.get("remaining"), list):
            data["receipt"]["remaining_count"] = len(receipt["remaining"])
        if any(isinstance(receipt.get(key), str) and not data["receipt"].get(key) for key in ("cause", "reason")):
            data["receipt"]["reason_detail"] = "See the saved implementation receipt"
    return data


def _normalize(runs):
    iterations = []
    for index, run in enumerate(runs):
        if not isinstance(run, dict):
            continue
        row = _project(run)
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
        iterations.append(row)
    return iterations


def _enrich_ordinary(earlier, later):
    """Reconcile compatible partial observations of one ordinary attempt or goal."""
    kind = earlier.get("kind")
    if kind != later.get("kind"):
        return None
    dispatch = kind == "measurement" and earlier["id"].startswith("dispatch:")
    if kind != "goal_outcome" and not dispatch:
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


def _goal_outcomes(records):
    outcomes = defaultdict(list)
    for row in records:
        if row.get("kind") == "goal_outcome" and row.get("goal_id"):
            outcomes[row["goal_id"]].append(row)
    verified = [rows[0] for rows in outcomes.values() if len(rows) == 1
                and rows[0].get("eligible") is True and rows[0].get("verified") is True]
    eligible = sum(len(rows) == 1 and rows[0].get("eligible") is True for rows in outcomes.values())
    complete = bool(outcomes) and all(
        len(rows) == 1 and ("eligible" in rows[0]) and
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
            keys = [key for row in goal_rows for key in row["attribution_attempts"]]
            if len(set(keys)) == len(keys) and all(key in measurements for key in keys):
                charges = _charges([measurements[key] for key in keys])
                if charges["measured"] == len(keys) and len(charges["groups"]) == 1:
                    group = charges["groups"][0]
                    if group["observed"] is not None:
                        managed.append(dict(unit=group["unit"], rate_version=group["rate_version"],
                                            basis=group["basis"], charge=group["observed"],
                                            verified_goals=len(verified), attempts=len(keys),
                                            cost_per_verified_goal=group["observed"] / len(verified)))
    return dict(observed_eligible_goals=eligible, observed_verified_goals=len(verified),
                managed_dispatch_cost_per_verified_goal=managed,
                outcome_coverage_complete=complete, time_to_verified_success=durations,
                verified_goal_rate=len(verified) / eligible if complete and eligible else None,
                cost_per_verified_goal=None)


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
    return dict(iterations=len(runs), duplicated_iterations=repeated_runs,
                conflicting_iterations=conflicting_runs, malformed_iterations=malformed_iterations,
                stage_attempts=len(stages), duplicated_stages=repeated_stages,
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
                **_goal_outcomes(records))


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
        changed = sum(row.get("receipt", {}).get("status") == "applied"
                      for stage in latest["stages"] for row in stage["records"])
        intention = (f"DreamOn examined {_cell(area)} work during the latest {_cell(name)}. "
                     f"It recorded {changed} verified corrections. "
                     f"Stop condition — {_cell(reason.replace('_', ' '))}. "
                     f"Remaining items — {_cell(latest.get('remaining'))}.")
    else:
        intention = "DreamOn found no iteration evidence for this selection."
    lines = [f"# {title}", "", intention, "",
             f"Iterations — {summary['iterations']}. Stage attempts — {summary['stage_attempts']}. "
             f"Failed or interrupted attempts — {summary['failures']}. "
             f"Partial attempts — {summary['stage_statuses'].get('PARTIAL', 0)}.",
             f"The report counts {summary['records']} distinct stage records and "
             f"{len(summary['evidence'])} distinct evidence references.", "",
             "Stage duration sums can include overlapping work. Wall coverage uses the union of intervals "
             "within each recorded clock. Peak memory uses the maximum observed value.", ""]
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
            for axis, achieved in effect["comparisons"].get("axes", {}).items():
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


def render(root: Path, runs: list[dict], *, persist=False) -> dict:
    """Render the ordered ledger. The last row supplies the immediate report."""
    iterations = _normalize(runs)
    summary = _summary(iterations, len(runs) - len(iterations))
    latest = iterations[-1] if iterations else None
    current = [latest] if latest else []
    stats = dict(schema_version=1, iteration=latest, iterations=iterations, summary=summary)
    markdown = _markdown("DreamOn iteration", current, _summary(current))
    cumulative = _markdown("DreamOn cumulative report", iterations, summary)
    result = dict(markdown=markdown, stats=stats, cumulative_markdown=cumulative)
    if persist:
        root = root.resolve()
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
