"""Route known operations through the package, its live catalogue and a reviewed procedure."""

import json
from pathlib import Path
import re
import sqlite3
import stat
import sys
import time

from . import components, registry
from .policy import resolve
from .state import (
    RECALL_KEYS, Store, digest, encode, recall_metadata, recall_namespace,
    publication_matches, publish_candidate, recall_pointer_key, recall_scope, reference_identity,
    require, stage_publication, store_reference, text,
)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "kb"))
import package


def route(role, mode, *, store=None, state=None, detail="full"):
    if detail == "compact":
        selected = routing_decision(
            "route", "select role" if mode == "wait" else "prepare engineering guidance", mode,
            "none" if mode == "wait" else "review scope", "explicit-role-route",
            "Acknowledge this role and wait." if mode == "wait" else "Read the required referenced procedure sections.",
            owner=role,
        )
        return compact_route(selected, store=store, state=state)
    require(detail == "full", "unknown route detail")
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


def safe_failure(error, *, operation=None, request_id=None, source=None):
    """Keep a bounded controlled reason and reject path or credential-bearing text."""
    failure_code = type(error).__name__.casefold()
    fallback = {
        "valueerror": "Eligibility or validation check failed.",
        "keyerror": "A required record field is unavailable.",
        "typeerror": "A required record has an invalid shape.",
        "oserror": "A required local file or service is unavailable.",
        "importerror": "A required registered component is unavailable.",
        "subprocesserror": "A required local operation failed.",
    }.get(failure_code, "The requested operation could not continue.")
    reason = str(error).strip()
    safe_chars = re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._:()'\[\]-]{0,179}", reason)
    sensitive = re.search(r"(?i)\b(token|password|secret|credential|bearer|private key)\b", reason)
    opaque = re.search(r"(?<![A-Za-z0-9])[A-Za-z0-9_-]{24,}(?![A-Za-z0-9])", reason)
    opaque_value = opaque and re.search(r"[A-Z0-9]", opaque.group())
    reason = reason if safe_chars and not sensitive and not opaque_value else fallback
    # Keep a known revision-change diagnosis when a surrounding locator or
    # source detail makes the full exception unsuitable for display.
    if reason == fallback and re.search(r"(?i)\binput revision changed\b", str(error)):
        reason = "input revision changed"
    result = dict(status="BLOCKED", failure_code=failure_code, reason=reason)
    locator = {}
    if operation:
        locator["operation"] = operation
    if request_id:
        locator["request_id"] = request_id
    if source:
        locator["source"] = source
    if locator:
        result["input_locator"] = locator
    return result


def has_phrase(value, phrase):
    words = " ".join(re.findall(r"[^\W_]+", value.casefold()))
    needle = " ".join(re.findall(r"[^\W_]+", phrase.casefold()))
    return bool(needle and f" {needle} " in f" {words} ")


CATALOGUE_ERRORS = (ValueError, KeyError, TypeError, sqlite3.Error, OSError)


class ProvisionExcluded(ValueError):
    """The exact candidate was read and failed an explicit applicability check."""



def resource_decision(call, args, resource, scope, facts, *, active=False):
    criteria = dict(
        kb=args["kb"], kind=resource["kind"], scope=text(scope), goal=resource["goal"]
    )
    if active:
        criteria["history"] = False
    if "snapshot" in args:
        criteria["snapshot"] = args["snapshot"]
    if "source_revision" in args:
        criteria["source_revision"] = args["source_revision"]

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


REVIEW_EVIDENCE = {
    "check load case": ("pinned load definition", "drawing revision", "governing check"),
    "compare bearing clearance": ("drawing callout", "applicable part", "sourced tolerance"),
}
PROVISION_FIELDS = {
    "resource": "id", "statement": "statement_id", "passage": "passage_id",
    "media": "media_reference_id", "discovery": "source_id",
}
PROVISION_TOOLS = {
    "resource": "get", "statement": "statement_source", "passage": "passage_source",
    "media": "media_record", "discovery": "discovery_record",
}


def evidence_policy(operation):
    """Identify required evidence separately from supporting sources for each existing operation."""
    from .capabilities import load

    required = list(dict.fromkeys(
        evidence_id
        for row in load().values() if row["operation"] == operation
        for evidence_id in row["evidence"]
    ))
    required.extend(key for key in REVIEW_EVIDENCE.get(operation, ()) if key not in required)
    supporting = [] if operation in {"status", "inventory"} else [
        "project-register", "applicable-bibliography",
    ]
    return dict(required=required, supporting=supporting)


def requirement_phases(spec):
    """Yield the bounded methods in order. Synonyms need a project source pin."""
    record_id = spec.get("record_id")
    term = spec.get("term")
    if record_id:
        yield "exact-id", text(record_id), record_id
    aliases = spec.get("exact_aliases", [])
    require(isinstance(aliases, list) and len(aliases) <= 8, "expected up to eight authored aliases")
    for alias in dict.fromkeys([*aliases, *([term] if term and not record_id else [])]):
        yield "authored-alias", text(alias), None
    if synonym := spec.get("synonym"):
        pin = synonym["pin"]
        require(type(pin) is dict and pin.get("id") and (pin.get("revision") is not None or pin.get("sha256"))
                and pin.get("locator"), "project synonym needs an identity, revision and source locator")
        yield "pinned-synonym", text(synonym["term"]), None
    if term:
        yield "fts", text(term), None
    bibliography = spec.get("bibliography", [])
    require(isinstance(bibliography, list) and len(bibliography) <= 8, "expected up to eight bibliography IDs")
    for identity in dict.fromkeys(bibliography):
        yield "bibliography", text(identity), identity


def read_provision(call, hit, spec, source_revision):
    """Read the exact provision and recheck all applicable source and evidence pins."""
    kb, kind, ident = hit["kb"], hit["kind"], hit["id"]
    require(kb == spec["kb"] and kind == spec["kind"], "reference alias or kind differs")
    if spec.get("revision") is not None:
        require(hit["revision"] == spec["revision"], "reference revision differs")
    require(source_revision and hit.get("source_revision") == source_revision,
            "source revision changed; repeat the exact lookup")
    tool = PROVISION_TOOLS[kind]
    args = dict(kb=kb, id=ident, source_revision=source_revision)
    if kind == "resource":
        args["rev"] = hit["revision"]
    if kind == "discovery":
        target = hit.get("expand", {}).get("arguments", {})
        args = dict(kb=kb, source_id=target.get("source_id", ident), source_revision=source_revision)
        if target.get("edition_id"):
            args["edition_id"] = target["edition_id"]
        if target.get("page"):
            args["page"] = target["page"]
        args.update(limit=1000, record_id=ident)
    reply = call(None, tool, args)
    require(reply.get("kb", kb) == kb and reply.get("source_revision") == source_revision,
            "exact read lacks the matching source revision")
    record = reply["result"]
    source = record
    expected_identity = args.get("source_id", ident)
    observed_identity = record.get(PROVISION_FIELDS[kind])
    if kind == "discovery" and not observed_identity:
        observed_identity = record.get("source", {}).get("source_id")
    require(observed_identity == expected_identity, "exact read returned a different record")
    if kind == "discovery":
        matches = [row for row in record.get("records", ()) if row.get("discovery_id") == ident]
        require(len(matches) == 1 and not matches[0].get("content_truncated"),
                "exact discovery record is unavailable or partial")
        nested = matches[0]
        if locator := hit.get("metadata", {}).get("locator"):
            require(nested.get("locator") == locator, "exact discovery locator differs")
        record = {**record, **nested, "records": []}
        source = record
    if kind == "resource":
        require(type(args["rev"]) is int and record.get("rev") == args["rev"], "resource revision differs")
        reply = call(None, "source", args)
        require(reply.get("kb", kb) == kb and reply.get("source_revision") == source_revision,
                "procedure source lacks the matching revision")
        source = reply["result"]
    provision_pin = None
    if kind == "passage":
        indexed = hit.get("metadata") or {}
        for key in ("edition_id", "locator"):
            if indexed.get(key) is not None:
                require(record.get(key) == indexed[key], f"exact passage {key} differs from its reference")
    if kind == "passage" and not any(record.get(key) for key in ("text", "passage_text", "span_text")):
        statement = record.get("statement_id")
        require(statement, "exact passage lacks a linked statement provision")
        reply = call(None, "statement_source", dict(kb=kb, id=statement, source_revision=source_revision))
        linked = reply["result"]
        require(reply.get("kb", kb) == kb and reply.get("source_revision") == source_revision
                and linked.get("statement_id") == statement and linked.get("edition_id") == record.get("edition_id"),
                "linked statement lacks the exact passage source identity or revision")
        require(linked.get("locator") and linked.get("statement_text"), "linked statement provision is unavailable")
        # The statement supplies the provision and its applicability. The passage
        # keeps its own identity and locator. Each record keeps its validity limits.
        source = {key: linked[key] for key in (
            "statement_text", "scope", "datum", "conditions", "access_scope", "status",
            "valid_from", "valid_until", "limits",
        ) if linked.get(key) is not None}
        for key in ("scope", "datum", "access_scope"):
            if record.get(key) is not None and source.get(key) is not None:
                if record[key] != source[key]:
                    raise ProvisionExcluded(f"passage and linked statement differ in {key}")
        provision_pin = dict(kb=kb, kind="statement", id=statement, source_revision=source_revision,
                             edition_id=linked["edition_id"], locator=linked["locator"])
        if linked.get("revision") is not None:
            provision_pin["edition_revision"] = linked["revision"]
    primary = {**record, **source, **source.get("citation", {})}
    expected = spec.get("matching", {})
    require(type(expected) is dict and expected.keys() <= {
        "scope", "edition_id", "datum", "source_revision", "access", "locator",
    }, "unsupported applicability field")
    observed = dict(primary, source_revision=source_revision, access=primary.get("access_scope", "local"))
    if "datum" not in observed and isinstance(primary.get("conditions"), dict):
        observed["datum"] = primary["conditions"].get("datum")
    for key, value in expected.items():
        require(value is not None, f"expected applicability value unavailable: {key}")
        if observed.get(key) != value:
            raise ProvisionExcluded(f"incompatible {key}")
    applicability = (record, source, source.get("citation", {}))
    if any(row.get("status") in {"withdrawn", "superseded"} for row in applicability):
        raise ProvisionExcluded("source is withdrawn or superseded")
    if spec.get("as_of"):
        from datetime import date

        on = date.fromisoformat(spec["as_of"])
        for row in applicability:
            for key, compare in (("valid_from", lambda value: value <= on), ("valid_until", lambda value: on <= value)):
                if row.get(key) and not compare(date.fromisoformat(row[key][:10])):
                    raise ProvisionExcluded(f"source outside {key}")
    edition, locator = observed.get("edition_id"), observed.get("locator")
    content = next((primary[key] for key in (
        "indexed_paraphrase", "text", "passage_text", "span_text", "statement_text", "content", "segments",
    ) if primary.get(key)), None)
    if kind == "discovery":
        edition = edition or record.get("edition", {}).get("edition_id")
        locator = locator or record.get("source", {}).get("locator")
    require(edition and locator and content, "exact source lacks an edition, locator or readable provision")
    result = dict(pin=dict(kb=kb, kind=kind, id=ident, revision=hit["revision"],
                           source_revision=source_revision, edition_id=edition, locator=locator),
                  content=content, content_sha256=digest(content))
    if provision_pin is not None:
        result.update(provision_pin=provision_pin, text_scope="linked-statement")
    if kind == "discovery":
        result["exact_lookup"] = recall_metadata(args, ("source_id", "edition_id", "page"))
    if spec.get("claim_field"):
        key = text(spec["claim_field"])
        require(primary.get(key) is not None, f"exact provision lacks claim field {key}")
        result["claim"] = primary[key]
    return result


def required_result(receipt, spec, reason):
    claims = {digest(row["claim"]) for row in receipt["provisions"] if "claim" in row}
    if len(claims) > 1:
        return dict(receipt, status="CONFLICT", reason="contradictory applicable provisions")
    if "expected_claim" in spec:
        if not claims:
            return dict(receipt, reason="verified provision lacks the registered claim field")
        if digest(spec["expected_claim"]) not in claims:
            return dict(receipt, status="FAIL", reason="verified claim differs from the registered expectation")
    return dict(receipt, status="PASS", reason=reason)


def recall_required_item(call, identity, spec, aliases, prior=(), shared_call=None, prior_lookup=None):
    receipt = dict(id=identity, status="UNKNOWN", attempts=[], provisions=[], rejected=[])
    if spec is None:
        return dict(receipt, reason="required evidence specification unavailable")
    require(type(spec) is dict and spec.get("kind") in PROVISION_TOOLS, "expected a supported exact evidence kind")
    kb = text(spec["kb"])
    allowed = aliases.get(kb, {})
    if allowed.get("availability") != "available" or not allowed.get("revision"):
        return dict(receipt, reason=f"source unavailable or unpinned: {kb}",
                    next_lookup=dict(tool="list_kbs", arguments=dict(detail="references", aliases=[kb])))
    seen = set()
    eligible = []
    eligible_keys = set()
    for item in prior:
        pin = item["pin"]
        if item["obligation"] != identity or pin["source_revision"] != allowed["revision"]:
            continue
        if spec.get("record_id") and pin["id"] != spec["record_id"]:
            continue
        try:
            hit = dict(pin, metadata=recall_metadata(pin, ("edition_id", "locator")))
            if pin["kind"] == "discovery":
                require(item.get("exact_lookup", {}).get("source_id"), "prior discovery source is unavailable")
                hit["expand"] = {"arguments": item["exact_lookup"]}
            provision = read_provision(shared_call or call, hit, spec, allowed["revision"])
            require(provision["pin"] == pin and provision["content_sha256"] == item["content_sha256"]
                    and provision.get("provision_pin") == item.get("provision_pin"),
                    "prior evidence locator, edition or provision changed")
        except CATALOGUE_ERRORS:
            continue
        key = digest(provision)
        if key not in eligible_keys:
            eligible.append(provision)
            eligible_keys.add(key)
    # A same-request receipt can contain valid exact provisions from a page
    # that did not finish coverage, or from a completed phase whose result was
    # CONFLICT. Revalidate those pins above, then finish the recorded lookup
    # before deciding whether the provisions pass, conflict, or support absence.
    if eligible and not prior_lookup:
        receipt.update(provisions=eligible, attempts=[dict(method="verified-prior-exact", read_provisions=len(eligible))])
        return required_result(receipt, spec, "prior exact provision reverified")
    record_id = spec.get("record_id")
    revision = spec.get("revision")
    if spec["kind"] == "resource" and record_id is not None and type(revision) is int and revision > 0:
        hit = dict(kb=kb, kind="resource", id=text(record_id), revision=revision,
                   source_revision=allowed["revision"])
        attempt = dict(method="pinned-exact", operation="read_provision", arguments=hit,
                       read_provisions=0)
        receipt["attempts"].append(attempt)
        try:
            provision = read_provision(shared_call or call, hit, spec, allowed["revision"])
        except CATALOGUE_ERRORS as error:
            attempt.update(failure_code="exact-provision-read-failed", observed=type(error).__name__,
                           reason=str(error))
            receipt["rejected"].append(dict(identity=(kb, "resource", text(record_id), revision),
                                             operation="read_provision", failed_step="pinned-exact-read",
                                             failure_code="exact-provision-read-failed",
                                             expected="applicable exact provision", observed=type(error).__name__,
                                             locator=recall_metadata(hit, ("kb", "kind", "id", "revision")),
                                             reason=str(error)))
            return dict(receipt, reason="pinned exact provision read failed",
                        next_lookup=dict(tool="get", arguments=dict(kb=kb, id=text(record_id), rev=revision,
                                                                       source_revision=allowed["revision"])))
        else:
            attempt["read_provisions"] = 1
            receipt.update(provisions=[provision])
            return required_result(receipt, spec, "pinned exact provision verified")
    complete = True
    queried = False
    next_lookup = None
    for method, term, exact in requirement_phases(spec):
        args = dict(detail="references", sources=[kb], term=term, kind=spec["kind"],
                    mode="phrase" if method == "fts" else "exact", page_size=10)
        continued_from = None
        if prior_lookup and method == prior_lookup.get("method"):
            previous_args = prior_lookup.get("arguments")
            page = prior_lookup.get("page")
            source_revision = prior_lookup.get("source_revision")
            expected = dict(previous_args or {})
            offset, snapshot = expected.pop("offset", None), expected.pop("snapshot", None)
            next_offset = page.get("next_offset") if isinstance(page, dict) else None
            if (source_revision == allowed["revision"] and expected == args
                    and isinstance(snapshot, str) and snapshot
                    and type(offset) is int and type(next_offset) is int and offset == next_offset <= 400
                    and offset > page.get("offset", -1)
                    and page.get("has_more") is True):
                args.update(offset=offset, snapshot=snapshot)
                continued_from = prior_lookup.get("request_id")
        completed_phase = next((phase for phase in prior_lookup.get("completed", ())
                                if phase.get("method") == method
                                and phase.get("arguments") == args
                                and phase.get("source_revision") == allowed["revision"]
                                and phase.get("coverage_complete") is True), None) if isinstance(prior_lookup, dict) else None
        if completed_phase:
            queried = True
            continue
        attempt = dict(method=method, arguments=args, page={}, sources=[], matches=0, read_provisions=0,
                       coverage_complete=False)
        if continued_from:
            attempt["continued_from"] = continued_from
        if method == "pinned-synonym":
            attempt["synonym_pin"] = spec["synonym"]["pin"]
        receipt["attempts"].append(attempt)
        queried = True
        try:
            response = (shared_call or call)(None, "search_kbs", args)
            page = response["page"]
            sources = response.get("sources", [])
            attempt.update(page=page, sources=sources, matches=len(response.get("matches", [])),
                           outcome=response.get("outcome"))
            if response.get("diagnostic") and not sources:
                attempt["failure"] = dict(operation="search_kbs", failed_step="source-authorization",
                                          failure_code="catalogue-diagnostic", expected="authorized source state",
                                          actual="diagnostic returned", reason=response["diagnostic"])
                return dict(receipt, reason=response["diagnostic"], blocked_reference=response.get("blocked_reference"),
                            next_lookup=next_lookup or response.get("next_lookup"))
            state = next((row for row in sources if row["kb"] == kb), None)
            if state is None:
                attempt["failure"] = dict(operation="search_kbs", failed_step="source-state",
                                          failure_code="source-state-missing", expected=kb, actual="not returned")
                return dict(receipt, reason=f"source coverage lost: {kb}",
                            next_lookup=dict(tool="list_kbs", arguments=dict(detail="references", aliases=[kb])))
            if state.get("revision") != allowed["revision"]:
                attempt["failure"] = dict(operation="search_kbs", failed_step="source-revision-check",
                                          failure_code="source-revision-changed", expected=allowed["revision"],
                                          actual=state.get("revision"))
                return dict(receipt, reason=f"source coverage lost: {kb}",
                            next_lookup=dict(tool="list_kbs", arguments=dict(detail="references", aliases=[kb])))
            if not state.get("outcome", "").startswith("complete"):
                attempt["failure"] = dict(operation="search_kbs", failed_step="source-coverage-check",
                                          failure_code="source-coverage-incomplete", expected="complete source",
                                          actual=state.get("outcome"))
                return dict(receipt, reason=f"source coverage lost: {kb}",
                            next_lookup=dict(tool="list_kbs", arguments=dict(detail="references", aliases=[kb])))
            offset = args.get("offset", 0)
            valid_page = (
                response.get("outcome") == "complete"
                and page.get("offset") == offset
                and bool(page.get("snapshot"))
                and ("snapshot" not in args or page.get("snapshot") == args["snapshot"])
                and type(page.get("has_more")) is bool
            )
            if not valid_page:
                complete = False
                attempt["coverage_complete"] = False
                if next_lookup is None:
                    next_lookup = dict(tool="search_kbs", arguments=args)
            elif page["has_more"]:
                complete = False
                attempt["coverage_complete"] = False
                following = page.get("next_offset")
                if next_lookup is None:
                    continuation = dict(args)
                    if type(following) is int and offset < following <= 400:
                        continuation.update(offset=following, snapshot=page["snapshot"])
                    next_lookup = dict(tool="search_kbs", arguments=continuation)
            else:
                attempt["coverage_complete"] = True
            hits = response.get("matches", [])
            for hit in hits:
                if exact and hit["id"] != exact:
                    continue
                key = (hit["kb"], hit["kind"], hit["id"], hit["revision"])
                if key in seen:
                    continue
                seen.add(key)
                try:
                    provision = read_provision(shared_call or call, hit, spec, allowed["revision"])
                except CATALOGUE_ERRORS as error:
                    excluded = isinstance(error, ProvisionExcluded)
                    receipt["rejected"].append(dict(
                        identity=key,
                        operation="read_provision",
                        failed_step="exact-source-validation",
                        failure_code="explicit-incompatibility" if excluded else "unclassified-provision-read-error",
                        expected="applicable exact provision",
                        observed=type(error).__name__,
                        locator=recall_metadata(hit, ("kb", "kind", "id", "revision", "edition_id", "locator")),
                        reason=str(error),
                    ))
                    # Only an explicit applicability rejection excludes a hit.
                    # Other read errors leave the search coverage incomplete.
                    if not excluded:
                        complete = False
                        attempt["coverage_complete"] = False
                        if next_lookup is None:
                            exact_args = dict(kb=key[0], id=key[2], source_revision=allowed["revision"])
                            if key[1] == "resource":
                                exact_args["rev"] = key[3]
                            next_lookup = dict(tool=PROVISION_TOOLS[key[1]], arguments=exact_args)
                else:
                    attempt["read_provisions"] += 1
                    eligible.append(provision)
        except CATALOGUE_ERRORS as error:
            attempt.update(outcome="failed", failure=dict(
                operation="search_kbs", failed_step="search-page-read",
                failure_code="catalogue-read-failed", expected="search page and source states",
                actual=type(error).__name__, reason=str(error),
            ))
            return dict(receipt, reason="catalogue search read failed",
                        next_lookup=next_lookup or dict(tool="search_kbs", arguments=args))
        if eligible:
            receipt["provisions"] = eligible
            if not complete:
                return dict(receipt, reason="applicable source coverage is incomplete",
                            next_lookup=next_lookup)
            return required_result(receipt, spec, "exact provision verified")
    if eligible:
        receipt["provisions"] = eligible
        if not complete:
            return dict(receipt, reason="applicable source coverage is incomplete",
                        next_lookup=next_lookup)
        return required_result(receipt, spec, "reverified exact provisions remain applicable")
    if complete and queried and (not spec.get("require_bibliography") or spec.get("bibliography")):
        return dict(receipt, status="ABSENT", reason="complete applicable lookup found no eligible provision")
    return dict(receipt, reason="applicable source coverage is incomplete",
                next_lookup=next_lookup or dict(tool="search_kbs", arguments=receipt["attempts"][-1]["arguments"])
                if receipt["attempts"] else None)


