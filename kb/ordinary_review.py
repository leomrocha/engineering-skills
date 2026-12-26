"""Bind a correction follow-up to distinct local observations of ordinary work."""

import re
from collections import defaultdict

if __package__:
    from .dreamon_analysis import _compare_scope, _effect_review, _mapping, _nonnegative
else:
    from dreamon_analysis import _compare_scope, _effect_review, _mapping, _nonnegative


# repair_cost covers rework. Each amount covers only this exposure's share.
COSTS = ("research_cost", "maintenance_cost", "repair_cost", "monitoring_cost", "verification_cost")


def _rows(review, period):
    values = review.get(period)
    return values if isinstance(values, list) else ()


def receipt_ids(review):
    return {row["check_receipt"] for period in ("baseline", "later")
            for row in _rows(_mapping(review), period)
            if isinstance(row, dict) and isinstance(row.get("check_receipt"), str)}


def _money(row, period, reasons):
    fields = ("ordinary_cost", *COSTS) if period == "later" else ("ordinary_cost",)
    invalid = [key for key in fields if _nonnegative(row.get(key)) is None]
    currency = row.get("currency")
    if row.get("cost_basis") != "observed" or not isinstance(currency, str) or not re.fullmatch("[A-Z]{3}", currency):
        invalid.append("observed currency and cost basis")
    if invalid:
        reasons.update(invalid)
        return None
    # The existing assessment adds repair, monitoring and verification separately.
    return (row["ordinary_cost"] + row["research_cost"] + row["maintenance_cost"]
            if period == "later" else row["ordinary_cost"])


def _problem(row, period, review, scope, outcome):
    if (row.get("ordinary") is not True or row.get("origin") == "dreamon"
            or row.get("work", "ordinary") != "ordinary" or not isinstance(row.get("id"), str)
            or not row["id"].strip()):
        return "ordinary exposure unavailable"
    if _compare_scope(scope, row.get("scope"))["result"] != "MATCH" or scope != row["scope"]:
        return "conditions differ or lack evidence"
    revision = review.get("correction_revision")
    if not isinstance(revision, str) or not revision.strip() or (
            period == "later" and row.get("correction_revision") != revision):
        return "correction revision"
    if (not outcome or not isinstance(row.get("evidence"), list)
            or row.get("check_receipt") not in row["evidence"] or outcome.get("traceable") is not True
            or type(outcome.get("verified")) is not bool):
        return "local check receipt"
    if "original_goal" in outcome and outcome["original_goal"] != row.get("goal_id"):
        return "unrelated goal"
    start, elapsed = (_nonnegative(outcome.get(k)) for k in ("requested_at", "elapsed_seconds"))
    cutoff = _nonnegative(review.get("correction_at"))
    if (None in (start, elapsed, cutoff) or
            (start + elapsed > cutoff if period == "baseline" else start <= cutoff)):
        return "correction chronology"
    return None


def follow_up(source, receipts):
    """Use owned goal outcomes for timing and success. Keep source records intact."""
    review = _mapping(source.get("effect_review"))
    scope = source.get("scope")
    reasons = set()
    seen = defaultdict(list)
    clean = dict(review, baseline=[], later=[])
    for period in ("baseline", "later"):
        for value in _rows(review, period):
            row = _mapping(value)
            key = row.get("check_receipt")
            outcome = receipts.get(key) if isinstance(key, str) else None
            problem = _problem(row, period, review, scope, outcome)
            if problem:
                reasons.add(problem)
                # Retain exclusion coverage in the existing aggregate report.
                clean[period].append(dict(id=row.get("id"), ordinary=False))
                continue
            if "verified_success" in row and row["verified_success"] is not outcome["verified"]:
                reasons.add("contradictory outcome")
            if "original_goal" in outcome:
                from harness.state import digest
                charges = {k: row.get(k) for k in ("ordinary_cost", *COSTS, "currency", "cost_basis")}
                if outcome.get("allocation") != digest(charges):
                    reasons.add("missing allocation receipt")
                    row = dict(row, ordinary_cost=None)
                row = dict(row, recurrence=outcome.get("recurrence"), independent=outcome.get("independent"))
            elapsed = outcome["elapsed_seconds"]
            checked = dict(row, verified_success=outcome["verified"], elapsed_seconds=elapsed,
                           first_pass=outcome.get("first_pass"),
                           seconds_to_first_verified_success=elapsed if outcome["verified"] else None,
                           ordinary_cost=_money(row, period, reasons))
            # Distinct event IDs for one goal revision cannot create two trials.
            seen[outcome["id"]].append((period, checked))
    for observations in seen.values():
        period, row = observations[0]
        if any(other != observations[0] for other in observations[1:]):
            reasons.add("conflicting receipt reuse")
            for side, conflict in observations:
                clean[side].append(dict(id=conflict["id"], ordinary=False))
        else:
            clean[period].append(row)
    if reasons:
        # Keep usable measurements but never certify a comparison with omissions.
        clean["measurements"] = {}
    effect = _effect_review(clean, scope)
    later = effect["later"]
    if any(entry["reason"] in ("conflicting observations", "observation appears in both periods")
           for entry in effect["excluded"]):
        reasons.add("conflicting exposure IDs")
    reasons.update(effect["missing"])
    if later["recurrences"]:
        reasons.add("recurrence")
    if later["known_success_results"] > later["verified_successes"]:
        reasons.add("failed later check")
    comparisons = effect["comparisons"]
    assessment = comparisons.get("assessment", {})
    if assessment.get("reasons") or not any(assessment.get("axes", {}).values()):
        reasons.add("comparison lacks evidence of benefit")
    return dict(source, effect_review=clean, follow_up=dict(
        decision="REVIEW" if reasons else "KEEP_OBSERVING", reuse_invalidated=bool(reasons),
        reasons=sorted(reasons), net_cost_per_exposure=comparisons.get("cost_per_exposure"),
        later_exposures=later["exposures"], recurrences=later["recurrences"],
        recurrence_rate=effect["recurrence_rate"]))
