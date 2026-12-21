"""Route known operations through the package, its live catalogue and a reviewed procedure."""

from pathlib import Path
import re
import sqlite3
import sys
import time

from . import components, registry
from .policy import resolve
from .state import Store, digest, encode, require, save, text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "kb"))
import package


def route(role, mode, *, store=None, state=None):
    if store is not None:
        state = store.snapshot() if state is None else state
        require(resolve(store, state)["harness"], "harness off")
        components.require_skills(store, state, components.ROUTER)
    manifest = package.manifest()
    router = package.resolve(manifest, "engineering-router", None)
    if role == "software-engineer" and mode != "wait" and store is not None:
        try:
            components.require_skills(store, state, "software-engineering")
        except ValueError as error:
            raise ValueError(f"{role} {mode} requires software-engineering: {error}") from error
    selected = package.route(manifest, role, mode)
    skills = [router]
    if "specialist" in selected:
        skills.append(selected["specialist"])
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
    if store is not None:
        components.require_skills(store, state, *(row["id"] for row in skills))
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


def evidence(contract, data, *, project=None, store=None):
    from mcp_catalog import coordinator
    from resources import query

    owner = store or Store(project)
    state = owner.snapshot()
    require(resolve(owner, state)["harness"], "harness off")
    components.require_skills(owner, state, components.ROUTER, components.KNOWLEDGE_SEARCH)
    project = owner.project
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
        with coordinator(None, query, project=project) as (call, _):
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


def revalidate(job, contract, *, project=None, store=None):
    if any(
        contract.get(key)
        for key in ("resource", "require_search", "retrieval", "require_method")
    ):
        current = evidence(contract, job["request"]["input"], project=project, store=store)
        require(
            required_pins(contract, current) == job["evidence_digest"],
            "required knowledge changed",
        )


def evaluate_resource(store, pin, data):
    """Run an encoded KB evaluation without authoring or installing any project code."""
    state = store.snapshot()
    selected_route = route("independent-technical-reviewer", "local-retrieval", store=store, state=state)
    contract = dict(
        aliases=[pin["kb"]], term=pin["scope"], source=pin["id"], resource=pin
    )
    result = evidence(contract, data, store=store)
    return dict(
        status=result["evaluation"]["outcome"],
        applicable=result["applicable"],
        route=selected_route,
        evidence=result,
        input_digest=digest(data),
    )


ARCHIVE_REQUEST = re.compile(
    r"\b(?:mcp\s+)?(?:archive|archives|catalogue|catalog)\b", re.I
)
CONTINUATION = re.compile(
    r"\b(?:continue|resume|revisit|revise|return to|back to|next step|carry on)\b", re.I
)

SOFTWARE = "software|source code"
SOFTWARE_SUBJECT = re.compile(
    r"\b(?:source code|code (?:review|change|implementation)|api (?:change|design|review)|"
    r"python implementation|software (?:architecture|design|product|requirements?|interface|implementation|"
    r"maintenance|verification)|^(?:please )?(?:review|develop|design|implement|test) (?:the |this |a )?software)\b", re.I
)
MODEL_REVISION = r"\b(?:revise|update)\b.*\bmodel\b|\bmodel revision\b"
STEP_FORMAT = (
    r"\.(?:stp|step)\b|\bstep[- ]+(?:files?|format|models?|import|export|ap(?:203|214|242))\b"
    r"|\b(?:export|import|convert|save)(?:\s+(?:to|as|from))?\s+step\b"
)


def discipline(prompt, context=None):
    roles = [r for r in package.manifest()["components"] if r["kind"] == "profile"]
    for role in roles:
        if any(re.search(r"\b" + re.escape(value) + r"\b", prompt, re.I)
               for value in (role["id"], role["name"])):
            return role["id"]
    if isinstance(context, dict) and CONTINUATION.search(prompt):
        prior_role = context.get("discipline")
        if prior_role in {role["id"] for role in roles}:
            return prior_role
        if isinstance(context.get("subject"), str):
            prior_role = discipline(context["subject"])
            if prior_role:
                return prior_role
    if SOFTWARE_SUBJECT.search(prompt):
        return "software-engineer"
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
    # A software prompt selects the software engineer here only when no later
    # rule has a cue in the prompt: model revision, continuation, STEP format,
    # CAD, simulation or knowledge base.
    if (
        re.search(r"\b(?:" + SOFTWARE + r")\b", prompt, re.I)
        and not re.search(MODEL_REVISION, prompt, re.I | re.S)
        and not (isinstance(context, dict) and CONTINUATION.search(prompt))
        and not re.search(STEP_FORMAT, prompt, re.I)
        and not re.search(r"\b(?:" + SPECIALIST + r")\b", prompt, re.I)
    ):
        return "software-engineer"
    if re.search(
        r"\b(?:tractor|product|machine)\b.*\bdesign\b|\bdesign(?:ing)?\b.*\b(?:tractor|product|machine)\b",
        prompt,
        re.I | re.S,
    ):
        return "mechanical-engineer"
    if re.search(MODEL_REVISION, prompt, re.I | re.S):
        return "cad-expert"
    # Match the STEP exchange format through an extension, format label or
    # transfer operation. Ordinary sequence words provide no discipline cue.
    if re.search(STEP_FORMAT, prompt, re.I):
        return "cad-expert"
    for keywords, role in (
        ("cad|ifc|drawing|geometry|projection|3d", "cad-expert"),
        ("electrical|power supply", "electrical-engineer"),
        ("building|architecture|wall", "architect"),
        ("mechanical|clearance|bearing|tolerance|joint", "mechanical-engineer"),
        ("structural|load case", "structural-engineer"),
        ("simulation", "simulation-expert"),
        ("knowledge base|ontology", "knowledge-base-curator"),
        (SOFTWARE, "software-engineer"),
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
    state = store.snapshot()
    if not resolve(store, state)["harness"]:
        return {}
    if archive_only:
        components.require_skills(store, state, components.ROUTER, components.KNOWLEDGE_SEARCH)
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
    result = route(role, mode, store=store, state=state)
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


STAGE_FIELDS = {
    "project",
    "route_id",
    "route_revision",
    "stage_id",
    "artifact_revision",
}
EFFECT_FIELDS = {"effect_id", "target", "payload_digest", "parent_effect_id"}


def sha256(value):
    require(
        isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value),
        "expected a SHA-256 digest",
    )
    return value