def recall_required(call, contract, aliases, result):
    specifications = contract["evidence_requirements"]
    require(type(specifications) is dict, "expected evidence requirements by ID")
    declared = result["evidence_policy"]
    supporting = list(dict.fromkeys([*declared["supporting"], *(
        key for key, spec in specifications.items() if isinstance(spec, dict) and spec.get("required") is False
    )]))
    required = list(dict.fromkeys([*declared["required"], *(
        key for key in specifications if key not in supporting
    )]))
    available = {row["kb"]: row for row in aliases}
    records = []
    pinned_reads = {}

    def shared_call(context, tool, arguments):
        if tool != "search_kbs" and tool not in set(PROVISION_TOOLS.values()) | {"source"}:
            return call(context, tool, arguments)
        cache_key = (tool, json.dumps(arguments, sort_keys=True, separators=(",", ":")))
        if cache_key not in pinned_reads:
            pinned_reads[cache_key] = call(context, tool, arguments)
        return pinned_reads[cache_key]

    prior_lookups = contract.get("prior_lookups", {})
    require(type(prior_lookups) is dict, "expected prior lookups by evidence obligation")
    for key in required:
        try:
            records.append(recall_required_item(call, key, specifications.get(key), available,
                                                contract.get("prior_evidence", ()), shared_call,
                                                prior_lookups.get(key)))
        except CATALOGUE_ERRORS as error:
            records.append(dict(id=key, status="UNKNOWN", attempts=[], provisions=[], rejected=[], reason=str(error)))
    result["required_evidence"] = records
    result["supporting_evidence"] = [key for key in supporting if key not in required]
    result["missing_required_evidence"] = [row["id"] for row in result["required_evidence"]
                                           if row["status"] != "PASS"]
    states = {row["status"] for row in result["required_evidence"]}
    result["evidence_status"] = next((state for state in ("CONFLICT", "FAIL") if state in states),
                                     "UNKNOWN" if result["missing_required_evidence"] else "PASS")


