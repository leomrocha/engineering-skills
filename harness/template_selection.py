"""Discover pinned local document guides and compare their stated properties.

A recommendation grants no authority and does not create a document.
"""

from copy import deepcopy
from fractions import Fraction
import hashlib
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent.parent
GUIDE = ROOT / "skills/engineering-format/references/document-guidance.md"
BMAD = GUIDE.parent / "bmad"
PROPERTIES = ("purpose", "stage", "domain", "reader")


def _hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def catalogue():
    """Read the guide's template pins and validate each template and its companions."""
    try:
        guide_bytes = GUIDE.read_bytes()
        guide = guide_bytes.decode("utf-8")
    except (OSError, UnicodeError):
        return {"entries": [], "excluded": [], "gaps": ["The local document guide is unavailable."]}
    pins = dict(re.findall(r"\]\(bmad/([^)]*)\).*?`([0-9a-f]{64})`", guide))
    revision_match = re.search(r"BMAD Method supplies these originals at \[commit `([0-9a-f]{40})`\]", guide)
    revision = revision_match.group(1) if revision_match else None
    entries, excluded, gaps = [], [], []
    for name in pins:
        if not name.startswith("template-") or not name.endswith(".md"):
            continue
        path = BMAD / name
        try:
            if Path(name).name != name or not revision:
                raise ValueError("unsafe source path or missing guide revision")
            if path.is_symlink():
                raise ValueError("template is a symbolic link")
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != pins[name]:
                raise ValueError("digest differs")
            header = raw.decode("utf-8").split("---", 2)[1]
            fields = dict(re.findall(r'^([a-z_]+):\s*"?([^"\n]*?)"?\s*$', header, re.M))
            required = ("template", "version", "description", "not_for", "guidance", "rubric")
            if not all(fields.get(key) for key in required):
                raise ValueError("missing template metadata")
            missing = []
            for companion in (fields["guidance"], fields["rubric"]):
                try:
                    if (Path(companion).name != companion or companion not in pins
                            or (BMAD / companion).is_symlink() or _hash(BMAD / companion) != pins[companion]):
                        missing.append(companion)
                except OSError:
                    missing.append(companion)
            if missing:
                raise ValueError("missing or changed companions: " + ", ".join(missing))
            entries.append(dict(source="BMAD Method", module="skills/method/bmod-method/doc-templates",
                                id=fields["template"], version=fields["version"],
                                revision=revision,
                                digest=pins[name], path=str(path.relative_to(ROOT)),
                                guide=dict(path=str(GUIDE.relative_to(ROOT)),
                                           sha256=hashlib.sha256(guide_bytes).hexdigest()),
                                description=fields["description"], not_for=fields["not_for"],
                                domain=fields.get("domain"), reader=fields.get("reader"),
                                output_type=fields.get("output_type"),
                                companions={key: pins[key] for key in (fields["guidance"], fields["rubric"])}))
        except (OSError, UnicodeError, IndexError):
            reason = "The template source is missing, unreadable or has invalid metadata."
            excluded.append(dict(path=str(path.relative_to(ROOT)), reason=reason))
            gaps.append(f"{name}. {reason}")
        except ValueError as exc:
            excluded.append(dict(path=str(path.relative_to(ROOT)), reason=str(exc)))
            gaps.append(f"{name}: {exc}")
    mappings = {}
    for ident, purpose in re.findall(r"`([a-z][a-z0-9-]+)` for (?:a |an )?([a-z ]+?)(?: before | and |[.,])", guide):
        mappings.setdefault(ident, purpose)
    return dict(entries=entries, excluded=excluded, gaps=gaps, mappings=mappings)


def compare(properties, entries, limit=3, *, request=None):
    """Compare only shared properties; retain disagreements, ties and all eligible entries."""
    result, excluded = [], []
    for original in entries:
        row = deepcopy(original)
        reasons = []
        if row.get("permitted", True) is not True or row.get("current", True) is not True:
            reasons.append("access or revision excludes entry")
        if not row.get("purpose") or not properties.get("purpose"):
            reasons.append("purpose evidence missing")
        elif row["purpose"] != properties["purpose"]:
            reasons.append("purpose differs")
        exclusion_text = row.get("not_for")
        if isinstance(request, str) and isinstance(exclusion_text, str):
            normalized_request = " ".join(re.findall(r"[a-z0-9]+", request.casefold()))
            for clause in re.split(r";|\.(?:\s|$)", exclusion_text):
                wording = re.sub(r"\([^)]*\)", "", clause)
                normalized = " ".join(re.findall(r"[a-z0-9]+", wording.casefold()))
                identifiers = re.findall(r"`([^`]+)`", clause)
                if (normalized and normalized in normalized_request) or any(
                        re.search(r"(?<![\w-])" + re.escape(ident) + r"(?![\w-])", request, re.I)
                        for ident in identifiers):
                    reasons.append("template exclusion matches: " + clause.strip())
                    break
        request_kind = properties.get("request_kind")
        if (isinstance(request_kind, str) and request_kind.strip() and isinstance(row.get("not_for"), str)
                and request_kind.casefold() in row["not_for"].casefold()):
            reasons.append("template exclusion applies: " + request_kind)
        if properties.get("exclusions") and row.get("id") in properties["exclusions"]:
            reasons.append("request excludes entry")
        if reasons:
            excluded.append(dict(id=row.get("id"), reasons=reasons))
            continue
        matched, disagreed, missing = [], [], []
        for key in PROPERTIES:
            if properties.get(key) and row.get(key):
                (matched if properties[key] == row[key] else disagreed).append(key)
            else:
                missing.append(key)
        denominator = len(matched) + len(disagreed)
        row.update(purpose_evidence=dict(purpose=row.get("purpose"), description=row.get("description"),
                                         not_for=row.get("not_for")),
                   matches=matched, disagreements=disagreed, missing=missing,
                   numerator=len(matched), denominator=denominator,
                   score=(len(matched) / denominator if denominator else None))
        result.append(row)
    result.sort(key=lambda row: Fraction(row["numerator"], row["denominator"]) if row["denominator"] else Fraction(-1), reverse=True)
    return dict(candidates=result, displayed=result[:max(0, limit)], excluded=excluded,
                total=len(result), display_count=limit)


