"""Resolve captured finding references to private journal observations."""

from collections import Counter
from pathlib import PurePosixPath

from kb.dreamon_analysis import OBSERVATION_CONSTRAINTS, REMEDY_SCOPE

from . import reported_work
from .state import digest

FAILURE_FIELDS = ("failure", "cause", "code")


def _fingerprint(item):
    return tuple(reported_work.readable(item.get(field)) for field in FAILURE_FIELDS)


def _new_failures(entry, revision):
    """Match the capture counter and preserve the source array index of each new failure."""
    revisions = entry["revisions"]
    previous = reported_work.present({"revisions": revisions[:revision - 1]})
    current = revisions[revision - 1]["given"]
    prior = reported_work.failure_items(previous)
    new = reported_work.failure_items(current) - prior
    items = reported_work.parts(current, "failures")
    counts = Counter(_fingerprint(item) for _, item in items)
    # The capture counter cannot identify which duplicate index represents an earlier observation.
    ambiguous = {key for key, count in new.items() if count < counts[key]}
    known = [(index, item) for index, item in items
             if new[_fingerprint(item)] and _fingerprint(item) not in ambiguous]
    return current, known, new.total(), sum(new[key] for key in ambiguous)


def _single_file(given, failures):
    files = given.get("files")
    if len(failures) != 1 or type(files) is not list or len(files) != 1:
        return None
    name = reported_work.readable(files[0])
    if name and not reported_work.outside(name) and not reported_work.ACCESS_VALUE.search(name):
        if PurePosixPath(name).name and "\\" not in name:
            return name
    return None


def _observation(store, ident, revision, index, ref, event, item, given, component):
    read = reported_work.readable
    correction = read(item.get("correction"))
    scope = dict(requirement=None, revision=None, component=component, conditions=None)
    return dict(
        id="observation:" + digest([store.key, ident, revision, index]),
        source=dict(project=store.key, record_id=ident, revision=revision, observation_index=index, log_ref=ref),
        evidence=[ref, event],
        statement=read(item.get("failure")), reported_cause=read(item.get("cause")), code=read(item.get("code")),
        prior_remedy=dict(claim=correction, scope=dict(scope)) if correction else None,
        scope=scope, verification_receipts=[], correction_status="reported" if correction else "missing",
        target=None, commit=read(given.get("commit")), time=read(item.get("time")),
        source_status="resolved", authority="NONE",
    )


def enrich(store, row, state):
    """Return the trusted source row with its exact, owner-owned observations when available."""
    observations, seen, gaps = [], set(), []
    links = row.get("journal") or ()
    for link in links:
        ref = link.get("log_ref")
        if not ref:
            continue
        ident, revision = link.get("request"), link.get("revision")
        try:
            if type(ident) is not str or type(revision) is not int or revision < 1:
                raise ValueError("invalid journal revision link")
            event = reported_work.event_key(store, ident, revision)
            if (ref not in row.get("refs", ()) or event not in row.get("evidence", ())
                    or event != link.get("event_id", event)):
                raise ValueError("journal link has no matching capture event")
            entry = reported_work.check_entry(reported_work.entries(state).get(ident))
            if not reported_work.owned(store, entry) or revision > len(entry["revisions"]):
                raise ValueError("foreign or stale journal revision")
            if event in seen:
                continue
            given, failures, total, ambiguous = _new_failures(entry, revision)
            count = link.get("capture_count")
            if count is not None and (type(count) is not int or count != total):
                raise ValueError("capture count differs from the journal revision")
            if not total:
                raise ValueError("journal revision has no new failures")
            seen.add(event)
            if ambiguous:
                gaps.append(dict(log_ref=ref, count=ambiguous, reason="ambiguous failure indexes in journal revision"))
            component = _single_file(given, reported_work.parts(given, "failures"))
            observations.extend(_observation(store, ident, revision, index, ref, event, item, given, component)
                                for index, item in failures)
        except (ValueError, KeyError, TypeError) as error:
            gaps.append(dict(log_ref=ref, reason=str(error)))
    gaps.extend(dict(log_ref=ref, reason="missing or conflicting owned journal revision")
                for ref in row.get("unresolved_journal_refs", ()))
    if observations or gaps:
        return dict(row, observations=observations, observation_gaps=gaps)
    return row


