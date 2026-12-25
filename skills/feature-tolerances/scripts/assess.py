"""Validate one scalar tolerance record and compare a supplied observation."""
import argparse
import json
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

SELECTION_KEYS = ("characteristic", "feature", "material", "quality", "purpose", "scale", "unit")
RULE_KEYS = {"id", "state", "selection", "size_interval", "range", "source"}


def fields(obj, required, optional=()):
    if not isinstance(obj, dict):
        raise ValueError("expected a JSON object")
    missing = set(required).difference(obj)
    unknown = set(obj).difference(required, optional)
    if missing or unknown:
        raise ValueError(f"missing fields {sorted(missing)}, unexpected fields {sorted(unknown)}")


def label(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} requires nonempty text")
    return value


def number(value):
    try:
        result = Decimal(label(value, "decimal value"))
    except InvalidOperation as exc:
        raise ValueError(f"invalid decimal {value!r}") from exc
    if not result.is_finite():
        raise ValueError("decimal must be finite")
    return result


def interval(bounds):
    fields(bounds, (), ("lower", "upper"))
    if not bounds:
        raise ValueError("range needs a lower or upper bound")
    ends = {}
    for side, bound in bounds.items():
        fields(bound, ("value", "inclusive"))
        if type(bound["inclusive"]) is not bool:
            raise ValueError(f"{side} needs a boolean inclusion flag")
        ends[side] = number(bound["value"]), bound["inclusive"]
    if len(ends) == 2:
        lo, left_closed = ends["lower"]
        hi, right_closed = ends["upper"]
        if lo > hi or (lo == hi and not (left_closed and right_closed)):
            raise ValueError("empty or reversed interval")
    return ends


def in_interval(value, bounds):
    for side, (limit, inclusive) in bounds.items():
        if value == limit and not inclusive:
            return False
        if (side == "lower" and value < limit) or (side == "upper" and value > limit):
            return False
    return True


def outcome(low, high, bounds):
    """Compare each value from low to high: WITHIN or OUTSIDE when all agree, else OPEN."""
    if in_interval(low, bounds) and in_interval(high, bounds):
        return "WITHIN"
    below = "lower" in bounds and not in_interval(high, {"lower": bounds["lower"]})
    above = "upper" in bounds and not in_interval(low, {"upper": bounds["upper"]})
    return "OUTSIDE" if below or above else "OPEN"


def magnitudes(source, name):
    """Return the lower and upper uncertainty of an observation and the names of the absent ones."""
    given = source.get("uncertainty")
    if given is None:
        return Decimal(0), Decimal(0), [f"{name}.uncertainty"]
    if isinstance(given, dict):
        unknown = set(given).difference(("lower", "upper"))
        if unknown:
            raise ValueError(f"{name}.uncertainty has unexpected fields {sorted(unknown)}")
    else:
        given = {"lower": given, "upper": given}
    sides, missing = [], []
    for side in ("lower", "upper"):
        if given.get(side) is None:
            missing.append(f"{name}.uncertainty.{side}")
            sides.append(Decimal(0))
        else:
            sides.append(number(given[side]))
            if sides[-1] < 0:
                raise ValueError(f"{name}.uncertainty.{side} is a magnitude and cannot be negative")
    return *sides, missing


def compare(value, bounds, source, name):
    """Compare a value and its uncertainty with limits. Return the result, the point result, a reason and the
    absent uncertainty fields."""
    lower, upper, missing = magnitudes(source, name)
    point = outcome(value, value, bounds)
    status = outcome(value - lower, value + upper, bounds)
    unit = f" {source['unit']}" if source.get("unit") else ""
    limits = " and ".join(f"{side} limit {limit}{unit} ({'inclusive' if inclusive else 'exclusive'})"
                          for side, (limit, inclusive) in bounds.items())
    reason = f"value {value}{unit}, {limits}: {point}"
    if lower or upper:
        reason += f"; uncertainty interval {value - lower}{unit} to {value + upper}{unit}: " + (
            status if status != "OPEN" else "the interval crosses a limit")
    return status, point, reason, missing


def explained(status, reason, missing, unused, **details):
    """Add to a reason each absent field and each field that the comparison does not use."""
    if missing:
        reason += f". Fields without a value: {', '.join(missing)}. The result {status} states nothing about them"
    if unused:
        reason += f". Fields that the comparison does not use: {', '.join(unused)}. The result {status} states nothing " \
                  "about them"
    return {"status": status, **details, "reason": reason + ".", "missing_fields": missing, "unused_fields": unused}