def stage_operator(store, policy):
    control = policy.get("stage_control")
    require(control and policy["harness"], "project stage control unavailable")
    require(
        str(control["operator_uid"]) == store.actor
        and control["journal"] == str(store.base),
        "different operator journal",
    )
    return control


def project_file(store, name):
    rel = Path(text(name))
    path = store.project / rel
    require(
        not rel.is_absolute()
        and ".." not in rel.parts
        and path.resolve() == path
        and path.is_file(),
        "expected a direct project record",
    )
    return path


def project_record(store, name):
    import json

    path = project_file(store, name)
    info = path.stat()
    require(
        str(info.st_uid) in ("0", store.actor) and not info.st_mode & 0o022,
        "project record requires a trusted owner and write permissions",
    )
    return json.loads(path.read_bytes())


def identity(record):
    return {key: record[key] for key in STAGE_FIELDS}


def route_record(state, control, ref):
    require(ref["project"] == control["project"], "different project")
    require(
        type(ref["route_revision"]) is int and ref["route_revision"] > 0,
        "invalid route revision",
    )
    route = state["decision_routes"].get(
        digest([ref["route_id"], ref["route_revision"]])
    )
    require(route is not None, "route choice unavailable")
    require(
        state["decision_active"].get(route["family"]) == route["key"],
        "route superseded",
    )
    require(
        ref["artifact_revision"] == route["route"]["artifact_revision"],
        "different artifact revision",
    )
    return route


def stage_for(state, control, ref):
    route = route_record(state, control, ref)
    stage = next(
        (row for row in route["route"]["stages"] if row["id"] == ref["stage_id"]), None
    )
    require(stage is not None, "stage is outside the chosen route")
    return route, stage


def stage_events(state, ref):
    return sorted(
        (
            event
            for event in state["decision_events"].values()
            if all(event["record"].get(k) == v for k, v in ref.items())
        ),
        key=lambda event: event["sequence"],
    )


def reviewer_attestation(store, control, record):
    role = text(record["role"])
    reviewer = control.get("reviewer_records", {}).get(role)
    require(type(reviewer) is dict, f"missing authorized record for {role}")
    source = project_record(store, reviewer["path"])
    items = source if type(source) is list else [source]
    matches = [item for item in items if item.get("id") == record["review_record_id"]]
    require(len(matches) == 1, f"review record unavailable for {role}")
    matching = matches[0]
    reviewer_scope = dict(
        identity(record), role=role, scope=record["scope"], actor=reviewer["actor"]
    )
    applicable = [
        item
        for item in items
        if all(item.get(key) == value for key, value in reviewer_scope.items())
    ]
    require(
        applicable
        and matching == applicable[-1]
        and matching.get("disposition") == record["disposition"],
        f"review record is not current for this scope and revision for {role}",
    )
    return dict(actor=reviewer["actor"], digest=digest(matching))


def check_stage_inputs(store, control, route, stage):
    versions = route["route"].get("input_versions", {})
    # A route-wide dependency applies to every stage unless a stage owns that dependency.
    assigned = {
        key for row in route["route"]["stages"] for key in row.get("input_versions", {})
    }
    pins = {k: v for k, v in versions.items() if k not in assigned}
    pins.update(stage.get("input_versions", {}))
    if pins:
        require(
            control.get("versions_path"), "current input revision record unavailable"
        )
        current = project_record(store, control["versions_path"])
        require(
            type(current) is dict and all(current.get(k) == v for k, v in pins.items()),
            "stage input revision changed",
        )
    for ident in set(stage.get("required_observations", [])) | (
        set(route["route"].get("source_refs", [])) - set(route["stage_sources"])
    ):
        pin = route["evidence"][ident]
        if pin.get("path"):
            require(
                digest(project_file(store, pin["path"]).read_bytes())
                == sha256(pin["sha256"]),
                f"evidence changed: {ident}",
            )


