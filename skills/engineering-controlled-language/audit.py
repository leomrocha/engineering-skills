"""Reconcile located review evidence for a rendered Markdown document. No writes."""

import hashlib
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


def audit(req):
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
    if track != "synthetic":
        # The source-independent B5 runtime carries no publisher corpus or authority record.
        gaps.append(
            {
                "path": "document",
                "reason": "authorized_full_edition_qualification_required",
            }
        )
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


if __name__ == "__main__":
    sys.exit(check.cli(audit))