def text_field(obj, key, name, missing):
    """Read an optional text. A field without a value goes to the list of absent fields."""
    if obj.get(key) is None:
        missing.append(name)
        return None
    return label(obj[key], name)


def assess_record(record):
    """Compare the observation of a record with its own requirement. State the reason and each unused field."""
    if not isinstance(record, dict):
        raise ValueError("expected a project record")
    missing = []
    for key in ("project", "revision", "feature", "characteristic", "unit"):
        text_field(record, key, key, missing)
    used = {"project", "revision", "feature", "characteristic", "unit", "requirement", "proposal", "observation"}
    ends = None
    req = record.get("requirement")
    if req is None:
        missing.append("requirement")
        cause = "the record holds no requirement"
    elif not isinstance(req, dict):
        raise ValueError("requirement must be an object")
    else:
        state = text_field(req, "state", "requirement.state", missing)
        if state is None:
            cause = "the requirement holds no state"
        elif state == "UNDEFINED":
            fields(req, ("state",), ("reason",))
            text_field(req, "reason", "requirement.reason", missing)
            cause = "the requirement is undefined"
        elif state == "SPECIFIED":
            fields(req, ("state",), ("source", "range"))
            text_field(req, "source", "requirement.source", missing)
            if req.get("range") is None:
                missing.append("requirement.range")
                cause = "the requirement holds no range"
            else:
                ends = interval(req["range"])
        else:
            raise ValueError("state must be UNDEFINED or SPECIFIED")
    if "proposal" in record:
        proposal = record["proposal"]
        fields(proposal, ("range",), ("basis",))
        interval(proposal["range"])
        text_field(proposal, "basis", "proposal.basis", missing)
    obs, value, differences, unused = record.get("observation"), None, [], []
    if obs is None:
        missing.append("observation")
    elif not isinstance(obs, dict):
        raise ValueError("observation must be an object")
    else:
        text_field(obs, "source", "observation.source", missing)
        unit = text_field(obs, "unit", "observation.unit", missing)
        if None not in (unit, record.get("unit")) and unit != record["unit"]:
            raise ValueError("observation and requirement units differ")
        if obs.get("value") is None:
            missing.append("observation.value")
        else:
            value = number(obs["value"])
        for key in obs:
            if key in ("value", "unit", "source", "uncertainty"):
                continue
            # A condition that both sides state, for example a datum or a temperature, needs one value.
            if key not in record:
                unused.append(f"observation.{key}")
            elif obs[key] != record[key]:
                differences.append(key)
                used.add(key)
            else:
                used.add(key)
    unused = [key for key in record if key not in used] + unused
    if ends is None or value is None:
        if ends is not None:
            cause = "no observation" if obs is None else "the observation holds no value"
        elif value is None:
            cause += " and the record holds no observed value"
        magnitudes(obs or {}, "observation")
        return explained("OPEN", cause, missing, unused)
    status, point, reason, absent = compare(value, ends, obs, "observation")
    missing += absent
    if differences:
        status = "OPEN"
        reason += ". The observation and the record state different values for " + ", ".join(
            f"{key} ({json.dumps(obs[key], ensure_ascii=False)} and {json.dumps(record[key], ensure_ascii=False)})"
            for key in differences)
    elif {"unit", "observation.unit"} & set(missing):
        status = "OPEN"
        reason += ". The comparison uses the numbers without a common unit"
    return explained(status, reason, missing, unused, point_status=point)


def assess(record):
    return assess_record(record)["status"]


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate field: {key}")
        result[key] = value
    return result


def open_assessment(reason, **details):
    return {"status": "OPEN", "resolved": False, "reason": reason, **details}