def check_stage(
    store, state, control, route, stage, scope, *, prerequisite=False, checked=None
):
    if checked is None:
        checked = {}
    if stage["id"] in checked:
        return checked[stage["id"]]
    ref = dict(
        project=control["project"],
        route_id=route["route"]["id"],
        route_revision=route["route"]["revision"],
        stage_id=stage["id"],
        artifact_revision=route["route"]["artifact_revision"],
    )
    events = stage_events(state, ref)
    check_stage_inputs(store, control, route, stage)
    require(
        not any(event["record"]["disposition"] == "stop" for event in events),
        "stage stopped",
    )
    reviewers = {}
    for event in events:
        row = event["record"]
        if row.get("role"):
            reviewers[row["role"]] = event
    actors = set()
    for role in stage.get("reviewer_roles", []):
        event = reviewers.get(role, {})
        record = event.get("record", {})
        require(
            record.get("disposition") == "approve", f"approval required from {role}"
        )
        require(record["scope"] == scope, f"approval scope differs for {role}")
        evidence = reviewer_attestation(store, control, record)
        require(
            evidence == event["attestation"] and evidence["actor"] not in actors,
            f"current independent approval required from {role}",
        )
        actors.add(evidence["actor"])
    dependencies = {}
    stages = {row["id"]: row for row in route["route"]["stages"]}
    for key in stage["prerequisites"]:
        dependencies.update(
            check_stage(
                store,
                state,
                control,
                route,
                stages[key],
                scope,
                prerequisite=True,
                checked=checked,
            )
        )
    if not prerequisite:
        return dependencies

    complete = state["stage_results"].get(digest(ref))
    if complete:
        require(
            not stage.get("engineering_verdict_required")
            or complete.get("engineering_verdict") == "PASS",
            f"prerequisite engineering verdict required: {stage['id']}",
        )
        decision = state["decision_events"].get(complete["authorization"])
        require(
            decision
            and decision in events
            and authorization_is_current(events, decision),
            f"prerequisite result authority changed: {stage['id']}",
        )
    else:
        decision = next(
            (
                event
                for event in reversed(events)
                if event["record"]["disposition"] == "ready"
            ),
            None,
        )
        require(
            not stage.get("operation")
            and decision
            and authorization_is_current(events, decision),
            f"prerequisite incomplete: {stage['id']}",
        )
    require(
        decision.get("dependency_pins") == dependencies,
        f"prerequisite dependency versions changed: {stage['id']}",
    )
    dependencies[stage["id"]] = dict(
        decision=decision["record"]["event_id"],
        result=complete,
    )
    checked[stage["id"]] = dependencies
    return dependencies


def authorization_is_current(events, authorization):
    record = authorization["record"]
    for event in events:
        if event["sequence"] <= authorization["sequence"]:
            continue
        row = event["record"]
        if (
            row["disposition"] == "stop"
            or row.get("role")
            or (
                row["disposition"] == "withdraw"
                and row.get("authorization_event_id") == record["event_id"]
            )
            or (
                row["disposition"] == "authorize"
                and row["request_id"] == record.get("request_id")
            )
        ):
            return False
    return True


def check_current_case(store, control, route, artifact_revision):
    request = project_record(store, route["case"])
    require(
        request.get("project") == control["project"]
        and request.get("request_id") == route.get("case_request_id"),
        "current project case identity changed",
    )
    require(
        request.get("revision") == artifact_revision,
        "current project artifact revision changed",
    )
    require(digest(request) == route.get("case_digest"), "current project case changed")


def stage_eligibility(
    store, state, policy, operation, request_id, input_digest, ref, *, mode
):
    control = policy.get("stage_control")
    configured = (control or {}).get("governed_operations", {}).get(operation)
    if ref is None and configured is None:
        return None
    control = stage_operator(store, policy)
    require(configured == mode, "operation scope is unavailable in this launcher")
    require(
        type(ref) is dict and ref.keys() == STAGE_FIELDS | {"authorization_event_id"},
        "complete stage_ref required",
    )
    core = identity(ref)
    route, stage = stage_for(state, control, core)
    require(
        stage.get("operation", stage["method"]) == operation,
        "operation differs from stage",
    )
    check_current_case(store, control, route, core["artifact_revision"])
    events = stage_events(state, core)
    auth = next(
        (
            event
            for event in events
            if event["record"]["event_id"] == ref["authorization_event_id"]
        ),
        None,
    )
    require(
        auth
        and auth["record"]["disposition"] == "authorize"
        and authorization_is_current(events, auth),
        "execution authorization unavailable or withdrawn",
    )
    authority = auth["record"]
    require(
        authority["operation"] == operation
        and authority["request_id"] == request_id
        and authority["input_digest"] == input_digest
        and authority["scope"] == route["route"]["scope"],
        "execution authorization scope differs",
    )
    current_result = state["stage_results"].get(digest(core))
    if (
        current_result
        and current_result["authorization"] != ref["authorization_event_id"]
    ):
        published = state["decision_events"][current_result["authorization"]]
        require(auth["sequence"] > published["sequence"], "a newer stage result exists")
    dependencies = check_stage(store, state, control, route, stage, authority["scope"])
    require(
        dependencies == auth.get("dependency_pins"), "stage dependency versions changed"
    )
    return authority


