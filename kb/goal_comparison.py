"""Assess matched goal outcomes without new trials or implied tolerances."""

from decimal import Decimal
import re
import sys


VERSION = 2
METRICS = ("cost", "cost_per_success", "elapsed_seconds", "seconds_to_success", "success_rate",
           "repeatability", "traceability")
AXES = ("faster_at_equal_cost_and_success", "cheaper_at_equal_success",
        "more_success_at_equal_cost_or_time", "joint_reduction")
CONTEXT = ("operation", "subject", "requirements", "method", "protocol_revision", "independent_check",
           "workload", "frequency", "concurrency", "critical_path", "difficulty", "input_revision",
           "knowledge_revision", "model", "hardware", "software", "permissions", "cache", "load",
           "clock", "overhead", "window", "dependencies", "consequences")
REASONS = (
    "Declare a versioned decision policy with its source and rationale before comparison.",
    "The observation conditions differ or lack required evidence.",
    "Goal identities, source revisions or outcome coverage cannot support a matched comparison.",
    "The independent quality or mandatory duty checks lack a pass.",
    "A hard requirement failed or its evidence cannot establish compliance.",
    "Repeatability lacks independent correct outcomes under matching conditions or declined.",
    "The currency, accounting basis, price revision or complete charge differs or lacks evidence.",
    "The verified goal populations differ. Their mean times to success cannot establish a time benefit.",
    "A missing measurement, interval or uncertainty limits the affected comparison.",
    "The observed range crosses a decision boundary.",
    "The supplied requirements or records conflict.",
    "Traceability lacks evidence or declined.",
    "The repeatability policy or case population differs between the two periods.",
)


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _number(value):
    if type(value) in (float, int) and 0 <= value <= sys.float_info.max:
        return Decimal(str(value))
    return None


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _ids(values, expected):
    return (type(expected) is int and isinstance(values, list) and all(map(_text, values))
            and len(values) == len(set(values)) == expected)


def _covered(row):
    goals = row.get("eligible_goals")
    verified = row.get("verified_goals")
    return (type(row.get("schema_version")) is int and row.get("schema_version") == 1 and _text(row.get("source")) and row.get("outcome_coverage_complete") is True
            and _ids(row.get("goal_population"), goals) and goals > 0
            and _ids(row.get("successful_population"), verified)
            and set(row["successful_population"]) <= set(row["goal_population"])
            and _number(row.get("success_rate")) is not None and row["success_rate"] == verified / goals)


def _values(row):
    """Preserve recorded spend but never infer a complete missing price."""
    values = {key: _number(row.get(key)) for key in METRICS}
    goals, verified = row.get("eligible_goals"), row.get("verified_goals")
    if not _covered(row):
        for key in ("success_rate", "seconds_to_success", "cost_per_success", "traceability"):
            values[key] = None
    else:
        if not verified:
            values["seconds_to_success"] = None
        values["cost_per_success"] = (values["cost"] / verified
                                      if values["cost"] is not None and verified else None)
        traced = row.get("traceable_goals")
        values["traceability"] = (Decimal(traced) / goals if type(traced) is int and 0 <= traced <= goals else None)
    trials = row.get("independent_trials")
    correct = row.get("consistent_correct")
    k = _mapping(row.get("context")).get("required_k")
    can_repeat = (type(k) is int and k >= 2 and type(trials) is int and trials >= 1
                  and type(correct) is int and 0 <= correct <= trials
                  and _ids(row.get("trial_ids"), trials) and _text(row.get("repeatability_source")))
    values["repeatability"] = Decimal(correct) / trials if can_repeat else None
    return values


def _limit(value, uncertainty, limit):
    if limit is None:
        return "NOT_APPLICABLE"
    rule = _mapping(limit)
    target = _number(rule.get("value"))
    if (value is None or uncertainty is None or target is None or rule.get("side") not in ("min", "max")
            or type(rule.get("inclusive")) is not bool):
        return "UNKNOWN"
    difference = value - target if rule["side"] == "max" else target - value
    if difference + uncertainty < 0 or rule["inclusive"] and difference + uncertainty == 0:
        return "PASS"
    if difference - uncertainty > 0 or not rule["inclusive"] and difference - uncertainty == 0:
        return "FAIL"
    return "INCONCLUSIVE"


