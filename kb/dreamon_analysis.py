"""Deterministic analysis of consolidated DreamOn evidence.

Callers enforce eligibility, freshness, privacy and budgets. This module reads
only the supplied records and never dispatches work or grants authority.
"""
from collections import defaultdict
from copy import deepcopy
import json
from math import isfinite
import re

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
    "protected_behavior", "counterexample", "independent_check", "recovery",
)
# One definition for each item that `propose` can report as missing. `field` names the item in a helper answer.
# An item without a field needs a record that only the named producer writes.
MISSING_ITEMS = {
    "effect scope": dict(field="scope", definition=(
        "The component that the effect concerns, with the requirement, the revision and the conditions when a source "
        "gives them."), value="an object with one or more of the keys component, requirement, revision, conditions"),
    "protected_behavior": dict(field="protected_behavior", definition=(
        "The behavior that works now and that a correction must keep."), value="a text"),
    "counterexample": dict(field="counterexample", definition=(
        "One concrete input or state for which the proposed correction or the stated cause gives a wrong result."),
        value="a text"),
    "independent_check": dict(field="independent_check", definition=(
        "A test, a command or a measurement that shows the failure before a correction and its absence after it, and "
        "that the author of the correction did not write for the correction."), value="a text"),
    "recovery": dict(field="recovery", definition=(
        "The action that restores the last valid state when the correction fails."), value="a text"),
    "first evidenced incorrect decision": dict(field="first_cause", definition=(
        "The earliest step whose result is wrong while the results of the steps before it are right."),
        value="an object with step, one of " + ", ".join(CAUSE_STEPS) + ", and text, the wrong decision"),
    "first-cause effect comparison": dict(field="first_cause_comparison", definition=(
        "Current source evidence comparing the failed operation, input, required output, observed result, "
        "protected behavior and proposed effect for the applicable first-cause claims."),
        value="the exact source JSON object with target, cases keyed by claim digest, and either patch_sha256 or commit and checkpoint"),
    "finding evidence": dict(producer="the program that writes the finding", definition=(
        "One record reference that shows the failure.")),
    "finding identifier": dict(producer="the program that writes the finding", definition="The ID of the finding."),
    "valid alternative remedies": dict(producer="the investigation file", definition=(
        "A list of the other possible remedies.")),
    "applicable transfer evidence": dict(producer="the investigation file", definition=(
        "Evidence that a remedy of another scope applies to this scope.")),
    "matching observation scope": dict(producer="the observation review", definition=(
        "One equal scope for the finding and for each of its journal observations.")),
    "complete observation constraints": dict(producer="the observation review", definition=(
        "Readable scope constraints for each journal observation that the correction depends on.")),
    "owned observation evidence": dict(producer="the owner journal", definition=(
        "The journal revision of this project, user and session that each log reference names.")),
    "new work beyond verified remedies": dict(producer="the owner check journal", definition=(
        "A failure that no verified remedy covers.")),
    "observation evidence review": dict(producer="the owner check journal", definition=(
        "A registered check with a result for each observation.")),
    "valid observation review": dict(producer="the investigation file", definition=(
        "A revision-matched review of the affected observation with a readable evidence locator.")),
}
RECORDED_CAUSE = "recorded_first_failing_step"
RISK_TYPES = ("correctness", "safety", "authority", "privacy", "recovery")
EXPENSE_FIELDS = ("currency", "basis")
REMEDY_SCOPE = ("component", "requirement", "revision", "conditions")


OBSERVATION_CONSTRAINTS = (*SCOPE_FIELDS, "tolerances", "tolerance", "stage", "witness", "source_revision",
                "policy", "expiry", "method", "protocol", "object", "edition", "time_basis",
                "operating_conditions", "constraints")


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


def _cost_basis(record, field="avoidable_expenditure"):
    expense = _mapping(record.get(field))
    qualifiers = tuple(expense.get(key) for key in EXPENSE_FIELDS)
    if _nonnegative(expense.get("amount")) is not None and all(
            isinstance(value, str) and value.strip() for value in qualifiers):
        return qualifiers
    return None