def decide(store, record):
    from .planning import plan

    require(type(record) is dict, "expected a decision record")
    key = text(record["event_id"])
    disposition = text(record["disposition"])
    require(
        disposition
        in {"choose", "approve", "object", "withdraw", "ready", "authorize", "stop"},
        "unsupported decision disposition",
    )
    fingerprint = digest(record)
    with store.transaction() as state:
        policy = resolve(store, state)
        control = stage_operator(store, policy)
        previous = state["decision_events"].get(key)
        if previous:
            require(previous["fingerprint"] == fingerprint, "decision ID conflict")
            return previous
        require(record["project"] == control["project"], "different project")
        attestation = None
        dependency_pins = None
        if disposition == "choose":
            request = project_record(store, record["case"])
            require(request["project"] == control["project"], "different project case")
            proposal = plan(request)
            require(
                proposal["digest"] == record["plan_digest"]
                and not proposal["revision_conflict"],
                "planning result changed",
            )
            chosen = next(
                (
                    row
                    for row in proposal["alternatives"]
                    if row["id"] == record["route_id"]
                ),
                None,
            )
            require(
                chosen
                and chosen["digest"] == record["route_digest"]
                and type(record["route_revision"]) is int
                and chosen["revision"] == record["route_revision"]
                and chosen["artifact_revision"] == record["artifact_revision"]
                and chosen["scope"] == record["scope"],
                "chosen route differs from the planning result",
            )
            route_key = digest([chosen["id"], chosen["revision"]])
            require(
                route_key not in state["decision_routes"],
                "stale or already chosen route revision",
            )
            family = digest([record["case"], request["request_id"]])
            revisions = [
                item["route"]["revision"]
                for item in state["decision_routes"].values()
                if item["route"]["id"] == chosen["id"]
            ]
            require(
                not revisions or chosen["revision"] > max(revisions),
                "stale route revision",
            )
            evidence = {row["id"]: row for row in request.get("evidence", [])}
            route = dict(
                key=route_key,
                family=family,
                route=chosen,
                evidence=evidence,
                stage_sources=sorted(
                    {
                        pin
                        for stage in chosen["stages"]
                        for pin in stage["required_observations"]
                    }
                ),
                plan_digest=proposal["digest"],
                case=record["case"],
                case_digest=digest(request),
                case_request_id=request["request_id"],
            )
            for stage in chosen["stages"]:
                check_stage_inputs(store, control, route, stage)
            state["decision_routes"][route_key] = route
            state["decision_active"][family] = route_key
        else:
            ref = identity(record)
            route, stage = stage_for(state, control, ref)
            check_current_case(store, control, route, ref["artifact_revision"])
            require(
                record["scope"] == route["route"]["scope"], "decision scope differs"
            )
            if disposition in {"approve", "object"} or (
                disposition == "withdraw" and "role" in record
            ):
                require(
                    record["role"] in stage["reviewer_roles"],
                    "review role is outside the stage",
                )
                attestation = reviewer_attestation(store, control, record)
                require(
                    not any(
                        prior["record"].get("role") == record["role"]
                        and prior["record"].get("scope") == record["scope"]
                        and prior["record"].get("review_record_id")
                        == record["review_record_id"]
                        for prior in stage_events(state, ref)
                    ),
                    "review evidence already recorded",
                )
            if disposition == "withdraw" and "role" not in record:
                chosen = state["decision_events"].get(
                    record.get("authorization_event_id")
                )
                require(
                    chosen
                    and chosen["record"]["disposition"] == "authorize"
                    and identity(chosen["record"]) == ref,
                    "withdrawal targets a different authorization",
                )
            if disposition == "ready":
                require(
                    not stage.get("operation"),
                    "execution result required for this stage",
                )
                dependency_pins = check_stage(
                    store, state, control, route, stage, record["scope"]
                )
            if disposition == "authorize":
                operation = text(record["operation"])
                text(record["request_id"])
                sha256(record["input_digest"])
                require(
                    operation in control["governed_operations"]
                    and stage.get("operation", stage["method"]) == operation,
                    "operation differs from stage",
                )
                dependency_pins = check_stage(
                    store, state, control, route, stage, record["scope"]
                )
                mode = control["governed_operations"][operation]
                declared = record.get("effects", [])
                require(
                    type(declared) is list and (bool(declared) == (mode == "cad")),
                    "CAD authorization requires its declared effects",
                )
                effects = {}
                for effect in declared:
                    require(
                        type(effect) is dict and effect.keys() <= EFFECT_FIELDS,
                        "invalid CAD effect scope",
                    )
                    effect_id = text(effect["effect_id"])
                    require(effect_id not in effects, "duplicate declared effect ID")
                    if "parent_effect_id" in effect:
                        require(
                            effect["parent_effect_id"] in effects,
                            "declare the parent effect first",
                        )
                    validate_target(effect["target"])
                    sha256(effect["payload_digest"])
                    effects[effect_id] = effect
        event = dict(
            record=record,
            fingerprint=fingerprint,
            actor=store.actor,
            authority=control["journal"],
            attestation=attestation,
            dependency_pins=dependency_pins,
            sequence=len(state["decision_events"]) + 1,
            time=time.time(),
        )
        state["decision_events"][key] = event
        if disposition in {"withdraw", "stop", "object", "choose"}:
            mark_stale_effects(store, state, policy)
        return event


