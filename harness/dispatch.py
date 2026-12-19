"""Reserve, disclose, send once and retain uncertain attempts for reconciliation."""

from collections import defaultdict
import json
import sys
import time
from . import providers
from .policy import resolve, require_research
from .state import digest, text, require

TASKS = {
    "classification",
    "procedure",
    "selection",
    "development",
    "diagnosis",
    "repetition",
    "review",
    "drawing",
    "improvement",
    "benchmark",
    "cad",
    "vision",
}


def select(state, policy, request):
    require(request["task"] in TASKS, "unsupported task")
    for key in ("request_id", "purpose", "output", "data_class"):
        text(request[key])
    deployment = text(request.get("deployment"))
    require(deployment in state["models"], "unknown deployment")
    route = providers.eligibility(state, policy, deployment, request)
    require(
        not route["exclusions"],
        "ineligible deployment: " + ", ".join(route["exclusions"]),
    )
    if request["task"] in ("cad", "vision"):
        data = request["input"]
        require(
            type(data) is dict
            and data.get("model", route["model"]["name"]) == route["model"]["name"],
            "inconsistent model in request body",
        )
        if route["provider"]["protocol"] == "chat-completions":
            require(
                type(data.get("messages")) is list and data["messages"],
                "missing chat messages",
            )
    return route


def usage(state):
    cohorts = defaultdict(
        lambda: dict(
            attempts=0,
            verified=0,
            charge=0,
            reserved=0,
            unknown=0,
            pending=0,
            elapsed_s=0,
        )
    )
    for record in state["attempts"].values():
        key = record["task"], record["billing"], record.get("rate_version")
        row = cohorts[key]
        row["attempts"] += 1
        row["verified"] += record["status"] == "VERIFIED"
        row["pending"] += record["status"] in (
            "SENT",
            "UNKNOWN",
            "RESULT",
            "CLAIMED",
            "PENDING",
        )
        row["reserved"] += record["reservation"] or 0
        row["elapsed_s"] += record.get("elapsed_s", 0)
        if record.get("charge") is None:
            row["unknown"] += record["status"] not in ("HELD", "CANCELLED", "CLAIMED")
        else:
            row["charge"] += record["charge"]
    rows = []
    for (task, billing, rate_version), row in cohorts.items():
        ratio = (
            row["charge"] / row["verified"]
            if row["verified"] and not row["unknown"] and not row["pending"]
            else None
        )
        rows.append(
            dict(
                row,
                task=task,
                billing=billing,
                rate_version=rate_version,
                cost_per_verified=ratio,
            )
        )
    return dict(
        cohorts=rows,
        attempts=[
            {k: v for k, v in r.items() if k != "result"}
            for r in state["attempts"].values()
        ],
    )


def check_limit(state, model):
    billing = model["billing"]
    bound = model.get("max_charge")
    if state["budget"]:
        require(
            bound is not None and billing in state["budget"],
            "no enforceable charge bound",
        )
        total = bound
        for item in state["attempts"].values():
            if item["billing"] == billing:
                amount = item.get("charge")
                if amount is None:
                    amount = item["reservation"]
                require(amount is not None, "unknown prior cost")
                total += amount
        require(total <= state["budget"][billing], "budget exceeded")
    return bound


def disclose(record):
    print(json.dumps(record, ensure_ascii=False), file=sys.stderr, flush=True)


def reserve(store, request, resume=False):
    with store.transaction() as state:
        fingerprint = digest(request)
        attempt_id = digest([store.key, store.session, request["request_id"]])
        old = state["attempts"].get(attempt_id)
        if old is not None:
            require(old["fingerprint"] == fingerprint, "request ID conflict")
            if old["status"] != "HELD" or not resume:
                return old, False
        policy = resolve(store, state)
        route = select(state, policy, request)
        model, service = route["model"], route["service"]
        if model.get("rate_version") is not None:
            text(model["rate_version"])
        if request.get("research_scope"):
            require_research(store, state, request["research_scope"])
        if old:
            require(old["deployment"] == model["id"], "resume would change deployment")
        row = dict(
            status="CLAIMED",
            attempt_id=attempt_id,
            request_id=request["request_id"],
            session=store.session,
            fingerprint=fingerprint,
            input_digest=digest(request["input"]),
            policy_revision=policy["revision"],
            deployment=model["id"],
            revision=model["revision"],
            requested_model=model["name"],
            provider=service["provider"],
            service=service["id"],
            location=service["location"],
            task=request["task"],
            output=request["output"],
            purpose=request["purpose"],
            data_class=request["data_class"],
            calls=1,
            retries=0,
            billing=model["billing"],
            rate_version=model.get("rate_version"),
            reservation=check_limit(state, model),
            actual_model="UNKNOWN",
        )
        state["attempts"][attempt_id] = row
        return row, True


