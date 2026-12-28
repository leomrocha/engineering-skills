"""Diagnose one unmet requirement from local evidence. This reader grants no authority.

Callers supply the evidence for the current requirement. They may attach the
original gaps.gaps and search_recovery.recover replies without running either
reader again. A candidate from recovery still needs a relevance decision.
"""

from harness.acquisition_policy import key
from harness.flags import flags
from harness.state import digest

REQUIRED = ("inventory", "access", "configuration", "integration", "selection")
SOURCES = ("project", "kb", "procedures", "sources")
OWNERS = {
    "inventory": "catalogue owner", "access": "project owner", "configuration": "project owner",
    "integration": "caller maintainer", "selection": "retrieval maintainer", "retrieval": "retrieval maintainer",
    "libraries": "runtime maintainer", "scripts": "tool maintainer", "execution": "operation maintainer",
    "calculations": "method owner", "rule": "procedure owner", "interpretation": "discipline reviewer",
    "units": "discipline reviewer", "inputs": "input owner", "method": "method owner", "content": "knowledge curator",
}
RECOVERY = {
    "catalogue-unavailable": "access", "unsupported-argument": "selection", "indexing-incomplete": "inventory",
    "extraction-failed": "extraction", "original-absent": "unavailable_source", "ranking-miss": "ranking",
}
GROUPS = {
    "unreadable": "unavailable_source", "stale_reasoning": "stale_reasoning", "faulty_rule": "rule",
    "failing_test": "implementation", "ungrounded_proof": "proof", "invalid_date": "source_validity",
    "value_conflict": "conflict", "open_finding": "unresolved_finding", "failing_question": "question_failure",
}


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _groups(request, inventory, causes, missing):
    """Only apply item-level failures to the named requirement or its dependencies."""
    groups = []
    items = inventory if isinstance(inventory, list) else [inventory]
    relevant = {_text(request.get(k)) for k in ("requirement", "question")} - {""}
    dependencies = request.get("evidence", {}).get("dependencies")
    if isinstance(dependencies, list):
        relevant.update(i for i in dependencies if isinstance(i, str))
    for item in map(_mapping, items):
        if item.get("kb") != request.get("kb"):
            continue
        if item.get("not_listed") != 0 or type(item.get("not_listed")) is not int:
            missing.append("inventory.remaining_groups")
        if not isinstance(item.get("groups"), list):
            missing.append("inventory.groups")
            continue
        for group in map(_mapping, item["groups"]):
            kind = _text(group.get("kind"))
            ids = group.get("items")
            if not kind or not isinstance(ids, list):
                missing.append("inventory.group")
                continue
            linked = [i for i in ids if isinstance(i, str) and i in relevant]
            if kind not in ("unreadable", "stale_reasoning") and not linked:
                continue
            groups.append(dict(kind=kind, items=linked, closed_by=group.get("closed_by")))
            if group.get("measure_older_than_database"):
                missing.append("inventory.current_measurement")
            if kind in GROUPS:
                causes.append(GROUPS[kind])
    if not any(_mapping(i).get("kb") == request.get("kb") for i in items):
        missing.append("inventory.requested_kb")
    return groups


def _recovery(request, reply, causes, missing):
    """Keep local candidates distinct from answers and explicit search limits visible."""
    kb = request.get("kb")
    page = _mapping(reply.get("page"))
    total, offset = page.get("total"), page.get("offset")
    records, reasons = reply.get("records"), reply.get("causes")
    if (reply.get("information") != "COMPLETE" or reply.get("shortened") or page.get("has_more") is not False
            or type(offset) is not int or offset != 0 or type(total) is not int or not isinstance(records, list)
            or total != len(records) or page.get("next_offset") is not None):
        missing.append("recovery.coverage")
    reasons = [_mapping(row) for row in reasons if _mapping(row).get("kb") == kb] if isinstance(reasons, list) else []
    if not reasons:
        missing.append("recovery.requested_kb")
    for row in reasons:
        name = _text(row.get("cause"))
        if name not in ("insufficient-evidence", "ranking-miss"):
            causes.append(RECOVERY.get(name, "unresolved_recovery"))
        if row.get("next_offset") is not None:
            missing.append("recovery.documents")
    candidates = []
    for row in map(_mapping, records if isinstance(records, list) else []):
        if row.get("kb") == kb:
            candidates.append({key: row.get(key) for key in ("kb", "kind", "id", "step", "limit")})
        elif not row.get("kb"):
            missing.append("recovery.record_scope")
    # A rejected candidate can free an independent search. Bind each decision to
    # the exact local reply and request revision so changed inputs require review.
    review_id = digest([key(request), reply])
    review = _mapping(request["evidence"].get("review"))
    decisions = review.get("decisions")
    if candidates:
        reviewed = (review.get("id") == review_id and isinstance(decisions, list)
                    and len(decisions) == len(candidates)
                    and all(isinstance(d, dict) and d.get("result") == "irrelevant"
                            and _text(d.get("reason")) and _text(d.get("evidence"))
                            and d.get("id") == row["id"] and row["id"]
                            for d, row in zip(decisions, candidates)))
        if not reviewed:
            causes.append("review_local_candidates")
    if any(row.get("cause") == "ranking-miss" for row in reasons) and (
            not candidates or "review_local_candidates" in causes):
        causes.append("ranking")
    steps = reply.get("steps")
    if not isinstance(steps, list):
        missing.append("recovery.steps")
    elif any(_mapping(step).get("reason") for step in steps if _mapping(step).get("kb") == kb):
        missing.append("recovery.interrupted")
    return dict(candidates=candidates, review_id=review_id, page=page, causes=[row.get("cause") for row in reasons],
                next_offset=page.get("next_offset"), earlier_work=reply.get("earlier_work"))