def mark_stale_effects(store, state, policy):
    for row in [
        *state["jobs"].values(),
        *state["attempts"].values(),
        *state["stage_handoffs"].values(),
    ]:
        if row.get("status") not in {
            "CLAIMED",
            "SENT",
            "HANDED_OFF",
            "RESULT",
        } or not row.get("stage_ref"):
            continue
        try:
            stage_eligibility(
                store,
                state,
                policy,
                row["operation"],
                row["request_id"],
                row["input_digest"],
                row["stage_ref"],
                mode=row["runner"],
            )
        except (ValueError, KeyError, TypeError, OSError):
            row["cancel_requested"] = True


def validate_target(target):
    require(type(target) is dict, "expected an effect target")
    require(
        target.keys()
        in ({"document_id", "revision"}, {"source_digest", "output_target"}),
        "expected an editor document revision or batch source/output",
    )
    if "document_id" in target:
        text(target["document_id"])
        revision = target["revision"]
        require(
            type(revision) is int
            and revision >= 0
            or isinstance(revision, str)
            and text(revision),
            "invalid document revision",
        )
    else:
        sha256(target["source_digest"])
        text(target["output_target"])


def stage_check(store, request):
    require(
        type(request) is dict
        and request.keys()
        in (
            {
                "request_id",
                "operation",
                "stage_ref",
                "target",
                "payload_digest",
                "effect_id",
            },
            {
                "request_id",
                "operation",
                "stage_ref",
                "target",
                "payload_digest",
                "effect_id",
                "parent_handoff_id",
            },
        ),
        "invalid CAD handoff request",
    )
    effect_id = text(request["effect_id"])
    validate_target(request["target"])
    sha256(request["payload_digest"])
    with store.transaction() as state:
        policy = resolve(store, state)
        job = state["jobs"].get(request["request_id"])
        require(
            job
            and job["operation"] == request["operation"]
            and job["session"] == store.session
            and job.get("runner") == "cad"
            and job["status"] in {"PENDING", "HANDED_OFF"},
            "prepared CAD job required",
        )
        require(
            job["stage_ref"] == request["stage_ref"],
            "handoff stage differs from prepared job",
        )
        require(
            job["policy_revision"] == operation_policy(policy), "stale CAD job policy"
        )
        authority = stage_eligibility(
            store,
            state,
            policy,
            request["operation"],
            request["request_id"],
            job["input_digest"],
            request["stage_ref"],
            mode="cad",
        )
        require(not job.get("cancel_requested"), "job cancellation requested")
        require(policy["harness"], "harness off")
        components.require_skills(store, state, components.ROUTER)
        components.require_reader(store, state, job["operation"])
        declared = next(
            (x for x in authority["effects"] if x["effect_id"] == effect_id), None
        )
        require(
            declared
            and declared["target"] == request["target"]
            and declared["payload_digest"] == request["payload_digest"],
            "effect outside the authorized target or payload",
        )
        parent_id = request.get("parent_handoff_id")
        if "parent_effect_id" in declared:
            parent = state["stage_handoffs"].get(parent_id)
            require(
                parent
                and parent["status"] == "HANDED_OFF"
                and not parent.get("cancel_requested")
                and parent["effect_id"] == declared["parent_effect_id"]
                and parent["request_id"] == job["request_id"]
                and parent["stage_ref"] == job["stage_ref"],
                "original parent handoff required",
            )
        else:
            require(parent_id is None, "unexpected parent handoff")
        handoff_id = digest([store.key, job["request_id"], effect_id])
        require(handoff_id not in state["stage_handoffs"], "effect already handed off")
        state["stage_handoffs"][handoff_id] = dict(
            request,
            status="HANDED_OFF",
            session=store.session,
            runner="cad",
            handoff_id=handoff_id,
            input_digest=job["input_digest"],
            handed_off=time.time(),
        )
        job["status"] = "HANDED_OFF"
        return dict(status="AUTHORIZED", handoff_id=handoff_id, effect_id=effect_id)


def record_stage_result(state, ref, result_digest, verdict=None):
    if ref and (verdict is None or verdict in ("PASS", "NOT_REQUIRED")):
        state["stage_results"][digest(identity(ref))] = dict(
            authorization=ref["authorization_event_id"],
            result_digest=result_digest,
            engineering_verdict=verdict,
        )


RESULT_BINDING_FIELDS = {"target", "payload_digest", "effect_id"}
RESULT_PASS = {"PASS", "VERIFIED"}


