"""Evaluate a scalar physical requirement under the supplied discipline procedure.

A numerical result grants no physical validation, software verification or approval.
"""
from decimal import Decimal, DecimalException, Inexact, localcontext

from kb.goal_comparison import _limit
from .flags import flags
from .state import digest


def _text(x):
    return isinstance(x, str) and bool(x.strip())


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _decimal(value):
    if type(value) not in (str, float, int):
        return None
    try:
        result = Decimal(str(value))
        return result if result.is_finite() else None
    except DecimalException:
        return None


def _same(left, right):
    try:
        return digest(left) == digest(right)
    except (TypeError, ValueError, OverflowError):
        return False


def _applicable(source, asked):
    dates = flags("UNDETERMINED", sources=[source], asked=asked)
    info = dates["validity"][0]
    return not (dates["missing"] or info["validity"] in ("EXPIRED", "NOT_YET_VALID")
                or (info["start"] and info["last_valid_day"] and info["start"][:10] > info["last_valid_day"]))


def _bounds(criterion, gaps, name):
    rule = _mapping(criterion)
    number = _decimal(rule.get("value"))
    if (number is None or rule.get("side") not in ("min", "max")
            or type(rule.get("inclusive")) is not bool or not _text(rule.get("source"))):
        gaps.append(name + " needs a source, side, finite value and inclusion rule")
        return None
    return number, rule["inclusive"]


def _verdict(value, low, high, row, bound):
    # The Wave 5 comparator accepts nonnegative JSON limits and symmetric uncertainty.
    # The feature checker also accepts signed and decimal-string limits and unequal sides.
    if low == high and type(row["value"]) in (int, float) and row["value"] >= 0:
        outcome = _limit(value, low, row)
        if outcome != "UNKNOWN":
            return outcome
    from .reporting import feature_tolerance_logic
    endpoint = "lower" if row["side"] == "min" else "upper"
    outcome = feature_tolerance_logic()["outcome"](value - low, value + high, {endpoint: bound})
    return {"WITHIN": "PASS", "OUTSIDE": "FAIL", "OPEN": "INCONCLUSIVE"}[outcome]


def _conflict(limits):
    lower = [x for side, x in limits if side == "min"]
    upper = [x for side, x in limits if side == "max"]
    if not lower or not upper:
        return False
    lo, left = max(lower, key=lambda x: (x[0], not x[1]))
    hi, right = min(upper)
    return lo > hi or (lo == hi and not (left and right))