def _relation(delta, uncertainty, rule):
    bounds = rule.get("equivalence")
    if not isinstance(bounds, list) or len(bounds) != 2 or type(rule.get("inclusive")) is not bool:
        return "UNKNOWN"
    lower, upper = map(_number, bounds)
    material = _number(rule.get("material"))
    if None in (lower, upper, material):
        return "UNKNOWN"
    low, high = delta - uncertainty, delta + uncertainty
    inclusive = rule["inclusive"]
    inside = (low >= -lower and high <= upper) if inclusive else (low > -lower and high < upper)
    if inside:
        return "EQUIVALENT"
    if (high < -lower or not inclusive and high == -lower) and high <= -material and high < 0:
        return "LOWER"
    if (low > upper or not inclusive and low == upper) and low >= material and low > 0:
        return "UPPER"
    return "INCONCLUSIVE"


def _metric(key, sides, values, units, rule, comparable):
    a, b = [v[key] for v in values]
    ua, ub = [_number(_mapping(side.get("uncertainty")).get(key)) for side in sides]
    known = (units[0] == units[1] and units[0] is not None and a is not None and b is not None)
    valid = (_text(rule.get("source")) and _text(rule.get("rationale"))
             and rule.get("unit") == units[1] and units[1] is not None)
    change = b - a if known else None
    spread = ua + ub if ua is not None and ub is not None else None
    relation = (_relation(change, spread, rule) if known and comparable and valid and spread is not None
                else "UNKNOWN")
    compliance = "NOT_APPLICABLE"
    if "limit" in rule:
        compliance = _limit(b, ub, rule["limit"]) if valid and rule["limit"] is not None else "UNKNOWN"
    return dict(before=float(a) if a is not None else None, after=float(b) if b is not None else None,
                change=float(change) if known else None, unit=units[1] if units[0] == units[1] else None,
                before_unit=units[0], after_unit=units[1],
                uncertainty=float(spread) if spread is not None and spread <= sys.float_info.max else None,
                relation=relation, compliance=compliance,
                limits=rule.get("limit"), source=rule.get("source"), rationale=rule.get("rationale"),
                equivalence=rule.get("equivalence"), material=rule.get("material"), inclusive=rule.get("inclusive"))