def current_cad_result(store, state, policy, row, job, statuses):
    require(job["policy_revision"] == operation_policy(policy), "stale CAD job policy")
    authority = stage_eligibility(
        store,
        state,
        policy,
        row["operation"],
        row["request_id"],
        row["input_digest"],
        row["stage_ref"],
        mode="cad",
    )
    require(
        not row.get("cancel_requested")
        and not job.get("cancel_requested")
        and job["status"] in statuses,
        "CAD effect withdrawn or job no longer current",
    )
    return authority


def stage_result(store, request):
    require(
        type(request) is dict
        and {"request_id", "handoff_id", "result_digest", "software_status"}
        <= request.keys()
        and request.keys()
        <= {
            "request_id",
            "handoff_id",
            "result_digest",
            "software_status",
            "engineering_verdict",
        }
        | RESULT_BINDING_FIELDS,
        "invalid CAD result request",
    )
    provided = RESULT_BINDING_FIELDS & request.keys()
    require(
        not provided or provided == RESULT_BINDING_FIELDS,
        "complete CAD result binding required",
    )
    if provided:
        validate_target(request["target"])
        sha256(request["payload_digest"])
        text(request["effect_id"])
    sha256(request["result_digest"])
    require(
        request["software_status"]
        in {"PASS", "VERIFIED", "FAILED", "NO_EFFECT", "UNKNOWN"},
        "invalid software status",
    )
    with store.transaction() as state:
        policy = resolve(store, state)
        stage_operator(store, policy)
        row = state["stage_handoffs"][request["handoff_id"]]
        require(
            row["request_id"] == request["request_id"]
            and row["session"] == store.session,
            "result belongs to a different job",
        )
        if provided:
            require(
                all(
                    encode(request[key]) == encode(row[key])
                    for key in RESULT_BINDING_FIELDS
                ),
                "CAD result binding differs from the original handoff",
            )
        reply = dict(handoff_id=row["handoff_id"], binding_verified=bool(provided))
        job = state["jobs"][row["request_id"]]
        if "receipt" in row:
            submitted = {
                k: v for k, v in request.items() if k not in RESULT_BINDING_FIELDS
            }
            recorded = {
                k: v
                for k, v in row["receipt"].items()
                if k not in RESULT_BINDING_FIELDS
            }
            require(encode(recorded) == encode(submitted), "result receipt conflict")
            if row["status"] == "QUARANTINED":
                return dict(
                    reply, status="QUARANTINED", current=False, reason=row["gap"]
                )
            statuses = {"HANDED_OFF", "VERIFIED"}
            if recorded["software_status"] not in RESULT_PASS:
                statuses.add("FAILED")
            try:
                current_cad_result(store, state, policy, row, job, statuses)
            except (ValueError, KeyError, TypeError, OSError) as exc:
                return dict(
                    reply,
                    status="QUARANTINED",
                    current=False,
                    recorded_status=row["status"],
                    reason=str(exc),
                )
            return dict(reply, status=row["status"], current=True)
        try:
            authority = current_cad_result(
                store, state, policy, row, job, {"HANDED_OFF"}
            )
            related = {
                r["effect_id"]: r
                for r in state["stage_handoffs"].values()
                if r["request_id"] == row["request_id"]
                and r["stage_ref"] == row["stage_ref"]
            }
            children = [
                r
                for r in authority["effects"]
                if r.get("parent_effect_id") == row["effect_id"]
            ]
            if request["software_status"] in RESULT_PASS:
                require(
                    all(
                        related.get(child["effect_id"], {}).get("status") == "RECORDED"
                        for child in children
                    ),
                    "delegated effects are unresolved",
                )
        except (ValueError, KeyError, TypeError, OSError) as exc:
            if str(exc) == "delegated effects are unresolved":
                raise
            row.update(status="QUARANTINED", receipt=request, gap=str(exc))
            state["quarantine"].append(
                dict(handoff_id=row["handoff_id"], receipt=request, reason=str(exc))
            )
            job.update(status="QUARANTINED", gap=str(exc))
        else:
            row.update(status="RECORDED", receipt=request)
            if request["software_status"] in {"FAILED", "UNKNOWN", "NO_EFFECT"}:
                job.update(status="FAILED", gap=request["software_status"])
            elif all(
                related.get(item["effect_id"], {}).get("status") == "RECORDED"
                for item in authority["effects"]
            ):
                job.update(status="VERIFIED", output_digest=request["result_digest"])
                record_stage_result(
                    state,
                    row["stage_ref"],
                    request["result_digest"],
                    request.get("engineering_verdict"),
                )
        if row["status"] == "QUARANTINED":
            return dict(reply, status=row["status"], current=False, reason=row["gap"])
        return dict(reply, status=row["status"], current=True)


def require_local_stage(contract, policy, operation, ref):
    if contract.get("require_stage"):
        require(
            policy.get("stage_control", {})
            .get("governed_operations", {})
            .get(operation)
            == "local"
            and ref is not None,
            "operation contract requires a governed stage",
        )


