"""Route known operations through the package, its live catalogue and a reviewed procedure."""

from pathlib import Path
import re
import sqlite3
import sys
import time

from . import registry
from .policy import resolve
from .state import digest, encode, require, save, text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "kb"))
import package


def route(role, mode):
    manifest = package.manifest()
    router = package.resolve(manifest, "engineering-router", None)
    selected = package.route(manifest, role, mode)
    skills = [router]
    if mode != "wait":
        skills.extend(
            [
                selected["procedure"],
                *[
                    package.resolve(manifest, item["id"], None)
                    for item in selected["drafting"]
                ],
            ]
        )
    return dict(
        route=selected,
        skill_digests={r["id"]: digest(r["content"]) for r in skills},
        version=manifest["version"],
    )


def has_phrase(value, phrase):
    words = " ".join(re.findall(r"[^\W_]+", value.casefold()))
    needle = " ".join(re.findall(r"[^\W_]+", phrase.casefold()))
    return bool(needle and f" {needle} " in f" {words} ")


CATALOGUE_ERRORS = (ValueError, KeyError, TypeError, sqlite3.Error, OSError)


def resource_decision(call, args, resource, scope, facts, *, active=False):
    criteria = dict(
        kb=args["kb"], kind=resource["kind"], scope=text(scope), goal=resource["goal"]
    )
    if active:
        criteria["history"] = False
    if "snapshot" in args:
        criteria["snapshot"] = args["snapshot"]

    def matches(row):
        return row["id"] == args["id"] and row["rev"] == args["rev"]

    result = dict(criteria=criteria, discover=[], select=[], applicable=False)
    decision = dict(id=args["id"], rev=args["rev"], outcome="NOT_APPLICABLE")
    if scope == "unknown":
        decision.update(outcome="UNKNOWN", missing_facts=["scope"])
    elif scope == resource["scope"] and matches(resource):
        result["discover"] = call(None, "discover", criteria)["result"]
        if any(matches(row) for row in result["discover"]):
            result["select"] = call(None, "select", dict(criteria, facts=facts))[
                "result"
            ]
            selected = [row for row in result["select"] if matches(row)]
            if len(selected) == 1:
                decision = selected[0]
                if decision["outcome"] == "PASS":
                    decision = call(
                        None, "evaluate", dict(args, scope=scope, facts=facts)
                    )["result"]
                    result["applicable"] = (
                        matches(decision) and decision["outcome"] == "PASS"
                    )
    result["evaluation"] = decision
    return result


def catalogue_evidence(call, contract, data, result):
    aliases = call(None, "list_kbs", {})
    lookup = result["lookup"]
    result["aliases"] = aliases
    known = {a["kb"] for a in aliases}
    retrieval = contract.get("retrieval")
    if retrieval:
        for alias in dict.fromkeys(lookup["sources"]):
            if alias not in known:
                result["catalog_gaps"].append(f"unknown knowledge source: {alias}")
        available = dict(
            lookup, sources=[alias for alias in lookup["sources"] if alias in known]
        )
    else:
        require(
            lookup["sources"] and set(lookup["sources"]) <= known,
            "unknown knowledge source",
        )
        available = lookup
    if available["sources"]:
        try:
            result["search"] = call(None, "search_kbs", available)
        except CATALOGUE_ERRORS as exc:
            if not retrieval:
                raise
            if contract.get("require_search"):
                result["catalog_gaps"].append(str(exc))
        if retrieval:
            inspect_pages(call, result, retrieval, available, data)
    if contract.get("resource"):
        pin = contract["resource"]
        args = dict(
            kb=pin["kb"], id=pin["id"], rev=pin["rev"], snapshot=pin["snapshot"]
        )
        resource = call(None, "get", args)["result"]
        scope = data.get("scope", pin.get("scope", resource["scope"]))
        result["resource"] = resource
        if retrieval:
            result["resource_source"] = call(None, "source", args)["result"]
        if scope == "unknown" or scope == pin.get("scope", scope):
            result.update(
                resource_decision(call, args, resource, scope, data.get("facts", {}))
            )
        else:
            result.update(
                applicable=False,
                evaluation=dict(id=pin["id"], rev=pin["rev"], outcome="NOT_APPLICABLE"),
            )