def catalogue_evidence(call, contract, data, result):
    lookup = result["lookup"]
    listed = call(None, "list_kbs", dict(detail="references", aliases=lookup["sources"]))
    aliases = listed["aliases"] if isinstance(listed, dict) else listed
    result["aliases"] = aliases
    if isinstance(listed, dict):
        result["inventory_coverage"] = {"coverage": listed.get("coverage"), "page": listed.get("page")}
    if len(lookup["sources"]) > 8:
        result["search"].update(
            diagnostic="explicit-local-alias-selection-required",
            next_lookup=dict(tool="list_kbs", arguments=dict(detail="references", aliases=lookup["sources"])),
        )
        result.get("catalog_gaps", []).append("compact evidence requires at most eight explicitly authorized aliases")
        return
    known = {a["kb"] for a in aliases if a.get("availability", "available") == "available"}
    retrieval = contract.get("retrieval")
    if retrieval:
        for alias in dict.fromkeys(lookup["sources"]):
            if alias not in known:
                result["catalog_gaps"].append(f"unknown knowledge source: {alias}")
        available = dict(
            lookup, sources=[alias for alias in lookup["sources"] if alias in known]
        )
    else:
        require(lookup["sources"], "explicit local knowledge source required")
        available = dict(lookup, sources=[alias for alias in lookup["sources"] if alias in known])
        if "evidence_requirements" not in contract and not available["sources"]:
            raise ValueError("unknown or unavailable knowledge source")
    if "evidence_requirements" in contract:
        recall_required(call, contract, aliases, result)
    if available["sources"] and ("evidence_requirements" not in contract or contract.get("require_search")):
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
        listed_source = next((row for row in aliases if row["kb"] == pin["kb"]), {})
        if listed_source.get("revision"):
            args["source_revision"] = listed_source["revision"]
        resource = call(None, "get", args)["result"]
        scope = data.get("scope", pin.get("scope", resource["scope"]))
        result["resource"] = resource
        if retrieval or contract.get("citation_pin"):
            result["resource_source"] = call(None, "source", args)["result"]
        if citation_pin := contract.get("citation_pin"):
            require(resource.get("id") == pin["id"] and resource.get("rev") == pin["rev"],
                    "pinned resource revision differs from catalogue result")
            citation = result["resource_source"].get("citation", {})
            require(all(citation.get(key) == value for key, value in citation_pin.items()),
                    "pinned source edition or locator differs from catalogue result")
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
    if hit.get("source_revision"):
        args["source_revision"] = hit["source_revision"]
    resource = call(None, "get", args)["result"]
    searched = hit.get("metadata") or hit["record"]
    if (
        any(
            resource.get(key) != searched.get(key) for key in ("kind", "scope", "goal", "title")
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
                    sources=reply.get("sources", []),
                    gaps=reply.get("gaps", []),
                )
            )
            if reply.get("diagnostic") and not reply.get("sources"):
                receipt.update(gap=reply["diagnostic"], blocked_reference=reply.get("blocked_reference"),
                               next_lookup=reply.get("next_lookup"))
                break
            stable = (
                reply["outcome"] == "complete"
                and page.get("offset") == offset
                and page.get("snapshot")
                and (snapshot is None or page["snapshot"] == snapshot)
            )
            if stable or reply.get("detail") == "references":
                healthy = {row["kb"] for row in reply["sources"] if row["outcome"].startswith("complete")}
                for hit in reply.get("matches", []):
                    if not stable and hit["kb"] not in healthy:
                        continue
                    record = hit.get("metadata") or hit.get("record", {})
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

    operation = contract.get("operation")
    if operation in REVIEW_EVIDENCE and "evidence_requirements" not in contract:
        contract = dict(contract, evidence_requirements={})
    evidence_scope = evidence_policy(operation) if operation else {"required": [], "supporting": []}
    if operation in {"status", "inventory"}:
        return dict(evidence_policy=evidence_scope, evidence_status="PASS", required_evidence=[])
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
        detail="references",
    )
    result = dict(
        aliases=[],
        catalog_gaps=[],
        evidence_policy=evidence_scope,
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
        # Preserve evidence already collected before a later catalogue read failed.
        # An empty alias list means the first read failed and no partial receipt exists.
        if not result["aliases"]:
            raise
        result["search"].setdefault("outcome", "incomplete")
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
    if "evidence_requirements" in contract or contract.get("operation") in REVIEW_EVIDENCE:
        require(result.get("evidence_status") == "PASS", "required evidence did not pass")
        pins["obligations"] = [{
            "id": item["id"],
            "provisions": [{key: row[key] for key in ("pin", "provision_pin", "content_sha256") if key in row}
                           for row in item["provisions"]],
        } for item in result["required_evidence"]]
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


def capability_evidence_pins(result):
    pins = {}
    for row in result.get("required_evidence", ()):
        if row.get("status") != "PASS" or len(row.get("provisions", ())) != 1:
            continue
        pin = row["provisions"][0].get("pin", {})
        if not isinstance(pin, dict) or not pin.get("id"):
            continue
        projected = {key: pin[key] for key in ("id", "revision", "sha256") if key in pin}
        if projected.get("revision") is not None or projected.get("sha256"):
            pins[row["id"]] = projected
    lookup = result.get("lookup", {})
    requested = lookup.get("sources", ()) if isinstance(lookup, dict) else ()
    aliases = result.get("aliases", ())
    if requested and isinstance(aliases, list):
        selected = {row.get("kb"): row for row in aliases if isinstance(row, dict)}
        scoped = [selected.get(alias) for alias in requested]
        if all(row and row.get("availability", "available") == "available"
               and row.get("revision") is not None for row in scoped):
            pins["source-scope"] = {
                "id": "sources:" + ",".join(requested),
                "sha256": digest([(row["kb"], row["revision"]) for row in scoped]),
            }
    return pins


def capability_input_types(operation, data):
    declared = data.get("input_types", ())
    result = {value for value in declared if isinstance(value, str)} if isinstance(declared, (list, tuple)) else set()
    # The catalog-search entry point consumes this exact public query shape.
    if (operation == "search" and isinstance(data.get("term"), str) and data["term"].strip()
            and (isinstance(data.get("source"), str) or isinstance(data.get("sources"), list))):
        result.add("catalog-query")
    return tuple(sorted(result))


def search_contract(operation, data, contract):
    if operation != "search":
        return contract
    term = data.get("term")
    sources = data.get("sources")
    if sources is None and isinstance(data.get("source"), str):
        sources = [data["source"]]
    if isinstance(term, str) and term.strip() and isinstance(sources, list) and sources:
        return dict(contract, term=term, aliases=sources, source="authorized local catalogue search")
    return contract


def revalidate(job, contract, *, project=None, store=None):
    if "evidence_requirements" in contract or contract.get("operation") in REVIEW_EVIDENCE or any(
        contract.get(key)
        for key in ("resource", "require_search", "retrieval", "require_method")
    ):
        prepared = list(prior_evidence(job))
        current = evidence(dict(contract, prior_evidence=prepared), job["request"]["input"],
                           project=project, store=store)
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
    if "edition" in pin or "locator" in pin:
        require("edition" in pin and "locator" in pin, "supply both source edition and locator")
        contract["citation_pin"] = dict(edition_id=text(pin["edition"]), locator=text(pin["locator"]))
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


# The exact control parser handles operator commands before this conversational path.
INACTIVE_TEXT = re.compile(
    r"(?ms)^[ \t]*(?P<fence>`{3,}|~{3,})[^\n]*\n.*?(?:^[ \t]*(?P=fence)[ \t]*(?:\n|$)|\Z)"
    r"|^[ \t]*>[^\n]*"
    r"|(?s:`[^`]*`|\"[^\"\n]*\"|“[^”]*”|‘[^’]*’|(?<!\w)'[^'\n]*'(?!\w))"
)
CLAUSE_BREAK = re.compile(
    r"[!?;]+|\.(?=\s|$)|\n+"
    r"|(?:,\s*|\s+)\b(?:but|and)\s+(?=(?:please\s+)?(?:do\s+not|don['’]t|never|avoid|stop|halt|pause)\b)"
    r"|,\s*(?=(?:please\s+)?(?:use|assign|select|review|audit|check)\b)"
    r"|\s+(?=without\s+(?:search|read|look|quer|retriev|us(?:e|ing))\w*\b)",
    re.I,
)
NEGATED = re.compile(r"^(?:please\s+)?(?:do\s+not|don['’]t|never|avoid|no|without)\b", re.I)
ROLE_CONSTRAINT = re.compile(
    r"^(?:use|using|assign|assigning|select|selecting)\s+(?P<role>.+?)(?:\s+(?:as|for|to)\b.*)?$", re.I
)
RETRIEVAL_CONSTRAINT = re.compile(
    r"^(?:search(?:ing)?|read(?:ing)?|look(?:ing)?\s+up|quer(?:y|ying)|retriev(?:e|ing)"
    r"|(?:use|using)\s+(?:the\s+)?Knowledge Search)\b",
    re.I,
)
STOP_REQUEST = re.compile(
    r"^(?:please\s+)?(?:stop|halt|pause)\s+(?P<target>(?!(?:button|command|condition|criteria|criterion|state)\b).+)$", re.I
)
RESUME_REQUEST = re.compile(r"^(?:please\s+)?(?:continue|resume|carry on)\b", re.I)
ROLE_ORDER = re.compile(
    r"^(?:please\s+)?(?:use|assign|select)\s+(?P<roles>.+?)"
    r"\s+(?:(?:as\s+(?:the\s+)?reviewer\s+)?to\s+|for\s+)(?P<subject>.+)$", re.I
)
LOAD_ORDER = re.compile(r"^(?:please\s+)?load\s+(?P<role>.+?)(?:\s*,?\s+and\s+wait)?$", re.I)
AUDIT_REQUEST = re.compile(r"^(?:please\s+)?(?:audit|check|compare|inspect|open|read|review|verify|import|export|convert|save)\b", re.I)
SUPPLIED_ONLY = re.compile(r"\b(?:using\s+only|from\s+only|supplied|provided)\b", re.I)
LOCAL_PROCEDURE = re.compile(r"\b(?:checklist|procedure|standards?|code requirements?)\b", re.I)
TASK_MATCH_FIELDS = ("task_id", "revision", "owner", "scope")
DRAFTING = ("engineering-writing", "engineering-controlled-language")


def routing_decision(intent, operation, mode, evidence, reason, next_action, *,
                     owner=None, readers=(), skills=(), subject=None,
                     revision=None, constraints=()):
    return {
        "intent": intent,
        "operation": operation,
        "mode": mode,
        "owner_profile": owner,
        "readers": list(readers),
        "evidence_obligation": evidence,
        "reason": reason,
        "next_action": next_action,
        "task_revision": revision,
        "skills": list(skills),
        "subject": subject,
        "constraints": list(constraints),
    }


def active_clauses(prompt):
    """Mask quoted and fenced data before recognizing conversational instructions."""
    def mask(match):
        if match["fence"]:
            return re.sub(r"[^\n]", " ", match[0])
        return "\ufff0" + " " * (len(match[0]) - 1)

    masked = INACTIVE_TEXT.sub(mask, prompt)
    clauses, constraints, original = [], [], []
    start = 0
    for boundary in (*CLAUSE_BREAK.finditer(masked), None):
        end = boundary.start() if boundary else len(masked)
        active = masked[start:end].strip()
        raw = prompt[start:end].strip()
        if NEGATED.match(active):
            constraints.append(raw)
        elif active.strip("\ufff0 "):
            clauses.append(active)
            original.append(raw)
        if boundary:
            start = boundary.end()
    return clauses, constraints, original


def profile_phrase(value):
    phrase = " ".join(re.findall(r"[^\W_]+", value.casefold()))
    phrase = phrase.removeprefix("the ").removeprefix("a ")
    for suffix in (" profile", " role"):
        phrase = phrase.removesuffix(suffix)
    return phrase


def profile_names():
    return {
        profile_phrase(value): item["id"]
        for item in package.manifest()["components"]
        if item["kind"] == "profile"
        for value in (item["id"], item["name"])
    }


def constraint_actions(constraints):
    for constraint in constraints:
        prefix = NEGATED.match(constraint)
        if prefix:
            yield constraint[prefix.end():].strip()


def continuation_decision(context, profiles, constraints, excluded_owners):
    context = context if isinstance(context, dict) else {}
    current = context.get("current_task")
    prior = context.get("prior_task")
    reason = "task-identity-incomplete"
    evidence = "task identity, revision, owner, scope and stop state"
    if all(isinstance(item, dict) for item in (current, prior)):
        complete = all(
            isinstance(record.get(key), str) and record[key].strip()
            for record in (current, prior) for key in TASK_MATCH_FIELDS
        )
        if complete:
            reason = next(
                (f"task-{key.replace('_', '-')}-mismatch"
                 for key in TASK_MATCH_FIELDS if current[key] != prior[key]),
                None,
            )
            if any(record.get("stopped", False) is not False for record in (current, prior)):
                reason = "task-stopped"
            if reason is None and current["owner"] not in profiles.values():
                reason = "task-owner-unknown"
            if reason is None and current["owner"] in excluded_owners:
                reason = "owner-excluded-by-constraint"
            if reason is None:
                return routing_decision(
                    "continuation", "continue supplied discussion", "discussion", evidence,
                    "task-identity-matched", "Use the matching task revision within its recorded scope.",
                    owner=current["owner"], revision=current["revision"],
                    subject=current.get("subject", current["scope"]), constraints=constraints,
                )
    return routing_decision(
        "continuation", "block dependent continuation", "blocked", evidence, reason,
        "Identify the current task and matching scope before using earlier work.", constraints=constraints,
    )


def classify_prompt(prompt, context=None):
    """Classify a literal request. This function grants no operation authority."""
    clauses, constraints, original = active_clauses(prompt)
    excluded_owners = set()

    def decision(intent, operation, mode, evidence, reason, next_action, **fields):
        if fields.get("owner") in excluded_owners:
            fields.update(owner=None, readers=(), skills=())
            mode = "clarify"
            reason = "owner-excluded-by-constraint"
            next_action = "Which permitted engineer should own this operation?"
        return routing_decision(intent, operation, mode, evidence, reason, next_action,
                                constraints=constraints, **fields)

    if not clauses:
        # A negated instruction preserves the current task; it does not select
        # a new operation or change the task's authorization.
        return None

    stop_clauses = []
    retained_clauses = []
    for part in clauses:
        coordinated = re.search(r"\s+and\s+(?=(?:stop|halt|pause)\s+.+$)", part, re.I)
        if coordinated:
            retained_clauses.append(part[:coordinated.start()].strip())
            target = part[coordinated.end():].strip()
            directive = STOP_REQUEST.fullmatch(target)
            if directive and re.fullmatch(r"all (?:work|tasks|operations)", directive["target"].strip(" .!?"), re.I):
                return decision("stop", "stop all work", "stop", "none", "explicit-global-stop",
                                "Stop all work immediately.", subject="all work")
            stop_clauses.append(target)
            continue
        match = STOP_REQUEST.fullmatch(part)
        if match:
            target = match["target"].strip(" .!?")
            continuation = re.search(
                r"\s+and\s+(?=(?:continue|resume|carry on|fix|repair|review|check|audit|explain)\b)",
                target, re.I,
            )
            if continuation:
                retained_clauses.append(target[continuation.end():].strip())
                target = target[:continuation.start()].strip()
            if re.fullmatch(r"all (?:work|tasks|operations)", target, re.I):
                return decision("stop", "stop all work", "stop", "none", "explicit-global-stop",
                                "Stop all work immediately.", subject="all work")
            stop_clauses.append(f"Stop {target}")
        elif re.fullmatch(r"(?:please\s+)?(?:stop|halt|pause)[.!?]*", part, re.I):
            # Resolve a bare directive only from a named task in this prompt.
            target = next((re.sub(r"^(?:please\s+)?do not continue\s+", "", item, flags=re.I).strip(" .!?")
                           for item in constraints
                           if re.match(r"^(?:please\s+)?do not continue\s+.+", item, re.I)), None)
            current = context.get("current_task") if isinstance(context, dict) else None
            if not target and isinstance(current, dict):
                target = current.get("scope") or current.get("subject")
            if isinstance(target, str) and target.strip():
                stop_clauses.append(f"Stop {target.strip()}")
            else:
                stop_clauses.append(part)
        else:
            retained_clauses.append(part)

    if stop_clauses and not retained_clauses:
        match = STOP_REQUEST.fullmatch(stop_clauses[0])
        target = match["target"].strip(" .!?") if match else ""
        if target:
            return decision("stop", "stop affected work", "stop", "none",
                            "explicit-stop-target", "Stop the named operation only.", subject=target)
        return decision("ambiguous", "clarify stop target", "clarify", "active task context",
                        "stop-target-unresolved", "Which active task or operation should stop?")

    if stop_clauses:
        constraints.extend(stop_clauses)
        clauses = retained_clauses
    if not clauses:
        return None

    active = ". ".join(clauses)
    start = re.sub(r",\s*please$", "", clauses[0], flags=re.I)
    if re.match(r"^(?:please\s+)?(?:correction|correct (?:the )?wording)\b", start, re.I):
        return decision("correction", "correct wording", "read-only", "previous answer", "wording-correction",
                        "Apply the wording correction to the previous answer.")
    if re.search(r"\b(?:report|show|give|check|what is|what's)\s+(?:me\s+)?(?:the\s+)?status\b", active, re.I):
        return decision("status", "read test status" if re.search(r"\btests?\b", active, re.I) else "read status",
                        "read-only", "status receipts", "status-request",
                        "Read existing status receipts. Do not rerun work.")
    if re.search(r"\b(?:which|what|list|show)\b[^.\n]*\b(?:skills|components)\b[^.\n]*\binstalled\b"
                 r"|\b(?:list|show)\b[^.\n]*\binstalled\b[^.\n]*\b(?:skills|components)\b", active, re.I):
        return decision("inventory", "list installed skills", "read-only", "installed inventory",
                        "installed-inventory-request", "Inspect installed component inventory only.")

    profiles = profile_names()
    for action in constraint_actions(constraints):
        match = ROLE_CONSTRAINT.fullmatch(action)
        if match and (excluded := profiles.get(profile_phrase(match["role"]))):
            excluded_owners.add(excluded)
    if RESUME_REQUEST.match(start):
        return continuation_decision(context, profiles, constraints, excluded_owners)

    load = LOAD_ORDER.fullmatch(start)
    bare = profiles.get(profile_phrase(start)) if len(clauses) == 1 else None
    load_owner = profiles.get(profile_phrase(load["role"])) if load else bare
    if load_owner and len(clauses) == 1:
        return decision("role-only", "wait", "wait", "none", "role-selected",
                        "Acknowledge this role and wait.", owner=load_owner)

    selection = ROLE_ORDER.fullmatch(start)
    explicit = load_owner
    subject = active
    original_subject = ". ".join(original)
    if load_owner:
        if re.search(r"\band\s+wait$", start, re.I):
            return decision("ambiguous", "clarify requested action", "clarify", "none", "wait-conflicts-with-action",
                            "Should the selected role wait or address the following request?", owner=load_owner)
        subject = ". ".join(clauses[1:])
        original_subject = ". ".join(original[1:])
    elif selection:
        roles = re.split(r"\s+or\s+|\s+and\s+|\s*,\s*", selection["roles"], flags=re.I)
        requested = [profiles.get(profile_phrase(re.sub(r"^either\s+", "", part, flags=re.I))) for part in roles]
        if len(roles) > 1 and any(requested):
            return decision("ambiguous", "clarify review owner", "clarify", "none", "multiple-requested-owners",
                            "Which engineer should own the review?")
        explicit = requested[0]
        if explicit:
            subject = ". ".join((selection["subject"], *clauses[1:]))
            raw_selection = ROLE_ORDER.fullmatch(original[0])
            if raw_selection:
                original_subject = ". ".join((raw_selection["subject"], *original[1:]))

    archive = ARCHIVE_REQUEST.search(active) and re.search(r"\b(?:find|search|check|look up|query|retrieve)\b", active, re.I)
    step = re.search(STEP_FORMAT, subject, re.I)
    load_case = re.search(r"\b(?:structural\s+load|load\s+case)\b", subject, re.I)
    clearance = re.search(r"\bbearing\s+clearance\b", subject, re.I)
    if load_case:
        inferred = "structural-engineer"
    elif clearance:
        inferred = "mechanical-engineer"
    else:
        inferred = discipline(subject)
        if inferred == "independent-technical-reviewer" and not explicit:
            inferred = None
    owner = explicit or inferred
    current = context.get("current_task") if isinstance(context, dict) else None
    context_owner = current.get("owner") if isinstance(current, dict) else None
    if re.match(r"^(?:please\s+)?(?:fix|repair)\b", subject, re.I):
        owner = context_owner if context_owner in profiles.values() else None
        return decision("execution", "request implementation execution", "authority-check",
                        "trusted authorization and responsible engineer", "free-text-implementation-request",
                        "Identify the responsible engineer and check trusted authorization before implementation.",
                        owner=owner, subject=subject)
    readers = ("cad-expert",) if load_case and re.search(r"\bIFC\b", subject, re.I) else ()
    required = ()
    if clearance and re.search(r"\bdrawing\b", subject, re.I):
        readers = ("drawing",)
        required = ("feature-tolerances",)

    if re.match(r"^(?:please\s+)?execute\b", start, re.I) and owner:
        return decision("execution", "classify execution request", "authority-check", "trusted authorization",
                        "free-text-execution", "Check existing trusted authorization before any execution.",
                        owner=owner, subject=subject)
    if re.match(r"^(?:please\s+)?plan\b", start, re.I) and owner:
        return decision("plan", "prepare engineering plan", "planning", "planning inputs",
                        "plan-request", "Prepare a proposal without execution.", owner=owner, subject=subject)
    if archive:
        archive_owner = owner if explicit or re.search(r"\bdesign\b", subject, re.I) else None
        return decision("retrieval", "search project archive", "local-retrieval", "project archive",
                        "archive-search-request", "Use Knowledge Search for read-only local archive retrieval.",
                        owner=archive_owner, subject=subject, skills=("knowledge-search",))
    if not owner:
        return None

    audit_request = AUDIT_REQUEST.match(subject)
    audit = audit_request or load_case or clearance or step
    if not audit and not explicit and not re.search(
        r"^(?:please\s+)?(?:explain|discuss|revise|update|design|develop)\b"
        r"|^(?:tractor|product|machine|mechanical|electrical|structural|architectural|software)\s+(?:design|architecture)$",
        subject, re.I
    ):
        return None

    supplied = SUPPLIED_ONLY.search(subject) and not re.search(r"\b(?:attached|drawing|IFC)\b", subject, re.I)
    checklist = LOCAL_PROCEDURE.search(subject)
    mode = "local-retrieval" if checklist or (audit and not supplied) else "discussion"
    evidence = "supplied content" if supplied else "review scope" if audit else "supplied context"
    operation = "review engineering input" if audit else "discuss engineering input"
    next_action = "Use the supplied content only." if supplied else "Choose evidence that applies to the review scope."
    reason = "explicit-review-owner" if explicit else "engineering-operation"
    if load_case:
        operation, evidence = "check load case", "IFC geometry and load evidence" if readers else "load evidence"
        next_action = "Use the CAD reader for IFC geometry and obtain separate load evidence." if readers else "Obtain load evidence."
    elif clearance:
        operation, evidence = "compare bearing clearance", "drawing and feature-specific limit" if readers else "feature-specific limit"
        next_action = "Apply Feature Tolerances to the feature and preserve the applicable limit."
    elif step:
        operation, evidence = "inspect STEP", "STEP file"
        next_action = "Use the STEP file as the geometry input."
    elif checklist:
        operation, evidence = "audit against checklist", "pinned checklist"
        next_action = "At the evidence consumer, require the exact checklist revision, source edition and locator."
    elif explicit and re.search(r"\bprofile\b", original_subject, re.I):
        operation = "review profile"
        evidence = re.sub(r"^(?:review|audit|check)\s+(?:the\s+)?", "", original_subject, flags=re.I).rstrip(".")
        next_action = "Preserve the named profile as the review subject."
    elif audit and re.search(r"\barchitecture\b", subject, re.I):
        operation = "review architecture"
    raw_audit_request = AUDIT_REQUEST.match(original_subject) if explicit and audit_request else None
    review_subject = original_subject[raw_audit_request.end():].strip() if raw_audit_request else original_subject
    return decision("audit" if audit else "discussion", operation, mode, evidence, reason, next_action,
                    owner=owner, readers=readers, skills=required, subject=review_subject)


MAX_HOOK_BYTES = 4096
MAX_HOOK_REFERENCES = 8


def route_obligations(selected):
    obligations = ["apply-project-instructions", "preserve-trusted-authorization"]
    if selected["mode"] == "wait":
        obligations.append("acknowledge-role-and-wait")
    elif selected["mode"] in {"discussion", "local-retrieval"}:
        obligations.extend(("verify-required-context", "apply-engineering-drafting"))
        if selected["evidence_obligation"] != "none":
            obligations.append("satisfy-evidence-obligation")
        if selected["mode"] == "local-retrieval":
            obligations.append("use-permitted-local-evidence")
        if selected["owner_profile"] == "software-engineer":
            obligations.extend(("load-engineering-discussion", "load-knowledge-search-for-methods"))
    return obligations


def compact_route(selected, *, store=None, state=None):
    m = package.manifest()
    role, mode = selected["owner_profile"], selected["mode"]
    skills = package.route_skill_ids(m, role, mode, selected["skills"])
    if store is not None:
        state = store.snapshot() if state is None else state
        effective = resolve(store, state)
        require(effective["harness"] and "local" in effective["locations"], "local harness unavailable")
        components.require_skills(store, state, *skills)
    references = package.compact_references(
        m, role, mode, skills, operation=selected["operation"], subject=selected["subject"],
    )
    payload = dict(selected, detail="compact", package_version=m["version"],
                   obligation_ids=route_obligations(selected),
                   skills=[] if mode == "wait" else list(skills), skill_references=references)
    return dict(payload, digest=digest(payload))


def route_section(store, m, skill, section, sha):
    state = store.snapshot()
    effective = resolve(store, state)
    require(effective["harness"] and "local" in effective["locations"], "local harness unavailable")
    entry = next((row for row in m["components"] if row["id"] == skill), None)
    require(entry is not None and entry["kind"] in {"skill", "profile"}, "unknown route component")
    permissions = (components.ROUTER, skill) if entry["kind"] == "skill" else (components.ROUTER,)
    components.require_skills(store, state, *permissions)
    return package.resolve_section(m, skill, section, sha)


def hook_context(text):
    return dict(hookSpecificOutput=dict(hookEventName="UserPromptSubmit", additionalContext=text))


def hook_size(response):
    # Match the launcher JSON serialization, including the final newline.
    return len(json.dumps(response, ensure_ascii=False, allow_nan=False).encode("utf-8")) + 1


def hook_fallback(selected, reason, *, permitted):
    mode, owner = selected["mode"], selected["owner_profile"]
    if permitted and owner and mode in package.ROUTE_MODES:
        fallback = f"eng_sk route {owner} --mode {mode} --detail full"
        if owner == "software-engineer" and mode in {"discussion", "local-retrieval"}:
            include = "Engineering Discussion" if mode == "local-retrieval" else "Knowledge Search"
            fallback += f". Apply {include} under the current policy."
    elif permitted and mode == "local-retrieval":
        fallback = "Use Knowledge Search for permitted local evidence retrieval."
    else:
        fallback = "Resolve the blocked requirement before routing the affected request."
    obligations = route_obligations(selected)
    route = dict(mode="blocked", requested_mode=mode, owner_profile=owner,
                 intent=selected["intent"], operation=selected["operation"],
                 reason=reason, obligation_ids=obligations, fallback=fallback)
    return dict(decision="block", reason=encode({
        "status": "BLOCKED", "reason": reason, "route": route,
    }).decode())


def prompt_recall_scope(store, state, selected, context):
    scope = recall_scope({"object": selected["subject"]}, purpose=selected["operation"])
    current = context.get("current_task") if isinstance(context, dict) else None
    if not isinstance(current, dict) or type(current.get("request_id")) is not str:
        return scope, None
    job = state["jobs"].get(current["request_id"])
    if (not job or job.get("session") != store.session or job.get("project") != store.key
            or current.get("project") != store.key or current.get("receipt_digest") != digest(job)):
        return scope, None
    recorded = job_recall_scope(job)
    if recorded["object"] != scope["object"]:
        return scope, None
    if selected["intent"] != "continuation" and recorded["purpose"] != scope["purpose"]:
        return scope, None
    return recorded, job.get("request")


def refresh_route_digest(route):
    if "digest" in route:
        route["digest"] = digest({key: value for key, value in route.items() if key != "digest"})


_UNCLASSIFIED = object()


def prompt_route(store, prompt, context=None, *, state=None, _selection=_UNCLASSIFIED):
    """Public prompt route; the hook may pass its fresh classifier result internally."""
    selected = classify_prompt(prompt, context) if _selection is _UNCLASSIFIED else _selection
    return render_prompt_route(store, selected, context, state=state)


def render_prompt_route(store, selected, context=None, *, state=None):
    """Render a route from a trusted local selection and one current snapshot."""
    if selected is None:
        return {}
    state = store.snapshot() if state is None else state
    if not resolve(store, state)["harness"]:
        return {}
    role = selected["owner_profile"]
    mode = selected["mode"]
    if mode == "local-retrieval" and any(
        RETRIEVAL_CONSTRAINT.match(action) for action in constraint_actions(selected["constraints"])
    ):
        mode = "blocked"
        selected.update(mode=mode, reason="retrieval-conflicts-with-constraint",
                        next_action="Identify an evidence source allowed by the stated constraint.")
    try:
        if mode in package.ROUTE_MODES:
            selected = compact_route(selected, store=store, state=state)
        else:
            components.require_skills(store, state, components.ROUTER, *selected["skills"])
            selected["obligation_ids"] = route_obligations(selected)
    except package.RouteSourceError:
        return hook_fallback(selected, "compact-source-unverified", permitted=False)
    except package.RouteSectionError:
        return hook_fallback(selected, "compact-index-unavailable", permitted=True)
    except (ValueError, KeyError) as error:
        selected.update(mode="blocked", reason="required-component-unavailable",
                        next_action="Restore the required component before resuming the affected operation.")
        response = dict(decision="block", reason=encode({
            "status": "BLOCKED", "reason": str(error), "route": selected,
        }).decode())
        return response if hook_size(response) <= MAX_HOOK_BYTES else hook_fallback(
            selected, "compact-byte-limit", permitted=False,
        )
    if mode == "blocked":
        response = dict(decision="block", reason=encode({
            "status": "BLOCKED", "reason": selected["reason"], "route": selected,
        }).decode())
        return response if hook_size(response) <= MAX_HOOK_BYTES else hook_fallback(
            selected, "compact-byte-limit", permitted=False,
        )
    if len(selected.get("skill_references", ())) > MAX_HOOK_REFERENCES:
        return hook_fallback(selected, "compact-reference-limit", permitted=True)
    if mode in {"discussion", "local-retrieval"} and selected.get("subject"):
        scope, current_request = prompt_recall_scope(store, state, selected, context)
        projection = recall_projection(store, state, scope, current_request=current_request)
        kinds = ("case-memory", "decision", "failure", "knowledge", "decision-route", "stage-result", "working-state")
        references = [{key: row[key] for key in ("reference", "eligibility", "reason")}
                      for kind in kinds for row in projection["references"] if row["reference"]["kind"] == kind]
        for candidate in references:
            selected.setdefault("recall", []).append(candidate)
            refresh_route_digest(selected)
            extra = "Routing decision: " + encode(selected).decode()
            if hook_size(hook_context(extra)) > MAX_HOOK_BYTES:
                selected["recall"].pop()
                if not selected["recall"]:
                    selected.pop("recall")
                refresh_route_digest(selected)
                break
    response = hook_context("Routing decision: " + encode(selected).decode())
    return response if hook_size(response) <= MAX_HOOK_BYTES else hook_fallback(
        selected, "compact-byte-limit", permitted=mode in package.ROUTE_MODES,
    )


def target(store, name):
    path = store.project / registry.relative(name)
    require(
        path.suffix == ".json" and path.resolve() == path and path.parent.is_dir(),
        "choose a direct project JSON output path",
    )
    return path


def output_state(store, request):
    path = target(store, request["output_path"])
    return path, digest(path.read_bytes()) if path.exists() else None


def output_authority(store, request, authority, *, dispatch=False):
    registered = (authority or {}).get("write")
    if registered is not None:
        require(registered["path"] == request.get("output_path")
                and registered.get("previous_digest") == request.get("previous_digest"),
                "prepared write differs from the authorized target or previous digest")
    if "output_path" in request:
        require(not dispatch or authority is None or registered is not None,
                "governed write requires an explicit authorization for the output path")
        return target(store, request["output_path"])
    return None


def execution_key(job, snapshot):
    """Match the operation and its current inputs, evidence and comparison contract."""
    ref = job.get("stage_ref", {})
    assignment = {key: ref[key] for key in STAGE_FIELDS if key in ref}
    return digest([
        job["project"], job["actor"], job["session"], job["operation"], job_recall_scope(job),
        job["input_digest"], job["evidence_digest"], job["revision"], snapshot["host"],
        job["policy_revision"], job["request"].get("conditions", {}), assignment,
        job.get("stage_context", {}).get("scope"),
    ])


def check_identity(store, job):
    require(job.get("actor") == store.actor and job.get("project") == store.key
            and job.get("session") == store.session, "different project, operator or session")
    request = job["request"]
    require(job["request_id"] == request["request_id"]
            and job["fingerprint"] == digest([store.key, store.session, job["operation"], request])
            and job.get("stage_ref") == request.get("stage_ref"),
            "prepared request identity or authorized write changed")


def verify_result(store, job):
    request = job["request"]
    if "output_path" in request:
        _, current = output_state(store, request)
    else:
        current = digest(job["result"]) if "result" in job else None
    require(current is not None and current == job.get("output_digest"),
            "verified result artifact missing or digest changed")


def rejected_result(job, state=None):
    output = job.get("result")
    finding = job.get("engineering_verdict")
    findings = [finding]
    result = output.get("result") if isinstance(output, dict) else None
    if isinstance(output, dict):
        findings.append(output.get("engineering_verdict"))
    if isinstance(result, dict):
        findings.append(result.get("engineering_verdict"))
        purposes = result.get("purposes")
        if (isinstance(output, dict) and output.get("operation") == "purpose"
                and isinstance(purposes, dict)
                and all(type(row) is dict and row.get("state") in {"PASS", "FAIL", "OPEN"}
                        for row in purposes.values())):
            findings.append(purpose_verdict(purposes))
    def rejected(value):
        if isinstance(value, str):
            return value in {"FAIL", "REJECT", "REJECTED"}
        if isinstance(value, dict):
            return any(isinstance(value.get(key), str) and value.get(key) in {"FAIL", "REJECT", "REJECTED"}
                       for key in ("state", "status", "decision", "verdict"))
        return False

    if any(rejected(value) for value in findings):
        return True
    # Explicit assumption records can reject an otherwise passing aggregate verdict.
    roots = [output, output.get("result") if isinstance(output, dict) else None]
    for root in roots:
        if not isinstance(root, dict):
            continue
        assumptions = root.get("assumptions", ())
        rows = assumptions.values() if isinstance(assumptions, dict) else assumptions
        if isinstance(rows, (list, tuple)) or isinstance(assumptions, dict):
            if any(isinstance(row, dict) and isinstance(row.get("state", row.get("status")), str)
                   and row.get("state", row.get("status")) in {"FAIL", "REJECT", "REJECTED"} for row in rows):
                return True
    ref = job.get("stage_ref")
    if state is not None and isinstance(ref, dict):
        if STAGE_FIELDS <= ref.keys() and "authorization_event_id" in ref:
            core = {key: ref[key] for key in STAGE_FIELDS}
            auth = state.get("decision_events", {}).get(ref["authorization_event_id"])
            if (auth and auth.get("record", {}).get("disposition") == "authorize"
                    and all(auth["record"].get(key) == value for key, value in core.items())):
                events = [event for event in state.get("decision_events", {}).values()
                          if all(event.get("record", {}).get(key) == value for key, value in core.items())]
                current_auth = max((event for event in events
                                    if event.get("record", {}).get("disposition") == "authorize"),
                                   key=lambda event: event.get("sequence", -1), default=None)
                if current_auth and current_auth.get("record", {}).get("event_id") == ref["authorization_event_id"]:
                    if any(event.get("sequence", -1) > auth.get("sequence", -1)
                           and event.get("record", {}).get("disposition") in {"object", "stop", "withdraw"}
                           for event in events):
                        return True
    return False


def reuse_candidate(store, state, job):
    if not job_recall_scope(job)["object"] or not all(job_recall_scope(job).values()):
        return None
    for prior in reversed(list(state["jobs"].values())):
        if prior.get("reuse") or prior.get("execution_key") != job["execution_key"]:
            continue
        if prior["request"].get("output_path") != job["request"].get("output_path"):
            continue
        if rejected_result(prior, state):
            continue
        try:
            check(store, state, prior)
            if prior["status"] == "VERIFIED":
                verify_result(store, prior)
            elif prior["status"] != "FAILED" or not prior.get("stable_failure"):
                continue
        except (KeyError, TypeError, OSError, ValueError):
            continue
        return prior
    return None


def reused_result(store, state, job):
    pointer = job["reuse"]
    original = state["jobs"].get(pointer["id"])
    require(original and digest(original) == pointer["digest"], "original reusable receipt changed")
    check(store, state, original)
    if original["status"] == "VERIFIED":
        verify_result(store, original)
    return dict(job, receipt=original)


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
    fields = {"comparison", "evidence_pin"}
    if record["disposition"] == "object" and fields & (record.keys() | matching.keys()):
        require(fields <= record.keys() and fields <= matching.keys()
                and all(record[key] and record[key] == matching[key] for key in fields),
                "review objection comparison or evidence pin differs")
        pin = matching["evidence_pin"]
        require(type(pin) is dict and pin.get("id")
                and (pin.get("revision") is not None or pin.get("sha256")),
                "review objection requires an exact evidence pin")
        if pin.get("path"):
            require(digest(project_file(store, pin["path"]).read_bytes()) == sha256(pin["sha256"]),
                    "review objection evidence changed")
    return dict(actor=reviewer["actor"], digest=digest(matching))


def observed_path_digest(store, path, observed):
    if path not in observed:
        try:
            observed[path] = digest(project_file(store, path).read_bytes())
        except (OSError, ValueError) as error:
            observed[path] = error
    if isinstance(observed[path], (OSError, ValueError)):
        raise observed[path]
    return observed[path]


def observed_stage_versions(store, control, state, observations):
    path = control.get("versions_path")
    if not path:
        return None, "version-record-unavailable"
    policy_key = digest(resolve(store, state)) if state is not None else None
    key = (store.project, store.session, policy_key, path)
    records = observations.setdefault("version_records", {})
    if key not in records:
        try:
            value = project_record(store, path)
            records[key] = (value, None if type(value) is dict else "version-record-unavailable")
        except (OSError, ValueError, KeyError, TypeError):
            records[key] = (None, "version-record-unreadable")
    return records[key]


def stage_evidence_for_job(route, job):
    """Return route evidence enriched only by this job's integrity-checked receipt."""
    evidence = job.get("evidence") if isinstance(job, dict) else None
    if not isinstance(evidence, dict) or job.get("evidence_receipt_digest") != digest(evidence):
        return route
    matching_digests = {}
    for requirement in evidence.get("required_evidence", ()):
        if not isinstance(requirement, dict):
            continue
        for provision in requirement.get("provisions", ()):
            if not isinstance(provision, dict):
                continue
            pin = provision.get("pin")
            content_sha256 = provision.get("content_sha256")
            if (not isinstance(pin, dict) or pin.get("kind") != "resource"
                    or not isinstance(content_sha256, str)
                    or not re.fullmatch(r"[a-f0-9]{64}", content_sha256)):
                continue
            key = tuple(pin.get(field) for field in (
                "kb", "kind", "id", "revision", "source_revision", "edition_id", "locator",
            ))
            matching_digests.setdefault(key, set()).add(content_sha256)
    pins = {key: dict(value) for key, value in route["evidence"].items()}
    for pin in pins.values():
        if pin.get("kind") != "resource" or pin.get("content_sha256") is not None:
            continue
        key = tuple(pin.get(field) for field in (
            "kb", "kind", "id", "revision", "source_revision", "edition_id", "locator",
        ))
        candidates = matching_digests.get(key, set())
        if len(candidates) == 1:
            pin["content_sha256"] = next(iter(candidates))
    return dict(route, evidence=pins)


def check_stage_inputs(store, control, route, stage, *, state=None, observations=None, current_job=None):
    observations = {} if observations is None else observations
    if current_job is not None:
        route = stage_evidence_for_job(route, current_job)
    if "capability" in stage:
        from .capabilities import plan_reference

        plan_reference(stage["capability"], stage, route["evidence"], store=store, state=state)
    versions = route["route"].get("input_versions", {})
    # A route-wide dependency applies to every stage unless a stage owns that dependency.
    assigned = {
        key for row in route["route"]["stages"] for key in row.get("input_versions", {})
    }
    pins = {k: v for k, v in versions.items() if k not in assigned}
    pins.update(stage.get("input_versions", {}))
    if pins:
        current, failure = observed_stage_versions(store, control, state, observations)
        if failure:
            message = "stage input revision record unreadable" if failure == "version-record-unreadable" else "current input revision record unavailable"
            raise ValueError(f"{message}: {control.get('versions_path') or 'versions_path'}")
        for key, expected in pins.items():
            require(key in current, f"stage input version key missing: {key} (expected {expected})")
            require(current[key] == expected,
                    f"stage input revision changed: {key} expected {expected}, observed {current[key]}")
    observed_paths = observations.setdefault("paths", {})
    required = set(stage.get("required_observations", []))
    shared = set(route["route"].get("source_refs", [])) - set(route["stage_sources"])
    evidence_pins = route["evidence"]
    for ident in required | shared:
        pin = route["evidence"][ident]
        if pin.get("path"):
            path = pin["path"]
            require(pin.get("sha256") is not None,
                    f"prior evidence digest unavailable for {ident}: {path}")
            try:
                observed = observed_path_digest(store, path, observed_paths)
            except (OSError, ValueError) as error:
                raise ValueError(f"stage evidence unreadable: {path} for {ident}") from error
            if observed != sha256(pin["sha256"]):
                require(False, f"evidence changed: {ident}")
    # Stored impact pins may identify changed local roots owned by another stage.
    # Inspect only those explicit roots, then block only recorded dependents.
    impact_roots = [pin for pin in evidence_pins.values()
                    if isinstance(pin.get("impact"), dict) and pin.get("path") and pin.get("sha256")]
    impacts = [pin["impact"] for pin in evidence_pins.values()
               if isinstance(pin.get("impact"), dict)]
    from .planning import affected_stages

    for pin in impact_roots:
        potential = affected_stages(route["route"], evidence_pins, [pin], impacts)
        if not any(row["stage"] == stage["id"] for row in potential):
            continue
        try:
            observed = observed_path_digest(store, pin["path"], observed_paths)
        except (OSError, ValueError) as error:
            raise ValueError(f"stage evidence unreadable: {pin['path']} for {stage['id']}") from error
        require(observed == sha256(pin["sha256"]),
                f"stage affected by changed evidence: {stage['id']}")
    roots = {
        (pin["kb"], pin["kind"], pin["id"], pin["revision"], str(pin["source_revision"])): pin
        for pin in evidence_pins.values()
        if pin.get("kind") == "resource" and pin.get("kb") and pin.get("id")
        and type(pin.get("revision")) is int and pin["revision"] > 0
        and isinstance(pin.get("source_revision"), (str, int))
    }
    if roots:
        traversal_key = (store.project, store.session, digest(resolve(store, state)) if state is not None else None,
                         route["route"].get("id"), route["route"].get("revision"),
                         tuple(sorted((key, digest(pin)) for key, pin in roots.items())))
        traversals = observations.setdefault("impacts", {})
        if traversal_key not in traversals:
            traversals[traversal_key] = stage_kb_impacts(store, roots, state=state)
        changes, discovered = traversals[traversal_key]
        potential = affected_stages(route["route"], evidence_pins, changes, [*impacts, *discovered])
        affected = next((row for row in potential if row["stage"] == stage["id"]), None)
        if affected:
            reason = "knowledge dependency impact coverage incomplete" if affected["status"] == "UNKNOWN" \
                else "stage affected by changed knowledge evidence"
            require(False, f"{reason}: {stage['id']}")


def check_stage(
    store, state, control, route, stage, scope, *, prerequisite=False, checked=None, observations=None, current_job=None
):
    if checked is None:
        checked = {}
    if observations is None:
        observations = {}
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
    check_stage_inputs(store, control, route, stage, state=state, observations=observations,
                       current_job=current_job)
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
                observations=observations,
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
    store, state, policy, operation, request_id, input_digest, ref, *, mode, observations=None, current_job=None
):
    if observations is None:
        observations = {}
    control = policy.get("stage_control")
    configured = (control or {}).get("governed_operations", {}).get(operation)
    if ref is None and configured is None:
        return None
    control = stage_operator(store, policy)
    components.require_skills(store, state, components.ROUTER)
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
        and auth.get("actor") == store.actor
        and auth.get("session") == store.session
        and auth.get("authority") == control["journal"]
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
    dependencies = check_stage(store, state, control, route, stage, authority["scope"],
                               observations=observations, current_job=current_job)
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
            require(previous.get("actor") == store.actor and previous.get("session") == store.session,
                    "different decision operator or session")
            return previous
        require(record["project"] == control["project"], "different project")
        attestation = None
        dependency_pins = None
        if disposition == "choose":
            request = project_record(store, record["case"])
            require(request["project"] == control["project"], "different project case")
            proposal = plan(request, store=store, state=state)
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
                check_stage_inputs(store, control, route, stage, state=state)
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
                if "write" in record:
                    write = record["write"]
                    require(mode == "local" and type(write) is dict and "path" in write
                            and not write.keys() - {"path", "previous_digest", "output_digest"},
                            "invalid authorized local write")
                    target(store, write["path"])
                    for name in ("previous_digest", "output_digest"):
                        if write.get(name) is not None:
                            sha256(write[name])
                if "write" in stage:
                    require(record.get("write") == stage["write"], "authorization differs from the planned write")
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
            session=store.session,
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
            "PENDING",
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
        except (ValueError, KeyError, TypeError, OSError) as exc:
            row["cancel_requested"] = True
            if row["status"] == "PENDING":
                row["guard"] = dict(status="BLOCKED", reason=str(exc))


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


