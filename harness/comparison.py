"""Caller-owned comparison of independent reports from a single work revision."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import deepcopy
import json
import os
from pathlib import Path
from time import perf_counter

from . import reporting
from .state import digest, encode, prose_key, require, stage_publication, text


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


def verify_document(receipt, *, directory=None):
    """Verify an archived attempt within its own directory, never at the latest live path."""
    path = Path(receipt["path"])
    if directory is not None:
        if path.name in ("", ".", ".."):
            return False
        path = Path(directory) / path.name
    try:
        return (not path.is_symlink() and path.is_file()
                and digest(path.read_bytes()) == receipt["sha256"])
    except OSError:
        return False


def _layout(record):
    # Apply only bounded presentation choices. A retrieved example supplies no executable instructions.
    return {key: deepcopy(record[key]) for key in ("section_order", "overview_image", "overview_caption", "result_table", "markdown_only", "shared_method")
            if key in record}


def _same_use(candidate, scope):
    # Only the human audience label is prose. Keep project, purpose and every pin exact.
    if not isinstance(candidate, dict) or set(candidate) != set(scope):
        return False
    return (prose_key(candidate["reader"]) == prose_key(scope["reader"])
            and all(candidate[k] == scope[k] for k in scope if k != "reader"))


def select_report_choice(use, decisions=(), lookup=None):
    """Match the caller's reader and task before either writer sees the evidence."""
    scope = {k: text(use[k]) for k in ("project", "reader", "purpose", "medium")}
    scope.update({k: text(use[k]) for k in ("stage", "rights_revision", "procedure_revision",
                                           "source_revision", "domain", "report_id") if k in use})
    result = dict(scope=scope, basis="request", rejected=[], discovery="not needed")
    matches = []
    for decision in decisions:
        if not _same_use(decision.get("scope"), scope):
            continue
        if (decision.get("status") != "adopted" or not decision.get("rationale")
                or decision.get("current", True) is not True or decision.get("permitted", True) is not True
                or any(not isinstance(pin, dict) or pin.get("current", True) is not True
                       or pin.get("permitted", True) is not True for pin in decision.get("sources", []))):
            result["rejected"].append(dict(reason="no applicable adopted decision"))
            continue
        matches.append(decision)
    if "instruction" in use:
        choice = text(use["instruction"])
        project_layout = _layout(matches[0]) if len(matches) == 1 else {}
        result.update(choice=choice, **{**project_layout, **_layout(use)})
        if matches:
            result["alternatives"] = [d["id"] for d in matches]
            if any(d["id"] != choice for d in matches):
                result["mismatch"] = "The explicit choice differs from the applicable project decision."
        return result
    if len(matches) == 1:
        selected = matches[0]
        return dict(result, basis="project", choice=text(selected["id"]),
                    rationale=text(selected["rationale"]), sources=deepcopy(selected.get("sources", [])),
                    **_layout(selected))
    if matches:
        return dict(result, basis="conflict", alternatives=[d["id"] for d in matches])
    result.update(basis="request only", discovery="no authorized lookup")
    # The caller supplies the document properties. Discovery never grants authority.
    if isinstance(use.get("template_scope"), dict):
        from .template_selection import recommend
        result["templates"] = recommend(use["template_scope"], limit=use.get("template_display_count", 3))
    if lookup is None:
        return result
    try:
        # The project performs authorized search and source expansion. Never fetch while rendering.
        response = lookup(deepcopy(scope))
        result["discovery"] = text(response["status"])
        ideas = []
        for example in response["examples"]:
            if (not isinstance(example, dict) or not _same_use(example.get("scope", scope), scope)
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


def _by_id(rows):
    index = {}
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, dict) and isinstance(row.get("id"), str):
                index.setdefault(row["id"], []).append(row)
    return index


_CHECK_PINS = ("criterion", "target", "occurrence", "conditions", "limits", "unit", "observation",
               "evidence_revision", "source_revision", "reference", "region", "scope_source",
               "permitted_operations", "procedure_revision", "evidence_requirement", "evidence_digest")


