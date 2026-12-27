"""Plan-, worker-, and receipt-bound handoffs through the ordinary delegation checker."""

from base64 import b64decode
from binascii import Error as Base64Error
import re
import sqlite3

from .policy import resolve
from .state import digest, printable, require

IDENT = re.compile(r"[A-Za-z0-9._:-]{1,128}")
PIN = re.compile(r"[0-9a-f]{64}")
FIELDS = {"id", "revision", "worker", "role", "activity", "scope", "plan", "format", "budget"}
PLAN = {"path", "sha256", "revision"}
RETURN_LIMIT = 256 * 1024


def _identity(value):
    return isinstance(value, str) and IDENT.fullmatch(value) is not None


def _sha(value):
    return isinstance(value, str) and PIN.fullmatch(value) is not None


def prepare(store, state, value, read_file):
    """The owner supplies a plan pin and the coordinator supplies the worker and revision."""
    require(type(value) is dict and FIELDS <= value.keys() <= FIELDS | {"independent_of"} and all(_identity(value[key])
            for key in ("id", "worker", "role", "activity", "scope"))
            and type(value["revision"]) is int and value["revision"] > 0
            and value["format"] in ("chat", "artifact"), "invalid handoff identity, role or format")
    excluded = value.get("independent_of", [])
    require(type(excluded) is list and len(excluded) <= 12 and all(_identity(item) for item in excluded),
            "invalid independence constraint")
    require(value["worker"] not in excluded, "assigned reviewer is named as a prior worker")
    plan = value["plan"]
    require(type(plan) is dict and plan.keys() == PLAN and isinstance(plan["path"], str)
            and _sha(plan["sha256"]) and _identity(plan["revision"]), "handoff requires an exact plan pin")
    require(read_file(store, plan["path"]) == plan["sha256"], "handoff plan is stale or unavailable")
    budget = value["budget"]
    require(type(budget) is dict and budget.keys() == {"seconds", "calls"}
            and all(type(amount) is int and amount >= 0 for amount in budget.values()) and budget["seconds"] > 0,
            "handoff requires a time and call budget")
    policy = resolve(store, state)
    require(policy["harness"], "harness off")
    require(_identity(store.session), "plan-bound handoff requires a named coordinator session")
    return dict(value, project=store.key, actor=store.actor, session=store.session, policy=policy["revision"])