def verify_bytes(store, data):
    require(type(data) is dict and data.keys() == {"path", "sha256"}, "expected path and SHA-256")
    expected = sha256(data["sha256"])
    try:
        actual = digest(project_file(store, data["path"]).read_bytes())
    except (OSError, ValueError):
        return dict(status="UNKNOWN", kind="byte-verification", path=data["path"],
                    expected_digest=expected, actual_digest=None)
    return dict(status="PASS" if actual == expected else "FAIL", kind="byte-verification",
                path=data["path"], expected_digest=expected, actual_digest=actual)


def comparison_assessment(store, data):
    from .planning import COMPARISON_FIELDS, comparison_identity
    import math

    def identity_gaps(record):
        missing = [key for key in COMPARISON_FIELDS if key not in record]
        malformed = [
            key for key in COMPARISON_FIELDS
            if key in record and not (
                isinstance(record[key], str) and record[key].strip() and record[key].isprintable()
            )
        ]
        return missing, malformed

    def identity_actual(missing, malformed):
        return {"missing": missing, "malformed": malformed}

    measurement = data["measurement"]
    if type(measurement) is not dict:
        return dict(status="UNAVAILABLE", delta=None, units=None, limit="UNDEFINED", limit_diagnostic=dict(
            failure_code="measurement-identity-incomplete", operation="compare-measurement",
            failed_step="measurement-identity", affected_input="measurement",
            expected=list(COMPARISON_FIELDS), actual="measurement record is not an object"))
    missing, malformed = identity_gaps(measurement)
    if missing or malformed:
        return dict(status="UNAVAILABLE", delta=None, units=None,
                    limit="UNDEFINED", limit_diagnostic=dict(
                        failure_code="measurement-identity-incomplete", operation="compare-measurement",
                        failed_step="measurement-identity", affected_input="measurement",
                        expected=list(COMPARISON_FIELDS),
                        actual=identity_actual(missing, malformed)))
    identity = comparison_identity(measurement)
    value = measurement.get("delta")
    try:
        valid_delta = type(value) in (float, int) and math.isfinite(float(value))
    except (OverflowError, TypeError, ValueError):
        valid_delta = False
    if not valid_delta:
        return dict(status="UNAVAILABLE", delta=None, units=identity["units"], limit="UNDEFINED",
                    comparison=identity, limit_diagnostic=dict(
                        failure_code="invalid-measurement-delta", operation="compare-measurement",
                        failed_step="validate-delta", affected_input="measurement.delta",
                        expected="finite numeric delta", actual="missing or malformed delta"))
    result = dict(status="OBSERVED", delta=value, units=identity["units"], limit="UNDEFINED",
                  comparison=identity)
    pin = data.get("limit_reference")
    if pin is None:
        return result

    def unavailable(code, step, field, expected, actual):
        return dict(result, limit_diagnostic=dict(
            failure_code=code, operation="compare-measurement", failed_step=step,
            affected_input=field, expected=expected, actual=actual,
        ))

    if type(pin) is not dict:
        return unavailable("invalid-limit-reference", "validate-reference", "limit_reference",
                           "record id, project path and SHA-256", "reference is not an object")
    missing = [key for key in ("id", "path", "sha256") if key not in pin]
    if missing:
        return unavailable("incomplete-limit-reference", "validate-reference", "limit_reference",
                           "id, path and SHA-256", "missing " + ", ".join(missing))
    try:
        path = project_file(store, pin["path"])
    except (KeyError, OSError, TypeError, ValueError):
        return unavailable("limit-record-unavailable", "read-limit-record", "limit_reference.path",
                           "readable project record", "record missing or path rejected")
    try:
        record = project_record(store, str(path.relative_to(store.project)))
    except (KeyError, OSError, TypeError, ValueError):
        return unavailable("limit-record-unreadable", "read-limit-record", "limit_reference.path",
                           "readable project record", "record could not be decoded or verified")
    try:
        expected_digest = sha256(pin["sha256"])
    except (TypeError, ValueError):
        return unavailable("invalid-limit-digest", "verify-limit-record", "limit_reference.sha256",
                           "64-character SHA-256", "invalid digest")
    if type(record) is not dict:
        return unavailable("limit-record-malformed", "read-limit-record", "limit_reference.path",
                           "JSON object limit record", "record is not an object")
    if digest(record) != expected_digest:
        return unavailable("limit-record-digest-mismatch", "verify-limit-record", "limit_reference.sha256",
                           expected_digest, digest(record))
    if record.get("id") != pin["id"]:
        return unavailable("limit-record-identity-mismatch", "verify-limit-record", "limit_reference.id",
                           pin["id"], record.get("id", "missing"))
    missing, malformed = identity_gaps(record)
    if missing or malformed:
        return unavailable("limit-identity-incomplete", "compare-limit-scope", "limit_reference",
                           list(COMPARISON_FIELDS), identity_actual(missing, malformed))
    record_identity = comparison_identity(record)
    if record_identity != identity:
        fields = [key for key in identity if record_identity.get(key) != identity.get(key)]
        return unavailable("incompatible-limit-scope", "compare-limit-scope", "limit_reference",
                           identity, {key: record_identity.get(key) for key in fields})
    if record.get("disposition") != "approved":
        source = record.get("source")
        if type(source) is not dict or not all(key in source for key in ("path", "sha256", "locator")):
            return unavailable("unverified-limit-source", "verify-limit-source", "limit_reference.source",
                               "pinned source record", "source pin missing")
        try:
            original = project_record(store, source["path"])
            if type(original) is not dict:
                return unavailable("unverified-limit-source", "verify-limit-source", "limit_reference.source",
                                   "JSON object with matching identity and limit", "source record is not an object")
            source_missing, source_malformed = identity_gaps(original)
            if source_missing or source_malformed:
                return unavailable("limit-source-identity-incomplete", "verify-limit-source",
                                   "limit_reference.source", list(COMPARISON_FIELDS),
                                   identity_actual(source_missing, source_malformed))
            valid_source = (digest(original) == sha256(source["sha256"])
                            and original.get("locator") == text(source["locator"])
                            and comparison_identity(original) == identity
                            and original.get("limit") == record.get("limit"))
        except (AttributeError, KeyError, OSError, TypeError, ValueError):
            valid_source = False
        if not valid_source:
            return unavailable("unverified-limit-source", "verify-limit-source", "limit_reference.source",
                               "matching pinned source and limit", "source verification failed")
    limit = record.get("limit")
    if type(limit) not in (float, int) or not 0 <= limit < float("inf"):
        return unavailable("invalid-numerical-limit", "validate-limit", "limit_reference.limit",
                           "finite nonnegative limit in matching units", "invalid or missing numerical limit")
    return dict(result, limit=limit, assessment="PASS" if abs(value) <= limit else "FAIL",
                limit_reference=recall_metadata(pin, ("id", "path", "sha256")))