def catalogue_method(call, hit, scope, data):
    args = dict(kb=hit["kb"], id=hit["id"], rev=hit["revision"])
    resource = call(None, "get", args)["result"]
    searched = hit["record"]
    if (
        any(
            resource[key] != searched[key] for key in ("kind", "scope", "goal", "title")
        )
        or not (resource.get("steps") or resource.get("checklist"))
        or resource.get("citation", {}).get("status") in {"withdrawn", "superseded"}
    ):
        return None, None
    decision = resource_decision(
        call,
        args,
        resource,
        data.get("scope", scope),
        data.get("facts", {}),
        active=True,
    )
    if not decision["applicable"]:
        return None, decision["evaluation"]
    source = call(None, "source", args)["result"]
    citation = source["citation"]
    require(
        citation.get("edition_id") and citation.get("locator"),
        "procedure source lacks edition or locator",
    )
    return dict(
        source, steps=resource.get("steps", []), checklist=resource.get("checklist", [])
    ), decision["evaluation"]


def inspect_pages(call, result, retrieval, available, data):
    subject = text(retrieval["subject"])
    scope = text(retrieval["scope"])
    subjects = [subject, *retrieval.get("subject_aliases", [])]
    decisions = retrieval.get("decision_terms", [])
    kinds = retrieval.get("kinds", ["process", "procedure", "protocol", "checklist"])
    inspected = set()
    lookups = (
        dict(available, term=text(term), sources=[alias])
        for alias in dict.fromkeys(available["sources"])
        for term in dict.fromkeys([result["lookup"]["term"], *subjects, *decisions])
    )
    for lookup in lookups:
        receipt = dict(query=lookup, pages=[], complete=False)
        result["coverage"].append(receipt)
        offset, snapshot = 0, None
        while True:
            args = dict(lookup, offset=offset)
            if snapshot:
                args["snapshot"] = snapshot
            try:
                reply = (
                    result["search"]
                    if offset == 0
                    and lookup == available
                    and result["search"].get("page")
                    else call(None, "search_kbs", args)
                )
            except CATALOGUE_ERRORS as exc:
                receipt["gap"] = str(exc)
                break
            page = reply.get("page") or {}
            receipt["pages"].append(
                dict(
                    query=reply.get("query", args),
                    page=page,
                    outcome=reply["outcome"],
                    sources=reply["sources"],
                    gaps=reply.get("gaps", []),
                )
            )
            stable = (
                reply["outcome"] == "complete"
                and page.get("offset") == offset
                and page.get("snapshot")
                and (snapshot is None or page["snapshot"] == snapshot)
            )
            if stable:
                for hit in reply.get("matches", []):
                    record = hit.get("record", {})
                    description = " ".join(
                        str(record.get(key, "")) for key in ("title", "goal")
                    )
                    matched = next(
                        (name for name in subjects if has_phrase(description, name)),
                        None,
                    )
                    method = next(
                        (name for name in decisions if has_phrase(description, name)),
                        None,
                    )
                    if (
                        hit.get("kind") == "resource"
                        and record.get("kind") in kinds
                        and record.get("scope") == scope
                        and (matched or method)
                    ):
                        identity = (hit["kb"], hit["id"], hit["revision"])
                        if identity in inspected:
                            continue
                        inspected.add(identity)
                        try:
                            source, evaluation = catalogue_method(
                                call, hit, scope, data
                            )
                        except CATALOGUE_ERRORS as exc:
                            result["catalog_gaps"].append(f"{identity}: {exc}")
                            continue
                        if evaluation and not source:
                            result["relevance"]["decisions"].append(
                                dict(kb=hit["kb"], evaluation=evaluation)
                            )
                        if not source:
                            continue
                        result["relevance"]["records"].append(
                            dict(
                                source="catalogue",
                                kb=hit["kb"],
                                id=hit["id"],
                                rev=hit["revision"],
                                search_snapshot=page["snapshot"],
                                citation=source["citation"],
                                procedure_source=source,
                                evaluation=evaluation,
                                record_kind=record["kind"],
                                subject_match=matched,
                                method_match=method,
                                scope=record["scope"],
                                finding=record.get("goal") or record.get("title"),
                                query=lookup,
                                page_offset=offset,
                            )
                        )
            if not stable:
                receipt["gap"] = "page incomplete or missing a stable snapshot"
                break
            if page.get("has_more") is False:
                receipt["complete"] = True
                break
            following = page.get("next_offset")
            if type(following) is not int or not offset < following <= 400:
                receipt["gap"] = (
                    "catalogue offset limit reached or continuation unavailable"
                )
                break
            offset, snapshot = following, page["snapshot"]