def dispatch(store, request, resume=False, notify=disclose):
    row, owned = reserve(store, request, resume)
    if not owned:
        return row
    key = row["attempt_id"]
    start = time.monotonic()
    try:
        notify(dict(row))
        with store.transaction() as state:
            active = state["attempts"][key]
            policy = resolve(store, state)
            if active["status"] != "CLAIMED":
                return active
            if row["policy_revision"] != policy["revision"]:
                active.update(status="HELD", reservation=0)
                return active
            route = select(state, policy, dict(request, deployment=row["deployment"]))
            require(
                digest(request) == active["fingerprint"],
                "request changed after disclosure",
            )
            if request.get("research_scope"):
                require_research(store, state, request["research_scope"])
            active.update(status="SENT")
    except Exception:
        with store.transaction() as state:
            state["attempts"][key].update(status="HELD", reservation=0)
        raise

    def cancelled():
        with store.transaction() as state:
            return state["attempts"][key].get("cancel_requested", False)

    try:
        payload = dict(
            task=row["task"],
            input=request["input"],
            attempt_id=key,
            model=row["requested_model"],
            revision=row["revision"],
            max_output_tokens=route["model"]["max_output_tokens"],
        )
        reply = providers.invoke(route, payload, cancelled)
        require(
            type(reply) is dict and reply.get("result") is not None,
            "incomplete response",
        )
        digest(reply)
        model = reply.get("actual_model") or "UNKNOWN"
        require(model == row["requested_model"] or model == "UNKNOWN", "model mismatch")
        charge = reply.get("charge")
        if charge is not None:
            require(
                type(charge) is int
                and charge >= 0
                and reply["billing"] == row["billing"],
                "invalid charge",
            )
        changes = dict(
            status="RESULT",
            result=reply["result"],
            actual_model=model,
            charge=charge,
            usage=reply.get("usage"),
            provider_request_id=reply.get("provider_request_id"),
        )
        if charge is not None:
            changes["reservation"] = 0
    except Exception as exc:
        changes = dict(status="UNKNOWN", error=type(exc).__name__)
    with store.transaction() as state:
        active = state["attempts"][key]
        if active["status"] == "SENT":
            active.update(changes, elapsed_s=time.monotonic() - start)
            if active["status"] == "UNKNOWN":
                state["models"][row["deployment"]]["enabled"] = False
                state["generation"] += 1
        return active


def reconcile(store, evidence):
    """Record financial receipts independently of output acceptance and never double-charge."""
    with store.transaction() as state:
        row = state["attempts"][evidence["attempt_id"]]
        require(row["session"] == store.session, "different session")
        text(evidence["receipt"])
        if evidence in row.get("receipts", []):
            return row
        before = row["status"]
        if evidence.get("no_effect") is True or before == "CLAIMED":
            require(
                before in ("UNKNOWN", "SENT", "CLAIMED")
                and "charge" not in evidence
                and "verified" not in evidence,
                "conflicting no-effect receipt",
            )
            row.update(status="HELD", reservation=0)
        else:
            require(
                before in ("UNKNOWN", "SENT", "RESULT", "VERIFIED", "FAILED"),
                "no outstanding attempt",
            )
            require(
                "charge" in evidence or "verified" in evidence, "missing receipt fields"
            )
            if "charge" in evidence:
                amount = evidence["charge"]
                require(
                    type(amount) is int
                    and amount >= 0
                    and row["billing"] == evidence["billing"],
                    "missing charge evidence",
                )
                require(row.get("charge") in (None, amount), "conflicting amount")
                row.update(charge=amount, reservation=0)
                if before in ("UNKNOWN", "SENT"):
                    row["status"] = "FAILED"
            if "verified" in evidence:
                require(
                    "result" in row
                    and type(evidence["verified"]) is bool
                    and digest(row["result"]) == evidence["result_digest"],
                    "wrong result",
                )
                outcome = "VERIFIED" if evidence["verified"] else "FAILED"
                require(before in ("RESULT", outcome), "conflicting verification")
                row["status"] = outcome
        row.setdefault("receipts", []).append(evidence)
        return row