REVIEW_FIELDS = {"observation_id", "evidence", "scope", "remedy_scope", "verification_receipts"}
SCOPE_FIELDS = frozenset((*REMEDY_SCOPE, *OBSERVATION_CONSTRAINTS))
RESULTS = ("PASS", "FAIL", "CONFLICT", "INCONCLUSIVE", "UNKNOWN")


def _review_scope(value):
    if type(value) is not dict or value.keys() - SCOPE_FIELDS:
        raise ValueError("invalid observation review scope")
    for field in ("requirement", "revision", "component"):
        if value.get(field) is not None and not reported_work.readable(value[field]):
            raise ValueError("invalid observation review scope identity")
    return value


def _review_evidence(value):
    references = value if type(value) is list else [value]
    if not references or any(not reported_work.readable(ref) or ref != ref.strip()
                             or reported_work.outside(ref) or "://" in ref or "\\" in ref
                             or reported_work.ACCESS_VALUE.search(ref) for ref in references):
        raise ValueError("invalid local observation review evidence locator")
    return list(dict.fromkeys(references))


def _merge_review_scope(original, additions, evidence, basis):
    scope = dict(original)
    conflicts = []
    for field, value in additions.items():
        if value is None:
            continue
        if scope.get(field) is None:
            scope[field] = value
        elif scope[field] != value:
            conflicts.append(dict(field=field, source=scope[field], review=value, basis=basis, evidence=evidence))
    return scope, conflicts


def _apply_review(observation, review):
    evidence = _review_evidence(review.get("evidence"))
    additions = _review_scope(review.get("scope", {}))
    scope, conflicts = _merge_review_scope(observation["scope"], additions, evidence, "observation")
    prior = observation["prior_remedy"]
    if "remedy_scope" in review:
        if prior is None:
            raise ValueError("observation review has no reported remedy to scope")
        remedy_scope, differences = _merge_review_scope(
            prior["scope"], _review_scope(review["remedy_scope"]), evidence, "remedy"
        )
        prior = dict(prior, scope=remedy_scope)
        conflicts.extend(differences)
    receipts = list(observation["verification_receipts"])
    supplied = review.get("verification_receipts", [])
    if type(supplied) is not list:
        raise ValueError("invalid observation verification receipts")
    for value in supplied:
        if (type(value) is not dict or value.keys() != {"scope", "evidence", "result"}
                or value["result"] not in RESULTS):
            raise ValueError("invalid observation verification receipt")
        receipt = dict(scope=_review_scope(value["scope"]), evidence=_review_evidence(value["evidence"]),
                       result=value["result"])
        if receipt not in receipts:
            receipts.append(receipt)
    return dict(observation, scope=scope, prior_remedy=prior, verification_receipts=receipts,
                scope_conflicts=conflicts, review_evidence=evidence)


def apply_reviews(source, reviews):
    """Attach private observation evidence from a caller-validated investigation revision."""
    if type(reviews) is not list:
        raise ValueError("invalid observation reviews")
    observations = source.get("observations", [])
    by_id = {row["id"]: row for row in observations}
    applied = {}
    for review in reviews:
        if (type(review) is not dict or review.keys() - REVIEW_FIELDS
                or type(ident := review.get("observation_id")) is not str
                or ident not in by_id or ident in applied):
            raise ValueError("unknown or duplicate observation review")
        applied[ident] = _apply_review(by_id[ident], review)
    if applied:
        source["observations"] = [applied.get(row["id"], row) for row in observations]
    return source