def evidence(contract, data, *, project=None):
    from mcp_catalog import coordinator
    from resources import query

    retrieval = contract.get("retrieval")
    lookup = dict(
        term=contract["term"],
        sources=contract.get("aliases", ["engineering"]),
        page_size=10,
    )
    result = dict(
        aliases=[],
        lookup=lookup,
        search=dict(outcome="incomplete", sources=[], matches=[]),
        source=contract["source"],
    )
    if retrieval:
        from .procedure import project_documents

        result.update(coverage=[], catalog_gaps=[])
        result["relevance"] = dict(
            subject=text(retrieval["subject"]),
            scope=text(retrieval["scope"]),
            records=[],
            decisions=[],
            applicable=False,
        )
        docs, gaps = project_documents(project, retrieval)
        result.update(project_documents=docs, project_gaps=gaps)
        result["relevance"]["records"].extend(
            dict(source="project", **doc) for doc in docs if doc["passages"]
        )
    try:
        with coordinator(None, query) as (call, _):
            catalogue_evidence(call, contract, data, result)
    except CATALOGUE_ERRORS as exc:
        if not retrieval:
            raise
        result["catalog_gaps"].append(str(exc))
    if retrieval:
        result["coverage_complete"] = bool(
            result["coverage"]
            and all(row["complete"] for row in result["coverage"])
            and not result["catalog_gaps"]
            and not result["project_gaps"]
        )
        result["relevance"]["applicable"] = bool(result["relevance"]["records"])
        result["relevance"]["outcome"] = (
            "applicable"
            if result["relevance"]["applicable"]
            else "absent"
            if result["coverage_complete"]
            and all(
                row["evaluation"]["outcome"] not in {"UNKNOWN", "CONFLICT"}
                for row in result["relevance"]["decisions"]
            )
            else "unresolved"
        )
    return result


def required_pins(contract, result):
    pins = {}
    if contract.get("resource"):
        require(
            result.get("applicable"),
            "required resource did not pass for this scope and revision",
        )
        if "resource_sha256" in contract:
            require(
                digest(result["resource"]) == contract["resource_sha256"],
                "source or procedure changed since compilation",
            )
        pins["resource"] = result["resource"]
        pins["criteria"] = result["criteria"]
        pins["evaluation"] = result["evaluation"]
    if contract.get("require_search"):
        search = result["search"]
        require(
            search["outcome"] == "complete" and search.get("matches"),
            "knowledge search incomplete or empty",
        )
        sources = {r["kb"]: r.get("revision") for r in search["sources"]}
        require(
            all(sources.get(alias) for alias in result["lookup"]["sources"]),
            "missing required source revision",
        )
        pins["search"] = dict(
            lookup=result["lookup"],
            revisions=sources,
            matches=search["matches"],
            linked=search.get("linked"),
            page=search.get("page"),
        )
    retrieval = contract.get("retrieval")
    if retrieval or contract.get("require_method"):
        require(retrieval, "method requirements need a subject and scope")
        relevance = result["relevance"]
        require(
            not contract.get("require_method") or relevance["applicable"],
            "no applicable method for the requested subject and scope",
        )
        coverage = result["coverage"]
        if retrieval.get("require_full_coverage"):
            require(
                result["coverage_complete"],
                "retrieval coverage is incomplete",
            )
        pins["retrieval"] = dict(
            relevance=relevance,
            coverage=coverage,
            project_documents=result["project_documents"],
            project_gaps=result["project_gaps"],
            catalog_gaps=result["catalog_gaps"],
        )
        if result.get("resource_source"):
            pins["retrieval"]["resource_source"] = result["resource_source"]
    return digest(pins)


def revalidate(job, contract, *, project=None):
    if any(
        contract.get(key)
        for key in ("resource", "require_search", "retrieval", "require_method")
    ):
        current = evidence(contract, job["request"]["input"], project=project)
        require(
            required_pins(contract, current) == job["evidence_digest"],
            "required knowledge changed",
        )


