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


def evidence(contract, data):
    from mcp_catalog import coordinator
    from resources import query

    with coordinator(None, query) as (call, _):
        aliases = call(None, "list_kbs", {})
        lookup = dict(
            term=contract["term"],
            sources=contract.get("aliases", ["engineering"]),
            page_size=10,
        )
        require(
            lookup["sources"] and set(lookup["sources"]) <= {a["kb"] for a in aliases},
            "unknown knowledge source",
        )
        search = call(None, "search_kbs", lookup)
        result = dict(
            aliases=aliases, lookup=lookup, search=search, source=contract["source"]
        )
        if contract.get("resource"):
            pin = contract["resource"]
            args = dict(
                kb=pin["kb"], id=pin["id"], rev=pin["rev"], snapshot=pin["snapshot"]
            )
            resource = call(None, "get", args)["result"]
            facts = data.get("facts", {})
            scope = data.get("scope", pin.get("scope", resource["scope"]))
            criteria = dict(
                kb=pin["kb"],
                snapshot=pin["snapshot"],
                kind=resource["kind"],
                scope=text(scope),
                goal=resource["goal"],
            )
            result.update(resource=resource, criteria=criteria)
            result["discover"] = call(None, "discover", criteria)["result"]
            result["select"] = call(None, "select", dict(criteria, facts=facts))[
                "result"
            ]
            result["evaluation"] = call(
                None, "evaluate", dict(args, scope=scope, facts=facts)
            )["result"]

            def pinned(row):
                return row["id"] == pin["id"] and row["rev"] == pin["rev"]

            selected = [row for row in result["select"] if pinned(row)]
            result["applicable"] = (
                scope == resource["scope"]
                and scope == pin.get("scope", scope)
                and pinned(resource)
                and pinned(result["evaluation"])
                and any(pinned(r) for r in result["discover"])
                and len(selected) == 1
                and selected[0]["outcome"] == "PASS"
                and result["evaluation"]["outcome"] == "PASS"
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
    return digest(pins)


def revalidate(job, contract):
    if contract.get("resource") or contract.get("require_search"):
        current = evidence(contract, job["request"]["input"])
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


def discipline(prompt):
    roles = [r for r in package.manifest()["components"] if r["kind"] == "profile"]
    for role in roles:
        if role["id"] in prompt.lower() or role["name"].lower() in prompt.lower():
            return role["id"]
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


def prompt_route(store, prompt):
    # Plain text can select instructions. It cannot grant an operation or change controls.
    role = discipline(prompt)
    if not role:
        return {}
    with store.transaction() as state:
        if not resolve(store, state)["harness"]:
            return {}
    wait = prompt.strip().lower().replace("-", " ") in (
        role.replace("-", " "),
        "load " + role.replace("-", " "),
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
            job["next"] = "resolve catalogue access and retry this request"
        else:
            _, snapshot = registry.snapshot_for(state, op, revision)
            contract = snapshot["contract"]
    job["revision"] = revision
    job["route"] = route(contract["role"], "local-retrieval")
    try:
        job["evidence"] = evidence(contract, data)
        if revision is None:
            search = job["evidence"]["search"]
            job["knowledge_gaps"] = [
                s
                for s in search.get("sources", [])
                if not s.get("outcome", "").startswith("complete") or s.get("has_more")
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
    except (ValueError, KeyError, TypeError, sqlite3.Error, OSError) as exc:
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
        revalidate(job, snapshot["contract"])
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
            revalidate(job, snapshot["contract"])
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