def assess(before, after, policy):
    """Compare two goal_accounting.comparison snapshots with explicit decision evidence."""
    sides = before, after = _mapping(before), _mapping(after)
    policy = _mapping(policy)
    reasons = []
    rules = _mapping(policy.get("metrics"))
    if (policy.get("version") != VERSION or policy.get("predeclared") is not True
            or not all(_text(policy.get(key)) for key in ("source", "rationale", "revision"))
            or not rules or set(rules) - set(METRICS)):
        reasons.append(REASONS[0])
    context = _mapping(before.get("context"))
    if context != after.get("context") or not all(context.get(key) not in (None, "", [], {}) for key in CONTEXT):
        reasons.append(REASONS[1])
    if (not all(map(_covered, sides)) or before.get("source") == after.get("source")
            or set(before["goal_population"]) != set(after["goal_population"])):
        reasons.append(REASONS[2])
    if not all(row.get("quality_pass") is True and row.get("duties_pass") is True for row in sides):
        reasons.append(REASONS[3])
    if any(row.get("conflicts") for row in (*sides, policy)) or any(
            row.get("cost_per_success") is not None and _covered(row) and row["verified_goals"]
            and _number(row.get("cost")) is not None
            and row["cost_per_success"] != row["cost"] / row["verified_goals"] for row in sides):
        reasons.append(REASONS[10])
    comparable = not reasons
    values = [_values(row) for row in sides]
    if all(v["repeatability"] is not None for v in values) and (
            set(before["trial_ids"]) != set(after["trial_ids"])
            or before["repeatability_source"] == after["repeatability_source"]
            or context["required_k"] != after["context"]["required_k"]):
        reasons.append(REASONS[12])
        comparable = False
    currencies = [row.get("unit") if _text(row.get("unit")) and re.fullmatch("[A-Z]{3}", row["unit"])
                  else None for row in sides]
    priced = (currencies[0] is not None and currencies[0] == currencies[1]
              and all(_text(before.get(k)) and before[k] == after.get(k) for k in ("rate_version", "basis"))
              and all(row["cost"] is not None for row in values))
    metrics = {}
    for key in METRICS:
        monetary = key in ("cost", "cost_per_success")
        units = currencies if monetary else ["s" if key in ("seconds_to_success", "elapsed_seconds") else "fraction"] * 2
        metrics[key] = _metric(key, sides, values, units, _mapping(rules.get(key)),
                               comparable and (not monetary or priced))
    if any(item["compliance"] not in ("PASS", "NOT_APPLICABLE") for item in metrics.values()):
        reasons.append(REASONS[4])
    relation = {key: metric["relation"] for key, metric in metrics.items()}
    for key, index in (("repeatability", 5), ("traceability", 11)):
        if relation[key] not in ("EQUIVALENT", "UPPER"):
            reasons.append(REASONS[index])
    supported = not reasons
    if not priced:
        reasons.append(REASONS[6])
    same_goals = comparable and set(before["successful_population"]) == set(after["successful_population"])
    if comparable and not same_goals:
        reasons.append(REASONS[7])
    if "UNKNOWN" in relation.values():
        reasons.append(REASONS[8])
    if "INCONCLUSIVE" in relation.values():
        reasons.append(REASONS[9])
    axes = dict.fromkeys(AXES)
    constraints = [key for key in ("cost", "elapsed_seconds") if relation[key] == "EQUIVALENT"]
    known = ("UPPER", "LOWER", "EQUIVALENT")
    if supported:
        if relation["success_rate"] == "EQUIVALENT":
            if same_goals and relation["seconds_to_success"] in known:
                if "cost" in constraints:
                    axes[AXES[0]] = relation["seconds_to_success"] == "LOWER"
                elif relation["cost"] == "LOWER":
                    axes[AXES[3]] = relation["seconds_to_success"] == "LOWER"
            if relation["cost_per_success"] in known:
                axes[AXES[1]] = relation["cost_per_success"] == "LOWER"
        if constraints and relation["success_rate"] in known:
            axes[AXES[2]] = relation["success_rate"] == "UPPER"
    return dict(version=VERSION, axes=axes, metrics=metrics, reasons=reasons,
                success_constraints=constraints, sources=[row.get("source") for row in sides],
                policy_revision=policy.get("revision"), cost_basis=[row.get("basis") for row in sides],
                counts=[{k: row.get(k) for k in ("eligible_goals", "verified_goals", "traceable_goals",
                                                 "independent_trials", "consistent_correct")} for row in sides])


def markdown(result):
    lines = ["| Measurement | Before | After | Change | Unit | Assessment | Compliance |",
             "|---|---:|---:|---:|---|---|---|"]
    for key, item in result["metrics"].items():
        cells = [key.replace("_", " "), *(item[k] for k in ("before", "after", "change", "unit", "relation", "compliance"))]
        lines.append("| " + " | ".join("unavailable" if v is None else str(v) for v in cells) + " |")
    for key, value in result["axes"].items():
        lines.append(f"- {key.replace('_', ' ')} — " + ("unavailable" if value is None else "yes" if value else "no"))
    if result["cost_basis"] == ["recorded_dispatch_charge", "recorded_dispatch_charge"]:
        lines.append("Cost covers recorded dispatch charges only. Other project expenses remain outside this comparison.")
    lines.append("Matched constraints — " + (", ".join(result["success_constraints"]) or "none"))
    return "\n".join([*lines, *result["reasons"]])