def evaluate_resource(store, pin, data):
    """Run an encoded KB evaluation without authoring or installing any project code."""
    with store.transaction() as state:
        require(resolve(store, state)["harness"], "harness off")
    contract = dict(
        aliases=[pin["kb"]], term=pin["scope"], source=pin["id"], resource=pin
    )
    result = evidence(contract, data)
    return dict(
        status=result["evaluation"]["outcome"],
        applicable=result["applicable"],
        route=route("independent-technical-reviewer", "local-retrieval"),
        evidence=result,
        input_digest=digest(data),
    )


ARCHIVE_REQUEST = re.compile(
    r"\b(?:mcp\s+)?(?:archive|archives|catalogue|catalog)\b", re.I
)
CONTINUATION = re.compile(
    r"\b(?:continue|resume|revisit|revise|return to|back to|next step|carry on)\b", re.I
)


def discipline(prompt, context=None):
    roles = [r for r in package.manifest()["components"] if r["kind"] == "profile"]
    for role in roles:
        if role["id"] in prompt.lower() or role["name"].lower() in prompt.lower():
            return role["id"]
    for label, role in (
        ("mechanical", "mechanical-engineer"),
        ("electrical", "electrical-engineer"),
        ("structural", "structural-engineer"),
        ("architectural", "architect"),
    ):
        if re.search(
            r"\b" + label + r" (?:design|engineering|discipline)\b", prompt, re.I
        ):
            return role
    if re.search(
        r"\b(?:tractor|product|machine)\b.*\bdesign\b|\bdesign(?:ing)?\b.*\b(?:tractor|product|machine)\b",
        prompt,
        re.I | re.S,
    ):
        return "mechanical-engineer"
    if re.search(
        r"\b(?:revise|update)\b.*\bmodel\b|\bmodel revision\b", prompt, re.I | re.S
    ):
        return "cad-expert"
    if isinstance(context, dict) and CONTINUATION.search(prompt):
        prior_role = context.get("discipline")
        if prior_role in {role["id"] for role in roles}:
            return prior_role
        if isinstance(context.get("subject"), str):
            prior_role = discipline(context["subject"])
            if prior_role:
                return prior_role
    # Match the STEP exchange format through an extension, format label or
    # transfer operation. Ordinary sequence words provide no discipline cue.
    if re.search(
        r"\.(?:stp|step)\b|\bstep[- ]+(?:files?|format|models?|import|export|ap(?:203|214|242))\b"
        r"|\b(?:export|import|convert|save)(?:\s+(?:to|as|from))?\s+step\b",
        prompt,
        re.I,
    ):
        return "cad-expert"
    for keywords, role in (
        ("cad|ifc|drawing|geometry|projection|3d", "cad-expert"),
        ("electrical|power supply", "electrical-engineer"),
        ("building|architecture|wall", "architect"),
        ("mechanical|clearance|bearing|tolerance|joint", "mechanical-engineer"),
        ("structural|load case", "structural-engineer"),
        ("simulation", "simulation-expert"),
        ("knowledge base|ontology", "knowledge-base-curator"),
        ("engineering", "independent-technical-reviewer"),
    ):
        if re.search(r"\b(?:" + keywords + r")\b", prompt, re.I):
            return role
    return None


def prompt_route(store, prompt, context=None):
    # Plain text can select instructions. It cannot grant an operation or change controls.
    role = discipline(prompt, context)
    archive_only = role is None and ARCHIVE_REQUEST.search(prompt)
    if not role and not archive_only:
        return {}
    with store.transaction() as state:
        if not resolve(store, state)["harness"]:
            return {}
    if archive_only:
        return dict(
            hookSpecificOutput=dict(
                hookEventName="UserPromptSubmit",
                additionalContext="Engineering Router selected local-retrieval mode. "
                "Use Knowledge Search with list_kbs and the applicable alias to retrieve evidence.",
            )
        )
    wait = prompt.strip().lower().replace("-", " ") in (
        role.replace("-", " "),
        "load " + role.replace("-", " "),
    )
    wait = wait or any(
        item["id"] == role
        and prompt.strip().casefold().removeprefix("load ") == item["name"].casefold()
        for item in package.manifest()["components"]
        if item["kind"] == "profile"
    )
    mode = "wait" if wait else "local-retrieval"
    result = route(role, mode)
    content = f"Engineering Router selected {role} in {mode} mode."
    if not wait:
        content += (
            "\nUse Knowledge Search with list_kbs and the applicable alias. Read the selected profile and skills: "
            + ", ".join(result["skill_digests"])
        )
        content += (
            "\nSelect applicable evidence and an existing procedure before acting. "
            "Only an operator may authorize an action in the launcher."
        )
    else:
        content += "\nAcknowledge this role and wait."
    return dict(
        hookSpecificOutput=dict(
            hookEventName="UserPromptSubmit", additionalContext=content
        )
    )