def read_rules(path):
    document = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
    if not isinstance(document, list):
        raise ValueError("rules file must contain a JSON list")
    rules = document
    for index, rule in enumerate(rules):
        if not isinstance(rule, dict):
            raise ValueError(f"rules[{index}] must be an object")
        unknown = set(rule).difference(RULE_KEYS)
        if unknown:
            raise ValueError(f"rules[{index}] has unexpected fields {sorted(unknown)}")
        for key in ("id", "state"):
            if key in rule and (not isinstance(rule[key], str) or not rule[key].strip()):
                raise ValueError(f"rules[{index}].{key} requires nonempty text")
        if "selection" in rule:
            if not isinstance(rule["selection"], dict):
                raise ValueError(f"rules[{index}].selection must be an object")
            extra = set(rule["selection"]).difference(SELECTION_KEYS)
            if extra:
                raise ValueError(f"rules[{index}].selection has unexpected fields {sorted(extra)}")
            for key, value in rule["selection"].items():
                label(value, f"rules[{index}].selection.{key}")
        for key in ("size_interval", "range"):
            if key in rule:
                if not isinstance(rule[key], dict):
                    raise ValueError(f"rules[{index}].{key} must be an object")
                interval(rule[key])
        if "source" in rule:
            if not isinstance(rule["source"], dict):
                raise ValueError(f"rules[{index}].source must be an object")
            extra = set(rule["source"]).difference({"id", "title", "revision", "locator", "url"})
            if extra:
                raise ValueError(f"rules[{index}].source has unexpected fields {sorted(extra)}")
            for key, value in rule["source"].items():
                label(value, f"rules[{index}].source.{key}")
    ids = [rule["id"] for rule in rules if "id" in rule]
    if len(ids) != len(set(ids)):
        raise ValueError("rule IDs must be unique")
    return rules