def _scope_inputs(task, baseline, revision):
    """Combine independent project duties with explicit requests before investigation."""
    checks = task.get("expected_checks", [])
    require(isinstance(checks, list), "expected checks must be a list")
    if baseline is None:
        return checks
    require(isinstance(baseline, dict) and baseline.get("work_revision") == revision
            and baseline.get("request_id") == task["request_id"], "scope belongs to another request or revision")
    text(baseline["source_revision"])
    duties = baseline.get("expected_checks")
    require(isinstance(duties, list) and duties, "missing independent duties")
    merged = {}
    for group in (duties, checks):
        seen = set()
        for item in group:
            require(isinstance(item, dict), "invalid check")
            key = text(item.get("id"))
            require(key not in seen, "duplicate expected check identity")
            seen.add(key)
            require(key not in merged or encode(merged[key]) == encode(item),
                    "different duties share a check identity")
            merged[key] = deepcopy(item)
    task["expected_checks"] = list(merged.values())
    return task["expected_checks"]


def _identity_matches(duty, finding):
    """A scoped finding identifies its target unless the independent duty names another recipient."""
    expected = duty.get("finding_identity")
    if "finding_identity" not in duty:
        if not all(key in duty for key in ("finding_id", "region", "scope_source")):
            return True
        expected = duty.get("target")
    aliases = duty.get("identity_aliases", [])
    return (isinstance(expected, str) and bool(expected.strip()) and isinstance(aliases, list)
            and all(isinstance(alias, str) and alias.strip() for alias in aliases)
            and finding.get("identity") in (expected, *aliases))


def _reconcile_inventory(expected, findings):
    """Trace results back to independent duties and isolate unapproved scope changes."""
    owners = {}
    check_ids = set()
    for duty in expected:
        check_ids.add(duty["id"])
        owners.setdefault(duty.get("finding_id", duty["id"]), []).append(duty)
    gaps, withheld = [], []
    for field, permitted in (("check_results", check_ids), ("delivery", owners)):
        rows = findings.get(field, [])
        require(isinstance(rows, list), "invalid investigation records")
        duplicates = {key for key, items in _by_id(rows).items() if len(items) > 1}
        retained = []
        for index, row in enumerate(rows):
            ident = row.get("id") if isinstance(row, dict) else None
            reason = None
            if not isinstance(ident, str) or ident not in permitted:
                reason = "no matching duty in the independent inventory"
            elif ident in duplicates:
                reason = "duplicate result identity"
            elif field == "delivery":
                for duty in owners[ident]:
                    if not _identity_matches(duty, row):
                        reason = "missing or different finding identity"
                        break
                    if any(k in duty and encode(row.get(k)) != encode(duty[k])
                           for k in ("scope_role", "region", "scope_source", "permitted_operations")):
                        reason = "the finding changes the authorized scope"
                        break
            if reason:
                # The caller retains the original investigation. Writers receive no unscoped advice.
                withheld.append(dict(field=field, index=index, digest=digest(row), reason=reason))
                gaps.append(dict(id=f"{field}-{index}", criterion="Review the investigation scope", missing=reason))
            else:
                retained.append(row)
        if field in findings:
            findings[field] = retained
    return gaps, withheld


def _reader_gaps(coverage, expected, delivery=None):
    """One entry per occurrence. Preserve all reasons in the machine record."""
    findings = _by_id(delivery)
    criteria = {item["id"]: item for item in expected}
    groups = {}
    for gap in coverage:
        key = (encode(gap.get("id")), gap["criterion"])
        groups.setdefault(key, []).append(gap)
    lines = []
    for (_, title), gaps in groups.items():
        ident = gaps[0].get("id")
        duty = criteria.get(ident, {}) if isinstance(ident, str) else {}
        labels = [v for v in (duty.get("target"), duty.get("occurrence"))
                  if isinstance(v, str) and v and v != title]
        reasons = list(dict.fromkeys(g["missing"] for g in gaps))
        if "no conclusive engineering result" in reasons and "missing or incomplete supporting evidence" in reasons:
            reasons.remove("no conclusive engineering result")
            reasons.remove("missing or incomplete supporting evidence")
            reasons.insert(0, "the available evidence cannot establish the result")
        detail = ". ".join(reasons)
        proof = duty.get("evidence_requirement")
        if isinstance(proof, str) and proof:
            detail += ". Required evidence — " + proof
        matches = findings.get(duty.get("finding_id", ident), []) if duty else []
        if len(matches) == 1 and matches[0].get("verdict") == "UNKNOWN":
            row = matches[0]
            facts = row.get("missing_facts")
            if isinstance(facts, list):
                for fact in facts:
                    if isinstance(fact, dict) and isinstance(fact.get("fact"), str) and fact["fact"].strip():
                        detail += ". Missing evidence — " + fact["fact"].rstrip(".")
            for key, label in (("action", "Proposed investigation"), ("check", "Verification")):
                if isinstance(row.get(key), str) and row[key].strip():
                    detail += ". " + label + " — " + row[key].rstrip(".")
        lines.append("- " + " — ".join([*labels, title, detail]).rstrip(".") + ".")
    return "\n".join(lines)


