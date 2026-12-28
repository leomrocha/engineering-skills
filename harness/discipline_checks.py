"""Evaluate a scalar physical requirement under the supplied discipline procedure.

A numerical result grants no physical validation, software verification or approval.
"""
from collections import Counter
from decimal import Decimal, DecimalException, Inexact, localcontext

from kb.goal_comparison import _limit
from kb.units import convert
from .flags import flags
from .state import digest

SCOPE_FIELDS = ("quantity", "unit", "method", "conditions", "datum", "reference_frame",
                "schedule", "exception", "edition", "tolerance")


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


def _limit_signatures(rows):
    signatures = Counter()
    for row in map(_mapping, rows):
        scope = {k: v for k, v in row.items() if k != "value"}
        signatures[(digest(scope), _decimal(row.get("value")))] += 1
    return signatures


def _duty_gaps(duty, procedure, observation, sources):
    """Compare the governing procedure and its sources with the independent duty."""
    gaps = []
    scope = {k: procedure.get(k) for k in SCOPE_FIELDS}
    scope.update(procedure_id=procedure.get("id"), procedure_revision=procedure.get("revision"))
    mandatory = {"quantity", "unit", "method", "conditions", "procedure_id", "procedure_revision"}
    for key, actual in scope.items():
        if key in mandatory or key in duty or actual is not None:
            if duty.get(key) is None or not _same(duty[key], actual):
                gaps.append("inventory " + key + " differs from the procedure")
    if observation.get("subject") != duty.get("subject"):
        gaps.append("observation subject differs from the inventory")
    for key in ("subject", "requirement"):
        if procedure.get(key) != duty.get(key):
            gaps.append("procedure " + key + " differs from the inventory")
    expected, actual = duty.get("limits"), procedure.get("limits")
    if not isinstance(expected, list) or not expected or not isinstance(actual, list):
        gaps.append("independent governing limits")
    elif _limit_signatures(expected) != _limit_signatures(actual):
        gaps.append("procedure limits differ from the inventory")
    for record in (procedure, observation, *(actual if isinstance(actual, list) else ())):
        source = _mapping(record).get("source")
        if not _text(source) or source not in sources:
            gaps.append("physical source needs a registered locator")
            break
    if "exception_source" in procedure and (not _text(procedure["exception_source"])
                                             or procedure["exception_source"] not in sources):
        gaps.append("procedure exception source needs a registered locator")
    return gaps


def _converted(value, unit, target, *, difference=False):
    if value is None:
        return None
    number = convert(value, unit, target, difference=difference)
    if number is None:
        return None
    try:
        with localcontext() as context:
            context.traps[Inexact] = True
            return Decimal(number.numerator) / Decimal(number.denominator)
    except DecimalException:
        return None


def check(item, *, duty=None, sources=()):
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
    unit, target = obs.get("unit"), procedure.get("unit")
    conversion = _mapping(obs.get("conversion"))
    convert_units = (unit != target and _text(unit) and _text(target)
                     and conversion == {"from": unit, "to": target})
    for key in ("revision", *SCOPE_FIELDS):
        if key == "unit" and convert_units:
            continue
        if key in procedure or key in obs:
            if key not in obs or key not in procedure or not _same(obs[key], procedure[key]):
                gaps.append("observation." + key + " differs from the procedure")
            elif key in ("datum", "schedule", "exception", "edition") and not _text(obs[key]):
                gaps.append("procedure." + key)
    for key in SCOPE_FIELDS:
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
    if duty is not None:
        gaps.extend(_duty_gaps(duty, procedure, obs, sources))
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
    if convert_units:
        value = _converted(value, unit, target)
        if value is None:
            gaps.append("observation conversion unavailable")
        low = _converted(low, unit, target, difference=True)
        high = _converted(high, unit, target, difference=True)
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
               for key in ("discipline", "revision", "subject", "requirement", *SCOPE_FIELDS)):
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


def protocol_observation(protocol, observation):
    """Compare a protocol reading with its fixed criterion and protective limits."""
    unit, target = observation.get("unit"), protocol["unit"]
    number = _decimal(observation.get("value"))
    uncertainty = observation.get("uncertainty")
    if isinstance(uncertainty, dict):
        if uncertainty.get("unit", unit) != unit:
            return dict(status="INCOMPLETE", reason="measurement uncertainty has a different unit")
        low = _decimal(uncertainty.get("lower"))
        high = _decimal(uncertainty.get("upper"))
    else:
        low = high = _decimal(uncertainty)
    if (not _text(unit) or number is None or low is None or high is None or low < 0 or high < 0):
        return dict(status="INCOMPLETE", reason="measurement value, unit and uncertainty are required")
    if unit != target:
        number = _converted(number, unit, target)
        low = _converted(low, unit, target, difference=True)
        high = _converted(high, unit, target, difference=True)
    if None in (number, low, high):
        return dict(status="INCOMPLETE", reason="measurement units do not convert to protocol units")
    ranges = protocol.get("instrument_range", ())
    rows = (protocol["criterion"], *protocol["protective_limits"])
    range_results = None
    try:
        with localcontext() as context:
            context.traps[Inexact] = True
            range_results = [_verdict(number, low, high, row, (_decimal(row["value"]), row["inclusive"]))
                             for row in ranges]
            if any(result != "PASS" for result in range_results):
                return dict(status="RANGE_UNVERIFIED", instrument_range=range_results,
                            reason="the measurement interval is outside or crosses the instrument range")
            results = [_verdict(number, low, high, row, (_decimal(row["value"]), row["inclusive"])) for row in rows]
    except (DecimalException, ValueError):
        if ranges and range_results is None:
            return dict(status="RANGE_UNVERIFIED", instrument_range=["UNKNOWN"] * len(ranges),
                        reason="the measurement cannot be checked against the instrument range at the available precision")
        return dict(status="PROTECTION_UNVERIFIED", reason="measurement or bound precision is unavailable",
                    **(dict(instrument_range=range_results) if ranges else {}))
    return dict(status="COMPLETE", criterion=results[0], protective=results[1:],
                flags=flags(results[0], sources=[protocol["criterion"]["source"]]),
                **(dict(instrument_range=range_results) if ranges else {}))
