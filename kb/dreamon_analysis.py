"""Deterministic analysis of consolidated DreamOn evidence.

Callers enforce eligibility, freshness, privacy and budgets. This module reads
only the supplied records and never dispatches work or grants authority.
"""
from collections import defaultdict
from copy import deepcopy
from math import isfinite


SCOPE_FIELDS = (
    "discipline", "operation", "units", "conditions", "timing",
    "protocol_revision", "requirement", "dependencies",
)
CAUSE_STEPS = (
    "knowledge", "inventory", "access", "configuration", "retrieval",
    "selection", "calculation", "tool", "execution", "interpretation", "delivery",
)
PROPOSAL_FIELDS = (
    "baseline", "expected_gain", "implementation_cost", "verification_cost",
    "protected_behavior", "counterexample", "independent_check", "recovery",
)
RISK_TYPES = ("correctness", "authority", "privacy", "recovery")
EXPENSE_FIELDS = ("currency", "basis")


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _provided(value):
    return value is not None and value != "" and value != [] and value != {}


def _number(value):
    if type(value) is int or (type(value) is float and isfinite(value)):
        return value
    return None


def _nonnegative(value):
    amount = _number(value)
    return amount if amount is not None and amount >= 0 else None


def _compare_scope(first, second, fields=SCOPE_FIELDS):
    first, second = _mapping(first), _mapping(second)
    # Optional constraints become mandatory as soon as either source names them.
    fields = (*fields, *(key for key in ("tolerances", "tolerance", "stage", "witness",
                                         "source_revision", "policy", "expiry", "method", "protocol",
                                         "object", "edition", "time_basis", "operating_conditions")
                         if key not in fields and (key in first or key in second)))
    missing = [key for key in fields if not all(_provided(scope.get(key)) for scope in (first, second))]
    changed = [key for key in fields if key not in missing and first[key] != second[key]]
    return dict(result="DIFFERENT" if changed else "UNKNOWN" if missing else "MATCH",
                missing=missing, changed=changed)


def _cost_basis(record):
    expense = _mapping(record.get("avoidable_expenditure"))
    qualifiers = tuple(expense.get(key) for key in EXPENSE_FIELDS)
    if _number(expense.get("amount")) is not None and all(isinstance(value, str) and value for value in qualifiers):
        return qualifiers
    return None


def _rank_factors(record):
    risks = record.get("risk", [])
    if isinstance(risks, str):
        risks = [risks]
    risks = [risk for risk in RISK_TYPES if isinstance(risks, list) and risk in risks]
    serious = record.get("severity") in ("critical", "serious", "severe")
    return dict(
        risk=risks,
        serious=serious,
        priority=_number(record.get("priority")),
        occurrences=_nonnegative(record.get("occurrences")),
        comparable_expenditure=False,
    )


def _rank_prefix(finding):
    factors = finding["ranking"]
    return (
        not (factors["risk"] or factors["serious"]),
        not factors["serious"],
        -(factors["priority"] or 0),
    )


def _perform_ranking(findings):
    findings.sort(key=lambda row: (*_rank_prefix(row), -(row["ranking"]["occurrences"] or 0), str(row.get("id"))))
    comparable = defaultdict(list)
    for position, row in enumerate(findings):
        if (basis := _cost_basis(row)) is not None:
            comparable[_rank_prefix(row), basis].append(position)
    for positions in comparable.values():
        if len(positions) < 2:
            continue
        rows = sorted((findings[position] for position in positions),
                      key=lambda row: -row["avoidable_expenditure"]["amount"])
        for position, row in zip(positions, rows):
            row["ranking"]["comparable_expenditure"] = True
            findings[position] = row
    return findings


def _context_review(context):
    context = _mapping(context)
    if not context:
        return None
    if context.get("mandatory_repeat") is True or context.get("independent_check") is True:
        return dict(result="REQUIRED_REPEAT", missing=[], changed=[])
    fields = (*SCOPE_FIELDS, "policy", "expiry", "source_revision", "stage")
    comparison = _compare_scope(context.get("previous"), context.get("current"), fields)
    if comparison["result"] == "MATCH":
        comparison["result"] = "REVIEW_REPEAT" if context.get("repeat_evidence") else "UNKNOWN"
        if comparison["result"] == "UNKNOWN":
            comparison["missing"].append("repeat_evidence")
    return comparison


def _ordinary_observations(values, scope, correction_revision=None):
    """Count distinct ordinary exposures with evidence and matching requirements."""
    observations = {}
    conflicts = set()
    excluded = []
    for value in values if isinstance(values, list) else ():
        row = _mapping(value)
        ident = row.get("id")
        if not isinstance(ident, str) or not ident:
            excluded.append(dict(id=ident, reason="observation ID unavailable"))
            continue
        comparison = _compare_scope(scope, row.get("scope"))
        if row.get("ordinary") is not True:
            excluded.append(dict(id=ident, reason="ordinary use unavailable"))
        elif comparison["result"] != "MATCH":
            excluded.append(dict(id=ident, reason="scope comparison", **comparison))
        elif correction_revision is not None and row.get("correction_revision") != correction_revision:
            excluded.append(dict(id=ident, reason="correction revision differs"))
        elif not row.get("evidence"):
            excluded.append(dict(id=ident, reason="evidence unavailable"))
        elif ident in observations and observations[ident] != row:
            conflicts.add(ident)
        else:
            observations[ident] = row
    for ident in sorted(conflicts):
        del observations[ident]
        excluded.append(dict(id=ident, reason="conflicting observations"))
    return observations, excluded


