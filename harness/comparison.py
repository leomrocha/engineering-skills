"""Caller-owned comparison of independent reports from a single work revision."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import deepcopy
import json
import os
from pathlib import Path
from time import perf_counter

from . import reporting
from .state import digest, encode, require, stage_publication, text


def _publish(path, content):
    """Reuse identical bytes or publish once. Never replace an existing file."""
    prepared = stage_publication(path, content)
    candidate = path.with_name(prepared["candidate"])
    try:
        try:
            os.link(candidate, path)
        except FileExistsError:
            require(not path.is_symlink() and path.is_file() and path.read_bytes() == content,
                    f"{path} differs. Preserve edits and use a new revision directory.")
    finally:
        candidate.unlink(missing_ok=True)
    directory = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)
    return digest(content)


def verify_document(receipt):
    path = Path(receipt["path"])
    try:
        return (not path.is_symlink() and path.is_file()
                and digest(path.read_bytes()) == receipt["sha256"])
    except OSError:
        return False


def _layout(record):
    # Apply only bounded presentation choices. A retrieved example supplies no executable instructions.
    return {key: deepcopy(record[key]) for key in ("section_order", "overview_image", "overview_caption", "result_table")
            if key in record}


def select_report_choice(use, decisions=(), lookup=None):
    """Match the caller's reader and task before either writer sees the evidence."""
    scope = {k: text(use[k]) for k in ("project", "reader", "purpose", "medium")}
    scope.update({k: text(use[k]) for k in ("stage", "rights_revision", "procedure_revision",
                                           "source_revision", "domain", "report_id") if k in use})
    result = dict(scope=scope, basis="request", rejected=[], discovery="not needed")
    if "instruction" in use:
        return dict(result, choice=text(use["instruction"]), **_layout(use))
    matches = []
    for decision in decisions:
        if decision.get("scope") != scope:
            continue
        if (decision.get("status") != "adopted" or not decision.get("rationale")
                or decision.get("current", True) is not True or decision.get("permitted", True) is not True
                or any(not isinstance(pin, dict) or pin.get("current", True) is not True
                       or pin.get("permitted", True) is not True for pin in decision.get("sources", []))):
            result["rejected"].append(dict(reason="no applicable adopted decision"))
            continue
        matches.append(decision)
    if len(matches) == 1:
        selected = matches[0]
        return dict(result, basis="project", choice=text(selected["id"]),
                    rationale=text(selected["rationale"]), sources=deepcopy(selected.get("sources", [])),
                    **_layout(selected))
    if matches:
        return dict(result, basis="conflict", alternatives=[d["id"] for d in matches])
    result.update(basis="request only", discovery="no authorized lookup")
    if lookup is None:
        return result
    try:
        # The project performs authorized search and source expansion. Never fetch while rendering.
        response = lookup(deepcopy(scope))
        result["discovery"] = text(response["status"])
        ideas = []
        for example in response["examples"]:
            if (not isinstance(example, dict) or example.get("scope", scope) != scope
                    or example.get("permitted") is not True or example.get("current") is not True
                    or not all(example.get(k) for k in ("id", "source", "revision", "locator", "benefit",
                                                        "requires", "limitations", "cost"))):
                result["rejected"].append(dict(reason="missing rights, source pin or applicability"))
                continue
            ideas.append({**{k: deepcopy(example[k]) for k in ("id", "source", "revision", "locator",
                                                              "benefit", "requires", "limitations", "cost")},
                          **_layout(example)})
        result["ideas"] = ideas
        if use.get("delegated") is True and response.get("status") == "complete":
            candidates = [i for i in ideas if i["id"] == response.get("preferred")]
            if len(candidates) == 1 and response.get("rationale"):
                result.update(basis="trial", choice=candidates[0]["id"], rationale=text(response["rationale"]),
                              **_layout(candidates[0]))
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        result["discovery"] = "lookup failed"
    return result


