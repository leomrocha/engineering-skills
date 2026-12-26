"""Deterministic analysis of consolidated DreamOn evidence.

Callers enforce eligibility, freshness, privacy and budgets. This module reads
only the supplied records and never dispatches work or grants authority.
"""
from collections import defaultdict
from copy import deepcopy
from math import isfinite

if __package__:
    from . import goal_comparison
else:
    import goal_comparison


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
REMEDY_SCOPE = ("component", "requirement", "revision", "conditions")


OBSERVATION_CONSTRAINTS = (*SCOPE_FIELDS, "tolerances", "tolerance", "stage", "witness", "source_revision",
                "policy", "expiry", "method", "protocol", "object", "edition", "time_basis",
                "operating_conditions")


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
    fields = (*fields, *(key for key in OBSERVATION_CONSTRAINTS if key not in fields and (key in first or key in second)))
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
    if __package__:
        from .wave_metrics import reliability
    else:
        from wave_metrics import reliability
    return dict(reliability=reliability(rows), exposures=len(rows), verified_successes=sum(row.get("verified_success") is True for row in rows),
                known_success_results=sum(type(row.get("verified_success")) is bool for row in rows),
                recurrences=sum(row.get("recurrence") is True for row in rows),
                known_recurrence_results=sum(type(row.get("recurrence")) is bool for row in rows))


def _period(summary, rows, counts, comparisons, label, excluded):
    # Link assessment inputs to actual exposures. A supplied summary cannot
    # create successful goals or silently remove failed work.
    side = dict(_mapping(summary))
    for key in ("independent_trials", "consistent_correct", "trial_ids", "repeatability_source"):
        side.pop(key, None)
    population = [row.get("goal_id") for row in rows]
    valid = all(isinstance(goal, str) and goal for goal in population)
    complete = valid and not excluded and side.get("outcome_coverage_complete") is True
    verified = [row for row in rows if row.get("verified_success") is True]
    actual = [row.get("goal_id") for row in verified]
    for key, ids in (("goal_population", population), ("successful_population", actual)):
        supplied = side.get(key)
        if supplied is not None and (not valid or not isinstance(supplied, list)
                                     or sorted(ids) != sorted(supplied, key=str)):
            complete = False
    if "verified_goals" in side and side["verified_goals"] != len(verified):
        complete = False
    side.update(goal_population=population, successful_population=actual,
                outcome_coverage_complete=complete and len(rows) == side.get("eligible_goals"),
                verified_goals=len(verified), success_rate=comparisons["success_rate"][label],
                elapsed_seconds=comparisons.get("seconds_per_exposure", {}).get(label),
                seconds_to_success=comparisons.get("seconds_to_first_verified_success", {}).get(label))
    price = comparisons.get("cost_per_exposure")
    if price and (("unit" in side and side["unit"] != price["currency"])
                  or ("cost" in side and (_nonnegative(side["cost"]) is None
                      or side["cost"] / len(rows) != price[label]))):
        price = None
    side["unit"] = price.get("currency") if price else None
    side["cost"] = side.get("cost", price[label] * len(rows)) if price else None
    repeat = counts["reliability"]
    if (repeat["all_correct_fraction"] is not None and repeat["occasions"] == len(rows)
            and repeat["required_k"] == _mapping(side.get("context")).get("required_k")):
        side.update(independent_trials=repeat["complete_groups"], consistent_correct=repeat["all_correct"],
                    trial_ids=sorted({row["case_id"] for row in rows}), repeatability_source=side.get("source"))
    if not all(isinstance(row.get("evidence"), list) and row.get("check_receipt")
               and row["check_receipt"] in row["evidence"] for row in verified):
        side["quality_pass"] = False
    return side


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
        success_times = {}
        for label, rows in (("baseline", first), ("later", later)):
            verified = [row for row in rows if row["verified_success"]]
            total = _total(verified, "seconds_to_first_verified_success")
            if total is not None:
                success_times[label] = total / len(verified)
        if len(success_times) == 2:
            comparisons["seconds_to_first_verified_success"] = success_times
        evidence = _mapping(review.get("measurements"))
        assessment = goal_comparison.assess(
            _period(evidence.get("baseline"), first, first_counts, comparisons, "baseline", excluded_before),
            _period(evidence.get("later"), later, later_counts, comparisons, "later", excluded_after),
            review.get("comparison_policy"))
        comparisons.update(assessment=assessment, assessment_version=goal_comparison.VERSION, axes=assessment["axes"])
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