def _total(rows, field):
    values = [_nonnegative(row.get(field)) for row in rows]
    if values and all(value is not None for value in values):
        return sum(values)
    return None


def _counts(rows):
    return dict(exposures=len(rows), verified_successes=sum(row.get("verified_success") is True for row in rows),
                known_success_results=sum(type(row.get("verified_success")) is bool for row in rows),
                recurrences=sum(row.get("recurrence") is True for row in rows),
                known_recurrence_results=sum(type(row.get("recurrence")) is bool for row in rows))


def _effect_review(review, scope):
    review = _mapping(review)
    if not review:
        return None
    revision = review.get("correction_revision")
    before, excluded_before = _ordinary_observations(review.get("baseline"), scope)
    after, excluded_after = _ordinary_observations(review.get("later"), scope, revision)
    overlap = set(before) & set(after)
    for ident in sorted(overlap):
        del before[ident], after[ident]
        excluded_after.append(dict(id=ident, reason="observation appears in both periods"))
    first, later = list(before.values()), list(after.values())
    first_counts, later_counts = _counts(first), _counts(later)
    missing = []
    comparisons = {}
    if not revision:
        missing.append("correction_revision")
    if not first:
        missing.append("baseline ordinary exposure")
    if not later:
        missing.append("later ordinary exposure")
    if any(counts["known_success_results"] != counts["exposures"] for counts in (first_counts, later_counts)):
        missing.append("verified success results")
    if later_counts["known_recurrence_results"] != len(later):
        missing.append("later recurrence results")
    costs = {field: _total(later, field) for field in ("monitoring_cost", "verification_cost", "repair_cost")}
    missing.extend(field for field, amount in costs.items() if amount is None)
    if first and later and revision:
        if all(counts["known_success_results"] == counts["exposures"] for counts in (first_counts, later_counts)):
            comparisons["success_rate"] = dict(baseline=first_counts["verified_successes"] / len(first),
                                              later=later_counts["verified_successes"] / len(later))
        elapsed = [_total(rows, "elapsed_seconds") for rows in (first, later)]
        if all(value is not None for value in elapsed):
            comparisons["seconds_per_exposure"] = dict(baseline=elapsed[0] / len(first), later=elapsed[1] / len(later))
        else:
            missing.append("elapsed_seconds")
        currency = first[0].get("currency")
        if isinstance(currency, str) and currency and all(row.get("currency") == currency for row in first + later):
            baseline_cost, later_cost = (_total(rows, "ordinary_cost") for rows in (first, later))
            if baseline_cost is not None and later_cost is not None and all(value is not None for value in costs.values()):
                comparisons["cost_per_exposure"] = dict(
                    currency=currency, baseline=baseline_cost / len(first),
                    later=(later_cost + sum(costs.values())) / len(later),
                )
            else:
                missing.append("complete cost attribution")
        else:
            missing.append("comparable cost currency")
    # Include failed exposures in the numerator. Do not equate time per attempt
    # with time to a first verified result for an individual goal.
    if "success_rate" in comparisons and all(bucket["verified_successes"] for bucket in (first_counts, later_counts)):
        for name, result in (("cost_per_exposure", "cost_per_verified_success"),
                             ("seconds_per_exposure", "seconds_per_verified_success")):
            if name in comparisons:
                pair = comparisons[name]
                comparisons[result] = dict(pair, **{
                    period: pair[period] / comparisons["success_rate"][period] for period in ("baseline", "later")
                })
    if "success_rate" in comparisons:
        quality = comparisons["success_rate"]
        price = comparisons.get("cost_per_exposure")
        same_cost = price is not None and price["later"] == price["baseline"]
        same_success = quality["later"] == quality["baseline"]
        success_times = {}
        for label, rows in (("baseline", first), ("later", later)):
            verified = [row for row in rows if row["verified_success"]]
            total = _total(verified, "seconds_to_first_verified_success")
            if total is not None:
                success_times[label] = total / len(verified)
        if len(success_times) == 2:
            comparisons["seconds_to_first_verified_success"] = success_times
        elapsed = comparisons.get("seconds_per_exposure")
        same_time = elapsed is not None and elapsed["later"] == elapsed["baseline"]
        unit_cost = comparisons.get("cost_per_verified_success")
        comparisons["axes"] = dict(
            faster_at_equal_cost_and_success=(
                success_times["later"] < success_times["baseline"]
                if len(success_times) == 2 and same_success and same_cost else None),
            cheaper_at_equal_success=(
                unit_cost["later"] < unit_cost["baseline"] if same_success and unit_cost else None),
            more_success_at_equal_cost_or_time=(
                quality["later"] > quality["baseline"] if same_time or same_cost else None))
    return dict(
        baseline=first_counts, later=later_counts,
        baseline_ids=list(before), later_ids=list(after), excluded=excluded_before + excluded_after,
        recurrence_rate=(
            later_counts["recurrences"] / len(later)
            if revision and later and later_counts["known_recurrence_results"] == len(later)
            else None
        ),
        comparisons=comparisons, missing=missing,
        next_cause=review.get("next_cause") if revision and later_counts["recurrences"] else None,
    )