def _permitted(value, withheld):
    """Apply the caller's disclosure restrictions recursively, including diagnostics and assets."""
    if isinstance(value, dict):
        return {key: _permitted(item, withheld) for key, item in value.items() if key not in withheld}
    if isinstance(value, list):
        return [_permitted(item, withheld) for item in value]
    return value


def _check_scope(expected, findings, revision):
    """Check separately declared criteria against performed work, before publication."""
    observed = {}
    for item in findings.get("check_results", []):
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            observed.setdefault(item["id"], []).append(item)
    gaps = []
    for criterion in expected:
        ident = text(criterion["id"])
        rows = observed.get(ident, [])
        reason = None
        if not rows:
            reason = "no check record"
        elif len(rows) != 1:
            reason = "conflicting or duplicate check records"
        else:
            row = rows[0]
            if row.get("revision") != revision or row.get("target") != criterion.get("target"):
                reason = "check applies to a different target or revision"
            elif "criterion" in row and row["criterion"] != criterion["criterion"]:
                reason = "check applies to a different criterion"
            elif "evidence_revision" in criterion and row.get("evidence_revision") != criterion["evidence_revision"]:
                reason = "check uses different evidence"
            elif row.get("status") not in {"PASS", "FAIL"} or not row.get("evidence"):
                reason = "check lacks a result or supporting evidence"
        if reason:
            gaps.append(dict(id=ident, missing=reason, criterion=text(criterion["criterion"])))
    return gaps


def _publication_checks(path, expected):
    """Check only explicit literal and local illustration obligations in the saved document."""
    import re
    issues = []
    if not expected:
        return issues
    body = path.read_text(encoding="utf-8") if path.suffix == ".md" else None
    if body is not None:
        body = re.sub(r"<!--.*?(?:-->|\Z)", "", body, flags=re.S)
        body = re.sub(r"(?ms)^ {0,3}(`{3,}|~{3,})[^\n]*\n.*?(?:^ {0,3}\1[ \t]*$|\Z)", "", body)
    for criterion in expected:
        ident = criterion["id"]
        require(type(criterion.get("required_literals", [])) is list, "required_literals must be a list")
        for value in criterion.get("required_literals", []):
            if body is None or text(value) not in body:
                issues.append(dict(id=ident, missing="required text or value", value=value))
        for name, fingerprint in criterion.get("required_images", {}).items():
            defect = None
            if not reporting._figure(name, {name: fingerprint}):
                defect = "unsupported image reference"
            elif body is None or not re.search(r"(?<![\\`])!\[[^\]\n]+\]\(" + re.escape(name) + r"\)", body):
                defect = "required illustration absent"
            elif not verify_document(dict(path=path.parent / name, sha256=fingerprint)):
                defect = "missing or changed illustration"
            if defect:
                issues.append(dict(id=ident, missing=defect, image=name))
    return issues


def _convert(record):
    if "delivery" not in record and "assessments" in record:
        from .decisions import combine_investigations, produce_characteristic_delivery
        basis = (combine_investigations(record["investigations"]) if "investigations" in record
                 else record["investigation"])
        record["delivery"] = produce_characteristic_delivery(basis, record["assessments"])
    return record