def _observation_disposition(observation):
    """Review structured local evidence without exporting source or remedy text."""
    scope = _mapping(observation.get("scope"))
    source = _mapping(observation.get("source"))
    remedy = _mapping(observation.get("prior_remedy"))
    claim = _provided(remedy.get("claim"))
    scope_check = _compare_scope(scope, scope, REMEDY_SCOPE)
    remedy_scope = _compare_scope(scope, remedy.get("scope"), REMEDY_SCOPE) if claim else None
    checks = []
    receipts = observation.get("verification_receipts")
    for value in receipts if isinstance(receipts, list) else ():
        receipt = _mapping(value)
        if not receipt.get("evidence"):
            continue
        comparison = _compare_scope(scope, receipt.get("scope"), REMEDY_SCOPE)
        if claim and remedy_scope["result"] == "MATCH":
            remedy_comparison = _compare_scope(remedy.get("scope"), receipt.get("scope"), REMEDY_SCOPE)
            if remedy_comparison["result"] != "MATCH" and comparison["result"] == "MATCH":
                comparison = remedy_comparison
        check = dict(comparison, outcome=receipt.get("result") if receipt.get("result") in
                     ("PASS", "FAIL", "CONFLICT", "INCONCLUSIVE", "UNKNOWN") else None)
        check["authenticated"] = receipt.get("authenticated") is True
        if check not in checks:
            checks.append(check)

    outcomes = {check["outcome"] for check in checks if check["result"] == "MATCH"}
    verified = any(check["authenticated"] and check["result"] == "MATCH" and check["outcome"] == "PASS"
                   for check in checks)
    missing = scope_check["missing"]
    if observation.get("scope_conflicts"):
        disposition, reason = "CONFLICT", "The source and review disagree on the observation scope."
        next_fact = "resolve conflicting scope"
    elif "CONFLICT" in outcomes or {"PASS", "FAIL"} <= outcomes:
        disposition, reason = "CONFLICT", "Applicable verification receipts report conflicting results."
        next_fact = "resolve conflicting verification results"
    elif claim and remedy_scope["result"] == "MATCH" and verified:
        disposition, reason = "VERIFIED_REMEDY", "An applicable verification receipt supports the reported remedy."
        next_fact = None
    elif claim:
        disposition, reason = "CLAIMED_REMEDY", "The source reports a remedy without applicable passing verification."
        if missing:
            next_fact = missing[0]
        elif remedy_scope["changed"]:
            next_fact = "remedy scope agreement"
        elif remedy_scope["missing"]:
            next_fact = "remedy scope." + remedy_scope["missing"][0]
        elif "FAIL" in outcomes:
            next_fact = "explain failed verification"
        else:
            next_fact = "applicable passing verification"
    elif observation.get("evidence") and _provided(observation.get("reported_cause")):
        disposition, reason = "NO_REMEDY", "The source reports a cause and supplies no remedy."
        next_fact = missing[0] if missing else "check the reported cause"
    else:
        disposition, reason = "UNRESOLVED", "The observation lacks a supported account of the failure."
        next_fact = "observation evidence" if not observation.get("evidence") else "reported cause"
    return dict(observation_id=observation.get("id"), observation_index=source.get("observation_index"),
                disposition=disposition,
                reason=reason, component=scope.get("component"), next_fact=next_fact, authority="NONE",
                has_source_statement=_provided(observation.get("statement")),
                has_reported_cause=_provided(observation.get("reported_cause")),
                has_observation_evidence=_provided(observation.get("evidence")),
                verification_scope_checks=checks)


def _observation_dispositions(record):
    observations = record.get("observations")
    return [_observation_disposition(observation) for observation in observations
            if isinstance(observation, dict)] if isinstance(observations, list) else []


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
        row["observation_dispositions"] = _observation_dispositions(row)
        findings.append(row)
    return _perform_ranking(findings)


def _supported_cause(investigation):
    """Return the first evidenced failure whose earlier checks all passed."""
    checks = _mapping(investigation.get("checks"))
    decisions = []
    for step in CAUSE_STEPS:
        value = _mapping(checks.get(step))
        evidence = value.get("evidence")
        decisions.append(dict(step=step, result=value.get("result") if evidence else None, evidence=evidence))
    first_nonpass = next((check for check in decisions if check["result"] != "PASS"), {})
    cause = first_nonpass.get("step") if first_nonpass.get("result") == "FAIL" else None
    return cause, decisions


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
        supplied = investigation.get("contradictions")
        contradictions = list(supplied) if isinstance(supplied, list) else [supplied] if supplied else []
        contradictions.extend(check for check in checks if check["result"] == "CONFLICT")
        dispositions = _observation_dispositions(row)
        row["observation_dispositions"] = dispositions
        if row.get("journal_links"):
            if not remedy.get("risk"):
                missing.append("risk")
            if row.get("occurrences", 0) < row["minimum_occurrences"]:
                missing.append("independent occurrence of the same scoped issue")
            if not isinstance(scope, dict) or any(entry["scope"] != scope for entry in row["observations"]):
                missing.append("matching observation scope")
        if row.get("observation_gaps"):
            missing.append("owned observation evidence")
        if dispositions:
            if all(item["disposition"] == "VERIFIED_REMEDY" for item in dispositions):
                missing.append("new work beyond verified remedies")
            elif any(item["disposition"] in ("CONFLICT", "CLAIMED_REMEDY", "UNRESOLVED")
                     for item in dispositions):
                missing.append("observation evidence review")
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
