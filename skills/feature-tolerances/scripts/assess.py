"""Validate one scalar tolerance record and compare a supplied observation."""
import argparse
import json
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path)
    args = parser.parse_args()
    try:
        record = json.loads(args.record.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
        print(json.dumps({"record": record, "comparison": assess(record)}, allow_nan=False))
    except (ValueError, OSError) as exc:
        print(f"Invalid tolerance record: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