def verified_prepare_job(store, state, ident, fingerprint):
    """Return only this request's current verified receipt for preparation checks."""
    job = state["jobs"].get(ident)
    if not job or job.get("status") != "VERIFIED" or job.get("fingerprint") != fingerprint:
        return None
    check_identity(store, job)
    return job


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
            "recheck",
            "questions",
        },
        "unexpected operation input",
    )
    ident = text(request["request_id"])
    data = request["input"]
    require(isinstance(data, dict), "expected object input")
    if op in {"verify-bytes", "compare-measurement"}:
        require(set(request) == {"input", "request_id"}, "read-only operation accepts only request ID and input")
        state = store.snapshot()
        require(resolve(store, state)["harness"], "harness off")
        components.require_skills(store, state, components.ROUTER)
        observed = verify_bytes(store, data) if op == "verify-bytes" else comparison_assessment(store, data)
        return dict(observed, request_id=ident, operation=op)
    with store.transaction() as state:
        policy = resolve(store, state)
        retry_receipt = None
        require(policy["harness"], "harness off")
        fingerprint = digest([store.key, store.session, op, request])
        if ident in state["jobs"]:
            require(state["jobs"][ident]["fingerprint"] == fingerprint, "request ID conflict")
        current_job = verified_prepare_job(store, state, ident, fingerprint)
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
            current_job=current_job,
        )
        output_authority(store, request, authority)
        if "recheck" in request:
            recheck = request["recheck"]
            require(type(recheck) is dict and set(recheck) == {"reason", "previous_request_id"},
                    "authorized recheck requires a reason and previous request ID")
            text(recheck["reason"])
            prior = state["jobs"].get(text(recheck["previous_request_id"]))
            require(prior and prior.get("operation") == op and prior.get("status") in {"FAILED", "VERIFIED"},
                    "recheck requires a completed receipt for the operation")
            check_identity(store, prior)
        scope = job_recall_scope(dict(request=request, operation=op, input_digest=digest(data),
                                      stage_ref=request.get("stage_ref", {})))
        recall = (recall_projection(store, state, scope, excluded=ident, current_request=request)
                  if scope["object"] else dict(references=[], diagnostics=[]))
        if ident in state["jobs"]:
            previous = state["jobs"][ident]
            require(previous["fingerprint"] == fingerprint, "request ID conflict")
            if previous["status"] == "BLOCKED":
                retry_receipt = previous
            if previous["status"] != "BLOCKED":
                if previous.get("reuse") or previous.get("stable_failure") or (
                    previous["status"] == "VERIFIED" and previous.get("runner", "local") == "local"
                ):
                    snapshot = check(store, state, previous)
                    revalidate(previous, snapshot["contract"], project=store.project, store=store)
                    if previous.get("reuse"):
                        previous = reused_result(store, state, previous)
                    elif previous["status"] == "VERIFIED":
                        verify_result(store, previous)
                return prepare_recall_reply(previous, recall)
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
            prepared_at=time.time(),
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
            if authority:
                job.update(stage_readiness="READY",
                           next="run this operation under its recorded stage authorization")
            state["jobs"][ident] = job
            return prepare_recall_reply(job, recall)
        revision = state["active"].get(op)
        if (revision is None and op in {"status", "inventory"}
                and (data or request.get("conditions") or "output_path" in request
                     or "stage_ref" in request)):
            job["gap"] = (
                f"{op} is a registered read-only entry point and accepts no operation input, "
                "conditions, output path, or stage reference"
            )
            state["jobs"][ident] = job
            return prepare_recall_reply(job, recall)
        if (revision is None and runner == "local" and op in {"status", "inventory"}
                and not data and not request.get("conditions")
                and "output_path" not in request and "stage_ref" not in request):
            from .capabilities import resolve as resolve_capability

            capability = resolve_capability(
                store, op, input_data=data, conditions={}, input_types=("project-state",), state=state,
            )
            selected = capability.get("selected")
            if capability.get("status") == "PASS" and selected and selected.get("kind") == "existing-function":
                return dict(status="AVAILABLE", operation=op, capability=selected,
                            next="Use the registered read-only entry point: " + selected["entry_point"])
            job["gap"] = f"no eligible registered read-only entry point for {op}"
            state["jobs"][ident] = job
            return prepare_recall_reply(job, recall)
        if revision is None:
            contract = dict(
                operation=op, role=discipline(op) or "independent-technical-reviewer",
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
            contract = search_contract(op, data, contract)
            job["next"] = "resolve catalogue access and retry this request"
        else:
            _, snapshot = registry.snapshot_for(state, op, revision)
            contract = snapshot["contract"]
    job["revision"] = revision
    evidence_contract_digest = digest(contract)
    job["evidence_contract_digest"] = evidence_contract_digest
    retry_valid = False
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
            pins = [row for row in recall["references"] if row["reference"]["kind"] == "knowledge"
                    and row["eligibility"] == "ELIGIBLE"]
            prior_lookups = prior_lookup_receipts(
                store, state, op, request, revision, evidence_contract_digest,
            ) if contract.get("evidence_requirements") or op in REVIEW_EVIDENCE else {}
            retry_valid = bool(
                retry_receipt
                and retry_receipt.get("project") == store.key
                and retry_receipt.get("actor") == store.actor
                and retry_receipt.get("session") == store.session
                and retry_receipt.get("revision") == revision
                and retry_receipt.get("evidence_contract_digest") == evidence_contract_digest
                and retry_receipt.get("evidence_receipt_digest") == digest(retry_receipt.get("evidence"))
                and retry_receipt.get("fingerprint") == fingerprint
            )
            if retry_valid:
                pins.extend(list(prior_evidence(retry_receipt)))
                # Keep the last valid receipt available if inventory or another
                # evidence read fails before evidence() returns a replacement.
                job["evidence"] = retry_receipt.get("evidence", {})
                job["evidence_receipt_digest"] = digest(job["evidence"])
            job["evidence"] = evidence(
                dict(contract, prior_evidence=pins, prior_lookups=prior_lookups),
                data, project=store.project, store=store,
            )
            if retry_valid:
                old_rows = {
                    row["id"]: row for row in retry_receipt.get("evidence", {}).get("required_evidence", ())
                    if isinstance(row, dict) and isinstance(row.get("id"), str)
                }
                for row in job["evidence"].get("required_evidence", ()):
                    old = old_rows.get(row.get("id"))
                    if not old:
                        continue
                    history = list(old.get("history", ()))
                    snapshot = {key: old[key] for key in (
                        "status", "attempts", "rejected", "reason", "next_lookup",
                    ) if key in old}
                    snapshot["pins"] = [
                        {key: provision[key] for key in ("pin", "provision_pin", "content_sha256")
                         if key in provision}
                        for provision in old.get("provisions", ()) if isinstance(provision, dict)
                    ]
                    history.append(snapshot)
                    deduplicated = []
                    seen_history = set()
                    for entry in history:
                        marker = digest(entry)
                        if marker not in seen_history:
                            deduplicated.append(entry)
                            seen_history.add(marker)
                    row["history"] = deduplicated
            job["evidence_receipt_digest"] = digest(job["evidence"])
            require(not job["evidence"].get("catalog_gaps"),
                    job["evidence"]["catalog_gaps"][0] if job["evidence"].get("catalog_gaps")
                    else "catalogue evidence is incomplete")
        if revision is None:
            from .capabilities import resolve as resolve_capability

            input_types = capability_input_types(op, data)
            if input_types:
                capability_resolution = resolve_capability(
                    store, op, input_data=data, conditions=request.get("conditions", {}),
                    input_versions=data.get("input_versions", {}),
                    evidence=capability_evidence_pins(job["evidence"]), input_types=input_types,
                    owner=contract.get("role"), stage=job.get("stage_context"), state=state,
                )
                selected = capability_resolution.get("selected")
                if (capability_resolution.get("status") == "PASS" and selected
                        and selected.get("kind") == "existing-function"
                        and selected.get("access") == "read-only"):
                    return dict(status="AVAILABLE", operation=op, capability=selected,
                                capability_resolution=capability_resolution,
                                search=job["evidence"].get("search"),
                                next="Review the returned search results from the registered read-only entry point.")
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
        job["execution_key"] = execution_key(job, snapshot)
        job["status"] = "PENDING"
    except CATALOGUE_ERRORS as exc:
        job["gap"] = ("catalogue evidence read failed before replacement; prior receipt retained"
                      if retry_valid and job.get("evidence") else str(exc))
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
            current_job=verified_prepare_job(store, state, ident, fingerprint),
        )
        if job["status"] == "PENDING":
            route(contract["role"], "local-retrieval", store=store, state=state)
            components.require_reader(store, state, op, reviewed=bool(contract.get("cad_reader")))
            check(store, state, job, dispatch=False)
            reused = None if request.get("recheck") else reuse_candidate(store, state, job)
            if reused:
                check(store, state, job)
            if reused:
                job.update(status=reused["status"], reuse=dict(id=reused["request_id"], digest=digest(reused)))
            elif "output_path" in request:
                _, current = output_state(store, request)
                if current != request.get("previous_digest"):
                    job.update(status="BLOCKED", gap="stale output approval")
        if job["status"] == "PENDING" and authority:
            job.update(stage_readiness="READY",
                       next="run this operation under its recorded stage authorization")
        old = state["jobs"].get(ident)
        if old is not None:
            require(old["fingerprint"] == fingerprint, "request ID conflict")
            if old["status"] != "BLOCKED":
                return prepare_recall_reply(old, recall)
        state["jobs"][ident] = job
    reply = dict(job, receipt=reused) if job.get("reuse") else job
    return prepare_recall_reply(reply, recall)


def check(store, state, job, *, dispatch=True, observations=None):
    check_identity(store, job)
    policy = resolve(store, state)
    require(policy["harness"], "harness off")
    require(
        job["policy_revision"] == operation_policy(policy),
        "stale authorization",
    )
    require(job.get("runner", "local") == "local", "use the authorized external runner")
    authority = stage_eligibility(
        store,
        state,
        policy,
        job["operation"],
        job["request_id"],
        job["input_digest"],
        job.get("stage_ref"),
        mode="local",
        observations=observations,
        current_job=job,
    )
    require(not job.get("cancel_requested"), "job cancellation requested")
    active = state["active"].get(job["operation"])
    require(active, "no eligible procedure")
    require(job["revision"] == active, "active method revision changed")
    output_authority(store, job["request"], authority, dispatch=dispatch)
    _, snapshot = registry.snapshot_for(state, job["operation"], job["revision"])
    require(snapshot["host"] == registry.host(), "procedure execution host changed")
    require_local_stage(
        snapshot["contract"],
        policy,
        job["operation"],
        job.get("stage_ref"),
    )
    require(digest(job["request"]["input"]) == job["input_digest"], "input changed")
    components.require_reader(store, state, job["operation"], reviewed=bool(snapshot["contract"].get("cad_reader")))
    require(
        job["route"] == route(snapshot["contract"]["role"], "local-retrieval", store=store, state=state),
        "route changed",
    )
    if job.get("execution_key"):
        require(job["execution_key"] == execution_key(job, snapshot), "prepared comparison or evidence pins changed")
    return snapshot


