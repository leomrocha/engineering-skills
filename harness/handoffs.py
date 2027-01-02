"""Plan-, worker-, and receipt-bound handoffs through the ordinary delegation checker."""

from base64 import b64decode
from binascii import Error as Base64Error
import re
import sqlite3
import time

from .policy import resolve
from .state import digest, printable, require

IDENT = re.compile(r"[A-Za-z0-9._:-]{1,128}")
PIN = re.compile(r"[0-9a-f]{64}")
FIELDS = {"id", "revision", "worker", "role", "activity", "scope", "plan", "format", "budget"}
PLAN = {"path", "sha256", "revision"}
RETURN_LIMIT = 256 * 1024
OWNER_ACTIONS = ("handoff_issue", "handoff_withdraw")
REVIEW_FIELDS = {"case", "discipline", "artifact_revision", "input_digest", "sources", "duties", "reviewer"}


def _identity(value):
    return isinstance(value, str) and IDENT.fullmatch(value) is not None


def _sha(value):
    return isinstance(value, str) and PIN.fullmatch(value) is not None


def _requirements(value, worker):
    require(type(value) is dict and value.keys() == REVIEW_FIELDS
            and all(_identity(value[key]) for key in ("case", "discipline", "artifact_revision"))
            and _sha(value["input_digest"]), "handoff requires a case, discipline, input and artifact revision")
    reviewer, sources, duties = value["reviewer"], value["sources"], value["duties"]
    require(type(sources) is dict and len(sources) <= 24 and all(_identity(key)
            and type(pin) is dict and pin.keys() == {"path", "sha256"} and isinstance(pin["path"], str)
            and _sha(pin["sha256"]) for key, pin in sources.items()), "handoff requires exact permitted source pins")
    require(type(duties) is list and len(duties) <= 24 and all(type(duty) is dict
            and {"id", "subject", "discipline", "requirement", "revision"} <= duty.keys()
            and _identity(duty["id"]) and all(isinstance(duty[key], str) and duty[key].strip()
                                             for key in ("subject", "requirement"))
            and duty["discipline"] == value["discipline"] and duty["revision"] == value["artifact_revision"]
            for duty in duties) and len({duty["id"] for duty in duties}) == len(duties),
            "handoff requires distinct duties in the exact discipline and artifact revision")
    require((_identity(reviewer) and reviewer != worker and sources) if duties else reviewer is None,
            "handoff duties require a distinct named reviewer and permitted sources")
    return value


def _latest_issue(store, state, assignment_id):
    events = (event for event in state.get("decision_events", {}).values()
              if event.get("actor") == store.actor and event.get("session") == store.session
              and event.get("project") == store.key and event.get("handoff_id") == assignment_id
              and event.get("action") in OWNER_ACTIONS)
    return max(events, key=lambda event: event["sequence"], default=None)


def current_assignment(store, state, receipt, read_file, *, live_current=None):
    """Check the coordinator's current issue independently of the supplied worker packet."""
    workflow = receipt["assignment"]["handoff"]
    latest = _latest_issue(store, state, workflow["id"])
    if live_current is not None:
        require(latest is None, "a recorded assignment already controls this identity")
        latest = live_current(store, workflow["id"])
    if latest is None and "requirements" not in workflow:
        return None  # Older receipts can still supply transport observations.
    require(latest is not None and latest["action"] == "handoff_issue",
            "current coordinator assignment unavailable or withdrawn")
    require((latest["project"], latest["actor"], latest["session"], latest["handoff_id"], latest["revision"]) ==
            (store.key, store.actor, store.session, workflow["id"], workflow["revision"])
            and latest["receipt_digest"] == digest(receipt), "assignment receipt is superseded or differs from the current issue")
    policy = resolve(store, state)
    require(policy["harness"] and policy["revision"] == workflow["policy"], "assignment owner permission changed")
    require(all(read_file(store, name) == pin for name, pin in receipt["files"].items()),
            "a pinned assignment source or prerequisite changed or is unavailable")
    return dict(issue_event_id=latest["event_id"], assignment_revision=workflow["revision"],
                receipt_digest=latest["receipt_digest"])