def _comparison_values(record):
    """Use one compatible set of measures. A smaller intervention costs less."""
    values = {}
    missing = []
    for field in ("avoidable_expenditure", "intervention_cost"):
        if field in record:
            if _cost_basis(record, field):
                values[field] = record[field]["amount"]
            else:
                missing.append(field)
    for field in ("avoidable_delay_seconds", "verified_success_rate", "repeatability_rate", "exposures"):
        if field not in record:
            continue
        value = _nonnegative(record[field])
        if (value is None or (field.endswith("_rate") and value > 1)
                or (field == "exposures" and type(value) is not int)):
            missing.append(field)
        else:
            values[field] = value
    return values, missing


LEVEL_ORDER = ("critical", "high", None, "medium", "low")      # None is a bug without a level.


def level_place(level):
    return LEVEL_ORDER.index(level if level in LEVEL_ORDER else None)


def _rank_factors(record):
    risks = record.get("risk", [])
    if isinstance(risks, str):
        risks = [risks]
    risks = [risk for risk in RISK_TYPES if isinstance(risks, list) and risk in risks]
    serious = record.get("severity") in ("critical", "serious", "severe")
    interrupted = (record.get("interrupted_effect") is True
                   or record.get("effect_state") in ("INTERRUPTED", "UNCERTAIN"))
    values, missing = _comparison_values(record)
    return dict(
        interrupted_effect=interrupted,
        risk=risks,
        values=values,
        invalid_measures=missing,
        comparison="NO_COMPARABLE_PEER",
        valid_exception=record.get("valid_exception") is True,
        serious=serious,
        level=record.get("bug_level") if record.get("bug_level") in LEVEL_ORDER else None,
        findings=_nonnegative(record.get("bug_findings")),
        priority=_number(record.get("priority")),
        occurrences=_nonnegative(record.get("occurrences")),
        comparable_expenditure=False,
    )


def _rank_prefix(finding):
    """An interrupted effect first, then the level of the bug. Bugs without a level keep the order of their risk."""
    factors = finding["ranking"]
    if factors["level"]:
        return not factors["interrupted_effect"], level_place(factors["level"]), False, False, 0
    return (
        not factors["interrupted_effect"], level_place(None),
        not (factors["risk"] or factors["serious"]),
        not factors["serious"],
        -(factors["priority"] or 0),
    )


def _perform_ranking(findings):
    def count(row):
        factors = row["ranking"]
        return max(factors["occurrences"] or 0, factors["findings"] or 0)

    findings.sort(key=lambda row: (*_rank_prefix(row), -count(row), str(row.get("id"))))
    comparable = defaultdict(list)
    for position, row in enumerate(findings):
        factors = row["ranking"]
        scope = row.get("scope")
        if not factors["values"] or factors["invalid_measures"] or not row.get("evidence"):
            continue
        if _compare_scope(scope, scope)["result"] != "MATCH":
            factors["comparison"] = "INCOMPLETE_SCOPE"
            continue
        key = (_rank_prefix(row), json.dumps(scope, sort_keys=True), tuple(factors["values"]),
               _cost_basis(row), _cost_basis(row, "intervention_cost"))
        comparable[key].append(position)

    for positions in comparable.values():
        if len(positions) < 2:
            continue
        # A monotone order exists only when every axis agrees, including ties.
        # Otherwise retain the queue order and surface the competing objectives.
        def order(row):
            return tuple(value if field == "intervention_cost" else -value
                         for field, value in row["ranking"]["values"].items())

        peers = [findings[position] for position in positions]
        rows = sorted(peers, key=order)
        conflict = any(any(a > b for a, b in zip(order(left), order(right)))
                       for left, right in zip(rows, rows[1:]))
        for position, row in zip(positions, peers if conflict else rows):
            factors = row["ranking"]
            factors["comparable_expenditure"] = "avoidable_expenditure" in factors["values"]
            factors["comparison"] = "TRADE_OFF" if conflict else "CONSISTENT_ORDER"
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


