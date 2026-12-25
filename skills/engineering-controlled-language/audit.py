"""Reconcile located review evidence for a rendered Markdown document. No writes."""

import hashlib
import math
import re
import time
from pathlib import Path
import sys
import check


WORD_STATES = {
    "approved_sense",
    "technical_use",
    "multiword_member",
    "fixed_literal",
    "excluded",
    "unresolved",
    "violation",
}
RULE_STATES = {"applicable_pass", "inapplicable", "unresolved", "violation"}


def _audit(req):
    local = check.review(req)
    inv = local["inventory"]
    rules = req.get("rule_inventory", [])
    ids = {r["id"] for r in rules}
    check.needed(
        len(ids) == len(rules)
        and all(r.get("locator") and r.get("namespace") for r in rules),
        "invalid_rule_inventory",
    )
    evidence = req.get("evidence", {})
    check.needed(
        isinstance(evidence, dict)
        and all(isinstance(k, str) and v for k, v in evidence.items()),
        "invalid_evidence_register",
    )
    pins = req.get("pins", {})
    missing = [
        key
        for key in ("snapshot", "policy", "glossary", "recipient", "source_inventory")
        if not pins.get(key)
    ]
    gaps = list(inv["gaps"])
    if missing:
        gaps.append({"path": "document", "reason": "missing_pins", "fields": missing})
    if pins.get("source_inventory") != check.digest(rules):
        gaps.append({"path": "document", "reason": "rule_inventory_pin_mismatch"})
    if not rules:
        gaps.append({"path": "document", "reason": "empty_rule_inventory"})
    track = req.get("track", "synthetic")
    term_records = {}
    if track == "issue9":
        source_rules = {r["id"]: r for r in rules if r["namespace"] == "issue9"}
        terms = req.get("term_evidence", {})
        term_records = check.edition_records(req, set(source_rules) | set(terms))
        if term_records is None:
            gaps.append({"path": "document", "reason": "source_lookup_unavailable"})
            term_records = {}
        # B4 reconciled 53 distinct writing rules for this edition.
        if len(source_rules) != 53 or any(
            term_records.get(key, {}).get("kind") != "rule"
            or term_records[key]["locator"] != rule["locator"]
            for key, rule in source_rules.items()
        ):
            gaps.append(
                {"path": "document", "reason": "edition_rule_inventory_conflict"}
            )
    elif track != "synthetic":
        gaps.append({"path": "document", "reason": "unknown_track"})
    region_ids = [r["id"] for r in inv["regions"]]
    if req.get("rendered_region_count") is not None and req[
        "rendered_region_count"
    ] != len(region_ids):
        gaps.append({"path": "document", "reason": "render_inventory_conflict"})
    for named in req.get("required_sections", []):
        if not any(
            r["kind"] == "heading" and r["rendered"].strip() == named
            for r in inv["regions"]
        ):
            gaps.append(
                {
                    "path": "document",
                    "reason": "missing_named_section",
                    "section": named,
                }
            )
    required = {}
    lexical = {}
    for reg in inv["regions"]:
        for word in reg["words"]:
            key = word["id"]
            required[key] = ("word", WORD_STATES)
            lexical[key] = word
        for rule in sorted(ids):
            required[reg["id"] + "/rule/" + rule] = ("rule", RULE_STATES)
        if track == "issue9":
            for project_rule in ("adjectives", "list_punctuation"):
                required[f"{reg['id']}/project/{project_rule}"] = ("rule", RULE_STATES)
    for i, c in enumerate(local["checks"]):
        if c["finding"] == "review_required":
            required[f"local/{i}/{c['rule']}"] = ("local", RULE_STATES)
    for criterion in (
        "task_fit",
        "terminology_consistency",
        "claim_consistency",
        "source_coverage",
        "format_and_content",
    ):
        required["document/" + criterion] = (
            "document",
            {"pass", "unresolved", "violation"},
        )
    checkers = {
        name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
        for name in ("audit.py", "check.py")
    }
    # Bind every review input, including protection, term evidence and recipient changes.
    basis = check.digest([{k: v for k, v in req.items() if k != "receipts"}, checkers])
    judgments = {}
    errors = []
    for rec in req.get("receipts", []):
        key = rec["key"]
        if key in judgments or key not in required:
            errors.append({"key": key, "reason": "duplicate_or_unexpected_receipt"})
            continue
        kind, states = required[key]
        refs = rec.get("evidence", [])
        if (
            rec.get("basis") != basis
            or rec.get("reviewer") not in req.get("authorized_reviewers", [])
            or (track == "issue9" and rec.get("reviewer") != pins.get("recipient"))
            or not rec.get("reviewer")
            or not rec.get("reason")
            or rec.get("state") not in states
            or not isinstance(refs, list)
            or not refs
            or any(ref not in evidence for ref in refs)
        ):
            errors.append({"key": key, "reason": "stale_or_unsupported_receipt"})
            continue
        if kind == "word":
            state = rec["state"]
            if state == "fixed_literal" and not lexical[key]["protected"]:
                errors.append({"key": key, "reason": "unprotected_literal"})
                continue
            if state in ("approved_sense", "technical_use", "multiword_member"):
                entry = req.get("term_evidence", {}).get(rec.get("entry"))
                if (
                    not entry
                    or entry.get("snapshot") != pins.get("snapshot")
                    or not entry.get("locator")
                ):
                    errors.append({"key": key, "reason": "missing_term_provenance"})
                    continue
                if state == "multiword_member":
                    group = rec.get("members", [])
                    sequence = list(lexical)
                    expected = (
                        sequence[
                            sequence.index(key) - group.index(key) : sequence.index(key)
                            - group.index(key)
                            + len(group)
                        ]
                        if key in group
                        else []
                    )
                    if (
                        key not in group
                        or len(group) < 2
                        or group != expected
                        or any(w.split("/")[0] != key.split("/")[0] for w in group)
                    ):
                        errors.append({"key": key, "reason": "invalid_multiword_group"})
                        continue
                if track == "issue9":
                    unit = term_records.get(rec["entry"], {})
                    parent = unit
                    while parent.get("parent"):
                        parent = term_records.get(parent["parent"], {})
                    words = rec["members"] if state == "multiword_member" else [key]
                    surface = " ".join(lexical[w]["text"] for w in words).casefold()
                    label = unit.get("data", {}).get("label", "").casefold()
                    sense = (
                        unit
                        if unit.get("kind") == "sense"
                        else term_records.get(entry.get("sense"), {})
                    )
                    sense_parent = sense.get("parent")
                    same_sense = sense_parent == parent.get("id") and (
                        unit.get("kind") != "form"
                        or unit.get("parent") in (sense.get("id"), parent.get("id"))
                    )
                    approved = (
                        parent.get("data", {}).get("approval") == "approved"
                        and unit.get("kind") in ("sense", "form")
                        and same_sense
                    )
                    technical = (
                        unit.get("kind") == "technical_term"
                        and bool(req.get("domain"))
                        and unit["data"].get("domain") == req["domain"]
                    )
                    if (
                        entry["locator"] != unit.get("locator")
                        or label != surface
                        or not (technical if state == "technical_use" else approved)
                    ):
                        errors.append({"key": key, "reason": "source_term_conflict"})
                        continue
        judgments[key] = rec
    for key, rec in list(judgments.items()):
        if rec["state"] != "multiword_member":
            continue
        members = rec["members"]
        if any(
            judgments.get(m, {}).get("members") != members
            or judgments.get(m, {}).get("entry") != rec.get("entry")
            for m in members
        ):
            errors.append({"key": key, "reason": "incomplete_multiword_group"})
    rows = []
    for key, (kind, _) in required.items():
        rec = judgments.get(key)
        rows.append(
            dict(
                key=key,
                kind=kind,
                execution="ran" if rec else "did_not_run",
                applicability="inapplicable"
                if rec and rec["state"] == "inapplicable"
                else "applicable"
                if rec
                else "undetermined",
                finding="review_required"
                if not rec or rec["state"] == "unresolved"
                else "confirmed"
                if rec["state"] == "violation"
                else "none_within_checked_scope",
                disposition=rec["state"] if rec else "pending",
                receipt=rec,
            )
        )
    local_fail = any(c["finding"] == "confirmed" for c in local["checks"])
    failed = local_fail or any(r["finding"] == "confirmed" for r in rows)
    incomplete = bool(
        gaps or errors or any(r["finding"] == "review_required" for r in rows)
    )
    status = (
        "findings"
        if failed
        else "incomplete"
        if incomplete
        else "reviewed_within_track"
    )
    return dict(
        status=status,
        coverage_complete=not incomplete,
        track=track,
        publication_authorized=False,
        artifact=inv["artifact"],
        review_basis=basis,
        verdict_digest=check.digest([basis, rows, gaps, errors, local["checks"]]),
        checker_pins=checkers,
        source_pins=pins,
        request_digest=check.digest(req["original_request"]),
        evidence_digest=check.digest(evidence),
        inventory=inv,
        coverage=rows,
        gaps=gaps,
        errors=errors,
        local_checks=local["checks"],
        handoff=local["handoff"],
    )


