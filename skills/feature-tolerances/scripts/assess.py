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


def assess(record):
    if not isinstance(record, dict):
        raise ValueError("expected a project record")
    for key in ("project", "revision", "feature", "characteristic", "unit"):
        label(record.get(key), key)
    req = record.get("requirement")
    if not isinstance(req, dict):
        raise ValueError("missing requirement object")
    state = req.get("state")
    if state == "UNDEFINED":
        fields(req, ("state", "reason"))
        label(req["reason"], "reason")
    elif state == "SPECIFIED":
        fields(req, ("state", "source", "range"))
        label(req["source"], "requirement source")
        ends = interval(req["range"])
    else:
        raise ValueError("state must be UNDEFINED or SPECIFIED")
    if "proposal" in record:
        proposal = record["proposal"]
        fields(proposal, ("range", "basis"))
        interval(proposal["range"])
        label(proposal["basis"], "proposal basis")
    if "observation" in record:
        obs = record["observation"]
        fields(obs, ("value", "unit", "source"))
        label(obs["source"], "observation source")
        if obs["unit"] != record["unit"]:
            raise ValueError("observation and requirement units differ")
        value = number(obs["value"])
    if state == "UNDEFINED" or "observation" not in record:
        return "OPEN"
    for side, (limit, inclusive) in ends.items():
        if value == limit and not inclusive:
            return "OUTSIDE"
        if (side == "lower" and value < limit) or (side == "upper" and value > limit):
            return "OUTSIDE"
    return "WITHIN"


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


def in_interval(value, bounds):
    for side, (limit, inclusive) in bounds.items():
        if value == limit and not inclusive:
            return False
        if (side == "lower" and value < limit) or (side == "upper" and value > limit):
            return False
    return True


def assess_rules(record, rules):
    """Resolve an explicitly sourced, size-bounded rule without changing the legacy requirement."""
    requirement = record.get("requirement")
    if requirement is not None:
        if not isinstance(requirement, dict):
            raise ValueError("requirement must be an object")
        state = requirement.get("state")
        if state == "SPECIFIED":
            status = assess(record)
            return {"status": status, "resolved": status != "OPEN", "basis": "record.requirement"}, \
                0 if status != "OPEN" else 1
        provisional = state == "PROVISIONAL"
        if state not in ("UNDEFINED", "PROVISIONAL", None):
            provisional = True
    else:
        provisional = False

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

    allowed_measurement = {"type", "unit", "source"} | ({"male", "opening", "axis"} if kind == "mating_fit"
                                                            else {"value", "size"})
    extra_measurement = set(measurement).difference(allowed_measurement)
    if extra_measurement:
        raise ValueError(f"measurement has unexpected fields {sorted(extra_measurement)}")

    def unresolved(reason, **details):
        return open_assessment(reason, **summary, **details), 1

    if provisional:
        return unresolved("record requirement is provisional or unresolved", basis="record.requirement")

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
    status = "WITHIN" if in_interval(observed, limits) else "OUTSIDE"
    assessment = {
        "status": status,
        "resolved": True,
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
    return assessment, 0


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
            result = {"record": record, "comparison": assess(record)}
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