def rank_inputs(records: list[dict], *, include_ranking=False) -> list[dict]:
    """Return original eligible inputs or shallow copies with queue comparison evidence."""
    sortable = [
        dict(row, ranking=_rank_factors(row), original=row)
        for row in records if isinstance(row, dict) and row.get("eligible") is not False
    ]
    return [dict(row["original"], ranking=row["ranking"]) if include_ranking else row["original"]
            for row in _perform_ranking(sortable)]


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
        props = _mapping(receipt.get("properties"))
        check["properties"] = props
        check["verified"] = bool(props and props.get("origin") == "software_checks.observe"
            and props.get("origin_verification") == "owner registration"
            and props.get("integrity_verification") == "registration and execution digests"
            and props.get("applicability") == "MATCH" and props.get("revision_compatibility") is True
            and props.get("completeness") == "COMPLETE" and props.get("traceability")
            and receipt["evidence"] == [props["traceability"]]
            and receipt.get("observation_id") == observation.get("id")
            and props.get("verification_result") == check["outcome"])
        if check not in checks:
            checks.append(check)

    outcomes = {check["outcome"] for check in checks if check["result"] == "MATCH"}
    verified = any(check["verified"] and check["result"] == "MATCH" and check["outcome"] == "PASS"
                   for check in checks)
    missing = scope_check["missing"]
    missing.extend(observation.get("unknown_scope_constraints") or ())
    if observation.get("scope_conflicts"):
        disposition, reason = "CONFLICT", "The observation scope has conflicting evidence."
        next_fact = "resolve conflicting scope"
    elif "CONFLICT" in outcomes or {"PASS", "FAIL"} <= outcomes:
        disposition, reason = "CONFLICT", "Applicable verification receipts report conflicting results."
        next_fact = "resolve conflicting verification results"
    elif claim and remedy_scope["result"] == "MATCH" and verified and not missing:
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
    dependencies = investigation.get("dependencies")
    if type(dependencies) is dict:
        decisions = []
        def supported(step, path):
            row = _mapping(checks.get(step))
            parents = dependencies.get(step)
            return (step not in path and isinstance(parents, list) and row.get("evidence")
                    and all(isinstance(parent, str) and _mapping(checks.get(parent)).get("result") == "PASS"
                            and supported(parent, path | {step}) for parent in parents))
        for step, value in checks.items():
            value = _mapping(value)
            applies = value.get("applicability", "required")
            eligible = applies == "required" or (applies == "conditional" and value.get("applies") is True)
            result = value.get("result") if eligible and supported(step, set()) else None
            decisions.append(dict(step=step, result=result, evidence=value.get("evidence"),
                                  applicability=applies, reason=value.get("reason")))
        return next((d["step"] for d in decisions if d["result"] == "FAIL"), None), decisions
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


def describe_missing(missing):
    """Return each missing item with its definition, its answer field and the producer of an item without a field."""
    return [dict(item=name, **MISSING_ITEMS.get(name, dict(definition="No definition exists for this item.")))
            for name in missing]


def _scoped_proposals(proposals, scope, cause):
    if cause is None or not isinstance(proposals, list):
        return []
    matches = [
        item for item in proposals
        if isinstance(item, dict) and item.get("id") and item.get("evidence")
        and item.get("cause") == cause and _compare_scope(item.get("scope"), scope)["result"] == "MATCH"
    ]
    return matches