def diagnose(request):
    """Return research eligibility for the stated scope, independent of permissions."""
    request = _mapping(request)
    evidence = _mapping(request.get("evidence"))
    checks = _mapping(evidence.get("checks"))
    checked = evidence.get("checked")
    checked = [_text(k) for k in checked if _text(k)] if isinstance(checked, list) else []
    missing = [k for k in ("requirement", "question", "kb", "target") if not _text(request.get(k))]
    missing.extend("evidence." + k for k in SOURCES if k not in checked)
    causes, proposed, trace = [], [], {}
    for step in dict.fromkeys((*REQUIRED, *checks)):
        raw = checks.get(step)
        state = _text(raw.get("result") if isinstance(raw, dict) else raw).lower()
        trace[step] = state or "unknown"
        if isinstance(raw, dict) and not raw.get("evidence"):
            missing.append("checks." + step + ".evidence")
        if state == "missing" and step in ("method", "content"):
            proposed.append(step + "_gap")
        elif state in ("fail", "missing"):
            causes.append(step)
        elif state == "conflict":
            causes.append("conflict")
        elif state != "pass" and not (state == "not_applicable" and step not in REQUIRED):
            missing.append("checks." + step)
    if "content" not in checks and "method" not in checks:
        missing.append("checks.content_or_method")
    applicable = evidence.get("applicable", [])
    if isinstance(applicable, list):
        missing.extend("checks." + step for step in applicable
                       if isinstance(step, str) and (step not in checks or trace.get(step) == "not_applicable"))
        if any(not _text(step) for step in applicable):
            missing.append("evidence.applicable")
    else:
        missing.append("evidence.applicable")
    if evidence.get("conflicts"):
        causes.append("conflict")
    if "revision" in evidence and evidence["revision"] != request.get("revision"):
        causes.append("stale_evidence")
    groups = _groups(request, evidence["gaps"], causes, missing) if "gaps" in evidence else []
    local = _recovery(request, _mapping(evidence["recovery"]), causes, missing) if "recovery" in evidence else None
    dates = evidence.get("validity", [])
    if not isinstance(dates, list) or not all(isinstance(d, dict) for d in dates):
        dates = []
        missing.append("evidence.validity")
    asked = request.get("date", _mapping(request.get("conditions")).get("date"))
    validity = flags("UNDETERMINED", sources=dates, asked=asked)
    missing.extend(row["field"] for row in validity["missing"])
    if any(row["validity"] in ("EXPIRED", "NOT_YET_VALID") for row in validity["validity"]):
        causes.append("source_validity")
    if missing:
        causes.append("incomplete_evidence")
    causes = list(dict.fromkeys(causes))
    eligible = bool(proposed and not causes)
    proposal = None
    if eligible:
        proposal = dict(
            requirement=request["requirement"], decision=evidence.get("decision") or request["requirement"],
            questions=[request["question"]], conditions=request.get("conditions"), revision=request.get("revision"),
            checked=checked, candidate_sources=request.get("sources"), estimated_effort=evidence.get("estimated_effort", request.get("estimate")),
            beneficiary=evidence.get("beneficiary") or "original decision owner",
            local_coverage=dict(sources=checked, checks=trace, recovery=local),
            verification=evidence.get("verification") or ("Check the original procedure selection and exact source revision."
                                                           if "method_gap" in proposed else
                                                           "Check the independent expected claim under its exact source revision."),
            uncertainty=evidence.get("uncertainty") or "Local coverage cannot establish what an external source contains.",
            expected_benefit=evidence.get("expected_benefit") or "Supply evidence for " + request["requirement"],
            target=dict(kb=request["kb"], change=request["target"]),
            options=["Research the question directly.", "Supply a source with its edition and locator.",
                     "Approve a scoped agent search for this question and these sources."],
            authority="NONE")
    result = ("CONFLICT" if "conflict" in causes else "UNKNOWN" if missing else
              "FAIL" if causes or proposed else "PASS")
    return dict(eligible=eligible, causes=causes or proposed, reported_gaps=proposed, checks=trace,
                check_evidence={step: value.get("evidence") for step, value in checks.items() if isinstance(value, dict)},
                conflicts=evidence.get("conflicts"),
                owners={c: OWNERS.get(c, "evidence reviewer") for c in causes},
                checked=checked, groups=groups, local_recovery=local, proposal=proposal,
                missing=list(dict.fromkeys(missing)), status=result,
                information="INCOMPLETE" if missing else "COMPLETE",
                validity=validity["validity"],
                authority="NONE")