def target(store, name):
    path = store.project / registry.relative(name)
    require(
        path.suffix == ".json" and path.resolve() == path and path.parent.is_dir(),
        "choose a direct project JSON output path",
    )
    return path


def operation_policy(policy):
    # Disabling an optional model must leave deterministic work runnable.
    return digest(
        [policy[k] for k in ("project", "actor", "session", "harness", "rule_files")]
    )


def prepare(store, op, request):
    require(
        not request.keys()
        - {"input", "request_id", "conditions", "output_path", "previous_digest"},
        "unexpected operation input",
    )
    ident = text(request["request_id"])
    data = request["input"]
    require(isinstance(data, dict), "expected object input")
    with store.transaction() as state:
        policy = resolve(store, state)
        require(policy["harness"], "harness off")
        fingerprint = digest([store.key, store.session, op, request])
        if ident in state["jobs"]:
            previous = state["jobs"][ident]
            require(previous["fingerprint"] == fingerprint, "request ID conflict")
            if previous["status"] != "BLOCKED":
                return previous
        job = dict(
            request_id=ident,
            operation=op,
            actor=store.actor,
            project=store.key,
            session=store.session,
            fingerprint=fingerprint,
            policy_revision=operation_policy(policy),
            input_digest=digest(data),
            request=request,
            status="BLOCKED",
        )
        revision = state["active"].get(op)
        if revision is None:
            contract = dict(
                role=discipline(op) or "independent-technical-reviewer",
                term=op.replace("-", " "),
                source="search for reusable procedure",
            )
            job["repetitions"] = 1 + sum(
                r["operation"] == op
                and r["request_id"] != ident
                and r["request"].get("conditions") == request.get("conditions")
                for r in state["jobs"].values()
            )
            job["available"] = sorted(state["active"])
            job["contract_gaps"] = dict(
                operation=op,
                conditions=request.get("conditions", {}),
                input_fields=sorted(data),
                required=[
                    "source and applicability",
                    "entry and dependencies",
                    "output checks",
                    "regression cases",
                    "independent review",
                ],
            )
            job["candidates"] = [
                dict(
                    operation=name,
                    revision=rev,
                    entry=state["stages"][rev]["contract"]["entry"],
                )
                for name, rev in state["active"].items()
                if state["stages"][rev]["contract"]["conditions"]
                == request.get("conditions", {})
                and state["stages"][rev]["contract"]["role"] == contract["role"]
            ]
            if "retrieval" in data:
                contract["retrieval"] = data["retrieval"]
            job["next"] = "resolve catalogue access and retry this request"
        else:
            _, snapshot = registry.snapshot_for(state, op, revision)
            contract = snapshot["contract"]
    job["revision"] = revision
    job["route"] = route(contract["role"], "local-retrieval")
    try:
        job["evidence"] = evidence(contract, data, project=store.project)
        if revision is None:
            search = job["evidence"]["search"]
            if "retrieval" in contract:
                found = job["evidence"]
                job["knowledge_gaps"] = [
                    *found["project_gaps"],
                    *found["catalog_gaps"],
                    *[row for row in found["coverage"] if not row["complete"]],
                ]
                outcome = found["relevance"]["outcome"]
                if outcome == "applicable":
                    job["next"] = "inspect the cited procedures for this decision"
                elif outcome == "unresolved":
                    job["next"] = (
                        "resolve the retrieval gaps and missing applicability facts"
                    )
                else:
                    job["next"] = "curate the missing source for " + contract["term"]
            else:
                job["knowledge_gaps"] = [
                    source
                    for source in search.get("sources", [])
                    if not source.get("outcome", "").startswith("complete")
                    or source.get("has_more")
                ]
                if search.get("outcome") != "complete" or job["knowledge_gaps"]:
                    job["next"] = (
                        "review remaining pages and incomplete sources before selecting a helper"
                    )
                elif search.get("matches"):
                    job["next"] = (
                        "inspect cited matches and evaluate any pinned protocol with the evaluate command"
                    )
                else:
                    job["next"] = "curate the missing source for " + contract["term"]
            if job["repetitions"] > 1:
                job["next"] += (
                    ". Compare candidate scripts and extend a matching contract or stage a new one"
                )
            raise ValueError(
                f"{op}: register or extend a reviewed helper before creating another"
            )
        job["evidence_digest"] = required_pins(contract, job["evidence"])
        require(
            encode(contract["conditions"]) == encode(request.get("conditions", {})),
            "check units, frames and source applicability",
        )
        for key, value in contract.get("require_input", {}).items():
            require(
                encode(registry.field(data, key)) == encode(value),
                f"inapplicable input {key}",
            )
        if "output_path" in request:
            path = target(store, request["output_path"])
            require(
                (digest(path.read_bytes()) if path.exists() else None)
                == request.get("previous_digest"),
                "stale output approval",
            )
        job["status"] = "PENDING"
    except CATALOGUE_ERRORS as exc:
        job["gap"] = str(exc)
    with store.transaction() as state:
        require(
            operation_policy(policy) == operation_policy(resolve(store, state)),
            "policy changed during preparation",
        )
        old = state["jobs"].get(ident)
        if old is not None:
            require(old["fingerprint"] == fingerprint, "request ID conflict")
            if old["status"] != "BLOCKED":
                return old
        state["jobs"][ident] = job
    return job