def _select_action(row, remedy, matches, missing, contradictions):
    requested = remedy.get("action", "REPAIR")
    if row.get("eligible") is False:
        return "NO_ACTION", "The finding falls outside the eligible queue."
    if _rank_factors(row)["interrupted_effect"]:
        return "NO_ACTION", "The runner must resolve the interrupted effect first."
    if row.get("valid_exception") is True:
        return "NO_ACTION", "The finding identifies a valid exception."
    if requested == "NO_ACTION":
        return "NO_ACTION", "The investigation recommends leaving the behavior unchanged."
    scope = _mapping(row.get("scope") or _mapping(row.get("investigation")).get("scope"))
    component = scope.get("component")
    files = [component] if isinstance(component, str) else []
    gaps = missing if requested != "REPAIR" else [name for name in missing if name not in ECONOMIC_FIELDS]
    disputed = (contradictions if requested != "REPAIR" else
                [item for item in contradictions if _material_conflict(item, "implement", row, files)])
    if gaps or disputed:
        return "NO_ACTION", "The investigation lacks evidence or contains contradictory results."
    for source in (row, *matches):
        review = _mapping(source.get("follow_up"))
        if review.get("reuse_invalidated") or review.get("decision") == "REVIEW":
            return "NO_ACTION", "Ordinary use requires review before reuse or a new effect."
    if row.get("transfer") is not None:
        return "NO_ACTION", "The owner must review transfer separately for the target scope."
    if requested not in ("REPAIR", "CONTROLLED_RESEARCH", "PROCEDURE_PROPOSAL", "REUSE"):
        return "NO_ACTION", "The remedy names an unsupported action."
    if len(matches) > 1:
        return "NO_ACTION", "Several prior proposals match the cause and scope."
    if matches:
        prior = matches[0]
        if (prior.get("contradictions") or prior.get("missing") or prior.get("eligible") is False
                or prior.get("status") in ("OPEN", "REJECTED", "STALE", "INVALID")):
            return "NO_ACTION", "The prior proposal lacks current evidence for reuse."
        return "REUSE", "One prior proposal covers the same cause and scope. Review it before new work."
    if requested == "REUSE":
        return "NO_ACTION", "No prior proposal matches this cause and scope."
    if requested == "CONTROLLED_RESEARCH":
        return requested, "The investigation requests research before changing the local behavior."
    if requested == "PROCEDURE_PROPOSAL":
        return requested, "The investigation requests a procedure review before any implementation."
    return "REPAIR", "The investigation supports a local remedy and identifies no matching prior proposal."


NEXT_OPERATIONS = {
    "compare_prior_remedy": "Compare the earlier remedy with the current finding",
    "design_local_correction": "Design a local correction and check the existing caller",
    "compare_callers": "Compare the reported operation with its predecessors",
    "locate_observation": "Locate the reported input and compare its expected and observed behavior",
    "keep_behavior": "Keep the behavior because the recorded exception or check supports it",
    "reconcile_effect": "Reconcile the existing effect before considering another",
    "outside_scope": "Keep the record outside the eligible proposal queue",
}


def _draft_claim(value, kind, sources=None):
    return dict(value=value, kind=kind, sources=sources)