def rank_inputs(records: list[dict]) -> list[dict]:
    """Order eligible inputs without copying, investigating or modifying their records."""
    sortable = [
        dict(row, ranking=_rank_factors(row), original=row)
        for row in records if isinstance(row, dict) and row.get("eligible") is not False
    ]
    return [row["original"] for row in _perform_ranking(sortable)]


def analyse(records: list[dict]) -> list[dict]:
    """Rank consolidated findings while preserving record IDs and original evidence."""
    findings = []
    for record in records:
        if not isinstance(record, dict) or record.get("eligible") is False:
            continue
        row = deepcopy(record)
        missing = [key for key in ("id", "evidence") if not row.get(key)]
        if "avoidable_expenditure" in row and _cost_basis(row) is None:
            missing.append("comparable avoidable expenditure")
        row["ranking"] = _rank_factors(row)
        row["analysis_coverage"] = dict(information="INCOMPLETE" if missing else "COMPLETE", missing=missing)
        row["context_review"] = _context_review(row.get("context_retrieval"))
        row["ordinary_effect"] = _effect_review(row.get("effect_review"), row.get("scope"))
        findings.append(row)
    return _perform_ranking(findings)


def _supported_cause(investigation):
    """Return the first evidenced failure whose earlier checks all passed."""
    checks = _mapping(investigation.get("checks"))
    decisions = []
    for step in CAUSE_STEPS:
        value = _mapping(checks.get(step))
        result = value.get("result") if value.get("evidence") else None
        if result == "FAIL" and all(earlier["result"] == "PASS" for earlier in decisions):
            decisions.append(dict(step=step, result=result, evidence=value["evidence"]))
            return step, decisions
        decisions.append(dict(step=step, result=result, evidence=value.get("evidence")))
    return None, decisions


def _transfer_review(transfer, target):
    transfer = _mapping(transfer)
    if not transfer:
        return None
    comparison = _compare_scope(transfer.get("source_scope"), target)
    if comparison["result"] == "DIFFERENT":
        return dict(comparison, status="UNSUPPORTED")
    if not transfer.get("evidence"):
        comparison["missing"].append("transfer evidence")
    status = "REVIEW" if not comparison["missing"] else "UNKNOWN"
    return dict(comparison, status=status, generalization="OPEN")


def _scoped_proposal(proposals, scope, cause):
    if cause is None or not isinstance(proposals, list):
        return None
    matches = [
        item for item in proposals
        if isinstance(item, dict) and item.get("id") and item.get("evidence")
        and item.get("cause") == cause and _compare_scope(item.get("scope"), scope)["result"] == "MATCH"
    ]
    return matches[0] if len(matches) == 1 else None


def propose(findings: list[dict]) -> list[dict]:
    """Prepare review records from the supplied findings without an effect."""
    proposals = []
    for finding in findings:
        row = deepcopy(finding)
        investigation = _mapping(row.get("investigation"))
        cause, checks = _supported_cause(investigation)
        scope = row.get("scope")
        scope_check = _compare_scope(scope, scope)
        transfer = _transfer_review(row.get("transfer"), scope)
        reused = _scoped_proposal(investigation.get("prior_proposals"), scope, cause)
        remedy = _mapping(investigation.get("remedy"))
        missing = [f"scope.{field}" for field in scope_check["missing"]]
        missing.extend(field for field in PROPOSAL_FIELDS if not _provided(remedy.get(field)))
        if not cause:
            missing.append("first evidenced incorrect decision")
        if not row.get("evidence"):
            missing.append("finding evidence")
        if not investigation.get("alternatives"):
            missing.append("alternative remedies")
        if transfer and transfer["status"] != "REVIEW":
            missing.append("applicable transfer evidence")
        contradictions = investigation.get("contradictions") or [
            check for check in checks if check["result"] == "CONFLICT"
        ]
        row["proposal"] = dict(
            status="REVIEW" if not missing and not contradictions else "OPEN",
            authority="NONE", first_cause=cause, cause_checks=checks,
            open_causes=[] if cause else [check["step"] for check in checks if check["result"] != "PASS"],
            source_claims=investigation.get("source_claims"),
            reasoning=investigation.get("reasoning"), contradictions=contradictions, transfer=transfer,
            reused_proposal=reused, remedy=remedy,
            alternatives=["leave behavior unchanged", *(investigation.get("alternatives") or [])]
            if isinstance(investigation.get("alternatives"), list) else ["leave behavior unchanged"],
            missing=missing,
        )
        proposals.append(row)
    return proposals