def compare_reports(request, current_path, write_current, *, revision, store=None,
                    settings=None, on_ready=None, publication_checks=(), review_document=None, **draft_options):
    """Run the caller and the pipeline independently. Keep the saved work record private."""
    started = perf_counter()
    revision = text(revision)
    current = Path(current_path)
    target = current.with_suffix(".pipeline.md")
    source = current.with_name("result.json")
    require(current != source, "ordinary output conflicts with the private work record")
    record = deepcopy(request)
    if isinstance(record, dict) and record.get("withhold_fields"):
        record = _permitted(record, set(record["withhold_fields"]))
    context = record.get("report_choice") if isinstance(record, dict) else None
    scope = context.get("scope", {}) if isinstance(context, dict) else {}
    coverage = record.get("coverage_gaps", []) if isinstance(record, dict) else []

    def ordinary():
        require(not current.exists() and not current.is_symlink(), "preserve existing ordinary report")
        observed = write_current(current, revision)
        if isinstance(observed, dict):
            require(observed.get("scope") == scope, "ordinary report scope differs")
            observed = observed.get("revision")
        require(observed == revision, "current report revision differs")
        require(current.is_file() and not current.is_symlink(), "current report missing")
        return dict(path=str(current), sha256=digest(current.read_bytes()))

    def pipeline():
        require(current.suffix == ".md" and scope.get("medium", "markdown") == "markdown",
                "automatic output supports Markdown only")
        require(type(record) is dict and "markdown" not in record,
                "supply structured findings without prior Markdown")
        require(record.get("work_revision", revision) == revision, "findings revision differs")
        record["work_revision"] = revision
        if record.get("conversion_error"):
            raise ValueError("assessment lacks the inputs for automatic conversion")
        raw = encode(record)
        fingerprint = _publish(source, raw)
        saved = source.read_bytes()
        require(digest(saved) == fingerprint, "saved findings changed")
        effective = reporting.read_settings(store) if store is not None else settings
        result = reporting.report(json.loads(saved), store=store, settings=effective, **draft_options)
        require(result["markdown"], "renderer produced no supported content")
        require(not source.is_symlink() and digest(source.read_bytes()) == fingerprint,
                "findings changed during drafting")
        body = result["markdown"]
        if coverage:
            body += "\n\n" + "\n".join(f"- {gap['criterion']} — {gap['missing']}." for gap in coverage)
        body += f"\n\nWork revision {revision}\n"
        delivery = result.get("delivery") or {}
        return dict(path=str(target), sha256=_publish(target, body.encode()),
                    source=str(source), source_sha256=fingerprint, source_bytes=len(raw),
                    status="REVIEW" if coverage and result["status"] == "RENDERED" else result["status"],
                    gaps=result["gaps"], writing=result.get("writing", {}),
                    counts={key: len(delivery.get(key, [])) for key in ("proposals", "gaps", "conflicts")})

    def timed(action):
        begin = perf_counter()
        try:
            result = action()
        except Exception as error:
            result = dict(error=(type(error).__name__ if isinstance(record, dict) and record.get("withhold_fields")
                                 else f"{type(error).__name__}: {error}"))
        return dict(result, revision=revision, scope=deepcopy(scope), coverage_gaps=deepcopy(coverage),
                    start_s=begin-started, finish_s=perf_counter()-started)

    receipts = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = {pool.submit(timed, action): name for name, action in
                (("current", ordinary), ("pipeline", pipeline))}
        for future in as_completed(jobs):
            name = jobs[future]
            receipts[name] = future.result()
            if on_ready:
                try:
                    on_ready(name, deepcopy(receipts[name]))
                except Exception as error:
                    receipts[name]["notification_error"] = type(error).__name__
    overlap = max(0.0, min(r["finish_s"] for r in receipts.values())
                  - max(r["start_s"] for r in receipts.values()))
    for branch in receipts.values():
        if "error" in branch:
            continue
        path = Path(branch["path"])
        try:
            issues = _publication_checks(path, publication_checks)
            if review_document is not None:
                review = review_document(path, revision, deepcopy(scope))
                require(type(review) is list, "document review must return a list of issues")
                issues.extend(review)
            branch["publication_gaps"] = issues
        except Exception as error:
            branch["publication_gaps"] = [dict(missing="document review unavailable", error=type(error).__name__)]
    comparable = (not (isinstance(context, dict) and context.get("basis") == "conflict")
                  and all("error" not in r and not r["publication_gaps"] and verify_document(r)
                          for r in receipts.values()))
    if comparable:
        comparable = verify_document(dict(path=source, sha256=receipts["pipeline"]["source_sha256"]))
    return dict(revision=revision, elapsed_s=perf_counter()-started, overlap_s=overlap,
                comparable=comparable and not coverage and receipts["pipeline"].get("status") != "BLOCKED",
                **receipts)