def _draft_case(row, scope, investigation, remedy, cause, matches, missing, observation=None, disposition=None):
    """Keep the original claims and propose the first testable comparison."""
    observed = _mapping(observation)
    evidence = observed.get("evidence") if observation is not None else row.get("evidence")
    target = (observed.get("scope") if observation is not None else scope) or None
    symptom = (observed.get("statement") if observation is not None
               else row.get("text") or row.get("summary") or row.get("item"))
    prior = observed.get("prior_remedy") or (investigation.get("earlier_remedies") if observation is None else None)
    if observation is None and not prior:
        prior = matches or row.get("prior_remedy")
    exception = bool(row.get("valid_exception") and row.get("evidence") and investigation.get("reasoning"))
    reported_cause = (observed.get("reported_cause") if observation is not None else
                      _mapping(_mapping(investigation.get("reported_first_failure")).get("value")).get("text")
                      or row.get("cause"))
    cause = cause if observation is None else None
    if row.get("eligible") is False:
        operation = "outside_scope"
    elif _rank_factors(row)["interrupted_effect"]:
        operation = "reconcile_effect"
    elif exception or (disposition or {}).get("disposition") == "VERIFIED_REMEDY":
        operation = "keep_behavior"
    elif prior:
        operation = "compare_prior_remedy"
    elif cause and target:
        operation = "design_local_correction"
    elif target or reported_cause:
        operation = "compare_callers"
    else:
        operation = "locate_observation"
    if operation == "compare_prior_remedy":
        check = "Compare the same input through the original caller at the predecessor and the current revision."
        if isinstance(prior, list) and any(isinstance(item, dict) and item.get("test") for item in prior):
            check = dict(method=check, comparisons=[
                dict(test=item["test"], locator=item.get("test_locator"),
                     before=item["commit"] + "^", after=row.get("revision"))
                for item in prior if isinstance(item, dict) and item.get("test") and item.get("commit")],
                expected=dict(before="failure", after="pass"))
    elif operation == "design_local_correction":
        check = "Check that the reported input fails at the named operation and that an independent input still works."
    elif operation == "compare_callers":
        check = "Replay the reported input and compare the operation with the first predecessor whose result differs."
    elif operation == "locate_observation":
        check = "Read the original input and compare the recorded outcome with its requirement at the same revision."
    else:
        check = None
    if observation is not None:
        missing = [disposition["next_fact"]] if disposition and disposition.get("next_fact") else []
        remedy = _mapping(prior)
    alternatives = list(investigation["alternatives"]) if isinstance(investigation.get("alternatives"), list) else []
    if operation in ("compare_callers", "locate_observation") and not cause:
        alternatives += ["An earlier operation produced the wrong input.",
                         "The named operation handled a valid input incorrectly."]
    return dict(
        scope=target, recommendation=dict(operation=operation, text=NEXT_OPERATIONS[operation], kind="proposition"),
        symptom=_draft_claim(symptom, "source_statement", evidence),
        intended_result=_draft_claim(
            remedy.get("intended_result") or remedy.get("protected_behavior") or row.get("expected_behavior"),
            "source_statement", evidence),
        candidate_cause=_draft_claim(cause or reported_cause, "inference" if cause else "source_statement", evidence),
        remedy=_draft_claim(prior or remedy.get("change") or remedy.get("description"), "source_statement", evidence),
        protected_behavior=_draft_claim(remedy.get("protected_behavior"), "source_statement", evidence),
        counterexample=_draft_claim(remedy.get("counterexample"), "source_statement", evidence),
        test_design=_draft_claim(remedy.get("independent_check") or check, "proposition"),
        executed_checks=_draft_claim(
            disposition.get("verification_scope_checks") if disposition else None, "check_result"),
        recovery=_draft_claim(remedy.get("recovery"), "source_statement", evidence),
        alternatives=[_draft_claim(value, "proposition") for value in alternatives],
        unresolved=describe_missing(missing),
        next_check=_draft_claim(check, "proposition"),
    )


def _draft(row, scope, investigation, remedy, cause, matches, missing, dispositions):
    result = _draft_case(row, scope, investigation, remedy, cause, matches, missing)
    result.update(version=1, finding=row.get("id"), revision=row.get("revision"), authority="NONE",
                  source_claims=investigation.get("source_claims"))
    given = row.get("observations")
    observations = (item for item in (given if isinstance(given, list) else ()) if isinstance(item, dict))
    result["observations"] = [
        dict(_draft_case(row, scope, investigation, remedy, cause, matches, missing, item, disposition),
             observation_id=item.get("id"), source=item.get("source"), disposition=disposition["disposition"])
        for item, disposition in zip(observations, dispositions, strict=True)
    ]
    return result


EFFECT_OPERATIONS = ("permit_correction", "authorize", "implement", "verify_earlier")
ECONOMIC_FIELDS = {"cost", "price", "expense", "avoidable_expenditure", "intervention_cost", "currency", "billing_basis"}