def recommend(scope, *, limit=3):
    """Recommend local guides only when the request states a document purpose."""
    found = catalogue()
    entries = [dict(row, purpose=found.get("mappings", {}).get(row["id"])) for row in found["entries"]]
    ranked = compare(scope, entries, limit)
    return dict(**ranked, gaps=found["gaps"], catalogue_exclusions=found["excluded"])


def response_guidance(request, task_scope):
    """Use a validated task scope to describe the facts a result reply needs."""
    purpose = task_scope.get("purpose") or ""
    if not isinstance(purpose, str):
        return {}
    rules = (
        (r"\b(?:incident|postmortem)\b", "incident", ["incident facts", "cause where known", "evidence", "location"]),
        (r"\b(?:test|testing|regression|verification)\b", "test", ["execution evidence", "test outcomes"]),
        (r"\b(?:investigat\w*|diagnos\w*)\b", "investigation", ["findings", "cause where known", "evidence", "location"]),
        (r"\b(?:compar\w*|alternatives|discussion)\b", "comparison", ["alternatives", "criteria", "evidence"]),
        (r"\b(?:background|progress)\b", "progress", ["completed work", "current state"]),
    )
    matches = [(kind, fields) for pattern, kind, fields in rules if re.search(pattern, purpose, re.I)]
    if any(kind == "incident" for kind, _ in matches):
        matches = [(kind, fields) for kind, fields in matches if kind != "investigation"]
    if len(matches) != 1:
        return {"task_scope": deepcopy(task_scope), "unresolved": ["response purpose"]}
    kind, fields = matches[0]
    views = {"test": "inspection", "investigation": "inspection", "incident": "inspection",
             "comparison": "decision", "progress": "progress"}
    result = dict(task_scope=deepcopy(task_scope), purpose=kind, required_content=fields,
                  writer_view=views[kind], communication_review="skills/engineering-controlled-language/references/communication-review.md")
    record_context = " ".join(str(task_scope.get(key) or "") for key in ("function", "occurrence", "interface"))
    if kind == "incident" and re.search(r"\b(?:formal|postmortem)\b", request + " " + record_context, re.I):
        result["template_gap"] = "No pinned postmortem template exists in the local guide."
    return result