def assess_rules(record, rules):
    """Resolve an explicitly sourced, size-bounded rule without changing the legacy requirement."""
    requirement = record.get("requirement")
    if requirement is not None:
        if not isinstance(requirement, dict):
            raise ValueError("requirement must be an object")
        state = requirement.get("state")
        if state == "SPECIFIED":
            assessment = assess_record(record)
            resolved = assessment["status"] != "OPEN"
            return {**assessment, "resolved": resolved, "basis": "record.requirement"}, 0 if resolved else 1
        established = state in ("UNDEFINED", None)
    else:
        established = True

    measurement = record.get("measurement")
    if not isinstance(measurement, dict):
        return open_assessment("measurement is missing"), 1
    kind = measurement.get("type")
    summary = {}
    if kind == "mating_fit":
        contradictory = any(key in measurement for key in ("value", "size"))
        if all(isinstance(measurement.get(key), str) and measurement[key].strip()
               for key in ("male", "opening")):
            male, opening = number(measurement["male"]), number(measurement["opening"])
            observed = male - opening
            fit_condition = "INTERFERENCE" if observed > 0 else "CLEARANCE" if observed < 0 else "CONTACT"
            summary = {"observed": {"value": str(observed), "unit": measurement.get("unit")},
                       "fit_condition": fit_condition,
                       "size": {"value": str(opening), "unit": measurement.get("unit"), "basis": "opening"},
                       "axis": measurement.get("axis")}
            if opening <= 0 or male <= 0:
                return open_assessment("male and opening dimensions must be positive", **summary), 1
        needed = ("male", "opening", "unit", "source", "axis")
        missing = [key for key in needed if key not in measurement or
                   not isinstance(measurement.get(key), str) or not measurement[key].strip()]
        if missing:
            return open_assessment("mating-fit measurement is incomplete", missing_fields=missing, **summary), 1
        label(measurement["source"], "measurement.source")
        label(measurement["axis"], "measurement.axis")
        size = opening
        size_basis = "opening"
        fit_condition = summary["fit_condition"]
    elif kind == "scalar":
        contradictory = any(key in measurement for key in ("male", "opening", "axis"))
        if isinstance(measurement.get("value"), str) and measurement["value"].strip():
            observed = number(measurement["value"])
            summary["observed"] = {"value": str(observed), "unit": measurement.get("unit")}
        if isinstance(measurement.get("size"), str) and measurement["size"].strip():
            size = number(measurement["size"])
            if size <= 0:
                return open_assessment("scalar selector size must be positive", **summary), 1
            summary["size"] = {"value": str(size), "unit": measurement.get("unit"),
                               "basis": "measurement.size"}
        needed = ("value", "size", "unit", "source")
        missing = [key for key in needed if key not in measurement or
                   not isinstance(measurement.get(key), str) or not measurement[key].strip()]
        if missing:
            return open_assessment("scalar measurement is incomplete", missing_fields=missing, **summary), 1
        label(measurement["source"], "measurement.source")
        size_basis = "measurement.size"
        fit_condition = None
    else:
        return open_assessment("measurement type is missing or unsupported"), 1

    if contradictory:
        return open_assessment("measurement contains fields for a conflicting measurement type", **summary), 1

    allowed_measurement = {"type", "unit", "source", "uncertainty"} | (
        {"male", "opening", "axis"} if kind == "mating_fit" else {"value", "size"})
    unused = [key for key in record if key not in ("project", "revision", "requirement", "selection", "measurement")] \
        + [f"measurement.{key}" for key in measurement if key not in allowed_measurement]

    def unresolved(reason, **details):
        return open_assessment(reason, **summary, **details, unused_fields=unused), 1

    if not established:
        return unresolved("the state of the record requirement is neither SPECIFIED nor UNDEFINED",
                          basis="record.requirement")

    selection = record.get("selection")
    if not isinstance(selection, dict):
        return unresolved("record selection is missing")
    missing = [key for key in SELECTION_KEYS if key not in selection or
               not isinstance(selection.get(key), str) or not selection[key].strip()]
    if missing:
        return unresolved("record selection is incomplete", missing_fields=missing)
    extra = set(selection).difference(SELECTION_KEYS)
    if extra:
        raise ValueError(f"selection has unexpected fields {sorted(extra)}")
    if (kind == "mating_fit") != (selection["characteristic"] == "mating_fit"):
        return unresolved("measurement type does not match the selected characteristic")
    if measurement["unit"] != selection["unit"]:
        return unresolved("measurement unit differs from selection unit")

    exact_matches, incomplete_matches = [], []
    for rule in rules:
        rule_selection = rule.get("selection")
        if not isinstance(rule_selection, dict):
            incomplete_matches.append(rule.get("id"))
            continue
        if any(key in rule_selection and rule_selection[key] != selection[key] for key in SELECTION_KEYS):
            continue
        size_bounds = rule.get("size_interval")
        if size_bounds is not None and not in_interval(size, interval(size_bounds)):
            continue
        if any(key not in rule_selection for key in SELECTION_KEYS) or size_bounds is None \
                or "lower" not in size_bounds or "upper" not in size_bounds:
            incomplete_matches.append(rule.get("id"))
            continue
        if "id" not in rule:
            incomplete_matches.append(None)
            continue
        exact_matches.append(rule)

    if incomplete_matches:
        return unresolved("a potentially applicable rule lacks required selector fields",
                          candidate_rule_ids=incomplete_matches)
    if len(exact_matches) != 1:
        reason = "no matching rule" if not exact_matches else "multiple rules match the selection and size"
        return unresolved(reason, matching_rule_ids=[rule.get("id") for rule in exact_matches])

    rule = exact_matches[0]
    if rule.get("state") != "SPECIFIED":
        return unresolved("matching rule is not SPECIFIED", rule_id=rule["id"])
    source = rule.get("source")
    required_source = ("id", "title", "revision", "locator")
    if not isinstance(source, dict) or any(not isinstance(source.get(key), str) or not source[key].strip()
                                           for key in required_source):
        return unresolved("matching rule lacks source identity", rule_id=rule["id"])
    if "range" not in rule:
        return unresolved("matching rule lacks signed limits", rule_id=rule["id"])
    limits = interval(rule["range"])
    status, point, reason, absent = compare(observed, limits, measurement, "measurement")
    assessment = {
        **explained(status, reason, absent, unused, point_status=point),
        "resolved": status != "OPEN",
        "rule_id": rule["id"],
        "source": source,
        "selection": selection,
        "size": {"value": str(size), "unit": selection["unit"], "basis": size_basis},
        "observed": {"value": str(observed), "unit": selection["unit"]},
        "range": rule["range"],
    }
    if fit_condition is not None:
        assessment["fit_condition"] = fit_condition
        assessment["axis"] = measurement["axis"]
    return assessment, 0 if status != "OPEN" else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path)
    parser.add_argument("--rules", type=Path, help="optional explicit physical rule configuration JSON")
    args = parser.parse_args()
    try:
        record = json.loads(args.record.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
        if not isinstance(record, dict):
            raise ValueError("expected a project record JSON object")
        if args.rules is None:
            comparison = assess_record(record)
            result = {"record": record, "comparison": comparison.pop("status"), **comparison}
            status = 0
        else:
            assessment, status = assess_rules(record, read_rules(args.rules))
            result = {"record": record, "assessment": assessment}
        print(json.dumps(result, allow_nan=False))
    except (ValueError, OSError) as exc:
        print(f"Invalid tolerance record: {exc}", file=sys.stderr)
        return 2
    return status


if __name__ == "__main__":
    sys.exit(main())