def return_read_authority(store, state, assignment, policy, *, trusted_assignment_digest=None):
    """Check authority supplied by the owner issue or the current in-process host."""
    host_verified = trusted_assignment_digest == assignment["digest"]
    workflow = assignment.get("handoff")
    if workflow is None:
        return None if host_verified else "the builder has no trusted assignment pin for automatic readback"
    require(type(workflow) is dict and _identity(workflow.get("id")), "assignment.handoff: expected an issued handoff identity")
    if (workflow.get("project"), workflow.get("actor"), workflow.get("session"), workflow.get("policy")) != (
            store.key, store.actor, store.session, policy["revision"]):
        return "the handoff does not match the current project, owner, session and policy"
    latest = _latest_issue(store, state, workflow["id"])
    if latest is None and "requirements" not in workflow:
        return None if host_verified else "the builder has no trusted assignment pin for this transport handoff"
    if latest is None or latest["action"] != "handoff_issue" or latest["revision"] != workflow.get("revision"):
        return "the current owner issue is unavailable, withdrawn or superseded"
    if latest.get("assignment_digest") != assignment["digest"]:
        return "the current owner issue does not verify this assignment digest"
    return None


def record_assignment(store, item, read_file):
    """Journal a confirmed issue or withdrawal and keep assignment content outside the journal."""
    action, event_id = item.get("action"), item.get("event_id")
    issue = action == "handoff_issue"
    keys = {"receipt"} if issue else {"assignment_id", "revision"}
    require(action in OWNER_ACTIONS and _identity(event_id) and item.keys() == {"action", "event_id", *keys}
            and _identity(store.session), "assignment decision needs an exact action, event and coordinator session")
    if issue:
        receipt = item["receipt"]
        workflow = receipt["assignment"].get("handoff", {})
        require("requirements" in workflow, "an issued assignment requires exact scoped requirements")
        assignment_id, revision = workflow["id"], workflow["revision"]
    else:
        assignment_id, revision = item["assignment_id"], item["revision"]
    require(_identity(assignment_id) and type(revision) is int and revision > 0, "invalid assignment identity or revision")
    fingerprint = digest(item)
    with store.transaction() as state:
        policy = resolve(store, state)
        require(policy["harness"], "harness off")
        events = state["decision_events"]
        if earlier := events.get(event_id):
            require(earlier.get("fingerprint") == fingerprint and earlier.get("actor") == store.actor
                    and earlier.get("session") == store.session, "assignment decision event ID conflict")
            return earlier
        latest = _latest_issue(store, state, assignment_id)
        if issue:
            require(latest is None or revision > latest["revision"], "assignment issue needs a newer revision")
            prepare(store, state, {key: value for key, value in workflow.items()
                                  if key in FIELDS | {"independent_of", "requirements"}}, read_file)
            pins = {workflow["plan"]["path"]: workflow["plan"]["sha256"]}
            pins.update((pin["path"], pin["sha256"]) for pin in workflow["requirements"]["sources"].values())
            require(all(receipt["files"].get(name) == pin for name, pin in pins.items())
                    and set(receipt["assignment"]["inputs"]) <= receipt["files"].keys(),
                    "issued receipt omits a required plan, source or input pin")
            require((workflow["project"], workflow["actor"], workflow["session"], workflow["policy"]) ==
                    (store.key, store.actor, store.session, policy["revision"]), "assignment has different current coordinator authority")
            require(all(read_file(store, name) == pin for name, pin in receipt["files"].items()),
                    "a pinned assignment source or prerequisite changed or is unavailable")
        else:
            require(latest and latest["action"] == "handoff_issue" and latest["revision"] == revision,
                    "assignment withdrawal requires the current issued revision")
        record = dict(action=action, event_id=event_id, assignment_id=assignment_id, revision=revision)
        event = dict(action=action, event_id=event_id, handoff_id=assignment_id, revision=revision, record=record,
                     project=store.key, actor=store.actor, session=store.session, sequence=len(events) + 1,
                     receipt_digest=digest(receipt) if issue else latest["receipt_digest"], fingerprint=fingerprint,
                     authority="owner decision", time=time.time())
        if issue:
            event["assignment_digest"] = receipt["assignment"]["digest"]
        events[event_id] = event
        return event