def section_ranges(text):
    """Split only at headings outside fenced code, preserving exact source offsets."""
    cursor = 0
    start = 0
    fence = None
    for line in text.splitlines(keepends=True):
        if fence:
            if re.fullmatch(
                r"\s*" + re.escape(fence[0]) + "{" + str(len(fence)) + r",}\s*", line
            ):
                fence = None
        elif match := check.OPEN.match(line):
            fence = match[1]
        elif re.match(r"^ {0,3}#{1,6}\s+\S", line) and cursor > start:
            yield start, cursor
            start = cursor
        cursor += len(line)
    if cursor > start:
        yield start, cursor


def grouped(req):
    settings = req["grouping"]
    action = settings["action"]
    check.needed(action in ("index", "section", "reconcile"), "invalid_group_action")
    limits = {
        key: settings.get(key, default)
        for key, default in (
            ("max_bytes", 100_000),
            ("max_sections", 2_000),
            ("time_ms", 60_000),
        )
    }
    # A caller sets a limit to null to remove it.
    limits = {key: math.inf if v is None else v for key, v in limits.items()}
    # Each section within the byte limit stays within the default row limit.
    rows_of = lambda size: (size + 1) * (len(req.get("rule_inventory", [])) + 4) + 8
    limits["max_rows"] = settings.get("max_rows", rows_of(limits["max_bytes"]))
    if limits["max_rows"] is None:
        limits["max_rows"] = math.inf
    check.needed(
        all(v == math.inf or type(v) is int and v > 0 for v in limits.values()),
        "invalid_group_budget",
    )
    start_time = time.monotonic()
    text = req["text"]
    artifact = check.digest(text.encode())
    base = {k: v for k, v in req.items() if k not in ("grouping", "receipts", "text")}
    basis = check.digest(
        [
            base,
            artifact,
            {
                n: hashlib.sha256(Path(__file__).with_name(n).read_bytes()).hexdigest()
                for n in ("audit.py", "check.py")
            },
        ]
    )

    def incomplete(reason, **details):
        return dict(
            status="incomplete",
            coverage_complete=False,
            publication_authorized=False,
            artifact=artifact,
            document_basis=basis,
            reason=reason,
            **details,
        )

    def stopped(setting, needed=None, reason="group_budget_exhausted", **details):
        """Name the limit that stopped the audit, the finished part and the total."""
        text = f"the limit grouping.{setting} = {limits[setting]} stopped the audit"
        if needed is not None:
            text += f"; the document needs {needed}"
        return incomplete(
            reason,
            total_sections=len(ranges),
            setting=f"grouping.{setting}",
            limit=limits[setting],
            needed=needed,
            explanation=text + "; a request sets another value, or null for no limit",
            **details,
        )

    def late():
        return (time.monotonic() - start_time) * 1000 > limits["time_ms"]

    ranges = list(section_ranges(text))
    sections = []
    byte_offset = 0
    headings = set()
    for lo, hi in ranges:
        if len(sections) >= limits["max_sections"] or late():
            partial = dict(
                processed=len(sections),
                sections=[dict(id=sid, start=a, end=b) for sid, _, _, a, b in sections],
            )
            if len(sections) >= limits["max_sections"]:
                return stopped("max_sections", len(ranges), **partial)
            return stopped("time_ms", **partial)
        body = text[lo:hi]
        length = len(body.encode())
        sid = "section-" + str(len(sections) + 1)
        heading = re.match(r"^ {0,3}#{1,6}\s+([^\n]+)", body)
        if heading:
            headings.add(heading[1].strip())
        sections.append((sid, lo, hi, byte_offset, byte_offset + length))
        byte_offset += length
    index = [dict(id=sid, start=a, end=b) for sid, _, _, a, b in sections]
    ids = [g["id"] for g in index]
    if not sections or any(h not in headings for h in req.get("required_sections", [])):
        return incomplete("missing_document_section", sections=index)
    if action == "index":
        return incomplete("section_reviews_required", sections=index)
    if action == "section":
        target = settings["section"]
        check.needed(target in ids, "unknown_section")
    else:
        target = None
    supplied = settings.get("section_receipts", {})
    check.needed(set(supplied) <= set(ids), "unknown_section_receipt")
    summaries = {}
    for sid, lo, hi, byte_lo, byte_hi in sections:
        if target and sid != target:
            continue
        done = dict(section=sid, processed=list(summaries))
        if byte_hi - byte_lo > limits["max_bytes"]:
            return stopped("max_bytes", byte_hi - byte_lo, **done)
        if late():
            return stopped("time_ms", **done)
        # Bound local work before constructing the word-by-rule matrix. The conservative
        # upper bound deliberately includes tokens and wording candidates per source byte.
        rows = rows_of(hi - lo)
        if rows > limits["max_rows"]:
            return stopped("max_rows", rows, "group_row_budget_exhausted", **done)
        local = {
            **base,
            "text": text[lo:hi],
            "document_basis": basis,
            "section_id": sid,
            "required_sections": [],
            "receipts": supplied.get(sid, []),
        }
        if any(
            p["start"] < byte_hi
            and p["end"] > byte_lo
            and not (byte_lo <= p["start"] < p["end"] <= byte_hi)
            for p in req.get("protected", [])
        ):
            return incomplete("protected_span_crosses_section", section=sid)
        local["protected"] = [
            {**p, "start": p["start"] - byte_lo, "end": p["end"] - byte_lo}
            for p in req.get("protected", [])
            if byte_lo <= p["start"] < p["end"] <= byte_hi
        ]
        if any(
            k in req
            for k in (
                "count_reviews",
                "rendered_region_count",
                "columns",
                "required_lines",
                "required_source_lines",
            )
        ):
            return incomplete(
                "global_layout_or_count_review_requires_flat_audit", section=sid
            )
        out = _audit(local)
        if late():
            return stopped("time_ms", **done)
        if target:
            return {
                **out,
                "section": sid,
                "source_byte_base": byte_lo,
                "document_artifact": artifact,
                "document_basis": basis,
                "document_coverage_complete": False,
            }
        summaries[sid] = dict(
            status=out["status"],
            coverage_complete=out["coverage_complete"],
            digest=out["verdict_digest"],
            bytes=[byte_lo, byte_hi],
        )
    proof = settings.get("cross_section_review", {})
    cross_basis = check.digest([basis, summaries])
    refs = proof.get("evidence", [])
    cross_valid = (
        proof.get("basis") == cross_basis
        and proof.get("reviewer") in req.get("authorized_reviewers", [])
        and (
            req.get("track") != "issue9"
            or proof.get("reviewer") == req.get("pins", {}).get("recipient")
        )
        and bool(proof.get("reviewer"))
        and bool(proof.get("reason"))
        and bool(refs)
        and all(ref in req.get("evidence", {}) for ref in refs)
        and proof.get("state") in ("pass", "violation")
        and proof.get("sections") == ids
    )
    complete = bool(
        cross_valid and all(s["coverage_complete"] for s in summaries.values())
    )
    failed = any(s["status"] == "findings" for s in summaries.values()) or (
        cross_valid and proof["state"] == "violation"
    )
    return dict(
        status="findings"
        if failed
        else "reviewed_within_track"
        if complete
        else "incomplete",
        coverage_complete=complete,
        publication_authorized=False,
        artifact=artifact,
        document_basis=basis,
        sections=summaries,
        cross_section_basis=cross_basis,
        cross_section_status=proof["state"] if cross_valid else "review_required",
    )


def audit(req):
    return grouped(req) if "grouping" in req else _audit(req)


if __name__ == "__main__":
    sys.exit(check.cli(audit))
