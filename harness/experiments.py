"""Owner-authorized protocol revisions and observed comparison evidence."""

from copy import deepcopy
import math
import re
import time

from . import discipline_checks, flags, policy
from .checks import check_warning
from .state import digest, require, text

ACTIONS = {"experiment_draft", "experiment_authorize", "experiment_expose", "experiment_observe",
           "experiment_stop", "experiment_review"}
PIN = {"id", "revision", "digest"}
SHA256 = re.compile(r"[0-9a-f]{64}")
FIELDS = {"id", "revision", "question_id", "test_id", "discipline", "purpose", "hypothesis", "comparison",
          "baseline", "specimen", "run", "variables", "method", "controls", "quantity", "unit",
          "conditions", "instrument", "uncertainty_method", "sample_rationale", "minimum_observations",
          "criterion", "protective_limits", "stop_criteria", "predictions"}
OBSERVATION_FIELDS = {"exposure_id", "specimen", "run", "conditions", "method", "instrument", "source",
                      "observed_at", "value", "quantity", "unit", "uncertainty", "kind"}


def _pin(value):
    return (type(value) is dict and value.keys() == PIN and type(value["id"]) is str and bool(value["id"].strip())
            and type(value["revision"]) in (int, str) and bool(str(value["revision"]).strip())
            and type(value["digest"]) is str and SHA256.fullmatch(value["digest"]) is not None)


def _words(values):
    return type(values) is list and values and all(isinstance(item, str) and item.strip() for item in values)


def _finite(value):
    return type(value) is int or type(value) is float and math.isfinite(value)


def _bound(row):
    return (type(row) is dict and row.keys() == {"side", "value", "inclusive", "source"}
            and row["side"] in ("min", "max") and _finite(row["value"])
            and type(row["inclusive"]) is bool and _pin(row["source"]))


def _specification(value):
    require(type(value) is dict and FIELDS <= value.keys() <= FIELDS | {"instrument_range"},
            "experiment protocol has missing or unknown fields")
    for field in ("id", "question_id", "test_id", "discipline", "hypothesis", "comparison", "specimen", "run",
                  "quantity", "unit", "uncertainty_method", "sample_rationale"):
        text(value[field], strict=field in ("id", "question_id", "test_id"))
    require(type(value["revision"]) is int and value["revision"] > 0, "invalid experiment protocol revision")
    require(value["purpose"] in ("confirmatory", "exploratory", "feasibility"), "invalid experiment purpose")
    for name in ("baseline", "method", "instrument"):
        require(_pin(value[name]), f"experiment protocol needs an exact {name} pin")
    for name in ("variables", "controls", "stop_criteria"):
        require(_words(value[name]), f"experiment protocol needs {name}")
    require(type(value["conditions"]) is dict and value["conditions"]
            and all(item is not None and item != "" for item in value["conditions"].values()),
            "experiment protocol needs measurement conditions")
    require(type(value["minimum_observations"]) is int and value["minimum_observations"] > 0,
            "experiment protocol needs a positive sample target")
    require(_bound(value["criterion"]), "invalid experiment success criterion")
    limits = value["protective_limits"]
    require(type(limits) is list and limits and all(map(_bound, limits)), "experiment protocol needs protective limits")
    require(not discipline_checks._conflict([(limit["side"],
                 (discipline_checks._decimal(limit["value"]), limit["inclusive"])) for limit in limits]),
            "experiment protective limits are contradictory")
    if "instrument_range" in value:
        limits = value["instrument_range"]
        require(type(limits) is list and limits and all(map(_bound, limits))
                and len({limit["side"] for limit in limits}) == len(limits),
                "instrument range needs one source-pinned bound per stated side")
        # TODO: the code after this check must handle the missing value
        check_warning(not discipline_checks._conflict([(limit["side"],
                           (discipline_checks._decimal(limit["value"]), limit["inclusive"])) for limit in limits]),
                      "instrument range bounds are contradictory")
    predictions = value["predictions"]
    require(type(predictions) is dict and all(isinstance(key, str) and key
                and result in ("PASS", "FAIL") for key, result in predictions.items()), "invalid experiment predictions")
    return deepcopy(value)


def reference(row):
    protocol = row["protocol"]
    return dict(id=protocol["id"], revision=protocol["revision"], digest=row["protocol_digest"])


def _scope(store):
    return digest([store.key, store.actor, store.session])