def prepare(store, state, value, read_file):
    """Bind the worker and revision. Only ordinary chat can omit the plan file."""
    require(type(value) is dict and FIELDS - {"plan"} <= value.keys() <= FIELDS | {"independent_of", "requirements"} and all(_identity(value[key])
            for key in ("id", "worker", "role", "activity", "scope"))
            and type(value["revision"]) is int and value["revision"] > 0
            and value["format"] in ("chat", "artifact"), "invalid handoff identity, role or format")
    excluded = value.get("independent_of", [])
    require(type(excluded) is list and len(excluded) <= 12 and all(_identity(item) for item in excluded),
            "invalid independence constraint")
    require(value["worker"] not in excluded, "assigned reviewer is named as a prior worker")
    if "requirements" in value:
        requirements = _requirements(value["requirements"], value["worker"])
        require(requirements["reviewer"] not in excluded, "reviewer is named as a participant in the underlying work")
        require(all(read_file(store, pin["path"]) == pin["sha256"] for pin in requirements["sources"].values()),
                "handoff source or prerequisite is stale or unavailable")
    if "plan" in value:
        plan = value["plan"]
        require(type(plan) is dict and plan.keys() == PLAN and isinstance(plan["path"], str)
                and _sha(plan["sha256"]) and _identity(plan["revision"]), "handoff requires an exact plan pin")
        require(read_file(store, plan["path"]) == plan["sha256"], "handoff plan is stale or unavailable")
    else:
        require(value["format"] == "chat" and "requirements" not in value,
                "artifact or issued handoff requires an exact plan pin")
    budget = value["budget"]
    require(type(budget) is dict and budget.keys() == {"seconds", "calls"}
            and all(type(amount) is int and amount >= 0 for amount in budget.values()) and budget["seconds"] > 0,
            "handoff requires a time and call budget")
    policy = resolve(store, state)
    require(policy["harness"], "harness off")
    require(_identity(store.session), "handoff requires a named coordinator session")
    return dict(value, project=store.key, actor=store.actor, session=store.session, policy=policy["revision"])


def delivery(store, state, assignment, files, record, read_file, *, current=None):
    """Use only the exact bytes supplied by the coordinator, and retain no chat bytes."""
    workflow = assignment["handoff"]
    require(type(record) is dict and record.keys() <= {
        "assignment_id", "revision", "worker", "scope", "transport_receipt", "body", "sha256", "observed_writes",
        "usage", "assignment_digest",
    } and {"assignment_id", "revision", "worker", "scope", "transport_receipt"} <= record.keys(),
            "handoff requires the coordinator's delivery receipt")
    require(_identity(record["transport_receipt"]), "invalid coordinator transport receipt")
    require((record["assignment_id"], record["revision"], record["worker"], record["scope"]) ==
            (workflow["id"], workflow["revision"], workflow["worker"], workflow["scope"]),
            "handoff delivery names a different or superseded assignment")
    policy = resolve(store, state)
    require((store.key, store.actor, store.session, policy["revision"]) ==
            (workflow["project"], workflow["actor"], workflow["session"], workflow["policy"]),
            "handoff project, coordinator session or permission changed")
    plan = workflow.get("plan")
    if plan is not None:
        require(read_file(store, plan["path"]) == plan["sha256"], "handoff plan is stale or unavailable")
    else:
        require(workflow["format"] == "chat" and "requirements" not in workflow and not assignment["outputs"],
                "only ordinary chat can omit a plan")
        require(set(assignment["inputs"]) <= files.keys() and
                all(read_file(store, name) == pin for name, pin in files.items()), "chat input changed or unavailable")
    if plan is None or "assignment_digest" in record:
        require(record.get("assignment_digest") == assignment["digest"], "delivery assignment digest differs")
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
    if current:
        attestation["current_assignment"] = current
    attestation["digest"] = digest([store.key, store.actor, store.session, assignment["digest"], attestation])
    return raw, attestation


