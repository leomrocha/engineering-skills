"""Route known operations through the package, its live catalogue and a reviewed procedure."""

from collections import Counter
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from copy import deepcopy
import itertools
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import sqlite3
import stat
import subprocess
import sys
import time
import unicodedata

from . import components, goal_protection, incidents, local_models, passages, registry, reported_work
from .checks import check_warning
from .decision_memory import (
    LEVELS, GoalLog, applied_level, chain, level_record, open_points, object_decisions, record_selection, rule_event, status_command, stored_records,
    warning_text,
)
from .flags import missing_text
from .planning import (
    case_fields, changed_names, common_observations, route_changes, stage_graph, stage_inputs, stated_conditions,
)
from .policy import resolve
from .state import (
    RECALL_CONTEXT_KEYS, RECALL_KEYS, RelatedObjects, Store, digest, encode, object_terms, recall_metadata, recall_namespace,
    publication_matches, publish_candidate, recall_pointer_key, recall_scope, reference_identity,
    ACCESS_VALUE, FUNCTION_WORDS, GENERIC_WORDS, RESTRICTED, PassageMatch, functional_context, names_object, printable, prose_key,
    remove_candidate, require, search_key, session_option, stage_publication, store_reference, text, unique_object,
)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "kb"))
import package


def operation_incident(store, job, status, *, attempt_id=None, output_digest=None,
                       expected=None, actual=None, failure_code=None, elapsed_s=None,
                       goal_id=None, goal_revision=None, goal_revisions=None, reported_status=None, reused_from=None):
    """Append one observed operation transition and retain bounded retry links."""
    fields = dict(request_id=job["request_id"], operation=job["operation"], caller="managed",
                  status=status, input_digest=job["input_digest"])
    if job.get("stage_ref"):
        fields["work_revision"] = job["stage_ref"].get("artifact_revision")
    if check := job.get("effect_check"):
        fields["affected_field"] = check.get("field")
    stage_id = (job.get("stage_ref") or {}).get("stage_id")
    if stage_id is not None:
        fields["stage_id"] = stage_id
    output_digest = output_digest or job.get("output_digest")
    if output_digest is not None:
        fields["output_digest"] = output_digest
    attempt_id = attempt_id or job.get("claim") or job.get("handoff_id")
    if attempt_id is not None:
        fields["attempt_id"] = attempt_id
    if goal_id is not None and goal_revision is not None:
        fields.update(goal_id=goal_id, goal_revision=goal_revision)
    if goal_revisions:
        fields["goal_revisions"] = goal_revisions
    if expected is not None:
        fields["expected"] = expected
    if actual is not None:
        fields["actual"] = actual
    if failure_code is not None:
        fields["failure_code"] = failure_code
    if elapsed_s is not None:
        fields["elapsed_s"] = elapsed_s
    if reported_status is not None:
        fields["reported_status"] = reported_status
    if reused_from is not None:
        fields["reused_from"] = reused_from
    conditions = (job.get("request") or {}).get("conditions")
    if isinstance(conditions, dict) and isinstance(conditions.get("exposure_scope"), dict):
        scope = conditions["exposure_scope"]
        if scope.get("operation") == job["operation"] and scope.get("discipline") == conditions.get("domain"):
            fields["scope_digest"] = digest(scope)
            # A stage revision can name a document rather than a code commit.
            # Only a clean checkout for the explicitly tracked component proves the code version.
            component = scope.get("component")
            if isinstance(component, str) and component and not component.startswith(("-", "/", ":")):
                try:
                    from . import dreamon
                    if (project_file(store, component).is_file()
                            and dreamon.git(store, "ls-files", "--error-unmatch", "--", component).returncode == 0
                            and dreamon.git(store, "diff", "--quiet", "HEAD", "--", component).returncode == 0):
                        revision = dreamon.git(store, "rev-parse", "--verify", "HEAD")
                        if revision.returncode == 0:
                            fields["artifact_revision"] = revision.stdout.strip()
                except (OSError, ValueError):
                    pass
    refs = job.get("operation_incident_refs", {})
    retry_of = refs.get("failure_event_id")
    if retry_of:
        fields["retry_of"] = retry_of
    from .failure_observation import append_operation

    fields["channel"] = "effect" if job.get("effect_check") else "activity"
    event_id = append_operation(store, fields)
    if event_id:
        links = dict(refs)
        if status in {"FAILED", "BLOCKED", "INTERRUPTED", "QUARANTINED", "NO_EFFECT", "UNKNOWN"}:
            links.setdefault("failure_event_id", event_id)
            if isinstance(job.get("recovery_reference"), dict):
                job["recovery_reference"].setdefault("failure_event_id", event_id)
        if retry_of and status == "VERIFIED":
            links["recovery_event_id"] = event_id
        links["last_event_id"] = event_id
        job["operation_incident_refs"] = links
    return event_id


def keep_failed_attempt(job, failure_code):
    """Keep the cause of a failed attempt, so a later repair of the same request cannot erase it."""
    job["failed_attempts"] = [*job.get("failed_attempts", ()), dict(
        status=job["status"], failure_code=failure_code, gap=job.get("gap"), time=time.time())]


def persist_prepare_blocked(store, state, job, previous):
    """Persist a blocked prepare transition once, retaining its incident links."""
    if previous and previous.get("operation_incident_refs"):
        job["operation_incident_refs"] = dict(previous["operation_incident_refs"])
    if previous and previous.get("failed_attempts"):
        job["failed_attempts"] = previous["failed_attempts"]
    state["jobs"][job["request_id"]] = job
    if previous and previous.get("status") == "BLOCKED" and previous.get("gap") == job.get("gap"):
        return job
    keep_failed_attempt(job, "prepare_blocked")
    operation_incident(
            store, job, "BLOCKED",
            attempt_id=digest([store.key, job["request_id"], job["prepared_at"]]),
            expected="PENDING", actual="BLOCKED", failure_code="prepare_blocked",
            **operation_goal_fields(store, state, job["request_id"]),
        )
    return job


def goal_request_pin_matches(ref, job):
    return (ref.get("request_id") == job.get("request_id")
            and ref.get("operation") == job.get("operation")
            and ref.get("input_digest") == job.get("input_digest")
            and job.get("request") is not None
            and ref.get("request_digest") == digest(job["request"])
            and (ref.get("stage_id") is None or ref["stage_id"] == (job.get("stage_ref") or {}).get("stage_id")))


def _request_goals(store, state, request_id):
    """Find owning goals so the scheduler can check every reference, including stale ones."""
    return [goal for goal in state.get("decision_goals", {}).values()
            if goal.get("status") == "ACTIVE" and goal.get("session") == store.session
            and goal.get("project") == store.key and goal.get("actor") == store.actor
            and any(ref.get("request_id") == request_id for ref in goal.get("request_refs", ()))]


def eligible_receipt_goals(store, state, job):
    if not job:
        return []
    return [goal for goal in _request_goals(store, state, job.get("request_id"))
            if job.get("operation") in goal.get("permitted_operations", ())
            and any(goal_request_pin_matches(ref, job) for ref in goal.get("request_refs", ()))]


SAME_PINS = "it has the same method, input, conditions and artifact pins"
PROJECT_CHOICE = "the project selects its result"


def choose_receipt(store, state, job, selected, reason, *, projection=None, consumer=None):
    """Record a selection and the pinned consumers it could serve."""
    goals = eligible_receipt_goals(store, state, job)
    used = (next((goal for goal in goals if (goal["goal_id"], goal["revision"]) == tuple(consumer[:2])), None)
            if consumer else goals[0] if len(goals) == 1 else None)
    return record_selection(store, state, job, selected, reason, projection=projection, goal=used,
                            eligible_consumers={goal["goal_id"]: goal["revision"] for goal in goals})


def operation_goal_fields(store, state, request_id, guard=None):
    matches = eligible_receipt_goals(store, state, state.get("jobs", {}).get(request_id))
    if len(matches) > 1:
        return dict(goal_revisions={row["goal_id"]: row["revision"] for row in matches})
    if guard:
        return dict(goal_id=guard[0], goal_revision=guard[1])
    if len(matches) == 1:
        return dict(goal_id=matches[0]["goal_id"], goal_revision=matches[0]["revision"])
    return {}


def route(role, mode, *, store=None, state=None, detail="full"):
    if detail == "compact":
        selected = routing_decision(
            "route", "select role" if mode == "wait" else "prepare engineering guidance", mode,
            "none" if mode == "wait" else "review scope", "explicit-role-route",
            "Acknowledge this role and wait." if mode == "wait" else "Read the required referenced procedure sections.",
            owner=role,
        )
        return compact_route(selected, store=store, state=state)
    # TODO: the code after this check must handle the missing value
    check_warning(detail == "full", "unknown route detail")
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


# A text with an absolute path, an address, a control character or a protected word stays out of a reply.
# The commands `/eng_sk_*` are no path.
UNSAFE_REASON = re.compile(r"(?i)[\x00-\x1f\x7f]|://|\bfile:\S|\S@\S|\\|(?<![\w.)\]])(?:~?/(?!eng_sk_)(?=\S)|[a-z]:/)"
                           r"|\b(?:token|password|secret|credential|bearer|private key)\b")


# The parts of a readable name: a word, a capital abbreviation, a number, or a short code such as v2, L10 or 04a.
READABLE_PART = re.compile(r"[A-Z]?[a-z]+|[A-Z]{1,8}|\d{1,8}|[A-Za-z]{1,3}\d{1,4}[A-Za-z]?|\d{1,4}[A-Za-z]{1,3}")


def readable_name(word):
    """True for a name of short readable parts, for example `load-case_2026-table-04a`. A key is one run of characters."""
    parts = [part for part in re.split(r"[-_/]", word) if part]
    return len(parts) > 1 and any(re.fullmatch(r"[A-Z]?[a-z]{3,}", part) for part in parts) and all(
        len(part) < 24 and READABLE_PART.fullmatch(part) for part in parts)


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
        "timeouterror": "A time limit ended the operation.",
        "procedurenotrun": "The host did not run the procedure to its end.",
    }.get(failure_code, "The requested operation could not continue.")
    reason = str(error).strip()
    if isinstance(error, KeyError) and reason:
        reason = f"{fallback.rstrip('.')}: {reason.strip(chr(39))}."
    # A long run of characters with a digit or an upper-case letter can be a key. A name of readable parts is none, and the
    # digest of an output file is none.
    shown = (operation, request_id, getattr(error, "handoff_id", None))
    opaque = any(re.search(r"[A-Z0-9]", word) and word not in shown and not readable_name(word)
                 for word in re.findall(r"(?<![A-Za-z0-9])(?!(?<=previous_digest )[0-9a-f]{64}(?![A-Za-z0-9_+/=-]))"
                                        r"[A-Za-z0-9_+/=-]{24,}(?![A-Za-z0-9])", reason))
    reason = reason if reason and not UNSAFE_REASON.search(reason) and not ACCESS_VALUE.search(reason) and not opaque else fallback
    # Keep a known revision-change diagnosis when a surrounding locator or
    # source detail makes the full exception unsuitable for display.
    known = re.search(r"(?i)\binput revision changed\b|^required knowledge changed\b|^request ID conflict\b", str(error))
    if reason == fallback and known:
        reason = known.group() if known.group().startswith("request") else known.group().lower()
    result = dict(status="BLOCKED", failure_code=failure_code, reason=reason)
    if getattr(error, "open_effects", None):
        result["open_effects"] = error.open_effects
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


# Discovery terms never change a source, an identity, or a typed quantity.
# Keep decimal punctuation and case-sensitive symbols intact when deciding
# whether a project passage applies to the question.
_SYMBOL = re.compile(r"(?:[qryzafpnµμmkMGTPEZYRQhdc]|da)?(?:Ω|ohm|Ohm|V|A|W|Hz|J|F|H|Pa|N|K|T|C|S|m|g|s|L|mol|cd)")
_HAN = re.compile(r"([\u3400-\u4dbf\u4e00-\u9fff])")


def discovery_terms(value):
    normalized = _HAN.sub(r" \1 ", unicodedata.normalize("NFC", value))
    for token in re.findall(r"[+-]?\d+(?:[.,]\d+)?(?:[eE][+-]?\d+)?|[^\W_]+", normalized):
        yield token if _SYMBOL.fullmatch(token) else prose_key(token)


def has_phrase(value, phrase):
    words = " ".join(discovery_terms(value))
    needle = " ".join(discovery_terms(phrase))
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


def synonym_inputs(spec):
    """Return ordered search terms, separate source objects and input diagnostics."""
    entries, gaps, notices = [], [], []
    pin_fields = ("id", "revision", "sha256", "locator")
    if "synonym" in spec:
        entries.append(("synonym", spec["synonym"]))
    if "synonyms" in spec:
        collection = spec["synonyms"]
        if isinstance(collection, list):
            entries.extend((f"synonyms[{index}]", entry) for index, entry in enumerate(collection))
        else:
            gaps.append(dict(path="synonyms", reason="expected an array"))
    terms = {}
    for path, entry in entries:
        if not isinstance(entry, dict):
            gaps.append(dict(path=path, reason="expected an object"))
            continue
        value = entry.get("term")
        try:
            term = text(value)
        except ValueError:
            gaps.append(dict(path=f"{path}.term", reason="expected nonempty text"))
            continue
        pins = terms.setdefault(term, [])
        pin = entry.get("pin")
        if "pin" in entry and not isinstance(pin, dict):
            notices.append(dict(path=f"{path}.pin", reason="expected an object"))
        source = {}
        if isinstance(pin, dict):
            for key in pin_fields:
                if key not in pin:
                    continue
                value = pin[key]
                try:
                    value = value if key == "revision" and type(value) is int else text(value)
                    require(key != "sha256" or re.fullmatch(r"[a-fA-F0-9]{64}", value),
                            "expected 64 hexadecimal characters")
                    source[key] = value
                except ValueError:
                    notices.append(dict(path=f"{path}.pin.{key}", reason="invalid source field"))
            if source and source not in pins:
                pins.append(source)
        missing = [key for key in pin_fields if key not in source]
        if missing:
            notices.append(dict(path=f"{path}.pin", missing_fields=missing))
    return terms, gaps, notices


def requirement_phases(spec, synonyms=None, *, compare_phrases=False):
    """Yield authored and pinned methods in retrieval order."""
    record_id = spec.get("record_id")
    term = spec.get("term")
    if record_id:
        yield "exact-id", text(record_id, strict=True), record_id
    aliases = spec.get("exact_aliases", [])
    require(isinstance(aliases, list) and all(text(alias) for alias in aliases), "expected a list of authored aliases")
    for alias in dict.fromkeys([*aliases, *([term] if term and not record_id else [])]):
        yield "authored-alias", text(alias), None
    related = spec.get("related_terms", [])
    require(isinstance(related, list), "expected a list of related terms")
    related = list(dict.fromkeys(text(item) for item in related))
    for related_term in related:
        if related_term != term and related_term not in aliases and related_term != record_id:
            yield "related-term", related_term, None
    if synonyms is None:
        synonyms, _, _ = synonym_inputs(spec)
    for synonym, pins in synonyms.items():
        complete = any(pin.get("id") and (pin.get("revision") is not None or pin.get("sha256"))
                       and pin.get("locator") for pin in pins)
        yield "pinned-synonym" if complete else "synonym", synonym, None
    phrases = [text(term)] if term else []
    if compare_phrases:
        phrases.extend([*aliases, *related, *synonyms])
    for phrase in dict.fromkeys(phrases):
        yield "fts", phrase, None
    bibliography = spec.get("bibliography", [])
    require(isinstance(bibliography, list) and all(text(key) for key in bibliography),
            "expected a list of bibliography IDs")
    check_warning(not spec.get("require_bibliography") or bibliography,
                  "required bibliography needs at least one source ID")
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
        args.update(limit=0, record_id=ident)  # the complete text
    reply = call(None, tool, args)
    require(reply.get("kb", kb) == kb and reply.get("source_revision") == source_revision,
            "exact read lacks the matching source revision")
    record = reply["result"]
    source = record
    record_digests, states = [reply.get("record_sha256")], [reply.get("record_state")]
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
        record_digests.append(reply.get("record_sha256"))
        states.append(reply.get("record_state"))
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
        "quantity", "unit", "conditions",
    }, "unsupported applicability field")
    observed = dict(primary, source_revision=source_revision, access=primary.get("access_scope"))
    if "datum" not in observed and isinstance(primary.get("conditions"), dict):
        observed["datum"] = primary["conditions"].get("datum")
    if "unit" not in observed:
        observed["unit"] = primary.get("units")
    for key, value in expected.items():
        require(value is not None, f"expected applicability value unavailable: {key}")
        if observed.get(key) != value:
            raise ProvisionExcluded(f"incompatible {key}" if observed.get(key) is not None else
                                    f"incompatible {key}: the record states no {'access_scope' if key == 'access' else key}")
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
    content_field = next((key for key in (
        "indexed_paraphrase", "text", "passage_text", "span_text", "statement_text", "content", "segments",
    ) if primary.get(key)), None)
    content = primary.get(content_field)
    if kind == "discovery":
        edition = edition or record.get("edition", {}).get("edition_id")
        locator = locator or record.get("source", {}).get("locator")
    require(edition and locator and content, "exact source lacks an edition, locator or readable provision")
    result = dict(pin=dict(kb=kb, kind=kind, id=ident, revision=hit["revision"],
                           source_revision=source_revision, edition_id=edition, locator=locator),
                  content=content, content_sha256=digest(content), content_field=content_field)
    if all(record_digests):
        # A linked statement gives the text of a passage, so its record belongs to the provision.
        result["record_sha256"] = record_digests[0] if len(record_digests) == 1 else digest(record_digests)
    if any(states):
        result["record_state"] = states[0] if len(states) == 1 else states
    publication = {key: primary[key] for key in ("document_id", "title", "issuer") if primary.get(key)}
    if publication:
        result["publication"] = publication
    if content_field == "indexed_paraphrase":
        result["original_fields"] = {key: primary[key] for key in (
            "text", "passage_text", "span_text", "statement_text") if primary.get(key)}
    if provision_pin is not None:
        result.update(provision_pin=provision_pin, text_scope="linked-statement")
    if kind == "discovery":
        result["exact_lookup"] = recall_metadata(args, ("source_id", "edition_id", "page"))
    if spec.get("claim_field"):
        key = text(spec["claim_field"])
        require(primary.get(key) is not None, f"exact provision lacks claim field {key}")
        result["claim"] = primary[key]
        if type(primary[key]) in (int, float) and observed.get("unit"):
            result["unit"] = observed["unit"]
    return result


def claim_relation(first, other):
    """Compare two claims: equal, different, dimension (their units measure two quantities) or unit (one states none).

    Two numbers convert to one unit. Each other value needs the exact same content.
    """
    from .reporting import comparison_value, values_agree

    if any(type(row["claim"]) not in (int, float) for row in (first, other)):
        return "equal" if digest(first["claim"]) == digest(other["claim"]) else "different"
    if (first.get("unit") is None) != (other.get("unit") is None):
        return "unit"
    if first.get("unit") is None:
        return "equal" if first["claim"] == other["claim"] else "different"
    pair = [dict(value=row["claim"], unit=row["unit"]) for row in (first, other)]
    if comparison_value(pair[0])[0] != comparison_value(pair[1])[0]:
        return "dimension"
    return "equal" if values_agree(*pair) else "different"


def claim_label(row):
    return f"{json.dumps(row['claim'], ensure_ascii=False)} {row.get('unit') or '(no unit stated)'}" if type(
        row["claim"]) in (int, float) else json.dumps(row["claim"], ensure_ascii=False)


def required_result(receipt, spec, reason):
    claims = [row for row in receipt["provisions"] if "claim" in row]
    relations = [(claim_relation(first, other), first, other)
                 for index, first in enumerate(claims) for other in claims[index + 1:]]
    for name, detail in (("different", ""), ("dimension", "; the units measure two quantities")):
        for relation, first, other in relations:
            if relation == name:
                return dict(receipt, status="CONFLICT", reason=f"contradictory applicable provisions: "
                                                               f"{claim_label(first)} and {claim_label(other)}{detail}")
    for relation, first, other in relations:
        if relation == "unit":
            return dict(receipt, status="UNKNOWN", reason=f"the provisions {claim_label(first)} and {claim_label(other)} "
                                                          "cannot be compared: one of them states no unit")
    if "expected_claim" in spec:
        if not claims:
            return dict(receipt, reason="verified provision lacks the registered claim field")
        # A matching unit is the unit of the expectation: each accepted provision has it.
        expected = dict(claim=spec["expected_claim"], unit=spec.get("expected_unit", spec.get("matching", {}).get("unit")))
        relation = claim_relation(expected, claims[0])
        if relation == "unit":
            return dict(receipt, status="UNKNOWN", reason=f"the registered expectation {claim_label(expected)} and the "
                                                          f"verified claim {claim_label(claims[0])} cannot be compared: "
                                                          "one of them states no unit")
        if relation == "dimension":
            return dict(receipt, status="CONFLICT", reason=f"the units of the registered expectation {claim_label(expected)} "
                                                           f"and of the verified claim {claim_label(claims[0])} measure two quantities")
        if relation == "different":
            return dict(receipt, status="FAIL", reason="verified claim differs from the registered expectation")
    return dict(receipt, status="PASS", reason=reason)


def lookup_identity(method, arguments, exact_id):
    """Identify a search phase independently of source attribution, page and reply budget."""
    method = "synonym" if method == "pinned-synonym" else method
    query = {key: value for key, value in arguments.items() if key not in {"offset", "snapshot", "reply_bytes"}}
    return digest([method, query, exact_id])


def recall_required_item(call, identity, spec, aliases, prior=(), shared_call=None, prior_lookup=None,
                         *, inventory_unread=(), inventory_coverage=None):
    receipt = dict(id=identity, status="UNKNOWN", attempts=[], provisions=[], rejected=[])
    if spec is None:
        return dict(receipt, reason="required evidence specification unavailable")
    require(type(spec) is dict and spec.get("kind") in PROVISION_TOOLS, "expected a supported exact evidence kind")
    synonym_terms, synonym_gaps, synonym_notices = synonym_inputs(spec)
    if synonym_notices:
        receipt["synonym_metadata_notices"] = synonym_notices
    requested_kb = text(spec["kb"])
    alias_map = spec.get("alias_map", {})
    require(type(alias_map) is dict, "alias_map must be an explicit mapping")
    require(all(isinstance(key, str) and isinstance(value, str) for key, value in alias_map.items()),
            "alias_map entries must map alias strings to alias strings")
    alias_map = {text(key): text(value) for key, value in alias_map.items()}
    kb = alias_map.get(requested_kb, requested_kb)
    resolved_spec = dict(spec, kb=kb)
    if kb in inventory_unread:
        coverage = inventory_coverage or {}
        if kb in coverage.get("stale_aliases", ()):
            return dict(receipt, reason=f"inventory source changed: {kb}", lookup_status="alias_stale",
                        requested_alias=requested_kb, selected_alias=kb,
                        restart_lookup=coverage.get("restart_lookup"))
        return dict(receipt, reason=f"compact inventory did not return this required alias: {kb}",
                    lookup_status="alias_unprobed", requested_alias=requested_kb, selected_alias=kb,
                    next_lookup=coverage.get("next_lookup"), restart_lookup=coverage.get("restart_lookup"))
    if kb not in aliases:
        return dict(receipt, reason=f"source unavailable or unpinned: {kb}", lookup_status="alias_unavailable",
                    requested_alias=requested_kb,
                    next_lookup=dict(tool="list_kbs", arguments=dict(detail="references", aliases=[kb])))
    if kb != requested_kb:
        receipt["alias_mapping"] = dict(requested=requested_kb, selected=kb, explicit=True)
    allowed = aliases.get(kb, {})
    if allowed.get("availability") != "available" or not allowed.get("revision"):
        cause = source_cause(allowed)
        return dict(receipt, reason=f"source unavailable or unpinned: {kb}" + (f": {cause}" if cause else ""),
                    next_lookup=dict(tool="list_kbs", arguments=dict(detail="references", aliases=[kb])))
    allowed_revision = allowed["revision"]
    seen, verified_prior = {}, {}
    for item in prior:
        pin = item["pin"]
        if (item["obligation"] != identity or pin["source_revision"] != allowed_revision
                or pin.get("kb") != kb or pin.get("kind") != spec["kind"]):
            continue
        if spec.get("record_id") and pin["id"] != spec["record_id"] and not item.get("same_request"):
            continue
        try:
            hit = dict(pin, metadata=recall_metadata(pin, ("edition_id", "locator")))
            if pin["kind"] == "discovery":
                require(item.get("exact_lookup", {}).get("source_id"), "prior discovery source is unavailable")
                hit["expand"] = {"arguments": item["exact_lookup"]}
            provision = read_provision(shared_call or call, hit, resolved_spec, allowed_revision)
            require(provision["pin"] == pin and provision["content_sha256"] == item["content_sha256"]
                    and provision.get("provision_pin") == item.get("provision_pin"),
                    "prior evidence locator, edition or provision changed")
            require(item.get("verification_digest", digest(provision)) == digest(provision),
                    "prior evidence changed")
        except CATALOGUE_ERRORS:
            continue
        key = (pin["kb"], pin["kind"], pin["id"], pin.get("revision"))
        seen[key] = provision
        verified_prior[digest(provision)] = provision
    require_bibliography = spec.get("require_bibliography") is True
    record_id = spec.get("record_id")
    revision = spec.get("revision")
    bibliography = list(dict.fromkeys(spec.get("bibliography", [])))
    pinned_resource = spec["kind"] == "resource" and record_id is not None and type(revision) is int and revision > 0
    direct_provision, direct_gap = None, None
    if pinned_resource:
        hit = dict(kb=kb, kind="resource", id=text(record_id, strict=True), revision=revision,
                   source_revision=allowed["revision"])
        attempt = dict(method="pinned-exact", operation="read_provision", arguments=hit,
                       read_provisions=0)
        receipt["attempts"].append(attempt)
        try:
            provision = read_provision(shared_call or call, hit, resolved_spec, allowed["revision"])
        except CATALOGUE_ERRORS as error:
            attempt.update(failure_code="exact-provision-read-failed", observed=type(error).__name__,
                           reason=str(error))
            receipt["rejected"].append(dict(identity=(kb, "resource", text(record_id, strict=True), revision),
                                             operation="read_provision", failed_step="pinned-exact-read",
                                             failure_code="exact-provision-read-failed",
                                             expected="applicable exact provision", observed=type(error).__name__,
                                             locator=recall_metadata(hit, ("kb", "kind", "id", "revision")),
                                             reason=str(error)))
            direct_gap = dict(method="pinned-exact", term=record_id, reason="pinned exact provision read failed",
                              source_revision=allowed_revision,
                              next_lookup=dict(tool="get", arguments=dict(
                                  kb=kb, id=record_id, rev=revision, source_revision=allowed_revision)))
            if not bibliography and not require_bibliography:
                return dict(receipt, reason=direct_gap["reason"], next_lookup=direct_gap["next_lookup"],
                            contradiction_coverage="OPEN", phases_incomplete=[direct_gap])
        else:
            attempt["read_provisions"] = 1
            direct_provision = provision
            if not bibliography and not require_bibliography:
                receipt.update(provisions=[provision], contradiction_coverage="COMPLETE")
                return required_result(receipt, spec, "pinned exact provision verified")
    follow_pages = spec.get("discovery_leads") or spec.get("follow_pages")
    if (verified_prior and record_id and not bibliography and not synonym_gaps
            and not any(spec.get(field) for field in ("term", "exact_aliases", "related_terms"))
            and not synonym_terms and not require_bibliography
            and all(row["pin"]["id"] == record_id for row in verified_prior.values())):
        receipt.update(provisions=list(verified_prior.values()), contradiction_coverage="COMPLETE",
                       attempts=[dict(method="verified-prior-exact", read_provisions=len(verified_prior))])
        return required_result(receipt, spec, "prior exact provision reverified")

    receipt["searches"] = []
    eligible, found_bibliography = {}, set()
    not_run, incomplete = [], [dict(method="synonym", **gap) for gap in synonym_gaps]
    if pinned_resource:
        incomplete = [direct_gap] if direct_gap else []
        if direct_provision:
            eligible[(kb, spec["kind"], record_id, revision)] = direct_provision
            seen[(kb, spec["kind"], record_id, revision)] = direct_provision
            if record_id in bibliography:
                found_bibliography.add(record_id)
    source_gap = None
    prior_searches = (prior_lookup or {}).get("searches", ())
    prior_searches = {
        lookup_identity(row["method"], row["arguments"], row.get("exact_id")): row
        for row in prior_searches if row.get("source_revision") == allowed_revision
    }

    def attribute(provisions, association):
        for provision in provisions:
            pin = provision["pin"]
            key = (pin["kb"], pin["kind"], pin["id"], pin["revision"])
            row = eligible.setdefault(key, dict(provision))
            matches = row.setdefault("matched_terms", [])
            if association not in matches:
                matches.append(association)
            if pin["id"] in bibliography:
                found_bibliography.add(pin["id"])

    def settled(value):
        value = dict(value, contradiction_coverage="OPEN" if not_run or incomplete else "COMPLETE",
                     **(dict(phases_not_run=not_run) if not_run else {}),
                     **(dict(phases_incomplete=incomplete) if incomplete else {}))
        if value["status"] == "UNKNOWN" and value["provisions"]:
            known = required_result(value, spec, value.get("reason"))
            if known["status"] == "CONFLICT":
                return known
        return value

    for method, term, exact in requirement_phases(spec, synonym_terms, compare_phrases=True):
        if pinned_resource and method != "bibliography":
            continue
        if (record_id and spec.get("discovery_leads") and not require_bibliography
                and not spec.get("compare_related") and method != "bibliography"
                and any(row["pin"]["id"] == record_id for row in eligible.values())):
            continue
        query = dict(detail="references", sources=[kb], term=term, kind=spec["kind"],
                     mode="phrase" if method == "fts" else "exact", page_size=10, reply_bytes=0)
        if source_gap:
            not_run.append(dict(method=method, term=term, arguments=query, source_revision=allowed_revision,
                                reason=source_gap))
            continue
        association = dict(method=method, term=term, mode=query["mode"])
        if term in synonym_terms:
            pins = synonym_terms[term]
            association["synonym_pins"] = pins
            if len(pins) == 1:
                association["synonym_pin"] = pins[0]
        if method not in {"exact-id", "bibliography"}:
            association["term_roles"] = [
                role for role, applies in (
                    ("primary", term == spec.get("term")),
                    ("exact-alias", term in spec.get("exact_aliases", ())),
                    ("related-term", term in spec.get("related_terms", ())),
                    ("synonym", term in synonym_terms),
                ) if applies
            ]
        saved = prior_searches.get(lookup_identity(method, query, exact), {})
        keys = saved.get("provision_digests", ())
        if any(key not in verified_prior for key in keys):
            saved, keys = {}, ()
        if saved.get("coverage_complete"):
            receipt["searches"].append(dict(saved, method=method, attribution=association))
            attribute((verified_prior[key] for key in keys), association)
            continue
        args = dict(query)
        cursor = saved.get("cursor")
        if cursor:
            args.update(cursor)
        hits_read = {key: verified_prior[key] for key in keys} if cursor else {}
        seen_pages = set(saved.get("page_signatures", ())) if cursor else set()
        query_has_gap = False
        state = dict(method=method, arguments=query, exact_id=exact, source_revision=allowed_revision,
                     attribution=association,
                     coverage_complete=False)
        if cursor:
            state.update(cursor=cursor, cursor_page=saved["cursor_page"])

        def phase_gap(reason, lookup, **fields):
            nonlocal query_has_gap
            query_has_gap = True
            incomplete.append(dict(method=method, term=term, arguments=dict(args),
                                   source_revision=allowed_revision, reason=reason,
                                   next_lookup=lookup, **fields))

        while True:
            attempt = dict(method=method, arguments=args, page={}, sources=[], matches=0, read_provisions=0,
                           coverage_complete=False)
            if cursor:
                attempt["continued_from"] = prior_lookup.get("request_id")
            if term in synonym_terms:
                attempt.update({field: association[field] for field in ("synonym_pins", "synonym_pin")
                                if field in association})
            receipt["attempts"].append(attempt)
            restart = False
            try:
                response = (shared_call or call)(None, "search_kbs", args)
                require(isinstance(response, dict) and isinstance(response.get("page"), dict),
                        "expected an evidence search page")
                page, sources = response["page"], response.get("sources", [])
                hits = response.get("matches", [])
                require(isinstance(sources, list) and all(isinstance(row, dict) for row in sources)
                        and isinstance(hits, list) and all(isinstance(hit, dict) for hit in hits),
                        "expected evidence sources and matches")
                attempt.update(page=page, sources=sources, matches=len(hits), outcome=response.get("outcome"))
                observed = next((row for row in sources if row.get("kb") == kb), {})
                if (observed.get("revision") != allowed_revision
                        or observed.get("availability") in {"denied", "unavailable"}
                        or observed.get("outcome") in {"denied", "unavailable"}):
                    source_gap = response.get("diagnostic") or f"source coverage lost: {kb}"
                    failure_code = ("source-revision-changed" if observed.get("revision") != allowed_revision
                                    else "source-coverage-incomplete")
                    attempt["failure"] = dict(operation="search_kbs", failed_step="source-revision-check",
                                              failure_code=failure_code, expected=allowed_revision,
                                              actual=observed.get("revision"))
                    phase_gap(source_gap, response.get("next_lookup") or dict(
                        tool="list_kbs", arguments=dict(detail="references", aliases=[kb])),
                        blocked_reference=response.get("blocked_reference"))
                    break
                offset = args.get("offset", 0)
                valid_page = (type(page.get("offset")) is int and page["offset"] == offset
                              and isinstance(page.get("snapshot"), str) and page["snapshot"]
                              and ("snapshot" not in args or page["snapshot"] == args["snapshot"])
                              and type(page.get("has_more")) is bool)
                if cursor and page.get("snapshot") != args.get("snapshot"):
                    restart = True
                    attempt["failure"] = dict(failure_code="saved-snapshot-changed", reason="restart at offset 0")
                elif not valid_page:
                    phase_gap("evidence page offset, snapshot or completion state differs" if follow_pages else
                              "applicable source coverage is incomplete",
                              dict(tool="search_kbs", arguments=args), page=page)
                    break
                else:
                    source_complete = str(observed.get("outcome", "")).startswith("complete")
                    page_complete = response.get("outcome") == "complete" and source_complete
                    if not page_complete:
                        reason = f"source coverage incomplete: {kb}" if not source_complete else "applicable source coverage is incomplete"
                        phase_gap(reason, response.get("next_lookup") or dict(tool="search_kbs", arguments=args), page=page)
                    page_key = digest(sorted({digest([hit["kb"], hit["kind"], hit["id"], hit["revision"]])
                                              for hit in hits}))
                    if hits and page_key in seen_pages:
                        phase_gap("catalogue repeated the same references at another offset",
                                  dict(tool="search_kbs", arguments=query), page=page)
                        state.pop("cursor", None)
                        state.pop("cursor_page", None)
                        break
                    if hits:
                        seen_pages.add(page_key)
                    for hit in hits:
                        if exact and hit["id"] != exact:
                            continue
                        if hit.get("source_revision") != allowed_revision:
                            phase_gap("reference source revision differs",
                                      dict(tool="search_kbs", arguments=query), record=hit["id"], page=page)
                            continue
                        key = (hit["kb"], hit["kind"], hit["id"], hit["revision"])
                        if key not in seen:
                            try:
                                seen[key] = read_provision(shared_call or call, hit, resolved_spec, allowed_revision)
                                attempt["read_provisions"] += 1
                            except CATALOGUE_ERRORS as error:
                                seen[key] = error
                                receipt["rejected"].append(dict(
                                    identity=key, operation="read_provision", failed_step="exact-source-validation",
                                    failure_code="explicit-incompatibility" if isinstance(error, ProvisionExcluded)
                                    else "unclassified-provision-read-error", expected="applicable exact provision",
                                    observed=type(error).__name__,
                                    locator=recall_metadata(hit, ("kb", "kind", "id", "revision", "edition_id", "locator")),
                                    reason=str(error)))
                        provision = seen[key]
                        if isinstance(provision, ProvisionExcluded):
                            continue
                        if isinstance(provision, Exception):
                            exact_args = dict(kb=key[0], id=key[2], source_revision=allowed_revision)
                            if key[1] == "resource":
                                exact_args["rev"] = key[3]
                            phase_gap("applicable source coverage is incomplete",
                                      dict(tool=PROVISION_TOOLS[key[1]], arguments=exact_args),
                                      record=key[2], page=page)
                        else:
                            hits_read[digest(provision)] = provision
                    state.pop("cursor", None)
                    state.pop("cursor_page", None)
                    if not page["has_more"]:
                        attempt["coverage_complete"] = state["coverage_complete"] = not query_has_gap
                        break
                    if not page_complete:
                        break
                    following = page.get("next_offset")
                    advances = type(following) is int and following > offset
                    if advances and not query_has_gap:
                        state["cursor"] = dict(offset=following, snapshot=page["snapshot"])
                        state["cursor_page"] = page
                        if "reply_bytes" in args:
                            state["cursor"]["reply_bytes"] = args["reply_bytes"]
                    if advances and follow_pages:
                        args = dict(args, offset=following, snapshot=page["snapshot"])
                        cursor = None
                        continue
                    continuation = dict(query, **state.get("cursor", {}))
                    phase_gap("applicable source coverage is incomplete",
                              dict(tool="search_kbs", arguments=continuation), page=page)
                    break
            except CATALOGUE_ERRORS as error:
                message = str(error).lower()
                restart = bool(cursor and "snapshot" in message and
                               ("changed" in message or "mismatch" in message))
                attempt.update(outcome="failed", failure=dict(
                    operation="search_kbs", failed_step="search-page-read", failure_code="catalogue-read-failed",
                    expected="search page and source states", actual=type(error).__name__, reason=str(error)))
                if not restart:
                    phase_gap("catalogue search read failed", dict(tool="search_kbs", arguments=args))
                    if cursor:
                        state["cursor"] = cursor
                    break
            if restart:
                cursor = None
                args = dict(query)
                state.pop("cursor", None)
                state.pop("cursor_page", None)
                hits_read.clear()
                seen_pages.clear()
        if query_has_gap and not state.get("cursor"):
            state["coverage_complete"] = False
        state.update(provision_digests=list(hits_read), page_signatures=sorted(seen_pages))
        receipt["searches"].append(state)
        attribute(hits_read.values(), association)

    if source_gap:
        eligible.clear()
        receipt["searches"].clear()
    if not source_gap and not prior_searches and not pinned_resource:
        # Legacy receipts can contribute revalidated evidence. The current schedule
        # still runs every query whose coverage they cannot prove.
        for provision in verified_prior.values():
            pin = provision["pin"]
            eligible.setdefault((pin["kb"], pin["kind"], pin["id"], pin["revision"]), provision)
    receipt["provisions"] = list(eligible.values())
    if incomplete:
        next_lookup = next((row["next_lookup"] for row in incomplete if row.get("next_lookup")), None)
        blocked = next((row["blocked_reference"] for row in incomplete if row.get("blocked_reference")), None)
        return settled(dict(receipt, reason=incomplete[0]["reason"], next_lookup=next_lookup,
                            **(dict(blocked_reference=blocked) if blocked is not None else {})))
    if require_bibliography:
        if not bibliography:
            return dict(settled(dict(receipt, reason="required bibliography names no source ID")),
                        contradiction_coverage="OPEN")
        missing_bibliography = [identity for identity in bibliography if identity not in found_bibliography]
        if missing_bibliography:
            missing = missing_bibliography[0]
            return dict(settled(dict(receipt, reason=f"required bibliography provision unavailable: {missing}",
                                next_lookup=dict(tool="search_kbs", arguments=dict(
                                    detail="references", sources=[kb], term=text(missing), kind=spec["kind"],
                                    mode="exact", page_size=10)))), contradiction_coverage="OPEN")
    if eligible:
        return settled(required_result(receipt, spec, "all required bibliography provisions verified"
                                       if require_bibliography else "exact provision verified"))
    if receipt["searches"]:
        if spec.get("discovery_leads") and not record_id and spec["kind"] not in {"discovery", "resource"}:
            return recover_original(call, identity, spec, aliases, shared_call, receipt, prior_lookup or {})
        return settled(dict(receipt, status="ABSENT", reason="complete applicable lookup found no eligible provision"))
    return dict(receipt, reason="applicable source coverage is incomplete")


def recover_original(call, identity, spec, aliases, shared_call, receipt, prior_lookup):
    """Reuse the normal revision, paging and provision checks on each alternate route."""
    query = {key: spec[key] for key in ("kb", "term", "exact_aliases", "related_terms", "synonym", "synonyms", "as_of",
                                        "alias_map") if key in spec}
    receipt["recovery_lookups"] = {}

    def lookup(kind, **fields):
        scope = digest([kind, fields])
        previous = prior_lookup.get("recovery_lookups", {}).get(scope, {})
        row = recall_required_item(call, identity, dict(query, kind=kind, follow_pages=True, **fields),
                                   aliases, prior=previous.get("provisions", ()), shared_call=shared_call,
                                   prior_lookup=previous)
        receipt["attempts"].extend(row["attempts"])
        receipt["rejected"].extend(row["rejected"])
        receipt["recovery_lookups"][scope] = dict(
            searches=row.get("searches", ()),
            provisions=list(prior_evidence(dict(evidence=dict(required_evidence=[row])))),
        )
        for field in ("phases_not_run", "phases_incomplete"):
            if row.get(field):
                receipt.setdefault(field, []).extend(dict(gap, recovery_kind=kind, recovery_scope=scope)
                                                    for gap in row[field])
        if row.get("status") == "UNKNOWN" or row.get("contradiction_coverage") == "OPEN":
            receipt["contradiction_coverage"] = "OPEN"
        if row.get("next_lookup") and not receipt.get("next_lookup"):
            receipt["next_lookup"] = row["next_lookup"]
        return row

    discovery = lookup("discovery")
    if (discovery["status"] == "ABSENT" and spec.get("kind") == "statement"
            and spec.get("matching", {}).get("scope")):
        # Some catalogues contain original passages without a discovery record.
        passage = lookup("passage", matching=spec["matching"])
        if passage["status"] == "PASS":
            return dict(receipt, leads=passage["provisions"], permitted_use="method_only",
                        reason="direct passage inspected for method review only")
        return dict(receipt, status=passage["status"], reason=passage["reason"],
                    next_lookup=passage.get("next_lookup"))
    if discovery["status"] != "PASS" and not discovery["provisions"]:
        return dict(receipt, status=discovery["status"], reason=discovery["reason"],
                    next_lookup=discovery.get("next_lookup"))
    receipt["discovery_pins"] = [item["pin"] for item in discovery["provisions"]]
    receipt["source_ancestry"] = []
    originals, gaps = {}, []
    for discovered in discovery["provisions"]:
        pin = discovered["pin"]
        matching = dict(spec.get("matching", {}))
        location = {key: pin[key] for key in ("edition_id", "locator")}
        if any(matching.get(key, value) != value for key, value in location.items()):
            continue
        passage = lookup("passage", matching={**matching, **location})
        if passage["status"] != "PASS":
            gaps.append(dict(discovery_pin=pin, reason=passage["reason"],
                             next_lookup=passage.get("next_lookup")))
        for original in passage["provisions"]:
            # Multiple index records at one location may reproduce the same
            # text. Keep all provenance edges, but count the original once.
            original_key = digest([pin["kb"], pin["source_revision"], location,
                                   original["content_sha256"]])
            originals.setdefault(original_key, original)
            receipt["source_ancestry"].append(dict(
                discovery_pin=pin,
                discovery_lookup=discovered.get("exact_lookup"),
                original_pin=original["pin"], original_digest=original_key,
            ))
    if gaps:
        receipt["original_gaps"] = gaps
        receipt.setdefault("next_lookup", next((gap["next_lookup"] for gap in gaps if gap["next_lookup"]), None))
    if not originals:
        return dict(receipt, reason="discovery match lacks an applicable original passage",
                    missing_original=receipt["discovery_pins"])
    # The original is available for method review. It cannot discharge a
    # different registered obligation, including a dimension or a tolerance.
    return dict(receipt, leads=list(originals.values()), permitted_use="method_only",
                reason="original passage inspected for method review only")


def recall_required(call, contract, aliases, result, *, inventory_unread=()):
    inventory_unread = set(inventory_unread)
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
    # Refresh a missing explicitly requested alias once. Never expand the
    # authorized inventory or retry an explicit denial through another alias.
    requested = set(result.get("lookup", {}).get("sources", []))
    missing = set()
    for key in required:
        spec = specifications.get(key)
        if not isinstance(spec, dict) or not isinstance(spec.get("alias_map", {}), dict):
            continue
        kb = spec.get("kb")
        if isinstance(kb, str):
            target = spec.get("alias_map", {}).get(kb, kb)
            if (isinstance(target, str) and target in requested and target not in available
                    and text(target) not in inventory_unread):
                missing.add(target)
    if missing:
        args = dict(detail="references", aliases=sorted(missing), reply_bytes=0)
        recovery = result["inventory_recovery"] = dict(arguments=args, missing=sorted(missing), restored=[])
        try:
            query = args
            seen = set()
            while True:
                inventory = call(None, "list_kbs", query)
                listed = inventory["aliases"] if isinstance(inventory, dict) else inventory
                require(isinstance(listed, list), "invalid alias inventory")
                changed = ({alias for key in ("changed_during_call", "changed_after_an_earlier_page")
                            for alias in inventory.get(key, ()) if alias in missing}
                           if isinstance(inventory, dict) else set())
                if changed:
                    for target in changed:
                        available.pop(target, None)
                    inventory_unread.update(changed)
                    recovery["stale_aliases"] = sorted(changed)
                    recovery["restart_lookup"] = dict(tool="list_kbs", arguments=args)
                    break
                for row in listed:
                    if not isinstance(row, dict) or row.get("kb") not in missing:
                        continue
                    target = row["kb"]
                    require(target not in seen, "ambiguous alias inventory")
                    seen.add(target)
                    if row.get("availability") == "available" and row.get("revision"):
                        available[target] = row
                if not isinstance(inventory, dict):
                    break
                page = inventory.get("page") or {}
                offset, snapshot = page.get("next_offset"), page.get("snapshot")
                if inventory.get("diagnostic"):
                    recovery["diagnostic"] = inventory["diagnostic"]
                if offset is None:
                    if page.get("has_more"):
                        recovery["diagnostic"] = recovery.get("diagnostic", "inventory continuation unavailable")
                    else:
                        recovery.pop("next_lookup", None)
                    break
                require(snapshot and type(offset) is int and offset > query.get("offset", 0),
                        "inventory continuation did not advance")
                if query.get("snapshot"):
                    require(snapshot == query["snapshot"], "inventory snapshot mismatch")
                query = dict(args, offset=offset, snapshot=snapshot)
                recovery["next_lookup"] = dict(tool="list_kbs", arguments=query)
            recovery["restored"] = sorted(missing.intersection(available))
            result["aliases"] = list(available.values())
        except CATALOGUE_ERRORS as exc:
            recovery["failure"] = type(exc).__name__
            recovery["restored"] = sorted(missing.intersection(available))
            result["aliases"] = list(available.values())
        if recovery.get("failure") or recovery.get("diagnostic") or recovery.get("stale_aliases"):
            inventory_unread.update(missing - set(available))
            coverage = result.setdefault("inventory_coverage", {})
            for name in ("next_lookup", "restart_lookup", "stale_aliases"):
                if name in recovery:
                    coverage[name] = recovery[name]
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
            previous = prior_lookups.get(key, {})
            pins = [*contract.get("prior_evidence", ()), *previous.get("provisions", ())]
            records.append(recall_required_item(call, key, specifications.get(key), available,
                                                pins, shared_call, previous, inventory_unread=inventory_unread,
                                                inventory_coverage=result.get("inventory_coverage")))
        except CATALOGUE_ERRORS as error:
            records.append(dict(id=key, status="UNKNOWN", attempts=[], provisions=[], rejected=[], reason=str(error)))
    result["required_evidence"] = records
    result["supporting_evidence"] = [key for key in supporting if key not in required]
    result["missing_required_evidence"] = [row["id"] for row in result["required_evidence"]
                                           if row["status"] != "PASS"]
    states = {row["status"] for row in result["required_evidence"]}
    result["evidence_status"] = next((state for state in ("CONFLICT", "FAIL") if state in states),
                                     "UNKNOWN" if result["missing_required_evidence"] else "PASS")


def obligations_needed(contract):
    """Return True when the evidence of the contract must reach PASS."""
    return "evidence_requirements" in contract or contract.get("operation") in REVIEW_EVIDENCE


def evidence_needed(contract):
    """Return True when the result of the contract depends on a knowledge lookup."""
    return obligations_needed(contract) or any(
        contract.get(key) for key in ("resource", "require_search", "retrieval", "require_method"))


def missing_lookup(result, reason):
    """Record a lookup that the result does not need. The result stays, and the reply names the missing part."""
    result["evidence_status"] = "UNKNOWN"
    result["catalog_gaps"].append(reason)


def source_cause(row):
    """The cause that the server gives for an unavailable source, with the action that it names, or an empty text."""
    return "; ".join(str(row[key]) for key in ("reason", "action") if row.get(key)) if row.get("reason") else ""


def source_gap(name, aliases):
    row = next((row for row in aliases if row.get("kb") == name), dict(availability="absent"))
    cause = source_cause(row)
    return (f"knowledge source {name}: {row.get('availability', 'available')}{f' ({cause})' if cause else ''}. The result uses no record of it. The field data_root of the catalogue "
            "settings names the folder of the sources.")


def catalogue_evidence(call, contract, data, result, optional=False, *, follow_inventory=False):
    lookup = result["lookup"]
    retrieval = contract.get("retrieval")
    search_requested = ("evidence_requirements" not in contract and not contract.get("resource")
                        or contract.get("require_search") or retrieval)
    expand_inventory = follow_inventory

    def search(arguments):
        try:
            return call(None, "search_kbs", arguments)
        except CATALOGUE_ERRORS as exc:
            if optional:
                missing_lookup(result, f"knowledge search: {type(exc).__name__}: {exc}")
                if contract.get("require_search"):
                    result["catalog_gaps"].append(str(exc))
            else:
                result["catalog_gaps"].append(str(exc))
            result.setdefault("failed_searches", []).append(dict(
                arguments=arguments, failure=type(exc).__name__, reason=str(exc)))
            return dict(outcome="incomplete", sources=[], matches=[])

    inventory_query = dict(detail="references", aliases=lookup["sources"], reply_bytes=0)
    listed = call(None, "list_kbs", inventory_query)
    aliases = listed["aliases"] if isinstance(listed, dict) else listed
    require(isinstance(aliases, list) and all(isinstance(row, dict) for row in aliases),
            "invalid alias inventory")
    aliases = [row for row in aliases if row.get("kb") in lookup["sources"]]
    require(len(aliases) == len({row["kb"] for row in aliases}), "ambiguous alias inventory")
    result["aliases"] = aliases
    stale_aliases = set()

    def inventory_changes(reply):
        return {alias for key in ("changed_during_call", "changed_after_an_earlier_page")
                for alias in reply.get(key, ()) if alias in lookup["sources"]}

    if isinstance(listed, dict):
        stale_aliases.update(inventory_changes(listed))
    initial_known = {row["kb"] for row in aliases if row.get("availability", "available") == "available"
                     and row["kb"] not in stale_aliases}
    initial_sources = list(dict.fromkeys(alias for alias in lookup["sources"] if alias in initial_known))
    initial_search = dict(lookup, sources=initial_sources)
    if search_requested and initial_sources:
        result["search"] = search(initial_search)
    inventory_unread = set()
    if isinstance(listed, dict):
        page = listed.get("page") or {}
        coverage = result["inventory_coverage"] = {
            "coverage": listed.get("coverage"), "page": listed.get("page"),
        }
        if page.get("snapshot") and type(page.get("next_offset")) is int and page["next_offset"] > 0:
            coverage["next_lookup"] = dict(tool="list_kbs", arguments=dict(
                inventory_query, offset=page["next_offset"], snapshot=page["snapshot"]))
            coverage["continuation_scope"] = "current catalogue coordinator connection"
            coverage["restart_lookup"] = dict(tool="list_kbs", arguments=dict(inventory_query, offset=0))
        elif page.get("has_more") or page.get("next_offset") is not None:
            coverage["diagnostic"] = "inventory continuation unavailable or did not advance"
            coverage["restart_lookup"] = dict(tool="list_kbs", arguments=dict(inventory_query, offset=0))
        if listed.get("diagnostic"):
            coverage["diagnostic"] = listed["diagnostic"]
        if coverage.get("next_lookup") or coverage.get("diagnostic"):
            inventory_unread = set(lookup["sources"]) - {row["kb"] for row in aliases}
        while expand_inventory and inventory_unread and coverage.get("next_lookup") and not stale_aliases:
            continuation = coverage["next_lookup"]
            arguments = continuation["arguments"]
            try:
                following = call(None, continuation["tool"], arguments)
                require(isinstance(following, dict) and isinstance(following.get("aliases"), list),
                        "invalid alias inventory continuation")
                next_page = following.get("page") or {}
                require(next_page.get("snapshot") == arguments["snapshot"], "inventory snapshot mismatch")
                rows = following["aliases"]
                require(all(isinstance(row, dict) for row in rows), "invalid alias inventory")
                rows = [row for row in rows if row.get("kb") in lookup["sources"]]
                require(not ({row.get("kb") for row in rows} & {row.get("kb") for row in aliases})
                        and len(rows) == len({row.get("kb") for row in rows}), "ambiguous alias inventory")
                offset = next_page.get("next_offset")
                require(offset is None or (type(offset) is int and offset > arguments["offset"]),
                        "inventory continuation did not advance")
            except CATALOGUE_ERRORS as exc:
                coverage["diagnostic"] = f"inventory continuation failed: {type(exc).__name__}"
                break
            aliases.extend(rows)
            stale_aliases.update(inventory_changes(following))
            inventory_unread.difference_update(row["kb"] for row in rows)
            coverage.update(coverage=following.get("coverage"), page=following.get("page"))
            coverage.pop("next_lookup", None)
            if next_page.get("snapshot") and type(offset) is int:
                coverage["next_lookup"] = dict(tool="list_kbs", arguments=dict(
                    inventory_query, offset=offset, snapshot=next_page["snapshot"]))
            if following.get("diagnostic"):
                coverage["diagnostic"] = following["diagnostic"]
            if next_page.get("has_more") and not coverage.get("next_lookup"):
                coverage["diagnostic"] = "inventory continuation unavailable"
            if not coverage.get("next_lookup") and not coverage.get("diagnostic"):
                inventory_unread.clear()
        if stale_aliases:
            coverage.update(stale_aliases=sorted(stale_aliases), diagnostic="inventory source changed",
                            restart_lookup=dict(tool="list_kbs", arguments=dict(inventory_query, offset=0)))
            coverage.pop("next_lookup", None)
            coverage.pop("continuation_scope", None)
            coverage["page"] = dict(coverage["page"] or {}, snapshot=None, next_offset=None,
                                    continuation="unavailable")
            inventory_unread.update(stale_aliases)
            aliases[:] = [row for row in aliases if row["kb"] not in stale_aliases]
            result["catalog_gaps"].append("inventory sources changed: " + ", ".join(sorted(stale_aliases)))
            if stale_aliases.intersection(initial_sources):
                first = result.get("search", {})
                unaffected = set(initial_sources) - stale_aliases
                partial = result["search"] = dict(
                    outcome="incomplete",
                    sources=[row for row in first.get("sources", ()) if row.get("kb") in unaffected],
                    matches=[row for row in first.get("matches", ()) if row.get("kb") in unaffected],
                )
                gaps = [row for row in first.get("gaps", ()) if row.get("kb") in unaffected]
                if gaps:
                    partial["gaps"] = gaps
                related = first.get("related_rules") or {}
                rules = [row for row in related.get("rules", ()) if row.get("kb") in unaffected]
                rule_gaps = [row for row in related.get("gaps", ()) if row.get("kb") in unaffected]
                if rules or rule_gaps:
                    partial["related_rules"] = dict(information="INCOMPLETE", rules=rules, gaps=rule_gaps)
    if "evidence_requirements" in contract:
        recall_required(call, contract, aliases, result, inventory_unread=inventory_unread)
        aliases = result["aliases"]
    known = {a["kb"] for a in aliases if a.get("availability", "available") == "available"}
    inventory_unread.difference_update(row["kb"] for row in aliases)
    if inventory_unread - stale_aliases:
        result["catalog_gaps"].append(
            "compact inventory did not return these aliases: " + ", ".join(sorted(inventory_unread - stale_aliases)))
    if retrieval:
        for alias in dict.fromkeys(lookup["sources"]):
            if alias not in known and alias not in inventory_unread:
                cause = source_cause(next((row for row in aliases if row["kb"] == alias), {}))
                result["catalog_gaps"].append(f"{alias}: {cause}" if cause else f"unknown knowledge source: {alias}")
    else:
        require(lookup["sources"], "explicit local knowledge source required")
    available = dict(lookup, sources=[alias for alias in lookup["sources"] if alias in known])
    if optional:
        for name in lookup["sources"]:
            if name not in known and name not in inventory_unread:
                missing_lookup(result, source_gap(name, aliases))
    elif not retrieval and "evidence_requirements" not in contract and not available["sources"] and not inventory_unread:
        raise ValueError("; ".join(f"{row['kb']}: {source_cause(row)}" for row in aliases if source_cause(row))
                         or "unknown or unavailable knowledge source")
    if search_requested:
        later = list(dict.fromkeys(alias for alias in available["sources"] if alias not in initial_sources))
        if later:
            result["additional_searches"] = []
            for alias in later:
                arguments = dict(lookup, sources=[alias])
                result["additional_searches"].append(dict(arguments=arguments, result=search(arguments)))
        search_incomplete = bool(inventory_unread or result.get("failed_searches"))
        if search_incomplete or later:
            result["search_scope"] = dict(initial_sources=initial_sources,
                                          additional_sources=later, unprobed_sources=sorted(inventory_unread - stale_aliases),
                                          status="partial" if search_incomplete else "separate")
            if stale_aliases:
                result["search_scope"]["stale_sources"] = sorted(stale_aliases)
        if inventory_unread:
            inventory = result.get("inventory_coverage", {})
            result["search_scope"].update({
                key: inventory[key] for key in ("next_lookup", "restart_lookup", "continuation_scope")
                if key in inventory
            })
            if not expand_inventory and result.get("search"):
                result["search"] = dict(result["search"], batch_outcome=result["search"]["outcome"],
                                        outcome="incomplete", inventory_coverage=result["search_scope"])
        if result.get("failed_searches") and result.get("evidence_status") not in {"CONFLICT", "FAIL"}:
            result["evidence_status"] = "UNKNOWN"
        if retrieval and available["sources"]:
            inspect_pages(call, result, retrieval, available, data, initial_search=initial_search)
    if contract.get("resource"):
        pin = contract["resource"]
        if pin["kb"] in stale_aliases:
            return
        args = dict(
            kb=pin["kb"], id=pin["id"], rev=pin["rev"], snapshot=pin["snapshot"]
        )
        listed_source = next((row for row in aliases if row["kb"] == pin["kb"]), {})
        if listed_source.get("revision"):
            args["source_revision"] = listed_source["revision"]
        reply = call(None, "get", args)
        resource = reply["result"]
        scope = data.get("scope", pin.get("scope", resource["scope"]))
        result["resource"] = resource
        if reply.get("record_state"):
            result["resource_state"] = reply["record_state"]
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


def validate_investigation_contract(contract):
    """Validate the parent question and typed claims registered for an investigation."""
    investigation = contract.get("investigation")
    if investigation is None:
        return None
    require(type(investigation) is dict and
            investigation.keys() in ({"id", "question_id", "required_groups", "claims"},
                                     {"id", "question_id", "required_groups", "claims", "decision_type"}),
            "expected an investigation ID, parent question, required groups and claims")
    decision_type = investigation.get("decision_type")
    if decision_type is not None:
        require(isinstance(decision_type, str) and decision_type in {
            "factual", "documentary", "comparative", "reconstruction", "failure", "design"
        },
                "investigation decision_type must select a supported research procedure")
    text(investigation["id"], strict=True)
    text(investigation["question_id"], strict=True)
    groups = investigation["required_groups"]
    claims = investigation["claims"]
    specifications = contract.get("evidence_requirements")
    require(type(groups) is list and groups and type(claims) is list and claims,
            "investigation needs required groups and typed claims")
    require(type(specifications) is dict, "investigation needs existing evidence requirements")
    group_ids, question_ids = set(), set()
    for index, group in enumerate(groups):
        require(type(group) is dict and group.keys() <= {
            "id", "question_id", "scope", "permitted_uses", "affects", "occurrence",
        } and group.keys() >= {"id", "question_id", "scope", "permitted_uses"},
            f"investigation required_groups[{index}] has invalid fields")
        ident, question_id, scope = (text(group[key]) for key in ("id", "question_id", "scope"))
        require(ident in specifications and ident not in group_ids,
                f"investigation group {ident} lacks a unique existing evidence requirement")
        require(question_id not in question_ids, "duplicate investigation child question ID")
        uses = group["permitted_uses"]
        require(type(uses) is list and uses and all(isinstance(use, str) and use.strip() for use in uses),
                f"investigation group {ident} needs permitted uses")
        if "affects" in group:
            text(group["affects"])
        if "occurrence" in group:
            text(group["occurrence"])
        group_ids.add(ident)
        question_ids.add(question_id)
    require(group_ids <= set(specifications),
            "investigation groups must use existing evidence requirement IDs")
    seen_claims = set()
    for index, claim in enumerate(claims):
        require(type(claim) is dict and claim.keys() <= {
            "evidence_requirement", "field", "quantity", "unit", "conditions", "impact", "use", "permitted_use",
        } and claim.keys() >= {"evidence_requirement", "field", "quantity", "unit", "conditions"},
            f"investigation claims[{index}] has invalid fields")
        use = claim.get("use", "numeric")
        require(decision_type is None or {"use", "permitted_use"} <= claim.keys(),
                f"typed {decision_type} investigation claims must declare use and permitted_use")
        require(isinstance(use, str) and use in {"numeric", "method_only"},
                f"investigation claim {index} use must be numeric or method_only")
        ident = text(claim["evidence_requirement"])
        field = text(claim["field"])
        require(ident in group_ids and specifications[ident].get("claim_field") == field,
                f"investigation claim {index} must use its group's registered claim field")
        for key in ("quantity", "unit", "conditions"):
            text(claim[key])
        matching = specifications[ident].get("matching", {})
        require(type(matching) is dict and all(matching.get(key) == claim[key]
                                                for key in ("quantity", "unit", "conditions")),
                f"investigation claim {index} basis must match its exact source requirement")
        group = next(row for row in groups if row["id"] == ident)
        if decision_type is not None:
            permitted_use = text(claim["permitted_use"])
            require(permitted_use in group["permitted_uses"],
                    f"investigation claim {index} uses an undeclared group purpose")
        require(matching.get("scope") == group["scope"],
                f"investigation claim {index} scope must match its exact source requirement")
        if "impact" in claim:
            text(claim["impact"])
        claim_key = (ident, field, claim["quantity"], claim["unit"], claim["conditions"])
        require(claim_key not in seen_claims, "duplicate investigation claim declaration")
        seen_claims.add(claim_key)
    if decision_type == "factual":
        require(len(groups) == 1, "factual retrieval uses one required evidence group")
    elif decision_type == "comparative":
        require(len(groups) >= 2, "comparative research requires at least two evidence groups")
    return investigation


def investigation_result(contract, result, procedure_revision=None):
    """Carry grouped retrieval, typed claims and one disposition into the consumer."""
    declaration = validate_investigation_contract(contract)
    if declaration is None:
        return
    require(procedure_revision is None or isinstance(procedure_revision, str),
            "invalid investigation procedure revision")
    rows = {row["id"]: row for row in result.get("required_evidence", ())}
    groups = declaration["required_groups"]
    require(len(rows) == len(result.get("required_evidence", ())), "duplicate investigation evidence receipt")
    require(set(rows) == {group["id"] for group in groups},
            f"retrieved evidence IDs differ from registered investigation groups: "
            f"expected {sorted(group['id'] for group in groups)}, got {sorted(rows)}")
    children, missing, claims, comparable, untyped, method_claims = [], [], [], [], [], []
    for group in groups:
        ident = group["id"]
        row = rows[ident]
        provisions = row.get("provisions", ())
        covered = row.get("status") in {"PASS", "CONFLICT"} and bool(provisions)
        pins = [dict(pin=provision["pin"], content_sha256=provision["content_sha256"])
                for provision in provisions]
        if covered:
            children.append(dict(id=ident, question_id=group["question_id"],
                                 status=row.get("status", "UNKNOWN"), provision_pins=pins,
                                 **({"reason": row["reason"]} if row.get("reason") else {})))
        if not covered:
            missing.append(dict(id=ident, status=row.get("status", "UNKNOWN"),
                                reason=row.get("reason", "required evidence is incomplete"),
                                next_lookup=row.get("next_lookup"),
                                impact=group.get("affects", "unknown"), provision_pins=pins))
    for claim_index, declaration_row in enumerate(declaration["claims"]):
        group = next(row for row in groups if row["id"] == declaration_row["evidence_requirement"])
        evidence_row = rows[group["id"]]
        provisions = evidence_row.get("provisions", ())
        for index, provision in enumerate(provisions):
            require(provision.get("claim") is not None,
                    f"investigation evidence {group['id']} lacks typed field {declaration_row['field']}")
            pin = provision["pin"]
            source = dict(pin, digest=provision["content_sha256"], claim_field=declaration_row["field"])
            if provision.get("content_field"):
                source["content_field"] = provision["content_field"]
            if provision.get("provision_pin"):
                source["provision_pin"] = provision["provision_pin"]
            if provision.get("publication"):
                source["publication"] = provision["publication"]
            matching = contract["evidence_requirements"][group["id"]]["matching"]
            claim = dict(
                **({"occurrence": group["occurrence"]} if "occurrence" in group else {}),
                **({"datum": matching["datum"]} if "datum" in matching else {}),
                id=f"{group['id']}:{declaration_row['field']}:{pin['kind']}:{pin['id']}:{pin.get('revision')}:{claim_index}:{index}",
                evidence_group=group["id"],
                value=provision["claim"],
                unit=declaration_row["unit"],
                quantity=declaration_row["quantity"],
                applicability=dict(scope=group["scope"], conditions=declaration_row["conditions"]),
                source=source,
                impact=declaration_row.get("impact", group.get("affects", "unknown")),
                permitted_use=declaration_row.get("permitted_use"),
            )
            claims.append(claim)
            claim["use"] = declaration_row.get("use", "numeric")
            if claim["use"] == "method_only":
                method_claims.append(claim)
            elif type(claim["value"]) in (int, float) and math.isfinite(claim["value"]):
                comparable.append(claim)
            else:
                untyped.append(claim)
    declared_group_ids = {row["evidence_requirement"] for row in declaration["claims"]}
    for group in groups:
        row = rows[group["id"]]
        if row.get("status") == "CONFLICT" and group["id"] not in declared_group_ids:
            untyped.append(dict(
                id=f"{group['id']}:untyped-conflict",
                source=[dict(provision["pin"], digest=provision["content_sha256"])
                        for provision in row.get("provisions", ())],
                impact=group.get("affects", "unknown"),
            ))
    from . import reporting

    comparison = reporting.compare_investigation_claims(comparable)
    disposition = comparison["disposition"]
    if untyped:
        disposition["gaps"].append(dict(
            reason="unstructured claim text has no registered comparison rule",
            claim_ids=[row["id"] for row in untyped],
            sources=[row["source"] for row in untyped],
            impact="; ".join(dict.fromkeys(row["impact"] for row in untyped)),
        ))
        if disposition["status"] != "CONFLICT":
            disposition["status"] = "UNKNOWN"
    if missing:
        disposition["gaps"].extend(dict(group_id=row["id"], reason=row["reason"], impact=row["impact"])
                                   for row in missing)
        if disposition["status"] != "CONFLICT":
            disposition["status"] = "UNKNOWN"
    parent = dict(
        id=declaration["id"],
        question_id=declaration["question_id"],
        **({"decision_type": declaration["decision_type"]} if declaration.get("decision_type") else {}),
        procedure_revision=procedure_revision,
        required_groups=groups,
        children=children,
        missing_groups=missing,
        claims=claims,
        typed_values=comparison["typed_values"],
        applicability=comparison["applicability"],
        disposition=disposition,
    )
    # Keep the child question connected to its actual claims and coverage. The
    # handoff references claim IDs instead of copying source text or values.
    claims_by_group = {}
    for claim in claims:
        claims_by_group.setdefault(claim["evidence_group"], {"numeric": [], "method": []})[
            "method" if claim["use"] == "method_only" else "numeric"
        ].append(claim["id"])
    rejected_by_group = {}
    for group in groups:
        rejected = rows[group["id"]].get("rejected", [])
        if rejected:
            rejected_by_group[group["id"]] = [
                {key: item[key] for key in ("reason", "next_action")
                 if isinstance(item, dict) and isinstance(item.get(key), str)}
                for item in rejected if isinstance(item, dict)
                and (isinstance(item.get("reason"), str) or isinstance(item.get("next_action"), str))
            ]
    parent["evidence_handoff"] = [
        dict(
            group_id=group["id"], question_id=group["question_id"],
            coverage=("CONFLICT" if rows[group["id"]].get("status") == "CONFLICT" else
                      "COMPLETE" if group["id"] in {child["id"] for child in children} else "INCOMPLETE"),
            claim_ids=claims_by_group.get(group["id"], {"numeric": [], "method": []}),
            **({"method_review": [dict(pin=lead["pin"], content_sha256=lead["content_sha256"])
                                  for lead in rows[group["id"]]["leads"]]}
               if rows[group["id"]].get("leads") else {}),
            **({"source_ancestry": rows[group["id"]]["source_ancestry"]}
               if rows[group["id"]].get("source_ancestry") else {}),
            **({"affects": group["affects"]} if group.get("affects") else {}),
            **({"rejected": rejected_by_group[group["id"]]}
               if rejected_by_group.get(group["id"]) else {}),
            **({"next_lookup": rows[group["id"]].get("next_lookup")}
               if rows[group["id"]].get("next_lookup") else {}),
            **({"reason": rows[group["id"]].get("reason")}
               if group["id"] in {item["id"] for item in missing} else {}),
        ) for group in groups
    ]
    if declaration.get("decision_type"):
        numeric_declarations = [claim for claim in declaration["claims"] if claim.get("use") == "numeric"]
        method_declarations = [claim for claim in declaration["claims"] if claim.get("use") == "method_only"]
        numeric_ids = [claim["id"] for claim in claims if claim.get("use", "numeric") == "numeric"]
        method_ids = [claim["id"] for claim in claims if claim.get("use") == "method_only"]
        numeric_group_ids = {row["evidence_requirement"] for row in numeric_declarations}
        missing_numeric = [row for row in missing if row["id"] in numeric_group_ids]
        numeric_status = ("NONE" if not numeric_declarations else
                          "WITHHELD" if comparison["disposition"]["status"] != "PASS" or missing_numeric or untyped
                          else "AVAILABLE")
        method_bases = {}
        for claim in method_claims:
            basis = (claim["quantity"], claim["unit"], claim["applicability"]["scope"],
                     claim["applicability"]["conditions"])
            method_bases.setdefault(basis, []).append(claim)
        method_conflicts = [dict(claim_ids=[row["id"] for row in rows],
                                 values=list(dict.fromkeys(row["value"] for row in rows)),
                                 applicability=dict(scope=basis[2], conditions=basis[3]),
                                 sources=[row["source"] for row in rows],
                                 impact="; ".join(dict.fromkeys(row["impact"] for row in rows)))
                            for basis, rows in method_bases.items()
                            if len({digest(row["value"]) for row in rows}) > 1]
        method_group_ids = {row["evidence_requirement"] for row in method_declarations}
        missing_method = [row for row in missing if row["id"] in method_group_ids]
        conflicted_method_groups = [group_id for group_id in method_group_ids
                                    if rows[group_id].get("status") == "CONFLICT"]
        method_conflicts.extend(dict(group_id=group_id, reason="source evidence is conflicting",
                                     claim_ids=[claim["id"] for claim in method_claims
                                                if claim["evidence_group"] == group_id],
                                     impact=next(group.get("affects", "unknown") for group in groups
                                                 if group["id"] == group_id))
                                for group_id in conflicted_method_groups)
        method_status = ("NONE" if not method_declarations else
                         "WITHHELD" if method_conflicts or missing_method or conflicted_method_groups
                         else "AVAILABLE")
        for conflict in method_conflicts:
            if conflict.get("reason") != "source evidence is conflicting":
                disposition["gaps"].append(dict(
                    reason="method-only source statements differ; interpretation remains open",
                    claim_ids=conflict.get("claim_ids", []), sources=conflict.get("sources", []),
                    impact=conflict.get("impact", "unknown")))
                if disposition["status"] != "CONFLICT":
                    disposition["status"] = "UNKNOWN"
        parent["method_conflicts"] = method_conflicts
        decision_type = declaration["decision_type"]
        if decision_type == "factual":
            procedure = dict(mode="short_path", required_group_ids=[groups[0]["id"]],
                             coverage="one exact evidence group")
        elif decision_type == "comparative":
            procedure = dict(mode="compare_groups", required_group_ids=[group["id"] for group in groups],
                             coverage=f"{len(groups)} declared evidence groups")
        else:
            modes = {
                "documentary": ("trace_claims_and_contrary_evidence", "source claims and inspected coverage"),
                "reconstruction": ("reconcile_target_evidence", "supported bounds and distinguishing observation"),
                "failure": ("compare_expected_and_observed_effects", "same-condition evidence and cause-discriminating observation"),
                "design": ("compare_feasible_alternatives", "shared requirements, affected actions and unresolved trade-offs"),
            }
            mode, handoff = modes[decision_type]
            procedure = dict(mode=mode, required_group_ids=[group["id"] for group in groups],
                             coverage=f"{len(groups)} declared evidence groups", handoff=handoff)
        parent["research_procedure"] = dict(type=decision_type, **procedure)
        numeric_blockers = ([dict(kind="conflict", claim_ids=row.get("claim_ids", []),
                                  impact=row.get("impact", "unknown"))
                             for row in comparison["disposition"]["conflicts"]]
                            + [dict(kind="applicability_gap", claim_ids=row.get("claim_ids", []),
                                    reason=row.get("reason"), impact=row.get("impact", "unknown"))
                               for row in comparison["disposition"]["gaps"]]
                            + [dict(kind="missing_evidence", group_id=row["id"], reason=row["reason"],
                                    impact=row["impact"]) for row in missing_numeric]
                            + [dict(kind="untyped_numeric_claim", claim_id=row["id"],
                                    reason="numeric claim has no finite registered value", impact=row["impact"])
                               for row in untyped])
        method_blockers = ([dict(kind="method_conflict", claim_ids=row.get("claim_ids", []),
                                 reason=row.get("reason", "method statements differ"),
                                 impact=row.get("impact", "unknown")) for row in method_conflicts]
                           + [dict(kind="missing_evidence", group_id=row["id"], reason=row["reason"],
                                   impact=row["impact"]) for row in missing_method])
        parent["transfer"] = dict(
            numeric=dict(status=numeric_status, claim_ids=numeric_ids,
                         reason=("numeric use requires complete, applicable, nonconflicting evidence"
                                 if numeric_status == "WITHHELD" else None), blocked_by=numeric_blockers),
            method=dict(status=method_status, claim_ids=method_ids, blocked_by=method_blockers),
        )
    result["investigation"] = parent
    result["evidence_status"] = disposition["status"]
    result["missing_required_evidence"] = [row["id"] for row in missing]
    if contract.get("assessments") is not None:
        from .decisions import produce_characteristic_delivery
        result["delivery"] = produce_characteristic_delivery(parent, contract["assessments"])


def catalogue_method(call, hit, scope, data):
    args = dict(kb=hit["kb"], id=hit["id"], rev=hit["revision"])
    if hit.get("source_revision"):
        args["source_revision"] = hit["source_revision"]
    reply = call(None, "get", args)
    resource = reply["result"]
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
        source, steps=resource.get("steps", []), checklist=resource.get("checklist", []),
        **({"record_state": reply["record_state"]} if reply.get("record_state") else {}),
    ), decision["evaluation"]


def inspect_pages(call, result, retrieval, available, data, *, initial_search=None):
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
                    and lookup == (initial_search if initial_search is not None else available)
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
            if type(following) is not int or not offset < following:
                receipt["gap"] = "catalogue continuation did not advance"
                break
            offset, snapshot = following, page["snapshot"]


def evidence(contract, data, *, project=None, store=None, procedure_revision=None, functional_context=None):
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
        reply_bytes=0,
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
    # A registered procedure whose contract names no evidence gives its result without the lookup.
    optional = procedure_revision is not None and not evidence_needed(contract)
    if optional and not lookup["sources"]:
        return dict(result, evidence_status="NOT_REQUIRED", search=dict(outcome="not_requested", sources=[], matches=[]))
    contract_order = None
    if isinstance(functional_context, dict):
        priorities = [row.get("evidence_requirement") for row in functional_context.get("question_coverage")
                      or functional_context.get("questions", ())
                      if isinstance(row, dict) and isinstance(row.get("evidence_requirement"), str)]
        specifications = contract.get("evidence_requirements")
        if (isinstance(specifications, dict) and priorities
                and (contract.get("investigation") or {}).get("decision_type") != "factual"):
            ordered = {}
            for key in dict.fromkeys(priorities):
                if not isinstance(specifications.get(key), dict):
                    continue
                ordered[key] = dict(specifications[key], discovery_leads=True)
            ordered.update((key, value) for key, value in specifications.items() if key not in ordered)
            contract_order = list(specifications)
            contract = dict(contract, evidence_requirements=ordered)
    from .knowledge_transport import ScopedReader, project_mcp

    lookup_deadline = time.monotonic() + 30

    def remaining():
        return max(0, lookup_deadline - time.monotonic())

    try:
        with project_mcp(owner, remaining) as (primary, fallback), coordinator(
                None, query, project=project, session_id=owner.session, warm_models=False) as (direct, _):
            reader = ScopedReader(owner, lambda name, args: direct(None, name, args), primary, fallback)
            try:
                catalogue_evidence(lambda _, name, args: reader(name, args), contract, data, result, optional,
                                   follow_inventory=True)
            finally:
                result["knowledge_reads"] = reader.receipts
    except CATALOGUE_ERRORS as exc:
        # Preserve evidence already collected before a later catalogue read failed.
        # An empty alias list means the first read failed and no partial receipt exists.
        if not result["aliases"] and not result.get("project_documents") and not optional:
            raise
        if optional:
            result["evidence_status"] = "UNKNOWN"
        result["search"].setdefault("outcome", "incomplete")
        result["catalog_gaps"].append(str(exc))
    if contract_order:
        # The question priority sets the lookup order only. required_pins digests the rows in contract order.
        result.get("required_evidence", []).sort(key=lambda row: contract_order.index(row["id"]))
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
    if contract.get("investigation") is not None:
        investigation_result(contract, result, procedure_revision)
    return result


FILE_STATE = {"source_revision", "revisions", "search_snapshot", "cache_identity", "page_offset"}


def without(value, name):
    """Return a copy without one field at each depth."""
    if isinstance(value, dict):
        return {key: without(item, name) for key, item in value.items() if key != name}
    return [without(item, name) for item in value] if isinstance(value, (list, tuple)) else value


def content_pins(value):
    """Remove the state of a knowledge file from pins. The content, the identity and the revision of each record stay."""
    if isinstance(value, dict):
        return {key: content_pins(item) for key, item in value.items() if not (
            key in FILE_STATE or key == "page" and isinstance(item, dict)
            or key == "snapshot" and isinstance(item, str) and re.fullmatch(r"[0-9a-f]{64}", item))}
    return [content_pins(item) for item in value] if isinstance(value, (list, tuple)) else value


def unordered(rows):
    """Another record of the file changes the rank of a match and no content."""
    return sorted(rows, key=digest)


def match_pin(row):
    """Pin a match by the digest and the state of its record. Without the digest, only the file revision shows a change."""
    if not row.get("record_sha256"):
        return row
    return [row["kb"], row["kind"], row["id"], row.get("revision"), row["record_sha256"],
            *([row["record_state"]] if row.get("record_state") else [])]


def provision_pin(row):
    pin = {key: row[key] for key in ("pin", "provision_pin", "content_sha256", "record_sha256", "record_state") if key in row}
    if "record_sha256" not in row:
        pin.update({key: row[key] for key in ("claim", "unit") if key in row})
    return content_pins(pin)


def named_provisions(contract, item):
    """Return the provisions that a requirement depends on.

    A requirement with `record_id` depends on this record. The lookup compares each other match with it, and a
    contradiction changes the status of the requirement. The claims of an investigation use each provision.
    """
    rows = item.get("provisions", ())
    specifications = contract.get("evidence_requirements")
    spec = specifications.get(item["id"]) if isinstance(specifications, dict) else None
    if contract.get("investigation") or not isinstance(spec, dict) or not spec.get("record_id"):
        return rows
    return [row for row in rows if row["pin"]["id"] == spec["record_id"]] or rows


def evidence_pins(contract, result, form=2):
    """Return the evidence that a result depends on, or refuse evidence that does not meet the contract.

    Form 2 pins the content of each record. Form 1 also pins the state of each file. It reads the jobs of an earlier
    version, and no new job uses it.
    """
    pins = {}
    if form == 1:
        result = without(result, "record_state")  # The earlier version did not read this field.
    require(not result.get("functional_question_gaps"),
            "functional question coverage has unresolved scoped checks")
    if obligations_needed(contract):
        if contract.get("investigation") is not None:
            investigation = result.get("investigation")
            require(type(investigation) is dict and not investigation["missing_groups"]
                    and investigation["disposition"]["status"] == "PASS",
                    "investigation evidence coverage or disposition did not pass")
            pins["investigation"] = dict(
                id=investigation["id"],
                question_id=investigation["question_id"],
                procedure_revision=investigation["procedure_revision"],
                required_groups=investigation["required_groups"],
                claims=investigation["claims"],
                disposition=investigation["disposition"],
            )
            if form == 2:
                # The ID of a claim holds its rank, and the disposition follows from the claims.
                pins["investigation"].update(disposition="PASS", claims=unordered(
                    content_pins({key: item for key, item in claim.items() if key != "id"})
                    for claim in investigation["claims"]))
        else:
            require(result.get("evidence_status") == "PASS", "required evidence did not pass")
        pins["obligations"] = [{
            "id": item["id"],
            "provisions": unordered(map(provision_pin, named_provisions(contract, item))) if form == 2 else [
                {key: row[key] for key in ("pin", "provision_pin", "content_sha256") if key in row}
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
        found = {key: result[key] for key in ("resource", "criteria", "evaluation")}
        pins.update(content_pins(found) if form == 2 else found)
        if form == 2 and result.get("resource_state"):
            pins["resource_state"] = result["resource_state"]
    if contract.get("require_search"):
        search = result["search"]
        additional = result.get("additional_searches", [])
        searches = ([search] if not additional or result["search_scope"]["initial_sources"] else [])
        searches += [batch["result"] for batch in additional]
        matches = [row for batch in searches if batch for row in batch.get("matches", [])]
        require(
            all(batch and batch["outcome"] == "complete" for batch in searches) and matches,
            "knowledge search incomplete or empty",
        )
        sources = {r["kb"]: r.get("revision") for batch in searches for r in batch["sources"]}
        require(
            all(sources.get(alias) for alias in result["lookup"]["sources"]),
            "missing required source revision",
        )
        if form == 2:
            pins["search"] = dict(
                term=result["lookup"].get("term"), sources=result["lookup"]["sources"],
                matches=unordered(map(match_pin, matches)),
                revisions=sources if any(not row.get("record_sha256") for row in matches) else {},
            )
        else:
            pins["search"] = dict(
                lookup=result["lookup"],
                revisions=sources,
                matches=matches,
                linked=search.get("linked"),
                page=search.get("page"),
            )
            if additional:
                pins["search"]["additional_pages"] = [
                    dict(arguments=batch["arguments"], page=batch["result"].get("page"),
                         linked=batch["result"].get("linked")) for batch in additional
                ]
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
        found = dict(
            relevance=relevance,
            coverage=coverage if form == 1 else [
                dict(term=row["query"].get("term"), sources=row["query"].get("sources"), complete=row["complete"],
                     gap=row.get("gap")) for row in coverage],
            project_documents=result["project_documents"],
            project_gaps=result["project_gaps"],
            catalog_gaps=result["catalog_gaps"],
        )
        if result.get("resource_source"):
            found["resource_source"] = result["resource_source"]
        if form == 2:
            found["relevance"] = dict(relevance, records=unordered(map(content_pins, relevance["records"])),
                                      decisions=unordered(map(content_pins, relevance["decisions"])))
            found = content_pins(found)
        pins["retrieval"] = found
    return pins


def required_pins(contract, result, form=2):
    return digest(evidence_pins(contract, result, form))


def evidence_search_batches(result):
    """Yield the initial and additional search results without combining cursors."""
    yield result.get("search") or {}
    for batch in result.get("additional_searches", ()):
        if batch.get("result"):
            yield batch["result"]


def depended_records(contract, result, *, every=False):
    """Give ((kind, ID, source), content, state of its source, record digest) for each record that a result depends on.

    `every` adds the provisions that a requirement only compares with its named record.
    """
    if contract.get("require_search"):
        for batch in evidence_search_batches(result):
            for row in batch.get("matches") or ():
                if {"kind", "id", "kb"} <= row.keys():
                    yield (row["kind"], row["id"], row["kb"]), match_pin(without(row, "record_state")), row.get("record_state"), None
    if obligations_needed(contract):
        for item in result.get("required_evidence") or ():
            for row in item.get("provisions", ()) if every else named_provisions(contract, item):
                yield ((row["pin"]["kind"], row["pin"]["id"], row["pin"]["kb"]), provision_pin(without(row, "record_sha256")),
                       row.get("record_state"), row.get("record_sha256"))
    if contract.get("retrieval"):
        for row in result.get("relevance", {}).get("records", ()):
            if row["source"] == "catalogue":
                yield (("resource", row["id"], row["kb"]), content_pins(row), (row.get("procedure_source") or {}).get("record_state"),
                       None)
        for row in result.get("project_documents") or ():
            yield ("project document", row["path"], None), row, None, None
    if contract.get("resource") and result.get("resource"):
        yield (("resource", contract["resource"]["id"], contract["resource"]["kb"]), content_pins(
            [result["resource"], result.get("evaluation"), result.get("resource_source")]), result.get("resource_state"), None)


def evidence_records(contract, result, *, every=False):
    """Return {(kind, ID, source): [[text, record digest, state]]} for each record that a result depends on."""
    rows = {}
    for key, content, state, record in depended_records(contract, result, every=every):
        rows.setdefault(key, []).append([digest(without(content, "record_state")), record, digest(state)])
    return {key: sorted(values, key=digest) for key, values in rows.items()}


def source_state(contract, result):
    """Name each used record that a later statement supersedes, whose edition has a successor, or whose edition ended.

    The knowledge file states this. The result stays usable, and the status stays as it is.
    """
    rows, today = {}, time.strftime("%Y-%m-%d")
    for (kind, ident, source), _, state, _ in depended_records(contract, result):
        for part in state if isinstance(state, list) else [state]:
            for name in ("superseded_by", "replaced_by_editions", "edition_applicable_until"):
                value = (part or {}).get(name)
                if value and (name != "edition_applicable_until" or str(value) < today[:len(str(value))]):
                    rows.setdefault((kind, ident, source), dict(kind=kind, id=ident, kb=source))[name] = value
    return [rows[key] for key in sorted(rows, key=str)]


def record_change(before, after):
    """Name what differs between the stored and the present rows of one record."""
    def part(rows, *places):
        return sorted({digest([row[place] for place in places]) for row in rows})

    if part(before, 0) == part(after, 0):
        if part(before, 0, 1) == part(after, 0, 1):
            return "source state"
        if all(row[1] is None for row in before):
            return "the earlier receipt holds no digest of the record"
    return "content"


def evidence_changes(contract, earlier, current, *, every=False):
    """Name each record that changed, whose source has another state, that the lookup no longer finds, or that is new."""
    if not earlier:
        return []
    before, after = (evidence_records(contract, row, every=every) for row in (earlier, current))
    read = {row.get("kb") for row in current.get("aliases", ()) if isinstance(row, dict)
            and row.get("availability", "available") == "available"}
    if contract.get("require_search"):
        if current.get("additional_searches") or current.get("search_scope", {}).get("status") == "partial":
            read.intersection_update(
                row["kb"] for batch in evidence_search_batches(current)
                if batch.get("outcome") == "complete" and not (batch.get("page") or {}).get("has_more")
                for row in batch.get("sources", ())
                if row.get("outcome", "").startswith("complete") and not row.get("has_more")
            )
        elif current.get("search", {}).get("outcome") != "complete":
            read = set()
    rejected = set()
    for row in current.get("required_evidence") or ():
        rejected.update((item["identity"][1], item["identity"][2], item["identity"][0]) for item in row.get("rejected", ()))
        if row["status"] == "UNKNOWN" and obligations_needed(contract):
            read = set()  # An incomplete lookup does not show that a record is absent.
    if contract.get("retrieval") and not current.get("coverage_complete"):
        read = set()
    changes = []
    for key in sorted(before.keys() | after.keys(), key=str):
        kind, ident, source = key
        if before.get(key) == after.get(key):
            continue
        if key in before and key not in after and key not in rejected and source is not None and source not in read:
            continue
        cause = (record_change(before[key], after[key]) if key in before and key in after else
                 "content" if key in rejected else "no longer found" if key in before else "new match")
        changes.append(f"{kind} {ident}" + (f" of {source}" if source else "") + f": {cause}")
    # A record beside the named one can end the requirement. It has no place in the pins, so name it here.
    return changes or ([] if every else evidence_changes(contract, earlier, current, every=True))


def earlier_receipt(job, contract, current):
    """True when the stored evidence of an earlier version is the digested one and has the content of the current one.

    An earlier version stored the text of a provision and no digest of its record. Only the same file revision then
    shows that the scope, the limits, the kind and the edition of the record are equal.
    """
    stored = job.get("evidence")
    if job.get("evidence_pins") or not stored:
        return False
    try:
        if required_pins(contract, current, 1) == job["evidence_digest"]:
            return True
        return (required_pins(contract, stored, 1) == job["evidence_digest"]
                and required_pins(contract, stored) == required_pins(contract, current))
    except (KeyError, TypeError, ValueError):
        return False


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
    if not evidence_needed(contract):
        return
    prepared = [dict(row, same_request=True) for row in prior_evidence(job)]
    current = evidence(dict(contract, prior_evidence=prepared), job["request"]["input"],
                       project=project, store=store, procedure_revision=job.get("revision"))
    changed = "required knowledge changed"
    try:
        pins = evidence_pins(contract, current)
    except ValueError as error:
        changes = evidence_changes(contract, job.get("evidence"), current)
        if not changes:
            raise
        raise ValueError(f"{changed}: " + ". ".join(changes)) from error
    if digest(pins) == job["evidence_digest"] or earlier_receipt(job, contract, current):
        return
    changes = evidence_changes(contract, job.get("evidence"), current)
    raise ValueError(changed + (": " + ". ".join(changes) if changes else ""))


def recorded_evidence(state, job, reply):
    """Mark a repeated result whose recorded matches nobody compared again, because its contract needs no lookup."""
    if (not isinstance(reply, dict) or reply.get("status") not in {"VERIFIED", "FAILED"} or not job.get("revision")
            or job.get("runner", "local") != "local" or job["revision"] not in state["stages"]
            or evidence_needed(state["stages"][job["revision"]]["contract"])
            or not (job.get("evidence") or {}).get("search", {}).get("matches")):
        return reply
    return dict(reply, evidence_check=dict(
        state="RECORDED_NOT_CHECKED", recorded_at=job.get("prepared_at"),
        reason="The contract needs no evidence for its result. The matches are the ones of the first lookup."))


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
    evaluation = result.get("evaluation")
    if evaluation is None and result.get("catalog_gaps"):
        # Preserve the safe catalogue diagnostic for callers while keeping
        # exception objects out of prepared evidence and its JSON journal.
        raise ValueError(result["catalog_gaps"][0])
    else:
        status = evaluation["outcome"]
    return dict(
        status=status,
        applicable=bool(result.get("applicable", False)),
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
    r"python implementation|code source|architecture logicielle|conception logicielle|software (?:architecture|design|product|requirements?|interface|implementation|"
    r"maintenance|verification|formula)|microservices?|modular monolith)\b", re.I
)
TOOL_CLAUSE = re.compile(r"\b(?:using|with|via|through|by|against|(?:implemented|calculated|computed) in|from)\b", re.I)
PHYSICAL_PURPOSE = re.compile(r"\bto\s+(?:assess|check|compare|determine|evaluate|verify)\b", re.I)
# Software is the object of a sentence when a request verb opens the sentence and no preposition, second object,
# negation or specialist cue stands between the verb and "software". A noun after "software" can make it a modifier.
SOFTWARE_OBJECT = re.compile(
    r"(?:^|[.;:!?]\s+)(?:(?:please|also|then|(?:i|we) (?:want|need)(?: you)? to|can you|could you)\s+){0,2}"
    r"(?:review|check|verify|test|improve|fix|debug|analy[sz]e|design|develop|write|implement|refactor|maintain|update|"
    r"change|audit|inspect|document|build|repair|assess|evaluate|examine|validate|investigate|modify|rewrite)\s+"
    r"(?:(?!(?:with|without|using|use|in|on|from|by|via|through|for|to|against|after|before|according|and|or|not|no|"
    r"that|which|cad|ifc|drawing|geometry|projection|3d|simulation|knowledge|ontology)\b)[\w'’-]+\s+){0,8}"
    r"software\b(?!-|\s+(?:team|updates?|results?|outputs?|release|reports?|changes?|version|validation)\b)", re.I
)
MODEL_REVISION = r"\b(?:revise|update)\b.*\bmodel\b|\bmodel revision\b"
STEP_FORMAT = (
    r"\.(?:stp|step)\b(?!\.(?:[cm]?[jt]sx?|py|rb|java|kt|go|rs|cs)\b)|\bstep[- ]+(?:files?|format|models?|import|export|ap(?:203|214|242))\b"
    r"|\b(?:export|import|convert|save)(?:\s+(?:to|as|from))?\s+step\b"
)


def discipline(prompt, context=None):
    subject = TOOL_CLAUSE.split(prompt, maxsplit=1)[0]
    roles = [r for r in package.manifest()["components"] if r["kind"] == "profile"]
    for role in roles:
        if any(re.search(r"\b" + re.escape(value) + r"\b", subject, re.I)
               for value in (role["id"], role["name"])):
            return role["id"]
    continuing = bool(RESUME_REQUEST.match(prompt.strip()))
    if continuing and isinstance(context, dict):
        prior_role = context.get("discipline")
        if isinstance(prior_role, str) and prior_role in {role["id"] for role in roles}:
            return prior_role
        if isinstance(context.get("subject"), str):
            prior_role = discipline(context["subject"])
            if prior_role:
                return prior_role
    if purpose := PHYSICAL_PURPOSE.search(prompt):
        purpose_role = discipline(prompt[purpose.end():])
        if purpose_role and purpose_role not in {"software-engineer", "independent-technical-reviewer"}:
            return purpose_role
    if SOFTWARE_SUBJECT.search(subject) or SOFTWARE_OBJECT.search(subject):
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
        ("shim|flange|mechanical fit", "mechanical-engineer"),
        ("voltage (?:drop|loss)|supply cable", "electrical-engineer"),
    ):
        if re.search(r"\b(?:" + keywords + r")\b", prompt, re.I):
            return role
    if re.search(r"\b(?:" + SOFTWARE + r")\b", prompt if continuing else subject, re.I):
        return "software-engineer"
    if not continuing and isinstance(context, dict) and CONTINUATION.search(prompt):
        prior_role = context.get("discipline")
        if prior_role in {role["id"] for role in roles}:
            return prior_role
        if isinstance(context.get("subject"), str):
            return discipline(context["subject"])
    if re.search(r"\bengineering\b", prompt, re.I):
        return "independent-technical-reviewer"
    return None


# The exact control parser handles operator commands before this conversational path.
INACTIVE_TEXT = re.compile(
    r"(?ms)^[ \t]*(?P<fence>`{3,}|~{3,})[^\n]*\n.*?(?:^[ \t]*(?P=fence)[ \t]*(?:\n|$)|\Z)"
    r"|^[ \t]*>[^\n]*"
    r"|(?s:`[^`]*`|\"[^\"\n]*\"|“[^”]*”|‘[^’]*’|「[^」]*」|『[^』]*』|(?<!\w)'[^'\n]*'(?!\w))"
)
CLAUSE_BREAK = re.compile(
    r"[!?;]+|\.(?=\s|$)|\n+"
    # Start at the first whitespace character so search scans each whitespace run once.
    r"|(?:,\s*|(?<!\s)\s+)\b(?:but|and)\s+(?=(?:please\s+)?(?:do\s+not|don['’]t|never|avoid|stop|halt|pause)\b)"
    r"|,\s*(?=(?:please\s+)?(?:use|assign|select|review|audit|check|send)\b)"
    r"|,\s*(?=this time\s+(?:the|it|I|you|we)\b)"
    r"|(?:(?<=\bstop)|(?<=\bpause)|(?<=\bhalt)|(?<=\barrête)|(?<=\barrete)|(?<=\bcancel that)|(?<=\bcancel it))(?:,\s*|\s+)(?=(?:do\s+not|don['’]?t|never|ne\s|n['’]))"
    r"|,\s*(?=(?:please\s+)?(?:stop|halt|pause|arr[êe]te[rz]?|on s['’]arr[êe]te(?: l[àa])?)\s*(?:$|[.!?,;\n]))"
    r"|(?<!\s)\s+(?=without\s+(?:search|read|look|quer|retriev|us(?:e|ing))\w*\b)",
    re.I,
)
REMINDER = re.compile(  # "do not forget to X" asks for X
    r"^(?:please\s+)?(?:(?:do\s+not|don['’]?t|never)\s+(?:ever\s+)?(?:forget|omit|fail|neglect|hesitate)\s+to\s+(?!not\b)"
    r"|(?:s['’]il (?:te|vous) pla[îi]t,?\s+)?(?:n['’]|ne\s+)?(?:oublie[rsz]?|h[ée]site[rsz]?|omet(?:s|tez|tre)|manque[rsz]?)\s+(?:surtout\s+)?(?:pas|jamais)\s+(?:de\s+|d['’]|[àa]\s+)(?!(?:ne\s+)?(?:pas|rien|jamais)\b))", re.I)
NEGATED = re.compile(
    r"^(?:please\s+)?(?:(?:do\s+not|don['’]?t|never|avoid|no|without)\b"
    r"|(?:s['’]il (?:te|vous) pla[îi]t,?\s+)?(?:ne\s+|n['’])(?=[^\n]*?\b(?:pas|rien|jamais|plus|aucune?)\b)|sans\b|[ée]vite[rz]?\b)", re.I
)
UNCERTAINTY = re.compile(
    r"^(?:(?:I|we)\s+)?(?:do not know|don['’]t know|can(?:not|['’]t)\s+(?:tell|verify|confirm))\b", re.I
)
WORK_NOUN = (r"(?:tasks?|jobs?|runs?|operations?|work|scripts?|process(?:es)?|builds?|migrations?|exports?|imports?|uploads?|downloads?|agents?|tests?|deployments?|refactor(?:ing)?|generation|reports?|edits?|changes|d[ée]ploiements?|g[ée]n[ée]ration|rapports?|modifications?|piste|path|approach|"
             r"analys[ie]s|t[âa]ches?|op[ée]rations?|travail|ex[ée]cution|processus|calculs?|analyses?)")
STOP_WORDS = (r"(?:stop|halt|pause|cease|abort|arr[êe]te[rz]?|stoppe[rz]?|cesse[rsz]?|interromp(?:s|ez|re|es)|suspend(?:s|ez|re|es)?|hold(?:ing)? off|discontinue|terminate|interrupt|met[sz]? fin (?:[àa]|au)|(?<=mind )(?:stopping|pausing)|quit(?=\s+\w+ing\b)"
              r"|(?:cancel|drop|kill|end|annule[rz]?|laisse[rz]? tomber|abandonne[rz]?|coupe[rz]?|termine[rz]?)(?=\s+(?:(?:this|that|the|cette?|la|le|les|l['’]|ta|votre)\s*(?:\w+\s+)?"
              + r"(?:" + WORK_NOUN + r"|discussions?)\b|what you|ce que (?:tu|vous)|everything|all of|tout(?:$|[ .!?]))))")
STOP_LEAD = (r"(?:(?:please|pls|plz|stp|svp|s['’]il (?:te|vous) pla[îi]t|surtout|kindly|veuillez|ok(?:ay)?|no|non|wait|hey|now|oh|alright|well|attends|attendez|bon|allez|hop|euh|merci|c['’]est bon"
             r"|(?:could|can|would|will) you(?: please)?(?: mind)?|you can|i(?:['’]d| would) (?:like|prefer|rather) you(?: to)?|i (?:want|need) you to|let['’]?s"
             r"|(?:peux|pourrais|pouvez|pourriez)[- ](?:tu|vous)|tu peux|vous pouvez|il faut (?:que tu|que vous)?|j['’]aimerais que (?:tu|vous)|je (?:veux|voudrais) que (?:tu|vous))[,. ]+)*(?:t['’]|vous )?")
ENOUGH = (r"(?:that['’]?s enough|enough(?: already)?|(?:leave|end|stop) it (?:here|there)|knock it off|freeze|halte|wait(?: wait)+|hands off(?: [\w ]{1,30})?"
          r"|l[âa]che[rsz]? l['’]affaire|attends(?: une (?:seconde|minute))?|(?:do\s+not|don['’]?t|didn['’]?t) (?:continue(?: with (?:this|that|it))?|touch anything(?: else)?|run (?:it|this|that))"
          r"|ne (?:touche[rz]?|fai[st](?:es)?|change[rz]?|modifie[rz]?) plus (?:[àa] )?rien|n['’]ex[ée]cute[rz]? plus (?:rien|de commandes?)|stop that|(?:cancel|abort|drop|forget|leave) (?:it|that|this)|hold (?:on|it)|never ?mind"
          r"|[çc]a suffit|assez|on (?:s['’]arr[êe]te|arr[êe]te)(?: (?:tout|l[àa]))?|(?:laisse[rz]?|annule[rz]?) (?:tomber|tout|[çc]a)|laisse[rz]? tomber)")
STOP_TIME = r"(?:(?:right\s+)?now|immediately|at once|here|there|maintenant|tout de suite|imm[ée]diatement|ici|l[àa])"
EVERYTHING = re.compile(
    r"(?:all apply|all(?: (?:of )?(?:the |your )?(?:work|tasks|operations|jobs))?|everything|all of it"
    r"|tout(?: (?:le travail|ce que tu fais|ce que vous faites|[çc]a))?|tou(?:te)?s (?:les|tes|vos) (?:travaux|t[âa]ches|op[ée]rations))"
    r"(?:,?\s+" + STOP_TIME + r")?", re.I
)
STOP_ALONE = re.compile(
    STOP_LEAD + r"(?:" + STOP_WORDS + r"(?:[ -](?:toi|vous))?|" + ENOUGH + r")(?:,?\s+" + STOP_TIME + r")?"
    r"(?:,?\s+(?:please|thanks|merci|s['’]il (?:te|vous) pla[îi]t|what you['’]?re doing|generating|for (?:now|today)|pour (?:aujourd['’]hui|l['’]instant|le moment)))*[.!?]*", re.I
)
UNNAMED = re.compile(r"(?:it|this|that|these|those|[çc]a|cela|ceci)(?:,?\s+" + STOP_TIME + r")?", re.I)
ROLE_CONSTRAINT = re.compile(
    r"^(?:use|using|assign|assigning|select|selecting)\s+(?P<role>.+?)(?:\s+(?:as|for|to)\b.*)?$", re.I
)
RETRIEVAL_CONSTRAINT = re.compile(
    r"^(?:search(?:ing)?|read(?:ing)?|look(?:ing)?\s+up|quer(?:y|ying)|retriev(?:e|ing)"
    r"|(?:use|using)\s+(?:the\s+)?Knowledge Search)\b",
    re.I,
)
STOP_REQUEST = re.compile(
    r"^" + STOP_LEAD + r"(?P<verb>" + STOP_WORDS + r")\s+(?P<target>(?!(?:button|command|condition|criteria|criterion|state)\b).+)$", re.I
)
# These verbs also name engineering work: "terminate the cable", "suspend the beam". They stop only a run.
ENGINEERING_VERB = re.compile(r"(?:terminate|suspend(?:s|ez|re|es)?|interrupt|interromp(?:s|ez|re|es)|discontinue)", re.I)
RUN_NOUN = re.compile(WORK_NOUN + r"|simulations?|solve(?:rs?)?|programs?|commands?|servers?|programmes?|commandes?|serveurs?|solveurs?"
                      r"|training|rendering|indexing|crawl(?:s|ing)?|processing|parsing|polling|logging|monitoring|meshing|sync(?:ing|hroni[sz]ation)?"
                      r"|compil(?:ation|ing)|conversions?|evaluations?|inference|benchmarks?|computations?|optimi[sz]ations?|backups?|renders?"
                      r"|scans?|quer(?:y|ies)|sessions?|workflows?|loops?|threads?|containers?|services?|daemons?|workers?|batch(?:es)?|searches"
                      r"|entra[\u00ee]nements?|rendus?|indexations?|compilations?|synchronisations?|sauvegardes?|requ[\u00ea]tes?|boucles?", re.I)
# "the pipe run" and "the server cabinet" name a part of a building, and no run of a program.
RUN_PART = re.compile(r"(?:pipe|piping|cable|conduit|duct|wire|wiring|stair|tray|feeder|service|load)[ -](?:runs?|loops?|threads?)\b"
                      r"|(?:servers?|services?|containers?|program|command|test|workers?|loop)[ -](?:cabinets?|racks?|rooms?|enclosures?|cables?|trays?|rails?|leads?"
                      r"|pipes?|ducts?|lines?|cores?|panels?|frames?|beams?|platforms?|lifts?|shafts?|pits?|points?|ports?)\b", re.I)
HANGING = re.compile(r"\bfrom\s+(?:the|a|an|two|three|four|\d+)\s+(?:\w+\s+)?(?:ceilings?|cranes?|roofs?|slabs?|beams?|hooks?|truss(?:es)?|girders?|gantr(?:y|ies)|cables?|chains?|rods?)\b", re.I)
# "Stop writing to the database", "arr\u00eate d'\u00e9crire": the order names an action of the assistant.
OWN_ACTION = re.compile(r"(?!(?:bearing|spring|housing|casing|ring|string|ceiling|piping|wiring|cladding|coupling|railing)\b)[a-z]{2,}ing\b"
                        r"|(?:de\s+|d['\u2019])[^\W\d_]+(?:er|ir|re)\b", re.I)
USAGE_RESTRICTION = re.compile(
    r"(?:using\b|(?:de\s+|d['’])utiliser\b|"
    r"(?:writing|answering|responding|speaking|listing|citing|formatting)\s+(?:in|with|using)\b|"
    r"(?:de\s+|d['’])(?:r[ée]pondre|parler|[ée]crire|lister|citer)\s+(?:en|avec)\b|"
    r"(?:de\s+|d['’])(?:me|te|nous|vous)\s+[^\W\d_]+(?:er|ir|re)\b[^.!?]*\b(?:r[ée]ponses?|messages?|replies|responses|answers?)\b|"
    r"[^\W\d_]+ing\b[^.!?]*\b(?:replies|responses|answers|messages)\b)", re.I)
PREPOSITION = frozenset("at by for from in into of on over to under with within a au aux avec dans de des du en entre par pour sur".split())
QUESTION_TAIL = r"\s*(?:what|which|who|why|when|where|how|is|are|does|do|should|can|quel(?:le)?s?|pourquoi|comment|qui|que|est-ce)\b"


def stop_request(clause):
    """Return the match of a stop order with its target. A sentence about engineering work or a question is no stop order."""
    match = STOP_REQUEST.fullmatch(clause)
    if match is None or ENGINEERING_VERB.fullmatch(match["verb"]) and HANGING.search(match["target"]):
        return None
    target = match["target"].strip(" .!?")
    # A restriction on what the agent uses does not name a task to cancel.
    if USAGE_RESTRICTION.match(target):
        return None
    head = []
    for word in re.findall(r"[^\W_]+", RUN_PART.sub(" ", target))[:4]:
        if search_key(word) in PREPOSITION:
            break
        head.append(word)
    if EVERYTHING.fullmatch(target) or UNNAMED.fullmatch(target) or any(RUN_NOUN.fullmatch(word) for word in head):
        return match
    verb = ENGINEERING_VERB.fullmatch(match["verb"])
    if verb:
        return None
    return match if OWN_ACTION.match(target) or not re.search("[:;]" + QUESTION_TAIL, target, re.I) else None


def foreign_stop_request(clause):
    """Recognize an unambiguous work stop in four additional languages, without using model output."""
    if clause.lstrip().startswith("¿") or clause.rstrip().endswith(("?", "？")):
        return None
    text = clause.strip().strip(" .!?。！？")
    if not text or "\ufff0" in text:
        return None
    spanish = re.fullmatch(
        r"(?:por\s+favor\s+)?(?:cancela|cancele|cancelad|det[ée]n|detenga|detened|suspende|suspenda|interrumpe|interrumpa)\s+(?P<target>.+)",
        text, re.I)
    if spanish and re.search(r"\b(?:tareas?|trabajos?|operaciones?|procesos?|ejecuciones?|migraciones?)\b", spanish["target"], re.I):
        target = spanish["target"]
        all_work = re.fullmatch(r"(?:todo el trabajo|todos los trabajos|todas las tareas|todas las operaciones|todos los procesos)"
                                r"(?:\s+(?:ahora(?: mismo)?|inmediatamente))?", target, re.I)
        return dict(scope="all" if all_work else "target", target=target)
    ukrainian = re.fullmatch(r"(?:негайно\s+)?(?:припини|припиніть|зупини|зупиніть|скасуй|скасуйте)\s+(?P<target>.+)", text, re.I)
    if ukrainian and re.search(r"\b(?:робот\w*|завдан\w*|операц\w*|процес\w*|виконан\w*)\b", ukrainian["target"], re.I):
        target = ukrainian["target"]
        all_work = re.fullmatch(r"(?:всю|усю)\s+роботу|(?:всі|усі)\s+(?:завдання|операції|процеси)", target, re.I)
        return dict(scope="all" if all_work else "target", target=target)
    japanese = re.fullmatch(
        r"(?P<target>.+(?:作業|仕事|タスク|処理|実行))を?(?:今すぐ)?(?:中止|停止|キャンセル|やめて|止めて)(?:してください|しろ|して|する)?", text)
    if japanese and not re.search(r"(?:しない|しなく|やめない|止めない)", text):
        target = japanese["target"]
        all_work = re.fullmatch(r"(?:すべて|全て|全部|一切)の?(?:作業|仕事|タスク|処理|実行)", target)
        return dict(scope="all" if all_work else "target", target=target)
    chinese = re.fullmatch(r"(?:请)?(?:取消|停止|终止|中止)(?P<target>.+)", text)
    if chinese and re.search(r"(?:任务|工作|作业|流程|进程|操作|运行)", chinese["target"]):
        target = chinese["target"]
        all_work = re.fullmatch(r"(?:所有|全部|一切)(?:的)?(?:工作|任务|作业|操作|运行)", target)
        return dict(scope="all" if all_work else "target", target=target)
    return None



def reads_stop_orders(clause, joined, start):
    """Recognize stop orders as the object of a request to read orders from text."""
    before = clause[start:joined.start()].lstrip()
    return (joined[0].strip().casefold() == "and" and RETRIEVAL_CONSTRAINT.match(before)
            and re.search(r"\borders\b", before, re.I)
            and re.match(r"stop\s+orders\s+from\s+(?:a|the|this|that)\s+(?:sentence|paragraph|prompt|message|text)\b",
                         clause[joined.end():], re.I))


def stop_parts(clause, source=None):
    """Split "review A and stop B" and "stop A and stop B" before each further stop order."""
    source = clause if source is None else source
    parts, start = [], 0
    for joined in STOP_JOINED.finditer(clause):
        if reads_stop_orders(clause, joined, start):
            continue
        described = STOP_DUTY.search(clause[start:joined.start()]) and (
            re.search(r"\w", joined[0]) or re.match(r"\w+\s+(?:and|or|et|ou)\s", clause[joined.end():], re.I))
        if not described and (stop_request(clause[joined.end():]) or foreign_stop_request(clause[joined.end():])):
            parts.append(source[start:joined.start()].strip())
            start = joined.end()
    return [part for part in (*parts, source[start:].strip()) if part]
# "You start, stop and correct its steps" states who does the work. "You run, stop the job" gives an order.
STOP_DUTY = re.compile(r"(?:^|[:;(]\s*)(?:you|they|we|who)\s+(?:\w+,\s*)*(?:start|launch|begin|open|create)(?:,\s*\w+)*$", re.I)
RESUME_REQUEST = re.compile(r"^(?:please\s+)?(?:continue|resume|carry on)\b", re.I)
GOAL_ACTION = re.compile(r"(?:please\s+)?(?:audit|assess|calculate|check|compare|design|determine|discuss|"
                         r"draft|evaluate|execute|explain|fix|inspect|outline|plan|propose|recommend|review|show|trace|verify|discute[rz]?|examine[rz]?|planifie[rz]?|propose[rz]?|vérifie[rz]?)\b", re.I)
GOAL_SUBJECT = (
    r"(?:an?\s+|the\s+)?(?:software\s+(?:architecture|design|requirements?|implementation)|source code|"
    r"(?:mechanical|electrical|structural|architectural)\s+design|(?:structural\s+)?load case|"
    r"bearing clearance|shim thickness|voltage (?:drop|loss))\b"
)
PLAN_OUTCOME = re.compile(r"(?:(?:give|provide|write)\s+)?(?:an?\s+)?(?:implementation\s+plan|plan\s+for\s+(?:its\s+)?implementation)\b", re.I)
OUTLINE_IMPLEMENTATION = re.compile(r"^(?:outline|draft)\s+(?:(?P<possessive>its)|the|an?)\s+implementation\s+plan\b", re.I)
PLAN_REQUEST = re.compile(r"^(?:please\s+)?(?:plan|planifie[rz]?)\b", re.I)
EXPLICIT_PREREQUISITE = re.compile(r"\b(?:only after|provided that|à condition que)\s+(?P<condition>.+)$", re.I)
SERVICE_ARCHITECTURE = re.compile(r"\b(?:service\s+architecture|architecture\s+for\s+(?:the|this)\s+service)\b", re.I)
DESIGN_REFERENCE = re.compile(r"\b(?:its\s+implementation|implementation\s+of\s+(?:that|this|the\s+proposed)\s+(?:design|architecture))\b", re.I)
COMPARISON = re.compile(r"^(?:please\s+)?compare\b|\b(?:trade-offs?|tradeoffs?)\b", re.I)
GOAL_JOIN = re.compile(
    rf"(?:,\s*(?:(?:and(?: then)?|then|et(?: puis)?|puis)\s+)?|(?<!\s)\s+(?:and(?: then)?|then|et(?: puis)?|puis)\s+)"
    rf"(?={GOAL_ACTION.pattern}|{GOAL_SUBJECT}|{PLAN_OUTCOME.pattern})", re.I,
)
ROLE_ORDER = re.compile(
    r"^(?:please\s+)?(?:use|assign|select)\s+(?P<roles>.+?)"
    r"\s+(?:(?:as\s+(?:the\s+)?reviewer\s+)?to\s+|for\s+)(?P<subject>.+)$", re.I
)
ROLE_WAIT = re.compile(r"\b(?:and\s+wait|et\s+attend(?:s|ez|re))$", re.I)
LOAD_ORDER = re.compile(r"^(?:please\s+)?(?:load|charge(?:r|z)?)\s+(?P<role>.+?)"
                        r"(?:\s*,?\s+(?:and\s+wait|et\s+attend(?:s|ez|re)))?$", re.I)
FRENCH_REVIEW = re.compile(
    r"^(?:(?:please|veuillez|merci\s+de|s['’]il\s+(?:te|vous)\s+pla[îi]t,?)\s+)?(?:v[ée]rifi(?:e[rsz]?)|contr[ôo]le[rsz]?|reli(?:s|sez|re)"
    # "compare" and "examine" are also English. The next words decide.
    r"|(?:compare|examine)(?=\s+(?:(?:le|la|les|un|une|des|du|ce|cet|cette|ces|mon|ma|mes|ton|ta|tes|son|sa|ses|nos|notre|votre|vos|leurs?|chaque)\s"
    r"|[ld]['’]|[^\n]*\s(?:et|avec|aux?)\s))|compare[rz]|inspecte[rsz]?|examine[rz]|ouvr(?:e|es|ez|ir)|li(?:s|sez|re)|importe[rsz]?|exporte[rsz]?|converti(?:s|ssez|r)"
    r"|enregistre[rsz]?)\b", re.I
)
AUDIT_REQUEST = re.compile(r"^(?:please\s+)?(?:audit|check|compare|inspect|open|read|review|trace|verify|import|export|convert|save)\b|"
                           + FRENCH_REVIEW.pattern, re.I)
SUPPLIED_ONLY = re.compile(r"\b(?:using\s+only|from\s+only|supplied|provided|uniquement|fournie?s?)\b", re.I)
LOCAL_PROCEDURE = re.compile(r"\b(?:checklist|procedure|standards?|code requirements?|proc[ée]dures?|normes?|liste\s+de\s+contr[ôo]le)\b", re.I)
TASK_MATCH_FIELDS = ("task_id", "revision", "owner", "scope")
DRAFTING = ("engineering-writing", "engineering-controlled-language")
RECONSTRUCTION = "request CAD reconstruction correction execution"
RECONSTRUCTION_SECTIONS = {
    "engineering-discussion": "handoff-to-an-encoded-procedure",
    "knowledge-search": "follow-an-encoded-procedure",
}


def routing_decision(intent, operation, mode, evidence, reason, next_action, *,
                     owner=None, readers=(), skills=(), subject=None,
                     revision=None, constraints=(), **further):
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
        **further,
    }


def _mask_instruction(match, *, delimiters=False):
    if match["fence"]:
        return re.sub(r"[^\n]", " ", match[0])
    return "\ufff0" + ("\ufff0" if delimiters else " ") * (len(match[0]) - 1)


def active_clauses(prompt, *, offsets=None):
    """Mask quoted and fenced data before recognizing conversational instructions."""
    masked = INACTIVE_TEXT.sub(_mask_instruction, prompt)
    clauses, constraints, original = [], [], []
    def add(active, raw, position):
        clauses.append(active)
        original.append(raw)
        if offsets is not None:
            offsets.append(position)

    start = 0
    # A boundary must not consume spaces used to mask the tail of a quoted value.
    delimited = INACTIVE_TEXT.sub(lambda part: _mask_instruction(part, delimiters=True), prompt)
    for boundary in (*CLAUSE_BREAK.finditer(delimited), None):
        if boundary and reads_stop_orders(delimited, boundary, start):
            continue
        end = boundary.start() if boundary else len(masked)
        active = masked[start:end].strip()
        chunk = prompt[start:end]
        raw = chunk.strip()
        position = start + len(chunk) - len(chunk.lstrip())
        if reminder := REMINDER.match(active):
            active, raw = active[reminder.end():], raw[reminder.end():]
            position += reminder.end()
        # "stop, REASON" and "REQUEST, stop": the stop order is a clause of its own.
        head, comma, tail = active.partition(",")
        body, last, edge = active.rpartition(",")
        if comma and STOP_ALONE.fullmatch(head.strip()) and tail.strip():
            raw_head, comma, raw_tail = raw.partition(",")
            add(head.strip(), raw_head.strip(), position)
            position += len(raw_head) + len(comma) + len(raw_tail) - len(raw_tail.lstrip())
            active, raw = tail.strip(), raw_tail.strip()
        elif last and STOP_ALONE.fullmatch(edge.strip()) and body.strip():
            raw_body, comma, raw_edge = raw.rpartition(",")
            add(edge.strip(), raw_edge.strip(), position + len(raw_body) + len(comma) + len(raw_edge) - len(raw_edge.lstrip()))
            active, raw = body.strip(), raw_body.strip()
        if re.fullmatch(r"(?:please\s+)?(?:leave|keep)\s+.+\s+unchanged", active, re.I):
            constraints.append(raw)
        elif NEGATED.match(active) and not UNCERTAINTY.match(active) and not (
                STOP_ALONE.fullmatch(active) and not RETRIEVAL_CONSTRAINT.match(active)):
            constraints.append(raw)
        elif active.strip("\ufff0 "):
            add(active, raw, position)
        if boundary:
            start = boundary.end()
    return clauses, constraints, original


ACTION = (r"(?:audit|carry on|check|compare|continue|correct|examine|execute|explain|find|fix|inspect|investigate|open|plan"
          r"|prepare|propose|read|repair|resume|review|send|show|summari[sz]e|test|verify|v[ée]rifie\w*|corrige\w*|r[ée]pare\w*)\b")
STOP_JOINED = re.compile(r"(?:,\s*(?:(?:and|then|et|puis|y|і)\s+)?|(?<!\s)\s+(?:and|then|et|puis|y|і)\s+)(?=(?:" + STOP_WORDS + r"\s|cancela\b|cancele\b|det[ée]n\b|suspende\b|interrumpe\b|припини\b|зупини\b|скасуй\b|取消|停止|中止|すべて|全て|全部))", re.I)
STOP_THEN = re.compile(
    r"\s+(?:and|et)\s+(?=(?:continue[rz]?|resume|carry on|reprends|reprenez|fix|repair|review|check|audit|explain|v[ée]rifie[rz]?)\b)", re.I
)


EFFECT_WORD = r"(?:alter|chang|delet|edit|modif|mov|overwrit|remov|renam|replac|touch|supprim|d[ée]plac)\w*"
# "Review bay 5, do not touch bay 4" and "review bay 5 without touching bay 4": the restriction stays in the clause.
RESTRICTION = re.compile(
    r"\b(?:(?:do\s+not|don['’]?t|never|without|ne|sans)\s+(?:\w+ly\s+)?" + EFFECT_WORD + r"|(?:leave|leaving|keep|keeping)\s+(?=[^,]*\bunchanged\b))"
    r"(?:(?!\s+(?:and|then|but|et|puis)\s+" + ACTION + r")[^,]|,(?=\s*(?:(?:and|or|et|ou)\s+)?#?\d))*", re.I
)
RESTRICTION_END = re.compile(r"(?:,\s*(?:(?:and|then|but|et|puis)\s+)?|\s+(?:and|then|but|et|puis)\s+)(?=" + ACTION + ")", re.I)
REVIEW_PREREQUISITE = re.compile(
    r"^(?:please\s+)?(?:do\s+not|don['’]t)\s+(?:start|begin|proceed)\s+before\s+(?:you\s+)?"
    r"(?=(?:review|check|verify|audit)\b)", re.I,
)
NUMBER_LIST = re.compile(r"(?=.*\d)(?:\b(?:and|or|to|et|ou|no)\b|[\s\d.,/#&+-])+", re.I)


def request_names(prompt):
    """Return the clauses that can name the subject, their source text and the clauses without restrictions.

    A restriction in its own sentence and a stop order name no subject. A restriction inside a clause stays in the
    first two results. A quotation names the subject only when no other word of the request does.
    """
    names, originals = [], []
    clauses, constraints, original = active_clauses(prompt)
    # "Do not touch bay 4, review bay 5" holds a request after the restriction.
    for constraint in constraints:
        if following := RESTRICTION_END.search(masked_text(constraint)):
            clauses, original = [*clauses, constraint[following.end():]], [*original, constraint[following.end():]]
        elif prerequisite := REVIEW_PREREQUISITE.match(masked_text(constraint)):
            # Recall can supply evidence for the review. The routing clauses retain the original restriction.
            object_request = constraint[prerequisite.end():]
            clauses.append(object_request)
            original.append(object_request)
    for clause, raw in zip(clauses, original):
        if len(parts := stop_parts(clause)) > 1:
            clause = raw = parts[0]
        if STOP_ALONE.fullmatch(clause):
            continue
        if stop_request(clause):
            following = STOP_THEN.search(clause)
            if not following:
                continue
            clause = raw = clause[following.end():]
        if names and NUMBER_LIST.fullmatch(clause):
            # "Pumps 1, 2; 3" continues the list of the clause before.
            names[-1], originals[-1] = f"{names[-1]}, {clause}", f"{originals[-1]}, {raw}"
            continue
        names.append(clause)
        originals.append(raw)
    if (names or not clauses and not constraints) and not names_object(names, FUNCTION_WORDS | GENERIC_WORDS):
        quoted = [found[0].strip("\"'`“”‘’«» ") for raw in (originals or [prompt])
                  for found in INACTIVE_TEXT.finditer(raw) if not found["fence"]]
        names, originals = names + quoted, originals + quoted
    subjects = [RESTRICTION.sub(" ", clause) for clause in names]
    return names, originals, subjects if subjects != names else None


# "Exclude the roof", "Skip bay 5": the whole clause is an exclusion.
EXCLUSION_CLAUSE = re.compile(
    r"^(?:please\s+)?(?:exclud(?:e|ing)|exclure|exclu(?:s|ez)|en\s+excluant|skip|ignore[rz]?|except|sauf|hormis"
    r"|(?:apart|aside)\s+from|leave\s+[^,()]+?\s+alone)\b", re.I
)
# "Audit bay 4, exclude the roof", "Audit bay 4 except the roof": the exclusion is a part of the clause.
EXCLUSION_PART = re.compile(
    r"(?:(?:[,:(]|(?<=\s)[-\u2013\u2014]+(?=\s)|(?<=\s)(?:and|but|then|et|mais|puis)(?=\s))\s*(?:(?:and|but|then|et|mais|puis)\s+)?(?:please\s+)?"
    r"(?:(?:exclude|exclure|exclu(?:s|ez)|skip|ignore[rz]?)\b(?!\s*(?:[,)]|and\b|or\b|et\b|ou\b|$))"
    r"|(?:leave|leaving)\s+[^,()]+?\s+alone\b|not\s+(?=the\s|(?:[^\W\d]+\s+)?[^\s,()]*\d))"
    r"|(?:(?<=[\s,])\(\s*|(?<=[\s,(]))(?<!\bthe\s)(?<!\ban\s)(?:excluding|en\s+excluant|except|sauf|hormis|other\s+than|(?:apart|aside)\s+from)\b)"
    r"(?:(?!\s+(?:and|then|but|et|puis)\s+" + ACTION + r")[^,)])*\)?", re.I
)
# "The roof is out of scope", "the roof must not change": the words before the verb name the object.
SCOPE_STATEMENT = re.compile(
    r"\b(?P<verb>is|are|stays?|remains?|(?<!\bto\s)be|est|sont|reste(?:nt)?)\s+(?:(?:now|currently|also|both|all|aussi)\s+)?"
    r"(?:out\s+of\s+scope|excluded|hors\s+p[\u00e9e]rim[\u00e8e]tre|exclue?s?)\b"
    r"|\b(?:out\s+of\s+scope|hors\s+p[\u00e9e]rim[\u00e8e]tre)(?=\s*(?:[,)]|$))"
    r"|(?P<preserve>\b(?:must|shall)\s+not\s+change\b)(?=\s*(?:[,)]|$)|\s+(?:and|then|but)\s+" + ACTION + r")", re.I
)
PLURAL_VERBS = {"are", "stay", "remain", "sont", "restent"}
STATEMENT_LEADS = (
    re.compile(r"(?<=[\s,])(?:while|whereas|although|though|but|since|because|with|alors\s+qu(?:e\s+|['\u2019])|tandis\s+qu(?:e\s+|['\u2019])"
               r"|mais|sachant\s+qu(?:e\s+|['\u2019])|car|puisqu(?:e\s+|['\u2019])|avec)(?:(?<!\w)|\s+|$)", re.I),
    re.compile(r"[,:]\s*(?:(?:and|et)\s+)?|(?<=\s)[-\u2013\u2014]+\s+", re.I),
    re.compile(r"(?<=\s)(?:and|et)\s+", re.I),
)
# A clause that starts with one of these words asks for work or for an answer.
REQUEST_START = re.compile(
    r"(?:(?:please|now|then|also|so|ok(?:ay)?|(?:can|could|would|will)\s+you|(?:i|we)\s+(?:want|need)(?:\s+you)?\s+to|let['\u2019]?s"
    r"|(?:peux|pouvez|pourrais|pourriez)[- ](?:tu|vous)|merci\s+de|veuillez)[,\s]+)*(?:" + ACTION +
    r"|(?:add|analy[sz]e|answer|assess|build|calculate|choose|compute|convert|create|describe|design|determine|document|draft|draw"
    r"|estimate|evaluate|export|generate|give|identify|implement|import|improve|list|load|look|make|measure|model|optimi[sz]e|redo|refactor"
    r"|run|search|select|size|start|tell|update|validate|write"
    r"|audite[rz]?|analyse[rz]?|calcule[rz]?|compare[rz]?|contr\u00f4le[rz]?|cr\u00e9e[rz]?|dessine[rz]?|\u00e9value[rz]?|examine[rz]?|explique[rz]?"
    r"|inspecte[rz]?|liste[rz]?|mesure[rz]?|propose[rz]?)\b)", re.I
)
YES_NO_QUESTION = re.compile(r"(?:is|are|was|were|should|does|do|can|est-ce)\s+\S", re.I)
QUESTION_WORD = re.compile(
    r"\b(?:what|which|who|why|when|where|how|if|whether|that|quel(?:le)?s?|pourquoi|comment|qui|que|si)\b", re.I)


RESTRICTION_WORD = re.compile(
    r"\b(?:exclud(?:e[sd]?|ing)|out\s+of\s+scope|hors\s+p[ée]rim[èe]tre|exclure)\b", re.I
)


def masked_text(value):
    return INACTIVE_TEXT.sub(lambda found: " " * len(found[0]), value)


def scope_statements(clause):
    """Return the span of each scope or preservation statement, and the state of the rest.

    The second value is True when the words before the first part ask for work.
    """
    spans, whole = [], False
    for found in SCOPE_STATEMENT.finditer(clause):
        if spans and found.start() < spans[-1][1]:
            continue
        floor = spans[-1][1] if spans else 0
        head = clause[floor:found.start()]
        opening = head.rfind("(")
        stop = RESTRICTION_END.search(clause, found.end())
        stop = stop.start() if stop else len(clause)
        if opening > head.rfind(")"):
            closing = clause.find(")", found.end())
            begin, stop = floor + opening, closing + 1 if closing >= 0 else len(clause)
        else:
            begin = None
            work = REQUEST_START.match(head)
            numbered = found_number.start() if (found_number := re.search(r"\d", head)) else len(head)
            plural = (found["verb"] or "").casefold() in PLURAL_VERBS
            for level, pattern in enumerate(STATEMENT_LEADS):
                leads = [lead for lead in pattern.finditer(head) if floor or lead.start()]
                asked = max((lead.end() for lead in leads if REQUEST_START.match(head, lead.end())), default=0)
                starts = [lead for lead in leads if lead.start() >= asked and not head[lead.end():lead.end() + 1].isdigit()
                          and (work or asked or level < 2 and numbered < lead.start() and not plural)]
                if starts:
                    # "the roof, the doors and the walls are excluded" names a list; "the roof is excluded" names one object.
                    begin = floor + starts[0 if level and plural else -1].start()
                    break
        subject = clause[floor if begin is None else begin:found.start()].strip(" ,:(-\u2013\u2014")
        if YES_NO_QUESTION.match(subject) or QUESTION_WORD.match(subject) and QUESTION_WORD.sub("", subject, count=1).strip():
            continue
        if found["preserve"] and re.search(r"\b(?:that|which)$", subject, re.I):
            continue
        if begin is None:
            if not (found["verb"] or found["preserve"]) and REQUEST_START.match(head):
                continue
            if REQUEST_START.match(head):
                if QUESTION_WORD.search(head):
                    continue
                # "Audit bay 4 the roof is excluded": no word separates the work from the exclusion. Both keep the clause.
                whole = True
            begin = floor
        spans.append((begin, stop))
    return spans, whole


def request_parts(prompt, *, include_scope_statements=True):
    """Return goals and restrictions in source spelling, with optional inclusion of mixed scope statements as goals."""
    clauses, constraints, original = active_clauses(prompt)
    goals, limits = [], []

    def restriction(value):
        following = RESTRICTION_END.search(masked_text(value))
        limits.append(value[:following.start()] if following else value)
        if following:
            goals.append(value[following.end():])

    for constraint in constraints:
        restriction(constraint)
    for clause, raw in zip(clauses, original):
        if EXCLUSION_CLAUSE.search(clause):
            restriction(raw)
            continue
        stated, whole = scope_statements(clause)
        if whole and include_scope_statements:
            limits.append(raw)
            goals.append(raw)
            continue
        if goals and NUMBER_LIST.fullmatch(clause):
            # "Pumps 1, 2; 3" continues the list of the clause before.
            goals[-1] = f"{goals[-1]}, {raw}"
            continue
        aligned = all(left == right or left in "\ufff0 " for left, right in zip(clause, raw))
        clause = clause.ljust(len(raw)) if aligned else clause
        source, kept, end = raw if aligned else clause, [], 0
        for start, stop in sorted([*stated, *(found.span() for pattern in (RESTRICTION, EXCLUSION_PART) for found in pattern.finditer(clause))]):
            if start < end:
                continue
            kept.append(re.sub(r"(?:^|[\s,]+)(?:and|but|then|et|mais|puis)[\s,]*$", "", source[end:start], flags=re.I))
            limits.append(source[start:stop])
            end = stop
        goals.append(" ".join(filter(None, (part.strip(" ,;") for part in (*kept, source[end:])))) if kept else source)

    def ordered(values, lead, edge=" ,;.()"):
        cleaned = [re.sub(lead, "", value.strip(edge), flags=re.I) for value in values]
        return sorted(filter(None, cleaned), key=lambda value: prompt.find(value) % (len(prompt) + 1))

    return (ordered(goals, r"^(?:and|but|et|mais)\s+"),
            ordered(limits, r"^(?:(?:and|but|then|while|whereas|although|though|since|because|with|et|mais|puis|car|avec"
                            r"|(?:alors|tandis|sachant)\s+que|puisque)\s+|(?:alors|tandis|sachant)\s+qu['\u2019]|puisqu['\u2019])+",
                    " ,;:.()-\u2013\u2014"))


# "- fix valve V3", "2) fix valve V3", "- [ ] fix valve V3": the mark of a list item is no word of the request.
ITEM_MARK = re.compile(r"\s*(?:(?:[-*+\u2022\u2023\u25aa\u2013\u2014]|\d{1,3}[.)]|[a-z]\)|\[[ xX]?\])\s+)+")
EMPHASIS = re.compile(r"(?<![\w*/])(\*{1,3})(?=\w)[^*\n]*(?<=[\w.,:;!?)])(\*{1,3})(?![\w*])")
# "Cancel my last request" stops the earlier request. The words after it are a request of their own.
CANCELLED_REQUEST = re.compile(
    r"(?:please\s+)?(?:cancel|withdraw|drop|annule[rz]?)\s+(?:my|the|that|this|your|ma|mon|la|le|cette)\s+(?:(?:last|previous|earlier|derni[èe]re?)\s+)?"
    r"(?:requests?|instructions?|questions?|messages?|prompts?|demandes?)(?:\s+pr[ée]c[ée]dente?)?(?=\s*(?:$|[,.;!]|(?:and|then|et|puis)\s))", re.I)


def request_work(prompt, parts=None):
    """Return the kinds of work and the permissions that a request states. It selects no route and grants no permission."""
    from .requests import work

    def pair(value):
        value = re.sub(r"\s{2,}", " ", value)  # a pattern reads a long run of spaces again from each space
        value = value[found.end():] if (found := ITEM_MARK.match(value)) else value
        masked = INACTIVE_TEXT.sub(lambda found: "\ufff0" * len(found[0]), value)
        marks = [found.span(group) for found in EMPHASIS.finditer(masked) for group in (1, 2)]
        if marks:
            kept = list(zip([0, *(end for _, end in marks)], [*(start for start, _ in marks), len(value)]))
            masked, value = ("".join(source[start:end] for start, end in kept) for source in (masked, value))
        return masked, value

    goals, limits = request_parts(prompt) if parts is None else parts
    stops, clauses, foreign_stops = [], [], []
    foreign_question = prompt.rstrip().endswith(("?", "？")) and len(active_clauses(prompt)[0]) == 1
    for goal in goals:
        for part in stop_parts(pair(goal)[1]):
            masked, part = pair(part)
            communication = STOP_REQUEST.fullmatch(masked.strip())
            if communication and USAGE_RESTRICTION.match(communication["target"]):
                # The order changes reply form; it grants no cancellation permission.
                continue
            if not foreign_question and foreign_stop_request(masked.strip()):
                foreign_stops.append(part)
                continue
            if STOP_ALONE.fullmatch(masked.strip()):
                stops.append((masked, part))
                continue
            if cancelled := CANCELLED_REQUEST.match(masked):
                stops.append((masked[:cancelled.end()], part[:cancelled.end()]))
                rest = re.compile(r"[\s,.;!]*(?:(?:and|then|et|puis)\s+)*", re.I).match(masked, cancelled.end()).end()
                masked, part = masked[rest:], part[rest:]
                if not masked:
                    continue
            if stop_request(masked):
                following = STOP_THEN.search(masked)
                end = following.start() if following else len(part)
                stops.append((masked[:end], part[:end]))
                if not following:
                    continue
                masked, part = masked[following.end():], part[following.end():]
            clauses.append((masked, part))
    result = work(clauses, [pair(value) for value in limits], stops)
    if foreign_stops:
        permission = result["permissions"]["cancellation"]
        permission["requested"].extend(foreign_stops)
        permission["state"] = "limited" if permission["refused"] else "requested"
    return result


# "Any", "each" and "every" state the reach of an order: "stop any further work", "without changing any file".
INDEFINITE = r"(?:an?|une?)\b(?!\s+(?:single|seule?)\b)"
DEFINITE = r"(?:the|this|these|those|my|your|our|all|it|them|le|la|les|ce|cette|ces|mon|ma|mes|notre|nos|tout|toute?s|tous)\b"
# "Without changing a file" and "without touching a public interface" protect the work, and they stay orders.
DESCRIBED_WITHOUT = re.compile(
    r"(?!\w+\s+(?:\w+ly\s+)?(?:alter|chang|edit|modif|touch)\w*\s+(?:\S+\s+){1,4}?(?:files?|fichiers?|code|tests?|interfaces?|modules?|names?|drawings?"
    r"|documents?|functions?|class(?:es)?|scripts?|api|schemas?|contracts?)\b)"
    r"(?:without|sans)\s+(?:\w+ly\s+)?\w+\s+" + INDEFINITE, re.I)
# "Stop a run now" and "stop an agent that you started" stay orders: the target names a present run or a person of the discussion.
# "Stop an upload to the archive" stays an order too: a description states when the function stops its object.
DESCRIBED_STOP = re.compile(r"(?=.*\b(?:after|when|once|for \d+|its|apr[\u00e8e]s|quand|lorsqu\w+|d[\u00e8e]s|son|sa|ses)\b)(?!.*\b" + STOP_TIME + r"$)(?!.*\b(?:please|merci|running|currently|en cours|i|me|my|we|us|our|you|your|je|nous|tu|vous)\b)"
                            + INDEFINITE, re.I)
# "Without renaming a column and leave the drawing unchanged", "stop a timer and the pump": a second object of its own.
FURTHER_ORDER = re.compile(r"(?:\b(?:and|or|but|et|ou|mais)|,)\s+(?:(?:then|puis)\s+)?(?:" + DEFINITE
                           + r"|(?:leave|keep|do\s+not|don['’]?t|never|no|not|without|ne|sans)\b)", re.I)
FUNCTION_NOUN = re.compile(r"(?:(?:the|an?|la|le|une?)\s+)?(?:helper|function|method|class|script|fonction|m[ée]thode|classe)\b", re.I)
# The start of an order for the assistant: a courtesy, work on present things, or an object that the project holds.
ORDER_START = re.compile(
    r"(?:please|pls|kindly|you|can|could|would|will|let['’]?s|i|we|veuillez|merci|now|then"
    r"|fix|repair|correct|refactor|review|audit|continue|resume|execute|investigate|inspect|examine|update|improve"
    r"|build|implement|develop|design|find|search|look|check|explain"
    # A new part of a program is work for the assistant: "write a reader without deleting an old test".
    r"|(?:write|create|add|make|introduce|generate|[ée]cri\w+|ajoute\w*|cr[ée]e\w*)\s+(?:an?|une?)\s+(?:[\w-]+\s+){0,3}?(?:parser|reader|writer|helper|function|method"
    r"|class|module|script|test|command|cache|interface|tool|check|feature|fonction|m[ée]thode|classe|outil)"
    r"|corrige\w*|r[ée]pare\w*|v[ée]rifie\w*|reprend\w*|continue\w*|ex[ée]cute\w*)\b|[^\W\d_]+\s+" + DEFINITE, re.I)
NAMED_THING = re.compile(r"\ufff0|[\w-]/[\w-]|\w_\w|\b[\w-]+\.[a-z]{2,4}\b", re.I)


def described_function(text, names):
    """Read a text for the search of functions: None for another search or for a text without a stop order and a restriction.

    `search` holds the words that `request_names` leaves out. `text` holds the clauses that describe a function, and `order` the
    rest of the text. `order` is None when no part describes one. "Stop a process group after its launcher ended" and "write an archive without overwriting an
    existing file" describe one. An order names a definite object, everything, nothing or any object, or it addresses the
    assistant. A sentence that starts with a negation is always an order. A doubt keeps the order, and the search reads its words.
    """
    if text is None or "helpers" not in names or not set(names) <= set(PASSAGE_SOURCES):
        return None
    clauses, constraints, original = active_clauses(text)
    search, kept, described = [], list(constraints), []
    for clause, raw in zip(clauses, original):
        orders, found, shown = [], False, raw
        for part in stop_parts(clause):
            if STOP_ALONE.fullmatch(part) or not (stop := stop_request(part)):
                orders += [part] * bool(STOP_ALONE.fullmatch(part))
                continue
            target = stop["target"].strip(" .!?")
            if EVERYTHING.fullmatch(target) or UNNAMED.fullmatch(target):
                orders.append(part)
                continue
            search.append(part)
            following = STOP_THEN.search(part)
            if following:
                target = part[stop.start("target"):following.start()]
            if stop.start("verb") or not DESCRIBED_STOP.match(target) or FURTHER_ORDER.search(RESTRICTION.sub(" ", target)):
                orders.append(part)
                continue
            found = True
            if following and ORDER_START.match(part, following.end()):
                orders.append(part[following.end():])
        spans = [*RESTRICTION.finditer(clause)]
        lead = clause[:spans[0].start()].strip(" ,") if spans else ""
        free = found or bool(FUNCTION_NOUN.match(lead)) or bool(lead) and not ORDER_START.match(lead) and not NAMED_THING.search(lead)
        for span in spans:
            if free and DESCRIBED_WITHOUT.match(span[0]) and not FURTHER_ORDER.search(span[0]):
                found = True
                search.append(span[0].split(None, 1)[1])
            else:
                orders.append(span[0])
                shown = shown.replace(span[0], "").strip(" ,")
        described += [shown] * found
        kept += [*orders, *(part[0] for part in EXCLUSION_PART.finditer(clause))] if found else [raw]
    return dict(search=search, text=". ".join(described), order=". ".join(kept) if described else None) if search else None


def restriction_line(line):
    """True when a line of a document states a restriction by the words that this module lists."""
    line = re.sub(r"^\s*(?:(?:[-*+>#]+|\d+[.)])\s+)+", "", line).replace("**", "").replace("__", "")
    return bool(active_clauses(line)[1] or RESTRICTION.search(masked_text(line)) or RESTRICTION_WORD.search(masked_text(line)))


def profile_phrase(value):
    phrase = " ".join(re.findall(r"[^\W_]+", value.casefold()))
    phrase = re.sub(r"^(?:the|a|an|le|la|un|une|l) ", "", phrase)
    phrase = re.sub(r"^(?:profil|rôle) (?:de |d )?", "", phrase)
    for suffix in (" profile", " role"):
        phrase = phrase.removesuffix(suffix)
    return phrase


def responsibility_names():
    from . import vocabulary

    try:
        candidates = tuple(vocabulary.responsibility_forms())
    except (ValueError, KeyError, OSError):
        return {}
    forms = {}
    for label, role in candidates:
        key = profile_phrase(label)
        claims = forms.setdefault(key, {})
        claims.setdefault(role["id"], role)
    return {name: next(iter(claims.values())) for name, claims in forms.items() if len(claims) == 1}


def profile_names(responsibilities=None):
    names = {profile_phrase(value): item["id"] for item in package.manifest()["components"]
             if item["kind"] == "profile" for value in (item["id"], item["name"])}
    for name, role in (responsibility_names() if responsibilities is None else responsibilities).items():
        names.setdefault(name, role["owner_profile"])
    return names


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


def split_goal_requests(original, offsets=None):
    """Keep clause wording separate from the action inherited for a compound object."""
    for raw, position in zip(original, offsets if offsets is not None else (0 for _ in original)):
        boundaries = [match.span() for match in GOAL_JOIN.finditer(masked_text(raw))]
        starts = [0, *(end for _, end in boundaries)]
        ends = [*(begin for begin, _ in boundaries), len(raw)]
        action = GOAL_ACTION.match(raw)
        for begin, end in zip(starts, ends):
            chunk = raw[begin:end]
            request = chunk.strip()
            start = position + begin + len(chunk) - len(chunk.lstrip())
            clause = re.sub(r"^(?:and\s+then|then|et\s+puis|puis)\s+", "", request, flags=re.I)
            if match := PLAN_OUTCOME.match(clause):
                clause = "Plan the implementation" + clause[match.end():]
            elif match := OUTLINE_IMPLEMENTATION.match(clause):
                plan_subject = "its implementation" if match["possessive"] else "the implementation"
                clause = f"Plan {plan_subject}" + clause[match.end():]
            elif begin and action and not GOAL_ACTION.match(clause):
                clause = f"{action[0]} {clause}"
            yield request, clause, start, start + len(request)


def route_independent_goals(original, context, constraints):
    requests = list(split_goal_requests(original))
    if len(requests) < 2:
        return None
    goals, unrouted = [], []
    previous = None
    for request, clause, _, _ in requests:
        row = classify_prompt(clause, context, separate=False, _previous_goal=previous)
        if row and row["mode"] != "wait" and (row["owner_profile"] or row["mode"] == "read-only"):
            activity = row.get("activity") or ("comparison" if COMPARISON.search(clause) else row["intent"])
            if prerequisite := EXPLICIT_PREREQUISITE.search(clause):
                row = dict(row, prerequisites=[prerequisite["condition"]])
            previous = dict(row, activity=activity)
            goals.append((request, previous))
        else:
            previous = None
            unrouted.append(request)
    explicitly_unresolved = any(GOAL_ACTION.match(item) or PLAN_OUTCOME.match(item) for item in unrouted)
    if len(goals) > 1 or goals and explicitly_unresolved:
        return dict(goals[0][1], constraints=constraints, goal_routes=goals, unrouted_goals=unrouted)
    return None


def classify_prompt(prompt, context=None, *, separate=True, _previous_goal=None):
    """Classify a literal request. This function grants no operation authority."""
    clauses, constraints, original = active_clauses(prompt)
    excluded_owners, excluded_responsibilities = set(), set()
    responsibility = None

    def decision(intent, operation, mode, evidence, reason, next_action, **fields):
        excluded_role = (responsibility and responsibility["id"] in excluded_responsibilities
                         and fields.get("owner") == responsibility["owner_profile"])
        if excluded_role or fields.get("owner") in excluded_owners:
            fields.update(owner=None, readers=(), skills=())
            mode = "clarify"
            reason = "owner-excluded-by-constraint"
            next_action = "Which permitted engineer should own this operation?"
        if responsibility and fields.get("owner") == responsibility["owner_profile"]:
            fields["responsibility"] = responsibility
        return routing_decision(intent, operation, mode, evidence, reason, next_action,
                                constraints=constraints, **fields)

    if not clauses:
        # A negated instruction preserves the current task; it does not select
        # a new operation or change the task's authorization.
        return None

    stop_clauses = []
    presentation = []
    retained_clauses, retained_sources = [], []
    sources = (part for raw in original
               for part in stop_parts(INACTIVE_TEXT.sub(lambda item: _mask_instruction(item, delimiters=True), raw), raw))
    for raw in sources:
        part = INACTIVE_TEXT.sub(_mask_instruction, raw).strip()
        foreign = None if len(clauses) == 1 and prompt.rstrip().endswith(("?", "？")) else foreign_stop_request(part)
        if foreign:
            if foreign["scope"] == "all":
                return decision("stop", "stop all work", "stop", "none", "explicit-global-stop",
                                "Stop all work immediately.", subject="all work")
            stop_clauses.append(f"Stop {foreign['target']}")
            continue
        if re.fullmatch(r"\s*stop[.!?]*\s*", prompt, re.I):
            return decision("stop", "stop current chat", "stop", "current chat", "explicit-chat-stop",
                            "Stop the current chat agent immediately.", subject="current chat")
        usage = STOP_REQUEST.fullmatch(part)
        if usage and USAGE_RESTRICTION.match(usage["target"]):
            constraints.append(raw)
            presentation.append(raw)
            continue
        alone = STOP_ALONE.fullmatch(part)
        match = None if alone else stop_request(part)
        if match and UNNAMED.fullmatch(match["target"].strip(" .!?")):
            alone, match = part, None
        if match:
            target = match["target"].strip(" .!?")
            continuation = STOP_THEN.search(target)
            if continuation:
                retained_clauses.append(target[continuation.end():].strip())
                retained_sources.append(raw[match.start("target") + continuation.end():].strip())
                target = target[:continuation.start()].strip()
            if EVERYTHING.fullmatch(target):
                return decision("stop", "stop all work", "stop", "none", "explicit-global-stop",
                                "Stop all work immediately.", subject="all work")
            stop_clauses.append(f"Stop {target}")
        elif alone:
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
            retained_sources.append(raw)

    # A stop order with a reason or a comment stays a stop order. Only another request that has a route keeps the rest.
    # A continuation stays beside the stop order as a constraint.
    continued = [part for part in retained_clauses if RESUME_REQUEST.match(part)]
    others = [part for part in retained_clauses if part not in continued]
    rest = classify_prompt(". ".join(retained_sources), context) if stop_clauses and retained_sources else None
    if stop_clauses and (rest is None or not others and rest["mode"] == "blocked"):
        constraints.extend(continued)
        targets, unresolved, competing = [], False, False
        for clause in stop_clauses:
            match = None if STOP_ALONE.fullmatch(clause) else STOP_REQUEST.fullmatch(clause)
            target = match["target"].strip(" .!?") if match else ""
            if re.search(r"\b(?:or|ou)\b", target, re.I) and re.search(
                    r"\b(?:team|workflow|task|agent|[ée]quipe|t[âa]che)\b", target, re.I):
                competing = True
            if not target or UNNAMED.fullmatch(target):
                unresolved = True
            elif target not in targets:
                targets.append(target)
        if competing:
            return decision("ambiguous", "clarify stop target", "clarify", "active task context",
                            "competing-stop-targets", "Which active task or operation should stop?", subjects=targets)
        if targets:
            further = dict(subjects=targets) if len(targets) > 1 else {}
            if unresolved:
                further["unresolved"] = "One stop order names no operation."
            return decision("stop", "stop affected work", "stop", "none", "explicit-stop-target",
                            "Stop the named operations only." if len(targets) > 1 else "Stop the named operation only.",
                            subject=targets[0], **further)
        return decision("ambiguous", "clarify stop target", "clarify", "active task context",
                        "stop-target-unresolved", "Which active task or operation should stop?")

    if stop_clauses:
        constraints.extend(stop_clauses)
        if rest and "goal_routes" in rest:
            return dict(rest, constraints=list(dict.fromkeys((*constraints, *rest["constraints"]))))
        clauses = retained_clauses
    elif presentation:
        clauses = retained_clauses
    if not clauses:
        if presentation:
            return decision("correction", "change reply presentation", "read-only", "current user text",
                            "presentation-correction", "Apply the stated presentation restriction to the reply.",
                            subject="current reply")
        return None

    active = ". ".join(clauses)
    start = re.sub(r",\s*please$", "", clauses[0], flags=re.I)
    if re.fullmatch(r"(?:now\s+)?(?:check|review|verify|audit)\s+(?:(?:the|this|my|current)\s+)?plan[.!?]?", start, re.I):
        plan = context.get("current_plan") if isinstance(context, dict) else None
        named = plan.get("path") if isinstance(plan, dict) and isinstance(plan.get("path"), str) else None
        scope = plan.get("scope") if isinstance(plan, dict) and isinstance(plan.get("scope"), str) else ""
        software = bool(re.search(r"\b(?:software|code|implementation)\b", scope, re.I))
        return decision("audit", "review engineering plan", "local-retrieval", "current plan revision and original request",
                        "current-plan-review", "Apply the plan review procedure to the current plan revision. Do not edit the plan.",
                        owner="software-engineer" if software else "independent-technical-reviewer",
                        subject=named or "current plan", skills=("software-engineering",) if software else (),
                        plan_reference=plan if named else None,
                        unresolved=[] if named else ["current plan identity"])
    if re.match(r"^(?:please\s+)?(?:correction|correct (?:the )?wording)\b", start, re.I):
        return decision("correction", "correct wording", "read-only", "previous answer", "wording-correction",
                        "Apply the wording correction to the previous answer.")
    responsibilities = responsibility_names()
    profiles = profile_names(responsibilities)
    for action in constraint_actions(constraints):
        match = ROLE_CONSTRAINT.fullmatch(action)
        if match:
            name = profile_phrase(match["role"])
            if excluded := responsibilities.get(name):
                excluded_responsibilities.add(excluded["id"])
            elif name in profiles:
                excluded_owners.add(profiles[name])
    if separate and not (LOAD_ORDER.fullmatch(start) or stop_clauses):
        if compound := route_independent_goals(original, context, constraints):
            return compound
    if re.search(r"\b(?:report|show|give|check|what is|what's)\s+(?:me\s+)?(?:the\s+)?(?:test\s+)?status\b", active, re.I):
        return decision("status", "read test status" if re.search(r"\btests?\b", active, re.I) else "read status",
                        "read-only", "status receipts", "status-request",
                        "Read existing status receipts. Do not rerun work.")
    if re.search(r"\b(?:which|what|list|show)\b[^.\n]*\b(?:skills|components)\b[^.\n]*\binstalled\b"
                 r"|\b(?:list|show)\b[^.\n]*\binstalled\b[^.\n]*\b(?:skills|components)\b", active, re.I):
        return decision("inventory", "list installed skills", "read-only", "installed inventory",
                        "installed-inventory-request", "Inspect installed component inventory only.")
    if RESUME_REQUEST.match(start):
        if context is None:
            # The host gives no task to compare.
            return None
        target = RESUME_REQUEST.sub("", start, count=1).strip(" ,")
        target = re.sub(r"^(?:with|on|to)\s+", "", target, flags=re.I)
        current = context.get("current_task") if isinstance(context, dict) else None
        previous = current.get("owner") if isinstance(current, dict) else None
        owner = discipline(target)
        if owner and owner != previous and owner != "independent-technical-reviewer":
            named = re.sub(r"^(?:an?|the)\s+", "", target, flags=re.I)
            fresh = classify_prompt(". ".join((named, *original[1:])), separate=False)
            if fresh and fresh["mode"] != "wait":
                return decision(fresh["intent"], fresh["operation"], fresh["mode"], fresh["evidence_obligation"],
                                "new-discipline-in-continuation", fresh["next_action"], owner=fresh["owner_profile"],
                                subject=fresh["subject"], readers=fresh["readers"], skills=fresh["skills"])
            return decision("continuation", "block dependent continuation", "blocked", "current task scope",
                            "continuation-target-discipline-changed",
                            "Identify the decision for the newly named discipline.", owner=owner, subject=target)
        return continuation_decision(context, profiles, constraints, excluded_owners)

    load = LOAD_ORDER.fullmatch(start)
    requested_role = profile_phrase(load["role"]) if load else profile_phrase(start) if len(clauses) == 1 else None
    load_owner = profiles.get(requested_role)
    responsibility = responsibilities.get(requested_role)
    if load_owner and len(clauses) == 1:
        return decision("role-only", "wait", "wait", "none", "role-selected",
                        "Acknowledge this role and wait.", owner=load_owner)

    selection = ROLE_ORDER.fullmatch(start)
    explicit = load_owner
    subject = active
    original_subject = ". ".join(original)
    if load_owner:
        if ROLE_WAIT.search(start):
            return decision("ambiguous", "clarify requested action", "clarify", "none", "wait-conflicts-with-action",
                            "Should the selected role wait or address the following request?", owner=load_owner)
        subject = ". ".join(clauses[1:])
        original_subject = ". ".join(original[1:])
    elif selection:
        roles = re.split(r"\s+or\s+|\s+and\s+|\s*,\s*", selection["roles"], flags=re.I)
        names = [profile_phrase(re.sub(r"^either\s+", "", part, flags=re.I)) for part in roles]
        requested = [profiles.get(name) for name in names]
        if len(roles) > 1 and any(requested):
            return decision("ambiguous", "clarify review owner", "clarify", "none", "multiple-requested-owners",
                            "Which engineer should own the review?")
        explicit = requested[0]
        responsibility = responsibilities.get(names[0])
        if explicit:
            subject = ". ".join((selection["subject"], *clauses[1:]))
            raw_selection = ROLE_ORDER.fullmatch(original[0])
            if raw_selection:
                original_subject = ". ".join((raw_selection["subject"], *original[1:]))

    archive = ARCHIVE_REQUEST.search(active) and re.search(r"\b(?:find|search|check|look up|query|retrieve)\b", active, re.I)
    step = re.search(STEP_FORMAT, subject, re.I)
    load_case = re.search(r"\b(?:structural\s+load|load\s+case|cas\s+de\s+charges?)\b", subject, re.I)
    clearance = re.search(r"\bbearing\s+clearance\b|\bjeu\s+(?:du|des|de)\s+(?:roulements?|paliers?)\b", subject, re.I)
    inferred = discipline(subject)
    previous = _previous_goal or {}
    previous_owner = previous.get("owner_profile")
    if SERVICE_ARCHITECTURE.search(subject) and inferred == "architect" and not re.search(
            r"\b(?:building|architectural|wall)\b", subject, re.I):
        inferred = "software-engineer" if previous_owner == "software-engineer" else None
    plan = PLAN_REQUEST.match(start)
    design_reference = bool(DESIGN_REFERENCE.search(subject))
    referenced_plan = design_reference or re.fullmatch(r"(?:please\s+)?plan\s+the\s+implementation", subject, re.I)
    software_comparison = COMPARISON.search(subject) and re.search(r"\bmonolith\b", subject, re.I) and re.search(
        r"\bmicroservices?\b", subject, re.I)
    if software_comparison:
        inferred = "software-engineer"
    if plan and inferred is None and referenced_plan:
        inferred = previous_owner
    if inferred == "software-engineer" and (SOFTWARE_SUBJECT.search(TOOL_CLAUSE.split(subject, maxsplit=1)[0])
                                              or SOFTWARE_OBJECT.search(subject)):
        load_case = clearance = step = None
    elif load_case:
        inferred = "structural-engineer"
    elif clearance:
        inferred = "mechanical-engineer"
    else:
        if inferred == "independent-technical-reviewer" and not explicit:
            inferred = None
        if not explicit and FRENCH_REVIEW.match(subject):
            from .requests import disciplines

            found = [row["id"] for row in disciplines(subject.replace("’", "'")) if row["strong"]]
            inferred = found[0] if found else inferred
    if responsibility and inferred and inferred != responsibility["owner_profile"]:
        return decision("ambiguous", "clarify responsibility scope", "clarify", "named discipline and responsibility",
                        "responsibility-outside-discipline", "Identify the responsible discipline for this request.",
                        owner=inferred, subject=original_subject)
    owner = explicit or inferred
    current = context.get("current_task") if isinstance(context, dict) else None
    context_owner = current.get("owner") if isinstance(current, dict) else None
    # Keep the task title stable across retries with different supporting instructions.
    if (re.match(r"^(?:please\s+)?(?:execute|fix|repair|reconstruct|rebuild)\b", start, re.I)
            and re.search(r"\b(?:IFC|CAD)\b", start, re.I)
            and re.search(r"\b(?:reconstruct(?:ion|ing)?|repair|correction|rebuild|fix)\b", start, re.I)
            and discipline(start) == "cad-expert"
            and not any(RETRIEVAL_CONSTRAINT.match(action) for action in constraint_actions(constraints))):
        return decision(
            "execution", RECONSTRUCTION, "authority-check",
            "project instructions, CAD source and reconstruction procedure",
            "free-text-implementation-request",
            "Check trusted authorization before any edit. Use both procedure sections. "
            "Treat unpinned references as leads only. Recover missing evidence from permitted project records. "
            "Apply source exclusions before repeating edits and compare delivery against independent requirements.",
            owner=explicit or "cad-expert", subject=start, skills=tuple(RECONSTRUCTION_SECTIONS),
        )
    if re.match(r"^(?:please\s+)?(?:fix|repair)\b", subject, re.I):
        owner = owner or (context_owner if context_owner in profiles.values() else None)
        return decision("execution", "request implementation execution", "authority-check",
                        "trusted authorization and responsible engineer", "free-text-implementation-request",
                        "Identify the responsible engineer and check trusted authorization before implementation.",
                        owner=owner, subject=subject)
    readers = ("cad-expert",) if load_case and re.search(r"\bIFC\b", subject, re.I) else ()
    required = ()
    if clearance and re.search(r"\bdrawing\b|\b(?:le|un|ce|du|au)\s+(?:plan|dessin)\b", subject, re.I):
        readers = ("drawing",)
        required = ("feature-tolerances",)

    if re.match(r"^(?:please\s+)?execute\b", start, re.I) and owner:
        return decision("execution", "classify execution request", "authority-check", "trusted authorization",
                        "free-text-execution", "Check existing trusted authorization before any execution.",
                        owner=owner, subject=subject)
    if plan and owner:
        evidence = "design, prerequisites and verification" if previous_owner else "planning inputs"
        return decision("plan", "prepare engineering plan", "planning", evidence,
                        "plan-request", "Prepare a proposal without execution.", owner=owner, subject=subject,
                        activity="planning", uses_previous_design=design_reference and previous.get("activity") == "architecture_design")
    if owner and re.match(r"^(?:please\s+)?(?:propose|recommend)\b", start, re.I) and re.search(
            r"\b(?:architecture|design)\b", subject, re.I):
        return decision("discussion", "propose engineering design", "discussion", "requirements and interface constraints",
                        "design-proposal-request", "Propose a design without executing it.",
                        owner=owner, subject=subject, activity="architecture_design")
    if owner == "software-engineer" and COMPARISON.search(subject) and re.search(
            r"\b(?:microservices?|modular monolith)\b", subject, re.I):
        return decision("discussion", "compare engineering alternatives", "discussion", "alternatives, criteria and trade-offs",
                        "comparison-request", "Compare the alternatives before recommending a design.",
                        owner=owner, subject=subject, activity="comparison")
    if archive:
        archive_owner = owner if explicit or re.search(r"\bdesign\b", subject, re.I) else None
        return decision("retrieval", "search project archive", "local-retrieval", "project archive",
                        "archive-search-request", "Use Knowledge Search for read-only local archive retrieval.",
                        owner=archive_owner, subject=subject, skills=("knowledge-search",))
    if not explicit:
        if re.match(r"^(?:why did we (?:choose|select|adopt)|which test established)\s+\S", subject, re.I):
            return decision("retrieval", "trace project evidence", "local-retrieval",
                            "current decision or test record, original source, revision and reason",
                            "decision-basis-request",
                            "Separate the recorded reason from later inference. Identify any missing evidence.",
                            owner=owner or "independent-technical-reviewer", subject=original_subject)
        if re.match(r"^compare (?:the |these )?(?:two |both )?reports?\b", subject, re.I):
            return decision("audit", "compare engineering reports", "local-retrieval",
                            "original task, prior review and report revisions", "report-comparison",
                            "Check each report against the task and prior review independently.",
                            owner=owner or "independent-technical-reviewer", subject=original_subject)
        if re.match(r"^recheck (?:the )?.+\b(?:failure|defect|regression)\b", subject, re.I):
            return decision("audit", "review engineering input", "local-retrieval",
                            "original failure, reproduction conditions and current revision", "failure-recheck",
                            "Compare the original and current evidence before recommending a change.",
                            owner=owner or "independent-technical-reviewer", subject=original_subject)
        if not owner and re.match(r"^(?:please\s+)?audit\s+\w", subject, re.I):
            owner = "independent-technical-reviewer"
    if not owner:
        return None

    audit_request = AUDIT_REQUEST.match(subject)
    audit = audit_request or load_case or clearance or step
    if not audit and not explicit and not re.search(
        r"^(?:please\s+)?(?:explain|discuss|revise|update|design|develop|calculate|determine|assess|evaluate)\b"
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
    if audit and not supplied:
        next_action = ("Recover current project duties, exclusions and decision reasons. "
                       "Define checks before inspecting results. Separate advice from permission to edit.")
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


from .disclosure import hook_limits as delivery_limits

# Legacy replay argument threshold. The host declares its own delivery capacity.
MAX_HOOK_BYTES = 4096


BASE_OBLIGATIONS = ("apply-project-instructions", "preserve-trusted-authorization")


def route_obligations(selected, found=None):
    """Return the obligation IDs of a route, then those of the kinds and permissions that `request_work` found."""
    from .requests import condition_obligations

    obligations = list(BASE_OBLIGATIONS)
    if not selected:
        pass
    elif selected["operation"] == RECONSTRUCTION and selected["mode"] == "authority-check":
        obligations.extend(("verify-required-context", "satisfy-evidence-obligation", "use-permitted-local-evidence"))
    elif selected["mode"] == "wait":
        obligations.append("acknowledge-role-and-wait")
    elif selected["mode"] in {"discussion", "local-retrieval", "planning"}:
        obligations.extend(("verify-required-context", "apply-engineering-drafting"))
        if selected["evidence_obligation"] != "none":
            obligations.append("satisfy-evidence-obligation")
        if selected["mode"] == "local-retrieval":
            obligations.append("use-permitted-local-evidence")
        if selected["owner_profile"] == "software-engineer":
            obligations.extend(("load-engineering-discussion", "load-knowledge-search-for-methods"))
    return obligations + (condition_obligations(**found) if found else [])


def work_forms(found, idents, prompt, *, listed=False):
    """Return the forms of the field `work` for the hook, the longest first. A shorter form names the command for the texts.

    `listed` states that the reply gives each ID in `obligation_ids`. Then a shorter form repeats no ID.
    """
    from .requests import obligation_rows

    stated = {name: row for name, row in found["permissions"].items() if row["state"] != "not_stated"}
    rows = obligation_rows(idents)
    # A quoted line and the last point change no instruction, so they change no command.
    text = re.sub(r"(?m)^\s*>.*$", "", prompt).strip().rstrip(".")
    text = text if text and text.isprintable() and len(text.encode()) <= 300 and not text.startswith("-") else "-"
    more = dict(more=shlex.join(["eng_sk", "recall", text]), **({"input": RECALL_INPUT} if text == "-" else {}))

    def form(permissions, obligations, **further):
        return dict(kinds=found["kinds"], permissions=permissions, obligations=obligations, authority="NONE", **further)

    def stating(row):
        return dict(state=row["state"], **{name: [shortened(value, 120) for value in row[name]] for name in ("requested", "refused") if row[name]})

    cut = any(len(value) > 120 for row in stated.values() for name in ("requested", "refused") for value in row[name])
    shown, states = ({name: call(row) for name, row in stated.items()} for call in (stating, lambda row: {"state": row["state"]}))
    if listed:
        conditional = [row for row in rows if row["applies"] != "route"]
        return [form(shown, rows, **(more if cut else {})), form(shown, conditional, **more), form(states, conditional, **more),
                form(states, [], **more)]
    conditional = [row if row["applies"] != "route" else dict(id=row["id"]) for row in rows]
    return [form(shown, rows, **(more if cut else {})), form(shown, conditional, **more), form(states, conditional, **more),
            form(states, [dict(id=row["id"]) for row in rows], **more),
            form(states, [], obligation_total=len(rows), **more)]


def fit_work(forms, build):
    """Return the reply with the longest form that fits. An owner rule, a conflict, an exclusion, one
    reference of each named object and each different cause of a failure come before the texts of `work`.

    `build(form)` returns the reply, or None when it does not fit, and the count of each kind of reference that it leaves out.
    """
    built = [(*build(form), "obligation_total" in form) for form in forms]
    fitting = [row for row in built if row[0] is not None]
    # The form without the obligation IDs comes in only for an owner rule or a conflict, and when no other form fits.
    named = [row for row in fitting if not row[2]]
    if named and min(row[1][:1] for row in named) <= min(row[1][:1] for row in fitting):
        fitting = named
    if not fitting:
        return None
    least = tuple(map(min, zip(*(omitted[:4] for _, omitted, _ in fitting))))
    chosen = [row for row in fitting if row[1][:4] == least] or fitting[-1:]
    # The first three forms hold the texts of the conditions. Their other parts give way to a further reference.
    equal = [row for row in chosen if any(row is item for item in built[:3])] or chosen[:1]
    return min(equal, key=lambda row: row[1][4:])[0]


def compact_route(selected, *, store=None, state=None, found=None):
    return _compact_route(selected, route_obligations(selected, found), store=store, state=state, found=found)


def _compact_route(selected, idents, *, store, state, found):
    """Use only the obligations computed for this selection in this render. Recheck permissions and sources."""
    from .requests import obligation_rows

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
    payload = dict(selected, detail="compact", package_version=m["version"], obligation_ids=idents,
                   work=dict(**(found or dict(kinds=[], permissions={})), obligations=obligation_rows(idents), authority="NONE"),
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


HOOK_LEAD = ContextVar("hook_lead", default="")


@contextmanager
def hook_lead(text):
    """Put one sentence before each context that this block builds, so the size limit of the reply counts it."""
    token = HOOK_LEAD.set(text)
    try:
        yield
    finally:
        HOOK_LEAD.reset(token)


HOOK_CORRECTION = ContextVar("hook_correction", default={})
HOOK_WRITER_PAYLOAD = ContextVar("hook_writer_payload", default=None)
OMITTED_RULES = re.compile(r'"recall_(?:rules|conflicts)_omitted":(\d+)')


def with_correction(store, prompt, answer):
    """Add the order to store a correction to the reply that `answer` builds, when the message corrects the assistant.

    The step stores nothing: the agent reads the value in the message. The order takes the place of earlier references, never of
    an owner rule or a conflict, and it blocks no request. A hook that the owner turned off gives no order.
    """
    if not any(row["signal"] in incidents.CORRECTION_SIGNALS for row in incidents.signal_matches(prompt)):
        return answer()
    state = store.snapshot()
    if not resolve(store, state)["harness"] or not components.effective(store, state, "hook", components.HOOK):
        return answer()
    token = HOOK_WRITER_PAYLOAD.set([])
    try:
        return correction_reply(store, answer)
    finally:
        HOOK_WRITER_PAYLOAD.reset(token)


def correction_reply(store, answer):
    """Try the correction notice without dropping earlier owner rules."""
    command = shlex.join(["eng_sk", *session_option(store.session), "record"])
    order = f"The user corrects earlier work. Store the correction before the work continues: send one JSON object to {command}"
    fields = ('{"object": "OBJECT", "result": "VALUE", "failures": [{"failure": "ERROR", "cause": "CAUSE", "correction": "CORRECTION"}], '
              '"replaces": "ID of the wrong record"}')
    plain = None
    for text in (f"{order}, for example {fields}. Take each value from the message and leave out each unknown field. "
                 "Read the record in the next recall.", order + "."):
        note = dict(store_correction=text)
        token = HOOK_CORRECTION.set(note)
        try:
            reply = answer()
        finally:
            HOOK_CORRECTION.reset(token)
        context = (reply or {}).get("hookSpecificOutput", {}).get("additionalContext", "")
        if '"store_correction":' not in context and "decision" not in (reply or {}):
            # The reply holds no object, so the order gives one.
            reply = dict(hookSpecificOutput=dict(hookEventName="UserPromptSubmit", additionalContext=" ".join(
                part for part in (context, "Correction of the user: " + encode(note).decode()) if part)))
            context = reply["hookSpecificOutput"]["additionalContext"]
        if "decision" not in reply and hook_size(reply) <= delivery_limits()[0]:
            omitted = sum(map(int, OMITTED_RULES.findall(context)))
            if not omitted:
                return reply
            plain = answer() if plain is None else plain
            before = (plain or {}).get("hookSpecificOutput", {}).get("additionalContext", "")
            if omitted <= sum(map(int, OMITTED_RULES.findall(before))):
                return reply
    return answer() if plain is None else plain


def hook_context(text):
    context = " ".join(part for part in (HOOK_LEAD.get(), text) if part)
    return dict(hookSpecificOutput=dict(hookEventName="UserPromptSubmit", additionalContext=context))


def add_context(store, reply, text):
    """Put one more sentence before the context of a hook reply. An owner who turned the hook off gets none."""
    state = store.snapshot()
    if (reply and "hookSpecificOutput" not in reply or not resolve(store, state)["harness"]
            or not components.effective(store, state, "hook", components.HOOK)):
        return reply
    context = (reply or {}).get("hookSpecificOutput", {}).get("additionalContext", "")
    longer = hook_context((text + " " + context).strip())
    return longer if hook_size(longer) <= delivery_limits()[0] else reply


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
    obligations = selected.get("obligation_ids") or route_obligations(selected)
    route = dict(mode="blocked", requested_mode=mode, owner_profile=owner,
                 intent=selected["intent"], operation=selected["operation"],
                 reason=reason, obligation_ids=obligations, fallback=fallback,
                 **({"work": selected["work"]} if "work" in selected else {}))
    return dict(decision="block", reason=encode({
        "status": "BLOCKED", "reason": reason, "route": route,
    }).decode())


def writer_review_reference(verified_references=()):
    """Verify the existing section that directs writers to Communication review."""
    for reference in verified_references:
        if (reference["skill_id"] == "engineering-controlled-language"
                and reference["section"] == "draft-and-review-in-english"):
            return reference
    try:
        manifest = package.manifest()
        index = package.read_route_sections(manifest)
        ref = package.section_reference(index, "engineering-controlled-language", "draft-and-review-in-english")
        package.resolve_section(manifest, ref["skill_id"], ref["section"], ref["sha256"])
        return ref
    except (OSError, ValueError, KeyError, TypeError):
        return None


def writer_payload(store, state, prompt, selected, context, model_result,
                   source_offsets=None, source_length=None, *, source=None, unresolved=None):
    """Build the private interpretation and public instructions from the same scope."""
    from .instructions import compact

    cache = HOOK_WRITER_PAYLOAD.get()
    scope = (getattr(store, "key", None), getattr(store, "actor", None), getattr(store, "session", None))
    inputs = (scope, state, prompt, deepcopy(selected) if cache is not None else selected,
              context, model_result, source_offsets, source_length,
              source, unresolved)
    if cache and cache[0] == inputs:
        return dict(cache[1])
    interpretation = message_interpretation(store, state, prompt, selected, context, model_result,
                                            source_offsets, source_length)
    if source:
        interpretation["context"]["sources"].append(source)
    if unresolved:
        interpretation["context"]["unresolved"].append(unresolved)
    references = selected.get("skill_references", ()) if selected else ()
    payload = dict(message_interpretation=interpretation,
                   writer_instructions=compact(interpretation, writer_review_reference(references)))
    if cache is not None:
        cache[:] = [inputs, dict(payload)]
    return payload


CASUAL_ACKNOWLEDGMENT = re.compile(r"(?:hello|hi|hey|bonjour|thanks|thank you|merci)[\s.!?,…]*", re.I)


def writer_fallback(store, prompt, reason, *, source_offsets=None, source_length=None):
    """Use only the current request when a hook dependency fails."""
    from .instructions import compact, limited_forms

    if CASUAL_ACKNOWLEDGMENT.fullmatch(prompt.strip()):
        return {}
    writer = {}
    try:
        record = message_interpretation(store, {"jobs": {}}, prompt, None, None, None,
                                        source_offsets, source_length, use_templates=False)
        writer = compact(record)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    for form in (dict(writer, delivery_gap=reason), *limited_forms(writer, reason)):
        try:
            reply = hook_context("Writer instructions: " + encode(form).decode())
            if hook_size(reply) <= delivery_limits()[0]:
                return reply
        except (ValueError, TypeError, UnicodeError):
            continue
    return {}


def scoped_hook_fallback(store, state, selected, reason, *, permitted, prompt, context=None,
                         model_result=None, source_offsets=None, source_length=None, cause=None):
    """Keep the complete prompt interpretation accessible when a route source fails."""
    from . import disclosure

    base = hook_fallback(selected, reason, permitted=permitted)
    payload = writer_payload(store, state, prompt, dict(selected, mode="blocked", reason=reason), context,
                             model_result, source_offsets, source_length)
    scope = prompt_continuation_scope(store, state, payload, (), context)

    def render(row):
        instructions = row.get("writer_instructions")
        if instructions and "delivery_gap" in instructions:
            summary = "Writer instructions: " + encode(instructions).decode()
            if "message_access" in row:
                summary += " Message access: " + encode(row["message_access"]).decode()
            return hook_context(summary)
        value = json.loads(base["reason"])
        if cause:
            value["route"]["cause"] = cause
        if instructions:
            value["writer_instructions"] = instructions
        if "message_access" in row:
            value["message_access"] = row["message_access"]
        return dict(base, reason=encode(value).decode())

    return disclosure.render(store, state, payload, render, budget=disclosure.hook_limits()[0],
                             size=hook_size, scope=scope, private_groups=("message_interpretation",))


def current_recall_task(store, state, selected, context):
    """Return the request ID of the supplied current task when its receipt, object and operation agree."""
    current = context.get("current_task") if isinstance(context, dict) else None
    if not isinstance(current, dict) or type(current.get("request_id")) is not str:
        return None
    ident = current["request_id"]
    job = state["jobs"].get(ident)
    if (not job or not own_job(store, job) or job.get("project") != store.key
            or current.get("project") != store.key or current.get("receipt_digest") != digest(job)):
        return None
    recorded = job_recall_scope(job)
    if recorded["object"] != selected["subject"] or (
            "revision" in current and current["revision"] != recorded["input_revision"]):
        return None
    inputs = job.get("request", {}).get("input")
    if inputs is not None and digest(inputs) != job.get("input_digest"):
        return None
    if selected["intent"] != "continuation" and recorded["purpose"] != selected["operation"]:
        return None
    return ident


def response_task_reference(store, state, request, context, route):
    """Resolve a response's exact task or its compatible current receipt."""
    jobs = state["jobs"]
    named = [ident for ident in jobs if re.search(r"(?<![\w-])" + re.escape(ident) + r"(?![\w-])", request)]
    current = context.get("current_task") if isinstance(context, dict) else None
    current_id = current.get("request_id") if isinstance(current, dict) else None
    if len(named) > 1 or named and current_id is not None and current_id != named[0]:
        return None, "competing task references"
    if named and route is None:
        job = jobs[named[0]]
        if (job.get("project") != store.key or job.get("actor") != store.actor or job.get("session") != store.session
                or not job.get("input_digest") or digest(job.get("request", {}).get("input")) != job["input_digest"]):
            return None, "task access or input revision"
        if current_id is None:
            return named[0], None
    if isinstance(current, dict):
        if route is None and not any(context.get(key) for key in ("prior_task", "current_plan", "tasks")):
            job = jobs.get(current_id) if isinstance(current_id, str) else None
            if job:
                scope = job_recall_scope(job)
                route = dict(subject=scope["object"], intent="continuation", operation=scope["purpose"])
        if route and (ident := current_recall_task(store, state, route, context)):
            return ident, None
        return None, "current task receipt or scope"
    return None, "task identity"


def refresh_route_digest(route):
    if "digest" in route:
        route["digest"] = digest({key: value for key, value in route.items() if key != "digest"})


def scoped_goal_evidence(store, state, goals, routes, context):
    """Reuse the readable journal and bind each displayed evidence match to its goal."""
    journal = readable_journal(store, state)
    references, gaps, checked, observations = {}, {}, {}, {}
    for goal, (request, route, _) in zip(goals, routes):
        if route["mode"] not in {"discussion", "local-retrieval", "planning", "authority-check"}:
            continue
        goal_id = goal["goal_id"]
        task = current_recall_task(store, state, route, context)
        key = (request, route["operation"], task)
        try:
            if key not in checked:
                checked[key] = related_recall(store, journal, request, operation=route["operation"], task=task,
                                              observations=observations)
            result = checked[key]
        except (ValueError, KeyError, TypeError, OSError) as exc:
            gaps[goal_id] = [safe_failure(exc)["reason"]]
            continue
        for match in result["references"]:
            ref = match["reference"]
            entry = references.setdefault(digest(ref), dict(reference=ref, memory=match.get("memory"), goals={}))
            entry["goals"][goal_id] = dict(revision=goal.get("revision"), **{
                field: match.get(field) for field in ("eligibility", "reason", "scope")})
            if match.get("task"):
                entry.setdefault("tasks", [])
                if match["task"] not in entry["tasks"]:
                    entry["tasks"].append(match["task"])
        diagnostics = result["diagnostics"]
        if diagnostics:
            gaps[goal_id] = diagnostics
    return references.values(), gaps


def prompt_continuation_scope(store, state, payload, route_rows, context):
    """Use only the original route, its evidence pins, and a checked current task receipt."""
    from .decision_memory import continuation_scope

    tasks, requirements = [], []
    for route, work in route_rows:
        ident = current_recall_task(store, state, route, context)
        job = state["jobs"][ident] if ident else {}
        conditions = job.get("request", {}).get("conditions", {})
        conditions = dict(conditions) if type(conditions) is dict else {}
        if subject := route.get("subject"):
            conditions.setdefault("object", subject)
        requirements.append(dict(operation=job.get("operation") or route["operation"],
                                 domain=conditions.get("domain"), purpose=conditions.get("purpose"), conditions=conditions))
        if ident:
            permissions = work["permissions"]
            edits_target = (job.get("runner") == "cad" or "output_path" in job.get("request", {}))
            refused = edits_target and bool(permissions["edit"]["refused"])
            tasks.append(dict(request_id=ident, refused=refused, dependent_effect=job.get("status") != "VERIFIED"))
    scope = continuation_scope(payload, tasks=tasks, requirements=requirements)
    for response in payload.get("message_interpretation", {}).get("responses", ()):
        if plan := response.get("execution_status", {}).get("plan_reference"):
            scope["artifacts"][plan["path"]] = plan["sha256"]
    for collection, ident in scope["records"]:
        if collection != "jobs":
            continue
        job = state["jobs"].get(ident)
        if job and own_job(store, job) and job.get("status") == "VERIFIED" and job.get("output_digest"):
            if artifact := job.get("request", {}).get("output_path"):
                scope["artifacts"][artifact] = job["output_digest"]
    return scope


def _request_source_spans(prompt):
    occurrences = {}
    if prompt is not None:
        offsets = []
        _, _, original = active_clauses(prompt, offsets=offsets)
        for request, _, start, end in split_goal_requests(original, offsets):
            if request and prompt[start:end] == request:
                occurrences.setdefault(request, []).append(dict(
                    start_byte=len(prompt[:start].encode()), end_byte=len(prompt[:end].encode()), digest=digest(request.encode())))
    return occurrences


def render_goal_routes(store, state, selected, context=None, *, prompt=None,
                       model_result=None, source_offsets=None, source_length=None):
    """Keep independent goals usable when a sibling needs a different or unavailable procedure."""
    constraints = selected["constraints"]
    actions = tuple(constraint_actions(constraints))
    responsibilities = responsibility_names()
    profiles = profile_names(responsibilities)
    routes = []
    for request, route in selected["goal_routes"]:
        route = dict(route, constraints=constraints)
        found = request_work(". ".join((request, *constraints)))
        obligations = route_obligations(route, found)
        try:
            excluded = False
            for action in actions:
                match = ROLE_CONSTRAINT.fullmatch(action)
                if match is None:
                    continue
                name = profile_phrase(match["role"])
                if name in responsibilities:
                    selected_role = route.get("responsibility", {})
                    excluded |= selected_role.get("id") == responsibilities[name]["id"]
                else:
                    excluded |= profiles.get(name) == route["owner_profile"]
            require(not excluded, "owner-excluded-by-constraint")
            require(route["mode"] != "local-retrieval" or not any(map(RETRIEVAL_CONSTRAINT.match, actions)),
                    "retrieval-conflicts-with-constraint")
            if route["mode"] in package.ROUTE_MODES:
                route = _compact_route(route, obligations, store=store, state=state, found=found)
            else:
                components.require_skills(store, state, components.ROUTER, *route["skills"])
        except (ValueError, KeyError, package.RouteSourceError, package.RouteSectionError) as error:
            reason = safe_failure(error)["reason"]
            # `cause` marks a failure. A constraint of the request is no failure.
            route = dict(route, mode="blocked", reason=reason, **(
                {} if reason in {"owner-excluded-by-constraint", "retrieval-conflicts-with-constraint"}
                else {"cause": reason}))
        routes.append((request, dict(route, obligation_ids=obligations), found))

    from . import activities, disclosure, goal_events, vocabulary

    request, lead, work = next((item for item in routes if item[1]["mode"] != "blocked"), routes[0])
    fields = ("owner_profile", "mode", "operation", "evidence_obligation", "skills", "obligation_ids", "reason")
    requests = [request for request, _, _ in routes]
    revision = digest(dict(goals=requests, constraints=constraints))
    task_scope = sorted(digest([row.get("subject"), row["owner_profile"],
                                *([row["responsibility"]["id"], row["responsibility"]["revision"]]
                                  if row.get("responsibility") else [])]) for _, row, _ in routes)
    task_id = "task-" + digest([store.key, store.actor, store.session, task_scope])[:20]
    occurrences, spans = Counter(), _request_source_spans(prompt)
    goals = []
    for request, row, _ in routes:
        subject = row.get("subject")
        object_ref = dict(kind="stated-subject", id=digest([row["owner_profile"], search_key(subject)])[0:24]) if subject else None
        signature = digest([store.key, store.actor, store.session, search_key(request), row["operation"], object_ref])
        occurrences[signature] += 1
        goal_id = "goal-" + digest([signature, occurrences[signature]])[0:20]
        previous = [goals[-1]["goal_id"]] if goals else []
        dependencies = previous if row.get("uses_previous_design") else []
        prerequisites = row.get("prerequisites", [])
        source_span = spans.get(request, [])
        goals.append(dict(
            request=request, task_id=task_id, goal_id=goal_id, activity=row["activity"], after=previous,
            revision=digest([goal_id, digest(request.encode()), constraints, dependencies, prerequisites]),
            source_spans=[source_span.pop(0)] if source_span else [], object_ref=object_ref,
            outcome=row["operation"], prerequisites=prerequisites, depends_on=dependencies,
            relations=dict(after=previous, depends_on=dependencies, prerequisites=prerequisites),
            restrictions=constraints, required_duties=row["obligation_ids"], state_ref=None, evidence_refs=[],
            **{key: row[key] for key in fields},
            **({"responsibility": row["responsibility"]} if row.get("responsibility") else {}),
        ))
    parent, current_ids, authority = None, set(), "UNAVAILABLE"
    if getattr(disclosure, "live_prompt", lambda: False)():
        try:
            parent, current_ids = goal_events.publish_advice(store, state, task_id, revision, goals)
            authority = "ADVISORY"
        except (OSError, ValueError, TypeError, KeyError):
            pass  # The advisory answer remains usable. A dependent owner transition needs a current scope.
    for goal in goals:
        goal["parent_revision"] = parent
        goal["advisory_status"] = "CURRENT" if goal["goal_id"] in current_ids else "UNAVAILABLE"
    guidance = "Address each goal with its shared constraints and evidence obligations."
    combined = ". ".join((*requests, *constraints))
    work = work_forms(request_work(combined), lead["obligation_ids"], combined, listed=True)[-1]
    payload = dict(lead, goal_routes=goals, goal_route_guidance=guidance, goal_version=2,
                   task_id=task_id, advisory_status=authority, goal_revision=revision, work=work, **HOOK_CORRECTION.get())
    if prompt is not None:
        writer_routes = [(request, dict(row, goal_id=goal["goal_id"], goal_revision=goal["revision"]))
                         for (request, row, _), goal in zip(routes, goals)]
        payload.update(writer_payload(store, state, prompt, dict(selected, goal_routes=writer_routes), context,
                                      model_result, source_offsets, source_length))
    for field in ("unrouted_goals", "stopped_goals", "unavailable_goal_stops"):
        if selected.get(field):
            payload[field] = selected[field]
    evidence, gaps = scoped_goal_evidence(store, state, goals, routes, context)
    if evidence:
        payload["goal_evidence"] = list(evidence)
    if gaps:
        payload["goal_evidence_gaps"] = gaps

    def render(row):
        row = dict(row)
        row.pop("message_interpretation", None)
        if "writer_instructions" in row and "reason" not in row:
            row["reason"] = lead["reason"]
            if "cause" in lead:
                row["cause"] = lead["cause"]
        refresh_route_digest(row)
        if lead["mode"] == "blocked":
            return dict(decision="block", reason=encode(dict(status="BLOCKED", reason=lead["reason"], route=row)).decode())
        return hook_context("Routing decision: " + encode(row).decode())

    by_id = {goal["goal_id"]: goal for goal in goals}
    for goal, (_, route, _) in zip(goals, routes):
        goal["activity_projection"] = goal_events.explain_route(goal, by_id)
        goal["dimensions"] = goal_events.projection({"activity": goal["activity_projection"]["strengths"],
                                                     "discipline": goal["owner_profile"], "authority": "NONE"})
        goal["optional_viewpoints"] = activities.viewpoints(goal, route.get("readers", ()))
    if "goal_evidence" in payload:
        payload["goal_evidence"], payload["optional_evidence_order"] = activities.order_evidence(payload["goal_evidence"], by_id)
        for entry in payload["goal_evidence"]:
            for goal_id in entry["goals"]:
                by_id[goal_id]["evidence_refs"].append(entry["reference"])
    try:
        compiled = vocabulary.snapshot()
    except (ValueError, KeyError, OSError):
        payload["vocabulary_status"] = "unavailable"
    else:
        payload["vocabulary_revision"] = compiled["vocabulary_revision"]
        for goal in goals:
            activity = goal["activity"]
            ident = {"discussion": "interaction.discussion", "execution": "activity.implementation"}.get(
                activity, f"activity.{activity}")
            if revision := compiled["latest"].get(ident):
                goal["activity_concept"] = dict(id=ident, revision=revision)
    optional = {"detail", "digest", "package_version", "skill_references", "activity", "goal_route_guidance", "optional_evidence_order",
                "message_interpretation"}
    initial = {key: value for key, value in payload.items() if key not in optional}
    initial["goal_routes"] = [
        {key: value for key, value in goal.items() if key not in {
            "activity_concept", "activity_projection", "source_spans", "object_ref", "outcome", "relations", "dimensions",
            "required_duties", "restrictions", "state_ref", "evidence_refs", "optional_viewpoints", "parent_revision",
        }}
        for goal in goals
    ]
    # Each goal already names its duties and skills. Reuse those rows when
    # the duplicate lead fields would crowd out the applicable projection.
    projected = dict(initial, operation_version=disclosure.VERSION, task_revision=revision,
                     expand=disclosure._expand("0" * 48))
    budget, _ = disclosure.hook_limits()
    if hook_size(render(projected)) > budget:
        initial.pop("obligation_ids", None)
        initial.pop("skills", None)
        initial.pop("next_action", None)
        initial.pop("subject", None)
        for row in initial["goal_routes"]:
            row.pop("task_id", None)
    scope = prompt_continuation_scope(store, state, payload, ((route, work) for _, route, work in routes), context)
    return disclosure.render(store, state, payload, render, initial=initial, budget=budget, size=hook_size,
                             scope=scope, private_groups=("message_interpretation",))


_UNCLASSIFIED = object()


def prompt_route(store, prompt, context=None, *, state=None, _selection=_UNCLASSIFIED,
                 _source_offsets=None, _source_length=None, _model_result=_UNCLASSIFIED):
    """Public prompt route; the hook may pass its fresh classifier result internally."""
    selected = classify_prompt(prompt, context) if _selection is _UNCLASSIFIED else _selection
    if selected is None:
        return suggestion_route(store, prompt, context, model_result=_model_result,
                                source_offsets=_source_offsets, source_length=_source_length)
    if _model_result is _UNCLASSIFIED and selected["intent"] != "stop":
        _model_result = classify_request_model(prompt, context)
    return render_prompt_route(store, selected, context, state=state, prompt=prompt,
                               model_result=_model_result, source_offsets=_source_offsets,
                               source_length=_source_length)


def shortened(value, length=300):
    return value if len(value) <= length else value[:length] + "..."


def fit_recall(payload, related, render):
    """Return the reply of `recall_fit` without its counts."""
    return recall_fit(payload, related, render)[0]


def recall_fit(payload, related, render, *, complete=False):
    """Add earlier work to a hook reply: the total, the command for every further reference, then the rows that fit.

    The exclusions of the earlier tasks come after the owner rules and the conflicts. Then come one reference of each named
    object, one failure of each different cause and the counterexamples, before each other reference.

    Return the reply, or None when the total and the command do not fit. Then return five values for what stays out: the count
    of the owner rules and conflicts, the count of the exclusions, the count of the recorded objects without a reference, the
    count of the different causes, and the count of the references.
    """
    # One reference of each task comes before a second reference of the same task.
    first, repeated, tasks = [], [], set()
    for row in related["references"]:
        mandatory, task = row["reference"]["kind"] in MANDATORY_KINDS, row.get("task")
        (repeated if task in tasks and not mandatory else first).append(row)
        if task is not None and not mandatory:
            tasks.add(task)
    ordered, lead = cause_order([*first, *repeated], related["causes"])
    rows = [{**{key: row[key] for key in ("reference", "eligibility", "reason")},
             **({"match": row["match"]["reason"]} if "match" in row else {}),
             **({"task": row["task"]} if row.get("task") not in (None, row["reference"]["id"]) else {}),
             **({"differing_fields": row["differing_fields"]} if "differing_fields" in row else {}),
             **({"reported_result": row["reported_result"]} if "reported_result" in row else {}),
             **({"replaced_by": row["replaced_by"]} if "replaced_by" in row else {}),
             **({"cause": shortened(cause)} if (cause := group["cause"] if group else row.get("cause")) else {}),
             **(group_row(group) if group else {}), "memory": row["memory"]}
            for row, group, _ in ordered]
    names = [row.get("scope", {}).get("object") for row, _, _ in ordered]
    total = len(first) + len(repeated)
    given_rows = [0, *itertools.accumulate(not again for _, _, again in ordered)]
    given_causes = [0, *itertools.accumulate(group is not None for _, group, _ in ordered)]
    reasons = list(dict.fromkeys(
        (f"{reported_work.STATUS}: " if row["origin"] == "reported" else "") + shortened(row["reason"])
        for row in related["counterexamples"] if row["reason"]))
    unread = sum(not row["reason"] for row in related["counterexamples"])
    rules, conflicts = (sum(row["reference"]["kind"] == kind for row in rows) for kind in MANDATORY_KINDS)
    limits = list(dict.fromkeys(row["text"] for row in related["exclusions"]))
    withheld = related["withheld_exclusions"]
    commands = related.get("commands") or ("eng_sk recall",)

    def reply(shown, command, given=(), refuted=(), sessions=(), named=()):
        fields = dict(recall=rows[:shown], recall_total=total, more_references=given_rows[shown] < total)
        # The names of defective records come after the readable causes; their number always stays.
        unnamed = len(related["diagnostics"]) - len(named)
        causes, cases = len(related["causes"]) - given_causes[shown], len(reasons) - len(refuted) + unread
        if causes:
            fields["recall_causes_omitted"] = causes
        if refuted:
            fields["counterexamples"] = list(refuted)
        if cases:
            fields["counterexamples_omitted"] = cases
        if given:
            fields["exclusions"] = list(given)
        if omitted := len(limits) - len(given) + withheld:
            fields["recall_exclusions_omitted"] = omitted
        if shown < len(rows) or omitted or cases or unnamed:
            fields["recall_next"] = command
            if related.get("commands") and command == commands[-1]:
                fields["recall_input"] = RECALL_INPUT
        if shown < rules:
            fields["recall_rules_omitted"] = rules - shown
        if shown < rules + conflicts:
            fields["recall_conflicts_omitted"] = rules + conflicts - max(shown, rules)
        if related["other_sessions"]:
            fields["other_sessions"] = related["other_sessions"]
        if sessions:
            fields["other_sessions_next"] = list(sessions)
        if named:
            fields["recall_diagnostics"] = list(named)
        if unnamed:
            fields["recall_diagnostics_omitted"] = unnamed
        return render({**payload, **fields})

    if complete:
        return reply(len(rows), commands[0], limits, reasons, related["other_sessions_next"], related["diagnostics"])

    from .disclosure import hook_limits
    budget, references = hook_limits()
    references = max(0, references - len(payload.get("skill_references", ())))

    def fits(value):
        return hook_size(value) <= budget

    command = next((item for item in commands if fits(reply(0, item))), None)
    if command is None:
        return None, ()
    best, given, refuted, sessions, named, placed = reply(0, command), [], [], [], [], 0
    for shown in range(min(len(rows), references) + 1):
        candidate = reply(shown, command, given, refuted, sessions, named)
        if not fits(candidate):
            break
        best, placed = candidate, shown
        if shown == rules + conflicts:
            # An exclusion limits the work, so it comes before the references that only inform.
            for limit in limits:
                if fits(candidate := reply(shown, command, [*given, limit])):
                    given.append(limit)
                    best = candidate
        if shown == lead:
            for found, further in ((named, related["diagnostics"]), (refuted, reasons), (sessions, related["other_sessions_next"])):
                for item in further:
                    found.append(item)
                    if fits(candidate := reply(shown, command, given, refuted, sessions, named)):
                        best = candidate
                    else:
                        found.pop()
    # Add decision reasons only in spare space. Keep each mandatory row, conflict and continuation verbatim.
    for row in rows[:placed]:
        ref = row["reference"]
        if ref["kind"] not in {"decision", "option-decision"}:
            continue
        if not (hint := related.get("decision_hints", {}).get(ref["id"])):
            continue
        for detail in (hint, {key: value for key, value in hint.items() if key != "owner_reason"}):
            row["decision_context"] = detail
            if fits(candidate := reply(placed, command, given, refuted, sessions, named)):
                best = candidate
                break
            del row["decision_context"]
    return best, (max(rules + conflicts - placed, 0), len(limits) - len(given), len(set(names)) - len(set(names[:placed])),
                  len(related["causes"]) - given_causes[placed], total - given_rows[placed])


def group_row(group):
    """Return the counts of one cause for a short reply, and the failure codes when the cause is absent.

    A group with a reported record also gives its statuses, its first correction and, without a cause, its first failure.
    """
    row = dict(runs=group["runs"], attempts=group["attempts"])
    if group["cause"] is None and group["failure_codes"]:
        row["failure_codes"] = group["failure_codes"]
    if reported_work.STATUS in group["statuses"]:
        row["statuses"] = group["statuses"]
        for name, key in (("failures", "failure"), ("corrections", "correction")):
            texts = group.get(name, ()) if name == "corrections" or group["cause"] is None else ()
            if texts:
                row[key] = shortened(texts[0])
            if len(texts) > 1:
                row[f"{name}_total"] = len(texts)
    return row


def cause_order(rows, causes):
    """Return the references of a hook reply in their order, each with the cause that it stands for, and the number of the first ones.

    The first ones are the owner rules, the conflicts, one reference of each object and one failure of each different cause.
    A task with several causes gives one row for each cause. The third value is True for such a further row of one reference.
    """
    others = [row for row in rows if row["reference"]["kind"] not in MANDATORY_KINDS]
    chosen = [(row, None, False) for row in rows if row["reference"]["kind"] in MANDATORY_KINDS]
    failures = {row["reference"]["id"]: row for row in others if row["reference"]["kind"] == "failure"}
    named, used, covered = set(), set(), set()
    groups = {text: group for group in causes for text in group.get("causes", [group["cause"]])}
    tasks = {text: set(group["tasks"]) for text, group in groups.items()}
    for row in others:
        name = row.get("scope", {}).get("object")
        if name in named:
            continue
        named.add(name)
        used.add(id(row))
        cause = row.get("cause")
        stands = (row["reference"]["kind"] == "failure" and row["reference"]["id"] in tasks.get(cause, ())
                  and groups[cause]["cause"] not in covered)
        if stands:
            covered.add(groups[cause]["cause"])
        chosen.append((row, groups[cause] if stands else None, False))
    for group in causes:
        held = [failures[ident] for ident in group["tasks"] if ident in failures]
        if group["cause"] in covered or not held:
            continue
        row = next((row for row in held if id(row) not in used), held[0])
        chosen.append((row, group, id(row) in used))
        used.add(id(row))
    return [*chosen, *((row, None, False) for row in others if id(row) not in used)], len(chosen)


def suggestion_route(store, prompt, context=None, *, model_result=_UNCLASSIFIED,
                     source_offsets=None, source_length=None):
    """Give the hook a suggestion and the earlier work for a request that no pattern routes. It selects nothing."""
    from . import disclosure
    from .requests import direct_question, engineering_subject, plan_only, reviews_object, suggest

    if model_result is _UNCLASSIFIED:
        model_result = classify_request_model(prompt, context)
    budget, references = disclosure.hook_limits()
    state, related, found = None, None, request_work(prompt)
    neutral_guidance = ("List existing capabilities and their source locations. Perform no capability."
                        if CAPABILITY_INVENTORY.match(prompt) else
                        "Report the available status facts and sources. Preserve the physical model and its files."
                        if STATUS_REPORT.match(prompt) and re.search(r"\b(?:physical|cad|3d)\b[^.!?\n]*\bmodel\b", prompt, re.I) else
                        "Answer the reason first. Keep the other agents running."
                        if REASON_FIRST.match(prompt) and KEEP_OTHERS_RUNNING.search(prompt) else "")
    named_file_execution = "execution" in found["kinds"] and bool(FILE_NAME.search(prompt))
    # A restriction alone asks for no work. Ordinary conversation reads no journal.
    asks = bool(found["kinds"]) or any(row["requested"] for row in found["permissions"].values())
    if names_object(request_names(prompt)[0]):
        # Ordinary conversation continues when the journal is unreadable.
        try:
            state = store.snapshot()
            if not resolve(store, state)["harness"] or not components.effective(store, state, "hook", components.HOOK):
                return {}
            related = related_recall(store, state, prompt)
        except (ValueError, KeyError, TypeError, AttributeError, OSError):
            related = None
    if (neutral_guidance or named_file_execution) and state is None:
        try:
            state = store.snapshot()
            if not resolve(store, state)["harness"] or not components.effective(store, state, "hook", components.HOOK):
                return {}
        except (ValueError, KeyError, TypeError, AttributeError, OSError):
            state = None
    guidance = ""
    question_goals, question_limits = request_parts(prompt)
    scoped_question = (len(question_goals) == 1 and bool(question_limits)
                       and "?" in prompt and direct_question(prompt[:prompt.find("?") + 1], found))
    if disclosure.live_prompt() and (direct_question(prompt, found) or scoped_question):
        from . import goal_events

        try:
            state = state if state is not None else store.snapshot()
            if resolve(store, state)["harness"] and components.effective(store, state, "hook", components.HOOK):
                guidance = goal_events.question_context(store, state)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass  # A missing or unreadable advisory record cannot suppress the question.
    if scoped_question and not guidance:
        guidance = "Answer the complete question directly. Apply every stated restriction. Verify any prior task reference before dependent work."
    amendment = found["kinds"] == ["writing"] and plan_only(prompt)
    if amendment:
        guidance = "Revise only the plan. Preserve all other goals and restrictions. Do not execute the plan."
        state = state if state is not None else store.snapshot()
        if not resolve(store, state)["harness"] or not components.effective(store, state, "hook", components.HOOK):
            return {}
    suggestion = guidance or neutral_guidance or request_suggestion(store, prompt, state, context=context, model_result=model_result)
    # A rule alone does not make conversation a task. A rule on a named object has a match.
    matched = bool(related) and any("match" in row for row in related["references"])

    # The field `permissions` holds the restrictions on an edit or on another kind of work. Each other restriction stands here.
    refused = [value for row in found["permissions"].values() for value in row["refused"]]
    limits = [value for value in request_parts(prompt)[1] if guidance or neutral_guidance or value not in refused]
    shorter = [f"{len(limits)} restrictions stand in the request; read them there"]
    writer_projection = (all(hasattr(store, key) for key in ("key", "actor", "session"))
                         and bool(active_clauses(prompt)[0]) and not CASUAL_ACKNOWLEDGMENT.fullmatch(prompt.strip()))
    earlier_work = None
    progressive_work = False
    needs_history_continuation = False
    if matched:
        earlier_work = recall_fit(dict(constraints=[*limits, *refused]), related, dict, complete=True)
        progressive_work = writer_projection and disclosure.progressive(earlier_work)
        if progressive_work:
            if commands := related.get("commands"):
                earlier_work.setdefault("recall_next", commands[0])
                if commands[0] == commands[-1]:
                    earlier_work.setdefault("recall_input", RECALL_INPUT)
        elif limits or refused:
            wire = hook_context("Earlier work: " + encode(earlier_work).decode())
            needs_history_continuation = len(earlier_work["recall"]) > references or hook_size(wire) > budget
    recall_summary = {name: earlier_work[name] for name in ("recall_total", "recall_next", "recall_input")
                      if earlier_work is not None and name in earlier_work}

    def finalize(reply):
        if not writer_projection:
            return reply
        snapshot = state if state is not None else store.snapshot()
        if not resolve(store, snapshot)["harness"] or not components.effective(store, snapshot, "hook", components.HOOK):
            return {}
        if not components.effective(store, snapshot, "skills", components.ROUTER):
            return {}
        advisory = scoped_question and guidance.startswith("Answer the question directly. The question grants no new assignment")
        payload = writer_payload(store, snapshot, prompt, None, context, model_result, source_offsets, source_length,
                                 source="current advisory scope" if advisory else None,
                                 unresolved="current advisory task or goal" if scoped_question and not advisory else None)
        if "hookSpecificOutput" not in reply:
            if not payload["writer_instructions"].get("responses"):
                if (not disclosure.live_prompt()
                        or not payload["message_interpretation"]["classification"]["word_discipline_matches"]):
                    return reply
                payload.pop("writer_instructions")
            reply = hook_context("")
        current = reply["hookSpecificOutput"].get("additionalContext", "")
        payload["summary"] = current
        initial = dict(summary=current, **recall_summary)
        if "writer_instructions" in payload:
            initial["writer_instructions"] = payload["writer_instructions"]
        if earlier_work is not None:
            payload.update(earlier_work)
        if needs_history_continuation:
            initial["required_before_dependent_action"] = True
        if matched and (commands := related.get("commands")):
            payload.setdefault("recall_next", commands[0])
            if commands[0] == commands[-1]:
                payload.setdefault("recall_input", RECALL_INPUT)
        def render(row):
            summary = row.get("summary", "")
            writer = ("Writer instructions: " + encode(row["writer_instructions"]).decode()
                      if row.get("writer_instructions") else "")
            if "message_access" in row and "Earlier work: " in summary:
                lead, raw = summary.split("Earlier work: ", 1)
                try:
                    previous, end = json.JSONDecoder().raw_decode(raw)
                except ValueError:
                    pass
                else:
                    if earlier_work is not None and "recall" in row:
                        correction = {"store_correction": previous["store_correction"]} if "store_correction" in previous else {}
                        previous = {key: row[key] for key in earlier_work if key in row}
                        previous.update(correction)
                    summary = " ".join(filter(None, (lead.strip(), writer, "Earlier work: " +
                                       encode(dict(previous, message_access=row["message_access"])).decode() + raw[end:])))
                    return hook_context(summary)
            access = ("Message access: " + encode(row["message_access"]).decode()
                      if "message_access" in row else "")
            return hook_context(" ".join(filter(None, (summary, writer, access))))
        scope = prompt_continuation_scope(store, snapshot, payload, (), None)
        return disclosure.render(store, snapshot, payload, render, budget=budget, size=hook_size,
                                 initial=initial, scope=scope, private_groups=("message_interpretation",))

    def answer(work=None, limits=limits):
        lead = "Restrictions of the request: " + encode(limits).decode() + "\n" if limits and (work or suggestion or matched) else ""
        lead += "Work instructions: " + encode(work).decode() + "\n" if work else ""
        if matched:
            lead += suggestion + " " if suggestion else ""

            def render(payload):
                return hook_context(lead + "Earlier work: " + encode({**payload, **HOOK_CORRECTION.get()}).decode())

            if progressive_work:
                return render(recall_summary), ()
            return recall_fit({}, related, render)
        response = hook_context(lead + (suggestion or "")) if lead or suggestion else {}
        return (response if hook_size(response) <= budget else None), ()

    if amendment:
        from . import goal_events

        forms = work_forms(found, route_obligations(None, found), prompt)

        def render_change(plan):
            return fit_work([dict(form, plan_amendment=plan) for form in forms], answer)

        if disclosure.live_prompt():
            try:
                if response := goal_events.amend_plan(store, state, prompt, render_change):
                    return finalize(response)
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                pass  # Keep the requested writing scope when no revision can be safely linked.
        return finalize(fit_work([dict(form, plan_amendment="UNLINKED") for form in forms], answer) or answer()[0] or {})

    if asks and not guidance and state is not None and (matched or named_file_execution or engineering_subject(prompt) or (suggest(prompt, limit=None, complete=True) or {}).get("disciplines")
                                       or reviews_object(found["kinds"], request_names(prompt)[0])):
        forms = work_forms(found, route_obligations(None, found), prompt)
        response = fit_work(forms, answer) or limits and fit_work(forms, lambda work: answer(work, shorter))
        if response:
            return finalize(response)
    return finalize(answer()[0] or limits and answer(limits=shorter)[0] or {})


LANGUAGE_NOTICE = ("The stop patterns read English and French. They know no first word and fewer than one of four words of this "
                   "request, so a stop order in it has no route.")
CAPABILITY_INVENTORY = re.compile(r"^\s*(?:register|list|catalog(?:ue)?|inventory)\b[^.!?\n]*\b(?:existing|current)\b[^.!?\n]*\b(?:capabilit\w*|features?|functions?)\b", re.I)
STATUS_REPORT = re.compile(r"^\s*(?:report|summari[sz]e|describe)\b[^.!?\n]*\b(?:status|state)\b", re.I)
TASK_STATUS_REQUEST = re.compile(
    r"\b(?:execution[- ]status|(?:plan|task|assignment|work)[- ](?:status|progress)|"
    r"(?:status|progress)\s+(?:of|on|for)\s+(?:(?:the|this|my|current|all)\s+)*(?:plan|tasks|assignments)\b)\b",
    re.I,
)
STATUS_TABLE_REQUEST = re.compile(
    r"\b(?:task\s+(?:status\s+)?table|(?:execution|plan)[- ]status\s+table)\b", re.I,
)
STATUS_PERIOD_QUALIFIER = re.compile(
    r"\b(?:as\s+of|for|during|since|from|across|over|between|after|before|until|through|within|in|on)\s+", re.I,
)
STATUS_SCOPE_NAME = (r"(?:(?:the|this|my|a|an|current|previous|last|named)\s+)*"
                     r"(?:plans?|tasks?|assignments?|projects?|goals?|files?)\b")
STATUS_PERIOD_SCOPE = re.compile(rf"\s+(?:for|of|on|from)\s+{STATUS_SCOPE_NAME}", re.I)
STATUS_MONTH = (r"(?:January|February|March|April|May|June|July|August|September|October|November|December|"
                r"Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)")
STATUS_WEEKDAY = (r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|"
                  r"Mon|Tue|Tues|Wed|Thu|Thur|Thurs|Fri|Sat|Sun)")
STATUS_RELATIVE_DAY = (rf"(?:yesterday|today|tomorrow|(?:(?:the\s+)?(?:this|last|previous|next)\s+)?"
                       rf"{STATUS_WEEKDAY}(?:\s+(?:morning|afternoon|evening|night))?)")
STATUS_DATE = r"\d{4}(?:[-/]\d{1,2}(?:[-/]\d{1,2})?)?"
STATUS_DURATION = r"(?:hours?|days?|weeks?|months?|quarters?|years?|sessions?)"
STATUS_PERIOD_VALUE = (
    rf"(?:{STATUS_RELATIVE_DAY}|{STATUS_DATE}|{STATUS_MONTH}(?:\s+(?:\d{{4}}|\d{{1,2}}"
    rf"(?:st|nd|rd|th)?(?:,?\s+\d{{4}})?))?|Q[1-4](?:\s+\d{{4}})?|"
    rf"(?:(?:the\s+)?(?:this|current|last|previous|next)\s+)?(?:\d+\s+)?{STATUS_DURATION}|"
    r"(?:this|last)\s+(?:morning|afternoon|evening|night))"
)
STATUS_PERIOD_RANGE = re.compile(
    rf"{STATUS_PERIOD_VALUE}(?:\s+(?:to|and|through|until)\s+(?P<end>{STATUS_PERIOD_VALUE}))?", re.I,
)
STATUS_TIME_WORDS = re.compile(
    rf"\b(?:time|period|calendar|fiscal|{STATUS_DURATION}|{STATUS_MONTH}|{STATUS_RELATIVE_DAY}|\d{{4}})\b", re.I,
)
GOAL_CLOSURE_QUESTION = re.compile(
    r"\b(?:why|explain)\b(?=[^!?\n]*\bgoal\b)"
    r"(?=[^!?\n]*\b(?:clos(?:e|ed|ure)|stop(?:ped)?|complet(?:e|ed|ion)|end(?:ed)?)\b)", re.I,
)
RESULT_REQUEST = re.compile(r"^(?:please\s+)?(?:give|show|provide|report)\s+(?:me\s+)?(?:the\s+)?(?:results?|outcomes?|findings?)\b", re.I)
DISCUSSION_REQUEST = re.compile(r"^(?:(?:please|we|let['’]s|let us)\s+)?discuss\s+(?P<subject>.+)", re.I)
DISPLAY_REQUEST = re.compile(
    r"^(?:please\s+)?(?:show|display)\s+(?!(?:me\s+)?(?:the\s+)?next\s+step[.!?]?$)(?:me\s+)?(?P<subject>.+)", re.I
)
DISPATCH_REQUEST = re.compile(
    r"^(?:ok(?:ay)?,?\s+)?(?:please\s+)?send\s+(?P<one>one\s+)?"
    r"(?P<recipient>[\w-]+(?:\s+(?:low|medium|high))?)\s+to\s+(?P<work>.+)", re.I
)
DOCUMENT_REQUEST = re.compile(
    r"^(?:(?:(?:can|could|would|will)\s+you|please)\s+)*(?:draft|prepare|write|revise|create)\b"
    r"[^.!?;]*\b(?:document|template|proposal|decision record|post[- ]?mortem)\b"
    r"|^(?:please\s+)?use\s+`?[a-z][\w-]*-[\w-]+", re.I
)
REASON_FIRST = re.compile(r"^\s*(?:explain\s+why|why\b)", re.I)
KEEP_OTHERS_RUNNING = re.compile(r"\b(?:keep|leave)\b[^.!?\n]*\b(?:other\s+)?(?:agents?|teams?|workflows?)\b[^.!?\n]*\b(?:running|active|going)\b", re.I)
# Frequent words of short English and French prompts that name no object. They only show the language of a prompt.
COMMON_WORDS = frozenset("""
add ahead answer been better big build change changes clean code commit create data days delete didn doesn don done every example file files first follows
going good great hi idea into just keep know like ll long ls many maybe merge message nice nothing old per please pull push re really
recommend rename restart right run s same second set something sorry sure t tests text thing things think time today tomorrow two undo very want wait way week well went
whole why without word words working write year yesterday
accord ajoute allons alors apres aussi avant avoir bien bon bonne ca change chaque chose code comme cree deja demain dernier deux dire dis donc
donne ecris ensuite etre exemple hier jamais jour juste laisse lance maintenant meme merci mets mieux moins mot nouveau oublie parfait parce peu peut
peux premier puis quoi relance rien sera seulement si supprime sois tel temps toujours travail tres trop trouve va vais vas veux voir voila
vraiment
""".split())


FILE_NAME = re.compile(r"\S*[/\\]\S*|\S+\.[A-Za-z]\w{0,5}\b")


def language_covered(prompt):
    """Return True when the first word of a prompt, or one word in four, belongs to the languages of the stop patterns."""
    words = [search_key(word) for word in re.findall(r"[^\W\d_]{2,}", FILE_NAME.sub(" ", masked_text(prompt)))]
    if not words or REQUEST_START.match(prompt.strip()):
        return True
    known = [word in FUNCTION_WORDS or word in GENERIC_WORDS or word in COMMON_WORDS or bool(RUN_NOUN.fullmatch(word))
             or len(word) > 6 and word.endswith("ez")  # a French order, for example "continuez"
             for word in words]
    # "il" is also Italian. It counts at the start, or beside another known word.
    if not known[0] and all(word == "il" for word, found in zip(words, known) if found):
        return False
    return known[0] or 4 * sum(known) >= len(words)


def classify_request_model(prompt, context=None):
    """Classify the full user text once after deterministic stop handling."""
    if CASUAL_ACKNOWLEDGMENT.fullmatch(prompt.strip()) or re.fullmatch(r"(?:what (?:has )?changed (?:in|since) (?:the|your) "
                    r"(?:previous|last) (?:answer|reply|response))"
                    r"[\s.!?,…]*", prompt.strip(), re.IGNORECASE):
        return None
    clauses, _, _ = active_clauses(prompt)
    if not clauses:
        return None
    try:
        return local_models.classify_detailed(prompt, context)
    except (OSError, ValueError, TypeError) as error:
        return dict(state="failure", reason=str(error), batches=[])


def _original_spans(offsets, begin, end):
    """Map one visible text interval to every contiguous original interval."""
    spans = []
    for position in offsets[begin:end]:
        if spans and position == spans[-1]["end"]:
            spans[-1]["end"] += 1
        else:
            spans.append(dict(start=position, end=position + 1))
    return spans


def execution_status_period(fragment):
    """Return the requested period verbatim and mark a qualifier with unresolved bounds."""
    active = masked_text(fragment)
    for qualifier in STATUS_PERIOD_QUALIFIER.finditer(active):
        body = active[qualifier.end():].rstrip(" .!?")
        kind = qualifier.group().strip().casefold()
        if not body or re.match(STATUS_SCOPE_NAME, body, re.I):
            continue
        if scope := STATUS_PERIOD_SCOPE.search(body):
            body = body[:scope.start()].rstrip(" ,")
        parsed = STATUS_PERIOD_RANGE.fullmatch(body)
        period = fragment[qualifier.start():qualifier.end() + len(body)]
        if parsed and (kind != "between" or parsed["end"]):
            return period, False
        if (kind not in {"for", "in", "on"} and not FILE_NAME.fullmatch(body)
                or STATUS_TIME_WORDS.search(body)):
            return period, True
    relative_day = re.search(rf"\b(?:status|progress)\s+({STATUS_RELATIVE_DAY})[.!?]?$", active, re.I)
    if relative_day:
        return fragment[relative_day.start(1):relative_day.end(1)], False
    return None, False


def message_interpretation(store, state, prompt, selected, context, model_result,
                           source_offsets=None, source_length=None, *, use_templates=True):
    """Describe the full visible request without exposing removed client blocks or granting rights."""
    from .requests import discipline_matches, question_type, rank_discipline_matches
    from .instructions import table_correction

    offsets = range(len(prompt)) if source_offsets is None or len(source_offsets) != len(prompt) else source_offsets
    original_length = len(prompt) if source_length is None else source_length
    marks = [("active", 0)] * len(prompt)
    cursor = group = 0
    clause_bounds = []
    delimited = INACTIVE_TEXT.sub(lambda match: _mask_instruction(match, delimiters=True), prompt)
    for boundary in CLAUSE_BREAK.finditer(delimited):
        marks[cursor:boundary.start()] = [("active", group)] * (boundary.start() - cursor)
        punctuation = bool(re.fullmatch(r"[!?;.]+", boundary[0]))
        marks[boundary.start():boundary.end()] = [(("active" if punctuation else "boundary"), group)] * len(boundary[0])
        clause_bounds.append((cursor, boundary.end() if punctuation else boundary.start()))
        cursor = boundary.end()
        group += 1
    marks[cursor:] = [("active", group)] * (len(prompt) - cursor)
    clause_bounds.append((cursor, len(prompt)))
    for inactive in INACTIVE_TEXT.finditer(prompt):
        marks[inactive.start():inactive.end()] = [("quoted", inactive.start())] * len(inactive[0])
    index = 0
    while index < len(prompt):
        end = index + 1
        while end < len(prompt) and marks[end] == marks[index]:
            end += 1
        if marks[index][0] == "active":
            left, right = index, end
            while left < right and prompt[left].isspace():
                left += 1
            while right > left and prompt[right - 1].isspace():
                right -= 1
            marks[index:left] = [("spacing", marks[index][1])] * (left - index)
            marks[right:end] = [("spacing", marks[index][1])] * (end - right)
        index = end
    parts = []
    semantics = {}
    interpreted = set()
    clause_parts = [[] for _ in clause_bounds]
    clause_position = 0
    spacing_count = 0
    start = 0
    for end in range(1, len(prompt) + 1):
        if end != len(prompt) and marks[end] == marks[start]:
            continue
        kind = marks[start][0]
        fragment = prompt[start:end]
        if not fragment.strip() and kind == "active":
            kind = "spacing"
        intents = []
        if kind == "active" and marks[start][1] not in interpreted:
            clause = marks[start][1]
            interpreted.add(clause)
            _, finish = clause_bounds[clause]
            full = prompt[start:finish].strip()
            active = masked_text(full)
            if active.strip(" \ufff0.!?"):
                fragment = full
            else:
                fragment = active
            work = request_work(fragment)
            intents = list(work["kinds"])
            if UNCERTAINTY.match(fragment):
                intents.append("uncertainty")
            if DISCUSSION_REQUEST.match(fragment):
                intents.append("discussion")
            if DISPLAY_REQUEST.match(fragment):
                intents.append("display")
            if DISPATCH_REQUEST.match(fragment):
                intents.append("dispatch")
                if re.search(r"\b(?:get|give|provide|prepare)\s+(?:\w+\s+)?proposals?\b", fragment, re.I):
                    intents.append("proposals")
            if RESULT_REQUEST.match(fragment):
                intents.append("results")
            if DOCUMENT_REQUEST.match(fragment):
                intents.append("document")
            if stop_request(fragment.strip()) or STOP_ALONE.fullmatch(fragment.strip()):
                intents.append("stop")
            if (USAGE_RESTRICTION.search(active) and re.search(STOP_WORDS, active, re.I)
                    or table_correction(active)):
                intents.append("presentation")
            if question_type(active) or "?" in active:
                intents.append("question")
            if CAPABILITY_INVENTORY.match(fragment):
                intents.append("inventory")
            if STATUS_REPORT.match(fragment):
                intents.append("status")
            if STATUS_TABLE_REQUEST.search(active) and (re.match(
                    r"(?:please\s+)?(?:include|add|give|provide|show|use|put|keep|report)\b", active, re.I)
                    or GOAL_CLOSURE_QUESTION.search(active)):
                intents.append("task status table")
            elif TASK_STATUS_REQUEST.search(active) and not re.match(
                    r"(?:please\s+)?(?:do not|don't|never|omit|skip)\b", active, re.I):
                intents.append("task status")
            if REASON_FIRST.match(fragment):
                intents.append("question")
            if KEEP_OTHERS_RUNNING.search(fragment):
                intents.append("preserve_work")
            if not intents and re.match(r"\s*(?:use|include|with|give|provide|report|answer)\b", fragment, re.I):
                intents.append("instruction")
        if kind == "spacing":
            spacing_count += 1
            ident = f"spacing-{spacing_count}"
        else:
            ident = f"part-{len(parts) - spacing_count + 1}"
        parts.append(dict(id=ident, kind=kind, spans=_original_spans(offsets, start, end),
                          intents=list(dict.fromkeys(intents)),
                          **({"basis": "request words"} if intents else {})))
        while clause_position + 1 < len(clause_bounds) and start >= clause_bounds[clause_position + 1][0]:
            clause_position += 1
        begin, finish = clause_bounds[clause_position]
        if begin <= start and end <= finish and kind != "spacing":
            clause_parts[clause_position].append((ident, start))
        if intents:
            semantics[ident] = (clause_position, start, finish)
        start = end
    found = request_work(prompt)
    active_fragments = [masked_text(prompt[begin:end]) for begin, end in clause_bounds]
    def permission_state(negative, positive):
        if any(re.search(negative, fragment, re.I) for fragment in active_fragments):
            return "refused"
        if any(re.search(positive, fragment, re.I) and not re.search(r"\b(?:do not|don['’]t|never|no)\b", fragment, re.I)
               and "?" not in fragment and "？" not in fragment
               for fragment in active_fragments):
            return "requested"
        return "not_stated"
    permission_classes = dict(
        logging=permission_state(r"\b(?:do not|don['’]t|never|no)\s+(?:log|record)\b",
                                 r"\b(?:log|record)\s+(?:this|my|the)\s+(?:message|request|prompt|text)\b"),
        storage="refused" if found["permissions"]["memory"]["state"] == "refused" else permission_state(
            r"\b(?:do not|don['’]t|never|no)\s+(?:store|save|retain|remember)\s+(?:this|my|the|any)\b"
            r"(?:\s+(?:message|request|prompt|text|conversation|information))?",
            r"\b(?:store|save|retain|remember)\s+(?:this|my|the)\s+(?:message|request|prompt|text)\b"),
        training=permission_state(r"\b(?:do not|don['’]t|never|no)\s+(?:(?:consent|agree|allow|permit)\b[^.!?;\n]*\b)?train(?:ing)?\b"
                                  r"|\b(?:do not|don['’]t|never|no)\s+(?:consent|agree|allow|permit)\b[^.!?;\n]*\btrain(?:ing)?\b",
                                  r"\b(?:consent|agree|allow|permit)\b[^.!?;\n]*\btrain(?:ing)?\b"),
        implementation=found["permissions"]["edit"]["state"])
    words = ". ".join(active_clauses(prompt)[0])
    eligible, _ = request_parts(prompt, include_scope_statements=False)
    match_text = ". ".join(INACTIVE_TEXT.sub(_mask_instruction, clause) for clause in eligible)
    word_matches = discipline_matches(match_text.replace("’", "'")) if match_text else []
    word_scores = rank_discipline_matches(word_matches)
    word_question = question_type(words) if words else None
    model = model_result if isinstance(model_result, dict) else None
    model_kinds = {}
    if model:
        for batch in model.get("batches", ()):
            for name, score in batch.get("kinds", {}).items():
                model_kinds[name] = max(score, model_kinds.get(name, 0))
    conflicts = []
    if word_question and model_kinds and max(model_kinds, key=model_kinds.get) not in {word_question, "none"}:
        conflicts.append(dict(field="question_type", words=word_question,
                              classifier=max(model_kinds, key=model_kinds.get)))
    task = current_recall_task(store, state, selected, context) if selected else None
    # A subjectless active follow-up may refer to exactly one current task.
    supplied_task = isinstance(context, dict) and isinstance(context.get("current_task"), dict)
    routes = []
    if selected and isinstance(selected.get("goal_routes"), list) and selected["goal_routes"] and isinstance(selected["goal_routes"][0], tuple):
        used = {}
        for request, route in selected["goal_routes"]:
            position = prompt.find(request, used.get(request, 0))
            if position >= 0:
                routes.append((position, position + len(request), route))
                used[request] = position + len(request)
    elif selected:
        routes.append((0, len(prompt), selected))
    responses = []
    all_limits = list(dict.fromkeys([*request_parts(prompt)[1], *(selected.get("constraints", ()) if selected else ()),
                                     *([preserve[0]] if (preserve := KEEP_OTHERS_RUNNING.search(prompt)) else [])]))
    restrictions = [value for value in all_limits if USAGE_RESTRICTION.search(value) or re.search(
        r"\b(?:bullet|puces|format|style|language|langue|fran[çc]ais|anglais|sentence|phrase|words|mots)\b", value, re.I)]
    referenced_tasks = set()
    for part in parts:
        if not part["intents"]:
            continue
        clause, part_start, part_end = semantics[part["id"]]
        fragment = prompt[part_start:part_end].strip()
        route = next((row for begin, end, row in routes if begin < part_end and part_start < end), None)
        attach = (responses and (part["intents"] == ["instruction"] or
                  "task status table" in part["intents"] and "question" in responses[-1] or
                  part["intents"] == ["presentation"] and table_correction(masked_text(fragment))
                  and "question" in responses[-1]
                  and not any(table_correction(masked_text(text)) for text in responses[-1].get("presentation", ()))))
        response = (responses[-1] if attach else
                    dict(parts=[], recipient=(route.get("owner_profile") or "current chat") if route else "current chat",
                         purpose=route.get("operation") if route else "answer request", medium="chat"))
        response["parts"].extend(ident for ident, start in clause_parts[clause] if start >= part_start)
        if route:
            response.update({key: route[key] for key in ("goal_id", "goal_revision") if key in route})
            if route.get("mode") == "blocked":
                response["procedure_gap"] = route.get("reason")
            if route.get("subject") and ("question" not in part["intents"] or route.get("goal_id")):
                response.setdefault("subject", route["subject"])
        if route and route.get("evidence_obligation") not in (None, "none"):
            response["evidence"] = route["evidence_obligation"]
        if isinstance(context, dict) and isinstance(context.get("reader"), str):
            response["reader"] = context["reader"]
        response_task = current_recall_task(store, state, route, context) if route else None
        if "results" in part["intents"]:
            from .template_selection import response_guidance

            response_task, gap = response_task_reference(store, state, fragment, context, route)
            if gap:
                response.setdefault("unresolved", []).append(gap)
                response.setdefault("required_content", []).extend(["available evidence", "recorded outcomes"])
        if response_task:
            referenced_tasks.add(response_task)
            task_scope = job_recall_scope(state["jobs"][response_task])
            response["prior_revision"] = task_scope["input_revision"]
            if "results" in part["intents"]:
                response["writing_context"] = response_guidance(fragment, task_scope)
        if restrictions:
            response["presentation"] = list(restrictions)
        if "presentation" in part["intents"]:
            response.setdefault("presentation", []).append(fragment)
        lengths = [match[0] for match in re.finditer(
            r"\b(?:\d+|one|two|une?|deux)\s+(?:sentences?|phrases?|words?|mots|paragraphs?|paragraphes?)\b", fragment, re.I)]
        if lengths:
            response.setdefault("length", []).extend(lengths)
        if route and isinstance(route.get("plan_reference"), dict):
            response["document_revision"] = route["plan_reference"].get("revision") or route["plan_reference"]["sha256"]
        if target := re.search(r"(?<!\w)[\w./-]+\.(?:md|py|json|txt|pdf|docx)\b", fragment, re.I):
            response["target"] = target[0]
            if "execution" in part["intents"] or request_work(fragment)["permissions"]["edit"]["state"] == "requested":
                response["medium"] = "file"
                if route is None:
                    response["purpose"] = "write requested file"
        if required := re.search(r"\b(?:include|cover|report|give|provide)\s+[^.!?;\n]+", fragment, re.I):
            response.setdefault("required_content", []).append(required[0])
        if "uncertainty" not in part["intents"] and (checks := re.search(
                r"\b(?:check|verify|test)\s+[^.!?;\n]+", fragment, re.I)):
            response.setdefault("checks", []).append(checks[0])
        if headings := re.search(r"\bheadings?\s*(?::|of|named|called)\s*[^.!?;\n]+", fragment, re.I):
            response.setdefault("headings", []).append(headings[0])
        if "question" in part["intents"]:
            question = fragment
            if "preserve_work" in part["intents"] and (preserve := KEEP_OTHERS_RUNNING.search(question)):
                question = question[:preserve.start()].rstrip(" ,;")
            response["question"] = question
            response["purpose"] = "answer question"
        if "inventory" in part["intents"]:
            response.setdefault("required_content", []).extend(["existing capabilities", "source locations"])
        if "status" in part["intents"]:
            response.setdefault("required_content", []).extend(["available status facts", "sources"])
        if "preserve_work" in part["intents"]:
            response.setdefault("required_content", []).append("reason first")
        if discussion := DISCUSSION_REQUEST.match(fragment):
            response.update(purpose="discussion", subject=discussion["subject"].rstrip(".!?"))
            if re.fullmatch(r"(?:point|item|step)\s+\d+", response["subject"], re.I):
                response["unresolved"] = [f"subject of {response['subject']}"]
        if display := DISPLAY_REQUEST.match(fragment):
            response.update(purpose="display", subject=display["subject"].rstrip(".!?"),
                            action=fragment, access="read-only")
        if dispatch := DISPATCH_REQUEST.match(fragment):
            response.update(purpose="dispatch", recipient=dispatch["recipient"], action=dispatch["work"])
            if dispatch["one"]:
                response["recipient_count"] = 1
            if "proposals" in part["intents"]:
                response.setdefault("required_content", []).append("solution proposals")
            if re.search(r",\s*apply(?:\s+now)?[.!]?$", fragment, re.I):
                response["constraints"] = ["Apply the stated assignment. Verify authority before any other effect."]
        if "uncertainty" in part["intents"]:
            response.update(purpose="uncertainty", evidence=fragment)
        if "status" in part["intents"]:
            response.update(purpose="status", action=fragment)
        task_status = "task status" in part["intents"]
        status_table = "task status table" in part["intents"]
        closure = GOAL_CLOSURE_QUESTION.search(masked_text(fragment))
        if task_status or status_table or closure:
            if (task_status or status_table) and not (attach or closure):
                response.update(purpose="execution status", action=fragment)
            if task_status or status_table:
                response.setdefault("required_content", []).extend(["execution evidence", "task states"])
            period, unresolved_period = execution_status_period(fragment)
            response["period"] = period or response.get("period", "current session")
            status = dict(mode="required" if task_status or status_table else "if answer contains task status")
            current_plan = context.get("current_plan") if isinstance(context, dict) else None
            named_plan = re.search(r"(?<![\w/.-])[\w./-]+\.md\b", fragment, re.I)
            needs_plan = named_plan or re.search(r"\bplan\b", masked_text(fragment), re.I)
            if needs_plan or (closure or status_table) and current_plan is not None:
                # The supplied current plan never stands in for a different file named by the request.
                candidate = current_plan if isinstance(current_plan, dict) else None
                if named_plan and (not candidate or candidate.get("path") != named_plan[0]):
                    candidate = None
                plan = checked_plan_reference(store, candidate)
                if plan:
                    status["plan_reference"] = plan
                else:
                    status["inventory_gap"] = "current plan identity or revision"
            previous_status = response.get("execution_status", {})
            if "plan_reference" not in status and "inventory_gap" not in status:
                status = {**previous_status, **status}
            if unresolved_period:
                status["period_gap"] = "Verify the reporting period using the original request and its source records."
            elif period:
                status.pop("period_gap", None)
            elif "period_gap" in previous_status:
                status["period_gap"] = previous_status["period_gap"]
            response["execution_status"] = status
        if "results" in part["intents"]:
            response.update(purpose="results", action=fragment)
        if "document" in part["intents"]:
            response.update(purpose="document", action=fragment)
            if DOCUMENT_REQUEST.match(fragment).group().casefold().lstrip().startswith(("can ", "could ", "would ", "will ")):
                response.pop("question", None)
        if use_templates and "document" in part["intents"]:
            from .template_selection import document_guidance
            document_context = {}
            if response_task:
                job = state["jobs"][response_task]
                conditions = job.get("request", {}).get("conditions", {})
                if isinstance(conditions, dict):
                    document_context = {key: deepcopy(conditions[key]) for key in
                                        ("purpose", "stage", "domain", "reader", "medium", "rights_revision", "procedure_revision",
                                         "source_revision", "report_id", "report_use", "report_decisions", "prior_template")
                                        if key in conditions}
                document_context["project"] = store.key
                document_context.setdefault("purpose", job_recall_scope(job).get("purpose"))
                document_context.setdefault("stage", job_recall_scope(job).get("stage"))
            try:
                response["templates"] = document_guidance(fragment, local_models.settings()["template_results"],
                                                           context=document_context, model_result=model_result)
            except (OSError, ValueError, KeyError, TypeError):
                response.setdefault("unresolved", []).append("document guide source or selection")
        if not responses or responses[-1] is not response:
            responses.append(response)
    corrections = [(response, [ident for ident in response["parts"] if ident in semantics
                               and table_correction(masked_text(prompt[slice(*semantics[ident][1:])]))])
                   for response in responses]
    correction_count = sum(bool(identities) for _, identities in corrections)
    if isinstance(context, dict):
        scoped_answers = context.get("previous_answers")
        previous_answer = context.get("previous_answer")
    else:
        scoped_answers = previous_answer = None
    for response, identities in corrections:
        if not identities:
            continue
        references = [scoped_answers[ident] for ident in identities if ident in scoped_answers] \
            if isinstance(scoped_answers, dict) else []
        if not references and correction_count == 1 and previous_answer is not None:
            references = [previous_answer]
        previous = checked_previous_answer(store, references[0]) if len(references) == 1 else None
        if previous:
            response["previous_answer"] = previous
        else:
            response.setdefault("unresolved", []).append("previous table reference")
    if not task and len(referenced_tasks) == 1:
        task = next(iter(referenced_tasks))
    return dict(version=1, message=dict(text=prompt, source_length=original_length,
                                         source_sha256=hashlib.sha256(prompt.encode()).hexdigest(),
                                         spans=_original_spans(offsets, 0, len(prompt))),
                classification=dict(intents=sorted({intent for part in parts for intent in part["intents"]}),
                                    activity=selected.get("activity") if selected else None,
                                    activity_basis=selected.get("reason") if selected else "word evidence",
                                    recommendation=selected.get("next_action") if selected else None,
                                    available_model_labels=["question_type", "discipline"],
                                    activity_model_label=None,
                                    word_question=word_question, word_disciplines=word_scores,
                                    word_discipline_matches=word_matches,
                                    classifier=model, contradictions=conflicts),
                parts=parts,
                authority=dict(existing_task=task, current_task="verified" if task else "invalid" if supplied_task else "absent",
                               new_orders=found, limits=all_limits,
                               permission_classes=permission_classes,
                               exclusions=[selected["reason"]] if selected and selected.get("mode") == "blocked" else [],
                               classifier_rights="NONE"),
                context=dict(project_scope=digest(getattr(store, "key", None)),
                             actor_scope=digest(getattr(store, "actor", None)),
                             session_scope=digest(getattr(store, "session", None)), current_task=task,
                             plan_reference=selected.get("plan_reference") if selected else None,
                             sources=(["current task receipt"] if task else []) +
                                     (["verified plan file"] if selected and selected.get("plan_reference") else []),
                             unresolved=(["current_task"] if supplied_task and not task else []) +
                                        (selected.get("unresolved", []) if selected else [])),
                coverage=dict(text=dict(examined=_original_spans(offsets, 0, len(prompt)),
                                        removed_client_and_edge_characters=original_length - len(prompt)),
                              classifier=model.get("coverage") if model else None,
                              continuation=model.get("coverage", {}).get("continuation") if model else None),
                responses=responses)


def checked_plan_reference(store, candidate):
    """Use a plan reference only when its file and owner scope agree with the live project."""
    if not isinstance(candidate, dict) or any(candidate.get(key) != expected for key, expected in (
            ("project", store.key), ("actor", store.actor), ("session", store.session))):
        return None
    name, expected = candidate.get("path"), candidate.get("sha256")
    if not isinstance(name, str) or not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
        return None
    relative = Path(name)
    if relative.is_absolute() or ".." in relative.parts:
        return None
    path = store.project / relative
    try:
        if path.resolve(strict=True) != path or not path.is_file():
            return None
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None
    if actual != expected:
        return None
    return dict(path=name, sha256=actual, revision=candidate.get("revision") if isinstance(candidate.get("revision"), str) else None)


def checked_previous_answer(store, candidate):
    """Verify a scoped file revision and a unique Markdown table header."""
    if store.session is None or not isinstance(candidate, dict) or any(candidate.get(key) != expected for key, expected in (
            ("project", store.key), ("actor", store.actor), ("session", store.session))):
        return None
    name, expected, locator = (candidate.get(key) for key in ("path", "sha256", "locator"))
    if not isinstance(name, str) or not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
        return None
    if not isinstance(locator, str) or "\n" in locator or locator.count("|") < 2:
        return None
    relative = Path(name)
    if relative.is_absolute() or ".." in relative.parts:
        return None
    path = store.project / relative
    try:
        if path.resolve(strict=True) != path or not path.is_file():
            return None
        data = path.read_bytes()
        text = data.decode("utf-8")
    except (OSError, UnicodeError):
        return None
    if hashlib.sha256(data).hexdigest() != expected:
        return None
    rows = text.splitlines()
    if rows.count(locator) != 1:
        return None
    index = rows.index(locator)
    if index + 1 >= len(rows) or not re.fullmatch(r"\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)*\|?\s*", rows[index + 1]):
        return None
    return dict(path=name, sha256=expected, locator=locator)


def request_suggestion(store, prompt, state=None, *, context=None, model_result=_UNCLASSIFIED):
    """Return the text of the suggestion, or None."""
    from .requests import suggest

    if CASUAL_ACKNOWLEDGMENT.fullmatch(prompt.strip()) or re.fullmatch(r"(?:what (?:has )?changed (?:in|since) (?:the|your) "
                    r"(?:previous|last) (?:answer|reply|response))"
                    r"[\s.!?,…]*", prompt.strip(), re.IGNORECASE):
        return None
    clauses, _, _ = active_clauses(prompt)
    request = ". ".join(clauses)
    if model_result is _UNCLASSIFIED:
        model_result = classify_request_model(prompt, context)
    suggestion = suggest(request, limit=None, complete=True) if clauses else None
    model = {}
    if model_result and model_result['batches']:
        kinds, roles = {}, {}
        for batch in model_result['batches']:
            for name, score in batch['kinds'].items():
                kinds[name] = max(score, kinds.get(name, 0))
            for name, score in batch['disciplines'].items():
                roles[name] = max(score, roles.get(name, 0))
        if kinds and roles.get('engineering', 0) >= .5:
            name = max(kinds, key=kinds.get)
            if name != 'none' and kinds[name] >= .5:
                model.update(question_type=name, question_probability=kinds[name])
            candidates = {name: score for name, score in roles.items() if name != 'engineering' and score >= .5}
            if candidates:
                model['disciplines'] = sorted(candidates.items(), key=lambda row: (-row[1], row[0]))
    suggestion = suggestion or dict(question_type=None, disciplines=[])
    display_count = local_models.settings()["discipline_results"]
    added = []
    conflicts = []
    if model.get("question_type"):
        if suggestion['question_type'] and suggestion['question_type'] != model['question_type']:
            conflicts.append(f"words: {suggestion['question_type']}; classifier: {model['question_type']}")
        suggestion["question_type"] = model["question_type"]
        added.append(f'question type (probability {model["question_probability"]:.2f})')
    if model.get("disciplines"):
        names = {name for name, _ in model['disciplines']}
        word_terms = {row['id']: row['terms'] for row in suggestion['disciplines']}
        suggestion["disciplines"] = [*(dict(id=name, terms=word_terms.get(name, [])) for name, _ in model['disciplines']),
                                     *(row for row in suggestion["disciplines"] if row['id'] not in names)]
        shown = model['disciplines'][:display_count]
        added.append('disciplines (' + ', '.join(f'{name}: {score:.2f}' for name, score in shown) +
                     (f'; {len(model["disciplines"])} total in message interpretation' if len(shown) < len(model['disciplines']) else '') + ')')
    cut = suggestion.get("characters_total")
    found = suggestion["question_type"] or suggestion["disciplines"]
    notice = None if found or language_covered(prompt) else LANGUAGE_NOTICE
    if not suggestion["question_type"] and not suggestion["disciplines"] and not cut and not notice:
        return None
    state = store.snapshot() if state is None else state
    if not resolve(store, state)["harness"] or not components.effective(store, state, "hook", components.HOOK):
        return None
    kind = suggestion["question_type"]
    names = ", ".join(row["id"] for row in suggestion["disciplines"][:display_count])
    omitted_disciplines = len(suggestion["disciplines"]) - min(display_count, len(suggestion["disciplines"]))
    parts = [notice] if notice else []
    if kind or names or cut:
        parts.append("Suggestion from words of the request. It selects no profile and grants no permission. Ignore it when it does not fit.")
    if names:
        parts.append(f"Possible disciplines: {names}.")
    if omitted_disciplines:
        parts.append(f"The suggestion shows {display_count} of {len(suggestion['disciplines'])} candidate disciplines.")
    if kind:
        parts.append(f"Question type: {kind}. For two or more possible answers, use the section 'Weigh options, values and causes' "
                     "of the skill engineering-discussion: keep every claim, also the claims that disagree. The owner decides.")
    if added:
        parts.append("The local classifier gave: " + ", ".join(added) + ".")
    if conflicts:
        parts.append("Question type evidence conflicts: " + "; ".join(conflicts) + ".")
    if model_result and model_result.get("state") not in (None, "success"):
        parts.append("The classifier did not supply a complete result. Use the word evidence.")
    if cut:
        parts.append(f"It reads the first {suggestion['characters_read']} of {cut} characters.")
    return " ".join(parts)


def render_prompt_route(store, selected, context=None, *, state=None, prompt=None,
                        model_result=None, source_offsets=None, source_length=None):
    """Render a route from a trusted local selection and one current snapshot."""
    if selected is None:
        return {}
    state = store.snapshot() if state is None else state
    effective = resolve(store, state)
    if not effective["harness"]:
        return {}
    if "goal_routes" in selected:
        return render_goal_routes(store, state, selected, context, prompt=prompt,
                                  model_result=model_result, source_offsets=source_offsets,
                                  source_length=source_length)
    from . import disclosure

    budget, references = disclosure.hook_limits()
    role = selected["owner_profile"]
    mode = selected["mode"]
    if selected["operation"] == "review engineering plan":
        plan = checked_plan_reference(store, selected.get("plan_reference"))
        selected = dict(selected, plan_reference=plan, subject=plan["path"] if plan else "current plan",
                        unresolved=[] if plan else ["current plan identity or revision"])
    request = selected.get("subject") or "" if prompt is None else prompt
    found = request_work(request)
    if mode == "local-retrieval" and any(
        RETRIEVAL_CONSTRAINT.match(action) for action in constraint_actions(selected["constraints"])
    ):
        mode = "blocked"
        selected.update(mode=mode, reason="retrieval-conflicts-with-constraint",
                        next_action="Identify an evidence source allowed by the stated constraint.")
    obligations = route_obligations(selected, found)
    forms = work_forms(found, obligations, request, listed=True)
    # A reply that keeps the selected route without texts names the command that gives them.
    selected["work"] = forms[-1]

    def blocked(reason):
        private = writer_payload(store, state, prompt, selected, context, model_result, source_offsets, source_length) \
            if prompt is not None else {}

        def build(work):
            route = {key: value for key, value in selected.items() if key != "message_interpretation"}
            if private:
                route["writer_instructions"] = private["writer_instructions"]
            route.update(work=work, obligation_ids=obligations)
            refresh_route_digest(route)
            response = dict(decision="block", reason=encode({
                "status": "BLOCKED", "reason": reason, "route": route,
            }).decode())
            return (response if hook_size(response) <= budget else None), ()

        return fit_work(forms, build) or hook_fallback(dict(selected, work=forms[-1]), "compact-byte-limit", permitted=False)

    try:
        if mode in package.ROUTE_MODES:
            selected = _compact_route(selected, obligations, store=store, state=state, found=found)
        else:
            selected["obligation_ids"] = obligations
            components.require_skills(store, state, components.ROUTER, *selected["skills"])
            if mode == "authority-check" and selected["operation"] == RECONSTRUCTION:
                require("local" in effective["locations"], "local harness unavailable")
                manifest = package.manifest()
                index = package.read_route_sections(manifest)
                section_references = []
                for skill, section in RECONSTRUCTION_SECTIONS.items():
                    reference = package.section_reference(index, skill, section)
                    body = package.scan_route_source(
                        manifest, package.ROOT, index["components"][skill],
                        bounds=(reference["start_byte"], reference["end_byte"]),
                    )
                    if digest(body) != reference["sha256"]:
                        raise package.RouteSourceError("reconstruction section changed")
                    section_references.append(reference)
                selected.update(detail="compact", package_version=manifest["version"], skill_references=section_references)
                selected["digest"] = digest(selected)  # `render` computes it again with the final form of `work`
    except package.RouteSourceError:
        return scoped_hook_fallback(store, state, selected, "compact-source-unverified", permitted=False,
                                    prompt=prompt or "", context=context, model_result=model_result,
                                    source_offsets=source_offsets, source_length=source_length)
    except package.RouteSectionError:
        return scoped_hook_fallback(store, state, selected, "compact-index-unavailable", permitted=True,
                                    prompt=prompt or "", context=context, model_result=model_result,
                                    source_offsets=source_offsets, source_length=source_length)
    except (ValueError, KeyError) as error:
        selected.update(mode="blocked", reason="required-component-unavailable",
                        next_action="Restore the required component before resuming the affected operation.")
        return scoped_hook_fallback(store, state, selected, "required-component-unavailable", permitted=False,
                                    prompt=prompt or "", context=context, model_result=model_result,
                                    source_offsets=source_offsets, source_length=source_length,
                                    cause=safe_failure(error)["reason"])
    if mode == "blocked":
        return blocked(selected["reason"])
    if prompt is not None:
        selected.update(writer_payload(store, state, prompt, selected, context, model_result,
                                       source_offsets, source_length))
    fallback = dict(selected, work=forms[-1])

    def render(payload):
        payload = dict(payload, **HOOK_CORRECTION.get())
        payload.pop("message_interpretation", None)
        expected = len(selected.get("skill_references", ()))
        shown = len(payload.get("skill_references", ()))
        if (shown < expected and role and mode in package.ROUTE_MODES and payload.get("owner_profile")
                and (budget < disclosure.DEFAULT_HOOK_BYTES or references < disclosure.DEFAULT_HOOK_REFERENCES)):
            count = expected + payload.get("recall_total", 0)
            payload.update(
                skill_references_omitted=expected - shown,
                reason="compact-reference-limit" if count > references else "compact-byte-limit",
                fallback=f"eng_sk route {role} --mode {mode} --detail full",
            )
            payload.setdefault("digest", None)
        refresh_route_digest(payload)
        return hook_context("Routing decision: " + encode(payload).decode())

    if mode in {"discussion", "local-retrieval", "planning", "authority-check"} and selected.get("subject"):
        # A continuation names no object in its words; the verified task context supplies it.
        text = selected["subject"] if prompt is None or selected["intent"] == "continuation" else prompt
        related = related_recall(store, state, text, operation=selected["operation"],
                                 task=current_recall_task(store, state, selected, context))
        if related["references"] or related["diagnostics"]:
            complete = recall_fit(dict(selected, work=forms[0]), related, dict, complete=True)
            scope = prompt_continuation_scope(store, state, complete, [(selected, found)], context)
            compact = {key: complete[key] for key in (
                "owner_profile", "mode", "intent", "operation", "subject", "constraints",
                "obligation_ids", "recall_total", "recall_next", "recall_input", "writer_instructions") if key in complete}
            if related.get("commands"):
                compact.setdefault("recall_next", related["commands"][0])
            compact["work"] = forms[-1]
            if disclosure.progressive(complete):
                if commands := related.get("commands"):
                    command = commands[0]
                    complete.setdefault("recall_next", command)
                    if command == commands[-1]:
                        complete.setdefault("recall_input", RECALL_INPUT)
                return disclosure.render(store, state, complete, render, initial=compact,
                                         budget=budget, size=hook_size, scope=scope,
                                         private_groups=("message_interpretation",))
            skill_refs = selected.get("skill_references", ())
            recall_rows = len(complete["recall"])
            needs_continuation = len(skill_refs) + recall_rows > references or hook_size(render(complete)) > budget
            additions = {}
            display = selected
            if needs_continuation or scope["effects"]:
                _, retained = disclosure.retain(store, state, complete, scope, required=needs_continuation)
                additions = retained if needs_continuation else {}
            if needs_continuation and recall_rows:
                available = max(0, references - min(recall_rows, references))
                if len(skill_refs) > available:
                    display = dict(selected, skill_references=skill_refs[:available],
                                   skill_references_omitted=len(skill_refs) - available)
            response = fit_work(forms, lambda work: recall_fit(
                dict(display, work=work, **additions), related, render))
            if response is None and len(selected["subject"]) > 400 and hook_size(render(fallback)) <= budget:
                # A shorter display subject leaves space for the exact continuation and the ordinary read.
                response = fit_recall(dict(display, work=forms[-1], subject=shortened(selected["subject"]),
                                           **additions), related, render)
            if response or related["references"]:
                display = (json.loads(response["hookSpecificOutput"]["additionalContext"].split("Routing decision: ", 1)[1])
                           if response and "Routing decision: " in response["hookSpecificOutput"]["additionalContext"] else compact)
                return disclosure.render(store, state, complete, render, initial=display,
                                         budget=budget, size=hook_size, scope=scope,
                                         private_groups=("message_interpretation",))
        elif related["other_sessions"]:
            selected = dict(selected, other_sessions=related["other_sessions"])
            # The command takes no place from the texts of `work`.
            work = next((form for form in forms if hook_size(render(dict(selected, work=form))) <= budget), forms[-1])
            for count in range(len(related["other_sessions_next"]), 0, -1):
                further = dict(selected, other_sessions_next=related["other_sessions_next"][:count])
                if hook_size(render(dict(further, work=work))) <= delivery_limits()[0]:
                    selected = further
                    break

    scope = prompt_continuation_scope(store, state, fallback, [(selected, found)], context)
    force_scoped = len(selected.get("skill_references", ())) > references or bool(scope["effects"])

    def build(work):
        payload = dict(selected, work=work)
        response = render(payload)
        if hook_size(response) <= budget:
            return response, ()
        if writer := payload.get("writer_instructions"):
            from .instructions import limited_forms

            for form in limited_forms(writer, "The host limit omits some guidance."):
                response = render(dict(payload, writer_instructions=form))
                if hook_size(response) <= budget:
                    return response, ()
        return None, ()

    response = None if force_scoped else fit_work(forms, build)
    if response:
        display = json.loads(response["hookSpecificOutput"]["additionalContext"].split("Routing decision: ", 1)[1])
        return disclosure.render(store, state, dict(selected, work=forms[0]), render, initial=display,
                                 budget=budget, size=hook_size, scope=scope,
                                 private_groups=("message_interpretation",))
    full = dict(selected, work=forms[0])
    reason = "compact-reference-limit" if len(selected.get("skill_references", ())) > references else "compact-byte-limit"
    if mode in package.ROUTE_MODES and role:
        initial = dict(owner_profile=role, mode=mode, operation=selected["operation"], reason=reason,
                       obligation_ids=obligations, fallback=f"eng_sk route {role} --mode {mode} --detail full")
        provisional = dict(operation_version=disclosure.VERSION, continuation_status="resolution_required",
                           required_before_dependent_action=True, task_revision="0" * 64,
                           expand=disclosure._expand("0" * 48))
        if hook_size(render(dict(initial, **provisional))) <= budget:
            _, bounds = disclosure.retain(store, state, full, scope, required=True)
            if writer := selected.get("writer_instructions"):
                from .instructions import limited_forms

                initial["writer_instructions"] = next((form for form in (writer, *limited_forms(
                    writer, "The host limit omits some guidance."))
                    if hook_size(render(dict(initial, writer_instructions=form, **provisional))) <= budget), writer)
            return disclosure.render(store, state, full, render, initial=dict(initial, **bounds),
                                     budget=budget, size=hook_size, scope=scope,
                                     private_groups=("message_interpretation",))
    return disclosure.render(store, state, full, render, budget=budget, size=hook_size, scope=scope,
                             initial=dict(fallback, required_before_dependent_action=True),
                             private_groups=("message_interpretation",))


def target(store, name):
    path = store.project / registry.relative(name, "output_path", (".json",))
    require(path.parent.is_dir(), f"output_path {name}: its folder does not exist")
    require(path.resolve() == path, f"output_path {name}: a link leads to another file")
    return path


def output_state(store, request):
    path = target(store, request["output_path"])
    return path, digest(path.read_bytes()) if path.exists() else None


def stale_output(store, request):
    """Return the refusal of a write whose target differs from the state that the request names, or None."""
    _, current = output_state(store, request)
    given, name = request.get("previous_digest"), request["output_path"]
    if current == given:
        return None
    found = ("does not exist, and the request names a previous_digest" if current is None else
             "exists, and the request names no previous_digest" if given is None else
             "holds other content than the previous_digest of the request names")
    action = (f"To replace this content, send a new request ID with previous_digest {current}" if current else
              "To write a new file, send a new request ID without previous_digest")
    return f"stale output approval: output_path {name} {found}. The launcher started no run and changed no file. {action}"


def require_output(store, request):
    if stale := stale_output(store, request):
        raise ValueError(stale)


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


def control_records(store, state):
    """Yield each project file that the stage control reads, with its function."""
    control = resolve(store, state).get("stage_control") or {}
    if control.get("versions_path"):
        yield control["versions_path"], "version record"
    for role, row in control.get("reviewer_records", {}).items():
        yield row["path"], f"reviewer record of the role {role}"
    for key in state["decision_active"].values() if control else ():
        if case := state["decision_routes"].get(key, {}).get("case"):
            yield case, "case of the active route"


def control_record_hold(store, state, job):
    """Return a hold when a request writes a record of the stage control without a write authorization."""
    name = job.get("request", {}).get("output_path")
    event = state["decision_events"].get((job.get("stage_ref") or {}).get("authorization_event_id"), {})
    if not name or event.get("record", {}).get("write", {}).get("path") == name:
        return []
    path = store.project / name
    role = next((role for record, role in control_records(store, state) if goal_protection.same_entry(path, store.project / record)), None)
    return [dict(field=None, control_record=name, reason=(
        f"The file {name} is a record of the stage control: {role}. A write to it needs an authorization event with its path. "
        f"The output is in the field result, and nothing is published. An authorized write has a new request ID. "
        f"eng_sk cancel {job['request_id']} ends this request."))] if role else []


def execution_key(job, snapshot):
    """Match the operation and its current inputs, evidence and comparison contract."""
    ref = job.get("stage_ref", {})
    assignment = {key: ref[key] for key in STAGE_FIELDS if key in ref}
    return digest([
        job["project"], job["actor"], job["session"], job["operation"], job_recall_scope(job),
        job["input_digest"], job["evidence_digest"], job["revision"], snapshot["host"],
        job["policy_revision"], job["request"].get("conditions", {}), assignment,
        job.get("stage_context", {}).get("scope"),
        *([job["request"]["procedure_search"]] if "procedure_search" in job["request"] else []),
    ])


def request_purpose(job):
    """The purpose of a request: the decision that uses its result. The input comes before the conditions."""
    request = job["request"]
    return next((part["purpose"] for part in (request.get("input"), request.get("conditions"))
                 if isinstance(part, dict) and part.get("purpose") is not None), None)


def purpose_text(job):
    purpose = request_purpose(job)
    return purpose if isinstance(purpose, str) and purpose.strip() else None


def calculation_basis(state, job, contract, shared):
    """Return each part that decides the result of a declared calculation, by its name.

    With `shared`, the input is the one that the procedure reads: without the purpose, and with exact quantities. The
    stage names an occurrence and is no part.
    """
    data, ref = job["request"]["input"], job.get("stage_ref") or {}
    scope = job_recall_scope(dict(job, input_digest=None))
    authorization = state.get("decision_events", {}).get(ref.get("authorization_event_id"), {})
    return dict(
        input=registry.basis_input(contract, registry.calculation_input(data)) if shared else data,
        **{name: scope.get(name) for name in registry.SCOPE_PARTS},
        conditions=job["request"].get("conditions", {}), evidence=job.get("evidence_digest"),
        procedure=job.get("revision"), policy=job.get("policy_revision"),
        route=[ref.get("route_id"), ref.get("route_revision")], artifact_revision=ref.get("artifact_revision"),
        prerequisites=authorization.get("dependency_pins"),
        **({"procedure_search": job["request"]["procedure_search"]} if "procedure_search" in job["request"] else {}),
    )


def basis_differences(state, contract, current, earlier):
    """Name the parts that differ. A part of the scope has its own name and not the one of its input field."""
    names = [name for name in dict.fromkeys((*current, *earlier))
             if name != "input" and digest(current.get(name)) != digest(earlier.get(name))]
    if "procedure" in names:
        first, second = (state["stages"].get(row["procedure"]) or {} for row in (current, earlier))
        if first.get("host") != second.get("host"):
            names.append("host")
            if all(first.get(key) == second.get(key) for key in ("files", "contract")):
                names.remove("procedure")
    if digest(current["input"]) != digest(earlier["input"]):
        declared = [f"input.{row['name']}" for row in registry.definition(contract).get("inputs", [])]
        paths = _different_paths(current["input"], earlier["input"], "input") or ["input"]
        paths = [next((name for name in declared if path.startswith((name + ".", name + "["))), path) for path in paths]
        names.extend(path for path in dict.fromkeys(paths) if path.removeprefix("input.") not in names)
    return names


def calculation_refusal(store, state, job, *, observations=None, checked=False):
    """Return the reason why a verified result with the same basis does not serve, or None.

    `checked` states that the caller proved the current authority and evidence with another request.
    """
    try:
        if not checked:
            check(store, state, job, observations=observations)
        seen = set()
        while True:
            if rejected_result(job, state):
                return "result rejected"
            verify_result(store, job)
            source = job.get("calculation_record", {}).get("reused_from")
            if source is None:
                return None
            seen.add(job["request_id"])
            job = state["jobs"][source["request_id"]]
            require(job["request_id"] not in seen and job.get("output_digest") == source["result_digest"],
                    "the source of a reused result changed")
    except (KeyError, OSError, TypeError, ValueError):
        return "receipt unavailable"


def calculation_differences(state, contract, job, prior, marked, current):
    """Name each part of the basis that differs in an earlier result. `current` keeps the basis of the request."""
    purpose, hidden = request_purpose(job), prior.get("calculation_input") == registry.WITHOUT_PURPOSE
    shared = marked and hidden
    if shared not in current:
        current[shared] = calculation_basis(state, job, contract, shared)
    names = basis_differences(state, contract, current[shared], calculation_basis(state, prior, contract, shared))
    if shared and purpose_text(job) is None and digest(purpose) != digest(request_purpose(prior)) \
            or hidden and not marked and "purpose" in job["request"]["input"] and "input.purpose" not in names:
        names.append("input.purpose")
    return names


def calculation_source(store, state, job, snapshot, *, observations=None):
    """Return a checked calculation receipt with the same basis, or what differs from the nearest earlier one."""
    contract = snapshot["contract"]
    if not contract.get("calculation") or job["request"].get("output_path") is not None:
        return None
    marked = registry.purpose_shared(state, job["revision"])
    current, candidates, refused = {}, [], []
    for prior in state["jobs"].values():
        if (prior.get("request_id") == job.get("request_id")
                or prior.get("status") != "VERIFIED"
                or prior.get("runner", "local") != "local"
                or prior.get("reuse") or prior.get("provisional_dependencies")
                or prior.get("effect_handoff") or not prior.get("revision")
                or prior.get("request", {}).get("output_path") is not None
                or any(prior.get(key) != job.get(key) for key in ("project", "actor", "session", "operation"))):
            continue
        try:
            names = calculation_differences(state, contract, job, prior, marked, current)
        except (AttributeError, KeyError, TypeError, ValueError):
            continue  # A malformed record of an earlier version gives no basis.
        reason = (calculation_refusal(store, state, prior, observations=observations) if not names
                  else "result rejected" if rejected_result(prior, state) else None)
        if reason:
            names.append(reason)
        if names:
            refused.append((len(names), -(prior.get("started") or prior.get("prepared_at") or 0), prior["request_id"], names))
        else:
            candidates.append(prior)
    # A program that got the purpose can give another result. This is no conflict with a result without the purpose.
    candidates = [row for row in candidates if row.get("calculation_input") == registry.WITHOUT_PURPOSE] or candidates
    # The result of a run comes before a receipt that reuses it.
    candidates.sort(key=lambda row: ("reused_from" in row.get("calculation_record", {}), row["request_id"]))
    nearest = None if candidates or not refused else min(refused)
    return dict(conflict=len({row.get("output_digest") for row in candidates}) > 1, candidates=candidates,
                source=candidates[0] if candidates else None,
                not_reused=nearest and dict(request_id=nearest[2], differs=nearest[3]))


def carry_refusal(store, state, prior):
    """Return the reason why the result of a stage cannot serve an equal stage of another route revision, or None."""
    if (prior.get("status") != "VERIFIED" or prior.get("runner", "local") != "local" or not prior.get("revision")
            or any(prior.get(name) for name in ("reuse", "publication", "provisional_dependencies"))
            or prior["request"].get("output_path") is not None):
        return "no verified local result without a project file"
    ref = prior.get("stage_ref") or {}
    try:
        check_identity(store, prior)
        authorization = state["decision_events"][ref["authorization_event_id"]]
        if not authorization_is_current(stage_events(state, identity(ref)), authorization):
            return "authorization withdrawn, stopped or replaced"
    except (KeyError, TypeError, ValueError):
        return "receipt unavailable"
    return calculation_refusal(store, state, prior, checked=True)


def prerequisite_results(state, job):
    """The result digest and the verdict of each prerequisite stage at the authorization of a request."""
    event = state["decision_events"].get((job.get("stage_ref") or {}).get("authorization_event_id"), {})
    return {name: (row.get("result") or {}).get("result_digest") and [row["result"]["result_digest"], row["result"].get("engineering_verdict")]
            for name, row in (event.get("dependency_pins") or {}).items()}


def equal_stage_results(store, state, job, contract, route, *, needed=None):
    """Return each usable result of the stage of a request whose stage and basis are equal in the given route record.

    The route revision, the authorization and the time of a prerequisite can differ. Its result and its verdict are equal.
    `needed` gives these results for a request without an authorization in the route.
    """
    from .planning import affected_stages

    ref, current, affected, found = job["stage_ref"], {}, {}, []
    marked = registry.purpose_shared(state, job["revision"])
    needed = prerequisite_results(state, job) if needed is None else needed
    for prior in state["jobs"].values():
        earlier = prior.get("stage_ref") or {}
        if any(earlier.get(name) != ref[name] for name in ("route_id", "stage_id")) or prior.get("operation") != job["operation"]:
            continue
        key = digest([earlier["route_id"], earlier.get("route_revision")])
        record = state["decision_routes"].get(key)
        if record is None or record["family"] != route["family"] or carry_refusal(store, state, prior):
            continue
        if key not in affected:
            affected[key] = {row["stage"] for row in affected_stages(
                record["route"], record["evidence"], route_changes(state, record, route))}
        try:
            names = calculation_differences(state, contract, job, prior, marked, current)
        except (AttributeError, KeyError, TypeError, ValueError):
            continue  # A malformed record of an earlier version gives no basis.
        if (ref["stage_id"] not in affected[key] and set(names) <= {"route", "prerequisites"}
                and prerequisite_results(state, prior) == needed):
            found.append(prior)
    return found


def carried_result(store, state, job, snapshot, *, needed=None):
    """Return the result of an equal stage in another revision of the same route, or None.

    The check of the request proved its own authorization, the current versions and the current evidence. Two results
    that differ give None, so the stage runs.
    """
    contract, ref = snapshot["contract"], job.get("stage_ref")
    if not ref or not contract.get("calculation") or job["request"].get("output_path") is not None:
        return None
    route = state["decision_routes"][digest([ref["route_id"], ref["route_revision"]])]
    found = equal_stage_results(store, state, job, contract, route, needed=needed)
    if len({row["output_digest"] for row in found}) != 1:
        return None
    # The result of a run comes before a receipt that reuses it.
    return min((row for row in found if row["stage_ref"]["route_revision"] != ref["route_revision"]), default=None,
               key=lambda row: ("reused_from" in row.get("calculation_record", {}), row["request_id"]))


def calculation_record(contract, job, invocation_count, **reuse):
    calculation = contract["calculation"]
    return dict(inputs=calculation["inputs"], assumptions=calculation["assumptions"], formula=calculation["formula"],
                result_reference=calculation["result_reference"], purpose=purpose_text(job),
                invocation_count=invocation_count, **reuse)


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


def publication_reference(job, request, size_bytes, authorization, *, role=None):
    """Describe the retained artifact using explicit job and destination metadata."""
    path = Path(request["output_path"])
    parts = path.parts
    retention = ("durable" if parts and parts[0] == "_local" else
                 "temporary" if parts and parts[0] == "tmp" else "unknown")
    conditions = request.get("conditions", {})
    input_data = request.get("input", {})
    purpose = conditions.get("purpose") or input_data.get("purpose")
    pins = authorization.get("dependency_pins")
    return dict(
        owner=dict(project=job.get("project"), actor=job.get("actor"), role=role),
        purpose=purpose,
        revision=job.get("revision"),
        retention=retention,
        dependencies=pins,
        size_bytes=size_bytes,
    )


def retire_intermediates(store, lifetimes, *, authorized=()):
    """Review caller-identified scratch outputs. Only exact, separately approved pins can retire."""
    from contextlib import nullcontext
    rows = []
    grants = list(authorized)
    with (store.transaction() if grants else nullcontext(store.snapshot())) as state:
        if grants:
            require(resolve(store, state)["harness"], "harness disabled")
        for ident, lifetime in lifetimes.items():
            job = state["jobs"].get(ident, {})
            pub = job.get("publication", {})
            ref = pub.get("reference", {})
            owner = ref.get("owner", {})
            name = pub.get("target")
            if (owner.get("project") != store.key or owner.get("actor") != store.actor
                    or job.get("session") != store.session or job.get("request_id") != ident):
                continue
            if pub.get("status") == "RETIRED":
                continue
            row = dict(request_id=ident, path=name, purpose=ref.get("purpose"),
                       size_bytes=ref.get("size_bytes"), disposition="retained")
            rows.append(row)
            if (ref.get("retention") != "temporary" or not row["purpose"]
                    or job.get("status") != "VERIFIED" or pub.get("status") != "PUBLISHED"
                    or pub.get("previous_digest") is not None or pub.get("disposition")
                    or pub.get("digest") != job.get("output_digest")
                    or name != job.get("request", {}).get("output_path")
                    or not isinstance(name, str) or not name.startswith("tmp/")
                    or not isinstance(lifetime, dict) or lifetime.get("kind") != "intermediate"
                    or lifetime.get("last_use_complete") is not True or lifetime.get("references") != []):
                continue
            pin = dict(request_id=ident, path=name, sha256=pub["digest"], revision=ref.get("revision"))
            if not pin["revision"] or ref["revision"] != job.get("revision"):
                continue
            try:
                path = target(store, name)
                info = path.lstat()
                if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                        or info.st_size != row["size_bytes"] or not publication_matches(path, pub)):
                    continue
                row.update(disposition="eligible", pin=pin)
                if pin in grants:
                    current = path.lstat()
                    if (path.resolve(strict=True) != path or current.st_ctime_ns != info.st_ctime_ns
                            or (current.st_dev, current.st_ino) != (info.st_dev, info.st_ino)):
                        row.update(disposition="retained", reason="file changed")
                        continue
                    path.unlink()
                    pub.update(status="RETIRED", retired=pin)
                    row["disposition"] = "removed"
            except (OSError, ValueError, KeyError) as error:
                row.update(disposition="retained", reason=type(error).__name__)
    totals = {}
    for row in rows:
        key = row["disposition"]
        totals.setdefault(key, 0)
        if type(row["size_bytes"]) is int and totals[key] is not None:
            totals[key] += row["size_bytes"]
        else:
            totals[key] = None
    return dict(outputs=rows, bytes=totals, eligible=[r["pin"] for r in rows if r["disposition"] == "eligible"])


def rejected_verdict(value):
    if isinstance(value, str):
        return value in {"FAIL", "REJECT", "REJECTED"}
    if isinstance(value, dict):
        return any(rejected_verdict(value.get(key)) for key in ("state", "status", "decision", "verdict")
                   if isinstance(value.get(key), str))
    return False


def stage_verdict(verdicts):
    """One engineering verdict from the verdicts of all receipts of a stage. The order of the receipts has no effect."""
    if any(map(rejected_verdict, verdicts)):
        return "FAIL"
    if all(value in (None, "NOT_REQUIRED") for value in verdicts):
        return "NOT_REQUIRED" if "NOT_REQUIRED" in verdicts else None
    return "PASS" if all(value in ("PASS", "NOT_REQUIRED") for value in verdicts) else "OPEN"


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
    if any(rejected_verdict(value) for value in findings):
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


def result_waits(job):
    """Return True for a request with a computed result that waits for a decision of the owner.

    The status is `CONFLICT` when two receipts disagree and `INTERRUPTED` in the other cases, `technical_status` is
    `VERIFIED`, and `gap` states what is open. An earlier version stored one other status word for the same state.
    """
    return bool(job.get("technical_status") == "VERIFIED" and "result" in job
                and job.get("status") in {"CONFLICT", "INTERRUPTED", OLD_WAITING_STATUS})


def keep_waiting(job, snapshot, output, checks, gap, *, status="INTERRUPTED", **fields):
    """Keep a computed result in the job. The launcher publishes nothing and records no stage result."""
    job.update(status=status, technical_status="VERIFIED", result=output, checks=checks, output_digest=digest(output),
               gap=gap, **contract_limits(snapshot["contract"]), **fields)
    if job.get("started"):
        job.update(completed=time.time(), elapsed_s=time.time() - job["started"])
    job.pop("next_stage", None)


def contract_limits(contract):
    """The limits that a procedure states. An absent statement stays empty, and the record names it."""
    return dict(limits=contract.get("limits"),
                **({} if contract.get("limits") else dict(limits_missing="the procedure states no limits of its result")))


def _receipt_outcome(job):
    """Return the operation outcome without request and transport metadata."""
    status = "VERIFIED" if result_waits(job) else job.get("status")
    if job.get("status") == "FAILED":
        return {
            "status": "FAILED",
            "stable_failure": True,
            "failure_cause": job.get("gap"),
            "engineering_verdict": job.get("engineering_verdict"),
            "conditions": job.get("request", {}).get("conditions", {}),
        }

    return {
        "status": status,
        "result": job.get("result"),
        "engineering_verdict": job.get("engineering_verdict"),
        "conditions": job.get("request", {}).get("conditions", {}),
    }


def _receipt_comparison_digest(job):
    """Hash stable request and outcome identity, excluding mutable journal metadata."""
    return digest([job.get("request_id"), job.get("fingerprint"), job.get("execution_key"),
                   _receipt_outcome(job)])


def _different_paths(left, right, prefix=""):
    if type(left) is dict and type(right) is dict:
        paths = []
        for key in sorted(set(left) | set(right)):
            path = f"{prefix}.{key}" if prefix else str(key)
            if key not in left or key not in right:
                paths.append(path)
            else:
                paths.extend(_different_paths(left[key], right[key], path))
        return paths
    if type(left) is list and type(right) is list:
        paths = []
        for index in range(max(len(left), len(right))):
            path = f"{prefix}[{index}]"
            if index >= len(left) or index >= len(right):
                paths.append(path)
            else:
                paths.extend(_different_paths(left[index], right[index], path))
        return paths
    return [] if type(left) is type(right) and left == right else [prefix or "result"]


def compare_reuse_candidates(store, state, job, *, current_candidate=None):
    """Compare all eligible original receipts for this exact execution scope."""
    scope = job_recall_scope(job)
    eligible, excluded = [], []
    if not scope["object"] or not all(scope.values()) or not job.get("execution_key"):
        return dict(candidates=[], alternatives=[], excluded=[], differing_fields=[],
                    fingerprint=digest([scope, []]), conflict=False, common_result=None)
    for prior in state["jobs"].values():
        if prior.get("request_id") == job.get("request_id"):
            continue
        if prior.get("reuse"):
            continue
        if prior.get("provisional_dependencies"):
            excluded.append(dict(id=prior.get("request_id"),
                                 reason="receipt depends on a request whose conflict waits for the owner"))
            continue
        if prior.get("execution_key") != job.get("execution_key"):
            continue
        if prior.get("request", {}).get("output_path") != job.get("request", {}).get("output_path"):
            excluded.append(dict(id=prior.get("request_id"), reason="target differs"))
            continue
        try:
            if rejected_result(prior, state):
                excluded.append(dict(id=prior.get("request_id"), reason="recorded engineering verdict rejects result reuse"))
                continue
            check(store, state, prior)
            if prior.get("status") == "VERIFIED" or result_waits(prior):
                verify_result(store, prior)
            elif prior.get("status") != "FAILED" or not prior.get("stable_failure"):
                excluded.append(dict(id=prior.get("request_id"), reason="receipt is not a verified result or stable failure"))
                continue
        except (KeyError, TypeError, OSError, ValueError) as error:
            excluded.append(dict(id=prior.get("request_id"), reason=str(error)))
            continue
        eligible.append(prior)

    rows = sorted((dict(id=prior["request_id"], digest=_receipt_comparison_digest(prior),
                        outcome=_receipt_outcome(prior), receipt=prior) for prior in eligible),
                  key=lambda row: (row["id"], row["digest"]))
    persisted = state.get("jobs", {}).get(job.get("request_id"))
    if (current_candidate is None and (job.get("status") == "VERIFIED" or job.get("status") == "FAILED" and job.get("stable_failure")
                                       or result_waits(job))
            and not job.get("reuse") and persisted is not None
            and digest(persisted) == digest(job)):
        current_candidate = job
    if current_candidate is not None:
        require(type(current_candidate) is dict, "current comparison candidate must be a receipt")
        if not any(row["id"] == current_candidate.get("request_id") for row in rows):
            rows.append(dict(id=current_candidate.get("request_id", "current"),
                             digest=_receipt_comparison_digest(current_candidate), outcome=_receipt_outcome(current_candidate),
                             receipt=current_candidate))
        rows.sort(key=lambda row: (row["id"], row["digest"]))
    alternatives = []
    for row in rows:
        outcome_digest = digest(row["outcome"])
        group = next((item for item in alternatives if item["outcome_digest"] == outcome_digest), None)
        if group is None:
            group = dict(outcome_digest=outcome_digest, outcome=row["outcome"], sources=[])
            alternatives.append(group)
        group["sources"].append(dict(id=row["id"], digest=row["digest"]))
    alternatives.sort(key=lambda item: item["outcome_digest"])
    differing = []
    if len(alternatives) > 1:
        baseline = alternatives[0]["outcome"]
        for alternative in alternatives[1:]:
            differing.extend(_different_paths(baseline, alternative["outcome"]))
    fingerprint = digest([scope, sorted((row["id"], row["digest"]) for row in rows)])
    return dict(candidates=[row["receipt"] for row in rows], alternatives=alternatives,
                excluded=sorted(excluded, key=lambda row: (str(row.get("id")), row["reason"])),
                differing_fields=sorted(set(differing)), fingerprint=fingerprint,
                conflict=len(alternatives) > 1,
                common_result=alternatives[0]["outcome"] if len(alternatives) == 1 else None)


# A request with one of these statuses gives no result that a caller can use without a further step.
OPEN_STATUSES = frozenset({"FAILED", "BLOCKED", "UNKNOWN", "HELD", "QUARANTINED", "CONFLICT", "INTERRUPTED"})


def lacks_result(value):
    """True for a reply without a usable result. A computed result that a level holds is a result with an open point."""
    return value.get("status") in OPEN_STATUSES and not (
        value.get("status") == "INTERRUPTED" and value.get("technical_status") == "VERIFIED")
# The status word of an earlier version. A new record never holds it, and no reply shows it.
OLD_WAITING_STATUS = "PROVISIONAL"
GOAL_PREFERENCES = {*LEVELS, "inherit"}


def record_conflict(store, comparison, *, job, field=None, units=None,
                    affected_outputs=(), goal=None, state=None):
    """Append one observed comparison to the private journal, keyed by its fingerprint."""
    require(type(comparison) is dict and comparison.get("conflict") is True,
            "expected a conflicting receipt comparison")
    fingerprint = text(comparison["fingerprint"])
    require(type(job) is dict, "expected the current job")
    key = digest([store.key, store.session, job.get("request_id"), fingerprint])
    event_id = "conflict-" + key[:24]
    context = job.get("conditions") if isinstance(job.get("conditions"), dict) else {}
    if not context and isinstance(job.get("request"), dict):
        candidate = job["request"].get("conditions")
        context = candidate if isinstance(candidate, dict) else {}
    sources = [source for alternative in comparison.get("alternatives", [])
               for source in alternative.get("sources", [])]
    event = dict(id=event_id, fingerprint=fingerprint, project=store.key,
                 actor=store.actor, session=store.session, request_id=job.get("request_id"),
                 operation=job.get("operation"), stage=(job.get("stage_ref") or {}).get("stage_id"),
                 object=context.get("object"), purpose=context.get("purpose"),
                 input_revision=context.get("input_revision"), field=field, units=units,
                 alternatives=comparison.get("alternatives", []),
                 differing_fields=comparison.get("differing_fields", []), sources=sources,
                 affected_outputs=list(affected_outputs), goal=goal, time=time.time())
    if state is not None:
        prior = state["conflict_events"].get(event_id)
        if prior:
            require(prior["fingerprint"] == fingerprint, "conflict ID collision")
            return prior
        state["conflict_events"][event_id] = event
        return event
    with store.transaction() as current:
        prior = current["conflict_events"].get(event_id)
        if prior:
            require(prior["fingerprint"] == fingerprint, "conflict ID collision")
            return prior
        current["conflict_events"][event_id] = event
        return event


def decision_preference(store, state, *, request_id=None, object_id=None,
                        stage_id=None, field=None, goal_id=None):
    """Resolve exact typed scopes, with the most specific preference first."""
    requested = dict(request_id=request_id, object_id=object_id, stage_id=stage_id,
                     field=field, goal_id=goal_id)
    matches = []
    for key, row in state.get("decision_preferences", {}).items():
        scope = row["scope"]
        if row.get("session") not in (None, store.session):
            continue
        if row["preference"] != "inherit" and all(requested.get(name) == value for name, value in scope.items()):
            matches.append((len(scope), row.get("session") is not None, key, row))
    if not matches:
        return None
    specificity = max((item[0], item[1]) for item in matches)
    scoped = [row for size, session_specific, _, row in matches
              if (size, session_specific) == specificity]
    most_restrictive = min(LEVELS[row["preference"]] for row in scoped)
    selected = [row for row in scoped if LEVELS[row["preference"]] == most_restrictive]
    if most_restrictive == LEVELS["through_stage"]:
        endpoints = {row.get("endpoint_stage_id", row.get("stage_id")) for row in selected}
        if len(endpoints) > 1:
            return dict(selected[0], preference="ask", reason="conflicting through_stage endpoints")
    return min(selected, key=lambda row: (row.get("endpoint_stage_id") or row.get("stage_id") or "",
                                          row.get("event_id") or ""))


def endpoint_notices(record):
    """One text for each level `through_stage` of a record that names no endpoint stage."""
    goal = record.get("goal") if isinstance(record.get("goal"), dict) else record
    rows = [(f"the goal {goal['goal_id']}", goal)] if goal.get("goal_id") else [(f"the record {record.get('event_id')}", record)]
    rows += [(f"the exception {number} of the goal {goal.get('goal_id')}", row)
             for number, row in enumerate(goal.get("exceptions") or [], 1)]
    return [f"{name} names no endpoint_stage_id. The level through_stage ends at the stage of each request."
            for name, row in rows
            if "through_stage" in (row.get("preference"), row.get("continuation_limit"))
            and not (row.get("endpoint_stage_id") or row.get("stage_id"))]


def validate_goal(goal):
    """Validate the executable goal record consumed by continuation workers."""
    require(type(goal) is dict, "expected a goal record")
    for name in ("goal_id", "project", "completion_criterion", "owner_instruction_ref"):
        text(goal[name])
    for name in ("targets", "completion_checks", "permitted_operations", "request_refs", "exceptions"):
        require(type(goal[name]) is list, f"goal {name} must be a list")
    require(type(goal.get("decision_choices", [])) is list, "goal decision_choices must be a list")
    require(type(goal["route_revision"]) in (str, int)
            and type(goal["artifact_revision"]) in (str, int), "goal revisions are required")
    require(goal.get("preference", "inherit") in GOAL_PREFERENCES, "invalid goal preference")
    require(all(type(row) is dict and row.get("preference") in GOAL_PREFERENCES
                and set(row) <= {"object_id", "stage_id", "endpoint_stage_id", "field", "request_id", "preference"}
                and any(key != "preference" for key in row)
                for row in goal["exceptions"]), "invalid goal exception")
    require(all(row.get("endpoint_stage_id") is None or type(row["endpoint_stage_id"]) is str
                for row in [goal, *goal["exceptions"]]), "endpoint_stage_id must be text")
    require(all(type(row) is dict and row.get("id") for row in goal["targets"]),
            "goal targets require IDs")
    require(all(type(row) is dict and row.get("id") for row in goal["completion_checks"]),
            "goal checks require IDs")
    require(all(row.get("kind", "delivery") in ("delivery", "effect")
                and (row.get("kind") != "effect" or
                     ("expected" in row and row.get("request_id") and row.get("check_id")))
                for row in goal["completion_checks"]),
            "effect checks require an exact request, field and typed expected value")
    require(all(set(row) <= {"id", "request_id", "check_id", "expected", "kind"}
                for row in goal["completion_checks"]), "goal check has unsupported fields")
    require(all("expected" not in row or type(row["expected"]) in (str, int, float, bool, list, dict)
                and (type(row["expected"]) is not float or math.isfinite(row["expected"]))
                for row in goal["completion_checks"]),
            "goal expected value must be a typed JSON value")
    require(all(type(row) is dict and row.get("request_id") and row.get("path")
                for row in goal["request_refs"]), "goal requests require exact request IDs and references")
    request_refs = {}
    for row in goal["request_refs"]:
        text(row["request_id"], strict=True)
        path = text(row["path"], strict=True)
        relative = Path(path)
        require(relative.parts and not relative.is_absolute() and ".." not in relative.parts
                and "\\" not in path and not re.match(r"^[A-Za-z]:", path),
                "goal request requires a project-relative path")
        prior = request_refs.get(row["request_id"])
        require(prior is None or prior == row,
                "duplicate goal request references disagree")
        request_refs[row["request_id"]] = row
    require(len(request_refs) == len(goal["request_refs"]), "duplicate goal request reference")
    for row in goal["request_refs"]:
        require(type(row.get("operation")) is str and row["operation"],
                "goal request requires an exact operation")
        require(type(row.get("input_digest")) is str and re.fullmatch(r"[a-f0-9]{64}", row["input_digest"]),
                "goal request requires an exact input digest")
        require(type(row.get("request_digest")) is str and re.fullmatch(r"[a-f0-9]{64}", row["request_digest"]),
                "goal request requires an exact full request digest")
        require(row["operation"] in goal["permitted_operations"],
                "goal request operation is not permitted")
        require(row.get("stage_id") is None or type(row["stage_id"]) is str,
                "goal request stage ID must be text")
    request_ids = {row["request_id"] for row in goal["request_refs"]}
    for check in goal["completion_checks"]:
        if check.get("kind") == "effect":
            require(text(check["request_id"], strict=True) in request_ids, "effect request outside the goal")
            text(check["check_id"], strict=True)
            encode(check["expected"])
    choice_ids = set()
    chosen_request_ids = set()
    for choice in goal.get("decision_choices", []):
        require(type(choice) is dict and set(choice) <= {
            "id", "request_ids", "field", "value", "evidence", "preserve_artifact"
        }, "invalid goal decision choice")
        ident = text(choice.get("id"), strict=True)
        require(ident not in choice_ids, "duplicate goal decision choice ID")
        choice_ids.add(ident)
        ids = choice.get("request_ids")
        require(type(ids) is list and len(ids) >= 2 and len(ids) == len(set(ids))
                and set(ids) <= request_ids, "goal choice requires exact alternative request IDs")
        require(not (chosen_request_ids & set(ids)), "goal decision choice sets cannot overlap")
        chosen_request_ids.update(ids)
        text(choice.get("field"))
        require(type(choice.get("evidence", [])) is list,
                "goal choice evidence must be a list of source pins")
        for pin in choice["evidence"]:
            require(type(pin) is dict and pin.get("kind") in {"project", "skill", "knowledge"},
                    "goal choice source pin requires project, skill or knowledge kind")
            if pin["kind"] == "project":
                require(type(pin.get("path")) is str and type(pin.get("sha256")) is str
                        and re.fullmatch(r"[a-f0-9]{64}", pin["sha256"])
                        and type(pin.get("field")) is str and "value" in pin,
                        "project choice pin requires path, digest, field and value")
                require(encode(pin["value"]) == encode(choice["value"]),
                        "project choice pin must establish the exact criterion value")
            elif pin["kind"] == "skill":
                require(type(pin.get("id")) is str and type(pin.get("revision")) is str,
                        "skill choice pin requires skill ID and content revision")
            else:
                require(type(pin.get("kb")) is str and type(pin.get("id")) is str
                        and type(pin.get("revision")) is int and pin["revision"] > 0
                        and type(pin.get("obligation")) is str and pin["obligation"],
                        "knowledge choice pin requires alias, provision ID, revision and obligation")
        preserve = choice.get("preserve_artifact")
        if preserve is not None:
            require(type(preserve) is dict and type(preserve.get("path")) is str
                    and type(preserve.get("sha256")) is str
                    and re.fullmatch(r"[a-f0-9]{64}", preserve["sha256"]),
                    "artifact preservation requires a path and SHA-256")
    return goal


def _input_path(value, path):
    current = value
    for part in text(path, strict=True).split("."):
        require(type(current) is dict and part in current, "choice input field is unavailable")
        current = current[part]
    return current


def _choice_source_valid(store, state, pin, jobs, refs):
    if pin["kind"] == "project":
        try:
            path = project_file(store, pin["path"])
            raw = path.read_bytes()
            require(digest(raw) == pin["sha256"], "owner-pinned project choice source changed")
            record = project_record(store, pin["path"])
            return encode(_input_path(record, pin["field"])) == encode(pin["value"])
        except (KeyError, OSError, TypeError, ValueError):
            return False
    if pin["kind"] == "skill":
        for job, ref in zip(jobs, refs):
            if job and type(job_route(state, job).get("skill_digests")) is dict:
                if job_route(state, job)["skill_digests"].get(pin["id"]) == pin["revision"]:
                    return True
                continue
            revision = state.get("active", {}).get(ref.get("operation"))
            if not revision:
                continue
            try:
                _, snapshot = registry.snapshot_for(state, ref["operation"], revision)
                routed = route(snapshot["contract"]["role"], "local-retrieval", store=store, state=state)
                if routed.get("skill_digests", {}).get(pin["id"]) == pin["revision"]:
                    return True
            except (KeyError, OSError, TypeError, ValueError):
                continue
        return False
    for job in jobs:
        if not job:
            continue
        for row in job.get("evidence", {}).get("required_evidence", ()):
            if row.get("status") != "PASS":
                continue
            for provision in row.get("provisions", ()):
                source = provision.get("pin", {})
                if (row.get("id") == pin["obligation"] and source.get("kb") == pin["kb"]
                        and source.get("id") == pin["id"]
                        and source.get("revision") == pin["revision"]):
                    return True
    return False


def _goal_choice_selection(store, goal, refs, jobs, state):
    """Resolve scoped goal choices only from pinned sources and exact request inputs."""
    selected, decisions, blocked = set(), [], []
    refs_by_id = {row["request_id"]: row for row in refs}
    for choice in goal.get("decision_choices", []):
        selected.update(choice["request_ids"])
        candidates = [refs_by_id[ident] for ident in choice["request_ids"]]
        candidate_jobs = [jobs.get(row["request_id"]) for row in candidates]
        if not choice.get("evidence"):
            blocked.append(dict(choice_id=choice["id"],
                                reason="interpretive choice lacks a recorded criterion and evidence or authority"))
            continue
        invalid = next((pin for pin in choice["evidence"]
                        if not _choice_source_valid(store, state, pin, candidate_jobs, candidates)), None)
        if invalid:
            locator = invalid.get("path", invalid.get("id", invalid.get("kb", "unknown")))
            blocked.append(dict(choice_id=choice["id"],
                                reason=f"choice evidence unavailable or changed: {invalid['kind']}:{locator}"))
            continue
        matching = []
        for ref, job in zip(candidates, candidate_jobs):
            request = job.get("request") if job else None
            if request is None:
                try:
                    source = json.loads(project_file(store, ref["path"]).read_text(encoding="utf-8"))
                    request = {key: value for key, value in source.items() if key != "operation"}
                    if (source.get("request_id") != ref["request_id"]
                            or source.get("operation") != ref["operation"]
                            or digest(request) != ref["request_digest"]
                            or digest(source.get("input")) != ref["input_digest"]):
                        continue
                except (KeyError, OSError, TypeError, ValueError):
                    continue
            if job and job.get("status") in {"FAILED", "CONFLICT", "QUARANTINED"}:
                continue
            try:
                if encode(_input_path(request["input"], choice["field"])) == encode(choice["value"]):
                    matching.append(ref["request_id"])
            except (KeyError, TypeError, ValueError):
                continue
        preserve = choice.get("preserve_artifact")
        if preserve:
            try:
                current = digest(project_file(store, preserve["path"]).read_bytes())
                if current != preserve["sha256"]:
                    blocked.append(dict(choice_id=choice["id"], reason="preserved artifact digest changed"))
                    continue
                matching = [ident for ident in matching
                            if jobs.get(ident) and jobs[ident].get("output_digest") == current]
            except (OSError, ValueError):
                blocked.append(dict(choice_id=choice["id"], reason="preserved artifact unavailable"))
                continue
        if len(matching) != 1:
            blocked.append(dict(choice_id=choice["id"], reason=(
                "choice does not identify exactly one eligible request")))
            continue
        winner = matching[0]
        selected.discard(winner)
        decisions.append(dict(id=choice["id"], selected_request_id=winner,
                              field=choice["field"], value=choice["value"],
                              evidence=choice["evidence"], preserve_artifact=preserve))
    return selected, decisions, blocked


def update_goal(store, state, goal, current, *, producer, event_id=None):
    from . import goal_events

    require(current is None or goal_events.owned(store, current), "goal belongs to a different owner or session")
    status = "STOPPED" if current and current["status"] == "STOPPED" else "ACTIVE"
    row = dict(goal, actor=store.actor, session=store.session,
               origin_session=current.get("origin_session", current.get("session")) if current else store.session,
               revision=1 if current is None else current["revision"] + 1,
               digest=digest(goal), status=status, dimensions=goal_events.projection(goal.get("dimensions")))
    if status == "STOPPED":
        row.update(preference="stop", stopped_revision=current["stopped_revision"])
    if event_id is not None:
        row["owner_decision_event"] = event_id
    goal_events.record(store, state, row, current, "created" if current is None else "revised",
                       producer=producer, reason="the owner recorded the goal", event_id=event_id,
                       receiver=store.session)
    return row


def record_goal(store, goal):
    """Store a validated current-goal assignment without modifying route authority."""
    require(not (isinstance(goal, dict) and "advisory_ref" in goal),
            "an advisory link requires the confirmed owner goal decision")
    goal = validate_goal(goal)
    require(goal["project"] == store.key, "goal belongs to a different project")
    key = text(goal["goal_id"], strict=True)
    with store.transaction() as state:
        row = update_goal(store, state, goal, state["decision_goals"].get(key), producer="goal-record")
    notices = endpoint_notices(goal)
    return dict(row, notices=notices) if notices else row


def apply_hook_goal_stops(store, selected, event):
    """Honor only an exact goal identifier on the current human prompt path."""
    from . import goal_events

    if any(event.get(name) is True for name in ("replay", "inspection", "simulation")):
        return selected
    targets = []
    if selected["intent"] == "stop" and selected.get("subject"):
        targets.extend(selected.get("subjects") or [selected["subject"]])
    for restriction in selected["constraints"]:
        match = stop_request(restriction)
        if match:
            targets.append(match["target"].strip())
    if not targets:
        return selected
    prompt = event.get("prompt", "")
    # A bare stop can acquire a display subject from task context. Only an
    # explicit goal stop in the current prompt can change the goal journal.
    references = set()
    for clause in active_clauses(prompt)[2]:
        delimited = INACTIVE_TEXT.sub(lambda part: _mask_instruction(part, delimiters=True), clause)
        for part in stop_parts(delimited, clause):
            active = INACTIVE_TEXT.sub(_mask_instruction, part).rstrip()
            if not (match := stop_request(active)):
                continue
            continuation = STOP_THEN.search(match["target"])
            end = match.start("target") + continuation.start() if continuation else len(part)
            target = active[match.start("target"):end].strip(" .!?")
            if target not in targets:
                continue
            reference = re.fullmatch(r"(?:goal|objectif)\s+(.+)", target, flags=re.I)
            if reference is None:
                continue
            key = reference[1]
            if "\ufff0" in key:
                literal = re.fullmatch(r"(?:goal|objectif)\s+`([^`]+)`",
                                       part[match.start("target"):end].strip(), flags=re.I)
                key = literal[1] if literal else ""
            if key.isprintable() and key.strip():
                references.add(key)
    if not references:
        return selected
    stopped, unavailable = [], []
    with store.transaction() as state:
        require(resolve(store, state)["harness"], "harness off")
        require(components.effective(store, state, "hook", components.HOOK), "prompt router is disabled")
        for key in sorted(references):
            goal = state["decision_goals"].get(key)
            if goal is None or not goal_events.owned(store, goal):
                unavailable.append(key)
                continue
            row = goal_events.stop(store, state, key, producer="prompt-router")
            stopped.append(dict(goal_id=key, revision=row["revision"]))
    return dict(selected, stopped_goals=stopped, unavailable_goal_stops=unavailable)


def observe_goal_result(store, state, current, record, event_id):
    """Project a verified operation change onto one goal without starting follow-up work."""
    from . import goal_events

    observation = record["observation"]
    expected = {"failure": "FAILED", "evidence": "VERIFIED", "verified_correction": "VERIFIED"}
    require(observation in expected, "unknown goal observation")
    ident = text(record["request_id"], strict=True)
    job = state["jobs"].get(ident)
    require(job and own_job(store, job) and job.get("status") == expected[observation]
            and job.get("revision") is not None and record.get("receipt_digest") == digest(job)
            and any(goal_request_pin_matches(ref, job) for ref in current["request_refs"]),
            "goal observation requires an exact observed operation receipt")
    require(current["status"] in {"ACTIVE", "SUSPENDED"}, "observation cannot reopen this goal")
    dimensions = goal_events.projection(current.get("dimensions"))
    strengths = dict(dimensions["activity"] or {})
    if observation == "failure":
        strengths["investigation"] = 3
    elif observation == "verified_correction":
        strengths["investigation"] = 0
    dimensions["activity"] = strengths
    status = ("SUSPENDED" if observation == "failure" else
              "ACTIVE" if observation == "verified_correction" else current["status"])
    row = dict(current, revision=current["revision"] + 1, status=status, dimensions=dimensions)
    pin = dict(kind="operation", id=ident, revision=job["revision"], digest=digest(job))
    goal_events.record(store, state, row, current, "suspended" if status == "SUSPENDED" else "evidence",
                       producer="operation-receipt", reason=observation.replace("_", " "),
                       event_id=event_id, evidence=[pin], receiver=store.session)


def record_conflict_decision(store, record, *, origin="operator"):
    """Record an owner-scoped conflict choice, preference or rule through the local operator path."""
    require(origin == "operator", "only a direct operator may change conflict decisions")
    require(type(record) is dict, "expected a conflict decision")
    from . import experiments, goal_events

    action = text(record["action"])
    actions = {"select", "limit", "require_decision", "correct", "withdraw",
               "acknowledge", "preference", "rule_approve", "rule_withdraw", "goal",
               "select_option", "outcome", "goal_stop", "goal_resume", "goal_delivery_ack", "goal_observe", "goal_advice_withdraw"}
    require(action in actions | experiments.ACTIONS, "unsupported conflict decision action")
    if action == "limit":
        require(record.get("continuation_limit") in {"draft", "through_stage", "to_goal"},
                "unknown conflict continuation limit")
    key = text(record["event_id"], strict=True)
    fingerprint = digest(record)
    goal_hold = action == "goal" and isinstance(record.get("goal"), dict) and "advisory_ref" in record["goal"]
    advisory = goal_events.advisory_lock(store) if goal_hold or action == "goal_advice_withdraw" else nullcontext()
    with advisory as advice, store.transaction() as state:
        prior = state["decision_events"].get(key)
        if prior:
            require(prior["fingerprint"] == fingerprint and prior["actor"] == store.actor
                    and prior["session"] == store.session, "stale or conflicting decision event")
            return experiments.replay(store, state, prior) if action in experiments.ACTIONS else prior
        if action in experiments.ACTIONS:
            result = experiments.record(store, state, record)
            event = dict(record=record, fingerprint=fingerprint, actor=store.actor, project=store.key,
                         session=store.session, authority="owner-private journal", experiment=result,
                         sequence=len(state["decision_events"]) + 1, time=time.time())
            state["decision_events"][key] = event
            return event
        conflict = state["conflict_events"].get(record.get("conflict_id")) if record.get("conflict_id") else None
        if action in {"select", "limit", "require_decision", "correct", "withdraw", "acknowledge"}:
            require(not (set(record) & {"project", "route_id", "route_revision", "artifact_revision",
                                        "stage_id", "stage_ref", "disposition", "authorization_event_id",
                                        "effects", "write"}),
                    "conflict decision cannot supply stage authority")
            require(conflict is not None, "conflict record unavailable")
            require(conflict.get("session") == store.session,
                    "conflict belongs to a different operator session")
            require(record.get("comparison_fingerprint") == conflict["fingerprint"],
                    "conflict comparison changed")
            prior_id = record.get("previous_decision_id")
            active = [event for event in state["decision_events"].values()
                      if event["record"].get("conflict_id") == conflict["id"]
                      and event["record"].get("action") not in {"acknowledge", "withdraw"}]
            current_id = max(active, key=lambda event: event["sequence"])["record"]["event_id"] if active else None
            require(prior_id == current_id, "prior decision revision changed")
            if action in {"select", "correct", "limit"} and record.get("selection") is not None:
                selection = record.get("selection")
                require(any(selection in {row["outcome_digest"], row["outcome_digest"][:24]}
                            or selection in {source["id"] for source in row.get("sources", [])}
                            for row in conflict["alternatives"]), "choice is not an eligible alternative")
        require(not (set(record) & {"project", "route_id", "route_revision", "artifact_revision",
                                    "stage_id", "stage_ref", "disposition", "authorization_event_id",
                                    "effects", "write"}),
                "conflict decision cannot supply stage authority")
        if action == "preference":
            require(record.get("preference") in GOAL_PREFERENCES, "invalid decision preference")
            scope = record.get("scope")
            allowed = {"request_id", "object_id", "stage_id", "field", "goal_id"}
            require(type(scope) is dict and scope and all(k in allowed and type(v) in (str, int)
                    for k, v in scope.items()), "invalid preference scope")
            row = dict(scope=scope, preference=record["preference"], actor=store.actor,
                       session=store.session, event_id=key, revision=len(state["decision_preferences"]) + 1,
                       endpoint_stage_id=record.get("endpoint_stage_id", record.get("stage_id")))
            # A preference belongs to its actor and session. An earlier version used one key for all sessions.
            old = state["decision_preferences"].get(digest(scope))
            if old and (old.get("actor"), old.get("session")) == (store.actor, store.session):
                del state["decision_preferences"][digest(scope)]
            state["decision_preferences"][digest([store.actor, store.session, scope])] = row
        if action == "goal_advice_withdraw":
            goal_events.withdraw_advice(store, state, advice, record.get("advisory_ref"))
        if action == "goal":
            goal = validate_goal(record["goal"])
            require(goal["project"] == store.key, "goal belongs to a different project")
            require(goal.get("owner_instruction_ref") == record.get("owner_instruction_ref"),
                    "goal owner instruction reference differs")
            if goal_hold:
                goal_events.check_advisory(store, state, advice, goal)
            current = state["decision_goals"].get(goal["goal_id"])
            if record.get("previous_goal_revision") is None:
                require(current is None, "goal already exists; provide its current revision")
            else:
                require(current is not None and current["revision"] == record["previous_goal_revision"],
                        "goal revision changed")
            update_goal(store, state, goal, current, producer="owner-decision", event_id=key)
        if action in {"goal_stop", "goal_resume", "goal_delivery_ack", "goal_observe"}:
            from . import goal_events

            require(resolve(store, state)["harness"], "harness off")
            if action == "goal_delivery_ack":
                goal_events.acknowledge(store, state, record["delivery_id"], record["transition_id"])
            else:
                goal_id = text(record["goal_id"], strict=True)
                current = state["decision_goals"].get(goal_id)
                require(current is not None, "current owned goal unavailable")
                if action == "goal_stop":
                    goal_events.stop(store, state, goal_id, producer="owner-decision", event_id=key)
                elif action == "goal_resume":
                    require("previous_session" in record
                            and goal_events.owned(store, current, session=record["previous_session"])
                            and current["revision"] == record.get("previous_goal_revision")
                            and current["digest"] == record.get("goal_digest"),
                            "goal resumption scope or revision changed")
                    require(current["status"] in {"ACTIVE", "SUSPENDED", "STOPPED"}, "goal cannot resume")
                    row = dict(current, session=store.session, revision=current["revision"] + 1, status="ACTIVE",
                               preference="inherit" if current.get("preference") == "stop" else current.get("preference", "inherit"),
                               owner_decision_event=key)
                    # Preserve the original session. Any old job still requires its own normal authorization.
                    row.setdefault("origin_session", current.get("session"))
                    goal_events.record(store, state, row, current, "resumed", producer="owner-decision",
                                       reason="the owner authorized continuation of this goal revision",
                                       event_id=key, receiver=store.session)
                else:
                    require(goal_events.owned(store, current) and current["revision"] == record.get("previous_goal_revision"),
                            "goal observation scope or revision changed")
                    observe_goal_result(store, state, current, record, key)
        if action in {"rule_approve", "rule_withdraw"}:
            rule = record.get("rule")
            require(type(rule) is dict and rule.get("project") == store.key,
                    "project decision rule must name this project")
            for name in ("domain", "operation", "field", "purpose", "rationale", "owner"):
                text(rule[name])
            require(type(rule.get("conditions")) is dict and type(rule.get("exclusions")) is list
                    and type(rule.get("source_priority")) is list
                    and rule.get("continuation_limit") in {"draft", "through_stage", "to_goal"}
                    and type(rule.get("revision")) is int
                    and rule["revision"] > 0 and type(rule.get("expiry")) in (int, float)
                    and rule["expiry"] > 0,
                    "incomplete project decision rule")
            rule_key = text(record.get("rule_id") or digest({name: rule.get(name) for name in
                ("project", "domain", "operation", "field", "purpose", "conditions", "exclusions",
                 "source_priority", "continuation_limit", "owner", "rationale")}))
            revisions = state["decision_rules"].setdefault(rule_key, [])
            if action == "rule_approve":
                previous = max((item["revision"] for item in revisions), default=0)
                require(rule["revision"] > previous, "project rule revision is stale")
                for older in revisions:
                    older["active"] = False
                revisions.append(dict(rule=rule, active=True, actor=store.actor, session=store.session,
                                      event_id=key, revision=rule["revision"], fingerprint=fingerprint))
            else:
                target_revision = record.get("target_rule_revision")
                current = next((item for item in reversed(revisions)
                                if item["revision"] == target_revision and item["active"]), None)
                require(current is not None and current["session"] == store.session
                        and digest(current["rule"]) == digest(rule),
                        "active project rule revision unavailable in this session")
                current["active"] = False
                revisions.append(dict(rule=current["rule"], active=False, actor=store.actor,
                                      session=store.session, event_id=key,
                                      revision=target_revision, fingerprint=fingerprint,
                                      withdrawal_of=current["event_id"]))
        extra = {"notices": notices} if (notices := endpoint_notices(record)) else {}
        if action in {"select_option", "outcome"}:
            from .decisions import choice_states, compare_outcome, record_choice

            choices = {(row["object"], row["question_id"]): row
                       for row in choice_states(state["decision_events"], store.actor)}
            if action == "select_option":
                extra["result"] = record_choice(record)
                # The rules that can apply now. A later rule changes no recorded choice.
                extra["policy"] = option_policy(store, state, record["question"])
                active = choices.get((extra["result"].get("object"), extra["result"]["question_id"]))
                require(record.get("previous_decision_id") == (active["event_id"] if active else None),
                        "prior decision revision changed")
            else:
                require(any(row["event_id"] == record.get("decision_event_id") for row in choices.values()),
                        "the outcome names no current option decision")
                choice = state["decision_events"][record["decision_event_id"]]["record"]
                extra["result"] = compare_outcome(choice.get("expected_outcome"), record)
        event = dict(record=record, fingerprint=fingerprint, actor=store.actor, **extra,
                     session=store.session, authority="owner-private journal",
                     sequence=len(state["decision_events"]) + 1, time=time.time())
        state["decision_events"][key] = event
        return event


def option_policy(store, state, question):
    """The active owner rules that can apply to a question now, with the values that the question does not give."""
    from .policy import rule_applicability

    conditions = question.get("conditions") if isinstance(question.get("conditions"), dict) else {}
    context = {**conditions, **({"object": question["object"]} if question.get("object") is not None else {})}
    given = dict(project=store.key, domain=question.get("domain"), operation=question.get("operation"),
                 purpose=question.get("purpose"))
    return [dict(id=rule_id, revision=row["revision"], event_id=row.get("event_id"), field=row["rule"]["field"],
                 rationale=row["rule"]["rationale"], owner=row["rule"]["owner"], not_given=missing)
            for rule_id, revisions in state["decision_rules"].items() for row in revisions
            if row.get("active") and row.get("actor") == store.actor
            and (missing := rule_applicability(row["rule"], given, context, now=time.time())) is not None]


def reuse_candidate(store, state, job):
    """Compatibility wrapper returning one eligible original receipt."""
    comparison = compare_reuse_candidates(store, state, job)
    if comparison["conflict"]:
        return None
    # Preserve the prior newest-first choice when equal outcomes share sources.
    if not comparison["candidates"]:
        return None
    eligible_ids = {prior["request_id"] for prior in comparison["candidates"]
                    if prior.get("request_id") != job.get("request_id") and ordinary_reuse_receipt(prior)}
    return next((prior for prior in reversed(list(state["jobs"].values()))
                 if prior.get("request_id") in eligible_ids), None)


def conflict_projection(store, state, job, comparison=None, *, write=False):
    """Return the durable conflict and current owner choice without changing job status."""
    comparison = comparison or compare_reuse_candidates(store, state, job)
    if not comparison.get("conflict"):
        return None
    assigned_goals = [goal for goal in state.get("decision_goals", {}).values()
                      if goal.get("status") == "ACTIVE" and goal.get("session") == store.session
                      and any(ref.get("request_id") == job.get("request_id")
                              for ref in goal.get("request_refs", []))]
    goal_id = assigned_goals[0]["goal_id"] if len(assigned_goals) == 1 else None
    own_stage = (job.get("stage_ref") or {}).get("stage_id")
    if write:
        conflict = record_conflict(store, comparison, job=job, goal=goal_id, state=state)
    else:
        key = digest([store.key, store.session, job.get("request_id"), comparison["fingerprint"]])
        conflict_id = "conflict-" + key[:24]
        conflict = state.get("conflict_events", {}).get(conflict_id)
        if conflict is None:
            conflict = dict(id=conflict_id, fingerprint=comparison["fingerprint"],
                            goal=goal_id, field=None)
    history = sorted((event for event in state.get("decision_events", {}).values()
                      if event.get("record", {}).get("conflict_id") == conflict["id"]
                      and event.get("record", {}).get("action") != "acknowledge"),
                     key=lambda event: event["sequence"])
    selected = history[-1] if history and history[-1].get("record", {}).get("action") != "withdraw" else None
    selected_record = selected.get("record", {}) if selected else {}
    selection = selected_record.get("selection")
    choice = next((alternative for alternative in comparison["alternatives"]
                   if selection in {alternative["outcome_digest"], alternative["outcome_digest"][:24]}
                   or selection in {source["id"] for source in alternative["sources"]}), None)
    owner_choice = bool(selected and selected_record.get("action") in {"select", "correct"} and choice)
    endpoint_candidates = []
    preference = decision_preference(
        store, state, request_id=job.get("request_id"),
        object_id=job_recall_scope(job).get("object"),
        stage_id=(job.get("stage_ref") or {}).get("stage_id"),
        field=(conflict.get("field") or (comparison.get("differing_fields") or [None])[0]),
        goal_id=conflict.get("goal"),
    )
    reserved_fields, stopped_fields, field_limits = [], [], []
    goal_ids = sorted({goal["goal_id"] for goal in assigned_goals} | ({conflict["goal"]} if conflict.get("goal") else set()))

    def goal_permissions(field):
        """The permission of each goal that names the request. A level that no record states adds no limit."""
        return [decision_goal_eligibility(
            store, state, name, request_id=job.get("request_id"), object_id=job_recall_scope(job).get("object"),
            stage_id=own_stage, field=field, owner_decision=owner_choice) for name in goal_ids]

    def goal_limit(permission):
        stated = permission.get("eligible") and permission["level_set_by"]["by"] != "default"
        return permission["preference"] if stated and permission["preference"] != "ask" else None

    for changed_field in comparison.get("differing_fields", []):
        field_preference = decision_preference(
            store, state, request_id=job.get("request_id"),
            object_id=job_recall_scope(job).get("object"),
            stage_id=(job.get("stage_ref") or {}).get("stage_id"),
            field=changed_field, goal_id=conflict.get("goal"))
        if field_preference and field_preference.get("preference") == "ask" and not owner_choice:
            reserved_fields.append(changed_field)
        elif field_preference and field_preference.get("preference") == "stop":
            stopped_fields.append(changed_field)
        elif field_preference and field_preference.get("preference") in {"draft", "through_stage", "to_goal"}:
            field_limits.append(field_preference["preference"])
            if field_preference["preference"] == "through_stage":
                endpoint_candidates.append(field_preference.get("endpoint_stage_id"))
        for permission in goal_permissions(changed_field):
            if permission.get("level") == "stop":
                stopped_fields.append(changed_field)
            elif not permission.get("eligible") and not owner_choice:
                reserved_fields.append(changed_field)
            elif limit := goal_limit(permission):
                field_limits.append(limit)
                if limit == "through_stage":
                    endpoint_candidates.append(permission.get("endpoint_stage_id"))
    permissions = goal_permissions(conflict.get("field") or (comparison.get("differing_fields") or [None])[0])
    refused = min((row for row in permissions if not row.get("eligible")),
                  key=lambda row: LEVELS.get(row.get("level"), 1), default=None)
    limited = min((row for row in permissions if row.get("eligible") and row.get("exception")),
                  key=lambda row: LEVELS[row["preference"]], default=None)
    if refused:
        preference = dict(preference or {}, preference="stop" if refused.get("level") == "stop" else "ask",
                          reason=refused["reason"], goal_id=refused["goal_id"])
    elif limited:
        preference = dict(preference or {}, preference=limited["preference"], exception=limited["exception"])
    elif permissions and not preference:
        preference = dict(preference="to_goal", goal_id=permissions[0]["goal_id"],
                          goal_revision=permissions[0]["goal_revision"])
    endpoint_candidates += [row.get("endpoint_stage_id") for row in permissions if goal_limit(row) == "through_stage"]
    from .policy import resolve_decision_rule
    context = job.get("conditions") or job.get("request", {}).get("conditions", {})
    rule_result = resolve_decision_rule(
        state, project=store.key, domain=text(context["domain"]) if context.get("domain") is not None else None,
        operation=text(job.get("operation", "unknown")),
        field=text(conflict.get("field") or (comparison.get("differing_fields") or ["result"])[0]),
        purpose=text(context["purpose"]) if context.get("purpose") is not None else None, conditions=context,
    )
    rule = rule_result.get("rule")
    rule_choice = None
    explicit_wait = bool(selected and selected_record.get("action") == "require_decision")
    if rule:
        rank = {source_id: index for index, source_id in enumerate(rule.get("source_priority", []))}
        ranked = [(rank[source["id"]], alternative)
                  for alternative in comparison["alternatives"]
                  for source in alternative.get("sources", []) if source.get("id") in rank]
        if ranked:
            rule_choice = min(ranked, key=lambda item: item[0])[1]
            if choice is None and not explicit_wait and not reserved_fields and not stopped_fields \
                    and not (preference and preference.get("preference") in {"stop", "ask"}):
                choice = rule_choice
                selection = choice["outcome_digest"]
    limits = []
    limits.extend(field_limits)
    selected_limit = selected_record.get("continuation_limit")
    if selected_limit is not None:
        limits.append(selected_limit)
        if selected_limit == "through_stage":
            endpoint_candidates.append(selected_record.get("endpoint_stage_id"))
    if preference and preference.get("preference") in {"draft", "through_stage", "to_goal"}:
        limits.append(preference["preference"])
        if preference["preference"] == "through_stage":
            endpoint_candidates.append(preference.get("endpoint_stage_id"))
    elif preference and preference.get("preference") == "ask" and not owner_choice:
        limits.append("ask")
    elif preference and preference.get("preference") == "stop":
        limits.append("stop")
    if rule_choice and rule:
        limits.append(rule.get("continuation_limit"))
    unknown_limit = any(limit not in LEVELS for limit in limits)
    if unknown_limit:
        choice = None
        selection = None
    endpoint = min(limits, key=LEVELS.get) if limits and not unknown_limit else (
        "ask" if unknown_limit else "to_goal")
    # A record without an endpoint ends at the stage of the request.
    named_endpoints = {value for value in (row or own_stage for row in endpoint_candidates) if type(value) is str and value}
    missing_endpoint = endpoint == "through_stage" and len(named_endpoints) > 1
    if explicit_wait or reserved_fields or stopped_fields:
        choice = None
        selection = None
        endpoint = "stop" if stopped_fields else "ask"
    return dict(id=conflict["id"], fingerprint=conflict["fingerprint"],
                alternatives=comparison["alternatives"], differing_fields=comparison["differing_fields"],
                selected=selection, selected_outcome=choice.get("outcome") if choice else None,
                decision_revision=selected["sequence"] if selected else None,
                decision_event_id=selected.get("record", {}).get("event_id") if selected else None,
                preference=preference, rule=rule, rule_reason=rule_result.get("reason"),
                rule_missing=rule_result.get("rule_missing", []),
                rule_choice=rule_choice.get("outcome_digest") if rule_choice else None,
                permitted_endpoint=endpoint,
                decision_required=choice is None or unknown_limit or missing_endpoint,
                endpoint_stage_id=next(iter(named_endpoints)) if endpoint == "through_stage"
                and len(named_endpoints) == 1 and not missing_endpoint else None,
                endpoint_gap=("the records name different endpoint stages: " + ", ".join(sorted(named_endpoints))
                              if missing_endpoint else None),
                goal_ids=goal_ids)


def selected_conflict_receipt(comparison, projection):
    """Return the eligible receipt that exactly matches the current selected outcome."""
    if not projection or projection.get("decision_required"):
        return None
    outcome = projection.get("selected_outcome")
    return next((row for row in comparison.get("candidates", [])
                 if digest(_receipt_outcome(row)) == digest(outcome)), None)


def ordinary_reuse_receipt(job):
    """Return whether the receipt can be consumed without an explicit conflict choice."""
    return job.get("status") == "VERIFIED" or (
        job.get("status") == "FAILED" and bool(job.get("stable_failure")))


def conflict_is_provisional(projection):
    """Return whether the current conflict permits only reversible work."""
    if not projection:
        return False
    endpoint = projection.get("permitted_endpoint")
    return projection.get("decision_required") or endpoint in {"stop", "ask", "draft", "through_stage"}


def decision_goal_eligibility(store, state, goal_id, *, request_id=None, object_id=None, stage_id=None,
                              field=None, owner_decision=False):
    """Return whether the current goal may decide this item without changing journal state."""
    goal = state.get("decision_goals", {}).get(goal_id)
    if not goal or goal.get("status") != "ACTIVE" or goal.get("session") != store.session:
        return dict(eligible=False, reason="current active owner goal is unavailable", goal_id=goal_id)
    names = dict(request_id=request_id, object_id=object_id, stage_id=stage_id, field=field)
    preference = decision_preference(store, state, goal_id=goal_id, **names)
    item, size = None, 0
    for row in goal.get("exceptions", []):
        scope = {key: value for key, value in row.items() if key not in {"preference", "endpoint_stage_id"}}
        if row["preference"] == "inherit" or not scope or any(names.get(key) != value for key, value in scope.items()):
            continue
        order = (-len(scope), LEVELS[row["preference"]], row.get("endpoint_stage_id") or row.get("stage_id") or "")
        if item is None or order < size:
            item, size = row, order
    level, kind, _ = level_record(goal, preference, item)
    source = dict(exception=item, preference=preference, goal=goal).get(kind) or {}
    found = dict(goal_id=goal_id, goal_revision=goal["revision"], preference=level, level=level, exception=item,
                 level_set_by=applied_level(goal, preference, item)[1],
                 endpoint_stage_id=source.get("endpoint_stage_id") or source.get("stage_id") if level == "through_stage" else None)
    if level == "stop":
        return dict(found, eligible=False, reason="the owner stopped this item")
    if level == "ask" and not owner_decision:
        return dict(found, eligible=False, reason=(
            "the goal exception requires an owner decision" if kind == "exception"
            else "the owner reserved this item for a decision"))
    return dict(found, eligible=True, reason="the active owner goal permits continued decision work")


def enforce_conflict_revision(store, state, job):
    """Recheck receipt alternatives at the effect boundary and expose unresolved decisions."""
    comparison = compare_reuse_candidates(store, state, job)
    projection = conflict_projection(store, state, job, comparison, write=True)
    return projection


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
EFFECT_FIELDS = {"effect_id", "target", "payload_digest", "parent_effect_id", "expected_effect"}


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
    rel = Path(text(name, strict=True))
    path = store.project / rel
    require(
        not rel.is_absolute()
        and ".." not in rel.parts
        and path.resolve() == path
        and path.is_file(),
        "expected a direct project record",
    )
    return path


def evidence_record(store, section):
    """Read the project record that a report section names. Return its JSON value and the row that proves the read."""
    pointer = section["record"]
    require("data" not in section, "supply data or record, not both")
    require(type(pointer) is dict and "path" in pointer and pointer.keys() <= {"path", "sha256"},
            "record: expected path and optional sha256")
    require(store is not None, "record: a project is required")

    def constant(value):
        raise ValueError(f"invalid JSON value {value}")

    try:
        raw = project_file(store, pointer["path"]).read_bytes()
    except (OSError, RuntimeError, ValueError) as error:
        raise ValueError(f"record {pointer['path']!r}: expected a readable direct project file") from error
    pin = digest(raw)
    require(pointer.get("sha256", pin) == pin, f"record {pointer['path']!r}: the digest differs from sha256")
    try:
        value = json.loads(raw, object_pairs_hook=unique_object, parse_constant=constant)
    except (ValueError, RecursionError) as error:
        raise ValueError(f"record {pointer['path']!r}: malformed JSON") from error
    return value, dict(path=pointer["path"], sha256=pin, bytes=len(raw))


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
            if "disposition" in event["record"]
            and all(event["record"].get(k) == v for k, v in ref.items())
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
        require(complete.get("engineering_verdict") != "FAIL", f"prerequisite engineering verdict is FAIL: {stage['id']}")
        require(
            not stage.get("engineering_verdict_required")
            or complete.get("engineering_verdict") == "PASS",
            f"prerequisite engineering verdict required: {stage['id']}"
            + "".join(f". No verdict from effect {name}" for name in complete.get("verdict_missing", ())),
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


def open_prerequisites(dependencies):
    """The prerequisite stages of a dependency map whose engineering verdict is open, each with a text."""
    rows = []
    for name, row in (dependencies or {}).items():
        result = row.get("result")
        if not result or result.get("engineering_verdict") not in ("OPEN", None):
            continue
        verdict, missing = result.get("engineering_verdict"), list(result.get("verdict_missing", ()))
        rows.append(dict(stage=name, engineering_verdict=verdict, missing=missing,
                         reason=(f"The engineering verdict of the prerequisite stage {name} is open." if verdict else
                                 f"The result of the prerequisite stage {name} states no engineering verdict.")
                         + (f" The receipt of the effect {', '.join(missing)} states no verdict." if missing else "")))
    return rows


RUN_STAGE = "run this operation under its recorded stage authorization"


def end_run_instruction(job):
    """Remove the instruction to run a stage request that was handed off or that ended."""
    if job.get("next") == RUN_STAGE:
        del job["next"]


def stage_ready(state, job):
    """Mark a prepared stage request, with each prerequisite whose verdict is open."""
    job.update(stage_readiness="READY", next=RUN_STAGE)
    event = state["decision_events"].get(job["stage_ref"]["authorization_event_id"], {})
    if found := open_prerequisites(event.get("dependency_pins")):
        job["open_subjects"] = found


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
        and auth["record"]["disposition"] == "authorize",
        "execution authorization unavailable or withdrawn",
    )
    invalidating = next(
        (event for event in events if not authorization_is_current([event], auth)),
        None,
    )
    require(
        invalidating is None,
        "stage stopped" if invalidating and invalidating["record"]["disposition"] == "stop"
        else "execution authorization unavailable or withdrawn",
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
    key = text(record["event_id"], strict=True)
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
                case_fields=case_fields(request),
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
                operation = text(record["operation"], strict=True)
                text(record["request_id"], strict=True)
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
                    effect_id = text(effect["effect_id"], strict=True)
                    require(effect_id not in effects, "duplicate declared effect ID")
                    if "parent_effect_id" in effect:
                        require(
                            effect["parent_effect_id"] in effects,
                            "declare the parent effect first",
                        )
                    if "expected_effect" in effect:
                        _effect_contract(effect["expected_effect"])
                        require(encode(effect["expected_effect"]["artifact_revision"]) == encode(ref["artifact_revision"]),
                                "expected effect artifact revision differs from stage")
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


def _effect_contract(expected):
    require(type(expected) is dict and set(expected) == {"target", "artifact_revision", "checks"},
            "expected effect needs a target, artifact revision and checks")
    text(expected["target"])
    revision = expected["artifact_revision"]
    require(type(revision) is int or isinstance(revision, str) and text(revision),
            "expected effect needs an artifact revision")
    checks = expected["checks"]
    require(type(checks) is dict and checks, "expected effect needs at least one typed check")
    for path, value in checks.items():
        text(path, strict=True)
        require(value is not None, "a missing effect cannot satisfy a typed check")
        encode(value)


def value_check(expected, actual):
    """Compare a requested value with an observed one: `equal`, `different`, or `incomparable` with the reason."""
    from units import UNITS, equal_values

    if equal_values(expected, actual):
        return "equal", None
    if isinstance(expected, list) and isinstance(actual, list) and len(expected) == len(actual):
        pairs = list(zip(expected, actual))
    elif (isinstance(expected, dict) and isinstance(actual, dict) and expected.keys() == actual.keys()
          and expected.keys() != {"value", "unit"}):
        pairs = [(expected[name], actual[name]) for name in expected]
    else:
        pairs = None
    if pairs is not None:
        found = [value_check(*pair) for pair in pairs]
        return next((row for state in ("different", "incomparable") for row in found if row[0] == state), ("equal", None))
    units = {}
    for name, value in (("requested", expected), ("observed", actual)):
        if isinstance(value, dict) and value.keys() == {"value", "unit"} and isinstance(value["unit"], (str, type(None))):
            value, units[name] = value["value"], value["unit"]
        if type(value) not in (int, float):
            return "different", None
        units.setdefault(name, None)
    if units["requested"] == units["observed"]:
        return "different", None
    for name, unit in units.items():
        if not unit:
            return "incomparable", f"the {name} value has no unit"
        if unit not in UNITS:
            return "incomparable", f"no conversion is known for the unit {unit} of the {name} value"
    return "different", None


def check_effect(expected, observed):
    """Compare the predeclared occurrence and typed properties with its actual readback."""
    _effect_contract(expected)
    if type(observed) is not dict:
        return dict(status="UNKNOWN", field="readback", reason="missing effect observation")
    for name in ("target", "artifact_revision"):
        if encode(expected[name]) != encode(observed.get(name)):
            return dict(status="UNKNOWN", field=name, expected=expected[name], actual=observed.get(name),
                        reason="observation target or artifact revision differs")
    if not isinstance(observed.get("evidence"), str) or not observed["evidence"].strip():
        return dict(status="UNKNOWN", field="evidence", reason="missing observation locator")
    for path, value in expected["checks"].items():
        try:
            actual = registry.field(observed.get("values", {}), path)
        except (KeyError, TypeError, ValueError):
            return dict(status="UNKNOWN", field=path, expected=value, reason="observation lacks required field")
        verdict, reason = value_check(value, actual)
        if verdict != "equal":
            return dict(status="UNKNOWN" if reason else "NO_EFFECT", field=path, expected=value, actual=actual,
                        reason=reason or "observed property differs from the requested value")
    return dict(status="VERIFIED", target=expected["target"], artifact_revision=expected["artifact_revision"],
                evidence=observed["evidence"], checks=list(expected["checks"]))


def record_direct_result(store, request, observed, *, elapsed_s=None, retry_of=None):
    """The direct project caller records one completed attempt without creating a goal or executing work."""
    expected = request["expected_effect"]
    check = check_effect(expected, observed)
    fields = dict(request_id=text(request["request_id"], strict=True), operation=text(request["operation"], strict=True),
                  caller="direct", target=expected["target"], work_revision=expected["artifact_revision"],
                  input_digest=digest(expected), output_digest=digest(observed),
                  attempt_id=text(request["attempt_id"], strict=True), status=check["status"])
    if check["status"] == "VERIFIED":
        fields.update(expected="VERIFIED", actual=check["status"], evidence_digest=digest(check["evidence"]))
    else:
        fields.update(failure_code="effect_mismatch", affected_field=check["field"],
                      expected=encode(check.get("expected")).decode(), actual=encode(check.get("actual")).decode())
    if retry_of:
        fields["retry_of"] = text(retry_of, strict=True)
    if elapsed_s is not None:
        require(type(elapsed_s) in (float, int) and math.isfinite(elapsed_s) and elapsed_s >= 0,
                "invalid operation duration")
        fields["elapsed_s"] = elapsed_s
    fields["event_id"] = digest([store.key, store.session, fields["request_id"], fields["operation"],
                                 fields["attempt_id"], fields["target"], fields["work_revision"]])
    from .failure_observation import append_operation

    return dict(check, event_id=append_operation(store, dict(fields, channel="effect")))


def validate_target(target):
    require(type(target) is dict, "expected an effect target")
    require(
        target.keys()
        in ({"document_id", "revision"}, {"source_digest", "output_target"}),
        "expected an editor document revision or batch source/output",
    )
    if "document_id" in target:
        text(target["document_id"], strict=True)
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
        text(target["output_target"], strict=True)


def effect_outcome(row):
    """The recorded outcome of a handed-off effect, or None before its first receipt."""
    if "receipt" not in row:
        return None
    return (row.get("effect_check") or {}).get("status", row["receipt"].get("software_status"))


def effect_open(row):
    """True while no answer and no reading of the target states the outcome. A cancellation reads no target."""
    return effect_outcome(row) in {None, "UNKNOWN"}


def declared_effect(state, row):
    """The declaration of a handed-off effect in its authorization, also after the end of that authorization."""
    event = state["decision_events"].get(row["stage_ref"]["authorization_event_id"], {})
    return next((item for item in event.get("record", {}).get("effects", ()) if item["effect_id"] == row["effect_id"]), {})


def open_effects(store, state, rows):
    """Describe each open effect: its target, the expected value, and the fact that no record gives."""
    found = []
    for row in rows:
        if not effect_open(row):
            continue
        since, shown = row.get("handed_off"), json.dumps(row["target"], ensure_ascii=False)
        other = row.get("session") != store.session
        command = shlex.join(["eng_sk", *session_option(row.get("session") if other else None), "stage-result"])
        found.append(dict(
            request_id=row["request_id"], handoff_id=row["handoff_id"], effect_id=row["effect_id"], target=row["target"],
            payload_digest=row["payload_digest"],
            since=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(since)) if since else None,
            answer=effect_outcome(row), expected=declared_effect(state, row).get("expected_effect"),
            missing=f"the state of {shown} after the handoff of the effect {row['effect_id']}",
            **(dict(session=row.get("session")) if other else {}),
            next=f"Read {shown}. Then send the reading with: {command}"))
    return found


def request_effects(store, state, ident):
    """The open effects of one request: a handoff to another program, or a model call without a receipt."""
    found = open_effects(store, state, [
        row for row in state.get("stage_handoffs", {}).values() if row["request_id"] == ident])
    for row in state.get("attempts", {}).values():
        if row.get("request_id") == ident and row.get("stage_ref") and row.get("status") in {"SENT", "UNKNOWN"}:
            found.append(dict(request_id=ident, attempt_id=row["attempt_id"],
                              answer="UNKNOWN" if row["status"] == "UNKNOWN" else None,
                              missing=f"the receipt of the provider for the attempt {row['attempt_id']}",
                              next="Read the receipt of the provider. Then send it with: eng_sk reconcile"))
    return found


def effects_gap(rows):
    return "The outcome of an effect is unknown. Missing: " + "; ".join(row["missing"] for row in rows) + "."


def with_open_effects(store, state, value):
    """Add the open effects of a request to its reply. They replace the instruction to run the operation."""
    rows = request_effects(store, state, value["request_id"])
    if not rows:
        # A state of an earlier version keeps the instruction after the handoff.
        if value.get("runner") == "cad" and value.get("status") != "PENDING":
            value = dict(value)
            end_run_instruction(value)
        return value
    return dict(value, open_effects=rows, gap=value.get("gap") or effects_gap(rows),
                next=" ".join(dict.fromkeys(row["next"] for row in rows)))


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
    effect_id = text(request["effect_id"], strict=True)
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
        blockers = effect_blockers(store, state, job)
        if blockers:
            return level_reply(store, state, job, blockers)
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
        require_unprotected(goal_protection.write_conflicts(store, state, job, effect=declared))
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
        if earlier := state["stage_handoffs"].get(handoff_id):
            rows = open_effects(store, state, [earlier])
            error = ValueError(f"effect already handed off: handoff {handoff_id}. " + (
                "Its outcome is unknown. Read the target, then send the reading with eng_sk stage-result" if rows else
                f"Its recorded outcome is {effect_outcome(earlier)}"))
            error.handoff_id, error.open_effects = handoff_id, rows
            raise error
        same = open_effects(store, state, [
            row for row in state["stage_handoffs"].values()
            if row["request_id"] != job["request_id"] and row["payload_digest"] == request["payload_digest"]
            and effect_open(row) and goal_protection.same_effect_target(store, row["target"], request["target"])])
        if same:
            return dict(status="BLOCKED", request_id=job["request_id"], effect_id=effect_id,
                        gap="An earlier handoff of the same effect is open. " + effects_gap(same), open_effects=same,
                        next=" ".join(dict.fromkeys(row["next"] for row in same)))
        goal_revisions = {goal["goal_id"]: goal["revision"] for goal in eligible_receipt_goals(store, state, job)}
        state["stage_handoffs"][handoff_id] = dict(
            request,
            status="HANDED_OFF",
            session=store.session,
            runner="cad",
            handoff_id=handoff_id,
            input_digest=job["input_digest"],
            handed_off=time.time(),
            **(dict(goal_revisions=goal_revisions) if goal_revisions else {}),
        )
        job["status"] = "HANDED_OFF"
        end_run_instruction(job)
        return dict(status="AUTHORIZED", handoff_id=handoff_id, effect_id=effect_id)


def record_stage_result(state, ref, result_digest, verdict=None, missing=()):
    """Store the verdict of the newest result of a stage. `missing` names each effect whose receipt states no verdict."""
    if ref:
        state["stage_results"][digest(identity(ref))] = dict(
            authorization=ref["authorization_event_id"],
            result_digest=result_digest,
            engineering_verdict=stage_verdict([verdict]),
            **(dict(verdict_missing=list(missing)) if missing else {}),
        )


def effect_receipts(state, ref, request_id):
    """The handoffs of one CAD request and stage authorization by effect ID."""
    return {row["effect_id"]: row for row in state["stage_handoffs"].values()
            if row["request_id"] == request_id and row["stage_ref"] == ref}


def recorded_verdicts(related):
    return {name: row["receipt"].get("engineering_verdict") for name, row in related.items() if row["status"] == "RECORDED"}


def failed_effects(related):
    """The outcome of each effect whose recorded receipt reports a failure."""
    return {name: effect_outcome(row) for name, row in related.items()
            if row["status"] == "RECORDED" and effect_outcome(row) not in RESULT_PASS}


def receipt_content(receipt):
    return encode({key: value for key, value in receipt.items() if key not in RESULT_BINDING_FIELDS})


def check_receipt(expected, request, provided, *, reading=False):
    """Compare the observation of a receipt with the declared effect. None: the receipt or the declaration states no value."""
    status, observed = request["software_status"], request.get("observed_effect")
    if not expected or status not in RESULT_PASS and not (reading and observed is not None):
        return None
    require(provided, "checked effects require a complete result binding")
    if observed is not None:
        require(digest(observed) == request["result_digest"], "observed effect digest differs")
    check = check_effect(expected, observed)
    require(status in RESULT_PASS or status == "UNKNOWN" or check["status"] != "VERIFIED",
            f"the observation shows the requested value, and software_status is {status}")
    return check


def replace_receipt(job, row, related):
    """Keep the receipt without an outcome beside the row, and remove the cause that it gave to the job."""
    name, outcome = row["effect_id"], effect_outcome(row)
    row.setdefault("earlier_receipts", []).append(
        {key: row[key] for key in ("receipt", "effect_check") if key in row})
    row.pop("effect_check", None)
    if row["status"] != "RECORDED" or job["status"] not in {"FAILED", "HANDED_OFF"}:
        return
    gaps = job.get("effect_gaps", {})
    gaps.pop(name, None)
    if not gaps:
        job.pop("effect_gaps", None)
    others = failed_effects({key: value for key, value in related.items() if key != name})
    if not others or job.get("gap") == f"{name}: {outcome}":
        job.pop("gap", None)
        job.pop("effect_check", None)
        for other, found in list(others.items())[:1]:
            job["gap"] = f"{other}: {found}"
            if "effect_check" in related[other]:
                job["effect_check"] = related[other]["effect_check"]
    job.pop("engineering_verdict", None)


RESULT_BINDING_FIELDS = {"target", "payload_digest", "effect_id"}
RESULT_PASS = {"PASS", "VERIFIED"}


def current_cad_result(store, state, policy, row, job, statuses):
    require(job["policy_revision"] == operation_policy(policy), "stale CAD job policy")
    require_goal_request_guard(store, state, job)
    require_original_goal_consumer(store, state, job, row.get("goal_revisions"), "handoff")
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
            "observed_effect",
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
        text(request["effect_id"], strict=True)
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
        if "effect_check" in row:
            reply["effect_check"] = row["effect_check"]
        if job.get("effects_without_value_check"):
            reply["effects_without_value_check"] = job["effects_without_value_check"]
        related = effect_receipts(state, row["stage_ref"], row["request_id"])
        # The failure of one effect holds the job in FAILED. The receipt of another effect stays usable.
        failed = {"FAILED"} if failed_effects(related) else set()
        known = receipt_content(request) in [receipt_content(item["receipt"]) for item in (row, *row.get("earlier_receipts", ()))
                                             if "receipt" in item]
        expected = declared_effect(state, row).get("expected_effect")
        reading = "receipt" in row and not known
        if reading:
            # An answer without an outcome is no reading. A reading of the target can replace it.
            require(effect_open(row), "result receipt conflict")
            require(provided, "a reading after an unknown outcome requires target, payload_digest and effect_id")
            require(not expected or request["software_status"] == "UNKNOWN" or request.get("observed_effect") is not None,
                    "a reading after an unknown outcome requires observed_effect")
            require(expected or "observed_effect" not in request,
                    "effect observation lacks a predeclared requirement")
            check_receipt(expected, request, provided, reading=True)
        if known:
            if row["status"] == "QUARANTINED":
                return dict(
                    reply, status="QUARANTINED", current=False, reason=row["gap"]
                )
            try:
                current_cad_result(store, state, policy, row, job, {"HANDED_OFF", "VERIFIED"} | failed)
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
                store, state, policy, row, job, {"HANDED_OFF"} | failed
            )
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
            # The authority ended. The reading still states what the target holds, and the job gains no result.
            reason = row["gap"] if row["status"] == "QUARANTINED" else str(exc)
            if reading:
                replace_receipt(job, row, related)
                reply.pop("effect_check", None)
            observed = request.get("observed_effect")
            usable = provided and (observed is None or digest(observed) == request["result_digest"])
            if expected and (reading or request["software_status"] in RESULT_PASS) and (
                    check := check_receipt(expected, request, provided, reading=reading) if usable else check_effect(expected, None)):
                row["effect_check"] = reply["effect_check"] = check
            row.update(status="QUARANTINED", receipt=request, gap=reason)
            state["quarantine"].append(
                dict(handoff_id=row["handoff_id"], receipt=request, reason=reason,
                     **(dict(goal_revisions=row["goal_revisions"]) if "goal_revisions" in row else {}))
            )
            job.setdefault("effect_gaps", {})[row["effect_id"]] = reason
            if not reading or job["status"] not in {"CANCELLED", "QUARANTINED"}:
                job.update(status="QUARANTINED", gap=job["gap"] if failed and job.get("gap") else reason)
        else:
            require(expected or "observed_effect" not in request,
                    "effect observation lacks a predeclared requirement")
            check = check_receipt(expected, request, provided, reading=reading)
            if reading:
                replace_receipt(job, row, related)
                reply.pop("effect_check", None)
                failed = failed and "gap" in job
            outcome = request["software_status"]
            if check:
                row["effect_check"] = reply["effect_check"] = check
                outcome = check["status"]
            row.update(status="RECORDED", receipt=request)
            unchecked = [item["effect_id"] for item in authority["effects"] if not item.get("expected_effect")
                         and related.get(item["effect_id"], {}).get("status") == "RECORDED"]
            if unchecked:
                # The receipt of the other program states a success, and no requested value exists to compare.
                job["effects_without_value_check"] = reply["effects_without_value_check"] = unchecked
            verdicts = recorded_verdicts(related)
            complete = all(related.get(item["effect_id"], {}).get("status") == "RECORDED"
                           for item in authority["effects"])
            verdict = stage_verdict(list(verdicts.values()))
            unstated = sorted(name for name, value in verdicts.items() if value is None) if verdict in ("OPEN", None) else []
            job.pop("verdict_missing", None)
            if unstated:
                job["verdict_missing"] = unstated
            if verdict == "FAIL" or complete and verdict is not None:
                job["engineering_verdict"] = verdict
            if failed_effects(related):
                if outcome in {"FAILED", "UNKNOWN", "NO_EFFECT"}:
                    job.setdefault("effect_gaps", {})[row["effect_id"]] = outcome
                    if not failed:
                        job["gap"] = f"{row['effect_id']}: {outcome}"
                        if "effect_check" in row:
                            job["effect_check"] = row["effect_check"]
                job["status"] = "FAILED"
            elif complete:
                job.update(status="VERIFIED", output_digest=request["result_digest"])
                record_stage_result(
                    state, row["stage_ref"], request["result_digest"], verdict, unstated,
                )
            elif reading:
                job["status"] = "HANDED_OFF"
        if row["status"] == "QUARANTINED":
            operation_incident(
                store, job, "QUARANTINED", attempt_id=row["handoff_id"],
                output_digest=request.get("result_digest"), expected="current authorized result",
                actual="QUARANTINED", failure_code="stage_result_quarantined",
                **operation_goal_fields(store, state, job["request_id"]),
            )
            return dict(reply, status=row["status"], current=False, reason=row["gap"])
        incident_status = (outcome
                           if outcome in {"FAILED", "NO_EFFECT", "UNKNOWN"}
                           else "VERIFIED" if job["status"] == "VERIFIED" else row["status"])
        reported = incident_status == "VERIFIED" and "effect_check" not in row
        operation_incident(
            store, job, incident_status, attempt_id=row["handoff_id"],
            output_digest=request.get("result_digest"),
            expected=None if reported else "PASS" if incident_status == "VERIFIED" else "current result",
            actual=None if reported else outcome,
            reported_status=request["software_status"] if reported else None,
            failure_code=("stage_result_" + outcome.casefold()
                          if incident_status in {"FAILED", "NO_EFFECT", "UNKNOWN"} else None),
            **operation_goal_fields(store, state, job["request_id"]),
        )
        if provided and incident_status == "VERIFIED":
            remember_verified_result(store, state, job)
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
                isinstance(record[key], str) and record[key].strip() and printable(record[key])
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


def prepare_functional_context(request, active, stage_ref, route_record):
    """Resolve only explicit facts from current applicable pins for this stage path."""

    sources = []
    route = route_record.get("route", {}) if isinstance(route_record, dict) else {}
    route_current = (bool(route_record) and stage_ref.get("route_revision") is not None
                     and stage_ref.get("stage_id") is not None
                     and route.get("revision") == stage_ref.get("route_revision")
                     and route.get("id") == stage_ref.get("route_id")
                     and any(isinstance(row, dict) and row.get("id") == stage_ref["stage_id"]
                             for row in route.get("stages", ())))
    required = dict(active.get("conditions", {})) if isinstance(active.get("conditions"), dict) else {}
    if route_current and isinstance(route.get("conditions"), dict):
        required.update(route["conditions"])
    if route_current:
        stages = {row.get("id"): row for row in route.get("stages", [])
                  if isinstance(row, dict) and isinstance(row.get("id"), str)}
        relevant, pending = set(), [stage_ref.get("stage_id")]
        while pending:
            stage_id = pending.pop()
            if stage_id in relevant or stage_id not in stages:
                continue
            relevant.add(stage_id)
            pending.extend(stages[stage_id].get("prerequisites", []))
        linked = common_observations(route)
        for stage_id in relevant:
            linked.update(stages[stage_id].get("required_observations", []))
        evidence_records = route_record.get("evidence", {})
        explicit = functional_context(request)["conditions"]
        pin_ids, visited = sorted(linked), set()
        while pin_ids:
            pin_id = pin_ids.pop(0)
            pin = evidence_records.get(pin_id)
            if not isinstance(pin, dict):
                continue
            pin_identity = (pin_id, pin.get("revision"), pin.get("sha256"))
            if pin_identity in visited:
                continue
            visited.add(pin_identity)
            current = (pin.get("applicable") is True
                       and pin.get("artifact_revision", route.get("artifact_revision"))
                       == route.get("artifact_revision")
                       and pin.get("scope", route.get("scope")) == route.get("scope")
                       and (pin.get("purpose", route.get("purpose")) == route.get("purpose")
                            or route.get("purpose") in pin.get("supported_purposes", [])))
            declared = pin.get("conditions", {}) if isinstance(pin.get("conditions"), dict) else {}
            if not current or any(key in explicit and encode(explicit[key]) != encode(value)
                                  for key, value in declared.items()
                                  if key in {"occurrence", "interface"}):
                continue
            sources.append((f"current.evidence.{pin_id}", {"conditions": declared}))
            pin_ids = sorted(set(pin_ids) | set(pin.get("source_refs", [])))
    functional = functional_context(request, sources, required)
    functional["questions"] = select_functional_questions(request, active, functional)
    investigation = active.get("investigation") or {}
    conditions = functional["conditions"]
    supplied_pairs = {(row.get("id"), row.get("evidence_requirement"))
                      for row in request.get("questions", []) if isinstance(row, dict)
                      and isinstance(row.get("id"), str) and isinstance(row.get("evidence_requirement"), str)}
    groups = {row["id"]: row for row in investigation.get("required_groups", ())
              if isinstance(row, dict) and isinstance(row.get("id"), str)}
    coverage = functional["question_coverage"] = []
    # The public IDs remain those of the registered procedure. An occurrence
    # cannot borrow the answer of a different request with the same local ID.
    request_revision = digest(request)
    procedure_digest = digest(active)

    def expect(item, origin):
        ident, evidence_id = item["id"], item["evidence_requirement"]
        group = groups.get(evidence_id, {})
        basis = dict(request_id=request.get("request_id"), request_revision=request_revision,
                     procedure_digest=procedure_digest, stage=stage_ref,
                     function=group.get("affects", item.get("function", conditions.get("function"))),
                     interface=group.get("scope", item.get("interface", conditions.get("interface"))),
                     occurrence=group.get("occurrence", item.get("occurrence", conditions.get("occurrence"))),
                     conditions=conditions)
        row = dict(question_id=ident, evidence_requirement=evidence_id, origin=origin, basis=basis,
                   identity=digest([basis, ident, evidence_id]))
        if item.get("missing_procedure"):
            row["missing_procedure"] = True
        coverage.append(row)

    for row in functional["questions"]:
        if (isinstance(row, dict) and isinstance(row.get("id"), str)
                and isinstance(row.get("evidence_requirement"), str)):
            pair = (row["id"], row["evidence_requirement"])
            expect(row, "prepared" if pair in supplied_pairs else "derived")
    if investigation.get("decision_type") in FUNCTIONAL_INVESTIGATIONS:
        checks = []
        for field, question in (
            ("intended_state", "Which observation establishes the required state?"),
            ("transition", "Can the system reach the required state under the permitted conditions?"),
            ("retention", "Can the system maintain the required state throughout operation?"),
            ("mating_faces", "Which faces must engage, including pairs with no detected intersection?"),
            ("assembly_direction", "What free insertion travel remains after adjacent parts are fixed?"),
            ("exposure", "How does exposure affect the required function during service?")):
            if field in conditions and conditions[field] not in ("", None):
                checks.append(dict(id=f"verify-{field}", question=f"{question} Check {conditions[field]}."))
        functional["follow_up"] = checks
        for item in checks:
            matches = [row for row in coverage if row["question_id"] == item["id"]]
            if len(matches) == 1:
                item["evidence_requirement"] = matches[0]["evidence_requirement"]
            elif not matches:
                item["evidence_requirement"] = item["id"]
                expect(item, "follow_up")
    return functional, route_current


FUNCTIONAL_INVESTIGATIONS = {"design", "failure", "reconstruction"}


def select_functional_questions(request, active, functional):
    """Match each duty to its procedure without dropping uncovered duties."""
    questions = request.get("questions", [])
    require(isinstance(questions, list), "questions must be a list")
    investigation = active.get("investigation") or {}
    if investigation.get("decision_type") == "factual":
        return list(questions)
    conditions = functional.get("conditions", {})
    duty, interface = conditions.get("function"), conditions.get("interface")
    occurrence = conditions.get("occurrence")
    duties = {}
    if isinstance(duty, str) and isinstance(interface, str):
        duties[text(duty), text(interface), occurrence] = None
    extra = request.get("input", {}).get("functional_duties", [])
    if investigation:
        require(type(extra) is list, "functional_duties requires explicit duty and interface pairs")
        for pair in extra:
            require(type(pair) is dict, "invalid functional duty")
            at = text(pair["occurrence"]) if "occurrence" in pair else occurrence
            duties[text(pair.get("function")), text(pair.get("interface")), at] = None
    if not duties:
        return []
    supplied_by_pair = {}
    for row in questions:
        if (isinstance(row, dict) and isinstance(row.get("id"), str)
                and isinstance(row.get("evidence_requirement"), str)):
            key = row["id"], row["evidence_requirement"]
            require(key not in supplied_by_pair or digest(row) == digest(supplied_by_pair[key]),
                    "conflicting supplied answers for one question and requirement")
            supplied_by_pair[key] = row
    covered = set()
    selected = []
    for group in investigation.get("required_groups", []):
        if not isinstance(group, dict) or not isinstance(group.get("id"), str):
            continue
        duty, interface = group.get("affects"), group.get("scope")
        # A group with no occurrence belongs to the current request only.
        target = (duty, interface, group.get("occurrence", occurrence))
        if target not in duties:
            continue
        covered.add(target)
        evidence_id = group["id"]
        question_id = group.get("question_id") or f"check-{evidence_id}"
        supplied = supplied_by_pair.get((question_id, evidence_id))
        if supplied is not None:
            selected.append(supplied)
        else:
            subject = f"{interface} at {target[2]}" if target[2] is not None else interface
            selected.append(dict(id=question_id, evidence_requirement=evidence_id,
                                 question=f"What does {evidence_id} establish about the ability of {subject} to {duty}? "
                                          "Compare the observation with the requirement and explain the effect of failure."))
    if investigation.get("decision_type") in FUNCTIONAL_INVESTIGATIONS:
        for function, feature, at in duties:
            if (function, feature, at) in covered:
                continue
            key = "unmapped-" + digest([function, feature, at, conditions])[:16]
            subject = f"{feature} at {at}" if at is not None else feature
            selected.append(dict(id=key, evidence_requirement=key, missing_procedure=True,
                                 function=function, interface=feature, occurrence=at,
                                 question=f"Which procedure and observation verify that {subject} can {function}? "
                                          "What would failure prevent?"))
    return selected


def record_functional_question_coverage(functional, evidence_result):
    """Attach observed evidence rows to each scoped expected question."""
    rows = evidence_result.get("required_evidence", ()) if isinstance(evidence_result, dict) else ()
    by_id = {}
    for row in rows:
        if isinstance(row, dict) and isinstance(row.get("id"), str):
            by_id.setdefault(row["id"], []).append(row)
    questions = {}
    for item in (*functional.get("questions", ()), *functional.get("follow_up", ())):
        if isinstance(item, dict) and isinstance(item.get("question"), str):
            pair = (item.get("id"), item.get("evidence_requirement"))
            if all(isinstance(value, str) for value in pair):
                questions.setdefault(pair, set()).add(item["question"])
    coverage = []
    for expected in functional.get("question_coverage", ()):
        if not isinstance(expected, dict):
            continue
        expected = {key: expected[key] for key in ("question_id", "evidence_requirement", "origin",
                                                   "basis", "identity", "missing_procedure")
                    if key in expected}
        candidates = questions.get((expected.get("question_id"), expected.get("evidence_requirement")), ())
        if len(candidates) == 1:
            expected["question"] = next(iter(candidates))
        if expected.get("missing_procedure"):
            basis = expected["basis"]
            coverage.append(dict(expected, performed=False, status="NOT_RUN",
                                 gap=f"No procedure covers {basis['interface']} for {basis['function']}."))
            continue
        evidence_id = expected["evidence_requirement"]
        matches = by_id.get(evidence_id, [])
        if len(matches) > 1:
            coverage.append(dict(expected, performed=True, status="UNKNOWN",
                                 gap="multiple evidence records for this requirement"))
            continue
        observed = matches[0] if matches else None
        if observed is None:
            coverage.append(dict(expected, performed=False, status="NOT_RUN",
                                 gap="expected evidence requirement absent from operation result"))
            continue
        pins = [item.get("pin") or item.get("provision_pin") for item in observed.get("provisions", ())
                if isinstance(item, dict) and (item.get("pin") or item.get("provision_pin"))]
        status = observed.get("status", "UNKNOWN")
        continuation = observed.get("next_lookup")
        if status == "PASS" and (not pins or continuation):
            status = "UNKNOWN"
        if status != "PASS" and continuation:
            expected["next_lookup"] = continuation
        if status != "PASS" and observed.get("permitted_use") == "method_only":
            expected["method_leads"] = [lead["pin"] for lead in observed.get("leads", ())
                                        if isinstance(lead, dict) and lead.get("pin")]
        if status != "PASS" and observed.get("status") == "PASS" and continuation:
            observed = dict(observed, reason="the evidence lookup still has a continuation")
        coverage.append(dict(expected, performed=True, status=status, evidence_pins=pins,
                             **({"gap": observed.get("reason", "PASS evidence row has no pinned provision"
                                                     if observed.get("status") == "PASS"
                                                     else "required evidence unresolved")}
                                if status != "PASS" else {})))
    functional["question_coverage"] = coverage
    functional["scoped_gaps"] = [dict(question_id=row["question_id"],
                                       evidence_requirement=row["evidence_requirement"],
                                       status=row["status"], gap=row["gap"],
                                       **{k: row[k] for k in ("question", "next_lookup", "method_leads") if k in row})
                                 for row in coverage if row.get("status") != "PASS"]
    evidence_result["functional_question_coverage"] = coverage
    evidence_result["functional_question_gaps"] = functional["scoped_gaps"]
    return functional


def registered_command_input(store, state, op, data):
    """Return the capability input types and evidence pins that a command input supplies."""
    if op == "plan":
        from .planning import VERSION, case_request

        planning = case_request(store.project, data)
        if (type(planning) is dict and type(planning.get("version")) is int
                and planning["version"] == VERSION):
            return ("planning-case",), {"planning-input": dict(id="planning-case", sha256=digest(planning))}
    elif op == "report":
        report = data.get("report_request", data)
        ident = report.get("request_id") if type(report) is dict else None
        if type(ident) is str and ident.strip():
            if (any(report.get(key) for key in ("sections", "questions", "investigation", "delivery"))
                    or ident in state["jobs"]):
                return (("report-request", "evidence-records"),
                        {"report-records": dict(id=ident, sha256=digest(data))})
            return ("report-request",), {}
    elif (data.keys() == {"operation", "request"} and type(data["operation"]) is str
          and type(data["request"]) is dict):
        revision = state["active"].get(data["operation"])
        return ("operation-request",), (
            {"procedure-pin": dict(id=data["operation"], revision=revision)} if revision else {})
    return (), {}


def named_fields(value):
    """Keep each input key that has the form of a field name. One digest stands for all other keys, under an empty name."""
    if type(value) is list:
        return [named_fields(item) for item in value]
    if type(value) is not dict:
        return value
    named = {key: named_fields(item) for key, item in value.items() if re.fullmatch(r"[\w-]+", str(key))}
    other = {key: item for key, item in value.items() if key not in named}
    return dict(named, **{"": digest(other)}) if other else named


def require_same_request(store, job, op, request):
    """Refuse a request ID with other content. The text names each different field and gives no value."""
    if job["fingerprint"] == digest([store.key, store.session, op, request]):
        return
    if job.get("session") != store.session:
        names = ["session"]
    else:
        names = [] if job.get("operation") == op else ["operation"]
        for path in _different_paths(named_fields(job.get("request") or {}), named_fields(request), ""):
            path = path.rstrip(".")
            # A key of the input can hold a private value. The text then names the field above it.
            while path and safe_failure(ValueError(path))["reason"] != path:
                path = path.rpartition(".")[0]
            if path and path not in names:
                names.append(path)
    require(False, "request ID conflict: the stored request differs"
            + (f" in {', '.join(names)}" if names else "") + ". Send a new request ID")


def execute_next(op):
    return (f"Run eng_sk execute {op} with this request in the trusted local terminal. "
            "This reply queues no job for the request ID.")


def prepare(store, op, request):
    from . import procedure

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
            "procedure_search",
        },
        "unexpected operation input",
    )
    ident = text(request["request_id"], strict=True)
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
            require_same_request(store, state["jobs"][ident], op, request)
        else:
            require(not ident.startswith(reported_work.PREFIX),
                    f"the prefix {reported_work.PREFIX} belongs to the records of eng_sk record; choose another request ID")
        current_job = verified_prepare_job(store, state, ident, fingerprint)
        runner = (
            policy.get("stage_control", {})
            .get("governed_operations", {})
            .get(op, "local")
        )
        active = state["stages"].get(state["active"].get(op), {}).get("contract", {})
        if "procedure_search" in request:
            require(active and runner == "local", "procedure_search requires an active local procedure")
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
            prior = state["jobs"].get(text(recheck["previous_request_id"], strict=True))
            require(prior and prior.get("operation") == op and prior.get("status") in {"FAILED", "VERIFIED"},
                    "recheck requires a completed receipt for the operation")
            check_identity(store, prior)
        stage_ref = request.get("stage_ref", {})
        route_key = digest([stage_ref.get("route_id"), stage_ref.get("route_revision")])
        route_record = state.get("decision_routes", {}).get(route_key)
        functional, route_current = prepare_functional_context(request, active, stage_ref, route_record)
        conflicts = set(functional["competing"]) & {"function", "occurrence", "interface"}
        require(not conflicts, "conflicting functional evidence: " + ", ".join(sorted(conflicts)))
        request_conditions = request.get("conditions", {})
        effective_conditions = dict(request_conditions)
        for key in sorted(set(active.get("conditions", {})) - set(effective_conditions)):
            if key in functional["conditions"]:
                effective_conditions[key] = functional["conditions"][key]
        if route_current:
            route_conditions = stated_conditions(route_record["route"])
            for key in sorted(set(route_conditions) - set(effective_conditions)):
                if key in functional["conditions"]:
                    effective_conditions[key] = functional["conditions"][key]
        scoped_request = dict(request, conditions=effective_conditions)
        scope = job_recall_scope(dict(request=scoped_request, operation=op, input_digest=digest(data),
                                      functional_context=functional, stage_ref=stage_ref))
        # Without an object, only the project rules and the conflicts of this request apply.
        lookup_start = time.monotonic()
        comparison = None
        recall = recall_projection(store, state, scope, excluded=ident, current_request=request, operation=op,
                                   only=None if scope["object"] else ident)
        lookup_seconds = time.monotonic() - lookup_start

        def observed_reply(candidate):
            from . import memory_trace
            ranking = ranked_recall(recall)
            reply = prepare_recall_reply(candidate, recall, ranking=ranking)
            memory_trace.observe(store, state, candidate, ranking[0], reply, comparison, lookup_seconds)
            return reply

        recall["other_sessions"] = other_sessions(other_session_tasks(store, state, lambda name: name == scope["object"]))
        if ident in state["jobs"]:
            previous = state["jobs"][ident]
            require_same_request(store, previous, op, request)
            comparison = compare_reuse_candidates(store, state, previous)
            projection = conflict_projection(store, state, previous, comparison, write=True)
            if projection and projection["decision_required"] and not request.get("recheck"):
                reply = dict(previous, status="CONFLICT", receipt_conflict=projection,
                             gap="receipt conflict requires an owner decision",
                             functional_context=functional)
                return observed_reply(reply)
            if projection and not request.get("recheck"):
                selected = selected_conflict_receipt(comparison, projection)
                if selected is not None and digest(_receipt_outcome(previous)) != digest(projection["selected_outcome"]):
                    reply = dict(previous, status=selected["status"],
                                 reuse=dict(id=selected["request_id"], digest=digest(selected)),
                                 receipt=selected, receipt_conflict=projection,
                                 functional_context=functional)
                    choose_receipt(store, state, previous, selected, PROJECT_CHOICE, projection=projection)
                    return observed_reply(reply)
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
                reply = dict(previous)
                if projection:
                    reply["receipt_conflict"] = projection
                # Preserve observed coverage on replay. Rebuilding the questions
                # alone would erase which checks the stored operation performed.
                reply.setdefault("functional_context", functional)
                return observed_reply(recorded_evidence(state, state["jobs"][ident], reply))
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
            functional_context=functional,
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
                stage_ready(state, job)
            state["jobs"][ident] = job
            job["functional_context"] = functional
            return observed_reply(job)
        revision = state["active"].get(op)
        if (revision is None and op in {"status", "inventory"}
                and (data or request.get("conditions") or "output_path" in request
                     or "stage_ref" in request)):
            job["gap"] = (
                f"{op} is a registered read-only entry point and accepts no operation input, "
                "conditions, output path, or stage reference"
            )
            job = persist_prepare_blocked(store, state, job, state["jobs"].get(ident))
            job["functional_context"] = functional
            return observed_reply(job)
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
            job = persist_prepare_blocked(store, state, job, state["jobs"].get(ident))
            job["functional_context"] = functional
            return observed_reply(job)
        if revision is None and runner == "local" and op in {"plan", "report", "prepare"}:
            from .capabilities import resolve as resolve_capability

            if request.get("conditions") or request.keys() - {"request_id", "input", "conditions"}:
                job["gap"] = f"{op} is a registered command and accepts only a request ID and input"
            else:
                input_types, pins = registered_command_input(store, state, op, data)
                capability_resolution = resolve_capability(
                    store, op, input_data=data, conditions={}, evidence=pins,
                    input_types=input_types, state=state,
                )
                selected = capability_resolution.get("selected")
                if (capability_resolution.get("status") == "PASS" and selected
                        and selected.get("kind") == "existing-function"):
                    return dict(status="AVAILABLE", operation=op, capability=selected,
                                capability_resolution=capability_resolution, next=execute_next(op))
                # The compact reply withholds a reason with a semicolon or a comma.
                job["gap"] = f"{op}: " + ". ".join(
                    row["reason"].replace("; ", ". ").replace(", ", " and ")
                    for row in capability_resolution.get("withheld", ())
                    if row["id"] not in state["jobs"])
            job["next"] = f"Correct the input or permission that the gap names. Then run eng_sk execute {op}."
            job = persist_prepare_blocked(store, state, job, state["jobs"].get(ident))
            job["functional_context"] = functional
            return observed_reply(job)
        if (revision is None and runner == "local" and not request.get("conditions")
                and not any(key in request for key in ("output_path", "stage_ref", "recheck", "questions"))):
            pinned_request = None
            input_types = ()
            if op == "dependency-expansion":
                required = {"kb", "kind", "id", "revision"}
                allowed = required | {"snapshot"}
                if data.keys() <= allowed and required <= data.keys():
                    pinned_request = dict(id=data["id"], revision=data["revision"])
                    input_types = ("resource-reference",)
            elif op == "compatibility":
                required = {"kb", "id", "revision", "snapshot", "scope", "facts"}
                if data.keys() == required:
                    pinned_request = dict(id=data["id"], revision=data["revision"])
                    input_types = ("observations", "resource-reference")
            if pinned_request is not None:
                require(type(data["kb"]) is str and data["kb"].strip(), "expected a knowledge source ID")
                require(type(data["id"]) is str and data["id"].strip(), "expected a resource ID")
                require(type(data["revision"]) is int and data["revision"] > 0,
                        "expected a positive resource revision")
                if "snapshot" in data:
                    require(type(data["snapshot"]) is str and data["snapshot"].strip(),
                            "expected a catalogue snapshot")
                if op == "compatibility":
                    require(type(data["scope"]) is str and data["scope"].strip(),
                            "expected an evaluation scope")
                    require(type(data["facts"]) is dict, "expected supplied evaluation facts")
                from .capabilities import resolve as resolve_capability

                capability_resolution = resolve_capability(
                    store, op, input_data=data, conditions={},
                    evidence={"resource-pin": pinned_request}, input_types=input_types, state=state,
                )
                selected = capability_resolution.get("selected")
                if (capability_resolution.get("status") == "PASS" and selected
                        and selected.get("kind") == "existing-function"
                        and selected.get("access") == "read-only"):
                    return dict(status="AVAILABLE", operation=op, capability=selected,
                                capability_resolution=capability_resolution, next=execute_next(op))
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
            job["next"] = (f"No registered procedure has the operation {op}. The search for one did not end: "
                           "resolve catalogue access and retry this request")
        else:
            _, snapshot = registry.snapshot_for(state, op, revision)
            contract = snapshot["contract"]
    job["revision"] = revision
    evidence_contract_digest = digest(contract)
    job["evidence_contract_digest"] = evidence_contract_digest
    retry_valid = False
    try:
        if revision is not None:
            procedure.require_protocol(store, state, revision, snapshot, request)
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
                pins.extend(dict(row, same_request=True) for row in prior_evidence(retry_receipt))
                # Keep the last valid receipt available if inventory or another
                # evidence read fails before evidence() returns a replacement.
                job["evidence"] = retry_receipt.get("evidence", {})
                job["evidence_receipt_digest"] = digest(job["evidence"])
            job["evidence"] = evidence(
                dict(contract, prior_evidence=pins, prior_lookups=prior_lookups),
                data, project=store.project, store=store, procedure_revision=revision,
                **({"functional_context": functional}
                   if functional.get("questions") or functional.get("question_coverage") else {}),
            )
            if functional.get("question_coverage"):
                record_functional_question_coverage(functional, job["evidence"])
                job["functional_context"] = functional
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
                        "status", "attempts", "rejected", "reason", "next_lookup", "phases_incomplete",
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
            require(revision is not None and not evidence_needed(contract) or not job["evidence"].get("catalog_gaps"),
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
                if search.get("inventory_coverage"):
                    job["knowledge_gaps"].append(search["inventory_coverage"])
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
            if job["next"].startswith("curate the missing source for "):
                job["next"] += ". eng_sk_procedure find GOAL searches the stored procedures by their goal"
            job["next"] = (f"No registered procedure has the operation {op}. eng_sk stage registers one. Registered operations: "
                           f"{', '.join(job['available']) or 'none'}. Next step of the search: " + job["next"])
            if job["repetitions"] > 1:
                job["next"] += (
                    ". Compare candidate scripts and extend a matching contract or stage a new one"
                )
            raise ValueError(
                f"{op}: register or extend a reviewed helper before creating another"
            )
        job.update(evidence_digest=required_pins(contract, job["evidence"]), evidence_pins=2)
        if later := source_state(contract, job["evidence"]):
            job["source_state"] = later
        require(
            encode(contract["conditions"]) == encode(effective_conditions),
            "check units, frames and source applicability",
        )
        for key, value in contract.get("require_input", {}).items():
            require(
                encode(registry.field(data, key)) == encode(value),
                f"inapplicable input {key}",
            )
        registry.check_input(contract, data)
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
        full_route = job.pop("route", None)
        if full_route is not None:
            # The jobs of one role hold the same skill text. The journal keeps it one time.
            job["route_digest"] = digest(full_route)
            state.setdefault("route_texts", {})[job["route_digest"]] = full_route
        if job["status"] == "PENDING":
            route(contract["role"], "local-retrieval", store=store, state=state)
            components.require_reader(store, state, op, reviewed=bool(contract.get("cad_reader")))
            check(store, state, job, dispatch=False)
            comparison = compare_reuse_candidates(store, state, job)
            projection = conflict_projection(store, state, job, comparison, write=True)
            if projection and projection["decision_required"] and not request.get("recheck"):
                job.update(status="CONFLICT", gap="receipt conflict requires an owner decision",
                           receipt_conflict=projection)
            if request.get("recheck"):
                reused = None
            elif projection:
                reused = selected_conflict_receipt(comparison, projection)
                if reused is None and not projection["decision_required"]:
                    reused = next((row for row in comparison["candidates"]
                                   if digest(_receipt_outcome(row)) == digest(projection["selected_outcome"])), None)
            else:
                reused = next((row for row in reversed(comparison["candidates"])
                               if ordinary_reuse_receipt(row)), None)
            if reused:
                check(store, state, job)
            if reused:
                job.update(status=reused["status"], reuse=dict(id=reused["request_id"], digest=digest(reused)))
                if projection:
                    job["receipt_conflict"] = projection
            elif "output_path" in request:
                if stale := stale_output(store, request):
                    job.update(status="BLOCKED", gap=stale)
        if job["status"] == "PENDING" and authority:
            stage_ready(state, job)
        old = state["jobs"].get(ident)
        if old is not None:
            require_same_request(store, old, op, request)
            if old["status"] != "BLOCKED":
                old["functional_context"] = functional
                return observed_reply(old)
        if job["status"] == "BLOCKED":
            job = persist_prepare_blocked(store, state, job, old)
        else:
            if old and old.get("operation_incident_refs"):
                job["operation_incident_refs"] = dict(old["operation_incident_refs"])
            if old and old.get("failed_attempts"):
                job["failed_attempts"] = old["failed_attempts"]
            state["jobs"][ident] = job
            if job.get("reuse"):
                choose_receipt(store, state, job, reused, PROJECT_CHOICE if projection else SAME_PINS, projection=projection)
    reply = dict(job, functional_context=functional)
    if full_route is not None:
        reply["route"] = full_route
    if job.get("reuse"):
        reply["receipt"] = reused
    return observed_reply(reply)


def job_route(state, job):
    """The route of a job. A new job names it by its digest, and an old job holds its complete text."""
    return job.get("route") or state.get("route_texts", {}).get(job.get("route_digest")) or {}


def route_difference(job, old, new):
    """Name each file and each value that differs between the route of a preparation and the present route."""
    if digest(old) != job.get("route_digest", digest(job.get("route"))) or not old:
        return "the journal holds no route text of the preparation, so the changed file is unknown"
    paths = {row["id"]: row["path"] for row in package.manifest()["components"] if "path" in row}
    before, after = old.get("skill_digests", {}), new["skill_digests"]
    rows = [paths.get(name, name) for name in {**before, **after} if before.get(name) != after.get(name)]
    texts = old.get("route", {}), new["route"]
    if texts[0].get("profile") != texts[1].get("profile"):
        rows.append(paths.get(new["route"]["role"], "the profile"))
    if rows:
        return f"{', '.join(rows)} {'differ' if len(rows) > 1 else 'differs'} from the preparation"
    if old.get("version") != new["version"]:
        return f"the preparation used package version {old.get('version', '(not stated)')}, and the present version is {new['version']}"
    names = [name for name in {**texts[0], **texts[1]} if texts[0].get(name) != texts[1].get(name)]
    return f"the route field {', '.join(names)} differs from the preparation" if names else "the changed part of the route is unknown"


def check(store, state, job, *, dispatch=True, observations=None):
    from . import procedure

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
    procedure.require_protocol(store, state, job["revision"], snapshot, job["request"])
    components.require_reader(store, state, job["operation"], reviewed=bool(snapshot["contract"].get("cad_reader")))
    current = route(snapshot["contract"]["role"], "local-retrieval", store=store, state=state)
    prepared, old = job.get("route_digest", digest(job.get("route"))), job_route(state, job)
    # The route guides the preparation of a request. No procedure reads it, so a verified result does not depend on it.
    if prepared != digest(current) and not (job["status"] == "VERIFIED" and digest(old) == prepared):
        raise ValueError(f"route changed: {route_difference(job, old, current)}. "
                         "Send the same request with a new request ID")
    if job.get("execution_key"):
        require(job["execution_key"] == execution_key(job, snapshot), "prepared comparison or evidence pins changed")
    return snapshot


def current_route(state, record):
    """The active route record of the project case that a route record serves."""
    return state["decision_routes"].get(state["decision_active"].get(record["family"]))


def case_change(store, route):
    """Return what differs between the project case and the case of its active route, or None."""
    if not route or not route.get("case"):
        return None
    try:
        request = project_record(store, route["case"])
        if digest(request) == route.get("case_digest"):
            return None
        fields = route.get("case_fields")
        return dict(unknown=True, reason="current project case changed", path=route["case"],
                    case_fields=changed_names(fields, case_fields(request)) if fields else None)
    except (AttributeError, OSError, TypeError, ValueError):
        return dict(unknown=True, reason="current project case unreadable", path=route["case"], case_fields=None)


def stage_receipt(state, ref):
    """Return the stored result of a stage, its authorization event and its request."""
    complete = state["stage_results"].get(digest(ref))
    event = state["decision_events"].get(complete["authorization"]) if complete else None
    return complete, event, state["jobs"].get((event or {}).get("record", {}).get("request_id")) or {}


def receipt_changes(store, state, policy, ref):
    """Compare the stored result of a stage with its authorization, the active method and the project policy."""
    events = stage_events(state, ref)
    if any(event["record"]["disposition"] == "stop" for event in events):
        return [dict(reason="stage stopped")]
    complete, authorization, job = stage_receipt(state, ref)
    if not complete:
        return []
    changes = []
    if not authorization or not authorization_is_current(events, authorization):
        changes.append(dict(reason="authorization withdrawn, stopped or replaced"))
    if job.get("revision") and job["revision"] != state["active"].get(job["operation"]):
        changes.append(dict(reason="active method revision changed", method_revision=job["revision"],
                            observed_method=state["active"].get(job["operation"])))
    if job.get("policy_revision") and job["policy_revision"] != operation_policy(policy):
        changes.append(dict(reason="project policy changed"))
    return changes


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
            subjects = open_prerequisites(check_stage(
                store, state, control, route, successor, route["route"]["scope"], observations=observations))
            found = dict(open_subjects=subjects) if subjects else {}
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
                                blockers=blocked, **found,
                                unchecked=[row["id"] for row in successors[successors.index(successor) + 1:]])
                if record["disposition"] == "ready" and not successor.get("operation"):
                    return dict(status="READY", stage=successor["id"], decision=record["event_id"],
                                scope=record["scope"], blockers=blocked, **found,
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
        observations["stage_control"] = "current stage permission unavailable"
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
        return affected_stages(route, signed_evidence_pins, changes, impacts)
    # Enrich a private copy from this authorized job's integrity-checked evidence receipt.
    route_view = stage_evidence_for_job(dict(route=route, evidence=signed_evidence_pins), job)
    evidence_pins = route_view["evidence"]
    current = current_route(state, record)
    if not current:
        changes.extend(dict(stage_id=stage["id"], unknown=True, reason="current route unavailable") for stage in route["stages"])
    elif current["key"] != record["key"]:
        changes.extend(route_changes(state, record, current))
    changed_case = case_change(store, current)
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
        changes.extend(dict(row, stage_id=stage["id"]) for row in receipt_changes(
            store, state, policy, dict(identity(ref), stage_id=stage["id"])))
        if changed_case:
            changes.append({"stage_id": stage["id"], **{key: value for key, value in changed_case.items() if key != "path"},
                            "resource_key": changed_case["path"]})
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


def cause_names(cause, record, stage):
    """Name the direct dependencies of a stage that a cause of an open comparison concerns."""
    if "input_name" in cause:
        return [f"input.{cause['input_name']}"] if cause["input_name"] in stage_inputs(record["route"], stage) else []
    if "stage_id" in cause:
        return [] if cause["stage_id"] != stage["id"] else ["case"] if "case_fields" in cause else cause.get("parts") or ["route"]
    keys = [key for key in ("path",) if key in cause] or [key for key in ("kb", "id") if key in cause]
    return [f"evidence.{name}" for name in sorted(common_observations(record["route"]) | set(stage["required_observations"]))
            if keys and all(record["evidence"].get(name, {}).get(key) == cause[key] for key in keys)]


def waiting_result(store, state, ref, current, revision, pins):
    """Return the request whose result an authorized request with equal input gets for a stage without a result, or None.

    `ref` names the stage in the active route record `current`. `revision` is its active procedure. `pins` gives the known
    result of each stage.
    """
    stages = {row["id"]: row for row in current["route"]["stages"]}
    needs = stage_graph(stages, [ref["stage_id"]]).keys() - {ref["stage_id"]}
    if revision not in state["stages"] or not needs <= pins.keys():
        return None
    policy = operation_policy(resolve(store, state))
    earlier = [row["route"] for row in state["decision_routes"].values()
               if row["family"] == current["family"] and row["route"]["id"] == ref["route_id"] and row["key"] != current["key"]]
    for route in sorted(earlier, key=lambda row: row["revision"], reverse=True):
        _, _, stored = stage_receipt(state, dict(ref, route_revision=route["revision"], artifact_revision=route["artifact_revision"]))
        if not stored.get("revision"):
            continue
        job = dict(stored, revision=revision, policy_revision=policy,
                   stage_ref=dict(stored["stage_ref"], route_revision=ref["route_revision"]))
        if found := carried_result(store, state, job, state["stages"][revision], needed={name: pins[name] for name in needs}):
            return found
    return None


def waiting_request(store, state, ref):
    """Return the text of a stage request without a final result, or None. A new request can repeat its effect."""
    for job in state["jobs"].values():
        stated = job.get("stage_ref") or {}
        if all(stated.get(key) == value for key, value in ref.items()) and (
                job.get("status") in {*UNFINISHED_STATUSES, OLD_WAITING_STATUS} or request_effects(store, state, job["request_id"])):
            return f"the request {job['request_id']} has no final result, its status is {job.get('status')}"
    return None


def stage_view(store, state, job, *, observations=None):
    """Give each stage of the route of a request one time: affected with its next action, or unaffected with its result."""
    observations = {} if observations is None else observations
    impact, ref = stage_observed_impact(store, state, job, observations=observations), job.get("stage_ref")
    if not ref:
        return dict(impact=impact)
    record = state["decision_routes"].get(digest([ref["route_id"], ref["route_revision"]]))
    current = current_route(state, record) if record else None
    coverage = dict(information="INCOMPLETE", missing=[], rerun=[], retained=[], route=dict(
        route_id=ref["route_id"], route_revision=ref["route_revision"],
        current_route_revision=current["route"]["revision"] if current else None))
    if not record:
        coverage["missing"] = [dict(stage=row["stage"], name="route", reason=row["reason"]) for row in impact]
        return dict(impact=[dict(row, result=None, next="choose") for row in impact], unaffected=[], impact_coverage=coverage)
    replaced = not current or current["key"] != record["key"]
    affected = {row["stage"]: row for row in impact}
    rows, unaffected, missing = [], [], []
    # A changed input or a changed record needs a new route revision. A changed method or policy needs none.
    revised = replaced or any("stage_id" not in cause for row in impact for cause in row["causes"])
    stages = {row["id"]: row for row in record["route"]["stages"]}
    present = {row["id"]: row for row in current["route"]["stages"]} if current else stages
    pins = {}  # the result that each stage has or gets in the active route revision, when it is known
    for name, stage in stage_graph(stages, list(stages)).items():
        operation = stage.get("operation", stage["method"])
        known = operation in state["active"] or "operation" in stage
        complete, _, stored = stage_receipt(state, dict(identity(ref), stage_id=name))
        if not complete and replaced and current and name not in affected:
            complete, _, stored = stage_receipt(state, dict(
                identity(ref), stage_id=name, route_id=current["route"]["id"], route_revision=current["route"]["revision"],
                artifact_revision=current["route"]["artifact_revision"]))
        result = complete and dict(request_id=stored.get("request_id"), result_digest=complete["result_digest"],
                                   engineering_verdict=complete.get("engineering_verdict"))
        inputs = [f"input.{key}" for key in stage_inputs(record["route"], stage)]
        evidence = [f"evidence.{key}" for key in sorted(common_observations(record["route"]) | set(stage["required_observations"]))]
        gaps = {}
        if not (inputs or evidence or stage["prerequisites"]):
            gaps["dependencies"] = "the stage states no input version, no evidence and no prerequisite"
        if complete and stored.get("runner", "local") == "local":
            gaps.update({key: f"the stored result names no revision of its {key}"
                         for key, field in (("method", "revision"), ("policy", "policy_revision")) if not stored.get(field)})
        if "stage_control" in observations:
            gaps["permission"] = observations["stage_control"]
        if replaced and current and None in (record.get("case_fields"), current.get("case_fields")):
            gaps["conditions"] = "a route record of an earlier version holds no digest of the case conditions"
        if name in affected:
            row = affected[name]
            for cause in row["causes"]:
                if cause.get("unknown"):
                    gaps.update(dict.fromkeys(cause_names(cause, record, stage), cause.get("reason") or row["reason"]))
            if row["status"] == "UNKNOWN" and not gaps and not any(affected[key]["status"] == "UNKNOWN" for key in row["predecessors"]):
                gaps["impact"] = row["reason"]
            action = ("choose" if any("case_fields" in cause for cause in row["causes"]) else "none" if name not in present
                      else "run" if known else "review")
            rows.append(dict(row, result=result, next=action))
            if action == "run":
                coverage["rerun"].append(name)
        else:
            contract = (state["stages"].get(state["active"].get(operation)) or {}).get("contract") or {}
            carried = waiting = None
            if not complete:
                target = dict(identity(ref), stage_id=name, route_id=current["route"]["id"], route_revision=current["route"]["revision"],
                              artifact_revision=current["route"]["artifact_revision"])
                waiting = waiting_request(store, state, target)
                if waiting:
                    gaps["result"] = waiting
                elif carried := waiting_result(store, state, target, current, state["active"].get(operation), pins):
                    stored = carried
                    result = dict(request_id=carried["request_id"], result_digest=carried["output_digest"],
                                  engineering_verdict=stage_verdict([carried.get("engineering_verdict")]))
            serves = carried or (
                stored.get("revision") and contract.get("calculation") and current and current["route"]["id"] == ref["route_id"]
                and {row["output_digest"] for row in equal_stage_results(store, state, stored, contract, current)}
                == {complete["result_digest"]})
            reuse = "retained" if serves else "runs_again" if complete else "no_result"
            compared = [*inputs, *evidence, *(key for key, field in (("method", "revision"), ("policy", "policy_revision"))
                                              if stored.get(field)), *(["route"] if replaced or carried else [])]
            if "stage_control" in observations:
                compared = []
            unaffected.append(dict(stage=name, compared=compared, result=result, reuse=reuse, reason=(
                "each compared part is equal, and no prerequisite is affected" if compared else
                "no record names a changed part of this stage, and no prerequisite is affected")))
            if reuse == "retained":
                coverage["retained"].append(name)
            elif reuse == "runs_again" and revised or reuse == "no_result" and known and not waiting:
                coverage["rerun"].append(name)
            if reuse == "retained" or complete and not revised:
                pins[name] = [result["result_digest"], result["engineering_verdict"]]
            elif not (complete or known):
                pins[name] = None  # a stage without an operation gives a decision and no stored result
        missing += [dict(stage=name, name=key, reason=reason) for key, reason in gaps.items()]
    coverage.update(information="INCOMPLETE" if missing else "COMPLETE", missing=missing)
    return dict(impact=rows, unaffected=unaffected, impact_coverage=coverage)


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
                            or following > expected_total or not isinstance(page.get("snapshot"), str)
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


def rejected_control(job):
    """The next action for a verified request whose recorded engineering verdict rejects the result, or None."""
    if job.get("status") != "VERIFIED" or not rejected_result(job):
        return None
    return dict(action="read the rejected result and authorize a correction", request_id=job.get("request_id"),
                reason="The recorded engineering verdict is FAIL.")


def output_control(job):
    """The next action for a prepared output whose file is in no state that a resume can finish."""
    ident, reading = job["request_id"], job["output_reading"]
    return dict(action="read the output file. Then give it one content that the request knows, or cancel the request",
                reason=reading["reason"], output_reading=reading,
                available_commands=[shlex.join(["eng_sk", "cancel", ident]), shlex.join(["eng_sk", "resume", ident])],
                next=output_next(job))


def recorded_task_control(job):
    """Describe recovery from recorded evidence without performing a lookup."""
    status = job.get("status")
    if job.get("open_effects"):
        return dict(action="read the target of each open effect, then send the reading",
                    reason=effects_gap(job["open_effects"]), open_effects=job["open_effects"],
                    next=" ".join(dict.fromkeys(row["next"] for row in job["open_effects"])),
                    available_commands=[shlex.join(["eng_sk", "cancel", job["request_id"]])] if status == "HANDED_OFF" else [])
    guard = job.get("guard")
    if guard:
        return dict(command="eng_sk decide", action="resolve the recorded authority or decision gap",
                    reason="The recorded stage authority or decision is unavailable.",
                    recovery_reference=guard.get("recovery_reference"))
    if status == "VERIFIED":
        return rejected_control(job) or job.get("next_stage") or dict(
            status=status, action="read the recorded result for the decision")
    if status == "PENDING":
        return dict(command=f'eng_sk cancel {job["request_id"]}', action="cancel prepared request")
    if status == "CANCELLED" and job.get("published_output"):
        return dict(status=status, action="read the file that the request published before its cancellation",
                    published_output=job["published_output"])
    if status in {"CLAIMED", "HANDED_OFF"}:
        return dict(action="reconcile the active operation with its original request ID",
                    available_commands=[f'eng_sk cancel {job["request_id"]}'])
    if result_waits(job):
        return dict(command=f'eng_sk resume {job["request_id"]}', action="finish the kept result after the owner decision",
                    reason=job.get("gap") or "The result waits for a decision of the owner.",
                    open_subjects=job.get("level_hold") or [])
    if status in {"INTERRUPTED", "FAILED"} and prepared_output(job) and (
            job.get("output_reading") or {}).get("state") in OUTPUT_HELD:
        return output_control(job)
    if status == "INTERRUPTED" or status == "QUARANTINED" and can_resume(job):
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
        reason = safe_failure(ValueError(recorded_reason))["reason"] if recorded_reason else NO_CAUSE
        return dict(action="identify the recorded missing observation or responsible decision",
                    reason=reason, affected_input=job.get("operation"),
                    recovery_reference=dict(request_id=job.get("request_id"), field="gap"))
    return dict(status=status)


def task_control(store, state, job, *, observations=None):
    observations = {} if observations is None else observations
    status = job.get("status")
    if status == "VERIFIED":
        return rejected_control(job) or stage_next(store, state, job, observations=observations)
    if opened := request_effects(store, state, job["request_id"]):
        return recorded_task_control(dict(job, open_effects=opened))
    job = with_output_reading(store, job)
    if status == "CLAIMED" and job.get("runner", "local") == "local":
        claimed = claim_reply(store, job)
        return dict(action="the state of the process that claimed the request", reason=claimed["gap"],
                    **{key: claimed[key] for key in ("claim_state", "available_commands", "next") if key in claimed})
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


def conflict_gap(projection):
    """The open point of a receipt conflict as one sentence: the fields, the receipts and what decides."""
    sources = "; ".join(", ".join(str(row.get("id")) for row in item.get("sources", []))
                        for item in projection.get("alternatives", []))
    fields = ", ".join(projection.get("differing_fields") or []) or "the result"
    text = f"The receipts disagree on {fields}: {sources}."
    if projection.get("decision_required"):
        return text + " No decision of the owner selects one."
    return text + f" The owner limits the use of the selected result to the level {projection.get('permitted_endpoint')}."


def dependency_gap(job):
    names = ", ".join(sorted({str(row.get("request_id")) for row in job.get("provisional_dependencies", [])}))
    return f"The result uses the request {names}. The receipts of that request disagree, and the owner decision is open."


def hold_result(store, state, job, snapshot, output, checks):
    """Keep a computed result when a level of the owner holds it. The reply shows the value and names each open point."""
    held = level_holds(store, state, job, output)
    if not held:
        return False
    keep_waiting(job, snapshot, output, checks, " ".join(row["reason"] for row in held), level_hold=held)
    return True


def finish_local(store, state, job, snapshot, output, checks):
    candidate = dict(job, status="VERIFIED", result=output, checks=checks,
                     output_digest=digest(output))
    projection = conflict_projection(
        store, state, candidate,
        compare_reuse_candidates(store, state, job, current_candidate=candidate),
        write=True,
    )
    if projection is not None:
        selected = projection.get("selected_outcome")
        if conflict_is_provisional(projection) or selected is None or digest(selected) != digest(_receipt_outcome(candidate)):
            keep_waiting(job, snapshot, output, checks, conflict_gap(projection), status="CONFLICT",
                         receipt_conflict=projection)
            return
        job["receipt_conflict"] = projection
        choose_receipt(store, state, job, candidate, PROJECT_CHOICE, projection=projection)
    if job.get("provisional_dependencies"):
        keep_waiting(job, snapshot, output, checks, dependency_gap(job))
        return
    if "publication" not in job and hold_result(store, state, job, snapshot, output, checks):
        return
    job.update(
        status="VERIFIED", completed=time.time(), result=output, checks=checks,
        output_digest=digest(output),
        elapsed_s=time.time() - job["started"], **contract_limits(snapshot["contract"]),
    )
    for name in ("gap", "technical_status", "level_hold"):
        job.pop(name, None)
    if "publication" in job:
        job["publication"]["status"] = "PUBLISHED"
    record_stage_result(
        state, job.get("stage_ref"), job["output_digest"],
        purpose_verdict(output["result"]["purposes"]) if output.get("operation") == "purpose"
        else output.get("engineering_verdict"),
    )
    job["next_stage"] = stage_next(store, state, job)
    operation_incident(
        store, job, "VERIFIED", output_digest=job["output_digest"],
        expected="VERIFIED", actual="VERIFIED", elapsed_s=job.get("elapsed_s"),
        # A reused calculation names its source, because this attempt runs no procedure check.
        reused_from=job.get("calculation_record", {}).get("reused_from", {}).get("request_id"),
        **operation_goal_fields(store, state, job["request_id"]),
    )
    remember_verified_result(store, state, job)


OUTPUT_HELD = {"CHANGED", "ABSENT", "UNKNOWN"}


def prepared_output(job):
    """True for a request whose journal holds an output that no record calls published."""
    return (job.get("publication") or {}).get("status") == "PREPARED"


def output_candidate(path, receipt):
    """The prepared file of a publication when it is intact, or None."""
    try:
        candidate = path.with_name(receipt["candidate"])
        return candidate if publication_matches(candidate, receipt) else None
    except (KeyError, OSError):
        return None


def output_reading(store, job):
    """Compare the output file with the prepared publication. It writes nothing and names the fact that is absent."""
    receipt = job["publication"]
    name, expected, previous = receipt["target"], receipt["digest"], receipt.get("previous_digest")
    shown = dict(target=name, state="UNKNOWN", expected_digest=expected, previous_digest=previous, found_digest=None)
    try:
        path = target(store, name)
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            found = None
        else:
            try:
                require(stat.S_ISREG(os.fstat(fd).st_mode), "the path is no regular file")
                with os.fdopen(fd, "rb", closefd=False) as stream:
                    found = digest(stream.read())
            finally:
                os.close(fd)
    except (OSError, ValueError) as error:
        cause = type(error).__name__ if isinstance(error, OSError) else str(error)
        return dict(shown, reason=f"The launcher cannot read the file {name}: {cause}. Its content is unknown.")
    candidate = output_candidate(path, receipt)
    shown["prepared_file"] = "COMPLETE" if candidate else "ABSENT"
    if found == expected:
        return dict(shown, state="PUBLISHED", found_digest=found, reason=f"The file {name} holds the output of this request.")
    if candidate and found == previous:
        return dict(shown, state="READY", found_digest=found,
                    reason=f"The file {name} has its earlier state, and the prepared output is complete.")
    published = ("This request did not publish its output." if candidate else
                 "No record states that this request published its output before the change.")
    if found is None:
        return dict(shown, state="ABSENT", reason=f"The file {name} does not exist. {published}")
    return dict(shown, state="CHANGED", found_digest=found,
                reason=f"The file {name} does not hold the output of this request. {published}")


def output_next(job):
    """The two ways out of a prepared output that a resume cannot finish."""
    ident, reading = job["request_id"], job["output_reading"]
    earlier = "" if reading.get("prepared_file") != "COMPLETE" else (
        " or of previous_digest" if reading["previous_digest"] else ", and when the file does not exist")
    return (f"Read {reading['target']}. eng_sk resume {ident} finishes the request when the file holds the content of "
            f"expected_digest{earlier}. eng_sk cancel {ident} ends the request. A new request then needs the digest of the present "
            "file as previous_digest.")


def hold_output(job, reading):
    """Keep a prepared output whose target is in another state. The launcher writes nothing and runs nothing."""
    job.update(status="INTERRUPTED", output_reading=reading, gap=reading["reason"])
    for name in ("technical_status", "level_hold"):
        job.pop(name, None)
    return dict(job, next=output_next(job))


def with_output_reading(store, job):
    """Add the present state of the output file to a request with a prepared output."""
    return dict(job, output_reading=output_reading(store, job)) if prepared_output(job) else job


def reconcile_local_publication(store, state, job, snapshot, *, resumed=False):
    """Publish the prepared output. A resumed request reads its target first and writes only on the state READY."""
    require_goal_request_guard(store, state, job)
    require_original_goal_consumer(store, state, job, job.get("claim_goal_revisions"), "claim")
    receipt = job["publication"]
    if "output" in receipt and hold_result(store, state, job, snapshot, receipt["output"], receipt["checks"]):
        return job
    request = job["request"]
    if job.get("provisional_dependencies"):
        keep_waiting(job, snapshot, receipt["output"], receipt["checks"], dependency_gap(job))
        return job
    candidate = dict(job, status="VERIFIED", result=receipt["output"],
                     checks=receipt["checks"], output_digest=digest(receipt["output"]))
    projection = conflict_projection(
        store, state, candidate,
        compare_reuse_candidates(store, state, job, current_candidate=candidate),
        write=True,
    )
    if projection is not None:
        selected = projection.get("selected_outcome")
        if conflict_is_provisional(projection) or selected is None or digest(selected) != digest(_receipt_outcome(candidate)):
            keep_waiting(job, snapshot, receipt["output"], receipt["checks"],
                         conflict_gap(projection) + " The output is not published.", status="CONFLICT",
                         receipt_conflict=projection)
            return job
    require(receipt["request_fingerprint"] == job["fingerprint"]
            and receipt["claim"] == job["claim"] and receipt["target"] == request["output_path"]
            and receipt["digest"] == digest(receipt["output"])
            and receipt["previous_digest"] == request.get("previous_digest"),
            "prepared publication identity changed")
    reading = output_reading(store, job) if resumed else {}
    if reading.get("state") in OUTPUT_HELD:
        return hold_output(job, reading)
    path, current = output_state(store, request)
    if reading.get("state") == "PUBLISHED" and not publication_matches(path, receipt):
        # Another file with equal bytes stands at the target. The launcher did not create it.
        require(current == receipt["digest"], "output changed after preparation")
        receipt["disposition"] = "MATCHED_EXISTING"
        if candidate := output_candidate(path, receipt):
            candidate.unlink()
    elif not publication_matches(path, receipt):
        require(current == receipt["previous_digest"], "output changed after preparation")
        publish_candidate(path, receipt)
    require(receipt.get("disposition") or publication_matches(path, receipt), "published output identity or digest differs")
    job.pop("output_reading", None)
    output, checks = receipt.pop("output"), receipt.pop("checks")
    finish_local(store, state, job, snapshot, output, checks)
    return job


def can_resume(job):
    """Accept a transient failure, or a quarantine that only a failed journal write caused."""
    return (job.get("status") in {"INTERRUPTED", "FAILED"}
            or job.get("status") == "QUARANTINED" and job.get("quarantine_cause") == "journal_write")


def require_goal_guard(state, guard, request_id):
    if not guard:
        return
    require(type(guard) in (tuple, list) and len(guard) in {2, 4}, "invalid goal guard")
    goal_id, revision = guard[:2]
    goal = state.get("decision_goals", {}).get(goal_id, {})
    require(goal.get("status") == "ACTIVE" and goal.get("revision") == revision,
            "goal changed or withdrawn")
    if len(guard) == 2:
        return
    authorization_id, authorization_digest = guard[2:]
    job = state.get("jobs", {}).get(request_id, {})
    ref = job.get("stage_ref") or {}
    require(ref.get("authorization_event_id") == authorization_id,
            "goal request authority changed")
    if authorization_id is None:
        return
    event = state.get("decision_events", {}).get(authorization_id)
    require(event is not None and digest(event) == authorization_digest,
            "goal request authority changed")
    require(authorization_is_current(stage_events(state, identity(ref)), event),
            "goal request stage authority was withdrawn or superseded")


def goal_request_guard(store, state, job, *, goal_guard=None):
    """Reject unsafe shared requests against every current owning goal."""
    from . import disclosure

    request_id = job.get("request_id")
    if reason := disclosure.effect_gap(store, state, request_id):
        return [dict(reason=reason)]
    stage_ref = job.get("stage_ref") or {}
    scope = job_recall_scope(job)
    blockers, unavailable = [], []
    named, admitted = False, False
    for goal in sorted(state.get("decision_goals", {}).values(), key=lambda row: row.get("goal_id", "")):
        if (goal.get("status") not in {"ACTIVE", "STOPPED", "SUSPENDED"} or goal.get("session") != store.session
                or goal.get("project") != store.key or goal.get("actor") != store.actor):
            continue
        refs = [row for row in goal.get("request_refs", ()) if row.get("request_id") == request_id]
        if not refs:
            continue
        named = True
        if goal["status"] in {"STOPPED", "SUSPENDED"}:
            unavailable.append(dict(goal_id=goal["goal_id"], reason=f"the goal is {goal['status'].lower()}"))
            continue
        if len(refs) != 1:
            unavailable.append(dict(goal_id=goal["goal_id"], reason="goal has duplicate request references"))
            continue
        ref = refs[0]
        if not goal_request_pin_matches(ref, job):
            unavailable.append(dict(goal_id=goal["goal_id"], reason="goal request reference differs from the prepared request"))
            continue
        # The direct and shared paths can enter here without traversing the goal scheduler.
        choices = [item for item in goal.get("decision_choices", []) if request_id in item["request_ids"]]
        if choices:
            excluded, _, issues = _goal_choice_selection(
                store, dict(goal, decision_choices=choices), goal["request_refs"], state["jobs"], state)
            if issues or request_id in excluded:
                issue = issues[0] if issues else dict(choice_id=choices[0]["id"],
                                                      reason="goal choice excludes this request")
                blockers.append(dict(goal_id=goal["goal_id"], **issue))
                continue
        permission = decision_goal_eligibility(
            store, state, goal["goal_id"], request_id=request_id, object_id=scope.get("object"),
            stage_id=stage_ref.get("stage_id", ref.get("stage_id")), field=None)
        holding = level_blockers(state, stage_ref, permission)
        blockers.extend(holding)
        admitted |= not holding
    blockers.extend(item for item in unavailable if not admitted or goal_guard and item["goal_id"] == goal_guard[0])
    if not named:
        # A preference of the owner also applies to a request that no goal names.
        blockers += level_blockers(state, stage_ref, owner_level(store, state, job))
    return blockers


def level_blockers(state, stage_ref, permission):
    """The blocker that a level gives before the work starts, or an empty list."""
    row = {key: permission.get(key) for key in ("goal_id", "level", "level_set_by")}
    if not permission.get("eligible"):
        return [dict(row, reason=permission.get("reason", "goal request is not eligible"))]
    endpoint = permission.get("endpoint_stage_id")
    # Without a named endpoint the request ends at its own stage.
    if permission.get("level") != "through_stage" or not endpoint:
        return []
    route_key = digest([stage_ref.get("route_id"), stage_ref.get("route_revision")])
    route_record = state.get("decision_routes", {}).get(route_key)
    stages = {item["id"]: item for item in (route_record or {}).get("route", {}).get("stages", [])}
    if endpoint not in stages or stage_ref.get("stage_id") not in stages:
        return [dict(row, reason="through_stage endpoint is unavailable in the recorded route")]
    try:
        allowed = set(stage_graph(stages, [endpoint]))
    except (KeyError, TypeError, ValueError):
        return [dict(row, reason="through_stage endpoint route is invalid")]
    return [] if stage_ref.get("stage_id") in allowed else [
        dict(row, reason=f"request exceeds through_stage endpoint {endpoint}")]


def owner_level(store, state, job, field=None):
    """The level that a preference of the owner gives to a request without a goal. The default is `through_stage`."""
    scope = job_recall_scope(job)
    preference = decision_preference(store, state, request_id=job.get("request_id"), object_id=scope.get("object"),
                                     stage_id=(job.get("stage_ref") or {}).get("stage_id"), field=field)
    level, by = applied_level({}, preference)
    held = level in {"stop", "ask"}
    return dict(eligible=not held, goal_id=None, level=level, level_set_by=by,
                endpoint_stage_id=(preference or {}).get("endpoint_stage_id") if level == "through_stage" else None,
                reason=(None if not held else "the owner stopped this item" if level == "stop" else
                        "the owner reserved this item for a decision"))


def request_levels(store, state, job, field=None):
    """The level of each active goal that names a request, or the level of the owner preference without a goal."""
    scope = job_recall_scope(job)
    return [decision_goal_eligibility(
        store, state, goal["goal_id"], request_id=job.get("request_id"), object_id=scope.get("object"),
        stage_id=(job.get("stage_ref") or {}).get("stage_id"), field=field)
        for goal in sorted(_request_goals(store, state, job.get("request_id")), key=lambda row: row["goal_id"])
    ] or [owner_level(store, state, job, field)]


def effect_blockers(store, state, job):
    """Each level that holds an effect of another program. A draft publishes nothing, so it starts no such effect."""
    blockers = goal_request_guard(store, state, job)
    if blockers:
        return blockers
    return [dict(goal_id=row["goal_id"], level="draft", level_set_by=row["level_set_by"],
                 reason="the level draft starts no effect outside the launcher")
            for row in request_levels(store, state, job) if row.get("level") == "draft"]


def level_holds(store, state, job, output):
    """Each level that keeps a computed result from its publication: `draft` for the result, `stop` and `ask` for a field."""
    goals = _request_goals(store, state, job.get("request_id"))
    fields = {row.get("field") for goal in goals for row in goal.get("exceptions", [])}
    fields |= {row["scope"].get("field") for row in state.get("decision_preferences", {}).values()}
    held = [dict(goal_id=row["goal_id"], level="draft", level_set_by=row["level_set_by"], field=None,
                 reason="The level draft keeps this result as a draft. The launcher publishes nothing and starts no later stage.")
            for row in request_levels(store, state, job) if row.get("level") == "draft"]
    held += control_record_hold(store, state, job)
    for name in sorted(item for item in fields if isinstance(item, str) and item):
        found = None
        for root in (output, dict(result=output)):
            try:
                found = found or dict(value=registry.field(root, name))
            except (KeyError, TypeError, ValueError):
                pass
        for row in request_levels(store, state, job, name) if found else ():
            if row.get("level") in {"stop", "ask"}:
                held.append(dict(goal_id=row["goal_id"], level=row["level"], level_set_by=row["level_set_by"], field=name,
                                 **found, reason=f"The owner reserved the field {name} for a decision. The result gives "
                                                 f"{json.dumps(found['value'], ensure_ascii=False)}. Nothing is published."))
    return held


def with_level(store, state, job, value):
    """Add the level of the request, who set it and the open points of its result to a reply."""
    rows = [row for row in request_levels(store, state, job) if row.get("level")]
    if not rows:
        return value
    first = min(rows, key=lambda row: LEVELS[row["level"]])
    value = dict(value, level=first["level"], level_set_by=dict(first["level_set_by"], **(
        dict(goal_id=first["goal_id"]) if first["goal_id"] else {})))
    points = [dict(row, text=missing_text(row)) for row in open_points(value.get("receipt") or value)]
    return dict(value, open_points=points) if points and first["level"] != "to_goal" else value


def level_reply(store, state, job, blockers):
    """The reply for a request that a level or a goal holds. The stored job does not change."""
    names = [row["goal_id"] for row in _request_goals(store, state, job["request_id"])]
    reasons = "; ".join(f"{row['goal_id']}: {row['reason']}" if row.get("goal_id") else row["reason"] for row in blockers)
    return with_level(store, state, job, dict(
        job, status="BLOCKED", recorded_status=job.get("status"), gap="the request waits: " + reasons, blockers=blockers,
        **(dict(goal_ids=sorted(names)) if names else {})))


def require_unprotected(conflicts):
    require(not conflicts, "goal-protected artifact write blocked: " + "; ".join(
        f"{item['goal_id']} protects {item['target']} ({item['reason']})" for item in conflicts))


def _release_held_claim(store, state, job, consumers):
    """Use an already admitted draft for a current revision of its same owning goal."""
    original = job.get("claim_goal_revisions") or {}
    if not job.get("level_hold") or not original:
        return original
    history = state.get("goal_revisions", {})
    admitted = {}
    for goal in consumers:
        ident = goal["goal_id"]
        revision = original.get(ident)
        if revision is None:
            continue
        if revision == goal["revision"]:
            admitted[ident] = revision
            continue
        earlier = history.get(ident, {})
        previous = earlier.get(str(revision))
        if (previous and previous["status"] == "ACTIVE"
                and all(previous.get(field) == goal.get(field) for field in
                        ("project", "actor", "session", "route_revision", "artifact_revision", "owner_instruction_ref"))
                and any(goal_request_pin_matches(ref, job) for ref in previous["request_refs"])
                and all(earlier.get(str(version), {}).get("status") == "ACTIVE"
                        for version in range(revision, goal["revision"]))):
            admitted[ident] = goal["revision"]
    if admitted and admitted != original:
        job.setdefault("held_result_origin", dict(claim=job["claim"], goal_revisions=original,
                                                   result_digest=job["output_digest"]))
    return admitted or original


def require_original_goal_consumer(store, state, job, revisions, origin):
    """Keep an in-flight result with the goal revisions that admitted its work."""
    if revisions:
        require(any(revisions.get(goal["goal_id"]) == goal["revision"]
                    for goal in eligible_receipt_goals(store, state, job)),
                f"the effect no longer has an eligible goal revision from its {origin}")


def require_goal_request_guard(store, state, job, *, goal_guard=None):
    blockers = goal_request_guard(store, state, job, goal_guard=goal_guard)
    require(not blockers, "goal execution blocked: " + "; ".join(
        f"{item['goal_id']}: {item['reason']}" if item.get("goal_id") else item["reason"] for item in blockers))
    conflicts = goal_protection.write_conflicts(store, state, job, goal_guard[0] if goal_guard else None)
    require_unprotected(conflicts)
    return conflicts


def held_reuse(store, state, job, reply):
    """Show a reused result as waiting when a level of the owner holds it. The stored receipt does not change."""
    if not job.get("reuse"):
        return reply
    receipt = reply.get("receipt") or state["jobs"].get(job["reuse"]["id"]) or {}
    held = level_holds(store, state, job, receipt["result"]) if receipt.get("status") == "VERIFIED" else []
    return dict(reply, status="INTERRUPTED", technical_status="VERIFIED", level_hold=held,
                gap=" ".join(row["reason"] for row in held)) if held else reply


def run(store, ident, resume=False, via_mcp=False, goal_guard=None):
    """Run one prepared request. The process holds a lock on its claim, so another process can tell a dead run."""
    with store.hold_claims() as take_claim:
        before = store.snapshot()["jobs"].get(ident, {})
        reply = run_claimed(store, ident, take_claim, resume=resume, via_mcp=via_mcp, goal_guard=goal_guard)
    if before.get("status") in {"VERIFIED", "FAILED"}:
        return recorded_evidence(store.snapshot(), before, reply)
    return reply


PROCEDURE_RECORD = ("procedure_messages", "duplicate_fields", "rejected_output", "steps", "failed_step",
                    "calculation_input", "denied", "isolation")


class AuthorityEnded(RuntimeError):
    """The authority of this run changed between two steps. The launcher starts no further step."""

    def __init__(self, reason, status="QUARANTINED"):
        super().__init__(reason)
        self.status = status


def authority_ended(job):
    """Tell that the authority changed during the last run of a job. A later cancellation does not change this fact."""
    last = (job.get("failed_attempts") or [{}])[-1]
    status = last.get("status") if job.get("status") == "CANCELLED" else job.get("status")
    return status == "QUARANTINED" and job.get("quarantine_cause") != "journal_write"


def step_authorization(job, row):
    """Bind the successful permission check to this run, step, inputs, dependencies and result."""
    # The step key covers its files, normalized inputs, output contract and prerequisite digests.
    return digest([job["claim"], job["fingerprint"], job["actor"], job["revision"], job["policy_revision"],
                   job.get("route_digest"), job.get("execution_key"), row["id"], row["request_id"],
                   row["state"], row["needs"], row["key"], row["result_digest"]])


def record_step_authorizations(job, rows):
    """Keep the checks in the same journal transaction as the steps they cover."""
    job["step_authorizations"] = {row["id"]: step_authorization(job, row) for row in rows
                                  if row["state"] in {"verified", "reused"}}


def checked_steps(store, job):
    """Recover only steps that passed a permission check before the run lost authority."""
    receipts = job.get("step_authorizations")
    if not isinstance(receipts, dict) or not receipts:
        return []  # Older quarantined runs have no evidence for individual steps.
    try:
        check_identity(store, job)
    except (ValueError, KeyError, TypeError):
        return []
    checked = {}
    for row in job["steps"]:
        try:
            if (row["id"] in receipts and all(name in checked for name in row["needs"])
                    and receipts[row["id"]] == step_authorization(job, row)
                    and digest(row["result"]) == row["result_digest"]):
                checked[row["id"]] = row
        except (ValueError, KeyError, TypeError):
            continue  # Preserve independent steps when one record is incomplete.
    return list(checked.values())


def step_jobs(store, state):
    """Return the jobs of the caller whose step results can be used again, the newest first."""
    jobs = sorted((job for job in state["jobs"].values() if job.get("steps")), key=lambda job: -(job.get("started") or 0))
    eligible = []
    for job in jobs:
        if not own_job(store, job) or job.get("revision") in state["quarantine"] or rejected_result(job, state):
            continue
        if authority_ended(job):
            steps = checked_steps(store, job)
            if not steps:
                continue
            job = dict(job, steps=steps)
        eligible.append(job)
    return eligible


def stored_steps(jobs):
    """Return a function that gives the stored row of a step key, or None. Two results of one key give None."""
    rows = {}
    for job in jobs:
        for row in job["steps"]:
            if row["state"] == "verified":
                rows.setdefault(row["key"], []).append(row)

    def stored(key):
        found = [row for row in rows.get(key, ()) if digest(row["result"]) == row["result_digest"]]
        return found[0] if len({row["result_digest"] for row in found}) == 1 else None

    return stored


def step_source(store, state, job):
    """Return the stored results that a request can use. A recheck uses none."""
    return stored_steps(() if job["request"].get("recheck") else step_jobs(store, state))


def run_refusal(store, state, job, contract):
    """Return the reason why the launcher refuses to run a prepared request now, or None. A blocked request has its gap."""
    from . import capabilities

    try:
        require("local" in resolve(store, state)["locations"], "local operation disallowed by policy")
        capabilities.require_procedure_skills(store, state, contract)
        if job["status"] == "PENDING":
            check(store, state, job)
    except (ValueError, KeyError, TypeError, OSError) as error:
        return str(error)
    return None


def job_steps(store, state, job):
    """Return the steps of a job, or before its run the steps that a stored result covers. It runs nothing."""
    if job.get("steps"):
        return job["steps"]
    if job.get("reuse"):
        return reused_steps(state["jobs"].get(job["reuse"]["id"], {}))
    snapshot = state["stages"].get(job.get("revision") or state["active"].get(job["operation"]))
    if job["status"] not in {"PENDING", "BLOCKED"} or not snapshot:
        return []
    try:
        if not registry.bound_steps(snapshot["contract"]):
            return []
    except ValueError:
        return []  # An earlier version stored this definition without a check. The catalogue names its defect.
    refusal = run_refusal(store, state, job, snapshot["contract"])
    source = stored_steps(()) if refusal else step_source(store, state, job)
    rows = registry.step_rows(store.key, snapshot, job["request"]["input"], source)
    if refusal:
        return [dict(row, state="withheld", reason=refusal) for row in rows]
    rows = [dict(row, state="reusable" if "result" in row else "to_run") for row in rows]
    return step_differences(state, job, snapshot, rows, () if job["request"].get("recheck") else step_jobs(store, state))


def step_differences(state, job, snapshot, rows, jobs):
    """Name for each step that runs what differs from the newest stored run of the operation."""
    prior = next((row for row in jobs if row["operation"] == job["operation"]), None)
    steps = {step["id"]: step for step in registry.bound_steps(snapshot["contract"])}
    earlier = state["stages"].get(prior["revision"]) if prior else None
    known = {step["id"]: step for step in registry.bound_steps(earlier["contract"])} if earlier else {}
    runs = {row["id"] for row in rows if row["state"] == "to_run"}

    def basis(source, step):
        return [source["host"], step["entry"], step.get("outputs", []), step.get("needs", []), registry.step_files(source, step)]

    def differs(step):
        names = [f"needs.{name}" for name in step.get("needs", []) if name in runs]
        if not earlier:
            return names
        first, second = (registry.step_values(contract, step, row["request"]["input"])
                         or registry.picked(step, row["request"]["input"])
                         for contract, row in ((snapshot["contract"], job), (earlier["contract"], prior)))
        names = [f"input.{name}" for name in changed_names(*({key: digest(value) for key, value in values.items()}
                                                             for values in (second, first)))] + names
        changed = step["id"] not in known or digest(basis(snapshot, step)) != digest(basis(earlier, known[step["id"]]))
        return names + ["procedure"] * changed

    result = []
    for row in rows:
        if row["state"] == "to_run":
            names = differs(steps[row["id"]])
            row = dict(row, differs=names, **({} if names else dict(reason="no stored result")))
        result.append(row)
    return result


def reused_steps(source):
    """Return the steps of another request for a request that reuses its complete result."""
    return [dict(row, state="reused") if row["state"] == "verified" else row for row in source.get("steps", ())]


def effect_unpublished(job):
    """A local worker writes no project file. Without a recorded publication, a run that ended changed nothing."""
    return bool(job.get("runner", "local") == "local" and job.get("effect_handoff") and not job.get("publication"))


def open_effect(state, ident):
    """True while another program can hold an effect of this request."""
    return any(row["request_id"] == ident and row["status"] == "HANDED_OFF" for row in state["stage_handoffs"].values()) or any(
        row["request_id"] == ident and row["status"] in {"SENT", "RESULT"} for row in state["attempts"].values())


def drop_candidate(store, job):
    """Remove the unregistered output candidate of the last claim, and name it in the job."""
    name = (job.get("request") or {}).get("output_path")
    if not name or not job.get("claim") or job.get("publication"):
        return
    if removed := remove_candidate(target(store, name), job["claim"]):
        job["removed_candidate"] = removed


def claim_reply(store, job):
    """Show a claimed request with the state of its process and the commands that apply. The record does not change."""
    state, ident = store.claim_state(job), job["request_id"]
    process = job.get("runner_process") or {}
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(job["started"])) if job.get("started") else None
    recover = shlex.join(["eng_sk", "recover", ident])
    gap = {"RUNNING": f"The process {process.get('pid')} runs this request since {since}.",
           "ENDED": f"The process {process.get('pid')} that ran this request since {since} ended without a result.",
           "UNKNOWN": f"A run claimed this request at {since or 'a time that the record does not give'}. The record names no "
                      "process, so its state is unknown."}[state]
    then = f"eng_sk resume {ident} then runs it again."
    if prepared_output(job) and state != "RUNNING":
        job = with_output_reading(store, job)
        if state == "ENDED":
            gap = (f"The process {process.get('pid')} that ran this request since {since} ended after it prepared the output. "
                   + job["output_reading"]["reason"])
        then = (f"eng_sk resume {ident} then finishes the prepared output without a second run."
                if job["output_reading"]["state"] not in OUTPUT_HELD else output_next(job))
    commands = [shlex.join(["eng_sk", "cancel", ident])] if state != "ENDED" else []
    return dict(job, claim_state=state, gap=gap, available_commands=[*([recover] if state != "RUNNING" else []), *commands],
                **({"next": f"{recover} sets the request to INTERRUPTED. {then}"}
                   if state != "RUNNING" else {}))


def retain_late_output(state, claimed, output, *, reason):
    result_digest = digest(output)
    if any(item.get("claim") == claimed["claim"] and item.get("result_digest") == result_digest
           for item in state["quarantine"]):
        return
    state["quarantine"].append(dict(
        request_id=claimed["request_id"], claim=claimed["claim"], result_digest=result_digest,
        result=output, reason=reason, session=claimed["session"],
        goal_revisions=claimed.get("claim_goal_revisions", {}),
    ))


def run_claimed(store, ident, take_claim, *, resume=False, via_mcp=False, goal_guard=None):
    observations = {}
    with store.transaction() as state:
        require_goal_guard(state, goal_guard, ident)
        job = state["jobs"][ident]
        require(job["session"] == store.session, "different session")
        blockers = goal_request_guard(store, state, job, goal_guard=goal_guard)
        if blockers:
            return level_reply(store, state, job, blockers)
        require_goal_request_guard(store, state, job, goal_guard=goal_guard)
        if via_mcp:
            require(components.effective(store, state, "mcp", components.ACTIONS), "engineering-actions MCP is disabled")
        if job["status"] != "VERIFIED" and request_effects(store, state, ident):
            return with_open_effects(store, state, job)
        comparison = compare_reuse_candidates(store, state, job)
        projection = (None if job.get("cancel_requested")
                      else conflict_projection(store, state, job, comparison, write=True))
        if projection and projection["decision_required"] and not job.get("request", {}).get("recheck"):
            if job.get("status") in {"VERIFIED", "FAILED"} or result_waits(job):
                return dict(job, status="CONFLICT", receipt_conflict=projection,
                            gap="receipt conflict requires an owner decision")
            job.update(status="CONFLICT", gap="receipt conflict requires an owner decision",
                       receipt_conflict=projection)
            return job
        if projection and not (job.get("status") in {"VERIFIED", "FAILED", OLD_WAITING_STATUS} or result_waits(job)) \
                and not job.get("request", {}).get("recheck"):
            selected = selected_conflict_receipt(comparison, projection)
            can_select = (job.get("status") in {"PENDING", "CONFLICT"}
                          or (resume and can_resume(job)))
            if selected is not None and can_select and not job.get("cancel_requested"):
                snapshot = check(store, state, job)
                revalidate(job, snapshot["contract"], project=store.project, store=store)
                selected_status = "VERIFIED" if result_waits(selected) else selected["status"]
                waits = conflict_is_provisional(projection) and selected_status == "VERIFIED"
                job.update(status="CONFLICT" if waits else selected_status,
                           reuse=dict(id=selected["request_id"], digest=digest(selected)),
                           receipt_conflict=projection)
                job.pop("gap", None)
                if waits:
                    job["gap"] = conflict_gap(projection)
                choose_receipt(store, state, job, selected, PROJECT_CHOICE, projection=projection, consumer=goal_guard)
                return dict(job, receipt=selected)
        if projection and (job.get("status") in {"VERIFIED", "FAILED", OLD_WAITING_STATUS} or result_waits(job)):
            if digest(_receipt_outcome(job)) != digest(projection.get("selected_outcome")):
                selected = selected_conflict_receipt(comparison, projection)
                if selected is not None:
                    choose_receipt(store, state, job, selected, PROJECT_CHOICE, projection=projection, consumer=goal_guard)
                    return dict(job, status=selected["status"],
                                reuse=dict(id=selected["request_id"], digest=digest(selected)),
                                receipt=selected, receipt_conflict=projection)
        kept = result_waits(job)
        if kept or job.get("status") in {"CONFLICT", OLD_WAITING_STATUS}:
            if job.get("publication", {}).get("status") == "PREPARED":
                snapshot = check(store, state, job)
                revalidate(job, snapshot["contract"], project=store.project, store=store)
                job["status"] = "CLAIMED"
                return reconcile_local_publication(store, state, job, snapshot, resumed=True)
            if kept:
                # The value exists. The run repeats each check and finishes the kept result without a second worker call.
                if conflict_is_provisional(projection) or job.get("provisional_dependencies"):
                    return job
                if level_holds(store, state, job, job["result"]):
                    snapshot = check(store, state, job)
                    hold_result(store, state, job, snapshot, job["result"], job["checks"])
                    return job
            elif job.get("status") == "CONFLICT":
                job["status"] = "PENDING"
                job.pop("gap", None)
            else:
                return job
        if job.get("reuse"):
            snapshot = check(store, state, job)
            revalidate(job, snapshot["contract"], project=store.project, store=store)
            return held_reuse(store, state, job, reused_result(store, state, job))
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
            if job["status"] == "CLAIMED" and store.claim_state(job) == "RUNNING":
                return claim_reply(store, job)
            if (reading := output_reading(store, job))["state"] == "UNKNOWN":
                return hold_output(job, reading)
            snapshot = check(store, state, job)
            revalidate(job, snapshot["contract"], project=store.project, store=store)
            return reconcile_local_publication(store, state, job, snapshot, resumed=True)
        if job["status"] == "CLAIMED":
            return claim_reply(store, job)
        if job["status"] == "BLOCKED":
            # The recorded gap and next action name the recovery. The caller gets no effect.
            return job
        require(
            job["status"] == "PENDING" or kept
            or (resume and can_resume(job)),
            f"the request cannot run in its current state {job['status']}: {job.get('gap') or 'the record gives no cause'}",
        )
        snapshot = check(store, state, job, observations=observations)
        if job.pop("quarantine_cause", None):
            # The journal holds no publication of that run, so the same request can hand off again.
            job.pop("effect_handoff", None)
        elif not kept and effect_unpublished(job):
            job.pop("effect_handoff")
        if job.get("stable_failure") and job["status"] == "FAILED":
            revalidate(job, snapshot["contract"], project=store.project, store=store)
            return job
        if job.get("execution_key") and not kept and not job["request"].get("recheck"):
            prior = next((row for row in reversed(comparison.get("candidates", []))
                          if ordinary_reuse_receipt(row)), None)
            if prior is not None and prior["request_id"] != ident:
                revalidate(job, snapshot["contract"], project=store.project, store=store)
                job.update(status=prior["status"], reuse=dict(id=prior["request_id"], digest=digest(prior)))
                choose_receipt(store, state, job, prior, SAME_PINS, consumer=goal_guard)
                return held_reuse(store, state, job, reused_result(store, state, job))
        calculation_result = (None if kept or job["request"].get("recheck") or job.get("effect_handoff")
                              else calculation_source(store, state, job, snapshot,
                                                      observations=observations))
        if calculation_result and calculation_result["conflict"]:
            job.update(status="CONFLICT", gap="identical calculation basis has conflicting verified results",
                       calculation_candidates=[dict(request_id=row["request_id"],
                                                    output_digest=row["output_digest"])
                                               for row in calculation_result["candidates"]])
            state["jobs"][ident] = job
            return job
        prior_calculation = calculation_result and calculation_result["source"]
        carried = None
        if prior_calculation is None and calculation_result:
            prior_calculation = carried = carried_result(store, state, job, snapshot)
        if prior_calculation is not None:
            revalidate(job, snapshot["contract"], project=store.project, store=store)
            job["started"] = time.time()
            job["calculation_record"] = calculation_record(
                snapshot["contract"], job, 0,
                reused_from=dict(request_id=prior_calculation["request_id"],
                                 receipt_digest=digest(prior_calculation),
                                 result_digest=prior_calculation["output_digest"],
                                 purpose=purpose_text(prior_calculation),
                                 **(dict(route_revision=carried["stage_ref"]["route_revision"]) if carried else {})),
            )
            job.pop("calculation_input", None)
            if "calculation_input" in prior_calculation:
                job["calculation_input"] = prior_calculation["calculation_input"]
            if "procedure_messages" in prior_calculation:
                job["procedure_messages"] = prior_calculation["procedure_messages"]
            job.pop("failed_step", None)
            if prior_calculation.get("steps"):
                job["steps"] = reused_steps(prior_calculation)
            choose_receipt(store, state, job, prior_calculation,
                             "it holds the result of the same calculation with the same inputs, assumptions and formula",
                             consumer=goal_guard)
            finish_local(store, state, job, snapshot,
                         prior_calculation["result"], prior_calculation["checks"])
            return job
        if "output_path" in job["request"]:
            require_output(store, job["request"])
        require(
            kept or not job.get("effect_handoff"),
            "effect already handed off; reconcile the original request",
        )
        drop_candidate(store, job)
        consumers = eligible_receipt_goals(store, state, job)
        claim_goals = (_release_held_claim(store, state, job, consumers) if kept and "claim_goal_revisions" in job else
                       {row["goal_id"]: row["revision"] for row in consumers})
        job.update(
            status="CLAIMED", started=time.time(), claim=digest([ident, time.time_ns()]),
            runner_process=dict(pid=os.getpid(), started=time.time()), claim_goal_revisions=claim_goals,
        )
        take_claim(job["claim"])
        stored = None
        record = {}
        if not kept:
            if registry.purpose_shared(state, job["revision"]):
                record["calculation_input"] = registry.WITHOUT_PURPOSE
            bound = registry.bound_steps(snapshot["contract"])
            stored = step_source(store, state, job) if bound else None
            job.pop("step_authorizations", None)
            for name in PROCEDURE_RECORD:
                job.pop(name, None)
            if bound:
                job["steps"] = registry.step_rows(store.key, snapshot, job["request"]["input"], stored, ident)
    request = job["request"]

    def ended(active):
        return active["status"] != "CLAIMED" or active["claim"] != job["claim"] or bool(active.get("cancel_requested"))

    read = None

    def stopped():
        """Tell that a cancellation or another claim ended this run. An unchanged journal is not read again."""
        nonlocal read
        try:
            if read == (found := store.mark()):
                return False
            scopes = store.snapshot()
            active = scopes["jobs"][ident]
            require_goal_guard(scopes, goal_guard, ident)
            require_goal_request_guard(store, scopes, active, goal_guard=goal_guard)
            require_original_goal_consumer(store, scopes, active, job.get("claim_goal_revisions"), "claim")
        except (OSError, ValueError, KeyError):
            return True
        read = found
        return ended(active)

    def keep_steps(rows):
        with store.transaction() as state:
            active = state["jobs"][ident]
            if ended(active):
                raise registry.RunStopped("job cancelled")
            # The next step needs the same authority as the start of the run and the use of its result.
            try:
                require_goal_guard(state, goal_guard, ident)
                check(store, state, active)
                if via_mcp:
                    require(components.effective(store, state, "mcp", components.ACTIONS), "engineering-actions MCP is disabled")
            except Exception as error:
                raise AuthorityEnded(str(error)) from error
            try:
                require_goal_request_guard(store, state, active, goal_guard=goal_guard)
                require_original_goal_consumer(store, state, active, job.get("claim_goal_revisions"), "claim")
            except ValueError as error:
                raise AuthorityEnded(str(error), "INTERRUPTED") from error
            # Commit the check with the intermediate results. A failed check leaves the previous
            # receipts intact, even when the exception handler records the new rows for inspection.
            record_step_authorizations(active, rows)
            active["steps"] = rows

    # Recheck filesystem and journal observations after the worker boundary.
    observations = {}
    worker_started = False
    staged = None
    try:
        revalidate(job, snapshot["contract"], project=store.project, store=store)
        with store.transaction() as state:
            require_goal_guard(state, goal_guard, ident)
            active = state["jobs"][ident]
            require(
                active["status"] == "CLAIMED" and active["claim"] == job["claim"],
                "job cancelled",
            )
            check(store, state, active, observations=observations)
            require_goal_request_guard(store, state, active, goal_guard=goal_guard)
            require_original_goal_consumer(store, state, active, job.get("claim_goal_revisions"), "claim")
            if via_mcp:
                require(components.effective(store, state, "mcp", components.ACTIONS), "engineering-actions MCP is disabled")
            if "output_path" in request:
                require_output(store, request)
            if not kept and job.get("steps"):
                # A resume can start with completed steps and lose authority in the first new step.
                record_step_authorizations(active, job["steps"])
            if active.get("stage_ref"):
                active["effect_handoff"] = digest(
                    [store.key, ident, active["input_digest"]]
                )
        worker_started = True
        output = job["result"] if kept else registry.invoke(
            dict(snapshot, record=record, without_purpose="calculation_input" in record, project=store.key, request_id=ident,
                 stored=stored, keep=keep_steps, stopped=stopped), request["input"])
        checks = registry.check_output(snapshot["contract"], output)
        if snapshot["contract"].get("calculation") is not None and not kept:
            missed = (calculation_result or {}).get("not_reused")
            job["calculation_record"] = calculation_record(
                snapshot["contract"], job,
                int(any(row["state"] != "reused" for row in record.get("steps", [dict(state="run")]))),
                **(dict(not_reused=missed) if missed else {}))
        if "output_path" in request:
            revalidate(job, snapshot["contract"], project=store.project, store=store)
        with store.transaction() as state:
            require_goal_guard(state, goal_guard, ident)
            active = state["jobs"][ident]
            require(
                active["status"] == "CLAIMED" and active["claim"] == job["claim"],
                "job cancelled",
            )
            active.update(record)
            if job.get("calculation_record") is not None:
                active["calculation_record"] = job["calculation_record"]
            check(store, state, active)
            active["output_digest"] = digest(output) if "output_path" in request else active.get("output_digest")
            try:
                require_goal_request_guard(store, state, active, goal_guard=goal_guard)
                require_original_goal_consumer(store, state, active, job.get("claim_goal_revisions"), "claim")
            except ValueError as error:
                retain_late_output(state, job, output, reason=str(error))
                active.update(status="INTERRUPTED", gap=str(error),
                              recovery_reference=dict(id=ident, action="resume"))
                return active
            if via_mcp:
                require(components.effective(store, state, "mcp", components.ACTIONS), "engineering-actions MCP is disabled")
            if "output_path" not in request:
                finish_local(store, state, active, snapshot, output, checks)
                return active
            if hold_result(store, state, active, snapshot, output, checks):
                return active
            path, current = output_state(store, request)
            require(current == request.get("previous_digest"), "output changed after preparation")
            auth = state["decision_events"].get(active.get("stage_ref", {}).get("authorization_event_id"), {})
            expected = auth.get("record", {}).get("write", {}).get("output_digest")
            encoded = encode(output)
            output_hash = digest(output)
            reference = publication_reference(
                active, request, len(encoded), auth, role=snapshot["contract"].get("role"))
            if expected is not None:
                require(expected == output_hash, "worker output differs from authorized digest")
            if (auth.get("record", {}).get("write", {}).get("path") == request["output_path"]
                    and expected == output_hash and current == output_hash):
                active["publication"] = dict(
                    status="PREPARED", disposition="MATCHED_EXISTING", output=output, checks=checks,
                    request_fingerprint=active["fingerprint"], claim=active["claim"],
                    target=request["output_path"], previous_digest=request.get("previous_digest"),
                    digest=output_hash, reference=reference,
                )
                finish_local(store, state, active, snapshot, output, checks)
                return active
            staged = stage_publication(path, encoded, active["claim"])
            active["publication"] = dict(
                staged, status="PREPARED", output=output, checks=checks,
                request_fingerprint=active["fingerprint"], claim=active["claim"],
                target=request["output_path"], previous_digest=request.get("previous_digest"),
                reference=reference,
            )
        with store.transaction() as state:
            require_goal_guard(state, goal_guard, ident)
            active = state["jobs"][ident]
            require(active["status"] == "CLAIMED" and active["claim"] == job["claim"], "job cancelled")
            check(store, state, active)
            if via_mcp:
                require(components.effective(store, state, "mcp", components.ACTIONS), "engineering-actions MCP is disabled")
            return reconcile_local_publication(store, state, active, snapshot)
    except Exception as exc:
        with store.transaction() as state:
            active = state["jobs"][ident]
            if staged and active.get("publication", {}).get("candidate") != staged["candidate"]:
                # The journal names no receipt for this candidate, so no recovery can use it.
                candidate_path = path.with_name(staged["candidate"])
                try:
                    if publication_matches(candidate_path, staged):
                        candidate_path.unlink()
                except OSError:
                    pass  # The job failure below stays the reported error.
            replaced = active["claim"] != job["claim"]
            if replaced or active["status"] == "INTERRUPTED":
                cause = "another claim replaced this run" if replaced else active.get("gap") or "the run was interrupted"
                if "output" in locals():
                    retain_late_output(state, job, output, reason=cause)
                return dict(job, status="INTERRUPTED", current=False, gap=cause,
                            **(dict(output_digest=digest(output)) if "output" in locals() else {}))
            if active["status"] == "CLAIMED":
                active.update(record)
                if active.get("publication", {}).get("status") == "PREPARED" and isinstance(exc, OSError):
                    active.update(status="INTERRUPTED", gap=str(exc))
                elif isinstance(exc, registry.RunStopped) and effect_unpublished(active) and not open_effect(state, ident):
                    # The procedure ended, and a local procedure writes no project file.
                    active.update(status="CANCELLED", gap="The cancellation ended the procedure. It changed no project file.")
                    active.pop("effect_handoff")
                elif isinstance(exc, AuthorityEnded):
                    active.update(status=exc.status, gap=str(exc))
                    if exc.status == "INTERRUPTED":
                        active["recovery_reference"] = dict(id=ident, action="resume")
                elif "output" in locals():
                    retain_late_output(state, job, output, reason=str(exc))
                    active.update(status="QUARANTINED", gap=str(exc))
                    if getattr(exc, "journal_write", False) and "publication" not in active:
                        active["quarantine_cause"] = "journal_write"
                else:
                    stable_failure = isinstance(exc, (ValueError, TypeError, KeyError)) and worker_started
                    if stable_failure:
                        candidate = dict(active, status="FAILED", stable_failure=True, gap=str(exc))
                        comparison = compare_reuse_candidates(
                            store, state, active, current_candidate=candidate)
                        if comparison.get("conflict"):
                            projection = conflict_projection(store, state, candidate, comparison, write=True)
                            if projection:
                                active["receipt_conflict"] = projection
                    active.update(status="FAILED", gap=str(exc),
                                  stable_failure=stable_failure,
                                  recovery_reference=dict(id=ident, action="resume"))
                if active["status"] in {"FAILED", "INTERRUPTED", "QUARANTINED"}:
                    keep_failed_attempt(active, type(exc).__name__.casefold())
                    operation_incident(
                        store, active, active["status"], attempt_id=job.get("claim"),
                        output_digest=active.get("output_digest"), expected="VERIFIED",
                        actual=active["status"], failure_code=type(exc).__name__.casefold(),
                        elapsed_s=time.time() - job.get("started", time.time()),
                        **operation_goal_fields(store, state, ident, goal_guard),
                    )
            return active


def _goal_receipt(store, state, job):
    """Apply the same current engineering and artifact checks to shared and single goals."""
    receipt = reused_result(store, state, job)["receipt"] if job.get("reuse") else job
    require(receipt.get("status") == "VERIFIED", "verified receipt unavailable")
    require(not level_holds(store, state, job, receipt["result"]), "the current level holds the receipt")
    require(not rejected_result(receipt, state), "engineering verdict rejects the result")
    require(not (receipt.get("provisional_dependencies") or job.get("provisional_dependencies")),
            "a dependency still needs a decision")
    projection = current_job_conflict(store, state, job)
    require(not projection or (not conflict_is_provisional(projection)
                               and projection.get("permitted_endpoint") == "to_goal"),
            "the receipt decision does not permit goal completion")
    check(store, state, receipt)
    verify_result(store, receipt)
    return receipt


def _goal_target(store, item, job, receipt):
    key = item.get("request_id", item["id"])
    matches = bool(job and receipt)
    if item.get("output_digest") is not None:
        matches = matches and receipt.get("output_digest") == item["output_digest"]
    if item.get("artifact_path") is not None:
        try:
            path = project_file(store, item["artifact_path"])
            matches = (matches and path.is_file()
                       and job.get("request", {}).get("output_path") == item["artifact_path"])
        except (KeyError, OSError, TypeError, ValueError):
            matches = False
    return dict(id=item["id"], request_id=key, status="PASS" if matches else "PENDING")


def evaluate_goal_condition(item, receipt):
    check_id = item.get("check_id", item["id"])
    actual = None
    present = False
    try:
        actual = registry.field(receipt.get("result", {}), check_id)
        present = True
    except (KeyError, TypeError, ValueError):
        pass
    recorded = check_id in receipt.get("checks", [])
    if "expected" not in item:
        issue = ("field is missing" if not present else
                 "field is absent from recorded checks" if not recorded else
                 "field value is null" if actual is None else "")
        return bool(not issue), actual, "<present>", issue
    expected = item["expected"]
    verdict, reason = value_check(expected, actual) if present else (None, None)
    kinds = {float if type(value) is int else type(value) for value in (actual, expected)}
    issue = ("field is missing" if not present else
             "field is absent from recorded checks" if not recorded else
             "" if verdict == "equal" else reason or
             ("actual value type differs from expected" if len(kinds) > 1 else "actual value differs from expected"))
    return bool(not issue), actual if present else None, expected, issue


def checked_part(item):
    """A goal check without `expected` proves that a value exists. It says nothing about the value."""
    return "value" if "expected" in item else "presence"


def record_limited_run(store, state, job, goals, *, resume=False):
    """Record for each goal why one request runs, waits or keeps its result, before the run."""
    guard = {}
    for row in goal_request_guard(store, state, job):
        guard.setdefault(row["goal_id"], row["reason"])
    scope, stage_ref, key = job_recall_scope(job), job.get("stage_ref") or {}, job["request_id"]
    for goal in goals:
        ref = next((row for row in goal["request_refs"] if row["request_id"] == key), {})
        eligibility = decision_goal_eligibility(
            store, state, goal["goal_id"], request_id=key, object_id=scope.get("object"),
            stage_id=stage_ref.get("stage_id", ref.get("stage_id")))
        log = GoalLog(store, goal)
        if "level" in eligibility:
            log.level = eligibility["level"], eligibility["level_set_by"]
        if goal["goal_id"] not in guard and eligibility.get("level") == "draft":
            guard[goal["goal_id"]] = "the level draft: the launcher computes the result and publishes nothing"
        if goal["goal_id"] in guard:
            reason, waits = guard[goal["goal_id"]], not eligibility.get("eligible")
            log.record("ask" if waits else "stop", key, "wait" if waits else "stop", reason)
        elif job.get("status") in {"FAILED", "VERIFIED", "QUARANTINED"} and not resume:
            log.record("leave_out", key, "keep the recorded result",
                       f"the request already has the status {job['status']} for the same input")
        else:
            log.record("continue", key, "run", "the user asks for this request, and the goal permits it")


def record_owner_level(store, state, job, reply):
    """Record why a level of the owner holds a request. An equal decision adds no record."""
    held = [row for row in (*(reply.get("level_hold") or ()), *(reply.get("blockers") or ())) if row.get("level")]
    if not held:
        return
    first = min(held, key=lambda row: LEVELS[row["level"]])
    log = GoalLog(store, state.get("decision_goals", {}).get(first.get("goal_id")) or dict(goal_id=None, revision=None))
    log.level = first["level"], first["level_set_by"]
    waits = first["level"] == "ask"
    log.record("ask" if waits else "stop", job["request_id"], "wait" if waits else "stop",
               " ".join(dict.fromkeys(row["reason"] for row in held)))


def continue_goal(store, request_id, *, resume=False, via_mcp=False, prepared_reply=None):
    """Run a request, or continue the active to-goal assignment, and name the level that applied."""
    state = store.snapshot()
    require(not is_report(state, request_id), REPORT_ACTION)
    value = _continue_goal(store, request_id, resume=resume, via_mcp=via_mcp, prepared_reply=prepared_reply)
    if request_id not in state["jobs"]:
        state = store.snapshot()
    job = state["jobs"].get(request_id)
    if isinstance(value, dict) and value.get("status") == "CLAIMED" and "claim_state" not in value:
        value = claim_reply(store, value)
    if job and isinstance(value, dict) and value.get("request_id") == request_id and value.get("status") != "VERIFIED":
        value = with_open_effects(store, state, value)
    if job and isinstance(value, dict) and not _request_goals(store, state, request_id):
        record_owner_level(store, state, job, value)
    return with_level(store, state, job, value) if job and isinstance(value, dict) and "level" not in value else value


def _continue_goal(store, request_id, *, resume=False, via_mcp=False, prepared_reply=None):
    state = store.snapshot()
    goals = _request_goals(store, state, request_id)
    if via_mcp and not goals:
        if request_id not in state["jobs"]:
            return dict(status="BLOCKED", request_id=request_id, gap="prepared job unavailable",
                        next="Run eng_sk prepare OPERATION in the trusted local terminal. When its reply is AVAILABLE, "
                             "it queues no job: run eng_sk execute OPERATION with the same request.")
        return run(store, request_id, resume=resume, via_mcp=True)
    initial = state["jobs"].get(request_id)
    if not initial and len(goals) > 1:
        return dict(status="BLOCKED", request_id=request_id,
                    gap="multiple active goals claim an unavailable prepared request",
                    goal_ids=sorted(goal["goal_id"] for goal in goals))
    if not initial:
        return dict(status="BLOCKED", request_id=request_id, gap="prepared job unavailable",
                    next="Run eng_sk prepare OPERATION in the trusted local terminal. When its reply is AVAILABLE, "
                         "it queues no job: run eng_sk execute OPERATION with the same request.")
    require(initial.get("session") == store.session, "different session")
    require(initial.get("project", store.key) == store.key and initial.get("actor", store.actor) == store.actor,
            "different project or state owner")
    if len(goals) > 1:
        record_limited_run(store, state, initial, goals, resume=resume)
        blockers = goal_request_guard(store, state, initial)
        if blockers:
            return level_reply(store, state, initial, blockers)
        result = run(store, request_id, resume=resume, via_mcp=via_mcp)
        current = store.snapshot()
        receipt_job = current.get("jobs", {}).get(request_id, result)
        goals = eligible_receipt_goals(store, current, receipt_job)
        try:
            receipt = _goal_receipt(store, current, receipt_job)
            receipt_issue = ""
        except (KeyError, OSError, TypeError, ValueError) as error:
            receipt = None
            receipt_issue = str(error)
        summaries = []
        for shared_goal in sorted(goals, key=lambda row: row["goal_id"]):
            checks = []
            for item in shared_goal.get("completion_checks", []):
                if item.get("request_id", item["id"]) != request_id:
                    continue
                passed, actual, expected, issue = False, None, item.get("expected", "<present>"), receipt_issue
                if receipt is not None:
                    passed, actual, expected, issue = evaluate_goal_condition(item, receipt)
                checks.append(dict(id=item["id"], request_id=request_id, checked=checked_part(item),
                                   status="PASS" if passed else "PENDING", actual=actual,
                                   expected=expected, reason=issue if not passed else None))
            targets = [_goal_target(store, item, receipt_job, receipt)
                       for item in shared_goal.get("targets", [])
                       if item.get("request_id", item["id"]) == request_id]
            summaries.append(dict(goal_id=shared_goal["goal_id"], goal_revision=shared_goal["revision"],
                                  status=shared_goal["status"], checks=checks, targets=targets,
                                  unchecked_values=[row["id"] for row in checks if row["checked"] == "presence"],
                                  remaining=[item["id"] for item in [*checks, *targets] if item["status"] != "PASS"],
                                  downstream_started=False))
        result = dict(result)
        result["shared_goal_summaries"] = summaries
        result["goal_ids"] = [goal["goal_id"] for goal in sorted(goals, key=lambda row: row["goal_id"])]
        return result
    if len(goals) != 1:
        if via_mcp:
            return run(store, request_id, resume=resume, via_mcp=True)
        waits = result_waits(initial)
        if prepared_reply is not None and initial.get("status") != "PENDING" and not waits and not resume:
            return held_reuse(store, state, initial, prepared_reply)
        if initial.get("status") != "PENDING" and not waits and not resume:
            value = dict(initial)
            conflict = current_job_conflict(store, state, initial)
            if conflict:
                value["receipt_conflict"] = conflict
                value["conflict_notice"] = conflict_notice(conflict, initial)
            return held_reuse(store, state, initial, value)
        return run(store, request_id, resume=resume, via_mcp=via_mcp)
    goal = goals[0]
    pref = decision_preference(store, state, goal_id=goal["goal_id"])
    if (pref.get("preference") if pref else goal.get("preference", "inherit")) != "to_goal":
        record_limited_run(store, state, initial, goals, resume=resume)
        return run(store, request_id, resume=resume, via_mcp=via_mcp)
    results, blockers, tried = [], GoalLog(store, goal), set()
    if pref:
        blockers.level = applied_level(goal, pref)
    stage_scope, stage_refs_by_request = {}, {}
    target_stage_ids = {row.get("stage_id", row["id"]) for row in goal["targets"]
                        if row.get("stage_id") or not row.get("request_id")}
    target_request_ids = {row["request_id"] for row in goal["targets"] if row.get("request_id")}
    for ref in goal["request_refs"]:
        candidate = state["jobs"].get(ref["request_id"])
        stage_ref = (candidate or {}).get("stage_ref")
        if not stage_ref and not via_mcp:
            try:
                source = json.loads(project_file(store, ref["path"]).read_text(encoding="utf-8"))
                require(type(source) is dict, "goal request file must contain an object")
                request = {key: value for key, value in source.items() if key != "operation"}
                require(source.get("request_id") == ref["request_id"]
                        and source.get("operation") == ref["operation"]
                        and digest(request) == ref["request_digest"]
                        and digest(source.get("input")) == ref["input_digest"],
                        "goal request differs from its stage graph reference")
                stage_ref = source.get("stage_ref")
            except (KeyError, OSError, TypeError, ValueError) as error:
                blockers.append(dict(request_id=ref["request_id"], reason=str(error)))
                continue
        stage_id = (stage_ref or {}).get("stage_id", ref.get("stage_id"))
        if not stage_ref:
            continue
        stage_refs_by_request[ref["request_id"]] = stage_ref
        if (stage_ref.get("route_revision") != goal["route_revision"]
                or stage_ref.get("artifact_revision") != goal["artifact_revision"]):
            blockers.append(dict(request_id=ref["request_id"],
                                 reason="goal route or artifact revision differs from stage authority"))
            continue
        route_key = digest([stage_ref["route_id"], stage_ref["route_revision"]])
        route_record = state["decision_routes"].get(route_key)
        if not route_record:
            blockers.append(dict(request_id=ref["request_id"], reason="recorded route unavailable"))
            continue
        available = {stage["id"]: stage for stage in route_record["route"]["stages"]}
        route_targets = [ident for ident in target_stage_ids if ident in available]
        if not route_targets:
            for other in goal["request_refs"]:
                other_job = state["jobs"].get(other["request_id"], {})
                other_ref = other_job.get("stage_ref") or {}
                other_id = other_ref.get("stage_id", other.get("stage_id"))
                if (other["request_id"] in target_request_ids and other_ref
                        and digest([other_ref["route_id"], other_ref["route_revision"]]) == route_key
                        and other_id in available):
                    route_targets.append(other_id)
        if route_targets:
            try:
                allowed = stage_graph(available, route_targets)
                ordered = stage_scope.setdefault(route_key, [])
                for stage_id in allowed:
                    if stage_id not in ordered:
                        ordered.append(stage_id)
            except (KeyError, TypeError, ValueError) as error:
                blockers.append(dict(request_id=ref["request_id"], reason=str(error)))
    route_order = {route_key: {stage_id: index for index, stage_id in enumerate(stage_ids)}
                   for route_key, stage_ids in stage_scope.items()}
    original_order = {row["request_id"]: index for index, row in enumerate(goal["request_refs"])}
    failed_conditions = []
    def request_order(row):
        stage_ref = stage_refs_by_request.get(row["request_id"])
        if not stage_ref:
            job = state["jobs"].get(row["request_id"], {})
            stage_ref = job.get("stage_ref") or {}
        route_key = digest([stage_ref.get("route_id"), stage_ref.get("route_revision")])
        stage_id = stage_ref.get("stage_id", row.get("stage_id"))
        return (route_order.get(route_key, {}).get(stage_id, len(goal["request_refs"])),
                original_order[row["request_id"]])

    ordered_refs = sorted(goal["request_refs"], key=request_order)
    provisional_boundaries = []
    for ref in ordered_refs:
        candidate = state["jobs"].get(ref["request_id"])
        stage_ref = (candidate or {}).get("stage_ref") or stage_refs_by_request.get(ref["request_id"])
        if not stage_ref:
            continue
        projection = current_job_conflict(store, state, candidate) if candidate else None
        endpoint = (projection or {}).get("endpoint_stage_id")
        source_stage = stage_ref.get("stage_id")
        if not projection or projection.get("decision_required") or projection.get("permitted_endpoint") != "through_stage":
            continue
        route_key = digest([stage_ref["route_id"], stage_ref["route_revision"]])
        route_record = state["decision_routes"].get(route_key)
        if not route_record or not endpoint:
            blockers.append(dict(request_id=ref["request_id"],
                                 reason="through_stage endpoint dependency is unavailable in the recorded route"))
            continue
        stages = {row["id"]: row for row in route_record["route"]["stages"]}
        if endpoint not in stages or source_stage not in stages:
            blockers.append(dict(request_id=ref["request_id"],
                                 reason=f"through_stage endpoint {endpoint} is not in the recorded route"))
            continue
        try:
            allowed = set(stage_graph(stages, [endpoint]))
        except (KeyError, TypeError, ValueError) as error:
            blockers.append(dict(request_id=ref["request_id"], reason=str(error)))
            continue
        if source_stage not in allowed:
            blockers.append(dict(request_id=ref["request_id"],
                                 reason=f"endpoint {endpoint} does not depend on disputed stage {source_stage}"))
            continue
        provisional_boundaries.append(dict(
            request_id=ref["request_id"], conflict_id=projection["id"], route_key=route_key,
            source_stage=source_stage, endpoint_stage=endpoint, allowed_stages=allowed, stages=stages,
            goal_exception=False))

    def depends_on(stage_id, source_stage, stages):
        pending, seen = list(stages.get(stage_id, {}).get("prerequisites", [])), set()
        while pending:
            current = pending.pop()
            if current == source_stage:
                return True
            if current in seen:
                continue
            seen.add(current)
            pending.extend(stages.get(current, {}).get("prerequisites", []))
        return False

    # Explicit goal endpoints constrain dependent requests even before a receipt conflict exists.
    requested_stages = {}
    for ref in ordered_refs:
        key = ref["request_id"]
        pins = state["jobs"].get(key, {}).get("stage_ref") or stage_refs_by_request.get(key)
        if pins:
            route_key = digest([pins.get("route_id"), pins.get("route_revision")])
            requested_stages.setdefault(route_key, set()).add(pins.get("stage_id"))
    for owner_goal in sorted(state.get("decision_goals", {}).values(), key=lambda row: row.get("goal_id", "")):
        if (owner_goal.get("status") != "ACTIVE" or owner_goal.get("session") != store.session
                or owner_goal.get("project") != store.key or owner_goal.get("actor") != store.actor):
            continue
        for exception in owner_goal.get("exceptions", []):
            if exception.get("preference") != "through_stage":
                continue
            endpoint = exception.get("endpoint_stage_id") or exception.get("stage_id")
            source_refs = [ref for ref in owner_goal.get("request_refs", [])
                           if (exception.get("request_id") and exception["request_id"] == ref["request_id"])
                           or (not exception.get("request_id") and exception.get("stage_id")
                               and exception["stage_id"] == ref.get("stage_id"))]
            if not source_refs:
                if owner_goal["goal_id"] == goal["goal_id"]:
                    blockers.append(dict(request_id=request_id, goal_id=owner_goal["goal_id"],
                                         reason="through_stage exception has no exact source request"))
                continue
            for source_ref in source_refs:
                source_job = state.get("jobs", {}).get(source_ref["request_id"], {})
                source_pins = source_job.get("stage_ref") or stage_refs_by_request.get(source_ref["request_id"])
                shared_request = source_ref["request_id"] in original_order
                if not source_pins:
                    if not shared_request:
                        continue
                    blockers.append(dict(request_id=source_ref["request_id"], goal_id=owner_goal["goal_id"],
                                         reason="through_stage source stage authority is unavailable"))
                    continue
                route_key = digest([source_pins.get("route_id"), source_pins.get("route_revision")])
                route_record = state.get("decision_routes", {}).get(route_key)
                stages = {row["id"]: row for row in (route_record or {}).get("route", {}).get("stages", [])}
                source_stage = source_pins.get("stage_id")
                endpoint = endpoint or source_stage
                if not shared_request and not any(
                        stage == source_stage or depends_on(stage, source_stage, stages)
                        for stage in requested_stages.get(route_key, ())):
                    continue
                if not endpoint or endpoint not in stages or source_stage not in stages:
                    blockers.append(dict(request_id=source_ref["request_id"], goal_id=owner_goal["goal_id"],
                                         reason="through_stage endpoint is unavailable in the recorded route"))
                    continue
                try:
                    allowed = set(stage_graph(stages, [endpoint]))
                except (KeyError, TypeError, ValueError) as error:
                    blockers.append(dict(request_id=source_ref["request_id"], goal_id=owner_goal["goal_id"],
                                         reason=f"through_stage endpoint route is invalid: {error}"))
                    continue
                if source_stage not in allowed:
                    blockers.append(dict(request_id=source_ref["request_id"], goal_id=owner_goal["goal_id"],
                                         reason=f"endpoint {endpoint} does not depend on disputed stage {source_stage}"))
                    continue
                provisional_boundaries.append(dict(
                    request_id=source_ref["request_id"], conflict_id="goal-exception:" + owner_goal["goal_id"],
                    goal_id=owner_goal["goal_id"], route_key=route_key, source_stage=source_stage,
                    endpoint_stage=endpoint, allowed_stages=allowed, stages=stages, goal_exception=True))

    def dependents(ident):
        """The later requests of the goal whose stage needs this request, or None when no recorded route tells it."""
        pins = stage_refs_by_request.get(ident)
        if not pins:
            return None
        route = state["decision_routes"].get(digest([pins.get("route_id"), pins.get("route_revision")]))
        if not route:
            return None
        stages = {row["id"]: row for row in route["route"]["stages"]}
        return [name for name, other in stage_refs_by_request.items()
                if name != ident and (other.get("route_id"), other.get("route_revision"))
                == (pins.get("route_id"), pins.get("route_revision"))
                and depends_on(other.get("stage_id"), pins.get("stage_id"), stages)]

    blockers.dependents = dependents
    choice_excluded, choice_decisions, choice_blockers = _goal_choice_selection(
        store, goal, goal["request_refs"], state["jobs"], state)
    choice_record = dict(goal_id=goal["goal_id"], goal_revision=goal["revision"],
                         choices=choice_decisions, blockers=choice_blockers)
    choice_record["fingerprint"] = digest(choice_record)
    with store.transaction() as mutable:
        current_goal = mutable.get("decision_goals", {}).get(goal["goal_id"], {})
        require(current_goal.get("status") == "ACTIVE"
                and current_goal.get("revision") == goal["revision"], "goal changed or withdrawn")
        history = current_goal.setdefault("choice_history", [])
        if not any(item.get("fingerprint") == choice_record["fingerprint"] for item in history):
            history.append(dict(choice_record, time=time.time(), actor=store.actor, session=store.session))
    blockers.extend(choice_blockers)
    for made in choice_decisions:
        others = next(row["request_ids"] for row in goal["decision_choices"] if row["id"] == made["id"])
        blockers.record("select", made["selected_request_id"], made["selected_request_id"],
                        f"the input {made['field']} equals the value {made['value']!r} of the goal choice {made['id']}",
                        alternatives=[dict(id=name, reason=f"its input {made['field']} differs from this value")
                                      for name in others if name != made["selected_request_id"]],
                        sources=[dict(pin=pin, publication=None, locator=pin.get("path"), revision=pin.get("sha256"))
                                 for pin in made["evidence"]], input_id=made["id"])
    for ref in ordered_refs:
        state = store.snapshot()
        current_goal = state.get("decision_goals", {}).get(goal["goal_id"], {})
        if current_goal.get("status") != "ACTIVE" or current_goal.get("revision") != goal["revision"]:
            blockers.append(dict(request_id=ref["request_id"], reason="goal changed or withdrawn"))
            continue
        key = ref["request_id"]
        blockers.level = applied_level(goal, pref)
        if key in choice_excluded:
            choice = next(row for row in goal["decision_choices"] if key in row["request_ids"])
            made = next((row for row in choice_decisions if row["id"] == choice["id"]), None)
            blockers.record("leave_out", key, "leave_out",
                            f"the goal choice {choice['id']} selects {made['selected_request_id']}" if made else
                            f"the goal choice {choice['id']} has no result", input_id=choice["id"])
            continue
        job = state["jobs"].get(key)
        if job is None:
            if via_mcp:
                blockers.append(dict(request_id=key, reason="operator preparation required"))
                continue
            try:
                source = json.loads(project_file(store, ref["path"]).read_text(encoding="utf-8"))
                require(type(source) is dict and source.get("request_id") == key
                        and source.get("operation") == ref["operation"]
                        and type(source.get("input")) is dict,
                        "request file does not match the goal reference")
                request = {key: value for key, value in source.items() if key != "operation"}
                require(digest(request) == ref["request_digest"], "goal request digest changed")
                require(digest(source["input"]) == ref["input_digest"], "goal request input digest changed")
                stage_ref = source.get("stage_ref")
                if "output_path" in request:
                    require(type(stage_ref) is dict and stage_ref.get("authorization_event_id"),
                            "goal write request requires explicit stage authority")
                if ref.get("stage_id") is not None:
                    require(type(stage_ref) is dict and stage_ref.get("stage_id") == ref["stage_id"],
                            "goal request stage does not match the exact reference")
                job = prepare(store, ref["operation"], request)
            except (KeyError, OSError, TypeError, ValueError) as error:
                blockers.append(dict(request_id=key, reason=str(error)))
                continue
            if job.get("status") == "AVAILABLE":
                blockers.append(dict(request_id=key, reason="registered command produces no goal receipt. "
                                                            + execute_next(ref["operation"])))
                continue
        if job.get("operation") != ref["operation"] or job.get("input_digest") != ref["input_digest"]:
            blockers.append(dict(request_id=key, reason="prepared request differs from the goal reference"))
            continue
        if job.get("request") is None or digest(job["request"]) != ref["request_digest"]:
            blockers.append(dict(request_id=key, reason="prepared request differs from the exact goal request"))
            continue
        if ref.get("stage_id") is not None and (job.get("stage_ref") or {}).get("stage_id") != ref["stage_id"]:
            blockers.append(dict(request_id=key, reason="prepared stage differs from the goal reference"))
            continue
        stage_ref = job.get("stage_ref") or {}
        stage_id = stage_ref.get("stage_id", ref.get("stage_id"))
        condition_receipt = None
        if job.get("status") == "VERIFIED" and not job.get("provisional_dependencies"):
            try:
                condition_receipt = (reused_result(store, state, job)["receipt"]
                                     if job.get("reuse") else job)
                projection = current_job_conflict(store, state, job)
                if (rejected_result(condition_receipt, state) or (projection and (
                        conflict_is_provisional(projection)
                        or projection.get("permitted_endpoint") != "to_goal"))):
                    condition_receipt = None
            except (KeyError, OSError, TypeError, ValueError):
                condition_receipt = None
        if condition_receipt and condition_receipt.get("status") == "VERIFIED":
            for condition in goal["completion_checks"]:
                if condition.get("request_id", condition["id"]) != key:
                    continue
                condition_ok, condition_actual, condition_expected, condition_issue = evaluate_goal_condition(
                    condition, condition_receipt)
                if not condition_ok and stage_id:
                    route_key_for_failure = digest([stage_ref.get("route_id"), stage_ref.get("route_revision")])
                    route_stages = (state.get("decision_routes", {}).get(route_key_for_failure, {})
                                    .get("route", {}).get("stages", []))
                    failed_conditions.append(dict(
                        request_id=key, stage_id=stage_id, route_id=stage_ref.get("route_id"),
                        route_revision=stage_ref.get("route_revision"),
                        stages={row["id"]: row for row in route_stages},
                        actual=condition_actual, expected=condition_expected, issue=condition_issue))
        blocked_by_condition = False
        for failed in failed_conditions:
            if (failed["request_id"] != key and stage_id and failed.get("stage_id")
                    and stage_ref.get("route_id") == failed.get("route_id")
                    and stage_ref.get("route_revision") == failed.get("route_revision")
                    and depends_on(stage_id, failed["stage_id"], failed["stages"])):
                blockers.append(dict(
                    request_id=key,
                    reason=(f"dependent step blocked by failed goal condition for {failed['request_id']}: "
                            f"{failed['issue']}; actual={failed['actual']!r}, expected={failed['expected']!r}")))
                blocked_by_condition = True
                break
        if blocked_by_condition:
            continue
        route_key = digest([stage_ref["route_id"], stage_ref["route_revision"]]) if stage_ref else None
        if provisional_boundaries and not stage_ref:
            boundary = provisional_boundaries[0]
            blockers.append(dict(request_id=key,
                                 reason=f"stage_ref is missing; cannot establish dependency on conflict "
                                        f"{boundary['conflict_id']} through endpoint {boundary['endpoint_stage']}"))
            continue
        if "output_path" in job.get("request", {}) and not stage_ref.get("authorization_event_id"):
            blockers.append(dict(request_id=key, reason="prepared write lacks explicit stage authority"))
            continue
        if stage_ref:
            if (stage_ref.get("route_revision") != goal["route_revision"]
                    or stage_ref.get("artifact_revision") != goal["artifact_revision"]):
                blockers.append(dict(request_id=key,
                                     reason="goal route or artifact revision differs from stage authority"))
                continue
            if route_key in stage_scope and stage_ref.get("stage_id") not in stage_scope[route_key]:
                blockers.record("leave_out", key, "leave_out",
                                f"no target of the goal needs the stage {stage_ref.get('stage_id')}")
                continue
        dependencies = []
        stage_id = stage_ref.get("stage_id", ref.get("stage_id"))
        for boundary in provisional_boundaries:
            if route_key != boundary["route_key"] or stage_id == boundary["source_stage"]:
                continue
            if depends_on(stage_id, boundary["source_stage"], boundary["stages"]):
                if stage_id not in boundary["allowed_stages"]:
                    blockers.append(dict(
                        request_id=key,
                        reason=f"dependent stage {stage_id} exceeds through_stage endpoint {boundary['endpoint_stage']} "
                               f"from conflict {boundary['conflict_id']}"))
                    dependencies = None
                    break
                if not boundary.get("goal_exception"):
                    dependencies.append(dict(request_id=boundary["request_id"],
                                             conflict_id=boundary["conflict_id"],
                                             endpoint_stage_id=boundary["endpoint_stage"]))
        if dependencies is None:
            continue
        if dependencies:
            if job.get("request", {}).get("output_path"):
                blockers.append(dict(request_id=key,
                                     reason="dependent write waits for the owner decision on a conflict of an earlier request"))
                with store.transaction() as mutable:
                    mutable["jobs"][key]["provisional_dependencies"] = dependencies
                continue
            with store.transaction() as mutable:
                active = mutable["jobs"][key]
                active["provisional_dependencies"] = dependencies
            job = store.snapshot()["jobs"].get(key, job)
        elif job.get("provisional_dependencies"):
            with store.transaction() as mutable:
                mutable["jobs"][key].pop("provisional_dependencies", None)
            job = store.snapshot()["jobs"].get(key, job)
        signature = (key, ref["input_digest"], current_goal["revision"],
                     tuple(sorted((event_id, event["sequence"])
                                  for event_id, event in state["decision_events"].items())))
        if signature in tried:
            blockers.append(dict(request_id=key, reason="unchanged attempt made no progress"))
            continue
        conflict = current_job_conflict(store, state, job)
        scope = job_recall_scope(job)
        field = (conflict.get("field") if conflict else None) or ref.get("field")
        if not field and conflict and conflict.get("differing_fields"):
            field = conflict["differing_fields"][0]
        decision_event = (state.get("decision_events", {}).get(conflict.get("decision_event_id"))
                          if conflict and conflict.get("decision_event_id") else None)
        owner_decision = bool(conflict and not conflict.get("decision_required") and conflict.get("selected")
                              and decision_event
                              and decision_event.get("record", {}).get("action") in {"select", "correct"})
        eligibility = decision_goal_eligibility(
            store, state, goal["goal_id"], request_id=key, object_id=scope.get("object"),
            stage_id=(job.get("stage_ref") or {}).get("stage_id", ref.get("stage_id")), field=field,
            owner_decision=owner_decision)
        if "level" in eligibility:
            blockers.level = eligibility["level"], eligibility["level_set_by"]
        if not eligibility.get("eligible"):
            blockers.append(dict(request_id=key, reason=eligibility["reason"]), "ask")
            continue
        if (job.get("status") == "VERIFIED" and conflict
                and (conflict_is_provisional(conflict)
                     or conflict.get("permitted_endpoint") != "to_goal")):
            blockers.append(dict(request_id=key,
                                 reason="verified receipt has an unresolved conflict and cannot complete the goal"))
            continue
        if job.get("status") == "BLOCKED" and eligibility.get("eligible") and not via_mcp:
            evidence = job.get("evidence", {})
            rows = evidence.get("required_evidence", []) if isinstance(evidence, dict) else []
            rows = rows if isinstance(rows, list) else []
            has_recorded_lookup = any(isinstance(row, dict) and
                                      (row.get("searches") or row.get("recovery_lookups")) for row in rows)
            if has_recorded_lookup:
                continuation = prior_lookup_receipts(
                    store, state, job["operation"], job["request"], job.get("revision"),
                    job.get("evidence_contract_digest"),
                )
                if any(search.get("cursor") for item in continuation.values()
                       for route in [item, *item["recovery_lookups"].values()] for search in route["searches"]):
                    try:
                        prepare(store, ref["operation"], job["request"])
                        refreshed = store.snapshot()
                        refreshed_job = refreshed.get("jobs", {}).get(key)
                        if (refreshed_job and digest(refreshed_job.get("evidence"))
                                != digest(job.get("evidence"))):
                            job, state = refreshed_job, refreshed
                    except (KeyError, OSError, TypeError, ValueError) as error:
                        blockers.append(dict(request_id=key,
                                             reason=f"recorded evidence continuation failed: {error}"))
                        continue
        if job.get("status") == "BLOCKED":
            blockers.append(dict(request_id=key,
                                 reason=job.get("gap", "recorded evidence continuation made no progress")))
            continue
        resumable_quarantine = job.get("status") == "QUARANTINED" and can_resume(job)
        if job.get("status") in {"FAILED", "VERIFIED", "QUARANTINED"} and not resumable_quarantine:
            blockers.record("leave_out", key, "keep the recorded result",
                            f"the request already has the status {job['status']} for the same input")
            blockers.finished(key)
            continue
        if (job.get("status") == "INTERRUPTED" and not result_waits(job) or resumable_quarantine) and not (resume and key == request_id):
            blockers.append(dict(request_id=key, reason="interrupted request requires an explicit resume"), "ask")
            continue
        tried.add(signature)
        try:
            authority_id = (job.get("stage_ref") or {}).get("authorization_event_id")
            authority_event = state.get("decision_events", {}).get(authority_id) if authority_id else None
            goal_guard = (goal["goal_id"], goal["revision"], authority_id,
                          digest(authority_event) if authority_event else None)
            blockers.record("continue", key, "run", "the active goal permits the request, and no recorded constraint stops it",
                            rules=[dict(id=conflict["rule"].get("field"), revision=conflict["rule"].get("revision"),
                                        event_id=rule_event(state, conflict["rule"]))]
                            if conflict and conflict.get("rule") else [])
            result = run(store, key, resume=(resume and key == request_id),
                         via_mcp=via_mcp, goal_guard=goal_guard)
            if result.get("blockers"):
                blockers.append(dict(request_id=key, reason=result["gap"]), "ask")
                continue
            results.append(result)
            blockers.finished(key)
            applicable_conditions = [
                condition for condition in goal["completion_checks"]
                if condition.get("request_id", condition["id"]) == key
            ]
            updated_state = store.snapshot() if stage_id and applicable_conditions else None
            updated_job = updated_state.get("jobs", {}).get(key) if updated_state else None
            if updated_job:
                updated_receipt = (reused_result(store, updated_state, updated_job)["receipt"]
                                   if updated_job.get("reuse") else updated_job)
                if (updated_receipt.get("status") == "VERIFIED" and not rejected_result(updated_receipt, updated_state)
                        and not updated_job.get("provisional_dependencies")):
                    for condition in applicable_conditions:
                        condition_passed, condition_actual, expected, condition_issue = evaluate_goal_condition(
                            condition, updated_receipt)
                        if not condition_passed and stage_id:
                            route_stages = (updated_state.get("decision_routes", {}).get(route_key, {})
                                            .get("route", {}).get("stages", []))
                            failed_conditions.append(dict(
                                request_id=key, stage_id=stage_id, route_id=stage_ref.get("route_id"),
                                route_revision=stage_ref.get("route_revision"),
                                stages={row["id"]: row for row in route_stages},
                                actual=condition_actual, expected=expected, issue=condition_issue))
            if result.get("open_effects") or result.get("status") in {"BLOCKED", "CONFLICT", "FAILED", "INTERRUPTED", "QUARANTINED"}:
                blockers.append(dict(request_id=key, reason=result.get("gap", result.get("status"))))
        except (KeyError, OSError, TypeError, ValueError) as error:
            blockers.append(dict(request_id=key, reason=str(error)))
    final = store.snapshot()
    jobs = {ref["request_id"]: final["jobs"].get(ref["request_id"]) for ref in goal["request_refs"]}
    checks = []
    resolved_receipts = {}
    valid_receipts = {}
    def resolve_goal_receipt(job):
        if not job:
            return None
        key = job["request_id"]
        if key not in resolved_receipts:
            try:
                resolved_receipts[key] = _goal_receipt(store, final, job)
                valid_receipts[key] = True
            except (KeyError, OSError, TypeError, ValueError):
                valid_receipts[key] = False
                resolved_receipts[key] = None
        return resolved_receipts[key]
    for item in goal["completion_checks"]:
        key = item.get("request_id", item["id"])
        job = jobs.get(key)
        receipt = resolve_goal_receipt(job)
        check_passed = False
        actual = None
        check_issue = "verified receipt unavailable"
        if job and valid_receipts.get(key, False):
            check_passed, actual, expected, check_issue = evaluate_goal_condition(item, receipt)
        passed = bool(check_passed and receipt and receipt.get("status") == "VERIFIED"
                      and not rejected_result(receipt, final))
        row = dict(id=item["id"], request_id=key, status="PASS" if passed else "PENDING", actual=actual,
                   checked=checked_part(item))
        if "expected" in item:
            row.update(actual_missing=check_issue == "field is missing", expected=item["expected"])
            if not passed:
                row["reason"] = f"{check_issue}; actual={actual!r}, expected={item['expected']!r}"
        checks.append(row)
    targets = []
    for item in goal["targets"]:
        key = item.get("request_id", item["id"])
        job = jobs.get(key)
        receipt = resolve_goal_receipt(job)
        targets.append(_goal_target(store, item, job, receipt))
    complete = (not blockers and not choice_blockers and bool(checks)
                and all(row["status"] == "PASS" for row in checks)
                and all(row["status"] == "PASS" for row in targets))
    checked = dict(checks_expected=len(checks) + len(targets),
                   checks_passed=sum(item["status"] == "PASS" for item in checks + targets),
                   value_checks=sum(item["checked"] == "value" for item in checks),
                   check_digest=digest([goal["revision"], goal["request_refs"], checks, targets]))
    if complete:
        try:
            with store.transaction() as mutable:
                current_goal = mutable.get("decision_goals", {}).get(goal["goal_id"], {})
                require(current_goal.get("status") == "ACTIVE"
                        and current_goal.get("revision") == goal["revision"]
                        and current_goal.get("session") == store.session,
                        "goal changed or withdrawn before verified completion")
                current_excluded, current_choices, issues = _goal_choice_selection(
                    store, current_goal, current_goal["request_refs"], mutable["jobs"], mutable)
                require(not issues and current_excluded == choice_excluded and current_choices == choice_decisions,
                        issues[0]["reason"] if issues else "goal choice changed before completion")
                for ref in current_goal.get("request_refs", []):
                    key = ref["request_id"]
                    if key in current_excluded:
                        continue
                    current_job = mutable["jobs"].get(key)
                    require(current_job is not None and current_job == jobs.get(key),
                            "goal request changed before completion")
                    require_goal_request_guard(store, mutable, current_job,
                                               goal_guard=(current_goal["goal_id"], current_goal["revision"]))
                from . import goal_events

                completed = dict(current_goal, status="COMPLETED", completed=time.time(),
                                 verification=checked, revision=current_goal["revision"] + 1)
                pins = [dict(kind="operation", id=key, revision=job["revision"], digest=digest(job))
                        for key, job in jobs.items() if job and job.get("revision") is not None
                        and key not in current_excluded]
                goal_events.record(store, mutable, completed, current_goal, "completed", producer="goal-runner",
                                   reason="the current goal checks and targets passed",
                                   evidence=pins, receiver=store.session)
        except (KeyError, OSError, TypeError, ValueError) as error:
            complete = False
            blockers.append(dict(request_id=request_id, reason=str(error)))
    if complete:
        blockers.level = applied_level(goal, pref)
        blockers.record("stop", None, "complete the goal",
                        f"{len(checks)} of {len(checks)} completion checks and {len(targets)} of {len(targets)} targets pass",
                        result="PASS")
    warnings = blockers.warnings
    primary = final["jobs"].get(request_id, initial)
    primary = held_reuse(store, final, primary, dict(primary))
    decisions = [dict(event_id=event_id, conflict_id=event.get("record", {}).get("conflict_id"),
                      action=event.get("record", {}).get("action"),
                      selection=event.get("record", {}).get("selection"), sequence=event.get("sequence"))
                 for event_id, event in final.get("decision_events", {}).items()
                 if event.get("record", {}).get("conflict_id") in {
                     conflict_id for conflict_id, conflict in final.get("conflict_events", {}).items()
                     if conflict.get("goal") == goal["goal_id"]
                 }]
    child_conflicts = []
    for ref in goal["request_refs"]:
        child = final["jobs"].get(ref["request_id"])
        projection = child.get("receipt_conflict") if child else None
        if projection and ref["request_id"] != request_id:
            child_conflicts.append(dict(request_id=ref["request_id"], id=projection.get("id"),
                                        receipt_conflict=compact_conflict_projection(projection),
                                        notice=conflict_notice(projection, child)))
    primary["goal_summary"] = dict(status="complete" if complete else "partial", goal_id=goal["goal_id"],
                                   goal_revision=goal["revision"],
                                   completion_criterion=goal["completion_criterion"],
                                   results=results, decisions=decisions, choices=choice_decisions, targets=targets,
                                   choice_history=[item for item in final.get("decision_goals", {}).get(
                                       goal["goal_id"], {}).get("choice_history", [])
                                       if item.get("goal_revision") == goal["revision"]],
                                   completion_checks=checks,
                                   unchecked_values=[row["id"] for row in checks if row["checked"] == "presence"],
                                   blockers=list(blockers),
                                   warnings=[dict(row, text=warning_text(row)) for row in warnings],
                                   decisions_command=status_command(store, request_id),
                                   conflicts=child_conflicts,
                                   remaining=[row["id"] for row in [*targets, *checks]
                                              if row["status"] != "PASS"])
    incidents.emit(
        store, "goal", goal_id=goal["goal_id"], goal_revision=goal["revision"],
        request_id=request_id, status=primary["goal_summary"]["status"],
        remaining_count=len(primary["goal_summary"]["remaining"]), **checked,
    )
    primary_conflict = current_job_conflict(store, final, primary)
    if primary_conflict:
        primary["receipt_conflict"] = primary_conflict
        primary["conflict_notice"] = conflict_notice(primary_conflict, primary)
    else:
        primary.pop("receipt_conflict", None)
        primary.pop("conflict_notice", None)
    return primary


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
    if ref and job.get("status") == "VERIFIED" and finding in (None, "OPEN"):
        unstated = job.get("verdict_missing")
        if unstated or finding is None:
            missing.append(f"The receipt of the effect {', '.join(unstated)} states no engineering verdict." if unstated
                           else "The result states no engineering verdict.")
    conflict = job.get("receipt_conflict")
    notice = conflict_notice(conflict, job) if conflict else None
    summary = dict(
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
    if conflict:
        summary.update(receipt_conflict=compact_conflict_projection(conflict), conflict_notice=notice,
                       decision_history_reference=dict(request_id=job["request_id"],
                                                       tool="eng_sk_status", detail="task"))
    if (job.get("evidence") or {}).get("evidence_status") == "UNKNOWN":
        summary["evidence_status"] = "UNKNOWN"
        missing.extend(safe_missing(gap) for gap in job["evidence"].get("catalog_gaps", ()))
    if result_waits(job):
        summary["technical_status"] = job["technical_status"]
    for name in ("source_state", "evidence_check", "verdict_missing", "effects_without_value_check", "open_subjects", "level", "level_set_by", "blockers", "open_points", "claim_state", "published_output",
                 "removed_candidate", "open_effects", "output_reading", *PROCEDURE_RECORD):
        if job.get(name):
            summary[name] = job[name]
    if job.get("steps"):
        summary["steps"] = [{key: value for key, value in row.items() if key != "result"} for row in job["steps"]]
    if isinstance(job.get("goal_summary"), dict):
        summary["goal_summary"] = job["goal_summary"]
        if job["goal_summary"].get("conflicts"):
            summary["conflict_notices"] = job["goal_summary"]["conflicts"]
    return summary


def compact_conflict_projection(projection):
    fields = projection.get("differing_fields", [])
    def field_value(outcome, path):
        value = outcome
        for key in path.split("."):
            value = value.get(key) if isinstance(value, dict) else None
        return value
    alternatives = []
    for row in projection.get("alternatives", []):
        outcome = row.get("outcome", {})
        alternatives.append(dict(outcome_digest=row.get("outcome_digest"),
                                 differences={path: field_value(outcome, path) for path in fields},
                                 sources=[dict(id=source.get("id"), digest=source.get("digest"))
                                          for source in row.get("sources", [])]))
    return dict(id=projection.get("id"), fingerprint=projection.get("fingerprint"),
                alternatives=alternatives, differing_fields=fields, selected=projection.get("selected"),
                selected_outcome=({path: field_value(projection["selected_outcome"], path) for path in fields}
                                  if isinstance(projection.get("selected_outcome"), dict) else None),
                decision_revision=projection.get("decision_revision"),
                decision_event_id=projection.get("decision_event_id"),
                decision_required=projection.get("decision_required"),
                rule=projection.get("rule"), rule_reason=projection.get("rule_reason"),
                rule_missing=projection.get("rule_missing", []),
                permitted_endpoint=projection.get("permitted_endpoint"),
                endpoint_stage_id=projection.get("endpoint_stage_id"),
                endpoint_gap=projection.get("endpoint_gap"))


def conflict_notice(projection, job=None):
    """Render the mandatory user-facing summary for one receipt conflict."""
    if not projection:
        return None
    alternatives = projection.get("alternatives", [])
    rendered = []
    fields = projection.get("differing_fields", [])
    def field_value(outcome, path):
        value = outcome
        for key in path.split("."):
            value = value.get(key) if isinstance(value, dict) else None
        return value
    for index, alternative in enumerate(alternatives, 1):
        sources = ", ".join(f"{source.get('id', 'unknown')}@{source.get('digest', 'digest unavailable')}"
                             for source in alternative.get("sources", []))
        outcome = alternative.get("outcome", {})
        rendered.append(dict(number=index,
                             differences={path: field_value(outcome, path) for path in fields},
                             sources=sources))
    rule = projection.get("rule")
    rule_text = (f"Rule revision {rule.get('revision')} prioritizes "
                 f"{', '.join(rule.get('source_priority', []))}; scope "
                 f"{json.dumps({key: rule.get(key) for key in ('domain', 'operation', 'field', 'purpose', 'conditions', 'exclusions')}, ensure_ascii=False)}; "
                 f"{rule.get('rationale', '')}"
                 + (f"; the request does not give: {', '.join(projection['rule_missing'])}"
                    if projection.get("rule_missing") else "") if rule else
                 projection.get("rule_reason") or "No applicable project rule")
    selected = projection.get("selected_outcome")
    if selected is None:
        selected_text = "No outcome selected; owner decision required."
    else:
        selected_digest = projection.get("selected")
        selected_row = next((alternative for alternative in alternatives
                             if alternative.get("outcome_digest") == selected_digest), None)
        selected_sources = ([source.get("id") for source in selected_row.get("sources", [])]
                            if selected_row else [])
        selected_values = ({path: field_value(selected, path) for path in fields} if isinstance(selected, dict) else {})
        selected_text = (f"Selected outcome {selected_digest[:24]}: "
                         f"{json.dumps(selected_values, ensure_ascii=False)} from {selected_sources}.")
    if projection.get("decision_required"):
        decision_basis = "owner arbitration required"
    elif projection.get("decision_event_id"):
        decision_basis = f"owner decision event {projection['decision_event_id']}"
    elif projection.get("rule_choice"):
        decision_basis = "automatic project rule choice"
    elif projection.get("preference"):
        decision_basis = f"delegated preference {projection['preference'].get('preference')}"
    else:
        decision_basis = "no governing owner decision"
    waiting = "Decision required" if projection.get("decision_required") else (
        "The conflict is open, and each result that uses this request rests on an open decision"
        if conflict_is_provisional(projection) else "Authorized work may continue")
    endpoint = (f"through recorded route stage {projection['endpoint_stage_id']}"
                if projection.get("permitted_endpoint") == "through_stage"
                and projection.get("endpoint_stage_id") else projection.get("permitted_endpoint"))
    request_id = (job or {}).get("request_id", "unknown")
    return (f"Conflict {projection.get('id', 'unknown')} for request {request_id}. "
            f"Alternatives: {json.dumps(rendered, ensure_ascii=False)}. {selected_text} "
            f"Decision basis: {decision_basis}. "
            f"Governing rule and scope: {rule_text}. Decisive record references: "
            f"{[source.get('id') for alternative in alternatives for source in alternative.get('sources', [])]}. "
            f"Work state: {waiting}; permitted endpoint: {endpoint or 'unresolved'}. "
            f"Correct or acknowledge with the trusted local `eng_sk decide` record path; "
            f"inspect `eng_sk status {request_id} --detail task`.")


def current_job_conflict(store, state, job):
    """Read an existing conflict projection without persisting or executing work."""
    comparison = compare_reuse_candidates(store, state, job)
    return conflict_projection(store, state, job, comparison, write=False) if comparison.get("conflict") else None


def remember_verified_result(store, state, job):
    if not all(job_recall_scope(job).values()) or recall_namespace(state)[1]:
        return
    revision = job.get("receipt_revision", job.get("revision") or 1)
    ref = reference_identity("case-memory", job["request_id"], revision, job)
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


def task_command(session, request_id):
    """Write the complete command that gives every reference of one task."""
    return shlex.join(["eng_sk", *session_option(session), "status", request_id, "--detail", "task"])


def ranked_recall(recall):
    """Rank the full candidate list once, before the reply applies its page limit."""
    rows = [row for row in recall["references"] if row["reference"]["kind"] != "procedure-revision"]
    mandatory = [row for row in rows if row["reference"]["kind"] in MANDATORY_KINDS]
    others = sorted((row for row in rows if row["reference"]["kind"] not in MANDATORY_KINDS),
                    key=lambda row: -(row["recorded_at"] or 0))
    return sorted(mandatory, key=lambda row: MANDATORY_KINDS.index(row["reference"]["kind"])) + others, len(mandatory)


def prepare_recall_reply(job, recall, *, ranking=None):
    rows, required = ranking or ranked_recall(recall)
    result = dict(job)
    if recall.get("other_sessions"):
        result["other_sessions"] = recall["other_sessions"]
    control = job.get("control") or recorded_task_control(job)
    if control and "control" not in result:
        result["control"] = control
    if rows or recall["diagnostics"]:
        shown = rows[:max(RECALL_PAGE, required)]
        result["recall"] = dict(references=shown, diagnostics=recall["diagnostics"],
                                more_references=len(rows) > len(shown), reference_count=len(rows))
        if len(rows) > len(shown):
            result["recall"]["next"] = task_command(job.get("session"), job["request_id"])
    return result


def job_recall_scope(job):
    request = job.get("request", {})
    conditions = request.get("conditions", {})
    inputs = request.get("input", {})
    explicit = {**recall_metadata(inputs, (*RECALL_KEYS, *RECALL_CONTEXT_KEYS)),
                **recall_metadata(conditions, (*RECALL_KEYS, *RECALL_CONTEXT_KEYS))}
    context = job.get("functional_context", {})
    context_conditions = context.get("conditions", {}) if isinstance(context, dict) else {}
    for key in RECALL_CONTEXT_KEYS:
        if key not in explicit and key in context_conditions:
            explicit[key] = context_conditions[key]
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
    if state["active"].get(job.get("operation")) != job["revision"]:
        return metadata, "STALE", "active method revision differs"
    if "input" not in request or digest(request["input"]) != job.get("input_digest"):
        return metadata, "STALE", "input digest differs"
    try:
        if metadata["artifact"]:
            filename = metadata["artifact"]
            cached = observations.setdefault("recall_artifact_digests", {}) if observations is not None else {}
            if filename not in cached:
                cached[filename] = digest(project_file(store, filename).read_bytes())
            observed = cached[filename]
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
    # A changed method, input or artifact has its own reason, also in a task without a complete identity.
    if absent := [name for name, value in scope.items() if not value]:
        return metadata, "UNKNOWN", "missing task identity pin: " + ", ".join(absent)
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
                           **({"verification_digest": digest({key: value for key, value in provision.items()
                                                             if key != "matched_terms"})}
                              if "matched_terms" in provision else {}),
                           exact_lookup=recall_metadata(provision.get("exact_lookup"), ("source_id", "edition_id", "page")),
                           provision_pin=recall_metadata(provision.get("provision_pin"), (
                               "kb", "kind", "id", "source_revision", "edition_id", "locator", "edition_revision",
                           )) or None)


def prior_lookup_receipts(store, state, operation, request, revision, contract_digest, *, excluded=None):
    """Return query proofs from one integrity-checked receipt in the same session and contract."""
    def checked_searches(searches):
        checked = []
        for search in searches:
            if not (isinstance(search, dict) and isinstance(search.get("arguments"), dict)
                    and isinstance(search.get("method"), str) and search.get("source_revision")
                    and isinstance(search.get("provision_digests"), list)):
                continue
            if search.get("coverage_complete") is True:
                checked.append(search)
                continue
            cursor, page = search.get("cursor"), search.get("cursor_page")
            if not isinstance(cursor, dict) or not isinstance(page, dict):
                continue
            offset, previous = cursor.get("offset"), page.get("offset")
            if (set(cursor) <= {"offset", "snapshot", "reply_bytes"}
                    and type(offset) is int and type(previous) is int and 0 <= previous < offset
                    and offset == page.get("next_offset") and page.get("has_more") is True
                    and isinstance(cursor.get("snapshot"), str) and cursor["snapshot"]
                    and cursor["snapshot"] == page.get("snapshot")):
                checked.append(search)
        return checked

    candidates = {}
    input_digest = digest(request["input"])
    current_scope = {key: value for key, value in request.items() if key != "request_id"}
    for ident, job in state["jobs"].items():
        prior_request = job.get("request", {})
        if (ident == excluded or job.get("status") != "BLOCKED" or job.get("operation") != operation
                or job.get("request_id") != ident or prior_request.get("request_id") != ident
                or job.get("project") != store.key or job.get("actor") != store.actor
                or job.get("session") != store.session or job.get("revision") != revision
                or job.get("input_digest") != input_digest
                or {key: value for key, value in prior_request.items() if key != "request_id"} != current_scope
                or job.get("evidence_contract_digest") != contract_digest
                or job.get("evidence_receipt_digest") != digest(job.get("evidence"))
                or job.get("fingerprint") != digest([store.key, store.session, operation, prior_request])):
            continue
        pins = list(prior_evidence(job))
        for row in job.get("evidence", {}).get("required_evidence", ()):
            searches = checked_searches(row.get("searches", ()))
            recoveries = {}
            for scope, recovery in row.get("recovery_lookups", {}).items():
                saved = checked_searches(recovery.get("searches", ()))
                if saved:
                    recoveries[scope] = dict(request_id=ident, searches=saved, provisions=[
                        dict(pin, same_request=True) for pin in recovery.get("provisions", ())])
            if searches or recoveries:
                candidates.setdefault(row["id"], []).append(dict(
                    request_id=ident, searches=searches, recovery_lookups=recoveries,
                    provisions=[dict(pin, same_request=True) for pin in pins if pin["obligation"] == row["id"]]))
    found = {}
    current_id = request.get("request_id")
    for obligation, rows in candidates.items():
        same_request = [row for row in rows if row["request_id"] == current_id]
        pool = same_request or rows
        if len(pool) == 1:
            found[obligation] = pool[0]
    return found


# The type of each field that a recall reads, and the value that takes the place of a defective one.
# A defective guard stays a guard, a defective status is no verified result, and a defective publication can be an open effect.
TASK_FIELDS = {
    "status": (lambda value: isinstance(value, str), "UNKNOWN"),
    "guard": (lambda value: not value or isinstance(value, dict), {"unreadable": True}),
    "claim": (lambda value: value is None or isinstance(value, str) and "\0" not in value, None),
    "operation": (lambda value: value is None or isinstance(value, str), None),
    "publication": (lambda value: not value or isinstance(value, dict), {"unreadable": True}),
    "evidence": (lambda value: isinstance(value, dict), {}),
    "output_reading": (lambda value: not value or isinstance(value, dict), {}),
    "open_effects": (lambda value: not value or isinstance(value, list) and all(isinstance(row, dict) for row in value), []),
}


def readable_journal(store, state):
    """Return the journal for a recall: each defective field is replaced, and `unreadable` names it.

    One defective field leaves the other fields of its record and the other records in the reply. A task with a defective
    session belongs to no known session, so no session receives it. `unreadable.jobs` keeps the original of each changed task
    for its digest. Each record of work outside the launcher becomes a task with the status REPORTED, in this copy only. The function changes no record of the given state.
    """
    if "unreadable" in state:
        return state
    defects, originals, jobs = [], {}, dict(state["jobs"])
    for ident, job in state["jobs"].items():
        if not isinstance(job, dict):
            continue
        if not isinstance(job.get("session"), (str, type(None))):
            defects.append("malformed session of a task record")
            del jobs[ident]
            continue
        changed = {key: value for key, (readable, value) in TASK_FIELDS.items() if key in job and not readable(job[key])}
        if changed:
            defects.append(f"malformed {', '.join(changed)} of " + (
                f"task {ident}" if own_job(store, job) else "a task of another session"))
            originals[ident], jobs[ident] = job, {**job, **changed}
    active = {}
    for operation, revision in state["active"].items():
        if isinstance(revision, str):
            active[operation] = revision
        elif revision is not None:
            defects.append(f"malformed active revision of the procedure {operation}")
    defects += [f"malformed record in {name}" for name in ("attempts", "stage_handoffs") for row in state.get(name, {}).values()
                if not isinstance(row, dict) or not isinstance(row.get("status"), str)]
    reported = state.get("reported_work", {})
    if not isinstance(reported, dict):
        defects.append("malformed map of the reported work")
        reported = {}
    circles = reported_work.link_circles(reported_work.replacement_links(store, state))
    for ident, entry in reported.items():
        if ident in state["jobs"]:
            defects.append(f"a task of the launcher has the ID of the reported record {ident}; the recall gives the task")
            continue
        try:
            jobs[ident] = reported_work.view(store, state, ident, entry, PRIVATE_TEXT, circles)
        except (*RECORD_ERRORS, RecursionError):
            own = isinstance(entry, dict) and own_job(store, entry)
            defects.append(f"malformed reported record {ident}" if own else "malformed reported record")
    return dict(state, jobs=jobs, active=active, unreadable=dict(defects=defects, jobs=originals))


def own_job(store, job):
    """A task belongs to the caller: same project, actor and session."""
    return (job.get("session") == store.session and job.get("project", store.key) == store.key
            and job.get("actor", store.actor) == store.actor)


def named_tasks(state, goals, limits):
    """Return the match of each task whose operation or request ID the request writes exactly. The letter case is free.

    The name stands alone: no letter, digit, `_` or `-` touches it. A name of one plain word, such as `audit`, matches as
    the whole text only, because it is also a word of an ordinary request. A match gives no permission.
    """
    goal, limit = (" \n ".join(rows).casefold() for rows in (goals, limits))
    whole = goal.strip(" \t\r\n.,:;!?\"'`")
    read = {}

    def place(name):
        """The rank of a name in the request, or None."""
        name = name.casefold() if isinstance(name, str) else ""
        if not name.strip():
            return None
        if name not in read:
            alone = re.compile(rf"(?<![\w-])(?<!\w[.:]){re.escape(name)}(?![\w-])(?![.:]\w)")
            word = name.isalnum() and not (len(name) > 7 and not name.isalpha() and not name.isdecimal())
            read[name] = (0 if whole == name else None if word else 1 if name in goal and alone.search(goal) else
                          RESTRICTED if name in limit and alone.search(limit) else None)
        return read[name]

    found = {}
    for ident, job in state["jobs"].items():
        operation = job.get("operation") if isinstance(job, dict) else None
        for name, label in ((ident, "request ID"), (operation, "operation " + str(operation))):
            rank = place(name)
            if rank is not None:
                found[ident] = dict(rank=rank, terms=[name], reason=f"the request names the {label}" + (
                    " only in a restriction" if rank == RESTRICTED else ""))
                break
    return found


def other_session_tasks(store, state, matches, named=()):
    """Return the session, the status and the time of each task of the same project and actor in another session.

    `matches` reads the object of a task, and `named` holds the IDs of the tasks that the request names.
    """
    found = []
    for ident, job in readable_journal(store, state)["jobs"].items():
        if (not isinstance(job, dict) or job.get("session") == store.session or job.get("project", store.key) != store.key
                or job.get("actor", store.actor) != store.actor):
            continue
        try:
            name = job_recall_scope(job)["object"]
        except (AttributeError, KeyError, TypeError):
            continue
        if matches(name) or ident in named:
            found.append((job.get("session"), job.get("status", "UNKNOWN"), job_clock(job)))
    return found


def other_sessions(found):
    """Count the tasks of `other_session_tasks`. The summary gives no request ID and no text of the other session."""
    if not found:
        return None
    times = [value for _, _, value in found if value is not None]
    statuses = [status for _, status, _ in found]
    return dict(count=len(found), newest_at=max(times, default=None),
                statuses={status: statuses.count(status) for status in sorted(set(statuses))})


def other_sessions_next(store, found, text):
    """Return for each other session, the newest first, the number of its tasks and the command that reads them."""
    text = text if text is None or len(text) <= MAX_HOOK_BYTES and "\0" not in text else "-"
    times = {}
    for session, _, clock in found:
        times.setdefault(session, []).append(clock)
    newest = {session: max((clock for clock in clocks if clock is not None), default=None) for session, clocks in times.items()}
    return [dict(session=session, count=len(times[session]), command=recall_command(store, text, session=session),
                 **({"input": RECALL_INPUT} if text == "-" else {}))
            for session in sorted(times, key=lambda name: (newest[name] is None, -(newest[name] or 0), str(name)))]


RECORD_ERRORS = (AttributeError, KeyError, TypeError, ValueError)


def open_issue(ident, job):
    """Return the recorded next action, reason and affected input of a task that has no verified result."""
    if job.get("status") == "VERIFIED" and not job.get("guard"):
        return None
    keys = ("action", "reason", "affected_input")
    control = recorded_task_control({"request_id": ident, **job})
    if "action" not in control:
        return None
    issue = recall_metadata(control, keys)
    if control.get("issues"):
        issue["issues"] = [recall_metadata(row, keys) for row in control["issues"]]
    return issue


NO_CAUSE = "The receipt does not identify a complete recovery input."
# A recorded text with an absolute path or a protected word stays in the receipt.
PRIVATE_TEXT = re.compile(r"(?i)(?<![A-Za-z0-9])(?:tokens?|passwords?|secrets?|credentials?|bearer|(?:private|api)[ _-]?keys?)(?![A-Za-z0-9])"
                           r"|(?:^|[^A-Za-z0-9])/(?:home|Users|private|tmp|mnt|var|etc|root)/|file:|[A-Za-z]:\\")


FAILED_STATUSES = {"FAILED", "BLOCKED", "QUARANTINED", "INTERRUPTED", "CANCELLED"}


def job_clock(job):
    """Return the recorded time of a task, or None."""
    clock = job.get("completed", job.get("started", job.get("prepared_at", job.get("recorded_at"))))
    return clock if type(clock) in (int, float) and math.isfinite(clock) else None


def failed_attempts(job):
    """Return the readable rows of the failed attempts, and True when a row is malformed."""
    rows = job.get("failed_attempts") or []
    found = [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
    return found, not isinstance(rows, list) or len(found) < len(rows)


def private_report(value):
    """True for a text of a reported record that no recall shows."""
    return reported_work.private(value, PRIVATE_TEXT)


def withheld_text(record, value):
    """True for a text of a failure that no recall shows."""
    return private_report(value) if record.get("status") == reported_work.STATUS else bool(PRIVATE_TEXT.search(value))


def readable_code(record):
    """Return the failure code of a record, or None. A code names the kind of a failure and is no cause."""
    code = record.get("failure_code")
    return code.strip() if isinstance(code, str) and code.strip() and not withheld_text(record, code) else None


def recorded_cause(ident, record, job=None):
    """Return the cause of one record, or None and the reason of the gap. `job` is the task when the record is its present state."""
    cause = record.get("gap")
    if not isinstance(cause, str) or not cause.strip():
        try:
            issue = (open_issue(ident, job) or {}) if job else {}
        except RECORD_ERRORS:
            issue = {}
        cause = issue.get("reason") if issue.get("reason") != NO_CAUSE else None
    if not isinstance(cause, str) or not cause.strip():
        code = readable_code(record)
        return None, f"the record of task {ident} holds no cause" + (f"; its failure code is {code}" if code else "")
    if withheld_text(record, cause):
        return None, f"the cause of task {ident} holds a path or a protected word; read it with eng_sk status {ident}"
    return cause.strip(), None


def attempt_causes(ident, job):
    """Return each recorded failed attempt of a task, the oldest first, with its cause or the reason of the gap.

    The last failure stands in the task and in its last attempt: it counts one time. A cancellation without a cause is no attempt.
    """
    def attempt(record, clock, present=None):
        cause, missing = recorded_cause(ident, record, present)
        stated = {key: value.strip() for key in ("failure", "correction") if isinstance(value := record.get(key), str)
                  and value.strip() and not private_report(value)} if record.get("status") == reported_work.STATUS else {}
        if link := record.get(reported_work.SAME_CAUSE):
            stated[reported_work.SAME_CAUSE] = link
        return dict(cause=cause, missing=missing, status=record.get("status"), failure_code=readable_code(record),
                    time=clock if type(clock) in (int, float) else None, **stated)

    attempts, _ = failed_attempts(job)
    found = [attempt(row, row.get("time")) for row in attempts]
    if job.get("status") in FAILED_STATUSES and not result_waits(job):
        gap = job.get("gap") if isinstance(job.get("gap"), str) else ""
        last = attempts[-1].get("gap") if attempts else None
        if gap.strip() and gap.strip() != (last.strip() if isinstance(last, str) else None) or (
                not attempts and job["status"] != "CANCELLED"):
            found.append(attempt(job, job_clock(job), job))
    return found


def failure_cause(ident, job):
    """Return the last recorded cause of a failure, or None and the reason of the gap."""
    attempts = attempt_causes(ident, job)
    return (attempts[-1]["cause"], attempts[-1]["missing"]) if attempts else recorded_cause(ident, job, job)


def cause_gap(ident, attempts):
    """Return one reason for the attempts of a task without a readable cause, or None."""
    absent = [row["missing"] for row in attempts if row["missing"]]
    if not absent:
        return None
    reasons = "; ".join(dict.fromkeys(absent))
    return reasons if len(absent) == len(attempts) else f"{len(absent)} of {len(attempts)} attempts: {reasons}"


def with_time(item, clock):
    if clock is not None:
        item["first"] = clock if item["first"] is None else min(item["first"], clock)
        item["last"] = clock if item["last"] is None else max(item["last"], clock)


def add_stated(item, attempt):
    """Add the failure and the correction that a reported record states. An item without a reported record gets no key."""
    for key, name in (("failure", "failures"), ("correction", "corrections")):
        if key in attempt and attempt[key] not in item.setdefault(name, []):
            item[name].append(attempt[key])


def task_causes(attempts):
    """Return one row for each different cause of one task, the oldest first. Attempts without a cause give one row for each code.

    A reported failure without a cause gives an own row. `failures` and `corrections` hold the texts of a reported record.
    """
    found = {}
    for row in attempts:
        key = (row["cause"], None, None) if row["cause"] is not None else (None, row["failure_code"], row.get("failure"))
        item = found.setdefault(key, dict(cause=row["cause"], status=None, failure_code=None, attempts=0, first=None, last=None))
        item.update(status=row["status"], failure_code=row["failure_code"], attempts=item["attempts"] + 1)
        with_time(item, row["time"])
        add_stated(item, row)
    return list(found.values())


def first_run(store, jobs, ident, known):
    """Return the request ID of the run that a chain of rechecks repeats. An absent or a repeated ID ends the chain."""
    chain = {}
    while ident not in known:
        chain[ident] = len(chain)
        request = jobs[ident].get("request")
        recheck = request.get("recheck") if isinstance(request, dict) else None
        previous = recheck.get("previous_request_id") if isinstance(recheck, dict) else None
        if not isinstance(previous, str) or not isinstance(jobs.get(previous), dict) or not own_job(store, jobs[previous]):
            known[ident] = ident
        elif previous in chain:
            known[ident] = min(name for name, place in chain.items() if place >= chain[previous])
        else:
            ident = previous
    first = known[ident]
    known.update(dict.fromkeys(chain, first))
    return first


# The first word of a sentence with two letters, such as `Le`, or one letter before an apostrophe, such as `L'`.
SHORT_FIRST_WORD = re.compile(r"(?:^|(?<=[.!?:] ))[^\W\d_](?:[^\W\d_](?!\w)|(?=['’][^\W\d_]))")
# In these forms the capital letter changes the unit: Mg and mg, Nm and nm, Ms and ms.
UNIT_WORD = re.compile(r"[acdfhkmnpuyz][abglmstvw]")


def cause_form(text):
    """Return one form for the texts of a cause that differ in the first letter, the spaces or the last period only.

    `normal` keeps a first word of two letters that its English list does not hold. This function joins it, except a unit.
    """
    from .capture import logbook

    def lower(match):
        word = match[0].lower()
        return match[0] if match[0][1:].isupper() or UNIT_WORD.fullmatch(word) else word

    return SHORT_FIRST_WORD.sub(lower, logbook().normal(text)).removesuffix(".").rstrip()


def same_causes(store, jobs, attempts):
    """Join the causes of `attempts`: equal in their form, or joined by the field `same_cause_as` of a reported failure.

    Return the key of each cause text, the text of each linked failure that states no cause, by request ID and place, and
    the gaps of the links without an effect. No program compares the meaning of two texts.
    """
    texts = {row["cause"] for rows in attempts.values() for row in rows} - {None}
    links = [(ident, place, row) for ident, rows in attempts.items() for place, row in enumerate(rows)
             if reported_work.SAME_CAUSE in row]
    if len(texts) < 2 and not links:
        return {text: text for text in texts}, {}, []
    forms, parent, stand, gaps = {text: cause_form(text) for text in texts}, {}, {}, []

    def root(form):
        while parent.get(form, form) != form:
            form = parent[form]
        return form

    for ident, place, row in links:
        name = row[reported_work.SAME_CAUSE]
        other = next((key for key in (name, reported_work.PREFIX + name)
                      if key != ident and isinstance(jobs.get(key), dict) and own_job(store, jobs[key])), None)
        if other is None:
            continue    # The field `missing` of the record names a link to an unknown record.
        stated = {cause_form(item["cause"]): item["cause"] for item in reversed(attempts.get(other) or attempt_causes(other, jobs[other]))
                  if item["cause"] is not None}
        if len(stated) != 1:
            gaps.append(dict(field=f"failures.{reported_work.SAME_CAUSE}", task=ident, search=task_status_command(store, other), reason=(
                f"the record {other} holds {len(stated) or 'no'} readable causes, so the link of {ident} joins no group")))
            continue
        (form, text), = stated.items()
        forms[text] = form
        if row["cause"] is None:
            stand[ident, place] = text
        elif (own := root(forms[row["cause"]])) != (linked := root(form)):
            parent[own] = linked
    return {text: root(form) for text, form in forms.items()}, stand, gaps


def first_clock(job):
    """Return the time of the first revision of a record or the recorded time of a task, or None."""
    return job["entry"]["revisions"][0]["recorded_at"] if reported_work.is_view(job) else job_clock(job)


def failure_groups(store, jobs, attempts, objects=None):
    """Group the failed attempts of several tasks by their cause, the group with the fewest runs first. `same_causes` joins the texts.
    The oldest task gives the text of a group, and `causes` gives each text when a group holds several ones.

    `attempts` gives the rows of `attempt_causes` by request ID. With `objects`, the object of each task, the object and the
    operation belong to the key. A run is one request ID. A recheck is a retry of its earlier run.
    """
    groups, known, (keys, stand, _) = {}, {}, same_causes(store, jobs, attempts)
    for ident, rows in attempts.items():
        job, first = jobs[ident], first_run(store, jobs, ident, known)
        clock = first_clock(job)
        for number, row in enumerate(rows):
            named = {} if objects is None else dict(object=objects[ident], operation=job.get("operation"))
            cause = stand.get((ident, number), row["cause"])
            item = groups.setdefault(digest([keys.get(cause), named]), dict(
                causes={}, **named, runs=set(), attempts=0, retries=0, inputs=set(), tasks={}, codes={},
                first=None, last=None))
            if cause is not None:
                clocks = [value for value in (item["causes"].get(cause), clock) if value is not None]
                item["causes"][cause] = min(clocks) if clocks else None
            item["runs"].add(first)
            item["attempts"] += 1
            # Two failures of one reported record are no retries, unless the record continues an earlier task.
            item["retries"] += bool(number) and row["status"] != reported_work.STATUS or first != ident
            item["tasks"][ident] = job.get("status", "UNKNOWN")
            if row["failure_code"]:
                item["codes"][row["failure_code"]] = None
            if isinstance(job.get("input_digest"), str):
                item["inputs"].add(job["input_digest"])
            with_time(item, row["time"])
            add_stated(item, row)
    for item in groups.values():
        item["causes"] = sorted(item["causes"], key=lambda text: (item["causes"][text] is None, item["causes"][text] or 0))
    found = [dict(cause=next(iter(item["causes"]), None), **({"causes": item["causes"]} if len(item["causes"]) > 1 else {}),
                  **{key: item[key] for key in ("object", "operation", "failures", "corrections") if key in item}, runs=len(item["runs"]),
                  attempts=item["attempts"], retries=item["retries"], inputs=len(item["inputs"]),
                  failure_codes=list(item["codes"]), tasks=list(item["tasks"]),
                  statuses=dict(sorted(Counter(map(str, item["tasks"].values())).items())), first=item["first"], last=item["last"])
             for item in groups.values()]
    return sorted(found, key=lambda item: (item["runs"], item["first"] is None, item["first"] or 0))


def recorded_counterexamples(store, state, rows):
    """Return the counterexamples of the procedures and the tasks in `rows`, the gaps and the diagnostics.

    `rows` gives the scope and the reference of each task by request ID. The active revision and the revisions that the tasks
    used give the rows of a procedure.
    """
    jobs, found, gaps, diagnostics, revisions = state["jobs"], {}, [], [], {}
    for ident in rows:
        operation, used = jobs[ident].get("operation"), jobs[ident].get("revision")
        if isinstance(operation, str):
            known = revisions.setdefault(operation, dict.fromkeys([state["active"].get(operation)]))
            known.update(dict.fromkeys([used] if isinstance(used, str) else []))
    for operation, known in revisions.items():
        for revision in known:
            stage = state["stages"].get(revision) if isinstance(revision, str) else None
            if stage is None:
                continue
            read = shlex.join(["eng_sk_procedure", "show", operation, "--revision", revision, "--kind", "procedure"])
            try:
                stated = stage["contract"].get("definition", {}).get("counterexamples", [])
                original = reference_identity("procedure-revision", operation, revision, stage)
            except RECORD_ERRORS:
                stated = None
            if not isinstance(stated, list):
                diagnostics.append(f"malformed counterexample record of the procedure {operation}")
                continue
            for number, row in enumerate(stated):
                if not isinstance(row, dict) or "reason" not in row or "input" not in row:
                    diagnostics.append(f"malformed counterexample record of the procedure {operation}")
                    continue
                reason, given = row["reason"], digest(row["input"])
                expected, values = "expected" in row, digest(row.get("expected"))
                key = digest([operation, reason, given, expected, values])
                if key in found:
                    continue
                if private := not isinstance(reason, str) or not reason.strip() or PRIVATE_TEXT.search(reason):
                    gaps.append(dict(field="counterexamples", search=read, reason=(
                        f"counterexample {number + 1} of the procedure {operation} holds no readable reason, a path or a protected word")))
                found[key] = dict(
                    origin="procedure", operation=operation, reason=None if private else reason.strip(), revision=revision,
                    active=state["active"].get(operation) == revision, input_digest=given, expected=expected, read=read,
                    memory="procedural", reference=original,
                    authority="NONE")
    items = list(found.values())
    for ident, row in rows.items():
        job, reason = jobs[ident], None
        if reported_work.is_view(job):
            for place, item in reported_work.parts(job["reported"], "counterexamples"):
                reason = reported_work.readable(item.get("reason"))
                if private := reason is None or private_report(reason):
                    gaps.append(dict(field="counterexamples", task=ident, search=task_status_command(store, ident), reason=(
                        f"counterexample {place + 1} of the record {ident} holds no readable reason, a path or a protected word")))
                items.append(dict(origin="reported", task=ident, object=row["scope"].get("object"), operation=None,
                                  status=reported_work.STATUS, reason=None if private else reason, read=task_status_command(store, ident),
                                  memory="episodic", reference=row["reference"], authority="NONE"))
            continue
        try:
            if stated := job.get("counterexample"):
                reason = stated.get("reason") if isinstance(stated, dict) else stated
            elif job.get("status") == "VERIFIED" and rejected_result(job, state):
                verdict = job.get("engineering_verdict")
                reason = f"the check rejects the result of task {ident}" + (
                    f": the recorded verdict is {verdict}" if isinstance(verdict, str) else "")
            else:
                continue
        except (AttributeError, KeyError, TypeError):
            diagnostics.append(f"malformed result record of task {ident}")
            continue
        if private := not isinstance(reason, str) or not reason.strip() or PRIVATE_TEXT.search(reason):
            gaps.append(dict(field="counterexamples", task=ident, search=task_status_command(store, ident),
                             reason=f"the counterexample of task {ident} holds no readable reason, a path or a protected word"))
        items.append(dict(origin="task", task=ident, object=row["scope"].get("object"), operation=job.get("operation"),
                          reason=None if private else reason.strip(), read=task_status_command(store, ident),
                          memory="episodic", reference=row["reference"], authority="NONE"))
    return items, gaps, diagnostics


UNFINISHED_STATUSES = {"PENDING", "CLAIMED", "HANDED_OFF", "INTERRUPTED", "QUARANTINED", "CONFLICT", "HELD", "UNKNOWN"}
NO_PERMISSION = ("The recall gives no permission to run, resume, recover or cancel this task. The user gives it in the present session, "
                 "and the launcher checks it again.")


def recorded_target(store, value):
    """Return the text of a recorded target, or None and the reason of the gap."""
    if isinstance(value, dict):
        value = value.get("output_target") or value.get("document_id")
    if not isinstance(value, str) or not value.strip():
        return None, "the journal names no target of the effect"
    if (PRIVATE_TEXT.search(value) or value.startswith(("~", "\\")) or os.path.isabs(value)
            or ".." in re.split(r"[/\\]", value)):
        return None, "the target of the effect is out of the project or holds a protected word"
    return value, None


def recorded_effect(store, ident, job, handoffs, attempts):
    """Return the effect of a task that the journal leaves open, and the reason of an absent target. It opens no target."""
    publication = job.get("publication") if isinstance(job.get("publication"), dict) else {}
    request = job.get("request") if isinstance(job.get("request"), dict) else {}
    if publication.get("status") == "PREPARED":
        held, value = "a prepared publication", publication.get("target")
    elif publication.get("unreadable"):
        held, value = "a publication without a readable state", None
    elif ident in handoffs:
        held, value = "a handoff without a result", handoffs[ident].get("target")
    elif ident in attempts:
        held, value = "a sent model request without a result", request.get("output_path")
    elif job.get("status") == "HANDED_OFF" or job.get("effect_handoff") and not effect_unpublished(job):
        held, value = "a handoff without a result", request.get("output_path")
    else:
        return dict(state="none", target=None, reason="the journal shows no effect outside it"), None
    shown, missing = recorded_target(store, value)
    return dict(state="unknown", target=shown, reason=(
        f"the journal holds {held}; compare the target with the receipt before another run")), missing


def unfinished_work(store, state, rows):
    """Return each task of `rows` that has no end, with its process and its open effect, and the gaps. It writes nothing."""
    found, gaps = [], []
    # A malformed receipt of one effect leaves the other tasks in the reply. An effect with a defective status can be open.
    handoffs, attempts = ({row["request_id"]: row for row in state[name].values()
                           if isinstance(row, dict) and isinstance(row.get("request_id"), str) and (
                               not isinstance(row.get("status"), str) or row["status"] in open_states)}
                          for name, open_states in (("stage_handoffs", {"HANDED_OFF"}), ("attempts", {"SENT", "UNKNOWN"})))
    for ident, row in rows.items():
        job = state["jobs"][ident]
        status, publication = job.get("status", "UNKNOWN"), job.get("publication")
        if status == OLD_WAITING_STATUS:
            status = "CONFLICT" if job.get("receipt_conflict") else "INTERRUPTED"
        if status not in UNFINISHED_STATUSES and not (isinstance(publication, dict) and publication.get("status") == "PREPARED"):
            continue
        effect, missing = recorded_effect(store, ident, job, handoffs, attempts)
        if missing:
            gaps.append(dict(field="unfinished.effect.target", task=ident, reason=f"task {ident}: {missing}",
                             search=task_status_command(store, ident)))
        process = None
        if status == "CLAIMED":
            try:
                process = store.claim_state(job)
            except (KeyError, OSError, ValueError):
                process = "UNKNOWN"
        found.append(dict(task=ident, object=row["scope"].get("object"), scope=item_scope(row), operation=job.get("operation"),
                          status=status, process=process, effect=effect, read=task_status_command(store, ident),
                          memory=row["memory"], reference=row["reference"], authority="NONE", reason=NO_PERMISSION, **replaced_mark(row)))
    return found, gaps


EXCLUSION_KEYS = {"exclusion", "exclusions", "exclude", "excluded", "constraint", "constraints"}


def recorded_exclusions(conditions):
    """Return the exclusion texts, the fields that hold a value without text, and the fields of each withheld text."""
    found, unread, withheld = [], [], []
    for key, value in conditions.items() if isinstance(conditions, dict) else ():
        if key.casefold() not in EXCLUSION_KEYS or value is None or value == []:
            continue
        values = value if isinstance(value, list) else [value]
        for item in values:
            if isinstance(item, str) and item.strip():
                withheld.append(key) if PRIVATE_TEXT.search(item) else found.append(item)
        if not all(isinstance(item, str) for item in values):
            unread.append(key)
    return found, unread, withheld


RULE_SCOPE = ("domain", "operation", "field", "purpose", "conditions", "exclusions")
# No page and no short reply leaves these references out without a count and a command.
MANDATORY_KINDS = ("decision-rule", "conflict")


def recall_projection(store, state, scope, *, bounds=None, excluded=None, current_request=None,
                      only=None, observations=None, operation=None, objects=None, tasks=()):
    """Project typed references from one journal and the caller's session.

    `objects` gives the match of each recorded object with a request. A record then belongs to the projection
    when its object matches, for each purpose, stage and input revision. `tasks` gives the match of each task that the
    request names by its operation or its ID. Its records belong to the projection too.
    """
    from .policy import resolve_decision_rule, rule_applicability

    state = readable_journal(store, state)
    found = {}
    derived = {}
    refs, error = recall_namespace(state)
    diagnostics = [*state["unreadable"]["defects"], *([error] if error else [])]

    def outside(record_scope):
        if objects is not None:
            return objects[record_scope.get("object")] is None
        return any(value is not None and record_scope.get(key) != value for key, value in scope.items())

    def add(kind, ident, revision, original, original_scope, source, fields,
            eligibility="UNKNOWN", reason="missing comparable pins", timestamp=None):
        if objects is None:
            if outside(original_scope):
                return
        elif kind != "decision-rule":
            match = objects[original_scope.get("object")]
            if match is None or match["rank"] == RESTRICTED:
                match = fields.get("match") or match
            if match is None:
                return
            fields = dict(fields, match=match)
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
                          eligibility=eligibility, reason=reason, authority="NONE",
                          memory=MEMORY_ROLES.get(kind), **fields)

    jobs = state["jobs"]
    scoped_routes = {}
    for ident, job in sorted(jobs.items()):
        if not isinstance(job, dict):
            diagnostics.append("malformed task record")
            continue
        if ident == excluded or only is not None and ident != only or not own_job(store, job):
            continue
        try:
            original_scope = job_recall_scope(job)
            # A record with a number that JSON does not permit has no digest, so no reference can name it.
            digest(original_scope)
            if outside(original_scope) and ident not in tasks:
                continue
            record = state["unreadable"]["jobs"].get(ident, job)
            digest(record)
        except RECORD_ERRORS:
            named = ident.isprintable() and not private_report(ident)
            diagnostics.append(f"malformed task record of task {ident}" if named else "malformed task record")
            continue
        direct = {"match": tasks[ident]} if ident in tasks else {}
        if reported_work.is_view(job):
            # Only a search for earlier work reads a record. The recall of one task compares stored results.
            if objects is not None:
                stated = reported_work.result_text(job["reported"], PRIVATE_TEXT)
                fields = dict(status=reported_work.STATUS, task=ident, **direct, **(
                    {"reported_result": shortened(stated)} if stated else {}))
                add("reported-work", ident, job["revision"], job["entry"], original_scope, "reported_work", fields,
                    reason=reported_work.REASON, timestamp=job["recorded_at"])
                if attempts := attempt_causes(ident, job):
                    add("failure", ident, job["revision"], job["entry"], original_scope, "reported_work",
                        dict(status=reported_work.STATUS, task=ident, cause=attempts[-1]["cause"], **direct),
                        reason=reported_work.REASON, timestamp=job["recorded_at"])
            continue
        status = job.get("status", "UNKNOWN")
        revision = job.get("receipt_revision", job.get("revision") or 1)
        fields = recall_metadata(job, ("operation", "status", "input_digest"))
        related = {} if objects is None else {"task": ident, **direct}
        try:
            if objects is not None and (issue := open_issue(ident, job)):
                fields["unresolved"] = issue
        except RECORD_ERRORS:
            diagnostics.append(f"malformed recovery record of task {ident}")
        fields.update(related)
        incident_refs = recall_metadata(job.get("operation_incident_refs"),
                                        ("failure_event_id", "recovery_event_id", "last_event_id"))
        if incident_refs:
            fields["operation_incident_refs"] = incident_refs
        clock = job.get("completed", job.get("started", job.get("prepared_at")))
        add("working-state", ident, revision, record, original_scope, "jobs", fields, timestamp=clock)
        ref = job.get("stage_ref")
        if ref and STAGE_FIELDS <= ref.keys():
            route_key = digest([ref["route_id"], ref["route_revision"]])
            scoped_routes.setdefault(route_key, []).append((original_scope, ident, job))
            stage_key = digest(identity(ref))
            receipt = state["stage_results"].get(stage_key)
            if receipt:
                add("stage-result", stage_key, ref["route_revision"], receipt, original_scope,
                    "stage_results", {**recall_metadata(receipt, (
                        "result_digest", "engineering_verdict", "authorization")), **related},
                    timestamp=clock)
        if status == "VERIFIED":
            try:
                detail, eligibility, reason = result_recall(store, state, job, original_scope, observations=observations)
            except RECORD_ERRORS:
                detail, eligibility, reason = {}, "UNKNOWN", "the result record is malformed"
                diagnostics.append(f"malformed result record of task {ident}")
            if objects is not None:
                # The result of the pin check stays visible when the scope still needs a check.
                detail["pins"] = {"ELIGIBLE": "verified", "STALE": "changed"}.get(eligibility, "unknown")
            if eligibility == "ELIGIBLE" and objects is not None and (current_request is None or original_scope != scope):
                eligibility, reason = "UNKNOWN", "related task; check its scope and pins before reuse"
            if eligibility == "ELIGIBLE" and not all(scope.get(key) for key in RECALL_KEYS):
                eligibility, reason = "UNKNOWN", "current task lacks stage or input revision pin"
            if eligibility == "ELIGIBLE" and current_request is not None:
                if job["request"].get("conditions") != current_request.get("conditions"):
                    eligibility, reason = "STALE", "current comparison conditions differ"
                elif "input" not in current_request or job["input_digest"] != digest(current_request["input"]):
                    eligibility, reason = "STALE", "current input digest differs"
            add("case-memory", ident, revision, record, original_scope, "jobs",
                dict(fields, **detail), eligibility, reason, clock)
            try:
                evidence = list(prior_evidence(job))
            except RECORD_ERRORS:
                evidence = []
                diagnostics.append(f"malformed evidence of task {ident}")
            for item in evidence:
                pin = item["pin"]
                knowledge_id = digest([ident, item["obligation"], pin])
                add("knowledge", knowledge_id, pin["revision"], item,
                    original_scope, "jobs.evidence", {**item, **related}, eligibility, reason, clock)
                source_key = recall_pointer_key(dict(kind="case-memory", id=ident, revision=revision))
                derived.setdefault(source_key, []).append(recall_pointer_key(
                    dict(kind="knowledge", id=knowledge_id, revision=pin["revision"]),
                ))
        if objects is not None:
            fields["cause"] = failure_cause(ident, job)[0]
        attempts, malformed = failed_attempts(job)
        if malformed:
            diagnostics.append(f"malformed attempt record of task {ident}")
        if (status in FAILED_STATUSES and not result_waits(job)
                or job.get("counterexample")):
            add("failure", ident, revision, record, original_scope, "jobs",
                dict(fields, failure_code=job.get("failure_code", status),
                     affected_input=job.get("input_digest"), attempted_action=job.get("operation"),
                     dependency_state=recall_metadata(job.get("dependency_state"), ("status", "id", "revision")),
                     recovery_reference=recall_metadata(job.get("recovery_reference"), ("id", "revision", "digest"))),
                timestamp=clock)
        elif attempts:
            earlier = attempts[-1]
            add("failure", ident, revision, record, original_scope, "jobs",
                dict(fields, failure_code=earlier.get("failure_code"), failed_status=earlier.get("status"),
                     affected_input=job.get("input_digest"), attempted_action=job.get("operation")),
                reason=f"earlier attempt {earlier.get('status')}; request status is {status}",
                timestamp=clock)

    for conflict_id, event in (state.get("conflict_events") or {}).items():
        try:
            if not own_job(store, event):
                continue
            ident = event["request_id"]
            named = objects and objects[event.get("object")] or (tasks[ident] if ident in tasks else None)
            conflict_scope = (job_recall_scope(jobs[ident]) if ident in jobs else
                              recall_scope(event, purpose=event.get("operation"), stage=event.get("stage")))
            if only is not None and ident != only or only is None and outside(conflict_scope) and not named and not (
                    objects is None and scope.get("object") and scope["object"] in (
                        event.get("object"), conflict_scope["object"])):
                continue
            compact = compact_conflict_projection(event)
            history = conflict_history(state, conflict_id)
            last = history[-1] if history else None
            decision = last and dict(event_id=last["event_id"], time=last["time"], **recall_metadata(
                last["record"], ("action", "selection")))
        except (AttributeError, KeyError, TypeError):
            diagnostics.append("malformed conflict record")
            continue
        add("conflict", conflict_id, 1, event, conflict_scope, "conflict_events",
            dict(operation=event.get("operation"), task=ident, differing_fields=compact["differing_fields"],
                 alternatives=compact["alternatives"], decision=decision, open=task_command(store.session, ident),
                 **({"match": named} if named else {})),
            "UNKNOWN", "recorded receipt conflict; " + (f"last owner decision: {decision.get('action')}" if decision
                                                         else "no owner decision"), event.get("time"))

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
                if outside(task):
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
        for original_scope, ident, job in matches:
            ref = job["stage_ref"]
            related = {} if objects is None or ident is None else {"task": ident}
            add("decision-route", option["id"], option["revision"], route, original_scope,
                "decision_routes", dict(option=option["id"],
                    conditions=recall_metadata(option, ("scope", "artifact_revision")), **related),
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
                    supporting_record=recall_metadata(record, ("review_record_id", "authorization_event_id", "plan_digest")),
                    **related),
                    "STALE" if stale else "UNKNOWN", reason, event.get("time"))

    if scope.get("purpose") and only is None and objects is None:
        for revision, original in state["stages"].items():
            contract = original.get("contract", {})
            if contract.get("operation") != scope["purpose"]:
                continue
            declared = recall_metadata(contract.get("conditions"), RECALL_CONTEXT_KEYS)
            if any(scope.get(key) is not None and declared.get(key) != scope[key]
                   for key in ("function", "occurrence", "interface")):
                continue
            add("procedure-revision", scope["purpose"], revision, original, scope, "stages",
                dict(active=state["active"].get(scope["purpose"]) == revision,
                     applicable_conditions=declared,
                     **recall_metadata(contract, ("operation", "role", "owner", "entry", "source"))))

    # A project rule governs each session of the project, so the caller's session does not limit it.
    rules = state.get("decision_rules", {})
    context = (current_request or {}).get("conditions") or {}
    resolved = {}
    given = dict(project=store.key, operation=operation or scope.get("purpose"),
                 **{key: context.get(key) for key in ("domain", "purpose")})
    if objects is not None:
        # The caller of a search can leave values out. Name the rules that such a value decides.
        checked = [(rule_id, original, missing) for rule_id, revisions in rules.items() for original in revisions
                   if original.get("active") and original.get("actor") == store.actor
                   and (missing := rule_applicability(original["rule"], given, context, objects=objects,
                                                      now=time.time())) is not None]
        fields = [original["rule"]["field"] for _, original, missing in checked if not missing]
        for rule_id, original, missing in checked:
            rule = original["rule"]
            name = rule.get("conditions", {}).get("object")
            named = objects[name] if isinstance(name, str) else None
            add("decision-rule", rule_id, original["revision"], original, scope, "decision_rules",
                dict(rule_scope={key: rule[key] for key in RULE_SCOPE}, expiry=rule["expiry"],
                     **({"match": named} if named else {})),
                "UNKNOWN" if missing or fields.count(rule["field"]) > 1 else "ELIGIBLE",
                "the rule can apply; the request does not give: " + ", ".join(missing) if missing else
                "multiple current rules match; owner decision required" if fields.count(rule["field"]) > 1 else
                "one current rule matches the exact typed field and conditions",
                state.get("decision_events", {}).get(original.get("event_id"), {}).get("time"))
        rules = {}
    for rule_id, revisions in rules.items():
        for original in revisions:
            rule = original["rule"]
            if original.get("actor") != store.actor:
                continue
            if rule["field"] not in resolved:
                resolved[rule["field"]] = resolve_decision_rule(
                    state, project=store.key, domain=context.get("domain"),
                    operation=operation or scope.get("purpose"), field=rule["field"],
                    purpose=context.get("purpose"), conditions=context)
            result = resolved[rule["field"]]
            if original not in result["matches"]:
                continue
            add("decision-rule", rule_id, original["revision"], original, scope, "decision_rules",
                dict(rule_scope={key: rule[key] for key in RULE_SCOPE}, expiry=rule["expiry"]),
                "ELIGIBLE" if result["rule"] else "UNKNOWN", result["reason"],
                state.get("decision_events", {}).get(original.get("event_id"), {}).get("time"))

    # A choice between options stays valid in each later session of the same actor and object.
    if (scope.get("object") or objects is not None) and only is None:
        from .decisions import choice_states

        events = state.get("decision_events", {})
        for choice in choice_states(events, store.actor):
            chosen = scope if objects is None and choice["object"] == scope["object"] else recall_scope(choice)
            if outside(chosen):
                continue
            event = events[choice["event_id"]]
            reopen = choice["status"] == "reopen"
            add("option-decision", choice["event_id"], event["sequence"], event, chosen, "decision_events",
                {key: choice[key] for key in ("question_id", "option_id", "status", "agrees_with_recommendation",
                                              "outcome_event_ids")},
                "STALE" if reopen else "UNKNOWN",
                "an observation contradicts the expected outcome" if reopen else "historical choice of the owner",
                event.get("time"))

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
        if outside(original_scope):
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
                    found[affected].update(eligibility="STALE", reason=reason,
                                           **({"pins": "changed"} if "pins" in found[affected] else {}))

    rows = sorted(found.values(), key=lambda row: (
        row["recorded_at"] is None, row["recorded_at"] or 0, row["reference"]["kind"],
        row["reference"]["id"], str(row["reference"]["revision"]),
    ))
    if bounds:
        rows = [row for row in rows if recall_in_bounds(row, bounds)]
    return dict(references=rows, diagnostics=sorted(set(diagnostics)))


MEMORY_ROLES = {
    "working-state": "working",
    **dict.fromkeys(("case-memory", "failure", "reported-work", "stage-result", "private-log"), "episodic"),
    **dict.fromkeys(("knowledge", "document"), "semantic"),
    **dict.fromkeys(("procedure", "procedure-revision", "helper"), "procedural"),
    **dict.fromkeys(("decision", "decision-route", "option-decision", "decision-rule", "conflict", "report-preference"),
                    "decision"),
}
RELATED_KINDS = (*MANDATORY_KINDS, "case-memory", "decision", "option-decision", "failure", "reported-work", "knowledge",
                 "decision-route", "stage-result", "working-state", "private-log")
# The kinds of a reference whose ID names a task or a record.
TASK_KINDS = ("case-memory", "failure", "working-state", "reported-work")
RECALL_PAGE = 200
PASSAGE_PAGE = passages.PAGE
PASSAGE_SOURCES = ("documents", "helpers")
# The words near one absent word that a page shows. `--limit all` gives each one.
NEAR_WORDS = 100
EVERY_MATCH = 10**9
RECALL_INPUT = "supply the complete text of the request on standard input"
RECALL_SOURCES = ("tasks", "documents", "helpers", "procedures", "preferences", "knowledge")


def reported_row(ident, job, row):
    """Return one reported record for the start text of a session. A result with a path or a protected word stays in the record."""
    given = job["reported"]
    result = reported_work.result_text(given, PRIVATE_TEXT)
    points = given.get("open_points")
    return dict(task=ident, object=row["scope"].get("object"), status=reported_work.STATUS,
                result=None if result is None else shortened(result),
                open_points=len(points) if isinstance(points, list) else None)


def session_records(store, state):
    """Return the recorded work of the caller's session for a new or a compacted context, without a check of the results.

    `eng_sk recall` gives the same records with their references. This function reads the journal and opens no result file.
    """
    state = readable_journal(store, state)
    rows, unreadable, private = {}, len(state["unreadable"]["defects"]), set()
    for ident, job in state["jobs"].items():
        try:
            if own_job(store, job):
                scope = job_recall_scope(job)
                digest(scope)
                rows[ident] = dict(scope=scope, memory=None, reference=None)
                unreadable += failed_attempts(job)[1]
        except RECORD_ERRORS:
            unreadable += 1
    for row in rows.values():
        # The start text enters each session without a request, so it gives no path and no protected word.
        if isinstance(name := row["scope"].get("object"), str) and PRIVATE_TEXT.search(name):
            private.add(name)

    def shown(row):
        return {**row, "object": None} if isinstance(row["object"], str) and row["object"] in private else row

    attempts = {ident: found for ident in rows if (found := attempt_causes(ident, state["jobs"][ident]))}
    others = other_session_tasks(store, state, lambda name: True)
    replaced = reported_work.replacements(store, state)[0]
    counterexamples, _, malformed = recorded_counterexamples(store, state, rows)
    unreadable += len(malformed)
    return dict(
        total=len(rows), **({"unreadable_records": unreadable} if unreadable else {}),
        **({"withheld_objects": len(private)} if private else {}),
        unfinished=[{**{key: shown(item)[key] for key in ("task", "object", "status")}, "effect": {"state": item["effect"]["state"]},
                     "target": item["effect"]["target"]}
                    for item in sorted(unfinished_work(store, state, rows)[0],
                                       key=lambda item: -(job_clock(state["jobs"][item["task"]]) or 0))],
        failures=[{"cause": item["cause"], "object": shown(item)["object"], "operation": item["operation"],
                   **group_row(item)} for item in failure_groups(
            store, state["jobs"], attempts, {ident: row["scope"].get("object") for ident, row in rows.items()})],
        counterexamples=[{key: item[key] for key in ("operation", "reason", "status") if key in item} for item in counterexamples],
        reported=[{**shown(reported_row(ident, state["jobs"][ident], rows[ident])),
                   **({"replaced_by": replaced[ident]} if ident in replaced else {})} for ident in sorted(
            (ident for ident in rows if reported_work.is_view(state["jobs"][ident])),
            key=lambda ident: (ident in replaced, -state["jobs"][ident]["recorded_at"]))],
        other_sessions_next=other_sessions_next(store, others, None))


class EveryObject(dict):
    """Give the same match for each recorded object, and for a task without one: the command names no object."""

    def __missing__(self, recorded):
        # The rank of a partial match: an owner rule on one object stays a rule that can apply.
        self[recorded] = dict(rank=2, reason="the command names no object; it gives each task", terms=[])
        return self[recorded]


OWN_SESSION = object()


def next_call(tool, **changes):
    """Name the next call of a tool: the same inputs with these changes."""
    return f"{tool} with the same inputs and {json.dumps(changes)}"


def recall_command(store, text, *, operation=None, task=None, after=None, sources=(), limit=None, session=OWN_SESSION):
    """Write the complete command. A text of `-` names the standard input, and None gives each task."""
    session = store.session if session is OWN_SESSION else session
    named = () if tuple(sources) == ("tasks",) else ("all",) if tuple(sources) == RECALL_SOURCES else sources
    options = [part for name, value in (*(("--source", name) for name in named), ("--operation", operation),
                                        ("--task", task), ("--limit", limit and str(limit)),
                                        ("--after", after))
               if value for part in (name, value)]
    # A space keeps a text such as "-5.2-3" an argument and not an option.
    text = " " + text if text and text.startswith("-") and text != "-" else text
    return shlex.join(["eng_sk", *session_option(session), "recall", *([] if text is None else [text]), *options])


def related_recall(store, state, text, *, operation=None, task=None, observations=None):
    """Return every reference to earlier work on an object that the request names, in a stable order.

    `task` names a verified current task. Only a record with the scope and the pins of that task can be ELIGIBLE.
    Without a text, each task of the project, user and session matches.
    """
    from .decision_memory import prompt_decision

    state = readable_journal(store, state)
    objects = EveryObject() if text is None else RelatedObjects(*request_names(text))
    parts = ([], []) if text is None else request_parts(text)
    tasks = named_tasks(state, *parts)
    job = state["jobs"][task] if task else {}
    scope = job_recall_scope(job) if task else recall_scope({}, purpose=operation)
    projection = recall_projection(store, state, scope, current_request=job.get("request"),
                                   observations={} if observations is None else observations,
                                   operation=job.get("operation") or operation, objects=objects, tasks=tasks)
    merged = {}
    newest = sorted(projection["references"], key=lambda row: -(row["recorded_at"] or 0))
    for row in sorted(newest, key=lambda row: row.get("match", {}).get("rank", 0)):
        # One decision can serve several stages and tasks: give one row and each scope.
        first = merged.setdefault(digest(row["reference"]), row)
        if first is row:
            continue
        first.setdefault("other_scopes", []).append(row["scope"])
        if row.get("task") not in (None, first.get("task"), *first.get("other_tasks", ())):
            first.setdefault("other_tasks", []).append(row["task"])
        if row["eligibility"] == "STALE":
            first.update(eligibility="STALE", reason=row["reason"])
    replaced, circles = reported_work.replacements(store, state)
    for row in merged.values():
        if row["reference"]["kind"] in TASK_KINDS and (later := replaced.get(row["reference"]["id"])):
            row["replaced_by"] = later
    rows = sorted(merged.values(), key=lambda row: (
        RELATED_KINDS.index(row["reference"]["kind"]) if row["reference"]["kind"] in MANDATORY_KINDS else 2,
        row["reference"]["kind"] == "decision-rule" and row["eligibility"] != "ELIGIBLE", row.get("match", {}).get("rank", 0),
        "replaced_by" in row,
        RELATED_KINDS.index(row["reference"]["kind"]),
        row["eligibility"] == "STALE",
        row["eligibility"] != "ELIGIBLE",
        row.get("pins") != "verified",
        bool(task) and row["scope"] != scope,
        row["recorded_at"] is None, -(row["recorded_at"] or 0),
        str(row["reference"]["id"]), str(row["reference"]["revision"]),
    ))
    hints = {}
    for row in rows:
        ref = row["reference"]
        if ref["kind"] in {"decision", "option-decision"}:
            hints[ref["id"]] = prompt_decision(store, state, row, PRIVATE_TEXT)
        if "match" in row:
            row["match"] = {key: row["match"][key] for key in ("reason", "terms")}
    matched = {name: match["rank"] == RESTRICTED for name, match in objects.items() if match}
    commands = [recall_command(store, None if text is None else "-", operation=operation, task=task)]
    for candidate in () if text is None else (text.strip(), objects.short_text()):
        # Offer a shorter text only when it finds the same objects.
        again = RelatedObjects(*request_names(candidate))
        found = {name: match["rank"] == RESTRICTED for name in objects if (match := again[name])}
        if candidate and candidate.isprintable() and found == matched and again.quantities() == objects.quantities() and (
                not tasks or named_tasks(state, *request_parts(candidate)).keys() == tasks.keys()):
            commands.insert(0, recall_command(store, candidate, operation=operation, task=task))
    named = None if text is None else RelatedObjects(*request_names(text))
    others = other_session_tasks(store, state, lambda name: named is None or isinstance(name, str) and name.strip() and (
        named[name] or {}).get("rank", RESTRICTED) != RESTRICTED, {
            ident for ident, match in tasks.items() if match["rank"] != RESTRICTED})
    related = dict(references=rows, diagnostics=projection["diagnostics"], objects=objects, commands=commands, replacement_circles=circles,
                   other_sessions=other_sessions(others), other_sessions_next=other_sessions_next(
                       store, others, None if text is None else text.strip()))
    asked = asked_objects(objects, *parts)
    related.update(asked=asked, tasks={
        ident for ident, match in tasks.items() if match["rank"] != RESTRICTED and own_job(store, state["jobs"][ident])})
    exclusions, unread, omitted = [], [], 0
    for ident, row in task_rows(state, related).items():
        found, fields, withheld = recorded_exclusions(state["jobs"][ident].get("request", {}).get("conditions"))
        exclusions += [dict(text=value, origin="task", memory=row["memory"], reference=row["reference"], task=ident,
                            object=row["scope"].get("object"), scope=item_scope(row)) for value in found]
        omitted += len(withheld)
        reasons = [f"the field {key} of task {ident} holds a value that is no text" for key in fields]
        reasons += [f"{withheld.count(key)} of the texts in the field {key} of task {ident} hold a path or a protected word"
                    for key in dict.fromkeys(withheld)]
        unread += [dict(field="exclusions", reason=reason, search=task_status_command(store, ident)) for reason in reasons]
    attempts = {ident: attempt_causes(ident, state["jobs"][ident]) for row in rows
                if row["reference"]["kind"] == "failure" and asked_row(related, row)
                and (ident := row["reference"]["id"]) in state["jobs"]}
    refuted, gaps, malformed = recorded_counterexamples(store, state, task_rows(state, related))
    return dict(related, decision_hints=hints, parts=parts, exclusions=exclusions, unread_exclusions=unread,
                withheld_exclusions=omitted, attempts=attempts, causes=failure_groups(store, state["jobs"], attempts),
                counterexamples=refuted, counterexample_gaps=gaps,
                diagnostics=sorted({*projection["diagnostics"], *malformed}))


def task_status_command(store, ident):
    return shlex.join(["eng_sk", *session_option(store.session), "status", ident])


def replaced_mark(row):
    """Return the later records that replace a task, as one field. A task without them gets no field."""
    return {"replaced_by": row["replaced_by"]} if "replaced_by" in row else {}


def item_scope(row):
    """Return the recorded identity of a task without its object: two items can share one object name."""
    return {key: value for key, value in row["scope"].items() if key != "object" and value is not None}


def asked_objects(objects, goals, limits):
    """Give the match of each recorded object that the goal of a request names. A restriction names no subject."""
    goal = RelatedObjects(goals) if limits else None
    return {name: match for name, match in objects.items() if match and match["rank"] != RESTRICTED
            and (goal is None or not names_object(goals, FUNCTION_WORDS | GENERIC_WORDS) or goal[name])}


def asked_row(related, row):
    """True when a record belongs to an object or to a task that the goal of the request names."""
    return row["scope"].get("object") in related["asked"] or row.get("task") in related["tasks"]


def task_rows(state, related):
    """Return one reference for each earlier task that the request asks for: the outcome when one exists."""
    order, found = TASK_KINDS, {}
    for row in related["references"]:
        kind, ident = row["reference"]["kind"], row["reference"]["id"]
        if kind in order and ident in state["jobs"] and asked_row(related, row):
            if ident not in found or order.index(kind) < order.index(found[ident]["reference"]["kind"]):
                found[ident] = row
    return found


def dependent_stages(state, ref):
    """Return the stages of the recorded route that need one stage, and the stages that do not."""
    record = state["decision_routes"].get(digest([ref.get("route_id"), ref.get("route_revision")]))
    if not record:
        return None
    needs = {stage["id"]: set(stage["prerequisites"]) for stage in record["route"]["stages"]}
    blocked, size = {ref["stage_id"]}, 0
    while len(blocked) > size:
        size = len(blocked)
        blocked |= {ident for ident, before in needs.items() if before & blocked}
    return ([ident for ident in needs if ident in blocked and ident != ref["stage_id"]],
            [ident for ident in needs if ident not in blocked])


def named_subject(goals, asked, recorded):
    """Return the state of the subject and its gaps. Words decide; two candidates stay two candidates."""
    if not names_object(goals, FUNCTION_WORDS | GENERIC_WORDS) and not asked:
        return "not_named", [dict(field="subject", reason="the request names no object")]
    gaps, request = [], RelatedObjects(goals)
    for name in recorded:
        request.match(name)
    absent = list(dict.fromkeys(f"{row.word} {row.number}{row.suffix}" for row in request.identifiers
                                if row.basis != "range" and row not in request.recorded))
    # Give the spelling of the request when the name stands beside its number.
    source = ". ".join(goals)
    shown = [found[0] if (found := re.search(r"[\s_-]*0*".join(map(re.escape, label.split(" ", 1))), source, re.I))
             else label for label in absent[:RECALL_PAGE]]
    absent = shown + [f"{len(absent) - len(shown)} more names of the request"] * (len(absent) > len(shown))
    if not asked:
        return "not_recorded", [dict(field="subject", reason="no record of this project, user and session holds the object"
                                     + (": " + ", ".join(absent) if absent else ""))]
    groups = {}
    complete = [set(" ".join(match["terms"]).split()) for match in asked.values() if match["rank"] < 2]
    for name, match in asked.items():
        terms = set(" ".join(match["terms"]).split())
        if match["rank"] >= 2 and not any(terms <= known for known in complete):
            groups.setdefault(frozenset(terms), []).append(name)
    unclear = [names for names in groups.values() if len(names) > 1]
    gaps += [dict(field="subject", reason="the request does not decide between: " + "; ".join(names)) for names in unclear]
    if absent:
        gaps.append(dict(field="subject", reason="no record holds an object that the request names: " + ", ".join(absent)))
        # Each match gives a part of a recorded name, and the request names its object with a number that no record holds.
        if all(match["rank"] >= 3 for match in asked.values()):
            return "not_recorded", gaps
    return "ambiguous" if unclear else "named", gaps


NO_REQUEST = "no request exists: the command gives no text"


def project_context(store, state, text, related, rows, sources, *, operation=None, limit=RECALL_PAGE, more=None, described=None):
    """Group the references of one request: subject, goal, kinds of work, permissions, limits, instructions, failures, earlier work and gaps.

    The function reads the journal snapshot and the rows of the searched sources. It fills no gap. `described` is the reply of
    `described_function` for a text that describes a function.
    """
    state = readable_journal(store, state)
    (goals, limits), asked, jobs = related["parts"], related["asked"], state["jobs"]
    recorded, occurrences = [], {}
    for job in jobs.values():
        try:
            scope = job_recall_scope(job) if own_job(store, job) else None
        except (AttributeError, TypeError):
            continue
        if scope:
            recorded.append(scope["object"])
            if type(scope["object"]) is str and scope["object"] in asked and scope.get("occurrence") is not None:
                occurrences.setdefault(scope["object"], {})[str(scope["occurrence"])] = None
    recorded += [name for name in related["objects"] if name not in recorded]
    if text is None:
        subject_state, gaps, occurrences = "not_named", [dict(field="subject", reason="the command names no object; it gives each task")], {}
    else:
        subject_state, gaps = named_subject(goals, asked, dict.fromkeys(name for name in recorded if type(name) is str))
    if related["tasks"] and not asked:
        subject_state, gaps = "named", [dict(field="subject", reason="the request names a task by its operation or its ID, and no recorded object")]
    words = {term.text for clause in goals for term in object_terms(clause)}
    for name, values in occurrences.items():
        if len(values) > 1 and not any((terms := {term.text for term in object_terms(value)}) and terms <= words for value in values):
            subject_state = "ambiguous"
            gaps.append(dict(field="subject", reason=f"the request does not decide between the occurrences of {name}: "
                                                     + "; ".join(values)))
    # The part of a text that describes a function gives no route, no kind of work and no permission.
    order, work_parts = text, related["parts"]
    if described:
        order = described["order"]
        work_parts = request_parts(order)
        goals, limits = [described["text"], *(goal for goal in work_parts[0] if goal not in described["text"])], work_parts[1]
    selected = classify_prompt(order) or {} if order else {}
    goal = dict(text=". ".join(goals) or None, operation=selected.get("operation") or operation, mode=selected.get("mode"))
    if goal["text"] is None:
        gaps.append(dict(field="goal.text", reason=NO_REQUEST if text is None else "the request holds restrictions and no goal"))
    if goal["operation"] is None:
        gaps.append(dict(field="goal.operation", reason=NO_REQUEST if text is None else "no route of the harness agrees with the words of the request; "
                                                        "read the goal and select the operation"))

    exclusions = [dict(text=value, origin="request", memory="working") for value in limits] + related["exclusions"]
    exclusions += [dict(text=row["hit"].exclusion, origin="document", memory=row["memory"], reference=row["reference"],
                        locator=row["reference"]["id"]) for row in rows if "hit" in row and row["hit"].exclusion]
    gaps += related["unread_exclusions"]

    files = [dict(origin="file", memory="procedural", path=os.path.relpath(path, store.project), sha256=pin,
                  reason="an instruction file of the project or the computer; read it before the work")
             for path, pin in resolve(store, state)["rule_files"].items()]
    instructions = list(files)
    for row in related["references"]:
        if row["reference"]["kind"] == "decision-rule":
            original = next((item for item in state["decision_rules"].get(row["reference"]["id"], ())
                             if digest(item) == row["reference"]["digest"]), {})
            rationale = original.get("rule", {}).get("rationale")
            if isinstance(rationale, str) and private_report(rationale):
                rationale = None
                gaps.append(dict(field="instructions.rationale", reference=row["reference"],
                                 reason="the recorded rule rationale contains private text"))
            instructions.append(dict(text=rationale, field=row["rule_scope"]["field"],
                                     owner=original.get("rule", {}).get("owner"), event_id=original.get("event_id"),
                                     origin="decision-rule", memory=row["memory"], reference=row["reference"],
                                     eligibility=row["eligibility"], reason=row["reason"]))

    failures, earlier, changed, unconfirmed = [], [], [], []
    for row in related["references"]:
        kind, ident = row["reference"]["kind"], row["reference"]["id"]
        if kind not in {"failure", "case-memory"} or ident not in jobs or not asked_row(related, row):
            continue
        job = jobs[ident]
        item = dict(task=ident, object=row["scope"].get("object"), scope=item_scope(row), memory=row["memory"],
                    reference=row["reference"], **replaced_mark(row))
        if kind == "failure":
            attempts = related["attempts"][ident]
            cause, missing = (attempts[-1]["cause"], None) if attempts else failure_cause(ident, job)
            item.update(status=row["status"], cause=cause, causes=task_causes(attempts), attempts=len(attempts))
            if missing := cause_gap(ident, attempts) or missing:
                gaps.append(dict(field="failures.cause", reason=missing, task=ident, search=task_status_command(store, ident)))
            if "failed_status" in row:
                item.update(failed_status=row["failed_status"], reason=row["reason"])
            if action := row.get("unresolved", {}).get("action"):
                item["action"] = action
            ref = job.get("stage_ref")
            if ref and STAGE_FIELDS <= ref.keys():
                item["stage"] = ref["stage_id"]
                if stages := dependent_stages(state, ref):
                    item["blocks"], item["independent"] = stages
                else:
                    gaps.append(dict(field="failures.blocks", task=ident,
                                     reason=f"the recorded route of task {ident} is unavailable"))
            failures.append(item)
            continue
        conditions = job.get("request", {}).get("conditions") or {}
        if not isinstance(conditions, dict):
            gaps.append(dict(field="conditions", task=ident, search=task_status_command(store, ident),
                             reason=f"the conditions of task {ident} are no object"))
            conditions = {}
        conditions = {key: value for key, value in conditions.items() if key not in (*RECALL_KEYS, *RECALL_CONTEXT_KEYS)}
        item["conditions"] = {key: value for key, value in conditions.items()
                              if value is None or type(value) in (str, int, float, bool)
                              or isinstance(value, list) and all(isinstance(part, str) for part in value)}
        if private := sorted(key for key, value in item["conditions"].items() if PRIVATE_TEXT.search(
                "\n".join(f"{key}={part}" for part in (value if isinstance(value, list) else [value])))):
            item["conditions"] = {key: value for key, value in item["conditions"].items() if key not in private}
            gaps.append(dict(field="conditions", task=ident, search=task_status_command(store, ident),
                             reason=f"the conditions {', '.join(private)} of task {ident} hold a path or a protected word"))
        if other := sorted(conditions.keys() - item["conditions"].keys()):
            item["other_conditions"] = other
        if row["pins"] == "verified":
            earlier.append(dict(item, authority="NONE",
                                reason="method, input and artifact pins agree now; check the scope before reuse"))
        else:
            (changed if row["pins"] == "changed" else unconfirmed).append(dict(item, state=row["pins"], reason=row["reason"]))

    from .requests import obligation_rows

    work = request_work(order or "", work_parts)
    if described:
        gaps.append(dict(field="work.permissions", reason="the text describes a function; the description is no order"))
    if not work["kinds"]:
        gaps.append(dict(field="work.kinds", reason=NO_REQUEST if text is None else "the English and French words of the request name no kind of work; read the request"))
    if silent := [name for name, row in work["permissions"].items() if row["state"] == "not_stated"]:
        gaps.append(dict(field="work.permissions", reason=NO_REQUEST if text is None else f"no word of the request states {', '.join(silent)}; a synonym, another "
                                                          "language or an implicit wish gives not_stated"))
    work.update(obligations=obligation_rows(route_obligations(selected, work)), authority="NONE")

    reported = []
    for row in related["references"]:
        ident = row["reference"]["id"]
        if row["reference"]["kind"] != "reported-work" or ident not in jobs or not asked_row(related, row):
            continue
        job = jobs[ident]
        stated, withheld, nested = reported_work.readable_parts(job["reported"], PRIVATE_TEXT)
        if row["scope"].get("object") is None and "object" in job["reported"]:
            withheld.insert(0, "object")
        read = status_command(store, ident, "record")
        reported.append(dict(status=reported_work.STATUS, task=ident, revision=job["revision"], object=row["scope"].get("object"), **stated,
                             missing=[{key: item for key, item in gap.items() if key != "id"} for gap in job["missing"]],
                             memory=row["memory"], reference=row["reference"], authority="NONE", reason=row["reason"], read=read,
                             **replaced_mark(row)))
        gaps += [dict(field=f"reported_work.{name}", task=ident, search=read,
                      reason=f"the field {name} of the record {ident} holds a path, a protected word or no readable text")
                 for name in dict.fromkeys(withheld)]
        gaps += [dict(field=f"reported_work.{name}", task=ident, search=read,
                      reason=f"the field {name} of the record {ident} holds more than {reported_work.DEPTH} lists or objects inside each other")
                 for name in nested]
    reported.sort(key=lambda item: "replaced_by" in item)
    recalled = {row["reference"]["id"] for row in related["references"] if row["reference"]["kind"] in TASK_KINDS and asked_row(related, row)}
    gaps += [dict(field="reported_work.replaces", tasks=circle, reason=reported_work.circle_reason(circle))
             for circle in related["replacement_circles"] if recalled & set(circle)]
    gaps += same_causes(store, jobs, related["attempts"])[2]

    decisions, unread = object_decisions(store, state, asked, PRIVATE_TEXT)
    gaps += [dict(field="decisions", reason=reason) for reason in unread]
    gaps += related["counterexample_gaps"]
    unfinished, open_gaps = unfinished_work(store, state, {
        ident: row for row in related["references"] if row["reference"]["kind"] == "working-state"
        and (ident := row["reference"]["id"]) in jobs and asked_row(related, row)})
    gaps += open_gaps
    read = ", ".join(row["source"] for row in sources if row["outcome"] != "not_searched" or row["source"] == "tasks")

    def listed(name, items, least=0):
        if not items:
            gaps.append(dict(field=name, reason=f"the searched sources hold no record: {read}"))
        return part(items, least)

    def part(items, least=0):
        shown = items[:max(limit, least)]
        return dict(total=len(items), items=shown, **({"more": more} if len(shown) < len(items) else {}))

    groups = failure_groups(store, jobs, related["attempts"], {row["task"]: row["object"] for row in failures})
    result = dict(subject=dict(text=selected.get("subject") or goal["text"], state=subject_state,
                               objects=[name for name in asked if name is not None],
                               **({"tasks": sorted(related["tasks"])} if related["tasks"] else {})), goal=goal, work=work,
                  exclusions=listed("exclusions", exclusions), instructions=listed("instructions", instructions, len(files)),
                  decisions=listed("decisions", decisions),
                  failures=dict(listed("failures", failures), groups=part(groups)),
                  counterexamples=part(related["counterexamples"]), unfinished=part(unfinished), earlier_work=listed("earlier_work", earlier),
                  reported_work=part(reported),
                  changed_sources=listed("changed_sources", changed), unconfirmed_work=part(unconfirmed))
    for row in sources:
        # The context reads the journal for each search, also when the caller selects another source.
        if row["outcome"] in {"not_searched", "incomplete", "unavailable"} and (
                row["source"] != "tasks" or row["outcome"] != "not_searched"):
            gaps.append(dict(field="sources", source=row["source"], reason=row.get("reason") or "the request did not select "
                             "this source", **({"search": row["search"]} if "search" in row else {})))
    return dict(result, gaps=gaps)


def found_row(source, kind, ident, revision, original, match, reason, **fields):
    """Shape one reference of a source outside the journal. A match by words grants no reuse and no permission."""
    return dict(source=source, reference=dict(kind=kind, id=ident, revision=revision, digest=original),
                match={key: match[key] for key in ("reason", "terms")}, eligibility="UNKNOWN", reason=reason,
                authority="NONE", memory=MEMORY_ROLES.get(kind), **fields)


def passage_rows(store, source, ask, shape):
    """Return a row for each passage of the project files that agrees with a request, the unread files and the state of its words.

    The state also gives `reading`, the files of this call, and `languages`, the languages of the functions.

    `shape` gives the reference ID and the fields of one hit. `passages.complete` writes the text of the shown rows.
    """
    index = passages.Passages(store, source)
    hits, words = passages.search(index, ask)
    rows, kind = [], {"documents": "document", "helpers": "helper"}[source]
    for hit in hits:
        place, lines = f"{hit.name}#L{hit.first}" + (f"C{hit.column}" if hit.column else ""), f"L{hit.first}" + (f"-L{hit.last}" if hit.last > hit.first else "")
        ident, reason, fields = shape(hit, place, lines)
        if hit.equal:
            fields["equal_functions"] = hit.equal
        if folder := index.tests.get(hit.name):
            fields["origin"], reason = "test data", f"{reason}; the folder {folder} holds the tests of a program"
        rows.append(found_row(source, kind, ident, hit.pin, hit.pin, hit.match, reason, hit=hit, **fields))
    return rows, index.unread + [name + " (changed during the search)" for name in sorted(index.changed)], dict(
        words, reading=index.reading, languages=index.languages)


def find_documents(store, state, ask, objects=()):
    """Find the lines that name an identifier of the request, and the passages that hold its words.

    A passage that names an identifier or a recorded object of the request, in `objects`, gives its restriction.
    """
    def shape(hit, place, lines):
        if hit.identifier or any(passages.names_in(hit, name) for name in objects):
            hit.exclusion = " ".join(part for part in passages.SENTENCE.split(hit.passage()) if restriction_line(part)) or None
        return place, f"words of the {'line' if hit.named else 'passage'} match; read the document before use", dict(locator=lines)

    return passage_rows(store, "documents", ask, shape)


def find_helpers(store, state, ask):
    """Find a function, a method or a class by its name and description, and a project script by its names. No file runs."""
    def shape(hit, place, lines):
        name, found = hit.row[4:6]
        if name is None:
            return hit.name, "a name matches; read the script and its inputs before use", dict(labels=found)
        return place, "the name or the description matches; read the function and its callers before use", dict(
            locator=lines, labels=[name])

    return passage_rows(store, "helpers", ask, shape)


def find_programs(project, ask, size):
    """Return the keys `programs` and `libraries` of a search of functions, each with its total and at most `size` rows.

    A program of the table of pyproject.toml stands before another program. An absent program of this table gives the
    program of its entry `instead`. A program that the computer no longer has gives no row.
    """
    from . import programs

    def best(rows):
        hits = passages.search(passages.ProgramWords(rows), ask)[0] if rows else []
        return {hit.name: hit for hit in hits}

    libraries = programs.libraries()
    libraries = [dict(name=name, work=libraries[name]) for name in best(libraries)]
    result = dict(libraries=dict(total=len(libraries), rows=libraries[:size]))
    stored = programs.read(project)
    if stored is None:
        return dict(result, programs=dict(status="not_checked", command="eng_sk programs"))
    installed, absent = stored["programs"], stored["absent"]
    hits = best({name: row["work"] for name, row in (*installed.items(), *absent.items())})
    found = {}
    for name in sorted(hits, key=lambda name: (hits[name].few, not (name in absent or installed[name].get("table")))):
        if name in absent:
            name = absent[name].get("instead")
        if name in installed and name not in found and shutil.which(installed[name]["program"]):
            row = installed[name]
            found[name] = dict(name=name, work=row["work"], example=row["example"])
    rows = list(found.values())
    return dict(result, programs=dict(total=len(rows), rows=rows[:size]))


def stated_texts(store, operation, revision, contract):
    """Return the texts of the author for the recall of a procedure, and name each text that the recall withholds."""
    from .procedure import command_line

    result = recall_metadata(contract, ("role", "owner", "entry"))
    if source := recall_metadata(contract, ("source",)).get("source"):
        result["procedure_source"] = source
    # The stage limits the role and the entry to a known role and a project file.
    private = [name for name in ("owner", "procedure_source") if type(value := result.get(name)) is str
               and (private_report(value) or reported_work.outside(value))]
    for name in private:
        del result[name]
    if private:
        result["withheld"] = dict(fields=private, reason="the text holds a path or a protected word",
                                  read=shlex.join(command_line(store.session, "show", operation, "--revision", revision)))
    return result


def find_procedures(store, state, ask):
    """Find a registered capability or a staged project procedure by its names."""
    from . import capabilities

    def best(*names):
        return min(filter(None, (ask(name) for name in names if isinstance(name, str))),
                   key=lambda match: match["rank"], default=None)

    rows, entries = [], capabilities.load()
    found = {ident: match for ident, entry in entries.items()
             if (match := best(ident, entry["operation"], entry["trigger"]))}
    current = capabilities.availability(store, state, entries) if found else {}
    for ident, match in found.items():
        entry = entries[ident]
        rows.append((match["rank"], ident, "", found_row(
            "procedures", "procedure", ident, entry["revision"], digest(entry), match,
            "a name matches; check inputs, scope and permission before use", operation=entry["operation"],
            trigger=entry["trigger"], entry_point=entry["entry_point"], available=current[ident]["available"],
            availability_reason=current[ident]["reason"])))
    for revision, stored in state["stages"].items():
        contract = stored["contract"]
        operation = contract["operation"]
        stated = contract.get("definition") if isinstance(contract.get("definition"), dict) else {}
        match = best(operation, contract.get("term"), stated.get("goal"), stated.get("subject"),
                     recall_metadata(contract.get("conditions"), ("object",)).get("object"))
        if match:
            active = state["active"].get(operation) == revision
            rows.append((match["rank"], operation, revision, found_row(
                "procedures", "procedure", operation, revision, digest(stored), match,
                "a name matches; check inputs, scope and permission before use", active=active, available=active,
                availability_reason="active revision" if active else "another or no revision is active",
                entry_point="eng_sk prepare " + operation, **stated_texts(store, operation, revision, contract))))
    rows.sort(key=lambda row: row[:3])
    return [row[-1] for row in rows], []


def find_preferences(store, state, ask, *, objects, task=None):
    """Give the writing profiles and the recorded owner preferences, except those of another object or request."""
    import writing_profile

    rows, unread = [], []
    everywhere = dict(reason="the preference applies to each object", terms=[])
    for scope, path in writing_profile.default_locations(store.project).items():
        if not path.exists() and not path.is_symlink():
            continue
        try:
            value = writing_profile.read_default(path, None, {*writing_profile.PROFILES,
                                                              *(("global",) if scope == "project" else ())})
            pin = digest(path.read_bytes())
        except (OSError, ValueError):
            unread.append(f"writing-profile:{scope} (invalid writing default)")
            continue
        rows.append(found_row("preferences", "report-preference", "writing-profile:" + scope, pin, pin, everywhere,
                              "recorded default of the " + ("project" if scope == "project" else "user"), value=value))
    for key, row in sorted(state.get("decision_preferences", {}).items()):
        if row.get("session") not in (None, store.session) or row.get("actor", store.actor) != store.actor:
            continue
        scope, match = row["scope"], everywhere
        if "object_id" in scope:
            match = objects[str(scope["object_id"])]
        elif "request_id" in scope and scope["request_id"] != task:
            job = state["jobs"].get(scope["request_id"])
            match = objects[job_recall_scope(job)["object"]] if job and own_job(store, job) else None
        if match:
            rows.append(found_row("preferences", "report-preference", "preference:" + key, row.get("revision"), digest(row),
                                  match, "recorded owner preference; compare its scope with the task", value=row["preference"],
                                  scope=scope))
    return rows, unread


def unread_sources(result, partial=False):
    """Name each source of a knowledge search that is not complete, with the count of the matches that it gave."""
    return [f"{row['kb']} ({safe_failure(ValueError((row.get('reason') or row['outcome']).replace('; ', '. ')))['reason']}"
            + (f"; {row['match_count']} matches stay outside the total, search this source alone"
               if partial and row.get("match_count") else "") + ")"
            for row in result["sources"] if not row["outcome"].startswith("complete") or partial and not row.get("revision")]


def find_knowledge(store, state, clauses, offset, count, size):
    """Read `count` matches of the knowledge collections from `offset`, with the total, the search snapshot and the recovery.

    The recovery names the causes of a search without a record and gives the records of its other steps.
    `size` is the page size of the whole recall. The search snapshot belongs to one page size.
    """
    from catalog_search import reference_row
    from mcp_catalog import coordinator
    from resources import query

    require("local" in resolve(store, state)["locations"], "local catalog access is disallowed by current policy")
    components.require_skills(store, state, components.KNOWLEDGE_SEARCH)
    require(components.effective(store, state, "mcp", components.KNOWLEDGE), "the knowledge server is off")
    words = " ".join(clauses).split()
    term = " ".join([word for word in words if names_object([word], FUNCTION_WORDS | GENERIC_WORDS)]
                    or [word for word in words if names_object([word])])
    with coordinator(None, query, project=store.project, session_id=store.session) as (call, _):
        inventory = call(None, "list_kbs", {})
        kept = [row["kb"] for row in inventory if "error" not in row and set(row["tools"]) - {"search_kbs"}]
        if not kept and not any("error" in row for row in inventory):
            return [], 0, None, ["no local knowledge collection is configured"], "unavailable", None
        if not kept:
            gaps = [f"{row['kb']} (unavailable)" for row in inventory if "error" in row]
            recovery = call(None, "search_kbs", dict(term=term, mode="auto", page_size=size)).get("recovery")
            return [], 0, None, gaps, "unavailable", recall_recovery(recovery, term, size)

        def page(start, **selection):
            return call(None, "search_kbs", dict(selection, term=term, mode="auto", page_size=size, offset=start,
                                                 recovery_limit=0 if size == EVERY_MATCH else size))

        def missing(result):
            return [(row.get("kb"), row.get("kind"), row.get("id")) for row in result.get("gaps", ())]

        # Without a source list, a source without a search index gets a part of the time and not all of it.
        result, gaps, selection = page(offset), [], {}
        recovery = result.get("recovery")
        stable = [row["kb"] for row in result["sources"] if row["outcome"].startswith("complete") and row.get("revision")]
        if result["page"]["snapshot"] is None and stable and len(stable) < len(result["sources"]):
            # A source that is not complete gives no stable pages. Page through the others and name this source.
            gaps, selection = unread_sources(result, partial=True), dict(sources=stable)
            result = page(offset, **selection)
        versions = {row["kb"]: row.get("revision") for row in result["sources"]}
        hits, absent = result["matches"], missing(result)
        if absent and count < size:
            # A record that cannot be read keeps its place in the pages. Find the places after this part.
            following = page(offset + count, **selection)
            later = {(row["kb"], row["kind"], row["id"]) for row in following["matches"]} | set(missing(following))
            hits = [row for row in hits if (row["kb"], row["kind"], row["id"]) not in later]
            absent = [key for key in absent if key not in later]
    rows = []
    for hit in hits:
        found = reference_row(hit, versions)
        rows.append(found_row(
            "knowledge", "knowledge", f"{hit['kb']}/{hit['kind']}/{hit['id']}",
            hit["revision"] if hit["revision"] is not None else versions.get(hit["kb"]), digest(hit["record"]),
            dict(reason="; ".join(filter(None, (hit["match_explanation"]["method"],
                                                ", ".join(map(str, hit["match_explanation"]["matched_fields"] or ())),
                                                f'a match of the corrected text "{hit["match_explanation"]["corrected"]}" and not of the typed text'
                                                if hit["match_explanation"].get("corrected") else ""))),
                 terms=[]),
            "a search match; open the source record before use", metadata=found.get("metadata", {}), expand=found["expand"]))
    for key in absent:
        rows.append(found_row("knowledge", "knowledge", "/".join(map(str, key)), versions.get(key[0]), None,
                              dict(reason="the record cannot be read", terms=[]), "the record cannot be read"))
    gaps += unread_sources(result)
    # The first search names each source, also a source without a stable page.
    return rows[:count], result["page"]["total"], result["page"]["snapshot"], gaps, "incomplete", recall_recovery(
        recovery if "recovery" in result or not result["page"]["total"] else None, term, size)


def recall_recovery(recovery, term, size):
    """The recovery of a knowledge search without the command of this same recall, and with the call for the rest of its lists."""
    if not recovery:
        return recovery
    result = {name: value for name, value in recovery.items() if name != "earlier_work"}
    following = [row["next_offset"] for row in (recovery.get("page", {}), *recovery.get("causes", ())) if row.get("next_offset")]
    if following:
        result["rest"] = dict(tool="search_kbs", arguments=dict(
            term=term, mode="auto", page_size=size, recovery_limit=size, recovery_offset=min(following)))
    return result


def recall_page(store, state, text, *, operation=None, task=None, after=None, sources=(), limit=None, tool=None, retry=True):
    """Answer `eng_sk recall`: one page of the matches of each named source and the command for the next page.

    `context` groups the records for the request. `required` holds every owner rule and every conflict on each page. `sources` states what the command searched.
    `limit` is the number of references of a page, or "all". Without it, a page gives `PASSAGE_PAGE` rows of the documents, as many
    of the helpers and `RECALL_PAGE` rows of the other sources. Without a text, each task matches and the other sources stay unsearched.
    `tool` names the tool that asks: `next` then gives the next call of this tool.
    A file that changes during the search starts the search one more time.
    """
    require(resolve(store, state)["harness"], "harness off")
    if text is not None:
        text = text.strip()
        require(text, "supply the text of the request")
    if task is not None:
        require(task in state["jobs"] or not is_report(state, task), REPORT_ACTION)
        require(task in state["jobs"] and own_job(store, state["jobs"][task]), "unknown request ID")
    require(set(sources) <= {*RECALL_SOURCES, "all"}, "unknown recall source")
    require(limit in (None, "all") or type(limit) is int and limit > 0, "limit must be a positive number or all")
    size = {None: RECALL_PAGE, "all": EVERY_MATCH}.get(limit, limit)
    names = RECALL_SOURCES if "all" in sources else tuple(name for name in RECALL_SOURCES if name in sources) or ("tasks",)
    related = related_recall(store, state, text, operation=operation, task=task)
    journal = [dict(row, source="tasks") for row in related["references"]]
    required = [row for row in journal if row["reference"]["kind"] in MANDATORY_KINDS]
    clauses, _, subjects = request_names(text or "")
    clauses = clauses if subjects is None else subjects
    function = described_function(text, names)
    if function:
        clauses = [*clauses, *function["search"]]
    ask, matches, absent, states, pins = PassageMatch(clauses), {}, {}, {}, {}

    def outcome(name, total, gaps, unavailable=False):
        states[name] = dict(source=name, outcome="unavailable" if unavailable else "incomplete" if gaps else
                            "complete_with_results" if total else "complete_no_match", total=total)
        if gaps:
            states[name]["reason"] = "; ".join(gaps)

    readers = dict(
        tasks=lambda: (journal, related["diagnostics"]),
        documents=lambda: find_documents(store, state, ask, [name for name in related["asked"] if type(name) is str]),
        helpers=lambda: find_helpers(store, state, ask),
        procedures=lambda: find_procedures(store, state, ask),
        preferences=lambda: find_preferences(store, state, ask, objects=related["objects"], task=task))
    if text is None:
        states = {name: dict(source=name, outcome="not_searched", total=None, reason="a search needs a text")
                  for name in RECALL_SOURCES if name != "tasks"}
    for name in names:
        if name in readers and name not in states:
            try:
                found, gaps, *words = readers[name]()
            except (*CATALOGUE_ERRORS, AttributeError, ImportError) as error:
                found, gaps, words = [], [safe_failure(error)["reason"]], []
            matches[name] = found
            absent.update({name: row for row in words})
            pins[name] = len(found), gaps
            outcome(name, len(found), gaps)
    cursor, _, position = (after or "").partition(":")
    offset = int(position) if re.fullmatch(r"[0-9]{1,9}", position) else 0
    # The best passages stand before the other sources, and the rest of the passages after them.
    head = [row for name, found in matches.items() for row in (found[:PASSAGE_PAGE] if name in PASSAGE_SOURCES else found)]
    tail = [row for name in PASSAGE_SOURCES for row in matches.get(name, ())[PASSAGE_PAGE:]]
    given, snapshot, steady, recovery, count = Counter(), None, None, None, 0

    def room(source):
        if limit is not None:
            return size - given.total()
        return PASSAGE_PAGE - given[source] if source in PASSAGE_SOURCES else RECALL_PAGE - sum(
            number for name, number in given.items() if name not in PASSAGE_SOURCES)

    def part(rows):
        for number, row in enumerate(rows):
            if not room(row["source"]):
                return rows[:number]
            given[row["source"]] += 1
        return rows

    page, unsteady = part(head[offset:]), 0
    place, local = offset + len(page) - len(head), len(head) + len(tail)
    total = local
    if "knowledge" in names and text is not None:
        try:
            require(names_object(clauses), "the text names no object")
            found, count, snapshot, gaps, state_name, recovery = find_knowledge(
                store, state, clauses, max(0, place), max(1, room("knowledge")), size)
        except (*CATALOGUE_ERRORS, AttributeError, ImportError) as error:
            found, count, gaps, state_name = [], 0, [safe_failure(error)["reason"]], "unavailable"
        # Without a snapshot, the matches have no place in the pages. The page that ends the rows before them gives them.
        found = found[:room("knowledge")] if place == 0 and (page or not offset) or snapshot and place >= 0 else []
        page += found
        given["knowledge"] = len(found)
        unsteady = 0 if snapshot else len(found)
        total += count
        if count and snapshot is None:
            gaps.append("the matches have no stable continuation; use search_kbs for each match after the first page")
        # An unreadable record changes the outcome of its page. The other pages keep the same cursor.
        pins["knowledge"] = count, list(gaps)
        outcome("knowledge", count, gaps, state_name == "unavailable")
        steady = dict(states["knowledge"])
        gaps += [row["reference"]["id"] + " (record unavailable)" for row in page
                 if row["source"] == "knowledge" and row["reference"]["digest"] is None]
        outcome("knowledge", count, gaps, state_name == "unavailable")
        # The recall reads PostgreSQL when the project reads it alone, else the SQLite files. A project with both gets the state of each one.
        from database import answer, reads_server_alone
        databases = [dict(database="postgresql")] if reads_server_alone(store.project) else answer(
            store.project, "recall", {}, lambda *_: {}, None).get("databases")
        if databases:
            states["knowledge"]["databases"] = [dict(databases[0], outcome=states["knowledge"]["outcome"]), *databases[1:]]
    reachable = total if snapshot else local
    rest = offset + len(page) - unsteady - len(head) - (count if snapshot else 0)
    if rest >= 0:
        page += part(tail[rest:])
    if changed := passages.complete(page):
        if retry:
            return recall_page(store, state, text, operation=operation, task=task, after=after, sources=sources, limit=limit,
                               tool=tool, retry=False)
        for name in {row["source"] for row in page if "hit" in row and row["hit"].name in changed}:
            outcome(name, len(matches[name]), [*pins[name][1], *(f"{file} (changed during the search)" for file in sorted(changed))])
    repeat = text if text is None or len(text) <= MAX_HOOK_BYTES and "\0" not in text else "-"
    for name, row in states.items():
        if name in names and row["outcome"] != "not_searched":
            row["shown"] = given[name]
        if name in absent:
            row.update({key: absent[name][key] for key in ("languages", "reading") if absent[name][key] is not None})
            row["absent_words"], near = absent[name]["absent"], absent[name]["near"]
            if near:
                row["near_words"] = {word: dict(
                    words=found if limit == "all" else found[:NEAR_WORDS], total=len(found),
                    **({"more": recall_command(store, repeat, operation=operation, task=task, sources=(name,), limit="all")}
                       if limit != "all" and len(found) > NEAR_WORDS else {})) for word, found in near.items()}
            if main := absent[name]["main"]:
                row["main_words"] = main if main["together"] else dict(main, note="no match holds these words together" + (
                    f"; matches with fewer of them: {main['fewer']}" if main["fewer"] else ""))
        if few := sum(found["hit"].few for found in matches.get(name, ()) if "hit" in found):
            row["few_words"] = few
    receipt = digest([store.key, store.session, operation, task, digest(text), names, snapshot, required,
                      [row["reference"] for row in (*head, *tail)], pins])

    def command(**options):
        return recall_command(store, repeat, operation=operation, task=task, limit=limit, **options)

    if recovery and "rest" in recovery:
        recovery["rest"]["command"] = recall_command(
            store, repeat, operation=operation, task=task, sources=("knowledge",), limit="all")
    own = [job for job in readable_journal(store, state)["jobs"].values() if isinstance(job, dict) and own_job(store, job)]
    counts, without = {}, 0
    for job in own:
        try:
            name = job_recall_scope(job)["object"]
        except (AttributeError, TypeError):
            name = None
        counts[name] = counts.get(name, 0) + 1
        without += type(name) is not str or not name.strip()
    searched = "tasks" in names
    recorded = {row["scope"].get("object") for row in journal if row["reference"]["kind"] != "decision-rule"} | counts.keys()
    result = dict(
        **({key: related[key] for key in ("other_sessions", "other_sessions_next")} if related["other_sessions"] else {}),
        total=total, diagnostics=related["diagnostics"],
        searched=dict(tasks=len(own) if searched else 0, without_object=without if searched else 0, **(
            dict(compared=["object", "operation", "request ID"], every_task=f"{tool} without a text" if tool else recall_command(store, None))
            if searched and text is not None and not any(
                "match" in row and row["reference"]["kind"] != "decision-rule" for row in journal) else {})),
        objects=[dict(object=name, match=match["reason"], tasks=counts.get(name, 0)) for name, match in
                 sorted(related["objects"].items(), key=lambda item: (item[1] or {}).get("rank", 0))
                 if match and name in recorded],
        sources=[states.get(name) or dict(source=name, outcome="not_searched", total=None, search=command(sources=(name,)))
                 for name in RECALL_SOURCES],
        required=required, **({"recovery": recovery} if recovery else {}))
    # The gap of one unreadable knowledge record belongs to its page. The context is the same on each page.
    result["context"] = project_context(
        store, state, text, related, matches.get("documents", ()), [steady if steady and row["source"] == "knowledge" else row for row in result["sources"]],
        operation=operation, limit=size, more=recall_command(
            store, repeat, operation=operation, task=task, sources=names, limit="all"),
        described=function if function and function["order"] is not None else None)
    from . import goal_events

    if deliveries := goal_events.pending(store, state):
        result["context"]["goal_deliveries"] = deliveries
    for row in page:
        row.pop("hit", None)
    if repeat == "-" and not tool:
        result["next_input"] = RECALL_INPUT
    if after is not None and (cursor != receipt or not re.fullmatch(r"[0-9]{1,9}", position) or not 0 < offset < reachable):
        return dict(result, status="UNKNOWN", offset=None, references=[],
                    reason="the records changed or the cursor belongs to another search; start the search again",
                    next=f"{tool} without the cursor" if tool else command(sources=names))
    more = {}
    if "helpers" in names and text is not None:
        if after is None:
            more = find_programs(store.project, ask, {None: PASSAGE_PAGE, "all": EVERY_MATCH}.get(limit, limit))
            for row in more.values():
                if row.get("total", 0) > len(row.get("rows", ())):
                    row["more"] = recall_command(store, repeat, operation=operation, task=task, sources=("helpers",), limit="all")
        shown = [row["name"] for row in more.get("programs", {}).get("rows", ())]
        result["reuse"] = dict(instruction=passages.REUSE, call=passages.record_search(store, text, page, total, shown))
        result.update({key: more[key] for key in ("programs",) if key in more})
    end = offset + len(page) - unsteady
    status = "FOUND" if total else "EMPTY" if all(
        states[name]["outcome"].startswith("complete") for name in names) else "INCOMPLETE"
    libraries = {key: more[key] for key in ("libraries",) if key in more}
    return dict(result, status=status, offset=offset, references=page, **libraries,
                next=None if end >= reachable else next_call(tool, after=f"{receipt}:{end}") if tool
                else command(sources=names, after=f"{receipt}:{end}"))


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


def with_effect_verdict(state, job):
    """Read the verdict of a CAD job from its receipts when an earlier version stored none in the job."""
    if job.get("runner") != "cad" or "engineering_verdict" in job:
        return job
    verdict = stage_verdict(list(recorded_verdicts(effect_receipts(state, job.get("stage_ref"), job["request_id"])).values()))
    return job if verdict is None else dict(job, engineering_verdict=verdict)


def recall_task(store, state, job, *, since=None, reference=None):
    observations = {}
    verdict_job = with_effect_verdict(state, job)
    scope = job_recall_scope(job)
    projection = recall_projection(
        store, state, scope, current_request=job.get("request"),
        only=job["request_id"] if not scope["object"] else None, observations=observations,
        operation=job.get("operation"),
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
                receipt_revision=receipt, references=rows, diagnostics=projection["diagnostics"],
                control=task_control(store, state, verdict_job, observations=observations),
                **({"engineering_verdict": verdict_job["engineering_verdict"]} if "engineering_verdict" in verdict_job else {}),
                **stage_view(store, state, job, observations=observations), more_references=False)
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
                        references=changed, more_references=False)
    return task


def cancel_publication(store, job):
    """Compare the output file of a cancelled request with its prepared publication, and name what the file holds."""
    receipt = job.get("publication") or {}
    if receipt.get("status") != "PREPARED" or "candidate" not in receipt:
        drop_candidate(store, job)
        return
    reading = job["output_reading"] = output_reading(store, job)
    shown = {key: receipt.get(key) for key in ("target", "digest", "previous_digest")}
    try:
        if candidate := output_candidate(target(store, receipt["target"]), receipt):
            candidate.unlink()
            job["removed_candidate"] = receipt["candidate"]
    except (OSError, ValueError):
        pass  # The reading names the folder or the file that the launcher cannot use.
    if reading["state"] == "UNKNOWN" and "removed_candidate" not in job:
        job.update(published_output=dict(shown, state="UNKNOWN", reason=reading["reason"]), gap=reading["reason"])
        return
    if reading["state"] == "PUBLISHED":
        receipt["status"] = "PUBLISHED_BEFORE_CANCEL"
        job.update(published_output=dict(shown, state="PUBLISHED"),
                   gap=f"{reading['reason']} The cancellation restores no earlier content.")
        return
    receipt["status"] = "CANCELLED"
    if reading["state"] != "READY":
        job["gap"] = reading["reason"]


REPORT_ACTION = ("the ID names reported work of eng_sk record. The launcher does not run it: read it with eng_sk status, "
                 "and correct it with eng_sk record")


def is_report(state, ident):
    """True when an ID names a reported record and no task of the launcher."""
    rows = state.get("reported_work")
    return isinstance(rows, dict) and ident in rows and ident not in state["jobs"]


def record_work(store, value):
    """Record work that an agent did outside the launcher. The record is REPORTED and gives no authority."""
    if isinstance(value, dict) and set(value) == {"dreamon_advice"}:
        from .dreamon_assistance import receive
        return receive(store, value["dreamon_advice"], host=getattr(store, "dreamon_host", None))
    if isinstance(value, dict) and set(value) == {"dreamon_levels"}:
        from .dreamon_levels import record
        return record(store, value["dreamon_levels"])
    return reported_work.record(
        store, value, private_text=PRIVATE_TEXT, command=lambda ident: task_status_command(store, ident),
        allowed=lambda state: require(resolve(store, state)["harness"], "harness off"))


def job_action(store, action, ident, *, detail=None, since=None, reference=None, via_mcp=False, force=False):
    if action == "status":
        state = store.snapshot()
        if is_report(state, ident):
            require(since is None and reference is None, "a reported record has no task references; use --detail record")
            return reported_work.status(store, state, ident, lambda name: status_command(store, name, "record"),
                                        stored=detail == "record")
        if detail == "decisions":
            return chain(store, state, ident, PRIVATE_TEXT)
        if detail == "record":
            return stored_records(store, state, ident)
        if detail == "task" and ident not in state["jobs"] and ident in state["decision_events"]:
            event = state["decision_events"][ident]
            record = event["record"]
            require(event.get("actor") == store.actor and event.get("session") == store.session,
                    "different decision operator or session")
            require(record.get("disposition") in {"choose", "authorize"}, "stage choice or authorization required")
            control = stage_operator(store, resolve(store, state))
            require(event.get("authority") == control["journal"] and record.get("project") == control["project"],
                    "different project or decision authority")
            ref = {key: record[key] for key in STAGE_FIELDS if key in record}
            route = route_record(state, control, ref)
            check_current_case(store, control, route, ref["artifact_revision"])
            stages = route["route"]["stages"]
            if record["disposition"] == "authorize":
                stages = [stage for stage in stages if stage["id"] == ref["stage_id"]]
            rows = []
            for stage in stages:
                core = dict(ref, stage_id=stage["id"])
                events = stage_events(state, core)
                stopped = any(row["record"]["disposition"] == "stop" for row in events)
                rows.append(dict(stage_id=stage["id"], scope=route["route"]["scope"],
                                 stopped=stopped))
            action_text = "review the recorded stage and its authority"
            command = "eng_sk decide"
            if any(row["stopped"] for row in rows):
                action_text = "resolve the recorded stopped stage authority before continuing"
            elif record["disposition"] == "authorize":
                mode = control.get("governed_operations", {}).get(record["operation"])
                try:
                    stage_eligibility(store, state, resolve(store, state), record["operation"],
                                      record["request_id"], record["input_digest"],
                                      dict(ref, authorization_event_id=ident), mode=mode)
                    if record["request_id"] in state["jobs"]:
                        action_text = "inspect the existing request"
                        command = shlex.join(["eng_sk", "status", record["request_id"], "--detail", "task"])
                    else:
                        action_text = "prepare the recorded authorized request"
                        command = "eng_sk prepare"
                except (KeyError, OSError, TypeError, ValueError):
                    action_text = "resolve the recorded stage authority before continuing"
            return dict(decision_id=ident, disposition=record["disposition"], stages=rows,
                        control=dict(action=action_text, command=command), scope=route["route"]["scope"])
        require(ident in state["jobs"], "prepared job unavailable")
        job = state["jobs"][ident]
        require(job["session"] == store.session, "different session")
        require(job.get("project", store.key) == store.key and job.get("actor", store.actor) == store.actor,
                "different project or state owner")
        conflict = current_job_conflict(store, state, job)
        if not detail:
            value = dict(job)
            if conflict:
                value["receipt_conflict"] = conflict
                value["conflict_notice"] = conflict_notice(conflict, job)
                value["conflict_decision_history"] = conflict_history(state, conflict["id"])
            value = claim_reply(store, value) if value["status"] == "CLAIMED" else with_output_reading(store, value)
            return with_level(store, state, job, with_open_effects(store, state, value))
        require(job.get("project", store.key) == store.key and job.get("actor", store.actor) == store.actor,
                "different project or state owner")
        task = recall_task(store, state, job, since=since, reference=reference)
        task["decisions"] = dict(total=chain(store, state, ident, PRIVATE_TEXT)["total"], command=status_command(store, ident))
        if opened := request_effects(store, state, ident):
            task["open_effects"] = opened
        if prepared_output(job):
            task["output_reading"] = output_reading(store, job)
        if conflict:
            task["receipt_conflict"] = conflict
            task["conflict_notice"] = conflict_notice(conflict, job)
            task["conflict_scope"] = dict(request_id=ident, operation=job.get("operation"),
                                          conditions=job.get("conditions") or job.get("request", {}).get("conditions", {}),
                                          stage_ref=job.get("stage_ref"))
            task["conflict_decision_history"] = conflict_history(state, conflict["id"])
            task["current_effects"] = dict(permitted_endpoint=conflict.get("permitted_endpoint"),
                                            result_waits=bool(conflict_is_provisional(conflict)),
                                            job_status=job.get("status"),
                                            waiting=conflict.get("decision_required"))
            task["unresolved_questions"] = (["Which eligible alternative governs this request?"]
                                             if conflict.get("decision_required") else [])
            task["decision_history_reference"] = dict(request_id=ident, tool="eng_sk_status", detail="task")
        return task
    with store.transaction() as state:
        require(not is_report(state, ident), REPORT_ACTION)
        require(ident in state["jobs"], "prepared job unavailable")
        job = state["jobs"][ident]
        require(job["session"] == store.session, "different session")
        if action == "cancel":
            require(
                job["status"]
                in ("PENDING", "CLAIMED", "FAILED", "BLOCKED", "HANDED_OFF", "INTERRUPTED", "QUARANTINED", "CONFLICT",
                    OLD_WAITING_STATUS),
                f"the request has the final status {job['status']}",
            )
            end_run_instruction(job)
            # A local process that ended writes nothing more. Another program can still hold an effect.
            local = job.get("runner", "local") == "local"
            ended = local and (job["status"] != "CLAIMED" or store.claim_state(job) == "ENDED")
            if open_effect(state, ident) or not ended and (job.get("effect_handoff") or job["status"] == "HANDED_OFF"):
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
                job.pop("effect_handoff", None)
                cancel_publication(store, job)
        if action == "recover":
            require(job["status"] == "CLAIMED",
                    f"the request has the status {job['status']}. A recovery applies to the status CLAIMED")
            running = store.claim_state(job) == "RUNNING"
            if running and not force:
                shown = claim_reply(store, job)
                return dict(shown, next=f"eng_sk recover {ident} --force ends the claim of a process that does not answer.")
            job["status"] = "INTERRUPTED"
            prepared = prepared_output(job)
            job["gap"] = ("A recovery ended the claim of a running process." if running else
                          "The process that ran this request ended after it prepared the output." if prepared else
                          "The process that ran this request ended without a result.")
            keep_failed_attempt(job, "INTERRUPTED")
            drop_candidate(store, job)
            if prepared:
                shown = with_output_reading(store, job)
                held = shown["output_reading"]["state"] in OUTPUT_HELD
                return dict(shown, next=output_next(shown) if held else
                            f"eng_sk resume {ident} finishes the prepared output without a second run.")
        return job


def conflict_history(state, conflict_id):
    return [dict(event_id=event_id, sequence=event.get("sequence"), record=event.get("record"),
                 time=event.get("time"))
            for event_id, event in sorted(state.get("decision_events", {}).items(),
                                          key=lambda pair: pair[1].get("sequence", 0))
            if event.get("record", {}).get("conflict_id") == conflict_id]


def expose_conflict_notice(value):
    """Add the mandatory readable notice to any structured job response."""
    if not isinstance(value, dict):
        return value
    projection = value.get("receipt_conflict")
    if value.get("status") == OLD_WAITING_STATUS:
        # A record of an earlier version. The reply uses the present status and states what is open.
        value = dict(value, status="CONFLICT" if projection else "INTERRUPTED", gap=value.get("gap") or (
            conflict_gap(projection) if isinstance(projection, dict) else dependency_gap(value)))
    if isinstance(projection, dict) and not value.get("conflict_notice"):
        value = dict(value)
        value["conflict_notice"] = conflict_notice(projection, value)
    if isinstance(value, dict):
        summary = value.get("goal_summary")
        if isinstance(summary, dict) and summary.get("conflicts") and not value.get("conflict_notices"):
            value = dict(value)
            value["conflict_notices"] = summary["conflicts"]
    return value