def _review(row):
    admitted = [item for item in row["observations"] if item["status"] == "ADMITTED"]
    outcomes = {item["finding"] for item in admitted}
    sources = [item["observation"]["source"] for item in admitted]
    if row["stop"] is not None:
        result, explanation = "UNKNOWN", "protective stop left the comparison incomplete"
    elif {"PASS", "FAIL"} <= outcomes:
        result, explanation = "CONFLICT", "admitted readings support competing verdicts"
    elif row["protocol"]["purpose"] != "confirmatory":
        result, explanation = "UNKNOWN", "this protocol does not support a confirmatory comparison"
    elif len({source["id"] for source in sources}) < row["protocol"]["minimum_observations"]:
        result, explanation = "UNKNOWN", "sample target remains incomplete"
    elif "INCONCLUSIVE" in outcomes:
        result, explanation = "INCONCLUSIVE", "measurement uncertainty crosses the criterion"
    elif outcomes == {"PASS"}:
        result, explanation = "PASS", "the admitted readings meet the fixed criterion"
    elif outcomes == {"FAIL"}:
        result, explanation = "FAIL", "the admitted readings fail the fixed criterion"
    else:
        result, explanation = "UNKNOWN", "no eligible verdict is available"
    missing = [{"field": explanation, "affects": "experiment comparison"}] if result == "UNKNOWN" else []
    return dict(protocol=reference(row), result=result, reason=explanation, flags=flags.flags(result, missing),
                evidence=sources,
                author_acceptance="UNRECORDED")


def _reading(row, supplied, now, event_id):
    require(type(supplied) is dict and supplied.keys() <= OBSERVATION_FIELDS, "invalid experiment observation fields")
    protocol = row["protocol"]
    observation = deepcopy(supplied)
    entry = dict(event_id=event_id, observation=observation, recorded_at=now, protocol=reference(row))
    if row["stop"] is not None or row["review"] is not None:
        return dict(entry, status="EXCLUDED", reason="reading arrived after stop or review")
    exposure = row["exposure"]
    if row["phase"] != "EXPOSED" or not exposure or observation.get("exposure_id") != exposure["id"]:
        return dict(entry, status="EXCLUDED", reason="no matching authorized exposure")
    seen = observation.get("observed_at")
    if not _finite(seen) or not exposure["time"] <= seen <= now:
        return dict(entry, status="EXCLUDED", reason="measurement time is outside the authorized exposure")
    for field in ("specimen", "run", "conditions", "method", "instrument", "quantity"):
        if observation.get(field) != protocol[field]:
            return dict(entry, status="EXCLUDED", reason=f"measurement {field} differs from the protocol")
    if observation.get("kind") != "measured" or not _pin(observation.get("source")):
        return dict(entry, status="EXCLUDED", reason="measurement evidence requires its exact source pin")
    verdicts = discipline_checks.protocol_observation(protocol, observation)
    if verdicts["status"] == "INCOMPLETE":
        return dict(entry, status="EXCLUDED", reason=verdicts["reason"])
    source = observation["source"]
    conflicting_source = next((prior for item in row["observations"] if item["status"] == "ADMITTED"
                               and (prior := item["observation"]["source"])["id"] == source["id"]
                               and prior["revision"] == source["revision"] and prior["digest"] != source["digest"]), None)
    if conflicting_source:
        reason = "the supplied measurement source revision has conflicting digests"
        row["phase"] = "STOPPED"
        row["stop"] = dict(event_id=event_id, time=now, reason=reason, protection="UNKNOWN")
        return dict(entry, status="PROTECTIVE", reason=reason, source_binding="CONFLICT",
                    conflicting_source=conflicting_source,
                    flags=flags.flags("UNKNOWN", ["a consistent measurement source revision"],
                                      sources=[conflicting_source, source]))
    entry["source_binding"] = "OWNER_SUPPLIED"
    range_evidence = {"instrument_range": verdicts["instrument_range"]} if "instrument_range" in verdicts else {}
    protective = verdicts.get("protective", ())
    if verdicts["status"] != "COMPLETE" or any(value != "PASS" for value in protective):
        if verdicts["status"] == "COMPLETE":
            protection = "FAIL" if "FAIL" in protective else "INCONCLUSIVE"
            reason = "protective bound failed" if protection == "FAIL" else "measurement uncertainty crosses a protective bound"
            comparison = {"criterion_finding": verdicts["criterion"]}
            missing = []
        else:
            protection, reason = "UNKNOWN", verdicts["reason"]
            comparison = {}
            missing = ["an observation that establishes protection"]
        bounds = protocol["instrument_range"] if verdicts["status"] == "RANGE_UNVERIFIED" else protocol["protective_limits"]
        row["phase"] = "STOPPED"
        row["stop"] = dict(event_id=event_id, time=now, reason=reason, protection=protection)
        return dict(entry, status="PROTECTIVE", reason=reason,
                    flags=flags.flags(protection, missing, sources=[limit["source"] for limit in bounds]),
                    **comparison, **range_evidence)
    observation_digest = digest(observation)
    if any(item["status"] == "ADMITTED" and item["observation"]["source"] == observation["source"]
           and digest(item["observation"]) == observation_digest
           for item in row["observations"]):
        return dict(entry, status="EXCLUDED", reason="this exact measurement was recorded already")
    return dict(entry, status="ADMITTED", finding=verdicts["criterion"], flags=verdicts["flags"], **range_evidence)