def first_cause_effect_key(*, patch_sha256=None, commit=None, checkpoint=None):
    """Identify a candidate patch or an earlier commit and its actual parent."""
    if commit is None and checkpoint is None and isinstance(patch_sha256, str) and re.fullmatch(r"[a-f0-9]{64}", patch_sha256):
        return "patch:" + patch_sha256
    git_id = r"[a-f0-9]{40}|[a-f0-9]{64}"
    if patch_sha256 is None and all(isinstance(value, str) and re.fullmatch(git_id, value) for value in (commit, checkpoint)):
        return f"commit:{commit}:{checkpoint}"
    return None


def _material_conflict(conflict, operation, row, files):
    if not isinstance(conflict, dict):
        return True
    fields = conflict.get("fields")
    if not fields and isinstance(conflict.get("field"), str):
        fields = [conflict["field"]]
    if isinstance(fields, list) and fields and all(isinstance(field, str) and field in ECONOMIC_FIELDS for field in fields):
        return operation == "claim_economic_benefit"
    applies = conflict.get("operations")
    if (isinstance(applies, list) and applies and all(item in (*EFFECT_OPERATIONS, "claim_economic_benefit")
                                                    for item in applies) and operation not in applies):
        return False
    target = conflict.get("target")
    if isinstance(target, dict):
        if target.get("finding") and row.get("id") and target["finding"] != row["id"]:
            return False
        if target.get("revision") and row.get("revision") and target["revision"] != row["revision"]:
            return False
        if target.get("file") and files and target["file"] not in files:
            return False
    return True