def stage_next(store, state, job, *, observations=None):
    observations = {} if observations is None else observations
    ref = job.get("stage_ref")
    if not ref:
        return dict(status="ENDPOINT")
    try:
        policy = resolve(store, state)
        require(policy.get("harness") and "local" in policy.get("locations", ()),
                "local stage checks unavailable")
        components.require_skills(store, state, components.ROUTER)
        control = stage_operator(store, policy)
        route, stage = stage_for(state, control, identity(ref))
    except (KeyError, OSError, TypeError, ValueError) as error:
        return dict(status="BLOCKED", reason=str(error))
    successors = [row for row in route["route"]["stages"] if stage["id"] in row["prerequisites"]]
    if not successors:
        return dict(status="ENDPOINT", stop_point=stage.get("stop_condition", route["route"]["stop_condition"]))
    blocked = []
    for successor in successors:
        key = dict(identity(ref), stage_id=successor["id"])
        try:
            check_stage(store, state, control, route, successor, route["route"]["scope"],
                        observations=observations)
            events = stage_events(state, key)
            for event in reversed(events):
                record = event["record"]
                if not authorization_is_current(events, event):
                    continue
                if record["disposition"] == "authorize":
                    operation = record["operation"]
                    stage_eligibility(store, state, policy, operation, record["request_id"],
                                      record["input_digest"], dict(key, authorization_event_id=record["event_id"]),
                                      mode=control["governed_operations"][operation], observations=observations)
                    return dict(status="READY", stage=successor["id"], request_id=record["request_id"],
                                authorization=record["event_id"], scope=record["scope"],
                                blockers=blocked,
                                unchecked=[row["id"] for row in successors[successors.index(successor) + 1:]])
                if record["disposition"] == "ready" and not successor.get("operation"):
                    return dict(status="READY", stage=successor["id"], decision=record["event_id"],
                                scope=record["scope"], blockers=blocked,
                                unchecked=[row["id"] for row in successors[successors.index(successor) + 1:]])
            blocked.append(dict(stage=successor["id"], reason="current authorization required"))
        except (KeyError, OSError, TypeError, ValueError) as error:
            blocked.append(dict(stage=successor["id"], reason=str(error)))
    return dict(status="BLOCKED", blockers=blocked)


def stage_observed_impact(store, state, job, *, observations=None):
    from .planning import affected_stages

    observations = {} if observations is None else observations
    if not job.get("stage_ref"):
        return []
    ref = job["stage_ref"]
    record = state["decision_routes"].get(digest([ref["route_id"], ref["route_revision"]]))
    if not record:
        return [dict(stage=ref.get("stage_id"), status="UNKNOWN", reason="recorded route unavailable",
                     causes=[dict(route_id=ref.get("route_id"), route_revision=ref.get("route_revision"),
                                  unknown=True)], predecessors=[])]
    route, signed_evidence_pins = record["route"], record["evidence"]
    changes = []
    impacts = []
    versions_failure = None
    try:
        policy = resolve(store, state)
        require(policy.get("harness") and "local" in policy.get("locations", ()),
                "local harness unavailable; stage impact probes skipped")
        components.require_skills(store, state, components.ROUTER)
        control = stage_operator(store, policy)
        versions, versions_failure = observed_stage_versions(store, control, state, observations)
    except (KeyError, OSError, TypeError, ValueError):
        control, versions, versions_failure = {}, None, "stage-control-or-permission-unavailable"
        permission_failure = True
    else:
        permission_failure = False
    if permission_failure:
        for name, revision in route.get("input_versions", {}).items():
            changes.append(dict(input_name=name, input_revision=revision, unknown=True,
                                failure_code="stage-control-or-permission-unavailable",
                                failed_operation="resolve-stage-permissions",
                                reason="current stage permission unavailable"))
        for stage in route["stages"]:
            for name, revision in stage.get("input_versions", {}).items():
                changes.append(dict(input_name=name, input_revision=revision, unknown=True,
                                    failure_code="stage-control-or-permission-unavailable",
                                    failed_operation="resolve-stage-permissions",
                                    reason="current stage permission unavailable"))
        for pin in signed_evidence_pins.values():
            if any(key in pin for key in ("kb", "id", "revision", "sha256", "decision_id",
                                           "input_name", "stage_id", "path")):
                changes.append(dict(pin, unknown=True,
                                    failure_code="stage-control-or-permission-unavailable",
                                    failed_operation="resolve-stage-permissions",
                                    reason="current stage permission unavailable"))
        return affected_stages(route, evidence_pins, changes, impacts)
    # Enrich a private copy from this authorized job's integrity-checked evidence receipt.
    route_view = stage_evidence_for_job(dict(route=route, evidence=signed_evidence_pins), job)
    evidence_pins = route_view["evidence"]
    versions_operation = ("resolve-stage-permissions" if versions_failure == "stage-control-or-permission-unavailable"
                         else "read-input-versions")
    versions_reason = ("current stage permission unavailable" if versions_operation == "resolve-stage-permissions"
                       else "current input revision record unavailable")
    for name, revision in route.get("input_versions", {}).items():
        if versions is None or name not in versions or versions[name] != revision:
            code = versions_failure or ("version-key-missing" if name not in versions else "input-revision-changed")
            reason = (versions_reason if versions is None or name not in versions
                      else "input revision changed")
            changes.append(dict(input_name=name, input_revision=revision,
                                observed_revision=versions.get(name) if versions else None,
                                unknown=versions is None or name not in versions,
                                failure_code=code, failed_operation=versions_operation, reason=reason,
                                resource_key=control.get("versions_path")))
    for stage in route["stages"]:
        for name, revision in stage.get("input_versions", {}).items():
            if versions is None or name not in versions or versions[name] != revision:
                code = versions_failure or ("version-key-missing" if name not in versions else "input-revision-changed")
                reason = (versions_reason if versions is None or name not in versions
                          else "input revision changed")
                changes.append(dict(input_name=name, input_revision=revision,
                                    observed_revision=versions.get(name) if versions else None,
                                    unknown=versions is None or name not in versions,
                                    failure_code=code, failed_operation=versions_operation, reason=reason,
                                    resource_key=control.get("versions_path")))
        events = stage_events(state, dict(identity(ref), stage_id=stage["id"]))
        current = state["decision_active"].get(record["family"]) == record["key"]
        if not current or any(event["record"]["disposition"] == "stop" for event in events):
            changes.append(dict(stage_id=stage["id"]))
        else:
            complete = state["stage_results"].get(digest(dict(identity(ref), stage_id=stage["id"])))
            if complete:
                authorization = state["decision_events"].get(complete["authorization"])
                if not authorization or not authorization_is_current(events, authorization):
                    changes.append(dict(stage_id=stage["id"]))
    observed_paths = observations.setdefault("paths", {})
    for pin in evidence_pins.values():
        if isinstance(pin.get("impact"), dict):
            impacts.append(pin["impact"])
        if pin.get("path") and not pin.get("sha256"):
            changes.append(dict(pin, unknown=True, failure_code="prior-digest-missing",
                                failed_operation="compare-local-evidence",
                                reason="pinned file has no prior digest"))
        elif pin.get("path") and pin.get("sha256"):
            path = pin["path"]
            try:
                observed = observed_path_digest(store, path, observed_paths)
            except (OSError, ValueError):
                observed = None
            if observed != pin["sha256"]:
                changes.append(dict(pin, unknown=observed is None))
    roots = {}
    for pin in evidence_pins.values():
        if (pin.get("kind") == "resource" and pin.get("kb") and pin.get("id")
                and type(pin.get("revision")) is int and pin["revision"] > 0
                and isinstance(pin.get("source_revision"), (str, int))):
            key = (pin["kb"], pin["kind"], pin["id"], pin["revision"], str(pin["source_revision"]))
            roots[key] = pin
    if roots:
        traversal_key = (store.project, store.session, digest(resolve(store, state)),
                         ref.get("route_id"), ref.get("route_revision"),
                         tuple(sorted((key, digest(pin)) for key, pin in roots.items())))
        traversals = observations.setdefault("impacts", {})
        if traversal_key not in traversals:
            traversals[traversal_key] = stage_kb_impacts(store, roots, state=state)
        changed, discovered = traversals[traversal_key]
        changes.extend(changed)
        impacts.extend(discovered)
    return affected_stages(route, evidence_pins, changes, impacts)


def stage_kb_impacts(store, roots, *, state=None):
    """Compare pinned resource catalog revisions and trace changed roots once."""
    from mcp_catalog import coordinator
    from resources import query

    changes, impacts = [], []
    aliases = sorted({pin["kb"] for pin in roots.values()})
    revisions, capabilities, inventory_failures = {}, {}, set()
    try:
        if state is not None:
            policy = resolve(store, state)
            require(policy.get("harness") and "local" in policy.get("locations", ()),
                    "local harness unavailable; knowledge impact probe skipped")
            components.require_skills(store, state, components.ROUTER)
            components.require_skills(store, state, components.KNOWLEDGE_SEARCH)
            stage_operator(store, policy)
        with coordinator(None, query, project=store.project, session_id=store.session) as (call, _):
            for start in range(0, len(aliases), 8):
                selected = aliases[start:start + 8]
                try:
                    listed = call(None, "list_kbs", dict(detail="references", aliases=selected))
                    for row in listed.get("aliases", ()):
                        if row.get("kb") in selected:
                            revisions[row["kb"]] = row.get("revision")
                            capabilities[row["kb"]] = row
                except CATALOGUE_ERRORS:
                    # Preserve verified batches and leave this batch's aliases unresolved.
                    inventory_failures.update(selected)
                    continue
            unique_roots = {}
            for key, pin in roots.items():
                kb, kind, ident, revision, old_revision = key
                current = revisions.get(kb)
                if current is None:
                    alias = capabilities.get(kb, {})
                    if kb in inventory_failures:
                        code, reason = "alias-inventory-failed", "compact alias inventory failed"
                    elif alias.get("availability") == "denied":
                        code, reason = "alias-access-denied", "catalogue access denied"
                    elif alias.get("availability") == "absent":
                        code, reason = "alias-absent", "pinned catalogue alias unavailable"
                    else:
                        code, reason = "alias-unavailable", "pinned catalogue alias unavailable"
                    changes.append(dict(kb=kb, kind=kind, id=ident, revision=revision,
                                        source_revision=old_revision, unknown=True,
                                        failure_code=code, failed_operation="list_kbs", reason=reason))
                    continue
                if str(current) == old_revision:
                    continue
                previous_digest = (pin.get("resource_sha256") or pin.get("content_sha256")
                                   or (pin.get("sha256") if not pin.get("path") else None))
                try:
                    exact = call(None, "get", dict(kb=kb, id=ident, rev=revision,
                                                    source_revision=current))
                    resource = exact.get("result", {})
                    verified = (exact.get("kb", kb) == kb and exact.get("source_revision") == current
                                and resource.get("id") == ident and resource.get("rev") == revision)
                    needs_content = (pin.get("content_sha256") is not None
                                     or (pin.get("resource_sha256") is None
                                         and not pin.get("sha256") and not pin.get("path")))
                    if verified and needs_content:
                        source = call(None, "source", dict(kb=kb, id=ident, rev=revision,
                                                            source_revision=current))
                        source_record = source.get("result", {})
                        verified = (source.get("kb", kb) == kb and source.get("source_revision") == current
                                    and source_record.get("id") == ident and source_record.get("rev") == revision)
                        primary = {**resource, **source_record, **source_record.get("citation", {})}
                        content = next((primary[key] for key in (
                            "indexed_paraphrase", "text", "passage_text", "span_text", "statement_text", "content", "segments",
                        ) if primary.get(key)), None)
                        verified = verified and content is not None
                except CATALOGUE_ERRORS:
                    verified = False
                    resource = {}
                    content = None
                if not verified:
                    changes.append(dict(kb=kb, kind=kind, id=ident, revision=revision,
                                        source_revision=current, unknown=True,
                                        failure_code="exact-resource-read-failed", failed_operation="get",
                                        reason="exact pinned resource could not be verified"))
                    continue
                if not isinstance(previous_digest, str) or not re.fullmatch(r"[a-f0-9]{64}", previous_digest):
                    changes.append(dict(kb=kb, kind=kind, id=ident, revision=revision,
                                        source_revision=current, unknown=True,
                                        failure_code="prior-digest-missing", failed_operation="compare-resource",
                                        reason="pinned resource has no comparable prior digest"))
                    continue
                if pin.get("resource_sha256") is not None or (pin.get("sha256") and not pin.get("path")
                                                               and pin.get("content_sha256") is None):
                    observed_digest = digest(resource)
                else:
                    observed_digest = digest(content)
                if observed_digest == previous_digest:
                    continue
                unique_roots[(kb, kind, ident, revision)] = (pin, current)
            for (kb, kind, ident, revision), (pin, current) in unique_roots.items():
                changed = dict(kb=kb, kind=kind, id=ident, revision=revision,
                               source_revision=current, unknown=False)
                changes.append(changed)
                alias = capabilities.get(kb, {})
                if alias.get("availability") != "available" or kind not in alias.get("impact_kinds", ()):
                    changed["unknown"] = True
                    changed.update(failure_code="impact-kind-unavailable", failed_operation="impact",
                                   reason="compact catalogue inventory does not advertise this impact kind",
                                   root_changed=True, impact_coverage="unknown")
                    continue
                arguments = dict(detail="references", kb=kb, kind=kind, id=ident, rev=revision, limit=20)
                if pin.get("impact_relations"):
                    arguments["relations"] = pin["impact_relations"]
                dependents, root, incomplete = [], None, False
                first_snapshot = None
                previous_offset = -1
                expected_total = None
                permanent_reason = None
                nonpaging_reasons = []
                current_arguments = dict(arguments)
                while True:
                    try:
                        response = call(None, "impact", current_arguments)
                    except CATALOGUE_ERRORS as error:
                        incomplete = True
                        permanent_reason = f"impact page failed: {error}"
                        break
                    result = response.get("result", {})
                    page = result.get("page", {})
                    returned_root = result.get("root")
                    expected_root = dict(kb=kb, kind=kind, id=ident, revision=revision)
                    if (response.get("kb") != kb or not isinstance(returned_root, dict)
                            or any(returned_root.get(k) != v for k, v in expected_root.items())
                            or returned_root.get("source_revision") != current):
                        incomplete = True
                        permanent_reason = "impact root changed or unavailable"
                        break
                    if root is None:
                        root = returned_root
                    requested_offset = current_arguments.get("offset", 0)
                    returned_relations = result.get("relations")
                    relation_mismatch = (pin.get("impact_relations") is not None and
                                         (not isinstance(returned_relations, list) or
                                          sorted(returned_relations) != sorted(pin["impact_relations"])))
                    if (page.get("offset") != requested_offset or requested_offset <= previous_offset
                            or relation_mismatch):
                        incomplete = True
                        permanent_reason = "impact page scope or offset changed"
                        break
                    snapshot = page.get("snapshot")
                    if not isinstance(snapshot, str) or not snapshot or (first_snapshot and snapshot != first_snapshot):
                        incomplete = True
                        permanent_reason = "impact snapshot changed or unavailable"
                        break
                    first_snapshot = first_snapshot or snapshot
                    total = result.get("total")
                    if type(total) is not int or total < 0:
                        incomplete = True
                        permanent_reason = "impact total unavailable"
                        break
                    if expected_total is None:
                        expected_total = total
                    elif total != expected_total:
                        incomplete = True
                        permanent_reason = "impact count changed within snapshot"
                        break
                    rows = result.get("dependents", ())
                    if type(rows) is not list:
                        incomplete = True
                        permanent_reason = "impact page records unavailable"
                        break
                    unavailable = result.get("unavailable")
                    if type(unavailable) is not list:
                        incomplete = True
                        permanent_reason = "impact unavailable records missing"
                        break
                    if unavailable:
                        nonpaging_reasons.append("unavailable dependent records")
                    if ("returned" in page and (type(page.get("returned")) is not int
                                                 or page["returned"] != len(rows))):
                        incomplete = True
                        permanent_reason = "impact page returned count differs"
                        break
                    if result.get("total_complete") is not True:
                        incomplete = True
                        permanent_reason = (nonpaging_reasons[0] if nonpaging_reasons
                                            else "impact total incomplete")
                    dependents.extend(rows)
                    previous_offset = requested_offset
                    nonpaging_reasons.extend(reason for reason in result.get("reasons", ())
                                             if not str(reason).startswith("more dependents"))
                    following = page.get("next_offset")
                    if page.get("has_more") is not True:
                        if result.get("total_complete") is not True:
                            incomplete = True
                            permanent_reason = permanent_reason or (nonpaging_reasons[0] if nonpaging_reasons
                                                                    else "impact total incomplete")
                        if nonpaging_reasons:
                            incomplete = True
                            permanent_reason = permanent_reason or nonpaging_reasons[0]
                        if type(expected_total) is int and len(dependents) != expected_total:
                            incomplete = True
                            permanent_reason = permanent_reason or "impact returned count differs"
                        break
                    if (type(following) is not int or following <= page.get("offset", -1)
                            or following > 200 or not isinstance(page.get("snapshot"), str)
                            or not page["snapshot"]):
                        incomplete = True
                        permanent_reason = "impact paging limit or cursor invalid"
                        break
                    current_arguments.update(offset=following, snapshot=page["snapshot"])
                if not isinstance(root, dict):
                    changed["unknown"] = True
                    changed.update(failure_code="impact-traversal-incomplete", failed_operation="impact",
                                   reason=permanent_reason or "impact root unavailable", root_changed=True,
                                   impact_coverage="incomplete")
                    continue
                impacts.append(dict(result=dict(root=root, dependents=dependents,
                                                outcome="incomplete" if incomplete else "complete",
                                                reason=permanent_reason,
                                                page={"has_more": incomplete, "snapshot": first_snapshot,
                                                      "returned": len(dependents), "total": expected_total})))
                changed["unknown"] = incomplete
                changed.update(root_changed=True,
                               impact_coverage="incomplete" if incomplete else "complete")
                if incomplete:
                    changed.update(failure_code="impact-traversal-incomplete", failed_operation="impact",
                                   reason=permanent_reason or "impact traversal incomplete")
    except CATALOGUE_ERRORS:
        for kb, kind, ident, revision, old_revision in roots:
            changes.append(dict(kb=kb, kind=kind, id=ident, revision=revision,
                                source_revision=old_revision, unknown=True,
                                failure_code="impact-probe-blocked", failed_operation="stage-permission-or-coordinator",
                                reason="current project, session, skill or local catalogue permission unavailable"))
    return changes, impacts