def _has_evidence(value):
    """Reject nested empty placeholders. A measured zero inside a record remains data."""
    if isinstance(value, dict):
        return any(_has_evidence(item) for item in value.values())
    if isinstance(value, list):
        return any(_has_evidence(item) for item in value)
    if isinstance(value, str):
        return bool(value.strip())
    return value is not None


def _check_scope(expected, findings, revision):
    """Keep the caller's independent work list even when both writers omit an item."""
    observed = _by_id(findings.get("check_results"))
    delivery = _by_id(findings.get("delivery"))
    gaps, results = [], []
    for criterion in expected:
        ident = text(criterion["id"])
        rows = observed.get(ident, [])
        row = rows[0] if len(rows) == 1 else {}
        verdict = row.get("verdict", row.get("status"))
        execution = row.get("execution")
        reasons = []
        if not rows:
            reasons.append("no check record")
        elif len(rows) != 1:
            reasons.append("conflicting or duplicate check records")
        else:
            if row.get("revision") != revision:
                reasons.append("check applies to a different work revision")
            for key in _CHECK_PINS:
                # The evidence itself supplies the digest below. Also check a writer's explicit claim.
                if key == "evidence_digest" and key not in row:
                    continue
                if key in criterion and (key not in row or encode(row[key]) != encode(criterion[key])):
                    reasons.append("missing or different " + key.replace("_", " "))
            if execution is not None and execution != "ran":
                reasons.append("the operation did not run successfully")
            if verdict not in ("PASS", "FAIL"):
                reasons.append("no conclusive engineering result")
            proof = row.get("evidence")
            if (not proof or not _has_evidence(proof)
                    or row.get("evidence_status", "complete") != "complete"):
                reasons.append("missing or incomplete supporting evidence")
            if "evidence_digest" in criterion and digest(row.get("evidence")) != criterion["evidence_digest"]:
                reasons.append("evidence content changed")
            if "verdict" in row and "status" in row and row["status"] != verdict:
                reasons.append("conflicting check outcomes")
        finding_id = criterion.get("finding_id", ident)
        matches = delivery.get(finding_id, [])
        if len(matches) > 1:
            reasons.append("duplicate finding identity")
        elif not matches and ("finding_id" in criterion or "finding_identity" in criterion or "subject" in criterion
                              or "finding_evidence_digest" in criterion or criterion.get("recommendation_required")):
            reasons.append("missing required finding")
        elif matches:
            finding = matches[0]
            if not _identity_matches(criterion, finding):
                reasons.append("missing or different finding identity")
            if finding.get("verdict") != verdict:
                reasons.append("the finding and the check disagree")
            for key in ("subject", "region", "scope_source", "permitted_operations"):
                if key in criterion and encode(finding.get(key)) != encode(criterion[key]):
                    reasons.append("the finding changed " + key.replace("_", " "))
            if ("finding_evidence_digest" in criterion
                    and digest(finding.get("evidence")) != criterion["finding_evidence_digest"]):
                reasons.append("the finding changed the reviewed evidence")
            if (criterion.get("recommendation_required") and "FAIL" in (verdict, finding.get("verdict"))
                    and not (finding.get("method") and finding.get("action") and finding.get("check"))):
                reasons.append("the defect lacks a remedy, method or verification")
        unverified = []
        if execution is None:
            unverified.append("execution")
        if "evidence_status" not in row:
            unverified.append("evidence sufficiency")
        if not any(criterion.get(key) is not None for key in ("evidence_revision", "source_revision", "evidence_digest")):
            unverified.append("evidence revision")
        results.append(dict(id=ident, execution=execution, verdict=verdict, unverified=unverified,
                            evidence_status=row.get("evidence_status"), discrepancies=reasons))
        gaps.extend(dict(id=ident, missing=reason, criterion=criterion["criterion"]) for reason in reasons)
    return gaps, results