def delivery(store, state, assignment, files, record, read_file):
    """Use only the exact bytes supplied by the coordinator, and retain no chat bytes."""
    workflow = assignment["handoff"]
    require(type(record) is dict and record.keys() <= {
        "assignment_id", "revision", "worker", "scope", "transport_receipt", "body", "sha256", "observed_writes",
        "usage",
    } and {"assignment_id", "revision", "worker", "scope", "transport_receipt"} <= record.keys(),
            "handoff requires the coordinator's delivery receipt")
    require(_identity(record["transport_receipt"]), "invalid coordinator transport receipt")
    require((record["assignment_id"], record["revision"], record["worker"], record["scope"]) ==
            (workflow["id"], workflow["revision"], workflow["worker"], workflow["scope"]),
            "handoff delivery names a different or superseded assignment")
    current = resolve(store, state)
    require((store.key, store.actor, store.session, current["revision"]) ==
            (workflow["project"], workflow["actor"], workflow["session"], workflow["policy"]),
            "handoff project, coordinator session or permission changed")
    plan = workflow["plan"]
    require(read_file(store, plan["path"]) == plan["sha256"], "handoff plan is stale or unavailable")
    raw = None
    if workflow["format"] == "chat":
        body = record.get("body")
        require(type(body) is str and len(body) <= 4 * (RETURN_LIMIT // 3 + 1),
                "handoff chat delivery requires bounded encoded bytes")
        try:
            raw = b64decode(body, validate=True)
            raw.decode("utf-8")
        except (Base64Error, UnicodeError, ValueError):
            raise ValueError("handoff chat delivery is not base64 UTF-8") from None
        require(len(raw) <= RETURN_LIMIT and _sha(record.get("sha256"))
                and digest(raw) == record["sha256"], "handoff received chat digest differs")
    else:
        require("body" not in record and "sha256" not in record, "artifact delivery uses project file evidence")
    usage = record.get("usage")
    if usage is not None:
        require(type(usage) is dict and usage.keys() <= {"elapsed_ms", "calls", "tokens"}
                and all(type(amount) is int and amount >= 0 for amount in usage.values()),
                "invalid observed handoff usage")
    limits = {"elapsed_ms": workflow["budget"]["seconds"] * 1000, "calls": workflow["budget"]["calls"]}
    exceeded = sorted(key for key, amount in (usage or {}).items() if key in limits and amount > limits[key])
    attestation = dict(assignment_id=workflow["id"], revision=workflow["revision"], worker=workflow["worker"],
                       scope=workflow["scope"], transport_receipt=record["transport_receipt"],
                       plan=plan, payload_sha256=digest(raw) if raw is not None else None,
                       bytes=len(raw) if raw is not None else None,
                       input_pin=digest(files), usage=usage, limits_exceeded=exceeded,
                       independence="NAMED_WORKER_EXCLUSION_CHECKED"
                       if workflow.get("independent_of") else "UNKNOWN", authority="NONE")
    attestation["digest"] = digest([store.key, store.actor, store.session, assignment["digest"], attestation])
    return raw, attestation


def chat_span(raw, value):
    """A byte interval proves a cited passage exists in the exact received answer."""
    return raw is not None and type(value) is dict and value.keys() == {"start", "end", "sha256"} and all(
        type(value[key]) is int for key in ("start", "end")) and 0 <= value["start"] < value["end"] <= len(raw) and (
            value["sha256"] == digest(raw[value["start"]:value["end"]]))


def affected_plan(store, request, alternatives):
    """Project the existing plan dependencies without giving effect authority."""
    from .project_graph_trace import trace

    given = request["handoff_scope"]
    require(type(given) is dict and given.keys() <= {"preserve", "open_choices", "graph_roots"},
            "invalid plan handoff scope")
    for field in ("preserve", "open_choices", "graph_roots"):
        require(type(given.get(field, [])) is list and len(given.get(field, [])) <= 12,
                f"plan handoff {field} exceeds its scope")
    paths = []
    for route in alternatives:
        for stage in route["stages"]:
            paths.append(dict(route=route["id"], stage=stage["id"], method=stage.get("method"),
                              prerequisites=stage.get("prerequisites", []),
                              checks=stage.get("required_observations", []),
                              reviewers=stage.get("reviewer_roles", []), result="PENDING"))
    impacts = []
    for root in given.get("graph_roots", ()):
        if store is None:
            impacts.append(dict(status="UNAVAILABLE", reason="project graph reader unavailable"))
            continue
        try:
            frame = trace(store, root=root, direction="reverse", depth=1, limit=8, work=32)
        except (OSError, ValueError, TypeError, KeyError, sqlite3.Error):
            impacts.append(dict(status="UNAVAILABLE", reason="authorized exact graph root unavailable"))
            continue
        impacts.append(dict(status=frame["status"], snapshot=frame["snapshot"], coverage=frame["coverage"],
                            next=frame.get("next"), records=frame.get("nodes", [])))
    return dict(artifact_revision=request["revision"], scope=request.get("scope"), affected=paths,
                preserve=given.get("preserve", []), open_choices=given.get("open_choices", []),
                graph=impacts, authority="NONE")


def observed_effects(store, assignment, delivery_record, check_path, read_file):
    """Treat reported effects as scoped evidence only with an exact coordinator identity."""
    given = delivery_record.get("observed_writes")
    if given is None:
        return [], [], "UNKNOWN"
    require(type(given) is list and len(given) <= 100, "invalid coordinator write observations")
    workflow = assignment["handoff"]
    matches, conflicts = [], []
    for row in given:
        require(type(row) is dict and row.keys() == {
            "assignment_id", "revision", "worker", "path", "sha256", "transport_receipt", "scope",
        } and isinstance(row["path"], str) and _sha(row["sha256"]), "invalid coordinator write receipt")
        if (row["assignment_id"], row["revision"], row["worker"], row["scope"]) != (
                workflow["id"], workflow["revision"], workflow["worker"], workflow["scope"]):
            continue
        if row["transport_receipt"] != delivery_record["transport_receipt"]:
            continue
        path = row["path"]
        if read_file(store, path) != row["sha256"]:
            continue
        if reason := check_path(path):
            conflicts.append(f"{path}: {reason}")
        matches.append({"path": path, "sha256": row["sha256"], "permission": reason or "allowed"})
    return matches, conflicts, "OBSERVED_SCOPED" if matches else "UNKNOWN"


def _discussion_spec(store, spec, read_file):
    need = {"id", "decision", "participants", "shared_evidence", "round_limit", "parallel"}
    require(type(spec) is dict and spec.keys() == need and _identity(spec["id"])
            and isinstance(spec["decision"], str) and 0 < len(spec["decision"]) <= 600
            and printable(spec["decision"]) and type(spec["round_limit"]) is int
            and 1 <= spec["round_limit"] <= 8 and type(spec["parallel"]) is bool,
            "invalid bounded discussion specification")
    participants = spec["participants"]
    require(type(participants) is list and 2 <= len(participants) <= 6 and all(
        type(row) is dict and row.keys() == {"worker", "role"}
        and all(_identity(value) for value in row.values()) for row in participants)
        and len({row["worker"] for row in participants}) == len(participants),
        "discussion requires distinct named participants")
    pins = spec["shared_evidence"]
    require(type(pins) is dict and len(pins) <= 12 and all(
        isinstance(path, str) and _sha(pin) and read_file(store, path) == pin for path, pin in pins.items()),
        "discussion shared evidence changed or is unavailable")
    return digest(spec)


def _latest_discussion(store, state, ident):
    valid = (row for row in state.get("decision_events", {}).values()
             if row.get("actor") == store.actor and row.get("session") == store.session
             and row.get("project") == store.key and row.get("record", {}).get("discussion_id") == ident
             and row["record"].get("action") in ("discussion_consent", "discussion_withdraw"))
    return max(valid, key=lambda row: row["sequence"], default=None)


def record_discussion(store, record, read_file):
    """Record an explicit, confirmed owner decision without dispatching a participant."""
    require(type(record) is dict and record.keys() == {"action", "event_id", "discussion_id", "spec", "reason"}
            and record["action"] in ("discussion_consent", "discussion_withdraw")
            and _identity(record["event_id"]) and _identity(record["discussion_id"])
            and isinstance(record["reason"], str) and 0 < len(record["reason"]) <= 600 and printable(record["reason"]),
            "invalid discussion decision")
    require(_identity(store.session), "discussion decision requires a named coordinator session")
    with store.transaction() as state:
        current = resolve(store, state)
        require(current["harness"], "harness off")
        latest = _latest_discussion(store, state, record["discussion_id"])
        events = state["decision_events"]
        if record["event_id"] in events:
            existing = events[record["event_id"]]
            require(existing.get("record") == record and existing.get("actor") == store.actor
                    and existing.get("session") == store.session and existing.get("project") == store.key,
                    "discussion event ID belongs to another decision")
            return existing
        if record["action"] == "discussion_consent":
            pin = _discussion_spec(store, record["spec"], read_file)
            require(record["spec"]["id"] == record["discussion_id"], "discussion identity differs")
        else:
            require(latest is not None and record["spec"] is None, "no current discussion to withdraw")
            pin = latest["scope"]
        event = dict(record=record, actor=store.actor, project=store.key, session=store.session,
                     scope=pin, policy=current["revision"], sequence=len(events) + 1, authority="owner decision")
        events[record["event_id"]] = event
        return event


def discussion_view(store, state, given, read_file):
    """Require the current matching consent, then expose a bounded briefing."""
    require(type(given) is dict and given.keys() == {"spec", "round", "objections"},
            "invalid discussion request")
    spec = given["spec"]
    pin = _discussion_spec(store, spec, read_file)
    round_number = given["round"]
    objections = given["objections"]
    require(type(round_number) is int and 1 <= round_number <= spec["round_limit"]
            and type(objections) is list and len(objections) <= 24, "invalid discussion round or objections")
    latest = _latest_discussion(store, state, spec["id"])
    current = resolve(store, state)
    eligible = (latest is not None and latest["record"]["action"] == "discussion_consent"
                and latest["scope"] == pin and latest["policy"] == current["revision"] and current["harness"])
    if not eligible:
        stop = "WITHDRAWN" if latest and latest["record"]["action"] == "discussion_withdraw" else "CONSENT_REQUIRED"
        return dict(status=stop, decision=spec["decision"], participants=spec["participants"],
                    round_limit=spec["round_limit"], scope=pin, authority="NONE")
    participants = {row["worker"] for row in spec["participants"]}
    for row in objections:
        require(type(row) is dict and row.keys() == {"from", "to", "evidence", "reason"}
                and row["from"] in participants and row["to"] in participants and row["from"] != row["to"]
                and isinstance(row["evidence"], str) and row["evidence"] in spec["shared_evidence"]
                and isinstance(row["reason"], str) and 0 < len(row["reason"]) <= 350 and printable(row["reason"]),
                "objection requires distinct participants and permitted evidence")
    require(round_number == 1 or bool(objections), "revised judgment requires the relevant prior objections")
    return dict(status="READY", scope=pin, decision=spec["decision"], round=round_number,
                round_limit=spec["round_limit"], parallel=spec["parallel"],
                briefs=[dict(row, objections=[item for item in objections if item["to"] == row["worker"]],
                             shared_evidence=spec["shared_evidence"]) for row in spec["participants"]],
                dissent=objections, outcome="UNRESOLVED", authority="NONE")


def check_review(store, assignment, attestation, request):
    """Reuse the discipline review for the actual handoff revision and independent reviewer."""
    from .engineering_review import assess

    require(type(request) is dict and request.keys() == {"reviewer", "assignment_digest", "delivery_digest", "evidence"}
            and _identity(request["reviewer"]) and type(request["evidence"]) is dict,
            "invalid independent handoff review")
    workflow = assignment["handoff"]
    require(request["reviewer"] not in {workflow["worker"], *workflow.get("independent_of", [])},
            "reviewer is named as a participant in the underlying work")
    require(request["assignment_digest"] == assignment["digest"]
            and request["delivery_digest"] == attestation["digest"], "engineering review names a different delivery")
    _, outcome = assess(request["evidence"], project=store)
    return dict(reviewer=request["reviewer"], delivery=attestation["digest"], assessment=outcome)