def operation_assessment(row, proposal, operation, *, scoped=False, files=(), patch_sha256=None, patch_checks=None,
                         earlier_commit=None, earlier_base=None):
    """Assess one operation against the current finding without granting an effect."""
    scope = row.get("scope") or _mapping(row.get("investigation")).get("scope")
    component = _mapping(scope).get("component")
    files = files or ([component] if isinstance(component, str) else [])
    target = dict(area=row.get("area"), finding=row.get("id"), revision=row.get("revision"), scope=scope,
                  files=list(files))
    checks = []
    if patch_sha256:
        target["patch_sha256"] = patch_sha256
    if earlier_commit:
        target.update(commit=earlier_commit, checkpoint=earlier_base)

    def check(prerequisite, result, source, consequence, recovery, missing=None):
        checks.append(dict(prerequisite=prerequisite, source=source, condition=target, result=result,
                           information="INCOMPLETE" if missing else "COMPLETE", validity="NO_DATE_IN_SOURCE",
                           missing=missing, consequence=consequence, recovery=recovery))

    investigation = _mapping(row.get("investigation"))
    conflicts = list(proposal.get("contradictions") or ())
    # A caller checking a finding without a rebuilt proposal must still consult the source.
    if not proposal:
        supplied = investigation.get("contradictions")
        conflicts.extend(supplied if isinstance(supplied, list) else [supplied] if supplied else [])
        conflicts.extend(dict(value, step=step) for step, value in _mapping(investigation.get("checks")).items()
                         if isinstance(value, dict) and value.get("result") == "CONFLICT")
    conflicts.extend(dict(scope_conflicts=item["scope_conflicts"], observation=item.get("id"))
                     for item in row.get("observations") or () if isinstance(item, dict) and item.get("scope_conflicts"))
    material = [value for value in conflicts if _material_conflict(value, operation, row, files)]
    if operation in EFFECT_OPERATIONS or operation == "claim_economic_benefit":
        check("applicable evidence agrees", "CONFLICT" if material else "PASS", material,
              "The finding contains a conflict that affects " + operation if material else None,
              "Compare the conflicting source conditions and repeat the affected check")
    comparison = _mapping(proposal.get("first_cause_comparison") or investigation.get("first_cause_comparison"))
    if comparison and (operation in EFFECT_OPERATIONS or operation == "compare_sources"):
        effects = comparison["effects"]
        effect = first_cause_effect_key(patch_sha256=patch_sha256, commit=earlier_commit, checkpoint=earlier_base)
        outcome = effects.get(effect)
        observed = comparison.get("observed") or {}
        facts = observed.get("result")
        status = {outcome}
        if operation == "compare_sources":
            status.update(effects.values())
            status.add(facts)
        if facts == "CONFLICT" or comparison["conflict"]:
            status.add("CONFLICT")
        if patch_sha256 and patch_checks and facts == "PASS" and patch_checks.get("failure") == observed["operation"]:
            passed = {item["operation"] for item in observed["checks"].values() if item["passed"]}
            protected = [patch_checks[role] for role in ("unaffected", "counterexample", "caller") if role in patch_checks]
            if all(test in passed for test in protected):
                status.add("PASS")
        if (operation == "verify_earlier" and earlier_commit and facts == "PASS" and patch_checks
                and patch_checks.get("failure") == observed["operation"]
                and comparison["target"]["scope"].get("revision") == earlier_base):
            status.add("PASS")
        result = "CONFLICT" if "CONFLICT" in status else "PASS" if "PASS" in status else "UNKNOWN"
        check("first-cause effect comparison", result, comparison,
              {"CONFLICT": "The first-cause evidence requires incompatible results or effects",
               "UNKNOWN": "The returned effect needs a current first-cause comparison"}.get(result),
              "Compare the current source cases for the same finding, conditions and exact patch",
              ["first-cause effect comparison"] if result == "UNKNOWN" else None)
    if operation in EFFECT_OPERATIONS:
        eligible = (row.get("eligible") is not False and not row.get("valid_exception")
                    and row.get("transfer") is None
                    and not _mapping(row.get("follow_up")).get("reuse_invalidated")
                    and _mapping(investigation.get("remedy")).get("action", "REPAIR") == "REPAIR")
        check("current effect target is eligible", "PASS" if eligible else "FAIL", target,
              None if eligible else "The current finding excludes this effect",
              "Reassess the exact finding under its current revision and policy")
        unresolved = [dict(observation=item.get("id"), fields=item["unknown_scope_constraints"])
                      for item in row.get("observations") or ()
                      if isinstance(item, dict) and item.get("unknown_scope_constraints")]
        if unresolved:
            check("complete observation constraints", "UNKNOWN", unresolved,
                  "The correction depends on unavailable observation scope",
                  "Review the original observation scope under current access", unresolved)
        missing = [field for field in proposal.get("missing", ()) if field not in ECONOMIC_FIELDS]
        if not scoped:
            check("ordinary correction has scoped proof requirements", "UNKNOWN" if missing else "PASS", target,
                  "The ordinary correction lacks evidence for its effect" if missing else None,
                  "Supply evidence for the missing requirement or use the exact scoped correction route", missing)
    elif operation == "claim_economic_benefit":
        missing = [field for field in ("avoidable_expenditure", "intervention_cost") if _cost_basis(row, field) is None]
        check("comparable cost evidence", "UNKNOWN" if missing else "PASS", target,
              "The estimate lacks comparable cost evidence" if missing else None,
              "Read a measurement with a compatible currency and billing basis", missing)
    failures = [item["result"] for item in checks if item["result"] != "PASS"]
    result = next((flag for flag in ("CONFLICT", "FAIL", "UNKNOWN") if flag in failures), "PASS")
    return dict(operation=operation, target=target, result=result,
                information="INCOMPLETE" if any(item["missing"] for item in checks) else "COMPLETE",
                validity="NO_DATE_IN_SOURCE", checks=checks, authority="NONE")


