"""Optional bounded prose drafting for already selected report rows."""

import hashlib
import json


INSTRUCTIONS = (
    "Explain only the supplied reason and consequence. Preserve their exact text. "
    "Use only supplied clauses joined by an approved connector. Return a JSON object "
    "mapping each supplied id to one string."
)
CONNECTORS = (" ", ". ", ", so ")


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _valid(text, clauses):
    if type(text) is not str or not text or not text.isprintable():
        return False
    if len(clauses) == 1:
        return text == clauses[0]
    if len(clauses) != 2:
        return False
    cause, effect = clauses
    return (text == effect.rstrip(".") + " because " + cause
            or any(text == cause.rstrip(".") + link + effect for link in CONNECTORS))


def draft_sections(rows, *, writer=None, cache=None, terminology=None):
    """Draft keyed explanations, retaining deterministic text on every failure.

    `writer` accepts one JSON-serializable batch object and returns an id-to-text
    mapping. Its output cannot introduce text beyond selected clauses/connectors.
    """
    cache = {} if cache is None else cache
    terminology = {} if terminology is None else terminology
    if type(rows) is not list or type(cache) is not dict or type(terminology) is not dict:
        raise ValueError("rows, cache and terminology must be list/dict/dict")
    selected = []
    seen = set()
    for row in rows:
        if type(row) is not dict or not isinstance(row.get("id"), str) or not row["id"].strip():
            raise ValueError("each selected row needs an id")
        ident = row["id"]
        if ident in seen:
            raise ValueError("duplicate selected id")
        seen.add(ident)
        # Deliberately project only the permitted selected explanation fields.
        reason = row.get("reason", "")
        consequence = row.get("consequence", "")
        if any(type(value) is not str or not value.isprintable() for value in (reason, consequence)):
            raise ValueError("reason and consequence must be printable text")
        clauses = [value for value in (reason, consequence) if value]
        if not clauses:
            continue
        deterministic = " ".join(clauses)
        selected.append({"id": ident, "reason": reason, "consequence": consequence,
                         "deterministic": deterministic, "clauses": clauses})

    if any(type(key) is not str or type(value) is not str for key, value in terminology.items()):
        raise ValueError("terminology requires a flat text mapping")
    instructions = {"text": INSTRUCTIONS, "skills": ["engineering-writing", "engineering-controlled-language"], "connectors": list(CONNECTORS),
                    "terminology": terminology}
    keys = {item["id"]: hashlib.sha256(_canonical({
        "instructions": instructions, "id": item["id"], "reason": item["reason"],
        "consequence": item["consequence"],
    }).encode()).hexdigest() for item in selected}
    prose = {}
    pending = []
    receipt = {"calls": 0, "reused": 0, "input_bytes": 0, "fallback": [], "cache": []}
    for item in selected:
        cached = cache.get(keys[item["id"]])
        if _valid(cached, item["clauses"]):
            prose[item["id"]] = cached
            receipt["reused"] += 1
            receipt["cache"].append(item["id"])
        else:
            pending.append(item)

    if pending and writer is not None:
        payload = {"instructions": instructions,
                   "sections": [{"id": row["id"], "reason": row["reason"],
                                 "consequence": row["consequence"]} for row in pending]}
        receipt["input_bytes"] = len(_canonical(payload).encode("utf-8"))
        try:
            receipt["calls"] = 1
            result = writer(payload)
            if type(result) is not dict:
                result = {}
        except Exception:
            result = {}
        allowed = {row["id"] for row in pending}
        for item in pending:
            candidate = result.get(item["id"]) if set(result) <= allowed else None
            if _valid(candidate, item["clauses"]):
                prose[item["id"]] = candidate
                cache[keys[item["id"]]] = candidate
                receipt["cache"].append(item["id"])

    for item in selected:
        if item["id"] not in prose:
            prose[item["id"]] = item["deterministic"]
            receipt["fallback"].append(item["id"])
    receipt["mode"] = ("drafted" if receipt["calls"] and len(prose) > receipt["reused"] + len(receipt["fallback"])
                       else "reused" if receipt["reused"] else "templates")
    receipt["cache"] = {keys[key]: prose[key] for key in receipt["cache"]}
    return prose, receipt