def check(store, state, job):
    require(job["session"] == store.session, "different session")
    require(
        job["policy_revision"] == operation_policy(resolve(store, state)),
        "stale authorization",
    )
    _, snapshot = registry.snapshot_for(state, job["operation"], job["revision"])
    require(digest(job["request"]["input"]) == job["input_digest"], "input changed")
    require(
        job["route"] == route(snapshot["contract"]["role"], "local-retrieval"),
        "route changed",
    )
    return snapshot


def run(store, ident, resume=False):
    with store.transaction() as state:
        job = state["jobs"][ident]
        require(job["session"] == store.session, "different session")
        if job["status"] == "VERIFIED":
            return job
        require(
            job["status"] == "PENDING"
            or (resume and job["status"] in ("INTERRUPTED", "FAILED")),
            "job cannot run in current state",
        )
        snapshot = check(store, state, job)
        job.update(
            status="CLAIMED", started=time.time(), claim=digest([ident, time.time_ns()])
        )
    request = job["request"]
    try:
        revalidate(job, snapshot["contract"], project=store.project)
        with store.transaction() as state:
            active = state["jobs"][ident]
            require(
                active["status"] == "CLAIMED" and active["claim"] == job["claim"],
                "job cancelled",
            )
            check(store, state, active)
        output = registry.invoke(snapshot, request["input"])
        checks = registry.check_output(snapshot["contract"], output)
        if "output_path" in request:
            revalidate(job, snapshot["contract"], project=store.project)
        with store.transaction() as state:
            active = state["jobs"][ident]
            require(
                active["status"] == "CLAIMED" and active["claim"] == job["claim"],
                "job cancelled",
            )
            check(store, state, active)
            if "output_path" in request:
                path = target(store, request["output_path"])
                current = digest(path.read_bytes()) if path.exists() else None
                if current != digest(output):
                    require(current == request.get("previous_digest"), "output changed")
                    save(path, encode(output))
            active.update(
                status="VERIFIED",
                result=output,
                checks=checks,
                output_digest=digest(output),
                limits=snapshot["contract"].get(
                    "limits", "only the named output fields"
                ),
                elapsed_s=time.time() - active["started"],
            )
            active.pop("gap", None)
            return active
    except Exception as exc:
        with store.transaction() as state:
            active = state["jobs"][ident]
            if active["status"] == "CLAIMED" and active["claim"] == job["claim"]:
                active.update(status="FAILED", gap=str(exc))
            return active


def job_action(store, action, ident):
    with store.transaction() as state:
        job = state["jobs"][ident]
        require(job["session"] == store.session, "different session")
        if action == "cancel":
            require(
                job["status"] in ("PENDING", "CLAIMED", "FAILED", "BLOCKED"),
                "job already terminal",
            )
            job["status"] = "CANCELLED"
        if action == "recover":
            require(job["status"] == "CLAIMED", "no active claim")
            job["status"] = "INTERRUPTED"
        return job