def recorded_task_control(job):
    """Describe recovery from recorded evidence without performing a lookup."""
    status = job.get("status")
    guard = job.get("guard")
    if guard:
        return dict(command="eng_sk decide", action="resolve the recorded authority or decision gap",
                    reason="The recorded stage authority or decision is unavailable.",
                    recovery_reference=guard.get("recovery_reference"))
    if status == "VERIFIED":
        return job.get("next_stage") or dict(status=status, action="read the recorded result for the decision")
    if status == "PENDING":
        return dict(command=f'eng_sk cancel {job["request_id"]}', action="cancel prepared request")
    if status in {"CLAIMED", "HANDED_OFF"}:
        return dict(action="reconcile the active operation with its original request ID",
                    available_commands=[f'eng_sk cancel {job["request_id"]}'])
    if status == "INTERRUPTED":
        return dict(command=f'eng_sk resume {job["request_id"]}', action="reconcile prepared request")

    evidence = job.get("evidence", {}).get("required_evidence", [])
    evidence = evidence if isinstance(evidence, list) else []
    incomplete = [row for row in evidence if isinstance(row, dict) and row.get("status") != "PASS"]
    controls = []
    for row in incomplete:
        ident, result_status = row.get("id"), row.get("status")
        locator = dict(request_id=job.get("request_id"), field="evidence.required_evidence",
                       evidence_id=ident)
        if result_status == "CONFLICT":
            claims = []
            for provision in row.get("provisions", []):
                if not isinstance(provision, dict):
                    continue
                pin = provision.get("pin") or provision.get("provision_pin") or provision
                if isinstance(pin, dict):
                    claims.append({key: pin[key] for key in ("kb", "id", "revision") if key in pin})
            controls.append(dict(action="resolve the decision using both contradictory applicable claims",
                                 reason="The applicable provisions contain conflicting claims.",
                                 affected_input=ident, claim_references=claims, recovery_reference=locator))
            continue
        if result_status == "ABSENT":
            controls.append(dict(action="identify an applicable source or provision for the missing requirement",
                                 reason="The complete lookup found no applicable provision.",
                                 affected_input=ident, recovery_reference=locator))
            continue
        if result_status == "FAIL":
            controls.append(dict(action="correct or replace the incompatible provision before rechecking",
                                 reason="The verified claim differs from the registered expectation.",
                                 affected_input=ident, recovery_reference=locator))
            continue
        attempts = row.get("attempts", [])
        attempts = attempts if isinstance(attempts, list) else []
        failures = [attempt.get("failure", {}) for attempt in attempts if isinstance(attempt, dict)]
        rejected = row.get("rejected", [])
        failures.extend(rejected if isinstance(rejected, list) else [])
        codes = [item.get("failure_code") for item in failures if isinstance(item, dict)]
        source_states = [source for attempt in attempts if isinstance(attempt, dict)
                         for source in attempt.get("sources", []) if isinstance(source, dict)]
        lookup = row.get("next_lookup")
        if ("alias-access-denied" in codes or "permission-denied" in codes
              or any(source.get("availability") == "denied" or source.get("outcome") == "denied"
                     for source in source_states)):
            action = "identify the permission required for the affected source"
            reason = "The affected source denied access."
        elif ("source-revision-changed" in codes
                or isinstance(lookup, dict) and lookup.get("tool") == "list_kbs"):
            action = "recheck the affected source revision and restart only its invalid search"
            reason = "The recorded source revision or source coverage changed."
        elif ("alias-absent" in codes
              or any(source.get("availability") == "absent" or source.get("outcome") == "absent"
                     for source in source_states)):
            action = "identify the permitted source reference for the affected requirement"
            reason = "The pinned source alias is unavailable."
        elif lookup:
            action = "continue the recorded incomplete evidence lookup through preparation"
            reason = "The evidence lookup has an outstanding recorded step."
        else:
            action = "identify the exact missing source observation for the affected requirement"
            reason = "The recorded evidence does not establish complete lookup coverage."
        reference = dict(locator)
        if lookup:
            reference["field"] = "evidence.required_evidence.next_lookup"
        controls.append(dict(action=action, reason=reason, affected_input=ident, recovery_reference=reference))

    if controls:
        primary = dict(controls[0])
        if len(controls) > 1:
            primary["issues"] = controls
            primary["affected_inputs"] = [control.get("affected_input") for control in controls]
        return primary

    if status == "FAILED" and job.get("stable_failure"):
        recorded_reason = job.get("gap")
        reason = safe_failure(ValueError(recorded_reason))["reason"] if isinstance(recorded_reason, str) else \
            "The operation recorded a stable prerequisite failure."
        return dict(action="change the recorded prerequisite, then prepare an explicitly authorized recheck",
                    reason=reason, affected_input=job.get("operation"),
                    recovery_reference=dict(request_id=job.get("request_id"), field="gap"))
    if status in {"FAILED", "BLOCKED"}:
        gap = job.get("contract_gaps") or job.get("gap")
        if isinstance(gap, dict) and gap.get("operation"):
            return dict(action="identify a compatible registered operation and its required input",
                        reason="The requested operation is not registered for this input.",
                        affected_input=gap["operation"],
                        recovery_reference=dict(request_id=job.get("request_id"), field="contract_gaps"))
        recorded_reason = gap if isinstance(gap, str) else None
        reason = safe_failure(ValueError(recorded_reason))["reason"] if recorded_reason else \
            "The receipt does not identify a complete recovery input."
        return dict(action="identify the recorded missing observation or responsible decision",
                    reason=reason, affected_input=job.get("operation"),
                    recovery_reference=dict(request_id=job.get("request_id"), field="gap"))
    return dict(status=status)


def task_control(store, state, job, *, observations=None):
    observations = {} if observations is None else observations
    status = job.get("status")
    if status == "VERIFIED":
        return stage_next(store, state, job, observations=observations)
    if status in {"PENDING", "CLAIMED", "HANDED_OFF"} and job.get("stage_ref"):
        try:
            policy = resolve(store, state)
            stage_eligibility(store, state, policy, job["operation"], job["request_id"], job["input_digest"],
                              job["stage_ref"], mode=job.get("runner", "local"),
                              observations=observations, current_job=job)
        except (KeyError, OSError, TypeError, ValueError) as error:
            diagnostic = safe_failure(error, operation=job.get("operation"),
                                      request_id=job.get("request_id"))
            ref = job["stage_ref"]
            stopped = any(event["record"].get("disposition") == "stop"
                          for event in stage_events(state, identity(ref)))
            if stopped:
                return dict(command="eng_sk decide",
                            action="resolve the recorded stopped stage authority before continuing",
                            reason="The stage authority was explicitly stopped.",
                            failure_code=diagnostic["failure_code"],
                            affected_input=job["stage_ref"].get("stage_id"))
            return dict(action="restore the recorded stage authority or prerequisite before continuing",
                        reason=diagnostic["reason"], failure_code=diagnostic["failure_code"],
                        affected_input=job["stage_ref"].get("stage_id"))
    return recorded_task_control(job)


def finish_local(store, state, job, snapshot, output, checks):
    job.update(
        status="VERIFIED", completed=time.time(), result=output, checks=checks,
        output_digest=digest(output),
        limits=snapshot["contract"].get("limits", "only the named output fields"),
        elapsed_s=time.time() - job["started"],
    )
    job.pop("gap", None)
    if "publication" in job:
        job["publication"]["status"] = "PUBLISHED"
    record_stage_result(
        state, job.get("stage_ref"), job["output_digest"],
        purpose_verdict(output["result"]["purposes"]) if output.get("operation") == "purpose"
        else output.get("engineering_verdict"),
    )
    job["next_stage"] = stage_next(store, state, job)
    remember_verified_result(store, state, job)


def reconcile_local_publication(store, state, job, snapshot):
    receipt = job["publication"]
    request = job["request"]
    require(receipt["request_fingerprint"] == job["fingerprint"]
            and receipt["claim"] == job["claim"] and receipt["target"] == request["output_path"]
            and receipt["digest"] == digest(receipt["output"])
            and receipt["previous_digest"] == request.get("previous_digest"),
            "prepared publication identity changed")
    path, current = output_state(store, request)
    if not publication_matches(path, receipt):
        require(current == receipt["previous_digest"], "output changed after preparation")
        publish_candidate(path, receipt)
    require(publication_matches(path, receipt), "published output identity or digest differs")
    output, checks = receipt.pop("output"), receipt.pop("checks")
    finish_local(store, state, job, snapshot, output, checks)
    return job


def run(store, ident, resume=False, via_mcp=False):
    with store.transaction() as state:
        job = state["jobs"][ident]
        require(job["session"] == store.session, "different session")
        if via_mcp:
            require(components.effective(store, state, "mcp", components.ACTIONS), "engineering-actions MCP is disabled")
        if job.get("reuse"):
            snapshot = check(store, state, job)
            revalidate(job, snapshot["contract"], project=store.project, store=store)
            return reused_result(store, state, job)
        if job["status"] == "VERIFIED":
            if job.get("runner", "local") == "local":
                snapshot = check(store, state, job)
                revalidate(job, snapshot["contract"], project=store.project, store=store)
                verify_result(store, job)
            else:
                stage_eligibility(
                    store,
                    state,
                    resolve(store, state),
                    job["operation"],
                    job["request_id"],
                    job["input_digest"],
                    job.get("stage_ref"),
                    mode=job.get("runner", "local"),
                    current_job=job,
                )
            return job
        if resume and job.get("publication", {}).get("status") == "PREPARED" and job["status"] in {"CLAIMED", "INTERRUPTED", "FAILED"}:
            snapshot = check(store, state, job)
            revalidate(job, snapshot["contract"], project=store.project, store=store)
            return reconcile_local_publication(store, state, job, snapshot)
        require(
            job["status"] == "PENDING"
            or (resume and job["status"] in ("INTERRUPTED", "FAILED")),
            "job cannot run in current state",
        )
        snapshot = check(store, state, job)
        if job.get("stable_failure") and job["status"] == "FAILED":
            revalidate(job, snapshot["contract"], project=store.project, store=store)
            return job
        if job.get("execution_key") and not job["request"].get("recheck"):
            prior = reuse_candidate(store, state, job)
            if prior is not None and prior["request_id"] != ident:
                revalidate(job, snapshot["contract"], project=store.project, store=store)
                job.update(status=prior["status"], reuse=dict(id=prior["request_id"], digest=digest(prior)))
                return reused_result(store, state, job)
        if "output_path" in job["request"]:
            _, current = output_state(store, job["request"])
            require(current == job["request"].get("previous_digest"), "stale output approval")
        require(
            not job.get("effect_handoff"),
            "effect already handed off; reconcile the original request",
        )
        job.update(
            status="CLAIMED", started=time.time(), claim=digest([ident, time.time_ns()])
        )
    request = job["request"]
    worker_started = False
    try:
        revalidate(job, snapshot["contract"], project=store.project, store=store)
        with store.transaction() as state:
            active = state["jobs"][ident]
            require(
                active["status"] == "CLAIMED" and active["claim"] == job["claim"],
                "job cancelled",
            )
            check(store, state, active)
            if via_mcp:
                require(components.effective(store, state, "mcp", components.ACTIONS), "engineering-actions MCP is disabled")
            if "output_path" in request:
                _, current = output_state(store, request)
                require(current == request.get("previous_digest"), "stale output approval")
            if active.get("stage_ref"):
                active["effect_handoff"] = digest(
                    [store.key, ident, active["input_digest"]]
                )
        worker_started = True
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
            if via_mcp:
                require(components.effective(store, state, "mcp", components.ACTIONS), "engineering-actions MCP is disabled")
            if "output_path" not in request:
                finish_local(store, state, active, snapshot, output, checks)
                return active
            path, current = output_state(store, request)
            require(current == request.get("previous_digest"), "output changed after preparation")
            auth = state["decision_events"].get(active.get("stage_ref", {}).get("authorization_event_id"), {})
            expected = auth.get("record", {}).get("write", {}).get("output_digest")
            if expected is not None:
                require(expected == digest(output), "worker output differs from authorized digest")
            active["publication"] = dict(
                stage_publication(path, encode(output)), status="PREPARED", output=output, checks=checks,
                request_fingerprint=active["fingerprint"], claim=active["claim"],
                target=request["output_path"], previous_digest=request.get("previous_digest"),
            )
        with store.transaction() as state:
            active = state["jobs"][ident]
            require(active["status"] == "CLAIMED" and active["claim"] == job["claim"], "job cancelled")
            check(store, state, active)
            if via_mcp:
                require(components.effective(store, state, "mcp", components.ACTIONS), "engineering-actions MCP is disabled")
            return reconcile_local_publication(store, state, active, snapshot)
    except Exception as exc:
        with store.transaction() as state:
            active = state["jobs"][ident]
            if active["status"] == "CLAIMED" and active["claim"] == job["claim"]:
                if active.get("publication", {}).get("status") == "PREPARED" and isinstance(exc, OSError):
                    active.update(status="INTERRUPTED", gap=str(exc))
                elif "output" in locals():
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
                    active.update(status="FAILED", gap=str(exc),
                                  stable_failure=isinstance(exc, (ValueError, TypeError, KeyError)) and worker_started,
                                  recovery_reference=dict(id=ident, action="resume"))
            return active


def purpose_verdict(purposes):
    states = {row["state"] for row in purposes.values()}
    return "FAIL" if "FAIL" in states else "PASS" if states == {"PASS"} else "OPEN"


def compact_job(job, *, control=None):
    """Report the engineering finding and separate software and authority records."""
    if control is None:
        control = recorded_task_control(job)
    output = job.get("result") or {}
    result = output.get("result", output) if isinstance(output, dict) else {}
    if not isinstance(result, dict):
        result = {}
    purposes = result.get("purposes", {})
    finding = job.get("engineering_verdict", result.get("engineering_verdict"))
    def safe_missing(value):
        if isinstance(value, str):
            return safe_failure(ValueError(value))["reason"]
        if isinstance(value, dict):
            return {key: (safe_failure(ValueError(item))["reason"] if key in {"reason", "message"}
                          and isinstance(item, str) else item)
                    for key, item in value.items()}
        return value

    missing = [safe_missing(item) for item in result.get("missing_evidence", [])]
    evidence = []
    features = []
    by_purpose = {}
    for name, purpose in purposes.items():
        by_purpose[name] = purpose["state"]
        for ident, feature in purpose["features"].items():
            features.append(ident)
            if feature.get("reason"):
                missing.append(dict(feature=ident, reason=safe_missing(feature["reason"])))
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
        missing.append(safe_missing(job["gap"]))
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
        control=control,
        execution_authority=ref.get("authorization_event_id") if ref else None,
        local_reference=dict(
            request_id=job["request_id"],
            tool="eng_sk_status",
            result_digest=job.get("output_digest"),
        ),
    )


def remember_verified_result(store, state, job):
    if not all(job_recall_scope(job).values()) or recall_namespace(state)[1]:
        return
    ref = reference_identity("case-memory", job["request_id"], job.get("receipt_revision", job["revision"]), job)
    refs, _ = recall_namespace(state)
    existing = refs.get(recall_pointer_key(ref))
    if existing is None:
        store_reference(store, state, ref, job, job_recall_scope(job), "jobs")


def read_private_log_reference(store, pointer):
    """Read an owner-registered project log receipt by exact relative path."""
    path = project_file(store, pointer["source"])
    require(path.is_relative_to(store.project / ".engineering-skills"), "outside the project log directory")
    info = path.stat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == int(store.actor)
            and not info.st_mode & 0o077, "project log receipt must be owner-private")
    original = json.loads(path.read_bytes())
    ref = pointer["reference"]
    require(type(original) is dict and original.get("id") == ref["id"]
            and original.get("revision") == ref["revision"] and digest(original) == ref["digest"],
            "project log receipt identity or digest differs")
    return original


def prepare_recall_reply(job, recall):
    rows = [row for row in recall["references"] if row["reference"]["kind"] != "procedure-revision"]
    result = dict(job)
    control = job.get("control") or recorded_task_control(job)
    if control and "control" not in result:
        result["control"] = control
    if rows or recall["diagnostics"]:
        result["recall"] = dict(references=rows[:20], diagnostics=recall["diagnostics"],
                                more_references=len(rows) > 20)
    return result


def job_recall_scope(job):
    request = job.get("request", {})
    conditions = request.get("conditions", {})
    inputs = request.get("input", {})
    explicit = {**recall_metadata(inputs, RECALL_KEYS), **recall_metadata(conditions, RECALL_KEYS)}
    return recall_scope(explicit, purpose=job.get("operation"),
                        stage=job.get("stage_ref", {}).get("stage_id"),
                        revision=job.get("input_digest"))


def result_recall(store, state, job, scope, *, observations=None):
    request = job.get("request", {})
    conditions = recall_metadata(request.get("conditions"), RECALL_KEYS)
    metadata = dict(method_revision=job.get("revision"), artifact=request.get("output_path"),
                    artifact_digest=job.get("output_digest"), comparison_conditions=conditions,
                    comparison_digest=digest(request["conditions"]) if "conditions" in request else None)
    if not job.get("output_digest") or not job.get("revision") or "conditions" not in request:
        return metadata, "UNKNOWN", "missing artifact, method or comparison pin"
    if rejected_result(job, state):
        return metadata, "STALE", "recorded engineering verdict rejects result reuse"
    if not all(scope.values()):
        return metadata, "UNKNOWN", "missing task identity pin"
    if state["active"].get(job.get("operation")) != job["revision"]:
        return metadata, "STALE", "active method revision differs"
    if "input" not in request or digest(request["input"]) != job.get("input_digest"):
        return metadata, "STALE", "input digest differs"
    try:
        if metadata["artifact"]:
            observed = digest(project_file(store, metadata["artifact"]).read_bytes())
        elif "result" in job:
            observed = digest(job["result"])
        else:
            return metadata, "UNKNOWN", "missing result artifact"
    except (OSError, ValueError):
        return metadata, "UNKNOWN", "result artifact missing or unavailable"
    if observed != metadata["artifact_digest"]:
        return metadata, "STALE", "result artifact digest differs"
    if job.get("stage_ref"):
        try:
            policy = resolve(store, state)
            control = stage_operator(store, policy)
            ref = identity(job["stage_ref"])
            route, stage = stage_for(state, control, ref)
            check_current_case(store, control, route, ref["artifact_revision"])
            check_stage_inputs(store, control, route, stage, state=state, observations=observations,
                                 current_job=job)
            events = stage_events(state, ref)
            if any(row["record"]["disposition"] == "stop" for row in events):
                return metadata, "STALE", "stage stopped"
            authorization = job["stage_ref"]["authorization_event_id"]
            auth = state["decision_events"].get(authorization, {})
            if any(row["record"].get("authorization_event_id") == authorization
                   and row["record"]["disposition"] == "withdraw" for row in events):
                return metadata, "STALE", "stage authorization withdrawn"
            if not auth or auth.get("dependency_pins") is None:
                return metadata, "UNKNOWN", "missing stage dependency pins"
        except (KeyError, OSError, TypeError, ValueError):
            return metadata, "UNKNOWN", "stage dependency verification unavailable"
    return metadata, "ELIGIBLE", "method, input and artifact pins verified"