def check(item):
    """Match the observation scope before judging each applicable bound."""
    item = _mapping(item)
    physical = _mapping(item.get("physical"))
    procedure = _mapping(physical.get("procedure"))
    obs = _mapping(physical.get("observation"))
    gaps, results, limits = [], [], []
    for key in ("id", "discipline", "subject", "requirement"):
        if not _text(item.get(key)):
            gaps.append("item." + key)
    if procedure.get("discipline") != item.get("discipline") or item.get("discipline") == "software":
        gaps.append("procedure discipline differs")
    for key in ("id", "revision", "source", "unit", "quantity", "method"):
        if not _text(procedure.get(key)):
            gaps.append("procedure." + key)
    if "discipline" in obs and obs["discipline"] != item.get("discipline"):
        gaps.append("observation discipline differs")
    if "procedure_id" in obs and obs["procedure_id"] != procedure.get("id"):
        gaps.append("observation procedure differs")
    if not _text(obs.get("source")):
        gaps.append("observation.source")
    if obs.get("kind") not in ("measured", "calculated", "simulated", "source-reported"):
        gaps.append("observation.kind")
    if obs.get("kind") in ("calculated", "simulated") and not _text(obs.get("calculation")):
        gaps.append("observation.calculation")
    if not _mapping(procedure.get("conditions")):
        gaps.append("procedure.conditions")
    for key in ("revision", "unit", "quantity", "method", "conditions", "datum", "schedule", "exception"):
        if key in procedure or key in obs:
            if key not in obs or key not in procedure or not _same(obs[key], procedure[key]):
                gaps.append("observation." + key + " differs from the procedure")
            elif key in ("datum", "schedule", "exception") and not _text(obs[key]):
                gaps.append("procedure." + key)
    for key in ("method", "conditions", "datum", "schedule", "exception"):
        if key in item and not _same(item[key], procedure.get(key)):
            gaps.append("item." + key + " differs from the procedure")
    for key in ("id", "revision", "subject", "requirement"):
        field = "procedure_id" if key == "id" else "procedure_revision" if key == "revision" else key
        if key in ("id", "revision"):
            if field in item and item[field] != procedure.get(key):
                gaps.append("item." + field + " differs from the procedure")
        elif any(key in row and row[key] != item.get(key) for row in (procedure, obs)):
            gaps.append("item." + key + " differs from the evidence")
    if procedure.get("state", "SPECIFIED") != "SPECIFIED":
        gaps.append("procedure lacks a governing limit")
    if "exception" in procedure and not _text(procedure.get("exception_source")):
        gaps.append("procedure.exception_source")
    if any(v is None or isinstance(v, str) and not _text(v) for v in _mapping(procedure.get("conditions")).values()):
        gaps.append("procedure.conditions lacks a value")
    bound_rows = procedure.get("limits")
    if not isinstance(bound_rows, list) or not bound_rows:
        gaps.append("procedure.limits")
        bound_rows = []
    value = _decimal(obs.get("value"))
    if value is None:
        gaps.append("observation.value")
    uncertainty = obs.get("uncertainty")
    if isinstance(uncertainty, dict):
        if uncertainty.get("unit", obs.get("unit")) != obs.get("unit"):
            gaps.append("observation.uncertainty.unit differs")
        low, high = (_decimal(uncertainty.get(k, uncertainty.get("value"))) for k in ("lower", "upper"))
    else:
        low = high = _decimal(uncertainty)
    if low is None or high is None or low < 0 or high < 0:
        gaps.append("observation.uncertainty")
        low = high = None
    scoped = not any(not x.startswith("observation.uncertainty") for x in gaps)
    sources = [dict(s, label=s.get("source")) for s in (procedure, obs, *bound_rows) if isinstance(s, dict)]
    if not all(_applicable(s, item.get("date")) for s in (procedure, obs)):
        gaps.append("source validity for the question date")
        scoped = False
    for i, original in enumerate(bound_rows):
        rule = _mapping(original)
        name = f"procedure.limits[{i}]"
        point = result = "UNKNOWN"
        bound = _bounds(rule, gaps, name)
        if not _applicable(rule, item.get("date")):
            gaps.append(name + " validity for the question date")
            bound = None
        if any(key in rule and not _same(rule[key], procedure.get(key))
               for key in ("unit", "quantity", "conditions", "discipline", "revision", "method", "schedule", "exception", "datum")):
            gaps.append(name + " differs from the procedure")
            bound = None
        if rule.get("state", "SPECIFIED") != "SPECIFIED":
            gaps.append(name + " lacks a governing limit")
            bound = None
        if bound is not None:
            limits.append((rule["side"], bound))
            if scoped:
                try:
                    with localcontext() as ctx:
                        ctx.traps[Inexact] = True
                        point = _verdict(value, Decimal(0), Decimal(0), rule, bound)
                        if low is not None and not any(g.startswith("observation.uncertainty") for g in gaps):
                            result = _verdict(value, low, high, rule, bound)
                except (DecimalException, OSError, ImportError, ValueError):
                    gaps.append(name + " comparison unavailable")
        results.append(dict(limit=rule, point=point, result=result))
    words = {r["result"] for r in results}
    if _conflict(limits) or physical.get("conflicts"):
        outcome = "CONFLICT"
    elif "FAIL" in words:
        outcome = "FAIL"
    elif not words or "UNKNOWN" in words:
        outcome = "UNKNOWN"
    elif "INCONCLUSIVE" in words:
        outcome = "INCONCLUSIVE"
    else:
        outcome = "PASS"
    details = flags(outcome, gaps, sources, item.get("date"))
    return dict(**details, gaps=gaps, comparisons=results, evidence=physical,
                physical_validation="UNDETERMINED", owner_acceptance="UNDETERMINED")