def _questions(findings):
    """Keep scoped IDs. An absent probe is different from a probe that returned no questions."""
    context = findings.get("functional_context")
    probes = findings.get("functional_investigation")
    groups = []
    if isinstance(context, dict) and isinstance(context.get("questions"), list):
        questions = list(context["questions"])
        known = {(q.get("id"), q.get("evidence_requirement")) for q in questions if isinstance(q, dict)}
        questions.extend(q for q in context.get("follow_up") or [] if isinstance(q, dict)
                         and (q.get("id"), q.get("evidence_requirement")) not in known)
        groups.append((None, "questions", questions, context.get("question_coverage")))
    elif isinstance(probes, dict):
        for duty, probe in probes.items():
            if isinstance(probe, dict):
                for kind, questions in probe.items():
                    if isinstance(questions, list) and kind not in ("question_coverage", "scoped_gaps"):
                        groups.append((duty, kind, questions, probe.get("question_coverage")))
    if not groups:
        return None, []
    result = []
    for duty, kind, questions, coverage in groups:
        outcomes = {(r["question_id"], r.get("evidence_requirement")): r for r in coverage or []
                    if isinstance(r, dict) and isinstance(r.get("question_id"), str)
                    and isinstance(r.get("evidence_requirement"), (str, type(None)))}
        scoped = []
        for q in questions:
            if not isinstance(q, dict) or not isinstance(q.get("id"), str):
                continue
            row = outcomes.get((q["id"], q.get("evidence_requirement")), {})
            scoped.append(dict(id=q["id"], identity=row.get("identity"), status=row.get("status")))
        result.append(dict(duty=duty, operation=kind, questions=scoped))
    return sum(len(group["questions"]) for group in result), result


def _without_diagnostics(body, diagnostic):
    if diagnostic:
        before, separator, after = body.rpartition(diagnostic)
        if separator:
            return before + after
    return body


def _publication_checks(path, expected, diagnostic=None):
    """Check only explicit literal and local illustration obligations in the saved document."""
    import re
    issues = []
    if not expected:
        return issues
    body = path.read_text(encoding="utf-8") if path.suffix == ".md" else None
    if body is not None:
        body = _without_diagnostics(body, diagnostic)
        body = re.sub(r"<!--.*?(?:-->|\Z)", "", body, flags=re.S)
        body = re.sub(r"(?ms)^ {0,3}(`{3,}|~{3,})[^\n]*\n.*?(?:^ {0,3}\1[ \t]*$|\Z)", "", body)
    headings = list(re.finditer(r"^(#{1,6})[ \t]+(.+?)[ \t]*$", body or "", re.M))
    for criterion in expected:
        ident = criterion["id"]
        # A citation, neighboring section or repeated overview cannot prove a local statement.
        for section in criterion.get("required_sections", []):
            heading = text(section["heading"])
            values = section["literals"]
            require(isinstance(values, list) and values, "a section requires visible evidence")
            matches = [(index, match) for index, match in enumerate(headings)
                       if match.group(2).strip() == heading]
            if len(matches) != 1:
                issues.append(dict(id=ident, missing="unique required heading", heading=heading))
                continue
            index, start = matches[0]
            stop = next((h.start() for h in headings[index+1:] if len(h[1]) <= len(start[1])), len(body))
            content = body[start.end():stop]
            content = re.sub(r"\]\([^)]*\)", "]", content)
            for value in values:
                if text(value) not in content:
                    issues.append(dict(id=ident, missing="required section evidence", heading=heading, value=value))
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