def propose(findings: list[dict]) -> list[dict]:
    """Prepare review records from the supplied findings without an effect."""
    proposals = []
    for finding in findings:
        row = deepcopy(finding)
        investigation = _mapping(row.get("investigation"))
        cause, checks = _supported_cause(investigation)
        # A checked answer can supply the scope that the finding itself does not record.
        scope = row.get("scope") or investigation.get("scope")
        transfer = _transfer_review(row.get("transfer"), scope)
        matches = _scoped_proposals(investigation.get("prior_proposals"), scope, cause)
        remedy = _mapping(investigation.get("remedy"))
        missing = []
        if not isinstance(scope, dict) or not any(_provided(value) for value in scope.values()):
            missing.append("effect scope")
        missing.extend(field for field in PROPOSAL_FIELDS if not _provided(remedy.get(field))
                       or isinstance(remedy.get(field), bool)
                       or (isinstance(remedy.get(field), str) and not remedy[field].strip()))
        if not cause:
            missing.append("first evidenced incorrect decision")
        comparison = _mapping(investigation.get("first_cause_comparison"))
        if (comparison and "PASS" not in comparison["effects"].values()
                and (comparison.get("observed") or {}).get("result") != "PASS"):
            missing.append("first-cause effect comparison")
        if not row.get("evidence"):
            missing.append("finding evidence")
        if not row.get("id"):
            missing.append("finding identifier")
        if "alternatives" in investigation and not isinstance(investigation["alternatives"], list):
            missing.append("valid alternative remedies")
        if transfer and transfer["status"] != "REVIEW":
            missing.append("applicable transfer evidence")
        supplied = investigation.get("contradictions")
        contradictions = list(supplied) if isinstance(supplied, list) else [supplied] if supplied else []
        if isinstance(investigation.get("field_conflicts"), list):
            contradictions.extend(investigation["field_conflicts"])
        contradictions.extend(check for check in checks if check["result"] == "CONFLICT")
        known_conflicts = {item["step"] for item in checks if item["result"] == "CONFLICT"}
        contradictions.extend(dict(item, step=step) for step, item in _mapping(investigation.get("checks")).items()
                              if isinstance(item, dict) and item.get("result") == "CONFLICT" and step not in known_conflicts)
        dispositions = _observation_dispositions(row)
        row["observation_dispositions"] = dispositions
        if row.get("journal_links"):
            observations = row.get("observations")
            if (not isinstance(scope, dict) or not isinstance(observations, list) or not observations
                    or any(_mapping(entry).get("scope") != scope for entry in observations)):
                missing.append("matching observation scope")
        if row.get("observation_gaps"):
            missing.append("owned observation evidence")
        if row.get("observation_review_gaps"):
            missing.append("valid observation review")
        if any(isinstance(item, dict) and item.get("unknown_scope_constraints")
               for item in row.get("observations") or ()):
            missing.append("complete observation constraints")
        if dispositions:
            if all(item["disposition"] == "VERIFIED_REMEDY" for item in dispositions):
                missing.append("new work beyond verified remedies")
            elif any(item["disposition"] in ("CONFLICT", "CLAIMED_REMEDY", "UNRESOLVED")
                     for item in dispositions):
                missing.append("observation evidence review")
        draft = _draft(row, scope, investigation, remedy, cause, matches, missing, dispositions)
        action, reason = _select_action(row, remedy, matches, missing, contradictions)
        row["proposal"] = dict(
            status="OPEN" if action == "NO_ACTION" else "REVIEW",
            action=action, action_reason=reason, implementation_candidate=action == "REPAIR",
            authority="NONE", first_cause=cause, cause_checks=checks,
            supported_causes=[item["step"] for item in checks if item["result"] == "FAIL"]
            if "dependencies" in investigation else ([cause] if cause else []),
            open_causes=[] if cause else [check["step"] for check in checks if check["result"] != "PASS"],
            source_claims=investigation.get("source_claims"),
            **({"first_cause_comparison": comparison} if comparison else {}),
            reasoning=investigation.get("reasoning"), contradictions=contradictions, transfer=transfer,
            reused_proposal=matches[0] if action == "REUSE" else None, remedy=remedy,
            alternatives=["leave behavior unchanged", *(investigation.get("alternatives") or [])]
            if isinstance(investigation.get("alternatives"), list) else ["leave behavior unchanged"],
            missing=missing, information="INCOMPLETE" if missing else "COMPLETE", draft=draft,
        )
        proposals.append(row)
    return proposals