def _permission(store, state):
    effective = policy.resolve(store, state)
    require(effective["harness"] and "local" in effective["locations"], "local experiment authority unavailable")


def replay(store, state, event):
    """Report the original receipt without reopening exposure."""
    _permission(store, state)
    pin = event["experiment"]["protocol"]
    row = read(store, state, pin)
    return dict(event, replay=True, new_exposure=False, current_phase=row["phase"], latest_revision=row["latest"])


def record(store, state, item):
    """Apply a confirmed owner transition within the existing journal transaction."""
    _permission(store, state)
    action, event_id = item["action"], item["event_id"]
    common = {"action", "event_id"}
    scoped = state.setdefault("experiment_protocols", {}).setdefault(_scope(store), {})
    now = time.time()
    if action == "experiment_draft":
        require(item.keys() <= common | {"protocol", "previous_digest"} and "protocol" in item,
                "invalid experiment draft fields")
        protocol = _specification(item["protocol"])
        revisions = scoped.setdefault(protocol["id"], {})
        previous = revisions[str(max(map(int, revisions)))] if revisions else None
        if previous is None:
            require(protocol["revision"] == 1 and item.get("previous_digest") is None,
                    "first experiment protocol must have revision 1")
        else:
            require(protocol["revision"] == previous["protocol"]["revision"] + 1
                    and item.get("previous_digest") == previous["protocol_digest"]
                    and previous["phase"] in ("DRAFT", "REVIEWED"),
                    "experiment amendment requires the predecessor pin and a closed or draft revision")
        row = dict(protocol=protocol, protocol_digest=digest(protocol), phase="DRAFT", drafted_at=now,
                   authorization=None, exposure=None, stop=None, observations=[], review=None)
        revisions[str(protocol["revision"])] = row
        return _result(row)

    requested = item.get("protocol")
    require(_pin(requested) and type(requested["revision"]) is int, "experiment transition requires an exact protocol revision")
    revisions = scoped.get(requested["id"], {})
    row = revisions.get(str(requested["revision"]))
    require(row is not None and requested == reference(row), "experiment revision unavailable in this session")
    phase = row["phase"]
    field = {"experiment_observe": "observation", "experiment_stop": "reason"}.get(action)
    require(item.keys() == common | {"protocol"} | ({field} if field else set()), "invalid experiment transition fields")
    latest = requested["revision"] == max(map(int, revisions))
    if action == "experiment_authorize":
        require(latest and phase == "DRAFT", "only the latest draft protocol can be authorized")
        row["phase"] = "AUTHORIZED"
        row["authorization"] = dict(id=event_id, time=now)
    elif action == "experiment_expose":
        require(latest and phase == "AUTHORIZED", "exposure requires a new authorized protocol revision")
        row["phase"] = "EXPOSED"
        row["exposure"] = dict(id=event_id, time=now, authority="recorded owner",
                               authorization_id=row["authorization"]["id"], protocol_digest=row["protocol_digest"])
    elif action == "experiment_observe":
        reading = _reading(row, item["observation"], now, event_id)
        row["observations"].append(reading)
        return dict(_result(row), reading=reading)
    elif action == "experiment_stop":
        require(phase in ("AUTHORIZED", "EXPOSED"), "only an authorized comparison can stop")
        text(item["reason"])
        row["phase"] = "STOPPED"
        row["stop"] = dict(event_id=event_id, time=now, reason=item["reason"])
    elif action == "experiment_review":
        require(phase in ("AUTHORIZED", "EXPOSED", "STOPPED"), "experiment review requires authorized or stopped work")
        row["phase"] = "REVIEWED"
        row["review"] = _review(row)
    return dict(_result(row), new_exposure=action == "experiment_expose")


def _result(row):
    return dict(protocol=reference(row), phase=row["phase"], exposure=deepcopy(row["exposure"]),
                stop=deepcopy(row["stop"]), review=deepcopy(row["review"]),
                observation_count=len(row["observations"]), author_acceptance="UNRECORDED")


def read(store, state, pin):
    """Return one session-authorized protocol and its retained readings."""
    require(_pin(pin) and type(pin["revision"]) is int, "expected an exact experiment protocol reference")
    rows = state.get("experiment_protocols", {}).get(_scope(store), {}).get(pin["id"], {})
    row = rows.get(str(pin["revision"]))
    require(row and reference(row) == pin, "experiment revision unavailable in this session")
    return dict(deepcopy(row), latest=pin["revision"] == max(map(int, rows)))


def for_question(store, state, question):
    result = {}
    tests = question.get("tests", ())
    require(type(tests) in (tuple, list), "tests must be a list of records")
    for test in tests:
        if not isinstance(test, dict) or "protocol" not in test:
            continue
        try:
            result[test["id"]] = read(store, state, test["protocol"])
        except (ValueError, KeyError):
            continue
    return result


def view(store, state, pin):
    row = read(store, state, pin)
    return dict(_result(row), latest=row["latest"], specification=row["protocol"],
                observations=row["observations"])