def _writer_capture(store, current, record, revision):
    """Select the local owner before starting either direct writer."""
    from . import incidents, policy
    from .state import Store
    try:
        owner = store if store is not None else Store()
        if (not current.resolve().is_relative_to(owner.project) or not incidents.enabled(owner)
                or not policy.resolve(owner, owner.snapshot())["harness"]):
            return None
        request = record.get("request_id")
        if not incidents._identifier(request):
            return None
        return owner, dict(request_id=request, caller="library", channel="worker",
                           work_revision=revision if incidents._identifier(revision) else digest(revision),
                           input_digest=digest(record))
    except Exception:
        return None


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

    diagnostic = None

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
        nonlocal diagnostic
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
        drafting = perf_counter()
        result = reporting.report(json.loads(saved), store=store, settings=effective, **draft_options)
        drafted = perf_counter()
        require(result["markdown"], "renderer produced no supported content")
        require(not source.is_symlink() and digest(source.read_bytes()) == fingerprint,
                "findings changed during drafting")
        body, marker, sources = result["markdown"].partition("\n## Sources\n")
        if coverage:
            diagnostic = "\n\n## Checks that need more evidence or review\n\n" + _reader_gaps(
                coverage, record.get("expected_checks", []), record.get("delivery"))
            body += diagnostic
        body += f"\n\nWork revision {revision}\n"
        body += marker + sources
        delivery = result.get("delivery") or {}
        return dict(path=str(target), sha256=_publish(target, body.encode()),
                    drafting_s=drafted-drafting, publication_s=perf_counter()-drafted,
                    source=str(source), source_sha256=fingerprint, source_bytes=len(raw),
                    status="REVIEW" if coverage and result["status"] == "RENDERED" else result["status"],
                    gaps=result["gaps"], writing=result.get("writing", {}),
                    counts={key: len(delivery.get(key, [])) for key in ("proposals", "gaps", "conflicts")})

    capture = _writer_capture(store, current, record, revision)

    def timed(name, action):
        trace = {}
        def observe(status, **extra):
            if capture is None:
                return
            try:
                from .failure_observation import append_operation
                owner, common = capture
                fields = dict(common, operation="report." + name, attempt_id=trace["attempt_id"],
                              status=status, **extra)
                ident = append_operation(owner, fields)
                if ident:
                    trace["event_ids"].append(ident)
                else:
                    trace["capture_gap"] = True
            except Exception:
                trace["capture_gap"] = True

        if capture is not None:
            from secrets import token_hex
            trace.update(attempt_id=token_hex(16), event_ids=[])
            observe("STARTED")
        begin = perf_counter()
        try:
            result = action()
        except Exception as error:
            result = dict(error=(type(error).__name__ if isinstance(record, dict) and record.get("withhold_fields")
                                 else f"{type(error).__name__}: {error}"))
        finish = perf_counter()
        if "error" in result:
            observe("FAILED", elapsed_s=finish-begin, failure_code="writer_failed")
        else:
            observe("RETURNED", elapsed_s=finish-begin, output_digest=result["sha256"])
        return dict(result, revision=revision, scope=deepcopy(scope), coverage_gaps=deepcopy(coverage),
                    start_s=begin-started, finish_s=finish-started, **trace)

    receipts = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = {pool.submit(timed, name, action): name for name, action in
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
    review_started = perf_counter()
    for branch in receipts.values():
        if "error" in branch:
            continue
        path = Path(branch["path"])
        try:
            issues = _publication_checks(path, publication_checks, diagnostic if path == target else None)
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
    shared = []
    for issue in receipts["current"].get("publication_gaps", []):
        if issue in receipts["pipeline"].get("publication_gaps", []) and issue not in shared:
            shared.append(issue)
    return dict(revision=revision, elapsed_s=perf_counter()-started, overlap_s=overlap,
                review_s=perf_counter()-review_started, shared_publication_gaps=shared,
                comparable=comparable and not coverage and receipts["pipeline"].get("status") != "BLOCKED",
                **receipts)


def investigate_and_compare(request, current_path, investigate, write_current, *, revision,
                            decisions=(), lookup=None, procedure=None, scope_baseline=None, **options):
    """Keep preparation, engineering work, ordinary publication and rendering distinct."""
    start = perf_counter()
    task = deepcopy(request)
    withheld = task.get("withhold_fields", [])
    require(isinstance(withheld, list) and all(isinstance(k, str) and k for k in withheld),
            "supply a list of restricted field names")
    scope_baseline = deepcopy(scope_baseline)
    expected = deepcopy(_scope_inputs(task, scope_baseline, revision))
    require(isinstance(expected, list) and all(isinstance(item, dict) for item in expected),
            "expected checks must be a list of criteria")
    require(len({text(c["id"]) for c in expected}) == len(expected), "duplicate expected check identity")
    for criterion in expected:
        text(criterion["criterion"])
        require(criterion.get("target") not in (None, ""), "missing check target")
        if "finding_id" in criterion:
            text(criterion["finding_id"])
        if "subject" in criterion:
            text(criterion["subject"])
        sections = criterion.get("required_sections", [])
        require(isinstance(sections, list), "required_sections must be a list")
        for section in sections:
            require(isinstance(section, dict) and isinstance(section.get("literals"), list)
                    and section["literals"], "missing section evidence")
            text(section.get("heading"))
            for value in section["literals"]:
                text(value)
    protected = {*_CHECK_PINS, "required_sections", "literals", "heading", "execution", "evidence_status", "expected_checks", "finding_id",
                 "request_id", "work_revision", "coverage_gaps", "report_choice", "check_results",
                 "criterion", "status", "target", "evidence", "verdict", "requirement", "consequence",
                 "missing_facts", "conflict", "uncertainty", "unit", "units", "conditions", "action", "check"}
    if scope_baseline is not None:
        protected.update({"scope_role", "id"})
    if any("finding_identity" in d or all(k in d for k in ("finding_id", "region", "scope_source"))
           for d in expected):
        protected.update({"identity", "finding_identity", "identity_aliases"})
    if any("subject" in duty for duty in expected):
        protected.add("subject")
    require(not protected.intersection(withheld), "disclosure policy excludes required work identity or scope")
    if "report_use" in task:
        task["report_choice"] = select_report_choice(task["report_use"], decisions, lookup)
    if procedure is not None:
        from .operations import prepare_functional_context, record_functional_question_coverage

        # Use the project-selected procedure before any observations exist.
        context, _ = prepare_functional_context(dict(task, work_revision=revision), procedure, {}, {})
        task["functional_context"] = context
    source_ids = {"request": {d["id"] for d in request.get("expected_checks", [])},
                  "project": {d["id"] for d in (scope_baseline or {}).get("expected_checks", [])}}
    prepared = perf_counter()
    findings = deepcopy(investigate(deepcopy(task)))
    require(findings.get("request_id") == task["request_id"], "investigation request differs")
    require(findings.get("work_revision") == revision, "investigation revision differs")
    if "original_request" in task:
        # Keep the caller’s purpose even when the investigator returns only observations.
        findings["original_request"] = task["original_request"]
    if "report_choice" in task:
        findings["report_choice"] = task["report_choice"]
    if withheld:
        findings = _permitted(findings, set(withheld))
    # Both consumers can use the derived judgment. A missing adapter input affects only conversion.
    try:
        _convert(findings)
    except (ValueError, KeyError, TypeError, AttributeError):
        findings["conversion_error"] = True
    cross_checks, isolated = [], []
    if scope_baseline is not None:
        cross_checks, isolated = _reconcile_inventory(expected, findings)
    findings["coverage_gaps"], outcomes = _check_scope(expected, findings, revision)
    findings["coverage_gaps"].extend(cross_checks)
    if procedure is not None:
        record_functional_question_coverage(context, findings)
        findings["functional_context"] = context
        for question in context["question_coverage"]:
            if question["status"] != "PASS":
                basis = question["basis"]
                findings["coverage_gaps"].append(dict(
                    id=question["identity"], missing=question["gap"],
                    criterion=f"{basis['interface']} — {basis['function']} ({question['evidence_requirement']})"))
    if expected:
        # The callback can change its own copy but cannot redefine the acceptance criteria.
        findings["expected_checks"] = deepcopy(expected)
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
    questions, question_groups = _questions(findings)
    receipt.update(request_id=task["request_id"], question_groups=question_groups, check_outcomes=outcomes,
                   isolated_results=isolated,
                   duty_sources={item["id"]: [origin for origin, ids in source_ids.items() if item["id"] in ids]
                                 for item in expected},
                   scope_baseline_sha256=digest(scope_baseline) if scope_baseline else None,
                   scope_source_revision=scope_baseline["source_revision"] if scope_baseline else None,
                   expected_checks_sha256=digest(expected) if expected else None,
                   coverage_complete=(not checks and not any(r["unverified"] for r in outcomes) if expected else None),
                   intervention_coverage=metrics.get("intervention_coverage"),
                   investigation_input=task.get("investigation_input", "unspecified"))
    if expected and checks:
        receipt["comparable"] = False
    receipt["reported_measurements"] = {key: metrics[key] for key in
        ("reused_evidence", "repeated_lookups", "manual_interventions", "retrieval_attempts",
         "required_interventions", "avoidable_interventions") if key in metrics}
    receipt.update(incomplete_checks=checks, total_s=perf_counter()-start, preparation_s=prepared-start,
                   investigation_s=finished-prepared, report_choice=findings.get("report_choice"),
                   questions=questions,
                   unresolved=[r["id"] for r in rows if r.get("missing_facts") or
                               r.get("conflict") or r.get("verdict") == "UNKNOWN"])
    for key in ("proposals", "gaps", "conflicts"):
        receipt[key] = receipt["pipeline"].get("counts", {}).get(key)
    return receipt