def prepare(store, op, request):
    require(
        not request.keys()
        - {
            "input",
            "request_id",
            "conditions",
            "output_path",
            "previous_digest",
            "stage_ref",
        },
        "unexpected operation input",
    )
    ident = text(request["request_id"])
    data = request["input"]
    require(isinstance(data, dict), "expected object input")
    with store.transaction() as state:
        policy = resolve(store, state)
        require(policy["harness"], "harness off")
        runner = (
            policy.get("stage_control", {})
            .get("governed_operations", {})
            .get(op, "local")
        )
        active = state["stages"].get(state["active"].get(op), {}).get("contract", {})
        components.require_skills(store, state, components.ROUTER)
        components.require_reader(store, state, op, reviewed=bool(active.get("cad_reader")))
        require_local_stage(active, policy, op, request.get("stage_ref"))
        authority = stage_eligibility(
            store,
            state,
            policy,
            op,
            ident,
            digest(data),
            request.get("stage_ref"),
            mode=runner,
        )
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
        if authority:
            ref = request["stage_ref"]
            route_choice, stage = stage_for(
                state, policy["stage_control"], identity(ref)
            )
            job.update(
                stage_ref=ref,
                runner=runner,
                stage_context=dict(
                    reviewer_roles=stage["reviewer_roles"],
                    approval_rule=stage["approval_rule"],
                    requirement=stage.get("requirement"),
                    scope=route_choice["route"]["scope"],
                ),
            )
        if runner == "model":
            authorization = state["decision_events"][
                request["stage_ref"]["authorization_event_id"]
            ]
            job["evidence_digest"] = digest(authorization["dependency_pins"])
        if runner in {"cad", "model"}:
            require(
                "output_path" not in request, "external jobs publish by handoff receipt"
            )
            job["status"] = "PENDING"
            state["jobs"][ident] = job
            return job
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
    try:
        job["route"] = route(contract["role"], "local-retrieval", store=store)
        reader = contract.get("cad_reader")
        if reader:
            require(
                set(data) == {"operation", "inputs"}
                and data["operation"] == reader["operation"]
                and type(data["inputs"]) is dict,
                "input operation differs from the staged CAD reader",
            )
            job["evidence"] = {"cad_reader": reader}
        else:
            job["evidence"] = evidence(contract, data, project=store.project, store=store)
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
        stage_eligibility(
            store,
            state,
            policy,
            op,
            ident,
            job["input_digest"],
            job.get("stage_ref"),
            mode="local",
        )
        if job["status"] == "PENDING":
            route(contract["role"], "local-retrieval", store=store, state=state)
            components.require_reader(store, state, op, reviewed=bool(contract.get("cad_reader")))
        old = state["jobs"].get(ident)
        if old is not None:
            require(old["fingerprint"] == fingerprint, "request ID conflict")
            if old["status"] != "BLOCKED":
                return old
        state["jobs"][ident] = job
    return job


def check(store, state, job):
    require(job["session"] == store.session, "different session")
    require(resolve(store, state)["harness"], "harness off")
    require(
        job["policy_revision"] == operation_policy(resolve(store, state)),
        "stale authorization",
    )
    require(job.get("runner", "local") == "local", "use the authorized external runner")
    require(not job.get("cancel_requested"), "job cancellation requested")
    stage_eligibility(
        store,
        state,
        resolve(store, state),
        job["operation"],
        job["request_id"],
        job["input_digest"],
        job.get("stage_ref"),
        mode="local",
    )
    _, snapshot = registry.snapshot_for(state, job["operation"], job["revision"])
    require_local_stage(
        snapshot["contract"],
        resolve(store, state),
        job["operation"],
        job.get("stage_ref"),
    )
    require(digest(job["request"]["input"]) == job["input_digest"], "input changed")
    components.require_reader(store, state, job["operation"], reviewed=bool(snapshot["contract"].get("cad_reader")))
    require(
        job["route"] == route(snapshot["contract"]["role"], "local-retrieval", store=store, state=state),
        "route changed",
    )
    return snapshot