def investigate_and_compare(request, current_path, investigate, write_current, *, revision,
                            decisions=(), lookup=None, **options):
    """Keep preparation, engineering work, ordinary publication and rendering distinct."""
    start = perf_counter()
    task = deepcopy(request)
    withheld = task.get("withhold_fields", [])
    require(isinstance(withheld, list) and all(isinstance(k, str) and k for k in withheld),
            "supply a list of restricted field names")
    expected = deepcopy(task.get("expected_checks", []))
    require(isinstance(expected, list) and all(isinstance(item, dict) for item in expected),
            "expected checks must be a list of criteria")
    require(len({text(c["id"]) for c in expected}) == len(expected), "duplicate expected check identity")
    protected = {"request_id", "work_revision", "coverage_gaps", "report_choice", "check_results",
                 "criterion", "status", "target", "evidence", "verdict", "requirement", "consequence",
                 "missing_facts", "conflict", "uncertainty", "unit", "units", "conditions", "action", "check"}
    require(not protected.intersection(withheld), "disclosure policy excludes required work identity or scope")
    if "report_use" in task:
        task["report_choice"] = select_report_choice(task["report_use"], decisions, lookup)
    prepared = perf_counter()
    findings = deepcopy(investigate(deepcopy(task)))
    require(findings.get("request_id") == task["request_id"], "investigation request differs")
    require(findings.get("work_revision") == revision, "investigation revision differs")
    if "report_choice" in task:
        findings["report_choice"] = task["report_choice"]
    if withheld:
        findings = _permitted(findings, set(withheld))
    # Both consumers can use the derived judgment. A missing adapter input affects only conversion.
    try:
        _convert(findings)
    except (ValueError, KeyError, TypeError, AttributeError):
        findings["conversion_error"] = True
    findings["coverage_gaps"] = _check_scope(expected, findings, revision)
    if withheld:
        findings = _permitted(findings, set(withheld))
        require("request_id" in findings and "work_revision" in findings and "coverage_gaps" in findings,
                "disclosure policy excludes required work identity or scope")
        findings["withhold_fields"] = withheld
    finished = perf_counter()

    def ordinary(path, rev):
        return write_current(path, rev, deepcopy(findings))

    receipt = compare_reports(findings, current_path, ordinary, revision=revision,
                              publication_checks=expected, **options)
    checks = list(findings["coverage_gaps"])
    rows = findings.get("delivery")
    rows = [r for r in rows if isinstance(r, dict) and isinstance(r.get("id"), str)] if isinstance(rows, list) else []
    for row in rows:
        for field in ("requirement", "evidence", "check", "consequence"):
            if field == "consequence" and row.get("verdict") != "FAIL":
                continue
            if not row.get(field):
                checks.append(dict(id=row["id"], missing=field))
    for name in ("current", "pipeline"):
        branch = receipt[name]
        if "error" not in branch and Path(branch["path"]).suffix == ".md":
            try:
                body = Path(branch["path"]).read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                branch["review_gap"] = "cannot read the saved Markdown"
                receipt["comparable"] = False
                continue
            branch["literal_omissions"] = [
                dict(id=r["id"], field=k) for r in rows
                for k in ("subject", "action", "consequence", "check")
                if isinstance(r.get(k), str) and r[k] not in body]
    metrics = findings.get("measurements", {})
    if not isinstance(metrics, dict):
        metrics = {}
    context = findings.get("functional_context")
    questions = context.get("questions") if isinstance(context, dict) else None
    receipt["reported_measurements"] = {key: metrics[key] for key in
        ("reused_evidence", "repeated_lookups", "manual_interventions", "retrieval_attempts",
         "required_interventions", "avoidable_interventions") if key in metrics}
    receipt.update(incomplete_checks=checks, total_s=perf_counter()-start, preparation_s=prepared-start,
                   investigation_s=finished-prepared, report_choice=findings.get("report_choice"),
                   questions=len(questions) if isinstance(questions, list) else None,
                   unresolved=[r["id"] for r in rows if r.get("missing_facts") or
                               r.get("conflict") or r.get("verdict") == "UNKNOWN"])
    for key in ("proposals", "gaps", "conflicts"):
        receipt[key] = receipt["pipeline"].get("counts", {}).get(key)
    return receipt