def document_guidance(request, limit=3, *, context=None, model_result=None):
    """Find a guide for an explicit document request without requiring a task."""
    found = catalogue()
    mappings = found.get("mappings", {})
    entries = [dict(row, purpose=mappings.get(row["id"])) for row in found["entries"]]
    stated_purposes = {purpose for purpose in mappings.values() if purpose.casefold() in request.casefold()}
    if re.search(r"\b(?:software|engineering|architecture|architectural)\b[^.!?;]*\bdesign proposal\b"
                 r"|\bdesign proposal\b", request, re.I):
        stated_purposes.add("technical proposal")
    named = [ident for ident in mappings if re.search(r"(?<![\w-])" + re.escape(ident) + r"(?![\w-])", request, re.I)]
    named.extend(match[1].casefold() for match in re.finditer(r"\buse\s+`?([a-z][a-z0-9]*-[a-z0-9-]+)`?\b", request, re.I)
                 if match[1].casefold() not in named)
    named = list(dict.fromkeys(named))
    context = context if isinstance(context, dict) else {}
    scope = {key: context[key] for key in ("stage", "domain", "reader") if isinstance(context.get(key), str) and context[key]}
    evidence = {key: "validated task receipt" for key in scope}
    if len(stated_purposes) == 1:
        scope["purpose"] = next(iter(stated_purposes))
        evidence["purpose"] = "explicit request"
    elif not stated_purposes and isinstance(context.get("purpose"), str):
        purposes = {value for value in mappings.values() if value.casefold() in context["purpose"].casefold()}
        if len(purposes) == 1:
            scope["purpose"] = purposes.pop()
            evidence["purpose"] = "validated task receipt"
    if "domain" not in scope and isinstance(model_result, dict):
        scores = {}
        for batch in model_result.get("batches", []):
            if isinstance(batch, dict) and isinstance(batch.get("disciplines"), dict):
                for name, score in batch["disciplines"].items():
                    if isinstance(name, str) and type(score) in (float, int):
                        scores[name] = max(score, scores.get(name, 0))
        scores.pop("engineering", None)
        if scores:
            highest = max(scores.values())
            best = [name for name, score in scores.items() if score == highest]
            if len(best) == 1:
                scope["domain"] = best[0]
                evidence["domain"] = dict(source="classifier", score=highest)
    result = compare(scope, entries, limit, request=request)
    result.update(gaps=found["gaps"], catalogue_exclusions=found["excluded"], scope=scope, scope_evidence=evidence)
    if len(stated_purposes) > 1:
        result["unresolved"] = ["document purpose"]
        result["purposes"] = sorted(stated_purposes)
    if re.search(r"\bpost[- ]?mortem\b", request, re.I):
        result["template_gap"] = "No pinned postmortem template exists in the local guide."
    applicable = None
    use = context.get("report_use")
    required_scope = ("project", "reader", "purpose", "medium")
    extra_scope = ("stage", "rights_revision", "procedure_revision", "source_revision", "domain", "report_id")
    complete_scope = (isinstance(use, dict) and all(isinstance(use.get(k), str) and use[k] for k in required_scope)
                      and all(context.get(k) == use[k] for k in required_scope)
                      and all(context.get(k) == use[k] for k in extra_scope if k in use))
    if complete_scope:
        from .comparison import select_report_choice
        decisions = context.get("report_decisions")
        applicable = select_report_choice(use, [row for row in decisions if isinstance(row, dict)]
                                          if isinstance(decisions, (list, tuple)) else ())
        if applicable.get("basis") == "conflict":
            result["project_conflict"] = applicable.get("alternatives", [])
    if applicable and applicable.get("choice") and scope.get("purpose"):
        project_purpose = mappings.get(applicable["choice"])
        if project_purpose and project_purpose != scope["purpose"]:
            result["project_conflict"] = [dict(id=applicable["choice"], reason="template purpose differs from request")]
            applicable = dict(applicable, incompatible_choice=applicable["choice"])
            applicable.pop("choice", None)
    if len(named) == 1:
        result.update(explicit=named[0], choice=named[0], basis="explicit request")
        if scope.get("purpose") and mappings.get(named[0]) and mappings[named[0]] != scope["purpose"]:
            result["mismatch"] = "The explicit template purpose differs from the request."
        if not any(row["id"] == named[0] for row in entries):
            result["missing_required"] = [named[0]]
        excluded = [row for row in result["excluded"] if row["id"] == named[0]]
        if excluded and any(reason.startswith("template exclusion") for reason in excluded[0]["reasons"]):
            result["mismatch"] = "The explicit template states an exclusion that matches the request."
        if applicable and applicable.get("choice") and applicable["choice"] != named[0]:
            result["mismatch"] = "The explicit template differs from the project decision."
    elif len(named) > 1:
        result.setdefault("unresolved", []).append("multiple explicit templates")
        result["explicit_choices"] = named
    elif applicable and applicable.get("choice"):
        result.update(choice=applicable["choice"], basis="project decision")
    elif isinstance(context.get("prior_template"), dict):
        prior = context["prior_template"]
        use = context.get("report_use")
        if (complete_scope and prior.get("scope") == use and prior.get("current") is True
                and prior.get("permitted") is True and isinstance(prior.get("id"), str)):
            if scope.get("purpose") and mappings.get(prior["id"]) and mappings[prior["id"]] != scope["purpose"]:
                result["revision_conflict"] = dict(id=prior["id"], reason="template purpose differs from request")
            else:
                result.update(choice=prior["id"], basis="revision continuity")
    choice = result.get("choice")
    eligible = {row["id"]: row for row in result["candidates"]}
    if result.get("basis") == "explicit request" and not scope.get("purpose") and len(stated_purposes) < 2:
        # An exact identifier can supply the purpose. Access and source checks still apply.
        eligible = {row["id"]: row for row in compare(dict(scope, purpose=mappings.get(choice)), entries,
                                                       limit, request=request)["candidates"]}
    if choice is None and not (result.get("unresolved") or result.get("project_conflict") or result.get("revision_conflict")):
        ranked = result["candidates"]
        best = [row["id"] for row in ranked if row["score"] == ranked[0]["score"]]
        if len(best) == 1:
            choice = best[0]
            result.update(recommendation=choice, basis="request and template properties")
        elif best:
            result["ties"] = best
    if choice and choice in eligible:
        result["reference"] = {key: eligible[choice][key] for key in
                               ("id", "path", "version", "revision", "digest", "guide", "companions")
                               if key in eligible[choice]}
    elif choice:
        result.setdefault("unresolved", []).append("usable template source or matching purpose")
    return result