def run(store, ident, resume=False):
    with store.transaction() as state:
        job = state["jobs"][ident]
        require(job["session"] == store.session, "different session")
        if job["status"] == "VERIFIED":
            stage_eligibility(
                store,
                state,
                resolve(store, state),
                job["operation"],
                job["request_id"],
                job["input_digest"],
                job.get("stage_ref"),
                mode=job.get("runner", "local"),
            )
            return job
        require(
            job["status"] == "PENDING"
            or (resume and job["status"] in ("INTERRUPTED", "FAILED")),
            "job cannot run in current state",
        )
        snapshot = check(store, state, job)
        require(
            not job.get("effect_handoff"),
            "effect already handed off; reconcile the original request",
        )
        job.update(
            status="CLAIMED", started=time.time(), claim=digest([ident, time.time_ns()])
        )
    request = job["request"]
    try:
        revalidate(job, snapshot["contract"], project=store.project, store=store)
        with store.transaction() as state:
            active = state["jobs"][ident]
            require(
                active["status"] == "CLAIMED" and active["claim"] == job["claim"],
                "job cancelled",
            )
            check(store, state, active)
            if active.get("stage_ref"):
                active["effect_handoff"] = digest(
                    [store.key, ident, active["input_digest"]]
                )
        output = registry.invoke(snapshot, request["input"])
        checks = registry.check_output(snapshot["contract"], output)
        if "output_path" in request:
            revalidate(job, snapshot["contract"], project=store.project, store=store)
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
            record_stage_result(
                state,
                active.get("stage_ref"),
                active["output_digest"],
                purpose_verdict(output["result"]["purposes"])
                if output.get("operation") == "purpose"
                else output.get("engineering_verdict"),
            )
            return active
    except Exception as exc:
        with store.transaction() as state:
            active = state["jobs"][ident]
            if active["status"] == "CLAIMED" and active["claim"] == job["claim"]:
                if active.get("effect_handoff") and "output" in locals():
                    state["quarantine"].append(
                        dict(
                            request_id=ident,
                            result_digest=digest(output),
                            result=output,
                            reason=str(exc),
                        )
                    )
                    active.update(status="QUARANTINED", gap=str(exc))
                else:
                    active.update(status="FAILED", gap=str(exc))
            return active


def purpose_verdict(purposes):
    states = {row["state"] for row in purposes.values()}
    return "FAIL" if "FAIL" in states else "PASS" if states == {"PASS"} else "OPEN"


def compact_job(job):
    """Report the engineering finding and separate software and authority records."""
    output = job.get("result") or {}
    result = output.get("result", output) if isinstance(output, dict) else {}
    if not isinstance(result, dict):
        result = {}
    purposes = result.get("purposes", {})
    finding = job.get("engineering_verdict", result.get("engineering_verdict"))
    missing = list(result.get("missing_evidence", []))
    evidence = []
    features = []
    by_purpose = {}
    for name, purpose in purposes.items():
        by_purpose[name] = purpose["state"]
        for ident, feature in purpose["features"].items():
            features.append(ident)
            if feature.get("reason"):
                missing.append(dict(feature=ident, reason=feature["reason"]))
            check = feature.get("check", {})
            if check.get("evidence"):
                evidence.append(dict(feature=ident, evidence=check["evidence"]))
    if purposes:
        states = set(by_purpose.values())
        finding = (
            "FAIL" if "FAIL" in states else "PASS" if states == {"PASS"} else "OPEN"
        )
    limiting = result.get("limiting_measurement")
    units = result.get("unit") or (result.get("placement") or {}).get("unit")
    if output.get("operation") == "projection":
        pixels = [
            (name, row)
            for name, row in result.get("features", {}).items()
            if type(row.get("distance_px")) in (float, int)
        ]
        if pixels:
            name, row = max(pixels, key=lambda pair: (pair[1]["distance_px"], pair[0]))
            limiting = dict(
                feature=name,
                value=row["distance_px"],
                unit="px",
                occluded_by=row.get("occluded_by", []),
            )
        features = [name for name, _ in pixels]
    ref = job.get("stage_ref")
    if job.get("gap"):
        missing.append(job["gap"])
    return dict(
        request_id=job["request_id"],
        operation=job["operation"],
        status=job["status"],
        engineering_verdict=finding if finding in ("PASS", "FAIL", "OPEN") else "OPEN",
        stage=ref.get("stage_id") if ref else None,
        occurrence=result.get("occurrence"),
        placement=result.get("placement"),
        change=result.get("change"),
        limiting_measurement=limiting,
        units=units,
        requirement=result.get(
            "requirement", job.get("stage_context", {}).get("requirement")
        ),
        feature_ids=features,
        purposes=by_purpose,
        evidence=evidence,
        missing_evidence=missing,
        next_action=job.get("next")
        or (
            "Resolve the missing evidence"
            if missing
            else "Read the recorded result for the decision"
        ),
        approval=job.get("stage_context") if ref else None,
        execution_authority=ref.get("authorization_event_id") if ref else None,
        local_reference=dict(
            request_id=job["request_id"],
            tool="eng_sk_status",
            result_digest=job.get("output_digest"),
        ),
    )


def job_action(store, action, ident):
    with store.transaction() as state:
        job = state["jobs"][ident]
        require(job["session"] == store.session, "different session")
        if action == "cancel":
            require(
                job["status"]
                in ("PENDING", "CLAIMED", "FAILED", "BLOCKED", "HANDED_OFF"),
                "job already terminal",
            )
            if job.get("effect_handoff") or job["status"] == "HANDED_OFF":
                job["cancel_requested"] = True
                for effect in state["stage_handoffs"].values():
                    if (
                        effect["request_id"] == ident
                        and effect["status"] == "HANDED_OFF"
                    ):
                        effect["cancel_requested"] = True
                for attempt in state["attempts"].values():
                    if attempt["request_id"] == ident and attempt["status"] in {
                        "SENT",
                        "RESULT",
                    }:
                        attempt["cancel_requested"] = True
            else:
                job["status"] = "CANCELLED"
        if action == "recover":
            require(job["status"] == "CLAIMED", "no active claim")
            job["status"] = "INTERRUPTED"
        return job