def chat_span(raw, value):
    """A byte interval proves a cited passage exists in the exact received answer."""
    if not (raw is not None and type(value) is dict and value.keys() == {"start", "end", "sha256"}
            and all(type(value[key]) is int for key in ("start", "end"))
            and 0 <= value["start"] < value["end"] <= len(raw)):
        return False
    passage = raw[value["start"]:value["end"]]
    try:
        return bool(passage.decode("utf-8").strip()) and value["sha256"] == digest(passage)
    except UnicodeDecodeError:
        return False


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


def observed_effects(store, assignment, delivery_record, check_path, read_file, *, expected_paths=None):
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
        if expected_paths is not None and path not in expected_paths:
            conflicts.append(f"{path}: the host observed a write outside the reported and phase-checked effects")
        if read_file(store, path) != row["sha256"]:
            continue
        if reason := check_path(path):
            conflicts.append(f"{path}: {reason}")
        matches.append({"path": path, "sha256": row["sha256"], "permission": reason or "allowed"})
    return matches, conflicts, "OBSERVED_SCOPED" if matches else "UNKNOWN"


def _discussion_spec(store, spec, read_file, stopped=None):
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
    if stopped and stopped(spec):
        return None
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


def discussion_view(store, state, given, read_file, *, stopped):
    """Require the current matching consent, then expose a bounded briefing."""
    require(type(given) is dict and given.keys() == {"spec", "round", "objections"},
            "invalid discussion request")
    spec = given["spec"]
    pin = _discussion_spec(store, spec, read_file, stopped)
    if pin is None:
        return dict(status="STOPPED", authority="NONE")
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
    if requirements := workflow.get("requirements"):
        require(request["reviewer"] == requirements["reviewer"], "handoff has a different assigned reviewer")
        evidence = request["evidence"]
        duties = {duty["id"]: duty for duty in requirements["duties"]}
        require(duties and type(evidence.get("inventory")) is list
                and len(evidence["inventory"]) == len(duties)
                and all(type(duty) is dict and isinstance(duty.get("id"), str) and duties.get(duty["id"]) == duty
                        for duty in evidence["inventory"])
                and len({duty["id"] for duty in evidence["inventory"]}) == len(duties),
                "review does not reopen the independently assigned duties")
        bindings = {key: requirements[key] for key in ("case", "input_digest", "artifact_revision")}
        require(evidence.get("handoff_scope") == bindings, "review belongs to a different case, input or artifact")
        sources = requirements["sources"]
        inputs = evidence.get("sources")
        require(type(inputs) is list and inputs and all(type(item) is dict and isinstance(item.get("id"), str)
                and item["id"] in sources and item.get("locator") == sources[item["id"]]["path"] for item in inputs),
                "review cites an unassigned source")
        items = evidence.get("items")
        require(type(items) is list and len(items) == len(duties) and all(type(item) is dict
                and isinstance(item.get("id"), str) and (duty := duties.get(item["id"])) is not None
                and all(item.get(key) == duty[key] for key in ("subject", "discipline", "requirement", "revision"))
                for item in items) and len({item["id"] for item in items}) == len(duties),
                "review evidence belongs to a different duty, discipline or artifact revision")
    _, outcome = assess(request["evidence"], project=store)
    return dict(reviewer=request["reviewer"], delivery=attestation["digest"], assessment=outcome,
                scope="ISSUED_DUTIES" if attestation.get("current_assignment") else "UNVERIFIED")