def prior_evidence(job):
    rows = job.get("evidence", {}).get("required_evidence", [])
    for row in rows:
        # A non-PASS receipt may still contain eligible provisions from an
        # incomplete page or a conflict. Revalidate each exact pin before a
        # retry uses it; the status alone must not erase the provision.
        for provision in row.get("provisions", []):
            pin = recall_metadata(provision.get("pin"), (
                "kb", "kind", "id", "revision", "source_revision", "edition_id", "locator",
            ))
            if "revision" in pin and all(pin.get(key) is not None for key in
                   ("kb", "kind", "id", "source_revision", "edition_id", "locator")):
                yield dict(obligation=row["id"], pin=pin, content_sha256=provision.get("content_sha256"),
                           exact_lookup=recall_metadata(provision.get("exact_lookup"), ("source_id", "edition_id", "page")),
                           provision_pin=recall_metadata(provision.get("provision_pin"), (
                               "kb", "kind", "id", "source_revision", "edition_id", "locator", "edition_revision",
                           )) or None)


def prior_lookup_receipts(store, state, operation, request, revision, contract_digest, *, excluded=None):
    """Return same-session, integrity-checked cursors for the identical operation contract."""
    candidates = {}
    input_digest = digest(request["input"])
    conditions = request.get("conditions", {})
    for ident, job in state["jobs"].items():
        prior_request = job.get("request", {})
        if (ident == excluded or job.get("status") != "BLOCKED" or job.get("operation") != operation
                or job.get("project") != store.key or job.get("actor") != store.actor
                or job.get("session") != store.session or job.get("revision") != revision
                or job.get("input_digest") != input_digest or prior_request.get("input") != request["input"]
                or prior_request.get("conditions", {}) != conditions
                or job.get("evidence_contract_digest") != contract_digest
                or job.get("evidence_receipt_digest") != digest(job.get("evidence"))
                or job.get("fingerprint") != digest([store.key, store.session, operation, prior_request])):
            continue
        for row in job.get("evidence", {}).get("required_evidence", ()):
            history_attempts = [attempt for snapshot in row.get("history", ())
                                for attempt in snapshot.get("attempts", ())]
            attempts = [*history_attempts, *row.get("attempts", ())]
            completed = []
            for attempt in attempts:
                page = attempt.get("page") if isinstance(attempt, dict) else None
                args = attempt.get("arguments") if isinstance(attempt, dict) else None
                sources = attempt.get("sources", ()) if isinstance(attempt, dict) else ()
                if (attempt.get("coverage_complete") is True and isinstance(page, dict)
                        and page.get("has_more") is False and isinstance(args, dict)):
                    alias = next(iter(args.get("sources", ())), None)
                    source = next((item for item in sources if item.get("kb") == alias), None)
                    if source and source.get("revision") and source.get("outcome", "").startswith("complete"):
                        completed.append(dict(method=attempt.get("method"), arguments=args,
                                              source_revision=source["revision"], coverage_complete=True))
            lookup = row.get("next_lookup")
            cursor = None
            if isinstance(lookup, dict) and lookup.get("tool") == "search_kbs":
                args = lookup.get("arguments")
                if isinstance(args, dict):
                    page_attempt = next((attempt for attempt in reversed(attempts)
                                         if isinstance(attempt.get("page"), dict)
                                         and isinstance(attempt.get("arguments"), dict)
                                         and all(args.get(key) == value for key, value in attempt["arguments"].items()
                                                 if key not in {"offset", "snapshot"})), None)
                    if page_attempt:
                        page = page_attempt["page"]
                        offset, following = args.get("offset"), page.get("next_offset")
                        if (page.get("has_more") is True and isinstance(page.get("snapshot"), str)
                                and page["snapshot"] and type(offset) is int and type(following) is int
                                and offset == following and offset > page.get("offset", -1) and offset <= 400
                                and args.get("snapshot") == page["snapshot"]):
                            sources = page_attempt.get("sources", ())
                            alias = next(iter(args.get("sources", ())), None)
                            source = next((item for item in sources if item.get("kb") == alias), None)
                            if source and source.get("revision"):
                                cursor = dict(request_id=ident, method=page_attempt.get("method"),
                                              arguments=args, page=page, source_revision=source["revision"])
            if not completed and not cursor:
                continue
            candidates.setdefault(row["id"], []).append(
                {**(cursor or {}), "request_id": ident, "completed": completed}
            )
            if not cursor:
                continue
            # The cursor passed integrity and snapshot checks above. Completed
            # phases remain beside it so preparation can skip verified pages.
    found = {}
    current_id = request.get("request_id")
    for obligation, rows in candidates.items():
        same_request = [row for row in rows if row.get("request_id") == current_id]
        pool = same_request or rows
        unique = {digest(row): row for row in pool}
        if len(unique) == 1:
            found[obligation] = next(iter(unique.values()))
    return found


def recall_projection(store, state, scope, *, bounds=None, excluded=None, current_request=None,
                      only=None, observations=None):
    """Project typed references from one journal and the caller's session."""
    found = {}
    derived = {}
    refs, error = recall_namespace(state)
    diagnostics = [error] if error else []

    def add(kind, ident, revision, original, original_scope, source, fields,
            eligibility="UNKNOWN", reason="missing comparable pins", timestamp=None):
        if any(value is not None and original_scope.get(key) != value
               for key, value in scope.items()):
            return
        ref = reference_identity(kind, ident, revision, original)
        key = recall_pointer_key(ref)
        if key in found and found[key]["scope"] != original_scope:
            key = digest([key, original_scope])
        if key in found:
            if found[key]["reference"] == ref:
                found[key]["provenance"] = sorted(set(found[key]["provenance"] + [source]))
            else:
                found[key].update(eligibility="UNKNOWN", reason="conflicting original digest")
            return
        found[key] = dict(reference=ref, project=store.key, scope=original_scope,
                          provenance=[source], recorded_at=timestamp if type(timestamp) in (float, int) else None,
                          eligibility=eligibility, reason=reason, authority="NONE", **fields)

    jobs = state["jobs"]
    scoped_routes = {}
    for ident, job in sorted(jobs.items()):
        if (ident == excluded or only is not None and ident != only or job.get("session") != store.session
                or job.get("project", store.key) != store.key or job.get("actor", store.actor) != store.actor):
            continue
        original_scope = job_recall_scope(job)
        if any(value is not None and original_scope.get(key) != value for key, value in scope.items()):
            continue
        status = job.get("status", "UNKNOWN")
        revision = job.get("receipt_revision", job.get("revision") or 1)
        fields = recall_metadata(job, ("operation", "status", "input_digest"))
        clock = job.get("completed", job.get("started", job.get("prepared_at")))
        add("working-state", ident, revision, job, original_scope, "jobs", fields, timestamp=clock)
        ref = job.get("stage_ref")
        if ref and STAGE_FIELDS <= ref.keys():
            route_key = digest([ref["route_id"], ref["route_revision"]])
            scoped_routes.setdefault(route_key, []).append((original_scope, ident, job))
            stage_key = digest(identity(ref))
            receipt = state["stage_results"].get(stage_key)
            if receipt:
                add("stage-result", stage_key, ref["route_revision"], receipt, original_scope,
                    "stage_results", recall_metadata(receipt, ("result_digest", "engineering_verdict", "authorization")),
                    timestamp=clock)
        if status == "VERIFIED":
            detail, eligibility, reason = result_recall(store, state, job, original_scope,
                                                        observations=observations)
            if eligibility == "ELIGIBLE" and not all(scope.get(key) for key in RECALL_KEYS):
                eligibility, reason = "UNKNOWN", "current task lacks stage or input revision pin"
            if eligibility == "ELIGIBLE" and current_request is not None:
                if job["request"].get("conditions") != current_request.get("conditions"):
                    eligibility, reason = "STALE", "current comparison conditions differ"
                elif "input" not in current_request or job["input_digest"] != digest(current_request["input"]):
                    eligibility, reason = "STALE", "current input digest differs"
            add("case-memory", ident, revision, job, original_scope, "jobs",
                dict(fields, **detail), eligibility, reason, clock)
            for item in prior_evidence(job):
                pin = item["pin"]
                knowledge_id = digest([ident, item["obligation"], pin])
                add("knowledge", knowledge_id, pin["revision"], item,
                    original_scope, "jobs.evidence", item, eligibility, reason, clock)
                source_key = recall_pointer_key(dict(kind="case-memory", id=ident, revision=revision))
                derived.setdefault(source_key, []).append(recall_pointer_key(
                    dict(kind="knowledge", id=knowledge_id, revision=pin["revision"]),
                ))
        if status in {"FAILED", "BLOCKED", "QUARANTINED", "INTERRUPTED", "CANCELLED"} or job.get("counterexample"):
            add("failure", ident, revision, job, original_scope, "jobs",
                dict(fields, failure_code=job.get("failure_code", status),
                     affected_input=job.get("input_digest"), attempted_action=job.get("operation"),
                     dependency_state=recall_metadata(job.get("dependency_state"), ("status", "id", "revision")),
                     recovery_reference=recall_metadata(job.get("recovery_reference"), ("id", "revision", "digest"))),
                timestamp=clock)

    if store.session is None and only is None:
        for route_key, route in state["decision_routes"].items():
            choices = route["route"]
            try:
                case = project_record(store, route["case"])
            except (KeyError, OSError, TypeError, ValueError):
                case = {}
            covered = {item["stage_ref"]["stage_id"] for _, _, item in scoped_routes.get(route_key, ())}
            for stage in choices["stages"]:
                if stage["id"] in covered:
                    continue
                fields = recall_metadata(case, ("object", "purpose", "input_revision"))
                fields.setdefault("object", choices["scope"])
                task = recall_scope(
                    fields, purpose=choices.get("purpose", case.get("purpose")),
                    stage=stage["id"], revision=choices["artifact_revision"],
                )
                if any(value is not None and task.get(key) != value for key, value in scope.items()):
                    continue
                ref = dict(project=case.get("project"), route_id=choices["id"],
                           route_revision=choices["revision"], stage_id=stage["id"],
                           artifact_revision=choices["artifact_revision"])
                scoped_routes.setdefault(route_key, []).append((task, None, {"stage_ref": ref}))

    for route_key, matches in scoped_routes.items():
        route = state["decision_routes"].get(route_key)
        if not route:
            continue
        option = route["route"]
        current = state["decision_active"].get(route["family"]) == route_key
        try:
            case = project_record(store, route["case"])
            current = current and digest(case) == route["case_digest"]
        except (KeyError, OSError, TypeError, ValueError):
            current = False
        for original_scope, _, job in matches:
            ref = job["stage_ref"]
            add("decision-route", option["id"], option["revision"], route, original_scope,
                "decision_routes", dict(option=option["id"],
                    conditions=recall_metadata(option, ("scope", "artifact_revision"))),
                "UNKNOWN" if current else "STALE",
                "historic route selection" if current else "route or case superseded")
            for ident, event in state["decision_events"].items():
                record = event.get("record", {})
                if (record.get("route_id"), record.get("route_revision")) != (option["id"], option["revision"]):
                    continue
                if record.get("stage_id") not in (None, ref["stage_id"]):
                    continue
                stale = not current or any(row["record"]["disposition"] in {"stop", "withdraw"}
                                           for row in stage_events(state, identity(ref)))
                reason = "decision superseded, withdrawn or stage stopped" if stale else "historical decision reference"
                add("decision", ident, event.get("sequence", 1), event, original_scope,
                    "decision_events", dict(disposition=record.get("disposition"),
                    owner=event.get("actor"), option=option["id"], permission=record.get("disposition") == "authorize",
                    conditions=recall_metadata(record, ("scope", "artifact_revision", "input_digest")),
                    supporting_record=recall_metadata(record, ("review_record_id", "authorization_event_id", "plan_digest"))),
                    "STALE" if stale else "UNKNOWN", reason, event.get("time"))

    if scope.get("purpose") and only is None:
        for revision, original in state["stages"].items():
            contract = original.get("contract", {})
            if contract.get("operation") != scope["purpose"]:
                continue
            add("procedure-revision", scope["purpose"], revision, original, scope, "stages",
                dict(active=state["active"].get(scope["purpose"]) == revision,
                     **recall_metadata(contract, ("operation", "role", "owner", "entry", "source"))))

    for pointer in refs.values():
        if only is not None:
            ref = pointer.get("reference") if type(pointer) is dict else None
            if (type(ref) is not dict or ref.get("id") != only or ref.get("kind") != "case-memory"
                    or recall_metadata(pointer.get("scope"), RECALL_KEYS) != scope):
                continue
        if type(pointer) is not dict:
            diagnostics.append("malformed local reference pointer")
            continue
        if pointer.get("project") != store.key or pointer.get("session") != store.session:
            continue
        ref = pointer.get("reference")
        if type(ref) is not dict or set(ref) != {"kind", "id", "revision", "digest"}:
            diagnostics.append("malformed local reference identity")
            continue
        original_scope = recall_metadata(pointer.get("scope"), RECALL_KEYS)
        if any(value is not None and original_scope.get(key) != value for key, value in scope.items()):
            continue
        if ref["kind"] == "private-log":
            try:
                require(resolve(store, state)["harness"], "harness off")
                original = read_private_log_reference(store, pointer)
            except (KeyError, OSError, TypeError, ValueError):
                diagnostics.append("authorized project log reference unavailable")
            else:
                add("private-log", ref["id"], ref["revision"], original, original_scope,
                    "phase1.project-log", recall_metadata(original, (
                        "failure_code", "attempted_action", "affected_input", "status",
                    )), timestamp=original.get("time"))
            continue
        key = recall_pointer_key(ref)
        row = found.get(key)
        if row and row["reference"] == ref:
            row["provenance"] = sorted(set(row["provenance"] + ["phase1.references"]))
        else:
            reason = "local reference original missing or changed"
            diagnostics.append(reason)
            for affected in (key, *derived.get(key, ())):
                if affected in found:
                    found[affected].update(eligibility="STALE", reason=reason)

    rows = sorted(found.values(), key=lambda row: (
        row["recorded_at"] is None, row["recorded_at"] or 0, row["reference"]["kind"],
        row["reference"]["id"], str(row["reference"]["revision"]),
    ))
    if bounds:
        rows = [row for row in rows if recall_in_bounds(row, bounds)]
    return dict(references=rows, diagnostics=sorted(set(diagnostics)))


def comparable_recall_bound(value, bound):
    return ((type(value) in (float, int) and type(bound) in (float, int))
            or type(value) is str and type(bound) is str)


def recall_in_bounds(row, bounds):
    date, revision = row["recorded_at"], row["reference"]["revision"]
    return all(
        lower is None or comparable_recall_bound(value, lower) and value >= lower
        for value, lower in ((date, bounds.get("date_from")), (revision, bounds.get("revision_from")))
    ) and all(
        upper is None or comparable_recall_bound(value, upper) and value <= upper
        for value, upper in ((date, bounds.get("date_to")), (revision, bounds.get("revision_to")))
    )


def recall_task(store, state, job, *, since=None, reference=None):
    observations = {}
    scope = job_recall_scope(job)
    projection = recall_projection(
        store, state, scope, current_request=job.get("request"),
        only=job["request_id"] if not scope["object"] else None, observations=observations,
    )
    rows = projection["references"]
    if reference is not None:
        kind, ident, revision, original_digest = reference
        for row in rows:
            ref = row["reference"]
            if (ref["kind"], ref["id"], str(ref["revision"]), ref["digest"]) == (kind, ident, revision, original_digest):
                return dict(status="FOUND", record=row)
        return dict(status="UNKNOWN", reference=reference, reason="exact original identity or digest unavailable")
    latest = max((row["recorded_at"] for row in rows if row["recorded_at"] is not None), default=0)

    def cursor(revision_time, visible):
        return f'{revision_time}:{digest([store.key, store.session, scope, [row["reference"] for row in visible]])}'

    receipt = cursor(latest, rows)
    task = dict(request_id=job["request_id"], status=job["status"], scope=scope,
                receipt_revision=receipt, references=rows[:20], diagnostics=projection["diagnostics"],
                control=task_control(store, state, job, observations=observations),
                impact=stage_observed_impact(store, state, job, observations=observations),
                more_references=len(rows) > 20)
    if since is not None:
        anchor = next((row for row in rows if row["reference"]["digest"] == since), None)
        cutoff = anchor["recorded_at"] if anchor else None
        if not anchor:
            try:
                raw_time = since.partition(":")[0]
                revision_time = float(raw_time) if "." in raw_time else int(raw_time)
            except ValueError:
                revision_time = None
            if revision_time is not None:
                earlier = [row for row in rows if row["recorded_at"] is None or row["recorded_at"] <= revision_time]
                if since == cursor(revision_time, earlier):
                    cutoff = revision_time
        if cutoff is None:
            task.update(change_status="UNKNOWN", references=[], reason="starting receipt is unavailable or undated")
        else:
            changed = [row for row in rows if row["recorded_at"] is not None and row["recorded_at"] > cutoff]
            task.update(change_status="CHANGED" if changed else "NO_CHANGES",
                        references=changed[:20], more_references=len(changed) > 20)
    return task


def job_action(store, action, ident, *, detail=None, since=None, reference=None, via_mcp=False):
    if action == "status":
        state = store.snapshot()
        job = state["jobs"][ident]
        require(job["session"] == store.session, "different session")
        require(job.get("project", store.key) == store.key and job.get("actor", store.actor) == store.actor,
                "different project or state owner")
        if not detail:
            return job
        require(job.get("project", store.key) == store.key and job.get("actor", store.actor) == store.actor,
                "different project or state owner")
        return recall_task(store, state, job, since=since, reference=reference)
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
